"""The DSR layouts, as data: each customer's own headings, in its own order, and which of our values goes under each.

A new DSR starts as a copy of one of these (Tenant Admin > Daily Status Report); after that its columns, sheets and
job choice are that DSR's own settings, changed there and not here.

A column is {"key", "label"[, "value"]}: key is one of SOURCES (filled by itself), else any other name = typed by the
staff; value = the same fixed text on every row. A heading we have no sure value for is typed, never guessed.
"""
from __future__ import annotations

# What can be filled by itself -> what it is (shown in the DSR's column settings)
SOURCES: dict[str, str] = {
    "sno": "Serial number", "ref": "ERP job number", "job_date": "ERP job date", "pre_alert": "Job received date",
    "stream": "Shipment type", "station": "ERP branch", "port_code": "Port code", "port_of_shipment": "Port of shipment",
    "country_of_origin": "Country of origin", "consignee": "Importer", "supplier": "Supplier (Cargora job)",
    "batch": "Importer reference number", "department": "Department (B/E Heading)", "description": "Goods description",
    "liner": "Shipping line", "mbl": "MBL number", "hbl": "HBL number", "hbl_date": "HBL date", "sims": "SIMS / NFMIMS",
    "fcl_lcl": "FCL / LCL", "containers": "Number of containers (Cargora job, else the IGM)", "c20": "20 ft containers (Cargora job)",
    "c40": "40 ft containers (Cargora job)", "container_type": "Container type (Cargora job)",
    "container_no": "Container numbers (Cargora job, else the IGM)", "vessel": "Vessel / voyage (Cargora job)", "packages": "Packages",
    "gross_wt": "Gross weight", "pkg_weight": "Packages and weight", "invoice_no": "Invoice numbers",
    "invoice_date": "Invoice date", "invoice_value": "Invoice value", "currency": "Invoice currency",
    "igm_no": "IGM number", "igm_date": "IGM date", "be_no": "BE number", "be_date": "BE date",
    "be_no_date": "BE number and date", "be_type": "BE type", "boe_type": "BE type with warehouse", "bcd": "Basic duty",
    "sws": "SWS", "igst": "IGST", "ass_value": "Assessable value", "duty_total": "Total duty",
    "cfs": "CFS, or DPD (ERP, else the LDB container site)",
    "cntr_in_out": "Container port in / port out / CFS in (LDB container site)",
    "inward_date": "Inward date", "assessed_date": "Assessed date", "duty_came": "Duty came on (text)",
    "duty_paid_date": "Duty paid date", "do_date": "DO collected date", "exam_date": "Examined date",
    "ooc_date": "Out of charge date", "gate_pass_date": "Gate pass date", "cfs_arrival_date": "CFS arrival date (ERP, else the LDB container site)",
    "destuff_date": "Destuffing date", "delivery_date": "Delivery date", "empty_date": "Empty container received date",
    "cleared_date": "Cleared date (delivery, else out of charge)", "status": "Status in words",
    "erp_remarks": "Remarks in the ERP", "customer_remark": "Customer remark in the ERP", "delivery_place": "Delivery place",
}


def _cols(*pairs) -> list[dict]:
    return [{"key": k, "label": label} for k, label in pairs]


JUSDA = _cols(
    ("sno", "S.no"), ("pre_alert", "Pre-alert \nDate"), ("ref", "Our Ref#"), ("consignee", "Consignee Name"),
    ("supplier", "Suppliers Name"), ("batch", "BATCH NO "), ("department", "Department\nFATP / MLB"),
    ("description", "Description"), ("liner", "LINER"), ("mbl", "MBL NO"), ("hbl", "House BL No"),
    ("sims", "SIMS /NFIMIS"), ("fcl_lcl", "FCL / LCL"), ("containers", "No of Container"),
    ("container_type", "Type of Container"), ("container_no", "Container NO"), ("vessel", "Vessel Name/Voyage"),
    ("etd", "ETD Date"), ("eta", "ETA Date"), ("packages", "No of pkgs"), ("gross_wt", "Gross Weight"),
    ("forwarder", "Forwarder"), ("incoterms", "Inco terms"), ("invoice_no", "Invoice Number"),
    ("invoice_date", "Invoice Date"), ("invoice_value", "Invoice Value"), ("currency", "Invoice Currency"),
    ("be_no", "BOE No"), ("be_date", "BOE Date"), ("boe_type", "Type of BoE\n Bond\n MOOWR"), ("cfs", "CFS"),
    ("cntr_in_out", "CNTR - IN/OUT"), ("ooc_date", "OOC DATE"), ("status", "Daywise Process Shipment Status"),
    ("delivery_place", "DELIVERY PLACE "))
