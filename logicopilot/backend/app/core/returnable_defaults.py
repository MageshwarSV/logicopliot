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
from collections.abc import Sequence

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
    # STARTS WITH, not equals. The prompt asks for the marker exactly and the reader mostly
    # obliges, but JOB-57B893 came back as "RETURNABLE PACKAGING CRATES" and others as
    # "RETURNABLE PACKAGING CRATES 29537318" - one extra word, and the line became invisible
    # to both the rules and the removal. Across production every value that merely CONTAINS
    # the marker is a crate line (39 rows, 10 jobs, all of this shape) and none is a real
    # product, so widening this cannot pull an ordinary line in.
    return any(str(v or "").strip().casefold().startswith(want) for v in row.values())


#: How much fixed wording a rule must start with before a line can be recognised by it - "NOS" or
#: "US" is on every line, "DURABLE CONTAINERS- FOR RE- EXPORT ..." is on a crate line only.
_TELLING_WORDING = 12


def is_crate_line(row: dict, rules: list) -> bool:
    """A returnable-packaging line, before OR after the customer's rules renamed it.

    is_returnable_row knows the reader's own marker, which the description rule replaces with the
    customer's wording. The rule itself says what that wording is: the fixed text its pattern
    starts with, before the first {field}.
    """
    if is_returnable_row(row):
        return True
    for rule in rules:
        if getattr(rule, "skip_rows", False):
            continue
        lead = " ".join((rule.value_pattern or "").split("{", 1)[0].split()).casefold()
        value = " ".join(str(row.get(rule.label_name) or "").split()).casefold()
        if len(lead) >= _TELLING_WORDING and value.startswith(lead):
            return True
    return False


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


# Whose job this is, in the order the system prefers. "ERP Consignee Name" is the ERP's own
# party - one customer prints its name a dozen ways, the ERP master holds it once - and is what
# the Combined Description formats are keyed on. It is a hardcoded field on every template here
# and is still empty, so the document's own consignee name is the one that actually answers
# today; both are read, best first, and whichever answers is matched as exact text.
_CONSIGNEE_LABELS = ("ERP Consignee Name", "consignee_full_name", "CONSIGNEE NAME",
                     "Consignee")


def job_consignee(db: Session, job_id: str) -> str:
    """This job's customer, as a returnable rule's consignee_key is matched against."""
    from app.models.job import JobFieldValue

    db.flush()      # the session runs with autoflush off; the consignee may be a same-run write
    rows = (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job_id,
                    JobFieldValue.row_index.is_(None),
                    JobFieldValue.label_name.in_(_CONSIGNEE_LABELS))
            .all())
    for label in _CONSIGNEE_LABELS:
        for fv in rows:
            value = (fv.corrected_value or fv.extracted_value or "").strip()
            if fv.label_name == label and value:
                return value
    return ""


#: The job field that says WHICH SITE of the customer this shipment is for. One ERP consignee
#: can be several plants: Allison ship returnable crates from Bangalore and not from Chennai
#: under one name, and only this tells them apart ("ORAGADAM" is the Chennai plant).
_BRANCH_LABEL = "ERP Importer Address / Branch Code"


def job_branch(db: Session, job_id: str) -> str:
    """This job's importer branch, as a rule's branch_key is matched against. Empty when the
    template has no such field or it has not been filled yet."""
    from app.models.job import JobFieldValue

    db.flush()
    fv = (db.query(JobFieldValue)
          .filter(JobFieldValue.job_id == job_id,
                  JobFieldValue.row_index.is_(None),
                  JobFieldValue.label_name == _BRANCH_LABEL)
          .all())
    for f in fv:
        value = (f.corrected_value or f.extracted_value or "").strip()
        if value:
            return value
    return ""


def consignee_candidates(db: Session, job_id: str) -> list[str]:
    """Every name this job carries for its customer, best first - see apply_to_job."""
    from app.models.job import JobFieldValue

    db.flush()
    rows = (db.query(JobFieldValue)
            .filter(JobFieldValue.job_id == job_id,
                    JobFieldValue.row_index.is_(None),
                    JobFieldValue.label_name.in_(_CONSIGNEE_LABELS))
            .all())
    out: list[str] = []
    for label in _CONSIGNEE_LABELS:
        for fv in rows:
            value = (fv.corrected_value or fv.extracted_value or "").strip()
            if fv.label_name == label and value and value not in out:
                out.append(value)
    return out


