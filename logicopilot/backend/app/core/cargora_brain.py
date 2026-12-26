"""Cargora Brain: one set of facts, shown two ways (the team page and the customer page).

Accuracy is measured ONE way (Senthil, 25 Dec 2026): the Excel Cargora uploaded against the ERP's own
"Download Job Data" after the BE number. What is typed on Cargora's job screen is not a measure: most jobs go
straight into the ERP, so people correct them there. Only jobs whose final Excel was downloaded are measured.
It shows WHAT differs, not WHO changed it, so the fields the ERP fills by itself are marked per customer and
left out. volume() only counts jobs and time.

No AI and no ERP visit here: refresh() only reads workbooks already on the disk."""
from __future__ import annotations

import logging
import re
import statistics
import threading
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
LINE_SHEETS = ("INVOICES", "ITEMS")
MAX_CHANGES, MAX_TEXT = 200, 300
# Thought to be the ERP's own (seen on 4S's Live IMPEX, 25 Dec 2026): a template field, a column, or "SHEET|Column".
# The team page switches each one per customer.
ERP_OWN_DEFAULT = frozenset((
    "AIDC_ExemptionNotn", "AIDC_ExemptionNotnSrNo", "AIDC_LevyNotn", "AIDC_LevyNotnSrNo", "IGST_LevyNotn", "IGST_LevyNotnSrNo",
    "IGST_CompCessNotn", "IGST_CompCessNotnSrNo", "item_material_code", "IsBondsCertificates", "MFG_PIN", "IGM No",
    "IGM Date", "IsKachchaBE", "IsUnderSec46", "IsUnderSec48", "IsTranshipment", "IsGreenChannel", "IsFirstCheck",
    "IsHSS", "Supplier City", "Frt_Currency", "Misc_Charge_Currency", "Ins_Currency", "Agency_Currency", "Loading_Currency",
    "INVOICES|Discount_Currency", "ITEMS|Tarrif_Value_Currency", "ITEMS|COO_Issuing_Country", "SHIPMENT|Port_of_Reporting",
    "Standard_Preferential", "IGST_CompCessExemptionNotnType", "ADD_Basis", "isFTAbenefitClaimed", "CVD_CalculatedOn"))
_busy = threading.Lock()


# ------------------------------------------------------------------ comparing two workbooks (no database)

def _text(v) -> str:
    return str(v if v is not None else "").strip()


def _empty(v: str) -> bool:
    from app.core.erp_learning import _num

    return v == "" or _num(v) == 0


def differs(sent: str, final: str) -> bool:
    """A real difference: not the same value written another way (12 = 12.00, ERP code against word)."""
    from app.core.erp_learning import _same_text, maybe_format

    a, b = _text(sent), _text(final)
    if a == b or (_empty(a) and _empty(b)):
        return False
    if a and b and (_same_text(a, b) or maybe_format(a, b)):
        return False
    return re.sub(r"\W", "", a).lower() != re.sub(r"\W", "", b).lower()


def pair_lines(sent: list[dict], final: list[dict]) -> tuple[list[tuple[dict, dict]], int, int]:
    """Each final line with the uploaded line most like it, the surest pairs first: a line split in two in the ERP never
    takes another line's place. (pairs in the final's order, lines added, lines removed)."""
    from app.core.erp_learning import _same_text

    same = lru_cache(maxsize=None)(_same_text)
    words = lru_cache(maxsize=None)(lambda t: frozenset(re.findall(r"[a-z0-9]+", t.lower())))

    def alike(x: dict, y: dict) -> float:
        n = 0.0
        for k, v in y.items():
            a, b = _text(x.get(k)), _text(v)
            if k.startswith("#") or not a or not b:
                continue
            if same(a, b):
                n += 1
            elif len(a) > 15 and len(b) > 15:              # a description written a little differently
                n += len(words(a) & words(b)) / max(len(words(a) | words(b)), 1)
        return n

    near = 10 ** 6 if len(sent) * len(final) <= 40_000 else 25      # very long lists: only lines close by
    scores = sorted((-alike(x, y), abs(i - j), j, i) for j, y in enumerate(final) for i, x in enumerate(sent) if abs(i - j) <= near)
    of: dict[int, int] = {}
    used: set[int] = set()
    for _, _, j, i in scores:
        if j not in of and i not in used:
            of[j] = i
            used.add(i)
    return [(sent[of[j]], y) for j, y in enumerate(final) if j in of], len(final) - len(of), len(sent) - len(used)


