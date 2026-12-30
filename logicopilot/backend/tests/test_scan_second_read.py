"""app/core/scan_second_read.py: a scan's invoice number and date are read again from the enlarged page."""
import pymupdf
import pytest

from app.core import scan_second_read as c

SPECS = [{"label": "Invoice No", "prompt": "The number."}, {"label": "Invoice Date", "prompt": "The date."},
         {"label": "Consignee Name", "prompt": "The buyer."}]


def _never():
    raise AssertionError("the second model must not be asked")


@pytest.mark.parametrize("first,second,third,kept,source", [
    ("J1ST2612W226-N", "JTST2612W226-N", "JTST2612W226-N", "JTST2612W226-N", c.SOURCE),      # MAA/AI/39691
    ("SOA10262190103", "SOA102612190103", "S0A102612190103", "SOA102612190103", c.SOURCE),   # 39597: O read as 0
    ("SOA10262190103", "SOAI02612190103", "S0A102612190103", "SOA102612190103", c.SOURCE),   # I and 0: two of three
    ("KB70261221", "KB20261221", "KB20261221", "KB20261221", c.SOURCE),
    ("VGT926120058", "VGTT926120058", "VGTT926120058", "VGTT926120058", c.SOURCE),
    ("0820105654", "6820105654", "6820105654", "6820105654", c.SOURCE),
    ("F020261207847", "FO20261207847", "FO20261207847", "FO20261207847", c.SOURCE),
    ("FT20261216116", "FT2026121616", None, "FT20261216116", c.UNSURE),                      # 39127: first was right
    ("FT20261216116", "FT2026121616", "FT20261216116", "FT20261216116", None),
    ("HTT-40261223107", "HTT-4026122307", "HTT-40261223I07", "HTT-40261223107", c.UNSURE),
    (None, "LDM334585", "LDM334585", "LDM334585", c.SOURCE),
    (None, "LDM334585", None, None, None),
])
def test_numbers(first, second, third, kept, source):
    assert c.settle("Invoice No", first, second, lambda: third) == (kept, source)


def test_nothing_more_is_asked_when_the_readings_agree_or_it_is_another_number():
    assert c.settle("Invoice No", "INV/33616", "INV/ 33616", _never) == ("INV/33616", None)
    assert c.settle("Invoice No", "1742251", "S18851989", _never) == ("1742251", None)       # Microchip
    assert c.settle("Invoice No", "S18801709", "020729-003", _never) == ("S18801709", None)
    assert c.settle("Invoice No", "701143084", None, _never) == ("701143084", None)          # on a later page
    assert c.settle("Invoice Date", "24-Dec-2026", None, _never) == ("24-Dec-2026", None)
    assert c.settle("Invoice Date", "24-Dec-2026", "########", _never) == ("24-Dec-2026", None)
    assert c.settle("Invoice Date", "07-Dec-2026", "12-Jul-2026", _never) == ("07-Dec-2026", None)


def test_dates():
    assert c.settle("Invoice Date", "23-Dec-2026", "25-Dec-2026", lambda: "25-Dec-2026") == ("25-Dec-2026", c.SOURCE)
    assert c.settle("Invoice Date", "23-Dec-2026", "25-Dec-2026", lambda: "23-Dec-2026") == ("23-Dec-2026", None)
    assert c.settle("Invoice Date", "23-Dec-2026", "25-Dec-2026", lambda: None) == ("23-Dec-2026", c.UNSURE)


def test_a_date_nobody_can_see_on_a_one_page_document_is_to_check():
    assert c.settle("Invoice Date", "24-Dec-2026", None, lambda: None, True) == ("24-Dec-2026", c.UNSURE)
    assert c.settle("Invoice Date", "24-Dec-2026", None, lambda: "24-Dec-2026", True) == ("24-Dec-2026", None)
    assert c.settle("Invoice No", "LDM334585", None, _never, True) == ("LDM334585", None)


