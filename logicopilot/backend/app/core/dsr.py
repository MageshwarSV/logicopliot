"""DSR - Daily Status Report: one paying customer's open shipments and where each stands, as the customer's own Excel.

Built 17 Dec 2026 for ONE customer first - JUSDA, Sea Import, Chennai - copying JUSDA's own DSR layout
(sheets FHH MAA / FHH BLR / YT / OTHER SHIPMENT + CLEARED, 34 columns, 35 on YT). Other customers come after
what is learned from this one, so the layout here is JUSDA's; the job choice, sheet rules and fixed values are
settings (Tenant Admin > DSR, app/models/dsr.py DsrProfile).

Where each value comes from:
  * the ERP job register (erp_job_register, the robot's Pending Jobs reads): job number + date, importer,
    BE number + date, MBL / HBL, invoice, packages, weight, the job's stage ("Pending for");
  * the job's own screen in Live IMPEX (erp_job_details, read every night by run() below - spare login, read
    only): Importer Ref No (JUSDA's Batch No), B/E Heading (MOOWR + department), warehouse code, FCL/LCL,
    vessel, GLD (inward date), IGM, supplier, description + CTH, bond;
  * OOC Copy Automation (ooc_copies): the OOC date;
  * rules: SIMS / NFMIMS from the CTH chapter, the liner from the MBL's carrier prefix, "MOOWR-<warehouse
    code>" as the BoE type, the department from the B/E Heading;
  * the sheet's fixed values: consignee name, department, delivery place.
Left blank for now (no source yet): supplier (its Live IMPEX sub-tab loads through an "edit" post the guard blocks),
vessel name (Live IMPEX has only the call sign), ETD, ETA, forwarder,
incoterms (Live IMPEX's term differs from the customer's), CFS (empty in Live IMPEX), container numbers,
container in/out.

A job is CLEARED once its OOC date is known or its stage is Delivery / Docket Closed. CLEARED keeps only jobs
cleared on or after the profile's cleared_from (the DSR's history starts when it goes live).
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

KIND = "dsr"
MAINTENANCE = ("00:30", "01:30")            # Live IMPEX is down for maintenance: never run in this window
DONE_STAGES = ("DELIVERY", "DOCKET CLOSED", "DELIVERED", "COMPLETED")
RUN_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# JUSDA's DSR columns, in its order, with its own headings (from "13.12.2026 -JUSDA of DSR 26-27.xlsx").
COLUMNS: list[tuple[str, str]] = [
    ("sno", "S.no"), ("pre_alert", "Pre-alert \nDate"), ("ref", "Our Ref#"), ("consignee", "Consignee Name"),
    ("supplier", "Suppliers Name"), ("batch", "BATCH NO "), ("department", "Department\nFATP / MLB"),
    ("description", "Description"), ("liner", "LINER"), ("mbl", "MBL NO"), ("hbl", "House BL No"),
    ("sims", "SIMS /NFIMIS"), ("fcl_lcl", "FCL / LCL"), ("containers", "No of Container"),
    ("container_type", "Type of Container"), ("container_no", "Container NO"), ("vessel", "Vessel Name/Voyage"),
    ("etd", "ETD Date"), ("eta", "ETA Date"), ("packages", "No of pkgs"), ("gross_wt", "Gross Weight"),
    ("forwarder", "Forwarder"), ("incoterms", "Inco terms"), ("invoice_no", "Invoice Number"),
    ("invoice_date", "Invoice Date"), ("invoice_value", "Invoice Value"), ("currency", "Invoice Currency"),
    ("be_no", "BOE No"), ("be_date", "BOE Date"), ("boe_type", "Type of BoE\n Bond\n MOOWR"), ("cfs", "CFS"),
    ("cntr_in_out", "CNTR - IN/OUT"), ("ooc_date", "OOC DATE"), ("status", "Daywise Process Shipment Status"),
    ("delivery_place", "DELIVERY PLACE "),
]
EXTRA_COLUMNS = {"cntr_in_out"}             # only on a sheet whose rule lists it in "extra" (JUSDA: YT)

JUSDA_SHEETS = [
    {"name": "FHH MAA SHIPMENT", "importer_contains": ["FOXCONN HON HAI"],
     "not_contains": ["BLR", "BENGALURU", "BANGALORE", "DEVANAHALLI"], "consignee": "FOXCONN HON HAI",
     "delivery_place": "SUNGUVARCHATRAM"},
    {"name": "FHH BLR SHIPMENT", "importer_contains": ["FOXCONN HON HAI"],
     "also_contains": ["BLR", "BENGALURU", "BANGALORE", "DEVANAHALLI"], "consignee": "FOXCONN HON HAI - BLR",
     "delivery_place": "BLR"},
    {"name": "YT SHIPMENT", "importer_contains": ["YUZHAN"], "consignee": "YUZHAN TECHNOLOGY", "department": "YT",
     "extra": ["cntr_in_out"]},
    {"name": "OTHER SHIPMENT"},
]

# The carrier code at the start of a container line's MBL number (the BIC / SCAC prefix)
LINERS = {
    "OOLU": "OOCL", "OOCU": "OOCL", "ONEY": "ONE LINE", "HLCU": "HAPAG LLOYD", "HLXU": "HAPAG LLOYD",
    "MAEU": "MAERSK", "MRKU": "MAERSK", "MSCU": "MSC", "MEDU": "MSC", "CMDU": "CMA CGM", "EGLV": "EVERGREEN",
    "COSU": "COSCO", "YMLU": "YANG MING", "HDMU": "HMM", "ZIMU": "ZIM", "SITT": "SITC", "SITU": "SITC",
    "KMTU": "KMTC", "KMTC": "KMTC", "WHLC": "WAN HAI", "APLU": "APL", "ANNU": "ANL", "PCIU": "PIL",
    "NSSL": "NSSL", "RCLU": "RCL", "TSCO": "TS LINES", "IAAU": "INTERASIA",
}
SIMS_CHAPTERS = {"72", "73"}
NFMIMS_CHAPTERS = {"74", "75", "76", "78", "79", "80", "81"}


# ------------------------------------------------------------------------------------------- settings

def default_profile() -> dict:
    """A new DSR's starting settings: JUSDA's (the first customer, 17 Dec 2026)."""
    return {"name": "JUSDA", "enabled": False, "run_time": "22:00", "customer": "JUSDA", "stream": "Sea Import",
            "branches": ["MAA"], "jobs_from": "2026-11-01", "cleared_from": None, "sheets": JUSDA_SHEETS,
            "cleared_sheet": "CLEARED"}


def profile_out(p) -> dict:
    return {"id": p.id, "name": p.name, "enabled": p.enabled, "run_time": p.run_time, "customer": p.customer,
            "stream": p.stream, "branches": p.branches or [], "jobs_from": p.jobs_from.isoformat() if p.jobs_from else None,
            "cleared_from": p.cleared_from.isoformat() if p.cleared_from else None, "sheets": p.sheets or [],
            "cleared_sheet": p.cleared_sheet, "changed_by": p.changed_by,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None}


def get_profile(db: Session, tenant_id: str):
    from app.models.dsr import DsrProfile

    return db.query(DsrProfile).filter(DsrProfile.tenant_id == tenant_id).order_by(DsrProfile.created_at).first()


def valid_run_time(t: str) -> str:
    """"" when the time is fine, else why not."""
    if not RUN_TIME.match(t or ""):
        return "Run time must be HH:MM (24-hour, India time)."
    if MAINTENANCE[0] <= t < MAINTENANCE[1]:
        return f"Live IMPEX is down for maintenance from {MAINTENANCE[0]} to {MAINTENANCE[1]} - choose another time."
    return ""


def save_profile(db: Session, tenant_id: str, data: dict, *, by: str):
    from app.models.dsr import DsrProfile

    p = get_profile(db, tenant_id)
    if p is None:
        p = DsrProfile(tenant_id=tenant_id, cleared_from=_ist(_now()).date())
        db.add(p)
    for k in ("name", "enabled", "run_time", "customer", "stream", "branches", "sheets", "cleared_sheet"):
        if k in data:
            setattr(p, k, data[k])
    if "jobs_from" in data:
        p.jobs_from = date.fromisoformat(data["jobs_from"]) if data["jobs_from"] else None
    if data.get("cleared_from"):                # empty keeps the day the DSR was first saved
        p.cleared_from = date.fromisoformat(data["cleared_from"])
    p.changed_by = by
    db.commit()
    return p


# ------------------------------------------------------------------------------------------- the jobs

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ist(d: datetime) -> datetime:
    from zoneinfo import ZoneInfo

    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))


def scope_rows(db: Session, p) -> list:
    """The register's jobs of this DSR: its customer, shipment type and branches, job date on or after jobs_from."""
    from app.models.erp_job_register import ErpJobRegister

    q = db.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == p.tenant_id, ErpJobRegister.stream == p.stream,
                                        ErpJobRegister.customer.ilike(f"{(p.customer or '').strip()}%"))
    if p.branches:
        q = q.filter(ErpJobRegister.branch.in_([b.upper() for b in p.branches]))
    if p.jobs_from:
        q = q.filter(ErpJobRegister.job_date >= p.jobs_from)
    return q.order_by(ErpJobRegister.job_date, ErpJobRegister.erp_job_no).all()


