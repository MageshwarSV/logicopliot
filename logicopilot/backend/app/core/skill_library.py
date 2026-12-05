"""Skill Studio - teaching Cargora by voice (first version: capture and store only).

An experienced documentation specialist (Pandiyan, 30 years) says a rule out loud, the way they
would explain it to a new joiner. Cargora:
  1. transcribe()  - turns the recording into text (Tamil and English mixed is fine);
  2. understand()  - the AI reads the text against the skill catalog, the rule types and the
                     standard field names, and returns rule cards (one note can hold several)
                     plus questions where something is unclear. Nothing is saved yet;
  3. the expert edits / keeps cards, which are saved as DRAFT rules (api/v1/skills.py), then
     approved or retired. Rules are never deleted.

Design principle - acquire once, apply anywhere: rules are written on STANDARD field names
(importer.location, invoice.terms, line.cth ...) and business meaning, never one ERP's field
names or codes, so the same rule can later drive Live IMPEX, eRoyal, Focus, prints and reports
through an adapter per ERP. Where a rule applies is four answers: in Cargora or in the ERP (any
ERP or a named one), every customer (universal) or one customer, every stream or one, every
importer / party or one.

Nothing in the job pipeline reads these rules yet - applying them is a later phase.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.modes import MODES

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------------- catalog
# (set key, set name, description, [(skill key, skill name, what the person does)])
CATALOG: list[tuple[str, str, str, list[tuple[str, str, str]]]] = [
    ("receiving", "Receiving", "Getting the documents in and complete.", [
        ("mail_intake", "Mail intake", "Read pre-alert mails, pick the job's mails and attachments"),
        ("unpack", "Unpack zip / password", "Open zip and password-protected files"),
        ("duplicate_prealert", "Duplicate pre-alert", "Spot a pre-alert already received"),
        ("missing_documents", "Missing document check", "Know which documents a job must have before it can go on"),
    ]),
    ("understanding", "Understanding", "Knowing what each document is.", [
        ("classify", "Classify document", "Tell invoice, packing list, BL, AWB, certificate apart"),
        ("split_group", "Split & group", "Split combined PDFs, group pages of one document"),
        ("page_completeness", "Page completeness", "Notice missing or cut pages"),
        ("handwriting", "Handwriting read", "Read handwritten values"),
    ]),
    ("extracting", "Extracting", "Reading the values off the documents.", [
        ("invoice_fields", "Invoice fields", "Invoice number, date, currency, terms, totals"),
        ("bl_awb_fields", "BL / AWB fields", "BL / AWB number, ports, vessel, weights, packages"),
        ("packing_list_fields", "Packing list fields", "Packages, net and gross weight, marks"),
        ("party_details", "Party details", "Importer, supplier, consignee, notify party"),
        ("line_items", "Line items", "Item description, quantity, unit, price, amount"),
        ("reference_numbers", "Reference numbers", "PO, order, LC and other references"),
    ]),
    ("checking", "Checking", "Making sure the values agree and are complete.", [
        ("cross_document", "Cross-document check", "Same value must agree across documents"),
        ("calculation", "Calculation check", "Totals, quantity x price, sums of lines"),
        ("quantity_weight", "Quantity / weight", "Packages and weights between BL and packing list"),
        ("mandatory_fields", "Mandatory fields", "Values that must be present before filing"),
        ("duplicate_lines", "Duplicate lines", "The same item entered twice"),
    ]),
    ("deciding", "Deciding", "Choosing the right master values and codes.", [
        ("importer_match", "Importer match", "Which importer in the master the document means"),
        ("importer_branch", "Importer branch", "Which of the importer's branches / units"),
        ("billing_customer", "Billing customer", "Which customer is billed (quotation)"),
        ("tariff_cth", "Tariff (CTH)", "The customs tariff code for each item"),
        ("currency_units", "Currency & units", "Currency codes, unit codes (PCS, NOS, KGS)"),
        ("terms_of_invoice", "Terms of invoice", "FOB, CIF, FCA, EXW ... for the job"),
        ("notifications_fta", "Notifications / FTA", "Duty notifications, FTA and exemption claims"),
        ("licence_scheme", "Licence / scheme", "Licences and schemes to apply to items"),
    ]),
    ("erp_preparation", "ERP Preparation", "Getting the values ready for the ERP.", [
        ("field_mapping", "Field mapping", "Which value goes into which ERP field"),
        ("erp_readiness", "ERP readiness", "Everything the ERP needs is there and valid"),
        ("excel_entry", "Excel entry build", "The import file the ERP reads"),
        ("learned_from_erp", "Learned from ERP corrections",
         "Values the team corrected in the ERP again and again - suggested by Cargora, approved by a person"),
    ]),
    ("erp_execution", "ERP Execution", "Doing the work inside the ERP (robot - Mageshwar's area).", [
        ("erp_entry", "Entry", "Create and fill the job in the ERP"),
        ("igm_inward", "IGM / inward details", "Fetch and fill IGM and inward details"),
        ("document_upload", "Upload documents", "Upload supporting documents (e-Sanchit)"),
        ("erp_corrections", "Corrections in ERP", "Update details after the job is created"),
        ("erp_verify", "Verify", "Check the ERP saved what was entered"),
        ("checklist", "Checklist to importer", "Prepare and send the checklist for approval"),
    ]),
    ("exceptions", "Exceptions", "Who looks at what, and when a job waits.", [
        ("review_routing", "Who reviews what", "Which jobs or values need a person, and who"),
        ("hold_wait", "Hold / wait", "When a job must wait (missing document, query)"),
        ("escalation", "Escalation", "When to involve a senior or the customer"),
    ]),
]

# Rule types - built once in code; everything the expert says is fitted into one of them.
RULE_TYPES: dict[str, str] = {
    "match_preference": "Pick a specific master value when a condition holds (e.g. SEZ in the address -> SEZ unit)",
    "default_value": "Use a value unless the documents say otherwise (e.g. terms FOB for Bangalore sea import)",
    "field_source": "Take a value only from a named document (e.g. invoice number from the invoice, never the packing list)",
    "validation": "A check that must hold, else flag (e.g. BL and packing list gross weight within 1%)",
    "cross_document": "A value must agree across documents (e.g. invoice total = sum of lines)",
    "document_requirement": "A document must be present before the job can go on (e.g. no invoice, no ERP entry)",
    "classification_hint": "Tariff / classification guidance (e.g. EMC gaskets -> CTH 8484)",
    "mapping": "How one value is written as another (e.g. PCS on the invoice = NOS)",
    "exception_routing": "Send a job or value to a person (e.g. above USD 50,000 a senior checks)",
    "knowledge_note": "Useful experience that fits no type above - kept as guidance",
}

CONDITION_OPS = ("equals", "not_equals", "contains", "any_of", "starts_with", "exists", "missing",
                 "greater_than", "less_than", "within_percent")

# Standard field names - Cargora's own words for each business meaning (never an ERP's field).
STANDARD_FIELDS: dict[str, str] = {
    "job.mode": "Sea Import / Sea Export / Air Import / Air Export",
    "job.branch": "Handling branch (Bangalore, Chennai ...)",
    "job.customer": "The customs broker's customer (tenant)",
    "importer.name": "Importer / consignee company", "importer.location": "Importer's unit / branch",
    "importer.address": "Importer address on the documents", "importer.gstin": "Importer GSTIN",
    "importer.iec": "Importer IEC", "importer.country": "Importer country",
    "supplier.name": "Supplier / shipper", "supplier.address": "Supplier address", "supplier.country": "Supplier country",
    "billing.customer": "Customer billed (quotation)", "forwarder.name": "Freight forwarder on the documents",
    "invoice.number": "Invoice number", "invoice.date": "Invoice date", "invoice.currency": "Invoice currency",
    "invoice.terms": "Terms of invoice (FOB, CIF, FCA ...)", "invoice.total": "Invoice total",
    "invoice.freight": "Freight amount", "invoice.insurance": "Insurance (rate or amount)",
    "invoice.related_party": "Related party yes / no",
    "bl.number": "BL / HBL number", "mbl.number": "Master BL number", "awb.number": "AWB / HAWB number",
    "shipment.port_of_loading": "Port of loading", "shipment.port_of_discharge": "Port of discharge",
    "shipment.country_of_origin": "Country of origin", "shipment.vessel": "Vessel / flight",
    "shipment.packages": "Number of packages", "shipment.gross_weight": "Gross weight",
    "shipment.net_weight": "Net weight", "shipment.container_type": "Container type",
    "igm.number": "IGM number", "igm.date": "IGM date",
    "line.description": "Item description", "line.part_number": "Part number",
    "line.quantity": "Quantity", "line.unit": "Unit (PCS, NOS, KGS)", "line.unit_price": "Unit price",
    "line.amount": "Line amount", "line.cth": "Customs tariff code (CTH / HS)",
    "line.notification": "Duty notification / FTA claim", "line.licence": "Licence / scheme",
    "certificate.origin": "Certificate of origin (present, country, number)",
    "document.invoice": "Commercial invoice", "document.packing_list": "Packing list",
    "document.bl": "Bill of lading", "document.awb": "Air waybill", "document.certificate": "Certificates",
    "erp.job_number": "Job number in the ERP", "duty.total": "Total duty",
}


def ensure_catalog(db: Session) -> None:
    """Create any catalog set or skill that is missing (idempotent). Never changes or removes
    what is there - names edited later stay."""
    from app.models.skill import Skill, SkillSet

    sets = {s.key: s for s in db.query(SkillSet).all()}
    skills = {s.key for s in db.query(Skill.key).all()}
    changed = False
    for i, (skey, sname, sdesc, items) in enumerate(CATALOG):
        sset = sets.get(skey)
        if sset is None:
            sset = SkillSet(key=skey, name=sname, description=sdesc, position=i + 1)
            db.add(sset)
            db.flush()
            sets[skey] = sset
            changed = True
        for j, (key, name, desc) in enumerate(items):
            if key not in skills:
                db.add(Skill(set_id=sset.id, key=key, name=name, description=desc, position=j + 1))
                skills.add(key)
                changed = True
    if changed:
        db.commit()


# ------------------------------------------------------------------------------ transcribe
TRANSCRIBE_HINT = ("Indian customs documentation, Tamil and English mixed. Terms: CTH, HS code, BL, HBL, "
                   "MBL, AWB, IGM, SEZ, FOB, CIF, FCA, EXW, e-Sanchit, Live IMPEX, ICEGATE, GSTIN, IEC, "
                   "packing list, invoice, consignee, notification, FTA, Nokia, Oragadam.")


def transcribe(audio: bytes, filename: str, content_type: str | None) -> str:
    """Speech -> text with the configured transcription model (SKILL_TRANSCRIBE_MODEL, default
    whisper-1). Raises on failure - the caller shows the reason."""
    from app.core.openai_pool import get_openai_client

    client, _key = get_openai_client(timeout=120)
    model = os.getenv("SKILL_TRANSCRIBE_MODEL", "whisper-1")
    resp = client.audio.transcriptions.create(
        model=model, file=(filename or "note.webm", audio, content_type or "audio/webm"),
        prompt=TRANSCRIBE_HINT)
    return (getattr(resp, "text", "") or "").strip()


def audio_folder() -> Path:
    from app.core.config import get_settings

    p = Path(get_settings().uploads_dir) / "skill_notes"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------------------ understand
def _catalog_text(db: Session) -> str:
    from app.models.skill import Skill, SkillSet

    sets = db.query(SkillSet).order_by(SkillSet.position).all()
    by_set: dict[str, list] = {}
    for sk in db.query(Skill).filter(Skill.status == "active").order_by(Skill.position).all():
        by_set.setdefault(sk.set_id, []).append(sk)
    lines = []
    for s in sets:
        lines.append(f"[{s.key}] {s.name} - {s.description}")
        for sk in by_set.get(s.id, []):
            lines.append(f"    {sk.key}: {sk.name} - {sk.description}")
    return "\n".join(lines)


def _system_prompt(db: Session) -> str:
    types = "\n".join(f"  {k}: {v}" for k, v in RULE_TYPES.items())
    fields = "\n".join(f"  {k}: {v}" for k, v in STANDARD_FIELDS.items())
    return (
        "You help an experienced Indian customs documentation specialist teach rules to Cargora, "
        "a system that prepares customs jobs from shipping documents. They speak naturally, often "
        "Tamil and English mixed. Turn what they said into rule cards.\n\n"
        "SKILL CATALOG (set key, then skill keys):\n" + _catalog_text(db) + "\n\n"
        "RULE TYPES:\n" + types + "\n\n"
        "STANDARD FIELD NAMES (use ONLY these in conditions and actions; they are business "
        "meanings, never an ERP's field names):\n" + fields + "\n\n"
        "CONDITION OPERATORS: " + ", ".join(CONDITION_OPS) + "\n\n"
        "RULES FOR YOU:\n"
        "- One note can contain several rules: return one card per rule.\n"
        "- Put each rule under the ONE skill it belongs to (skill_key from the catalog). If it fits "
        "no skill at all, set skill_key to \"\" and fill proposed_skill {set_key, name, description}.\n"
        "- If it fits a skill but none of the structured rule types, use rule_type knowledge_note "
        "and leave when/then empty.\n"
        "- Write the action in business terms, not ERP codes: e.g. importer.location = "
        "\"Nokia SEZ unit, Oragadam\" (if they name an ERP code too, mention it in plain).\n"
        "- WHERE THE RULE APPLIES - answer four things for every card:\n"
        "  applies_in: \"cargora\" when it is about reading, checking or deciding values while "
        "Cargora prepares the job; \"erp\" when it is about work done inside the ERP screens "
        "after the job is created (then erp_name = the ERP named, e.g. \"Live IMPEX\", or null "
        "for any ERP).\n"
        "  scope_kind: \"customer\" when it is one customer's own practice (their importers, "
        "suppliers, habits); \"universal\" when it is general trade / customs knowledge true for "
        "every customer.\n"
        "  stream: one of " + ", ".join(f'\"{m}\"' for m in MODES) + " when the rule is only for "
        "that stream, else \"\" for every stream.\n"
        "  party: the importer / supplier / party the rule is only for, with its full name as said "
        "(e.g. \"Nokia Solutions and Networks India\"), else \"\" for every party.\n"
        "  Fill these from what was said; if it was not said, use the widest choice (cargora, "
        "universal, \"\", \"\"). The teacher confirms them on screen step by step.\n"
        "- plain: the rule read back in one clear English sentence.\n"
        "- Prefer a structured rule type. A value to use for a field (a rate, a code, a term) is "
        "default_value with then = {field, value}. Use knowledge_note only when no type fits.\n"
        "- Copy every number exactly as said (0.018 stays 0.018). Never ask what a number means.\n"
        "- questions[]: almost always empty. NEVER ask about where the rule applies, the customer, "
        "stream, template, page, field, importer, supplier or party - the teacher picks those on "
        "screen. Ask (at most 2, short) only when the rule itself cannot be written at all, e.g. "
        "the value or the action was not said.\n"
        "- english: the whole note translated / cleaned into plain English.\n\n"
        "Reply with JSON only:\n"
        '{"english": "...", "questions": ["..."], "rules": [{"skill_key": "...", '
        '"proposed_skill": null, "rule_type": "...", "title": "short title", "plain": "...", '
        '"when": [{"field": "...", "op": "...", "value": "..."}], '
        '"then": {"field": "...", "value": "..."} or {"check": "..."}, '
        '"applies_in": "cargora|erp", "erp_name": null, "scope_kind": "universal|customer", '
        '"stream": "", "party": "", '
        '"confidence": 0.0}]}'
    )


def _clean_card(card: dict, skill_keys: set[str], set_keys: set[str]) -> dict:
    """Make one AI card safe to show: known rule type, known skill (or a proposed one), list /
    dict shapes, and the standard field names it used that are not in the dictionary."""
    rtype = str(card.get("rule_type") or "").strip()
    if rtype not in RULE_TYPES:
        rtype = "knowledge_note"
    skill_key = str(card.get("skill_key") or "").strip()
    proposed = card.get("proposed_skill") if isinstance(card.get("proposed_skill"), dict) else None
    if skill_key not in skill_keys:
        skill_key = ""
        if proposed is None:
            proposed = {"set_key": "", "name": str(card.get("title") or "New skill"), "description": ""}
    if proposed is not None:
        sk = str(proposed.get("set_key") or "").strip()
        proposed = {"set_key": sk if sk in set_keys else "exceptions",
                    "name": str(proposed.get("name") or "New skill")[:150],
                    "description": str(proposed.get("description") or "")}
    when = [w for w in (card.get("when") or []) if isinstance(w, dict)]
    when = [{"field": str(w.get("field") or ""), "op": str(w.get("op") or "equals"),
             "value": w.get("value") if isinstance(w.get("value"), (str, int, float, list)) else str(w.get("value") or "")}
            for w in when]
    then = card.get("then") if isinstance(card.get("then"), dict) else {}
    # A "note" that still names a value to use is a value skill (e.g. Nokia insurance 0.12).
    if str(card.get("rule_type") or "").strip() == "knowledge_note" and str(then.get("value") or "").strip():
        rtype = "default_value"
    if rtype == "knowledge_note":
        when, then = [], {}
    scope = str(card.get("scope_kind") or "universal")
    if scope not in ("universal", "customer"):
        scope = "universal"
    applies_in = "erp" if str(card.get("applies_in") or "").lower() == "erp" else "cargora"
    stream = str(card.get("stream") or "").strip()
    stream = next((m for m in MODES if m.lower() == stream.lower()), "")
    used = [w["field"] for w in when] + ([then.get("field")] if then.get("field") else [])
    try:
        conf = max(0.0, min(1.0, float(card.get("confidence") or 0)))
    except (TypeError, ValueError):
        conf = 0.0
    return {
        "skill_key": skill_key, "proposed_skill": proposed if not skill_key else None,
        "rule_type": rtype, "title": str(card.get("title") or "")[:255],
        "plain": str(card.get("plain") or ""), "when": when, "then": then,
        "scope_kind": scope, "applies_in": applies_in,
        "erp_name": (str(card.get("erp_name") or "").strip() or None) if applies_in == "erp" else None,
        "stream": stream, "party_name": str(card.get("party") or card.get("party_name") or "").strip()[:255],
        "applies_to": "", "confidence": conf,
        "unknown_fields": sorted({f for f in used if f and f not in STANDARD_FIELDS}),
    }


def translate(text: str) -> dict:
    """What the teacher said (Tamil script, Tamil written in English letters, Hindi, English or a
    mix) -> {"english", "language"}. Rules are always built from the English; the original words
    are kept with the note. Names, codes and numbers are copied exactly. Raises on failure."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry

    if not (text or "").strip():
        return {"english": "", "language": ""}
    resp = create_chat_completion_with_retry(
        timeout=60, model=get_settings().openai_model, temperature=0, max_tokens=1500,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": (
            "You translate what an Indian customs documentation specialist said into clear, plain "
            "English. The input may be Tamil script, Tamil written in English letters, Hindi, "
            "English, or a mix. Keep every company name, place, code, document name and number "
            "EXACTLY as said (e.g. 0.018, SEZ ORAGADAM, CTH 8484, FOB, Live IMPEX). Do not add "
            "anything that was not said, and do not explain. Customs words: insurance, invoice, "
            "packing list, BL, AWB, consignee, importer, branch, duty, notification.\n"
            'Reply with JSON only: {"english": "...", "language": "Tamil|Hindi|English|Mixed"}')},
            {"role": "user", "content": text.strip()}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    english = str((data or {}).get("english") or "").strip()
    if not english:
        raise ValueError("The AI gave no English for this note. Type the English yourself, or try again.")
    return {"english": english, "language": str(data.get("language") or "")}


