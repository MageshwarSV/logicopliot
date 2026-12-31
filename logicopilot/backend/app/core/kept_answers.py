"""A read that a restart interrupted goes on from the AI answers it already had (31 Dec 2026).

run_extraction saves a job's values only at its end, so a deploy in the middle made the job start
again from its first document: minutes lost, and every AI call paid twice. Now each answer is also
kept in Redis the moment it arrives, under the EXACT request (model, instruction, pictures, every
parameter). After a restart the same read runs again from the top, exactly as always - a request
that already has its answer gets it back, every other one goes to the AI.

  - Only an interrupted read finds anything: a new read, Extract or Re-run empties the job's
    answers first (forget, from jobs._begin_extraction), and a finished read deletes them.
  - A request that changed - another instruction, model or page after a deploy - has no answer
    here and is asked again.
  - The same request asked twice in one read (a blank answer is asked once more) is kept as the
    1st and the 2nd, so the second asking is never answered with the first one's blank.
  - Kept KEEP_SECONDS at most. Without Redis, or with EXTRACT_KEEP_ANSWERS=0, nothing is kept and
    a read behaves as it did. Nothing here can fail a read.
"""
from __future__ import annotations

import contextvars
import functools
import logging
import threading

logger = logging.getLogger(__name__)

KEEP_SECONDS = 6 * 3600
_current: contextvars.ContextVar["Kept | None"] = contextvars.ContextVar("kept_answers", default=None)


def _key(job_id: str) -> str:
    return f"xread:answers:{job_id}"


def _client():
    from app.core.config import get_settings
    from app.core.erp_redis_queue import _redis

    return _redis() if get_settings().extract_keep_answers else None


class Kept:
    """One job's answers during one read. Used from several threads at once."""

    def __init__(self, job_id: str, client):
        self.job_id, self._client = job_id, client
        self._lock = threading.Lock()
        self._asked: dict[str, int] = {}
        self._before: dict[str, str] = client.hgetall(_key(job_id)) or {}
        self.before, self.used, self.saved = len(self._before), 0, 0

    def ticket(self, kwargs: dict) -> str:
        """Names this asking of this request: its fingerprint, and the how-manieth time in this read."""
        from app.core.ai_practice import request_key

        digest = request_key(kwargs)
        with self._lock:
            n = self._asked[digest] = self._asked.get(digest, 0) + 1
        return f"{digest}:{n}"

    def answer(self, ticket: str):
        raw = self._before.get(ticket)
        if raw is None:
            return None
        from openai.types.chat import ChatCompletion

        try:
            resp = ChatCompletion.model_validate_json(raw)
        except ValueError:
            return None
        with self._lock:
            self.used += 1
        return resp

    def save(self, ticket: str, resp) -> None:
        try:
            pipe = self._client.pipeline(transaction=False)
            pipe.hset(_key(self.job_id), ticket, resp.model_dump_json())
            pipe.expire(_key(self.job_id), KEEP_SECONDS)
            pipe.execute()
            with self._lock:
                self.saved += 1
        except Exception:  # noqa: BLE001 - the read has its answer; only a restart would miss it
            logger.warning("job %s: an AI answer could not be kept", self.job_id, exc_info=True)


def current() -> Kept | None:
    return _current.get()


def forget(job_id: str) -> None:
    """A read that starts anew must not see what an earlier one was told."""
    try:
        client = _client()
        if client is not None:
            client.delete(_key(job_id))
    except Exception:  # noqa: BLE001
        logger.warning("job %s: its kept AI answers could not be removed", job_id, exc_info=True)


def in_this_context(fn):
    """fn for another thread: a pool's threads do not see the read they work for by themselves."""
    ctx = contextvars.copy_context()
    return lambda *a, **k: ctx.copy().run(fn, *a, **k)


def keeps_answers(read):
    """Around run_extraction(db, job, ...). Finished: the answers go. Failed or killed: they stay
    for the resumed read (or until forget / KEEP_SECONDS)."""

    @functools.wraps(read)
    def wrapped(db, job, *args, **kwargs):
        kept = None
        try:
            client = _client()
            kept = Kept(job.id, client) if client is not None else None
        except Exception:  # noqa: BLE001
            logger.warning("job %s: read without keeping its AI answers", job.id, exc_info=True)
        if kept is None:
            return read(db, job, *args, **kwargs)
        token = _current.set(kept)
        try:
            out = read(db, job, *args, **kwargs)
        finally:
            _current.reset(token)
            if kept.before:
                logger.warning("job %s: read went on after an interruption - %d AI answers were there, %d used, %d asked now",
                               kept.job_id, kept.before, kept.used, kept.saved)
        forget(kept.job_id)
        return out

    return wrapped
