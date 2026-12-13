"""Skills from Checklists, step 3 (compare) - the checklist saved at job entry set beside the latest checklist,
field by field. PDF against PDF only.

  At entry  the Live IMPEX checklist PDF the robot generated and saved right after it created the job (the job's
            ERP files, "ERP Checklist" - app/core/checklist_compare.py:saved_checklist). A job without one cannot be
            compared. The Excel sheet is used only to create the job and is never read here.
  Latest    the latest checklist PDF (one uploaded by hand wins over the one the robot downloaded).
  Reading   EVERY page is read. The pages are split into parts the same way on both checklists - invoice k of A with
            invoice k of B (a Live IMPEX checklist starts each invoice on a page printing "Invoice k / n"), the
            shared tables after the invoices (duty, manufacturer, general details) going with each part; a short
            checklist is one part. ONE AI call per part reads both checklists into the same template fields (the
            fields the template's ERP map fills, with their screen labels and ERP columns), so both are read the
            same way. The supporting-documents list and the declarations are not read. Two PDFs with the same text
            are the same: no AI call, no difference.
  Other     the same call also lists every other value printed differently on A and B that the template does not
            fill (a duty notification, an SVB reference, a party reference...), so nothing the team changed is
            skipped. Kept apart in diff["other"]; a value is kept only when it is really printed on its checklist.
            "amount" = a duty amount or total that only follows from another change.
  Diff      a field differs when the two checklists show different values. Same meaning written differently (12 =
            12.00, case, spaces) is no difference; "format" = probably the same value written another way;
            "changed" = the team changed the value after entry (a skill may come from it); "added" / "missing" =
            only the latest / only the entry checklist shows a value.

The result is kept on the comparison's job row (ChecklistBatchJob.before_data / after_data / diff), with
diff = {"state": "running" | "done" | "failed", "started": iso, "items": [...], "other": [...], "counts": {...},
"pages": {"entry", "latest", "parts", "split"}} and
before_data.source = "entry_checklist" (a result made the older way, against an Excel, is shown as not compared).
Nothing here runs by itself: a person presses Compare (app/api/v1/checklist_compare.py).
"""
from __future__ import annotations

import base64
import json
import logging
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)

MAX_PAGES = 6            # pages of each checklist read in ONE call; a longer checklist is read in parts
SHARED_IMAGES = 3        # shared tables longer than this go to each part as text only
PARALLEL = 3             # parts read at the same time
DPI = 120
STALE_MINUTES = 15       # a "running" row older than this was cut off (a restart) and may be run again
SOURCE = "entry_checklist"


def after_file(db: Session, row) -> Path | None:
    """The latest checklist of a comparison row: the one uploaded by hand, else the robot's download."""
    from app.core.checklist_latest import latest_path
    from app.models.checklist_compare import ChecklistUpload

    if row.upload_id:
        u = db.get(ChecklistUpload, row.upload_id)
        if u is not None:
            p = Path(get_settings().uploads_dir) / u.path
            if p.exists():
                return p
    if row.latest_status == "done" and row.latest_file and ".." not in row.latest_file.split("/"):
        p = latest_path(row.job_id, row.latest_file)
        if p.exists():
            return p
    return None


def entry_file(job) -> Path | None:
    """The checklist PDF saved when the job was created in the ERP, or None."""
    from app.core.checklist_compare import captured_path, saved_checklist

    name = saved_checklist(job) if job is not None else None
    if not name or ".." in name.split("/"):
        return None
    p = captured_path(job, name)
    return p if p.exists() else None


def file_time(p: Path | None) -> str | None:
    """When a saved file was written (the checklist at entry: when the robot saved it), ISO."""
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat() if p is not None and p.exists() else None


