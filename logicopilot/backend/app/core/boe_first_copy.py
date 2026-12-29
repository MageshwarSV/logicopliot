"""BoE first copy -> Bond Documents (29 Dec 2026, 4S imp1@).

ICEGATE mails the customs broker "Electronic first copy of BoE for Bill of Entry No5473495Dt03122026" once a
Bill of Entry is assessed. The Bond Documents pack (app/core/bond_documents.py) of a warehoused import needs
what only that copy has: the WH B/E number and date, the BE's gross weight, box 6 "Value of goods U/r" = the
BE's TOT.ASS VAL and box 7 "Duty amount involved" = the BE's TOT. AMOUNT. Until now the operator typed them.

Read by OOC Copy Automation's own mailbox reading (app/core/ooc_copies.check: read-only, the mails stay unread;
only these first-copy mails are opened - pre-alerts and every other mail are never opened), when the mailbox's
first_copy_mode is not "off" (Super Admin, /ooc-copies/first-copies/mailboxes/{id}):

  1. BE number + date from the subject (as OOC does); the PDF - its text and its first pages as images - read
     by AI for the BE type, importer name + address + IEC, gross weight, TOT.ASS VAL, TOT. AMOUNT, warehouse
     code and the master / house bill numbers. Only copied, never worked out; a number that is not a number
     is dropped.
  2. Only a WAREHOUSE BE (type W) is for the pack; a home-consumption or ex-bond BE is left (not_warehouse).
  3. The ERP job: the ERP job register row with that BE number (read from the ERP's reports and Senthil's
     job-list / quotation robots); more than one: held (two_jobs). Its Cargora job: the register's link, the
     job that went into the ERP as that number, else the Cargora job whose house bill (the master only when
     there is no house) is on the BE. Not in the register yet: that house-bill job alone.
  4. The bonded warehouse (Master Data - Bonded Warehouses, 29 Dec 2026): the ERP job's IMPORTER and the
     importer's ERP BRANCH - the register's party branch, else the Cargora job's "ERP Importer Address /
     Branch Code" (never the quotation branch: that is who is billed) - must be one
     warehouse's customer / importer name and its "ERP branch" (bond_profiles.erp_branch: Foxconn Hon Hai
     "WH-7" = Sriperumbudur, "9" = Devanahalli; Yuzhan "ORAGADAM - BR-0" = B-04, "BR-SL - 1" = A-block;
     Flextronics "33" = Kancheepuram - each branch's Party Master address names the warehouse). Any other
     importer or branch: not_bond - only those warehouses' packs are filled. No branch known yet: the BE's
     own warehouse code, else the PIN of its importer address, when it names exactly one of the importer's
     warehouses; else no_branch (matched again). The BE's importer must be that warehouse's importer - its
     IEC when both have one, else the name (company-form words levelled, consignee_match_key). A warehouse
     found but no Cargora job: no_cargora_job (the pack is on Cargora jobs).
  5. watch: the row records what WOULD be filled. on: the boxes are filled on the job's pack - a box that is
     empty, or holds what this reader put there before; a value a person typed is kept (and listed).

One row per mail (mailbox + Message-ID). A no_job / no_branch / no_cargora_job copy is matched again for
REMATCH_DAYS without reading the mail again (the register is read a few times a day; the BE can reach it after
its first copy).
"""
from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic

logger = logging.getLogger(__name__)

REMATCH_DAYS = 10
REMATCH_EVERY_MIN = 30
MAX_PAGES_TEXT = 3
MAX_PAGES_IMAGE = 2
BY = "BoE first copy"

#: What is read off the BE (all strings, "" when not printed).
FIELDS = ("be_no", "be_date", "be_type", "port_code", "importer_name", "importer_address", "iec",
          "gross_weight", "packages", "total_assessable_value", "total_amount", "warehouse_code",
          "master_bill", "house_bill")

#: Bond Documents box (bond_documents.TYPED_FIELDS) <- what is read.
BOXES = {"be_no": "be_no", "be_date": "be_date", "gross_weight": "gross_weight",
         "assessable_value": "total_assessable_value", "duty_amount": "total_amount"}

