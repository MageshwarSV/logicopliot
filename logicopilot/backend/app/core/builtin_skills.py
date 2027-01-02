"""Built-in skills: the business rules Cargora already follows, shown in Skill Studio as skills
(grey, "Built-in") beside the skills people created and the ones Cargora learned from the ERP.

READ-ONLY. Nothing here is stored and nothing here is applied:
  * the list is built on the fly, each time Skill Studio asks (GET /skills/builtin);
  * nothing is written to the skills table, so skill_apply can never pick one up;
  * the rules themselves keep running exactly where they live today - the template settings
    (Excel columns, field settings, ERP column rules) and the code named in "where".

Two sources:
  * CODE_RULES   - rules written in the code. Each names its file and a line of text to find
                   in it, so "where it lives" shows the current line number.
  * the template - rules a Super Admin set on a template: an Excel column's only_if /
                   required_if / default_by / country_from / fallback_fields / from_document /
                   pick_by, a sheet's rows_only_if, a field's show_if / reference_document, and
                   the template's own ERP column rules. Read live from the database.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.core import skill_scope

REPO_DIR = Path(__file__).resolve().parents[3]          # .../logicopilot
ORIGIN = "builtin"
STATUS = "builtin"
ID_PREFIX = "builtin:"

# key, skill key (skill_library.CATALOG), title, plain words, stream ("" = every stream),
# job field, where (file under logicopilot/, a line of text to find), rule_type
CODE_RULES: list[dict] = [
    {"key": "toi_fob_default", "skill": "terms_of_invoice", "title": "Terms of Invoice not printed -> FOB",
     "plain": "When the invoice does not print its Terms of Invoice, an auto job sends FOB, on every invoice of the job. "
              "A value the operator typed is never changed.",
     "job_field": "Terms of Invoice", "rule_type": "default",
     "file": "backend/app/core/auto_erp_complete.py", "find": 'set_value(fv, "FOB"'},
    {"key": "toi_incoterm_groups", "skill": "terms_of_invoice", "title": "Incoterm -> FOB / C&F / CIF",
     "plain": "E and F terms (EXW, FCA, FAS, FOB) are declared as FOB; CFR and CPT as C&F; CIF, CIP and all D terms "
              "(DAP, DPU, DDP) as CIF. Shown as the hint on the job screen's Terms of Invoice box.",
     "job_field": "TOI", "rule_type": "mapping",
     "file": "frontend/src/pages/jobs/JobRunPage.tsx", "find": "TOI: \"E and F terms"},
    {"key": "origin_shipper_country", "skill": "currency_units", "title": "Country of Origin not printed -> shipper's country",
     "plain": "When the Country of Origin is not printed (the job's Origin and each product line's), an auto job uses "
              "the shipper's country code: the Supplier Country, else the air waybill's country of shipment.",
     "job_field": "Country of Origin", "rule_type": "default",
     "file": "backend/app/core/auto_erp_complete.py", "find": "shipper_cc = _shipper_country_code(header)"},
    {"key": "auto_most_used", "skill": "field_mapping", "title": "Empty choice field -> nearest or most used value",
     "plain": "An empty box that takes one value from a list gets the nearest choice to what was read, else the value "
              "most used on this template's jobs, else the first choice - on auto jobs, before the ERP.",
     "job_field": "", "rule_type": "default",
     "file": "backend/app/core/auto_erp_complete.py", "find": "def most_used("},
    {"key": "auto_qty_unit", "skill": "currency_units", "title": "Header quantity unit from the product lines",
     "plain": "An empty quantity unit on the job takes the unit the product lines use.",
     "job_field": "Quantity Unit", "rule_type": "default",
     "file": "backend/app/core/auto_erp_complete.py", "find": "def header_qty_unit("},
    {"key": "erp_country_iso2", "skill": "erp_readiness", "title": "Country columns take a 2-letter ISO code",
     "plain": "Every ERP Excel column whose heading names a country (Country_of_Origin, COO_Issuing_Country, "
              "MFG_Country ...) must hold a 2-letter ISO code. A country written in full is turned into its code when "
              "certain (POLAND -> PL). A template's own column rule replaces this one.",
     "job_field": "", "rule_type": "check",
     "file": "backend/app/core/erp_rules.py", "find": 'return {"master": "country", "builtin": True}'},
    {"key": "erp_currency_3", "skill": "erp_readiness", "title": "Currency columns take a 3-letter code",
     "plain": "Inv_Currency, Frt_Currency, Misc_Charge_Currency and every other currency column must hold a "
              "3-letter currency code (the ERP: \"Entry should be of 3 characters\").",
     "job_field": "", "rule_type": "check",
     "file": "backend/app/core/erp_rules.py", "find": 'return {"master": "currency", "builtin": True}'},
    {"key": "erp_port_length", "skill": "erp_readiness", "title": "Port of shipment code: 3 letters air, 5 sea",
     "plain": "PortOfShipmentCode must be 3 characters for transport mode Air (an airport: PVG, HKG) and 5 for Sea "
              "(a UN/LOCODE: CNSHA).",
     "job_field": "PortOfShipmentCode", "rule_type": "check",
     "file": "backend/app/core/erp_rules.py", "find": "PORT_BY_MODE = {"},
    {"key": "excel_bracket_code", "skill": "excel_entry", "title": "Code in brackets is the code",
     "plain": "When a box already says the code in brackets - \"Paranagua (BRPNG)\", \"BRAZIL (BR)\" - and it has "
              "the code's shape, the Excel takes that code.",
     "job_field": "", "rule_type": "mapping",
     "file": "backend/app/core/excel_entry.py", "find": "The box already says it"},
    {"key": "excel_sea_ports", "skill": "excel_entry", "title": "Sea port name -> port code",
     "plain": "A sea port written as a name is turned into its port code from Cargora's port list.",
     "job_field": "", "rule_type": "mapping", "stream": "Sea",
     "file": "backend/app/core/excel_entry.py", "find": "SEA_PORT_MAP: dict = {"},
    {"key": "excel_container_size", "skill": "excel_entry", "title": "Container size from the container type",
     "plain": "The CONTAINERS sheet's ContainerSize is the number at the start of the container type: 40HC -> 40, "
              "20'GP -> 20.",
     "job_field": "ContainerSize", "rule_type": "mapping", "stream": "Sea",
     "file": "backend/app/core/excel_entry.py", "find": "def _leading_digits("},
    {"key": "customs_house_mode", "skill": "field_mapping", "title": "Customs house code fits the transport mode",
     "plain": "The customs house codes offered end in the digit of the transport mode: 4 for Air, 1 for Sea, "
              "6 for codes usable under either.",
     "job_field": "CustomsHouseCode", "rule_type": "check",
     "file": "frontend/src/pages/jobs/JobRunPage.tsx", "find": "CustomsHouseCode: {"},
    {"key": "insurance_mode", "skill": "calculation", "title": "Insurance as a percentage or an amount",
     "plain": "Insurance is read as a percentage unless the job says amount; only the one that applies has to be "
              "filled.",
     "job_field": "Insurance", "rule_type": "check",
     "file": "backend/app/api/v1/jobs.py", "find": 'insurance_mode = (values.get("insurance_mode")'},
    {"key": "money_checks", "skill": "calculation", "title": "Quantity x price = amount, lines add up to the total",
     "plain": "Each line's quantity times unit price must equal its amount, and the lines must add up to the "
              "invoice totals. A difference is shown to the operator.",
     "job_field": "", "rule_type": "check",
     "file": "backend/app/core/money_checks.py", "find": "def check_values("},
    {"key": "classify_freight_ae", "skill": "classify", "title": "Forwarder's freight invoice -> Freight",
     "plain": "On Air Export, a file named or written as a freight certificate / invoice (freight charges, THC, BAF) "
              "is classified as the Freight document - not because a BL or invoice mentions freight in passing.",
     "job_field": "", "rule_type": "classify", "stream": "Air Export",
     "file": "backend/app/core/classifier_air_export.py", "find": '"Freight": "freight certificate/invoice'},
    {"key": "importer_gstin", "skill": "importer_match", "title": "Importer offered only with its GSTIN",
     "plain": "An Indian importer is offered on a job only once its GSTIN is in the importer dump: consignee name -> "
              "ERP importer -> branch.",
     "job_field": "Importer", "rule_type": "lookup",
     "file": "backend/app/core/importer_gstin.py", "find": '"""An Indian importer'},
    {"key": "tariff_icegate", "skill": "tariff_cth", "title": "CTH only from the Indian customs tariff",
     "plain": "On a template with the customs tariff switched on, the CTH boxes take only codes in the ICEGATE "
              "tariff; a code outside it is not used, and an empty line gets the nearest tariff code for the "
              "operator to confirm.",
     "job_field": "CTH", "rule_type": "lookup",
     "file": "backend/app/core/customs_tariff_jobs.py", "find": '"""Indian Customs Tariff'},
    {"key": "material_master", "skill": "tariff_cth", "title": "Part code -> CTH from the material master",
     "plain": "When the customer has a material master, a part code on the invoice gives its CTH from that master "
              "(Nokia: 839599A -> 85177990), not from reading the document.",
     "job_field": "CTH", "rule_type": "lookup",
     "file": "backend/app/core/material_master.py", "find": '"""A customer\'s material master'},
    {"key": "returnable_defaults", "skill": "line_items", "title": "Returnable packaging rows get the customer's defaults",
     "plain": "The returnable-packaging rows of an invoice get the customer's set description, unit and country of "
              "origin, which the page never prints.",
     "job_field": "", "rule_type": "default",
     "file": "backend/app/core/returnable_defaults.py", "find": '"""Per-customer defaults'},
]


