"""Self-learning ERP loop - shared pieces (phase 1, 2026-12-03).

The loop (later phases) compares what Cargora SENT to the ERP with what the ERP FINALLY held
for the same job, stores the differences as corrections, and suggests skills from them.
Phase 1 is only the foundation: tables (app/models/erp_learning.py), the connector interface
(app/core/erp_connectors), the learning map (app/core/erp_learning_map.py), the settings below
the retention cleanup, the SENT vs FINAL difference and its sorting into business or format.
Nothing here is called by the job flow or the ERP robot.

On / off: Skill Studio > Learn & apply (system_settings.erp_learning_on, off by default).
Settings (.env): ERP_LEARNING_WAIT_DAYS ('{"Air Import": 2}'), ERP_LEARNING_RETENTION_DAYS (183),
ERP_LEARNING_HOURS ("20-8"), ERP_LEARNING_BATCH (5).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.erp_learning import ErpCorrection, ErpJobSnapshot, ErpLearningRun, ErpValueMap

logger = logging.getLogger(__name__)


def learning_enabled(db: Session) -> bool:
    """The switch in Skill Studio > Learn & apply (system_settings.erp_learning_on). Off by default."""
    from app.models.system_setting import SystemSetting

    row = db.query(SystemSetting.erp_learning_on).first()
    return bool(row and row[0])


def _env_wait_days() -> dict[str, int]:
    """{stream: days} from ERP_LEARNING_WAIT_DAYS - a broken setting means no stream, never a crash."""
    try:
        raw = json.loads(get_settings().erp_learning_wait_days or "{}")
        return {str(k): int(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        logger.warning("ERP_LEARNING_WAIT_DAYS is not valid JSON - no stream will be learned")
        return {}


DEFAULT_WINDOWS = 3          # browser windows per ERP login (L3)
MAX_WINDOWS = 4              # learning windows on the ERP server at most (each ~300-400 MB)
# The ERP job register's robot reads at these India times (4S, 8 Dec 2026): 06:00 yesterday in full,
# 13:30 today so far, 20:00 today again
REGISTER_TIMES = ("06:00", "13:30", "20:00")
# The first read of the day reads Pending Jobs for this many days back, every day (a job made days ago
# that gets its BE today is not missed); "no reading twice" applies only to days older than this.
REGISTER_REREAD_DAYS = 7
# ... and the older days, this far back, that still have a job without its BE / Shipping Bill number (30 Dec 2026:
# a Shipping Bill filed 11 days after its job was made was never read, so its LEO copy found no job)
REGISTER_NUMBER_DAYS = 21


def clean_times(raw) -> list[str]:
    """ "HH:MM" times, each kept once, in order; anything else is left out."""
    out = set()
    for t in raw or []:
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(t))
        if m and int(m[1]) < 24 and int(m[2]) < 60:
            out.add(f"{int(m[1]):02d}:{int(m[2]):02d}")
    return sorted(out)
DAYTIME_WINDOWS = 2          # a Run now outside the learning hours uses at most this many
# L4 (2026-12-04): per customer - learn every night, once a week on its own night, or not at all
CADENCES = ("daily", "weekly", "off")
DEFAULT_WEEKDAY = 6          # Sunday (Monday = 0): the night that starts on Sunday evening
LOOKBACK_MIN = 14            # "since the last run": at least this many days back ...
LOOKBACK_MAX = 45            # ... and never more (a long break does not flood the next run)


def schedule(db: Session | None = None) -> dict:
    """The learning run's schedule: what was saved in Skill Studio > Switches
    (system_settings.erp_learning_schedule) over the .env defaults. Hours are India time;
    from_hour > to_hour runs across midnight (20 -> 8). streams: {stream: days after sending}."""
    st = get_settings()
    try:
        a, b = (int(x) for x in (st.erp_learning_hours or "20-8").split("-"))
    except ValueError:
        a, b = 20, 8
    out = {"from_hour": a, "to_hour": b, "every_minutes": int(st.erp_learning_every_minutes or 60),
           "batch": int(st.erp_learning_batch or 5), "streams": _env_wait_days(), "branches": [],
           # {stream: [branch codes]} - a shipment type's own branches; a stream left out uses
           # "branches" above (the one list for all, as saved before 2026-12-05). [] = every branch.
           "stream_branches": {},
           "sent_from": "", "sent_to": "", "saved": False,
           # L3: browser windows on the one ERP login (configurable, default 3), and whether a
           # person may press Run now outside the learning hours (on while developing; later off,
           # so learning runs only at night and early morning).
           "windows": DEFAULT_WINDOWS, "daytime_run_now": True,
           # L4: {tenant_id: {"cadence": daily|weekly|off, "weekday": 0-6}}; never saved = every
           # customer daily (as before L4); once saved, a customer left out is off.
           "customers": {}, "customers_saved": False,
           # L5: may the run borrow other people's ERP logins (ERP_LEARNING_LANES) in their quiet hours
           "borrowed_lanes": False,
           # Step 2 (6 Dec 2026): a night run works through every due job (up to NIGHT_MAX) in one
           # run - a login per lane per shipment type (LOGIN_MAX_JOBS at most) - instead of "Jobs per
           # run" every few minutes, each with its own login. Off = the old batches.
           "continuous": True,
           # Step 4: the branch logins kept on for ERP submissions may download too, from their saved
           # session, only while no submission uses them (off by default); branch_codes: branch name ->
           # job-number code, added to erp_learning_queue.BRANCH_CODES
           "branch_lanes": False, "branch_codes": {},
           # the ERP job register's robot (app/core/erp_register_pull.py): off by default; the
           # customers it reads, at these India-time times (the first one reads yesterday + 7 days,
           # the later ones today so far); register_hours is the old whole-hour form, kept readable
           "register_on": False, "register_times": list(REGISTER_TIMES), "register_hours": [6, 13],
           "register_tenants": [], "register_reread_days": REGISTER_REREAD_DAYS,
           "register_number_days": REGISTER_NUMBER_DAYS,
           # older days with a job still open, read again each morning - this many, in turn (0 = none):
           # the managers' phone app counts open jobs of every month (app/core/manager_desk.py)
           "register_open_days": 0,
           # OOC quotation read robot (app/core/ooc_quotation_read.py): the customers it reads for - off
           # (empty) by default; every_hours = its daytime runs (also after each register read and at once
           # when an OOC copy waits); day = India-time hours it counts as daytime (small batches then).
           "quotation_tenants": [], "quotation_every_hours": 2, "quotation_day": [8, 20]}
    if db is None:
        return out
    from app.models.system_setting import SystemSetting

    row = db.query(SystemSetting.erp_learning_schedule).first()
    saved = row[0] if row else None
    if not isinstance(saved, dict):
        return out
    try:
        for k, lo, hi in (("from_hour", 0, 23), ("to_hour", 0, 23), ("every_minutes", 15, 720), ("batch", 1, 20)):
            if k in saved:
                out[k] = min(max(int(saved[k]), lo), hi)
        if isinstance(saved.get("streams"), dict):
            out["streams"] = {str(k): min(max(int(v), 0), 30) for k, v in saved["streams"].items()}
        for k in ("sent_from", "sent_to"):
            if saved.get(k):
                out[k] = date.fromisoformat(str(saved[k])[:10]).isoformat()
        if "windows" in saved:
            out["windows"] = min(max(int(saved["windows"]), 1), MAX_WINDOWS)
        if "daytime_run_now" in saved:
            out["daytime_run_now"] = bool(saved["daytime_run_now"])
        if "borrowed_lanes" in saved:
            out["borrowed_lanes"] = bool(saved["borrowed_lanes"])
        if "continuous" in saved:
            out["continuous"] = bool(saved["continuous"])
        if "branch_lanes" in saved:
            out["branch_lanes"] = bool(saved["branch_lanes"])
        if "register_on" in saved:
            out["register_on"] = bool(saved["register_on"])
        if isinstance(saved.get("register_hours"), list):
            out["register_hours"] = sorted({min(max(int(h), 0), 23) for h in saved["register_hours"]}) or [6, 13]
        if isinstance(saved.get("register_times"), list):
            out["register_times"] = clean_times(saved["register_times"]) or list(REGISTER_TIMES)
        if isinstance(saved.get("register_tenants"), list):
            out["register_tenants"] = [str(t) for t in saved["register_tenants"]]
        if "register_reread_days" in saved:
            out["register_reread_days"] = min(max(int(saved["register_reread_days"]), 1), 60)
        if "register_number_days" in saved:              # 0 = only the re-read days
            out["register_number_days"] = min(max(int(saved["register_number_days"]), 0), 60)
        if "register_open_days" in saved:
            out["register_open_days"] = min(max(int(saved["register_open_days"]), 0), 30)
        if isinstance(saved.get("quotation_tenants"), list):
            out["quotation_tenants"] = [str(t) for t in saved["quotation_tenants"]]
        if "quotation_every_hours" in saved:
            out["quotation_every_hours"] = min(max(int(saved["quotation_every_hours"]), 1), 12)
        if isinstance(saved.get("branch_codes"), dict):
            out["branch_codes"] = {str(k): str(v) for k, v in saved["branch_codes"].items()}
        if isinstance(saved.get("customers"), dict):
            out["customers_saved"] = True
            for tid, c in saved["customers"].items():
                c = c if isinstance(c, dict) else {}
                cad = str(c.get("cadence") or "off")
                out["customers"][str(tid)] = {"cadence": cad if cad in CADENCES else "off",
                                              "weekday": min(max(int(c.get("weekday", DEFAULT_WEEKDAY)), 0), 6)}
        if isinstance(saved.get("branches"), list):
            out["branches"] = sorted({str(b).strip().upper() for b in saved["branches"] if str(b).strip()})
        if isinstance(saved.get("stream_branches"), dict):
            out["stream_branches"] = {str(k): sorted({str(b).strip().upper() for b in (v or []) if str(b).strip()})
                                      for k, v in saved["stream_branches"].items() if isinstance(v, list)}
        out["saved"] = True
    except (TypeError, ValueError):
        logger.warning("erp_learning_schedule is not valid - using the .env defaults")
    return out


def branches_for(sch: dict, stream: str) -> set[str]:
    """The branch codes learned for one shipment type: its own list, else the shared one (empty = every branch)."""
    own = (sch.get("stream_branches") or {}).get(stream)
    return set(own if own is not None else sch.get("branches") or [])


def erp_module(stream: str) -> str:
    """The Live IMPEX module whose job list holds this shipment type's jobs."""
    return "Customs - EXP" if stream.lower().endswith("export") else "Customs - IMP"


