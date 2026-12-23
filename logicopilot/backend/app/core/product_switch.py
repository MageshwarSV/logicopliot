"""Product Master switch on a job's CTH lookup (phase 8, step 3: Shadow).

A Shipment Type's ProductMasterSwitch decides where a job's plain CTH lookup reads from:
    off     the template's CTH dump, exactly as always
    shadow  the dump, exactly as always - AND the Product Master is asked the same question for every
            line, and both answers are kept in product_shadow_lines. Nothing on the job changes.
    on      the Product Master answers first; the dump answers only a line whose part (and description)
            the Product Master does not know at all. Every line is still recorded, as in Shadow, so the
            Shadow results keep showing where the two lists disagree.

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
from app.models.product_master import MODE_ON, MODE_SHADOW, ProductShadowLine

logger = logging.getLogger(__name__)


def plain_cth_field(cf) -> bool:
    return (not getattr(cf, "skip_material_master", False)
            and not (getattr(cf, "lookup_match_columns", None) or [])
            and not (getattr(cf, "lookup_return_column", None) or "").strip())


class Shadow:
    """Collects one field's lines during a lookup pass, then writes them (replacing the job's earlier
    rows for the same lines). Create with Shadow.start(); None when the template is Off.

    In On mode it also gives the answer the job uses: note() returns it, answer() and candidates() read
    the Product Master first. In Shadow they return the dump's own answer, so the job is unchanged."""

    def __init__(self, db: Session, job, cf, master: dict, mode: str = MODE_SHADOW):
        self.db, self.job, self.cf, self.master, self.mode = db, job, cf, master, mode
        self.lines: dict[str, dict] = {}

    @property
    def on(self) -> bool:
        return self.mode == MODE_ON

    def _knows(self, material: str, description: str) -> bool:
        """Does the Product Master hold this part (one CTH or several) or this exact description?"""
        if not self.master:
            return False
        pkey, dkey = mm._norm(material), mm._norm(description)
        return bool((pkey and (pkey in self.master or (mm.PART_ROWS_PREFIX + pkey) in self.master))
                    or (dkey and dkey in self.master))

    def _pm_cth(self, material: str, description: str) -> str:
        return mm.lookup_cth(material, self.master, description=description) if self.master else ""

    def answer(self, material: str, description: str, dump_master: dict, dump_cth: str | None = None) -> str:
        """The CTH the job uses for this line. Shadow: the dump's. On: the Product Master's; the dump's only
        when the Product Master does not know the part or description at all (a part it knows with several
        CTHs and no match stays "", so the AI picks among the Product Master's rows)."""
        if dump_cth is None:
            dump_cth = mm.lookup_cth(material, dump_master, description=description)
        if not self.on:
            return dump_cth
        try:
            pm_cth = self._pm_cth(material, description)
            if pm_cth or self._knows(material, description):
                return pm_cth
        except Exception:  # noqa: BLE001 - never fails a job: the dump answers
            logger.exception("product master on: line of job %s", getattr(self.job, "id", "?"))
        return dump_cth

    def candidates(self, material: str, dump_master: dict) -> list[tuple[str, str]]:
        """A part's rows for the AI pick: the Product Master's in On (when it knows the part), else the dump's."""
        if self.on and material:
            try:
                rows = mm.part_candidates(material, self.master)
                if rows or self._knows(material, ""):
                    return rows
            except Exception:  # noqa: BLE001
                logger.exception("product master on: candidates for job %s", getattr(self.job, "id", "?"))
        return mm.part_candidates(material, dump_master)

    @classmethod
    def start(cls, db: Session, job, cf) -> "Shadow | None":
        try:
            if not plain_cth_field(cf):
                return None
            from app.core import product_master as pm
            from app.core import product_lookup as pl

            mode = pm.mode_for(db, job.tenant_id, job.group_id)
            if mode not in (MODE_SHADOW, MODE_ON):
                return None
            return cls(db, job, cf, pl._index(db, job.tenant_id, "", job.group_id).master, mode)
        except Exception:  # noqa: BLE001 - shadow never fails a job
            logger.exception("product shadow: could not start for job %s", getattr(job, "id", "?"))
            return None

    def note(self, key, material: str, description: str, dump_master: dict, dump_cth: str) -> str:
        """One line: dump_cth is what the dump lookup (lookup_cth) gave. Records both answers and returns
        the one the job uses (answer())."""
        use = self.answer(material, description, dump_master, dump_cth)
        try:
            master_cth = self._pm_cth(material, description)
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
        return use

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
