"""Auto ERP Submission - a job goes to the ERP the moment extraction finishes, with no review in
Cargora. The customer's own team corrects anything in the ERP afterwards (asked for by 4S
Logistics, Sea Import Bangalore).

Who switches it on:
  * SaaS Admin: Tenant.auto_erp_allowed - off means the tenant cannot use it at all.
  * Tenant Admin (or SaaS Admin): Tenant.auto_erp_rules, per template, optionally only for
    some branches (the value of the ERP script's branch field, as the branch logins use it).
Everything defaults OFF: a tenant or template nobody configured keeps the manual review flow.

What the run is: exactly the submission GK1's Final Submit runs when GK2 is off for the mode
(jobs._kick_off_real_erp_submission - the same queue, branch logins, failure banner and retry).
Agreed rules for the auto path (2026-11-25):
  * cross-document rule failures do not stop it - it is submitted anyway;
  * a required operator-pick field still empty gets a value: the importer name matched from
    the Document Importer Name, a branch chosen by the job's branch or the consignee address,
    else the first option (never a junk row) - see fill_operator_defaults and
    app/core/auto_erp_match.py; the customer changes it in the ERP if it is wrong; a field with
    nothing to choose from stays blank and the job still goes;
  * BUSINESS RULE: with Auto ERP Submission on, nothing in Cargora blocks the job - no review,
    no validation, no approval. Wrong or incomplete values go as they are and 4S corrects them
    in the ERP. The billing customer (ERP Quotation Name) and the importer are matched from the
    documents, else the first option;
  * EXCEPT a missing MANDATORY document (changed 2026-12-01, JOB-060872): the job waits under
    Missing Documents instead of going without it - sent with no invoice, the ERP refuses the
    entry anyway ("INVOICES Invoice_No ... This field is mandatory"). Once the document is added
    and read, the extraction's end calls this again and the job goes by itself;
  * the only things it will not do: send a job flagged as a possible duplicate (that would be a
    second ERP entry), send the same job twice, send while a mandatory document is missing, or
    send when the template has no ready ERP script / no Excel entry (nothing could reach the
    ERP - noted in Job.auto_erp_note);
  * Verified stays a manual step, as for every other submitted job.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_LEVEL_ORDER = {"name": 0, "branch": 1, "address": 2}


# --------------------------------------------------------------------------------------- config

def rule_for(tenant, group_id: str | None) -> dict | None:
    """This template's rule when Auto ERP Submission is allowed AND switched on for it."""
    if tenant is None or not getattr(tenant, "auto_erp_allowed", False) or not group_id:
        return None
    rule = (tenant.auto_erp_rules or {}).get(group_id)
    if not isinstance(rule, dict) or not rule.get("enabled"):
        return None
    return rule


def clean_branches(branches) -> list[str]:
    out: list[str] = []
    for b in branches or []:
        b = str(b or "").strip()
        if b and b.casefold() not in {x.casefold() for x in out}:
            out.append(b)
    return out


def branch_matches(rule: dict, branch: str | None) -> bool:
    """No branches listed = every branch. Otherwise the job's branch must be one of them."""
    wanted = clean_branches(rule.get("branches"))
    if not wanted:
        return True
    return (branch or "").strip().casefold() in {b.casefold() for b in wanted}


def ready_script(db: Session, job):
    """The script this job would be sent through - app.core.erp_script_pick picks it."""
    from app.core.erp_script_pick import script_for

    return script_for(db, job)


# ----------------------------------------------------------------------- operator-pick defaults

def _first_option(cf) -> str | None:
    for o in cf.fixed_options or []:
        v = o.get("value") or o.get("label") if isinstance(o, dict) else o
        v = str(v or "").strip()
        # "H:H - Home" is code:label - the job saves and the ERP reads the code (see
        # parseFixedOption in JobRunPage.tsx).
        if ":" in v:
            v = v.split(":", 1)[0].strip()
        if v:
            return v
    return None


_DOC_NAME_LABELS = ("Consignee", "consignee_full_name", "Document Importer Name", "consignee_name")
_DOC_ADDRESS_LABELS = ("Consignee Address",)
_EXPORTER_ADDRESS_LABELS = ("EXPORTER ADDRESS",)
_COUNTRY_LABELS = ("ERP Consignee Country",)
_DOC_QUOTATION_LABELS = ("Quotation Name", "Document Quotation Name")


def _nearest_importer_branch(db: Session, group_id, name: str, country: str, opts: list,
                             doc_address: str) -> tuple[str | None, str]:
    from app.core.erp_ui_fields import master_of
    from app.core.importer_suggest import branch_addresses, nearest_branch
    from app.core.reference_cache import normalize_key
    from app.models.custom_field import CustomField

    if not doc_address:
        return None, ""
    addr_cf = next((c for c in db.query(CustomField).filter(CustomField.group_id == group_id).all()
                    if (master_of(c.label_name) or {}).get("source") == "importer_master"
                    and (master_of(c.label_name) or {}).get("level") == "address"), None)
    if addr_cf is None:
        return None, ""
    by_key = {normalize_key(str(o["value"])): str(o["value"]).strip() for o in opts if o.get("value")}
    addresses = {k: a for k, a in branch_addresses(db, addr_cf.id, name, country).items() if k in by_key}
    pick, score = nearest_branch(addresses, doc_address, name)
    if not pick:
        return None, ""
    return by_key[pick], f"address nearest to the consignee address ({score:.2f})"


