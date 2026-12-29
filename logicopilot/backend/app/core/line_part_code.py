"""Which of a line's two printed part numbers is the customer's own - for the Combined Description.

An invoice often prints two numbers for one product: the customer's and the supplier's. They are read into
two fields - the one the CTH lookup is keyed on ("Customer Part code" on Air Import) and item_material_code -
and now and then the wrong way round, or the customer's number lands in item_material_code alone. The CTH
lookup already copes (it tries both), the Combined Description did not: a format that names only the
customer's field then printed the supplier's number, or none at all.

    MAA/AI/39264 (24 Dec 2026)  "Material No. CIS1-29-101933-01 / 1708142008" - customer field empty, the
                                description went to the ERP without a part number
                                next invoice: 1712241257 sent, 4S put CIS1-29-102889-01 in by hand

The customer's own part list (Product Master / CTH Master, cth_master_pick.sources) says which is which, so
nothing is guessed. The material code takes the place of the customer's field on a line only when ALL hold:
  * the material code IS in the part list, letter for letter;
  * the customer's field is empty, or its value is not in the list - nor a variant ("6131.02") of one that is;
  * the customer's value is not the same number written out more fully (CIS1-17-17817-02 / 17-17817-02);
  * nobody typed the customer's field by hand;
  * the line is not returnable packaging - there the "customer" number is the crate's marking, on purpose.
Replayed on production, 1 - 28 Dec 2026 (514 jobs, 3,384 lines whose format names only that field): 156
lines in 29 jobs change. 4S had rewritten 23 of them in the ERP by hand - 21 to exactly this number, 2 to a
third number, none back to the one that was sent. No crate line changes.

Only the description's own text changes. Both fields stay on the job as they were read.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from app.core import material_master as mm

logger = logging.getLogger(__name__)

MATERIAL_LABEL = "item_material_code"


def _flat(code: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


class PartList:
    """The part codes of a template's Product Master and CTH Master workbook."""

    def __init__(self, sources):
        self._lists = [i for i in (sources.master, sources.workbook) if i is not None]

    def has(self, code: str | None) -> bool:
        key = mm._norm(code or "")
        return bool(key) and any(key in i.by_part for i in self._lists)

    def has_family(self, code: str | None) -> bool:
        """The code itself, or another variant of the same part (the code before ".xx")."""
        key = mm._norm(code or "")
        return bool(key) and (self.has(code)
                              or any((mm._stem(key) or key) in i.by_stem for i in self._lists))


def is_customers_own(code: str, material: str, parts: PartList) -> bool:
    """True when `material`, not `code`, is the customer's own number for the line (see module doc)."""
    if not _flat(material) or _flat(material) in _flat(code) or not parts.has(material):
        return False
    return not _flat(code) or not parts.has_family(code)


def settle(db: Session, job, label: str, codes: dict, read, wait: bool) -> dict:
    """`codes` ({line: customer part code}) with the customer's own number on every line that carried it
    in the material field. The same dict when there is nothing to change; never raises."""
    try:
        return _settle(db, job, label, codes, read, wait)
    except Exception:  # noqa: BLE001 - the description is then built from the field as it was read
        logger.exception("job %s: part code check failed", job.reference)
        return codes


def _settle(db: Session, job, label: str, codes: dict, read, wait: bool) -> dict:
    from app.core import cth_master_pick, returnable_defaults
    from app.models.job import JobFieldValue

    materials = read(MATERIAL_LABEL)
    doubtful = {k: m for k, m in materials.items() if _flat(m) and _flat(m) not in _flat(codes.get(k, ""))}
    if not doubtful:
        return codes
    parts = PartList(cth_master_pick.sources(db, job.tenant_id, job.group_id, wait=wait))
    swaps = {k: m for k, m in doubtful.items() if is_customers_own(codes.get(k, ""), m, parts)}
    if not swaps:
        return codes
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == label,
                                             JobFieldValue.row_index.isnot(None),
                                             JobFieldValue.corrected_value.isnot(None)).all():
        swaps.pop(((fv.set_index or 1), fv.row_index), None)
    rules = returnable_defaults.load_rules(db, job.group_id)
    shown = {name: read(name) for name in {"product_description", *(r.label_name for r in rules if r.label_name)}}
    for key in list(swaps):
        if returnable_defaults.is_crate_line({n: v.get(key, "") for n, v in shown.items()}, rules):
            del swaps[key]
    if not swaps:
        return codes
    logger.info("job %s: %s taken from %s on %d line(s) - it is the number in the part list: %s", job.reference,
                label, MATERIAL_LABEL, len(swaps), [(k, codes.get(k, ""), m) for k, m in list(swaps.items())[:5]])
    return {**codes, **{k: m.strip() for k, m in swaps.items()}}
