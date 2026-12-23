"""WhatsApp BI Snapshots, Batch 2 (2026-12-06): snapshot templates, their periods, the card and its
picture, and when a schedule is due.

A snapshot = a TEMPLATE (what numbers, what layout) + a period. Templates live here in code, one
entry each in TEMPLATES; a customer's schedules pick one (the SaaS Admin may limit which). The card
is a self-contained HTML page in the Cargora look, photographed to a PNG by the browser already on
the servers (Playwright) - the numbers come from the data, never drawn by an AI. The one-line
headline is built from the same numbers.

First template - "erp_coverage": the Productivity & Growth numbers (app/core/erp_job_register.py
coverage): jobs in the ERP, created by Cargora vs typed by hand, by branch and shipment type,
clients never on Cargora, and jobs that reached Cargora.

"job_status" and "branch_scorecard" (2026-12-23): the jobs open in the ERP right now (pending_now -
the latest ERP Job Register read), by the step they wait for, and per branch. They are "as of" the
read, not a period.
"""
from __future__ import annotations

import base64
import html
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Asia/Kolkata"


# ------------------------------------------------------------------ periods

def local_now(tz: str | None = None, now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz or DEFAULT_TZ))


def report_range(frequency: str, run_day: date) -> tuple[date, date, str]:
    """The period a snapshot sent on run_day reports: daily = yesterday, weekly = the 7 days before,
    monthly = the previous calendar month. (from, to, label)."""
    if frequency == "weekly":
        hi = run_day - timedelta(days=1)
        lo = hi - timedelta(days=6)
        return lo, hi, f"{lo.strftime('%d %b')} – {hi.strftime('%d %b %Y')}"
    if frequency == "monthly":
        hi = run_day.replace(day=1) - timedelta(days=1)
        return hi.replace(day=1), hi, hi.strftime("%B %Y")
    d = run_day - timedelta(days=1)
    return d, d, f"{d.strftime('%d %b %Y')} (yesterday)"


def cycle(sched, now: datetime | None = None) -> tuple[str, datetime]:
    """(cycle key, the scheduled moment in this cycle) for a schedule, in its own time zone."""
    loc = local_now(sched.timezone, now)
    hh, mm = (int(x) for x in (sched.send_time or "09:00").split(":"))
    if sched.frequency == "weekly":
        wd = sched.weekday if sched.weekday is not None else 0
        day = loc.date() - timedelta(days=loc.weekday()) + timedelta(days=wd)
        key = f"W{day.isocalendar()[0]}-{day.isocalendar()[1]:02d}"
    elif sched.frequency == "monthly":
        day = loc.date().replace(day=min(max(sched.monthday or 1, 1), 28))
        key = f"M{day:%Y-%m}"
    else:
        day = loc.date()
        key = f"D{day:%Y-%m-%d}"
    return key, datetime.combine(day, time(hh, mm), tzinfo=ZoneInfo(sched.timezone or DEFAULT_TZ))


def is_due(sched, now: datetime | None = None) -> str | None:
    """The cycle key when the schedule should run now (its moment has passed in this cycle and it has
    not run for it - so a missed run is caught up ONCE, never twice); else None."""
    if not sched.active:
        return None
    key, moment = cycle(sched, now)
    if sched.last_period == key:
        return None
    return key if (now or datetime.now(timezone.utc)) >= moment else None


def mark_started_cycle(sched, now: datetime | None = None) -> None:
    """A new / changed schedule whose moment already passed today does not fire at once."""
    key, moment = cycle(sched, now)
    if (now or datetime.now(timezone.utc)) >= moment:
        sched.last_period = key


# ------------------------------------------------------------------ data

def coverage_data(db, tenant_id: str, lo: date, hi: date) -> dict:
    from app.core import erp_job_register as reg

    d = reg.coverage(db, tenant_id, lo, hi)
    total, ours = d.get("total") or 0, d.get("cargora") or 0
    hand = total - ours
    pct = round(ours * 100 / total) if total else 0
    return {
        "total": total, "cargora": ours, "hand": hand, "pct": pct, "hand_pct": (100 - pct) if total else 0,
        "clients_never": d.get("clients_never") or 0, "clients_total": d.get("clients_total") or 0,
        "reached": d.get("cargora_received") or 0,
        "by_branch": [{"name": r["name"], "cargora": r["cargora"], "hand": r["gap"], "total": r["erp"]} for r in d.get("by_branch") or []][:6],
        "by_stream": [{"name": r["name"], "cargora": r["cargora"], "hand": r["gap"], "total": r["erp"]} for r in d.get("by_stream") or []][:6],
    }


