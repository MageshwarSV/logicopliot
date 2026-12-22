"""Product Master phase 5: the lookup engine gives exactly the dump lookup's answers (same index, same
matching code), tries the importer's own products first, and picks duty values by the narrowest
conditions in force on the date. The same-answer check compares the two on every dump row."""
from datetime import date, datetime, timedelta

import openpyxl
import pytest

from app.core import material_master as mm
from app.core import product_import as pi
from app.core import product_lookup as pl
from app.models.product_master import Product, ProductDutyTreatment
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

BASE = "/api/v1/product-master"
HEAD = ["Material", "Material Description", "Comm./imp. code no."]
ROWS = [
    ["P1", "ONE", "85177990"],
    ["29547630", "HOUSING-TRANSMISSION", "87089300"],          # one part, two CTHs - the
    ["29547630", "DURABLE CONTAINERS", "39231090"],            # description decides
    ["094624A.101", "AREC PA PLATE A", "85177990"],            # variant suffix
    ["094624A.P01", "AREC PA PLATE A", ""],                    # variant without a code
    ["", "PRINTED WIRING BOARD", "85177910"],                  # one description, two CTHs:
    ["", "PRINTED WIRING BOARD", "85340000"],                  # ambiguous - nobody guesses
    ["X9", "WIDGET ASSEMBLY FOR PUMP", "84139190"],
    ["Q7", "SAME PART SAME TEXT", "85044090"],                 # same part + text, two CTHs
    ["Q7", "SAME PART SAME TEXT", "85049090"],
    ["AB 12", "SPACED CODE", "73181500"],                      # squashed match
]
PROBES = [
    ("P1", ""), ("p1", "anything"), ("094624A", ""), ("094624A.102", ""),
    ("29547630", "HOUSING-TRANSMISSION"), ("29547630", "DURABLE CONTAINERS"), ("29547630", "SOMETHING ELSE"),
    ("", "PRINTED WIRING BOARD"), ("", "WIDGET ASSEMBLY FOR PUMPS"), ("", "WIDGET ASSY"),
    ("Q7", "SAME PART SAME TEXT"), ("Q7", ""), ("AB12", ""), ("", "839599A - AREC PA PLATE A"),
    ("", "nothing like it"), ("ZZZ", ""),
]


@pytest.fixture()
def company(client, db_session, monkeypatch, tmp_path):
    pi.BACKGROUND = pl.BACKGROUND = False
    sheet = tmp_path / "dump.xlsx"
    wb = openpyxl.Workbook()
    for r in [HEAD] + ROWS:
        wb.active.append(r)
    wb.save(sheet)
    monkeypatch.setattr(mm, "master_path", lambda gid: sheet)
    monkeypatch.setattr(mm, "original_name", lambda gid: "dump.xlsx")
    mm.clear_cache()
    pl.clear_cache()
    tenant = make_tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add(g); db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-lk@example.com", full_name="Cargora")
    login(client, "sa-lk@example.com")
    imp = client.post(f"{BASE}/imports/dump", json={"tenant_id": tenant.id, "group_id": g.id}).json()
    assert client.post(f"{BASE}/imports/{imp['id']}/apply").json()["status"] == "done"
    yield {"tenant": tenant, "group": g}
    pi.BACKGROUND = pl.BACKGROUND = True
    mm.clear_cache()
    pl.clear_cache()


def test_engine_gives_exactly_the_dump_lookups_answers(db_session, company):
    old = mm.load_master(company["group"].id)
    assert old
    for part, desc in PROBES * 2:      # twice: a cached index answers the same the second time
        want = mm.lookup_cth_with_source(mm.material_from(part, desc), old, desc)
        got = pl.lookup_line(db_session, company["tenant"].id, part, desc)
        assert (got.cth, got.matched_on) == want, (part, desc)
    # The ambiguous ones stay unanswered, the decided ones name their product.
    assert pl.lookup_line(db_session, company["tenant"].id, "", "PRINTED WIRING BOARD").cth == ""
    assert pl.lookup_line(db_session, company["tenant"].id, "Q7", "SAME PART SAME TEXT").cth == ""
    hit = pl.lookup_line(db_session, company["tenant"].id, "29547630", "DURABLE CONTAINERS")
    assert hit.cth == "39231090" and hit.product_id and hit.scope == "company"


