"""Auto ERP importer when the documents give no sure match (19 Dec 2026, 9 Air Import jobs refused with
branch "NA"): the subject's name, then the nearest real company that HAS a branch - the job still goes in."""
from unittest.mock import patch

from app.core.auto_erp import fill_operator_defaults
from app.core.auto_erp_match import _initials_hit, _related, is_junk, name_from_subject, nearest_names, norm_company
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.email_seen import EmailSeen
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

NAME, BRANCH = "ERP Consignee Name", "ERP Importer Address / Branch Code"


def _opts(*rows):
    return [{"value": n, "match_values": [n, c, None, None]} for n, c in rows]


def test_branch_zero_is_a_real_branch_but_dots_and_na_are_junk():
    assert not is_junk("0")
    assert is_junk(".") and is_junk("NA") and is_junk("")


def test_the_company_is_read_from_the_mail_subject():
    assert name_from_subject("Tomorrow Landing - DHL AWB NO - 5038207392 - AMALGAMTION VALEO") == "AMALGAMTION VALEO"
    assert name_from_subject("22G0590172/ADVANCED STERILIZATION PRODUCTS/HB# 4210236574/MB# 125-20741092/"
                             "ETA: 20-Dec-2026") == "ADVANCED STERILIZATION PRODUCTS"
    # a folded (two-line) subject is one line
    assert name_from_subject("17.12. 26 Landing - DHL AWB No - CARGO - 6780585512 - BH FLUX FORCE\r\n"
                             " PRIVATE LIMITED") == "BH FLUX FORCE PRIVATE LIMITED"
    assert name_from_subject("Fwd: PRE-ALERT 18-12-2026 -- NEED CHECKLIST //2655781074") == ""
    assert name_from_subject("Landing - 6780585512 - PRIVATE LIMITED") == ""
    assert name_from_subject(None) == ""


def test_typos_and_initials_still_relate():
    assert _related(norm_company("AMALGAMTION VALEO CLUTCH PVT LTD"),
                    norm_company("AMALGAMATIONS VALEO CLUTCH PRIVATE LIMITED"))
    assert _initials_hit(norm_company("ASP INDIA PVT LTD"), norm_company("ADVANCED STERILIZATION PRODUCTS INDIA"))


def test_nearest_counts_only_the_company_words():
    opts = _opts(("ISPT INDIA PRIVATE LIMITED", "INDIA"),
                 ("ADVANCED STERILIZATION PRODUCTS INDIA PRIVATE LIMITED", "INDIA"),
                 ("ADVANCED STERILIZATION PRODUCTS", "UNITED STATES"))
    best = nearest_names(["ASP India Pvt Ltd"], opts, "INDIA")
    assert best[0][0] == "ADVANCED STERILIZATION PRODUCTS INDIA PRIVATE LIMITED"
    assert all(v != "ADVANCED STERILIZATION PRODUCTS" for v, _, _ in best)     # own country first
    assert nearest_names(["PRIVATE LIMITED"], opts, "INDIA") == []


def _setup(db, *, subject=None, consignee=None, correction=None):
    tenant = make_tenant(db, name="Nearest Importer")
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved", mode="Air Import",
                          entry_mode="excel")
    db.add(group)
    db.commit()
    mk = lambda label: CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label,  # noqa: E731
                                   kind="hardcoded", ask_operator=True, ask_operator_required=True,
                                   is_target_value=True)
    name, branch = mk(NAME), mk(BRANCH)
    db.add_all([name, branch])
    db.commit()
    for n, c, branches in (("01RI JABIL CIRCUIT (GUANGZHOU) LTD", "CHINA", ["1"]),
                           ("ADVANCED STERILIZATION PRODUCTS", "UNITED STATES", []),
                           ("ADVANCED STERILIZATION PRODUCTS INDIA PRIVATE LIMITED", "INDIA", ["CHENNAI-1"]),
                           ("BIG BANG BOOM SOLUTIONS PRIVATE LIMITED", "INDIA", ["0"]),
                           ("GLOBAL MOTOR PARTS PRIVATE LIMITED", "INDIA", []),
                           ("FALKON MOTOR SPORTS", "INDIA", ["0"])):
        db.add(Ref(custom_field_id=name.id, match_value_1=n, match_value_2=c, resolved_value=n))
        for b in branches:
            db.add(Ref(custom_field_id=branch.id, match_value_1=n, match_value_2=b, resolved_value=b))
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-NEAR1", status="extracted")
    db.add(job)
    db.commit()
    for label, v in (("ERP Consignee Country", "INDIA"), ("Consignee", consignee)):
        if v:
            db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=label, extracted_value=v))
    if correction is not None:
        for cf in (name, branch):
            db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name=cf.label_name, custom_field_id=cf.id,
                                 extracted_value="NA", corrected_value=correction))
    if subject:
        db.add(EmailSeen(message_id="<near1@test>", subject=subject, verdict="job", job_id=job.id))
    db.commit()
    return job


def _run(db, job):
    with patch("app.core.auto_erp_match.ai_choose", return_value=None):
        fill_operator_defaults(db, job, "Chennai")
    return {fv.label_name: fv.value for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id)}


def test_the_mail_subject_names_the_importer_when_the_documents_do_not(db_session):
    job = _setup(db_session, subject="Landing - DHL AWB No - 5038207392 - BIG BANG BOOM SOLUTIONS PVT. LTD")
    got = _run(db_session, job)
    assert got[NAME] == "BIG BANG BOOM SOLUTIONS PRIVATE LIMITED"
    assert got[BRANCH] == "0"


def test_a_match_with_no_branch_is_passed_over_for_the_nearest_with_one(db_session):
    # the exact name is the US company with no branch the ERP can take - the Indian one goes in
    job = _setup(db_session, subject="22G0590172/ADVANCED STERILIZATION PRODUCTS/HB# 4210236574")
    got = _run(db_session, job)
    assert got[NAME] == "ADVANCED STERILIZATION PRODUCTS INDIA PRIVATE LIMITED"
    assert got[BRANCH] == "CHENNAI-1"


def test_no_match_goes_to_the_nearest_real_company_with_a_branch_not_the_first_option(db_session):
    job = _setup(db_session, consignee="GTR MOTORSPORT INDIA PVT LTD")
    got = _run(db_session, job)
    assert got[NAME] == "FALKON MOTOR SPORTS"            # GLOBAL MOTOR PARTS has no branch
    assert got[BRANCH] == "0"


def test_a_blank_correction_does_not_hide_the_filled_importer(db_session):
    job = _setup(db_session, consignee="BIG BANG BOOM SOLUTIONS PVT LTD", correction="")
    got = _run(db_session, job)
    assert got[NAME] == "BIG BANG BOOM SOLUTIONS PRIVATE LIMITED"
    assert got[BRANCH] == "0"