_SYSTEM = (
    "You copy values off an Indian Customs Bill of Entry (the ICEGATE print of a BE - 'first copy'). "
    "Copy each value exactly as printed; never calculate, convert or guess. A value that is not printed is "
    "an empty string. Reply with JSON only, with exactly these keys:\n"
    '  "be_no": the BE No,\n'
    '  "be_date": the BE Date as printed,\n'
    '  "be_type": the BE Type code (H = home consumption, W = warehouse, X = ex-bond ...), the letter only,\n'
    '  "port_code": the Port Code (like INMAA4),\n'
    '  "importer_name": the importer\'s name from the IMPORTER NAME & ADDRESS box - the name only,\n'
    '  "importer_address": the address lines under that name, in one line,\n'
    '  "iec": the importer\'s IEC code,\n'
    '  "gross_weight": the gross weight (G.WT) in KGS, the number only,\n'
    '  "packages": the number of packages (PKG), the number only,\n'
    '  "total_assessable_value": the TOT.ASS VAL (total assessable value) of the whole BE, the number only,\n'
    '  "total_amount": the TOT. AMOUNT of the whole BE (the total amount, not one duty), the number only,\n'
    '  "warehouse_code": the warehouse code (WH CODE / WAREHOUSE CODE) when printed,\n'
    '  "master_bill": the MAWB NO (air) or MBL / MASTER BL NO (sea),\n'
    '  "house_bill": the HAWB NO (air) or HBL / HOUSE BL NO (sea).'
)

_NUM = re.compile(r"^\d+(\.\d+)?$")


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def number(value) -> str:
    """A printed amount / weight as a plain number ("1,23,456.00" -> "123456.00"); "" when it is not one."""
    s = re.sub(r"[,\s]", "", str(value or ""))
    s = re.sub(r"(?i)(KGS?|INR|RS\.?)$", "", s).strip(".")
    return s if _NUM.match(s) else ""


def be_date(value: str) -> str:
    """dd/mm/yyyy from "03122026", "03-12-2026", "03/12/2026", "03.12.2026"; "" otherwise."""
    d = re.sub(r"\D", "", str(value or ""))
    if len(d) == 8 and 1 <= int(d[:2]) <= 31 and 1 <= int(d[2:4]) <= 12:
        return f"{d[:2]}/{d[2:4]}/{d[4:]}"
    return ""


def clean(read: dict) -> dict:
    """What the AI gave, made safe to put on a customs form: every key there, numbers only where a number
    belongs, the BE type one letter."""
    out = {k: " ".join(str((read or {}).get(k) or "").split()) for k in FIELDS}
    for k in ("gross_weight", "total_assessable_value", "total_amount"):
        out[k] = number(out[k])
    out["packages"] = number(out["packages"])
    out["be_no"] = re.sub(r"\D", "", out["be_no"])
    out["be_date"] = be_date(out["be_date"])
    t = re.sub(r"[^A-Z]", "", out["be_type"].upper())
    out["be_type"] = t[:1] if t else ""
    out["port_code"] = _alnum(out["port_code"])[:10]
    return out


# --- reading the PDF --------------------------------------------------------------------------------------

def pdf_text_and_images(pdf: bytes) -> tuple[str, list[bytes]]:
    import fitz

    doc = fitz.open(stream=pdf, filetype="pdf")
    try:
        text = "\n".join(doc[i].get_text("text") for i in range(min(MAX_PAGES_TEXT, doc.page_count)))
        images = [doc[i].get_pixmap(dpi=160).tobytes("png") for i in range(min(MAX_PAGES_IMAGE, doc.page_count))]
    finally:
        doc.close()
    return text, images


def read_pdf(pdf: bytes, tenant_id: str | None = None) -> dict:
    """Everything FIELDS names, read off the BE PDF (its text and page images) by the vision model."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    text, images = pdf_text_and_images(pdf)
    settings = get_settings()
    model = settings.vision_engine_model
    content: list[dict] = [{"type": "text", "text": "The Bill of Entry's text (may be out of order - the page "
                            "images are the paper):\n" + text[:20000]}]
    for png in images:
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}})
    resp = create_chat_completion_with_retry(
        timeout=150, tenant_id=tenant_id, model=model,
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=1200),
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": _SYSTEM}, {"role": "user", "content": content}])
    return clean(json.loads(resp.choices[0].message.content or "{}"))


# --- the ERP job, its Cargora job, the importer and its warehouse ------------------------------------------

#: Copies matched again later: the BE, the importer's branch or the Cargora job can reach the register after.
WAITING = ("no_job", "no_branch", "no_cargora_job")


def _key(name: str) -> str:
    from app.core.returnable_defaults import consignee_match_key

    return consignee_match_key(name)


def _branch_key(text: str) -> str:
    from app.core.ooc_copies import branch_key

    return branch_key(text)


def erp_branches(profile) -> set[str]:
    """The importer's ERP branches this bonded warehouse is ("WH-7", "33 (33)" -> "33")."""
    return {b for b in (_branch_key(x) for x in re.split(r"[,;]", getattr(profile, "erp_branch", "") or "")) if b}