def sent_window(sch: dict, now: datetime, lookback_days: int = 14) -> tuple[datetime, datetime | None]:
    """(earliest, latest) sending time of the jobs to learn: the schedule's "jobs sent from / to"
    dates (India time, whole days), else the last lookback_days."""
    from zoneinfo import ZoneInfo

    ist = ZoneInfo("Asia/Kolkata")
    lo = (datetime.combine(date.fromisoformat(sch["sent_from"]), datetime.min.time(), ist) if sch.get("sent_from")
          else now - timedelta(days=lookback_days))
    hi = (datetime.combine(date.fromisoformat(sch["sent_to"]) + timedelta(days=1), datetime.min.time(), ist)
          if sch.get("sent_to") else None)
    return lo, hi


def hours_text(sch: dict) -> str:
    return f"{sch['from_hour']}-{sch['to_hour']}"


def customer_plan(db: Session, sch: dict | None = None) -> dict[str, dict]:
    """Every active customer -> {"name", "cadence", "weekday"} (L4). Until customers are saved in
    the schedule, every customer is daily - learning works as it did before L4."""
    from app.models.tenant import Tenant

    sch = sch or schedule(db)
    out = {}
    for t in db.query(Tenant).filter(Tenant.is_active.is_(True)).order_by(Tenant.name).all():
        c = sch["customers"].get(t.id) if sch["customers_saved"] else {"cadence": "daily", "weekday": DEFAULT_WEEKDAY}
        c = c or {"cadence": "off", "weekday": DEFAULT_WEEKDAY}
        out[t.id] = {"name": t.name, **c}
    return out


