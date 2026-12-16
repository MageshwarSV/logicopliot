"""ERP importer suggested on the job screen, from what the documents say (asked 2026-12-01).

When a job's documents have been read and it goes to manual review, the three Importer-master
fields that are still empty are filled with the system's suggestion. The operator sees them
filled and changes any of them in the usual dropdowns:

  * ERP Consignee Name - the document's Consignee matched against the Importer master
    (auto_erp_match.match_name: company words normalised, "Pvt Ltd" = "Private Limited";
    the AI is asked only when several names are equally close). Nothing close: left empty.
  * ERP Importer Address / Branch Code - among that importer's own branches, the one whose ERP
    address is nearest to the document's Consignee Address (nearest_branch below: the words
    they share, and the same PIN code counts strongly). No AI. An importer with one branch gets
    it; several branches and no address that resembles the document's: left empty.
  * ERP Branch Address - that branch's address from the same table.

Written as the field's extracted value, never as a correction, so the screen still shows it was
not a person's choice. A field that holds a value, or that a person (or the GSTIN rule,
importer_gstin.py) emptied on purpose, is never touched. The fields come from the template's
importer master (erp_ui_fields.MASTER_FIELDS): a template without them is not affected.
"""
from __future__ import annotations
from app.core.party_master import owner_filter