def _paper_importer_branch(db: Session, group_id, name: str, country: str, opts: list, doc_address: str,
                           gstin_texts: list[str]) -> tuple[str | None, str]:
    """(branch, how) when the papers themselves clearly name ONE of the importer's branches: a
    GSTIN printed on them that only that branch carries, else the importer address on them clearly
    matching that branch's ERP address and well ahead of the next (importer_suggest.evidence_branch,
    the same test the job screen's suggestion uses). (None, why not) otherwise.

    Asked before history (28 Dec 2026): 42 Air Import bills (10-25 Dec) went into the ERP under
    the branch the importer's history said while their own papers named another - Vestas 9 for
    the Nellikuppam plant (branch 4), Nokia ORAGADAM for Navalur (53), Juniper BRANCH 5 for Hoskote
    (BRANCH 1), SFO Bangalore for Kakkanad (KERALA), Flowserve WHITEFIELD for Coimbatore."""
    from app.core.erp_ui_fields import master_of
    from app.core.importer_suggest import (branch_addresses, branch_gstins, evidence_branch, gstins_in,
                                           split_addresses)
    from app.core.reference_cache import normalize_key
    from app.models.custom_field import CustomField

    doc_addresses = split_addresses(doc_address)
    doc_gstins = gstins_in(gstin_texts)
    if not doc_addresses and not doc_gstins:
        return None, "no importer address or GSTIN on the papers"
    addr_cf = next((c for c in db.query(CustomField).filter(CustomField.group_id == group_id).all()
                    if (master_of(c.label_name) or {}).get("source") == "importer_master"
                    and (master_of(c.label_name) or {}).get("level") == "address"), None)
    if addr_cf is None:
        return None, "no ERP branch address table on this template"
    by_key = {normalize_key(str(o["value"])): str(o["value"]).strip() for o in opts if o.get("value")}
    addresses = {k: a for k, a in branch_addresses(db, addr_cf.id, name, country).items() if k in by_key}
    gstin_of = {k: g for k, g in branch_gstins(db, addr_cf.id, name, country).items() if k in by_key}
    pick, how = evidence_branch(addresses, gstin_of, doc_addresses, doc_gstins, name)
    return (by_key[pick], how) if pick else (None, how)


def _exporter_branch(db: Session, job, name_label: str, branch_label: str, name: str, country: str, opts: list,
                     doc_address: str) -> tuple[str | None, str]:
    """(branch, how) of an export's exporter when history does not settle it, instead of the first branch of the
    list (30 Dec 2026, JOB-83AAB4: Brakes India's Pulivalam warehouse was sent as branch "1", Sholinghur, and the
    ERP did not save the job; 52 exports of December got the first branch).

    1. The branch people chose for this exporter on earlier jobs that print the same address: in date order on the
       exports of the last 90 days, the one 4S typed on 97 of 100.
    2. Else the branch whose ERP address the printed one clearly matches (_paper_importer_branch): 129 of 141.
    History stays first: exporters with two branches at one address (Shanthi Gears) are told apart only by it."""
    from collections import Counter
    from datetime import datetime, timedelta, timezone

    from app.core import party_learning
    from app.core.importer_suggest import same_address
    from app.models.job import Job, JobFieldValue

    if not doc_address:
        return None, ""
    since = datetime.now(timezone.utc) - timedelta(days=party_learning.LOOKBACK_DAYS)
    printed = (db.query(JobFieldValue).join(Job, Job.id == JobFieldValue.job_id)
               .filter(Job.tenant_id == job.tenant_id, Job.id != job.id, Job.created_at >= since,
                       JobFieldValue.row_index.is_(None), JobFieldValue.label_name.in_(_EXPORTER_ADDRESS_LABELS))
               .order_by(Job.created_at.desc()).all())
    ids = list(dict.fromkeys(fv.job_id for fv in printed if same_address(doc_address, fv.value)))   # newest first
    names, typed = {}, {}
    for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id.in_(ids or [""]), JobFieldValue.row_index.is_(None),
                                             JobFieldValue.label_name.in_((name_label, branch_label))).all():
        if fv.label_name == name_label:
            names[fv.job_id] = " ".join((fv.value or "").split()).upper()
        elif (fv.corrected_value or "").strip():
            typed[fv.job_id] = fv.corrected_value.strip()
    chosen = [typed[i] for i in ids if i in typed and names.get(i) == " ".join(name.split()).upper()]
    if chosen:
        top, n = Counter(chosen[:5]).most_common(1)[0]
        hit = party_learning.in_options(top, opts) if n / len(chosen[:5]) >= 0.6 else None
        if hit:
            return hit, f"chosen on {n} earlier job(s) with this exporter address"
    pick, how = _paper_importer_branch(db, job.group_id, name, country, opts, doc_address, [])
    return (pick, f"the papers: {how}") if pick else (None, "")


def _mail_subject(db: Session, job) -> str:
    """The subject of the mail the job was made from ("" when it came another way)."""
    from app.core.invoice_split import mail_job_id
    from app.models.email_seen import EmailSeen

    row = db.query(EmailSeen.subject).filter(EmailSeen.job_id == mail_job_id(job)).first()
    return (row[0] or "") if row else ""


