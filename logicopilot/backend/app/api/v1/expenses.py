"""Finance > Income & Expense (16 Dec 2026; income 22 Dec) - Cargora's own spending and one-off income. SaaS Finance and Super Admin only (salaries too).

GET    /expenses                      the expenses (adds the month's repeating ones and the AI cost first)
POST   /expenses                      add one; PATCH /expenses/{id} change; DELETE /expenses/{id} remove
POST   /expenses/{id}/paid            confirm a pending (repeating) expense as paid
POST   /expenses/{id}/bill            attach the bill (PDF / image); GET /expenses/{id}/bill opens it
GET    /expenses/categories           categories; POST add; PATCH /expenses/categories/{id} rename / switch off
GET    /expenses/recurring            repeating expenses; POST add; PATCH /expenses/recurring/{id} change / stop
GET    /expenses/due/list             Payment Reminders: what is to be paid, soonest first; POST /expenses/due/made records one
GET    /expenses/staff?month=         staff with that month's salary; POST add; PATCH change
POST   /expenses/staff/{id}/salary    record a month's salary (gross, deductions, net)
GET    /expenses/income/list?from_month=&to_month=   one-off income typed in; POST add; PATCH / DELETE /{id}
GET    /expenses/report?from=&to=     P&L by month, by category, runway, profit per customer
PUT    /expenses/cash                 the bank balance, for the runway
GET    /expenses/export?from=&to=     Excel for the CA
Logic: app/core/expenses.py.
"""
import io
import time
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core import expenses as ex
from app.core.config import get_settings
from app.core.deps import get_db, require_role
from app.models.expense import PAYMENT_MODES, Expense, ExpenseCategory, FinanceCash, FinanceIncome, RecurringExpense, Staff
from app.models.user import SAAS_FINANCE, SUPER_ADMIN, User

router = APIRouter(prefix="/expenses", tags=["expenses"])
_finance = require_role(SUPER_ADMIN, SAAS_FINANCE)
BILL_MAX = 10 * 1024 * 1024
BILL_KINDS = {b"%PDF": "pdf", b"\x89PNG": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}


def _who(u: User) -> str:
    return (getattr(u, "full_name", None) or getattr(u, "name", None) or u.email or "")[:255]


def _month(v: str | None, default: str) -> str:
    v = (v or "").strip()[:7]
    if len(v) == 7 and v[4] == "-" and v[:4].isdigit() and v[5:].isdigit() and 1 <= int(v[5:]) <= 12:
        return v
    return default


def _mode(v: str) -> str:
    if v not in PAYMENT_MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Paid by must be one of {', '.join(PAYMENT_MODES)}")
    return v


def _cat(db: Session, cid: str) -> ExpenseCategory:
    c = db.get(ExpenseCategory, cid)
    if c is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick a category")
    return c


def _out(e: Expense, cats: dict, staff: dict) -> dict:
    return {"id": e.id, "paid_on": e.paid_on.isoformat(), "month": e.month or ex.ym(e.paid_on),
            "category_id": e.category_id, "category": cats.get(e.category_id, "?"), "payee": e.payee,
            "description": e.description, "amount": e.amount, "gst_amount": e.gst_amount, "total": e.total,
            "payment_mode": e.payment_mode, "status": e.status, "source": e.source, "staff_id": e.staff_id,
            "staff": staff.get(e.staff_id or "", ""), "salary": e.salary, "has_bill": bool(e.bill_path),
            "bill_name": e.bill_name, "note": e.note, "created_by": e.created_by}


# --- expenses -----------------------------------------------------------------------------------------------

