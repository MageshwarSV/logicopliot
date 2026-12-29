"""Read-only ERP work (the ERP job register, the OOC quotation read) on the branch logins that are already
logged in, instead of the spare login (25 Dec 2026: there is no spare ERP user any more).

A branch login is kept on by its keeper (branch_sessions.py) for ERP entry. A read opens its own browser on
the saved session: no login, no logout, every sign-out blocked, "kill the other session?" never answered OK.

ERP entry always comes first:
  - a read starts a piece of work only when nothing is entering or waiting on that login;
  - it looks again before every piece (one job, one branch-day) and steps aside when an entry has come;
  - alone=True (anything that searches the ERP's job list, which is one per login) holds every tab for that one
    piece, so an entry that arrives waits for its end - about half a minute. alone=False holds one tab only.

Which login the reads use is a switch: SaaS Admin > ERP Script Management > Spare login.
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

BRANCH, SPARE = "branch", "spare"
IDLE_WAIT_S = 20 * 60        # how long a read waits for the login to fall quiet before it gives up this turn
STEP_ASIDE_S = 2.5           # tabs stay free this long between two pieces: a waiting entry looks every second
POLL_S = 5
# branch login name -> the code its ERP job numbers start with, beside erp_learning_queue.BRANCH_CODES
MORE_CODES = {"HYDERABAD": "HYD", "CHENNAI FTWZ": "FTWZ", "COCHIN": "COK", "TUTICORIN": "TUT"}


class NotNow(RuntimeError):
    """The branch login is busy or not live: nothing is wrong with the work, it is read at a later turn."""


def reads_with(db) -> str:
    """BRANCH or SPARE (the default, as before)."""
    from app.models.system_setting import SystemSetting

    row = db.query(SystemSetting.erp_spare_login).first()
    return BRANCH if row and (row[0] or {}).get("reads_with") == BRANCH else SPARE


def sessions(db, tenant_id: str) -> list[dict]:
    """The customer's branch logins that are switched on, those with most tabs first."""
    from app.core.erp_learning import schedule
    from app.core.erp_learning_queue import BRANCH_CODES
    from app.models.erp_branch_session import ErpBranchSession as B

    codes = {**BRANCH_CODES, **MORE_CODES,
             **{str(k).strip().upper(): str(v).strip().upper() for k, v in (schedule(db).get("branch_codes") or {}).items()}}
    rows = db.query(B).filter(B.tenant_id == tenant_id, B.enabled.is_(True)).all()
    out = [{"id": b.id, "branch": b.branch.strip(), "code": codes.get(b.branch.strip().upper(), ""),
            "max_tabs": max(1, int(b.max_tabs or 1))} for b in rows]
    return sorted(out, key=lambda b: (-b["max_tabs"], b["branch"]))


def by_code(db, tenant_id: str) -> dict[str, dict]:
    """ERP job number code (MAA) -> the branch login that lists those jobs."""
    out: dict[str, dict] = {}
    for b in sessions(db, tenant_id):
        if b["code"]:
            out.setdefault(b["code"], b)
    return out


def _take_all(bs: dict) -> list | None:
    """Every tab of the login, or None when an entry runs or waits on it."""
    from app.core import branch_sessions as bsm
    from app.core.erp_redis_queue import queue_depth
    from app.core.erp_session import _take

    try:
        if queue_depth().get("waiting"):
            return None
    except Exception:  # noqa: BLE001 - the tab locks below still decide
        pass
    if bsm._priority_waiting(bs["id"]):
        return None
    got = []
    for k in range(bs["max_tabs"]):
        g = _take(str(bsm._dir() / f"branch_{bs['id']}.tab{k}.lock"), wait_seconds=0)
        if g is None:
            _drop_all(got)
            return None
        got.append(g)
    return got


def _drop_all(got: list) -> None:
    from app.core.erp_session import _drop

    for g in got:
        _drop(g)


class Turn:
    """The right to do one piece of read-only work on a branch login now."""

    def __init__(self, bs: dict, *, alone: bool, wait_s: float = IDLE_WAIT_S, sleep=time.sleep, clock=time.monotonic):
        self.bs, self.alone, self.wait_s, self.sleep, self.clock = bs, alone, wait_s, sleep, clock
        self.held: list = []

    def take(self, should_stop=None) -> bool:
        """Wait for a quiet moment. False = it stayed busy (or a person pressed Stop)."""
        until = self.clock() + self.wait_s
        while True:
            got = _take_all(self.bs)
            if got is not None:
                self.held = got if self.alone else got[:1]
                if not self.alone:
                    _drop_all(got[1:])
                return True
            if self.clock() >= until or (should_stop is not None and should_stop()):
                return False
            self.sleep(POLL_S)

    def again(self, should_stop=None) -> bool:
        """Before the next piece: let a waiting entry in first, then wait for a quiet moment."""
        self.release()
        self.sleep(STEP_ASIDE_S)
        return self.take(should_stop)

    def release(self) -> None:
        got, self.held = self.held, []
        _drop_all(got)

    def busy(self) -> NotNow:
        return NotNow(f"The {self.bs['branch']} branch login was busy with ERP entries - read at the next turn")


def live(bs: dict) -> dict:
    """The login's saved session, for a browser of our own. NotNow when it is not logged in."""
    from app.core.branch_sessions import live_state

    state, url = live_state(bs["id"], bs["branch"])
    if state is None:
        raise NotNow(f"The {bs['branch']} branch login is not live now - read at the next turn")
    return {"state": state, "url": url, "name": bs.get("code") or bs["branch"]}


def lost(bs: dict) -> None:
    """The session looked dead: its keeper checks it, and logs in again only if it really is."""
    from app.core.branch_sessions import report_lost

    report_lost(bs["id"])


def keep_signed_in(handler, guard):
    """A request handler that never lets a sign-out through (the login belongs to ERP entry)."""
    from app.core import erp_explorer as ex

    def handle(route):
        words = ex.url_words(route.request.url)
        if {"sign", "out"} <= words or {"log", "out"} <= words or words & {"logout", "logoff", "signout"}:
            guard.blocked.append({"method": route.request.method, "url": ex._short_url(route.request.url),
                                  "why": "sign-out blocked: this is a branch login"})
            return route.abort()
        return handler(route)
    return handle