def ooc_dates(db: Session, tenant_id: str, rows: list) -> dict[str, date]:
    """The OOC date of each job: the day its final OOC copy reached the OOC mailbox (by job number, else BE number)."""
    from app.models.ooc_copies import OocCopy

    nos = {r.erp_job_no for r in rows}
    be = {(r.be_sb_no or "").strip(): r.erp_job_no for r in rows if (r.be_sb_no or "").strip()}
    out: dict[str, date] = {}
    q = db.query(OocCopy).filter(OocCopy.tenant_id == tenant_id, OocCopy.copy_kind == "ooc")
    for c in q.filter((OocCopy.erp_job_no.in_(nos)) | (OocCopy.be_no.in_(list(be)))).all():
        no = c.erp_job_no if c.erp_job_no in nos else be.get((c.be_no or "").strip())
        if no and c.received_at:
            d = _ist(c.received_at).date()
            out[no] = min(out.get(no, d), d)
    return out


def details(db: Session, tenant_id: str, nos) -> dict:
    from app.models.dsr import ErpJobDetail

    nos = list(nos)
    if not nos:
        return {}
    return {d.erp_job_no: d for d in db.query(ErpJobDetail).filter(ErpJobDetail.tenant_id == tenant_id,
                                                                   ErpJobDetail.erp_job_no.in_(nos)).all()}


