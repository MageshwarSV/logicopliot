"""CTH phase 2: a Shipment Type switched On reads the Product Master first and the dump only for a part
(or description) the Product Master does not know; every line is still recorded as in Shadow. A change
to the dump (CTH Master page, dump upload) is loaded into the Product Master again. No AI is called."""
import uuid
from types import SimpleNamespace

import openpyxl

from app.core import material_master as mm
from app.core import product_import as pi
from app.core import product_lookup as pl
from app.core import product_master as pm
from app.core.product_switch import Shadow
from app.models.product_master import Product, ProductShadowLine
from app.models.template_group import TemplateGroup
from tests.test_product_master_lookup import HEAD, PROBES, ROWS, company  # noqa: F401 - fixture

CF = SimpleNamespace(label_name="CTH", skip_material_master=False, lookup_match_columns=[],
                     lookup_return_column="")


def _job(company):
    return SimpleNamespace(id=str(uuid.uuid4()), tenant_id=company["tenant"].id,
                           group_id=company["group"].id, reference="JOB-ON1")


def _run(db, job, probes=PROBES):
    """What jobs.py does: the dump lookup, then the switch's note() gives the code the job uses."""
    master = mm.load_master(job.group_id)
    sh = Shadow.start(db, job, CF)
    answers = {}
    for i, (part, desc) in enumerate(probes):
        material = mm.material_from(part, desc)
        code = mm.lookup_cth(material, master, description=desc)
        if sh is not None:
            code = sh.note(str(i), material, desc, master, code)
        answers[str(i)] = code
    if sh is not None:
        sh.finish()
    db.commit()
    return sh, answers, master


def _on(db, company):
    pm.set_mode(db, company["tenant"].id, company["group"].id, "on")
    db.commit()


def test_on_with_an_unchanged_copy_gives_the_dumps_answers(db_session, company):
    _, dump_answers, _ = _run(db_session, _job(company))
    _on(db_session, company)
    sh, answers, _ = _run(db_session, _job(company))
    assert sh is not None and sh.on
    assert answers == dump_answers


def test_on_uses_the_product_masters_cth_and_still_records_the_line(db_session, company):
    _on(db_session, company)
    p = db_session.query(Product).filter_by(part_code="P1").one()
    p.cth = "99999999"; db_session.commit(); pl.clear_cache()
    job = _job(company)
    _, answers, _ = _run(db_session, job)
    assert answers["0"] == "99999999"
    row = db_session.query(ProductShadowLine).filter_by(job_id=job.id, line_key="0").one()
    assert (row.dump_cth, row.master_cth, row.outcome) == ("85177990", "99999999", "different")


def test_on_falls_back_to_the_dump_only_for_a_part_the_product_master_does_not_know(db_session, company):
    _on(db_session, company)
    p = db_session.query(Product).filter_by(part_code="P1").one()
    p.status = "inactive"; db_session.commit(); pl.clear_cache()
    _, answers, _ = _run(db_session, _job(company), [("P1", "")])
    assert answers["0"] == "85177990"


def test_on_a_known_part_with_several_ctns_uses_the_product_masters_rows(db_session, company):
    _on(db_session, company)
    sh, _, master = _run(db_session, _job(company), [])
    # The Product Master knows the part: an unsettled line stays "" (the AI picks among ITS rows), never the dump's.
    assert sh.answer("29547630", "SOMETHING ELSE", master) == ""
    rows = db_session.query(Product).filter_by(part_code="29547630", description="DURABLE CONTAINERS").one()
    rows.cth = "39239090"; db_session.commit(); pl.clear_cache()
    sh = Shadow.start(db_session, _job(company), CF)
    assert ("DURABLE CONTAINERS", "39239090") in sh.candidates("29547630", master)
    assert ("DURABLE CONTAINERS", "39231090") in mm.part_candidates("29547630", master)


def test_shadow_answers_and_candidates_stay_the_dumps(db_session, company):
    pm.set_mode(db_session, company["tenant"].id, company["group"].id, "shadow"); db_session.commit()
    p = db_session.query(Product).filter_by(part_code="P1").one()
    p.cth = "99999999"; db_session.commit(); pl.clear_cache()
    sh, answers, master = _run(db_session, _job(company))
    assert answers["0"] == "85177990" and not sh.on
    assert sh.candidates("29547630", master) == mm.part_candidates("29547630", master)


def test_a_dump_change_is_loaded_into_the_product_master(db_session, company, tmp_path):
    sheet = mm.master_path(company["group"].id)
    wb = openpyxl.Workbook()
    for r in [HEAD] + [["P1", "ONE", "11111111"]] + ROWS[1:]:
        wb.active.append(r)
    wb.save(sheet)
    mm.clear_cache()
    assert pi.resync_dump(db_session, company["tenant"].id, company["group"].id, "CTH Master - test")
    db_session.expire_all()
    assert db_session.query(Product).filter_by(part_code="P1", status="active").one().cth == "11111111"
    # A Shipment Type never copied into the Product Master is left alone.
    other = TemplateGroup(tenant_id=company["tenant"].id, name="4S - Sea Import", mode="Sea Import", status="approved")
    db_session.add(other); db_session.commit()
    assert not pi.resync_dump(db_session, company["tenant"].id, other.id)


def test_shadow_results_endpoint(client, db_session, company):
    _on(db_session, company)
    p = db_session.query(Product).filter_by(part_code="P1").one()
    p.cth = "99999999"; db_session.commit(); pl.clear_cache()
    _run(db_session, _job(company))
    t, g = company["tenant"].id, company["group"].id
    body = client.get(f"/api/v1/product-master/shadow?tenant_id={t}").json()
    [grp] = body["groups"]
    assert grp["group_id"] == g and grp["jobs"] == 1 and grp["lines"] == len(PROBES)
    assert grp["outcomes"]["different"] >= 1
    lines = client.get(f"/api/v1/product-master/shadow?tenant_id={t}&group_id={g}").json()["lines"]
    assert any(x["part"] == "P1" and x["master_cth"] == "99999999" for x in lines)
    assert all(x["outcome"] not in ("same", "neither") for x in lines)
