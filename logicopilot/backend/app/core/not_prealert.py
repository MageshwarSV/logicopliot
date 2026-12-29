"""Mails that are not a pre-alert make no job of their own (28 Dec 2026).

19 jobs of one day sat under Missing Documents; 10 of them were never going to get the missing
document, because the mail was not a new shipment at all: a licence renewal or a VGM certificate
sent in an old thread, a customs copy of a Shipping Bill filed days ago, or the same invoices
once more with their test certificates. Three rules, all on what the mail itself brought:

1. customs_copy_pages - a page of a filed Shipping Bill / Bill of Entry (customs' own printout) is
   never the invoice, packing list or waybill, though it repeats their numbers. Kept in
   Unclassified, not read.
2. brings_no_shipping_paper - nothing the mail brought fits a document slot, and nothing left over
   even looks like an invoice or a packing list: no job (email_puller keeps the mail under
   Pending mail, so a person can still make one). In 45 days 26 jobs held no document; none was
   ever entered, and one had a real invoice the classifier had not placed - its file name says
   so, which is why the left-over files are looked at first.
3. earlier_job - the job lacks a mandatory document, and an earlier job of the same customer and
   template already has every one of its invoices and every document type it brought: a possible
   duplicate of that job, held the same way as any other (approve / delete / hold).
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

CUSTOMS_COPY = "customs copy (Shipping Bill / Bill of Entry)"
# The slots a customs copy is wrongly placed in. A slot of any other type (a template that asks
# for the Bill of Entry itself) keeps it.
_NOT_FOR = {"Invoice", "PackingList", "BL", "Freight"}
_HEAD_CHARS = 1200

_NAMED_LIKE_SHIPPING_PAPER = re.compile(
    r"(?<![A-Z])(?:INV|INVOICES?|CI|PL|CIPL|CI\s*PL|PACKING|PKG\s*LIST)(?![A-Z])")
_HEADED_LIKE_SHIPPING_PAPER = re.compile(r"\bINVOICE\b|\bPACKING\s*(?:LIST|SLIP)\b")
_HEAD_LINES = 8


def is_customs_copy(text: str | None) -> bool:
    """A page of customs' own printout of a filed Shipping Bill or Bill of Entry: every page
    carries the same header box (Port Code, CB CODE, "SB No / SB Date" or "BE No / BE Date")."""
    head = " ".join((text or "")[:_HEAD_CHARS].upper().split())
    if "PORT CODE" not in head or "CB CODE" not in head:
        return False
    return ("SB NO" in head and "SB DATE" in head) or ("BE NO" in head and "BE DATE" in head)


def withhold_customs_copies(files: list[dict], claims_per_file: list[list[dict]],
                            slot_meta: dict[str, dict]) -> dict[int, dict[int, str]]:
    """Take customs copies out of every invoice / packing list / waybill / freight claim. Changes
    `claims_per_file` in place; returns {file index: {page: label}} for the pages left in no slot
    (same shape as classifier_common.withhold_unread_title_pages)."""
    held: dict[int, dict[int, str]] = {}
    for i, f in enumerate(files):
        if i >= len(claims_per_file):
            break
        pages = {n for n, t in enumerate(f.get("kept_pages") or [], start=1) if is_customs_copy(t)}
        if not pages:
            continue
        kept = []
        for c in claims_per_file[i]:
            if (slot_meta.get(c.get("key")) or {}).get("doc_type") in _NOT_FOR:
                left = [p for p in (c.get("pages") or []) if p not in pages]
                if left:
                    kept.append({**c, "pages": left})
            else:
                kept.append(c)
        claims_per_file[i] = kept
        placed = {p for c in kept for p in (c.get("pages") or [])}
        held[i] = {p: CUSTOMS_COPY for p in sorted(pages - placed)}
        logger.info("classify %s: page(s) %s are a customs copy - not read as an invoice, packing "
                    "list or waybill", f.get("name"), sorted(pages))
    return held


def looks_like_shipping_paper(item: dict) -> bool:
    """Could this left-over attachment be an invoice or packing list the classifier did not place?
    By its file name, the title read off a page's picture, or a page's first printed lines."""
    from app.core.classifier_common import _page_title_read

    texts = item.get("kept_pages") or []
    if texts and all(is_customs_copy(t) for t in texts):
        return False
    if texts and not any((t or "").strip() for t in texts):
        return True                                 # an unreadable scan: cannot say what it is
    name = re.sub(r"[_\-.]+", " ", str(item.get("name") or "").upper())
    if _NAMED_LIKE_SHIPPING_PAPER.search(name):
        return True
    for _n, image in item.get("page_images") or []:
        if _HEADED_LIKE_SHIPPING_PAPER.search((_page_title_read(image) or "").upper()):
            return True
    for text in texts:
        if is_customs_copy(text):
            continue
        head = [ln.strip().upper() for ln in (text or "").splitlines() if ln.strip()][:_HEAD_LINES]
        # A title, not a field label or a sentence ("INVOICE NO", "against invoice 123 dated").
        if any(len(ln) <= 60 and _HEADED_LIKE_SHIPPING_PAPER.search(ln)
               and not re.search(r"INVOICE\s*(?:NO|NUM|DATE|DT|VALUE|#|:)", ln) for ln in head):
            return True
    return False


def brings_no_shipping_paper(files: list[dict], claims_per_file: list[list[dict]]) -> bool:
    """True when no attachment was given a slot and none looks like an invoice or packing list."""
    if any(c.get("source") != "ai_second" for claims in claims_per_file for c in claims):
        return False
    return not any(looks_like_shipping_paper(f) for f in files)


_DO_CHARGES = re.compile(r"\b(?:D\.? ?O\.?|DELIVERY ORDER) (?:CHARGES?|FEES?)(?![A-Z])")
_FREIGHT_CHARGE = re.compile(r"\b(?:AIR|OCEAN|SEA|INTERNATIONAL) ?FREIGHT\b|\bFREIGHT (?:CHARGES?|AMOUNT)\b")
_DO_NUMBER = re.compile(r"\b(?:D\.? ?O\.?|DELIVERY ORDER) ?(?:NUMBER|NO|DATE)\b")


def is_release_paper(text: str | None) -> bool:
    """A carrier's Delivery Order, or its bill for one: a tax invoice with a D.O. charges line under
    a transport service code (SAC 9967xx). A bill that also charges freight is not one - that is a
    job's freight certificate."""
    whole = " ".join((text or "").upper().split())
    head = whole[:_HEAD_CHARS]
    if "DELIVERY ORDER" in head and "DELIVER TO" in head and _DO_NUMBER.search(head):
        return True
    return bool("TAX INVOICE" in head and _DO_CHARGES.search(whole) and re.search(r"\b9967\d\d\b", whole)
                and not _FREIGHT_CHARGE.search(whole))


