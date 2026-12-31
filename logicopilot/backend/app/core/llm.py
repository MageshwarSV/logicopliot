"""OpenAI service — turns a single marked field into a robust extraction profile.

The Super Admin marks ONE region on ONE sample document and names it (e.g. marks
"Seaway Bill of Lading No" and calls it `bl_number`). But real documents label the
same value many ways: "Seaway Bill No", "Waybill No", "B/L No", or just "No". So
from that one mark we generate a *profile* that generalizes:

- anchor_variations:    every caption the field realistically appears under
- semantic_description: what the value means (for the semantic fallback at extraction)
- value_format_hint:    the expected shape of the value
- extraction_prompt:    the assembled instruction

If OpenAI is unreachable we fall back to a deterministic local profile so marking
never hard-fails on the network.
"""

import json
import logging
import re
import time
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.tariff_codes import TARIFF_CODE_SYNONYMS, is_tariff_code_field

logger = logging.getLogger(__name__)

# OpenAI's own suggested wait ("Please try again in 372ms." / "in 1.844s.") isn't exposed as
# a separate field on the exception - only inside its message text - so it's parsed out here.
_RETRY_WAIT_RE = re.compile(r"try again in ([\d.]+)\s*(ms|s)\b")
_MAX_RATE_LIMIT_RETRIES = 4


def _rate_limit_wait_seconds(exc: Exception) -> float | None:
    """None means "raise immediately, do not retry": either this isn't a rate-limit error at
    all, or it's the one 429 that retrying can never fix - an exhausted prepaid balance
    (`exc.code == "credit_balance_exhausted"`) stays exhausted no matter how long you wait.
    Only a genuine `code == "rate_limit_exceeded"` (a per-minute token/request cap, which
    resets on its own) gets a wait, taken from OpenAI's own suggested delay in its error
    message - `.code` is the SDK's own parse of the response body's "code" field, confirmed
    by reading openai._client.OpenAI._make_status_error rather than assumed."""
    if getattr(exc, "code", None) != "rate_limit_exceeded":
        return None
    match = _RETRY_WAIT_RE.search(str(exc))
    if not match:
        return 1.0
    value, unit = match.groups()
    return float(value) / 1000.0 if unit == "ms" else float(value)


# The model splits an image into 32x32-pixel patches and refuses one needing more than 30,000
# ("The image you provided requires 31017 patches ... exceeding the limit of 30000" - a 4S Air
# Import pre-alert, production 2026-12-02). 24,000 patches leaves a margin; a page rendered at
# the usual resolution is far below it, so only an oversized scan is ever touched.
_MAX_IMAGE_PIXELS = 24_000 * 32 * 32


def _shrink_oversized_images(kwargs: dict) -> dict:
    """Scale down any data-URL image in the messages that is larger than the model accepts,
    keeping its proportions and format. Returns kwargs unchanged when nothing is too large
    (the usual case), so the request is byte-for-byte what it always was."""
    import base64
    import io

    messages = kwargs.get("messages")
    if not isinstance(messages, list):
        return kwargs
    changed = False
    new_messages = []
    for msg in messages:
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            new_messages.append(msg)
            continue
        parts = []
        for part in content:
            url = ((part or {}).get("image_url") or {}).get("url") if isinstance(part, dict) else None
            if not (isinstance(url, str) and url.startswith("data:image/") and ";base64," in url):
                parts.append(part)
                continue
            try:
                from PIL import Image

                head, b64 = url.split(";base64,", 1)
                img = Image.open(io.BytesIO(base64.b64decode(b64)))
                w, h = img.size
                if w * h <= _MAX_IMAGE_PIXELS:
                    parts.append(part)
                    continue
                scale = (_MAX_IMAGE_PIXELS / (w * h)) ** 0.5
                size = (max(1, int(w * scale)), max(1, int(h * scale)))
                small = img.convert("RGB" if head.endswith(("jpeg", "jpg")) else img.mode).resize(size, Image.LANCZOS)
                buf = io.BytesIO()
                fmt = "JPEG" if head.endswith(("jpeg", "jpg")) else "PNG"
                small.save(buf, format=fmt, **({"quality": 90} if fmt == "JPEG" else {"optimize": True}))
                new_part = dict(part)
                new_part["image_url"] = {**part["image_url"],
                                         "url": f"{head};base64,{base64.b64encode(buf.getvalue()).decode()}"}
                parts.append(new_part)
                changed = True
                logger.info("image %dx%d too large for the model - sent at %dx%d", w, h, *size)
            except Exception:  # noqa: BLE001 - never block a call over the shrink itself
                logger.exception("could not shrink an oversized image - sent as it was")
                parts.append(part)
        new_messages.append({**msg, "content": parts})
    return {**kwargs, "messages": new_messages} if changed else kwargs


# Set when OpenAI refuses the cache parameters: this process then sends every call as it did before.
_prompt_cache_refused = False


def _with_prompt_cache(kwargs: dict, cache_instruction: bool) -> dict:
    """The same request, with OpenAI's prompt cache used on purpose (31 Dec 2026).

    Left alone, gpt-6 models write EVERY prompt to the cache at 25% extra, and ours were hardly ever
    read back: each ends in a different page picture. Explicit mode writes nothing by itself.
    `cache_instruction` puts the one cache point after the instruction text that opens the message -
    for a read whose instruction is the same for every document of its type. The text, the pictures
    and their order are not touched, so the model reads exactly what it read before. Returns a copy."""
    if (_prompt_cache_refused or get_settings().openai_prompt_cache != "explicit"
            or not str(kwargs.get("model") or "").startswith("gpt-6")):
        return kwargs
    out = {**kwargs, "extra_body": {**(kwargs.get("extra_body") or {}),
                                    "prompt_cache_options": {"mode": "explicit"}}}
    if cache_instruction:
        messages = list(kwargs.get("messages") or [])
        content = messages[0].get("content") if messages else None
        if isinstance(content, list) and content and content[0].get("type") == "text":
            first = {**content[0], "prompt_cache_breakpoint": {"mode": "explicit"}}
            messages[0] = {**messages[0], "content": [first, *content[1:]]}
            out["messages"] = messages
    return out


def _instruction_key(kwargs: dict) -> str | None:
    """What decides the key a cached instruction stays on: its own text (and the model)."""
    try:
        return f"{kwargs.get('model')}:{kwargs['messages'][0]['content'][0]['text']}"
    except (KeyError, IndexError, TypeError):
        return None


