"""Finance > Expenses: the logic behind app/api/v1/expenses.py (16 Dec 2026).

- Categories start with a standard list (ensure_categories) and are editable.
- Repeating expenses (rent, servers, subscriptions) are added once a month as "pending" from their day of the
  month (sync_recurring); Finance confirms each as paid. Only paid expenses count anywhere.
- The AI cost is added by itself: one "ai" expense a month = the month's real OpenAI cost in rupees from
  Super Admin > API Cost & Usage (api_cost_daily), updated while the month runs (sync_ai_cost).
- Salary: one Salary expense per person per month with the deductions (pay_salary).
- Reports: month-by-month P&L (invoiced and collected vs spent, before GST), spend by category, the runway
  from the bank balance Finance types in, and profit per customer (revenue - its share of the AI cost, the
  day's cost split by each customer's pages).
Expenses count on the day they were PAID (the owner's choice: matches the bank).
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

DEFAULT_CATEGORIES = [
    ("Salary", "salary"), ("Page Processing Cost", "ai"), ("Servers & cloud", "other"), ("Software subscriptions", "other"),
    ("Office rent", "other"), ("Internet & phone", "other"), ("Travel", "other"), ("Marketing", "other"),
    ("CA / legal fees", "other"), ("Taxes & govt fees", "other"), ("Bank charges", "other"), ("Other", "other"),
]

# Written by the system itself: always on, and never typed by hand (ai_sit = our test server's own OpenAI account).
AUTO_CATEGORY_NAMES = {"salary": "Salary", "ai": "Page Processing Cost", "ai_sit": "R&D AI Cost"}
AI_SOURCES = ("ai", "ai_sit")
REPEAT_EVERY = (1, 3, 6, 12, 36)          # months between two payments of a repeating expense


def ym(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_days(month: str) -> tuple[date, date]:
    y, m = int(month[:4]), int(month[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def months(from_month: str, to_month: str) -> list[str]:
    y, m = int(from_month[:4]), int(from_month[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= to_month and len(out) < 240:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def add_months(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) - 1 + n
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def ensure_categories(db: Session) -> None:
    from app.models.expense import ExpenseCategory

    if db.query(ExpenseCategory.id).first():
        return
    for i, (name, kind) in enumerate(DEFAULT_CATEGORIES):
        db.add(ExpenseCategory(name=name, kind=kind, sort=(i + 1) * 10))
    db.commit()


def category_of_kind(db: Session, kind: str):
    from app.models.expense import ExpenseCategory

    ensure_categories(db)
    row = db.query(ExpenseCategory).filter(ExpenseCategory.kind == kind).order_by(ExpenseCategory.sort).first()
    if row is None:
        row = ExpenseCategory(name=AUTO_CATEGORY_NAMES[kind], kind=kind, sort=25 if kind == "ai_sit" else 5)
        db.add(row)
        db.flush()
    return row


def due_day(month: str, day: int) -> date:
    first, last = month_days(month)
    return first.replace(day=min(max(day, 1), last.day))


def added_months(db: Session) -> dict[str, set[str]]:
    """{repeating expense: its months that are under Expenses already}, paid, pending or skipped."""
    from app.models.expense import Expense

    out: dict[str, set[str]] = {}
    for rid, m in db.query(Expense.recurring_id, Expense.month).filter(Expense.recurring_id.isnot(None)):
        out.setdefault(rid, set()).add(m)
    return out


def next_due_month(r, added: set[str]) -> str:
    """The first month of this repeating expense that is not under Expenses yet; "" when nothing more is to be paid."""
    if (r.times is not None and len(added) >= r.times) or (r.is_laptop and r.amount + r.gst_amount <= 0):
        return ""
    last, m = max(added, default=""), r.start_month
    while m <= last:
        m = add_months(m, r.every_months or 1)
    return m


def expense_of(r, month: str, **values):
    """One payment of a repeating expense, as an Expense row."""
    from app.models.expense import Expense

    return Expense(**({"paid_on": due_day(month, r.day_of_month), "category_id": r.category_id, "payee": r.payee,
                       "description": r.description, "amount": r.amount, "gst_amount": r.gst_amount,
                       "total": round(r.amount + r.gst_amount, 2), "payment_mode": r.payment_mode, "status": "pending",
                       "source": "recurring", "month": month, "recurring_id": r.id, "created_by": "Repeating expense"} | values))


def sync_recurring(db: Session, today: date | None = None) -> int:
    """Add every repeating expense that is due by today as pending, once each (missed ones too). One paid every 3 months
    falls on its start month and each 3rd month after it. Returns how many."""
    from app.models.expense import RecurringExpense

    today = today or date.today()
    n, have = 0, added_months(db)
    for r in db.query(RecurringExpense).filter(RecurringExpense.active.is_(True)).all():
        added = have.setdefault(r.id, set())
        while (m := next_due_month(r, added)) and due_day(m, r.day_of_month) <= today:
            db.add(expense_of(r, m))
            added.add(m)
            n += 1
    if n:
        db.commit()
    return n


def payments_due(db: Session, today: date | None = None) -> list[dict]:
    """What is to be paid, soonest first: every repeating expense that came due and is not paid, and the next
    payment of each one after that."""
    from app.models.expense import Expense, ExpenseCategory, RecurringExpense

    today = today or date.today()
    have, cats = added_months(db), dict(db.query(ExpenseCategory.id, ExpenseCategory.name))
    recs = {r.id: r for r in db.query(RecurringExpense)}
    out = []

    def add(r, month: str, due: date, amount: float, gst: float) -> None:
        left = (due - today).days
        out.append({"recurring_id": r.id, "month": month, "due": due.isoformat(), "days_left": left, "payee": r.payee,
                    "description": r.description, "category": cats.get(r.category_id, "?"), "every_months": r.every_months or 1,
                    "amount": amount, "gst_amount": gst, "total": round(amount + gst, 2), "is_laptop": r.is_laptop,
                    "person": r.person, "payment_mode": r.payment_mode,
                    "when": "overdue" if left < 0 else "today" if left == 0 else "week" if left <= 7
                    else "month" if ym(due) == ym(today) else "later"})

    for e in db.query(Expense).filter(Expense.source == "recurring", Expense.status == "pending"):
        if e.recurring_id in recs:
            r = recs[e.recurring_id]
            add(r, e.month, due_day(e.month, r.day_of_month), e.amount, e.gst_amount)
    for r in recs.values():
        m = next_due_month(r, have.get(r.id, set())) if r.active else ""
        if m:
            add(r, m, due_day(m, r.day_of_month), r.amount, r.gst_amount)
    return sorted(out, key=lambda x: (x["due"], x["payee"]))


def _ai_day_cost(db: Session, start: date, end: date) -> list[tuple[date, float, float, float]]:
    """(day, rupees, dollars, rate) from the day's ACCOUNT TOTAL row only. The same money is also stored per
    OpenAI project, so adding every row counted it twice (found 31 Dec 2026)."""
    from app.models.api_cost import TOTAL_PROJECT, ApiCostDaily as C

    rows = db.query(C.usage_date, C.cost_inr, C.cost_usd, C.usd_inr_rate).filter(
        C.project_id == TOTAL_PROJECT, C.usage_date >= start, C.usage_date <= end)
    return [(d, float((inr if inr is not None else (usd or 0) * (rate or 0)) or 0), float(usd or 0), float(rate or 0))
            for d, inr, usd, rate in rows]


def ai_cost_by_month(db: Session, from_month: str, to_month: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for d, inr, _, _ in _ai_day_cost(db, month_days(from_month)[0], month_days(to_month)[1]):
        out[ym(d)] = out.get(ym(d), 0.0) + inr
    return out


def sync_ai_cost(db: Session, today: date | None = None, back: int = 2) -> None:
    """One paid expense per month for each OpenAI account, in rupees (this month and `back` before), kept up to date
    while the month runs: production's (API Cost & Usage) and, when its key is saved, SIT's (app/core/sit_ai_cost.py).
    A month with no cost gets none."""
    from app.core import sit_ai_cost
    from app.models.expense import Expense

    today = today or date.today()
    frm = add_months(ym(today), -back)
    for source, cost, where in (("ai", ai_cost_by_month(db, frm, ym(today)), "AI cost {} (from API Cost & Usage)"),
                                ("ai_sit", sit_ai_cost.by_month(db, frm, ym(today)), "AI cost of our test server (SIT) {}")):
        if source == "ai_sit" and not cost:
            continue                      # no SIT key: no empty category either
        cat = category_of_kind(db, source)
        for m in months(frm, ym(today)):
            amount = round(cost.get(m, 0.0), 2)
            row = db.query(Expense).filter(Expense.source == source, Expense.month == m).first()
            if amount <= 0:
                continue
            paid_on = min(month_days(m)[1], today)
            if row is None:
                db.add(Expense(paid_on=paid_on, category_id=cat.id, payee="OpenAI", description=where.format(m),
                               amount=amount, gst_amount=0.0, total=amount, payment_mode="card", status="paid",
                               source=source, month=m, created_by="AI cost (automatic)"))
            elif abs(row.amount - amount) > 0.005 or row.paid_on != paid_on:
                row.amount, row.total, row.paid_on = amount, amount, paid_on
    db.commit()


SALARY_PARTS = ("pf", "esi", "tds", "pt", "other")


def pay_salary(db: Session, staff, month: str, *, gross: float, deductions: dict, paid_on: date, payment_mode: str,
               note: str, by: str):
    """Record (or correct) one person's salary for one month: a Salary expense of the gross."""
    from app.models.expense import Expense

    parts = {k: round(float(deductions.get(k) or 0), 2) for k in SALARY_PARTS}
    net = round(gross - sum(parts.values()), 2)
    if net < 0:
        raise ValueError("The deductions are more than the gross salary.")
    row = db.query(Expense).filter(Expense.staff_id == staff.id, Expense.month == month, Expense.source == "salary").first()
    if row is None:
        row = Expense(staff_id=staff.id, month=month, source="salary", category_id=category_of_kind(db, "salary").id,
                      created_by=by)
        db.add(row)
    row.paid_on, row.payee, row.description = paid_on, staff.name, f"Salary {month} - {staff.role_title or staff.name}"
    row.amount, row.gst_amount, row.total = round(gross, 2), 0.0, round(gross, 2)
    row.payment_mode, row.status, row.note = payment_mode, "paid", note
    row.salary = {"gross": round(gross, 2), **parts, "net": net}
    db.commit()
    return row


