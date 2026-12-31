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

  open     nothing usable was read (the box is empty, holds a guess of Auto ERP or a name that is not on
           its list) -> the port the exporter's ERP jobs to the job's country use, else (no name printed) the
           one all exporters' jobs to it use, "to check"; no habit or no country -> left empty (29 Dec 2026:
           goods for the Netherlands went out as ZHENGZHOU, the template's most used port)

An empty country box takes the country of its port, and an open port of loading the exporter's usual one.
A port read on another paper goes into the empty box of the paper the ERP column reads (from_document).
So do a country abroad, the weights and their unit, and the consignee's / buyer's name and address
(_blanks_from_other_paper, 31 Dec 2026); the consignee's country is then read from the address, and a
destination printed as a town only takes the code the ERP itself has under exactly that name. Exports
only: on an import the same columns are kept to one paper because the others' figures were wrong.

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
_REG_LOAD = re.compile(r"^\s*\((IN[A-Z0-9]{3,4})\)")
_COUNTRY_HEADERS = {"discharge_port_code": "discharge_country_code",
                    "destination_port_code": "destination_country_code"}
# Where the country is read when the ERP column's own box is empty: the AI's code boxes.
_COUNTRY_CODES = {"discharge_port_code": "Discharge Country Code",
                  "destination_port_code": "Destination Country Code"}
_LOADING = "loading_port"
# What Auto ERP says of a value nothing on the papers supports (auto_erp_complete).
_GUESSED = ("most used on this template's jobs", "first choice")


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).split())


def _columns(config: dict | None, headers=_HEADERS) -> dict[str, str]:
    """{discharge_port_code: the job box it reads, ...} from the template's Excel mapping."""
    out: dict[str, str] = {}
    for sheet in (config or {}).get("sheets") or []:
        for col in sheet.get("columns") or []:
            head = (col.get("header") or "").strip().lower()
            if head in headers and col.get("field"):
                out.setdefault(head, col["field"])
    return out


def both_ways(group) -> bool:
    """One template for sea and air (excel_entry._for_mode): the job says which."""
    return any(c.get("by_mode") for s in (group.excel_config or {}).get("sheets") or [] for c in s.get("columns") or [])


def stream_of(db: Session, job, group) -> str:
    """"Air" or "Sea", as the ERP job register writes it."""
    stream = "Air" if "air" in (getattr(group, "mode", "") or "").lower() else "Sea"
    if both_ways(group):
        from app.core.erp_script_pick import transport_code

        stream = {"A": "Air", "S": "Sea"}.get(transport_code(db, job), stream)
    return stream


def abroad_labels(db: Session, job) -> set[str]:
    """The boxes of an export's port and country abroad - never filled with "what this template's jobs
    use most" (auto_erp_complete): another shipment says nothing about where this one goes."""
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or "export" not in (getattr(group, "mode", "") or "").lower():
        return set()
    return set(_columns(group.excel_config, (*_HEADERS, *_COUNTRY_HEADERS.values())).values())


def _country(values: list[str]) -> str:
    """The first of these that is a country abroad, as its 2 letters."""
    from app.core.excel_entry import _code_in_brackets, _country_iso2

    for v in values:
        cc = _country_iso2(_code_in_brackets(v)).strip().upper() if v else ""
        if len(cc) == 2 and cc.isalpha() and cc != "IN":
            return cc
    return ""


