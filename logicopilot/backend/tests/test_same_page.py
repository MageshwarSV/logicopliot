"""Two URLs that mean the same ERP screen (24 Dec 2026).

An optional switch_tab whose tab never opened may carry on only when the page we are already
on IS the page it wanted - that is what makes it safe to skip. The ERP's URLs differ run to
run in their query string (session ids, &rpp=...), so the comparison is on the path."""
from app.core.browser import _same_page

HOME = "https://4slogistics.liveimpex.pro/NewHomePage.aspx"


def test_the_same_screen_whatever_the_query_string():
    assert _same_page(HOME, HOME)
    assert _same_page(HOME + "?JobId=3073128&rpp=1798011373973", HOME)
    assert _same_page(HOME + "/", HOME)
    assert _same_page(HOME.upper().replace("HTTPS", "https"), HOME)


def test_a_different_screen_is_not_the_same():
    assert not _same_page("https://4slogistics.liveimpex.pro/Modules/CustomClearing/Import/ImpDoc.aspx", HOME)
    assert not _same_page(HOME, "https://4slogistics.liveimpex.pro/Login.aspx")


def test_another_host_is_never_the_same():
    assert not _same_page("https://other.example.com/NewHomePage.aspx", HOME)


def test_nothing_on_either_side_is_never_a_match():
    assert not _same_page("", HOME)
    assert not _same_page(HOME, "")
    assert not _same_page("", "")
