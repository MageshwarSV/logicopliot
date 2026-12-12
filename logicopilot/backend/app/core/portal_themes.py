"""Portal menu colours (design system Step 3, 2026-12-06).

Every portal has one sidebar colour, set centrally by the SaaS Admin; users and customers cannot
change it. The colour is looked up as: customer override (not used yet - the hook for customer
branding later) -> the portal's saved colour -> its default. Only colours from PALETTE are allowed,
so every sidebar stays readable with white text.
"""
from __future__ import annotations

PORTALS: dict[str, str] = {
    "saas": "SaaS Admin",
    "tenant": "Tenant Admin",
    "operations": "Operations",
    "finance": "Finance",
    "support": "Support",
    "product": "Product",
    "sales": "Sales",
}

# name -> hex; all dark enough for white text.
PALETTE: dict[str, str] = {
    "Cargora Navy": "#09153a",
    "Brand Blue": "#0a4fd6",
    "Dark Navy": "#0f1b3d",
    "Indigo": "#3730a3",
    "Green": "#166534",
    "Slate Blue": "#3b4a6b",
    "Purple": "#5b21b6",
    "Orange": "#c2410c",
    "Teal": "#0f766e",
    "Crimson": "#9f1239",
    "Charcoal": "#1f2937",
}

DEFAULTS: dict[str, str] = {
    "saas": PALETTE["Brand Blue"],
    "tenant": PALETTE["Dark Navy"],
    "operations": PALETTE["Cargora Navy"],
    "finance": PALETTE["Green"],
    "support": PALETTE["Slate Blue"],
    "product": PALETTE["Purple"],
    "sales": PALETTE["Orange"],
}


def resolve(saved: dict | None, tenant_override: dict | None = None) -> dict[str, str]:
    """{portal: hex} for every portal: customer override -> saved -> default."""
    allowed = set(PALETTE.values())
    out: dict[str, str] = {}
    for p, default in DEFAULTS.items():
        for source in (tenant_override or {}, saved or {}):
            v = str(source.get(p) or "").lower()
            if v in allowed:
                out[p] = v
                break
        else:
            out[p] = default
    return out


def clean(changes: dict) -> dict[str, str]:
    """Only known portals and palette colours; raises ValueError otherwise."""
    allowed = set(PALETTE.values())
    out: dict[str, str] = {}
    for p, v in (changes or {}).items():
        if p not in PORTALS:
            raise ValueError(f"unknown portal: {p}")
        v = str(v or "").lower()
        if v not in allowed:
            raise ValueError(f"{PORTALS[p]}: pick one of the palette colours")
        out[p] = v
    return out
