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


TEMPLATES = {
    "erp_coverage": {
        "name": "Import operations – ERP coverage",
        "description": "Jobs in the ERP, created by Cargora vs typed by hand, by branch and shipment type, "
                       "clients never on Cargora and jobs that reached Cargora (the Productivity & Growth numbers).",
        "data": coverage_data,
        "headline": coverage_headline,
    },
}


def templates_for(settings) -> list[str]:
    allowed = (settings.templates if settings is not None else None) or list(TEMPLATES)
    return [k for k in TEMPLATES if k in allowed]


# ------------------------------------------------------------------ the card

_INK, _BRAND, _CYAN, _ACCENT, _MUTED = "#1e1b4b", "#3730a3", "#0891b2", "#f97316", "#64748b"


def _mark_data_uri() -> str:
    p = Path(__file__).resolve().parents[3] / "frontend" / "public" / "brand" / "cargora-mark.png"
    try:
        return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
    except OSError:
        return ""


def _bars(rows: list[dict]) -> str:
    if not rows:
        return '<p class="none">No jobs</p>'
    top = max(r["total"] for r in rows) or 1
    out = []
    for r in rows:
        w_c = 100 * r["cargora"] / top
        w_h = 100 * r["hand"] / top
        pct = round(r["cargora"] * 100 / r["total"]) if r["total"] else 0
        out.append(
            f'<div class="row"><div class="lbl">{html.escape(r["name"])}</div>'
            f'<div class="track">'
            + (f'<div class="c" style="width:{w_c:.1f}%">{r["cargora"]}</div>' if r["cargora"] else '')
            + (f'<div class="h" style="width:{w_h:.1f}%">{r["hand"]}</div>' if r["hand"] else '')
            + '</div>'
            f'<div class="tot">{r["total"]}</div><div class="pct{" zero" if not pct else ""}">{pct}%</div></div>')
    return "".join(out)


