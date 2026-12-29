"""The MBL and container numbers of a DSR's open jobs, found in the customer's own mailboxes (the Mail Intake sources).

Only for a job that has neither (not in the ERP, not on a Cargora job's papers), of a DSR whose "Also look in the
mailboxes" is on (DsrProfile.mail_search). The mails are searched by the job number (subject), the house BL and the
invoice number, and read in this order; the first step that finds something ends it:
  1. text   the mail and the PDFs that carry text - free
  2. ocr    scanned PDFs, read on this server (tesseract) - free
  3. ai     only with mail_search "ai", and only pages whose own OCR text speaks of a BL / arrival notice / container:
            at most AI_PAGES_LOOK a look and AI_PAGES_JOB a job, never the same paper twice. These pages are billed on
            that job (bill_pages).
A mail that names another job is not used. Read only: a mail is never marked read, moved or sent.

What is found is a lead, not yet the DSR's value (container_places.only_checked): a container shows once the LDB site
has it on a trip of that job's dates, or the IGM names it; an MBL shows once ICEGATE has its IGM, or at once when a mail's
own text calls it the MBL.
"""
from __future__ import annotations

import base64
import email
import hashlib
import io
import json
import logging
import re
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email import policy

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MODES = ("off", "free", "ai")
BATCH, PASS_S, BOXES_AT_ONCE = 8, 240, 6
LOOK_AGAIN, AFTER_ERROR = timedelta(hours=12), timedelta(hours=1)
MAILS_PER_KEY, MAX_MAIL = 3, 4_000_000
SCANS_PER_LOOK, PAGES_PER_SCAN, MAX_SCAN = 4, 2, 3_000_000
AI_PAGES_LOOK, AI_PAGES_JOB = 2, 4
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_NO = r"\s*(?:NO|NUMBER|#)?[\s.:#-]{0,5}([A-Z0-9]{9,18})\b"
MBL_TEXT = re.compile(r"(?:\bMBL|\bM\.?\s?B/?L|\bMASTER\s*B/?L|\bM/BL|\bOCEAN\s*B/?L|\bM\s?:)" + _NO)
BL_TEXT = re.compile(r"(?<![A-Z/.])B/?L" + _NO)                      # "BL NO": may be a house BL, ICEGATE decides
CONTAINER = re.compile(r"\b[A-Z]{3}[UJ]\s?-?\d{6}\s?-?\d\b")
JOB_NO = re.compile(r"\b([A-Z]{3}/[A-Z]{2}/\d{3,6})/")
SHIP_PAPER = re.compile(r"LADING|WAYBILL|ARRIVAL|CONTAINER|\bM?BL\b|\bIGM\b|DELIVERY ORDER")
SHIP_FILE = re.compile(r"(?<![a-z])(m?h?bl|lading|arrival|can|do|swb|obl)(?![a-z])")


def flat(text: str) -> str:
    return re.sub(r"\s", "", (text or "").upper())


def keys_of(row, hbl: str = "") -> list[tuple[str, str]]:
    """[(where to search, text)]: the job number in subjects; the house BL and the first two invoice numbers anywhere."""
    out = [("SUBJECT", row.erp_job_no.split("/", 1)[-1])]
    if len(hbl) >= 8:
        out.append(("TEXT", hbl))
    inv = [x for x in re.split(r"[,;\s]+", (row.invoice_no or "").upper()) if len(x) >= 8 and re.search(r"\d{5}", x)]
    out += [("TEXT", x) for x in inv[:2]]
    return [(w, k) for w, k in out if k.isascii() and '"' not in k and "\\" not in k]


# --------------------------------------------------------------------------------------- one mail

def numbers_in(text: str, own: set[str]) -> dict:
    """{"mbl": {..}, "bl": {..}, "containers": {..}} of one text; the job's own house BL / invoice is not an MBL."""
    from app.core.container_places import valid

    up = (text or "").upper()

    def bl(rx) -> set[str]:
        return {x for x in rx.findall(up) if len(re.findall(r"\d", x)) >= 5 and x not in own and not valid(x)}

    mbl = bl(MBL_TEXT)
    return {"mbl": mbl, "bl": bl(BL_TEXT) - mbl, "containers": {n for x in CONTAINER.findall(up) if (n := valid(x))}}


