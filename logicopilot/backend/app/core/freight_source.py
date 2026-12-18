"""Which document's copy of the freight / miscellaneous charges the entry takes.

A carrier document - the air waybill on an air job, the bill of lading on a sea one - is
deliberately allowed to fill the Freight Certificate slot as well as its own. That is not a
classifier fault: a shipment that arrives with no freight certificate at all has nowhere else
to read its freight from, so the rated AWB / BL is the only source there is, and reading it
is better than leaving the charge blank.

What was missing is the other half of that rule. When a REAL freight certificate is on the
job as well, the carrier's copy must not win - and until now which one won was decided by
nothing at all. `entry_values_and_rows`' own ordering ends in `fv.id`, a random UUID, so two
copies of "Freight Amount" sitting in the same slot were settled by whichever UUID happened
to sort last.

Found live on MAA/AI/38542/26-27 (Air Import, Flextronics). Three files were in the Fright
Certificate slot:

    House Airway Bill      also in the Air Waybill slot   freight 750.52   misc 111.64
    Master Airway Bill     also in the Air Waybill slot   -                -
    Freight Release Note   the real certificate           freight 638.88   -

The certificate prints "Air Freight USD 638.88, EXW Charges -, TOTAL USD 638.88". The entry
took the carrier's 750.52, which is the carrier's own rate and not what the customer is
declaring.

**The rule, in the customer's own words: "if freight has what, put it; if no freight, put
the BL."** Decided per CHARGE, not per document - a certificate that states the freight but
is silent about other charges does not mean the other charges are nil, and the rated carrier
document is still the only place they are written.

The amounts here are often INR, and that is deliberate: Frt_Currency's own prompt says the
Freight Amount "is extracted to use that INR figure whenever it is shown", because these
certificates print each charge in its foreign currency AND in a "CHARGES IN INR" column.
That is what makes the old behaviour dangerous rather than merely untidy - on 11 live jobs
Frt_Currency already reads INR while the entry took the carrier's USD figure, so
MAA/AI/37674/26-27 declared 443.63 INR of freight against a real 45,405.53 INR. A hundredfold
UNDER-declaration, in customs' least forgiving direction.

A "real certificate" here means a file in a Freight slot that is NOT also in a carrier (BL)
slot on the same job. Files are matched on `original_name`: each job document keeps its own
copy on disk, so the paths differ even when the uploaded file is the same one.

Nothing is written. This only decides which already-extracted reading the entry reads, so it
applies to jobs already on the system and changes no stored value.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# The charges this rule governs. Matched loosely (case, spaces, underscores and punctuation
# all ignored) because the same charge is spelt differently per template - "Misc Charge
# Amount" on one, "Misc_Charge_Currency" on another.
CHARGE_LABELS = {
    "freight amount",
    "freight currency",
    "misc charge amount",
    "misc charge currency",
    "miscellaneous charge amount",
    "miscellaneous charge currency",
}

# A slot holding the carrier's own document. "BL" is the type both the air waybill and the
# bill of lading carry (template_documents.doc_type), on every mode.
CARRIER_DOC_TYPE = "BL"

# A slot that is meant to hold a freight certificate. Its doc_type is "Custom", so the name is
# what identifies it - spelt as each customer spells it, the same variants the classifier
# already accepts (see classifier_sea_import._key_from_name).
_FREIGHT_NAME = re.compile(r"\b(freight|fright|frieght|frt)\b", re.IGNORECASE)


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def is_charge_label(label: str | None) -> bool:
    return _norm(label) in CHARGE_LABELS


def _is_freight_slot(name: str | None, doc_type: str | None) -> bool:
    if (doc_type or "").strip().upper() == CARRIER_DOC_TYPE:
        return False
    return bool(_FREIGHT_NAME.search(name or ""))


def _is_zero(fv) -> bool:
    """A reading that is present but says nothing was charged."""
    raw = (fv.corrected_value or fv.extracted_value or "").strip()
    if not raw:
        return True
    try:
        return float(re.sub(r"[^0-9.\-]", "", raw) or "0") == 0.0
    except ValueError:
        return False


def carrier_charge_value_ids(db, job, job_fvs) -> set[str]:
    """Ids of the charge readings the entry must ignore on this job.

    Empty unless the job has BOTH a real freight certificate and a carrier document sitting in
    a freight slot - so a job with no certificate still reads the carrier's figures exactly as
    it does today, which is the whole point of letting the carrier into that slot.
    """
    from app.models.job import JobDocument
    from app.models.template_document import TemplateDocument

    docs = (
        db.query(JobDocument, TemplateDocument)
        .join(TemplateDocument, TemplateDocument.id == JobDocument.template_document_id)
        .filter(JobDocument.job_id == job.id)
        .all()
    )
    if not docs:
        return set()

    # The uploaded files that are the carrier's own document, by name: each slot keeps its own
    # copy on disk, so file_path never matches between two slots holding the same upload.
    carrier_names = {
        _norm(jd.original_name)
        for jd, td in docs
        if (td.doc_type or "").strip().upper() == CARRIER_DOC_TYPE and jd.original_name
    }

    genuine_docs: set[str] = set()      # a freight certificate that is only that
    carrier_copies: set[str] = set()    # the carrier's document wearing the freight slot
    for jd, td in docs:
        if not _is_freight_slot(td.name, td.doc_type):
            continue
        if _norm(jd.original_name) in carrier_names:
            carrier_copies.add(jd.id)
        else:
            genuine_docs.add(jd.id)

    if not genuine_docs or not carrier_copies:
        return set()

    # Per CHARGE. A label the certificate actually answered is taken from the certificate; one
    # it left blank still falls back to the carrier's copy, which is the whole point of letting
    # the carrier into this slot.
    answered: set[str] = {
        _norm(fv.label_name)
        for fv in job_fvs
        if fv.row_index is None
        and fv.job_document_id in genuine_docs
        and is_charge_label(fv.label_name)
        and (fv.corrected_value or fv.extracted_value or "").strip()
    }
    if not answered:
        return set()

    ignored = {
        fv.id
        for fv in job_fvs
        if fv.row_index is None
        and fv.job_document_id in carrier_copies
        and _norm(fv.label_name) in answered
    }

    # A figure beats a zero, between two genuine certificates. The freight slot collects more
    # than carrier-vs-certificate: on MAA/AI/38484/26-27 it held a forwarder's bill of supply
    # reading 109,024.87 AND a commercial invoice reading 0.00, and with the carrier's copy
    # gone the UUID coin-flip handed the entry the 0.00 - declaring no freight at all on a
    # shipment that plainly had some. A zero still wins when it is the only answer a genuine
    # certificate gave (BLR/AI/4338/26-27's misc charge really is nil).
    for label in answered:
        same = [fv for fv in job_fvs
                if fv.row_index is None and fv.job_document_id in genuine_docs
                and _norm(fv.label_name) == label and fv.id not in ignored]
        if len(same) < 2:
            continue
        if any(not _is_zero(fv) for fv in same):
            ignored |= {fv.id for fv in same if _is_zero(fv)}
    if ignored:
        logger.info(
            "job %s: %d carrier copy charge value(s) ignored - a real freight certificate on "
            "this job answered %s, so the air waybill / bill of lading's own figures are not "
            "read for those",
            getattr(job, "reference", job.id), len(ignored), ", ".join(sorted(answered)),
        )
    return ignored
