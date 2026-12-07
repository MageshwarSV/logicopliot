"""Ex-Bond mails: mails a mailbox receives that are NOT pre-alerts, told apart by their subject
(2026-12-07).

Why: the Air Import and Sea Import mailboxes also receive Ex-Bond checklist approvals, e.g.
"EX BOND CHECKLIST APPROVAL __ FATP -MAR MONTH WK -3 APR - DEMAND __ 4S SEA". Read as a
pre-alert, each one became a job nobody wanted. A Super Admin lists the Ex-Bond subjects per
mailbox (Email Puller > the mailbox's drawer, stored on ConnectedMailbox.exbond_subjects); a
mail whose subject matches one is recorded as "exbond" and never becomes a job - checked
before anything is downloaded, split, OCR'd, sent to the AI or billed.

How a subject matches a saved one ("matches or almost matches"):
  - Capitals, spaces and punctuation do not matter: "EX-BOND", "Ex Bond", "EXBOND" are the same.
  - The parts that change from mail to mail are left out of the saved subject before comparing:
    numbers and words with digits (WK -3, 4S, 07.12, job and BL numbers), month names,
    WK/WEEK, RE/FW/FWD. So the whole subject of one real mail can be pasted as it is and
    next month's mail still matches.
  - Every remaining word must be in the mail's subject, in any order. A word of 4+ letters
    may be slightly misspelt (CHECKLST, APROVAL). A saved subject of 5+ words may miss one.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_MONTHS = {
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "SEPT", "OCT", "NOV", "DEC",
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "JUNE", "JULY", "AUGUST", "SEPTEMBER",
    "OCTOBER", "NOVEMBER", "DECEMBER",
}
_NOISE = _MONTHS | {"WK", "WEEK", "RE", "FW", "FWD"}
_MAX_PHRASES = 50
_MAX_LEN = 300


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", (text or "").upper())


def key_words(phrase: str) -> list[str]:
    """The words of a saved subject that must be found - the changing parts left out."""
    return [w for w in _words(phrase) if w not in _NOISE and not any(c.isdigit() for c in w)]


def _compact(words: list[str]) -> str:
    return "".join(words)


def _word_found(word: str, subject_words: list[str]) -> bool:
    if word in subject_words:
        return True
    if len(word) < 4:
        return False
    return any(len(s) >= 3 and SequenceMatcher(None, word, s).ratio() >= 0.8 for s in subject_words)


def matches(subject: str, phrase: str) -> bool:
    """True when the mail's subject matches (or almost matches) one saved Ex-Bond subject."""
    need = key_words(phrase)
    if not need:
        return False
    subject_words = _words(subject)
    # "EX BOND" saved, "EXBOND" written (or the other way round): compare without spaces too.
    if _compact(need) in _compact(subject_words):
        return True
    # Saved "EX BOND", subject "EXBOND": the two saved words count as one.
    joined_in_subject = set(subject_words)
    need_words: list[str] = []
    i = 0
    while i < len(need):
        if i + 1 < len(need) and need[i] + need[i + 1] in joined_in_subject:
            need_words.append(need[i] + need[i + 1])
            i += 2
        else:
            need_words.append(need[i])
            i += 1
    # Saved "EXBOND", subject "EX BOND": the subject's neighbouring words are also tried joined.
    pool = list(subject_words) + [a + b for a, b in zip(subject_words, subject_words[1:])]
    missing = [w for w in need_words if not _word_found(w, pool)]
    return not missing or (len(need_words) >= 5 and len(missing) == 1)


def matching_phrase(subject: str, phrases) -> str | None:
    """The first saved Ex-Bond subject this mail's subject matches, or None."""
    for phrase in phrases or []:
        if isinstance(phrase, str) and matches(subject, phrase):
            return phrase
    return None


def clean_phrases(phrases) -> list[str]:
    """What is stored: trimmed, no blanks, no repeats (case ignored), each with something
    real to compare (a subject of only numbers and months would match nothing)."""
    out: list[str] = []
    seen: set[str] = set()
    for p in phrases or []:
        text = re.sub(r"\s+", " ", str(p or "")).strip()[:_MAX_LEN]
        # At least 4 letters to compare: "A" or "SEA" alone would catch real pre-alerts.
        if not text or len(_compact(key_words(text))) < 4:
            continue
        k = " ".join(key_words(text))
        if k in seen:
            continue
        seen.add(k)
        out.append(text)
    return out[:_MAX_PHRASES]
