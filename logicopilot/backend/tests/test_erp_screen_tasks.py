"""Self-learning ERP, phase 8.1 / 8.2: screen-only tasks from the ERP-only data of FINAL downloads,
and their work paths on the screen map. Reads Cargora's tables only."""
import uuid

from app.core import erp_screen_tasks as st
from app.models.erp_learning import ErpCorrection, ErpWorkPath

NOKIA = "NOKIA SOLUTIONS AND NETWORKS INDIA PVT LTD"


def _setup(db):
    from app.models.erp_screen_map import ErpMapElement, ErpMapScreen, ErpScreenMap
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db, name=f"4S {uuid.uuid4().hex[:6]}")
    g = TemplateGroup(tenant_id=t.id, name="Air import", mode="Air Import", entry_mode="excel", status="approved",
                      excel_config={"sheets": [{"sheet": "GENERAL", "header_row": 1, "scope": "job",
                                                "columns": [{"header": "Invoice No", "field": "Invoice Number"}]}]})
    db.add(g)
    db.commit()
    for i in range(3):
        for field, value in (("BONDS_CERTIFICATES|BondNo", f"B-{i}" if i else "B-0"), ("BONDS_CERTIFICATES|BondType", "GENERAL"),
                             ("GENERAL|AD_Code", "6390005")):
            db.add(ErpCorrection(tenant_id=t.id, job_id=f"job-{t.id[:6]}-{i}", job_reference=f"BLR/AI/{i}", template_id=g.id,
                                 importer=NOKIA, stream="Air Import", erp_name="Live IMPEX Pro", job_field=field,
                                 sheet=field.split("|")[0], sent_value="", final_value=value, kind="added", nature="business"))
    m = ErpScreenMap(erp_name="Live IMPEX Pro", tenant_id=t.id, streams=["Air Import"], modules=["Customs - IMP"])
    db.add(m)
    db.commit()
    screens = {}
    for key, title, path in (("job:Customs - IMP", "Customs - IMP - job screen", ["Customs - IMP", "Job"]),
                             ("job:Customs - IMP/General", "General", ["Customs - IMP", "Job", "General"]),
                             ("job:Customs - IMP/Bond/Cert.", "Bond/Cert.", ["Customs - IMP", "Job", "Bond/Cert."])):
        s = ErpMapScreen(map_id=m.id, key=key, title=title, menu_path=path, screen_type="tab", needs_job_data=True)
        db.add(s)
        db.commit()
        screens[title] = s
    for sid, label, loc in ((screens["Bond/Cert."].id, "Bond No.", {"id": "txtBondNo"}),
                            (screens["Bond/Cert."].id, "Bond Type", {"id": "ddlBondType"}),
                            (screens["General"].id, "Invoice No", {"id": "txtInv"})):
        db.add(ErpMapElement(screen_id=sid, key=label, kind="field", label=label, locator=loc))
    db.commit()
    return t, g, m, screens


def test_tasks_are_sorted_into_screen_only_and_excel_gaps(db_session):
    t, g, _, _ = _setup(db_session)
    tasks = {x["sheet"]: x for x in st.screen_tasks(db_session, tenant_id=t.id)}
    assert tasks["BONDS_CERTIFICATES"]["kind"] == "screen_only" and tasks["BONDS_CERTIFICATES"]["jobs"] == 3
    assert {h["header"] for h in tasks["BONDS_CERTIFICATES"]["headers"]} == {"BondNo", "BondType"}
    assert tasks["GENERAL"]["kind"] == "excel_gap"              # the upload Excel has GENERAL: add the column
    assert st.similarity("BONDS_CERTIFICATES", "Bond/Cert.") == 1.0 and st.similarity("BondNo", "Bond No.") == 1.0


def test_work_path_is_matched_on_the_screen_map_and_a_confirmed_one_stays(db_session):
    t, g, m, screens = _setup(db_session)
    out = st.suggest_work_paths(db_session, tenant_id=t.id)
    assert out["suggested"] == [{"task": "BONDS_CERTIFICATES", "tab": "Bond/Cert.", "fields": 2, "columns": 2}]
    wp = db_session.query(ErpWorkPath).filter_by(map_id=m.id).one()
    assert wp.screen_id == screens["Bond/Cert."].id and wp.steps == ["Bond/Cert."] and wp.status == "suggested"
    assert {(f["header"], f["locator"]["id"]) for f in wp.fields} == {("BondNo", "txtBondNo"), ("BondType", "ddlBondType")}
    wp.status = "confirmed"
    db_session.commit()
    assert st.suggest_work_paths(db_session, tenant_id=t.id)["kept"] == 1

    plan = st.plan_for(db_session, work_path_id=wp.id, tenant_id=t.id, importer=NOKIA)
    vals = {f["header"]: f["value"] for f in plan["fields"]}
    assert vals == {"BondType": "GENERAL", "BondNo": ""}         # the same on 3 of 3 jobs / different each time


def test_screen_tasks_api(client, db_session):
    from app.models.user import SUPER_ADMIN
    from tests.conftest import login, make_user

    t, g, m, _ = _setup(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="sa-screen@x.com")
    login(client, "sa-screen@x.com")
    assert client.post("/api/v1/erp-learning/work-paths/suggest").json()["suggested"]
    tasks = client.get("/api/v1/erp-learning/screen-tasks", params={"template_id": g.id}).json()["tasks"]
    bond = next(x for x in tasks if x["sheet"] == "BONDS_CERTIFICATES")
    assert bond["work_path"]["screen"] == "Bond/Cert." and bond["template"] == "Air import"
    wp_id = bond["work_path"]["id"]
    assert client.patch(f"/api/v1/erp-learning/work-paths/{wp_id}", json={"status": "confirmed"}).json()["status"] == "confirmed"
    assert client.patch(f"/api/v1/erp-learning/work-paths/{wp_id}", json={"status": "typed"}).status_code == 400
    assert client.get("/api/v1/erp-learning/show-me").json() == []
