"""The Combined Description's CTH Master pieces read the Product Master where its switch is On
(2026-12-25); the workbook answers only a part the Product Master does not know. Off and Shadow keep
reading the workbook. Synthetic data only."""
import pytest

from app.core import cth_master_pick as pick
from app.core import product_master as pm
from app.models.product_master import Product
from tests.test_product_master_lookup import company  # noqa: F401 - fixture

BOOK = pick.RowIndex([("R1", "OLD WORDS", "85332129", "Old Resistor", "(old use)"),
                      ("ONLY-BOOK", "BOOK WORDS", "85322400", "Capacitor", "(book use)")],
                     [pick.GENERAL_PIECE, pick.END_USE_PIECE])


@pytest.fixture()
def setup(db_session, company, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: BOOK)
    pick._PM_INDEX.clear()
    tenant, group = company["tenant"].id, company["group"].id
    db_session.query(Product).delete()

    def add(part, cth, general, use, sources=None):
        db_session.add(Product(tenant_id=tenant, part_code=part, part_key=pm.part_key(part), description="PM WORDS",
                               description_key="pm words", cth=cth, general_description=general, end_use=use,
                               sources=sources if sources is not None else [f"dump:{group}"], source="dump"))
        db_session.commit()

    add("R1", "85332129", "Resistor", "(new use)")

    def pieces(part, cth):
        src = pick.sources(db_session, tenant, group)
        out = pick.line_pieces(src.for_parts([part]), [part], cth, "INVOICE WORDS", part)
        return out[pick.GENERAL_PIECE], out[pick.END_USE_PIECE]

    def mode(value):
        pm.set_mode(db_session, tenant, group, value)
        db_session.commit()

    return {"pieces": pieces, "mode": mode, "add": add, "tenant": tenant, "group": group}


@pytest.mark.parametrize("value", ["off", "shadow"])
def test_off_and_shadow_read_the_workbook(setup, value):
    setup["mode"](value)
    assert setup["pieces"]("R1", "85332129") == ("Old Resistor", "(old use)")


def test_on_reads_the_product_master_and_the_workbook_only_for_an_unknown_part(setup):
    setup["mode"]("on")
    assert setup["pieces"]("R1", "85332129") == ("Resistor", "(new use)")
    assert setup["pieces"]("ONLY-BOOK", "85322400") == ("Capacitor", "(book use)")
    assert setup["pieces"]("NOWHERE", "85322400") == ("", "")


def test_a_blank_in_the_product_master_is_not_filled_from_the_workbook(setup, db_session):
    setup["mode"]("on")
    p = db_session.query(Product).filter_by(part_code="R1").one()
    p.end_use = ""
    db_session.commit()
    pick._PM_INDEX.clear()
    assert setup["pieces"]("R1", "85332129") == ("Resistor", "")


def test_a_new_product_is_seen_and_another_templates_is_not(setup):
    setup["mode"]("on")
    assert setup["pieces"]("N1", "85411000") == ("", "")
    setup["add"]("N1", "85411000", "Diode", "", [])
    setup["add"]("N2", "85411000", "Diode", "", ["dump:another"])
    assert setup["pieces"]("N1", "85411000") == ("Diode", "")
    assert setup["pieces"]("N2", "85411000") == ("", "")


def test_not_ready_only_for_a_part_that_needs_the_unread_workbook(setup, db_session, monkeypatch):
    setup["mode"]("on")
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: None)
    monkeypatch.setattr(pick.rows_mod, "_stamp", lambda group_id: ("x", 1, 1, 2))
    src = pick.sources(db_session, setup["tenant"], setup["group"])
    assert src.ready_for(["R1"]) and not src.ready_for(["ONLY-BOOK"])


def test_a_product_master_problem_never_fails_the_job(setup, monkeypatch):
    setup["mode"]("on")
    monkeypatch.setattr(pick, "product_master_index", lambda *a: 1 / 0)
    assert setup["pieces"]("R1", "85332129") == ("Old Resistor", "(old use)")