def night_of(now: datetime, sch: dict) -> date:
    """The evening a learning night belongs to (India time): with hours 20 -> 8, Monday 03:00 is
    still Sunday's night - so a "Sunday" customer learns from Sunday 20:00 to Monday 08:00."""
    from zoneinfo import ZoneInfo

    local = now.astimezone(ZoneInfo("Asia/Kolkata"))
    if sch["from_hour"] > sch["to_hour"] and local.hour < sch["to_hour"]:
        return local.date() - timedelta(days=1)
    return local.date()


def due_customers(db: Session, now: datetime | None = None, *, manual: bool = False) -> list[str]:
    """The customers to learn for now: a manual run (Run now) = every customer not off; a night run =
    the daily ones, and the weekly ones whose night it is."""
    now = now or datetime.now(timezone.utc)
    sch = schedule(db)
    plan = customer_plan(db, sch)
    if manual:
        return [t for t, c in plan.items() if c["cadence"] != "off"]
    wd = night_of(now, sch).weekday()
    return [t for t, c in plan.items() if c["cadence"] == "daily" or (c["cadence"] == "weekly" and c["weekday"] == wd)]


def since_last_run_days(db: Session, tenant_id: str, now: datetime | None = None) -> int:
    """"Since the last run": back to this customer's newest FINAL data, plus the longest wait and two
    days; at least LOOKBACK_MIN, at most LOOKBACK_MAX (the first run: LOOKBACK_MIN)."""
    from sqlalchemy import func

    now = now or datetime.now(timezone.utc)
    newest = (db.query(func.max(ErpJobSnapshot.created_at))
              .filter(ErpJobSnapshot.tenant_id == tenant_id, ErpJobSnapshot.kind == "final").scalar())
    if newest is None:
        return LOOKBACK_MIN
    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=timezone.utc)
    days = (now - newest).days + max(wait_days(db).values() or [0]) + 2
    return min(max(days, LOOKBACK_MIN), LOOKBACK_MAX)


def wait_days(db: Session | None = None) -> dict[str, int]:
    """{stream: days after sending} - the streams that are learned."""
    return dict(schedule(db)["streams"])


def final_after(stream: str, submitted_at: datetime | None, db: Session | None = None) -> datetime | None:
    """When a job sent at submitted_at counts as final for its stream (None = not learned)."""
    days = wait_days(db).get(stream)
    if days is None or submitted_at is None:
        return None
    if submitted_at.tzinfo is None:
        submitted_at = submitted_at.replace(tzinfo=timezone.utc)
    return submitted_at + timedelta(days=days)


