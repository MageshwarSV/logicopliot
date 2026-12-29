"""ERP column rules (P1 + P2, 2026-11-27): what each ERP Excel column accepts, checked BEFORE
the workbook goes to the ERP, so a value the ERP would refuse never reaches it.

Rules belong to the ERP column (sheet + header), not to the Cargora box: one box can feed two
columns (Country of Origin -> Country_of_Origin and COO_Issuing_Country), and each column's
rule applies. Stored per template on TemplateGroup.erp_column_rules, keyed "SHEET|Header":

    {"required": bool, "length": int, "length_mode": "exact" | "max", "master": "country" |
     "currency" | "unit", "number": bool, "pattern": "regex", "message": "shown when the
     pattern fails", "uppercase": bool, "off": bool,
     "allowed": ["PKG", "PLT", ...]            (R3, 2026-11-28: only these values),
     "length_when": {"column": "TransportModeCode", "lengths": {"A": 3, "S": 5}}
                                                (R3: the length depends on another column),
     "tariff_unit_of": "RITC"                  (a product-line unit column: the Indian Customs
                                                Tariff's standard unit of the CTH in that column
                                                of the same row - see tariff_unit_columns)}

R1 (2026-11-28): the check also applies each SOURCE field's own job-screen validation pattern
(FieldMark / CustomField validation_pattern) to the value the column sends - before, that ran
only in the browser and never on product lines.

Built in (no setup): every column whose header names a country code (Country_of_Origin,
COO_Issuing_Country, CountryOfOriginCode, CountryOfShipmentCode, MFG_Country,
Supplier_Country_Code ...) must be a 2-letter ISO country code - the rule SOFTLINK enforced on
JOB-E6C19F and again the next day. A stored rule replaces the built-in one; "off" removes it.
The goods description of a product line (Product_Description, Product_Desc, ITEM_DESCRIPTION)
must not be empty - see builtin_rule.

Two effects:
  effective_config()  - a copy of the template's Excel config where a country-code column
                        turns a country written in full into its code when certain
                        ("POLAND" -> "PL") and an uppercase column upper-cases. Per COLUMN,
                        inside the build: the same value feeding another column is untouched.
  check()             - every cell of the workbook as it would be built, against the rules.
                        What fails is reported in the ERP-rejection card's own shape
                        (erp_rejection.build_items), so the operator gets Fix -> box in red.
"""
from __future__ import annotations

import copy
import re

from sqlalchemy.orm import Session

from app.core.erp_masters import MASTERS

COUNTRY_TRANSFORM = "country_iso2"
CURRENCY_TRANSFORM = "currency_code"
UPPER_TRANSFORM = "upper"
_NO_COUNTRY_RULE = ("certificate", "percent", "amount", "%", "name", "address")


def _norm(s) -> str:
    return re.sub(r"[\s_\-.]+", "", str(s or "")).lower()


def rule_key(sheet: str | None, header: str | None) -> str:
    return f"{(sheet or '').strip()}|{(header or '').strip()}"


# The ERP's own unit for a tariff code (4S - Sea Export, 22 Dec 2026): an SQC unit other than the
# CTH's "RITC standard unit" (KGS on a guide rod, 84833000 = NOS) makes the ERP stop on "Warnings
# Found." after the Excel upload - the entry never finishes. A column with this rule always sends
# the tariff's unit for its row's CTH (Auto ERP fills it, app/core/auto_erp_complete.py) and a
# manual job with another unit is stopped here, before the ERP, with the unit it needs.
TARIFF_UNIT_KEY = "tariff_unit_of"


