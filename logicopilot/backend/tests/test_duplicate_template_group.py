"""POST /template-groups/{group_id}/duplicate - deep-copies a whole template set. Had zero
test coverage before this file. Covers both the pre-existing same-tenant behavior (regression
protection for code this change modified) and the new cross-tenant behavior: duplicating an
already-trained template directly into a brand-new tenant as a fully independent copy."""
from app.models.cross_doc_link import CrossDocLink
from app.models.custom_field import CustomField
from app.models.field_mark import FieldMark
from app.models.job import Job
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.user import SUPER_ADMIN, TENANT_ADMIN
from app.models.user_template import UserTemplateAssignment
from tests.conftest import login, make_tenant, make_user


def _build_trained_group(db_session, tenant, *, mode="Sea Import"):
    group = TemplateGroup(tenant_id=tenant.id, name="Sea Import", mode=mode, status="approved",
                          ruling_prompt="some ruling", entry_mode="fields",
                          excel_config={"sheets": ["INVOICES"]},
                          pull_email="docs@customer.com")
    db_session.add(group)
    db_session.commit()
    db_session.refresh(group)

    doc = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice",
                           doc_type="Invoice", order_index=0, is_required=True)
    db_session.add(doc)
    db_session.commit()
    db_session.refresh(doc)

    mark = FieldMark(tenant_id=tenant.id, document_id=doc.id, label_name="invoice_number",
                     page_number=1, x=0.1, y=0.1, width=0.1, height=0.1,
                     extraction_prompt="the invoice number", is_multi_value=True,
                     standalone_multi_value=True, standalone_group_heading="Container",
                     is_target_value=True, fuzzy_match=True)
    db_session.add(mark)
    db_session.commit()
    db_session.refresh(mark)

    hardcoded = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="GST Number",
                            kind="hardcoded", hardcoded_value="33AAACY1234D1Z1")
    lookup = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="CTH", kind="lookup",
                         lookup_key_label="material_code",
                         lookup_match_columns=["material"], lookup_return_column="cth",
                         per_row=True, is_target_value=True, fuzzy_match=True,
                         example_value="8501")
    db_session.add_all([hardcoded, lookup])
    db_session.commit()
    db_session.refresh(hardcoded)
    db_session.refresh(lookup)

    # A picker pair: "dump" is written INTO by the operator's pick, paired with "lookup", and
    # also keeps "synced" in step with it.
    synced = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="RITC No.",
                         kind="lookup", lookup_key_label="material_code")
    db_session.add(synced)
    db_session.commit()
    db_session.refresh(synced)
    dump = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Dump CTH Number",
                       kind="hardcoded", paired_custom_field_id=lookup.id,
                       picker_heading="CTH - pick which one is right",
                       sync_field_ids=[synced.id])
    db_session.add(dump)
    db_session.commit()
    db_session.refresh(dump)

    composite = CustomField(tenant_id=tenant.id, group_id=group.id, label_name="Combined Desc",
                            kind="composite", composite_source_labels=["invoice_number",
                                                                       {"fixed": " - "}])
    db_session.add(composite)
    db_session.commit()
    db_session.refresh(composite)

    mark_link = CrossDocLink(tenant_id=tenant.id, group_id=group.id, source_mark_id=mark.id,
                             target_mark_id=mark.id, condition="must_equal")
    cf_link = CrossDocLink(tenant_id=tenant.id, group_id=group.id,
                           source_custom_field_id=lookup.id, target_mark_id=mark.id,
                           condition="must_equal")
    db_session.add_all([mark_link, cf_link])
    db_session.commit()

    return group, doc, mark, {"hardcoded": hardcoded, "lookup": lookup, "synced": synced,
                              "dump": dump, "composite": composite}


def _login_super_admin(client, db_session, email="dup-sa@example.com"):
    make_user(db_session, role=SUPER_ADMIN, email=email)
    login(client, email)


