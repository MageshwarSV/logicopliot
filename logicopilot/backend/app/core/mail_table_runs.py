"""Mail table → ERP: a mail's table entered into the ERP group by group, then answered.

Built for Ex-Bond checklist mails (Air / Sea Import mailboxes), configured per mailbox in
ConnectedMailbox.table_run_config, so any "the mail carries a table, enter each group of it" can
use it. Never makes a Cargora job.

  1. The puller sets a mail aside by its subject (app/core/exbond.py). When its mailbox has a
     table_run_config switched on, create_from_mail() reads the mail's table (mail_tables.py),
     groups it (WH.BOE NO), keeps the raw mail, and queues one item per group.
  2. Its own queue - Redis lists tablerun:queue / tablerun:processing, an in-process pool
     without Redis - so a pile of Ex-Bond mails never holds up pre-alerts, and a restart loses
     nothing (requeue_orphans).
  3. Each item runs the configured ERP script in a tab of its own: on the branch's always-on
     login when one is live (branch_sessions.play_on_branch - up to the login's max_tabs at
     once), otherwise on the script's own login, one at a time (erp_session.script_slot), since
     a second login with the same ERP user logs the first out. A busy server is waited out
     before a new item starts (_wait_for_load). Group-level columns become the run's values
     (BE No, Custom House), per-line columns its rows (Part No, Sum of Match Quantity) - the
     script's "Fill in same row" step enters every line. The branch, when the script routes by
     one, comes from the script's own AI rule (its first AI step - the login branch).
  4. The job number the script reads (result_capture, e.g. ERP_Job_No) is the item's result.
     Dry run (config) stops before a chosen step - Save - so a test never files an entry.
  5. When every item is finished, the sender - only the sender - gets the mail's own table
     back with the result column filled in, in the body and as an Excel file, threaded as a
     reply, from the same mailbox (_send_reply).

Super Admin → Email Puller → the runs list shows every run, its groups, job numbers, failures
(with the last screen) and anything stuck; failed / stuck items can be run again.
"""
from __future__ import annotations

import email
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path

logger = logging.getLogger(__name__)

QUEUE_KEY = "tablerun:queue"
PROCESSING_KEY = "tablerun:processing"
STUCK_MINUTES = 20          # a running item with no update for this long shows as stuck
DEFAULT_WORKERS = 3

_pool: ThreadPoolExecutor | None = None
_workers: list[threading.Thread] = []
_stop = threading.Event()
_finalize_lock = threading.Lock()


def default_config(script_id: str | None = None) -> dict:
    """The Ex-Bond setup - every part of it can be changed on the mailbox."""
    return {
        "enabled": False,
        "name": "Ex-Bond",
        "script_id": script_id,
        "group_by": "WH.BOE NO",
        "columns": [
            {"column": "WH.BOE NO", "field": "BE No", "per_line": False},
            {"column": "WH.BOE Date", "field": "WH.BOE Date", "per_line": False},
            {"column": "CHA", "field": "CHA", "per_line": False},
            {"column": "Custom House", "field": "Custom House", "per_line": False},
            {"column": "BOE PN", "field": "Part No", "per_line": True},
            {"column": "Sum of Match Quantity", "field": "Sum of Match Quantity", "per_line": True},
        ],
        # a line is entered only when this column holds one of these values, e.g.
        # {"column": "Custom House", "in": ["INMAA1"]}; None = every line
        "only_if": None,
        # the mailbox's own rules, in plain words: which groups to enter and on which branch
        # (apply_rules - e.g. "only Custom House ending in 1 (sea)", "subject BLR = Bangalore")
        "rules": "",
        # when no table has the configured headings (every customer heads it differently), the AI
        # reads the mail's body and Excel files and says which table holds the lines and which of
        # its headings is which configured column - the values are then copied by code, never by
        # the AI (ai_find_table). ai_hint = what the AI should know, in plain words.
        "ai_read": False,
        "ai_hint": "",
        "result_column": "EXBOND JOB NO",
        "result_capture": "ERP_Job_No",
        "reply": True,
        # empty = the sender; an address here gets every reply instead (testing on SIT)
        "reply_to": "",
        # a group the mail already carries a result for is not entered again (off = file it anyway)
        "skip_existing": True,
        # the reply goes by itself only when EVERY group has its result; otherwise it waits
        # for a person (Email Puller > Ex-Bond runs > Send the reply now)
        "reply_only_complete": True,
        "dry_run": True,
        "dry_run_before_step": None,
        "workers": DEFAULT_WORKERS,
    }


def clean_config(cfg: dict | None) -> dict | None:
    if not cfg:
        return None
    base = default_config()
    out = {**base, **{k: v for k, v in cfg.items() if k in base}}
    cols = []
    for c in out.get("columns") or []:
        col = str((c or {}).get("column") or "").strip()
        if col:
            entry = {"column": col, "field": str(c.get("field") or col).strip(),
                     "per_line": bool(c.get("per_line"))}
            # other headings the same column comes under in another customer's file
            also = [str(a).strip() for a in (c.get("also") or []) if str(a or "").strip()]
            if also:
                entry["also"] = also[:10]
            # used when a file has no such column (or the cell is blank) - the column is then
            # not required to read the file (Flex: no Custom House -> INMAA1)
            default = str(c.get("default") or "").strip()
            if default:
                entry["default"] = default[:100]
            # "may be missing": a file without this column is still read, the value left blank
            # (the rules then decide from the rest of the mail - no place given -> Chennai)
            if c.get("optional"):
                entry["optional"] = True
            cols.append(entry)
    out["columns"] = cols
    cond = out.get("only_if") if isinstance(out.get("only_if"), dict) else {}
    values = [str(v).strip() for v in (cond.get("in") or []) if str(v or "").strip()]
    out["only_if"] = ({"column": str(cond.get("column")).strip(), "in": values[:50]}
                      if str(cond.get("column") or "").strip() and values else None)
    for k in ("name", "group_by", "result_column", "result_capture"):
        out[k] = str(out.get(k) or base[k]).strip()
    out["reply_to"] = str(out.get("reply_to") or "").strip()
    out["rules"] = str(out.get("rules") or "").strip()[:4000]
    out["ai_read"] = bool(out.get("ai_read"))
    out["ai_hint"] = str(out.get("ai_hint") or "").strip()[:2000]
    out["enabled"] = bool(out.get("enabled"))
    out["reply"] = bool(out.get("reply"))
    out["dry_run"] = bool(out.get("dry_run"))
    out["skip_existing"] = bool(out.get("skip_existing", True))
    out["reply_only_complete"] = bool(out.get("reply_only_complete", True))
    try:
        out["dry_run_before_step"] = int(out["dry_run_before_step"]) if out.get("dry_run_before_step") else None
    except (TypeError, ValueError):
        out["dry_run_before_step"] = None
    try:
        out["workers"] = max(1, min(10, int(out.get("workers") or DEFAULT_WORKERS)))
    except (TypeError, ValueError):
        out["workers"] = DEFAULT_WORKERS
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dir() -> Path:
    from app.core.config import get_settings

    d = Path(get_settings().uploads_dir) / "table_runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------------------------
