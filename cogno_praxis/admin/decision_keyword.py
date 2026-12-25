"""The KEYWORD that a LARGE administrative decision needs — PURE: no store, no environment, no log.

A LARGE change request (:mod:`.changes`) waits in ``awaiting_decision``. The administrator's
decision on it (approve, refuse, ask for an adjustment) is accepted only together with a keyword
the deployment keeps secret. This module compares a keyword (:func:`check_decision_keyword`), says
how strong the configured one is (:func:`keyword_strength`), says which decisions need it
(:func:`requires_keyword`), and takes it OUT of any text before that text is read, stored or shown
(:func:`carries_decision_keyword`, :func:`mask_decision_keyword`).

**The keyword is a parameter with no default.** Every function takes the configured value as
``secret``; the host reads it from wherever it keeps its secrets, passes it, and this module
forgets it. ``None`` — or anything that is not a non-blank string — means «not configured», and so
does a string of nothing but punctuation and characters no screen shows: it holds no word to
compare, or to find in a text.

**Fail-CLOSED.** No secret configured → ``ok=False`` with reason ``keyword_not_configured``: a
deployment that forgot to set one refuses every large decision, it never waves them through. A
blank or non-string ``provided`` → ``missing``.

**The comparison is constant-time** (``hmac.compare_digest``). Both sides are first reduced to
their SHA-256 digest, so the time does not depend on the LENGTH of either value
(``compare_digest`` is constant-time only for equal lengths), and encoded with ``surrogatepass``
so a malformed string can never raise an encoding error that would quote one of its characters.
Surrounding whitespace is stripped from both sides: a keyword typed in a chat carries a stray
space more often than a real secret begins with one.

**Never leaves.** Neither the secret nor the provided value is logged, returned, stored, or put
in an exception's message: :class:`KeywordCheck` carries a boolean and a reason from the closed
:data:`KEYWORD_REASONS`, and its ``repr`` is exactly that. This module logs nothing.

**What the caller still owns.** Which text to mask, and when: every text that may carry the
keyword passes :func:`mask_decision_keyword` BEFORE a model, a store, a log or a person reads it.
And who may be told: a visible refusal («that was the keyword») shown to anybody who is not the
administrator is an ORACLE — a stranger tests guesses message by message — so for them the
keyword is removed and the message is answered as if it had never been written.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

from cogno_praxis.admin.changes import SMALL, ChangeClassification

OK = "ok"
MISMATCH = "mismatch"
NOT_CONFIGURED = "keyword_not_configured"
MISSING = "missing"

#: The closed alphabet of :attr:`KeywordCheck.reason`.
KEYWORD_REASONS: "frozenset[str]" = frozenset({OK, MISMATCH, NOT_CONFIGURED, MISSING})


@dataclass(frozen=True)
class KeywordCheck:
    ok: bool
    reason: str


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.strip().encode("utf-8", "surrogatepass")).digest()


def check_decision_keyword(provided: Any, *, secret: "Optional[str]") -> KeywordCheck:
    """Is ``provided`` the configured keyword ``secret``? A blank or :func:`only_punctuation`
    secret is «not configured», whatever was provided. Never raises; never returns or logs either
    value."""
    if not isinstance(secret, str) or only_punctuation(secret):
        return KeywordCheck(ok=False, reason=NOT_CONFIGURED)
    if not isinstance(provided, str) or not provided.strip():
        return KeywordCheck(ok=False, reason=MISSING)
    if hmac.compare_digest(_digest(provided), _digest(secret)):
        return KeywordCheck(ok=True, reason=OK)
    return KeywordCheck(ok=False, reason=MISMATCH)


# ── how strong the configured keyword is ─────────────────────────────────────────────────

#: THE MINIMUM. A keyword with fewer characters than this is WEAK, and :func:`~.decision.decide`
#: approves nothing with a weak one. Counted without the whitespace and the punctuation at its two
#: ends, which a text is not asked for either (:func:`carries_decision_keyword`).
MIN_KEYWORD_CHARS = 16

STRONG = "ok"
WEAK_SHORT = "weak_short"
WEAK_DIGITS = "weak_digits_only"
WEAK_WORD = "weak_single_word"
WEAK_ENTROPY = "weak_low_entropy"
WEAK_PUNCTUATION = "weak_punctuation_only"
#: The closed alphabet of :func:`keyword_strength`. A class says WHY, never the length.
STRENGTH_CLASSES: "frozenset[str]" = frozenset(
    {STRONG, WEAK_SHORT, WEAK_DIGITS, WEAK_WORD, WEAK_ENTROPY, WEAK_PUNCTUATION,
     NOT_CONFIGURED})

#: The ENTROPY floor: the form check alone lets ``aaaaaaaa11111111`` pass. A keyword is weak when
#: it has fewer than :data:`MIN_DISTINCT_CHARS` distinct characters, or its EMPIRICAL Shannon
#: entropy — the per-character entropy of its own character counts, times its length — is under
#: :data:`MIN_ENTROPY_BITS`, or it is a block REPEATED (``abcdabcd…``, ``Passw0rd!Passw0rd!``). An
#: estimate of the string's variety, not of how hard it is to guess (a dictionary phrase scores
#: high): a floor against the degenerate forms, set so a passphrase of four ordinary words passes
#: with room.
MIN_DISTINCT_CHARS = 6
MIN_ENTROPY_BITS = 48.0

_ONE_WORD = re.compile(r"^[^\W\d_]+$")


def _entropy_bits(value: str) -> float:
    """The empirical Shannon entropy of ``value``'s characters, times its length (bits)."""
    n = len(value)
    counts: "dict[str, int]" = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum(c / n * math.log2(c / n) for c in counts.values()) * n


