"""Classification infrastructure shared across every shipping mode's own classifier module
(classifier_sea_import.py, classifier_air_import.py, classifier_sea_export.py,
classifier_air_export.py) - never duplicated, because what lives here either behaves
identically regardless of mode, or runs BEFORE a shipment's own mode is even known.

AIServiceUnavailable is a plain exception type: every mode's own module raises and catches
the SAME class, so a caller never needs to know (or check) which mode's module actually threw
it.

identify_customer/customer_fingerprints/IDENTIFYING_FIELDS decide WHICH TEMPLATE a shipment's
documents belong to, among a tenant's several templates - the step that runs before any
per-document classification, and before this shipment's own shipping mode is even known. It
cannot be split per mode without first knowing the mode, so it stays here, shared.

classifier_module(mode) is how every caller picks which mode's own module actually does the
per-document classification work - see its own docstring below.
"""

import json
import logging
import re

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class AIServiceUnavailable(Exception):
    """The AI call itself could not be completed - quota exhausted, rate limited, a dropped
    connection, a timeout, or a 5xx from the provider - as distinct from a call that DID
    complete and legitimately found nothing.

    A caller building a job from a batch of documents must not treat this the same as "no
    match": recording a permanent negative verdict (no customer identified, no document type
    recognised) here would be wrong twice over - it blocks the message from ever being tried
    again automatically, for a reason that has nothing to do with the message itself and will
    very likely have cleared up by the next poll.
    """


def headed_packing_list_only(text: str | None, lines: int = 3) -> bool:
    """Is this page's own heading a PACKING LIST, and not an invoice too?

    Its first few printed lines say "PACKING LIST" and none of them says "INVOICE". Used by
    every classifier's page-signature step: a packing list's first page repeats the invoice's
    header (invoice no, date, IRN, values), enough invoice words to carry the Invoice keyword
    signature, so it was ALSO placed as an Invoice - a phantom extra invoice. JOB-639C32 (Auto
    CNC, Sea Export, 2026-12-04). A "COMMERCIAL INVOICE CUM PACKING LIST" page says INVOICE in
    its heading and keeps both."""
    head = [ln.strip().upper() for ln in (text or "").splitlines() if ln.strip()][:lines]
    for n, line in enumerate(head):
        if "PACKING LIST" in line:
            # Only the heading counts: the lines up to and including "PACKING LIST". A field
            # label further down ("Invoice No : ...") is the header the page repeats, not a title.
            return not any("INVOICE" in ln for ln in head[:n + 1])
    return False


# The page-image reader's own call also says what the page is TITLED (no extra call). A scanned
# "EXPORT INVOICE CUM PACKING LIST" has no text layer under OCR_ENGINE=pdftext, so the keyword
# signature never sees it; the printed title is what tells the reader it is both documents.
# Schwing Stetter, 4S Sea Export, 18-19 Dec 2026 (JOB-B6AB28, JOB-6A8428): Invoice only, the
# Packing List slot stayed empty and the job went to Missing Documents.
PAGE_TITLE_QUESTION = (
    ' Also return "title": the document title printed at the top of this page, word for word '
    '(for example "COMMERCIAL INVOICE", "PACKING LIST", "EXPORT INVOICE CUM PACKING LIST"). '
    'Use "" when the page prints no title of its own.'
)

# "Invoice No", "Inv. Date", "Invoice 85908670" - a title REFERRING to an invoice, not naming
# the page one ("PACKING LIST - INVOICE NO 123" is a packing list only).
_INVOICE_REFERENCE = re.compile(
    r"\binv(?:oice)?\b\.?\s*(?:no\b|number|num\b|date|dt\b|ref|#|[:#]?\s*\d)", re.IGNORECASE)


