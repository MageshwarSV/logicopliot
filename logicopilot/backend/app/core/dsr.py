"""DSR - Daily Status Report: one paying customer's open shipments and where each stands, as the customer's own Excel.

Many per company (29 Dec 2026): one per customer and branch, each with its own columns, sheets, mail and typed values.
The customers' layouts are data (app/core/dsr_formats.py); a DSR starts from one and is its own after that.

Where each value comes from, the first that has one:
  * what the staff typed for that job and column (dsr_cells) - it wins and survives every rebuild;
  * the job's own screen in Live IMPEX (erp_job_details, app/core/job_details.py - read only): General, Shipment,
    Invoice with the duty split, Product, Bond, the milestones of its Tracking tab, ICEGATE's messages;
  * the ERP job register (erp_job_register): job number + date, importer, BE number + date, MBL / HBL, stage;
  * the linked Cargora job (what was read from its papers): supplier, vessel name + voyage, containers, MBL / HBL;
  * OOC Copy Automation (ooc_copies): the OOC date, else the Tracking / Icegate tab's;
  * ICEGATE's IGM enquiry by MBL (same module): the containers of a job whose papers had none, the IGM;
  * the LDB container site (app/core/container_places.py): the CFS or DPD, and the port in / out + CFS dates;
  * rules: SIMS / NFMIMS from the CTH chapter, the liner from the MBL's carrier prefix, "MOOWR-<warehouse code>";
  * the sheet's and the column's fixed values.
A heading without a sure source (ETA, ETD, forwarder, checklist date ...) stays empty until it is typed.

No robot of its own: the quotation robot reads a job in full in its own visit, and its night turn (run() below) looks
at the open jobs of the switched-on DSRs again. On the branch logins, an ERP entry always goes first.

A job is CLEARED once its OOC date is known or its stage is Delivery / Docket Closed. CLEARED keeps only jobs
cleared on or after the profile's cleared_from (the DSR's history starts when it goes live).
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.core.dsr_formats import FORMATS, JUSDA_SHEETS, SOURCES, start

logger = logging.getLogger(__name__)

KIND = "dsr"
MAINTENANCE = ("00:30", "01:30")            # Live IMPEX is down for maintenance: never run in this window
DONE_STAGES = ("DELIVERY", "DOCKET CLOSED", "DELIVERED", "COMPLETED")
RUN_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

EXTRA_COLUMNS = {"cntr_in_out"}             # a DSR with a sheet that lists it in "extra" shows it only there (JUSDA: YT)
RUN_LIMIT_S = 110 * 60                      # the night turn stops by itself; what is left is read first next time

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

SETTINGS = ("name", "enabled", "run_time", "match_by", "customer", "stream", "branches", "format", "columns", "cleared_columns",
            "sheets", "cleared_sheet", "mail_mode", "mailbox_id", "mail_to", "mail_cc", "send_time", "send_days",
            "mail_subject", "mail_body", "hold_after_hours", "mail_search")


def default_profile(fmt: str = "jusda") -> dict:
    """A new DSR's starting settings, from one of the layouts."""
    return start(fmt)


def profile_out(p) -> dict:
    out = {k: getattr(p, k) for k in SETTINGS}
    out.update(id=p.id, branches=p.branches or [], sheets=p.sheets or [], columns=columns_of(p),
               cleared_columns=p.cleared_columns or [], send_days=p.send_days if p.send_days is not None else [0, 1, 2, 3, 4, 5],
               jobs_from=p.jobs_from.isoformat() if p.jobs_from else None,
               cleared_from=p.cleared_from.isoformat() if p.cleared_from else None, changed_by=p.changed_by,
               updated_at=p.updated_at.isoformat() if p.updated_at else None)
    return out


def columns_of(p) -> list[dict]:
    return p.columns or (FORMATS.get(p.format) or FORMATS["jusda"])["columns"]


def profiles(db: Session, tenant_id: str) -> list:
    from app.models.dsr import DsrProfile

    return db.query(DsrProfile).filter(DsrProfile.tenant_id == tenant_id).order_by(DsrProfile.created_at).all()


