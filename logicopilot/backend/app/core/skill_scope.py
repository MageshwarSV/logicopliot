"""Which skills apply to a job, and which wins when two disagree (2026-12-03).

A skill's scope is five levels, each "any" when empty:
    tenant     scope_kind "customer" + tenant_id   (else trade-wide: every customer)
    importer   party_name
    stream     stream ("Air Import") - names both direction and mode
    direction  "Import" / "Export"
    mode       "Sea" / "Air" / "Train"

The ERP is NOT a skill level: ERP formats live in the ERP map (app/models/erp_learning.py,
ErpValueMap), so a customer moving to another ERP keeps every skill.

Precedence - the most specific skill wins:
    tenant + importer > tenant + stream > tenant + import/export > tenant
    > trade-wide + stream > trade-wide + import/export > trade-wide
(mode-only counts like import/export; an importer is always within a tenant.)

Nothing calls this yet: skills are applied on jobs from phase 7.
"""
from __future__ import annotations


def split_stream(stream: str) -> tuple[str, str]:
    """"Air Import" -> ("Import", "Air"); "" -> ("", "")."""
    parts = (stream or "").split()
    if len(parts) != 2:
        return "", ""
    return parts[1].title(), parts[0].title()


def rule_scope(rule) -> dict:
    """The rule's five levels, with direction/mode taken from stream when stream is set."""
    stream = (getattr(rule, "stream", "") or "").strip()
    direction, mode = split_stream(stream) if stream else ("", "")
    direction = direction or (getattr(rule, "direction", "") or "").strip().title()
    mode = mode or (getattr(rule, "mode", "") or "").strip().title()
    tenant = getattr(rule, "tenant_id", None) if getattr(rule, "scope_kind", "") == "customer" else None
    return {"tenant_id": tenant or "", "importer": (getattr(rule, "party_name", "") or "").strip(),
            "stream": stream, "direction": direction, "mode": mode}


LEVELS = ("trade", "import_export", "stream", "tenant", "importer")


def level(rule) -> str:
    """The one level a skill is shown under in Skill Studio - its narrowest part: importer >
    tenant > stream > import/export > trade-wide. (A tenant skill for one stream is "tenant";
    the stream shows as its operation.)"""
    sc = rule_scope(rule)
    if sc["importer"]:
        return "importer"
    if sc["tenant_id"]:
        return "tenant"
    if sc["direction"] and sc["mode"]:
        return "stream"
    if sc["direction"] or sc["mode"]:
        return "import_export"
    return "trade"


def applies(rule, *, tenant_id: str, stream: str, importer: str = "") -> bool:
    """Does this rule's scope cover a job of this tenant / stream / importer?"""
    sc = rule_scope(rule)
    job_dir, job_mode = split_stream(stream)
    if sc["tenant_id"] and sc["tenant_id"] != tenant_id:
        return False
    if sc["importer"] and sc["importer"].casefold() != (importer or "").strip().casefold():
        return False
    if sc["direction"] and sc["direction"] != job_dir:
        return False
    if sc["mode"] and sc["mode"] != job_mode:
        return False
    return True


def specificity(rule) -> int:
    """Higher = more specific = wins. Follows the precedence in the module docstring."""
    sc = rule_scope(rule)
    if sc["direction"] and sc["mode"]:
        narrow = 2          # stream
    elif sc["direction"] or sc["mode"]:
        narrow = 1          # import/export (or mode only)
    else:
        narrow = 0
    if sc["tenant_id"]:
        return 40 + narrow if sc["importer"] else 30 + narrow
    return 20 + narrow if sc["importer"] else 10 + narrow


def ordered(rules, *, tenant_id: str, stream: str, importer: str = "") -> list:
    """The rules that apply, most specific first (then lower priority number first)."""
    hits = [r for r in rules if applies(r, tenant_id=tenant_id, stream=stream, importer=importer)]
    return sorted(hits, key=lambda r: (-specificity(r), getattr(r, "priority", 100) or 100))