def test_only_document_numbers_and_dates():
    got = c.specs_for(SPECS)
    assert [s["label"] for s in got] == ["Invoice No", "Invoice Date"]
    assert got[0]["prompt"].startswith("The number.") and "enlarged" in got[0]["prompt"]
    assert "enlarged" not in SPECS[0]["prompt"]


def test_check_asks_the_usual_model_again_and_changes_only_what_differs():
    asked = []

    def read(pics, specs, model=None, tenant_id=None):
        asked.append(model)
        return {"Invoice No": "JTST2612W226-N", "Invoice Date": "25-Dec-2026"}
    values = {"Invoice No": "J1ST2612W226-N", "Invoice Date": "23-Dec-2026", "Consignee Name": "FLEX"}
    costly = []
    marks = c.check(values, c.specs_for(SPECS), ["x"], read=read, model="one", other_model="two", tenant_id="t",
                    costly=costly)
    assert asked == ["one", "one"] and costly == []        # both enlarged readings agree: the costly model rests
    assert values == {"Invoice No": "JTST2612W226-N", "Invoice Date": "25-Dec-2026", "Consignee Name": "FLEX"}
    assert marks["Invoice No"][0] == c.SOURCE and "J1ST2612W226-N" in marks["Invoice No"][1]


def test_a_failing_reader_changes_nothing():
    def read(*a, **k):
        raise RuntimeError("no credits")
    values = {"Invoice No": "A1"}
    assert c.check(values, c.specs_for(SPECS), ["x"], read=read, model=None, other_model="b", tenant_id=None) == {}
    assert values == {"Invoice No": "A1"}


def test_pictures_come_from_the_pdf_and_are_removed(tmp_path):
    pages = tmp_path / "pages"
    pages.mkdir()
    pdf = tmp_path / "Invoice.pdf"
    with pymupdf.open() as doc:
        for n in (1, 2):
            page = doc.new_page()
            page.insert_text((50, 60), f"INVOICE {n}")
            page.get_pixmap(dpi=50).save(pages / f"page_{n}.png")
        doc.save(pdf)
    images = sorted(pages.glob("*.png"))
    for original in (pdf, None):                 # without the file: cut from the page picture
        pics = c.pictures(tmp_path, original, images)
        assert len(pics) == 3 and pics[2] == images[0]
        assert max(pymupdf.Pixmap(str(pics[0])).width, pymupdf.Pixmap(str(pics[0])).height) >= 1990
        c.clean_up(tmp_path)
        assert not pics[0].exists() and images[0].exists()
    assert c.pictures(tmp_path, pdf, []) == []


def _pdf(path, *, render_mode, picture):
    doc = pymupdf.open()
    page = doc.new_page()
    if picture:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 80), False)
        pix.clear_with(255)
        page.insert_image(page.rect, pixmap=pix)
    for i in range(12):
        page.insert_text((40, 60 + 20 * i), "INVOICE No.: JREXPO992627 DATE 28/12/2026", render_mode=render_mode)
    doc.save(path)
    return path


@pytest.mark.parametrize("render_mode,picture,scan", [(3, True, True), (0, True, False), (0, False, False), (3, False, False)])
def test_the_text_a_scanner_wrote_is_not_exact(tmp_path, render_mode, picture, scan):
    """JOB-C2528A: a scan whose hidden text says JREXPO992627 where the page prints JREXP0992627 (RD-0017)."""
    assert c.scanner_text(_pdf(tmp_path / "a.pdf", render_mode=render_mode, picture=picture)) is scan


def test_a_file_that_cannot_be_opened_counts_as_typed(tmp_path):
    (tmp_path / "b.pdf").write_bytes(b"not a pdf")
    assert c.scanner_text(tmp_path / "b.pdf") is False
    assert c.scanner_text(None) is False and c.scanner_text(tmp_path / "x.xlsx") is False


def _reader(answers, asked):
    def read(pics, specs, model=None, tenant_id=None):
        asked.append(model)
        return answers[len(asked) - 1]
    return read