def _names_of(profile) -> set[str]:
    return {k for k in (_key(profile.consignee_key), _key(profile.importer_name)) if k}


def cargora_job(db: Session, tenant_id: str, reg):
    """The Cargora job of an ERP job register row: its link, else the job that went into the ERP as that number."""
    from app.core.erp_extension import cargora_job_for
    from app.models.job import Job

    j = db.get(Job, reg.cargora_job_id) if reg.cargora_job_id else None
    if j is not None and j.tenant_id == tenant_id:
        return j
    return cargora_job_for(db, tenant_id, reg.erp_job_no)


def _house_bill_jobs(db: Session, tenant_id: str, read: dict) -> list:
    from app.core.duplicate_hbl import _jobs_with, usable, without_masters
    from app.models.job import Job

    bills = {b for b in (usable(read.get("house_bill")), usable(read.get("master_bill"))) if b}
    if read.get("house_bill") and usable(read.get("house_bill")):
        bills = {usable(read.get("house_bill"))}
    found = _jobs_with(db, tenant_id, without_masters(bills), days=180) if bills else {}
    return db.query(Job).filter(Job.id.in_(list(found))).order_by(Job.created_at).all() if found else []


def find_job(db: Session, tenant_id: str, read: dict) -> dict:
    """{status, reason, reg, job, how}: the ERP job register row with this BE number and its Cargora job; not in
    the register yet, the Cargora job whose house bill is on the BE. status "" = found (job may be None)."""
    from app.core import ooc_copies as oc

    out = {"status": "", "reason": "", "reg": None, "job": None, "how": ""}
    regs = oc.find_jobs(db, tenant_id, read.get("be_no", ""), (read.get("be_date") or "").replace("/", "-"),
                        read.get("port_code", ""))
    if len(regs) > 1:
        out.update(status="two_jobs", reason=f"BE {read.get('be_no')} fits {len(regs)} ERP jobs ("
                   + ", ".join(r.erp_job_no for r in regs[:4]) + ") - held, nothing filled.")
        return out
    reg = regs[0] if regs else None
    job = cargora_job(db, tenant_id, reg) if reg is not None else None
    how = "register" if job is not None else ""
    if job is None:
        jobs = _house_bill_jobs(db, tenant_id, read)
        if len(jobs) > 1:
            out.update(status="two_jobs", reason=f"BE {read.get('be_no')} fits {len(jobs)} jobs ("
                       + ", ".join(j.reference for j in jobs[:4]) + ") - held, nothing filled.")
            return out
        job, how = (jobs[0], "house_bill") if jobs else (None, how or ("register" if reg is not None else ""))
    if reg is None and job is None:
        out.update(status="no_job", reason=f"No ERP job with BE {read.get('be_no')} in the ERP job register yet, and no "
                                           f"Cargora job with house bill {read.get('house_bill') or '-'}.")
        return out
    out.update(reg=reg, job=job, how=how)
    return out


def importer_and_branch(db: Session, reg, job) -> tuple[list[str], str, str]:
    """([the importer's names, best first], its ERP branch, where the branch came from): the ERP job register
    (the ERP's reports and the job-list robot), else the Cargora job's own "ERP Importer Address / Branch Code".
    Never the quotation branch: that is who is billed - Flextronics is billed at KANCHIPURAM while its bonded
    warehouse is importer branch 33 (production register, 29 Dec 2026)."""
    from app.core.returnable_defaults import job_branch, job_consignee

    names = [n for n in (" ".join(((reg.party_name if reg is not None else "") or "").split()),
                         job_consignee(db, job.id) if job is not None else "") if n]
    branch, src = "", ""
    if reg is not None and (reg.party_branch or "").strip():
        branch, src = reg.party_branch.strip(), "register"
    if not branch and job is not None:
        branch = job_branch(db, job.id)
        src = "job" if branch else ""
    return names, branch, src


