"""GK2 retired from the screens (2026-12-23): a job needs GK2 review ONLY where its tenant set True for
the job's shipment type. Nothing configured / no entry / no mode = straight to the ERP after the Operator."""
from types import SimpleNamespace

from app.api.v1.jobs import _gk2_required_for_job
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _job(db, tenant, mode):
    g = TemplateGroup(tenant_id=tenant.id, name=f"G {mode}", mode=mode, status="approved")
    db.add(g); db.commit()
    return SimpleNamespace(tenant_id=tenant.id, group_id=g.id)


def test_nothing_configured_means_no_gk2(db_session):
    t = make_tenant(db_session)
    assert _gk2_required_for_job(db_session, _job(db_session, t, "Air Import")) is False
    assert _gk2_required_for_job(db_session, _job(db_session, t, None)) is False


def test_only_an_explicit_true_requires_gk2(db_session):
    t = make_tenant(db_session, name="T2")
    t.gk2_required_by_mode = {"Sea Import": True, "Air Import": False}
    db_session.commit()
    assert _gk2_required_for_job(db_session, _job(db_session, t, "Sea Import")) is True
    assert _gk2_required_for_job(db_session, _job(db_session, t, "Air Import")) is False
    assert _gk2_required_for_job(db_session, _job(db_session, t, "Sea Export")) is False