# --- reports ------------------------------------------------------------------------------------------------

def _revenue(db: Session, from_month: str, to_month: str, by_source: dict[str, float] | None = None):
    """(invoiced before GST by month, collected incl. GST by month, invoiced before GST by tenant).
    by_source, when given, is filled with invoiced before GST per kind: usage (monthly) / other (manual invoices) /
    income (one-off income typed in under Income - counted on the day received, as invoiced and as collected),
    and the same per month under "usage:2026-11"."""
    src = by_source if by_source is not None else {}
    from app.models.invoice import Invoice
    from app.models.manual_invoice import ManualInvoice

    invoiced: dict[str, float] = {}
    collected: dict[str, float] = {}
    by_tenant: dict[str, float] = {}
    for tid, period, sub, total, status, paid_at in db.query(Invoice.tenant_id, Invoice.period_start, Invoice.subtotal,
                                                             Invoice.total_amount, Invoice.status, Invoice.paid_at):
        m = (period or "")[:7]
        if from_month <= m <= to_month and status != "cancelled":
            invoiced[m] = invoiced.get(m, 0.0) + float(sub or 0)
            by_tenant[tid] = by_tenant.get(tid, 0.0) + float(sub or 0)
            for k in ("usage", f"usage:{m}"):
                src[k] = src.get(k, 0.0) + float(sub or 0)
        pm = (paid_at or "")[:7]
        if status == "paid" and from_month <= pm <= to_month:
            collected[pm] = collected.get(pm, 0.0) + float(total or 0)
    for tid, inv_date, sub, total, status, paid_at in db.query(ManualInvoice.tenant_id, ManualInvoice.invoice_date,
                                                               ManualInvoice.subtotal, ManualInvoice.total_amount,
                                                               ManualInvoice.status, ManualInvoice.paid_at):
        if status in ("draft", "cancelled"):
            continue
        m = (inv_date or "")[:7]
        if from_month <= m <= to_month:
            invoiced[m] = invoiced.get(m, 0.0) + float(sub or 0)
            by_tenant[tid] = by_tenant.get(tid, 0.0) + float(sub or 0)
            for k in ("other", f"other:{m}"):
                src[k] = src.get(k, 0.0) + float(sub or 0)
        pm = (paid_at or "")[:7]
        if status == "paid" and from_month <= pm <= to_month:
            collected[pm] = collected.get(pm, 0.0) + float(total or 0)
    from app.models.expense import FinanceIncome

    start, end = month_days(from_month)[0], month_days(to_month)[1]
    for received_on, amount, total in db.query(FinanceIncome.received_on, FinanceIncome.amount, FinanceIncome.total).filter(
            FinanceIncome.received_on >= start, FinanceIncome.received_on <= end):
        m = ym(received_on)
        invoiced[m] = invoiced.get(m, 0.0) + float(amount or 0)
        collected[m] = collected.get(m, 0.0) + float(total or 0)
        for k in ("income", f"income:{m}"):
            src[k] = src.get(k, 0.0) + float(amount or 0)
    return invoiced, collected, by_tenant