def _by_be(mine: list, read: dict):
    """The one warehouse of `mine` the BE itself names: its warehouse code, else its importer address's PIN."""
    wh = _alnum(read.get("warehouse_code"))
    if wh:
        hits = {p.warehouse_code: p for p in mine if _alnum(p.warehouse_code) == wh}
        if len(hits) == 1:
            return next(iter(hits.values()))
    pins = set(re.findall(r"(?<!\d)\d{6}(?!\d)", read.get("importer_address") or ""))
    if pins:
        hits = {p.warehouse_code: p for p in mine
                if pins & set(re.findall(r"(?<!\d)\d{6}(?!\d)", p.warehouse_address or ""))}
        if len(hits) == 1:
            return next(iter(hits.values()))
    return None


def warehouse_for(db: Session, tenant_id: str, names: list[str], branch: str, read: dict) -> dict:
    """{status, reason, profile, mine, how}: the bonded warehouse of this importer at this ERP branch."""
    from app.models.bond_profile import BondProfile

    out = {"status": "", "reason": "", "profile": None, "mine": [], "how": ""}
    active = (db.query(BondProfile).filter(BondProfile.tenant_id == tenant_id, BondProfile.is_active.is_(True))
              .order_by(BondProfile.branch_label, BondProfile.warehouse_code).all())
    who = ""
    for n in names:
        mine = [p for p in active if _key(n) and _key(n) in _names_of(p)]
        if mine:
            out["mine"], who = mine, n
            break
    if not out["mine"]:
        out.update(status="not_bond", reason=f'"{names[0] if names else "(no importer)"}" has no bonded warehouse in '
                                              "Master Data - Bonded Warehouses.")
        return out
    mine = out["mine"]
    by_be = _by_be(mine, read)
    if branch:
        hits = {p.warehouse_code: p for p in mine if _branch_key(branch) in erp_branches(p)}
        if len(hits) > 1:
            out.update(status="not_bond", reason=f"{who} ERP branch {branch} is set on {len(hits)} bonded warehouses ("
                       + ", ".join(p.branch_label or p.warehouse_code for p in hits.values()) + ") - held.")
            return out
        if not hits:
            listed = dict.fromkeys(f"{p.branch_label or p.warehouse_code} = {p.erp_branch or 'no ERP branch set'}"
                                   for p in mine)
            out.update(status="not_bond", reason=f"{who} at ERP branch {branch} is not one of its bonded warehouses ("
                       + ", ".join(listed) + ").")
            return out
        p = next(iter(hits.values()))
        if by_be is not None and by_be.warehouse_code != p.warehouse_code and read.get("warehouse_code"):
            out.update(status="warehouse_differs",
                       reason=f"ERP branch {branch} is {p.branch_label or p.warehouse_code}, but the BE's warehouse code "
                              f"{read.get('warehouse_code')} is {by_be.branch_label or by_be.warehouse_code} - held.")
            return out
        out.update(profile=p, how=f"ERP branch {branch}")
        return out
    if by_be is not None:
        out.update(profile=by_be, how="the BE's warehouse code / address")
        return out
    out.update(status="no_branch", reason=f"{who}: the importer's ERP branch is not known yet (ERP job register, job) "
                                          "and the BE names none of its bonded warehouses - matched again later.")
    return out


def be_importer_check(read: dict, profile, names: list[str]) -> str:
    """"" when the BE's importer is this warehouse's importer (IEC when both have one, else the name), else why not."""
    iec, piec = _alnum(read.get("iec")), _alnum(profile.iec_no)
    if iec and piec:
        return "" if iec == piec else f"The BE's IEC {read.get('iec')} is not the IEC of {profile.importer_name or profile.consignee_key}."
    name = _key(read.get("importer_name"))
    if name and name in (_names_of(profile) | {_key(n) for n in names}):
        return ""
    return (f'The BE\'s importer "{read.get("importer_name") or "(not read)"}" is not '
            f'"{profile.importer_name or profile.consignee_key}".')