# ---- Pages a template keeps but never reads (TemplateGroup.unread_page_titles) ------------------
#
# A pharma pack (Aurobindo -> Northstar, "Sea/Air Export Pharma", SIT 21 Dec 2026) carries the
# commercial INVOICE and, beside it, the GST "EXPORT INVOICE" (Original / Duplicate / Triplicate)
# and sometimes a "TAX INVOICE". They print the same invoice number and the same goods, so both
# went into the Invoice slot and every invoice was read twice (JOB-AC7397). No prompt can stop
# it: the keyword step puts any page with invoice words into the Invoice slot, whatever the AI
# said. The customer wants them kept on the job and nothing read from them - like the
# Caterpillar annexure (page_filter.repeated_annexure_pages), but here they are whole files.
#
# So a page whose own printed title is one of the template's unread titles is taken out of
# every slot claim after classification. It stays on the job in Unclassified, headed
# "Not read: <title>", and is never extracted. Empty list (every template) = nothing changes.
UNREAD_LABEL_PREFIX = "Not read: "
_TITLE_SIDECAR = ".title.txt"
# Only a page's own heading counts - its first few printed lines, never a word further down.
_UNREAD_HEADING_LINES = 3


def remember_page_title(image_path, title) -> None:
    """Keep the title the page-image reader saw beside the page picture (page_3.png.title.txt),
    "" when it saw none - so withhold_unread_title_pages can use it after classification,
    also for a scan with no text and a page no slot claimed. Never raises."""
    if image_path is None:
        return
    try:
        from pathlib import Path

        Path(f"{image_path}{_TITLE_SIDECAR}").write_text(str(title or "").strip()[:160], encoding="utf-8")
    except Exception:  # noqa: BLE001 - a sidecar is a convenience, never a failure
        pass


def _page_title_read(image_path) -> str | None:
    """The title remember_page_title kept for this page; None when nothing was kept."""
    if image_path is None:
        return None
    try:
        from pathlib import Path

        p = Path(f"{image_path}{_TITLE_SIDECAR}")
        return p.read_text(encoding="utf-8").strip() if p.exists() else None
    except Exception:  # noqa: BLE001
        return None


def _norm_title(text: str | None) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", str(text or "").upper()).split())


def unread_title(text: str | None, titles: list[str] | None) -> str | None:
    """Which of `titles` this printed title IS - the same words, or starting with them
    ("EXPORT INVOICE - ORIGINAL FOR RECIPIENT"). "INVOICE" is not "EXPORT INVOICE", and
    "TAX INVOICE NO: 123" is not a title (a reference to one, under a different heading)."""
    got = _norm_title(text)
    # "EXPORT INVOICE CUM PACKING LIST" is the combined document, not the export invoice - read it.
    if not got or title_is_invoice_and_packing_list(text):
        return None
    for t in titles or []:
        want = _norm_title(t)
        if not want:
            continue
        if got == want:
            return str(t).strip()
        if got.startswith(want + " "):
            # "TAX INVOICE NO 123" / "EXPORT INVOICE DATE" is a field label, not a page title.
            if got[len(want):].split()[0] not in _FIELD_LABEL_WORDS:
                return str(t).strip()
    return None


_FIELD_LABEL_WORDS = {"NO", "NUMBER", "NUM", "DATE", "DT", "REF"}


_TERMS_PAGE = {"TERMS AND CONDITIONS", "TERMS CONDITIONS", "GENERAL TERMS AND CONDITIONS"}


def names_invoice(text: str | None) -> bool:
    """Does this title or line call the page an invoice? "Invoice No 123" only refers to one."""
    return bool(re.search(r"\binvoice\b", _INVOICE_REFERENCE.sub(" ", str(text or "")), re.IGNORECASE))


def title_kind(title: str | None) -> str | None:
    """"invoice" or "packing" - what the printed title says the page is; None when it names neither, or both."""
    invoice = names_invoice(title)
    packing = bool(re.search(r"\bpacking\s*(?:list|slip)\b", str(title or ""), re.IGNORECASE))
    return None if invoice == packing else "invoice" if invoice else "packing"


def page_titles(path_by_page: dict) -> dict[int, str | None]:
    """{page: the title the page-image reader saw} for a file's page pictures."""
    return {n: _page_title_read(path) for n, path in path_by_page.items()}


