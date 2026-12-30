"""A scan's document number and date: read a second time from the enlarged page (29 Dec 2026).

A typed PDF's numbers are copied from its own text (FieldMark.copy_from_pdf_text). A scan has no text, so its
number and date were read once, from the whole page at 150 dpi, where a character gets lost: MAA/AI/39691 went to
the ERP as J1ST2612W226-N / 23-Dec for a page printing JTST2612W226-N / Dec 25, 39492 as VGT926120058 for
VGTT926120058, 39225 as 0820105654 for 6820105654. invoice_number_check only looks when a packing list disagrees.

       A scanner that writes the text it recognised behind the picture makes a scan look typed, and its mistakes
       were copied as exact: JREXPO992627 for a page printing JREXP0992627 (JOB-C2528A, Canon IJ Scan Utility).
       scanner_text() tells such a PDF; it is read here like any other scan.
WHICH  the same ticked fields ("copy exactly from the PDF text"), on a document read from its pictures without a
       text layer - and of those only document numbers and the document's own date.
HOW    the page's upper half in two enlarged pictures plus the whole page, with the field's own instructions.
         the same as the first reading      -> nothing more is asked (about 9 scans in 10)
         different                          -> the usual model reads the same pictures once more, told neither reading
         both enlarged readings agree       -> that value goes in, shown "to check"
         they do not                        -> the other, costly model reads them too (30 Dec 2026: on 252 scans the
                                               usual model alone put 21 values right and none wrong, but kept
                                               CH20282495 for a page printing CH20262495); its reading decides
         they do not                        -> the first reading stays, shown "to check"
       Never the enlarged reading alone: on 132 production scans of 22-29 Dec it lost a digit of two numbers the
       first reading had right (FT20261216116).
NOT    a number that is altogether different is another number of the page (Microchip's Shipment Number beside its
       Sales Invoice): the first reading stays. The same date with day and month the other way round is the
       same date: document_dates settles those.
Any failure leaves the first reading as it is.
"""
from __future__ import annotations

import logging
import math
import re
import shutil
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from app.core.config import get_settings
from app.core.document_dates import _parse, is_document_date
from app.core.invoice_number_check import _ALIKE, SOURCE, UNSURE, alike, near, norm

logger = logging.getLogger(__name__)

_NUMBER_LABEL = re.compile(r"\b(?:no|number|num)\b\.?\s*$", re.IGNORECASE)
_FOLDER = "second_read"
_LONG_SIDE = 2000               # pixels of an enlarged half page
_NOTE = (
    " IMPORTANT: the first two pictures are the upper left and the upper right part of the page, enlarged; the last "
    "is the whole page. Copy the value character by character from the enlarged picture, keep every repeated "
    "character and every leading zero, and count the characters again before answering.")


def scanner_text(original: Path | None) -> bool:
    """Is the PDF's text what a scanner recognised - invisible, behind a picture of the whole page? A typed
    page's text is drawn. Of 3,799 invoices of 15-29 Dec 2026, 31 are such scans. The first page with text decides."""
    import pymupdf

    if original is None or original.suffix.lower() != ".pdf":
        return False
    try:
        with pymupdf.open(original) as doc:
            for page in doc:
                spans = page.get_texttrace()
                total = sum(len(s["chars"]) for s in spans)
                if total < 50:
                    continue
                hidden = sum(len(s["chars"]) for s in spans if s["type"] == 3 or s.get("opacity", 1) == 0)
                area = abs(page.rect) or 1
                picture = max((abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info()), default=0)
                return hidden >= 0.9 * total and picture >= 0.8 * area
    except Exception:  # noqa: BLE001 - then it counts as typed, as before
        logger.warning("could not look at the text of %s", original, exc_info=True)
    return False


def specs_for(exact_specs: list[dict]) -> list[dict]:
    """The ticked fields this read is for, with the note about the pictures added."""
    return [{**s, "prompt": (s.get("prompt") or "") + _NOTE} for s in exact_specs
            if is_document_date(s.get("label"))
            or _NUMBER_LABEL.search((s.get("label") or "").replace("_", " "))]


