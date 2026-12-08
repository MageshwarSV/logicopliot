"""Which of the two ways a document is read: its page pictures, or its text.

The setting had model names in it - "gpt5_mini_vision" and "ocr_gpt4o_mini" - from the day it
was added (8 Oct 2026), when those were the models it used. They are not models and never
were: they are modes. The model is a separate setting, `VISION_ENGINE_MODEL`, which has since
moved to gpt-6-luna while these names stayed behind, so the setting now reads as though the
system runs on a model it has not used for months. That cost two people an afternoon of
confusion, so the modes are named after what they DO.

    page_images     read the page as a picture
    document_text   read the page's text

The old names are still accepted everywhere they are read, so a stored setting, a request
already in flight, or a script somebody wrote last month all keep working. Only what is
written out is new. Nothing about HOW a document is read changes here - this renames a label.
"""
from __future__ import annotations

#: Read the page as a picture, with the vision model (`VISION_ENGINE_MODEL`).
PAGE_IMAGES = "page_images"
#: Read the page's own text, with the text model (`OPENAI_MODEL`).
DOCUMENT_TEXT = "document_text"

VALID_EXTRACTION_ENGINES = (DOCUMENT_TEXT, PAGE_IMAGES)

#: What each mode used to be called, when the name was the model of the day.
LEGACY_NAMES = {
    "gpt5_mini_vision": PAGE_IMAGES,
    "ocr_gpt4o_mini": DOCUMENT_TEXT,
}


def normalise(engine: str | None) -> str:
    """Today's name for this mode, whichever name it arrives under."""
    value = (engine or "").strip()
    return LEGACY_NAMES.get(value, value)


def reads_page_images(engine: str | None) -> bool:
    """Is this mode the one that reads the page as a picture?

    Every place that used to compare against the old string asks this instead, so a mode
    renamed again later is one edit, not fourteen.
    """
    return normalise(engine) == PAGE_IMAGES


def is_valid(engine: str | None) -> bool:
    return normalise(engine) in VALID_EXTRACTION_ENGINES