def field_catalog(db: Session, job) -> dict:
    """What the AI reads from both checklists: the fields the template's ERP map fills -
    {"job": [{field, label, column}], "lines": {sheet: {"scope", "fields": [...]}}}."""
    from app.core.erp_learning_map import field_map
    from app.core.erp_rules import effective_config
    from app.models.custom_field import CustomField
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id)
    labels: dict[str, str] = {}
    for m in (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
              .filter(TemplateDocument.group_id == job.group_id).all()):
        if m.display_label and m.label_name not in labels:
            labels[m.label_name] = m.display_label
    for c in db.query(CustomField).filter(CustomField.group_id == job.group_id).all():
        if c.display_label and c.label_name not in labels:
            labels[c.label_name] = c.display_label
    out: dict = {"job": [], "lines": {}}
    seen_job: set[str] = set()
    for e in field_map(effective_config(grp)) if grp is not None and grp.excel_config else []:
        if e["kind"] != "field" or e["field"].startswith("#"):
            continue
        entry = {"field": e["field"], "label": labels.get(e["field"], e["field"]), "column": e["header"]}
        if e["scope"] == "job":
            if e["field"] not in seen_job:
                seen_job.add(e["field"])
                out["job"].append(entry)
        else:
            s = out["lines"].setdefault(e["sheet"], {"scope": e["scope"], "fields": []})
            if all(x["field"] != e["field"] for x in s["fields"]):
                s["fields"].append(entry)
    return out


def _fields_text(catalog: dict) -> list[str]:
    def _line(e: dict) -> str:
        extra = [f'shown as "{e["label"]}"' if e["label"] != e["field"] else "", f'ERP column "{e["column"]}"' if e["column"] else ""]
        extra = [x for x in extra if x]
        return f'- "{e["field"]}"' + (f" ({', '.join(extra)})" if extra else "")

    parts = ["JOB FIELDS (one value each):", *[_line(e) for e in catalog["job"]]]
    for sheet, s in catalog["lines"].items():
        parts += ["", f'LINES "{sheet}" (one row per {s["scope"] or "item"} on the checklist, in the checklist\'s order):',
                  *[_line(e) for e in s["fields"]]]
    return parts


_INVOICE = re.compile(r"Invoice\s+(\d+)\s*/\s*(\d+)")
_CONTENT = ("ITEM DETAILS", "Invoice Detail", "GSTIN Details", "SINGLE WINDOW", "DUTY Details", "END USE",
            "MANUFACTURER NAME", "GENERAL DETAILS")
_SHARED = ("GSTIN Details", "SINGLE WINDOW", "DUTY Details", "END USE INFORMATION", "MANUFACTURER NAME", "GENERAL DETAILS")
_SKIP = ("SUPPORTING DOCUMENTS", "Decl Code", "certify that the above entries are correct")


def page_texts(path: Path) -> list[str]:
    import fitz  # PyMuPDF

    with fitz.open(path) as doc:
        return [doc[i].get_text() for i in range(len(doc))]


def pdf_text(path: Path) -> str:
    return "\n".join(page_texts(path))


def page_plan(texts: list[str]) -> dict:
    """How a checklist's pages split: {"invoices": [[page, ...] per invoice], "shared": [...], "skipped": [...]}.
    Skipped = only the supporting-documents list / the declarations / the signature page. No invoice heading found: one invoice of all
    pages (the shared tables then stay in it)."""
    skipped = [i for i, t in enumerate(texts) if any(m in t for m in _SKIP) and not any(m in t for m in _CONTENT)]
    use = [i for i in range(len(texts)) if i not in skipped]
    starts = [i for i in use if _INVOICE.search(texts[i])]
    if not starts:
        return {"invoices": [use] if use else [], "shared": [], "skipped": skipped}
    first_shared = next((i for i in use if i > starts[-1] and any(m in texts[i] for m in _SHARED)), None)
    end = first_shared if first_shared is not None else len(texts)
    invoices = []
    for k, st in enumerate(starts):
        stop = starts[k + 1] if k + 1 < len(starts) else end
        pages = [i for i in use if (st if k else 0) <= i < stop]
        if k + 1 == len(starts) and first_shared is not None and "ITEM DETAILS" in texts[first_shared]:
            pages.append(first_shared)            # the last invoice's items end on the page the shared tables start
        invoices.append(pages)
    shared = [i for i in use if first_shared is not None and i >= first_shared]
    return {"invoices": invoices, "shared": shared, "skipped": skipped}


