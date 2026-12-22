"""One template, two scripts: the job's own Transport Mode Code says which one files it
(4S pharma exports, Dec 2026)."""
from types import SimpleNamespace

import pytest

from app.core import erp_script_pick as pick


class _Q:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_a, **_k):
        return self

    def all(self):
        return self._rows


class _DB:
    """Just enough session: field values for the job, templates by id."""

    def __init__(self, values=(), groups=()):
        self._values = list(values)
        self._groups = {g.id: g for g in groups}

    def query(self, model):
        name = getattr(model, "__name__", "")
        if name == "JobFieldValue":
            return _Q(self._values)
        return _Q(list(self._groups.values()))


def _fv(value, corrected=None):
    return SimpleNamespace(label_name="Transport Mode Code", extracted_value=value,
                           corrected_value=corrected)


SEA_T = SimpleNamespace(id="sea", mode="Sea Export")
AIR_T = SimpleNamespace(id="air", mode="Air Export")
PHARMA = "pharma"
SEA_S = SimpleNamespace(id="s1", template_ids=["sea", PHARMA])
AIR_S = SimpleNamespace(id="s2", template_ids=["air", PHARMA])
JOB = SimpleNamespace(id="j1", tenant_id="t", group_id=PHARMA)


def test_one_script_is_always_the_answer():
    db = _DB()
    assert pick.script_for(db, JOB, [SEA_S]) is SEA_S
    assert pick.script_for(db, JOB, []) is None


def test_sea_job_takes_the_sea_script():
    db = _DB(values=[_fv("S")], groups=[SEA_T, AIR_T])
    assert pick.script_for(db, JOB, [AIR_S, SEA_S]) is SEA_S


def test_air_job_takes_the_air_script():
    db = _DB(values=[_fv("A")], groups=[SEA_T, AIR_T])
    assert pick.script_for(db, JOB, [SEA_S, AIR_S]) is AIR_S


def test_an_operators_correction_wins_over_the_reading():
    db = _DB(values=[_fv("S", corrected="A")], groups=[SEA_T, AIR_T])
    assert pick.script_for(db, JOB, [SEA_S, AIR_S]) is AIR_S


def test_no_transport_code_means_no_script_rather_than_a_guess():
    """Two scripts and nothing to choose between them: the job waits for a person."""
    for value in ("", None, "X"):
        db = _DB(values=[_fv(value)], groups=[SEA_T, AIR_T])
        assert pick.script_for(db, JOB, [SEA_S, AIR_S]) is None


def test_one_script_still_answers_even_with_no_transport_code():
    db = _DB(values=[_fv("")], groups=[SEA_T])
    assert pick.script_for(db, JOB, [SEA_S]) is SEA_S


def test_transport_code_reads_the_first_letter_only():
    db = _DB(values=[_fv(" sea ")], groups=[SEA_T, AIR_T])
    assert pick.transport_code(db, JOB) == "S"


@pytest.mark.parametrize("code,expected", [("A", "s2"), ("S", "s1")])
def test_both_ways_round(code, expected):
    db = _DB(values=[_fv(code)], groups=[SEA_T, AIR_T])
    assert pick.script_for(db, JOB, [SEA_S, AIR_S]).id == expected


def test_the_jobs_own_template_does_not_decide_what_a_script_is_for():
    """The pharma template's own mode is Sea Export, and BOTH scripts serve it. Counting it
    made the air script look like a sea script too, so a sea job took it (SIT, 22 Dec)."""
    pharma_t = SimpleNamespace(id=PHARMA, mode="Sea Export")
    db = _DB(values=[_fv("S")], groups=[SEA_T, AIR_T, pharma_t])
    # the air script is listed first, and serves [air, pharma]
    assert pick.script_for(db, JOB, [AIR_S, SEA_S]) is SEA_S
    db = _DB(values=[_fv("A")], groups=[SEA_T, AIR_T, pharma_t])
    assert pick.script_for(db, JOB, [SEA_S, AIR_S]) is AIR_S