def get_profile(db: Session, tenant_id: str, profile_id: str):
    from app.models.dsr import DsrProfile

    p = db.get(DsrProfile, profile_id)
    return p if p is not None and p.tenant_id == tenant_id else None


def valid_run_time(t: str) -> str:
    """"" when the time is fine, else why not."""
    if not RUN_TIME.match(t or ""):
        return "Run time must be HH:MM (24-hour, India time)."
    if MAINTENANCE[0] <= t < MAINTENANCE[1]:
        return f"Live IMPEX is down for maintenance from {MAINTENANCE[0]} to {MAINTENANCE[1]} - choose another time."
    return ""


def same_jobs(db: Session, tenant_id: str, data: dict, but: str = "") -> str:
    """The name of another DSR of the same customer at one of these branches, "" when there is none: one DSR per
    customer and branch."""
    mine = {b.upper() for b in data.get("branches") or []}
    for o in profiles(db, tenant_id):
        theirs = {b.upper() for b in o.branches or []}
        if (o.id != but and o.stream == data.get("stream") and o.match_by == data.get("match_by")
                and (o.customer or "").strip().upper() == (data.get("customer") or "").strip().upper()
                and (not mine or not theirs or mine & theirs)):
            return o.name
    return ""


def save_profile(db: Session, tenant_id: str, data: dict, *, by: str, p=None):
    from app.models.dsr import DsrProfile

    if p is None:
        p = DsrProfile(tenant_id=tenant_id, cleared_from=_ist(_now()).date())
        db.add(p)
    for k in SETTINGS:
        if k in data:
            setattr(p, k, data[k])
    if "jobs_from" in data:
        p.jobs_from = date.fromisoformat(data["jobs_from"]) if data["jobs_from"] else None
    if data.get("cleared_from"):                # empty keeps the day the DSR was first saved
        p.cleared_from = date.fromisoformat(data["cleared_from"])
    p.changed_by = by
    db.commit()
    return p


def delete_profile(db: Session, p) -> None:
    """The DSR and what was typed on it. Its mail log stays."""
    from app.models.dsr import DsrCell

    db.query(DsrCell).filter(DsrCell.profile_id == p.id).delete(synchronize_session=False)
    db.delete(p)
    db.commit()


# ------------------------------------------------------------------------------------------- typed values

def typed(db: Session, p) -> dict[str, dict[str, str]]:
    """{job number: {column key: what the staff typed}}"""
    from app.models.dsr import DsrCell

    out: dict[str, dict[str, str]] = {}
    for c in db.query(DsrCell).filter(DsrCell.profile_id == p.id).all():
        out.setdefault(c.erp_job_no, {})[c.column_key] = c.value
    return out


def type_cell(db: Session, p, job_no: str, key: str, value: str, *, by: str) -> None:
    """Keep what a person typed; an empty value gives the cell back to what is read."""
    from app.models.dsr import DsrCell

    c = (db.query(DsrCell).filter(DsrCell.profile_id == p.id, DsrCell.erp_job_no == job_no, DsrCell.column_key == key)
         .first())
    value = (value or "").strip()
    if not value:
        if c is not None:
            db.delete(c)
    elif c is None:
        db.add(DsrCell(tenant_id=p.tenant_id, profile_id=p.id, erp_job_no=job_no, column_key=key, value=value, changed_by=by))
    else:
        c.value, c.changed_by = value, by
    db.commit()


# ------------------------------------------------------------------------------------------- the jobs

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ist(d: datetime) -> datetime:
    from zoneinfo import ZoneInfo

    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def scope_rows(db: Session, p, nos=None) -> list:
    """The register's jobs of this DSR: its customer, shipment type and branches, job date on or after jobs_from.
    nos: only among these job numbers."""
    from app.models.erp_job_register import ErpJobRegister

    name = (p.customer or "").strip()
    if not name:
        return []
    col = {"importer": ErpJobRegister.party_name, "quotation": ErpJobRegister.quotation}.get(p.match_by, ErpJobRegister.customer)

    q = db.query(ErpJobRegister).filter(ErpJobRegister.tenant_id == p.tenant_id, ErpJobRegister.stream == p.stream,
                                        col.istartswith(name, autoescape=True))
    if nos is not None:
        q = q.filter(ErpJobRegister.erp_job_no.in_(list(nos)))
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


