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

_INK, _BRAND, _MUTED = "#09153a", "#2c65eb", "#64748b"   # Cargora logo navy / blue
TONES = {  # tile wash, border, number colour, icon colour - the logo palette (2026-12-23 look)
    "blue": ("#eef3fe", "#d3e0fc", "#1f4fc4", "#2c65eb"),
    "green": ("#ecfaf3", "#c6eedb", "#047857", "#10b981"),
    "orange": ("#fef6ee", "#fbdcc0", "#b35a12", "#f09035"),
    "violet": ("#f4f2ff", "#e0d9fd", "#5b3fd1", "#7c5cf0"),
    "cyan": ("#effafd", "#c6ebf5", "#0b7fa3", "#22a9d1"),
    "red": ("#fef2f2", "#fecaca", "#b91c1c", "#ef4444"),
}
# WhatsApp shows a picture at the phone's width: the card is laid out one column at 600 CSS px with
# phone-size text, then drawn at 1.8x -> 1080 px wide, portrait (2026-12-23).
CARD_WIDTH = 600
PHONE_SCALE = 1.8
# WhatsApp full screen, portrait 9:16: every picture is exactly this size.
OUT_W, OUT_H = 1080, 1920
CARD_HEIGHT = round(OUT_H / PHONE_SCALE)
# In the chat a 9:16 picture is shown cut to about 1080 x 1500 around its middle; the full picture
# only when tapped. So the top and bottom SAFE px (CSS) carry only decoration, and everything that
# matters sits in the band between - shrunk to fit if a snapshot is taller (never cut).
SAFE = 118
BAND = CARD_HEIGHT - 2 * SAFE
SERIES = ["#2c65eb", "#f09035", "#22a9d1", "#7c5cf0", "#10b981", "#94a3b8"]


def _mark_data_uri() -> str:
    p = Path(__file__).resolve().parents[3] / "frontend" / "public" / "brand" / "cargora-mark.png"
    try:
        return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
    except OSError:
        return ""


def tile(label: str, value, sub: str = "", tone: str = "blue", icon: str = "chart") -> dict:
    return {"label": label, "value": value, "sub": sub, "tone": tone, "icon": icon}


def _n(v) -> str:
    return f"{v:,}" if isinstance(v, int) else str(v)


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
                      f'<b>{_n(v)}</b><em>{round(pct)}%</em></div>')
    ring = f"conic-gradient({', '.join(stops)})" if stops else "#e2e8f0"
    return (f'<div class="donut"><div class="ring" style="background:{ring}"><div class="hole">'
            f'<b>{html.escape(_n(centre_value))}</b><span>{html.escape(centre_label)}</span></div></div>'
            f'<div class="legend">{"".join(legend)}</div></div>')


def bars(rows: list[tuple[str, int]], tone: str = _BRAND, suffix: str = "", share: bool = True) -> str:
    """Name, count, a bar sized to the biggest and - unless the values are already % - each row's
    share of the whole in a pill."""
    if not rows:
        return '<p class="none">Nothing in this period</p>'
    top = max(v for _, v in rows) or 1
    whole = sum(v for _, v in rows) or 1
    pill = (lambda v: f'<em>{round(v * 100 / whole)}%</em>') if share and not suffix else (lambda v: "")
    return "".join(
        f'<div class="bar{" s" if share and not suffix else ""}"><span class="bn">{html.escape(n)}</span>'
        f'<b>{_n(v)}{suffix}</b><div class="bt"><div style="width:{max(v * 100 / top, 2):.1f}%;background:{tone}"></div></div>'
        f'{pill(v)}</div>' for n, v in rows)


_ICON = {  # Lucide paths, drawn in the picture only
    "clock": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/>'
                '<line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    "building": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01M16 6h.01M12 6h.01M12 10h.01M12 14h.01M16 10h.01M16 14h.01M8 10h.01M8 14h.01"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/>'
             '<path d="M12 9v4"/><path d="M12 17h.01"/>',
    "chart": '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
    "layers": '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/>'
              '<path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
    "file": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
            '<path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "network": '<rect x="16" y="16" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/>'
               '<rect x="9" y="2" width="6" height="6" rx="1"/><path d="M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3"/><path d="M12 12V8"/>',
    "import": '<path d="M12 17V3"/><path d="m6 11 6 6 6-6"/><path d="M19 21H5"/>',
    "export": '<path d="m18 9-6-6-6 6"/><path d="M12 3v14"/><path d="M5 21h14"/>',
    "list": '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
    "hand": '<path d="M18 11V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2"/><path d="M14 10V4a2 2 0 0 0-2-2a2 2 0 0 0-2 2v2"/>'
            '<path d="M10 10.5V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v8"/>'
            '<path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
    "pie": '<path d="M21 12c.552 0 1.005-.449.95-.998a10 10 0 0 0-8.953-8.951c-.55-.055-.998.398-.998.95v8a1 1 0 0 0 1 1z"/>'
           '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/>',
}


