"""A read a restart interrupted goes on from the AI answers it had: each asked once in all, the values the
same; a new read never sees an old answer."""
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

import pytest
from openai.types.chat import ChatCompletion

from app.core import kept_answers as ka, llm


class FakeRedis:
    def __init__(self):
        self.data = {}

    def hgetall(self, k):
        return dict(self.data.get(k, {}))

    def delete(self, k):
        self.data.pop(k, None)

    def pipeline(self, transaction=False):
        return self

    def hset(self, k, f, v):
        self.data.setdefault(k, {})[f] = v

    def expire(self, k, s):
        pass

    def execute(self):
        pass


class Killed(BaseException):
    pass


@pytest.fixture
def ai(monkeypatch):
    r, asked = FakeRedis(), []
    monkeypatch.setattr(ka, "_client", lambda: r)

    def create(**kw):
        text = kw["messages"][0]["content"]
        if text == "KILL" and not getattr(create, "again", False):
            raise Killed()
        asked.append(text)
        return ChatCompletion.model_validate({"id": "x", "object": "chat.completion", "created": 1, "model": "m", "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({text: len(asked)})}}]})

    client = NS(chat=NS(completions=NS(create=create)))
    ask = lambda t: llm.create_chat_completion_with_retry(client, model="gpt-6-luna", max_tokens=5,
                                                          messages=[{"role": "user", "content": t}]).choices[0].message.content
    return NS(redis=r, asked=asked, ask=ask, create=create)


JOB = NS(id="j1")


def test_an_interrupted_read_asks_only_what_was_not_answered(ai):
    @ka.keeps_answers
    def read(db, job):
        with ThreadPoolExecutor(3) as pool:                      # as the prefetch does
            first = list(pool.map(ka.in_this_context(ai.ask), ["a", "b", "c"]))
        return first + [ai.ask("KILL"), ai.ask("d")]

    with pytest.raises(Killed):
        read(None, JOB)
    assert sorted(ai.asked) == ["a", "b", "c"] and len(ai.redis.data["xread:answers:j1"]) == 3
    had = {k: v for t in ai.redis.data["xread:answers:j1"].values()
           for k, v in json.loads(json.loads(t)["choices"][0]["message"]["content"]).items()}
    ai.create.__dict__["again"] = True
    out = read(None, JOB)
    assert [json.loads(x) for x in out[:3]] == [{"a": had["a"]}, {"b": had["b"]}, {"c": had["c"]}]
    assert sorted(ai.asked) == ["KILL", "a", "b", "c", "d"]
    assert ai.redis.data == {}                                    # finished: nothing kept


def test_the_same_question_asked_again_is_really_asked(ai):
    @ka.keeps_answers
    def read(db, job):
        return ai.ask("a"), ai.ask("a")

    one, two = read(None, JOB)
    assert one != two and ai.asked == ["a", "a"]


def test_a_changed_question_and_a_new_read_are_asked_anew(ai):
    @ka.keeps_answers
    def read(db, job, *texts):
        return [ai.ask(t) for t in texts]

    for _ in range(2):
        with pytest.raises(Killed):
            read(None, JOB, "a", "KILL")
        ka.forget("j1")                                           # Extract / Re-run
    assert ai.asked == ["a", "a"]
    with pytest.raises(Killed):
        read(None, JOB, "a", "KILL")
    with pytest.raises(Killed):
        read(None, JOB, "a, but asked another way", "KILL")
    assert ai.asked == ["a", "a", "a", "a, but asked another way"]
    with pytest.raises(Killed):
        read(None, NS(id="another"), "a", "KILL")
    assert len(ai.asked) == 5


def test_no_redis_or_a_broken_one_never_stops_a_read(ai, monkeypatch):
    @ka.keeps_answers
    def read(db, job):
        return ai.ask("a")

    monkeypatch.setattr(ka, "_client", lambda: None)
    assert read(None, JOB)
    bad = FakeRedis()
    bad.execute = lambda: (_ for _ in ()).throw(ConnectionError())
    monkeypatch.setattr(ka, "_client", lambda: bad)
    assert read(None, JOB)

    def down():
        raise ConnectionError()
    monkeypatch.setattr(ka, "_client", down)
    assert read(None, JOB)
    ka.forget("j1")
    assert ai.asked == ["a", "a", "a"]


def test_outside_a_read_nothing_is_kept(ai):
    ai.ask("a")
    assert ai.redis.data == {}