@router.get("")
def list_expenses(from_month: str = "", to_month: str = "", category_id: str = "", status_: str = "", q: str = "",
                  page: int = 1, page_size: int = 50, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """The expenses paid (or pending) in the months chosen, newest first. Adds the month's repeating expenses
    (pending) and the AI cost first. status_: paid | pending."""
    ex.ensure_categories(db)
    ex.sync_recurring(db)
    ex.sync_ai_cost(db)
    today = ex.ym(date.today())
    frm, to = _month(from_month, today), _month(to_month, today)
    start, end = ex.month_days(frm)[0], ex.month_days(to)[1]
    query = db.query(Expense).filter(Expense.status != "skipped",
                                     or_(Expense.status == "pending", Expense.paid_on.between(start, end)))
    if status_ in ("paid", "pending"):
        query = query.filter(Expense.status == status_)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Expense.payee.ilike(like), Expense.description.ilike(like), Expense.note.ilike(like)))
    # The page shows one line per category first; its expenses open on a click. Spent = paid only, as in the summary.
    groups: dict[str, dict] = {}
    for cid, st, amount, gst in query.with_entities(Expense.category_id, Expense.status, Expense.amount, Expense.gst_amount):
        g = groups.setdefault(cid, {"id": cid, "count": 0, "pending": 0, "amount": 0.0, "gst": 0.0, "pending_amount": 0.0})
        if st == "pending":
            g["pending"] += 1
            g["pending_amount"] += amount + gst
        else:
            g["count"] += 1
            g["amount"] += amount
            g["gst"] += gst
    if category_id:
        query = query.filter(Expense.category_id == category_id)
    page, page_size = max(page, 1), min(max(page_size, 10), 200)
    total = query.count()
    rows = query.order_by(Expense.status.desc(), Expense.paid_on.desc(), Expense.created_at.desc()) \
        .offset((page - 1) * page_size).limit(page_size).all()
    paid = query.filter(Expense.status == "paid").with_entities(Expense.amount, Expense.gst_amount).all()
    pending = db.query(Expense).filter(Expense.status == "pending").count()
    cats = dict(db.query(ExpenseCategory.id, ExpenseCategory.name))
    staff = dict(db.query(Staff.id, Staff.name))
    return {"total": total, "page": page, "page_size": page_size, "from": frm, "to": to,
            "summary": {"spent": round(sum(a for a, _ in paid), 2), "gst": round(sum(g for _, g in paid), 2),
                        "count": len(paid), "pending": pending},
            "categories": sorted(({**g, "name": cats.get(g["id"], "?"),
                                   **{k: round(g[k], 2) for k in ("amount", "gst", "pending_amount")}} for g in groups.values()),
                                 key=lambda g: (-g["amount"], g["name"])),
            "rows": [_out(e, cats, staff) for e in rows]}


class ExpenseIn(BaseModel):
    paid_on: date
    category_id: str
    payee: str = Field(default="", max_length=255)
    description: str = Field(default="", max_length=500)
    amount: float = Field(ge=0)
    gst_amount: float = Field(default=0, ge=0)
    payment_mode: str = "bank"
    note: str = Field(default="", max_length=2000)


