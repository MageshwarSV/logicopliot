"""What a new customer needs before its first job, and how much of it is already in Cargora.

run(db, row) looks at the linked customer account and says, step by step, what is ready and what is
missing. READ ONLY: it counts what is there; it creates nothing, changes no customer and never opens
the customer's ERP. Steps only a person can judge (CONFIRM) are ready once they are confirmed.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.connected_mailbox import ConnectedMailbox
from app.models.custom_field import CustomField
from app.models.custom_field_reference import CustomFieldReferenceValue as Ref
from app.models.erp_branch_session import ErpBranchSession
from app.models.erp_script import ErpScript
from app.models.field_mark import FieldMark
from app.models.product_master import Product
from app.models.sales_onboarding import SalesOnboarding
from app.models.template_document import TemplateDocument
from app.models.template_group import TemplateGroup
from app.models.tenant import Tenant
from app.models.user import User

READY, MISSING, CONFIRM, NOT_NEEDED = "ready", "missing", "confirm", "not_needed"

# key, title, what to do today when it is missing
STEPS = (
    ("nda", "NDA signed", "Get the NDA signed, then enter its date."),
    ("erp_login", "ERP login", "Ask for a user made only for Cargora - a staff login would log that person out."),
    ("account", "Cargora account", "Super Admin creates the customer account; link it here."),
    ("templates", "Templates", "Copy the template of the same shipment type to this customer and make it live."),
    ("parties", "Importers and exporters", "Upload name, branch, address and GSTIN in ERP Master Data - Party."),
    ("quotations", "Quotations", "Add the ERP's quotation names and branches in the quotation master."),
    ("products", "Products, CTH and duty", "Load the ERP's item report in Product Master."),
    ("codes", "Port and customs house codes", "Load the lists: a copied template comes without them."),
    ("fixed_values", "Fixed values", "Check each fixed value: a copied template still has the other customer's (branch number, destination ...)."),
    ("robot", "ERP robot", "Set up this customer's ERP script and link it to the templates."),
    ("mailbox", "Mailbox", "Connect the mailbox the documents come to."),
    ("users", "Users", "Create the customer's logins."),
    ("test", "Test on old jobs", "Run about 20 finished jobs and compare them with what the ERP holds."),
)
TITLES = {k: (t, h) for k, t, h in STEPS}
CONFIRM_STEPS = ("fixed_values", "test")

PARTY_LABEL, QUOTATION_LABEL = "erp branch address", "quotation name"
CODE_LISTS = (("shipment port code", "port codes"), ("customshousecode", "customs house codes"))


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _rows(db: Session, group_ids: list[str], label: str) -> dict[str, int]:
    """Active reference rows of the field with this label, per template (a custom field or a document box)."""
    out: dict[str, int] = {}
    cf = (db.query(CustomField.group_id, func.count(Ref.id)).join(Ref, Ref.custom_field_id == CustomField.id)
          .filter(CustomField.group_id.in_(group_ids), func.lower(CustomField.label_name) == label, Ref.is_active.is_(True))
          .group_by(CustomField.group_id))
    fm = (db.query(TemplateDocument.group_id, func.count(Ref.id)).join(FieldMark, FieldMark.document_id == TemplateDocument.id)
          .join(Ref, Ref.mark_id == FieldMark.id)
          .filter(TemplateDocument.group_id.in_(group_ids), func.lower(FieldMark.label_name) == label, Ref.is_active.is_(True))
          .group_by(TemplateDocument.group_id))
    for q in (cf, fm):
        for gid, n in q.all():
            out[gid] = out.get(gid, 0) + n
    return out


def _shared(db: Session, tenant_id: str, kind: str) -> int:
    return db.query(func.count(Ref.id)).filter(Ref.owner_tenant_id == tenant_id, Ref.party_kind == kind,
                                               Ref.is_active.is_(True)).scalar() or 0


def check(db: Session, row: SalesOnboarding) -> list[dict]:
    out: list[dict] = []

    def add(key: str, status: str, detail: str) -> None:
        out.append({"key": key, "status": status, "detail": detail})

    add("nda", READY if row.nda_signed_on else MISSING,
        f"Signed on {row.nda_signed_on.strftime('%d %b %Y')}" if row.nda_signed_on else "No date yet")
    has_login = bool(row.erp_url and row.erp_username and row.erp_password_encrypted)
    add("erp_login", READY if has_login else MISSING, "Saved. Not tried in the ERP yet" if has_login else "Not saved yet")

    tenant = db.get(Tenant, row.tenant_id) if row.tenant_id else None
    if tenant is None:
        add("account", MISSING, "No account linked")
        for key, _t, _h in STEPS[3:]:
            add(key, MISSING, "Needs the Cargora account first")
        return out
    add("account", READY if tenant.is_active else MISSING, tenant.name if tenant.is_active else f"{tenant.name} is switched off")

    groups = db.query(TemplateGroup).filter(TemplateGroup.tenant_id == tenant.id, TemplateGroup.status == "approved").all()
    wanted = [g for g in groups if g.mode in (row.streams or [])]
    no_template = [s for s in row.streams or [] if s not in {g.mode for g in wanted}]
    ids = [g.id for g in wanted]
    if not row.streams:
        add("templates", MISSING, "Pick the shipment types first")
    elif no_template:
        add("templates", MISSING, "No live template for " + ", ".join(no_template))
    else:
        add("templates", READY, _n(len(wanted), "live template"))

    parties = _shared(db, tenant.id, "address") + sum(_rows(db, ids, PARTY_LABEL).values())
    add("parties", READY if parties else MISSING, _n(parties, "branch", "branches") if parties else "None loaded")

    if "impex" in (row.erp or "").lower() and "eroyal" not in (row.erp or "").lower():
        quotations = _shared(db, tenant.id, "q_name") + sum(_rows(db, ids, QUOTATION_LABEL).values())
        add("quotations", READY if quotations else MISSING, _n(quotations, "quotation name") if quotations else "None loaded")
    else:
        add("quotations", NOT_NEEDED, "Only Live IMPEX asks for a quotation")

    products = db.query(func.count(Product.id)).filter(Product.tenant_id == tenant.id, Product.status == "active").scalar() or 0
    add("products", READY if products else MISSING, _n(products, "product") if products else "None loaded")

    if not ids:
        add("codes", MISSING, "Needs the templates first")
    else:
        imports, empty = [g for g in wanted if "Import" in (g.mode or "")], []      # export templates have no such lists
        for label, name in CODE_LISTS:
            have = _rows(db, ids, label)
            empty += [f"{name} in {g.name}" for g in imports if not have.get(g.id)]
        if not imports:
            add("codes", NOT_NEEDED, "Only import templates use these lists")
        else:
            add("codes", MISSING if empty else READY, "Empty: " + ", ".join(empty) if empty else "Loaded in every import template")

    done = row.confirmed or {}
    fixed = (db.query(func.count(CustomField.id)).filter(CustomField.group_id.in_(ids), CustomField.kind == "hardcoded",
                                                         func.coalesce(CustomField.hardcoded_value, "") != "").scalar() or 0) if ids else 0
    if not ids:
        add("fixed_values", MISSING, "Needs the templates first")
    else:
        add("fixed_values", READY if "fixed_values" in done else CONFIRM, f"{_n(fixed, 'fixed value')} in the templates")

    scripts = [s for s in db.query(ErpScript).filter(ErpScript.tenant_id == tenant.id, ErpScript.status == "ready").all()
               if not s.action_label]
    linked = {gid for s in scripts for gid in (s.template_ids or [])}
    unlinked = [g.name for g in wanted if g.id not in linked]
    branches = db.query(func.count(ErpBranchSession.id)).filter(ErpBranchSession.tenant_id == tenant.id,
                                                                ErpBranchSession.enabled.is_(True)).scalar() or 0
    if not ids:
        add("robot", MISSING, "Needs the templates first")
    elif unlinked:
        add("robot", MISSING, "No ready script for " + ", ".join(unlinked))
    else:
        add("robot", READY, f"Scripts ready, {_n(branches, 'branch login')} on")

    boxes = db.query(func.count(ConnectedMailbox.id)).filter(
        or_(ConnectedMailbox.tenant_id == tenant.id, ConnectedMailbox.group_id.in_(ids)), ConnectedMailbox.paused.is_(False)).scalar() or 0
    add("mailbox", READY if boxes else MISSING, _n(boxes, "mailbox", "mailboxes") + " on" if boxes else "None connected and on")

    users = db.query(func.count(User.id)).filter(User.tenant_id == tenant.id, User.is_active.is_(True)).scalar() or 0
    add("users", READY if users else MISSING, _n(users, "active user") if users else "No users yet")
    add("test", READY if "test" in done else CONFIRM, "Confirmed" if "test" in done else "Not done yet")
    return out


def run(db: Session, row: SalesOnboarding) -> None:
    """Check and keep the result on the row (the caller commits)."""
    row.steps = check(db, row)
    row.checked_at = datetime.now(timezone.utc)
