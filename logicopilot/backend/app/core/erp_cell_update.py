"""Correct a job that is already in the ERP: change only the corrected cells (29 Dec 2026).

After Cargora made the job, people go on working on it in the ERP. Loading Cargora's whole Excel into it again
would put all of that back. So an update never uses Cargora's Excel:

  1. a value is corrected in Job Buddy: the job's Excel is built before and after, and the cells that differ
     are the change (save_change). They wait in uploads/job_erp_update/<job id>.json.
  2. the entry script opens the same ERP job by its number and presses "Download Job Data" (a download step
     captured as DOWNLOADED): the job as the ERP holds it NOW, with everything people changed.
  3. its upload step attaches the file named UPLOAD: that download with only those cells changed (apply).

  4. after Save the script presses "Download Job Data" again (captured as PROOF). Only when that file has the
     corrected values, and not one line more or less, is the change called done (missing). The run's own "ok" is not
     enough: a run that met "This Import Job has been locked" also ended as ok (4S test job, 29 Dec 2026).

A script does this when an upload step in it attaches UPLOAD (script_updates_cells). Without one nothing is
offered. A product line is changed only when it is surely the same line in the ERP; if not, nothing is loaded.
A failed update leaves the job what it is: a job in the ERP.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)

UPLOAD = "erp_update"                     # what the script's upload step attaches
DOWNLOADED = "ERP Job Data now"           # what its download step is captured as
PROOF = "ERP Job Data after"              # the same download once more, after Save
SAME_LINE = 0.6                           # so much of a line must still be what Cargora sent


class UpdateRefused(Exception):
    """The change cannot be made safely; the text is for the person."""


# ---------------------------------------------------------------- the script
def script_updates_cells(script) -> bool:
    from app.core.erp_resubmit import _steps

    return script is not None and any(
        s.get("action") == "upload" and str(s.get("value") or "").strip().lower() == UPLOAD for s in _steps(script.steps))


def why_not(db: Session, job) -> str:
    """Why this job cannot be updated in the ERP from Cargora, in words for the person; "" when it can."""
    from app.core.erp_resubmit import erp_job_no, running
    from app.core.erp_script_pick import script_for

    if running(job):
        return "Cargora is working on this job in the ERP now."
    if (job.erp_status or "") != "ok" or not erp_job_no(job):
        return "This job was not entered by Cargora."
    try:
        script = script_for(db, job)
    except Exception:  # noqa: BLE001 - the panel still shows the job
        db.rollback()
        script = None
    return "" if script_updates_cells(script) else "Cargora cannot change this ERP job yet. Correct it in the ERP."


# ---------------------------------------------------------------- the change
def _norm(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second) == (0, 0, 0) else v.isoformat()
    text = " ".join(str(v).split())
    try:
        return repr(round(float(text), 6)) if re.fullmatch(r"-?\d+(\.\d+)?", text) and not re.match(r"-?0\d", text) else text.lower()
    except ValueError:
        return text.lower()


def _table(ws) -> tuple[dict[str, int], list[int]]:
    """({heading: column}, [the rows with data])."""
    heads = {}
    for c in ws[1]:
        if c.value not in (None, ""):
            heads.setdefault(str(c.value).strip(), c.column)
    rows = [r for r in range(2, ws.max_row + 1) if any(ws.cell(r, c).value not in (None, "") for c in heads.values())]
    return heads, rows


def diff(before: Path, after: Path) -> list[dict]:
    """The cells that differ: [{sheet, line (0-based), column, old, new, was: the whole line before}]."""
    import openpyxl

    a, b = openpyxl.load_workbook(before), openpyxl.load_workbook(after)
    out = []
    for name in b.sheetnames:
        if name not in a.sheetnames:
            continue
        (ha, ra), (hb, rb) = _table(a[name]), _table(b[name])
        if len(ra) != len(rb):
            raise UpdateRefused(f"This changes the number of lines in {name}. Correct it in the ERP.")
        for i, (x, y) in enumerate(zip(ra, rb)):
            was = {h: _norm(a[name].cell(x, c).value) for h, c in ha.items()}
            for h, c in hb.items():
                new = b[name].cell(y, c).value
                if h in ha and was[h] != _norm(new):
                    out.append({"sheet": name, "line": i, "column": h, "old": was[h],
                                "new": new.isoformat() if isinstance(new, datetime) else new,
                                "date": isinstance(new, datetime), "was": was})
    return out


def _line_in_erp(ws, heads: dict, rows: list[int], ch: dict, others: set[str]) -> int:
    """The ERP's row of this line. The columns being changed are not compared."""
    if not rows:
        raise UpdateRefused(f"{ch['sheet']} is empty in the ERP. Correct it there.")
    known = {h: v for h, v in ch["was"].items() if v and h in heads and h not in others}
    if len(rows) == 1 and ch["line"] == 0:
        return rows[0]
    if not known:
        raise UpdateRefused(f"Line {ch['line'] + 1} of {ch['sheet']} could not be found in the ERP. Correct it there.")
    score = {r: sum(_norm(ws.cell(r, heads[h]).value) == v for h, v in known.items()) / len(known) for r in rows}
    best = max(score.values())
    same = [r for r in rows if score[r] == best]
    if best >= SAME_LINE:
        if len(same) == 1:
            return same[0]
        # Lines that read the same: the place in the list tells them apart, while no line came or went.
        if ch["line"] < len(rows) and rows[ch["line"]] in same and ch.get("lines") == len(rows):
            return rows[ch["line"]]
    raise UpdateRefused(f"Line {ch['line'] + 1} of {ch['sheet']} is not the same in the ERP any more. Correct it there.")


