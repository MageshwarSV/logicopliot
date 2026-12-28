"""Fixed value skills with conditions (app/core/fixed_value_skills.py, CONDITIONS - 28 Dec 2026).

The rule that asked for it: Flextronics Technologies (INDIA) PRIVATELIMITED, Chennai Air Import -
the importer branch is 33 (33) when the papers say MOOWR / Bonded Warehouse, else KANCHIPURAM 19.
Two skills: "always KANCHIPURAM 19" and "33 (33) when the Consignee Address contains MOOW|BONDED
WAREHOUSE", both only when the ERP importer name contains (INDIA) PRIVATELIMITED - the "(I) PVT
LTD." name (the same client key) has no branch 19."""
from datetime import datetime, timezone
from unittest.mock import patch



from app.core import fixed_value_skills as fvs
from app.core.auto_erp import maybe_auto_submit
from app.core.skill_party import client_key
from app.models.fixed_value_skill import FixedValueSkill
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from app.models.user import TENANT_ADMIN
from tests.conftest import login, make_tenant, make_user

BR = "ERP Importer Address / Branch Code"
NAME = "ERP Consignee Name"
FLEX = "FLEXTRONICS TECHNOLOGIES (INDIA) PRIVATELIMITED"
MOOWR_ADDR = "PRIVATE BONDED WAREHOUSE (MOOW PL #03, PH II, SIPCOT IND PARK SANDAVELLORE C VILLAGE 602106"
DTA_ADDR = "(DTA Unit) Plot No.3, Phase II, SIPCOT, Sandavellur C Village, Sriperumbudur 602106"
ONLY_INDIA = {"field": NAME, "contains": "(INDIA) PRIVATELIMITED"}


def _world(db):
    tenant = make_tenant(db)
    group = TemplateGroup(tenant_id=tenant.id, name="Air import", status="approved", mode="Air Import",
                          entry_mode="excel")
    db.add(group)
    db.commit()
    return tenant, group


def _job(db, tenant, group, ref, address, erp_name=FLEX, branch_value="KANCHIPURAM"):
    job = Job(tenant_id=tenant.id, group_id=group.id, reference=ref, status="extracted")
    db.add(job)
    db.commit()
    for label, v in (("Consignee", "Flextronics Technologies (India) Pvt Ltd"), ("Consignee Address", address),
                     (NAME, erp_name), (BR, branch_value)):
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=label, extracted_value=v))
    db.commit()
    return job


def _skill(db, tenant, group, value, conditions=None):
    s = FixedValueSkill(tenant_id=tenant.id, group_id=group.id, client=FLEX, client_key=client_key(FLEX),
                        field=BR, value=value, conditions=conditions, status="live",
                        approved_at=datetime.now(timezone.utc))
    db.add(s)
    db.commit()
    return s


def _branch(db, job):
    return db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id, JobFieldValue.label_name == BR,
                                          JobFieldValue.row_index.is_(None)).one().value


def test_contains_ignores_case_spacing_and_punctuation_and_takes_alternatives():
    s = FixedValueSkill(conditions=[{"field": "Consignee Address", "contains": "MOOW|BONDED WAREHOUSE"}])
    for addr in ("Plot 3, Phase II, MOOWR Warehouse, SIPCOT", "Private Bonded Warehouse (MOOWPLOT NO3",
                 "CISCO BONDED WAREHOUSE PLOT NO: 3", "bonded  warehouse, plot 3"):
        assert fvs.conditions_hold(s, {"Consignee Address": addr}), addr
    assert not fvs.conditions_hold(s, {"Consignee Address": DTA_ADDR})
    assert not fvs.conditions_hold(s, {})                                   # no value: does not hold
    assert fvs.conditions_hold(FixedValueSkill(conditions=None), {})        # no conditions: holds
    two = FixedValueSkill(conditions=[ONLY_INDIA, {"field": "Consignee Address", "contains": "MOOW"}])
    assert fvs.conditions_hold(two, {NAME: FLEX, "Consignee Address": MOOWR_ADDR})
    assert not fvs.conditions_hold(two, {NAME: "FLEXTRONICS TECHNOLOGIES (I) PVT LTD.",
                                         "Consignee Address": MOOWR_ADDR})