def plan_parts(ta: list[str], tb: list[str]) -> tuple[list[dict], str]:
    """The parts both checklists are read in, the same on both: [{"a": pages, "b": pages, "a_text": pages,
    "b_text": pages, "invoice": k | None, "first": bool}], and how they were split ("" one part | "invoice" |
    "pages")."""
    pa, pb = page_plan(ta), page_plan(tb)
    all_a = sorted(sum(pa["invoices"], []) + [i for i in pa["shared"] if i not in sum(pa["invoices"], [])])
    all_b = sorted(sum(pb["invoices"], []) + [i for i in pb["shared"] if i not in sum(pb["invoices"], [])])
    if len(all_a) <= MAX_PAGES and len(all_b) <= MAX_PAGES:
        return [{"a": all_a, "b": all_b, "a_text": [], "b_text": [], "invoice": None, "first": True}], ""
    n = len(pa["invoices"])
    if n >= 2 and n == len(pb["invoices"]):
        pictures = max(len(pa["shared"]), len(pb["shared"])) <= SHARED_IMAGES     # the same way on both checklists
        sa = pa["shared"] if pictures else []
        sb = pb["shared"] if pictures else []
        parts = []
        for k in range(n):
            ia, ib = pa["invoices"][k], pb["invoices"][k]
            parts.append({"a": ia + [i for i in sa if i not in ia], "b": ib + [i for i in sb if i not in ib],
                          "a_text": [i for i in pa["shared"] if i not in sa], "b_text": [i for i in pb["shared"] if i not in sb],
                          "invoice": k + 1, "of": n, "first": k == 0})
        return parts, "invoice"
    # no invoice headings to pair (or the team added / removed an invoice): page windows, A's window i with B's
    wa = [all_a[i:i + MAX_PAGES] for i in range(0, len(all_a), MAX_PAGES)]
    wb = [all_b[i:i + MAX_PAGES] for i in range(0, len(all_b), MAX_PAGES)]
    return [{"a": wa[i] if i < len(wa) else [], "b": wb[i] if i < len(wb) else [], "a_text": [], "b_text": [],
             "invoice": None, "first": i == 0} for i in range(max(len(wa), len(wb)))], "pages"


def _part_catalog(catalog: dict, first: bool) -> dict:
    """Job fields and job-wide lines (containers) are read in the first part only; invoice and item lines in every part."""
    if first:
        return catalog
    return {"job": [], "lines": {k: v for k, v in catalog["lines"].items() if v.get("scope") in ("invoice", "line")}}


