"""CFS codes: the Chennai list (from the old Track Container, 36 CFS) and how a code read off a terminal
site is matched to it (exact; without the leading IN; ends-with; port prefix; fuzzy >= 0.6)."""
from __future__ import annotations

from difflib import SequenceMatcher

CHENNAI_CFS = [
    ("INMAA1AGL1", "ALL CARGO LOGISTICS"), ("INMAA1ASS1", "A.S SHIPPING"), ("INMAA1BLC1", "BALMER LAWRIE"),
    ("INMAA1BNL1", "BINNY"), ("INMAA1COW1", "CONTINENTAL 1"), ("INMAA1CTO1", "CHANDHRA"),
    ("INMAA1CWC1", "CWC MADHAVARAM"), ("INMAA1CWC2", "CWC ROYAPURAM"), ("INMAA1CWC3", "CWC VIRUGAMBAKKAM"),
    ("INMAA1CWC4", "CWC CROMPET"), ("INMAA1DRL1", "DRL"), ("INMAA1ECC1", "ECCT"), ("INMAA1GDL1", "GATE WAY"),
    ("INMAA1GES1", "GERMAN"), ("INMAA1GLO1", "GLOVIAS"), ("INMAA1ICB1", "ICBC"), ("INMAA1KSS1", "KAILASH"),
    ("INMAA1MRK1", "MAERSK"), ("INMAA1OYC1", "0 YARD"), ("INMAA1SDL1", "SICAL"), ("INMAA1SGL1", "SUN GLOBAL"),
    ("INMAA1SHC1", "SATVA HITECH"), ("INMAA1SLP1", "SATVA 2"), ("INMAA1STL1", "SANCO"), ("INMAA1TCF1", "TRIWAY"),
    ("INMAA1TRL1", "THIRU RANI"), ("INMAA1VIK1", "VIKING CFS"), ("INMAA1VLT1", "VISHRUTHA"),
    ("INMAA1COW2", "CONTINENTAL 2"), ("INMAA1SPL1", "HIND TERMINAL"), ("INMAA1CXC1", "GALAXY"), ("INMAA1STP1", "STP"),
    ("INMAA1SUL1", "SUDHARSAN"), ("INMAA1NTR1", "NTR"), ("INMAA1CWC5", "CWC THIRUVATR"), ("INMAA1SCL1", "SCL"),
]
PORT_PREFIXES = ("INMAA1", "INENR1", "INKAT1")


def match_cfs(raw: str, codes: list[tuple[str, str]] | None = None) -> tuple[str, str] | None:
    """(code, name) for a raw code / name read off a site, or None when nothing is close enough."""
    codes = codes or CHENNAI_CFS
    r = " ".join(str(raw or "").upper().split())
    if not r:
        return None
    by_code = {c.upper(): (c, n) for c, n in codes}
    if r in by_code:
        return by_code[r]
    rest = r[2:] if r.startswith("IN") else r
    ends = [v for c, v in by_code.items() if c.endswith(rest)]
    if ends:
        return ends[0]
    for c, v in by_code.items():
        if any(c.startswith(p) and c[len(p):] == rest for p in PORT_PREFIXES):
            return v
    for c, n in codes:                                   # a CFS NAME read off the site
        if n.upper() == r:
            return (c, n)
    best = max(codes, key=lambda cn: SequenceMatcher(None, r, cn[0].upper()).ratio(), default=None)
    if best and SequenceMatcher(None, r, best[0].upper()).ratio() >= 0.6:
        return best
    return None