# 1. a mail comes in
# ---------------------------------------------------------------------------------------------

def _html_of(msg) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/html" and not part.get_filename():
            raw = part.get_payload(decode=True) or b""
            return raw.decode(part.get_content_charset() or "utf-8", "replace")
    return ""


def _branch_options(script) -> list[str]:
    """The branches the script can be routed to: the options of its first AI rule with a list
    (SOFTLINK Ex-Bond: Chennai / Chennai FTWZ / Bangalore) - the same rule _branch_value asks."""
    for st in (getattr(script, "steps", None) or []):
        if st.get("prompt") and not st.get("disabled") and st.get("options"):
            return [str(o) for o in st["options"] if str(o or "").strip()]
    return []


def _plain_text(msg, limit: int = 3000) -> str:
    """The mail's own words - plain text parts, else the HTML stripped - for the rules to read
    hints in (a plant, a city, a warehouse named only in the body)."""
    import re as _re

    texts = []
    for part in msg.walk():
        if part.get_filename() or part.get_content_type() not in ("text/plain", "text/html"):
            continue
        raw = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
        if part.get_content_type() == "text/html":
            raw = _re.sub(r"<[^>]+>", " ", _re.sub(r"(?is)<(style|script).*?</\1>", " ", raw))
        texts.append(raw)
        if sum(len(t) for t in texts) > limit * 2:
            break
    return " ".join(" ".join(texts).split())[:limit]


def rules_context(msg, table: dict, groups: list[dict]) -> tuple[dict, dict[str, list[dict]]]:
    """What the rules get to look at, so a branch or a skip can be decided from an INDIRECT hint
    (12 Dec 2026: a Bangalore or Chennai bond is not always given as a Custom House code): the
    attachment and attached-mail names, the mail's text, and every column of each group's lines -
    not only the columns the script uses."""
    from app.core.exbond import attachment_names

    try:
        names = attachment_names(msg)[:20]
    except Exception:  # noqa: BLE001
        names = []
    mail = {"attachments": names, "text": _plain_text(msg)}
    headers = [str(h or "").strip() for h in table.get("headers") or []]
    lines: dict[str, list[dict]] = {}
    for g in groups:
        rows = [table["rows"][n] for n in (g.get("lines") or [])[:8]]
        lines[g["key"]] = [{h: str(v).strip() for h, v in zip(headers, r) if h and str(v).strip()}
                           for r in rows]
    return mail, lines


def apply_rules(rules: str, subject: str, groups: list[dict], branches: list[str],
                tenant_id: str | None = None, mail: dict | None = None,
                lines: dict[str, list[dict]] | None = None) -> dict[str, dict]:
    """The mailbox's rules (plain words, typed in Email Puller > the mailbox > Ex-Bond setup)
    applied to every group of one mail in a single AI call:
    {group key: {"enter": bool, "reason": str, "branch": one of `branches` or ""}}.

    Nothing about Ex-Bond is fixed here - which Custom Houses are entered, which subject means
    which branch, all of it is the rules' text (11 Dec 2026: "only sea - Custom House ending in 1;
    4 or 6 is air, not yet; subject BLR = Bangalore branch"). Raises when the answer does not
    cover every group: a group is never entered on a guess."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

    model = get_settings().openai_model
    group_info = [{"key": g["key"], "values": g.get("values") or {},
                   "lines": (lines or {}).get(g["key"]) or len(g.get("lines") or [])} for g in groups]
    branch_line = (f' "branch" must be exactly one of {branches}, or "" when the rules do not say.'
                   if branches else ' "branch" is "" (this setup has no branches).')
    resp = create_chat_completion_with_retry(
        timeout=60,
        tenant_id=tenant_id,
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": (
                "An operator wrote rules for the mails one mailbox receives. A mail carries a table "
                "split into groups (one ERP entry each). For EVERY group decide, by following the "
                "rules exactly: enter it in the ERP or not, and on which branch. A group the rules "
                "do not exclude is entered. A place, branch or customs house may be given "
                "indirectly - in the subject, an attachment's name, the mail's text or any column "
                "of the group's lines (a city, plant, port, warehouse or code) - read all of it "
                "the way the rules say. Reply "
                'with JSON: {"groups": [{"key": <the group key>, "enter": true|false, '
                '"reason": <short reason, the rule that decided>, "branch": <string>, '
                '"note": <"" - or, only when you had to assume something the mail does not say '
                "(e.g. no place given anywhere, so the rules' fallback was used), one short "
                'sentence telling the operator what you assumed>}]}.'
                + branch_line)},
            {"role": "user", "content": (
                f"Rules:\n{rules}\n\nMail subject: {subject}\n\n"
                f"Attachments: {json.dumps((mail or {}).get('attachments') or [], ensure_ascii=False)}\n"
                f"Mail text: {(mail or {}).get('text') or ''}\n\n"
                f"Groups (values = the columns the ERP script uses; lines = every column of the "
                f"group's lines): {json.dumps(group_info, ensure_ascii=False)}")},
        ],
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=300 + 100 * len(groups)),
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    by_lower = {b.casefold(): b for b in branches}
    out: dict[str, dict] = {}
    for d in data.get("groups") or []:
        key = str(d.get("key") or "").strip()
        if not key:
            continue
        branch = str(d.get("branch") or "").strip()
        out[key] = {"enter": bool(d.get("enter")), "reason": str(d.get("reason") or "").strip()[:300],
                    "branch": by_lower.get(branch.casefold(), ""),
                    "note": str(d.get("note") or "").strip()[:300]}
    missing = [g["key"] for g in groups if g["key"] not in out]
    if missing:
        raise RuntimeError(f"the rules' answer left out {', '.join(missing[:5])}")
    return out


def needed_columns(cfg: dict) -> list:
    """Every configured column as [its name, then the other headings it may come under]; the
    group_by column takes the other headings of the column entry with the same name."""
    cols = cfg.get("columns") or []
    by_name = {c["column"]: [c["column"]] + list(c.get("also") or []) for c in cols}
    group_by = cfg.get("group_by") or ""
    out = [by_name.get(group_by, [group_by])]
    # a column with a default is not required - the file may not have it at all - but is still
    # read under any of its names when it is there
    out += [{"names": by_name[c["column"]], "optional": True}
            if c.get("default") or c.get("optional") else by_name[c["column"]]
            for c in cols if c["column"] != group_by]
    return out


_TOTAL_ROW = ("total", "grandtotal", "subtotal")


def _preview(rows: list[list[str]], max_rows: int = 15, max_cols: int = 40, max_cell: int = 60) -> list[str]:
    """A table's first rows for the AI: "row N: a | b | c" (row numbers count from 0)."""
    out = []
    for n, r in enumerate(rows[:max_rows]):
        cells = [str(c or "").strip()[:max_cell] for c in r[:max_cols]]
        while cells and not cells[-1]:
            cells.pop()
        out.append(f"row {n}: " + " | ".join(cells))
    if len(rows) > max_rows:
        out.append(f"... {len(rows) - max_rows} more rows")
    return out