def tariff_unit_columns(group) -> list[dict]:
    """The product-line columns whose rule is tariff_unit_of, with the CTH column it names:
    [{"sheet", "header", "field", "cth_header", "cth_field"}] - field labels as the job holds them."""
    from app.core.excel_entry import _literals, sheet_plans

    rules = effective_rules(group)
    if not any(r.get(TARIFF_UNIT_KEY) for r in rules.values()):
        return []
    out = []
    for plan in sheet_plans(getattr(group, "excel_config", None) or {}):
        if plan["scope"] != "line":
            continue
        by_header = {(c.get("header") or c.get("field") or ""): c for c in plan["columns"]}
        for col in plan["columns"]:
            header = col.get("header") or col.get("field") or ""
            of = (rules.get(rule_key(plan.get("sheet"), header)) or {}).get(TARIFF_UNIT_KEY)
            cth_col = by_header.get(str(of or ""))
            if cth_col is None or _literals(col) is not None:
                continue
            field = str(col.get("field") or "").split("@@")[0].strip()
            cth_field = str(cth_col.get("field") or "").split("@@")[0].strip()
            if field and cth_field:
                out.append({"sheet": plan.get("sheet") or "", "header": header, "field": field,
                            "cth_header": str(of), "cth_field": cth_field})
    return out


def tariff_unit_problem(db: Session, value, cth) -> str | None:
    """Why this unit is not the tariff's unit for the CTH, or None (right, or no tariff unit known
    for that CTH - nothing to hold it to)."""
    from app.core.customs_tariff import clean_cth, unit_of

    unit = unit_of(db, cth)
    if not unit or str(value or "").strip().upper() == unit:
        return None
    return (f"Must be {unit} - the Indian Customs Tariff's unit for CTH {clean_cth(cth)}. "
            f"The ERP stops on any other unit.")


def builtin_rule(header: str | None) -> dict | None:
    """The rule a column gets without any setup, or None."""
    h = str(header or "").lower()
    n = _norm(header)
    if "country" in n and not any(w in h for w in _NO_COUNTRY_RULE):
        return {"master": "country", "builtin": True}
    # Inv_Currency, Frt_Currency, Misc_Charge_Currency, CURRENCY_CODE ... - 3-letter codes
    # (SOFTLINK: "Entry should be of 3 characters", 2026-11-27). Production held only valid
    # codes or blanks in every one of them over the 14 days before this was added.
    if "currency" in n:
        return {"master": "currency", "builtin": True}
    # The ERP: "PortOfShipmentCode Entry should be of 3 characters for transport mode Air" /
    # "... 5 characters for transport mode Sea" (production, 2026-11). Accepted jobs agree: an
    # IATA airport (PVG, HKG) for air, a UN/LOCODE (CNSHA) for sea.
    if n == "portofshipmentcode":
        return {"length_when": dict(PORT_BY_MODE), "builtin": True}
    # What the goods are, on every product line. SOFTLINK takes the workbook without it, then
    # refuses the save in a popup of its own ("Data Validation Failure - 1 Invoice have been found
    # with empty product description", JOB-56C429, JOB-17E1FB, JOB-5AB0AC, 21-26 Dec 2026), and the
    # job was left as "The web-entry got stuck" with no reason. Of the jobs sent since 25 Nov, none
    # with an empty one was accepted.
    if n in GOODS_COLUMNS:
        return {"required": True, "builtin": True}
    return None


GOODS_COLUMNS = ("productdescription", "productdesc", "itemdescription")


PORT_BY_MODE = {"column": "TransportModeCode", "lengths": {"A": 3, "AIR": 3, "S": 5, "SEA": 5}}
_MODE_NAME = {"A": "Air", "S": "Sea"}


def _columns(cfg: dict):
    from app.core.excel_entry import sheet_plans

    for plan in sheet_plans(cfg or {}):
        for col in plan["columns"]:
            header = col.get("header") or col.get("field") or ""
            yield plan, col, header