def create_chat_completion_with_retry(client=None, *, timeout: float = 30, tenant_id: str | None = None,
                                      cache_instruction: bool = False, **kwargs):
    """The one place every OpenAI chat-completion call in this codebase goes through, instead
    of calling `client.chat.completions.create(**kwargs)` directly. Every caller here used to
    catch ANY exception from that bare call and silently degrade to an empty/default value,
    with no retry at all - exactly right for a genuine error (a bad request, an empty
    balance, a real outage), but wrong for a rate_limit_exceeded 429: a routine,
    SELF-CORRECTING condition (the per-minute token budget resets within seconds) that this
    codebase's own call volume can trigger under ordinary load - one job's custom fields
    alone can fire 70+ separate chat-completion calls in quick succession. Found live: on a
    real job, several fields were silently written as empty because their calls happened to
    land in exactly such a window - indistinguishable in the UI from "the AI found nothing on
    the document" (see _rate_limit_wait_seconds's own docstring for how this is told apart
    from an error no retry can fix).

    Retries up to `_MAX_RATE_LIMIT_RETRIES` times on the SAME key, waiting the exact time
    OpenAI's own error message suggests each time. Once that budget is spent on one key - or
    the key hits something no amount of waiting fixes (insufficient_quota,
    credit_balance_exhausted, a revoked key) - and app/core/openai_pool.py has another key
    configured (see its own module docstring: normally a SEPARATE OpenAI Project, so it has
    its own separate rate-limit budget), this key is put on cooldown and the whole call is
    retried fresh on the next one, before finally raising only once every pooled key has been
    tried. With no pool configured this degrades to exactly today's single-key behavior.

    `client` may still be passed for an existing caller that built its own (back-compat);
    a NEW caller should omit it and pass `timeout=` instead, letting this function pull a
    client from the pool itself so a failover has another key to build a fresh client from.

    `tenant_id`, when given, routes this call through THAT tenant's own OpenAI key/pool
    instead of the global one - see app/core/openai_pool.py's own module docstring. Omitted
    (the default) means the global pool, unchanged - including every Template Wizard demo/
    test-extract call site, which must never be tenant-scoped.

    `cache_instruction`: the first text of the message is a fixed instruction, the same for every
    document of its type - see _with_prompt_cache. Such a call first goes to the key that holds
    that instruction; if that key is at its limit it moves to the rotation at once, without waiting."""
    global _prompt_cache_refused
    from openai import AuthenticationError, BadRequestError, RateLimitError

    from app.core import ai_practice, kept_answers
    from app.core.openai_pool import get_openai_client, get_pool_size, mark_key_cooldown

    # An oversized scan is scaled down to what the model accepts - refused, it failed the whole
    # mail (and, before the email puller learnt to tell a refusal from an outage, every mail).
    kwargs = _shrink_oversized_images(kwargs)

    # Practice AI (SIT only - see app/core/ai_practice.py): replay answers without calling
    # OpenAI, or record real answers for later replays. Always "off" in production.
    practice = ai_practice.current_mode()
    if practice == "replay":
        return ai_practice.replay(kwargs)

    # A job's read keeps every answer, so that one a restart interrupted can go on (kept_answers.py).
    kept = kept_answers.current()
    ticket = kept.ticket(kwargs) if kept is not None else None
    if ticket and (before := kept.answer(ticket)) is not None:
        return before

    own_client = client is None
    # Bounded by total PASSES, not distinct keys tried: if every pooled key is cooling down
    # at once, get_openai_client() hands back the soonest-to-clear one on more than one pass,
    # and counting only unique ids would loop forever on a key that fails the same way every
    # time (insufficient_quota, say). A fixed number of passes always terminates regardless.
    max_passes = get_pool_size(tenant_id) if own_client else 1
    prefer = None
    if own_client and cache_instruction and max_passes > 1 and "extra_body" in _with_prompt_cache(kwargs, True):
        prefer = _instruction_key(kwargs)
        max_passes += 1 if prefer else 0
    last_exc: Exception | None = None
    for _pass in range(max_passes):
        pinned = bool(prefer) and _pass == 0
        if own_client:
            client, key_id = get_openai_client(timeout=timeout, tenant_id=tenant_id,
                                               **({"prefer": prefer} if pinned else {}))
        else:
            key_id = "default"  # a caller-supplied client has no pool id to cool down
        # The SAME document read twice must answer the SAME way twice - found live, two jobs
        # made from the one email (the mailbox pulled it twice) disagreed on which of two
        # names printed close together was the real consignee, because each extraction run is
        # its own independent call with no memory of the other's answer. A fixed seed is
        # OpenAI's own documented lever for this: the same {seed, model, messages, every other
        # parameter} is "best-effort" reproducible rather than independently re-decided each
        # time - not a perfect guarantee (the API can still drift across a backend model
        # update, reported via the response's own system_fingerprint), but a real, systemic
        # reduction in run-to-run disagreement, applied once here rather than per prompt.
        # Reasoning-family models (gpt-5*, o1, o3, o4) are left alone - unconfirmed whether
        # they accept this parameter at all, and this codebase has already been burned once by
        # assuming a plain parameter carries over to that family unchanged (see
        # reasoning_safe_chat_params below).
        _model = str(kwargs.get("model") or "")
        # gpt-6* accepts the seed (confirmed live on gpt-6-luna); the gpt-5 family stays as is.
        if "seed" not in kwargs and (not is_reasoning_model(_model) or _model.startswith("gpt-6")):
            kwargs["seed"] = 7
        # Every call site written for gpt-4o-mini passes temperature=0 / max_tokens literally,
        # and a reasoning-family model 400s on both (confirmed live on gpt-5-mini and every
        # gpt-6 model). Translated here, once, for every caller - so the model is a setting
        # (OPENAI_MODEL / VISION_ENGINE_MODEL), not a code change at a dozen call sites.
        if is_reasoning_model(_model):
            if "max_tokens" in kwargs:
                _mt = kwargs.pop("max_tokens")
                kwargs.setdefault("max_completion_tokens", _mt * _REASONING_TOKEN_BUDGET_MULTIPLIER)
            if kwargs.get("temperature") not in (None, 1):
                kwargs.pop("temperature")
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                started = time.monotonic()
                try:
                    resp = client.chat.completions.create(**_with_prompt_cache(kwargs, cache_instruction))
                except BadRequestError as exc:
                    if "prompt_cache" not in str(exc):
                        raise
                    logger.warning("OpenAI refused the prompt cache settings - sending without them: %s", exc)
                    _prompt_cache_refused = True
                    resp = client.chat.completions.create(**kwargs)
                if practice == "record":
                    ai_practice.save(kwargs, resp, time.monotonic() - started)
                if ticket:
                    kept.save(ticket, resp)
                return resp
            except RateLimitError as exc:
                last_exc = exc
                wait = _rate_limit_wait_seconds(exc)
                if pinned and wait is not None:
                    break  # only this key is busy: the rotation has others, no wait and no cooldown
                if wait is not None and attempt < _MAX_RATE_LIMIT_RETRIES:
                    time.sleep(wait)
                    continue
                if own_client:
                    mark_key_cooldown(key_id)
                break
            except AuthenticationError as exc:
                last_exc = exc
                if own_client:
                    # A revoked/rotated key - far longer than a rate limit, it will not fix
                    # itself; stays out of rotation until the pool itself is refreshed.
                    mark_key_cooldown(key_id, seconds=3600.0)
                break
        # Another pass tries whatever key is next in rotation (ideally a different, still-
        # live one; see the docstring above for why a repeat is still safe, just wasted).
    raise last_exc


# Every reasoning-family chat model released so far shares this prefix set. Confirmed live
# against the real API (gpt-5-mini): "temperature=0" 400s with "Unsupported value: only the
# default (1) value is supported", and separately "max_tokens" 400s with "use
# max_completion_tokens instead" - a plain model-name swap into an existing gpt-4o-mini call
# site is not safe without also fixing these two parameters.
# gpt-6* (gpt-6-luna, gpt-6.1-terra, gpt-6.2-sol, ...) behave the same way - confirmed live:
# "max_tokens is not supported, use max_completion_tokens" and "temperature does not support 0".
_REASONING_MODEL_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def is_reasoning_model(model: str) -> bool:
    return model.startswith(_REASONING_MODEL_PREFIXES)


# A reasoning-family model spends part of its own completion-token budget on hidden
# reasoning before it ever writes the visible answer - confirmed live: a trivial one-line
# reply from gpt-5-mini used 128 of 142 total completion tokens on reasoning, leaving only
# 14 for the actual answer. max_tokens figures throughout this codebase were sized for
# gpt-4o-mini, which has no such overhead - passed straight through unchanged, a real
# multi-field extraction call would be a plausible candidate for silent truncation (an empty
# or cut-off JSON response, indistinguishable from "the model found nothing"). This
# multiplier is a deliberately generous safety margin, not a precisely measured figure -
# reasoning effort isn't capped by this codebase today, so the margin errs toward "never
# truncate" over "never overspend": OpenAI only bills for the completion tokens a call
# actually uses, so a higher ceiling that goes unused costs nothing.
_REASONING_TOKEN_BUDGET_MULTIPLIER = 6