def test_the_costly_model_decides_only_when_the_usual_one_keeps_differing():
    """MAA/AI/39832: read CH20282495, CH20262495, CH20282495 - the page prints CH20262495."""
    asked, costly, values = [], [], {"Invoice No": "CH20282495", "Invoice Date": "23-Feb-2026"}
    read = _reader([{"Invoice No": "CH20262495", "Invoice Date": "29-Dec-2026"},
                    {"Invoice No": "CH20282495", "Invoice Date": "29-Dec-2026"},
                    {"Invoice No": "CH20262495", "Invoice Date": "29-Dec-2026"}], asked)
    marks = c.check(values, c.specs_for(SPECS), ["x"], read=read, model="luna", other_model="terra", tenant_id="t",
                    where="doc", costly=costly)
    assert asked == ["luna", "luna", "terra"] and costly == ["doc"]
    assert values == {"Invoice No": "CH20262495", "Invoice Date": "29-Dec-2026"}
    assert set(marks) == {"Invoice No", "Invoice Date"}


def test_the_costly_model_is_asked_once_for_both_fields_and_never_for_a_value_that_is_not_there():
    asked, costly, values = [], [], {"Invoice No": "FT20261216116", "Invoice Date": "23-Dec-2026"}
    read = _reader([{"Invoice No": "FT2026121616", "Invoice Date": "25-Dec-2026"}, {},
                    {"Invoice No": "FT20261216116", "Invoice Date": "23-Dec-2026"}], asked)
    assert c.check(values, c.specs_for(SPECS), ["x"], read=read, model="luna", other_model="terra", tenant_id="t",
                   where="doc", costly=costly) == {}
    assert asked == ["luna", "luna", "terra"] and costly == ["doc"]
    asked, values = [], {"Invoice Date": "24-Dec-2026"}
    marks = c.check(values, c.specs_for(SPECS[1:2]), ["x"], read=_reader([{}, {}], asked), model="luna",
                    other_model="terra", tenant_id="t", one_page=True)
    assert asked == ["luna", "luna"] and marks["Invoice Date"][0] == c.UNSURE


@pytest.mark.parametrize("reads,rate,cost,pages", [
    (0, 2.5, 1.25, 0), (1, 2.5, 1.25, 1), (2, 2.5, 1.25, 1), (3, 2.5, 1.25, 2), (3, 3.5, 1.25, 2), (1, 1.0, 1.25, 2),
    (1, 0, 1.25, 1), (4, 2.5, 0, 0)])
def test_pages_that_cover_the_costly_readings(reads, rate, cost, pages):
    assert c.pages_for(reads, rate, cost) == pages


def test_the_pages_are_added_to_the_job_once_per_scan(db_session):
    from types import SimpleNamespace

    from app.core.billing import default_billing_config
    from app.models.addon_usage import AddonUsage
    from app.models.billable_page_event import BillablePageEvent
    from app.models.tenant import Tenant

    db = db_session
    db.add(Tenant(id="t1", name="Customer"))
    config = default_billing_config("t1")
    config.cargora_tier1_rate_per_page = 2.0
    db.add(config)
    db.commit()
    job = SimpleNamespace(id="j1", tenant_id="t1", reference="JOB-1", group_id=None, status="extracting")
    assert c.bill_costly_reads(db, job, []) == 0
    assert c.bill_costly_reads(db, job, ["d1", "d2"]) == 2      # 2 x 1.25 at 2.00 a page
    assert c.bill_costly_reads(db, job, ["d1", "d2"]) == 0      # read again: not billed again
    assert c.bill_costly_reads(db, job, ["d1", "d3"]) == 1
    db.commit()
    rows = db.query(BillablePageEvent).all()
    assert sorted((r.job_id, r.page_count, r.is_rerun) for r in rows) == [("j1", 1, True), ("j1", 2, True)]
    assert db.query(AddonUsage).count() == 3
