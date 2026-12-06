"""Portal menu colours: everyone reads them, only the SaaS Admin changes them, palette only."""
from app.core import portal_themes as pt
from tests.conftest import login, make_tenant, make_user


def test_resolve_order_override_saved_default():
    saved = {"tenant": pt.PALETTE["Teal"], "sales": "#123456"}          # an off-palette value is ignored
    out = pt.resolve(saved, tenant_override={"tenant": pt.PALETTE["Crimson"]})
    assert out["tenant"] == pt.PALETTE["Crimson"]
    assert out["sales"] == pt.DEFAULTS["sales"]
    assert out["saas"] == pt.DEFAULTS["saas"]


def test_tenant_admin_reads_super_admin_saves(client, db_session):
    tenant = make_tenant(db_session)
    op = make_user(db_session, role="tenant_admin", tenant=tenant, email="ta-pt1@example.com")
    sa = make_user(db_session, role="super_admin", email="sa-pt1@example.com")
    login(client, op.email)
    assert client.get("/api/v1/portal-themes").json()["themes"]["operations"] == pt.DEFAULTS["operations"]
    assert client.put("/api/v1/portal-themes", json={"themes": {"operations": pt.PALETTE["Teal"]}}).status_code == 403
    login(client, sa.email)
    assert client.put("/api/v1/portal-themes", json={"themes": {"operations": "#000000"}}).status_code == 400
    r = client.put("/api/v1/portal-themes", json={"themes": {"operations": pt.PALETTE["Teal"]}})
    assert r.status_code == 200 and r.json()["themes"]["operations"] == pt.PALETTE["Teal"]
