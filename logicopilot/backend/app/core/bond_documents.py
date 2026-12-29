"""Everything one job's BOND DOCUMENT PACK needs, gathered in one place.

A warehoused import is moved to the importer's own private bonded warehouse on a pack of three
forms, printed and submitted together:

  1. NOTE FOR ORDER (आदेश हेतु टिप्पणी) - the broker's covering note, 16 numbered fields.
  2. FORM, Part A and Part B - the transfer form of the Warehoused Goods (Removal)
     Regulations, landscape, 14 columns.
  3. SPACE CERTIFICATE - on the IMPORTER's letterhead, certifying there is room for the goods.

Three kinds of value meet on those forms, and keeping them apart is the whole design:

  * what never changes for a customer's warehouse - the general bond and its date, the
    warehouse code, licence, address and IEC, the transit insurance policy. BondProfile, set
    once in Tenant Admin, keyed on the customer AND the warehouse because one customer has
    several (Foxconn files against Sriperumbudur and against Devanahalli, on different bonds).
  * what the job already knows - packages, gross weight, the HBL/AWB, the invoice and its
    date, the invoice value, the goods, the broker's job number.
  * what exists nowhere in Cargora - the warehouse Bill of Entry number and date, the
    ASSESSABLE value and the DUTY. Those come off the assessment after filing; `erp_captured`
    brings back only the ERP's own job number. The operator types them once on the Bond
    Documents screen and they are kept on the job (Job.bond_state).

Nothing here guesses. A value that is not known comes back empty, and the form prints an empty
box - which is what the paper pack does today anyway.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.returnable_defaults import (
    _CONSIGNEE_LABELS, consignee_match_key, job_consignee)
from app.models.bond_profile import BondProfile
from app.models.job import Job, JobFieldValue

logger = logging.getLogger(__name__)

#: Where each form value is read from, best source first. A label can sit on several documents
#: (the HBL number is on the bill of lading AND copied onto the invoice); the first one that
#: actually has a value wins, and a blank copy never beats a filled one.
JOB_FIELDS: dict[str, tuple[str, ...]] = {
    "hbl_no": ("HBL No",),
    "invoice_no": ("Invoice No",),
    "invoice_date": ("Invoice Date",),
    "packages": ("package_count",),
    "gross_weight": ("Gross Wt",),
    "gross_weight_unit": ("Gross Wt Unit", "Gross Weight Unit"),
    "invoice_value": ("Product Value",),
    "supplier": ("Supplier Name", "shipper"),
    "mode": ("mode_of_transport",),
    "vessel": ("vessel_name",),
    "voyage": ("voyage_number",),
}

#: Everything the operator writes on the pack themselves, kept on the job so a reprint gives
#: the same paper. Three kinds sit here together on purpose:
#:
#:   * the assessment's own - be_no/be_date/assessable_value/duty_amount - which exist nowhere
#:     in Cargora until the bill of entry has been assessed;
#:   * the answers to the Note for Order's questions 9-15. They are NOT constants: the five
#:     real packs answer question 9 "YES" on Flextronics and leave it BLANK on Foxconn and
#:     Yuzhan, and question 13 reads "N.A" on one and "N.Ap" on another. Printing a fixed
#:     "N.A" would put an answer on a customs form that the importer never gave;
#:   * the parts of the FORM that are filled in at the warehouse as the lorry leaves - time of
#:     removal, the vehicle, the container, the one-time-lock.
#:
#: Every one of them is an editable box ON the printed form, so it can be typed before
#: printing or left blank to be written in by hand.
#:
#: be_no, be_date, gross_weight, assessable_value (box 6, the BE's TOT.ASS VAL) and duty_amount
#: (box 7, the BE's TOT. AMOUNT) are also filled by ICEGATE's first copy of the BE when its
#: mailbox reads first copies (app/core/boe_first_copy.py, 29 Dec 2026). gross_weight is the
#: BE's own; empty, the forms print the job's Gross Wt as before.
TYPED_FIELDS = (
    "be_no", "be_date", "gross_weight", "assessable_value", "duty_amount",
    "description_of_goods", "marks_and_numbers", "warehouse_code", "tb_no", "t_no",
    "space_cert_ref", "space_cert_date", "letter_date",
    "q9_same_importer", "q10_other_importer", "q11_bond_sale_file", "q12_bond_sale_date",
    "q13_eou_dta", "q15_bank_guarantee",
    "form_export_station", "form_removal_at", "form_transport", "form_container_no",
    "form_lock_no", "form_tb_date",
    "space_available", "inbond_from",
)


def _single_values(db: Session, job_id: str) -> dict[str, str]:
    """Every job-level (not per-line) field of a job, label -> value, blanks not overwriting."""
    out: dict[str, str] = {}
    rows = (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job_id, JobFieldValue.row_index.is_(None))
            .all())
    for fv in rows:
        value = (fv.corrected_value or fv.extracted_value or "").strip()
        if value and not out.get(fv.label_name):
            out[fv.label_name] = value
        out.setdefault(fv.label_name, "")
    return out


def _first_line_description(db: Session, job_id: str) -> str:
    """The goods, as the forms name them - one short phrase, not the whole line-item table.

    The paper pack prints "CONNECTOR", "MFG MOBILE UNIT", "CHAMBER": a summary a person wrote.
    The nearest thing the job holds is its first line's description, offered as a starting
    point the operator can replace - which is why description_of_goods is a TYPED field too.
    """
    row = (db.query(JobFieldValue)
           .filter(JobFieldValue.job_id == job_id,
                   JobFieldValue.row_index == 1,
                   JobFieldValue.label_name == "product_description")
           .first())
    return (row.corrected_value or row.extracted_value or "").strip() if row else ""


def pick_value(values: dict[str, str], labels: tuple[str, ...]) -> str:
    """The first of these labels the job actually has a value for.

    A label sits on several documents at once - the HBL number is on the bill of lading and
    copied onto the invoice and the packing list - and some of those copies come back blank.
    A blank copy must never win over a filled one, or the form prints an empty box while the
    value is sitting one document away.
    """
    return next((values.get(label, "") for label in labels if (values.get(label) or "").strip()), "")


def choose_profile(profiles: list, wanted_code: str):
    """Which of this customer's warehouses this job is for.

    The one the operator picked, if they picked one. Otherwise the only one - and if the
    customer has several and nobody has chosen, NONE: printing Sriperumbudur's bond number on
    a Devanahalli declaration because it happened to be first is exactly the mistake this
    whole keying exists to prevent.
    """
    wanted = (wanted_code or "").strip()
    if wanted:
        return next((p for p in profiles if p.warehouse_code == wanted), None)
    return profiles[0] if len(profiles) == 1 else None


def profiles_for(db: Session, tenant_id: str, consignee: str) -> list[BondProfile]:
    """This customer's bonded warehouses. Several is normal, and the reason for the screen."""
    key = consignee_match_key(consignee)
    if not key:
        return []
    return [p for p in db.query(BondProfile)
            .filter(BondProfile.tenant_id == tenant_id, BondProfile.is_active.is_(True))
            .order_by(BondProfile.branch_label, BondProfile.warehouse_code).all()
            if consignee_match_key(p.consignee_key) == key]