import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Words every address (or the company's own name inside it) carries - they say nothing about
# which branch it is.
_NOISE = {
    "NO", "AND", "THE", "OF", "AT", "TO", "INDIA", "PVT", "PRIVATE", "LTD", "LIMITED", "CO",
    "COMPANY", "PLOT", "ROAD", "RD", "STREET", "ST", "FLOOR", "DOOR", "NUMBER", "NEAR",
}
_DOC_ADDRESS_LABELS = ("Consignee Address",)
_DOC_NAME_LABELS = ("Consignee", "consignee_full_name", "Document Importer Name", "consignee_name")
_COUNTRY_LABEL = "ERP Consignee Country"
MIN_SCORE = 0.08            # below this an address resembles the document's no more than chance


def _tokens(text: str | None, drop: set[str]) -> set[str]:
    # "0Z-8" (an O read as zero) and "OZ-8" are the same plot.
    s = re.sub(r"\b0([A-Z])", r"O\1", (text or "").upper())
    return {t for t in re.findall(r"[A-Z0-9]{2,}", s) if t not in drop}


def _pins(text: str | None) -> set[str]:
    """Indian PIN codes, also when written "602 105"."""
    s = re.sub(r"\b(\d{3})\s(\d{3})\b", r"\1\2", text or "")
    return set(re.findall(r"(?<!\d)\d{6}(?!\d)", s))


def address_score(doc_address: str | None, erp_address: str | None, company: str | None = None) -> float:
    """How alike two addresses are, 0..1.5: the share of words they have in common, plus 0.5
    when they carry the same PIN code."""
    drop = _NOISE | _tokens(company, set())
    a, b = _tokens(doc_address, drop), _tokens(erp_address, drop)
    if not a or not b:
        return 0.0
    score = len(a & b) / len(a | b)
    if _pins(doc_address) & _pins(erp_address):
        score += 0.5
    return score


def nearest_branch(addresses: dict[str, str], doc_address: str | None,
                   company: str | None = None) -> tuple[str | None, float]:
    """(branch, score) whose address is nearest to the document's; (None, best score) when none
    reaches MIN_SCORE. addresses: {branch: its ERP address}."""
    best, best_score = None, 0.0
    for branch, addr in addresses.items():
        s = address_score(doc_address, addr, company)
        if s > best_score:
            best, best_score = branch, s
    return (best, best_score) if best_score >= MIN_SCORE else (None, best_score)


def branch_addresses(db: Session, address_field_id: str, name: str, country: str | None) -> dict[str, str]:
    """{normalised branch: address} for one importer, from the ERP Branch Address table
    (match_value_1 = importer name, 2 = branch, 3 = country - master_data_importer.py)."""
    from app.core.reference_cache import normalize_key
    from app.models.custom_field_reference import CustomFieldReferenceValue as Ref

    q = db.query(Ref).filter(*owner_filter(db, address_field_id),
                             Ref.match_value_1 == normalize_key(name), Ref.is_active.is_(True))
    if (country or "").strip():
        q = q.filter(Ref.match_value_3 == normalize_key(country))
    return {r.match_value_2: r.resolved_value for r in q.all() if (r.resolved_value or "").strip()}


def suggest_importer(db: Session, job) -> list[str]:
    """Fill the empty importer fields of a job (see the module docstring). Returns
    "Label = value (how)" for each one filled. Flushes, does not commit."""
    from app.api.v1.jobs import _reference_options_payload
    from app.core.auto_erp_match import is_junk, match_name
    from app.core.erp_ui_fields import master_of
    from app.core.importer_gstin import gstin_rule
    from app.core.reference_cache import normalize_key
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    if job is None or job.status == "completed":
        return []
    grp = db.get(TemplateGroup, job.group_id)
    fields: dict[str, CustomField] = {}
    for cf in db.query(CustomField).filter(CustomField.group_id == job.group_id).all():
        m = master_of(cf.label_name) or {}
        if m.get("source") == "importer_master" and not getattr(cf, "per_row", False):
            fields.setdefault(m["level"], cf)
    if "name" not in fields:
        return []

    current: dict[str, JobFieldValue] = {
        fv.label_name: fv for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()}

    def text(labels) -> str:
        for label in labels:
            fv = current.get(label)
            v = (fv.corrected_value if fv is not None and fv.corrected_value is not None
                 else fv.extracted_value if fv is not None else None)
            if (v or "").strip():
                return v.strip()
        return ""

    def is_open(cf) -> bool:
        """Empty and nobody emptied it on purpose. A junk reading (".") counts as empty."""
        fv = current.get(cf.label_name)
        if fv is None:
            return True
        if fv.corrected_value is not None:
            return False
        return not re.search(r"[A-Za-z0-9]", fv.extracted_value or "")

    def put(cf, value: str, how: str) -> None:
        fv = current.get(cf.label_name)
        if fv is None:
            fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                               label_name=cf.label_name, extracted_value=value)
            db.add(fv)
            current[cf.label_name] = fv
        else:
            fv.extracted_value = value
        filled.append(f"{cf.label_name} = {value} ({how})")

    filled: list[str] = []
    country = text((_COUNTRY_LABEL,))
    doc_address = text(_DOC_ADDRESS_LABELS)

    name_cf = fields["name"]
    name = text((name_cf.label_name,))
    learned_branch_value = ""
    if not name and is_open(name_cf):
        doc_name = text(_DOC_NAME_LABELS)
        if doc_name:
            opts = _reference_options_payload(db, name_cf.id, country=country or None,
                                              gstin=gstin_rule(db, grp, name_cf) if grp else None)["options"]
            # History first (app/core/party_learning.py): what the ERP finally held for documents
            # naming this party - only when clear and still in the master list.
            from app.core import party_learning

            lp = party_learning.learned_party(db, job.tenant_id, doc_name)
            hit = party_learning.in_options(lp[0], opts) if lp else None
            if hit:
                put(name_cf, hit, f'learned from {lp[2]} job(s) for "{doc_name}"')
                name, learned_branch_value = hit, lp[1]
            else:
                value, how = match_name(doc_name, opts, country or None, job.tenant_id)
                if value:
                    put(name_cf, value, f'{how} for "{doc_name}"')
                    name = value
    if not name:
        db.flush()
        return filled

    branch_cf, addr_cf = fields.get("branch"), fields.get("address")
    branch = text((branch_cf.label_name,)) if branch_cf is not None else ""
    addresses = branch_addresses(db, addr_cf.id, name, country) if addr_cf is not None else {}
    if branch_cf is not None and not branch and is_open(branch_cf):
        opts = _reference_options_payload(db, branch_cf.id, key=name, country=country or None,
                                          gstin=gstin_rule(db, grp, branch_cf) if grp else None)["options"]
        branches = list(dict.fromkeys(str(o["value"]).strip() for o in opts
                                      if o.get("value") and not is_junk(str(o["value"]))))
        from app.core import party_learning

        lb = party_learning.learned_branch(db, job.tenant_id, name)
        learned = (party_learning.in_options(learned_branch_value, branches) if learned_branch_value else None) \
            or (party_learning.in_options(lb[0], branches) if lb else None)
        if len(branches) == 1:
            branch, how = branches[0], "only branch"
        elif learned:
            branch, how = learned, "learned: the branch this importer went into the ERP with"
        else:
            by_key = {normalize_key(b): b for b in branches}
            pick, score = nearest_branch({k: a for k, a in addresses.items() if k in by_key},
                                         doc_address, name)
            branch = by_key[pick] if pick else ""
            how = f"address nearest to the document's Consignee Address ({score:.2f})"
        if branch:
            put(branch_cf, branch, how)
    if addr_cf is not None and branch and is_open(addr_cf):
        addr = addresses.get(normalize_key(branch))
        if addr:
            put(addr_cf, addr.strip(), f"address of branch {branch}")
    db.flush()
    return filled