def reasoning_safe_chat_params(model: str, *, temperature: float, max_tokens: int) -> dict:
    """The {"temperature", "max_tokens"} kwargs every existing chat-completion call site in
    this codebase passes literally - translated for a reasoning-family model (gpt-5*, o1,
    o3, o4-mini, ...), which rejects a non-default temperature outright, renames max_tokens
    to max_completion_tokens, and needs a materially larger budget to leave room for its own
    hidden reasoning tokens ahead of the visible answer. Every call site whose model can vary
    (a stored setting, a caller-supplied override) funnels through this rather than repeating
    the branch, so a future reasoning model's quirks only ever need fixing in one place."""
    if is_reasoning_model(model):
        return {"max_completion_tokens": max_tokens * _REASONING_TOKEN_BUDGET_MULTIPLIER}
    return {"temperature": temperature, "max_tokens": max_tokens}


@dataclass
class FieldProfile:
    anchor_variations: list[str]
    semantic_description: str
    value_format_hint: str
    extraction_prompt: str


def _fallback(field_name: str, anchor: str | None, value: str | None) -> FieldProfile:
    variations = [v for v in {anchor, field_name.replace("_", " ")} if v]
    anchor_line = f' It usually appears next to a caption like "{anchor}".' if anchor else ""
    value_line = f' In the reference document the value was "{value}".' if value else ""
    return FieldProfile(
        anchor_variations=variations,
        semantic_description=f'The document field "{field_name}".',
        value_format_hint=value or "",
        extraction_prompt=(
            f'Find the value for "{field_name}".{anchor_line}{value_line} '
            f"Different documents may label it differently, so match by meaning as well as "
            f"by caption. Return only the raw value, with no caption text or explanation."
        ),
    )


def evaluate_ruling(
    ruling_prompt: str,
    all_document_names: list[str],
    documents_text: str,
    operator_answer: str | None = None,
    tenant_id: str | None = None,
) -> dict:
    """Decide which of a template's documents are required for THIS job, per the Super
    Admin's ruling (e.g. incoterm-based document requirements). Returns JSON:
      {"required_documents": [names...], "decision": <what it found, e.g. incoterm>,
       "needs_input": bool, "question": <what to ask the operator if it can't decide>,
       "reason": str}. If `operator_answer` is provided, use it to resolve the decision."""
    settings = get_settings()
    if not settings.openai_api_key:
        return {"required_documents": all_document_names, "decision": None, "needs_input": False,
                "question": "", "reason": "AI not configured — requiring all documents."}
    try:
        resp = create_chat_completion_with_retry(
            timeout=45,
            tenant_id=tenant_id,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=350,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You decide which documents a shipping/data-entry job actually requires, by "
                        "applying the supervisor's rule to the uploaded documents' content. You are "
                        "given: the rule, the full list of the template's document names, and the text "
                        "of the uploaded documents. Determine the deciding value the rule depends on "
                        "(e.g. the incoterm) and return the required subset. If you CANNOT determine it "
                        "from the documents, set needs_input=true and put the exact question to ask the "
                        "operator in 'question'. If an operator answer is supplied, use it. "
                        'Reply with JSON: {"required_documents": [<names from the given list>], '
                        '"decision": <string or null>, "needs_input": <bool>, "question": <string>, '
                        '"options": [<the choices the operator should pick from, when needs_input '
                        'is true — e.g. the incoterm codes named in the rule; empty otherwise>], '
                        '"reason": <short>}. required_documents must only contain names from the '
                        "provided list."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Rule: {ruling_prompt}\n"
                        f"Template document names: {all_document_names}\n"
                        + (f"Operator's answer to the earlier question: {operator_answer}\n" if operator_answer else "")
                        + f"Uploaded documents text:\n{documents_text[:48000]}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        req = [n for n in (data.get("required_documents") or []) if n in all_document_names]
        if not req and not data.get("needs_input"):
            req = all_document_names  # safe default: require everything
        options = data.get("options") or []
        if not isinstance(options, list):
            options = [options]
        return {
            "required_documents": req,
            "decision": data.get("decision"),
            "needs_input": bool(data.get("needs_input")),
            "question": data.get("question") or "",
            # What to offer the operator when it cannot decide — rendered as a dropdown.
            "options": [str(o) for o in options if str(o).strip()],
            "reason": data.get("reason") or "",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("evaluate_ruling failed: %s", exc)
        return {"required_documents": all_document_names, "decision": None, "needs_input": False,
                "question": "", "options": [], "reason": f"ruling evaluation error: {exc}"}


def describe_failure_screen(
    screenshot_b64: str, log_tail: list[str] | None = None, tenant_id: str | None = None,
) -> str:
    """Look at the screen where the run stopped and say, in plain words, what happened.

    When a script fails on a screen it does not recognise, the log only says which selector
    was missing — useless to an operator. The screenshot is the only thing that actually knows
    what went wrong: a session-expired banner, a validation error, a maintenance page. This
    reads it and writes the sentence the operator needs on their Failed screen.

    Returns "" when unavailable, so the caller keeps its existing reason.
    """
    settings = get_settings()
    if not settings.openai_api_key or not screenshot_b64:
        return ""
    try:
        tail = "\n".join((log_tail or [])[-6:])
        resp = create_chat_completion_with_retry(
            timeout=45,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=220,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": (
                        "An automated data-entry run stopped on this ERP screen. Describe what "
                        "is on the screen and why the automation could not continue, in 1-3 "
                        "plain sentences an operator can act on. Quote any error or warning "
                        "message you can see, verbatim. Say what the operator should do next if "
                        "it is clear. Do NOT mention selectors, code, or automation internals.\n\n"
                        f"Last steps attempted:\n{tail}"
                    )},
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}},
                ],
            }],
        )
        return (resp.choices[0].message.content or "").strip()
    except Exception as exc:  # noqa: BLE001 — diagnosis is a bonus, never a failure path
        logger.warning("describe_failure_screen failed: %s", exc)
        return ""


def ai_classify_outcome(
    page_text: str, field_stats: dict | None = None, tenant_id: str | None = None,
) -> dict:
    """When an ERP form locks all its fields after a value is entered, decide WHAT the
    situation is by reading the page (no hardcoded field names or messages). Returns
    {"outcome": "duplicate" | "blocked" | "error" | "unknown", "reason": <short>}.
    'duplicate' = the page text itself says this record already exists/was already filed;
    'error' = a validation/error popup or message is visible naming what's wrong; 'blocked' =
    the form is locked for some other, unnamed reason.

    The `reason` is shown to a customs-operations operator, not a developer: plain words, no
    field IDs or stack traces, and it should name the ACTUAL specific thing on screen (which
    field, which sheet, what it says is wrong) whenever the page text has one - never default
    to "duplicate" just because fields locked. A locked form with no visible explanation is a
    weaker, generic signal than an actual message on screen, and must not be dressed up as a
    confident diagnosis."""
    settings = get_settings()
    if not settings.openai_api_key:
        return {
            "outcome": "blocked",
            "reason": "The ERP stopped accepting data on this screen. Check the details "
                      "below against what's on the ERP, then press Retry.",
        }
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=150,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "An ERP data-entry form locked its fields right after a value was entered, so "
                        "it can't be submitted. Read the page text below and decide why.\n"
                        "- If the text shows a validation/import-rejected popup or message naming a "
                        "field, sheet, or value as wrong, missing, or mandatory (for example an "
                        "'Invalid Data Found' table, or a field-level complaint) — this is 'error'. "
                        "Say in plain words, for a customs-operations clerk (not a developer), exactly "
                        "what it says is wrong — name the field(s)/value(s) it called out — and end "
                        "with telling them to fix that and press Retry. Do not invent a field name "
                        "that is not actually in the text.\n"
                        "- If the text explicitly says this record/shipment/number already exists or "
                        "was already filed — this is 'duplicate'. Say that plainly.\n"
                        "- Only when NEITHER of those is visible — the fields simply locked with "
                        "nothing on screen explaining why — reply 'blocked', and say plainly that "
                        "nothing on screen explained why, pointing at the screenshot instead of "
                        "guessing a cause.\n"
                        "- If the page text instead shows an outright error message unrelated to the "
                        "above, use 'error' and quote it in plain words.\n"
                        "Reply with JSON: {\"outcome\": one of "
                        "\"duplicate\"|\"blocked\"|\"error\"|\"unknown\", \"reason\": <short, plain, "
                        "end-user-facing note - never a raw technical string>}."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Field stats: {field_stats}\n"
                        f"Page text:\n{(page_text or '')[:2500]}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        outcome = data.get("outcome")
        if outcome not in ("duplicate", "blocked", "error", "unknown"):
            outcome = "blocked"
        return {"outcome": outcome, "reason": data.get("reason") or ""}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_classify_outcome failed: %s", exc)
        return {
            "outcome": "blocked",
            "reason": "The ERP stopped accepting data on this screen. Check the details "
                      "below against what's on the ERP, then press Retry.",
        }


