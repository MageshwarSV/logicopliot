"""WhatsApp Cloud API - Meta's official WhatsApp Business Platform, from Cargora's own number.

Everything comes from Settings (the server's .env, WHATSAPP_*): nothing is hardcoded, and the
access token, app secret and verify token are never logged, returned or shown.

connection_status()  GET /{phone-number-id}: display name, number, status, quality - only those.
verify_subscription()  Meta's webhook handshake (hub.verify_token).
verify_signature()     X-Hub-Signature-256 = HMAC-SHA256(app secret, raw body).
process_webhook()      status updates (sent / delivered / read / failed), each recorded once,
                       with Meta's pricing copied onto the message for per-tenant billing.
send_template()        an approved template message to one person, with retries for temporary
                       errors and rate limits. While WHATSAPP_CLOUD_LIVE is false it sends ONLY
                       to WHATSAPP_TEST_RECIPIENTS.
upload_media()         a picture to Meta (/{phone-number-id}/media) - its media id.
send_image_template()  a template with a picture header and body values: every refusal (not set
                       up, bad number, test mode) and the dedupe check come BEFORE the upload.
clean_param()          a body value as Meta accepts it: no new lines / tabs, at most 4 spaces in a
                       row, cut to a length.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.wa_cloud import WaCloudMessage, WaCloudStatusEvent

logger = logging.getLogger(__name__)

# How far a message has got. A late or repeated webhook never moves it backwards.
RANK = {"queued": 0, "accepted": 1, "sent": 2, "delivered": 3, "read": 4}
STATUSES = ("sent", "delivered", "read", "failed")

# Meta error codes worth trying again (the rest - bad template, bad number, no permission - are not).
RATE_LIMIT_CODES = {4, 80007, 130429, 131056}           # app / account / throughput / pair rate limits
TEMPORARY_CODES = {1, 2, 131000, 131016, 133004}         # unknown, service, generic, overloaded, unavailable
MAX_ATTEMPTS = 4
# A template body may be 1,024 characters with its values; one value is kept well under that.
PARAM_MAX = 300


class WaCloudError(Exception):
    def __init__(self, message: str, *, code: str = "", retry: bool = False, wait: float | None = None):
        super().__init__(message)
        self.code = code
        self.retry = retry
        self.wait = wait


class WaCloudBlocked(WaCloudError):
    """A send refused by Cargora itself (not set up, or a number outside the test list)."""


def configured() -> bool:
    st = get_settings()
    return bool(st.whatsapp_access_token and st.whatsapp_phone_number_id)


def digits(phone: str) -> str:
    return "".join(ch for ch in (phone or "") if ch.isdigit())


def masked(phone: str) -> str:
    d = digits(phone)
    return f"…{d[-4:]}" if d else ""


def test_recipients() -> set[str]:
    return {digits(p) for p in (get_settings().whatsapp_test_recipients or "").split(",") if digits(p)}


def _url(path: str) -> str:
    st = get_settings()
    return f"{st.whatsapp_graph_base.rstrip('/')}/{api_version()}/{path.lstrip('/')}"


def api_version() -> str:
    """The .env's version, or the code default when the line is there but empty."""
    from app.core.config import Settings

    return (get_settings().whatsapp_graph_api_version or "").strip() or Settings.model_fields["whatsapp_graph_api_version"].default


def _headers() -> dict:
    return {"Authorization": f"Bearer {get_settings().whatsapp_access_token}"}


def _meta_error(resp: httpx.Response) -> tuple[int | None, str]:
    """Meta's error code and a short title. Meta's messages never echo the token, but keep it short."""
    try:
        err = (resp.json() or {}).get("error") or {}
    except ValueError:
        return None, f"HTTP {resp.status_code}"
    code = err.get("code")
    title = err.get("error_user_title") or err.get("message") or f"HTTP {resp.status_code}"
    details = ((err.get("error_data") or {}).get("details") or err.get("error_user_msg") or "")
    if details and details not in title:
        title = f"{title} - {details}"
    title = title[:300]
    return (int(code) if isinstance(code, (int, str)) and str(code).isdigit() else None), title


# --- connection check ------------------------------------------------------------------------