def _has_branch(db: Session, grp, branch_cf, name: str, country: str) -> bool:
    """The importer name has a branch the ERP can take (for India: one with a GSTIN in the dump). A name without
    one is refused by the ERP with branch "NA" (19 Dec 2026: the US "ADVANCED STERILIZATION PRODUCTS" for an
    Indian consignee). No branch field on the template = nothing to check."""
    from app.api.v1.jobs import _reference_options_payload
    from app.core.auto_erp_match import is_junk
    from app.core.importer_gstin import gstin_rule

    if branch_cf is None:
        return True
    gst = gstin_rule(db, grp, branch_cf) if grp is not None else None
    b = _reference_options_payload(db, branch_cf.id, key=name, country=country, gstin=gst)["options"]
    return any(o.get("value") and not is_junk(str(o["value"])) for o in b)


def _nearest_importer(db: Session, grp, branch_cf, opts: list, country: str,
                      targets: list[str]) -> tuple[str | None, str]:
    """No sure match: the nearest importer name of the importer's country that HAS a branch in the master - the
    ERP refuses a name it cannot give a branch to (19 Dec 2026: 9 jobs refused with branch "NA"). 4S corrects a
    wrong pick in the ERP; the job note says to check it."""
    from app.core.auto_erp_match import nearest_names

    for value, score, src in nearest_names(targets, opts, country)[:15]:
        if _has_branch(db, grp, branch_cf, value, country):
            return value, f'nearest name to "{src}" ({score:.2f}) - not sure, check it in the ERP'
    return None, ""