def test_importer_first_then_company_and_duty_values_by_conditions(db_session, company):
    tid, gid = company["tenant"].id, company["group"].id
    p1 = db_session.query(Product).filter_by(tenant_id=tid, part_key="P1").one()
    acme = Product(tenant_id=tid, part_code="P1", part_key="P1", description="ONE", description_key="ONE", cth="85176290",
                   importer="Acme Corp", importer_key="ACME CORP", extra={}, sources=["manual"], source="manual")
    db_session.add(acme)
    add = lambda **kw: db_session.add(ProductDutyTreatment(tenant_id=tid, product_id=p1.id, status="active", **kw))  # noqa: E731
    add(duty_type="IGST_LEVY", notification="1/2017", notification_key="1/2017", serial="375", valid_until=date(2025, 9, 21))
    add(duty_type="IGST_LEVY", notification="9/2025", notification_key="9/2025", serial="375", valid_from=date(2025, 9, 22))
    add(duty_type="IGST_LEVY", notification="9/2025", notification_key="9/2025", serial="400", group_id=gid,
        valid_from=date(2025, 9, 22))
    add(duty_type="BCD", notification="50/2017", notification_key="50/2017", serial="368", verified=True)
    add(duty_type="BCD", notification="50/2017", notification_key="50/2017", serial="999", importer_key="BETA LTD")
    db_session.commit()

    assert pl.lookup_line(db_session, tid, "P1", "", importer="acme  corp").cth == "85176290"     # importer's own
    got = pl.lookup_line(db_session, tid, "P1", "", importer="Other Ltd", on=date(2025, 1, 1))
    assert (got.cth, got.scope) == ("85177990", "company")
    assert got.duties["IGST_LEVY"]["notification"] == "1/2017" and got.duties["BCD"]["serial"] == "368"
    later = pl.lookup_line(db_session, tid, "P1", "", on=date(2026, 1, 1))
    assert later.duties["IGST_LEVY"]["serial"] == "375"                                          # any Shipment Type
    air = pl.lookup_line(db_session, tid, "P1", "", group_id=gid, on=date(2026, 1, 1))
    assert air.duties["IGST_LEVY"]["serial"] == "400"                                            # narrower wins
    beta = pl.lookup_line(db_session, tid, "P1", "", importer="Beta Ltd", on=date(2026, 1, 1))
    assert beta.duties["BCD"]["serial"] == "999"


def test_try_a_line_and_the_same_answer_check(client, db_session, company):
    tid, gid = company["tenant"].id, company["group"].id
    mm.load_master(gid)   # the dump read into memory, as after any job
    r = client.post(f"{BASE}/lookup/try", json={"tenant_id": tid, "group_id": gid, "part_code": "094624A"}).json()
    assert r["new"]["cth"] == "85177990" and r["old"] == {"ready": True, "cth": "85177990", "matched_on": "Part Code"}
    assert client.post(f"{BASE}/lookup/try", json={"tenant_id": tid}).status_code == 400

    chk = client.post(f"{BASE}/lookup/checks", json={"tenant_id": tid, "group_id": gid}).json()
    assert chk["status"] == "done", chk
    c = chk["counts"]
    assert c["different"] == 0 and c["old_only"] == 0 and c["new_only"] == 0
    assert c["rows"] == c["same"] + c["none"] and c["none"] == 2     # the two ambiguous pairs
    assert client.get(f"{BASE}/lookup/checks?tenant_id={tid}").json()[0]["id"] == chk["id"]


