"""An item table Document AI returned as columns is rebuilt into rows - and nothing else is."""
from app.core import column_tables


def para(text, x0, y0, x1, y1):
    return {"kind": "paragraph", "x0": x0, "y0": y0, "x1": x1, "y1": y1, "text": text}


def tok(text, x0, y0, x1=None, y1=None):
    return {"text": text, "x0": x0, "y0": y0,
            "x1": x1 if x1 is not None else x0 + 0.05,
            "y1": y1 if y1 is not None else y0 + 0.02}


def a_collapsed_table():
    """Three columns of three values, exactly as Document AI hands them over."""
    blocks = [
        para("29548558\n29531116\n29531127", 0.10, 0.50, 0.20, 0.56),
        para("BEARING\nPAN\nSPRING", 0.30, 0.50, 0.45, 0.56),
        para("3,933\n800\n144", 0.60, 0.50, 0.68, 0.56),
    ]
    tokens = []
    for i, y in enumerate((0.505, 0.525, 0.545)):
        tokens.append(tok(["29548558", "29531116", "29531127"][i], 0.11, y, 0.19, y + 0.012))
        tokens.append(tok(["BEARING", "PAN", "SPRING"][i], 0.31, y, 0.44, y + 0.012))
        tokens.append(tok(["3,933", "800", "144"][i], 0.61, y, 0.67, y + 0.012))
    return blocks, tokens


# ----------------------------------------------------------------- it rebuilds the rows

def test_a_column_collapsed_table_becomes_rows():
    blocks, tokens = a_collapsed_table()
    out = column_tables.rebuild(blocks, tokens)
    assert len(out) == 1 and out[0]["kind"] == "table"
    text = out[0]["text"]
    # every product on its OWN line, with its own quantity beside it
    assert "| 29548558 | BEARING | 3,933 |" in text
    assert "| 29531116 | PAN | 800 |" in text
    assert "| 29531127 | SPRING | 144 |" in text


def test_the_rebuilt_block_keeps_the_band_it_came_from():
    blocks, tokens = a_collapsed_table()
    table = column_tables.rebuild(blocks, tokens)[0]
    assert table["x0"] == 0.10 and table["x1"] == 0.68
    assert table["y0"] == 0.50 and table["y1"] == 0.56


def test_punctuation_is_joined_back_the_way_it_was_printed():
    """Document AI splits "HOUSING-CONVERTER, SAE#3IN" into seven tokens."""
    words = ["HOUSING", "-", "CONVERTER", ",", "SAE", "#", "3IN"]
    x = 0.30
    tokens = []
    for w in words:
        tokens.append(tok(w, x, 0.505, x + 0.02, 0.517))
        x += 0.025
    assert column_tables._cell_text(tokens) == "HOUSING-CONVERTER, SAE#3IN"


# ----------------------------------------------------------------- and leaves everything else

def test_an_ordinary_page_is_untouched():
    blocks = [para("Invoice No 12345", 0.1, 0.1, 0.4, 0.13),
              para("Allison Transmission", 0.1, 0.2, 0.4, 0.23)]
    assert column_tables.rebuild(blocks, [tok("Invoice", 0.11, 0.105)]) is blocks


def test_two_columns_are_a_label_value_pair_not_a_table():
    """structure_engine already reads those correctly - taking them apart is a regression."""
    blocks = [para("Consignee\nShipper\nNotify", 0.1, 0.5, 0.2, 0.56),
              para("ALLISON\nDHL\nSAME", 0.3, 0.5, 0.4, 0.56)]
    assert column_tables.rebuild(blocks, [tok("ALLISON", 0.31, 0.505)]) is blocks


def test_prose_with_line_breaks_is_never_taken_apart():
    """Three long lines are a paragraph, not a column of values."""
    long_line = "Returnable packaging crates are used on a returnable basis in this shipment"
    blocks = [para("\n".join([long_line] * 3), 0.1, 0.5, 0.9, 0.56)] * 3
    assert column_tables.rebuild(blocks, [tok("Returnable", 0.11, 0.505)]) is blocks