def connection_status(client: httpx.Client | None = None) -> dict:
    """Only display name, number and status / quality. Never the ids' secrets or the token."""
    if not configured():
        return {"configured": False, "connected": False, "error": "WhatsApp Cloud API is not set up on this server"}
    st = get_settings()
    own = client is None
    client = client or httpx.Client(timeout=15)
    try:
        fields = "display_phone_number,verified_name,quality_rating,status,name_status"
        resp = client.get(_url(st.whatsapp_phone_number_id), params={"fields": fields}, headers=_headers())
        if resp.status_code == 400 and _meta_error(resp)[0] == 100:
            # A field this version does not offer - ask for the default ones only.
            resp = client.get(_url(st.whatsapp_phone_number_id),
                              params={"fields": "display_phone_number,verified_name,quality_rating"},
                              headers=_headers())
        if resp.status_code != 200:
            code, title = _meta_error(resp)
            return {"configured": True, "connected": False, "error": f"Meta said: {title}" + (f" (code {code})" if code else "")}
        data = resp.json() or {}
        return {
            "configured": True,
            "connected": True,
            "display_name": data.get("verified_name") or "",
            "number": data.get("display_phone_number") or "",
            "status": data.get("status") or "",
            "quality": data.get("quality_rating") or "",
            "name_status": data.get("name_status") or "",
            "api_version": api_version(),
            "live": bool(st.whatsapp_cloud_live),
        }
    except httpx.HTTPError as exc:
        return {"configured": True, "connected": False, "error": f"Could not reach Meta ({type(exc).__name__})"}
    finally:
        if own:
            client.close()


# --- webhook ---------------------------------------------------------------------------------

def verify_subscription(mode: str | None, token: str | None, challenge: str | None) -> str | None:
    """The challenge to echo back when Meta's verify token matches ours; None otherwise."""
    expected = get_settings().whatsapp_webhook_verify_token
    if mode == "subscribe" and expected and token and hmac.compare_digest(token, expected) and challenge is not None:
        return challenge
    return None


def verify_signature(raw: bytes, header: str | None) -> bool:
    secret = get_settings().whatsapp_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[len("sha256="):], expected)