@router.post("", status_code=201)
def add_expense(body: ExpenseIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    c = _cat(db, body.category_id)
    if c.kind == "salary":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Salaries are recorded under Salaries.")
    e = Expense(paid_on=body.paid_on, category_id=c.id, payee=body.payee.strip(), description=body.description.strip(),
                amount=round(body.amount, 2), gst_amount=round(body.gst_amount, 2),
                total=round(body.amount + body.gst_amount, 2), payment_mode=_mode(body.payment_mode), status="paid",
                source="manual", month=ex.ym(body.paid_on), note=body.note.strip(), created_by=_who(user))
    db.add(e)
    db.commit()
    return {"id": e.id}


def _expense(db: Session, eid: str) -> Expense:
    e = db.get(Expense, eid)
    if e is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return e


@router.patch("/{eid}")
def change_expense(eid: str, body: ExpenseIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    e = _expense(db, eid)
    if e.source in (*ex.AI_SOURCES, "salary"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="The AI cost is added by itself; a salary is changed under Salaries.")
    c = _cat(db, body.category_id)
    e.paid_on, e.category_id, e.payee, e.description = body.paid_on, c.id, body.payee.strip(), body.description.strip()
    e.amount, e.gst_amount, e.total = round(body.amount, 2), round(body.gst_amount, 2), round(body.amount + body.gst_amount, 2)
    e.payment_mode, e.note = _mode(body.payment_mode), body.note.strip()
    if e.source == "manual":
        e.month = ex.ym(body.paid_on)
    db.commit()
    return {"ok": True}


class PaidIn(BaseModel):
    paid_on: date | None = None
    amount: float | None = Field(default=None, ge=0)


@router.post("/{eid}/paid")
def confirm_paid(eid: str, body: PaidIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """A pending repeating expense was paid (on this day, for this amount if it changed)."""
    e = _expense(db, eid)
    if body.paid_on:
        e.paid_on = body.paid_on
    if body.amount is not None:
        e.amount = round(body.amount, 2)
        e.total = round(e.amount + e.gst_amount, 2)
    e.status = "paid"
    db.commit()
    return {"ok": True}


@router.delete("/{eid}")
def delete_expense(eid: str, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """Remove a wrong entry. The AI cost cannot be removed (it is added again from API Cost & Usage); a pending
    repeating expense removed is not added again for that month - it is kept as "skipped"."""
    e = _expense(db, eid)
    if e.source in ex.AI_SOURCES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The AI cost is added by itself and cannot be removed.")
    if e.source == "recurring":
        e.status, e.amount, e.gst_amount, e.total = "skipped", 0.0, 0.0, 0.0
    else:
        _remove_bill(e)
        db.delete(e)
    db.commit()
    return {"ok": True}


def _bills_dir() -> Path:
    d = Path(get_settings().uploads_dir) / "expense_bills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _remove_bill(e: Expense) -> None:
    if e.bill_path:
        try:
            (Path(get_settings().uploads_dir) / e.bill_path).unlink(missing_ok=True)
        except OSError:
            pass


@router.post("/{eid}/bill")
def upload_bill(eid: str, file: UploadFile = File(...), db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """Attach the bill: PDF, PNG, JPG or WEBP, 10 MB at most. Replaces the one before."""
    e = _expense(db, eid)
    content = file.file.read(BILL_MAX + 1)
    if not content:
        raise HTTPException(status_code=422, detail="That file is empty.")
    if len(content) > BILL_MAX:
        raise HTTPException(status_code=413, detail="The bill must be 10 MB or smaller.")
    kind = next((k for sig, k in BILL_KINDS.items() if content.startswith(sig)), None)
    if kind is None:
        raise HTTPException(status_code=422, detail="Upload a PDF, PNG, JPG or WEBP file.")
    _remove_bill(e)
    rel = f"expense_bills/{e.id}-{int(time.time() * 1000)}.{kind}"
    _bills_dir()
    (Path(get_settings().uploads_dir) / rel).write_bytes(content)
    e.bill_path, e.bill_name = rel, (file.filename or f"bill.{kind}")[:255]
    db.commit()
    return {"ok": True, "bill_name": e.bill_name}


@router.get("/{eid}/bill")
def open_bill(eid: str, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> FileResponse:
    e = _expense(db, eid)
    path = Path(get_settings().uploads_dir) / e.bill_path if e.bill_path else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No bill attached")
    media = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[path.suffix[1:]]
    return FileResponse(path, media_type=media, filename=e.bill_name or path.name, content_disposition_type="inline")


# --- categories ---------------------------------------------------------------------------------------------

class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    active: bool = True


@router.get("/categories/list")
def list_categories(db: Session = Depends(get_db), _u: User = Depends(_finance)) -> list[dict]:
    ex.ensure_categories(db)
    return [{"id": c.id, "name": c.name, "kind": c.kind, "active": c.active}
            for c in db.query(ExpenseCategory).order_by(ExpenseCategory.sort, ExpenseCategory.name)]


@router.post("/categories/list", status_code=201)
def add_category(body: CategoryIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    name = " ".join(body.name.split())
    if db.query(ExpenseCategory.id).filter(ExpenseCategory.name.ilike(name)).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That category is there already.")
    c = ExpenseCategory(name=name, kind="other", sort=500, active=True)
    db.add(c)
    db.commit()
    return {"id": c.id}


@router.patch("/categories/list/{cid}")
def change_category(cid: str, body: CategoryIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    c = _cat(db, cid)
    name = " ".join(body.name.split())
    if db.query(ExpenseCategory.id).filter(ExpenseCategory.name.ilike(name), ExpenseCategory.id != cid).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That category is there already.")
    if c.kind in ex.AUTO_CATEGORY_NAMES and not body.active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Salary and the AI cost are always on.")
    c.name, c.active = name, body.active
    db.commit()
    return {"ok": True}


# --- repeating ----------------------------------------------------------------------------------------------

class RecurringIn(BaseModel):
    category_id: str
    payee: str = Field(default="", max_length=255)
    description: str = Field(default="", max_length=500)
    amount: float = Field(ge=0)
    gst_amount: float = Field(default=0, ge=0)
    payment_mode: str = "bank"
    day_of_month: int = Field(default=1, ge=1, le=31)
    start_month: str = ""
    every_months: int = 1
    payments_left: int | None = Field(default=None, ge=0, le=600)     # an EMI: ends by itself; None = until stopped
    is_laptop: bool = False
    person: str = Field(default="", max_length=120)                   # who has the laptop; empty = spare
    active: bool = True


def _every(n: int) -> int:
    if n not in ex.REPEAT_EVERY:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Pick monthly, 3 months, 6 months, 1 year or 3 years")
    return n


def _recurring_out(r: RecurringExpense, cats: dict, added: set[str]) -> dict:
    month = ex.next_due_month(r, added)
    return {"id": r.id, "category_id": r.category_id, "category": cats.get(r.category_id, "?"), "payee": r.payee,
            "description": r.description, "amount": r.amount, "gst_amount": r.gst_amount, "payment_mode": r.payment_mode,
            "day_of_month": r.day_of_month, "start_month": r.start_month, "every_months": r.every_months or 1,
            "next_month": month,
            "next_due": ex.due_day(month, r.day_of_month).isoformat() if month else None, "is_laptop": r.is_laptop, "person": r.person,
            "payments_left": None if r.times is None else max(r.times - len(added), 0), "active": r.active}


@router.get("/recurring/list")
def list_recurring(db: Session = Depends(get_db), _u: User = Depends(_finance)) -> list[dict]:
    cats = dict(db.query(ExpenseCategory.id, ExpenseCategory.name))
    added = ex.added_months(db)
    return [_recurring_out(r, cats, added.get(r.id, set())) for r in db.query(RecurringExpense).order_by(RecurringExpense.active.desc(),
                                                                                  RecurringExpense.day_of_month)]


@router.post("/recurring/list", status_code=201)
def add_recurring(body: RecurringIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    c = _cat(db, body.category_id)
    if c.kind in ex.AUTO_CATEGORY_NAMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Salary and the AI cost are added by themselves.")
    r = RecurringExpense(category_id=c.id, payee=body.payee.strip(), description=body.description.strip(),
                         amount=round(body.amount, 2), gst_amount=round(body.gst_amount, 2),
                         payment_mode=_mode(body.payment_mode), day_of_month=body.day_of_month,
                         start_month=_month(body.start_month, ex.ym(date.today())),
                         every_months=_every(body.every_months), active=body.active, times=body.payments_left,
                         is_laptop=body.is_laptop, person=" ".join(body.person.split()))
    db.add(r)
    db.commit()
    ex.sync_recurring(db)
    return {"id": r.id}


@router.patch("/recurring/list/{rid}")
def change_recurring(rid: str, body: RecurringIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """Change it (from the next month added) or stop it (active false). Months already added stay as they are.
    start_month here = the next month it is due, so a new plan (3 months -> 1 year) counts from the right month."""
    r = db.get(RecurringExpense, rid)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    c = _cat(db, body.category_id)
    added = ex.added_months(db).get(r.id, set())
    start = _month(body.start_month, r.start_month)
    if start != r.start_month:
        last = max(added, default="")
        if start <= last:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"{last} is under Expenses already - pick a later month for the next one")
        r.start_month = start
    r.category_id, r.payee, r.description = c.id, body.payee.strip(), body.description.strip()
    r.amount, r.gst_amount, r.payment_mode = round(body.amount, 2), round(body.gst_amount, 2), _mode(body.payment_mode)
    r.times = None if body.payments_left is None else body.payments_left + len(added)
    r.is_laptop, r.person = body.is_laptop, " ".join(body.person.split())
    r.day_of_month, r.every_months, r.active = body.day_of_month, _every(body.every_months), body.active
    db.commit()
    return {"ok": True}


# --- payment reminders ----------------------------------------------------------------------------------------

@router.get("/due/list")
def list_due(db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """Everything to be paid, soonest first (when: overdue | today | week | month | later), and the names a laptop
    can be given to."""
    ex.sync_recurring(db)
    names = {n for (n,) in db.query(Staff.name).filter(Staff.active.is_(True))} | {
        p for (p,) in db.query(RecurringExpense.person).filter(RecurringExpense.is_laptop.is_(True)) if p}
    return {"rows": ex.payments_due(db), "people": sorted(names)}


class MadeIn(BaseModel):
    recurring_id: str
    month: str
    paid_on: date
    amount: float = Field(ge=0)
    gst_amount: float = Field(default=0, ge=0)


@router.post("/due/made")
def made_payment(body: MadeIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    """This payment was made: it becomes a paid expense. It can be paid before it is due; never twice."""
    r = db.query(RecurringExpense).filter(RecurringExpense.id == body.recurring_id).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    e = db.query(Expense).filter(Expense.recurring_id == r.id, Expense.month == body.month).first()
    if e is None:
        if body.month != ex.next_due_month(r, ex.added_months(db).get(r.id, set())):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That is not the next payment - load the page again")
        e = ex.expense_of(r, body.month)
        db.add(e)
    elif e.status != "pending":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That payment is recorded already")
    e.paid_on, e.status, e.created_by = body.paid_on, "paid", _who(user)
    e.amount, e.gst_amount = round(body.amount, 2), round(body.gst_amount, 2)
    e.total = round(e.amount + e.gst_amount, 2)
    db.commit()
    return {"ok": True}


# --- staff and salary -----------------------------------------------------------------------------------------

class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    role_title: str = Field(default="", max_length=120)
    monthly_gross: float = Field(default=0, ge=0)
    joined_on: date | None = None
    active: bool = True
    note: str = Field(default="", max_length=500)


@router.get("/staff/list")
def list_staff(month: str = "", db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """Staff, each with the salary recorded for `month` (default this month)."""
    m = _month(month, ex.ym(date.today()))
    paid = {e.staff_id: e for e in db.query(Expense).filter(Expense.source == "salary", Expense.month == m)}
    rows = []
    for s in db.query(Staff).order_by(Staff.active.desc(), Staff.name):
        e = paid.get(s.id)
        rows.append({"id": s.id, "name": s.name, "role_title": s.role_title, "monthly_gross": s.monthly_gross,
                     "joined_on": s.joined_on.isoformat() if s.joined_on else None, "active": s.active, "note": s.note,
                     "salary": ({"expense_id": e.id, "paid_on": e.paid_on.isoformat(), "payment_mode": e.payment_mode,
                                 **(e.salary or {})} if e else None)})
    return {"month": m, "rows": rows,
            "summary": {"staff": sum(1 for s in rows if s["active"]), "paid": len(paid),
                        "gross": round(sum(e.amount for e in paid.values()), 2),
                        "net": round(sum((e.salary or {}).get("net", 0) for e in paid.values()), 2)}}


@router.post("/staff/list", status_code=201)
def add_staff(body: StaffIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    s = Staff(name=" ".join(body.name.split()), role_title=body.role_title.strip(), monthly_gross=round(body.monthly_gross, 2),
              joined_on=body.joined_on, active=body.active, note=body.note.strip())
    db.add(s)
    db.commit()
    return {"id": s.id}


@router.patch("/staff/list/{sid}")
def change_staff(sid: str, body: StaffIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    s = db.get(Staff, sid)
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    s.name, s.role_title, s.monthly_gross = " ".join(body.name.split()), body.role_title.strip(), round(body.monthly_gross, 2)
    s.joined_on, s.active, s.note = body.joined_on, body.active, body.note.strip()
    db.commit()
    return {"ok": True}


class SalaryIn(BaseModel):
    month: str
    gross: float = Field(ge=0)
    pf: float = Field(default=0, ge=0)
    esi: float = Field(default=0, ge=0)
    tds: float = Field(default=0, ge=0)
    pt: float = Field(default=0, ge=0)
    other: float = Field(default=0, ge=0)
    paid_on: date
    payment_mode: str = "bank"
    note: str = Field(default="", max_length=500)


@router.post("/staff/list/{sid}/salary")
def record_salary(sid: str, body: SalaryIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    """Record (or correct) one person's salary for one month."""
    s = db.get(Staff, sid)
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        e = ex.pay_salary(db, s, _month(body.month, ex.ym(body.paid_on)), gross=body.gross,
                          deductions=body.model_dump(include={"pf", "esi", "tds", "pt", "other"}), paid_on=body.paid_on,
                          payment_mode=_mode(body.payment_mode), note=body.note.strip(), by=_who(user))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"ok": True, "expense_id": e.id, "net": e.salary["net"]}


# --- income (one-off, typed in) ------------------------------------------------------------------------------

class IncomeIn(BaseModel):
    received_on: date
    customer: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=500)
    amount: float = Field(gt=0)
    gst_amount: float = Field(default=0, ge=0)
    payment_mode: str = "bank"
    note: str = Field(default="", max_length=2000)


def _income_out(r: FinanceIncome) -> dict:
    return {"id": r.id, "received_on": r.received_on.isoformat(), "customer": r.customer, "description": r.description,
            "amount": r.amount, "gst_amount": r.gst_amount, "total": r.total, "payment_mode": r.payment_mode,
            "note": r.note, "created_by": r.created_by}


def _income_set(r: FinanceIncome, body: IncomeIn) -> None:
    r.received_on, r.customer, r.description = body.received_on, body.customer.strip(), body.description.strip()
    r.amount, r.gst_amount = round(body.amount, 2), round(body.gst_amount, 2)
    r.total, r.payment_mode, r.note = round(body.amount + body.gst_amount, 2), _mode(body.payment_mode), body.note


@router.get("/income/list")
def list_income(from_month: str = "", to_month: str = "", db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """One-off income received in the months chosen (default this month), newest first."""
    today = ex.ym(date.today())
    frm, to = _month(from_month, today), _month(to_month, today)
    start, end = ex.month_days(frm)[0], ex.month_days(to)[1]
    rows = db.query(FinanceIncome).filter(FinanceIncome.received_on.between(start, end)) \
        .order_by(FinanceIncome.received_on.desc(), FinanceIncome.created_at.desc()).all()
    return {"from": frm, "to": to, "rows": [_income_out(r) for r in rows],
            "summary": {"count": len(rows), "amount": round(sum(r.amount for r in rows), 2),
                        "gst": round(sum(r.gst_amount for r in rows), 2), "total": round(sum(r.total for r in rows), 2)}}


@router.post("/income/list", status_code=201)
def add_income(body: IncomeIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    r = FinanceIncome(created_by=_who(user))
    _income_set(r, body)
    db.add(r)
    db.commit()
    return {"id": r.id}


def _income(db: Session, iid: str) -> FinanceIncome:
    r = db.get(FinanceIncome, iid)
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Income not found")
    return r


@router.patch("/income/list/{iid}")
def change_income(iid: str, body: IncomeIn, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    _income_set(_income(db, iid), body)
    db.commit()
    return {"ok": True}


@router.delete("/income/list/{iid}")
def delete_income(iid: str, db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    db.delete(_income(db, iid))
    db.commit()
    return {"ok": True}


# --- reports ------------------------------------------------------------------------------------------------

def _range(from_month: str, to_month: str) -> tuple[str, str]:
    today = ex.ym(date.today())
    to = _month(to_month, today)
    frm = _month(from_month, ex.add_months(to, -11))
    if frm > to:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="From is after To")
    return frm, to


@router.get("/report/pnl")
def pnl(from_month: str = "", to_month: str = "", db: Session = Depends(get_db), _u: User = Depends(_finance)) -> dict:
    """P&L month by month (default the last 12 months), spend by category, runway, profit per customer."""
    ex.ensure_categories(db)
    ex.sync_ai_cost(db)
    frm, to = _range(from_month, to_month)
    out = ex.report(db, frm, to)
    out["customers"] = ex.customer_profit(db, frm, to)
    # This month has no invoice until the month ends: its usage so far (before GST), worked out live the same
    # way as Usage & Billing, so the Overview shows income before the invoice is raised. Not in the P&L rows.
    live, now = 0.0, date.today().replace(day=1)
    if frm <= ex.ym(now) <= to:
        from app.core.finance_aggregation import summarize_all_tenants
        live = sum(s.subtotal for s in summarize_all_tenants(db, now) if not s.is_finalized)
    out["totals"]["usage_live"] = round(live, 2)
    out["category_names"] = dict(db.query(ExpenseCategory.id, ExpenseCategory.name))
    return out


class CashIn(BaseModel):
    amount: float
    as_of: date


@router.put("/report/cash")
def set_cash(body: CashIn, db: Session = Depends(get_db), user: User = Depends(_finance)) -> dict:
    row = db.query(FinanceCash).filter(FinanceCash.key == "bank").first()
    if row is None:
        row = FinanceCash(key="bank")
        db.add(row)
    row.amount, row.as_of, row.updated_by = round(body.amount, 2), body.as_of, _who(user)
    db.commit()
    return {"ok": True}


@router.get("/report/export")
def export(from_month: str = "", to_month: str = "", db: Session = Depends(get_db), _u: User = Depends(_finance)):
    """Excel for the CA: P&L by month, by category, every expense (with GST), salaries, profit per customer."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    frm, to = _range(from_month, to_month)
    rep = ex.report(db, frm, to)
    cats = dict(db.query(ExpenseCategory.id, ExpenseCategory.name))
    staff = dict(db.query(Staff.id, Staff.name))
    wb = Workbook()

    def sheet(title: str, headers: list[str], rows: list[list], first: bool = False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append(r)
        for i, h in enumerate(headers):
            ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = max(12, min(40, len(h) + 4))

    sheet("P&L by month", ["Month", "Invoiced (before GST)", "Collected", "Spent (before GST)", "Profit"],
          [[r["month"], r["invoiced"], r["collected"], r["spent"], r["profit"]] for r in rep["months"]]
          + [["Total", rep["totals"]["invoiced"], rep["totals"]["collected"], rep["totals"]["spent"], rep["totals"]["profit"]]],
          first=True)
    sheet("By category", ["Category", "Spent (before GST)", "Share %"],
          [[c["name"], c["amount"], c["share"]] for c in rep["categories"]])
    start, end = ex.month_days(frm)[0], ex.month_days(to)[1]
    rows = db.query(Expense).filter(Expense.status == "paid", Expense.paid_on.between(start, end)).order_by(Expense.paid_on).all()
    sheet("Expenses", ["Paid on", "Category", "Payee", "Description", "Amount", "GST", "Total", "Paid by", "Source", "Bill", "Note"],
          [[e.paid_on, cats.get(e.category_id, "?"), e.payee, e.description, e.amount, e.gst_amount, e.total,
            e.payment_mode, e.source, e.bill_name, e.note] for e in rows])
    sheet("Other income", ["Received on", "Customer", "Description", "Amount", "GST", "Total", "Received by", "Note"],
          [[i.received_on, i.customer, i.description, i.amount, i.gst_amount, i.total, i.payment_mode, i.note]
           for i in db.query(FinanceIncome).filter(FinanceIncome.received_on.between(start, end)).order_by(FinanceIncome.received_on)])
    sheet("Salaries", ["Month", "Name", "Paid on", "Gross", "PF", "ESI", "TDS", "PT", "Other", "Net"],
          [[e.month, staff.get(e.staff_id or "", e.payee), e.paid_on] + [(e.salary or {}).get(k, 0) for k in
                                                                           ("gross", "pf", "esi", "tds", "pt", "other", "net")]
           for e in rows if e.source == "salary"])
    sheet("Profit per customer", ["Customer", "Invoiced (before GST)", "AI cost", "Pages", "Profit", "Margin %"],
          [[c["name"], c["invoiced"], c["ai_cost"], c["pages"], c["profit"], c["margin"]] for c in ex.customer_profit(db, frm, to)])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="cargora-expenses-{frm}-to-{to}.xlsx"'})

