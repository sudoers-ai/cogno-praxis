"""Reading a student's delivery token and minting a level-opening code — pure, no infra.

The learning app runs on the student's own machine, and the Cogno hands out codes; three kinds
of short token travel through the chat:

* a **level-opening code** (``OS-…``) the Cogno hands out so a level unlocks,
* a **credit code** (``CREDITO-…``) the Cogno hands out to credit coins, and
* a **delivery token** (``LIGA2-…``) the student pastes back when the work is done.

All three are short, self-describing base32 (Crockford) bit-packs with a CRC-16 trailer; the
wire formats are PUBLIC (the app is open source), so a token can be forged and MUST be treated
as text from a stranger. This module READS without trusting: every refusal carries a
:class:`Reason` from a closed list, and no input ever raises a bare exception.

The delivery token carries no name or e-mail — only the one-way *hero* token of the student's
e-mail — so ownership is checked by comparing hero tokens against a contact's e-mail list
(:func:`check_owner`). What the token records is WHAT was done and WHEN (by the student's own
clock, so an untrusted value); turning that into a grade is :mod:`cogno_praxis.league.grade`.
This library neither stores anything nor keeps a coin balance: it only reads, and mints the
codes the host asks it to.

Nothing here touches a database, a network, a model or a registered tool. The uniqueness of a
code's number is the caller's problem (the host keeps a table of what it emitted); this module
only packs the number it is given.
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable

__all__ = [
    "Reason",
    "LeagueKeyError",
    "LEVELS",
    "LEVEL_BY_LETTER",
    "CALL_IDS",
    "EPOCH",
    "normalize_email",
    "email_token",
    "discipline_token",
    "steps_checksum",
    "make_opening_code",
    "read_opening_code",
    "OpeningCode",
    "make_credit_code",
    "read_credit_code",
    "make_league_credit_code",
    "CreditCode",
    "CreditKind",
    "TITLE_DECISION_BASE",
    "make_title_code",
    "title_of_code",
    "is_reserved_decision",
    "StatementState",
    "StatementCode",
    "make_statement_code",
    "read_statement_code",
    "read_delivery",
    "DeliveryKey",
    "StepRecord",
    "CallRecord",
    "OpeningRef",
    "OwnerMatch",
    "check_owner",
]


# --------------------------------------------------------------------- vocabulary
class Reason(enum.Enum):
    """The closed list of refusal reasons. The ``value`` is a short, stable code safe to log; it
    never carries a student's e-mail."""

    # opening code (``OS-``)
    NOT_A_CODE = "not_a_code"
    CORRUPT = "corrupt"
    # delivery token (``LIGA2-``)
    BAD_PREFIX = "bad_prefix"
    BAD_CHAR = "bad_char"
    BAD_SIZE = "bad_size"
    BAD_CRC = "bad_crc"
    UNKNOWN_DISCIPLINE = "unknown_discipline"
    STEP_CHECKSUM = "step_checksum"
    BAD_CALL_STATE = "bad_call_state"
    NONZERO_PADDING = "nonzero_padding"
    ZERO_HERO = "zero_hero"
    # shared
    UNKNOWN_VERSION = "unknown_version"


class LeagueKeyError(Exception):
    """A refusal with a machine-readable :class:`Reason`. ``str(error)`` is the reason code
    only — never the offending text, which a forged token could craft."""

    def __init__(self, reason: "Reason"):
        super().__init__(reason.value)
        self.reason = reason


# The level order is a WIRE contract: a 2-bit index (opening code) or the fixed order below
# (delivery token). The names are this library's own English identifiers.
LEVELS = ("beginner", "junior", "mid", "senior")
LEVEL_BY_LETTER = {"i": "beginner", "j": "junior", "p": "mid", "s": "senior"}
_LEVEL_LETTERS = tuple(LEVEL_BY_LETTER)  # field order for the per-level opening references
CALL_IDS = ("j1", "j2", "j3", "p1", "p2", "p3", "s1", "s2", "s3")
EPOCH = dt.date(2026, 1, 1)

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U
_INDEX = {ch: i for i, ch in enumerate(_ALPHABET)}
_LOOKALIKES = str.maketrans("OIL", "011")  # a reader's eye confuses these with 0/1/1

# A single Unicode normalisation every reader (and the token scanner) applies first, so a token
# survives a copy-paste that smuggles in invisible marks or typographic dashes/spaces: the
# zero-width and soft-hyphen code points are deleted, the typographic dashes become "-", and the
# no-break spaces become a plain space.
_UNICODE_FOLD: dict = {cp: None for cp in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD)}
_UNICODE_FOLD.update({cp: "-" for cp in range(0x2010, 0x2016)})  # U+2010..U+2015 dashes
_UNICODE_FOLD.update({0x2212: "-", 0xFF0D: "-"})                 # minus sign, fullwidth hyphen
_UNICODE_FOLD.update({0x00A0: " ", 0x2007: " ", 0x202F: " "})    # no-break / figure / narrow

# A token is short (a few dozen characters). The bound is generous headroom so a pasted blob
# cannot force unbounded work before validation.
_MAX_TOKEN_CHARS = 4_096
_LIGA2_VERSION = 1
_OS_VERSION = 1
_CREDIT_VERSION = 1

# Fixed-width field layout of the opening code, in bits, in order. The CRC-16 trailer follows.
_OPENING_FIELDS = (
    ("version", 4),
    ("email_token", 30),
    ("discipline_token", 20),
    ("level", 2),
    ("opened", 15),
    ("due", 15),
    ("hours", 10),
    ("minutes", 10),
    ("hint_pct", 7),
    ("number", 24),
)
# A class-wide opening code carries no student: its e-mail field is zero.
_CLASS_EMAIL_TOKEN = 0

# Fixed-width field layout of the credit code, in bits, in order. The CRC-16 trailer follows.
_CREDIT_FIELDS = (
    ("version", 4),
    ("email_token", 30),
    ("discipline_token", 20),
    ("level", 2),
    ("kind", 2),
    ("value", 14),
    ("number", 24),
)
# Fixed-width field layout of the badge code, in bits, in order. The CRC-16 trailer follows.
_BADGE_FIELDS = (
    ("version", 4),
    ("email_token", 30),
    ("discipline_token", 20),
    ("level", 2),
    ("kind", 2),
    ("value", 14),
    ("number", 24),
    ("phrase", 16),
)
_BADGE_VERSION = 1
_BADGE_NO_DISCIPLINE = 0  # a badge that belongs to no single discipline