def _prompt(catalog: dict, entry_text: str, latest_text: str, *, part: dict | None = None) -> str:
    where: list[str] = []
    if part and part.get("invoice"):
        where = [f"These pages are INVOICE {part['invoice']} of {part['of']} of each checklist, plus the shared tables printed "
                 "after the invoices (they list rows by Inv No / Item No): read ONLY what belongs to invoice "
                 f"{part['invoice']} (its invoice row, its items, and the shared-table rows of Inv No {part['invoice']})."]
    elif part and not part.get("first", True):
        where = ["These are later pages of each checklist: read only the rows printed on these pages."]
    return "\n".join([
        "You get TWO customs checklists printed from the ERP (Live IMPEX) for the SAME job - for an import, the draft "
        "Bill of Entry. CHECKLIST A was printed when the job was created; CHECKLIST B is the latest one, after the team's "
        "work. The images come first for A, then for B; the page images are the truth, the extracted text helps with "
        "exact characters.",
        *where,
        "Read what EACH checklist says for each field below, separately. Rules:",
        "- Copy each value exactly as printed on that checklist (same spelling, codes, units). Do not convert or correct.",
        "- null when that checklist does not show the field at all. Never guess, never copy from the other checklist.",
        "- Numbers as printed, without thousands separators. Dates as printed.",
        "- A notification printed with its serial number (\"009/2025  I1\"): when the list has its own ...SrNo field, the "
        "number goes in the notification field and the serial in the SrNo field; otherwise copy number AND serial "
        "together, exactly as printed - on both checklists the same way.",
        "",
        *(_fields_text(catalog) if catalog["job"] or catalog["lines"] else ["(no template field to read on these pages)"]),
        "",
        "OTHER CHANGES: also list every other value printed DIFFERENTLY on A and B that is NOT one of the fields above - "
        "for example a duty notification or rate (BCD, IGST...), an SVB reference, a party reference, a row added or "
        "removed. Not: the Printed On date, page numbers, the supporting-documents list, declarations. Each: "
        '{"section": the heading it is printed under, "label": the printed label, "line": "" or e.g. "Invoice 1, item 2", '
        '"entry": the value on A or "" when A does not show it, "latest": the value on B or "" when B does not show it, '
        '"amount": true when it is a calculated duty amount, total or assessable value}.',
        "",
        'Answer JSON only: {"entry": {"job": {...}, "lines": {...}}, "latest": {"job": {...}, "lines": {...}}, "other": [...]} '
        'where "job" is {"<field>": "<value>" or null} and "lines" is {"<sheet>": [{"<field>": "<value>" or null}, ...]}, '
        "using exactly the field and sheet names above. entry = CHECKLIST A, latest = CHECKLIST B.",
        "",
        "EXTRACTED TEXT OF CHECKLIST A:",
        entry_text[:15000],
        "",
        "EXTRACTED TEXT OF CHECKLIST B:",
        latest_text[:15000],
    ])


def _same_text(a: str, b: str) -> bool:
    """The two checklists print the same thing (only the "Printed On" date may differ)."""
    norm = lambda t: re.sub(r"\d{1,2}-[A-Za-z]{3}-\d{4}\s*\n\s*Printed On", "", t)  # noqa: E731
    return " ".join(norm(a).split()) == " ".join(norm(b).split())


def _squash(v: str) -> str:
    return re.sub(r"\s+", "", v or "").casefold()


def clean_other(rows, a_text: str, b_text: str) -> list[dict]:
    """The AI's other changes, kept only when they are real: the two values differ, and each value it gives is
    printed on its own checklist (an invented value is dropped)."""
    out: list[dict] = []
    sa, sb = _squash(a_text), _squash(b_text)
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        e, l_ = _val(r.get("entry")) or "", _val(r.get("latest")) or ""
        label = (_val(r.get("label")) or "").strip()
        if not label or (not e and not l_) or _squash(e) == _squash(l_):
            continue
        if (e and _squash(e) not in sa) or (l_ and _squash(l_) not in sb):
            continue
        out.append({"section": (_val(r.get("section")) or "")[:80], "label": label[:80], "line": (_val(r.get("line")) or "")[:40],
                    "entry": e[:300], "latest": l_[:300], "amount": bool(r.get("amount"))})
    return out


def _read_part(entry: Path, latest: Path, ta: list[str], tb: list[str], part: dict, catalog: dict,
               tenant_id: str | None) -> tuple[dict, dict, list[dict]]:
    import fitz  # PyMuPDF

    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    cat = _part_catalog(catalog, part["first"])
    a_text = "\n".join(ta[i] for i in part["a"] + part["a_text"])
    b_text = "\n".join(tb[i] for i in part["b"] + part["b_text"])
    content: list[dict] = [{"type": "text", "text": _prompt(cat, a_text, b_text, part=part)}]
    with tempfile.TemporaryDirectory(prefix="chk_read_") as tmp:
        for tag, path, pages in (("a", entry, part["a"]), ("b", latest, part["b"])):
            with fitz.open(path) as doc:
                for i in pages:
                    png = Path(tmp) / f"{tag}{i}.png"
                    doc[i].get_pixmap(dpi=DPI).save(png)
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64.b64encode(png.read_bytes()).decode()}"}})
    model = get_settings().openai_model
    resp = create_chat_completion_with_retry(
        timeout=240, tenant_id=tenant_id, model=model,
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=12000),
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": content}],
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    return (clean_read(data.get("entry") if isinstance(data.get("entry"), dict) else {}, cat),
            clean_read(data.get("latest") if isinstance(data.get("latest"), dict) else {}, cat),
            clean_other(data.get("other"), a_text, b_text))


