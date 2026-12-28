"""After extraction: a value read into a field that has a dropdown becomes one of its options.

A dropdown's options are template settings (FieldMark / CustomField `fixed_options`, shown per
`dropdown_style`). The model reads the document's own wording - "CHENNAI", "Korea", "Paid" - while
the dropdown, the Excel and the ERP expect the option ("Chennai (INMAA4)", "KR", "P"). Without
this step the box held the raw text and the operator had to pick again on every job.

What is saved for a match follows the job screen's own rule (parseFixedOption):
  plain dropdown (dropdown_style empty / "plain"): an option "CODE:Label" saves CODE;
  searchable ("search" / "search_free"): the option text itself is saved.
Fields whose ERP column is a country / currency master save the code ("Korea" -> "KR").

Matching, cheapest first: the option itself / its code / its label; a code in brackets; the label
without its code ("CHENNAI" -> "Chennai (INMAA4)"); a close spelling; and only for a short list
the AI. No confident match leaves the value exactly as read - a guess is never written. Only
`extracted_value` is touched; an operator's correction always wins anyway.
"""
from __future__ import annotations

import difflib
import logging
import re

logger = logging.getLogger(__name__)

AI_MAX_OPTIONS = 80          # above this the list is too long to hand to the model per value
_FUZZY = 0.88


def _norm(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).strip()


def _without_code(label: str) -> str:
    return re.sub(r"\s*\([^()]*\)\s*$", "", label or "").strip()


def _options(fixed_options: list, style: str | None) -> list[tuple[str, str, str]]:
    """[(what is saved, its code, its label)] for each option."""
    plain = (style or "plain") == "plain"
    out = []
    for opt in fixed_options or []:
        opt = str(opt or "").strip()
        if not opt:
            continue
        if plain and ":" in opt:
            code, label = opt.split(":", 1)
            code, label = code.strip(), label.strip() or code.strip()
            out.append((code, code, label))
        else:
            inside = re.findall(r"\(([^()]+)\)\s*$", opt)
            out.append((opt, inside[-1].strip() if inside else opt, opt))
    return out


