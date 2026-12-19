"""A person's earlier answer for the same part code is used when the description is written
differently - only when every earlier answer for that part agrees (20 Dec 2026, 4S Sea Import)."""
from app.core.reference_cache import agreed_value_for_first_key, lookup_reference, remember_reference
from app.models.custom_field import CustomField
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _cf(db):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Sea Import", status="approved")
    db.add(g)
    db.commit()
    cf = CustomField(tenant_id=t.id, group_id=g.id, label_name="CTH", kind="lookup", per_row=True)
    db.add(cf)
    db.commit()
    return cf


def test_the_same_part_under_another_description_gets_the_earlier_answer(db_session):
    cf = _cf(db_session)
    remember_reference(db_session, cf.id, ["2A838562-00EWA", "AMOEFRONTDOORCASTING PART"], "76169910")
    db_session.commit()
    assert lookup_reference(db_session, cf.id, ["2A838562-00EWA", "AMOE_FRONT_DOOR_CASTING PART"]) is None
    assert agreed_value_for_first_key(db_session, cf.id, "2a838562-00ewa") == "76169910"


def test_earlier_answers_that_disagree_or_no_part_give_nothing(db_session):
    cf = _cf(db_session)
    remember_reference(db_session, cf.id, ["29546700", "CLUTCH PACK"], "87089300")
    remember_reference(db_session, cf.id, ["29546700", "DURABLE CONTAINERS"], "39231090")
    db_session.commit()
    assert agreed_value_for_first_key(db_session, cf.id, "29546700") is None
    assert agreed_value_for_first_key(db_session, cf.id, "") is None
    assert agreed_value_for_first_key(db_session, cf.id, "UNKNOWN-PART") is None