def plan_fill(job, read: dict, warehouse_code: str = "") -> tuple[dict, dict]:
    """({box: value to put}, {box: the value a person typed, kept}) for this job's pack."""
    bs = job.bond_state or {}
    state = dict(bs.get("state") or {})
    before = dict((bs.get("first_copy") or {}).get("filled") or {})
    fill, kept = {}, {}
    wanted = {box: read.get(src, "") for box, src in BOXES.items()}
    if warehouse_code and not str(state.get("warehouse_code") or "").strip():
        wanted["warehouse_code"] = warehouse_code
    for box, value in wanted.items():
        if not value:
            continue
        cur = str(state.get(box) or "").strip()
        if cur == value:
            continue
        if not cur or cur == str(before.get(box) or ""):
            fill[box] = value
        else:
            kept[box] = cur
    return fill, kept


def apply_fill(job, fill: dict, row_meta: dict) -> None:
    """Put the boxes on the job's pack. The person's own save time / name stay as they were."""
    bs = dict(job.bond_state or {})
    state = dict(bs.get("state") or {})
    state.update(fill)
    meta = dict(bs.get("first_copy") or {})
    meta["filled"] = {**dict(meta.get("filled") or {}), **fill}
    meta.update(row_meta, at=datetime.now(timezone.utc).isoformat())
    bs["state"], bs["first_copy"] = state, meta
    job.bond_state = bs


def decide(db: Session, tenant_id: str, read: dict, *, mode: str, job=None) -> dict:
    """Everything matched for one read BE: status, reason, job, warehouse, what is (to be) filled. Writes the
    pack only when mode == "on". `job` given (a hand try): only that job (and its register row) is checked."""
    from app.core import bond_documents as bonds
    from app.core.returnable_defaults import job_consignee

    out = {"status": "", "reason": "", "job": None, "erp_job_no": "", "matched_by": "", "warehouse_code": "",
           "filled": {}, "kept": {}}
    if not any(read.get(k) for k in ("total_assessable_value", "total_amount", "gross_weight", "importer_name")):
        out.update(status="unreadable", reason="Nothing could be read off the BE PDF.")
        return out
    if read.get("be_type") and read["be_type"] != "W":
        out.update(status="not_warehouse", reason=f"BE type {read['be_type']} - the Bond Documents pack is for a "
                                                  "warehouse BE (W).")
        return out
    if not bonds.is_enabled(db, tenant_id):
        out.update(status="not_bond", reason="Bond documents are switched off for this customer.")
        return out
    if job is not None:
        from app.models.erp_job_register import ErpJobRegister as R

        reg = (db.query(R).filter(R.tenant_id == tenant_id, (R.cargora_job_id == job.id) | (R.erp_job_no == job.reference))
               .first())
        found = {"reg": reg, "job": job, "how": "given"}
    else:
        found = find_job(db, tenant_id, read)
        if found["status"]:
            out.update(status=found["status"], reason=found["reason"])
            return out
    reg, j = found["reg"], found["job"]
    out.update(job=j, matched_by=found["how"], erp_job_no=(reg.erp_job_no if reg is not None else ""))
    if not read.get("be_type") and reg is not None and (reg.doc_type or "") and reg.doc_type != "In-Bond":
        out.update(status="not_warehouse", reason=f"ERP job {reg.erp_job_no} is {reg.doc_type} - the Bond Documents "
                                                  "pack is for an In-Bond (warehouse) BE.")
        return out
    names, branch, src = importer_and_branch(db, reg, j)
    w = warehouse_for(db, tenant_id, names, branch, read)
    if w["status"]:
        out.update(status=w["status"], reason=w["reason"])
        return out
    p = w["profile"]
    out["warehouse_code"] = p.warehouse_code
    differs = be_importer_check(read, p, names)
    if differs:
        out.update(status="importer_differs", reason=differs)
        return out
    where = f"{p.branch_label or p.warehouse_code} ({w['how']}" + (f", from the {src}" if src else "") + ")"
    if j is None:
        out.update(status="no_cargora_job", reason=f"ERP job {out['erp_job_no']} is {where}, but has no Cargora job - "
                                                   "the Bond Documents pack is on Cargora jobs. Matched again later.")
        return out
    current = str(((j.bond_state or {}).get("state") or {}).get("warehouse_code") or "").strip()
    fill, kept = plan_fill(j, read, "" if current else p.warehouse_code)
    out.update(filled=fill, kept=kept)
    note = f" Warehouse: {where}."
    if current and current != p.warehouse_code:
        note += f" The pack's warehouse {current} was chosen by a person - kept."
    if kept:
        note += " Kept what a person typed: " + ", ".join(f"{k} {v}" for k, v in kept.items()) + "."
    consignee = job_consignee(db, j.id)
    if p.warehouse_code not in {x.warehouse_code for x in bonds.profiles_for(db, tenant_id, consignee)}:
        note += (f' The job\'s customer "{consignee or "(none)"}" is not this warehouse\'s customer "{p.consignee_key}" '
                 "in Master Data, so the job does not show this warehouse's pack yet.")
    if not fill:
        out.update(status="nothing_new", reason=("The pack already has these values." + note).strip())
        return out
    if mode == "on":
        apply_fill(j, fill, {"be_no": read.get("be_no", ""), "be_date": read.get("be_date", "")})
        db.add(j)
        out.update(status="filled", reason=("Filled on the Bond Documents pack." + note).strip())
    else:
        out.update(status="would_fill", reason=("Watch only - would fill: "
                                                + ", ".join(f"{k} {v}" for k, v in fill.items()) + "." + note).strip())
    return out