JUSDA_SHEETS = [
    {"name": "FHH MAA SHIPMENT", "importer_contains": ["FOXCONN HON HAI"],
     "not_contains": ["BLR", "BENGALURU", "BANGALORE", "DEVANAHALLI"], "consignee": "FOXCONN HON HAI",
     "delivery_place": "SUNGUVARCHATRAM"},
    {"name": "FHH BLR SHIPMENT", "importer_contains": ["FOXCONN HON HAI"],
     "also_contains": ["BLR", "BENGALURU", "BANGALORE", "DEVANAHALLI"], "consignee": "FOXCONN HON HAI - BLR",
     "delivery_place": "BLR"},
    {"name": "YT SHIPMENT", "importer_contains": ["YUZHAN"], "consignee": "YUZHAN TECHNOLOGY", "department": "YT",
     "extra": ["cntr_in_out"]},
    {"name": "OTHER SHIPMENT"},
]

_FOXCONN = _cols(
    ("sno", "S.no"), ("pre_alert", "Pre-alert \nDate"), ("ref", "Our Ref#"), ("consignee", "Consignee Name"),
    ("supplier", "Suppliers Name"), ("boe_type", "BE  TYPE"), ("description", "Description"), ("mbl", "MBL NO"),
    ("hbl", "House BL No"), ("sims", "SIMS /NFIMIS"), ("fcl_lcl", "FCL / LCL"), ("containers", "No of Container"),
    ("container_type", "Type of Container"), ("container_no", "Container NO"), ("vessel", "Vessel Name/Voyage"),
    ("etd", "ETD Date"), ("eta", "ETA Date"), ("packages", "No of pkgs"), ("gross_wt", "Gross Weight"),
    ("forwarder", "Forwarder"), ("incoterms", "Inco terms"), ("invoice_no", "Invoice Number"),
    ("invoice_date", "Invoice Date"), ("invoice_value", "Invoice Value"), ("currency", "Invoice Currency"),
    ("be_no", "BOE No"), ("be_date", "BOE Date"), ("cfs", "CFS"), ("ooc_date", "OOC DATE"),
    ("status", "Daywise Process Shipment Status"))


def _nokia(cleared: bool) -> list[dict]:
    return _cols(
        ("sno", "SL.NO "), ("lsp", "LSP"), ("ref", "JOB REF NO"), ("duty_came", "Clearance Status"),
        ("country_of_origin", "Country \nof Origin"), ("port_of_shipment", "Port of \nOrigin"), ("supplier", "Shipper Name"),
        ("description", "ITEM DESCRIPTION"), ("invoice_no", "Inv No"), ("invoice_value", "INVOICE VALUE"),
        ("container_no", "container"), ("c20", "20 ft"), ("c40", "40 ft "), ("fcl_lcl", "LCL/FCL"),
        *((("hbl", "HBL/HAWBNo"), ("mbl", "MBL")) if cleared else (("mbl", "MBL NO "), ("hbl", "HBL NO"))),
        ("packages", "NO OF PKGS"), ("gross_wt", "Gr.\nWeight"), ("hbl_date", "HAWB \nDate"),
        ("vessel", "Flt No/Vessel name"), ("eta", "Flight /Vessel\nETA Date"), ("be_no", "BOE num"), ("be_date", "BOE Date"),
        ("bcd", "BCD"), ("sws", " SWS"), ("igst", "IGST"), ("ass_value", "ASS.VALUE"), ("duty_total", "Total Duty"),
        ("pre_alert", "Prealert \nReceived \ndt" if cleared else "Prealert \nReceived dt"), ("delay_reason", "Delay Reason"),
        ("duty_paid_date", "DUTY PAID DATE"), ("duty_type", "DUTY TYPE"),
        (("ooc_date", "CUSTOMS CLEARANCE PROCESS COMPLETED DATE(OOC DATE)") if cleared else
         ("first_part_yield", "First Part Yield(Where there is any customs queyr raised) Y/N")),
        ("do_date", "DO RECEIVED DATE"), ("remarks", "REMARKS"))


