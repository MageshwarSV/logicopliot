"""The ERP connector interface.

A connector says WHAT it can do (capabilities) and does it:
  pull_final(job_ref, folder)  - read-only: fetch the ERP's final data for one job as a file
                                 (Live IMPEX: the "Download Job Data" Excel). Returns its path.
  push / screen_action         - later phases; not part of the learning loop.

Every connector reads the ERP only with the ERP login meant for it (for Live IMPEX the spare
explorer user), never the robot's login, and never changes a job. Values are translated to
template fields by app/core/erp_field_map.py, so nothing after the pull knows which ERP it was.
"""
from __future__ import annotations

import re
from pathlib import Path


class NotSupported(RuntimeError):
    """This connector cannot do that (yet)."""


class ErpConnector:
    name: str = ""
    aliases: tuple[str, ...] = ()
    # pull: how final data comes out ("excel_download" | "" = cannot)
    # push: how Cargora's data goes in ("excel_upload" | "screens" | "")
    # screen_map: whether the read-only explorer knows its screens
    capabilities: dict = {"pull": "", "push": "", "screen_map": False}

    def can(self, what: str) -> bool:
        return bool(self.capabilities.get(what))

    def pull_final(self, job_ref: str, folder: str | Path, *, tenant_id: str | None = None) -> Path:
        raise NotSupported(f"{self.name}: pulling final job data is not built")

    def push(self, *args, **kwargs):
        raise NotSupported(f"{self.name}: push is not part of this connector yet")

    def screen_action(self, *args, **kwargs):
        raise NotSupported(f"{self.name}: screen actions are not part of this connector yet")


_REGISTRY: dict[str, type[ErpConnector]] = {}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def register(cls: type[ErpConnector]) -> type[ErpConnector]:
    for n in (cls.name, *cls.aliases):
        _REGISTRY[_norm(n)] = cls
    return cls


def get_connector(erp_name: str) -> ErpConnector:
    """The connector for an ERP by name ("Live IMPEX Pro", "liveimpex" ...). Unknown -> KeyError."""
    from app.core.erp_connectors import liveimpex  # noqa: F401 - registers itself

    cls = _REGISTRY.get(_norm(erp_name))
    if not cls:
        raise KeyError(f"no connector for ERP {erp_name!r}")
    return cls()


def known_erps() -> list[str]:
    from app.core.erp_connectors import liveimpex  # noqa: F401

    return sorted({c.name for c in _REGISTRY.values()})
