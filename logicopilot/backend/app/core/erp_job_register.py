"""The ERP job register - every job in the customer's ERP, and whether Cargora created it.

Source: Live IMPEX's Reports > Custom Clearing > Pending Jobs and Completed Jobs (date = the job
date, every branch, Show All), exported to Excel. Each row is one ERP job: Job No, Job Date, Type
(Import / Export), Mode (Air / Sea), Party Name, BE/SB No. and Date, Invoice No, Load Port, Dest Port.
A job created on a day is in one of the two reports, so the two together are every job of that day.

  read_report(data, filename) -> rows      the export as dicts (xlsx, xls, an HTML-table .xls, csv)
  save_rows(db, tenant_id, rows, report)   upsert by ERP job number, then match to Cargora jobs
  summary(db, tenant_id, date_from, date_to) totals, by shipment type, by branch, the gap list

Nothing here reaches the ERP. The learning robot will hand its rows to save_rows the same way.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

from sqlalchemy.orm import Session

# report heading (normalised) -> register field
COLUMNS = {
    "job no": "erp_job_no", "job number": "erp_job_no",
    "job date": "job_date", "date": "job_date",
    "type": "job_type", "job type": "job_type", "typetext": "job_type",
    "mode": "trans_mode", "trans mode": "trans_mode",
    "party name": "party_name", "party": "party_name",
    "be sb no": "be_sb_no", "be no": "be_sb_no", "sb no": "be_sb_no",
    "be sb date": "be_sb_date", "be date": "be_sb_date", "sb date": "be_sb_date",
    "invoice no": "invoice_no",
    "load port": "load_port",
    "dest port": "dest_port", "destination port": "dest_port",
    "mbl mawb number": "mbl_no", "mbl no": "mbl_no", "mawb no": "mbl_no", "mbl number": "mbl_no",
    "hbl hawb number": "hbl_no", "hbl no": "hbl_no", "hawb no": "hbl_no", "hbl number": "hbl_no",
    "invoice date": "invoice_date",
    "invoice header": "invoice_header",
    "no of packages": "no_of_packages", "packages": "no_of_packages",
    "gross wt": "gross_wt", "gross weight": "gross_wt",
    "net wt": "net_wt", "net weight": "net_wt",
    "pending for": "pending_for",
    "doc type": "doc_type",
    "customer": "customer", "customer name": "customer",
    "customer branch": "customer_branch", "customer branch name": "customer_branch",
    "importer exporter ref no": "importer_ref_no", "importer ref no": "importer_ref_no", "exporter ref no": "importer_ref_no",
    "party branch name": "party_branch", "party branch": "party_branch",
}
JOB_NO = re.compile(r"^[A-Z]{2,5}/[A-Z]{1,4}/\w+/\d{2}-\d{2}$")


def _norm(h) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").lower()).strip()


def job_key(no) -> str:
    """MAA/SI/04157/26-27 however it is spaced or cased."""
    return re.sub(r"\s+", "", str(no or "")).upper()


def branch_of(no) -> str:
    k = job_key(no)
    return k.split("/", 1)[0] if "/" in k else ""


class _Tables(HTMLParser):
    """Every <tr> of an HTML table as a list of cell texts (a web ERP's ".xls" is often HTML)."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _grid(data: bytes, filename: str) -> list[list]:
    name = (filename or "").lower()
    head = data[:512].lstrip().lower()
    if head.startswith(b"<") or b"<table" in data[:4096].lower():
        p = _Tables()
        p.feed(data.decode("utf-8", errors="replace"))
        return p.rows
    if data[:2] == b"PK":                                    # .xlsx
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out = []
        for ws in wb.worksheets:
            out += [list(r) for r in ws.iter_rows(values_only=True)]
        return out
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":     # old .xls
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        out = []
        for sh in book.sheets():
            for i in range(sh.nrows):
                row = []
                for c in sh.row(i):
                    if c.ctype == xlrd.XL_CELL_DATE:
                        row.append(xlrd.xldate.xldate_as_datetime(c.value, book.datemode))
                    else:
                        row.append(c.value)
                out.append(row)
        return out
    text = data.decode("utf-8-sig", errors="replace")
    first = text.splitlines()[0] if text.strip() else ""
    if name.endswith(".csv") or "," in first:
        return [r for r in csv.reader(io.StringIO(text))]
    raise ValueError("This file is not an Excel, CSV or HTML export of the report.")


def _text(v, n: int) -> str:
    """A report cell as one tidy line ("" when the report has no such column or the cell is empty)."""
    return " ".join(str(v if v is not None else "").replace("\xa0", " ").split()).removesuffix(".0")[:n]


def _date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%y", "%d/%m/%y", "%d.%m.%y"):
        try:
            return datetime.strptime(s[:11].strip(), fmt).date()
        except ValueError:
            continue
    return None


def read_report(data: bytes, filename: str = "") -> list[dict]:
    """The export's job rows as dicts of register fields. The heading row is the first one with a
    "Job No" column; rows without a proper ERP job number (totals, blanks) are left out."""
    grid = _grid(data, filename)
    cols: dict[int, str] = {}
    start = None
    # the heading row with the MOST known columns (Live IMPEX's grid has a narrow fixed part -
    # Job No, Job Date - before the full table; found on the robot's first real read, 6 Dec 2026)
    for i, row in enumerate(grid[:3000]):
        found = {j: COLUMNS[_norm(h)] for j, h in enumerate(row) if _norm(h) in COLUMNS}
        if "erp_job_no" in found.values() and len(set(found.values())) > len(set(cols.values())):
            cols, start = found, i + 1
    if start is None:
        raise ValueError('No "Job No" heading found - export the Pending Jobs or Completed Jobs report.')
    out = []
    need = max(cols) + 1
    jcol = next(j for j, f in cols.items() if f == "erp_job_no")
    dcol = next((j for j, f in cols.items() if f == "job_date"), None)
    full = [row for row in grid if len(row) >= need]
    # Live IMPEX draws its grid as TWO tables in the same row order (seen 6 Dec 2026): a narrow fixed one
    # with Job No and Job Date, and the full one with those two cells blank. Pair them by position -
    # only when both have the same number of rows, so a row is never matched to another job's.
    fixed = [row for row in grid if len(row) < need and row and JOB_NO.match(job_key(row[0]))]
    def _filled(c) -> bool:
        return str(c or "").replace("\xa0", "").replace("&nbsp;", "").strip() != ""
    # the full table's job rows: job-number cell empty, but data in its other cells (not a heading row,
    # not an empty template row)
    blank = [row for row in full if not _filled(row[jcol] if jcol < len(row) else "")
             and sum(1 for c in row if _filled(c)) >= 2]
    if fixed and len(blank) == len(fixed) and not any(JOB_NO.match(job_key(r[jcol])) for r in full if jcol < len(r)):
        full = []
        for fr_, bl in zip(fixed, blank):
            merged = list(bl)
            merged[jcol] = fr_[0]
            if dcol is not None and len(fr_) > 1:
                merged[dcol] = fr_[1]
            full.append(merged)
    seen: set[str] = set()
    for row in full:
        rec = {}
        for j, field in cols.items():
            if j < len(row) and field not in rec:
                rec[field] = row[j]
        no = job_key(rec.get("erp_job_no"))
        if not JOB_NO.match(no) or no in seen:
            continue
        seen.add(no)
        typ = str(rec.get("job_type") or "").strip().title()
        mode = str(rec.get("trans_mode") or "").strip().title()
        code = no.split("/")[1] if no.count("/") >= 2 else ""          # MAA/SI/... = Sea Import
        if not (typ and mode) and len(code) == 2 and code[0] in "AS" and code[1] in "IE":
            mode = mode or ("Air" if code[0] == "A" else "Sea")
            typ = typ or ("Import" if code[1] == "I" else "Export")
        out.append({
            "erp_job_no": no, "job_date": _date(rec.get("job_date")), "branch": branch_of(no),
            "job_type": typ[:20], "trans_mode": mode[:20],
            "stream": f"{mode} {typ}".strip()[:40] if mode and typ else "",
            "party_name": str(rec.get("party_name") or "").strip()[:255],
            "be_sb_no": str(rec.get("be_sb_no") or "").strip().removesuffix(".0")[:50],
            "be_sb_date": _date(rec.get("be_sb_date")),
            "invoice_no": str(rec.get("invoice_no") or "").strip()[:255],
            "load_port": str(rec.get("load_port") or "").strip()[:255],
            "dest_port": str(rec.get("dest_port") or "").strip()[:255],
            "mbl_no": str(rec.get("mbl_no") or "").strip().removesuffix(".0")[:100],
            "hbl_no": str(rec.get("hbl_no") or "").strip().removesuffix(".0")[:100],
            "invoice_date": _date(rec.get("invoice_date")),
            "invoice_header": str(rec.get("invoice_header") or "").strip()[:2000],
            "no_of_packages": _text(rec.get("no_of_packages"), 100),
            "gross_wt": _text(rec.get("gross_wt"), 100),
            "net_wt": _text(rec.get("net_wt"), 100),
            "pending_for": _text(rec.get("pending_for"), 255),
            "doc_type": _text(rec.get("doc_type"), 100),
            "customer": _text(rec.get("customer"), 255),
            "customer_branch": _text(rec.get("customer_branch"), 255),
            "importer_ref_no": _text(rec.get("importer_ref_no"), 255),
            "party_branch": _text(rec.get("party_branch"), 255),
        })
    return out


def _cargora_jobs(db: Session, tenant_id: str) -> dict[str, str]:
    """ERP job number -> Cargora job id, for the customer's jobs that reached the ERP (the number
    read back after entry; a job whose reference is the ERP number counts too)."""
    from app.models.job import Job

    out: dict[str, str] = {}
    for jid, ref, cap in db.query(Job.id, Job.reference, Job.erp_captured).filter(Job.tenant_id == tenant_id).all():
        no = ""
        if isinstance(cap, dict):
            v = cap.get("ERP_Job_No")
            no = (v.get("value") if isinstance(v, dict) else v) or ""
        for k in (job_key(no), job_key(ref)):
            if k and JOB_NO.match(k):
                out.setdefault(k, jid)
    return out


def save_rows(db: Session, tenant_id: str, rows: list[dict], *, report: str = "", source: str = "excel") -> dict:
    """Add or update one register row per ERP job, then match them to Cargora's jobs.
    An empty value never clears one read before, except the robot's "Pending for" (31 Dec 2026): the ERP empties it
    when nothing is left to wait for, and the old word made finished jobs look late. The word goes to pending_before.
    Returns {"read": n, "added": n, "updated": n, "matched": n}."""
    from app.models.erp_job_register import ErpJobRegister

    now = datetime.now(timezone.utc)
    have = {r.erp_job_no: r for r in db.query(ErpJobRegister).filter(
        ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.erp_job_no.in_([x["erp_job_no"] for x in rows] or [""]))}
    added = updated = 0
    for x in rows:
        r = have.get(x["erp_job_no"])
        if r is None:
            r = ErpJobRegister(tenant_id=tenant_id, erp_job_no=x["erp_job_no"], first_seen_at=now)
            db.add(r)
            have[x["erp_job_no"]] = r
            added += 1
        else:
            updated += 1
        for k, v in x.items():
            if k != "erp_job_no" and (v not in ("", None) or getattr(r, k) in ("", None)):
                setattr(r, k, v)
        if x.get("pending_for"):
            r.pending_before = ""
        elif source == "robot" and report == "pending" and x.get("party_name") and r.pending_for:   # a row read in full
            r.pending_before, r.pending_for = r.pending_for, ""
        r.report = report or r.report
        r.source, r.last_seen_at = source, now
    db.flush()
    matched = match(db, tenant_id)
    db.commit()
    return {"read": len(rows), "added": added, "updated": updated, "matched": matched}


def match(db: Session, tenant_id: str) -> int:
    """Link every register row to the Cargora job with its ERP job number. Returns rows matched."""
    from app.models.erp_job_register import ErpJobRegister

    ours = _cargora_jobs(db, tenant_id)
    n = 0
    for r in db.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == tenant_id).all():
        jid = ours.get(r.erp_job_no)
        r.cargora_job_id, r.matched_by = (jid, "job_no") if jid else (None, "")
        n += bool(jid)
    return n