_EI = _cols(
    ("sno", "S.No."), ("ref", "Our Ref No"), ("batch", "EI Ref No"), ("consignee", "NAME OF IMPORTER"),
    ("hbl", "HOUSE BILL OF LADING"), ("mbl", "MBL NO."), ("eta", "ETA"), ("invoice_no", "COMMERCIAL INVOICE"),
    ("container_no", "CONTAINERS"), ("fcl_lcl", "MODE"), ("supplier", "SUPPLIER"), ("packages", "PACKAGES"),
    ("gross_wt", "GROSS WEIGHT"), ("cfs", "CFS"), ("sez_dta", "SEZ/DTA"), ("be_type", "TYPE"),
    ("be_no", "BILL OF ENTRY (ENF)"), ("be_date", "DATE (ENF)"), ("ooc_date", "Out of Charge (ICC)"),
    ("remarks", "REMARKS"), ("status", "STATUS"))

_KN = _cols(
    ("sno", "S. No."), ("port_code", "Station"), ("ref", "JOB NO"), ("hbl", "BAL/HBL"), ("consignee", "Cnee Name"),
    ("pre_alert", "Pre-alert Rcvd (Date)"), ("checklist_date", "Checklist Shared Dt"), ("fcl_lcl", "LCL/ FCL"),
    ("eta", "ETA Port (Date)"), ("cfs_arrival_date", "ICD/CFS Arrival Date"), ("destuff_date", "DeStuffing Dt"),
    ("be_no", "BoE No"), ("be_date", "BoE Date"), ("rms_exam", "RMS / Exam / SEZ"),
    ("assessed_date", "Assessment/ Duty Requested Dt"), ("duty_paid_date", "Duty Paid Date"),
    ("ooc_date", "Customs O/C (Date)"), ("special_clearance", "Special Clearance (ADC, EPCG etc)"),
    ("gate_pass_date", "Gatepass Date"), ("post_clearance", "Post Clearance Doc Submission dt."), ("remarks", "Remarks"))

_HUSKY = _cols(
    ("sno", "S. No."), ("stream", "Product"), ("station", "Station"), ("pre_alert", "Docs Received Date"),
    ("checklist_date", "Checklist Shared Dt"), ("supplier", "SUPPLIER NAME"), ("description", "Cargo Description "),
    ("etd", "ETD"), ("eta", "ETA"), ("hbl", "HBL"), ("inward_date", "INWARDDate"), ("be_no", "BOE No "),
    ("be_date", "BOE Date"), ("ass_value", "Ass. Value"), ("duty_total", "Duty"), ("packages", "Pkgs"), ("gross_wt", "GR.WT"),
    ("rms_exam", "RMS/Exam"), ("assessed_date", "Assessment Dt / Duty Rquested Dt"), ("duty_paid_date", "Duty Payment Dt"),
    ("special_clearance", "Special Clearance (ADC, EPCG etc)"), ("delivery_date", "Shipment Released on / Out for Delivery Date"),
    ("penalty", "Penalty / MOT / Demurrage charges"), ("remarks", "REMARKS"))


def _seg(cleared: bool) -> list[dict]:
    head = [("sno", "SI No" if cleared else "Sl no "), ("ref", "Our Ref"), ("pre_alert", "Doc Recd Dt"),
            ("mbl", "MHAWB / MBL No"), ("hbl", "HAWB / HBL No")]
    if not cleared:
        head.append(("arrival_chennai", "Arrival date at Chennai"))
    head += [("arrival_blr", "Arrival date at BLR"), ("consignee", "Consignee"), ("be_no_date", "B E No & Dt"),
             ("duty_total", "Duty "), ("supplier", "Shipper / Supplier "), ("pkg_weight", "Pkg & Weight"),
             ("forwarder", "Forwarder"), ("docs_status", "Status / Reqd. Doc's"), ("delivery_place", "Delivery Location"),
             ("fcl_lcl", "FCL/ LCL"), ("status", "Status")]
    if cleared:
        return _cols(*head, ("ooc_date", "OOC date"), ("cleared_date", "Cleared  date"), ("penalty", "Fine / Penalty"),
                     ("repalletization", "Re-panataization charegs"))
    return _cols(*head, ("ooc_date", "OOC Date"), ("cleared_date", "Cleared date"), ("penalty", "Fine / Penalty / Interest"),
                 ("cleared_date_2", "Cleared Date"), ("remarks", "Remarks"))


