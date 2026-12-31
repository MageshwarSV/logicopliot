"""A job's own documents, one ERP form each (app/core/job_papers.py)."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.core import job_papers as jp

FORM = [
    {"action": "click", "selector": "#add"},
    {"action": "select", "selector": "#type", "value": "380000"},
    {"action": "fill", "selector": "#ref", "value": "[[Document > Invoice No]]"},
    {"action": "upload", "selector": "#file", "value": "Invoice"},
    {"action": "click", "selector": "#save"},
]


class _Db:
    """Answers db.query(Model).filter(...).all() with the rows given for that model."""

    def __init__(self, **rows):
        self.rows = rows

    def query(self, model):
        got = self.rows.get(model.__name__, [])
        return NS(filter=lambda *a: NS(all=lambda: list(got)))


def _doc(i, tdoc, path, s=1, idx=0):
    return NS(id=i, template_document_id=tdoc, file_path=str(path), file_index=idx, set_index=s,
              original_name=Path(path).name, sheet_name=None)


def _fv(doc, label, value):
    return NS(job_document_id=doc, template_document_id=None, set_index=None, row_index=None,
              label_name=label, corrected_value=None, extracted_value=value)


def _pdf(p: Path, size=2000):
    p.write_bytes(b"%PDF-1.4\n" + b"0" * size)
    return p


def _job(tmp_path):
    docs = [_doc("i2", "TI", _pdf(tmp_path / "b.pdf"), 2, 1), _doc("i1", "TI", _pdf(tmp_path / "a.pdf"), 1, 0),
            _doc("p1", "TP", _pdf(tmp_path / "p.pdf")), _doc("b1", "TB", _pdf(tmp_path / "bl.pdf"))]
    fvs = [_fv("i1", "Invoice No", "A-1"), _fv("i1", "Invoice Date", "01-Dec-2026"),
           _fv("i2", "Invoice No", "A-2"), _fv("i2", "Invoice Date", "02-Dec-2026"),
           _fv("p1", "Invoice No", "A 2"), _fv("b1", "HBL No", "H9")]
    names = [NS(id="TI", name="Invoice"), NS(id="TP", name="Packing List"), NS(id="TB", name="Bill of lading")]
    return _Db(JobDocument=docs, JobFieldValue=fvs, TemplateDocument=names)


def _each(label, steps=FORM, **kw):
    return {"action": "each_document", "value": label, "then_steps": steps, **kw}


JOB = NS(id="j", group_id="g", reference="JOB-1")


def test_only_the_documents_the_job_has(tmp_path):
    steps = [_each("Invoice"), _each("Packing List"), _each("Fright Certificate")]
    uploads, values = {"excel_import": "x.xlsx", "Invoice": "raw.pdf"}, {"Invoice No": "JOB"}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    assert set(uploads) == {"excel_import", "Invoice", "Invoice #2", "Packing List"}
    first, said = jp.copies(steps[0], uploads, values)
    assert said == "Invoice: 2 documents to attach" and len(first) == 2 * len(FORM)
    assert [s["value"] for s in first if s["action"] == "upload"] == ["Invoice", "Invoice #2"]
    refs = [values[s["value"][2:-2]] for s in first if s["action"] == "fill"]
    assert refs == ["A-1", "A-2"]
    # The packing list prints "A 2": it takes the date of invoice A-2, not of the first one.
    assert values["Packing List > Invoice Date"] == "02-Dec-2026"
    assert jp.copies(steps[2], uploads, values) == ([], "Fright Certificate: none to attach on this job")


def test_a_field_no_document_prints_comes_from_the_job(tmp_path):
    steps = [_each("Bill of lading", [{"action": "fill", "selector": "#d", "value": "[[Document > HBL Date]]"},
                                      {"action": "fill", "selector": "#r", "field_label": "Document > HBL No"}])]
    uploads, values = {}, {"HBL Date": "12-Nov-2026"}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    got, _ = jp.copies(steps[0], uploads, values)
    assert got[0]["value"] == "[[HBL Date]]"
    assert values[got[1]["field_label"]] == "H9"


def _book(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "INVOICES"
    for row in (["InvSrNo", "Invoice_No", "Invoice_Date"], [1, "A-2", "02-Dec-2026"], [2, "A-1", "01-Dec-2026"]):
        ws.append(row)
    wb.save(tmp_path / "imp.xlsx")
    return str(tmp_path / "imp.xlsx")


def test_each_document_finds_its_own_row_in_the_imported_excel(tmp_path):
    book = {"book_sheet": "INVOICES", "book_match": "Invoice_No", "book_text": "[#{InvSrNo:0>4}] {Invoice_No}"}
    steps = [_each("Invoice", **book), _each("Packing List", **book)]
    uploads, values = {"excel_import": _book(tmp_path)}, {}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    assert values["Invoice > Excel text"] == "[#0002] A-1"
    assert values["Invoice #2 > Excel text"] == values["Packing List > Excel text"] == "[#0001] A-2"
    assert values["Invoice > Invoice_Date"] == "01-Dec-2026"


def test_a_number_the_excel_does_not_have_is_never_put_under_another_invoice():
    rows = [{"InvSrNo": "1", "Invoice_No": "A-1"}]
    step = {"book_match": "Invoice_No", "book_text": "{InvSrNo}"}
    assert jp._book_values(step, rows, "B-7") == {}
    assert jp._book_values(step, rows, None)["Excel text"] == "1"


def test_a_form_the_erp_did_not_take_is_said():
    step = _each("Invoice", [FORM[4], {"action": "if_else", "cond": "element", "selector": "#close",
                                       "then_steps": [{"action": "click", "selector": "#close", "not_saved": True}]}])
    save, test = jp.copies(step, {"Invoice": "a.pdf"}, {})[0]
    close = test["then_steps"][0]
    assert jp.unfinished([save, close], 2, {0, 1}) == {"Invoice"}      # it was still open
    assert jp.unfinished([save], 1, {0}) == set()                      # it had closed by itself


def test_a_script_without_the_step_is_left_alone(tmp_path):
    uploads, values = {"Invoice": "raw.pdf"}, {}
    jp.prepare(None, JOB, [{"action": "upload", "value": "Invoice"}], uploads, values, tmp_path)
    assert uploads == {"Invoice": "raw.pdf"} and values == {}


def test_a_file_that_cannot_be_made_to_fit_is_left_out_and_said(tmp_path, monkeypatch):
    from app.core import paper_pdf

    def no(*a):
        raise RuntimeError("too big")

    monkeypatch.setattr(paper_pdf, "under", no)
    steps = [_each("Invoice", max_mb=0.001)]
    uploads, values = {}, {}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    assert uploads == {}
    got, said = jp.copies(steps[0], uploads, values)
    assert got == [] and "a.pdf not attached" in said and "b.pdf not attached" in said


def test_an_excel_becomes_a_pdf(tmp_path, monkeypatch):
    src = tmp_path / "inv.xlsx"
    src.write_bytes(b"xl")
    from app.core import paper_pdf

    monkeypatch.setattr(paper_pdf, "excel_to_pdf", lambda s, sheet, work: _pdf(tmp_path / "made.pdf"))
    [out] = jp.fit_file(src, "Invoice #2", tmp_path / "out", 4 * 1024 * 1024)
    assert out.name == "Invoice_2.pdf" and out.read_bytes().startswith(b"%PDF")


ERP = """<html><body><input id=job value="MAA/SI/1"><a id=add href="#">Add</a>
<div id=pop style="display:none"><select id=type><option>380000</option><option>271000</option></select>
<input id=ref><input id=file type=file><button id=save>Save</button><button id=close>Close</button></div>
<ul id=grid></ul><button id=done>Save & Close</button><p id=end></p><script>
const $=i=>document.getElementById(i);
$('add').onclick=()=>{$('pop').style.display='block';$('ref').value='';$('file').value='';return false};
$('close').onclick=()=>{$('pop').style.display='none'};
$('save').onclick=()=>{const li=document.createElement('li');
 li.textContent=[$('type').value,$('ref').value,$('file').files[0]?$('file').files[0].name:'NO FILE'].join('|');
 $('grid').append(li);$('pop').style.display='none'};
