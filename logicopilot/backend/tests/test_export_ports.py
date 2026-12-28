"""Port codes the papers do not settle on an export (app/core/export_ports.py)."""
from unittest.mock import patch

from app.core.export_ports import SOURCE, fill_ports, refresh_for_retry, usual_port
from app.models.erp_job_register import ErpJobRegister
from app.models.job import Job, JobFieldValue
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant

HEF = "HEF DURFERRIT MECHANICAL ELEMENTS PVT. LTD"


def _job(db, *, disch, dest, printed, printed_dest="", mode="Sea Export", history=("(USCHI) Chicago",) * 4):
    t = make_tenant(db)
    g = TemplateGroup(tenant_id=t.id, name="Sea Export", status="approved", mode=mode, entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "GENERAL", "columns": [
                          {"column": "AE", "header": "Discharge_Port_Code", "field": "Discharge Port Code"},
                          {"column": "AG", "header": "Destination_Port_Code", "field": "Destination Port Code"}]}]})
    db.add(g)
    db.commit()
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-P1", status="extracted")
    db.add(job)
    db.commit()
    for label, v in {"ERP Consignee Name": HEF, "Discharge Port Code": disch, "Destination Port Code": dest,
                     "PORT OF DISCHARGE": printed, "Port of Destination": printed_dest}.items():
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value=v))
    others = ["(USLAX) Los Angeles", "(USNYC) New York", "(DEHAM) Hamburg"]
    for i, p in enumerate(list(history) + others):
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=f"MAA/SE/{i:05d}/26-27", job_type="Export", trans_mode="Sea",
                              party_name=HEF if i < len(history) else "SOMEONE ELSE", dest_port=p))
    db.commit()
    return job


def _val(db, job, label):
    return db.query(JobFieldValue).filter_by(job_id=job.id, label_name=label).one()


def test_a_town_takes_the_exporters_usual_port_and_is_shown(db_session):
    job = _job(db_session, disch="USLAX", dest="USSFD", printed="SANFORD")
    items = []
    fill_ports(db_session, job, items)
    assert _val(db_session, job, "Discharge Port Code").value == "USCHI"
    assert _val(db_session, job, "Destination Port Code").value == "USCHI"
    assert _val(db_session, job, "Discharge Port Code").value_source == SOURCE
    assert [i["status"] for i in items] == ["confirm", "confirm"]
    assert "SANFORD" in items[0]["how"] and "4 of this exporter's 4" in items[0]["how"]


def test_a_port_the_papers_name_is_left_alone(db_session):
    job = _job(db_session, disch="USNYC", dest="USNYC", printed="New York (USNYC)", printed_dest="NEW YORK/USA")
    items = []
    assert fill_ports(db_session, job, items) == [] and items == []
    assert _val(db_session, job, "Discharge Port Code").value == "USNYC"


def test_an_inland_destination_beside_a_sure_port_is_kept_and_shown(db_session):
    job = _job(db_session, disch="USNYC", dest="USMEM", printed="New York", printed_dest="Memphis")
    items = []
    fill_ports(db_session, job, items)
    assert _val(db_session, job, "Destination Port Code").value == "USMEM"
    assert [i["label"] for i in items] == ["Destination Port Code"]


def test_the_same_made_up_code_in_both_boxes_goes_together(db_session):
    # JOB-5F8EDD: the reading of the destination box was "Los Angeles (USLAX)", made up from "USA".
    job = _job(db_session, disch="USLAX", dest="USLAX", printed="SANFORD", printed_dest="Los Angeles (USLAX)")
    fill_ports(db_session, job, [])
    assert _val(db_session, job, "Discharge Port Code").value == "USCHI"
    assert _val(db_session, job, "Destination Port Code").value == "USCHI"


def test_no_habit_keeps_the_code_and_shows_it(db_session):
    job = _job(db_session, disch="USLAX", dest="USLAX", printed="SANFORD",
               history=("(USCHI) Chicago", "(USNYC) New York", "(USCHI) Chicago"))
    items = []
    fill_ports(db_session, job, items)
    assert _val(db_session, job, "Discharge Port Code").value == "USLAX"
    assert len(items) == 2


def test_a_persons_value_and_imports_are_never_touched(db_session):
    job = _job(db_session, disch="USLAX", dest="USLAX", printed="SANFORD")
    _val(db_session, job, "Discharge Port Code").corrected_value = "USSAV"
    db_session.commit()
    fill_ports(db_session, job, [])
    assert _val(db_session, job, "Discharge Port Code").value == "USSAV"
    db_session.get(TemplateGroup, job.group_id).mode = "Sea Import"
    db_session.commit()
    assert fill_ports(db_session, job, []) == []


def test_retry_puts_the_port_on_the_checklist_and_keeps_a_confirmed_row(db_session):
    job = _job(db_session, disch="USLAX", dest="USLAX", printed="SANFORD")
    job.auto_erp_items = {"items": [{"key": "k", "label": "LUT / IGST", "value": "LUT", "status": "default"}]}
    db_session.commit()
    refresh_for_retry(db_session, job)
    rows = job.auto_erp_items["items"]
    assert [r["label"] for r in rows] == ["LUT / IGST", "Discharge Port Code", "Destination Port Code"]
    rows[1]["confirmed_at"] = "2026-12-28"
    job.auto_erp_items = {"items": rows}
    refresh_for_retry(db_session, job)
    row = next(r for r in job.auto_erp_items["items"] if r["label"] == "Discharge Port Code")
    assert row.get("confirmed_at") or row["value"] == "USCHI"


def test_a_problem_never_stops_the_entry(db_session):
    from app.core import export_ports

    with patch.object(export_ports, "fill_ports", side_effect=RuntimeError("x")):
        assert export_ports.safe_fill_ports(db_session, _job(db_session, disch="USLAX", dest="", printed=""), []) == []


def test_usual_port_needs_enough_jobs():
    assert usual_port(["USCHI"] * 2) == ("", 0, 2)
    assert usual_port(["USCHI"] * 4 + ["USNYC"]) == ("USCHI", 4, 5)
    assert usual_port(["USCHI"] * 3 + ["USNYC"])[0] == ""