def is_cleared(row, ooc: date | None) -> bool:
    return ooc is not None or (row.pending_for or "").strip().upper() in DONE_STAGES


def live_jobs(db: Session, p) -> list:
    """The jobs still open (not cleared): the ones the night read opens."""
    rows = scope_rows(db, p)
    ooc = ooc_dates(db, p.tenant_id, rows)
    return [r for r in rows if not is_cleared(r, ooc.get(r.erp_job_no))]


# ------------------------------------------------------------------------------------------- the rules

def dmy(v) -> str:
    """dd.mm.yyyy from a date, "14-Dec-2026" or "21-Nov-2026 16:57"; "" when there is none."""
    if not v:
        return ""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.strftime("%d.%m.%Y")
    s = str(v).strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s.split(" ")[0], fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return s


def number(v):
    """3269.0 from "3269.000 KGS" / "57735.30"; the text itself when it is not a number; None when empty."""
    s = str(v or "").replace(",", "").strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)", s)
    if not m:
        return s or None
    f = float(m.group(1))
    return int(f) if f.is_integer() else f


def liner(mbl: str, shipping_line: str = "") -> str:
    if shipping_line:
        return shipping_line
    code = re.sub(r"[^A-Z]", "", (mbl or "").upper()[:4])
    return LINERS.get(code, "") if len(code) == 4 else ""


