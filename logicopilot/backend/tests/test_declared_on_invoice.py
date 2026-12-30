"""An EPCG licence number printed once on the invoice makes every line of it Scheme Code 43
(MAA/SE/04473, 30 Dec 2026, RD-0068: 28 lines went out 00 and 45 went out 12)."""
import importlib.util
import re
import uuid
from pathlib import Path

import pytest

from app.core import declared_on_invoice as doi

_p = Path(__file__).resolve().parents[2] / "deploy" / "oneoff" / "epcg_scheme_43.py"


def _rule():
    """The very setting the set-up script writes."""
    spec = importlib.util.spec_from_file_location("epcg_scheme_43", _p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.RULE


PRINTED = [
    ("Signature & Date\nEPCG LICENCE NO 0431011382\nExport with Duty payment IGST AMT @18%", "0431011382"),
    ("AGAINST MACHINE IMPORTED\nUNDER EPCG LICENCE NO. 3231007411 Dt.27-08-2024", "3231007411"),
    ("UNDER EPCG LICENSE NO.3231005387 Dated 11-08-2023", "3231005387"),
    ("WE EXPORT THIS CONSIGNMENT UNDER EPCG SCHEME LICENCE NO. 0431009983 & 16/07/2025", "0431009983"),
    ("IMPORT AND EXPORT CODE NO.04880 33471. EPCG\nAuthorisation No.0431007998 Dt.13.08.202", "0431007998"),
    ("This export Shipment is covered under EPCG No: 0431008802 Dt.30.12.2024.", "0431008802"),
    ("4.CLEARED UNDER EPCG LICENCE VIDE NO.0731013753 Dt 25/02/2025", "0731013753"),
]
NOT_PRINTED = [
    "EPCG License No:\n\nAcknowledgment for LUT (ARN No) AD2903260196223 DT. 12/03/2026",
    "LUT : AD330326058725Z\nEPCG LIC No: ADV LIC No:\nFor POLYHOSE INDIA PRIVATE LIMITED.",
    "EPCG License\nFile\nSupply meant for export under bond\nwithout payment of Integrated Tax.",
    "EPCG Lic.No. :\nLUT/BOND No/Date.: LUT NO-AD360326022263F DATE: 30/03/2026",
    "Acknowledgement EPCG FILE NO, LIC No & Date: (If LIC prior to 2001)",
    "IEC 0431011382 only, no such licence",
]


@pytest.mark.parametrize("text,number", PRINTED)
def test_a_printed_licence_number_is_found(text, number):
    assert re.search(_rule()["find"], text).group(1) == number


@pytest.mark.parametrize("text", NOT_PRINTED)
def test_an_empty_label_is_not_a_licence(text):
    assert re.search(_rule()["find"], text) is None


def test_the_setting_is_checked():
    for bad in (None, {}, {"find": "x"}, {"find": "x", "then": "43"}, {"find": "(", "then": "43", "instead_of": ["00"]}):
        with pytest.raises(ValueError):
            doi.clean_rule(bad)
    good = {"field": "Scheme Code", "declared": _rule()}
    assert doi.rules({"sheets": [{"columns": [good, {"field": "#row", "declared": _rule()}, {"field": "A"},
                                              {"field": "B", "declared": {"find": "("}}]}]}) == [("Scheme Code", _rule())]


def _job(db, config=True):
    from app.models.job import Job, JobDocument
    from app.models.template_document import TemplateDocument
    from app.models.template_group import TemplateGroup
    from tests.conftest import make_tenant

    t = make_tenant(db, name=f"T-{uuid.uuid4().hex[:5]}")
    cols = [{"header": "Exim_Scheme_Code", "field": "Scheme Code", "value": "00", **({"declared": _rule()} if config else {})}]
    g = TemplateGroup(tenant_id=t.id, name="Sea", status="approved", mode="Sea Export",
                      excel_config={"sheets": [{"sheet": "ITEMS", "columns": cols}]})
    db.add(g)
    db.flush()
    inv = TemplateDocument(tenant_id=t.id, group_id=g.id, name="INVOICE")
    pl = TemplateDocument(tenant_id=t.id, group_id=g.id, name="Packing List")
    job = Job(tenant_id=t.id, group_id=g.id, reference=f"JOB-{uuid.uuid4().hex[:6]}", status="extracted")
    db.add_all([inv, pl, job])
    db.flush()

    def doc(tdoc, pages, set_index):
        d = JobDocument(tenant_id=t.id, job_id=job.id, template_document_id=tdoc.id, set_index=set_index,
                        extracted_json={"document": tdoc.name, "pages": pages})
        db.add(d)
        db.flush()
        return d
    return t, job, inv, pl, doc


def _lines(db, t, job, doc, values, set_index=1, corrected=None):
    from app.models.job import JobFieldValue

    out = [JobFieldValue(tenant_id=t.id, job_id=job.id, job_document_id=doc.id, template_document_id=doc.template_document_id,
                         set_index=set_index, row_index=i, label_name="Scheme Code", extracted_value=v,
                         corrected_value=(corrected or {}).get(i)) for i, v in enumerate(values, 1)]
    db.add_all(out)
    db.flush()
    return out


def test_the_last_page_decides_every_line(db_session):
    t, job, inv, _pl, doc = _job(db_session)
    d = doc(inv, ["lines 1 to 3", "lines 4 to 8\nEPCG LICENCE NO 0431011382"], 1)
    rows = _lines(db_session, t, job, d, ["00", "", "19", "12", "43", "21", "12", "41"], corrected={7: "19"})
    assert doi.safe_apply(db_session, job) == 4
    # another scheme that is named (21, 41) stays, and so does what the operator typed on line 7
    assert [r.extracted_value for r in rows] == ["43", "43", "43", "43", "43", "21", "12", "41"]
    assert rows[6].corrected_value == "19"
    assert (rows[0].value_source, rows[0].source_note) == ("declared", "EPCG licence number: 0431011382 (read as 00)")
    assert rows[4].value_source is None
    assert doi.safe_apply(db_session, job) == 0


def test_only_the_invoice_that_prints_it(db_session):
    t, job, inv, pl, doc = _job(db_session)
    one = doc(inv, ["EPCG License No:"], 1)
    two = doc(inv, ["no licence here"], 2)
    three = doc(inv, ["no licence here either"], 3)
    doc(pl, ["CLEARED UNDER EPCG LICENCE VIDE NO.0731013753"], 3)          # invoice 3's own packing list
    a, b, c = (_lines(db_session, t, job, d, ["19"], n)[0] for n, d in ((1, one), (2, two), (3, three)))
    assert doi.safe_apply(db_session, job) == 1
    assert (a.extracted_value, b.extracted_value, c.extracted_value) == ("19", "19", "43")


def test_a_template_without_the_setting_is_untouched(db_session):
    t, job, inv, _pl, doc = _job(db_session, config=False)
    r = _lines(db_session, t, job, doc(inv, ["EPCG LICENCE NO 0431011382"], 1), ["00"])[0]
    assert doi.safe_apply(db_session, job) == 0 and r.extracted_value == "00"
