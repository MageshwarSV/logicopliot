"""Container Type on a shipment that is not a full container (LCL).

The general rule blanks Container Type / Container Type Code unless Consignment Type is FCL: an
LCL shipment's goods share someone else's container. Some customers file that container all the
same - 5WAY, 2 Jan 2027: every LCL house bill prints "IAAU1957394/IAAJ652791/40'HQ", and the ERP
left the container out because its type arrived blank. An Excel column mapped to one of these
fields keeps the value the bill prints when it carries `"keep_on_lcl": true`. Off = as before.
"""
from __future__ import annotations

CONTAINER_TYPE_FIELDS = frozenset({"container_type", "ContainerTypeCode"})


def keeps_on_lcl(excel_config: dict | None) -> bool:
    """True when the template's Excel mapping asks for the container type on every shipment."""
    for plan in (excel_config or {}).get("sheets") or []:
        for col in (plan or {}).get("columns") or []:
            label = str((col or {}).get("field") or "").split("@@")[0].strip()
            if label in CONTAINER_TYPE_FIELDS and col.get("keep_on_lcl") is True:
                return True
    return False
