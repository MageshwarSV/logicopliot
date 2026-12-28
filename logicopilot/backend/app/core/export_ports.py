"""Port codes of an export the papers do not settle (28 Dec 2026, 4S Sea Export).

An invoice often prints a town or only a country under Port of Discharge ("SANFORD", "USA"). The AI
then gives a port code of its own (USLAX, USSFN): the ERP refuses a code it does not have and the
whole entry fails, or takes a wrong one silently. Senthil's rule: the job goes in with the best value
there is, and the guess is shown to the operator (the job's checklist, and "To check" in the browser
extension beside the ERP).

fill_ports(db, job, items) looks at the ERP Excel's Discharge_Port_Code / Destination_Port_Code
columns of an export template, when the column reads a box that holds the bare 5-letter code:

  sure     the ERP's own name of that port (ERP job register) is in what the papers print -> untouched
  history  not sure, and the ERP jobs of this exporter to that country nearly always use one port
           (MIN_JOBS, MIN_SHARE) -> that port, "to check"
  kept     not sure and no such habit -> the code stays as it is, "to check"

A destination is only replaced together with an unsure discharge port (also when both boxes held the
same code): an inland final destination
beside a sure sea port is normal. A value a person typed, or a fixed value skill set, is never touched.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SOURCE = "erp_history"          # JobFieldValue.value_source of a port taken from the exporter's ERP jobs
UNIT = "Quantity Unit"         # a product line's own quantity unit, on the export templates
MIN_JOBS = 3
MIN_SHARE = 0.8
_HEADERS = ("discharge_port_code", "destination_port_code")
_PRINTED = {"discharge_port_code": ("PORT OF DISCHARGE",),
            "destination_port_code": ("Port of Destination",)}
_CODE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}$")
_REG_PORT = re.compile(r"^\s*\(([A-Z]{2}[A-Z0-9]{3})\)\s*(.*)$")


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).split())


def _columns(config: dict | None) -> dict[str, str]:
    """{discharge_port_code: the job box it reads, ...} from the template's Excel mapping."""
    out: dict[str, str] = {}
    for sheet in (config or {}).get("sheets") or []:
        for col in sheet.get("columns") or []:
            head = (col.get("header") or "").strip().lower()
            if head in _HEADERS and col.get("field"):
                out.setdefault(head, col["field"])
    return out


def _is_sure(code: str, names: set[str], printed: list[str]) -> bool:
    """The papers name this port: the ERP's name of the code is in the printed text."""
    texts = [f" {_words(re.sub(r'[(].*?[)]', ' ', p))} " for p in printed]
    for name in names:
        full = _words(re.split(r"[(/,]", name)[0])
        if full and any(f" {full} " in t for t in texts):
            return True
    return False


def usual_port(ports: list[str]) -> tuple[str, int, int]:
    """(code, its jobs, all jobs) when one port is nearly always used, else ("", 0, all)."""
    if not ports:
        return "", 0, 0
    code, n = Counter(ports).most_common(1)[0]
    if n >= MIN_JOBS and n / len(ports) >= MIN_SHARE:
        return code, n, len(ports)
    return "", 0, len(ports)


