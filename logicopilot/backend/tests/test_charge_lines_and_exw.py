"""RD-0029 (a charge printed among the goods) and RD-0010 (one paper of an invoice says EXW)."""
from types import SimpleNamespace as NS

import pytest

from app.api.v1.jobs import entry_values_and_rows
from app.core import exw_terms
from app.core.entry_checks import charge_lines, is_charge
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


@pytest.fixture()
def db(db_session):
    return db_session


@pytest.mark.parametrize("text, part", [
    ("FREIGHT", ""), ("FREIGHT COST", ""), ("FREIGHT COSTS", "FRACHT"), ("FREIGHT CHARGES, PACKING", "TRASP12"),
    ("PACKED AND DELIVERED AIR FREIGHT", ""), ("PACKING AND HANDLING", ""), ("SHIPPING COST", "MISC0099GS5"),
    ("SHIPPING HANDLING TEREX", "TEREX-FREIGHT"), ("Misc. Charges", ""), ("INSURANCE", "")])
def test_a_charge(text, part):
    assert is_charge(text, part)


@pytest.mark.parametrize("text, part", [
    ("PACKING", "00821180"), ("PACKING TAPE", "7QF55"), ("SHIPPING CAP", ""), ("EXPORT PACKAGING", "0001"),
    ("RETURNABLE PACKAGING CRATES", ""), ("CW CHARGER NON SLIP PAPER MAT", "EB1722"), ("GAS DISCHARGE TUBES 1400VDC", ""),
    ("ASSEMBLY, TREE LIFTING AND HANDLING TOOL", "R2055883-01"), ("H2O2 DELIVERY ASSEMBLY, PHOENIX II", ""),
    ("RECHARGEABLE LITHIUM-ION BATTERY", ""), ("FREIGHT ELEVATOR DOOR", "D-77"), ("", "")])
def test_goods_stay(text, part):
    assert not is_charge(text, part)


def _line(s, r, desc, amount="10.00"):
    return [NS(set_index=s, row_index=r, label_name="product_description", value=desc),
            NS(set_index=s, row_index=r, label_name="product_amount", value=amount)]


def test_only_the_charge_goes_and_its_money_goes_nowhere():
    assert charge_lines(_line(1, 1, "VALVE") + _line(1, 2, "FREIGHT", "215")) == ({(1, 2)}, {})


def test_misc_charges_by_name_are_the_misc_charge():
    assert charge_lines(_line(1, 1, "VALVE") + _line(1, 2, "MISC CHARGES", "1,250.50")) == ({(1, 2)}, {1: "1250.50"})


def test_an_invoice_of_charges_only_is_left_alone():
    assert charge_lines(_line(1, 1, "D.O. CHARGES") + _line(2, 1, "FREIGHT")) == (set(), {})


def _job(db, mode, lines, toi="FOB", containers=()):
    t = make_tenant(db, "Charges")
    g = TemplateGroup(tenant_id=t.id, name="G", mode=mode)
    db.add(g)
    db.flush()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Invoice", doc_type="Invoice")
    job = Job(tenant_id=t.id, group_id=g.id, reference="JOB-C1", status="extracted")
    db.add_all([inv, job])
    db.flush()

    def put(label, value, row=None, tdoc=inv.id):
        db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, template_document_id=tdoc, set_index=1, row_index=row, label_name=label,
                             extracted_value=value))
    put("Invoice No", "INV-1")
    put("TOI", toi)
    put("Currency_type", "EUR")
    for r, (desc, amount) in enumerate(lines, 1):
        put("product_description", desc, r)
        put("product_amount", amount, r)
    db.commit()
    return job


def test_the_entry_has_no_charge_line(db):
    values, rows = entry_values_and_rows(db, _job(db, "Air Import", [("VALVE", "100"), ("FREIGHT", "215"), ("PUMP", "50")]))
    assert rows["product_description"] == ["VALVE", "PUMP"] and rows["product_amount"] == ["100", "50"]
    assert not values.get("Misc Charge Amount")


@pytest.mark.parametrize("toi, misc", [("FOB", "25.00"), ("CIF", None)])
def test_the_misc_line_becomes_the_misc_charge(db, toi, misc):
    values, rows = entry_values_and_rows(db, _job(db, "Air Import", [("VALVE", "100"), ("MISC CHARGES", "25")], toi))
    assert rows["product_description"] == ["VALVE"]
    assert values.get("Misc Charge Amount") == misc and values.get("Misc_Charge_Currency") == ("EUR" if misc else None)


def test_an_export_is_not_touched(db):
    _, rows = entry_values_and_rows(db, _job(db, "Air Export", [("VALVE", "100"), ("FREIGHT", "215")]))
    assert rows["product_description"] == ["VALVE", "FREIGHT"]


def test_exw_wins_only_where_it_is_printed():
    papers = [("a", "FOB"), ("b", "CIF")]
    assert exw_terms.settle(papers, lambda d: d == "a") == ["b"]
    assert exw_terms.settle(papers, lambda d: False) == []
    assert exw_terms.settle([("a", "CIF"), ("b", "C&F")], lambda d: True) == []
    assert exw_terms.settle([("a", "FOB"), ("b", "FOB")], lambda d: 1 / 0) == []      # nothing is asked
    assert exw_terms.says_exw("Terms: Ex Works Cork") and exw_terms.says_exw("EXW") and not exw_terms.says_exw("Next work")


def _papers(db, mode="Air Import", typed=None, text="Delivery: EXW Cork, Ireland - invoice 3718 of 22 December 2026"):
    job = _job(db, mode, [("GLASS", "885")])
    db.query(JobFieldValue).filter_by(job_id=job.id, label_name="TOI").delete()
    inv = db.query(TemplateDocument).filter_by(group_id=job.group_id).one()
    for value, body in (("FOB", text), ("CIF", "Commercial invoice, Delivered at Place, " + "x" * 60)):
        d = JobDocument(job_id=job.id, tenant_id=job.tenant_id, template_document_id=inv.id, extracted_json={"text": body})
        db.add(d)
        db.flush()
        db.add(JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, template_document_id=inv.id, job_document_id=d.id, set_index=1,
                             label_name="TOI", extracted_value=value, corrected_value=typed if value == "CIF" else None))
    db.commit()
    return job


def _terms(db, job):
    return sorted(fv.value for fv in db.query(JobFieldValue).filter_by(job_id=job.id, label_name="TOI"))


@pytest.mark.parametrize("kwargs, after", [
    ({}, ["FOB", "FOB"]),
    ({"text": "Delivery: FCA Cork, Ireland - invoice 3718 of 22 December 2026, thank you"}, ["CIF", "FOB"]),
    ({"typed": "CIF"}, ["CIF", "FOB"]),
    ({"mode": "Air Export"}, ["CIF", "FOB"])])
def test_exw_on_a_job(db, tmp_path, kwargs, after):
    job = _papers(db, **kwargs)
    exw_terms.apply(db, job, lambda d: tmp_path / d)
    assert _terms(db, job) == after


def test_a_scan_is_asked(db, tmp_path, monkeypatch):
    job = _papers(db, text="")
    for d in db.query(JobDocument).filter_by(job_id=job.id):
        (tmp_path / d.id / "pages").mkdir(parents=True)
        (tmp_path / d.id / "pages" / "page_1.png").write_bytes(b"x")
    monkeypatch.setattr("app.core.extraction.extract_document_fields_from_images",
                        lambda pages, fields, **k: {fields[0]["label"]: "Ex Works"})
    assert exw_terms.apply(db, job, lambda d: tmp_path / d) == 1 and _terms(db, job) == ["FOB", "FOB"]