def effective_rules(group) -> dict[str, dict]:
    """{key: rule} for every column of the template's Excel config that has one."""
    stored = {k: v for k, v in ((getattr(group, "erp_column_rules", None) or {}).items()) if isinstance(v, dict)}
    out: dict[str, dict] = {}
    for plan, _col, header in _columns(getattr(group, "excel_config", None) or {}):
        key = rule_key(plan.get("sheet"), header)
        rule = stored.get(key)
        if rule is not None:
            if rule.get("off"):
                continue
            out[key] = {**rule, "builtin": False}
            continue
        b = builtin_rule(header)
        if b:
            out[key] = b
    return out


def _add_show_if(group, cfg: dict) -> None:
    """Each column reading a field that has a `show_if` (app/core/show_if.py) carries it, so the
    workbook leaves that cell blank wherever the field is hidden (excel_entry _rows_for_plan)."""
    from sqlalchemy.orm import object_session

    conds: dict[str, dict] = {}
    for doc in getattr(group, "documents", None) or []:
        for m in getattr(doc, "marks", None) or []:
            if getattr(m, "show_if", None):
                conds.setdefault(m.label_name, m.show_if)
    db = object_session(group)
    if db is not None:
        from app.models.custom_field import CustomField

        for c in db.query(CustomField).filter(CustomField.group_id == group.id,
                                              CustomField.show_if.isnot(None)).all():
            if c.show_if:
                conds.setdefault(c.label_name, c.show_if)
    if not conds:
        return
    sheets = cfg.get("sheets") if isinstance(cfg.get("sheets"), list) and cfg.get("sheets") else [cfg]
    for container in sheets:
        for col in container.get("columns") or []:
            if isinstance(col, dict) and not col.get("show_if"):
                cond = conds.get(str(col.get("field") or "").split("@@")[0].strip())
                if cond:
                    col["show_if"] = cond


def _add_value_fixes(group, cfg: dict) -> None:
    """Self-healing level 3: each column fed by a box with APPROVED value fixes carries them as
    "value_fix" ({normalised refused value: value to send}), applied by excel_entry."""
    from sqlalchemy.orm import object_session

    db = object_session(group)
    if db is None or not getattr(group, "id", None):
        return
    try:
        from app.core.value_fixes import approved

        fixes = approved(db, group.id)
    except Exception:  # noqa: BLE001 - no fixes table yet (an old database): build as before
        return
    if not fixes:
        return
    sheets = cfg.get("sheets") if isinstance(cfg.get("sheets"), list) and cfg.get("sheets") else [cfg]
    for container in sheets:
        for col in container.get("columns") or []:
            if isinstance(col, dict):
                label = str(col.get("field") or "").split("@@")[0].strip()
                if label in fixes:
                    col["value_fix"] = fixes[label]


def effective_config(group) -> dict:
    """The template's Excel config with the per-column conversions the rules call for."""
    cfg = copy.deepcopy(getattr(group, "excel_config", None) or {})
    if not cfg:
        return cfg
    _add_show_if(group, cfg)
    _add_value_fixes(group, cfg)
    rules = effective_rules(group)
    if not rules:
        return cfg
    from app.core.excel_entry import sheet_plans

    raw_sheets = cfg.get("sheets") if isinstance(cfg.get("sheets"), list) and cfg.get("sheets") else None
    containers = raw_sheets if raw_sheets else [cfg]
    for i, container in enumerate(containers):
        sheet = container.get("sheet") if raw_sheets else sheet_plans(cfg)[0].get("sheet")
        for col in container.get("columns") or []:
            if not isinstance(col, dict) or col.get("transform"):
                continue
            rule = rules.get(rule_key(sheet, col.get("header") or col.get("field") or ""))
            if not rule:
                continue
            if rule.get("master") == "country":
                col["transform"] = COUNTRY_TRANSFORM
            elif rule.get("master") == "currency":
                col["transform"] = CURRENCY_TRANSFORM
            elif rule.get("uppercase"):
                col["transform"] = UPPER_TRANSFORM
    return cfg