def compare(sent: dict, final: dict, fmap: list[dict]) -> dict:
    """Two read_workbook results, column by column. {"fields": {"SHEET|Column": {n, c, field, changes}},
    "added": lines, "removed": lines}. changes = [[line, before, after], ...]. Every sheet and column is compared; what
    the ERP changes by itself is excluded on the team page (is_excluded), not here."""
    from app.core.erp_learning_map import _hkey

    fields: dict[str, dict] = {}
    mapped = {(e["sheet"], _hkey(e["header"])): e for e in fmap}
    scopes = {e["sheet"]: e["scope"] for e in fmap}

    def rows(book: dict, sheet: str) -> list[dict]:
        """Same column names on both sides; the serial columns become "#...": they name the line."""
        out = []
        for r in book.get(sheet) or []:
            row = {}
            for h, v in r.items():
                e = mapped.get((sheet, _hkey(h)))
                serial = _hkey(h) in ("invsrno", "itemsrno") or (e and e["kind"] == "serial")
                row[("#" if serial else "") + (e["header"] if e else h)] = v
            out.append(row)
        return out

    def one(sheet: str, a: dict, b: dict, line: str) -> None:
        for k in [*b, *(x for x in a if x not in b)]:
            if k.startswith("#"):
                continue
            x, y = _text(a.get(k)), _text(b.get(k))
            changed = differs(x, y)
            if not y and not changed:
                continue
            e = mapped.get((sheet, _hkey(k)))
            f = fields.setdefault(f"{sheet}|{k}", {"n": 0, "c": 0, "field": e["field"] if e else ""})
            f["n"] += 1
            if changed:
                f["c"] += 1
                if len(f.setdefault("changes", [])) < MAX_CHANGES:
                    f["changes"].append([line, x[:MAX_TEXT], y[:MAX_TEXT]])

    added = removed = 0
    for sheet in sorted(set(sent) | set(final)):
        a, b = rows(sent, sheet), rows(final, sheet)
        if scopes.get(sheet) == "job":
            one(sheet, a[0] if a else {}, b[0] if b else {}, "")
            continue
        if sheet in LINE_SHEETS:
            pairs, more, fewer = pair_lines(a, b)
            added, removed = added + more, removed + fewer
        else:
            pairs = [(a[i] if i < len(a) else {}, b[i] if i < len(b) else {}) for i in range(max(len(a), len(b)))]
        for i, (x, y) in enumerate(pairs, 1):
            one(sheet, x, y, "/".join(v for k, v in y.items() if k.startswith("#") and v) or str(i))
    return {"fields": fields, "added": added, "removed": removed}


# ------------------------------------------------------------------ reading the workbooks on the disk

_FINAL = re.compile(r"^(.+)_(\d{8}-\d{6})(?:-[\w-]+)?\.xlsx$")         # -w2 = second worker, -MAA = a branch login


def final_files(folder: Path) -> dict[str, Path]:
    """ERP job number -> its newest downloaded workbook (MAA_AI_3911_26-27_20261203-232608.xlsx)."""
    best: dict[str, tuple[str, Path]] = {}
    for p in folder.glob("*/*.xlsx"):
        m = _FINAL.match(p.name)
        if m and (m[1] not in best or m[2] > best[m[1]][0]):
            best[m[1]] = (m[2], p)
    return {k.replace("_", "/"): v[1] for k, v in best.items()}


