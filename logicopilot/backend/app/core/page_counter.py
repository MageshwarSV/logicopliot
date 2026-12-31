"""The "Pages 2 of 4" a document prints on its own pages, read off the page IMAGE.

Why: a packing list often repeats its invoice's header block word for word - the same
"Messrs.", the same "Invoice Number", the same "Invoice Date". A page headed "Invoice Number"
LOOKS like an invoice page, so per-page classification calls it one. MAA/AI/39165/26-27
(production, 2026-12-25, raised by the customer): KAMAYA's 911554364.pdf holds a 3-page
invoice and a 4-page packing list, and the packing list's pages 2 and 4 landed in the Invoice
slot. One flipped page in the middle also tears the document apart, because pages are grouped
into documents by RUNS of consecutive pages - so one packing list became two Packing List
documents plus two bogus one-page Invoices, and the operator saw five invoices where the mail
held three.

The pages themselves say which document they belong to. KAMAYA's invoice prints "Pages : 1 of
3" and its packing list "Pages : 1 of 4" - the one thing on the page that tells them apart.
Classification never looked at it. It is asked for here (COUNTER_QUESTION) inside the per-page
call that already reads the picture, so it costs no call of its own - the same sidecar trick
page_turn and scanned_invoice_numbers use, and for the same reason: it works on a SCAN, where
there is no text layer to read a counter out of.

What it is allowed to do is deliberately narrow, because the counter alone is a dangerously
weak signal. Measured over 400 split files on production (14 days, 2026-12-25):

  * "1 of 1" is printed on EVERY page of a pack of one-page invoices. Grouping by it would
    have merged 160 pages of SINA2629639 into one document. `n < 2` is ignored outright.
  * "of 2" turned up on an Air Waybill, a Freight Certificate AND a Packing List inside one
    file (22H0526776.pdf). The total on its own identifies nothing: the printed INVOICE NUMBER
    must match too, and only slots that are per-invoice documents may be touched at all.
  * A file can hold a 2-page invoice and a 2-page packing list that print the SAME number and
    the SAME total ("Packing List.pdf", invoice 9249950222: pages 1,1,2,2). Those are two
    documents and merging them would be a worse bug than the one being fixed.

So a group is treated as ONE document only when it is a COMPLETE, non-repeating set: exactly
N pages printing 1..N, each sequence number once, consecutive in the file. 9249950222 repeats
1 and 2, so it is left alone; 911554364 prints 1,2,3,4 once each, so it is one document. Of
the 5 files on production whose group spanned two slots, this fires on 2 and declines on 3.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# Asked inside the per-page classification call - see classify_page_image in each classifier.
COUNTER_QUESTION = (
    ' "page_counter" is the page counter PRINTED on this page, if it prints one - the "2 of 4" '
    'in "Pages : 2 of 4", "Page 2 of 4" or "2/4", usually in a corner or beside the header. '
    'Return it as "2 of 4". Return an empty string when the page prints no such counter. Never '
    "count pages yourself and never guess: only ever repeat what is printed on this page."
)

#: Kept beside the page picture, like page_turn's and scanned_invoice_numbers' own sidecars.
SIDECAR_SUFFIX = ".pagecounter.txt"

# "2 of 4", "2/4", "Page 2 of 4", "Pages : 2 of 4".
_COUNTER = re.compile(r"(?:pages?\s*[:\-]?\s*)?(\d{1,3})\s*(?:of|/)\s*(\d{1,3})", re.I)
# A document longer than this printing one counter is not a shape we have seen; left alone.
MAX_PAGES = 60


def parse(value) -> tuple[int, int] | None:
    """("2 of 4") -> (2, 4), or None when there is no usable counter.

    A counter is usable only when it places the page inside a document of at least TWO pages:
    "1 of 1" says nothing at all (every page of a pack of one-page invoices prints it), and a
    sequence number outside 1..n is a misreading, not a counter."""
    match = _COUNTER.search(str(value or ""))
    if not match:
        return None
    seq, total = int(match.group(1)), int(match.group(2))
    if not 2 <= total <= MAX_PAGES or not 1 <= seq <= total:
        return None
    return seq, total


def _sidecar(image_path: Path) -> Path:
    return image_path.with_name(image_path.name + SIDECAR_SUFFIX)


def remember(image_path: Path, value) -> None:
    """Keep what classification read off this page. Never raises - a page whose counter cannot
    be kept simply takes the path it took before this existed."""
    try:
        side = _sidecar(Path(image_path))
        text = str(value or "").strip()[:20]
        if text:
            side.write_text(text, encoding="utf-8")
        elif side.exists():
            side.unlink()
    except Exception:  # noqa: BLE001
        logger.debug("could not keep the page counter beside %s", image_path, exc_info=True)


def recall(image_path: Path) -> str | None:
    """What classification read off this page, or None. Never raises."""
    try:
        side = _sidecar(Path(image_path))
        if side.exists():
            return side.read_text(encoding="utf-8").strip() or None
    except Exception:  # noqa: BLE001
        pass
    return None


def one_document_runs(order: list[int], counters: dict[int, tuple[int, int] | None],
                      numbers: dict[int, str]) -> list[list[int]]:
    """The page runs of `order` that are each provably ONE document, by their printed counters.

    A run qualifies only when it is a complete, non-repeating set: consecutive pages of the
    file, all printing the same invoice number and the same total N, exactly N of them, their
    sequence numbers 1..N with none repeated. Everything else - a page with no counter, a
    number that changes, a total that is met twice over, an incomplete document - yields no run
    and is left for the existing per-page grouping to handle exactly as it does today."""
    # A total whose pages repeat a sequence number holds SEVERAL documents, however their
    # pages happen to be ordered, and nothing here can tell which page belongs to which:
    # "Packing List.pdf" (invoice 9249950222) prints 1, 1, 2, 2 of 2 - a 2-page invoice and a
    # 2-page packing list. Walking it page by page would happily pair the invoice's page 1
    # with the packing list's page 2. The whole total is refused instead. Two documents that
    # print DIFFERENT numbers are refused here too, and lose nothing by it: splitting those
    # apart is doc_sets.split_claim_pages_by_invoice_number's job and it already does it.
    seen_counts: dict[tuple[int, int], int] = {}
    for n in order:
        counter = counters.get(n)
        if counter:
            at = (counter[1], counter[0])
            seen_counts[at] = seen_counts.get(at, 0) + 1
    ambiguous = {total for (total, _), count in seen_counts.items() if count > 1}
    if ambiguous:
        logger.info("page counters: total(s) %s repeat a page number in this file - "
                    "several documents, so their pages are left as they are", sorted(ambiguous))

    runs: list[list[int]] = []
    i = 0
    while i < len(order):
        counter = counters.get(order[i])
        number = (numbers.get(order[i]) or "").strip()
        # A document's first page, and only a first page: starting a run anywhere else would
        # read the tail of one document as the whole of another.
        if not counter or counter[0] != 1 or not number or counter[1] in ambiguous:
            i += 1
            continue
        total = counter[1]
        run = [order[i]]
        seen = {1}
        j = i + 1
        while j < len(order) and len(run) < total:
            nxt, num = counters.get(order[j]), (numbers.get(order[j]) or "").strip()
            # A page that names a DIFFERENT invoice is a different document and breaks the
            # run. A page that names none is not: page 3 of an invoice often does not reprint
            # the number, and a page nothing could classify never had one read off it at all.
            # The complete 1..N test below is what keeps that from running two documents
            # together - 9249950222's pages repeat 1 and 2, and repeating breaks the run here.
            if not nxt or nxt[1] != total or nxt[0] in seen or (num and num != number):
                break
            run.append(order[j])
            seen.add(nxt[0])
            j += 1
        if len(run) == total and seen == set(range(1, total + 1)):
            runs.append(run)
            i = j
        else:
            i += 1
    return runs


def repair(order: list[int], keys_by_page: dict[int, list[tuple[str, str, str]]],
           counters: dict[int, tuple[int, int] | None], numbers: dict[int, str],
           groupable_keys: set[str], titles: dict[int, str | None] | None = None) -> tuple[dict[int, list[tuple[str, str, str]]],
                                              list[tuple[int, str | None, str]]]:
    """`keys_by_page` with each provable document's pages put in ONE slot, and what changed.

    Only the MODEL's own answer is ever rewritten, and only for a slot that is a per-invoice
    document (`groupable_keys` - Invoice and Packing List). A keyword-signature claim is never
    touched, so a combined "commercial invoice cum packing list", which earns its second slot
    from its own text, keeps both. A page the model placed somewhere else entirely - an Air
    Waybill bound into the same file - is not a candidate and is left exactly as it is.

    Within one document the pages vote, and the page printing "1 of N" breaks a tie because it
    is the page that carries the title: MAA/AI/39165's packing list read PL, INV, PL, INV (2-2,
    first page PL - the whole document is the packing list), MAA/AI/39151's read PL x3, INV,
    PL x3 (6-1, one stray page). A tie its first page cannot break is left alone.

    The first page's own printed title (`titles`) comes before the vote: Flowserve's packing list
    (JOB-E7A385, 31 Dec 2026) is headed "PACKING LIST" on page 1, its pages 2 and 3 carry only
    "INVOICE NO / INVOICE DATE" - 2-1 for Invoice, and its 16 lines without a price went in as an
    invoice. Not when a later page has a title of the other kind.
    """
    from collections import Counter

    from app.core.classifier_common import title_kind

    out = {n: list(v) for n, v in keys_by_page.items()}
    changes: list[tuple[int, str | None, str]] = []
    for run in one_document_runs(order, counters, numbers):
        # A page whose own TEXT carries another per-invoice slot's keyword signature has said
        # something real about itself - a "commercial invoice cum packing list" earns its
        # second slot that way. Evidence off the page beats a vote, so the whole document is
        # left alone. The pages of 911554364, the document this exists for, carry no signature
        # at all (checked: _page_signature_keys answers for none of its 7 pages), and neither
        # does any scan, which is where this matters most.
        if any(e[2] == "signature" and e[0] in groupable_keys
               for n in run for e in out.get(n) or []):
            continue
        votes = {}
        for n in run:
            model = next((e for e in out.get(n) or [] if e[2] == "model"), None)
            if model and model[0] in groupable_keys:
                votes[n] = model[0]
        if not votes or (len(set(votes.values())) == 1 and len(votes) == len(run)):
            continue  # nothing read it as a per-invoice document, or they all already agree
        counts = Counter(votes.values())
        top = max(counts.values())
        leaders = [k for k, c in counts.items() if c == top]
        winner = leaders[0] if len(leaders) == 1 else votes.get(run[0])
        kinds = [title_kind((titles or {}).get(n)) for n in run]
        if kinds[0] and run[0] in votes and all(k in (None, kinds[0]) for k in kinds):
            winner = votes[run[0]]
            leaders = [winner]
        if winner is None or winner not in leaders:
            continue
        number = (numbers.get(run[0]) or "").strip()
        for n in run:
            entries = out.get(n) or []
            model = next((e for e in entries if e[2] == "model"), None)
            why = (f"page {run.index(n) + 1} of {len(run)} of the document printing invoice "
                   f"{number}, which its other pages place here")
            if model is not None and model[0] in groupable_keys and model[0] != winner:
                out[n] = [(winner, why, "model") if e is model else e for e in entries]
                changes.append((n, model[0], winner))
            elif model is None and not any(k == winner for k, _, _ in entries):
                # A page nothing could place, proven by its own counter to be a page of this
                # document. Without this it falls into Unclassified and the document is short.
                out[n] = [(winner, why, "model"), *entries]
                changes.append((n, None, winner))
    return out, changes
