"""A numberless invoice set that is the same invoice as a numbered one is a copy, not a second invoice
(app/core/invoice_set_copies.py; JOB-EE281A, 19 Dec 2026: 5,400 EUR sent instead of 2,700)."""
from types import SimpleNamespace

from app.api.v1.jobs import entry_values_and_rows
from app.core.excel_entry import LINE_SET_KEY, SET_VALUES_KEY
from app.core.invoice_set_copies import _cents, _is_money, copy_sets
from app.models.job import Job, JobFieldValue
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from tests.conftest import make_tenant


def _fv(set_index, label, value, row=None):
    return SimpleNamespace(set_index=set_index, label_name=label, value=value, row_index=row)


def _set(k, number, total, lines, currency="EUR", date="15-Dec-2026"):
    out = [_fv(k, "Invoice No", number), _fv(k, "Product Value", total), _fv(k, "Currency_type", currency),
           _fv(k, "Invoice Date", date), _fv(k, "total_quantity", "999")]
    for i, (amt, part) in enumerate(lines, 1):
        out += [_fv(k, "product_amount", amt, i), _fv(k, "Customer Part code", part, i),
                _fv(k, "item_quantity", str(i * 7), i)]
    return out


def test_money_labels_and_amounts():
    assert _is_money("Product Value") and _is_money("product_amount") and _is_money("Total Invoice Value")
    assert not _is_money("total_quantity") and not _is_money("item_unit_price") and not _is_money("Invoice No")
    assert _cents("2.700,00") == 270000 and _cents("2700.0") == 270000 and _cents("40,500") == 4050000
    assert _cents("") is None


def test_the_e_fatura_beside_its_commercial_invoice_is_a_copy():
    # misread part number, quantity and date do not matter - the money matches
    fvs = _set(1, "627657", "2700.00", [("2700.0", "172398C")]) + \
        _set(2, "", "2700.0", [("2700.0", "1723989")], date="05-Dec-2026")
    assert copy_sets(fvs, {1, 2}) == {2: 1}


def test_a_numberless_reread_without_a_total_is_a_copy_by_its_lines():
    lines = [("40500", "a"), ("6550", "b"), ("1260", "c"), ("7455", "d")]
    fvs = _set(1, "1303", "55765", lines) + _set(4, "", "", lines)
    assert copy_sets(fvs, {1, 4}) == {4: 1}


def test_different_money_is_a_different_invoice():
    fvs = _set(1, "627657", "2700.00", [("2700", "x")]) + _set(2, "", "2700.00", [("2600", "x")])
    assert copy_sets(fvs, {1, 2}) == {}
    fvs = _set(1, "627657", "2700.00", [("2700", "x")]) + _set(2, "", "2800.00", [("2700", "x")])
    assert copy_sets(fvs, {1, 2}) == {}
    fvs = _set(1, "627657", "2700.00", [("2700", "x")]) + _set(2, "", "2700.00", [("2700", "x")], currency="USD")
    assert copy_sets(fvs, {1, 2}) == {}


def test_two_numbered_invoices_and_ambiguous_or_lineless_sets_are_left_alone():
    same = [("58865", "x")]
    assert copy_sets(_set(2, "1409606 RI", "58865", same) + _set(3, "5048963", "58865", same), {2, 3}) == {}
    # matches two numbered sets: not decided
    fvs = _set(1, "A1", "100", [("100", "x")]) + _set(2, "A2", "100", [("100", "x")]) + _set(3, "", "100", [("100", "x")])
    assert copy_sets(fvs, {1, 2, 3}) == {}
    # no lines read: not decided
    assert copy_sets(_set(1, "A1", "100", []) + _set(2, "", "100", []), {1, 2}) == {}
    # a set with no invoice document in it is never judged
    assert copy_sets(_set(1, "A1", "100", [("100", "x")]) + _set(2, "", "100", [("100", "x")]), {1}) == {}


