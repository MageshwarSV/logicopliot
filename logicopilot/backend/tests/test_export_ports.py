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


# ---- boxes nothing usable was read for (Air Export, 29 Dec 2026) ----------------------------

NOKIA = "NOKIA SOLUTIONS AND NETWORKS INDIA PRIVATE LIMITED"
PORTS = ["ZHENGZHOU, CHINA (CNCGO)", "SHANGHAI - PU DONG, CHINA (CNPVG)", "AMSTERDAM, SCHIPHOL, NETHERLANDS (NLAMS)",
         "WROCLAW, POLAND (PLWRO)"]
MOST_USED = "most used on this template's jobs"


def _air(db, values, *, own=("(NLAMS) Amsterdam",) * 5, others=(), guesses=(), mode="Air Export"):
    from app.models.custom_field import CustomField

    t = make_tenant(db)
    cols = [("Loading_Port", "PORT OF LOADING"), ("Discharge_Port_Code", "PORT OF DISCHARGE"),
            ("Discharge_Country_Code", "Discharge Country"), ("Destination_Port_Code", "Port of Destination"),
            ("Destination_Country_Code", "country_of_final_destination")]
    g = TemplateGroup(tenant_id=t.id, name="Air Export", status="approved", mode=mode, entry_mode="excel",
                      excel_config={"sheets": [{"sheet": "GENERAL", "columns": [
                          {"column": "A", "header": h, "field": f} for h, f in cols]}]})
    db.add(g)
    db.commit()
    for label, opts in (("PORT OF DISCHARGE", PORTS), ("Port of Destination", PORTS),
                        ("PORT OF LOADING", ["Bangalore (INBLR4)", "Chennai (INMAA4)"])):
        db.add(CustomField(tenant_id=t.id, group_id=g.id, label_name=label, fixed_options=opts))
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-A1", status="extracted")
    db.add(job)
    db.commit()
    base = {"ERP Consignee Name": NOKIA, **{f: None for _h, f in cols}}
    for label, v in {**base, **values}.items():
        db.add(JobFieldValue(tenant_id=t.id, job_id=job.id, label_name=label, extracted_value=v))
    if guesses:
        job.auto_erp_items = {"items": [{"key": lb, "label": lb, "value": v, "how": MOST_USED, "status": "default"}
                                        for lb, v in guesses]}
    for i, (party, p) in enumerate([(NOKIA, p) for p in own] + [("SOMEONE ELSE", p) for p in others]):
        db.add(ErpJobRegister(tenant_id=t.id, erp_job_no=f"MAA/AE/{i:05d}/26-27", job_type="Export", trans_mode="Air",
                              party_name=party, dest_port=p, load_port="(INMAA4) Chennai Air Cargo"))
    db.commit()
    return job


def test_an_empty_port_follows_the_jobs_country_not_other_jobs(db_session):
    """JOB-5B63CC: the invoice prints only "Country of Destination NL"; Zhengzhou was entered."""
    job = _air(db_session, {"country_of_final_destination": "NL"})
    items = []
    fill_ports(db_session, job, items)
    for label in ("PORT OF DISCHARGE", "Port of Destination"):
        assert _val(db_session, job, label).value == "AMSTERDAM, SCHIPHOL, NETHERLANDS (NLAMS)"
    assert _val(db_session, job, "Discharge Country").value == "NL"
    assert _val(db_session, job, "PORT OF LOADING").value == "Chennai (INMAA4)"
    status = {i["label"]: i["status"] for i in items}
    assert status["PORT OF DISCHARGE"] == status["Port of Destination"] == status["PORT OF LOADING"] == "confirm"


def test_a_retry_replaces_an_earlier_guess(db_session):
    job = _air(db_session, {"Discharge Country Code": "NL", "PORT OF DISCHARGE": PORTS[0], "Port of Destination": PORTS[1],
                            "PORT OF LOADING": "Bangalore (INBLR4)"},
               guesses=[("PORT OF DISCHARGE", PORTS[0]), ("Port of Destination", PORTS[1]),
                        ("PORT OF LOADING", "Bangalore (INBLR4)")])
    refresh_for_retry(db_session, job)
    assert _val(db_session, job, "PORT OF DISCHARGE").value == PORTS[2]
    assert _val(db_session, job, "Port of Destination").value == PORTS[2]
    assert _val(db_session, job, "PORT OF LOADING").value == "Chennai (INMAA4)"
    assert MOST_USED not in {i["how"] for i in job.auto_erp_items["items"]}


def test_a_port_that_was_read_stays_and_gives_its_country(db_session):
    job = _air(db_session, {"PORT OF DISCHARGE": PORTS[3], "Port of Destination": PORTS[3],
                            "country_of_final_destination": "NL"})
    fill_ports(db_session, job, [])
    assert _val(db_session, job, "PORT OF DISCHARGE").value == PORTS[3]
    assert _val(db_session, job, "Discharge Country").value == "PL"


def test_another_exporters_habit_helps_only_when_nearly_all_agree(db_session):
    job = _air(db_session, {"country_of_final_destination": "NL"}, own=(), others=["(NLAMS) Amsterdam"] * 4)
    fill_ports(db_session, job, [])
    assert _val(db_session, job, "PORT OF DISCHARGE").value == PORTS[2]