def consignee_match_key(name: str) -> str:
    """A consignee name reduced to what two spellings of the SAME company share.

    Case, punctuation and runs of whitespace are dropped, and nothing else. That is enough for
    the way one company's name wanders between its own documents - this template's jobs carry
    both "ALLISON TRANSMISSION INDIA PVT LTD" and "ALLISON TRANSMISSION INDIA PVT.LTD.", and a
    rule written against one would silently never fire on the other.

    The company-form words are levelled too - PRIVATE/PVT, LIMITED/LTD, and the run-together
    "PRIVATELIMITED" the ERP prints - because an Indian company name wanders between those on
    its own paperwork: production carries "BUCCI INDUSTRIES INDIA PRIVATE LIMITED" AND "BUCCI
    INDUSTRIES INDIA PVT LTD", and Flextronics in four forms. Two names that differ ONLY in how
    the form of the company is spelt are the same company; nothing else could be.

    It deliberately goes no further. "FLOWSERVE" and "FLOWERVE" stay different (one is a
    misreading), and so do "FOXCONN TECHNOLOGY (INDIA) PRIVATE LIMITED" and "FOXCONN TECHNOLOGY
    INDIA PVT LTD (SEZ)" - the SEZ unit is its own consignee. Guessing that two names mean one
    company would put one customer's wording on another's declaration, which is far worse than
    a rule that visibly does nothing.
    """
    flat = re.sub(r"[^a-z0-9]+", " ", (name or "").casefold()).strip()
    flat = flat.replace("privatelimited", "pvt ltd").replace("pvtltd", "pvt ltd")
    words = [_COMPANY_FORM.get(w, w) for w in flat.split()]
    return " ".join(words)


#: Spellings of the same company-form word. Levelled so one rule covers a customer whose name
#: is printed both ways; see consignee_match_key.
_COMPANY_FORM = {
    "private": "pvt", "limited": "ltd", "pte": "pvt",
    "company": "co", "corporation": "corp", "incorporated": "inc",
}


#: How many leading words two spellings must share to be the same company, for the one
#: question names_the_same_company answers. Three: enough that "allison transmission
#: india" is not a coincidence, few enough that the unit or company form that follows
#: does not matter.
_COMPANY_WORDS = 3


def names_the_same_company(a: str, b: str) -> bool:
    """Looser than consignee_match_key, and ONLY for deciding whether a customer's invoices
    carry case breakdowns - never for choosing what to write on a declaration.

    The crate rules are keyed on "ALLISON TRANSMISSION INDIA PVT LTD", the ERP name. But that
    name is COMPUTED and does not exist yet while the rows are being read: at that moment the
    document offers only its own "ALLISON TRANSMISSION INDIA (EOU)", which
    consignee_match_key deliberately treats as a different consignee - an EOU unit is its own
    consignee, and guessing otherwise would put one customer's wording on another's goods.

    That caution is right when the question is "whose wording goes on this line". It is wrong
    when the question is only "does this customer's invoice print case breakdowns", which is a
    fact about the paperwork, not about who receives it. So here one name counts as the other
    when either is the start of the other: "allison transmission india" against "allison
    transmission india pvt ltd". Nothing is written from this - it only decides whether a row
    carrying no price and no money at all is dropped.
    """
    ka, kb = consignee_match_key(a).split(), consignee_match_key(b).split()
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    # One name is the whole of the start of the other: the invoice says "Allison
    # Transmission" where the rule says "Allison Transmission India Pvt Ltd". Two words
    # minimum, so a bare "Allison" never counts.
    short, long = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short) >= 2 and long[:len(short)] == short:
        return True
    # Not a string prefix: the two spellings DIVERGE after the part they share - "allison
    # transmission india EOU" against "allison transmission india PVT LTD". What they have in
    # common is the leading words, which is the company; what follows is the unit or the form
    # of the company. Three leading words is enough to be a company and not a coincidence -
    # "nokia solutions and" shares none of them.
    need = min(len(ka), len(kb), _COMPANY_WORDS)
    return need >= _COMPANY_WORDS and ka[:need] == kb[:need]


def _branch_ok(rule, branch: str) -> bool:
    """A rule with no branch is for every site of the customer; one naming a branch applies
    only there. Matched the same forgiving way as a name - case, spacing and punctuation."""
    want = getattr(rule, "branch_key", "") or ""
    return not want.strip() or names_the_same_company(want, branch)


def _specificity(rule) -> int:
    """How narrowly a rule is written: customer + branch beats customer, which beats branch,
    which beats a rule left open to everyone."""
    has_c = bool((getattr(rule, "consignee_key", "") or "").strip())
    has_b = bool((getattr(rule, "branch_key", "") or "").strip())
    return (2 if has_c else 0) + (1 if has_b else 0)