def sims(cths) -> str:
    chapters = {str(c)[:2] for c in (cths or []) if c}
    if chapters & SIMS_CHAPTERS:
        return "SIMS"
    if chapters & NFMIMS_CHAPTERS:
        return "NFMIMS"
    return "NA" if chapters else ""


def boe_type(heading: str, warehouse_code: str, be_type: str) -> str:
    """"MOOWR-WFD6R134" for a MOOWR warehouse job, "H/C" for home consumption, else the BE type."""
    if "MOOWR" in (heading or "").upper():
        return f"MOOWR-{warehouse_code}" if warehouse_code else "MOOWR"
    t = (be_type or "").strip().upper()
    return {"HOME": "H/C", "IN-BOND": "BOND", "EX-BOND": "EX-BOND"}.get(t, t)


def department(heading: str) -> str:
    """The B/E Heading less MOOWR and the branch words: "MOOWR -BLR-FATP-CAPEX" -> "FATP-CAPEX"."""
    drop = {"MOOWR", "BLR", "MAA", "CHENNAI", "BANGALORE", "BENGALURU"}
    parts = [t for t in re.split(r"[\s\-/]+", (heading or "").upper()) if t and t not in drop]
    return "-".join(parts)


def place(importer_branch: str) -> str:
    """"ORAGADAM - BR-0 (0)" -> "ORAGADAM"; a branch shown only by its number ("9 (9)") -> ""."""
    name = re.split(r"\s+-\s+|\s*\(", (importer_branch or "").strip())[0].strip()
    return "" if name.isdigit() else name


def sheet_for(sheets: list[dict], importer: str, also_text: str) -> dict:
    """The first sheet rule the job matches (importer contains one of importer_contains; the B/E Heading /
    importer branch / importer contain one of also_contains and none of not_contains). The last sheet takes the rest."""
    imp, text = (importer or "").upper(), (also_text or "").upper()
    for s in sheets:
        inc, also, nots = s.get("importer_contains") or [], s.get("also_contains") or [], s.get("not_contains") or []
        if inc and not any(x.upper() in imp for x in inc):
            continue
        if also and not any(x.upper() in text for x in also):
            continue
        if nots and any(x.upper() in text for x in nots):
            continue
        return s
    return sheets[-1] if sheets else {"name": "SHIPMENTS"}


def status_text(be_no: str, be_date, gld, ooc: date | None, cleared: bool) -> str:
    """JUSDA's "Daywise Process Shipment Status", from the dates we know."""
    if cleared:
        return f"CLEARED ON {dmy(ooc)}" if ooc else "CLEARED"
    parts = [f"BOE FILED {dmy(be_date)}".strip() if be_no else "UNDER BOE PROCESS"]
    if gld:
        parts.append(f"INWARD {dmy(gld)}")
    elif be_no:
        parts.append("AWAIT INWARD")
    if ooc:
        parts.append(f"OOC DONE {dmy(ooc)}")
    return ", ".join(parts)