def brings_only_release_papers(files: list[dict], claims_per_file: list[list[dict]],
                               slot_meta: dict[str, dict]) -> bool:
    """True when the mail holds a Delivery Order or its bill, and no other page is (or looks like)
    an invoice or packing list. A waybill beside them changes nothing: the goods are being released."""
    found = False
    for i, f in enumerate(files):
        texts = f.get("kept_pages") or []
        release = {n for n, t in enumerate(texts, start=1) if is_release_paper(t)}
        found = found or bool(release)
        if texts and len(release) == len(texts):
            continue
        claims = [c for c in (claims_per_file[i] if i < len(claims_per_file) else [])
                  if c.get("source") != "ai_second"
                  and (not c.get("pages") or set(c["pages"]) - release)]
        kinds = {(slot_meta.get(c.get("key")) or {}).get("doc_type") for c in claims}
        if kinds & {"Invoice", "PackingList"}:
            return False
        if not claims and looks_like_shipping_paper(
                {**f, "kept_pages": [t for n, t in enumerate(texts, start=1) if n not in release]}):
            return False
    return found


# ---- the same invoices again -------------------------------------------------------------------

_INVOICE_LABELS = ("invoice no", "invoice number")


def _numbers(text: str | None) -> set[str]:
    out = set()
    for word in re.findall(r"[A-Z0-9][A-Z0-9/\-]*[A-Z0-9]", str(text or "").upper()):
        key = re.sub(r"[^A-Z0-9]", "", word)
        if len(key) >= 6 and any(ch.isdigit() for ch in key):
            out.add(key)
    return out