# The hero code is an ordinary ``BRASAO-`` of kind DECISION, with no discipline, whose ``value``
# is this one reserved number — the last of the 14-bit field. It changes NO wire format: it is
# just a value the app agrees never to use for a real decision badge, so a reader can tell "this
# member became a Hero" apart from a decision someone made about them. :func:`make_hero_code`
# mints it and :func:`is_hero_code` recognises it.
HERO_DECISION_VALUE = (1 << 14) - 1  # 16383, the top of the 14-bit value field

# The reserved DECISION band. A ``BRASAO-`` of kind DECISION with no discipline whose ``value`` is
# at or above this base is NEVER an ordinary decision badge: 16376 is the reserved title 0 (never
# emitted), 16377..16382 are the six league titles, and 16383 is the hero mark
# (:data:`HERO_DECISION_VALUE`). The whole band 16376..16383 is reserved and never counts as a
# badge, a border, a count or a requirement (:func:`is_reserved_decision`). It changes NO wire
# format — these are values the app agrees never to use for a real decision badge, exactly as the
# hero mark already does. :func:`make_title_code` mints a title and :func:`title_of_code` reads one.
TITLE_DECISION_BASE = (1 << 14) - 8  # 16376, eight below the top of the 14-bit value field
_MAX_TITLE = 6  # titles run 1..6; title 0 (the entry rank) is reserved and never minted

# The certificate token: the hero in clear base32 (6 characters), then a 3-bit version, a 20-bit
# field, a 14-bit day, the CRC-16 over all of them, and two zero bits that complete the last
# character. In versions 1, 3 and 4 the 20-bit field is the discipline token — they differ only
# in what the certificate attests: version 1 a finished discipline, version 3 a machine, version
# 4 a student's exercise file. In version 2 the field is a title (5 bits, 0..6), an age band
# (3 bits, 0..7), and 12 reserved bits that MUST be zero; a non-zero reserved span or a title
# above the ceiling is rejected like an unknown version. Versions 5..7 are an unknown version.
# All versions share the same layout and the same CRC arithmetic.
_CERT_HERO_CHARS = 6
_CERT_CHARS = 17
_CERT_VERSION = 1
_CERT_VERSION_V2 = 2
_CERT_VERSION_V3 = 3
_CERT_VERSION_V4 = 4
# The versions whose 20-bit field is the discipline token (:func:`discipline_token`).
_CERT_DISCIPLINE_VERSIONS = (_CERT_VERSION, _CERT_VERSION_V3, _CERT_VERSION_V4)
_CERT_REST_BITS = 3 + 20 + 14
_CERT_V2_TITLE_BITS = 5
_CERT_V2_AGE_BITS = 3
_CERT_V2_RESERVED_BITS = 12
_CERT_V2_MAX_TITLE = 6

# The one place the credit value's width lives (the format may raise this ceiling later).
_CREDIT_MAX_VALUE = (1 << 14) - 1  # 16383
_CREDIT_RESERVED_KIND = 3  # kind 3 is reserved and never minted or accepted


# --------------------------------------------------------------------- identity
def normalize_email(email: Any) -> str:
    """Normalize an e-mail the way the app does: trim and lowercase. ``None`` becomes ``""``."""
    return str(email or "").strip().lower()