def test_without_a_habit_or_a_country_the_port_is_left_for_a_person(db_session):
    job = _air(db_session, {"PORT OF DISCHARGE": PORTS[0]}, guesses=[("PORT OF DISCHARGE", PORTS[0])])
    items = []
    fill_ports(db_session, job, items)
    assert not _val(db_session, job, "PORT OF DISCHARGE").value and not _val(db_session, job, "Discharge Country").value
    row = next(i for i in items if i["label"] == "PORT OF DISCHARGE")
    assert row["status"] == "confirm" and "please pick it" in row["how"]


def test_a_persons_port_is_never_replaced(db_session):
    job = _air(db_session, {"country_of_final_destination": "NL"})
    fv = _val(db_session, job, "PORT OF DISCHARGE")
    fv.corrected_value = PORTS[3]
    db_session.commit()
    fill_ports(db_session, job, [])
    assert _val(db_session, job, "PORT OF DISCHARGE").value == PORTS[3]


def test_auto_erp_never_fills_a_foreign_port_with_the_most_used_one(db_session):
    from app.core.auto_erp_complete import complete_for_erp, fill_job_values

    job = _air(db_session, {"country_of_final_destination": "NL"})
    fill_job_values(db_session, job)
    assert not _val(db_session, job, "PORT OF DISCHARGE").value
    assert _val(db_session, job, "PORT OF LOADING").value          # an Indian port still gets its usual choice
    g = db_session.get(TemplateGroup, job.group_id)
    values, _rows, _notes = complete_for_erp(db_session, job, g.excel_config, {"PORT OF DISCHARGE": ""}, {})
    assert not values.get("PORT OF DISCHARGE")


def test_an_import_keeps_the_most_used_rule(db_session):
    from app.core.export_ports import abroad_labels

    assert abroad_labels(db_session, _air(db_session, {}, mode="Air Import")) == set()


def test_a_printed_port_that_is_not_on_the_list_is_said_so(db_session):
    job = _air(db_session, {"country_of_final_destination": "NL", "PORT OF DISCHARGE": "EINDHOVEN"})
    items = []
    fill_ports(db_session, job, items)
    assert _val(db_session, job, "PORT OF DISCHARGE").value == PORTS[2]
    assert "'EINDHOVEN' is not on the list" in next(i for i in items if i["label"] == "PORT OF DISCHARGE")["how"]


def test_another_exporters_habit_never_replaces_a_printed_port(db_session):
    other = _air(db_session, {"country_of_final_destination": "NL", "PORT OF DISCHARGE": "EINDHOVEN"},
                 own=(), others=["(NLAMS) Amsterdam"] * 4)
    fill_ports(db_session, other, [])
    assert _val(db_session, other, "PORT OF DISCHARGE").value == "EINDHOVEN"


def _two_papers(db, invoice, packing):
    """The Air Export template: the ERP column reads the INVOICE's own box (from_document)."""
    from app.models.template_document import TemplateDocument

    job = _air(db, {"PORT OF DISCHARGE": invoice, "country_of_final_destination": "NL"}, own=())
    g = db.get(TemplateGroup, job.group_id)
    cfg = {"sheets": [{"sheet": "GENERAL", "columns": [
        {**c, **({"from_document": "INVOICE"} if c["header"] == "Discharge_Port_Code" else {})}
        for c in g.excel_config["sheets"][0]["columns"]]}]}
    g.excel_config = cfg
    papers = [TemplateDocument(tenant_id=job.tenant_id, group_id=g.id, name=n, doc_type=t)
              for n, t in (("INVOICE", "Invoice"), ("Packing List", "PackingList"))]
    db.add_all(papers)
    db.flush()
    own = _val(db, job, "PORT OF DISCHARGE")
    own.template_document_id = papers[0].id
    db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name="PORT OF DISCHARGE",
                         template_document_id=papers[1].id, extracted_value=packing))
    db.commit()
    return job, own


def test_a_port_only_on_the_packing_list_goes_into_the_invoices_box(db_session):
    """JOB-8B9E70: the ERP said Discharge_Port_Code is mandatory while the packing list's box held it."""
    job, own = _two_papers(db_session, None, PORTS[2])
    items = []
    fill_ports(db_session, job, items)
    assert own.value == PORTS[2] and "Packing List" in own.source_note
    assert [i["status"] for i in items if i["label"] == "PORT OF DISCHARGE"] == ["confirm"]


def test_the_invoices_own_port_is_never_replaced_by_another_papers(db_session):
    job, own = _two_papers(db_session, PORTS[1], PORTS[2])
    fill_ports(db_session, job, [])
    assert own.value == PORTS[1]


def test_a_port_in_another_country_than_the_jobs_is_not_taken_over(db_session):
    job, own = _two_papers(db_session, None, PORTS[2])
    for fv in db_session.query(JobFieldValue).filter_by(job_id=job.id, label_name="Discharge Country"):
        fv.extracted_value = "US"
    db_session.commit()
    fill_ports(db_session, job, [])
    assert not own.value
