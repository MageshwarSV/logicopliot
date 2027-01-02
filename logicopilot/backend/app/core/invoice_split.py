"""One job per invoice, except for the exporters a customer wants on one checklist (4S, 1 Jan 2027).

4S files a shipping bill per invoice for most sea exporters, and one for all the invoices of a mail for a few
(Sanmar Matrix, Nokia, Caterpillar, ...). Cargora made one job per mail for everybody. With
TemplateGroup.invoice_split set - {"since": ISO time, "keep_together": [exporter names]} - a mail job of that
template is looked at once, on its first read, right after its invoices are paired with their packing lists:

  * the exporter is on the list           -> nothing changes, one job with every invoice;
  * any other exporter, several invoices  -> one job per invoice. The job itself keeps the first invoice, each
                                             other invoice gets a job of its own, and every job is then read,
                                             checked and sent like any other;
  * the exporter or an invoice number is not clear -> one job, as before, and its history says why.

Packing lists go with the invoice they name. A paper that names several invoices, or none, is for all of them
and is copied into every job; so are the Unclassified pages and the original mail. No page is billed twice.

A name is compared without its company form ("ARGO-HYTOS (P) LIMITED" = "ARGO-HYTOS PRIVATE LIMTED"). One that is
only close to a name on the list is looked up in the party master: a company of its own there ("POLYHOSE INDIA
(RUBBER)") is another exporter, anything else is taken for the one on the list, so it is never split by mistake.

What is NOT a second invoice: the rupee copy or the unnumbered copy of one (invoice_set_copies) stays with it.
"""
from __future__ import annotations

import difflib
import logging
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

NOTE_KEY = "invoice_split"          # in Job.attachment_notes of every job of a split mail
_EXPORTER_LABELS = ("exporter name", "exporter full name", "name of exporter")
_FORMS = ("PRIVATE", "LIMITED")
_SHORT_FORMS = {"PVT", "PTE", "PRIV", "P", "LTD", "LTDA", "LLP"}
_SPELLING = {"SOLUTIONS": "SOLUTION", "INDUSTRY": "INDUSTRIES", "CORP": "CORPORATION", "PRODUCT": "PRODUCTS"}
_CLOSE = 0.85


# ------------------------------------------------------------------ names
def _is_form(word: str) -> bool:
    """PRIVATE / LIMITED, also typed wrong (LIMTED, PRIVAT)."""
    return word in _SHORT_FORMS or (len(word) >= 6 and any(
        difflib.SequenceMatcher(None, word, f).ratio() >= _CLOSE for f in _FORMS))


def name_key(name: str | None) -> str:
    """The words that say which company it is. What follows the company form (UNIT-1, 100% EOU, FORMERLY ...)
    is dropped with it."""
    text = re.sub(r"^\s*M\s*/\s*S\b\.?", " ", (name or "").upper())
    out: list[str] = []
    for w in re.sub(r"[^A-Z0-9]+", " ", text).split():
        if _is_form(w):
            if out:
                break
            continue
        if w not in ("AND", "THE"):
            out.append(_SPELLING.get(w, w))
    return " ".join(out)


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return ((len(short) >= 5 and long_.startswith(short + " "))
            or difflib.SequenceMatcher(None, a, b).ratio() >= _CLOSE)


def on_list(name: str, names: list[str], in_master) -> str | None:
    """The listed exporter this name is, or None. `in_master(key)`: is it a company of its own in the party master?"""
    key = name_key(name)
    if not key:
        return None
    squeezed = key.replace(" ", "")
    for n in names:
        if name_key(n).replace(" ", "") == squeezed:
            return n
    near = [n for n in names if _close(key, name_key(n))]
    return near[0] if near and not in_master(key) else None


def master_lookup(db: Session, tenant_id: str):
    """in_master(key) over the customer's Indian parties."""
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    def in_master(key: str) -> bool:
        rows = (db.query(Ref.match_value_1)
                .filter(Ref.owner_tenant_id == tenant_id, Ref.party_kind == "address", Ref.match_value_3 == "INDIA",
                        Ref.match_value_1.ilike(key.split()[0] + "%")).distinct().all())
        return key in {name_key(r[0]) for r in rows}

    return in_master


# ------------------------------------------------------------------ which paper goes to which invoice
def _squeeze(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]+", "", (text or "").upper())