@lru_cache(maxsize=64)
def _line_of(file: str, find: str) -> int | None:
    """The line the rule's text is on today (1-based), or None when the file or text is not there."""
    try:
        for i, line in enumerate((REPO_DIR / file).read_text(encoding="utf-8").splitlines(), start=1):
            if find in line:
                return i
    except OSError:
        return None
    return None


def _scope(*, tenant_id: str | None = None, stream: str = "") -> SimpleNamespace:
    direction = mode = ""
    if stream and " " not in stream.strip():           # "Sea" / "Air" alone = mode only
        mode = stream.strip().title()
        stream = ""
    return SimpleNamespace(stream=stream, direction=direction, mode=mode, party_name="",
                           tenant_id=tenant_id, scope_kind="customer" if tenant_id else "trade")


def _item(*, id_: str, skill: dict | None, title: str, plain: str, rule_type: str, job_field: str,
          where: str, source: str, scope: SimpleNamespace, tenant_name: str = "", template_id: str | None = None,
          template_name: str = "", when: list | None = None, then: dict | None = None) -> dict:
    """The same shape as a stored skill (skills._rule_out), marked built-in."""
    return {
        "id": ID_PREFIX + id_, "skill_id": (skill or {}).get("id"), "skill_name": (skill or {}).get("name", ""),
        "note_id": None, "rule_type": rule_type, "title": title, "plain": plain, "when": when or [],
        "then": then or {}, "scope_kind": scope.scope_kind, "tenant_id": scope.tenant_id,
        "tenant_name": tenant_name, "erp_name": "", "applies_in": "cargora", "stream": scope.stream,
        "party_name": "", "direction": scope.direction, "mode": scope.mode,
        "level": skill_scope.level(scope), "origin": ORIGIN, "specificity": skill_scope.specificity(scope),
        "job_field": job_field, "job_field_display": job_field, "example_job_id": None,
        "template_id": template_id, "template_name": template_name, "page_key": "", "page_name": "",
        "erp_screen": "", "tested_at": None, "test_result": None, "testable": False,
        "untestable_reason": "A built-in skill runs where it lives; it is not tested here.",
        "applies_to": None, "priority": 100, "status": STATUS, "active": True,
        "taught_by_name": "Built in", "approved_by_name": None, "created_at": None, "updated_at": None,
        "use": {"right": 0, "wrong": 0, "waiting": 0, "applied": 0}, "customer_applying": False,
        "note": None, "example": None,
        "builtin": {"source": source, "where": where},
    }


