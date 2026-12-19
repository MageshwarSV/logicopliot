"""Pages scanned sideways or upside down are turned upright before their fields are read
(2026-12-03).

Why: a pre-alert's invoice is often scanned lying on its side. Everything after classification
reads the page PICTURE, and on a sideways picture the AI misreads small print. Live: the 8
Vishay invoices of MAA/AI/36014 (production, 3 Dec 2026) gave the right invoice number 7 times
in 24 as scanned and 24 in 24 turned upright - same AI, same prompt. No prompt wording fixes a
sideways read (tested 0/16 on MAA/AI/35896's invoices); turning the page does.

How - no new AI call, no OCR. Each of the two checks only answers the question it never gets wrong:
  1. A free check on our own server (lines_run): printed lines make the ink measured ACROSS
     them jump line by line and stay smooth ALONG them, so plain pixel counting tells "lines run
     across the page" (upright or upside down) from "lines run up and down" (sideways). 48/48
     on real invoices, no case near the line (sideways at most 0.72, upright at least 1.39).
  2. Classification already shows every page of a mail or Smart Upload to the AI on its own
     (classify_page_image). A page the pixel check finds sideways is shown to it already turned
     a quarter (image_for_ai), so it is then either upright or upside down. The same call is
     also asked how many degrees the page must turn (TURN_QUESTION) - a few words more in an
     answer it gives anyway - and between upright and upside down it was right every time.
     Left against right is exactly what the AI could NOT be trusted with on its own: inside the
     classification call it called a page needing 270 degrees "90" 7 times in 27, and once
     turned an MAA/AI/36014 invoice the wrong way, upside down (SIT, 2026-12-04).
  3. record keeps a turn only when the answers fit together: a sideways page is turned a quarter
     (plus a half if the AI says the quarter-turned page is upside down); a page whose lines run
     across is turned only when the AI says it is upside down. Anything else - no answer, an
     answer that does not fit, a page with too little print to tell - leaves it exactly as it is.
     One exception (2026-12-19): a page the pixel check cannot judge that the AI calls sideways
     gets a second look (second_look) - shown turned a quarter, the AI again only answers upright
     or upside down. One small extra call, only for those pages (MAA/AI/37566: 4 of 8 sideways
     Vishay invoices were "cannot tell" and stayed sideways).
  4. When the page is saved into the job's own document PDF, the matching PDF page is turned
     (turn_document) - a page setting, not a re-drawn picture - so every picture made from it
     afterwards is upright: the field reading, the Document Preview, Print pages, re-extraction.
     The mail's original attachment is never touched.
"""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Asked inside the per-page classification call - see classify_page_image in each classifier.
TURN_QUESTION = (
    ' "turn" is how many degrees CLOCKWISE this page image must be rotated so that its main '
    "text reads normally, left to right: 0 if it already reads normally, 90 if the text runs "
    "from bottom to top (the page is lying on its left side), 180 if it is upside down, 270 if "
    "the text runs from top to bottom (lying on its right side)."
)

TURNS = (90, 180, 270)
SIDECAR_SUFFIX = ".turn"
# lines_run: the across/along ratio of the ink profile. Measured on 48 real pages: sideways
# <= 0.72, upright >= 1.39. Between these two lines the page is left alone.
ACROSS_ABOVE = 1.15
UPDOWN_BELOW = 0.87


def lines_run(image_path: Path) -> str | None:
    """"across" (lines run across the page - upright or upside down), "updown" (sideways), or
    None when it cannot tell (too little print, a photo, an unreadable file)."""
    try:
        from PIL import Image

        with Image.open(image_path) as im:
            g = im.convert("L")
            g.thumbnail((1000, 1000))
        ink = g.point(lambda v: 255 if v < 160 else 0)
        w, h = ink.size
        if w < 50 or h < 50:
            return None
        rows = list(ink.resize((1, h), Image.BOX).tobytes())    # mean ink of each pixel row
        cols = list(ink.resize((w, 1), Image.BOX).tobytes())    # mean ink of each pixel column

        def jump(profile: list[int]) -> float:
            mean = sum(profile) / len(profile)
            if mean <= 0:
                return 0.0
            return sum(abs(b - a) for a, b in zip(profile, profile[1:])) / (len(profile) - 1) / mean

        across, along = jump(rows), jump(cols)
        if across <= 0 or along <= 0:
            return None
        ratio = across / along
    except Exception:  # noqa: BLE001 - a guard that fails must only ever mean "do not turn"
        logger.exception("page turn: could not measure %s", image_path)
        return None
    if ratio >= ACROSS_ABOVE:
        return "across"
    if ratio <= UPDOWN_BELOW:
        return "updown"
    return None