def _rows(db: Session, tenant_id: str, date_from: date, date_to: date, branch: str | None = None,
          stream: str | None = None) -> list:
    """Register rows in the date range, narrowed to one branch / shipment type when given."""
    from app.models.erp_job_register import ErpJobRegister

    q = db.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == tenant_id, ErpJobRegister.job_date >= date_from,
                                        ErpJobRegister.job_date <= date_to)
    if branch:
        q = q.filter(ErpJobRegister.branch == branch)
    if stream:
        q = q.filter(ErpJobRegister.stream == stream)
    return q.all()


def summary(db: Session, tenant_id: str, date_from: date, date_to: date, *, gap_limit: int = 200,
            branch: str | None = None, stream: str | None = None) -> dict:
    """Jobs in the ERP with a job date in [date_from, date_to]: total, created by Cargora, the gap
    (made by hand in the ERP), by shipment type and by branch, and the gap jobs (newest first).
    branch / stream: only that branch / shipment type (Productivity & Growth filters)."""
    rows = _rows(db, tenant_id, date_from, date_to, branch, stream)

    def tally(key) -> list[dict]:
        acc: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in rows:
            k = key(r) or "Unknown"
            acc[k][0] += 1
            acc[k][1] += bool(r.cargora_job_id)
        return sorted(({"name": k, "erp": v[0], "cargora": v[1], "gap": v[0] - v[1]} for k, v in acc.items()),
                      key=lambda x: -x["erp"])
    by_pair: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        by_pair[(r.branch or "Unknown", r.stream or "Unknown")][0] += 1
        by_pair[(r.branch or "Unknown", r.stream or "Unknown")][1] += bool(r.cargora_job_id)
    gap = sorted((r for r in rows if not r.cargora_job_id), key=lambda r: (r.job_date or date.min, r.erp_job_no), reverse=True)
    total, ours = len(rows), sum(1 for r in rows if r.cargora_job_id)
    days = {r.job_date for r in rows if r.job_date}
    return {
        "from": date_from.isoformat(), "to": date_to.isoformat(), "days_with_jobs": len(days),
        "total": total, "cargora": ours, "gap": total - ours,
        "share": round(ours * 100 / total) if total else None,
        "by_stream": tally(lambda r: r.stream), "by_branch": tally(lambda r: r.branch),
        "by_branch_stream": sorted(({"branch": b, "stream": s, "erp": v[0], "cargora": v[1], "gap": v[0] - v[1]}
                                    for (b, s), v in by_pair.items()), key=lambda x: (x["branch"], -x["erp"])),
        "gap_jobs": [{"erp_job_no": r.erp_job_no, "job_date": r.job_date.isoformat() if r.job_date else None,
                      "stream": r.stream, "branch": r.branch, "party_name": r.party_name, "report": r.report,
                      "be_sb_no": r.be_sb_no, "quotation": r.quotation or "",
                      "quotation_branch": r.quotation_branch or ""} for r in gap[:gap_limit]],
        "gap_jobs_more": max(0, len(gap) - gap_limit),
    }


