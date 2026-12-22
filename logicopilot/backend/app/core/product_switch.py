"""Product Master switch on a job's CTH lookup (phase 8, step 3: Shadow).

A Shipment Type's ProductMasterSwitch decides where a job's plain CTH lookup reads from:
    off     the template's CTH dump, exactly as always
    shadow  the dump, exactly as always - AND the Product Master is asked the same question for every
            line, and both answers are kept in product_shadow_lines. Nothing on the job changes.
    on      (not settable yet)

"Plain CTH lookup" = a per-row lookup field with no custom dump columns (lookup_match_columns /
lookup_return_column empty) and not skip_material_master - 4S / 5WAY "CTH" and "Dump CTH Number".
A column lookup (5WAY BCD / IGST Sr No) is never touched.

The Product Master is asked as the template would ask it once On: only the products that template may
use (product_lookup.for_template), no importer - the same index shape the dump lookup builds, matched
by the same code (material_master.lookup_cth / part_candidates). Shadow can never fail a job: every
error is logged and the line is simply not recorded.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core import material_master as mm
from app.models.product_master import MODE_SHADOW, ProductShadowLine

logger = logging.getLogger(__name__)


def plain_cth_field(cf) -> bool:
    return (not getattr(cf, "skip_material_master", False)
            and not (getattr(cf, "lookup_match_columns", None) or [])
            and not (getattr(cf, "lookup_return_column", None) or "").strip())


class Shadow:
    """Collects one field's lines during a lookup pass, then writes them (replacing the job's earlier
    rows for the same lines). Create with Shadow.start(); None when the template is not in Shadow."""

    def __init__(self, db: Session, job, cf, master: dict):
        self.db, self.job, self.cf, self.master = db, job, cf, master
        self.lines: dict[str, dict] = {}

    @classmethod
    def start(cls, db: Session, job, cf) -> "Shadow | None":
        try:
            if not plain_cth_field(cf):
                return None
            from app.core import product_master as pm
            from app.core import product_lookup as pl

            if pm.mode_for(db, job.tenant_id, job.group_id) != MODE_SHADOW:
                return None
            return cls(db, job, cf, pl._index(db, job.tenant_id, "", job.group_id).master)
        except Exception:  # noqa: BLE001 - shadow never fails a job
            logger.exception("product shadow: could not start for job %s", getattr(job, "id", "?"))
            return None

    def note(self, key, material: str, description: str, dump_master: dict, dump_cth: str) -> None:
        """One line: dump_cth is what the job's own dump lookup (lookup_cth) just gave."""
        try:
            master_cth = mm.lookup_cth(material, self.master, description=description) if self.master else ""
            if dump_cth and master_cth:
                outcome = "same" if dump_cth == master_cth else "different"
            elif dump_cth or master_cth:
                outcome = "dump_only" if dump_cth else "master_only"
            else:
                # Neither answered: the job goes on to Previous entry / the AI pick among a part's rows.
                # The AI is handed the part's rows, so those must match too.
                same_rows = (sorted(map(tuple, mm.part_candidates(material, dump_master) or []))
                             == sorted(map(tuple, mm.part_candidates(material, self.master) or [])))
                outcome = "neither" if same_rows else "candidates_differ"
            self.lines[str(key)] = {"part": (material or "")[:255], "description": description or "",
                                    "dump_cth": (dump_cth or "")[:20], "master_cth": (master_cth or "")[:20],
                                    "outcome": outcome}
        except Exception:  # noqa: BLE001
            logger.exception("product shadow: line %s of job %s", key, getattr(self.job, "id", "?"))

    def finish(self) -> None:
        """Write the collected lines. Uses a SAVEPOINT so a problem here never rolls back the job's work."""
        if not self.lines:
            return
        try:
            with self.db.begin_nested():
                label = (self.cf.label_name or "")[:150]
                (self.db.query(ProductShadowLine)
                 .filter(ProductShadowLine.job_id == self.job.id, ProductShadowLine.field_label == label,
                         ProductShadowLine.line_key.in_(list(self.lines)))
                 .delete(synchronize_session=False))
                for key, v in self.lines.items():
                    self.db.add(ProductShadowLine(
                        tenant_id=self.job.tenant_id, group_id=self.job.group_id, job_id=self.job.id,
                        job_reference=(getattr(self.job, "reference", "") or "")[:40], field_label=label,
                        line_key=key[:40], **v))
            differ = sum(1 for v in self.lines.values() if v["outcome"] not in ("same", "neither"))
            if differ:
                logger.info("product shadow: job %s %r - %d of %d lines differ", getattr(self.job, "reference", ""),
                            self.cf.label_name, differ, len(self.lines))
        except Exception:  # noqa: BLE001
            logger.exception("product shadow: could not save job %s", getattr(self.job, "id", "?"))
        finally:
            self.lines = {}