def _is_repeated_block(value: str) -> bool:
    """Is ``value`` one shorter block written over and over (``abab``, ``xyzxyzxyz``)?"""
    return len(value) > 1 and (value + value).find(value, 1) < len(value)


def low_entropy(value: str) -> bool:
    """Is ``value`` under the entropy floor (:data:`MIN_DISTINCT_CHARS`,
    :data:`MIN_ENTROPY_BITS`, a repeated block)? Pure."""
    return (len(set(value)) < MIN_DISTINCT_CHARS or _entropy_bits(value) < MIN_ENTROPY_BITS
            or _is_repeated_block(value))


def only_punctuation(value: str) -> bool:
    """Does ``value`` hold nothing but punctuation, whitespace and characters no screen shows? A
    blank does. Read in the folded form (:func:`_fold_with_spans`), where every dash is ``-``: it is
    the ONE rule of «not configured», for the comparison and for the mask. Pure."""
    return all(ch in (" ", _GAP) or unicodedata.category(ch).startswith("P")
               for ch in _fold_with_spans(value)[0])


def _without_ends(value: str) -> str:
    """``value`` without the whitespace, the punctuation and the unseen characters at its two
    ends."""
    def is_end(ch: str) -> bool:
        return ch.isspace() or _may_be_nothing(ch) or _is_boundary_punct(ch)
    a, b = 0, len(value)
    while a < b and is_end(value[a]):
        a += 1
    while b > a and is_end(value[b - 1]):
        b -= 1
    return value[a:b]


def keyword_strength(secret: "Optional[str]") -> str:
    """How strong is the configured keyword — judged by its FORM only, never compared to anything,
    and WITHOUT the whitespace and the punctuation at its two ends (:data:`MIN_KEYWORD_CHARS`):

    * ``keyword_not_configured`` — absent or blank;
    * ``weak_punctuation_only`` — nothing but punctuation (:func:`only_punctuation`): no keyword at
      all, and :func:`check_decision_keyword` refuses it as such;
    * ``weak_digits_only`` — only digits (a PIN, a date);
    * ``weak_short`` — fewer than :data:`MIN_KEYWORD_CHARS` characters;
    * ``weak_single_word`` — ONE run of letters, with no digit, separator or symbol. A dictionary
      is not shipped, so a dictionary word is read by its shape: a single word of letters, any
      length — stricter than a dictionary, never looser;
    * ``weak_low_entropy`` — under the entropy floor (:func:`low_entropy`: too few distinct
      characters, too few bits, or one block repeated);
    * ``ok`` otherwise.

    :func:`~.decision.decide` asks it: with anything but ``ok`` it approves nothing and adjusts
    nothing. Refusing a request only lowers the risk, so a refusal may go through while a weak
    keyword is being replaced. A host asks it at start-up too, to say so early.

    Never raises; never returns, logs or stores the value or its length."""
    if not isinstance(secret, str) or not secret.strip():
        return NOT_CONFIGURED
    if only_punctuation(secret):
        return WEAK_PUNCTUATION
    whole, value = secret.strip(), _without_ends(secret)
    if value.isdigit():
        return WEAK_DIGITS
    if len(value) < MIN_KEYWORD_CHARS:
        return WEAK_SHORT
    if _ONE_WORD.match(value):
        return WEAK_WORD
    if low_entropy(value) or low_entropy(whole):
        return WEAK_ENTROPY
    return STRONG