def _instruction(prompt: str, field_label: str | None) -> str:
    """The instruction block every compute_custom_field* call opens with, plus the tariff
    caption list when this field is a tariff code (see tariff_codes).

    Keyed on the field's NAME, not on its prompt text, and so costs nothing on the fields
    that are not one."""
    if is_tariff_code_field(field_label):
        return f"Instruction: {prompt}\n\n{TARIFF_CODE_SYNONYMS}\n\n"
    return f"Instruction: {prompt}\n\n"


MAX_FIELD_IMAGES = 8


def _user_content(text: str, images: list | None):
    """The user message: plain text, or - when page images are given (no OCR text to read,
    see FOLD_AI_FIELDS) - the text plus the images themselves, so the model reads the paper."""
    if not images:
        return text
    import base64

    parts: list[dict] = [{"type": "text", "text": text + (
        "\n\nThe attached page images ARE the documents - read the answer from them; the raw "
        "text above may be empty.")}]
    for path in images[:MAX_FIELD_IMAGES]:
        try:
            b64 = base64.b64encode(path.read_bytes()).decode()
        except OSError:
            continue
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    return parts


def _ai_field_model(images: list | None, *, max_tokens: int) -> dict:
    """Model + token kwargs for one AI computed-field call. Reading page images (no OCR text
    behind the documents - OCR_ENGINE=none) goes to the vision model (gpt-5-mini by default),
    the same one that reads every document's own fields, not the text model: gpt-4o-mini
    reading the images was where Quotation Name came back as the shipper. With OCR text the
    call is exactly as before."""
    settings = get_settings()
    if images:
        model = settings.vision_engine_model
        return {"model": model,
                **reasoning_safe_chat_params(model, temperature=0, max_tokens=max_tokens)}
    return {"model": settings.openai_model, "temperature": 0, "max_tokens": max_tokens}


def compute_custom_field(prompt: str, documents_text: str, values: dict[str, str] | None = None,
                         records: list[dict] | None = None, tenant_id: str | None = None,
                         field_label: str | None = None, images: list | None = None) -> str:
    """Compute a custom field's value from the selected documents, following the Super Admin's
    instruction (e.g. a calculation across documents).

    `records` is one compact JSON record per uploaded FILE — the structured reading this job
    already produced, complete for every document. `documents_text` is the raw text behind
    them, and is supporting evidence only.

    That split is what makes twenty documents work. Raw text does not fit: twenty invoices are
    roughly 49,000 characters and they were sharing a 40,000 budget, so each one lost its tail
    — which is exactly where a total sits. The same twenty as records are about 10,000
    characters, because a record carries the values and drops the letterhead, the addresses
    and the terms. Every document is read in full ONCE, on its own, and the field that has to
    reason across all of them reads the readings rather than the paper.

    `values` is kept for callers that pass a flat label->value dict, but it holds only the
    first document's value per label — with several invoices on a job it cannot represent
    them. Prefer `records`.
    """
    settings = get_settings()
    if not settings.openai_api_key:
        return ""
    try:
        resp = create_chat_completion_with_retry(
            # Reading page images with the reasoning model takes longer than reading text.
            timeout=120 if images else 45,
            tenant_id=tenant_id,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            # (temperature=0 / max_tokens=300 - translated for gpt-5-mini when reading images)
            **_ai_field_model(images, max_tokens=300),
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You compute one field for a data-entry job by following an instruction. "
                        "You are given the instruction, one JSON record per uploaded document, "
                        "and the raw text behind them.\n\n"
                        "THE RECORDS ARE THE COMPLETE SET. Every document on this job appears "
                        "there, already read. A job can carry several invoices with their own "
                        "packing lists, paired by \"set\". When the instruction asks for a "
                        "total, a count, or anything covering the shipment, it means ACROSS "
                        "EVERY RECORD — not the first one. State it from the records; use the "
                        "raw text only to check a detail a record does not carry, and never "
                        "assume the raw text is complete, because it may be shortened.\n\n"
                        'Reply with JSON: {"value": <string>}. Return only the value.'
                    ),
                },
                {
                    "role": "user",
                    "content": _user_content(
                        _instruction(prompt, field_label)
                        + (f"Documents on this job ({len(records)} record(s), all of them):\n"
                           f"{json.dumps(records, ensure_ascii=False)}\n\n" if records else "")
                        + (f"Already-extracted values: {json.dumps(values, ensure_ascii=False)}\n\n"
                           if values and not records else "")
                        + f"Raw document text (supporting evidence, may be shortened):\n"
                        + documents_text[:48000], images),
                },
            ],
        )
        return str(json.loads(resp.choices[0].message.content or "{}").get("value", "")).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("compute_custom_field failed: %s", exc)
        return ""


def resolve_fuzzy_candidate_with_ai(
    query_value: str, candidates: list[tuple[str, str]], *, field_description: str = "a value",
    tenant_id: str | None = None,
) -> str:
    """Given a SHORT list of (name, code) candidates already narrowed from a much larger
    reference sheet (exact-filtered on every other key, then ranked by string similarity - see
    reference_cache.lookup_reference_ai_assisted), decides which one the document's own printed
    name actually refers to. This is what catches a genuine naming difference (an old name, a
    local variant, a different romanisation) that plain string similarity ranks too low to pick
    on its own - without ever sending the sheet's other tens of thousands of unrelated rows,
    which is the token cost this whole narrow-then-ask design exists to avoid.

    Never invents a code outside the given candidate list - the caller's list IS the complete
    set of real possibilities; this only ever picks one of them, or none.
    """
    settings = get_settings()
    if not settings.openai_api_key or not candidates:
        return ""
    valid_codes = {code for _, code in candidates}
    try:
        listing = "\n".join(f'- {name!r} -> {code}' for name, code in candidates)
        resp = create_chat_completion_with_retry(
            timeout=30,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=100,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You match a real-world name to the closest entry in a short reference "
                        "list, allowing for spelling variants, abbreviations, old names, or a "
                        "different romanisation of the SAME real place or thing. Pick ONLY from "
                        "the list given - never invent a code that is not in it. If none of "
                        "them are genuinely the same real place/thing, say so rather than "
                        "guessing the closest-looking one.\n\n"
                        'Reply with JSON: {"code": "<the matching candidate\'s code>"} or '
                        '{"code": ""} if none of them genuinely match.'
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Printed as: {query_value!r} ({field_description})\n\n"
                        f"Candidates:\n{listing}\n\n"
                        "Which candidate is this the same real place/thing as?"
                    ),
                },
            ],
        )
        code = str(json.loads(resp.choices[0].message.content or "{}").get("code", "")).strip()
        # The one safety property that matters here: whatever the model answers, it is only
        # ever trusted if it names a code that was actually offered to it.
        return code if code in valid_codes else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("resolve_fuzzy_candidate_with_ai failed: %s", exc)
        return ""