def _job(db):
    tenant = make_tenant(db)
    group = TemplateGroup(tenant_id=tenant.id, name="Air Import", status="approved")
    db.add(group)
    db.flush()
    inv = TemplateDocument(tenant_id=tenant.id, group_id=group.id, name="Invoice", doc_type="Invoice", order_index=1)
    db.add(inv)
    db.flush()
    job = Job(tenant_id=tenant.id, group_id=group.id, reference="JOB-COPYSET", status="extracted")
    db.add(job)
    db.flush()

    def add(set_index, label, value, row=None):
        db.add(JobFieldValue(tenant_id=tenant.id, job_id=job.id, template_document_id=inv.id, set_index=set_index,
                             label_name=label, extracted_value=value, row_index=row))
    return job, add


def test_the_erp_line_up_sends_the_invoice_once(db_session):
    job, add = _job(db_session)
    add(None, "Product Value", "5400.00")                     # the job-level reading of both pages
    for k, no, total, amt, part in ((1, "627657", "2700.00", "2700.0", "172398C"), (2, "", "2700.0", "2700.0", "1723989")):
        add(k, "Invoice No", no)
        add(k, "Product Value", total)
        add(k, "product_amount", amt, 1)
        add(k, "Customer Part code", part, 1)
    db_session.commit()

    values, rows = entry_values_and_rows(db_session, job)
    assert SET_VALUES_KEY not in rows                          # one INVOICES row
    assert values["Invoice No"] == "627657" and values["Product Value"] == "2700.00"
    assert rows["product_amount"] == ["2700.0"] and rows[LINE_SET_KEY] == ["1"]


def test_two_real_invoices_still_go_as_two(db_session):
    job, add = _job(db_session)
    for k, no, amt in ((1, "627657", "2700.0"), (2, "", "1300.0")):
        add(k, "Invoice No", no)
        add(k, "Product Value", amt)
        add(k, "product_amount", amt, 1)
    db_session.commit()

    _values, rows = entry_values_and_rows(db_session, job)
    assert [d.get("Product Value") for d in rows[SET_VALUES_KEY]] == ["2700.0", "1300.0"]
    assert rows["product_amount"] == ["2700.0", "1300.0"]


def _lines(k, number, lines, currency="USD"):
    out = [_fv(k, "Invoice No", number), _fv(k, "Currency_type", currency)]
    for i, (qty, amt) in enumerate(lines, 1):
        out += [_fv(k, "item_quantity", qty, i), _fv(k, "product_amount", amt, i)]
    return out


def _job_2a05ea(summary):
    """Two other suppliers' invoices, then four of the seven the sheet adds up."""
    return (_lines(1, "121016550", [("22500", "10687.50")]) + _lines(2, "VW32HQ", [("399000", "3870.30")])
            + _lines(3, "16688492", [("5000", "4410")]) + _lines(4, "16696529", [("111000", "732.60")])
            + _lines(5, "16693802", [("78000", "514.80")]) + _lines(6, "16686517", [("362000", "33647.90")])
            + _lines(7, "", summary, currency=""))


def test_a_sheet_that_adds_up_several_invoices_is_not_an_invoice():
    # the two diode invoices are one line on the sheet, by HTS code
    summary = [("362000", "33647.9"), ("189000", "1247.4"), ("5000", "4410")]
    assert copy_sets(_job_2a05ea(summary), {1, 2, 3, 4, 5, 6, 7}) == {7: 3}


def test_a_numberless_invoice_that_only_nearly_adds_up_stays():
    sets = {1, 2, 3, 4, 5, 6, 7}
    for summary in ([("362000", "33647.9"), ("189000", "1247.5"), ("5000", "4410")],     # money differs
                    [("362000", "33647.9"), ("189001", "1247.4"), ("5000", "4410")],     # pieces differ
                    [("362000", "33647.9"), ("", "1247.4"), ("5000", "4410")],           # a line has no pieces
                    [("22500", "10687.5"), ("5000", "4410")]):                           # sets 1 and 3: not neighbours
        assert copy_sets(_job_2a05ea(summary), sets) == {}
