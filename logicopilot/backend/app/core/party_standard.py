"""The Cargora party standard: one meaning, one screen name, for the same field on every template
of every tenant (agreed 20 Dec 2026, from Live IMPEX, eRoyal and ICEGATE practice).

A job names up to three companies, each picked the same way - as printed on the document -> the
ERP's own name -> its branch -> that branch's details:
  * Party     - the importer (import) / exporter (export) on the Bill of Entry / Shipping Bill.
                Always an Indian IEC holder, so its country is always India.
  * Customer  - who hired and bills the customs broker (often a forwarder). Carries the quotation.
                Never goes to customs. Kept in the "quotation" master (Erp Entry Name / branch_name /
                quotation_address).
  * Branch    - the broker's own office that handles the job (MAA, BLR ...).

Each template field keeps its own label_name (the Excel, the ERP robot, skills and learning use
it); CustomField.standard_key / FieldMark.standard_key say what it means, and the screen name
comes from here (display_label). Matched by label_name - and, where one label_name means
different things on different templates, by what the template already shows it as.
"""
from __future__ import annotations

import re

# standard_key -> (screen name on an import template, on an export template)
SCREEN_NAMES: dict[str, tuple[str, str]] = {
    "party.doc_name": ("Importer (as on document)", "Exporter (as on document)"),
    "party.doc_address": ("Importer Address (as on document)", "Exporter Address (as on document)"),
    "party.name": ("Party", "Party"),
    "party.branch": ("Party Branch", "Party Branch"),
    "party.address": ("Party Branch Address", "Party Branch Address"),
    "party.country": ("Party Country", "Party Country"),
    "customer.doc_name": ("Customer (as on document)", "Customer (as on document)"),
    "customer.name": ("Customer", "Customer"),
    "customer.branch": ("Customer Branch", "Customer Branch"),
    "customer.address": ("Customer Address", "Customer Address"),
    "own_branch": ("Branch (our office)", "Branch (our office)"),
}
KEYS = tuple(SCREEN_NAMES)

# label_name (lower case) -> standard_key, for a field whose meaning is the same everywhere.
_BY_LABEL = {
    "erp consignee name": "party.name",
    "erp importer address / branch code": "party.branch",
    "erp branch address": "party.address",
    "erp consignee country": "party.country",
    "quotation name": "customer.doc_name",
    "erp entry name": "customer.name",
    "branch_name": "customer.branch",
    "quotation_address": "customer.address",
}


def standard_key_for(label_name: str | None, shown_as: str | None, mode: str | None, is_mark: bool) -> str | None:
    """The standard meaning of one template field, or None when it is not part of the standard
    (or its meaning cannot be told for sure - such a field is left exactly as it is).

    shown_as is what the template shows it as today; mode is the template's import / export."""
    label = (label_name or "").strip().lower()
    shown = (shown_as or "").strip().lower()
    export = (mode or "").lower().endswith("export")
    if not is_mark and label in _BY_LABEL:
        return _BY_LABEL[label]
    if is_mark:
        # Export documents print the exporter's own name and address.
        if export and label == "exporter name":
            return "party.doc_name"
        if export and label == "exporter address":
            return "party.doc_address"
        return None
    # "Consignee" is the importer as printed on an import document; on 4S's export templates the
    # same field holds the exporter ("Document Exporter Name"). Anywhere else its meaning is not
    # certain (on an export it can be the foreign buyer), so it is left alone.
    if label == "consignee":
        if not export:
            return "party.doc_name"
        if shown == "document exporter name":
            return "party.doc_name"
        return None
    if label == "consignee address" and not export:
        return "party.doc_address"
    # "Destination" is the broker's own office only where the template already says so; on any
    # other template it can be a port or a country.
    if label == "destination" and shown == "erp branch":
        return "own_branch"
    return None


def screen_name(key: str, mode: str | None) -> str:
    imp, exp = SCREEN_NAMES[key]
    return exp if (mode or "").lower().endswith("export") else imp


_SL_PATTERNS = (
    re.compile(r"\((\d+)\)\s*$"),                 # "CHENGALPATTU (0)", "33 (33)"
    re.compile(r"^\s*branch\s*#?\s*(\d+)\s*$", re.I),  # "BRANCH # 12", "BRANCH 1"
    re.compile(r"^\s*(\d+)\s*-\s*\S"),            # "15 - TUMKUR"
    re.compile(r"^\s*(\d+)\s*$"),                 # "33"
    re.compile(r"\bBR\s*-?\s*(\d+)\s*$", re.I),   # "ORAGADAM - BR-0"
)


def branch_sl_no(branch: str | None) -> str:
    """The customs Branch Sl. No. inside an ERP branch name - "CHENGALPATTU (0)" -> "0",
    "BRANCH # 12" -> "12", "15 - TUMKUR" -> "15", "33" -> "33". "" when the name carries no number
    ("ORAGADAM"): the number is then simply not known, never guessed."""
    text = " ".join(str(branch or "").split())
    for pat in _SL_PATTERNS:
        m = pat.search(text)
        if m:
            return str(int(m.group(1)))
    return ""


# The job value an ERP Excel column can name for the Branch Sl. No. (any tenant, any template).
BRANCH_SL_NO_LABEL = "Party Branch Sl No"
_BRANCH_FIELD = "erp importer address / branch code"


def branch_sl_no_values(values: dict) -> dict:
    """{"Party Branch Sl No": "0"} from the job's picked Party Branch, or {} when it has no number."""
    low = {str(k).strip().lower(): v for k, v in (values or {}).items() if "@@" not in str(k)}
    sl = branch_sl_no(low.get(_BRANCH_FIELD))
    return {BRANCH_SL_NO_LABEL: sl} if sl else {}