def test_same_tenant_duplicate_lands_in_the_same_tenant(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, *_ = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_id = resp.json()["id"]
    copy = db_session.get(TemplateGroup, copy_id)
    assert copy.tenant_id == tenant.id
    assert copy.pull_email is None  # never copied, same-tenant or not


def test_same_tenant_duplicate_still_copies_hardcoded_value_verbatim(client, db_session):
    """The one behavioral difference between same-tenant and cross-tenant - proven here so a
    future change can't quietly blank this out for the same-tenant case too."""
    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_cf = (db_session.query(CustomField)
              .filter(CustomField.group_id == resp.json()["id"], CustomField.label_name == "GST Number")
              .one())
    assert copy_cf.hardcoded_value == "33AAACY1234D1Z1"


def test_same_tenant_name_clash_is_still_scoped_to_that_tenant(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, *_ = _build_trained_group(db_session, tenant)
    other = TemplateGroup(tenant_id=tenant.id, name="Already Taken", mode="Sea Import", status="draft")
    db_session.add(other)
    db_session.commit()
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Already Taken"})
    assert resp.status_code == 409


def test_cross_tenant_duplicate_lands_in_the_destination_tenant(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="New Customer Co")
    group, doc, mark, fields = _build_trained_group(db_session, source_tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                       json={"name": "Sea Import", "destination_tenant_id": dest_tenant.id})
    assert resp.status_code == 201, resp.text
    copy = db_session.get(TemplateGroup, resp.json()["id"])
    assert copy.tenant_id == dest_tenant.id
    assert copy.tenant_id != source_tenant.id

    copy_doc = db_session.query(TemplateDocument).filter(TemplateDocument.group_id == copy.id).one()
    assert copy_doc.tenant_id == dest_tenant.id
    copy_mark = db_session.query(FieldMark).filter(FieldMark.document_id == copy_doc.id).one()
    assert copy_mark.tenant_id == dest_tenant.id


def test_cross_tenant_duplicate_blanks_hardcoded_value(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="New Customer Co")
    group, doc, mark, fields = _build_trained_group(db_session, source_tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                       json={"name": "Sea Import", "destination_tenant_id": dest_tenant.id})
    assert resp.status_code == 201, resp.text
    copy_cf = (db_session.query(CustomField)
              .filter(CustomField.group_id == resp.json()["id"], CustomField.label_name == "GST Number")
              .one())
    assert copy_cf.hardcoded_value is None


def test_cross_tenant_name_clash_check_is_scoped_to_the_destination_only(client, db_session):
    """The SAME name already existing in the SOURCE tenant must never block a cross-tenant
    copy - only a clash in the destination tenant should."""
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="New Customer Co")
    group, *_ = _build_trained_group(db_session, source_tenant)  # named "Sea Import"
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                       json={"name": "Sea Import", "destination_tenant_id": dest_tenant.id})
    assert resp.status_code == 201, resp.text

    # Now a real clash: the destination tenant already has a group with this name.
    resp2 = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                        json={"name": "Sea Import", "destination_tenant_id": dest_tenant.id})
    assert resp2.status_code == 409


def test_cross_tenant_duplicate_refused_when_destination_not_licensed_for_the_mode(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="New Customer Co", allowed_modes=["Air Import"])
    group, *_ = _build_trained_group(db_session, source_tenant, mode="Sea Import")
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                       json={"name": "Sea Import", "destination_tenant_id": dest_tenant.id})
    assert resp.status_code == 400
    assert "Sea Import" in resp.json()["detail"]