def latest_day(db: Session, tenant_id: str) -> date | None:
    """The newest job date in the register (the page opens on it)."""
    from sqlalchemy import func

    from app.models.erp_job_register import ErpJobRegister

    return db.query(func.max(ErpJobRegister.job_date)).filter(ErpJobRegister.tenant_id == tenant_id).scalar()


def default_range(db: Session, tenant_id: str) -> tuple[date, date]:
    """The newest day in the register; with nothing yet, yesterday (India time) - today has barely
    begun when the page is opened, and is often a Sunday with no jobs at all."""
    d = latest_day(db, tenant_id) or (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date() - timedelta(days=1)
    return d, d


def coverage(db: Session, tenant_id: str, date_from: date, date_to: date, *, branch: str | None = None,
             stream: str | None = None) -> dict:
    """The ERP coverage report (Production Support > ERP Coverage, Tenant Admin > ERP Coverage): the
    register's summary plus by client, day by day, what reached Cargora, and the jobs typed by hand in
    the ERP although Cargora had them (same invoice number). Updated whenever the robot reads the ERP."""
    from app.models.erp_job_register import ErpJobRegister
    from app.models.erp_learning import ErpLearningRun
    from app.models.job import Job, JobFieldValue

    out = summary(db, tenant_id, date_from, date_to, gap_limit=300, branch=branch, stream=stream)
    everything = _rows(db, tenant_id, date_from, date_to)
    # the filter choices: every branch / shipment type in these dates (not narrowed by the filters)
    out["branches"] = sorted({r.branch for r in everything if r.branch})
    out["streams"] = sorted({r.stream for r in everything if r.stream})
    out["filtered"] = bool(branch or stream)
    rows = [r for r in everything if (not branch or r.branch == branch) and (not stream or r.stream == stream)]
    clients: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    days: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        c = clients[r.party_name or "Unknown"]
        c[0] += 1
        c[1] += bool(r.cargora_job_id)
        d = days[r.job_date.isoformat() if r.job_date else "?"]
        d[0] += 1
        d[1] += bool(r.cargora_job_id)
    out["by_client"] = sorted(({"name": k, "erp": v[0], "cargora": v[1], "gap": v[0] - v[1]} for k, v in clients.items()),
                              key=lambda x: (-x["gap"], -x["erp"]))[:30]
    out["clients_total"] = len(clients)
    out["clients_never"] = sum(1 for v in clients.values() if v[1] == 0)
    out["clients_never_jobs"] = sum(v[0] for v in clients.values() if v[1] == 0)
    out["by_day"] = [{"day": k, "erp": v[0], "cargora": v[1]} for k, v in sorted(days.items())]

    # what reached Cargora in the same days (a few days before too: a pre-alert comes ahead of the job)
    lo = datetime.combine(date_from - timedelta(days=5), datetime.min.time(), tzinfo=timezone(timedelta(hours=5, minutes=30)))
    hi = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), tzinfo=timezone(timedelta(hours=5, minutes=30)))
    in_days = datetime.combine(date_from, datetime.min.time(), tzinfo=timezone(timedelta(hours=5, minutes=30)))
    jobs = db.query(Job.id, Job.erp_captured, Job.created_at).filter(Job.tenant_id == tenant_id, Job.created_at >= lo,
                                                                     Job.created_at < hi).all()

    def erp_no(cap) -> str:
        v = (cap or {}).get("ERP_Job_No") if isinstance(cap, dict) else None
        return job_key(v.get("value") if isinstance(v, dict) else v)
    received = [j for j in jobs if j.created_at and (j.created_at if j.created_at.tzinfo else j.created_at.replace(tzinfo=timezone.utc)) >= in_days]
    out["cargora_received"] = len(received)
    out["cargora_with_erp_no"] = sum(1 for j in received if JOB_NO.match(erp_no(j.erp_captured)))
    no_erp = [j.id for j in jobs if not JOB_NO.match(erp_no(j.erp_captured))]
    inv: dict[str, str] = {}
    for i in range(0, len(no_erp), 500):
        for jid, label, ev, cv in db.query(JobFieldValue.job_id, JobFieldValue.label_name, JobFieldValue.extracted_value,
                                           JobFieldValue.corrected_value).filter(
                JobFieldValue.job_id.in_(no_erp[i:i + 500]), JobFieldValue.row_index.is_(None)):
            low = (label or "").lower()
            if "invoice" in low and ("no" in low or "number" in low):
                k = re.sub(r"[^A-Za-z0-9]", "", (cv or ev or "")).upper()
                if len(k) >= 4:
                    inv.setdefault(k, jid)
    typed = []
    for r in rows:
        if r.cargora_job_id:
            continue
        k = re.sub(r"[^A-Za-z0-9]", "", r.invoice_no or "").upper()
        if len(k) >= 4 and k in inv:
            typed.append({"erp_job_no": r.erp_job_no, "job_date": r.job_date.isoformat() if r.job_date else None,
                          "stream": r.stream, "branch": r.branch, "party_name": r.party_name, "cargora_job_id": inv[k]})
    out["typed_although_in_cargora"] = typed[:100]
    out["typed_although_in_cargora_count"] = len(typed)
    last = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == "register", ErpLearningRun.tenant_id == tenant_id,
                                            ErpLearningRun.status == "done").order_by(ErpLearningRun.finished_at.desc()).first())
    out["last_read"] = last.finished_at.isoformat() if last and last.finished_at else None
    return out