def _is_the_only_invoice(files: list[dict], claims_per_file: list[list[dict]],
                         found: dict[int, dict[int, str]]) -> tuple[dict[int, set[int]], set]:
    """({file index: pages} titled like "EXPORT INVOICE" that must be read after all, their slots): the mail has no
    other invoice.

    The setting is there because such a page repeats the commercial invoice beside it. JOB-1E8DBD (Rane, 31 Dec 2026):
    the EXPORT INVOICE was the commercial invoice, the only page with the price and the currency; it was left out,
    a rupee sheet with no title took the Invoice slot and the ERP refused the job. A TAX INVOICE (rupees, GST) never
    comes back. A claimed page that calls itself an invoice, in its title or its text, is another invoice, and one
    nobody looked at may be: then nothing changes; nor when these files join a job that has its invoice already
    ("job_has_invoice", set by the upload)."""
    if any(f.get("job_has_invoice") for f in files):
        return {}, set()
    back = {i: {n for n, t in pages.items() if "INVOICE" in _norm_title(t).split() and "TAX" not in _norm_title(t).split()}
            for i, pages in found.items()}
    keys = {c.get("key") for i, pages in back.items() for c in claims_per_file[i] if pages & set(c.get("pages") or [])}
    if not keys:
        return {}, set()
    for i, f in enumerate(files[:len(claims_per_file)]):
        texts, images = f.get("kept_pages") or [], dict(f.get("page_images") or [])
        for n in {n for c in claims_per_file[i] if c.get("key") in keys for n in (c.get("pages") or [])}:
            if n in found.get(i, {}):
                continue
            title, text = _page_title_read(images.get(n)), (texts[n - 1] or "") if n <= len(texts) else ""
            if title is None and not text.strip():
                return {}, set()
            if any(names_invoice(t) for t in (title or "", *text.splitlines())):
                return {}, set()
    return {i: pages for i, pages in back.items() if pages}, keys


def withhold_unread_title_pages(files: list[dict], claims_per_file: list[list[dict]],
                                titles: list[str] | None) -> dict[int, dict[int, str]]:
    """Take every page titled with one of the template's unread titles out of every claim.

    `files` / `claims_per_file` are assign_documents_detailed's input and output (pages in the
    file's KEPT numbering). A page counts when the title the page-image reader saw
    (remember_page_title) or one of its first printed lines is an unread title; a page printing
    no title of its own straight after such a page continues it, and so does its "Terms and
    Conditions" page or one printing "4 of 4" after "3 of 4" (JOB-B8BAD4). Changes `claims_per_file` in
    place and returns {file index: {page: title}} so the caller can head those pages
    "Not read: <title>" in Unclassified and cut them out of the file it places."""
    from app.core import page_counter

    wanted = [t for t in (titles or []) if _norm_title(t)]
    held: dict[int, dict[int, str]] = {}
    if not wanted:
        return held
    found: dict[int, dict[int, str]] = {}
    for i, f in enumerate(files):
        if i >= len(claims_per_file):
            break
        texts = f.get("kept_pages") or []
        images = dict(f.get("page_images") or [])
        count = max(len(texts), max(images) if images else 0)
        pages: dict[int, str] = {}
        prev: str | None = None
        before: tuple[int, int] | None = None
        for n in range(1, count + 1):
            read = _page_title_read(images.get(n))
            counter = page_counter.parse(page_counter.recall(images[n])) if images.get(n) else None
            hit = unread_title(read, wanted) if read else None
            if hit is None and n <= len(texts):
                head = [ln for ln in (texts[n - 1] or "").splitlines() if ln.strip()][:_UNREAD_HEADING_LINES]
                hit = next((h for h in (unread_title(ln, wanted) for ln in head) if h), None)
            if hit is None and prev and read == "":
                hit = prev
            next_of_it = bool(counter and before and counter == (before[0] + 1, before[1]))
            if (hit is None and prev and (next_of_it or _norm_title(read) in _TERMS_PAGE)
                    and not re.search(r"\b(?:invoice|packing)\b", read or "", re.IGNORECASE)):
                hit = prev
            before = counter
            if hit:
                pages[n] = hit
            prev = hit
        if pages:
            found[i] = pages
    back, slots = _is_the_only_invoice(files, claims_per_file, found)
    for i, claims in enumerate(claims_per_file if back else []):
        # The page that had taken the slot is no invoice (nothing on it says so): it goes to Unclassified.
        for c in [c for c in claims if c.get("key") in slots]:
            c["pages"] = [n for n in (c.get("pages") or []) if n in back.get(i, ()) or n in found.get(i, {})]
        claims_per_file[i] = [c for c in claims if c.get("pages") or c.get("key") not in slots]
    for i, pages in back.items():
        logger.info("classify %s: page(s) %s are read after all - the mail has no other invoice than %s",
                    files[i].get("name"), sorted(pages), sorted({found[i][n] for n in pages}))
        found[i] = {n: t for n, t in found[i].items() if n not in pages}
    for i, pages in found.items():
        if not pages:
            continue
        f = files[i]
        held[i] = pages
        kept = []
        for c in claims_per_file[i]:
            left = [p for p in (c.get("pages") or []) if p not in pages]
            if left:
                kept.append({**c, "pages": left})
        claims_per_file[i] = kept
        logger.info("classify %s: page(s) %s kept but not read - titled %s (template setting)",
                    f.get("name"), sorted(pages), sorted(set(pages.values())))
    return held