def ai_find_table(cfg: dict, msg, subject: str, tenant_id: str | None = None) -> tuple[dict | None, str]:
    """No table has the configured headings: the AI reads every table of the mail (Excel sheets
    and the body, mail_tables.candidate_tables) with the mail's own words and answers WHICH table
    holds the lines, WHICH row is its heading row and WHICH heading is each configured column.
    The values are then taken from that table by code, exactly as written - the AI never types a
    BOE number, part number or quantity. Returns (table in find_table's shape, note for the run)
    or (None, why not). A required column the AI cannot place = no table: never a guess."""
    from app.core.config import get_settings
    from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params
    from app.core.mail_tables import candidate_tables, norm

    tables = candidate_tables(msg, _html_of(msg))
    if not tables:
        return None, "the mail has no table in its body or Excel files"
    group_by = cfg.get("group_by") or ""
    cols = cfg.get("columns") or []
    wanted = [{"column": group_by, "meaning": "the grouping column - one ERP entry per value",
               "required": True}]
    for c in cols:
        if c["column"] == group_by:
            wanted[0]["also_called"] = c.get("also") or []
            wanted[0]["script_field"] = c.get("field")
            continue
        wanted.append({"column": c["column"], "script_field": c.get("field"),
                       "also_called": c.get("also") or [],
                       "one_value_per_line": bool(c.get("per_line")),
                       "required": not (c.get("optional") or c.get("default"))})
    budget, shown = 60000, []
    for t in tables:
        block = f"[{t['id']}] {t['name']} ({len(t['rows'])} rows)\n" + "\n".join(_preview(t["rows"]))
        if budget - len(block) < 0:
            break
        budget -= len(block)
        shown.append(block)
    hint = cfg.get("ai_hint") or ""
    model = get_settings().openai_model
    resp = create_chat_completion_with_retry(
        timeout=90,
        tenant_id=tenant_id,
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": (
                "A mail asks for a list of lines to be entered into an ERP. Different senders head the "
                "same columns differently, and a mail may carry several tables (its body and Excel "
                "files - some are only supporting annexures, pivots or registers). Read the mail's "
                "words and every table, and decide which table holds the lines the mail asks to be "
                "entered - or, when those lines are split over several tables of the same kind (e.g. "
                "one Excel file per plant, FATP and MLB), every one of them. For each: which of its "
                "rows is the heading row, and which heading of that row means each wanted column - "
                "by meaning, not by the exact name (e.g. 'BOE', 'BOE #', 'WH.BOE NO' are the same; "
                "'RAW Material part no', 'Materials code', 'BOE PN', 'Sub Material' are a part "
                "number). When two headings could fit a column, pick the one the mail's purpose needs "
                "and say why. Give each heading exactly as it is written in the heading row. A wanted "
                "column the table really does not have is null. If you are not sure which tables or "
                'which heading is meant, say so in "unsure" - never guess. Reply with JSON: '
                '{"tables": [{"table": <table id>, "header_row": <row number>, '
                '"columns": {<wanted column>: <heading or null>}}], '
                '"why": <one short sentence for the operator: which tables and the choice made>, '
                '"unsure": <"" or what is unclear>}.')},
            {"role": "user", "content": (
                (f"What the operator says about these mails:\n{hint}\n\n" if hint else "")
                + f"Mail subject: {subject}\n\nMail text: {_plain_text(msg, 2500)}\n\n"
                f"Wanted columns: {json.dumps(wanted, ensure_ascii=False)}\n\n"
                "Tables:\n\n" + "\n\n".join(shown))},
        ],
        **reasoning_safe_chat_params(model, temperature=0, max_tokens=1200),
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    if str(data.get("unsure") or "").strip():
        return None, f"the AI was not sure: {str(data['unsure']).strip()[:300]}"
    answers = data.get("tables") if isinstance(data.get("tables"), list) else (
        [data] if data.get("table") else [])
    read: list[dict] = []
    said_all: list[str] = []
    for ans in answers[:10]:
        if not isinstance(ans, dict):
            continue
        t = next((x for x in tables if x["id"] == str(ans.get("table") or "").strip()), None)
        if t is None or any(r["id"] == t["id"] for r in read):
            continue
        try:
            h = int(ans.get("header_row"))
        except (TypeError, ValueError):
            return None, f"the AI gave no heading row for {t['name']}"
        if not 0 <= h < len(t["rows"]) - 1:
            return None, f"the AI's heading row is not in {t['name']}"
        headers = list(t["rows"][h])
        by_heading: dict[str, int] = {}
        for i, cell in enumerate(headers):
            by_heading.setdefault(norm(cell), i)
        picked = ans.get("columns") if isinstance(ans.get("columns"), dict) else {}
        col = {norm(c): i for i, c in enumerate(headers) if norm(c)}
        said, missing = [], []
        for w in wanted:
            heading = str(picked.get(w["column"]) or "").strip()
            idx = by_heading.get(norm(heading)) if heading else None
            if idx is None:
                if w["required"]:
                    missing.append(w["column"])
                continue
            col[norm(w["column"])] = idx        # the rest of the run reads it by its configured name
            said.append(f"{w['column']} <- \"{headers[idx]}\"")
        if missing:
            return None, ("the AI could not find " + ", ".join(missing) + f" in {t['name']}")
        width = len(headers)
        gi = col[norm(group_by)]
        rows = [(r + [""] * width)[:width] for r in t["rows"][h + 1:]]
        rows = [r for r in rows if any(c.strip() for c in r)
                and not norm(r[gi]).startswith(_TOTAL_ROW)]
        if not any(r[gi].strip() for r in rows):
            return None, f"{group_by} is empty on every line of {t['name']}"
        read.append({"id": t["id"], "name": t["name"], "headers": headers, "rows": rows, "col": col})
        said_all.append(f"{t['name']}: " + ", ".join(said))
    if not read:
        return None, "the AI found no table holding the lines"
    why = str(data.get("why") or "").strip()[:200]
    note = ("AI read " + "; ".join(said_all) + (f" ({why})" if why else ""))[:480]
    if len(read) == 1:
        r = read[0]
        return {"headers": r["headers"], "rows": r["rows"], "col": r["col"], "ai": True}, note
    # the lines split over several files of the same kind (FATP + MLB): one table, as the
    # normal reading does (mail_tables.combine lines them up by the configured column names)
    from app.core.mail_tables import combine

    return {**combine(read), "ai": True}, note