def normalize_place_name_with_ai(
    name: str, *, field_description: str = "a place name", tenant_id: str | None = None,
) -> str:
    """Asks the model for the current, standard English name of a possibly old, colonial-era,
    or differently-romanised place name - e.g. "Peking" -> "Beijing", "Saigon" -> "Ho Chi Minh
    City", "Bombay" -> "Mumbai". Pure world-knowledge translation, with no candidate list
    involved at all - unlike resolve_fuzzy_candidate_with_ai's pick-from-a-list, this is what
    actually catches a GENUINE rename. A truly renamed place typically shares almost no
    characters with its current name, so string-similarity ranking - the step that narrows a
    huge reference sheet down to a short candidate list in the first place - would never even
    put the right answer in front of the model to pick from; asking for the translation FIRST
    and only then searching the sheet for ITS OWN exact or close spelling sidesteps that
    entirely. Returns "" if the model has nothing confident to offer (already looks standard,
    or isn't recognised as a real place at all) - never a guess.
    """
    settings = get_settings()
    if not settings.openai_api_key or not (name or "").strip():
        return ""
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=60,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are given a real-world name that may be an old name, a colonial-"
                        "era name, a different romanisation, or a common alternate spelling of "
                        "a place. Return its CURRENT, STANDARD English name, as it would appear "
                        "in an official place/port directory today - e.g. 'Peking' -> "
                        "'Beijing', 'Saigon' -> 'Ho Chi Minh City', 'Bombay' -> 'Mumbai', "
                        "'Madras' -> 'Chennai'. If the name given is ALREADY the standard "
                        "current name, or you do not recognise it as referring to any real "
                        "place, return an empty string rather than guessing.\n\n"
                        'Reply with JSON: {"name": "<standard current name>"} or {"name": ""}.'
                    ),
                },
                {
                    "role": "user",
                    "content": f"Name: {name!r} ({field_description})",
                },
            ],
        )
        result = str(json.loads(resp.choices[0].message.content or "{}").get("name", "")).strip()
        return result
    except Exception as exc:  # noqa: BLE001
        logger.warning("normalize_place_name_with_ai failed: %s", exc)
        return ""


def ai_aided_convert(value: str, condition: str, field_name: str = "",
                     tenant_id: str | None = None) -> str:
    """An AI-aided field's conversion: what an operator typed, rewritten by the field's own
    condition (e.g. "Port Name (UN/LOCODE)": 'santos' -> 'Santos (BRSSZ)'). Returns the value
    unchanged when it already satisfies the condition, and "" only when the condition itself says
    so. On any failure the typed value is returned as it was - never lost. Never raises."""
    settings = get_settings()
    raw = (value or "").strip()
    if not settings.openai_api_key or not raw or not (condition or "").strip():
        return raw
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=120,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "An operator typed a value into a form field. Rewrite it so it follows the "
                        "field's CONDITION exactly. If it already follows the condition, return it "
                        "unchanged. Keep the operator's meaning - never replace it with a different "
                        "place, company or thing. When the condition asks for a code you are not sure "
                        "of, return the value without that code rather than guess.\n\n"
                        f"FIELD: {field_name or 'this field'}\n"
                        f"CONDITION: {condition}\n\n"
                        'Reply with JSON: {"value": "<the value as the condition wants it>"}.'
                    ),
                },
                {"role": "user", "content": f"Typed value: {raw!r}"},
            ],
        )
        out = json.loads(resp.choices[0].message.content or "{}").get("value")
        return str(out).strip() if isinstance(out, str) and out.strip() else raw
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_aided_convert failed for %r: %s", raw, exc)
        return raw


def ai_map_with_ai(raw: str, options: list[tuple[str, str]], instruction: str,
                   pattern: str = "", tenant_id: str | None = None) -> str:
    """An AI-aided field's last resort (excel_entry.ai_map_value): `raw` - what an operator typed,
    which the field's own list could not place - converted to the code the ERP expects, by the
    field's own `instruction`, with its list as worked examples. "" when the model is not sure,
    or its answer does not fit `pattern`. Never raises."""
    import re as _re

    settings = get_settings()
    if not settings.openai_api_key or not (raw or "").strip():
        return ""
    examples = "\n".join(f"  {label} -> {code}" for label, code in options[:60])
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=60,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You convert a value an operator typed into the CODE an ERP expects.\n\n"
                        f"WHAT THE CODE IS: {instruction or 'the code for this value'}\n\n"
                        f"KNOWN VALUES AND THEIR CODES (examples of the exact code format):\n{examples}\n\n"
                        "The value given is NOT one of the known values above (or a spelling of one). "
                        "Return the correct code for it in exactly the same format"
                        + (f" (it must match the pattern {pattern})" if pattern else "")
                        + ". If you are not sure what real thing the value means, or do not know its "
                        "code, return an empty string - never invent a code.\n\n"
                        'Reply with JSON: {"code": "<code>"} or {"code": ""}.'
                    ),
                },
                {"role": "user", "content": f"Value: {raw!r}"},
            ],
        )
        code = str(json.loads(resp.choices[0].message.content or "{}").get("code", "")).strip()
        if pattern:
            code = code.upper() if _re.fullmatch(pattern, code.upper()) else ""
        return code
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_map_with_ai failed for %r: %s", raw, exc)
        return ""


# The ISO 6346 size/type codes ICEGATE's own ContainerTypeCode column expects, given to the
# model as the closed set it must pick from - never an open-ended guess. A hand-maintained
# reference sheet keyed on exact text ("40 HC", "40HC", "40 High Cube", ...) can never cover
# every way a carrier's own document happens to spell a container type; this list is what
# actually identifies the container (its real size and build), which an AI can reliably map
# ANY of those spellings onto - the same translation a person would do by hand.
_CONTAINER_TYPE_CODE_OPTIONS = """
20 Bulk = 22B0
20 Standard Dry = 22G0
20 Ft. Dry Container = 22G1
20 Flat Rack = 22P1
20 Collapsible Flat Rack = 22P3
20 Reefer = 22R1
20 Open Top = 22U1
20 Hard Top = 22UP
20 Platform = 29P0
40 Standard Dry = 42G0
40 Ft. Dry Container = 42G1
40 Flat Rack = 42P1
40 Collapsible Flat Rack = 42P3
40 Reefer = 42R1
40 Open Top = 42U1
40 Hard Top = 42UP
40 High Cube = 45G0
40 Reefer High Cube = 45R1
40 Platform = 49P0
45 High Cube = L5G1
45 Reefer High Cube = L5R1
""".strip()


