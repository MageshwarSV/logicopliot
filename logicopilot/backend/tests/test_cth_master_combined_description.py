"""Combined Description from the CTH Master row behind each line's CTH (2026-12-08).

"Based on the CTH, the part code and description need to be taken in the Combined Description.
If the user changes the CTH, analyse it and enter the correct part code and description." The
two pieces cth_master_pick.PART_PIECE / DESC_PIECE pick the dump row: the part's own row when it
carries the line's CTH, else a variant of the same part carrying it, else the row carrying it whose
description is closest. A changed CTH - typed on one line or carried to several - rebuilds the
line. Synthetic data only."""
import pytest

from app.api.v1.jobs import rebuild_party_composites
from app.core import cth_master_pick as pick
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault
from app.models.custom_field import CustomField
from app.models.field_value_edit import FieldValueEdit
from app.models.job import Job, JobDocument, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN
from tests.conftest import login, make_tenant, make_user

ROWS = [
    ("7001.02", "FRONT PANEL C3", "85177990"),
    ("7001.03", "FRONT PANEL C3", "39199010"),
    ("P100", "SMP ADAPTER L10.95", "85366990"),
    ("P200", "SMP ADAPTER L10.95 GOLD", "85369090"),
    ("P300", "CABLE ASSEMBLY", "85444299"),
]
INDEX = pick.RowIndex(ROWS)
PARTY = "ACME NETWORKS PRIVATE LIMITED"
FORMAT = [{"fixed": "("}, pick.PART_PIECE, {"fixed": ")"}, pick.DESC_PIECE]
SEPS = ["", "", "", " "]


def test_the_parts_own_row_when_it_carries_the_cth():
    assert pick.pick_row(INDEX, ["P100"], "85366990", ["SMP ADAPTER L10.9"])[:2] == ("P100", "SMP ADAPTER L10.95")
    # No CTH yet: the part's own row.
    assert pick.pick_row(INDEX, ["P100"], "", [])[:2] == ("P100", "SMP ADAPTER L10.95")


def test_a_variant_of_the_same_part_follows_the_cth():
    assert pick.pick_row(INDEX, ["7001"], "39199010", [])[:2] == ("7001.03", "FRONT PANEL C3")
    assert pick.pick_row(INDEX, ["7001.02"], "39199010", [])[:2] == ("7001.03", "FRONT PANEL C3")
    assert pick.pick_row(INDEX, ["7001.03"], "8517 79 90", [])[:2] == ("7001.02", "FRONT PANEL C3")


def test_otherwise_the_closest_description_carrying_the_cth():
    assert pick.pick_row(INDEX, ["P100"], "85369090", ["SMP ADAPTER L10.9"])[:2] == (
        "P200", "SMP ADAPTER L10.95 GOLD")
    # Nothing alike enough under that CTH, an unknown part, or no CTH Master: no row.
    assert pick.pick_row(INDEX, ["P300"], "85177990", ["CABLE ASSEMBLY"]) is None
    assert pick.pick_row(INDEX, ["UNKNOWN"], "", ["ANYTHING"]) is None
    # A part the CTH Master does not have never borrows another part's row, even with the very
    # same description under its CTH.
    assert pick.pick_row(INDEX, ["P999"], "85369090", ["SMP ADAPTER L10.95 GOLD"]) is None
    assert pick.pick_row(None, ["P100"], "85366990", []) is None


@pytest.fixture()
def master(monkeypatch):
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: INDEX)


NOKIA_LINES = [  # part, invoice description, CTH, Combined Description (as built), typed by hand
    ("P100", "SMP ADAPTER L10.9", "85366990", "(P100) SMP ADAPTER L10.95", None),
    ("7001", "FRONT PANEL", "85177990", "(7001.02) FRONT PANEL C3", "TYPED BY HAND"),
    ("Z9", "WIDGET", "", "", None),
]


