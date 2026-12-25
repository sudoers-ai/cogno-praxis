"""Finding a league token in a raw chat message, and reading a single-letter answer. Pure.

Before any model runs, the host scans the untouched text of a group message for a league token
and, separately, for a multiple-choice answer. Both are deterministic and read-only.

* :func:`find_tokens` returns the opening (``OS-``), delivery (``LIGA2-``), credit
  (``CREDITO-``) and certificate (``CERT-``) codes a message carries, each in canonical form and with whether its CRC closes.
* :func:`has_entry_certificate`, :func:`find_course_tokens` and :func:`token_wakes` sort those
  codes: a membership entry, course work, or a message an assistant in a group should answer.
* :func:`parse_choice` reads an ``A``/``B``/``C``/``D`` answer, and nothing looser.

Nothing here needs the discipline or the step catalogue: a token's own bits say how long it is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from cogno_praxis.league.keys import (
    _ALPHABET,
    _CERT_CHARS,
    _CERT_HERO_CHARS,
    _CERT_V2_MAX_TITLE,
    _CERT_V2_TITLE_BITS,
    _CERT_VERSION,
    _CERT_VERSION_V2,
    _CREDIT_FIELDS,
    _INDEX,
    _LOOKALIKES,
    _OPENING_FIELDS,
    _UNICODE_FOLD,
    LeagueKeyError,
    _BitReader,
    _crc16,
    _decode_fixed,
    _read_liga2_body,
    read_certificate,
)

__all__ = [
    "Token",
    "find_course_tokens",
    "find_tokens",
    "has_entry_certificate",
    "parse_choice",
    "token_wakes",
]

# The first base32 character of any code holds the 4-bit version (1) and one bit more, so a
# genuine body starts with "2" or "3"; this alone turns almost every stray prefix in prose away.
_VERSION1_HEAD = frozenset("23")
# A fixed-width code is exactly this many base32 characters; a delivery token is variable,
# bounded above by its largest shape and below by its fixed 82-bit header (17 characters).
_OS_CHARS = -(-(sum(w for _, w in _OPENING_FIELDS) + 16) // 5)
_CREDIT_CHARS = -(-(sum(w for _, w in _CREDIT_FIELDS) + 16) // 5)
_LIGA2_MAX_CHARS = 170
_LIGA2_MIN_CHARS = 17
# Reading is STRICT first — a space or tab ends the body, only line breaks (and, for a delivery,
# the grouping hyphen) are skipped — then, if the CRC fails, LOOSE, which also rejoins across
# spaces and tabs and is accepted only when the CRC then closes.
_STRICT_FIXED = frozenset("\r\n")
_STRICT_LIGA = frozenset("\r\n-")
_LOOSE = frozenset(" \t\r\n\v\f-")

# A prefix anywhere; the word-edge rule (no letter or digit immediately before, unless it sits
# right after another token) is applied in code, which also lets a second glued token through.
_PREFIX_RE = re.compile(r"(OS|LIGA2|CREDITO|CERT)-", re.IGNORECASE)
_KIND = {"OS": "opening", "LIGA2": "delivery", "CREDITO": "credit", "CERT": "certificate"}
# A certificate starts with the hero, so its 3-bit version is in the first character AFTER it —
# together with the top two bits of the 20-bit field that follows. The set is derived from the
# reader's own version and title constants, so it tracks them. Version 1's field is a free
# discipline token, so any of its top two bits occur: "4567". Version 2 leads that field with the
# title, and a valid title (<= the ceiling, which is <= 7) never reaches those top two bits, so a
# version-2 certificate this reader accepts begins with "8" alone. The "9", "A", "B" a title past
# the ceiling would land on are left out: such a token is refused anyway, and keeping them only
# widened the false positives in prose and links.
_CERT_VERSION_HEAD = frozenset(
    {_ALPHABET[(_CERT_VERSION << 2) | top2] for top2 in range(4)}
    | {
        _ALPHABET[(_CERT_VERSION_V2 << 2) | (title >> (_CERT_V2_TITLE_BITS - 2))]
        for title in range(_CERT_V2_MAX_TITLE + 1)
    }
)
_FIXED = {"opening": (_OPENING_FIELDS, _OS_CHARS), "credit": (_CREDIT_FIELDS, _CREDIT_CHARS)}
# A ceiling on how much text is scanned; the scan is already linear, this only caps a pathological input.
_MAX_INPUT = 65_536


@dataclass(frozen=True)
class Token:
    """A token found in a message.

    ``kind`` is ``"opening"``, ``"delivery"``, ``"credit"`` or ``"certificate"``. ``text`` is the canonical form —
    the prefix plus the uppercase base32 body, with the ``I``/``L``/``O`` look-alikes folded to
    ``1``/``1``/``0`` and every separator removed — ready to hand to the reader. ``crc_ok`` is
    whether the CRC closes AND the padding is clean; ``False`` marks a plausible but broken code
    (a letter dropped or changed, or a token cut short), which the host answers as "came
    incomplete". A ``crc_ok`` token is always accepted by the reader of its kind, or refused only
    by a business rule (version, discipline), never by its form."""

    kind: str
    text: str
    crc_ok: bool


def _collect(text: str, start: int, cap: int, skip: frozenset) -> "tuple[list[str], list[int]]":
    """Gather up to ``cap`` base32 body characters from ``start``, folding look-alikes and
    skipping the given separators, stopping at the first other character. Returns the characters
    and, for each, the text index just past it (so a token's end — and a token glued right after
    it — is known)."""
    chars: list[str] = []
    ends: list[int] = []
    i, n = start, len(text)
    while i < n and len(chars) < cap:
        ch = text[i]
        if ch in skip:
            i += 1
            continue
        folded = ch.upper().translate(_LOOKALIKES)
        if folded in _INDEX:
            chars.append(folded)
            i += 1
            ends.append(i)
        else:
            break
    return chars, ends


def _read_fixed(prefix: str, kind: str, text: str, start: int,
                skip: frozenset) -> "tuple[Token | None, int]":
    fields, need = _FIXED[kind]
    chars, ends = _collect(text, start, need, skip)
    if len(chars) < need or chars[0] not in _VERSION1_HEAD:
        return None, start
    canonical = prefix + "-" + "".join(chars)
    try:
        _decode_fixed(prefix, fields, canonical)
        crc_ok = True
    except LeagueKeyError:
        crc_ok = False
    return Token(kind, canonical, crc_ok), ends[need - 1]


def _read_delivery(text: str, start: int, skip: frozenset) -> "tuple[Token | None, int]":
    chars, ends = _collect(text, start, _LIGA2_MAX_CHARS, skip)
    if len(chars) < _LIGA2_MIN_CHARS or chars[0] not in _VERSION1_HEAD:
        return None, start
    value = 0
    for ch in chars:
        value = (value << 5) | _INDEX[ch]
    width = len(chars) * 5
    reader = _BitReader(value, width)
    try:
        fields = _read_liga2_body(reader)
        crc_stored = reader.read(16)
    except LeagueKeyError:
        # The header is present and the version is plausible, but the structure is cut or broken:
        # report it defective rather than swallow it, so the host can say the code came incomplete.
        return Token("delivery", "LIGA2-" + "".join(chars), False), ends[-1]
    payload_bits = fields.payload_bits
    token_chars = -(-(payload_bits + 16) // 5)
    pad = token_chars * 5 - payload_bits - 16
    tail = value >> ((len(chars) - token_chars) * 5)
    crc_ok = (_crc16("LIGA2", value >> (width - payload_bits), payload_bits) == crc_stored
              and not (tail & ((1 << pad) - 1)))
    return Token("delivery", "LIGA2-" + "".join(chars[:token_chars]), crc_ok), ends[token_chars - 1]


def _read_certificate(text: str, start: int, skip: frozenset) -> "tuple[Token | None, int]":
    chars, ends = _collect(text, start, _CERT_CHARS, skip)
    if len(chars) < _CERT_CHARS or chars[_CERT_HERO_CHARS] not in _CERT_VERSION_HEAD:
        return None, start
    canonical = "CERT-" + "".join(chars)
    try:
        read_certificate(canonical)
        crc_ok = True
    except LeagueKeyError:
        crc_ok = False
    return Token("certificate", canonical, crc_ok), ends[-1]


def _read(kind: str, prefix: str, text: str, start: int, loose: bool) -> "tuple[Token | None, int]":
    if kind == "certificate":
        return _read_certificate(text, start, _LOOSE if loose else _STRICT_LIGA)
    if kind == "delivery":
        return _read_delivery(text, start, _LOOSE if loose else _STRICT_LIGA)
    return _read_fixed(prefix, kind, text, start, _LOOSE if loose else _STRICT_FIXED)


def find_tokens(text: str) -> tuple[Token, ...]:
    """The league tokens in a raw message, in order, each once.

    A prefix starts a token only at a word edge — no letter or digit immediately before it —
    unless it sits right after another token (so two glued tokens are both found). A body broken
    across lines or spaces is rejoined; a word glued onto the end is trimmed, because the token's
    length is fixed (``OS-``/``CREDITO-``/``CERT-``) or self-describing (``LIGA2-``). A prefix is reported
    only when the body is PLAUSIBLE: it begins with a version-1 head (``2`` or ``3``) and carries
    enough base32 to fill the code — ``OS-`` and ``CREDITO-`` their fixed length, ``LIGA2-`` at
    least its 82-bit header. Ordinary prose after ``os-`` fails this (a wrong first character, or
    a ``u``, accent or punctuation ends the body first), so a common sentence never counts. A
    plausible body whose CRC does not close is returned with ``crc_ok=False``. The text is read
    strictly first (a space ends the body) and only re-read across spaces when that makes the CRC
    close. A repeated token is returned once; input is scanned linearly under a size ceiling."""
    if not isinstance(text, str):
        return ()
    scan = text[:_MAX_INPUT].translate(_UNICODE_FOLD)
    out: list[Token] = []
    seen: set[str] = set()
    prev_end = -1
    for match in _PREFIX_RE.finditer(scan):
        start = match.start()
        if start < prev_end:
            continue  # inside a token already taken
        if start != 0 and start != prev_end and scan[start - 1].isalnum():
            continue  # glued to a word, not to another token
        prefix = match.group(1).upper()
        kind = _KIND[prefix]
        token, end = _read(kind, prefix, scan, match.end(), loose=False)
        if token is None or not token.crc_ok:
            alt, alt_end = _read(kind, prefix, scan, match.end(), loose=True)
            if alt is not None and alt.crc_ok:
                token, end = alt, alt_end
        if token is None:
            continue
        if token.text not in seen:
            seen.add(token.text)
            out.append(token)
        prev_end = end
    return tuple(out)


def has_entry_certificate(text: object) -> bool:
    """Whether the raw text carries a sound version-2 ``CERT-`` certificate: the title certificate
    a newcomer enters the league with. A mistyped one, or one of any other version, is not."""
    if not isinstance(text, str):
        return False
    return any(token.kind == "certificate" and token.crc_ok
               and read_certificate(token.text).version == _CERT_VERSION_V2
               for token in find_tokens(text))


def _belongs_to_a_course(token: Token) -> bool:
    if token.kind != "certificate":
        return True
    try:
        return read_certificate(token.text).version == _CERT_VERSION
    except LeagueKeyError:
        return True  # mistyped: kept, so the caller can answer that it came incomplete


def find_course_tokens(text: object) -> tuple[Token, ...]:
    """The tokens of :func:`find_tokens` that belong to course work: all of them except a sound
    certificate that is not of version 1, because a title certificate opens the league entry
    (:func:`has_entry_certificate`). A mistyped certificate stays in, with ``crc_ok=False``."""
    if not isinstance(text, str):
        return ()
    return tuple(token for token in find_tokens(text) if _belongs_to_a_course(token))


def token_wakes(text: object, *, is_guest: bool) -> bool:
    """Whether the raw text of a group message holds a token an assistant should answer without
    being addressed.

    A delivery, a credit or a course certificate always does, a mistyped one included. An opening
    (``OS-``) does only when a guest (a student) wrote it: the team publishes opening codes for a
    class to use, and that message asks for no answer. A title certificate never does, because it
    is the league entry (:func:`has_entry_certificate`), which the caller handles apart."""
    return any(token.kind != "opening" or is_guest for token in find_course_tokens(text))


# A reply is a single letter A–D, alone or with a light lead-in — «letra B», «(B)», «B.», «é a
# B», and with a leading WhatsApp «@number». Whitespace is collapsed first; two letters, a word
# or a sentence are not an answer.
_CHOICE_RE = re.compile(
    r"(?:@\d+ ?)?(?:(?:letra|alternativa|[ée] a) ?)?[(\[]? ?([abcd]) ?[)\].:]?",
    re.IGNORECASE,
)
_CHOICE_MAX = 64


def parse_choice(text: str) -> "str | None":
    """Read a single-letter answer, returning ``"A"``–``"D"`` or ``None``.

    Accepts ``B``, ``b``, ``B)``, ``(B)``, ``B.``, ``letra B``, ``alternativa B``, ``é a B``,
    each optionally behind a ``@number``. Refuses two letters, a word or a whole sentence. Runs
    in linear time: whitespace is normalised and anything over a short cap is refused."""
    if not isinstance(text, str) or len(text) > _CHOICE_MAX:
        return None
    match = _CHOICE_RE.fullmatch(" ".join(text.split()))
    return match.group(1).upper() if match else None
