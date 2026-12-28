"""Auto ERP importer branch: the papers come first, and a branch nobody can tell is never guessed
(app/core/auto_erp.py fill_operator_defaults / _paper_importer_branch, 28 Dec 2026).

42 Air Import bills (10-25 Dec) went into the ERP with the branch that importer most often had
(Vestas 9, Juniper BRANCH 5 ...) although the papers' address named another; the Flextronics
Chennai jobs went in as its Bangalore branch, the "first branch" guess. Now:
  1. the papers' GSTIN or address clearly naming ONE branch decides - history does not override it;
  2. otherwise history, the nearest address, the AI - as before;
  3. nothing decides (it would be the first branch): the job is not sent - it is marked Failed
     (code 105) and the operator picks the branch and presses Retry.
Export templates keep the old pick - the exporter's branch is a different question."""
from unittest.mock import patch

from app.core import failure_codes as fc
from app.core.auto_erp import fill_operator_defaults, maybe_auto_submit
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_script import ErpScript
from app.models.job import JobFieldValue
from tests.test_importer_suggest import BRANCHES, NOKIA, _setup, _values

KICK = "app.api.v1.jobs._kick_off_real_erp_submission"
LEARNED = "app.core.party_learning.learned_branch"
BRANCH_LABEL = "ERP Importer Address / Branch Code"
NOWHERE = "Somewhere Else Entirely, Kolkata"


def _ready(db, tenant, group, *, auto=False):
    # 4S keeps one importer list per template (a tenant created from 21 Dec starts on one shared
    # list - app/core/party_master.py); the fixture's rows are template-owned.
    tenant.party_master_scope = "template"
    db.info.pop("party_scope", None)
    db.info.pop("party_owner", None)
    db.add(ErpScript(tenant_id=tenant.id, name="ERP", url="https://erp.example", status="ready",
                     template_ids=[group.id]))
    if auto:
        tenant.auto_erp_allowed = True
        tenant.auto_erp_rules = {group.id: {"enabled": True, "branches": []}}
    db.commit()


def _set(db, job, label, value):
    fv = _values(db, job).get(label)
    if fv is None:
        db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=label, extracted_value=value))
    else:
        fv.extracted_value = value
    db.commit()


def test_the_papers_address_beats_the_learned_branch(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group)
    with patch(LEARNED, return_value=("53", 9)), patch("app.core.auto_erp_match.ai_choose") as ai:
        filled = fill_operator_defaults(db_session, job)
    ai.assert_not_called()
    assert _values(db_session, job)[BRANCH_LABEL].value == "ORAGADAM"
    assert any("the papers" in f for f in filled)


def test_no_clear_address_on_the_papers_history_still_decides(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group)
    _set(db_session, job, "Consignee Address", NOWHERE)
    with patch(LEARNED, return_value=("53", 9)):
        filled = fill_operator_defaults(db_session, job)
    assert _values(db_session, job)[BRANCH_LABEL].value == "53"
    assert any("learned" in f for f in filled)


def test_a_gstin_on_the_papers_that_only_one_branch_has_decides(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group)
    for r in db_session.query(Ref).filter(Ref.match_value_3 == "INDIA", Ref.match_value_1 == NOKIA).all():
        if r.resolved_value in BRANCHES.values():
            r.gstin = "06AAACN1234A1Z5" if r.match_value_2 == "83" else "33AAACN1234A1Z5"
    db_session.commit()
    _set(db_session, job, "Consignee Address", NOWHERE)
    _set(db_session, job, "Consignee GSTIN", "06AAACN1234A1Z5")
    with patch(LEARNED, return_value=("53", 9)):
        filled = fill_operator_defaults(db_session, job)
    assert _values(db_session, job)[BRANCH_LABEL].value == "83"
    assert any("GSTIN" in f for f in filled)


def test_nothing_decides_the_branch_is_left_empty_and_reported(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group)
    _set(db_session, job, "Consignee Address", NOWHERE)
    unsure: list = []
    with patch(LEARNED, return_value=None), patch("app.core.auto_erp_match.ai_choose", return_value=None):
        fill_operator_defaults(db_session, job, unsure=unsure)
    fv = _values(db_session, job).get(BRANCH_LABEL)
    assert fv is None or not (fv.value or "").strip()          # never the first branch
    assert len(unsure) == 1 and unsure[0][0] == BRANCH_LABEL
    assert "6 branches" in unsure[0][1] and "Kolkata" in unsure[0][1]


def test_auto_erp_marks_it_failed_and_does_not_send_it(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group, auto=True)
    _set(db_session, job, "Consignee Address", NOWHERE)
    with patch(LEARNED, return_value=None), patch("app.core.auto_erp_match.ai_choose", return_value=None), \
            patch(KICK) as kick:
        assert maybe_auto_submit(db_session, job) is False
    kick.assert_not_called()
    assert job.gk2_status == "failed" and job.erp_status == "error" and job.erp_failed_at is not None
    assert job.auto_erp_submitted is True and job.gk2_skipped is True      # Retry is allowed
    assert "Importer branch not found on the papers" in job.erp_reason
    assert "press Retry" in job.erp_reason and "Held before the ERP" in job.auto_erp_note
    fv = _values(db_session, job).get(BRANCH_LABEL)
    assert fv is None or not (fv.value or "").strip()          # not filled by "most used" either
    assert fc.classify(job.erp_reason) == "importer_branch_unclear"
    assert fc.number("importer_branch_unclear") == 105
    # Never sent a second time by itself.
    with patch(KICK) as kick:
        assert maybe_auto_submit(db_session, job) is False
    kick.assert_not_called()


def test_auto_erp_with_a_clear_branch_still_goes_straight_in(db_session):
    tenant, group, job = _setup(db_session)
    _ready(db_session, tenant, group, auto=True)
    with patch(LEARNED, return_value=("53", 9)), patch(KICK) as kick:
        assert maybe_auto_submit(db_session, job) is True
    kick.assert_called_once()
    assert job.gk2_status != "failed" and not job.erp_reason
    assert _values(db_session, job)[BRANCH_LABEL].value == "ORAGADAM"


def test_export_template_keeps_the_old_pick(db_session):
    tenant, group, job = _setup(db_session)
    group.mode = "Air Export"
    db_session.commit()
    _ready(db_session, tenant, group)
    _set(db_session, job, "Consignee Address", NOWHERE)
    unsure: list = []
    with patch(LEARNED, return_value=None), patch("app.core.auto_erp_match.ai_choose", return_value=None):
        filled = fill_operator_defaults(db_session, job, unsure=unsure)
    assert unsure == []
    assert (_values(db_session, job)[BRANCH_LABEL].value or "").strip()
    assert any("first branch" in f for f in filled)
