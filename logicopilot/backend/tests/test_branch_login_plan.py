"""The login's branch dialog is two steps, not one (23 Dec 2026).

A user with several branches picks its branch from a box and presses Submit. A user with ONE
branch sees neither. Only the box was optional, so the Submit waited 20s for a button that is
never drawn and the whole login failed on it - Hyderabad, every attempt from 23 Dec 12:46."""
from types import SimpleNamespace

from app.core.branch_sessions import login_plan


def _script(steps, checkpoint=None, branch_field="Destination"):
    return SimpleNamespace(steps=steps, checkpoint_index=checkpoint if checkpoint is not None else len(steps) - 1,
                           branch_field=branch_field)


def _bs(branch="Hyderabad", username="u1"):
    return SimpleNamespace(branch=branch, username=username, password_encrypted=None)


LOGIN = [
    {"action": "click", "selector": "#btnHideWarn"},
    {"action": "fill", "selector": "#txtUserId", "description": "user id"},
    {"action": "fill", "selector": "#txtPassword", "description": "password"},
    {"action": "click", "selector": "#btnLogin"},
    {"action": "manual_entry", "selector": "#ddlLocation", "field_label": "Destination"},
    {"action": "click", "selector": "div:nth-of-type(5) > div > button", "description": "Submit"},
    {"action": "click", "selector": "div > table > tr:nth-of-type(3) > td > input", "description": "OK"},
    {"action": "switch_tab", "value": "1", "description": "the home page the ERP opens"},
    {"action": "wait_for", "selector": "#ToolBarsCtrl1_dvNew", "description": "the screen"},
]


def test_the_whole_location_dialog_is_optional():
    """The box, its Submit, the OK after it, and the tab the ERP opens when Submit is pressed:
    a user with one branch gets none of them."""
    steps, _values, _probe = login_plan(_script(LOGIN), _bs())
    assert steps[4]["is_optional"] is True, "the location box"
    assert steps[5]["is_optional"] is True, "its Submit"
    assert steps[6]["is_optional"] is True, "the OK after it"
    assert steps[7]["is_optional"] is True, "the new tab"


def test_it_stops_at_the_first_step_that_is_not_part_of_the_dialog():
    steps, _v, _p = login_plan(_script(LOGIN), _bs())
    assert not steps[8].get("is_optional"), "waiting for the screen is still required"


def test_nothing_else_becomes_optional():
    steps, _v, _p = login_plan(_script(LOGIN), _bs())
    for i in (0, 1, 2, 3, 8):
        assert not steps[i].get("is_optional"), f"step {i + 1} must still be required"


def test_the_branch_goes_in_under_the_scripts_branch_field():
    _s, values, _p = login_plan(_script(LOGIN), _bs(branch="Mumbai"))
    assert values == {"Destination": "Mumbai"}


def test_a_login_with_no_branch_step_is_untouched():
    plain = [s for s in LOGIN if s.get("field_label") != "Destination"]
    steps, _v, _p = login_plan(_script(plain), _bs())
    assert not any(s.get("is_optional") for s in steps)


def test_the_username_replaces_the_recorded_one():
    steps, _v, _p = login_plan(_script(LOGIN), _bs(username="4SHYDAIR01"))
    assert steps[1]["value"] == "4SHYDAIR01"


def test_a_next_step_that_fills_a_field_is_not_made_optional():
    """Only an unlabelled click belongs to the dialog; a real field step must still be required."""
    steps_in = LOGIN[:5] + [{"action": "click", "selector": "#x", "field_label": "Job Type"}]
    steps, _v, _p = login_plan(_script(steps_in), _bs())
    assert steps[4]["is_optional"] is True
    assert not steps[5].get("is_optional")