$('done').onclick=()=>{$('end').textContent=[...document.querySelectorAll('li')].map(x=>x.textContent).join(' ')};
</script></body></html>"""


@pytest.fixture()
def erp(tmp_path):
    pytest.importorskip("playwright")
    page = tmp_path / "erp.html"
    page.write_text(ERP, encoding="utf8")
    return page.as_uri()


def _run(url, steps, uploads, values):
    from app.core.browser import play_steps

    tail = [{"action": "click", "selector": "#done"},
            {"action": "get_text", "selector": "#end", "capture_as": "grid"}]
    return play_steps(url, None, steps + tail, values, headless=True, uploads=uploads)


def test_the_robot_fills_one_form_per_document(tmp_path, erp):
    steps = [_each("Invoice"), _each("Fright Certificate"),
             _each("Packing List", [{**s, "value": {"380000": "271000", "Invoice": "Packing List"}.get(
                 s.get("value"), s.get("value"))} if s.get("value") else s for s in FORM])]
    uploads, values = {}, {}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    got = _run(erp, steps, uploads, values)
    assert got["captured"]["grid"]["value"] == (
        "380000|A-1|Invoice.pdf 380000|A-2|Invoice_2.pdf 271000|A 2|Packing_List.pdf"), got["log"]
    said = got["captured"]["documents_in_erp"]["value"]
    assert said.startswith("Attached: Invoice, Invoice #2, Packing List") and "Fright Certificate: none" in said


def test_a_form_that_fails_is_never_saved_half_filled(tmp_path, erp):
    bad = [FORM[0], FORM[1], {"action": "upload", "selector": "#nothere", "value": "Invoice"}, FORM[4],
           {"action": "if_else", "cond": "element", "selector": "#close", "timeout": 1,
            "then_steps": [{"action": "click", "selector": "#close"}]}]
    uploads, values = {}, {}
    steps = [_each("Invoice", bad), _each("Packing List", [
        {**s, "value": "Packing List"} if s["action"] == "upload" else s for s in FORM])]
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    got = _run(erp, steps, uploads, values)
    assert got["captured"]["grid"]["value"] == "380000|A 2|Packing_List.pdf", got["log"]
    assert "Not attached, add by hand: Invoice, Invoice #2" in got["captured"]["documents_in_erp"]["value"]


def test_every_document_adds_its_own_time():
    assert jp.extra_seconds([]) == 0
    assert jp.extra_seconds([{}] * 17) >= 60          # one real form takes about 45 seconds
    assert jp.extra_seconds([{}] * 5000) == 1200


def test_one_packing_list_for_several_invoices_goes_under_the_first_it_names():
    rows = [{"InvSrNo": "1", "Inv_No": "26U2-07082"}, {"InvSrNo": "2", "Inv_No": "26U2-07083"}]
    step = {"book_match": "Inv_No"}
    assert jp._book_values(step, rows, "26U2-07083, 26U2-07082")["InvSrNo"] == "2"
    assert jp._book_values(step, rows, "26U2-0708, X") == {}


def test_a_packing_list_without_a_number_goes_to_the_invoice_with_its_quantity():
    inv = [{"Invoice No": "A", "total_quantity": "24", "Gross Wt": "13"},
           {"Invoice No": "B", "total_quantity": "4,776", "Gross Wt": "2033"}]
    assert jp._invoice_for({"total_quantity": "4776"}, inv, "Invoice No")["Invoice No"] == "B"
    assert jp._invoice_for({"Gross Wt": "13.0"}, inv, "Invoice No")["Invoice No"] == "A"
    assert jp._invoice_for({"Gross Wt": "9"}, inv, "Invoice No") == {}
    assert jp._invoice_for({"total_quantity": "5"}, [inv[0], {**inv[0], "Invoice No": "C"}], "Invoice No") == {}


INV = {"book_match": "Invoice_No", "book_text": "[#{InvSrNo:0>4}] {Invoice_No}"}
ONE = [{"InvSrNo": "1", "Invoice_No": "1714236", "Invoice_Date": "24-Dec-2026"}]


def test_a_packing_list_with_another_number_goes_to_the_jobs_only_invoice():
    pl = {**INV, "value": "Packing List"}
    assert jp._book_values(pl, ONE, "1714239")["Excel text"] == "[#0001] 1714236"       # MAA/AI/39937
    assert jp._book_values({**INV, "value": "Invoice"}, ONE, "1714239") == {}
    assert jp._book_values(pl, ONE + [{"InvSrNo": "2", "Invoice_No": "B"}], "1714239") == {}


def test_a_packing_list_for_a_range_of_invoices_goes_under_the_first():
    rows = [{"InvSrNo": str(n), "Invoice_No": f"STI-4261214{28 + n}"} for n in range(1, 5)]
    pl = {**INV, "value": "Packing List"}
    assert jp._book_values(pl, rows, "STI-426121429-32")["InvSrNo"] == "1"              # MAA/AI/39972
    assert jp._book_values(pl, rows, "STI-426121430 to 32")["InvSrNo"] == "2"
    assert jp._book_values(pl, rows, "STI-426121429-77") == {}


def test_a_waybill_without_a_date_gets_the_jobs_and_keeps_its_own_number():
    awb = {"value": "Air Waybill", "match_document": "Air Waybill", "book_match": "HAWB_HBL_No"}
    row = [{"HAWB_HBL_No": "2477062755", "HAWB_HBL_Date": "29-Dec-2026"}]
    assert jp._book_values(awb, row, "3836873666") == {
        "HAWB_HBL_No": "3836873666", "HAWB_HBL_Date": "29-Dec-2026"}
    assert jp._book_values(awb, row, "2477082755")["HAWB_HBL_No"] == "2477062755"       # a misread


REFUSING = ERP.replace("$('save').onclick", "$('ref').onchange=()=>{if($('ref').value=='A-1')$('ref').value=''};\n"
                                            "$('save').onclick")
CLOSES = FORM + [{"action": "if_else", "cond": "element", "selector": "#close", "timeout": 1,
                  "then_steps": [{"action": "click", "selector": "#close", "not_saved": True}]}]


@pytest.mark.parametrize("number, grid", [("MAA/SI/1", "380000|A-2|Invoice_2.pdf"), ("--- New Entry ---", None)])
def test_a_refused_box_costs_one_document_not_the_run(tmp_path, number, grid):
    pytest.importorskip("playwright")
    page = tmp_path / "erp.html"
    page.write_text(REFUSING.replace('value="MAA/SI/1"', f'value="{number}"'), encoding="utf8")
    steps = [{"action": "get_text", "selector": "#job", "capture_as": "ERP_Job_No"}, _each("Invoice", CLOSES)]
    uploads, values = {}, {}
    jp.prepare(_job(tmp_path), JOB, steps, uploads, values, tmp_path / "out")
    got = _run(page.as_uri(), steps, uploads, values)
    if grid is None:                 # the job itself was never saved: still a failed run
        assert got["status"] == "failed", got["log"]
        return
    assert got["captured"]["grid"]["value"] == grid, got["log"]
    said = got["captured"]["documents_in_erp"]["value"]
    assert "Attached: Invoice #2" in said and "add by hand: Invoice" in said