def refresh(db: Session, limit: int = 400) -> dict:
    """Compare the downloaded workbooks not compared yet. One bad workbook never stops the rest."""
    from app.core.config import get_settings
    from app.core.erp_final_pull import final_folder
    from app.core.erp_learning_map import field_map, read_workbook
    from app.core.erp_rules import effective_config
    from app.models.cargora_brain import BrainJobCheck
    from app.models.erp_job_register import ErpJobRegister as R
    from app.models.job import Job
    from app.models.template_group import TemplateGroup

    files = final_files(final_folder().parent)
    done = {n for (n,) in db.query(BrainJobCheck.final_file)}
    todo = {no: p for no, p in files.items() if p.name not in done}
    rows = (db.query(R.erp_job_no, R.stream, R.branch, R.party_name, Job).join(Job, Job.id == R.cargora_job_id)
            .filter(R.erp_job_no.in_(list(todo)), R.tenant_id == Job.tenant_id).all()) if todo else []
    captured = Path(get_settings().uploads_dir) / "jobs" / "_erp_captured"
    configs: dict = {}
    out = {"files": len(files), "compared": 0, "no_upload": 0, "failed": 0,
           "no_job": len(todo) - len({r[0] for r in rows})}
    for no, stream, branch, party, job in rows[:limit]:
        sent = [p for p in (captured / job.id).glob("*.xlsx") if not p.name.startswith("~")]
        if not sent:
            out["no_upload"] += 1
            continue
        try:
            if job.group_id not in configs:
                configs[job.group_id] = field_map(effective_config(db.get(TemplateGroup, job.group_id)))
            fmap = configs[job.group_id]
            got = compare(read_workbook(max(sent, key=lambda p: p.stat().st_mtime), fmap), read_workbook(todo[no], fmap), fmap)
        except Exception as exc:  # noqa: BLE001
            out["failed"] += 1
            logger.warning("cargora brain: %s not compared: %s", no, exc)
            continue
        row = db.query(BrainJobCheck).filter(BrainJobCheck.job_id == job.id).first() or BrainJobCheck(job_id=job.id)
        row.tenant_id, row.erp_job_no, row.stream, row.branch = job.tenant_id, no, stream or "", branch or ""
        row.importer, row.submitted_at = (party or "")[:255], job.erp_first_submitted_at or job.erp_submitted_at
        row.final_file, row.fields = todo[no].name, got["fields"]
        row.lines_added, row.lines_removed = got["added"], got["removed"]
        db.add(row)
        db.commit()
        out["compared"] += 1
    return out


def start_refresh() -> bool:
    """In the background; False when one is already running."""
    if not _busy.acquire(blocking=False):
        return False

    def run() -> None:
        from app.db.session import SessionLocal

        db = SessionLocal()
        try:
            logger.info("cargora brain refresh: %s", refresh(db))
        except Exception:  # noqa: BLE001
            logger.exception("cargora brain refresh failed")
        finally:
            db.close()
            _busy.release()

    threading.Thread(target=run, daemon=True, name="cargora-brain").start()
    return True


def refreshing() -> bool:
    return _busy.locked()


# ------------------------------------------------------------------ settings

def setting(db: Session, tenant_id: str):
    from app.models.cargora_brain import BrainSetting

    return (db.query(BrainSetting).filter(BrainSetting.tenant_id == tenant_id).first()
            or BrainSetting(tenant_id=tenant_id, erp_own={}, show_erp=False))


def is_excluded(key: str, field: str, chosen: dict) -> bool:
    """Out of the percentage: excluded on the team page ("SHEET|Column", or "SHEET|*" for the whole sheet), or known as
    the ERP's own. The column's own choice wins. field = the template field that feeds the column ("" = none)."""
    for k in (key, key.split("|")[0] + "|*"):
        if k in chosen:
            return bool(chosen[k])
    return any(k in ERP_OWN_DEFAULT for k in (key, field, key.split("|")[-1]) if k)


def _name(key: str) -> dict:
    sheet, _, column = key.rpartition("|")
    return {"key": key, "sheet": sheet, "column": column}


# ------------------------------------------------------------------ the numbers

def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _median(values: list) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _week(d: datetime) -> str:
    d = d.astimezone(IST).date() if d.tzinfo else d.date()
    return (d - timedelta(days=d.weekday())).isoformat()


def bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    return (datetime.combine(date_from, time.min, IST), datetime.combine(date_to + timedelta(days=1), time.min, IST))


