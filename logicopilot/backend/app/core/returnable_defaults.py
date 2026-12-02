"""Per-customer defaults for the returnable-packaging rows of an invoice.

An invoice's second "DETAILS OF RETURNABLE PACKAGING" table prints a material number, a
container marking, a count and a price - and nothing else. What the crate is called, its unit
of measure and its country of origin appear nowhere on the page, yet a customs line needs all
three, and for a given customer the answer is the same on every shipment. Guessing them in the
extraction prompt would be inventing values for a declaration; leaving them blank makes the
operator type the same three things on every job.

So they are reference data, set per customer in Tenant Admin > Master Data > Returnable
Packaging (see app/api/v1/master_data_returnable.py) and applied here, after the rows have
been read and before they are saved.

Two deliberate limits:

- a rule only fills a field that came back EMPTY, or that holds the returnable marker itself,
  unless it is marked `always_apply`. A value the invoice printed is not overwritten by
  accident. The switch exists because "the field is filled" and "the page says so" are not the
  same thing: the crate table prints no country of origin, but the row reader copies the
  GOODS' origin onto the crate line, and only the customer knows that is wrong.
- the rules apply only to rows the row reader marked as returnable packaging. Every other line
  on the invoice is untouched.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from app.core.extraction import RETURNABLE_ROW_DESCRIPTION
from app.models.returnable_default import ReturnableRowDefault

logger = logging.getLogger(__name__)

#: {Some Field Label} inside a value pattern - replaced with THIS line's value for that field.
_TOKEN = re.compile(r"\{([^{}]{1,100})\}")


def load_rules(db: Session, group_id: str) -> list[ReturnableRowDefault]:
    """The active rules for one template, or an empty list. Empty means "behave as before"."""
    return (
        db.query(ReturnableRowDefault)
        .filter(ReturnableRowDefault.group_id == group_id,
                ReturnableRowDefault.is_active.is_(True))
        .order_by(ReturnableRowDefault.label_name)
        .all()
    )


def is_returnable_row(row: dict) -> bool:
    """A row the reader described as returnable packaging.

    Matched on the description the prompt is told to use, not on a column name, because the
    field holding it is called something different in every template.
    """
    want = RETURNABLE_ROW_DESCRIPTION.casefold()
    return any(str(v or "").strip().casefold() == want for v in row.values())


def fill_pattern(pattern: str, row: dict) -> str:
    """`pattern` with {field label} replaced by this row's own value for that field.

    A token naming a field the row does not have is left exactly as typed, so a mis-typed
    label shows up on the job screen as {Custmer Part code} instead of quietly disappearing.
    """
    def one(m: re.Match) -> str:
        label = m.group(1).strip()
        if label in row and str(row[label] or "").strip():
            return str(row[label]).strip()
        for key, value in row.items():          # label names are typed by hand on the screen
            if key.casefold() == label.casefold() and str(value or "").strip():
                return str(value).strip()
        return m.group(0)
    return _TOKEN.sub(one, pattern).strip()


def apply(rows: list[dict], rules: list[ReturnableRowDefault]) -> int:
    """Fill the returnable rows' configured fields, in place. Returns how many values were set.

    The returnable rows are identified BEFORE anything is written, because the first rule a
    customer sets is usually the description - which is the very value that identifies them.
    """
    if not rows or not rules:
        return 0
    targets = [r for r in rows if is_returnable_row(r)]
    if not targets:
        return 0
    marker = RETURNABLE_ROW_DESCRIPTION.casefold()
    filled = 0
    for row in targets:
        source = dict(row)                      # patterns read the row as it was READ, not as
        for rule in rules:                      # a previous rule has just rewritten it
            if not rule.is_active:              # load_rules already filters; so does the
                continue                        # preview - this is the one that must not slip
            current = str(row.get(rule.label_name) or "").strip()
            if current and current.casefold() != marker and not rule.always_apply:
                continue                        # something is already there, and this rule is
                                                # not the kind that overrules it
            value = fill_pattern(rule.value_pattern or "", source)
            if not value:
                continue
            row[rule.label_name] = value
            filled += 1
    if filled:
        logger.info("returnable packaging: filled %d value(s) across %d crate row(s)",
                    filled, len(targets))
    return filled
