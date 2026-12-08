"""Facts a pre-alert email states in its own words - the master BL, its date, the vessel and voyage - put
into the job's EMPTY fields after extraction (2026-12-08).

Senders often type these in the mail and attach only the house BL, so the documents never show the MBL
(JOB-1DFD22, 8 Dec 2026: "MBL NO: GOSUHCM80714232 / MBL DATE: 02-12-2026" in the body, HBL-only BL attached
- MBL No came out empty, and Container Tracking could not find the IGM by the HBL). The ETA is already read
off the mail the same way (app/core/email_eta.py); this does the rest.

ANCHORED LABELS ONLY - a value is taken only when it is printed right after its label ("MBL NO:", "MB#",
"MASTER BL", "MBL DATE:", "VESSEL:", "VOYAGE:"), in the body or the subject. Free, instant, and it never
guesses: no label, no value. The HOUSE bill is never read here (the documents give it; email_bl.py reads it
off the subject for duplicates).

fill_from_mail(db, job): only fields that are still empty after extraction, whose template label is one
of FIELD_LABELS (compared without case / punctuation, against the field's name and its display label);
value_source = "email", source_note = the mail's own line. What the documents gave always wins. Never raises.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

logger = logging.getLogger(__name__)

# fact -> the template field names it fills (any template; compared normalised)
FIELD_LABELS: dict[str, tuple[str, ...]] = {
    "mbl_no": ("MBL No", "MBL Number", "MBL", "Master BL No", "Master BL Number", "Master Bill of Lading Number",
               "Master Bill of Lading No", "MBL NO."),
    "mbl_date": ("MBL Date", "Master BL Date", "Master Bill of Lading Date"),
    "vessel": ("Vessel Name", "Vessel", "vessel_name"),
    "voyage": ("Voyage", "Voyage No", "Voyage Number", "voyage_number"),
}

_SEP = r"\s*(?:NO\.?|NUMBER|NBR|#)?\s*[:#\-.]*\s*"
_MBL = re.compile(r"(?<![A-Z])(?:M\.?\s?B\.?\s?L\.?|MB\s*#|MASTER\s*B\s*/?\s*L|MASTER\s*BILL(?:\s*OF\s*LADING)?|MBOL)"
                  + _SEP + r"(?!DATE\b|DT\b)([A-Z0-9][A-Z0-9\-]{5,24})", re.I)
_DATE_TXT = r"(\d{1,2}[\-/.\s](?:\d{1,2}|[A-Za-z]{3,9})[\-/.\s]\d{2,4})"
_MBL_DATE = re.compile(r"(?<![A-Z])(?:M\.?\s?B\.?\s?L\.?|MASTER\s*B\s*/?\s*L|MASTER\s*BILL(?:\s*OF\s*LADING)?)\s*"
                       r"(?:DATE|DT)\s*[:\-.]*\s*" + _DATE_TXT, re.I)
_VESSEL = re.compile(r"(?<![A-Z])VESSEL(?:\s*NAME)?\s*[:\-]+\s*([A-Z0-9][A-Z0-9 .\-]{1,40}?)"
                     r"\s*(?:/\s*([A-Z0-9]{2,12})\b|\s*$|\s{2,}|\|)", re.I | re.M)
_VOYAGE = re.compile(r"(?<![A-Z])(?:VOYAGE|VOY)(?:\s*(?:NO\.?|NUMBER))?\s*[:\-]+\s*([A-Z0-9]{2,12})\b", re.I)


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


_LABELS = {fact: {_norm(x) for x in labels} for fact, labels in FIELD_LABELS.items()}


def _date(text: str) -> str:
    """'02-12-2026' / '02/12/2026' / '2-Dec-2026' -> '02-Dec-2026' (day first, Indian documents)."""
    t = re.sub(r"[/.\s]", "-", text.strip())
    for fmt in ("%d-%m-%Y", "%d-%b-%Y", "%d-%B-%Y", "%d-%m-%y", "%d-%b-%y"):
        try:
            return datetime.strptime(t, fmt).strftime("%d-%b-%Y")
        except ValueError:
            continue
    return ""


def _line_of(text: str, start: int) -> str:
    a = text.rfind("\n", 0, start) + 1
    b = text.find("\n", start)
    return " ".join(text[a:b if b >= 0 else len(text)].split())[:200]


def read_facts(subject: str, body: str) -> dict[str, tuple[str, str]]:
    """{fact: (value, the line it was read from)} - only what a label states."""
    out: dict[str, tuple[str, str]] = {}
    for text in (body or "", subject or ""):
        if "mbl_no" not in out:
            for m in _MBL.finditer(text):
                v = m.group(1).strip("-").upper()
                if re.search(r"\d", v) and len(v) >= 6:
                    out["mbl_no"] = (v, _line_of(text, m.start()))
                    break
        if "mbl_date" not in out and (m := _MBL_DATE.search(text)) and (d := _date(m.group(1))):
            out["mbl_date"] = (d, _line_of(text, m.start()))
        if "vessel" not in out and (m := _VESSEL.search(text)):
            name = " ".join(m.group(1).split()).upper()
            if len(name) >= 3 and re.search(r"[A-Z]{3}", name):
                out["vessel"] = (name, _line_of(text, m.start()))
                if m.group(2) and "voyage" not in out:
                    out["voyage"] = (m.group(2).upper(), _line_of(text, m.start()))
        if "voyage" not in out and (m := _VOYAGE.search(text)):
            out["voyage"] = (m.group(1).upper(), _line_of(text, m.start()))
    return out


def mail_of(job_id: str):
    """(subject, body) of the job's original pre-alert mail, or None (a job not made from a mail)."""
    import email
    from email import policy

    from app.core.job_email import job_email_dir

    p = job_email_dir(job_id) / "original.eml"
    if not p.exists():
        return None
    from app.core.email_puller import _body_html_as_text, _body_text

    msg = email.message_from_bytes(p.read_bytes(), policy=policy.compat32)
    body = max(_body_text(msg) or "", _body_html_as_text(msg) or "", key=len)
    return str(msg.get("subject") or ""), body


def fill_from_mail(db, job) -> int:
    """Empty fields the mail states -> filled (value_source "email"). Returns how many. Never raises."""
    try:
        from app.models.field_mark import FieldMark
        from app.models.job import JobFieldValue

        got = mail_of(job.id)
        if not got:
            return 0
        facts = read_facts(*got)
        if not facts:
            return 0
        rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()
        shown = {m.id: m.display_label for m in db.query(FieldMark.id, FieldMark.display_label).filter(
            FieldMark.id.in_({r.mark_id for r in rows if r.mark_id} or {""}))}
        n = 0
        for fv in rows:
            if (fv.corrected_value or "").strip() or (fv.extracted_value or "").strip():
                continue                                   # the documents (or a person) gave a value: theirs wins
            names = {_norm(fv.label_name), _norm(shown.get(fv.mark_id))}
            fact = next((f for f, labels in _LABELS.items() if names & labels and f in facts), None)
            if fact is None:
                continue
            value, line = facts[fact]
            fv.extracted_value = value
            fv.value_source = "email"
            fv.source_note = f"From the pre-alert mail: {line}"[:500]
            n += 1
        if n:
            logger.info("job %s: %d field(s) filled from the pre-alert mail (%s)", getattr(job, "reference", job.id), n,
                        ", ".join(sorted(facts)))
        return n
    except Exception:  # noqa: BLE001 - extraction must finish whatever this does
        logger.exception("could not read facts off the pre-alert mail")
        return 0