def test_no_tokens_changes_nothing():
    blocks, _tokens = a_collapsed_table()
    assert column_tables.rebuild(blocks, []) is blocks


def test_a_rebuild_that_finds_too_few_rows_is_refused():
    """Fewer rows than a column already listed means the band was not understood."""
    blocks, tokens = a_collapsed_table()
    assert column_tables.rebuild(blocks, tokens[:3]) is blocks


def test_a_broken_block_leaves_the_page_exactly_as_it_was():
    blocks = [{"kind": "paragraph", "text": "a\nb\nc"}] * 3      # no coordinates at all
    assert column_tables.rebuild(blocks, [tok("a", 0.1, 0.1)]) is blocks


# ----------------------------------------------------------------- rows and columns

def test_tokens_are_grouped_into_rows_by_their_own_height():
    tokens = [tok("A", 0.1, 0.500, 0.15, 0.512), tok("B", 0.3, 0.503, 0.35, 0.515),
              tok("C", 0.1, 0.540, 0.15, 0.552)]
    rows = column_tables._rows_of(tokens)
    assert [sorted(t["text"] for t in r) for r in rows] == [["A", "B"], ["C"]]


def test_a_token_just_outside_a_column_still_belongs_to_it():
    columns = [{"x0": 0.10, "x1": 0.20}, {"x0": 0.30, "x1": 0.40}]
    assert column_tables._column_of(tok("x", 0.205, 0.5, 0.215), columns) == 0
    assert column_tables._column_of(tok("x", 0.50, 0.5, 0.52), columns) is None


# ----------------------------------------------- the columns come from where the tokens sit

def test_columns_are_found_from_the_token_gaps():
    """A column Document AI never emitted as a paragraph is still found."""
    tokens = [tok("29548558", 0.10, 0.50, 0.18), tok("BEARING", 0.30, 0.50, 0.42),
              tok("3,933", 0.60, 0.50, 0.66)]
    columns = column_tables._columns_from_tokens(tokens)
    assert len(columns) == 3
    assert round(columns[0]["x0"], 2) == 0.10 and round(columns[2]["x1"], 2) == 0.66


def test_words_of_one_cell_are_not_split_into_columns():
    """"PAN ASSEMBLY OIL" is one cell - the spaces inside it are not column gaps."""
    tokens = [tok("PAN", 0.30, 0.50, 0.34), tok("ASSEMBLY", 0.345, 0.50, 0.40),
              tok("OIL", 0.405, 0.50, 0.43)]
    assert len(column_tables._columns_from_tokens(tokens)) == 1


def test_a_value_in_a_column_of_its_own_no_longer_lands_in_its_neighbour():
    """The quantity used to be printed into the container column - JOB-D8E802."""
    blocks = [para("000010\n000011\n000012", 0.05, 0.50, 0.12, 0.56),
              para("29548558\n29531116\n29531127", 0.20, 0.50, 0.30, 0.56),
              para("GM5332\nGM5310\nGM5348", 0.60, 0.50, 0.70, 0.56)]
    tokens = []
    for i, y in enumerate((0.505, 0.525, 0.545)):
        tokens.append(tok(["000010", "000011", "000012"][i], 0.06, y, 0.11, y + 0.012))
        tokens.append(tok(["29548558", "29531116", "29531127"][i], 0.21, y, 0.29, y + 0.012))
        # the quantity column: emitted by nobody, only loose tokens
        tokens.append(tok(["126", "800", "144"][i], 0.42, y, 0.47, y + 0.012))
        tokens.append(tok(["GM5332", "GM5310", "GM5348"][i], 0.61, y, 0.69, y + 0.012))
    text = column_tables.rebuild(blocks, tokens)[0]["text"]
    assert "| 000010 | 29548558 | 126 | GM5332 |" in text
    assert "| 000012 | 29531127 | 144 | GM5348 |" in text