def title_is_invoice_and_packing_list(title: str | None) -> bool:
    """Does a page's printed title name it BOTH an invoice and a packing list - "EXPORT INVOICE
    CUM PACKING LIST", "INVOICE & PACKING LIST", "PACKING LIST CUM INVOICE"? Only the title
    counts, and a mere reference to an invoice in it ("PACKING LIST - INVOICE NO 123") does not."""
    t = _INVOICE_REFERENCE.sub(" ", str(title or ""))
    return bool(re.search(r"\binvoice\b", t, re.IGNORECASE)
                and re.search(r"\bpacking\s*(?:list|slip)\b", t, re.IGNORECASE))


def classifier_module(mode: str | None):
    """Picks the classifier module for this shipment's own shipping mode (see
    app/core/modes.py for the 4 valid values). Each mode has its own fully independent copy of
    the per-document classification pipeline (classify_document, assign_documents_detailed,
    ...) - tuning or fixing one mode's classification can never change another's, by
    construction, since they are not the same code.

    Falls back to Sea Import - the longest-trained, most heavily used module - for a mode with
    no jobs of its own yet (Sea Export / Air Export, as of when this was written) or one that's
    missing/unrecognised, so an unset/unexpected mode never crashes a job outright.
    """
    import importlib

    name = {
        "Sea Import": "classifier_sea_import",
        "Air Import": "classifier_air_import",
        "Sea Export": "classifier_sea_export",
        "Air Export": "classifier_air_export",
    }.get(mode, "classifier_sea_import")
    return importlib.import_module(f"app.core.{name}")


# ---------------------------------------------------------------------------------------------
# WHICH CUSTOMER is this? Decided from the documents' own words, not from who sent the email.
#
# The sender address is a weak signal in real life: a forwarding agent mails on behalf of six
# importers from one address, a customer mails from whatever laptop is to hand, and a new
# customer's first email arrives before anyone has configured an address for them. The documents
# themselves are not vague about it - a Bill of Lading names its consignee, an invoice names its
# buyer - so that is what decides.
# ---------------------------------------------------------------------------------------------

# Fields whose configured value identifies the customer rather than describing the shipment. A
# consignee name, an IE code or an AD code is the same on every job for that customer, which is
# exactly what makes it usable as a fingerprint.
IDENTIFYING_FIELDS = (
    "consignee", "importer", "buyer", "ie_code", "iec", "gstin", "ad_code", "branch",
)