def test_cross_tenant_duplicate_refused_for_an_unknown_destination_tenant(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    group, *_ = _build_trained_group(db_session, source_tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate",
                       json={"name": "Sea Import", "destination_tenant_id": "does-not-exist"})
    assert resp.status_code == 404


def test_all_field_mark_columns_survive_a_duplicate(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_doc = db_session.query(TemplateDocument).filter(TemplateDocument.group_id == resp.json()["id"]).one()
    copy_mark = db_session.query(FieldMark).filter(FieldMark.document_id == copy_doc.id).one()
    assert copy_mark.standalone_multi_value is True
    assert copy_mark.standalone_group_heading == "Container"
    assert copy_mark.is_target_value is True
    assert copy_mark.fuzzy_match is True


def test_all_custom_field_columns_survive_a_duplicate(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_group_id = resp.json()["id"]
    copy_lookup = (db_session.query(CustomField)
                  .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "CTH")
                  .one())
    assert copy_lookup.lookup_key_label == "material_code"
    assert copy_lookup.lookup_match_columns == ["material"]
    assert copy_lookup.lookup_return_column == "cth"
    assert copy_lookup.per_row is True
    assert copy_lookup.is_target_value is True
    assert copy_lookup.fuzzy_match is True
    assert copy_lookup.example_value == "8501"

    copy_composite = (db_session.query(CustomField)
                      .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "Combined Desc")
                      .one())
    assert copy_composite.composite_source_labels == ["invoice_number", {"fixed": " - "}]


def test_paired_custom_field_id_and_sync_field_ids_are_remapped_not_dropped(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_group_id = resp.json()["id"]

    copy_dump = (db_session.query(CustomField)
                .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "Dump CTH Number")
                .one())
    copy_lookup = (db_session.query(CustomField)
                  .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "CTH")
                  .one())
    copy_synced = (db_session.query(CustomField)
                  .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "RITC No.")
                  .one())

    assert copy_dump.picker_heading == "CTH - pick which one is right"
    # Must point at the NEW copy's own lookup field, never the original's id.
    assert copy_dump.paired_custom_field_id == copy_lookup.id
    assert copy_dump.paired_custom_field_id != fields["lookup"].id
    assert copy_dump.sync_field_ids == [copy_synced.id]


def test_cross_doc_link_sourced_from_a_custom_field_survives_a_duplicate(client, db_session):
    """Previously silently dropped - only mark-sourced links survived."""
    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (v2)"})
    assert resp.status_code == 201, resp.text
    copy_group_id = resp.json()["id"]

    copy_lookup = (db_session.query(CustomField)
                  .filter(CustomField.group_id == copy_group_id, CustomField.label_name == "CTH")
                  .one())
    copy_links = db_session.query(CrossDocLink).filter(CrossDocLink.group_id == copy_group_id).all()
    cf_sourced = [l for l in copy_links if l.source_custom_field_id is not None]
    assert len(cf_sourced) == 1
    assert cf_sourced[0].source_custom_field_id == copy_lookup.id

    mark_sourced = [l for l in copy_links if l.source_mark_id is not None]
    assert len(mark_sourced) == 1


# ---------------------------------------------------------------------------
# PATCH /template-groups/{id}/tenant - reassign an EXISTING group's tenant
# ---------------------------------------------------------------------------