def _setup(client, db_session, fmt=FORMAT, seps=SEPS, lines=NOKIA_LINES):
    tenant = make_tenant(db_session)
    make_user(db_session, role=SUPER_ADMIN, email="sa-cthmaster@example.com")
    login(client, "sa-cthmaster@example.com")
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="ready")
    db_session.add(group)
    db_session.flush()
    tdoc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice")
    cth = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="CTH", kind="lookup",
                      per_row=True, ask_operator=True, lookup_key_label="Customer Part code")
    db_session.add_all([tdoc, cth])
    db_session.flush()
    dump = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Dump CTH Number",
                       kind="lookup", per_row=True, ask_operator=True,
                       lookup_key_label="Customer Part code", sync_field_ids=[cth.id])
    cd = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Combined Description",
                     kind="composite", per_row=True, composite_source_labels=["product_description"],
                     composite_separators=[""])
    db_session.add_all([dump, cd])
    db_session.flush()
    db_session.add(CompositeFieldConsigneeDefault(tenant_id=tenant.id, custom_field_id=cd.id,
                                                  consignee_key=PARTY, source_labels=fmt, separators=seps))
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-CTHM", status="extracted")
    db_session.add(job)
    db_session.flush()
    jd = JobDocument(tenant_id=tenant.id, job_id=job.id, template_document_id=tdoc.id,
                     file_path="fake/none.pdf", page_count=1)
    db_session.add(jd)
    db_session.flush()
    db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, label_name="ERP Consignee Name",
                                 extracted_value=PARTY))
    values = {}
    for row, (part, desc, code, built, typed) in enumerate(lines, start=1):
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, job_document_id=jd.id,
                                     label_name="product_description", extracted_value=desc, row_index=row))
        db_session.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, job_document_id=jd.id,
                                     label_name="Customer Part code", extracted_value=part, row_index=row))
        for field in (cth, dump):
            fv = JobFieldValue(tenant_id=tenant.id, job_id=job.id, custom_field_id=field.id,
                               label_name=field.label_name, extracted_value=code, row_index=row, set_index=1)
            db_session.add(fv)
            values[(field.label_name, row)] = fv
        fv = JobFieldValue(tenant_id=tenant.id, job_id=job.id, custom_field_id=cd.id,
                           label_name="Combined Description", extracted_value=built,
                           corrected_value=typed, row_index=row, set_index=1)
        db_session.add(fv)
        values[("Combined Description", row)] = fv
    db_session.commit()
    return job, cth, dump, cd, values


def _cd(db_session, values, row):
    fv = values[("Combined Description", row)]
    db_session.refresh(fv)
    return fv.extracted_value, fv.corrected_value


def test_built_from_the_row_behind_each_lines_cth(client, db_session, master):
    job, _cth, _dump, _cd_field, values = _setup(client, db_session)
    rebuild_party_composites(db_session, job)
    db_session.commit()
    assert _cd(db_session, values, 1) == ("(P100) SMP ADAPTER L10.95", None)
    assert _cd(db_session, values, 2) == ("(7001.02) FRONT PANEL C3", "TYPED BY HAND")
    # Not in the CTH Master: the line's own part code and the invoice's description.
    assert _cd(db_session, values, 3) == ("(Z9) WIDGET", None)


def test_a_typed_cth_takes_the_row_carrying_it(client, db_session, master):
    _job, _cth, _dump, _cd_field, values = _setup(client, db_session)
    r = client.patch(f"/api/v1/job-field-values/{values[('CTH', 1)].id}", json={"corrected_value": "85369090"})
    assert r.status_code == 200, r.text
    assert _cd(db_session, values, 1) == ("(P200) SMP ADAPTER L10.95 GOLD", None)
    # Another line is not touched.
    assert _cd(db_session, values, 2) == ("(7001.02) FRONT PANEL C3", "TYPED BY HAND")


def test_a_carried_cth_moves_to_the_variant_and_replaces_a_typed_description(client, db_session, master):
    job, _cth, dump, _cd_field, values = _setup(client, db_session)
    r = client.post(f"/api/v1/jobs/{job.id}/carry-across-rows", json={
        "custom_field_id": dump.id, "mode": "value", "value": "39199010", "previous": "85177990",
        "set_index": 1})
    assert r.status_code == 200, r.text
    assert _cd(db_session, values, 2) == ("(7001.03) FRONT PANEL C3", None)
    edit = db_session.query(FieldValueEdit).filter(FieldValueEdit.source == "cth").one()
    assert (edit.before_value, edit.after_value) == ("TYPED BY HAND", "(7001.03) FRONT PANEL C3")
    # Line 1 held a code of its own - neither its CTH nor its description moved.
    assert _cd(db_session, values, 1) == ("(P100) SMP ADAPTER L10.95", None)


def test_a_format_without_the_cth_master_is_left_alone(client, db_session, master):
    _job, _cth, _dump, _cd_field, values = _setup(
        client, db_session, fmt=[{"fixed": "("}, "Customer Part code", {"fixed": ")"}], seps=["", "", ""])
    r = client.patch(f"/api/v1/job-field-values/{values[('CTH', 1)].id}", json={"corrected_value": "85369090"})
    assert r.status_code == 200, r.text
    assert _cd(db_session, values, 1) == ("(P100) SMP ADAPTER L10.95", None)