def coverage_headline(d: dict) -> str:
    """Built from the numbers themselves, so it can never disagree with the card."""
    if not d["total"]:
        return "No jobs in the ERP for this period."
    return (f"Cargora created {d['cargora']} of {d['total']} jobs in the ERP ({d['pct']}%); "
            f"{d['hand']} were typed by hand.")


# How far before the latest ERP read a row still counts as "in the latest read": the robot reads the
# Pending Jobs report early morning and may top up later the same day.
LATEST_READ_SPAN = timedelta(hours=20)


def pending_now(db, tenant_id: str) -> dict:
    """The jobs open in the ERP right now: the ERP Job Register rows the latest read saw in the
    Pending Jobs report. A row the latest read did not see has left the list (or fell out of the
    robot's read window) and is not counted. Independent of the schedule's period - "as of" the read."""
    from app.models.erp_job_register import ErpJobRegister as R

    last = (db.query(R.last_seen_at).filter(R.tenant_id == tenant_id, R.last_seen_at.isnot(None))
            .order_by(R.last_seen_at.desc()).limit(1).scalar())
    empty = {"total": 0, "imports": 0, "exports": 0, "cargora": 0, "pct": 0, "branches": 0, "aged": 0,
             "import_steps": [], "export_steps": [], "steps": [], "by_branch": [], "label": ""}
    if last is None:
        return empty
    rows = (db.query(R.branch, R.job_type, R.pending_for, R.cargora_job_id, R.job_date)
            .filter(R.tenant_id == tenant_id, R.last_seen_at >= last - LATEST_READ_SPAN,
                    R.report != "completed").all())
    return summarise_pending(rows, last)


def summarise_pending(rows, last: datetime) -> dict:
    """(branch, job_type, pending_for, cargora_job_id, job_date) rows -> the two snapshots' numbers."""
    from collections import Counter, defaultdict

    as_of = local_now(now=last if last.tzinfo else last.replace(tzinfo=timezone.utc))
    today = as_of.date()
    steps, imp, exp = Counter(), Counter(), Counter()
    br = defaultdict(lambda: {"total": 0, "cargora": 0, "steps": Counter()})
    aged = 0
    for branch, job_type, step, cj, jd in rows:
        step = (step or "").strip() or "Not given"
        steps[step] += 1
        (exp if (job_type or "").lower().startswith("exp") else imp)[step] += 1
        b = br[(branch or "").strip() or "Other"]
        b["total"] += 1
        b["cargora"] += 1 if cj else 0
        b["steps"][step] += 1
        if jd and (today - jd).days >= 5:
            aged += 1
    total = len(rows)
    ours = sum(b["cargora"] for b in br.values())
    by_branch = []
    for name, b in sorted(br.items(), key=lambda kv: -kv[1]["total"]):
        top, n = b["steps"].most_common(1)[0]
        by_branch.append({"name": name, "total": b["total"], "cargora": b["cargora"],
                          "pct": round(b["cargora"] * 100 / b["total"]), "top_step": top, "top_n": n})
    return {
        "total": total, "imports": sum(imp.values()), "exports": sum(exp.values()),
        "cargora": ours, "pct": round(ours * 100 / total) if total else 0,
        "branches": len(by_branch), "aged": aged,
        "import_steps": imp.most_common(), "export_steps": exp.most_common(), "steps": steps.most_common(),
        "by_branch": by_branch,
        "label": f"As of {as_of:%d %b %Y, %I:%M %p}".replace(", 0", ", ") + " (ERP read)",
    }


def job_status_headline(d: dict) -> str:
    if not d["total"]:
        return "No open jobs in the latest ERP read."
    step, n = d["steps"][0]
    return (f"{d['total']} jobs are open in the ERP: {d['imports']} Import, {d['exports']} Export. "
            f"Most are waiting for {step} ({n}).")


def branch_headline(d: dict) -> str:
    if not d["total"]:
        return "No open jobs in the latest ERP read."
    b = d["by_branch"][0]
    return (f"{d['total']} open jobs across {d['branches']} branches; {b['name']} has the most ({b['total']}, "
            f"mostly waiting for {b['top_step']}). Cargora created {d['pct']}%.")