def read_pair(entry: Path, latest: Path, catalog: dict, *, tenant_id: str | None = None) -> tuple[dict, dict]:
    """Both checklist PDFs -> ({"job", "lines"} at entry, {"job", "lines", "other", "pages"} latest) in the catalog's
    fields. Every page is read, part by part (plan_parts), ONE AI call per part reading both checklists. Line rows carry
    "_part" (the part they were read in) so they pair within it. Raises on a PDF that cannot be opened or a call that fails."""
    ta, tb = page_texts(entry), page_texts(latest)
    parts, split = plan_parts(ta, tb)
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        results = list(pool.map(lambda p: _read_part(entry, latest, ta, tb, p, catalog, tenant_id), parts))
    first: dict = {"job": {}, "lines": {}}
    last: dict = {"job": {}, "lines": {}}
    other: list[dict] = []
    seen: set[tuple] = set()
    for k, (ra, rb, ro) in enumerate(results, start=1):
        for got, into in ((ra, first), (rb, last)):
            if parts[k - 1]["first"]:
                into["job"] = got["job"]
            for sheet, rows in got["lines"].items():
                into["lines"].setdefault(sheet, []).extend({**r, "_part": k} for r in rows)
        for o in ro:
            key = (o["section"].casefold(), o["label"].casefold(), o["line"].casefold(), o["entry"], o["latest"])
            if key not in seen:
                seen.add(key)
                other.append(o)
    for sheet in catalog["lines"]:
        first["lines"].setdefault(sheet, [])
        last["lines"].setdefault(sheet, [])
    last["other"] = other
    last["pages"] = {"entry": len(ta), "latest": len(tb), "parts": len(parts), "split": split,
                     "skipped": len(page_plan(ta)["skipped"]) + len(page_plan(tb)["skipped"])}
    return first, last