def test_a_template_reads_only_its_own_dumps_products(db_session):
    """Option 1 (22 Dec 2026): a line of a Shipment Type reads the products copied from ITS dump (or
    given to it); a product added by upload / by hand, tied to no template, is read by every template.
    So 4S Sea Import does not suddenly answer with Air Import's parts."""
    tenant = make_tenant(db_session)
    air = TemplateGroup(tenant_id=tenant.id, name="Air", mode="Air Import", status="approved")
    sea = TemplateGroup(tenant_id=tenant.id, name="Sea", mode="Sea Import", status="approved")
    db_session.add_all([air, sea]); db_session.commit()
    pl.clear_cache()

    def add(part, cth, sources):
        db_session.add(Product(tenant_id=tenant.id, part_code=part, part_key=mm._norm(part), description="",
                               cth=cth, sources=sources, source="dump"))
    add("AIRONLY1", "85177990", [f"dump:{air.id}"])
    add("BOTH1", "39269099", [f"dump:{air.id}", f"dump:{sea.id}"])
    add("GIVEN1", "73181500", [f"dump:{air.id}", f"template:{sea.id}"])
    add("HANDMADE1", "84139190", ["manual"])
    db_session.commit()

    assert pl.lookup_line(db_session, tenant.id, "AIRONLY1", group_id=air.id).cth == "85177990"
    assert pl.lookup_line(db_session, tenant.id, "AIRONLY1", group_id=sea.id).cth == ""
    assert pl.lookup_line(db_session, tenant.id, "AIRONLY1").cth == "85177990"        # no template: company
    assert pl.lookup_line(db_session, tenant.id, "BOTH1", group_id=sea.id).cth == "39269099"
    assert pl.lookup_line(db_session, tenant.id, "GIVEN1", group_id=sea.id).cth == "73181500"
    assert pl.lookup_line(db_session, tenant.id, "HANDMADE1", group_id=sea.id).cth == "84139190"
    assert pl.lookup_line(db_session, tenant.id, "HANDMADE1", group_id=air.id).cth == "84139190"


def test_a_long_part_keeps_the_same_rows_as_the_dump_whatever_the_load_order(
        client, db_session, monkeypatch, tmp_path):
    """A part with more than MAX_PART_ROWS rows: the dump keeps its first ones in file order. The Product
    Master reads a template's products in that dump's row order (dump_rows), not the order they were
    stored in, so it keeps the same rows and answers the same lines."""
    pi.BACKGROUND = pl.BACKGROUND = False
    n = mm.MAX_PART_ROWS + 15
    rows = [["LONG1", f"[LONG1][M{i}][item {i}]", f"{84000000 + i}"] for i in range(n)]
    sheet = tmp_path / "long.xlsx"
    wb = openpyxl.Workbook()
    for r in [HEAD] + rows:
        wb.active.append(r)
    wb.save(sheet)
    monkeypatch.setattr(mm, "master_path", lambda gid: sheet)
    monkeypatch.setattr(mm, "original_name", lambda gid: "long.xlsx")
    mm.clear_cache(); pl.clear_cache()
    tenant = make_tenant(db_session)
    g = TemplateGroup(tenant_id=tenant.id, name="4S - Air Import", mode="Air Import", status="approved")
    db_session.add(g); db_session.commit()
    make_user(db_session, role=SUPER_ADMIN, email="sa-long@example.com", full_name="Cargora")
    login(client, "sa-long@example.com")
    imp = client.post(f"{BASE}/imports/dump", json={"tenant_id": tenant.id, "group_id": g.id}).json()
    assert client.post(f"{BASE}/imports/{imp['id']}/apply").json()["status"] == "done"
    # Store order reversed - as if the database handed them back in any order.
    for i, p in enumerate(db_session.query(Product).filter_by(tenant_id=tenant.id).all()):
        p.created_at = datetime(2026, 1, 1) - timedelta(seconds=int(p.dump_rows[g.id]))
    db_session.commit(); pl.clear_cache()
    old = mm.load_master(g.id)
    for part, desc, _ in rows:
        want = mm.lookup_cth_with_source(part, old, desc)
        got = pl._match(db_session, tenant.id, "", part, desc, g.id)
        assert (got.cth, got.matched_on) == want, desc
    assert pl._match(db_session, tenant.id, "", "LONG1", rows[-1][1], g.id).cth == ""   # past the cap, like the dump
    pi.BACKGROUND = pl.BACKGROUND = True
    mm.clear_cache(); pl.clear_cache()