def cleanup(db: Session, *, now: datetime | None = None, dry_run: bool = False) -> dict:
    """Delete snapshots, corrections and runs older than the retention, the snapshot files, and any
    other file under uploads/erp_learning older than the retention (trial pulls, screenshots).
    Only files under the uploads folder are deleted. Returns counts."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=get_settings().erp_learning_retention_days)
    uploads = Path(get_settings().uploads_dir).resolve()
    snaps = db.query(ErpJobSnapshot).filter(ErpJobSnapshot.created_at < cutoff).all()
    corr_q = db.query(ErpCorrection).filter(ErpCorrection.created_at < cutoff)
    runs_q = db.query(ErpLearningRun).filter(ErpLearningRun.created_at < cutoff)
    out = {"cutoff": cutoff.isoformat(), "snapshots": len(snaps), "corrections": corr_q.count(),
           "runs": runs_q.count(), "files": 0, "dry_run": dry_run}
    files = []
    for s in snaps:
        if s.file_path:
            p = Path(s.file_path).resolve()
            if p.is_file() and uploads in p.parents:
                files.append(p)
    out["files"] = len(files)
    # files of the loop with no row (trial pulls, screenshots, a workbook whose reading failed)
    root = uploads / "erp_learning"
    keep = {str(p) for p in files}
    loose = [p for p in root.rglob("*") if p.is_file() and str(p.resolve()) not in keep
             and datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) < cutoff] if root.is_dir() else []
    out["loose_files"] = len(loose)
    if dry_run:
        return out
    files += loose
    for s in snaps:
        db.delete(s)
    corr_q.delete(synchronize_session=False)
    runs_q.delete(synchronize_session=False)
    db.commit()
    for p in files:
        try:
            p.unlink()
        except OSError:
            logger.warning("could not delete %s", p)
    return out


def diff_fields(sent: dict, final: dict) -> list[dict]:
    """Every field that differs between two snapshots' fields ({"job": {}, "lines": {sheet: [..]}}).
    Lines are paired by their "#row" serial, else by position. Serial columns are not compared.
    ERP-only columns (no template field) come out with job_field "SHEET|Header".
    -> [{"job_field", "sheet", "line_key", "sent", "final", "kind": changed|added|removed}]"""
    out: list[dict] = []

    def _cmp(a: dict, b: dict, sheet: str, line_key: str) -> None:
        for field in sorted(set(a) | set(b)):
            if field.startswith("#"):
                continue
            sv, fv = str(a.get(field) or "").strip(), str(b.get(field) or "").strip()
            if sv == fv:
                continue
            kind = "added" if not sv else "removed" if not fv else "changed"
            out.append({"job_field": field, "sheet": sheet, "line_key": line_key, "sent": sv,
                        "final": fv, "kind": kind})

    _cmp((sent or {}).get("job") or {}, (final or {}).get("job") or {}, "", "")
    # Columns no template field feeds: compared by "SHEET|Header", rows by position.
    s_extra, f_extra = (sent or {}).get("erp_only") or {}, (final or {}).get("erp_only") or {}
    for sheet in sorted(set(s_extra) | set(f_extra)):
        a_rows, b_rows = s_extra.get(sheet) or [], f_extra.get(sheet) or []
        for i in range(max(len(a_rows), len(b_rows))):
            a = {f"{sheet}|{h}": v for h, v in (a_rows[i] if i < len(a_rows) else {}).items()}
            b = {f"{sheet}|{h}": v for h, v in (b_rows[i] if i < len(b_rows) else {}).items()}
            _cmp(a, b, sheet, f"{sheet}#{i + 1}" if max(len(a_rows), len(b_rows)) > 1 else "")
    s_lines, f_lines = (sent or {}).get("lines") or {}, (final or {}).get("lines") or {}
    for sheet in sorted(set(s_lines) | set(f_lines)):
        def _keyed(rows: list) -> dict:
            return {str(r.get("#row") or i + 1): r for i, r in enumerate(rows or [])}
        a, b = _keyed(s_lines.get(sheet)), _keyed(f_lines.get(sheet))
        for key in sorted(set(a) | set(b), key=lambda k: (len(k), k)):
            _cmp(a.get(key) or {}, b.get(key) or {}, sheet, f"{sheet}#{key}")
    return out


def _num(v: str) -> float | None:
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


def _same_text(a: str, b: str) -> bool:
    """Same meaning written differently. Numbers compare as numbers (12 = 12.00 = 12.0, 1,200 =
    1200, but 12.5 is not 125); other text ignores case, spaces and punctuation."""
    na, nb = _num(a), _num(b)
    if na is not None or nb is not None:
        return na is not None and nb is not None and na == nb
    norm = lambda v: re.sub(r"[\s.,\-/_]+", "", v).casefold()  # noqa: E731
    return norm(a) == norm(b)


_CODE = re.compile(r"^[A-Z0-9]{1,5}$")


def maybe_format(sv: str, fv: str) -> bool:
    """Could the final be the sent value in the ERP's own words, though the code cannot be sure?
    One holds the other ("3" -> "3 (3)", "BLR" -> "INBLR4"), or a short code stands against a word
    ("NOS" -> "NUMBERS", "KGS" -> "KILOGRAMS"). A person decides (the "Not sure" pile)."""
    norm = lambda v: re.sub(r"[\s.,\-/_()]+", "", v or "").casefold()  # noqa: E731
    a, b = norm(sv), norm(fv)
    if not a or not b or a == b:
        return False
    if _num(sv or "x") is not None and _num(fv or "x") is not None:
        return False                                   # two different numbers: a real change
    short, long_ = sorted((a, b), key=len)
    if short in long_:
        return True
    s, f = (sv or "").strip(), (fv or "").strip()
    code, word = (s, f) if _CODE.match(s) else (f, s) if _CODE.match(f) else ("", "")
    return bool(code) and len(re.sub(r"[^A-Za-z]", "", word)) >= 4 and word[:1].upper() == code[:1].upper()


def sort_difference(db: Session, diff: dict, *, erp_name: str, tenant_id: str,
                    standard_field: str = "") -> str:
    """"format" when the final is the sent value written the ERP's way - the same text apart
    from case / spaces / punctuation / number style, or a CONFIRMED ERP value map (the broker's
    own part or the ERP product part) turns one into the other. "unsure" when it may be the ERP's
    way but the code cannot tell (maybe_format) - a person decides, nothing is learned from it
    until then. "business" otherwise: the value itself changed, so a skill may be learned. A value
    added or removed is always business."""
    if diff.get("kind") != "changed":
        return "business"
    sv, fv = diff["sent"], diff["final"]
    if _same_text(sv, fv):
        return "format"
    maps = (db.query(ErpValueMap)
            .filter(ErpValueMap.erp_name == erp_name, ErpValueMap.status == "confirmed",
                    ErpValueMap.tenant_id.in_(["", tenant_id or ""]))
            .all())
    for m in maps:
        if m.standard_field and m.standard_field != standard_field:
            continue
        if _same_text(m.cargora_value, sv) and _same_text(m.erp_value, fv):
            return "format"
    return "unsure" if maybe_format(sv, fv) else "business"


def decide_unsure(db: Session, correction, nature: str, *, save_map: bool, by: str) -> dict:
    """A person sorts a "Not sure" difference. Every Not-sure difference of the same customer, field
    and values is sorted with it. "format" + save_map: a confirmed value map for that customer, so
    the next job's same pair sorts itself as format."""
    if nature not in ("format", "business"):
        raise ValueError("nature must be format or business")
    same = [c for c in db.query(ErpCorrection).filter(ErpCorrection.nature == "unsure",
                                                    ErpCorrection.tenant_id == correction.tenant_id,
                                                    ErpCorrection.job_field == correction.job_field).all()
            if _same_text(c.sent_value, correction.sent_value) and _same_text(c.final_value, correction.final_value)]
    for c in same:
        c.nature = nature
    mapped = False
    if nature == "format" and save_map:
        exists = db.query(ErpValueMap).filter(
            ErpValueMap.erp_name == correction.erp_name, ErpValueMap.tenant_id == correction.tenant_id,
            ErpValueMap.standard_field == (correction.standard_field or ""),
            ErpValueMap.cargora_value == correction.sent_value[:255], ErpValueMap.erp_value == correction.final_value[:255]).first()
        if exists is None:
            db.add(ErpValueMap(erp_name=correction.erp_name, tenant_id=correction.tenant_id,
                               standard_field=correction.standard_field or "", cargora_value=correction.sent_value[:255],
                               erp_value=correction.final_value[:255], status="confirmed", set_by_name=by[:255],
                               example_job_id=correction.job_id or "", note=f"Not sure -> format ({correction.job_field})"))
        elif exists.status != "confirmed":
            exists.status, exists.set_by_name = "confirmed", by[:255]
        mapped = True
    db.commit()
    return {"sorted": len(same), "nature": nature, "map_saved": mapped}


