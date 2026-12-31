"""Auto number: a branch's own next number goes into the empty consignment number - once per job, never twice,
never over a number a person typed or the paper prints, and not at all until it is switched on."""
from app.core import auto_number as an
from app.models.auto_number import AutoNumberIssue, AutoNumberSeries
from app.models.field_mark import FieldMark
from app.models.job import Job, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

NO, BR = "Consignment No", "Branch"


def _world(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Road", status="approved", mode="Road Export")
    db.add(g)
    db.commit()
    d = TemplateDocument(tenant_id=t.id, group_id=g.id, name="INVOICE", doc_type="Invoice", order_index=0)
    db.add(d)
    db.commit()
    for label in (NO, BR):
        db.add(FieldMark(tenant_id=t.id, document_id=d.id, label_name=label, page_number=1, x=0, y=0, width=0.1, height=0.1))
    db.commit()
    return t, g, d


def _series(db, g, branch, next_no, **kw):
    s = AutoNumberSeries(tenant_id=g.tenant_id, group_id=g.id, field_label=NO, by_label=BR, by_value=branch,
                         next_no=next_no, **{"pad_width": 5, "is_active": True, **kw})
    db.add(s)
    db.commit()
    return s


def _job(db, g, ref, branch, number=None):
    j = Job(tenant_id=g.tenant_id, group_id=g.id, reference=ref, status="extracted")
    db.add(j)
    db.commit()
    for label, v in ((NO, number), (BR, branch)):
        db.add(JobFieldValue(tenant_id=g.tenant_id, job_id=j.id, label_name=label, extracted_value=v))
    db.commit()
    return j


def _box(db, j, label=NO):
    return db.query(JobFieldValue).filter_by(job_id=j.id, label_name=label).one()


def _run(db, j):
    an.safe_apply(db, j)
    db.commit()
    return _box(db, j).value


def test_each_branch_counts_on_its_own_and_a_job_keeps_its_number(db_session):
    db = db_session
    _, g, _d = _world(db)
    a, y = _series(db, g, "ATHIPATTU", 139), _series(db, g, "YERRAGUNTLA", 289)
    j1, j2, j3 = _job(db, g, "J1", "Athipattu "), _job(db, g, "J2", "ATHIPATTU", ""), _job(db, g, "J3", "YERRAGUNTLA")
    assert [_run(db, j) for j in (j1, j2, j3)] == ["00139", "00140", "00289"]
    # Read again: the box is new and empty, the number is the same one.
    box = _box(db, j1)
    box.extracted_value, box.value_source = None, None
    db.commit()
    assert _run(db, j1) == "00139"
    assert (a.next_no, y.next_no) == (141, 290)


def test_a_printed_or_typed_number_and_another_branch_are_left_alone(db_session):
    db = db_session
    _, g, _d = _world(db)
    s = _series(db, g, "ATHIPATTU", 139)
    assert _run(db, _job(db, g, "J1", "ATHIPATTU", "17723")) == "17723"
    assert _run(db, _job(db, g, "J2", "ARAKKONAM")) is None
    typed = _job(db, g, "J3", "ATHIPATTU")
    _box(db, typed).corrected_value = "555"
    db.commit()
    s.only_when_empty = False
    db.commit()
    assert _run(db, typed) == "555"
    assert db.query(AutoNumberIssue).count() == 0
    # "Always": the series replaces what was read.
    assert _run(db, _job(db, g, "J4", "ATHIPATTU", "17723")) == "00139"


def test_switched_off_does_nothing(db_session):
    db = db_session
    _, g, _d = _world(db)
    s = _series(db, g, "ATHIPATTU", 139, is_active=False)
    assert _run(db, _job(db, g, "J1", "ATHIPATTU")) is None
    assert s.next_no == 139


def test_a_number_is_never_given_twice_even_when_the_counter_is_set_back_or_the_job_deleted(db_session):
    db = db_session
    _, g, _d = _world(db)
    s = _series(db, g, "ATHIPATTU", 139)
    j1 = _job(db, g, "J1", "ATHIPATTU")
    assert _run(db, j1) == "00139"
    db.query(JobFieldValue).filter_by(job_id=j1.id).delete()
    db.query(Job).filter_by(id=j1.id).delete()
    s.next_no = 139
    db.commit()
    assert _run(db, _job(db, g, "J2", "ATHIPATTU")) == "00140"


def test_a_failure_never_reaches_the_extraction(db_session, monkeypatch):
    db = db_session
    _, g, _d = _world(db)
    _series(db, g, "ATHIPATTU", 139)
    j = _job(db, g, "J1", "ATHIPATTU")

    def broken(*_a):
        raise RuntimeError("no")
    monkeypatch.setattr(an, "_take", broken)
    assert an.safe_apply(db, j) == 0
    db.commit()
    assert _box(db, j).value is None


def test_the_number_follows_the_branch_the_operator_picks(client, db_session):
    db = db_session
    t, g, _d = _world(db)
    _series(db, g, "ATHIPATTU", 139)
    _series(db, g, "YERRAGUNTLA", 289)
    make_user(db, email="sa@x.com", role=SUPER_ADMIN)
    login(client, "sa@x.com")
    j = _job(db, g, "J1", None)
    branch = _box(db, j, BR).id
    for picked, number in (("ATHIPATTU", "00139"), ("YERRAGUNTLA", "00289"), ("ATHIPATTU", "00139"), ("ARAKKONAM", "")):
        r = client.patch(f"/api/v1/job-field-values/{branch}", json={"corrected_value": picked})
        assert r.status_code == 200, r.text
        db.expire_all()
        assert _box(db, j).value == number


def test_settings_only_for_a_super_admin_and_checked(client, db_session):
    db = db_session
    t, g, _d = _world(db)
    make_user(db, email="sa@x.com", role=SUPER_ADMIN)
    make_user(db, email="ta@x.com", role=TENANT_ADMIN, tenant=t)
    url = f"/api/v1/onboarding/template/groups/{g.id}/auto-numbers"
    body = {"field_label": NO, "by_label": BR, "by_value": "ATHIPATTU", "pad_width": 5, "next_no": 139}
    login(client, "ta@x.com")
    assert client.get(url).status_code == 403 and client.post(url, json=body).status_code == 403
    login(client, "sa@x.com")
    made = client.post(url, json=body)
    assert made.status_code == 200, made.text
    s = made.json()
    assert (s["is_active"], s["next_text"], s["given"]) == (False, "00139", 0)
    assert client.post(url, json=body).status_code == 409
    assert client.post(url, json={**body, "field_label": "Nothing"}).status_code == 422
    assert client.post(url, json={**body, "by_value": " "}).status_code == 422
    one = f"/api/v1/onboarding/template/auto-numbers/{s['id']}"
    assert client.put(one, json={**body, "is_active": True}).json()["is_active"] is True
    assert _run(db, _job(db, g, "J1", "ATHIPATTU")) == "00139"
    assert client.delete(one).status_code == 409
    other = client.post(url, json={**body, "by_value": "POTTANERI"}).json()
    assert client.delete(f"/api/v1/onboarding/template/auto-numbers/{other['id']}").status_code == 200
    assert [x["by_value"] for x in client.get(url).json()] == ["ATHIPATTU"]
