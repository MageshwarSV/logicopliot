"""OOC phase 3: the quotation read's narrow exception to the job guard (app/integrations/erp_quotation_read.py)."""
from urllib.parse import urlencode

from app.integrations import erp_quotation_read as q


def _post(target: str, **fields) -> str:
    return urlencode({"__EVENTTARGET": target, "__EVENTARGUMENT": "", "__VIEWSTATE": "x", **fields})


def test_only_the_exact_edit_and_cancel_targets_pass():
    allow = {"lnkEdit", "lnkCancel"}
    assert q.allowed_post(_post("lnkEdit"), allow)[0]
    assert q.allowed_post(_post("ctl00$Main$lnkCancel"), allow)[0]
    for t in ("lnkUpdate", "lnkUpdateNew", "lnkDelete", "lnkNew", "btnSave", "lnkEditX", "", "Edit"):
        assert not q.allowed_post(_post(t), allow)[0], t


def test_a_post_carrying_a_save_button_is_never_allowed():
    allow = {"lnkEdit"}
    assert not q.allowed_post(_post("lnkEdit", btnSave="Save"), allow)[0]
    assert not q.allowed_post(_post("lnkEdit", **{"ctl00$btnSaveClose": "Save & Close"}), allow)[0]
    assert not q.allowed_post(_post("lnkEdit", lnkDelete="Delete"), allow)[0]
    assert q.allowed_post(_post("lnkEdit", txtName="KUEHNE+NAGEL PVT LTD", ddlAddress="12"), allow)[0]


def test_learn_mode_allows_nothing():
    assert not q.allowed_post(_post("lnkEdit"), set())[0]


def test_mode_and_branch_from_the_job_number():
    assert q.job_mode("MAA/AI/38102/26-27") == "Air"
    assert q.job_mode("MAA/SI/04084/26-27") == "Sea"
    assert q.job_branch("MAA/AI/38102/26-27") == "Chennai"
    assert q.job_branch("BLR/AI/4136/26-27") == "Bangalore"


def test_branch_and_its_serial_number():
    assert q.split_branch("ORAGADAM (8)") == ("ORAGADAM", "8")
    assert q.split_branch("CHENNAI NEW") == ("CHENNAI NEW", "")
    assert q.split_branch("  CHENNAI  NEW (12) ") == ("CHENNAI NEW", "12")
