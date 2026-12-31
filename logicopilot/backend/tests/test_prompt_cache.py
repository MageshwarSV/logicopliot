"""OpenAI prompt cache used on purpose (app/core/llm.py): nothing the model reads may change, the cache
parameters must never cost a read, and a busy key must not hold up a cached instruction."""
import copy
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from openai import BadRequestError, RateLimitError

from app.core import llm, openai_pool
from app.core.config import get_settings

IMG = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


def _kwargs(model="gpt-6-luna"):
    return {"model": model, "messages": [{"role": "user", "content": [{"type": "text", "text": "Read this"}, IMG]}]}


def _limit(code="rate_limit_exceeded"):
    r = httpx.Response(429, request=httpx.Request("POST", "https://x"))
    return RateLimitError("Please try again in 20s.", response=r, body={"code": code})


def _bad(msg):
    return BadRequestError(msg, response=httpx.Response(400, request=httpx.Request("POST", "https://x")), body=None)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(llm, "_prompt_cache_refused", False)
    monkeypatch.setattr(openai_pool, "_pools", {None: [(f"k{i}", f"sk-{i}") for i in range(5)]})
    monkeypatch.setattr(openai_pool, "_cooldowns", {})
    monkeypatch.setattr(openai_pool, "_rr_indices", {})
    monkeypatch.setattr(llm.time, "sleep", lambda s: pytest.fail("waited"))


def _run(answer, **kw):
    sent = []

    def make(api_key, timeout):
        def create(**k):
            sent.append((api_key, k))
            r = answer(len(sent), api_key, k)
            if isinstance(r, Exception):
                raise r
            return r
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    with patch("openai.OpenAI", side_effect=make):
        out = llm.create_chat_completion_with_retry(**kw)
    return out, sent


def _without_cache_marks(k):
    k = copy.deepcopy(k)
    k.pop("extra_body", None)
    for p in k["messages"][0]["content"]:
        p.pop("prompt_cache_breakpoint", None)
    return k


def test_the_model_reads_exactly_the_same():
    kw = _kwargs()
    before = copy.deepcopy(kw)
    out = llm._with_prompt_cache(kw, True)
    assert kw == before                                   # the caller's request is not touched
    assert _without_cache_marks(out) == before
    assert out["extra_body"] == {"prompt_cache_options": {"mode": "explicit"}}
    marks = ["prompt_cache_breakpoint" in p for p in out["messages"][0]["content"]]
    assert marks == [True, False]                         # after the instruction, never on the page


def test_no_cache_point_unless_asked_and_none_for_older_models_or_when_off(monkeypatch):
    assert "prompt_cache_breakpoint" not in str(llm._with_prompt_cache(_kwargs(), False)["messages"])
    old = _kwargs("gpt-4o-mini")
    assert llm._with_prompt_cache(old, True) is old
    monkeypatch.setattr(get_settings(), "openai_prompt_cache", "off")
    kw = _kwargs()
    assert llm._with_prompt_cache(kw, True) is kw


def test_one_instruction_stays_on_one_key_and_plain_calls_still_rotate():
    keys = {_run(lambda *a: "ok", cache_instruction=True, **_kwargs())[1][0][0] for _ in range(6)}
    assert len(keys) == 1
    assert len({_run(lambda *a: "ok", **_kwargs())[1][0][0] for _ in range(5)}) == 5


def test_a_busy_key_hands_over_at_once_without_wait_or_cooldown():
    out, sent = _run(lambda n, *a: _limit() if n == 1 else "ok", cache_instruction=True, **_kwargs())
    assert out == "ok" and len(sent) == 2 and not openai_pool._cooldowns


def test_an_exhausted_key_is_put_aside_and_every_key_still_gets_its_try():
    with pytest.raises(RateLimitError):
        _run(lambda *a: _limit("credit_balance_exhausted"), cache_instruction=True, **_kwargs())
    assert len(openai_pool._cooldowns) == 5
    out, sent = _run(lambda *a: "ok", cache_instruction=True, **_kwargs())
    assert out == "ok" and len(sent) == 1


def test_refused_cache_settings_never_cost_a_read():
    refuse = lambda n, key, k: _bad("Unknown parameter: prompt_cache_options") if "extra_body" in k else "ok"  # noqa: E731
    out, sent = _run(refuse, cache_instruction=True, **_kwargs())
    assert out == "ok" and "extra_body" not in sent[-1][1]
    assert len(_run(refuse, **_kwargs())[1]) == 1         # and it is not tried again


def test_any_other_bad_request_is_raised_as_before():
    with pytest.raises(BadRequestError):
        _run(lambda *a: _bad("max_tokens reached"), **_kwargs())
    assert llm._prompt_cache_refused is False