def _val(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return None if s.lower() in ("", "null", "none", "n/a") else s


def clean_read(data: dict, catalog: dict) -> dict:
    """Keep only the catalog's fields; empty / "null" -> None (not on the checklist)."""
    job_in = data.get("job") if isinstance(data.get("job"), dict) else {}
    out: dict = {"job": {e["field"]: _val(job_in.get(e["field"])) for e in catalog["job"]}, "lines": {}}
    lines_in = data.get("lines") if isinstance(data.get("lines"), dict) else {}
    for sheet, s in catalog["lines"].items():
        rows = lines_in.get(sheet) if isinstance(lines_in.get(sheet), list) else []
        out["lines"][sheet] = [{e["field"]: _val(r.get(e["field"])) for e in s["fields"]} for r in rows if isinstance(r, dict)]
    return out


def differences(sent: dict, read: dict, catalog: dict, *, by_invoice: bool = False) -> list[dict]:
    """The fields that differ between the checklist at entry (`sent`) and the latest checklist (`read`). A field
    neither shows is left out. Lines pair by position within the part they were read in ("_part" - Live IMPEX keeps
    the item order), numbered across the job. by_invoice: the parts are the invoices, so each line also says its
    invoice and its place in it.
    -> [{field, label, sheet, line, invoice?, pos?, sent (at entry), checklist (latest),
         nature: changed | format | added | missing}]"""
    from app.core.erp_learning import _same_text, maybe_format

    labels = {e["field"]: e["label"] for e in catalog["job"]}
    for s in catalog["lines"].values():
        for e in s["fields"]:
            labels.setdefault(e["field"], e["label"])
    out: list[dict] = []

    def _one(field: str, sv, cv, sheet: str, line: int | None, where: dict | None = None) -> None:
        sv, cv = str(sv or "").strip(), str(cv or "").strip()
        if not sv and not cv:
            return
        if sv and cv and _same_text(sv, cv):
            return
        nature = ("added" if not sv else "missing" if not cv else "format" if maybe_format(sv, cv) else "changed")
        out.append({"field": field, "label": labels.get(field, field), "sheet": sheet, "line": line, **(where or {}),
                    "sent": sv, "checklist": cv, "nature": nature})

    sent_job = sent.get("job") or {}
    for e in catalog["job"]:
        _one(e["field"], sent_job.get(e["field"]), (read.get("job") or {}).get(e["field"]), "", None)
    for sheet, s in catalog["lines"].items():
        a = (sent.get("lines") or {}).get(sheet) or []
        b = (read.get("lines") or {}).get(sheet) or []
        if not a and not b:
            continue                                # neither checklist shows such lines
        shown = {e["field"] for e in s["fields"] if any(r.get(e["field"]) is not None for r in a + b)}
        parts = sorted({r.get("_part", 1) for r in a + b})
        line = 0
        for p in parts:
            pa = [r for r in a if r.get("_part", 1) == p]
            pb = [r for r in b if r.get("_part", 1) == p]
            for i in range(max(len(pa), len(pb))):
                line += 1
                ra = pa[i] if i < len(pa) else {}
                rb = pb[i] if i < len(pb) else {}
                where = {"invoice": p, "pos": i + 1} if by_invoice else None
                for e in s["fields"]:
                    if e["field"] in shown:
                        _one(e["field"], ra.get(e["field"]), rb.get(e["field"]), sheet, line, where)
    return out


def other_items(other: list[dict]) -> list[dict]:
    """The other changes (values the template does not fill) with their nature, like the fields' differences."""
    from app.core.erp_learning import maybe_format

    out = []
    for o in other or []:
        e, l_ = o.get("entry") or "", o.get("latest") or ""
        nature = "added" if not e else "missing" if not l_ else "format" if maybe_format(e, l_) else "changed"
        out.append({**o, "nature": nature})
    return out


def counts(items: list[dict], other: list[dict] | None = None) -> dict:
    c = {"changed": 0, "format": 0, "added": 0, "missing": 0}
    for it in items:
        c[it["nature"]] = c.get(it["nature"], 0) + 1
    c["other"] = sum(1 for o in other or [] if not o.get("amount") and o.get("nature") != "format")
    c["amounts"] = sum(1 for o in other or [] if o.get("amount"))
    return c


def is_running(row, now: datetime | None = None) -> bool:
    d = row.diff if isinstance(row.diff, dict) else {}
    if d.get("state") != "running":
        return False
    try:
        started = datetime.fromisoformat(d.get("started") or "")
    except ValueError:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - started).total_seconds() < STALE_MINUTES * 60


def compare_row(db: Session, row, *, reader=None) -> None:
    """Compare one job of a comparison: the checklist at entry against the latest checklist. The outcome (or the
    reason it could not be done) is saved on the row."""
    from app.models.job import Job

    now = datetime.now(timezone.utc)
    job = db.get(Job, row.job_id)
    try:
        if job is None:
            raise ValueError("The job was deleted.")
        entry = entry_file(job)
        if entry is None:
            raise ValueError("No checklist was saved when this job was created in the ERP - it cannot be compared.")
        latest = after_file(db, row)
        if latest is None:
            raise ValueError("No latest checklist yet - download it or upload it by hand.")
        catalog = field_catalog(db, job)
        if not catalog["job"] and not catalog["lines"]:
            raise ValueError("The template's ERP map has no fields to read.")
        if _same_text(pdf_text(entry), pdf_text(latest)):
            empty = {"job": {}, "lines": {}}
            first, last, items, other, same = empty, empty, [], [], True
        else:
            first, last = (reader or read_pair)(entry, latest, catalog, tenant_id=job.tenant_id)
            split = (last.get("pages") or {}).get("split", "")
            items, same = differences(first, last, catalog, by_invoice=split == "invoice"), False
            other = other_items(last.get("other") or [])
        from app.core.checklist_compare import saved_checklist

        row.before_file = saved_checklist(job)
        row.before_source = "checklist"
        row.before_data = {**first, "source": SOURCE, "file": entry.name, "file_at": file_time(entry)}
        row.after_data = {**last, "file": latest.name}
        row.diff = {"state": "done", "started": now.isoformat(), "items": items, "other": other,
                    "counts": counts(items, other), "same": same, "pages": last.get("pages") or {},
                    "fields_read": sum(1 for v in last["job"].values() if v is not None)
                    + sum(1 for rows in last["lines"].values() for r in rows for k, v in r.items() if v is not None and k != "_part")}
        row.compare_error = None
    except Exception as exc:  # noqa: BLE001 - one job's failure never stops the others
        if not isinstance(exc, ValueError):
            logger.exception("checklist compare failed for row %s", row.id)
        row.diff = {"state": "failed", "started": now.isoformat()}
        row.compare_error = str(exc)[:500] if isinstance(exc, ValueError) else "Reading the checklists failed - try again."
    row.compared_at = datetime.now(timezone.utc)
    db.commit()


