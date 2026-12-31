"""classify_page / filter_pages: drop carrier terms-and-conditions pages before
classification and extraction, without ever losing a real data page."""

from app.core.page_filter import classify_page, filter_pages, kept_page_to_original

# A real excerpt matching the exact Blue Anchor Line boilerplate this filter was built
# for (from a real customer's sea waybill), trimmed but keeping enough signature phrases.
BLUE_ANCHOR_TERMS_PAGE = """
1. DEFINITIONS
"Carrier" means Transpac Container System Pte. Ltd., 5 Temasek Boulevard, trading as
Blue Anchor Line.
2. CONTRACTING PARTIES
3. CARRIER'S TARIFF
4. NON-NEGOTIABILITY
Notwithstanding the application to this sea waybill of the Hague Rules, or the Hague-Visby
Rules, this sea waybill is not negotiable.
5. SUB-CONTRACTING AND INDEMNITIES
The Merchant shall Indemnify the Carrier against all consequences thereof, howsoever
caused, of whatsoever nature, and the burden of proof and limitation of liability shall
rest as set out herein.
6. CARRIER'S LIABILITY
21. JURISDICTION AND LAW
Disputes arising under this sea waybill shall be determined by the courts of London,
United Kingdom, and the Both-to-Blame Collision clause and General Average provisions
under Port to Port Transport shall apply, as the servant or agent of the Carrier.
"""

# A genuine data page: dense with numbers, short, no clause structure.
REAL_BL_DATA_PAGE = """
Shipper: DTDS TECHNOLOGY PTE LTD, Blk 19 Kallang Ave, #05-153, Singapore 339410
Consignee: FLEXTRONICS INTERNATIONAL MANAGEMENT SERVICES LTD
MAWB: 160-CTU-16187986   HAWB No: CTUA2605766
Port of Loading: CHENGDU   Port of Discharge: CHENNAI
Gross Weight: 3.56 Kg   Net Weight: 1.78 Kg
Invoice No: DSMI-28082026   Invoice Date: 28/08/2026
"""

# A page that legitimately mentions ONE of the signature phrases but is still a real data
# page - must NOT be dropped (the freight certificate / BL form false-positive case).
FREIGHT_CERT_MENTIONING_DANGEROUS_GOODS = """
Freight Certificate
Shipment does not contain DANGEROUS GOODS.
Ocean Freight: USD 850.00
Destination Handling Fee: USD 120.00
Total: USD 970.00
"""


def test_classify_page_flags_real_terms_page_via_signature():
    is_boiler, why = classify_page(BLUE_ANCHOR_TERMS_PAGE)
    assert is_boiler is True
    assert "signature" in why


def test_classify_page_does_not_flag_a_real_data_page():
    is_boiler, why = classify_page(REAL_BL_DATA_PAGE)
    assert is_boiler is False
    assert why == ""


def test_classify_page_does_not_flag_one_incidental_signature_word():
    # One hit ("DANGEROUS GOODS") must sit well below the threshold (6) - this is exactly
    # the case the threshold was chosen to protect.
    is_boiler, _ = classify_page(FREIGHT_CERT_MENTIONING_DANGEROUS_GOODS)
    assert is_boiler is False


def test_classify_page_handles_empty_and_whitespace():
    assert classify_page("") == (False, "")
    assert classify_page("   \n\t  ") == (False, "")


def test_classify_page_curly_quotes_still_match_signature_patterns():
    # The real document uses curly apostrophes ("Carrier’s Tariff") - _normalise must
    # straighten them before the regex patterns (written with straight quotes) can match.
    text = BLUE_ANCHOR_TERMS_PAGE.replace("Carrier's", "Carrier’s")
    is_boiler, _ = classify_page(text)
    assert is_boiler is True


def test_filter_pages_drops_only_the_terms_page_and_renumbers():
    pages = [REAL_BL_DATA_PAGE, BLUE_ANCHOR_TERMS_PAGE, REAL_BL_DATA_PAGE]
    kept, dropped = filter_pages(pages, "test waybill")
    assert dropped == [2]
    assert len(kept) == 2
    assert all("DEFINITIONS" not in k for k in kept)