def _spent(db: Session, from_month: str, to_month: str, counts: dict[str, int] | None = None):
    """Paid expenses (before GST) by month, by category id, and the GST paid on them.
    counts, when given, is filled with the number of paid expenses per category id."""
    n = counts if counts is not None else {}
    from app.models.expense import Expense

    start, end = month_days(from_month)[0], month_days(to_month)[1]
    by_month: dict[str, float] = {}
    by_cat: dict[str, float] = {}
    by_month_cat: dict[tuple[str, str], float] = {}
    gst = 0.0
    for paid_on, cat, amount, g in db.query(Expense.paid_on, Expense.category_id, Expense.amount, Expense.gst_amount).filter(
            Expense.status == "paid", Expense.paid_on >= start, Expense.paid_on <= end):
        m = ym(paid_on)
        by_month[m] = by_month.get(m, 0.0) + float(amount or 0)
        by_cat[cat] = by_cat.get(cat, 0.0) + float(amount or 0)
        n[cat] = n.get(cat, 0) + 1
        by_month_cat[(m, cat)] = by_month_cat.get((m, cat), 0.0) + float(amount or 0)
        gst += float(g or 0)
    return by_month, by_cat, by_month_cat, gst


def report(db: Session, from_month: str, to_month: str, today: date | None = None) -> dict:
    from app.models.expense import ExpenseCategory, FinanceCash

    today = today or date.today()
    by_source: dict[str, float] = {}
    counts: dict[str, int] = {}
    invoiced, collected, _ = _revenue(db, from_month, to_month, by_source)
    spent, by_cat, by_month_cat, gst = _spent(db, from_month, to_month, counts)
    cats = {c.id: c for c in db.query(ExpenseCategory).all()}
    rows = []
    for m in months(from_month, to_month):
        rows.append({"month": m, "invoiced": round(invoiced.get(m, 0.0), 2), "collected": round(collected.get(m, 0.0), 2),
                     "spent": round(spent.get(m, 0.0), 2), "profit": round(invoiced.get(m, 0.0) - spent.get(m, 0.0), 2),
                     **{k: round(by_source.get(f"{src}:{m}", 0.0), 2)
                        for k, src in (("invoiced_usage", "usage"), ("invoiced_other", "other"), ("income_manual", "income"))},
                     "by_category": {cid: round(v, 2) for (mm, cid), v in by_month_cat.items() if mm == m}})
    total_inv, total_spent = sum(invoiced.values()), sum(spent.values())
    categories = sorted(({"id": cid, "name": cats[cid].name if cid in cats else "?", "amount": round(v, 2),
                          "count": counts.get(cid, 0), "share": round(v * 100 / total_spent, 1) if total_spent else 0.0} for cid, v in by_cat.items()),
                        key=lambda x: -x["amount"])
    # runway: the bank balance / the average net burn of the last 3 full months
    last3 = months(add_months(ym(today), -3), add_months(ym(today), -1))
    inv3, col3, _ = _revenue(db, last3[0], last3[-1])
    sp3, *_ = _spent(db, last3[0], last3[-1])
    burn = round(max(0.0, (sum(sp3.values()) - sum(col3.values())) / 3), 2)
    cash = db.query(FinanceCash).filter(FinanceCash.key == "bank").first()
    runway = round(cash.amount / burn, 1) if cash and burn > 0 else None
    return {"from": from_month, "to": to_month, "months": rows,
            "totals": {"invoiced": round(total_inv, 2), "invoiced_usage": round(by_source.get("usage", 0.0), 2),
                       "invoiced_other": round(by_source.get("other", 0.0), 2),
                       "income_manual": round(by_source.get("income", 0.0), 2), "collected": round(sum(collected.values()), 2),
                       "spent": round(total_spent, 2), "profit": round(total_inv - total_spent, 2),
                       "gst_paid": round(gst, 2),
                       "margin": round((total_inv - total_spent) * 100 / total_inv, 1) if total_inv else None},
            "categories": categories,
            "runway": {"cash": cash.amount if cash else None, "as_of": cash.as_of.isoformat() if cash and cash.as_of else None,
                       "monthly_burn": burn, "burn_months": last3, "months": runway}}