def test_moowr_jobs_get_33_and_the_others_19_only_for_the_india_privatelimited_name(db_session):
    db = db_session
    tenant, group = _world(db)
    _skill(db, tenant, group, "KANCHIPURAM 19", [ONLY_INDIA])
    _skill(db, tenant, group, "33 (33)", [ONLY_INDIA, {"field": "Consignee Address", "contains": "MOOW|BONDED WAREHOUSE"}])
    moowr = _job(db, tenant, group, "J1", MOOWR_ADDR)
    dta = _job(db, tenant, group, "J2", DTA_ADDR, branch_value="SEZ SRIPERUMBUDUR")
    sez_name = _job(db, tenant, group, "J3", MOOWR_ADDR, erp_name="FLEXTRONICS TECHNOLOGIES (I) PVT LTD.",
                    branch_value="33")
    for j in (moowr, dta, sez_name):
        fvs.apply_to_job(db, j)
    db.commit()
    assert [_branch(db, j) for j in (moowr, dta, sez_name)] == ["33 (33)", "KANCHIPURAM 19", "33"]


def test_the_skill_with_more_conditions_wins_whichever_was_approved_first(db_session):
    """MOOWR rule approved BEFORE the "else 19" rule: still 33 (33) on a MOOWR job - the narrower rule wins,
    not the latest one (both have the importer-name condition, so "has conditions" alone would tie)."""
    db = db_session
    tenant, group = _world(db)
    first = _skill(db, tenant, group, "33 (33)", [ONLY_INDIA, {"field": "Consignee Address", "contains": "MOOW|BONDED WAREHOUSE"}])
    later = _skill(db, tenant, group, "KANCHIPURAM 19", [ONLY_INDIA])
    first.approved_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    db.commit()
    moowr = _job(db, tenant, group, "J1", MOOWR_ADDR)
    dta = _job(db, tenant, group, "J2", DTA_ADDR)
    for j in (moowr, dta):
        fvs.apply_to_job(db, j)
    db.commit()
    assert fvs.specificity(first) > fvs.specificity(later)
    assert [_branch(db, j) for j in (moowr, dta)] == ["33 (33)", "KANCHIPURAM 19"]


def test_save_checks_a_condition_and_an_edit_without_conditions_keeps_them(client, db_session):
    db = db_session
    tenant, group = _world(db)
    job = _job(db, tenant, group, "J1", MOOWR_ADDR)
    make_user(db, role=TENANT_ADMIN, tenant=tenant, email="ta@example.com")
    login(client, "ta@example.com")
    bad = client.post("/api/v1/fixed-value-skills", json={
        "group_id": group.id, "client": FLEX, "field": BR, "value": "33 (33)",
        "conditions": [{"field": "Consignee Address", "contains": ""}]})
    assert bad.status_code == 400
    r = client.post("/api/v1/fixed-value-skills", json={
        "group_id": group.id, "client": FLEX, "field": BR, "value": "33 (33)", "approve": True,
        "conditions": [ONLY_INDIA, {"field": "Consignee Address", "contains": "MOOW|BONDED WAREHOUSE"}]})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert r.json()["jobs_updated"] == 1
    db.expire_all()
    assert _branch(db, job) == "33 (33)"
    r = client.put(f"/api/v1/fixed-value-skills/{sid}", json={
        "group_id": group.id, "client": FLEX, "field": BR, "value": "33 (33)", "note": "MOOWR = bonded unit"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert len(db.get(FixedValueSkill, sid).conditions) == 2
    listed = client.get("/api/v1/fixed-value-skills").json()
    rows = listed if isinstance(listed, list) else (listed.get("skills") or listed.get("items") or [])
    assert any(len(x.get("conditions") or []) == 2 for x in rows)


def test_auto_erp_applies_a_skill_on_the_importer_name_it_has_just_picked(db_session):
    """Auto ERP picks the importer and a branch; the skill whose condition reads that ERP name then
    decides the branch - also one that would have been held as Failed."""
    from tests.test_auto_erp_paper_branch import KICK, LEARNED, NOWHERE, _ready, _set
    from tests.test_importer_suggest import NOKIA, _setup, _values

    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group, auto=True)
    _set(db_session, job, "Consignee Address", NOWHERE)          # nothing on the papers: would be Failed
    db_session.add(FixedValueSkill(tenant_id=tenant.id, group_id=group.id, field=BR, value="53",
                                   conditions=[{"field": NAME, "contains": "NOKIA SOLUTIONS AND NETWORKS INDIA"}],
                                   status="live", approved_at=datetime.now(timezone.utc)))
    db_session.commit()
    with patch(LEARNED, return_value=None), patch("app.core.auto_erp_match.ai_choose", return_value=None), \
            patch(KICK) as kick:
        assert maybe_auto_submit(db_session, job) is True
    kick.assert_called_once()
    v = _values(db_session, job)
    assert v[NAME].value == NOKIA and v[BR].value == "53" and v[BR].value_source == "skill"
    assert job.gk2_status != "failed" and "fixed value skill" in job.auto_erp_note