def _own_figures(numbers: dict[int, str]) -> dict[int, str]:
    """The figures that tell each number from the others of the mail: 0190 of EXP/0190/2627, never the year."""
    runs = {s: re.findall(r"\d+", n) for s, n in numbers.items()}
    return {s: max((r for r in mine if not any(r in o for k, o in runs.items() if k != s)), key=len, default="")
            for s, mine in runs.items()}


def _names_invoice(number: str, figures: str, text: str, *, file_name: bool) -> bool:
    """Does this text (or file name) print the invoice number - whole, or by its own figures ("26-27/02633" in
    "Exp Inv No 02633.pdf")? Short figures count in a file name only."""
    whole = _squeeze(number)
    if len(whole) >= 5 and whole in _squeeze(text):
        return True
    return len(figures) >= (3 if file_name else 5) and re.search(rf"(?<!\d)0*{figures}(?!\d)", text or "") is not None


def _may_be_same(a: str, b: str) -> bool:
    """One number read in two ways: a look-alike (O / 0), or a character more or less (262100474 / 2602100474).
    0189 and 0197 are two invoices."""
    from app.core.invoice_number_check import alike, distance, norm

    a, b = norm(a), norm(b)
    return alike(a, b) or (len(a) != len(b) and distance(a, b) <= 1)


def _place(doc: dict, numbers: dict[int, str], names_by_set: dict[int, set[str]], copies: dict[int, int],
           only_one: bool) -> set[int]:
    """The invoice sets a paper that is not an invoice belongs to. `only_one`: the mail has no other of its kind."""
    everyone = set(numbers)
    own = copies.get(doc["set"], doc["set"])
    figures = _own_figures(numbers)
    named = {s for s, n in numbers.items() if _names_invoice(n, figures[s], doc["text"], file_name=False)}
    if only_one and not named:
        return everyone                  # nothing in it says which invoice it is for (a scan): it is for all of them
    if own in everyone:
        return {own} | named
    if named:
        return named
    same_file = {s for s, names in names_by_set.items() if doc["name"] and doc["name"] in names}
    if len(same_file) == 1:
        return same_file
    return {s for s, n in numbers.items() if _names_invoice(n, figures[s], doc["name"], file_name=True)} or everyone


def plan(docs: list[dict], keep_together: list[str], copies: dict[int, int], in_master) -> tuple[list[dict], str]:
    """([{"set", "number", "docs": [ids]}, ...], why) - fewer than two parts means the job stays as it is, and
    `why` then says what was not clear ("" when there is nothing to say).

    docs: {"id", "kind" (doc_type), "set", "number", "exporter", "name" (file), "text"} per document read.
    copies: {set that is only a copy: the set of the invoice it copies}."""
    from app.core.doc_sets import looks_like_invoice_number

    invoices = [d for d in docs if d["kind"] == "Invoice"]
    sets: dict[int, list[dict]] = {}
    for d in invoices:
        sets.setdefault(copies.get(d["set"], d["set"]), []).append(d)
    if len(sets) < 2:
        return [], ""
    listed = next((hit for d in invoices if d["exporter"]
                   if (hit := on_list(d["exporter"], keep_together, in_master))), None)
    if listed:
        return [], ""
    numbers: dict[int, str] = {}
    for s, mine in sets.items():
        number = next((d["number"] for d in mine if d["set"] == s and looks_like_invoice_number(d["number"] or "")), None)
        if s is None or not number:
            return [], "an invoice number could not be read"
        if not any(name_key(d["exporter"]) for d in mine):
            return [], "the exporter could not be read on every invoice"
        numbers[s] = number
    order = list(numbers)
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if _may_be_same(numbers[a], numbers[b]):
                return [], f"{numbers[a]} and {numbers[b]} may be the same invoice"
    names_by_set = {s: {d["name"] for d in mine if d["name"]} for s, mine in sets.items()}
    parts = {s: {"set": s, "number": numbers[s], "docs": [d["id"] for d in sets[s]]} for s in sorted(sets)}
    others = [d for d in docs if d["kind"] != "Invoice"]
    for d in others:
        only_one = sum(o["kind"] == d["kind"] for o in others) == 1
        for s in _place(d, numbers, names_by_set, copies, only_one):
            parts[s]["docs"].append(d["id"])
    return list(parts.values()), ""


