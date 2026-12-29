"""Auto ERP Submission: choosing a master value when nobody is there to pick it.

On the job screen an operator picks the ERP Importer Name from the Importer master, then one of
its branches. In auto mode (app/core/auto_erp.py) the system picks instead:

  * Importer name - the Document Importer Name (the "Consignee" read off the documents) matched
    against the master: first an exact match once company words are normalised ("Pvt. Ltd." =
    "PRIVATE LIMITED"), preferring the job's importer country; when several names are close the
    AI chooses among the closest few; nothing close = left blank.
  * Quotation name - the Document Quotation Name (the forwarder read off the documents) matched
    the same way against the customer's quotation list; a forwarder's overseas office (e.g.
    "Expeditors International (UK) BFS") may be billed through its Indian company.
  * A branch (importer or quotation) - the only one, else the one naming the job's branch
    (Bangalore), else the AI chooses using the consignee address on the document, else the first.
  * Junk rows ("." and the like) are never chosen. A number-only code ("0", "4") is a real value: many
    importers' only ERP branch is "0" (19 Dec 2026: Big Bang Boom, Yushin India were sent "NA").

Auto ERP sends as many jobs as it can and 4S corrects a wrong pick in the ERP (the user, 19 Dec 2026), so for
the importer name the search is wide: every company word of the document's name is looked for (a typo like
"AMALGAMTION" still meets "AMALGAMATIONS", initials like "ASP" meet "ADVANCED STERILIZATION PRODUCTS"), and when
nothing is sure enough the NEAREST name of the importer's country is taken (nearest_names) - never the first name
of the whole list, which sent a Chinese supplier with no Indian branch and made the ERP refuse the job.
"""
from __future__ import annotations

import difflib
import json
import logging
import re

logger = logging.getLogger(__name__)

_WORDS = {
    "PVT": "PRIVATE", "PRIV": "PRIVATE", "PTE": "PRIVATE", "LTD": "LIMITED", "LIMITE": "LIMITED",
    "CO": "COMPANY", "COMP": "COMPANY", "CORP": "CORPORATION", "INTL": "INTERNATIONAL",
    "INT": "INTERNATIONAL", "INC": "INCORPORATED", "MFG": "MANUFACTURING", "TECH": "TECHNOLOGIES",
    "SOLN": "SOLUTION", "SOLUTIONS": "SOLUTION", "TECHNOLOGY": "TECHNOLOGIES", "&": "AND",
}
_DROP = {"THE", "M/S", "MS", "MESSRS"}


def is_junk(value: str | None) -> bool:
    """"." / "-" / "N/A"-style rows that exist in the masters but name nothing. A number-only code ("0", "4")
    is real - the ERP's branch "0" is often an importer's only branch."""
    v = (value or "").strip()
    if re.fullmatch(r"\d+", v):
        return False
    return not re.search(r"[A-Za-z0-9]{2,}", v) or v.upper() in {"NA", "N/A", "NIL", "NONE", "TBA"}


def norm_company(name: str | None) -> str:
    s = (name or "").upper().replace("&", " & ")
    s = re.sub(r"[^A-Z0-9& ]+", " ", s)
    words = [_WORDS.get(w, w) for w in s.split() if w not in _DROP]
    return " ".join(words)


# Words every company name carries - they say nothing about which company it is.
_GENERIC = {"PRIVATE", "LIMITED", "COMPANY", "CORPORATION", "INCORPORATED", "INDIA", "AND", "OF", "LLP", "THE",
            "PLC", "GMBH", "SA", "AG", "BV"}


def _distinct(norm: str) -> list[str]:
    return [w for w in norm.split() if w not in _GENERIC and len(w) > 1]


def _word_like(a: str, b: str) -> bool:
    """The same word, or one typed a little differently (AMALGAMTION / AMALGAMATIONS)."""
    return a == b or (len(a) >= 5 and len(b) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85)


def _initials_hit(target: str, cand: str) -> bool:
    """A short word of the document's name is the initials of the master name (ASP = ADVANCED
    STERILIZATION PRODUCTS)."""
    words = _distinct(cand)
    letters = "".join(w[0] for w in words)
    return any(2 <= len(t) <= 5 and t.isalpha() and len(words) >= len(t) and letters.startswith(t)
               for t in _distinct(target))


def _related(target: str, cand: str) -> bool:
    """Worth comparing at all: a company word in common (typos allowed), or the initials."""
    td, cd = _distinct(target), _distinct(cand)
    return any(_word_like(t, c) for t in td for c in cd) or _initials_hit(target, cand)