def describe(rule: dict) -> str:
    """The rule in words an operator understands."""
    if rule.get("master") in MASTERS:
        return MASTERS[rule["master"]][0]
    parts = []
    if rule.get("length_when"):
        lw = rule["length_when"]
        seen = {}
        for k, n in (lw.get("lengths") or {}).items():
            seen.setdefault(n, _MODE_NAME.get(k.upper(), k.title()))
        parts.append(", ".join(f"{n} characters for {name}" for n, name in seen.items())
                     + f" (by {lw.get('column')})")
    if rule.get(TARIFF_UNIT_KEY):
        parts.append(f"the Indian Customs Tariff's unit for the CTH in {rule[TARIFF_UNIT_KEY]}")
    if rule.get("allowed"):
        vals = list(rule["allowed"])
        parts.append("one of " + ", ".join(vals[:8]) + (f" (+{len(vals) - 8} more)" if len(vals) > 8 else ""))
    if rule.get("required"):
        parts.append("must not be empty")
    if rule.get("number"):
        parts.append("a number")
    if rule.get("length"):
        n = int(rule["length"])
        parts.append(f"exactly {n} characters" if (rule.get("length_mode") or "max") == "exact" else f"at most {n} characters")
    if rule.get("pattern"):
        parts.append(rule.get("message") or "in the format the ERP expects")
    text = ", ".join(parts) or "a value the ERP accepts"
    return text[:1].upper() + text[1:] + "."


def validate(value, rule: dict, row: dict | None = None) -> str | None:
    """Why the value breaks the rule (in plain words), or None when it is fine. `row` is
    {header: value} of the same Excel row, for a rule that depends on another column."""
    v = "" if value is None else str(value).strip()
    if not v:
        return "This must not be empty." if rule.get("required") else None
    lw = rule.get("length_when")
    if isinstance(lw, dict) and row is not None:
        mode = str(row.get(lw.get("column") or "") or "").strip().upper()
        want = (lw.get("lengths") or {}).get(mode)
        if want and len(v) != int(want):
            return f"Exactly {want} characters when {lw.get('column')} is {_MODE_NAME.get(mode, mode)} (this has {len(v)})."
    if rule.get("allowed"):
        allowed = {str(a).strip().upper() for a in rule["allowed"] if str(a).strip()}
        if allowed and v.upper() not in allowed:
            vals = sorted(allowed)
            return "One of: " + ", ".join(vals[:12]) + (" ..." if len(vals) > 12 else "") + "."
    master = rule.get("master")
    if master in MASTERS:
        return None if MASTERS[master][1](v) else MASTERS[master][0]
    if rule.get("number"):
        try:
            float(v.replace(",", ""))
        except ValueError:
            return "A number (digits only)."
    if rule.get("length"):
        n = int(rule["length"])
        exact = (rule.get("length_mode") or "max") == "exact"
        if exact and len(v) != n:
            return f"Exactly {n} characters."
        if not exact and len(v) > n:
            return f"At most {n} characters (this has {len(v)})."
    if rule.get("pattern"):
        try:
            if not re.fullmatch(rule["pattern"], v):
                return (rule.get("message") or "Not in the format the ERP expects.").rstrip(".") + "."
        except re.error:
            return None          # a broken pattern never blocks a job
    return None