def erp_job_ref(job) -> str:
    """The job's number in the ERP: what the robot read back (erp_captured["ERP_Job_No"]), else the
    job's reference (for 4S the reference is renamed to the ERP job number)."""
    v = (job.erp_captured or {}).get("ERP_Job_No")
    if isinstance(v, dict):
        v = v.get("value")
    return str(v or job.reference or "").strip()


def branch_of(ref: str) -> str:
    """The branch code of an ERP job number: "BLR/AI/3911/26-27" -> "BLR" ("" = not a job number)."""
    return ref.split("/")[0].strip().upper() if "/" in (ref or "") else ""


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text or "").strip("_")[:80] or "job"


def record_sent(db: Session, job_id: str, *, session_factory=None, force: bool = False) -> dict:
    """Phase 3: the SENT side of one job - the workbook Cargora handed to the ERP, read through the
    learning map and saved as a snapshot (kind "sent").

    The operator's edited copy (Excel view, saved) wins: that is what went. Otherwise the workbook is
    rebuilt with the same build the robot's upload uses (jobs._build_job_excel) - in a SEPARATE
    database session that is always rolled back, because that build may note filled values on an
    Auto ERP job, and learning must never change a job. The robot is not called. A copy of the
    workbook is kept under uploads/erp_learning/sent (deleted with the snapshot after the retention).

    One sent snapshot per job: an existing one is returned unless force."""
    import shutil
    import tempfile

    from app.core.erp_learning_map import read_as_fields
    from app.core.erp_rules import effective_config
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    job = db.get(Job, job_id)
    if job is None:
        return {"error": "no such job"}
    grp = db.get(TemplateGroup, job.group_id)
    if grp is None or (grp.entry_mode or "fields") != "excel" or not grp.excel_config:
        return {"error": "the job's template is not an Excel-entry template"}
    old = (db.query(ErpJobSnapshot).filter(ErpJobSnapshot.job_id == job.id, ErpJobSnapshot.kind == "sent")
           .order_by(ErpJobSnapshot.created_at.desc()).first())
    if old and not force:
        return {"snapshot_id": old.id, "source": old.source, "existing": True}

    from app.core.erp_excel_edit import edited_file

    ref = erp_job_ref(job)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = (Path(get_settings().uploads_dir) / "erp_learning" / "sent" / stamp[:6]
              / f"{_safe_name(ref)}_{stamp}.xlsx")
    target.parent.mkdir(parents=True, exist_ok=True)
    edited = edited_file(job.id)
    if edited is not None:
        shutil.copyfile(edited, target)
        source, note = "edited", "the operator's saved Excel"
    else:
        from app.api.v1.jobs import _build_job_excel
        from app.db.session import SessionLocal

        side = (session_factory or SessionLocal)()
        try:
            with tempfile.TemporaryDirectory(prefix="learn_sent_") as tmp:
                book = _build_job_excel(side, side.get(Job, job.id), tmp, ignore_edited=True)
                shutil.copyfile(book, target)
        finally:
            side.rollback()                      # never saved: nothing of the build reaches the job
            side.close()
        source = "rebuilt"
        note = f"rebuilt {stamp[:8]} from the job's values at that time"
    fields = read_as_fields(target, effective_config(grp))
    snap = ErpJobSnapshot(tenant_id=job.tenant_id, job_id=job.id, kind="sent", erp_name="Live IMPEX Pro",
                          erp_job_ref=ref, source=source, file_path=str(target), fields=fields, note=note)
    db.add(snap)
    db.commit()
    return {"snapshot_id": snap.id, "source": source, "erp_job_ref": ref,
            "job_fields": sum(1 for v in fields["job"].values() if v),
            "lines": {k: len(v) for k, v in fields["lines"].items()}, "erp_only_sheets": sorted(fields["erp_only"])}


PARTY_LABELS = ("ERP Consignee Name", "Consignee", "consignee_full_name", "consignee_name", "Document Importer Name")


def _importer(db: Session, job) -> str:
    from app.models.job import JobFieldValue

    fvs = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name.in_(PARTY_LABELS),
                                          JobFieldValue.row_index.is_(None)).all())
    by = {f.label_name: (f.value or "").strip() for f in fvs}
    return next((by[k] for k in PARTY_LABELS if by.get(k)), "")[:255]


def compare_job(db: Session, job_id: str, *, run_id: str = "") -> dict:
    """Phase 4: the job's latest SENT and FINAL snapshots, field by field. Every difference becomes an
    ErpCorrection (changed / added / removed), sorted business or format, tagged with what patterns
    are found by later: template, importer, stream, office, ERP, sheet and column, standard field.
    The job's earlier corrections are replaced (the newest comparison is the truth)."""
    from app.core.erp_learning_map import column_for_field, field_map
    from app.core.erp_rules import effective_config
    from app.models.erp_learning import ErpFieldLink
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    job = db.get(Job, job_id)
    if job is None:
        return {"error": "no such job"}

    def latest(kind):
        return (db.query(ErpJobSnapshot).filter(ErpJobSnapshot.job_id == job.id, ErpJobSnapshot.kind == kind)
                .order_by(ErpJobSnapshot.created_at.desc()).first())
    sent, final = latest("sent"), latest("final")
    if sent is None or final is None:
        return {"error": "needs both a SENT and a FINAL snapshot", "sent": bool(sent), "final": bool(final)}
    grp = db.get(TemplateGroup, job.group_id)
    fmap = field_map(effective_config(grp)) if grp and grp.excel_config else []
    links = {l.job_field: l.standard_field for l in db.query(ErpFieldLink).filter(
        ErpFieldLink.template_id == job.group_id, ErpFieldLink.status.in_(["confirmed", "suggested"])).all()}
    ref = erp_job_ref(job)
    common = {"tenant_id": job.tenant_id, "job_id": job.id, "job_reference": ref, "template_id": job.group_id or "",
              "importer": _importer(db, job), "stream": (grp.mode if grp else "") or "",
              "office": ref.split("/")[0] if "/" in ref else "", "erp_name": final.erp_name or sent.erp_name,
              "run_id": run_id}
    db.query(ErpCorrection).filter(ErpCorrection.job_id == job.id).delete(synchronize_session=False)
    counts = {"changed": 0, "added": 0, "removed": 0, "business": 0, "format": 0, "unsure": 0}
    for d in diff_fields(sent.fields or {}, final.fields or {}):
        field = d["job_field"]
        if "|" in field and not column_for_field(fmap, field):      # an ERP-only column: SHEET|Header
            sheet, column, std = field.split("|", 1)[0], field.split("|", 1)[1], ""
        else:
            where = column_for_field(fmap, field)
            sheet = d["sheet"] or (where[0]["sheet"] if where else "")
            column = next((w["header"] for w in where if not d["sheet"] or w["sheet"] == d["sheet"]), "")
            std = links.get(field, "")
        nature = sort_difference(db, d, erp_name=common["erp_name"], tenant_id=job.tenant_id, standard_field=std)
        db.add(ErpCorrection(**common, job_field=field[:255], standard_field=std, sheet=sheet[:100], column=column[:150],
                             line_key=d["line_key"][:100], sent_value=d["sent"], final_value=d["final"],
                             kind=d["kind"], nature=nature))
        counts[d["kind"]] += 1
        counts[nature] += 1
    # Phase 7.1 / 7.3: was each approved skill right on this job? (preview; may pause a skill)
    skills: dict = {}
    try:
        from app.core.skill_apply import check_job

        with db.begin_nested():
            skills = check_job(db, job, (sent.fields or {}).get("job") or {}, (final.fields or {}).get("job") or {})
    except Exception as exc:  # noqa: BLE001 - the comparison itself is kept
        skills = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    db.commit()
    return {"job_reference": ref, "corrections": counts["changed"] + counts["added"] + counts["removed"], **counts,
            "skills": skills}


