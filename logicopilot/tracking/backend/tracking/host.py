"""The ONLY door between tracking and the application it runs in.

The host (Cargora today, a standalone shell later) registers a Host at startup. Tracking never imports
the host's code - it asks the Host:
  principal_dependency  a FastAPI dependency returning the caller as a Principal
  tenant_name(tenant_id)  a customer's display name (for screens / admin)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Principal:
    user_id: str
    name: str
    tenant_id: str | None         # the caller's own customer (None for platform staff)
    is_platform_admin: bool       # may act for any customer (?tenant_id=) and switch tracking on / off
    can_manage: bool              # customer admin: may change the customer's tracking settings
    is_lead: bool = False         # customer admin / manager: may upload lists and stop tracking (operators view,
                                  # search, check now and add one shipment)


@dataclass
class Host:
    principal_dependency: Callable[..., Any]
    tenant_name: Callable[[str], str] = lambda tid: tid


_host: Host | None = None


def register(host: Host) -> None:
    global _host
    _host = host


def get() -> Host:
    if _host is None:
        raise RuntimeError("tracking: no host registered")
    return _host