def _settle_open(db: Session, job, group, by_label: dict, own: list, everyone: list, own_loading: list,
                 items: list | None) -> tuple[list[str], set[str]]:
    """The boxes nothing usable was read for ("open" in the module text): (notes, labels settled)."""
    from app.core.auto_erp_complete import _Fields
    from app.core.auto_erp_items import field_item
    from app.core.excel_entry import _code_in_brackets

    config = group.excel_config
    columns = _columns(config, (*_HEADERS, *_COUNTRY_HEADERS.values(), _LOADING))
    other_boxes = {(c.get("header") or "").strip().lower(): c.get("fallback_fields") or []
                   for s in (config or {}).get("sheets") or [] for c in s.get("columns") or []}
    options = _Fields(db, job).options
    guessed = {(i.get("label"), i.get("value")) for i in
               [*(items or []), *((job.auto_erp_items or {}).get("items") or [])] if i.get("how") in _GUESSED}
    notes: list[str] = []
    settled: set[str] = set()

    def texts(label) -> list[str]:
        return [v for fv in by_label.get(label or "", []) if (v := (fv.value or "").strip())]

    def is_open(label) -> bool:
        boxes = by_label.get(label or "", [])
        if not boxes or any(fv.corrected_value is not None or fv.value_source == "skill" for fv in boxes):
            return False
        choices = options.get(label)
        return all(not v or (label, v) in guessed or bool(choices and v not in choices)
                   for v in ((fv.extracted_value or "").strip() for fv in boxes))

    def put(label, value, why, status) -> None:
        for fv in by_label[label]:
            fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
        settled.add(label)
        notes.append(f"{label} = {value} ({why})")
        if items is not None:
            row = field_item(label, value, why, by_label[label])
            row["status"] = status
            items[:] = [i for i in items if i.get("label") != label]
            items.append(row)

    def as_choice(label, code) -> str:
        """The code as this box holds it: its list's own text ("AMSTERDAM, ... (NLAMS)"), or bare."""
        choices = options.get(label)
        if not choices:
            return code
        return next((o for o in choices if _code_in_brackets(o).upper() == code), "")

    for head in _HEADERS:
        label = columns.get(head)
        if not is_open(label) or any(texts(f) for f in other_boxes.get(head) or []):
            continue
        heads = [head, *(h for h in _HEADERS if h != head)]
        country = _country([v for h in heads for lb in (columns.get(_COUNTRY_HEADERS[h]), _COUNTRY_CODES[h])
                            for v in texts(lb)])
        code, n, total = usual_port([p for p in own if p[:2] == country]) if country else ("", 0, 0)
        whose = "this exporter's"
        named = next((v for v in texts(label) if (label, v) not in guessed), "")   # printed, not on the list
        if country and not code and not named:
            code, n, total = usual_port([p for p in everyone if p[:2] == country])
            whose = "all exporters'"
        value = as_choice(label, code) if code else ""
        if value:
            said = f"'{named}' is not on the list" if named else f"no port on the papers, only the country {country}"
            put(label, value, f"{said}; {n} of {whose} {total} ERP jobs to {country} use this port - please check",
                "confirm")
        elif not texts(label) or any((label, v) in guessed for v in texts(label)):
            for fv in by_label[label]:            # an earlier guess is not left standing
                fv.extracted_value = None
            why = (f"no port on the papers and no usual port to {country}" if country
                   else "no port and no country on the papers") + " - please pick it"
            notes.append(f"{label} left empty ({why})")
            if items is not None:
                row = field_item(label, "", why, by_label[label])
                row["status"] = "confirm"
                items[:] = [i for i in items if i.get("label") != label]
                items.append(row)
    for head, country_head in _COUNTRY_HEADERS.items():
        label, port_label = columns.get(country_head), columns.get(head)
        boxes = by_label.get(label or "", [])
        if not boxes or texts(label) or any(fv.corrected_value is not None for fv in boxes):
            continue
        code = next((c for v in texts(port_label) if _CODE.match(c := _code_in_brackets(v).upper())), "")
        if code and not code.startswith("IN"):
            put(label, code[:2], f"the country of the port {code}", "suggested")
    label = columns.get(_LOADING)
    if is_open(label):
        code, n, total = usual_port(own_loading)
        value = as_choice(label, code) if code else ""
        if value:
            put(label, value, f"no port of loading on the papers; {n} of this exporter's {total} ERP jobs "
                              f"use it - please check", "confirm")
    return notes, settled


def _from_other_paper(db: Session, job, group, by_label: dict, settled: set[str], items: list | None) -> list[str]:
    """JOB-8B9E70: the column reads only the INVOICE's port box; that was empty and the port stood in the
    packing list's, so the ERP got none. Only when the other papers agree on one port."""
    from app.core.auto_erp_complete import _Fields
    from app.core.auto_erp_items import field_item
    from app.core.excel_entry import _code_in_brackets
    from app.models.template_document import TemplateDocument

    cols = [c for s in (group.excel_config or {}).get("sheets") or [] for c in s.get("columns") or []
            if (c.get("header") or "").strip().lower() in _HEADERS and c.get("field") and c.get("from_document")]
    if not cols:
        return []
    papers = {d.id: (d.name or "").strip() for d in
              db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id)}
    options = _Fields(db, job).options
    abroad = _columns(group.excel_config, tuple(_COUNTRY_HEADERS.values()))
    notes: list[str] = []
    for col in cols:
        head = col["header"].strip().lower()
        label, paper = col["field"], str(col["from_document"]).strip()
        boxes = by_label.get(label, [])
        own = [fv for fv in boxes if papers.get(fv.template_document_id) == paper]
        found = {(v, papers.get(fv.template_document_id) or "") for fv in boxes
                 if fv not in own and (v := (fv.value or "").strip())}
        if label in settled or not own or len({v for v, _p in found}) != 1 or any(
                (fv.value or "").strip() or fv.value_source == "skill" for fv in own):
            continue
        value, where = sorted(found)[0]
        country = _country([v for lb in (abroad.get(_COUNTRY_HEADERS[head]), _COUNTRY_CODES[head])
                            for fv in by_label.get(lb or "", []) if (v := (fv.value or "").strip())])
        if (options.get(label) and value not in options[label]) or (
                country and not _code_in_brackets(value).upper().startswith(country)):
            continue
        why = f"not on the {paper}; taken from the {where or 'job'} - please check"
        for fv in own:
            fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
            fv.corrected_value = None              # a blank "correction" would hide it
        settled.add(label)
        notes.append(f"{label} = {value} ({why})")
        if items is not None:
            row = field_item(label, value, why, own)
            row["status"] = "confirm"
            items[:] = [i for i in items if i.get("label") != label]
            items.append(row)
    return notes