# ------------------------------------------------------------------ doing it
def _applies(group, job, is_rerun: bool) -> dict | None:
    """The template's setting, when this job is one to look at: a mail job made since it was switched on."""
    from app.core.job_email import read_email_meta

    conf = getattr(group, "invoice_split", None)
    if not isinstance(conf, dict) or not conf.get("since") or is_rerun or job.erp_first_submitted_at:
        return None
    if NOTE_KEY in (job.attachment_notes or {}):
        return None
    since = datetime.fromisoformat(conf["since"])
    made = job.created_at if job.created_at.tzinfo else job.created_at.replace(tzinfo=timezone.utc)
    return conf if made >= since and read_email_meta(job.id) else None


def _copy_row(row, **changes):
    """A new row with the same values (a new id, no dates)."""
    skip = {"id", "created_at", "updated_at", *changes}
    return type(row)(**{c.key: getattr(row, c.key) for c in type(row).__mapper__.column_attrs if c.key not in skip},
                     **changes)


def _copy_document(db: Session, jd, job_id: str, made: list[Path]):
    """The same paper on another job: its own files, nothing billed."""
    from app.api.v1.jobs import _job_doc_dir

    new = _copy_row(jd, job_id=job_id, set_index=None, extraction_attempted=False, id=str(uuid.uuid4()))
    src, dst = _job_doc_dir(jd.id), _job_doc_dir(new.id)
    made.append(dst)
    shutil.copytree(src, dst)
    path = Path(jd.file_path)
    if src.resolve() not in path.resolve().parents:
        raise ValueError(f"document {jd.id} is not in its own folder")
    new.file_path = str(dst / path.resolve().relative_to(src.resolve()))
    db.add(new)
    return new


def _copy_loose_papers(db: Session, job, child, made: list[Path]) -> None:
    """The Unclassified pages and files: an operator may need them on any of the jobs."""
    from app.core.config import get_settings
    from app.models.job import UnclassifiedFile, UnmatchedUploadPage

    base = Path(get_settings().uploads_dir) / "jobs" / child.id
    made.append(base)
    for model, column in ((UnmatchedUploadPage, "image_path"), (UnclassifiedFile, "file_path")):
        for row in db.query(model).filter(model.job_id == job.id).all():
            src = Path(getattr(row, column))
            if not src.is_file():
                continue
            dst = base / "unmatched" / f"{uuid.uuid4()}{src.suffix}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, dst)
            db.add(_copy_row(row, job_id=child.id, **{column: str(dst)}))


def _number_slots(db: Session, job, group) -> None:
    """Each slot's files counted from 0 again, and an empty row for a slot with no file left."""
    from app.models.job import JobDocument

    db.flush()
    for tdoc in group.documents:
        rows = (db.query(JobDocument).filter(JobDocument.job_id == job.id, JobDocument.template_document_id == tdoc.id)
                .order_by(JobDocument.file_index).all())
        for i, row in enumerate(rows):
            row.file_index = i
        if not rows:
            db.add(JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=tdoc.id, page_count=0))


def _split(db: Session, job, group, parts: list[dict], made: list[Path]) -> list:
    """The new jobs, one per invoice after the first. Nothing is committed here."""
    from app.api.v1.jobs import generate_job_no
    from app.core.job_email import job_email_dir
    from app.models.job import Job, JobDocument, JobEvent, JobFieldValue

    rows = {d.id: d for d in db.query(JobDocument).filter(JobDocument.job_id == job.id).all()}
    first, rest = parts[0], parts[1:]
    of = len(parts)
    notes = dict(job.attachment_notes or {})
    # What was read so far is read again, per job.
    db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).delete(synchronize_session=False)
    children, left = [], {i for i in rows if i not in first["docs"] and rows[i].file_path}
    for n, part in enumerate(rest, start=2):
        child = Job(id=str(uuid.uuid4()), tenant_id=job.tenant_id, group_id=job.group_id, reference=generate_job_no(),
                    status="draft", created_by_id=job.created_by_id, assigned_operator_id=job.assigned_operator_id,
                    eta_date=job.eta_date,
                    attachment_notes={**notes, NOTE_KEY: {"first_job": job.id, "part": n, "of": of}})
        db.add(child)
        db.flush()
        for doc_id in part["docs"]:
            if doc_id in left:
                rows[doc_id].job_id = child.id          # moved, files and all
                rows[doc_id].set_index, rows[doc_id].extraction_attempted = None, False
                left.discard(doc_id)
            else:
                _copy_document(db, rows[doc_id], child.id, made)
        _number_slots(db, child, group)
        _copy_loose_papers(db, job, child, made)
        mail = job_email_dir(child.id)
        made.append(mail)
        shutil.copytree(job_email_dir(job.id), mail)
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=child.id, status="draft", stage="Document Capture",
                        note=f"One job per invoice: invoice {part['number']}, {n} of {of} in the mail of {job.reference}."))
        children.append(child)
    job.attachment_notes = {**notes, NOTE_KEY: {"first_job": job.id, "part": 1, "of": of}}
    _number_slots(db, job, group)
    for d in rows.values():
        if d.job_id == job.id:
            d.extraction_attempted = False
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="Document Capture",
                    note=f"One job per invoice: this job keeps invoice {first['number']}, 1 of {of}. The others: "
                         + ", ".join(f"{p['number']} = {c.reference}" for p, c in zip(rest, children)) + "."))
    db.flush()
    return children