# ── which decisions need it ──────────────────────────────────────────────────────────────

def requires_keyword(classification: Any) -> bool:
    """True unless the classification is EXPLICITLY small — LARGE, absent or unreadable all need
    the keyword (fail-closed). Accepts a :class:`~.changes.ChangeClassification` or its size
    string; any other object, whatever it says of itself, needs the keyword."""
    size = (classification.size if isinstance(classification, ChangeClassification)
            else classification)
    return size != SMALL


# ── the keyword never stays in a text ────────────────────────────────────────────────────

#: Punctuation that may stand beside a space inside a phrase («alpha.  bravo», «alpha, bravo»), and
#: at either end of a keyword, without being part of it.
_BOUNDARY_PUNCT = frozenset(".,;:!?")
#: The hyphens, dashes and minus signs that Unicode files outside its dash category (``Pd``): the
#: modifier letter minus, the hyphen bullet, the swung dash, the minus sign (the superscript and
#: subscript ones fold to it), the heavy minus and the dash with an upturn.
_DASH_SYMBOLS = frozenset("\u02d7\u2043\u2053\u2212\u2796\u2e43")

#: The Unicode categories of the marks, which belong to the character before them: a combining
#: accent or stem, a vowel sign, an enclosing circle, a variation selector.
_MARK_CATEGORIES = frozenset({"Mn", "Mc", "Me"})
#: The Unicode categories of what no screen shows by itself: the marks, the format characters, and
#: the controls that are not whitespace.
_UNSEEN_CATEGORIES = _MARK_CATEGORIES | {"Cf", "Cc"}
#: Default-ignorable code points Unicode has not assigned (``Cn``), so no category names them.
_UNASSIGNED_IGNORABLE = frozenset("\u2065\ufff0\ufff1\ufff2\ufff3\ufff4\ufff5\ufff6\ufff7\ufff8")
_IGNORABLE_PLANE = ("\U000e0000", "\U000e0fff")

#: One may stand for a space of a phrase, or break a word too long for its line.
_LINE_BREAKS = "\n\r"

#: Drawn as nothing on one screen and as a gap on another, so whether one sits INSIDE a word or
#: BETWEEN two cannot be told from the text, and each occurrence is read both ways: the line breaks
#: (:data:`_LINE_BREAKS`), the ZERO WIDTH SPACE, the vertical tab, the form feed, the information
#: separators, NEL, the line and paragraph separators, the Hangul fillers, the blank braille
#: pattern, the null notehead and the object replacement character.
_EITHER = frozenset(_LINE_BREAKS + "\u200b\x0b\x0c\x1c\x1d\x1e\x1f\x85\u2028\u2029"
                    "\u115f\u1160\u3164\uffa0\u2800\U0001d159\ufffc")
#: How a run of :data:`_EITHER` is written in the folded form.
_GAP = "\u200b"


def _unseen(ch: str) -> bool:
    """Is ``ch`` a character no screen shows, and no separator either? Matching ignores it."""
    if ch.isspace() or ch in _EITHER:
        return False
    return (unicodedata.category(ch) in _UNSEEN_CATEGORIES or ch in _UNASSIGNED_IGNORABLE
            or _IGNORABLE_PLANE[0] <= ch <= _IGNORABLE_PLANE[1])


def _may_be_nothing(ch: str) -> bool:
    return ch in _EITHER or _unseen(ch)


def _is_mark(ch: str) -> bool:
    """A character that belongs to the one before it."""
    return bool(unicodedata.combining(ch)) or unicodedata.category(ch) in _MARK_CATEGORIES


def _is_dash(ch: str) -> bool:
    """A hyphen, a dash or a minus sign — each one is ``-`` in the folded form."""
    return unicodedata.category(ch) == "Pd" or ch in _DASH_SYMBOLS


def _fold(text: str) -> str:
    """The package's one accent-and-case fold (the scheduler's and the bookkeeper's ``_fold``):
    NFKD, the combining marks dropped, ``casefold`` LAST — the order is what makes it idempotent.
    Written here because this vertical imports no sibling; a test pins the copies equal."""
    folded = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()


def _is_boundary_punct(ch: str) -> bool:
    """:data:`_BOUNDARY_PUNCT` in any width («！», «…»)."""
    if ch < "\x80":
        return ch in _BOUNDARY_PUNCT
    folded = _fold(ch)
    return bool(folded) and all(c in _BOUNDARY_PUNCT for c in folded)


