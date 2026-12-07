"""Tracking's own Redis queues (never shared with Cargora's):

  trk:q:<site>          LIST  checks waiting, one queue per site (oldest first)
  trk:qd:<site>:<id>    STR   "already queued" mark (1 h) - a container is queued once per site
  trk:rate:<site>       STR   pacing: one check per site at a time, a short gap between checks (polite)
  trk:scheduler         STR   the one process allowed to schedule (90 s lease)
"""
from __future__ import annotations

import json

QUEUE = "trk:q:{}"
QUEUED = "trk:qd:{}:{}"
RATE = "trk:rate:{}"
LOCK = "trk:scheduler"
GAP_MS = {"icegate": 5000, "ldb": 5000, "dpw": 5000, "citpl": 8000, "adani_kattupalli": 5000, "adani_ennore": 5000}


def enqueue(r, site: str, tc_id: str, mark: str = "") -> bool:
    """mark: what makes a check unique on that site - the container no. for the terminals / LDB (one check
    per box however many lines it carries), the tracked line for ICEGATE."""
    mark = mark or tc_id
    if not r.set(QUEUED.format(site, mark), "1", nx=True, ex=3600):
        return False
    r.lpush(QUEUE.format(site), json.dumps({"site": site, "tc_id": tc_id, "mark": mark}))
    return True


def done(r, site: str, mark: str) -> None:
    r.delete(QUEUED.format(site, mark))


def take(r, sites: list[str], timeout: int = 5) -> dict | None:
    got = r.brpop([QUEUE.format(x) for x in sites], timeout=timeout)
    return json.loads(got[1]) if got else None


def may_run(r, site: str) -> bool:
    return bool(r.set(RATE.format(site), "1", nx=True, px=GAP_MS.get(site, 5000)))


def put_back(r, job: dict) -> None:
    r.rpush(QUEUE.format(job["site"]), json.dumps(job))


def lead(r, me: str) -> bool:
    if r.set(LOCK, me, nx=True, ex=90):
        return True
    if r.get(LOCK) == me:
        r.expire(LOCK, 90)
        return True
    return False