def read_mail(raw: bytes) -> dict:
    """{"id", "subject", "text", "scans": [(file name, bytes)]} - text of the mail and of its PDFs."""
    m = email.message_from_bytes(raw, policy=policy.default)
    body = m.get_body(("plain", "html"))
    subject = " ".join(str(m["subject"] or "").split())
    parts, scans = [subject], []
    if body is not None:
        try:
            parts.append(re.sub(r"<[^>]+>", " ", body.get_content()))
        except (LookupError, UnicodeError, KeyError):
            pass
    for a in m.iter_attachments():
        name = (a.get_filename() or "").lower()
        data = a.get_payload(decode=True) if name.endswith(".pdf") else None
        if not data:
            continue
        text = pdf_text(data)
        if len(text.strip()) >= 60:
            parts.append(text)
        elif len(data) <= MAX_SCAN:
            scans.append((name, data))
    return {"id": str(m["message-id"] or hashlib.md5(raw).hexdigest()), "subject": subject[:300],
            "text": "\n".join(parts), "scans": scans}


def pdf_text(data: bytes) -> str:
    try:
        import pypdf

        return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(data)).pages[:4])
    except Exception:  # noqa: BLE001 - a locked or broken PDF is no text
        return ""


def page_images(data: bytes) -> list[bytes]:
    try:
        import fitz

        with fitz.open(stream=data, filetype="pdf") as d:
            return [d[i].get_pixmap(dpi=170).tobytes("png") for i in range(min(PAGES_PER_SCAN, len(d)))]
    except Exception:  # noqa: BLE001
        return []


def ocr(png: bytes) -> str:
    """One page, one CPU, low priority: the mail server's own work goes first."""
    try:
        return subprocess.run(["nice", "tesseract", "-", "-", "--psm", "6"], input=png, capture_output=True, timeout=25,
                              env={"OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"},
                              ).stdout.decode("utf-8", "ignore")
    except (OSError, subprocess.SubprocessError):
        return ""


def ask_ai(tenant_id: str, pages: list[bytes]) -> dict | None:
    """{"mbl", "containers"} read from the page images; None when the AI could not be asked (nothing is billed then)."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    s = get_settings()
    if not s.openai_api_key:
        return None
    content = [{"type": "text", "text": "Pages of one sea import shipment's papers."}] + [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(p).decode()}} for p in pages]
    try:
        resp = create_chat_completion_with_retry(
            timeout=120, tenant_id=tenant_id, model=s.vision_engine_model,
            **reasoning_safe_chat_params(s.vision_engine_model, temperature=0, max_tokens=300),
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": (
                "Read the shipping line's master bill of lading number (MBL) and the container numbers printed on the pages. "
                "The house BL, booking, invoice, job and seal numbers are not the MBL. Copy exactly what is printed; leave out "
                'what is not there. Reply with JSON: {"mbl": "", "containers": []}')},
                      {"role": "user", "content": content}])
        got = json.loads(resp.choices[0].message.content or "{}")
        return {"mbl": str(got.get("mbl") or ""), "containers": [str(x) for x in got.get("containers") or []]}
    except Exception as exc:  # noqa: BLE001 - asked again at the next look
        logger.warning("mail lookup: the AI could not be asked: %s", exc)
        return None


# ---------------------------------------------------------------------------------------- one job

def best(found: list[dict], kind: str) -> str:
    """The number most mails name; "" when two are named equally often."""
    top = Counter(x for f in found for x in f[kind]).most_common(2)
    return "" if not top or (len(top) == 2 and top[0][1] == top[1][1]) else top[0][0]


def settle(found: list[dict]) -> dict | None:
    """One answer out of what the mails (or pages) say; a list of many shipments (more than 3 containers) is not one job's."""
    found = [f for f in found if len(f["containers"]) <= 3 and len(f["mbl"]) <= 2]
    mbl, sure = best(found, "mbl"), True
    if not mbl:
        mbl, sure = best(found, "bl"), False
    seen = Counter(tuple(sorted(f["containers"])) for f in found if f["containers"]).most_common(2)
    boxes = [] if not seen or (len(seen) == 2 and seen[0][1] == seen[1][1]) else list(seen[0][0])
    return {"mbl": mbl, "sure": bool(mbl and sure), "containers": boxes} if mbl or boxes else None