def rules_for(rules: list, consignee: str, branch: str = "") -> list:
    """The rules that apply to ONE job: this consignee's own at this branch, falling back to
    the rules left open to every branch, then to every customer of the template.

    A rule naming the consignee beats a template-wide rule for the same field, and one naming
    the branch as well beats both - so one plant of a customer can be given its own answer
    without disturbing the others. Skip rules (skip_rows) are not field rules and are left to
    `skips_crates`.
    """
    key = consignee_match_key(consignee)
    chosen: dict[str, object] = {}
    for rule in rules:
        if getattr(rule, "skip_rows", False):
            continue
        rule_key = consignee_match_key(getattr(rule, "consignee_key", "") or "")
        if rule_key and rule_key != key:
            continue
        if not _branch_ok(rule, branch):
            continue
        current = chosen.get(rule.label_name)
        if current is None or _specificity(rule) > _specificity(current):
            chosen[rule.label_name] = rule
    return list(chosen.values())


def skips_crates(rules: list, consignee: str, branch: str,
                 also: Sequence[str] = ()) -> bool:
    """Does this customer, at this branch, declare NO returnable packaging at all?

    Allison's Chennai plant (ORAGADAM) does not; their Bangalore one does, under the same ERP
    consignee name. The row reader cannot know which it is - the consignee is a computed field
    and the invoice itself names neither city - so the crate lines are read and then removed
    here, once the branch is known. See jobs.run_extraction's own note on why narrowing the
    read was tried and silently switched the whole feature off.

    `also` is every OTHER name the job carries for its customer, and it matters: apply_to_job
    has always tried them all, and this did not. The job is filed under a name the rule was
    not written against ("ALLISON TRANSMISSION INDIA (EOU)" where the rule says "ALLISON
    TRANSMISSION INDIA PVT LTD"), so this returned False, the rules then matched on the other
    name and RENAMED the crate lines to the customer's wording - and a renamed line no longer
    carries the marker, so it could never be removed afterwards. MAA/AI/39137 kept 14 crate
    lines that way and MAA/AI/39140 one. The two tests have to agree on who the customer is.
    """
    for name in (consignee, *also):
        if _skips_crates_as(rules, name, branch):
            return True
    return False


def _skips_crates_as(rules: list, consignee: str, branch: str) -> bool:
    """skips_crates under ONE spelling of the customer's name."""
    key = consignee_match_key(consignee)
    for rule in rules:
        if not getattr(rule, "skip_rows", False) or not getattr(rule, "is_active", True):
            continue
        rule_key = consignee_match_key(getattr(rule, "consignee_key", "") or "")
        if rule_key and rule_key != key:
            continue
        if not _branch_ok(rule, branch):
            continue
        return True
    return False


def may_skip_once_branch_known(rules: list, consignee: str,
                               also: Sequence[str] = ()) -> bool:
    """Could this customer turn out to declare no crates, once we know WHICH SITE it is?

    True when a skip rule names this customer (or every customer) at some branch. The caller
    uses it to leave the crate lines carrying the reader's own marker while the branch is
    still unknown: a renamed line cannot be recognised again (is_returnable_row matches the
    marker and nothing else), so renaming first and deciding later would mean the lines could
    never be removed.
    """
    keys = {consignee_match_key(n) for n in (consignee, *also)}
    for rule in rules:
        if not getattr(rule, "skip_rows", False) or not getattr(rule, "is_active", True):
            continue
        rule_key = consignee_match_key(getattr(rule, "consignee_key", "") or "")
        if not rule_key or rule_key in keys:
            return True
    return False


