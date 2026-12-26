"""2026-12-26: where a sales lead is, for the map on Sales > Leads.

A salesperson's own pin (SalesLead.pin_lat / pin_lng) is exact and always wins. Without one the place is worked
out from what is typed on the lead - a Google plus code, the street, the area, the PIN code - against the public
place names in sales_places.json. Nothing is sent to a map service. Leads of one street are spread a little so
their dots do not sit on each other - along the street where the file gives its run (lat, lng, its length in lat and in lng); "how" tells the screen how close the dot is."""
from __future__ import annotations

import json
import re
import zlib
from functools import lru_cache
from pathlib import Path

_ALPHABET = "23456789CFGHJMPQRVWX"
_PLUS = re.compile(r"\b([%s]{4}\+[%s]{2,3})\b" % (_ALPHABET, _ALPHABET))
_SPREAD = {"street": 0.0009, "area": 0.0030, "pin_code": 0.0022}      # degrees, end to end (about 100 m / 240 m)


@lru_cache
def _places() -> dict:
    raw = json.loads((Path(__file__).with_name("sales_places.json")).read_text(encoding="utf-8"))
    out = {k: raw[k] for k in ("cities", "pins", "zones", "jumps")}
    for kind in ("streets", "areas"):       # one (pattern, place) per name, the longest name first
        out[kind] = {city: sorted(((re.compile(r"\b%s\b" % re.escape(n)), at) for names, at in places.items() for n in names.split("|")),
                                  key=lambda x: -len(x[0].pattern)) for city, places in raw[kind].items()}
    return out


def _city(city: str) -> str | None:
    c = (city or "").strip().lower()
    return next((k for k, v in _places()["cities"].items() if c in v["names"]), None)


def _plus_code(code: str, near: list[float]) -> tuple[float, float]:
    """A short plus code ("53HP+P52") near a city, by the open standard: 4 digits are left out, so the same
    code repeats every degree - take the one closest to the city."""
    d = [_ALPHABET.index(x) for x in code.replace("+", "")]
    lat, lng = d[0] * .05 + d[2] * .0025 + d[4] * .000125 + .0000625, d[1] * .05 + d[3] * .0025 + d[5] * .000125 + .0000625
    return lat + round(near[0] - lat), lng + round(near[1] - lng)


def _find(patterns, text: str):
    return next((at for p, at in patterns if p.search(text)), None)


def map_info() -> dict:
    """The map's own parts: the zones in list order (one colour each) and the places its buttons jump to."""
    p = _places()
    return {"zones": [z["name"] for z in p["zones"]], "jumps": p["jumps"]}


def _zone(lat: float, lng: float) -> str:
    return next((z["name"] for z in _places()["zones"] for s, w, n, e in z["boxes"] if s <= lat < n and w <= lng < e), "")


def place(lead) -> dict | None:
    """_at plus "zone", the part of the city the map groups it under ("" = none of ours)."""
    at = _at(lead)
    return at and {**at, "zone": _zone(at["lat"], at["lng"])}


def _at(lead) -> dict | None:
    """{"lat", "lng", "how"} - how: pin (set by a person) | plus_code | street | area | pin_code. None = not known."""
    if lead.pin_lat is not None and lead.pin_lng is not None:
        return {"lat": lead.pin_lat, "lng": lead.pin_lng, "how": "pin"}
    p, city = _places(), _city(lead.city)
    if city is None:
        return None
    m = _PLUS.search((lead.address or "").upper())
    if m:
        lat, lng = _plus_code(m.group(1), p["cities"][city]["at"])
        return {"lat": round(lat, 6), "lng": round(lng, 6), "how": "plus_code"}
    address, area = (re.sub(r"\s+", " ", (x or "").lower()) for x in (lead.address, lead.area))
    streets, areas = p["streets"].get(city, []), p["areas"].get(city, [])
    code = re.search(r"\b(\d{3}) ?(\d{3})\b", address)
    for how, at in (("street", _find(streets, address) or _find(streets, area)), ("area", _find(areas, area) or _find(areas, address)),
                    ("pin_code", p["pins"].get("".join(code.groups())) if code else None)):
        if at:
            h, w = zlib.crc32(str(lead.id).encode()), _SPREAD[how]
            if len(at) == 4:            # a street with its run on the map: along it, not around its middle
                t = (h & 0xFFFF) / 0xFFFF - .5
                return {"lat": round(at[0] + t * at[2], 6), "lng": round(at[1] + t * at[3], 6), "how": how}
            return {"lat": round(at[0] + ((h & 0xFFFF) / 0xFFFF - .5) * w, 6),
                    "lng": round(at[1] + ((h >> 16) / 0xFFFF - .5) * w * (.25 if how == "street" else 1), 6), "how": how}
    return None