def test_filter_pages_keeps_everything_when_nothing_is_boilerplate():
    pages = [REAL_BL_DATA_PAGE, FREIGHT_CERT_MENTIONING_DANGEROUS_GOODS]
    kept, dropped = filter_pages(pages, "test doc")
    assert dropped == []
    assert kept == pages


def test_filter_pages_never_drops_every_page_even_if_all_look_like_terms():
    # Safety net: a document that is ENTIRELY boilerplate (or a false-positive run of
    # them) must stand down rather than return nothing at all.
    pages = [BLUE_ANCHOR_TERMS_PAGE, BLUE_ANCHOR_TERMS_PAGE]
    kept, dropped = filter_pages(pages, "all terms")
    assert dropped == []
    assert kept == pages


def test_filter_pages_with_empty_list_is_a_noop():
    assert filter_pages([], "empty") == ([], [])


def test_filter_pages_stands_down_when_the_only_real_content_is_all_boilerplate():
    # A blank page (failed OCR) plus one real terms page: the ONLY non-blank page is
    # boilerplate, so dropping it would leave nothing usable at all - the safety net
    # must stand down here, same as the all-boilerplate case above.
    pages = ["", BLUE_ANCHOR_TERMS_PAGE]
    kept, dropped = filter_pages(pages, "mixed")
    assert dropped == []
    assert kept == pages


def test_filter_pages_drops_terms_page_alongside_an_unrelated_blank_page():
    # Same shape, but now there IS a second real (non-blank) page - the blank page must
    # not artificially inflate the "all content" count and block a legitimate drop.
    pages = ["", BLUE_ANCHOR_TERMS_PAGE, REAL_BL_DATA_PAGE]
    kept, dropped = filter_pages(pages, "mixed2")
    assert dropped == [2]
    assert kept == ["", REAL_BL_DATA_PAGE]


def test_kept_page_to_original_maps_around_a_dropped_middle_page():
    # 3 original pages, page 2 dropped -> the kept list's two entries were originally
    # pages 1 and 3.
    assert kept_page_to_original(3, [2]) == [1, 3]


def test_kept_page_to_original_with_nothing_dropped_is_identity():
    assert kept_page_to_original(4, []) == [1, 2, 3, 4]


def test_kept_page_to_original_with_everything_dropped_is_empty():
    assert kept_page_to_original(2, [1, 2]) == []


def test_filter_pages_unaffected_when_extra_classifier_is_omitted():
    # Regression guard for the extra_classifier addition (app/core/custom_page_filter.py):
    # every existing call site omits it, so behaviour with the default None must be
    # byte-for-byte identical to before this parameter existed.
    pages = [REAL_BL_DATA_PAGE, BLUE_ANCHOR_TERMS_PAGE, REAL_BL_DATA_PAGE]
    assert filter_pages(pages, "test waybill") == filter_pages(pages, "test waybill", extra_classifier=None)


def test_filter_pages_extra_classifier_drops_a_page_the_builtin_rule_misses():
    extra = lambda t: (True, "custom match") if "SECRET BOILERPLATE" in t else (False, "")
    pages = [REAL_BL_DATA_PAGE, "SECRET BOILERPLATE PAGE", REAL_BL_DATA_PAGE]
    kept, dropped = filter_pages(pages, "test doc", extra_classifier=extra)
    assert dropped == [2]
    assert kept == [REAL_BL_DATA_PAGE, REAL_BL_DATA_PAGE]


def test_filter_pages_extra_classifier_not_consulted_when_builtin_rule_already_matches():
    # The built-in rule already flags this page; extra_classifier must not run redundantly
    # (and, if it somehow disagreed, the built-in verdict wins since it's tried first).
    calls = []

    def extra(t):
        calls.append(t)
        return False, ""

    filter_pages([BLUE_ANCHOR_TERMS_PAGE], "test doc", extra_classifier=extra)
    assert calls == []