def _invoice_numbers(db: Session, job_ids: list[str]) -> dict[str, set[str]]:
    from app.models.job import JobFieldValue

    out: dict[str, set[str]] = {}
    rows = (db.query(JobFieldValue.job_id, JobFieldValue.label_name, JobFieldValue.corrected_value,
                     JobFieldValue.extracted_value)
            .filter(JobFieldValue.job_id.in_(job_ids), JobFieldValue.label_name.ilike("%invoice%")).all())
    for job_id, label, corrected, extracted in rows:
        if " ".join(re.sub(r"[^a-z]+", " ", (label or "").lower()).split()) in _INVOICE_LABELS:
            key = re.sub(r"[^A-Z0-9]", "", str(corrected or extracted or "").upper())
            if len(key) >= 6 and any(ch.isdigit() for ch in key):
                out.setdefault(job_id, set()).add(key)
    return out


def earlier_job(db: Session, job):
    """The earlier job this one only repeats, or None. Called at the end of the first extraction.

    All must hold: a mandatory document is missing here; the earlier job (same customer, same
    template, last 30 days, not itself a duplicate) has every document type this one brought; and
    every invoice here is on it - by the numbers read, else by the numbers in the mail's subject
    (follow-up mails often carry scans whose number cannot be read, and name them all there)."""
    from datetime import timedelta

    from app.api.v1.jobs import _missing_mandatory_documents
    from app.core.duplicate_bl import DUPLICATE_WINDOW_DAYS
    from app.models.email_seen import EmailSeen
    from app.models.job import Job, JobDocument
    from app.models.template_document import TemplateDocument

    if job.duplicate_of_job_id or getattr(job, "extraction_is_rerun", False) or job.erp_first_submitted_at:
        return None
    if not _missing_mandatory_documents(db, job):
        return None
    docs = (db.query(JobDocument.template_document_id, TemplateDocument.doc_type)
            .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
            .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None)).all())
    invoices = sum(1 for _t, kind in docs if kind == "Invoice")
    if not invoices:
        return None
    brought = {t for t, _kind in docs}
    read = _invoice_numbers(db, [job.id]).get(job.id, set())
    subject = " ".join(s or "" for (s,) in db.query(EmailSeen.subject).filter(EmailSeen.job_id == job.id))
    named = _numbers(subject)
    if not read and not named:
        return None
    earlier = (db.query(Job).filter(
        Job.tenant_id == job.tenant_id, Job.group_id == job.group_id, Job.id != job.id,
        Job.created_at < job.created_at,
        Job.created_at >= job.created_at - timedelta(days=DUPLICATE_WINDOW_DAYS),
        Job.status.notin_(("possible_duplicate", "failed"))).order_by(Job.created_at.asc()).all())
    if not earlier:
        return None
    theirs = _invoice_numbers(db, [e.id for e in earlier])
    for e in earlier:
        have = theirs.get(e.id) or set()
        if read:
            # Every invoice document's number was read, and all of them are there.
            same = len(read) >= invoices and read <= have
            same = same or (read <= have and len(named & have) >= invoices)
        else:
            same = len(named & have) >= invoices
        if not same:
            continue
        filled = {t for (t,) in db.query(JobDocument.template_document_id).filter(
            JobDocument.job_id == e.id, JobDocument.file_path.isnot(None)).all()}
        if brought <= filled:
            return e
    return None