def compare_jobs(db: Session, job_ids: list[str]) -> dict:
    """compare_job for each, logged as one ErpLearningRun (kind "compare")."""
    run = ErpLearningRun(kind="compare", status="running", started_at=datetime.now(timezone.utc), counts={}, report={})
    db.add(run)
    db.commit()
    jobs, total, skipped = [], 0, []
    for jid in job_ids:
        try:
            out = compare_job(db, jid, run_id=run.id)
        except Exception as exc:  # noqa: BLE001 - one job never stops the rest
            db.rollback()
            out = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        if out.get("error"):
            skipped.append({"job_id": jid, "why": out["error"]})
        else:
            jobs.append(out)
            total += out["corrections"]
    run.status, run.finished_at = "done", datetime.now(timezone.utc)
    run.counts = {"jobs": len(jobs), "skipped": len(skipped), "corrections": total}
    run.report = {"jobs": jobs[:200], "skipped": skipped[:200]}
    db.commit()
    return {"run_id": run.id, **run.counts, "skipped_jobs": skipped[:20]}



# ---- phase 5: the shadow run (learn only) ----

def in_erp_visiting_hours(now: datetime | None = None, db: Session | None = None) -> bool:
    """True inside the learning hours (India time), e.g. 20 -> 8 = 20:00 to 07:59."""
    from zoneinfo import ZoneInfo

    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    sch = schedule(db)
    a, b = sch["from_hour"], sch["to_hour"]
    if a == b:
        return False
    return (a <= now.hour or now.hour < b) if a > b else (a <= now.hour < b)


PULL_CHUNK = 10        # jobs per ERP login in one run: a problem job stops only its own chunk
NIGHT_MAX = 500        # a continuous night run plans at most this many jobs


def learning_window_end(now: datetime | None = None, db: Session | None = None) -> datetime | None:
    """When the learning hours now running end (the next to_hour:00, India time); None outside them."""
    from zoneinfo import ZoneInfo

    if not in_erp_visiting_hours(now, db):
        return None
    ist = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    end = ist.replace(hour=schedule(db)["to_hour"], minute=0, second=0, microsecond=0)
    if end <= ist:
        end += timedelta(days=1)
    return end


def shadow_candidates(db: Session, *, limit: int, now: datetime | None = None, lookback_days: int | None = None,
                      streams: dict[str, int] | None = None, tenants: list[str] | None = None,
                      exclude: set[str] | None = None) -> list[dict]:
    """Jobs due for learning: an Excel-entry template whose stream has a wait (ERP_LEARNING_WAIT_DAYS),
    sent to the ERP at least that many days ago (and within the schedule's "jobs sent from / to"
    dates, else within lookback_days), with an ERP job number,
    and no FINAL snapshot yet. Oldest first. Export streams are read from the ERP's Customs - EXP job
    list, import streams from Customs - IMP (erp_module).
    Only the branches ticked for that shipment type (branches_for: the code before the first "/" of
    the ERP job number, e.g. BLR) - none ticked = every branch. streams: {stream: days} instead of the schedule's (a
    manual run of one stream, or counting a stream that is not ticked).
    tenants (L4): only these customers (None = every customer not off), each looking back "since its
    last run" (since_last_run_days) unless lookback_days or the schedule's dates say otherwise.
    exclude: job ids left out (jobs resting after they failed - erp_learning_queue.resting)."""
    now = now or datetime.now(timezone.utc)
    have_final = db.query(ErpJobSnapshot.job_id).filter(ErpJobSnapshot.kind == "final")
    sch = schedule(db)
    if tenants is None:
        tenants = due_customers(db, now, manual=True)
    out: list[dict] = []
    for tid in tenants:
        sent_lo, sent_hi = sent_window(sch, now, lookback_days if lookback_days is not None
                                       else (LOOKBACK_MIN if sch["sent_from"] else since_last_run_days(db, tid, now)))
        out += _candidates_of(db, tid, sch, sent_lo, sent_hi, now, limit, have_final, streams, exclude or set())
    return fair_share(out)[:limit]