# DSR value -> the Tracking tab's milestone (compared without case; the ERP admin can rename them)
STONES = {"assessed_date": "assessed", "duty_paid_date": "duty paid", "do_date": "do collect", "exam_date": "examined",
          "ooc_milestone": "out of charge", "delivery_date": "delivery", "empty_date": "empty container received",
          "cfs_arrival_date": "cfs container arrival", "destuff_date": "destuffing"}


def stone(data: dict, key: str) -> str:
    """The date of one milestone as the screen has it, "" when it has none."""
    want = STONES[key]
    return next((v for k, v in (data.get("milestones") or {}).items() if k.strip().lower() == want), "") or ""


def screen_date(v) -> date | None:
    try:
        return datetime.strptime(str(v or "").split(" ")[0], "%d-%b-%Y").date()
    except ValueError:
        return None


def all_ooc_dates(db: Session, tenant_id: str, rows: list, det: dict) -> dict[str, date]:
    """ooc_dates(), and for a job without an OOC mail: the ERP's Out of charge milestone, else ICEGATE's message."""
    out = ooc_dates(db, tenant_id, rows)
    for r in rows:
        d = det.get(r.erp_job_no)
        if r.erp_job_no not in out and d is not None and d.data:
            when = screen_date(stone(d.data, "ooc_milestone")) or screen_date(d.data.get("ooc_message"))
            if when:
                out[r.erp_job_no] = when
    return out


# What a linked Cargora job read from its papers -> its field names there, best first
LINKED = {"supplier": ("Supplier Name", "shipper"), "vessel": ("vessel_name",), "voyage": ("voyage_number",),
          "container_no": ("container_number",), "container_type": ("container_type", "ContainerTypeCode"),
          "mbl": ("MBL No",), "hbl": ("HBL No",)}


def linked_values(db: Session, tenant_id: str, rows: list) -> dict[str, dict]:
    """{ERP job number: {supplier, vessel, voyage: text; container_no, container_type: [..]}} of the linked Cargora
    jobs - what a person corrected wins over what was read."""
    from app.models.job import JobFieldValue as V

    jobs = {r.cargora_job_id: r.erp_job_no for r in rows if r.cargora_job_id}
    if not jobs:
        return {}
    labels = [x for names in LINKED.values() for x in names]
    found: dict[str, dict[str, list]] = {}
    for v in (db.query(V).filter(V.tenant_id == tenant_id, V.job_id.in_(list(jobs)), V.label_name.in_(labels))
              .order_by(V.set_index, V.row_index).all()):
        text = " ".join((v.corrected_value or v.extracted_value or "").split())
        if text:
            found.setdefault(jobs[v.job_id], {}).setdefault(v.label_name, []).append(text)
    out: dict[str, dict] = {}
    for no, got in found.items():
        o = out[no] = {}
        for key, names in LINKED.items():
            vals = next((got[n] for n in names if n in got), [])
            if key == "container_no":
                o[key] = list(dict.fromkeys(vals))
            elif key == "container_type":
                o[key] = vals
            elif vals:
                o[key] = vals[0]
    return out


def container_sizes(numbers: list, types: list) -> tuple:
    """(number of containers, 20 ft, 40 ft) - the sizes only when every container's size is known."""
    n = len(numbers)
    if not n:
        return None, None, None
    per = types if len(types) == n else (types * n if len(set(types)) == 1 and len(types) == 1 else [])
    sizes = [m.group(0)[0] if (m := re.search(r"[24][025]", t)) else "" for t in per]
    if not sizes or not all(sizes):
        return n, None, None
    return n, sizes.count("2"), sizes.count("4")


def is_cleared(row, ooc: date | None) -> bool:
    return ooc is not None or (row.pending_for or row.pending_before or "").strip().upper() in DONE_STAGES


