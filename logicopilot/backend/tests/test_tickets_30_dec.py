"""RD-0024 (misc charge added up wrongly), RD-0028 (insurance choice), RD-0030 (a bill with only charges),
RD-0041 (an entry the ERP saved empty)."""
from types import SimpleNamespace as NS

import pytest

from app.api.v1.jobs import _unanswered_operator_fields, persist_run_outcome
from app.core.browser import _empty_entry_block
from app.core.charge_sum_check import check, right_sum
from app.core.entry_checks import charge_bill_sets
from app.models.custom_field import CustomField
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

DSV = """Freight - USD 1.51 Per Kg USD 84,993.33 Not Applicable 84,993.33 899.21 @ 94.520000
Fuel Surcharge 33,772.00 Not Applicable 33,772.00 USD 357.30 @ 94.520000
War Risk Surcharge 46,718.40 Not Applicable 46,718.40 USD 494.27 SUBTOTAL 1,65,483.73 TOTAL INR 1,65,483.73"""


def test_the_misc_charge_the_bill_proves():
    row = {"Freight Amount": "84993.33", "Misc Charge Amount": "70490.4", "HAWB": "SIN0639661"}
    assert list(check(row, DSV)) == ["Misc Charge Amount"]
    assert row["Misc Charge Amount"] == "80490.40"


@pytest.mark.parametrize("freight, misc", [
    ("84993.33", "80490.40"),       # right already
    ("84993.33", "46718.40"),       # one printed charge: a choice, not a sum
    ("84993.33", "12345.67"),       # nothing like it: another figure altogether
    ("99999.99", "70490.4"),        # the freight is not on this bill
    ("", "70490.4"), ("84993.33", ""),
])
def test_anything_else_is_left_as_read(freight, misc):
    assert right_sum(DSV, freight, misc) is None


def test_a_scan_has_nothing_to_prove_it_with():
    assert right_sum("", "84993.33", "70490.4") is None


def _set(s, number, *lines):
    out = [NS(set_index=s, row_index=None, label_name="Invoice No", value=number)]
    for r, (desc, cth, part) in enumerate(lines, 1):
        out += [NS(set_index=s, row_index=r, label_name=n, value=v) for n, v in
                (("product_description", desc), ("CTH", cth), ("item_material_code", part))]
    return out


GOODS = _set(1, "SR-F261202", ("TVS CHAMP HD-S (KBD)", "84716010", "TVS-1"))


def test_a_forwarders_bill_is_no_invoice():
    bill = _set(2, "", ("INTERNATIONAL FREIGHT - 1 40HC USD 3350.00/CN", "", ""), ("CC FEES - 2.00 OF (USD 3350.00)", "", ""),
                ("DELIVERY ORDER FEE - 1 SHIPMENT", "996713", ""), ("HANDLING FEE - DESTINATION", "996713", ""))
    assert charge_bill_sets(GOODS + bill, {1, 2}) == {2}


@pytest.mark.parametrize("other", [
    _set(2, "INV-7", ("FREIGHT", "", "")),                                      # has an invoice number
    _set(2, "", ("FREIGHT", "", ""), ("STEEL BOLT", "", "")),                   # one line is goods
    _set(2, "", ("CHARGES COUNTER", "90291090", "")),                           # has a CTH
    _set(2, "", ("HANDLING ROBOT", "", "RB-200")),                              # has a part code
])
def test_anything_less_clear_stays(other):
    assert charge_bill_sets(GOODS + other, {1, 2}) == set()


def test_the_only_invoice_is_never_dropped():
    assert charge_bill_sets(_set(1, "", ("FREIGHT", "", "")), {1}) == set()


def _job(db, **kw):
    tenant = make_tenant(db)
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved")
    db.add(group)
    db.commit()
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-3A0D53", status="extracted", **kw)
    db.add(job)
    db.commit()
    return tenant, group, job


def _captured(no):
    return {"ERP_Job_No": {"label": "ERP Job No", "value": no, "kind": "value"}}


def test_an_entry_the_erp_saved_empty_is_failed(db_session):
    _t, _g, job = _job(db_session)
    said = _empty_entry_block("No products in this job")
    persist_run_outcome(db_session, job, None, {"status": "failed", "reason": said["reason"], "log": [],
                                                "captured": _captured("MAA/AI/39695/26-27")})
    assert job.status == "failed"
    assert "MAA/AI/39695/26-27" in job.erp_reason and "delete the empty entry" in job.erp_reason


def test_any_other_late_stop_is_still_completed(db_session):
    _t, _g, job = _job(db_session)
    persist_run_outcome(db_session, job, None, {"status": "failed", "reason": "the checklist did not open", "log": [],
                                                "captured": _captured("MAA/AI/39700/26-27")})
    assert job.status == "completed"


def _insurance(db, rate="", amount="", mode=""):
    tenant, group, job = _job(db)
    for label, value in (("insurance_percentage", rate), ("insurance_amount", amount), ("insurance_mode", mode)):
        cf = CustomField(tenant_id=tenant.id, group_id=group.id, label_name=label, kind="hardcoded",
                         ask_operator=label != "insurance_mode", ask_operator_required=label != "insurance_mode")
        db.add(cf)
        db.commit()
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, custom_field_id=cf.id, label_name=label,
                             extracted_value=value))
    db.commit()
    return sorted(_unanswered_operator_fields(db, job))


def test_a_rate_that_is_there_needs_no_pick(db_session):
    assert _insurance(db_session, rate="1.125") == []


def test_no_rate_is_still_asked(db_session):
    assert _insurance(db_session) == ["insurance_amount", "insurance_percentage"]


def test_amount_picked_by_a_person_is_still_asked_for(db_session):
    assert _insurance(db_session, rate="1.125", mode="amount") == ["insurance_amount"]
