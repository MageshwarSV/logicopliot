import hashlib
import io
import json
import logging
import math
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from app.core.party_master import read_filter as party_owner_filter, owner_filter_any as party_owner_filter_any
from app.core.modes import MODES
from pathlib import Path

from fastapi import (APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile,
                     status)
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, or_
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session, defer, load_only

from app.core.billing import record_billable_pages
from app.core.config import erp_sessions_dir, get_settings
# The function, not the module: `def job_history(...)` in this file shadows a module of
# that name at module level, so `job_history.describe` resolved to the ROUTE and raised
# AttributeError on every request. Legal Python - it imported cleanly and 500'd live.
from app.db.job_history import describe as describe_status
from app.db.job_history import describe_external
from app.core.deps import (
    TenantScope,
    get_current_user,
    get_db,
    get_tenant_scope,
    require_role,
    require_write_access,
    scoped_query,
)
from app.core.classifier_common import (
    UNREAD_LABEL_PREFIX, AIServiceUnavailable, classifier_module, withhold_unread_title_pages,
)
from app.core.docai import get_page_ocr, locate_value_bbox, ocr_page_image
from app.core.kept_answers import forget as forget_kept_answers, keeps_answers
from app.core.line_fallback import apply_line_fallbacks
from app.core.document_dates import own_number, received_day, settle_day_month
from app.core import document_samples
from app.core import erp_branch_rules
from app.core import returnable_defaults
from app.core import charge_sum_check, exw_terms, scan_second_read
from app.core import bond_documents
from app.core.page_filter import (
    claim_fingerprint,
    kept_page_to_original,
    merge_pdf_pages,
    repeated_annexure_pages,
    strip_repeated_page_header,
    claim_covers_file,
)
from app.core.page_turn import (clear_turn, turn_document, turn_of,
                                turns_for, turns_for_whole)
from app.core.custom_page_filter import filter_pages_with_custom, get_active_custom_filter_texts
from app.core.system_settings import get_extraction_engine, is_extraction_paused
from app.core.extraction import (
    better_rows,
    row_has_content,
    row_has_money,
    closer_to_total,
    document_total,
    rows_fall_short,
    rows_overshoot,
    ROWS_RESCUE_PAGE_BY_PAGE,
    rows_from_turned_pages,
    drop_crate_table_repeats,
    rows_page_by_page,
    rows_value,
    extract_returnable_rows_from_images,
    rows_look_thin,
    compare_values,
    extract_document_fields,
    field_spec,
    extract_document_fields_from_images,
    extract_exact_from_pdf_text,
    has_text_layer,
    extract_document_rows,
    extract_document_rows_from_images,
    is_party_field,
    numeric_total,
    kilo_piece_rows,
    kilo_piece_total,
    reconcile_row_numbers,
    reconcile_total,
)
from app.models.cross_doc_link import CrossDocLink
from app.models.field_mark import FieldMark
from app.models.job import (
    Job, JobDocument, JobFieldValue, UnmatchedUploadPage,
)
from app.core import email_progress, live_runs
from app.models.job_event import JobEvent
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import ADMIN, GK2, MANAGER, OPERATOR, SUPER_ADMIN, SUPPORT, TENANT_ADMIN, User
from app.schemas.jobs import (
    AvailableGroup,
    DuplicateDecision,
    CarryAcrossRows,
    FieldValuesBulk,
    FieldValueCorrect,
    JobActivityChartOut,
    JobActivityDay,
    JobCategoryCounts,
    JobCreate,
    JobDetailOut,
    JobDocumentOut,
    JobEventOut,
    JobFieldValueOut,
    JobOut,
    VerificationDecision,
    VerificationRow,
)

logger = logging.getLogger(__name__)

def _column_fill(cfg: dict, values: dict, rows: dict | None) -> tuple[int, int]:
    """(columns that would carry a value, columns mapped at all) for this job.

    A thin workbook and a full one look identical in the log otherwise, and a template whose
    fields stopped extracting is exactly the case worth noticing.
    """
    try:
        from app.core.excel_entry import SERIALS, sheet_plans
    except Exception:  # noqa: BLE001 — diagnostics must never break a run
        return (1, 1)          # unknown: never let a diagnostic refuse a run
    rows = rows or {}
    filled = mapped = 0
    for plan in sheet_plans(cfg):
        for col in plan.get("columns") or []:
            field = (col.get("field") or "").strip()
            if not field or field in SERIALS:
                continue
            mapped += 1
            if rows.get(field) or str(values.get(field) or "").strip() != "":
                filled += 1
    return (filled, mapped)


def _unfilled_columns(cfg: dict, values: dict, rows: dict | None) -> int:
    """How many mapped columns would come out blank. Kept for the log line."""
    filled, mapped = _column_fill(cfg, values, rows)
    return mapped - filled


router = APIRouter(tags=["jobs"])

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_FILE_BYTES = 25 * 1024 * 1024
RENDER_DPI = 150

# Character budget for the document text handed to the ruling, split evenly between the
# uploaded documents so every one is represented rather than the largest swallowing it all.
# Characters, not tokens: ~4 chars per token, so 40k is ~10k tokens against a 128k context.
RULING_TEXT_BUDGET = 40000

# Verification statuses that require a human before the entry may be submitted. "missing" is
# NOT one of them: a field is missing when the other document simply does not carry it — no BL
# number on an invoice, no invoice number on a freight certificate — or when that document was
# not part of this shipment at all. Those never resolve, so blocking on them meant the operator
# accepted the same warnings on every job, which is how real warnings stop being read. They are
# still shown on the verification screen; they just do not hold the job.
BLOCKING_VERIFICATION_STATUSES = {"mismatch", "review"}

# The closed set of Incoterms, matched on word boundaries. Payment terms such as
# "FREIGHT PREPAID" / "FREIGHT COLLECT" are deliberately absent — they are not Incoterms.
INCOTERM_RE = re.compile(
    r"\b(EXWORKS?|EX-?WORKS?|EXW|FCA|FOB|FAS|CIF|CFR|C&F|CPT|CIP|DAP|DPU|DDP)\b",
    re.IGNORECASE,
)


def _job_doc_dir(job_document_id: str) -> Path:
    return Path(get_settings().uploads_dir) / "jobs" / job_document_id


def _original_of(jd: JobDocument) -> Path | None:
    """The uploaded file behind a job document, None when it is not on this disk."""
    path = Path(jd.file_path) if jd.file_path else None
    return path if path and path.exists() else None


def _typed_pdf(jd: JobDocument, text: str | None) -> bool:
    """A PDF whose own text is exact - not a scan, nor a scan with the scanner's guess of the text behind it."""
    return has_text_layer(text) and not scan_second_read.scanner_text(_original_of(jd))


def _custom_field_page_images(docs_by_tdoc: dict, src_ids: list[str], docs_text: str) -> list | None:
    """The page images an AI computed field reads when there is NO OCR text behind its
    documents (OCR_ENGINE=none, or Document AI returned nothing): first pages of every file
    first, so a field over several documents sees each one's front page. None when there is
    text - the call is then exactly as before. Without this the field was asked about an
    empty string and came back blank or guessed (JOB-5B0B6D: Quotation Name, Consignee)."""
    body = "\n".join(ln for ln in docs_text.splitlines()
                     if not (ln.startswith("=== ") and ln.endswith(" ===")))
    if body.strip():
        return None
    files = [d for did in src_ids for d in docs_by_tdoc.get(did, []) if d.file_path]
    pages: list = []
    for p in range(1, 1 + max([d.page_count or 0 for d in files] or [0])):
        for d in files:
            if p <= (d.page_count or 0):
                img = _job_doc_dir(d.id) / "pages" / f"page_{p}.png"
                if img.exists():
                    pages.append(img)
    return pages or None


def generate_job_no() -> str:
    """A short random, human-readable job number, e.g. JOB-7F3A9C."""
    import uuid

    return "JOB-" + uuid.uuid4().hex[:6].upper()


def _wrap_address_lines(text: str, width: int = 71) -> str:
    """Re-flow an address into lines of at most `width` characters (spaces counted), breaking
    only at whole words - a word that would push a line past the limit moves to the next line
    whole, never split mid-word. Existing line breaks are collapsed first, so a one-line
    address and an already-multi-line one both come out wrapped consistently. The ERP's own
    address box is a fixed set of discrete lines, not a free-flowing textarea - one long
    unwrapped string risks being cut off wherever the ERP's own per-line limit falls, a point
    our own screen never shows."""
    import textwrap

    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    return "\n".join(
        textwrap.wrap(normalized, width=width, break_long_words=False, break_on_hyphens=False)
    )


def _standalone_mark_labels(group: TemplateGroup) -> set[str]:
    """Which marks are their own table (FieldMark.standalone_multi_value) - a container count
    off the Bill of Lading, say - rather than one-per-product like the invoice's own line
    items. A lookup field keyed on one of these (CustomField.lookup_key_label) needs exactly
    one slot per ACTUAL row of that mark, never padded out to the job's product count - see
    each call site's own comments for the bug this avoids."""
    return {
        m.label_name for tdoc in group.documents for m in tdoc.marks if m.standalone_multi_value
    }


def _render_pages(original: Path, pages_dir: Path, skip: list[int] | None = None) -> int:
    """Render a document's pages for the operator to look at. Returns how many were kept.

    `skip` names pages of the ORIGINAL that should not be rendered - in practice the carrier's
    terms and conditions on the back of a sea waybill. A 2-page bill of lading whose second page
    is 39,000 characters of legal boilerplate is a 1-page document as far as anyone using this
    is concerned, and showing the terms page only invites someone to look for data on it.

    Kept pages are renumbered from 1 so the viewer has no gaps. The original file is untouched,
    so nothing is actually lost - a dropped page can always be recovered from it.
    """
    import fitz

    pages_dir.mkdir(parents=True, exist_ok=True)
    drop = set(skip or [])
    kept = 0
    with fitz.open(original) as doc:
        for index, page in enumerate(doc, start=1):
            if index in drop:
                continue
            kept += 1
            page.get_pixmap(dpi=RENDER_DPI).save(pages_dir / f"page_{kept}.png")
            from app.core.docai import save_text_layer

            save_text_layer(page, pages_dir / f"page_{kept}.png")   # OCR_ENGINE=pdftext only
    # A previous render of the same document may have left higher-numbered pages behind.
    for leftover in pages_dir.glob("page_*.png"):
        try:
            if int(leftover.stem.split("_")[-1]) > kept:
                leftover.unlink()
        except ValueError:
            continue
    return kept


def _load_job(db: Session, job_id: str, scope: TenantScope, user: User | None = None) -> Job:
    job = scoped_query(db, Job, scope).filter(Job.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    # An operator may not touch another operator's mail-routed job - UNLESS they are mode-
    # assigned (Sea Import, Sea Export, ...), in which case mode replaces ownership entirely
    # as their access gate, same as list_jobs above and the same shape as GK2's check just
    # below: list_jobs filtering by mode alone only hid a job from the LIST, it never actually
    # stopped opening or acting on one by a known/guessed id, which is the gap this closes.
    if user is not None and user.role == OPERATOR:
        if user.assigned_modes:
            group = db.get(TemplateGroup, job.group_id)
            if group is None or group.mode not in user.assigned_modes:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
        elif job.assigned_operator_id not in (None, user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    # A GK2 user's assigned_modes is the REAL access gate (see User.assigned_modes) - every
    # job endpoint goes through here, so this is the one place that has to enforce it.
    # list_jobs filtering by it alone only hid a restricted job from the LIST; it never
    # actually stopped opening or acting on one by a known/guessed id, which is the gap this
    # closes - same 404-not-found shape as the operator check above.
    if user is not None and user.role == MANAGER:
        from app.models.user_template import assigned_group_ids

        if job.group_id not in assigned_group_ids(db, user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if user is not None and user.role == GK2:
        group = db.get(TemplateGroup, job.group_id)
        if group is None or group.mode not in (user.assigned_modes or []):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
        # Second, independent gate: which GK1/operator's jobs this gk2 account may see at
        # all (see User.assigned_operator_ids) - null/empty means unrestricted (opposite of
        # assigned_modes' own null meaning, see that field's own comment), so this only
        # narrows anything once the Tenant Admin has actually set a list.
        if user.assigned_operator_ids and job.assigned_operator_id not in user.assigned_operator_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


# Statuses that describe where a job ENDED UP, as opposed to where it is waiting. A stage
# override says "this job is parked on such-and-such a screen", which stops being true the
# moment the job reaches one of these - so these win over it.
_SETTLED = {"processing", "completed", "failed"}

# The stages an operator works through, in order. The words the job list, the job header and
# the history all use — one list, so they cannot drift apart. The backend can only OBSERVE
# three of them (capture, validation, and the end); the ones between are known from what the
# operator recorded moving to.
_OPERATOR_STAGES = (
    "Document Capture",
    "Data Extraction",
    "Data Validation",
    "Dump Data",
    "Manual Data Entry",
    "IRN Processing",
    "ERP Submission",
)


def _fmt_total(n: float) -> str:
    return f"{n:.3f}".rstrip("0").rstrip(".")


def _compare_rows(src: list, tgt: list, *, party: bool = False) -> tuple[str, str, str]:
    """Row-by-row comparison of two line-item columns.

    Returns (status, source_summary, target_summary). Any differing row makes the whole
    check a mismatch, and a differing row COUNT is itself a mismatch — a packing list
    listing fewer items than the invoice is exactly what this is meant to catch.

    UNLESS the column is plain numbers (a weight, a piece count, a quantity) - a bill of
    lading's one aggregate gross weight legitimately has fewer "rows" than a weight list's
    per-carton breakdown, and demanding equal counts there reported a false mismatch on
    every such job. For a numeric column, an unequal count instead compares the TOTAL each
    side implies, and only disagrees if the totals themselves don't add up. A column of
    text (descriptions, part codes) has no sensible total, so it keeps the strict rule.

    `party` is passed straight through to compare_values - see there for what it changes.
    """
    if not src or not tgt:
        return "missing", f"{len(src)} rows" if src else None, f"{len(tgt)} rows" if tgt else None
    if len(src) != len(tgt):
        src_total, tgt_total = numeric_total(src), numeric_total(tgt)
        if src_total is not None and tgt_total is not None:
            st = "match" if math.isclose(src_total, tgt_total, rel_tol=0.02, abs_tol=0.5) else "mismatch"
            return (st, f"{len(src)} rows, total {_fmt_total(src_total)}",
                    f"{len(tgt)} rows, total {_fmt_total(tgt_total)}")
        return "mismatch", f"{len(src)} rows", f"{len(tgt)} rows"
    worst = "match"
    first_bad = None
    for i, (a, b) in enumerate(zip(src, tgt), start=1):
        st = compare_values(a, b, party=party)
        if st == "match":
            continue
        if first_bad is None:
            first_bad = (i, a, b)
        worst = "mismatch" if st == "mismatch" else ("review" if worst == "match" else worst)
    if worst == "match":
        return "match", f"{len(src)} rows, all matched", f"{len(tgt)} rows, all matched"
    i, a, b = first_bad
    return worst, f"row {i}: {a}", f"row {i}: {b}"


_STATUS_RANK = {"match": 0, "review": 1, "mismatch": 2, "missing": 3}


def _best_cross_compare(s_candidates: list, t_candidates: list, *,
                        party: bool = False) -> tuple[str, str | None, str | None]:
    """Compare every (source, target) pair and keep the best result.

    Needed because a "whole job" document (set_index is None — a bill of lading with no
    invoice number of its own to pair on) can carry MORE THAN ONE real value for the same
    mark when there is more than one such file on the job — three separate bills of lading,
    one per invoice, none of which name an invoice number the pairing in doc_sets.py could
    have used. Comparing only the FIRST of those values against every invoice set (the old
    behaviour) reported a false mismatch whenever the invoice actually matched a LATER file,
    and a false "missing" whenever the first file's own value was blank while a later one
    held the real one — exactly "the document has the value, it just didn't get compared".
    Trying every pair finds a real match wherever one genuinely exists, and only falls back to
    mismatch/missing when NONE of the candidates agree.

    `party` is passed straight through to compare_values - see there for what it changes.
    """
    best: tuple[str, str | None, str | None] | None = None
    for sv in s_candidates:
        for tv in t_candidates:
            st = compare_values(sv, tv, party=party)
            if best is None or _STATUS_RANK[st] < _STATUS_RANK[best[0]]:
                best = (st, sv, tv)
                if st == "match":
                    return best
    return best or ("missing", None, None)


def _best_rows_compare(s_candidates: list[list], t_candidates: list[list], *,
                       party: bool = False) -> tuple[str, str, str]:
    """_best_cross_compare's counterpart for a per-row column: a whole-job document with more
    than one file (three separate weight lists, none tied to one invoice set) contributes one
    row-list PER FILE rather than one collapsed list. Try every source-file/target-file
    pairing through _compare_rows and keep the best result, instead of only ever comparing
    against whichever file's rows the database happened to return first."""
    if not s_candidates and not t_candidates:
        return "missing", None, None
    best: tuple[str, str, str] | None = None
    for s_rows in (s_candidates or [[]]):
        for t_rows in (t_candidates or [[]]):
            st, sv, tv = _compare_rows(s_rows, t_rows, party=party)
            if best is None or _STATUS_RANK[st] < _STATUS_RANK[best[0]]:
                best = (st, sv, tv)
                if st == "match":
                    return best
    return best


def _best_rows_to_scalar_compare(
    row_candidates: list[list], scalar_candidates: list, *, party: bool = False,
) -> tuple[str, str | None, str | None]:
    """One side of the link is a per-row numeric column (an Invoice's quantity, one value per
    product line); the other is a single job-level value with no rows of its own at all (a
    Packing List's one aggregate total_quantity, never split per line on that document).

    Neither _best_rows_compare (needs rows on both sides) nor _best_cross_compare (needs a
    single value on both sides) fits this shape - the old routing treated the scalar side as
    "zero rows" and reported "missing" without ever looking at the real value sitting right
    there, which is exactly the reported bug: a packing list's total_quantity against an
    invoice's own per-line quantities came back unverified instead of checked.

    Same rule _compare_rows already uses for two row lists of UNEQUAL length - sum whichever
    side has rows (via numeric_total, so a non-numeric column such as descriptions correctly
    refuses to produce a total) and compare that sum against the other side's own value with
    the same numeric tolerance. A non-numeric row column, or a scalar that isn't a number
    either, has no sensible total to compare - "missing", not a guessed match or mismatch.
    """
    if not row_candidates or not scalar_candidates:
        return "missing", None, None
    best: tuple[str, str | None, str | None] | None = None
    for rows in row_candidates:
        row_total = numeric_total(rows)
        for scalar in scalar_candidates:
            scalar_total = numeric_total([scalar]) if scalar is not None else None
            if row_total is None or scalar_total is None:
                st, sv, tv = "missing", (f"{len(rows)} rows" if rows else None), scalar
            else:
                st = "match" if math.isclose(row_total, scalar_total, rel_tol=0.02, abs_tol=0.5) else "mismatch"
                sv, tv = f"{len(rows)} rows, total {_fmt_total(row_total)}", scalar
            if best is None or _STATUS_RANK[st] < _STATUS_RANK[best[0]]:
                best = (st, sv, tv)
                if st == "match":
                    return best
    return best or ("missing", None, None)


def _numeric_total_field(single_values: dict, row_label: str) -> float | None:
    """This document's own printed TOTAL for a line-item column, when the template also
    captures one as an ordinary single-value field alongside the row-level one - e.g.
    "total_quantity" next to "item_quantity". None when no such field exists on this
    document, or its value isn't numeric - the row-count decision this backs then falls
    back to the plain "more rows" preference, same as before this existed.
    """
    bare = re.sub(r"^(item|products?|product)_", "", row_label, flags=re.IGNORECASE)
    for candidate in (f"total_{bare}", f"{bare}_total"):
        for key, value in single_values.items():
            if key.lower() == candidate.lower():
                total = numeric_total([value])
                if total is not None:
                    return total
    return None


_CONTAINER_NUMBER_RE = re.compile(r"^[A-Z]{4}\d{7}$")


def _is_valid_container_number(value) -> bool:
    """ISO 6346: exactly 4 letters then 7 digits. A prompt alone ("a 3-letter code is a seal
    number, not a container number") isn't reliable enough on its own - JOB-7372E8 extracted
    5 real containers (WHSU...) correctly interleaved with 5 of their own seal numbers
    (WHA...), one row each, because the model still read the seal number's row as if it were
    a second container. This is the deterministic backstop: whatever the model returns for
    a container_number mark, a row that isn't actually 4 letters + 7 digits is dropped
    outright rather than trusted, no matter how confidently the model read it off the page.
    """
    return bool(_CONTAINER_NUMBER_RE.match(str(value or "").strip().upper()))


# A container number as carriers actually PRINT it: "FFAU 810832-9", "FFAU-810832-9",
# "FFAU 8108329", or run straight into the seal ("FFAU8108329 SEAL SITA222875"). Letters may
# not be the tail of a longer word, and the check digit may not be followed by more digits.
_CONTAINER_IN_TEXT_RE = re.compile(r"(?<![A-Z])([A-Z]{4})[\s./-]*(\d{6})[\s./-]*(\d)(?!\d)")


def _normalize_container_number(value) -> str:
    """The 11-character ISO 6346 form of whatever the model returned for a container_number.

    The format check above is strict on purpose (it is what keeps seal numbers out), but it
    was being handed the number exactly as printed. A real container written "FFAU 810832-9",
    or returned with its seal glued on, failed it and was DROPPED - while the same container's
    other fields (its type, read in their own pass) were kept. JOB-88572C showed the result:
    a "Container 1" card with a type and no container-number box at all, and an ERP import
    sent with the container number blank. Pulling the one real container number out first
    means a correct read is no longer thrown away; anything with no container number in it at
    all comes back unchanged, so the format check still refuses it.
    """
    raw = str(value or "").strip().upper()
    if _CONTAINER_NUMBER_RE.match(raw):
        return raw
    m = _CONTAINER_IN_TEXT_RE.search(raw)
    return "".join(m.groups()) if m else raw


_BL_DATE_NEVER_FUTURE_LABELS = {"HBL Date", "MBL Date"}


def _clamp_bl_date_not_future(label_name: str, value: str | None) -> str | None:
    """A Bill of Lading's own issue/on-board date is never in the future - the shipment has
    already been made by the time this document exists. Found live on JOB-3DA007: an
    Expeditors sea waybill printed "10/11/26", read day-first (the fixed rule every date
    prompt uses) as 10 Nov 2026 - a date still in the future - when the carrier actually
    meant 11 Oct 2026, month-first. Most carriers really do print day-first, so the prompt's
    assumption stays the default; this is the deterministic backstop for the ones that
    don't: whenever that reading lands after today, swapping the day and month back is what
    was actually printed, since a BL can only be dated today or earlier.
    """
    if label_name not in _BL_DATE_NEVER_FUTURE_LABELS or not value:
        return value
    try:
        parsed = datetime.strptime(value, "%d-%b-%Y").date()
    except ValueError:
        return value
    today = datetime.now(timezone.utc).date()
    if parsed <= today:
        return value
    if not (1 <= parsed.day <= 12):
        # Can't be reread as a month - the order was never ambiguous, nothing to swap.
        return value
    try:
        swapped = date(parsed.year, parsed.day, parsed.month)
    except ValueError:
        return value
    return swapped.strftime("%d-%b-%Y") if swapped <= today else value


def _is_truncated_reference_number(value: str, ocr_text: str) -> bool:
    """A real container number is always printed as its own complete 11-character token -
    never as the front of a longer run of digits. Found live on a 3-page OOCL waybill: the
    continuation page's own blank "CNTR. NOS." section sits right under a header reading
    "SEA WAYBILL NO.: OOLU2172231880" - 14 characters, not a container number at all - and
    the model truncated it down to "OOLU2172231" (dropping the trailing "880") specifically
    because that prefix happens to fit the 4-letters-then-7-digits shape. The format check
    alone can't catch this - the truncated fragment passes it perfectly.

    If EVERY place this exact value occurs in the document's own OCR text is immediately
    followed by another digit, it is a fragment of something longer, never a complete,
    standalone container number - reject it. A single clean, standalone occurrence anywhere
    is enough to trust it, even if the same digits also happen to appear as a prefix of some
    longer number elsewhere on the page.
    """
    if not ocr_text or not value:
        return False
    found_any = False
    for m in re.finditer(re.escape(value), ocr_text, re.IGNORECASE):
        found_any = True
        end = m.end()
        if end >= len(ocr_text) or not ocr_text[end].isdigit():
            return False
    return found_any


def _row_sums_disagree(rows_a: list, rows_b: list, labels: list[str]) -> bool:
    """Two independent reads of the SAME table (OCR text vs the page image) can agree on the
    row COUNT while still disagreeing on individual VALUES - a value dropped from the middle
    of the table shifts everything after it, and a value borrowed from elsewhere on the page
    (the table's own grand total, a neighbouring row) can fill the resulting gap and still
    produce the RIGHT row count by coincidence. run_extraction's existing text-vs-vision
    cross-check only ever compares row COUNTS (see _row_read_looks_broken and the caller right
    after it) - structurally blind to exactly this failure, found live: an invoice's own
    item_quantity read 7 rows both ways, the count no one had reason to doubt, while one row's
    real value had been dropped and a dollar total misread in its place.

    Layout-independent by construction: it never asks what the table LOOKS like, only whether
    the two reads' own numeric columns add up to the same thing - the same arithmetic check
    _best_rows_to_scalar_compare already uses to verify a job's documents against EACH OTHER,
    applied here to verify one document's two READING METHODS against each other before either
    is trusted. A column that isn't numeric on both sides (descriptions, part codes) has
    nothing to reconcile and is silently skipped, not treated as evidence either way.
    """
    for label in labels:
        total_a = numeric_total([r.get(label) for r in rows_a])
        total_b = numeric_total([r.get(label) for r in rows_b])
        if total_a is None or total_b is None:
            continue
        if not math.isclose(total_a, total_b, rel_tol=0.02, abs_tol=0.5):
            return True
    return False


def _link_source_key(link: CrossDocLink) -> str:
    """A CrossDocLink's source id, whichever side is actually set - a mark or a custom
    field, never both. See CrossDocLink.source_custom_field_id."""
    return link.source_mark_id or link.source_custom_field_id


def _memo(cache: dict | None, key, make):
    """One answer per request for data that is the same for every job on one template - the
    jobs list passes a dict (see list_jobs); a single job passes None and simply asks."""
    if cache is None:
        return make()
    if key not in cache:
        cache[key] = make()
    return cache[key]


# The only columns the verification check reads from a job's field values. The list loads
# these for a whole page at once instead of every column of every value, one job at a time -
# 18 Dec 2026 that per-job read was ~17% of the database server's traffic.
_FINDINGS_FV_COLUMNS = ("job_id", "mark_id", "custom_field_id", "row_index", "set_index",
                        "job_document_id", "extracted_value", "corrected_value")


def _findings_values_by_job(db: Session, job_ids: list[str]) -> dict[str, list]:
    out: dict[str, list] = {jid: [] for jid in job_ids}
    if not job_ids:
        return out
    cols = [getattr(JobFieldValue, c) for c in _FINDINGS_FV_COLUMNS]
    for fv in db.query(JobFieldValue).options(load_only(*cols)).filter(JobFieldValue.job_id.in_(job_ids)):
        out[fv.job_id].append(fv)
    return out


def _hidden_mark_ids(db: Session, group_id: str) -> set[str]:
    """Document fields (marks) any of this template's screen layouts lists as hidden."""
    from app.models.screen_layout import ScreenLayout

    out: set[str] = set()
    for (layout,) in db.query(ScreenLayout.layout).filter(ScreenLayout.group_id == group_id).all():
        refs = layout.get("hidden") if isinstance(layout, dict) else None
        for ref in refs or []:
            if isinstance(ref, str) and ref.startswith("m:"):
                out.add(ref[2:])
    return out


def _verification_findings(db: Session, job: Job, links: list | None = None, *,
                           fvs: list | None = None, cache: dict | None = None) -> list[dict]:
    """Every cross-document check on this job — one per (link, set).

    Verification runs SET BY SET: invoice 2 is checked against its own packing list, the one
    carrying the same invoice number, never the one that happened to be uploaded second. The
    pairing is done in run_extraction (see app/core/doc_sets.py) and recorded on set_index.

    Comparing across sets is the failure that matters here, because it does not look like a
    failure: it reports a confident tick between two documents that were never meant to agree.

    A document that belongs to no single set — one bill of lading covering all three invoices —
    is checked against EVERY set, since it genuinely does describe all of them.

    ONE implementation, shared by the stage gate and the verification screen. They were two
    near-identical copies with a comment insisting they must agree, which is how they drifted.
    """
    links = links if links is not None else db.query(CrossDocLink).filter(
        CrossDocLink.group_id == job.group_id).all()
    # A field the template hides from the job screen (Screen Designer layout "hidden" list -
    # e.g. LUT No on Sea/Air Export) is not checked here either: a check the operator can
    # neither see the field of nor fix would only block the job. The link itself is kept, so
    # taking the field off the hidden list brings the check back.
    hidden = _memo(cache, ("hidden", job.group_id), lambda: _hidden_mark_ids(db, job.group_id))
    if hidden:
        links = [l for l in links if l.source_mark_id not in hidden and l.target_mark_id not in hidden]
    if not links:
        return []

    # Whether each link's OWN field is a company name/address (Consignee, Exporter, Supplier
    # Name/Address, ...) rather than a description/dosage/part code - see
    # compare_values(party=...) for why that changes how close a "close enough" text match
    # has to be. Looked up once per link rather than per set, and by either side's label so a
    # link between two documents naming the same party differently still gets it.
    #
    # A link's SOURCE is a mark or a custom field, never both - see
    # CrossDocLink.source_custom_field_id. _link_source_key returns whichever id is set, and
    # every dict below (mark_labels, vals, wide_vals, rws, wide_rows) is keyed on that same id
    # regardless of which table it actually names, so the rest of this function never needs to
    # know which kind a given key is.
    mark_ids = {link.target_mark_id for link in links}
    custom_field_ids = set()
    for link in links:
        if link.source_mark_id is not None:
            mark_ids.add(link.source_mark_id)
        else:
            custom_field_ids.add(link.source_custom_field_id)
    def _labels() -> dict:
        labels = {
            m.id: m.label_name
            for m in db.query(FieldMark).filter(FieldMark.id.in_(mark_ids)).all()
        } if mark_ids else {}
        if custom_field_ids:
            from app.models.custom_field import CustomField

            labels.update({
                c.id: c.label_name
                for c in db.query(CustomField).filter(CustomField.id.in_(custom_field_ids)).all()
            })
        return labels

    mark_labels = _memo(cache, ("labels", frozenset(mark_ids), frozenset(custom_field_ids)), _labels)
    party_by_link = {
        link.id: (is_party_field(mark_labels.get(_link_source_key(link)))
                 or is_party_field(mark_labels.get(link.target_mark_id)))
        for link in links
    }

    if fvs is None:
        fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    vals: dict[tuple, str] = {}          # (set, mark) -> job-level value
    rws: dict = {}                       # (set, mark) -> {row number: value}, then a list
    # mark -> EVERY value seen on a whole-job document, not just the first — see
    # _best_cross_compare for why more than one can be real (several bills of lading, one per
    # invoice, none carrying an invoice number of their own to be given a real set_index).
    wide_vals: dict[str, list[str | None]] = {}
    # (mark, job_document_id) -> {row number: value} — kept apart PER FILE rather than
    # collapsed into one dict keyed on mark alone. A whole-job document (set_index None) can
    # have more than one file - three separate weight lists, none carrying an invoice number
    # to be paired on - and each file's OWN row numbering restarts at row 1. Collapsing them
    # into one bucket by row number kept only whichever file's row 1 the database happened
    # to return first and threw the rest away, the exact row-level version of the
    # single-value wide_vals bug above. Grouping by file first and turning each file's rows
    # into its own candidate list (below) fixes that while still never blindly appending two
    # files' rows into one inflated list — a genuine accidental re-upload of the same file
    # just becomes two identical candidates, which compares the same either way.
    wide_rows_by_file: dict[tuple[str, str | None], dict] = {}
    for fv in fvs:
        # A custom-field-sourced link needs that field's OWN values here too - previously
        # only fv.mark_id was ever a real link endpoint, so a custom field's JobFieldValue
        # rows were skipped outright. Sharing one key space between mark ids and custom
        # field ids is safe: only a key an actual link names ever gets looked up below, and
        # the two id spaces don't collide (different tables, both UUIDs).
        key = fv.mark_id or fv.custom_field_id
        if key is None:
            continue
        if fv.row_index is None:
            if fv.set_index is None:
                wide_vals.setdefault(key, []).append(fv.value)
            else:
                vals[(fv.set_index, key)] = fv.value
        else:
            if fv.set_index is None:
                slot = wide_rows_by_file.setdefault((key, fv.job_document_id), {})
            else:
                slot = rws.setdefault((fv.set_index, key), {})
            if not (slot.get(fv.row_index) or "").strip():
                slot[fv.row_index] = fv.value or ""
    rws = {k: [v for _, v in sorted(d.items())] for k, d in rws.items()}
    wide_rows: dict[str, list[list]] = {}
    for (mark_id, _doc_id), d in wide_rows_by_file.items():
        wide_rows.setdefault(mark_id, []).append([v for _, v in sorted(d.items())])

    sets = sorted({k[0] for k in vals} | {k[0] for k in rws}) or [1]
    accepted = set(job.accepted_verifications or [])
    out: list[dict] = []
    def _scalar_candidates(key: str, s: int) -> list:
        return (
            [vals[(s, key)]] if (s, key) in vals
            else wide_vals.get(key) or [None]
        )

    for s in sets:
        for link in links:
            party = party_by_link[link.id]
            src_key = _link_source_key(link)
            s_row_candidates = (
                [rws[(s, src_key)]] if (s, src_key) in rws
                else wide_rows.get(src_key) or []
            )
            t_row_candidates = (
                [rws[(s, link.target_mark_id)]] if (s, link.target_mark_id) in rws
                else wide_rows.get(link.target_mark_id) or []
            )
            s_has_rows, t_has_rows = bool(s_row_candidates), bool(t_row_candidates)
            if s_has_rows and t_has_rows:
                st, sv, tv = _best_rows_compare(s_row_candidates, t_row_candidates, party=party)
            elif s_has_rows != t_has_rows:
                # Exactly one side is a per-row field (several product lines) - the other is
                # a single job-level value with no rows of its own at all, e.g. a Packing
                # List's one aggregate total_quantity against an Invoice's own item_quantity
                # PER LINE. The old code read the scalar side as "zero rows" and reported
                # missing without ever looking at the real value sitting right there - this
                # sums the row side and compares that sum against the other side's own value,
                # see _best_rows_to_scalar_compare.
                if s_has_rows:
                    st, sv, tv = _best_rows_to_scalar_compare(
                        s_row_candidates, _scalar_candidates(link.target_mark_id, s), party=party)
                else:
                    st, tv, sv = _best_rows_to_scalar_compare(
                        t_row_candidates, _scalar_candidates(src_key, s), party=party)
            else:
                s_candidates = _scalar_candidates(src_key, s)
                t_candidates = _scalar_candidates(link.target_mark_id, s)
                if all(c is None for c in s_candidates) and all(c is None for c in t_candidates):
                    # Neither document in this set carries the field. Nothing to report —
                    # and reporting it would bury the real findings under empty rows once a
                    # job has several sets.
                    continue
                st, sv, tv = _best_cross_compare(s_candidates, t_candidates, party=party)
            # Keyed on the actual compared VALUES, not just the link+set - an acceptance
            # used to be keyed on link identity alone, so a value corrected or recomputed
            # AFTER being accepted (see correct_field_value, recompute_mark,
            # recompute_custom_field - none of them touch accepted_verifications) kept
            # reading as accepted even though the operator never looked at the NEW values,
            # only whatever was there before. A short hash of what is actually being shown
            # makes an old acceptance stop applying the instant either side's value
            # changes, without any of those write paths needing to know this exists.
            content = hashlib.sha256(f"{sv}\x00{tv}".encode()).hexdigest()[:10]
            fid = f"{link.id}#{s}#{content}"
            out.append({
                "id": fid, "link": link, "set_index": s,
                "source_value": sv, "target_value": tv,
                "status": st, "accepted": fid in accepted,
            })
    return out


_VERDICT_STATUS_RE = re.compile(r"^\s*(MATCH|MISMATCH|CANNOT VERIFY)\b")


def _self_verifying_findings(db: Session, job: Job, *, fvs: list | None = None,
                             cache: dict | None = None) -> list[dict]:
    """Some custom fields ARE their own cross-document check: their AI prompt already reads
    several documents and reconciles them itself, returning a verdict in the shape "MATCH -
    ...", "MISMATCH - ..." or "CANNOT VERIFY - ..." (e.g. Air Import's "Quantity
    Verification", "Amount Verification"). A plain computed total worth showing alongside
    them for context (a "... (Calculated)" field, e.g. "Total Amount (Calculated)") rides
    along too, as an informational row that never blocks.

    Neither kind has a target mark to link against through CrossDocLink - that model is for
    a field checked against ONE other document's mark (see source_custom_field_id), not for a
    field that already checked several documents on its own - so these never become
    CrossDocLink rows at all. They are folded into the SAME gate (_job_stage) and the SAME
    Cross Docs Verification screen as mark-to-mark links, so a real MISMATCH here blocks a
    job exactly like one does - detected from the VALUE's own shape, not a hardcoded list of
    field names, so any future field using the same MATCH/MISMATCH convention picks this up
    automatically.

    A field already linked to a mark through a real CrossDocLink is excluded here - it
    already gets a row through _verification_findings, and showing the SAME field a second
    time, unlinked, would just duplicate it. Checked by an actual CrossDocLink row, not the
    verify_with_other_document flag alone - the flag is set by the /link-marks endpoint, but
    the link itself, not the flag, is what _verification_findings actually keys off.
    """
    from app.models.custom_field import CustomField

    def _candidates() -> list:
        fields = (
            db.query(CustomField)
            .filter(CustomField.group_id == job.group_id, CustomField.kind == "ai")
            .all()
        )
        already_linked = {
            link.source_custom_field_id
            for link in db.query(CrossDocLink).filter(
                CrossDocLink.group_id == job.group_id,
                CrossDocLink.source_custom_field_id.isnot(None),
            ).all()
        }
        return [
            cf for cf in fields
            if cf.id not in already_linked
            and ("verification" in cf.label_name.lower()
                 or cf.label_name.strip().lower().endswith("(calculated)"))
        ]

    candidates = _memo(cache, ("self_verifying", job.group_id), _candidates)
    if not candidates:
        return []
    candidate_ids = {cf.id for cf in candidates}
    if fvs is not None:      # the list already holds this job's values (see list_jobs)
        fvs = {fv.custom_field_id: fv.value for fv in fvs
               if fv.row_index is None and fv.custom_field_id in candidate_ids}
    else:
        fvs = {
            fv.custom_field_id: fv.value
            for fv in db.query(JobFieldValue).filter(
                JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                JobFieldValue.custom_field_id.in_(candidate_ids),
            ).all()
        }
    accepted = set(job.accepted_verifications or [])
    out: list[dict] = []
    for cf in candidates:
        value = (fvs.get(cf.id) or "").strip()
        verdict = _VERDICT_STATUS_RE.match(value)
        if verdict:
            word = verdict.group(1)
            status = "match" if word == "MATCH" else "mismatch" if word == "MISMATCH" else "review"
        elif value:
            status = "match"  # an informational figure - never blocks on its own
        else:
            status = "missing"
        fid = f"cf:{cf.id}"
        out.append({
            "id": fid, "custom_field": cf, "value": value or None,
            "status": status, "accepted": fid in accepted,
        })
    return out


def _job_stage(db: Session, job: Job, links: list | None = None, *,
               fvs: list | None = None, cache: dict | None = None) -> str:
    """Where the job sits in the pipeline, for the operator's list/badge:
    Documents → Verification → ERP Entry → Completed.

    The override used to win over EVERYTHING, including a job that had finished. Putting a job
    back on ERP Entry sets that override, and nothing ever cleared it - so a job could run all
    thirty steps, be marked completed, and still sit in the list as "ERP Entry" while its own
    history popup said "Completed" two lines down. Where a job ENDED is not something an
    override about where it was waiting can contradict.

    `links` lets a caller enriching MANY jobs at once (see list_jobs) pass in this job's
    template's CrossDocLink rows, prefetched ONCE per group_id rather than once per job - every
    job on the same template reads the identical rows here, and re-querying them per job was
    measured as half the total cost of listing every job in a tenant. None (the default)
    preserves the original per-job query for any caller handling a single job (_build_detail).
    """
    if job.status == "processing":
        return "Running"
    if job.status == "possible_duplicate":
        # A NEW job's extracted data matched an EXISTING job's, before either ever reached the
        # ERP - an operator decision, not an ERP outcome. Unrelated to the ERP itself reporting
        # "this record already exists" during submission - that outcome is folded into "failed"
        # by persist_run_outcome, on the user's own call: just Completed or Failed, nothing else.
        return "Possible Duplicate"
    if job.status == "failed":
        return "Failed"
    if job.status == "completed":
        return "Completed"
    if job.stage_override:  # a manual override, for a job that has not settled anywhere yet
        return job.stage_override
    # A FAILED ERP run deliberately leaves job.status on "extracted" so the job can be retried.
    # Without this, the fall-through below then recomputes the stage from verification findings
    # and the operator's own recorded progress - and lands on "Data Validation" for any job
    # that never happened to record an "ERP Submission" event. The operator clicks a job the
    # list has just badged "Failed", and opens on the validation tab, with no failure banner
    # and no "Retry & Proceed" button anywhere in sight.
    #
    # Answered here rather than by setting stage_override at each of the three places a
    # failure is recorded: this one place also fixes the jobs that have ALREADY failed (8 on
    # production as of 2026-11-11, every one of them with stage_override None), needs no data
    # migration, and cannot drift the way three separate assignments can. The explicit
    # override above still wins, so the Retry endpoint's own stage_override is unaffected.
    #
    # The badge is NOT computed from this: _outer_status returns "Failed" from gk2_status
    # before it ever looks at the stage, so a failed job still reads "Failed" everywhere.
    if job.gk2_status == "failed":
        return "ERP Submission"
    if job.status != "extracted":
        return "Document Capture"
    links = links if links is not None else (
        db.query(CrossDocLink).filter(CrossDocLink.group_id == job.group_id).all()
    )
    # The same findings the verification screen shows, computed once in one place — so this
    # gate and that screen can no longer disagree about whether the job may be submitted.
    # `links` empty means no findings at all (nothing to disagree) - that used to skip
    # straight to ERP Submission below without a human ever seeing the extracted data. A
    # template having no cross-document checks is not the same as needing no review.
    for f in _verification_findings(db, job, links, fvs=fvs, cache=cache):
        if f["accepted"]:
            continue
        if f["status"] in BLOCKING_VERIFICATION_STATUSES:
            return "Data Validation"  # something genuinely disagrees — a human must approve
    for f in _self_verifying_findings(db, job, fvs=fvs, cache=cache):
        if f["accepted"]:
            continue
        if f["status"] in BLOCKING_VERIFICATION_STATUSES:
            return "Data Validation"  # a field's own reconciliation reported MISMATCH
    from app.core import money_checks

    for f in money_checks.findings(db, job):   # [] unless MONEY_CHECKS is on
        if not f["accepted"] and f["status"] in BLOCKING_VERIFICATION_STATUSES:
            return "Data Validation"  # the invoice's own numbers do not add up
    # Past validation - or nothing to validate at all. Either way a human must still look at
    # the extracted data at least once before it is ready for ERP entry; WHERE past that -
    # Dump Data, Manual Data Entry, ERP Submission - is something only the operator's own
    # recorded progress can say, so use the last stage they recorded moving to.
    moved = (
        db.query(JobEvent)
        .filter(JobEvent.job_id == job.id, JobEvent.stage.isnot(None))
        .order_by(JobEvent.created_at.desc())
        .first()
    )
    if moved is None:
        # Never been reviewed at all - this is also what a no-cross-check template hits the
        # very first time, instead of skipping straight past review.
        return "Data Validation"
    if moved.stage in _OPERATOR_STAGES:
        return moved.stage
    return "ERP Submission"


def _missing_mandatory_documents(
    db: Session, job: Job,
    *, job_documents: list["JobDocument"] | None = None,
    group_docs: list["TemplateDocument"] | None = None,
) -> list[str]:
    """Names of the mandatory documents this job still has not received, in template order -
    the same required-vs-filled test _maybe_auto_extract/_outer_status's own "Document
    Capture" branch already use to decide the job is still waiting on paperwork, exposed here
    so the list itself (not just the fact that something is missing) can be shown wherever the
    job's status is - JobOut/JobDetailOut's own missing_documents field.

    `job_documents`/`group_docs`, when given, replace the `job.documents`/`group.documents`
    lazy-loads below - see list_jobs' own "missing"/"new" category branch, which checks this
    for every candidate job and found live (2026-11-03) that leaving these as plain lazy-loads
    meant one extra database round trip PER JOB PER FIELD just to render the list - 40 jobs on
    screen was 80+ queries competing for a connection, which is what jammed the whole site. The
    caller batches both in ONE query apiece across every candidate instead.
    """
    if group_docs is not None:
        tdocs = group_docs
    else:
        group = db.get(TemplateGroup, job.group_id)
        if group is None:
            return []
        tdocs = group.documents
    if job_documents is not None:
        docs = job_documents
    elif "documents" in sa_inspect(job).unloaded:
        # Only the slot and the file are read - not each document's reading data (18 Dec 2026:
        # the list loaded it for every job on the page, every 15 s, in every open tab).
        docs = (db.query(JobDocument.template_document_id, JobDocument.file_path)
                .filter(JobDocument.job_id == job.id).all())
    else:
        docs = job.documents
    filled_ids = {d.template_document_id for d in docs if d.file_path}
    return [td.name for td in tdocs if td.is_required and td.id not in filled_ids]


# Any job in one of these states is a genuinely terminal or already-dispatched outcome -
# _outer_status never reinterprets it as "Missing Documents" even if a document happens to be
# absent by then (e.g. cleaned up after completion). Kept as one shared tuple so the Jobs list's
# "missing" category/dashboard group can narrow down to the same candidates before running the
# real per-job check below, instead of silently drifting from _outer_status's own exclusions.
_MISSING_DOCS_EXCLUDED_STATUSES = (
    "processing", "possible_duplicate", "failed", "completed", "extracting",
)


def _is_missing_documents(
    db: Session, job: Job,
    *, job_documents: list["JobDocument"] | None = None,
    group_docs: list["TemplateDocument"] | None = None,
) -> bool:
    """Whether _outer_status would currently read this job as "Missing Documents" - the exact
    same precedence/exclusions as that function's own check. Factored out so the Jobs list's
    "missing" category and the dashboard's "Missing Documents" box can filter/count by it
    directly, instead of the cheaper status=="draft" approximation this used to be - found live
    to be wrong: a job extracted once, then stripped of every document afterward, stays
    status=="extracted" forever, so it IS "Missing Documents" (outer_status agrees) but was
    invisible to this screen entirely under the old approximation.

    `job_documents`/`group_docs` just pass through to _missing_mandatory_documents - see its
    own docstring.
    """
    if job.gk2_status is not None:
        return False
    # Still being filled - a mail-created job is committed before its attachments are
    # classified into slots, and during those seconds it genuinely has no documents yet. See
    # _outer_status's own version of this check; the two must agree, or the badge on a job
    # and the list it is counted in say different things about the same job.
    # Except a job held for a zip password (app/core/zip_passwords.py): it IS missing its
    # documents - nothing has been read yet - and is listed under Missing Documents, with its
    # own "Waiting for Password" badge.
    if job.stage_override == "Waiting for Password" and job.status not in _MISSING_DOCS_EXCLUDED_STATUSES:
        return True
    if job.stage_override is not None:
        return False
    if job.status in _MISSING_DOCS_EXCLUDED_STATUSES:
        return False
    return bool(_missing_mandatory_documents(
        db, job, job_documents=job_documents, group_docs=group_docs,
    ))


def _missing_documents_sql_candidates(query, bucket: str | None = None):
    """Cheap SQL narrowing shared by the "missing" dashboard group and Jobs-list category -
    everything _is_missing_documents could ever say yes to. The real per-job document check
    cannot be expressed as a single SQL predicate (it needs each job's own template's documents
    and its own uploaded files), so this only ever narrows the candidates that check then runs
    against in Python, rather than scanning the whole table."""
    query = query.filter(
        Job.gk2_status.is_(None),
        # Same exclusion as _is_missing_documents' own stage_override check - a job still
        # being filled from its email cannot be "missing" anything yet. Narrowing it here
        # too keeps this cheap pass and the Python check from disagreeing about which jobs
        # are even candidates. Except a job held for a zip password (see _is_missing_documents).
        or_(Job.stage_override.is_(None), Job.stage_override == "Waiting for Password"),
        Job.status.notin_(_MISSING_DOCS_EXCLUDED_STATUSES),
    )
    if bucket:
        bounds = _bucket_bounds(bucket)
        if bounds:
            start, end = (b.astimezone(timezone.utc) for b in bounds)
            query = query.filter(Job.created_at >= start, Job.created_at < end)
    return query


def _outer_status(db: Session, job: Job, stage: str | None = None) -> str:
    """The single word shown on the job list and the job header — coarser than the seven-stage
    rail on purpose. The rail's words are screens an operator navigates between; this is the
    answer to "where does this job actually stand", for someone who has not opened it.

    Deliberately layered ON TOP of _job_stage() rather than folded into it: the rail, the Next
    button and the green ticks all key off _job_stage()'s exact words, and changing those to
    read better here would change what gates a job's progress too. This function only picks a
    different word for the same computed stage — nothing it returns feeds back into the gate.

    `stage` lets a caller that already computed _job_stage() for this exact job (every caller,
    in practice - see _job_out/_build_detail) pass it straight through instead of this function
    quietly computing it AGAIN - _job_stage() runs its own verification-findings queries, and
    doing that twice per job is pure waste, sharply felt the moment a job list has more than a
    handful of rows. None (the default) preserves the original one-argument behaviour for any
    caller that has not computed it already.

    The GK1 (operator) -> GK2 sign-off chain (see Job.gk2_status) is checked first: once an
    operator has submitted a job for approval, THAT is what the badge should say, regardless
    of what _job_stage() would otherwise compute from the (frozen, from here on) rail state.
    """
    if job.gk2_status == "pending":
        return "Pending GK2 Approval"
    if job.gk2_status == "irn_document_process":
        return "IRN Document Process"
    if job.gk2_status == "preparing_erp":
        return "AI - Preparing for ERP"
    if job.gk2_status == "entering_erp":
        return "ERP Entry Process Started"
    if job.gk2_status == "submitted":
        return "AI - ERP Submitted"
    if job.gk2_status == "failed":
        return "Failed"
    if job.gk2_status == "already_submitted":
        return "Job Already Exists"
    if job.status == "extracting":
        return "AI - Re-Extraction" if job.extraction_is_rerun else "AI - Processing"
    # Whether every MANDATORY document slot actually has a file yet - the same test
    # _maybe_auto_extract() uses to decide when to fire extraction on its own. Checked here,
    # BEFORE computing the rail stage at all, not only for a job on its first pass - a document
    # removed or swapped out AFTER a job was already extracted (job.status stays "extracted";
    # it never reverts to "draft" just because a slot was cleared) left it reading "GK1 Review"
    # or whatever its last real stage was, with nothing anywhere saying a required document was
    # actually gone. A job that is genuinely finished, failed, flagged a duplicate, or already
    # mid-GK2 keeps its own real word regardless - this never overrides those.
    #
    # ...and never while the job is still BEING filled. A mail-created job is committed
    # before its attachments are classified into slots (the email puller needs the job to
    # exist first, and OCR on a six-page pre-alert is not instant), so for those seconds it
    # is a real, visible job with no documents on it yet. This check then called it "Missing
    # Documents", and operators watched every freshly pulled job appear under Missing
    # Documents and then move to New Jobs a moment later - which reads as the system losing
    # paperwork and finding it again.
    #
    # stage_override is how the puller says so out loud ("Document Classifying"). An explicit
    # statement about where a job IS outranks a verdict derived from slots that nobody has
    # had the chance to fill. It is cleared the moment classification finishes, and this
    # check applies normally from then on - including the case the comment above describes,
    # a document removed after the fact, because nothing sets an override for that.
    if job.gk2_status is None and job.stage_override is None and job.status not in (
        "processing", "possible_duplicate", "failed", "completed",
    ) and _missing_mandatory_documents(db, job):
        return "Missing Documents"
    stage = stage if stage is not None else _job_stage(db, job)
    if stage == "Running":
        return "Submitted"  # the ERP run is in flight — this IS the act of submitting
    if stage == "Document Capture":
        return "Document Capture"
    if stage == "Completed":
        # A real ERP run finishing is, in the words this feature introduced, the entry
        # having been submitted - the same outcome the GK2 placeholder's "submitted" state
        # names, just reached through the (still dormant) real pipeline instead of the timer.
        return "AI - ERP Submitted"
    if stage in ("Duplicate", "Possible Duplicate", "Failed"):
        return stage
    if stage == "Data Extraction":
        # GK1's whole working phase — Required Details Review AND Cross-Document
        # Verification — reads as one "GK1 Review"/"GK1 Reviewing" pair, the same untouched-
        # vs-already-started distinction Data Validation makes right below. Approving a
        # document, or correcting any looked-up/asked value (Dump Data and Manual Data Entry
        # render on this same tab now), both count as "started".
        acted = any(d.approved or d.gk2_approved for d in job.documents) or (
            db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.corrected_value.isnot(None))
            .first()
            is not None
        )
        return "GK1 Reviewing" if acted else "GK1 Review"
    if stage == "Data Validation":
        # Nothing touched yet vs. the operator has started working it: accepting a flagged
        # mismatch or correcting a value are the two ways to leave a mark before the stage
        # itself moves on, so either one means "in progress" rather than "just arrived".
        acted = bool(job.accepted_verifications) or (
            db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.corrected_value.isnot(None))
            .first()
            is not None
        )
        return "GK1 Reviewing" if acted else "GK1 Review"
    if stage in ("Dump Data", "Manual Data Entry", "IRN Processing"):
        return "GK1 Reviewing"
    if stage == "ERP Submission":
        return "Ready for Submission"
    return stage


def _job_category(job: Job) -> str:
    """Which of the four Jobs-list screens this job belongs on:

      "new"       - everything from Pre-Alert up to before the ERP submission actually runs.
      "submitted" - the AI/ERP automation went through at least once (Job.ai_submitted_at
                    set), or it reached the direct Submit Entry path instead (job.status ==
                    "completed", ai_submitted_at never set - a historical/legacy case only,
                    see below). No separate "verified" state exists any more - the old
                    "ERP Verified Jobs" screen/category was removed (2026-11-10, by explicit
                    request): a submitted entry counts the same whether or not Job.
                    erp_verified_at is ever set afterward.

    Applies identically whether this tenant/mode requires GK2 or not - a GK2-skipped job
    (Tenant.gk2_required_by_mode off for its shipment mode) reaches the exact same successful
    outcome a GK2-reviewed one does, via the same _finalize_job_approval ->
    _kick_off_real_erp_submission path, and ai_submitted_at is set identically either way.

    ai_submitted_at, not gk2_status, is the signal - and checked BEFORE job.status, same
    precedence _outer_status itself uses gk2_status with, for a related reason: gk2_status is
    DELIBERATELY reset to None by persist_run_outcome on any LATER run through the regular
    entry screen (an Entry Browser rerun, complete_job), so a stale badge does not linger
    after a fresh attempt - see that function's own comment, and the sync-status endpoint
    built to patch this exact drift by hand. That reset is correct for the badge, but relying
    on the CURRENT gk2_status here would un-submit a job the moment someone re-ran it any
    other way, silently moving it back to New Jobs - confirmed live in production.
    ai_submitted_at is set once and never cleared, so it survives that reset.

    job.status == "failed" always wins over ai_submitted_at, though (see _category_condition's
    own exclusion) - a run that never actually produced a job number is not "mid-flight", it is
    done and done badly, and must not keep reading "submitted" forever just because
    ai_submitted_at still remembers one attempt.
    """
    if job.status == "failed":
        return "new"
    if job.ai_submitted_at is not None:
        return "submitted"
    if job.status == "completed":
        return "submitted"
    return "new"


def _run_extraction_job(job_id: str, only_job_document_id: str | None = None, *,
                        is_rerun: bool = False) -> None:
    """One job's extraction with its own DB session - the body every background path runs
    (the in-process pool below and the Redis extraction queue, app/core/extract_queue.py).
    A crash leaves the job re-runnable ("draft") rather than stuck on AI Processing."""
    from app.db.session import SessionLocal

    db2 = SessionLocal()
    try:
        job2 = db2.get(Job, job_id)
        if job2 is None:
            return
        run_extraction(db2, job2, only_job_document_id=only_job_document_id, is_rerun=is_rerun)
    except Exception:  # noqa: BLE001
        logger.exception("background extraction failed for job %s", job_id)
        db2.rollback()
        job2 = db2.get(Job, job_id)
        # Let the operator try again rather than leave the job stuck reading "AI
        # Processing" forever with nothing actually running.
        if job2 is not None and job2.status == "extracting":
            job2.status = "draft"
            db2.commit()
    finally:
        db2.close()


def _start_extraction_background(
    job_id: str, only_job_document_id: str | None = None, *, is_rerun: bool = False,
) -> bool:
    """Run extraction off the request thread, so an upload or the Extract button returns at
    once instead of sitting on OCR + model calls. Own DB session, same pattern as the parked-
    session resume in main.py: the request's session closes when the endpoint returns, long
    before this finishes.

    Queued, NOT started outright. That session is held for the whole run - its queries are
    quick, but the transaction stays open across every OpenAI call - so one thread per job
    meant one CONNECTION per job, and nothing capped how many jobs that was. See
    extraction_queue for the day that took the site down.

    EXTRACT_QUEUE on: put on the Redis extraction queue instead (app/core/extract_queue.py) -
    it survives restarts and reaches the worker server on a split setup.
    Split servers without it (PROCESS_ROLE web/erp): handed to the worker server through Redis
    (app/core/extraction_dispatch.py). With neither - every server today - nothing changes.
    """
    from app.core import extract_queue, extraction_dispatch
    from app.core.extraction_queue import submit_extraction
    from app.core.process_role import is_split

    if extract_queue.enabled():
        try:
            if not extract_queue.enqueue(job_id, only_job_document_id, is_rerun):
                logger.info("job %s is already on the extraction queue - not queued twice", job_id)
                return False
            return True
        except Exception:  # noqa: BLE001 - never lose a run: fall back to the old path
            logger.exception("job %s: could not queue the extraction - running it the old way", job_id)
    if extraction_dispatch.hand_off(job_id, only_job_document_id, is_rerun):
        return True
    # Only a split worker de-duplicates: there a doorbell message and the startup resume can
    # name the same job. One process doing everything ("all") behaves exactly as before.
    dedupe = is_split()
    if dedupe and not extraction_dispatch.claim(job_id):
        logger.info("job %s is already being read in this process - not starting it twice", job_id)
        return False

    def _go() -> None:
        try:
            _run_extraction_job(job_id, only_job_document_id, is_rerun=is_rerun)
        finally:
            if dedupe:
                extraction_dispatch.release(job_id)

    submit_extraction(_go)
    return True


def _mark_review_started(job: Job) -> None:
    """The first time an operator acts on an extracted job (a correction, a page submitted, a
    Next, a check accepted) - the start of its "Review Time". Stamped once, never moved."""
    if job.review_started_at is None and job.status not in ("draft", "extracting"):
        from datetime import timezone as _tz

        job.review_started_at = datetime.now(_tz.utc)


def _begin_extraction(
    db: Session, job: Job, only_job_document_id: str | None = None, *, is_rerun: bool = False,
) -> None:
    """Common start-of-extraction bookkeeping for the auto-trigger, the Extract button and
    Re-run extraction alike: clear any earlier approvals — a fresh read can change the very
    values that were approved, on Data Extraction and on Data Validation both — then hand off
    to the background thread.

    Also resets where the job APPEARS to stand: a job already moved on to, say, ERP
    Submission before a Rerun kept showing "Ready for Submission" afterward even though the
    data underneath it had just been wiped and re-read from scratch — stage_override wins
    over everything in _job_stage(), and even without it the "last stage the operator
    recorded moving to" query would still find that same old entry. Fresh data means a fresh
    review, so both are reset here exactly like the approval flags above: the override is
    cleared, and a new "Data Validation" JobEvent is recorded the same way record_stage()
    does for an operator's own click, so _job_stage() has a CURRENT answer to fall back to
    instead of a stale one.
    """
    # Only the document actually being re-read loses its approval on a scoped run - the
    # others' content has not changed, so sending an operator back through three documents
    # they already checked is work this is meant to remove, not create.
    approval_scope = db.query(JobDocument).filter(JobDocument.job_id == job.id)
    if only_job_document_id:
        approval_scope = approval_scope.filter(JobDocument.id == only_job_document_id)
    approval_scope.update({"approved": False, "gk2_approved": False}, synchronize_session=False)
    job.validation_approved = False
    job.validation_approved_at = None
    job.validation_approved_by_id = None
    job.gk2_validation_approved = False
    job.gk2_validation_approved_at = None
    job.gk2_validation_approved_by_id = None
    job.gk2_status = None
    job.accepted_verifications = None
    job.stage_override = None
    job.status = "extracting"
    job.extraction_is_rerun = is_rerun
    # Which document a one-document re-read is for, so a restart that interrupts it resumes
    # THAT read rather than re-reading the whole job (app/core/restart_resume.py).
    if job.attachment_notes is None or isinstance(job.attachment_notes, dict):
        _notes = dict(job.attachment_notes or {})
        if only_job_document_id:
            _notes["extract_doc"] = only_job_document_id
        else:
            _notes.pop("extract_doc", None)
        if _notes != (job.attachment_notes or {}):
            job.attachment_notes = _notes
    # A fresh read means a fresh review: "Review Time" restarts from the operator's first
    # action AFTER this extraction finishes (by request, 2026-11-19), not from the first
    # action before it. _mark_review_started stamps it again once they start working the job.
    job.review_started_at = None
    # The note text itself is what job_history's external_status_label reads back to tell a
    # rerun apart from a job's first pass - is_rerun itself is a Job column, not snapshotted
    # onto the JobEvent, so by the time an OLDER event is viewed this note is the only record
    # of which one it was.
    note = (
        "Re-extraction started — back to Data Validation for review" if is_rerun
        else "Extraction started — back to Data Validation for review"
    )
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                    stage="Data Validation", note=note))
    db.commit()
    forget_kept_answers(job.id)      # a read asked for now is read anew; only an interrupted one goes on
    if not only_job_document_id:
        # A large consolidation on a template using the large-job lane: its extraction waits its
        # turn on the lane instead of taking a shared worker (app/core/large_job_lane.py). A
        # one-document re-read stays on the normal path - it is small.
        from app.core.large_job_lane import document_count, is_lane_job, request_extraction

        if is_lane_job(job, db.get(TemplateGroup, job.group_id), document_count(db, job.id)):
            request_extraction(db, job, is_rerun=is_rerun)
            return
    _start_extraction_background(job.id, only_job_document_id=only_job_document_id, is_rerun=is_rerun)


def _maybe_auto_extract(db: Session, job: Job) -> None:
    """Start extraction the moment every MANDATORY document slot is filled — the operator has
    already done what was asked; a button to also press "go read it" is a step nobody wants
    and somebody always forgets. An optional document (TemplateDocument.is_required=False)
    is never waited on. Only fires from a job's first, empty-handed "draft" state, so it
    never fires again from an upload made to replace one document on an already-extracted job
    (that stays a deliberate Re-run).
    """
    if job.status != "draft":
        return
    group = db.get(TemplateGroup, job.group_id)
    if group is None or not group.documents:
        return
    if getattr(group, "auto_extract", True) is False:
        return                      # this template waits for someone to press Extract
    if (job.attachment_notes or {}).get("large_zip"):
        return                      # a large zip job waits for Run extraction (large_zip_hold)
    filled = {
        jd.template_document_id
        for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
        if jd.file_path
    }
    required = {td.id for td in group.documents if td.is_required}
    if not required.issubset(filled):
        return
    # Claim the "draft -> extracting" transition atomically before doing anything else. Two
    # of a job's last required documents uploaded via separate, near-simultaneous requests
    # (a parallel multi-file drag-and-drop, say) can each reach this exact point having read
    # job.status == "draft" a moment ago - an ordinary check-then-act race, not something the
    # plain attribute check above can close on its own. Only the request whose UPDATE actually
    # flips a still-"draft" row wins; a second one sees 0 rows affected and backs off, rather
    # than both going on to start their own full run_extraction - which was observed live to
    # duplicate every per-row custom field value it wrote, both runs' inserts surviving
    # because neither knew about the other.
    claimed = (
        db.query(Job)
        .filter(Job.id == job.id, Job.status == "draft")
        .update({"status": "extracting"}, synchronize_session=False)
    )
    db.commit()
    if not claimed:
        return
    db.refresh(job)
    _begin_extraction(db, job)


# The "Importer/Exporter" column on an IMPORT template is specifically the CONSIGNEE (the
# importer; an export template reads _EXPORTER_LABELS below instead) - not the buyer, not
# anything else a template happens to call its party field. Those used to be fallbacks,
# which meant an export template with no "consignee" field ever marked would show its
# buyer there instead - a different party, silently standing in for the one the column is
# named after. No match now means no name, same as a template with nothing marked at all;
# the caller falls back to the template's own name in that case.
_CUSTOMER_LABELS = (
    "consignee full name", "consignee name", "consignee",
)
# An EXPORT job's own party is the exporter: its consignee is the buyer abroad (JOB-639C32 read
# "GEHC UL MANUFACTURING" where the 4S customer is Auto CNC Machining). On an import job the
# consignee IS the importer, so _CUSTOMER_LABELS stays right there.
_EXPORTER_LABELS = (
    # No bare "exporter": its loose match below would take "Exporter Type" / "Exporter Branch".
    "exporter full name", "exporter name", "name of exporter",
)


def _norm_label(text: str | None) -> str:
    """A label the way _customer_name keys job values: lower case, letters and single spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]+", " ", (text or "").lower())).strip()


def _fields_shown_as(db: Session, group_id: str | None, shown: tuple[str, ...]) -> dict[str, str]:
    """{label key: the template's own default value} for every field of this template whose
    on-screen name (display_label, else its label) is one of `shown` - cached for the request.

    Fields are found by what the job screen SHOWS, not their stored label: Air Import stores its
    "Importer" box as "Consignee" and its "ERP Importer Name" box as "ERP Consignee Name"."""
    cache = db.info.setdefault("_fields_shown_as", {})
    ck = (group_id, shown)
    if ck not in cache:
        from app.models.custom_field import CustomField
        from app.models.field_mark import FieldMark
        from app.models.template_document import TemplateDocument

        found: dict[str, str] = {}
        if group_id:
            cfs = db.query(CustomField.label_name, CustomField.display_label, CustomField.hardcoded_value).filter(
                CustomField.group_id == group_id).all()
            doc_ids = [d for (d,) in db.query(TemplateDocument.id).filter(TemplateDocument.group_id == group_id).all()]
            marks = (db.query(FieldMark.label_name, FieldMark.display_label)
                     .filter(FieldMark.document_id.in_(doc_ids)).all() if doc_ids else [])
            rows = [(lb, sh, dv) for lb, sh, dv in cfs] + [(lb, sh, None) for lb, sh in marks]
            for label, display, default in rows:
                if _norm_label(display or label) in shown:
                    found.setdefault(_norm_label(label), (default or "").strip())
        cache[ck] = found
    return cache[ck]


def _is_export_template(db: Session, group_id: str | None) -> bool:
    """The template's own mode says export (Sea Export / Air Export) - cached for the request."""
    cache = db.info.setdefault("_export_by_group", {})
    if group_id not in cache:
        group = db.get(TemplateGroup, group_id) if group_id else None
        cache[group_id] = "export" in ((getattr(group, "mode", None) or "").lower())
    return cache[group_id]


def _customer_name(
    db: Session, job: Job, rows: list | None = None, hardcoded_ids: set | None = None,
) -> str | None:
    """The customer on this job, read off its own documents.

    The list column is headed "Customer name" and was rendering the TEMPLATE's name, which is a
    different thing entirely: every nokia(excel) job read "nokia(excel)" whoever the consignee
    turned out to be, and two customers sharing a template were indistinguishable.

    A job-level value only (row_index is None): a per-line field is a product, not a party.
    Falls back to None so the caller can show the template name as before rather than a blank.

    `rows`/`hardcoded_ids` let a caller enriching MANY jobs at once (see list_jobs) pass in
    this job's own job-level field values and this job's template's hardcoded-field ids,
    prefetched in bulk rather than two fresh queries per job - the SAME hardcoded_ids query
    result is identical for every job on one template, and `rows` is one query across every
    job instead of one query per job. None for either (the default) preserves the original
    per-job queries for a caller handling a single job (_build_detail).
    """
    from app.models.custom_field import CustomField

    try:
        if rows is None:
            rows = (db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None))
                    .all())
        if hardcoded_ids is None:
            # Same "fixed" concept JobFieldValueOut.origin uses for the API response - a
            # hardcoded custom field's id, so a value coming from one can be told apart from a
            # genuine per-job reading (a mark, an AI computation, or a reference-sheet
            # lookup). Not a column on JobFieldValue itself, so it has to be looked up here
            # the same way.
            hardcoded_ids = {
                c.id for c in db.query(CustomField)
                .filter(CustomField.group_id == job.group_id, CustomField.kind == "hardcoded").all()
            }
    except Exception:  # noqa: BLE001 — a name is never worth failing the list over
        return None
    by_label: dict[str, tuple[str, bool]] = {}
    for fv in rows:
        val = (fv.value or "").strip()
        if not val:
            continue
        key = re.sub(r"[^a-z ]+", " ", (fv.label_name or "").lower()).strip()
        key = re.sub(r"\s+", " ", key)
        is_fixed = fv.custom_field_id in hardcoded_ids
        # First one wins: a field marked on two documents is the same field twice.
        by_label.setdefault(key, (val, is_fixed))

    # A hardcoded field is the same value on every job of this template, never a real
    # per-job reading, so it is excluded here regardless of which label it carries - a
    # template that hardcodes its consignee (one fixed importer, e.g. NOKIA's own Sea
    # Import template) should show nothing here until its consignee is a genuine per-job
    # reading (a mark or an AI field), rather than repeat a constant that tells two jobs
    # apart no better than a blank would.
    export = _is_export_template(db, job.group_id)
    # 1. The ERP's own name chosen on this job - one spelling per customer (user, 2026-12-07:
    # "ERP name first, if it cannot be found then the document name"). These boxes are hardcoded
    # fields, so they count only when the job holds a value of its own, not the template default.
    erp_shown = ("erp exporter name",) if export else ("erp importer name",)
    for want, default in _fields_shown_as(db, job.group_id, erp_shown).items():
        hit = by_label.get(want)
        if hit and hit[0].strip().lower() != default.lower():
            return _just_the_name(hit[0])
    # 2. Else the name read off the documents.
    if export:
        wanted = _EXPORTER_LABELS
    else:
        # The box the job screen shows as "Importer" first, exact match only; the consignee
        # fields below stay the fallback for a template without one.
        for want in _fields_shown_as(db, job.group_id, ("importer", "importer name")):
            hit = by_label.get(want)
            if hit and not hit[1]:
                return _just_the_name(hit[0])
        wanted = _CUSTOMER_LABELS
    for want in wanted:
        for key, (val, is_fixed) in by_label.items():
            if key == want and not is_fixed:
                return _just_the_name(val)
    for want in wanted:
        for key, (val, is_fixed) in by_label.items():
            if want in key and not is_fixed:
                return _just_the_name(val)
    return None


def _branch_field_for(db: Session, group_id: str | None) -> str | None:
    """The job field a template's ready ERP script picks its branch login by (ErpScript.
    branch_field, e.g. "Destination"), cached for the request on the session."""
    cache = db.info.setdefault("_branch_field_by_group", {})
    if group_id not in cache:
        from app.models.erp_script import ErpScript

        field = None
        for s in db.query(ErpScript).filter(ErpScript.status == "ready").all():
            if group_id in (s.template_ids or []) and (s.branch_field or "").strip():
                field = s.branch_field.strip()
                break
        cache[group_id] = field
    return cache[group_id]


def _erp_branch(db: Session, job: Job, rows: list | None = None) -> str | None:
    """The ERP branch a job is entered on - the value of its template's ERP script branch field
    (e.g. Destination = "Bangalore"). For the Jobs list's ERP Branch column / filter. `rows` =
    this job's job-level values already fetched for the list (see _hbl_no)."""
    field = _branch_field_for(db, job.group_id)
    if not field:
        return None
    try:
        if rows is None:
            rows = (db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all())
    except Exception:  # noqa: BLE001 - never worth failing the list over
        return None
    for fv in rows:
        if fv.label_name == field and (fv.value or "").strip():
            return fv.value.strip()
    return None


def _hbl_no(db: Session, job: Job, rows: list | None = None) -> str | None:
    """The House Bill of Lading number, read off this job's own documents - for the Jobs
    list's own BL No column. Job-level only (row_index is None), first non-blank "HBL No"
    mark wins - the same label is marked on several documents (BL, Invoice, Packing List) for
    cross-checking, same as HBL No reads elsewhere in the app.

    `rows` lets a caller enriching MANY jobs at once (see list_jobs) pass in this job's own
    job-level field values, already fetched once for _customer_name - no second query. None
    (the default) runs its own per-job query, for a caller handling just one job.
    """
    try:
        if rows is None:
            rows = (db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None))
                    .all())
    except Exception:  # noqa: BLE001 — never worth failing the list over
        return None
    for fv in rows:
        val = (fv.value or "").strip()
        if not val:
            continue
        key = re.sub(r"[^a-z ]+", " ", (fv.label_name or "").lower()).strip()
        key = re.sub(r"\s+", " ", key)
        if key == "hbl no":
            return val
    return None


def _pulled_from_sender(db: Session, job: Job) -> str | None:
    """Which mailbox actually received this job's email, for the Assigned To column - NOT a
    substitute reading for Importer/Exporter (a person is not the consignee; putting one
    there just trades one wrong answer shown under the wrong heading for another, confusing
    the two completely different questions "who is this shipment for" and "which of our own
    inboxes caught this paperwork"). Only worth showing at all while the job is genuinely
    unassigned - the moment a real operator is assigned, _operator_name already answers this
    column, and a stale hint sitting behind it would be misleading once someone real owns the
    job.

    Deliberately the RECEIVING mailbox (meta["received_by"] - the shared inbox, e.g.
    "cargora@4slogistics.com", or one operator's own connected mailbox - see
    _pull_one_mailbox's own call to save_original_email), never the external SENDER: the
    sender is a customer or a CHA with no account here at all, while the receiving mailbox is
    always one of this tenant's own and is exactly what an operator wants to know at a
    glance - which of our inboxes did this come in on. Shown as the registered user's own
    Full Name when that mailbox belongs to one (their login email, or their own connected
    mailbox - User.mail_email), falling back to the address's own local part (e.g. "cargora"
    from cargora@4slogistics.com) only when no such account is on file.
    """
    if job.created_by_id or job.assigned_operator_id:
        return None
    try:
        from app.core.job_email import read_email_meta

        from sqlalchemy import func

        from app.models.user import User

        meta = read_email_meta(job.id) or {}
        received_by = meta.get("received_by") or ""
        if not received_by and meta.get("sender"):
            # A job pulled before this field existed has no recorded receiving mailbox at
            # all. Guessing the GLOBAL GMAIL_USER default here would be wrong whenever this
            # tenant actually polls through one of its OWN connected mailboxes instead (the
            # common case - see User.mail_email) - so look at THIS tenant's own mailboxes: if
            # exactly one is connected and active, that is unambiguously where every one of
            # its older, unrecorded jobs came from.
            # (A job that instead came in through an operator mailbox that ALSO matched the
            # sender's own address would already have job.created_by_id set via
            # _operator_matching_sender and never reach this line at all - see the guard
            # above; this only covers a tenant's single shared/forwarding mailbox.)
            candidates = (
                db.query(User)
                .filter(User.tenant_id == job.tenant_id, User.mail_email.isnot(None),
                        User.mail_paused.is_(False), User.is_active.is_(True))
                .all()
            )
            if len(candidates) == 1:
                return candidates[0].full_name
            return None
        if "@" not in received_by:
            return None

        user = (
            db.query(User)
            .filter(func.lower(User.email) == received_by.lower())
            .first()
            or db.query(User)
            .filter(User.mail_email.isnot(None), func.lower(User.mail_email) == received_by.lower())
            .first()
        )
        if user is not None:
            return user.full_name
        return received_by.split("@", 1)[0]
    except Exception:  # noqa: BLE001 — a name is never worth failing the list over
        pass
    return None


def _just_the_name(val: str) -> str:
    """The company's name, dropping the address that was marked along with it.

    A "Consignee" box on a BL or invoice is printed as a block - the name on its own first
    line, the street/city/country on the lines under it - so the mark reads the whole block
    as one value. The list column is headed "Customer name", not "Customer name and
    address", so only that first line is shown here; the full value the document actually
    carried is untouched everywhere else (Data Extraction, Dump Data, the ERP entry itself).
    """
    first = (val or "").strip().split("\n", 1)[0].strip()
    return first or val


# How a shipment travelled, and which way. Read off the JOB's own values rather than the
# template's name, because a template called "air export" turned out to carry no air waybill
# at all — the documents are the evidence, the title is a label someone typed.
#
# Two independent questions, and either can be unanswerable: a job with no bill of lading and
# no air waybill genuinely does not say how it travelled, and a blank is the honest answer.
_AIR_LABELS = ("awb", "mawb", "hawb", "flight", "airway", "air way", "airline", "airport")
_SEA_LABELS = ("vessel", "voyage", "container", "bill of lading", "waybill", "seal", "port of")
_IMPORT_LABELS = ("igm", "cth", "ritc", "aidc", "bill of entry", "customs house", "duty",
                  "be type", "beheading")
_EXPORT_LABELS = ("exporter", "lut", "shipping bill", "igst no", "buyer order", "consignor")


def _shipment_mode(db: Session, job: Job) -> str | None:
    """'Sea Import', 'Air Export' and so on.

    The template's OWN tagged mode (set by a person - Super Admin at creation, Tenant Admin
    afterwards) wins when it is set: it is a confirmed fact about the template, not a guess
    about one job's documents. A job's own paperwork is read only as a fallback, for a
    template nobody has tagged yet - and that guess can be wrong in a way a person's answer
    cannot, which is exactly what showed "Sea Export" under a genuinely air-export template
    for one job whose air waybill fields happened to come back empty.
    """
    group = db.get(TemplateGroup, job.group_id)
    if group is not None and group.mode:
        return group.mode
    try:
        rows = (db.query(JobFieldValue)
                .filter(JobFieldValue.job_id == job.id)
                .all())
    except Exception:  # noqa: BLE001
        return None

    labels: list[str] = []
    mode_value = ""
    transport_value = ""
    for fv in rows:
        lab = (fv.label_name or "").lower()
        labels.append(lab)
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        if not val:
            continue
        # The ICEGATE code: a single letter, S for sea and A for air.
        if lab in ("mode_of_transport", "transportmodecode") and len(val) <= 2:
            mode_value = val.upper()
        elif "transport" in lab or "mode" in lab:
            transport_value = val.upper()

    blob = " ".join(labels)

    def _mode() -> str | None:
        if mode_value.startswith("A") or "AIR" in transport_value:
            return "Air"
        if mode_value.startswith("S") or "SEA" in transport_value:
            return "Sea"
        air = sum(1 for k in _AIR_LABELS if k in blob)
        sea = sum(1 for k in _SEA_LABELS if k in blob)
        if air > sea:
            return "Air"
        if sea > air:
            return "Sea"
        return None

    def _direction() -> str | None:
        imp = sum(1 for k in _IMPORT_LABELS if k in blob)
        exp = sum(1 for k in _EXPORT_LABELS if k in blob)
        if imp > exp:
            return "Import"
        if exp > imp:
            return "Export"
        return None

    mode, direction = _mode(), _direction()
    # Half an answer is still worth showing: "Import" alone tells an operator which desk it
    # belongs to even when nothing says how it travelled.
    if mode and direction:
        return f"{mode} {direction}"
    return mode or direction


def _operator_name(db: Session, job: Job) -> str | None:
    # Prefer whoever actually created the job (a logged-in Operator); a mail-pulled job has
    # no creator, only whichever operator the customer's mailbox routes to.
    user_id = job.created_by_id or job.assigned_operator_id
    if not user_id:
        return None
    u = db.get(User, user_id)
    return u.full_name if u else None


def _verified_by_name(db: Session, job: Job) -> str | None:
    if not job.erp_verified_by_id:
        return None
    u = db.get(User, job.erp_verified_by_id)
    return u.full_name if u else None


def _compute_content_checksum(keyouted: dict) -> str | None:
    """A fingerprint of what the extracted documents actually SAY, not what file, filename or
    email they arrived in - a hash of every non-empty field value, keyed by its document
    bucket and label so the hash is inherently per-template (an Invoice's "Amount" and a
    Packing List's "Amount" can never collide with each other). Two jobs on the same template
    that hash the same are, for all practical purposes, the same shipment's paperwork.

    Deliberately built from the ALREADY-ASSEMBLED keyed-out snapshot (see the caller) rather
    than querying JobFieldValue again - the exact same values the operator sees on screen and
    the exact same values that end up in the ERP.
    """
    import hashlib

    parts: list[str] = []
    for bucket, fields in keyouted.items():
        for label, value in fields.items():
            text = ("|".join(str(v or "").strip().lower() for v in value)
                    if isinstance(value, list) else str(value or "").strip().lower())
            if text:
                parts.append(f"{bucket}::{label}::{text}")
    if not parts:
        return None
    return hashlib.sha256("\n".join(sorted(parts)).encode()).hexdigest()


def _find_duplicate_job(db: Session, job: Job) -> Job | None:
    """Same tenant, same template, an already-settled job (never another job that is itself
    still waiting on a duplicate decision — that would chain off a flag instead of a real
    job) whose extracted data hashes the same. Almost certainly the same shipment's paperwork
    arriving twice - a re-forward, a resend, the same PDF pulled from two mailboxes - however
    differently the email, filename or scan came in. `job` must already have its checksum set.
    """
    if not job.content_checksum:
        return None
    return (
        db.query(Job)
        .filter(Job.tenant_id == job.tenant_id, Job.group_id == job.group_id,
                Job.content_checksum == job.content_checksum, Job.id != job.id,
                Job.status != "possible_duplicate")
        .order_by(Job.created_at.asc())
        .first()
    )


def _duplicate_of_reference(db: Session, job: Job) -> str | None:
    if not job.duplicate_of_job_id:
        return None
    other = db.get(Job, job.duplicate_of_job_id)
    return other.reference if other else None


def _job_out(
    db: Session, job: Job,
    links_by_group: dict | None = None,
    hardcoded_ids_by_group: dict | None = None,
    job_level_fvs_by_job: dict | None = None,
    findings_fvs_by_job: dict | None = None,
    cache: dict | None = None,
) -> JobOut:
    """Builds one job's list-row representation. The three dicts are bulk-prefetched, once for
    the WHOLE list being built (see list_jobs) rather than once per job - None for any of them
    (the default) falls back to this job's own per-job query, so a caller building just one
    JobOut (there is none left, but future code might) still works unassisted."""
    out = JobOut.model_validate(job)
    links = links_by_group.get(job.group_id) if links_by_group is not None else None
    fvs = findings_fvs_by_job.get(job.id) if findings_fvs_by_job is not None else None
    out.stage = _job_stage(db, job, links=links, fvs=fvs, cache=cache)
    out.outer_status = _outer_status(db, job, stage=out.stage)
    if out.outer_status == "Missing Documents":
        out.missing_documents = _missing_mandatory_documents(db, job)
    out.customer_name = _customer_name(
        db, job,
        rows=job_level_fvs_by_job.get(job.id, []) if job_level_fvs_by_job is not None else None,
        hardcoded_ids=hardcoded_ids_by_group.get(job.group_id) if hardcoded_ids_by_group is not None else None,
    )
    out.hbl_no = _hbl_no(
        db, job,
        rows=job_level_fvs_by_job.get(job.id, []) if job_level_fvs_by_job is not None else None,
    )
    out.erp_branch = _erp_branch(
        db, job,
        rows=job_level_fvs_by_job.get(job.id, []) if job_level_fvs_by_job is not None else None,
    )
    out.mode = _shipment_mode(db, job)
    _g = db.get(TemplateGroup, job.group_id) if job.group_id else None
    out.docket_format = _g.docket_format if _g is not None else None
    out.operator_name = _operator_name(db, job)
    out.pulled_from_sender = _pulled_from_sender(db, job)
    out.duplicate_of_reference = _duplicate_of_reference(db, job)
    out.category = _job_category(job)
    if job.checklist_sent_by_id:
        _sender = db.get(User, job.checklist_sent_by_id)
        out.checklist_sent_by_name = (_sender.full_name or _sender.email) if _sender else None
    return out


@router.get("/available-groups", response_model=list[AvailableGroup])
def available_groups(
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[AvailableGroup]:
    """Template sets the caller can act on, scoped by tenant + role:
    - Operator: only tenant-admin-APPROVED sets are runnable.
    - Tenant Admin: sets the super admin finished (ready / approved / changes_requested) to review.
    - Super Admin: any non-draft set (for testing).
    - GK2/Manager: never start a job, but the jobs list page calls this in the same breath
    as listing jobs (Promise.all) - refusing it here failed the whole page, not just hid
    a "+ New Job" button they were never going to use anyway."""
    if user.role in (OPERATOR, GK2, MANAGER):
        allowed = ("approved",)
    else:
        allowed = ("ready", "approved", "changes_requested")
    query = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.status.in_(allowed))

    # If this user has explicit template assignments, restrict to them (super admins
    # are never restricted). No assignments = access all of their tenant's templates.
    if user.role != SUPER_ADMIN:
        from app.models.user_template import UserTemplateAssignment

        assigned = [
            a.group_id
            for a in db.query(UserTemplateAssignment).filter(UserTemplateAssignment.user_id == user.id).all()
        ]
        if assigned or user.role == MANAGER:     # a Manager with none assigned has no templates
            query = query.filter(TemplateGroup.id.in_(assigned))

    groups = query.order_by(TemplateGroup.created_at.desc()).all()
    return [AvailableGroup.model_validate(g) for g in groups]


@router.post("/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobOut:
    group = db.get(TemplateGroup, payload.group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template set not found")
    # Operators and Managers may only run their own tenant's template sets.
    if user.role in (OPERATOR, MANAGER) and group.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template set not found")

    job = Job(
        tenant_id=group.tenant_id,
        group_id=group.id,
        reference=(payload.reference or "").strip() or generate_job_no(),
        status="draft",
        created_by_id=user.id,
        # An operator uploading their own job's documents already IS its owner - the Jobs
        # list' own Assigned To dropdown says so from the start now, not just the read-only
        # name a non-admin used to see (_operator_name already fell back to created_by_id
        # there, but the admin dropdown only ever reflected THIS field, so an admin viewing
        # the same job saw "Unassigned" for a job someone was plainly already working).
        # Confirmed with the user: this does take the job out of every OTHER operator's
        # shared-template queue (see list_jobs' own OPERATOR visibility rule) - accepted
        # tradeoff, not an oversight. A Super Admin/Admin creating a job on someone else's
        # behalf is a different case - that job stays genuinely unassigned until a real
        # operator is picked, same as before.
        assigned_operator_id=user.id if user.role == OPERATOR else None,
    )
    db.add(job)
    db.flush()
    # One empty job-document slot per declared document in the set.
    for tdoc in group.documents:
        db.add(
            JobDocument(
                tenant_id=group.tenant_id,
                job_id=job.id,
                template_document_id=tdoc.id,
            )
        )
    db.commit()
    db.refresh(job)
    return _job_out(db, job)


def _delete_job_cascade(db: Session, job: Job, deleted_by: User | None = None,
                        how: str = "") -> list[Path]:
    """Delete a job and everything that hangs off it - field values, documents. Also,
    unlike a single document's own removal (see _remove_document_file, which does this per
    file), the actual files on disk for every one of them: without this, every job delete -
    through this endpoint or custom_filter_pages.py's old-job sweep, the only two ways a job
    is ever removed - left its uploaded documents, IRN supporting documents and (for a
    mail-routed job) its saved original email and attachments sitting on disk forever (the
    DB rows go: SupportingDocument cascades at the database's own FK, ON DELETE CASCADE; the
    others are deleted explicitly below).

    Deliberately does NOT delete anything from disk itself - same reasoning as
    _remove_document_file: that is irreversible the instant it happens, while the caller's
    own db.commit() can still fail or roll back afterward. Returns the directories to
    delete, which the caller must only actually remove once its commit has succeeded. Does
    not commit; the caller decides the transaction boundary."""
    from app.core.job_email import job_email_dir
    from app.models.supporting_document import SupportingDocument

    # Copies archived because this job was fine come back on the lists - otherwise the shipment
    # would be left with no job at all (app/core/duplicate_archive.py).
    from app.core.duplicate_archive import bring_back_copies_of

    bring_back_copies_of(db, job)

    dirs = [_job_doc_dir(jd.id)
            for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all()]
    dirs += [_supporting_doc_dir(sd.id)
             for sd in db.query(SupportingDocument).filter(SupportingDocument.job_id == job.id).all()]
    dirs.append(job_email_dir(job.id))

    # WHO deleted it, written in the same transaction as the delete itself: once the job row
    # is gone its billing rows are all that is left, and the Billing page's "Deleted Jobs" had
    # no way to say who removed any of them. See JobDeletion. `deleted_by` None = the system.
    from app.models.job_deletion import JobDeletion

    db.add(JobDeletion(
        tenant_id=job.tenant_id, job_id=job.id, job_reference=job.reference or job.id,
        deleted_by_id=deleted_by.id if deleted_by is not None else None,
        deleted_by_name=(deleted_by.full_name if deleted_by is not None else None),
        deleted_by_email=(deleted_by.email if deleted_by is not None else None),
        deleted_by_role=(deleted_by.role if deleted_by is not None else None),
        how=(how or ("Deleted from the Jobs list" if deleted_by is not None else "Removed by the system"))[:255],
    ))

    # Excel files left in Unclassified (see app/core/excel_intake.py) - their rows and folder.
    from app.models.job import UnclassifiedFile
    from app.core.excel_intake import unclassified_excel_dir

    dirs.append(unclassified_excel_dir(job.id))
    from app.core.erp_excel_edit import edited_dir as _edited_xlsx_dir

    dirs.append(_edited_xlsx_dir(job.id))
    db.query(UnclassifiedFile).filter(UnclassifiedFile.job_id == job.id).delete()

    db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).delete()
    db.query(JobDocument).filter(JobDocument.job_id == job.id).delete()
    db.delete(job)
    return dirs


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> None:
    """Delete a job and its documents/values. Operators may delete their own or the
    mail-routed jobs assigned to them; admins any job in scope."""
    job = _load_job(db, job_id, scope, user)
    dirs = _delete_job_cascade(db, job, deleted_by=user)
    db.commit()
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)


# Every customer and operator is in India - fixed offset, not a zoneinfo lookup, since India
# itself has had no DST since 1945. A job's own created_at stays stored in UTC regardless
# (TimestampMixin); this is only ever used to work out which CALENDAR DAY (in the timezone the
# people reading this dashboard actually live in) a moment in UTC falls on.
IST = timezone(timedelta(hours=5, minutes=30))


# Server-side mirror of JobsOverview.tsx's own bucket math on the dashboard - both have to
# agree on what "this week"/"this month" mean, or a box's count and what pressing it actually
# shows would disagree. Monday-start week, calendar month, reckoned in IST (see IST above) -
# NOT the server's own UTC clock, which used to silently disagree with the dashboard for any
# job created between midnight and 5:30 AM IST: the box (browser-local "today") already
# counted it, the list (server UTC "today") still called it yesterday, and a count that
# wouldn't open was reported live every such morning.
def _bucket_bounds(bucket: str, now: datetime | None = None) -> tuple[datetime, datetime] | None:
    if bucket == "all" or bucket not in ("today", "week", "month"):
        return None
    now = (now or datetime.now(IST)).astimezone(IST)
    today_start = datetime(now.year, now.month, now.day, tzinfo=IST)
    if bucket == "today":
        return today_start, today_start + timedelta(days=1)
    if bucket == "week":
        monday = today_start - timedelta(days=today_start.weekday())
        return monday, monday + timedelta(days=7)
    # month
    month_start = today_start.replace(day=1)
    next_month = (
        month_start.replace(year=month_start.year + 1, month=1)
        if month_start.month == 12
        else month_start.replace(month=month_start.month + 1)
    )
    return month_start, next_month


def _apply_dashboard_filter(query, group: str, bucket: str):
    """The same populations as the operator/manager dashboard boxes - see JobsOverview.tsx.
    `group` picks which one; `bucket` narrows it to a calendar window (or "all" for none)."""
    bounds = _bucket_bounds(bucket)
    if group == "pending":
        query = query.filter(Job.status.notin_(["completed", "failed"]))
        # Once a job is handed to GK2 (any non-null gk2_status - pending, preparing_erp,
        # entering_erp, submitted, or failed) it is no longer "pending" in GK1's own queue,
        # even though its raw status is still "extracted". Without this, a job counted here
        # AND in "Pending Approval" the moment GK1 submitted it - the same job inflating two
        # different boxes' totals at once.
        query = query.filter(Job.gk2_status.is_(None))
        date_col = Job.created_at
    elif group == "eta":
        query = query.filter(Job.eta_date.isnot(None))
        if bounds:
            start, end = bounds
            # eta_date is a plain "YYYY-MM-DD" string column - ISO dates sort lexicographically
            # in calendar order, so string comparison against the bucket's own bounds is exact.
            query = query.filter(Job.eta_date >= start.date().isoformat(),
                                 Job.eta_date < end.date().isoformat())
        return query
    elif group == "approval":
        query = query.filter(Job.gk2_status == "pending")
        date_col = Job.created_at
    elif group == "completed":
        # The dashboard's "Completed" box counts a job whether it's still only ERP Submitted
        # or already ERP Verified - same union isJobCompleted (JobsOverview.tsx, via
        # outer_status == "AI - ERP Submitted") already counts client-side for the box's own
        # number. Checking gk2_status == "submitted" alone (the old condition) missed a job
        # that completed via the direct Submit Entry path: persist_run_outcome resets
        # gk2_status to None on every run through that screen, even a successful one - found
        # live (2026-11-03) clicking the box showed fewer jobs than the box's own count said.
        query = query.filter(_category_condition("submitted") | _category_condition("completed"))
        date_col = Job.created_at
    elif group == "missing":
        # Only a cheap SQL pre-narrowing - the real required-vs-filled check cannot be
        # expressed as a single predicate (see _is_missing_documents/
        # _missing_documents_sql_candidates). list_jobs runs that real check against whatever
        # this returns before ever paginating, so returning early here (skipping the generic
        # bucket-filtering tail below, already applied inside the helper) is correct.
        return _missing_documents_sql_candidates(query, bucket)
    else:
        return query
    if bounds:
        # Converted to UTC explicitly before use as a query bound - Job.created_at is itself
        # always stored in UTC (TimestampMixin), and comparing by true instant rather than
        # relying on every DB driver to handle a non-UTC-offset literal correctly is one less
        # thing to get subtly wrong.
        start, end = (b.astimezone(timezone.utc) for b in bounds)
        query = query.filter(date_col >= start, date_col < end)
    return query


# The job columns no list, badge or count reads - the reading's data and the ERP robot's logs.
# They are ~75% of a job row (18 Dec 2026: these polls re-sent every job's copy of them from the
# database many times a minute - ~500 GB a day - until the database server hit its bandwidth cap
# and production stopped). Deferred, not dropped: code that does read one still gets it, per job.
_LIST_DEFERRED = ("extracted_keyouted_data", "erp_log", "auto_erp_items", "erp_captured", "auto_erp_note",
                  "erp_reason", "edocket_state", "erp_diagnosis", "erp_help", "erp_failed_value",
                  "line_extra_sets", "bond_state", "attachment_notes")


def _jobs_visible_query(db: Session, scope: TenantScope, user: User):
    """The same job rows `list_jobs` itself shows for this user - tenant scope plus the
    role-based narrowing below - extracted so a count-only caller (category_counts) does not
    have to duplicate it and risk drifting out of sync with what the list actually shows.
    The large columns (_LIST_DEFERRED) stay in the database unless something reads them."""
    query = scoped_query(db, Job, scope).options(
        *(defer(getattr(Job, c)) for c in _LIST_DEFERRED if hasattr(Job, c)))
    # Archived duplicate jobs are put away (app/core/duplicate_archive.py) - not on any list or badge.
    query = query.filter(Job.archived_at.is_(None))
    # Operators see shared jobs (no owner) plus the mail-routed jobs assigned to them —
    # never another operator's routed jobs. Admins see everything in scope.
    if user.role == OPERATOR:
        if user.assigned_modes:
            # An operator assigned to one or more shipment modes (Sea Import, Sea Export,
            # ...) sees EVERY job of those modes, full stop - same rule GK2 already uses
            # below, and it REPLACES the ownership-based rule entirely for these operators:
            # who pulled/uploaded/was routed a job no longer matters once a mode gate is
            # set. This mirrors GK2's own mode filtering intentionally, so the two roles
            # behave consistently.
            query = query.join(TemplateGroup, Job.group_id == TemplateGroup.id).filter(
                TemplateGroup.mode.in_(user.assigned_modes)
            )
        else:
            # No mode assigned: unchanged legacy behaviour - shared/unowned jobs plus
            # whatever was routed to this operator by name, narrowed by explicit template
            # access if any was granted.
            query = query.filter(
                (Job.assigned_operator_id == user.id) | (Job.assigned_operator_id.is_(None))
            )
            # An operator given explicit template access (Sea Import, Sea Export, ...) has
            # that access instead of general job visibility, not on top of it — the same rule
            # available_groups already applies to which templates they can start a job on.
            # Without this, an operator assigned only to two templates could still see every
            # OTHER template's unowned jobs, which is exactly the access they were not given.
            from app.models.user_template import UserTemplateAssignment

            assigned = [
                a.group_id
                for a in db.query(UserTemplateAssignment)
                .filter(UserTemplateAssignment.user_id == user.id).all()
            ]
            if assigned:
                query = query.filter(Job.group_id.in_(assigned))
    elif user.role == GK2:
        # Every job that has ever reached GK2's queue — pending, being prepared for ERP, or
        # already submitted — not just "still waiting on me". A job GK2 already approved must
        # stay visible in their own list instead of vanishing the moment they act on it; only
        # a job still with an operator (gk2_status still null) is excluded. Further narrowed
        # to the shipment modes they were assigned at creation (see User.assigned_modes); no
        # modes assigned means no jobs, not "unrestricted" — a mode must be picked to see
        # anything.
        query = query.filter(Job.gk2_status.isnot(None))
        if user.assigned_modes:
            query = query.join(TemplateGroup, Job.group_id == TemplateGroup.id).filter(
                TemplateGroup.mode.in_(user.assigned_modes)
            )
        else:
            query = query.filter(False)
        # Second, independent narrowing: which GK1/operator's jobs this gk2 account is
        # allowed to see (see User.assigned_operator_ids) - null/empty means unrestricted
        # (opposite of assigned_modes' own null meaning just above), so most gk2 accounts
        # are untouched by this until a Tenant Admin actually unticks someone.
        if user.assigned_operator_ids:
            query = query.filter(Job.assigned_operator_id.in_(user.assigned_operator_ids))
    elif user.role == MANAGER:
        # Every job of the templates assigned to this Manager - anyone's work, any gk2_status.
        # None assigned = no jobs (2026-12-06: a Manager works jobs as GK1 does, and is given
        # the templates explicitly rather than the whole tenant by default).
        from app.models.user_template import assigned_group_ids

        query = query.filter(Job.group_id.in_(assigned_group_ids(db, user.id)))
    return query


# The three Jobs-list screens' own SQL conditions - kept as one function so list_jobs'
# `category` filter and category_counts' three separate counts can never disagree about what
# "submitted" or "completed" means. Mirrors _job_category's in-Python logic exactly -
# ai_submitted_at (not gk2_status, which a later retry through the regular entry screen
# deliberately resets - see that function's own docstring) checked before job.status. This one
# is for filtering the query itself before rows are even loaded; _job_category is for a single
# already-loaded Job object (list rows, _build_detail).
def _erp_submitted_when():
    """THE date an ERP-submitted job counts on, everywhere: the stamp printed under its status
    badge on the Jobs list (completed_at), falling back to arrival for a job with none.

    One definition, because three screens date the same jobs and two of them disagreed: the
    sidebar's "ERP Submitted Jobs" badge and the Jobs list used completed_at, while the
    dashboard's Job Activity chart used ai_submitted_at - the FIRST submission, which never
    moves. A job first sent in October and completed again in November after a retry was
    therefore November on the badge and October on the chart: 94 vs 92 on the same screen for
    the same month. The frontend's Jobs list applies the same rule client-side (rowDate in
    JobsPage.tsx); keep the two together.
    """
    return func.coalesce(Job.completed_at, Job.created_at)


def _erp_failed_when():
    """THE date an ERP-failed job counts on (ERP Failed Jobs list, its order, its sidebar badge):
    when it was last SENT to the ERP, like ERP Submitted Jobs counts on its submission. Falls
    back to the failure stamp, then to arrival, for older jobs that lack the earlier stamp.
    Arrival alone hid a job that arrived on Monday and failed in the ERP on Wednesday from
    Wednesday's list. The frontend applies the same rule (rowDate in JobsPage.tsx)."""
    return func.coalesce(Job.erp_submitted_at, Job.erp_failed_at, Job.created_at)


def _category_condition(category: str):
    not_ai_submitted = Job.ai_submitted_at.is_(None)
    # "completed" and "submitted" are now the SAME condition - the separate "ERP Verified
    # Jobs" screen/category was removed (2026-11-10, by explicit request): an ERP entry that
    # has merely been SUBMITTED (automated or direct) counts the same as one that has also
    # been VERIFIED afterward, so there is no more distinct "awaiting verification" state to
    # gate on. Job.status is set to "completed" the moment an ERP entry succeeds, automated or
    # direct, regardless of whether erp_verified_at is ever set afterward - see
    # persist_run_outcome/complete_job. Both category names are kept (rather than deleting
    # "completed" outright) because other callers still ask for "completed" by name (the
    # manager app's own dashboard, the Tenant Admin dashboard box's union of the two) and must
    # keep working unchanged.
    if category in ("completed", "submitted"):
        return (
            (Job.ai_submitted_at.isnot(None) & (Job.status != "failed"))
            # A job completed before ai_submitted_at existed (or through some other historical
            # path that never set it) still belongs here - same fallback the old "completed"
            # category always had.
            | (Job.ai_submitted_at.is_(None) & (Job.status == "completed"))
        )
    if category == "new":
        # Excludes Failed here too (found live: a job already showing its own "Failed" badge,
        # and already listed on ERP Failed Jobs, was ALSO still showing up under New Jobs -
        # the same reasoning "pending" already excludes GK2-in-flight jobs with, now applied
        # here). "Missing Documents" is excluded too, but that can't be a SQL predicate (see
        # _is_missing_documents) - list_jobs/job_category_counts apply that part themselves,
        # in Python, against whatever this narrows down to first.
        return (
            not_ai_submitted
            & (Job.status != "completed")
            & (Job.status != "failed")
            # NOT `.isnot("failed")` - that compiles to `IS NOT 'failed'`, which SQLite tolerates
            # but PostgreSQL (production) rejects outright as a syntax error ("IS NOT" there only
            # ever takes NULL/TRUE/FALSE/UNKNOWN) - found live, invisible in the test suite since
            # it runs against SQLite. Spelled out so NULL (never submitted to GK2 at all) still
            # counts as "not failed" on every database, the same thing `.isnot(None)` elsewhere
            # already relies on being database-portable to do.
            & (Job.gk2_status.is_(None) | (Job.gk2_status != "failed"))
        )
    if category == "missing":
        # Only reached directly by job_category_counts's OWN precise (db, job) loop now -
        # list_jobs special-cases "missing" entirely (see _missing_documents_sql_candidates),
        # since the real check cannot be a single SQL predicate. Kept here only as the
        # "category must be one of..." error's own recognised-name list below.
        return Job.status == "draft"
    if category == "failed":
        # The exact same condition _outer_status itself checks (gk2_status first, then
        # job.status) to produce "Failed" - a job already counted elsewhere (e.g. "new", if it
        # never reached ai_submitted_at) is deliberately NOT excluded from there: changing what
        # an EXISTING category counts is out of scope for adding this new one.
        return (Job.gk2_status == "failed") | (Job.status == "failed")
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                        detail="category must be one of: new, missing, failed, submitted, completed")


def _count_bound_day_range(date_from: str | None, date_to: str | None) -> tuple[datetime | None, datetime | None]:
    """Calendar-day boundaries in IST, the timezone every real user of this product operates
    in - same assumption _bucket_bounds already makes. date_from/date_to are the exact
    "YYYY-MM-DD" strings the Jobs list's own quickRange (JobsPage.tsx) already resolves
    client-side (whichever of the quick filter or explicit date inputs is active) - sent as-is,
    not re-derived from a raw "quick" value a second time server-side, so there is only ever
    ONE place deciding what a day boundary means and the badge can never disagree with the
    list sitting right next to it."""
    lo = hi = None
    if date_from:
        y, m, d = (int(x) for x in date_from.split("-"))
        lo = datetime(y, m, d, tzinfo=IST)
    if date_to:
        y, m, d = (int(x) for x in date_to.split("-"))
        hi = datetime(y, m, d, tzinfo=IST) + timedelta(days=1)
    return lo, hi


UNASSIGNED_FILTER = "__unassigned__"


def _job_passes_extra_filters(
    db: Session, job: Job, *, assigned_to: str | None, customer: str | None,
    status: str | None, shipment_type: str | None, erp_branch: str | None = None,
) -> bool:
    """The remaining Jobs-list filters (Assigned To/Customer/Status/Shipment Type) - none of
    these are plain columns (see _operator_name/_customer_name/_outer_status/_shipment_mode's
    own docstrings), so unlike the date range above they cannot be a SQL predicate. Applied
    only against each category's own already-narrowed candidate set (bounded further still by
    the date range and, usually, today's own "last 7 days + me" default), not the whole
    tenant - the same "SQL narrows, Python decides" split _is_missing_documents already uses."""
    # "__unassigned__" is the Assigned To filter's own "Unassigned" choice: no operator.
    if assigned_to == UNASSIGNED_FILTER:
        if _operator_name(db, job):
            return False
    elif assigned_to and _operator_name(db, job) != assigned_to:
        return False
    if customer and _customer_name(db, job) != customer:
        return False
    if status and _outer_status(db, job) != status:
        return False
    if shipment_type and _shipment_mode(db, job) != shipment_type:
        return False
    # Case-insensitive: the filter's list now also offers the names typed in ERP Scripts > Branch
    # logins ("CHENNAI"), which must still match a job's own "Chennai".
    if erp_branch and (_erp_branch(db, job) or "").strip().lower() != erp_branch.strip().lower():
        return False
    return True


def _db_count(query) -> int:
    """How many jobs the query matches - one number back from the database, not the rows."""
    return query.order_by(None).with_entities(func.count(Job.id)).scalar() or 0


@router.get("/jobs/category-counts", response_model=JobCategoryCounts)
def job_category_counts(
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
    # All optional, all mirroring the Jobs list's own client-side filters exactly (JobsPage.tsx)
    # - omitted (the default) counts every job, unchanged from before these existed. date_from/
    # date_to are quickRange's own already-resolved "YYYY-MM-DD" strings, not a raw "quick"
    # value - see _count_bound_day_range. assigned_to/customer/status/shipment_type are the
    # exact display strings those dropdowns themselves offer (an operator's full_name, a
    # consignee name, an outer_status/stage word, a template mode) - never an id.
    date_from: str | None = None,
    date_to: str | None = None,
    assigned_to: str | None = None,
    customer: str | None = None,
    status: str | None = None,
    shipment_type: str | None = None,
    erp_branch: str | None = None,
) -> JobCategoryCounts:
    """Badge counts for the Jobs list's four left-side screens - New Jobs / Missing Documents /
    ERP Failed Jobs / Submitted Jobs - under the exact same tenant/role visibility list_jobs
    itself applies, AND the exact same filters currently applied on whichever of those four
    screens is open, so a badge never disagrees with the list sitting right next to it (found
    live: "ERP Failed Jobs" read 7 while its own filtered list, Quick filter "Last 7 days" +
    Assigned To "malar", showed a single row). The old separate "Completed Jobs"/"ERP Verified
    Jobs" screen was removed (2026-11-10) - a submitted entry counts the same whether or not it
    has also been verified, so there is nothing left for a fifth bucket to distinguish."""
    # Every open screen asks this every 30 s, twice (the menu's badges and "my failed jobs").
    # The answer is the same for everyone who sees the same jobs, so it is worked out once per
    # 25 s for all of them (app/core/shared_cache.py) - 18 Dec 2026 bandwidth work.
    from app.core import shared_cache

    key = shared_cache.key_for(
        "job-category-counts", _visibility_key(scope, user),
        date_from, date_to, assigned_to, customer, status, shipment_type, erp_branch)
    hit = shared_cache.get_json(key)
    if hit is not None:
        return JobCategoryCounts(**hit)
    counts = _job_category_counts(db, scope, user, date_from=date_from, date_to=date_to,
                                  assigned_to=assigned_to, customer=customer, status=status,
                                  shipment_type=shipment_type, erp_branch=erp_branch)
    shared_cache.set_json(key, counts.model_dump(), COUNTS_SHARED_SECONDS)
    return counts


COUNTS_SHARED_SECONDS = 25


def _visibility_key(scope: TenantScope, user: User) -> tuple:
    """Everything _jobs_visible_query narrows on - two users with the same key see the same jobs."""
    who = user.id if user.role in (OPERATOR, MANAGER) and not (user.role == OPERATOR and user.assigned_modes) else ""
    return (scope.tenant_id, bool(scope.is_super_admin), user.role, sorted(user.assigned_modes or []),
            sorted(user.assigned_operator_ids or []) if user.role == GK2 else [], who)


def _job_category_counts(db: Session, scope: TenantScope, user: User, *, date_from, date_to,
                         assigned_to, customer, status, shipment_type, erp_branch) -> JobCategoryCounts:
    base = _jobs_visible_query(db, scope, user)
    lo, hi = _count_bound_day_range(date_from, date_to)
    if lo is not None:
        base = base.filter(Job.created_at >= lo)
    if hi is not None:
        base = base.filter(Job.created_at < hi)

    # ERP Submitted is windowed on WHEN IT WENT TO THE ERP, not on when the job arrived - the
    # same stamp its badge prints and its list is ordered and filtered by (_erp_submitted_when).
    erp_base = _jobs_visible_query(db, scope, user)
    _erp_when = _erp_submitted_when()
    if lo is not None:
        erp_base = erp_base.filter(_erp_when >= lo)
    if hi is not None:
        erp_base = erp_base.filter(_erp_when < hi)

    # With no extra filter a badge is just a count - asked of the database as one (Failed,
    # Submitted). New / Missing need each job's own document check; the Assigned To / Customer /
    # Status / Shipment Type / Branch filters need each job's list row. Both are reused while a
    # job is unchanged (app/core/job_rows.py), so the candidates are read as light rows only.
    plain = not any((assigned_to, customer, status, shipment_type, erp_branch))
    light = load_only(*_LIGHT_JOB_COLUMNS)
    missing_candidates = _missing_documents_sql_candidates(base).options(light).all()
    # "new" excludes "Missing Documents" too (see _category_condition's own comment on "new").
    new_candidates = base.filter(_category_condition("new")).options(light).all()
    # ERP Failed is windowed on when the job was last sent to the ERP - see _erp_failed_when.
    failed_base = _jobs_visible_query(db, scope, user)
    _failed_when = _erp_failed_when()
    if lo is not None:
        failed_base = failed_base.filter(_failed_when >= lo)
    if hi is not None:
        failed_base = failed_base.filter(_failed_when < hi)
    failed_q = failed_base.filter(_category_condition("failed"))
    submitted_q = erp_base.filter(_category_condition("submitted"))

    both = {j.id: j for j in new_candidates}
    both.update({j.id: j for j in missing_candidates})
    flags = _missing_flags(db, list(both.values()))

    new_jobs = [j for j in new_candidates if not flags.get(j.id)]
    missing_jobs = [j for j in missing_candidates if flags.get(j.id)]
    if plain:
        return JobCategoryCounts(new=len(new_jobs), missing=len(missing_jobs),
                                 failed=_db_count(failed_q), submitted=_db_count(submitted_q))
    # The Assigned To / Customer / Status / Shipment Type / Branch filters: each job's own small
    # check (_job_passes_extra_filters), as before 18 Dec. Building every candidate's full list
    # row instead (all its field values) read ~750,000 rows per call on production on 18 Dec
    # 2026 - an all-time ERP Submitted screen with a filter has thousands of candidates.
    failed_jobs = failed_q.all()
    submitted_jobs = submitted_q.all()
    full = {j.id: j for j in (*failed_jobs, *submitted_jobs)}
    rest = [j.id for j in (*new_jobs, *missing_jobs) if j.id not in full]
    for i in range(0, len(rest), 1000):
        full.update({j.id: j for j in _reload_jobs(db, rest[i:i + 1000])})
    ok = {jid for jid, j in full.items() if _job_passes_extra_filters(
        db, j, assigned_to=assigned_to, customer=customer, status=status,
        shipment_type=shipment_type, erp_branch=erp_branch)}
    return JobCategoryCounts(
        new=sum(1 for j in new_jobs if j.id in ok),
        missing=sum(1 for j in missing_jobs if j.id in ok),
        failed=sum(1 for j in failed_jobs if j.id in ok),
        submitted=sum(1 for j in submitted_jobs if j.id in ok),
    )


@router.get("/jobs/activity-chart", response_model=JobActivityChartOut)
def job_activity_chart(
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
    month: str = "",
    assigned_to: str | None = None,
) -> JobActivityChartOut:
    """One bar per calendar day (IST) of the given month ("YYYY-MM"): how many jobs arrived
    that day (created_at) next to how many reached the ERP that day. This is a historical
    activity/throughput view, deliberately NOT the same thing as the "New Jobs"/"ERP Submitted
    Jobs" sidebar badges above (job_category_counts) - those answer "what's true of a job RIGHT
    NOW", which cannot be attributed to a past day (a job created two weeks ago is no longer
    "new" today, but it genuinely did arrive on that day two weeks ago - that is the event this
    chart counts). assigned_to mirrors category-counts' own filter exactly (an operator's
    full_name, not an id - see _operator_name/_job_passes_extra_filters), so this dashboard's
    "Assigned To" dropdown agrees with every other screen that already filters jobs this way.

    "Reached the ERP" uses _category_condition("submitted") - the same definition the sidebar
    badge and the Jobs list itself use - not a bare ai_submitted_at check: a job that went
    through the direct Submit Entry path without ai_submitted_at ever being set (an older,
    legacy shape) still counts, same as everywhere else since the ERP Submitted/Verified merge
    (2026-11-10). Bucketed by _erp_submitted_when - the SAME date the sidebar badge and the Jobs
    list's ERP Submitted screen use (completed_at, falling back to arrival). It used to bucket
    by ai_submitted_at first, which is the FIRST submission and never moves, so a job retried
    into November sat in October here and in November on the badge beside it (92 vs 94).

    pending_jobs: of the jobs that ARRIVED this month, how many have not reached the ERP yet -
    a real count. It used to be worked out on screen as new minus submitted, two different
    sets of jobs: a job created in October and submitted in November lowered it, and a job
    created this month that failed was counted or not depending on the arithmetic."""
    try:
        year, mon = (int(x) for x in month.split("-"))
        start = datetime(year, mon, 1, tzinfo=IST)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")
    end = datetime(year + (1 if mon == 12 else 0), 1 if mon == 12 else mon + 1, 1, tzinfo=IST)

    base = _jobs_visible_query(db, scope, user)
    created_in_month = base.filter(Job.created_at >= start, Job.created_at < end)
    created_candidates = created_in_month.all()
    # Which of this month's arrivals are ERP-submitted NOW - by the same category rule as the
    # submitted bars, so "pending" is exactly "arrived this month, not submitted yet".
    submitted_now_ids = {
        row[0] for row in created_in_month.filter(_category_condition("submitted"))
        .with_entities(Job.id).all()
    }
    _submitted_when = _erp_submitted_when()
    submitted_candidates = base.filter(
        _category_condition("submitted"),
        _submitted_when >= start, _submitted_when < end,
    ).all()
    if assigned_to:
        created_candidates = [j for j in created_candidates if _operator_name(db, j) == assigned_to]
        submitted_candidates = [j for j in submitted_candidates if _operator_name(db, j) == assigned_to]
    pending_jobs = sum(1 for j in created_candidates if j.id not in submitted_now_ids)

    def _bucket(timestamps: list[datetime]) -> dict[date, int]:
        counts: dict[date, int] = {}
        for ts in timestamps:
            d = ts.astimezone(IST).date()
            counts[d] = counts.get(d, 0) + 1
        return counts

    new_counts = _bucket([j.created_at for j in created_candidates])
    submitted_counts = _bucket([j.completed_at or j.created_at for j in submitted_candidates])

    days: list[JobActivityDay] = []
    cursor = start
    while cursor < end:
        day = cursor.date()
        days.append(JobActivityDay(
            date=day.isoformat(),
            new_jobs=new_counts.get(day, 0),
            erp_submitted_jobs=submitted_counts.get(day, 0),
        ))
        cursor += timedelta(days=1)
    return JobActivityChartOut(days=days, pending_jobs=pending_jobs)


def _erp_branches(db: Session, jobs: list) -> dict[str, str]:
    """{job id: ERP branch} for many jobs at once - the same value _erp_branch reads one job at a
    time (its template's ERP script branch field), in one query per batch."""
    fields = {j.group_id: _branch_field_for(db, j.group_id) for j in jobs}
    labels = {f for f in fields.values() if f}
    out: dict[str, str] = {}
    if not labels:
        return out
    ids = [j.id for j in jobs if fields.get(j.group_id)]
    want = {j.id: fields[j.group_id] for j in jobs if fields.get(j.group_id)}
    for i in range(0, len(ids), 500):
        for fv in (db.query(JobFieldValue)
                   .filter(JobFieldValue.job_id.in_(ids[i:i + 500]), JobFieldValue.row_index.is_(None),
                           JobFieldValue.label_name.in_(labels)).all()):
            if fv.label_name == want.get(fv.job_id) and (fv.value or "").strip():
                out[fv.job_id] = fv.value.strip()
    return out


def _user_job_summary(db: Session, scope: TenantScope, user: User, mode: str | None,
                      date_from: str, date_to: str, branch: str | None = None) -> dict:
    """Reports -> User Job Summary. For the chosen operation and period (IST dates, both ends
    inclusive): per user, the jobs that ARRIVED in the period (Total), how many of those have
    reached the ERP (ERP Completed - the same _category_condition("submitted") rule as the
    ERP Submitted badge and list), how many FAILED (the red "Failed" badge's own rule,
    _category_condition("failed") - counted on their own, never in Pending; by request
    2026-11-27) and the rest (Pending = Total - Completed - Failed).

    The user is whoever the Jobs list shows under Assigned To (_operator_name: the creator,
    else the mail-routed operator); jobs with neither are "Unassigned". Every active operator
    working this operation is listed even with no jobs (0s), busiest first."""
    try:
        d_from = date.fromisoformat(date_from)
        d_to = date.fromisoformat(date_to)
    except ValueError:
        raise HTTPException(status_code=422, detail="date_from and date_to must be YYYY-MM-DD")
    if d_to < d_from:
        raise HTTPException(status_code=422, detail="date_to must not be before date_from")
    if (d_to - d_from).days > 366:
        raise HTTPException(status_code=422, detail="Pick a range of 366 days or fewer")
    # IST day boundaries, passed as UTC so every database compares them the same way.
    start = datetime(d_from.year, d_from.month, d_from.day, tzinfo=IST).astimezone(timezone.utc)
    end = (datetime(d_to.year, d_to.month, d_to.day, tzinfo=IST) + timedelta(days=1)).astimezone(timezone.utc)

    base = _jobs_visible_query(db, scope, user)
    group_modes = {g.id: g.mode for g in scoped_query(db, TemplateGroup, scope).all()}
    modes = sorted({m for m in group_modes.values() if m}, key=lambda m: (MODES.index(m) if m in MODES else 99, m))

    arrived = base.filter(Job.created_at >= start, Job.created_at < end)
    jobs = arrived.all()
    submitted_ids = {
        row[0] for row in arrived.filter(_category_condition("submitted")).with_entities(Job.id).all()
    }
    failed_ids = {
        row[0] for row in arrived.filter(_category_condition("failed")).with_entities(Job.id).all()
    }
    if mode:
        jobs = [j for j in jobs if (group_modes.get(j.group_id) or _shipment_mode(db, j)) == mode]
    # ERP branch (the Jobs list's ERP Branch): the branches seen in this operation and period
    # are offered as the filter; none picked = every branch (2026-12-03).
    job_branch = _erp_branches(db, jobs)
    branches = sorted(set(job_branch.values()), key=str.lower)
    if branch:
        jobs = [j for j in jobs if job_branch.get(j.id, "") == branch]
    cross_tenant = scope.tenant_id is None
    tenant_names = {t.id: t.name for t in db.query(Tenant).all()} if cross_tenant else {}

    users_by_id: dict[str, User] = {}
    rows: dict[str, dict] = {}

    def _row_for(u: User | None) -> dict:
        return rows.setdefault(u.id if u else "", {
            "user_id": u.id if u else None,
            "name": (u.full_name.strip() if u and u.full_name else None) or "Unassigned",
            "avatar_url": getattr(u, "avatar_url", None) if u else None,
            # Across customers (Production Support): whose user this is.
            "customer": tenant_names.get(u.tenant_id or "", "") if (u and cross_tenant) else "",
            "total": 0, "completed": 0, "failed": 0, "pending": 0,
        })

    # Every active operator (Gate Keeper) of this tenant who works this operation is listed,
    # with 0s when they had no jobs - by request, so an idle user is visible rather than missing.
    # Operators own jobs (creator / mail-routed); other roles appear only if they have jobs.
    # Not when one branch is picked: an operator is not tied to a branch, so only those with jobs
    # on it are listed then.
    if scope.tenant_id is not None and not branch:
        operators = scoped_query(db, User, scope).filter(User.role == OPERATOR, User.is_active.is_(True)).all()
        for op in operators:
            if mode and op.assigned_modes and mode not in op.assigned_modes:
                continue
            users_by_id[op.id] = op
            _row_for(op)

    for j in jobs:
        uid = j.created_by_id or j.assigned_operator_id
        u = None
        if uid:
            if uid not in users_by_id:
                users_by_id[uid] = db.get(User, uid)
            u = users_by_id[uid]
        r = _row_for(u)
        r["total"] += 1
        # Failed first: the badge reads "Failed" whatever else the job carries.
        if j.id in failed_ids:
            r["failed"] += 1
        elif j.id in submitted_ids:
            r["completed"] += 1
        else:
            r["pending"] += 1
    ordered = sorted(rows.values(), key=lambda r: (r["user_id"] is None, -r["total"], r["name"].lower()))
    totals = {k: sum(r[k] for r in ordered) for k in ("total", "completed", "failed", "pending")}
    return {"modes": modes, "mode": mode, "branches": branches, "branch": branch or None,
            "date_from": d_from.isoformat(), "date_to": d_to.isoformat(), "users": ordered, "totals": totals}


@router.get("/jobs/user-summary")
def user_job_summary(
    date_from: str,
    date_to: str,
    mode: str | None = None,
    branch: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN, MANAGER)),
) -> dict:
    return _user_job_summary(db, scope, user, mode or None, date_from, date_to, branch or None)


@router.get("/jobs/user-summary/export")
def user_job_summary_export(
    date_from: str,
    date_to: str,
    mode: str | None = None,
    branch: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN, MANAGER)),
):
    """The same table as an Excel file, with its Total row."""
    return user_job_summary_xlsx(_user_job_summary(db, scope, user, mode or None, date_from, date_to, branch or None))


def user_job_summary_xlsx(data: dict):
    """The User Job Summary table as an Excel download (Tenant Admin and Production Support)."""
    import io

    import openpyxl
    from fastapi.responses import Response
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "User Job Summary"
    cust = data.get("customer_name")
    ws.append([f"User Job Summary - {cust + ' - ' if cust else ''}{data['mode'] or 'All operations'} - "
               f"{data.get('branch') or 'All branches'} - {data['date_from']} to {data['date_to']}"])
    ws["A1"].font = Font(bold=True)
    ws.append([])
    with_cust = any(r.get("customer") for r in data["users"])
    ws.append(["S.No", "User", *(["Customer"] if with_cust else []), "Total Jobs", "ERP Completed Jobs", "Failed Jobs", "Pending Jobs"])
    for c in ws[3]:
        c.font = Font(bold=True)
    for i, r in enumerate(data["users"], start=1):
        ws.append([i, r["name"], *([r.get("customer", "")] if with_cust else []), r["total"], r["completed"], r["failed"], r["pending"]])
    t = data["totals"]
    ws.append(["", "Total", *([""] if with_cust else []), t["total"], t["completed"], t["failed"], t["pending"]])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    ws.column_dimensions["B"].width = 32
    for col in "CDEF":
        ws.column_dimensions[col].width = 20
    buf = io.BytesIO()
    wb.save(buf)
    stem = (f"User_Job_Summary_{(data['mode'] or 'All').replace(' ', '_')}"
            f"{'_' + data['branch'].replace(' ', '_') if data.get('branch') else ''}_{data['date_from']}_to_{data['date_to']}")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{stem}.xlsx"'},
    )


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
    # None (the default) returns everything, unchanged - existing callers (the dashboard's own
    # box counts, which need the full set to total) are unaffected. The Jobs list page passes
    # an explicit limit to page through a large list instead of loading it all in one go.
    limit: int | None = None,
    offset: int = 0,
    # Pressing one of the dashboard's boxes navigates here with these two set, so the list
    # shows exactly what the box counted - see _apply_dashboard_filter.
    group: str | None = None,
    bucket: str = "all",
    # The IRN Pending list (frontend/src/pages/jobs/IrnPendingPage.tsx) passes this to show
    # only jobs GK2 has parked in "IRN Document Process" - independent of group/bucket, which
    # is why it is its own param rather than folded into _apply_dashboard_filter's presets.
    gk2_status: str | None = None,
    # The Jobs list's left-side screen: "new" | "submitted" | "completed" - see
    # _category_condition/_job_category. None (the default) returns every category, unchanged
    # for every existing caller (the dashboard, IRN Pending) that never sends this.
    category: str | None = None,
) -> list[JobOut]:
    query = _jobs_visible_query(db, scope, user)

    if group is not None:
        query = _apply_dashboard_filter(query, group, bucket)
    if gk2_status is not None:
        query = query.filter(Job.gk2_status == gk2_status)
    if category is not None and category != "missing":
        query = query.filter(_category_condition(category))
    elif category == "missing":
        query = _missing_documents_sql_candidates(query)

    if category in ("submitted", "completed"):
        # Newest SUBMISSION first, not newest arrival.
        #
        # These two screens are about what went to the ERP, and each row already prints that
        # moment under its own badge - "AI - ERP Submitted / Nov 04, 11:34 AM". Ordering them
        # by created_at instead put those stamps in no order at all down the page: Nov 03
        # 5:44pm, then 4:32pm, then 6:26pm, then Nov 04. An operator checking what has just
        # gone through had to read every row to find it.
        #
        # Falls back to created_at for a job finished before completed_at existed (and whose
        # history was too old to backfill from) - those sort by arrival, as they always did,
        # rather than sinking to the bottom as NULLs.
        query = query.order_by(
            _erp_submitted_when().desc(), Job.created_at.desc()
        )
    elif category == "failed":
        # Newest ERP submission first, the date this screen filters on. The list pages through
        # in this order and stops once a page is older than the date filter (pastDateWindow in
        # JobsPage.tsx), so the order MUST be the filter's date - ordered by arrival, a job that
        # arrived long ago but failed today sat on a page the list never loaded.
        query = query.order_by(_erp_failed_when().desc(), Job.created_at.desc())
    else:
        query = query.order_by(Job.created_at.desc())

    # "missing" (either as group=missing, the dashboard box, or category=missing, the sidebar
    # link) cannot be a single SQL predicate - see _is_missing_documents. The filters above
    # already narrowed to a small candidate set, so this only re-checks those, not the whole
    # table, then paginates in Python instead of in the database. "new" similarly needs that
    # same check applied the OTHER way (excluding, not selecting) - a job already showing its
    # own "Missing Documents" badge must not also appear under New Jobs.
    if group == "missing" or category == "missing" or category == "new":
        # Light rows for every candidate; each one's document check is reused while the job is
        # unchanged (app/core/job_rows.py) - this branch runs on every refresh of New Jobs.
        candidates = query.options(load_only(*_LIGHT_JOB_COLUMNS)).all()
        flags = _missing_flags(db, candidates)
        if group == "missing" or category == "missing":
            jobs_all = [j for j in candidates if flags.get(j.id)]
        else:  # category == "new"
            jobs_all = [j for j in candidates if not flags.get(j.id)]
        page = jobs_all[offset: offset + limit] if limit is not None else jobs_all
        jobs = _reload_jobs(db, [j.id for j in page])
    else:
        if limit is not None:
            query = query.offset(offset).limit(limit)
        jobs = query.all()

    # Bulk-prefetched ONCE for this whole list, instead of once per job inside _job_out - see
    # that function's own docstring. _job_stage's own verification-findings queries and
    # _customer_name's two queries together were measured as the large majority of the cost of
    # listing every job in a tenant, almost all of it spent re-fetching data that is IDENTICAL
    # for every job sharing one template (CrossDocLink rows, hardcoded-field ids) or that can
    # be read in one query across every job instead of one query per job (job-level field
    # values).
    # A row is worked out again only when its job changed (app/core/job_rows.py); everything
    # below runs for those jobs alone.
    from app.core import job_rows

    all_jobs = jobs
    vers = job_rows.versions([j.id for j in all_jobs])
    cached_rows = job_rows.lookup("row", all_jobs, vers)
    jobs = [j for j in all_jobs if j.id not in cached_rows]

    group_ids = {j.group_id for j in jobs}
    links_by_group: dict[str, list] = {
        gid: [] for gid in group_ids
    }
    for link in (
        db.query(CrossDocLink).filter(CrossDocLink.group_id.in_(group_ids)).all() if group_ids else []
    ):
        links_by_group[link.group_id].append(link)

    from app.models.custom_field import CustomField

    hardcoded_ids_by_group: dict[str, set] = {gid: set() for gid in group_ids}
    for cf in (
        db.query(CustomField.id, CustomField.group_id)
        .filter(CustomField.group_id.in_(group_ids), CustomField.kind == "hardcoded").all()
        if group_ids else []
    ):
        hardcoded_ids_by_group[cf.group_id].add(cf.id)

    job_ids = [j.id for j in jobs]
    job_level_fvs_by_job: dict[str, list] = {jid: [] for jid in job_ids}
    for fv in (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id.in_(job_ids), JobFieldValue.row_index.is_(None)).all()
        if job_ids else []
    ):
        job_level_fvs_by_job[fv.job_id].append(fv)

    # Only a job _job_stage will actually check (see its early returns) needs its values, and
    # only the columns that check reads - one query for the page, after the one above so the
    # rows it already loaded in full stay full.
    # ...and only on a template that has a cross-document check left once hidden fields are
    # taken out - exactly when _verification_findings itself would read them. Reading them for
    # every extracted job (18 Dec 2026, first version) loaded ~7,000 rows a refresh nobody used.
    cache: dict = {}

    def _has_checks(gid: str) -> bool:
        hidden = _memo(cache, ("hidden", gid), lambda: _hidden_mark_ids(db, gid))
        return any(l.source_mark_id not in hidden and l.target_mark_id not in hidden
                   for l in links_by_group.get(gid) or [])

    findings_fvs_by_job = _findings_values_by_job(db, [
        j.id for j in jobs
        if j.status == "extracted" and not j.stage_override and j.gk2_status != "failed"
        and _has_checks(j.group_id)
    ])
    built: dict[str, JobOut] = {}
    for j in jobs:
        row = _job_out(db, j, links_by_group, hardcoded_ids_by_group, job_level_fvs_by_job,
                       findings_fvs_by_job, cache)
        job_rows.store("row", j, vers, row)
        built[j.id] = row
    return [cached_rows.get(j.id) or built[j.id] for j in all_jobs]


# The job columns a candidate check reads (_is_missing_documents) and the cache keys on.
_LIGHT_JOB_COLUMNS = (Job.id, Job.group_id, Job.status, Job.gk2_status, Job.stage_override,
                      Job.updated_at, Job.created_at)


def _reload_jobs(db: Session, ids: list[str]) -> list[Job]:
    """These jobs in full (bar the large columns), in this order - for candidates loaded light."""
    if not ids:
        return []
    full = {j.id: j for j in db.query(Job).options(
        *(defer(getattr(Job, c)) for c in _LIST_DEFERRED if hasattr(Job, c)))
        .filter(Job.id.in_(ids)).populate_existing().all()}
    return [full[i] for i in ids if i in full]


def _missing_flags(db: Session, jobs: list) -> dict[str, bool]:
    """{job_id: _is_missing_documents} - reused while a job is unchanged (app/core/job_rows.py),
    so a refresh loads documents only for jobs that changed since the last one."""
    from app.core import job_rows

    vers = job_rows.versions([j.id for j in jobs])
    flags: dict[str, bool] = dict(job_rows.lookup("missing", jobs, vers))
    todo = [j for j in jobs if j.id not in flags]
    if not todo:
        return flags
    ids = [j.id for j in todo]
    docs_by_job: dict[str, list[JobDocument]] = {jid: [] for jid in ids}
    for i in range(0, len(ids), 500):
        for jd in (db.query(JobDocument).options(defer(JobDocument.extracted_json))  # only slot + file are read
                   .filter(JobDocument.job_id.in_(ids[i:i + 500])).all()):
            docs_by_job[jd.job_id].append(jd)
    gids = {j.group_id for j in todo}
    group_docs: dict[str, list[TemplateDocument]] = {gid: [] for gid in gids}
    for td in (db.query(TemplateDocument).filter(TemplateDocument.group_id.in_(gids)).all() if gids else []):
        group_docs[td.group_id].append(td)
    for j in todo:
        f = _is_missing_documents(db, j, job_documents=docs_by_job.get(j.id, []),
                                  group_docs=group_docs.get(j.group_id, []))
        flags[j.id] = f
        job_rows.store("missing", j, vers, f)
    return flags


# The path spells out /jobs itself: this router is mounted with NO prefix, so "/{job_id}/
# history" registered at the API root instead - it 404'd, and it also sat there as a
# greedy two-segment route able to shadow anything else at the top level.
class StopJob(BaseModel):
    reason: str | None = None
    # Only for a run that is genuinely still going: the browser cannot be killed from here, so
    # marking it failed while it is still driving the ERP means the entry may land anyway.
    force: bool = False


@router.post("/jobs/{job_id}/stop", response_model=JobDetailOut)
def stop_job(
    job_id: str,
    payload: StopJob,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Stop a job that is stuck on `processing`, and mark it failed.

    Nothing could do this before. `status` is set to `processing` before the entry starts and
    only rewritten when it finishes, so a run whose thread died - which is what happens every
    time the server is restarted under one - left the job saying `processing` for ever. It
    could not be re-run, could not be completed, and showed as Running on every screen.
    """
    job = scoped_query(db, Job, scope).filter(Job.id == job_id).one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    # Same access rule as _load_job: mode-assigned operators are gated by mode instead of
    # ownership.
    if user.role == OPERATOR:
        if user.assigned_modes:
            group = db.get(TemplateGroup, job.group_id)
            if group is None or group.mode not in user.assigned_modes:
                raise HTTPException(status_code=404, detail="Job not found")
        elif job.assigned_operator_id not in (None, user.id):
            raise HTTPException(status_code=404, detail="Job not found")
    if user.role == MANAGER:
        from app.models.user_template import assigned_group_ids

        if job.group_id not in assigned_group_ids(db, user.id):
            raise HTTPException(status_code=404, detail="Job not found")
    if job.status != "processing":
        raise HTTPException(status_code=409,
                            detail=f"This job is not running - it is {job.status!r}.")
    if live_runs.is_alive(job_id) and not payload.force:
        raise HTTPException(
            status_code=409,
            detail=("This entry is still going - it sent a screen moments ago. Stopping it here "
                    "marks the job failed but cannot close the browser, so the entry may still "
                    "land in the ERP. Send force=true if you mean to do that anyway."),
        )
    job.status = "failed"
    job.erp_status = "stopped"
    job.erp_reason = payload.reason or (
        "Stopped by hand. The entry was not running any more - most likely the server was "
        "restarted while it was in progress."
    )
    db.commit()
    live_runs.clear(job_id)
    db.refresh(job)
    return _build_detail(db, job)


def _put_back_on_entry(db: Session, job: Job) -> None:
    """Clear THIS job's failed run and stand it ready to enter again. Values are untouched.

    A re-run is not a restart. The operator has usually corrected one box on the screen and
    wants the entry attempted again with everything else exactly as it was - so nothing here
    deletes a value, an approval or a document. Only the record of the LAST RUN is cleared, and
    only for this job.

    ONE implementation, because two routes lead here and they must leave the job identical:
    "Ready for entry" on the admin side and "Rerun job" on the operator's.
    """
    if job.status == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job is running. Stop it before putting it back on ERP Entry.")
    # A "completed" run that never actually captured the ERP's own job number is not
    # trustworthy as a real success (its capture step may simply have failed against a
    # differently-laid-out page - see persist_run_outcome/_outer_status) - confirmed with the
    # user this should still be retryable, unlike a completed run that DID capture one, where
    # running it again would risk entering the exact same shipment into the real ERP twice.
    erp_job_no = ((job.erp_captured or {}).get("ERP_Job_No") or {}).get("value", "").strip()
    completed_without_job_no = job.status == "completed" and not erp_job_no
    if job.status == "completed" and erp_job_no:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("This job has already been entered into the ERP. Running it again would "
                    "enter it twice."))
    if job.status != "failed" and not completed_without_job_no:
        # Both docstrings above say "failed" explicitly - this exists to retry an ERP run
        # that broke on one step (or completed without proof it really went in), not to
        # fast-forward a job that has never reached ERP Entry at all. Without this, "Rerun
        # job" being visible on every job page regardless of state let it skip a job straight
        # from Data Validation to "Ready for Submission" - past its own GK1 review - just by
        # being pressed early.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has no failed ERP run to retry.")
    job.status = "extracted"
    job.stage_override = "ERP Submission"
    # The old failure must not keep showing on a job that is being set up to run again. The LOG
    # and the AI's reading of the failure screen go with it: they describe a run that is no
    # longer this job's state, and leaving them under a job that says "ready" is how the ERP
    # Entry screen ended up showing "The last ERP entry failed" above a form about to run
    # again perfectly well.
    _capture_value_fix_watch(db, job)
    job.erp_status = None
    job.erp_reason = None
    job.erp_failed_field = None
    job.erp_failed_value = None
    job.erp_log = None
    job.erp_diagnosis = None
    job.erp_help = None
    if completed_without_job_no and job.gk2_status == "submitted":
        # A GK2-involved run that reported "submitted" but never proved a job number actually
        # went in - clear this so the UI re-offers the normal Final Submit flow instead of
        # being stuck showing "AI - ERP Submitted" (with GK2's own button disabled, since
        # gk2CanAct only allows "pending"/"failed") for a job that was just put back on ERP
        # Entry. A genuinely FAILED gk2_status is never touched here - GK2 retries that
        # directly through their own Retry & Proceed button, unchanged.
        job.gk2_status = None
    db.commit()
    live_runs.clear(job.id)
    db.refresh(job)


@router.post("/jobs/{job_id}/ready-for-entry", response_model=JobDetailOut)
def ready_for_entry(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN)),
) -> JobDetailOut:
    """Put a failed job back on ERP Entry, ready to run, WITHOUT re-extracting it.

    The only way to make a failed job runnable was "Run failed job again", which resets it to
    draft and re-extracts - and re-extraction throws away every value the operator typed. The
    four duty notifications on this customer's jobs were retyped three times in one afternoon
    for exactly that reason, on a job whose only problem was one bad step in the ERP script.

    Nothing about the job's data is touched. The stage is pinned to ERP Entry so a cross-check
    that is already understood does not push it back to Verification.
    """
    job = _load_job(db, job_id, scope, user)
    _put_back_on_entry(db, job)
    return _build_detail(db, job)


_STEP_LINE = re.compile(r"^step (\d+)(\D|$)")


def _script_steps_for(db: Session, job: Job) -> int:
    """How many steps this job's ERP script has, so a progress bar has a length even before
    the first live frame arrives - and after the frames have been dropped."""
    from app.core.erp_script_pick import script_for
    from app.models.erp_script import ErpScript

    try:
        script = script_for(db, job)
        return len(script.steps or []) if script else 0
    except Exception:  # noqa: BLE001 — a bar must never break the screen it is on
        return 0


def run_progress(log, debug: dict | None, total_hint: int | None = None) -> dict:
    """How far through its steps a run has got: {done, total, percent}.

    Derived rather than stored, from two sources that cover the whole life of a run:

      - while it is going, the live frame knows exactly which step it is ON and how many there
        are ("step 23 of 30"), which is the only thing that can report a step still in flight;
      - once it is over the frames are dropped, but the LOG is kept - and every line begins
        "step N", so the highest N is how far it reached. That is what lets a job opened
        tomorrow still show how far it got.

    A bar drawn off nothing is worse than no bar, so `total` is 0 when nothing knows the
    length, and the screen can leave it out.
    """
    lines = log or []
    if isinstance(lines, str):
        lines = lines.splitlines()
    done = 0
    for line in lines:
        m = _STEP_LINE.match(str(line).strip())
        if m:
            done = max(done, int(m.group(1)))
    total = int((debug or {}).get("of") or 0) or int(total_hint or 0)
    # The step the run is sitting on is not finished yet - the log line for it comes after.
    at = int((debug or {}).get("step") or 0)
    if at:
        done = max(done, at - 1)
    if total:
        done = min(done, total)
    return {"done": done, "total": total,
            "percent": int(round(done * 100 / total)) if total else 0}


@router.get("/jobs/{job_id}/pull-progress")
def job_pull_progress(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """How far OCR has got on a job an email-connected mailbox just created - before any
    document has landed in a slot, so Document Capture otherwise shows nothing happening for
    however long reading every page takes. See app/core/email_progress.py.

    "active": false once OCR has finished (classification has started, or the job already
    has documents) - not an error, just nothing left to report; the frontend stops polling.
    """
    _load_job(db, job_id, scope, user)
    frame = email_progress.latest(job_id)
    if frame is None:
        return {"active": False}
    return {
        "active": True, "done": frame["done"], "total": frame["total"],
        "eta_seconds": frame["eta_seconds"],
    }


@router.get("/jobs/{job_id}/extraction-progress")
def job_extraction_progress(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """Where a running extraction has got to (app/core/extraction_progress.py): the phase,
    "N of M", and a time estimate. "active": false whenever the job is not extracting - so a
    run that failed and left a frame behind never shows a stale bar."""
    import time as _time

    from app.core import extraction_progress

    job = _load_job(db, job_id, scope, user)
    frame = extraction_progress.latest(job_id) if job.status == "extracting" else None
    if frame is None:
        return {"active": False}
    return {
        "active": True, "phase": frame["phase"], "done": frame["done"], "total": frame["total"],
        "eta_seconds": frame["eta_seconds"],
        "elapsed_seconds": round(_time.time() - frame["started"]),
    }


@router.get("/jobs/{job_id}/live")
def job_live(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """Where a running ERP entry has got to: the screen it is on, and the log so far.

    Poll this while a job is `processing` to watch the entry as it happens, rather than
    waiting for it to finish and reading the one screenshot it left behind.
    """
    job = _load_job(db, job_id, scope, user)
    frame = live_runs.latest(job_id)
    if frame is None:
        # Nothing live, so there is no picture: a run's screenshot is NEVER stored on the job.
        # It is put into the response at the moment the run ends and is not persisted anywhere,
        # so `job.erp_screenshot` does not exist and asking for it 500'd this endpoint for
        # every job. The last frame of a finished run is held by live_runs for a few minutes;
        # after that the log is all there is.
        # erp_log is a JSON LIST of lines, not a string, so take it as it comes.
        past = job.erp_log or []
        if isinstance(past, str):
            past = past.splitlines()
        return {"live": False, "status": job.status, "screenshot": None,
                "log": list(past), "debug": None,
                "progress": run_progress(past, None, _script_steps_for(db, job))}
    return {"live": not frame["done"], "status": job.status,
            "screenshot": frame["shot"], "log": frame["log"],
            "debug": frame.get("debug"),
            "progress": run_progress(frame["log"], frame.get("debug"),
                                     _script_steps_for(db, job))}


class JobEtaUpdate(BaseModel):
    # "YYYY-MM-DD", or None to clear it. A plain calendar date - a job has no timezone of its
    # own, so there is no "when" to attach to a time-of-day component.
    eta_date: str | None = None


@router.patch("/jobs/{job_id}/eta", response_model=JobDetailOut)
def set_job_eta(
    job_id: str,
    payload: JobEtaUpdate,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """GK1 sets (or clears) this job's target date, from the date-picker on the Jobs list.
    Drives the ETA boxes on the operator dashboard - see JobsOverview.tsx."""
    job = _load_job(db, job_id, scope, user)
    if payload.eta_date is not None:
        try:
            date.fromisoformat(payload.eta_date)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="eta_date must be a valid YYYY-MM-DD date",
            )
    job.eta_date = payload.eta_date or None
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


class JobAssignUpdate(BaseModel):
    # None clears the assignment (job goes back to "unassigned"/shared).
    operator_id: str | None = None


@router.patch("/jobs/{job_id}/assign", response_model=JobDetailOut)
def assign_job_operator(
    job_id: str,
    payload: JobAssignUpdate,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Set (or clear) which operator this job is assigned to, from the dropdown on the Jobs
    list. Always editable - reassigning simply overwrites the previous value, no locking."""
    job = _load_job(db, job_id, scope, user)
    if payload.operator_id:
        operator = db.get(User, payload.operator_id)
        if (
            not operator
            or operator.tenant_id != job.tenant_id
            or operator.role != OPERATOR
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="operator_id must be an operator in the same tenant",
            )
    job.assigned_operator_id = payload.operator_id or None
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


class StageMark(BaseModel):
    stage: str


@router.post("/jobs/{job_id}/stage", status_code=status.HTTP_204_NO_CONTENT)
def record_stage(
    job_id: str,
    payload: StageMark,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> None:
    """Record that the operator finished a stage and moved on.

    The history was built from status changes alone, and the backend has five of those — so
    it could never show the seven stages an operator actually works through. Moving from Data
    Validation to Dump Data changes no status and left no trace, and "Documents extracted ->
    Completed" is the whole story of a job that took someone an hour.

    Recorded only when the stage really moves: pressing Next twice, or clicking back through
    the rail, must not fill the history with noise.
    """
    job = _load_job(db, job_id, scope, user)
    stage = (payload.stage or "").strip()[:20]
    if not stage:
        return None
    last = (
        db.query(JobEvent)
        .filter(JobEvent.job_id == job.id, JobEvent.stage.isnot(None))
        .order_by(JobEvent.created_at.desc())
        .first()
    )
    if last is not None and (last.stage or "") == stage:
        return None
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                    stage=stage, note=f"Moved on to {stage}"))
    _mark_review_started(job)
    db.commit()
    return None


class DocumentApprove(BaseModel):
    approved: bool = True


@router.post("/jobs/{job_id}/manual-entry-fields", response_model=JobDetailOut)
def ensure_manual_entry_fields(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Make sure a document that may be entered by hand has its empty boxes on this job.

    Extraction does this itself; this is for a job that reached the state some other way - one
    extracted before the template turned the setting on, or whose Air Waybill was deleted
    afterwards. The review screen calls it when it finds a hand-entry tab with no fields.
    Adds only what is missing - never changes or removes a value.
    """
    job = _load_job(db, job_id, scope, user)
    group = db.get(TemplateGroup, job.group_id)
    if job.status not in ("draft", "extracting") and _ensure_manual_entry_fields(db, job, group):
        db.commit()
        db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/documents/{job_document_id}/approve", response_model=JobDetailOut)
def approve_document(
    job_id: str,
    job_document_id: str,
    payload: DocumentApprove,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Operator (GK1) presses "Submit for Approval" on ONE document, on Data Extraction —
    GK2 sees the same button labelled "Approve & Proceed" and re-reviews the SAME document
    independently: GK2's press is recorded on its own column (gk2_approved), never GK1's
    (approved), so GK2 opening a job GK1 already approved sees it as unapproved from their
    own side and has to press through it themselves. Every uploaded document on the job
    needs this (from whichever reviewer is looking at it) before the screen lets Next
    through — see blockedBecause("extraction") on the frontend, which is the actual gate."""
    job = _load_job(db, job_id, scope, user)
    jdoc = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if jdoc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if user.role == GK2:
        jdoc.gk2_approved = payload.approved
    else:
        jdoc.approved = payload.approved
    if payload.approved:
        _mark_review_started(job)
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/documents/approve-all", response_model=JobDetailOut)
def approve_all_documents(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Every document on this job that this reviewer has not approved yet, in one press.

    Per document it does exactly what approve_document does and nothing more - the same
    column for the same reviewer (GK2's press stays on gk2_approved, never GK1's), the same
    review-started stamp. Nothing downstream can tell the difference between this and the
    operator pressing through them one at a time.

    It exists because a job can now genuinely hold dozens of documents. JOB-FDF01E (12 Dec
    2026) arrived with one attachment named "INV 426120684-694,698-700.pdf" - fourteen
    invoices in a single PDF - which splits correctly into fourteen documents, and the job
    carries 39 in all. Approving them one at a time is 39 presses for GK1 and 39 again for
    GK2, for pages the operator has already read as one file.

    The screen names every document before asking (see the Approve-all window in
    JobRunPage.tsx): the point is a reviewer who has looked, not a faster way of not looking.
    """
    job = _load_job(db, job_id, scope, user)
    is_gk2 = user.role == GK2
    pending = [
        d for d in db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
        if d.file_path and not (d.gk2_approved if is_gk2 else d.approved)
    ]
    for jdoc in pending:
        if is_gk2:
            jdoc.gk2_approved = True
        else:
            jdoc.approved = True
    if pending:
        _mark_review_started(job)
        db.add(JobEvent(
            tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="Data Validation",
            note=("%d document(s) approved together by %s"
                  % (len(pending), user.full_name or user.email)),
        ))
        logger.info("job %s: %d document(s) approved together by %s",
                    job.reference, len(pending), user.email)
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/validation/approve", response_model=JobDetailOut)
def approve_validation(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Operator (GK1) presses "Approved and Proceed" on Data Validation - GK2 re-reviews the
    same job independently and presses their OWN copy of this button, recorded on its own
    column (gk2_validation_approved), never GK1's (validation_approved). Deliberately
    unconditional either way - it accepts the data even over an open Mismatch/Review flag,
    because pressing it IS the decision that whatever is flagged is fine to move on with. The
    cross-checks stay visible on the screen regardless; this button says a human looked, not
    that nothing was found."""
    job = _load_job(db, job_id, scope, user)
    now = datetime.now(timezone.utc)
    if user.role == GK2:
        job.gk2_validation_approved = True
        job.gk2_validation_approved_at = now
        job.gk2_validation_approved_by_id = user.id
    else:
        job.validation_approved = True
        job.validation_approved_at = now
        job.validation_approved_by_id = user.id
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


def _gk2_required_for_job(db: Session, job: Job) -> bool:
    """Whether this job's shipment type still needs a human GK2 review before the real ERP
    submission runs - see Tenant.gk2_required_by_mode. Since 2026-12-23 GK2 is retired from the
    screens (one Operator role; most jobs go to the ERP on their own), so GK2 is required ONLY
    where a tenant has explicitly set True for the job's shipment type. No entry, no mode, or
    nothing configured = not required (before, those meant required - but no live tenant used
    GK2 review any more: 4S and 5WAY had every shipment type set to False)."""
    tenant = db.get(Tenant, job.tenant_id)
    if tenant is None or not tenant.gk2_required_by_mode:
        return False
    group = db.get(TemplateGroup, job.group_id)
    mode = group.mode if group is not None else None
    if mode is None:
        return False
    return bool(tenant.gk2_required_by_mode.get(mode, False))


@router.post("/jobs/{job_id}/gk2/submit-for-approval", response_model=JobDetailOut)
def submit_for_gk2_approval(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Operator (GK1) presses "Final Submit for Approval" on ERP Submission — hands the job
    to a GK2 user, UNLESS the Tenant Admin has turned GK2 review off for this job's shipment
    type (Tenant.gk2_required_by_mode), in which case this runs the exact same pre-flight
    checks and real-ERP-submission kickoff gk2_approve itself uses (see
    _finalize_job_approval) - straight from GK1's own approval, skipping the GK2 queue
    entirely. See Job.gk2_status and Job.gk2_skipped."""
    job = _load_job(db, job_id, scope, user)
    if job.status != "extracted" or not job.validation_approved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cross Docs Verification must be approved before this can go to GK2.",
        )
    if _gk2_required_for_job(db, job):
        job.gk2_status = "pending"
        db.commit()
        db.refresh(job)
        return _build_detail(db, job)

    job.gk2_skipped = True
    job.erp_submitted_by_id = user.id    # GK1's own press goes straight to the ERP here
    _finalize_job_approval(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/gk2/reopen", response_model=JobDetailOut)
def reopen_gk2_submission(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN, TENANT_ADMIN)),
) -> JobDetailOut:
    """Put a job GK2 already approved back to "Pending GK2 Approval", for a genuine
    re-submission - most often a job that finished under the OLD placeholder approval (before
    a real ERP run existed behind it) and now needs to actually go through the ERP for real.

    Nothing about the job's data, documents or approvals is touched - only the two fields
    that decide where it sits: job.status back to "extracted" (submit-for-approval requires
    this, and it is what "Cross Docs Verification approved, not yet entered" means) and
    gk2_status back to "pending" (see Job.gk2_status). An admin action, not something GK2
    presses themselves - unlike a build/run failure sending a job back to "pending" on its
    own (see gk2_approve), this reopens a job GK2 already finished.
    """
    job = _load_job(db, job_id, scope, user)
    if job.gk2_status != "submitted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has not been through GK2 approval, so there is nothing to reopen.",
        )
    job.status = "extracted"
    job.gk2_status = "pending"
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/gk2/sync-status", response_model=JobDetailOut)
def sync_gk2_status(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> JobDetailOut:
    """Correct a stale gk2_status left over from an earlier attempt, on a job whose real outcome
    (job.status) already reads "completed" - persist_run_outcome never touches gk2_status (see
    its own docstring), so a job that later succeeded through a path other than gk2_approve's
    own background thread (an Entry Browser rerun, for one) can be genuinely done while
    _outer_status still reads off whatever gk2_status the run happened to be sitting on the
    moment that path took over - "failed" from an earlier attempt, or an in-flight value like
    "entering_erp" a rerun started from but never itself advanced, forever.

    Narrow on purpose: only ever moves gk2_status to "submitted", and only once job.status
    already says "completed" — it does not touch, retry, resubmit, or otherwise run anything.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has not actually completed yet — there is nothing to sync.",
        )
    if job.gk2_status == "submitted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="gk2_status already says \"submitted\", so there is nothing to fix here.",
        )
    job.gk2_status = "submitted"
    # This job really did go through the AI path - the badge just drifted (that's this whole
    # endpoint's reason to exist). Set the durable marker too, if a stale earlier reset had
    # already cleared it, so the Jobs list's own Submitted/Completed split agrees with the
    # fix this endpoint just made rather than drifting right back on the next retry.
    if job.ai_submitted_at is None:
        job.ai_submitted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/erp-resubmit", response_model=JobDetailOut)
def erp_resubmit(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, GK2, SUPER_ADMIN)),
) -> JobDetailOut:
    """Send a job already in the ERP again, into the SAME ERP job (app/core/erp_resubmit.py).

    Only where the job's entry script can update an existing ERP job - its IF "ERP_Job_No has a
    value" branch. The job is marked allowed for one run and queued exactly as GK2's approval
    queues an entry: the same Excel build (the edited copy when there is one), the same script,
    the same outcome handling. The script's IF branch opens ERP job <number> and updates it."""
    from app.core import erp_resubmit as _resubmit

    job = _load_job(db, job_id, scope, user)
    if _resubmit.running(job):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The ERP entry is running now - wait for it to finish.")
    # Its ERP job number is what says it is in the ERP - a resubmit that failed can be pressed again.
    if not _resubmit.erp_job_no(job):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job is not in the ERP yet - send it with the normal approval.")
    if not _resubmit.can_resubmit(db, job):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job's ERP script cannot update an existing ERP job, so it cannot be resubmitted.")
    number = _resubmit.erp_job_no(job)
    _resubmit.mark(job)
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                    note=f"{user.full_name or user.email} resubmitted this job into ERP job {number}"))
    db.commit()
    _kick_off_real_erp_submission(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/gk2/approve", response_model=JobDetailOut)
def gk2_approve(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, GK2, SUPER_ADMIN, SUPPORT)),
) -> JobDetailOut:
    """GK2 presses "Final Approve & Proceed" — moves to "preparing_erp" (shown as "AI -
    Preparing for ERP") right away, and a background thread does the actual work, landing on
    a REAL outcome instead of the fixed 5-second delay this used to be. The frontend already
    polls after calling this (see gk2ApproveAndProceed in JobRunPage.tsx), written for exactly
    this shape - built once for the old placeholder, unchanged for the real thing.

    For an Excel-entry customer (see TemplateGroup.entry_mode / excel_config): this is the
    SAME real ERP run complete_job's Submit Entry does - the job's import workbook is built
    ("AI - Preparing for ERP"), the tenant's ready ErpScript is then replayed against the real
    ERP with that workbook attached to its recorded upload step ("ERP Entry Process Started"),
    and the outcome is whatever the ERP actually did. Success (the run completed, or completed
    with a captured reference) shows "AI - ERP Submitted"; anything the run could not get past
    - the script itself failing, the workbook coming out empty, no ready script configured at
    all - shows "Failed", with the reason attached to erp_status/erp_reason (the existing
    "last ERP entry failed" banner already shows these regardless of role). A failed run is
    not a dead end: GK2 can press Final Approve & Proceed again themselves once whatever's
    wrong is fixed, with no GK1 or admin step in between - see the "pending" OR "failed" check
    just below.

    A template NOT set up for Excel entry keeps the OLD placeholder outcome (always
    "submitted", nothing real happens) until a real submission path exists for it too - only
    the "was this synchronous" gap is fixed everywhere; "was this real" is fixed only where an
    Excel mapping already makes it possible.

    GK1 (operator) may call this too, but ONLY to retry a job that has already FAILED - never
    for the original "pending" sign-off, which stays GK2's own genuine second approval. See
    the requirement this was built for: "only failed jobs are eligible for correction and
    resubmission." An operator pressing this on a "pending" job is refused below, same 409
    shape as every other state guard here.
    """
    job = _load_job(db, job_id, scope, user)
    # Production Support may press Retry too - on a FAILED run only, same as GK1.
    if user.role in (OPERATOR, MANAGER, TENANT_ADMIN, SUPPORT) and job.gk2_status != "failed":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a failed ERP submission can be corrected and resubmitted here - "
                   "the original approval is GK2's own.",
        )
    if job.gk2_status not in ("pending", "failed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job is not waiting on a GK2 approval.",
        )
    # gk2_skipped means GK2 review was never REQUIRED for this shipment mode in the first
    # place (see submit_for_gk2_approval's own skip path) - gk2_validation_approved is then
    # never set by anyone, for any job of this mode, ever. Found live: a skipped job whose
    # real ERP run failed could not be retried by GK1 OR GK2 at all - this 409 fired
    # unconditionally even though there was no GK2 review to have approved.
    if not job.gk2_skipped and not job.gk2_validation_approved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approve Cross Docs Verification (GK2's own review) before the final approval.",
        )
    # Whoever pressed it - GK2, or GK1 retrying a failed run - is told how it ends.
    job.erp_submitted_by_id = user.id
    if user.role == SUPPORT:
        from app.models.support_activity import SupportActivity

        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                        stage="ERP Submission",
                        note=f"ERP entry retried by Production Support - {user.full_name or user.email}"))
        db.add(SupportActivity(kind="retry_erp", tenant_id=job.tenant_id, job_id=job.id, user_id=user.id,
                               text=f"{job.reference} - ERP entry retried"))
    _finalize_job_approval(db, job)
    return _build_detail(db, job)


def _capture_value_fix_watch(db: Session, job: Job) -> None:
    """Self-healing level 3: before a retry clears a refused job's card, note each refused box and
    its value, so the value it goes in with can become a suggested fix (app/core/value_fixes.py)."""
    try:
        from app.core import value_fixes

        value_fixes.capture(db, job)
    except Exception:  # noqa: BLE001 - learning must never stop a retry
        logger.exception("value fix capture failed for %s", job.id)


def _finalize_job_approval(db: Session, job: Job) -> None:
    """The pre-flight checks and real-ERP-submission kickoff behind a job's final approval -
    shared by gk2_approve (after its own GK2-specific guards above: gk2_status itself, and
    gk2_validation_approved) and submit_for_gk2_approval's skip-GK2 path (a tenant that has
    turned GK2 review off for this job's shipment type - see Tenant.gk2_required_by_mode) - a
    skipped job is held to exactly the same bar a GK2-reviewed one is."""
    # The same pre-flight complete_job requires before it touches the real ERP - a GK2 run is
    # no less real now, so a required field the operator never answered must block it here
    # exactly as it would block Submit Entry.
    #
    # Not for a FAILED run of a job Auto ERP sent: its asked fields were never a person's to
    # answer - Auto ERP fills them (auto_erp.maybe_auto_submit, and auto_erp_complete when the
    # ERP sheet is built). Asking for them here meant the desk's Retry and the automatic retry
    # of a temporary failure could never resend an Auto ERP job (409, 19-20 Dec 2026). It is
    # resent to the same bar as its first send; a person's corrections go with it.
    auto_retry = bool(getattr(job, "auto_erp_submitted", False)) and job.gk2_status == "failed"
    if auto_retry:
        try:
            from app.core.customs_tariff_jobs import auto_apply as _tariff_auto, fill_empty as _tariff_fill

            from app.core.dropdown_snap import snap_job as _snap_job

            _snap_job(db, job, use_ai=False)   # a name still where the ERP takes the list's code (district)
            _tariff_fill(db, job)           # a line still without a CTH: the AI is asked again
            with db.begin_nested():
                _tariff_auto(db, job)       # each line's tariff code into the CTH box - no AI
        except Exception:  # noqa: BLE001 - the CTH boxes stay as they are
            logger.exception("job %s: tariff codes not refreshed before the retry", job.reference)
        from app.core import dump_columns as _dump_columns_retry

        _dump_columns_retry.refill_tariff_lines(db, job, _product_line_keys(db, job))
        try:
            from app.core.auto_erp_complete import fill_tariff_units

            with db.begin_nested():
                fill_tariff_units(db, job)  # each line's SQC unit = the tariff's unit for its CTH (erp_rules)
        except Exception:  # noqa: BLE001 - the workbook still sends the tariff's unit (complete_for_erp)
            logger.exception("job %s: tariff units not refreshed before the retry", job.reference)
        from app.core.export_ports import refresh_for_retry

        refresh_for_retry(db, job)      # an export's unsure port codes: the exporter's usual port, to check
        from app.core.invoice_number_check import refresh_for_retry as _numbers_for_retry

        _numbers_for_retry(db, job)     # an invoice number the packing list almost says: read again
        from app.core.line_net_weight import refresh_for_retry as _weights_for_retry

        _weights_for_retry(db, job)     # lines without their net weight: from the packing list
        from app.core.customs_house import refresh_for_retry as _customs_house_for_retry

        from app.core.entry_checks import refresh_for_retry as _import_values_for_retry

        _import_values_for_retry(db, job)       # a container number not read, a package unit the ERP lacks
        _customs_house_for_retry(db, job)       # an empty customs house code: from the port or the branch
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="ERP Submission",
                        note="Retried as Auto ERP sends it - the fields Auto ERP fills are filled again"))
    pending = [] if auto_retry else _unanswered_operator_fields(db, job)
    if pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("Enter a value for these fields before submitting the entry: "
                    + ", ".join(pending)),
        )

    # GK1 chose Approval for IRN (not Skip) on IRN Documents Upload - the real ERP submission
    # does not run yet. Park the job in its own wait-state instead, next to the per-document
    # DSC + IRN Number action (still a placeholder - see Job.irn_approval_requested). Skip
    # (irn_approval_requested stays False, including for every job from before this existed)
    # falls straight through to the real submission below, unchanged.
    if job.irn_approval_requested:
        job.gk2_status = "irn_document_process"
        db.commit()
        db.refresh(job)
        return

    _kick_off_real_erp_submission(db, job)


@router.post("/jobs/{job_id}/verify", response_model=JobDetailOut)
def verify_job(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, GK2, SUPER_ADMIN, ADMIN, TENANT_ADMIN)),
) -> JobDetailOut:
    """A human confirming the AI/ERP automation actually submitted this job - the Submitted
    Jobs screen's "Verified" button. Moves it on to the Completed Jobs screen (see
    _job_category); nothing before this ever does, so an AI-submitted job would otherwise sit
    on Submitted Jobs forever with no way out.

    Only meaningful for a job the automation already submitted (ai_submitted_at set) - the
    direct Submit Entry path needs no equivalent action, since an operator pressing that
    button already IS the human confirming it, in real time. Checks ai_submitted_at, not the
    current gk2_status - a later retry through the regular entry screen deliberately resets
    gk2_status to None (see _job_category's own docstring), and this job must stay
    verifiable even then.
    """
    job = _load_job(db, job_id, scope, user)
    if job.ai_submitted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has not been submitted to the ERP yet, so there is nothing to verify.",
        )
    if job.erp_verified_at is None:
        job.erp_verified_at = datetime.now(timezone.utc)
        job.erp_verified_by_id = user.id
        db.commit()
        db.refresh(job)
    return _build_detail(db, job)


class MarkErpSubmittedIn(BaseModel):
    erp_job_no: str | None = None
    # The Super Admin looked the number up in the ERP themselves (e.g. on the run's own
    # screenshot) - stands in for the "Job saved successfully" log line, which a run that
    # clicks straight through the save confirmation never writes.
    checked_in_erp: bool = False


# What an ERP job number looks like (MAA/AI/36434/26-27, MAA/SI/1234/26-27). Anything else read
# off the screen - a blank box, "New", a label - is not proof the job was saved.
_ERP_JOB_NO_RE = re.compile(r"[A-Z0-9]{2,6}(/[A-Z0-9\-]{1,12}){2,4}")


@router.post("/jobs/{job_id}/mark-erp-submitted", response_model=JobDetailOut)
def mark_erp_submitted(
    job_id: str,
    payload: MarkErpSubmittedIn | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> JobDetailOut:
    """A human confirming the entry actually went through on the ERP's own side, even though
    the automation itself reported this run as failed - the mirror image of verify_job (which
    confirms an automation-reported SUCCESS), for when the automation gets the outcome wrong
    the other way. Found live: a run submitted cleanly (erp_captured already held a real
    ERP_Job_No matching this job's own reference) and only crashed LATER, on an unrelated extra
    screen the ERP showed afterward - persist_run_outcome has no way to tell "crashed after
    succeeding" apart from "never succeeded at all", so it marked the whole run failed.

    Gated on real evidence, not a blanket override: refuses unless erp_captured already holds a
    non-blank ERP_Job_No, so this can only confirm a run that genuinely got far enough to read
    one back - an admin cannot use it to wave through a run that truly never reached the ERP.

    `erp_job_no` (body, optional): the number read off the ERP by a person, for a run that the
    ERP itself confirmed ("Job saved successfully" in this job's own ERP log) but that stopped
    before its read-back step. 5 Dec 2026: three Air Import runs saved MAA/AI/36390, 36396 and
    36397, then failed at CheckList - nothing captured, so they could not be marked at all,
    and Retry would have filed duplicates. Still gated on evidence: no "saved" in the log, no
    typed number accepted. A captured number always wins over a typed one.

    `checked_in_erp` (body, optional): the Super Admin found the number in the ERP themselves -
    accepted in place of the log line. JOB-8487AA: the screenshot showed MAA/AI/36434/26-27
    saved, but its run clicked through the save confirmation without logging "saved".
    """
    job = _load_job(db, job_id, scope, user)
    erp_job_no = ((job.erp_captured or {}).get("ERP_Job_No") or {}).get("value", "").strip()
    typed = re.sub(r"\s+", "", (payload.erp_job_no if payload else None) or "").upper()
    if not erp_job_no and typed:
        log = job.erp_log if isinstance(job.erp_log, str) else json.dumps(job.erp_log or "", default=str)
        checked = bool(payload and payload.checked_in_erp)
        if not checked and not re.search(r"saved successfully", log or "", re.IGNORECASE):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This job's ERP log never shows \"Job saved successfully\" - there is no "
                       "evidence the entry went through, so a typed job number is not accepted. "
                       "If you found the number in the ERP yourself, send checked_in_erp: true.",
            )
        if not _ERP_JOB_NO_RE.fullmatch(typed):
            raise HTTPException(status_code=422, detail=f"{typed!r} does not look like an ERP job number "
                                                        "(e.g. MAA/AI/36396/26-27).")
        erp_job_no = typed
        job.erp_captured = {**(job.erp_captured or {}), "ERP_Job_No": {
            "label": "ERP Job No", "value": typed, "kind": "value",
            "description": f"Typed in by {user.email} from the ERP - the run saved the job but "
                           "stopped before reading its number back."}}
    if not erp_job_no:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No ERP job number was ever captured for this job - there is no evidence "
                   "the entry actually went through to confirm.",
        )
    job.status = "completed"
    job.stage_override = None
    job.gk2_status = "submitted"
    if job.ai_submitted_at is None:
        job.ai_submitted_at = datetime.now(timezone.utc)
    # A manual mark has no run to time - submitted and completed are the same moment.
    job.erp_submitted_at = datetime.now(timezone.utc)
    job.erp_status = "ok"
    job.erp_reason = (
        f"Manually confirmed by {user.email}: the ERP entry actually succeeded "
        f"(ERP job number {erp_job_no}) - the automation crashed on an unrelated later screen "
        "and reported this run as failed by mistake."
    )
    # Same promotion persist_run_outcome already does on a real success - this job may not
    # have gone through that path cleanly if the crash happened before it got there. No
    # previous number is passed: nothing re-ran here, so only an untouched placeholder moves,
    # which is exactly what this did before.
    _adopt_erp_job_no(db, job, erp_job_no)
    _drop_end_screenshots(job)
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/already-in-erp", response_model=JobDetailOut)
def already_in_erp(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, GK2, SUPER_ADMIN)),
) -> JobDetailOut:
    """A person entered this failed job in the ERP themselves: "Job Already Exists", so it leaves the
    failed list and nobody sends it a second time (28 Dec 2026: 14 of 18 failed export jobs were already
    in the ERP by hand). The same outcome the robot records when the ERP says so. Failed jobs only."""
    job = _load_job(db, job_id, scope, user)
    if job.gk2_status != "failed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Only a job that failed to go into the ERP can be marked like this.")
    who = user.full_name or user.email
    job.status = "extracted"
    job.gk2_status = "already_submitted"
    job.stage_override = None
    job.erp_status = "already_submitted"
    job.erp_reason = f"{who} said this job is already in the ERP (entered by hand)."
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="ERP Submission",
                    note=f"Marked as already in the ERP by {who}"))
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


def _kick_off_real_erp_submission(db: Session, job: Job) -> None:
    """The background kickoff gk2_approve's own real-submission path uses - factored out so
    the IRN-signing completion path (app/api/v1/public_irn.py's sign endpoint, once every
    document header on a GK1-Approval-for-IRN job has its DSC-signed file + IRN number) can
    trigger the exact same real ERP run rather than a second copy that could drift from what
    GK2 pressing "Final Approve & Proceed" itself does.

    Runs through the shared, size-limited pool in app/core/erp_queue.py (see
    system_settings.erp_script_workers) rather than a bare new thread per call - two jobs
    approved moments apart no longer run two simultaneous ERP logins against the same
    account; the second one simply waits its turn in the pool's own queue."""
    grp = db.get(TemplateGroup, job.group_id)
    is_excel_entry = grp is not None and (grp.entry_mode or "fields") == "excel"
    job.gk2_status = "preparing_erp"
    # This submission's own start - overwritten on every attempt (see Job.erp_submitted_at).
    job.erp_submitted_at = datetime.now(timezone.utc)
    # Clear the LAST attempt's result the moment a new one starts - otherwise the "ERP
    # replay result" banner (job.erp_status, shown regardless of gk2_status) keeps showing
    # "Entered into the ERP and submitted" from a previous run while THIS run is still only
    # "ERP Entry Process Started", which is exactly the stale, misleading combination a
    # screenshot caught: the badge said one thing and the banner below it said another.
    _capture_value_fix_watch(db, job)
    job.erp_status = None
    job.erp_reason = None
    job.erp_diagnosis = None
    job.erp_help = None
    job.erp_failed_field = None
    job.erp_failed_value = None
    db.commit()
    db.refresh(job)

    from app.core.erp_redis_queue import enqueue
    from app.core.system_settings import get_erp_script_workers

    job_id = job.id
    workers = get_erp_script_workers(db)
    # The queue holds the job's ID, not a closure, so the backlog survives this process - a
    # deploy landing between approval and submission used to drop every job still waiting,
    # leaving it on "AI - Preparing for ERP" with nothing to re-submit it. Falls back to the
    # old in-process pool whenever Redis is not configured or not reachable, so a box that
    # has never heard of Redis behaves exactly as before. The 2-second pause before the work
    # (so the badge is readable) lives in erp_redis_queue.run_one now, which both backends
    # go through.
    where = enqueue(job_id, is_excel_entry=is_excel_entry, desired_workers=workers)
    logger.info("job %s queued for the ERP via %s (%d worker(s))", job.reference, where, workers)


def _run_gk2_submission(db: Session, job_id: str, is_excel_entry: bool) -> None:
    """The actual work behind GK2's approval, factored out of gk2_approve's background
    thread so it can be called directly - with the test's own db_session, no threading, no
    separate SessionLocal - rather than only reachable through a real background thread
    against the production database, where a test's isolated session could never see it.

    Does nothing if the job has moved on already (a second, racing call - or, in a test, a
    thread that fired for real against the production database, which never has the job the
    test cares about; harmless, since the caller checks the job's state directly afterward).

    For an Excel-entry customer this is the SAME real ERP run complete_job's Submit Entry
    does: build the workbook ("AI - Preparing for ERP"), find the tenant's ready ErpScript for
    this template, attach the workbook to its recorded upload step, and replay it against the
    real ERP ("ERP Entry Process Started") - not just build the file and call that success.
    persist_run_outcome is the one function anything that runs an entry goes through (see
    complete_job), so this reuses it rather than a second copy that could drift from what
    Submit Entry actually does.
    """
    job = db.get(Job, job_id)
    if job is None or job.gk2_status != "preparing_erp":
        return
    # This whole flow keeps job.status at "extracted" throughout, on purpose - a failure marks
    # gk2_status "failed" (shown as "Failed") rather than failing the JOB itself, precisely so
    # a retry needs nothing from GK1/an admin (see gk2_approve's "pending" OR "failed" check).
    # That only holds if a later SUCCESS also clears any "failed" a job was left carrying from
    # before this retry behaviour existed (deploy69) - otherwise the badge (from
    # gk2_status/erp_status) and job.status quietly disagree forever: "AI - ERP Submitted"
    # showing on a job whose own status still says "failed".
    job.status = "extracted"
    # The last gate before the ERP: the same shipment (house bill, or master bill + invoice) of
    # this customer already in the ERP -> not entered, never auto-retried. app/core/duplicate_hbl.py
    from app.core.duplicate_hbl import erp_block_reason

    blocked = erp_block_reason(db, job)
    if blocked:
        job.gk2_status = "failed"
        job.erp_status = "error"
        job.erp_reason = blocked
        job.erp_failed_at = datetime.now(timezone.utc)
        db.commit()
        logger.warning("job %s: not entered into the ERP - %s", job.reference, blocked)
        return
    from app.core.erp_resubmit import consume as _consume_resubmit

    if _consume_resubmit(job):
        # One press, one run: the mark is used up here, whatever the run's outcome.
        db.commit()
        logger.info("job %s: resubmitting into ERP job %s", job.reference,
                    ((job.erp_captured or {}).get("ERP_Job_No") or {}).get("value"))
    if not is_excel_entry:
        job.gk2_status = "submitted"
        if job.ai_submitted_at is None:
            job.ai_submitted_at = datetime.now(timezone.utc)
        db.commit()
        return

    def _fail(reason: str) -> None:
        # Not a dead end - GK2 sees "Failed" plus the reason (the existing "last ERP entry
        # failed" banner already shows erp_status/erp_reason regardless of role), fixes
        # whatever needs fixing, and presses Final Approve & Proceed again themselves. Nothing
        # here makes the job itself un-submittable the way a truly broken job would be, so it
        # does not need GK1 or an admin to intervene before a retry.
        job.gk2_status = "failed"
        job.erp_status = "error"
        job.erp_reason = reason
        db.commit()
        logger.warning("job %s: GK2 approval failed - %s", job_id, reason)

    from app.core.browser import _resolve_upload, play_steps
    from app.core.erp_script_pick import script_for
    from app.models.erp_script import ErpScript

    script = script_for(db, job)
    if script is None:
        _fail("No ready ERP script is configured for this template.")
        return

    dl_dir = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
    dl_dir.mkdir(parents=True, exist_ok=True)
    try:
        book = _build_job_excel(db, job, out_dir=dl_dir, check_rules=True)
    except ErpRulesFailed as exc:
        job.erp_help = exc.help
        job.erp_failed_at = datetime.now(timezone.utc)
        _fail(str(exc))
        return
    except ExcelBuildFailed as exc:
        _fail(str(exc))
        return
    # An auto-submitted job's build lists the values it filled on the job's note
    # (_note_auto_fills) - saved now, before the long ERP run, so it is not lost.
    if job.auto_erp_submitted:
        db.commit()

    grp = db.get(TemplateGroup, job.group_id)
    cfg = grp.excel_config or {}
    values, rows = entry_values_and_rows(db, job)

    # Documents the operator uploaded, so an `upload` step can attach one by name, plus the
    # workbook just built - under a fixed name, its own file name, and the template's
    # configured file name, so a step recorded against any of those still resolves.
    up_map: dict[str, str] = {}
    for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
        if not jd.file_path:
            continue
        tdoc = (db.get(TemplateDocument, jd.template_document_id)
                if jd.template_document_id else None)
        for key in filter(None, (tdoc.name if tdoc else None, Path(jd.file_path).name)):
            up_map.setdefault(str(key), str(jd.file_path))
    up_map.setdefault("excel_import", str(book))
    up_map.setdefault(book.name, str(book))
    if cfg.get("file_name"):
        up_map.setdefault(str(cfg["file_name"]), str(book))
    # A correction of a job already in the ERP: only its cells, in the ERP's own Excel (erp_cell_update.py).
    from app.core import erp_cell_update as _cells, job_papers

    up_map.update(_cells.uploads(job, dl_dir))
    job_papers.prepare(db, job, script.steps, up_map, values, dl_dir)

    # The workbook only reaches the ERP through a recorded `upload` step - refuse before
    # touching the ERP, same as complete_job, rather than submit an import with no file and
    # still report it as if it went in.
    if not any(
        st.get("action") == "upload"
        and _resolve_upload(str(st.get("value") or ""), up_map) == str(book)
        for st in _script_steps_all(script.steps)
    ):
        others = sorted({
            str(st.get("value") or "").strip()
            for st in _script_steps_all(script.steps)
            if st.get("action") == "upload" and str(st.get("value") or "").strip()
        })
        _fail(
            f"This customer is set to import a spreadsheet, and {book.name} was built for "
            f"this job, but the ERP script {script.name!r} has no upload step that attaches it"
            + (f" (its upload steps attach {', '.join(others)})" if others
               else " (it has no upload step at all)")
            + ". Record the ERP's import screen: press its Browse button and pick any "
              "spreadsheet, and every job will attach its own instead."
        )
        return

    login = (
        {"username": script.login_username or "", "password": script.login_password or ""}
        if script.has_login else None
    )

    def _live(shot, log, debug=None, _jid=job.id):
        live_runs.publish(_jid, shot, log, debug=debug)

    # The same session reuse complete_job's Submit Entry has had all along, which this path
    # - the one GK2's "Final Approve & Proceed" actually runs - never got. Without it every
    # job here replays the full login, and with erp_script_workers above 1 that is several
    # logins into one ERP account at once; SOFTLINK answers the second by offering to kill
    # the first. See app/core/erp_session.py.
    sess_file = None
    ckpt = script.checkpoint_index if script.stay_open else None
    if ckpt is not None:
        sess_file = erp_sessions_dir() / f"{script.id}.json"

    from app.core import branch_sessions, erp_priority
    from app.core.erp_session import script_slot

    # A branch-routed script runs on its branch's always-on login (app/core/branch_sessions.py)
    # alongside that branch's other jobs; anything else runs exactly as before.
    branch = branch_sessions.branch_for_job(db, script, values)
    if branch is not None and branch.get("missing"):
        _fail(branch["missing"])
        return
    if branch is not None:
        logger.info("job %s: ERP entry on the %s branch login", job.reference, branch["branch"])

    while True:
        # An Entry Browser run holds the ERP (one login per account) - wait it out before
        # logging in, still reading "AI - Preparing for ERP". See app/core/erp_priority.py.
        # Not on a branch login: those never log in, and the Entry Browser runs on them too.
        if branch is None:
            erp_priority.wait_turn()
        db.refresh(job)
        if job.gk2_status != "preparing_erp":
            # The Entry Browser run that held the ERP was THIS job, and wrote it up
            # (persist_run_outcome clears gk2_status) - running it again would enter it twice.
            logger.info("job %s: already run from the Entry Browser - not queued again",
                        job.reference)
            return
        # Everything up to here was preparation - "AI - Preparing for ERP" is still accurate.
        # Only from here does the run actually touch the real ERP, so that is when the badge
        # moves to "ERP Entry Process Started" - a visibly different, longer-running stage from
        # a workbook build that finishes in under a second.
        job.gk2_status = "entering_erp"
        db.commit()
        try:
            if branch is not None:
                # No pause: each job is its own copy of the branch login's step-7 page, so an
                # Entry Browser run (also on the branch login) cannot disturb it.
                result = branch_sessions.play_on_branch(branch, lambda sess: play_steps(
                    script.url, None, script.steps or [], values, headless=True, rows=rows,
                    downloads_dir=dl_dir, uploads=up_map, progress=_live,
                    checkpoint_index=script.checkpoint_index, branch_session=sess,
                    ai_scope=("all" if job.auto_erp_submitted else "marked"),
                ))
            else:
                # A script with no session to share has to take turns, however many workers
                # are configured - see script_slot. One with a shared session does not.
                with erp_priority.queued_run(job.id), \
                        script_slot(script.id, shared_login=ckpt is not None):
                    result = play_steps(
                        script.url, login, script.steps or [], values, headless=True, rows=rows,
                        downloads_dir=dl_dir, uploads=up_map, progress=_live,
                        checkpoint_index=ckpt, session_file=sess_file,
                        cancel=erp_priority.manual_active,
                        ai_scope=("all" if job.auto_erp_submitted else "marked"),
                    )
        except Exception as exc:  # noqa: BLE001
            _fail(f"The ERP entry could not be run: {exc}")
            return
        if not erp_priority.was_preempted(result):
            break
        # Paused for an Entry Browser run: back in line, then the WHOLE entry again from step 0
        # - the half-filled form it was on went with the login the Entry Browser took over.
        logger.info("job %s: ERP run paused for an Entry Browser run - will start again "
                    "from the beginning", job.reference)
        job.gk2_status = "preparing_erp"
        db.commit()
    live_runs.publish(job.id, None, result.get("log") or [], done=True)

    persist_run_outcome(db, job, script, result, operator_id=job.assigned_operator_id)
    db.refresh(job)
    if job.gk2_status == "already_submitted":
        logger.info("job %s: the ERP already has this job - Job Already Exists (%s)", job_id,
                    job.erp_reason)
        return
    if job.status == "failed":
        # persist_run_outcome now folds a run the ERP already had (its own "duplicated"
        # outcome) into this same "failed" status - found live: this used to fall into the
        # "else" success branch below, leaving the job stuck on "AI - ERP Submitted" with no
        # Retry & Proceed button at all, even though nothing was actually (re-)entered. GK2
        # gets the same retry-yourself path every other failure here gets, not a dead end
        # needing GK1/admin.
        job.status = "extracted"
        job.gk2_status = "failed"
        db.commit()
        logger.warning("job %s: GK2 approval failed - %s", job_id, job.erp_reason)
    else:
        job.gk2_status = "submitted"
        if job.ai_submitted_at is None:
            job.ai_submitted_at = datetime.now(timezone.utc)
        db.commit()
        logger.info("job %s: GK2 approved - ERP entry %s", job_id, job.status)


@router.get("/jobs/{job_id}/erp-excel")
def download_job_excel(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """"Download as Excel" - GK1's Final Submit for Approval and GK2's Final Approve &
    Proceed screens both offer this for an Excel-entry job: the same workbook GK2's real
    approval builds (see gk2_approve), available on demand and always rebuilt fresh from the
    job's CURRENT data, so a download after a correction never hands back a stale copy."""
    job = _load_job(db, job_id, scope, user)
    try:
        book = _build_job_excel(db, job)
    except ExcelBuildFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FileResponse(
        book, filename=book.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        # This is rebuilt fresh on every call but always written to the SAME path under the
        # SAME filename (job_excel/{job.id}/{job.reference}.xlsx) - without this, a browser
        # that caches by URL (or a Last-Modified/ETag revalidation that happens to match) can
        # serve back an earlier download instead of ever re-fetching this freshly-built one.
        headers={"Cache-Control": "no-store"},
    )


# ---- the ERP Excel, opened and edited in the app (app/core/erp_excel_edit.py) ----

class ErpExcelSheets(BaseModel):
    sheets: list[dict]


@router.get("/jobs/{job_id}/erp-check")
def erp_rule_check(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """What the ERP would refuse in this job's CURRENT values - the same check that runs
    before the ERP (app/core/erp_rules.py), asked while the operator is still reviewing, so a
    wrong value is fixed on Review instead of stopping the submit. Read-only."""
    from app.core.erp_excel_edit import edited_file
    from app.core.erp_rules import pre_check

    job = _load_job(db, job_id, scope, user)
    grp = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if grp is None or (grp.entry_mode or "fields") != "excel" or job.status != "extracted":
        return {"checked": False, "items": [], "excel_edited": False}
    values, rows = entry_values_and_rows(db, job)
    help_ = pre_check(db, job, values, rows)
    return {"checked": True, "items": (help_ or {}).get("items") or [],
            "excel_edited": edited_file(job.id) is not None}


@router.get("/jobs/{job_id}/erp-excel/sheets")
def open_job_excel(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """The job's ERP workbook as sheets of cell text, for the in-app editor - the saved edited
    copy when there is one, else freshly built from the job's data."""
    from app.core.erp_excel_edit import edited_meta, read_sheets

    job = _load_job(db, job_id, scope, user)
    try:
        book = _build_job_excel(db, job)
    except ExcelBuildFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from app.core.erp_excel_edit import locked_reason

    return {"edited": edited_meta(job.id), "file": book.name, "sheets": read_sheets(book),
            "locked": locked_reason(job, db)}


@router.put("/jobs/{job_id}/erp-excel/sheets")
def save_job_excel(
    job_id: str,
    payload: ErpExcelSheets,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Save the edited workbook. From now on it is the job's ERP Excel - Download as Excel and
    the real ERP import use it - until "Reset to generated"."""
    from app.core.erp_excel_edit import edited_file, edited_meta, locked_reason, save_sheets

    job = _load_job(db, job_id, scope, user)
    if (why := locked_reason(job, db)):
        raise HTTPException(status_code=409, detail=why)
    try:
        base = edited_file(job.id) or _build_job_excel(db, job, ignore_edited=True)
    except ExcelBuildFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    save_sheets(base, payload.sheets, job.id, f"{job.reference or job.id}.xlsx",
                saved_by=(user.full_name or user.email) if user else None)
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                    note="ERP Excel edited and saved in the app - it replaces the generated one"))
    db.commit()
    return {"edited": edited_meta(job.id)}


@router.delete("/jobs/{job_id}/erp-excel/edited")
def reset_job_excel(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Throw the edited copy away - the workbook is built from the job's data again."""
    from app.core.erp_excel_edit import edited_file, locked_reason, reset

    job = _load_job(db, job_id, scope, user)
    if (why := locked_reason(job, db)):
        raise HTTPException(status_code=409, detail=why)
    if edited_file(job.id) is not None:
        reset(job.id)
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                        note="Edited ERP Excel reset - built from the job's data again"))
        db.commit()
    return {"edited": None}


@router.get("/jobs/{job_id}/dump-preview")
def dump_preview(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """What the dump will actually contain, before anything is submitted.

    Until now the workbook was built INSIDE the ERP run and never shown, so a wrong column or
    an empty sheet was only discovered when the ERP rejected the import — after the browser
    had driven thirty steps. This lays the same thing out beforehand.

    It calls the SAME entry_values_and_rows and the SAME sheet plans the run uses, so what is
    shown here is what gets written. A preview computed a second way would eventually differ
    from the file, and would be believed.
    """
    job = _load_job(db, job_id, scope, user)
    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    mode = (group.entry_mode if group else None) or "fields"
    values, rows = entry_values_and_rows(db, job)

    if mode != "excel":
        # No workbook for this template — the fields themselves are what is handed over.
        flat = [{"field": k, "value": v} for k, v in sorted(values.items()) if k]
        return {"mode": mode, "sheets": [], "fields": flat,
                "line_count": max((len(v) for v in rows.values()), default=0),
                "summary": f"{len(flat)} field(s), no workbook — this template submits fields directly."}

    from app.core.excel_entry import _literals, _rows_for_plan, describe, sheet_plans
    from app.models.custom_field import CustomField

    # Where each column's value comes from, so the screen can say so at a glance instead of
    # showing 298 identical-looking cells. Half this workbook is columns nobody mapped, and
    # an unmapped column and a mapped one that came back empty are completely different
    # problems — one is the template, the other is the document.
    origin: dict[str, str] = {}
    for d in (group.documents if group else []) or []:
        for m in d.marks or []:
            origin.setdefault(m.label_name, "document")
    for cf in db.query(CustomField).filter(CustomField.group_id == (group.id if group else "")).all():
        kind = cf.kind or ""
        origin[cf.label_name] = (
            "reference" if kind == "lookup" else "computed" if kind == "ai" else "fixed"
        )

    cfg = (group.excel_config if group else None) or {}
    sheets = []
    for plan in sheet_plans(cfg):
        # EVERY column, in the workbook's own order. _rows_for_plan returns one value per
        # column of the plan, so filtering the headers to the mapped ones while keeping the
        # full row silently shifted every value to a neighbouring header — Supplier_Name
        # showed "0.00" and the supplier's name appeared under Supplier_Country_Code. A
        # preview that lines values up with the wrong labels is worse than none, because it
        # is read and believed. The mapped ones are flagged instead.
        cols = plan["columns"]
        try:
            data = _rows_for_plan(plan, values, rows)
        except Exception:  # noqa: BLE001
            # A preview must never be the thing that breaks the screen. Show the mapping
            # with no data rather than nothing at all, and say so.
            logger.exception("dump preview: could not lay out sheet %s", plan.get("sheet"))
            data = []
        sheets.append({
            "sheet": plan["sheet"] or "Sheet1",
            "scope": plan["scope"],
            "columns": [{"column": c.get("column"), "header": c.get("header"),
                         "field": c.get("field") or "",
                         # Fixed text or a formula the config supplies, rather than anything
                         # read off a document — worth telling apart on screen.
                         "literal": _literals(c) is not None,
                         # document | reference | computed | fixed | none
                         "source": (origin.get((c.get("field") or "").strip())
                                    or ("fixed" if _literals(c) is not None else "none"))}
                        for c in cols],
            "rows": [[("" if v is None else str(v)) for v in r] for r in data[:200]],
            "row_count": len(data),
        })
    return {"mode": "excel", "sheets": sheets, "fields": [],
            "line_count": max((len(v) for v in rows.values()), default=0),
            "summary": describe(cfg)}


@router.get("/jobs/{job_id}/history", response_model=list[JobEventOut])
def job_history(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[JobEventOut]:
    """Everything that has happened to this job, oldest first.

    Behind the Last updated column: an operator can see a job is on ERP Entry, but not when it
    arrived or how long it has been sitting there - which is what they actually need in order
    to chase it.
    """
    job = _load_job(db, job_id, scope, user)
    rows = (db.query(JobEvent)
            .filter(JobEvent.job_id == job_id)
            .order_by(JobEvent.created_at.asc())
            .all())
    # How long THIS row's status lasted - until the next row started, or (the most recent row)
    # until right now, so a job currently stuck on one status shows how long it has been there
    # rather than nothing at all.
    now = datetime.now(timezone.utc)
    out = []
    for i, r in enumerate(rows):
        ends_at = rows[i + 1].created_at if i + 1 < len(rows) else now
        duration_minutes = max(0.0, (ends_at - r.created_at).total_seconds() / 60)
        out.append(JobEventOut(
            id=r.id, status=r.status, label=describe_status(r.status),
            external_label=describe_external(r.status, r.note),
            stage=r.stage, note=r.note, at=r.created_at, duration_minutes=duration_minutes,
        ))
    return out


def _one_per_field(fvs: list) -> list:
    """One value per (custom field, line). Two extractions of the same job leave two.

    A job extracted twice gets a second COMPLETE set of values rather than replacing the first,
    and the ERP Entry screen then drew every box twice - twelve inputs per product line for six
    fields, interleaved in no particular order and impossible to fill. One job had 622 values
    where every other job had 311, which is exactly twice.

    Deduplicated on READ rather than deleted, because both copies are somebody's work: whichever
    carries a value wins, so an operator's typing is never the copy that gets dropped. A field
    genuinely marked on two documents (the part code sits on the invoice AND the packing list)
    keeps one entry per document - those are different readings of the same thing, not a repeat.
    """
    best: dict = {}
    order: list = []
    for fv in fvs:
        # set_index belongs in the key: with three invoices on the job, (set 1, line 3) and
        # (set 2, line 3) are two different products, and without it the second was being
        # dropped as a duplicate of the first.
        key = (fv.custom_field_id, fv.mark_id, fv.template_document_id,
               fv.set_index, fv.row_index)
        if fv.custom_field_id is None:
            # not a custom field - keep every one, the document tells them apart
            order.append(fv)
            continue
        prev = best.get(key)
        if prev is None:
            best[key] = fv
            order.append(fv)
            continue
        filled = (fv.corrected_value or fv.value or fv.extracted_value or "").strip()
        had = (prev.corrected_value or prev.value or prev.extracted_value or "").strip()
        if filled and not had:
            order[order.index(prev)] = fv
            best[key] = fv
    return order


def _manual_entry_slots(db: Session, job: Job, group: TemplateGroup) -> dict[str, "TemplateDocument"]:
    """{JobDocument.id: its TemplateDocument} for every document on this job that has NO file and
    whose template lets it be entered by hand (TemplateDocument.manual_entry_when_missing).

    Only when NONE of that document's slots holds a file: the moment an Air Waybill is uploaded
    there is a real document to read, and no empty hand-entry tab beside it.
    """
    out: dict[str, TemplateDocument] = {}
    jds = db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
    for tdoc in group.documents:
        if not getattr(tdoc, "manual_entry_when_missing", False):
            continue
        mine = sorted((d for d in jds if d.template_document_id == tdoc.id), key=lambda d: d.file_index)
        if mine and not any(d.file_path for d in mine):
            out[mine[0].id] = tdoc
    return out


def _ensure_manual_entry_fields(db: Session, job: Job, group: TemplateGroup) -> int:
    """Give a hand-entered document (see _manual_entry_slots) an empty box for every one of its
    job-level marks. Returns how many were created; never touches a box that already exists, so
    whatever the operator has typed stays. Does not commit.

    Without this a November 5 job with no Air Waybill had no HAWB Number, Airline or Flight
    box anywhere - marks only ever became fields by being READ off a file. A table column
    (is_multi_value) is skipped: its rows come from a document, and there is none.
    """
    created = 0
    for jd_id, tdoc in _manual_entry_slots(db, job, group).items():
        have = {
            mid for (mid,) in db.query(JobFieldValue.mark_id)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id == jd_id,
                    JobFieldValue.mark_id.isnot(None)).all()
        }
        for mark in tdoc.marks:
            if mark.id in have or getattr(mark, "is_multi_value", False):
                continue
            db.add(JobFieldValue(
                tenant_id=job.tenant_id, job_id=job.id, mark_id=mark.id,
                template_document_id=tdoc.id, job_document_id=jd_id,
                label_name=mark.label_name, extracted_value="",
            ))
            created += 1
    if created:
        db.flush()
        logger.info("job %s: created %d empty hand-entry field(s)", job.id, created)
    return created


def _erp_excel_edited_meta(job_id: str) -> dict | None:
    from app.core.erp_excel_edit import edited_meta

    return edited_meta(job_id)


def _build_detail(db: Session, job: Job) -> JobDetailOut:
    group = db.get(TemplateGroup, job.group_id)
    tdoc_by_id = {d.id: d for d in group.documents}
    job_docs = db.query(JobDocument).filter(JobDocument.job_id == job.id).all()
    _tdoc_order = {d.id: i for i, d in enumerate(group.documents)}
    manual_slots = _manual_entry_slots(db, job, group)

    documents = [
        JobDocumentOut(
            id=jd.id,
            template_document_id=jd.template_document_id,
            name=tdoc_by_id[jd.template_document_id].name if jd.template_document_id in tdoc_by_id else "?",
            doc_type=tdoc_by_id[jd.template_document_id].doc_type if jd.template_document_id in tdoc_by_id else "",
            is_uploaded=jd.file_path is not None,
            manual_entry=jd.id in manual_slots,
            page_count=jd.page_count,
            file_index=jd.file_index,
            set_index=jd.set_index,
            original_name=jd.original_name,
            source_kind=getattr(jd, "source_kind", None) or "pdf",
            sheet_name=jd.sheet_name,
            extracted_json=jd.extracted_json,
            approved=jd.approved,
            gk2_approved=jd.gk2_approved,
            is_required=(tdoc_by_id[jd.template_document_id].is_required
                        if jd.template_document_id in tdoc_by_id else True),
            # Every path that changes a document's content clears extracted_json (removing a
            # page, merging one in, a reupload), and a document added to an already-extracted
            # job has none yet either - both mean "nothing has read this as it now stands".
            # Only on a job that HAS been read at least once: in draft NOTHING has been read,
            # so flagging every document would say nothing.
            needs_reextraction=(
                job.status not in ("draft", "extracting")
                and jd.file_path is not None
                and jd.extracted_json is None
                # An Excel sheet is read straight from its cells and never stores a page-style
                # reading, so this test would call every sheet "changed" - it is not.
                and getattr(jd, "source_kind", "pdf") != "excel"
            ),
            updated_at=jd.updated_at,
        )
        # The TEMPLATE's own order, which is deliberately most-authoritative-first — Bill of
        # lading, Invoice, Packing List, Freight Certificate. Sorting by template_document_id
        # ordered them by UUID, so the tabs came out in an order that meant nothing and did
        # not match how anyone works through a shipment.
        for jd in sorted(
            job_docs,
            key=lambda d: (_tdoc_order.get(d.template_document_id, 999), d.file_index),
        )
    ]

    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    fvs = _one_per_field(fvs)
    # The job screen lays a product line out in the order these arrive, and that query has no
    # ORDER BY - so the order was the database's physical one, which in Postgres MOVES A ROW TO
    # THE END when it is updated. Any write to one value therefore re-shuffled that one line's
    # boxes while every other line kept its layout: on JOB-579625 the crate lines' three
    # filled-in fields (origin, unit, description) sat at the bottom of Product 5 and in their
    # normal places on Product 4, and an operator's own correction moves a box the same way.
    # Creation order is the order extraction wrote them - the template's own field order, with
    # the computed fields after - and only a re-extraction changes it.
    # Sorted AFTER _one_per_field, never before: that function's "first one seen wins" decides
    # which of two copies of a value is kept, and re-ordering its input could change the answer.
    fvs.sort(key=lambda fv: (fv.created_at, fv.id))
    from app.models.custom_field import CustomField as _CF

    ask_ids = {
        m.id for m in db.query(FieldMark)
        .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
        .filter(TemplateDocument.group_id == group.id, FieldMark.ask_operator.is_(True)).all()
    }
    ask_ids |= {
        c.id for c in db.query(_CF).filter(_CF.group_id == group.id, _CF.ask_operator.is_(True)).all()
    }
    # Fields that answer themselves — from the customer's reference sheet, or by joining other
    # fields this job already has — rather than needing anyone to type or confirm anything. The
    # submit gate lets these through on their own value; every other asked field wants a typed
    # confirmation. Sent to the screen so it applies the same rule — see
    # JobFieldValueOut.self_filled. Also drives which per-row fields show on the per-document
    # Product Detail card (see lookedUpByRow on the frontend) rather than nowhere at all.
    self_fill_ids = {
        c.id for c in db.query(_CF).filter(
            _CF.group_id == group.id, _CF.kind.in_(("lookup", "composite"))).all()
    }
    # A computed field has no mark and no document of its own, so the screens had nowhere to
    # put it and showed it nowhere at all. These say which documents it was told to read and
    # what produced the value, so it can be shown against the documents it came from.
    cf_rows = db.query(_CF).filter(_CF.group_id == group.id).all()
    # No real waybill on this job (none uploaded, or only the page drawn from the pre-alert):
    # the waybill's fields are optional, not mandatory - see app/core/waybill_fields.py.
    from app.core.waybill_fields import optional_on_this_job
    waybill_optional = optional_on_this_job(db, job, group, cf_rows)
    cf_sources = {c.id: list(c.source_document_ids or []) for c in cf_rows}
    cf_origin = {
        c.id: ("reference" if c.kind == "lookup"
               else "computed" if c.kind in ("ai", "composite") else "fixed")
        for c in cf_rows
    }
    # Picker-pairing config, denormalized onto every value of the field it's set on - see
    # CustomField.paired_custom_field_id's own docstring.
    cf_paired = {c.id: c.paired_custom_field_id for c in cf_rows}
    cf_picker_heading = {c.id: c.picker_heading for c in cf_rows}
    cf_sync_ids = {c.id: list(c.sync_field_ids or []) or None for c in cf_rows}
    # id -> the guidance the Super Admin wrote for the operator
    hints: dict[str, str] = {}
    for m in db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id).filter(
        TemplateDocument.group_id == group.id, FieldMark.ask_operator_hint.isnot(None)
    ).all():
        hints[m.id] = m.ask_operator_hint
    for c in db.query(_CF).filter(_CF.group_id == group.id, _CF.ask_operator_hint.isnot(None)).all():
        hints[c.id] = c.ask_operator_hint
    # Of the asked fields, which ones actually block Submit Entry.
    required_ids = {
        m.id for m in db.query(FieldMark)
        .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
        .filter(
            TemplateDocument.group_id == group.id,
            FieldMark.ask_operator.is_(True),
            FieldMark.ask_operator_required.is_(True),
        ).all()
    } | {
        c.id for c in db.query(_CF).filter(
            _CF.group_id == group.id,
            _CF.ask_operator.is_(True),
            _CF.ask_operator_required.is_(True),
        ).all()
    }
    # The mark/custom field's OWN ask_operator_required column, independent of ask_operator -
    # see JobFieldValueOut.mandatory's own docstring for why this has to be a separate set
    # from required_ids above, not the same query with the ask_operator filter dropped later.
    raw_required_ids = {
        m.id for m in db.query(FieldMark)
        .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
        .filter(TemplateDocument.group_id == group.id, FieldMark.ask_operator_required.is_(True)).all()
    } | {
        c.id for c in db.query(_CF).filter(
            _CF.group_id == group.id, _CF.ask_operator_required.is_(True)).all()
    }
    # Where each mark sits on its own page, straight off FieldMark - lets the frontend
    # highlight/scroll to the exact spot on the document preview when a field is focused.
    mark_pos: dict[str, tuple[int, float, float, float, float]] = {
        m.id: (m.page_number, m.x, m.y, m.width, m.height)
        for tdoc in group.documents for m in tdoc.marks
    }
    mark_standalone: dict[str, bool] = {
        m.id: m.standalone_multi_value for tdoc in group.documents for m in tdoc.marks
    }
    mark_group_heading: dict[str, str | None] = {
        m.id: m.standalone_group_heading for tdoc in group.documents for m in tdoc.marks
    }
    mark_display_label: dict[str, str | None] = {
        m.id: m.display_label for tdoc in group.documents for m in tdoc.marks
    }
    mark_validation_pattern: dict[str, str | None] = {
        m.id: m.validation_pattern for tdoc in group.documents for m in tdoc.marks
    }
    mark_validation_uppercase: dict[str, bool] = {
        m.id: m.validation_uppercase for tdoc in group.documents for m in tdoc.marks
    }
    mark_validation_message: dict[str, str | None] = {
        m.id: m.validation_message for tdoc in group.documents for m in tdoc.marks
    }
    mark_full_width: dict[str, bool] = {
        m.id: m.full_width for tdoc in group.documents for m in tdoc.marks
    }
    mark_quarter_width: dict[str, bool] = {
        m.id: m.quarter_width for tdoc in group.documents for m in tdoc.marks
    }
    mark_third_width: dict[str, bool] = {
        m.id: m.third_width for tdoc in group.documents for m in tdoc.marks
    }
    mark_show_if: dict[str, dict] = {
        m.id: m.show_if for tdoc in group.documents for m in tdoc.marks if getattr(m, "show_if", None)
    }
    mark_multiline: dict[str, bool] = {
        m.id: m.multiline for tdoc in group.documents for m in tdoc.marks
    }
    mark_date_picker: dict[str, bool] = {
        m.id: m.date_picker for tdoc in group.documents for m in tdoc.marks
    }
    mark_date_format: dict[str, str | None] = {
        m.id: m.date_format for tdoc in group.documents for m in tdoc.marks
    }
    mark_field_order: dict[str, int | None] = {
        m.id: m.field_order for tdoc in group.documents for m in tdoc.marks
    }
    # A lookup field keyed on a standalone mark's own label (container_type, say) belongs on
    # THAT mark's own card (Container Detail), not the product line-item cards - same
    # screen-placement rule an AI field ticked multi_value_from_document already gets,
    # derived here instead of a second column since lookup_key_label already says which mark
    # this field is really keyed on.
    standalone_labels = _standalone_mark_labels(group)
    cf_standalone = {
        c.id: c.multi_value_from_document
        or (c.kind == "lookup" and (c.lookup_key_label or "").strip() in standalone_labels)
        for c in cf_rows
    }
    cf_hidden = {c.id: c.hidden_from_capture for c in cf_rows}
    # A "Manual Entry" field's own closed dropdown choices and which document tab it is
    # grouped under - see CustomField.fixed_options/display_document_id's own docstrings.
    cf_fixed_options = {c.id: list(c.fixed_options) if c.fixed_options else None for c in cf_rows}
    cf_dropdown_style = {c.id: c.dropdown_style for c in cf_rows}
    # ...and a document field's own (FieldMark.fixed_options) - same two values, same meaning.
    mark_fixed_options = {
        m.id: list(m.fixed_options) for tdoc in group.documents for m in tdoc.marks if m.fixed_options
    }
    mark_dropdown_style = {
        m.id: m.dropdown_style for tdoc in group.documents for m in tdoc.marks if m.fixed_options
    }
    cf_validation_pattern = {c.id: c.validation_pattern for c in cf_rows}
    cf_validation_uppercase = {c.id: c.validation_uppercase for c in cf_rows}
    cf_validation_message = {c.id: c.validation_message for c in cf_rows}
    cf_display_document_id = {c.id: c.display_document_id for c in cf_rows}
    cf_group_heading = {c.id: c.standalone_group_heading for c in cf_rows}
    cf_display_label = {c.id: c.display_label for c in cf_rows}
    cf_full_width = {c.id: c.full_width for c in cf_rows}
    cf_quarter_width = {c.id: c.quarter_width for c in cf_rows}
    cf_third_width = {c.id: c.third_width for c in cf_rows}
    cf_show_if = {c.id: c.show_if for c in cf_rows if getattr(c, "show_if", None)}
    cf_multiline = {c.id: c.multiline for c in cf_rows}
    cf_date_picker = {c.id: c.date_picker for c in cf_rows}
    cf_date_format = {c.id: c.date_format for c in cf_rows}
    cf_field_order = {c.id: c.field_order for c in cf_rows}
    # A hardcoded, job-level custom field added to the template AFTER this job already existed
    # has no JobFieldValue row here - nothing ever creates one until the job is re-extracted.
    # Found live: "ERP Consignee Name" (added mid-session, ask_operator_required=True) never
    # showed up at all on any job extracted before it existed, mandatory or not. Its value is a
    # pure constant (cf.hardcoded_value), never a document reading, so backfilling it here needs
    # no OCR/LLM run and risks nothing (there is no existing value to overwrite).
    existing_job_level_cf_ids = {
        fv.custom_field_id for fv in fvs if fv.custom_field_id and fv.row_index is None
    }
    backfilled = False
    for cf in cf_rows:
        if cf.kind == "hardcoded" and not cf.per_row and cf.id not in existing_job_level_cf_ids:
            new_fv = JobFieldValue(
                tenant_id=job.tenant_id,
                job_id=job.id,
                custom_field_id=cf.id,
                label_name=cf.label_name,
                extracted_value=cf.hardcoded_value or "",
            )
            db.add(new_fv)
            fvs.append(new_fv)
            backfilled = True
    if backfilled:
        db.commit()
    # "Part Code" / "Description" beside a looked-up CTH - WHICH key of the customer's sheet
    # actually produced it. An operator checking a code needs that: matched on the part number
    # it is the precise answer, matched only on wording it is worth a second look, and on these
    # invoices the part code is often blank so wording was the only thing that could have
    # matched at all.
    #
    # Recomputed here rather than stored on the row: it then shows on every job already
    # extracted before this existed, with no migration and nothing to backfill. The honesty
    # guard is that it is only reported when it REPRODUCES the exact value on screen - a code
    # the operator typed themselves, or one that came from the learned-reference tier rather
    # than the sheet, says nothing at all instead of claiming a source it did not come from.
    #
    # cached_mapping, never load_master: this is a request handler, and parsing a not-yet-
    # parsed workbook inline would hang it - see load_master's own docstring.
    from app.core.reference_cache import reference_key, reference_map_for

    lookup_source_by_fv: dict[str, str] = {}
    from app.core.erp_rules import master_by_label

    erp_master_by_label = master_by_label(group)
    # Only the PICKER PRIMARIES - the fields with a paired candidate, i.e. "Dump CTH Number".
    # lookup_source has exactly one reader in the whole product: the line under that box in the
    # picker ("matched on Part Code"). It is not stored, not read by the manager app, and left
    # None by every other endpoint that builds a JobFieldValueOut.
    #
    # Without this filter the sheet was searched for EVERY per-row lookup field - on Sea import
    # that is "CTH" and "ContainerTypeCode" as well as the dump - and the answer for those two
    # was computed, serialized, and never looked at by anything. Three times the work for one
    # field's worth of information. On JOB-FC08FF (144 lines, a 32,248-row master) that is 288
    # searches of the customer's sheet, per page load, thrown away.
    per_row_lookup_cfs = [
        c for c in cf_rows
        if (c.kind or "") == "lookup" and c.per_row
        and not getattr(c, "skip_material_master", False)
        and c.paired_custom_field_id
    ]
    if per_row_lookup_cfs:
        from app.core.material_master import (
            CTH_SOURCE_REFERENCE, cached_mapping, cached_mapping_stamp, lookup_accel_for,
            lookup_cth_with_source, material_from,
        )

        line_text: dict[tuple[int, int], dict[str, str]] = {}
        for fv in fvs:
            if fv.row_index is None:
                continue
            line_text.setdefault((fv.set_index or 1, fv.row_index), {})[fv.label_name] = (
                fv.corrected_value or fv.extracted_value or ""
            ).strip()
        by_cf: dict[str, list] = {}
        for fv in fvs:
            if fv.custom_field_id and fv.row_index is not None:
                by_cf.setdefault(fv.custom_field_id, []).append(fv)
        # Product Master On: a plain CTH box may have been filled from the Product Master, so its
        # badge checks that list too (app/core/product_switch.py).
        pm_on_idx = None
        try:
            from app.core import product_master as _pm
            from app.core.product_switch import plain_cth_field as _plain_cth
            from app.models.product_master import MODE_ON as _PM_ON

            if (any(_plain_cth(c) for c in per_row_lookup_cfs)
                    and _pm.mode_for(db, job.tenant_id, group.id) == _PM_ON):
                from app.core import product_lookup as _pl

                pm_on_idx = _pl._index(db, job.tenant_id, "", group.id)
        except Exception:  # noqa: BLE001 - only a badge
            logger.exception("product master on: badge index for job %s", job.id)
        for c in per_row_lookup_cfs:
            rows_for_cf = by_cf.get(c.id)
            if not rows_for_cf:
                continue
            match_columns = getattr(c, "lookup_match_columns", None)
            return_column = getattr(c, "lookup_return_column", None)
            master = cached_mapping(group.id, match_columns=match_columns, return_column=return_column)
            if not master:
                continue
            # Replaces lookup_cth_with_source's three O(master size) scans with O(1) lookups,
            # shared across every row of this field and every later poll of this same job until
            # the sheet changes - see LookupAccel's own docstring for why this exists; found
            # live (2026-11-04) stalling the whole worker process on a dense job.
            accel = lookup_accel_for(
                group.id,
                cached_mapping_stamp(group.id, match_columns=match_columns, return_column=return_column),
                master,
            )
            key_label = (getattr(c, "lookup_key_label", None) or "").strip()
            # One query for the whole field, not one per line.
            ref_map = reference_map_for(db, c.id)
            for fv in rows_for_cf:
                shown = (fv.corrected_value or fv.extracted_value or "").strip()
                if not shown:
                    continue
                texts = line_text.get((fv.set_index or 1, fv.row_index), {})
                desc = texts.get("product_description", "")
                code = (texts.get(key_label, "") if key_label else "") or texts.get(
                    "item_material_code", ""
                )
                material = material_from(code, desc)
                found, source = lookup_cth_with_source(
                    material, master, description=desc, accel=accel,
                )
                if source and found and found == shown:
                    lookup_source_by_fv[fv.id] = source
                    continue
                if pm_on_idx is not None and pm_on_idx.master and _plain_cth(c):
                    found, source = lookup_cth_with_source(
                        material, pm_on_idx.master, description=desc, accel=pm_on_idx.accel,
                    )
                    if source and found and found == shown:
                        lookup_source_by_fv[fv.id] = source
                        continue
                # The sheet did not produce what is on screen. Before leaving the box with no
                # explanation at all, ask the tier that extraction asks second: what an
                # operator typed for this same part once before. Same two attempts, in the same
                # order, as the extraction that filled it - [material, desc] then [material]
                # alone - so this reports what actually happened rather than a guess at it.
                if ref_map:
                    for match_values in ([material, desc], [material]):
                        key = reference_key(match_values)
                        if any(key) and ref_map.get(key) == shown:
                            lookup_source_by_fv[fv.id] = CTH_SOURCE_REFERENCE
                            break

    # A field the Excel only needs on some lines (its column's `required_if`, e.g. DBK Sr No only
    # where the line's Scheme Code is 19) is mandatory on exactly those lines - it follows the
    # deciding field as the operator changes it, since the screen reloads after every save.
    required_if: dict[str, dict] = {}
    for _plan in ((group.excel_config or {}).get("sheets") or []):
        for _col in _plan.get("columns") or []:
            _cond = _col.get("required_if")
            if isinstance(_cond, dict) and _col.get("field") and _cond.get("field"):
                required_if[str(_col["field"]).split("@@")[0]] = _cond
    _value_at = {
        (f.label_name, f.row_index, f.set_index): ((f.corrected_value if f.corrected_value is not None
                                                     else f.extracted_value) or "").strip().upper()
        for f in fvs
    } if required_if else {}

    def _required_here(fv) -> bool | None:
        cond = required_if.get(fv.label_name)
        if cond is None:
            return None
        have = _value_at.get((cond["field"], fv.row_index, fv.set_index), "")
        return have in {str(x).strip().upper() for x in (cond.get("in") or [])}

    # A field shown only when another field holds one of the listed values (its `show_if` - e.g.
    # the DBK fields and Marks & Nos only for Scheme Code 19 / 21 / RD). Hidden = not mandatory;
    # the screen hides it and the Excel leaves it blank. See app/core/show_if.py.
    from app.core.show_if import met as _show_met

    _vals_by_label: dict[str, list] = {}
    if mark_show_if or cf_show_if:
        for f in fvs:
            _vals_by_label.setdefault(f.label_name, []).append(
                (f.row_index, f.set_index, f.job_document_id,
                 (f.corrected_value if f.corrected_value is not None else f.extracted_value) or ""))

    def _shown(fv) -> bool:
        cond = mark_show_if.get(fv.mark_id) or cf_show_if.get(fv.custom_field_id)
        if not cond:
            return True
        seen = _vals_by_label.get(cond["field"], [])
        if fv.row_index is not None:
            line = [(d, v) for r, st, d, v in seen
                    if r == fv.row_index and (st or 1) == (fv.set_index or 1)]
            # Its OWN invoice's deciding value first: two invoices can both be set 1 / line 1
            # (JOB-00A886), and the other invoice's 03 must not keep this one's DEEC showing.
            own = [v for d, v in line if fv.job_document_id and d == fv.job_document_id]
            seen = own or [v for _d, v in line]
        else:
            seen = [v for _r, _st, _d, v in seen]
        return _show_met(cond, seen)

    field_values = []
    for fv in fvs:
        mp = mark_pos.get(fv.mark_id)
        # Shown wrapped to the SAME width the ERP will actually receive (see
        # entry_values_and_rows's identical wrapping) - an operator checking an address
        # against the source document should see it the way it is really going to be
        # submitted, not an unwrapped copy that only gets wrapped later at submission time.
        if "address" in fv.label_name.lower():
            ev = _wrap_address_lines(fv.extracted_value) if fv.extracted_value is not None else None
            cv = _wrap_address_lines(fv.corrected_value) if fv.corrected_value is not None else None
            val = cv if fv.corrected_value is not None else ev
        else:
            ev, cv, val = fv.extracted_value, fv.corrected_value, fv.value
        field_values.append(
            JobFieldValueOut(
                id=fv.id,
                custom_field_id=fv.custom_field_id,
                mark_id=fv.mark_id,
                template_document_id=fv.template_document_id,
                document_name=(
                    "✨ Custom"
                    if fv.custom_field_id
                    else (tdoc_by_id[fv.template_document_id].name if fv.template_document_id in tdoc_by_id else "?")
                ),
                label_name=fv.label_name,
                extracted_value=ev,
                corrected_value=cv,
                value=val,
                is_custom=bool(fv.custom_field_id),
                ask_operator=(fv.mark_id in ask_ids) or (fv.custom_field_id in ask_ids),
                ask_operator_required=((fv.mark_id in required_ids) or (fv.custom_field_id in required_ids))
                and not ((fv.mark_id or fv.custom_field_id) in waybill_optional),
                # Nothing on a hand-entered document (no file - see _manual_entry_slots) is
                # mandatory: the operator fills what they have. Nor is the waybill's data on a
                # job with no real waybill (app/core/waybill_fields.py).
                mandatory=(
                    _required_here(fv) if _required_here(fv) is not None
                    else ((fv.mark_id in raw_required_ids) or (fv.custom_field_id in raw_required_ids))
                ) and fv.job_document_id not in manual_slots and _shown(fv)
                and not ((fv.mark_id or fv.custom_field_id) in waybill_optional),
                show_if=mark_show_if.get(fv.mark_id) or cf_show_if.get(fv.custom_field_id),
                ask_operator_hint=hints.get(fv.mark_id) or hints.get(fv.custom_field_id),
                self_filled=fv.custom_field_id in self_fill_ids,
                job_document_id=fv.job_document_id,
                set_index=fv.set_index,
                # An AI field with nothing chosen reads EVERY document — the same fallback the
                # extraction takes — so send the full list rather than an empty one the screen
                # would have to interpret.
                source_document_ids=(
                    (cf_sources.get(fv.custom_field_id) or [d.id for d in group.documents])
                    if fv.custom_field_id else []
                ),
                origin=cf_origin.get(fv.custom_field_id, "document"),
                row_index=fv.row_index,
                mark_page=mp[0] if mp else None,
                mark_x=mp[1] if mp else None,
                mark_y=mp[2] if mp else None,
                mark_width=mp[3] if mp else None,
                mark_height=mp[4] if mp else None,
                found_page=fv.found_page,
                found_x=fv.found_x,
                found_y=fv.found_y,
                found_width=fv.found_width,
                found_height=fv.found_height,
                paired_custom_field_id=cf_paired.get(fv.custom_field_id),
                picker_heading=cf_picker_heading.get(fv.custom_field_id),
                sync_field_ids=cf_sync_ids.get(fv.custom_field_id),
                standalone_multi_value=(
                    mark_standalone.get(fv.mark_id, False)
                    or cf_standalone.get(fv.custom_field_id, False)
                ),
                standalone_group_heading=(
                    mark_group_heading.get(fv.mark_id) or cf_group_heading.get(fv.custom_field_id)
                ),
                display_label=(
                    mark_display_label.get(fv.mark_id) or cf_display_label.get(fv.custom_field_id)
                ),
                validation_pattern=(
                    mark_validation_pattern.get(fv.mark_id) or cf_validation_pattern.get(fv.custom_field_id)
                ),
                validation_uppercase=(
                    mark_validation_uppercase.get(fv.mark_id, False)
                    or cf_validation_uppercase.get(fv.custom_field_id, False)
                ),
                validation_message=(
                    mark_validation_message.get(fv.mark_id) or cf_validation_message.get(fv.custom_field_id)
                ),
                hidden_from_capture=cf_hidden.get(fv.custom_field_id, False),
                fixed_options=(cf_fixed_options.get(fv.custom_field_id)
                               or mark_fixed_options.get(fv.mark_id)),
                dropdown_style=(cf_dropdown_style.get(fv.custom_field_id)
                                or mark_dropdown_style.get(fv.mark_id)),
                display_document_id=cf_display_document_id.get(fv.custom_field_id),
                lookup_source=lookup_source_by_fv.get(fv.id),
                erp_master=erp_master_by_label.get(fv.label_name),
                value_source=fv.value_source,
                source_note=fv.source_note,
                full_width=(
                    mark_full_width.get(fv.mark_id, False)
                    or cf_full_width.get(fv.custom_field_id, False)
                ),
                quarter_width=(
                    mark_quarter_width.get(fv.mark_id, False)
                    or cf_quarter_width.get(fv.custom_field_id, False)
                ),
                third_width=(
                    mark_third_width.get(fv.mark_id, False)
                    or cf_third_width.get(fv.custom_field_id, False)
                ),
                multiline=(
                    mark_multiline.get(fv.mark_id, False)
                    or cf_multiline.get(fv.custom_field_id, False)
                ),
                date_picker=(
                    mark_date_picker.get(fv.mark_id, False)
                    or cf_date_picker.get(fv.custom_field_id, False)
                ),
                date_format=(
                    mark_date_format.get(fv.mark_id)
                    or cf_date_format.get(fv.custom_field_id)
                ),
                # Not `or` - field_order=0 is a real, meaningful value ("first"), and 0 is
                # falsy, so `0 or cf_value` would wrongly fall through to the custom-field side
                # even when the mark's own 0 is the one that should win.
                field_order=(
                    mark_field_order.get(fv.mark_id)
                    if mark_field_order.get(fv.mark_id) is not None
                    else cf_field_order.get(fv.custom_field_id)
                ),
            )
        )

    doc_name_by_mark: dict[str, str] = {}
    for tdoc in group.documents:
        for mark in tdoc.marks:
            doc_name_by_mark[mark.id] = tdoc.name

    links = db.query(CrossDocLink).filter(CrossDocLink.group_id == group.id).all()
    findings = _verification_findings(db, job, links)
    # Only worth labelling the sets when there is more than one; a single-invoice job reads
    # exactly as it always did.
    many = len({f["set_index"] for f in findings}) > 1
    # A link's source label/document: a mark's are read off FieldMark/doc_name_by_mark as
    # before; a custom field has a label but no single document (it can read several, or all
    # of them) - "Custom Field" says plainly where the value actually came from rather than
    # a document name that would be a guess.
    custom_field_ids = {link.source_custom_field_id for link in links if link.source_mark_id is None}
    custom_field_labels: dict[str, str] = {}
    if custom_field_ids:
        from app.models.custom_field import CustomField

        custom_field_labels = {
            c.id: c.label_name
            for c in db.query(CustomField).filter(CustomField.id.in_(custom_field_ids)).all()
        }
    verifications: list[VerificationRow] = []
    for f in findings:
        link = f["link"]
        tag = f" — invoice {f['set_index']}" if many else ""
        if link.source_mark_id is not None:
            src_mark = db.get(FieldMark, link.source_mark_id)
            src_label = src_mark.label_name if src_mark else "?"
            src_doc = doc_name_by_mark.get(link.source_mark_id, "?")
        else:
            src_label = custom_field_labels.get(link.source_custom_field_id, "?")
            src_doc = "Custom Field"
        verifications.append(
            VerificationRow(
                link_id=f["id"],
                field_label=src_label + tag,
                source_document=src_doc,
                source_value=f["source_value"],
                target_document=doc_name_by_mark.get(link.target_mark_id, "?"),
                target_value=f["target_value"],
                status=f["status"],
                accepted=f["accepted"],
            )
        )
    for f in _self_verifying_findings(db, job):
        cf = f["custom_field"]
        verifications.append(
            VerificationRow(
                link_id=f["id"],
                field_label=cf.label_name,
                source_document="Custom Field",
                source_value=f["value"],
                # No single other document to name - this field's own prompt already read
                # several documents and reconciled them itself (see _self_verifying_findings).
                target_document="",
                target_value=None,
                status=f["status"],
                accepted=f["accepted"],
            )
        )

    # Passes when nothing genuinely disagrees. A "missing" row is informational — the value is
    # absent on the other document, not in conflict with it — so it does not withhold the pass.
    # MONEY_CHECKS: the invoice's own arithmetic (app/core/money_checks.py) - a row only when a
    # check FAILS, accepted the same way as any other flagged row. [] when the switch is off.
    from app.core import money_checks

    for f in money_checks.findings(db, job):
        verifications.append(
            VerificationRow(
                link_id=f["id"],
                field_label=f["label"],
                source_document="Invoice",
                source_value=f["source_value"],
                target_document="Invoice",
                target_value=f["target_value"],
                status=f["status"],
                accepted=f["accepted"],
            )
        )

    all_passed = len(verifications) > 0 and all(
        v.status not in BLOCKING_VERIFICATION_STATUSES or v.accepted for v in verifications
    )
    job_stage = _job_stage(db, job)
    outer_status = _outer_status(db, job, stage=job_stage)
    from app.core import erp_resubmit as _resubmit

    return JobDetailOut(
        erp_resubmit_job_no=(_resubmit.erp_job_no(job) or None) if not _resubmit.running(job)
        and _resubmit.can_resubmit(db, job) else None,
        docket_letterhead=getattr(db.get(Tenant, job.tenant_id), "docket_letterhead", None)
        if group.docket_format else None,
        has_bond_profile=bond_documents.has_profile(
            db, job.tenant_id, bond_documents.consignee_from_values(fvs)),
        id=job.id,
        tenant_id=job.tenant_id,
        group_id=job.group_id,
        group_name=group.name,
        reference=job.reference,
        status=job.status,
        stage=job_stage,
        outer_status=outer_status,
        missing_documents=(_missing_mandatory_documents(db, job)
                          if outer_status == "Missing Documents" else None),
        attachment_notes=job.attachment_notes,
        erp_excel_edited=_erp_excel_edited_meta(job.id),
        mode=_shipment_mode(db, job),
        docket_format=group.docket_format,
        assigned_operator_id=job.assigned_operator_id,
        operator_name=_operator_name(db, job),
        excel_entry=(group.entry_mode or "fields") == "excel",
        gk2_status=job.gk2_status,
        gk2_skipped=job.gk2_skipped,
        auto_erp_submitted=job.auto_erp_submitted,
        auto_erp_note=job.auto_erp_note,
        customs_tariff_on=bool(getattr(group, "use_customs_tariff", False)),
        # Predictive, unlike gk2_skipped (only ever set AFTER GK1 has already submitted) - lets
        # GK1's own screen say up front where Final Submit is actually headed, before they press
        # it. See Tenant.gk2_required_by_mode / _gk2_required_for_job.
        gk2_required=_gk2_required_for_job(db, job),
        validation_approved=job.validation_approved,
        gk2_validation_approved=job.gk2_validation_approved,
        irn_documents_done=job.irn_documents_done,
        irn_approval_requested=job.irn_approval_requested,
        needs_reextraction=job.needs_reextraction,
        duplicate_of_job_id=job.duplicate_of_job_id,
        duplicate_of_reference=_duplicate_of_reference(db, job),
        eta_date=job.eta_date,
        created_at=job.created_at,
        documents=documents,
        field_values=field_values,
        verifications=verifications,
        all_checks_passed=all_passed,
        extracted_keyouted_data=job.extracted_keyouted_data,
        # The stored record of the last ERP run. Returned on every read, not only on the
        # response to Submit — otherwise a reload loses the rejected field and the operator
        # has nothing to correct.
        erp_status=job.erp_status,
        erp_reason=job.erp_reason,
        erp_diagnosis=job.erp_diagnosis,
        erp_help=job.erp_help,
        erp_final_url=job.erp_final_url,
        erp_failed_field=job.erp_failed_field,
        erp_failed_value=job.erp_failed_value,
        erp_log=job.erp_log,
        erp_captured=job.erp_captured,
        category=_job_category(job),
        erp_verified_at=job.erp_verified_at,
        erp_verified_by_name=_verified_by_name(db, job),
        screen_layouts=_screen_layouts(db, job),
        line_extra_sets=job.line_extra_sets or None,
        **_erp_failure_codes(db, job),
    )


@router.get("/erp-error-codes")
def erp_error_codes(_user: User = Depends(get_current_user)) -> dict:
    """Every ERP error code: number, where the problem is (the hundreds), meaning and what to do -
    the job screen's "All error codes" list."""
    from app.core import failure_codes as fc

    return {"groups": [{"number": n, "label": t} for n, t in sorted(fc.GROUPS.items())],
            "codes": fc.catalogue()}


def _erp_failure_codes(db: Session, job: Job) -> dict:
    """The ERP error code on the job screen (user, 2026-12-07): the code of the run that failed
    NOW (only while the last ERP run failed), and every earlier ERP failure of this job with its
    code - kept after a successful retry, which is when the support desk's own code is gone.
    Coded live by Production Support's rules (app/core/failure_codes.classify), never stored."""
    from app.core import failure_codes as fc
    from app.models.job_failure import JobFailureReport

    out: dict = {"erp_failure_code": None, "erp_failure_number": None, "erp_failure_label": None,
                 "erp_failure_fix": None, "erp_failure_history": []}
    try:
        if (job.erp_status or "") in ("failed", "error", "duplicated", "stopped") and job.status != "completed":
            code = fc.classify(job.erp_reason, job.erp_diagnosis)
            out.update(erp_failure_code=code, erp_failure_number=fc.number(code),
                       erp_failure_label=fc.label(code), erp_failure_fix=fc.fix_text(code))
        for r in (db.query(JobFailureReport).filter(JobFailureReport.job_id == job.id)
                  .order_by(JobFailureReport.created_at.desc()).limit(10).all()):
            code = fc.classify(r.reason)
            out["erp_failure_history"].append({
                "at": r.created_at.isoformat() if r.created_at else None, "code": code, "number": fc.number(code),
                "label": fc.label(code), "reason": (r.reason or "")[:300]})
    except Exception:  # noqa: BLE001 - a label is never worth failing the job screen over
        logger.exception("job %s: could not code its ERP failures", job.id)
    return out


def _screen_layouts(db: Session, job: Job) -> dict | None:
    """Screen Designer layouts for the job's template (None when it has none) - never worth
    failing the job screen over."""
    try:
        from app.api.v1.screen_designer import layouts_for_group

        return layouts_for_group(db, job.group_id) or None
    except Exception:  # noqa: BLE001
        logger.exception("screen layouts could not be read for job %s", job.id)
        return None


@router.get("/jobs/{job_id}", response_model=JobDetailOut)
def get_job(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> JobDetailOut:
    job = _load_job(db, job_id, scope, user)
    # A saved Indian importer whose GSTIN is not in the dump is shown empty - where the
    # template asks for it (TemplateGroup.importer_requires_gstin). Done as the job is opened,
    # so it reaches a job that was already in progress when the rule was switched on. Does
    # nothing, and costs one lookup, on every other template.
    from app.core.importer_gstin import clear_importer_without_gstin

    emptied = clear_importer_without_gstin(db, job)
    if emptied:
        db.commit()
        db.refresh(job)
        logger.info("job %s: %s emptied - the importer has no GSTIN in the dump", job.reference, emptied)
    # A product-line field added to the template after this job was read (the DEEC fields)
    # gets its empty boxes now, so its show_if works here without a re-read.
    if _backfill_new_line_fields(db, job):
        db.commit()
        db.refresh(job)
    return _build_detail(db, job)


@router.get("/jobs/{job_id}/custom-fields/{custom_field_id}/reference-options")
def list_custom_field_reference_options(
    job_id: str,
    custom_field_id: str,
    key: str | None = None,
    country: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """Every row this is_target_value field's reference table carries - e.g. every valid
    Customs House Code, alongside the keys it was uploaded under - so Additional Details (and
    the Bill of Lading tab, for CustomsHouseCode) can offer a dropdown. Narrowed to the ones
    relevant to THIS job rather than always every row in the table: CustomsHouseCode's first
    key is the port of entry, so a Chennai shipment only ever needs to choose between
    Chennai's own codes (Sea vs Air), not Mumbai's or Kolkata's. match_values is returned
    alongside resolved_value so the caller can do that narrowing itself, against whichever of
    this job's OTHER fields it already knows are the relevant keys. Any role that can see the
    job can see this.

    `key`, when given, narrows SERVER-SIDE instead: an exact (normalized) match against
    match_value_1 only. For a table too large to ever ship whole to the browser (e.g. "ERP
    Consignee Branch" - one row per branch, tens of thousands total across every consignee) the
    caller passes the currently-picked consignee name here and gets back only that consignee's
    own handful of branches, rather than fetching every branch of every consignee just to
    filter it client-side (what CustomsHouseCode/branch_name do today, fine at their much
    smaller scale, not fine at this one).
    """
    from app.models.custom_field import CustomField

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    from app.core.importer_gstin import gstin_rule

    # `country` is the importer country picked on the job. It is only ever read by the GSTIN
    # rule below (the branch table itself carries no country), so every caller that does not
    # send it gets exactly what it always got.
    payload = _reference_options_payload(
        db, custom_field_id, key=key, country=country,
        gstin=gstin_rule(db, db.get(TemplateGroup, job.group_id), cf))
    if (cf.label_name or "").strip().lower() == ERP_ENTRY_LABEL:
        master = _quotation_master_names(db, job.group_id)
        if master is not None:
            payload["options"] = [o for o in payload["options"]
                                  if _quotation_name_key(o.get("value")) in master]
    return payload


def _reference_options_payload(db: Session, custom_field_id: str, *, key: str | None = None,
                               country: str | None = None, gstin: dict | None = None) -> dict:
    from app.core.reference_cache import normalize_key
    from app.models.custom_field_reference import CustomFieldReferenceValue

    from sqlalchemy.orm import load_only

    R_ = CustomFieldReferenceValue
    # Only what the options are built from: up to ~10,000 rows a call, every time a job screen opens
    # a dropdown - the full rows were ~2.7 GB of database traffic in two days (20 Dec 2026).
    query = db.query(R_).options(load_only(R_.id, R_.resolved_value, R_.match_value_1, R_.match_value_2,
                                           R_.match_value_3, R_.match_value_4, R_.gstin)).filter(
        *party_owner_filter(db, custom_field_id),
        CustomFieldReferenceValue.is_active.is_(True),
    )
    if key and key.strip():
        query = query.filter(CustomFieldReferenceValue.match_value_1 == normalize_key(key))
    rows = query.order_by(CustomFieldReferenceValue.resolved_value).all()
    # An Indian importer branch is offered only once its GSTIN is in the dump - see
    # app/core/importer_gstin.py. `gstin` is None unless the template has the rule on AND this
    # field is part of the importer cascade, so nothing else is ever narrowed here.
    if gstin is not None:
        from app.core.importer_gstin import GSTIN_COUNTRY, branches_with_gstin, is_gstin_country

        if gstin["role"] == "address":
            # the row carries its own country and its own GSTIN
            rows = [r for r in rows
                    if r.match_value_3 != GSTIN_COUNTRY or (r.gstin or "").strip()]
        elif gstin["role"] == "branch" and key and key.strip() and is_gstin_country(country):
            allowed = branches_with_gstin(db, gstin["address_field_id"], key)
            rows = [r for r in rows
                    if (r.match_value_2 or "") in allowed
                    or normalize_key(r.resolved_value or "") in allowed]
    return {
        "options": [
            {
                "value": r.resolved_value,
                "match_values": [r.match_value_1, r.match_value_2, r.match_value_3, r.match_value_4],
            }
            for r in rows
            if r.resolved_value
        ]
    }


@router.get("/jobs/{job_id}/custom-fields/by-label/{label}/reference-options")
def list_custom_field_reference_options_by_label(
    job_id: str,
    label: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """Same payload as list_custom_field_reference_options, resolved by the field's own LABEL
    on this job's template instead of a known custom_field_id - for a reference table backing
    a field that is never itself asked/computed on a job (no JobFieldValue ever exists for it
    to read a custom_field_id off of), e.g. ERP Quotation Address: looked up purely client-side
    from two OTHER fields' current values (ERP Quotation Name + ERP Quotation Branch), never
    saved or submitted anywhere itself."""
    from app.models.custom_field import CustomField

    job = _load_job(db, job_id, scope, user)
    cf = (
        db.query(CustomField)
        .filter(CustomField.group_id == job.group_id, CustomField.label_name == label)
        .first()
    )
    if cf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    return _reference_options_payload(db, cf.id)


@router.get("/jobs/{job_id}/custom-fields/{custom_field_id}/suggested-value")
def suggest_custom_field_value(
    job_id: str,
    custom_field_id: str,
    keyed_on_label: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """A suggested starting value for a plain ask_operator field, read off THIS job's own value
    for another field (keyed_on_label - e.g. "Consignee") against this field's reference table -
    same fuzzy-aware lookup_reference every is_target_value field already uses, but offered as a
    SUGGESTION (the operator can still pick anything else or type a new one) rather than the
    field becoming read-only/system-resolved. Used for Insurance Rate (%): different customers
    often carry a fixed premium rate quoted once and reused job after job, under a name that
    varies slightly each time (fuzzy_match handles that) - so a Nokia shipment should start
    pre-filled with Nokia's own known rate without forcing every insurance field, everywhere,
    into the stricter system-resolved shape.
    """
    from app.core.reference_cache import lookup_reference
    from app.models.custom_field import CustomField

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    keyed_on = (
        db.query(JobFieldValue)
        .filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.row_index.is_(None),
            JobFieldValue.label_name == keyed_on_label,
        )
        .first()
    )
    key_value = ((keyed_on.corrected_value if keyed_on else None)
                 or (keyed_on.extracted_value if keyed_on else None) or "").strip()
    if not key_value:
        return {"value": None}
    value = lookup_reference(db, custom_field_id=cf.id, match_values=[key_value], fuzzy=cf.fuzzy_match)
    return {"value": value}


# A table the size of the world port list (tens of thousands of rows) can never be listed
# whole for the browser to search client-side - this bounds a single search response instead.
REFERENCE_SEARCH_RESULT_LIMIT = 50


@router.get("/jobs/{job_id}/custom-fields/{custom_field_id}/reference-search")
def search_custom_field_reference_values(
    job_id: str,
    custom_field_id: str,
    q: str = "",
    country: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """The manual fallback for a reference-backed field too large to ever offer as a plain
    dropdown (e.g. Shipment Port Code's ~72,000-row world port table) - when the automatic
    lookup (exact, then AI-assisted - see _resolve_target_value) finds nothing, the operator
    can search this table themselves and pick the right row by inspecting the actual document.
    Matches `q` as a substring against either the country or the place name, case-insensitively
    - whichever key the operator actually recognises from the page in front of them. Capped at
    REFERENCE_SEARCH_RESULT_LIMIT results; a query under 2 characters returns none at all,
    since e.g. "a" alone would otherwise match a large fraction of the whole table.

    `country`, when the caller passes it AT ALL (an empty string counts as "passed" - this is
    deliberately different from omitting the param entirely), scopes this field to a SINGLE
    country instead of free-text matching match_value_2: built for ERP Consignee Name, whose
    table now carries one row per (organization, country) pair rather than one per organization
    - the same organization name can legitimately appear under more than one country (a
    multinational with offices in several), so without this, picking a name could silently
    return the wrong country's row. An empty `country` (no country chosen yet on the job's own
    ERP Consignee Country field) returns no results at all rather than falling back to every
    country at once - a specific country is required, never assumed. Every OTHER caller
    (Shipment Port Code today) never sends this param, so its own match_value_2 keeps meaning
    whatever that field's own second key is (a city name), exactly as before.
    """
    from app.core.reference_cache import normalize_key
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    query = (q or "").strip()
    if len(query) < 2:
        return {"results": []}
    country_scoped = country is not None
    if country_scoped:
        country_norm = normalize_key(country.strip())
        if not country_norm:
            return {"results": []}
    needle = f"%{query}%"
    filters = [
        *party_owner_filter(db, custom_field_id),
        CustomFieldReferenceValue.resolved_value != "",
        CustomFieldReferenceValue.is_active.is_(True),
    ]
    if country_scoped:
        filters.append(CustomFieldReferenceValue.match_value_1.ilike(needle))
        filters.append(CustomFieldReferenceValue.match_value_2 == country_norm)
        # An Indian importer is offered only once one of its branches has a GSTIN in the dump
        # - see app/core/importer_gstin.py. The name table has no GSTIN of its own, so it is
        # read off the branch-address table: by the name this row is keyed on, or the name it
        # resolves to (the one that is actually saved on the job when it is picked).
        from app.core.importer_gstin import gstin_rule, is_gstin_country, names_with_gstin

        rule = gstin_rule(db, db.get(TemplateGroup, job.group_id), cf)
        if rule is not None and rule["role"] == "name" and is_gstin_country(country_norm):
            allowed_names = names_with_gstin(db, rule["address_field_id"])
            filters.append(or_(
                CustomFieldReferenceValue.match_value_1.in_(allowed_names),
                func.upper(func.trim(CustomFieldReferenceValue.resolved_value)).in_(allowed_names),
            ))
    else:
        filters.append(
            CustomFieldReferenceValue.match_value_1.ilike(needle)
            | CustomFieldReferenceValue.match_value_2.ilike(needle)
        )
    rows = (
        db.query(CustomFieldReferenceValue)
        .filter(*filters)
        .order_by(CustomFieldReferenceValue.match_value_1, CustomFieldReferenceValue.match_value_2)
        .limit(REFERENCE_SEARCH_RESULT_LIMIT)
        .all()
    )
    return {
        "results": [
            {
                "value": r.resolved_value,
                # The two keys this row was matched on, exposed raw so the caller can fill
                # OTHER fields from the SAME row the operator just picked - picking a port
                # answers Shipment Country and Shipment City too, which are written on the
                # very document the port came off (see REFERENCE_PICK_FILLS_FIELDS in
                # JobRunPage.tsx).
                #
                # Named after their COLUMNS, not "country"/"city", because what they mean
                # differs per field and only the caller knows which field it searched: on the
                # port table they are (country, place), on ERP Consignee Name they are
                # (organization, country) - see the country-scoped branch above. Normalized
                # ALL CAPS here (normalize_key); whoever consumes them owns the casing.
                "match_1": r.match_value_1 or "",
                "match_2": r.match_value_2 or "",
                # "Country City(CODE)" - e.g. "China Shanghai(CNSHA)", so the operator can type
                # either the country or the city they see on the document and immediately
                # recognise the right row by its full name next to its code. A field with no
                # second key at all (e.g. ERP Consignee Name - one slot, match_value_1 IS the
                # organization, ALL CAPS - see normalize_key) has nothing useful to add in
                # parentheses - match_value_1 and resolved_value are the same name, just
                # normalized differently, so showing both read as a redundant "ACME CORP (Acme
                # Corp)". Plain resolved_value alone for that shape instead - it carries the
                # original casing, match_value_1 does not. A country-scoped search also always
                # shows resolved_value alone - the country is already known from the dropdown
                # that picked it, so showing it again in every result would be noise.
                "label": (
                    r.resolved_value
                    if country_scoped or not r.match_value_2
                    else f"{r.match_value_1} {r.match_value_2}({r.resolved_value})"
                ),
            }
            for r in rows
        ]
    }


@router.get("/jobs/{job_id}/custom-fields/{custom_field_id}/reference-countries")
def list_custom_field_reference_countries(
    job_id: str,
    custom_field_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """Every distinct country this field's reference table carries (ERP Consignee Name's
    match_value_2, once it holds a country rather than being blank) - drives the ERP Consignee
    Country dropdown from the same uploaded data instead of a separately hand-maintained country
    list that could drift out of sync with what the reference table actually has rows for."""
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    rows = (
        db.query(CustomFieldReferenceValue.match_value_2)
        .filter(
            *party_owner_filter(db, custom_field_id),
            CustomFieldReferenceValue.match_value_2 != "",
            CustomFieldReferenceValue.is_active.is_(True),
        )
        .distinct()
        .order_by(CustomFieldReferenceValue.match_value_2)
        .all()
    )
    return {"countries": [r[0] for r in rows]}


@router.get("/jobs/{job_id}/documents/{job_document_id}/pages/{page_number}")
def get_job_document_page(
    job_id: str,
    job_document_id: str,
    page_number: int,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """Serve a rendered page image of an uploaded job document (for the preview)."""
    job = _load_job(db, job_id, scope, user)
    jd = db.query(JobDocument).filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id).first()
    if jd is None or jd.file_path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job document not found")
    if page_number < 1 or page_number > jd.page_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page out of range")
    image = _job_doc_dir(jd.id) / "pages" / f"page_{page_number}.png"
    if not image.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rendered page missing")
    return FileResponse(image, media_type="image/png")


@router.get("/jobs/{job_id}/captured/{file_name:path}")
def get_captured_file(
    job_id: str,
    file_name: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """Download a document the ERP produced during entry — a filed Bill of Entry, a challan.

    Named by the operator's own label in the UI, but fetched by stored filename. The name is
    resolved against what the run actually recorded rather than trusted from the URL, so a
    crafted path cannot reach outside this job's folder.
    """
    job = _load_job(db, job_id, scope, user)
    allowed = {
        item.get("file")
        for item in (job.erp_captured or {}).values()
        if isinstance(item, dict) and item.get("file")
    }
    # A file may sit in a sub-folder ("checklist/ERP_Checklist.pdf") - still only a name the
    # run recorded, and never anything that climbs out of this job's folder.
    if file_name not in allowed or ".." in file_name.split("/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such captured file")
    path = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id / file_name
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Captured file missing on disk")
    return FileResponse(path, filename=file_name)


@router.get("/jobs/{job_id}/erp-debug-shots")
def get_erp_debug_shots(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """The screen an AI takeover decided from, for every AI-driven click a run had to make
    (see browser.py's ai_takeover) - diagnostic only, never shown to an operator. The final
    failure screenshot (erp_screenshot) only ever shows where a run gave up; this is what it
    was actually looking at each time the recorded script lost its place and the AI had to
    guess, which the text log alone cannot show."""
    import base64

    job = _load_job(db, job_id, scope, user)
    shot_dir = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
    if not shot_dir.is_dir():
        return {"shots": []}
    shots = []
    for path in sorted(shot_dir.glob("ai-takeover-*.png")):
        shots.append({
            "name": path.name,
            "data_url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii"),
        })
    return {"shots": shots}


class RulingRequest(BaseModel):
    answer: str | None = None


def _document_records(db: Session, job: Job, group: TemplateGroup) -> list[dict]:
    """One compact JSON record per uploaded file — the structured reading of this job.

    This is the middle of a map-reduce. Each document is read in full ONCE, on its own, and
    becomes a record; anything that has to reason across ALL the documents then reads the
    records instead of the paper. Twenty invoices are ~49,000 characters of raw text and only
    81% of that fits the budget — the missing fifth being each document's tail, which is where
    a total sits. The same twenty as records are ~16,500 characters, complete.

    ONE implementation, shared by extraction's computed fields and the ruling, so the two
    cannot drift into judging a job on different readings of it.
    """
    docs_by_tdoc: dict[str, list[JobDocument]] = {}
    for d in (db.query(JobDocument)
              .filter(JobDocument.job_id == job.id)
              .order_by(JobDocument.file_index).all()):
        docs_by_tdoc.setdefault(d.template_document_id, []).append(d)

    per_doc: dict[str, dict] = {}
    for fv in (db.query(JobFieldValue)
               .filter(JobFieldValue.job_id == job.id,
                       JobFieldValue.custom_field_id.is_(None),
                       JobFieldValue.job_document_id.isnot(None)).all()):
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        if not val:
            continue
        rec = per_doc.setdefault(fv.job_document_id, {"fields": {}, "lines": {}})
        if fv.row_index is None:
            rec["fields"].setdefault(fv.label_name, val)
        else:
            rec["lines"].setdefault(fv.row_index, {})[fv.label_name] = val

    records: list[dict] = []
    for tdoc in group.documents:
        for d in docs_by_tdoc.get(tdoc.id, []):
            if not d.file_path:
                continue
            r = per_doc.get(d.id) or {"fields": {}, "lines": {}}
            records.append({
                "document": tdoc.name,
                "file": d.original_name or f"{tdoc.name} #{d.file_index + 1}",
                # Which invoice this belongs to, so a total can be taken per set or overall
                # and a packing list can be matched to the invoice it goes with.
                "set": d.set_index,
                "template_document_id": tdoc.id,
                "fields": r["fields"],
                "lines": [r["lines"][k] for k in sorted(r["lines"])],
            })
    return records


def _ruling_context(db: Session, job: Job, group: TemplateGroup) -> tuple[list[str], list[str], str]:
    """Build the text handed to the ruling: (all document names, uploaded names, fenced text).

    Each document's OCR is fenced under its own name. Without that the pages arrive as one
    undifferentiated blob and the AI can only *infer* which text is the BL from its
    letterhead — so a rule like "look in the BL first, then the Invoice" is a hope rather
    than an instruction, and a mis-OCR'd header silently misroutes it.
    """
    all_names = [d.name for d in group.documents]
    # Every file in every slot — a job with three invoices must have all three put in front
    # of the ruling, or a rule like "hold if any invoice is missing its incoterm" is deciding
    # on a third of the evidence.
    docs_by_tdoc: dict[str, list[JobDocument]] = {}
    for _jd in (db.query(JobDocument)
                .filter(JobDocument.job_id == job.id)
                .order_by(JobDocument.file_index).all()):
        docs_by_tdoc.setdefault(_jd.template_document_id, []).append(_jd)

    custom_filter_texts = get_active_custom_filter_texts(db)
    parts: list[str] = []
    uploaded: list[str] = []
    raw_by_doc: list[tuple] = []
    for tdoc, jd in [(t, d) for t in group.documents for d in docs_by_tdoc.get(t.id, [])]:
        if jd.file_path is None:
            continue
        several = len([d for d in docs_by_tdoc.get(tdoc.id, []) if d.file_path]) > 1
        label = f"{tdoc.name} #{jd.file_index + 1}" if several else tdoc.name
        pages: list[str] = []
        for page in range(1, jd.page_count + 1):
            try:
                pages.append(get_page_ocr(_job_doc_dir(jd.id), page).get("text", ""))
            except Exception:  # noqa: BLE001
                pass
        if not any(p.strip() for p in pages):
            continue
        if tdoc.name not in uploaded:
            uploaded.append(tdoc.name)
        # Same terms-page filter as extraction: the ruling's whole job is to find the incoterm,
        # and 39,572 characters of carrier liability clauses is exactly what buried it.
        kept, _dropped = filter_pages_with_custom(pages, custom_filter_texts, tdoc.name)
        raw_by_doc.append((tdoc, "\n".join(kept), label))

    # Give every document an equal share of the budget rather than letting the first one take
    # what it likes. A bill of lading runs to 42,000 characters — 39,000 of them page 2 carrier
    # boilerplate — so fenced first it consumed the whole allowance and the Invoice and Packing
    # List never reached the model at all: the ruling could not see "FCA Suzhou" and fell back
    # to the BL's freight terms. Dividing by the document count keeps that true for a template
    # with eight documents, not just this one's four. Trade terms sit near the top of each.
    if raw_by_doc:
        share = max(2000, RULING_TEXT_BUDGET // len(raw_by_doc))
        for tdoc, text, label in raw_by_doc:
            if len(text) > share:
                text = text[:share] + "\n…[document truncated for the ruling]"
            parts.append(f"=== DOCUMENT: {label} ({tdoc.doc_type}) ===\n" + text)

    # Telling it what is still missing is what lets a rule answer "upload these next".
    missing = [n for n in all_names if n not in uploaded]

    # Incoterms are a CLOSED vocabulary, so find them by exact text search rather than hoping
    # the model spots them: with "Delivery Terms: FCA Suzhou" sitting in the Invoice it still
    # answered "no real incoterm found" and held the job. The search only reports what is
    # printed and where — the admin's rule still decides what that means and which documents
    # it requires, so the business logic stays configuration, not code.
    #
    # A second, independent source of the same fact: whatever this job's own field extraction
    # already read off that document (a drawn box like "TOI"/"Terms of Invoice"/"Incoterm" -
    # already shown to the operator, correctable, and trusted everywhere else in the app).
    # Found live on JOB-B87A35: extraction correctly read TOI="CIF" off the Invoice and showed
    # it on screen, but the ruling's OWN re-scan of that same page's (filtered, budget-
    # truncated) raw text came up empty and blocked Submit with "no consistent incoterm found" -
    # re-deriving a fact the app had already correctly established must never produce a LESS
    # trustworthy answer than the extraction it is re-deriving.
    tdoc_name_by_jd_id: dict[str, str] = {
        jd.id: tdoc.name
        for tdoc in group.documents
        for jd in docs_by_tdoc.get(tdoc.id, [])
    }
    field_hits_by_doc: dict[str, list[str]] = {}
    for fv in (db.query(JobFieldValue)
               .filter(JobFieldValue.job_id == job.id,
                       JobFieldValue.job_document_id.isnot(None),
                       JobFieldValue.row_index.is_(None)).all()):
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        m = INCOTERM_RE.search(val)
        if not m:
            continue
        doc_name = tdoc_name_by_jd_id.get(fv.job_document_id)
        if doc_name is None:
            continue
        field_hits_by_doc.setdefault(doc_name, []).append(f"{fv.label_name}={m.group(0).upper()}")

    found_lines: list[str] = []
    for tdoc, text, label in raw_by_doc:
        hits: list[str] = []
        for m in INCOTERM_RE.finditer(text):
            token = m.group(0).upper()
            if token not in hits:
                hits.append(token)
        field_hits = field_hits_by_doc.get(tdoc.name, [])
        if hits:
            first = INCOTERM_RE.search(text)
            snippet = " ".join(text[max(0, first.start() - 40): first.start() + 30].split())
            found_lines.append(f"  {label}: {', '.join(hits)}   (printed as: …{snippet}…)")
        elif field_hits:
            codes = sorted({h.split("=")[1] for h in field_hits})
            found_lines.append(
                f"  {label}: {', '.join(codes)}   (from this document's own extracted field: "
                + ", ".join(field_hits) + ")"
            )
        else:
            found_lines.append(f"  {label}: none")

    # The structured reading of every file, complete and never shortened. The raw text below
    # it is divided among the documents and IS shortened, so on a job carrying twenty invoices
    # a rule that asks about "all the invoices" must answer from these records — the raw text
    # can only show it about four fifths of them.
    records = _document_records(db, job, group)
    records_block = ""
    if records:
        records_block = (
            f"Structured reading of every uploaded file ({len(records)} record(s) — this is "
            "the COMPLETE set, nothing omitted). A job can carry several invoices with their\n"
            "own packing lists, paired by \"set\". Answer from these when the rule concerns\n"
            "values, totals or counts across the documents:\n"
            + json.dumps(records, ensure_ascii=False) + "\n\n"
        )

    docs_text = (
        f"Documents uploaded so far: {uploaded or 'none'}\n"
        f"Documents not yet uploaded: {missing or 'none'}\n\n"
        "Incoterm codes found by exact text search, per document — treat these as reliably\n"
        "present. Apply the rule to them; do not conclude that no incoterm exists when this\n"
        "list shows one:\n" + "\n".join(found_lines) + "\n\n"
        + records_block
        + "Raw document text below is supporting evidence and may be shortened:\n"
        + "\n\n".join(parts)
    )
    return all_names, uploaded, docs_text


@router.post("/jobs/{job_id}/ruling")
def evaluate_job_ruling(
    job_id: str,
    req: RulingRequest,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """Apply the template's custom ruling to this job's uploaded documents and return
    which documents are required (and, if the AI can't decide, a question for the operator).

    There is no "Hold" job status any more - this never changes where the job sits in its own
    pipeline. A real answer the operator gives here is PERSISTED on the job (Job.ruling_answer),
    so it is remembered the next time the ruling is evaluated - in particular by
    _check_ruling_before_submit, which Submit for Approval/Final Approve/Submit Entry now run
    for themselves rather than trusting a stage flag that could go stale.

    `req.answer`, if given, both answers THIS call and is saved for every later one; omitting it
    re-evaluates using whatever was saved last time (if anything).
    """
    from app.core.llm import evaluate_ruling

    job = _load_job(db, job_id, scope, user)
    group = db.get(TemplateGroup, job.group_id)
    if not group.ruling_prompt:
        return {"has_ruling": False}

    answer = (req.answer or "").strip()
    if answer:
        job.ruling_answer = answer
        db.commit()

    all_names, uploaded, docs_text = _ruling_context(db, job, group)
    result = evaluate_ruling(group.ruling_prompt, all_names, docs_text, answer or job.ruling_answer)
    # Retried once, fresh, before actually asking the operator a question - see
    # _check_ruling_before_submit's identical retry for why (a transient AI-call hiccup, or
    # simply re-reading a document correction the operator just saved).
    if result.get("needs_input"):
        all_names, uploaded, docs_text = _ruling_context(db, job, group)
        result = evaluate_ruling(group.ruling_prompt, all_names, docs_text, answer or job.ruling_answer)
    result["has_ruling"] = True
    result["all_documents"] = all_names
    result["uploaded_documents"] = uploaded
    result["missing_documents"] = [
        n for n in (result.get("required_documents") or []) if n not in uploaded
    ]
    return result


@router.post("/jobs/{job_id}/clear-stale-hold", response_model=JobDetailOut)
def clear_stale_hold(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> JobDetailOut:
    """One-off cleanup for a job left over from before the "Hold" job status was removed
    entirely (see _check_ruling_before_submit) - nothing sets stage_override to "Hold" any
    more, so a job that still carries that stale value from before this change would otherwise
    keep showing it forever (an unrecognised stage_override is passed straight through by
    _outer_status's own fallback).

    Clears ONLY stage_override, and only when it is actually still "Hold" - status, extracted
    data, documents and every approval stay exactly as they are. The job simply falls back to
    whatever its own computed stage already is.
    """
    job = _load_job(db, job_id, scope, user)
    if job.stage_override != "Hold":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This job is not carrying a stale Hold override.")
    job.stage_override = None
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/rerun", response_model=JobDetailOut)
def rerun_job(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Clear THIS job's failed run and stand it ready to enter again. Nothing is lost.

    This used to restart the job from the first stage: it DELETED every extracted value, every
    verification approval, and set the status back to draft. So the ordinary case - an entry
    that failed on one field, the operator corrects that field on the screen and wants to try
    again - threw away all the other work, including values that had been typed in by hand. The
    four duty notifications on this customer's jobs were retyped four times in one day for
    exactly that reason.

    A re-run is not a restart. Everything the operator has entered stays exactly as it is; only
    the record of the last run is cleared, and only for this job. To rebuild the values from
    the documents there is a separate, deliberate action: re-run extraction.
    """
    job = _load_job(db, job_id, scope, user)
    _put_back_on_entry(db, job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/verification-decision", response_model=JobDetailOut)
def set_verification_decision(
    job_id: str,
    payload: VerificationDecision,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobDetailOut:
    """Operator accepts (or un-accepts) a flagged cross-verification row."""
    job = _load_job(db, job_id, scope, user)
    accepted = set(job.accepted_verifications or [])
    if payload.accept:
        accepted.add(payload.link_id)
    else:
        accepted.discard(payload.link_id)
    job.accepted_verifications = sorted(accepted)
    if payload.accept:
        _mark_review_started(job)
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)



def _copy_check_documents(job_fvs: list) -> list[dict]:
    """One dict per document, shaped for invoice_copies.copies_to_leave_out.

    Built from the values the job already holds - no extra query. The document's TYPE is its
    template_document_id: the rule only needs to know that two documents are the same KIND of
    document, not what that kind is called.
    """
    docs: dict = {}
    for fv in job_fvs:
        if not fv.job_document_id:
            continue
        doc = docs.setdefault(fv.job_document_id, {
            "id": fv.job_document_id, "doctype": str(fv.template_document_id or ""),
            "set_index": fv.set_index or 1, "singles": {}, "rows": {},
        })
        if fv.row_index is None:
            if not str(doc["singles"].get(fv.label_name) or "").strip():
                doc["singles"][fv.label_name] = fv.value or ""
        else:
            doc["rows"].setdefault(fv.row_index, {})[fv.label_name] = fv.value or ""
    out = []
    for doc in docs.values():
        doc["rows"] = [doc["rows"][k] for k in sorted(doc["rows"])]
        out.append(doc)
    return out


def entry_values_and_rows(db: Session, job: Job) -> tuple[dict, dict]:
    """(values, rows) for an ERP run: job-level fields, and one value per LINE.

    Shared with the Entry Browser, which had its own one-liner:

        values = {fv.label_name: fv.value for fv in ...}

    Keyed by label alone, all fourteen lines of a Product CTH collapse into whichever the
    database returned last - so a replay entered one line's code against every product and
    looked like it had worked. The job runner learnt that lesson already; there is no second
    version of it now.
    """
    from app.core import invoice_copies
    from app.core.excel_entry import LINE_COLUMNS_KEY, LINE_EXTRA_KEY, LINE_SET_KEY, SET_VALUES_KEY
    from app.models.custom_field import CustomField

    # Fixed value skills first (app/core/fixed_value_skills): the ERP robot, the Entry Browser and the
    # ERP Excel all read the values from here, so an ERP-screen-only field or an item-line value set by
    # a skill reaches them without the robot knowing about skills. Unsent jobs only; never raises.
    from app.core.fixed_value_skills import safe_apply_to_job as _fixed_values
    _fixed_values(db, job)

    group = db.get(TemplateGroup, job.group_id)
    job_fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()
    # A rated air waybill / bill of lading is allowed to fill the Freight Certificate slot so a
    # shipment arriving WITHOUT a certificate still has its freight read. When a real
    # certificate answered that charge too, the carrier's copy must not win - and until now the
    # winner was decided by _priority's final `fv.id`, a random UUID. See
    # app/core/freight_source.py, in particular why this is a 100x UNDER-declaration and not a
    # tidying-up: the currency field already says INR while the carrier's figure is USD.
    try:
        from app.core.freight_source import carrier_charge_value_ids

        _ignored_charge_ids = carrier_charge_value_ids(db, job, job_fvs)
    except Exception:  # noqa: BLE001 - never fail an entry over which copy to prefer
        logger.exception("job %s: could not decide the freight source", job.id)
        _ignored_charge_ids = set()
    if _ignored_charge_ids:
        job_fvs = [fv for fv in job_fvs if fv.id not in _ignored_charge_ids]
    # Two bills on an import, the house bill and the carrier's own: the number, date and shipper come from
    # the one made out to the importer. app/core/house_bill.py
    if group is not None and "import" in (group.mode or "").lower():
        try:
            from app.core.house_bill import carrier_bill_value_ids

            _carrier_bill = carrier_bill_value_ids(db, job, job_fvs)
            job_fvs = [fv for fv in job_fvs if fv.id not in _carrier_bill]
        except Exception:  # noqa: BLE001 - never fail an entry over which bill to prefer
            logger.exception("job %s: could not decide the house bill", job.id)
    # A numberless invoice set that is the same invoice as a numbered one (same line amounts and
    # totals) is a copy - the Turkish e-Fatura beside commercial invoice 627657 on JOB-EE281A sent
    # 5,400 EUR instead of 2,700. Left out of the ERP line-up only. app/core/invoice_set_copies.py
    try:
        from app.core.invoice_set_copies import copy_sets

        _inv_doc_ids = {td.id for td in db.query(TemplateDocument).filter(
            TemplateDocument.group_id == job.group_id).all() if (td.doc_type or "").strip().lower() == "invoice"}
        _copy_of = copy_sets(job_fvs, {fv.set_index for fv in job_fvs if fv.set_index and fv.row_index is None
                                       and fv.template_document_id in _inv_doc_ids})
    except Exception:  # noqa: BLE001 - never fail an entry over a copy check
        logger.exception("job %s: invoice copy check failed", job.id)
        _copy_of = {}
    if _copy_of:
        logger.info("job %s: invoice set(s) %s left out - copies of set(s) %s", job.reference,
                    sorted(_copy_of), [_copy_of[k] for k in sorted(_copy_of)])
        job_fvs = [fv for fv in job_fvs if fv.set_index not in _copy_of]
    # An example sheet that is not an invoice, export lines that are not products, and each invoice's own
    # part of the job's packing / discount amount. app/core/entry_checks.py
    _not_products: set = set()
    _own_amounts: dict = {}
    _charges: set = set()
    _misc_lines: dict = {}
    try:
        from app.core import entry_checks

        _inv_ids = {td.id for td in db.query(TemplateDocument).filter(
            TemplateDocument.group_id == job.group_id).all() if (td.doc_type or "").strip().lower() == "invoice"}
        _inv_sets = {fv.set_index for fv in job_fvs if fv.set_index and fv.row_index is None
                     and fv.template_document_id in _inv_ids}
        _samples = entry_checks.sample_sheet_sets(db, job_fvs, _inv_sets)
        if _samples:
            logger.info("job %s: invoice set(s) %s left out - an example sheet", job.reference, sorted(_samples))
            job_fvs = [fv for fv in job_fvs if fv.set_index not in _samples]
        if group is not None and "import" in (group.mode or "").lower():
            _bills = entry_checks.charge_bill_sets(job_fvs, _inv_sets) \
                | entry_checks.freight_page_sets(db, job, job_fvs, _inv_sets)
            if _bills:
                logger.info("job %s: invoice set(s) %s left out - a bill with only charges", job.reference, sorted(_bills))
                job_fvs = [fv for fv in job_fvs if fv.set_index not in _bills]
            _charges, _misc_lines = entry_checks.charge_lines(job_fvs)
            if _charges:
                logger.info("job %s: line(s) %s left out - a charge, not a product", job.reference, sorted(_charges))
        if group is not None and "export" in (group.mode or "").lower():
            _not_products, _own_amounts = entry_checks.export_lines(job_fvs, _inv_sets)
            if _not_products:
                logger.info("job %s: line(s) %s left out - not products", job.reference, sorted(_not_products))
    except Exception:  # noqa: BLE001 - never fail an entry over a check
        logger.exception("job %s: entry checks failed", job.id)
    # A custom field ticked "multiple values in this document" (multi_value_from_document),
    # or a mark ticked "its own table" (standalone_multi_value), reads straight off its own
    # document and was never tied to any invoice line item to begin with — a bill of
    # lading's container count has nothing to do with how many products are on the invoice.
    # Keeping these labels out of the shared line_keys union below, and sizing their row
    # list to their OWN count instead, is what keeps a CONTAINERS-style sheet from
    # inheriting a stray extra blank row (or losing rows) purely because the invoice
    # happened to have a different number of lines.
    mark_standalone_labels = _standalone_mark_labels(group)
    standalone_labels = {
        cf.label_name
        for cf in db.query(CustomField).filter(
            CustomField.group_id == job.group_id,
            CustomField.kind == "ai",
            CustomField.multi_value_from_document.is_(True),
        ).all()
    } | mark_standalone_labels | {
        # A lookup field keyed on a standalone mark's own label (container_type, say) belongs
        # to THAT mark's own row count, never the invoice's line count - same reasoning (and
        # the same bug) _standalone_mark_labels' own docstring already documents at its other
        # two call sites. Found live, JOB-3B187D: ContainerTypeCode (kind="lookup",
        # lookup_key_label="container_type") was missing here, so its 4 container-row values
        # pulled line_keys up to 4 "product" rows instead of the invoice's real 1, padding
        # three bogus blank rows into the Excel export that then also picked up every
        # job-level field's value (CETH's hardcoded "NOEXCISE" included).
        cf.label_name
        for cf in db.query(CustomField).filter(
            CustomField.group_id == job.group_id,
            CustomField.kind == "lookup",
            CustomField.lookup_key_label.in_(mark_standalone_labels),
        ).all()
    }
    # A line-item field is often marked on TWO documents so the two can be cross-checked.
    # Collapse on the LINE, keeping the first non-empty value — and a line is (set, row),
    # not row alone: with three invoices on one job "line 1" is three different products,
    # and collapsing on the row number kept one and dropped the other two.
    _by_line: dict[str, dict[tuple, str]] = {}
    # The same invoice can arrive twice - on its own, and again inside a forwarder's document
    # pack whose pages are several invoices one after another. Read as ONE invoice the pack
    # takes its header from page 1 and its line items from every page, so its rows 2 and 3
    # became extra lines on invoice 226931 and that job reached the ERP with 3 products
    # against an invoice that has 1 (MAA/AI/37625/26-27, reported by the customer, 11 Dec
    # 2026). app/core/invoice_copies.py tells a copy from the invoice by the document's own
    # arithmetic - never by its name, its type or its page count - and only ever weighs two
    # documents of the SAME type against each other, so a packing list is never judged
    # against the invoice whose number it carries.
    _copy_docs = _copy_check_documents(job_fvs)
    _copies = invoice_copies.copies_to_leave_out(_copy_docs)
    # A line the copy ALONE brought has to go completely, not merely lose its own columns.
    # The per-line values worked out AFTER the read - Combined Description, Country of
    # Origin, the CTH, the description language - carry no document at all, so skipping only
    # the copy's own rows left lines 2 and 3 of invoice 226931 standing with every money
    # column blank: three lines on the ERP again, two of them empty (seen on
    # PACK-37625-73839, SIT). A line another document also reads keeps all of it.
    _dead_lines: set = set()
    if _copies:
        _from_copy = {((fv.set_index or 1), fv.row_index) for fv in job_fvs
                      if fv.row_index is not None and fv.job_document_id in _copies}
        _from_kept = {((fv.set_index or 1), fv.row_index) for fv in job_fvs
                      if fv.row_index is not None and fv.job_document_id
                      and fv.job_document_id not in _copies}
        _dead_lines = _from_copy - _from_kept
    _dead_lines = _dead_lines | _not_products
    for fv in job_fvs:
        if fv.row_index is not None:
            key = ((fv.set_index or 1), fv.row_index)
            if fv.job_document_id in _copies or key in _dead_lines:
                continue
            if key in _charges and fv.label_name not in standalone_labels:     # container 2 is not product line 2
                continue
            slot = _by_line.setdefault(fv.label_name, {})
            if not (slot.get(key) or "").strip():
                slot[key] = fv.value or ""
    # Every line on the job, invoice by invoice and in line order within each. A field the
    # packing list carries but the invoice does not still lines up, because every column is
    # laid out against the SAME list of lines rather than against its own.
    line_keys = sorted({
        k for label, slots in _by_line.items() if label not in standalone_labels for k in slots
    })
    rows: dict[str, list[str]] = {
        label: (
            [v for _, v in sorted(slots.items())] if label in standalone_labels
            else [slots.get(k, "") for k in line_keys]
        )
        for label, slots in _by_line.items()
    }
    if line_keys:
        # Which invoice each line belongs to, in the same order. Read by excel_entry to fill
        # the invoice serial, so a product stays attached to the invoice it was billed on.
        rows[LINE_SET_KEY] = [str(k[0]) for k in line_keys]

    # A product whose own document left a value blank may be able to take it from ANOTHER
    # document's table - matched on the part number, never on the line's position, because the
    # invoice and the packing list order their products differently (see
    # app.core.line_fallback for the ROHM job this was built from). Fills blanks only, so a
    # value the invoice carried is never touched, and does nothing at all on a template whose
    # packing list is not marked for it.
    #
    # Here, not in excel_entry, so the operator SEES the filled value on the entry screen and
    # can correct it before submitting, rather than it appearing only inside the workbook.
    _filled = apply_line_fallbacks(rows)
    if _filled:
        logger.info("job %s: filled %s from another document's table by part number",
                    job.id, ", ".join(f"{k}x{v}" for k, v in _filled.items()))

    # Which sets actually hold an INVOICE. A packing list whose own "Invoice No" was blank, or
    # listed several numbers at once ("CD…210/CD…211/…"), never pairs with its invoice and
    # lands in a set of its own (see doc_sets.assign_sets). That set is not an invoice: counting
    # it as one put a blank - or bogus - extra row on the INVOICES sheet (found live: JOB-F53CB5,
    # JOB-19D603 on SIT, MAA/SI/03698/26-27 on production), and the only workaround was typing
    # the invoice number into the packing list by hand so it paired again.
    _doc_types = {
        td.id: (td.doc_type or "").strip().lower()
        for td in db.query(TemplateDocument).filter(TemplateDocument.group_id == job.group_id).all()
    }

    def _is_invoice_doc(fv: JobFieldValue) -> bool:
        return _doc_types.get(fv.template_document_id or "") == "invoice"

    invoice_sets = {fv.set_index for fv in job_fvs
                    if fv.row_index is None and fv.set_index and _is_invoice_doc(fv)}

    def _priority(fv: JobFieldValue) -> tuple:
        """Read order where a LATER non-empty value wins: whole-job documents, then sets with
        no invoice in them, then the real invoice sets - and within one set, the Invoice
        document's own reading after (so over) a packing list's copy of the same label. A job
        with no orphan set and no label shared across documents reads exactly as before."""
        if not fv.set_index:
            bucket = 0
        elif invoice_sets and fv.set_index not in invoice_sets:
            bucket = 1
        else:
            bucket = 2
        return (bucket, fv.set_index or 0, 1 if _is_invoice_doc(fv) else 0, fv.id)

    # Job-level fields: whole-job documents first, then invoice by invoice (see _priority).
    # Keying by label alone let whichever row the database returned last decide, so with
    # three invoices the header fields came from an arbitrary one of them.
    values: dict[str, str] = {}
    for fv in sorted(job_fvs, key=_priority):
        if fv.row_index is not None:
            continue
        v = fv.value or ""
        if v.strip() or fv.label_name not in values:
            values[fv.label_name] = v
    for label, vals in rows.items():
        if label in (LINE_SET_KEY, SET_VALUES_KEY):
            continue
        values.setdefault(label, vals[0] if vals else "")
    values.setdefault("job_reference", job.reference or "")
    # The ERP job number the entry read back, when the job is already in the ERP - an ERP
    # script's IF "ERP_Job_No has a value" then opens that ERP job and updates it (a resubmit)
    # instead of making a new one. Absent on a job never entered, so the script goes "+ New".
    _cap_no = (job.erp_captured or {}).get("ERP_Job_No") if isinstance(job.erp_captured, dict) else None
    _erp_no = str((_cap_no.get("value") if isinstance(_cap_no, dict) else _cap_no) or "").strip()
    if _erp_no:
        values.setdefault("ERP_Job_No", _erp_no)

    def _captured(name: str) -> str:
        item = (job.erp_captured or {}).get(name) if isinstance(job.erp_captured, dict) else None
        return str((item.get("value") if isinstance(item, dict) else item) or "").strip()

    # A job already in the ERP is sent again (a resubmit) as the SAME ERP job: its own file
    # reference and job date stay what the ERP holds, read back off it after the save
    # (ERP_File_Ref / ERP_Job_Date). Without them a resubmit rewrote eRoyal job 272's File Ref
    # JOB-FEE982 with "272" (Cargora renames a job to its ERP number) and its date 22/12 with 21/12.
    if _erp_no and _captured("ERP_File_Ref"):
        values["job_reference"] = _captured("ERP_File_Ref")
    if _erp_no and _captured("ERP_Job_Date"):
        values.setdefault("job_date", _captured("ERP_Job_Date"))
    # The day the workbook is made (India time), dd/mm/yyyy - an ERP job's own "job date" is
    # the day it is entered (eRoyal GENERAL.JOBDATE, 5WAY 21 Dec 2026). A transform reshapes it.
    # A job already in the ERP keeps the day it was first entered: a resubmit must not move
    # the ERP job's own date to today.
    from datetime import datetime, timedelta, timezone

    _entered = job.erp_first_submitted_at if _erp_no else None
    if _entered is not None and _entered.tzinfo is None:
        _entered = _entered.replace(tzinfo=timezone.utc)
    values.setdefault("job_date", ((_entered or datetime.now(timezone.utc))
                                   + timedelta(hours=5, minutes=30)).strftime("%d/%m/%Y"))

    # Each document's OWN reading of a job-level label, under "<label>@@<document name>" - for an
    # Excel column set to "from_document" (see excel_entry._picked_field). The plain label above
    # lets the last non-empty reading win, so on November 5 an invoice's "0" overwrote the Air
    # Waybill's 12 packages / 162 kg in SHIPMENT No_of_Pkg / GrWt (BLR/AI/3886/26-27). These
    # extra keys change nothing for a column that does not ask for them.
    _doc_names = {
        td.id: (td.name or "").strip()
        for td in db.query(TemplateDocument).filter(TemplateDocument.group_id == job.group_id).all()
    }
    for fv in sorted(job_fvs, key=_priority):
        if fv.row_index is not None or not fv.template_document_id:
            continue
        doc_name = _doc_names.get(fv.template_document_id)
        if not doc_name:
            continue
        key = f"{fv.label_name}@@{doc_name}"
        v = fv.value or ""
        if key not in values or (not values[key].strip() and v.strip()):
            values[key] = v

    # insurance_percentage/insurance_amount are mutually exclusive in the ERP import (see
    # InsuranceModeField in JobRunPage.tsx) - exactly one of the two Excel columns may be
    # non-blank. Enforced HERE, at read time, against whichever the "insurance_mode" hidden
    # field says is active, rather than by ever clearing the inactive field's own stored
    # value: an earlier version had the frontend blank the hidden field's corrected_value on
    # every toggle, which permanently destroyed insurance_percentage's hardcoded tenant
    # default the first time anyone switched to amount mode and back - found live on
    # MAA/SI/03328/26-27 and JOB-470880. No-op for every template without this field.
    insurance_mode = (values.get("insurance_mode") or "percentage").strip() or "percentage"
    if "insurance_percentage" in values or "insurance_amount" in values:
        if insurance_mode == "amount":
            values["insurance_percentage"] = ""
        else:
            values["insurance_amount"] = ""

    # Each invoice's OWN job-level readings, for a sheet scoped one-row-per-invoice. Only
    # attached when the job really has several, so a single-invoice job produces exactly the
    # workbook it produced before this change.
    per_set: dict[int, dict[str, str]] = {}
    # The invoice read as a whole-job document and no set holding one (JOB-077C10, 19 Dec 2026: a
    # DHL pre-alert AWB and the final AWB made sets 1 and 2): the sets are not invoices, and must
    # not each become an INVOICES row - that declared the one invoice's value twice.
    _whole_job_invoice = not invoice_sets and any(
        fv.row_index is None and not fv.set_index and _is_invoice_doc(fv) for fv in job_fvs)
    for fv in sorted(job_fvs, key=_priority):
        if fv.row_index is None and fv.set_index:
            # A set with no invoice in it is a stray packing list, not an invoice of its own.
            if (invoice_sets and fv.set_index not in invoice_sets) or _whole_job_invoice:
                continue
            d = per_set.setdefault(fv.set_index, {})
            v = fv.value or ""
            if v.strip() or fv.label_name not in d:
                d[fv.label_name] = v
    for _s, _own in _own_amounts.items():
        if _s in per_set:
            per_set[_s].update(_own)
    # An invoice line that says "misc charges" is that invoice's misc charge - on FOB terms, and only when no
    # misc charge was read for the job. app/core/entry_checks.charge_lines
    if _misc_lines and not (values.get("Misc Charge Amount") or "").strip():
        for _s, _amount in _misc_lines.items():
            _inv = per_set.get(_s, {})
            _ccy = (_inv.get("Currency_type") or values.get("Currency_type") or "").strip()
            if _ccy and (_inv.get("TOI") or values.get("TOI") or "").strip().upper() == "FOB":
                for _box in [_inv] + ([values] if len(per_set) <= 1 else []):
                    _box.update({"Misc Charge Amount": _amount, "Misc_Charge_Currency": _ccy})
    # Which INVOICES row each set became. Left EMPTY when there is nothing to dedupe, and
    # an empty map means "one row", which is exactly what the sheet prints then.
    set_to_serial: dict[int, int] = {}
    if len(per_set) > 1:
        # Several SETS does not always mean several invoices - a packing list whose own
        # "Invoice No" reading never matched any invoice's is left unpaired (see
        # doc_sets.assign_sets) and lands in its own set despite being the SAME invoice. An
        # invoice-scoped sheet must show each DISTINCT invoice once, not once per set that
        # happened to carry it - a duplicate row would tell the ERP there are two invoices
        # when there is one.
        from app.core.doc_sets import pairing_key

        key_to_serial: dict[str, int] = {}
        deduped: list[dict[str, str]] = []
        for k in sorted(per_set):
            key = pairing_key(per_set[k])
            if key is not None and key in key_to_serial:
                # The same invoice arriving in a second set: it keeps the serial its first
                # set was given, so both sets' line items point at the one INVOICES row.
                set_to_serial[k or 1] = key_to_serial[key]
                continue
            deduped.append(per_set[k])
            set_to_serial[k or 1] = len(deduped)
            if key is not None:
                key_to_serial[key] = len(deduped)
        if len(deduped) > 1:
            rows[SET_VALUES_KEY] = deduped

    # Every "...Address" field, wherever it landed above (job-level, per-row, or per-invoice-
    # set) - re-flowed to the ERP's own line width, not whatever width the source document
    # happened to print it at. One shared pass here reaches the live ERP automation's own
    # `fill` steps and the Excel workbook build alike, since both call this same function.
    for label in list(values):
        if "address" in label.lower():
            values[label] = _wrap_address_lines(values[label])
    for label in list(rows):
        if label in (LINE_SET_KEY, SET_VALUES_KEY):
            continue
        if "address" in label.lower():
            rows[label] = [_wrap_address_lines(v) for v in rows[label]]
    # ITEMS.InvSrNo must name a row that EXISTS on the INVOICES sheet. INVOICES writes one
    # row per invoice it actually prints, numbered by POSITION; the line items carried the raw
    # SET they came from, and a set index is not a position. They agree only by luck.
    #
    # Production 2026-11-25, MAA/SI/03999: the invoice sat in set 2 alone, so INVOICES printed
    # ONE row numbered 1 while all 22 items said InvSrNo 2. The ERP imported the invoice, found
    # no invoice 2 for the items to hang off, dropped every product and raised NO error - the
    # entry filed empty and the run reported ok.
    #
    # Runs for EVERY job, not only when dedupe fires: an empty set_to_serial means the sheet
    # prints a single row, so every line belongs to row 1 whatever set number it carries. A
    # first attempt at this lived inside `if len(per_set) > 1`, which is exactly the branch
    # this job never entered.
    line_sets = rows.get(LINE_SET_KEY)
    if isinstance(line_sets, list):
        def _serial(raw) -> str:
            try:
                return str(set_to_serial.get(int(raw) or 1, 1))
            except (TypeError, ValueError):
                return "1"
        rows[LINE_SET_KEY] = [_serial(s) for s in line_sets]

    for d in rows.get(SET_VALUES_KEY) or []:
        for label in list(d):
            if "address" in label.lower():
                d[label] = _wrap_address_lines(d[label])

    # A product-card group's "Add row" sets 2, 3, ... (Job.line_extra_sets - DEEC Details), one
    # list per line in the same order as every other column. Each set becomes its own row on
    # a line sheet that maps its fields (excel_entry._rows_for_plan). Added last, so nothing
    # above that walks the per-line labels ever meets it.
    extra = job.line_extra_sets or {}
    if line_keys and extra:
        per_line = [
            [s for lines in extra.values() if isinstance(lines, dict)
             for s in (lines.get(f"{k[0]}|{k[1]}") or []) if isinstance(s, dict)]
            for k in line_keys
        ]
        if any(per_line):
            rows[LINE_EXTRA_KEY] = per_line
    # A tenant on one shared party list (party_master_scope "tenant"): the picked importer's
    # branch details - "Party IEC", "Party Address 1", ... - for an ERP that takes them in
    # separate columns (eRoyal Impex). Every other tenant: nothing added, nothing looked up.
    # Never overwrites a real field of the same name.
    try:
        from app.core.party_master import detail_values

        for label, val in detail_values(db, job.tenant_id, values).items():
            values.setdefault(label, val)
    except Exception:  # noqa: BLE001 - details are extra columns; never stop an Excel for them
        logger.warning("party details not added for %s", job.id, exc_info=True)
    # Any tenant: the customs Branch Sl. No. inside the picked Party Branch ("CHENGALPATTU (0)" ->
    # "0"), for a column that wants the number (Live IMPEX ANNEXURE_C1 BranchSrNo). Only a column
    # naming "Party Branch Sl No" reads it; never overwrites a real field (app/core/party_standard.py).
    try:
        from app.core.party_standard import branch_sl_no_values

        for label, val in branch_sl_no_values(values).items():
            values.setdefault(label, val)
    except Exception:  # noqa: BLE001
        logger.warning("branch sl no not added for %s", job.id, exc_info=True)
    # Never an exchange rate into any ERP - the ERP's own automation takes the day's rate.
    from app.core.erp_never_sent import strip_values

    strip_values(values, rows)
    # Duty notifications per product line from the Product Master, for a Shipment Type whose duty
    # columns are mapped there; a line it does not know keeps today's values. app/core/product_duties.py
    if line_keys:
        try:
            _own = _product_duty_columns(db, job, group, line_keys, rows, job_fvs)
            if _own:
                rows[LINE_COLUMNS_KEY] = _own
        except Exception:  # noqa: BLE001 - the workbook then carries what it carried before
            logger.exception("job %s: duty notifications not taken from the Product Master", job.id)
    return values, rows


def _product_duty_columns(db: Session, job: Job, group, line_keys: list, rows: dict, job_fvs: list) -> list[dict]:
    """entry_values_and_rows' lines as product_duties.line_columns wants them."""
    from app.core.material_master import material_from
    from app.core.product_duties import line_columns

    key_label = _cth_key_label(db, job.group_id)

    def at(label: str, i: int) -> str:
        seq = rows.get(label)
        return (seq[i] or "").strip() if label and isinstance(seq, list) and i < len(seq) else ""

    lines = []
    for i in range(len(line_keys)):
        code, material = at(key_label, i), at("item_material_code", i)
        lines.append({"parts": [material_from(code or material, at("product_description", i)), code, material],
                      "cth": next((c for c in (at(label, i) for label in _CTH_LABELS) if c), "")})
    index = {k: i for i, k in enumerate(line_keys)}
    typed = set()
    for fv in job_fvs:
        new = (fv.corrected_value or "").strip()
        if new and new != (fv.extracted_value or "").strip():
            line = None if fv.row_index is None else index.get(((fv.set_index or 1), fv.row_index), -1)
            typed.add((fv.label_name, line))
    return line_columns(db, job, group, lines=lines, typed=typed)


def _script_steps_all(steps):
    """Every step of an ERP script, including those inside an if / else (then_steps /
    else_steps) and a per-row block (row_steps / end_steps) - the robot runs those too. The
    "has an upload step" checks looked at the top level only, so a script whose upload sits in
    both branches of an if / else (5WAY Eroyale: resubmit vs new job, 24 Dec 2026) was refused
    as having "no upload step at all". A script without nesting gives exactly its own steps."""
    for st in steps or []:
        if not isinstance(st, dict):
            continue
        yield st
        for key in ("then_steps", "else_steps", "row_steps", "end_steps"):
            yield from _script_steps_all(st.get(key))


class ExcelBuildFailed(Exception):
    """Raised by _build_job_excel when the workbook could not be built, or built empty - an
    operator-readable reason, never a bare exception."""


class ErpRulesFailed(ExcelBuildFailed):
    """A value would break an ERP column rule (app/core/erp_rules.py) - stopped BEFORE the ERP.
    `help` is the card the job screen shows (Fix -> box outlined in red)."""

    def __init__(self, message: str, help_: dict):
        super().__init__(message)
        self.help = help_


_FILL_MARK = " Correct in ERP (filled so no mandatory column was empty): "


def _note_auto_fills(job: Job, fills: list[str]) -> None:
    """Put this build's filled values on the job's Auto ERP note, replacing the last build's."""
    base = (job.auto_erp_note or "").split(_FILL_MARK)[0]
    job.auto_erp_note = (base + (_FILL_MARK + "; ".join(fills) + "." if fills else ""))[:8000] or None


def _build_job_excel(db: Session, job: Job, out_dir=None, *, ignore_edited: bool = False,
                     check_rules: bool = False) -> Path:
    """Build this job's ERP-import workbook fresh from its CURRENT extracted values.

    The same build complete_job's Excel-entry path already uses (see entry_uploads below),
    factored out so GK2's final approval and the "Download as Excel" button go through the
    identical logic rather than two copies that could drift apart. Written to its own
    `job_excel/{job.id}/` folder by default so a fresh download always reflects the job's
    latest data rather than serving a stale copy from wherever a browser-automation run last
    happened to write one.

    AN EMPTY WORKBOOK MUST NOT REACH THE ERP (see complete_job) - refused here BEFORE the
    build, not after, since a genuinely empty result is a decided outcome, not a build error.
    """
    from app.core.excel_entry import build_for_job

    grp = db.get(TemplateGroup, job.group_id)
    if grp is None or (grp.entry_mode or "fields") != "excel":
        raise ExcelBuildFailed("This job's template is not set up for Excel entry.")
    # Edited in the app and saved: that copy is the job's workbook until it is reset
    # (app/core/erp_excel_edit.py) - for the download and the real ERP import alike.
    from app.core.erp_excel_edit import edited_file, use_edited_or_build

    if not ignore_edited and edited_file(job.id) is not None:
        target = Path(out_dir) if out_dir else Path(get_settings().uploads_dir) / "job_excel" / job.id
        return use_edited_or_build(job.id, target, lambda: None)
    # The template's columns plus the conversions its ERP column rules call for ("POLAND" ->
    # "PL" on a country-code column) - app/core/erp_rules.py.
    from app.core.erp_rules import effective_config

    cfg = effective_config(grp)
    # Fixed value skills: the job's fields once more (the branch is surely known now, and a value
    # changed since extraction reaches this unsent job), and the Excel-only columns on this build's
    # copy of the config. app/core/fixed_value_skills.py
    from app.core import fixed_value_skills as _fvs

    _fvs.safe_apply_to_job(db, job, force=True)
    try:
        cfg, _fv_cols = _fvs.apply_to_config(db, job, cfg)
    except Exception:  # noqa: BLE001 - a skill problem never stops the ERP Excel
        logger.warning("fixed value skills not applied to the Excel of %s", job.id, exc_info=True)
    values, rows = entry_values_and_rows(db, job)
    # Skill Studio phase 7: approved skills set their values in THIS WORKBOOK (the job keeps what was
    # read; a value the operator corrected by hand wins) - only for a customer the Cargora team
    # switched on (Tenant.skills_apply_enabled, off for everyone by default). app/core/skill_apply.py
    try:
        from app.core.skill_apply import apply_to_values

        with db.begin_nested():
            apply_to_values(db, job, values)
    except Exception:  # noqa: BLE001 - a skill problem never stops the ERP Excel
        logger.warning("skills not applied to %s", job.id, exc_info=True)
    try:                                       # a fixed value skill wins over an older default-value skill
        _fvs.apply_to_values(db, job, values)
    except Exception:  # noqa: BLE001
        logger.warning("fixed value skills not applied to the values of %s", job.id, exc_info=True)
    # Auto ERP Submission: no mandatory ERP column may go out empty (app/core/auto_erp_complete.py).
    # Only the workbook gets the filled values; the job keeps what was read, and the note lists
    # every one for the customer to correct in the ERP.
    if getattr(job, "auto_erp_submitted", False):
        from app.core.auto_erp_complete import complete_for_erp

        values, rows, fills = complete_for_erp(db, job, cfg, values, rows)
        _note_auto_fills(job, fills)
    # Going to the ERP: a value it would refuse stops here, before the run (downloads and the
    # in-app Excel view still build, so the operator can see what is wrong).
    if check_rules:
        from app.core.erp_rules import pre_check, summary

        help_ = pre_check(db, job, values, rows)
        if help_:
            raise ErpRulesFailed(summary(help_), help_)
        try:                                   # self-healing level 3: say which approved fixes go out
            from app.core.value_fixes import applied_note

            _fix_note = applied_note(db, job, values, rows)
            if _fix_note:
                db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                                stage="ERP Submission", note=_fix_note[:1000]))
        except Exception:  # noqa: BLE001
            logger.exception("value fix note failed for %s", job.id)
    filled, mapped = _column_fill(cfg, values, rows)
    if mapped and not filled:
        raise ExcelBuildFailed(
            f"Every one of the {mapped} mapped columns is empty, so the import spreadsheet "
            "would have no data in it. Check the job's extracted values before trying again."
        )
    tpl_dir = Path(get_settings().uploads_dir) / "excel_templates" / grp.id
    tpl = (next((p for p in tpl_dir.glob("template.*")), None)
          if cfg.get("source") == "template" else None)
    target_dir = Path(out_dir) if out_dir else Path(get_settings().uploads_dir) / "job_excel" / job.id
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        return build_for_job(cfg, values, rows, target_dir, tpl, name_as=job.reference or job.id)
    except ExcelBuildFailed:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ExcelBuildFailed(f"The import spreadsheet could not be built: {exc}") from exc


def entry_uploads(db: Session, job: Job, values: dict, rows: dict, out_dir, steps=None) -> dict:
    """{name: path on disk} for every `upload` step - the operator's documents AND, for an
    Excel-entry customer, the workbook built from THIS job.

    The Entry Browser passed nothing at all, so `excel_import` did not exist, step 20 had no
    file to attach, the ERP's import popup stayed open with "No file chosen", and every step
    after it failed against a dimmer it could not get past. The workbook was never the problem
    - nobody was building it for that path.
    """
    from pathlib import Path as _P

    up_map: dict[str, str] = {}
    for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
        if not jd.file_path:
            continue
        tdoc = (db.get(TemplateDocument, jd.template_document_id)
                if jd.template_document_id else None)
        for key in filter(None, (tdoc.name if tdoc else None, _P(jd.file_path).name)):
            up_map.setdefault(str(key), str(jd.file_path))
    grp = db.get(TemplateGroup, job.group_id)
    if grp is not None and (grp.entry_mode or "fields") == "excel":
        from app.core.erp_rules import effective_config
        from app.core.excel_entry import build_for_job

        cfg = effective_config(grp)
        tpl_dir = _P(get_settings().uploads_dir) / "excel_templates" / grp.id
        tpl = (next((x for x in tpl_dir.glob("template.*")), None)
               if cfg.get("source") == "template" else None)
        from app.core.erp_excel_edit import use_edited_or_build

        book = use_edited_or_build(job.id, _P(out_dir), lambda: build_for_job(
            cfg, values, rows, _P(out_dir), tpl, name_as=job.reference or job.id))
        up_map.setdefault("excel_import", str(book))
        up_map.setdefault(book.name, str(book))
        # The file is now named after the job, but a step recorded before that still asks for
        # the TEMPLATE's file name. Keep answering to it, or every existing recording stops
        # finding its own workbook the moment this ships.
        if cfg.get("file_name"):
            up_map.setdefault(str(cfg["file_name"]), str(book))
    from app.core import job_papers

    job_papers.prepare(db, job, steps, up_map, values, out_dir)
    return up_map


class _UnionFind:
    """Plain disjoint-set over a fixed collection of ids - groups custom fields linked by
    paired_custom_field_id/sync_field_ids into connected components, treating every link as
    undirected (a link declared by either side joins both), so a chain of several related
    fields collapses into one group regardless of which one named which."""

    def __init__(self, ids):
        self._parent = {i: i for i in ids}

    def find(self, i):
        if i not in self._parent:
            self._parent[i] = i
        root = i
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[i] != root:
            self._parent[i], i = root, self._parent[i]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[ra] = rb


def _show_if_hidden(db: Session, job: Job) -> tuple[set, set, set]:
    """Fields hidden on this job by their `show_if` (app/core/show_if.py): (mark ids hidden on
    every line / the whole job, job-level custom field ids hidden, {(custom field id, set,
    row)} per-row custom field slots hidden). Hidden fields are never required."""
    from app.core.show_if import met
    from app.models.custom_field import CustomField

    marks = [m for m in db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
             .filter(TemplateDocument.group_id == job.group_id, FieldMark.show_if.isnot(None)).all() if m.show_if]
    cfs = [c for c in db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                                   CustomField.show_if.isnot(None)).all() if c.show_if]
    if not marks and not cfs:
        return set(), set(), set()
    by_label: dict[str, list] = {}
    for f in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all():
        by_label.setdefault(f.label_name, []).append(
            (f.row_index, f.set_index or 1,
             (f.corrected_value if f.corrected_value is not None else f.extracted_value) or ""))

    def anywhere(cond) -> bool:
        return met(cond, [v for _r, _s, v in by_label.get(cond["field"], [])])

    hidden_marks = {m.id for m in marks if not anywhere(m.show_if)}
    hidden_cfs = {c.id for c in cfs if not c.per_row and not anywhere(c.show_if)}
    hidden_rows = set()
    for c in cfs:
        if c.per_row:
            rows = {(r, st) for r, st, _v in by_label.get(c.label_name, []) if r is not None}
            for r, st in rows:
                here = [v for rr, ss, v in by_label.get(c.show_if["field"], []) if rr == r and ss == st]
                if not met(c.show_if, here):
                    hidden_rows.add((c.id, st, r))
    return hidden_marks, hidden_cfs, hidden_rows


def _unanswered_operator_fields(db: Session, job: Job) -> list[str]:
    """Labels of ask_operator fields this job still needs the operator to confirm."""
    from app.models.custom_field import CustomField

    # Flagged fields come from two places: boxes drawn on a document, and custom tags that
    # appear on no document at all (the insurance percentage). Both must be checked — an
    # early return here would silently skip the second kind.
    # Only MANDATORY asked fields block the job. An optional one is still shown to the
    # operator and still asked for, but a value they genuinely do not have yet — an IGM
    # number the shipping line has not issued — must never hold the entry hostage.
    asked_marks = {
        m.id: m.label_name
        for m in db.query(FieldMark)
        .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
        .filter(
            TemplateDocument.group_id == job.group_id,
            FieldMark.ask_operator.is_(True),
            FieldMark.ask_operator_required.is_(True),
        )
        .all()
    }
    asked_custom_rows = db.query(CustomField).filter(
        CustomField.group_id == job.group_id,
        CustomField.ask_operator.is_(True),
        CustomField.ask_operator_required.is_(True),
    ).all()
    asked_customs = {c.id: c.label_name for c in asked_custom_rows if not getattr(c, "per_row", False)}
    # A per-row field is not one question but N. Line 7 being filled says nothing about line 8,
    # so each slot is checked on its own and named individually when it is missing.
    per_row_ids = {c.id: c.label_name for c in asked_custom_rows if getattr(c, "per_row", False)}
    # A field hidden by its `show_if` on this job (DBK fields when no line's Scheme Code is 19 /
    # 21 / RD) is not asked at all - see _show_if_hidden.
    hidden_marks, hidden_cfs, hidden_rows = _show_if_hidden(db, job)
    # Nor is the waybill's data on a job with no real waybill - app/core/waybill_fields.py.
    from app.core.waybill_fields import optional_on_this_job
    waybill_optional = optional_on_this_job(db, job, db.get(TemplateGroup, job.group_id))
    asked_marks = {k: v for k, v in asked_marks.items() if k not in hidden_marks and k not in waybill_optional}
    asked_customs = {k: v for k, v in asked_customs.items() if k not in hidden_cfs and k not in waybill_optional}
    # A LOOKUP field answers itself. Its value comes from the customer's own reference sheet,
    # which is more authoritative than anything an operator would type - so requiring them to
    # retype it to "confirm" it is busywork that blocks the entry. It held up this very job:
    # the screen showed the CTH and RITC on all fourteen lines, filled from the dump, while
    # Submit refused because no CORRECTED value had been saved on them.
    self_filling = {c.id for c in asked_custom_rows if getattr(c, "kind", "") == "lookup"}
    # "Dump CTH Number" / "Document CTH" / "CTH" (paired_custom_field_id and sync_field_ids -
    # see CustomField's own docstrings) are three separate ways of answering the SAME real
    # question for one line, not three independent questions. Found live: an operator typed
    # the code straight into "CTH" (bypassing the "Dump CTH Number"/"Document CTH" picker
    # entirely, since neither had a usable value), and Submit still refused, demanding "Dump
    # CTH Number" - a field whose own value nothing had touched, even though the real answer
    # for this line plainly existed. Confirmed with the user: any ONE of a linked group having
    # a value is enough for every member of that group, on that same line - built from the
    # existing pairing/sync relationships already on these fields (undirected: a link declared
    # by either side joins both), not hardcoded to this one named trio, so it covers any other
    # template with the same shape.
    all_per_row = db.query(CustomField).filter(
        CustomField.group_id == job.group_id, CustomField.per_row.is_(True),
    ).all()
    link_groups = _UnionFind([c.id for c in all_per_row])
    for c in all_per_row:
        if c.paired_custom_field_id:
            link_groups.union(c.id, c.paired_custom_field_id)
        for sync_id in (c.sync_field_ids or []):
            link_groups.union(c.id, sync_id)
    # The OTHER half of a picker pairing - "Document CTH", read straight off whatever the
    # supplier happened to print on the invoice - is a CANDIDATE for the group's answer, not
    # the answer itself, and nothing exports it: for every live template the entry sheet's CTH
    # column reads "Dump CTH Number" and its RITC column reads the sync target. So a document
    # reading nobody ever picked leaves BOTH of those columns blank.
    #
    # Letting it answer for the whole group is what allowed a job to be approved, and filed,
    # with no tariff heading on the line at all: the operator never ticked either box, and
    # Submit raised nothing because the document had printed a code somewhere on the page.
    # Picking it is one click, and that click is the whole point of the picker.
    #
    # Only the paired candidate is held back. A code typed straight into CTH still answers for
    # the group, which is the case this grouping was built for in the first place.
    candidate_only = {c.paired_custom_field_id for c in all_per_row if c.paired_custom_field_id}
    # The sync TARGET - the big "CTH" box the picker feeds, and the one an operator types into
    # when neither source is right - has to carry its OWN value. It is what the entry sheet's
    # second code column reads, and letting a sibling answer for it meant a line could be
    # approved with that box visibly empty on screen. Asked for directly: "the bigger CTH field
    # should not submit empty."
    #
    # Its siblings may still lean on the group. That is what keeps the dump sheet's own lookup
    # from having to be retyped by hand to "confirm" a code more authoritative than anything
    # the operator would type.
    sync_targets = {sid for c in all_per_row for sid in (c.sync_field_ids or [])}
    # Indian Customs Tariff (only when the template has it on): unconfirmed suggestions and
    # codes outside the tariff - see app/core/customs_tariff_jobs.submit_problems.
    from app.core.customs_tariff_jobs import submit_problems as tariff_problems

    if not asked_marks and not asked_customs and not per_row_ids:
        return tariff_problems(db, job)

    # A field counts as answered once the operator has saved a corrected value on it.
    corrected = db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.corrected_value.isnot(None)
    ).all()
    answered_marks = {fv.mark_id for fv in corrected if fv.mark_id}
    answered_customs = {fv.custom_field_id for fv in corrected if fv.custom_field_id}
    # ... and a job-level lookup counts the same way
    for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.custom_field_id.in_(list(self_filling) or [""])).all():
        if (fv.value or fv.extracted_value or "").strip():
            answered_customs.add(fv.custom_field_id)

    # A field never ask_operator at all (e.g. "Document CTH", read straight off the document,
    # nobody is ever asked to confirm it) is just as trusted without a correction as a lookup
    # field is - its own reading is the final word either way.
    trusted_without_correction = self_filling | {c.id for c in all_per_row if not c.ask_operator}

    def _effective_answer(fv: "JobFieldValue") -> str:
        ans = (fv.corrected_value or "").strip()
        if not ans and fv.custom_field_id in trusted_without_correction:
            ans = (fv.value or fv.extracted_value or "").strip()
        return ans

    unanswered_rows: list[str] = []
    charge_rows: set = set()        # a charge printed among an import's goods does not go to the ERP: no CTH to ask
    if per_row_ids and (getattr(db.get(TemplateGroup, job.group_id), "mode", "") or "").lower().endswith("import"):
        from app.core.entry_checks import charge_lines

        charge_rows, _ = charge_lines(db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None)).all())
    if per_row_ids:
        all_per_row_ids = {c.id for c in all_per_row}
        # Every linked group's own answer, per line - including a member outside per_row_ids
        # (never itself ask_operator, like "Document CTH") whose reading still counts as the
        # group's real answer. See the comment on link_groups above for why groups exist at all.
        group_answer_by_row: dict[tuple, str] = {}
        for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.custom_field_id.in_(list(all_per_row_ids)),
            JobFieldValue.row_index.isnot(None),
        ).all():
            ans = _effective_answer(fv)
            if ans and fv.custom_field_id not in candidate_only:
                key = (link_groups.find(fv.custom_field_id), fv.row_index)
                group_answer_by_row.setdefault(key, ans)

        for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.custom_field_id.in_(list(per_row_ids)),
            JobFieldValue.row_index.isnot(None),
        ).order_by(JobFieldValue.row_index).all():
            if (fv.custom_field_id, fv.set_index or 1, fv.row_index) in hidden_rows \
                    or (fv.set_index or 1, fv.row_index) in charge_rows:
                continue
            answered = _effective_answer(fv)
            if not answered and fv.custom_field_id not in sync_targets:
                answered = group_answer_by_row.get(
                    (link_groups.find(fv.custom_field_id), fv.row_index), "")
            if not answered:
                unanswered_rows.append(f"{per_row_ids[fv.custom_field_id]} (line {fv.row_index})")

    # Insurance Rate (%) / Insurance Amount are a pair (see InsuranceModeField in
    # JobRunPage.tsx, and entry_values_and_rows's own identical exclusivity enforcement) -
    # only whichever one "insurance_mode" names is ever meant to be filled in. Left
    # unexcluded here, the untouched OTHER half - still ask_operator_required, never
    # corrected - permanently blocked Submit Entry even after the operator picked a mode
    # and filled in exactly the one field that mode calls for. Before a mode is picked at
    # all (blank), both correctly stay required - there is genuinely no value anywhere yet.
    insurance_mode_fv = (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "insurance_mode",
                JobFieldValue.row_index.is_(None))
        .first()
    )
    insurance_mode = (
        (insurance_mode_fv.corrected_value if insurance_mode_fv else None)
        or (insurance_mode_fv.extracted_value if insurance_mode_fv else None)
        or ""
    ).strip()
    if insurance_mode != "amount":
        # Nobody chose (or Rate was ticked): a rate that is already there IS the choice - the ERP entry reads it so too
        # (entry_values_and_rows). Asking a person to tick it only held the job up (RD-0028).
        pair = {label: cid for cid, label in asked_customs.items()
                if label in ("insurance_percentage", "insurance_amount")}
        filled = {fv.label_name for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
            JobFieldValue.label_name.in_(("insurance_percentage", "insurance_amount"))).all()
            if (fv.value or "").strip()}
        if filled == {"insurance_percentage"} or (insurance_mode and "insurance_percentage" in filled):
            answered_customs.update(pair.values())
    if insurance_mode in ("percentage", "amount"):
        other_label = "insurance_amount" if insurance_mode == "percentage" else "insurance_percentage"
        other_id = next((cid for cid, label in asked_customs.items() if label == other_label), None)
        if other_id is not None:
            answered_customs.add(other_id)

    return (
        [label for mid, label in asked_marks.items() if mid not in answered_marks]
        + [label for cid, label in asked_customs.items() if cid not in answered_customs]
        + unanswered_rows
        + tariff_problems(db, job)
    )


def learn_unscripted_alerts(db: Session, script, alerts: list[dict] | None) -> int:
    """Write every alert a real run met that no step covered into the script itself.

    Each becomes an "if this alert comes" step (a `dialog` step with is_optional - see
    browser.is_alert_rule), placed right after the step it fired during, answering with the
    button the run's default actually pressed. From then on a Super Admin can open the script and
    change that button; whenever the alert appears again it gets their choice, and when it does
    not appear the step does nothing. An alert already covered by a dialog step with matching
    wording is never added twice. Does not commit. Returns how many steps were added.
    """
    from sqlalchemy.orm.attributes import flag_modified

    from app.core.browser import alert_text_matches

    if script is None or not alerts:
        return 0
    steps = list(script.steps or [])
    added = 0
    # Highest position first, so inserting one never moves where a later one belongs.
    for alert in sorted(alerts, key=lambda a: a.get("during_step") or 0, reverse=True):
        message = (alert.get("message") or "").strip()
        if not message:
            continue
        if any(st.get("action") == "dialog" and (st.get("description") or "").strip()
               and alert_text_matches(st.get("description"), message) for st in steps):
            continue
        at = min(max(int(alert.get("during_step") or 0) + 1, 0), len(steps))
        steps.insert(at, {
            "action": "dialog",
            "value": "dismiss" if alert.get("answer") == "dismiss" else "accept",
            "description": message,
            "dialog_type": alert.get("type") or "alert",
            "is_optional": True,
            "auto_added": True,
        })
        # The checkpoint is stored by position - keep it on the same step.
        if script.checkpoint_index is not None and at <= script.checkpoint_index:
            script.checkpoint_index += 1
        added += 1
    if added:
        script.steps = steps
        flag_modified(script, "steps")
        logger.info("ERP script %s: added %s 'if this alert comes' step(s) from a real run",
                    script.id, added)
    return added


# The prefix every "the ERP gave this job a different number" JobEvent carries, so the
# notification bell can find them again without a column of its own (see
# app/api/v1/notifications.py, kind "renumbered").
RENUMBER_NOTE = "ERP job number changed"


_END_SCREENSHOTS = ("erp_success_screenshot", "erp_failure_screenshot")


def _drop_end_screenshots(job: Job) -> None:
    """A job with its ERP job number shows no end-of-run ERP picture - the user's rule
    (5 Dec 2026): "once job no got means no screenshot; no job no means failed, show the
    screenshot". The number is the proof. A failed job keeps its pictures (where it stopped)."""
    if any(k in (job.erp_captured or {}) for k in _END_SCREENSHOTS):
        job.erp_captured = {k: v for k, v in job.erp_captured.items() if k not in _END_SCREENSHOTS}


def _adopt_erp_job_no(db: Session, job: Job, erp_job_no: str,
                      previous_job_no: str | None = None) -> None:
    """Move the job's reference onto the number the ERP actually gave this run.

    A job's reference starts as a placeholder ("JOB-7F3A9C" - see generate_job_no()) and is
    promoted to the ERP's own job number the first time an entry succeeds: from then on that
    number IS the job's identity everywhere - the page title, the Jobs list, the Entry
    Browser, the E-Docket's "JOB No." field, which all read this one value.

    A RERUN does not reuse the old number. The ERP files a brand new entry with a brand new
    job number, and until now nothing moved the reference onto it: the promotion only ever
    fired on an untouched placeholder, so a job that had already been submitted once kept
    showing the number of the entry it was re-run to replace. Live, 2026-11-25:
    MAA/SI/03999/26-27 was re-run, the ERP filed it as MAA/SI/04008/26-27, and every screen
    still said 03999 - including the one the operator uses to find the entry in SOFTLINK.

    Only ever moves a reference WE set. Two cases qualify:

      * an untouched placeholder - nobody has named this job yet;
      * the number the previous run read back off the ERP - we put it there, so it is ours
        to move.

    A reference a person typed is left exactly as it is, which is the rule the placeholder
    check already encoded and the reason `previous_job_no` is passed in rather than guessed.

    The change is written to the job's history as well, which is what puts it on the bell.
    """
    old = (job.reference or "").strip()
    if not erp_job_no or old == erp_job_no:
        return
    placeholder = bool(re.fullmatch(r"JOB-[0-9A-F]{6}", old))
    if not placeholder and old != (previous_job_no or "").strip():
        # Somebody's own label for this job. Not ours to rename.
        return
    job.reference = erp_job_no
    if placeholder:
        # The first real number this job has ever had. Nothing "changed" - the placeholder was
        # never a number anyone went looking for - and announcing it on every single job would
        # make the bell useless. The "Submitted to ERP" notification already covers this.
        return
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                    note=f"{RENUMBER_NOTE}: {old} → {erp_job_no}"))


def persist_run_outcome(db: Session, job: Job, script, result: dict,
                        operator_id: str | None = None) -> dict:
    """Write down what an ERP run did, and decide the job's status from it.

    ONE implementation, because there are two ways to run an entry and they must leave the job
    in the same state. Submit went through this; the Entry Browser's live rerun went through
    nothing at all - it drove the whole entry, watched it finish, and wrote NOTHING back. So a
    rerun could complete all thirty steps, render the ERP's checklist on screen, and the job
    still read "failed" on both the admin and the operator screen, with no log, no captured
    reference, nothing for the operator to look at. Anything that runs an entry calls this.

    Returns the `erp_*` fields to hang on the response; the caller refreshes and builds its own
    detail, because the two callers return different shapes.
    """
    # Alerts the ERP raised that the script never covered - written into the script so a
    # person can choose their button from now on. Never allowed to fail the run's own record.
    try:
        learn_unscripted_alerts(db, script, result.get("unscripted_alerts"))
    except Exception:  # noqa: BLE001
        logger.exception("could not add the run's unscripted alerts to script %s",
                         getattr(script, "id", None))
    # The reference the ERP generated (Bill of Entry number / acknowledgement) is the only
    # durable proof the entry happened on their side. Kept even on a failed or duplicate
    # outcome - a run that got far enough to read it is exactly when it is needed.
    # Read BEFORE the new run overwrites it: this is how _adopt_erp_job_no knows the
    # reference on the job is one WE put there (and may move) rather than a label a person
    # typed (which it must leave alone).
    previous_job_no = ((job.erp_captured or {}).get("ERP_Job_No") or {}).get("value", "").strip()
    before_run = dict(job.erp_captured) if isinstance(job.erp_captured, dict) else {}
    if result.get("captured"):
        job.erp_captured = {k: v for k, v in result["captured"].items() if v}
    # A resubmit that stopped early reads nothing back, but the job is still that ERP job: without its
    # number the next try would go "+ New" and file the shipment twice (5WAY job 290, 2 Jan 2027).
    from app.core.erp_resubmit import keep_erp_identity

    kept_job_no = keep_erp_identity(job, script, before_run, ok=result.get("status") == "ok")
    # A picture of where a FAILED run actually stopped, persisted the same way a successful
    # run's own screenshot already is (captured["erp_success_screenshot"], written to disk
    # by browser.py itself) - without this, the screen a failure happened on only ever
    # existed in the single response that fired the run. The operator sees a text reason
    # ("stuck too long", "Invalid Data Found") on every later visit, with no way to tell
    # WHAT was actually on screen when it stopped, unlike a successful run's own
    # screenshot, which survives every reload. Skipped for a clean "ok" outcome - that one
    # already gets its own picture from browser.py, and writing a second, redundant file
    # for every successful run would be pure waste.
    if result.get("screenshot") and result.get("status") != "ok":
        import base64

        shot_dir = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
        try:
            shot_dir.mkdir(parents=True, exist_ok=True)
            png_path = shot_dir / "erp-failure.png"
            png_path.write_bytes(base64.b64decode(result["screenshot"]))
            job.erp_captured = {
                **(job.erp_captured or {}),
                "erp_failure_screenshot": {
                    "label": "Where the ERP entry stopped",
                    "value": "",
                    "kind": "image",
                    "description": "What the ERP was showing when the entry failed.",
                    "file": png_path.name,
                    "usage": "both",
                },
            }
        except Exception:  # noqa: BLE001 — a picture must never fail a run
            logger.exception("could not save the failure screenshot for job %s", job.id)
    # A job number means the job is saved in the ERP - the user's rule (5 Dec 2026): "once it got
    # job no it is completed, return as submitted". The scripts read the number right after Save,
    # so a run that then stops on a later extra screen (Standard Documents / CheckList, the print
    # tabs) has still done its job - before this it read "Failed", and a Retry filed a duplicate.
    # Only THIS run's own capture counts: a number left over from an earlier run proves nothing.
    run_job_no = re.sub(r"\s+", "", str(((result.get("captured") or {}).get("ERP_Job_No") or {})
                                        .get("value") or "")).upper()
    # Except an entry the ERP itself says is EMPTY: the number is there, the goods are not. MAA/AI/39695 read
    # "Completed" with a blank checklist (RD-0041, 29 Dec 2026) - it stays Failed, and its reason names the
    # empty entry to delete in the ERP before Retry.
    from app.core.browser import EMPTY_ENTRY_MARK

    empty_entry = EMPTY_ENTRY_MARK in (result.get("reason") or "")
    if empty_entry and _ERP_JOB_NO_RE.fullmatch(run_job_no):
        result = {**result, "reason": f"{run_job_no}: {result['reason']}"}
    if result.get("status") in ("failed", "error", "duplicated", "stopped") \
            and _ERP_JOB_NO_RE.fullmatch(run_job_no) and not empty_entry:
        later = result.get("reason") or "a later step did not finish"
        result = {**result, "status": "ok", "failed_field": None, "failed_value": None,
                  "rejection_text": None, "ai_diagnosis": None,
                  "reason": f"Saved in the ERP as {run_job_no}. A step after the save did not "
                            f"finish ({later}) - the job itself is in the ERP, nothing to re-run."}
    # PERSIST the run, don't just return it. The operator needs the rejected field to survive a
    # page reload: that is what gets highlighted in red so they can correct it and re-run.
    # Everything except the screenshot is stored (a base64 PNG per run per job would bloat the
    # table; it is still returned for the immediate view) - the image itself now is too, just
    # as a file rather than inline, exactly like the success screenshot already was.
    job.erp_status = result.get("status")
    job.erp_reason = result.get("reason")
    job.erp_diagnosis = result.get("ai_diagnosis")
    job.erp_final_url = result.get("final_url")
    job.erp_failed_field = result.get("failed_field")
    job.erp_failed_value = result.get("failed_value")
    job.erp_log = result.get("log")
    # The ERP refused the Excel import: turn its table into "which box, what to type" so the
    # operator can fix it alone. Never allowed to break the run's own record.
    job.erp_help = None
    if result.get("rejection_text") and result.get("status") != "ok":
        try:
            from app.core.erp_rejection import build_help

            job.erp_help = build_help(db, job, result["rejection_text"])
        except Exception:  # noqa: BLE001
            logger.exception("job %s: could not explain the ERP's import rejection", job.id)
        # ...and remember a rule for each refused column, so the same refusal can be stopped
        # before the ERP next time (Super Admin > ERP Column Rules > Suggested).
        if job.erp_help:
            try:
                from app.core.erp_rules import record_suggestions

                record_suggestions(db, job, job.erp_help)
            except Exception:  # noqa: BLE001
                logger.exception("job %s: could not record ERP rule suggestions", job.id)
    # The ERP's own screen refused a value, so there is no "Invalid Data Found" table to
    # read - but the operator still deserves words, not 'puOrgAddress$ddlCodeTop'. Same card.
    if job.erp_help is None and job.erp_failed_field and result.get("status") != "ok":
        try:
            from app.core.erp_rejection import build_field_help

            job.erp_help = build_field_help(
                db, job, job.erp_failed_field, job.erp_failed_value or "",
                erp_field=(result.get("failed_steps") or [""])[0] or "",
                reason=job.erp_reason or "")
        except Exception:  # noqa: BLE001 - never let the explanation break the run's record
            logger.exception("job %s: could not explain the ERP field rejection", job.id)
    db.commit()

    erp = {
        "erp_status": job.erp_status,
        "erp_captured": job.erp_captured,
        "erp_final_url": job.erp_final_url,
        "erp_log": job.erp_log,
        "erp_screenshot": result.get("screenshot"),
        "erp_reason": job.erp_reason,
        "erp_failed_field": job.erp_failed_field,
        "erp_failed_value": job.erp_failed_value,
        "erp_diagnosis": job.erp_diagnosis,
        "erp_help": job.erp_help,
    }
    status = result.get("status")

    def _report(reason: str, details: str) -> None:
        from app.models.job_failure import JobFailureReport

        db.add(JobFailureReport(
            tenant_id=job.tenant_id, job_id=job.id,
            operator_id=operator_id or job.assigned_operator_id,
            job_reference=job.reference,
            erp_url=getattr(script, "url", "") or "",
            reason=reason, details=details[:4000], status="open"))

    # A job can reach this function through the REGULAR entry screen (any authorized role,
    # including a Super Admin running the live entry directly) after an EARLIER, unrelated
    # GK2 attempt already left job.gk2_status on "failed" or "submitted" - _outer_status()
    # checks gk2_status FIRST, before job.status, so that stale value would otherwise keep
    # showing "Failed" (or mask a fresh failure behind an old "AI - ERP Submitted") forever,
    # no matter what THIS run just achieved. _run_gk2_submission's own wrapper sets gk2_status
    # again right after calling this function based on the fresh outcome, so clearing it here
    # unconditionally is harmless for that caller and is exactly what the regular caller needs.
    job.gk2_status = None
    if status == "already_submitted":
        # The ERP said a job for this importer + invoice already exists, and the script pressed
        # Cancel there (an end_run step) - nothing was entered. Its own outcome, on the user's
        # call (2026-12-14): not Failed, not Submitted - "Job Already Exists", reason = the
        # ERP's message. The job stays out of the ERP queue; nothing to retry.
        job.status = "extracted"
        job.gk2_status = "already_submitted"
        job.stage_override = None
        db.commit()
        return erp
    if status in ("error", "failed", "duplicated"):
        # "duplicated" used to be its own status ("the form locked after entry - the record
        # already exists - not a failure") - confirmed with the user this should not be its
        # own outcome: the job should read as just Completed or Failed, based on what the full
        # script run actually achieved, same as any other run. Folded in here so a job the ERP
        # already had behaves exactly like any other failed entry - same Super Admin report,
        # same "Failed" badge, same Retry & Proceed / Rerun job button - rather than being a
        # third, retry-less dead end (found live: a job reaching "duplicated" via the regular
        # entry screen, not through GK2, had no way to be resubmitted at all).
        # Don't complete. Raise a report to the Super Admin inbox and surface it to the operator.
        failed_steps = result.get("failed_steps") or []
        parts = []
        if failed_steps:
            parts.append("Failed steps: " + "; ".join(str(s) for s in failed_steps))
        parts.append("Log:")
        parts += [str(x) for x in (result.get("log") or [])]
        _report(result.get("reason") or "The web-entry could not be completed.",
                "\n".join(parts))
        job.status = "failed"
        job.stage_override = None
        db.commit()
        return erp
    # An override says where a job is WAITING. It has just finished one way or another, so
    # there is nothing left to wait on - and leaving it behind is what made a completed job
    # read "ERP Entry".
    job.stage_override = None
    erp_job_no = ((job.erp_captured or {}).get("ERP_Job_No") or {}).get("value", "").strip()
    # Only two outcomes exist, on the user's own explicit rule: "AI - ERP Submitted" means the
    # submission succeeded AND a job number was generated; anything else is "Failed" - no
    # third, in-between state. Found live (JOB-AF9B0B, JOB-6B2F53): the script can reach its
    # own last recorded step - and so report "ok" - while the real ERP screen on show was an
    # "Invalid Data Found" validation popup, or an unrelated Excel import/export dialog, never
    # the genuine success confirmation. Reaching the end of the script is not proof anything
    # was actually entered; only a real captured job number is.
    if not erp_job_no or kept_job_no:  # a number kept from an earlier run is no proof of THIS one
        _report(
            result.get("reason") or "The ERP run finished without ever producing a job number.",
            "The script reported "
            + repr(status)
            + " but no ERP job number was captured - treated as a failure.\nLog:\n"
            + "\n".join(str(x) for x in (result.get("log") or [])),
        )
        job.status = "failed"
        db.commit()
        return erp
    job.status = "completed"
    # Every completed job now waits on the SAME explicit Verify press as a GK2/AI submission
    # does, regardless of which screen actually did the ERP entry - confirmed with the user
    # (2026-11-03): a job must land on ERP Submitted Jobs first and move to ERP Verified Jobs
    # ONLY when a human presses Verify, never automatically just because an operator ran the
    # direct entry screen themselves. Setting ai_submitted_at here is the entire mechanism -
    # _job_category/_category_condition already read "ai_submitted_at set, erp_verified_at
    # not" as "submitted", so this alone is enough; nothing else needs to change.
    if job.ai_submitted_at is None:
        job.ai_submitted_at = datetime.now(timezone.utc)
    # The ERP's own job number IS this job's identity from here on - for a first submission
    # (promoting the placeholder) and equally for a RERUN, which the ERP files under a new
    # number every time. See _adopt_erp_job_no for which references it will and will not move.
    _adopt_erp_job_no(db, job, erp_job_no, previous_job_no)
    _drop_end_screenshots(job)
    erp["erp_captured"] = job.erp_captured
    erp["erp_screenshot"] = None
    db.commit()
    return erp



@router.post("/jobs/{job_id}/complete", response_model=JobDetailOut)
def complete_job(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Submit Entry: replay the template's ERP script into the real ERP with this job's
    extracted values, then mark the job completed on success."""
    from app.core.browser import play_steps
    from app.core.process_role import runs
    from app.core.erp_script_pick import script_for
    from app.models.erp_script import ErpScript

    job = _load_job(db, job_id, scope, user)
    # Split servers: this endpoint drives Chrome INSIDE the request, so it can only run where ERP
    # entries run. The screen has not called it since early Nov 2026 (every entry goes through
    # Final Approve -> the ERP queue); refuse plainly rather than run a browser on the web server.
    if not runs("erp"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Use Final Submit - the entry is made by the ERP server.")
    if job.status != "extracted":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run extraction before submitting the entry.")
    # Fields the Super Admin ticked as "ask the operator" must be answered on THIS job
    # before anything is entered. A field counts as answered once the operator has set a
    # corrected value on it — confirming it is an explicit act, not a default.
    pending = _unanswered_operator_fields(db, job)
    if pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("Enter a value for these fields before submitting the entry: "
                    + ", ".join(pending)),
        )
    # Find the ready ERP script that covers this job's template.
    script = script_for(db, job)

    erp: dict = {}
    # Bound here, not only inside the else below: the code after the branch reads it, and on
    # the no-script path it was never assigned at all.
    result: dict = {}
    if script is None:
        erp = {"erp_status": "no_script", "erp_log": ["No ready ERP script is configured for this template."]}
        # Nothing was entered anywhere, but the operator's work on the job IS finished.
        job.erp_submitted_at = datetime.now(timezone.utc)
        job.erp_submitted_by_id = user.id
        job.status = "completed"
        # Same rule as persist_run_outcome's own completion - waits on an explicit Verify
        # press before counting as ERP Verified, not just this screen's own completion.
        if job.ai_submitted_at is None:
            job.ai_submitted_at = datetime.now(timezone.utc)
        db.commit()
    else:
        # The same inputs the Entry Browser's replay gets - one function, so a fix to how
        # line items are collapsed can never land on only one of the two paths.
        values, rows = entry_values_and_rows(db, job)
        # A value the ERP would refuse stops here, before anything is entered (erp_rules.py).
        from app.core.erp_rules import pre_check, summary

        # Auto ERP keeps filling an empty mandatory value (decided 2026-11-28) - checked on
        # the values the workbook will really carry, the same order as _build_job_excel.
        _check_values, _check_rows = values, rows
        if getattr(job, "auto_erp_submitted", False):
            try:
                from app.core.auto_erp_complete import complete_for_erp
                from app.core.erp_rules import effective_config

                _grp = db.get(TemplateGroup, job.group_id)
                if _grp is not None and (_grp.entry_mode or "fields") == "excel":
                    _check_values, _check_rows, _ = complete_for_erp(
                        db, job, effective_config(_grp), values, rows)
            except Exception:  # noqa: BLE001 - the check then runs on the values as read
                _check_values, _check_rows = values, rows
        _help = pre_check(db, job, _check_values, _check_rows)
        if _help:
            job.erp_status = "failed"
            job.erp_reason = summary(_help)
            job.erp_help = _help
            job.erp_diagnosis = None
            job.erp_failed_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=job.erp_reason)
        login = (
            {"username": script.login_username or "", "password": script.login_password or ""}
            if script.has_login
            else None
        )
        # Mark it Running so the list/dashboard shows live progress while the background
        # ERP entry is in flight (visible to a concurrent viewer / after this returns).
        job.status = "processing"
        job.erp_submitted_at = datetime.now(timezone.utc)
        job.erp_submitted_by_id = user.id
        db.commit()
        # Always run in the background (headless) — no OS browser window pops up. The
        # Super Admin Entry Browser streams the same run into the app panel to watch/edit.
        try:
            # Documents the ERP hands back (a filed Bill of Entry PDF, a challan) are saved
            # under the job, so they sit beside the documents the operator uploaded.
            dl_dir = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured" / job.id
            dl_dir.mkdir(parents=True, exist_ok=True)
            # A script whose Super Admin marked a checkpoint keeps the logged-in session it
            # reached there, so the next job jumps straight to the entry screen instead of
            # replaying the login. One session file per script; only read when the script
            # still has a checkpoint AND has "stay open" switched on.
            sess_file = None
            ckpt = script.checkpoint_index if script.stay_open else None
            if ckpt is not None:
                sess_file = (
                    erp_sessions_dir() / f"{script.id}.json"
                )
            result = None
            # A parked session cannot carry an attachment: parked.py calls play_steps without
            # `uploads`, so an upload step there has nothing to resolve. An Excel-entry job is
            # ONE attachment, so it must take the ordinary path or it would submit an import
            # with no file. (The same gap affects document uploads on parked sessions - a
            # pre-existing limitation, not introduced here.)
            grp_for_mode = db.get(TemplateGroup, job.group_id) if job.group_id else None
            needs_attachment = (
                grp_for_mode is not None and (grp_for_mode.entry_mode or "fields") == "excel"
            )
            from app.core import branch_sessions

            # A branch-routed job runs on its branch's always-on login, never a parked browser.
            branch = branch_sessions.branch_for_job(db, script, values)
            if branch is not None and branch.get("missing"):
                job.status = "failed"
                job.erp_status = "error"
                job.erp_reason = branch["missing"]
                db.commit()
                raise HTTPException(status_code=422, detail=branch["missing"])
            if ckpt is not None and not needs_attachment and branch is None:
                # A browser may already be parked at this script's checkpoint — logged in and
                # sitting on the entry screen. Hand it the job: it runs only the steps below
                # the checkpoint, then closes and re-parks itself. If nothing is parked, or the
                # parked session is busy or wedged, this returns None and we run normally.
                from app.core.parked import MANAGER

                result = MANAGER.run_job(script.id, values, rows, job.reference or job.id,
                                         ai_scope="all" if job.auto_erp_submitted else "marked")
                if result is not None:
                    logger.info("job %s ran on the parked session for script %s", job.id, script.id)
            if result is None:
                # Documents the operator uploaded, so an `upload` step can attach one by NAME.
                # A script must never carry a machine path: recorded on one server it has to
                # run on another, where the file sits somewhere different.
                up_map: dict[str, str] = {}
                for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
                    if not jd.file_path:
                        continue
                    tdoc = (db.get(TemplateDocument, jd.template_document_id)
                            if jd.template_document_id else None)
                    for key in filter(None, (tdoc.name if tdoc else None, Path(jd.file_path).name)):
                        up_map.setdefault(str(key), str(jd.file_path))
                # Excel entry: this customer's ERP takes a bulk import rather than fifty typed
                # boxes, so the job becomes ONE workbook and the recorded `upload` step attaches
                # it. Registered under a fixed name so the step is stable across jobs, and under
                # the produced file's own name so an older step recorded against that still
                # resolves. Built here, where the job's values and line-item rows already are.
                grp = grp_for_mode
                if grp is not None and (grp.entry_mode or "fields") == "excel":
                    from app.core.erp_rules import effective_config
                    from app.core.excel_entry import build_for_job, describe

                    cfg = effective_config(grp)
                    tpl_dir = Path(get_settings().uploads_dir) / "excel_templates" / grp.id
                    tpl = (next((p for p in tpl_dir.glob("template.*")), None)
                           if cfg.get("source") == "template" else None)
                    try:
                        from app.core.erp_excel_edit import use_edited_or_build

                        book = use_edited_or_build(
                            job.id, Path(dl_dir) if dl_dir else Path("."),
                            lambda: build_for_job(cfg, values, rows,
                                                  Path(dl_dir) if dl_dir else Path("."), tpl,
                                                  name_as=job.reference or job.id))
                        up_map.setdefault("excel_import", str(book))
                        up_map.setdefault(book.name, str(book))
                        # ...and under the template's own name, so a step recorded before the
                        # per-job naming still resolves. See the note on the other path.
                        if cfg.get("file_name"):
                            up_map.setdefault(str(cfg["file_name"]), str(book))
                        filled, mapped = _column_fill(cfg, values, rows)
                        empty = mapped - filled
                        logger.info("job %s: built %s for Excel entry (%s)%s",
                                    job.id, book.name, describe(cfg),
                                    f"; {empty} mapped column(s) had no value" if empty else "")
                    except Exception as exc:  # noqa: BLE001
                        # Loud, but as a FAILED JOB the operator can read - not a bare 500 with
                        # no reason and nothing persisted. Attaching nothing and letting the ERP
                        # accept an empty import is the one outcome that must never happen.
                        logger.exception("job %s: could not build the Excel import", job.id)
                        job.status = "failed"
                        job.erp_status = "error"
                        job.erp_reason = f"The import spreadsheet could not be built: {exc}"
                        db.commit()
                        raise HTTPException(
                            status_code=422,
                            detail=f"The import spreadsheet could not be built: {exc}",
                        ) from exc
                    # AN EMPTY WORKBOOK MUST NOT REACH THE ERP. The count above was only ever
                    # logged, so a job whose values had gone missing still built a perfectly
                    # valid file with nothing in it, uploaded it, and reported ok - which is
                    # exactly the outcome the note below calls unacceptable, with nothing
                    # actually stopping it. A build CRASH was caught; a build that quietly
                    # produced nothing was not.
                    #
                    # OUTSIDE the try, for the same reason the upload-step check is: this is a
                    # decided outcome, not a build error to be re-labelled by that handler.
                    if mapped and not filled:
                        detail = (
                            f"Every one of the {mapped} mapped columns is empty, so the import "
                            "spreadsheet would go to the ERP with no data in it. Nothing has "
                            "been entered. Check the job's extracted values before running the "
                            "entry again.")
                        logger.error("job %s: %s", job.id, detail)
                        job.status = "failed"
                        job.erp_status = "error"
                        job.erp_reason = detail
                        db.commit()
                        raise HTTPException(status_code=422, detail=detail)
                    # The workbook only reaches the ERP through a recorded `upload` step.
                    # Without one the run would submit an import with no file and still report
                    # ok - so refuse before touching the ERP, and say what to do about it.
                    # Deliberately OUTSIDE the try above: this is a decided outcome, not a
                    # build error to be re-labelled.
                    from app.core.browser import _resolve_upload

                    # Every name the workbook answers to. The file is named after the JOB now,
                    # so a step recorded against the TEMPLATE's file name must still match it -
                    # otherwise renaming the file silently breaks every existing recording and
                    # the job is refused for having "no upload step that attaches it".
                    book_only = {"excel_import": str(book), book.name: str(book)}
                    if cfg.get("file_name"):
                        book_only.setdefault(str(cfg["file_name"]), str(book))
                    if not any(
                        st.get("action") == "upload"
                        and _resolve_upload(str(st.get("value") or ""), book_only)
                        for st in _script_steps_all(script.steps)
                    ):
                        others = sorted({
                            str(st.get("value") or "").strip()
                            for st in _script_steps_all(script.steps)
                            if st.get("action") == "upload" and str(st.get("value") or "").strip()
                        })
                        detail = (
                            f"This customer is set to import a spreadsheet, and {book.name} was "
                            f"built for this job, but the ERP script {script.name!r} has no "
                            "upload step that attaches it"
                            + (f" (its upload steps attach {', '.join(others)})" if others
                               else " (it has no upload step at all)")
                            + ". Record the ERP's import screen: press its Browse button and "
                            "pick any spreadsheet, and every job will attach its own instead."
                        )
                        logger.error("job %s: %s", job.id, detail)
                        job.status = "failed"
                        job.erp_status = "error"
                        job.erp_reason = detail
                        db.commit()
                        raise HTTPException(status_code=422, detail=detail)
                from app.core import job_papers

                job_papers.prepare(db, job, script.steps, up_map, values, dl_dir)

                # Publish each step's screen so the run can be WATCHED while it happens.
                # play_steps has offered this hook all along; a job run simply never passed
                # one, which is why a running entry was invisible until it finished.
                def _live(shot, log, debug=None, _jid=job.id):
                    live_runs.publish(_jid, shot, log, debug=debug)

                from app.core import erp_priority
                from app.core.erp_session import script_slot

                while True:
                    # Same rule as the queued GK2 run: an Entry Browser run goes first, and a
                    # run it interrupts starts again from step 0. See app/core/erp_priority.py.
                    if branch is None:
                        erp_priority.wait_turn()
                    if branch is not None:
                        # On the branch's always-on login - see app/core/branch_sessions.py.
                        # Never paused for an Entry Browser run (that runs on the login too).
                        result = branch_sessions.play_on_branch(branch, lambda sess: play_steps(
                            script.url, None, script.steps or [], values, headless=True,
                            rows=rows, downloads_dir=dl_dir,
                            checkpoint_index=script.checkpoint_index, branch_session=sess,
                            uploads=up_map, progress=_live,
                            ai_scope=("all" if job.auto_erp_submitted else "marked"),
                        ))
                    else:
                        with erp_priority.queued_run(job.id), \
                                script_slot(script.id, shared_login=ckpt is not None):
                            result = play_steps(
                                script.url, login, script.steps or [], values, headless=True,
                                rows=rows, downloads_dir=dl_dir, checkpoint_index=ckpt,
                                session_file=sess_file, uploads=up_map, progress=_live,
                                cancel=erp_priority.manual_active,
                                ai_scope=("all" if job.auto_erp_submitted else "marked"),
                            )
                    if not erp_priority.was_preempted(result):
                        break
                    logger.info("job %s: ERP run paused for an Entry Browser run - will start "
                                "again from the beginning", job.reference)
                live_runs.publish(job.id, None, result.get("log") or [], done=True)
        except HTTPException:
            # Raised deliberately above (the workbook could not be built, or nothing would
            # attach it). The job's status and reason are already set and committed - resetting
            # them to "extracted" here would hide a decided outcome behind a retryable one.
            raise
        except Exception:
            job.status = "extracted"  # unexpected crash — let the operator retry
            db.commit()
            raise
        erp = persist_run_outcome(
            db, job, script, result,
            operator_id=user.id if user.role == OPERATOR else job.assigned_operator_id,
        )
        db.refresh(job)
        if job.status == "failed":
            # Not a dead end - same reasoning _run_gk2_submission already applies to its own
            # failures: a run that can be fixed by correcting a value and pressing Submit again
            # must not strand the job behind a disabled button. Found live (JOB-AF01C6): this
            # endpoint left job.status at "failed" with gk2_status untouched (still null), so
            # "Final Submit for Approval" rendered DISABLED (it requires status=="extracted")
            # and "Retry & Proceed" never rendered at all (it requires gk2_status to be set) -
            # no working button anywhere on the page. Standing it back on "extracted" is exactly
            # what the operator-facing copy already promises ("fix it, then Run failed job
            # again") and reuses that same button instead of needing a new one.
            job.status = "extracted"
            # A job whose shipment type skips GK2 review still uses the whole GK1/GK2 concept -
            # GK2 is "disabled" for it, not absent - so a failure here must read the same way a
            # failure through _run_gk2_submission already does: ONE "Retry & Proceed" button,
            # not this endpoint's own, different two-step "Rerun job then Final Submit" recovery.
            # Found live (JOB-E7D0A0): a job that had already been through the skip-GK2 flow once
            # (gk2_skipped already true) showed the inconsistent, confusing two-step path purely
            # because THIS particular attempt happened to run through this endpoint instead.
            if job.gk2_skipped:
                job.gk2_status = "failed"
            db.commit()
            db.refresh(job)

    detail = _build_detail(db, job)
    for k, v in erp.items():
        setattr(detail, k, v)
    return detail


def _slot_for_new_file(db: Session, job: Job, template_document_id: str) -> JobDocument | None:
    """Where the next file for this slot should go.

    The empty row created with the job is filled first; after that each upload ADDS a row.
    A slot holds as many files as the shipment has — replacing the previous one is how three
    uploaded invoices used to become one, with nothing on screen to say so.

    Returns None if the job has no such slot at all.
    """
    existing = (
        db.query(JobDocument)
        .filter(JobDocument.job_id == job.id,
                JobDocument.template_document_id == template_document_id)
        .order_by(JobDocument.file_index)
        .all()
    )
    if not existing:
        return None
    free = next((d for d in existing if not d.file_path), None)
    if free is not None:
        # Never let an emptied row's old Excel marker stick to the file about to go in it.
        free.source_kind = "pdf"
        free.sheet_name = None
        return free
    jd = JobDocument(
        tenant_id=job.tenant_id,
        job_id=job.id,
        template_document_id=template_document_id,
        file_index=max(d.file_index for d in existing) + 1,
    )
    db.add(jd)
    db.flush()  # need jd.id to name its folder
    return jd


def _land_file_in_slot(
    db: Session, job: Job, template_document_id: str, ext: str, content: bytes,
    original_name: str | None,
) -> JobDocument:
    """Write `content` into a free (or new) row of the given slot — the duplicate-content
    check, disk write + page render, and the classifier's own OCR sample, in one place.

    Shared by a fresh upload (upload_job_document) and copying an already-placed document into
    ANOTHER slot (copy_job_document_to_slot — for a page that is genuinely two documents at
    once, e.g. a combined BL/Freight sheet): only where the bytes come from differs, landing
    them into a slot is identical either way. The caller still does db.commit() /
    _maybe_auto_extract() / db.refresh() itself — a copy's own caller also has the SOURCE row to
    leave untouched, so the transaction boundary is the caller's to decide, not this helper's.
    """
    existing = (
        db.query(JobDocument)
        .filter(JobDocument.job_id == job.id, JobDocument.template_document_id == template_document_id)
        .order_by(JobDocument.file_index)
        .all()
    )
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job document slot not found")

    # The same file landing twice in one slot is a slip, not a second document. Caught
    # here, because further down it is indistinguishable from a genuine extra invoice: it
    # would pair into the same set by its own number and sit there as a duplicate nobody
    # ordered. Compared by content, so a renamed copy is still caught.
    digest = hashlib.md5(content).hexdigest()
    dupe = None
    for d in existing:
        if not d.file_path:
            continue
        prev = Path(d.file_path)
        try:
            if (prev.exists() and prev.stat().st_size == len(content)
                    and hashlib.md5(prev.read_bytes()).hexdigest() == digest):
                dupe = d
                break
        except OSError:
            continue
    if dupe is not None:
        raise HTTPException(status_code=409, detail=(
            f"That exact file is already on this job as "
            f"{dupe.original_name or f'file {dupe.file_index + 1}'} — "
            "upload the next document instead."))

    jd = _slot_for_new_file(db, job, template_document_id)
    jd.original_name = (original_name or "")[:255] or None
    # A deliberate fresh upload (or copy into a new slot) always gets validated again by
    # run_extraction, even when it reuses a slot a prior document was just bounced out of (see
    # JobDocument.extraction_attempted) - this is a different file the operator chose to put
    # here, not the Unclassified Pages drag-and-drop recovery flow for the SAME one
    # (assign_unclassified_page, which leaves this flag untouched on purpose).
    jd.extraction_attempted = False

    ddir = _job_doc_dir(jd.id)
    try:
        ddir.mkdir(parents=True, exist_ok=True)
        original = ddir / f"original{ext}"
        original.write_bytes(content)
        page_count = _render_pages(original, ddir / "pages")
    except Exception:  # noqa: BLE001
        logger.exception("Failed to render job document %s", jd.id)
        shutil.rmtree(ddir, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Could not read the document. Is it a valid PDF or image?")

    jd.file_path = str(original)
    jd.page_count = page_count
    record_billable_pages(db, job, page_count)

    # The operator has just said what this document is, by choosing its slot. That is
    # a correct, customer-specific label the classifier can be shown next time, and it
    # is the whole reason this is recorded here rather than guessed at later. A
    # correction - deleting from the wrong slot and uploading to the right one - lands
    # here too, which is the most valuable case of all.
    #
    # Reading page 1 costs nothing now: extraction is about to OCR it anyway, and the
    # content cache means whichever of the two asks first pays and the other does not.
    try:
        page_one = get_page_ocr(ddir, 1)
        document_samples.remember(
            db, tenant_id=job.tenant_id, template_document_id=template_document_id,
            text=page_one.get("layout_text") or page_one.get("text") or "",
            job_document_id=jd.id,
        )
    except Exception:  # noqa: BLE001
        # Learning is a bonus, never a reason to fail an upload the operator has
        # already seen succeed.
        logger.debug("could not sample %s for slot %s", jd.id, template_document_id,
                     exc_info=True)

    return jd


@router.post("/jobs/{job_id}/documents/{template_document_id}/upload", response_model=JobDetailOut)
def upload_job_document(
    job_id: str,
    template_document_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    import uuid

    from app.core import office_convert

    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        # run_extraction snapshots this job's documents ONCE, at the top, and never
        # refreshes that list for the rest of its (multi-second to multi-minute) run - a
        # file landing here mid-run is invisible to the loop that actually writes its
        # fields, even though later steps that re-query fresh (custom-field computation)
        # do see it. Found live: a job ended up with one document's marks entirely blank
        # while everything else on it looked normal, because its file was uploaded while
        # extraction on the rest of the job was still in flight.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS and ext not in office_convert.OFFICE_EXTS and ext not in _IMAGE_CONVERT_EXTS:
        raise HTTPException(
            status_code=422,
            detail="File type not allowed — use a PDF, an image (PNG, JPG, TIFF, BMP, GIF, WebP) or a Word / Excel file",
        )
    if file.size is not None and file.size > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB limit.")
    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 25 MB limit.")
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")

    original_name = file.filename
    if ext in _IMAGE_CONVERT_EXTS:
        from app.core.image_convert import ImageConvertFailed, to_pdf

        try:
            original_name, content = to_pdf(original_name or f"upload{ext}", content)
        except ImageConvertFailed as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        ext = ".pdf"
    if ext in office_convert.OFFICE_EXTS:
        # Converted BEFORE landing, same as Smart Upload's own pre-conversion pass (see
        # smart_upload) - this endpoint always lands exactly ONE file into ONE chosen slot, so
        # a multi-sheet Excel workbook (which would become several PDFs, one per sheet) has
        # nowhere single to go; only a single-sheet workbook or a Word file can land here at
        # all. A multi-sheet workbook is pointed at Smart Upload instead, which already knows
        # how to route each sheet to its own slot.
        work_dir = Path(get_settings().uploads_dir) / "_office_manual" / job_id / uuid.uuid4().hex
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            src = work_dir / f"upload{ext}"
            src.write_bytes(content)
            if ext in office_convert.WORD_EXTS:
                pdf = office_convert.convert_word_to_pdf(src, work_dir, work_dir)
            else:
                sheets = office_convert.convert_excel_sheets_to_pdfs(src, work_dir, work_dir)
                if len(sheets) != 1:
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"This Excel file has {len(sheets)} sheets - a single upload slot can "
                            "only take one document. Use Smart Upload instead so each sheet can be "
                            "routed to its own slot."
                        ),
                    )
                _, pdf = sheets[0]
            content = pdf.read_bytes()
            ext = ".pdf"
            original_name = f"{Path(original_name or 'upload').stem}.pdf"
        except office_convert.OfficeConversionFailed as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    groups = (_invoices_in_upload(db, template_document_id, content, original_name, job.tenant_id)
              if ext == ".pdf" else [])
    if groups:
        from app.core.page_filter import extract_pdf_pages

        for i, pages in enumerate(groups, start=1):
            _land_file_in_slot(db, job, template_document_id, ".pdf",
                               extract_pdf_pages(content, pages),
                               f"{original_name or 'upload.pdf'} (invoice {i} of {len(groups)})")
        logger.info("job %s: upload %s holds %d separate invoices (pages %s), each placed as "
                    "its own document", job.reference, original_name, len(groups), groups)
    else:
        _land_file_in_slot(db, job, template_document_id, ext, content, original_name)

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


def _invoices_in_upload(db: Session, template_document_id: str, content: bytes,
                        name: str | None, tenant_id: str | None = None) -> list[list[int]]:
    """The separate invoices one PDF uploaded into a slot holds, as page groups - [] when it is
    one document (or anything goes wrong: then it lands whole, exactly as it always did).

    The mail and Smart Upload both split a combined multi-invoice PDF wherever the invoice
    number printed on its pages changes (doc_sets.split_claim_pages_by_invoice_number). A file
    put straight into a slot with that slot's own Upload button went through neither, so three
    invoices in one PDF were read as ONE: the first one's number and date, all three products
    under it, the other two invoices nowhere. Found live 2026-12-01, JOB-060872: "201
    invoice-1.pdf", invoices 2490658 / 2490659 / 2490660, one a page.

    Only for a slot of a type that is split everywhere else (Invoice, Packing List). The pages
    are rendered the same way the slot renders them, and OCR is cached on the image's content,
    so the extraction that follows reads these same pages without a second OCR call."""
    import uuid

    from app.core import doc_sets
    from app.core.parallel_ocr import ocr_pages, workers_for

    td = db.get(TemplateDocument, template_document_id)
    doc_type = (td.doc_type or "").strip() if td else ""
    if doc_type not in doc_sets.GROUPABLE_DOC_TYPES:
        return []
    work = Path(get_settings().uploads_dir) / "_slot_split" / uuid.uuid4().hex
    try:
        work.mkdir(parents=True, exist_ok=True)
        original = work / "original.pdf"
        original.write_bytes(content)
        count = _render_pages(original, work / "pages")
        if count < 2:
            return []
        got = ocr_pages([work / "pages" / f"page_{i}.png" for i in range(1, count + 1)],
                        workers=workers_for(False), label=name or "", ocr=ocr_page_image)
        texts = {i: (g.get("text") or "") for i, g in enumerate(got, start=1)}
        tokens = {i: (g.get("tokens") or []) for i, g in enumerate(got, start=1)}
        # A scanned PDF has no text layer (OCR_ENGINE=pdftext): numbers off the page images.
        from app.core.scanned_invoice_numbers import ai_page_numbers, fill_scanned_page_texts

        # The AI looks at each page and says its number; the text rules only when it says none.
        images = {i: work / "pages" / f"page_{i}.png" for i in texts}
        numbers = ai_page_numbers(doc_type, texts, images, tenant_id=tenant_id, ask=True)
        filled = texts if numbers else fill_scanned_page_texts(doc_type, texts, images, tenant_id=tenant_id)
        # Same reason as the Smart Upload site below: the tokens are the OCR that could not
        # read these numbers, and page_invoice_number tries them FIRST.
        if filled is not texts:
            texts, tokens = filled, None
        groups = doc_sets.split_claim_pages_by_invoice_number(doc_type, texts, tokens, numbers=numbers)
    except Exception:  # noqa: BLE001 - never a reason to refuse an upload
        logger.warning("could not check %s for several invoices - landing it whole", name,
                       exc_info=True)
        return []
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return groups if len(groups) > 1 else []


@router.post("/jobs/{job_id}/documents/{job_document_id}/copy-to/{template_document_id}",
             response_model=JobDetailOut)
def copy_job_document_to_slot(
    job_id: str,
    job_document_id: str,
    template_document_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """A single uploaded file sometimes genuinely IS two documents at once (a combined BL/
    Freight sheet, say) - this puts an already-uploaded document into a SECOND slot too, as its
    own independent copy: a new JobDocument row, its own file on disk, extracted fresh exactly
    as a brand new upload into that slot would be.

    The SOURCE document is left exactly as it was. The frontend's "Move to X" (as opposed to
    "Copy and send to X") is built from this same endpoint plus the existing Remove button
    (DELETE .../file) on the source, in that order - there is no separate "move" endpoint,
    since a move is just a copy the operator chooses to also remove the original of.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    source = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if source is None or not source.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found")
    if template_document_id == source.template_document_id:
        raise HTTPException(status_code=422, detail="Pick a different document type to copy into.")
    src_path = Path(source.file_path)
    if not src_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The source file is missing on disk.")

    content = src_path.read_bytes()
    _land_file_in_slot(db, job, template_document_id, src_path.suffix.lower(), content, source.original_name)

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.post(
    "/jobs/{job_id}/documents/{job_document_id}/pages/{page_number}/copy-to/{template_document_id}",
    response_model=JobDetailOut,
)
def copy_job_document_page_to_slot(
    job_id: str,
    job_document_id: str,
    page_number: int,
    template_document_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """ONE page out of an already-placed, possibly multi-page document, copied into ANOTHER
    slot as its own single-page document - for a sheet that is genuinely two documents bound
    together (page 1 is the BL, page 2 is the Freight Certificate, say), narrower than
    copy_job_document_to_slot's whole-file copy.

    The source document is left completely untouched, every page of it included - this only
    ever ADDS a single-page copy elsewhere, built from that page's own already-rendered PNG
    (the same image the thumbnail/OCR already use). It never cuts the page out of the
    original - that would mean rebuilding the source file with one fewer page, real document
    surgery nothing in this system does, deliberately out of scope here.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    source = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if source is None or not source.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found")
    if page_number < 1 or page_number > source.page_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That page does not exist on this document.")

    page_path = _job_doc_dir(source.id) / "pages" / f"page_{page_number}.png"
    if not page_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That page's image is missing on disk.")

    content = page_path.read_bytes()
    base_name = Path(source.original_name or "document").stem
    page_name = f"{base_name} - page {page_number}.png"
    _land_file_in_slot(db, job, template_document_id, ".png", content, page_name)

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


def _append_to_pdf(target_path: Path, insert_bytes: bytes, insert_ext: str) -> bytes:
    """Builds and returns the bytes of target_path's own PDF with insert_bytes' page(s)
    appended at the END. insert_bytes is either another PDF (merging a whole document) or a
    single image (.png/.jpg/.jpeg - an already-rendered page PNG, same as _land_file_in_slot
    reads) - PyMuPDF's insert_pdf requires a genuine PDF on both sides, so an image is first
    converted into a one-page PDF of its own (fitz opens a raster image as a one-page
    pseudo-document, but only convert_to_pdf's OWN output satisfies insert_pdf's check)."""
    import fitz  # PyMuPDF

    target_doc = fitz.open(target_path)
    try:
        if insert_ext == ".pdf":
            insert_pdf_bytes = insert_bytes
        else:
            img_doc = fitz.open(stream=insert_bytes, filetype=insert_ext.lstrip("."))
            try:
                insert_pdf_bytes = img_doc.convert_to_pdf()
            finally:
                img_doc.close()
        insert_doc = fitz.open(stream=insert_pdf_bytes, filetype="pdf")
        try:
            target_doc.insert_pdf(insert_doc)
        finally:
            insert_doc.close()
        return target_doc.tobytes()
    finally:
        target_doc.close()


def _merge_into_document(
    db: Session, job: Job, target: JobDocument, insert_bytes: bytes, insert_ext: str,
) -> None:
    """Appends insert_bytes' page(s) onto the END of an EXISTING document already sitting in a
    slot - for "this page/document belongs WITH that one", not as its own separate entry (see
    copy_job_document_to_slot/copy_job_document_page_to_slot for the separate-entry version).
    Only a PDF target can grow more pages this way - a single image is inherently one page and
    would need converting to a PDF first, deliberately out of scope here (the operator can
    still send it in as a separate document instead).
    """
    if not target.file_path:
        raise HTTPException(
            status_code=422,
            detail="That document has no file to merge into - send this in as a separate document instead.",
        )
    target_path = Path(target.file_path)
    if not target_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The target document's file is missing on disk.")

    if target_path.suffix.lower() != ".pdf":
        # An IMAGE target is promoted to a one-page PDF first, in place, rather than refused.
        # A single image genuinely cannot hold a second page - but every document that arrives
        # from the Unclassified pile is a .png (assign_unclassified_page lands the page image
        # as the file itself), so refusing meant the one case an operator hits most could never
        # be merged into: two pages of the same arrival notice dragged over one after another
        # became two separate single-page documents, with no way to join them afterwards.
        # Same conversion _append_to_pdf already performs on the INSERT side.
        import fitz  # PyMuPDF

        img_doc = fitz.open(target_path)
        try:
            as_pdf = img_doc.convert_to_pdf()
        finally:
            img_doc.close()
        pdf_path = target_path.with_suffix(".pdf")
        pdf_path.write_bytes(as_pdf)
        if pdf_path != target_path:
            target_path.unlink(missing_ok=True)
        target.file_path = str(pdf_path)
        target_path = pdf_path

    rebuilt = _append_to_pdf(target_path, insert_bytes, insert_ext)
    target_path.write_bytes(rebuilt)

    pages_dir = _job_doc_dir(target.id) / "pages"
    shutil.rmtree(pages_dir, ignore_errors=True)
    target.page_count = _render_pages(target_path, pages_dir)
    target.extracted_json = None
    target.extraction_attempted = False
    target.approved = False
    target.gk2_approved = False
    _wipe_derived_field_values(db, job, target)


@router.post(
    "/jobs/{job_id}/documents/{target_job_document_id}/merge-with/{source_job_document_id}",
    response_model=JobDetailOut,
)
def merge_job_document_into_document(
    job_id: str,
    target_job_document_id: str,
    source_job_document_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Dropping a WHOLE document directly onto an already-placed document (rather than onto the
    general slot area) means "this belongs WITH that one" - appends every page of the source
    onto the end of the target's own PDF, instead of landing as its own separate entry.

    The source is left untouched by this call alone - the frontend's "merge by dragging"
    follows this with the existing DELETE .../file call on the source (a move), the same
    copy-then-remove recipe copy_job_document_to_slot's own "Move to X" already uses.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    if target_job_document_id == source_job_document_id:
        raise HTTPException(status_code=422, detail="Pick a different document to merge into.")
    target = db.query(JobDocument).filter(
        JobDocument.id == target_job_document_id, JobDocument.job_id == job.id).first()
    source = db.query(JobDocument).filter(
        JobDocument.id == source_job_document_id, JobDocument.job_id == job.id).first()
    if target is None or not target.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")
    if source is None or not source.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found")
    src_path = Path(source.file_path)
    if not src_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The source file is missing on disk.")

    _merge_into_document(db, job, target, src_path.read_bytes(), src_path.suffix.lower())

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.post(
    "/jobs/{job_id}/documents/{target_job_document_id}/merge-page/{source_job_document_id}/{page_number}",
    response_model=JobDetailOut,
)
def merge_job_document_page_into_document(
    job_id: str,
    target_job_document_id: str,
    source_job_document_id: str,
    page_number: int,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """The single-page version of merge_job_document_into_document - appends ONE page out of
    another document onto the end of an already-placed document's own PDF, for when only that
    one page (not the whole source file) belongs there. The frontend's "Move page N here"
    follows this with the existing DELETE .../pages/{page_number} call on the source."""
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    if target_job_document_id == source_job_document_id:
        raise HTTPException(status_code=422, detail="Pick a different document to merge into.")
    target = db.query(JobDocument).filter(
        JobDocument.id == target_job_document_id, JobDocument.job_id == job.id).first()
    source = db.query(JobDocument).filter(
        JobDocument.id == source_job_document_id, JobDocument.job_id == job.id).first()
    if target is None or not target.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")
    if source is None or not source.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found")
    if page_number < 1 or page_number > source.page_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That page does not exist on this document.")

    page_path = _job_doc_dir(source.id) / "pages" / f"page_{page_number}.png"
    if not page_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That page's image is missing on disk.")

    _merge_into_document(db, job, target, page_path.read_bytes(), ".png")

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


# ---- IRN Documents Upload (GK1) / IRN Processing (GK2): supporting documents + prealert -----
# Arbitrary files stored against a job under a label the operator types, and the original
# email a job was created from - see app/models/supporting_document.py and
# app/core/job_email.py for what these are and why they exist. Neither is OCR'd, classified,
# or extracted: this section is pure storage and retrieval.

MAX_SUPPORTING_FILE_BYTES = 25 * 1024 * 1024


def _supporting_doc_dir(doc_id: str) -> Path:
    return Path(get_settings().uploads_dir) / "supporting_documents" / doc_id


def _supporting_document_out(row) -> dict:
    return {
        "id": row.id, "label": row.label, "files": row.files or [],
        "reason_text": row.reason_text,
        "uploaded_by": row.uploaded_by, "created_at": row.created_at.isoformat(),
    }


@router.get("/jobs/{job_id}/supporting-documents")
def list_supporting_documents(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    from app.models.supporting_document import SupportingDocument

    job = _load_job(db, job_id, scope, user)
    rows = (
        db.query(SupportingDocument)
        .filter(SupportingDocument.job_id == job.id)
        .order_by(SupportingDocument.created_at)
        .all()
    )
    return {"documents": [_supporting_document_out(r) for r in rows]}


@router.post("/jobs/{job_id}/supporting-documents", status_code=status.HTTP_201_CREATED)
def upload_supporting_documents(
    job_id: str,
    label: str = Form(...),
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """One or many files under one label the uploader chose - IRN documents, or anything else
    that needs to sit on the job with nothing done to it. Does NOT tick off GK1's IRN
    Documents Upload stage by itself any more - that now always needs an explicit press of
    Approval for IRN or Skip (see /jobs/{job_id}/irn-documents/approve and .../skip), even
    after uploading something here, so the choice between those two is always on record."""
    from app.models.supporting_document import SupportingDocument

    job = _load_job(db, job_id, scope, user)
    label = (label or "").strip()
    if not label:
        raise HTTPException(status_code=422, detail="Give this document a name.")
    if not files:
        raise HTTPException(status_code=422, detail="Choose at least one file.")

    row = SupportingDocument(tenant_id=job.tenant_id, job_id=job.id, label=label,
                             files=[], uploaded_by=user.id)
    db.add(row)
    db.flush()
    ddir = _supporting_doc_dir(row.id)
    ddir.mkdir(parents=True, exist_ok=True)
    stored = []
    for idx, f in enumerate(files):
        content = f.file.read(MAX_SUPPORTING_FILE_BYTES + 1)
        if len(content) > MAX_SUPPORTING_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"{f.filename}: exceeds the 25 MB limit.")
        if not content:
            continue
        ext = Path(f.filename or "").suffix
        stored_as = f"{idx}{ext}"
        (ddir / stored_as).write_bytes(content)
        stored.append({
            "stored_as": stored_as, "original_name": (f.filename or "")[:255],
            "size": len(content),
        })
    if not stored:
        db.rollback()
        shutil.rmtree(ddir, ignore_errors=True)
        raise HTTPException(status_code=422, detail="Every file selected was empty.")
    row.files = stored
    db.commit()
    db.refresh(row)
    return _supporting_document_out(row)


@router.post("/jobs/{job_id}/custom-fields/{custom_field_id}/supporting-document-or-reason",
             status_code=status.HTTP_201_CREATED)
def upload_supporting_document_or_reason(
    job_id: str,
    custom_field_id: str,
    label: str = Form(...),
    reason: str | None = Form(None),
    files: list[UploadFile] | None = File(None),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Exactly one of a file (or files) or a typed reason - e.g. Insurance Rate (%)'s own save
    popup: upload the insurance premium certificate, or say why there isn't one. Stored as an
    ordinary SupportingDocument - same table, same disk layout as IRN Documents Upload - so it
    shows up on IRN Processing's own document list (_document_groups, public_irn.py) the same
    way any other attached file already does, with no separate wiring needed. A reason with no
    file is recorded the same way: the row simply has reason_text set and an empty files list."""
    from app.models.custom_field import CustomField
    from app.models.supporting_document import SupportingDocument

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom field not found on this job's template.",
        )
    label = (label or "").strip()
    reason = (reason or "").strip()
    real_files = [f for f in (files or []) if f.filename]
    if not label:
        raise HTTPException(status_code=422, detail="Give this document a name.")
    if real_files and reason:
        raise HTTPException(status_code=422, detail="Upload a file, or give a reason - not both.")
    if not real_files and not reason:
        raise HTTPException(
            status_code=422,
            detail="Upload a file, or give a reason for not uploading one.",
        )

    row = SupportingDocument(tenant_id=job.tenant_id, job_id=job.id, label=label,
                             files=[], reason_text=reason or None, uploaded_by=user.id)
    db.add(row)
    db.flush()
    if real_files:
        ddir = _supporting_doc_dir(row.id)
        ddir.mkdir(parents=True, exist_ok=True)
        stored = []
        for idx, f in enumerate(real_files):
            content = f.file.read(MAX_SUPPORTING_FILE_BYTES + 1)
            if len(content) > MAX_SUPPORTING_FILE_BYTES:
                raise HTTPException(status_code=413, detail=f"{f.filename}: exceeds the 25 MB limit.")
            if not content:
                continue
            ext = Path(f.filename or "").suffix
            stored_as = f"{idx}{ext}"
            (ddir / stored_as).write_bytes(content)
            stored.append({
                "stored_as": stored_as, "original_name": (f.filename or "")[:255],
                "size": len(content),
            })
        if not stored:
            db.rollback()
            shutil.rmtree(ddir, ignore_errors=True)
            raise HTTPException(status_code=422, detail="Every file selected was empty.")
        row.files = stored
    db.commit()
    db.refresh(row)
    return _supporting_document_out(row)


@router.get("/jobs/{job_id}/supporting-documents/{doc_id}/files/{stored_as}")
def download_supporting_document_file(
    job_id: str,
    doc_id: str,
    stored_as: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    from app.models.supporting_document import SupportingDocument

    job = _load_job(db, job_id, scope, user)
    row = db.query(SupportingDocument).filter(
        SupportingDocument.id == doc_id, SupportingDocument.job_id == job.id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    match = next((f for f in (row.files or []) if f.get("stored_as") == stored_as), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    path = _supporting_doc_dir(row.id) / stored_as
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File is missing on disk")
    return FileResponse(path, filename=match.get("original_name") or stored_as)


@router.delete("/jobs/{job_id}/supporting-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_supporting_document(
    job_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> None:
    from app.models.supporting_document import SupportingDocument

    job = _load_job(db, job_id, scope, user)
    row = db.query(SupportingDocument).filter(
        SupportingDocument.id == doc_id, SupportingDocument.job_id == job.id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    shutil.rmtree(_supporting_doc_dir(row.id), ignore_errors=True)
    db.delete(row)
    # irn_documents_done is now only ever set by the explicit Approval-for-IRN/Skip endpoints
    # (uploading no longer sets it - see upload_supporting_documents), so deleting a document
    # here must never touch it: GK1's already-recorded choice does not depend on which files
    # happen to still be attached afterward.
    db.commit()


@router.post("/jobs/{job_id}/irn-documents/approve")
def approve_irn_documents(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """One of GK1's two ways to tick off the IRN Documents Upload stage - said explicitly,
    the same as Skip, but remembered as the OTHER choice (see Job.irn_approval_requested):
    gk2_approve reads this to park the job in "IRN Document Process" instead of running the
    real ERP submission once GK2 gives their final approval."""
    job = _load_job(db, job_id, scope, user)
    job.irn_documents_done = True
    job.irn_approval_requested = True
    db.commit()
    return {"irn_documents_done": True, "irn_approval_requested": True}


@router.post("/jobs/{job_id}/irn-documents/skip")
def skip_irn_documents(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """The other way to tick off GK1's IRN Documents Upload stage: nothing needed attaching,
    said explicitly rather than just leaving the tab and hoping that counted."""
    job = _load_job(db, job_id, scope, user)
    job.irn_documents_done = True
    db.commit()
    return {"irn_documents_done": True}


@router.get("/jobs/{job_id}/prealert")
def get_prealert(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """The original email this job was created from, if it was created from one at all - see
    app/core/job_email.py. A job raised any other way (Excel entry, a manual upload) simply
    has none, which is not an error."""
    from app.core.job_email import has_original_eml, read_email_meta

    job = _load_job(db, job_id, scope, user)
    meta = read_email_meta(job.id)
    if meta is None:
        return {"available": False}
    return {
        "available": True,
        "sender": meta.get("sender"), "subject": meta.get("subject"),
        "received_at": meta.get("received_at"),
        "has_original_eml": has_original_eml(job.id),
        "attachments": meta.get("attachments") or [],
    }


@router.get("/jobs/{job_id}/prealert/original")
def download_prealert_original(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    from app.core.job_email import job_email_dir

    job = _load_job(db, job_id, scope, user)
    path = job_email_dir(job.id) / "original.eml"
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="No original email is on file for this job.")
    return FileResponse(path, filename=f"{job.reference}_prealert.eml")


@router.get("/jobs/{job_id}/prealert/attachments/{stored_as}")
def download_prealert_attachment(
    job_id: str,
    stored_as: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    from app.core.job_email import job_email_dir, read_email_meta

    job = _load_job(db, job_id, scope, user)
    meta = read_email_meta(job.id) or {}
    match = next((a for a in (meta.get("attachments") or []) if a.get("stored_as") == stored_as), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    path = job_email_dir(job.id) / "attachments" / stored_as
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File is missing on disk")
    return FileResponse(path, filename=match.get("name") or stored_as)


def _wipe_derived_field_values(db: Session, job: Job, jd: JobDocument) -> None:
    """Field values that came from this document's content are no longer trustworthy once that
    content changes - the whole file being removed, or (delete_job_document_page) one of its
    pages being cut out. Shared so both wipe exactly the same things the exact same way.

    Anything read from this file goes with it, or the job keeps reporting values from content
    that no longer matches what is actually attached to it.

    Tenant CUSTOM fields (lookup/AI-computed/composite) have no job_document_id of their own to
    key the delete above on - a field with no source_document_ids reads every document as its
    fallback, so there is no reliable way to tell "did this field actually depend on the content
    just changed" from the field's own config. A live job (JOB-7EED74) was found with EVERY
    mark-based value gone this way while its custom fields sat there untouched, computed from
    data that no longer existed, with nothing anywhere saying so.

    kind="hardcoded" is excluded from this wipe - it never reads any document at all, so a
    document changing has no bearing on it either way. Its value is only ever the field's own
    static default or whatever an operator typed in by hand (e.g. a duty notification number on
    Additional Details) - wiping it on an unrelated document change destroyed that operator's
    own input with no way for a later Extract to bring it back (Extract only knows the static
    default, never what was actually typed).

    Only when this job has actually been extracted before (status != "draft") - losing an
    upload before the first Extract is an operator swapping files, nothing stale exists yet.
    """
    db.query(JobFieldValue).filter(JobFieldValue.job_document_id == jd.id).delete()
    if job.status != "draft":
        from app.models.custom_field import CustomField

        non_hardcoded_cf_ids = [
            cid for (cid,) in db.query(CustomField.id)
            .filter(CustomField.group_id == job.group_id, CustomField.kind != "hardcoded").all()
        ]
        if non_hardcoded_cf_ids:
            db.query(JobFieldValue).filter(
                JobFieldValue.job_id == job.id,
                JobFieldValue.custom_field_id.in_(non_hardcoded_cf_ids),
            ).delete(synchronize_session=False)
        job.needs_reextraction = True


def _page_texts(jd: JobDocument) -> dict[int, str]:
    """{page number: its words, normalised and space-padded} for one document, from the OCR
    ALREADY cached on disk (ocr/page_N.json). Never OCRs anything - a page with no cache is
    simply absent, and the caller treats that as "cannot tell what was on it"."""
    from app.core.docai import _normalize_for_match

    out: dict[int, str] = {}
    ocr_dir = _job_doc_dir(jd.id) / "ocr"
    for page in range(1, (jd.page_count or 0) + 1):
        cache = ocr_dir / f"page_{page}.json"
        if not cache.exists():
            continue
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        tokens = cached.get("tokens") or []
        words = (" ".join(str(t.get("text", "")) for t in tokens) if tokens
                 else str(cached.get("text") or ""))
        norm = _normalize_for_match(words)
        if norm:
            out[page] = f" {norm} "
    return out


def _pages_holding(page_texts: dict[int, str], value: str | None) -> set[int]:
    """Which pages print this value. Whole words only, so "5" is not found inside "2025". A long
    value (a description, an address) wraps across lines and rarely survives OCR word for word,
    so it is looked for by its opening words instead."""
    from app.core.docai import _normalize_for_match

    norm = _normalize_for_match(str(value or ""))
    if not norm:
        return set()
    hit = {p for p, text in page_texts.items() if f" {norm} " in text}
    words = norm.split(" ")
    if not hit and len(words) > 6:
        opening = " " + " ".join(words[:6]) + " "
        hit = {p for p, text in page_texts.items() if opening in text}
    return hit


def _line_owner(db: Session, job: Job, jd: JobDocument) -> bool:
    """Does this document carry the job's PRODUCT lines - the ones every per-row custom field
    (CTH, Combined Description, duty notifications) hangs off? Only an Invoice-type document
    does. A packing list or a bill of lading has rows of its own, numbered 1, 2, 3 the same
    way, and removing one of THOSE must never take product 2's CTH with it (JOB-8BA341)."""
    tdoc = db.get(TemplateDocument, jd.template_document_id)
    return tdoc is not None and (tdoc.doc_type or "").strip().lower() == "invoice"


def _fields_reading_only(db: Session, job: Job, jd: JobDocument) -> list:
    """The job-level AI fields that have NO file to read from other than this one.

    A field reads the documents it names (source_document_ids), or every document when it
    names none. One that can still read another file - "invoice no" set to the invoice, the
    packing list and the bill of lading, with the packing list being the one removed - is not
    in this list, and so is never touched by a removal."""
    from app.models.custom_field import CustomField

    other_slots = {
        tid for (tid,) in db.query(JobDocument.template_document_id)
        .filter(JobDocument.job_id == job.id, JobDocument.id != jd.id,
                JobDocument.file_path.isnot(None)).all()
    }
    out = []
    for cf in (db.query(CustomField)
               .filter(CustomField.group_id == job.group_id, CustomField.kind == "ai",
                       CustomField.per_row.is_(False)).all()):
        named = {x for x in (cf.source_document_ids or []) if x}
        if named and jd.template_document_id not in named:
            continue                       # does not read this document at all
        if not (other_slots & named if named else other_slots):
            out.append(cf)
    return out


def _drop_page_values(db: Session, job: Job, jd: JobDocument, page_number: int) -> bool:
    """Remove what was read from ONE page of a document - and nothing else. Call BEFORE the page
    is cut out of the file (it needs the pages as they are still numbered).

    Cutting a page used to delete every value read from the WHOLE document plus every
    calculated field on the WHOLE job (see _wipe_derived_field_values), and then read nothing
    again - an extracted job stays extracted. So removing one stray page from a five-page
    invoice left the job without its invoice, without its CTHs and lookups, and the Excel built
    from it went out with those cells empty. And a field set to read the invoice, the packing
    list AND the bill of lading lost its value because a packing-list page was removed.

    Now, going by where each value is actually printed (the OCR already cached per page):
      - a single value printed ONLY on the removed page is emptied; one that is also printed on
        a page that stays (an invoice number repeated on every page) is kept;
      - a table row whose values sit on the removed page is deleted, and the rows after it are
        renumbered - with the product's own per-row fields when this document is the one that
        carries the product lines (_line_owner);
      - a calculated field is touched only when this document is the ONE document it reads and
        its value was on the removed page. A field that reads other documents too is kept.
    Anything that cannot be placed on a page is KEPT: losing a value that is still on the
    document is the worse mistake. Something an operator typed (corrected_value) always stays.

    Returns False when the removed page was never OCR'd (nothing cached - the read-from-images
    path), which means there is no telling what was on it: nothing is removed at all, and the
    caller marks the document as needing a re-read instead. Does not commit.
    """
    from app.models.custom_field import CustomField

    texts = _page_texts(jd)
    if page_number not in texts:
        return False
    group = db.get(TemplateGroup, job.group_id)
    standalone = _standalone_mark_labels(group) if group else set()
    own = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                        JobFieldValue.job_document_id == jd.id).all()

    def _forget_position(fv: JobFieldValue) -> None:
        fv.found_page = fv.found_x = fv.found_y = fv.found_width = fv.found_height = None

    emptied: list[str] = []
    # -- single values
    for fv in own:
        if fv.row_index is not None:
            continue
        pages = _pages_holding(texts, fv.target_value_raw or fv.extracted_value)
        if not pages and fv.found_page:
            pages = {fv.found_page}
        if pages == {page_number}:
            if (fv.extracted_value or "").strip():
                emptied.append(fv.label_name)
            fv.extracted_value = ""
            fv.target_value_raw = None
            _forget_position(fv)
        elif fv.found_page == page_number:
            _forget_position(fv)          # still on the document, just not highlighted here
        elif fv.found_page and fv.found_page > page_number:
            fv.found_page -= 1

    # -- table rows: a row belongs to the page most of its values are printed on. A tie (or
    #    nothing found) keeps the row.
    by_row: dict[tuple[bool, int], list[JobFieldValue]] = {}
    for fv in own:
        if fv.row_index is not None:
            by_row.setdefault((fv.label_name in standalone, fv.row_index), []).append(fv)
    doomed: dict[bool, set[int]] = {True: set(), False: set()}
    for (is_standalone, row_index), fvs in by_row.items():
        score: dict[int, int] = {}
        for fv in fvs:
            for pg in _pages_holding(texts, fv.extracted_value):
                score[pg] = score.get(pg, 0) + 1
        here = score.get(page_number, 0)
        elsewhere = max((n for pg, n in score.items() if pg != page_number), default=0)
        if here and here > elsewhere:
            doomed[is_standalone].add(row_index)

    removed_rows = 0
    for is_standalone, indexes in doomed.items():
        if not indexes:
            continue
        rows = [fv for (st, _), fvs in by_row.items() if st == is_standalone for fv in fvs]
        if not is_standalone and _line_owner(db, job, jd):
            # the product's own per-row fields: keyed on (set, row), no document of their own
            standalone_keyed = {
                cid for cid, key in db.query(CustomField.id, CustomField.lookup_key_label)
                .filter(CustomField.group_id == job.group_id).all() if key in standalone
            }
            rows += [
                fv for fv in db.query(JobFieldValue).filter(
                    JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                    JobFieldValue.custom_field_id.isnot(None),
                    func.coalesce(JobFieldValue.set_index, 1) == (jd.set_index or 1)).all()
                if fv.custom_field_id not in standalone_keyed
            ]
        keep = sorted({fv.row_index for fv in rows} - indexes)
        renumber = {old: new for new, old in enumerate(keep, start=1)}
        for fv in rows:
            if fv.row_index in indexes:
                db.delete(fv)
            elif renumber[fv.row_index] != fv.row_index:
                fv.row_index = renumber[fv.row_index]
        removed_rows += len(indexes)

    # -- a calculated field with no OTHER file to read from: this document is all it has
    for cf in _fields_reading_only(db, job, jd):
        for fv in (db.query(JobFieldValue)
                   .filter(JobFieldValue.job_id == job.id,
                           JobFieldValue.custom_field_id == cf.id,
                           JobFieldValue.row_index.is_(None)).all()):
            if _pages_holding(texts, fv.extracted_value) == {page_number}:
                emptied.append(cf.label_name)
                fv.extracted_value = ""
    logger.info("job %s: page %s cut from %s - emptied %s, removed %s row(s); everything else kept",
                job.reference, page_number, jd.id, emptied, removed_rows)
    return True


def _renumber_page_caches(jd: JobDocument, page_number: int, placed: bool) -> None:
    """After a page is cut: keep the per-page OCR cache and the stored OCR record in step with
    the pages that are left. The cache is keyed by page NUMBER, so left alone it would hand the
    removed page's text to page N and lose the last page on the next read.

    `placed` False (the page's values could not be placed - see _drop_page_values) clears the
    stored record instead, which is what marks the document "needs re-extraction" on screen."""
    ocr_dir = _job_doc_dir(jd.id) / "ocr"
    try:
        (ocr_dir / f"page_{page_number}.json").unlink(missing_ok=True)
        later = sorted(
            (int(f.stem.split("_")[1]), f) for f in ocr_dir.glob("page_*.json")
            if f.stem.split("_")[1].isdigit() and int(f.stem.split("_")[1]) > page_number
        )
        for number, f in later:
            f.replace(ocr_dir / f"page_{number - 1}.json")
    except Exception:  # noqa: BLE001 - a stale cache must not be left behind half-renumbered
        logger.exception("could not renumber the OCR cache of %s - clearing it", jd.id)
        shutil.rmtree(ocr_dir, ignore_errors=True)
    record = jd.extracted_json if placed else None
    pages = (record or {}).get("pages")
    if not isinstance(pages, list) or not (1 <= page_number <= len(pages)):
        jd.extracted_json = None
        return
    pages = pages[:page_number - 1] + pages[page_number:]
    excluded = [n - 1 if n > page_number else n
                for n in (record.get("excluded_pages") or []) if n != page_number]
    jd.extracted_json = {
        **record, "pages": pages, "page_count": len(pages), "excluded_pages": excluded,
        "text": "\n".join(t for i, t in enumerate(pages, start=1) if i not in excluded),
    }


def _drop_lines_without_a_document(db: Session, job: Job, set_index: int) -> None:
    """Product lines of this invoice set that no document reads any more: every value goes, the
    fixed (hardcoded) ones too. JOB-A19CE0 (25 Dec 2026): a wrong invoice was deleted, its nine
    fixed duty values stayed, and the ERP still got a first product with a blank CTH. A line
    another document (the packing list) still reads is left alone. Does not commit."""
    from app.models.custom_field import CustomField

    rows = (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                    func.coalesce(JobFieldValue.set_index, 1) == set_index).all())
    group = db.get(TemplateGroup, job.group_id)
    # A table of its own (containers) is not the invoice's product lines.
    marks = _standalone_mark_labels(group) if group is not None else set()
    fields = db.query(CustomField).filter(CustomField.group_id == job.group_id).all()
    own_table = marks | {cf.label_name for cf in fields
                         if cf.multi_value_from_document or cf.lookup_key_label in marks}
    rows = [fv for fv in rows if fv.label_name not in own_table]
    read = {fv.row_index for fv in rows if fv.job_document_id}
    for fv in rows:
        if fv.row_index not in read:
            db.delete(fv)
    db.flush()


def _lines_another_copy_holds(db: Session, job: Job, jd: JobDocument) -> set[int]:
    """The product lines of this document that another file of the same slot and invoice set reads the same."""
    copies = {d for (d,) in db.query(JobDocument.id).filter(
        JobDocument.job_id == job.id, JobDocument.id != jd.id,
        JobDocument.template_document_id == jd.template_document_id,
        func.coalesce(JobDocument.set_index, 1) == (jd.set_index or 1)).all()}
    read: dict[str, dict[int, dict]] = {}
    for fv in (db.query(JobFieldValue)
               .filter(JobFieldValue.job_document_id.in_([jd.id, *copies]), JobFieldValue.row_index.isnot(None)).all()):
        read.setdefault(fv.job_document_id, {}).setdefault(fv.row_index, {})[fv.label_name] = (
            " ".join((fv.value or "").split()).upper())
    ours = read.pop(jd.id, {})
    return {n for n, line in ours.items() if any(line.values())
            and any(other.get(n) == line for other in read.values())}


def _drop_document_values(db: Session, job: Job, jd: JobDocument) -> None:
    """A whole file is leaving its slot: remove what was read from IT, and nothing else.

    This used to go through _wipe_derived_field_values, which also deleted every calculated
    field on the job - so removing a packing list emptied a field that reads the invoice, the
    packing list and the bill of lading, though the invoice and the bill of lading were still
    there saying the same thing.

    Removed with the file:
      - every value read from it (they carry its job_document_id);
      - the per-row fields of its product lines, when it is the document that carries them
        (_line_owner) - the lines themselves are gone. Fixed (hardcoded) ones are kept only on
        a line another document still reads (_drop_lines_without_a_document). A line the other
        copy of the same invoice still holds, reading the same, keeps them: on JOB-9C2F18 (31 Dec
        2026) the second copy was removed and both lines lost their CTH, so the ERP refused the job;
      - a calculated field that reads ONLY this document, when no other file is left in its
        slot: emptied, with anything an operator typed over it kept.
    Every other calculated field is left exactly as it is. Does not commit.
    """
    from app.models.custom_field import CustomField

    had_lines = (db.query(JobFieldValue.id)
                 .filter(JobFieldValue.job_document_id == jd.id,
                         JobFieldValue.row_index.isnot(None)).first() is not None)
    same_lines = _lines_another_copy_holds(db, job, jd) if had_lines else set()
    db.query(JobFieldValue).filter(JobFieldValue.job_document_id == jd.id).delete()
    if job.status == "draft":
        return
    fields = db.query(CustomField).filter(CustomField.group_id == job.group_id).all()
    if had_lines and _line_owner(db, job, jd):
        per_row = [cf.id for cf in fields if cf.kind != "hardcoded"]
        if per_row:
            db.query(JobFieldValue).filter(
                JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                JobFieldValue.row_index.notin_(same_lines),
                JobFieldValue.custom_field_id.in_(per_row),
                func.coalesce(JobFieldValue.set_index, 1) == (jd.set_index or 1),
            ).delete(synchronize_session=False)
    if had_lines:
        _drop_lines_without_a_document(db, job, jd.set_index or 1)
    only_this = [cf.id for cf in _fields_reading_only(db, job, jd)]
    if only_this:
        db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
            JobFieldValue.custom_field_id.in_(only_this),
        ).update({"extracted_value": ""}, synchronize_session=False)
    # Kept as it always was for a whole file leaving: the banner that offers "Extract now",
    # which is also what picks up the replacement when this is the first half of a reupload.
    # Nothing depends on it being pressed any more - the values above are already in step.
    job.needs_reextraction = True


def _park_pages_as_unclassified(
    db: Session, job: Job, jd: JobDocument, page_numbers: list[int],
) -> None:
    """Put pages back on the Unclassified pile instead of destroying them.

    Deleting a page used to be the one irreversible action on this screen: the rendered image
    went with the document directory and the only way back was to re-upload the whole file and
    redo every placement. A page an operator cuts out is usually one they are fairly sure
    about, not certain - a scan they think is a duplicate, a page they think belongs to another
    shipment - so it lands in the same pile an unrecognised upload lands in, where it can be
    dragged straight back onto any slot (see assign_unclassified_page, which rebuilds a real
    JobDocument from exactly this image).

    Copies the image rather than moving it: the caller is about to delete or rebuild the
    document directory, and a parked page must not be left pointing into something that no
    longer exists.

    `page_numbers` are in the document's CURRENT rendered numbering, which is what the operator
    just clicked on. ocr_text is deliberately left empty - a JobDocument does not keep its
    per-page text, and OCRing a page again purely to delete it would cost a call for something
    nobody has asked for yet. That only costs the classifier a learning sample if the page is
    later dragged back (document_samples.remember skips an empty excerpt), never the page
    itself. Does not commit - the caller owns the transaction, like _remove_document_file.
    """
    import uuid as _uuid

    pages_dir = _job_doc_dir(jd.id) / "pages"
    unmatched_dir = Path(get_settings().uploads_dir) / "jobs" / job.id / "unmatched"
    name = (jd.original_name or (Path(jd.file_path).name if jd.file_path else "page"))[:255]
    for n in page_numbers:
        src = pages_dir / f"page_{n}.png"
        if not src.exists():
            # Nothing rendered for it (a missing or never-rendered page). Better to lose the
            # card than to leave a row pointing at a file that is not there, which the pile
            # would then show as a broken thumbnail nobody can resolve.
            continue
        unmatched_dir.mkdir(parents=True, exist_ok=True)
        dest = unmatched_dir / f"{_uuid.uuid4()}.png"
        shutil.copy(src, dest)
        db.add(
            UnmatchedUploadPage(
                tenant_id=job.tenant_id, job_id=job.id,
                original_filename=name, page_number=n,
                image_path=str(dest), ocr_text="",
            )
        )


def _remove_document_file(db: Session, job: Job, jd: JobDocument) -> Path:
    """Clear one uploaded file from a job document slot - the wrong invoice, uploaded by
    mistake, or (see custom_filter_pages.py's old-job sweep) a page content-matching an
    admin's page filter. Removes any field values that came from it. Does not commit, and
    deliberately does NOT delete the file from disk - that is irreversible the instant it
    happens, while the caller's own db.commit() can still fail or be rolled back afterward
    (the sweep's own per-job try/except does exactly this on a later job's error). Returns
    the directory the caller must delete ONLY after its commit has actually succeeded, or a
    failure partway through a multi-document job (the sweep's normal shape) can leave a file
    permanently gone from disk while the rolled-back database still believes it is there."""
    siblings = (
        db.query(JobDocument)
        .filter(JobDocument.job_id == job.id,
                JobDocument.template_document_id == jd.template_document_id)
        .order_by(JobDocument.file_index)
        .all()
    )
    _drop_document_values(db, job, jd)
    doc_dir = _job_doc_dir(jd.id)

    if len(siblings) == 1:
        # The last file in the slot: keep the slot itself, empty, so it still asks to be
        # filled. _slot_for_new_file reuses exactly this now-empty row for whatever gets
        # uploaded next - so an approval left standing here would silently attach itself to
        # a completely different, never-reviewed file the moment the slot is refilled,
        # reading "already approved" to whichever reviewer opens it next. The content that
        # was actually approved is gone; the approval must go with it.
        jd.file_path = None
        jd.page_count = 0
        jd.original_name = None
        jd.extracted_json = None
        jd.set_index = None
        jd.approved = False
        jd.gk2_approved = False
        # An emptied slot row is a plain slot again - the next file put in it is a PDF unless
        # whoever fills it says otherwise (an Excel sheet marks itself).
        jd.source_kind = "pdf"
        jd.sheet_name = None
    else:
        db.delete(jd)
        db.flush()
        for i, d in enumerate(x for x in siblings if x.id != jd.id):
            d.file_index = i
    return doc_dir


@router.delete("/jobs/{job_id}/documents/{job_document_id}/file", response_model=JobDetailOut)
def delete_job_document_file(
    job_id: str,
    job_document_id: str,
    park: bool = False,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Remove ONE file from a slot — the wrong invoice, uploaded by mistake.

    `park=true` keeps its pages on the Unclassified pile instead of destroying them, so the
    operator can drag them back (see _park_pages_as_unclassified). OPT-IN, not the default,
    because this same endpoint is also the second half of every MOVE and MERGE: the frontend
    copies the document somewhere else first and then calls this on the source, and parking
    there would leave a duplicate of a document that was never actually removed. Only the
    genuine "Remove"/"Delete" actions ask for it; a reupload does not either, since its
    replacement is already on the way and the superseded copy would just be clutter.
    """
    job = _load_job(db, job_id, scope, user)
    jd = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if jd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found on this job")

    if park and jd.file_path:
        _park_pages_as_unclassified(db, job, jd, list(range(1, (jd.page_count or 0) + 1)))
    doc_dir = _remove_document_file(db, job, jd)
    db.commit()
    shutil.rmtree(doc_dir, ignore_errors=True)
    db.refresh(job)
    return _build_detail(db, job)


@router.delete("/jobs/{job_id}/documents/{job_document_id}/pages/{page_number}", response_model=JobDetailOut)
def delete_job_document_page(
    job_id: str,
    job_document_id: str,
    page_number: int,
    park: bool = False,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Cuts ONE page out of a multi-page document, rebuilding it from its remaining pages - the
    second half of "Move page N to another slot" (the frontend calls
    copy_job_document_page_to_slot FIRST, landing a copy of the page elsewhere, then this to
    remove it from here).

    If this is the document's ONLY remaining page, removing it IS removing the whole document -
    handled by the exact same path delete_job_document_file already uses
    (_remove_document_file), not treated as a special case of page-cutting.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    jd = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if jd is None or not jd.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if page_number < 1 or page_number > jd.page_count:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That page does not exist on this document.")

    # Parked BEFORE anything is torn down - the rendered image this copies from lives in the
    # directory the single-page branch is about to delete, and in the pages/ directory the
    # multi-page branch is about to wipe and re-render. See _park_pages_as_unclassified.
    if park:
        _park_pages_as_unclassified(db, job, jd, [page_number])

    if jd.page_count == 1:
        doc_dir = _remove_document_file(db, job, jd)
        db.commit()
        shutil.rmtree(doc_dir, ignore_errors=True)
        db.refresh(job)
        return _build_detail(db, job)

    src_path = Path(jd.file_path)
    if src_path.suffix.lower() != ".pdf":
        # Every other allowed type (.png/.jpg/.jpeg) is inherently single-page, so page_count
        # being > 1 here while the file isn't a PDF would mean something is already wrong.
        raise HTTPException(status_code=422, detail="Only a multi-page PDF document can have a single page removed.")
    if not src_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The document's file is missing on disk.")

    import fitz  # PyMuPDF

    # What was read from THIS page goes; everything else on the document and on the job stays.
    # Done first - it goes by the pages as they are still numbered. See _drop_page_values.
    placed = job.status != "draft" and _drop_page_values(db, job, jd, page_number)

    doc = fitz.open(src_path)
    try:
        doc.delete_page(page_number - 1)
        rebuilt = doc.tobytes()
    finally:
        doc.close()
    # fitz refuses to save a document back over the file it was opened from directly - write
    # the rebuilt bytes out ourselves, same as every other place in this file that lands file
    # content on disk.
    src_path.write_bytes(rebuilt)

    pages_dir = _job_doc_dir(jd.id) / "pages"
    shutil.rmtree(pages_dir, ignore_errors=True)
    jd.page_count = _render_pages(src_path, pages_dir)
    # The OCR cache and the stored OCR record follow the new page numbers. When the page's
    # values could not be placed (never OCR'd), the record is cleared instead - that is what
    # shows "needs re-extraction" on this document - and nothing was removed.
    _renumber_page_caches(jd, page_number, placed)
    if not placed and job.status != "draft":
        job.needs_reextraction = True
    # The approved content just changed under this slot - same reasoning _remove_document_file
    # already applies to a whole-file swap: a stale approval must not silently attach itself to
    # content nobody has actually reviewed yet.
    jd.approved = False
    jd.gk2_approved = False

    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.delete(
    "/jobs/{job_id}/documents/{job_document_id}/rows/{row_index}",
    response_model=JobDetailOut,
)
def delete_job_document_row(
    job_id: str,
    job_document_id: str,
    row_index: int,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Removes ONE product line from a document - every value read for it, and every
    reference-sheet lookup hung off it (its CTH, RITC and so on).

    An invoice's line items are read off the page, and the reader sometimes finds rows that
    are not products: a subtotal band, a repeated header on page 2, a note in the goods
    table. Those then demand a CTH and a quantity like any other line and block submission
    over paperwork that does not exist. Until now the only way out was to re-extract the
    whole document and hope.

    The remaining lines are RENUMBERED to stay 1..N. Nothing requires row_index to be
    contiguous - it is used for grouping and ordering, never as an array index - but the
    screen prints it as "Product 3", and so do the validation messages that name an
    unanswered line ("CTH (line 3)"). Leaving a hole would mean a job showing Product 1, 3, 4
    and an error quoting a line number that is not the one the operator is looking at.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish.",
        )
    jd = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if jd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    # A product line is written in TWO shapes, and both have to go or the line only half
    # disappears:
    #
    #   values read off the page   carry this document's job_document_id
    #   per-row custom fields      carry NO job_document_id at all - the CTH, the Dump CTH
    #                              Number, the Combined Description, the duty notifications.
    #                              They are keyed on (set_index, row_index) instead.
    #
    # Scoping this by job_document_id alone, as it first did, matched only the first group.
    # On JOB-FAA342 that was 0 of row 4's 13 values: the line's description and its CTH
    # stayed behind, still demanding a customs code for a product that was gone from view.
    #
    # set_index is what keeps "row 1" unambiguous on a job carrying several invoices - set
    # 1's row 1 and set 3's row 1 are different products. Blank normalises to 1, the same way
    # the per-row write loop and the screen itself both normalise it.
    set_index = jd.set_index or 1

    # ...EXCEPT on a document whose rows are its own standalone table.
    #
    # A Bill of Lading's container rows are numbered 1, 2, 3 exactly as an invoice's product
    # lines are, and they count containers, not products. Taking the union above on such a
    # document deleted the PRODUCT's per-row fields at the same row number and then renumbered
    # the rest to close the gap - so removing container 2 deleted product 2's CTH and shifted
    # products 3..11's codes up one, onto the wrong products.
    #
    # Seen on JOB-8BA341 (production, 2026-11-10 13:13:33: "deleted product line 2 from
    # <Bill of lading> (10 lines left)"). The visible symptom was product 11 losing its CTH
    # box; the damage underneath was every code from product 3 onward sitting against the
    # wrong line, which is a wrong customs declaration on nine products and nothing on screen
    # to say so.
    #
    # Same test the screen and the extraction slot-builder both make: a document whose
    # row-indexed labels are ALL standalone marks is its own table, and a delete there touches
    # only its own rows.
    group_for_doc = db.get(TemplateGroup, job.group_id)
    standalone_labels = _standalone_mark_labels(group_for_doc) if group_for_doc else set()
    own_row_labels = {
        r[0]
        for r in db.query(JobFieldValue.label_name)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id == jd.id,
                JobFieldValue.row_index.isnot(None))
        .distinct().all()
    }
    doc_is_standalone_table = bool(own_row_labels) and own_row_labels <= standalone_labels

    scope_filter = (
        JobFieldValue.job_document_id == jd.id
        if doc_is_standalone_table
        else or_(
            JobFieldValue.job_document_id == jd.id,
            and_(
                JobFieldValue.custom_field_id.isnot(None),
                func.coalesce(JobFieldValue.set_index, 1) == set_index,
            ),
        )
    )
    rows = (
        db.query(JobFieldValue)
        .filter(
            JobFieldValue.job_id == job.id,
            JobFieldValue.row_index.isnot(None),
            scope_filter,
        )
        .all()
    )
    doomed = [fv for fv in rows if fv.row_index == row_index]
    if not doomed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That product line does not exist on this document.",
        )
    # Refuse to empty the table. A document with no line items at all is not a state any
    # other screen is built for, and "delete them one by one until none are left" is far
    # more likely to be a mistake than an intention - removing the document itself is the
    # real action there, and it already exists.
    remaining_indexes = sorted({fv.row_index for fv in rows if fv.row_index != row_index})
    if not remaining_indexes:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is the only product line left. Remove the document itself instead.",
        )

    for fv in doomed:
        db.delete(fv)
    # Close the gap: 1..N in their existing order, so what the screen prints and what a
    # validation message quotes keep agreeing.
    renumber = {old: new for new, old in enumerate(remaining_indexes, start=1)}
    for fv in rows:
        if fv.row_index in renumber and renumber[fv.row_index] != fv.row_index:
            fv.row_index = renumber[fv.row_index]

    # The operator has changed what this document says, so an earlier approval of it no
    # longer covers what is there now - the same reasoning delete_job_document_page uses.
    jd.approved = False
    jd.gk2_approved = False

    db.commit()
    db.refresh(job)
    logger.info("job %s: deleted product line %s from %s (%s lines left)",
                job.reference, row_index, jd.id, len(remaining_indexes))
    return _build_detail(db, job)


@router.post(
    "/jobs/{job_id}/documents/{job_document_id}/rows",
    response_model=JobDetailOut,
)
def add_job_document_row(
    job_id: str,
    job_document_id: str,
    after_row: int | None = Body(None, embed=True),
    count: int = Body(1, embed=True),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """Add ONE empty product line to a document, for the operator to type into.

    The counterpart of delete_job_document_row, and needed for the same reason from the other
    side: the reader does not always return every line. A dense, sideways Allison invoice has
    come back with its goods read correctly and one or three lines simply missing, and until
    now the only remedy was to re-extract the whole document and hope the next reading found
    them - which costs a call, takes minutes, and may lose lines it found the first time.

    The new line is given the SAME SHAPE as the lines already there: every label those rows
    carry, with the same mark, template document and custom-field identity, left empty. That
    matters because a product line is written in two shapes - values read off the page carry
    this document's job_document_id, while per-row custom fields (CTH, Dump CTH Number,
    Combined Description, the duty notifications) carry none and are keyed on
    (set_index, row_index). A line missing the second shape would show on screen with no CTH
    box at all, which is the fault delete_job_document_row's comment describes from the other
    direction.

    `after_row` says where: the new lines go directly after that line number, and everything
    below shifts down to keep the numbering 1..N - the same closing-up delete does, in
    reverse. Left out, they go on the END, so nothing already on screen moves under the
    operator's hands. `count` says how many, because a reader that missed one line has often
    missed three together.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish.",
        )
    jd = (
        db.query(JobDocument)
        .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
        .first()
    )
    if jd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    set_index = jd.set_index or 1
    group_for_doc = db.get(TemplateGroup, job.group_id)
    standalone_labels = _standalone_mark_labels(group_for_doc) if group_for_doc else set()
    own_row_labels = {
        r[0]
        for r in db.query(JobFieldValue.label_name)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id == jd.id,
                JobFieldValue.row_index.isnot(None))
        .distinct().all()
    }
    doc_is_standalone_table = bool(own_row_labels) and own_row_labels <= standalone_labels
    scope_filter = (
        JobFieldValue.job_document_id == jd.id
        if doc_is_standalone_table
        else or_(
            JobFieldValue.job_document_id == jd.id,
            and_(
                JobFieldValue.custom_field_id.isnot(None),
                func.coalesce(JobFieldValue.set_index, 1) == set_index,
            ),
        )
    )
    rows = (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                scope_filter)
        .all()
    )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This document has no product lines to copy the shape of yet - read it first.",
        )

    how_many = max(1, min(int(count or 1), 50))   # a slip on the keyboard must not add 900

    # The shape of the LAST line, not the first: on a document whose later lines carry a field
    # the first one does not, copying line 1 would hand the operator a line missing that box.
    last_index = max(fv.row_index for fv in rows)
    shape = [fv for fv in rows if fv.row_index == last_index]

    if after_row is None:
        first_new = last_index + 1
    else:
        if after_row < 0 or after_row > last_index:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"There is no product line {after_row} on this document.",
            )
        # Make room: everything below the insertion point shifts down by how_many, so the
        # numbering stays 1..N and what the screen prints keeps agreeing with what a
        # validation message quotes. Highest first, or two lines would collide on the way.
        for fv in sorted(rows, key=lambda f: f.row_index, reverse=True):
            if fv.row_index > after_row:
                fv.row_index += how_many
        db.flush()
        first_new = after_row + 1

    seen: set[tuple] = set()
    created = 0
    for offset in range(how_many):
        for fv in shape:
            key = (fv.label_name, fv.custom_field_id, fv.job_document_id)
            if offset == 0:
                if key in seen:
                    continue
                seen.add(key)
            elif key not in seen:
                continue
            db.add(JobFieldValue(
                tenant_id=job.tenant_id,
                job_id=job.id,
                mark_id=fv.mark_id,
                custom_field_id=fv.custom_field_id,
                template_document_id=fv.template_document_id,
                job_document_id=fv.job_document_id,
                label_name=fv.label_name,
                row_index=first_new + offset,
                set_index=fv.set_index,
                extracted_value="",
            ))
            created += 1

    # The operator has changed what this document says, so an earlier approval of it no longer
    # covers what is there now - the same reasoning delete_job_document_row uses.
    jd.approved = False
    jd.gk2_approved = False

    db.commit()
    db.refresh(job)
    logger.info("job %s: added %s empty product line(s) at %s on %s (%s field(s))",
                job.reference, how_many, first_new, jd.id, created)
    return _build_detail(db, job)


CLASSIFY_EXTS = {".pdf", ".png", ".jpg", ".jpeg"}
# Any other image (TIFF, BMP, GIF, WebP ...) becomes a PDF first - app/core/image_convert.py.
from app.core.image_convert import CONVERT_EXTS as _IMAGE_CONVERT_EXTS  # noqa: E402
from app.core.extraction_engines import reads_page_images
# Word/Excel files are converted to PDF before classification ever sees them (see
# app.core.office_convert) - accepted at the upload boundary alongside CLASSIFY_EXTS, but never
# themselves passed to the classifier.
UPLOAD_EXTS = CLASSIFY_EXTS | {".doc", ".docx", ".xls", ".xlsx"} | _IMAGE_CONVERT_EXTS


def _classify_and_place_files(
    db: Session, job: Job, group: "TemplateGroup", candidates: list[dict],
    extraction_engine: str, vision_engine_model: str,
    files: list[tuple[str, bytes]], debug: bool = False, is_rerun: bool = False,
) -> dict:
    """Shared core of Smart Upload: classify `files` (already read into memory, any ZIPs
    already unpacked) against `candidates` and place each into the right document slot(s) on
    `job`, splitting/merging as needed. `files` is a list of (filename, bytes).

    Used by both the real upload endpoint (smart_upload, below) and reclassify_documents
    (re-runs this on a job's own already-uploaded files, in place, once a classifier fix needs
    to be applied retroactively) - identical logic either way, just a different source for
    `files`.

    is_rerun: passed straight through to every record_billable_pages call this function makes -
    False for smart_upload's own call (a job's first time through this pipeline), True for
    reclassify_documents' (an explicit re-run of pages already billed once). See
    BillablePageEvent.is_rerun's own docstring.
    """
    import uuid

    import fitz  # PyMuPDF

    from app.core.image_convert import convert_files

    files = convert_files(files)          # TIFF / BMP / GIF / WebP ... -> PDF

    from app.core import doc_sets, office_convert

    # This group's own shipping mode (Sea Import / Air Import / Sea Export / Air Export) picks
    # which classifier module actually does the work below - see classifier_module's own
    # docstring for why each mode is kept fully separate.
    clf = classifier_module(group.mode)

    if not files:
        raise HTTPException(status_code=422, detail="No PDF/image/Word/Excel files found to classify.")

    tmp = Path(get_settings().uploads_dir) / "_classify" / job.id
    shutil.rmtree(tmp, ignore_errors=True)
    results: list[dict] = []
    # Word -> one PDF, Excel -> one PDF per worksheet (see app.core.office_convert) - done
    # BEFORE the per-file prepare loop below, so everything that loop sees is already a real
    # PDF/image and needs no special-casing there. A file that fails to convert is reported the
    # same way an unreadable PDF already is, rather than silently vanishing from the batch.
    office_work_dir = tmp / "_office"
    converted: list[tuple[str, bytes]] = []
    # Excel by sheet (TemplateGroup.excel_mode = "sheet"): Excel is not converted - each sheet
    # is read from its cells and placed after the PDFs (app/core/excel_intake.py).
    from app.core.excel_intake import intake_excel_files, is_excel, is_sheet_mode

    excel_files: list[tuple[str, bytes]] = []
    if is_sheet_mode(group):
        excel_files = [(n, d) for n, d in files if is_excel(n)]
        files = [(n, d) for n, d in files if not is_excel(n)]
    placed_pdf_texts: dict[str, list[str]] = {}
    for name, data in files:
        ext = Path(name).suffix.lower()
        if ext not in office_convert.OFFICE_EXTS:
            converted.append((name, data))
            continue
        office_work_dir.mkdir(parents=True, exist_ok=True)
        src = office_work_dir / f"{uuid.uuid4().hex}{ext}"
        src.write_bytes(data)
        try:
            if ext in office_convert.WORD_EXTS:
                pdf = office_convert.convert_word_to_pdf(src, office_work_dir, office_work_dir)
                converted.append((f"{Path(name).stem}.pdf", pdf.read_bytes()))
            else:
                for sheet_name, pdf in office_convert.convert_excel_sheets_to_pdfs(
                    src, office_work_dir, office_work_dir
                ):
                    converted.append((f"{Path(name).stem} - {sheet_name}.pdf", pdf.read_bytes()))
        except office_convert.OfficeConversionFailed as exc:
            results.append({"filename": name, "matched": [], "error": str(exc)})
    files = converted
    # A page the classifier cannot confidently place lives here PERMANENTLY, not in `tmp`
    # above - `tmp` is unconditionally wiped in the `finally` below no matter how
    # classification goes, which used to mean a page nobody could place was gone with no
    # trace it ever existed (see UnmatchedUploadPage's own docstring).
    unmatched_dir = Path(get_settings().uploads_dir) / "jobs" / job.id / "unmatched"
    custom_filter_texts = get_active_custom_filter_texts(db)

    def _extend_kept_pages_for_item(item: dict) -> None:
        """OCR whatever real pages of this file were never examined for classification (it
        stops at page 6 - see the cap above), extending item["kept_pages"]/["kept_original"]
        in place to cover the whole file. Idempotent - a second call is a no-op once already
        extended, since it compares against len(item["kept_pages"]) rather than the original
        cap. Only ever called for a claim that plausibly continues past what was examined (see
        its call site) - most uploads never pay this extra OCR at all.
        """
        already = len(item["kept_pages"])
        if item["real_page_count"] <= already:
            return
        extra_raw: list[str] = []
        extra_tokens: list[list[dict]] = []
        with fitz.open(stream=item["blob"], filetype="pdf") as doc:
            for i in range(already + 1, item["real_page_count"] + 1):
                png = item["fdir"] / "pages" / f"page_{i}.png"
                if not png.exists():
                    doc[i - 1].get_pixmap(dpi=150).save(png)
                    from app.core.docai import save_text_layer

                    save_text_layer(doc[i - 1], png)   # OCR_ENGINE=pdftext only
                try:
                    got = ocr_page_image(png)
                    extra_raw.append(got.get("text", ""))
                    extra_tokens.append(got.get("tokens") or [])
                except Exception:  # noqa: BLE001 — OCR down; this page just reads as blank
                    extra_raw.append("")
                    extra_tokens.append([])
        # Billed the same way as the initial OCR pass above (every page, blank too) - these pages past
        # the <=6-page cap are only ever rendered and OCR'd here, the first time a claim
        # actually needs them, so this IS their one OCR pass, whatever this function's own
        # docstring's idempotency note says about a second call being a no-op (it never re-runs
        # this block for the same item).
        record_billable_pages(
            db, job, len(extra_raw), is_rerun=is_rerun,
        )
        extra_kept, extra_dropped = filter_pages_with_custom(extra_raw, custom_filter_texts, item["name"])
        extra_kept_original = [already + p for p in kept_page_to_original(len(extra_raw), extra_dropped)]
        item["kept_pages"] = item["kept_pages"] + extra_kept
        item["kept_original"] = item["kept_original"] + extra_kept_original
        # kept_tokens must stay the same length as kept_pages, or index i of one stops being
        # index i of the other and the layout read answers for the wrong page.
        kept_drop = set(extra_dropped)
        item["kept_tokens"] = (item.get("kept_tokens") or []) + [
            toks for n, toks in enumerate(extra_tokens, start=1) if n not in kept_drop
        ]

    try:
        # PREPARE every file first, then assign them together. One slot can only take one file
        # and the whole set has to be weighed at once to decide which file that is - classifying
        # each file on its own and writing it straight in is what let one invoice fill both the
        # Invoice and the Packing List slot while the real packing list was dropped.
        prepared: list[dict] = []
        for idx, (name, data) in enumerate(files):
            ext = Path(name).suffix.lower() or ".pdf"
            if ext not in CLASSIFY_EXTS:
                continue
            fdir = tmp / str(idx)
            (fdir / "pages").mkdir(parents=True, exist_ok=True)
            orig = fdir / f"f{ext}"
            orig.write_bytes(data)

            text = ""
            img_path = None
            try:
                page_count = 0
                real_page_count = 0
                with fitz.open(orig) as doc:
                    real_page_count = doc.page_count
                    for i, page in enumerate(doc, start=1):
                        # Every page, however many - no page limit (see page_filter). The
                        # extension further down is kept for safety but no longer has pages
                        # past a cap to reach.
                        png = fdir / "pages" / f"page_{i}.png"
                        page.get_pixmap(dpi=150).save(png)
                        from app.core.docai import save_text_layer

                        save_text_layer(page, png)   # OCR_ENGINE=pdftext only
                        if i == 1:
                            img_path = png
                        page_count = i
                # OCR EVERY page (labelled) so a page-1-BL / page-2-PL combo is detected.
                raw_pages = []
                # Each page's WORDS with their positions, kept beside its text. The flat text
                # cannot tell a column header from the value printed under it (see
                # doc_sets.invoice_number_from_tokens); the geometry can.
                raw_tokens: list[list[dict]] = []
                # Several pages at once when switched on (app/core/parallel_ocr.py); with
                # parallel_ocr_workers=1 this is the old page-by-page loop. A failed page still
                # comes back as empty text, classified from its image as before.
                from app.core.parallel_ocr import ocr_pages, workers_for

                for got in ocr_pages([fdir / "pages" / f"page_{i}.png" for i in range(1, page_count + 1)],
                                     workers=workers_for(False), label=name, ocr=ocr_page_image):
                    raw_pages.append(got.get("text", ""))
                    raw_tokens.append(got.get("tokens") or [])
                # Billed HERE, not when (or if) a page ends up in a real document - every page
                # with real OCR text in this loop was just sent to Document AI, which costs the
                # same whether it goes on to classify correctly, lands in Unclassified, or this
                # whole run is a reclassify re-processing pages already billed once before. By
                # request: the cost is the OCR pass itself, not the outcome, and a reclassify is
                # its own fresh processing cost too, not a free re-run. EVERY page is billed,
                # blank ones included (by request, 2026-11-19: a blank page costs the same render
                # and OCR call as any other). Every later call site that used to bill once a page became part of a real
                # document (the cluster write below, and both assign_unclassified_page branches
                # further down) no longer does, so a page is billed exactly once per OCR pass,
                # never twice for the same pass.
                record_billable_pages(
                    db, job, len(raw_pages), is_rerun=is_rerun,
                )
                # Carrier terms out before CLASSIFYING, not only before extracting. Those 39,000
                # characters of legal prose define "Freight", "Packing List", "Package" and
                # "invoice", which is how one 2-page bill of lading came to match every slot on
                # the template and overwrite the real freight certificate.
                kept_pages, dropped_pages = filter_pages_with_custom(raw_pages, custom_filter_texts, name)
                if dropped_pages:
                    logger.info("smart upload: %s - ignoring page(s) %s, carrier terms",
                                name, dropped_pages)
                text = "\n\n".join(f"=== PAGE {n} ===\n{t}"
                                   for n, t in enumerate(kept_pages, start=1) if t.strip())
            except Exception:  # noqa: BLE001
                results.append({"filename": name, "matched": [], "error": "unreadable"})
                continue
            kept_original = kept_page_to_original(page_count, dropped_pages)
            prepared.append({"name": name, "ext": ext, "blob": data,
                             "text": text, "image": img_path,
                             "drop_pages": dropped_pages, "page_count": page_count,
                             # The PDF's REAL page count, independent of the classification
                             # cap above (page_count stops at 6) - a claim covering every page
                             # that WAS examined, on a file with more pages than that, needs
                             # this to know there is more of itself still unexamined. See its
                             # use for the multi-invoice-per-file split below.
                             "real_page_count": real_page_count,
                             "fdir": fdir, "kept_pages": kept_pages,
                             # Same pages as kept_pages, same order - filtered through the
                             # identical kept->original map so index i of one is index i of
                             # the other.
                             "kept_tokens": [raw_tokens[o - 1] for o in kept_original
                                             if o - 1 < len(raw_tokens)],
                             "kept_original": kept_original,
                             # Every kept page's own image, keyed by its KEPT-page number -
                             # used only by the vision engine's per-page classifier
                             # (classify_pages_from_images), which judges each page on its
                             # own instead of the whole file's combined OCR text.
                             "page_images": [
                                 (i, fdir / "pages" / f"page_{kept_original[i - 1] if i - 1 < len(kept_original) else i}.png")
                                 for i in range(1, len(kept_pages) + 1)
                             ]})

        # Persist every KEPT page to the database before classification runs at all - an
        # OpenAI outage partway through a batch of several files used to lose every page's
        # OCR text along with it (the temp dir is wiped regardless, in `finally` below);
        # now the text and a permanent copy of the page image already exist independently
        # of whether classification ever completes. Pruned back down to just the pages that
        # stay genuinely unresolved once classification has actually run, below.
        unmatched_dir.mkdir(parents=True, exist_ok=True)
        pages_by_file: list[list] = []
        for item in prepared:
            rows: list = []
            for i, page_text in enumerate(item["kept_pages"], start=1):
                if not page_text.strip():
                    rows.append(None)
                    continue
                orig_idx = item["kept_original"][i - 1] if i - 1 < len(item["kept_original"]) else i
                src_png = item["fdir"] / "pages" / f"page_{orig_idx}.png"
                dest = unmatched_dir / f"{uuid.uuid4()}.png"
                if src_png.exists():
                    shutil.copy(src_png, dest)
                row = UnmatchedUploadPage(
                    tenant_id=job.tenant_id, job_id=job.id,
                    original_filename=item["name"][:255], page_number=i,
                    image_path=str(dest), ocr_text=page_text,
                )
                db.add(row)
                rows.append(row)
            pages_by_file.append(rows)
        db.commit()

        if prepared and db.query(JobDocument.id).join(
                TemplateDocument, TemplateDocument.id == JobDocument.template_document_id).filter(
                JobDocument.job_id == job.id, JobDocument.file_path.isnot(None),
                func.lower(TemplateDocument.doc_type) == "invoice").first():
            for item in prepared:       # classifier_common._is_the_only_invoice
                item["job_has_invoice"] = True
        claims_per_file = (
            clf.assign_documents_detailed(
                prepared, candidates, engine=extraction_engine, vision_model=vision_engine_model,
                # Classify every page on its own instead of page 1 alone, fixing a
                # combined/multi-page file sometimes assigning the wrong page to the wrong
                # slot - email_puller's own call to this same function does the same.
                per_page_vision=True,
                tenant_id=job.tenant_id,
                unread_titles=getattr(group, "unread_page_titles", None),
                freight_bills_apart=bool(getattr(group, "freight_bills_apart", False)),
            )
            if prepared else []
        )
        # Pages the template keeps but never reads (pharma EXPORT INVOICE / TAX INVOICE): out of
        # every slot, left in Unclassified under "Not read: <title>" - see
        # classifier_common.withhold_unread_title_pages. No setting = nothing changes.
        unread_pages = withhold_unread_title_pages(prepared, claims_per_file,
                                                   getattr(group, "unread_page_titles", None))
        for _fi, _held in unread_pages.items():
            for _p, _title in _held.items():
                _row = pages_by_file[_fi][_p - 1] if _p - 1 < len(pages_by_file[_fi]) else None
                if _row is not None:
                    _row.group_label = (UNREAD_LABEL_PREFIX + _title)[:100]
        unread_item_ids = {id(prepared[_fi]) for _fi in unread_pages}
        # First pass, per uploaded file: drop the weak ai_second claims, prune now-claimed
        # unmatched-page staging rows, and work out whether this file's strong claims need
        # splitting apart at all (more than one, and it's a real PDF to carve pages from).
        # None of this changes with the cross-file grouping pass below - it is still a
        # per-file question.
        pending: list[dict] = []  # one entry per (item, strong claim), across every file
        split_by_item_id: dict[int, bool] = {}
        result_by_item_id: dict[int, dict] = {}
        key_doc_type = {c["key"]: c["doc_type"] for c in candidates}
        for item, claims, unmatched_rows in zip(prepared, claims_per_file, pages_by_file):
            # The AI second-opinion pathway (_ai_verify_second_type, source "ai_second") is
            # the weakest signal assign_documents_detailed produces - a narrow, loosely-worded
            # "does this ALSO contain Y" call with no regex anchor, consulted only because
            # nothing more reliable recognised the wording. Found live via email_puller's own
            # jobs: it accepted an ordinary invoice's own routine freight cost line as "this is
            # ALSO a Freight Certificate", and separately a plain single-page House BL as
            # "this is ALSO a Packing List" - two different document pairs, same underlying
            # weak-signal cause. Rather than keep hand-tuning prompts pair by pair, a weak
            # claim never silently fills a real slot here either - dropped, and (unless the
            # SAME page also has a real claim from a stronger source) the page stays staged as
            # Unclassified for a person to resolve by hand.
            strong_claims = [c for c in claims if c.get("source") != "ai_second"]
            for c in claims:
                if c.get("source") == "ai_second":
                    logger.info(
                        "smart-upload classify: %s - dropped a weak AI second-opinion claim "
                        "on %s (page(s) %s) - left for an operator to confirm instead of "
                        "silently duplicating into that slot",
                        item["name"], c["key"], c["pages"])
            # Every page a STRONG claim actually covers is now a real JobDocument - its
            # staging row has done its job (and would otherwise show the operator a page
            # that already lives somewhere real). A page only a weak claim covered is
            # deliberately NOT pruned - see above.
            claimed_pages = {p for c in strong_claims for p in c["pages"]}
            for i, row in enumerate(unmatched_rows, start=1):
                if row is not None and i in claimed_pages:
                    # The staging copy made for this page (see the persist loop above) is
                    # now redundant too - a claimed page lives on in its real JobDocument,
                    # so the copy under unmatched/ must go with the row, not outlive it as
                    # an orphaned file nothing ever points to again.
                    if row.image_path:
                        Path(row.image_path).unlink(missing_ok=True)
                    db.delete(row)
            result_by_item_id[id(item)] = {"filename": item["name"], "matched": []}
            if debug:
                result_by_item_id[id(item)]["debug_text"] = item["text"][:6000]
                result_by_item_id[id(item)]["debug_claims"] = claims
            item_pending_count = 0
            item_claimed_pages: set[int] = set()
            for claim in strong_claims:
                doc_type = key_doc_type.get(claim["key"])
                claim_pages = claim["pages"]
                # A claim reaching all the way to the LAST page classification actually
                # examined (the <=6 cap), on a file with more real pages than that, likely
                # continues beyond what was looked at - JOB-A58BCB: a 40-page Invoice
                # attachment, only pages 1-6 ever OCR'd for classification. Extend to the
                # file's real end before deciding whether/where to split, or every page past
                # the cap would be silently lost once this claim's own pages get carved out of
                # the original file below (rather than the "use the whole blob" shortcut that
                # applied before this feature existed).
                if (
                    doc_type in doc_sets.GROUPABLE_DOC_TYPES
                    and item["real_page_count"] > item["page_count"]
                    and claim_pages
                    and max(claim_pages) >= len(item["kept_pages"])
                ):
                    before = len(item["kept_pages"])
                    _extend_kept_pages_for_item(item)
                    extended_pages = list(range(before + 1, len(item["kept_pages"]) + 1))
                    if extended_pages:
                        # Found live, JOB-5E6FC2: blindly trusting that every remaining real
                        # page continues THIS claim silently swallowed an unrelated Air
                        # Waybill, a freight forwarder's own Tax Invoice, and a page of
                        # carrier Terms & Conditions into the Invoice slot - all three just
                        # happened to sit past the <=6-page classification cap on a file
                        # whose real Invoice content also reached that same cap. Re-classify
                        # the newly OCR'd pages on their own before trusting any of them: a
                        # page confirmed as the SAME key extends the claim; a page confirmed
                        # as a DIFFERENT candidate's key (the Air Waybill, say) gets its own
                        # document in its own slot instead (see other_claims below); only a
                        # page matching neither is staged as a genuine Unclassified page for
                        # an operator to place by hand - never kept as "more of the same
                        # document" purely because it comes after the cap.
                        non_blank = [p for p in extended_pages if item["kept_pages"][p - 1].strip()]
                        extension_text = "\n\n".join(
                            f"=== PAGE {n} ===\n{item['kept_pages'][p - 1]}"
                            for n, p in enumerate(non_blank, start=1)
                        )
                        extension_claims = (
                            clf.classify_document(item["name"], extension_text, None, candidates)
                            if extension_text.strip() else []
                        )
                        confirmed: set[int] = set()
                        other_claims: list[dict] = []
                        for ec in extension_claims:
                            if ec.get("source") == "ai_second":
                                continue
                            mapped = [non_blank[p - 1] for p in ec["pages"]
                                      if 1 <= p <= len(non_blank)]
                            if not mapped:
                                continue
                            if ec["key"] == claim["key"]:
                                confirmed |= set(mapped)
                            else:
                                # A genuinely different document living past the cap on the
                                # SAME file - an Air Waybill or a separate Tax Invoice tacked
                                # onto an Invoice attachment, say. It has real evidence for its
                                # own candidate slot, so it gets its own document there instead
                                # of either being swallowed into this claim or going unplaced.
                                other_claims.append({**ec, "pages": mapped})
                                confirmed |= set(mapped)
                        claim_pages = claim_pages + sorted(confirmed - {p for oc in other_claims for p in oc["pages"]})
                        for oc in other_claims:
                            # Its own document, carved out of the same file - so it counts
                            # towards "this file holds more than one document" below.
                            item_pending_count += 1
                            item_claimed_pages |= set(oc["pages"])
                            other_doc_type = key_doc_type.get(oc["key"])
                            other_number = None
                            if other_doc_type in doc_sets.GROUPABLE_DOC_TYPES:
                                other_text = "\n".join(
                                    item["kept_pages"][p - 1] for p in oc["pages"]
                                    if 1 <= p <= len(item["kept_pages"]))
                                other_number = doc_sets.extract_invoice_number_from_text(
                                    other_doc_type, other_text)
                            pending.append({"item": item, "claim": oc, "key": oc["key"],
                                            "number": other_number})
                        for p in extended_pages:
                            page_text = item["kept_pages"][p - 1]
                            if p in confirmed or not page_text.strip():
                                continue
                            orig_idx = (item["kept_original"][p - 1]
                                        if p - 1 < len(item["kept_original"]) else p)
                            src_png = item["fdir"] / "pages" / f"page_{orig_idx}.png"
                            dest = unmatched_dir / f"{uuid.uuid4()}.png"
                            if src_png.exists():
                                shutil.copy(src_png, dest)
                            db.add(UnmatchedUploadPage(
                                tenant_id=job.tenant_id, job_id=job.id,
                                original_filename=item["name"][:255], page_number=p,
                                image_path=str(dest), ocr_text=page_text,
                            ))
                # A combined multi-invoice file (several separate invoices back to back) looks
                # like ONE claim to the classifier - every page equally looks like "an Invoice
                # page", so there is nothing here for it to use to tell them apart up front.
                # Split THIS claim's own pages wherever their own printed invoice number
                # actually changes, before the number-based GROUPING below ever runs - that
                # step already turns several same-key claims sharing a number into one document
                # correctly; it only needs to be handed more than one claim in the first place.
                sub_page_groups = [claim_pages]
                # Whether the numbers for these pages had to be read off the page IMAGES.
                # Set below; needed again when each group is named, further down.
                filled_from_images = False
                # What the AI read off each page when it sorted them - it comes first.
                ai_numbers = None
                if doc_type in doc_sets.GROUPABLE_DOC_TYPES:
                    from app.core.scanned_invoice_numbers import ai_page_numbers

                    page_texts = {
                        p: item["kept_pages"][p - 1] for p in claim_pages
                        if 1 <= p <= len(item["kept_pages"])
                    }
                    ai_numbers = ai_page_numbers(doc_type, page_texts, dict(item.get("page_images") or []))
                if ai_numbers and len(claim_pages) > 1:
                    sub_page_groups = doc_sets.split_claim_pages_by_invoice_number(
                        doc_type, page_texts, numbers=ai_numbers)
                elif doc_type in doc_sets.GROUPABLE_DOC_TYPES and len(claim_pages) > 1:
                    # A scanned PDF has no text to read the numbers in: they are read off the
                    # page images, and become those pages' text for the grouping below too.
                    from app.core.scanned_invoice_numbers import fill_scanned_page_texts

                    scanned_texts = fill_scanned_page_texts(doc_type, page_texts, dict(item.get("page_images") or []),
                                                     tenant_id=job.tenant_id)
                    filled_from_images = scanned_texts is not page_texts
                    if filled_from_images:
                        for p, t in scanned_texts.items():
                            item["kept_pages"][p - 1] = t
                        page_texts = scanned_texts
                    kept_toks = item.get("kept_tokens") or []
                    page_tokens = {
                        p: kept_toks[p - 1] for p in claim_pages
                        if 1 <= p <= len(kept_toks)
                    }
                    # The tokens are the OCR of these same pages - the layer that could
                    # NOT read the numbers, which is why the images were asked. Handing
                    # them to the splitter lets them override the answer (see
                    # page_invoice_number: the layout is tried first). JOB-EFFF88 read
                    # every page correctly off the images and still split 2-page invoices
                    # in half, giving each invoice twice.
                    if filled_from_images:
                        page_tokens = None
                    sub_page_groups = doc_sets.split_claim_pages_by_invoice_number(
                        doc_type, page_texts, page_tokens)
                for pages in sub_page_groups:
                    sub_claim = {**claim, "pages": pages}
                    number = None
                    # Read straight off THIS (sub-)claim's own pages - never the whole file's
                    # text, which may carry several invoices at once (that is exactly the case
                    # being split).
                    if doc_type in doc_sets.GROUPABLE_DOC_TYPES:
                        page_text = "\n".join(
                            item["kept_pages"][p - 1] for p in pages
                            if 1 <= p <= len(item["kept_pages"]))
                        kept_toks = item.get("kept_tokens") or []
                        # ...and NOT off the tokens when the images are what could read these
                        # pages. Splitting them apart is only half of it: each group is named
                        # here, and documents sharing a name are grouped into one. Reading the
                        # name off the same broken OCR gave three invoices the same number and
                        # merged them back into one 6-page document (EFFF88-FIX-29473 on SIT:
                        # 5 invoice documents where there should be 7, and two invoices with no
                        # document at all). item["kept_pages"] already holds what the images
                        # read - "Invoice No: <number>" - so the text path answers correctly.
                        number = next((ai_numbers[p] for p in pages if p in (ai_numbers or {})), None) or next(
                            (n for n in (
                                doc_sets.page_invoice_number(
                                    doc_type, item["kept_pages"][p - 1],
                                    None if filled_from_images
                                    else (kept_toks[p - 1] if p - 1 < len(kept_toks) else None))
                                for p in pages if 1 <= p <= len(item["kept_pages"]))
                             if n), None,
                        ) or doc_sets.extract_invoice_number_from_text(doc_type, page_text)
                    pending.append({"item": item, "claim": sub_claim, "key": sub_claim["key"], "number": number})
                    item_pending_count += 1
                    item_claimed_pages |= set(pages)
            # A combined file needs its pages carved apart whenever it ends up contributing
            # more than one real document - whether that's several DIFFERENT types sharing one
            # PDF (the original reason this flag exists) or ONE type that turned out to hold
            # several separate invoices once split above - see merge_pdf_pages below.
            # ...and when its ONE document does not cover the whole file: the pages nobody
            # claimed must not ride along into that slot (see claim_covers_file). They stay in
            # Unclassified, where they were staged above.
            split_by_item_id[id(item)] = item["ext"] == ".pdf" and (
                item_pending_count > 1
                or (item_pending_count == 1
                    and not claim_covers_file(item_claimed_pages, item["kept_pages"]))
                # a held "not read" page must not ride along with the rest of its file - also
                # when it is a scan with no text, which claim_covers_file does not count
                or (item_pending_count == 1 and id(item) in unread_item_ids)
            )

        # Before grouping: drop a claim whose pages say exactly what another claim has
        # already said for the SAME slot.
        #
        # Grouping below is by invoice NUMBER, which is the precise mechanism and handles
        # most of this. It cannot help when no number can be read off the page - then every
        # claim becomes its own document, and two attachments carrying the same paperwork
        # (Invoice.pdf holding the invoice and the packing list, Packing List.pdf holding the
        # same two) fill each slot twice with the same piece of paper. Found on JOB-3DB0E9:
        # the Invoice slot held two invoices and the Packing List slot two packing lists,
        # all four being two documents.
        #
        # Only an EXACT content match is dropped, so three genuinely different invoices still
        # land as three. An unreadable page fingerprints to "" and is never treated as a
        # duplicate of anything.
        seen_by_key: dict[str, set[str]] = {}
        deduped: list[dict] = []
        for p in pending:
            fp = claim_fingerprint(p["item"]["text"] or "", p["claim"].get("pages") or [])
            already = seen_by_key.setdefault(p["key"], set())
            if fp and fp in already:
                logger.info(
                    "smart-upload classify: %s - skipped a second copy of the same document "
                    "for %s, already supplied by another file in this upload",
                    p["item"]["name"], p["key"])
                continue
            if fp:
                already.add(fp)
            deduped.append(p)
        pending = deduped

        # Group claims that share an invoice number (same slot, matching number - see
        # doc_sets.same_number) into ONE document, whether they came from the same file (a
        # combined scan already split by page above) or from SEPARATELY uploaded files (three
        # files, same invoice number, must land as one multi-page document, not three) - the
        # actual feature this whole pass exists for. A claim with no number at all (not a
        # groupable doc_type, or none could be read off the page) keeps today's exact
        # behavior: its own document, independent of every other claim.
        clusters: list[list[dict]] = []
        numbered_by_key: dict[str, list[tuple[str, int]]] = {}
        for p in pending:
            if p["number"] is None:
                clusters.append([p])
                continue
            bucket = numbered_by_key.setdefault(p["key"], [])
            match = next((ci for n, ci in bucket if doc_sets.same_number(n, p["number"])), None)
            if match is None:
                bucket.append((p["number"], len(clusters)))
                clusters.append([p])
            else:
                clusters[match].append(p)
        # A cluster spanning more than one file where any of them isn't a real PDF cannot be
        # merged (merge_pdf_pages only ever reads real PDF pages) - split back into one
        # document per claim rather than guess at a cross-format merge. This never applies to
        # a same-file split (gated on item["ext"] == ".pdf" already above).
        safe_clusters: list[list[dict]] = []
        for c in clusters:
            spans_multiple_files = len({id(x["item"]) for x in c}) > 1
            has_non_pdf = any(x["item"]["ext"] != ".pdf" for x in c)
            if spans_multiple_files and has_non_pdf:
                safe_clusters.extend([p] for p in c)
            else:
                safe_clusters.append(c)
        clusters = safe_clusters

        for cluster in clusters:
            key = cluster[0]["key"]
            # A new row per cluster, so a ZIP of three invoices lands as three invoices
            # instead of three writes over the same slot leaving only the last.
            jd = _slot_for_new_file(db, job, key)
            if jd is None:
                continue
            ddir = _job_doc_dir(jd.id)
            ddir.mkdir(parents=True, exist_ok=True)
            solo_item = cluster[0]["item"]
            if len(cluster) == 1 and not split_by_item_id[id(solo_item)]:
                # The common case, byte for byte identical to before this feature existed: one
                # claim, the only one in its file, kept exactly as uploaded.
                dorig = ddir / f"original{solo_item['ext']}"
                dorig.write_bytes(solo_item["blob"])
                # A page classification found lying sideways / upside down is turned upright
                # in the job's own copy before its pictures are drawn (app/core/page_turn.py).
                turn_document(dorig, turns_for_whole(solo_item))
                jd.original_name = solo_item["name"][:255] or None
                jd.page_count = _render_pages(dorig, ddir / "pages",
                                              skip=solo_item.get("drop_pages"))
            else:
                # Either one claim carved out of a combined file (today's existing "split"
                # case, now just a one-source merge), or several claims from different files
                # sharing an invoice number, genuinely merged into one document.
                sources: list[tuple[bytes, list[int]]] = []
                names: list[str] = []
                page_turns: list[int] = []
                for p in cluster:
                    item, claim = p["item"], p["claim"]
                    kept_original = item["kept_original"]
                    orig_pages = sorted({
                        kept_original[pg - 1] for pg in claim["pages"]
                        if 1 <= pg <= len(kept_original)
                    }) or kept_original
                    sources.append((item["blob"], orig_pages))
                    names.append(item["name"])
                    page_turns.extend(turns_for(item, orig_pages))
                dorig = ddir / "original.pdf"
                dorig.write_bytes(merge_pdf_pages(sources))
                turn_document(dorig, page_turns)
                jd.original_name = (
                    names[0] if len(names) == 1 else f"{names[0]} +{len(names) - 1} more"
                )[:255] or None
                jd.page_count = _render_pages(dorig, ddir / "pages")
            jd.file_path = str(dorig)
            for p in cluster:
                kept_txt = p["item"].get("kept_pages") or []
                placed_pdf_texts.setdefault(key, []).append(
                    "\n".join(kept_txt[pg - 1] for pg in (p["claim"].get("pages") or []) if 1 <= pg <= len(kept_txt)))
            # Not billed here - every page in this cluster was already billed above, the moment
            # it was first OCR'd during classification, regardless of which slot (or none) it
            # ends up in. See that call site's own comment.
            slot_name = next(c["name"] for c in candidates if c["key"] == key)
            for p in cluster:
                result_by_item_id[id(p["item"])]["matched"].append(slot_name)

        for item in prepared:
            row = result_by_item_id[id(item)]
            row["matched"] = row["matched"] or None
            results.append(row)
        # Excel by sheet - after the PDFs, never weighed against them (see excel_intake).
        if excel_files:
            slots: dict[str, JobDocument] = {}
            for jd_row in (db.query(JobDocument).filter(JobDocument.job_id == job.id)
                           .order_by(JobDocument.file_index).all()):
                slots[jd_row.template_document_id] = jd_row       # the last row of each slot
            xl = intake_excel_files(db, job, group, excel_files, candidates, slots,
                                    placed_pdf_texts, is_rerun=is_rerun)
            for name, _data in excel_files:
                got = [line.split(" -> ", 1)[1] for line in xl.placed if line.startswith(f"{name} - ")]
                results.append({"filename": name, "matched": got or None,
                                **({} if got else {"note": "sent to Unclassified"})})
            if xl.skipped or xl.locked:
                notes = dict(job.attachment_notes or {})
                notes["skipped"] = list(notes.get("skipped") or []) + xl.skipped
                notes["locked"] = list(notes.get("locked") or []) + xl.locked
                job.attachment_notes = notes
        db.commit()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    _maybe_auto_extract(db, job)
    db.refresh(job)
    return {"results": results, "detail": _build_detail(db, job).model_dump()}


@router.post("/jobs/{job_id}/smart-upload")
def smart_upload(
    job_id: str,
    files_in: list[UploadFile] = File(..., alias="files"),
    # Verification-only: returns each file's own OCR text and full per-claim evidence
    # alongside the ordinary result, instead of collapsing straight to matched slot names.
    # Never sent by the real Smart Upload UI - added to directly diagnose a real
    # misclassification (a bill of lading and an arrival notice swapping identities) without
    # guessing at what the classifier actually saw.
    debug: bool = False,
    # A password-protected zip: the password typed in the upload dialog, whether to save it for
    # this customer, or "read it without the locked zips".
    zip_password: str | None = Form(None),
    remember_password: bool = Form(False),
    skip_locked: bool = Form(False),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
):
    """Upload any mix of PDFs/images and ZIPs in one go; each file is OCR'd + classified
    (BL/PL/INV/Freight) and routed to the matching document slot(s). A combined file (e.g.
    BL+PL, or three invoices in one PDF) fills every slot/instance it matches. Returns the
    classification summary + updated job detail.

    Several files in one request matter, not just for convenience: the specificity rule below
    (which file wins a contested slot) only works when every file in the batch is classified
    together. Looping one file per request the way the browser used to is why three invoices
    sent one at a time each landed as if it were the ONLY invoice, instead of three rows in
    the same slot.
    """
    job = _load_job(db, job_id, scope, user)
    if is_extraction_paused(db, tenant_id=job.tenant_id):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Extraction is currently paused by an administrator.")
    # Read ONCE, up front, before any tentative row below is ever flushed - the first-ever
    # read of a system setting lazily creates (and commits) its row if none exists yet (see
    # get_system_settings), and doing that lazily deep inside this request, after something
    # tentative was already flushed but not committed, would incidentally commit that
    # half-built state along with it. Same reasoning as email_puller's identical fix.
    extraction_engine = get_extraction_engine(db)
    vision_engine_model = get_settings().vision_engine_model
    if job.status == "extracting":
        # See the identical guard in upload_job_document (same file, above) - same race,
        # same fix.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before adding more.",
        )
    group = db.get(TemplateGroup, job.group_id)
    # `fields` lets a "Custom" document (no built-in content hint) still be classified,
    # by describing itself through the labels configured on it.
    # What this customer's own documents of each type have looked like, taken from the
    # slots they filled by hand. The prompt already describes `reference` to the model
    # as "the customer's own sample of this document"; nothing had ever filled it.
    #
    # This matters more than any wording rule. Nothing in the text of shipping
    # paperwork separates these reliably - every document in a consignment quotes the
    # others - but one customer's invoice and packing list are laid out consistently,
    # and that is what these show.
    samples = document_samples.for_slots(db, [d.id for d in group.documents])
    candidates = [
        {
            "key": d.id,
            "name": d.name,
            "doc_type": d.doc_type,
            "fields": [m.label_name for m in d.marks],
            "reference": samples.get(d.id, ""),
        }
        for d in group.documents
    ]

    # Collect the files to process — each uploaded item as itself, or unzipped if it is a ZIP.
    # A zip is opened by the same unpacker the email puller uses (app/core/attachment_unpack.py):
    # every folder, and zips inside zips; what cannot be read is listed on the job.
    from app.core.attachment_unpack import unpack_attachments

    from app.core.zip_passwords import candidate_passwords, mark_used, save_password

    max_upload = 100 * 1024 * 1024
    files: list[tuple[str, bytes]] = []
    skipped: list[dict] = []
    locked: list[dict] = []
    typed_pw = (zip_password or "").strip()
    zipped_sizes: list[tuple[int, str]] = []
    saved_pw: list[tuple[str, str]] | None = None
    used_pw: list[str] = []
    for uf in files_in:
        # One byte past the limit, so a file that is too big is refused with a clear message
        # instead of being silently cut short (which made a big zip look "invalid").
        content = uf.file.read(max_upload + 1)
        fname = uf.filename or "upload"
        zipped_sizes.append((len(content), fname))
        if len(content) > max_upload:
            raise HTTPException(status_code=422,
                                detail=f"{fname}: larger than {max_upload // (1024 * 1024)} MB - too large to upload.")
        if fname.lower().endswith(".zip"):
            if saved_pw is None:                     # looked up once, only if a zip came
                saved_pw = candidate_passwords(db, job.tenant_id, group_id=job.group_id)
            unpacked = unpack_attachments([(fname, content)], UPLOAD_EXTS,
                                          passwords=([typed_pw] if typed_pw else []) + [pw for _i, pw in saved_pw])
            used_pw.extend(unpacked.used_passwords)
            if any(sk["path"] == fname and sk["reason"].startswith("damaged") for sk in unpacked.skipped):
                raise HTTPException(status_code=422, detail=f"{fname}: invalid ZIP file.")
            files.extend(unpacked.files)
            skipped.extend(unpacked.skipped)
            locked.extend(unpacked.locked)
        else:
            files.append((fname, content))
    if locked and not skip_locked:
        # Asked BEFORE anything is read or billed: the dialog asks for the password and sends
        # the same files again (or says "read it without the locked zips").
        raise HTTPException(status_code=409, detail={
            "code": "zip_password_needed",
            "message": ("A zip is password-protected." if not typed_pw
                        else "That password did not open the zip."),
            "locked": locked,
        })
    if used_pw:
        mark_used(db, [rid for rid, pw in (saved_pw or []) if pw in used_pw])
        if typed_pw and typed_pw in used_pw and remember_password:
            group_row = db.get(TemplateGroup, job.group_id)
            save_password(db, tenant_id=job.tenant_id, label=(group_row.name if group_row else "Zip password"),
                          password=typed_pw, created_by_id=user.id if user else None)
        db.commit()
    # "Hold extraction for a large zip" (TemplateGroup.large_zip_hold): placed, then waits for
    # Run extraction - set before placing, so _maybe_auto_extract leaves it alone.
    biggest_zip = max((size for size, n in zipped_sizes if n.lower().endswith(".zip")), default=0)
    _grp = db.get(TemplateGroup, job.group_id)
    _limit = (getattr(_grp, "large_zip_mb", 5) or 5) if _grp is not None else 5
    if _grp is not None and getattr(_grp, "large_zip_hold", False) is True and biggest_zip > _limit * 1024 * 1024:
        notes = dict(job.attachment_notes or {})
        notes["large_zip"] = {"size_mb": round(biggest_zip / (1024 * 1024), 1), "limit_mb": _limit}
        job.attachment_notes = notes
        db.commit()
    if skipped or locked:
        notes = dict(job.attachment_notes or {})
        notes["skipped"] = (list(notes.get("skipped") or []) + skipped)[:200]
        notes["locked"] = (list(notes.get("locked") or []) + locked)[:200]
        job.attachment_notes = notes
        db.commit()
    if not files:
        if locked:
            raise HTTPException(status_code=422,
                                detail="The zip is password-protected and could not be opened.")
        raise HTTPException(status_code=422, detail="No PDF/image/Word/Excel files found to classify.")

    from app.core.extraction_queue import run_queued

    return run_queued(lambda: _classify_and_place_files(
        db, job, group, candidates, extraction_engine, vision_engine_model, files, debug,
    ))


@router.post("/jobs/{job_id}/reclassify-documents")
def reclassify_documents(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Re-run Smart Upload's own classification on a job's ALREADY-uploaded documents, in
    place - for a job whose documents were placed before a classifier fix shipped (JOB-A58BCB:
    a 40-page Invoice attachment holding 20 separate invoices, which only split correctly once
    the multi-invoice-per-file fix landed). Every currently-uploaded document's own file is fed
    back through _classify_and_place_files exactly as if it had just been uploaded fresh.

    Destructive by design, not an addition: the job's existing documents, and every field value
    tied to one of them, are wiped first and entirely replaced by whatever this fresh
    classification decides - the same "switch place and place properly, don't just add
    alongside" behaviour a real re-upload would have. Re-extraction then runs automatically
    (same as any Smart Upload), so the job ends up fully rebuilt from its own source files, not
    merely re-sorted. Super-Admin only: this discards every correction an operator has already
    made on this job's fields, not just how its documents are organised - a deliberate recovery
    action for a job's whole document set, not something to reach for casually.
    """
    job = _load_job(db, job_id, scope, user)
    # Already entered into the ERP: never read again (it would go back to review as if it were
    # not entered - prod MAA/AI/38302, 38273, 16 Dec 2026). app/core/duplicate_hbl.py
    from app.core.duplicate_hbl import reread_block_reason as _reread_block
    _blocked = _reread_block(db, job)
    if _blocked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_blocked)
    if is_extraction_paused(db, tenant_id=job.tenant_id):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Extraction is currently paused by an administrator.")
    if job.status == "extracting":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are being read right now — wait for extraction to finish before reclassifying.",
        )
    extraction_engine = get_extraction_engine(db)
    vision_engine_model = get_settings().vision_engine_model
    group = db.get(TemplateGroup, job.group_id)
    samples = document_samples.for_slots(db, [d.id for d in group.documents])
    candidates = [
        {
            "key": d.id,
            "name": d.name,
            "doc_type": d.doc_type,
            "fields": [m.label_name for m in d.marks],
            "reference": samples.get(d.id, ""),
        }
        for d in group.documents
    ]

    existing_docs = (
        db.query(JobDocument)
        .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None))
        .order_by(JobDocument.file_index)
        .all()
    )
    if not existing_docs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job has no uploaded documents to reclassify.",
        )
    # The attachments AS THEY ARRIVED, whenever this job came from an email - not the
    # documents currently sitting in its slots.
    #
    # Re-feeding the slots cannot work for a combined attachment. One "Commercial Invoice &
    # Packing List" PDF legitimately fills two slots, so each slot holds its own copy under
    # the SAME original name; handing both back to the classifier is handing it the same
    # document twice. They merge into one document carrying every invoice twice (stored as
    # "<name> +1 more"), and each further reclassify compounds it - production JOB-CB9B46
    # ended up with a 6-page Invoice reading 8667395, 8667396, 8667395, T&C, 8667396, T&C.
    #
    # The slots stay the fallback for a job with no email behind it (Excel entry, a manual
    # upload): there the placed files are the only copy there has ever been.
    from app.core.job_email import original_attachments

    files: list[tuple[str, bytes]] = original_attachments(job.id)
    source = "the original email attachments"
    if not files:
        source = "the documents currently in this job's slots (no original email kept)"
        for jd in existing_docs:
            path = Path(jd.file_path)
            if path.exists():
                files.append((jd.original_name or path.name, path.read_bytes()))
    logger.info("reclassify %s: re-running classification over %s - %d file(s): %s",
                job.reference, source, len(files), ", ".join(n for n, _ in files))
    if not files:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents could not be read from disk - nothing to reclassify.",
        )

    # Wipe this job's documents (JobFieldValue rows tied to one of them cascade-delete - see
    # JobFieldValue.job_document_id's ondelete="CASCADE") and re-seed one empty slot per
    # declared document, exactly as a brand-new job gets (see create_job) - a fresh
    # classification run below owns the result completely, the same way a from-scratch Smart
    # Upload on a new job would.
    for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
        shutil.rmtree(_job_doc_dir(jd.id), ignore_errors=True)
        db.delete(jd)
    # The staged Unclassified pages go with them. This run stages every page again from
    # scratch (see _classify_and_place_files) and prunes whatever a claim covers, so leaving
    # the previous run's rows behind simply piles them up: JOB-1130B4 reached 14 of them
    # after a handful of re-runs, listing pages that were sitting in real documents all
    # along. A page that still belongs nowhere after this run will be staged again by it.
    stale = db.query(UnmatchedUploadPage).filter(UnmatchedUploadPage.job_id == job.id).all()
    for row in stale:
        if row.image_path:
            Path(row.image_path).unlink(missing_ok=True)
        db.delete(row)
    if stale:
        logger.info("reclassify %s: cleared %d stale Unclassified page(s)",
                    job.reference, len(stale))
    db.flush()
    for tdoc in group.documents:
        db.add(JobDocument(tenant_id=job.tenant_id, job_id=job.id, template_document_id=tdoc.id))
    db.flush()

    from app.core.extraction_queue import run_queued

    return run_queued(lambda: _classify_and_place_files(
        db, job, group, candidates, extraction_engine, vision_engine_model, files, debug=False,
        is_rerun=True,
    ))


class UnclassifiedPageOut(BaseModel):
    id: str
    original_filename: str
    page_number: int
    preview_url: str
    # Lets a Super Admin see WHY this page wasn't placed anywhere (garbled OCR vs. genuinely
    # no slot for it) without needing direct database access - same reasoning the page image
    # itself is already exposed for.
    ocr_text: str | None = None
    # The heading it is shown under (e.g. "Air Waybill" for a consolidation's house waybills).
    group_label: str | None = None
    # Read as a reference document for a field (app/core/reference_document.py).
    used_for: str | None = None


@router.get("/jobs/{job_id}/unclassified-pages", response_model=list[UnclassifiedPageOut])
def list_unclassified_pages(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[UnclassifiedPageOut]:
    """Every page a smart-upload on this job could not confidently place anywhere - shown as
    draggable cards next to the document slots so an operator can resolve them by hand (see
    assign_unclassified_page). A page leaves this list the moment it is assigned, never before -
    nothing here was ever silently dropped."""
    job = _load_job(db, job_id, scope, user)
    rows = (
        db.query(UnmatchedUploadPage)
        .filter(UnmatchedUploadPage.job_id == job.id)
        .order_by(UnmatchedUploadPage.original_filename, UnmatchedUploadPage.page_number)
        .all()
    )
    return [
        UnclassifiedPageOut(
            id=r.id, original_filename=r.original_filename, page_number=r.page_number,
            preview_url=f"/api/v1/jobs/{job.id}/unclassified-pages/{r.id}/image",
            ocr_text=r.ocr_text,
            group_label=getattr(r, "group_label", None),
            used_for=getattr(r, "used_for", None),
        )
        for r in rows
    ]


@router.get("/jobs/{job_id}/unclassified-pages/{page_id}/image")
def get_unclassified_page_image(
    job_id: str,
    page_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """Serve the rendered page image for one unresolved unclassified page."""
    job = _load_job(db, job_id, scope, user)
    row = (
        db.query(UnmatchedUploadPage)
        .filter(UnmatchedUploadPage.id == page_id, UnmatchedUploadPage.job_id == job.id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found")
    image = Path(row.image_path)
    if not image.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rendered page missing")
    return FileResponse(image, media_type="image/png")


class AssignUnclassifiedPagePayload(BaseModel):
    template_document_id: str
    # Dropped onto ONE already-placed document rather than onto the slot's general area:
    # append this page to the END of that document instead of landing it as a separate one.
    # None (dropping on the slot) keeps the original behaviour - its own new document.
    job_document_id: str | None = None


@router.post("/jobs/{job_id}/unclassified-pages/{page_id}/assign")
def assign_unclassified_page(
    job_id: str,
    page_id: str,
    payload: AssignUnclassifiedPagePayload,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
):
    """An operator drags an unclassified page onto a document slot label. Writes the page into
    a real JobDocument for that slot, and teaches the classifier from it the same way choosing
    a slot for an ordinary manual upload already does (see document_samples.remember(), used by
    upload_job_document above) - this is exactly that same "the operator just said what this
    document is" signal, just arriving via the drag-and-drop resolver instead of a direct
    upload. Removes the staging row - the whole point of today's correction.

    Not a billing event: this page was already billed the moment it was OCR'd during the
    smart-upload/reclassify run that staged it (see record_billable_pages' own call site in
    _classify_and_place_files) - being placed here later costs nothing new."""
    job = _load_job(db, job_id, scope, user)
    row = (
        db.query(UnmatchedUploadPage)
        .filter(UnmatchedUploadPage.id == page_id, UnmatchedUploadPage.job_id == job.id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found")
    tdoc = db.get(TemplateDocument, payload.template_document_id)
    if tdoc is None or tdoc.group_id != job.group_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Document type not found on this job's template.")

    if payload.job_document_id:
        # Dropped straight onto one already-placed document: this page belongs WITH that one,
        # not beside it. Two pages of the same arrival notice dragged over one after another
        # used to become two separate single-page documents with no way to join them - see
        # _merge_into_document, which also promotes an image-based document to a PDF so a
        # document that itself came from this pile can still be merged into.
        jd = (
            db.query(JobDocument)
            .filter(JobDocument.id == payload.job_document_id, JobDocument.job_id == job.id)
            .first()
        )
        if jd is None or not jd.file_path:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That document is not on this job any more.",
            )
        if jd.template_document_id != tdoc.id:
            raise HTTPException(
                status_code=422,
                detail="That document belongs to a different document type.",
            )
        _merge_into_document(db, job, jd, Path(row.image_path).read_bytes(), ".png")
        # Not billed here - this page was already billed the moment it was first OCR'd during
        # smart-upload/reclassify classification, win or lose. Being manually placed later
        # doesn't cost anything new.
    else:
        jd = _slot_for_new_file(db, job, tdoc.id)
        if jd is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Could not find or create a slot for this document type.",
            )
        jd.original_name = row.original_filename[:255] or None
        ddir = _job_doc_dir(jd.id)
        ddir.mkdir(parents=True, exist_ok=True)
        dorig = ddir / "original.png"
        shutil.copy(Path(row.image_path), dorig)
        jd.file_path = str(dorig)
        jd.page_count = _render_pages(dorig, ddir / "pages")
        # Not billed here either - same reasoning as the merge branch above.

    try:
        document_samples.remember(
            db, tenant_id=job.tenant_id, template_document_id=tdoc.id,
            text=row.ocr_text, job_document_id=jd.id,
        )
    except Exception:  # noqa: BLE001
        # Learning is a bonus, never a reason to fail an assignment the operator is
        # actively waiting on - see upload_job_document's identical guard.
        logger.debug("could not sample %s for slot %s", jd.id, tdoc.id, exc_info=True)

    db.delete(row)
    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


# ---- Excel by sheet: Unclassified Excel files and Excel documents (app/core/excel_intake.py) ----

class UnclassifiedSheetOut(BaseModel):
    name: str
    rows: int
    reason: str | None = None


class UnclassifiedFileOut(BaseModel):
    id: str
    original_filename: str
    sheets: list[UnclassifiedSheetOut]
    # Read as a reference document for a field (app/core/reference_document.py).
    used_for: str | None = None


class AssignUnclassifiedFilePayload(BaseModel):
    template_document_id: str
    # One sheet's name, or None for every sheet still in this file.
    sheet: str | None = None


def _load_unclassified_file(db: Session, job: Job, file_id: str):
    from app.models.job import UnclassifiedFile

    row = (db.query(UnclassifiedFile)
           .filter(UnclassifiedFile.id == file_id, UnclassifiedFile.job_id == job.id).first())
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    return row


def _sheet_rows_out(sheet, max_rows: int = 200) -> dict:
    """A sheet as rows of cells for the screen: {"name", "columns", "rows": [{"row", "cells"}],
    "total_rows"} - only the first `max_rows` rows."""
    cols: list[str] = []
    for _r, cells in sheet.rows[:max_rows]:
        for col, _v in cells:
            if col not in cols:
                cols.append(col)
    cols.sort(key=lambda c: (len(c), c))
    return {
        "name": sheet.name,
        "columns": cols,
        "rows": [{"row": r, "cells": dict(cells)} for r, cells in sheet.rows[:max_rows]],
        "total_rows": sheet.data_rows,
    }


@router.get("/jobs/{job_id}/unclassified-files", response_model=list[UnclassifiedFileOut])
def list_unclassified_files(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[UnclassifiedFileOut]:
    """Excel files (or sheets) that came with this job but were not placed in a slot."""
    from app.models.job import UnclassifiedFile

    job = _load_job(db, job_id, scope, user)
    rows = (db.query(UnclassifiedFile).filter(UnclassifiedFile.job_id == job.id)
            .order_by(UnclassifiedFile.original_filename).all())
    return [UnclassifiedFileOut(id=r.id, original_filename=r.original_filename,
                                used_for=getattr(r, "used_for", None),
                                sheets=[UnclassifiedSheetOut(name=sh.get("name") or "", rows=sh.get("rows") or 0,
                                                             reason=sh.get("reason")) for sh in (r.sheets or [])])
            for r in rows]


@router.get("/jobs/{job_id}/unclassified-files/{file_id}/sheets")
def preview_unclassified_file(
    job_id: str,
    file_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[dict]:
    """The file's still-unassigned sheets as tables (first 200 rows each), for a preview."""
    from app.core.excel_text import WorkbookLocked, WorkbookUnreadable, read_workbook

    job = _load_job(db, job_id, scope, user)
    row = _load_unclassified_file(db, job, file_id)
    wanted = {sh.get("name") for sh in (row.sheets or [])}
    try:
        wb = read_workbook(Path(row.file_path).read_bytes(), row.original_filename)
    except (OSError, WorkbookLocked, WorkbookUnreadable):
        raise HTTPException(status_code=422, detail="This Excel file could not be read.")
    return [_sheet_rows_out(sh) for sh in wb.sheets if sh.name in wanted]


@router.post("/jobs/{job_id}/unclassified-files/{file_id}/assign")
def assign_unclassified_file(
    job_id: str,
    file_id: str,
    payload: AssignUnclassifiedFilePayload,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
):
    """An operator puts an Unclassified Excel file - one sheet, or every sheet left in it - into a
    document slot. Each sheet becomes its own Excel document, read from its cells at extraction.
    Teaches the classifier the format (same as assigning an Unclassified page). Not billed again:
    every sheet was billed when it was first read."""
    from app.core.excel_text import WorkbookLocked, WorkbookUnreadable, read_workbook, sheet_text
    from app.core.excel_intake import _safe_name

    job = _load_job(db, job_id, scope, user)
    row = _load_unclassified_file(db, job, file_id)
    tdoc = db.get(TemplateDocument, payload.template_document_id)
    if tdoc is None or tdoc.group_id != job.group_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Document type not found on this job's template.")
    left = [sh for sh in (row.sheets or []) if payload.sheet is None or sh.get("name") == payload.sheet]
    if not left:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sheet not found")
    try:
        data = Path(row.file_path).read_bytes()
        wb = read_workbook(data, row.original_filename)
    except (OSError, WorkbookLocked, WorkbookUnreadable):
        raise HTTPException(status_code=422, detail="This Excel file could not be read.")
    by_name = {sh.name: sh for sh in wb.sheets}
    for sh in left:
        sheet = by_name.get(sh.get("name"))
        if sheet is None:
            continue
        jd = _slot_for_new_file(db, job, tdoc.id)
        if jd is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="Could not find or create a slot for this document type.")
        ddir = _job_doc_dir(jd.id)
        ddir.mkdir(parents=True, exist_ok=True)
        dest = ddir / _safe_name(row.original_filename)
        dest.write_bytes(data)
        jd.file_path = str(dest)
        jd.source_kind = "excel"
        jd.sheet_name = sheet.name
        jd.page_count = 0
        jd.original_name = f"{row.original_filename} - {sheet.name}"[:255]
        db.flush()
        try:
            document_samples.remember(db, tenant_id=job.tenant_id, template_document_id=tdoc.id,
                                      text=sheet_text(sheet, 60), job_document_id=jd.id)
        except Exception:  # noqa: BLE001
            logger.debug("could not sample Excel %s for slot %s", jd.id, tdoc.id, exc_info=True)
    remaining = [sh for sh in (row.sheets or []) if sh not in left]
    if remaining:
        row.sheets = remaining
    else:
        Path(row.file_path).unlink(missing_ok=True)
        db.delete(row)
    db.commit()
    _maybe_auto_extract(db, job)
    db.refresh(job)
    return _build_detail(db, job)


@router.delete("/jobs/{job_id}/unclassified-files/{file_id}")
def delete_unclassified_file(
    job_id: str,
    file_id: str,
    sheet: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
):
    """Remove one sheet (?sheet=name) or the whole Excel file from Unclassified."""
    job = _load_job(db, job_id, scope, user)
    row = _load_unclassified_file(db, job, file_id)
    remaining = [sh for sh in (row.sheets or []) if sheet is not None and sh.get("name") != sheet]
    if remaining:
        row.sheets = remaining
    else:
        Path(row.file_path).unlink(missing_ok=True)
        db.delete(row)
    db.commit()
    return {"ok": True}


@router.get("/jobs/{job_id}/documents/{document_id}/sheet")
def get_document_sheet(
    job_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """An Excel document's sheet as a table (first 500 rows), for the document viewer."""
    job = _load_job(db, job_id, scope, user)
    jd = db.query(JobDocument).filter(JobDocument.id == document_id, JobDocument.job_id == job.id).first()
    if jd is None or jd.source_kind != "excel" or not jd.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Excel document not found")
    sheet = _excel_sheet(jd)
    if sheet is None:
        raise HTTPException(status_code=422, detail="This Excel sheet could not be read.")
    return _sheet_rows_out(sheet, max_rows=500)


@router.get("/jobs/{job_id}/documents/{document_id}/file")
def download_document_file(
    job_id: str,
    document_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """The file a document was read from, as it arrived (e.g. the customer's .xls) - so an
    Excel sheet can be opened in Excel itself. Nothing is converted."""
    from fastapi.responses import FileResponse

    job = _load_job(db, job_id, scope, user)
    jd = db.query(JobDocument).filter(JobDocument.id == document_id, JobDocument.job_id == job.id).first()
    if jd is None or not jd.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    path = Path(jd.file_path)
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The file is no longer on the server.")
    return FileResponse(str(path), filename=path.name)


# ---- Document Capture -> Print: the chosen documents as ONE PDF --------------------------------

class PrintDocumentsPayload(BaseModel):
    # Placed documents (JobDocument ids), Unclassified pages, and Unclassified Excel files - each
    # printed in the order given here (the screen sends slots in template order, then the rest).
    documents: list[str] = []
    unclassified_pages: list[str] = []
    unclassified_files: list[str] = []
    # "Print pages...": only these pages (1-based, as shown) of a document; a document not
    # listed here prints whole. Print only - the document itself is not changed.
    document_pages: dict[str, list[int]] = {}


def _image_page(out, png_path: Path) -> bool:
    """Add one page image to `out` as an A4-proportioned PDF page (JPEG inside, to keep a
    190-page print from becoming a 40 MB file)."""
    import fitz

    try:
        pix = fitz.Pixmap(str(png_path))
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        jpg = pix.tobytes("jpeg", jpg_quality=80)
        page = out.new_page(width=pix.width * 72 / 150, height=pix.height * 72 / 150)
        page.insert_image(page.rect, stream=jpg)
        return True
    except Exception:  # noqa: BLE001 - one unreadable page must not lose the whole print
        logger.warning("print: could not add page image %s", png_path)
        return False


def _sheet_pages(out, title: str, sheet) -> int:
    """An Excel sheet as plain text pages (row by row, with its cell letters) - printable, and
    the same text the sheet is read with."""
    from app.core.excel_text import sheet_text

    lines = [title, ""] + sheet_text(sheet).splitlines()
    per_page, added = 70, 0
    for start in range(0, len(lines), per_page):
        page = out.new_page(width=842, height=595)                    # A4 landscape
        page.insert_textbox(fitz_rect(page), "\n".join(l[:180] for l in lines[start:start + per_page]),
                            fontsize=7, fontname="cour")
        added += 1
    return added


def fitz_rect(page):
    import fitz

    return fitz.Rect(28, 28, page.rect.width - 28, page.rect.height - 28)


@router.post("/jobs/{job_id}/print")
def print_job_documents(
    job_id: str,
    payload: PrintDocumentsPayload,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
):
    """Document Capture -> Print: the chosen documents, Unclassified pages and Excel files as one
    PDF, in the order sent. Built from what is on screen (each document's own page images), so
    it prints exactly what the operator sees. No AI, no OCR."""
    import fitz
    from fastapi.responses import Response

    from app.core.excel_text import WorkbookLocked, WorkbookUnreadable, read_workbook
    from app.models.job import UnclassifiedFile

    job = _load_job(db, job_id, scope, user)
    if not (payload.documents or payload.unclassified_pages or payload.unclassified_files):
        raise HTTPException(status_code=422, detail="Choose at least one document to print.")
    out = fitz.open()
    docs = {d.id: d for d in db.query(JobDocument).filter(JobDocument.job_id == job.id,
                                                          JobDocument.id.in_(payload.documents or [""]))}
    for did in payload.documents:
        jd = docs.get(did)
        if jd is None or not jd.file_path:
            continue
        if jd.source_kind == "excel":
            sheet = _excel_sheet(jd)
            if sheet is not None:
                _sheet_pages(out, jd.original_name or "Excel sheet", sheet)
            continue
        pages_dir = _job_doc_dir(jd.id) / "pages"
        chosen = payload.document_pages.get(did)
        numbers = (sorted({n for n in chosen if 1 <= n <= (jd.page_count or 0)}) if chosen is not None
                   else range(1, (jd.page_count or 0) + 1))
        for n in numbers:
            _image_page(out, pages_dir / f"page_{n}.png")
    pages = {r.id: r for r in db.query(UnmatchedUploadPage).filter(
        UnmatchedUploadPage.job_id == job.id, UnmatchedUploadPage.id.in_(payload.unclassified_pages or [""]))}
    for pid in payload.unclassified_pages:
        r = pages.get(pid)
        if r is not None and r.image_path:
            _image_page(out, Path(r.image_path))
    files = {f.id: f for f in db.query(UnclassifiedFile).filter(
        UnclassifiedFile.job_id == job.id, UnclassifiedFile.id.in_(payload.unclassified_files or [""]))}
    for fid in payload.unclassified_files:
        f = files.get(fid)
        if f is None:
            continue
        try:
            wb = read_workbook(Path(f.file_path).read_bytes(), f.original_filename)
        except (OSError, WorkbookLocked, WorkbookUnreadable):
            continue
        wanted = {sh.get("name") for sh in (f.sheets or [])}
        for sheet in wb.sheets:
            if sheet.name in wanted:
                _sheet_pages(out, f"{f.original_filename} - {sheet.name}", sheet)
    if out.page_count == 0:
        raise HTTPException(status_code=422, detail="Nothing printable in the chosen documents.")
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{job.reference}-documents.pdf"'})


# ---- a job held for a zip password (app/core/zip_passwords.py, email_puller._hold_for_password) ----

class UnlockHeldJobPayload(BaseModel):
    password: str | None = None
    # Save the password for this customer, so the next mail opens by itself.
    remember: bool = False
    label: str | None = None
    # Read the job without the locked zips instead ("Process without locked files").
    skip_locked: bool = False


_UNLOCK_MAX_TRIES = 5
_UNLOCK_LOCKOUT = timedelta(minutes=15)


@router.post("/jobs/{job_id}/held/unlock")
def unlock_held_job(
    job_id: str,
    payload: UnlockHeldJobPayload,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
):
    """Give a job that is "Waiting for Password" its zip password (checked here, before anything
    is read) - or read it without the locked zips. Either way the whole mail is then read ONCE,
    into this same job, in the background. 5 wrong passwords lock it for 15 minutes."""
    import threading

    from app.core.attachment_unpack import unpack_attachments
    from app.core.email_puller import ATTACH_EXTS, CLASSIFY_EXTS, _extract_attachments, resume_held_job
    from app.core.job_email import job_email_dir
    from app.core.office_convert import OFFICE_EXTS
    from app.core.zip_passwords import WAITING_FOR_PASSWORD, save_password

    job = _load_job(db, job_id, scope, user)
    if job.stage_override != WAITING_FOR_PASSWORD:
        raise HTTPException(status_code=409, detail="This job is not waiting for a password.")
    notes = dict(job.attachment_notes or {})
    until = notes.get("locked_until")
    if until and datetime.fromisoformat(until) > datetime.now(timezone.utc):
        raise HTTPException(status_code=429, detail="Too many wrong passwords - try again in a few minutes.")
    password = (payload.password or "").strip() or None
    if not payload.skip_locked:
        if not password:
            raise HTTPException(status_code=422, detail="Enter the zip password.")
        try:
            import email as _email
            msg = _email.message_from_bytes((job_email_dir(job.id) / "original.eml").read_bytes())
        except OSError:
            raise HTTPException(status_code=422, detail="The original mail for this job is missing.")
        check = unpack_attachments(_extract_attachments(msg, ATTACH_EXTS), CLASSIFY_EXTS | OFFICE_EXTS | _IMAGE_CONVERT_EXTS,
                                   passwords=[password])
        if check.locked:
            tries = int(notes.get("failed_attempts") or 0) + 1
            notes["failed_attempts"] = tries
            if tries >= _UNLOCK_MAX_TRIES:
                notes["failed_attempts"] = 0
                notes["locked_until"] = (datetime.now(timezone.utc) + _UNLOCK_LOCKOUT).isoformat()
            job.attachment_notes = notes
            db.commit()
            left = _UNLOCK_MAX_TRIES - tries if tries < _UNLOCK_MAX_TRIES else 0
            raise HTTPException(status_code=422,
                                detail=f"Incorrect password." + (f" {left} tries left." if left else
                                                                   " Locked for 15 minutes."))
        if payload.remember:
            save_password(db, tenant_id=job.tenant_id, label=(payload.label or "").strip() or "Zip password",
                          password=password, created_by_id=user.id if user else None)
    notes.pop("failed_attempts", None)
    notes.pop("locked_until", None)
    job.attachment_notes = notes
    job.stage_override = "Document Classifying"
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage="Document Classifying",
                    note=("Read without the password-protected zip(s)" if payload.skip_locked
                          else "Zip password given - reading the documents")))
    db.commit()
    threading.Thread(target=resume_held_job, args=(job.id,),
                     kwargs={"password": None if payload.skip_locked else password,
                             "skip_locked": payload.skip_locked},
                     name=f"resume-held-{job.id[:8]}", daemon=True).start()
    db.refresh(job)
    return _build_detail(db, job)


ERP_ENTRY_LABEL = "erp entry name"
QUOTATION_ADDRESS_LABEL = "quotation_address"


def _quotation_name_key(value: str | None) -> str:
    """The Quotation Master's own comparison: upper case, single spaces, no trailing , or ."""
    return " ".join(str(value or "").split()).upper().strip(" ,.")


def _quotation_master_names(db: Session, group_id: str | None) -> set[str] | None:
    """Every ERP Quotation Name in this template's Quotation Master (Tenant Admin -> ERP Master
    Data - Quotation: name + branch + address rows), or None when the template has no master
    (no quotation_address field, or no active rows) - then nothing is narrowed, as before.

    "ERP Quotation Name" (label Erp Entry Name) used to offer, and auto-fill, any name an
    operator had ever typed - "EXPEDITORS INTERNATIONAL OCEAN" among them - though only names in
    the master have a branch and an address; picking another left ERP Quotation Branch "not
    found" (JOB-DD47BB, 24 Nov 2026). The master is now the one list of usable names."""
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    if not group_id:
        return None
    cf = (db.query(CustomField)
          .filter(CustomField.group_id == group_id,
                  func.lower(CustomField.label_name) == QUOTATION_ADDRESS_LABEL)
          .first())
    if cf is None:
        return None
    names = {_quotation_name_key(v) for (v,) in db.query(Ref.match_value_1)
             .filter(*party_owner_filter(db, cf.id), Ref.is_active.is_(True)).all() if v}
    return names or None


def _resolve_target_value(
    db: Session, job_id: str, cf, value: str | None,
) -> tuple[str | None, str | None]:
    """Apply an is_target_value field's reference-table lookup to a freshly computed value.
    Returns (value, raw_value) - raw_value is what a later operator correction gets learned
    against (see correct_field_value's own remember_reference call).

    Normally keyed on the field's OWN value - the raw extraction is never shown as-is, only
    looked up in this field's own reference table, exactly like a mark ticked this way.
    lookup_key_label (reused from the per-row "lookup" case, same meaning: which OTHER field
    to key off) instead names a DIFFERENT field on this job to key off. "Erp Entry Name" has
    nothing of its own to extract (kind="hardcoded", no fixed value) and is keyed entirely
    off "Quotation Name" instead, so the same quotation's forwarder is only ever typed in
    once, however many later jobs quote the same name. Shared by run_extraction's own loop
    and recompute_custom_field, which must resolve a target-value field the same way a fresh
    extraction would - two copies of this is how the two quietly drift apart.
    """
    if not getattr(cf, "is_target_value", False):
        return value, value
    from app.core.reference_cache import lookup_reference

    key_field_label = (getattr(cf, "lookup_key_label", None) or "").strip()
    if key_field_label:
        # One or more OTHER job-level fields to key off, comma-separated - a customs house
        # code keyed off BOTH the port of entry AND the transport mode together, say, since
        # neither one alone picks a single row (Chennai Sea vs Chennai Air are different
        # customs houses). Joined with "||" for raw_value/target_value_raw (a single TEXT
        # column) so correct_field_value's own remember_reference call can split it back into
        # the same ordered keys - see that call site's own comment. A single label (today's
        # only real usage, e.g. "Erp Entry Name" keyed off "Quotation Name") round-trips
        # exactly as before: one key, no "||" ever appears, nothing changes for it.
        key_labels = [lbl.strip() for lbl in key_field_label.split(",") if lbl.strip()]
        key_values: list[str] = []
        for label in key_labels:
            key_fv = (
                db.query(JobFieldValue)
                .filter(JobFieldValue.job_id == job_id, JobFieldValue.label_name == label,
                        JobFieldValue.row_index.is_(None))
                .first()
            )
            key_value = (
                (key_fv.corrected_value or key_fv.extracted_value or "").strip() if key_fv else ""
            )
            if not key_value:
                # Any one key missing means no row can be matched - same "nothing to show yet"
                # outcome a single missing key already produced.
                return None, None
            key_values.append(key_value)
        # Two steps, in order: an exact match on every key together is tried FIRST, always -
        # free, instant, and exactly right whenever the sheet's own spelling already agrees
        # with what was extracted. Only when that finds nothing does a fuzzy_match=True field
        # fall to the second step - lookup_reference_ai_assisted for 2+ keys (narrows a huge
        # table to a short AI-judged candidate list; see its own docstring), or
        # lookup_reference's own single-key fuzzy path for exactly one key.
        resolved = lookup_reference(db, custom_field_id=cf.id, match_values=key_values, fuzzy=False)
        if resolved is None and getattr(cf, "fuzzy_match", False):
            if len(key_values) >= 2:
                from app.core.reference_cache import lookup_reference_ai_assisted

                resolved = lookup_reference_ai_assisted(
                    db, cf.id, key_values, field_description=cf.label_name,
                )
            else:
                resolved = lookup_reference(
                    db, custom_field_id=cf.id, match_values=key_values, fuzzy=True,
                )
        if resolved and (getattr(cf, "label_name", "") or "").strip().lower() == ERP_ENTRY_LABEL:
            master = _quotation_master_names(db, getattr(cf, "group_id", None))
            if master is not None and _quotation_name_key(resolved) not in master:
                # Not in the Quotation Master: it has no branch or address, so the entry could
                # not use it. Left empty for the operator to pick a master name instead.
                resolved = None
        return (resolved or None), "||".join(key_values)
    if not value:
        return value, value
    resolved = lookup_reference(db, custom_field_id=cf.id, match_values=[value],
                                fuzzy=getattr(cf, "fuzzy_match", False))
    return (resolved or None), value


def _composite_piece_value(piece, piece_values: dict[str, dict], key) -> str:
    """One piece of a composite field's value, for one line.

    A piece is either a plain string (another field's own label_name - read from
    piece_values, keyed exactly the way _line_values/_row_values already return per-line
    values) or {"fixed": "<literal text>"} - a fixed/literal piece the Super Admin or an
    operator typed in directly (e.g. a separator, a fixed prefix), the SAME text on every
    line rather than something read off the job. Shared by run_extraction's per-row loop and
    _recompute_per_row_custom_field so the two never drift on what a "piece" can be.
    """
    if isinstance(piece, str):
        return piece_values.get(piece, {}).get(key, "")
    if isinstance(piece, dict):
        return str(piece.get("fixed") or "")
    return ""


_OPEN_TO_CLOSE = {"(": ")", "[": "]", "{": "}"}


def _drop_empty_wrappers(cfg: list, values: list[str]) -> list[str]:
    """A field piece this line has nothing for takes the brackets wrapped round it with it.
    "(" + Customer Part code + ")" on a line with no part code gave "() DESCRIPTION" (4S,
    2026-12-07). Only a fixed piece right before it that OPENS a bracket ("(", "(P/N :", "[")
    and a fixed piece right after it that is just the matching closing bracket are dropped - any
    other fixed text (a suffix such as "(TRANSMISSION PARTS)") stays."""
    out = list(values)
    for i, piece in enumerate(cfg):
        if not isinstance(piece, str) or out[i] or i == 0 or i + 1 >= len(cfg):
            continue
        before, after = cfg[i - 1], cfg[i + 1]
        if not (isinstance(before, dict) and isinstance(after, dict)):
            continue
        b = str(before.get("fixed") or "").strip()
        a = str(after.get("fixed") or "").strip()
        opener = next((ch for ch in b if ch in _OPEN_TO_CLOSE), None)
        if opener and a == _OPEN_TO_CLOSE[opener] and b.count(opener) > b.count(a):
            out[i - 1] = out[i + 1] = ""
    return out


def _join_composite_pieces(pieces: list[str], separators: list[str] | None,
                           cfg: list | None = None) -> str:
    """Joins a composite field's already-resolved per-piece values (see _composite_piece_value)
    for one line, inserting each piece's OWN configured separator immediately before it -
    never before the first piece this line actually HAS something for.

    separators is None (a field/consignee default saved before this existed) for a single
    space before every piece, unchanged from before per-piece separators existed. A blank
    piece - this line has nothing for it - is skipped entirely, along with its own separator,
    so two real pieces either side of one blank one still join with exactly ONE separator
    between them, never two stray ones.

    cfg (the pieces as configured, same order as `pieces`): when given, an empty field's own
    brackets go with it - see _drop_empty_wrappers.
    """
    if cfg is not None and len(cfg) == len(pieces):
        pieces = _drop_empty_wrappers(cfg, pieces)
    out = ""
    for i, value in enumerate(pieces):
        if not value:
            continue
        if out:
            sep = separators[i] if separators and i < len(separators) else " "
            out += sep
        out += value
    return out


# The job-level field a remembered Combined Description format is keyed on: the job's ERP party
# - "ERP Consignee Name", which is the ERP IMPORTER on the imports and the ERP EXPORTER on Sea /
# Air Export (shown there as "ERP Exporter Name"). Keyed on the ERP's own name, not the document's
# consignee: one customer prints its name a dozen ways, the ERP master has it once (4S,
# 2026-12-01). Exact text, as CompositeFieldConsigneeDefault's own docstring explains.
_CONSIGNEE_LABELS = ("ERP Consignee Name",)
# What formats used to be keyed on (the document consignee) - only read to move them over, see
# _rekey_composite_defaults.
_OLD_CONSIGNEE_LABELS = ("consignee_full_name", "CONSIGNEE NAME")


def _job_consignee_key(db: Session, job: Job) -> str:
    # This session runs with autoflush off (see SessionLocal) - a same-run write to
    # the key field (job-level, processed earlier in run_extraction's own custom_fields
    # loop) would otherwise still be sitting unflushed and invisible to this query.
    db.flush()
    rows = (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                JobFieldValue.label_name.in_(_CONSIGNEE_LABELS))
        .all()
    )
    for label in _CONSIGNEE_LABELS:
        for fv in rows:
            value = (fv.corrected_value or fv.extracted_value or "").strip()
            if fv.label_name == label and value:
                return value
    return ""


# The job's ERP branch of its importer / exporter - what a branch-specific Combined Description
# format is picked by (the same field ERP Master Data fills, see master_data_importer.BRANCH_LABEL).
_BRANCH_LABEL = "erp importer address / branch code"


def _job_branch_key(db: Session, job: Job) -> str:
    db.flush()
    for fv in (db.query(JobFieldValue)
               .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
                       func.lower(JobFieldValue.label_name) == _BRANCH_LABEL).all()):
        value = (fv.corrected_value or fv.extracted_value or "").strip()
        if value:
            return value
    return ""


def _pick_party_format(db: Session, cf_id: str, consignee_key: str, branch: str = "", exact: bool = False):
    """The saved Combined Description format for one importer / exporter and branch: the format
    saved for THAT branch first, then the one saved for All branches (branch_key ""). exact=True
    returns only the row saved for exactly that branch (the screen's own save / marker)."""
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
    from app.core.reference_cache import normalize_key

    rows = db.query(CompositeFieldConsigneeDefault).filter(
        CompositeFieldConsigneeDefault.custom_field_id == cf_id,
        CompositeFieldConsigneeDefault.consignee_key == consignee_key).all()
    want = normalize_key(branch)
    if want:
        for r in rows:
            if normalize_key(r.branch_key or "") == want:
                return r
        if exact:
            return None
    return next((r for r in rows if not (r.branch_key or "")), None)


def _format_says_nothing(pieces) -> bool:
    """A saved format with no field in it and no letter or digit in its fixed text: only brackets
    and commas. SEG AUTOMOTIVE's was saved as "[] () ()" before its fields were picked, so every line of
    16 Sea Import jobs was described as "[] (),()", three of them in the ERP (JOB-5A3E96, 2026-12-30).
    Fixed WORDS alone are a real format (an exporter with one product) and stay."""
    pieces = [p for p in (pieces or []) if p]
    return bool(pieces) and all(isinstance(p, dict) and set(p) <= {"fixed"}
                                and not re.search(r"\w", str(p.get("fixed") or "")) for p in pieces)


def _rekey_composite_defaults(db: Session, group_id: str) -> int:
    """Move formats saved under a DOCUMENT consignee name (the old key) onto the ERP name(s)
    the template's jobs for that consignee were matched to. A format already saved under that
    ERP name wins and is kept. Runs whenever the screen or a job reads the formats, so the
    move needs no migration; once no old key is left it does nothing. Does not commit."""
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
    from app.models.custom_field import CustomField

    cf_ids = [c.id for c in db.query(CustomField.id).filter(CustomField.group_id == group_id,
                                                              CustomField.kind == "composite").all()]
    if not cf_ids:
        return 0
    rows = db.query(CompositeFieldConsigneeDefault).filter(
        CompositeFieldConsigneeDefault.custom_field_id.in_(cf_ids)).all()
    if not rows:
        return 0

    def _v(fv) -> str:
        return ((fv.corrected_value if fv.corrected_value is not None else fv.extracted_value) or "").strip()

    by_job: dict[str, dict[str, str]] = {}
    for fv in (db.query(JobFieldValue).join(Job, Job.id == JobFieldValue.job_id)
               .filter(Job.group_id == group_id, JobFieldValue.row_index.is_(None),
                       JobFieldValue.label_name.in_(_CONSIGNEE_LABELS + _OLD_CONSIGNEE_LABELS)).all()):
        if _v(fv):
            by_job.setdefault(fv.job_id, {}).setdefault(fv.label_name, _v(fv))
    erp_names = {d[lbl] for d in by_job.values() for lbl in _CONSIGNEE_LABELS if d.get(lbl)}
    moved = 0
    for row in rows:
        if row.consignee_key in erp_names:
            continue
        targets = {d[lbl] for d in by_job.values() for lbl in _CONSIGNEE_LABELS
                   if d.get(lbl) and any(d.get(o) == row.consignee_key for o in _OLD_CONSIGNEE_LABELS)}
        if not targets:
            continue
        have = {r.consignee_key for r in rows if r.custom_field_id == row.custom_field_id
                and (r.branch_key or "") == (row.branch_key or "")}
        for name in sorted(targets - have):
            new_row = CompositeFieldConsigneeDefault(
                tenant_id=row.tenant_id, custom_field_id=row.custom_field_id, consignee_key=name[:255],
                branch_key=row.branch_key or "",
                source_labels=list(row.source_labels or []), separators=row.separators)
            db.add(new_row)
            rows.append(new_row)
        db.delete(row)
        moved += 1
    if moved:
        db.flush()
        logger.info("Combined Description: %d format(s) moved from a document consignee to the ERP name", moved)
    return moved


def _effective_composite_config(db: Session, job: Job, cf: "CustomField") -> tuple[list, list | None]:
    """Which pieces (and separators) a composite field ACTUALLY computes with for this one job.

    A consignee that has already had this field configured once (anywhere - any job, the
    Combined Description Configuration screen) reuses that exact format on every later job of
    theirs automatically, rather than each new job starting from the template's generic
    fallback - see CompositeFieldConsigneeDefault. No consignee match (a first-time consignee,
    or a job with no consignee value at all) falls back to the field's own
    composite_source_labels/composite_separators exactly as before per-consignee formats
    existed.

    Formats can also be saved per ERP branch: importer + the job's own branch first, then
    importer + All branches, then the template's format (see _pick_party_format).
    """
    key = _job_consignee_key(db, job)
    if key:
        try:
            _rekey_composite_defaults(db, job.group_id)
        except Exception:  # noqa: BLE001 - a failed move leaves the formats as they were
            logger.warning("Combined Description: moving old formats failed", exc_info=True)
        override = _pick_party_format(db, cf.id, key, _job_branch_key(db, job))
        if override is not None and not _format_says_nothing(override.source_labels):
            return list(override.source_labels or []), override.separators
    return (getattr(cf, "composite_source_labels", None) or []), getattr(cf, "composite_separators", None)


def rebuild_party_composites(db: Session, job: Job) -> int:
    """Rebuild this job's Combined Description (every per-row composite field) with the format
    saved for ITS ERP importer / exporter, once that party has been filled in.

    The format is keyed on "ERP Consignee Name" (since 2026-12-01), but run_extraction builds the
    composite BEFORE anything fills that field - Auto ERP (fill_operator_defaults) and the
    importer suggestion for review (importer_suggest) both run after it. So a new job always got
    the template's own format, never the party's: 122 jobs went to the ERP that way in the first
    week, MAA/AI/36532 among them. 4S, 2026-12-07: "first extract the importer, fill it, then move
    to the combined description" - both callers run this right after the party is filled.

    Only extracted_value is rewritten: a line a person typed keeps its correction. No party, or a
    party with no format of its own, rebuilds to exactly what the line already holds. Flushes,
    does not commit. Returns how many lines changed."""
    from app.models.custom_field import CustomField

    if not _job_consignee_key(db, job):
        return 0
    changed = 0
    composites = db.query(CustomField).filter(
        CustomField.group_id == job.group_id, CustomField.kind == "composite",
        CustomField.per_row.is_(True)).all()
    for cf in composites:
        pieces_cfg, separators_cfg = _effective_composite_config(db, job, cf)
        if not pieces_cfg:
            continue
        piece_values, _ready = _composite_piece_values(
            db, job, pieces_cfg, lambda label: _per_line_values(db, job, label), wait=True)
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                                 JobFieldValue.custom_field_id == cf.id,
                                                 JobFieldValue.row_index.isnot(None)).all():
            key = ((fv.set_index or 1), fv.row_index)
            value = _join_composite_pieces(
                [_composite_piece_value(p, piece_values, key) for p in pieces_cfg], separators_cfg, pieces_cfg)
            if (fv.extracted_value or "") != value:
                fv.extracted_value = value
                changed += 1
    if changed:
        db.flush()
        logger.info("job %s: Combined Description rebuilt with the ERP party's format (%d line(s))",
                    job.reference, changed)
    return changed


# The boxes a line's CTH is read from, the answer box first: "CTH" feeds the ERP's CTH / RITC
# columns, "Dump CTH Number" is the customer-master box that flows into it.
_CTH_LABELS = ("CTH", "Dump CTH Number")


def _cth_key_label(db: Session, group_id: str) -> str:
    """The line field this template's CTH lookup is keyed on (Air Import: "Customer Part code")."""
    from app.models.custom_field import CustomField

    for c in db.query(CustomField).filter(CustomField.group_id == group_id, CustomField.kind == "lookup",
                                          CustomField.per_row.is_(True)).all():
        if c.label_name in _CTH_LABELS and (c.lookup_key_label or "").strip():
            return c.lookup_key_label.strip()
    return ""


def _master_piece_values(db: Session, job: Job, read, wait: bool) -> tuple[dict[str, dict], bool]:
    """Per line, the part code, description, General Description and End Use of the CTH Master
    row behind the line's CTH - the Combined Description pieces cth_master_pick.PIECES (4S, Nokia
    Air Import and Flextronics Air Import, 2026-12-08). A line no row fits keeps its own part code
    and the invoice's description (cth_master_pick.line_pieces). The second value is False when
    the CTH Master's rows were not ready (wait=False only) - every line then has its own values.
    Read from the Product Master where its switch is On (cth_master_pick.sources)."""
    from app.core import cth_master_pick as pick
    from app.core.material_master import material_from

    key_label = _cth_key_label(db, job.group_id)
    materials = read("item_material_code")
    codes = (read(key_label) if key_label else {}) or materials
    descs = read("product_description")
    cths = [read(label) for label in _CTH_LABELS]
    src = pick.sources(db, job.tenant_id, job.group_id, wait=wait)
    ready = src.master is not None or src.workbook is not None
    out: dict[str, dict] = {piece: {} for piece in pick.PIECES}
    for key in set(descs) | set(codes) | set(materials):
        desc = descs.get(key, "")
        code = codes.get(key, "")
        cth = next((c[key] for c in cths if (c.get(key) or "").strip()), "")
        parts = [material_from(code, desc), materials.get(key, "")]
        ready = ready and src.ready_for(parts)
        pieces = pick.line_pieces(src.for_parts(parts), parts, cth, desc,
                                  (code or materials.get(key, "")).strip())
        for piece, value in pieces.items():
            out[piece][key] = value
    return out, ready


def _composite_piece_values(db: Session, job: Job, pieces_cfg: list, read,
                            wait: bool = True) -> tuple[dict[str, dict], bool]:
    """Every field piece's value per line, for building a composite: the field itself, except the
    CTH Master pieces, which are worked out from the line's CTH (_master_piece_values). The
    second value is False only when a CTH Master piece is used and its rows were not ready.

    A format that names only the customer's part code (the field the CTH lookup is keyed on) gets
    the customer's own number even where the invoice's two part numbers were read the wrong way
    round, or only into item_material_code (app/core/line_part_code.py, MAA/AI/39264)."""
    from app.core import line_part_code
    from app.core.cth_master_pick import PART_PIECE, PIECES

    labels = {p for p in pieces_cfg if isinstance(p, str)}
    values = {label: read(label) for label in labels if label not in PIECES}
    key_label = _cth_key_label(db, job.group_id)
    if key_label in values and not labels & {line_part_code.MATERIAL_LABEL, PART_PIECE}:
        values[key_label] = line_part_code.settle(db, job, key_label, values[key_label], read, wait)
    ready = True
    if labels & set(PIECES):
        master, ready = _master_piece_values(db, job, read, wait)
        values.update(master)
    return values, ready


def rebuild_master_composites(db: Session, job: Job, lines: set, user=None) -> int:
    """A person changed the CTH on these lines ((set, line) keys): their Combined Description is
    worked out again from the CTH Master - the part code and description of the row behind the
    NEW CTH (4S, 2026-12-08: "if the user changes the CTH, analyse it and enter the correct part
    code and description"). Only a composite whose format uses the CTH Master pieces. A
    description typed by hand on such a line is replaced too, and that edit is recorded - the CTH
    it was typed for has just changed. Leaves everything as it was while the CTH Master's rows are
    still being read. Flushes, does not commit. Returns how many lines changed."""
    from app.core import field_edits
    from app.core.cth_master_pick import PIECES
    from app.models.custom_field import CustomField

    if not lines:
        return 0
    changed = 0
    for cf in db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                           CustomField.kind == "composite",
                                           CustomField.per_row.is_(True)).all():
        pieces_cfg, separators_cfg = _effective_composite_config(db, job, cf)
        if not any(isinstance(p, str) and p in PIECES for p in pieces_cfg):
            continue
        piece_values, ready = _composite_piece_values(
            db, job, pieces_cfg, lambda label: _per_line_values(db, job, label), wait=False)
        if not ready:
            logger.warning("job %s: CTH changed while the CTH Master is still being read - %s "
                           "left as it was", job.reference, cf.label_name)
            continue
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                                 JobFieldValue.custom_field_id == cf.id,
                                                 JobFieldValue.row_index.isnot(None)).all():
            key = ((fv.set_index or 1), fv.row_index)
            if key not in lines:
                continue
            value = _join_composite_pieces(
                [_composite_piece_value(p, piece_values, key) for p in pieces_cfg], separators_cfg, pieces_cfg)
            shown = fv.corrected_value if fv.corrected_value is not None else (fv.extracted_value or "")
            if shown == value and (fv.extracted_value or "") == value:
                continue
            if fv.corrected_value is not None:
                field_edits.record(db, fv, shown, value, user, source="cth")
                fv.corrected_value = None
            fv.extracted_value = value
            changed += 1
    if changed:
        db.flush()
        logger.info("job %s: CTH changed - Combined Description taken from the CTH Master again "
                    "(%d line(s))", job.reference, changed)
    return changed


def _standalone_table_key(mark) -> str:
    """Which standalone table a mark belongs to on its document. Marks sharing a heading
    ("Container") - or sharing none - are columns of the same table."""
    return (getattr(mark, "standalone_group_heading", None) or "").strip().lower()


def _backfill_missing_standalone_cells(db: Session, job: Job, group: TemplateGroup) -> int:
    """Give every row of a standalone table (Container Detail) a box for every one of its
    columns. Returns how many were created.

    Each standalone mark is read in its own pass (see run_extraction), so a table's columns
    come back with their own row counts. When one column's read is filtered away - a container
    number that failed the ISO 6346 check - its siblings still have that row, and the screen
    shows "Container 1" with a type and NO container-number box: nothing to type the number
    into, and an ERP import that goes out with it blank (JOB-88572C). Same reasoning as
    _backfill_missing_per_row_slots: compare the rows that exist against the columns that
    should, and create the missing cells empty - the honest state for a value nobody has
    given yet. Rows are never added: a column only gets a box on a row some other column of
    the same table actually has.
    """
    db.flush()
    created = 0
    tdocs = {tdoc.id: tdoc for tdoc in group.documents}
    for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
        tdoc = tdocs.get(jd.template_document_id)
        if tdoc is None:
            continue
        tables: dict[str, list] = {}
        for m in tdoc.marks:
            if m.is_multi_value and m.standalone_multi_value:
                tables.setdefault(_standalone_table_key(m), []).append(m)
        for marks in tables.values():
            if len(marks) < 2:
                continue
            cells = (
                db.query(JobFieldValue)
                .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id == jd.id,
                        JobFieldValue.mark_id.in_([m.id for m in marks]),
                        JobFieldValue.row_index.isnot(None))
                .all()
            )
            by_row: dict[int, dict[str, JobFieldValue]] = {}
            for c in cells:
                by_row.setdefault(c.row_index, {})[c.mark_id] = c
            for row_index, have in sorted(by_row.items()):
                sibling = next(iter(have.values()))
                for m in marks:
                    if m.id in have:
                        continue
                    logger.warning(
                        "standalone table on %s (job %s): row %d had no %r cell - created "
                        "empty so it can be filled in rather than going out blank",
                        tdoc.name, job.id, row_index, m.label_name,
                    )
                    db.add(JobFieldValue(
                        tenant_id=job.tenant_id, job_id=job.id, mark_id=m.id,
                        template_document_id=tdoc.id, job_document_id=jd.id,
                        set_index=sibling.set_index, label_name=m.label_name,
                        row_index=row_index, extracted_value=None,
                    ))
                    created += 1
    return created


def _backfill_new_line_fields(db: Session, job: Job) -> int:
    """Give an already-read job the product-line fields added to its template AFTER it was read.
    Returns how many empty boxes were created.

    A job only shows the fields it holds a value row for, and those rows are made when the
    document is read. A product-line field added to the template later (the DEEC fields for
    scheme 03, production 2026-12-02: JOB-00A886 read at 15:08, the fields made at 16:02) was
    simply absent - switching the line to 03 showed nothing, and only a re-read brought it.
    Run as the job is opened, so a template change reaches every job still being worked on.

    Narrow on purpose: only a per-line mark (multi-value, not a standalone table) with NO row
    at all on that job document - i.e. a field the read never knew about. A field the read did
    know about keeps exactly the rows it produced. Each missing field gets one EMPTY box per
    product line the document already has (set and line taken from the existing line fields).
    Never changes or removes a value.
    """
    if job.status in ("draft", "extracting", "completed", "duplicate"):
        return 0
    group = db.get(TemplateGroup, job.group_id)
    if group is None:
        return 0
    tdocs = {tdoc.id: tdoc for tdoc in group.documents}
    have = (
        db.query(JobFieldValue.job_document_id, JobFieldValue.mark_id,
                 JobFieldValue.set_index, JobFieldValue.row_index)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.mark_id.isnot(None),
                JobFieldValue.row_index.isnot(None))
        .all()
    )
    created = 0
    for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id).all():
        tdoc = tdocs.get(jd.template_document_id)
        if tdoc is None:
            continue
        line_marks = [m for m in tdoc.marks if m.is_multi_value and not m.standalone_multi_value]
        line_ids = {m.id for m in line_marks}
        lines = sorted({(s, r) for d, mid, s, r in have if d == jd.id and mid in line_ids})
        if not lines:
            continue
        present = {mid for d, mid, _s, _r in have if d == jd.id}
        for m in line_marks:
            if m.id in present:
                continue
            for set_index, row_index in lines:
                db.add(JobFieldValue(
                    tenant_id=job.tenant_id, job_id=job.id, mark_id=m.id,
                    template_document_id=tdoc.id, job_document_id=jd.id,
                    set_index=set_index, label_name=m.label_name,
                    row_index=row_index, extracted_value=None,
                ))
                created += 1
            logger.info("job %s: %s added to %s's %d line(s) - a field made after the read",
                        job.reference, m.label_name, tdoc.name, len(lines))
    return created


def _per_line_values(db: Session, job: Job, label: str) -> dict[tuple[int, int], str]:
    """One line-item field's value per line, keyed by (invoice set, line).

    One line can carry the same field from MORE THAN ONE place, and only one is the answer:
      * a blank duplicate (the same invoice attached twice, one copy reading nothing) - a real
        value always beats a blank one (production 2026-11-23, JOB-D6BE84);
      * a cross-check copy (a field linked to another document is copied there with no box of
        its own, read by meaning, only to compare) - the value read from a box DRAWN on its
        document beats the copy (Sea Export 2026-11-27: the Package List's copy of the
        description, "615-0504 03 HORN AS-DIS", went into the Combined Description instead of
        the invoice's "ELECTRIC HORNS-615-0504 03 HORN AS-DISC").
    Two real values of the same kind stay first-seen, as before."""
    rows = db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id,
        JobFieldValue.row_index.isnot(None),
        JobFieldValue.label_name == label).all()
    mark_ids = {fv.mark_id for fv in rows if fv.mark_id}
    drawn = {m_id for (m_id, w) in db.query(FieldMark.id, FieldMark.width)
             .filter(FieldMark.id.in_(mark_ids)).all() if (w or 0) > 0} if mark_ids else set()
    out: dict[tuple[int, int], str] = {}
    rank: dict[tuple[int, int], tuple[int, int]] = {}
    for fv in rows:
        key = ((fv.set_index or 1), fv.row_index)
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        r = (1 if val else 0, 1 if (not fv.mark_id or fv.mark_id in drawn) else 0)
        if key not in rank or r > rank[key]:
            out[key], rank[key] = val, r
    return out


def _product_line_keys(db: Session, job: Job) -> set[tuple[int, int]]:
    """Every product line on this job, as (invoice set, line number).

    A line is a row the job's product_description was read for - the label every import
    template uses, and kept exactly as it was whenever a job has it. A template whose
    description field is named otherwise (Sea Export's "description", 2026-11-27) had NO lines
    at all: no Combined Description, no per-line custom fields. For such a job the lines are
    the rows its per-line document boxes were read for (FieldMark.is_multi_value) - never a
    box that is its own table (standalone_multi_value: containers, numbered from 1 too), which
    is exactly why this is not "every row-indexed value"."""
    from sqlalchemy import or_

    keys = {
        ((r[0] or 1), r[1])
        for r in db.query(JobFieldValue.set_index, JobFieldValue.row_index)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                JobFieldValue.label_name == "product_description")
        .distinct().all()
    }
    if keys:
        return keys
    mark_ids = [
        m_id for (m_id,) in db.query(FieldMark.id)
        .join(TemplateDocument, FieldMark.document_id == TemplateDocument.id)
        .filter(TemplateDocument.group_id == job.group_id, FieldMark.is_multi_value.is_(True),
                or_(FieldMark.standalone_multi_value.is_(False), FieldMark.standalone_multi_value.is_(None)))
        .all()
    ]
    if not mark_ids:
        return set()
    return {
        ((r[0] or 1), r[1])
        for r in db.query(JobFieldValue.set_index, JobFieldValue.row_index)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                JobFieldValue.mark_id.in_(mark_ids))
        .distinct().all()
    }


def _backfill_missing_per_row_slots(db: Session, job: Job, custom_fields) -> int:
    """Give every product line a slot on every per-row field. Returns how many were created.

    The slots are built during extraction from a line list read ONCE, near the start. A product
    line written after that read gets no slot at all - and a line with no CTH ROW is worse than
    one with a blank CTH: there is no box on the screen to fill, and nothing for the approval
    gate to refuse, so the job can be filed with no tariff heading on that line and nothing
    anywhere saying so. Found on JOB-8BA341: eleven products on the invoice, ten with a CTH,
    and the job submittable.

    Deliberately NOT an attempt to reason about every path that could add a line late. The line
    list is read AGAIN, at the end, and anything missing is created. That holds whatever the
    cause was - a re-read of the document, a late page, a hand-added line - and it holds at
    eleven lines or at a thousand, because it compares the two SETS rather than trusting a
    count taken earlier.

    Created EMPTY, which is the honest state for a line nobody has answered: the gate already
    refuses an empty mandatory CTH, so the operator is asked rather than the line going out
    silently.
    """
    # A field keyed on its OWN standalone mark - ContainerTypeCode off container_type, say -
    # is counted in containers, not products. It gets exactly one slot per ACTUAL container,
    # and padding it out to the product count invents slots with no container to belong to:
    # they render nowhere (Container Detail only ever shows real container rows) yet still
    # count as "needs typing" and block the job. That is the same shape as the Bill of Lading
    # bug this whole episode started with, arrived at from the other side - and a test caught
    # it here before it shipped. Mirrors run_extraction's own field_keys rule exactly.
    group = db.get(TemplateGroup, job.group_id)
    standalone_labels = _standalone_mark_labels(group) if group else set()
    per_row_cfs = [
        c for c in custom_fields
        if getattr(c, "per_row", False)
        and not (
            (c.kind or "") == "lookup"
            and (getattr(c, "lookup_key_label", None) or "").strip() in standalone_labels
        )
    ]
    if not per_row_cfs:
        return 0
    db.flush()
    line_keys = _product_line_keys(db, job)
    if not line_keys:
        return 0
    created = 0
    for cf in per_row_cfs:
        have = {
            ((r[0] or 1), r[1])
            for r in db.query(JobFieldValue.set_index, JobFieldValue.row_index)
            .filter(JobFieldValue.job_id == job.id,
                    JobFieldValue.custom_field_id == cf.id,
                    JobFieldValue.row_index.isnot(None)).all()
        }
        missing = sorted(line_keys - have)
        if not missing:
            continue
        logger.warning(
            "per-row field %r on job %s: %d product line(s) had NO slot after extraction and "
            "were created empty - set/line %s. A line with no slot can be neither filled in "
            "nor refused, so this is the gap that lets a blank tariff heading through.",
            cf.label_name, job.id, len(missing), missing,
        )
        for key in missing:
            db.add(
                JobFieldValue(
                    tenant_id=job.tenant_id,
                    job_id=job.id,
                    custom_field_id=cf.id,
                    label_name=cf.label_name,
                    extracted_value=cf.hardcoded_value or "",
                    set_index=key[0],
                    row_index=key[1],
                )
            )
            created += 1
    db.flush()
    return created


def _excel_sheet(jdoc: JobDocument):
    """The one sheet an Excel document is (JobDocument.sheet_name), or None if unreadable."""
    from app.core.excel_text import WorkbookLocked, WorkbookUnreadable, read_workbook

    try:
        wb = read_workbook(Path(jdoc.file_path).read_bytes(), jdoc.file_path)
    except (OSError, WorkbookLocked, WorkbookUnreadable):
        logger.exception("could not read Excel document %s", jdoc.id)
        return None
    for sheet in wb.sheets:
        if sheet.name == jdoc.sheet_name:
            return sheet
    return None


def _excel_sheet_text(jdoc: JobDocument) -> str:
    from app.core.excel_text import sheet_text

    sheet = _excel_sheet(jdoc)
    return sheet_text(sheet) if sheet is not None else ""


def _excel_sheet_chunks(jdoc: JobDocument) -> list[tuple[str, int | None]]:
    """[(part text, expected item rows or None)] - see excel_text.sheet_row_chunks."""
    from app.core.excel_text import sheet_row_chunks

    sheet = _excel_sheet(jdoc)
    return sheet_row_chunks(sheet) if sheet is not None else []


def _dedupe_excel_rows(rows: list[dict], sheet, labels: list[str]) -> list[dict]:
    """Line items read from an Excel sheet, with the model's own repeats taken out.

    A sheet is exact data, so it can settle what the model invents: a line that repeats an
    earlier one value for value is dropped unless the sheet itself holds that line more often
    (counted by its most distinctive value - the longest text, e.g. the description or part
    number); a line whose values are only a part of an earlier line's (same quantity and
    amount, no code or description) is a stray copy and dropped too. JOB-CEF1C1: lines 41-45
    came back twice and item 107 once more without its code."""
    def norm(v):
        return " ".join(str(v or "").split()).upper()

    sheet_lines = [norm(" ".join(v for _c, v in cells)) for _r, cells in (sheet.rows if sheet else [])]
    kept: list[dict] = []
    seen: dict[tuple, int] = {}
    dropped = 0
    for r in rows:
        vals = {lab: norm(r.get(lab)) for lab in labels}
        filled = {k: v for k, v in vals.items() if v}
        if not filled:
            dropped += 1
            continue
        key = tuple(vals[lab] for lab in labels)
        if key in seen:
            ident = max((v for v in filled.values() if not v.replace(".", "").replace(",", "").isdigit()),
                        key=len, default="")
            in_sheet = sum(1 for line in sheet_lines if ident and ident in line) if ident else 0
            if seen[key] >= max(1, in_sheet):
                dropped += 1
                continue
        part_of_earlier = any(
            len(filled) < len([v for v in k if v])
            and all(dict(zip(labels, k)).get(lab) == v for lab, v in filled.items())
            for k in seen)
        if part_of_earlier:
            dropped += 1
            continue
        seen[key] = seen.get(key, 0) + 1
        kept.append(r)
    if dropped:
        logger.warning("Excel line items: %d repeated / partial line(s) dropped (%d kept)", dropped, len(kept))
    return kept


@keeps_answers
def run_extraction(
    db: Session, job: Job, only_job_document_id: str | None = None, *, is_rerun: bool = False,
) -> None:
    """Extract every marked field for a job's uploaded documents and set status to
    'extracted'. Reusable by the operator's Extract button AND the email auto-pull.

    `only_job_document_id` re-reads just ONE document - for when a single file changed (a page
    cut out, a page added, a reupload) and re-reading all four is work nobody asked for. Every
    other document keeps the values it already has; only this one is sent to the model again.

    is_rerun: True only when this is a deliberate "Re-run extraction" press (job.status was
    already past "draft" when the operator pressed it - see extract_job) - billed as a rerun
    event for however many pages are about to be re-sent to the extraction model, same
    record_billable_pages call every other re-processing cost uses. False (the default, the
    auto-trigger and a job's own first manual Extract press) stays unbilled: OCR is already
    billed at classification time, and reading it once to get any value at all out of a page
    that was already paid for is not a cost worth charging for a second time.

    What is NOT scoped, deliberately: every tenant CUSTOM field is still recomputed in full.
    They have no job_document_id of their own, and a field with no source_document_ids reads
    EVERY document as its fallback - so there is no honest way to tell whether a given CTH,
    composite or lookup depended on the file that just changed (see _wipe_derived_field_values,
    which documents the same limitation from the other side). Recomputing them all is what
    makes this safe: nothing can be left pointing at content that no longer says it. The saving
    is the per-document model calls, which is where the time actually goes.
    """
    if is_extraction_paused(db, tenant_id=job.tenant_id):
        # A Super Admin turned extraction off (see app/api/v1/system_settings.py) - before
        # any OCR or AI call, not after one fails. The two existing callers already handle
        # this cleanly: the background thread reverts a job stuck "extracting" back to
        # "draft" so it is not shown as processing forever, and the email puller's own
        # try/except just logs and leaves the job routed but not yet field-extracted -
        # either way, pressing Extract again once resumed is all that is needed.
        raise AIServiceUnavailable("extraction is paused")
    # When reading actually began (Production Support's queue-wait / extraction times).
    job.extraction_started_at = datetime.now(timezone.utc)
    job.extraction_finished_at = None
    # Read ONCE, up front, before anything in this run is ever flushed - the first-ever read
    # of a system setting lazily creates (and commits) its row if none exists yet (see
    # get_system_settings), and doing that lazily deep inside this function, after a
    # tentative write was already flushed but not committed, would incidentally commit that
    # half-built state along with it. Same reasoning as smart_upload/email_puller's own fix.
    extraction_engine = get_extraction_engine(db)
    vision_engine_model = get_settings().vision_engine_model
    group = db.get(TemplateGroup, job.group_id)
    # A slot can hold several files — three invoices are three rows sharing one
    # template_document_id — so this is a LIST per slot, in upload order, not one document.
    # Reading only the first is what silently dropped invoices 2 and 3.
    docs_by_tdoc: dict[str, list[JobDocument]] = {}
    for _jd in (db.query(JobDocument)
                .filter(JobDocument.job_id == job.id)
                .order_by(JobDocument.file_index).all()):
        docs_by_tdoc.setdefault(_jd.template_document_id, []).append(_jd)

    if is_rerun and group is not None:
        # Same documents the real extraction loop below will actually read (same skip
        # conditions: no file, no marks defined, or scoped to a different document) - billed
        # once, up front, so the cost is recorded even if a later per-document call fails.
        rerun_pages = sum(
            (jd.page_count or 0) if getattr(jd, "source_kind", "pdf") != "excel"
            else ((_excel_sheet(jd).billable_pages if _excel_sheet(jd) is not None else 0))
            for tdoc in group.documents if tdoc.marks
            for jd in docs_by_tdoc.get(tdoc.id, [])
            if jd.file_path and (not only_job_document_id or jd.id == only_job_document_id)
        )
        record_billable_pages(db, job, rerun_pages, is_rerun=True)

    # A "Re-run extraction" re-reads the documents, it does not mean "and throw away
    # whatever a human already typed" - the ERP rerun button's own tooltip already promises
    # exactly that ("Everything you have filled in is kept"), extraction's own re-run just
    # never lived up to it. Snapshotted before the delete below wipes it; restored into the
    # freshly-written rows further down (see the keyouted-snapshot loop). A field that
    # didn't exist before this run (a newly-added document, say) has no matching key and is
    # correctly left as freshly extracted - nobody has corrected it yet.
    #
    # Keyed on (mark_id, custom_field_id, job_document_id, row_index, set_index) - but
    # set_index is folded to a constant for any row that also carries a job_document_id
    # (every MARK-based row): that id alone already pins down the exact file, and its OWN
    # set_index is not always stable across a re-run (adding a second file to an
    # invoice-less slot like Bill of Lading can flip every file in that slot from the
    # "one-file-per-slot, force set 1" shortcut to genuinely unpaired/None, even though
    # neither existing file itself changed) - found by this fix's OWN test breaking. A
    # PER-ROW CUSTOM field has no job_document_id at all (see the write loop further down),
    # so its set_index is the only thing telling "row 1 of set 1" apart from "row 1 of set
    # 2" - two genuinely different products - and that one IS what needs to stay part of
    # the key.
    def _correction_key(fv) -> tuple:
        set_component = None if fv.job_document_id else fv.set_index
        return (fv.mark_id, fv.custom_field_id, fv.job_document_id, fv.row_index, set_component)

    old_corrections = {
        _correction_key(fv): fv.corrected_value
        for fv in db.query(JobFieldValue)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.corrected_value.isnot(None))
        .all()
    }

    # Clear any prior run - but on a SCOPED run only what this run will actually rewrite.
    # Every mark value carries its own job_document_id (both write sites below set it), so
    # "this document's readings" is an exact filter, and the untouched documents keep theirs.
    # Custom fields go regardless of scope: they are all recomputed below, for the reason in
    # this function's own docstring.
    prior = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id)
    if only_job_document_id:
        prior = prior.filter(
            or_(
                JobFieldValue.job_document_id == only_job_document_id,
                JobFieldValue.custom_field_id.isnot(None),
            )
        )
    prior.delete(synchronize_session=False)
    # A fresh extraction makes the job current again by definition - see
    # Job.needs_reextraction / _remove_document_file for how it gets set.
    job.needs_reextraction = False
    db.flush()

    doc_text_cache: dict[str, str] = {}  # keyed by JobDocument.id — per FILE, not per slot
    # Same key, this FILE's own OCR word boxes per (kept) page — see locate_value_bbox. Never
    # populated on the vision-fallback path (no OCR ran at all there, nothing to locate with).
    doc_tokens_cache: dict[str, list[tuple[int, list[dict]]]] = {}
    # Same key: the row count Document AI's own table geometry detected for this file, summed
    # across its (kept) pages - 0 when Document AI found no ruled/structured table anywhere in
    # it (a borderless layout, or simply no line-item table on this document). See
    # docai.py's _table_row_count/ocr_page_image and the multi-value cross-check below, which
    # treats 0 as "no signal available" rather than "zero rows".
    doc_table_row_count_cache: dict[str, int] = {}
    # Same key: the 1-based pages page_filter's repeated-annexure rule removed from this file.
    # Kept apart from the rest of the drop list ON PURPOSE. The carrier-terms rules only ever
    # trimmed the OCR TEXT - the page images below have always been sent whole, so a wrongly
    # dropped terms page still had its image read and nothing was lost. An annexure is
    # different: line items are read from the page PICTURES (extract_document_rows_from_images),
    # so leaving its images in would keep every duplicate row the text filter just removed.
    # Only these pages are withheld from the image read; every other drop behaves as it did.
    doc_annexure_pages_cache: dict[str, set[int]] = {}
    tdoc_by_id = {d.id: d for d in group.documents}
    custom_filter_texts = get_active_custom_filter_texts(db)

    def text_for_doc(jdoc: JobDocument) -> str:
        """Cached OCR text for ONE uploaded file.

        Also persists the raw OCR onto job_documents.extracted_json, so it lives in the
        database rather than only in the on-disk page cache.
        """
        if jdoc.id in doc_text_cache:
            return doc_text_cache[jdoc.id]
        # An Excel document (excel_mode "sheet") is read from its sheet's cells - exact values,
        # no OCR, no page images. See app/core/excel_intake.py.
        if getattr(jdoc, "source_kind", "pdf") == "excel":
            doc_text_cache[jdoc.id] = _excel_sheet_text(jdoc)
            doc_tokens_cache[jdoc.id] = []
            doc_table_row_count_cache[jdoc.id] = 0
            doc_annexure_pages_cache[jdoc.id] = set()
            return doc_text_cache[jdoc.id]
        tdoc_id = jdoc.template_document_id
        parts: list[str] = []
        tokens_by_page: dict[int, list[dict]] = {}
        table_row_counts_by_page: dict[int, list[int]] = {}
        if jdoc and jdoc.file_path:
            for page in range(1, jdoc.page_count + 1):
                try:
                    page_ocr = get_page_ocr(_job_doc_dir(jdoc.id), page)
                    # layout_text reassembles the page from Document AI's OWN paragraph/table
                    # grouping instead of its flat word-by-word stream - a table's columns
                    # stay columns and a multi-column page's two halves stay separate, rather
                    # than interleaving into one scrambled line. Falls back to the flat text
                    # for a processor response with nothing to group (see docai.py).
                    # structured_text is layout_text's reading-order fix for genuine multi-column
                    # regions (app/core/structure_engine.py); only used when the flag is on and
                    # the engine actually found something to fix on this page, else identical.
                    parts.append(
                        (get_settings().structure_engine_enabled and page_ocr.get("structured_text"))
                        or page_ocr.get("layout_text")
                        or page_ocr.get("text", "")
                    )
                    if page_ocr.get("tokens"):
                        tokens_by_page[page] = page_ocr["tokens"]
                    if page_ocr.get("table_row_counts"):
                        table_row_counts_by_page[page] = page_ocr["table_row_counts"]
                except Exception:  # noqa: BLE001
                    # Never swallow this silently. A failure here empties the OCR text, which
                    # drops the whole job to reading page images — much less accurate — and
                    # previously the reason (bad credentials, quota, missing page render) was
                    # discarded here, so nothing downstream could report why accuracy fell.
                    logger.exception(
                        "OCR FAILED for job doc %s page %d — falling back to page images",
                        jdoc.id, page,
                    )
        tdoc = tdoc_by_id.get(tdoc_id)
        # Strip a header reprinted on every page (shipper/consignee/invoice no. ahead of each
        # page's own slice of a line-item table) BEFORE the carrier-terms filter below - pure
        # intra-page noise, and found live to be a likely cause of row extraction losing most
        # of a 12-page invoice's real product lines (JOB-C9A21E). Applied to a COPY, not
        # `parts` itself - `parts` is persisted below as the genuinely raw, unfiltered OCR
        # record (extracted_json.pages), and a debugger relying on that contract must still
        # see the real thing, not what extraction actually read after this trim.
        deduped = strip_repeated_page_header(parts)
        # Strip carrier terms-and-conditions pages. A sea waybill's terms page is 39,572 of its
        # 43,956 characters and holds no data — it crowded other documents out of the shared
        # budgets and its prose is where "Blue Anchor" and "FREIGHT COLLECT" were mistaken for
        # a vessel name and an incoterm. Position is not fixed, so each page is judged alone.
        # An annexure that reprints an invoice this very file already carries - Caterpillar's
        # sea-export invoices, see page_filter.repeated_annexure_pages. Judged on the RAW
        # pages, not `deduped`: strip_repeated_page_header above removes the reprinted header
        # the rule reads a page's face from. Only EXTRACTION withholds it; classification
        # upstream still sees every page, so nothing about slotting or splitting moves.
        annexure = repeated_annexure_pages(parts)
        if annexure:
            for page_no, why in annexure.items():
                logger.info("job doc %s: page %d withheld from extraction — %s", jdoc.id, page_no, why)
        doc_annexure_pages_cache[jdoc.id] = set(annexure)
        kept, dropped_pages = filter_pages_with_custom(
            deduped, custom_filter_texts, tdoc.name if tdoc else "document",
            also_drop=set(annexure))
        doc_text_cache[jdoc.id] = "\n".join(kept)
        # Same drop list applies to the token boxes — a value's text should never be "found"
        # on a terms-and-conditions page extraction itself ignored.
        doc_tokens_cache[jdoc.id] = [
            (p, tokens_by_page[p]) for p in range(1, len(parts) + 1)
            if p not in dropped_pages and p in tokens_by_page
        ]
        # Same drop list once more — a stripped page's table (if it even had one) never counts
        # toward this document's detected row total. Summed across every table on every kept
        # page: most documents have exactly one line-item table on exactly one page, but a
        # table split across two pages must still add up to the printed whole.
        doc_table_row_count_cache[jdoc.id] = sum(
            sum(counts) for p, counts in table_row_counts_by_page.items() if p not in dropped_pages
        )
        if jdoc is not None and parts:
            jdoc.extracted_json = {
                "document": tdoc.name if tdoc else None,
                "doc_type": tdoc.doc_type if tdoc else None,
                "file": jdoc.original_name,
                "page_count": len(parts),
                # Every page as OCR'd, unfiltered — this is the raw record.
                "pages": parts,
                # Which of them extraction ignored, and the text it actually saw.
                "excluded_pages": dropped_pages,
                "text": doc_text_cache[jdoc.id],
            }
        return doc_text_cache[jdoc.id]

    def text_for(tdoc_id: str) -> str:
        """Every file in one slot, joined — for custom AI fields, which reason about the slot
        as a whole ("from the invoice") rather than about one particular file. Each file is
        headed with its own name so the model can tell three invoices apart instead of
        reading them as one run-on document."""
        out = []
        for d in docs_by_tdoc.get(tdoc_id, []):
            if not d.file_path:
                continue
            body = text_for_doc(d)
            if not body.strip():
                continue
            out.append(f"--- file: {d.original_name or d.id[:8]} ---\n{body}" if len(
                docs_by_tdoc.get(tdoc_id, [])) > 1 else body)
        return "\n\n".join(out)

    all_values: dict[str, str] = {}
    # label -> value for each uploaded file, kept apart so the invoice numbers can be read
    # back afterwards and the documents paired on them.
    per_file: dict[str, dict[str, str]] = {}
    # Every value written this run, so set_index can be stamped once pairing is known.
    written: list[JobFieldValue] = []

    # Parallel extraction by prefetch (app/core/parallel_extract.py). Off (the default,
    # parallel_extract_workers=1): the wrapped names below ARE the original functions and
    # nothing is planned. On: page text and every AI call the loop below will make are fetched
    # side by side first, mirroring the loop's own decisions exactly; the loop is unchanged and
    # finds each answer waiting. Its "every field blank -> retry once" calls bypass this.
    from app.core.large_job_lane import in_lane as _in_lane
    from app.core.parallel_extract import Prefetch, prefetch_page_ocr, workers_for as _xworkers

    # Live progress for the job page (app/core/extraction_progress.py): text -> ai -> docs ->
    # finishing. Cleared first so a re-run never inherits the previous run's start time.
    from app.core import extraction_progress as _xprog

    _xprog.clear(job.id)
    _pf = Prefetch(_xworkers(_in_lane()))
    _costly: list[str] = []         # the scans the costly model had to read: pages are added to the job for them
    _pf_fields = _pf.wrap("fields", extract_document_fields)
    _pf_fields_img = _pf.wrap("fields_img", extract_document_fields_from_images)
    _pf_rows = _pf.wrap("rows", extract_document_rows)
    _pf_rows_img = _pf.wrap("rows_img", extract_document_rows_from_images)
    # Fields ticked "copy exactly from the PDF text" - read again with the pictures AND the
    # PDF's own text (extraction.extract_exact_from_pdf_text). Planned with the rest.
    _pf_exact = _pf.wrap("exact", extract_exact_from_pdf_text)

    # FOLD_AI_FIELDS (Option E): an AI computed field that reads ONE document - and that
    # document is ONE file on this job - is asked in that document's own extraction call
    # (same images, its own instruction) instead of a separate call afterwards that read the
    # OCR text. Fields over several documents or several files keep their own call (given the
    # page images when there is no OCR text). Off = exactly as before.
    folded_by_tdoc: dict[str, list] = {}
    folded_values: dict[str, str] = {}
    fold_on = bool(getattr(get_settings(), "fold_ai_fields", False))
    if fold_on:
        from app.models.custom_field import CustomField as _FoldCF

        _mark_labels = {t.id: {m.label_name for m in t.marks} for t in group.documents}
        for _cf in db.query(_FoldCF).filter(_FoldCF.group_id == group.id, _FoldCF.kind == "ai").all():
            _src = _cf.source_document_ids or []
            if (len(_src) != 1 or getattr(_cf, "per_row", False)
                    or getattr(_cf, "multi_value_from_document", False)
                    or getattr(_cf, "lookup_key_label", None)):
                continue
            _tid = _src[0]
            _t_obj = next((t for t in group.documents if t.id == _tid), None)
            _files = [d for d in docs_by_tdoc.get(_tid, []) if d.file_path]
            if (_t_obj is None or not _t_obj.marks or len(_files) != 1
                    or _cf.label_name in _mark_labels.get(_tid, set())
                    or (only_job_document_id and _files[0].id != only_job_document_id)):
                continue
            folded_by_tdoc.setdefault(_tid, []).append(_cf)
        if folded_by_tdoc:
            logger.info("job %s: %d AI computed field(s) asked inside their document's extraction",
                        job.reference, sum(len(v) for v in folded_by_tdoc.values()))

    def _exact_specs_for(tdoc_in, fields_in: list[dict]) -> list[dict]:
        """The specs (as sent in the ordinary read) of this document's single-value fields
        ticked FieldMark.copy_from_pdf_text; [] when none are."""
        ticked = {m.label_name for m in tdoc_in.marks
                  if not m.is_multi_value and getattr(m, "copy_from_pdf_text", False)}
        return [f for f in fields_in if f.get("label") in ticked] if ticked else []

    def _fold(tdoc_id: str, fields_in: list[dict]) -> list[dict]:
        extra = folded_by_tdoc.get(tdoc_id) or []
        return fields_in + [{"label": c.label_name, "prompt": c.ai_prompt or "", "variations": []}
                            for c in extra]

    if _pf.on:
        _todo = [(t, d) for t in group.documents for d in docs_by_tdoc.get(t.id, [])
                 if d.file_path is not None and t.marks
                 and not (only_job_document_id and d.id != only_job_document_id)]
        # 1. page text, side by side, into the per-page cache files (no database)
        prefetch_page_ocr(
            [(_job_doc_dir(d.id), p) for _t, d in _todo
             if getattr(d, "source_kind", "pdf") != "excel" and d.id not in doc_text_cache
             for p in range(1, (d.page_count or 0) + 1)],
            _pf.workers, on_done=lambda d, t: _xprog.publish(job.id, "text", d, t))
        # 2. each document's text, one at a time as before; 3. plan the loop's calls
        for _t, _d in _todo:
            _text = text_for_doc(_d)
            _single = [m for m in _t.marks if not m.is_multi_value]
            _multi = [m for m in _t.marks if m.is_multi_value]
            _fields = _fold(_t.id, [field_spec(m, inline_format=True) for m in _single])
            _excel = getattr(_d, "source_kind", "pdf") == "excel"
            _force = reads_page_images(extraction_engine) and not _excel
            _vision = _force or (not _text.strip() and not _excel)
            _model = vision_engine_model if _force else None
            _imgs: list = [] if _excel else [_job_doc_dir(_d.id) / "pages" / f"page_{p}.png"
                                            for p in range(1, _d.page_count + 1)]
            _imgs = [p for p in _imgs if p.exists()]
            if not _vision:
                _pf.plan("fields", _text, _fields, tenant_id=job.tenant_id)
            else:
                _pf.plan("fields_img", _imgs, _fields, model=_model, tenant_id=job.tenant_id)
                _exact_specs = _exact_specs_for(_t, _fields)
                _typed = bool(_force and _exact_specs) and _typed_pdf(_d, _text)
                if _typed:
                    _pf.plan("exact", _imgs, _exact_specs, _text, model=_model,
                             tenant_id=job.tenant_id)
                elif _force and _exact_specs:       # a scan: its number and date from the enlarged page
                    _scan_specs = scan_second_read.specs_for(_exact_specs)
                    _shown = [p for p in _imgs if int(p.stem.split("_")[-1])
                              not in doc_annexure_pages_cache.get(_d.id, set())]
                    _pics = (scan_second_read.pictures(_job_doc_dir(_d.id), _original_of(_d), _shown)
                             if _scan_specs else [])
                    if _pics:
                        _pf.plan("fields_img", _pics, _scan_specs, model=_model, tenant_id=job.tenant_id)
            _aligned = [m for m in _multi if not m.standalone_multi_value]
            for _group in ([_aligned] if _aligned else []) + [[m] for m in _multi if m.standalone_multi_value]:
                _specs = [field_spec(m, inline_format=False) for m in _group]
                _standalone = len(_group) == 1 and getattr(_group[0], "standalone_multi_value", False)
                _rows_hint = doc_table_row_count_cache.get(_d.id, 0)
                if _excel:
                    for _part, _hint in _excel_sheet_chunks(_d):
                        _pf.plan("rows", _part, _specs, _hint, tenant_id=job.tenant_id)
                elif not _vision:
                    _pf.plan("rows", _text, _specs, _rows_hint or None, tenant_id=job.tenant_id)
                    if _imgs and not _standalone:
                        _pf.plan("rows_img", _imgs, _specs, _rows_hint or None,
                                 tenant_id=job.tenant_id, doc_text=_text)
                else:
                    _pf.plan("rows_img", _imgs, _specs, _rows_hint or None, model=_model,
                             tenant_id=job.tenant_id, doc_text=_text)
        _pf.run(on_done=lambda d, t: _xprog.publish(job.id, "ai", d, t))

    # What this customer's returnable-packaging lines should say - read once for the whole
    # run, because it is the same handful of rows for every document of the job. An empty list
    # (no rules set, which is every customer until someone sets one) means the crate rows are
    # left exactly as the reader returned them.
    _returnable_rules = returnable_defaults.load_rules(db, group.id)

    # The documents the loop below will actually read - for its "document N of M".
    _loop_total = sum(1 for t in group.documents for d in docs_by_tdoc.get(t.id, [])
                      if d.file_path is not None and t.marks
                      and not (only_job_document_id and d.id != only_job_document_id))
    _loop_no = 0

    # Every FILE, not every slot: a slot holding three invoices is read three times, and each
    # file's values are kept under its own job_document_id so three invoice numbers stay three
    # invoice numbers instead of overwriting one another.
    for tdoc, jd in [(t, d) for t in group.documents for d in docs_by_tdoc.get(t.id, [])]:
        if jd.file_path is None or not tdoc.marks:
            continue
        # A scoped run reads ONE document. The others' values were deliberately left in place
        # by the delete above, so skipping here keeps them exactly as they are rather than
        # blanking them - this `continue` and that filter only make sense together.
        if only_job_document_id and jd.id != only_job_document_id:
            continue

        _loop_no += 1
        _xprog.publish(job.id, "docs", _loop_no, _loop_total)
        ocr_text = text_for_doc(jd)

        def _spec(m, inline_format: bool = True):
            # One implementation, in extraction.py, shared with the wizard's demo and its
            # test-extract. They were three near-identical copies and only this one passed the
            # anchor and the example, so the wizard measured a different configuration from the
            # one that runs.
            return field_spec(m, inline_format=inline_format)

        # Fields ticked "multiple values" describe a line-item table and are read together
        # in one pass so their rows stay aligned; the rest are read as single values.
        single_marks = [m for m in tdoc.marks if not m.is_multi_value]
        all_multi_marks = [m for m in tdoc.marks if m.is_multi_value]
        fields = _fold(tdoc.id, [_spec(m) for m in single_marks])

        # The vision engine reads every document's image directly, by deliberate Settings
        # choice - a completely different reason to skip OCR text than the pre-existing
        # "OCR genuinely returned nothing" fallback below, so the two are told apart rather
        # than folded into one ambiguous "used_vision" cause. model_override is None for the
        # OCR-failure fallback (extraction.py then defaults to settings.openai_model exactly
        # as before this setting existed) and only becomes vision_engine_model when the
        # engine was deliberately chosen.
        is_excel_doc = getattr(jd, "source_kind", "pdf") == "excel"
        # Never vision for an Excel sheet: it has no page image, and its text is exact.
        engine_forces_vision = reads_page_images(extraction_engine) and not is_excel_doc
        used_vision = engine_forces_vision or (not ocr_text.strip() and not is_excel_doc)
        model_override = vision_engine_model if engine_forces_vision else None
        # Computed unconditionally (cheap - just a filesystem check): the row cross-check below
        # needs these page images even when OCR text is present and single-value extraction
        # stays text-based.
        _annexure = doc_annexure_pages_cache.get(jd.id, set())
        image_paths: list = [] if is_excel_doc else [
            _job_doc_dir(jd.id) / "pages" / f"page_{p}.png"
            for p in range(1, jd.page_count + 1) if p not in _annexure
        ]
        image_paths = [p for p in image_paths if p.exists()]
        if _annexure:
            logger.info(
                "job doc %s (%s): %d annexure page(s) %s withheld from the page-image read - "
                "they reprint line items this file already carries",
                jd.id, tdoc.name, len(_annexure), sorted(_annexure),
            )
        if used_vision and not engine_forces_vision:
            # WARNING, not INFO: reading page images instead of OCR text measurably degrades
            # accuracy, and until now it happened silently — a job could be read entirely from
            # images and look completely normal.
            logger.warning(
                "OCR text empty for job doc %s (%s) — falling back to vision on %d page image(s)",
                jd.id, tdoc.name, len(image_paths),
            )
        elif engine_forces_vision:
            logger.info(
                "job doc %s (%s): extraction engine reads the page images — reading %d page "
                "image(s) directly with %s, regardless of whether OCR text is available",
                jd.id, tdoc.name, len(image_paths), vision_engine_model,
            )

        if not used_vision:
            extracted = _pf_fields(ocr_text, fields, tenant_id=job.tenant_id)
        else:
            extracted = _pf_fields_img(
                image_paths, fields, model=model_override, tenant_id=job.tenant_id)

        # By request: a document whose EVERY single-value field came back blank in one pass is
        # far more likely a transient AI-call hiccup (a rate limit severe enough to exhaust
        # create_chat_completion_with_retry's own pool-wide retry, a dropped connection) than
        # genuinely empty paperwork - a real document marked up with fields almost never has
        # NONE of them readable. Retrying the exact same call once more, after a short pause,
        # catches that without ever touching the document's own slot or its uploaded file.
        # Replaces the old "bounce a document with a blank mandatory field out to Unclassified
        # Pages" behavior entirely - that had no way to tell "really blank" apart from "got
        # rate-limited" and sent the operator chasing phantom misclassifications. A document
        # that is genuinely wrong for its slot is now left exactly where it is, exactly as
        # blank as it reads - the operator deletes it themselves if it's really the wrong one.
        if single_marks and not any((extracted.get(m.label_name) or "").strip() for m in single_marks):
            import time as _time

            logger.warning(
                "job doc %s (%s): every field came back blank on the first pass - retrying "
                "once in case this was a transient AI-call failure, not genuinely empty "
                "paperwork", jd.id, tdoc.name,
            )
            _time.sleep(2)
            if not used_vision:
                retried = extract_document_fields(ocr_text, fields, tenant_id=job.tenant_id)
            else:
                retried = extract_document_fields_from_images(
                    image_paths, fields, model=model_override, tenant_id=job.tenant_id)
            if any((retried.get(m.label_name) or "").strip() for m in single_marks):
                extracted = retried

        # "Copy exactly from the PDF text" (FieldMark.copy_from_pdf_text): on a typed PDF the
        # ticked fields are read again, on their own, with the pictures AND the PDF's text, and
        # their characters copied from the text - the picture read dropped digits of invoice
        # numbers on MAA/AI/39114 (1182969060 read as 118296060). A scan has no text and is
        # left as read; an empty answer keeps what the ordinary read found.
        _exact_specs = _exact_specs_for(tdoc, fields)
        _typed = bool(engine_forces_vision and _exact_specs) and _typed_pdf(jd, ocr_text)
        if _typed:
            _exact = _pf_exact(image_paths, _exact_specs, ocr_text, model=model_override,
                               tenant_id=job.tenant_id)
            for _s in _exact_specs:
                _v = str(_exact.get(_s["label"]) or "").strip()
                if _v and _v != str(extracted.get(_s["label"]) or "").strip():
                    logger.info("job doc %s (%s): %s copied from the PDF text: %r (picture read %r)",
                                jd.id, tdoc.name, _s["label"], _v, extracted.get(_s["label"]))
                if _v:
                    extracted[_s["label"]] = _v
        # A scan has no text to copy from: its number and date are read again from the enlarged page, and a
        # difference is settled by a second model (app/core/scan_second_read.py).
        _second: dict[str, tuple[str, str]] = {}
        if engine_forces_vision and _exact_specs and not _typed:
            _scan_specs = scan_second_read.specs_for(_exact_specs)
            if _scan_specs:
                _second = scan_second_read.check(
                    extracted, _scan_specs,
                    scan_second_read.pictures(_job_doc_dir(jd.id), _original_of(jd), image_paths),
                    read=_pf_fields_img, model=model_override, other_model=get_settings().second_read_model,
                    tenant_id=job.tenant_id, where=f"job doc {jd.id} ({tdoc.name})",
                    one_page=len(image_paths) == 1, costly=(_asked := []))
                if _asked:
                    _costly.append(jd.id)
                scan_second_read.clean_up(_job_doc_dir(jd.id))

        # A freight bill's misc charge is a sum the AI does itself: put right when the bill's typed figures
        # prove a slip in adding (app/core/charge_sum_check.py, MAA/AI/39301).
        try:
            for _label, _why in charge_sum_check.check(extracted, ocr_text).items():
                logger.info("job doc %s (%s): %s: %s", jd.id, tdoc.name, _label, _why)
                _second[_label] = (scan_second_read.SOURCE, _why)
        except Exception:  # noqa: BLE001 - the reading then stays as it is
            logger.exception("job doc %s: charge sum check failed", jd.id)

        for _c in folded_by_tdoc.get(tdoc.id) or []:
            folded_values[_c.id] = str(extracted.get(_c.label_name) or "").strip()

        for mark in single_marks:
            val = extracted.get(mark.label_name)
            # 07-12-2026 read as 12-Jul when the job came in on 11 Dec: the document's own date
            # is settled by the calendar, not by a guess about the supplier (MAA/AI/37626).
            val = settle_day_month(mark.label_name, val, received_day(job.created_at),
                                   own_number(extracted))
            # is_target_value: the raw extraction is never shown as-is. It is looked up in
            # this mark's own reference table (keyed on nothing but itself - see
            # CustomFieldReferenceValue.mark_id); a match REPLACES it with the table's stored
            # value, no match returns empty rather than the raw text. target_value_raw keeps
            # the original so a later operator correction can still be remembered against the
            # right key even though `val`/extracted_value itself is now blank.
            raw_val = val
            if mark.is_target_value and val:
                from app.core.reference_cache import lookup_reference
                resolved = lookup_reference(db, mark_id=mark.id, match_values=[val],
                                            fuzzy=getattr(mark, "fuzzy_match", False))
                val = resolved or None
            # all_values is keyed by label, but the same label is marked on several documents
            # for cross-checking. A blank must never overwrite a value we already found: the
            # Freight Certificate carries no invoice number, and processing it last was wiping
            # the Invoice's. First non-empty wins — documents are ordered most-authoritative-first.
            if val or mark.label_name not in all_values:
                all_values[mark.label_name] = val or ""
            if val:
                per_file.setdefault(jd.id, {}).setdefault(mark.label_name, val)
            # Where this value's own text actually sits on THIS document — never the
            # template's static mark position, which is only right when a real document
            # happens to share the template sample's exact layout. None (no vision fallback,
            # or no confident text match) means the frontend shows no highlight at all.
            found = locate_value_bbox(doc_tokens_cache.get(jd.id, []), val) if val else None
            # Idempotent on the same reasoning as the multi-value and per-row loops elsewhere
            # in this function - see the per-row custom field loop's own comment for why.
            fv = (
                db.query(JobFieldValue)
                .filter(JobFieldValue.job_id == job.id, JobFieldValue.mark_id == mark.id,
                        JobFieldValue.job_document_id == jd.id, JobFieldValue.row_index.is_(None))
                .first()
            )
            if fv is not None:
                fv.label_name = mark.label_name
                fv.extracted_value = val
                fv.target_value_raw = raw_val if mark.is_target_value else None
                fv.found_page = found[0] if found else None
                fv.found_x = found[1] if found else None
                fv.found_y = found[2] if found else None
                fv.found_width = found[3] if found else None
                fv.found_height = found[4] if found else None
            else:
                fv = JobFieldValue(
                    tenant_id=job.tenant_id,
                    job_id=job.id,
                    mark_id=mark.id,
                    template_document_id=tdoc.id,
                    job_document_id=jd.id,
                    label_name=mark.label_name,
                    extracted_value=val,
                    target_value_raw=raw_val if mark.is_target_value else None,
                    found_page=found[0] if found else None,
                    found_x=found[1] if found else None,
                    found_y=found[2] if found else None,
                    found_width=found[3] if found else None,
                    found_height=found[4] if found else None,
                )
                db.add(fv)
            if mark.label_name in _second and val:
                fv.value_source, fv.source_note = _second[mark.label_name]
            elif fv.value_source in (scan_second_read.SOURCE, scan_second_read.UNSURE):
                fv.value_source, fv.source_note = None, None        # an earlier read's remark
            written.append(fv)

        # Document Validation's own "bounce a document with a blank mandatory field out to
        # Unclassified Pages" behavior has been removed entirely, by request - see the
        # all-fields-blank retry above instead. A document is never auto-removed from its slot
        # any more, no matter what its fields read; if one genuinely belongs somewhere else,
        # the operator deletes it themselves (DELETE .../documents/{id}/file) rather than the
        # system guessing. jd.extraction_attempted is no longer read here (nothing else in the
        # codebase reads it either) - left as existing, inert state rather than migrated away.

        # One JobFieldValue per table row, tagged with row_index so the columns line up:
        # row 3's description, quantity and price all carry row_index 3.
        def _row_read_looks_broken(candidate_rows: list, labels: list[str]) -> bool:
            """A field that comes back IDENTICAL across every single row, despite several rows
            existing, is usually a header/section label bleeding into every row (a table's own
            "VVVF" heading misread as every row's own PO Number) rather than genuine per-row
            data. Used to keep a read like that from being trusted just because it happens to
            have more rows than another.

            Skips identity/descriptive columns on purpose - a description, a material or part
            code, a unit price, a unit-of-measure - because those CAN legitimately be identical
            on every row of a real document: three PO numbers for the SAME product, at the SAME
            price, correctly print the same description, material code and price on all three
            rows (see JOB-290770 - three genuine rows, one product, three POs, correctly
            identical on exactly those columns). This check used to flag that CORRECT read as
            broken forever, because 3-of-3 identical is what RIGHT looks like for those fields,
            not a header bleeding through - and once broken, every downstream cross-check that
            depends on "not broken" (see sums_disagree and the printed-total check below) never
            ran again for this document. PO numbers, quantities and amounts are never excluded -
            those are per-transaction facts that essentially never coincide by chance on
            genuinely different rows, so identical readings across three or more of THEM really
            is the original warning sign this function exists to catch.
            """
            if len(candidate_rows) < 3:
                return False
            identity_pattern = re.compile(
                r"(description|material|part.?code|unit.?price|quantity.?type|uom|unit.?of.?measure)",
                re.IGNORECASE,
            )
            for label in labels:
                if identity_pattern.search(label):
                    continue
                values = [r.get(label) for r in candidate_rows if r.get(label)]
                if len(values) >= 3 and len(set(values)) == 1:
                    return True
            return False

        # A mark ticked standalone_multi_value is its own table - never meant to line up
        # against any other per-row field (a container count has nothing to do with how many
        # products are on the invoice, or even with another container field's own natural
        # count). Batching it in with the row-aligned group forces every field in the batch
        # to answer for the SAME row count via one shared `rows` array - which silently pulled
        # a working single-field read (4 real containers) back into the row count a SECOND,
        # unrelated field implied (8), re-admitting seal numbers to fill the extra slots. Each
        # standalone mark is therefore read in its own, fully independent pass; the ordinary
        # row-aligned fields (CTH, RITC, a part description) are completely unaffected -
        # exactly the same single batch as before, with exactly the same row count.
        row_aligned_marks = [m for m in all_multi_marks if not m.standalone_multi_value]
        mark_groups = (
            ([row_aligned_marks] if row_aligned_marks else [])
            + [[m] for m in all_multi_marks if m.standalone_multi_value]
        )
        # Set by the KPC rule below when it puts this document's rows on a per-piece footing,
        # and read by the totals block after this loop: the document's own printed total is in
        # the same unit its rows were, so it has to follow them. See reconcile_total.
        _kpc_doc = False
        for multi_marks in mark_groups:
            row_specs = [_spec(m, inline_format=False) for m in multi_marks]
            row_labels = [f["label"] for f in row_specs]
            # A standalone field (container_number, say) is read from a document that is
            # often a sparse, irregular table - a world apart from a dense product-line
            # table, which is what the "prefer whichever reading found MORE rows" heuristic
            # below was built for (there, the demonstrated failure mode is rows going
            # missing, never spurious extras). On a real job the opposite failure showed up
            # instead: text correctly read exactly 1 real container, but the page image
            # hallucinated 4 more (scraping nearby invoice/reference numbers to fill out
            # what it mistook for more table rows) - and "more rows wins" then threw away
            # the one answer that was actually right. A standalone field's own row count has
            # nothing to back it up the way a product table's printed total/Document AI
            # geometry does, so it skips that cross-check entirely and trusts its own text
            # reading, exactly as before this whole reconciliation block existed.
            is_standalone_group = len(multi_marks) == 1 and getattr(
                multi_marks[0], "standalone_multi_value", False)
            # The returnable-packaging table is read by a call of its own further down -
            # the only read that knows its columns. The MAIN row read has no idea that table
            # is special: it is a table of numbered rows on a page, so it returns it as
            # products and the job carries every crate TWICE, the second copy with the goods
            # quantity instead of the container count and no description at all - which is
            # why every box on those rows reads "not found" (JOB-F48C5F: 46 real crate rows
            # and 46 copies). Reading that table also costs the main read its attention: the
            # same run returned only 15 of the invoice's ~46 PRODUCT lines.
            # Kept exactly in step with the crate call's own condition below - if that call is
            # not going to happen, the main read must still be free to find the crates.
            _crates_have_their_own_call = bool(
                image_paths and not is_standalone_group and _returnable_rules)
            # Document AI's own detected table geometry (see docai.py's _table_row_count) - 0
            # when it found no ruled/structured table on this document at all, treated
            # everywhere below as "no signal available", never as "zero rows". Passed into
            # BOTH readers as a prompt hint (helps the FIRST pass, not just this cross-check)
            # and used below as a third, independent source of truth for "how many rows are
            # there really" - the two LLM reads otherwise only ever argue with each other.
            detected_row_count = doc_table_row_count_cache.get(jd.id, 0)
            # The crate rule is decided by the document's own text (extraction._crates_expected).
            # With Document AI off that text is empty on a scanned invoice, so the crate lines
            # are NOT being read at the moment. Switching the rule on per CUSTOMER instead was
            # tried on 7 Dec 2026 and withdrawn: it reaches every page, and a rule naming a
            # MATERIAL column and a CONTAINER column wrecked an ordinary product page (31
            # products read without it, 0 with it). To aim it at the crate page alone, the page
            # reading has to be steady first - and today it is not (see VISION_PAGES_PER_CALL).
            if is_excel_doc:
                # A long sheet is read in parts, each repeating the heading rows, then joined in
                # order - one huge table in one call is where rows get dropped.
                rows = []
                for part, part_hint in _excel_sheet_chunks(jd):
                    rows.extend(_pf_rows(part, row_specs, part_hint, tenant_id=job.tenant_id) or [])
                # The sheet settles what the model repeated, and says how many items there are.
                from app.core.excel_text import header_row_index, numbered_items

                _sheet = _excel_sheet(jd)
                rows = _dedupe_excel_rows(rows, _sheet, row_labels)
                if _sheet is not None:
                    _h = header_row_index(_sheet)
                    _items = numbered_items(_sheet.rows[_h + 1:] if _h is not None else _sheet.rows)
                    if _items and len(rows) != _items:
                        logger.warning("job %s: %s read %d line(s) but the sheet numbers %d item(s)",
                                       job.reference, tdoc.name, len(rows), _items)
            elif not used_vision:
                rows = _pf_rows(ocr_text, row_specs, detected_row_count or None,
                                tenant_id=job.tenant_id)
                # Line-item tables are the highest-error part of extraction: a table whose OCR
                # text doesn't preserve visual column order can make the model silently drop or
                # merge rows (see ROW_IS_A_PRODUCT in extraction.py) no matter how the prompt is
                # worded, because the text itself no longer carries the row boundaries. The
                # rendered page image doesn't suffer that scrambling, so cross-check it whenever
                # it's available. Prefer it when it found MORE rows (the demonstrated failure
                # mode is rows going missing or merging, never spurious extra ones) OR when the
                # text read itself looks broken - but never prefer a candidate that itself looks
                # broken just because it has a higher row count.
                if image_paths and not is_standalone_group:
                    vision_rows = _pf_rows_img(
                        image_paths, row_specs, detected_row_count or None,
                        tenant_id=job.tenant_id, doc_text=ocr_text,
                        skip_crate_table=_crates_have_their_own_call)
                    vision_broken = _row_read_looks_broken(vision_rows, row_labels)
                    text_broken = _row_read_looks_broken(rows, row_labels)
                    # Row counts can agree while the VALUES don't - see _row_sums_disagree for
                    # the live failure this closes that the count/looks-broken checks above
                    # structurally cannot. Only checked when neither read already looks broken
                    # and the counts already agree - a real count difference is handled above,
                    # and a read that looks broken is already headed for replacement regardless.
                    sums_disagree = (
                        not vision_broken and not text_broken and len(vision_rows) == len(rows)
                        and _row_sums_disagree(rows, vision_rows, row_labels)
                    )
                    # Both reads agreeing on a count neither the printed total NOR Document
                    # AI's own detected table corroborates is a failure mode nothing here can
                    # actually fix (which row is missing/extra isn't knowable from a count
                    # alone) - but it's exactly the kind of silent wrong answer that should at
                    # least be visible in the logs instead of looking like agreement settled it.
                    if (not vision_broken and not text_broken and len(vision_rows) == len(rows)
                            and detected_row_count and len(rows) != detected_row_count):
                        logger.warning(
                            "multi-value on %s: text and image both read %d row(s), but "
                            "Document AI's own table layout detected %d - neither reader "
                            "matches; keeping the agreed-upon read since which row is "
                            "missing/extra isn't knowable from a count alone",
                            tdoc.name, len(rows), detected_row_count,
                        )
                    prefer_vision = bool(
                        vision_rows and not vision_broken
                        and (text_broken or len(vision_rows) > len(rows))
                    )
                    settled = False
                    # A row-COUNT disagreement defaults to "more rows wins" above, on the
                    # assumption a drop/merge losing a row is the only real failure mode - but
                    # that assumption is exactly what a wrongly-INCLUDED total/subtotal row
                    # breaks (a document with 20 real rows read as 22). Document AI's own
                    # detected table row count is a genuine third, independent signal - neither
                    # LLM read's own guess - so it settles a count disagreement ahead of
                    # everything else whenever it's available and only one candidate matches it.
                    if not vision_broken and not text_broken and len(vision_rows) != len(rows) and detected_row_count:
                        text_matches_detected = len(rows) == detected_row_count
                        vision_matches_detected = len(vision_rows) == detected_row_count
                        if text_matches_detected != vision_matches_detected:
                            prefer_vision = vision_matches_detected
                            settled = True
                            logger.warning(
                                "multi-value on %s: %d row(s) from text vs %d from the image - "
                                "settled by Document AI's own detected table row count (%d), "
                                "which only %s matches",
                                tdoc.name, len(rows), len(vision_rows), detected_row_count,
                                "the image" if vision_matches_detected else "the text",
                            )
                    # A row-COUNT disagreement defaults to "more rows wins" above, on the
                    # assumption a drop/merge losing a row is the only real failure mode - but
                    # JOB-290770 disproved that: the image read invented a 4th row by mistaking
                    # a PO number for a new product (item_quantity summed to 3304), while the
                    # text read's 3 rows summed to exactly 5226 - this invoice's own printed
                    # total_quantity. Where the template captures a column's own total as a
                    # plain field alongside its row-level one, that total names which candidate
                    # actually adds up, and settles it ahead of row count entirely. Skipped once
                    # the detected-row-count check above already settled it.
                    if not settled and not vision_broken and not text_broken and len(vision_rows) != len(rows):
                        for label in row_labels:
                            known_total = _numeric_total_field(extracted, label)
                            if known_total is None:
                                continue
                            text_sum = numeric_total([r.get(label) for r in rows])
                            vision_sum = numeric_total([r.get(label) for r in vision_rows])
                            if text_sum is None or vision_sum is None:
                                continue
                            text_matches = math.isclose(text_sum, known_total, rel_tol=0.02, abs_tol=0.5)
                            vision_matches = math.isclose(vision_sum, known_total, rel_tol=0.02, abs_tol=0.5)
                            if text_matches != vision_matches:
                                prefer_vision = vision_matches
                                logger.warning(
                                    "multi-value on %s: %d row(s) from text vs %d from the image - "
                                    "settled by %r, whose printed total %s only %s's row sum matches",
                                    tdoc.name, len(rows), len(vision_rows), label, known_total,
                                    "the image" if vision_matches else "the text",
                                )
                                break
                    if prefer_vision:
                        logger.warning(
                            "multi-value on %s: OCR text read %d row(s)%s but the page image "
                            "read %d - using the image result",
                            tdoc.name, len(rows), " (looked broken)" if text_broken else "",
                            len(vision_rows),
                        )
                        rows = vision_rows
                    elif sums_disagree:
                        # SAME row count, at least one column's values genuinely disagree - but
                        # a wholesale swap trades one column's accuracy for another's rather
                        # than fixing the one that was actually wrong (JOB-290770 again: vision
                        # finally got item_quantity right, matching total_quantity, but its
                        # reading of the tiny material code and PO number was WORSE than text's
                        # - swapping the whole row lost ground it didn't need to). Merge PER
                        # COLUMN instead: a column with a matching printed total is settled by
                        # it; a column with no total to check but a genuine numeric
                        # disagreement keeps the existing default of trusting the image (the
                        # rendered page doesn't suffer OCR's column-order scrambling - see the
                        # comment above); a column neither numeric nor disagreeing (a
                        # description, a material code) is left as text read it, on the
                        # grounds that plain disagreement alone is no evidence THAT column was
                        # the one that broke.
                        for label in row_labels:
                            text_col = [r.get(label) for r in rows]
                            vision_col = [r.get(label) for r in vision_rows]
                            text_sum = numeric_total(text_col)
                            vision_sum = numeric_total(vision_col)
                            if text_sum is None or vision_sum is None:
                                continue
                            known_total = _numeric_total_field(extracted, label)
                            if known_total is not None:
                                text_matches = math.isclose(text_sum, known_total, rel_tol=0.02, abs_tol=0.5)
                                vision_matches = math.isclose(vision_sum, known_total, rel_tol=0.02, abs_tol=0.5)
                                use_vision = vision_matches and not text_matches
                                reason = f"its printed total {known_total!r}"
                            elif not math.isclose(text_sum, vision_sum, rel_tol=0.02, abs_tol=0.5):
                                use_vision = True
                                reason = "text vs image disagreeing on this column alone"
                            else:
                                continue
                            if use_vision:
                                logger.warning(
                                    "multi-value on %s: column %r settled by %s - using the "
                                    "image's reading for that column only",
                                    tdoc.name, label, reason,
                                )
                                for i, row in enumerate(rows):
                                    row[label] = vision_col[i]
            else:
                # Previously this branch required OCR text, so with none the line items were
                # dropped outright while the single fields still returned — an invoice would
                # come back with a supplier and a total but no products at all.
                rows = _pf_rows_img(
                    image_paths, row_specs, detected_row_count or None, model=model_override,
                    tenant_id=job.tenant_id, doc_text=ocr_text,
                    skip_crate_table=_crates_have_their_own_call)
            if is_standalone_group and multi_marks[0].label_name == "container_number":
                for r in rows:
                    if r.get("container_number"):
                        r["container_number"] = _normalize_container_number(r["container_number"])
                before = len(rows)
                rows = [r for r in rows if _is_valid_container_number(r.get("container_number"))]
                if len(rows) != before:
                    logger.warning(
                        "multi-value on %s: dropped %d row(s) that weren't a valid container "
                        "number (4 letters + 7 digits) - likely a seal number read as an extra "
                        "container row",
                        tdoc.name, before - len(rows),
                    )
                before = len(rows)
                rows = [r for r in rows if not _is_truncated_reference_number(
                    str(r.get("container_number") or "").strip().upper(), ocr_text)]
                if len(rows) != before:
                    logger.warning(
                        "multi-value on %s: dropped %d row(s) that were a truncated fragment "
                        "of a longer reference number (booking no., sea waybill no., ...), not "
                        "a real standalone container number",
                        tdoc.name, before - len(rows),
                    )
            # ASK AGAIN WHEN THE READ CAME BACK POOR. The model does not read a dense,
            # sideways, multi-page table the same way twice: one Allison invoice, same pages,
            # runs minutes apart, returned anywhere from 0 to 95 rows. A read with no rows at
            # all, or rows carrying no numbers, is the bad end of that spread, and asking once
            # more draws a fresh answer. The better of the two is kept - better meaning more
            # COMPLETE rows, since a long read of half-filled lines is worse than a short one
            # that is right. One extra call, only after a read that was already unusable.
            # A MULTI-PAGE TABLE IS ALWAYS READ TWICE. Asking only after a read "looked
            # thin" was not enough, and JOB-845C0E showed why: one run gave 72 rows and the
            # next 25, and the 25 did not look thin at all - 88% of them carried their
            # numbers. It was complete and SHORT, and nothing about it said so. There is no
            # longer any count to check it against either: Document AI's own table row count
            # went with OCR_ENGINE=pdftext.
            #
            # So the only reference for one reading of these pages is another reading of
            # them. Two asks, keep whichever found more COMPLETE rows. One page is left
            # alone - the spread is a long-table problem, and a single page has not shown it.
            if (used_vision and image_paths and not is_standalone_group
                    and (len(image_paths) > 1 or rows_look_thin(rows, row_labels))):
                again = _pf_rows_img(
                    image_paths, row_specs, detected_row_count or None, model=model_override,
                    tenant_id=job.tenant_id, doc_text=ocr_text,
                    skip_crate_table=_crates_have_their_own_call)
                picked = better_rows(again, rows, row_labels)
                if picked is not rows:
                    logger.warning("job %s, %s: read twice - %d row(s) then %d, keeping the "
                                   "fuller read", job.reference, tdoc.name, len(rows),
                                   len(again))
                rows = picked
                # STILL without its numbers after a second ask: the pages are lying on their
                # side and telling the reader so (SIDEWAYS_PAGES, free) was not enough. Turn
                # them and read once more - measured on JOB-F48C5F page 4, 21 quantities of
                # 32 rows as it is against 28 of 28 turned. This is the only paid step in the
                # chain and the last one: a document that reads cleanly never reaches it.
                if rows_look_thin(rows, row_labels):
                    turned = rows_from_turned_pages(
                        image_paths, row_specs, detected_row_count or None,
                        model=model_override, tenant_id=job.tenant_id)
                    best = better_rows(turned, rows, row_labels)
                    if best is turned:
                        logger.warning("job %s, %s: read again with the pages turned - "
                                       "%d row(s) instead of %d", job.reference, tdoc.name,
                                       len(turned), len(rows))
                    rows = best

            # THE DOCUMENT CHECKS THE READ. An invoice prints what its lines add up to, and
            # that total is already on this job as an ordinary field, so asking whether the
            # lines reach it costs nothing - no call, no OCR, no setting. Nothing has checked
            # a row read since Document AI's table row count went with OCR_ENGINE=pdftext.
            #
            # Short of it, the pages are read ONE AT A TIME, which finds lines a single call
            # never returns (103 against 11 on JOB-2BE49C's invoice) but does not find the
            # same ones twice. Judged against the printed total it does not have to: whichever
            # read lands nearer that total is kept, and a worse page-by-page read is thrown
            # away. Deliberately OUTSIDE the retry above, so a single-page document that reads
            # short is caught too - production has four of those, each with one line against a
            # whole invoice.
            # `extracted`, NOT all_values: a document's lines are checked against the total
            # THAT document prints. all_values is keyed by label across every document on the
            # job, so a packing list's rows were being measured against the invoice's total,
            # found short, and read again page by page - a second full set of lines on top of
            # the invoice's own. That is what made JOB-2BE49C read 138% of its invoice and
            # JOB-D8E802 155%. A document that prints no total of its own is simply never
            # checked, which is exactly right for a packing list.
            if (used_vision and image_paths and not is_standalone_group
                    and rows_fall_short(rows, extracted)):
                printed = document_total(extracted)
                if ROWS_RESCUE_PAGE_BY_PAGE:
                    logger.warning(
                        "job %s, %s: the lines add up to %.2f but the document says %.2f - "
                        "reading it a page at a time", job.reference, tdoc.name,
                        rows_value(rows), printed)
                    by_page = rows_page_by_page(
                        image_paths, row_specs, model=model_override,
                        tenant_id=job.tenant_id, doc_text=ocr_text, printed_total=printed,
                        skip_crate_table=_crates_have_their_own_call)
                    rows = closer_to_total(by_page, rows, extracted)
                # Say so loudly either way. This is the part that was missing: a half-read
                # invoice looks exactly like a whole one on the job screen, and that is how 15
                # lines of 43 reached a customer.
                if rows_fall_short(rows, extracted):
                    logger.error(
                        "job %s, %s: LINES DO NOT ADD UP - %d row(s) worth %.2f against the "
                        "%.2f this document prints (%.0f%%). Products are missing from this "
                        "job.", job.reference, tdoc.name, len(rows), rows_value(rows),
                        printed, 100 * rows_value(rows) / printed if printed else 0)
                elif rows_overshoot(rows, extracted):
                    # The rescue read landed NEARER the printed total but past it, which means
                    # it has read some lines twice. Nearer is still the better of the two, so
                    # it is kept - but a declaration carrying doubled lines is as wrong as one
                    # missing them, and nobody would see it otherwise.
                    logger.error(
                        "job %s, %s: LINES ADD UP TO MORE THAN THE DOCUMENT PRINTS - %d row(s) "
                        "worth %.2f against %.2f (%.0f%%). Some lines have been read twice.",
                        job.reference, tdoc.name, len(rows), rows_value(rows), printed,
                        100 * rows_value(rows) / printed if printed else 0)
                else:
                    logger.warning(
                        "job %s, %s: a page at a time settled it - %d row(s) worth %.2f "
                        "against %.2f", job.reference, tdoc.name, len(rows),
                        rows_value(rows), printed)

            # The returnable-packaging crates, in a call of their own - never mixed into the
            # product prompt, which is what wrecked the product read when it was tried (31
            # products to 0). Only for a customer whose Tenant Admin rules say they ship
            # crates, so it is one extra call on their documents and none on anyone else's,
            # and it needs no text on the page - which matters, since OCR_ENGINE=pdftext
            # leaves a scanned invoice with none. Whatever it returns, the product rows above
            # are already read and cannot be touched by it.
            # The consignee is a COMPUTED field: at this point in the run, reading the
            # documents, it usually does not exist yet, so narrowing to this customer here
            # would skip the call on the very first document - which is what happened the
            # first time this was wired. Any crate rule on the template is enough to ask;
            # the call cannot hurt the product rows, so the cost of asking once too often is
            # a call, not a wrong job.
            # Asked whenever the TEMPLATE has crate rules at all - never narrowed to this
            # customer here. Narrowing it was tried and it silently switched the whole thing
            # off: the name available this early is the document's own spelling ("ALLISON
            # TRANSMISSION INDIA (EOU)"), the rules are written against the ERP's ("ALLISON
            # TRANSMISSION INDIA PVT LTD"), nothing matched, and no crate call was ever made.
            # Which customer's wording to use is settled later, by apply_to_job, which tries
            # every name the job carries. Asking once too often costs a call; not asking costs
            # the crate lines.
            if image_paths and not is_standalone_group and _returnable_rules:
                _crates = extract_returnable_rows_from_images(
                    image_paths, row_specs, model=model_override, tenant_id=job.tenant_id)
                # Same spread as the product read: this call found 43 crate lines on one run
                # of a job and none at all on the next. A customer whose rules say they ship
                # crates has them on the paper, so nothing found is a failed read, not an
                # answer - asked once more before being believed.
                if not _crates:
                    _crates = extract_returnable_rows_from_images(
                        image_paths, row_specs, model=model_override, tenant_id=job.tenant_id)
                    if _crates:
                        logger.warning("job %s, %s: crates found only on the second ask",
                                       job.reference, tdoc.name)
                if _crates:
                    logger.warning("job %s, %s: %d returnable crate row(s) added",
                                   job.reference, tdoc.name, len(_crates))
                    rows = list(rows) + _crates
                    # Belt and braces behind skip_crate_table above: whatever the reader was
                    # told, any crate line it STILL returned as a product is dropped here,
                    # matched on material + unit price + amount. Costs nothing - no call, no
                    # model - and a document whose crate read came back empty loses nothing,
                    # because there is then nothing for a row to repeat.
                    rows, _repeats = drop_crate_table_repeats(rows)
                    if _repeats:
                        logger.warning(
                            "job %s, %s: dropped %d row(s) that repeat the returnable-"
                            "packaging table - the main read returned it as products too",
                            job.reference, tdoc.name, _repeats)

            # THE OPERATOR SHOULD SEE THE PAGE THE WAY THE READER DID.
            #
            # The row read turns a page that lies on its side and keeps the better reading -
            # an Allison invoice page gives 0 rows as it lies and 53 rows worth 238,349.85
            # turned 90. Until now that turn lived in a temp file and was thrown away, so the
            # VALUES came out right while the page stayed sideways on the job screen, which
            # is what everybody actually looks at.
            #
            # page_turn.turn_document only sets the PDF page's own rotation - nothing is
            # redrawn - and the pictures are then drawn again to match. The note is cleared
            # afterwards so a later run cannot turn the same page twice.
            try:
                _noted = [turn_of(p) for p in (image_paths or [])]
                if any(_noted) and jd.file_path:
                    _doc = Path(jd.file_path)
                    if turn_document(_doc, _noted):
                        jd.page_count = _render_pages(_doc, _doc.parent / "pages")
                        for _p in image_paths:
                            clear_turn(_p)
                        logger.warning(
                            "job %s, %s: turned %d page(s) of the job's own copy to match the "
                            "reading, so the operator sees them upright",
                            job.reference, tdoc.name, sum(1 for t in _noted if t))
            except Exception:  # noqa: BLE001 - the preview must never fail an extraction
                logger.exception("job %s, %s: could not turn the job's copy",
                                 job.reference, tdoc.name)

            # A row with nothing in ANY field is not a line item - it is the reader padding
            # out a table it could not read. Dropping them here, before they are written, is
            # what keeps them off the declaration: a page of a packing list that holds no
            # table at all came back as 46 blank rows on SIT (7 Dec 2026), and every one of
            # them would have been a line on the job. Counted in the log so a document that
            # produces a lot of them is still visible.
            _blank = [r for r in rows if not row_has_content(r)]
            if _blank:
                rows = [r for r in rows if row_has_content(r)]
                logger.warning("job %s, %s: dropped %d empty row(s) the reader returned",
                               job.reference, tdoc.name, len(_blank))
            # A CASE-BREAKDOWN LINE IS NOT A PRODUCT, ON AN INVOICE THAT HAS THEM.
            #
            # An Allison invoice prints one PRICED line per product and continuation lines
            # under it carrying only the case and its case quantity - same part number, no
            # price, no amount, no description. They are not goods, each reads "not found" in
            # every box the operator must fill, and JOB-F48C5F carried 118 rows of which 44
            # were these.
            #
            # ONLY for a customer whose Tenant Admin rules say they ship returnable crates,
            # which is what puts case breakdowns on an invoice in the first place. Applied to
            # everyone it does real damage: measured on production, it would have dropped 206
            # rows belonging to NOKIA, whose jobs read 100% of their invoices exactly today,
            # and 31 more belonging to Juniper. The rule is right for the documents it was
            # written for and wrong for theirs, and nothing about a row says which it is -
            # only the customer does.
            # The ERP consignee name is COMPUTED and does not exist yet at this point - the
            # document offers only its own spelling, "ALLISON TRANSMISSION INDIA (EOU)",
            # which the crate rules deliberately treat as a different consignee. That caution
            # is right for choosing whose wording goes on a line and wrong for the only
            # question here, which is whether this customer's invoices print case breakdowns.
            # "shipper" matters most: the consignee labels are all COMPUTED on these jobs
            # and carry no document, so none of them is in `extracted` while the invoice's
            # own rows are being read - which is why this guard quietly did nothing on
            # production even though it worked on SIT, where a previous run had left the
            # computed values in the database for job_consignee to find. The invoice itself
            # says "Allison Transmission", and says it at the right moment.
            _names = [str(extracted.get(_l) or "").strip()
                      for _l in ("shipper", "ERP Consignee Name", "consignee_full_name",
                                 "CONSIGNEE NAME", "Consignee")]
            _names.append(returnable_defaults.job_consignee(db, job.id) or "")
            # Crate customers, plus any customer named in UNPRICED_LINES_NOT_PRODUCTS - see
            # returnable_defaults.drops_unpriced_lines. Nokia's Air Import invoices print a
            # "PRODUCT CONFIGURATION ITEM" header line carrying a material code and nothing
            # else; it is not goods, and on the job screen it reads "not found" in every box
            # an operator has to fill, with no CTH to pick for it.
            if returnable_defaults.drops_unpriced_lines(_names, _returnable_rules):
                _unpriced = [r for r in rows if not row_has_money(r)]
                if _unpriced:
                    rows = [r for r in rows if row_has_money(r)]
                    logger.warning(
                        "job %s, %s: dropped %d line(s) with neither a unit price nor an "
                        "amount - not goods, whatever the table calls them",
                        job.reference, tdoc.name, len(_unpriced))
            logger.warning(
                "multi-value on %s: %d row(s) from %s",
                tdoc.name, len(rows), "page images" if used_vision else "OCR text",
            )
            # Numbers in standard form, settled by quantity x unit price = amount: a European
            # invoice's '1.450' / '2,83' / '4.103,50' came back as printed in one run and
            # converted in the next (JOB-5B0B6D) - see extraction.reconcile_row_numbers.
            for _note in reconcile_row_numbers(rows):
                logger.warning("job %s, %s: numbers settled - %s", job.reference, tdoc.name, _note)
            # A quantity column printed in KPC is thousands of pieces, and the price beside it
            # is the price of a thousand. Both readings multiply out to the same amount, so
            # nothing downstream can tell them apart - only the printed unit can, and it is
            # on the page we just read. AFTER reconcile, which is what settles whether
            # '10.000' is ten or ten thousand in the first place.
            _kpc_notes = kilo_piece_rows(rows, ocr_text)
            _kpc_doc = _kpc_doc or bool(_kpc_notes)
            for _note in _kpc_notes:
                logger.warning("job %s, %s: KPC - %s", job.reference, tdoc.name, _note)
            for i, row in enumerate(rows, start=1):
                for mark in multi_marks:
                    value = row.get(mark.label_name)
                    # Idempotent on the same reasoning as the per-row custom field loop below -
                    # see its own comment. set_index isn't stamped until pairing runs, further
                    # down, so job_document_id (already fixed at this point) is the key instead.
                    fv = (
                        db.query(JobFieldValue)
                        .filter(JobFieldValue.job_id == job.id, JobFieldValue.mark_id == mark.id,
                                JobFieldValue.job_document_id == jd.id, JobFieldValue.row_index == i)
                        .first()
                    )
                    if fv is not None:
                        fv.extracted_value = value
                        fv.label_name = mark.label_name
                    else:
                        fv = JobFieldValue(
                            tenant_id=job.tenant_id,
                            job_id=job.id,
                            mark_id=mark.id,
                            template_document_id=tdoc.id,
                            job_document_id=jd.id,
                            label_name=mark.label_name,
                            # row_index stays the line number WITHIN this document, so an
                            # invoice's line 3 still lines up with its packing list's line 3.
                            # What separates invoice 2's line 3 from invoice 1's is set_index,
                            # stamped below once the documents have been paired.
                            row_index=i,
                            extracted_value=value,
                        )
                        db.add(fv)
                    written.append(fv)
            # Custom AI fields expect a single value, so give them the first row.
            for mark in multi_marks:
                first = (rows[0].get(mark.label_name) if rows else None) or ""
                if first or mark.label_name not in all_values:
                    all_values[mark.label_name] = first

        # This document's quantity / value totals in standard form, a two-way reading ('1.450')
        # settled by the sum of its own lines (JOB-5B0B6D: total_quantity '1.450' = 1450 pieces).
        _sums: dict[str, float | None] = {}
        for _lab in ("item_quantity", "product_amount"):
            try:
                _vals = [float(f.extracted_value) for f in written
                         if f.job_document_id == jd.id and f.row_index is not None
                         and f.label_name == _lab and (f.extracted_value or "").strip()]
                _sums[_lab] = sum(_vals) if _vals else None
            except ValueError:
                _sums[_lab] = None
        _single_ids = {m.id for m in single_marks}
        for f in written:
            if (f.job_document_id != jd.id or f.row_index is not None
                    or f.mark_id not in _single_ids or not (f.extracted_value or "").strip()):
                continue
            _lab = f.label_name.lower()
            if "quantity" in _lab:
                _target = _sums["item_quantity"]
            elif "value" in _lab or "amount" in _lab:
                _target = (_sums["product_amount"]
                           if any(k in _lab for k in ("product", "invoice", "total")) else None)
            else:
                continue
            _std = reconcile_total(f.extracted_value, _target,
                                   kilo_pieces=_kpc_doc and "quantity" in _lab)
            if "quantity" in _lab:
                # A packing list prints 'Total 7,275.000 KPC' and has no priced rows of its
                # own, so there is no lines' sum above to settle it - the page is the only
                # evidence there is. See extraction.kilo_piece_total.
                _std = kilo_piece_total(_std or f.extracted_value, ocr_text) or _std
            if _std is not None and _std != f.extracted_value.strip():
                logger.warning("job %s, %s: %s %r -> %s (standard form%s)", job.reference,
                               tdoc.name, f.label_name, f.extracted_value, _std,
                               ", matches the lines' sum" if _target is not None else "")
                if all_values.get(f.label_name) == f.extracted_value:
                    all_values[f.label_name] = _std
                f.extracted_value = _std

    # ---- pair each invoice with its own packing list ---------------------------------------
    # Only possible now: the pairing is made on the invoice numbers, and those had to be read
    # off the documents first. Never on upload order — see app/core/doc_sets.py.
    from app.core.doc_sets import assign_sets, describe_sets, pairing_key

    if _pf.on:
        logger.info("job %s: parallel extraction - %d of %d AI call(s) answered from the prefetch",
                    job.reference, _pf.hits, _pf.hits + _pf.misses)
    _xprog.publish(job.id, "finishing")

    # A scoped run read ONE file, so per_file only holds that file's invoice number. Every other
    # file looked unnumbered to the pairing, which then put the re-read invoice - and every
    # invoice re-read after it - into set 1: four invoices became "one" and the INVOICES sheet
    # of the Excel came out with a single row pairing one invoice's number with another's
    # value (found on SIT, MAA/SI/03725/26-27). The untouched files' readings are still in the
    # table (the delete above kept them), so they are read back exactly as recompute-doc-sets
    # does, and the pairing sees the whole job again.
    if only_job_document_id:
        for fv in (db.query(JobFieldValue)
                   .filter(JobFieldValue.job_id == job.id,
                           JobFieldValue.job_document_id.isnot(None),
                           JobFieldValue.job_document_id != only_job_document_id)
                   .all()):
            val = (fv.corrected_value or fv.extracted_value or "").strip()
            if val:
                per_file.setdefault(fv.job_document_id, {}).setdefault(fv.label_name, val)
            written.append(fv)   # re-stamped with the same pairing as the file just read

    paired_files = [
        {
            "id": d.id,
            "template_document_id": d.template_document_id,
            "file_index": d.file_index,
            "name": d.original_name or f"{tdoc.name} #{d.file_index + 1}",
            # Which slots are per-invoice and which cover the whole job - see
            # doc_sets._pair_orphans_by_source, which must never pull a Bill of Lading or an
            # Air Waybill into one invoice's set.
            "doc_type": tdoc.doc_type,
            "key": pairing_key(per_file.get(d.id, {})),
        }
        for tdoc in group.documents
        for d in docs_by_tdoc.get(tdoc.id, [])
        if d.file_path
    ]
    doc_sets = assign_sets(paired_files)
    for _lst in docs_by_tdoc.values():
        for d in _lst:
            d.set_index = doc_sets.get(d.id)
    for fv in written:
        fv.set_index = doc_sets.get(fv.job_document_id)
    for _line in describe_sets(paired_files, doc_sets):
        logger.info("job %s — %s", job.reference, _line)
    unpaired = [f["name"] for f in paired_files
                if doc_sets.get(f["id"]) is None and f.get("key")]
    if unpaired:
        # Carries an invoice number that matches nothing else on the job. Said out loud
        # rather than quietly attached to set 1.
        logger.warning("job %s — not paired with any other document: %s",
                       job.reference, ", ".join(unpaired))
    db.flush()

    # Several invoices of an exporter that gets one job per invoice (TemplateGroup.invoice_split,
    # app/core/invoice_split.py): the others leave as jobs of their own, and this one is read again
    # with the invoice it keeps - its own checks and totals, like any job. Once per job, never twice.
    if not only_job_document_id:
        from app.core.invoice_split import split_after_pairing

        _children = split_after_pairing(db, job, group, docs_by_tdoc, per_file, written, text_for_doc,
                                        is_rerun=is_rerun)
        if _children is not None:
            for _child in _children:
                _begin_extraction(db, _child)
            return run_extraction(db, job)

    # ---- one compact JSON record per file --------------------------------------------------
    # The map step's output, and what lets a field reason across twenty documents. Each file
    # was read in full on its own; a record keeps what was READ and drops the paper around it
    # — the letterhead, the addresses, the terms — so twenty records cost roughly a fifth of
    # twenty raw documents and nothing that matters is cut. Raw text stays available as
    # supporting evidence, but it is no longer what the aggregate is computed from.
    doc_records = _document_records(db, job, group)
    logger.info("job %s — %d document record(s) for the computed fields, %d chars of JSON",
                job.reference, len(doc_records),
                len(json.dumps(doc_records, ensure_ascii=False)))

    # Custom fields: hardcoded values, or AI-computed from the selected documents.
    from app.models.custom_field import CustomField

    def _cf_images(src_ids: list[str], docs_text: str) -> list | None:
        """No OCR text behind these documents: their page images, so the field reads the
        paper rather than an empty string (with or without FOLD_AI_FIELDS - a field that is
        not folded still has its own call). None when there is text: exactly as before."""
        return _custom_field_page_images(docs_by_tdoc, src_ids, docs_text)

    custom_fields = db.query(CustomField).filter(CustomField.group_id == group.id).all()
    # A field with lookup_key_label reads ANOTHER field's value on this SAME job (see
    # _resolve_target_value) - it must be computed AFTER whatever it depends on, or it reads
    # that field's value from BEFORE this run instead of the one this run is about to write.
    # "Erp Entry Name" (keyed on "Quotation Name") came back empty on a job whose Quotation
    # Name had never been computed before, purely because a plain query has no ordering
    # guarantee and this run happened to process Erp Entry Name first. Stable sort: fields
    # with no lookup_key_label keep their original relative order and go first; fields that
    # key off another field go last, after whatever they depend on has already run. A
    # composite field can name ANY other field (mark or custom field) as one of its pieces, so
    # it is held back the same way - last of all, after every other kind has already written
    # its own per-row value for this run.
    # ... and a lookup field keyed on ANOTHER lookup field goes after that one (4S Sea/Air
    # Export: ERP Exporter Branch is keyed on ERP Exporter Name, which is itself looked up from
    # the document's exporter name) - otherwise it could run first and find its key empty.
    _keyed_labels = {cf.label_name for cf in custom_fields if (getattr(cf, "lookup_key_label", None) or "").strip()}

    def _lookup_depth(cf) -> int:
        keys = [k.strip() for k in (getattr(cf, "lookup_key_label", None) or "").split(",") if k.strip()]
        if not keys:
            return 0
        return 2 if any(k in _keyed_labels for k in keys) else 1

    custom_fields = sorted(
        custom_fields,
        key=lambda cf: (
            getattr(cf, "kind", None) == "composite",
            _lookup_depth(cf),
        ),
    )

    # How many line items this job actually has, taken from the rows extraction just wrote.
    # A per-row custom field gets exactly this many slots, so the CTH the operator types for
    # line 3 lines up with line 3's description, quantity and price.
    db.flush()
    # A product line is identified by the invoice-set it was billed on AND its line number on
    # that document — (set 2, line 3), not "line 3". Counting row_index alone returned 5 for
    # three five-line invoices, so ten of the fifteen products would have had no slot created
    # for their CTH at all, and nothing would have said so.
    #
    # Anchored on product_description specifically, NOT on every row-indexed field on the job -
    # a container's own per-row fields (container_type, container_number) use this SAME
    # row_index numbering for a completely different count (how many containers, not how many
    # products). A job with 1 product but 2 containers used to union the two into "2 lines",
    # handing a PRODUCT field (Dump CTH Number, Document CTH, RITC No., ...) a phantom second
    # slot that matched no real product at all. product_description is the one label already
    # treated everywhere else in this file as "one row = one real product line" - see
    # _line_key_values, recompute_custom_field's descs, etc.
    line_keys: list[tuple[int, int]] = sorted(_product_line_keys(db, job))
    line_count = len(line_keys)
    # The customer's material master, if they have uploaded one. Loaded once for the whole job
    # rather than per line: it is the same file for every line and every field that looks
    # something up in it.
    from app.core.material_master import load_master, lookup_cth, material_from, part_candidates
    from app.core.reference_cache import lookup_reference

    def _line_values(label: str) -> dict[tuple[int, int], str]:
        return _per_line_values(db, job, label)

    standalone_mark_labels = _standalone_mark_labels(group)
    def _ai_docs_text(src_ids: list[str]) -> str:
        """The documents' text for an AI computed field: an equal share per FILE (see the note
        in the single-value branch below). One copy for every caller, so the parallel plan and
        the loop send byte-for-byte the same text."""
        def _files_in(did: str) -> int:
            return max(1, len([d for d in docs_by_tdoc.get(did, []) if d.file_path]))

        n_files = sum(_files_in(did) for did in src_ids)
        share = max(2000, RULING_TEXT_BUDGET // max(1, n_files))
        chunks = []
        for did in src_ids:
            name = next((d.name for d in group.documents if d.id == did), "DOC")
            text = text_for(did)
            allow = share * _files_in(did)
            if len(text) > allow:
                text = text[:allow] + "\n…[document truncated]"
            chunks.append(f"=== {name} ===\n{text}")
        return "\n\n".join(chunks)

    def _all_documents_text() -> str:
        """Every uploaded file's OWN text, whole and untruncated.

        For the handful of rules that read what the PAPER says rather than what extraction
        made of it - see core/erp_branch_rules.py. Reads the cache the per-document pass has
        already filled, so it costs no OCR and no model call.
        """
        return "\n".join(doc_text_cache.values())

    def _row_context() -> list[dict]:
        descs = _line_values("product_description")
        codes = _line_values("item_material_code")
        qtys = _line_values("item_quantity")
        return [
            {
                "row": i + 1,
                "part_code": codes.get(key, ""),
                "description": descs.get(key, ""),
                "quantity": qtys.get(key, ""),
            }
            for i, key in enumerate(line_keys)
        ]

    # PARALLEL_COMPUTED_WORKERS > 1: every AI computed field's call is planned here with EXACTLY
    # the arguments the loop below will use, made several at once, and the loop's identical
    # call is then answered from that (parallel_extract.Prefetch - a call that does not match
    # is simply made by the loop, as before). The AI calls depend only on the documents and
    # the extracted values, never on another computed field, so their order does not matter;
    # the loop itself - its order, lookups, composites and every write - is unchanged.
    # 1 (the default) = the loop makes every call itself, one after another, exactly as before.
    from app.core.llm import compute_custom_field as _ccf, compute_custom_field_per_row as _ccfr
    from app.core.parallel_extract import Prefetch as _CPrefetch

    _cpf = _CPrefetch(int(getattr(get_settings(), "parallel_computed_workers", 1) or 1))
    _cf_call = _cpf.wrap("cf", _ccf)
    _cf_row_call = _cpf.wrap("cf_row", _ccfr)
    if _cpf.on:
        for _pcf in custom_fields:
            try:
                _src = _pcf.source_document_ids or [d.id for d in group.documents]
                if getattr(_pcf, "per_row", False):
                    if line_count > 0 and _pcf.kind == "ai":
                        _dt = _ai_docs_text(_src)
                        _cpf.plan("cf_row", _pcf.ai_prompt or "", _dt, _row_context(),
                                  records=[r for r in doc_records if r["template_document_id"] in set(_src)],
                                  field_label=_pcf.label_name, images=_cf_images(_src, _dt))
                elif (_pcf.kind != "hardcoded" and _pcf.id not in folded_values
                      and not (_pcf.kind == "ai" and getattr(_pcf, "multi_value_from_document", False))):
                    _dt = _ai_docs_text(_src)
                    _cpf.plan("cf", _pcf.ai_prompt or "", _dt,
                              records=[r for r in doc_records if r["template_document_id"] in set(_src)],
                              field_label=_pcf.label_name, images=_cf_images(_src, _dt))
            except Exception:  # noqa: BLE001 - a field not planned is simply asked by the loop
                logger.warning("could not plan computed field %s", _pcf.label_name, exc_info=True)
        _cpf.run(on_done=lambda d, t: _xprog.publish(job.id, "finishing", d, t))

    # The crate lines' own wording comes from this customer's rules (Tenant Admin > Master
    # Data > Returnable Packaging). It has to land HERE, in the middle of this loop, for two
    # reasons: the rules are per consignee, and the field that says who the consignee is has
    # only just been computed above; and a composite field - a Combined Description built from
    # the product description - would otherwise join up the reader's "RETURNABLE PACKAGING"
    # marker instead of what the customer asked for. The sort above puts every composite last,
    # so the first one is the boundary. Composites read their pieces back out of the database
    # (_per_line_values), so writing the values is enough to be picked up.
    _rp_applied = False

    def _apply_returnable_defaults() -> int:
        """How many values the customer's crate rules filled in. 0 when none applied."""
        if not _returnable_rules:
            return 0
        who = returnable_defaults.job_consignee(db, job.id)
        # WHICH SITE of the customer. One ERP consignee can be several plants, and they do
        # not all declare crates: Allison ship them from Bangalore and not from Chennai
        # (branch ORAGADAM) under one name. Known by now - it is a computed field, which is
        # exactly why the crate READ upstream cannot narrow on it.
        where = returnable_defaults.job_branch(db, job.id)
        # Every OTHER name this job carries for the customer. apply_to_job below has always
        # tried them all; the two tests above had not, so a job filed under a name the rule
        # was not written against was renamed instead of cleared - and a renamed line cannot
        # be recognised again. See returnable_defaults.skips_crates.
        _also = returnable_defaults.consignee_candidates(db, job.id)
        if returnable_defaults.skips_crates(_returnable_rules, who, where, _also):
            gone = returnable_defaults.remove_crate_rows(db, job.id)
            logger.warning("job %s: %s at %r declares no returnable packaging - %d crate "
                           "line(s) removed", job.reference, who or "(this customer)",
                           where or "(no branch)", gone)
            return 0
        if not where and returnable_defaults.may_skip_once_branch_known(
                _returnable_rules, who, _also):
            # The branch is not known yet and this customer has a site that declares none.
            # Leave the lines carrying the reader's marker: once the rules rename them
            # ("DURABLE CONTAINERS...") is_returnable_row no longer recognises them and they
            # could never be removed. _apply_returnable_defaults_late runs at the end of every
            # extraction, by which time the ERP importer - and so the branch - is resolved.
            logger.info("job %s: crate wording held back until the branch is known",
                        job.reference)
            return 0
        filled = returnable_defaults.apply_to_job(db, job.id, _returnable_rules, who, where)
        if filled:
            logger.warning("job %s: returnable packaging - %d value(s) from the rules for %r"
                           " at %r", job.reference, filled, who or "(every customer)",
                           where or "(any branch)")
        return filled

    for cf in custom_fields:
        if not _rp_applied and getattr(cf, "kind", None) == "composite":
            _rp_applied = True
            _apply_returnable_defaults()
        if getattr(cf, "per_row", False):
            if line_count == 0:
                logger.warning(
                    "per-row field %r on job %s: no line items were found, so no slots created",
                    cf.label_name, job.id,
                )
            looked_up: dict[tuple[int, int], str] = {}
            # The product-anchored set, unless the "lookup" branch below extends it for a
            # field keyed on something other than a product (see field_keys there).
            field_keys = line_keys
            from app.core import dump_columns as _dump_columns

            if _dump_columns.is_column_lookup(cf):
                # Another column of the dump for this line's own CTH (or other key) - text as
                # written, e.g. "II296" from IGST SR NO. See app/core/dump_columns.py. Keyed fields
                # are sorted after the field they key on, so this line's CTH is already written.
                keys = _line_values(cf.lookup_key_label.strip())
                field_keys = sorted(set(line_keys) | set(keys.keys()))
                # "@pick" reads other boxes of the same line (the SQC quantity: net weight on a
                # KGS line, else the quantity) - loaded once per box, not per line.
                boxes = ({n: _line_values(n) for n in _dump_columns.pick_labels(cf)}
                         if _dump_columns.source(cf) == _dump_columns.PICK else {})
                for key in field_keys:
                    looked_up[key] = _dump_columns.answer(
                        cf, keys.get(key, ""), db=db,
                        line={n: v.get(key, "") for n, v in boxes.items()})
            elif cf.kind == "lookup":
                # Loaded per field, because two fields can ask the same sheet different
                # questions - the CTH from one column, a duty rate from another. Parsing is
                # cached on the file and the chosen columns, so this costs nothing after the
                # first job.
                #
                # Skipped entirely when skip_material_master is set: this field's own key is
                # not a product at all (a container type, say), so the master's DESCRIPTION
                # fallback below (lookup_cth trying the line's product_description as a second
                # candidate key) could exact-match some UNRELATED product in the customer's own
                # catalog and hand back THAT product's CTH as if it were this field's answer -
                # found live, where a container-type field got a real HS code back instead of a
                # blank. A field like this has nothing to look up there at all; only its own
                # reference sheet (lookup_reference, below) ever applies.
                master = {} if getattr(cf, "skip_material_master", False) else load_master(
                    group.id,
                    match_columns=getattr(cf, "lookup_match_columns", None),
                    return_column=getattr(cf, "lookup_return_column", None),
                )
                # Key off the named line field, or the line's material code, or the leading
                # token of its description - which is where these invoices put the part number.
                key_label = (getattr(cf, "lookup_key_label", None) or "").strip()
                keys = _line_values(key_label) if key_label else {}
                codes = keys or _line_values("item_material_code")
                # Second-level lookup key, PER LINE - distinct from the `codes = keys or
                # _line_values(...)` fallback above, which only kicks in when the configured
                # key (lookup_key_label, e.g. "Customer Part Code") has NO values anywhere on
                # the job. This is for the line-by-line case: that key has a real value for
                # THIS line, but it is not in the reference sheet - try the Item Material Code
                # for that same line before giving up, rather than only ever trying one key per
                # line. Skipped when the configured key already IS item_material_code, so this
                # never becomes a pointless repeat of the exact same lookup.
                secondary_codes = (
                    _line_values("item_material_code")
                    if key_label and key_label != "item_material_code" else {}
                )
                descs = _line_values("product_description")
                if key_label in standalone_mark_labels:
                    # Keyed on its own standalone mark (container_type, say) - exactly one
                    # slot per ACTUAL row of that mark (however many containers there really
                    # are), never padded out with the job's product rows too. Unioning in
                    # line_keys here (the one case below this doesn't) used to hand a
                    # container-keyed field a blank, unanswerable slot for every product that
                    # has no container of its own - nowhere on screen to type it into (it
                    # belongs on the container's own card, not any product's), yet still
                    # counted as "needs typing" and blocked the job regardless.
                    field_keys = sorted(set(keys.keys()))
                else:
                    # product_description's own rows, UNIONED with this field's own key_label's
                    # rows - not line_keys alone, and not keys.keys() alone. A field whose own
                    # key_label is sparse on some genuinely real product (the Nokia material-
                    # code gap found earlier this session) must not lose that product's slot
                    # just because ITS OWN key happened to be blank there; line_keys (now
                    # product-anchored, see above) is the safety net for that side.
                    field_keys = sorted(set(line_keys) | set(keys.keys()))
                hits = 0
                cache_hits = 0
                # Product Master switch (app/core/product_switch.py): None when this Shipment Type
                # is Off. Shadow only RECORDS what the Product Master would have answered next to
                # the dump's answer - the job still uses the dump. On: the Product Master answers
                # first (note / answer / candidates), the dump only for parts it does not know.
                from app.core.product_switch import Shadow as _PmShadow
                pm_shadow = _PmShadow.start(db, job, cf) if master else None
                for key in field_keys:
                    desc = descs.get(key, "")
                    material = material_from(codes.get(key, ""), desc)
                    # The part number first, then the description - the customer's list is
                    # keyed on both, and a line without a code still has words on it.
                    code = lookup_cth(material, master, description=desc)
                    if pm_shadow is not None:
                        code = pm_shadow.note(key, material, desc, master, code)
                    if not code and secondary_codes.get(key, "").strip():
                        # Not found under the configured key for THIS line - try the Item
                        # Material Code for the same line against the same reference sheet
                        # before falling through to the cached/AI fallbacks below. Only ever
                        # OVERRIDES a genuine non-match, never a match already found above.
                        secondary_material = material_from(secondary_codes.get(key, ""), desc)
                        if secondary_material and secondary_material != material:
                            code = (pm_shadow.answer(secondary_material, desc, master)
                                    if pm_shadow is not None
                                    else lookup_cth(secondary_material, master, description=desc))
                    if code:
                        hits += 1
                    elif material or desc:
                        # The dump has nothing for this line - but an operator may already have
                        # typed this exact material/description once before, on this job or an
                        # earlier one, and that answer was kept rather than asked for twice.
                        cached = lookup_reference(db, cf.id, [material, desc])
                        # A part number the dump lists with SEVERAL CTHs (one per description):
                        # the AI picks among just that part's rows by the line's description,
                        # and the answer is remembered on part + description like an operator's.
                        rows_of_part = (pm_shadow.candidates(material, master) if pm_shadow is not None
                                        else part_candidates(material, master))
                        if not cached and rows_of_part and desc:
                            from app.core.llm import pick_cth_for_description
                            from app.core.reference_cache import remember_reference

                            cached = pick_cth_for_description(material, desc, rows_of_part,
                                                              tenant_id=job.tenant_id)
                            if cached:
                                remember_reference(db, cf.id, [material, desc], cached)
                                logger.info("%r on job %s: part %s has %d CTH rows - AI picked %s "
                                            "for %r", cf.label_name, job.reference, material,
                                            len(rows_of_part), cached, desc[:80])
                        if not cached and desc and not rows_of_part:
                            # material ALONE, when the two-key match found nothing. A field
                            # keyed on something other than a product line (a container type,
                            # say) still gets handed whatever product happens to share its row
                            # number as "desc" - real, but meaningless to THIS field, and
                            # different on every job, so a reference row can never be stored to
                            # match it. Only tried after the two-key match has already failed,
                            # so a field where the description genuinely disambiguates (two
                            # products sharing one material code) keeps matching on both exactly
                            # as before - this never overrides a match that already exists.
                            cached = lookup_reference(db, cf.id, [material])
                        if not cached and material:
                            # The same part answered before under another wording of its
                            # description - used only when every earlier answer agrees.
                            from app.core.reference_cache import agreed_value_for_first_key

                            cached = agreed_value_for_first_key(db, cf.id, material)
                        if not cached and material and getattr(cf, "lookup_ai_fallback", False):
                            # Last resort: the reference sheet (both tiers above) has nothing
                            # for this exact text either. Rather than ask an operator to type a
                            # code that is always one of a short, fixed list anyway (a
                            # container type, say), ask an AI classifier to translate THIS
                            # field's own raw value into one of that list - see
                            # classify_container_type_code's own docstring for why this is safe
                            # (a closed answer set, never an open-ended guess). A real hit is
                            # remembered into the reference sheet, same as an operator's own
                            # correction would be, so the SAME spelling never costs a second
                            # call.
                            from app.core.llm import classify_container_type_code
                            from app.core.reference_cache import remember_reference

                            cached = classify_container_type_code(material)
                            if cached:
                                # Remembered on material ALONE (not [material, desc]) - the
                                # SAME shape the one-key fallback above matches against, since
                                # desc is a different, unrelated product on every job and would
                                # never repeat.
                                remember_reference(db, cf.id, [material], cached)
                        if cached:
                            code = cached
                            cache_hits += 1
                    looked_up[key] = code
                if pm_shadow is not None:
                    pm_shadow.finish()
                logger.info("%r on job %s: %s of %s line(s) found in the reference sheet, %s more "
                            "from previously-learned values (%s keys, returning %r)",
                            cf.label_name, job.reference, hits, line_count, cache_hits, len(master),
                            getattr(cf, "lookup_return_column", None) or "the code column")
            elif cf.kind == "ai" and line_count > 0:
                # A per-row field computed from a PROMPT rather than a lookup sheet or a fixed
                # value - e.g. a CTH actually PRINTED on a document for that specific line, as
                # opposed to one looked up from a reference sheet. Built from this job's own
                # real product lines (their part code/description/quantity, whatever this
                # job's own extraction already found), in the SAME row order, so a blank
                # answer stays that line's answer rather than silently shifting every later
                # line's value up by one row - see compute_custom_field_per_row's own
                # docstring for why that distinction matters specifically for a field like
                # this one. One batched call for the whole field, not one call per row, same
                # as every other AI-computed field here.
                from app.core.llm import compute_custom_field_per_row

                src_ids = cf.source_document_ids or [d.id for d in group.documents]
                docs_text = _ai_docs_text(src_ids)
                chosen = set(src_ids)
                records = [r for r in doc_records if r["template_document_id"] in chosen]
                row_context = _row_context()
                answers = _cf_row_call(
                    cf.ai_prompt or "", docs_text, row_context, records=records,
                    field_label=cf.label_name, images=_cf_images(src_ids, docs_text),
                )
                # zip() stops at the shorter side, so a model that returns nine answers for
                # eleven lines loses the last two WITHOUT A WORD - the rows are still written
                # (the write loop below walks field_keys, not looked_up), just silently blank,
                # which on a CTH is a line with no tariff heading and nothing anywhere saying
                # why. Said out loud instead; the blanks themselves are then the operator's to
                # fill, which is the correct outcome, but no longer an invisible one.
                if len(answers) != len(line_keys):
                    logger.warning(
                        "per-row field %r on job %s: asked for %d line(s), got %d answer(s) - "
                        "line(s) %s left blank",
                        cf.label_name, job.id, len(line_keys), len(answers),
                        [k[1] for k in line_keys[len(answers):]] or "(none)",
                    )
                for key, answer in zip(line_keys, answers):
                    looked_up[key] = answer
            elif cf.kind == "composite":
                # Pure join over data this job already has for the line - no prompt, no
                # reference sheet. Each piece is either another field's label_name (a mark
                # like item_material_code/product_description, or another custom field
                # already computed earlier this same run - see the sort above) or a fixed
                # literal value typed straight in - see _composite_piece_value, joined with
                # each piece's own separator - see _join_composite_pieces. The actual
                # pieces/separators used come from this job's own consignee if that consignee
                # has a configured format - see _effective_composite_config.
                pieces_cfg, separators_cfg = _effective_composite_config(db, job, cf)
                piece_values, _ready = _composite_piece_values(db, job, pieces_cfg, _line_values, wait=True)
                for key in line_keys:
                    pieces = [_composite_piece_value(p, piece_values, key) for p in pieces_cfg]
                    looked_up[key] = _join_composite_pieces(pieces, separators_cfg, pieces_cfg)
            for key in field_keys:
                value = looked_up.get(key) or cf.hardcoded_value or ""
                # Idempotent on purpose: the top-of-function delete means this is normally a
                # fresh insert every time, but a second run_extraction racing this one (closed
                # off at its source in _maybe_auto_extract, but defended here too - see that
                # function's own comment) could otherwise have already committed this exact
                # (field, line) row by the time this one reaches it. Refresh in place instead
                # of duplicating rather than trust that can never happen.
                existing = (
                    db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                            JobFieldValue.set_index == key[0], JobFieldValue.row_index == key[1])
                    .first()
                )
                if existing is not None:
                    existing.extracted_value = value
                    existing.label_name = cf.label_name
                else:
                    db.add(
                        JobFieldValue(
                            tenant_id=job.tenant_id,
                            job_id=job.id,
                            custom_field_id=cf.id,
                            label_name=cf.label_name,
                            extracted_value=value,
                            set_index=key[0],
                            row_index=key[1],
                        )
                    )
            # Autoflush is off on this session (see SessionLocal) - without an explicit flush
            # here, a composite field processed later in this same loop would query for this
            # field's label via _line_values and see nothing, because these adds are still only
            # pending. A composite field is the first kind that genuinely reads ANOTHER custom
            # field's value from the same run rather than just a mark's.
            db.flush()
            continue
        if cf.kind == "hardcoded":
            value = cf.hardcoded_value or ""
            # An FTWZ consignment is filed under the FTWZ branch, not the plain city one -
            # see core/erp_branch_rules.py for the two marks on the paperwork that say so.
            # Only ever one of the field's OWN options, so every other hardcoded field (and
            # every template whose ERP Branch offers no FTWZ) is untouched.
            ftwz = erp_branch_rules.branch_for(cf, _all_documents_text())
            if ftwz is not None:
                value, why = ftwz
                logger.info("job %s: ERP Branch -> %r (%s)", job.id, value, why)
        else:
            src_ids = cf.source_document_ids or [d.id for d in group.documents]
            docs_text = _ai_docs_text(src_ids)
            # Same fair share as the ruling: compute_custom_field truncates the bundle, so a
            # field sourced from several documents would let the bill of lading's 42,000
            # characters — mostly page-2 carrier boilerplate — swallow the allowance and hide
            # every other document. A field told to decide "from all the documents" must
            # actually receive all of them.
            # An equal share per FILE, not per slot. Dividing by the slot count gave the
            # Invoice slot one invoice's worth of room no matter how many invoices were in
            # it, so a field told to total three invoices could only ever see the first.
            # (built by _ai_docs_text above - one copy, shared with the per-row branch and the
            # parallel plan, so all three are guaranteed to send the same text)

            # The records for the documents this field was told to read. Complete and never
            # shortened — all_values could only ever carry the FIRST document's value per
            # label, so a field asked to total three invoices was totalling one.
            chosen = set(src_ids)
            records = [r for r in doc_records if r["template_document_id"] in chosen]

            if cf.kind == "ai" and getattr(cf, "multi_value_from_document", False):
                # Same idea as a Mark ticked "multiple values in this document" — instead of
                # one value for the whole field, the AI reads its own document(s) and returns
                # however many it actually finds there (every container number on the bill of
                # lading, one row per line on a packing list with no mark on it, etc). One
                # JobFieldValue per row, same as a multi-value mark, but numbered on its own —
                # this field was never tied to any mark's line items to begin with.
                from app.core.llm import compute_custom_field_rows

                rows = compute_custom_field_rows(cf.ai_prompt or "", docs_text, records=records,
                                                 field_label=cf.label_name,
                                                 images=_cf_images(src_ids, docs_text))
                logger.info("%r on job %s: %d row(s) read directly from its own document(s)",
                            cf.label_name, job.reference, len(rows))
                # Idempotent on the same reasoning as every other write loop in this function -
                # see the per-row custom field loop's own comment for why.
                for i, row_value in enumerate(rows, start=1):
                    existing_row = (
                        db.query(JobFieldValue)
                        .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                                JobFieldValue.row_index == i)
                        .first()
                    )
                    if existing_row is not None:
                        existing_row.extracted_value = row_value
                        existing_row.label_name = cf.label_name
                    else:
                        db.add(
                            JobFieldValue(
                                tenant_id=job.tenant_id,
                                job_id=job.id,
                                custom_field_id=cf.id,
                                label_name=cf.label_name,
                                extracted_value=row_value,
                                row_index=i,
                            )
                        )
                continue

            from app.core.llm import compute_custom_field

            if cf.id in folded_values:
                value = folded_values[cf.id]
            else:
                value = _cf_call(cf.ai_prompt or "", docs_text, records=records,
                                 field_label=cf.label_name,
                                 images=_cf_images(src_ids, docs_text))
            value = _apply_mawb_shape(db, job, cf, value, docs_text)
        value = _clamp_bl_date_not_future(cf.label_name, value)
        value = settle_day_month(cf.label_name, value, received_day(job.created_at))
        value, raw_value = _resolve_target_value(db, job.id, cf, value)
        # Idempotent on the same reasoning as every other write loop in this function - see
        # the per-row custom field loop's own comment for why.
        existing_cf_value = (
            db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                    JobFieldValue.row_index.is_(None))
            .first()
        )
        if existing_cf_value is not None:
            existing_cf_value.label_name = cf.label_name
            existing_cf_value.extracted_value = value
            existing_cf_value.target_value_raw = raw_value if getattr(cf, "is_target_value", False) else None
        else:
            db.add(
                JobFieldValue(
                    tenant_id=job.tenant_id,
                    job_id=job.id,
                    custom_field_id=cf.id,
                    label_name=cf.label_name,
                    extracted_value=value,
                    target_value_raw=raw_value if getattr(cf, "is_target_value", False) else None,
                )
            )
        # Flushed per field, not left to whatever the session's own autoflush setting
        # happens to be - a lookup_key_label field sorted to run right after the field it
        # depends on (see the sort above) still needs that field's row to actually be
        # QUERYABLE, not merely pending, the moment its own turn comes.
        db.flush()

    # The tariff unit and the box picked by it (app/core/dump_columns.py "@tariff" / "@pick")
    # once more, now that every line's CTH and packing-list values are written: two keyed fields
    # can run in either order above, and a pick read before its unit would choose blind.
    try:
        from app.core import dump_columns as _dump_columns_late

        with db.begin_nested():
            _dump_columns_late.refill_lines(
                db, job, _product_line_keys(db, job),
                only_sources={_dump_columns_late.TARIFF, _dump_columns_late.PICK})
            db.flush()
    except Exception:  # noqa: BLE001 - the SQC boxes never stop an extraction
        logger.warning("job %s: tariff unit / SQC pick not refilled", job.reference, exc_info=True)

    # Every product line now has a slot on every per-row field. Checked here, not assumed.
    #
    # The slots above are built from line_keys, read ONCE near the top of this function. Any
    # product line written after that read gets no slot at all - and a line with no CTH ROW is
    # worse than one with a blank CTH: there is no box on the screen to fill, and nothing for
    # the approval gate to refuse, so the job can be filed with no tariff heading on that line
    # and nothing anywhere saying so. Found on JOB-8BA341: eleven products on the invoice, ten
    # of them with a CTH, and the job submittable.
    #
    # Deliberately NOT an attempt to reason about every path that could add a line late. The
    # line list is simply read AGAIN, here, at the end, and anything missing is created. That
    # holds whatever the cause was - a re-read of the document, a late page, a hand-added line -
    # and it holds at eleven lines or at a thousand, because it compares the two sets rather
    # than trusting a count taken earlier.
    #
    # Created EMPTY, which is the honest state for a line nobody has answered: the gate already
    # refuses an empty mandatory CTH, so the operator is asked rather than the line going out
    # silently. One query per per-row field, on a path that has just made dozens of model calls.
    if _cpf.on:
        logger.info("job %s: parallel computed fields - %d of %d AI call(s) answered from the prefetch",
                    job.reference, _cpf.hits, _cpf.hits + _cpf.misses)
    if not _rp_applied:                 # no composite field on this template
        _apply_returnable_defaults()
    _backfill_missing_per_row_slots(db, job, custom_fields)
    # The same guarantee for standalone tables (Container Detail): every container row gets a
    # box for every container column, so a container number filtered away by the ISO 6346
    # check leaves an empty box to fill instead of no box at all. See the helper.
    _backfill_missing_standalone_cells(db, job, group)
    # "Fill only when <another field> has a value" (CustomField.requires_value_of) - now
    # that every field has its final reading, a MAWB Date with no MAWB Number is emptied.
    _enforce_requires_value_of(db, job)
    # A document with no file that may be entered by hand gets its empty boxes - before the
    # corrections are restored below, so values typed earlier come back into them.
    _ensure_manual_entry_fields(db, job, group)
    # A waybill generated from a pre-alert has no dates on it - see the helper.
    _blank_dates_on_generated_waybills(db, job)
    # HAWB / pieces / gross weight the waybill left empty come from the pre-alert mail's own
    # row for this shipment - see the helper.
    _fill_waybill_from_prealert(db, job)
    # Indian Customs Tariff (off unless the template has it on): CTH codes outside the tariff
    # are not used, empty lines get the nearest tariff code for the operator to confirm.
    # After the dump lookup above, which is unchanged. See app/core/customs_tariff_jobs.py.
    from app.core.customs_tariff_jobs import apply_to_job as _apply_customs_tariff

    db.flush()
    _apply_customs_tariff(db, job, group)
    # The tariff step can set a line's CTH (a code suggested where the dump had none - JOB-DE0EAD,
    # 24 Dec 2026: 13 lines, SQC Unit left blank): the tariff unit and SQC quantity follow it.
    from app.core import dump_columns as _dump_columns_tariff

    _dump_columns_tariff.refill_tariff_lines(db, job, _product_line_keys(db, job))

    # An invoice date that can be read two ways (10/12/2026) against the house bill's date, now
    # that both are read - before the fields below copy it. See app/core/invoice_date_by_bl.py.
    from app.core.invoice_date_by_bl import safe_apply as _dates_by_bill

    _dates_by_bill(db, job, group.mode)

    # Make sure every uploaded document's raw OCR is captured, including ones with no
    # marks of their own (a document can exist purely to be cross-checked against).
    for tdoc in group.documents:
        for jd in docs_by_tdoc.get(tdoc.id, []):
            if jd.file_path and jd.extracted_json is None:
                text_for_doc(jd)

    # Assemble the keyed-out snapshot: {document -> {label: value}}, with the computed and
    # hardcoded fields under "Custom". job_field_values stays the source of truth; this is
    # the ready-to-export view so consumers need not re-join rows.
    db.flush()
    # With several invoices on one job the snapshot keeps them APART — "Invoice (set 1)",
    # "Invoice (set 2)" — rather than folding three invoice numbers into one key where two of
    # them would be lost. A job with a single set is unchanged and still reads "Invoice".
    multi_set = len({d.set_index for lst in docs_by_tdoc.values() for d in lst
                     if d.file_path and d.set_index}) > 1
    # Container Type / ContainerTypeCode only ever apply to a Full Container Load shipment -
    # an LCL (or any other) shipment's cargo shares someone else's container, so nothing
    # about a container belongs on this customer's own paperwork at all, in the UI or in the
    # Excel export either. Read once, before the loop below might restore a PRIOR correction
    # onto either of these two fields - a job re-extracted after its own Consignment Type
    # changed must not carry forward a container value answered under the earlier type.
    #
    # Only applies when this template actually HAS a Consignment Type concept at all - most
    # templates don't, and a job with no such field is not "not FCL", it is simply a template
    # this rule has nothing to say about; blanking its container fields regardless broke an
    # unrelated job entirely (no Consignment Type mark anywhere on its template).
    shipment_type_row = (
        db.query(JobFieldValue.extracted_value)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == "Consignment Type",
                JobFieldValue.row_index.is_(None))
        .first()
    )
    has_shipment_type_field = shipment_type_row is not None
    is_fcl = has_shipment_type_field and (shipment_type_row[0] or "").strip().upper() == "FCL"
    # A template may keep them on every shipment (`keep_on_lcl`) - app/core/lcl_containers.py.
    from app.core.lcl_containers import CONTAINER_TYPE_FIELDS, keeps_on_lcl

    blank_container_type = (has_shipment_type_field and not is_fcl
                            and not keeps_on_lcl(group.excel_config))
    # A value read into a field with a dropdown becomes one of its options ("CHENNAI" ->
    # "Chennai (INMAA4)", "Korea" -> "KR") - see app/core/dropdown_snap.py. Before the summary
    # below is built, so it records what the boxes now hold.
    from app.core.dropdown_snap import snap_job

    snapped = snap_job(db, job)
    if snapped:
        db.flush()
        logger.info("job %s: %d value(s) matched to their dropdown option", job.reference, snapped)
    # A port code whose country part follows a country field (Air Export) - after the dropdown
    # match, so it rewrites the option's code. See _sync_port_country.
    if _sync_port_country(db, job, as_correction=False):
        db.flush()
    # A line field the invoice decides once for all its lines (an Excel column's `declared`: an EPCG
    # licence number at the foot of the last page = Scheme Code 43 on every line) - before default_by,
    # which follows the scheme. See app/core/declared_on_invoice.py.
    from app.core.declared_on_invoice import safe_apply as _declared
    _declared(db, job)
    # Fields an Excel column's default_by sets from another field on the line (Reward Item: N for
    # Scheme Code 99, else Y) - after the dropdown match, so it sees the matched scheme code.
    if _apply_default_by(db, job, as_correction=False):
        db.flush()
    # A field the documents left EMPTY filled from another field on the job (an Excel column's
    # `fill_from` - the RBI waiver boxes take the invoice's own number and date when no waiver
    # is printed). After default_by, so a field that rule fills is not treated as empty.
    if _apply_fill_from(db, job):
        db.flush()
    # What the pre-alert mail states in its own words (MBL no. / date, vessel / voyage) into fields the
    # documents left EMPTY - app/core/email_facts.py. Never overwrites; never stops the extraction.
    from app.core.email_facts import fill_from_mail
    if fill_from_mail(db, job):
        db.flush()
    # Fixed value skills (Master Data > Fixed value skills): "for these jobs this field is always this
    # value" - after every reading above, so the screen and Auto ERP see it. app/core/fixed_value_skills.py
    from app.core.fixed_value_skills import safe_apply_to_job as _fixed_values
    _fixed_values(db, job)
    keyouted: dict[str, dict] = {}
    for fv in sorted(
        db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all(),
        key=lambda f: (f.set_index or 0, f.label_name, f.row_index or 0),
    ):
        if old_corrections:
            restored = old_corrections.get(_correction_key(fv))
            if restored is not None:
                fv.corrected_value = restored
        if blank_container_type and fv.label_name in CONTAINER_TYPE_FIELDS:
            fv.extracted_value = ""
            fv.corrected_value = None
        if fv.custom_field_id:
            bucket = "Custom"
        else:
            tdoc = tdoc_by_id.get(fv.template_document_id)
            bucket = tdoc.name if tdoc else "Unknown"
            if multi_set and fv.set_index:
                bucket = f"{bucket} (set {fv.set_index})"
        if fv.row_index is None:
            keyouted.setdefault(bucket, {})[fv.label_name] = fv.value
        else:
            # Line-item field: an ordered list, element 0 = row 1.
            keyouted.setdefault(bucket, {}).setdefault(fv.label_name, []).append(fv.value)
    job.extracted_keyouted_data = keyouted
    job.content_checksum = _compute_content_checksum(keyouted)

    existing_dup = _find_duplicate_job(db, job)
    why = "matching content checksum"
    if existing_dup is None:
        # The same house bill (HBL / HAWB) as another job of this customer: one shipment, one
        # job - however differently the mail, subject or files came in. app/core/duplicate_hbl.py
        try:
            from app.core.duplicate_hbl import same_house_bill

            existing_dup = same_house_bill(db, job)
            why = "same house bill"
        except Exception:  # noqa: BLE001 - never lose an extraction over this check
            logger.exception("job %s: house-bill duplicate check failed", job.reference)
            existing_dup = None
    if existing_dup is None:
        # The same invoices sent once more without the rest (a follow-up mail with the signed copies
        # or certificates): not a shipment still waiting for a document. app/core/not_prealert.py
        try:
            from app.core.not_prealert import earlier_job

            existing_dup = earlier_job(db, job)
            why = "the same invoices as an earlier job, and nothing new"
        except Exception:  # noqa: BLE001 - never lose an extraction over this check
            logger.exception("job %s: follow-up mail check failed", job.reference)
            existing_dup = None
    if existing_dup is not None:
        job.duplicate_of_job_id = existing_dup.id
        job.status = "possible_duplicate"
        # Cargora's mistake, not the customer's: this job's pages are not billed (app/core/billing.py).
        from app.core.billing import set_duplicate_pages

        set_duplicate_pages(db, job.id, True)
        # Its first job is fine -> put away, out of the Jobs lists (app/core/duplicate_archive.py).
        try:
            from app.core.duplicate_archive import archive_if_first_job_fine

            archive_if_first_job_fine(db, job)
        except Exception:  # noqa: BLE001 - never lose an extraction over this
            logger.exception("job %s: archiving the duplicate failed", job.reference)
        db.commit()
        db.refresh(job)
        logger.info("job %s: flagged as a possible duplicate of %s (%s)",
                    job.reference, existing_dup.reference, why)
        return
    # Not a duplicate (any more - e.g. a re-read of a job flagged earlier): its pages are billed.
    try:
        from app.core.billing import set_duplicate_pages

        db.flush()                  # the extraction's own writes stay outside the savepoint
        with db.begin_nested():     # committed with the rest of this extraction
            set_duplicate_pages(db, job.id, False)
    except Exception:  # noqa: BLE001 - never lose an extraction over billing
        logger.exception("job %s: could not clear its duplicate billing mark", job.reference)
    # A later-made copy put on hold because this job finished first (duplicate_hbl): archived
    # the same way.
    try:
        from app.core.duplicate_archive import archive_copies_of

        archive_copies_of(db, job)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: archiving its copies failed", job.reference)

    # The importer the reader matched by itself is held to the same rule as one picked from
    # the list: an Indian importer with no GSTIN in the dump is left empty for the operator.
    # After the corrections were restored above, so a pick made earlier is checked too.
    from app.core.importer_gstin import clear_importer_without_gstin

    emptied_importer = clear_importer_without_gstin(db, job)
    if emptied_importer:
        logger.info("job %s: %s emptied after extraction - the importer has no GSTIN in the dump",
                    job.reference, emptied_importer)

    # Freight and miscellaneous charges belong on an import only when the invoice price leaves
    # them out, and the incoterm printed on the invoice is what says so. Here, at the end, for
    # the same reason as the importer rule above: the charge comes off the freight certificate
    # and the incoterm off the invoice, which are different files read at different moments.
    # See app/core/incoterm_charges.py - in particular why it cannot read the TOI field.
    from app.core.awb_charges import clear_waybill_charges
    from app.core.incoterm_charges import clear_charges_by_incoterm

    exw_terms.apply(db, job, _job_doc_dir)      # before the charges: they go by the terms
    # Air Import, template switch: the rate on an air waybill is not the freight to declare.
    clear_waybill_charges(db, job)
    clear_charges_by_incoterm(db, job)
    scan_second_read.bill_costly_reads(db, job, _costly)
    # A field that gets the customer's own next number (Template Settings > Auto number): here, past the duplicate
    # check, so a copy uses up no number. Nothing without a switched-on series. See app/core/auto_number.py.
    from app.core import auto_number

    auto_number.safe_apply(db, job)

    job.status = "extracted"
    job.extraction_finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    after_extraction(db, job)


def after_extraction(db: Session, job: Job) -> None:
    """What follows a finished read: supporting documents, the owner, the checks, Auto ERP Submission.
    On its own because a restart can fall between the read being saved and this - the job then sat in
    Ready for Review and nothing sent it (JOB-E2B7ED, 28 Dec 2026, a deploy in the same second).
    app/core/restart_resume.py calls it again for such a job."""
    # A line the document itself put on a scheme that calls for a supporting document (Scheme
    # Code 03 -> the DEEC declaration) gets it read from Unclassified now - before Auto ERP
    # Submission, so an auto-submitted job carries it too. See app/core/reference_document.py.
    try:
        from app.core.reference_document import run_for_job as _ref_docs

        _ref = _ref_docs(db, job)
        if _ref.get("filled"):
            db.refresh(job)
    except Exception:  # noqa: BLE001 - can never fail the extraction itself
        logger.exception("job %s: reading reference documents failed", job.reference)
        db.rollback()

    # An unowned job (auto-forwarded pre-alert) gets its operator by the owner rules - client,
    # branch, shipment type (app/core/job_owner.py). Never stops the extraction.
    from app.core.job_owner import safe_assign

    safe_assign(db, job)

    # An invoice number its packing list almost says: the page is read again, larger, before
    # anything is sent (app/core/invoice_number_check.py). Never stops a job.
    from app.core.invoice_number_check import safe_check as _check_invoice_numbers

    if _check_invoice_numbers(db, job):
        db.commit()
        db.refresh(job)

    # Product lines in kilograms without a weight, on an invoice that prints only its total: the
    # packing list's rows added up (app/core/line_net_weight.py). Never stops a job.
    from app.core.line_net_weight import safe_fill as _fill_line_weights

    if _fill_line_weights(db, job):
        db.commit()
        db.refresh(job)

    # Auto ERP Submission (off unless the tenant/template has it on): straight to the ERP,
    # no review in Cargora. Can never fail the extraction itself.
    from app.core.auto_erp import safe_maybe_auto_submit

    safe_maybe_auto_submit(db, job)
    _suggest_importer_for_review(db, job)
    _apply_returnable_defaults_late(db, job)
    # A mail-made job without its invoice / waybill / packing list is not kept under Missing
    # Documents, for the customers that asked (app/core/missing_docs_archive.py). Last, so a job
    # Auto ERP sent is never touched.
    from app.core.missing_docs_archive import safe_archive_if_incomplete

    safe_archive_if_incomplete(db, job)


def _apply_returnable_defaults_late(db: Session, job: Job) -> None:
    """Fill the crate lines from the customer's rules, once the ERP importer name exists.

    The rules are written against the ERP's own spelling ("ALLISON TRANSMISSION INDIA PVT
    LTD"). While the documents are being read the job knows only the document's ("ALLISON
    TRANSMISSION INDIA (EOU)"), which is neither the same string nor close enough for
    consignee_match_key - that folds punctuation and company forms, not a unit name. So the
    pass during extraction has nothing to match on, and the crate lines keep the reader's
    marker: 46 of them on the SIT job, each with its material and quantity and none of its
    wording.

    _suggest_importer_for_review, which runs immediately before this, is what resolves the ERP
    name - which is why this is here and not with the earlier pass.

    The composites were joined before this, so a Combined Description on a crate line still
    reads the marker; it is rebuilt right after, by the same function the party-format screen
    uses for exactly this. Never raises: crate wording improves a job, it never fails one.
    """
    try:
        rules = returnable_defaults.load_rules(db, job.group_id)
        if not rules:
            return
        who = returnable_defaults.job_consignee(db, job.id)
        # The branch is surest HERE - the ERP importer has just been resolved, so a site that
        # declares no crates is caught even when the earlier pass ran before the branch was
        # known. Removing them twice is harmless: the second time there is nothing left.
        where = returnable_defaults.job_branch(db, job.id)
        if returnable_defaults.skips_crates(
                rules, who, where, returnable_defaults.consignee_candidates(db, job.id)):
            gone = returnable_defaults.remove_crate_rows(db, job.id)
            if gone:
                rebuild_party_composites(db, job)
                db.commit()
                logger.warning("job %s: %s at %r declares no returnable packaging - %d crate "
                               "line(s) removed", job.reference, who or "(this customer)",
                               where or "(no branch)", gone)
            return
        filled = returnable_defaults.apply_to_job(db, job.id, rules, who, where)
        if not filled:
            return
        rebuilt = rebuild_party_composites(db, job)
        db.commit()
        logger.warning("job %s: returnable packaging - %d value(s) from the rules for %r, "
                       "%d composite(s) rebuilt", job.reference, filled,
                       who or "(every customer)", rebuilt)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: could not apply the returnable rules after the importer "
                         "was resolved", job.reference)
        db.rollback()


def _refill_auto_erp_picks(db: Session, job: Job) -> None:
    """A re-read of a job Auto ERP has already sent: its picks come back.

    Auto ERP writes what it picked (ERP Consignee Name, that importer's branch, the quotation) as
    the fields' READINGS, not as corrections (auto_erp.fill_operator_defaults), so a re-read
    empties them and nothing picks them again - Auto ERP never runs twice and the importer
    suggestion is skipped for its jobs. With no importer the Combined Description cannot take its
    saved format. MAA/AI/38302 (2026-12-16): sent to the ERP at 19:54 with the Flextronics format
    on all 93 lines, re-read at 20:08, after which the importer, its branch and every line were
    bare. Same picker, same way as the first time, and only fields left EMPTY: a person's choice
    and a real reading stay. Can never fail the extraction."""
    from app.core.auto_erp import fill_operator_defaults, ready_script

    try:
        branch = None
        script = ready_script(db, job)
        branch_field = (getattr(script, "branch_field", None) or "").strip()
        if branch_field:
            values, _rows = entry_values_and_rows(db, job)
            branch = str(values.get(branch_field) or "").strip() or None
        filled = fill_operator_defaults(db, job, branch)
        if filled:
            db.commit()
            logger.info("job %s: re-read of an Auto ERP job - picked again: %s",
                        job.reference, "; ".join(filled))
    except Exception:  # noqa: BLE001 - can never fail the extraction itself
        logger.exception("job %s: picking the Auto ERP values again failed", job.reference)
        db.rollback()


def _suggest_importer_for_review(db: Session, job: Job) -> None:
    """A job left for manual review gets the ERP importer, its branch and the branch address
    suggested from the documents (app/core/importer_suggest.py). Not for a job Auto ERP has
    just sent - that run picks its own values.

    The Combined Description is rebuilt with the importer's saved format either way. A re-read
    puts the importer an earlier pick filled back only AFTER the composites were joined (the
    corrections are restored at the end of run_extraction), so they come out in the template's
    own format. MAA/AI/37515 (2026-12-10): Auto ERP had sent it in the morning, it was re-read,
    nothing rebuilt it because of the Auto ERP skip, and Final Submit sent the ERP the bare
    invoice descriptions on all 25 lines instead of the Flextronics format. Nothing changes
    when the lines already hold the importer's format (Auto ERP rebuilds before it sends)."""
    db.refresh(job)
    if job.status != "extracted":
        return
    if not job.auto_erp_submitted:
        from app.core.importer_suggest import safe_suggest_importer

        safe_suggest_importer(db, job)
    else:
        _refill_auto_erp_picks(db, job)
    # The importer is filled now (suggested just above, or kept from before a re-read): the
    # Combined Description takes ITS saved format.
    try:
        if rebuild_party_composites(db, job):
            db.commit()
    except Exception:  # noqa: BLE001 - can never fail the extraction itself
        logger.exception("job %s: rebuilding the Combined Description failed", job.reference)
        db.rollback()


@router.post("/jobs/{job_id}/extract", response_model=JobDetailOut)
def extract_job(
    job_id: str,
    # Re-read ONE document instead of the whole job - the Extract button on a single document's
    # own card. Absent (the plain Re-run button) means every document, the original behaviour.
    job_document_id: str | None = None,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, SUPPORT)),
) -> JobDetailOut:
    """Manual Extract / Re-run extraction. Backgrounded the same way the auto-trigger is, so
    pressing it does not sit the operator's browser on OCR + model calls — the response comes
    back at once with status "extracting", and the screen polls until it settles."""
    job = _load_job(db, job_id, scope, user)
    # Already entered into the ERP: never read again (it would go back to review as if it were
    # not entered - prod MAA/AI/38302, 38273, 16 Dec 2026). app/core/duplicate_hbl.py
    from app.core.duplicate_hbl import reread_block_reason as _reread_block
    _blocked = _reread_block(db, job)
    if _blocked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_blocked)
    if is_extraction_paused(db, tenant_id=job.tenant_id):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Extraction is currently paused by an administrator.")
    # Only on a job's FIRST pass (still "draft") - the automatic trigger (_maybe_auto_extract)
    # already refuses to start until every mandatory slot is filled, but this manual button had
    # no such check at all, so a job could be pushed straight into "extracted" with a required
    # document still missing - never showing "Pending Documents" (see _outer_status's own
    # "Document Capture" branch), with that document's fields just sitting empty forever. A
    # job already past its first pass keeps the old, deliberately unchecked re-run behaviour -
    # an operator re-running with one document still absent on purpose (permanently
    # unavailable, say) must still be able to.
    if job.status == "draft":
        group = db.get(TemplateGroup, job.group_id)
        required = {td.id: td.name for td in (group.documents if group else []) if td.is_required}
        filled_ids = {d.template_document_id for d in job.documents if d.file_path}
        missing = [name for tid, name in required.items() if tid not in filled_ids]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Upload every required document before running extraction - still "
                       "waiting on: " + ", ".join(missing),
            )
    if job.status == "extracting":
        # Without this, a manual Re-run click landing while the auto-trigger's own background
        # run_extraction was still in flight started a SECOND, fully concurrent run - both
        # independently doing their own idempotent check-then-write per field, neither aware
        # of the other. Found live: a Bill of Lading's Gross Wt and package_count each ended
        # up with two JobFieldValue rows for the same single-value mark, the stale one never
        # cleaned up. See the identical guard + its own comment in upload_job_document and
        # smart_upload (same file) for the first, narrower instance of this same race.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job's documents are already being read right now — wait for that to finish before running it again.",
        )
    if job_document_id is not None:
        owned = (
            db.query(JobDocument)
            .filter(JobDocument.id == job_document_id, JobDocument.job_id == job.id)
            .first()
        )
        if owned is None or not owned.file_path:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="That document is not on this job any more.",
            )
    # A job already past its first pass (anything but "draft") means this press is a genuine
    # "Re-run extraction", not the job's own first Extract - billed accordingly, see
    # run_extraction's own docstring. Read before _begin_extraction flips status to
    # "extracting" below.
    is_rerun = job.status != "draft"
    # Production Support may extract / re-run extraction exactly as the job's operator may
    # (Senthil, 2026-12-25: "support should do all an operator does") - a whole job or one
    # document, first run or re-run. Each press is written in the job's history with its name.
    if user.role == SUPPORT:
        from app.models.support_activity import SupportActivity

        what = "Extraction retried" if not is_rerun else (
            "One document re-read" if job_document_id is not None else "Extraction re-run")
        db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                        stage="Data Validation",
                        note=f"{what} by Production Support - {user.full_name or user.email}"))
        db.add(SupportActivity(kind="retry_extraction", tenant_id=job.tenant_id, job_id=job.id, user_id=user.id,
                               text=f"{job.reference} - {what.lower()}"))
    _begin_extraction(db, job, only_job_document_id=job_document_id, is_rerun=is_rerun)
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/allow-same-shipment", response_model=JobDetailOut)
def allow_same_shipment(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(TENANT_ADMIN, SUPER_ADMIN, ADMIN)),
) -> JobDetailOut:
    """A Tenant Admin confirms this job really is a separate shipment although another job of the
    customer already in the ERP has the same house bill - the last gate before the ERP
    (app/core/duplicate_hbl.same_shipment_in_erp) then lets it through. Only an admin: an
    operator pressing "not a duplicate" is exactly the slip this gate is there to catch."""
    from app.core.duplicate_hbl import allow_same_house_bill

    job = _load_job(db, job_id, scope, user)
    allow_same_house_bill(job)
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status,
                    note=f"{user.full_name or user.email} allowed this job into the ERP although "
                         "another job with the same house bill is already there"))
    db.commit()
    db.refresh(job)
    return _build_detail(db, job)


@router.post("/jobs/{job_id}/duplicate-decision", response_model=JobDetailOut)
def resolve_duplicate(
    job_id: str,
    payload: DuplicateDecision,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN)),
) -> JobDetailOut:
    """The operator looked at a job flagged "possible_duplicate" (its extracted data matched
    an existing job's, see _compute_content_checksum) and decided it is genuinely a separate
    shipment - let it proceed exactly as if it had never been flagged. `duplicate_of_job_id`
    is kept as the audit trail of what it was flagged against.

    "Delete" is not handled here - the popup's Delete button calls the existing
    DELETE /jobs/{job_id}, the same one used everywhere else a job is removed. "Hold" needs no
    call at all: the job simply stays "possible_duplicate" until someone decides.
    """
    job = _load_job(db, job_id, scope, user)
    if job.status != "possible_duplicate":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job is not flagged as a possible duplicate.")
    if payload.decision != "approve":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail='Only "approve" is handled here — see Delete/Hold above.')
    job.status = "extracted"
    job.archived_at = None          # a separate shipment is never kept in the duplicates archive
    job.archived_note = None
    # A separate shipment after all: its pages are billed like any other job's.
    from app.core.billing import set_duplicate_pages

    set_duplicate_pages(db, job.id, False)
    db.commit()
    db.refresh(job)
    # A person has just said it is a separate shipment - with Auto ERP Submission on, it now
    # goes to the ERP like any other job of its template.
    from app.core.auto_erp import safe_maybe_auto_submit

    safe_maybe_auto_submit(db, job)
    _suggest_importer_for_review(db, job)
    _apply_returnable_defaults_late(db, job)
    db.refresh(job)
    return _build_detail(db, job)


def _line_key_values(db: Session, job_id: str, set_index: int | None, row_index: int | None,
                      key_label: str | None = None) -> tuple[str, str]:
    """The (material, description) pair for one line item - the same two values a kind="lookup"
    custom field is matched against at extraction time (see run_extraction above), so a
    correction can be learned against the identical key a future job's extraction will look it
    up with."""
    from app.core.material_master import material_from

    if row_index is None:
        return "", ""
    labels = {"product_description", "item_material_code"}
    if key_label:
        labels.add(key_label)
    rows = db.query(JobFieldValue.label_name, JobFieldValue.corrected_value,
                     JobFieldValue.extracted_value).filter(
        JobFieldValue.job_id == job_id,
        JobFieldValue.set_index == (set_index or 1),
        JobFieldValue.row_index == row_index,
        JobFieldValue.label_name.in_(labels),
    ).all()
    values = {label: (corrected or extracted or "").strip() for label, corrected, extracted in rows}
    desc = values.get("product_description", "")
    code = (values.get(key_label, "") if key_label else "") or values.get("item_material_code", "")
    return material_from(code, desc), desc


def _remember_safely(db: Session, **kwargs) -> None:
    """remember_reference, but never at the cost of the operator's own save.

    Remembering is a convenience for the NEXT job; the value just typed or ticked is the work
    itself. They used to share one transaction, so anything the reference table refused - a
    319-character product description against its 255-character key column, found live on
    JOB-E66A9F - rolled back the operator's CTH too: "could not save" when typed, a tick that
    never stuck when picked. Run in a savepoint instead: if remembering fails, only the
    remembering is undone, logged, and the save goes through.
    """
    from app.core.reference_cache import remember_reference

    # Flush the operator's own change OUTSIDE the savepoint first - otherwise a rollback of the
    # savepoint would take that pending write down with it.
    db.flush()
    try:
        with db.begin_nested():
            remember_reference(db, **kwargs)
            db.flush()
    except Exception:  # noqa: BLE001 - a failed remember must never fail the save
        logger.exception("reference learning skipped for %s", kwargs.get("custom_field_id") or kwargs.get("mark_id"))


def _job_level_value(db: Session, job_id: str, label: str) -> str:
    """This job's current job-level value for `label` (corrected over extracted), "" if none.
    A label on several documents (Invoice No on the Invoice and the Packing List) counts as
    filled when ANY of them carries a value."""
    for fv in (db.query(JobFieldValue)
               .filter(JobFieldValue.job_id == job_id, JobFieldValue.label_name == label,
                       JobFieldValue.row_index.is_(None)).all()):
        v = (fv.corrected_value if fv.corrected_value is not None else fv.extracted_value) or ""
        if v.strip():
            return v.strip()
    return ""


# "NO MAWB": the MAWB Number field says, in words, that the page has no master waybill. It is
# shown and sent to the ERP as it is, but for "fill only when <field> has a value" it counts as
# EMPTY - otherwise the house waybill's date lands in MAWB Date. Only fields with
# requires_value_of set are affected (today: MAWB Date on Air import (November 5)).
_SAYS_NONE = re.compile(r"^\s*NO\s+M?AWB\s*$", re.I)


def _has_required_value(db: Session, job_id: str, label: str) -> bool:
    v = _job_level_value(db, job_id, label)
    return bool(v) and not _SAYS_NONE.match(v)


# A master air waybill number: the airline's 3-digit prefix, then 8 digits - written
# "232-71281011", "232 71281011", "198 HAN 00111646" (departure airport between), or split by the
# OCR over lines ("176 PER" ... "69375110").
_MAWB_ONE_LINE = re.compile(
    r"(?<![\w-])(\d{3})(?:[ \t]*-[ \t]*|[ \t]+(?:[A-Z]{3}[ \t]+)?|)(\d{4})[ \t]?(\d{4})(?![\w-])")
_MAWB_SPLIT = re.compile(r"(?m)^[ \t]*(\d{3})[ \t]+[A-Z]{3}[ \t]*\n(?:[ \t]*\n)*[ \t]*(\d{8})[ \t]*$")
_NOT_A_MAWB = re.compile(r"(phone|tel|fax|mob|contact|account)\W", re.I)


def _mawb_number_from_page(page_text: str, ai_value: str, hawb: str) -> str:
    """MAWB Number as 11 digits, read off the air waybill text by its fixed shape.

    The AI alone was unreliable on these pages: it answered NO MAWB for a number the page
    labels "MAWB Number" (232-19669366), dropped the airline prefix from "176 PER 69375110",
    and returned the house number (9883236823, 41L0155474 -> 410155474). The shape is fixed,
    so the page is searched for it; the first one found (the top of the page) wins, never the
    house number and never one next to a phone/account label. With none on the page, the AI's
    answer stands only if it is itself 11 digits - otherwise NO MAWB.
    """
    text = page_text or ""
    hawb_digits = re.sub(r"\D", "", hawb or "")
    found: list[tuple[int, str]] = []
    for m in _MAWB_ONE_LINE.finditer(text):
        if _NOT_A_MAWB.search(text[max(0, m.start() - 25):m.start()]):
            continue
        found.append((m.start(), "".join(m.groups())))
    for m in _MAWB_SPLIT.finditer(text):
        found.append((m.start(), m.group(1) + m.group(2)))
    for _, num in sorted(found):
        if num != hawb_digits:
            return num
    ai_digits = re.sub(r"\D", "", ai_value or "")
    if len(ai_digits) == 11 and ai_digits != hawb_digits and not _SAYS_NONE.match(ai_value or ""):
        return ai_digits
    return "NO MAWB"


def _apply_mawb_shape(db: Session, job: Job, cf, value: str, page_text: str) -> str:
    """Only for a "MAWB Number" field another field depends on (Air import November 5's MAWB
    Date requires it) - every other field and template is untouched."""
    from app.models.custom_field import CustomField as _CFm

    if (cf.label_name or "").strip().upper() != "MAWB NUMBER":
        return value
    if db.query(_CFm).filter(_CFm.group_id == job.group_id,
                             _CFm.requires_value_of == cf.label_name).first() is None:
        return value
    new = _mawb_number_from_page(page_text, value or "", _job_level_value(db, job.id, "HBL No"))
    if new != (value or ""):
        logger.info("job %s: MAWB Number %r -> %r (read off the air waybill by its shape)",
                    job.reference, value, new)
    return new


def _enforce_requires_value_of(db: Session, job: Job, only_required_label: str | None = None) -> list[str]:
    """Blank every job-level custom field whose requires_value_of field is empty on this job.

    CustomField.requires_value_of - "fill only when <another field> has a value". MAWB Date
    requires MAWB Number: a plain House Air Waybill has no master waybill and so no master
    date, and the two are read off the document separately, so a date could come back on a
    page with no master number at all - the house date, in the wrong box. Run after
    extraction, after a recompute, and when an operator saves the required field (pass its
    label as only_required_label to look at just the fields depending on it). Does not commit.
    Returns the labels it blanked.
    """
    from app.models.custom_field import CustomField

    q = db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                     CustomField.requires_value_of.isnot(None),
                                     CustomField.per_row.is_(False))
    if only_required_label is not None:
        q = q.filter(CustomField.requires_value_of == only_required_label)
    blanked: list[str] = []
    db.flush()
    for cf in q.all():
        required = (cf.requires_value_of or "").strip()
        if not required or _has_required_value(db, job.id, required):
            continue
        for fv in (db.query(JobFieldValue)
                   .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                           JobFieldValue.row_index.is_(None)).all()):
            if (fv.extracted_value or "").strip() or (fv.corrected_value or "").strip():
                fv.extracted_value = ""
                fv.corrected_value = None
                blanked.append(cf.label_name)
    if blanked:
        logger.info("job %s: %s left empty - the field(s) they require are empty", job.id, blanked)
    return blanked


def _blank_dates_on_generated_waybills(db: Session, job: Job) -> list[str]:
    """A waybill the app generated from a pre-alert has NO date on it - so a date field that reads
    only that waybill is left empty, whatever the model answered. Returns the labels it emptied.

    The model is asked for "the date printed next to the MAWB number", there is none, and it
    does not always say so: on the first real mail it gave the ETA (while the ETA was still
    printed), and once that was gone it built '22-HAN-2023' out of the file number 22H0523041
    and the origin HAN (JOB-60D883). The page is ours and we know what is on it, so this is
    decided here rather than left to the model's restraint.

    Which fields: job-level AI fields shown as a date (date_picker) whose ONLY source document
    is the generated waybill - MAWB Date and HBL Date on November 5. A date field that also
    reads another document keeps its reading. Runs before corrections are restored, so a date
    an operator typed comes back. Does not commit.
    """
    from app.core.prealert_shipments import is_generated_awb
    from app.models.custom_field import CustomField

    generated = {
        jd.template_document_id
        for jd in db.query(JobDocument).filter(JobDocument.job_id == job.id,
                                               JobDocument.file_path.isnot(None)).all()
        if is_generated_awb(jd.file_path)
    }
    if not generated:
        return []
    emptied: list[str] = []
    db.flush()
    for cf in (db.query(CustomField)
               .filter(CustomField.group_id == job.group_id, CustomField.kind == "ai",
                       CustomField.per_row.is_(False), CustomField.date_picker.is_(True)).all()):
        sources = [s for s in (cf.source_document_ids or []) if s]
        if not sources or not set(sources) <= generated:
            continue
        for fv in (db.query(JobFieldValue)
                   .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                           JobFieldValue.row_index.is_(None)).all()):
            if (fv.extracted_value or "").strip():
                fv.extracted_value = ""
                emptied.append(cf.label_name)
    if emptied:
        logger.info("job %s: %s left empty - its only source is a waybill generated from the "
                    "pre-alert, which carries no dates", job.id, emptied)
    return emptied


# Which waybill box each kept pre-alert value fills - labels compared in lower case, letters and
# digits only ("HBL No" -> "hblno").
_PREALERT_FILL_LABELS = {
    "hawb": {"hblno", "hblnumber", "hawb", "hawbno", "hawbnumber", "houseawbno", "housebillno"},
    "pieces": {"packagecount", "noofpackages", "noofpkgs", "pieces", "pcs", "totalpackages"},
    "gross_weight": {"grosswt", "grossweight"},
}
_PREALERT_WEIGHT_UNIT_LABELS = {"grossweightunit", "grosswtunit"}


def _fill_waybill_from_prealert(db: Session, job: Job) -> list[str]:
    """Fill the HAWB, pieces and gross weight the job's waybill left EMPTY from the pre-alert
    mail's own row for this shipment (kept by email_puller._remember_prealert_shipment in
    Job.attachment_notes["prealert_shipment"]). Returns the labels it filled.

    The rule "BL details in the mail become a document" generates a waybill only when none is
    attached. When the carrier's own copy IS attached, the mail's table used to go unused, and
    whatever that copy did not give stayed empty: on the MASIMO pre-alert (28 Nov 2026) four
    FedEx label copies arrived and the HAWB came out empty on three jobs (JOB-FBC2F0,
    JOB-FCEEFC, JOB-ACBCD1), pieces and weight on two, though the mail named all of them.

    Only an empty box (nothing but blanks or punctuation) is filled - a value read off the
    waybill always stays, and so does an operator's correction (restored after this runs). When
    the weight is filled with a plain number, an empty gross-weight unit becomes KGS, as on a
    waybill generated from the pre-alert. Does not commit.
    """
    notes = job.attachment_notes if isinstance(job.attachment_notes, dict) else {}
    shipment = notes.get("prealert_shipment")
    if not isinstance(shipment, dict) or not shipment:
        return []
    waybill_tdoc_ids = {
        tid for (tid,) in db.query(TemplateDocument.id)
        .filter(TemplateDocument.group_id == job.group_id, TemplateDocument.doc_type == "BL").all()
    }
    if not waybill_tdoc_ids:
        return []
    waybill_jd_ids = {
        jid for (jid,) in db.query(JobDocument.id)
        .filter(JobDocument.job_id == job.id, JobDocument.file_path.isnot(None),
                JobDocument.template_document_id.in_(waybill_tdoc_ids)).all()
    }
    if not waybill_jd_ids:
        return []

    def key(label: str | None) -> str:
        return re.sub(r"[^a-z0-9]", "", (label or "").lower())

    def empty(value: str | None) -> bool:
        return not re.search(r"[A-Za-z0-9]", value or "")

    db.flush()
    boxes = (db.query(JobFieldValue)
             .filter(JobFieldValue.job_id == job.id, JobFieldValue.mark_id.isnot(None),
                     JobFieldValue.row_index.is_(None),
                     JobFieldValue.job_document_id.in_(waybill_jd_ids)).all())
    filled: list[str] = []
    weight_filled = False
    for field, labels in _PREALERT_FILL_LABELS.items():
        value = str(shipment.get(field) or "").strip()
        if empty(value):
            continue
        for fv in boxes:
            if key(fv.label_name) in labels and empty(fv.extracted_value):
                fv.extracted_value = value
                filled.append(fv.label_name)
                if field == "gross_weight" and re.fullmatch(r"[\d.,]+", value):
                    weight_filled = True
    if weight_filled:
        for fv in boxes:
            if key(fv.label_name) in _PREALERT_WEIGHT_UNIT_LABELS and empty(fv.extracted_value):
                fv.extracted_value = "KGS"
                filled.append(fv.label_name)
    if filled:
        logger.info("job %s: %s filled from the pre-alert mail's row for HAWB %s - the waybill "
                    "left them empty", job.id, filled, shipment.get("hawb"))
    return filled


def _apply_correction(db: Session, fv: JobFieldValue, value: str) -> None:
    """Write ONE corrected value, and everything that has to happen alongside it.

    Pulled out of correct_field_value so carrying a value across every product line can do
    exactly what saving one line does - the same un-approval of a document whose mandatory
    field just went blank, and the same reference learning that remembers a hand-filled code
    for next time. A bulk path that reimplemented any of that would drift from this one the
    first time either changed.

    Deliberately does NOT commit. The single-field endpoint commits once for its one value;
    the bulk endpoint commits ONCE for every line it touched, which is the whole point -
    carrying a CTH across a 144-line invoice becomes one transaction instead of 144.
    """
    value = (value or "").strip()
    fv.corrected_value = value
    # A mandatory mark cleared back to blank on a document already marked Approved must not
    # leave that badge standing - found live: an operator cleared Vessel Name (and others) on
    # an already-approved Bill of Lading, and it stayed "✓ Approved" with a mandatory field now
    # missing, since nothing here had ever touched approval state at all - only a fresh
    # extraction (_begin_extraction) ever reset it. Un-approving sends the operator back
    # through Submit for Approval, which the frontend's own check then correctly refuses and
    # highlights. Scoped to marks (job_document_id is always set for one) - a job-level custom
    # field with no document of its own going blank is already caught live by the stage gate's
    # own manualPending check, not a one-time approval flag.
    if fv.mark_id and fv.job_document_id and not fv.corrected_value:
        mark = db.get(FieldMark, fv.mark_id)
        if mark is not None and mark.ask_operator_required:
            owner_jd = db.get(JobDocument, fv.job_document_id)
            if owner_jd is not None and (owner_jd.approved or owner_jd.gk2_approved):
                owner_jd.approved = False
                owner_jd.gk2_approved = False
    # A kind="lookup" field the master had nothing for, now filled in by hand: remember it, so
    # the same material/description on a later line - this job or any other - is filled in
    # automatically instead of asked for again. Never for a value the master DID already find:
    # that would let a one-off manual override of a correct dump answer poison every future line
    # that legitimately matches the dump.
    if fv.custom_field_id and not (fv.extracted_value or "").strip():
        from app.models.custom_field import CustomField

        cf = db.get(CustomField, fv.custom_field_id)
        if cf is not None and cf.kind == "lookup":
            material, desc = _line_key_values(
                db, fv.job_id, fv.set_index, fv.row_index, key_label=cf.lookup_key_label)
            _remember_safely(db, custom_field_id=cf.id, match_values=[material, desc],
                             resolved_value=value)
        elif cf is not None and cf.ask_operator and cf.label_name != "insurance_percentage":
            # A plain ask_operator field with no extraction of its own (e.g. "Erp Entry Name",
            # purely operator-typed) has nothing else to key on - what was just typed is both
            # the key and the answer, self-keyed. Lets the frontend offer it back as a dropdown
            # next time (see COMBOBOX_REFERENCE_FIELD_LABELS) with no extra opt-in flag needed -
            # any ask_operator field with nothing extracted already qualifies for free.
            #
            # Insurance Rate (%) is deliberately excluded here: its reference sheet (Consignee
            # -> rate, see suggest_custom_field_value) is a FIXED lookup, never self-learning.
            # An operator picking a different customer's rate for one odd job - or typing an
            # outlier - must never rewrite what every FUTURE job for that same customer gets
            # suggested; only the one job's own saved value changes.
            _remember_safely(db, custom_field_id=cf.id, match_values=[value],
                             resolved_value=value, fuzzy=cf.fuzzy_match)
    # is_target_value (mark or custom field): the reference table had nothing for what this
    # field actually extracted (target_value_raw), now filled in by hand - remember it against
    # THAT raw value, so the same raw extraction is resolved automatically next time instead of
    # coming back empty again. Never when a match WAS already found (extracted_value is
    # non-blank): that would let a one-off manual override poison every future match. A plain
    # "if", not "elif" off the kind="lookup" branch above - that branch's own OUTER condition
    # (any custom field with a blank extraction) is a superset of this one and would always
    # win first, silently skipping this remember for every target-value CUSTOM field (a mark
    # has no custom_field_id at all, so it was the only case this ever actually ran for).
    if fv.target_value_raw and not (fv.extracted_value or "").strip():
        fuzzy = False
        if fv.custom_field_id:
            from app.models.custom_field import CustomField as _CF
            owner_cf = db.get(_CF, fv.custom_field_id)
            fuzzy = bool(owner_cf and owner_cf.fuzzy_match)
        elif fv.mark_id:
            mark = db.get(FieldMark, fv.mark_id)
            fuzzy = bool(mark and mark.fuzzy_match)
        # "||"-joined when _resolve_target_value was keyed off more than one other job-level
        # field (see its own comment) - split back into the same ordered keys. A single key
        # (no "||" present) round-trips as the one-element list it always was.
        _remember_safely(
            db, custom_field_id=fv.custom_field_id, mark_id=fv.mark_id,
            match_values=(fv.target_value_raw or "").split("||"), resolved_value=value,
            fuzzy=fuzzy,
        )


def _synced_partner_ids(db: Session, cf) -> list[str]:
    """The fields `cf` feeds. One way only - a diode, as asked for directly.

    The candidate boxes feed the answer box and nothing feeds back:

        Dump CTH Number ---> CTH          a tick, or an edit, flows down
        Document CTH    ---> CTH
        CTH             -/-> either       what is typed in the big box stays there

    A brief attempt at making this two-way was wrong, and the reason it looked necessary is
    worth writing down: the entry sheet's CTH column currently reads "Dump CTH Number", so the
    answer had to be forced back into that field for the export to see it. That is a mapping
    problem, not a data-model one. The two small boxes are EVIDENCE - the customer's master
    sheet on one side, what the supplier printed on the other - and evidence that rewrites
    itself to match the answer is no longer evidence.

    Never across paired_custom_field_id either, for the same reason.
    """
    return [sid for sid in (cf.sync_field_ids or []) if sid != cf.id]


def _carry_to_synced_partners(db: Session, fv: JobFieldValue, value: str) -> None:
    """Write `value` into this line's other boxes that hold the same answer.

    Same line only - (set_index, row_index), not row_index alone, because with three invoices
    on one job "line 1" is three different products. Does not commit; the caller does.
    """
    if not fv.custom_field_id:
        return
    from app.models.custom_field import CustomField

    cf = db.get(CustomField, fv.custom_field_id)
    if cf is None:
        return
    partner_ids = _synced_partner_ids(db, cf)
    if not partner_ids:
        return
    targets = db.query(JobFieldValue).filter(
        JobFieldValue.job_id == fv.job_id,
        JobFieldValue.custom_field_id.in_(partner_ids),
        JobFieldValue.row_index == fv.row_index,
        JobFieldValue.set_index == fv.set_index,
    ).all()
    for target in targets:
        current = (target.corrected_value if target.corrected_value is not None
                   else target.extracted_value) or ""
        # Already says the same thing - writing it again would re-record the operator's
        # placement in the reference learning for no new information.
        if current.strip() == value.strip():
            continue
        _apply_correction(db, target, value)


def _apply_value_links(db: Session, fv: JobFieldValue, value: str) -> None:
    """Keep a field the Excel only fills on some lines in step with the field that decides it.

    An Excel column with `only_if` (see excel_entry) - e.g. NFEI_Category_Code: field
    "NFEI_Category_Code", value "FTS", only_if {"field": "Scheme Code", "in": ["99"]} - is the
    rule. When the field it watches (Scheme Code) is saved, that column's own field on the SAME
    line is set from the same rule: its literal (FTS) when the new value is one of the listed
    ones, empty otherwise. One rule drives both the workbook and the screen, so they can never
    disagree. Same line = same set_index and row_index, as _carry_to_synced_partners. Does not
    commit; the caller does.
    """
    from app.core.show_if import met

    job = db.get(Job, fv.job_id)
    group = db.get(TemplateGroup, job.group_id) if job is not None else None
    cfg = (group.excel_config or {}) if group is not None else {}
    for plan in cfg.get("sheets") or []:
        for col in plan.get("columns") or []:
            cond = col.get("only_if")
            target_label = str(col.get("field") or "").strip()
            if (not isinstance(cond, dict) or str(cond.get("field") or "").strip() != fv.label_name
                    or not target_label or target_label.startswith("#") or "[[" in target_label):
                continue
            # Only a column that WRITES a fixed value (NFEI_Category_Code -> FTS) mirrors it onto the
            # screen. A column that just sends a field when the condition holds (Buyer_Name only
            # when Buyer Other Than Consignee = Y) leaves the field alone - syncing it would empty
            # the buyer's name and address on the job.
            if not str(col.get("value") or "").strip():
                continue
            # The same reader the workbook uses for this column (excel_entry._condition_met)
            # and the same one show_if uses, so the box on screen and the cell in the file can
            # never disagree about what "Scheme Code is 99" means.
            new = str(col.get("value") or "") if met(cond, [value]) else ""
            targets = db.query(JobFieldValue).filter(
                JobFieldValue.job_id == fv.job_id,
                JobFieldValue.label_name == target_label,
                JobFieldValue.row_index == fv.row_index,
                JobFieldValue.set_index == fv.set_index,
            ).all()
            for target in targets:
                current = (target.corrected_value if target.corrected_value is not None
                           else target.extracted_value) or ""
                if current.strip() != new.strip():
                    _apply_correction(db, target, new)


def _apply_default_by(db: Session, job: Job, changed_label: str | None = None,
                      as_correction: bool = True) -> int:
    """Set a field on each line from another field on that line, as an Excel column's
    `default_by` says - Reward Item {"field": "Scheme Code", "in": ["99"], "then": "N", "else":
    "Y"}: N on a line whose Scheme Code is 99, Y on every other line. The Excel column just sends
    the field, so an operator's own choice still counts. After extraction (as_correction False)
    only the reading is set, never an operator's correction; when the deciding field is saved
    (changed_label = its label) that line's field is set again. Does not commit.

    `default_by` may also be a LIST of those rules, read in order: the FIRST rule whose condition
    is met gives its `then`, and when none is met the LAST rule's `else` is the answer. One rule
    A `then` / `else` may name other fields with [[Label]], and wrap an optional piece in {{ }}
    that is dropped when a field inside it is empty (app.core.show_if.expand). Marks &
    Nos needs the list (4S Sea / Air Export, 2026-12-19): an NFEI shipment - Scheme Code 99, no
    foreign exchange involved - carries its own declaration, and only when the scheme is NOT 99
    does the RODTEP / IGST wording apply. See docs/knowledge/business-logic/nfei-scheme-99.md."""
    from app.core.show_if import (chain_value, expand as _expand, named_fields as _named,
                                  rules as _rule_list)

    group = db.get(TemplateGroup, job.group_id)
    rules: list[tuple[str, list[dict]]] = []
    for plan in ((group.excel_config or {}).get("sheets") or []) if group is not None else []:
        for col in plan.get("columns") or []:
            chain = _rule_list(col.get("default_by"))
            target = str(col.get("field") or "").split("@@")[0].strip()
            if chain and target and not target.startswith("#"):
                # ... or when a field the ANSWER names was the one saved: the ARN is not what
                # decides the LUT sentence, but it is what the sentence says.
                if (changed_label is None or any(changed_label == c["field"] for c in chain)
                        or changed_label in _named(chain)):
                    rules.append((target, chain))
    if not rules:
        return 0
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()

    def _v(f) -> str:
        return (f.corrected_value if f.corrected_value is not None else f.extracted_value) or ""

    # One deciding value per (set, line), per deciding field. A job-level field can sit on
    # several documents (LUT / IGST on the invoice AND the packing list): an operator's own
    # choice wins, then any reading, and a blank copy never overrides either - a dict built in
    # database order let the packing list's blank decide, so choosing IGST on the invoice still
    # wrote the LUT text into Marks & Nos (SIT, 2026-12-03).
    deciding_by_field: dict[str, dict[tuple, str]] = {}

    def _deciding(label: str) -> dict[tuple, str]:
        if label not in deciding_by_field:
            out: dict[tuple, str] = {}
            for f in sorted((f for f in fvs if f.label_name == label),
                            key=lambda f: (not (f.corrected_value or "").strip(), not _v(f).strip())):
                out.setdefault((f.set_index or 1, f.row_index), _v(f))
            deciding_by_field[label] = out
        return deciding_by_field[label]

    def _values_for(label: str, t) -> list[str]:
        """The deciding field's value(s) that apply to this slot. Its own line first; and for a
        JOB-LEVEL field decided by a PER-LINE one, every line of the same invoice set - the rule
        show_if has always used ("a job-level field is shown when any line matches"). Marks &
        Nos is job-level and Scheme Code is per-line, so without this the scheme could never
        decide it: the (set, None) key simply is not there and the lookup read as blank."""
        vals = _deciding(label)
        here = (t.set_index or 1, t.row_index)
        if here in vals:
            return [vals[here]]
        if t.row_index is not None:
            return [""]
        same_set = [v for (st, _r), v in vals.items() if st == (t.set_index or 1)]
        return same_set or list(vals.values())

    changed = 0
    for target, chain in rules:
        for t in (f for f in fvs if f.label_name == target):
            # First rule that is met answers; nothing met falls through to the last rule's else,
            # which is the single-rule behaviour this has always had - show_if.chain_value.
            new = chain_value(chain, lambda label, _t=t: _values_for(label, _t))
            # The answer may name other fields - "LUT ARN.NO.[[LUT no]]{{ DT.[[LUT Date]]}}" -
            # so a sentence 4S used to type by hand is written from what the documents said.
            new = _expand(new, lambda label, _t=t: (_values_for(label, _t) or [""])[0])
            if as_correction:
                if _v(t) != new:
                    _apply_correction(db, t, new)
                    changed += 1
            elif t.corrected_value is None and (t.extracted_value or "") != new:
                t.extracted_value = new
                changed += 1
    return changed


def _apply_fill_from(db: Session, job: Job) -> int:
    """Fill a field the documents left EMPTY from another field on the job - an Excel column's
    `fill_from`, a list of labels tried in order.

    Built for the RBI waiver (4S Sea / Air Export, 2026-12-19). An NFEI shipment is filed with
    a waiver reference, but hardly any exporter prints one on the invoice, so GR_RBIWaiver_No
    and GR_RBIWaiver_date came out blank on every 99 job. 4S fall back to the invoice's own
    number and date there, so the columns say
    `fill_from: ["invoice number"]` / `["invoice date"]`.

    The FIELD is filled, not just the cell, so the box on the job screen shows exactly what the
    workbook will send - the whole point of doing this here rather than with `fallback_fields`,
    which only ever reaches the spreadsheet and would leave the screen reading "not found".

    Deliberately timid: it writes only where the reading is blank AND no operator has ever
    touched the box (`corrected_value is None`), and it writes the READING, not a correction -
    so nothing carries an "edited" badge, an operator who clears the box is not overruled on the
    next save, and a document that does print a waiver always wins. Does not commit."""
    group = db.get(TemplateGroup, job.group_id)
    rules: list[tuple[str, list[str]]] = []
    for plan in ((group.excel_config or {}).get("sheets") or []) if group is not None else []:
        for col in plan.get("columns") or []:
            sources = [str(x).strip() for x in (col.get("fill_from") or []) if str(x).strip()]
            target = str(col.get("field") or "").split("@@")[0].strip()
            if sources and target and not target.startswith("#"):
                rules.append((target, sources))
    if not rules:
        return 0
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()

    def _v(f) -> str:
        return ((f.corrected_value if f.corrected_value is not None else f.extracted_value) or "").strip()

    filled = 0
    for target, sources in rules:
        for t in (f for f in fvs if f.label_name == target):
            if t.corrected_value is not None or (t.extracted_value or "").strip():
                continue
            here = (t.set_index or 1, t.row_index)
            for label in sources:
                # This slot's own reading first, then the same invoice set, then anywhere on
                # the job - a job-level source (the invoice number) feeding a per-line target
                # (the waiver boxes) is the normal case, so the exact key rarely matches.
                same = [f for f in fvs if f.label_name == label and _v(f)]
                value = next((_v(f) for f in same if (f.set_index or 1, f.row_index) == here), "")
                if not value:
                    value = next((_v(f) for f in same if (f.set_index or 1) == here[0]), "")
                if not value:
                    value = next((_v(f) for f in same), "")
                if value:
                    t.extracted_value = value
                    filled += 1
                    break
    if filled:
        logger.info("job %s: %d empty box(es) filled from another field (fill_from)",
                    job.reference, filled)
    return filled


def _sync_port_country(db: Session, job: Job, changed_label: str | None = None,
                       as_correction: bool = True) -> int:
    """Keep a port box's code in step with its country field, as the Excel does.

    An Excel column with `country_from` (Air Export: Discharge_Port_Code, field "PORT OF
    DISCHARGE", country_from "Discharge Country") sends the country's 2-letter code + the
    airport's 3 letters (excel_entry.with_country). The box on screen shows the same code in
    its brackets - "SEOUL, SOUTH KOREA (KRICN)" - so when the country or the airport changes, the
    code in the brackets is rewritten to match. Each document's port box follows that same
    document's country box (else the job's first one). `changed_label` limits it to rules that
    involve that field; `as_correction` False is the after-extraction pass (writes the reading,
    and leaves an operator's correction alone). Does not commit. Returns how many changed."""
    from app.core.excel_entry import with_country

    group = db.get(TemplateGroup, job.group_id)
    rules = {(str(c.get("field") or "").strip(), str(c.get("country_from") or "").strip())
             for plan in ((group.excel_config or {}).get("sheets") or []) if group is not None
             for c in (plan.get("columns") or []) if c.get("country_from") and c.get("field")}
    rules = {r for r in rules if changed_label is None or changed_label in r}
    if not rules:
        return 0
    fvs = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                         JobFieldValue.row_index.is_(None)).all()

    def current(f) -> str:
        return (f.corrected_value if f.corrected_value is not None else f.extracted_value) or ""

    changed = 0
    for port_label, country_label in rules:
        countries = [f for f in fvs if f.label_name == country_label and current(f).strip()]
        for port in (f for f in fvs if f.label_name == port_label):
            text = current(port)
            m = re.search(r"\(([A-Za-z0-9]{3,5})\)\s*$", text)
            if not m:
                continue
            country = next((c for c in countries if c.job_document_id == port.job_document_id),
                           countries[0] if countries else None)
            if country is None:
                continue
            new_code = with_country(m.group(1), current(country))
            if new_code == m.group(1):
                continue
            new_text = text[:m.start(1)] + new_code + text[m.end(1):]
            if as_correction:
                _apply_correction(db, port, new_text)
            elif port.corrected_value is None:
                port.extracted_value = new_text
            else:
                continue
            changed += 1
    return changed


class LineExtraSetsIn(BaseModel):
    """One product line's "Add row" sets 2, 3, ... for one card group (see Job.line_extra_sets)."""
    group: str
    set_index: int | None = None
    row_index: int
    sets: list[dict[str, str]]


@router.put("/jobs/{job_id}/line-extra-sets")
def save_line_extra_sets(
    job_id: str,
    payload: LineExtraSetsIn,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Replace one line's extra sets for one product-card group - the "Add row" under a group
    whose Screen Designer entry lists add_row_fields (DEEC Details). Set 1 is the line's own
    fields and is saved like any other box; this holds sets 2, 3, ... Each set becomes its own
    row on the line's Excel sheet. An empty list removes the line's extra sets."""
    job = _load_job(db, job_id, scope, user)
    group = (payload.group or "").strip()
    if not group:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="group is required")
    key = f"{payload.set_index or 1}|{payload.row_index}"
    sets = [{str(k): str(v or "") for k, v in s.items()} for s in payload.sets][:200]
    data = {g: dict(lines) for g, lines in (job.line_extra_sets or {}).items()}
    lines = data.setdefault(group, {})
    if sets:
        lines[key] = sets
    else:
        lines.pop(key, None)
    if not lines:
        data.pop(group, None)
    job.line_extra_sets = data or None   # a new object, so the JSON change is saved
    db.commit()
    return {"line_extra_sets": job.line_extra_sets}


@router.post("/jobs/{job_id}/carry-across-rows")
def carry_across_rows(
    job_id: str,
    payload: CarryAcrossRows,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Carry one operator action across every product line, in ONE request.

    The frontend used to do this itself, a line at a time: for a 144-line invoice that was
    close to three hundred round trips, sent one after another, and the card sat on "saving…"
    for about a minute while they drained. Here it is one request, one pass over the rows
    already in memory, and one commit.

    Every write goes through _apply_correction, exactly as saving a single field does, so the
    reference learning and the un-approval of a newly-blank mandatory field behave identically
    whether a value was carried or typed on its own.
    """
    from app.models.custom_field import CustomField

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, payload.custom_field_id)
    if cf is None or cf.tenant_id != job.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Field not found")

    # Only the lines of the invoice the operator is working on. With two invoices on a job,
    # "every product line" meant BOTH invoices' lines, so ticking Dump on Invoice 1, or typing
    # its CTH, rewrote Invoice 2's CTHs too - a different supplier's goods, often a different
    # commodity. Blank set = 1, as everywhere else a line's set is compared.
    only_set = (payload.set_index or 1) if payload.set_index is not None else None
    rows: dict[tuple, dict[str, JobFieldValue]] = {}
    for fv in (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None))
        .all()
    ):
        if not fv.custom_field_id:
            continue
        if only_set is not None and (fv.set_index or 1) != only_set:
            continue
        rows.setdefault((fv.set_index, fv.row_index), {})[fv.custom_field_id] = fv

    sync_ids = _synced_partner_ids(db, cf)
    previous = (payload.previous or "").strip()
    written = 0
    written_lines: set = set()
    # --- what a carry may NOT touch -------------------------------------------------------
    # "current == previous" alone was never enough, and on a long invoice it inverts: after a
    # carry, every line it wrote holds the SAME value, so the NEXT edit - on a different line
    # - finds them all "still following along" and takes them all again. The reach only ever
    # grows, one correction undoing the one before it.
    #
    # Found on JOB-107320 (Caterpillar sea export, 132-line invoice, 15 Dec 2026): 41 typed
    # codes became 7,339 writes, every line rewritten up to 37 times, and one hour fifty-two
    # minutes of line-by-line work ended as a single code on 221 of 225 lines - over lines the
    # operator had just confirmed by hand, and over 114 lines whose code the invoice itself
    # prints and the extraction had read correctly.
    #
    # Two rules, measured against every carry in the database (50 first carries, 38 genuine
    # re-carries of the same line, 332 ratchet steps):
    #
    #   1. A line somebody typed into BY HAND is never carried over. An explicit keystroke on
    #      a line outranks a ripple from a different one, permanently.
    #   2. A line an earlier carry already filled is not carried over either, unless the
    #      request says so outright. So the first code typed still fills the blank column -
    #      which is the whole point of the feature - and a code typed somewhere else later
    #      cannot undo it.
    #
    # Correcting a code that was itself carried is still one action, not 144: the screen
    # offers it when a carry finds nothing left to fill, and that resends with
    # overwrite_carried, which lifts rule 2 only. Rule 1 is never lifted.
    hand_edited: set[tuple] = set()
    if payload.mode != "pick":
        from app.models.field_value_edit import FieldValueEdit

        hand_edited = {
            ((s or 1), r)
            for s, r in db.query(FieldValueEdit.set_index, FieldValueEdit.row_index)
            .filter(FieldValueEdit.job_id == job.id,
                    FieldValueEdit.custom_field_id == cf.id,
                    FieldValueEdit.source == "edit",
                    FieldValueEdit.row_index.isnot(None)).all()
        }
    # Lines a carry declined under rule 2 alone - what the "replace it there too" offer counts.
    declined = 0
    # Indian Customs Tariff (template switch on): a typed code must be a tariff code; a picked
    # side whose code is not in the tariff is skipped on that line, and the lines are reported.
    from app.core.customs_tariff import active_codes, clean_cth
    from app.core.customs_tariff_jobs import check_correction, is_tariff_field, tariff_on
    from app.models.template_group import TemplateGroup as _TGt

    tariff_codes = None
    if tariff_on(db, db.get(_TGt, job.group_id)) and (
            is_tariff_field(db, cf) or any(is_tariff_field(db, db.get(CustomField, sid)) for sid in sync_ids)):
        tariff_codes = active_codes(db)
    if payload.mode != "pick" and tariff_codes is not None and (payload.value or "").strip():
        try:
            payload.value = check_correction(db, job, cf, payload.value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    not_in_tariff: list[int] = []

    for by_cf in rows.values():
        primary = by_cf.get(cf.id)
        if primary is None:
            continue

        if payload.mode == "pick":
            other = by_cf.get(cf.paired_custom_field_id) if cf.paired_custom_field_id else None
            other_val = ((other.corrected_value if other else None)
                         or (other.extracted_value if other else None) or "").strip()
            # primary's OWN answer, not whatever an earlier pick wrote over it. For a
            # lookup field extracted_value IS the sheet's answer, and picking the other
            # side overwrites only corrected_value - so reading extracted FIRST is what
            # makes picking back restore this line's own dump value instead of handing it
            # the document value it was just given.
            #
            # Falls back to corrected_value when there is no extraction at all: a line
            # whose real answer was typed by hand lives entirely in corrected_value, and
            # "restoring" an empty extraction over it would throw that answer away.
            primary_val = (primary.extracted_value or primary.corrected_value or "").strip()
            value = primary_val if payload.which == "primary" else other_val
            # Nothing on the side they PICKED, on this line - leave the line exactly as it is
            # rather than blanking it out on the strength of a choice made somewhere else.
            #
            # This used to test the OTHER side instead, which is wrong twice over. Ticking
            # "Dump CTH Number" on a job whose document side is blank - and it is blank on
            # every line of a job whose invoice simply does not print a code - skipped every
            # row and wrote nothing at all. The operator ticked the box, the tick appeared, and
            # the CTH stayed empty. Reported as "I have given the tick mark but the value is
            # not taken in the box".
            #
            # The carry-across protection it was reaching for is unchanged, and now says what
            # it means: a line with nothing on the chosen side keeps what it has.
            if not value:
                continue
            if tariff_codes is not None:
                if clean_cth(value) not in tariff_codes:
                    not_in_tariff.append(primary.row_index)
                    continue
                value = clean_cth(value)
            # A tick says WHICH candidate is right, and that is all it says. It does not move
            # the candidate: the dump box keeps the customer's master code and the document box
            # keeps what the supplier printed, so the two stay there to be compared on every
            # line. Only the answer field is written.
            targets = [by_cf[sid] for sid in sync_ids if sid in by_cf]
        else:
            value = (payload.value or "").strip()
            current = (primary.corrected_value or primary.extracted_value or "").strip()
            if current == value:
                continue
            # Already carries a code of its OWN, deliberately different from the one this box
            # held before the edit. Correcting line 1 must not flatten line 7.
            if current != "" and current != previous:
                continue
            # Rule 1 - typed on this line by somebody. Never carried over, by anything.
            if ((primary.set_index or 1), primary.row_index) in hand_edited:
                continue
            # Rule 2 - already filled by an earlier carry. Left alone unless this request is
            # the deliberate "replace it on the other lines too", so that the next line's code
            # cannot silently undo this one's. Counted, so the screen can offer that.
            if (primary.corrected_value or "").strip() and not payload.overwrite_carried:
                declined += 1
                continue
            # A typed value belongs in the box it was typed into, and then flows downstream.
            targets = [primary] + [by_cf[sid] for sid in sync_ids if sid in by_cf]

        if not targets:
            continue
        # The operator's own carried value counts as an edit of the box it was carried into -
        # not of the synced partner boxes it then flows on to (that would count it twice).
        if targets[0] is primary:
            from app.core import field_edits

            field_edits.record(db, primary, primary.value, value, user, source="carry")
        for target in targets:
            _apply_correction(db, target, value)
        written += 1
        written_lines.add(((primary.set_index or 1), primary.row_index))

    # A CTH carried or ticked onto these lines: their Combined Description follows it when it is
    # built from the CTH Master (see rebuild_master_composites). A failure keeps the CTHs saved.
    labels = {cf.label_name} | {c.label_name for c in (db.get(CustomField, sid) for sid in sync_ids) if c}
    if written_lines and labels & set(_CTH_LABELS):
        try:
            with db.begin_nested():
                rebuild_master_composites(db, job, written_lines, user)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: Combined Description after a CTH change failed", job.reference)
    db.commit()
    out: dict = {"rows_written": written, "rows_declined": declined}
    if not_in_tariff:
        out["not_in_tariff_lines"] = sorted(not_in_tariff)
    return out


def _prepare_correction(db: Session, job: Job, fv: JobFieldValue, raw: str | None,
                        cache: dict | None = None) -> str:
    """What a typed value is saved as, or an HTTPException saying why it cannot be: the checks
    and rewrites of PATCH /job-field-values/{id} (required-first fields, NO MAWB, Indian
    Customs Tariff, the field's AI-aided condition, ERP country / currency codes). Shared by
    that endpoint and the bulk save (correct_field_values_bulk), so the two never drift.
    `cache` (bulk only) remembers a tariff check / AI conversion per distinct value: 144
    products on one CTH are checked once. Writes nothing."""
    if fv.custom_field_id and fv.row_index is None and (raw or "").strip():
        from app.models.custom_field import CustomField as _CFr

        own_cf = db.get(_CFr, fv.custom_field_id)
        required = ((own_cf.requires_value_of if own_cf else None) or "").strip()
        if required and not _has_required_value(db, fv.job_id, required):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{fv.label_name} can only be filled when {required} has a value - "
                       f"fill {required} first.",
            )
    # Stripped on the way in, not just read out stripped everywhere else (nearly every OTHER
    # read site in this file already defensively does `.strip()` - this was the one write site
    # that didn't). A stray leading/trailing space or non-breaking space copy-pasted into a
    # value - a CTH/RITC code is the case this was found on - rode uncleaned straight through
    # to the Excel export and failed the ERP's own upload there, while clearing the cell and
    # retyping it by hand produced a clean string that "just worked" - the same value, by eye,
    # behaving differently purely because of what came along with it.
    saved = raw or ""
    # MAWB Number saved EMPTY by an operator is stored as "NO MAWB" - the same words extraction
    # uses for a waybill with no master number. Only where MAWB Date depends on it
    # (requires_value_of - today only Air import (November 5)); everywhere else empty stays empty.
    if not saved.strip() and fv.row_index is None and fv.custom_field_id \
            and (fv.label_name or "").strip().upper() == "MAWB NUMBER":
        from app.models.custom_field import CustomField as _CFm

        if db.query(_CFm).filter(_CFm.group_id == job.group_id,
                                 _CFm.requires_value_of == fv.label_name).first() is not None:
            saved = "NO MAWB"
    # A CTH on a template using the Indian Customs Tariff must be a tariff code.
    if fv.custom_field_id and fv.row_index is not None and saved.strip():
        from app.core.customs_tariff_jobs import check_correction
        from app.models.custom_field import CustomField as _CFt

        key = ("tariff", fv.custom_field_id, saved)
        if cache is not None and key in cache:
            saved = cache[key]
        else:
            try:
                saved = check_correction(db, job, db.get(_CFt, fv.custom_field_id), saved)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if cache is not None:
                cache[key] = saved
    # AI-aided field (4S, 2026-11-27): what the operator typed is rewritten by the field's own
    # condition before it is stored - "santos" -> "Santos (BRSSZ)" - so the screen shows exactly
    # what the Excel will carry. A failed or unsure conversion keeps what was typed.
    _condition = ""
    if saved.strip():
        _owner = None
        if fv.mark_id:
            _owner = db.get(FieldMark, fv.mark_id)
        elif fv.custom_field_id:
            from app.models.custom_field import CustomField as _CFa

            _owner = db.get(_CFa, fv.custom_field_id)
        _condition = (getattr(_owner, "ai_aided_prompt", None) or "").strip() if _owner else ""
        # A value picked from the field's own dropdown is already in the right form - the AI is
        # for typed text only. It used to re-write a pick too: Air Export's "SEOUL - INCHEON
        # INT', SOUTH KOREA (KRICN)" came back as "SEOUL, SOUTH KOREA (KRINC)" (2026-12-01).
        _picked = _condition and saved.strip() in {
            str(o).strip() for o in (getattr(_owner, "fixed_options", None) or [])}
        if _condition and not _picked:
            from app.core.llm import ai_aided_convert

            key = ("ai", fv.mark_id or fv.custom_field_id, saved)
            if cache is not None and key in cache:
                saved = cache[key]
            else:
                converted = ai_aided_convert(saved, _condition, getattr(_owner, "display_label", None) or fv.label_name,
                                             tenant_id=job.tenant_id) or saved
                if cache is not None:
                    cache[key] = converted
                saved = converted
    # A box feeding an ERP country / currency code column saves the code: "Poland" -> "PL".
    # Not on a box with its own AI-aided condition (above) - that box keeps its "Name (CODE)"
    # form, and its Excel column sends the code in brackets.
    if saved.strip() and not _condition:
        from app.core.erp_rules import code_for_saving, master_by_label

        if cache is not None and "masters" in cache:
            _masters = cache["masters"]
        else:
            _masters = master_by_label(db.get(TemplateGroup, job.group_id))
            if cache is not None:
                cache["masters"] = _masters
        _master = _masters.get(fv.label_name)
        if _master:
            try:
                saved = code_for_saving(_master, saved)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
    return saved


@router.patch("/job-field-values/{value_id}", response_model=JobFieldValueOut)
def correct_field_value(
    value_id: str,
    payload: FieldValueCorrect,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> JobFieldValueOut:
    fv = scoped_query(db, JobFieldValue, scope).filter(JobFieldValue.id == value_id).first()
    if fv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Field value not found")
    # A value on its own carries no owner or mode - only its job does. Loading the job through
    # the shared helper is what actually enforces an operator's own-job restriction and a
    # GK2 user's assigned_modes; skipping it here (this used to discard `user` entirely) meant
    # either restriction could be bypassed just by knowing/guessing a value's id.
    job_for_rules = _load_job(db, fv.job_id, scope, user)
    saved = _prepare_correction(db, job_for_rules, fv, payload.corrected_value)
    from app.core import field_edits

    field_edits.record(db, fv, fv.value, saved, user, source="edit")
    if user.role == SUPPORT:
        from app.core import support_changes

        support_changes.note_value(db, job_for_rules, user, fv.label_name, fv.value, saved)
    _apply_correction(db, fv, saved)
    _mark_review_started(job_for_rules)
    # ... and into every box on this line holding the same answer, in both directions. The
    # frontend already walked the link forwards; nothing walked it back, so typing into the
    # CTH box left "Dump CTH Number" - the field the entry sheet's CTH column reads - empty.
    _carry_to_synced_partners(db, fv, saved)
    # ... and into the field an only_if Excel column ties to this one on the same line (Scheme
    # Code 99 -> NFEI Category FTS, anything else -> empty) - see _apply_value_links.
    _apply_value_links(db, fv, saved)
    # ... and the line's values read from the dump by its CTH (IGST / BCD notification Sr No) -
    # a CTH set or changed brings its own. Boxes a person typed into stay. See dump_columns.
    if fv.row_index is not None:
        from app.core import dump_columns

        db.flush()
        dump_columns.refill_lines(db, job_for_rules, {((fv.set_index or 1), fv.row_index)})
    # ... and a port box whose code follows a country field (Air Export: Discharge Country +
    # the airport's 3 letters) - when either of the two is changed. See _sync_port_country.
    if fv.row_index is None:
        _sync_port_country(db, job_for_rules, changed_label=fv.label_name)
    # ... and a field an Excel column's default_by sets from this one (Reward Item from Scheme Code).
    _apply_default_by(db, job_for_rules, changed_label=fv.label_name)
    # ... and an empty box that can borrow from another field (fill_from). Run here too, not
    # only after extraction: the waiver boxes are hidden until the Scheme Code is 99, so on a
    # job whose scheme the operator changes they first appear - empty - after this save.
    _apply_fill_from(db, job_for_rules)
    # ... and a Combined Description built from the CTH Master row behind this line's CTH - a new
    # CTH can be a different row (see rebuild_master_composites). A failure keeps the CTH saved.
    if fv.row_index is not None and fv.label_name in _CTH_LABELS:
        try:
            with db.begin_nested():
                rebuild_master_composites(db, job_for_rules, {((fv.set_index or 1), fv.row_index)}, user)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: Combined Description after a CTH change failed", job_for_rules.reference)
    # ... and the Combined Description, when the ERP importer / exporter or its ERP branch is
    # changed: the format is picked by importer + branch (Allison Chennai: description, then
    # part no; any other branch: its own), so a bill entered under the wrong branch and moved
    # to the right one takes the right format at once. Lines a person typed keep their text
    # (rebuild_party_composites). A failure keeps the field saved.
    if fv.row_index is None and (fv.label_name in _CONSIGNEE_LABELS
                                 or (fv.label_name or "").strip().lower() == _BRANCH_LABEL):
        try:
            with db.begin_nested():
                rebuild_party_composites(db, job_for_rules)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: Combined Description after an importer / branch change failed",
                             job_for_rules.reference)
    # A required field cleared takes every field that depends on it with it (MAWB Number
    # emptied -> MAWB Date emptied) - see _enforce_requires_value_of.
    if fv.row_index is None and (not saved.strip() or _SAYS_NONE.match(saved)):
        _enforce_requires_value_of(db, job_for_rules, only_required_label=fv.label_name)
    # A running number that goes by this field (Branch) follows it - see app/core/auto_number.py.
    if fv.row_index is None:
        from app.core import auto_number

        auto_number.safe_apply(db, job_for_rules, changed_label=fv.label_name)
    db.commit()
    db.refresh(fv)
    tdoc = db.get(TemplateDocument, fv.template_document_id) if fv.template_document_id else None
    mark = db.get(FieldMark, fv.mark_id) if fv.mark_id else None
    if mark is not None and mark.reference_document and fv.row_index is not None:
        # This field's new value may call for a supporting document (Scheme Code 03 -> the
        # DEEC declaration in Unclassified): read it now for THIS line, so the operator's
        # reload already shows the filled DEEC fields. Does nothing when the value is not one
        # of its schemes, the line is already filled, or no such file came with the job.
        try:
            from app.core.reference_document import run_for_job as _ref_docs

            _ref_docs(db, job_for_rules, only_line=((fv.set_index or 1), fv.row_index))
            db.refresh(fv)
        except Exception:  # noqa: BLE001 - the operator's own save already succeeded
            logger.exception("job %s: reference document read after saving %s failed",
                             job_for_rules.reference, fv.label_name)
            db.rollback()
    owner_for_mandatory = mark
    if fv.custom_field_id:
        from app.models.custom_field import CustomField as _CF2
        owner_for_mandatory = db.get(_CF2, fv.custom_field_id)
    return JobFieldValueOut(
        id=fv.id,
        mark_id=fv.mark_id,
        template_document_id=fv.template_document_id,
        document_name="✨ Custom" if fv.custom_field_id else (tdoc.name if tdoc else "?"),
        label_name=fv.label_name,
        extracted_value=fv.extracted_value,
        corrected_value=fv.corrected_value,
        value=fv.value,
        is_custom=bool(fv.custom_field_id),
        mandatory=bool(owner_for_mandatory and owner_for_mandatory.ask_operator_required),
        full_width=bool(owner_for_mandatory and owner_for_mandatory.full_width),
        quarter_width=bool(owner_for_mandatory and owner_for_mandatory.quarter_width),
        third_width=bool(owner_for_mandatory and owner_for_mandatory.third_width),
        multiline=bool(owner_for_mandatory and owner_for_mandatory.multiline),
        date_picker=bool(owner_for_mandatory and owner_for_mandatory.date_picker),
        date_format=owner_for_mandatory.date_format if owner_for_mandatory else None,
        field_order=owner_for_mandatory.field_order if owner_for_mandatory else None,
        mark_page=mark.page_number if mark else None,
        mark_x=mark.x if mark else None,
        mark_y=mark.y if mark else None,
        mark_width=mark.width if mark else None,
        mark_height=mark.height if mark else None,
        # Unchanged by a correction — this is where the ORIGINAL extraction's reading was
        # found, still worth showing while cross-checking a manual correction against it.
        found_page=fv.found_page,
        found_x=fv.found_x,
        found_y=fv.found_y,
        found_width=fv.found_width,
        found_height=fv.found_height,
        erp_master=_erp_master_of(db, job_for_rules, fv),
        value_source=fv.value_source,
        source_note=fv.source_note,
    )



@router.post("/jobs/{job_id}/field-values/bulk")
def correct_field_values_bulk(
    job_id: str,
    payload: FieldValuesBulk,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, TENANT_ADMIN, SUPER_ADMIN, ADMIN, GK2)),
) -> dict:
    """Save many product-line values of one job in ONE request (20 Dec 2026) - the bulk update
    windows used to send one PATCH /job-field-values/{id} per product, one after another, and
    each of those re-ran the whole-job steps: on a 144-product invoice that took minutes.

    Every value goes through exactly what that PATCH does - _prepare_correction (tariff, AI-aided
    condition, ERP codes), the edit history, _apply_correction, the line's synced boxes and value
    links - and the whole-job steps (default_by, fill_from, the CTH Master Combined Description)
    run ONCE at the end instead of once per product. All or nothing: a value that is refused
    stops the save before anything is written, and the message names the product. Product-line
    values only; a job-level box is saved on its own."""
    from app.core import field_edits

    job = _load_job(db, job_id, scope, user)
    ids = [u.id for u in payload.updates]
    by_id = {fv.id: fv for fv in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id, JobFieldValue.id.in_(ids)).all()}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"{len(missing)} of these values are not on this job - reload the job and try again.")
    cache: dict = {}
    prepared: list[tuple[JobFieldValue, str]] = []
    for u in payload.updates:
        fv = by_id[u.id]
        if fv.row_index is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"{fv.label_name} is not a product-line value - save it on its own.")
        try:
            prepared.append((fv, _prepare_correction(db, job, fv, u.value, cache)))
        except HTTPException as exc:
            raise HTTPException(status_code=exc.status_code,
                                detail=f"Product {fv.row_index}: {exc.detail}") from exc

    labels: set[str] = set()
    cth_lines: set = set()
    for fv, saved in prepared:
        field_edits.record(db, fv, fv.value, saved, user, source="edit")
        _apply_correction(db, fv, saved)
        _carry_to_synced_partners(db, fv, saved)
        _apply_value_links(db, fv, saved)
        labels.add(fv.label_name)
        if fv.label_name in _CTH_LABELS:
            cth_lines.add(((fv.set_index or 1), fv.row_index))
    # The lines' values read from the dump by their CTH (see dump_columns) - once per line.
    from app.core import dump_columns

    db.flush()
    dump_columns.refill_lines(db, job, {((fv.set_index or 1), fv.row_index) for fv, _s in prepared})
    _mark_review_started(job)
    for label in sorted(labels):
        _apply_default_by(db, job, changed_label=label)
    _apply_fill_from(db, job)
    if cth_lines:
        try:
            with db.begin_nested():
                rebuild_master_composites(db, job, cth_lines, user)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: Combined Description after a CTH change failed", job.reference)
    db.commit()

    # A value that may call for a supporting document (Scheme Code 03 -> DEEC): read it for each
    # changed line, as the single save does. The values themselves are already saved.
    ref_lines: set = set()
    for fv, _saved in prepared:
        mark = db.get(FieldMark, fv.mark_id) if fv.mark_id else None
        if mark is not None and mark.reference_document:
            ref_lines.add(((fv.set_index or 1), fv.row_index))
    if ref_lines:
        from app.core.reference_document import run_for_job as _ref_docs

        for line in sorted(ref_lines):
            try:
                _ref_docs(db, job, only_line=line)
            except Exception:  # noqa: BLE001
                logger.exception("job %s: reference document read after a bulk save failed", job.reference)
                db.rollback()
    return {"updated": len(prepared)}

def _erp_master_of(db: Session, job: Job, fv: JobFieldValue) -> str | None:
    """"country" / "currency" when this value's box feeds an ERP code column (erp_rules)."""
    from app.core.erp_rules import master_by_label

    return master_by_label(db.get(TemplateGroup, job.group_id)).get(fv.label_name)


def _recompute_per_row_custom_field(
    db: Session, job: Job, cf: "CustomField", composite_pieces_override: list | None = None,
    composite_separators_override: list | None = None,
    only_row_indexes: set[int] | None = None,
) -> list[JobFieldValueOut]:
    """The per-row half of recompute_custom_field's own logic, pulled out so a second, narrower
    entry point (saving a Combined Description Configuration while a job is open - see
    save_composite_field_config below) can reuse it without duplicating it, rather than only
    ever being reachable from that endpoint.

    only_row_indexes: write back to ONLY these line numbers, leaving every other line's
    existing value exactly as it is. None (the default, and every caller before this) rewrites
    every line, unchanged.

    This is what makes "Apply for Selected Products" mean anything. A Combined Description
    format is saved against the CONSIGNEE and so is inherently all-or-nothing for future jobs -
    but the job already open is a different matter: its lines may have been corrected by hand,
    by a person, and a format change is not a reason to throw that away on lines they never
    asked about. Enforced here rather than in the modal, because a filter that lives only in
    the UI is not a filter - anything else calling this endpoint would still rewrite the lot.

    composite_pieces_override/composite_separators_override (kind="composite" only): compute
    THIS job with exactly this format instead of resolving it from the consignee/generic
    default - save_composite_field_config uses this so saving a consignee's format while a job
    is open immediately reflects what was just configured, for this one job, ahead of the
    consignee default itself being read back in (which happens identically the next time
    _effective_composite_config runs anyway, since that's exactly what was just saved).
    """
    # Anchored on product_description, not every row-indexed field on the job - see the
    # identical reasoning in run_extraction's own line_keys above.
    line_keys: list[tuple[int, int]] = sorted(_product_line_keys(db, job))
    if not line_keys:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job has no line items yet — a per-row field has nothing to backfill into.")

    # A per-row field's VALUE depends on its own kind exactly the way run_extraction's own
    # per-row loop does - a lookup field reads the reference sheet, an AI field reads the
    # document(s) it was told to, keyed to this job's own real product lines; only a
    # genuinely hardcoded field has one fixed answer for every line. This endpoint used to
    # apply `cf.hardcoded_value` unconditionally regardless of kind, so recomputing a
    # per-row lookup or AI field here (e.g. a CTH) silently blanked every line instead of
    # actually recomputing it - found while wiring up a second per-row AI field and
    # confirming this same endpoint would need to handle it too.
    def _row_values(label: str) -> dict[tuple[int, int], str]:
        return _per_line_values(db, job, label)

    computed: dict[tuple[int, int], str] = {}
    # The product-anchored set, unless the "lookup" branch below extends it for a field keyed
    # on something other than a product - see the identical field_keys in run_extraction.
    field_keys = line_keys
    from app.core import dump_columns as _dump_columns

    if _dump_columns.is_column_lookup(cf):
        # A dump column, the tariff unit or a picked box (app/core/dump_columns.py) - the same
        # answer run_extraction gives, never the CTH lookup below.
        keys = _row_values(cf.lookup_key_label.strip())
        field_keys = sorted(set(line_keys) | set(keys.keys()))
        boxes = ({n: _row_values(n) for n in _dump_columns.pick_labels(cf)}
                 if _dump_columns.source(cf) == _dump_columns.PICK else {})
        for key in field_keys:
            computed[key] = _dump_columns.answer(cf, keys.get(key, ""), db=db,
                                                 line={n: v.get(key, "") for n, v in boxes.items()})
    elif cf.kind == "lookup":
        from app.core.material_master import load_master, lookup_cth, material_from, part_candidates
        from app.core.reference_cache import lookup_reference

        standalone_mark_labels = _standalone_mark_labels(db.get(TemplateGroup, job.group_id))

        # skip_material_master - see the identical guard (and its full reasoning) in
        # run_extraction's own per-row lookup block.
        master = {} if getattr(cf, "skip_material_master", False) else load_master(
            job.group_id,
            match_columns=getattr(cf, "lookup_match_columns", None),
            return_column=getattr(cf, "lookup_return_column", None),
        )
        key_label = (getattr(cf, "lookup_key_label", None) or "").strip()
        keys = _row_values(key_label) if key_label else {}
        codes = keys or _row_values("item_material_code")
        descs = _row_values("product_description")
        if key_label in standalone_mark_labels:
            # Keyed on its own standalone mark (container_type, say) - one slot per ACTUAL
            # row of that mark only, same reasoning as run_extraction's identical branch.
            field_keys = sorted(set(keys.keys()))
        else:
            # product_description's rows, unioned with this field's own key_label's rows -
            # see the identical reasoning (and field_keys) in run_extraction's own per-row
            # lookup block.
            field_keys = sorted(set(line_keys) | set(keys.keys()))
        # Product Master switch - Shadow records only, On answers first; see run_extraction's block.
        from app.core.product_switch import Shadow as _PmShadow
        pm_shadow = _PmShadow.start(db, job, cf) if master else None
        for key in field_keys:
            desc = descs.get(key, "")
            material = material_from(codes.get(key, ""), desc)
            code = lookup_cth(material, master, description=desc)
            if pm_shadow is not None:
                code = pm_shadow.note(key, material, desc, master, code)
            if not code and (material or desc):
                # material+desc first, then material ALONE, then (if opted in) an AI classifier
                # - see the identical fallbacks (and their full reasoning) in run_extraction's
                # own per-row lookup block above. A part with several CTHs in the dump: the AI
                # picks among just its rows, and material alone is never used for it.
                code = lookup_reference(db, cf.id, [material, desc]) or ""
                rows_of_part = (pm_shadow.candidates(material, master) if pm_shadow is not None
                                else part_candidates(material, master))
                if not code and rows_of_part and desc:
                    from app.core.llm import pick_cth_for_description
                    from app.core.reference_cache import remember_reference

                    code = pick_cth_for_description(material, desc, rows_of_part,
                                                    tenant_id=job.tenant_id) or ""
                    if code:
                        remember_reference(db, cf.id, [material, desc], code)
                if not code and desc and not rows_of_part:
                    code = lookup_reference(db, cf.id, [material]) or ""
                if not code and material:
                    from app.core.reference_cache import agreed_value_for_first_key

                    code = agreed_value_for_first_key(db, cf.id, material) or ""
                if not code and material and getattr(cf, "lookup_ai_fallback", False):
                    from app.core.llm import classify_container_type_code
                    from app.core.reference_cache import remember_reference

                    code = classify_container_type_code(material)
                    if code:
                        remember_reference(db, cf.id, [material], code)
            computed[key] = code
        if pm_shadow is not None:
            pm_shadow.finish()
    elif cf.kind == "ai":
        from app.core.llm import compute_custom_field_per_row

        group = db.get(TemplateGroup, job.group_id)
        docs_by_tdoc: dict[str, list[JobDocument]] = {}
        for d in (db.query(JobDocument).filter(JobDocument.job_id == job.id)
                  .order_by(JobDocument.file_index).all()):
            docs_by_tdoc.setdefault(d.template_document_id, []).append(d)

        src_ids = cf.source_document_ids or [d.id for d in group.documents]
        chunks = []
        for did in src_ids:
            tdoc = next((d for d in group.documents if d.id == did), None)
            name = tdoc.name if tdoc else "DOC"
            for jdoc in docs_by_tdoc.get(did, []):
                if not jdoc.file_path:
                    continue
                if getattr(jdoc, "source_kind", "pdf") == "excel":
                    # An Excel document keeps no OCR text - read its sheet's cells, as
                    # run_extraction's text_for_doc does (5WAY's Synkey .xlsx invoices and
                    # packing lists came back empty here, 24 Dec 2026).
                    text = _excel_sheet_text(jdoc)
                else:
                    cached = jdoc.extracted_json
                    text = cached.get("text", "") if cached else ""
                chunks.append(f"=== {name} ===\n{text}")
        docs_text = "\n\n".join(chunks)
        records = _document_records(db, job, group)
        chosen = set(src_ids)
        records = [r for r in records if r["template_document_id"] in chosen]

        descs = _row_values("product_description")
        codes = _row_values("item_material_code")
        qtys = _row_values("item_quantity")
        row_context = [
            {
                "row": i + 1,
                "part_code": codes.get(key, ""),
                "description": descs.get(key, ""),
                "quantity": qtys.get(key, ""),
            }
            for i, key in enumerate(line_keys)
        ]
        answers = compute_custom_field_per_row(
            cf.ai_prompt or "", docs_text, row_context, records=records,
            field_label=cf.label_name,
            images=_custom_field_page_images(docs_by_tdoc, src_ids, docs_text))
        computed = dict(zip(line_keys, answers))
    elif cf.kind == "composite":
        if composite_pieces_override is not None:
            pieces_cfg, separators_cfg = composite_pieces_override, composite_separators_override
        else:
            pieces_cfg, separators_cfg = _effective_composite_config(db, job, cf)
        # A request: the CTH Master pieces use its rows only if already read (never a 30 s parse
        # here); not ready -> each line's own part code and description, and a read is started.
        piece_values, ready = _composite_piece_values(db, job, pieces_cfg, _row_values, wait=False)
        if not ready:
            logger.warning("job %s: %s recomputed before the CTH Master was read - lines keep "
                           "their own part code and description", job.reference, cf.label_name)
        for key in line_keys:
            pieces = [_composite_piece_value(p, piece_values, key) for p in pieces_cfg]
            computed[key] = _join_composite_pieces(pieces, separators_cfg, pieces_cfg)

    rows: list[JobFieldValue] = []
    for set_index, row_index in field_keys:
        value = computed.get((set_index, row_index), cf.hardcoded_value or "")
        existing = (
            db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                    JobFieldValue.set_index == set_index, JobFieldValue.row_index == row_index)
            .first()
        )
        # A line the operator did not choose keeps whatever it already had. Narrowed here,
        # AFTER the values were computed, so the calculation itself is unchanged - only which
        # lines are written down.
        chosen = only_row_indexes is None or row_index in only_row_indexes
        if existing is None:
            if not chosen:
                continue          # nothing there, and not asked for - nothing to create
            existing = JobFieldValue(
                tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                label_name=cf.label_name, set_index=set_index, row_index=row_index,
            )
            db.add(existing)
        if chosen:
            existing.label_name = cf.label_name
            existing.extracted_value = value
        rows.append(existing)
    # A field turned per_row AFTER it already had a single job-level answer (row_index
    # None) leaves that old slot stranded once the per-line ones above take over - the
    # operator would see the SAME field twice, once in "For the whole job" and once per
    # line. Safe to drop only when nobody actually typed an answer into it; a real
    # correction has no single line to fall back into automatically, so it is left alone
    # rather than silently discarded.
    stale = (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                    JobFieldValue.row_index.is_(None))
            .first())
    if stale is not None and not (stale.corrected_value or "").strip():
        db.delete(stale)
    db.commit()
    results = []
    for row in rows:
        db.refresh(row)
        results.append(JobFieldValueOut(
            id=row.id, mark_id=None, custom_field_id=cf.id, template_document_id=None,
            document_name="✨ Custom",
            label_name=row.label_name, extracted_value=row.extracted_value,
            corrected_value=row.corrected_value, value=row.value, is_custom=True,
            origin="computed", set_index=row.set_index, row_index=row.row_index,
            hidden_from_capture=cf.hidden_from_capture,
            mandatory=bool(cf.ask_operator_required),
            full_width=bool(cf.full_width),
            quarter_width=bool(cf.quarter_width),
            third_width=bool(cf.third_width),
            multiline=bool(cf.multiline),
            date_picker=bool(cf.date_picker),
            date_format=cf.date_format,
            field_order=cf.field_order,
        ))
    return results


@router.post("/jobs/{job_id}/custom-fields/{custom_field_id}/recompute", response_model=list[JobFieldValueOut])
def recompute_custom_field(
    job_id: str,
    custom_field_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> list[JobFieldValueOut]:
    """Backfill ONE custom field on ONE already-extracted job — nothing else on the job is
    touched.

    Built for a field added to a template AFTER a job was already extracted: re-running
    /extract would answer that, but it also rewrites every OTHER field on the job, resets
    every approval, and kicks the job back to Data Extraction — unacceptable on a job
    someone has already reviewed, approved, or submitted. Ordinarily writes exactly one
    JobFieldValue — job-level, row_index=None. Job status, stage, approvals and every
    other field value are left exactly as they were.

    kind="ai": reuses each document's ALREADY-CACHED OCR (the same on-disk cache
    get_page_ocr checks before ever calling Document AI again, or the text already saved
    on job_documents.extracted_json) rather than reading anything fresh.

    kind="hardcoded": no document to read at all - this is exactly how a "Manual Entry"
    field from the ERP Script Recorder shows up. Without this, a field added there stayed
    invisible on Additional Details for every job extracted before it existed, with no way
    to backfill it short of a full re-extraction.

    per_row=True: a field switched to per-row AFTER a job was already extracted still had
    only its one old job-level slot — the operator saw a single box instead of one per
    product line, with no way to fill the rest short of a full re-extraction. Backfills one
    JobFieldValue per (set_index, row_index) the job's own line-item marks already
    established — same keys, same "hardcoded/kind='ai' non-lookup falls back to
    hardcoded_value" rule run_extraction's own per-row loop uses — so this never drifts
    from what a fresh extraction would have written.
    """
    from app.models.custom_field import CustomField

    job = _load_job(db, job_id, scope, user)
    cf = db.get(CustomField, custom_field_id)
    if cf is None or cf.group_id != job.group_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custom field not found on this job's template.")
    if cf.kind not in ("ai", "hardcoded", "composite"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail='Only an AI-computed, hardcoded, or composite field can be recomputed — a per-row lookup field is not read off a document.')
    if cf.kind == "composite" and not getattr(cf, "per_row", False):
        # A composite field only makes sense per line (it is a join of OTHER line fields);
        # a job-level one has no per-row pieces to read and no per-row AI prompt to fall
        # back to either, so recomputing it would silently run the wrong code path below.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A composite field must be per-row.")

    if getattr(cf, "per_row", False):
        return _recompute_per_row_custom_field(db, job, cf)

    if cf.kind == "hardcoded":
        value, raw_value = _resolve_target_value(db, job.id, cf, cf.hardcoded_value or "")
    else:
        group = db.get(TemplateGroup, job.group_id)
        docs_by_tdoc: dict[str, list[JobDocument]] = {}
        for d in (db.query(JobDocument).filter(JobDocument.job_id == job.id)
                  .order_by(JobDocument.file_index).all()):
            docs_by_tdoc.setdefault(d.template_document_id, []).append(d)
        custom_filter_texts = get_active_custom_filter_texts(db)

        def text_for_doc(jdoc: JobDocument, tdoc_name: str) -> str:
            if getattr(jdoc, "source_kind", "pdf") == "excel":
                return _excel_sheet_text(jdoc)   # no OCR text kept for a sheet - its cells
            # Reuse whatever run_extraction already saved rather than re-reading anything, if
            # it is there.
            cached = jdoc.extracted_json
            if cached and cached.get("text") is not None:
                return cached["text"]
            parts: list[str] = []
            if jdoc.file_path:
                for page in range(1, jdoc.page_count + 1):
                    try:
                        page_ocr = get_page_ocr(_job_doc_dir(jdoc.id), page)
                        parts.append(
                            (get_settings().structure_engine_enabled and page_ocr.get("structured_text"))
                            or page_ocr.get("layout_text")
                            or page_ocr.get("text", "")
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("OCR unavailable for job doc %s page %d during recompute", jdoc.id, page)
            kept, dropped_pages = filter_pages_with_custom(parts, custom_filter_texts, tdoc_name)
            text = "\n".join(kept)
            if parts:
                jdoc.extracted_json = {
                    "document": tdoc_name, "page_count": len(parts),
                    "pages": parts, "excluded_pages": dropped_pages, "text": text,
                }
            return text

        src_ids = cf.source_document_ids or [d.id for d in group.documents]
        chunks = []
        for did in src_ids:
            tdoc = next((d for d in group.documents if d.id == did), None)
            name = tdoc.name if tdoc else "DOC"
            for jdoc in docs_by_tdoc.get(did, []):
                if not jdoc.file_path:
                    continue
                chunks.append(f"=== {name} ===\n{text_for_doc(jdoc, name)}")
        docs_text = "\n\n".join(chunks)

        # Every uploaded document's own record, same as a fresh extraction's records pass - a
        # field scoped to only some documents still benefits from seeing all of them
        # cross-referenced.
        records = _document_records(db, job, group)

        from app.core.llm import compute_custom_field

        value = compute_custom_field(
            cf.ai_prompt or "", docs_text, records=records, field_label=cf.label_name,
            images=_custom_field_page_images(docs_by_tdoc, src_ids, docs_text))
        value = _apply_mawb_shape(db, job, cf, value, docs_text)
        value = _clamp_bl_date_not_future(cf.label_name, value)
        value = settle_day_month(cf.label_name, value, received_day(job.created_at))
        value, raw_value = _resolve_target_value(db, job.id, cf, value)

    existing = (db.query(JobFieldValue)
                .filter(JobFieldValue.job_id == job.id, JobFieldValue.custom_field_id == cf.id,
                        JobFieldValue.row_index.is_(None))
                .first())
    if existing is None:
        existing = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                                 label_name=cf.label_name)
        db.add(existing)
    # Synced on every recompute, not just at creation — a field renamed after this job was
    # already extracted must not keep showing the operator its old name forever.
    existing.label_name = cf.label_name
    existing.extracted_value = value
    existing.target_value_raw = raw_value if getattr(cf, "is_target_value", False) else None
    _enforce_requires_value_of(db, job)
    _blank_dates_on_generated_waybills(db, job)
    db.commit()
    db.refresh(existing)
    return [JobFieldValueOut(
        id=existing.id, mark_id=None, custom_field_id=cf.id, template_document_id=None,
        document_name="✨ Custom",
        label_name=existing.label_name, extracted_value=existing.extracted_value,
        corrected_value=existing.corrected_value, value=existing.value, is_custom=True,
        origin="computed", hidden_from_capture=cf.hidden_from_capture,
        mandatory=bool(cf.ask_operator_required),
        full_width=bool(cf.full_width),
        quarter_width=bool(cf.quarter_width),
        third_width=bool(cf.third_width),
        multiline=bool(cf.multiline),
        date_picker=bool(cf.date_picker),
        date_format=cf.date_format,
        field_order=cf.field_order,
    )]


def _template_tenant(db: Session, group_id: str) -> str:
    """The company a template belongs to ("" when it is gone)."""
    from app.models.template_group import TemplateGroup

    return db.query(TemplateGroup.tenant_id).filter(TemplateGroup.id == group_id).scalar() or ""


def _available_composite_labels(db: Session, group_id: str, exclude_label: str | None = None) -> list[str]:
    """Every already-existing per-line field (mark or custom field) a template's composite
    field could combine into one - a Super Admin-free view of just enough of the template to
    build the Combined Description Configuration screen's own picker, never its prompts/
    hardcoded values/reference sheet setup."""
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument

    # Product-line fields only (2026-11-27, by request: "the same fields as the product card").
    # A mark that is its own table (a Bill of Lading's containers - standalone_multi_value) and
    # a lookup keyed on one (ContainerTypeCode) never appear on a product card, nor does the
    # hidden "Product Description Language".
    marks = (db.query(FieldMark)
             .join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
             .filter(TemplateDocument.group_id == group_id, FieldMark.is_multi_value.is_(True)).all())
    standalone = {m.label_name for m in marks if getattr(m, "standalone_multi_value", False)}
    mark_labels = [m.label_name for m in marks
                   if m.label_name not in standalone and m.label_name != "Product Description Language"]
    cf_rows = [c for c in db.query(CustomField).filter(CustomField.group_id == group_id).all()
               if (c.lookup_key_label or "") not in standalone]
    # Only a per-row custom field that ACTUALLY shows on the Product Detail card - the same
    # rule the frontend's own lookedUpByRow uses (self_filled, i.e. kind="lookup"/"composite",
    # or paired with one). A plain ask_operator per-row field with no pairing (a duty
    # notification number, say) never appears there at all - only on Additional Details - so it
    # has no business being offered as a "piece" here either.
    field_labels = [
        c.label_name for c in cf_rows
        if c.per_row and (c.kind in ("lookup", "composite") or c.paired_custom_field_id)
    ]
    available = sorted(set(mark_labels) | set(field_labels))
    # The part code and description of the CTH Master row behind each line's CTH - offered when
    # the template has a CTH Master (see cth_master_pick); its General Description and End Use
    # when the sheet has those columns (all four while its rows are still being read).
    from app.core.cth_master_pick import OPTIONAL_COLUMNS, PIECES, sources
    from app.core.material_master import master_path

    src = sources(db, _template_tenant(db, group_id), group_id, wait=False)
    if src.master is not None or master_path(group_id).exists():
        columns = src.columns
        available += [p for p in PIECES if p not in available
                      and (p not in OPTIONAL_COLUMNS or columns is None or p in columns)]
    if exclude_label:
        # A composite field can't usefully combine ITSELF - offering its own label as a
        # choosable piece would let someone build a circular reference.
        available = [l for l in available if l != exclude_label]
    return available


def _known_consignees(db: Session, group_id: str) -> list[str]:
    """Every distinct consignee name seen on a real job of this template - the Combined
    Description Configuration screen's own picker, so a consignee can be configured in advance
    of (or independently from) any specific job."""
    rows = (
        db.query(JobFieldValue.corrected_value, JobFieldValue.extracted_value)
        .join(Job, Job.id == JobFieldValue.job_id)
        .filter(Job.group_id == group_id, JobFieldValue.row_index.is_(None),
                JobFieldValue.label_name.in_(_CONSIGNEE_LABELS))
        .all()
    )
    names = {(corrected or extracted or "").strip() for corrected, extracted in rows}
    names.discard("")
    return sorted(names)


def _composite_sample_rows(
    db: Session, group_id: str, consignee_key: str, field_labels: list[str], limit: int = 5,
) -> list[dict[str, str]]:
    """A handful of REAL product lines already seen for this consignee - every per-row field
    this template has, not just whichever ones are currently chosen as pieces, so the Combined
    Description Configuration screen's own live preview keeps working as the admin tries
    different fields without a round trip per edit. Most recent jobs first."""
    from sqlalchemy import func

    from app.core import cth_master_pick as pick

    # The CTH Master pieces are worked out from the line's part code, CTH and description, so
    # those are read too when one of them is asked for.
    master_pieces = bool(set(field_labels) & set(pick.PIECES))
    key_label = _cth_key_label(db, group_id) if master_pieces else ""
    if master_pieces:
        field_labels = list(field_labels) + [
            label for label in ("product_description", "item_material_code", key_label, *_CTH_LABELS)
            if label and label not in field_labels]
    job_ids = [
        jid for (jid,) in (
            db.query(Job.id)
            .join(JobFieldValue, JobFieldValue.job_id == Job.id)
            .filter(Job.group_id == group_id, JobFieldValue.row_index.is_(None),
                    JobFieldValue.label_name.in_(_CONSIGNEE_LABELS),
                    func.coalesce(JobFieldValue.corrected_value, JobFieldValue.extracted_value) == consignee_key)
            .order_by(Job.created_at.desc())
            .limit(20)
            .all()
        )
    ]
    if not job_ids:
        return []
    rows_by_key: dict[tuple, dict[str, str]] = {}
    for fv in (
        db.query(JobFieldValue)
        .filter(JobFieldValue.job_id.in_(job_ids), JobFieldValue.row_index.isnot(None),
                JobFieldValue.label_name.in_(field_labels))
        .all()
    ):
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        if not val:
            continue
        rows_by_key.setdefault((fv.job_id, fv.set_index or 0, fv.row_index), {})[fv.label_name] = val
    # Most recently extracted rows first - job_ids is already newest-job-first, and dict
    # insertion order follows the query's own row order within that.
    out = [v for v in rows_by_key.values() if v][:limit]
    # The CTH Master pieces, worked out for each sample line the way a job does - only from rows
    # already read (a request never parses the sheet); not read yet -> left out of the preview.
    if master_pieces and out:
        src = pick.sources(db, _template_tenant(db, group_id), group_id, wait=False)
        if src.master is not None or src.workbook is not None:
            for row in out:
                desc = row.get("product_description", "")
                code = row.get(key_label, "") if key_label else ""
                cth = next((row[label] for label in _CTH_LABELS if row.get(label)), "")
                parts = [code or row.get("item_material_code", ""), row.get("item_material_code", "")]
                row.update(pick.line_pieces(
                    src.for_parts(parts), parts, cth, desc, code or row.get("item_material_code", "")))
    return out


class CompositeFieldConfigOut(BaseModel):
    label_name: str
    # Each piece is either another field's label_name (a string) or a fixed literal value
    # typed straight in ({"fixed": "<text>"}) - see _composite_piece_value's own docstring.
    pieces: list[str | dict[str, str]]
    # Aligned 1:1 with pieces - the separator text inserted before that piece. "" means none.
    separators: list[str]
    available_labels: list[str]
    sample_rows: list[dict[str, str]]


@router.get("/template-groups/{group_id}/composite-field-config", response_model=CompositeFieldConfigOut)
def get_composite_field_config(
    group_id: str,
    consignee: str,
    label_name: str = "Combined Description",
    branch: str = "",
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> CompositeFieldConfigOut:
    """The Combined Description Configuration screen's own data for one consignee - their
    already-saved format if they have one (CompositeFieldConsigneeDefault), else the template's
    generic fallback, plus real sample product lines to preview against."""
    from app.models.custom_field import CustomField
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault

    group = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.id == group_id).first()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    consignee_key = (consignee or "").strip()
    if not consignee_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick an ERP importer / exporter.")
    if _rekey_composite_defaults(db, group_id):
        db.commit()

    composite_rows = (
        db.query(CustomField)
        .filter(CustomField.group_id == group_id, CustomField.kind == "composite",
                CustomField.per_row.is_(True))
        .all()
    )
    # Same fallback the save below uses: a template whose combined field has another name
    # ("Combined Product Description" on Sea/Air Export) still opens on ITS field, not on an
    # empty screen for a "Combined Description" it does not have.
    cf = next((c for c in composite_rows if c.label_name == label_name), None) or (
        composite_rows[0] if composite_rows else None
    )

    pieces: list = []
    separators: list[str] = []
    if cf is not None:
        # A branch with no format of its own opens on the one a job of that branch would use
        # (All branches, else the template's), so it is edited from what applies today.
        override = _pick_party_format(db, cf.id, consignee_key, branch)
        if override is not None:
            pieces = list(override.source_labels or [])
            separators = list(override.separators or [])
        else:
            pieces = list(getattr(cf, "composite_source_labels", None) or [])
            separators = list(getattr(cf, "composite_separators", None) or [])
    separators = (separators + [""] * len(pieces))[:len(pieces)]

    field_labels = [p for p in pieces if isinstance(p, str)]
    available = _available_composite_labels(db, group_id, exclude_label=cf.label_name if cf else None)
    sample_rows = _composite_sample_rows(
        db, group_id, consignee_key, field_labels or available,
    )
    return CompositeFieldConfigOut(
        label_name=cf.label_name if cf else label_name, pieces=pieces, separators=separators,
        available_labels=available, sample_rows=sample_rows,
    )


def _composite_saved_parties(db: Session, group_id: str) -> list[str]:
    """ERP importers / exporters this template already has a Combined Description format for."""
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
    from app.models.custom_field import CustomField

    cf_ids = [c.id for c in db.query(CustomField.id).filter(CustomField.group_id == group_id,
                                                              CustomField.kind == "composite").all()]
    if not cf_ids:
        return []
    return sorted({r.consignee_key for r in db.query(CompositeFieldConsigneeDefault.consignee_key).filter(
        CompositeFieldConsigneeDefault.custom_field_id.in_(cf_ids)).all() if r.consignee_key})


@router.get("/template-groups/{group_id}/known-consignees", response_model=list[str])
def list_known_consignees(
    group_id: str,
    q: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> list[str]:
    """The ERP importers / exporters the Combined Description Configuration screen can pick.

    With `q`: searches the WHOLE ERP list - the template's "ERP Consignee Name" master (about
    25,000 names), plus names on its jobs and names a format is saved for - so any of them can be
    set up, not only ones already used. Without `q`: the ones already configured, then the ones on
    this template's jobs."""
    group = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.id == group_id).first()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue as _Ref

    if _rekey_composite_defaults(db, group_id):
        db.commit()
    saved = _composite_saved_parties(db, group_id)
    on_jobs = _known_consignees(db, group_id)
    term = (q or "").strip()
    if not term:
        return list(dict.fromkeys(saved + [n for n in on_jobs if n not in saved]))[:max(limit, len(saved))]
    low = term.lower()
    found = [n for n in saved + on_jobs if low in n.lower()]
    party_ids = [c.id for c in db.query(CustomField.id).filter(CustomField.group_id == group_id,
                                                                 CustomField.label_name.in_(_CONSIGNEE_LABELS)).all()]
    if party_ids:
        esc = term.replace("%", r"\%").replace("_", r"\_")
        # Names STARTING with what was typed first, then names containing it - two lookups, so
        # an alphabetical cut-off can never push "FLEXTRONICS" behind "AFLEX HOSE".
        for pattern in (esc + "%", "%" + esc + "%"):
            for (name,) in (db.query(_Ref.resolved_value).filter(*party_owner_filter_any(db, party_ids),
                                                                _Ref.resolved_value.ilike(pattern))
                            .distinct().order_by(_Ref.resolved_value).limit(limit).all()):
                if name and name.strip():
                    found.append(name.strip())
    # Names starting with what was typed first, then the rest - each once.
    uniq = list(dict.fromkeys(found))
    uniq.sort(key=lambda n: (not n.lower().startswith(low), n.lower()))
    return uniq[:limit]


@router.get("/template-groups/{group_id}/composite-party")
def composite_party(
    group_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """What the Combined Description picker is called on THIS template - "ERP Importer" on the
    imports, "ERP Exporter" on the exports - and who already has a saved format. The name comes
    from the template's own ERP Excel column for "ERP Consignee Name" (Importer / Exporter_Name),
    else that field's display label - never a hardcoded import/export rule."""
    group = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.id == group_id).first()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    from app.models.custom_field import CustomField

    word = ""
    for plan in ((group.excel_config or {}).get("sheets") or []):
        for col in plan.get("columns") or []:
            if not word and str(col.get("field") or "").split("@@")[0] in _CONSIGNEE_LABELS and col.get("header"):
                word = re.sub(r"[_\s]+", " ", str(col["header"])).strip()
    if not word:
        cf = db.query(CustomField).filter(CustomField.group_id == group_id,
                                          CustomField.label_name.in_(_CONSIGNEE_LABELS)).first()
        word = ((cf.display_label if cf else "") or "").replace("ERP", "").strip() or "Consignee"
    word = re.sub(r"\s*name$", "", word, flags=re.I).strip() or word
    if _rekey_composite_defaults(db, group_id):
        db.commit()
    return {"label": f"ERP {word.title()}", "configured": _composite_saved_parties(db, group_id)}


@router.get("/template-groups/{group_id}/composite-branches")
def composite_branches(
    group_id: str,
    consignee: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """The Combined Description screen's Branch list for one ERP importer / exporter: its active
    branches from ERP Master Data (the "ERP Importer Address / Branch Code" reference rows), plus
    any branch a format is already saved for, and which of them have a saved format ("" = the
    All branches format)."""
    from app.core.reference_cache import normalize_key
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
    from app.models.custom_field import CustomField
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    group = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.id == group_id).first()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    name = (consignee or "").strip()
    if not name:
        return {"branches": [], "configured": []}
    branch_cf = db.query(CustomField).filter(CustomField.group_id == group_id,
                                             func.lower(CustomField.label_name) == _BRANCH_LABEL).first()
    branches: dict[str, str] = {}
    if branch_cf is not None:
        for r in (db.query(Ref.resolved_value).filter(*party_owner_filter(db, branch_cf.id),
                                                      Ref.match_value_1 == normalize_key(name),
                                                      Ref.is_active.is_(True)).all()):
            if (r.resolved_value or "").strip():
                branches.setdefault(normalize_key(r.resolved_value), r.resolved_value.strip())
    cf_ids = [c.id for c in db.query(CustomField.id).filter(CustomField.group_id == group_id,
                                                              CustomField.kind == "composite").all()]
    configured: set[str] = set()
    if cf_ids:
        for r in db.query(CompositeFieldConsigneeDefault.branch_key).filter(
                CompositeFieldConsigneeDefault.custom_field_id.in_(cf_ids),
                CompositeFieldConsigneeDefault.consignee_key == name).all():
            key = (r.branch_key or "").strip()
            configured.add(key)
            if key:
                branches.setdefault(normalize_key(key), key)
    return {"branches": sorted(branches.values(), key=str.upper), "configured": sorted(configured)}


class CompositeExtraSet(BaseModel):
    """One MORE format, for a different stretch of the job's product lines.

    Set 1 lives in the parent payload's own pieces/separators, because it is the one that
    becomes the consignee's remembered format. These are extras: they apply to the open job
    and nowhere else, which is forced by what they are keyed on. A line RANGE is positional,
    and positions do not survive to the next job - lines 1-3 of a four-line job are different
    products from lines 1-3 of a thirty-six-line one, so "rows 1-3 get this format" is not a
    statement that can be remembered about a consignee at all.
    """
    pieces: list[str | dict[str, str]]
    separators: list[str] = []
    # Required, unlike Set 1's: an extra set with no range of its own has nothing to apply to.
    row_indexes: list[int]


class CompositeFieldConfigUpdate(BaseModel):
    consignee: str
    # The importer's ERP branch this format is for. "" (every caller before this existed) =
    # All branches.
    branch: str = ""
    label_name: str = "Combined Description"
    pieces: list[str | dict[str, str]]
    separators: list[str] = []
    # Set when saved from inside an open job (rather than a standalone configuration screen) -
    # that job is recomputed immediately with exactly what was just saved, and its updated
    # field values are returned, so the change is visible right away without a second request.
    job_id: str | None = None
    # job_id only: apply the new format to ONLY these line numbers of that job (1-based, as
    # the operator counts products on screen). Empty/None applies to every line, which is the
    # behaviour every caller had before this existed.
    row_indexes: list[int] | None = None
    # Sets 2, 3, ... - each its own format over its own lines of THIS job. Empty (every caller
    # before this existed) behaves exactly as before.
    extra_sets: list[CompositeExtraSet] = []


class CompositeFieldConfigSaveResult(BaseModel):
    field_values: list[JobFieldValueOut] | None = None


@router.put("/template-groups/{group_id}/composite-field-config", response_model=CompositeFieldConfigSaveResult)
def save_composite_field_config(
    group_id: str,
    payload: CompositeFieldConfigUpdate,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_write_access(OPERATOR, MANAGER, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2)),
) -> CompositeFieldConfigSaveResult:
    """Saves a Combined Description format directly against a consignee - the Combined
    Description Configuration screen's own Save & Apply, independent of any one job. The
    latest save always replaces what this consignee already had: a deliberate admin action,
    not an incidental edit made while working a job, so no confirmation step applies here (see
    CompositeFieldConsigneeDefault's own docstring).

    composite_source_labels/composite_separators on the CustomField itself stay the
    template-wide GENERIC fallback for a consignee who has never been configured - updated on
    every save here too, same as before this screen existed.

    Deliberately narrow otherwise: this never touches kind, prompts, hardcoded_value, or any
    other admin-only config - only composite_source_labels/composite_separators (and
    per_row/kind/label_name on first creation).
    """
    from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
    from app.models.custom_field import CustomField

    group = scoped_query(db, TemplateGroup, scope).filter(TemplateGroup.id == group_id).first()
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    consignee_key = payload.consignee.strip()
    if not consignee_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick an ERP importer / exporter.")
    label = payload.label_name.strip()
    if not label:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give the field a label.")
    if not payload.pieces:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose at least one piece to combine.")
    for piece in payload.pieces:
        if isinstance(piece, dict) and not (piece.get("fixed") or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A fixed-value piece cannot be empty.")

    # Every set is checked BEFORE a single one is written. A job left half-reformatted - some
    # lines in the new shape, some in the old, no message saying which - is worse than a save
    # that was refused outright.
    for n, extra in enumerate(payload.extra_sets, start=2):
        if not extra.pieces:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"Set {n} has no fields in it.")
        for piece in extra.pieces:
            if isinstance(piece, dict) and not (piece.get("fixed") or "").strip():
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                    detail=f"Set {n}: a fixed-value piece cannot be empty.")
        if not extra.row_indexes:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"Set {n} has no product lines to apply to.")

    # Two sets both claiming the same line have no defined answer for it, so this refuses
    # rather than letting the later one quietly win - exactly the rule the Bulk Update PQU
    # screen already applies to its own ranges, so the two screens behave alike.
    claimed: dict[int, int] = {}
    all_sets = [(1, payload.row_indexes or [])] + [
        (n, e.row_indexes) for n, e in enumerate(payload.extra_sets, start=2)
    ]
    for set_no, rows_for_set in all_sets:
        for r in rows_for_set:
            if r in claimed and claimed[r] != set_no:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(f"Set {claimed[r]} and set {set_no} both cover product line {r}. "
                            "Give each set its own lines."))
            claimed[r] = set_no
    separators = (list(payload.separators) + [""] * len(payload.pieces))[:len(payload.pieces)]

    composite_rows = (
        db.query(CustomField)
        .filter(CustomField.group_id == group_id, CustomField.kind == "composite",
                CustomField.per_row.is_(True))
        .all()
    )
    cf = next((c for c in composite_rows if c.label_name == label), None) or (
        composite_rows[0] if composite_rows else None
    )
    created = cf is None
    if cf is None:
        cf = CustomField(
            tenant_id=group.tenant_id, group_id=group_id,
            label_name=label, kind="composite", per_row=True,
        )
        db.add(cf)
    if any(isinstance(p, str) and p == cf.label_name for p in payload.pieces):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A field cannot combine itself.")
    # The format is saved for THIS ERP importer / exporter only (the row below). The template's
    # own format - what every party with no saved format gets (4S: the description only) - is
    # set only when the field is created here; saving for one party used to overwrite it for all.
    if created:
        cf.composite_source_labels = payload.pieces
        cf.composite_separators = separators
    db.flush()  # cf.id must exist (a brand-new field) before it can be a foreign key below.

    branch_key = (payload.branch or "").strip()[:255]
    default_row = _pick_party_format(db, cf.id, consignee_key, branch_key, exact=True)
    if default_row is None:
        default_row = CompositeFieldConsigneeDefault(
            tenant_id=group.tenant_id, custom_field_id=cf.id, consignee_key=consignee_key,
            branch_key=branch_key, source_labels=payload.pieces, separators=separators,
        )
        db.add(default_row)
    else:
        default_row.source_labels = payload.pieces
        default_row.separators = separators
    default_row.updated_by_name = (user.full_name or user.email or "")[:255]

    db.commit()
    db.refresh(cf)

    if not payload.job_id:
        return CompositeFieldConfigSaveResult(field_values=None)
    job = _load_job(db, payload.job_id, scope, user)
    only = {int(n) for n in payload.row_indexes} if payload.row_indexes else None
    values = _recompute_per_row_custom_field(
        db, job, cf, composite_pieces_override=payload.pieces,
        composite_separators_override=separators,
        only_row_indexes=only,
    )
    # Sets 2, 3, ... in order. Each writes only its own lines and leaves every other line
    # exactly as it found it, so running them one after another is safe - the ranges were
    # already proved not to overlap above. The LAST call's return is used because each one
    # reports the field's full current state, not just the lines it touched.
    for extra in payload.extra_sets:
        extra_separators = (list(extra.separators) + [""] * len(extra.pieces))[:len(extra.pieces)]
        values = _recompute_per_row_custom_field(
            db, job, cf, composite_pieces_override=extra.pieces,
            composite_separators_override=extra_separators,
            only_row_indexes={int(n) for n in extra.row_indexes},
        )
    return CompositeFieldConfigSaveResult(field_values=values)


@router.post("/jobs/{job_id}/marks/{mark_id}/recompute", response_model=list[JobFieldValueOut])
def recompute_mark(
    job_id: str,
    mark_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> list[JobFieldValueOut]:
    """Backfill ONE mark's value(s) on ONE already-extracted job, from its own already-
    uploaded document(s) — nothing else on the job is touched. Companion to
    recompute_custom_field (see there for why this exists): a mark's prompt was tightened
    AFTER a job was already extracted — excluding a freight forwarder that had been wrongly
    read as the real shipper/consignee, say — and re-running /extract to pick up that fix
    would rewrite every OTHER field on the job and reset every approval too.

    One value per uploaded FILE in this mark's own document slot (a slot holding three
    invoices gets three separate recomputed values, same as a fresh extraction would),
    each written to that file's own JobFieldValue row. Reuses get_page_ocr's own on-disk
    cache — cheap, no fresh Document AI call unless that cache is genuinely missing.

    Line-item (is_multi_value) marks are not supported here: recomputing one column of a
    table on its own would misalign the row it belongs to against its siblings.
    """
    job = _load_job(db, job_id, scope, user)
    mark = db.get(FieldMark, mark_id)
    if mark is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mark not found")
    tdoc = db.get(TemplateDocument, mark.document_id)
    if tdoc is None or tdoc.group_id != job.group_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mark not found on this job's template.")
    if mark.is_multi_value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Line-item marks can't be recomputed individually — it would misalign the table's rows.")

    jdocs = (db.query(JobDocument)
             .filter(JobDocument.job_id == job.id, JobDocument.template_document_id == tdoc.id)
             .order_by(JobDocument.file_index).all())
    uploaded = [d for d in jdocs if d.file_path]
    if not uploaded:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This job has no uploaded document in that slot.")

    # Read once, up front - mirrors run_extraction's own reasoning: this endpoint backfills
    # "same as a fresh extraction would" (its own docstring), so a job originally extracted
    # under the vision engine must recompute under that same engine too, not silently fall
    # back to the old one and disagree with the rest of the job.
    extraction_engine = get_extraction_engine(db)
    vision_engine_model = get_settings().vision_engine_model
    custom_filter_texts = get_active_custom_filter_texts(db)
    results: list[JobFieldValueOut] = []
    for jd in uploaded:
        parts: list[str] = []
        tokens_by_page: dict[int, list[dict]] = {}
        for page in range(1, jd.page_count + 1):
            try:
                page_ocr = get_page_ocr(_job_doc_dir(jd.id), page)
                parts.append(
                    (get_settings().structure_engine_enabled and page_ocr.get("structured_text"))
                    or page_ocr.get("layout_text")
                    or page_ocr.get("text", "")
                )
                if page_ocr.get("tokens"):
                    tokens_by_page[page] = page_ocr["tokens"]
            except Exception:  # noqa: BLE001
                logger.exception("OCR unavailable for job doc %s page %d during mark recompute", jd.id, page)
        kept, dropped_pages = filter_pages_with_custom(parts, custom_filter_texts, tdoc.name)
        ocr_text = "\n".join(kept)
        tokens = [(p, tokens_by_page[p]) for p in range(1, len(parts) + 1)
                  if p not in dropped_pages and p in tokens_by_page]
        if getattr(jd, "source_kind", "pdf") == "excel":       # read from the sheet's cells
            ocr_text, tokens = _excel_sheet_text(jd), []

        # Same "deliberate engine choice" vs. "OCR genuinely found nothing" distinction as
        # run_extraction - see its own comment for why model_override stays None in the
        # fallback case.
        engine_forces_vision = (reads_page_images(extraction_engine)
                                and getattr(jd, "source_kind", "pdf") != "excel")
        used_vision = engine_forces_vision or not ocr_text.strip()
        model_override = vision_engine_model if engine_forces_vision else None
        second: dict[str, tuple[str, str]] = {}
        if not used_vision:
            extracted = extract_document_fields(ocr_text, [field_spec(mark)], tenant_id=job.tenant_id)
        else:
            image_paths = [_job_doc_dir(jd.id) / "pages" / f"page_{p}.png" for p in range(1, jd.page_count + 1)]
            image_paths = [p for p in image_paths if p.exists()]
            extracted = extract_document_fields_from_images(
                image_paths, [field_spec(mark)], model=model_override, tenant_id=job.tenant_id)
            # Same "copy exactly from the PDF text" read as run_extraction does.
            if (engine_forces_vision and getattr(mark, "copy_from_pdf_text", False)
                    and not mark.is_multi_value and _typed_pdf(jd, ocr_text)):
                exact = extract_exact_from_pdf_text(
                    image_paths, [field_spec(mark)], ocr_text, model=model_override,
                    tenant_id=job.tenant_id)
                if str(exact.get(mark.label_name) or "").strip():
                    extracted = {**extracted, mark.label_name: str(exact[mark.label_name]).strip()}
            elif (engine_forces_vision and getattr(mark, "copy_from_pdf_text", False)
                    and not mark.is_multi_value):
                specs = scan_second_read.specs_for([field_spec(mark)])
                if specs:
                    extracted = dict(extracted)
                    second = scan_second_read.check(
                        extracted, specs,
                        scan_second_read.pictures(_job_doc_dir(jd.id), _original_of(jd), image_paths),
                        read=extract_document_fields_from_images, model=model_override,
                        other_model=get_settings().second_read_model, tenant_id=job.tenant_id,
                        where=f"job doc {jd.id} ({tdoc.name})", one_page=len(image_paths) == 1,
                        costly=(costly := []))
                    if costly:
                        scan_second_read.bill_costly_reads(db, job, [jd.id])
                    scan_second_read.clean_up(_job_doc_dir(jd.id))
        val = settle_day_month(
            mark.label_name, extracted.get(mark.label_name), received_day(job.created_at),
            own_number({fv.label_name: fv.value for fv in db.query(JobFieldValue).filter(
                JobFieldValue.job_document_id == jd.id, JobFieldValue.row_index.is_(None)).all()}))
        raw_val = val
        if mark.is_target_value and val:
            from app.core.reference_cache import lookup_reference

            resolved = lookup_reference(db, mark_id=mark.id, match_values=[val],
                                        fuzzy=getattr(mark, "fuzzy_match", False))
            val = resolved or None
        found = locate_value_bbox(tokens, val) if val else None

        existing = (db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.mark_id == mark.id,
                            JobFieldValue.job_document_id == jd.id, JobFieldValue.row_index.is_(None))
                    .first())
        if existing is None:
            existing = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, mark_id=mark.id,
                                     template_document_id=tdoc.id, job_document_id=jd.id,
                                     label_name=mark.label_name)
            db.add(existing)
        # Synced on every recompute, not just at creation — see the identical comment in
        # recompute_custom_field.
        existing.label_name = mark.label_name
        existing.extracted_value = val
        existing.target_value_raw = raw_val if mark.is_target_value else None
        if mark.label_name in second and val:
            existing.value_source, existing.source_note = second[mark.label_name]
        elif existing.value_source in (scan_second_read.SOURCE, scan_second_read.UNSURE):
            existing.value_source, existing.source_note = None, None
        from app.core.invoice_date_by_bl import is_invoice_date, safe_apply as _dates_by_bill

        if is_invoice_date(mark.label_name):
            _dates_by_bill(db, job, tdoc.group.mode)
        existing.found_page = found[0] if found else None
        existing.found_x = found[1] if found else None
        existing.found_y = found[2] if found else None
        existing.found_width = found[3] if found else None
        existing.found_height = found[4] if found else None
        db.commit()
        db.refresh(existing)
        results.append(JobFieldValueOut(
            id=existing.id, mark_id=existing.mark_id, template_document_id=existing.template_document_id,
            document_name=tdoc.name, label_name=existing.label_name,
            extracted_value=existing.extracted_value, corrected_value=existing.corrected_value,
            value=existing.value, is_custom=False, job_document_id=existing.job_document_id,
            found_page=existing.found_page, found_x=existing.found_x, found_y=existing.found_y,
            found_width=existing.found_width, found_height=existing.found_height,
            mandatory=bool(mark.ask_operator_required),
            full_width=bool(mark.full_width),
            quarter_width=bool(mark.quarter_width),
            third_width=bool(mark.third_width),
            multiline=bool(mark.multiline),
            date_picker=bool(mark.date_picker),
            date_format=mark.date_format,
            field_order=mark.field_order,
        ))
    return results


@router.post("/jobs/{job_id}/recompute-doc-sets")
def recompute_doc_sets(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Re-run ONLY the invoice/packing-list pairing (app/core/doc_sets.py) on an already-
    extracted job, using the field values it already has. No OCR, no AI call, and no actual
    extracted or corrected value is touched — only set_index, on the job's own documents and
    field values.

    Built to recover a job whose pairing went wrong before a doc_sets.py fix landed (the
    single-file-per-slot bug: a lone invoice and a lone packing list whose own "Invoice No"
    fields happened to read differently got split into two fake sets, so every Invoice-vs-
    Packing-List cross-check compared a real value against nothing on the other side) —
    without the cost and risk of a full /extract re-run, which would rewrite every field and
    discard any correction an operator already made.
    """
    from app.core.doc_sets import assign_sets, describe_sets, pairing_key

    job = _load_job(db, job_id, scope, user)
    group = db.get(TemplateGroup, job.group_id)
    docs = (db.query(JobDocument).filter(JobDocument.job_id == job.id)
            .order_by(JobDocument.file_index).all())
    docs_by_tdoc: dict[str, list[JobDocument]] = {}
    for d in docs:
        docs_by_tdoc.setdefault(d.template_document_id, []).append(d)

    field_values = (db.query(JobFieldValue)
                    .filter(JobFieldValue.job_id == job.id, JobFieldValue.job_document_id.isnot(None))
                    .all())
    per_file: dict[str, dict[str, str]] = {}
    for fv in field_values:
        val = (fv.corrected_value or fv.extracted_value or "").strip()
        if val:
            per_file.setdefault(fv.job_document_id, {}).setdefault(fv.label_name, val)

    paired_files = [
        {
            "id": d.id,
            "template_document_id": d.template_document_id,
            "file_index": d.file_index,
            "name": d.original_name or f"{tdoc.name} #{d.file_index + 1}",
            # Which slots are per-invoice and which cover the whole job - see
            # doc_sets._pair_orphans_by_source, which must never pull a Bill of Lading or an
            # Air Waybill into one invoice's set.
            "doc_type": tdoc.doc_type,
            "key": pairing_key(per_file.get(d.id, {})),
        }
        for tdoc in group.documents
        for d in docs_by_tdoc.get(tdoc.id, [])
        if d.file_path
    ]
    doc_sets = assign_sets(paired_files)
    for d in docs:
        d.set_index = doc_sets.get(d.id)
    for fv in field_values:
        fv.set_index = doc_sets.get(fv.job_document_id)
    lines = describe_sets(paired_files, doc_sets)
    db.commit()
    return {"ok": True, "pairing": lines}


@router.post("/jobs/{job_id}/dedupe-field-values")
def dedupe_field_values(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Remove duplicate JobFieldValue rows left behind by the _maybe_auto_extract race that
    used to let two near-simultaneous document uploads both start their own run_extraction
    (fixed with an atomic claim - see that function). Two rows sharing the same (mark_id or
    custom_field_id, set_index, row_index) key is never legitimate - exactly one should exist.

    A re-extraction would also clear this, but it wipes every field and any correction an
    operator already typed on top of the duplicate (the top-of-run_extraction delete removes
    corrected_value along with everything else) - this only removes the genuinely extra rows,
    keeping whichever of a pair actually carries a correction.
    """
    job = _load_job(db, job_id, scope, user)
    rows = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id).all()

    # A row_index-based custom field value has no job_document_id (it isn't tied to one
    # uploaded file), so recompute-doc-sets - which can only look up doc_sets by
    # job_document_id - never re-stamps it. If a job's real documents have SINCE been unified
    # onto one set number by that endpoint, a custom field value still labelled with a set
    # number no real document carries anymore is an orphan of the old numbering, not a
    # genuinely separate line - fold it onto the job's one remaining real set before grouping,
    # so it is still recognised as the duplicate it always was. Only ever acts when there is
    # exactly one real set to fold onto - zero ambiguity about which one that is.
    real_sets = {r.set_index for r in rows if r.job_document_id is not None and r.set_index is not None}
    if len(real_sets) == 1:
        (only_real_set,) = real_sets
        for r in rows:
            if (r.job_document_id is None and r.row_index is not None
                    and r.set_index is not None and r.set_index != only_real_set):
                r.set_index = only_real_set

    groups: dict[tuple, list[JobFieldValue]] = {}
    for r in rows:
        key = (r.mark_id, r.custom_field_id, r.set_index, r.row_index)
        groups.setdefault(key, []).append(r)
    removed = 0
    for key, group in groups.items():
        if len(group) <= 1:
            continue
        # A row actually carrying a correction is never the one discarded; between two
        # otherwise identical rows, the lower id is kept - arbitrary, but deterministic, so
        # calling this twice never does anything the first call didn't already do.
        group.sort(key=lambda r: (0 if (r.corrected_value or "").strip() else 1, r.id))
        for extra in group[1:]:
            db.delete(extra)
            removed += 1
    db.commit()
    return {"ok": True, "removed": removed}


@router.get("/jobs/{job_id}/skill-marks")
def job_skill_marks(
    job_id: str,
    db: Session = Depends(get_db),
    scope: TenantScope = Depends(get_tenant_scope),
    user: User = Depends(require_role(OPERATOR, SUPER_ADMIN, TENANT_ADMIN, ADMIN, GK2, MANAGER)),
) -> dict:
    """"Set by skill" on the job screen (2026-12-05): the fields approved skills set in this job's ERP
    Excel (app/core/skill_apply.py - the job itself keeps what was read), with the skill that set each
    one and why, and - once the ERP's final data is in - whether the ERP kept it. Empty when no skill
    set anything (the customer is not switched on, or no skill matched)."""
    from app.api.v1.skills import _origin
    from app.models.skill import SkillJobCheck, SkillRule

    job = _load_job(db, job_id, scope, user)
    rows = (db.query(SkillJobCheck, SkillRule).join(SkillRule, SkillRule.id == SkillJobCheck.rule_id)
            .filter(SkillJobCheck.job_id == job.id, SkillJobCheck.applied.is_(True)).all())
    return {"marks": [{
        "field": c.job_field, "field_display": r.job_field_display or c.job_field,
        "before": c.before_value, "value": c.skill_value, "rule_id": r.id,
        "title": r.title, "plain": r.plain, "origin": _origin(r), "party_name": r.party_name or "",
        "verdict": c.verdict, "final": c.final_value if c.verdict else "",
    } for c, r in sorted(rows, key=lambda x: (x[1].job_field_display or x[0].job_field).casefold())]}