def _svg(name: str, color: str, size: int = 34) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round">{_ICON.get(name, _ICON["chart"])}</svg>')


def table(head: list[str], rows: list[list], pct_col: int | None = None) -> str:
    """A small table; the first column is the name. `pct_col`: a column of "36%" values shown as
    pills - green when above 0."""
    if not rows:
        return '<p class="none">Nothing in this period</p>'
    e = html.escape

    def cell(i, c):
        if i == pct_col:
            on = str(c).strip("%") not in ("0", "")
            return f'<td><span class="pp{" on" if on else ""}">{e(str(c))}</span></td>'
        return f"<td>{e(_n(c))}</td>"
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    tr = "".join("<tr>" + "".join(cell(i, c) for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f'<table class="tbl"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'


_DECOR = f"""<svg class="dtop" viewBox="0 0 600 {SAFE}" preserveAspectRatio="none">
<path d="M330 0 C 420 40, 500 10, 600 52 L600 0 Z" fill="#dbe7fd"/>
<path d="M430 0 C 500 30, 540 18, 600 26 L600 0 Z" fill="#b9e6f4"/></svg>
<svg class="dbot" viewBox="0 0 600 {SAFE}" preserveAspectRatio="none">
<path d="M0 70 C 120 40, 230 96, 380 80 C 470 70, 540 50, 600 58 L600 {SAFE} L0 {SAFE} Z" fill="#e6eefd"/>
<path d="M0 98 C 140 76, 260 112, 600 86 L600 {SAFE} L0 {SAFE} Z" fill="#cddcfb"/>
<path d="M420 {SAFE} C 480 96, 540 80, 600 70 L600 {SAFE} Z" fill="#f7b274"/></svg>"""


def card_html(*, title: str, tenant_name: str, period_label: str, tiles: list[dict], panels: list[tuple],
              actions: list[str], headline: str = "", icon: str = "chart") -> str:
    """The one snapshot layout. `panels` are (heading, inner html[, icon]); `actions` are short
    lines - a leading number in **double stars** is shown bold. `headline` is not drawn (the numbers
    say it); it stays on the render for the Sent log and the message."""
    mark = _mark_data_uri()
    e = html.escape

    def act(line: str) -> str:
        parts = e(line).split("**")
        return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))

    def one_tile(t):
        wash, border, num, ic = TONES.get(t["tone"], TONES["blue"])
        return (f'<div class="tile" style="background:{wash};border-color:{border}">'
                f'<div class="th">{_svg(t.get("icon") or "chart", ic, 26)}<span>{e(t["label"])}</span></div>'
                f'<div class="tv" style="color:{num}">{e(_n(t["value"]))}</div>'
                + (f'<div class="ts">{e(t["sub"])}</div>' if t.get("sub") else "") + '</div>')

    tile_html = "".join(one_tile(t) for t in tiles[:3])
    panel_html = "".join(
        f'<div class="panel"><h3>{_svg(p[2] if len(p) > 2 else "chart", _BRAND, 24)}{e(p[0])}</h3>{p[1]}</div>'
        for p in panels[:2])
    act_html = ("" if not actions else
                f'<div class="act"><h3>{_svg("alert", "#dc2626", 24)}Action required</h3><ul>'
                + "".join(f"<li>{act(a)}</li>" for a in actions[:4]) + "</ul></div>")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#ffffff;color:{_INK}}}