# --- Rule 3: the page's own title ------------------------------------------------------------
# A freight FORWARDER's service terms, not a carrier's bill-of-lading terms. Expeditors'
# standard wording (the NCBFAA form), as it arrived on JOB-5BD175 in production on
# 30 Nov 2026: 26,358 characters that scored 1 signature marker, 0 clause headings and
# 1.4 legal phrases/1k, so rules 1 and 2 both passed it through and it rode into the Fright
# Certificate as page 2. The headings are Title Case and run INLINE with their clause.
FORWARDER_TERMS_PAGE = """TERMS AND CONDITIONS OF SERVICE
(Please Read Carefully)
By requesting or accepting goods or services from Expeditors, the Customer agrees to the
following terms and conditions of service ("Terms and Conditions of Service").
1. Definitions and Rules of Construction. "Expeditors" means Expeditors International of
Washington, Inc., and its subsidiaries and affiliates. "Customer" means the Person for whom
Expeditors directly or indirectly renders services, including all of the Person's agents,
contractors and other representatives, including shippers, importers, exporters, carriers,
secured parties, warehousemen, buyers and sellers, insurers and underwriters, break-bulk
agents, consignees, holders and assignees of Transport Documents.
2. Expeditors as Agent. Expeditors acts as the agent of the Customer for the purpose of
performing the services described herein, and shall not be liable for any loss or damage.
3. Choosing Routes or Agents. Expeditors may in its discretion select the routing, means and
procedure to be followed in the handling, transportation and delivery of the goods.
4. Quotations Not Binding. Quotations as to fees, rates of duty, freight charges, insurance
premiums or other charges given by Expeditors to the Customer are for informational purposes
only and are subject to change without notice.
5. Customer Responsibility. The Customer warrants that it is the owner or authorised agent of
the goods and accepts these Terms and Conditions of Service for itself and as agent.
6. Insurance. Expeditors shall not procure insurance on the Customer's behalf unless
instructed in writing, and the Customer shall bear the cost thereof.
7. Disclaimers and Limitation of Liability. Expeditors shall not be liable for any loss,
damage, expense or delay to the goods for any reason whatsoever where such goods are in the
custody, possession or control of third parties selected by Expeditors to forward, enter and
clear, transport or render other services with respect to such goods.
8. Advancing Money. All charges must be paid by the Customer in advance unless Expeditors
agrees in writing to extend credit, and the granting of credit in a single instance shall not
oblige Expeditors to extend credit thereafter.
9. Indemnification and Security. The Customer agrees to indemnify, defend and hold Expeditors
harmless from any claims, liability or penalty asserted by any government or other party.
10. Costs of Collection. In any dispute involving money due to Expeditors, the Customer shall
pay the costs of collection, including reasonable attorney fees and interest.
11. General Lien and Right to Sell Customer's Property. Expeditors shall have a continuing
lien on any and all property of the Customer coming into its actual or constructive
possession, custody or control, for all claims of whatsoever nature.
12. No Duty to Maintain Records. The Customer acknowledges that it has the duty and sole
responsibility to maintain all records required under the customs laws and regulations.
13. Governing Law, Consent to Jurisdiction and Venue. These Terms and Conditions of Service
and the relationship of the parties shall be construed according to the laws of the State of
Washington without giving consideration to principles of conflict of law.
14. Severability. In the event any paragraph herein is held to be invalid or unenforceable,
the remaining provisions shall remain in full force and effect notwithstanding.
"""


def test_classify_page_flags_a_forwarder_terms_page_by_its_title():
    is_boilerplate, why = classify_page(FORWARDER_TERMS_PAGE)
    assert is_boilerplate
    assert why.startswith("title:"), why


def test_a_short_page_printing_a_terms_heading_keeps_its_data():
    """An invoice with a conditions footnote is not a terms page - the length bar is why."""
    short = "TERMS AND CONDITIONS OF SERVICE\nSee our website for full conditions.\n"
    assert classify_page(short)[0] is False


def test_the_title_rule_needs_a_digit_free_page():
    """Same title and length, but full of amounts and dates: real data, never dropped."""
    data = ("TERMS AND CONDITIONS OF SERVICE\n"
            + "Invoice 12345 dated 29/11/2026 amount 35,713.00 weight 820.00 kgs\n" * 80)
    assert len(data) >= 3000
    assert classify_page(data)[0] is False


def test_the_title_must_be_at_the_top_not_buried_in_the_prose():
    buried = ("COMMERCIAL INVOICE\nInvoice No ABC-123\nQty 400 PCS\nPart 7788-X\n"
              + "Goods are supplied subject to our terms and conditions of service.\n" * 60)
    assert len(buried) >= 3000
    assert classify_page(buried)[0] is False