def read_again(db, run) -> str | None:
    """A run that read NO group (no table found - e.g. headed differently before the AI reading
    was switched on) read again from its kept mail, with the mailbox's setup as it is now. Only
    such a run: with nothing queued or entered, nothing can be entered twice. The old run is
    replaced by the new one. Returns the new run id (None = the mailbox's setup is off)."""
    from app.models.connected_mailbox import ConnectedMailbox
    from app.models.mail_table_run import MailTableRunItem

    if db.query(MailTableRunItem.id).filter(MailTableRunItem.run_id == run.id).first() is not None:
        raise ValueError("This mail's table was already read - run its failed BOEs again instead.")
    mailbox = db.get(ConnectedMailbox, run.mailbox_id) if run.mailbox_id else None
    if mailbox is None:
        raise ValueError("The mailbox this mail came to is no longer connected.")
    path = Path(run.eml_path or "")
    if not run.eml_path or not path.exists():
        raise ValueError("The mail itself was not kept, so it cannot be read again.")
    raw = path.read_bytes()
    message_id, sender, subject = run.message_id, run.sender or "", run.subject or ""
    db.delete(run)
    db.flush()
    new_id = create_from_mail(db, mailbox, message_id, sender, subject, raw)
    if new_id is None:
        db.rollback()
        raise ValueError("The mailbox's 'Enter the mail's table into the ERP' is switched off.")
    try:
        path.unlink()           # the new run keeps its own copy of the mail
    except OSError:
        pass
    return new_id


def create_from_mail(db, mailbox, message_id: str, sender: str, subject: str, raw: bytes) -> str | None:
    """Read the mail's table and queue its groups. Returns the run id, or None when the
    mailbox has no switched-on setup. A mail already taken is never taken twice."""
    from app.core.mail_tables import combine, excel_tables, find_table, group_rows
    from app.models.mail_table_run import MailTableRun, MailTableRunItem

    cfg = clean_config(getattr(mailbox, "table_run_config", None))
    if not cfg or not cfg["enabled"] or not cfg.get("script_id"):
        return None
    if db.query(MailTableRun).filter(MailTableRun.message_id == message_id).first() is not None:
        return None
    msg = email.message_from_bytes(raw)
    # one line: a long subject arrives folded (a line break after "WK -3"), and a line break
    # in the reply's Subject header stops the reply being sent at all (SIT, 9 Dec 2026)
    subject = " ".join((subject or "").split())
    run = MailTableRun(tenant_id=mailbox.tenant_id, mailbox_id=mailbox.id, name=cfg["name"],
                       message_id=message_id, sender=(sender or "")[:320],
                       subject=subject[:500], config=cfg, status="waiting")
    db.add(run)
    db.flush()
    eml = _dir() / f"{run.id}.eml"
    eml.write_bytes(raw)
    run.eml_path = str(eml)
    needed = needed_columns(cfg)
    # The documents first: Excel attachments, also inside attached mails (mail_tables.excel_tables);
    # the mail's body only when no Excel has the columns.
    found = excel_tables(msg, needed)
    table = combine(found) if found else find_table(_html_of(msg), needed)
    ai_note = ""
    if table is None and cfg.get("ai_read"):
        # headed differently from every name configured: the AI says which table and which
        # heading is which column; the values are still copied by code (ai_find_table)
        try:
            table, ai_note = ai_find_table(cfg, msg, subject, tenant_id=mailbox.tenant_id)
        except Exception as exc:  # noqa: BLE001 - nothing is entered on a reading that failed
            logger.exception("table run %s: the AI could not read the mail", run.id)
            table, ai_note = None, f"the AI reading failed ({str(exc)[:200]})"
    if table is None:
        run.status = "failed"
        run.note = ("No table in the mail's Excel attachments or body has every configured column: "
                    + ", ".join(" / ".join(n) for n in needed if isinstance(n, list))
                    + (f". AI reading: {ai_note}" if ai_note else "")
                    + ". Nothing was entered.")[:2000]
        db.commit()
        return run.id
    if ai_note:
        run.note = ai_note
    saved = {"headers": table["headers"], "rows": table["rows"]}
    if table.get("ai"):
        # which heading the AI said is which column - the reply reads the table by the same
        saved["col"] = table["col"]
    if table.get("sources"):
        saved["sources"] = table["sources"]
        if not ai_note:         # the AI's note already names every file it read
            run.note = ("Read from " + ", ".join(s["name"] for s in table["sources"]))[:480]
    run.table = saved
    groups = group_rows(table, cfg)
    run.groups_total = len(groups)
    decisions: dict[str, dict] = {}
    branch_field = ""
    if cfg.get("rules") and groups:
        from app.models.erp_script import ErpScript

        script = db.get(ErpScript, cfg["script_id"])
        branch_field = (getattr(script, "branch_field", None) or "").strip()
        try:
            to_decide = [g for g in groups if g["lines"]]
            mail_info, group_lines = rules_context(msg, table, to_decide)
            decisions = apply_rules(cfg["rules"], subject, to_decide, _branch_options(script),
                                    tenant_id=mailbox.tenant_id, mail=mail_info, lines=group_lines)
        except Exception as exc:  # noqa: BLE001 - never enter a group the rules did not decide
            logger.exception("table run %s: rules could not be applied", run.id)
            run.status = "failed"
            run.note = (f"The mailbox rules could not be applied ({str(exc)[:200]}). "
                        "Nothing was entered.")
            db.commit()
            return run.id
        taken = sum(1 for d in decisions.values() if d["enter"])
        run.note = ((run.note or "") + f" | Rules: {taken} to enter, "
                    f"{len(decisions) - taken} not entered").strip(" |")[:480]
    queue: list[str] = []
    for n, g in enumerate(groups):
        item = MailTableRunItem(run_id=run.id, position=n, group_key=g["key"][:200],
                                payload={"values": g["values"], "rows": g["rows"], "lines": g["lines"]})
        if g["existing"] and cfg.get("skip_existing", True):
            item.status, item.result = "skipped", g["existing"][:200]
            item.error = "The mail already has a result for this group - not entered again."
        elif not g["lines"]:
            # every line of it kept out by only_if (e.g. Custom House INMAA4, only INMAA1 entered)
            cond = cfg.get("only_if") or {}
            seen = ", ".join(sorted(set(g.get("left_out") or [])))
            item.status = "skipped"
            item.result = f"NOT ENTERED - {cond.get('column')} {seen}"[:200]
            item.error = (f"Not entered: {cond.get('column')} is {seen}; only "
                          f"{', '.join(cond.get('in') or [])} is entered (mailbox setting).")
            item.payload = {**item.payload, "left_out": True}
        elif g["key"] in decisions and not decisions[g["key"]]["enter"]:
            reason = decisions[g["key"]]["reason"] or "the mailbox rules"
            item.status = "skipped"
            item.result = f"NOT ENTERED - {reason}"[:200]
            item.error = f"Not entered by the mailbox rules: {reason}"
            item.payload = {**item.payload, "left_out": True, "rule": reason}
        elif g["key"] in decisions:
            d = decisions[g["key"]]
            values = dict(item.payload.get("values") or {})
            if branch_field and d["branch"]:
                # the script's branch rules read it from here (_branch_value keeps a value given)
                values[branch_field] = d["branch"]
            item.payload = {**item.payload, "values": values, "rule": d["reason"]}
            if d.get("note"):
                item.payload = {**item.payload, "assumed": d["note"]}
        db.add(item)
        db.flush()
        if item.status == "waiting":
            queue.append(item.id)
    run.status = "running" if queue else "done"
    db.commit()
    for item_id in queue:
        enqueue(item_id)
    if not queue:
        finalize(run.id)
    return run.id