def image_for_ai(image_path: Path) -> tuple[bytes, int, str | None]:
    """(picture bytes to show the classification AI, the turn already given to them, lines_run).
    A page whose lines run up and down is shown turned a quarter clockwise, so the AI only has to
    tell upright from upside down; every other page is shown exactly as it is. Never raises - on
    any trouble the picture goes as it is, with nothing turned."""
    raw = Path(image_path).read_bytes()
    try:
        lines = lines_run(image_path)
        if lines != "updown":
            return raw, 0, lines
        import io

        from PIL import Image

        with Image.open(image_path) as im:
            turned = im.rotate(-90, expand=True)          # a quarter turn clockwise
        out = io.BytesIO()
        turned.save(out, format="PNG")
        return out.getvalue(), 90, lines
    except Exception:  # noqa: BLE001
        logger.exception("page turn: could not prepare %s for the AI - shown as it is", image_path)
        return raw, 0, None


def agreed_turn(answer, pre_turn: int = 0, lines: str | None = None) -> int:
    """The turn this page gets, from the AI's "turn" answer about the picture it was shown
    (already turned `pre_turn` by image_for_ai) and the pixel check's `lines`. The AI is trusted
    only on upright (0) against upside down (180):
      - a sideways page (pre_turn 90): 0 -> 90, 180 -> 270; any other answer -> 0 (left alone);
      - lines running across (pre_turn 0): 180 -> 180, anything else -> 0;
      - lines unclear (pre_turn 0): 180 -> 180, anything else -> 0.

    The unclear case used to return 0 whatever the AI said, which threw away a correct answer
    for no benefit. The reason this function distrusts the AI is that it cannot tell LEFT from
    right - inside the classification call it called a page needing 270 degrees "90" 7 times in
    27. Upside down has no left or right in it: 180 is 180 whichever way you turn. So a page
    the pixel check cannot read is still turned when the AI says it is upside down, and still
    left alone when the AI claims it is sideways - which is the answer that was never safe.

    The pixel check reads "unclear" on about a third of real pages (129 of 421 measured on
    production intake), so this is not a rare corner."""
    try:
        said = int(float(answer)) % 360
    except (TypeError, ValueError):
        return 0
    if pre_turn == 90 and lines == "updown":
        if said in (0, 180):
            return (90 + said) % 360
        logger.info("page turn: a sideways page still looked sideways to the AI (%s) - left as it is", said)
        return 0
    # "across" and "cannot tell" are treated alike here on purpose - see the docstring. Both
    # are pages shown to the AI exactly as they are, and 180 is the one answer with no left or
    # right in it.
    if pre_turn == 0 and lines in ("across", None) and said == 180:
        return 180
    return 0


def _sidecar(image_path: Path) -> Path:
    return image_path.with_name(image_path.name + SIDECAR_SUFFIX)


def wants_second_look(answer, pre_turn: int = 0, lines: str | None = None) -> bool:
    """A page the pixel check could not judge (lines None, shown as it is) that the classification
    AI called sideways (90 or 270). Its left-or-right is not trusted (see agreed_turn), but that
    it IS sideways is worth one more look - second_look."""
    try:
        said = int(float(answer)) % 360
    except (TypeError, ValueError):
        return False
    return pre_turn == 0 and lines is None and said in (90, 270)


# Asked by second_look about a page shown already turned a quarter clockwise.
SECOND_LOOK_QUESTION = (
    "This is one page of a shipping document. Look only at which way its main printed text runs. "
    'Return JSON {"turn": N}: 0 if the text reads normally, left to right; 180 if the page is '
    "upside down; 90 if the text runs up or down the page instead of across it."
)


def second_look(image_path: Path) -> int:
    """For a page wants_second_look picked: show it to the AI turned a quarter clockwise - then it
    is upright or upside down, the one question the AI never got wrong - and turn it 90 (upright)
    or 270 (upside down after the quarter). Any other answer, or any trouble, leaves the page as
    it is (0). One small extra AI call, only for these pages.

    Why: the pixel check reads "cannot tell" on about a third of real pages, and a sideways page
    among them was never turned. Live: 4 of the 8 sideways Vishay invoices of MAA/AI/37566
    (production, 10 Dec 2026) measured 0.89-1.03, stayed sideways, and one came out as invoice
    number "681999G47"."""
    try:
        import base64
        import io
        import json

        from PIL import Image

        from app.core.config import get_settings
        from app.core.llm import create_chat_completion_with_retry, reasoning_safe_chat_params

        settings = get_settings()
        if not settings.openai_api_key:
            return 0
        model = settings.vision_engine_model
        with Image.open(image_path) as im:
            turned = im.rotate(-90, expand=True)          # a quarter turn clockwise
        buf = io.BytesIO()
        turned.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        resp = create_chat_completion_with_retry(
            timeout=45, model=model, response_format={"type": "json_object"},
            messages=[{"role": "user", "content": [
                {"type": "text", "text": SECOND_LOOK_QUESTION},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]}],
            **reasoning_safe_chat_params(model, temperature=0, max_tokens=100),
        )
        said = int(float(json.loads(resp.choices[0].message.content or "{}").get("turn"))) % 360
    except Exception:  # noqa: BLE001 - a second look that fails must only ever mean "do not turn"
        logger.exception("page turn: second look failed for %s - left as it is", image_path)
        return 0
    if said in (0, 180):
        turn = (90 + said) % 360
        logger.info("page turn: %s - pixel check could not tell, AI said sideways; second look: %s",
                    Path(image_path).name, turn)
        return turn
    logger.info("page turn: %s - second look still sideways (%s) - left as it is", Path(image_path).name, said)
    return 0