TEMPLATES = {
    "erp_coverage": {
        "name": "Import operations – ERP coverage",
        "description": "Jobs in the ERP, created by Cargora vs typed by hand, by branch and shipment type, "
                       "clients never on Cargora and jobs that reached Cargora (the Productivity & Growth numbers).",
        "data": coverage_data,
        "headline": coverage_headline,
        "card": lambda d: coverage_card(d),  # defined with the card below
    },
    "job_status": {
        "name": "Job Status – where jobs are waiting",
        "description": "Open jobs in the ERP today and the step each is waiting for (Pending for), Import and "
                       "Export, from the latest ERP Job Register read.",
        "data": lambda db, tenant_id, lo, hi: pending_now(db, tenant_id),
        "headline": lambda d: job_status_headline(d),
        "card": lambda d: job_status_card(d),
    },
    "branch_scorecard": {
        "name": "Branch scorecard – open jobs",
        "description": "Per branch: open jobs in the ERP, the step most of them wait for, and the share Cargora "
                       "created, from the latest ERP Job Register read.",
        "data": lambda db, tenant_id, lo, hi: pending_now(db, tenant_id),
        "headline": lambda d: branch_headline(d),
        "card": lambda d: branch_card(d),
    },
}


def templates_for(settings) -> list[str]:
    allowed = (settings.templates if settings is not None else None) or list(TEMPLATES)
    return [k for k in TEMPLATES if k in allowed]


# ------------------------------------------------------------------ the card
#
# Every snapshot uses ONE layout (2026-12-23, the "Shipment Delay Report" look): logo | title, date,
# company; three number tiles; two panels; an "Action required" list. A template supplies only its
# pieces (TEMPLATES[...]["card"] -> dict), so a new snapshot is its data + those pieces.

_INK, _BRAND, _CYAN, _ACCENT, _MUTED = "#1e1b4b", "#3730a3", "#0891b2", "#f97316", "#64748b"
TONES = {  # tile background, number colour
    "blue": ("#eef2ff", "#3730a3"), "green": ("#ecfdf5", "#047857"), "orange": ("#fff7ed", "#c2410c"),
    "red": ("#fef2f2", "#b91c1c"), "violet": ("#f5f3ff", "#6d28d9"), "cyan": ("#ecfeff", "#0e7490"),
}
# WhatsApp shows a picture at the phone's width: the card is laid out one column at 600 CSS px with
# phone-size text, then drawn at 1.8x -> 1080 px wide, portrait (2026-12-23).
CARD_WIDTH = 600
PHONE_SCALE = 1.8
# WhatsApp full screen, portrait 9:16: every picture is exactly this size, nothing cropped.
OUT_W, OUT_H = 1080, 1920
CARD_HEIGHT = round(OUT_H / PHONE_SCALE)
SERIES = ["#3730a3", "#f97316", "#0891b2", "#a855f7", "#10b981", "#94a3b8"]


def _mark_data_uri() -> str:
    p = Path(__file__).resolve().parents[3] / "frontend" / "public" / "brand" / "cargora-mark.png"
    try:
        return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
    except OSError:
        return ""


def tile(label: str, value, sub: str = "", tone: str = "blue") -> dict:
    return {"label": label, "value": value, "sub": sub, "tone": tone}


def donut(parts: list[tuple[str, int]], centre_value, centre_label: str) -> str:
    """A ring chart with its legend (name, count, %)."""
    total = sum(v for _, v in parts) or 1
    stops, at, legend = [], 0.0, []
    for i, (name, v) in enumerate(parts):
        c = SERIES[i % len(SERIES)]
        pct = v * 100 / total
        stops.append(f"{c} {at:.2f}% {at + pct:.2f}%")
        at += pct
        legend.append(f'<div class="lg"><i style="background:{c}"></i><span>{html.escape(name)}</span>'
                      f'<b>{v}</b><em>{round(pct)}%</em></div>')
    ring = f"conic-gradient({', '.join(stops)})" if stops else "#e2e8f0"
    return (f'<div class="donut"><div class="ring" style="background:{ring}"><div class="hole">'
            f'<b>{html.escape(str(centre_value))}</b><span>{html.escape(centre_label)}</span></div></div>'
            f'<div class="legend">{"".join(legend)}</div></div>')


def bars(rows: list[tuple[str, int]], tone: str = "#3730a3", suffix: str = "") -> str:
    """Name, count, a bar sized to the biggest."""
    if not rows:
        return '<p class="none">Nothing in this period</p>'
    top = max(v for _, v in rows) or 1
    return "".join(
        f'<div class="bar"><span class="bn">{html.escape(n)}</span><b>{v}{suffix}</b>'
        f'<div class="bt"><div style="width:{max(v * 100 / top, 2):.1f}%;background:{tone}"></div></div></div>'
        for n, v in rows)


