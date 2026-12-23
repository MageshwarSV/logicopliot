"""One real BI Snapshot to one person through Cargora's official WhatsApp number (Meta Cloud API).

    cd backend && venv/bin/python -m app.core.bi_cloud --tenant "4S Logistics" --to <number> [--send]

Default is a DRY RUN: the snapshot is built from the tenant's real ERP register numbers
(app/core/bi_snapshots.build - nothing is invented), the PNG is saved, and the numbers, the headline
and the template's body values are printed. Nothing is uploaded or sent.

--send sends it: the picture as the template's header, the values as {{1}}..{{4}}, recorded in
wa_cloud_messages with the tenant (for billing) and a dedupe key (tenant + snapshot + period +
number), so running it again never sends the same snapshot twice. While WHATSAPP_CLOUD_LIVE is false
only numbers in WHATSAPP_TEST_RECIPIENTS can be sent to - refused before anything is uploaded.

A period with no jobs in the ERP is reported and stops: no picture, no message.
The WhatsApp GROUP reports (whatsapp-worker) are separate and not used here.
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app.core import bi_snapshots, wa_cloud

TEMPLATE = "cargora_bi_snapshot"     # the Meta template (header IMAGE, body {{1}}..{{4}})
IMAGE_ONLY = "cargora_bi_snapshot_image"   # header IMAGE, a fixed body line, no values (2026-12-23) - Meta: MARKETING, not used
SHORT = "cargora_bi_snapshot_short"   # header IMAGE, "Your {{1}} report for {{2}} is attached." (UTILITY)


def template() -> str:
    """The template in use on this server (WHATSAPP_BI_TEMPLATE), the text one by default."""
    from app.core.config import get_settings

    return (get_settings().whatsapp_bi_template or "").strip() or TEMPLATE
LANGUAGE = "en"
PURPOSE = "bi_snapshot"


@dataclass
class Snapshot:
    tenant_id: str
    tenant_name: str
    snapshot: str
    period: str = ""
    label: str = ""
    numbers: dict = field(default_factory=dict)
    headline: str = ""
    png: str = ""
    values: list[str] = field(default_factory=list)

    @property
    def has_data(self) -> bool:
        return bool(self.png)


def find_tenant(db: Session, name_or_id: str):
    from app.models.tenant import Tenant

    t = db.get(Tenant, name_or_id)
    if t is None:
        hits = db.query(Tenant).filter(Tenant.name.ilike(f"%{name_or_id}%")).all()
        if len(hits) != 1:
            raise SystemExit(f"Company {name_or_id!r}: {len(hits)} match(es) - give its exact name or id")
        t = hits[0]
    return t


def body_values(title: str, tenant_name: str, label: str, headline: str) -> list[str]:
    """{{1}} report, {{2}} company, {{3}} period, {{4}} summary - one line each, within Meta's limits.
    The short template takes only the report and its date; the picture-only one none."""
    if template() == IMAGE_ONLY:
        return []
    if template() == SHORT:   # {{1}} the snapshot's name, {{2}} its date - "As of" / "(ERP read)" left out
        when = label.removeprefix("As of ").replace(" (ERP read)", "")
        return [wa_cloud.clean_param(title, 60), wa_cloud.clean_param(when, 40)]
    return [wa_cloud.clean_param(title, 80), wa_cloud.clean_param(tenant_name, 80),
            wa_cloud.clean_param(label, 60), wa_cloud.clean_param(headline, 300)]


def make(db: Session, *, tenant, snapshot: str = "erp_coverage", frequency: str = "daily",
         run_day: date | None = None, kind: str = "cloud") -> Snapshot:
    """Build the snapshot from real data. Snapshot.has_data is False when the period has no jobs."""
    t = bi_snapshots.TEMPLATES[snapshot]
    run_day = run_day or bi_snapshots.local_now().date()
    render, d, label = bi_snapshots.build(db, tenant_id=tenant.id, tenant_name=tenant.name, template=snapshot,
                                          title=t["name"], frequency=frequency, run_day=run_day, kind=kind)
    lo, hi, _ = bi_snapshots.report_range(frequency, run_day)
    snap = Snapshot(tenant_id=tenant.id, tenant_name=tenant.name, snapshot=snapshot, period=f"{lo:%Y%m%d}-{hi:%Y%m%d}",
                    label=label, numbers={k: v for k, v in (d or {}).items() if not isinstance(v, list)})
    if render is None:
        return snap
    snap.headline = (render.meta or {}).get("headline") or t["headline"](d)
    snap.png = render.file_path
    snap.values = body_values(t["name"], tenant.name, label, snap.headline)
    return snap


def dedupe_key(snap: Snapshot, to: str, again: int = 0) -> str:
    key = f"bi:{snap.tenant_id}:{snap.snapshot}:{snap.period}:{wa_cloud.digits(to)}"
    return f"{key}:again{again}" if again else key


def send(db: Session, snap: Snapshot, to: str, *, again: int = 0, client=None, sleep=None):
    kw = {"client": client}
    if sleep is not None:
        kw["sleep"] = sleep
    return wa_cloud.send_image_template(db, to=to, template=template(), language=LANGUAGE, image_path=snap.png,
                                        body_values=snap.values, tenant_id=snap.tenant_id, purpose=PURPOSE,
                                        dedupe_key=dedupe_key(snap, to, again), **kw)


def main(argv: list[str] | None = None) -> int:
    import app.db.base  # noqa: F401  (every model registered)
    from app.db.session import SessionLocal

    ap = argparse.ArgumentParser(prog="python -m app.core.bi_cloud", description=__doc__.split("\n\n")[0])
    ap.add_argument("--tenant", required=True, help="company name (or part of it) or id")
    ap.add_argument("--to", required=True, help="the number, with country code")
    ap.add_argument("--snapshot", default="erp_coverage", choices=list(bi_snapshots.TEMPLATES))
    ap.add_argument("--frequency", default="daily", choices=("daily", "weekly", "monthly"),
                    help="daily = yesterday, weekly = the 7 days before, monthly = last month")
    ap.add_argument("--day", help="run as if on this day (YYYY-MM-DD); default today (India time)")
    ap.add_argument("--send", action="store_true", help="really send (default: dry run)")
    ap.add_argument("--again", type=int, default=0, help="send the same snapshot again (a new number each time)")
    a = ap.parse_args(argv)

    db = SessionLocal()
    try:
        tenant = find_tenant(db, a.tenant)
        if a.send:
            try:                 # refuse a number outside the test list before building anything
                wa_cloud._check_recipient(a.to)
            except wa_cloud.WaCloudBlocked as exc:
                print(f"Not sent: {exc}")
                return 1
        run_day = date.fromisoformat(a.day) if a.day else None
        snap = make(db, tenant=tenant, snapshot=a.snapshot, frequency=a.frequency, run_day=run_day,
                    kind="cloud" if a.send else "cloud_dry_run")
        print(f"company      {snap.tenant_name}")
        print(f"snapshot     {bi_snapshots.TEMPLATES[a.snapshot]['name']} ({a.frequency})")
        print(f"period       {snap.label}")
        for k, v in snap.numbers.items():
            print(f"  {k:14} {v}")
        if not snap.has_data:
            db.rollback()
            print("No jobs in the ERP for this period - nothing to report, nothing sent.")
            return 3
        db.commit()
        print(f"headline     {snap.headline}")
        for i, v in enumerate(snap.values, 1):
            print(f"{{{{{i}}}}}        {v}")
        print(f"picture      {snap.png}")
        if not a.send:
            print(f"DRY RUN - nothing uploaded or sent. Add --send to send to {wa_cloud.masked(a.to)}.")
            return 0
        prior = wa_cloud._existing(db, dedupe_key(snap, a.to, a.again))
        if prior is not None:
            print(f"Not sent: this snapshot already went to {wa_cloud.masked(a.to)} (status {prior.status}"
                  + (f", code {prior.error_code}" if prior.error_code else "")
                  + f", message {prior.id}). Use --again {a.again + 1} to send it once more.")
            return 1
        try:
            msg = send(db, snap, a.to, again=a.again)
        except wa_cloud.WaCloudBlocked as exc:
            print(f"Not sent: {exc}")
            return 1
        print(f"{msg.status} to {wa_cloud.masked(msg.to_phone)} after {msg.attempts} attempt(s), message {msg.id}"
              + (f" - {msg.error_title} (code {msg.error_code})" if msg.status == "failed" else ""))
        return 0 if msg.status == "accepted" else 1
    finally:
        db.close()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main(sys.argv[1:]))
