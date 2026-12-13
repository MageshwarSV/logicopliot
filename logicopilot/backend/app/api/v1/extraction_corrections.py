"""Super Admin -> Extraction Corrections: which extracted fields need work.

Three views, all read-only: Operator edits (app.core.field_edits - what operators corrected in Cargora), Empty at
extraction and Changed in the ERP (app.core.extraction_signals - the only signal for jobs sent to the ERP without
review). The Fix endpoints below change a template's prompt.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core import field_edits
from app.core.deps import get_db, require_role
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/extraction-corrections", tags=["extraction-corrections"])

# Today / Yesterday / This month and picked dates are India calendar days, as the operators
# see them - not UTC days, which would split an Indian working day at 05:30.
IST = ZoneInfo("Asia/Kolkata")


def _window(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    """[start of date_from, start of the day after date_to) in IST. Either end may be open."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="The start date is after the end date.")
    since = datetime.combine(date_from, time.min, IST) if date_from else None
    until = datetime.combine(date_to + timedelta(days=1), time.min, IST) if date_to else None
    return since, until


@router.get("/summary")
def corrections_summary(
    min_jobs: int = Query(3, ge=1, le=1000),
    date_from: date | None = None,
    date_to: date | None = None,
    tenant_id: str | None = None,
    group_id: str | None = None,
    include_operator_fields: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    since, until = _window(date_from, date_to)
    return field_edits.summary(db, min_jobs=min_jobs, tenant_id=tenant_id, group_id=group_id,
                               since=since, until=until,
                               include_operator_fields=include_operator_fields)


@router.get("/templates")
def corrections_templates(
    tenant_id: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> list[dict]:
    """The templates that have jobs, for the Template filter."""
    from app.core import extraction_signals

    return extraction_signals.templates(db, tenant_id)


@router.get("/empty")
def corrections_empty(
    min_jobs: int = Query(3, ge=1, le=1000),
    date_from: date | None = None,
    date_to: date | None = None,
    tenant_id: str | None = None,
    group_id: str | None = None,
    include_operator_fields: bool = False,
    auto_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Empty at extraction: per field, on how many jobs (created in the period) the AI left it blank."""
    from app.core import extraction_signals

    since, until = _window(date_from, date_to)
    return extraction_signals.empty_summary(db, min_jobs=min_jobs, tenant_id=tenant_id, group_id=group_id,
                                            since=since, until=until, include_operator_fields=include_operator_fields,
                                            auto_only=auto_only)


@router.get("/empty-jobs")
def corrections_empty_jobs(
    group_id: str,
    label_name: str,
    template_document_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tenant_id: str | None = None,
    auto_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    from app.core import extraction_signals

    since, until = _window(date_from, date_to)
    return extraction_signals.empty_jobs(db, group_id=group_id, label_name=label_name,
                                         template_document_id=template_document_id or None, tenant_id=tenant_id,
                                         since=since, until=until, auto_only=auto_only)


@router.get("/erp-changes")
def corrections_erp_changes(
    min_jobs: int = Query(3, ge=1, le=1000),
    date_from: date | None = None,
    date_to: date | None = None,
    tenant_id: str | None = None,
    group_id: str | None = None,
    auto_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Changed in the ERP: per field, on how many jobs the team changed what Cargora sent (learning from ERP and
    checklist comparisons)."""
    from app.core import extraction_signals

    since, until = _window(date_from, date_to)
    return extraction_signals.erp_summary(db, min_jobs=min_jobs, tenant_id=tenant_id, group_id=group_id,
                                          since=since, until=until, auto_only=auto_only)


@router.get("/edits")
def corrections_edits(
    group_id: str,
    label_name: str,
    template_document_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tenant_id: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    since, until = _window(date_from, date_to)
    return field_edits.edits(db, group_id=group_id, label_name=label_name,
                             template_document_id=template_document_id or None,
                             tenant_id=tenant_id, since=since, until=until)


# ---------------------------------------------------------------------------- Fix (prompt editor)

from pydantic import BaseModel  # noqa: E402

from app.core import prompt_fix  # noqa: E402


class FieldRef(BaseModel):
    group_id: str
    template_document_id: str | None = None
    label_name: str


class PromptBody(FieldRef):
    prompt: str | None = None
    format_hint: str | None = None


class RevertBody(FieldRef):
    change_id: str


@router.get("/fix")
def fix_info(
    group_id: str,
    label_name: str,
    template_document_id: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    return prompt_fix.info(db, group_id, template_document_id or None, label_name)


@router.post("/fix/suggest")
def fix_suggest(
    body: PromptBody,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """AI Suggestion - shown on screen, never saved."""
    return prompt_fix.suggest(db, body.group_id, body.template_document_id or None, body.label_name,
                              body.prompt, body.format_hint)


@router.post("/fix/test")
def fix_test(
    body: PromptBody,
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Read the field again with the candidate prompt on the latest corrected jobs. Read-only."""
    from app.db.session import SessionLocal

    if not (body.prompt or "").strip():
        raise HTTPException(status_code=400, detail="Write or paste a prompt to test first.")
    return prompt_fix.test(SessionLocal, body.group_id, body.template_document_id or None,
                           body.label_name, body.prompt or "", body.format_hint)


class ExplainLine(BaseModel):
    job_id: str
    job_reference: str | None = None
    job_document_id: str | None = None
    row_index: int | None = None
    new_value: str | None = None
    corrected_value: str | None = None


class ExplainBody(FieldRef):
    prompt: str
    lines: list[ExplainLine]


@router.post("/fix/explain")
def fix_explain(
    body: ExplainBody,
    _: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Why the tested prompt still misses these lines: where the operator's value really is (this
    document, another document, printed nowhere, several values), with evidence and what to do.
    Read-only."""
    from app.db.session import SessionLocal

    return prompt_fix.explain(SessionLocal, body.group_id, body.template_document_id or None, body.label_name,
                              body.prompt, [ln.model_dump() for ln in body.lines])


@router.post("/fix/apply")
def fix_apply(
    body: PromptBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    """Apply Changes - saves the prompt into the template (old one kept in the history)."""
    return prompt_fix.apply(db, body.group_id, body.template_document_id or None, body.label_name,
                            body.prompt or "", body.format_hint, user)


@router.post("/fix/revert")
def fix_revert(
    body: RevertBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_role(SUPER_ADMIN)),
) -> dict:
    return prompt_fix.revert(db, body.change_id, body.group_id, body.template_document_id or None,
                             body.label_name, user)