def test_filter_pages_sends_the_forwarder_terms_page_away_and_keeps_the_invoice():
    invoice = "Tax Invoice\nInvoice No KA202627T043233\nAIR FREIGHT CHARGES 11,798.00\n"
    kept, dropped = filter_pages([invoice, FORWARDER_TERMS_PAGE], "Tax Invoice.pdf")
    assert kept == [invoice]
    assert dropped == [2]


# ---- the back of an air waybill (31 Dec 2026) -------------------------------------------
# Worded like the conditions printed there; not a copy of any forwarder's page.
AIR_WAYBILL_BACK = """NOTICE CONCERNING CARRIER’S LIMITATION OF LIABILITY
If the carriage has an ultimate destination or stop in another country, the Montreal
Convention or the Warsaw Convention may apply and may limit what the carrier has to pay.
CONDITIONS OF CONTRACT
1. In this contract "carrier" includes every air carrier that carries the goods, and
"Special Drawing Rights" are those of the International Monetary Fund.
2. Agreed stopping places may be changed by the carrier in case of necessity.
3. The carrier undertakes to complete the carriage with reasonable dispatch.
4. Any right to damages ends unless an action is brought within the time allowed.
5. A complaint must be made in writing by the person entitled to delivery.
""" + "The carrier's liability is not limited where wilful misconduct is proved against it.\n" * 40

# The FACE of the same waybill names the notice and the conditions too - and holds the data.
AIR_WAYBILL_FACE = """921 / HAN 6440 6904 HAWB No: ESHAN26C0093
Shipper's Name and Address: DTDS TECHNOLOGY PTE LTD, Blk 19 Kallang Ave
It is agreed that the goods described herein are accepted in apparent good order and condition
and SUBJECT TO THE CONDITIONS OF CONTRACT ON THE REVERSE HEREOF. THE SHIPPER'S ATTENTION IS
DRAWN TO THE NOTICE CONCERNING CARRIER'S LIMITATION OF LIABILITY.
Pieces 3 Gross Weight 156.0 K Chargeable Weight 170.5 Total Collect 1,245.50
""" + "Consignee, agent, airport of departure, handling information and nature of goods.\n" * 40


def test_the_back_of_an_air_waybill_is_terms():
    is_boilerplate, why = classify_page(AIR_WAYBILL_BACK)
    assert is_boilerplate
    assert why.startswith("air waybill conditions:"), why


def test_a_phrase_broken_over_two_lines_still_counts():
    broken = AIR_WAYBILL_BACK.replace("the Warsaw Convention", "the Warsaw\nConvention")
    assert classify_page(broken)[0] is True


def test_the_face_of_an_air_waybill_is_never_terms():
    assert len(AIR_WAYBILL_FACE) >= 3000
    assert classify_page(AIR_WAYBILL_FACE)[0] is False


def test_an_air_waybill_keeps_its_face_and_loses_its_back():
    kept, dropped = filter_pages([AIR_WAYBILL_FACE, AIR_WAYBILL_BACK], "1079663136.pdf")
    assert kept == [AIR_WAYBILL_FACE]
    assert dropped == [2]


def test_a_scanned_face_with_no_text_never_leaves_the_waybill_empty():
    """Only the back could be read: the filter stands down, both pages stay."""
    pages = ["", AIR_WAYBILL_BACK]
    assert filter_pages(pages, "scan.pdf") == (pages, [])


def test_conditions_full_of_figures_are_kept():
    data = AIR_WAYBILL_BACK + "Invoice 12345 dated 29/11/2026 amount 35,713.00 weight 820.00 kgs\n" * 30
    assert classify_page(data)[0] is False


def test_general_terms_of_sale_are_terms_by_their_title():
    prose = "Seller and Buyer agree that delivery is subject to these provisions in every respect.\n" * 45
    for title in ("GENERAL TERMS AND CONDITIONS OF SALE", "General Terms", "Conditions of Sale"):
        assert classify_page(f"{title}\n{prose}")[0] is True, title


def test_a_heading_that_is_not_terms_keeps_its_page():
    prose = "The goods are packed in cartons and stored in a dry place before they are loaded.\n" * 45
    for title in ("Terms of Payment", "Terms of Delivery", "Conditions of Licence", "General Cargo"):
        assert classify_page(f"{title}\n{prose}")[0] is False, title