def understand(db: Session, text: str, *, customer_name: str | None = None) -> dict:
    """The note -> {"english", "questions", "rules": [card]}. Nothing is saved. Raises
    ValueError when the AI gives no usable answer."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry
    from app.models.skill import Skill, SkillSet

    ensure_catalog(db)
    if not (text or "").strip():
        raise ValueError("Nothing was said or typed.")
    ctx = f"\n\n(The teacher is working for the customer: {customer_name}.)" if customer_name else ""
    resp = create_chat_completion_with_retry(
        timeout=90, model=get_settings().openai_model, temperature=0, max_tokens=2500,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": _system_prompt(db)},
                  {"role": "user", "content": f"What the specialist said:\n\"\"\"\n{text.strip()}\n\"\"\"{ctx}"}])
    raw = resp.choices[0].message.content or ""
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
    if not isinstance(data, dict) or not data.get("rules") and not data.get("english"):
        raise ValueError("The AI gave no answer. Try again, or say it in a different way.")
    skill_keys = {k for (k,) in db.query(Skill.key).filter(Skill.status == "active").all()}
    set_keys = {k for (k,) in db.query(SkillSet.key).all()}
    rules = [_clean_card(c, skill_keys, set_keys) for c in (data.get("rules") or []) if isinstance(c, dict)]
    questions = [str(q) for q in (data.get("questions") or []) if str(q).strip()][:6]
    return {"english": str(data.get("english") or ""), "questions": questions, "rules": rules}


# ------------------------------------------------------------------------------------ test
_PARTY_LABELS = ("ERP Consignee Name", "Consignee", "consignee_full_name", "consignee_name",
                 "Document Importer Name")
TEST_JOBS = 30          # jobs compared
SCAN_JOBS = 2000        # jobs looked through for the skill's importer


def testable(rule) -> str:
    """"" when the rule can be tested on jobs, else why not (shown on the card)."""
    if rule.rule_type == "knowledge_note":
        return "A knowledge note is guidance only - there is nothing to test."
    if rule.applies_in != "cargora":
        return "ERP skills are tested when Cargora works in the ERP (a later phase)."
    if not rule.job_field or not (rule.template_id or (rule.stream and rule.tenant_id)):
        return "Pick the template and the field (Where it applies) to test this skill."
    if not str((rule.then or {}).get("value") or "").strip():
        return "The skill has no value in Then to compare with."
    return ""


def _same(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    try:
        return abs(float(a.replace(",", "")) - float(b.replace(",", ""))) < 1e-9
    except ValueError:
        return a.upper() == b.upper()


def test_rule(db: Session, rule) -> dict:
    """Run the skill on its jobs (the example job first): its template's jobs - or, for a skill on a
    whole stream (no template, 2026-12-05), the company's jobs of that stream. It looks through them
    (newest first, up to SCAN_JOBS) for the skill's client - the importer, or an export job's
    exporter (app/core/skill_party.py) - and compares the newest TEST_JOBS of those: what the field
    holds now against what the skill says. A skill used only when the documents leave the field
    empty (then.only_if_empty) "keeps" a value the job already has. Changes nothing."""
    from app.core import skill_party
    from app.core.auto_erp_match import norm_company
    from app.models.job import Job

    why = testable(rule)
    if why:
        return {"testable": False, "reason": why}
    want = str(rule.then.get("value")).strip()
    keep_docs = bool((rule.then or {}).get("only_if_empty"))
    party = norm_company(rule.party_name) if rule.party_name else ""
    if rule.template_id:
        gids = [rule.template_id]
    else:
        gids = [g.id for g in skill_party.stream_groups(db, rule.tenant_id, rule.stream)]
    jobs = (db.query(Job).filter(Job.group_id.in_(gids or [""])).order_by(Job.created_at.desc())
            .limit(SCAN_JOBS).all())
    if rule.example_job_id and all(j.id != rule.example_job_id for j in jobs):
        ex = db.get(Job, rule.example_job_id)
        if ex is not None:
            jobs.insert(0, ex)
    jobs.sort(key=lambda j: j.id != rule.example_job_id)          # stable: example first, then newest
    stream = rule.stream
    if not stream and rule.template_id:
        from app.models.template_group import TemplateGroup

        g = db.get(TemplateGroup, rule.template_id)
        stream = (g.mode if g else "") or ""
    labels = tuple(dict.fromkeys(skill_party.labels_for(stream) + tuple(_PARTY_LABELS)))
    values = skill_party.job_values(db, [j.id for j in jobs], stream, extra=labels + (rule.job_field,))
    lines, counts = [], {"agrees": 0, "differs": 0, "fills": 0, "keeps": 0}
    for j in jobs:
        if len(lines) >= TEST_JOBS:
            break
        v = values.get(j.id, {})
        importer = skill_party.party_from(v, stream) or next((v[lbl] for lbl in _PARTY_LABELS if (v.get(lbl) or "").strip()), "")
        if party:
            n = norm_company(importer)
            if not n or (party not in n and n not in party):
                continue
        now = (v.get(rule.job_field) or "").strip()
        if not now:
            verdict = "fills"
        elif _same(now, want):
            verdict = "agrees"
        else:
            verdict = "keeps" if keep_docs else "differs"
        counts[verdict] += 1
        lines.append({"job_id": j.id, "reference": j.reference, "importer": importer, "now": now,
                      "rule": want, "verdict": verdict, "example": j.id == rule.example_job_id})
    return {"testable": True, "checked": len(jobs), "matched": len(lines), **counts, "lines": lines,
            "only_if_empty": keep_docs, "whole_stream": not rule.template_id}