def _fold_with_spans(text: str) -> "tuple[str, list[tuple[int, int]]]":
    """``text`` FOLDED the way the keyword is compared, and, for every folded character, the span
    of ORIGINAL text it came from — so a match found in the folded form is removed from the text
    the sender wrote, whole.

    * **what no screen shows is dropped** (:func:`_unseen`: format characters, marks, controls,
      variation selectors): a keyword with one inside reads the same to a person and must read the
      same here;
    * **one fold per grapheme** (a base character with the marks that follow it; :func:`_fold`):
      full-width forms, ligatures and compatibility digits fold to their plain form, an accent —
      precomposed or decomposed — folds away, ``ß`` → ``ss``, any case. An accent the keyword does
      not have is therefore the SAME word here: the excess stays on the safe side;
    * **the separators of a PHRASE**: a run of whitespace, boundary punctuation
      (:data:`_BOUNDARY_PUNCT`) and unseen characters that holds at least one whitespace is ONE
      space («alpha.  bravo», a tab), and every dash (:func:`_is_dash`) is ``-``. A hyphen is not a
      space: «a-b» and «a b» stay two words;
    * **a gap that may be either** (:data:`_EITHER`, a line break first): a run that holds one and
      no other whitespace is :data:`_GAP` followed by the run's punctuation, and the pattern
      (:func:`_keyword_pattern`) reads it as nothing or as a space, occurrence by occurrence.
    """
    out: "list[str]" = []
    spans: "list[tuple[int, int]]" = []
    n = len(text)

    def emit(folded: str, a: int, b: int) -> None:
        out.append(folded)
        spans.extend([(a, b)] * len(folded))

    i = 0
    while i < n:
        ch = text[i]
        if ch.isspace() or ch in _EITHER or _is_boundary_punct(ch):
            space = gap = False
            punct: "list[int]" = []
            j = i
            while j < n:
                c = text[j]
                if c in _EITHER:
                    gap = True
                elif c.isspace():
                    space = True
                elif _is_boundary_punct(c):
                    punct.append(j)
                elif not _unseen(c):
                    break
                j += 1
            if space:
                emit(" ", i, j)
            else:
                if gap:
                    emit(_GAP, i, j)
                for k in punct:
                    emit(_fold(text[k]), k, k + 1)
            i = j
        elif _unseen(ch):
            i += 1
        else:
            j = i + 1
            while j < n and _is_mark(text[j]):
                j += 1
            emit("".join("-" if _is_dash(c) else c for c in _fold(text[i:j]) if not _unseen(c)),
                 i, j)
            i = j
    return "".join(out), spans


def _folded_secret(secret: "Optional[str]") -> "Optional[str]":
    """The configured keyword, folded (:func:`_fold_with_spans`) and without the whitespace, the
    gaps and the punctuation at its two ends: a sentence puts its own there. ``None`` when none is
    configured: absent, or :func:`only_punctuation`, as :func:`check_decision_keyword` reads it."""
    if not isinstance(secret, str) or only_punctuation(secret):
        return None
    return _fold_with_spans(secret)[0].strip("".join(_BOUNDARY_PUNCT) + _GAP + " ")


def _keyword_pattern(folded_secret: str) -> "re.Pattern[str]":
    """The folded keyword as a whole token of the folded text. A token boundary is "no LETTER
    beside it": a digit, an underscore or a mark is a boundary (``kw2`` and ``2kw`` carry ``kw``;
    ``kwx`` does not) — the excess stays on the safe side. A space of the keyword is a space or a
    gap; between two of its characters a gap is nothing."""
    punct = re.escape("".join(sorted(_BOUNDARY_PUNCT)))
    separator = f"(?: |{_GAP}[{punct}]*)"
    parts: "list[str]" = []
    after_character = False
    for ch in folded_secret:
        if ch in (" ", _GAP):
            parts.append(separator if ch == " " else separator + "?")
            after_character = False
            continue
        if after_character:
            parts.append(f"{_GAP}?")
        parts.append(re.escape(ch))
        after_character = True
    return re.compile(r"(?<![^\W\d_])" + "".join(parts) + r"(?![^\W\d_])")


def _own_punctuation(secret: str) -> "tuple[list[str], list[str]]":
    """The boundary punctuation the configured keyword itself carries before its first character
    (nearest first) and after its last one, folded."""
    def leading(chars: "Iterable[str]") -> "list[str]":
        out: "list[str]" = []
        for ch in chars:
            if _is_boundary_punct(ch):
                out.append(_fold(ch))
            elif not (ch.isspace() or _may_be_nothing(ch)):
                break
        return out
    return leading(secret)[::-1], leading(reversed(secret))[::-1]


