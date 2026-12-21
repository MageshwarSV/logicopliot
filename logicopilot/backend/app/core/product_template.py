"""The Product Master Excel template (21 Dec 2026): one sheet of products with every duty notification
column, in the Live IMPEX ITEMS names (Basic_Notn, IGST_LevyNotnSrNo, AIDC_LevyNotn ...), so the upload
(app/core/product_import.py) maps every column by itself and an ERP person reads them at sight.

    build_template()            the empty template, two example rows and a "How to fill" sheet
    build_products(db, tenant)  the company's active products in the same layout - download, edit, upload
                                again to update (the upload counts first and keeps a conflict unless
                                "take the file's values" is chosen)

A downloaded product carries its duty values only where one value applies to every importer, Shipment
Type and origin today (no conditions, in force); a value with conditions or dates stays in Cargora and
is edited on the product.
"""
from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import or_
from sqlalchemy.orm import Session

SHEET = "Products"
GUIDE = "How to fill"
PRODUCT = "Product"
# (heading, group, what goes in it, product field or (duty code, part), example 1, example 2)
COLUMNS: tuple[tuple, ...] = (
    ("Importer", PRODUCT, "Importer / exporter. EMPTY = every importer of the company", "importer", "", "ABC INDIA PVT LTD"),
    ("Part Code", PRODUCT, "Supplier / material part code (Part Code or Product Description needed)", "part_code",
     "PN-1100146832", "PN-1200296208"),
    ("Product Description", PRODUCT, "Description as on the invoice", "description", "LED STRIP, PITCH 25MM", "POWER SUPPLY 24V"),
    ("CTH", PRODUCT, "8-digit Indian tariff code (required)", "cth", "85319000", "85044010"),
    ("General Description", PRODUCT, "Optional", "general_description", "LED STRIP", "POWER SUPPLY"),
    ("End Use", PRODUCT, "Optional", "end_use", "", ""),
    ("Basic_Notn", "Basic Customs Duty", "Notification no., e.g. 045/2025", ("BCD", "notification"), "", "057/2017"),
    ("Basic_NotnSrNo", "Basic Customs Duty", "Serial no. in that notification", ("BCD", "serial"), "", "13"),
    ("SWS_Notn", "Social Welfare Surcharge", "Notification no.", ("SWS", "notification"), "", ""),
    ("SWS_NotnSrNo", "Social Welfare Surcharge", "Serial no.", ("SWS", "serial"), "", ""),
    ("IGST_LevyNotn", "IGST levy", "Notification no., e.g. 009/2025", ("IGST_LEVY", "notification"), "009/2025", "009/2025"),
    ("IGST_LevyNotnSrNo", "IGST levy", "Serial no., e.g. II503", ("IGST_LEVY", "serial"), "II503", "II477"),
    ("IGST_LevyNotnFlag", "IGST levy", "Flag, e.g. +", ("IGST_LEVY", "flag"), "+", "+"),
    ("IGST_ExemptionNotnType", "IGST exemption", "Exemption type, e.g. G", ("IGST_EXEMPTION", "type"), "", ""),
    ("IGST_ExemptionNotn", "IGST exemption", "Notification no.", ("IGST_EXEMPTION", "notification"), "", ""),
    ("IGST_ExemptionNotnSrNo", "IGST exemption", "Serial no.", ("IGST_EXEMPTION", "serial"), "", ""),
    ("IGST_ExemptionNotnFlag", "IGST exemption", "Flag", ("IGST_EXEMPTION", "flag"), "", ""),
    ("IGST_CompCessNotn", "Compensation Cess", "Notification no. - only goods that carry the cess", ("COMP_CESS", "notification"), "", ""),
    ("IGST_CompCessNotnSrNo", "Compensation Cess", "Serial no.", ("COMP_CESS", "serial"), "", ""),
    ("IGST_CompCessNotnFlag", "Compensation Cess", "Flag", ("COMP_CESS", "flag"), "", ""),
    ("AIDC_LevyNotn", "AIDC", "Notification no., e.g. 011/2021", ("AIDC", "notification"), "011/2021", "011/2021"),
    ("AIDC_LevyNotnSrNo", "AIDC", "Serial no., e.g. 17", ("AIDC", "serial"), "17", "17"),
)
HEADINGS = tuple(c[0] for c in COLUMNS)
# Light group colours for the heading row (an Excel file, not a Cargora screen).
_FILL = {PRODUCT: "DCE6F7", "Basic Customs Duty": "E2EFDA", "Social Welfare Surcharge": "FFF2CC", "IGST levy": "FCE4D6",
         "IGST exemption": "F8CBAD", "Compensation Cess": "EDE7F6", "AIDC": "DDEBF7"}