_ICON = {  # Lucide paths, drawn in the picture only
    "clock": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/>'
                '<line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    "building": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01M16 6h.01M12 6h.01M12 10h.01M12 14h.01M16 10h.01M16 14h.01M8 10h.01M8 14h.01"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/>'
             '<path d="M12 9v4"/><path d="M12 17h.01"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M7 16l4-4 4 4 5-6"/>',
}


def _svg(name: str, color: str, size: int = 34) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">{_ICON[name]}</svg>')


def card_html(*, title: str, tenant_name: str, period_label: str, tiles: list[dict], panels: list[tuple[str, str]],
              actions: list[str], headline: str = "", icon: str = "chart") -> str:
    """The one snapshot layout. `panels` are (heading, inner html); `actions` are short lines - a
    leading number in **double stars** is shown bold."""
    mark = _mark_data_uri()
    e = html.escape

    def act(line: str) -> str:
        parts = e(line).split("**")
        return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))

    tile_html = "".join(
        f'<div class="tile" style="background:{TONES.get(t["tone"], TONES["blue"])[0]}">'
        f'<div class="tl">{e(t["label"])}</div>'
        f'<div class="tv" style="color:{TONES.get(t["tone"], TONES["blue"])[1]}">{e(str(t["value"]))}</div>'
        + (f'<div class="ts">{e(t["sub"])}</div>' if t.get("sub") else "") + '</div>' for t in tiles[:3])
    panel_html = "".join(f'<div class="panel"><h3>{e(h)}</h3>{body}</div>' for h, body in panels[:2])
    act_html = ("" if not actions else
                f'<div class="act"><h3>{_svg("alert", "#b91c1c", 22)}Action required</h3><ul>'
                + "".join(f"<li>{act(a)}</li>" for a in actions[:4]) + "</ul></div>")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#ffffff;color:{_INK}}}