def job_row(reg, data: dict, ooc: date | None, sheet: dict, cleared: bool) -> dict:
    """One DSR row (column key -> value) from the register row, the job's screen values and the OOC date."""
    invs = data.get("invoices") or []
    inv_no = "/".join(i["no"] for i in invs) or (reg.invoice_no or "")
    currencies = {i.get("currency") for i in invs if i.get("currency")}
    value = None
    if invs and len(currencies) <= 1:
        nums = [number(i.get("value")) for i in invs]
        value = round(sum(n for n in nums if isinstance(n, (int, float))), 2) if all(isinstance(n, (int, float)) for n in nums) else None
    be_no = data.get("be_no") or (reg.be_sb_no or "")
    be_date = data.get("be_date") or reg.be_sb_date
    mbl = data.get("mbl_no") or (reg.mbl_no or "")
    heading = data.get("be_heading", "")
    return {
        "pre_alert": dmy(data.get("job_received") or reg.job_date),
        "ref": reg.erp_job_no,
        "consignee": sheet.get("consignee") or data.get("importer") or reg.party_name or "",
        "supplier": data.get("supplier", ""),
        "batch": data.get("importer_ref_no", ""),
        "department": sheet.get("department") or department(heading),
        "description": data.get("description", ""),
        "liner": liner(mbl, data.get("shipping_line", "")),
        "mbl": mbl,
        "hbl": data.get("hbl_no") or (reg.hbl_no or ""),
        "sims": sims(data.get("cths") or ([data["cth"]] if data.get("cth") else [])),
        "fcl_lcl": data.get("consignment", ""),
        "packages": data.get("packages") or (reg.no_of_packages or ""),
        "gross_wt": number(data.get("gross_wt") or reg.gross_wt),
        "invoice_no": inv_no,
        "invoice_date": dmy(invs[0]["date"] if invs else reg.invoice_date),
        "invoice_value": value,
        "currency": invs[0].get("currency", "") if invs else "",
        "be_no": be_no,
        "be_date": dmy(be_date),
        "boe_type": boe_type(heading, data.get("warehouse_code", ""), data.get("be_type", "")),
        "cfs": data.get("cfs", ""),
        "ooc_date": dmy(ooc),
        "status": status_text(be_no, be_date, data.get("gld"), ooc, cleared),
        "delivery_place": sheet.get("delivery_place") or place(data.get("importer_branch", "")),
    }


def build(db: Session, p) -> dict:
    """The whole DSR: {"sheets": [{"name", "columns": [keys], "rows": [row dicts]}], "jobs": [...] for the screen}."""
    rows = scope_rows(db, p)
    ooc = ooc_dates(db, p.tenant_id, rows)
    det = details(db, p.tenant_id, [r.erp_job_no for r in rows])
    sheets = p.sheets or JUSDA_SHEETS
    order = [s["name"] for s in sheets] + [p.cleared_sheet or "CLEARED"]
    out: dict[str, list] = {n: [] for n in order}
    rule_of = {s["name"]: s for s in sheets}
    jobs = []
    for r in rows:
        d = det.get(r.erp_job_no)
        data = (d.data if d else None) or {}
        o = ooc.get(r.erp_job_no)
        cleared = is_cleared(r, o)
        importer = data.get("importer") or r.party_name or ""
        s = sheet_for(sheets, importer, " ".join([data.get("be_heading", ""), data.get("importer_branch", ""), importer]))
        if cleared:
            when = o or r.job_date            # no OOC date (cleared by stage): the job's own date
            if p.cleared_from and when and when < p.cleared_from:
                continue
        row = job_row(r, data, o, s, cleared)
        out[(p.cleared_sheet or "CLEARED") if cleared else s["name"]].append(row)
        jobs.append({"ref": r.erp_job_no, "job_date": r.job_date.isoformat() if r.job_date else None,
                     "sheet": (p.cleared_sheet or "CLEARED") if cleared else s["name"], "consignee": row["consignee"],
                     "be_no": row["be_no"], "ooc_date": row["ooc_date"], "status": row["status"],
                     "read_at": d.read_at.isoformat() if d and d.read_at else None, "read_error": d.error if d else ""})
    result = []
    for n in order:
        extra = set((rule_of.get(n) or {}).get("extra") or [])
        cols = [k for k, _ in COLUMNS if k not in EXTRA_COLUMNS or k in extra]
        for i, row in enumerate(out[n], 1):
            row["sno"] = i
        result.append({"name": n, "columns": cols, "rows": out[n]})
    return {"sheets": result, "jobs": jobs}


