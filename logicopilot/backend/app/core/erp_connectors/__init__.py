"""ERP connectors: one class per ERP product, so the learning loop (and later the robot's new
scripts) talk to every ERP the same way. Phase 1 (2026-12-03): the interface and the registry;
Live IMPEX Pro is the first one, its pull comes in phase 2.

    get_connector("Live IMPEX Pro").capabilities   -> {"pull": "excel_download", ...}
"""
from app.core.erp_connectors.base import ErpConnector, NotSupported, get_connector, known_erps, register

__all__ = ["ErpConnector", "NotSupported", "get_connector", "known_erps", "register"]