def apply(erp_file: Path, changes: list[dict], target: Path, typed: list[str] | None = None) -> list[str]:
    """The ERP's own Excel with only `changes` made, saved as `target`. Returns what was changed, in words.

    A cell somebody changed in the ERP is overwritten only by a value the person typed now (`typed`), never by
    one Cargora worked out from it."""
    import openpyxl

    wb = openpyxl.load_workbook(erp_file)
    typed_now = {_norm(t) for t in typed or []}
    done, places = [], []
    for ch in changes:                         # every line is found before the first cell is changed
        if ch["sheet"] not in wb.sheetnames:
            raise UpdateRefused(f"The ERP's Excel has no {ch['sheet']} sheet.")
        ws = wb[ch["sheet"]]
        heads, rows = _table(ws)
        if ch["column"] not in heads:
            raise UpdateRefused(f"The ERP's Excel has no {ch['column']} column.")
        others = {c["column"] for c in changes if c["sheet"] == ch["sheet"]}
        places.append(ws.cell(_line_in_erp(ws, heads, rows, ch, others), heads[ch["column"]]))
    if len({(c.parent.title, c.coordinate) for c in places}) != len(places):
        raise UpdateRefused("Two lines read the same in the ERP. Correct them there.")
    for ch, cell in zip(changes, places):
        now, new = _norm(cell.value), datetime.fromisoformat(ch["new"]) if ch.get("date") else ch["new"]
        if now == _norm(new) or (now != ch["old"] and _norm(new) not in typed_now):
            continue
        cell.value = new
        done.append(f"{ch['column']} (line {ch['line'] + 1}): {now or 'empty'} -> {_norm(new) or 'empty'}")
    target.parent.mkdir(parents=True, exist_ok=True)
    wb.save(target)
    return done


def missing(before: Path | None, after: Path | None, changes: list[dict], typed: list[str] | None = None) -> str:
    """Why the change is not surely in the ERP, from what the run downloaded before and after; "" = it is in."""
    import openpyxl

    if after is None or before is None:
        return "Cargora could not see the change in the ERP. The job may be open there. Close it and try again."
    with tempfile.TemporaryDirectory(prefix="cargora-proof-") as tmp:
        try:
            if apply(after, changes, Path(tmp) / "proof.xlsx", typed):
                return "The ERP did not keep the change. Check the job in the ERP."
        except UpdateRefused:
            return "The ERP did not keep the change. Check the job in the ERP."
    was, now = openpyxl.load_workbook(before), openpyxl.load_workbook(after)
    for name in was.sheetnames:
        a, b = len(_table(was[name])[1]), len(_table(now[name])[1]) if name in now.sheetnames else 0
        if a != b:
            return f"The ERP job had {a} lines in {name} and now has {b}. Check the job in the ERP."
    return ""


# ---------------------------------------------------------------- one job's waiting change
def _file(job_id: str) -> Path:
    return Path(get_settings().uploads_dir) / "job_erp_update" / f"{job_id}.json"


def read(job_id: str) -> dict | None:
    try:
        return json.loads(_file(job_id).read_text())
    except (OSError, ValueError):
        return None


def _write(job_id: str, data: dict) -> None:
    f = _file(job_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, default=str))


def snapshot(db: Session, job) -> Path:
    """The job's Excel as its values stand now, in a folder of its own."""
    from app.api.v1.jobs import _build_job_excel

    return _build_job_excel(db, job, out_dir=Path(tempfile.mkdtemp(prefix="cargora-cells-")), ignore_edited=True)