def pictures(doc_dir: Path, original: Path | None, page_images: list[Path]) -> list[Path]:
    """The first page's upper half, left and right (overlapping in the middle), enlarged, then the page as it is.
    [] when they cannot be made. Kept beside the page images until clean_up()."""
    import pymupdf

    if not page_images:
        return []
    first = page_images[0]
    out = [doc_dir / _FOLDER / "left.png", doc_dir / _FOLDER / "right.png"]
    if all(p.exists() for p in out):
        return [*out, first]
    try:
        number = int(first.stem.split("_")[-1])
        rendered = len(list(first.parent.glob("page_*.png")))
        source, index = first, 0
        if original is not None and original.suffix.lower() == ".pdf" and original.exists():
            with pymupdf.open(original) as pdf:
                if pdf.page_count == rendered:      # no page was left out, so the numbers are the PDF's own
                    source, index = original, number - 1
        out[0].parent.mkdir(parents=True, exist_ok=True)
        with pymupdf.open(source) as doc:
            page = doc[index]
            r = page.rect
            for path, x0, x1 in ((out[0], 0.0, 0.56), (out[1], 0.44, 1.0)):
                clip = pymupdf.Rect(r.x0 + r.width * x0, r.y0, r.x0 + r.width * x1, r.y0 + r.height * 0.5)
                zoom = _LONG_SIDE / max(clip.width, clip.height)
                page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).save(path)
        return [*out, first]
    except Exception:  # noqa: BLE001 - the first reading stands
        logger.warning("enlarged pictures of %s could not be made", first, exc_info=True)
        clean_up(doc_dir)
        return []


def clean_up(doc_dir: Path) -> None:
    shutil.rmtree(doc_dir / _FOLDER, ignore_errors=True)


def _same_date(a: str, b: str) -> bool:
    x, y = _parse(a), _parse(b)
    if not x or not y:
        return a == b
    p, q = x[0], y[0]
    return p == q or (p.year == q.year and (p.day, p.month) == (q.month, q.day))


def _by_majority(b: str, c: str, a: str) -> str:
    """`b`, with a character that `c` reads as its look-alike (O/0, I/1) taken from the first reading `a` where
    `a` has that place too: two of three."""
    if len(b) != len(c):
        return b
    out = list(b)
    for tag, i0, i1, k0, _k1 in SequenceMatcher(None, _plain(a), _plain(b), autojunk=False).get_opcodes():
        if tag == "equal":
            for i, k in zip(range(i0, i1), range(k0, k0 + i1 - i0)):
                if b[k] != c[k] and a[i] == c[k]:
                    out[k] = c[k]
    return "".join(out)


def _plain(value: str) -> str:
    return value.translate(_ALIKE)


def _agree(label: str, x: str, y: str) -> bool:
    if is_document_date(label):
        return bool(x and y) and _same_date(x, y)
    return bool(norm(x)) and norm(x) == norm(y)


def settle(label: str, first: str | None, second: str | None, third,
           one_page: bool = False) -> tuple[str | None, str | None]:
    """(the value to keep, None / SOURCE / UNSURE). `third()` = the deciding reading, asked only if needed."""
    a, b = (first or "").strip(), (second or "").strip()
    is_date = is_document_date(label)
    if not b:
        # Not on the enlarged page: a later page's value - or, on a document of one page, a date neither
        # enlarged reading can see (an Excel column too narrow prints ########).
        if is_date and a and one_page and not (third() or "").strip():
            return first, UNSURE
        return first, None
    def same(x: str, y: str) -> bool:
        return _agree(label, x, y)

    if is_date:
        if _parse(b) is None:
            return first, None
    else:
        if a and not same(a, b) and not near(norm(a), norm(b)) and not alike(norm(a), norm(b)):
            return first, None          # another number of the page
    if same(a, b):
        return first, None
    c = (third() or "").strip()
    if same(b, c):
        return b, SOURCE
    if same(a, c):
        return first, None
    # O or 0, I or 1: both enlarged readings show the same characters, only a look-alike differs.
    if not is_date and c and alike(norm(b), norm(c)) and not alike(norm(a), norm(c)):
        return _by_majority(b, c, a), SOURCE
    return (first, UNSURE) if a else (first, None)


