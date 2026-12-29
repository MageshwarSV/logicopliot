"""Indian Customs Tariff - phase 2: the nearest-CTH engine (AI replaced by a stub)."""
import pytest

from app.core import customs_tariff as ct
from app.core import customs_tariff_match as m
from app.models.customs_tariff import CthTariffSuggestion, CustomsTariff, CustomsTariffUpload

CODES = ["85177910", "85177920", "85177990", "85176290", "85176210",
         "84733020", "84733099", "39231090", "39239090"]


@pytest.fixture()
def tariff(db_session):
    up = CustomsTariffUpload(file_name="t.xlsx", total_codes=len(CODES))
    db_session.add(up)
    db_session.flush()
    for c in CODES:
        db_session.add(CustomsTariff(cth=c, rate="10%", unit="KGS", is_active=True, upload_id=up.id))
    db_session.add(CustomsTariff(cth="85177000", rate="10%", unit="KGS", is_active=False))
    db_session.commit()
    ct._ACTIVE.clear()
    return db_session


class FakeAI:
    """Answers by step: guesses[n] for step a, picks[n] for step b. Records each call."""

    def __init__(self, guesses=None, picks=None, fits="yes"):
        self.guesses, self.picks, self.calls, self.fits = guesses or {}, picks or {}, [], fits

    def __call__(self, system, user, tenant_id, n_lines):
        if system == m._FITS_SYSTEM:
            return {n: {"n": n, "fits": self.fits} for n in range(1, n_lines + 1)}
        step = "guess" if system == m._GUESS_SYSTEM else "pick"
        self.calls.append((step, user))
        table = self.guesses if step == "guess" else self.picks
        return {n: {"n": n, "cth": c, "confidence": "high"} for n, c in table.items()}


def test_document_cth_in_tariff_needs_no_ai(tariff, monkeypatch):
    ai = FakeAI()
    monkeypatch.setattr(m, "_ask", ai)
    s = m.suggest_one(tariff, doc_cth="8517.79.90", description="PCB")
    assert (s.cth, s.how) == ("85177990", "document") and ai.calls == []


def test_foreign_code_narrows_to_its_subheading(tariff, monkeypatch):
    ai = FakeAI(picks={1: "85177910"})
    monkeypatch.setattr(m, "_ask", ai)
    s = m.suggest_one(tariff, doc_cth="8517.79.0000", part_code="X1", description="Printed circuit board for router")
    assert (s.cth, s.how) == ("85177910", "ai")
    assert [c[0] for c in ai.calls] == ["pick"]                    # no guess step needed
    assert "85177920" in ai.calls[0][1] and "85176290" not in ai.calls[0][1]   # only 851779xx shown


def test_no_document_cth_guesses_then_picks(tariff, monkeypatch):
    ai = FakeAI(guesses={1: "85176299"}, picks={1: "85176290"})
    monkeypatch.setattr(m, "_ask", ai)
    s = m.suggest_one(tariff, part_code="R-55", description="Wireless access point")
    assert (s.cth, s.how) == ("85176290", "ai")
    assert [c[0] for c in ai.calls] == ["guess", "pick"]


def test_answer_outside_the_list_is_never_used(tariff, monkeypatch):
    monkeypatch.setattr(m, "_ask", FakeAI(picks={1: "99999999"}))
    s = m.suggest_one(tariff, doc_cth="39231000", description="Plastic box")
    assert s.cth == "39231090" and s.how == "fallback"            # the 'Other' code of 3923


def test_ai_down_still_gives_an_allowed_code(tariff, monkeypatch):
    monkeypatch.setattr(m, "_ask", lambda *a: {})
    s = m.suggest_one(tariff, doc_cth="847330", description="Laptop part")
    assert s.cth in CODES and s.how == "fallback" and s.cth == "84733099"


def test_inactive_code_is_not_used(tariff, monkeypatch):
    monkeypatch.setattr(m, "_ask", FakeAI(picks={1: "85177000"}))
    s = m.suggest_one(tariff, doc_cth="85177000", description="Parts")
    assert s.cth != "85177000" and s.cth in CODES