def test_reassigns_tenant_and_cascades_every_child_row(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari")
    group, doc, mark, fields = _build_trained_group(db_session, source_tenant)
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 200, resp.text
    assert resp.json()["tenant_id"] == dest_tenant.id

    db_session.refresh(group)
    assert group.tenant_id == dest_tenant.id
    db_session.refresh(doc)
    assert doc.tenant_id == dest_tenant.id
    db_session.refresh(mark)
    assert mark.tenant_id == dest_tenant.id
    for cf in fields.values():
        db_session.refresh(cf)
        assert cf.tenant_id == dest_tenant.id


def test_user_template_assignment_is_deleted_not_moved(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari")
    group, *_ = _build_trained_group(db_session, source_tenant)
    operator = make_user(db_session, role="operator", tenant=source_tenant, email="op-move@example.com")
    db_session.add(UserTemplateAssignment(tenant_id=source_tenant.id, user_id=operator.id, group_id=group.id))
    db_session.commit()
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 200, resp.text
    assert db_session.query(UserTemplateAssignment).filter(
        UserTemplateAssignment.group_id == group.id).count() == 0


def test_refused_when_the_group_already_has_a_job_no_partial_mutation(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari")
    group, doc, mark, fields = _build_trained_group(db_session, source_tenant)
    db_session.add(Job(tenant_id=source_tenant.id, group_id=group.id, reference="JOB-EXISTS", status="extracted"))
    db_session.commit()
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 409
    assert "duplicate" in resp.json()["detail"].lower()

    # No partial mutation - everything still shows the ORIGINAL tenant.
    db_session.refresh(group)
    assert group.tenant_id == source_tenant.id
    db_session.refresh(doc)
    assert doc.tenant_id == source_tenant.id
    db_session.refresh(mark)
    assert mark.tenant_id == source_tenant.id


def test_name_clash_in_the_destination_tenant_is_refused(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari")
    group, *_ = _build_trained_group(db_session, source_tenant)  # named "Sea Import"
    existing = TemplateGroup(tenant_id=dest_tenant.id, name="Sea Import", mode="Sea Import", status="draft")
    db_session.add(existing)
    db_session.commit()
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 409


def test_refused_when_destination_not_licensed_for_the_mode(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari", allowed_modes=["Air Import"])
    group, *_ = _build_trained_group(db_session, source_tenant, mode="Sea Import")
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 400


def test_refused_for_an_unknown_destination_tenant(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    group, *_ = _build_trained_group(db_session, source_tenant)
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": "does-not-exist"})
    assert resp.status_code == 404


def test_tenant_admin_is_refused_super_admin_only(client, db_session):
    source_tenant = make_tenant(db_session, name="4S Logistics")
    dest_tenant = make_tenant(db_session, name="Bhuvaneswari")
    group, *_ = _build_trained_group(db_session, source_tenant)
    admin = make_user(db_session, role=TENANT_ADMIN, tenant=source_tenant, email="ta-move@example.com")
    login(client, admin.email)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": dest_tenant.id})
    assert resp.status_code == 403


def test_same_tenant_is_a_harmless_no_op(client, db_session):
    tenant = make_tenant(db_session, name="4S Logistics")
    group, *_ = _build_trained_group(db_session, tenant)
    _login_super_admin(client, db_session)

    resp = client.patch(f"/api/v1/template-groups/{group.id}/tenant",
                        json={"tenant_id": tenant.id})
    assert resp.status_code == 200, resp.text
    assert resp.json()["tenant_id"] == tenant.id


# ---- Every setting, the field order and the Screen Designer layouts (22 Dec 2026) -------------
# SIT "Sea/Air Export Pharma" was copied from Sea Export and lost its screen names, dropdown lists,
# widths, show_if rules, hidden boxes, field order and both screen layouts - the job screen came
# out in a different order.

def _dup(client, group):
    resp = client.post(f"/api/v1/template-groups/{group.id}/duplicate", json={"name": "Sea Import (copy)"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_every_column_of_a_field_is_copied_except_its_own_keys(client, db_session):
    from datetime import datetime, timezone

    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    mark.display_label, mark.fixed_options, mark.dropdown_style = "Invoice No", ["A:Alpha", "B"], "search"
    mark.full_width, mark.multiline, mark.date_picker, mark.date_format = True, True, True, "%d/%m/%Y"
    mark.show_if, mark.field_order, mark.validation_pattern = {"field": "Scheme Code", "in": ["19"]}, 3, r"^\d+$"
    mark.ai_aided_prompt, mark.reference_document = "Port Name (UN/LOCODE)", {"name": "DEEC declaration"}
    cf = fields["hardcoded"]
    cf.display_label, cf.hidden_from_capture, cf.field_order, cf.third_width = "GST No", True, 2, True
    cf.fixed_options, cf.display_document_id, cf.standalone_group_heading = ["P:Paid", "NA"], doc.id, "Party"
    cf.requires_value_of = "CTH"
    doc.manual_entry_when_missing = True
    group.use_customs_tariff, group.auto_extract, group.docket_format = True, False, "short"
    group.erp_column_rules = {"ITEMS|SQC_Quantity_Unit_Code": {"tariff_unit_of": "RITC"},
                              "_suggested": {"ITEMS|X": {"rule": {"required": True}}}}
    db_session.commit()
    _login_super_admin(client, db_session)
    copy_id = _dup(client, group)

    copy_group = db_session.get(TemplateGroup, copy_id)
    copy_doc = db_session.query(TemplateDocument).filter(TemplateDocument.group_id == copy_id).one()
    copy_mark = db_session.query(FieldMark).filter(FieldMark.document_id == copy_doc.id).one()
    copy_cf = db_session.query(CustomField).filter(CustomField.group_id == copy_id,
                                                   CustomField.label_name == "GST Number").one()
    # Every column, by name - a setting added to the model later fails here until it is copied
    # (or named as deliberately different).
    for model, a, b, own in ((FieldMark, mark, copy_mark, {"document_id"}),
                             (CustomField, cf, copy_cf, {"group_id", "display_document_id"}),
                             (TemplateDocument, doc, copy_doc, {"group_id", "file_path"}),
                             (TemplateGroup, group, copy_group, {"name", "pull_email", "pull_operator_id",
                                                                 "erp_column_rules"})):
        for col in model.__mapper__.column_attrs:
            if col.key in {"id", "created_at", "updated_at"} | own:
                continue
            assert getattr(b, col.key) == getattr(a, col.key), f"{model.__name__}.{col.key} not copied"
    assert copy_cf.display_document_id == copy_doc.id            # the copy's own tab, not the original's
    assert copy_group.erp_column_rules == {"ITEMS|SQC_Quantity_Unit_Code": {"tariff_unit_of": "RITC"}}
    assert copy_group.pull_email is None
    copy_mark.fixed_options.append("C")                          # never shares a list with the original
    db_session.refresh(mark)
    assert mark.fixed_options == ["A:Alpha", "B"]


def test_the_screen_layout_comes_along_pointing_at_the_copys_own_fields(client, db_session):
    from app.models.screen_layout import ScreenLayout

    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, fields = _build_trained_group(db_session, tenant)
    cf = fields["hardcoded"]
    db_session.add(ScreenLayout(tenant_id=tenant.id, group_id=group.id, template_document_id=doc.id, layout={
        "sections": [{"id": "s1", "title": "Exporter Details", "fields": [f"c:{cf.id}", "m:gone"]}],
        # DEEC Details: the group's "Add row" repeats its add_row_fields as Set 2, 3, ...
        "product_card": {"fields": [], "groups": [{"id": "g1", "title": "DEEC Details", "fields": [f"m:{mark.id}"],
                                                   "add_row_fields": [f"m:{mark.id}"]}]},
        "hidden": [f"c:{cf.id}"]}))
    db_session.commit()
    _login_super_admin(client, db_session)
    copy_id = _dup(client, group)

    copy_doc = db_session.query(TemplateDocument).filter(TemplateDocument.group_id == copy_id).one()
    copy_mark = db_session.query(FieldMark).filter(FieldMark.document_id == copy_doc.id).one()
    copy_cf = db_session.query(CustomField).filter(CustomField.group_id == copy_id,
                                                   CustomField.label_name == "GST Number").one()
    row = db_session.query(ScreenLayout).filter(ScreenLayout.template_document_id == copy_doc.id).one()
    assert row.group_id == copy_id
    assert row.layout == {
        "sections": [{"id": "s1", "title": "Exporter Details", "fields": [f"c:{copy_cf.id}"]}],
        "product_card": {"fields": [], "groups": [{"id": "g1", "title": "DEEC Details", "fields": [f"m:{copy_mark.id}"],
                                                   "add_row_fields": [f"m:{copy_mark.id}"]}]},
        "hidden": [f"c:{copy_cf.id}"]}
    # Nothing anywhere in the copy's layout still names one of the original's fields.
    assert mark.id not in str(row.layout) and cf.id not in str(row.layout)
    # the original keeps its own
    assert db_session.query(ScreenLayout).filter(ScreenLayout.template_document_id == doc.id).one().layout[
        "sections"][0]["fields"][0] == f"c:{cf.id}"


def test_fields_are_created_in_the_originals_order(client, db_session):
    from datetime import datetime, timedelta, timezone

    tenant = make_tenant(db_session, name="4S Logistics")
    group, doc, mark, _fields = _build_trained_group(db_session, tenant)
    t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    # Inserted last-first, created first-last: the copy must follow the created order.
    for i, label in reversed(list(enumerate(["A first", "B second", "C third"]))):
        db_session.add(FieldMark(tenant_id=tenant.id, document_id=doc.id, label_name=label, page_number=1,
                                 x=0, y=0, width=0.1, height=0.1, created_at=t0 + timedelta(minutes=i)))
    mark.created_at = t0 - timedelta(days=1)
    db_session.commit()
    _login_super_admin(client, db_session)
    copy_id = _dup(client, group)

    copy_doc = db_session.query(TemplateDocument).filter(TemplateDocument.group_id == copy_id).one()
    labels = [m.label_name for m in db_session.query(FieldMark).filter(FieldMark.document_id == copy_doc.id)
              .order_by(FieldMark.created_at).all()]
    assert labels == ["invoice_number", "A first", "B second", "C third"]
