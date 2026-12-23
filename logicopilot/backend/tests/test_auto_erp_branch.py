"""A blank branch no longer stops a job silently (23 Dec 2026).

Until this, Auto ERP read the script's branch field off the job and returned without a word
when it was empty - 13 jobs sat in Ready for Review with every switch on and no note saying
why. It is now worked out from what the job does say, and when it cannot be, the job is held
with the reason on it."""
from types import SimpleNamespace

from app.core import auto_erp


class _Q:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_a, **_k):
        return self

    def all(self):
        return self._rows

    def one_or_none(self):
        return self._rows[0] if len(self._rows) == 1 else None

    def first(self):
        return self._rows[0] if self._rows else None


BRANCHES = ["Bangalore", "Chennai", "Chennai FTWZ", "Cochin", "Hyderabad", "Mumbai"]


class _DB:
    def __init__(self, field_values, options=BRANCHES):
        self._fvs = field_values
        self._cf = SimpleNamespace(label_name="Destination", fixed_options=options)

    def query(self, model):
        name = getattr(model, "__name__", "")
        if name == "CustomField":
            return _Q([self._cf])
        return _Q(self._fvs)

    def flush(self):
        pass


def _fv(label, value, corrected=None):
    return SimpleNamespace(label_name=label, extracted_value=value, corrected_value=corrected,
                           row_index=None)


JOB = SimpleNamespace(id="j1", tenant_id="t", group_id="g", reference="JOB-1")


def test_the_port_of_entry_gives_the_branch():
    db = _DB([_fv("port_of_entry", "CHENNAI")])
    assert auto_erp.branch_from_job(db, JOB, "Destination") == ("Chennai", "from port_of_entry (CHENNAI)")


def test_it_is_not_case_or_space_fussy():
    db = _DB([_fv("Port of Loading", "  hyderabad ")])
    branch, _how = auto_erp.branch_from_job(db, JOB, "Destination")
    assert branch == "Hyderabad"


def test_a_value_that_is_not_one_of_the_branches_is_not_used():
    db = _DB([_fv("port_of_entry", "NHAVA SHEVA")])
    assert auto_erp.branch_from_job(db, JOB, "Destination") == ("", "")


def test_the_first_option_is_never_the_answer():
    """Alphabetical order made Bangalore the first choice: a blank must not become Bangalore."""
    db = _DB([_fv("TransportModeCode", "A")])
    branch, _how = auto_erp.branch_from_job(db, JOB, "Destination")
    assert branch == ""


def test_an_operators_own_value_is_what_gets_read():
    db = _DB([_fv("port_of_entry", "CHENNAI", corrected="Mumbai")])
    branch, _how = auto_erp.branch_from_job(db, JOB, "Destination")
    assert branch == "Mumbai"


def test_a_field_with_no_choices_cannot_be_worked_out():
    db = _DB([_fv("port_of_entry", "CHENNAI")], options=[])
    assert auto_erp.branch_from_job(db, JOB, "Destination") == ("", "")