def to_excel(built: dict) -> bytes:
    """The DSR workbook: one sheet per DSR sheet, the customer's headings, one row per job."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    heads = dict(COLUMNS)
    wb = Workbook()
    wb.remove(wb.active)
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="FFF2CC")
    for sh in built["sheets"]:
        ws = wb.create_sheet(sh["name"][:31])
        ws.append([heads[k] for k in sh["columns"]])
        for c in ws[1]:
            c.font, c.fill = bold, fill
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        for row in sh["rows"]:
            ws.append([row.get(k, "") if row.get(k) is not None else "" for k in sh["columns"]])
        ws.freeze_panes = "A2"
        ws.row_dimensions[1].height = 45
        for i, k in enumerate(sh["columns"], 1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 48 if k == "status" else (6 if k == "sno" else 18)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def file_name(p, today: date | None = None) -> str:
    today = today or _ist(_now()).date()
    return f"{today:%d.%m.%Y} -{(p.name or 'Customer').strip()} of DSR.xlsx"


# ------------------------------------------------------------------------------------------- the night read

def in_maintenance(now: datetime | None = None) -> bool:
    """Live IMPEX's nightly maintenance window (India time): no read starts, and a running read stops."""
    return MAINTENANCE[0] <= _ist(now or _now()).strftime("%H:%M") < MAINTENANCE[1]


def due(db: Session, now: datetime | None = None) -> list[dict]:
    """DSRs whose night read is due: switched on, India time at or past run_time today, not run yet today, and
    not inside Live IMPEX's maintenance window."""
    from app.models.dsr import DsrProfile
    from app.models.erp_learning import ErpLearningRun

    ist = _ist(now or _now())
    hm = ist.strftime("%H:%M")
    if in_maintenance(now):
        return []
    out = []
    for p in db.query(DsrProfile).filter(DsrProfile.enabled.is_(True)).all():
        if valid_run_time(p.run_time) or hm < p.run_time:
            continue
        slot = ist.date().isoformat()
        done = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == p.tenant_id)
                .order_by(ErpLearningRun.created_at.desc()).limit(10).all())
        if any((r.report or {}).get("slot") == slot for r in done):
            continue
        out.append({"tenant_id": p.tenant_id, "slot": slot})
    return out


def request(db: Session, *, tenant_id: str, by: str) -> dict:
    """"Read now": a requested run for the ERP server's scheduler (one at a time)."""
    from app.models.erp_learning import ErpLearningRun

    if in_maintenance():
        return {"error": f"Live IMPEX is down for maintenance from {MAINTENANCE[0]} to {MAINTENANCE[1]} - "
                         f"press Read now after {MAINTENANCE[1]}."}
    busy = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id,
                                           ErpLearningRun.status.in_(("requested", "running"))).first()
    if busy is not None:
        return {"error": f"A DSR read is already {busy.status}."}
    run = ErpLearningRun(kind=KIND, tenant_id=tenant_id, status="requested", counts={},
                         report={"trigger": "manual", "by": by})
    db.add(run)
    db.commit()
    return {"run": {"id": run.id, "status": run.status}}