def test_remembered_per_tenant(tariff, monkeypatch):
    ai = FakeAI(picks={1: "85177920"})
    monkeypatch.setattr(m, "_ask", ai)
    m.suggest_one(tariff, doc_cth="851779", description="Antenna", tenant_id="t1")
    assert tariff.query(CthTariffSuggestion).count() == 1
    s = m.suggest_one(tariff, doc_cth="851779", description=" antenna ", tenant_id="t1")
    assert (s.cth, s.how) == ("85177920", "ai") and len(ai.calls) == 1        # no second call
    m.suggest_one(tariff, doc_cth="851779", description="Antenna", tenant_id="t2")
    assert len(ai.calls) == 2                                                # other tenant: asked


def test_batch_one_call_per_step_and_nothing_to_go_on(tariff, monkeypatch):
    ai = FakeAI(guesses={1: "39239000"}, picks={1: "85177990", 2: "39239090"})
    monkeypatch.setattr(m, "_ask", ai)
    lines = [m.Line("a", "851779", "", "Board"), m.Line("b", "", "", "Plastic crate"),
             m.Line("c", "85176210", "", ""), m.Line("d")]
    out = m.suggest_many(tariff, lines, None, remember=False)
    assert out["a"].cth == "85177990" and out["b"].cth == "39239090"
    assert out["c"].how == "document" and out["d"].cth == "" and out["d"].note
    assert [c[0] for c in ai.calls] == ["guess", "pick"]


def test_no_tariff_loaded(db_session):
    ct._ACTIVE.clear()
    s = m.suggest_one(db_session, doc_cth="85177990")
    assert s.cth == "" and "not been uploaded" in s.note


def test_residual():
    assert m.residual(["85177910", "85177920", "85177990"]) == "85177990"
    assert m.residual(["01012100"]) == "01012100"
    assert m.residual([]) == ""


def test_a_line_the_first_guess_cannot_place_gets_one_more_try_with_the_shipment(tariff, monkeypatch):
    """20 Dec 2026: Vestas "TUBE 10,3X1000 FOR CABLE TIE" was left with no CTH after one guess."""
    calls = []

    def ai(system, user, tenant_id, n_lines):
        calls.append(user)
        if system == m._GUESS_SYSTEM:
            return {1: {"n": 1, "cth": "39231090" if "Shipment: Supplier Name: VESTAS" in user else ""}}
        return {1: {"n": 1, "cth": "39231090", "confidence": "medium"}}

    monkeypatch.setattr(m, "_ask", ai)
    out = m.suggest_many(tariff, [m.Line("a", "", "1117323", "TUBE 10,3X1000 FOR CABLE TIE")], None,
                         context="Supplier Name: VESTAS")
    assert out["a"].cth == "39231090" and out["a"].how == "ai"
    assert len(calls) == 3 and m._RETRY_NOTE in calls[1]


def test_three_failed_tries_leave_the_line_empty_with_a_note(tariff, monkeypatch):
    monkeypatch.setattr(m, "_ask", lambda *a: {})
    out = m.suggest_many(tariff, [m.Line("a", "", "3TJ00427AAAA", "MPP_FS-M2_5-L4-PH_")], None)
    assert out["a"].cth == "" and "three tries" in out["a"].note


def test_the_third_try_chooses_from_the_tariffs_own_headings(tariff, monkeypatch):
    calls = []

    def ai(system, user, tenant_id, n_lines):
        calls.append(user)
        if system == m._GUESS_SYSTEM:
            return {1: {"n": 1, "cth": "85170000" if "3923 3926" in user or "3923 8473 8517" in user else "99990000"}}
        return {1: {"n": 1, "cth": "85177990", "confidence": "low"}}

    monkeypatch.setattr(m, "_ask", ai)
    out = m.suggest_many(tariff, [m.Line("a", "", "202981", "2J33 ,D20500MM")], None, context="Supplier: X-MAG")
    assert (out["a"].cth, out["a"].how) == ("85177990", "ai")
    assert len(calls) == 4 and "Shipment: Supplier: X-MAG" in calls[2]