def live_jobs(db: Session, p) -> list:
    """The jobs still open (not cleared): the ones the night turn opens."""
    rows = scope_rows(db, p)
    ooc = all_ooc_dates(db, p.tenant_id, rows, details(db, p.tenant_id, [r.erp_job_no for r in rows]))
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
    """"ORAGADAM - BR-0 (0)" -> "ORAGADAM"; a branch shown only by its number ("9 (9)", "BRANCH # 1 (1)") -> ""."""
    name = re.split(r"\s+-\s+|\s*\(", (importer_branch or "").strip())[0].strip()
    return "" if re.fullmatch(r"(?:BRANCH|BR)?[\s#.:-]*\d+", name, re.I) else name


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


def station(job_no: str) -> str:
    from app.integrations.erp_quotation_read import job_branch

    return (job_branch(job_no) or job_no.split("/")[0]).upper()


def port_code(text: str) -> str:
    """"(INMAA1) Chennai Sea" -> "INMAA1"."""
    m = re.search(r"\((IN[A-Z0-9]{3,4})\)", text or "")
    return m.group(1) if m else ""


def _joined(*parts, by: str = " / ") -> str:
    return by.join(str(x) for x in parts if x not in (None, ""))


def job_row(reg, data: dict, ooc: date | None, sheet: dict, cleared: bool, linked: dict | None = None,
            place_of: dict | None = None) -> dict:
    """One DSR row (column key -> value) from the register row, the job's screen values, the linked Cargora job's, the
    OOC date and where its containers are (container_places.values)."""
    linked, place_of = linked or {}, place_of or {}
    boxes = linked.get("container_no") or []
    n_boxes, n20, n40 = container_sizes(boxes, linked.get("container_type") or [])
    invs = data.get("invoices") or []
    inv_no = "/".join(i["no"] for i in invs) or (reg.invoice_no or "")
    currencies = {i.get("currency") for i in invs if i.get("currency")}
    value = None
    if invs and len(currencies) <= 1:
        nums = [number(i.get("value")) for i in invs]
        value = round(sum(n for n in nums if isinstance(n, (int, float))), 2) if all(isinstance(n, (int, float)) for n in nums) else None
    be_no = data.get("be_no") or (reg.be_sb_no or "")
    be_date = data.get("be_date") or reg.be_sb_date
    mbl = data.get("mbl_no") or reg.mbl_no or linked.get("mbl", "")
    igm = linked.get("igm")
    heading = data.get("be_heading", "")
    packages = data.get("packages") or (reg.no_of_packages or "")
    return {
        "pre_alert": dmy(data.get("job_received") or reg.job_date),
        "ref": reg.erp_job_no,
        "consignee": sheet.get("consignee") or data.get("importer") or reg.party_name or "",
        "supplier": linked.get("supplier", ""),
        "batch": data.get("importer_ref_no", ""),
        "department": sheet.get("department") or department(heading),
        "description": data.get("description", ""),
        "liner": liner(mbl, data.get("shipping_line", "")),
        "mbl": mbl,
        "hbl": data.get("hbl_no") or reg.hbl_no or linked.get("hbl", ""),
        "sims": sims(data.get("cths") or ([data["cth"]] if data.get("cth") else [])),
        "fcl_lcl": data.get("consignment", ""),
        "packages": packages,
        "gross_wt": number(data.get("gross_wt") or reg.gross_wt),
        "invoice_no": inv_no,
        "invoice_date": dmy(invs[0]["date"] if invs else reg.invoice_date),
        "invoice_value": value,
        "currency": invs[0].get("currency", "") if invs else "",
        "be_no": be_no,
        "be_date": dmy(be_date),
        "boe_type": boe_type(heading, data.get("warehouse_code", ""), data.get("be_type", "")),
        "cfs": data.get("cfs") or place_of.get("cfs", ""),
        "cntr_in_out": place_of.get("cntr_in_out", ""),
        "ooc_date": dmy(ooc),
        "status": status_text(be_no, be_date, data.get("gld"), ooc, cleared),
        "job_date": dmy(reg.job_date),
        "stream": (reg.stream or "").upper(),
        "station": station(reg.erp_job_no),
        "port_code": port_code(reg.dest_port),
        "port_of_shipment": re.sub(r"\s*\([A-Z]{5}\)$", "", data.get("port_of_shipment", "")),
        "country_of_origin": data.get("country_of_origin", ""),
        "hbl_date": dmy(data.get("hbl_date")),
        "containers": n_boxes, "c20": n20, "c40": n40,
        "container_no": ", ".join(boxes),
        "container_type": ", ".join(dict.fromkeys(linked.get("container_type") or [])),
        "vessel": _joined(linked.get("vessel"), linked.get("voyage") or (data.get("voyage") if linked.get("vessel") else "")),
        "pkg_weight": _joined(packages, data.get("gross_wt") or reg.gross_wt, by=" - "),
        "igm_no": data.get("igm_no") or (igm.igm_no if igm else ""),
        "igm_date": dmy(data.get("igm_date") or (igm.igm_date if igm else None)),
        "be_no_date": _joined(be_no, dmy(be_date)) if be_no else "",
        "be_type": data.get("be_type") or (reg.doc_type or ""),
        "bcd": number(data.get("bcd")), "sws": number(data.get("sws")), "igst": number(data.get("igst")),
        "ass_value": number(data.get("assessable_value")), "duty_total": number(data.get("duty_total")),
        "inward_date": dmy(data.get("gld") or stone(data, "cfs_arrival_date") or (igm.inward_date if igm else None)),
        "duty_came": f"DUTY CAME ON : {dmy(stone(data, 'assessed_date'))}" if stone(data, "assessed_date") else "",
        **{k: dmy(stone(data, k)) for k in STONES if k != "ooc_milestone"},
        "cfs_arrival_date": dmy(stone(data, "cfs_arrival_date") or place_of.get("cfs_arrival_date")),
        "gate_pass_date": dmy(data.get("gate_pass")),
        "cleared_date": dmy(stone(data, "delivery_date") or ooc) if cleared else "",
        "erp_remarks": data.get("remarks", ""), "customer_remark": data.get("customer_remark", ""),
        "delivery_place": sheet.get("delivery_place") or place(data.get("importer_branch", "")),
    }