def fair_share(cands: list[dict]) -> list[dict]:
    """L5: the customers take turns - each one's oldest job, then each one's next - so one busy
    customer never fills a run (a customer with the oldest waiting job goes first)."""
    by: dict[str, list[dict]] = {}
    for c in sorted(cands, key=lambda c: -c["age_days"]):
        by.setdefault(c.get("tenant_id") or "", []).append(c)
    out: list[dict] = []
    while by:
        for tid in list(by):
            out.append(by[tid].pop(0))
            if not by[tid]:
                del by[tid]
    return out


def _candidates_of(db, tenant_id, sch, sent_lo, sent_hi, now, limit, have_final, streams, exclude=frozenset()) -> list[dict]:
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    out: list[dict] = []
    for stream, days in (streams if streams is not None else wait_days(db)).items():
        branches = branches_for(sch, stream)
        groups = [g.id for g in db.query(TemplateGroup).filter(TemplateGroup.mode == stream,
                                                               TemplateGroup.entry_mode == "excel").all()]
        if not groups:
            continue
        rows = (db.query(Job).filter(Job.tenant_id == tenant_id, Job.group_id.in_(groups), Job.erp_submitted_at.isnot(None),
                                     Job.erp_submitted_at <= now - timedelta(days=days),
                                     Job.erp_submitted_at >= sent_lo,
                                     Job.erp_submitted_at < (sent_hi or now + timedelta(days=1)),
                                     ~Job.id.in_(have_final), ~Job.id.in_(list(exclude) or [""]))
                .order_by(Job.erp_submitted_at).limit(limit * (30 if branches else 3)).all())
        for j in rows:
            ref = erp_job_ref(j)
            if "/" not in ref:                   # not an ERP job number (a test copy, a failed run)
                continue
            if branches and branch_of(ref) not in branches:
                continue
            first = j.erp_first_submitted_at or j.erp_submitted_at
            if first.tzinfo is None:
                first = first.replace(tzinfo=timezone.utc)
            out.append({"job_id": j.id, "job_no": ref, "stream": stream, "mode": stream.split()[0], "module": erp_module(stream),
                        "branch": branch_of(ref),
                        "age_days": max((now - first).days, 0), "tenant_id": tenant_id})
    return out


def run_shadow(db: Session, *, limit: int | None = None, any_time: bool = False, dry_run: bool = False,
               pull=None, now: datetime | None = None, even_if_off: bool = False, progress=None,
               stream: str = "", run_id: str = "", queue_client=None) -> dict:
    """Phase 5, learn only: for the jobs due, save SENT (no ERP), pull FINAL from the ERP in ONE login
    per mode (the spare read-only user; only Download Job Data is sent; each job is closed with its
    own Close), and compare. Changes nothing in Cargora's jobs, templates or skills, nothing in the
    ERP. Does nothing while learning is switched off (Skill Studio > Learn & apply) or outside ERP_LEARNING_HOURS (unless any_time).
    `pull` replaces the ERP visit (tests). even_if_off: a person pressed Run now (Skill Studio).
    progress(dict): told each step as it happens, for Skill Studio's live view.
    run_id / queue_client: with ERP_LEARNING_ENGINE=queue the jobs go through the Redis learning
    queue under this run (app/core/erp_learning_queue.py) - a restart resumes the run."""
    tell = progress or (lambda _p: None)
    from app.core import erp_learning_queue as lq

    use_queue = bool(run_id) and (queue_client is not None or lq.enabled())
    if use_queue:
        queue_client = queue_client or lq._client()
        if queue_client is None:
            return {"skipped": "the learning queue (Redis) is not reachable - learning waits", "engine": "queue"}
    skip = ""
    if any_time and even_if_off and not dry_run and not in_erp_visiting_hours(now, db) \
            and not schedule(db)["daytime_run_now"]:
        skip = "Run now outside the learning hours is switched off (Skill Studio > Switches)"
    elif not even_if_off and not learning_enabled(db):
        skip = "learning is switched off (Skill Studio > Learn & apply)"
    elif not any_time and not in_erp_visiting_hours(now, db):
        skip = f"outside the learning hours ({hours_text(schedule(db))}, India time)"
    if use_queue:
        again = lq.planned(queue_client, run_id)
        if again is not None:                    # resumed after a restart: the plan is kept
            if skip:
                lq.clear_run(queue_client, run_id)
                return {"skipped": skip, "engine": "queue"}
            return _run_queue(db, queue_client, run_id, again, tell=tell, pull=pull, resumed=True,
                              stop_at=_night_stop(db, now, any_time))
    if skip:
        return {"skipped": skip}
    only = None
    if stream:                                   # a manual run of one stream (its days, or 2 if not ticked)
        only = {stream: wait_days(db).get(stream, 2)}
    tenants = due_customers(db, now, manual=any_time)     # L4: a night run learns tonight's customers only
    if not tenants:
        return {"skipped": "no customer is due for learning now (Skill Studio > Switches > customers)"}
    rest = lq.resting(queue_client) if use_queue else set()    # failed jobs rest, so others get their turn
    if not limit:
        # a continuous night run takes every due job; a manual run or the old batches take "Jobs per run"
        limit = NIGHT_MAX if (use_queue and not any_time and schedule(db).get("continuous")) else schedule(db)["batch"]
    cands = shadow_candidates(db, limit=limit, now=now, streams=only, tenants=tenants, exclude=rest)
    if use_queue and not dry_run and not cands and lq.pending_compare(queue_client):
        return {"due": [], "engine": "queue", **learn_stage(db, queue_client, [], tell)}   # L6: leftovers only
    if dry_run or not cands:
        return {"due": cands, "dry_run": dry_run, "customers": tenants}
    sent = []
    tell({"step": "sent", "done": 0, "total": len(cands), "jobs": [c["job_no"] for c in cands]})
    for c in cands:
        try:
            out = record_sent(db, c["job_id"])
        except Exception as exc:  # noqa: BLE001 - that job is left out, the rest go on
            db.rollback()
            out = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        c["sent"] = out.get("error") or out.get("source")
        if not out.get("error"):
            sent.append(c)
    if use_queue:
        return _run_queue(db, queue_client, run_id, cands, sent=sent, tell=tell, pull=pull,
                          stop_at=_night_stop(db, now, any_time))
    if pull is None:
        from app.core.erp_final_pull import run_final_pull as pull
    pulls = []
    offset = 0
    chunks = []
    def _mod(c: dict) -> str:
        return c.get("module") or "Customs - IMP"
    for mode, module, br in sorted({(c["mode"], _mod(c), c.get("branch") or "") for c in sent}):
        mine = [{"job_no": c["job_no"], "age_days": c["age_days"], "job_id": c["job_id"]} for c in sent
                if c["mode"] == mode and _mod(c) == module and (c.get("branch") or "") == br]
        chunks += [(mode, module, br, mine[i:i + PULL_CHUNK]) for i in range(0, len(mine), PULL_CHUNK)]
    from app.core.erp_learning_queue import branch_name
    for mode, module, br, batch in chunks:       # one login per chunk of PULL_CHUNK jobs (one list, one branch each)
        base = offset
        tell({"step": "login", "done": base, "total": len(sent)})

        def chunk_tell(p: dict, base=base) -> None:
            tell({**p, "done": base + int(p.get("done") or 0), "total": len(sent)})
        kw = {"progress": chunk_tell} if progress else {}
        if br and branch_name(br, db):
            kw["branch"] = branch_name(br, db)  # the login's branch: its job list shows only that branch
        rep = pull(db, jobs=batch, mode=mode, module=module, discover=False, accept_portal_prompt=True, **kw)
        offset += len(batch)
        pulls.append({"mode": mode, "run_id": rep.get("run_id"), "error": rep.get("error", ""),
                      "jobs": [{"job_no": r["job_no"], "error": r.get("error", ""),
                                "snapshot": (r.get("final") or {}).get("snapshot_id", ""),
                                "timing": r.get("timing") or {}} for r in rep.get("jobs", [])]})
    return {"due": cands, "pulls": pulls, **_compare_and_suggest(db, [c["job_id"] for c in sent], tell)}