_SEG_DUTY = _cols(("invoice_no", "Invoice No"), ("invoice_date", "Invoice Dt"), ("supplier", "Vendor"),
                  ("port_code", "Port Code"), ("be_no", "BOE NO"), ("be_date", "BOE DT"), ("ref", "IMP NO"),
                  ("duty_total", "Customs Duty Amount in INR"), ("buyer", "Buyer/procurement planner name/Department"))

# match_by: which of the ERP job list's names the customer text is looked for in (customer / importer / quotation)
FORMATS: dict[str, dict] = {
    "jusda": {"label": "JUSDA", "match_by": "customer", "customer": "JUSDA", "branches": ["MAA"], "sheets": JUSDA_SHEETS,
              "columns": JUSDA, "cleared_sheet": "CLEARED", "cleared_columns": []},
    "foxconn_technology": {"label": "Foxconn Technology", "match_by": "importer", "customer": "FOXCONN TECHNOLOGY",
                           "branches": ["MAA"], "sheets": [{"name": "LIVE"}], "columns": _FOXCONN,
                           "cleared_sheet": "CLEARED", "cleared_columns": _FOXCONN + _cols(("cleared_date", "CLEARED "))},
    "nokia": {"label": "Nokia", "match_by": "importer", "customer": "NOKIA", "branches": ["MAA"], "sheets": [{"name": "LIVE"}],
              "columns": _nokia(False), "cleared_sheet": "DUTY CAME BILLS", "cleared_columns": _nokia(True)},
    "expeditors": {"label": "Expeditors (EI)", "match_by": "customer", "customer": "EXPEDITORS", "branches": ["BLR"],
                   "sheets": [{"name": "Live"}], "columns": _EI, "cleared_sheet": "Cleared", "cleared_columns": []},
    # one sheet only: a cleared job stays on it
    "kuehne_nagel": {"label": "Kuehne + Nagel (KN)", "match_by": "customer", "customer": "KUEHNE", "branches": ["MAA"],
                     "sheets": [{"name": "Sea Import"}], "columns": _KN, "cleared_sheet": "", "cleared_columns": []},
    "husky": {"label": "Husky", "match_by": "importer", "customer": "HUSKY", "branches": ["MAA"],
              "sheets": [{"name": "Current Job"}], "columns": _HUSKY, "cleared_sheet": "Cleared Job", "cleared_columns": []},
    "seg": {"label": "SEG", "match_by": "importer", "customer": "SEG AUTOMOTIVE", "branches": ["BLR"],
            "sheets": [{"name": "Intransit Shpts"}, {"name": "Duty", "every_job": True, "columns": _SEG_DUTY}],
            "columns": _seg(False), "cleared_sheet": "Cleared Shpts", "cleared_columns": _seg(True)},
}


def start(fmt: str = "jusda") -> dict:
    """A new DSR's starting settings from one of the layouts: everything off."""
    import copy

    f = FORMATS[fmt]
    return copy.deepcopy({"format": fmt, "name": f["label"], "enabled": False, "run_time": "22:00", "match_by": f["match_by"],
                          "customer": f["customer"], "stream": "Sea Import", "branches": f["branches"], "jobs_from": None,
                          "cleared_from": None, "sheets": f["sheets"], "columns": f["columns"],
                          "cleared_sheet": f["cleared_sheet"], "cleared_columns": f["cleared_columns"],
                          "mail_mode": "off", "mailbox_id": "", "mail_to": "", "mail_cc": "", "send_time": "09:00",
                          "send_days": [0, 1, 2, 3, 4, 5], "mail_subject": "", "mail_body": "", "hold_after_hours": 24,
                          "mail_search": "off"})
