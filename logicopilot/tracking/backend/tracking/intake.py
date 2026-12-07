"""Intake: shipments come into tracking from four places, all merged by services.add_shipment (same ERP
job / same MBL + HBL = one shipment, never two):

  1. the ERP register   Sea Import rows of the Pending Jobs report (Job No, Party, Dest Port, MBL, HBL) -
                        covers jobs made by hand in the ERP; no container no. -> tracked by BL to inward
  2. Cargora jobs       the keyed-out values of a job (BL no., containers, vessel, ETA ...)
  3. the ERP extension  what the operator saved on the ERP screen (Cargora labels -> values)
  4. a person           one shipment, or an Excel / CSV list

Jobs and extension saves are read by LABEL. Labels differ per template, so the labels used for each
tracking field are a per-customer setting (TenantSettings.job_fields), DEFAULT_JOB_FIELDS until set.
Pure data in, no host imports: the host reads its own tables and hands the values here.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime

from sqlalchemy.orm import Session

from tracking.models import Shipment, TenantSettings
from tracking.readers.base import parse_dt
from tracking.services import add_shipment, set_be

DEFAULT_JOB_FIELDS: dict[str, list[str]] = {
    "mbl": ["MBL No", "MBL Number", "Master BL No", "MBL / MAWB Number"],
    "hbl": ["HBL No", "HBL Number", "House BL No", "BL No", "HBL / HAWB Number"],
    "containers": ["container_number", "Container No", "Container Number", "Container Nos"],
    "container_types": ["container_type", "Cont Type", "Container Type"],
    "pod": ["CustomsHouseCode", "Port of Discharge", "port_of_entry", "Dest Port"],
    "vessel": ["vessel_name", "Vessel", "Vessel Name"],
    "voyage": ["voyage_number", "Voyage", "Voyage No"],
    "eta": ["ETA", "ETA Date", "Expected Arrival"],
    "mode": ["mode_of_transport", "TransportModeCode", "Mode"],
    "be_no": ["BE No", "BE Number", "Bill of Entry No", "BE/SB No."],
    "be_date": ["BE Date", "Bill of Entry Date", "BE/SB Date"],
}
CONTAINER_RE = re.compile(r"\b([A-Z]{4})\s?-?(\d{6})\s?-?(\d)\b")
PORT_CODE_RE = re.compile(r"\b(IN[A-Z]{3}\d?)\b")


def job_fields(s: Session, tenant_id: str) -> dict[str, list[str]]:
    row = s.get(TenantSettings, tenant_id)
    custom = (row.job_fields if row else None) or {}
    return {k: [x for x in (custom.get(k) or v) if str(x).strip()] for k, v in DEFAULT_JOB_FIELDS.items()}


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dict):
        v = v.get("value", "")
    if isinstance(v, (list, tuple)):
        return ", ".join(_text(x) for x in v if _text(x))
    v = str(v).strip()
    return "" if v.lower() in ("none", "null", "na", "n/a", "nil", "-") else v


def _labels(values: dict) -> dict[str, list]:
    """{document: {label: value}} or {label: value} -> {label lower-case: [values in document order]}."""
    out: dict[str, list] = {}

    def put(k, v):
        out.setdefault(str(k).strip().lower(), []).append(v)

    for k, v in (values or {}).items():
        if isinstance(v, dict) and not ("value" in v and len(v) <= 3):
            for k2, v2 in v.items():
                put(k2, v2)
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            for row in v:
                for k2, v2 in row.items():
                    put(k2, v2)
        else:
            put(k, v)
    return out


def pick(values: dict, labels: list[str]) -> str:
    """The first filled value of the first label that has one (labels in priority order)."""
    by = _labels(values)
    for lab in labels:
        for v in by.get(lab.strip().lower(), []):
            t = _text(v)
            if t:
                return t
    return ""


def containers_in(text: str, types: str = "") -> list[tuple[str, str]]:
    nos = ["".join(m) for m in CONTAINER_RE.findall((text or "").upper())]
    kinds = [t.strip() for t in re.split(r"[,;/\n]", types or "") if t.strip()]
    return [(c, kinds[i] if i < len(kinds) else (kinds[0] if len(kinds) == 1 else "")) for i, c in enumerate(dict.fromkeys(nos))]


def pod_of(v: str) -> str:
    m = PORT_CODE_RE.search((v or "").upper())
    return m.group(1) if m else (v or "").strip()[:10]


def from_values(s: Session, tenant_id: str, values: dict, *, erp_job_no: str = "", cargora_job_id: str | None = None,
                party_name: str = "", source: str = "cargora", by: str = "", commit: bool = True) -> Shipment | None:
    """A Cargora job's keyed-out values, or an extension save (label -> value). Air shipments and values
    with nothing to track by are left out (returns None)."""
    f = job_fields(s, tenant_id)
    mode = pick(values, f["mode"]).upper()
    if mode.startswith("A"):                                     # air: no containers, no IGM line
        return None
    mbl, hbl = pick(values, f["mbl"]), pick(values, f["hbl"])
    conts = containers_in(pick(values, f["containers"]), pick(values, f["container_types"]))
    be_no, be_date = pick(values, f["be_no"]), pick(values, f["be_date"])
    if not (mbl or hbl or conts):
        if be_no and erp_job_no:                                 # a BE alone updates a tracked job
            set_be(s, tenant_id, erp_job_no, be_no, be_date, commit=commit)
        return None
    return add_shipment(s, tenant_id, mbl_no=mbl, bl_no=hbl, containers=conts, pod_code=pod_of(pick(values, f["pod"])),
                        vessel=pick(values, f["vessel"]), voyage=pick(values, f["voyage"]),
                        eta=parse_dt(pick(values, f["eta"])), eta_source="document", erp_job_no=erp_job_no,
                        cargora_job_id=cargora_job_id, party_name=party_name, source=source, by=by, commit=commit,
                        be_no=be_no, be_date=be_date)


def from_register(s: Session, tenant_id: str, rows: list[dict], *, commit: bool = True) -> int:
    """ERP register rows (app's erp_job_register as dicts). Sea Import jobs: pending ones with an MBL or
    HBL are tracked; the BE no. / date (the ERP has it from ICEGATE mail) is copied to a tracked job,
    pending or completed. Returns how many shipments were added / updated."""
    n = 0
    for r in rows:
        if str(r.get("trans_mode", "")).lower() != "sea" or str(r.get("job_type", "")).lower() != "import":
            continue
        no = r.get("erp_job_no", "")
        if str(r.get("report", "")).lower() != "completed" and (r.get("mbl_no") or r.get("hbl_no")):
            if add_shipment(s, tenant_id, erp_job_no=no, mbl_no=r.get("mbl_no", ""), bl_no=r.get("hbl_no", ""),
                            pod_code=pod_of(r.get("dest_port", "")), party_name=r.get("party_name", ""),
                            source="erp_register", commit=False, be_no=r.get("be_sb_no", ""),
                            be_date=r.get("be_sb_date")):
                n += 1
        elif r.get("be_sb_no") and set_be(s, tenant_id, no, r.get("be_sb_no", ""), r.get("be_sb_date"), commit=False):
            n += 1
    if commit:
        s.commit()
    return n


# ------------------------------------------------------------------------------- a person's list

LIST_COLUMNS = {
    "job no": "erp_job_no", "erp job no": "erp_job_no", "job number": "erp_job_no",
    "mbl": "mbl", "mbl no": "mbl", "mbl number": "mbl", "master bl": "mbl", "mbl mawb number": "mbl",
    "hbl": "hbl", "hbl no": "hbl", "hbl number": "hbl", "bl no": "hbl", "house bl": "hbl", "hbl hawb number": "hbl",
    "container no": "containers", "container nos": "containers", "container": "containers",
    "containers": "containers", "container number": "containers",
    "size": "types", "container type": "types", "size type": "types",
    "eta": "eta", "eta date": "eta",
    "pod": "pod", "port": "pod", "port of discharge": "pod", "dest port": "pod",
    "party": "party", "party name": "party", "importer": "party", "customer": "party",
    "vessel": "vessel", "voyage": "voyage",
}


def _norm(h) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").lower()).strip()


def _grid(data: bytes, filename: str) -> list[list]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        return [["" if c is None else c for c in row] for row in ws.iter_rows(values_only=True)]
    text = data.decode("utf-8-sig", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def from_list(s: Session, tenant_id: str, data: bytes, filename: str, *, by: str = "") -> dict:
    """An Excel / CSV list, one row per shipment (or per container - rows of the same job / BL merge).
    Columns found by heading: Job No, MBL, HBL, Container No(s), Size, ETA, POD, Party, Vessel, Voyage."""
    grid = _grid(data, filename)
    cols, start = {}, None
    for i, row in enumerate(grid[:50]):
        found = {j: LIST_COLUMNS[_norm(h)] for j, h in enumerate(row) if _norm(h) in LIST_COLUMNS}
        if len(found) >= 2 and ({"mbl", "hbl", "containers"} & set(found.values())):
            cols, start = found, i + 1
            break
    if start is None:
        raise ValueError("No heading row found - the list needs an MBL, HBL or Container No column.")
    added, skipped, errors = 0, 0, []
    for n, row in enumerate(grid[start:], start=start + 1):
        rec = {f: row[j] for j, f in cols.items() if j < len(row)}
        def val(k):
            v = rec.get(k)
            if isinstance(v, datetime):
                return v.strftime("%d-%m-%Y")
            return _text(v)
        if not any(val(k) for k in ("mbl", "hbl", "containers", "erp_job_no")):
            continue
        eta = rec.get("eta")
        try:
            sh = add_shipment(s, tenant_id, erp_job_no=val("erp_job_no"), mbl_no=val("mbl"), bl_no=val("hbl"),
                              containers=containers_in(val("containers"), val("types")), pod_code=pod_of(val("pod")),
                              eta=eta if isinstance(eta, datetime) and eta.tzinfo else parse_dt(val("eta")),
                              eta_source="user", party_name=val("party"), vessel=val("vessel"), voyage=val("voyage"),
                              source="upload", by=by, commit=False)
        except Exception as e:  # noqa: BLE001 - one bad row must not lose the rest
            s.rollback()
            errors.append(f"row {n}: {str(e)[:120]}")
            continue
        if sh is None:
            skipped += 1
            errors.append(f"row {n}: no BL or container number")
        else:
            added += 1
    s.commit()
    return {"rows": added + skipped, "added": added, "skipped": skipped, "errors": errors[:50]}
