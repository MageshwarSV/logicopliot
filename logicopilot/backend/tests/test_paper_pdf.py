"""Documents made fit for the ERP without becoming unreadable (app/core/paper_pdf.py)."""
import os

import fitz
import pytest
from openpyxl import Workbook, load_workbook

from app.core import paper_pdf as pp


def _noisy(path, pages, side=700):
    d = fitz.open()
    for n in range(pages):
        p = d.new_page()
        pix = fitz.Pixmap(fitz.csRGB, side, side, os.urandom(side * side * 3), False)
        p.insert_image(fitz.Rect(50, 90, 550, 590), pixmap=pix)
        p.insert_text((50, 60), f"INVOICE PAGE {n + 1}")
    d.save(path)
    return path


def test_a_small_file_is_left_exactly_as_it_is(tmp_path):
    src = _noisy(tmp_path / "a.pdf", 1, 50)
    [out] = pp.under(src, 4 << 20, tmp_path, "Invoice")
    assert out.read_bytes() == src.read_bytes()


def test_too_big_even_at_the_lowest_quality_allowed_is_split_not_blurred(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_at_dpi", lambda *a: (_ for _ in ()).throw(RuntimeError("no gs")))
    src = _noisy(tmp_path / "a.pdf", 5)
    limit = 3_600_000
    parts = pp.under(src, limit, tmp_path, "Invoice")
    assert len(parts) > 1 and all(p.stat().st_size <= limit for p in parts)
    text = "".join(pg.get_text() for p in parts for pg in fitz.open(p))
    assert [f"PAGE {n}" in text for n in range(1, 6)] == [True] * 5
    assert min(pp.PICTURE_DPI) >= 150


def test_a_copy_that_lost_text_is_never_used(tmp_path, monkeypatch):
    src = _noisy(tmp_path / "a.pdf", 2)

    def blank(_src, out, *_a):
        d = fitz.open()
        d.new_page(), d.new_page()
        d.save(out)

    monkeypatch.setattr(pp, "_repack", blank)
    monkeypatch.setattr(pp, "_at_dpi", blank)
    parts = pp.under(src, 1_600_000, tmp_path, "Invoice")
    assert "PAGE 1" in fitz.open(parts[0])[0].get_text()


@pytest.mark.parametrize("cols, papers, pages", [(5, {None}, None), (14, {9, 8}, 1), (37, {66}, 2)])
def test_a_wide_sheet_gets_bigger_paper_not_smaller_text(cols, papers, pages):
    ws = Workbook().active
    ws.append([f"C{n}" for n in range(cols)])
    for n in range(cols):
        ws.column_dimensions[ws.cell(1, n + 1).column_letter].width = 16
    pp._paper(ws)
    assert (int(ws.page_setup.paperSize) if ws.page_setup.paperSize else None) in papers
    assert ws.page_setup.fitToWidth == pages


def test_only_its_own_sheet_with_the_figures_the_sender_saved(tmp_path, monkeypatch):
    wb = Workbook()
    wb.active.title = "Rates"
    ws = wb.create_sheet("IV ")
    ws["A1"], ws["B1"] = "Total", "=Rates!A1*2"
    wb.save(tmp_path / "a.xlsx")
    real = load_workbook

    def load(path, data_only=False, **kw):
        got = real(path, **kw)
        if data_only:
            got["IV "]["B1"].value = 84      # what Excel had stored beside the formula
        return got

    monkeypatch.setattr("openpyxl.load_workbook", load)
    pp._one_sheet(tmp_path / "a.xlsx", "IV", tmp_path / "b.xlsx")
    book = real(tmp_path / "b.xlsx")
    assert book.sheetnames == ["IV "] and book["IV "]["B1"].value == 84


def test_a_file_libreoffice_cannot_draw_still_becomes_a_pdf(tmp_path, monkeypatch):
    from app.core import office_convert as oc

    def broken(*a, **k):
        raise oc.OfficeConversionFailed("no")

    monkeypatch.setattr(oc, "_run_soffice", broken)
    wb = Workbook()
    wb.active.append(["Part No", "Qty"])
    wb.active.append(["6001-2RS", 3600])
    wb.save(tmp_path / "a.xlsx")
    text = fitz.open(pp.excel_to_pdf(tmp_path / "a.xlsx", "Sheet", tmp_path / "w"))[0].get_text()
    assert "6001-2RS" in text and "3600" in text


def test_text_that_came_out_too_small_is_printed_again_on_more_paper(tmp_path, monkeypatch):
    from app.core import office_convert as oc

    seen = []

    def fake(book, *_a):
        seen.append(load_workbook(book).active.page_setup.fitToHeight)
        d = fitz.open()
        d.new_page().insert_text((50, 60), "Total 84", fontsize=5 if len(seen) == 1 else 8)
        d.save(tmp_path / f"p{len(seen)}.pdf")
        return tmp_path / f"p{len(seen)}.pdf"

    monkeypatch.setattr(oc, "convert_to_pdf", fake)
    wb = Workbook()
    wb.active.append(["Total", 84])
    wb.save(tmp_path / "a.xlsx")
    assert pp.excel_to_pdf(tmp_path / "a.xlsx", "Sheet", tmp_path / "w").name == "p2.pdf"
    assert len(seen) == 2


def test_a_copy_whose_scan_went_blank_is_not_the_same(tmp_path):
    src = _noisy(tmp_path / "a.pdf", 1)
    d = fitz.open()
    d.new_page().insert_text((50, 60), "INVOICE PAGE 1")
    d.save(tmp_path / "b.pdf")
    assert pp._intact(src, src) and not pp._intact(tmp_path / "b.pdf", src)
