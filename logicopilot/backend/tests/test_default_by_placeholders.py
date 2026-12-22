"""A `default_by` answer may name other fields: Marks & Nos writes the LUT sentence with the
ARN and its date that the invoice printed, which 4S used to type by hand on every LUT job
(4S Sea / Air Export, 2026-12-22)."""
from app.core.show_if import expand

LUT = ("WE INTEND TO CLAIM REWARDS UNDER REMISSION OF DUTIES OR TAXES ON EXPORT PRODUCTS "
       "(RODTEP). SUPPLY MEANT FOR EXPORT LETTER OF UNDER TAKING WITHOUT PAYMENT OF IGST "
       "LUT ARN.NO.[[LUT no]]{{ DT.[[LUT Date]]}}.")


def _of(values):
    return lambda label: values.get(label, "")


def test_text_without_placeholders_is_untouched():
    for t in ("", "WE INTEND TO CLAIM REWARDS (RODTEP).", "N", "Y"):
        assert expand(t, _of({})) == t


def test_arn_and_date_are_put_in():
    out = expand(LUT, _of({"LUT no": "AD330326004799Y", "LUT Date": "03.03.2026"}))
    assert out.endswith("LUT ARN.NO.AD330326004799Y DT.03.03.2026.")


def test_a_missing_date_drops_its_piece_whole():
    out = expand(LUT, _of({"LUT no": "AD330326004799Y"}))
    assert out.endswith("LUT ARN.NO.AD330326004799Y.")
    assert "DT." not in out


def test_a_missing_arn_still_leaves_readable_text():
    out = expand(LUT, _of({"LUT Date": "03.03.2026"}))
    assert out.endswith("LUT ARN.NO. DT.03.03.2026.")


def test_values_are_trimmed_and_none_is_blank():
    assert expand("[[a]]|[[b]]", _of({"a": "  x  ", "b": None})) == "x|"


def test_several_fields_in_one_optional_piece():
    t = "A{{ B [[one]] C [[two]]}} D"
    assert expand(t, _of({"one": "1", "two": "2"})) == "A B 1 C 2 D"
    assert expand(t, _of({"one": "1"})) == "A D"


def test_named_fields_lists_what_the_answer_says_not_what_decides_it():
    from app.core.show_if import named_fields

    chain = [{"field": "Scheme Code", "in": ["99"], "then": "NO FOREIGN EXCHANGE", "else": ""},
             {"field": "LUT / IGST", "in": ["LUT"], "then": LUT, "else": "plain"}]
    # the ARN and its date are named by the answer; the two deciding fields are not
    assert named_fields(chain) == {"LUT no", "LUT Date"}


def test_named_fields_is_empty_for_an_ordinary_rule():
    from app.core.show_if import named_fields

    assert named_fields([{"field": "Scheme Code", "in": ["99"], "then": "N", "else": "Y"}]) == set()
    assert named_fields([]) == set()