def sheet_columns(p, rule: dict | None, cleared: bool = False) -> list[dict]:
    """The columns of one sheet: its own, else the DSR's (the cleared sheet can have its own list)."""
    cols = (rule or {}).get("columns") or (p.cleared_columns if cleared else None) or columns_of(p)
    extra = set((rule or {}).get("extra") or [])
    elsewhere = {k for s in p.sheets or JUSDA_SHEETS for k in s.get("extra") or []} & EXTRA_COLUMNS
    return [c for c in cols if c["key"] not in elsewhere or c["key"] in extra]


def editable_keys(p) -> set[str]:
    """Every column a person may type in (all of them, but the serial and job numbers)."""
    rules = [(s, False) for s in p.sheets or JUSDA_SHEETS] + [(None, True)]
    return {c["key"] for s, cl in rules for c in sheet_columns(p, s, cl)} - {"sno", "ref"}


def build(db: Session, p) -> dict:
    """The whole DSR: {"sheets": [{"name", "columns": [keys], "heads": {key: heading}, "rows": [row dicts]}],
    "jobs": [...] for the screen, "typed": {job: {key: value}}}."""
    from app.core import container_places

    rows = scope_rows(db, p)
    det = details(db, p.tenant_id, [r.erp_job_no for r in rows])
    ooc = all_ooc_dates(db, p.tenant_id, rows, det)
    linked = linked_values(db, p.tenant_id, rows)
    linked = container_places.with_igm(db, p.tenant_id, rows, det, linked)
    places = container_places.values(db, p.tenant_id, rows, linked, ooc)
    linked = container_places.only_checked(linked, places)
    hand = typed(db, p)
    sheets = p.sheets or JUSDA_SHEETS
    own = [s for s in sheets if not s.get("every_job")]
    cleared_name = (p.cleared_sheet or "").strip()
    out: dict[str, list] = {s["name"]: [] for s in sheets}
    if cleared_name:
        out[cleared_name] = []
    jobs = []
    for r in rows:
        d = det.get(r.erp_job_no)
        data = (d.data if d else None) or {}
        o = ooc.get(r.erp_job_no)
        cleared = is_cleared(r, o)
        importer = data.get("importer") or r.party_name or ""
        s = sheet_for(own, importer, " ".join([data.get("be_heading", ""), data.get("importer_branch", ""), importer]))
        if cleared:
            when = o or r.job_date            # no OOC date (cleared by stage): the job's own date
            if p.cleared_from and when and when < p.cleared_from:
                continue
        row = job_row(r, data, o, s, cleared, linked.get(r.erp_job_no), places.get(r.erp_job_no))
        mine = hand.get(r.erp_job_no) or {}
        name = cleared_name if cleared and cleared_name else s["name"]
        for sheet_name in [name] + [x["name"] for x in sheets if x.get("every_job")]:
            rule = None if cleared and sheet_name == cleared_name else next((x for x in sheets if x["name"] == sheet_name), None)
            cols = sheet_columns(p, rule, cleared=rule is None)
            fixed = {c["key"]: c["value"] for c in cols if c.get("value")}
            out.setdefault(sheet_name, []).append({**row, **fixed, **{k: v for k, v in mine.items() if v}, "ref": r.erp_job_no})
        shown = {**row, **mine}
        jobs.append({"ref": r.erp_job_no, "job_date": r.job_date.isoformat() if r.job_date else None, "sheet": name,
                     "cleared": cleared, "consignee": shown["consignee"], "be_no": shown["be_no"], "ooc_date": shown["ooc_date"],
                     "status": shown["status"], "read_at": _aware(d.read_at).isoformat() if d and d.read_at else None,
                     "read_error": d.error if d else ""})
    result = []
    for n, rows_ in out.items():
        rule = next((x for x in sheets if x["name"] == n), None)
        cols = sheet_columns(p, rule, cleared=rule is None)
        for i, row in enumerate(rows_, 1):
            row["sno"] = i
        result.append({"name": n, "columns": [c["key"] for c in cols], "heads": {c["key"]: c["label"] for c in cols},
                       "rows": rows_})
    return {"sheets": result, "jobs": jobs, "typed": hand}