def test_a_cut_off_answer_is_asked_again_with_more_room(monkeypatch):
    """JOB-C50833, 25 Dec 2026: the model used all its room thinking and answered nothing."""
    from types import SimpleNamespace as NS

    from app.core import config, llm

    rooms = []

    def call(**k):
        rooms.append(k["max_tokens"])
        cut = len(rooms) == 1
        text = "" if cut else '{"lines": [{"n": 1, "cth": "85051110"}]}'
        return NS(choices=[NS(finish_reason="length" if cut else "stop", message=NS(content=text))])

    monkeypatch.setattr(config, "get_settings", lambda: NS(openai_api_key="x", openai_model="gpt-6-luna"))
    monkeypatch.setattr(llm, "create_chat_completion_with_retry", call)
    assert m._ask("s", "u", None, 3) == {1: {"n": 1, "cth": "85051110"}}
    assert rooms[0] >= 1000 and rooms[1] == 4 * rooms[0]


# ---- the HS code printed on the waybill (JOB-D80F4A, 29 Dec 2026)

FILM = [("3923909000", "SELF-ADHESIVE PROTECTIVE FILM")]


def test_a_line_the_ai_finds_the_waybill_code_fits_gets_that_code(tariff, monkeypatch):
    ai = FakeAI(guesses={1: "39239010", 2: "85177910"}, picks={1: "39239090", 2: "85177910"})
    monkeypatch.setattr(m, "_ask", ai)
    out = m.suggest_many(tariff, [m.Line("a", "", "7Q", "HSG MASK"), m.Line("b", "", "9", "PCB")], None, waybill=FILM)
    assert out["a"].cth == "39239090" and "waybill" in out["a"].note
    assert out["b"].cth == "85177910" and "waybill" not in out["b"].note       # a mixed shipment stays mixed
    assert "SELF-ADHESIVE PROTECTIVE FILM" in ai.calls[0][1]


def test_an_old_answer_is_not_reused_once_a_waybill_names_the_goods(tariff, monkeypatch):
    monkeypatch.setattr(m, "_ask", FakeAI(guesses={1: "85177910"}, picks={1: "85177910"}))
    line = m.Line(0, "", "7Q", "HSG MASK")
    assert m.suggest_many(tariff, [line], None)[0].cth == "85177910"
    monkeypatch.setattr(m, "_ask", FakeAI(guesses={1: "39239090"}, picks={1: "39239090"}))
    assert m.suggest_many(tariff, [line], None, waybill=FILM)[0].cth == "39239090"
    assert m.suggest_many(tariff, [line], None)[0].cth == "85177910"


def test_the_code_on_the_document_still_comes_first(tariff, monkeypatch):
    ai = FakeAI()
    monkeypatch.setattr(m, "_ask", ai)
    assert m.suggest_many(tariff, [m.Line(0, "85177990", "", "PCB")], None, waybill=FILM)[0].how == "document"
    assert ai.calls == []


def test_a_waybill_code_that_is_not_the_goods_is_never_told(tariff, monkeypatch):
    ai = FakeAI(guesses={1: "85177910"}, picks={1: "85177910"}, fits="no")
    monkeypatch.setattr(m, "_ask", ai)
    out = m.suggest_many(tariff, [m.Line(0, "", "V", "VALVE")], None, waybill=[("39239090", "VALVES AND PARTS")])
    assert out[0].cth == "85177910" and "39239090" not in ai.calls[0][1]


def test_codes_printed_on_a_waybill():
    from app.core.waybill_hs import printed

    assert printed("L.C.L CY/CY SELF-ADHESIVE PROTECTIVE FILM\nHS:3919909090 INVOICE NO:KC2026") == [
        ("3919909090", "L.C.L CY/CY SELF-ADHESIVE PROTECTIVE FILM")]
    assert [d for d, _w in printed("PARTS H.S. CODE: 8517.79, 8504.40.90 / HS CODE 851779")] == ["851779", "85044090"]
    assert printed("PHS 12345678 SHS NO 1 CARTONS 3919909090") == []