def split_after_pairing(db: Session, job, group, docs_by_tdoc: dict, per_file: dict, written: list, text_of,
                        *, is_rerun: bool = False) -> list | None:
    """The new jobs when this job was split (committed - the caller reads this job again), else None.
    Never raises: a job that cannot be split is read on as one job, as it always was."""
    made: list[Path] = []
    try:
        conf = _applies(group, job, is_rerun)
        if conf is None:
            return None
        from app.core.doc_sets import _norm_label
        from app.core.invoice_copies import INVOICE_NO_LABELS
        from app.core.invoice_set_copies import copy_sets
        from app.models.job import JobEvent

        def read(doc_id: str, labels) -> str | None:
            mine = {_norm_label(k): v for k, v in per_file.get(doc_id, {}).items() if (v or "").strip()}
            return next((mine[w] for w in map(_norm_label, labels) if w in mine), None)

        docs = [{"id": d.id, "kind": t.doc_type, "set": d.set_index, "number": read(d.id, INVOICE_NO_LABELS),
                 "exporter": read(d.id, _EXPORTER_LABELS), "name": d.original_name or "",
                 "text": "" if t.doc_type == "Invoice" else text_of(d)}
                for t in group.documents for d in docs_by_tdoc.get(t.id, []) if d.file_path]
        sets = {d["set"] for d in docs if d["kind"] == "Invoice"}
        if len(sets) < 2:
            return None
        parts, why = plan(docs, conf.get("keep_together") or [], copy_sets(written, sets),
                          master_lookup(db, job.tenant_id))
        if len(parts) < 2:
            if why:
                db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="Document Capture",
                                note=f"Kept as one job with {len(sets)} invoices: {why}. Please check."))
                db.flush()
            return None
        with db.begin_nested():
            children = _split(db, job, group, parts, made)
        db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("job %s: could not be split per invoice - it stays one job", getattr(job, "reference", "?"))
        for folder in made:
            shutil.rmtree(folder, ignore_errors=True)
        return None
    logger.info("job %s: one job per invoice - %s", job.reference, ", ".join(c.reference for c in children))
    return children


def mail_job_id(job) -> str:
    """The job the mail itself is recorded against (EmailSeen.job_id): the first one of a split mail."""
    note = (job.attachment_notes or {}).get(NOTE_KEY) if isinstance(job.attachment_notes, dict) else None
    return (note or {}).get("first_job") or job.id


def clean_setting(value: dict, current: dict | None) -> dict | None:
    """{"on": bool, "keep_together": [names]} from the API as it is stored; None = off. `since` stays when only
    the names change, so switching it on never touches a job that is already there."""
    if not value.get("on", True):
        return None
    names = value.get("keep_together", (current or {}).get("keep_together") or [])
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("keep_together must be a list of exporter names.")
    names = list(dict.fromkeys(" ".join(n.split())[:200] for n in names if n.strip()))[:500]
    bad = [n for n in names if not name_key(n)]
    if bad:
        raise ValueError(f"Not a company name: {', '.join(bad)}.")
    return {"since": (current or {}).get("since") or datetime.now(timezone.utc).isoformat(), "keep_together": names}