def save_change(job, before: Path, after: Path, typed: list[str]) -> int:
    """Keep what changed between two snapshots for the next update run. Returns how many cells."""
    new = diff(before, after)
    lines: dict[str, int] = {}
    import openpyxl

    wb = openpyxl.load_workbook(after, read_only=False)
    for ch in new:
        lines.setdefault(ch["sheet"], len(_table(wb[ch["sheet"]])[1]))
        ch["lines"] = lines[ch["sheet"]]
    old = read(job.id) or {}
    waiting = {(c["sheet"], c["line"], c["column"]): c for c in old.get("changes") or []} if old.get("state") != "done" else {}
    for ch in new:                                # corrected twice before it went in: the first "old" stays true
        had = waiting.get((ch["sheet"], ch["line"], ch["column"]))
        waiting[(ch["sheet"], ch["line"], ch["column"])] = {**ch, "old": had["old"]} if had else ch
    keep = old.get("typed") or [] if old.get("state") != "done" else []
    _write(job.id, {"state": "waiting", "changes": list(waiting.values()), "typed": [*keep, *typed],
                    "at": datetime.now(timezone.utc).isoformat()})
    return len(waiting)


def _downloaded(folder: Path, name: str) -> Path | None:
    return next(iter(sorted(Path(folder).glob(re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".xls*"))), None)


class _UpdateFile(os.PathLike):
    """The file of the upload step: made when the step asks for it, from what the run downloaded just before."""

    def __init__(self, job_id: str, folder: Path):
        self.job_id, self.folder = job_id, Path(folder)

    def __str__(self) -> str:
        return str(self.folder / "erp_update.xlsx")

    def __fspath__(self) -> str:
        source = _downloaded(self.folder, DOWNLOADED)
        target = Path(str(self))
        if source is None:
            return str(target)                    # not downloaded: no file, so the step stops the run
        data = read(self.job_id) or {}
        try:
            if not data.get("changes"):
                raise UpdateRefused("There is nothing to change.")
            data["done"] = apply(source, data["changes"], target, data.get("typed"))
        except UpdateRefused as exc:
            _write(self.job_id, {**data, "error": str(exc)})
            raise RuntimeError(str(exc)) from exc
        _write(self.job_id, data)
        return str(target)


def uploads(job, folder: Path) -> dict:
    """For the entry run's upload map. The last run's files go first, so they can never be loaded again."""
    for old in (_downloaded(folder, DOWNLOADED), _downloaded(folder, PROOF), Path(folder) / "erp_update.xlsx"):
        if old is not None:
            old.unlink(missing_ok=True)
    data = read(job.id)
    if data and data.get("state") == "sending":
        _write(job.id, {**data, "folder": str(folder)})
    return {UPLOAD: _UpdateFile(job.id, folder)}


def start(db: Session, job, user) -> None:
    """Send the waiting change into the job's own ERP job."""
    from app.api.v1.jobs import _kick_off_real_erp_submission
    from app.core.erp_resubmit import erp_job_no, mark
    from app.models.job import JobEvent

    data = {k: v for k, v in (read(job.id) or {}).items() if k not in ("error", "done")}
    _write(job.id, {**data, "state": "sending", "status": job.status, "captured": job.erp_captured})
    mark(job)
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                    note=f"{user.full_name or user.email} sent {len(data.get('changes') or [])} corrected values "
                         f"into ERP job {erp_job_no(job)} from Job Buddy"))
    db.commit()
    _kick_off_real_erp_submission(db, job)


def finish(db: Session, job_id: str) -> None:
    """After an update run, whatever its outcome: the job is still a job in the ERP."""
    from app.models.job import Job, JobEvent

    data = read(job_id)
    if not data or data.get("state") != "sending":
        return
    job = db.get(Job, job_id)
    if job is None or (job.gk2_status or "") in ("preparing_erp", "entering_erp"):
        return
    db.refresh(job)
    unproven = ""
    if job.erp_status == "ok" and job.gk2_status == "submitted":
        got = Path(data["folder"]) if data.get("folder") else None
        unproven = data.get("error") or missing(got and _downloaded(got, DOWNLOADED), got and _downloaded(got, PROOF),
                                                data.get("changes") or [], data.get("typed"))
    if job.erp_status == "ok" and job.gk2_status == "submitted" and not unproven:
        _write(job_id, {"state": "done", "done": data.get("done") or [], "at": datetime.now(timezone.utc).isoformat()})
        return
    why = data.get("error") or unproven or " ".join(str(job.erp_reason or "The ERP did not take the change.").split())[:300]
    _write(job_id, {**{k: v for k, v in data.items() if k != "captured"}, "state": "failed", "error": why})
    job.status, job.gk2_status, job.erp_status = data.get("status") or "extracted", "submitted", "ok"
    job.erp_captured = data.get("captured") or job.erp_captured         # the job number must never be lost
    job.erp_reason = job.erp_help = job.erp_failed_at = None
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status=job.status, stage=None,
                    note=f"The correction did not go into the ERP job: {why}"))
    db.commit()
    logger.warning("job %s: update of its ERP job failed - %s", job.reference, why)