def coverage_html(d: dict, *, tenant_name: str, title: str, period_label: str, headline: str) -> str:
    mark = _mark_data_uri()
    e = html.escape
    tile = lambda label, value, extra="", tone="": (  # noqa: E731
        f'<div class="tile {tone}"><div class="tl">{label}</div><div class="tv">{value}{extra}</div></div>')
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:Inter,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#eef2ff;color:{_INK}}}
#card{{width:1080px;padding:40px;background:#f8fafc}}
.top{{display:flex;justify-content:space-between;align-items:center;background:linear-gradient(120deg,{_BRAND},#4f46e5 60%,{_CYAN});
  color:#fff;border-radius:28px;padding:30px 36px}}
.brand{{display:flex;align-items:center;gap:16px;font-size:34px;font-weight:700}}
.brand img{{height:52px}}
.sub{{font-size:18px;opacity:.85;margin-top:2px;font-weight:500}}
.ttl{{text-align:right}} .ttl b{{font-size:30px;display:block}} .ttl span{{font-size:18px;opacity:.9}}
.meta{{display:flex;justify-content:space-between;margin:26px 4px 18px;font-size:20px;color:{_MUTED}}}
.meta b{{color:{_INK}}}
.head{{background:#fff;border:1px solid #e2e8f0;border-radius:22px;padding:24px 28px;font-size:27px;line-height:1.35;font-weight:600}}
.tiles{{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin:18px 0}}
.tile{{background:#fff;border:1px solid #e2e8f0;border-radius:20px;padding:18px 16px;text-align:center}}
.tile.blue{{background:#eef2ff}} .tile.orange{{background:#fff7ed}} .tile.violet{{background:#f5f3ff}} .tile.green{{background:#ecfdf5}}
.tl{{font-size:17px;color:{_MUTED};font-weight:600;min-height:44px}}
.tv{{font-size:40px;font-weight:800;margin-top:6px}}
.badge{{font-size:18px;font-weight:700;border-radius:999px;padding:3px 10px;margin-left:8px;vertical-align:middle}}
.badge.b{{background:#e0e7ff;color:{_BRAND}}} .badge.o{{background:#ffedd5;color:#c2410c}}
.panels{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
.panel{{background:#fff;border:1px solid #e2e8f0;border-radius:22px;overflow:hidden}}
.panel h3{{background:{_BRAND};color:#fff;font-size:22px;padding:14px 22px}}
.rows{{padding:14px 18px}}
.row{{display:grid;grid-template-columns:120px 1fr 48px 58px;align-items:center;gap:10px;margin:10px 0;font-size:18px}}
.lbl{{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.track{{display:flex;height:26px;background:#f1f5f9;border-radius:8px;overflow:hidden}}
.c{{background:#2563eb;color:#fff;font-size:15px;font-weight:700;display:flex;align-items:center;justify-content:center;min-width:34px}}
.h{{background:repeating-linear-gradient(135deg,{_ACCENT} 0 6px,#fdba74 6px 12px);color:#7c2d12;font-size:15px;font-weight:700;display:flex;align-items:center;justify-content:center;min-width:34px}}
.tot{{text-align:right;font-weight:700}} .pct{{text-align:center;background:#fff7ed;color:#c2410c;border-radius:999px;font-weight:700;font-size:16px;padding:2px 0}}
.pct.zero{{color:{_MUTED}}}
.none{{color:{_MUTED};padding:12px 4px}}
.legend{{display:flex;gap:30px;justify-content:center;margin:18px 0 4px;font-size:18px;color:{_MUTED}}}
.sw{{display:inline-block;width:18px;height:18px;border-radius:5px;vertical-align:-3px;margin-right:8px}}
.foot{{margin-top:18px;text-align:center;font-size:16px;color:{_MUTED}}}
</style></head><body><div id="card">
<div class="top"><div><div class="brand">{f'<img src="{mark}">' if mark else ''}Cargora</div>
<div class="sub">An AI Customs Clearance Workforce</div></div>
<div class="ttl"><b>{e(title or 'BI Snapshot')}</b><span>Your operations at a glance</span></div></div>
<div class="meta"><span><b>{e(tenant_name)}</b></span><span>{e(period_label)}</span></div>
<div class="head">{e(headline)}</div>
<div class="tiles">
{tile("Jobs in ERP", d["total"], tone="blue")}
{tile("Created by Cargora", d["cargora"], f'<span class="badge b">{d["pct"]}%</span>')}
{tile("Typed by hand", d["hand"], f'<span class="badge o">{d["hand_pct"]}%</span>', "orange")}
{tile("Clients never on Cargora", f'{d["clients_never"]} of {d["clients_total"]}', tone="violet")}
{tile("Reached Cargora", d["reached"], tone="green")}
</div>
<div class="panels">
<div class="panel"><h3>By branch</h3><div class="rows">{_bars(d["by_branch"])}</div></div>
<div class="panel"><h3>By shipment type</h3><div class="rows">{_bars(d["by_stream"])}</div></div>
</div>
<div class="legend"><span><i class="sw" style="background:#2563eb"></i>Created by Cargora</span>
<span><i class="sw" style="background:repeating-linear-gradient(135deg,{_ACCENT} 0 4px,#fdba74 4px 8px)"></i>Typed by hand</span></div>
<div class="foot">Cargora BI Snapshots · sent automatically · numbers from your ERP and Cargora</div>
</div></body></html>"""


def render_png(page_html: str, out: Path) -> Path:
    """Photograph the card with the servers' browser (Playwright)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - Playwright's own Chromium not there: the installed Chrome
            browser = p.chromium.launch(headless=True, channel="chrome")
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1400}, device_scale_factor=1)
            page.set_content(page_html, wait_until="load")
            page.locator("#card").screenshot(path=str(out))
        finally:
            browser.close()
    return out


def build(db, *, tenant_id: str, tenant_name: str, template: str, title: str, frequency: str,
          run_day: date, kind: str):
    """Data -> card -> PNG -> BiRender. Returns (render or None when there is nothing to report, data, label)."""
    from app.core.config import get_settings
    from app.models.bi_whatsapp import BiRender

    t = TEMPLATES[template]
    lo, hi, label = report_range(frequency, run_day)
    d = t["data"](db, tenant_id, lo, hi)
    if not d["total"]:
        return None, d, label
    headline = t["headline"](d)
    page = coverage_html(d, tenant_name=tenant_name, title=title, period_label=label, headline=headline)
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