def fill_operator_defaults(db: Session, job, branch: str | None = None,
                           items: list | None = None, unsure: list | None = None) -> list[str]:
    """Give every required operator-pick field that is still empty (or holds only a junk value
    like ".") a value, the way an operator would pick it (app/core/auto_erp_match.py):
      * Importer name: the Document Importer Name matched against the Importer master;
      * a master's branch: among the picked name's own branches - the one naming the job's
        branch, else the AI from the consignee address, else the first;
      * anything else: the first option its list or fixed choices offer.
    The IMPORTER's branch on an import template (28 Dec 2026): what the papers clearly say comes
    first (_paper_importer_branch), then history, the nearest address, the job's branch and the
    AI as before - and when none of them can tell, it is NOT guessed: the field is left empty and
    (label, why) is added to `unsure`, so maybe_auto_submit holds the job as Failed for the
    operator instead of sending the first branch of the list (Flextronics went in under its
    Bangalore branch "12" on four Chennai jobs, 18-23 Dec).
    The EXPORTER's branch on an export template (30 Dec 2026): history first, then the exporter address the
    papers print (_exporter_branch), then as before - the first branch at last; an export is not held for it.
    Written as the field's extracted value, never as a correction, so the screen still shows it
    was not a person's choice. Returns "Label = value (how)" for each one filled."""
    from app.api.v1.jobs import (ERP_ENTRY_LABEL, _quotation_master_names, _quotation_name_key,
                                 _reference_options_payload)
    from app.core.auto_erp_match import QUOTATION_QUESTION, is_junk, match_name, pick_branch
    from app.core.erp_ui_fields import master_of
    from app.core.importer_gstin import gstin_rule
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue
    from app.models.template_group import TemplateGroup

    grp = db.get(TemplateGroup, job.group_id)
    fields = db.query(CustomField).filter(
        CustomField.group_id == job.group_id,
        CustomField.ask_operator.is_(True),
        CustomField.ask_operator_required.is_(True),
    ).all()
    fields = [c for c in fields if not getattr(c, "per_row", False) and getattr(c, "kind", "") != "lookup"]
    # A master's name before its branch: the branch is picked among that name's own branches.
    fields.sort(key=lambda c: _LEVEL_ORDER.get((master_of(c.label_name) or {}).get("level"), 3))

    current: dict[str, JobFieldValue] = {
        fv.label_name: fv for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None)).all()}

    def val(labels) -> str:
        for label in labels:
            fv = current.get(label)
            if fv is not None and (fv.value or "").strip():
                return fv.value.strip()
        return ""

    def vals(labels) -> list[str]:
        """Every different value these labels hold, in label order."""
        out: list[str] = []
        for label in labels:
            fv = current.get(label)
            v = (fv.value or "").strip() if fv is not None else ""
            if v and v.upper() not in {x.upper() for x in out}:
                out.append(v)
        return out

    country = val(_COUNTRY_LABELS)
    # The template's own mode (jobs._is_export_template): on an export template the master is the
    # exporter: its branch comes from history or the exporter address (_exporter_branch).
    export = "export" in ((getattr(grp, "mode", None) or "").lower())
    # Where a GSTIN of the importer may be printed: the document's importer address and any field
    # named for a GSTIN. Only a GSTIN that belongs to one of the importer's branches counts.
    gstin_texts = [val(_DOC_ADDRESS_LABELS)] + [
        fv.value for label, fv in current.items() if "gst" in (label or "").lower() and (fv.value or "").strip()]
    filled: list[str] = []
    quotation_branch = ""       # the branch of a learned quotation (used for the quotation branch)
    touched: list = []          # (label, value, how, fv) - the checklist items (auto_erp_items.py)
    for cf in fields:
        fv = current.get(cf.label_name)
        if fv is not None and (fv.value or "").strip():
            # A person's choice, or a real reading, stays. Only a junk reading is replaced.
            # Only a reading with no letter or digit at all (".", "-") counts as junk here: a
            # one-letter code like "H" or "P" is a real value.
            if fv.corrected_value is not None or re.search(r"[A-Za-z0-9]", fv.value):
                continue
        value, how = None, ""
        master = master_of(cf.label_name) or {}
        parent = master.get("depends_on")
        gst = gstin_rule(db, grp, cf) if grp is not None else None
        if parent:
            pfv = current.get(parent)
            key = (pfv.value or "").strip() if pfv is not None else ""
            # No name picked = no way to choose among its branches; leave it.
            opts = (_reference_options_payload(db, cf.id, key=key, country=country, gstin=gst)["options"]
                    if key else [])
            importer = master.get("source") == "importer_master"
            if opts and master.get("source") == "quotation_master" and master.get("level") == "branch":
                # The quotation branch people chose (party_learning QUOTATION): the learned pair's
                # branch first, else the branch clearly used with this quotation.
                from app.core import party_learning

                lb = party_learning.learned_branch(db, job.tenant_id, key, party_learning.QUOTATION)
                hit = (party_learning.in_options(quotation_branch, opts) if quotation_branch else None) \
                    or (party_learning.in_options(lb[0], opts) if lb else None)
                if hit:
                    value, how = hit, "learned: the quotation branch people chose for this quotation"
            importer_branch = importer and master.get("level") == "branch" and not export
            if opts and importer and len(opts) > 1 and master.get("level") == "branch":
                # Import templates: the papers first (_paper_importer_branch - a GSTIN on them, or
                # their importer address clearly matching one branch). Then history
                # (app/core/party_learning.py): the branch this importer clearly went into the ERP
                # with - then the address nearest to the document's Consignee Address.
                from app.core import party_learning

                paper, paper_how = (None, "")
                if importer_branch:
                    paper, paper_how = _paper_importer_branch(db, job.group_id, key, country, opts,
                                                              val(_DOC_ADDRESS_LABELS), gstin_texts)
                lb = None if paper else party_learning.learned_branch(db, job.tenant_id, key)
                hit = party_learning.in_options(lb[0], opts) if lb else None
                if paper:
                    value, how = paper, f"the papers: {paper_how}"
                elif hit:
                    value, how = hit, f"learned: went into the ERP with this branch {lb[1]} time(s)"
                else:
                    value, how = _nearest_importer_branch(db, job.group_id, key, country, opts,
                                                          val(_DOC_ADDRESS_LABELS))
            if opts and not value and export and importer and len(opts) > 1 and master.get("level") == "branch":
                value, how = _exporter_branch(db, job, parent, cf.label_name, key, country, opts,
                                              val(_EXPORTER_ADDRESS_LABELS))
            if opts and not value:
                value, how = pick_branch(
                    [str(o["value"]).strip() for o in opts], job_branch=branch,
                    address=val(_DOC_ADDRESS_LABELS) if importer else None, company=key,
                    tenant_id=job.tenant_id)
                if importer_branch and how == "first branch":
                    # Nothing on the papers, no history, no address near any branch, the AI could not
                    # tell: not guessed. Left empty; maybe_auto_submit holds the job as Failed.
                    if unsure is not None:
                        addr = " ".join(val(_DOC_ADDRESS_LABELS).split())
                        unsure.append((cf.label_name, (
                            f"{key} has {len([o for o in opts if not is_junk(o.get('value'))])} branches in the "
                            f"ERP and the papers do not show which one (importer address on the papers: "
                            f"{addr[:120] or 'none'})")))
                    continue
        else:
            opts = _reference_options_payload(db, cf.id, country=country, gstin=gst)["options"]
            if (cf.label_name or "").strip().lower() == ERP_ENTRY_LABEL:
                names = _quotation_master_names(db, job.group_id)
                if names is not None:
                    opts = [o for o in opts if _quotation_name_key(o.get("value")) in names]
                # The billing customer: learned, else matched from the forwarder on the documents;
                # nothing matching = left empty (below), 4S picks it in the ERP as today.
                doc_q = val(_DOC_QUOTATION_LABELS)
                # History first (party_learning QUOTATION): the quotation people clearly chose for
                # documents naming this forwarder, when still in the master.
                from app.core import party_learning

                lq = party_learning.learned_party(db, job.tenant_id, doc_q, party_learning.QUOTATION)
                hit = party_learning.in_options(lq[0], opts) if lq else None
                if hit:
                    value, how, quotation_branch = hit, f'learned from {lq[2]} job(s) for "{doc_q}"', lq[1]
                else:
                    value, how = match_name(doc_q, opts, None, job.tenant_id, question=QUOTATION_QUESTION)
                    if value:
                        how = f'{how} for "{doc_q}"'
            if master.get("source") == "importer_master" and master.get("level") == "name":
                # Every name the documents give for the consignee, then the one the mail subject names; no
                # sure match = the nearest name that has a branch (_nearest_importer) - the job still goes in.
                from app.core.auto_erp_match import name_from_subject

                doc_names = vals(_DOC_NAME_LABELS)
                doc_name = doc_names[0] if doc_names else ""
                subject_name = name_from_subject(_mail_subject(db, job))
                targets = doc_names + ([subject_name] if subject_name and subject_name.upper()
                                       not in {d.upper() for d in doc_names} else [])
                from app.core import party_learning

                branch_cf = next((c for c in fields if (master_of(c.label_name) or {}).get("source") == "importer_master"
                                  and (master_of(c.label_name) or {}).get("level") == "branch"), None)
                lp = party_learning.learned_party(db, job.tenant_id, doc_name)
                hit = party_learning.in_options(lp[0], opts) if lp else None
                if hit:
                    value, how = hit, f'learned from {lp[2]} job(s) for "{doc_name}"'
                else:
                    for name in targets:
                        value, how = match_name(name, opts, country, job.tenant_id)
                        if value and not _has_branch(db, grp, branch_cf, value, country):
                            value, how = None, ""      # a match the ERP would refuse for want of a branch
                        if value:
                            how = f'{how} for "{name}"' + (" (mail subject)" if name == subject_name else "")
                            break
                if not value and opts and targets:
                    value, how = _nearest_importer(db, grp, branch_cf, opts, country, targets)
            if master.get("source") == "quotation_master" and not value:
                # No learned / matched quotation: left EMPTY (2026-12-06, the user) - the ERP's
                # quotation is optional, and a "first customer" guess was wrong more often than not.
                continue
            if opts and not value:
                value = next((str(o["value"]).strip() for o in opts if not is_junk(o.get("value"))), None)
                how = ("no match on the documents - first option, check it in the ERP"
                       if master.get("level") == "name" else "first option") if value else ""
        if not value:
            value = _first_option(cf)
            how = "first choice" if value else ""
        if not value:
            continue
        if fv is None:
            fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, custom_field_id=cf.id,
                               label_name=cf.label_name, extracted_value=value)
            db.add(fv)
            current[cf.label_name] = fv
        else:
            fv.extracted_value = value
            if fv.corrected_value is not None and not fv.corrected_value.strip():
                # A blank "correction" chooses nothing, but it would hide this value from the
                # job (and from the branch picked next) - 19 Dec 2026, JOB-548664 / JOB-2F2F6A.
                fv.corrected_value = None
        filled.append(f"{cf.label_name} = {value} ({how})" if how else f"{cf.label_name} = {value}")
        touched.append((cf.label_name, value, how, fv))
    db.flush()
    if items is not None:
        from app.core.auto_erp_items import field_item

        items.extend(field_item(label, value, how, [fv]) for label, value, how, fv in touched)
    return filled