def snap(value: str | None, fixed_options: list, style: str | None, *, use_ai: bool = True) -> str | None:
    raw = (value or "").strip()
    opts = _options(fixed_options, style)
    if not raw or not opts:
        return value
    key = _norm(raw)
    # 1. the option itself, its code or its label
    for saved, code, label in opts:
        if key in (_norm(saved), _norm(code), _norm(label)):
            return saved
    # 2. a code in brackets inside the value: "FRANKFURT, GERMANY (FRA)"
    for inside in re.findall(r"\(([^()]+)\)", raw):
        hits = [s for s, c, _ in opts if _norm(c) == _norm(inside)]
        if len(hits) == 1:
            return hits[0]
    # 2b. a 3-character code where the options carry it after a 2-letter country code - Air
    #     Export airports "SEOUL, SOUTH KOREA (KRICN)": "ROME, ITALY (FCO)" -> the one option whose
    #     code is "..FCO"; several -> the one whose country the value also names. Never a guess.
    bare = [raw] if re.fullmatch(r"[A-Za-z0-9]{3}", raw) else []
    for inside in re.findall(r"\(([A-Za-z0-9]{3})\)", raw) + bare:
        tail = inside.upper()
        hits = [(s, label) for s, c, label in opts if len(c) == 5 and c.upper().endswith(tail)]
        if len(hits) > 1:
            hits = [(s, label) for s, label in hits
                    if (_norm(_without_code(label).rsplit(",", 1)[-1]) or "?") in key]
        if len(hits) == 1:
            return hits[0][0]
    # 3. the label's own name, without its code: "CHENNAI" -> "Chennai (INMAA4)", "COIMBATORE" ->
    #    "569 - COIMBATORE", "Paid" -> "P (Paid)"
    def names(label: str) -> set[str]:
        out = {_norm(_without_code(label)), _norm(re.sub(r"^\s*[A-Za-z0-9]+\s*[-–:]\s*", "", label))}
        out.update(_norm(x) for x in re.findall(r"\(([^()]+)\)", label))
        return {n for n in out if n}
    hits = [s for s, _, label in opts if key in names(label)]
    if len(hits) == 1:
        return hits[0]
    # 3a. the same name spaced another way: "RANGAREDDY" -> "518 - RANGA REDDY"
    tight = key.replace(" ", "")
    hits = [s for s, _, label in opts if len(tight) >= 5 and tight in {n.replace(" ", "") for n in names(label)}]
    if len(hits) == 1:
        return hits[0]
    # 3b. the value starts or ends with one option's whole name: "CHENNAI AIR CARGO" -> Chennai
    words = f" {key} "
    hits = [s for s, _, label in opts
            if any(len(n) >= 3 and (words.startswith(f" {n} ") or words.endswith(f" {n} ")) for n in names(label))]
    if len(set(hits)) == 1:
        return hits[0]
    # 4. a close spelling - one clear winner only
    scored = sorted(((difflib.SequenceMatcher(None, key, _norm(_without_code(label))).ratio(), s)
                     for s, _, label in opts), reverse=True)
    if scored and scored[0][0] >= _FUZZY and (len(scored) == 1 or scored[0][0] - scored[1][0] > 0.03):
        return scored[0][1]
    # 5. a short list: the model picks one, or nothing
    if use_ai and len(opts) <= AI_MAX_OPTIONS:
        try:
            from app.core import llm

            got = llm.ai_map_with_ai(raw, [(label, code) for _, code, label in opts],
                                     "Pick the option that means the same as the value read from the document. "
                                     "Answer with nothing when none of them does.", "")
        except Exception:  # noqa: BLE001
            logger.warning("dropdown snap: AI match failed for %r", raw, exc_info=True)
            got = ""
        hits = [s for s, c, _ in opts if got and _norm(c) == _norm(got)]
        if len(hits) == 1:
            return hits[0]
    return value


def snap_job(db, job, *, use_ai: bool = True) -> int:
    """Snap every value of this job whose field has a dropdown. Returns how many changed.
    Never raises - a failure here must not fail the extraction."""
    try:
        from app.core.erp_rules import code_for_saving, master_by_label
        from app.models.custom_field import CustomField
        from app.models.field_mark import FieldMark
        from app.models.job import JobFieldValue
        from app.models.template_document import TemplateDocument
        from app.models.template_group import TemplateGroup

        group = db.get(TemplateGroup, job.group_id)
        if group is None:
            return 0
        doc_ids = [d.id for d in db.query(TemplateDocument).filter(TemplateDocument.group_id == group.id)]
        marks = {m.id: m for m in db.query(FieldMark).filter(FieldMark.document_id.in_(doc_ids or [""]))}
        cfs = {c.id: c for c in db.query(CustomField).filter(CustomField.group_id == group.id)}
        masters = master_by_label(group)
        changed = 0
        for fv in db.query(JobFieldValue).filter(JobFieldValue.job_id == job.id):
            if not (fv.extracted_value or "").strip():
                continue
            owner = marks.get(fv.mark_id) if fv.mark_id else cfs.get(fv.custom_field_id)
            new = fv.extracted_value
            if owner is not None and getattr(owner, "fixed_options", None):
                new = snap(fv.extracted_value, owner.fixed_options, getattr(owner, "dropdown_style", None),
                           use_ai=use_ai)
            elif fv.label_name in masters:
                try:
                    new = code_for_saving(masters[fv.label_name], fv.extracted_value)
                except ValueError:
                    new = fv.extracted_value
            if new is not None and new != fv.extracted_value:
                fv.extracted_value = new
                changed += 1
        return changed
    except Exception:  # noqa: BLE001
        logger.warning("dropdown snap failed for job %s", getattr(job, "reference", "?"), exc_info=True)
        return 0