def to_excel(built: dict, company: str = "") -> bytes:
    """The DSR workbook: one sheet per DSR sheet, the customer's headings, one row per job. Text is written as text:
    a typed or printed value that starts with "=" never becomes a formula."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.creator = company or "DSR"
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="FFF2CC")
    for sh in built["sheets"]:
        ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", "-", sh["name"])[:31])
        lines = [[sh["heads"][k] for k in sh["columns"]]]
        lines += [["" if row.get(k) is None else row[k] for k in sh["columns"]] for row in sh["rows"]]
        for y, line in enumerate(lines, 1):
            for x, v in enumerate(line, 1):
                if v == "":
                    continue
                if isinstance(v, str):
                    v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
                c = ws.cell(row=y, column=x, value=v)
                if isinstance(v, str):
                    c.data_type = "s"
        for c in ws[1]:
            c.font, c.fill = bold, fill
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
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


# ------------------------------------------------------------------------------------------- the night turn

def in_maintenance(now: datetime | None = None) -> bool:
    """Live IMPEX's nightly maintenance window (India time): no read starts, and a running read stops."""
    return MAINTENANCE[0] <= _ist(now or _now()).strftime("%H:%M") < MAINTENANCE[1]


def _bond_tenants(db: Session) -> list[str]:
    from datetime import timedelta

    from app.core.boe_first_copy import ERP_CAN_TELL, REMATCH_DAYS
    from app.models.boe_first_copy import BoeFirstCopy

    since = _now() - timedelta(days=REMATCH_DAYS)
    return [t for (t,) in db.query(BoeFirstCopy.tenant_id).filter(BoeFirstCopy.status.in_(ERP_CAN_TELL),
                                                                  BoeFirstCopy.created_at >= since).distinct()]