# ---------------------------------------------------------------------------------------------
# 2. the queue
# ---------------------------------------------------------------------------------------------

def _redis():
    try:
        from app.core.erp_redis_queue import _redis as shared

        return shared()
    except Exception:  # noqa: BLE001
        return None


def enqueue(item_id: str) -> None:
    client = _redis()
    if client is not None:
        try:
            client.lpush(QUEUE_KEY, item_id)
            return
        except Exception:  # noqa: BLE001
            logger.warning("table run queue: Redis push failed - running in-process", exc_info=True)
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=DEFAULT_WORKERS, thread_name_prefix="tablerun")
    _pool.submit(run_item, item_id)


def queue_depth() -> dict:
    client = _redis()
    if client is None:
        return {"waiting": 0, "running": 0, "redis": False}
    try:
        return {"waiting": client.llen(QUEUE_KEY), "running": client.llen(PROCESSING_KEY), "redis": True}
    except Exception:  # noqa: BLE001
        return {"waiting": 0, "running": 0, "redis": False}


def requeue_orphans() -> int:
    client = _redis()
    if client is None:
        return 0
    n = 0
    while True:
        v = client.rpoplpush(PROCESSING_KEY, QUEUE_KEY)
        if v is None:
            return n
        n += 1


def _worker(name: str) -> None:
    client = _redis()
    while not _stop.is_set():
        try:
            item_id = client.brpoplpush(QUEUE_KEY, PROCESSING_KEY, timeout=5)
        except Exception:  # noqa: BLE001
            logger.warning("table run worker %s: queue read failed", name, exc_info=True)
            time.sleep(5)
            client = _redis()
            continue
        if not item_id:
            continue
        try:
            run_item(item_id)
        except Exception:  # noqa: BLE001
            logger.exception("table run item %s crashed", item_id)
        finally:
            try:
                client.lrem(PROCESSING_KEY, 1, item_id)
            except Exception:  # noqa: BLE001
                pass


def start(workers: int = DEFAULT_WORKERS) -> None:
    """Start the workers (ERP-role singleton only). Items a dead process was running go back
    on the queue first; items still marked running in the database with nothing behind them
    are queued again too. Answers a restart cut off are sent now (_resume_replies)."""
    threading.Thread(target=_resume_replies, name="tablerun-replies", daemon=True).start()
    if _redis() is None:
        _requeue_db_leftovers()
        return
    n = requeue_orphans()
    if n:
        logger.info("table run queue: %d interrupted item(s) back on the queue", n)
    for k in range(max(1, workers)):
        t = threading.Thread(target=_worker, args=(f"tablerun-{k + 1}",), daemon=True)
        t.start()
        _workers.append(t)


def _resume_replies() -> None:
    """A run whose groups have all finished but whose answer was never sent - the process went
    away while sending it (a deploy, 9 Dec 2026: the reply was lost, with no error to show) - is
    finished now. finalize() does nothing for a run that still has groups to run."""
    from datetime import timedelta

    from app.db.session import SessionLocal
    from app.models.mail_table_run import MailTableRun

    time.sleep(20)  # let the app finish starting
    db = SessionLocal()
    try:
        since = _now() - timedelta(days=7)
        ids = [r.id for r in db.query(MailTableRun).filter(
            MailTableRun.replied_at.is_(None), MailTableRun.reply_error.is_(None),
            MailTableRun.created_at >= since).all() if (r.config or {}).get("reply")]
    finally:
        db.close()
    for run_id in ids:
        try:
            finalize(run_id)
        except Exception:  # noqa: BLE001
            logger.exception("table run %s: could not finish after the restart", run_id)


def _requeue_db_leftovers() -> None:
    from app.db.session import SessionLocal
    from app.models.mail_table_run import MailTableRunItem

    db = SessionLocal()
    try:
        ids = [i.id for i in db.query(MailTableRunItem).filter(
            MailTableRunItem.status.in_(("waiting", "running"))).all()]
    finally:
        db.close()
    for i in ids:
        enqueue(i)


# ---------------------------------------------------------------------------------------------
# 3. one group = one ERP run
# ---------------------------------------------------------------------------------------------

def _wait_for_load(max_wait: float = 600) -> None:
    """Do not start another browser on a server that is already flat out."""
    if not hasattr(os, "getloadavg"):
        return
    limit = (os.cpu_count() or 2) * 1.5
    waited = 0.0
    while waited < max_wait:
        try:
            if os.getloadavg()[0] <= limit:
                return
        except OSError:
            return
        time.sleep(10)
        waited += 10


def _branch_value(script, values: dict) -> None:
    """A script routed by branch needs the branch: the script's own first AI rule answers it
    (SOFTLINK Ex-Bond: the login branch from the Custom House)."""
    field = (getattr(script, "branch_field", None) or "").strip()
    if not field or values.get(field):
        return
    from app.core.llm import resolve_ai_value

    for st in script.steps or []:
        if st.get("prompt") and not st.get("disabled"):
            values[field] = resolve_ai_value(st["prompt"], values, st.get("options"),
                                             tenant_id=script.tenant_id) or ""
            return