def check(db: Session, job, group, values: dict, rows: dict) -> list[dict]:
    """Every cell that breaks a rule, as ERP-rejection rows:
    [{"sheet", "column", "invoice", "product", "rule", "text"}]."""
    from app.core.excel_entry import _rows_for_plan, invoice_of, sheet_plans

    rules = effective_rules(group)
    patterns = field_patterns(db, group)
    if not rules and not patterns:
        return []
    cfg = effective_config(group)
    out: list[dict] = []
    for plan in sheet_plans(cfg):
        cols = plan["columns"]
        wanted = [(ci, rules.get(rule_key(plan.get("sheet"), c.get("header") or c.get("field") or "")))
                  for ci, c in enumerate(cols)]
        wanted = [(ci, r) for ci, r in wanted if r]
        # The source field's own job-screen format, on a column that sends the value as typed
        # (no conversion, no list / pattern rule of its own that already decides it).
        own = [(ci, patterns[str(c.get("field") or "").split("@@")[0].strip()]) for ci, c in enumerate(cols)
               if str(c.get("field") or "").split("@@")[0].strip() in patterns
               and not c.get("transform") and not c.get("ai_map")
               and not any(k in (rules.get(rule_key(plan.get("sheet"), c.get("header") or c.get("field") or "")) or {})
                           for k in ("master", "pattern", "allowed", "off"))]
        if not wanted and not own:
            continue
        headers = [c.get("header") or c.get("field") or "" for c in cols]
        try:
            data = _rows_for_plan(plan, values, rows)
        except Exception:  # noqa: BLE001 - the build itself reports a broken mapping
            continue
        seen_in_invoice: dict[int, int] = {}
        for i, line in enumerate(data):
            inv = prod = None
            if plan["scope"] == "line":
                inv = invoice_of(i, values, rows)
                seen_in_invoice[inv] = seen_in_invoice.get(inv, 0) + 1
                prod = seen_in_invoice[inv]
            elif plan["scope"] == "invoice":
                inv = i + 1
            row_ctx = {h: (line[k] if k < len(line) else "") for k, h in enumerate(headers)}
            flagged: set[int] = set()
            for ci, rule in wanted:
                cell = line[ci] if ci < len(line) else ""
                # A column that sends the country NAME (transform country_name - eRoyal wants
                # "CHINA", not "CN") is checked on the country itself: the name is turned back
                # into its code first, so "CHINA" passes and "XYZ" still fails.
                if rule.get("master") == "country" and cols[ci].get("transform") == "country_name":
                    from app.core.erp_masters import normalize_country

                    cell = normalize_country(cell)
                why = (tariff_unit_problem(db, cell, row_ctx.get(rule[TARIFF_UNIT_KEY]))
                       if rule.get(TARIFF_UNIT_KEY) else None) or validate(cell, rule, row_ctx)
                if why:
                    flagged.add(ci)
                    header = headers[ci]
                    out.append({"sheet": plan.get("sheet") or "", "column": header, "invoice": inv,
                                "product": prod, "rule": why,
                                "text": f"{plan.get('sheet')} {header} {why}"})
            for ci, (pattern, message) in own:
                if ci in flagged:
                    continue
                v = str((line[ci] if ci < len(line) else "") or "").strip()
                try:
                    bad = bool(v) and re.fullmatch(pattern, v) is None
                except re.error:
                    bad = False          # a broken pattern never blocks a job
                if bad:
                    header = headers[ci]
                    why = (message or "Not in the format this field expects").rstrip(".") + "."
                    out.append({"sheet": plan.get("sheet") or "", "column": header, "invoice": inv,
                                "product": prod, "rule": why,
                                "text": f"{plan.get('sheet')} {header} {why}"})
    return out


def field_patterns(db: Session, group) -> dict[str, tuple[str, str | None]]:
    """{field label: (validation_pattern, validation_message)} for the template's fields."""
    from app.models.custom_field import CustomField

    out: dict[str, tuple[str, str | None]] = {}
    for doc in getattr(group, "documents", None) or []:
        for m in getattr(doc, "marks", None) or []:
            if (m.validation_pattern or "").strip():
                out.setdefault(m.label_name, (m.validation_pattern.strip(), m.validation_message))
    if getattr(group, "id", None):
        for c in db.query(CustomField).filter(CustomField.group_id == group.id).all():
            if (c.validation_pattern or "").strip():
                out.setdefault(c.label_name, (c.validation_pattern.strip(), c.validation_message))
    return out


