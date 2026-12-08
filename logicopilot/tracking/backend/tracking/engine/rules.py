"""When to check what (Phase 1, India side). Pure functions - tested without sites or Redis.

Stages of a tracked container (tracking/models.py STAGES):
  WAIT_IGM       ICEGATE, from 5 days before the expected arrival; with NO expected arrival, once a day
                 from the day it was added (a missing ETA never blocks the IGM check). No IGM after
                 IGM_GIVE_UP_DAYS -> STOPPED ("IGM not found" list for a person).
  WAIT_INWARD    ICEGATE every few hours until the inward date.
  WAIT_PORT_IN   terminals (the one already seen for this container, else all four) + LDB.
  WAIT_PORT_OUT  the same terminal + LDB.
  WAIT_CFS_IN    LDB.  WAIT_CFS_OUT  LDB.  After port out, no CFS in within CFS_WAIT_DAYS = DONE
                 (delivered direct from the port).
A container known only by its BL (no container number yet - e.g. from the ERP register) goes as far
as inward; the terminals need the container number.

Port fallback (2026-12-08): ICEGATE is asked by BL - with no MBL, by the HBL, which it often cannot find
for a consolidation. A shipment WITH a container whose IGM is still not found PORT_FALLBACK_DAYS after
its ETA (FALLBACK_NO_ETA_DAYS after it was added, with no ETA) is also checked at the terminals + LDB by
container. While the IGM is missing ICEGATE keeps being asked, also once the box is at the port / CFS.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

IGM_LEAD_DAYS = 5
IGM_GIVE_UP_DAYS = 45
PORT_GIVE_UP_DAYS = 30
CFS_WAIT_DAYS = 7
PORT_FALLBACK_DAYS = 3
FALLBACK_NO_ETA_DAYS = 7
EVERY = {"WAIT_IGM": timedelta(hours=6), "WAIT_IGM_NO_ETA": timedelta(days=1), "WAIT_INWARD": timedelta(hours=6),
         "WAIT_PORT_IN": timedelta(hours=4), "WAIT_PORT_OUT": timedelta(hours=4), "WAIT_CFS_IN": timedelta(hours=6),
         "WAIT_CFS_OUT": timedelta(hours=6)}
TERMINALS = ("dpw", "citpl", "adani_kattupalli", "adani_ennore")
ORDER = ("IGM", "INWARD", "PORT_IN", "PORT_OUT", "CFS_IN", "CFS_OUT")
STAGE_AFTER = {"IGM": "WAIT_INWARD", "INWARD": "WAIT_PORT_IN", "PORT_IN": "WAIT_PORT_OUT", "PORT_OUT": "WAIT_CFS_IN",
               "CFS_IN": "WAIT_CFS_OUT", "CFS_OUT": "DONE"}
RETRY = (timedelta(minutes=30), timedelta(hours=1), timedelta(hours=2), timedelta(hours=4))


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def stage_for(event_types: set[str]) -> str:
    """The stage after the furthest event seen (events may arrive out of order)."""
    done = [e for e in ORDER if e in event_types]
    return STAGE_AFTER[done[-1]] if done else "WAIT_IGM"


def port_fallback_due(stage: str, *, has_container: bool, eta: datetime | None, created_at: datetime,
                      at: datetime) -> bool:
    """Still before the port, with a container, and the IGM overdue: check the terminals by container too."""
    if stage not in ("WAIT_IGM", "NEW", "WAIT_INWARD") or not has_container:
        return False
    eta, created_at, at = _aware(eta), _aware(created_at), _aware(at)
    due = eta + timedelta(days=PORT_FALLBACK_DAYS) if eta else created_at + timedelta(days=FALLBACK_NO_ETA_DAYS)
    return at >= due


def sites_for(stage: str, *, has_container: bool, terminal_site: str = "", port_fallback: bool = False,
              igm_missing: bool = False, has_bl: bool = True) -> list[str]:
    """port_fallback: the IGM is overdue - the terminals + LDB too, before inward. igm_missing (with a BL):
    ICEGATE keeps being asked at the port / CFS stages."""
    port = ([terminal_site] if terminal_site else list(TERMINALS)) + ["ldb"]
    if stage in ("WAIT_IGM", "NEW", "WAIT_INWARD"):
        return ["icegate"] + (port if port_fallback and has_container else [])
    late_igm = ["icegate"] if igm_missing and has_bl else []
    if not has_container:
        return late_igm if stage not in ("DONE", "STOPPED") else []
    if stage in ("WAIT_PORT_IN", "WAIT_PORT_OUT"):
        return port + late_igm
    if stage in ("WAIT_CFS_IN", "WAIT_CFS_OUT"):
        return ["ldb"] + late_igm
    return []


def next_check(stage: str, *, at: datetime, created_at: datetime, eta: datetime | None,
               stage_since: datetime | None = None) -> tuple[datetime | None, str]:
    """(when to check next, stage) - the stage may change to STOPPED / DONE here (give-up rules)."""
    at, created_at, eta = _aware(at), _aware(created_at), _aware(eta)
    since = _aware(stage_since) or created_at
    if stage in ("WAIT_IGM", "NEW"):
        if at - created_at > timedelta(days=IGM_GIVE_UP_DAYS):
            return None, "STOPPED"
        if eta is None:
            return at + EVERY["WAIT_IGM_NO_ETA"], "WAIT_IGM"
        start = eta - timedelta(days=IGM_LEAD_DAYS)
        return (start if at < start else at + EVERY["WAIT_IGM"]), "WAIT_IGM"
    if stage in ("WAIT_PORT_IN", "WAIT_PORT_OUT") and at - since > timedelta(days=PORT_GIVE_UP_DAYS):
        return None, "STOPPED"
    if stage == "WAIT_CFS_IN" and at - since > timedelta(days=CFS_WAIT_DAYS):
        return None, "DONE"
    if stage in EVERY:
        return at + EVERY[stage], stage
    return None, stage


def igm_not_due(*, at: datetime, created_at: datetime, eta: datetime | None) -> tuple[datetime | None, str] | None:
    """None = check ICEGATE now. Else (next check, stage): wait for ETA - 5 days, or STOPPED after 45 days."""
    at, created_at, eta = _aware(at), _aware(created_at), _aware(eta)
    if at - created_at > timedelta(days=IGM_GIVE_UP_DAYS):
        return None, "STOPPED"
    if eta is not None and at < eta - timedelta(days=IGM_LEAD_DAYS):
        return eta - timedelta(days=IGM_LEAD_DAYS), "WAIT_IGM"
    return None


def retry_after(fail_count: int) -> timedelta:
    return RETRY[min(max(fail_count, 1), len(RETRY)) - 1]