def customer_fingerprints(groups: list[dict]) -> list[dict]:
    """Reduce each candidate customer to the words its documents would carry.

    `groups` items: {"key", "name", "entry_mode", "identifiers": {label: value},
                     "doc_types": [...]}. Returned unchanged apart from dropping any candidate
    with nothing to match on - offering the model a customer it cannot possibly recognise only
    invites a guess.
    """
    out = []
    for g in groups:
        ids = {k: v for k, v in (g.get("identifiers") or {}).items() if str(v or "").strip()}
        if not ids:
            continue
        out.append({**g, "identifiers": ids})
    return out


def identify_customer(mail_subject: str, mail_body: str, doc_texts: list[tuple[str, str]],
                      groups: list[dict]) -> dict:
    """Which customer do these documents belong to?

    Returns {"keys": [...], "reason": str, "evidence": str}. `keys` may be:
      empty      - nothing here names a customer we know
      one        - a confident match
      several    - genuinely ambiguous; the caller decides what to do about it

    Never invents a key: the result is filtered against the candidates given.
    """
    settings = get_settings()
    cands = customer_fingerprints(groups)
    if not settings.openai_api_key or not cands:
        return {"keys": [], "reason": "no candidates with identifying data", "evidence": ""}

    lines = []
    for c in cands:
        ids = "; ".join(f"{k}={v!r}" for k, v in c["identifiers"].items())
        lines.append(f'- key="{c["key"]}" name="{c["name"]}" identified by: {ids}')

    doc_blob = "\n\n".join(
        f"--- DOCUMENT: {name} ---\n{(text or '')[:6000]}" for name, text in doc_texts
    )[:24000]

    instruction = (
        "You are routing incoming shipping documents to the importer they belong to.\n\n"
        "Below are the importers we handle, each with the values that identify it - a consignee "
        "name, an IE code, a GST number, a branch. Read the attached documents and decide which "
        "importer these belong to.\n\n"
        "Rules:\n"
        "1. Decide from the DOCUMENTS. The email's wording is a hint, not evidence.\n"
        "2. The consignee / importer / buyer on a Bill of Lading or invoice is the strongest "
        "signal. A shipper or supplier name is NOT - that is the other end of the shipment.\n"
        "3. Company names vary in writing: 'NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD' and "
        "'Nokia Solutions & Networks India Private Limited' are the same importer. An IE code or "
        "GST number matching is conclusive.\n"
        "4. If the documents do not name any importer on this list, return an EMPTY list. Do not "
        "pick the closest one. A wrong answer files a customs declaration against the wrong "
        "company, which is far worse than no answer.\n"
        "5. If several importers on the list fit equally and nothing in the documents separates "
        "them, return ALL of them rather than choosing.\n\n"
        f"Importers:\n" + "\n".join(lines) + "\n\n"
        f"Email subject: {mail_subject}\n"
        f"Email body:\n{(mail_body or '')[:2000]}\n\n"
        f"{doc_blob}\n\n"
        'Return JSON: {"keys": [...], "reason": "one sentence", '
        '"evidence": "the exact words in the documents that decided it"}'
    )
    try:
        from openai import APIError

        from app.core.llm import create_chat_completion_with_retry

        resp = create_chat_completion_with_retry(
            timeout=60,
            model=settings.openai_model,
            max_tokens=400,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": instruction}],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        valid = {c["key"] for c in cands}
        keys = [k for k in (data.get("keys") or []) if k in valid]
        return {
            "keys": keys,
            "reason": str(data.get("reason") or "")[:400],
            "evidence": str(data.get("evidence") or "")[:800],
        }
    except APIError as exc:
        # Quota exhausted, rate limited, a dropped connection, a 5xx - the documents were
        # never actually read, so this is NOT "no customer identified". See AIServiceUnavailable.
        raise AIServiceUnavailable(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.warning("customer identification failed: %s", exc)
        return {"keys": [], "reason": f"identification failed: {exc}"[:300], "evidence": ""}