#card{{width:{CARD_WIDTH}px;min-height:{CARD_HEIGHT}px;padding:26px 24px 18px;background:#ffffff;display:flex;flex-direction:column}}
.brand{{display:flex;align-items:center;gap:9px;font-size:24px;font-weight:800;letter-spacing:-.5px}}
.brand img{{height:34px}}
.ttl{{margin-top:16px;padding-bottom:16px;border-bottom:2px solid #eef2f7}}
.ttl b{{display:flex;align-items:center;gap:9px;font-size:30px;font-weight:800;letter-spacing:-.5px;line-height:1.15}}
.meta{{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:9px;font-size:17px;color:#334155}}
.meta span{{display:flex;align-items:center;gap:6px}}
.head{{margin:16px 0 2px;font-size:19px;line-height:1.4;font-weight:600;color:#1e293b}}
.tiles{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:16px 0}}
.tile{{border-radius:18px;padding:14px 14px 13px}}
.tl{{font-size:15px;font-weight:700;color:#334155;line-height:1.2}}
.tv{{font-size:38px;font-weight:800;margin-top:5px;letter-spacing:-1px;line-height:1.05}}
.ts{{font-size:14px;color:{_MUTED};margin-top:3px;font-weight:600}}
.panels{{display:grid;grid-template-columns:1fr;gap:12px}}
.panel{{border:2px solid #eef2f7;border-radius:18px;padding:16px 18px}}
.panel h3{{font-size:20px;font-weight:800;margin-bottom:12px}}
.donut{{display:flex;align-items:center;gap:20px}}
.ring{{width:150px;height:150px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex:none}}
.hole{{width:92px;height:92px;border-radius:50%;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center}}
.hole b{{font-size:30px;font-weight:800;line-height:1}} .hole span{{font-size:14px;color:{_MUTED};font-weight:600}}
.legend{{flex:1}}
.lg{{display:grid;grid-template-columns:18px 1fr auto 52px;align-items:center;gap:8px;font-size:18px;padding:8px 0;border-bottom:1px solid #f1f5f9}}
.lg i{{width:15px;height:15px;border-radius:4px;display:block}} .lg b{{text-align:right}} .lg em{{font-style:normal;font-weight:800;text-align:right}}
.bar{{display:grid;grid-template-columns:190px 56px 1fr;align-items:center;gap:10px;font-size:18px;margin:10px 0}}
.bn{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .bar b{{text-align:right}}
.bt{{height:16px;background:#eef2f7;border-radius:999px;overflow:hidden}} .bt div{{height:100%;border-radius:999px}}
.none{{color:{_MUTED};font-size:17px}}
.tbl{{width:100%;border-collapse:collapse;font-size:17px}}
.tbl th{{text-align:right;font-size:14px;color:{_MUTED};font-weight:700;padding:0 0 8px 8px}}
.tbl td{{text-align:right;padding:8px 0 8px 8px;border-top:1px solid #f1f5f9;font-weight:600}}
.tbl th:first-child,.tbl td:first-child{{text-align:left;padding-left:0;font-weight:800}}
.tbl th:nth-child(2),.tbl td:nth-child(2){{text-align:left}}
.act{{margin-top:12px;background:#fef2f2;border:2px solid #fecaca;border-radius:18px;padding:14px 18px}}
.act h3{{display:flex;align-items:center;gap:8px;font-size:21px;font-weight:800;color:#991b1b;margin-bottom:4px}}
.act ul{{list-style:none}}
.act li{{font-size:18px;line-height:1.35;padding:8px 0 8px 20px;position:relative;border-bottom:1px solid #fde2e2;color:#1f2937}}
.act li:last-child{{border-bottom:none}}
.act li:before{{content:"";position:absolute;left:0;top:16px;width:9px;height:9px;border-radius:50%;background:#ef4444}}
.foot{{margin-top:auto;padding-top:14px;text-align:center;font-size:12px;color:#94a3b8}}
</style></head><body><div id="card">
<div class="brand">{f'<img src="{mark}">' if mark else ''}Cargora</div>
<div class="ttl"><b>{_svg(icon, "#ef4444", 30)}{e(title or "BI Snapshot")}</b>
<div class="meta"><span>{_svg("calendar", "#475569", 18)}{e(period_label)}</span><span>{_svg("building", "#475569", 18)}{e(tenant_name)}</span></div></div>
{f'<div class="head">{e(headline)}</div>' if headline else ''}
<div class="tiles">{tile_html}</div>
<div class="panels">{panel_html}</div>
{act_html}
<div class="foot">Cargora BI Snapshots · sent automatically · numbers from your ERP and Cargora</div>
</div></body></html>"""


def coverage_card(d: dict) -> dict:
    """ERP coverage's pieces for the one layout."""
    by_hand_branch = sorted((r for r in d["by_branch"] if r["hand"]), key=lambda r: -r["hand"])[:2]
    actions = []
    for r in by_hand_branch:
        actions.append(f"**{r['hand']} jobs** – typed by hand at {r['name']}")
    if d["clients_never"]:
        actions.append(f"**{d['clients_never']} clients** – never sent through Cargora (of {d['clients_total']})")
    return {
        "icon": "chart",
        "tiles": [tile("Jobs in ERP", d["total"], "this period", "blue"),
                  tile("By Cargora", d["cargora"], f"{d['pct']}% of jobs", "green"),
                  tile("Typed by hand", d["hand"], f"{d['hand_pct']}% of jobs", "orange")],
        "panels": [("Who created the jobs", donut([("Cargora", d["cargora"]), ("By hand", d["hand"])], d["total"], "Jobs")),
                   ("Cargora share by Shipment Type",
                    bars([(r["name"], round(r["cargora"] * 100 / r["total"]) if r["total"] else 0)
                          for r in d["by_stream"]], "#10b981", "%"))],
        "actions": actions,
    }


def _top(rows: list[tuple[str, int]], n: int = 6) -> list[tuple[str, int]]:
    """The n biggest; the rest folded into "Others" so a long list never overflows the card."""
    if len(rows) <= n:
        return rows
    return rows[:n - 1] + [("Others", sum(v for _, v in rows[n - 1:]))]


def table(head: list[str], rows: list[list]) -> str:
    """A small table; the first column is the name, the rest are right-aligned numbers / short text."""
    if not rows:
        return '<p class="none">Nothing in this period</p>'
    e = html.escape
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="tbl"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'


def job_status_card(d: dict) -> dict:
    """Job Status: open jobs by the step they wait for, Import and Export."""
    actions = [f"**{n} jobs** – waiting for {step}" for step, n in d["steps"][:3]]
    if d["aged"]:
        actions.append(f"**{d['aged']} jobs** – open 5 days or more")
    return {
        "icon": "clock",
        "tiles": [tile("Open jobs", d["total"], "in the ERP now", "blue"),
                  tile("Import", d["imports"], "open", "cyan"),
                  tile("Export", d["exports"], "open", "orange")],
        "panels": [("Import – waiting for", bars(_top(d["import_steps"]), "#0891b2")),
                   ("Export – waiting for", bars(_top(d["export_steps"]), "#f97316"))],
        "actions": actions,
    }


def branch_card(d: dict) -> dict:
    """Branch scorecard: open jobs per branch, their main waiting step, Cargora's share."""
    rows = d["by_branch"][:8]
    actions = [f"**{b['top_n']} jobs** – {b['name']} waiting for {b['top_step']}"
               for b in sorted(rows, key=lambda b: -b["top_n"])[:2]]
    none = [b for b in rows if not b["cargora"] and b["total"] >= 10]
    if none:
        actions.append(f"**{sum(b['total'] for b in none)} jobs** – none by Cargora at "
                       + ", ".join(b["name"] for b in none[:4]))
    return {
        "icon": "building",
        "tiles": [tile("Branches", d["branches"], "with open jobs", "violet"),
                  tile("Open jobs", d["total"], "in the ERP now", "blue"),
                  tile("By Cargora", d["cargora"], f"{d['pct']}% of open jobs", "green")],
        "panels": [("Open jobs by branch", bars([(b["name"], b["total"]) for b in rows])),
                   ("Where each branch waits",
                    table(["Branch", "Most waiting for", "Waiting", "Cargora"],
                          [[b["name"], b["top_step"], b["top_n"], f"{b['pct']}%"] for b in rows]))],
        "actions": actions,
    }


def coverage_html(d: dict, *, tenant_name: str, title: str, period_label: str, headline: str) -> str:
    c = coverage_card(d)
    return card_html(title=title, tenant_name=tenant_name, period_label=period_label, headline=headline,
                     tiles=c["tiles"], panels=c["panels"], actions=c["actions"], icon=c["icon"])


def render_png(page_html: str, out: Path) -> Path:
    """Photograph the card with the servers' browser (Playwright)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - Playwright's own Chromium not there: the installed Chrome
            browser = p.chromium.launch(headless=True, channel="chrome")
        try:
            # Laid out for a phone (CARD_WIDTH CSS px), drawn at PHONE_SCALE so it is 1080 px wide and sharp.
            page = browser.new_page(viewport={"width": CARD_WIDTH, "height": CARD_HEIGHT}, device_scale_factor=PHONE_SCALE)
            page.set_content(page_html, wait_until="load")
            page.locator("#card").screenshot(path=str(out))
        finally:
            browser.close()
    return fit_portrait(out)


def fit_portrait(path: Path) -> Path:
    """Exactly OUT_W x OUT_H (9:16): a taller card is scaled down to fit - never cropped - and
    centred on white; a shorter one is padded at the bottom."""
    from PIL import Image

    img = Image.open(path).convert("RGB")
    if img.size == (OUT_W, OUT_H):
        return path
    scale = min(OUT_W / img.width, OUT_H / img.height)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    canvas = Image.new("RGB", (OUT_W, OUT_H), (255, 255, 255))
    canvas.paste(img, ((OUT_W - img.width) // 2, 0))
    canvas.save(path, "PNG", optimize=True)
    return path


def build(db, *, tenant_id: str, tenant_name: str, template: str, title: str, frequency: str,
          run_day: date, kind: str):
    """Data -> card -> PNG -> BiRender. Returns (render or None when there is nothing to report, data, label)."""
    from app.core.config import get_settings
    from app.models.bi_whatsapp import BiRender

    t = TEMPLATES[template]
    lo, hi, label = report_range(frequency, run_day)
    d = t["data"](db, tenant_id, lo, hi)
    label = d.get("label") or label  # a "right now" snapshot says when the ERP was read
    if not d["total"]:
        return None, d, label
    headline = t["headline"](d)
    c = t["card"](d)
    page = card_html(title=title, tenant_name=tenant_name, period_label=label, headline=headline,
                     tiles=c["tiles"], panels=c["panels"], actions=c["actions"], icon=c.get("icon", "chart"))
    r = BiRender(tenant_id=tenant_id, kind=kind, period=f"{lo:%Y%m%d}-{hi:%Y%m%d}", file_path="",
                 meta={"template": template, "title": title, "headline": headline, "label": label,
                       "numbers": {k: v for k, v in d.items() if not isinstance(v, list)}})
    db.add(r)
    db.flush()
    folder = Path(get_settings().uploads_dir) / "bi" / "renders" / tenant_id
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{r.id}.png"
    render_png(page, out)
    r.file_path = str(out)
    return r, d, label