def current(row) -> bool:
    """A finished result made the current way (entry checklist vs latest checklist)."""
    d = row.diff if isinstance(row.diff, dict) else {}
    b = row.before_data if isinstance(row.before_data, dict) else {}
    return d.get("state") == "done" and b.get("source") == SOURCE


def run_batch(batch_id: str, row_ids: list[str], *, session_factory=None, reader=None) -> None:
    """Background: compare the given rows one after another, then mark the comparison compared."""
    from app.db.session import SessionLocal
    from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob

    db = (session_factory or SessionLocal)()
    try:
        for rid in row_ids:
            row = db.get(ChecklistBatchJob, rid)
            if row is not None and row.batch_id == batch_id:
                compare_row(db, row, reader=reader)
        b = db.get(ChecklistBatch, batch_id)
        if b is not None:
            rows = db.query(ChecklistBatchJob).filter(ChecklistBatchJob.batch_id == batch_id).all()
            if rows and all((r.diff or {}).get("state") in ("done", "failed") for r in rows):
                b.status = "compared"
                db.commit()
    finally:
        db.close()


def by_field(rows: list) -> list[dict]:
    """Across the comparison's jobs: each field the team changed, in how many jobs, with examples -
    what step 4 (suggested skills) starts from. Formats are listed apart; kind "other" = a value the template does
    not fill (grouped by its printed section and label; calculated amounts are left out)."""
    agg: dict[tuple[str, str, str], dict] = {}

    def _add(k: tuple, field: str, label: str, sheet: str, job: str, sent: str, checklist: str) -> None:
        a = agg.setdefault(k, {"field": field, "label": label, "sheet": sheet, "kind": k[2],
                               "jobs": set(), "times": 0, "examples": []})
        a["jobs"].add(job)
        a["times"] += 1
        pair = {"sent": sent, "checklist": checklist, "job": job}
        if len(a["examples"]) < 3 and all((x["sent"], x["checklist"]) != (pair["sent"], pair["checklist"]) for x in a["examples"]):
            a["examples"].append(pair)

    for r in rows:
        if not current(r):
            continue
        for it in (r.diff.get("items") or []):
            _add((it["sheet"], it["field"], "format" if it["nature"] == "format" else "change"),
                 it["field"], it["label"], it["sheet"], r.erp_job_no, it["sent"], it["checklist"])
        for o in (r.diff.get("other") or []):
            if o.get("amount") or o.get("nature") == "format":
                continue
            _add((o["section"].casefold(), o["label"].casefold(), "other"), o["label"], o["label"], o["section"],
                 r.erp_job_no, o["entry"], o["latest"])
    order = {"change": 0, "other": 1, "format": 2}
    out = [{**a, "jobs": len(a["jobs"])} for a in agg.values()]
    return sorted(out, key=lambda a: (order[a["kind"]], -a["jobs"], -a["times"], a["label"]))