def pre_check(db: Session, job, values: dict, rows: dict) -> dict | None:
    """The card for what would be refused, or None when everything passes (or the template is
    not Excel entry, or a hand-edited Excel replaces the generated one)."""
    from app.core.erp_excel_edit import edited_file
    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or (group.entry_mode or "fields") != "excel" or edited_file(job.id) is not None:
        return None
    problems = check(db, job, group, values, rows)
    # Quotation skill (self-healing level 3): a quotation that is empty, or has never worked at this
    # branch, stops the job here instead of on the ERP's quotation screen. Templates switched on only.
    quot = None
    try:
        from app.core import quotation_skill

        quot = quotation_skill.check(db, job, group, values)
    except Exception:  # noqa: BLE001 - the skill must never block a job by failing itself
        quot = None
    if not problems and not quot:
        return None
    from app.core.erp_rejection import build_items

    items = build_items(db, job, problems) if problems else []
    if quot:
        from app.core.quotation_skill import problem_item

        items.append(problem_item(db, job, quot))
    return {"kind": "pre_check", "items": items, "erp_rows": problems, "excel_edited": False, "ai": False}


def summary(help_: dict) -> str:
    items = help_.get("items") or []
    parts = [f"{i.get('display')}{' (' + i['where'] + ')' if i.get('where') else ''}: {i.get('needs')}" for i in items[:3]]
    more = f" (and {len(items) - 3} more)" if len(items) > 3 else ""
    return ("Not sent to the ERP - it would refuse these values. Fix them and submit again: "
            + " | ".join(parts) + more)[:2000]


# ---------------------------------------------------------------- P3: rejections -> suggestions

SUGGESTED_KEY = "_suggested"
DISMISSED_KEY = "_dismissed"
_LEN = re.compile(r"should be (?:of\s+)?(\d+)\s+char", re.I)
_REQUIRED = ("mandatory", "required", "cannot be blank", "can not be blank", "should not be blank",
             "should not be empty", "cannot be empty")
_UNKNOWN = ("not available", "does not exist", "not found", "invalid", "not valid", "not in")


def infer_rule(erp_text: str) -> dict | None:
    """A rule from the ERP's own wording, or {"needs_list": True} when the ERP refused a
    value it does not know (only a person can give the list), or None."""
    t = (erp_text or "").lower()
    m = _LEN.search(t)
    if m:
        return {"length": int(m.group(1)), "length_mode": "exact"}
    if any(w in t for w in _REQUIRED):
        return {"required": True}
    if any(w in t for w in _UNKNOWN):
        return {"needs_list": True}
    return None


def _covered(rule: dict, active: dict | None) -> bool:
    """The column's current rule already stops what the suggestion would."""
    if not active:
        return False
    if rule.get("required"):
        return bool(active.get("required"))
    if rule.get("length"):
        n = rule["length"]
        if active.get("master") == "country" and n == 2:
            return True
        if active.get("master") == "currency" and n == 3:
            return True
        return active.get("length") == n and (active.get("length_mode") or "max") == "exact"
    return False


def record_suggestions(db: Session, job, help_: dict) -> int:
    """After the ERP refused an import: remember, on the template, a rule per refused column so
    a Super Admin can add it with one click (ERP Column Rules). Returns how many are new.
    Never raises into the run (the caller wraps it)."""
    from datetime import datetime, timezone

    from app.models.template_group import TemplateGroup

    group = db.get(TemplateGroup, job.group_id) if job.group_id else None
    if group is None or not (help_ or {}).get("erp_rows"):
        return 0
    keys = {(_norm(p.get("sheet")), _norm(h)): rule_key(p.get("sheet"), h)
            for p, _c, h in _columns(group.excel_config or {})}
    stored = dict(group.erp_column_rules or {})
    suggested = dict(stored.get(SUGGESTED_KEY) or {})
    dismissed = set(stored.get(DISMISSED_KEY) or [])
    active = effective_rules(group)
    new = 0
    for row in help_["erp_rows"]:
        key = keys.get((_norm(row.get("sheet")), _norm(row.get("column"))))
        rule = infer_rule(row.get("rule") or row.get("text") or "")
        if not key or not rule:
            continue
        sig = f"{key}::{sorted(rule.items())}"
        if sig in dismissed or _covered(rule, active.get(key)):
            continue
        cur = suggested.get(key)
        if cur and cur.get("rule") == rule:
            cur["count"] = int(cur.get("count") or 1) + (0 if cur.get("last_job") == job.reference else 1)
        else:
            cur = {"rule": rule, "count": 1}
            new += 1
        cur.update({"erp_text": (row.get("rule") or "")[:200], "last_job": job.reference,
                    "last_at": datetime.now(timezone.utc).isoformat()})
        suggested[key] = cur
    if suggested != (stored.get(SUGGESTED_KEY) or {}):
        stored[SUGGESTED_KEY] = suggested
        group.erp_column_rules = stored
    return new