def consignee_from_values(field_values: list) -> str:
    """The job's customer, out of job field values the caller has ALREADY loaded.

    Same preference as job_consignee - the ERP's own party name first, the document's second -
    but it costs no query, which matters because the job screen asks this on every open.
    """
    best: dict[str, str] = {}
    for fv in field_values:
        if getattr(fv, "row_index", None) is not None:
            continue
        value = (fv.corrected_value or fv.extracted_value or "").strip()
        if value and fv.label_name in _CONSIGNEE_LABELS and not best.get(fv.label_name):
            best[fv.label_name] = value
    for label in _CONSIGNEE_LABELS:
        if best.get(label):
            return best[label]
    return ""


def is_enabled(db: Session, tenant_id: str) -> bool:
    """Whether this tenant has the Bond documents pack switched on at all.

    Off until a Tenant Admin turns it on, like the other tenant switches beside it.
    """
    from app.models.tenant import Tenant

    return bool(db.query(Tenant.bond_documents_enabled)
                .filter(Tenant.id == tenant_id).scalar())


def has_profile(db: Session, tenant_id: str, consignee: str) -> bool:
    """Whether to offer the Bond documents button on this job.

    Two gates, and both matter. The feature has to be ON for the tenant, and THIS customer has
    to have a bonded warehouse: a warehoused import moving to the importer's own warehouse is
    a small minority of jobs, so on every other customer the button would open a pack with no
    bond number, no warehouse code and no licence.
    """
    return is_enabled(db, tenant_id) and bool(profiles_for(db, tenant_id, consignee))


def _profile_json(p: BondProfile | None) -> dict[str, Any]:
    if p is None:
        return {}
    return {
        "id": p.id, "consignee_key": p.consignee_key, "branch_label": p.branch_label,
        "warehouse_code": p.warehouse_code, "importer_name": p.importer_name,
        "warehouse_address": p.warehouse_address, "licence_no": p.licence_no,
        "licence_date": p.licence_date, "iec_no": p.iec_no,
        "permission_text": p.permission_text, "bond_no": p.bond_no,
        "bond_date": p.bond_date, "bond_section": p.bond_section,
        "request_section": p.request_section, "transfer_section": p.transfer_section, "bond_year": p.bond_year,
        "cfs_name": p.cfs_name, "insurance_policy": p.insurance_policy,
        "insurance_valid_to": p.insurance_valid_to, "space_cert_style": p.space_cert_style,
        "space_cert_to": p.space_cert_to, "letterhead_footer": p.letterhead_footer,
        "letterhead_at_top": p.letterhead_at_top,
        "cha_name": p.cha_name,
    }


def pack_for_job(db: Session, job: Job) -> dict[str, Any]:
    """Everything the three forms need for ONE job.

    Returns the profile chosen for this job (or the only one, or none), the other profiles the
    screen can offer, the values read from the job, and whatever the operator has already
    typed. The page does the laying out; this decides WHAT goes on it.
    """
    state: dict[str, Any] = dict((job.bond_state or {}).get("state") or {})
    consignee = job_consignee(db, job.id)
    available = profiles_for(db, job.tenant_id, consignee)

    chosen = choose_profile(available, state.get("warehouse_code") or "")

    values = _single_values(db, job.id)
    job_data = {key: pick_value(values, labels) for key, labels in JOB_FIELDS.items()}

    typed = {k: str(state.get(k) or "") for k in TYPED_FIELDS}
    if not typed["description_of_goods"]:
        typed["description_of_goods"] = _first_line_description(db, job.id)
    if not typed["warehouse_code"] and chosen is not None:
        typed["warehouse_code"] = chosen.warehouse_code

    return {
        "job": {
            "id": job.id, "reference": job.reference,
            "consignee": consignee,
            **job_data,
        },
        "profile": _profile_json(chosen),
        "warehouses": [{"warehouse_code": p.warehouse_code,
                        "branch_label": p.branch_label or p.warehouse_code,
                        "importer_name": p.importer_name} for p in available],
        "typed": typed,
        "saved_at": (job.bond_state or {}).get("saved_at"),
        "saved_by": (job.bond_state or {}).get("saved_by"),
    }
