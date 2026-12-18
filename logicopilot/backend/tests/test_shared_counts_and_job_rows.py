"""Bandwidth steps 0-2 (18 Dec 2026): screens refresh every 15-30 s, so their answers are reused.

- Step 0: rows read from the database are counted per screen (app/core/db_load.py).
- Step 1: the badges and the held-mail count are worked out once and shared for 25 s
  (app/core/shared_cache.py); the menu counts held mails instead of fetching the whole list.
- Step 2: a job's Jobs-list row is reused until the job changes (app/core/job_rows.py) - any
  committed change to the job or a row that belongs to it shows on the very next refresh.

The answers must be exactly what they were without any of this. Redis is a small in-memory
stand-in here.
"""
from __future__ import annotations

import pytest
from sqlalchemy import event

from app.core import db_load, job_rows, shared_cache
from app.models.duplicate_email import DuplicateEmail
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user


class FakeRedis:
    def __init__(self):
        self.kv: dict = {}
        self.h: dict = {}

    def get(self, k):
        return self.kv.get(k)

    def set(self, k, v, ex=None):
        self.kv[k] = v

    def mget(self, keys):
        return [self.kv.get(k) for k in keys]

    def incr(self, k):
        self.kv[k] = str(int(self.kv.get(k) or 0) + 1)
        return int(self.kv[k])

    def expire(self, k, s):
        return True

    def hincrby(self, k, f, n):
        d = self.h.setdefault(k, {})
        d[f] = d.get(f, 0) + n

    def hgetall(self, k):
        return dict(self.h.get(k, {}))

    def pipeline(self, transaction=False):
        return _Pipe(self)


class _Pipe:
    def __init__(self, r):
        self.r, self.ops = r, []

    def __getattr__(self, name):
        def call(*a, **k):
            self.ops.append((name, a, k))
            return self
        return call

    def execute(self):
        return [getattr(self.r, n)(*a, **k) for n, a, k in self.ops]


@pytest.fixture()
def redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(shared_cache, "client", lambda: r)
    job_rows.clear()
    yield r
    job_rows.clear()


def _setup(db):
    t = make_tenant(db, name="Rows Tenant")
    g = TemplateGroup(tenant_id=t.id, name="Sea Import", status="approved", mode="Sea Import")
    db.add(g)
    db.commit()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", is_required=True)
    db.add(inv)
    db.commit()
    jobs = []
    for i, status in enumerate(["extracted", "failed", "draft", "extracted"]):
        job = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-R{i}", status=status)
        db.add(job)
        db.commit()
        if i != 3:                                   # JOB-R3 has no invoice: missing documents
            db.add(JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=inv.id,
                               file_path=f"uploads/{i}.pdf"))
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name="HBL No", extracted_value=f"HBL00{i}"))
        db.commit()
        jobs.append(job)
    admin = make_user(db, role=TENANT_ADMIN, tenant=t, email="rows-admin@example.com")
    return t, g, jobs, admin