#card{{width:{CARD_WIDTH}px;height:{CARD_HEIGHT}px;position:relative;overflow:hidden;
  background:linear-gradient(180deg,#f3f7ff 0,#ffffff {SAFE + 60}px,#ffffff {CARD_HEIGHT - SAFE - 40}px,#f3f7ff 100%)}}
.dtop{{position:absolute;top:0;left:0;width:100%;height:{SAFE}px}}
.dbot{{position:absolute;bottom:0;left:0;width:100%;height:{SAFE}px}}
#band{{position:absolute;top:{SAFE}px;left:0;width:100%;height:{BAND}px;display:flex;align-items:center;justify-content:center}}
#content{{width:{CARD_WIDTH}px;padding:0 20px}}
.top{{display:flex;align-items:center;gap:12px}}
.brand{{display:flex;align-items:center;gap:8px;font-size:25px;font-weight:800;letter-spacing:-.5px;color:{_INK}}}
.brand img{{height:32px}} .brand i{{font-style:normal;color:{_BRAND}}}
.sep{{width:2px;height:28px;background:#dbe3f0;border-radius:2px}}
.co{{font-size:17px;font-weight:700;color:#1e293b;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.ttl{{display:flex;align-items:center;gap:10px;margin-top:14px}}
.ttl .ic{{width:40px;height:40px;border-radius:12px;background:#eef3fe;display:flex;align-items:center;justify-content:center;flex:none}}
.ttl b{{font-size:27px;font-weight:800;letter-spacing:-.5px;line-height:1.15}}
.meta{{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin-top:9px;font-size:15px;color:#334155}}
.meta span{{display:flex;align-items:center;gap:6px}}
.meta .pill{{background:#eef3fe;color:#1f4fc4;font-weight:700;border-radius:999px;padding:4px 12px}}
.tiles{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0 12px}}
.tile{{border:2px solid;border-radius:18px;padding:12px 12px 11px}}
.th{{display:flex;align-items:center;gap:7px;font-size:14px;font-weight:700;color:#334155;line-height:1.15}}
.th svg{{flex:none}}
.tv{{font-size:36px;font-weight:800;margin-top:6px;letter-spacing:-1px;line-height:1.05}}
.ts{{font-size:13px;color:{_MUTED};margin-top:3px;font-weight:600}}
.panels{{display:grid;grid-template-columns:1fr;gap:10px}}
.panel{{border:2px solid #e8eef8;background:#ffffff;border-radius:18px;padding:13px 16px}}
.panel h3{{display:flex;align-items:center;gap:9px;font-size:19px;font-weight:800;margin-bottom:8px}}
.donut{{display:flex;align-items:center;gap:18px}}
.ring{{width:132px;height:132px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex:none}}
.hole{{width:82px;height:82px;border-radius:50%;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center}}
.hole b{{font-size:26px;font-weight:800;line-height:1}} .hole span{{font-size:13px;color:{_MUTED};font-weight:600}}
.legend{{flex:1}}
.lg{{display:grid;grid-template-columns:16px 1fr auto 48px;align-items:center;gap:8px;font-size:17px;padding:7px 0;border-bottom:1px solid #f1f5f9}}
.lg i{{width:14px;height:14px;border-radius:4px;display:block}} .lg b{{text-align:right}} .lg em{{font-style:normal;font-weight:800;text-align:right}}
.bar{{display:grid;grid-template-columns:178px 58px 1fr;align-items:center;gap:10px;font-size:17px;margin:7px 0}}
.bar.s{{grid-template-columns:196px 54px 1fr 48px}}
.bn{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}} .bar b{{text-align:right}}
.bt{{height:15px;background:#eaf0fb;border-radius:999px;overflow:hidden}} .bt div{{height:100%;border-radius:999px}}
.bar em{{font-style:normal;font-size:13px;font-weight:700;color:#334155;background:#f1f5f9;border-radius:999px;padding:2px 0;text-align:center}}
.none{{color:{_MUTED};font-size:16px}}
.tbl{{width:100%;border-collapse:separate;border-spacing:0;font-size:16px}}
.tbl th{{text-align:right;font-size:13px;color:#334155;font-weight:700;padding:8px 8px;background:#eef3fe}}
.tbl th:first-child{{border-radius:10px 0 0 10px}} .tbl th:last-child{{border-radius:0 10px 10px 0}}
.tbl td{{text-align:right;padding:7px 8px;border-bottom:1px solid #f1f5f9;font-weight:600}}
.tbl tr:last-child td{{border-bottom:none}}
.tbl th:first-child,.tbl td:first-child{{text-align:left;font-weight:800}}
.tbl th:nth-child(2),.tbl td:nth-child(2){{text-align:left}}
.pp{{display:inline-block;min-width:54px;text-align:center;border-radius:999px;padding:2px 8px;background:#f1f5f9;color:#475569;font-weight:800}}
.pp.on{{background:#d9f5e8;color:#047857}}
.act{{margin-top:10px;background:#fff5f5;border:2px solid #fbd5d5;border-radius:18px;padding:12px 16px}}
.act h3{{display:flex;align-items:center;gap:8px;font-size:20px;font-weight:800;color:#b91c1c;margin-bottom:2px}}
.act ul{{list-style:none}}
.act li{{font-size:16px;line-height:1.35;padding:7px 0 7px 20px;position:relative;border-bottom:1px solid #fde2e2;color:#1f2937}}
.act li:last-child{{border-bottom:none}}
.act li:before{{content:"";position:absolute;left:0;top:14px;width:9px;height:9px;border-radius:50%;background:#dc2626}}
.foot{{margin-top:10px;text-align:center;font-size:12px;color:#94a3b8}}
</style></head><body><div id="card">{_DECOR}
<div id="band"><div id="content">
<div class="top"><div class="brand">{f'<img src="{mark}">' if mark else ''}<span>Cargora <i>AI</i></span></div>
<span class="sep"></span><span class="co">{e(tenant_name)}</span></div>
<div class="ttl"><span class="ic">{_svg(icon, _BRAND, 24)}</span><b>{e(title or "BI Snapshot")}</b></div>
<div class="meta"><span>{_svg("calendar", "#475569", 17)}{e(period_label)}</span><span class="pill">{e(tenant_name)}</span></div>
<div class="tiles">{tile_html}</div>
<div class="panels">{panel_html}</div>
{act_html}
<div class="foot">Cargora BI Snapshots · sent automatically · numbers from your ERP and Cargora</div>
</div></div></div>
<script>(function(){{var c=document.getElementById("content");var h=c.scrollHeight;
if(h>{BAND}){{c.style.zoom=({BAND}/h).toFixed(4);}}}})();</script>
</body></html>"""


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
        "tiles": [tile("Jobs in ERP", d["total"], "this period", "blue", "file"),
                  tile("By Cargora", d["cargora"], f"{d['pct']}% of jobs", "green", "layers"),
                  tile("Typed by hand", d["hand"], f"{d['hand_pct']}% of jobs", "orange", "hand")],
        "panels": [("Who created the jobs", donut([("Cargora", d["cargora"]), ("By hand", d["hand"])], d["total"], "Jobs"), "pie"),
                   ("Cargora share by Shipment Type",
                    bars([(r["name"], round(r["cargora"] * 100 / r["total"]) if r["total"] else 0)
                          for r in d["by_stream"]], "#10b981", "%"), "chart")],
        "actions": actions,
    }


def _top(rows: list[tuple[str, int]], n: int = 6) -> list[tuple[str, int]]:
    """The n biggest; the rest folded into "Others" so a long list never overflows the card."""
    if len(rows) <= n:
        return rows
    return rows[:n - 1] + [("Others", sum(v for _, v in rows[n - 1:]))]


def job_status_card(d: dict) -> dict:
    """Job Status: open jobs by the step they wait for, Import and Export."""
    actions = [f"**{n} jobs** – waiting for {step}" for step, n in d["steps"][:3]]
    if d["aged"]:
        actions.append(f"**{d['aged']} jobs** – open 5 days or more")
    return {
        "icon": "clock",
        "tiles": [tile("Open jobs", d["total"], "in the ERP now", "blue", "file"),
                  tile("Import", d["imports"], "open", "cyan", "import"),
                  tile("Export", d["exports"], "open", "orange", "export")],
        "panels": [("Import – waiting for", bars(_top(d["import_steps"]), "#22a9d1"), "import"),
                   ("Export – waiting for", bars(_top(d["export_steps"]), "#f09035"), "export")],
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
        "tiles": [tile("Branches", d["branches"], "with open jobs", "violet", "network"),
                  tile("Open jobs", d["total"], "in the ERP now", "blue", "file"),
                  tile("By Cargora", d["cargora"], f"{d['pct']}% of open jobs", "green", "layers")],
        "panels": [("Open jobs by branch", bars([(b["name"], b["total"]) for b in rows]), "chart"),
                   ("Where each branch waits",
                    table(["Branch", "Most waiting for", "Waiting", "Cargora"],
                          [[b["name"], b["top_step"], b["top_n"], f"{b['pct']}%"] for b in rows], pct_col=3), "list")],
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