# Flextronics Air Import (2026-12-08): "(Item Material) General Description, the document's
# description, End Use" - the CTH Master's own General Description / End Use columns.
FLEX_ROWS = [
    ("F100", "STACKED SFP CONN", "85366990", "Connector", "(Parts for Mfg of Router)"),
    ("F200", "CAP 10UF 0402", "85322400", "Capacitor", ""),
    ("F201", "CAP 22UF 0402", "85322400", "Capacitor", ""),
    ("F300", "RES 10K 0402", "85332129", "", ""),
]
FLEX_INDEX = pick.RowIndex(FLEX_ROWS, [pick.GENERAL_PIECE, pick.END_USE_PIECE])
FLEX_FORMAT = [{"fixed": "("}, pick.PART_PIECE, {"fixed": ")"}, pick.GENERAL_PIECE, "product_description",
               pick.END_USE_PIECE]
FLEX_SEPS = ["", "", "", " ", " ", " "]
FLEX_LINES = [
    ("F100", "STACKED SFP 2X6 CONN ASSY", "85366990", "", None),
    ("F300", "RES 10K 1% 0402", "85332129", "", None),
    ("Z9", "WIDGET", "85322400", "", None),
]


def test_general_description_and_end_use_come_from_the_row():
    assert pick.line_pieces(FLEX_INDEX, ["F100"], "85366990", "STACKED SFP 2X6", "F100") == {
        pick.PART_PIECE: "F100", pick.DESC_PIECE: "STACKED SFP CONN",
        pick.GENERAL_PIECE: "Connector", pick.END_USE_PIECE: "(Parts for Mfg of Router)"}
    # A CTH none of the part's rows carries, nothing alike under it: the line's own code and
    # description, the General Description that CTH usually has, the part's own End Use.
    assert pick.line_pieces(FLEX_INDEX, ["F100"], "85322400", "STACKED SFP 2X6", "F100") == {
        pick.PART_PIECE: "F100", pick.DESC_PIECE: "STACKED SFP 2X6",
        pick.GENERAL_PIECE: "Capacitor", pick.END_USE_PIECE: "(Parts for Mfg of Router)"}
    # A part the CTH Master does not have: nothing from it.
    assert pick.line_pieces(FLEX_INDEX, ["Z9"], "85322400", "WIDGET", "Z9") == {
        pick.PART_PIECE: "Z9", pick.DESC_PIECE: "WIDGET", pick.GENERAL_PIECE: "", pick.END_USE_PIECE: ""}
    # A sheet without those columns (Nokia's): blank, never borrowed from anywhere.
    assert pick.line_pieces(INDEX, ["P100"], "85366990", "", "P100")[pick.GENERAL_PIECE] == ""
    assert INDEX.columns == frozenset() and INDEX.usual_general == {}


@pytest.fixture()
def flex_master(monkeypatch):
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: FLEX_INDEX)


def test_flextronics_format_and_a_changed_hsn(client, db_session, flex_master):
    job, _cth, _dump, _cd_field, values = _setup(client, db_session, fmt=FLEX_FORMAT, seps=FLEX_SEPS,
                                                 lines=FLEX_LINES)
    rebuild_party_composites(db_session, job)
    db_session.commit()
    assert _cd(db_session, values, 1) == (
        "(F100) Connector STACKED SFP 2X6 CONN ASSY (Parts for Mfg of Router)", None)
    # Blank in the sheet: left out, with its space.
    assert _cd(db_session, values, 2) == ("(F300) RES 10K 1% 0402", None)
    assert _cd(db_session, values, 3) == ("(Z9) WIDGET", None)
    r = client.patch(f"/api/v1/job-field-values/{values[('CTH', 1)].id}", json={"corrected_value": "85322400"})
    assert r.status_code == 200, r.text
    assert _cd(db_session, values, 1) == (
        "(F100) Capacitor STACKED SFP 2X6 CONN ASSY (Parts for Mfg of Router)", None)


def test_the_optional_pieces_are_offered_only_for_a_sheet_with_those_columns(
        client, db_session, monkeypatch, tmp_path):
    from app.api.v1.jobs import _available_composite_labels
    from app.core import material_master as mm

    job, *_ = _setup(client, db_session)
    sheet = tmp_path / "master.xlsx"
    sheet.write_bytes(b"x")
    monkeypatch.setattr(mm, "master_path", lambda group_id: sheet)
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: INDEX)
    offered = [p for p in _available_composite_labels(db_session, job.group_id) if p in pick.PIECES]
    assert offered == [pick.PART_PIECE, pick.DESC_PIECE]
    monkeypatch.setattr(pick, "row_index", lambda group_id, wait=False: FLEX_INDEX)
    offered = [p for p in _available_composite_labels(db_session, job.group_id) if p in pick.PIECES]
    assert offered == list(pick.PIECES)