def _watch(db):
    seen: list[str] = []
    engine = db.get_bind()

    def before(conn, cursor, statement, params, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", before)
    return seen, lambda: event.remove(engine, "before_cursor_execute", before)


def _list(client, **params):
    return {j["reference"]: j for j in client.get("/api/v1/jobs", params=params).json()}


def test_a_refresh_reuses_unchanged_rows_and_shows_a_change_at_once(client, db_session, redis):
    _t, _g, jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    first = _list(client)
    assert first["JOB-R0"]["hbl_no"] == "HBL000"
    seen, stop = _watch(db_session)
    try:
        again = _list(client)
    finally:
        stop()
    assert again == first
    assert not [s for s in seen if "FROM job_field_values" in s]      # nothing re-derived

    fv = db_session.query(JobFieldValue).filter(JobFieldValue.job_id == jobs[0].id).one()
    fv.corrected_value = "HBL999"                                      # an operator's correction
    db_session.commit()
    assert _list(client)["JOB-R0"]["hbl_no"] == "HBL999"               # on the next refresh


def test_a_bulk_update_or_delete_also_counts_as_a_change(client, db_session, redis):
    _t, _g, jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    _list(client)
    db_session.query(JobFieldValue).filter(JobFieldValue.job_id == jobs[1].id).update(
        {JobFieldValue.corrected_value: "HBL777"}, synchronize_session=False)
    db_session.commit()
    assert _list(client)["JOB-R1"]["hbl_no"] == "HBL777"
    db_session.query(JobDocument).filter(JobDocument.job_id == jobs[0].id).delete(synchronize_session=False)
    db_session.commit()
    assert _list(client, category="missing")["JOB-R0"]["reference"] == "JOB-R0"


def test_without_redis_nothing_is_reused_and_the_answers_are_the_same(client, db_session, redis, monkeypatch):
    _t, _g, _jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    with_cache = (_list(client), _list(client, category="new"), _list(client, category="missing"),
                  client.get("/api/v1/jobs/category-counts").json())
    monkeypatch.setattr(shared_cache, "client", lambda: None)
    job_rows.clear()
    without = (_list(client), _list(client, category="new"), _list(client, category="missing"),
               client.get("/api/v1/jobs/category-counts").json())
    assert with_cache == without
    assert set(without[2]) == {"JOB-R3"}                               # the one with no invoice


def test_badges_are_shared_for_a_moment_and_filtered_badges_match_the_old_rule(client, db_session, redis):
    from app.api.v1 import jobs as jobs_api

    t, g, jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    plain = client.get("/api/v1/jobs/category-counts").json()
    seen, stop = _watch(db_session)
    try:
        assert client.get("/api/v1/jobs/category-counts").json() == plain
    finally:
        stop()
    assert not [s for s in seen if "FROM jobs" in s]                   # the shared answer

    params = {"shipment_type": "Sea Import", "status": "Failed"}
    filtered = client.get("/api/v1/jobs/category-counts", params=params).json()
    # the old rule, job by job
    visible = db_session.query(Job).filter(Job.tenant_id == t.id).all()
    old_failed = sum(1 for j in visible if j.status == "failed" and jobs_api._job_passes_extra_filters(
        db_session, j, assigned_to=None, customer=None, status="Failed", shipment_type="Sea Import"))
    assert filtered["failed"] == old_failed


def test_the_held_mail_badge_is_a_count(client, db_session, redis):
    t, g, _jobs, admin = _setup(db_session)
    for i, st in enumerate(["pending", "pending", "archived"]):
        db_session.add(DuplicateEmail(message_id=f"<m{i}@x>", tenant_id=t.id, group_id=g.id,
                                      bl_number=f"BL{i}", status=st))
    db_session.commit()
    assert login(client, admin.email).status_code == 200
    assert client.get("/api/v1/duplicate-emails/count").json() == {"pending": 2}
    assert len(client.get("/api/v1/duplicate-emails").json()) == 2


def test_rows_read_are_counted_per_screen(client, db_session, redis):
    _t, _g, _jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    db_load._maybe_flush(force=True)
    redis.h.clear()
    _list(client)
    db_load._maybe_flush(force=True)
    by_route = {d["route"]: d for d in db_load.read(hours=1)}
    jobs_list = by_route["GET /jobs"]          # the route template (no /api/v1 prefix)
    assert jobs_list["calls"] == 1 and jobs_list["queries"] > 0
    assert jobs_list["cells"] >= jobs_list["rows"]       # rows: Postgres reports them, SQLite does not


def test_a_template_change_shows_on_every_row_at_once(client, db_session, redis):
    _t, g, _jobs, admin = _setup(db_session)
    assert login(client, admin.email).status_code == 200
    assert _list(client)["JOB-R0"]["mode"] == "Sea Import"
    g.mode = "Air Import"                                              # the template's Shipment Type
    db_session.commit()
    assert {r["mode"] for r in _list(client).values()} == {"Air Import"}