def run_item(item_id: str) -> None:
    from app.core import branch_sessions
    from app.core.browser import play_steps
    from app.core.erp_session import script_slot
    from app.db.session import SessionLocal
    from app.models.erp_script import ErpScript
    from app.models.mail_table_run import MailTableRun, MailTableRunItem

    db = SessionLocal()
    try:
        item = db.get(MailTableRunItem, item_id)
        if item is None or item.status not in ("waiting", "running"):
            return
        run = db.get(MailTableRun, item.run_id)
        cfg = run.config or {}
        script = db.get(ErpScript, cfg.get("script_id"))
        if script is None:
            _finish(db, item, "failed", error="The ERP script set for this mailbox no longer exists.")
            return
        _wait_for_load()
        item.status, item.started_at, item.attempts = "running", _now(), (item.attempts or 0) + 1
        item.error = None
        if run.status == "waiting":
            run.status = "running"
        db.commit()

        payload = item.payload or {}
        values = {k: str(v) for k, v in (payload.get("values") or {}).items()}
        rows = {k: [str(x) for x in v] for k, v in (payload.get("rows") or {}).items()}
        _branch_value(script, values)
        steps = list(script.steps or [])
        dry = bool(cfg.get("dry_run"))
        if dry and cfg.get("dry_run_before_step"):
            steps = steps[:max(0, int(cfg["dry_run_before_step"]) - 1)]

        branch = branch_sessions.branch_for_job(db, script, values)
        if branch is not None and branch.get("missing"):
            # The script IS routed by branch, but this group's branch has no login (e.g. the rules
            # chose Bangalore and no Bangalore login is set up). Never fall back to the script's
            # own login: its "kill the other session" step logs the live branch user out (SIT,
            # 12 Dec 2026). Failed with the reason; Retry once the login is there.
            _finish(db, item, "failed", error=str(branch["missing"])[:500])
            return
        if branch is not None:
            result = branch_sessions.play_on_branch(branch, lambda sess: play_steps(
                script.url, None, steps, values, headless=True, rows=rows,
                checkpoint_index=script.checkpoint_index, branch_session=sess, ai_scope="marked"))
        else:
            # No live branch login: the script's own login, one run at a time - a second
            # login with the same ERP user would log the first one out.
            with script_slot(script.id, shared_login=False):
                result = play_steps(script.url, None, steps, values, headless=True, rows=rows,
                                    ai_scope="marked")

        item = db.get(MailTableRunItem, item_id)
        shot = (result or {}).get("screenshot")
        if shot:
            try:
                import base64

                p = _dir() / f"{item.run_id}_{item.id}.png"
                p.write_bytes(base64.b64decode(shot))
                item.screenshot_path = str(p)
            except Exception:  # noqa: BLE001
                pass
        run_log = "\n".join(str(x) for x in ((result or {}).get("log") or []))
        item.run_log = run_log[-20000:] or None
        captured = (result or {}).get("captured") or {}
        got = ((captured.get(cfg.get("result_capture") or "") or {}).get("value") or "").strip()
        status = (result or {}).get("status")
        if dry:
            if status == "ok":
                _finish(db, item, "done", result=f"DRY RUN - stopped before step {cfg.get('dry_run_before_step') or 'end'}, nothing saved")
            else:
                _finish(db, item, "failed", error=_reason(result))
        elif got:
            _finish(db, item, "done", result=got, error=_left_after_save(result))
            _bill_entry(db, item)
        elif _reached_success_check(result):
            # Every step up to the job-number read ran - Save included - but no number came
            # back. The entry may well BE in the ERP (9 Dec 2026: six BOEs saved this way), so
            # it is never filed again by itself: "check" until a person enters the number or
            # says to run it again.
            _finish(db, item, "check", error=("Saved in the ERP? It reached the job-number read but "
                                              "no number came back. Check the ERP and enter the "
                                              "job number, or run it again only if it is not there."))
        else:
            _finish(db, item, "failed", error=_reason(result) or "The ERP gave no job number.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("table run item %s failed", item_id)
        try:
            db.rollback()
            item = db.get(MailTableRunItem, item_id)
            if item is not None:
                _finish(db, item, "failed", error=f"Could not run: {exc}"[:500])
        except Exception:  # noqa: BLE001
            pass
    finally:
        db.close()


_NOT_DONE = re.compile(r"^step (\d+) (\w+)(?: FAILED: |: (?=not on this screen|value ))(.*)", re.S)


def _left_after_save(result: dict | None) -> str | None:
    """The job is in the ERP under its number, but something the script types AFTER that did not go
    in (Ex-Bond: packages and weight). Said beside the number, so a person completes that job -
    it is never entered again. None when everything went in, or the script types nothing there."""
    lines = [str(x) for x in (result or {}).get("log") or []]
    # the job number is the last thing such a script reads
    read = max((n for n, x in enumerate(lines) if re.match(r"step \d+ get_text (?:ok|\S+ = )", x)), default=None)
    if read is None:
        return None
    missed = []
    for text in lines[read + 1:]:
        m = _NOT_DONE.match(text)
        if m and m.group(2) in ("fill", "select", "autocomplete", "click", "submit"):
            missed.append(f"step {m.group(1)} ({m.group(2)}): {' '.join(m.group(3).split())[:120]}")
    if not missed:
        return None
    return ("Saved in the ERP, but not complete - fill this in by hand: " + "; ".join(missed[:4]))[:500]


def _reached_success_check(result: dict | None) -> bool:
    """The run got as far as its success check (after Save) and only that failed."""
    return "never came through" in str((result or {}).get("reason") or "")


_ALERT = re.compile(r"ALERT: the ERP raised an? \w+ - (['\"])(.*)\1 - (?:accepted|dismissed)")


def _reason(result: dict | None) -> str:
    """The ACTUAL reason a run stopped - the words that go to the run screen and the reply mail:
    the robot's own reason, what the ERP itself said in its pop-ups during the run, and (when
    the reason is a general one) the step it stopped at. The AI's diagnosis is a guess, used
    only when nothing else says why (18 Dec 2026: "a reason, not a random one")."""
    r = result or {}
    reason = " ".join(str(r.get("reason") or r.get("error") or "").split())
    said: list[str] = []
    for line in r.get("log") or []:
        m = _ALERT.search(str(line))
        text = " ".join(m.group(2).split()) if m else ""
        if text and text not in said and text not in reason:
            said.append(text)
    parts = [reason] if reason else []
    if said:
        parts.append("The ERP said: " + " / ".join(f'"{t}"' for t in said[-3:]) + ".")
    steps = [str(x) for x in (r.get("failed_steps") or []) if x]
    if steps and not any(st in reason for st in steps):
        parts.append("Stopped at: " + ", ".join(steps[:3]) + ".")
    if not parts:
        if r.get("ai_diagnosis"):
            parts.append(" ".join(str(r["ai_diagnosis"]).split()))
        else:
            for line in reversed(r.get("log") or []):
                if "FAIL" in str(line).upper():
                    parts.append(" ".join(str(line).split()))
                    break
    return " ".join(parts)[:2000]


def _bill_entry(db, item, run=None) -> None:
    """Billing: one Ex-Bond ERP entry made - the item finished with a job number, by the robot or
    typed by a person (23 Dec 2026, ₹ per entry on "Usage based"). Once per item (addon_usage is
    unique per item): a re-run or a corrected number never counts twice. Never on a dry run."""
    try:
        from app.core.billing import record_addon_use
        from app.models.addon_usage import EXBOND
        from app.models.mail_table_run import MailTableRun

        run = run or db.get(MailTableRun, item.run_id)
        if run is None or not run.tenant_id or not (item.result or "").strip() or (item.result or "").startswith("DRY RUN"):
            return
        record_addon_use(db, tenant_id=run.tenant_id, kind=EXBOND, ref=item.id, at=item.finished_at)
    except Exception:  # noqa: BLE001 - billing never stops the run
        logger.exception("table run item %s: the ERP entry was not recorded for billing", item.id)


def _finish(db, item, status: str, *, result: str | None = None, error: str | None = None) -> None:
    item.status, item.finished_at = status, _now()
    if result is not None:
        item.result = result[:200]
    # the error is the exact reason the ERP run stopped, nothing put in front of it: what the
    # rules assumed ("took it as Chennai") stays in the payload, never mixed into the reason
    # the reply mail shows for the BOE (18 Dec 2026)
    item.error = error
    db.commit()
    finalize(item.run_id)


# ---------------------------------------------------------------------------------------------
# 4-5. every group finished -> the answer mail
# ---------------------------------------------------------------------------------------------

def finalize(run_id: str) -> None:
    """When no group is waiting or running: set the run's status and reply (once)."""
    from app.db.session import SessionLocal
    from app.models.mail_table_run import MailTableRun, MailTableRunItem

    with _finalize_lock:
        db = SessionLocal()
        try:
            run = db.query(MailTableRun).filter(MailTableRun.id == run_id).with_for_update().first()
            if run is None:
                return
            items = db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run_id).all()
            if not items:
                # nothing was read (no table with the columns): the run stays failed with its
                # note and is never answered - after a restart _resume_replies used to send
                # such a run an empty reply and mark it done (SIT, 11 Dec 2026)
                return
            if any(i.status in ("waiting", "running") for i in items):
                return
            incomplete = any(i.status in ("failed", "check") for i in items)
            run.status = "failed" if incomplete else "done"
            db.commit()
            cfg = run.config or {}
            if cfg.get("reply") and run.replied_at is None:
                if incomplete and cfg.get("reply_only_complete", True):
                    # waits: a person fixes the groups (job number typed in / run again - the
                    # reply then goes by itself) or sends it as it is (Send the reply now)
                    logger.info("table run %s: reply waits - not every group has its result", run_id)
                    return
                send_reply(db, run, items)
        finally:
            db.close()