def check(extracted: dict, specs: list[dict], pics: list[Path], *, read, model: str | None,
          other_model: str, tenant_id: str | None, where: str = "",
          one_page: bool = False, costly: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """Put right in `extracted` what the enlarged page shows otherwise. {label: (value_source, note)} of the
    fields changed or left to check. `read` = extract_document_fields_from_images (or its prefetched twin).
    `costly` gets `where` added when the costly model was asked: its cost is billed (bill_costly_reads)."""
    marks: dict[str, tuple[str, str]] = {}
    if not specs or not pics:
        return marks
    try:
        second = read(pics, specs, model=model, tenant_id=tenant_id) or {}
        asked: dict[str, dict] = {}

        def ask(which: str, name: str | None) -> dict:
            if which not in asked:
                asked[which] = read(pics, specs, model=name, tenant_id=tenant_id) or {}
            return asked[which]

        def third(label: str) -> str | None:
            shown = (second.get(label) or "").strip()
            again = (ask("again", model).get(label) or "").strip()
            if not shown or _agree(label, shown, again):
                return again
            if "other" not in asked and costly is not None:
                costly.append(where)
            return ask("other", other_model).get(label)

        for s in specs:
            label = s["label"]
            now = extracted.get(label)
            value, source = settle(label, now, second.get(label), lambda label=label: third(label),
                                   one_page)
            if source is None:
                continue
            note = (f"read again from the enlarged scan: {value}, was {now or 'empty'}" if source == SOURCE
                    else f"the scan is hard to read ({second.get(label) or 'nothing readable there'}?) - "
                         "check it on the document")
            extracted[label] = value
            marks[label] = (source, note)
            logger.info("%s: %s %s", where, label, note)
    except Exception:  # noqa: BLE001 - a check, never a reason to stop
        logger.warning("%s: second read of the scan failed", where, exc_info=True)
    return marks


def pages_for(reads: int, page_rate: float, read_cost: float) -> int:
    """The pages that cover `reads` readings by the costly model at this customer's price of a page: at least one."""
    if reads <= 0 or read_cost <= 0:
        return 0
    return max(1, math.ceil(round(reads * read_cost / page_rate, 6))) if page_rate > 0 else 1


def bill_costly_reads(db, job, job_document_ids: list[str]) -> int:
    """Owner's rule (30 Dec 2026): when the costly model had to read a scan, pages are added to that job to cover it,
    whatever the customer pays for a page. Extra to its own papers, so counted with the rerun pages. A document is
    billed for this once, however often it is read. Returns the pages added. Does not commit."""
    from app.core.billing import record_billable_pages
    from app.models.addon_usage import SCAN_READ, AddonUsage
    from app.models.tenant_billing_config import TenantBillingConfig

    try:
        with db.begin_nested():         # billing must never break the reading it follows
            ids = set(job_document_ids)
            ids -= {ref for (ref,) in db.query(AddonUsage.ref).filter(
                AddonUsage.kind == SCAN_READ, AddonUsage.ref.in_(ids))}
            config = db.query(TenantBillingConfig).filter(TenantBillingConfig.tenant_id == job.tenant_id).first()
            rate = float(config.cargora_tier1_rate_per_page if config is not None else 2.5)
            pages = pages_for(len(ids), rate, get_settings().second_read_cost_inr)
            if pages:
                now = datetime.now(timezone.utc)
                db.add_all([AddonUsage(tenant_id=job.tenant_id, kind=SCAN_READ, ref=ref, quantity=1, used_at=now)
                            for ref in sorted(ids)])
                record_billable_pages(db, job, pages, is_rerun=True)
                logger.info("job %s: %d page(s) added for %d scan(s) the costly model read", job.reference, pages,
                            len(ids))
        return pages
    except Exception:  # noqa: BLE001
        logger.exception("job %s: pages for the costly model's readings not recorded", job.reference)
        return 0