def code_rules(skills_by_key: dict[str, dict]) -> list[dict]:
    out = []
    for r in CODE_RULES:
        line = _line_of(r["file"], r["find"])
        where = f"{r['file']}:{line}" if line else r["file"]
        out.append(_item(id_="code:" + r["key"], skill=skills_by_key.get(r["skill"]), title=r["title"],
                         plain=r["plain"], rule_type=r["rule_type"], job_field=r["job_field"], where=where,
                         source="code", scope=_scope(stream=r.get("stream", ""))))
    return out


def _cond_text(cond: dict) -> str:
    if cond.get("filled"):
        return f"{cond.get('field')} has a value"
    vals = ", ".join(str(v) for v in (cond.get("in") or [])[:8])
    return f"{cond.get('field')} is {vals}" if vals else str(cond.get("field") or "")


def _when(cond: dict) -> list:
    return [{"field": cond.get("field"), "op": "any_of", "value": list(cond.get("in") or [])}]


def template_rules(db: Session, skills_by_key: dict[str, dict]) -> list[dict]:
    """The rules set on each template, read as they are saved today."""
    from app.core.erp_rules import describe, rule_key
    from app.core.excel_entry import sheet_plans
    from app.models.field_mark import FieldMark
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup
    from app.models.tenant import Tenant

    tenants = {t.id: t.name for t in db.query(Tenant).all()}
    excel = skills_by_key.get("excel_entry")
    out: list[dict] = []
    for g in db.query(TemplateGroup).order_by(TemplateGroup.name).all():
        common = {"scope": _scope(tenant_id=g.tenant_id, stream=g.mode or ""), "tenant_name": tenants.get(g.tenant_id, ""),
                  "template_id": g.id, "template_name": g.name, "source": "template"}
        where_x = f"Template \"{g.name}\" > ERP Excel"
        for plan in sheet_plans(g.excel_config or {}):
            sheet = plan.get("sheet") or "Sheet"
            if plan.get("rows_only_if"):
                c = plan["rows_only_if"]
                out.append(_item(id_=f"t:{g.id}:{sheet}:rows", skill=excel, title=f"{sheet}: only lines where {_cond_text(c)}",
                                 plain=f"The {sheet} sheet gets a row only for the product lines where {_cond_text(c)}.",
                                 rule_type="condition", job_field=str(c.get("field") or ""), where=f"{where_x} > {sheet}",
                                 when=_when(c), **common))
            for col in plan.get("columns") or []:
                header = col.get("header") or col.get("field") or ""
                field = str(col.get("field") or "").split("@@")[0]
                base = f"t:{g.id}:{rule_key(sheet, header)}"
                at = f"{where_x} > {sheet} > {header}"
                if isinstance(col.get("only_if"), dict):
                    c = col["only_if"]
                    out.append(_item(id_=base + ":only_if", skill=excel, title=f"{header}: filled only when {_cond_text(c)}",
                                     plain=f"The {header} column is filled only when {_cond_text(c)}; otherwise it is left blank.",
                                     rule_type="condition", job_field=field, where=at, when=_when(c), **common))
                if isinstance(col.get("required_if"), dict):
                    c = col["required_if"]
                    out.append(_item(id_=base + ":required_if", skill=skills_by_key.get("mandatory_fields"),
                                     title=f"{header}: required when {_cond_text(c)}",
                                     plain=f"{field or header} must be filled on the lines where {_cond_text(c)}.",
                                     rule_type="check", job_field=field, where=at, when=_when(c), **common))
                # One rule, or a list read in order - the first met wins, the last one's
                # "else" answers when none is. Each is listed on its own, in that order, so the
                # Skills page shows the whole chain rather than only its first link.
                from app.core.show_if import rules as _rule_list

                _db_chain = _rule_list(col.get("default_by"))
                for _i, c in enumerate(_db_chain):
                    _last = _i == len(_db_chain) - 1
                    _tail = (f", else {c.get('else')}" if _last
                             else " (checked first)" if _i == 0 else f" (checked {_i + 1})")
                    out.append(_item(id_=f"{base}:default_by" + ("" if _i == 0 else f":{_i}"),
                                     skill=skills_by_key.get("field_mapping"),
                                     title=f"{field or header}: {c.get('then')} when {_cond_text(c)}{_tail}",
                                     plain=f"{field or header} is set to {c.get('then')!r} on lines where {_cond_text(c)}"
                                           + (f", and {c.get('else')!r} on every other line" if _last
                                              else ", and the next rule decides the rest")
                                           + ". The operator may still change it.",
                                     rule_type="default", job_field=field, where=at, when=_when(c),
                                     then={"field": field or header, "value": c.get("then")}, **common))
                if col.get("country_from"):
                    out.append(_item(id_=base + ":country_from", skill=excel, title=f"{header}: country from {col['country_from']}",
                                     plain=f"The first two letters of {header} are the country code of {col['country_from']}.",
                                     rule_type="mapping", job_field=field, where=at, **common))
                if col.get("fill_from"):
                    src = ", then ".join(str(x) for x in col["fill_from"])
                    out.append(_item(id_=base + ":fill_from", skill=skills_by_key.get("field_mapping"),
                                     title=f"{field or header}: if the documents leave it empty, take {src}",
                                     plain=f"When no document gives {field or header}, it is filled from {src} - "
                                           f"on the job screen as well as in the spreadsheet. An operator's own "
                                           f"value is never replaced.",
                                     rule_type="mapping", job_field=field, where=at, **common))
                if col.get("keep_on_lcl"):
                    out.append(_item(id_=base + ":keep_on_lcl", skill=skills_by_key.get("field_mapping"),
                                     title=f"{field or header}: kept on LCL shipments too",
                                     plain=f"{field or header} keeps what the bill of lading prints on LCL as well as "
                                           f"FCL shipments. Without this it is left blank unless the shipment is FCL.",
                                     rule_type="condition", job_field=field, where=at, **common))
                if isinstance(col.get("declared"), dict):
                    c = col["declared"]
                    what = c.get("what") or "the text it looks for"
                    out.append(_item(id_=base + ":declared", skill=skills_by_key.get("field_mapping"),
                                     title=f"{field or header}: {c.get('then')} when the invoice prints {what}",
                                     plain=f"When the invoice (or its packing list) prints {what}, {field or header} is set to "
                                           f"{c.get('then')!r} on every line of that invoice, instead of "
                                           + ", ".join(str(x) or "blank" for x in c.get("instead_of") or [])
                                           + ". An operator's own value is never replaced.",
                                     rule_type="default", job_field=field, where=at,
                                     then={"field": field or header, "value": c.get("then")}, **common))
                if col.get("fallback_fields"):
                    fb = ", then ".join(str(x) for x in col["fallback_fields"])
                    out.append(_item(id_=base + ":fallback", skill=skills_by_key.get("field_mapping"),
                                     title=f"{header}: if empty, use {fb}",
                                     plain=f"When {field or header} is empty, the {header} column takes {fb}.",
                                     rule_type="mapping", job_field=field, where=at, **common))
                if col.get("from_document"):
                    out.append(_item(id_=base + ":from_document", skill=excel,
                                     title=f"{header}: read only from the {col['from_document']}",
                                     plain=f"{field or header} for this column is taken only from the {col['from_document']}'s own reading.",
                                     rule_type="mapping", job_field=field, where=at, **common))
                if isinstance(col.get("pick_by"), dict):
                    pb = col["pick_by"]
                    out.append(_item(id_=base + ":pick_by", skill=excel, title=f"{header}: chosen by {pb.get('field')}",
                                     plain=f"Which field fills {header} depends on the job's {pb.get('field')}.",
                                     rule_type="mapping", job_field=str(pb.get("field") or ""), where=at, **common))
        for key, rule in ((g.erp_column_rules or {}).items()):
            if not isinstance(rule, dict) or rule.get("off"):
                continue
            out.append(_item(id_=f"t:{g.id}:{key}:erp", skill=skills_by_key.get("erp_readiness"),
                             title=f"{key.replace('|', ' > ')}: {describe(rule).rstrip('.')}",
                             plain=f"Before the ERP: the {key.split('|')[-1]} column must be: {describe(rule)}",
                             rule_type="check", job_field="", where=f"Template \"{g.name}\" > ERP column rules", **common))
        marks = (db.query(FieldMark).join(TemplateDocument, TemplateDocument.id == FieldMark.document_id)
                 .filter(TemplateDocument.group_id == g.id)
                 .filter((FieldMark.show_if.isnot(None)) | (FieldMark.reference_document.isnot(None))).all())
        seen: set[str] = set()
        for m in marks:
            at = f"Template \"{g.name}\" > field {m.label_name}"
            if isinstance(m.show_if, dict) and m.show_if.get("field") and f"s:{m.label_name}" not in seen:
                seen.add(f"s:{m.label_name}")
                c = m.show_if
                out.append(_item(id_=f"t:{g.id}:{m.label_name}:show_if", skill=skills_by_key.get("mandatory_fields"),
                                 title=f"{m.label_name}: shown only when {_cond_text(c)}",
                                 plain=f"{m.label_name} is shown, required and sent to the ERP only when {_cond_text(c)}; "
                                       f"otherwise it counts as empty.",
                                 rule_type="condition", job_field=m.label_name, where=at, when=_when(c), **common))
            rd = m.reference_document
            if isinstance(rd, dict) and rd.get("name") and f"r:{m.label_name}" not in seen:
                seen.add(f"r:{m.label_name}")
                vals = ", ".join(str(v) for v in (rd.get("when_in") or [])[:8])
                out.append(_item(id_=f"t:{g.id}:{m.label_name}:reference", skill=skills_by_key.get("missing_documents"),
                                 title=f"{m.label_name} {vals} -> read the {rd['name']}",
                                 plain=f"When {m.label_name} is {vals}, the {rd['name']} is found among the unclassified files "
                                       f"and read to fill the {rd.get('group') or 'related'} fields.",
                                 rule_type="lookup", job_field=m.label_name, where=at,
                                 when=[{"field": m.label_name, "op": "any_of", "value": list(rd.get("when_in") or [])}],
                                 **common))
    return out


def all_builtin(db: Session) -> list[dict]:
    """Every built-in skill: the code's, then each template's."""
    from app.models.skill import Skill

    skills_by_key = {s.key: {"id": s.id, "name": s.name} for s in db.query(Skill).all()}
    return code_rules(skills_by_key) + template_rules(db, skills_by_key)
