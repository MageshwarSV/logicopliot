"""A freight forwarder's own "Tax Invoice" is a freight document and nothing else.

JOB-5BD175 (production, 30 Nov 2026): Expeditors' own 2-page tax invoice for the shipping
service went to Fright Certificate AND one of its pages was also given to Invoice 1, so the
real commercial invoice was pushed down to Invoice 2 and Invoice 1 had no Supplier Name and
no Total Invoice Value to read - the job failed. 30 production jobs carried the same double
placement.

The page carries both signatures honestly: it IS headed "Tax Invoice" with an invoice number
and date, and it DOES itemise air freight charges. The rule that settles it: a page billing
for the SHIPPING is freight, not an invoice - but only when the forwarder signature is
unmistakable, because a CIF goods invoice legitimately carries one freight line and must
stay an Invoice.

On the three NON air-import classifiers the rule is present but rarely reached: their Freight
supporting list is the original 6 markers, where air import's has grown to 12 (customs
clearance, delivery order fees, pickup fees, charges collect...). Enriching those three is a
separate change with its own evidence - their marker lists are shared with sea freight
documents this fix has no samples of. test_mechanism_fires_on_every_classifier pins the rule
itself everywhere; the live-document test is air import's, where the markers exist.
"""
import pytest

from app.core import (
    classifier_air_export,
    classifier_air_import,
    classifier_sea_export,
    classifier_sea_import,
)

MODULES = [classifier_air_import, classifier_air_export,
           classifier_sea_import, classifier_sea_export]
IDS = ["air_import", "air_export", "sea_import", "sea_export"]

CANDIDATES = [
    {"key": "inv", "name": "Invoice", "doc_type": "Invoice", "fields": []},
    {"key": "frt", "name": "Fright Certificate", "doc_type": "Freight", "fields": []},
    {"key": "pl", "name": "Packing List", "doc_type": "PackingList", "fields": []},
]

# Trimmed from the real page production misfiled - same headings, same charge lines. Its
# forwarder markers (customs clearance / delivery order fees / pickup fees / charges collect)
# are the ones only air import's list carries.
FORWARDER_TAX_INVOICE = """Expeditors        Tax Invoice
INVOICE DATE: 29/11/2026   INVOICE NUMBER: KA202627T043233
PLACE OF SUPPLY: TAMIL NADU      TOTAL INVOICE AMOUNT: 35,713.00
AWB / BL: 125-26741545    HAWB / HBL: 4210236229
CHARGEABLE WEIGHT: 5.00 K
DESCRIPTION              HSN CODE    AMOUNT
AIR FREIGHT CHARGES      996531      11,798.00
CHARGES COLLECT FEES     996719       1,250.00
CUSTOMS CLEARANCE        996719       2,359.60
DELIVERY ORDER FEES      996719       2,500.00
PICKUP FEES              996719       4,719.20
"""

# Only markers EVERY classifier carries (THC, BAF, handling charges, chargeable weight), so
# this reaches the threshold on all four and pins the rule itself rather than one marker list.
FORWARDER_SHARED_MARKERS = """Tax Invoice
Invoice No: FF-5501   Invoice Date: 20-Nov-2026
FREIGHT CHARGES        1,200.00
THC                      300.00
BAF                      150.00
HANDLING CHARGES         200.00
CHARGEABLE WEIGHT: 820.00 KGS
Total Invoice Value    1,850.00
"""

# A real goods invoice, CIF, so it carries ONE freight line. Must stay an Invoice.
CIF_GOODS_INVOICE = """COMMERCIAL INVOICE
Invoice No: ABC-123   Invoice Date: 12-Nov-2026
Part Number 7788-X  Qty 400 PCS  Unit Price USD 12.50  Amount USD 5,000.00
HSN 8471   Terms of payment: 30 days
FREIGHT CHARGES        USD 450.00
Total Invoice Value    USD 5,450.00
"""

# The other half of the rule the customer gave: no freight charges on it at all, so it is an
# ordinary invoice and must still be offered to the Invoice slot.
PLAIN_TAX_INVOICE = """Tax Invoice
Invoice No: TI-9001    Invoice Date: 01-Nov-2026
Part Number 5512  Qty 10 PCS  Unit Price USD 30.00
HSN 8544   Total Invoice Value USD 300.00
"""


def test_the_live_document_claims_freight_only():
    """The page production actually misfiled, on the classifier that saw it."""
    keys = classifier_air_import._page_signature_keys(FORWARDER_TAX_INVOICE, CANDIDATES)
    assert "frt" in keys, "the forwarder's bill must still be a freight document"
    assert "inv" not in keys, "it must NOT also be offered to the Invoice slot"


@pytest.mark.parametrize("mod", MODULES, ids=IDS)
def test_mechanism_fires_on_every_classifier(mod):
    keys = mod._page_signature_keys(FORWARDER_SHARED_MARKERS, CANDIDATES)
    assert "frt" in keys
    assert "inv" not in keys


@pytest.mark.parametrize("mod", MODULES, ids=IDS)
def test_cif_goods_invoice_is_still_an_invoice(mod):
    assert "inv" in mod._page_signature_keys(CIF_GOODS_INVOICE, CANDIDATES)


@pytest.mark.parametrize("mod", MODULES, ids=IDS)
def test_tax_invoice_without_freight_charges_is_still_an_invoice(mod):
    keys = mod._page_signature_keys(PLAIN_TAX_INVOICE, CANDIDATES)
    assert "inv" in keys
    assert "frt" not in keys, "nothing on it bills for shipping"


@pytest.mark.parametrize("mod", MODULES, ids=IDS)
def test_one_freight_marker_is_not_enough_to_suppress_the_invoice(mod):
    """The guard is the marker COUNT, not the mere presence of the word freight."""
    _, cif_hits = mod._keyword_signature_match(CIF_GOODS_INVOICE, "Freight")
    _, fwd_hits = mod._keyword_signature_match(FORWARDER_SHARED_MARKERS, "Freight")
    assert cif_hits < mod._FREIGHT_ONLY_MARKERS <= fwd_hits