# ------------------------------------------------------------------------------------- the hook

# Fields that say, in their own words, where a shipment is handled. Only used when the branch
# field itself came back empty - never to overrule what a job already says.
_BRANCH_HINTS = ("port_of_entry", "Port of Entry", "Port of Loading", "port of loading",
                 "Loading Port", "ERP Importer Address / Branch Code", "Shipment City")


def branch_from_job(db: Session, job, branch_field: str) -> tuple[str, str]:
    """Work the branch out when the documents did not fill the branch field: ("", "") when it
    cannot be, else (branch, how).

    Only an answer the job itself carries counts - a port of entry that IS one of the branch
    field's own choices, say CHENNAI for Chennai. The field's first choice is never used: it
    is alphabetical, so a blank would have filed every job under Bangalore (23 Dec 2026).
    """
    from app.models.custom_field import CustomField
    from app.models.job import JobFieldValue

    cf = (db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                       CustomField.label_name == branch_field).one_or_none())
    choices = [str(o).strip() for o in (getattr(cf, "fixed_options", None) or []) if str(o).strip()]
    if not choices:
        return "", ""
    by_key = {c.strip().lower(): c for c in choices}
    for label in _BRANCH_HINTS:
        for fv in db.query(JobFieldValue).filter(
                JobFieldValue.job_id == job.id,
                JobFieldValue.label_name == label).all():
            value = (fv.corrected_value if fv.corrected_value is not None else fv.extracted_value) or ""
            key = value.strip().lower()
            if key and key in by_key:
                return by_key[key], f"from {label} ({value.strip()})"
    return "", ""


def _branch_from_history(db: Session, job, branch_field: str) -> tuple[str, str]:
    """The branch this job's importer / exporter always went into the ERP with, when the job itself
    does not say (party_learning.learned_login). ("", "") when that is not clear."""
    from app.core.party_learning import learned_login
    from app.models.custom_field import CustomField

    cf = (db.query(CustomField).filter(CustomField.group_id == job.group_id,
                                       CustomField.label_name == branch_field).one_or_none())
    choices = [str(o).strip() for o in (getattr(cf, "fixed_options", None) or []) if str(o).strip()]
    return learned_login(db, job, branch_field, choices) if choices else ("", "")


def _write_branch(db: Session, job, branch_field: str, branch: str) -> None:
    """Put the worked-out branch on the job as its READING, the way an operator-pick default is
    written (fill_operator_defaults) - so the screen shows it was not a person's choice."""
    from app.models.job import JobFieldValue

    fv = (db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                         JobFieldValue.label_name == branch_field,
                                         JobFieldValue.row_index.is_(None)).first())
    if fv is None:
        fv = JobFieldValue(tenant_id=job.tenant_id, job_id=job.id, label_name=branch_field,
                           extracted_value=branch)
        db.add(fv)
    elif fv.corrected_value is None:
        fv.extracted_value = branch
    db.flush()