def record(image_path: Path, answer, pre_turn: int = 0, lines: str | None = None) -> int:
    """Called by classification with the AI's "turn" answer for this page picture (shown to it
    already turned `pre_turn` - see image_for_ai). Writes the agreed turn beside the picture (or
    clears an old one) and returns it. A page the pixel check could not judge but the AI called
    sideways gets one more look (second_look). Never raises."""
    try:
        turn = agreed_turn(answer, pre_turn, lines)
        if not turn and wants_second_look(answer, pre_turn, lines):
            turn = second_look(image_path)
        side = _sidecar(image_path)
        if turn:
            side.write_text(str(turn), encoding="utf-8")
        elif side.exists():
            side.unlink()
        return turn
    except Exception:  # noqa: BLE001
        logger.exception("page turn: could not record the turn for %s", image_path)
        return 0


def set_turn(image_path: Path, degrees: int) -> int:
    """Write a turn beside a page picture that something OTHER than classification worked out.

    The row read finds turns classification's pixel check cannot: an Allison invoice page that
    reads 0 rows as it lies and 53 rows worth 238,349.85 turned 90. Recording it here lets the
    job's own copy of the document be turned to match, so the operator sees the page the right
    way up instead of only the values coming out right. Never raises.
    """
    try:
        turn = int(degrees) % 360
        side = _sidecar(Path(image_path))
        if turn in TURNS:
            side.write_text(str(turn), encoding="utf-8")
            return turn
        if side.exists():
            side.unlink()
    except Exception:  # noqa: BLE001 - a turn that cannot be noted is simply not noted
        logger.exception("page turn: could not note the turn for %s", image_path)
    return 0


def clear_turn(image_path: Path) -> None:
    """Forget a noted turn, once the document itself has been turned by it."""
    try:
        side = _sidecar(Path(image_path))
        if side.exists():
            side.unlink()
    except Exception:  # noqa: BLE001
        pass


def turn_of(image_path: Path | None) -> int:
    """The agreed turn written beside this page picture, 0 when none."""
    if image_path is None:
        return 0
    try:
        side = _sidecar(Path(image_path))
        if side.exists():
            turn = int(side.read_text(encoding="utf-8").strip() or 0) % 360
            return turn if turn in TURNS else 0
    except Exception:  # noqa: BLE001
        pass
    return 0


def pages_dir_of(item: dict) -> Path | None:
    """Where an attachment's page pictures were drawn (page_<original page number>.png)."""
    for _, path in item.get("page_images") or []:
        return Path(path).parent
    return None


def turns_for(item: dict, original_pages: list[int]) -> list[int]:
    """The agreed turn of each of these ORIGINAL page numbers of an attachment, in order."""
    pages_dir = pages_dir_of(item)
    if pages_dir is None:
        return [0] * len(original_pages)
    return [turn_of(pages_dir / f"page_{p}.png") for p in original_pages]


def turns_for_whole(item: dict) -> list[int]:
    """turns_for every page of the attachment, page 1 first - for a document saved whole. Every
    page of an attachment is drawn as page_<n>.png beside the others, so they are counted there."""
    pages_dir = pages_dir_of(item)
    if pages_dir is None:
        return []
    count = len(list(pages_dir.glob("page_*.png")))
    return turns_for(item, list(range(1, count + 1)))


def turn_document(doc_path: Path, turns: list[int]) -> int:
    """Turn the pages of a saved job document: turns[i] degrees clockwise for its page i+1.
    A PDF gets the page's own rotation setting (nothing is re-drawn); a single picture file is
    turned itself. Returns how many pages were turned. Never raises - a failure leaves the
    document exactly as it was."""
    if not any(t in TURNS for t in turns):
        return 0
    doc_path = Path(doc_path)
    suffix = doc_path.suffix.lower()
    try:
        if suffix == ".pdf":
            import fitz

            done = 0
            with fitz.open(doc_path) as pdf:
                for index, turn in enumerate(turns):
                    if turn in TURNS and index < pdf.page_count:
                        page = pdf[index]
                        page.set_rotation((page.rotation + turn) % 360)
                        done += 1
                if done:
                    tmp = doc_path.with_name(doc_path.name + ".turning")
                    pdf.save(tmp, garbage=0, deflate=False)
            if done:
                tmp.replace(doc_path)
                logger.info("page turn: %s - %d page(s) turned upright %s", doc_path.parent.name, done,
                            [t for t in turns if t])
            return done
        if suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp") and turns[0] in TURNS:
            from PIL import Image

            with Image.open(doc_path) as im:
                if getattr(im, "n_frames", 1) > 1:
                    return 0
                fmt = im.format
                turned = im.rotate(-turns[0], expand=True)
            kwargs = {"quality": 95} if fmt == "JPEG" else {}
            turned.save(doc_path, format=fmt, **kwargs)
            logger.info("page turn: %s - picture turned upright by %d", doc_path.parent.name, turns[0])
            return 1
    except Exception:  # noqa: BLE001
        logger.exception("page turn: could not turn %s - left as it was", doc_path)
    return 0