def remove_crate_rows(db: Session, job_id: str) -> int:
    """Take this job's returnable-packaging lines off it entirely. Returns how many went.

    For a site that ships no crates (skips_crates). The row reader still finds the table - the
    crates ARE printed on the invoice, the customer simply does not declare them from here -
    so the lines exist by the time the branch is known and are deleted rather than filled.

    Only lines the reader marked as returnable packaging are touched, the same test the rules
    use. Crate lines are appended after the real products, so removing them leaves the product
    numbering as it was; nothing is renumbered. An operator who has already typed into a crate
    line keeps it - that is a person saying the line belongs on the declaration after all.
    """
    from app.models.job import JobFieldValue

    db.flush()
    stored = (db.query(JobFieldValue)
              .filter(JobFieldValue.job_id == job_id, JobFieldValue.row_index.isnot(None))
              .all())
    lines: dict[tuple, list] = {}
    for fv in stored:
        lines.setdefault((fv.job_document_id, fv.set_index, fv.row_index), []).append(fv)

    gone = 0
    for key, fvs in lines.items():
        row = {fv.label_name: (fv.corrected_value or fv.extracted_value or "").strip() for fv in fvs}
        if not is_returnable_row(row):
            continue
        if any((fv.corrected_value or "").strip() for fv in fvs):
            logger.info("job %s: crate line %s kept - an operator has typed into it", job_id, key)
            continue
        for fv in fvs:
            db.delete(fv)
        gone += 1
    if gone:
        logger.warning("job %s: %d returnable-packaging line(s) removed - this customer does "
                       "not declare crates from this branch", job_id, gone)
    return gone


def apply_to_job(db: Session, job_id: str, rules: list, consignee: str, branch: str = "") -> int:
    """Fill this job's crate lines from the customer's rules, writing the values back.

    Runs AFTER the fields that say who the customer is and BEFORE any composite field joins
    the line up, so a Combined Description built from the product description carries this
    customer's wording rather than the reader's "RETURNABLE PACKAGING" marker. Composites read
    the values back out of the database (`_per_line_values`), so writing them here is enough.

    An operator's own correction is never overwritten.
    """
    from app.models.job import JobFieldValue

    picked = rules_for(rules, consignee, branch)
    if not picked:
        # The name this job is filed under is not always the name the rules were written
        # against, and WHEN this runs decides which one is available: "ERP Consignee Name" is
        # chosen by an operator, so during extraction it is usually still empty and the
        # document's own spelling answers instead ("ALLISON TRANSMISSION INDIA (EOU)" where
        # the rule says "ALLISON TRANSMISSION INDIA PVT LTD"). One name missing the rule is
        # not the customer missing the rule, so every name this job carries is tried before
        # giving up - the first that matches wins.
        for other in consignee_candidates(db, job_id):
            picked = rules_for(rules, other, branch)
            if picked:
                logger.info("returnable rules matched on %r rather than %r", other, consignee)
                break
    if not picked:
        return 0
    stored = (db.query(JobFieldValue)
              .filter(JobFieldValue.job_id == job_id, JobFieldValue.row_index.isnot(None))
              .all())
    lines: dict[tuple, dict] = {}
    for fv in stored:
        lines.setdefault((fv.job_document_id, fv.set_index, fv.row_index), {})[fv.label_name] = fv

    changed = 0
    crates = 0
    for by_label in lines.values():
        row = {label: (fv.corrected_value or fv.extracted_value or "").strip()
               for label, fv in by_label.items()}
        if not is_returnable_row(row):
            continue
        crates += 1
        before = dict(row)
        apply([row], picked)
        for label, value in row.items():
            if value == before.get(label):
                continue
            fv = by_label.get(label)
            # A label the rules produced that this document has no field for - nothing to
            # write it into, and inventing a row here would put a value on the job screen
            # under a field the template does not have.
            if fv is None or (fv.corrected_value or "").strip():
                continue
            fv.extracted_value = value
            changed += 1
    if changed:
        logger.info("returnable packaging: %d value(s) on %d crate line(s) for consignee %r",
                    changed, crates, consignee or "(any)")
    return changed


def drops_unpriced_lines(names: list[str], rules: list) -> bool:
    """Does this customer's invoice print lines that are not goods?

    Two ways, and either is enough:

    1. their Tenant Admin rules say they ship RETURNABLE CRATES - a crate table is one reason
       an invoice carries a line with no price of its own (Allison's case breakdowns);
    2. they are named in UNPRICED_LINES_NOT_PRODUCTS - for a customer with no crate table who
       still prints such a line. Nokia's Air Import invoices print a "PRODUCT CONFIGURATION
       ITEM" header carrying a material code and nothing else.

    `names` are the names the DOCUMENT itself carries, in the order they should be tried -
    never a computed one, which does not exist yet while that document's rows are being
    written (see names_the_same_company's own note).
    """
    from app.core.config import get_settings

    names = [n for n in names if str(n or "").strip()]
    if not names:
        return False
    if rules and any(names_the_same_company(n, getattr(r, "consignee_key", "") or "")
                     for n in names for r in rules):
        return True
    listed = [p.strip() for p in
              (getattr(get_settings(), "unpriced_lines_not_products", "") or "").split(",")
              if p.strip()]
    return any(names_the_same_company(n, who) for n in names for who in listed)