def _results(items) -> dict[str, str]:
    out = {}
    for i in items:
        if i.status in ("done", "skipped") and i.result:
            out[i.group_key] = i.result
        elif i.status == "check":
            out[i.group_key] = "CHECK ERP - " + " ".join((i.error or "saved, job no not read").split())[:1500]
        elif i.status == "failed":
            # the whole reason, as the screen shows it - never cut to its first words
            out[i.group_key] = "FAILED - " + " ".join((i.error or "no job number").split())[:1500]
    return out


def reply_parts(run, items) -> tuple[str, str, list[tuple[str, list[str], list[list[str]]]]]:
    """(intro, html, sections) of the answer mail - one section (title, headers, rows) per source
    file when the table came from several Excel files (FATP, MLB), else one untitled section."""
    from app.core.mail_tables import _alternatives, match_columns, norm, reply_html, result_table

    cfg = run.config or {}
    t = run.table or {"headers": [], "rows": []}
    sources = t.get("sources") or []
    # by the same headings the run read it by - "BOE" in a file where the setup says "WH.BOE NO"
    # (or by the headings the AI chose, kept with the table when it read the mail - ai_find_table)
    col = t.get("col") \
        or match_columns(t["headers"], _alternatives(needed_columns(clean_config(cfg) or cfg))) \
        or {norm(c): i for i, c in enumerate(t["headers"]) if norm(c)}
    table = {"headers": t["headers"], "rows": t["rows"], "col": col,
             "starts": [s["start"] for s in sources]}
    headers, rows = result_table(table, cfg, _results(items))
    if sources:
        sections = [(s["name"], headers, rows[s["start"]:s["end"]]) for s in sources]
    else:
        sections = [("", headers, rows)]
    left_out = sum(1 for i in items if i.status == "skipped" and (i.payload or {}).get("left_out"))
    ok = sum(1 for i in items if i.status in ("done", "skipped")) - left_out
    failed = sum(1 for i in items if i.status == "failed")
    check = sum(1 for i in items if i.status == "check")
    cond = cfg.get("only_if") or {}
    intro = (f"{cfg.get('name') or 'ERP'} entries for this mail: {ok} of {len(items) - left_out} done"
             + ((f", {left_out} not entered - {cond.get('column')} is not "
                 f"{' / '.join(cond.get('in') or [])} (marked NOT ENTERED below)" if cond
                 else f", {left_out} not entered (marked NOT ENTERED below)") if left_out else "")
             + (f", {check} to check in the ERP (marked CHECK ERP below)" if check else "")
             + (f", {failed} failed (marked FAILED below)" if failed else "") + ".")
    if cfg.get("dry_run"):
        intro = "DRY RUN - nothing was saved in the ERP. " + intro
    return intro, reply_html(intro, sections), sections


def _smtp_host(mailbox) -> str:
    if (mailbox.provider or "") == "gmail":
        return "smtp.gmail.com"
    host = (mailbox.host or "").strip()
    return ("smtp" + host[4:]) if host.startswith("imap") else ("smtp.zoho.com" if not host else host)