def _with_own_punctuation(text: str, a: int, b: int, before: "Sequence[str]",
                          after: "Sequence[str]") -> "tuple[int, int]":
    """The span ``(a, b)`` of the keyword grown over the punctuation that is the keyword's OWN
    (:func:`_own_punctuation`), as far as the text has it on the same line: a sentence's own
    stays."""
    def skipped(ch: str) -> bool:
        return _may_be_nothing(ch) and ch not in _LINE_BREAKS
    n = len(text)
    for mark in after:
        k = b
        while k < n and skipped(text[k]):
            k += 1
        if k == n or not _is_boundary_punct(text[k]) or _fold(text[k]) != mark:
            break
        b = k + 1
        while b < n and _is_mark(text[b]):
            b += 1
    for mark in before:
        k = a - 1
        while k >= 0 and skipped(text[k]):
            k -= 1
        if k < 0 or not _is_boundary_punct(text[k]) or _fold(text[k]) != mark:
            break
        a = k
    return a, b


def _keyword_spans(text: Any, secret: "Optional[str]") -> "list[tuple[int, int]]":
    """The spans of ``text`` (original indices) where the keyword occurs as a whole token
    (:func:`_keyword_pattern`) of the FOLDED form (:func:`_fold_with_spans`), each with the
    punctuation that is the keyword's own; spans that touch merge."""
    folded_secret = _folded_secret(secret)
    if not isinstance(secret, str) or not folded_secret or not isinstance(text, str) or not text:
        return []
    before, after = _own_punctuation(secret)
    folded, spans = _fold_with_spans(text)
    out: "list[tuple[int, int]]" = []
    for m in _keyword_pattern(folded_secret).finditer(folded):
        a, b = _with_own_punctuation(text, spans[m.start()][0], spans[m.end() - 1][1],
                                     before, after)
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def carries_decision_keyword(text: Any, *, secret: "Optional[str]") -> bool:
    """Does ``text`` carry the keyword ``secret`` — ANY occurrence of it as a whole token in the
    folded form (:func:`_fold_with_spans`: what no screen shows dropped, accents and case folded,
    the punctuation at the keyword's ends not asked for; the keyword ``beacon`` is found in
    «Beacon», «ｂｅａｃｏｎ», «beácon», «beacon!» and «bea\u200bcon», not in «beacons»)? No keyword
    configured → False. Never raises; never returns, logs or stores either value."""
    try:
        return bool(_keyword_spans(text, secret))
    except Exception:                                    # noqa: BLE001 — never raises
        return False


#: How many times :func:`mask_decision_keyword` reads one text before it gives the text up.
MAX_MASK_PASSES = 8


def mask_decision_keyword(text: str, *, secret: "Optional[str]") -> str:
    """``text`` with EVERY whole-token occurrence of the keyword ``secret`` REMOVED, in whatever
    variant it was written (not replaced by a marker: a marker a model could read back would
    answer the guess). No keyword configured → ``text`` unchanged.

    Removing an occurrence brings together what stood on its two sides, so the text is read again
    until nothing is left to remove, at most :data:`MAX_MASK_PASSES` times. A text that still
    carries the keyword after that was built to, and the EMPTY string is returned: whatever this
    returns, :func:`carries_decision_keyword` of it is False."""
    if not isinstance(text, str):
        return text
    try:
        masked = text
        for _ in range(MAX_MASK_PASSES):
            spans = _keyword_spans(masked, secret)
            if not spans:
                return masked
            pieces, cur = [], 0
            for a, b in spans:
                pieces.append(masked[cur:a])
                cur = b
            pieces.append(masked[cur:])
            masked = "".join(pieces)
        return "" if _keyword_spans(masked, secret) else masked
    except Exception:                                    # noqa: BLE001 — never raises
        return text


__all__ = [
    "KEYWORD_REASONS", "KeywordCheck", "MAX_MASK_PASSES", "MIN_DISTINCT_CHARS",
    "MIN_ENTROPY_BITS", "MIN_KEYWORD_CHARS", "MISMATCH", "MISSING", "NOT_CONFIGURED", "OK",
    "STRENGTH_CLASSES", "STRONG", "WEAK_DIGITS", "WEAK_ENTROPY", "WEAK_PUNCTUATION", "WEAK_SHORT",
    "WEAK_WORD", "carries_decision_keyword", "check_decision_keyword", "keyword_strength",
    "low_entropy", "mask_decision_keyword", "only_punctuation", "requires_keyword",
]