#: What an invoice row calls its own number and date, in the line-up the ERP is sent.
_INVOICE_NO_LABELS = ("invoice no", "invoice number", "invoice_no", "invoice_number")
_INVOICE_DATE_LABELS = ("invoice date", "invoice_date")


def _invoices_missing_their_number(rows: dict) -> list[str]:
    """Which invoices in the line-up the ERP is about to receive have no number or no date.

    The ERP refuses the WHOLE entry over one of these, and nothing goes in:

        INVOICES Invoice_No Invoice No. #39 : This field is mandatory
        INVOICES Invoice_No Invoice No. #40 : This field is mandatory

    JOB-A83200 (18 Dec 2026) carried 40 invoices and two of them were pages of invoices
    already on the job - continuation pages the classifier made into invoices of their own.
    Their number is printed bare on the page, under no caption at all ("Net Weight KG |
    19.665716 | 497515 | 497515"), so the reader found it on two of the four documents and
    not on the other two. invoice_copies cannot help: it pairs documents by their SHARED
    invoice number, and a blank one matches nothing.

    Holding is the only safe answer. Dropping the invoice would quietly lose a real one, and
    sending it wastes a submission and leaves the operator reading an ERP error to find out
    which line was at fault. Here the job waits and says exactly which.
    """
    from app.core.excel_entry import SET_VALUES_KEY

    out: list[str] = []
    for n, one in enumerate(rows.get(SET_VALUES_KEY) or [], start=1):
        lowered = {str(k).strip().lower(): v for k, v in (one or {}).items()}
        number = next((str(lowered[k] or "").strip() for k in _INVOICE_NO_LABELS
                       if str(lowered.get(k) or "").strip()), "")
        date = next((str(lowered[k] or "").strip() for k in _INVOICE_DATE_LABELS
                     if str(lowered.get(k) or "").strip()), "")
        if not number:
            out.append(f"invoice #{n} has no invoice number")
        elif not date:
            out.append(f"invoice #{n} ({number}) has no invoice date")
    return out


def _hold(db: Session, job, reason: str) -> None:
    job.auto_erp_note = f"Auto ERP submission held for manual review: {reason}"
    db.commit()
    logger.info("job %s: auto ERP submission held - %s", job.reference, reason)