# ERP columns a blank of may be filled from another paper: header -> what kind of value it is.
_OTHER_PAPER = {"discharge_country_code": "country", "destination_country_code": "country",
                "gross_weight": "weight", "net_weight": "weight", "weight_unit_code": "unit",
                "consignee_name": "party", "consignee_address": "party",
                "buyer_name": "party", "buyer_address": "party"}
_PARTNER = {"consignee_name": "consignee_address", "consignee_address": "consignee_name",
            "buyer_name": "buyer_address", "buyer_address": "buyer_name"}
CONSIGNEE_COUNTRY = "consignee_country_code"
_SHORT_COUNTRIES = {"USA", "UAE", "UK", "U.K.", "U.S.A.", "U.A.E."}


def _put(label: str, value: str, why: str, boxes: list, items: list | None) -> str:
    """Write one value into its boxes, on the checklist as "to check"."""
    from app.core.auto_erp_items import field_item

    for fv in boxes:
        fv.extracted_value, fv.value_source, fv.source_note = value, SOURCE, why
        fv.corrected_value = None              # a blank "correction" would hide it
    if items is not None:
        row = field_item(label, value, why, boxes)
        row["status"] = "confirm"
        items[:] = [i for i in items if i.get("label") != label]
        items.append(row)
    return f"{label} = {value} ({why})"


def _blanks_from_other_paper(db: Session, job, group, by_label: dict, items: list | None) -> list[str]:
    """JOB-E873F4 (weight only on the invoice, the column reads the packing list) and JOB-1E8DBD
    (countries only on the packing list, the column reads the invoice): the ERP got a blank and
    refused the entry. The value must stand in ONE box of the other papers: with several invoices one
    box is only a part of the weight, and which one is the consignee's is not known."""
    from app.models.template_document import TemplateDocument

    cols = {h: c for s in (group.excel_config or {}).get("sheets") or [] for c in s.get("columns") or []
            if (h := (c.get("header") or "").strip().lower()) in _OTHER_PAPER
            and c.get("field") and c.get("from_document")}
    papers = {d.id: (d.name or "").strip() for d in
              db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id)} if cols else {}

    def text(fv) -> str:
        return (fv.value or "").strip()

    def split(col) -> tuple[list, list]:
        boxes = by_label.get(col["field"], [])
        own = [fv for fv in boxes if papers.get(fv.template_document_id) == str(col["from_document"]).strip()]
        return own, [fv for fv in boxes if fv not in own and papers.get(fv.template_document_id)]

    def usable(kind: str, v: str) -> bool:
        if kind == "country":
            return bool(_country([v]))
        if kind == "weight":
            return bool(re.fullmatch(r"\d+(?:[.,]\d+)*", v)) and bool(re.search(r"[1-9]", v))
        if kind == "unit":
            return bool(re.fullmatch(r"[A-Za-z]{3}", v))
        return bool(re.search(r"[A-Za-z]{3}", v))

    def agrees(head: str, kind: str, paper_id) -> bool:
        """The other half already on the column's own paper says the same as this paper: a name is not
        put beside another party's address, nor a weight beside another unit."""
        half = cols.get(_PARTNER.get(head, "")) if kind == "party" else (
            cols.get("weight_unit_code") if kind == "weight" else None)
        if half is None:
            return True
        own, other = split(half)
        mine = {_words(text(fv)) for fv in own if text(fv)}
        theirs = {_words(text(fv)) for fv in other if text(fv) and fv.template_document_id == paper_id}
        return not mine or not theirs or mine == theirs

    ready = []
    for head, col in cols.items():
        own, other = split(col)
        found = [fv for fv in other if text(fv)]
        if not own or len(other) != 1 or not found or any(text(fv) or fv.value_source == "skill" for fv in own):
            continue
        kind = _OTHER_PAPER[head]
        if usable(kind, text(found[0])) and agrees(head, kind, found[0].template_document_id):
            ready.append((col, own, text(found[0]), papers[found[0].template_document_id]))
    notes, done = [], set()
    for col, own, value, where in ready:       # checked first, written after: one half never judges the other
        if col["field"] in done:
            continue
        done.add(col["field"])
        why = f"not on the {str(col['from_document']).strip()}; taken from the {where} - please check"
        notes.append(_put(col["field"], value, why, own, items))
    return notes


