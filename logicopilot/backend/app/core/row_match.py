"""Which row of the ERP's table belongs to which line of the mail ("Fill in the same row").

Two things a plain "the row that contains this part number" got wrong (Ex-Bond, 30 Dec 2026):

ONE PART ON SEVERAL LINES. A BOE can carry the same part under two invoices, each with its own
quantity. Both lines went into the first row: the second overwrote the first and the other row was
never ticked, so the job was saved with fewer products than the mail (30 lines became 21). Now every
line gets a row of its own - in the order both lists have, moved only when a row's balance is too
small for the quantity - and more lines than rows is a failure that says so, never an overwrite.

THE SAME PART WRITTEN DIFFERENTLY. The mail said MLB-7A-25B616-HF, the ERP MLB-7A-25B616HF. Spelling
is compared in steps, the strictest that finds a row winning: the code as a word of its own, then
between any two signs, then without its hyphens and spaces (only when that means ONE code), and last,
as before, anywhere in the row.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from itertools import combinations, permutations

# rowsOf(key, need): the visible rows holding `key`, in table order.
ROWS_JS = r"""
  const norm = (t) => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const esc = (t) => t.replace(/[.*+?^${}()|[\]\\\/-]/g, '\\$&');
  const rowsOf = (key, need) => {
    const k = norm(key), bare = k.replace(/[^a-z0-9]/g, '');
    const all = [...document.querySelectorAll('tr')].filter(shown);
    const having = (test) => all.filter(r => test(norm(r.innerText)) && ![...r.querySelectorAll('tr')].some(x => test(norm(x.innerText))));
    const re = (src) => { const x = new RegExp(src); return (t) => x.test(t); };
    const tiers = [having(re('(?:^|[\\s\\[\\](),;:|])' + esc(k) + '(?:$|[\\s\\[\\](),;:|])')),
                   having(re('(?<![a-z0-9])' + esc(k) + '(?![a-z0-9])'))];
    if (bare.length >= 5) {
      const loose = '(?<![a-z0-9])' + bare.split('').join('[^a-z0-9]{0,2}') + '(?![a-z0-9])';
      const found = having(re(loose));
      const codes = new Set(found.map(r => norm(r.innerText).match(new RegExp(loose))[0]).filter(c => c !== k));
      if (codes.size <= 1) tiers.push(found);
    }
    const hit = new Set();
    for (const t of tiers) { if (hit.size >= Math.max(1, need || 1)) break; t.forEach(r => hit.add(r)); }
    if (!hit.size) having(t => t.includes(k)).forEach(r => hit.add(r));
    return all.filter(r => hit.has(r));
  };
"""


def number(text) -> Decimal | None:
    try:
        return Decimal(str(text or "").replace(",", "").strip())
    except InvalidOperation:
        return None


def pick(values: list[str], balances: list) -> list[int] | None:
    """The row (its place among the rows holding the part) for every line of that part. In order,
    unless a balance is too small for its quantity and another way round fits. None: fewer rows
    than lines."""
    n, m = len(values), len(balances)
    if n > m:
        return None
    want, have = [number(v) for v in values], [number(b) for b in balances]

    def fits(rows) -> bool:
        return all(w is None or have[r] is None or w <= have[r] for w, r in zip(want, rows))

    if m <= 8:
        for rows in combinations(range(m), n):
            if fits(rows):
                return list(rows)
        for rows in permutations(range(m), n):
            if fits(rows):
                return list(rows)
    return list(range(n))
