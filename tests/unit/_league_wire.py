"""ENCODERS of the codes the package only reads, for tests only: the ``LIGA2-`` delivery token, the
``CERT-`` certificate and the ``DUPLA-`` pair seal.

The package reads those codes but never writes them (the app does). To test the reader
against conforming and adversarial input, the tests build tokens here, mirroring the reader's
bit layout field for field. Keeping the writer out of the package is deliberate.
"""

from __future__ import annotations

import datetime as dt

from cogno_praxis.league.keys import (
    CALL_IDS,
    EPOCH,
    _b32_decode,
    _b32_encode,
    _crc16,
    _encode_fixed,
    _LEVEL_LETTERS,
    _LIGA2_VERSION,
    _PAIR_FIELDS,
    discipline_token,
    email_token,
    steps_checksum,
)


class _BitWriter:
    def __init__(self) -> None:
        self.n = 0
        self.bits = 0

    def write(self, value: int, k: int) -> None:
        if not 0 <= value < (1 << k):
            raise ValueError(f"{value!r} does not fit {k} bits")
        self.n = (self.n << k) | value
        self.bits += k


def encode_delivery(
    *,
    email: str | None = None,
    hero: int | None = None,
    discipline_id: str = "track_one",
    disc_token: int | None = None,
    step_ids: tuple[str, ...] = (),
    n: int | None = None,
    base_day: int = 0,
    steps: dict | None = None,   # item_id -> day offset (present+done); absent -> not done
    calls: dict | None = None,   # item_id -> int state (0/1/3) OR (2, day, hints, minutes)
    openings: dict | None = None,  # letter -> code number
    referred_hero: int | None = None,
    badge: int = 0,
    color: int = 0,
    version: int = _LIGA2_VERSION,
    checksum: int | None = None,
) -> str:
    """Build a ``LIGA2-`` token. Overrides (hero, disc_token, version, checksum) let a test
    forge a single wrong field without disturbing the rest."""
    if hero is None:
        hero = email_token(email)
    if disc_token is None:
        disc_token = discipline_token(discipline_id)
    if n is None:
        n = len(step_ids)
    used = tuple(step_ids[:n])
    if checksum is None:
        checksum = steps_checksum(used)
    steps = steps or {}
    calls = calls or {}
    openings = openings or {}

    w = _BitWriter()
    w.write(version, 4)
    w.write(hero, 30)
    w.write(disc_token, 20)
    w.write(n, 5)
    w.write(checksum, 8)
    w.write(base_day, 15)
    for letter in _LEVEL_LETTERS:
        if letter in openings:
            w.write(1, 1)
            w.write(openings[letter], 24)
        else:
            w.write(0, 1)
    for sid in used:
        offset = steps.get(sid)
        if offset is None:
            w.write(0, 1)
        else:
            w.write(1, 1)
            w.write(offset, 9)
    for cid in CALL_IDS:
        c = calls.get(cid)
        if c is None:
            w.write(0, 2)
        elif isinstance(c, int):  # state 1 (opened) or 3 (invalid), no resolved fields
            w.write(c, 2)
        else:
            state, day, hints, minutes = c
            w.write(state, 2)
            if state == 2:
                w.write(day, 9)
                w.write(hints, 2)
                w.write(minutes, 12)
    if referred_hero is None:
        w.write(0, 1)
    else:
        w.write(1, 1)
        w.write(referred_hero, 30)
    w.write(badge, 3)
    w.write(color, 3)

    crc = _crc16("LIGA2", w.n, w.bits)
    return "LIGA2-" + _b32_encode((w.n << 16) | crc, w.bits + 16)


def body_bits(token: str) -> tuple[int, int]:
    """The payload+crc+padding integer of a token's base32 body, and its bit width — for the
    bit-flip sweep."""
    body = token.split("-", 1)[1]
    width = len(body) * 5
    return _b32_decode(body, width), width


def from_bits(value: int, width: int) -> str:
    return "LIGA2-" + _b32_encode(value, width)


def encode_certificate(*, hero: int, version: int, field: int, day: dt.date) -> str:
    """Build a ``CERT-`` token. ``field`` is its 20 bits: a discipline token, or a title in version 2."""
    rest = (version << 34) | (field << 14) | (day - EPOCH).days
    crc = _crc16("CERT", (hero << 37) | rest, 67)
    tail = _b32_encode((rest << 16) | crc, 37 + 16)
    return f"CERT-{_b32_encode(hero, 30)}-{tail[:4]}-{tail[4:8]}-{tail[8:]}"


def encode_pair_seal(*, student: int, machine: int, disc_token: int, student_cert_version: int,
                     day: dt.date) -> str:
    """Build a ``DUPLA-`` token."""
    return _encode_fixed("DUPLA", _PAIR_FIELDS, {
        "version": 1, "student": student, "machine": machine, "discipline_token": disc_token,
        "student_cert_version": student_cert_version, "day": (day - EPOCH).days})