def _country_of_address(address: str) -> str:
    """The country written in full at the end of an address ("..., 62971 ARRAS CEDEX 9, FRANCE" -> FR).
    A 2-letter ending may be a state (CA, IN), and Georgia is one too: neither is taken."""
    parts = [p.strip(" .") for p in re.split(r"[,\n;]", address or "") if p.strip(" .")]
    last = parts[-1] if parts else ""
    if last.upper() == "GEORGIA" or (len(last) < 4 and last.upper() not in _SHORT_COUNTRIES):
        return ""
    return _country([last])


def _consignee_country(group, by_label: dict, items: list | None) -> list[str]:
    cols = _columns(group.excel_config, (CONSIGNEE_COUNTRY, "consignee_address"))
    label = cols.get(CONSIGNEE_COUNTRY)
    boxes = by_label.get(label or "", [])
    if not boxes or any((fv.value or "").strip() or fv.value_source == "skill" for fv in boxes):
        return []
    found = {_country_of_address(v) for fv in by_label.get(cols.get("consignee_address") or "", [])
             if (v := (fv.value or "").strip())}
    if len(found) != 1 or not (code := found.pop()):
        return []
    return [_put(label, code, "the country at the end of the consignee's address - please check", boxes, items)]


def _destination_town(group, by_label: dict, names: dict[str, set[str]], settled: set[str],
                      items: list | None) -> list[str]:
    """"Sausheim" was sent as the destination port code. The ERP's own jobs have it as (FRSHM) Sausheim:
    that code, when exactly one port has the name and it lies in the job's destination country."""
    from app.core.excel_entry import _code_in_brackets

    head = "destination_port_code"
    col = next((c for s in (group.excel_config or {}).get("sheets") or [] for c in s.get("columns") or []
                if (c.get("header") or "").strip().lower() == head and c.get("field")), None)
    label = col["field"] if col else ""
    boxes = by_label.get(label, [])
    if label in settled or not boxes or any((fv.value or "").strip() or fv.value_source == "skill" for fv in boxes):
        return []
    towns = {v for f in col.get("fallback_fields") or [] for fv in by_label.get(f, [])
             if (v := (fv.value or "").strip())}
    if len(towns) != 1 or _CODE.match(_code_in_brackets(town := towns.pop()).upper()):
        return []
    country_label = _columns(group.excel_config, ("destination_country_code",)).get("destination_country_code")
    country = _country([v for lb in (country_label, _COUNTRY_CODES[head]) for fv in by_label.get(lb or "", [])
                        if (v := (fv.value or "").strip())])
    codes = [c for c, known in names.items() if country and c.startswith(country)
             and any(_words(n) == _words(town) for n in known)]
    if len(codes) != 1:
        return []
    settled.add(label)
    return [_put(label, codes[0], f"the papers say '{town}'; the ERP's own code of that name - please check",
                 boxes, items)]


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
    stream = stream_of(db, job, group)
    register = db.query(ErpJobRegister.dest_port, ErpJobRegister.party_name, ErpJobRegister.load_port).filter(
        ErpJobRegister.tenant_id == job.tenant_id, ErpJobRegister.job_type == "Export",
        ErpJobRegister.trans_mode == stream, ErpJobRegister.dest_port != "").all()
    names: dict[str, set[str]] = {}
    own: list[str] = []
    everyone: list[str] = []
    own_loading: list[str] = []
    for dest, party, load in register:
        mine = bool(exporter) and _words(party) == _words(exporter)
        if mine and (at := _REG_LOAD.match(load or "")):
            own_loading.append(at.group(1))
        m = _REG_PORT.match(dest or "")
        if not m:
            continue
        names.setdefault(m.group(1), set()).add(m.group(2).strip())
        everyone.append(m.group(1))
        if mine:
            own.append(m.group(1))

    notes, settled = _settle_open(db, job, group, by_label, own, everyone, own_loading, items)
    notes += _from_other_paper(db, job, group, by_label, settled, items)
    notes += _blanks_from_other_paper(db, job, group, by_label, items)
    notes += _consignee_country(group, by_label, items)
    notes += _destination_town(group, by_label, names, settled, items)
    replaced = ""               # the port the unsure discharge box was given
    was = ""                    # ... and the code it held
    for head in _HEADERS:
        label = columns.get(head)
        boxes = by_label.get(label or "", [])
        if label in settled or not boxes or any(
                fv.corrected_value is not None or fv.value_source == "skill" for fv in boxes):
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