def pick_cth_for_description(
    part_code: str, description: str, candidates: list[tuple[str, str]],
    tenant_id: str | None = None,
) -> str:
    """The CTH for an invoice line whose part number the customer's CTH dump lists SEVERAL
    times with different descriptions and CTHs (material_master.part_candidates). The model
    sees ONLY those rows - never the whole dump - and picks the row whose description is the
    same product as the line's. "" when none clearly is: a wrong CTH is a wrong customs
    declaration, so an unclear line goes to the operator rather than to a guess."""
    settings = get_settings()
    if not settings.openai_api_key or not (description or "").strip() or not candidates:
        return ""
    # One choice per CTH, its descriptions together: two rows worded slightly differently but
    # with the SAME CTH ("DURABLE CONTAINERS- FOR RE-EXPORT ..." twice, both 39231090) were two
    # equally good rows, and the model rightly refused to pick between them (found on SIT).
    by_cth: dict[str, list[str]] = {}
    for d, c in candidates:
        texts = by_cth.setdefault(c, [])
        if d and d not in texts and len(texts) < 5:
            texts.append(d)
    choices = list(by_cth.items())
    listing = "\n".join(f"{i}. CTH {c}: " + (" | ".join(ds) or "(no description)")
                        for i, (c, ds) in enumerate(choices, start=1))
    try:
        resp = create_chat_completion_with_retry(
            timeout=30,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=60,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "A customer's customs classification list (CTH dump) gives one part "
                        "number more than one CTH, each for a different kind of product. You are "
                        "given the choices - each CTH with the product description(s) the list "
                        "gives it - and the description printed on an invoice line for that part "
                        "number. Pick the ONE choice whose descriptions are the same product as "
                        "the invoice line's - match by meaning (the product type), not by shared "
                        "generic words like 'TRANSMISSION PARTS'. If no choice clearly is the "
                        "same product, or two choices fit equally well, answer 0 - never guess."
                        "\n\n"
                        'Reply with JSON: {"row": <the choice number>} or {"row": 0}.'
                    ),
                },
                {
                    "role": "user",
                    "content": (f"Part number: {part_code}\n"
                                f"Invoice line description: {description}\n\n"
                                f"Choices for this part number:\n{listing}"),
                },
            ],
        )
        row = int(json.loads(resp.choices[0].message.content or "{}").get("row", 0) or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("pick_cth_for_description failed for %r: %s", part_code, exc)
        return ""
    if 1 <= row <= len(choices):
        return choices[row - 1][0]
    return ""


def classify_container_type_code(raw_value: str, tenant_id: str | None = None) -> str:
    """"40HC" -> "45G0", "20'GP" -> "22G0", "40 Reefer High-Cube" -> "45R1" - whatever a
    document's own container-type text actually says, translated to the ISO 6346 size/type
    code ICEGATE expects. Constrained to _CONTAINER_TYPE_CODE_OPTIONS above (one of those
    exact codes, or "") so the model is picking from a closed, known-correct list rather than
    inventing one - a wrong container-type code is a wrong customs filing, so an unrecognised
    or ambiguous value returns "" rather than a guess, same standard every lookup field in
    this codebase already holds itself to.
    """
    settings = get_settings()
    if not settings.openai_api_key or not (raw_value or "").strip():
        return ""
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            temperature=0,
            max_tokens=20,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are given a shipping container's type as printed on a real "
                        "document - its size (20/40/45 feet) and build (standard dry, high "
                        "cube, reefer, open top, flat rack, platform, ...), in whatever "
                        "abbreviation or wording the carrier happened to use (e.g. '40HC', "
                        "'40 HQ', \"40' High Cube\", 'HICUBE 40FT' all mean the same thing). "
                        "Identify which ONE of the following known container types it refers "
                        "to, and return its code exactly as listed - never a code not in this "
                        "list, never invented:\n\n"
                        f"{_CONTAINER_TYPE_CODE_OPTIONS}\n\n"
                        "If the size or build cannot be confidently determined from the text "
                        "given, return an empty string rather than guessing.\n\n"
                        'Reply with JSON: {"code": "<one of the codes above>"} or '
                        '{"code": ""}.'
                    ),
                },
                {
                    "role": "user",
                    "content": f"Container type: {raw_value!r}",
                },
            ],
        )
        code = str(json.loads(resp.choices[0].message.content or "{}").get("code", "")).strip()
        valid_codes = {line.split("=")[-1].strip() for line in _CONTAINER_TYPE_CODE_OPTIONS.splitlines()}
        return code if code in valid_codes else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("classify_container_type_code failed: %s", exc)
        return ""


# A field could plausibly list hundreds of container numbers on a real consolidation, but
# nothing legitimate needs more than this — a cap here is what stops one bad response (or a
# document it misreads as one giant table) from writing thousands of JobFieldValue rows.
CUSTOM_FIELD_ROWS_LIMIT = 200

# How many product lines one compute_custom_field_per_row call answers for. The whole reply
# has to fit in that call's token cap, and the cost of being wrong is silent: a cut-off reply
# is unparseable JSON, which reads as "nothing found" for every line in it. Forty 8-digit
# codes is a few hundred tokens against a cap of several thousand, so there is a wide margin
# even when a model answers more verbosely than it needs to.
#
# Forty rather than fifty because the batch size also governs how LONG one call takes, and a
# call that overruns its timeout fails exactly the same silent way a truncated one does. On
# JOB-FC08FF's 144 lines, batches of 50 overran; the 44-line remainder came back complete.
PER_ROW_BATCH = 20


def compute_custom_field_rows(prompt: str, documents_text: str,
                               records: list[dict] | None = None,
                               tenant_id: str | None = None,
                               field_label: str | None = None,
                               images: list | None = None) -> list[str]:
    """Like compute_custom_field, but for a field ticked "multiple values from document" —
    the instruction describes ONE item (a container number, a line on a packing list with no
    mark of its own) and this returns every instance actually found, instead of one value for
    the whole field. Mirrors a Mark ticked "multiple values in this document": the field is
    read directly off its own selected document(s), not tied to any other field's rows."""
    settings = get_settings()
    if not settings.openai_api_key:
        return []
    try:
        resp = create_chat_completion_with_retry(
            timeout=180 if images else 45,
            tenant_id=tenant_id,
            # Up to CUSTOM_FIELD_ROWS_LIMIT values can come back here, and the same cut-off
            # reply reads as "found nothing" rather than as a failure - see
            # compute_custom_field_per_row, where that cost a whole invoice its CTH column.
            # (temperature=0 / max_tokens=8000 - gpt-5-mini when reading page images)
            **_ai_field_model(images, max_tokens=8000),
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You extract EVERY instance of one field from a data-entry job's "
                        "documents, following an instruction that describes a single item "
                        "(e.g. \"every container number\", \"each line's HS code\"). You are "
                        "given the instruction, one JSON record per uploaded document, and "
                        "the raw text behind them.\n\n"
                        "Find every occurrence the instruction describes, in the order it "
                        "appears on the document. If nothing matches, return an empty list — "
                        "never invent an item to fill it.\n\n"
                        'Reply with JSON: {"values": [<string>, ...]}.'
                    ),
                },
                {
                    "role": "user",
                    "content": _user_content(
                        _instruction(prompt, field_label)
                        + (f"Documents on this job ({len(records)} record(s), all of them):\n"
                           f"{json.dumps(records, ensure_ascii=False)}\n\n" if records else "")
                        + f"Raw document text (supporting evidence, may be shortened):\n"
                        + documents_text[:48000], images),
                },
            ],
        )
        values = json.loads(resp.choices[0].message.content or "{}").get("values", [])
        if not isinstance(values, list):
            return []
        return [str(v).strip() for v in values if str(v).strip()][:CUSTOM_FIELD_ROWS_LIMIT]
    except Exception as exc:  # noqa: BLE001
        logger.warning("compute_custom_field_rows failed: %s", exc)
        return []