def volume(db: Session, tenant_id: str, date_from: date, date_to: date, stream: str = "", branch: str = "",
           importer: str = "") -> dict:
    """Jobs entered in the ERP in the period: how many, how many Cargora entered on its own, how long they took.
    Says nothing about accuracy: a job entered on its own is never corrected in Cargora, only in the ERP."""
    from app.models.erp_job_register import ErpJobRegister as R
    from app.models.job import Job
    from app.models.template_group import TemplateGroup as G

    lo, hi = bounds(date_from, date_to)
    sent = func.coalesce(Job.erp_first_submitted_at, Job.erp_submitted_at)
    q = (db.query(G.mode, sent, Job.created_at, Job.erp_submitted_by_id).join(G, G.id == Job.group_id)
         .filter(Job.tenant_id == tenant_id, Job.gk2_status == "submitted", Job.archived_at.is_(None),
                 sent >= lo, sent < hi))
    if stream:
        q = q.filter(G.mode == stream)
    listed = db.query(R.cargora_job_id).filter(R.tenant_id == tenant_id, R.cargora_job_id.isnot(None))
    if branch:
        q = q.filter(Job.id.in_(listed.filter(R.branch == branch)))
    # the importer list for the drop-down: the period's jobs, whichever importer is chosen now
    importers = (db.query(R.party_name, func.count(R.cargora_job_id.distinct()))
                 .filter(R.tenant_id == tenant_id, R.party_name != "", R.cargora_job_id.in_(q.with_entities(Job.id)))
                 .group_by(R.party_name).order_by(R.party_name).all())
    if importer:
        q = q.filter(Job.id.in_(listed.filter(R.party_name == importer)))

    def total(rows: list) -> dict:
        n, alone = len(rows), sum(1 for r in rows if r[3] is None)
        took = [(r[1] - r[2]).total_seconds() / 60 for r in rows if r[1] and r[2] and r[1] >= r[2]]
        return {"jobs": n, "by_itself": alone, "by_itself_pct": _pct(alone, n), "minutes": _median(took)}

    jobs, streams = q.all(), defaultdict(list)
    for r in jobs:
        streams[r[0] or "Other"].append(r)
    return {"total": total(jobs), "importers": [{"name": n, "jobs": c} for n, c in importers],
            "streams": [{"stream": s, **total(rows)} for s, rows in sorted(streams.items(), key=lambda x: -len(x[1]))]}


def _job_item(r, chosen: dict) -> dict:
    """One compared job in short: how many values, how many differ. Excluded columns are not counted."""
    n = c = topics = 0
    for name, f in (r.fields or {}).items():
        if not is_excluded(name, f.get("field", ""), chosen):
            n, c, topics = n + f.get("n", 0), c + f.get("c", 0), topics + bool(f.get("c"))
    return {"job_id": r.job_id, "erp_job_no": r.erp_job_no, "importer": r.importer, "stream": r.stream, "branch": r.branch,
            "values": n, "changed": c, "changed_pct": _pct(c, n), "kept_pct": _pct(n - c, n), "topics": topics, "lines_added": r.lines_added,
            "lines_removed": r.lines_removed, "week": _week(r.submitted_at) if r.submitted_at else ""}


def advice(changes: list) -> dict:
    """What usually happens to a column, from its [line, before, after] changes, for the Suggestions tab:
    same_filled / filled (Cargora left it empty), cleared, same_value (corrected to one value), changed."""
    n = len(changes)
    if not n:
        return {"advice": "changed", "common": "", "common_pct": None}
    value, times = Counter(after for _, _, after in changes).most_common(1)[0]
    filled = sum(1 for _, before, _a in changes if not before)
    cleared = sum(1 for _, _b, after in changes if not after)
    same = bool(value) and n >= 5 and times / n >= 0.7
    if filled / n >= 0.7:
        kind = "same_filled" if same else "filled"
    elif cleared / n >= 0.5:
        kind = "cleared"
    else:
        kind = "same_value" if same else "changed"
    return {"advice": kind, "common": value, "common_pct": _pct(times, n)}


def _compared(db: Session, tenant_id: str, date_from: date, date_to: date, stream: str, branch: str, importer: str) -> list:
    from app.models.cargora_brain import BrainJobCheck as C

    lo, hi = bounds(date_from, date_to)
    q = db.query(C).filter(C.tenant_id == tenant_id, C.submitted_at >= lo, C.submitted_at < hi)
    for column, value in ((C.stream, stream), (C.branch, branch), (C.importer, importer)):
        if value:
            q = q.filter(column == value)
    return q.all()


def _total(items: list[dict]) -> dict:
    v, c = sum(i["values"] for i in items), sum(i["changed"] for i in items)
    clean = sum(1 for i in items if not i["topics"])
    return {"jobs": len(items), "values": v, "changed": c, "changed_pct": _pct(c, v),
            "kept_pct": _pct(v - c, v), "topics": _median([i["topics"] for i in items]),
            "clean_jobs": clean, "clean_pct": _pct(clean, len(items))}