# ---------------------------------------------------------------- the boxes that feed a coded column

def master_by_label(group) -> dict[str, str]:
    """{Cargora field label: "country" | "currency"} for every field that feeds an ERP column
    whose rule is a country / currency code - the job screen turns those boxes into a search
    dropdown that saves the code ("Poland" picked -> "PL" saved), and saving checks it."""
    if group is None or (getattr(group, "entry_mode", None) or "fields") != "excel":
        return {}
    rules = effective_rules(group)
    out: dict[str, str] = {}
    # Labels whose country columns ALL send the name (transform country_name - eRoyal): they
    # show and save "CHINA". One code column among them and the box stays on the code.
    name_only: dict[str, bool] = {}
    for plan, col, header in _columns(getattr(group, "excel_config", None) or {}):
        rule = rules.get(rule_key(plan.get("sheet"), header))
        master = (rule or {}).get("master")
        if master not in ("country", "currency"):
            continue
        for label in [col.get("field") or ""] + list(col.get("fallback_fields") or []):
            label = str(label).split("@@")[0].strip()
            if label and not label.startswith("#"):
                out.setdefault(label, master)
                if master == "country":
                    is_name = col.get("transform") == "country_name"
                    name_only[label] = name_only.get(label, True) and is_name
    for label, only_names in name_only.items():
        if only_names and out.get(label) == "country":
            out[label] = "country_name"
    # A box with its own AI-aided condition (Mageshwar, 2026-11-27) keeps it: it saves
    # "BRAZIL (BR)" and its Excel column sends the code in brackets - no dropdown from here.
    for label in _ai_aided_labels(group):
        out.pop(label, None)
    return out


def _ai_aided_labels(group) -> set[str]:
    from sqlalchemy.orm import object_session

    labels: set[str] = set()
    for doc in getattr(group, "documents", None) or []:
        for m in getattr(doc, "marks", None) or []:
            if (getattr(m, "ai_aided_prompt", None) or "").strip():
                labels.add(m.label_name)
    db = object_session(group)
    if db is not None:
        from app.models.custom_field import CustomField

        for c in db.query(CustomField).filter(CustomField.group_id == group.id).all():
            if (getattr(c, "ai_aided_prompt", None) or "").strip():
                labels.add(c.label_name)
    return labels


def code_for_saving(master: str, value: str) -> str:
    """What an operator's typed / picked value is saved as, or raises ValueError (why)."""
    from app.core.erp_masters import COUNTRIES, CURRENCIES, MASTERS, normalize_country, normalize_currency

    v = (value or "").strip()
    if not v:
        return value
    if master == "country_name":
        from app.core.erp_masters import country_name

        if normalize_country(v).upper() not in COUNTRIES:
            raise ValueError(f"Pick from the list - {MASTERS[master][0]}")
        return country_name(v)
    code = normalize_country(v) if master == "country" else normalize_currency(v)
    ok = code.upper() in (COUNTRIES if master == "country" else CURRENCIES)
    if not ok:
        raise ValueError(f"Pick from the list - {MASTERS[master][0]}")
    return code.upper()