def _score(a: str, b: str) -> float:
    """How alike two normalised names are: character similarity, pulled down when the words
    differ (JUNIPER NETWORKS INC vs JUNIPER NETWORKS SOLUTION INDIA)."""
    if not a or not b:
        return 0.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    wa, wb = set(a.split()), set(b.split())
    words = len(wa & wb) / max(len(wa | wb), 1)
    return 0.6 * ratio + 0.4 * words


def ai_choose(question: str, candidates: list[str], tenant_id: str | None) -> int | None:
    """Ask the AI to pick one candidate. Returns its index, or None when it says none fits or
    the AI cannot be reached (the caller then falls back)."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry

    listed = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(candidates))
    prompt = (f"{question}\n\nOptions:\n{listed}\n\n"
              'Return JSON {"choice": <option number, or 0 if none of them is right>, "reason": "short"}')
    try:
        resp = create_chat_completion_with_retry(
            timeout=30, tenant_id=tenant_id, model=get_settings().openai_model, max_tokens=150,
            temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}])
        n = int(json.loads(resp.choices[0].message.content or "{}").get("choice") or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("auto ERP: AI choice failed - %s", exc)
        return None
    return n - 1 if 1 <= n <= len(candidates) else None


def match_name(doc_name: str | None, options: list[dict], country: str | None = None,
               tenant_id: str | None = None, *, question: str | None = None) -> tuple[str | None, str]:
    """(master value, how it was chosen) for a company name read off the documents.
    options: [{"value", "match_values": [name, country, ...]}] as the reference list gives them."""
    target = norm_company(doc_name)
    if not target:
        return None, ""
    want_country = (country or "").strip().upper()
    rows = [(o["value"], ((o.get("match_values") or [None, None])[1] or "").strip().upper())
            for o in options if o.get("value") and not is_junk(o["value"])]

    def by_country(vals):
        same = [v for v, c in vals if want_country and c == want_country]
        return same[0] if same else vals[0][0]

    exact = [(v, c) for v, c in rows if norm_company(v) == target]
    if exact:
        return by_country(exact), "exact match"
    if question is None:
        # An importer renamed in the ERP: its old name stays the key of a row that gives the new one
        # (master_data_importer._keep_former_name), so papers still printing the old name find it.
        former = [(o["value"], ((o.get("match_values") or [None, None])[1] or "").strip().upper())
                  for o in options if o.get("value") and not is_junk(o["value"])
                  and norm_company((o.get("match_values") or [None])[0]) == target]
        if former:
            return by_country(former), "its earlier name in the master"

    scored: dict[str, float] = {}
    for v, c in rows:
        n = norm_company(v)
        if not _related(target, n):
            continue
        s = _score(target, n) + (0.05 if want_country and c == want_country else 0)
        if _initials_hit(target, n):
            s = max(s, 0.75)
        scored[v] = max(scored.get(v, 0), s)
    top = sorted(scored.items(), key=lambda kv: -kv[1])[:6]
    top = [(v, s) for v, s in top if s >= 0.5]
    if not top:
        return None, ""
    if top[0][1] >= 0.92 and (len(top) == 1 or top[0][1] - top[1][1] >= 0.08):
        return top[0][0], "close match"
    pick = ai_choose(
        question.format(doc_name=doc_name) if question else (
            f'A customs document names the importer "{doc_name}"'
            + (f" (country {want_country})" if want_country else "")
            + ". Which of these entries in the ERP's importer list is the SAME company? "
              "Different countries or different legal entities are not the same company."),
        [v for v, _ in top], tenant_id)
    if pick is not None:
        return top[pick][0], "AI match"
    return None, ""


def nearest_names(targets: list[str], options: list[dict], country: str | None = None) -> list[tuple[str, float, str]]:
    """Every master name ranked by how near it is to any of the document's names: [(value, score, the document
    name it is nearest to)], best first. Names of the importer's own country come first (an Indian consignee is
    never a Chinese supplier); without any, the whole list. The last resort of Auto ERP - the pick is flagged
    "check it in the ERP"."""
    want = (country or "").strip().upper()
    rows = [(o["value"], ((o.get("match_values") or [None, None])[1] or "").strip().upper())
            for o in options if o.get("value") and not is_junk(o["value"])]
    same = [(v, c) for v, c in rows if want and c == want]
    pool = list(dict.fromkeys(v for v, _ in (same or rows)))
    best: dict[str, tuple[float, str]] = {}
    for t in targets:
        tn = norm_company(t)
        if not _distinct(tn):
            continue        # nothing but company words ("PRIVATE LIMITED") - not a name to go near
        td = " ".join(_distinct(tn))
        for v in pool:
            n = norm_company(v)
            # Only the company's own words count: "ASP INDIA PVT LTD" is not near "ISPT INDIA PRIVATE LIMITED"
            # for sharing "INDIA PRIVATE LIMITED" (19 Dec 2026, JOB-407D75).
            s = _score(td, " ".join(_distinct(n)))
            if _initials_hit(tn, n):
                s = max(s, 0.75)
            if s > best.get(v, (0.0, ""))[0]:
                best[v] = (s, t)
    return sorted(((v, s, t) for v, (s, t) in best.items()), key=lambda x: -x[1])


# Words of a pre-alert subject that are not the company (19 Dec 2026, kamatchi@: "Tomorrow Landing - DHL AWB NO -
# 5038207392 - AMALGAMTION VALEO", "22G0590255/ADVANCED STERILIZATION PRODUCTS/HB# 4071901838/MB# 235-7880").
_SUBJECT_WORDS = {
    "RE", "FW", "FWD", "PRE", "ALERT", "PREALERT", "ADVICE", "ADVISE", "AWB", "HAWB", "MAWB", "HB", "MB", "HBL",
    "MBL", "BL", "NO", "NUMBER", "DHL", "CARGO", "LANDING", "LANDED", "TODAY", "TOMORROW", "MONDAY", "TUESDAY",
    "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY", "SHIPMENT", "ARRIVAL", "NOTICE", "CLEARANCE",
    "DOCUMENTS", "DOCS", "AIR", "IMPORT", "CHENNAI", "MAA", "NEED", "CHECKLIST", "URGENT", "TOP", "AND", "FOR",
    "OF", "ETA", "ETD", "FLIGHT", "DETAILS", "INVOICE", "COPY", "MOOWR", "DTA", "SEZ",
}


def name_from_subject(subject: str | None) -> str:
    """The company a pre-alert subject names, or "": its parts (split at - / | # // :) without numbers, dates
    and shipment words, the longest one left."""
    text = re.sub(r"\s*[\r\n]+\s*", " ", subject or "")          # a folded subject is one line
    text = re.sub(r"^\s*((re|fw|fwd)\s*:\s*)+", "", text, flags=re.IGNORECASE)
    best = ""
    for part in re.split(r"\s-\s|/|\||#|:|\s{3,}", text):
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z&.'()-]*", part)
                 if not all(p in _SUBJECT_WORDS for p in re.split(r"[-.()]", w.upper()) if p)]
        if not words or re.search(r"\d{5,}", "".join(words)):
            continue
        cand = " ".join(words).strip(" .-")
        if not _distinct(norm_company(cand)):
            continue        # "PRIVATE LIMITED" alone names no company
        if len(re.sub(r"[^A-Za-z]", "", cand)) >= 4 and len(cand) > len(best):
            best = cand
    return best[:120]


def pick_branch(options: list[str], *, job_branch: str | None = None, address: str | None = None,
                company: str | None = None, tenant_id: str | None = None) -> tuple[str | None, str]:
    """(branch, how) among a master entry's branches."""
    opts = [o for o in dict.fromkeys(options) if o and not is_junk(o)]
    if not opts:
        return None, ""
    if len(opts) == 1:
        return opts[0], "only branch"
    jb = (job_branch or "").strip().upper()
    if jb:
        named = [o for o in opts if jb in o.upper()]
        if named:
            return named[0], f"names the job branch {job_branch}"
    if (address or "").strip():
        pick = ai_choose(
            f'The importer{f" {company}" if company else ""} has these branches in the ERP. The '
            f'consignee address on the shipment documents is:\n"{address.strip()}"\n'
            f'{f"The job is handled at the {job_branch} branch. " if job_branch else ""}'
            "Which branch is this address (same city or state)?", opts, tenant_id)
        if pick is not None:
            return opts[pick], "AI from the consignee address"
    return opts[0], "first branch"


QUOTATION_QUESTION = (
    'The shipment documents name the freight forwarder "{doc_name}". The options are the '
    "customs broker's own customers (the companies it bills). Which option is this forwarder? "
    "A forwarder's office abroad (UK, US, ...) counts as its Indian company in the list, but a "
    "different forwarder group never does - answer 0 if none is the same group."
)