def _ts(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return None


def _apply_status(db: Session, st: dict) -> str:
    """One status object from a webhook. Returns new / duplicate / skipped."""
    wamid = str(st.get("id") or "")
    status = str(st.get("status") or "").lower()
    if not wamid or status not in STATUSES:
        return "skipped"
    key = f"{wamid}:{status}:{st.get('timestamp') or ''}"[:300]
    if db.query(WaCloudStatusEvent.id).filter(WaCloudStatusEvent.event_key == key).first():
        return "duplicate"
    msg = db.query(WaCloudMessage).filter(WaCloudMessage.wamid == wamid).first()
    pricing = st.get("pricing") if isinstance(st.get("pricing"), dict) else None
    errors = st.get("errors") if isinstance(st.get("errors"), list) else None
    when = _ts(st.get("timestamp"))
    try:
        with db.begin_nested():
            db.add(WaCloudStatusEvent(event_key=key, wamid=wamid, tenant_id=msg.tenant_id if msg else None,
                                      status=status, occurred_at=when, pricing=pricing, errors=errors))
    except IntegrityError:
        return "duplicate"          # the same webhook arriving twice at the same moment
    if msg is None:
        return "new"                # a message sent from somewhere else (e.g. Meta's own test tool)
    if status == "failed":
        if RANK.get(msg.status, 0) < RANK["delivered"]:
            msg.status, msg.status_at = "failed", when
            first = (errors or [{}])[0] or {}
            msg.error_code = str(first.get("code") or "")[:40]
            msg.error_title = str(first.get("title") or first.get("message") or "")[:300]
    elif msg.status == "failed":
        if status in ("delivered", "read"):     # it reached the phone after all
            msg.status, msg.status_at = status, when
    elif RANK[status] > RANK.get(msg.status, 0):
        msg.status, msg.status_at = status, when
    if pricing:
        msg.pricing_category = str(pricing.get("category") or msg.pricing_category)[:40]
        msg.pricing_model = str(pricing.get("pricing_model") or msg.pricing_model)[:40]
        msg.pricing_type = str(pricing.get("type") or msg.pricing_type)[:40]
        if "billable" in pricing:
            msg.billable = bool(pricing.get("billable"))
    conv = st.get("conversation") if isinstance(st.get("conversation"), dict) else None
    if conv and conv.get("id"):
        msg.conversation_id = str(conv["id"])[:200]
    return "new"


def process_webhook(db: Session, payload: dict) -> dict:
    """Every status update in one webhook body. Incoming messages are only counted - Cargora's
    number is send-only, and their text is not stored."""
    counts = {"new": 0, "duplicate": 0, "skipped": 0, "incoming": 0}
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return counts
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            for st in value.get("statuses") or []:
                if isinstance(st, dict):
                    counts[_apply_status(db, st)] += 1
            counts["incoming"] += len(value.get("messages") or [])
    db.commit()
    return counts


# --- sending ---------------------------------------------------------------------------------

def _wait_for(exc: WaCloudError, attempt: int) -> float:
    if exc.wait is not None:
        return min(exc.wait, 120.0)
    base = 10.0 if exc.code and exc.code.isdigit() and int(exc.code) in RATE_LIMIT_CODES else 2.0
    return min(base * (2 ** (attempt - 1)), 120.0)


def _post_once(client: httpx.Client, body: dict) -> str:
    st = get_settings()
    try:
        resp = client.post(_url(f"{st.whatsapp_phone_number_id}/messages"), json=body, headers=_headers())
    except httpx.HTTPError as exc:
        raise WaCloudError(f"Could not reach Meta ({type(exc).__name__})", retry=True) from None
    if resp.status_code == 200:
        msgs = (resp.json() or {}).get("messages") or []
        if msgs and msgs[0].get("id"):
            return str(msgs[0]["id"])
        raise WaCloudError("Meta accepted the request but returned no message id")
    code, title = _meta_error(resp)
    wait = None
    ra = resp.headers.get("retry-after")
    if ra and ra.strip().isdigit():
        wait = float(ra.strip())
    retry = (resp.status_code >= 500 or resp.status_code == 429
             or (code is not None and (code in RATE_LIMIT_CODES or code in TEMPORARY_CODES)))
    raise WaCloudError(title, code=str(code or resp.status_code), retry=retry, wait=wait)


def clean_param(text, limit: int = PARAM_MAX) -> str:
    """A template body value as Meta takes it: no new lines or tabs, never more than 4 spaces in a row,
    no empty value (Meta refuses one), cut to `limit` characters at a word where possible."""
    t = re.sub(r"[\r\n\t]+", " ", str(text or ""))
    t = re.sub(r" {2,}", " ", t).strip()
    if len(t) > limit:
        cut = t[: limit - 1]
        if " " in cut[limit // 2:]:
            cut = cut[: cut.rfind(" ")]
        t = cut.rstrip(" ,;:-") + "…"
    return t or "-"


def _check_recipient(to: str) -> str:
    """Cargora's own refusals - before anything is stored or sent. Returns the number's digits."""
    st = get_settings()
    if not configured():
        raise WaCloudBlocked("WhatsApp Cloud API is not set up on this server")
    number = digits(to)
    if len(number) < 8:
        raise WaCloudBlocked("Give the full number with country code")
    if not st.whatsapp_cloud_live and number not in test_recipients():
        raise WaCloudBlocked("Test mode: this number is not in WHATSAPP_TEST_RECIPIENTS")
    return number


def _existing(db: Session, dedupe_key: str | None) -> WaCloudMessage | None:
    if not dedupe_key:
        return None
    return db.query(WaCloudMessage).filter(WaCloudMessage.dedupe_key == dedupe_key).first()


def _upload_once(client: httpx.Client, path: Path, mime: str) -> str:
    st = get_settings()
    try:
        with open(path, "rb") as fh:
            resp = client.post(_url(f"{st.whatsapp_phone_number_id}/media"), headers=_headers(),
                               data={"messaging_product": "whatsapp", "type": mime},
                               files={"file": (path.name, fh, mime)})
    except httpx.HTTPError as exc:
        raise WaCloudError(f"Could not reach Meta ({type(exc).__name__})", retry=True) from None
    if resp.status_code == 200:
        media_id = (resp.json() or {}).get("id")
        if media_id:
            return str(media_id)
        raise WaCloudError("Meta accepted the upload but returned no media id")
    code, title = _meta_error(resp)
    retry = (resp.status_code >= 500 or resp.status_code == 429
             or (code is not None and (code in RATE_LIMIT_CODES or code in TEMPORARY_CODES)))
    raise WaCloudError(title, code=str(code or resp.status_code), retry=retry)


def upload_media(path: str | Path, *, mime: str = "image/png", client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> str:
    """Upload one file to Meta; its media id (usable in a send for 30 days). Retries temporary errors.
    Raises WaCloudError when Meta refuses it."""
    if not configured():
        raise WaCloudBlocked("WhatsApp Cloud API is not set up on this server")
    path = Path(path)
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return _upload_once(client, path, mime)
            except WaCloudError as exc:
                if not exc.retry or attempt == MAX_ATTEMPTS:
                    raise
                sleep(_wait_for(exc, attempt))
        raise WaCloudError("upload failed")     # not reached
    finally:
        if own:
            client.close()


def send_image_template(db: Session, *, to: str, template: str, image_path: str | Path,
                        body_values: list[str], language: str = "en", tenant_id: str | None = None,
                        purpose: str = "", dedupe_key: str | None = None,
                        client: httpx.Client | None = None,
                        sleep: Callable[[float], None] = time.sleep) -> WaCloudMessage:
    """A template whose header is a picture, with body values {{1}}.. in order. The refusals and the
    dedupe check come first - nothing is uploaded for a number that may not be sent to, or twice."""
    number = _check_recipient(to)
    existing = _existing(db, dedupe_key)
    if existing is not None:
        return existing
    try:
        media_id = upload_media(image_path, client=client, sleep=sleep)
    except WaCloudBlocked:
        raise
    except WaCloudError as exc:
        msg = WaCloudMessage(tenant_id=tenant_id, to_phone=number, template_name=template, language=language,
                             purpose=purpose, dedupe_key=None, status="failed", attempts=0,
                             error_code=exc.code[:40], error_title=f"Picture upload: {exc}"[:300])
        db.add(msg)       # no dedupe key: nothing reached the person, so a later run may try again
        db.commit()
        logger.warning("wa_cloud: picture upload for %s to %s failed (code %s)", template, masked(number), exc.code)
        return msg
    components = [{"type": "header", "parameters": [{"type": "image", "image": {"id": media_id}}]}]
    if body_values:   # a template whose body has no {{n}} takes no body component
        components.append({"type": "body", "parameters": [{"type": "text", "text": clean_param(v)} for v in body_values]})
    return send_template(db, to=number, template=template, language=language, components=components,
                         tenant_id=tenant_id, purpose=purpose, dedupe_key=dedupe_key, client=client, sleep=sleep)


def send_template(db: Session, *, to: str, template: str, language: str = "en",
                  components: list | None = None, tenant_id: str | None = None, purpose: str = "",
                  dedupe_key: str | None = None, client: httpx.Client | None = None,
                  sleep: Callable[[float], None] = time.sleep) -> WaCloudMessage:
    """Send one approved template. Returns the message row (status accepted, or failed).
    Raises WaCloudBlocked when Cargora itself refuses (not set up / not a test number)."""
    number = _check_recipient(to)
    existing = _existing(db, dedupe_key)
    if existing is not None:
        return existing
    msg = WaCloudMessage(tenant_id=tenant_id, to_phone=number, template_name=template, language=language,
                         purpose=purpose, dedupe_key=dedupe_key, status="queued")
    db.add(msg)
    db.commit()

    tpl: dict = {"name": template, "language": {"code": language}}
    if components:
        tpl["components"] = components
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": number,
            "type": "template", "template": tpl}
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            msg.attempts = attempt
            try:
                msg.wamid = _post_once(client, body)
                msg.status, msg.status_at = "accepted", datetime.now(timezone.utc)
                msg.error_code = msg.error_title = ""
                logger.info("wa_cloud: template %s to %s accepted (attempt %d)", template, masked(number), attempt)
                break
            except WaCloudError as exc:
                msg.error_code, msg.error_title = exc.code[:40], str(exc)[:300]
                if not exc.retry or attempt == MAX_ATTEMPTS:
                    msg.status = "failed"
                    logger.warning("wa_cloud: template %s to %s failed (code %s, attempt %d)",
                                   template, masked(number), exc.code, attempt)
                    break
                wait = _wait_for(exc, attempt)
                logger.info("wa_cloud: temporary error %s, retrying in %.0fs", exc.code, wait)
                db.commit()
                sleep(wait)
    finally:
        if own:
            client.close()
    db.commit()
    return msg


# --- command line (on a server: cd backend && venv/bin/python -m app.core.wa_cloud ...) -------

def main(argv: list[str]) -> int:
    """status                          - the connection check
    send <number> [template] [lang] - one template to a number in WHATSAPP_TEST_RECIPIENTS
                                      (default hello_world / en_US, Meta's ready-made template)"""
    import app.db.base  # noqa: F401  (every model registered)
    from app.db.session import SessionLocal

    if not argv or argv[0] not in ("status", "send"):
        print(main.__doc__)
        return 2
    if argv[0] == "status":
        out = connection_status()
        for k in ("configured", "connected", "display_name", "number", "status", "quality",
                  "name_status", "api_version", "live", "error"):
            if k in out:
                print(f"{k:13} {out[k]}")
        return 0 if out.get("connected") else 1
    if len(argv) < 2:
        print(main.__doc__)
        return 2
    template = argv[2] if len(argv) > 2 else "hello_world"
    language = argv[3] if len(argv) > 3 else "en_US"
    db = SessionLocal()
    try:
        msg = send_template(db, to=argv[1], template=template, language=language, purpose="test")
        print(f"{msg.status} to {masked(msg.to_phone)} after {msg.attempts} attempt(s)"
              + (f" - {msg.error_title} (code {msg.error_code})" if msg.status == "failed" else ""))
        return 0 if msg.status == "accepted" else 1
    except WaCloudBlocked as exc:
        print(f"Not sent: {exc}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main(sys.argv[1:]))
