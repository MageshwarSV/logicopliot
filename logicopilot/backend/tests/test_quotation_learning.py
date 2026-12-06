"""ERP quotation learned from history (P2) and filled on the job (P3): only quotations a person
picked on jobs that went in (or the ERP's final data, once the learning robot saves it), only clear
answers, only names still in the quotation master."""
from app.core import party_learning as pl
from app.core.importer_suggest import suggest_quotation
from app.core.reference_cache import normalize_key
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_learning import ErpJobSnapshot
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

AIT = "AIT WORLDWIDE LOGISTICS INDIA PRIVATE LIMITED"


def _setup(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Sea import", status="approved")
    db.add(g)
    db.commit()
    f = {}
    for key, label in (("entry", "Erp Entry Name"), ("branch", "branch_name"), ("address", "quotation_address")):
        cf = CustomField(tenant_id=t.id, group_id=g.id, label_name=label, kind="hardcoded")
        db.add(cf)
        db.commit()
        f[key] = cf.id
    for key, m1, m2, v in (("entry", normalize_key(AIT), "", AIT), ("branch", normalize_key(AIT), "", "CHENNAI"),
                           ("branch", normalize_key(AIT), "", "Bangalore"),
                           ("address", AIT, "CHENNAI", "RR Tower, Guindy, Chennai"),
                           ("address", AIT, "Bangalore", "Manyata Tech Park, Bangalore")):
        db.add(Ref(custom_field_id=f[key], match_value_1=m1, match_value_2=m2, match_value_3="", match_value_4="",
                   resolved_value=v))
    db.commit()
    pl._cache.clear()
    return t, g


def _job(db, t, g, ref, forwarder, quotation="", branch="", *, by_person=True, went_in=True, final=None):
    j = Job(tenant_id=t.id, group_id=g.id, reference=ref, status="completed" if went_in else "extracted",
            erp_captured={"ERP_Job_No": f"MAA/SI/{ref[-2:]}/26-27"} if went_in else None)
    db.add(j)
    db.commit()
    db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name="Quotation Name", extracted_value=forwarder))
    for label, v in (("Erp Entry Name", quotation), ("branch_name", branch)):
        if v:
            db.add(JobFieldValue(tenant_id=t.id, job_id=j.id, label_name=label,
                                 **({"corrected_value": v} if by_person else {"extracted_value": v})))
    if final:
        db.add(ErpJobSnapshot(tenant_id=t.id, job_id=j.id, kind="final",
                              fields={"header": {"quotation_name": final[0], "quotation_branch": final[1]}}))
    db.commit()
    return j


def test_learns_only_person_picked_and_erp_final_quotations(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, "J-01", "AIT Worldwide Logistics", AIT, "CHENNAI")
    _job(db_session, t, g, "J-02", "AIT  Worldwide  Logistics.", AIT, "CHENNAI")
    for i in range(3):                                   # automatic picks: may be a guess, not learned
        _job(db_session, t, g, f"J-1{i}", "AIT Worldwide Logistics", "FIRST CUSTOMER", "X", by_person=False)
    q = pl.QUOTATION
    assert pl.learned_party(db_session, t.id, "AIT WORLDWIDE LOGISTICS", q) == (AIT, "CHENNAI", 2)
    # The ERP's final quotation (P1) counts even without a person's pick, and wins over what was sent.
    _job(db_session, t, g, "J-21", "Zeta Freight", "WRONG", "W", by_person=False, final=("ZETA", "MUMBAI"))
    _job(db_session, t, g, "J-22", "Zeta Freight", final=("ZETA", "MUMBAI"), went_in=False)
    assert pl.build(db_session, t.id, fresh=True, spec=q)["by_doc"][pl._norm_doc("Zeta Freight")] == {("ZETA", "MUMBAI"): 2}
    # The importer learning is separate and untouched.
    assert pl.learned_party(db_session, t.id, "AIT WORLDWIDE LOGISTICS") is None


def test_fills_empty_quotation_name_branch_and_address(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, "J-01", "AIT Worldwide Logistics", AIT, "CHENNAI")
    _job(db_session, t, g, "J-02", "AIT Worldwide Logistics", AIT, "CHENNAI")
    new = _job(db_session, t, g, "J-NEW", "AIT Worldwide Logistics", went_in=False)
    filled = suggest_quotation(db_session, new)
    assert len(filled) == 3
    got = {fv.label_name: fv for fv in db_session.query(JobFieldValue).filter(JobFieldValue.job_id == new.id).all()}
    assert got["Erp Entry Name"].extracted_value == AIT and got["Erp Entry Name"].corrected_value is None
    assert got["branch_name"].extracted_value == "CHENNAI"
    assert got["quotation_address"].extracted_value == "RR Tower, Guindy, Chennai"


def test_no_fill_when_unclear_not_in_master_or_already_chosen(db_session):
    t, g = _setup(db_session)
    _job(db_session, t, g, "J-01", "Mixed Forwarder", AIT, "CHENNAI")
    _job(db_session, t, g, "J-02", "Mixed Forwarder", AIT, "Bangalore")
    _job(db_session, t, g, "J-03", "Gone Forwarder", "NOT IN MASTER", "B")
    _job(db_session, t, g, "J-04", "Gone Forwarder", "NOT IN MASTER", "B")
    for ref, fwd in (("J-N1", "Mixed Forwarder"), ("J-N2", "Gone Forwarder")):
        assert suggest_quotation(db_session, _job(db_session, t, g, ref, fwd, went_in=False)) == []
    _job(db_session, t, g, "J-05", "AIT Worldwide Logistics", AIT, "CHENNAI")
    _job(db_session, t, g, "J-06", "AIT Worldwide Logistics", AIT, "CHENNAI")
    pl._cache.clear()
    chosen = _job(db_session, t, g, "J-N3", "AIT Worldwide Logistics", "SOMEONE ELSE", went_in=False)
    assert suggest_quotation(db_session, chosen) == []    # a person's pick stays