# --- one mail ----------------------------------------------------------------------------------------------

def read_mail(mail: dict, tenant_id: str | None) -> tuple[dict, str, str]:
    """(read values, status when it stops here, reason) for one parsed mail (ooc_copies.parse_mail)."""
    s_no, s_date = ic.number_and_date(mail["subject"])
    base = {k: "" for k in FIELDS}
    base.update(be_no=s_no, be_date=be_date(s_date))
    if not mail["pdfs"]:
        return base, "no_pdf", "The mail has no PDF attached."
    from app.core.ooc_copies import from_filename

    read = read_pdf(mail["pdfs"][0][1], tenant_id)
    if s_no and read.get("be_no") and read["be_no"] != s_no:
        merged = {**read, "be_no": s_no, "be_date": base["be_date"] or read.get("be_date", "")}
        return merged, "be_differs", f"The PDF says BE {read['be_no']}, the subject {s_no} - held."
    read["be_no"] = s_no or read.get("be_no", "")
    read["be_date"] = base["be_date"] or read.get("be_date", "")
    read["port_code"] = read.get("port_code") or from_filename(mail["pdfs"][0][0]).get("port_code", "")
    return read, "", ""


def _row_from(row, read: dict, d: dict, mode: str) -> None:
    row.be_no, row.be_date = (read.get("be_no") or "")[:20], (read.get("be_date") or "")[:10]
    row.be_type, row.port_code = (read.get("be_type") or "")[:5], (read.get("port_code") or "")[:10]
    row.importer_name = (read.get("importer_name") or "")[:255]
    row.read = read
    j = d.get("job")
    row.job_id, row.job_reference = (j.id if j else None), ((j.reference if j else "") or "")[:255]
    row.erp_job_no = (d.get("erp_job_no") or "")[:100]
    row.matched_by, row.warehouse_code = (d.get("matched_by") or "")[:20], (d.get("warehouse_code") or "")[:60]
    row.status, row.reason = d["status"], d.get("reason") or ""
    row.filled, row.kept = d.get("filled") or None, d.get("kept") or None
    row.mode, row.last_checked_at = mode, datetime.now(timezone.utc)


def handle(db: Session, mailbox, uid: int | None, raw: bytes):
    """One first-copy mail of an OOC mailbox -> one BoeFirstCopy row (never twice for the same Message-ID)."""
    from app.core.ooc_copies import parse_mail
    from app.models.boe_first_copy import BoeFirstCopy

    mail = parse_mail(raw)
    mid = mail["message_id"] or f"<no-message-id-uid-{uid}>"
    if db.query(BoeFirstCopy.id).filter(BoeFirstCopy.mailbox_id == mailbox.id,
                                        BoeFirstCopy.message_id == mid[:998]).first():
        return None
    mode = mailbox.first_copy_mode
    row = BoeFirstCopy(tenant_id=mailbox.tenant_id, mailbox_id=mailbox.id, message_id=mid[:998], uid=uid,
                       subject=mail["subject"][:500], received_at=mail["received_at"],
                       pdf_name=(mail["pdfs"][0][0] if mail["pdfs"] else "")[:255], status="error")
    try:
        read, stop, why = read_mail(mail, mailbox.tenant_id)
        d = ({"status": stop, "reason": why} if stop else decide(db, mailbox.tenant_id, read, mode=mode))
    except Exception as exc:  # noqa: BLE001 - one bad mail never stops the mailbox
        logger.exception("BoE first copy %s failed", mid)
        db.rollback()
        read, d = {}, {"status": "error", "reason": f"{type(exc).__name__}: {exc}"[:2000]}
    _row_from(row, read, d, mode)
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        db.rollback()
        return None
    db.commit()
    return row