def customer_profit(db: Session, from_month: str, to_month: str) -> list[dict]:
    """Each customer: invoiced (before GST) - its share of the AI cost (each day's cost, without our own
    tests, split by pages)."""
    from app.core.api_cost import test_spend
    from app.models.api_cost import ApiCostDailyCustomer
    from app.models.tenant import Tenant

    _, _, revenue = _revenue(db, from_month, to_month)
    start, end = month_days(from_month)[0], month_days(to_month)[1]
    tests: dict[str, float] = {}           # our own tests are Axiora's cost, no customer's
    for t in test_spend(db, start, end):
        tests[t["usage_date"]] = tests.get(t["usage_date"], 0.0) + t["amount_usd"]
    day_cost: dict[date, float] = {}
    for d, inr, usd, _ in _ai_day_cost(db, start, end):
        test = min(tests.get(d.isoformat(), 0.0), usd)
        day_cost[d] = inr * (1 - test / usd) if usd else inr
    pages: dict[date, dict[str, int]] = {}
    for d, tid, p in db.query(ApiCostDailyCustomer.usage_date, ApiCostDailyCustomer.tenant_id,
                              ApiCostDailyCustomer.pages_billed).filter(ApiCostDailyCustomer.usage_date >= start,
                                                                        ApiCostDailyCustomer.usage_date <= end):
        pages.setdefault(d, {})[tid] = pages.setdefault(d, {}).get(tid, 0) + int(p or 0)
    ai: dict[str, float] = {}
    tenant_pages: dict[str, int] = {}
    for d, cost in day_cost.items():
        per = pages.get(d) or {}
        total = sum(per.values())
        for tid, p in per.items():
            tenant_pages[tid] = tenant_pages.get(tid, 0) + p
            if total:
                ai[tid] = ai.get(tid, 0.0) + cost * p / total
    names = dict(db.query(Tenant.id, Tenant.name))
    out = []
    for tid in set(revenue) | set(ai):
        rev, cost = revenue.get(tid, 0.0), ai.get(tid, 0.0)
        out.append({"tenant_id": tid, "name": names.get(tid, "?"), "invoiced": round(rev, 2), "ai_cost": round(cost, 2),
                    "pages": tenant_pages.get(tid, 0), "profit": round(rev - cost, 2),
                    "margin": round((rev - cost) * 100 / rev, 1) if rev else None})
    return sorted(out, key=lambda x: -x["invoiced"])


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