def suggest_quotation(db: Session, job) -> list[str]:
    """Fill the empty ERP Quotation Name / Branch / Address of a job from history only
    (app/core/party_learning.py QUOTATION, 2026-12-06): the quotation people clearly chose for
    documents naming this forwarder ("Quotation Name"), and only when it is still in the
    template's quotation master. No guess when history is unclear - the person picks. Written as
    the extracted value (never a correction). Flushes, does not commit."""
    from app.api.v1.jobs import _quotation_master_names, _quotation_name_key, _reference_options_payload
    from app.api.v1.master_data_quotation import _matching
    from app.core import party_learning
    from app.core.erp_ui_fields import master_of
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    if job is None or job.status == "completed":
        return []
    fields: dict[str, CustomField] = {}
    for cf in db.query(CustomField).filter(CustomField.group_id == job.group_id).all():
        m = master_of(cf.label_name) or {}
        if m.get("source") == "quotation_master" and not getattr(cf, "per_row", False):
            fields.setdefault(m["level"], cf)
    if "name" not in fields:
        return []
    current: dict[str, JobFieldValue] = {
        fv.label_name: fv for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()}

    def text(label) -> str:
        fv = current.get(label)
        v = fv.corrected_value if fv is not None and fv.corrected_value is not None else (fv.extracted_value if fv else None)
        return (v or "").strip()

    def is_open(cf) -> bool:
        fv = current.get(cf.label_name)
        if fv is None:
            return True
        return fv.corrected_value is None and not re.search(r"[A-Za-z0-9]", fv.extracted_value or "")

    filled: list[str] = []

    def put(cf, value: str, how: str) -> None:
        fv = current.get(cf.label_name)
        if fv is None:
            fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                               label_name=cf.label_name, extracted_value=value)
            db.add(fv)
            current[cf.label_name] = fv
        else:
            fv.extracted_value = value
        filled.append(f"{cf.label_name} = {value} ({how})")

    spec = party_learning.QUOTATION
    name_cf = fields["name"]
    name = text(name_cf.label_name)
    pair_branch = ""
    if not name and is_open(name_cf):
        doc = next((text(lab) for lab in spec.doc_labels if text(lab)), "")
        lp = party_learning.learned_party(db, job.tenant_id, doc, spec) if doc else None
        if lp:
            opts = _reference_options_payload(db, name_cf.id)["options"]
            names = _quotation_master_names(db, job.group_id)
            if names is not None:
                opts = [o for o in opts if _quotation_name_key(o.get("value")) in names]
            hit = party_learning.in_options(lp[0], opts)
            if hit:
                put(name_cf, hit, f'learned from {lp[2]} job(s) for "{doc}"')
                name, pair_branch = hit, lp[1]
    if not name:
        db.flush()
        return filled
    branch_cf, addr_cf = fields.get("branch"), fields.get("address")
    branch = text(branch_cf.label_name) if branch_cf is not None else ""
    if branch_cf is not None and not branch and is_open(branch_cf):
        opts = _reference_options_payload(db, branch_cf.id, key=name)["options"]
        lb = party_learning.learned_branch(db, job.tenant_id, name, spec)
        hit = (party_learning.in_options(pair_branch, opts) if pair_branch else None) \
            or (party_learning.in_options(lb[0], opts) if lb else None)
        if hit:
            branch = hit
            put(branch_cf, hit, "learned: the quotation branch people chose for this quotation")
    if addr_cf is not None and branch and is_open(addr_cf):
        rows = [r for r in _matching(db, addr_cf.id, name, branch) if r.is_active and (r.resolved_value or "").strip()]
        if len(rows) == 1:
            put(addr_cf, rows[0].resolved_value.strip(), f"address of quotation branch {branch}")
    db.flush()
    return filled


def safe_suggest_importer(db: Session, job) -> None:
    """suggest_importer (and suggest_quotation) that can never break the caller (the end of extraction)."""
    try:
        filled = suggest_importer(db, job)
        try:
            with db.begin_nested():
                filled += suggest_quotation(db, job)
        except Exception:  # noqa: BLE001
            logger.exception("job %s: quotation suggestion failed", getattr(job, "reference", job.id))
        db.commit()
        if filled:
            logger.info("job %s: importer suggested - %s", job.reference, "; ".join(filled))
    except Exception:  # noqa: BLE001
        logger.exception("job %s: importer suggestion failed", getattr(job, "reference", job.id))
        db.rollback()