def compute_custom_field_per_row(prompt: str, documents_text: str, row_context: list[dict],
                                  records: list[dict] | None = None,
                                  tenant_id: str | None = None,
                                  field_label: str | None = None,
                                  images: list | None = None) -> list[str]:
    """Like compute_custom_field_rows, but for a per-row field whose ROWS are already known -
    this job's own product lines, each already carrying whatever OTHER per-row fields (a part
    code, a description, a quantity) extraction already found for it. Returns exactly
    `len(row_context)` values, in the SAME order, one per row - a blank ("") answer for a row
    with nothing found is kept in place, never dropped.

    This is the opposite trade-off from compute_custom_field_rows on purpose.
    compute_custom_field_rows exists for "find every X on the page, however many there are" -
    a container number, a line with no mark of its own - where there is no such thing as a
    known slot count, so a miss simply isn't in the list. A field asked for a value PER
    EXISTING PRODUCT LINE is different: the slot count is already fixed by the job's own real
    line items (see `row_context`), a genuinely blank answer for line 3 is still line 3's
    answer, and dropping it would silently shift every later line's value up by one row - for
    a customs classification code specifically, a value that lands on the wrong product line
    is not a rounding error, it is a wrong customs declaration for the RIGHT product with the
    WRONG code and the WRONG product with none at all.

    Asked for more than PER_ROW_BATCH lines at a time it splits the LINES into batches and
    asks once per batch, every batch reading the same documents. One reply carrying 144
    answers does not fit in a sane token cap: it was cut off mid-JSON, json.loads threw, and
    the except below turned that into 144 empty strings - a whole invoice reading "no CTH
    printed on this document" when the document had an HTS CODE column on every page. Found
    on JOB-FC08FF, where all 144 lines came back blank against an invoice that plainly
    showed them.

    Batching rather than only raising the cap, because a bigger number is still a number
    some invoice will exceed, and the failure it produces is silent. It also contains the
    damage: a batch that does fail loses its own lines, not all of them.
    """
    settings = get_settings()
    if not row_context:
        return []
    if len(row_context) > PER_ROW_BATCH:
        out: list[str] = []
        for i in range(0, len(row_context), PER_ROW_BATCH):
            out.extend(compute_custom_field_per_row(
                prompt, documents_text, row_context[i: i + PER_ROW_BATCH],
                records=records, tenant_id=tenant_id, field_label=field_label, images=images,
            ))
        return out
    if not settings.openai_api_key:
        return [""] * len(row_context)
    try:
        resp = create_chat_completion_with_retry(
            # Not 45. Reading a batch of lines out of a long invoice is a far bigger request
            # than the single-value calls that number was chosen for - the whole document goes
            # up with every batch. On JOB-FC08FF two batches of a 144-line invoice overran 45s,
            # and an overrun lands in the except below, which returns a blank for every line in
            # the batch: 100 product lines reading "no CTH printed on this document" against an
            # invoice with an HTS CODE column on every page, with nothing on screen to say a
            # call had failed at all.
            timeout=300 if images else 180,
            tenant_id=tenant_id,
            # Scaled to the batch actually being asked for, with room to spare. A reply that
            # hits this cap is cut off mid-JSON and becomes a blank answer for every line in
            # the batch, so the margin is deliberately generous rather than tight.
            # (temperature=0 - gpt-5-mini, with its larger reasoning budget, when reading images)
            **_ai_field_model(images, max_tokens=max(1500, min(12000, 80 * len(row_context) + 500))),
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You compute ONE field for EACH of this job's own product lines, "
                        "following an instruction that describes what to look for. You are "
                        "given the instruction, the exact list of product lines to answer for "
                        "(each already carrying whatever this job's own extraction already "
                        "found for it - a part code, a description, a quantity - use these to "
                        "recognise which physical row on the document a line refers to), one "
                        "JSON record per uploaded document, and the raw text behind them.\n\n"
                        "You MUST return exactly one answer per line in row_context, in the "
                        "SAME order, even when a line has nothing to report - use an empty "
                        "string for that line rather than omitting it. The number of answers "
                        "you return must equal the number of lines given, always. Never invent "
                        "a value, never reuse one line's answer for another, and never answer "
                        "from a reference sheet or prior knowledge - only from what a document "
                        "actually, visibly states for that exact line.\n\n"
                        "COUNT THE LINES YOU WERE GIVEN AND STOP THERE. The document may well "
                        "list MORE rows than you have been asked about - you are given one "
                        "slice of this job's lines at a time, while the text behind them is "
                        "always the whole document. Answer for the lines in row_context and "
                        "nothing else: do not continue down the document past the last one, "
                        "and do not pad the list out to the number of rows the document "
                        "happens to have.\n\n"
                        'Reply with JSON: {"answers": {"<row>": "<value>", ...}} - ONE entry '
                        "for every row number in row_context, using that row's own number from "
                        "row_context as the key, exactly as given. A row with nothing to report "
                        "gets an empty string, never a missing key. Never add a key for a row "
                        "you were not asked about."
                    ),
                },
                {
                    "role": "user",
                    "content": _user_content(
                        _instruction(prompt, field_label)
                        + f"Product lines to answer for, in order ({len(row_context)} line(s)):\n"
                        f"{json.dumps(row_context, ensure_ascii=False)}\n\n"
                        + (f"Documents on this job ({len(records)} record(s), all of them):\n"
                           f"{json.dumps(records, ensure_ascii=False)}\n\n" if records else "")
                        + f"Raw document text (supporting evidence, may be shortened):\n"
                        + documents_text[:40000], images),
                },
            ],
        )
        if resp.choices[0].finish_reason == "length":
            # Say it plainly. This used to surface only as a JSON parse error in the except
            # below, which reads as a model glitch rather than "the answer did not fit" - and
            # the values it produces, blanks for every line, look exactly like a document that
            # genuinely carries no such field.
            logger.warning(
                "compute_custom_field_per_row: the reply hit the token cap and was cut off - "
                "%d line(s) in this batch will come back blank", len(row_context),
            )
        data = json.loads(resp.choices[0].message.content or "{}")
        answers = data.get("answers")
        if isinstance(answers, dict):
            # Keyed by the row's OWN number, which is what makes this safe. A flat list had to
            # be exactly the right length in exactly the right order or every value after the
            # mistake landed on the wrong product - and asking for a 144-element array sent the
            # model into a repetition loop that ran past any token cap and returned nothing at
            # all. Keys give it somewhere to stop, let an extra answer be ignored instead of
            # shifting anything, and make a missing one simply blank for THAT line.
            return [str(answers.get(str(r.get("row")), "") or "").strip() for r in row_context]
        # A model that answered in the older flat shape anyway. Same defensive padding as
        # before: pad short replies at the END (where an overlooked last line would fall) and
        # truncate long ones, so an off-by-one never shifts an earlier correct answer along.
        values = data.get("values", [])
        if not isinstance(values, list):
            values = []
        out = [str(v).strip() for v in values]
        if len(out) < len(row_context):
            out = out + [""] * (len(row_context) - len(out))
        elif len(out) > len(row_context):
            out = out[: len(row_context)]
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("compute_custom_field_per_row failed: %s", exc)
        return [""] * len(row_context)


