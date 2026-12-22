"""A field shown only when another field holds one of the listed values (FieldMark / CustomField
`show_if`) - 4S Air Export, 2026-12-01: the DBK fields and Marks & Nos appear only when the
Scheme Code is 19, 21 or RD (RoDTEP).

    {"field": "Scheme Code", "in": ["19", "21", "RD"]}

A product-line field follows its OWN line's value of that field; a job-level field is shown when
any line - or the job-level value - matches. A hidden field counts as empty: it is never
mandatory and its ERP Excel cell is blank. Its stored value is kept, so switching the deciding
field back shows it again. The Screen Designer always lists every field.
"""
from __future__ import annotations

import re


def clean(value) -> dict | None:
    """The setting as stored, or None (always shown). Raises ValueError when it is malformed."""
    if value in (None, "", {}, []):
        return None
    if not isinstance(value, dict):
        raise ValueError("Show only when must be {'field': ..., 'in': [...]}.")
    field = str(value.get("field") or "").strip()
    allowed = [str(v).strip() for v in (value.get("in") or []) if str(v).strip()]
    if not field:
        raise ValueError("Show only when needs the field that decides it.")
    if not allowed:
        raise ValueError("Show only when needs at least one value.")
    return {"field": field, "in": allowed}


def _keys(value) -> set[str]:
    """The ways one saved value can be matched: "19", "19:19-DRAWBACK (DBK)", "19-DRAWBACK" -> 19."""
    v = str(value or "").strip().upper()
    if not v:
        return set()
    out = {v}
    for sep in (":", "-", " "):
        head = v.split(sep, 1)[0].strip()
        if head:
            out.add(head)
    m = re.search(r"\(([^()]+)\)\s*$", v)
    if m:
        out.add(m.group(1).strip())
    return out


def met(cond: dict | None, values) -> bool:
    """True when the field is shown. `values`: the deciding field's value(s) that apply - one
    line's value for a product-line field, every value on the job for a job-level one."""
    if not cond:
        return True
    allowed = {str(v).strip().upper() for v in cond.get("in") or []}
    if isinstance(values, (str, type(None))):
        values = [values]
    return any(_keys(v) & allowed for v in values)


def rules(value) -> list[dict]:
    """One condition, or a list of them, as a list - the shape `default_by` is read in."""
    return [c for c in (value if isinstance(value, list) else [value])
            if isinstance(c, dict) and str(c.get("field") or "").strip()]


def chain_value(chain: list[dict], values_for) -> str:
    """What a chain of `default_by` rules decides. The FIRST rule whose condition is met gives
    its "then"; when none is met the LAST rule's "else" answers. `values_for(field)` returns the
    deciding field's value(s) that apply here.

    A single rule is the old behaviour exactly: met -> then, not met -> its own else."""
    if not chain:
        return ""
    for cond in chain:
        if met(cond, values_for(cond["field"])):
            return cond.get("then", "")
    return chain[-1].get("else", "")

_FIELD = re.compile(r"\[\[(.+?)\]\]")
_OPTIONAL = re.compile(r"\{\{(.*?)\}\}", re.S)


def expand(text: str, value_of) -> str:
    """Put other fields' values into a `default_by` answer.

    `[[Label]]` is replaced by that field's value. A piece wrapped in `{{ }}` is kept only when
    every `[[Label]]` inside it has a value, and dropped whole when one is empty - so a sentence
    does not end in "DT.." when the document printed no date.

    Marks & Nos needs it (4S Sea / Air Export, 2026-12-22): on a LUT shipment 4S write the
    letter-of-undertaking sentence with the ARN and its date, which until now an operator typed
    by hand onto every job. Text with no [[ ]] in it comes back unchanged, so every rule written
    before this behaves exactly as it did.
    """
    if not text or "[[" not in text:
        return text or ""

    def _one(m) -> str:
        return str(value_of(m.group(1).strip()) or "").strip()

    def _segment(m) -> str:
        inner = m.group(1)
        if any(not _one(f) for f in _FIELD.finditer(inner)):
            return ""
        return _FIELD.sub(_one, inner)

    return _FIELD.sub(_one, _OPTIONAL.sub(_segment, text))

def named_fields(chain: list[dict]) -> set[str]:
    """Every field a chain's answers NAME with [[Label]] - not the fields that decide which
    answer applies. Saving one of these has to rewrite the answer too: typing the LUT's ARN
    changes what Marks & Nos says, even though the rule is decided by LUT / IGST."""
    out: set[str] = set()
    for cond in chain or []:
        for part in (cond.get("then"), cond.get("else")):
            for m in _FIELD.finditer(str(part or "")):
                out.add(m.group(1).strip())
    return out