def runs(db: Session, tenant_id: str, limit: int = 8) -> list[dict]:
    from app.models.erp_learning import ErpLearningRun

    q = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id)
         .order_by(ErpLearningRun.created_at.desc()).limit(limit))
    return [{"id": r.id, "status": r.status, "error": r.error, "trigger": (r.report or {}).get("trigger", ""),
             "counts": r.counts or {}, "created_at": r.created_at.isoformat() if r.created_at else None,
             "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r in q]


def save_detail(db: Session, tenant_id: str, job_no: str, data: dict | None, error: str = "") -> None:
    from app.models.dsr import ErpJobDetail

    d = db.query(ErpJobDetail).filter(ErpJobDetail.tenant_id == tenant_id, ErpJobDetail.erp_job_no == job_no).first()
    if d is None:
        d = ErpJobDetail(tenant_id=tenant_id, erp_job_no=job_no, data={})
        db.add(d)
    if data:                                   # a failed read keeps the values read before
        d.data, d.read_at, d.error, d.tries = data, _now(), "", 0
    else:
        d.error, d.tries = (error or "nothing could be read")[:500], (d.tries or 0) + 1
    db.commit()


def run(db: Session, tenant_id: str, *, reader=None) -> dict:
    """Read every live job of the tenant's DSR from Live IMPEX: one login per Live IMPEX branch + Air/Sea list
    (spare login, read only). `reader(branch, mode, rows, on_done)` replaces the ERP visit (tests)."""
    from app.core.erp_learning import schedule
    from app.core.ooc_quotation_read import login_branch
    from app.integrations.erp_quotation_read import job_mode

    p = get_profile(db, tenant_id)
    if p is None:
        return {"error": "no DSR set up"}
    sch = schedule(db)
    rows = live_jobs(db, p)
    seen = details(db, tenant_id, [r.erp_job_no for r in rows])
    never = datetime.min.replace(tzinfo=timezone.utc)

    def last_read(r) -> datetime:              # never read first, then the oldest read: a cut-short read goes on next time
        at = seen[r.erp_job_no].read_at if r.erp_job_no in seen else None
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)) if at else never

    rows.sort(key=last_read)
    out = {"jobs": len(rows), "read": 0, "failed": 0, "no_branch_login": 0, "left_for_maintenance": 0}
    groups: dict[tuple[str, str], list] = {}
    for r in rows:
        br = login_branch(r.erp_job_no, sch)
        if not br:
            out["no_branch_login"] += 1
            continue
        groups.setdefault((br, job_mode(r.erp_job_no)), []).append(r)

    def on_done(row, result: dict) -> None:
        got = (result or {}).get("show_me") or {}
        data = got.get("data") or {}
        err = (result or {}).get("error") or got.get("error") or ""
        save_detail(db, tenant_id, row.erp_job_no, data, err)
        out["read" if data else "failed"] += 1

    def stop() -> bool:                        # Live IMPEX goes down for maintenance: stop, the rest wait for next time
        return in_maintenance()

    for (branch, mode), items in groups.items():
        if stop():
            out["left_for_maintenance"] += len(items)
            continue
        try:
            (reader or _read_from_erp)(branch, mode, items, on_done, stop)
        except Exception as exc:  # noqa: BLE001 - one branch never stops the others
            logger.warning("DSR read %s %s failed", branch, mode, exc_info=True)
            db.rollback()
            for r in items:
                save_detail(db, tenant_id, r.erp_job_no, None, f"{type(exc).__name__}: {str(exc)[:300]}")
                out["failed"] += 1
    out["left_for_maintenance"] += max(out["jobs"] - out["no_branch_login"] - out["read"] - out["failed"]
                                       - out["left_for_maintenance"], 0)
    return out


def _read_from_erp(branch: str, mode: str, rows: list, on_done, stop=lambda: False) -> None:
    from app.core.erp_final_pull import run_final_pull
    from app.db.session import SessionLocal
    from app.integrations.erp_job_details_read import details_step

    today = _ist(_now()).date()
    todo = list(rows)
    by_no = {r.erp_job_no: r for r in todo}

    def next_job():
        if not todo or stop():
            return None
        r = todo.pop(0)
        return {"job_no": r.erp_job_no, "age_days": max((today - r.job_date).days, 0) if r.job_date else 30}

    db = SessionLocal()                         # run_final_pull logs its own pull on this session
    try:
        rep = run_final_pull(db, next_job=next_job, mode=mode, branch=branch, show_me=details_step(),
                             on_job_done=lambda item, jr: on_done(by_no[item["job_no"]], jr),
                             discover=False, accept_portal_prompt=True, end_other_session=True)
    finally:
        db.close()
    if rep.get("error") and not rep.get("jobs"):
        raise RuntimeError(rep["error"])

