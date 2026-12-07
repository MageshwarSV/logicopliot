"""Pilot report (read-only): is tracking working for a customer?

  python -m tracking.tools.pilot <tenant_id>

Prints each site's last 24 h, whether the worker keeps up, where the customer's shipments came from,
where they are, and what reached the ERP. Changes nothing.
"""
from __future__ import annotations

import sys


def main() -> None:
    from tracking import config, db, health

    config.configure(config.env_value("TRACKING_DATABASE_URL"))
    ok, why = db.ready()
    if not ok:
        sys.exit(why)
    tid = sys.argv[1] if len(sys.argv) > 1 else ""
    with db.session() as s:
        print("Sites, last 24 h")
        for x in health.sites(s):
            print(f"  {x['site']:<17} {x['state']:<5} checks {x['checks']:>4}  found {x['found']:>4}  not yet {x['not_yet']:>4}"
                  f"  errors {x['errors']:>3}  avg {x['avg_seconds']}s  {x['last_error'][:70]}")
        w = health.worker(s)
        print(f"Worker: last check {w['last_check_at']}, active {w['active']}, overdue {w['overdue']}")
        if tid:
            c = health.customer(s, tid)
            print(f"Customer {tid}: {c['shipments']} shipments")
            print(f"  from: {c['by_source']}")
            print(f"  where: {c['by_group']}")
            print(f"  ERP write-back: {c['writebacks']}")
            print(f"  no container no. yet: {c['without_container_no']}, no ERP job no.: {c['without_erp_job_no']}")


if __name__ == "__main__":
    main()
