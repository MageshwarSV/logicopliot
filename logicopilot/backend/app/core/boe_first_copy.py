"""BoE first copy -> Bond Documents (29 Dec 2026, 4S imp1@).

ICEGATE mails the customs broker "Electronic first copy of BoE for Bill of Entry No5473495Dt03122026" once a
Bill of Entry is assessed. That is the moment the Bond Documents pack (app/core/bond_documents.py) of a warehoused
import needs the WH B/E number and date, the gross weight, box 6 "Value of goods U/r" = the total assessable value and
box 7 "Duty amount involved" = the total duty. Until now the operator typed them.

The mail only says WHICH Bill of Entry; its PDF is not read and no AI is asked (29 Dec 2026, Senthil). Every value is
the ERP job's own: erp_job_details (app/core/job_details.py: the quotation robot reads them in its visit), else the
ERP job register. The duty is right when ICEGATE's challan agrees, see 5.

Read by OOC Copy Automation's own mailbox reading (app/core/ooc_copies.check: read-only, the mails stay unread;
only these first-copy mails are opened - pre-alerts and every other mail are never opened), when the mailbox's
first_copy_mode is not "off" (Super Admin, /ooc-copies/first-copies/mailboxes/{id}):

  1. BE number + date from the subject (as OOC does), the port from the attachment's file name.
  2. The ERP job: the ERP job register row with that BE number, else the job whose own screen has it (the job list
     can miss it); more than one: held (two_jobs); none yet: no_job.
     Its Cargora job: the register's link, the job that went into the ERP as that number, else the Cargora job whose
     house bill (the master only when there is no house) is the ERP job's.
  3. Only a warehouse BE (In-Bond) is for the pack; a home-consumption or ex-bond BE is left (not_warehouse).
  4. The bonded warehouse (Master Data - Bonded Warehouses): the ERP job's IMPORTER and the importer's ERP BRANCH -
     the register's party branch, else the one on the job's screen, else the Cargora job's "ERP Importer Address /
     Branch Code" (never the quotation branch: that is who is billed) - must be one warehouse's customer / importer
     name and its "ERP branch" (bond_profiles.erp_branch). Any other importer or branch: not_bond. No branch known
     yet: the ERP job's warehouse code, else the PIN of its importer address, when it names exactly one of the
     importer's warehouses; else no_branch. A warehouse found but no Cargora job: no_cargora_job.
  5. The values: gross weight, assessable value or duty not read from the ERP yet: no_values. The job's BE number in
     the ERP is another one: be_differs. ICEGATE's OOC message is there and its TotAmount is not the ERP's total
     duty (1 rupee more is the rounding, see CHALLAN_ROUNDING): duty_differs. The last two are held, never filled.
     A Cargora job that holds several shipments, or whose pack was filled from another BE: two_jobs, held.
  6. watch: the row records what WOULD be filled. on: the boxes are filled on the job's pack - a box that is
     empty, or holds what this reader put there before; a value a person typed is kept (and listed).

One row per mail (mailbox + Message-ID). A copy that waits (WAITING) is matched again for REMATCH_DAYS without reading
the mail again.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import icegate_copies as ic

logger = logging.getLogger(__name__)

REMATCH_DAYS = 10
REMATCH_EVERY_MIN = 30
BY = "BoE first copy"

#: What is known of the BE (all strings, "" when not known yet).
FIELDS = ("be_no", "be_date", "be_type", "port_code", "importer_name", "importer_address", "iec",
          "gross_weight", "packages", "total_assessable_value", "total_amount", "warehouse_code",
          "master_bill", "house_bill")

#: Bond Documents box (bond_documents.TYPED_FIELDS) <- what is read.
BOXES = {"be_no": "be_no", "be_date": "be_date", "gross_weight": "gross_weight",
         "assessable_value": "total_assessable_value", "duty_amount": "total_amount"}

#: ICEGATE's challan may be this many rupees MORE than the ERP's total duty, never less. The ERP adds BCD, SWS and
#: IGST with their paise and rounds the total once; the challan is each of them rounded to a rupee, then added
#: (BE 5807633: 1561662.72 + 156166.27 + 2183204.49 = 3901033 in the ERP, 1561663 + 156166 + 2183205 = 3901034 paid).
#: All 8 In-Bond jobs with a challan on production (30 Dec 2026) are exactly so. The pack gets the ERP's duty, which
#: is what the customs copy prints (BE 6041892).
CHALLAN_ROUNDING = 1

_NUM = re.compile(r"^\d+(\.\d+)?$")


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def number(value) -> str:
    """An amount / weight as a plain number ("1,23,456.00" -> "123456.00"); "" when it is not one."""
    s = re.sub(r"[,\s]", "", str(value or ""))
    s = re.sub(r"(?i)(KGS?|INR|RS\.?)$", "", s).strip(".")
    return s if _NUM.match(s) else ""


def be_date(value: str) -> str:
    """dd/mm/yyyy from "03122026", "03-12-2026", "03/12/2026", "03.12.2026"; "" otherwise."""
    d = re.sub(r"\D", "", str(value or ""))
    if len(d) == 8 and 1 <= int(d[:2]) <= 31 and 1 <= int(d[2:4]) <= 12:
        return f"{d[:2]}/{d[2:4]}/{d[4:]}"
    return ""


# --- the ERP job, its Cargora job, the importer and its warehouse ------------------------------------------

NO_VALUES = "no_values"
#: Copies matched again later: the BE, the importer's branch, the Cargora job or the ERP's values can come after.
WAITING = ("no_job", "no_branch", "no_cargora_job", NO_VALUES)
#: ... of these, the ones a look at the ERP job can settle (the night turn reads them, app/core/dsr.py to_read)
ERP_CAN_TELL = (NO_VALUES, "no_branch")
_TYPES = {"IN-BOND": "W", "HOME": "H", "EX-BOND": "X"}


def erp_values(db: Session, tenant_id: str, read: dict, reg) -> tuple[dict, dict]:
    """(`read` with everything the ERP job knows of this BE, the job's screen values). Only the BE number, date and
    port are the mail's; a value the ERP does not have yet is "". No AI."""
    from app.core import job_details

    data = job_details.get(db, tenant_id, reg.erp_job_no) if reg is not None else {}
    out = {k: "" for k in FIELDS}
    out.update({k: read.get(k) or "" for k in ("be_no", "be_date", "port_code")})
    if reg is None:
        return out, data
    kind = (data.get("be_type") or reg.doc_type or "").strip().upper()
    pieces = re.match(r"\s*(\d+)", str(data.get("packages") or reg.no_of_packages or ""))
    out.update(be_type=_TYPES.get(kind, "S" if kind.startswith("SEZ") else ""),
               importer_name=data.get("importer") or reg.party_name or "", importer_address=data.get("importer_address", ""),
               iec=data.get("iec", ""), gross_weight=number(data.get("gross_wt") or reg.gross_wt),
               packages=pieces.group(1) if pieces else "",
               total_assessable_value=number(data.get("assessable_value")), total_amount=number(data.get("duty_total")),
               warehouse_code=data.get("warehouse_code", ""), master_bill=data.get("mbl_no") or reg.mbl_no or "",
               house_bill=data.get("hbl_no") or reg.hbl_no or "")
    if float(out["gross_weight"] or 0) <= 0:           # 0.000 KGS on the screen = not entered yet
        out["gross_weight"] = ""
    return out, data


def _held(read: dict, data: dict, reg) -> tuple[str, str]:
    """("", "") when the ERP's values can go on the pack, else (status, why)."""
    erp_be = re.sub(r"\D", "", data.get("be_no") or "")
    if erp_be and read.get("be_no") and erp_be != read["be_no"]:
        return "be_differs", f"ERP job {reg.erp_job_no} has BE {erp_be}, the mail says {read['be_no']} - held."
    missing = [label for k, label in (("gross_weight", "gross weight"), ("total_assessable_value", "assessable value"),
                                      ("total_amount", "duty")) if not read.get(k)]
    if missing:
        return NO_VALUES, (f"ERP job {reg.erp_job_no}: {', '.join(missing)} not read from the ERP yet - matched again "
                           "later.")
    challan = number(data.get("challan_amount"))
    more = round(float(challan) - float(read["total_amount"]), 2) if challan else 0
    if not -1 < more <= CHALLAN_ROUNDING:
        return "duty_differs", (f"ICEGATE's challan says {challan}, the ERP's total duty is {read['total_amount']} - held, "
                                "nothing filled.")
    return "", ""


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


def _by_screen(db: Session, tenant_id: str, be_no: str) -> list:
    """Register rows of the ERP jobs whose own screen (erp_job_details) has this BE number: a register row can stay
    without one (MAA/SI/04203, 04204, 04176 and 04416, 30 Dec 2026)."""
    from app.models.dsr import ErpJobDetail
    from app.models.erp_job_register import ErpJobRegister as R

    if not be_no:
        return []
    nos = [n for (n,) in db.query(ErpJobDetail.erp_job_no).filter(
        ErpJobDetail.tenant_id == tenant_id, ErpJobDetail.data["be_no"].as_string() == be_no)]
    return db.query(R).filter(R.tenant_id == tenant_id, R.erp_job_no.in_(nos)).order_by(R.erp_job_no).all() if nos else []


def _other_shipments(db: Session, job, house_bill: str) -> list[str]:
    """The other house bills of a Cargora job found by `house_bill`: it holds several shipments, each with a BE of its
    own, but has one pack (JOB-1710B9: four bills, BEs 6033350, 6039441, 6039867 and 6030908)."""
    from app.core.duplicate_hbl import HOUSE_BILL_KEY, _label_key, usable, without_masters
    from app.models.job import JobFieldValue

    keys = {usable(fv.corrected_value or fv.extracted_value) for fv in db.query(JobFieldValue).filter(
        JobFieldValue.job_id == job.id) if _label_key(fv.label_name) == HOUSE_BILL_KEY}
    return sorted(without_masters({k for k in keys if k}) - {usable(house_bill)})


def find_job(db: Session, tenant_id: str, read: dict) -> dict:
    """{status, reason, reg, job, how}: the ERP job register row with this BE number and its Cargora job - by its link,
    else by the ERP job's house bill. status "" = found (job may be None)."""
    from app.core import ooc_copies as oc

    out = {"status": "", "reason": "", "reg": None, "job": None, "how": ""}
    regs = oc.find_jobs(db, tenant_id, read.get("be_no", ""), (read.get("be_date") or "").replace("/", "-"),
                        read.get("port_code", "")) or _by_screen(db, tenant_id, read.get("be_no", ""))
    if len(regs) > 1:
        out.update(status="two_jobs", reason=f"BE {read.get('be_no')} fits {len(regs)} ERP jobs ("
                   + ", ".join(r.erp_job_no for r in regs[:4]) + ") - held, nothing filled.")
        return out
    reg = regs[0] if regs else None
    job = cargora_job(db, tenant_id, reg) if reg is not None else None
    how = "register" if job is not None else ""
    if job is None and reg is not None:
        known = erp_values(db, tenant_id, read, reg)[0]
        jobs = _house_bill_jobs(db, tenant_id, known)
        if len(jobs) > 1:
            out.update(status="two_jobs", reason=f"BE {read.get('be_no')} fits {len(jobs)} jobs ("
                       + ", ".join(j.reference for j in jobs[:4]) + ") - held, nothing filled.")
            return out
        job, how = (jobs[0], "house_bill") if jobs else (None, "register")
        others = _other_shipments(db, job, known["house_bill"] or known["master_bill"]) if job is not None else []
        if others:
            out.update(status="two_jobs", reason=f"{job.reference} holds {len(others) + 1} shipments (also "
                       + ", ".join(others[:4]) + f"), its pack is for one BE - BE {read.get('be_no')} held, nothing filled.")
            return out
    if reg is None:
        out.update(status="no_job", reason=f"No ERP job with BE {read.get('be_no')} in the ERP job register yet - "
                                           "matched again later.")
        return out
    out.update(reg=reg, job=job, how=how)
    return out


def importer_and_branch(db: Session, reg, job, data: dict | None = None) -> tuple[list[str], str, str]:
    """([the importer's names, best first], its ERP branch, where the branch came from): the ERP job register
    (the ERP's reports and the job-list robot), else the job's own screen (data), else the Cargora job's own "ERP Importer Address / Branch Code".
    Never the quotation branch: that is who is billed - Flextronics is billed at KANCHIPURAM while its bonded
    warehouse is importer branch 33 (production register, 29 Dec 2026)."""
    from app.core.returnable_defaults import job_branch, job_consignee

    names = [n for n in (" ".join(((reg.party_name if reg is not None else "") or "").split()),
                         job_consignee(db, job.id) if job is not None else "") if n]
    branch, src = "", ""
    if reg is not None and (reg.party_branch or "").strip():
        branch, src = reg.party_branch.strip(), "register"
    if not branch and (data or {}).get("importer_branch"):
        branch, src = data["importer_branch"].strip(), "ERP job"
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
    if iec and piec and iec.isdigit() == piec.isdigit():      # an old number and a PAN can be the same importer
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
    """Everything matched for one BE (`read`: its number, date and port): status, reason, job, warehouse, what is (to be) filled. Writes the
    pack only when mode == "on". `job` given (a hand try): only that job (and its register row) is checked."""
    from app.core import bond_documents as bonds
    from app.core.returnable_defaults import job_consignee

    out = {"status": "", "reason": "", "job": None, "erp_job_no": "", "matched_by": "", "warehouse_code": "",
           "filled": {}, "kept": {}}
    if not read.get("be_no"):
        out.update(status="unreadable", reason="No BE number in the mail's subject.")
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
    if reg is None:
        out.update(status="no_job", reason=f"{j.reference} is not in the ERP job register yet - matched again later.")
        return out
    read, data = erp_values(db, tenant_id, read, reg)
    out["read"] = read
    if read["be_type"] and read["be_type"] != "W":
        out.update(status="not_warehouse", reason=f"ERP job {reg.erp_job_no} is {data.get('be_type') or reg.doc_type} - "
                                                  "the Bond Documents pack is for an In-Bond (warehouse) BE.")
        return out
    names, branch, src = importer_and_branch(db, reg, j, data)
    w = warehouse_for(db, tenant_id, names, branch, read)
    if w["status"] == "not_bond" and w["mine"] and src == "ERP job":
        # the screen writes a branch its own way ("CITY - BR-2 (2)"): the ERP job's warehouse code can still name it
        by_code = warehouse_for(db, tenant_id, names, "", read)
        w = by_code if by_code["profile"] is not None else w
    if w["status"]:
        out.update(status=w["status"], reason=w["reason"])
        return out
    p = w["profile"]
    out["warehouse_code"] = p.warehouse_code
    differs = be_importer_check(read, p, names)
    if differs:
        out.update(status="importer_differs", reason=differs)
        return out
    held, why = _held(read, data, reg)
    if held:
        out.update(status=held, reason=why)
        return out
    where = f"{p.branch_label or p.warehouse_code} ({w['how']}" + (f", from the {src}" if src else "") + ")"
    if j is None:
        out.update(status="no_cargora_job", reason=f"ERP job {out['erp_job_no']} is {where}, but has no Cargora job - "
                                                   "the Bond Documents pack is on Cargora jobs. Matched again later.")
        return out
    filled_be = str(((j.bond_state or {}).get("first_copy") or {}).get("be_no") or "")
    if filled_be and filled_be != read.get("be_no"):
        out.update(status="two_jobs", reason=f"The pack of {j.reference} was filled from BE {filled_be} - BE "
                                             f"{read.get('be_no')} held, nothing changed.")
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

def read_mail(mail: dict) -> dict:
    """{be_no, be_date, port_code} of one parsed mail (ooc_copies.parse_mail), the other FIELDS empty."""
    from app.core.ooc_copies import from_filename

    s_no, s_date = ic.number_and_date(mail["subject"])
    file = from_filename(mail["pdfs"][0][0]) if mail["pdfs"] else {}
    read = {k: "" for k in FIELDS}
    # only the port from the file name: a first copy's has one digit more, its number cannot be cut out safely
    read.update(be_no=s_no, be_date=be_date(s_date), port_code=file.get("port_code", ""))
    return read


def _row_from(row, read: dict, d: dict, mode: str) -> None:
    read = d.get("read") or read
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
        read = read_mail(mail)
        d = decide(db, mailbox.tenant_id, read, mode=mode)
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
    """Match one stored copy again (no mail): the ERP's values are taken new."""
    d = decide(db, row.tenant_id, dict(row.read or {}), mode=mode)
    _row_from(row, dict(row.read or {}), d, mode)
    db.commit()
    return row


def rematch(db: Session, mailbox, *, now: datetime | None = None) -> dict:
    """The mailbox's waiting copies (WAITING) of the last REMATCH_DAYS, matched again -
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


def try_copy(db: Session, tenant_id: str, *, subject: str = "", pdf_name: str = "", job=None,
            apply: bool = False, who: str = "") -> dict:
    """A Super Admin's hand try with a first copy's subject: matched, nothing written unless apply (then one row
    under mailbox "upload")."""
    from app.models.boe_first_copy import BoeFirstCopy

    mail = {"subject": subject or "", "pdfs": [(pdf_name, b"")] if pdf_name else [], "received_at": None}
    read = read_mail(mail)
    mode = "on" if apply else "watch"
    d = decide(db, tenant_id, read, mode=mode, job=job)
    out = {"read": d.get("read") or read, "status": d["status"], "reason": d.get("reason", ""),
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