def handle_safely(db: Session, mailbox, uid: int | None, raw: bytes):
    """handle(), never raising - OOC's own reading of the mailbox must go on whatever happens here."""
    try:
        return handle(db, mailbox, uid, raw)
    except Exception:  # noqa: BLE001
        logger.exception("BoE first copy: mail uid %s of %s not handled", uid, getattr(mailbox, "email", ""))
        db.rollback()
        return None


def recheck(db: Session, row, mode: str):
    """Match one stored copy again from what was read before (no mail, no AI)."""
    d = decide(db, row.tenant_id, dict(row.read or {}), mode=mode)
    _row_from(row, dict(row.read or {}), d, mode)
    db.commit()
    return row


def rematch(db: Session, mailbox, *, now: datetime | None = None) -> dict:
    """The mailbox's waiting copies (no_job / no_branch / no_cargora_job) of the last REMATCH_DAYS, matched again -
    each at most every REMATCH_EVERY_MIN minutes."""
    from sqlalchemy import or_

    from app.models.boe_first_copy import BoeFirstCopy

    counts: dict[str, int] = {}
    if (mailbox.first_copy_mode or "off") == "off":
        return counts
    now = now or datetime.now(timezone.utc)
    since, stale = now - timedelta(days=REMATCH_DAYS), now - timedelta(minutes=REMATCH_EVERY_MIN)
    for row in (db.query(BoeFirstCopy).filter(BoeFirstCopy.mailbox_id == mailbox.id, BoeFirstCopy.status.in_(WAITING),
                                              BoeFirstCopy.created_at >= since,
                                              or_(BoeFirstCopy.last_checked_at.is_(None),
                                                  BoeFirstCopy.last_checked_at < stale))
                .limit(100).all()):
        try:
            recheck(db, row, mailbox.first_copy_mode)
            counts[row.status] = counts.get(row.status, 0) + 1
        except Exception:  # noqa: BLE001
            logger.exception("BoE first copy %s: matching again failed", row.id)
            db.rollback()
    return counts


def try_pdf(db: Session, tenant_id: str, pdf: bytes, *, subject: str = "", pdf_name: str = "", job=None,
            apply: bool = False, who: str = "") -> dict:
    """A Super Admin's hand try with a BE PDF: read + match, nothing written unless apply (then one row
    under mailbox "upload")."""
    from app.models.boe_first_copy import BoeFirstCopy

    mail = {"subject": subject or "", "pdfs": [(pdf_name or "boe.pdf", pdf)], "received_at": None}
    read, stop, why = read_mail(mail, tenant_id)
    mode = "on" if apply else "watch"
    d = {"status": stop, "reason": why} if stop else decide(db, tenant_id, read, mode=mode, job=job)
    out = {"read": read, "status": d["status"], "reason": d.get("reason", ""),
           "job_reference": d["job"].reference if d.get("job") else "", "erp_job_no": d.get("erp_job_no", ""),
           "matched_by": d.get("matched_by", ""), "warehouse_code": d.get("warehouse_code", ""),
           "filled": d.get("filled") or {}, "kept": d.get("kept") or {}}
    if apply:
        row = BoeFirstCopy(tenant_id=tenant_id, mailbox_id="upload",
                           message_id=f"<upload-{datetime.now(timezone.utc).timestamp()}-{who[:40]}>",
                           subject=(subject or "")[:500], pdf_name=(pdf_name or "")[:255], status="error")
        _row_from(row, read, d, mode)
        db.add(row)
        db.commit()
        out["row_id"] = row.id
    else:
        db.rollback()
    return out
