"""Finance > Expenses (16 Dec 2026): Cargora's own money going out, next to the invoices and payments coming in.

- ExpenseCategory: Salary, AI cost, Servers & cloud, ... - editable; kinds "salary", "ai", "ai_sit" are those the
  system itself writes to (salary payments, the monthly AI cost of production and of our test server).
- Expense: one payment out, counted on the day it was PAID (paid_on). amount is before GST; gst_amount the
  GST on the bill (input credit, kept apart); total = amount + gst_amount. status "pending" = a repeating
  expense added for this month, waiting for Finance to confirm it was paid; only "paid" rows count.
  source: manual | recurring | ai | ai_sit | salary.
- RecurringExpense: rent, servers, subscriptions - added (as pending) on day_of_month every `every_months` months,
  counted from start_month.
- Staff + salary: one Expense (category Salary) per person per month, with the deductions in `salary`.
- FinanceCash: the bank balance Finance types in, for the runway.
- FinanceIncome (22 Dec 2026): one-off income typed in by Finance - from any customer, a Cargora customer or not
  (the name is typed). Counted on the day it was received; amount before GST, total = amount + gst_amount.
Visible to SaaS Finance and Super Admin only (salaries included, by the owner's decision).
"""
from datetime import date

from sqlalchemy import JSON, Boolean, Date, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

CATEGORY_KINDS = ("salary", "ai", "ai_sit", "other")
SOURCES = ("manual", "recurring", "ai", "ai_sit", "salary")
STATUSES = ("paid", "pending")
PAYMENT_MODES = ("bank", "card", "upi", "cash", "other")


class ExpenseCategory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "expense_categories"

    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="other")
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Expense(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "expenses"

    paid_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    category_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    payee: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gst_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payment_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="bank")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="paid", index=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")
    month: Mapped[str] = mapped_column(String(7), nullable=False, default="", index=True)   # YYYY-MM it is for
    recurring_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    staff_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    salary: Mapped[dict | None] = mapped_column(JSON, nullable=True)        # gross, pf, esi, tds, pt, other, net
    bill_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    bill_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class RecurringExpense(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "recurring_expenses"

    category_id: Mapped[str] = mapped_column(String(36), nullable=False)
    payee: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gst_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payment_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="bank")
    day_of_month: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    start_month: Mapped[str] = mapped_column(String(7), nullable=False)          # YYYY-MM, first month added
    every_months: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")   # 1, 3, 6, 12, 36
    # Payment Reminders (31 Dec 2026): an EMI ends by itself after `times` payments (NULL = until stopped); a laptop
    # also says who has it (empty = spare). A laptop with amount 0 is paid for already: no reminder.
    times: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_laptop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    person: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Staff(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "finance_staff"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role_title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    monthly_gross: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    joined_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class FinanceCash(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "finance_cash"
    __table_args__ = (UniqueConstraint("key", name="uq_finance_cash_key"),)

    key: Mapped[str] = mapped_column(String(20), nullable=False, default="bank")
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class FinanceIncome(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "finance_income"

    received_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gst_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payment_mode: Mapped[str] = mapped_column(String(10), nullable=False, default="bank")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(255), nullable=False, default="")
