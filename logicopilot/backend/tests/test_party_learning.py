"""ERP importer / branch learned from history: the ERP's final data wins, only clear answers, only
values still in the master list."""
from app.core import party_learning as pl
from app.models.erp_learning import ErpJobSnapshot
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _job(db, t, g, ref, doc, name, branch, *, went_in=True, final=None):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="completed",
            erp_captured={"ERP_Job_No": f"MAA/AI/{ref[-2:]}/26-27"} if went_in else None)
    db.add(j)
    db.commit()
    for label, v in (("Consignee", doc), (pl.NAME_LABEL, name), (pl.BRANCH_LABEL, branch)):
        db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label, corrected_value=v))
    if final:
        db.add(ErpJobSnapshot(tenant_id=t.id, job_id=j.id, kind="final",
                              fields={"job": {pl.NAME_LABEL: final[0], pl.BRANCH_LABEL: final[1]}}))
    db.commit()


def _setup(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Air import", status="approved")
    db.add(g)
    db.commit()
    pl._cache.clear()
    return t, g


def test_learns_party_and_branch_with_the_erp_final_data_winning(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, "J-01", "Masimo Medical Technologies India Pvt Ltd", "MASIMO MEDICAL", "Main Branch",
         final=("MASIMO MEDICAL", "BRANCH 1"))                       # corrected inside the ERP
    _job(db_session, t, g, "J-02", "MASIMO MEDICAL TECHNOLOGIES INDIA PRIVATE LIMITED", "MASIMO MEDICAL", "BRANCH 1")
    _job(db_session, t, g, "J-03", "Masimo Medical Technologies India Pvt. Ltd.", "MASIMO MEDICAL", "BRANCH 1")
    _job(db_session, t, g, "J-04", "Masimo Medical Technologies India Pvt Ltd", "WRONG CO", "X", went_in=False)
    assert pl.learned_party(db_session, t.id, "MASIMO MEDICAL TECHNOLOGIES INDIA PVT LTD") == ("MASIMO MEDICAL", "BRANCH 1", 3)
    assert pl.learned_branch(db_session, t.id, "masimo medical") == ("BRANCH 1", 3)


def test_unclear_history_gives_no_answer(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, "J-11", "Foxconn Technology India", "FOXCONN TECHNOLOGY", "SRIPERUMPUDHUR")
    _job(db_session, t, g, "J-12", "Foxconn Technology India", "FOXCONN TECHNOLOGY", "22")
    assert pl.learned_party(db_session, t.id, "Foxconn Technology India") is None      # 50 / 50
    _job(db_session, t, g, "J-13", "One Off Ltd", "ONE OFF", "B1")
    assert pl.learned_party(db_session, t.id, "One Off Ltd") is None                    # seen once


def test_only_values_still_in_the_master_list():
    opts = [{"value": "MASIMO MEDICAL"}, {"value": "BRANCH 1"}]
    assert pl.in_options("masimo  medical", opts) == "MASIMO MEDICAL"
    assert pl.in_options("MASIMO MEDICAL PVT", opts) is None