def decide(job: dict, mails: list[dict], *, seen=(), ai_left: int = 0, ends: float | None = None,
           ask=ask_ai, read=ocr) -> dict:
    """{"mbl", "sure", "containers", "how", "subject", "ai_pages", "seen", "cut"} for one job. `job`: {job_no, tenant_id,
    keys}. `ai_left` 0: the AI is not used. "cut": time was up before every scan was read."""
    own = {flat(k) for _w, k in job["keys"]}
    me = "/".join(job["job_no"].split("/")[:3])
    out = {"mbl": "", "sure": False, "containers": [], "how": "", "subject": "", "ai_pages": 0, "seen": list(seen), "cut": False}
    mine = []
    for m in {m["id"]: m for m in mails}.values():
        if set(JOB_NO.findall(m["text"].upper())) - {me}:
            continue
        text = flat(m["text"])
        mine.append({**m, "keyed": any(k in text for k in own)})
    keyed = [m for m in mine if m["keyed"]]
    if got := settle([numbers_in(m["text"], own) for m in keyed]):
        return {**out, **got, "how": "text", "subject": keyed[-1]["subject"]}
    papers = {}
    for m in mine:
        for name, data in m["scans"]:
            papers.setdefault(hashlib.md5(data).hexdigest(), (name, data, m))
    todo = sorted((x for x in papers.items() if x[0] not in out["seen"]), key=lambda x: not SHIP_FILE.search(x[1][0]))
    found, pages, subject = [], [], ""
    for md5, (_name, data, m) in todo[:SCANS_PER_LOOK]:
        if ends and time.monotonic() > ends:
            out["cut"] = True
            break
        images = page_images(data)
        texts = [read(p) for p in images]
        whole = "\n".join(texts)
        out["seen"].append(md5)
        if set(JOB_NO.findall(whole.upper())) - {me} or not (m["keyed"] or any(k in flat(whole) for k in own)):
            continue
        n = numbers_in(whole, own)
        n["bl"] |= n["mbl"]                             # a misread letter is possible: never sure
        n["mbl"] = set()
        if n["bl"] or n["containers"]:
            subject = subject or m["subject"]
        found.append(n)
        pages += [(p, m) for p, t in zip(images, texts) if SHIP_PAPER.search(t.upper())]
    if got := settle(found):
        return {**out, **got, "how": "ocr", "subject": subject}
    pages = pages[:min(AI_PAGES_LOOK, ai_left)]
    if pages and not out["cut"]:
        got = ask(job["tenant_id"], [p for p, _m in pages])
        if got is None:                                 # not asked: the same papers again at the next look
            return {**out, "seen": list(seen), "cut": True}
        out["ai_pages"] = len(pages)
        text = f"BL NO: {flat(got['mbl'])}\n" + "\n".join(got["containers"])
        if ans := settle([numbers_in(text, own)]):
            return {**out, **ans, "how": "ai", "subject": pages[0][1]["subject"]}
    return out


# --------------------------------------------------------------------------------------- the looks

def rows_of(db: Session, tenant_id: str, job_nos) -> dict:
    from app.models.container_place import JobMailFind as F

    nos = list(job_nos)
    return {f.erp_job_no: f for f in db.query(F).filter(F.tenant_id == tenant_id, F.erp_job_no.in_(nos))} if nos else {}


def due(db: Session, now: datetime | None = None) -> list[dict]:
    """The jobs to look for now, the one looked at longest ago first."""
    from app.core import container_places as cp
    from app.core import dsr

    now = now or dsr._now()
    want: dict[tuple, dict] = {}
    never = datetime.min.replace(tzinfo=timezone.utc)
    for p in cp._profiles(db, now, frozenset()):
        rows, det, linked, _ooc = cp._open_rows(db, p, now, mails=False)
        seen = rows_of(db, p.tenant_id, [r.erp_job_no for r in rows])
        for r in rows:
            o = linked.get(r.erp_job_no)
            mbl, hbl = cp.bls(r, det[r.erp_job_no].data if r.erp_job_no in det else None, o)
            f = seen.get(r.erp_job_no)
            at, ai = dsr._aware(f.looked_at) if f else None, p.mail_search == "ai"
            again = AFTER_ERROR if f and f.error else LOOK_AGAIN
            if (mbl or cp.numbers(o) or (f and (f.mbl or f.containers))
                    or (r.job_date and dsr._ist(now).date() - r.job_date > cp.IGM_GIVE_UP)
                    or (at and now - at < again and not (ai and not f.with_ai))):
                continue
            key = (p.tenant_id, r.erp_job_no)
            if key in want:
                want[key]["ai"] |= ai
                continue
            want[key] = {"tenant_id": p.tenant_id, "job_no": r.erp_job_no, "ai": ai, "at": at or never,
                         "since": (r.job_date or dsr._ist(now).date()) - cp.TRIP_BEFORE_JOB, "keys": keys_of(r, hbl),
                         "cargora_job_id": r.cargora_job_id or "", "stream": r.stream or "Sea Import",
                         "seen": list(f.seen or []) if f and (f.with_ai or not ai) else [],
                         "ai_left": max(AI_PAGES_JOB - (f.ai_pages if f else 0), 0) if ai else 0}
    return sorted(want.values(), key=lambda j: (j["at"], j["job_no"]))


def imap_day(d: date) -> str:
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"