def _night_stop(db: Session, now: datetime | None, any_time: bool) -> float | None:
    """A night run stops taking jobs when the learning hours end (a manual run: no such limit)."""
    if any_time:
        return None
    end = learning_window_end(now, db)
    return end.timestamp() if end else None


def _run_queue(db: Session, r, run_id: str, cands: list[dict], *, tell, pull=None, sent: list[dict] | None = None,
               resumed: bool = False, stop_at: float | None = None) -> dict:
    """The queue engine: queue the run's jobs (once), download them through the lane, compare, suggest."""
    from app.core import erp_learning_queue as lq

    use = lq.active_lanes(db)                    # L5: our own lane + borrowed ones allowed now
    no_lane: list[str] = []
    if not resumed:
        routed, no_lane = lq.route(sent if sent is not None else cands, use)
        lq.plan(r, run_id, routed)
    windows, why = lq.lane_windows(db)
    pulls = lq.run_lanes(db, r, run_id, use, pull=pull, tell=tell, windows=windows, resumed=resumed, stop_at=stop_at)
    dropped = lq.clear_run(r, run_id)
    out = {"due": cands, "pulls": pulls, "engine": "queue", "windows": {"count": windows, "why": why},
           "lanes": [ln["id"] for ln in use], "no_lane": no_lane,
           "queue": {**lq.counts(r, run_id), "dropped": dropped, "resumed": resumed}}
    return {**out, **learn_stage(db, r, [c["job_id"] for c in cands], tell)}


def learn_stage(db: Session, r, job_ids: list[str], tell=lambda _p: None) -> dict:
    """L6: the learn stage, after the ERP logins are closed. Compares every job that has its FINAL
    data - this run's, and any an interrupted run downloaded but never compared (Redis learn:compare)
    - then suggests skills once. A job still without FINAL data stays marked while it is queued;
    otherwise it is dropped (the planner picks it again: it has no FINAL yet)."""
    from app.core import erp_learning_queue as lq

    marked = set(lq.pending_compare(r))
    todo = sorted(set(job_ids) | marked)
    have_final = {j for (j,) in db.query(ErpJobSnapshot.job_id).filter(
        ErpJobSnapshot.kind == "final", ErpJobSnapshot.job_id.in_(todo))} if todo else set()
    out = _compare_and_suggest(db, todo, tell)
    lq.compare_done(r, [j for j in marked if j in have_final or not lq.still_queued(r, j)])
    out["learn_stage"] = {"compared": len(have_final), "from_earlier_runs": len(have_final & (marked - set(job_ids)))}
    return out


def _compare_and_suggest(db: Session, job_ids: list[str], tell) -> dict:
    """Compare the jobs that now have a FINAL snapshot; then repeated corrections -> draft skills."""
    have_final = {j for (j,) in db.query(ErpJobSnapshot.job_id).filter(
        ErpJobSnapshot.kind == "final", ErpJobSnapshot.job_id.in_(job_ids))} if job_ids else set()
    tell({"step": "compare", "done": 0, "total": len(have_final)})
    compared = compare_jobs(db, sorted(have_final)) if have_final else {"jobs": 0}
    suggested: dict = {}
    if compared.get("jobs"):                     # phase 6: repeated corrections -> draft skills
        from app.core.erp_learning_suggest import suggest_skills
        tell({"step": "suggest"})
        try:
            s = suggest_skills(db)
            suggested = {k: (len(v) if isinstance(v, list) else v) for k, v in s.items()}
        except Exception as exc:  # noqa: BLE001 - learning goes on; suggesting is tried again next run
            db.rollback()
            suggested = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    proposed = 0
    try:                                         # a paused skill gets a proposed fix (after the commit)
        from app.core.skill_fix import propose_for_paused
        proposed = propose_for_paused(db)
    except Exception:  # noqa: BLE001 - a proposal is a help, never a reason to fail the run
        db.rollback()
        logger.exception("skill fix proposals")
    return {"compared": compared, "suggested": suggested, "proposed": proposed}