def fill_ports(db: Session, job, items: list | None = None) -> list[str]:
    """Settle the job's port codes as the module says. Returns one text per port written or left to
    check; `items` gets the checklist rows."""
    from app.core.auto_erp_items import field_item
    from app.models.erp_job_register import ErpJobRegister
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    mode = (getattr(group, "mode", "") or "").lower()
    if group is None or "export" not in mode:
        return []
    columns = _columns(group.excel_config)
    if not columns:
        return []
    values = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                             JobFieldValue.row_index.is_(None)).all())
    by_label: dict[str, list] = {}
    for fv in values:
        by_label.setdefault(fv.label_name, []).append(fv)
    exporter = next(((fv.value or "").strip() for fv in by_label.get("ERP Consignee Name", [])
                     if (fv.value or "").strip()), "")
    stream = "Air" if "air" in mode else "Sea"
    if any(c.get("by_mode") for s in (group.excel_config or {}).get("sheets") or [] for c in s.get("columns") or []):
        from app.core.erp_script_pick import transport_code

        # One template for sea and air (excel_entry._for_mode): the job says which.
        stream = {"A": "Air", "S": "Sea"}.get(transport_code(db, job), stream)
    register = db.query(ErpJobRegister.dest_port, ErpJobRegister.party_name).filter(
        ErpJobRegister.tenant_id == job.tenant_id, ErpJobRegister.job_type == "Export",
        ErpJobRegister.trans_mode == stream, ErpJobRegister.dest_port != "").all()
    names: dict[str, set[str]] = {}
    own: list[str] = []
    for dest, party in register:
        m = _REG_PORT.match(dest or "")
        if not m:
            continue
        names.setdefault(m.group(1), set()).add(m.group(2).strip())
        if exporter and _words(party) == _words(exporter):
            own.append(m.group(1))

    notes: list[str] = []
    replaced = ""               # the port the unsure discharge box was given
    was = ""                    # ... and the code it held
    for head in _HEADERS:
        label = columns.get(head)
        boxes = by_label.get(label or "", [])
        if not boxes or any(fv.corrected_value is not None or fv.value_source == "skill" for fv in boxes):
            continue
        codes = {(fv.extracted_value or "").strip().upper() for fv in boxes}
        if len(codes) != 1:
            continue
        code = codes.pop()
        if not _CODE.match(code) or code.startswith("IN"):
            continue            # empty, or a box that holds "Name (CODE)" - not this module's
        printed = [fv.value or "" for lb in _PRINTED[head] for fv in by_label.get(lb, []) if (fv.value or "").strip()]
        # The same made-up code in both boxes: the destination follows the discharge port.
        same = head == "destination_port_code" and bool(replaced) and code == was
        if not same and _is_sure(code, names.get(code, set()), printed):
            continue
        usual, n, total = usual_port([p for p in own if p[:2] == code[:2]])
        town = next((p for p in printed if "(" not in p), printed[0] if printed else "")
        said = f"the papers say '{town.strip()}'" if town else "no port on the papers"
        new = code
        if usual and (head == "discharge_port_code" or replaced):
            new = usual
            why = f"{said}; {n} of this exporter's {total} ERP jobs to {code[:2]} use this port - please check"
        elif code in names and not town:
            why = f"{said} - please check"
        else:
            why = f"{said}; port code worked out from it - please check"
        if new != code:
            for fv in boxes:
                fv.extracted_value = new
                fv.value_source = SOURCE
                fv.source_note = f"Was {code}: {why}"
        if head == "discharge_port_code" and usual:
            replaced, was = new, code
        notes.append(f"{label} = {new} ({why})")
        if items is not None:
            row = field_item(label, new, why, boxes)
            row["status"] = "confirm"
            items[:] = [i for i in items if i.get("label") != label]
            items.append(row)
    if notes:
        db.flush()
    return notes


def fill_units(db: Session, job, items: list | None = None) -> list[str]:
    """An export line whose quantity has no unit on the invoice ("Quantity Unit" empty - MTAR,
    28 Dec 2026: Quantity_Unit_Code refused): the job's other lines' unit, else the template's
    usual one, else NOS - always "to check". A unit read or typed is never touched."""
    from app.core.auto_erp_complete import _Fields
    from app.core.auto_erp_items import field_item
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or "export" not in (group.mode or "").lower():
        return []
    lines = db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.row_index.isnot(None),
                                           JobFieldValue.label_name.in_([UNIT, "quantity"])).all()
    # Only a line that has a quantity: an empty trailing row is not a product line.
    counted = {(fv.set_index or 1, fv.row_index) for fv in lines
               if fv.label_name == "quantity" and (fv.value or "").strip()}
    units = [fv for fv in lines if fv.label_name == UNIT]
    empty = [fv for fv in units if fv.corrected_value is None and not (fv.value or "").strip()
             and (fv.set_index or 1, fv.row_index) in counted]
    if not empty:
        return []
    read = Counter((fv.value or "").strip() for fv in units if (fv.value or "").strip())
    if read:
        unit, why = read.most_common(1)[0][0], "no unit on this line; same as the other lines - please check"
    else:
        unit = _Fields(db, job).most_used(UNIT, None)
        why = ("no unit on the invoice; the usual unit of this template's jobs - please check" if unit
               else "no unit on the invoice; sent as numbers - please check")
        unit = unit or "NOS"
    for fv in empty:
        fv.extracted_value = unit
    if items is not None:
        row = field_item(UNIT, unit, why, empty)
        row["status"] = "confirm"
        items.append(row)
    db.flush()
    return [f"{UNIT} = {unit} ({len(empty)} line{'s' if len(empty) > 1 else ''}, {why})"]


def safe_fill_ports(db: Session, job, items: list | None = None) -> list[str]:
    """fill_ports and fill_units, which can never stop an ERP entry: on a problem the values stay as
    they were."""
    notes: list[str] = []
    for name, step in (("port codes", fill_ports), ("line units", fill_units)):
        try:
            with db.begin_nested():
                notes += step(db, job, items)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: %s not checked", getattr(job, "reference", ""), name)
    return notes


def refresh_for_retry(db: Session, job) -> list[str]:
    """The same before a failed Auto ERP job is sent again; its checklist gets the port rows. A row
    the operator already confirmed stays confirmed."""
    data = dict(job.auto_erp_items or {})
    old = [dict(i) for i in (data.get("items") or [])]
    done = {(i.get("label"), i.get("value")): i for i in old if i.get("confirmed_at")}
    items = list(old)
    notes = safe_fill_ports(db, job, items)
    if notes:
        data["items"] = [done.get((i.get("label"), i.get("value")), i) for i in items]
        job.auto_erp_items = data
    return notes
