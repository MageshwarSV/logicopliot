"""Product Master Shadow (phase 8 step 3): a job's CTH answer never changes; the Product Master's answer
is only recorded next to it, per line, and only when the Shipment Type is switched to Shadow."""
import uuid
from types import SimpleNamespace

from app.core import material_master as mm
from app.core import product_lookup as pl
from app.core import product_master as pm
from app.core.product_switch import Shadow, plain_cth_field
from app.models.product_master import Product, ProductShadowLine
from tests.test_product_master_lookup import PROBES, company  # noqa: F401 - fixture

CF = SimpleNamespace(label_name="CTH", skip_material_master=False, lookup_match_columns=[],
                     lookup_return_column="")


def _job(company):
    return SimpleNamespace(id=str(uuid.uuid4()), tenant_id=company["tenant"].id,
                           group_id=company["group"].id, reference="JOB-T1")


def _run(db, job, master):
    """What jobs.py does: the dump answer is the job's answer; shadow only notes it."""
    sh = Shadow.start(db, job, CF)
    answers = {}
    for i, (part, desc) in enumerate(PROBES):
        material = mm.material_from(part, desc)
        code = mm.lookup_cth(material, master, description=desc)
        if sh is not None:
            sh.note(str(i), material, desc, master, code)
        answers[str(i)] = code
    if sh is not None:
        sh.finish()
    db.commit()
    return sh, answers


def test_off_records_nothing(db_session, company):
    master = mm.load_master(company["group"].id)
    sh, _ = _run(db_session, _job(company), master)
    assert sh is None and db_session.query(ProductShadowLine).count() == 0


def test_shadow_records_every_line_same_and_never_changes_the_answer(db_session, company):
    pm.set_mode(db_session, company["tenant"].id, company["group"].id, "shadow"); db_session.commit()
    master = mm.load_master(company["group"].id)
    job = _job(company)
    _, answers = _run(db_session, job, master)
    rows = db_session.query(ProductShadowLine).filter_by(job_id=job.id).all()
    assert len(rows) == len(PROBES)
    assert {r.outcome for r in rows} <= {"same", "neither"}
    for r in rows:
        assert r.dump_cth == answers[r.line_key]
    # A second pass on the same job replaces its lines rather than adding to them.
    _run(db_session, job, master)
    assert db_session.query(ProductShadowLine).filter_by(job_id=job.id).count() == len(PROBES)


def test_a_changed_product_shows_as_different_and_the_job_still_uses_the_dump(db_session, company):
    pm.set_mode(db_session, company["tenant"].id, company["group"].id, "shadow"); db_session.commit()
    p = db_session.query(Product).filter_by(part_code="P1").one()
    p.cth = "99999999"; db_session.commit(); pl.clear_cache()
    master = mm.load_master(company["group"].id)
    job = _job(company)
    _, answers = _run(db_session, job, master)
    row = db_session.query(ProductShadowLine).filter_by(job_id=job.id, line_key="0").one()
    assert (row.dump_cth, row.master_cth, row.outcome) == ("85177990", "99999999", "different")
    assert answers["0"] == "85177990"


def test_column_lookups_are_never_shadowed_and_errors_never_fail_a_job(db_session, company, monkeypatch):
    assert not plain_cth_field(SimpleNamespace(label_name="BCD", lookup_match_columns=["A"],
                                               lookup_return_column="B", skip_material_master=False))
    pm.set_mode(db_session, company["tenant"].id, company["group"].id, "shadow"); db_session.commit()
    monkeypatch.setattr(pl, "_index", lambda *a, **k: 1 / 0)
    assert Shadow.start(db_session, _job(company), CF) is None