def send_reply(db, run, items, *, to_sender: bool = False) -> str | None:
    """The answer, to the sender only, from the mailbox that received the mail, as a reply
    to it - the table in the body and as an Excel file. to_sender: always to the mail's own
    sender (its Reply-To), never the setup's "Send replies to" test address - the end user's
    "Send the reply again" on Ex-Bond Jobs (18 Dec 2026). Returns the address it went to."""
    from app.core.mail_crypto import decrypt_secret
    from app.core.mail_tables import reply_xlsx
    from app.models.connected_mailbox import ConnectedMailbox

    try:
        mailbox = db.get(ConnectedMailbox, run.mailbox_id) if run.mailbox_id else None
        if mailbox is None:
            raise RuntimeError("the mailbox is no longer connected")
        original = email.message_from_bytes(Path(run.eml_path).read_bytes()) if run.eml_path else None
        # "Send replies to" on the mailbox's setup wins; otherwise the sender (its Reply-To).
        # Today's setup, not the copy the run took when the mail was read: a test address
        # cleared later still sent an older mail's reply to it (MLB Ex-Bond, 19 Dec 2026).
        live_cfg = getattr(mailbox, "table_run_config", None)
        reply_to = (live_cfg.get("reply_to") if isinstance(live_cfg, dict)
                    else (run.config or {}).get("reply_to"))
        to = ("" if to_sender else (reply_to or "").strip()) or parseaddr(
            (original.get("Reply-To") if original else None) or run.sender or "")[1] or run.sender
        if not to:
            raise RuntimeError("the mail has no sender address to reply to")
        intro, html, sections = reply_parts(run, items)
        subject = " ".join((run.subject or "").split())   # never a line break in a header
        if not subject.lower().startswith("re:"):
            subject = "Re: " + subject
        msg = EmailMessage()
        msg["From"] = mailbox.email
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=(mailbox.email.split("@")[-1] or None))
        if run.message_id:
            msg["In-Reply-To"] = run.message_id
            refs = " ".join(((original.get("References") if original else "") or "").split())
            msg["References"] = (refs + " " + run.message_id).strip()
        msg.set_content(intro + "\n\nThe table with the job numbers is in this mail and attached as Excel.")
        msg.add_alternative(html, subtype="html")
        stamp = datetime.now().strftime("%d-%m-%Y %H%M")
        # One Excel per source file (FATP, MLB ...), named after it; one for a body table.
        for title, headers, rows in sections:
            src = Path(title.split(" / ")[0]).stem if title else ""
            src = "".join(ch for ch in src if ch.isalnum() or ch in " -_.")[:80].strip()
            fname = f"{src} - job numbers {stamp}.xlsx" if src else f"{run.name or 'Result'} job numbers {stamp}.xlsx"
            msg.add_attachment(reply_xlsx(headers, rows, sheet=run.name or "Result"),
                               maintype="application",
                               subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               filename=fname)
        password = decrypt_secret(mailbox.app_password_encrypted)
        with smtplib.SMTP_SSL(_smtp_host(mailbox), 465, context=ssl.create_default_context(),
                              timeout=30) as smtp:
            smtp.login(mailbox.email, password)
            smtp.send_message(msg)
        run.replied_at, run.reply_error = _now(), None
        db.commit()
        logger.info("table run %s: reply sent to %s", run.id, to)
        return to
    except Exception as exc:  # noqa: BLE001
        logger.exception("table run %s: reply could not be sent", run.id)
        db.rollback()
        run.reply_error = str(exc)[:500]
        db.commit()
        return None


# ---------------------------------------------------------------------------------------------
# screen helpers
# ---------------------------------------------------------------------------------------------

def is_stuck(item) -> bool:
    if item.status != "running" or not item.updated_at:
        return False
    upd = item.updated_at if item.updated_at.tzinfo else item.updated_at.replace(tzinfo=timezone.utc)
    return (_now() - upd).total_seconds() > STUCK_MINUTES * 60


def retry_items(db, run, item_ids: list[str] | None = None) -> int:
    """Put failed / stuck items back on the queue; the reply is sent again when all finish.

    A "check" item (it may already be saved in the ERP) is only run again when it is named
    explicitly - never by "run all failed again" - so nothing is filed twice by accident."""
    from app.models.mail_table_run import MailTableRunItem

    q = db.query(MailTableRunItem).filter(MailTableRunItem.run_id == run.id)
    items = [i for i in q.all()
             if ((i.status == "failed" or is_stuck(i)) and (not item_ids or i.id in item_ids))
             or (i.status == "check" and item_ids and i.id in item_ids)]
    for i in items:
        i.status, i.error, i.finished_at = "waiting", None, None
    if items:
        run.status, run.replied_at, run.reply_error = "running", None, None
    db.commit()
    for i in items:
        enqueue(i.id)
    return len(items)


def set_result(db, item, result: str) -> None:
    """A person entered the job number (read off the ERP): the item is done with it, and the
    reply goes again once nothing is left running."""
    from app.models.mail_table_run import MailTableRun

    item.status, item.result, item.error, item.finished_at = "done", result.strip()[:200], None, _now()
    run = db.get(MailTableRun, item.run_id)
    run.replied_at, run.reply_error = None, None
    db.commit()
    _bill_entry(db, item, run)
    finalize(run.id)


def run_out(run, items) -> dict:
    counts: dict[str, int] = {}
    for i in items:
        counts[i.status] = counts.get(i.status, 0) + 1
    stuck = sum(1 for i in items if is_stuck(i))
    return {
        "id": run.id, "name": run.name, "mailbox_id": run.mailbox_id, "sender": run.sender,
        "subject": run.subject, "status": run.status, "groups_total": run.groups_total,
        "counts": counts, "stuck": stuck, "note": run.note,
        "dry_run": bool((run.config or {}).get("dry_run")),
        # finished, reply on, not sent: it is waiting for every group's result (or a person)
        "reply_waiting": bool((run.config or {}).get("reply") and run.replied_at is None
                              and run.status in ("done", "failed")
                              and not any(i.status in ("waiting", "running") for i in items)),
        "replied_at": run.replied_at.isoformat() if run.replied_at else None,
        "reply_error": run.reply_error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }


def item_out(i) -> dict:
    p = i.payload or {}
    return {
        "id": i.id, "position": i.position, "group_key": i.group_key, "status": i.status,
        "stuck": is_stuck(i), "result": i.result, "error": i.error, "attempts": i.attempts,
        "lines": len(p.get("lines") or []), "values": p.get("values") or {}, "rows": p.get("rows") or {},
        "has_screenshot": bool(i.screenshot_path),
        "started_at": i.started_at.isoformat() if i.started_at else None,
        "finished_at": i.finished_at.isoformat() if i.finished_at else None,
    }


def config_summary(cfg: dict | None) -> str:
    return json.dumps(clean_config(cfg) or {}, ensure_ascii=False)