def search_box(box: tuple, jobs: list[dict]) -> tuple[dict, str]:
    """({job number: [mails]}, error) of one mailbox: read only, the mails stay unread."""
    from app.core import mail_intake as mi

    out: dict[str, list] = {}
    try:
        conn = mi._login(*box[:3])
        try:
            if conn.select(box[3], readonly=True)[0] != "OK":
                return out, "the folder could not be opened"
            for j in jobs:
                uids: set[int] = set()
                for where, k in j["keys"]:
                    _typ, d = conn.uid("SEARCH", None, "SINCE", imap_day(j["since"]), "SMALLER", str(MAX_MAIL), where, f'"{k}"')
                    uids |= set(sorted(int(x) for x in (d[0].split() if d and d[0] else []))[-MAILS_PER_KEY:])
                for u in sorted(uids):
                    try:
                        out.setdefault(j["job_no"], []).append(read_mail(mi._fetch_full(conn, u)))
                    except (RuntimeError, ValueError, LookupError):   # one unreadable mail
                        continue
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                pass
        return out, ""
    except Exception as exc:  # noqa: BLE001 - the other mailboxes still count
        return out, str(exc)[:200] or type(exc).__name__


def _boxes(db: Session, tenant_id: str) -> list[tuple]:
    from app.models.mail_intake import MailIntakeSource as S

    return [(s.host, s.email, s.app_password_encrypted, s.folder or "INBOX")
            for s in db.query(S).filter(S.tenant_id == tenant_id, S.mode != "paused").order_by(S.email)]


def bill_pages(db: Session, job: dict, pages: int) -> None:
    """The pages the AI read, added to that job's pages: its Cargora job, or its ERP number when Cargora has none. They
    count as rerun pages - extra to the job's own papers. Does not commit."""
    from app.core.billing import ERP_JOB, record_billable_pages
    from app.models.billable_page_event import BillablePageEvent
    from app.models.job import Job

    own = db.get(Job, job["cargora_job_id"]) if job["cargora_job_id"] else None
    if own is not None:
        record_billable_pages(db, own, pages, is_rerun=True)
    elif pages:
        db.add(BillablePageEvent(tenant_id=job["tenant_id"], job_id=(ERP_JOB + job["job_no"])[:36], job_reference=job["job_no"],
                                 shipment_type=job["stream"], page_count=pages, is_rerun=True))


def keep(db: Session, job: dict, got: dict, error: str = "", now: datetime | None = None) -> None:
    """The answer and its AI pages' bill, together."""
    from app.core.dsr import _now
    from app.models.container_place import JobMailFind

    f = rows_of(db, job["tenant_id"], [job["job_no"]]).get(job["job_no"])
    if f is None:
        f = JobMailFind(tenant_id=job["tenant_id"], erp_job_no=job["job_no"], ai_pages=0)
        db.add(f)
    f.mbl, f.sure, f.containers, f.how = got["mbl"][:40], got["sure"], got["containers"], got["how"]
    f.subject, f.seen, f.error, f.with_ai = got["subject"][:300], got["seen"][-60:], error[:500], job["ai"]
    f.looked_at, f.ai_pages = now or _now(), (f.ai_pages or 0) + got["ai_pages"]
    bill_pages(db, job, got["ai_pages"])
    db.commit()


def tick(db: Session, *, boxes=None, search=search_box, ask=ask_ai) -> dict:
    """One pass: up to BATCH jobs. Scans that did not fit in the time are read in the next one."""
    todo = due(db)[:BATCH]
    if not todo:
        db.commit()
        return {}
    ends = time.monotonic() + PASS_S
    out = {"jobs": 0, "text": 0, "ocr": 0, "ai": 0, "ai_pages": 0, "boxes_failed": 0}
    for tenant_id in dict.fromkeys(j["tenant_id"] for j in todo):
        jobs = [j for j in todo if j["tenant_id"] == tenant_id]
        mailboxes = boxes if boxes is not None else _boxes(db, tenant_id)
        db.commit()                                     # nothing is held open while the mailboxes answer
        if not mailboxes:
            continue
        with ThreadPoolExecutor(BOXES_AT_ONCE) as pool:
            answers = list(pool.map(lambda b: search(b, jobs), mailboxes))
        errors = [e for _m, e in answers if e]
        out["boxes_failed"] += len(errors)
        for j in jobs:
            mails = [m for got, _e in answers for m in got.get(j["job_no"], [])]
            # a mailbox did not answer: its mails may hold the free answer, so no AI in this look
            got = decide(j, mails, seen=j["seen"], ai_left=0 if errors else j["ai_left"], ends=ends if out["jobs"] else None, ask=ask)     # the first is always finished
            if got["cut"] and out["jobs"] and time.monotonic() > ends:
                return out                              # this job and the rest: first in the next pass
            why = "; ".join(errors) if errors and not got["how"] else "the AI could not be asked" if got["cut"] else ""
            if errors and not got["how"]:
                got["seen"] = j["seen"]
            keep(db, j, got, why)
            out["jobs"] += 1
            out["ai_pages"] += got["ai_pages"]
            if got["how"]:
                out[got["how"]] += 1
    return out