def email_token(email: Any) -> int:
    """The 30-bit *hero* token that stands in for an e-mail. A one-way digest: the raw address
    is never carried in a token."""
    digest = hashlib.sha256(("liga1:email:" + normalize_email(email)).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") >> 2


def discipline_token(discipline_id: str) -> int:
    """The 20-bit token for a discipline id, as packed in a code or token."""
    digest = hashlib.sha256(("liga1:disciplina:" + str(discipline_id)).encode("utf-8")).digest()
    return int.from_bytes(digest[:3], "big") >> 4


def steps_checksum(step_ids: "tuple[str, ...] | list[str]") -> int:
    """The 8-bit conference byte over an ordered list of step ids — the first byte of
    ``sha256('liga2:etapas:' + ids joined by comma)``. A forged token that claims a different
    step set does not match it."""
    joined = ",".join(step_ids)
    return hashlib.sha256(("liga2:etapas:" + joined).encode("utf-8")).digest()[0]


# --------------------------------------------------------------------- base32 + crc
def _b32_encode(value: int, bits: int) -> str:
    pad = (-bits) % 5
    value <<= pad
    count = (bits + pad) // 5
    return "".join(_ALPHABET[(value >> (5 * (count - 1 - i))) & 31] for i in range(count))


def _b32_decode(text: str, bits: int) -> int:
    pad = (-bits) % 5
    if len(text) != (bits + pad) // 5:
        raise ValueError("length")
    value = 0
    for ch in text:
        try:
            value = value * 32 + _INDEX[ch]
        except KeyError as exc:
            raise ValueError("alphabet") from exc
    if value & ((1 << pad) - 1):
        raise ValueError("padding")
    return value >> pad


def _crc16(kind: str, n: int, bits: int) -> int:
    import zlib  # local: used only to checksum, never to (de)compress

    return zlib.crc32(kind.encode("ascii") + n.to_bytes((bits + 7) // 8, "big")) & 0xFFFF


def _day(day_number: int) -> dt.date:
    return EPOCH + dt.timedelta(days=day_number)


def _encode_fixed(kind: str, fields: tuple, values: dict) -> str:
    """Pack a fixed-width field layout into ``KIND-<base32>`` with a CRC-16 trailer, exactly as
    the app packs ``OS`` and ``CREDITO``. Raises :class:`ValueError` if a value does not fit."""
    n = 0
    bits = 0
    for name, width in fields:
        v = values[name]
        if not 0 <= v < (1 << width):
            raise ValueError(f"{name} out of range for {width} bits: {v!r}")
        n = (n << width) | v
        bits += width
    return kind + "-" + _b32_encode((n << 16) | _crc16(kind, n, bits), bits + 16)


def _decode_fixed(kind: str, fields: tuple, text: str) -> dict:
    """Decode a ``KIND-`` fixed-width code, verifying the checksum. Tolerates lowercase,
    hyphens/spaces and the O/I/L look-alikes. Raises :class:`LeagueKeyError`."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    cleaned = re.sub(r"[\s\-_.]", "", text.translate(_UNICODE_FOLD)).upper()
    if not cleaned.startswith(kind):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    body = cleaned[len(kind):].translate(_LOOKALIKES)
    bits = sum(width for _, width in fields)
    try:
        total = _b32_decode(body, bits + 16)
    except ValueError as exc:
        raise LeagueKeyError(Reason.CORRUPT) from exc
    n, crc = total >> 16, total & 0xFFFF
    if _crc16(kind, n, bits) != crc:
        raise LeagueKeyError(Reason.CORRUPT)
    out: dict[str, int] = {}
    rest = bits
    for name, width in fields:
        rest -= width
        out[name] = (n >> rest) & ((1 << width) - 1)
    return out


# --------------------------------------------------------------------- opening code
@dataclass(frozen=True)
class OpeningCode:
    """A decoded ``OS-`` level-opening code. Carries the e-mail only as its one-way token; a
    class-wide code carries none (``email_token == 0`` and ``for_class`` is true)."""

    version: int
    email_token: int
    discipline_token: int
    level: str
    opened_on: dt.date
    due_on: dt.date
    hours: int
    minutes: int
    hint_pct: int
    number: int

    @property
    def for_class(self) -> bool:
        """Whether this code opens a level for a whole class, not one student."""
        return self.email_token == _CLASS_EMAIL_TOKEN


def make_opening_code(
    *,
    email: Any,
    discipline_id: str,
    level: str,
    opened_on: dt.date,
    due_on: dt.date,
    hours: int,
    minutes: int,
    hint_pct: int,
    number: int,
    hero: int | None = None,
) -> str:
    """Mint an ``OS-`` code, byte-for-byte as the app reads it.

    ``email=None`` mints a CLASS-wide code: its e-mail field is zero and it opens the level for
    a whole class. A blank or whitespace-only e-mail is NOT a class code — it is a mistake, and
    is refused, so a slip cannot silently become one. A real e-mail whose token is zero (1 in
    2**30) is refused too, so it can be reissued rather than read as class-wide.

    ``hero`` mints the code for ONE student from the hero code a delivery token carries
    (``1..2**30-1``), when the e-mail is not known; it goes with ``email=None``, and giving both
    is refused. The app takes it only where that student is registered.

    ``number`` is supplied by the caller; its uniqueness is a database's job, later. Raises
    :class:`ValueError` if a value does not fit its field (a programming error on the minting
    side, not stranger input)."""
    if level not in LEVELS:
        raise ValueError(f"unknown level: {level!r}")
    if hero is not None:
        if email is not None:
            raise ValueError("pass email or hero, not both")
        if type(hero) is not int or not 1 <= hero <= (1 << 30) - 1:
            raise ValueError("hero must be an int in 1..2**30-1")
        token = hero
    elif email is None:
        token = _CLASS_EMAIL_TOKEN
    elif not normalize_email(email):
        raise ValueError("e-mail is empty — pass email=None for a class-wide code, never a blank")
    else:
        token = email_token(email)
        if token == _CLASS_EMAIL_TOKEN:
            raise ValueError("this e-mail hashes to the class token; reissue the code")
    return _encode_fixed("OS", _OPENING_FIELDS, {
        "version": _OS_VERSION,
        "email_token": token,
        "discipline_token": discipline_token(discipline_id),
        "level": LEVELS.index(level),
        "opened": (opened_on - EPOCH).days,
        "due": (due_on - EPOCH).days,
        "hours": int(hours),
        "minutes": int(minutes),
        "hint_pct": int(hint_pct),
        "number": int(number),
    })


def read_opening_code(text: str) -> OpeningCode:
    """Decode an ``OS-`` code the student pasted, verifying the checksum and the version.

    Raises :class:`LeagueKeyError` with a :class:`Reason` on anything that is not a valid,
    current ``OS`` code."""
    fields = _decode_fixed("OS", _OPENING_FIELDS, text)
    if fields["version"] != _OS_VERSION:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    return OpeningCode(
        version=fields["version"],
        email_token=fields["email_token"],
        discipline_token=fields["discipline_token"],
        level=LEVELS[fields["level"]],
        opened_on=_day(fields["opened"]),
        due_on=_day(fields["due"]),
        hours=fields["hours"],
        minutes=fields["minutes"],
        hint_pct=fields["hint_pct"],
        number=fields["number"],
    )


# --------------------------------------------------------------------- credit code
class CreditKind(enum.Enum):
    """What a credit rewards. ``kind`` 3 is reserved and never minted or accepted."""

    WORK = 0  # value is the student's ACCUMULATED work total for the level
    QUESTION = 1  # value is this event's own coins, summed by the app
    EXTRA = 2  # value is this event's own coins, summed by the app


@dataclass(frozen=True)
class CreditCode:
    """A decoded ``CREDITO-`` code: a credit of ``value`` coins for a student at a level. Carries
    the student only as the one-way ``email_token`` (never zero — a credit is always a
    student's)."""

    version: int
    email_token: int
    discipline_token: int
    level: str
    kind: CreditKind
    value: int
    number: int


def make_credit_code(*, hero: int, discipline_id: str, level: str, kind: CreditKind,
                     value: int, number: int) -> str:
    """Mint a ``CREDITO-`` code.

    ``hero`` is the student's hero code (``1..2**30-1``), read from a delivery token — a contact
    without an e-mail still has one. Zero, a negative, a bool, or a value above 30 bits is
    refused; whoever holds only the e-mail has :func:`email_token`. ``kind`` must be
    WORK/QUESTION/EXTRA (the reserved kind is refused). ``value`` must be 1..16383 (the 14-bit
    field). ``number`` is the caller's."""
    if level not in LEVELS:
        raise ValueError(f"unknown level: {level!r}")
    if not isinstance(kind, CreditKind) or kind.value == _CREDIT_RESERVED_KIND:
        raise ValueError("kind must be WORK, QUESTION or EXTRA")
    if isinstance(hero, bool) or not isinstance(hero, int):
        raise ValueError("hero must be an int")
    if not 1 <= hero <= (1 << 30) - 1:
        raise ValueError("hero must be 1..2**30-1")
    if not 1 <= int(value) <= _CREDIT_MAX_VALUE:
        raise ValueError(f"value must be 1..{_CREDIT_MAX_VALUE}")
    return _encode_fixed("CREDITO", _CREDIT_FIELDS, {
        "version": _CREDIT_VERSION,
        "email_token": hero,
        "discipline_token": discipline_token(discipline_id),
        "level": LEVELS.index(level),
        "kind": kind.value,
        "value": int(value),
        "number": int(number),
    })


def read_credit_code(text: str) -> CreditCode:
    """Decode a ``CREDITO-`` code, verifying the checksum and the version. A zero hero, the
    reserved kind, or a value outside 1..16383 is refused — none is a valid credit. Raises
    :class:`LeagueKeyError`."""
    fields = _decode_fixed("CREDITO", _CREDIT_FIELDS, text)
    if fields["version"] != _CREDIT_VERSION:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    if fields["email_token"] == _CLASS_EMAIL_TOKEN:
        raise LeagueKeyError(Reason.CORRUPT)
    if fields["kind"] == _CREDIT_RESERVED_KIND:
        raise LeagueKeyError(Reason.CORRUPT)
    if not 1 <= fields["value"] <= _CREDIT_MAX_VALUE:
        raise LeagueKeyError(Reason.CORRUPT)
    return CreditCode(
        version=fields["version"],
        email_token=fields["email_token"],
        discipline_token=fields["discipline_token"],
        level=LEVELS[fields["level"]],
        kind=CreditKind(fields["kind"]),
        value=fields["value"],
        number=fields["number"],
    )


# A league credit belongs to no single discipline — its discipline field is zero, the same value
# a badge of no discipline carries. It is an ordinary ``CREDITO-`` of kind EXTRA; the app reads a
# discipline-zero EXTRA credit as a league reward. The level field is unused, so it is pinned to
# the first level — no wire format changes.
_LEAGUE_CREDIT_DISCIPLINE = 0


def make_league_credit_code(*, hero: int, value: int, number: int) -> str:
    """Mint a league credit — a reward that belongs to no single discipline.

    It is an ordinary ``CREDITO-`` code of kind :attr:`CreditKind.EXTRA` with a discipline field
    of zero; :func:`read_credit_code` reads it back with ``discipline_token == 0`` and
    ``kind is CreditKind.EXTRA``. ``hero`` is the student's hero code (``1..2**30-1``; a bool, a
    zero, a negative or a value above 30 bits is refused); ``value`` must be 1..16383 (the 14-bit
    field). ``number`` is the caller's, its uniqueness a database's job. It changes NO wire
    format — the bytes are those of a discipline-zero EXTRA credit the app already understands."""
    if isinstance(hero, bool) or not isinstance(hero, int):
        raise ValueError("hero must be an int")
    if not 1 <= hero <= (1 << 30) - 1:
        raise ValueError("hero must be 1..2**30-1")
    if not 1 <= int(value) <= _CREDIT_MAX_VALUE:
        raise ValueError(f"value must be 1..{_CREDIT_MAX_VALUE}")
    return _encode_fixed("CREDITO", _CREDIT_FIELDS, {
        "version": _CREDIT_VERSION,
        "email_token": hero,
        "discipline_token": _LEAGUE_CREDIT_DISCIPLINE,
        "level": 0,
        "kind": CreditKind.EXTRA.value,
        "value": int(value),
        "number": int(number),
    })


# --------------------------------------------------------------------- badge code
class BadgeKind(enum.IntEnum):
    """What a ``BRASAO-`` code grants. The number is a wire contract."""

    RESILIENCE = 0  # resilience points; ``value`` is how many
    RULE = 1        # one badge of the app's fixed list; ``value`` is its number
    DECISION = 2    # a badge people decide on; ``value`` is the reason, EXCEPT the one reserved
                    # number :data:`HERO_DECISION_VALUE`, which marks a hero code (not a decision)
    BORDER = 3      # the border of the crest


@dataclass(frozen=True)
class BadgeCode:
    """A decoded ``BRASAO-`` code. ``discipline_token`` is 0 for a badge of no single discipline;
    ``phrase`` is the checksum of the sentence that may follow the code, 0 for none."""

    version: int
    email_token: int
    discipline_token: int
    level: str
    kind: BadgeKind
    value: int
    number: int
    phrase: int


def badge_phrase_checksum(phrase: str) -> int:
    """The 16-bit checksum of the sentence a badge carries between « »: NFC, trimmed, with every
    run of whitespace made one space. 0 means "no sentence", so a sentence never yields it."""
    import unicodedata
    import zlib

    text = " ".join(unicodedata.normalize("NFC", str(phrase or "")).split())
    if not text:
        return 0
    return (zlib.crc32(b"brasao:frase:" + text.encode("utf-8")) & 0xFFFF) or 1


def make_badge_code(*, hero: int, kind: BadgeKind, value: int, number: int,
                    discipline_id: "str | None" = None, level: str = LEVELS[0],
                    phrase: str = "") -> str:
    """Mint a ``BRASAO-`` code for one student. ``discipline_id`` stays ``None`` for a badge of no
    single discipline. Raises :class:`ValueError` on a zero hero or a field that does not fit.

    ``kind=BadgeKind.DECISION`` with ``value=``:data:`HERO_DECISION_VALUE` and no discipline is
    reserved for the HERO code — this call still mints it (it is the very same code
    :func:`make_hero_code` produces), but a caller that counts decision badges must leave it out
    (:func:`is_hero_code`)."""
    if hero == _CLASS_EMAIL_TOKEN:
        raise ValueError("a badge always belongs to a student")
    return _encode_fixed("BRASAO", _BADGE_FIELDS, {
        "version": _BADGE_VERSION,
        "email_token": hero,
        "discipline_token": (_BADGE_NO_DISCIPLINE if discipline_id is None
                             else discipline_token(discipline_id)),
        "level": LEVELS.index(level),
        "kind": int(BadgeKind(kind)),
        "value": value,
        "number": number,
        "phrase": badge_phrase_checksum(phrase),
    })


def read_badge_code(text: str) -> BadgeCode:
    """Decode a ``BRASAO-`` code, verifying the checksum and the version. Raises
    :class:`LeagueKeyError`."""
    fields = _decode_fixed("BRASAO", _BADGE_FIELDS, text)
    if fields["version"] != _BADGE_VERSION:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    if fields["email_token"] == _CLASS_EMAIL_TOKEN:
        raise LeagueKeyError(Reason.CORRUPT)
    return BadgeCode(
        version=fields["version"],
        email_token=fields["email_token"],
        discipline_token=fields["discipline_token"],
        level=LEVELS[fields["level"]],
        kind=BadgeKind(fields["kind"]),
        value=fields["value"],
        number=fields["number"],
        phrase=fields["phrase"],
    )


def make_hero_code(*, hero: int, number: int, phrase: str = "") -> str:
    """Mint the HERO code for a student who earned the title: a ``BRASAO-`` of kind
    :attr:`BadgeKind.DECISION`, with no discipline and the reserved value
    :data:`HERO_DECISION_VALUE`.

    It is a thin wrapper over :func:`make_badge_code` and changes NO wire format — the bytes are
    exactly those of ``make_badge_code(hero=hero, kind=BadgeKind.DECISION,
    value=HERO_DECISION_VALUE, number=number, phrase=phrase)``. ``number`` is the caller's; its
    uniqueness is a database's job, later. Raises :class:`ValueError` on a zero hero."""
    return make_badge_code(hero=hero, kind=BadgeKind.DECISION, value=HERO_DECISION_VALUE,
                           number=number, phrase=phrase)


def is_hero_code(code: BadgeCode) -> bool:
    """Whether a decoded ``BRASAO-`` is a HERO code rather than an ordinary decision badge.

    True iff it is kind :attr:`BadgeKind.DECISION`, belongs to no single discipline, and carries
    the reserved :data:`HERO_DECISION_VALUE`. A caller that counts, sums or classifies decision
    badges leaves these out — a hero code is not a decision someone made, it is the mark that a
    member became a Hero."""
    return (code.kind is BadgeKind.DECISION
            and code.discipline_token == _BADGE_NO_DISCIPLINE
            and code.value == HERO_DECISION_VALUE)


def make_title_code(*, hero: int, title: int, number: int, phrase: str = "") -> str:
    """Mint a league TITLE code for a member who rose to ``title`` (``1..6``): a ``BRASAO-`` of
    kind :attr:`BadgeKind.DECISION`, with no discipline and the reserved value
    ``TITLE_DECISION_BASE + title``.

    Like :func:`make_hero_code` it is a thin wrapper over :func:`make_badge_code` and changes NO
    wire format. ``title`` must be 1..6 — title 0 is the entry rank (reserved, never minted) and
    7 and above are refused — so a ``bool`` is refused too. ``number`` is the caller's; its
    uniqueness is a database's job, later. Raises :class:`ValueError` on a zero hero or a title
    out of range."""
    if isinstance(title, bool) or not isinstance(title, int) or not 1 <= title <= _MAX_TITLE:
        raise ValueError(f"title must be an int in 1..{_MAX_TITLE}")
    return make_badge_code(hero=hero, kind=BadgeKind.DECISION, value=TITLE_DECISION_BASE + title,
                           number=number, phrase=phrase)


def title_of_code(code: BadgeCode) -> "int | None":
    """The title (``1..6``) a decoded ``BRASAO-`` carries, or ``None`` when it is not a title code.

    A title code is kind :attr:`BadgeKind.DECISION`, belongs to no single discipline, and carries
    a value ``TITLE_DECISION_BASE + t`` for ``t`` in 1..6 (values 16377..16382). The reserved
    title 0 (16376) and the hero mark (16383) are not titles and read back as ``None``, as does any
    ordinary decision badge."""
    if (code.kind is BadgeKind.DECISION
            and code.discipline_token == _BADGE_NO_DISCIPLINE
            and TITLE_DECISION_BASE < code.value <= TITLE_DECISION_BASE + _MAX_TITLE):
        return code.value - TITLE_DECISION_BASE
    return None


def is_reserved_decision(code: BadgeCode) -> bool:
    """Whether a decoded ``BRASAO-`` falls in the reserved DECISION band and so is NOT an ordinary
    decision badge — a title (16377..16382), the reserved title 0 (16376) or the hero mark (16383).

    True iff it is kind :attr:`BadgeKind.DECISION`, belongs to no single discipline, and carries a
    value at or above :data:`TITLE_DECISION_BASE`. A caller that counts, sums, borders or weighs a
    requirement against decision badges leaves these out: the reserved band marks a rank or a
    title, not a decision someone made. :func:`is_hero_code` is the single reserved value 16383;
    this is the whole band. An ordinary decision (value 0..16375) and any non-DECISION badge are
    ``False``."""
    return (code.kind is BadgeKind.DECISION
            and code.discipline_token == _BADGE_NO_DISCIPLINE
            and code.value >= TITLE_DECISION_BASE)


# --------------------------------------------------------------------- certificate token
@dataclass(frozen=True)
class Certificate:
    """A decoded ``CERT-`` token: who, the day the app says the track was closed, and — by
    version — either the discipline (versions 1, 3 and 4) or the title and age band (version 2).
    The checksum only proves the token was not mistyped — anyone can compute it — so a caller
    must look for its own record of the work before calling it genuine.

    Versions 1, 3 and 4 all carry a discipline and differ only in what the certificate attests:
    version 1 a finished discipline, version 3 a machine, version 4 a student's exercise file.
    ``discipline_token`` carries the discipline in those versions and is ``None`` in version 2;
    ``title`` and ``age_band`` carry the version-2 fields and are ``None`` in the others. A caller
    branches on ``version`` and reads only the fields that version fills."""

    version: int
    hero: int
    discipline_token: int | None
    closed_on: dt.date
    title: int | None = None
    age_band: int | None = None


def hero_code(hero: int) -> str:
    """The hero token as a student reads it: ``LIGA-`` and six characters."""
    if not 0 < hero < (1 << 30):
        raise ValueError(f"hero out of range: {hero!r}")
    return "LIGA-" + _b32_encode(hero, 30)


_HERO_CHARS = 6  # 30 bits of hero token, base32, is exactly six characters


def read_hero_code(text: Any) -> int:
    """Read a ``LIGA-XXXXXX`` hero token the way a member types it — the inverse of
    :func:`hero_code`.

    Tolerates lowercase, hyphens, spaces and the O/I/L look-alikes (``O`` reads as 0, ``I`` and
    ``L`` as 1), exactly as the other readers do. The body is exactly six base32 characters:
    five or seven is :data:`Reason.BAD_SIZE`. Hero zero — which is the class-wide token, never a
    member — is refused with :data:`Reason.ZERO_HERO`. Every refusal is a :class:`LeagueKeyError`
    with a :class:`Reason`; no input raises a bare exception."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    if len(text) > _MAX_TOKEN_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    cleaned = re.sub(r"[\s\-_.]", "", text.translate(_UNICODE_FOLD)).upper()
    if not cleaned.startswith("LIGA"):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    body = cleaned[4:].translate(_LOOKALIKES)
    if len(body) != _HERO_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    try:
        hero = _b32_decode(body, 30)
    except ValueError as exc:
        raise LeagueKeyError(Reason.CORRUPT) from exc
    if hero == _CLASS_EMAIL_TOKEN:
        raise LeagueKeyError(Reason.ZERO_HERO)
    return hero


def read_certificate(text: str) -> Certificate:
    """Decode a ``CERT-XXXXXX-XXXX-XXXX-XXX`` token. Tolerates lowercase, hyphens, spaces and the
    O/I/L look-alikes. Raises :class:`LeagueKeyError`; no input raises anything else.

    All versions share the layout and the CRC; they differ only in the 20-bit field. Versions 1,
    3 and 4 read it as the discipline token (a finished discipline, a machine, a student's
    exercise file); version 2 reads it as a title (0..6), an age band (0..7) and 12 reserved bits
    that must be zero — a non-zero reserved span or a title above the ceiling is an
    :data:`Reason.UNKNOWN_VERSION`, like any other version this reader does not know. Versions
    5..7 are an unknown version."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    if len(text) > _MAX_TOKEN_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    cleaned = re.sub(r"[\s\-_.]", "", text.translate(_UNICODE_FOLD)).upper()
    if not cleaned.startswith("CERT"):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    body = cleaned[4:].translate(_LOOKALIKES)
    if len(body) != _CERT_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    try:
        hero = _b32_decode(body[:_CERT_HERO_CHARS], 30)
        tail = _b32_decode(body[_CERT_HERO_CHARS:], _CERT_REST_BITS + 16)
    except ValueError as exc:
        raise LeagueKeyError(Reason.CORRUPT) from exc
    rest, crc = tail >> 16, tail & 0xFFFF
    if _crc16("CERT", (hero << _CERT_REST_BITS) | rest, 30 + _CERT_REST_BITS) != crc:
        raise LeagueKeyError(Reason.CORRUPT)
    # The version is read (and, for version 2, fully accepted) BEFORE the hero-zero check, so a
    # version this reader does not know is UNKNOWN_VERSION whatever the hero — never reported as a
    # corrupt hero of an otherwise unknown shape.
    version = rest >> 34
    field = (rest >> 14) & 0xFFFFF
    closed_on = _day(rest & 0x3FFF)
    if version in _CERT_DISCIPLINE_VERSIONS:
        if hero == _CLASS_EMAIL_TOKEN:
            raise LeagueKeyError(Reason.CORRUPT)
        return Certificate(version=version, hero=hero, discipline_token=field, closed_on=closed_on)
    if version == _CERT_VERSION_V2:
        title = field >> (_CERT_V2_AGE_BITS + _CERT_V2_RESERVED_BITS)
        age_band = (field >> _CERT_V2_RESERVED_BITS) & ((1 << _CERT_V2_AGE_BITS) - 1)
        reserved = field & ((1 << _CERT_V2_RESERVED_BITS) - 1)
        if reserved != 0 or title > _CERT_V2_MAX_TITLE:
            raise LeagueKeyError(Reason.UNKNOWN_VERSION)
        if hero == _CLASS_EMAIL_TOKEN:
            raise LeagueKeyError(Reason.CORRUPT)
        return Certificate(version=version, hero=hero, discipline_token=None, closed_on=closed_on,
                           title=title, age_band=age_band)
    raise LeagueKeyError(Reason.UNKNOWN_VERSION)


# --------------------------------------------------------------------- pair seal
# The pair seal (``DUPLA-``) binds a student's certificate to a machine's, so the two together
# attest a session neither proves alone. It is one fixed-width bit-pack of the kind the mint and
# the other readers share: a 4-bit version (1), the student's 30-bit hero, the machine's 30-bit
# hero, the 20-bit discipline token both certificates carry, a 3-bit field that records WHICH
# ``CERT-`` version the student's half was, and a 14-bit day, then the CRC-16 trailer. The three
# leftover bits that complete the last base32 character are zero. :func:`read_pair_seal` reads it
# with the same :func:`_decode_fixed` the ``OS``/``CREDITO``/``EXTRATO`` codes use.
_PAIR_FIELDS = (
    ("version", 4),
    ("student", 30),
    ("machine", 30),
    ("discipline_token", 20),
    ("student_cert_version", 3),
    ("day", 14),
)
_PAIR_VERSION = 1
# The ``CERT-`` versions the student's half may be: 1 a finished discipline, 2 a title, 4 a
# student's exercise file — the same numbers :func:`read_certificate` reads. Any other value is a
# newer app's and is refused like an unknown version.
_PAIR_STUDENT_CERT_VERSIONS = (_CERT_VERSION, _CERT_VERSION_V2, _CERT_VERSION_V4)


@dataclass(frozen=True)
class PairSeal:
    """A decoded ``DUPLA-`` pair seal: the student and the machine (each only as a one-way hero
    token), the discipline both certificates share, which ``CERT-`` version the student's half
    was (:data:`_PAIR_STUDENT_CERT_VERSIONS`), and the day the app sealed the pair.

    The checksum only proves the seal was not mistyped — anyone can compute it — so a caller must
    look for its own record of the two members before calling it genuine. ``student`` and
    ``machine`` are never zero (the class-wide token is not a member)."""

    version: int
    student: int
    machine: int
    discipline_token: int
    student_cert_version: int
    sealed_on: dt.date


def read_pair_seal(text: str) -> PairSeal:
    """Decode a ``DUPLA-`` pair seal, verifying the checksum, the version and the student's
    certificate version. Tolerates lowercase, hyphens, spaces and the O/I/L look-alikes, exactly
    as the other readers do. Every refusal is a :class:`LeagueKeyError` with a :class:`Reason`;
    no input raises a bare exception.

    A changed or dropped letter fails the checksum (:data:`Reason.CORRUPT`). A seal version this
    reader does not know, or a student-certificate version outside
    :data:`_PAIR_STUDENT_CERT_VERSIONS` (a newer app's seal), is :data:`Reason.UNKNOWN_VERSION`.
    A zero student or machine hero — which the class-wide token is, never a member — is
    :data:`Reason.CORRUPT`."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    if len(text) > _MAX_TOKEN_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    fields = _decode_fixed("DUPLA", _PAIR_FIELDS, text)
    if fields["version"] != _PAIR_VERSION:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    if fields["student_cert_version"] not in _PAIR_STUDENT_CERT_VERSIONS:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    if fields["student"] == _CLASS_EMAIL_TOKEN or fields["machine"] == _CLASS_EMAIL_TOKEN:
        raise LeagueKeyError(Reason.CORRUPT)
    return PairSeal(
        version=fields["version"],
        student=fields["student"],
        machine=fields["machine"],
        discipline_token=fields["discipline_token"],
        student_cert_version=fields["student_cert_version"],
        sealed_on=_day(fields["day"]),
    )


# --------------------------------------------------------------------- statement code
class StatementState(enum.IntEnum):
    """What a member's loan looks like, in the statement code's 2-bit state field. The number is
    a wire contract the companion app agrees on."""

    NO_LOAN = 0    # the member has no loan
    ON_TRACK = 1   # a loan is open and being repaid, not yet due
    IN_DEBT = 2    # the due date passed with an amount still owed — a standing debt
    PAID = 3       # a loan that has been fully repaid


# Fixed-width field layout of the statement code, in bits, in order. The CRC-16 trailer follows.
# It is the one code the Cogno hands a member to paste into the app/site, so the app can show the
# balance the Cogno keeps (the app only sums credits). It carries no name and no secret: it only
# fools whoever forges their OWN numbers.
_STATEMENT_FIELDS = (
    ("version", 4),
    ("hero", 30),
    ("day", 15),           # the day the Cogno cut the statement
    ("balance", 20),       # the member's whole balance
    ("free", 20),          # the part free to spend (balance minus what is owed)
    ("open", 20),          # the amount still owed on the loan
    ("due", 15),           # the loan's due day, 0 when there is no loan
    ("state", 2),          # a StatementState
    ("next_course", 20),   # the discipline token of the next course to buy, 0 for none
    ("price", 20),         # that course's price, 0 for none
    ("debtors", 8),        # how many protégés still owe this member an open loan
    ("incoming", 20),      # tokens this member is due to receive from protégés
    ("capacity", 8),       # how many more newcomers this member can carry
)
_STATEMENT_VERSION = 1


@dataclass(frozen=True)
class StatementCode:
    """A decoded ``EXTRATO-`` statement. ``hero`` is the member (never zero); ``day`` is when the
    Cogno cut it; ``due`` is the loan's due date or ``None`` when there is no loan; ``next_course``
    is the discipline token of the next course to buy or ``None`` for none. The rest are token
    amounts and counts. The checksum only proves the code was not mistyped — anyone can compute
    it — so the number it carries is trustworthy only to whoever already keeps it."""

    version: int
    hero: int
    day: dt.date
    balance: int
    free: int
    open_amount: int
    due: dt.date | None
    state: StatementState
    next_course: int | None
    price: int
    debtors: int
    incoming: int
    capacity: int


def make_statement_code(
    *,
    hero: int,
    day: dt.date,
    balance: int,
    free: int,
    open_amount: int,
    due: "dt.date | None",
    state: StatementState,
    next_course: "int | None",
    price: int,
    debtors: int,
    incoming: int,
    capacity: int,
) -> str:
    """Mint an ``EXTRATO-`` statement code, byte-for-byte as the app reads it.

    ``hero`` is the member's hero code (``1..2**30-1``); zero, a negative or a ``bool`` is refused
    — a statement always belongs to a member. ``due=None`` packs a zero due day (no loan) and
    ``next_course=None`` a zero course token (none). Every other value must fit its field;
    anything that does not raises :class:`ValueError` (a programming error on the minting side,
    not stranger input)."""
    if isinstance(hero, bool) or not isinstance(hero, int):
        raise ValueError("hero must be an int")
    if not 1 <= hero <= (1 << 30) - 1:
        raise ValueError("hero must be 1..2**30-1")
    if not isinstance(state, StatementState):
        raise ValueError("state must be a StatementState")
    return _encode_fixed("EXTRATO", _STATEMENT_FIELDS, {
        "version": _STATEMENT_VERSION,
        "hero": hero,
        "day": (day - EPOCH).days,
        "balance": int(balance),
        "free": int(free),
        "open": int(open_amount),
        "due": 0 if due is None else (due - EPOCH).days,
        "state": int(state),
        "next_course": 0 if next_course is None else int(next_course),
        "price": int(price),
        "debtors": int(debtors),
        "incoming": int(incoming),
        "capacity": int(capacity),
    })


def read_statement_code(text: str) -> StatementCode:
    """Decode an ``EXTRATO-`` statement code, verifying the checksum and the version. A due day of
    zero reads as ``None`` (no loan) and a course token of zero as ``None`` (none). A zero hero is
    refused — a statement always belongs to a member. Raises :class:`LeagueKeyError`; no input
    raises a bare exception."""
    fields = _decode_fixed("EXTRATO", _STATEMENT_FIELDS, text)
    if fields["version"] != _STATEMENT_VERSION:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    if fields["hero"] == _CLASS_EMAIL_TOKEN:
        raise LeagueKeyError(Reason.CORRUPT)
    return StatementCode(
        version=fields["version"],
        hero=fields["hero"],
        day=_day(fields["day"]),
        balance=fields["balance"],
        free=fields["free"],
        open_amount=fields["open"],
        due=None if fields["due"] == 0 else _day(fields["due"]),
        state=StatementState(fields["state"]),
        next_course=None if fields["next_course"] == 0 else fields["next_course"],
        price=fields["price"],
        debtors=fields["debtors"],
        incoming=fields["incoming"],
        capacity=fields["capacity"],
    )


# --------------------------------------------------------------------- delivery token
@dataclass(frozen=True)
class OpeningRef:
    """A reference, in a delivery token, to an opening code the student used: the level's wire
    letter (``i``/``j``/``p``/``s``) and the code's number. The caller looks the number up among
    the codes the Cogno emitted — which is where a level's real deadline and rate come from."""

    level_letter: str
    number: int


@dataclass(frozen=True)
class StepRecord:
    """A step-by-step item. ``done_on`` is the student-clock date it was answered, or ``None``
    while unsolved."""

    item_id: str
    done: bool
    done_on: dt.date | None


@dataclass(frozen=True)
class CallRecord:
    """A level call (``j1``…``s3``). ``state`` is 0 (not opened), 1 (opened) or 2 (resolved);
    the resolved fields are present only when ``state == 2``."""

    item_id: str
    state: int
    resolved_on: dt.date | None
    hints: int | None
    minutes: int | None


@dataclass(frozen=True)
class DeliveryKey:
    """A validated delivery token. It carries no name or e-mail — only ``hero`` (the one-way
    e-mail token). ``base_day`` is the oldest day the token packs its others against."""

    version: int
    hero: int
    discipline_id: str
    base_day: int
    steps: tuple[StepRecord, ...]
    calls: tuple[CallRecord, ...]
    openings: tuple[OpeningRef, ...]
    referred_by: int | None
    badge: int  # 0..7, cosmetic; nothing computes with it
    color: int  # 0..7, cosmetic; nothing computes with it


class _BitReader:
    """Reads fields MSB-first from a fixed-width integer. Running off the end is a refusal, not
    an ``IndexError``."""

    def __init__(self, value: int, width: int):
        self.value = value
        self.width = width
        self.pos = 0

    def read(self, k: int) -> int:
        if self.pos + k > self.width:
            raise LeagueKeyError(Reason.BAD_SIZE)
        shift = self.width - self.pos - k
        self.pos += k
        return (self.value >> shift) & ((1 << k) - 1)

    @property
    def remaining(self) -> int:
        return self.width - self.pos


@dataclass(frozen=True)
class _Liga2Body:
    """The LIGA2 field layout read off the wire, plus the bit span it occupies."""

    version: int
    hero: int
    disc: int
    n: int
    checksum: int
    base: int
    openings: tuple[OpeningRef, ...]
    steps: tuple[tuple[bool, "dt.date | None"], ...]  # (done, done_on), by catalogue position
    calls: tuple[CallRecord, ...]
    referred_by: int | None
    badge: int
    color: int
    payload_bits: int


def _read_liga2_body(r: _BitReader, *, version: "int | None" = None,
                     max_steps: "int | None" = None) -> _Liga2Body:
    """Read the self-describing LIGA2 field layout from a bit reader and report how many payload
    bits it spans. Shared by :func:`read_delivery` and the token scanner, so the wire layout
    lives in ONE place. It needs no step catalogue — the step entries are read by position.

    When ``version`` is given, it is checked right after the first 4 bits; when ``max_steps`` is
    given, the step count is checked right after the base — so the reader raises UNKNOWN_VERSION
    and STEP_CHECKSUM at the same point it always did. The scanner passes neither and reads the
    whole structure to learn its length. Raises ``LeagueKeyError(BAD_CALL_STATE)`` on an invalid
    call state, ``BAD_SIZE`` if the bits run out."""
    this_version = r.read(4)
    if version is not None and this_version != version:
        raise LeagueKeyError(Reason.UNKNOWN_VERSION)
    hero = r.read(30)
    disc = r.read(20)
    n = r.read(5)
    checksum = r.read(8)
    base = r.read(15)
    if max_steps is not None and n > max_steps:
        raise LeagueKeyError(Reason.STEP_CHECKSUM)
    openings = []
    for letter in _LEVEL_LETTERS:
        if r.read(1):
            openings.append(OpeningRef(letter, r.read(24)))
    steps: list[tuple[bool, "dt.date | None"]] = []
    for _ in range(n):
        if r.read(1):
            steps.append((True, _day(base + r.read(9))))
        else:
            steps.append((False, None))
    calls = []
    for item_id in CALL_IDS:
        state = r.read(2)
        if state == 3:
            raise LeagueKeyError(Reason.BAD_CALL_STATE)
        if state == 2:
            calls.append(CallRecord(item_id, 2, _day(base + r.read(9)), r.read(2), r.read(12)))
        else:
            calls.append(CallRecord(item_id, state, None, None, None))
    referred_by = r.read(30) if r.read(1) else None
    if referred_by == 0:  # a present-but-zero referrer is "nobody", not hero 0
        referred_by = None
    badge = r.read(3)
    color = r.read(3)
    return _Liga2Body(this_version, hero, disc, n, checksum, base, tuple(openings), tuple(steps),
                      tuple(calls), referred_by, badge, color, r.pos)


def read_delivery(text: str, *, discipline_id: str, step_ids: "tuple[str, ...] | list[str]") -> DeliveryKey:
    """Parse and validate a ``LIGA2-`` delivery token for a known discipline and step list.

    ``step_ids`` is the discipline's full, ordered catalogue of step ids; the token names how
    many (``n``) it covers and carries a conference byte over the first ``n``. Reading tolerates
    lowercase, hyphens, spaces and newlines, and reads ``I``/``L`` as 1 and ``O`` as 0. Every
    refusal is a :class:`LeagueKeyError` with a :class:`Reason`; no input raises a bare
    exception."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.BAD_PREFIX)
    if len(text) > _MAX_TOKEN_CHARS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    cleaned = re.sub(r"[\s\-]", "", text.translate(_UNICODE_FOLD)).upper()
    if not cleaned.startswith("LIGA2"):
        raise LeagueKeyError(Reason.BAD_PREFIX)
    body = cleaned[5:].translate(_LOOKALIKES)
    if not body:
        raise LeagueKeyError(Reason.BAD_SIZE)
    value = 0
    for ch in body:
        idx = _INDEX.get(ch)
        if idx is None:
            raise LeagueKeyError(Reason.BAD_CHAR)
        value = (value << 5) | idx
    width = len(body) * 5

    r = _BitReader(value, width)
    fields = _read_liga2_body(r, version=_LIGA2_VERSION, max_steps=len(step_ids))
    used_ids = tuple(step_ids[:fields.n])

    crc = r.read(16)
    leftover = r.remaining
    if leftover >= 5:
        raise LeagueKeyError(Reason.BAD_SIZE)
    if value & ((1 << leftover) - 1):
        raise LeagueKeyError(Reason.NONZERO_PADDING)
    payload_int = value >> (width - fields.payload_bits)
    if _crc16("LIGA2", payload_int, fields.payload_bits) != crc:
        raise LeagueKeyError(Reason.BAD_CRC)
    if fields.disc != discipline_token(discipline_id):
        raise LeagueKeyError(Reason.UNKNOWN_DISCIPLINE)
    if fields.checksum != steps_checksum(used_ids):
        raise LeagueKeyError(Reason.STEP_CHECKSUM)
    if fields.hero == 0:  # a delivery always belongs to a student; hero 0 is not one
        raise LeagueKeyError(Reason.ZERO_HERO)

    steps = tuple(StepRecord(item_id, done, done_on)
                  for item_id, (done, done_on) in zip(used_ids, fields.steps))
    return DeliveryKey(
        version=_LIGA2_VERSION,
        hero=fields.hero,
        discipline_id=discipline_id,
        base_day=fields.base,
        steps=steps,
        calls=fields.calls,
        openings=fields.openings,
        referred_by=fields.referred_by,
        badge=fields.badge,
        color=fields.color,
    )


class OwnerMatch(enum.Enum):
    """The verdict of :func:`check_owner`."""

    MINE = "mine"  # one of the contact's e-mails yields the token's hero
    OTHER = "other"  # there are e-mails and none matches — the token is someone else's
    UNKNOWN = "unknown"  # no e-mail to check against; the caller decides what to do


def check_owner(hero: int, emails: Iterable[Any]) -> OwnerMatch:
    """Compare a token's hero code against a contact's list of e-mails.

    A contact already carries its e-mails on the host, so ownership needs no knowledge of the
    raw address here: ``MINE`` when one e-mail's hero token equals ``hero``, ``OTHER`` when there
    are e-mails and none does, and ``UNKNOWN`` when the list is empty or only blanks — which the
    CALLER decides how to handle; this function does not choose for it. A bare string is taken as
    one e-mail, not a sequence of characters."""
    if isinstance(emails, str):
        emails = [emails]
    valid = [e for e in (emails or []) if normalize_email(e)]
    if not valid:
        return OwnerMatch.UNKNOWN
    if any(email_token(e) == hero for e in valid):
        return OwnerMatch.MINE
    return OwnerMatch.OTHER
