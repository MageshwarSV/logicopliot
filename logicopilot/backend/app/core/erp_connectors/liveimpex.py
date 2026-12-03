"""Live IMPEX Pro (Softlink) - the first ERP connector.

Final data comes from the job's Import/Export Data pop-up -> "Download Job Data"
(JobData_<job>.xlsx: GENERAL, SHIPMENT, INVOICES, ITEMS ... - the same sheets as the upload
template). The pull is built in phase 2, as its own script on the read-only explorer
(app/core/erp_explorer.py guards) with the spare login; the robot (browser.py) is not used.
"""
from __future__ import annotations

from app.core.erp_connectors.base import ErpConnector, register


@register
class LiveImpexConnector(ErpConnector):
    name = "Live IMPEX Pro"
    aliases = ("Live IMPEX", "liveimpex", "liveimpex.pro")
    capabilities = {"pull": "excel_download", "push": "excel_upload", "screen_map": True}