def due(db: Session, now: datetime | None = None) -> list[dict]:
    """Companies whose night turn is due: a switched-on DSR (the earliest run time counts) or a bonded job waiting for
    its values, India time at or past it, not run yet today, and not inside Live IMPEX's maintenance window."""
    from app.models.dsr import DsrProfile
    from app.models.erp_learning import ErpLearningRun

    ist = _ist(now or _now())
    if in_maintenance(now):
        return []
    times: dict[str, str] = {}
    for p in db.query(DsrProfile).filter(DsrProfile.enabled.is_(True)).all():
        if not valid_run_time(p.run_time):
            times[p.tenant_id] = min(times.get(p.tenant_id, p.run_time), p.run_time)
    for tid in _bond_tenants(db):
        times.setdefault(tid, "22:00")
    slot, out = ist.date().isoformat(), []
    for tid, at in times.items():
        if ist.strftime("%H:%M") < at:
            continue
        done = (db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tid)
                .order_by(ErpLearningRun.created_at.desc()).limit(10).all())
        if not any((r.report or {}).get("slot") == slot for r in done):
            out.append({"tenant_id": tid, "slot": slot})
    return out


def request(db: Session, *, tenant_id: str, by: str, profile_id: str = "") -> dict:
    """"Read now": a requested run for the ERP server's scheduler (one at a time). profile_id: only that DSR, also when
    its night read is off."""
    from app.models.erp_learning import ErpLearningRun

    if in_maintenance():
        return {"error": f"Live IMPEX is down for maintenance from {MAINTENANCE[0]} to {MAINTENANCE[1]} - "
                         f"press Read now after {MAINTENANCE[1]}."}
    busy = db.query(ErpLearningRun).filter(ErpLearningRun.kind == KIND, ErpLearningRun.tenant_id == tenant_id,
                                           ErpLearningRun.status.in_(("requested", "running"))).first()
    if busy is not None:
        return {"error": f"A DSR read is already {busy.status}."}
    run = ErpLearningRun(kind=KIND, tenant_id=tenant_id, status="requested", counts={},
                         report={"trigger": "manual", "by": by, "profile_id": profile_id})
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


def to_read(db: Session, tenant_id: str, profile_id: str = "") -> tuple[list, dict[str, str]]:
    """(register rows, {job number: full / bond / light}): the open jobs of the switched-on DSRs (or of the one DSR
    asked for), and the bonded jobs a first copy waits on. The one read longest ago first; a job that could not be
    opened last time comes after all others (fewest tries first), so it never holds them up."""
    from app.core import job_details as jd

    mine = [p for p in profiles(db, tenant_id) if (p.id == profile_id if profile_id else p.enabled)]
    rows = {r.erp_job_no: r for p in mine for r in live_jobs(db, p)}
    dsr_nos = set(rows)
    if not profile_id:
        rows.update({r.erp_job_no: r for r in jd.waiting_bond_jobs(db, tenant_id) if r.erp_job_no not in rows})
    seen = details(db, tenant_id, rows)
    kinds = {}
    for no in rows:
        d = seen.get(no)
        if no in dsr_nos:
            kinds[no] = jd.FULL if jd.needs_full(d) else jd.LIGHT
        else:
            kinds[no] = jd.BOND
    never = datetime.min.replace(tzinfo=timezone.utc)

    def turn(r) -> tuple:
        d = seen.get(r.erp_job_no)
        return (d.tries or 0, _aware(d.read_at) or never) if d is not None else (0, never)

    order = sorted(rows.values(), key=turn)
    return order, kinds