def suggest_field_mapping(
    element_label: str,
    element_options: list[str] | None,
    candidate_fields: list[str],
    tenant_id: str | None = None,
) -> dict:
    """When the Super Admin touches an ERP input, guess which template data field
    belongs in it (and, for a dropdown, which option matches). Returns:
      {"field": <best candidate or null>, "confidence": "high|medium|low",
       "option": <best matching <select> option or null>, "reason": str}
    Degrades to a cheap string-overlap heuristic if OpenAI is unavailable."""
    settings = get_settings()

    def _heuristic() -> dict:
        lab = (element_label or "").lower()
        best, score = None, 0.0
        for f in candidate_fields:
            toks = set(f.lower().replace("_", " ").split())
            if not toks:
                continue
            hit = sum(1 for t in toks if t in lab)
            s = hit / len(toks)
            if s > score:
                best, score = f, s
        opt = None
        if element_options:
            for o in element_options:
                if best and best.replace("_", " ").lower() in o.lower():
                    opt = o
                    break
        return {
            "field": best if score >= 0.5 else None,
            "confidence": "medium" if score >= 0.75 else "low",
            "option": opt,
            "reason": "matched by label word overlap" if best else "no confident match",
        }

    if not settings.openai_api_key or not candidate_fields:
        return _heuristic()
    try:
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=200,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You map an ERP web form input to one of the available extracted "
                        "document fields. Given the input's on-screen label and the list of "
                        "field names, pick the single best field (or null if none fits). If the "
                        "input is a dropdown, also pick the option that best matches. Reply with "
                        "JSON: {\"field\": <field name or null>, \"confidence\": "
                        "\"high|medium|low\", \"option\": <option text or null>, "
                        "\"reason\": <short>}."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Input label/context: {element_label or '(no label)'}\n"
                        f"Dropdown options: {element_options if element_options else '(not a dropdown)'}\n"
                        f"Available fields: {candidate_fields}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        field = data.get("field")
        if field is not None and field not in candidate_fields:
            field = None  # never invent a field name
        return {
            "field": field,
            "confidence": data.get("confidence") or "low",
            "option": data.get("option"),
            "reason": data.get("reason") or "",
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("field-mapping suggestion failed, using heuristic: %s", exc)
        return _heuristic()


def ai_choose_action(
    goal: str, elements: list[dict], values: dict[str, str] | None = None,
    tenant_id: str | None = None,
) -> dict:
    """Pick which on-screen element to click to achieve a goal. Given a natural-language
    goal (e.g. "an 'already logged in — continue?' dialog appeared; continue the flow")
    and the page's clickable elements, return {"index": int|None, "reason": str}. Used for
    the recorder's AI step AND the self-healing takeover when a recorded element is missing.
    Returns index=None when nothing on the page fits the goal (so the caller can skip)."""
    settings = get_settings()

    def _heuristic() -> dict:
        g = (goal or "").lower()
        # crude keyword affinity toward continue/yes/ok/submit vs the goal text
        for i, e in enumerate(elements):
            t = (e.get("text") or "").lower()
            if t and (t in g or g in t):
                return {"index": i, "reason": f"text match: {e.get('text')}"}
        for kw in ("continue", "yes", "ok", "proceed", "confirm", "submit", "next"):
            if kw in g:
                for i, e in enumerate(elements):
                    if kw in (e.get("text") or "").lower():
                        return {"index": i, "reason": f"keyword '{kw}' match"}
        return {"index": None, "reason": "no confident match"}

    if not settings.openai_api_key or not elements:
        return _heuristic()
    try:
        listing = "\n".join(
            f"{i}: <{e.get('tag')}> \"{(e.get('text') or '').strip()}\"" for i, e in enumerate(elements)
        )
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=150,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You drive a web-automation flow. The flow hit a screen and needs to "
                        "decide which element to click to reach the goal. You are given the goal "
                        "and a numbered list of the clickable elements currently on the page. "
                        "Choose the single best element to click. Reply with JSON: "
                        '{"index": <number of the element to click, or null if none fits>, '
                        '"reason": <short>}. Prefer the safe action that continues the flow.'
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\n"
                        + (f"Job data: {json.dumps(values, ensure_ascii=False)}\n" if values else "")
                        + f"Clickable elements:\n{listing}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        idx = data.get("index")
        if isinstance(idx, int) and 0 <= idx < len(elements):
            return {"index": idx, "reason": data.get("reason") or ""}
        return {"index": None, "reason": data.get("reason") or "AI found no matching element"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_choose_action failed, using heuristic: %s", exc)
        return _heuristic()


def resolve_ai_value(
    prompt: str, values: dict[str, str], options: list[str] | None = None,
    tenant_id: str | None = None,
) -> str:
    """Evaluate an AI rule at ERP-entry time. The Super Admin wrote a natural-language
    condition (e.g. "if the mode of transport is sea put SEA, otherwise AIR"); given the
    job's extracted field values, return the single value to type/select. For a dropdown,
    the answer is constrained to one of `options`."""
    settings = get_settings()
    if not settings.openai_api_key:
        # No AI available — best effort: if the prompt names an option, use it; else blank.
        if options:
            for o in options:
                if o.lower() in (prompt or "").lower():
                    return o
        return ""
    try:
        opt_line = (
            f"\nThe field is a dropdown. Your answer MUST be exactly one of these options: {options}."
            if options
            else ""
        )
        resp = create_chat_completion_with_retry(
            timeout=20,
            tenant_id=tenant_id,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=120,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You fill one field of an ERP form by following a rule the operator's "
                        "supervisor wrote. You are given the rule and the document data extracted "
                        "for this job. Apply the rule and return the exact value to enter. "
                        'Reply with JSON: {"value": <string>}. Return only the value itself — no '
                        "labels, units unless the rule asks, or explanation." + opt_line
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Rule: {prompt}\n"
                        f"Extracted job data (field -> value): {json.dumps(values, ensure_ascii=False)}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        val = str(data.get("value", "")).strip()
        if options and val and val not in options:
            # snap to the closest option by case-insensitive containment
            for o in options:
                if o.lower() == val.lower() or val.lower() in o.lower() or o.lower() in val.lower():
                    return o
            # Nothing matched. Returning the answer anyway put a value into a dropdown that
            # does not contain it - the docstring promised the opposite. A blank leaves the
            # field empty, which the value check after the step catches and reports; an
            # off-list string looks like it worked and silently is not there.
            logger.warning(
                "AI rule answered %r, which is not one of the dropdown options %r - "
                "leaving the field blank rather than entering it", val, options,
            )
            return ""
        return val
    except Exception as exc:  # noqa: BLE001
        logger.warning("AI rule resolution failed: %s", exc)
        return ""


def build_field_profile(
    field_name: str,
    anchor_term: str | None,
    value_text: str | None,
    document_type: str,
    correction_prompt: str | None = None,
) -> FieldProfile:
    """Generate the extraction profile for a marked field. `correction_prompt` (from the
    training loop) is folded in as an extra instruction when present."""
    settings = get_settings()
    fallback = _fallback(field_name, anchor_term, value_text)
    if not settings.openai_api_key:
        return fallback

    correction_line = (
        f"\nA human reviewer added this correction guidance: {correction_prompt}"
        if correction_prompt
        else ""
    )
    try:
        resp = create_chat_completion_with_retry(
            timeout=30,
            model=settings.openai_model,
            # Pinned: these are transcription tasks, not creative ones. At the API default
            # (1.0) the same document yielded CH20261122 as "CH20231182" and 6/12/2026 as
            # "2026-12-12", and repeat runs scored differently on identical input.
            temperature=0,
            max_tokens=400,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You configure a document-extraction pipeline. Given a field the user "
                        "marked on a sample document, return a JSON object that lets the pipeline "
                        "find that same field on OTHER documents that may caption it differently. "
                        "Keys: "
                        '"anchor_variations" (array of the caption/label strings this field '
                        "commonly appears under across real-world documents of this type — be "
                        "thorough, include abbreviations and synonyms), "
                        '"semantic_description" (one sentence: what the value means), '
                        '"value_format_hint" (the typical shape/format of the value), '
                        '"extraction_prompt" (one instruction telling an LLM how to locate and '
                        "return ONLY the raw value, matching by meaning when no known caption "
                        "appears). Reply with the JSON object only."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Document type: {document_type}\n"
                        f"Field name: {field_name}\n"
                        f"Caption I marked it next to: {anchor_term or '(none detected)'}\n"
                        f"Example value I marked: {value_text or '(unreadable)'}"
                        f"{correction_line}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        variations = data.get("anchor_variations") or fallback.anchor_variations
        if isinstance(variations, str):
            variations = [variations]
        # Always keep the actually-observed caption in the list.
        if anchor_term and anchor_term not in variations:
            variations = [anchor_term, *variations]
        return FieldProfile(
            anchor_variations=[str(v) for v in variations],
            semantic_description=data.get("semantic_description") or fallback.semantic_description,
            value_format_hint=data.get("value_format_hint") or fallback.value_format_hint,
            extraction_prompt=data.get("extraction_prompt") or fallback.extraction_prompt,
        )
    except Exception as exc:  # noqa: BLE001 — any API/parse failure degrades to fallback
        logger.warning("OpenAI profile generation failed, using fallback: %s", exc)
        return fallback