_PART_ATTR = {"notification": "notification", "serial": "serial", "flag": "flag", "type": "treatment_type"}
RULES = (
    ("One row per product.", "The same part code with another CTH or description is another row."),
    ("Required", "CTH (8 digits), and Part Code or Product Description - both is better."),
    ("Importer", "Empty = the product is for every importer of the company. Fill it only for an importer's own CTH / duty."),
    ("Duty columns", "Fill a duty's Notn column whenever its SrNo / Flag / Type is filled. Leave a duty empty when it does not apply."),
    ("Format", "Keep cells as text: 009/2025, 85044010, II503 - do not let Excel turn them into dates or numbers."),
    ("Headings", "Do not rename them - Cargora matches the columns by these names. Extra columns are ignored."),
    ("Updating", "Download My products, change it, upload it: Cargora counts first. A product that already has another "
                 "CTH or duty value is kept and listed unless you choose to take the file's values."),
    ("Examples", "Delete the two example rows of the template before uploading."),
)


def _width(heading: str) -> int:
    return max(14, len(heading) + 2)


def build_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    for i, (h, group, _what, _src, ex1, ex2) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=i, value=h)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor=_FILL[group])
        ws.cell(row=2, column=i, value=ex1 or None)
        ws.cell(row=3, column=i, value=ex2 or None)
        ws.column_dimensions[get_column_letter(i)].width = _width(h)
        for r in range(2, 1002):          # text format, so 009/2025 or a leading-zero code stays as typed
            ws.cell(row=r, column=i).number_format = "@"
    ws.freeze_panes = "A2"
    _guide(wb.create_sheet(GUIDE))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _guide(g) -> None:
    g.column_dimensions["A"].width = 26
    g.column_dimensions["B"].width = 30
    g.column_dimensions["C"].width = 80
    g.append(["Cargora Product Master - upload template"])
    g["A1"].font = Font(bold=True, size=13)
    g.append([])
    for k, v in RULES:
        g.append([k, "", v])
    g.append([])
    g.append(["Heading", "Duty / group", "What goes in it"])
    for c in g[g.max_row]:
        c.font = Font(bold=True)
    for h, group, what, *_ in COLUMNS:
        g.append([h, group, what])
    for row in g.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")


def _plain_duties(db: Session, tenant_id: str) -> dict[str, dict[str, object]]:
    """product id -> duty code -> the one value with no conditions in force today (verified, then newest)."""
    from app.models.product_master import ProductDutyTreatment as T

    today = date.today()
    rows = (db.query(T).filter(T.tenant_id == tenant_id, T.status == "active", T.importer_key == "",
                               T.origin_country == "", T.group_id.is_(None),
                               or_(T.valid_from.is_(None), T.valid_from <= today),
                               or_(T.valid_until.is_(None), T.valid_until >= today))
            .order_by(T.verified.desc(), T.updated_at.desc()).all())
    out: dict[str, dict[str, object]] = {}
    for t in rows:
        out.setdefault(t.product_id, {}).setdefault(t.duty_type, t)
    return out


def build_products(db: Session, tenant_id: str) -> bytes:
    """The company's active products in the template layout (write-only: 70,000 rows stay light)."""
    from app.models.product_master import Product

    duties = _plain_duties(db, tenant_id)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(SHEET)
    for i, h in enumerate(HEADINGS, 1):
        ws.column_dimensions[get_column_letter(i)].width = _width(h)
    head = []
    for h, group, *_ in COLUMNS:
        c = WriteOnlyCell(ws, value=h)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor=_FILL[group])
        head.append(c)
    ws.append(head)
    q = (db.query(Product).filter(Product.tenant_id == tenant_id, Product.status == "active")
         .order_by(Product.importer, Product.part_code, Product.description, Product.cth))
    for p in q.yield_per(2000):
        mine = duties.get(p.id, {})
        row = []
        for _h, _g, _w, src, *_ in COLUMNS:
            if isinstance(src, tuple):
                t = mine.get(src[0])
                row.append(getattr(t, _PART_ATTR[src[1]]) if t is not None else None)
            else:
                row.append(getattr(p, src) or None)
        ws.append(row)
    g = wb.create_sheet(GUIDE)
    g.append(["Cargora Product Master - your products. Change them and upload this file again."])
    for k, v in RULES:
        g.append([k, "", v])
    g.append(["Duty values", "", "Only a value that applies to every importer, Shipment Type and origin today is in this file; "
                                 "values with conditions or dates stay in Cargora and are changed on the product."])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