def maybe_auto_submit(db: Session, job) -> bool:
    """Called when a job becomes ready for review (extraction finished, or a possible duplicate
    was approved). Sends it to the ERP when its tenant/template/branch has Auto ERP Submission
    on; otherwise leaves it exactly as it is. True when it was sent."""
    from app.api.v1.jobs import _kick_off_real_erp_submission, _missing_mandatory_documents, entry_values_and_rows
    from app.models.job_event import JobEvent
    from app.models.template_group import TemplateGroup
    from app.models.tenant import Tenant

    if job.status != "extracted" or job.gk2_status is not None:
        return False
    # Never twice: a re-extraction of a job already sent stays with the people.
    if job.auto_erp_submitted or job.ai_submitted_at is not None or job.erp_submitted_at is not None:
        return False
    rule = rule_for(db.get(Tenant, job.tenant_id), job.group_id)
    if rule is None:
        return False

    # The mail with the invoice came hours after a first one without it: MAA/AI/39996 was entered by hand
    # in between, and the ERP Job Register is read only a few times a day. app/core/duplicate_hbl.py
    from app.core.duplicate_hbl import may_be_entered_by_hand

    _by_hand = may_be_entered_by_hand(db, job)
    if _by_hand:
        _hold(db, job, _by_hand)
        return False

    missing = _missing_mandatory_documents(db, job)
    grp = db.get(TemplateGroup, job.group_id)
    script = ready_script(db, job)
    if script is None:
        _hold(db, job, "no ready ERP script is linked to this template.")
        return False
    if grp is None or (grp.entry_mode or "fields") != "excel":
        _hold(db, job, "this template is not set up for Excel entry, so nothing would reach the ERP.")
        return False

    branch_field = (script.branch_field or "").strip()
    branch = ""
    branch_note = ""
    learned_how = ""
    moved: list = []        # the branch and customs house the bill, or the importer's usual airport, changed
    if branch_field:
        values, _rows = entry_values_and_rows(db, job)
        branch = str(values.get(branch_field) or "").strip()
        if not branch:
            # The documents did not fill it. Work it out from what the job DOES say rather
            # than leave the job waiting with no reason given (23 Dec 2026): until this, a
            # blank branch returned here silently, and 13 jobs sat in Ready for Review with
            # no note at all while every switch was on.
            branch, how = branch_from_job(db, job, branch_field)
            if not branch:
                branch, how = _branch_from_history(db, job, branch_field)
                learned_how = how
            if branch:
                _write_branch(db, job, branch_field, branch)
                branch_note = f"{branch_field} = {branch} ({how})"
            else:
                _hold(db, job, f"{branch_field} is empty and could not be worked out from the "
                               f"documents, so no ERP branch login could be chosen.")
                return False
        # Landed at Chennai, delivered to and cleared at Bangalore: entered there, as 4S does by hand.
        from app.core.delivery_branch import safe_move

        moved = safe_move(db, job, branch_field, branch)
        if not moved:
            # An air import read as landing at an airport its importer does not use: BLR/AI/4640.
            from app.core import arrival_branch

            moved, doubt = arrival_branch.safe_move(db, job, branch_field, branch)
            if doubt:
                _hold(db, job, doubt)
                return False
        if moved:
            branch = moved[0][1]
    if not branch_matches(rule, branch):
        return False            # another branch: the normal manual review
    # Every invoice the ERP is about to receive must carry a number and a date, or the ERP
    # refuses the whole entry and NOTHING goes in - see _invoices_missing_their_number.
    _, _erp_rows = entry_values_and_rows(db, job)
    _blank = _invoices_missing_their_number(_erp_rows)
    if _blank:
        _hold(db, job, "the ERP will not accept an invoice without a number or a date, and "
                       "would refuse the whole entry: " + "; ".join(_blank[:6])
                       + ("; ..." if len(_blank) > 6 else "")
                       + ". Fill them in on the job, or remove the invoice if it is a page of "
                         "another one, then submit.")
        return False
    # The same goods on two numbered invoices - from two sellers, or one invoice whose number was read
    # two ways: 170,425.80 USD declared for 85,212.90 (MAA/AI/39259). app/core/invoice_same_goods.py
    from app.core.invoice_same_goods import same_goods_twice

    try:
        _twice = same_goods_twice(_erp_rows)
    except Exception:  # noqa: BLE001 - a check, never a reason a job is not sent
        logger.exception("job %s: same goods check failed", job.reference)
        _twice = []
    if _twice:
        _hold(db, job, "the same goods are on two invoices and would be declared twice: "
                       + "; ".join(_twice[:6]) + ("; ..." if len(_twice) > 6 else "")
                       + ". Remove the invoice that is not needed, then submit. If both are right, "
                         "submit the job as it is.")
        return False
    if missing:
        # A mandatory document has not come (2026-12-01, see the module docstring): the job
        # waits under Missing Documents (jobs._outer_status) - it is not sent without it.
        names = ", ".join(missing)
        job.auto_erp_note = (f"waiting for {names} - mandatory, not received yet. The job is under "
                             f"Missing Documents; once it is added and read, the job goes to the ERP "
                             f"by itself.")
        db.commit()
        logger.info("job %s: auto ERP submission waits - %s not received", job.reference, names)
        return False

    items: list = []            # the job screen's checklist (app/core/auto_erp_items.py)
    if learned_how:             # a branch taken from earlier jobs is shown there to check
        from app.core.auto_erp_items import field_item
        from app.models.job import JobFieldValue as _FV

        items.append(field_item(branch_field, branch, learned_how, db.query(_FV).filter(
            _FV.job_id == job.id, _FV.label_name == branch_field, _FV.row_index.is_(None)).all()))
    for label, value, how, fvs in moved:
        from app.core.auto_erp_items import field_item as _moved_item

        items.append({**_moved_item(label, value, how, fvs), "status": "confirm"})
    unsure: list = []           # (label, why) - an importer branch the papers do not decide
    filled = fill_operator_defaults(db, job, branch, items=items, unsure=unsure)
    # Fixed value skills once more, now the importer is picked: a skill whose condition reads the ERP
    # importer name covers the job only from here (Flextronics (INDIA) PRIVATELIMITED, Chennai: MOOWR on
    # the papers -> branch 33 (33), else KANCHIPURAM 19 - 28 Dec 2026). What it sets wins over the pick
    # above, and a branch it sets is no longer one left for the operator (fixed_value_skills.py).
    from app.core.fixed_value_skills import SOURCE as _SKILL_SOURCE, safe_apply_to_job as _fixed_values
    from app.models.job import JobFieldValue

    db.flush()
    skill_changes = _fixed_values(db, job)
    if skill_changes:
        by_skill = {fv.label_name for fv in db.query(JobFieldValue).filter(
            JobFieldValue.job_id == job.id, JobFieldValue.row_index.is_(None),
            JobFieldValue.value_source == _SKILL_SOURCE)}
        unsure[:] = [(lb, why) for lb, why in unsure if lb not in by_skill]
        filled = [f for f in filled if f.split(" = ", 1)[0] not in by_skill]
        items[:] = [i for i in items if i.get("label") not in by_skill]
        filled += [f"{c} (fixed value skill)" for c in skill_changes]
    if branch_note:
        # The branch was not on the documents; say so in the job's note with everything else
        # that was filled in for it.
        filled = [branch_note] + list(filled)
    filled = [f"{label} = {value} ({how})" for label, value, how, _ in moved] + list(filled)
    # The customs house code the papers did not give: from the port, or the branch just settled.
    from app.core.customs_house import safe_fill as _customs_house

    filled += _customs_house(db, job, branch, items)
    # Every dropdown field on the job (header and product lines) gets a value too, so the screen
    # shows what goes to the ERP - Total Quantity Unit, each line's unit, ...
    from app.core.auto_erp_complete import fill_job_values, fill_tariff_units, tariff_unit_labels

    # A unit the ERP holds to the line's CTH (ERP column rule tariff_unit_of - the SQC unit) waits
    # until the tariff step below has settled each line's CTH.
    unit_labels = tariff_unit_labels(db, job)
    filled += fill_job_values(db, job, items=items, skip_labels=unit_labels)
    # Indian Customs Tariff (template switch on): each line's tariff code goes without a tick.
    from app.core.customs_tariff_jobs import auto_apply as _tariff_auto

    tariff_notes = _tariff_auto(db, job)
    # SQC unit / quantity boxes that follow the CTH (app/core/dump_columns.py) - after the codes.
    from app.api.v1.jobs import _product_line_keys
    from app.core import dump_columns as _dump_columns

    _dump_columns.refill_tariff_lines(db, job, _product_line_keys(db, job))
    if unit_labels:
        filled += fill_tariff_units(db, job, items=items)
        # A line whose CTH has no tariff unit: the usual choice (other lines, most used ...).
        filled += fill_job_values(db, job, items=items, only_labels=unit_labels)
        # The SQC unit is known only now: a line in KGS that still holds its number of pieces, or nothing, gets
        # its net weight (RD-0064; after extraction the unit was blank and line_net_weight left such lines alone).
        from app.core.line_net_weight import safe_fill as _line_weights

        _line_weights(db, job)
    # The importer is filled now: the Combined Description takes ITS saved format before anything
    # is sent (jobs.rebuild_party_composites) - after the tariff step, because a format built from
    # the CTH Master reads each line's final CTH. A failure leaves the description as it was read.
    from app.api.v1.jobs import rebuild_party_composites

    try:
        with db.begin_nested():
            rebuild_party_composites(db, job)
    except Exception:  # noqa: BLE001
        logger.exception("job %s: rebuilding the Combined Description failed", job.reference)
    # An export's port codes the papers do not settle: the exporter's usual port, shown to check.
    from app.core.export_ports import safe_fill_ports

    filled += safe_fill_ports(db, job, items)
    # An import's container number printed but not read, a package unit the ERP does not have.
    from app.core.entry_checks import safe_fill_import

    filled += safe_fill_import(db, job, items)
    # Invoice numbers read again or left to check (after extraction, app/core/invoice_number_check.py).
    from app.core.invoice_number_check import items_for as _number_items

    items += _number_items(db, job)
    # Net weights added up from the packing list (after extraction, app/core/line_net_weight.py).
    from app.core.line_net_weight import items_for as _weight_items

    items += _weight_items(db, job)
    if unsure:
        # An importer branch left for the operator stays EMPTY: the "fill every dropdown" step
        # above (fill_job_values) may have put its most used / first choice there - take it out
        # again, with its checklist row, so the operator never sees a guess to press Retry on.
        from app.models.job import JobFieldValue

        held = {lb for lb, _w in unsure}
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id,
                                                 JobFieldValue.row_index.is_(None),
                                                 JobFieldValue.label_name.in_(held)).all():
            if fv.corrected_value is None:
                fv.extracted_value = None
        filled = [f for f in filled if f.split(" = ", 1)[0] not in held]
        items[:] = [i for i in items if i.get("label") not in held]
    job.auto_erp_submitted = True
    job.gk2_skipped = True      # no GK2 review - and lets a failed run be retried (gk2_approve)
    job.erp_submitted_by_id = None
    # An importer branch the papers do not decide (fill_operator_defaults, 28 Dec 2026): the job is
    # NOT sent. It is held as Failed with the reason - exactly like the same-shipment gate in
    # jobs._run_gk2_submission - so the operator picks the branch and presses Retry (gk2_approve
    # takes a failed job). Code 105 in app/core/failure_codes.py; never retried by itself.
    reason = ""
    if unsure:
        reason = ("Importer branch not found on the papers - not sent to the ERP. "
                  + "; ".join(f"{lb}: {why}" for lb, why in unsure)
                  + ". Choose the branch on the job, then press Retry.")
    note = ("Held before the ERP (Auto ERP Submission)." if unsure
            else "Sent to the ERP automatically after extraction (Auto ERP Submission).")
    if branch:
        note += f" Branch: {branch}."
    if filled:
        note += " Picked automatically: " + "; ".join(filled) + "."
    if tariff_notes:
        note += " " + ". ".join(tariff_notes) + "."
    if reason:
        note += " " + reason
    job.auto_erp_note = note
    from app.core.auto_erp_items import note_item

    items += [note_item(t) for t in (tariff_notes or [])]
    job.auto_erp_items = {"items": items}
    db.add(JobEvent(tenant_id=job.tenant_id, job_id=job.id, status="extracted",
                    stage="ERP Entry", note=note[:2000]))
    if reason:
        from datetime import datetime, timezone

        job.gk2_status = "failed"
        job.erp_status = "error"
        job.erp_reason = reason
        job.erp_failed_at = datetime.now(timezone.utc)
        db.commit()
        logger.warning("job %s: auto ERP submission held - %s", job.reference, reason)
        return False
    db.commit()
    logger.info("job %s: auto ERP submission%s", job.reference, f" ({branch})" if branch else "")
    _kick_off_real_erp_submission(db, job)
    return True


def safe_maybe_auto_submit(db: Session, job) -> None:
    """maybe_auto_submit that can never break the caller: a crash here leaves the job in Ready
    for Review, as if the feature were off, with the reason noted."""
    try:
        maybe_auto_submit(db, job)
    except Exception as exc:  # noqa: BLE001
        logger.exception("job %s: auto ERP submission crashed", getattr(job, "reference", job.id))
        db.rollback()
        try:
            job.auto_erp_note = f"Auto ERP submission could not start: {exc}"[:2000]
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