def run(db: Session, tenant_id: str, *, profile_id: str = "", reader=None, since: datetime | None = None) -> dict:
    """The quotation robot's night turn over to_read()'s jobs: one list per branch + Air/Sea, on the branch logins (each
    branch at the same time, one job at a time, an ERP entry always first) or the spare login, as the quotation read.
    `reader(branch, mode, rows, on_done, stop)` replaces the ERP visit (tests). `since`: the run goes on after a restart
    of the server - the jobs read from that moment on are not read again."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from app.core import job_details as jd
    from app.core import ooc_quotation_read as oq
    from app.core.branch_reads import NotNow
    from app.core.erp_learning import schedule
    from app.integrations.erp_quotation_read import job_mode
    from app.models.erp_job_register import ErpJobRegister as R

    sch = schedule(db)
    logins = oq.branch_logins(db, tenant_id)
    rows, kinds = to_read(db, tenant_id, profile_id)
    if since is not None:
        seen = details(db, tenant_id, [r.erp_job_no for r in rows])
        rows = [r for r in rows if r.erp_job_no not in seen or not seen[r.erp_job_no].read_at
                or _aware(seen[r.erp_job_no].read_at) < since]
    out = {"jobs": len(rows), "read": 0, "failed": 0, "no_branch_login": 0, "left": 0}
    groups: dict[tuple[str, str], list] = {}
    for r in rows:
        if logins is not None:
            br = (logins.get(oq._code(r.erp_job_no)) or {}).get("branch", "")
        else:
            br = oq.login_branch(r.erp_job_no, sch)
        if not br:
            out["no_branch_login"] += 1
            continue
        groups.setdefault((br, job_mode(r.erp_job_no)), []).append(r)
    ends, lock, today = time.monotonic() + RUN_LIMIT_S, threading.Lock(), _ist(_now()).date()

    def stop() -> bool:                        # maintenance, or long enough: the rest is read first next time
        return in_maintenance() or time.monotonic() > ends

    def one_group(sess: Session, branch: str, mode: str, items: list) -> None:
        if stop():
            return
        done: set[str] = set()

        def on_done(row, result: dict) -> None:
            result = result or {}
            with lock:
                ok = jd.save(sess, tenant_id, row.erp_job_no, result.get("show_me"), result.get("error") or "")
                done.add(row.erp_job_no)
                out["read" if ok else "failed"] += 1

        try:
            if reader is not None:
                reader(branch, mode, items, on_done, stop)
            elif logins is not None:
                oq._read_on_branch(sess, logins[oq._code(items[0].erp_job_no)], mode, items, on_done, today,
                                   step=jd.look(kinds), stop=stop, go_on=True)
            else:
                oq._read_from_erp(sess, branch, mode, items, on_done, today, step=jd.look(kinds), stop=stop)
        except NotNow as exc:                  # busy with ERP entries or not logged in: nothing wrong with the jobs
            logger.info("DSR read %s %s: %s", branch, mode, exc)
            with lock:
                sess.rollback()
                out["not_now"] = out.get("not_now", 0) + 1
        except Exception as exc:  # noqa: BLE001 - one branch never stops the others
            logger.warning("DSR read %s %s failed", branch, mode, exc_info=True)
            with lock:
                sess.rollback()
                for r in items:
                    if r.erp_job_no not in done:
                        jd.save(sess, tenant_id, r.erp_job_no, None, f"{type(exc).__name__}: {str(exc)[:300]}")
                        out["failed"] += 1

    branches = list(dict.fromkeys(b for b, _m in groups))
    if reader is None and logins is not None and len(branches) > 1:
        ids = {k: [r.id for r in v] for k, v in groups.items()}
        db.commit()

        def one_branch(branch: str) -> None:
            with Session(bind=db.get_bind()) as sess:
                for (b, mode), rid in ids.items():
                    if b == branch:
                        with lock:
                            got = {r.id: r for r in sess.query(R).filter(R.id.in_(rid)).all()}
                        one_group(sess, b, mode, [got[i] for i in rid if i in got])

        with ThreadPoolExecutor(max_workers=len(branches), thread_name_prefix="dsr") as pool:
            for f in [pool.submit(one_branch, b) for b in branches]:
                f.result()
        db.expire_all()
    else:
        for (branch, mode), items in groups.items():
            one_group(db, branch, mode, items)
    out["left"] = max(out["jobs"] - out["no_branch_login"] - out["read"] - out["failed"], 0)
    if out["jobs"] and not out["read"]:
        out["error"] = "no job could be read" + (" - the ERP login was busy or not live" if out.get("not_now") else "")
    return out