def period_before(date_from: date, date_to: date) -> tuple[date, date]:
    """What a period is compared with: a month (or a month so far) with the whole month before, else as many days before."""
    end = date_from - timedelta(days=1)
    if date_from.day == 1 and (date_from.year, date_from.month) == (date_to.year, date_to.month):
        return end.replace(day=1), end
    return end - (date_to - date_from), end


def before(db: Session, tenant_id: str, date_from: date, date_to: date, stream: str = "", branch: str = "",
           importer: str = "") -> dict:
    """The same share for the period before, with the same filters: are we moving forward?"""
    lo, hi = period_before(date_from, date_to)
    chosen = setting(db, tenant_id).erp_own or {}
    got = _total([_job_item(r, chosen) for r in _compared(db, tenant_id, lo, hi, stream, branch, importer)])
    return {"from": lo.isoformat(), "to": hi.isoformat(), "jobs": got["jobs"], "kept_pct": got["kept_pct"]}


def after_erp(db: Session, tenant_id: str, date_from: date, date_to: date, stream: str = "", branch: str = "",
              importer: str = "") -> dict:
    """The compared jobs of the period. Excluded columns are listed but never counted."""
    chosen = setting(db, tenant_id).erp_own or {}
    rows = _compared(db, tenant_id, date_from, date_to, stream, branch, importer)
    fields: dict[str, dict] = {}
    jobs, by_branch, by_stream = [], defaultdict(list), defaultdict(list)
    seen: dict[str, list] = defaultdict(list)
    for r in rows:
        for name, f in (r.fields or {}).items():
            if f.get("c"):
                first = (f.get("changes") or [["", "", ""]])[0]
                x = fields.setdefault(name, {**_name(name), "jobs": 0, "values": 0, "from": first[1], "to": first[2],
                                             "excluded": is_excluded(name, f.get("field", ""), chosen)})
                x["jobs"] += 1
                x["values"] += f["c"]
                seen[name] += f.get("changes") or []
        item = _job_item(r, chosen)
        jobs.append(item)
        by_branch[(r.branch, r.stream)].append(item)
        by_stream[r.stream].append(item)

    weeks = defaultdict(list)
    for i in jobs:
        weeks[i["week"]].append(i)
    for x in fields.values():
        x["pct"] = _pct(x["jobs"], len(rows))
        x.update(advice(seen[x["key"]]))
    return {"total": _total(jobs), "weeks": [{"week": w, **_total(v)} for w, v in sorted(weeks.items())],
            "streams": [{"stream": k, **_total(v)} for k, v in sorted(by_stream.items(), key=lambda x: -len(x[1]))],
            "groups": [{"branch": b, "stream": s, **_total(v)}
                       for (b, s), v in sorted(by_branch.items(), key=lambda x: -len(x[1]))],
            "fields": sorted(fields.values(), key=lambda x: (x["excluded"], -x["jobs"], x["key"])),
            "jobs": sorted(jobs, key=lambda x: (-(x["changed_pct"] or 0), x["erp_job_no"]))[:1000]}


def job_changes(db: Session, tenant_id: str, job_id: str) -> dict | None:
    """{job: the job in short, changes: column by column}: {sheet, column, lines, before, after, excluded}. Lines with the same change are one
    row. Excluded columns come last."""
    from app.models.cargora_brain import BrainJobCheck as C
    from app.models.job import Job

    row = db.query(C).filter(C.tenant_id == tenant_id, C.job_id == job_id).first()
    if row is None:
        return None
    chosen, out = setting(db, tenant_id).erp_own or {}, []
    for key, f in (row.fields or {}).items():
        if not f.get("c"):
            continue
        same: dict[tuple, list[str]] = {}
        for line, before, after in f.get("changes") or []:
            same.setdefault((before, after), []).append(line)
        out += [{**_name(key), "lines": [x for x in lines if x], "before": before, "after": after,
                 "excluded": is_excluded(key, f.get("field", ""), chosen)} for (before, after), lines in same.items()]
    made = db.query(Job.created_at).filter(Job.id == job_id, Job.tenant_id == tenant_id).scalar()
    return {"job": {**_job_item(row, chosen), "created_at": made.isoformat() if made else None}, "changes": sorted(out, key=lambda x: (x["excluded"], x["sheet"]))}
