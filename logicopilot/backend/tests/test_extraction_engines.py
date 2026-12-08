"""The extraction engine is a MODE, and both its names mean the same thing."""
from app.core import extraction_engines as e


def test_the_two_modes_are_named_after_what_they_do():
    assert e.VALID_EXTRACTION_ENGINES == ("document_text", "page_images")


def test_the_old_model_shaped_names_are_still_understood():
    """A stored setting, a request in flight, or somebody's script from last month."""
    assert e.normalise("gpt5_mini_vision") == "page_images"
    assert e.normalise("ocr_gpt4o_mini") == "document_text"
    assert e.reads_page_images("gpt5_mini_vision")
    assert not e.reads_page_images("ocr_gpt4o_mini")
    assert e.is_valid("gpt5_mini_vision") and e.is_valid("ocr_gpt4o_mini")


def test_todays_names_work():
    assert e.reads_page_images("page_images")
    assert not e.reads_page_images("document_text")
    assert e.normalise("page_images") == "page_images"


def test_anything_else_is_not_a_mode():
    for junk in ("", None, "gpt-6-luna", "vision", "  "):
        assert not e.is_valid(junk)
        assert not e.reads_page_images(junk)


def test_a_name_with_spaces_round_it_still_reads():
    assert e.reads_page_images("  gpt5_mini_vision  ")
    assert e.normalise(" page_images ") == "page_images"
