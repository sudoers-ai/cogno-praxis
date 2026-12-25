"""Telling a newcomer's entry certificate from course work, and which message wakes the assistant.

The codes are minted here from invented heroes; the delivery comes from the tests' own encoder.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.keys import (
    _ALPHABET,
    _crc16,
    discipline_token,
    make_opening_code,
)
from cogno_praxis.league.scan import (
    find_course_tokens,
    find_tokens,
    has_entry_certificate,
    token_wakes,
)
from tests.unit._league_wire import encode_delivery

HERO = 4242
DAY = dt.date(2027, 1, 10)


def _certificate(version: int, field: int) -> str:
    rest = (version << 34) | (field << 14) | 349
    tail = ((rest << 16) | _crc16("CERT", (HERO << 37) | rest, 67)) << 2

    def b32(n: int, count: int) -> str:
        return "".join(_ALPHABET[(n >> (5 * (count - 1 - i))) & 31] for i in range(count))

    return "CERT-" + b32(HERO, 6) + b32(tail, 11)


def _mistyped(code: str) -> str:
    return code[:-1] + ("0" if code[-1] != "0" else "4")


COURSE_CERT = _certificate(1, discipline_token("example_course"))
MACHINE_CERT = _certificate(3, discipline_token("example_course"))
TITLE_CERT = _certificate(2, (0 << 15) | (4 << 12))
OPENING = make_opening_code(email=None, hero=HERO, discipline_id="example_course",
                            level="beginner", opened_on=DAY, due_on=DAY + dt.timedelta(days=10),
                            hours=1, minutes=0, hint_pct=0, number=7)
DELIVERY = encode_delivery(hero=HERO, step_ids=("1", "2"))
CREDIT = "CREDITO-353JEJD3YS8M05000FNGK0G"

NOT_TEXT = (None, 42, b"CERT-", ["CERT-"])


def kinds(text) -> list[str]:
    return [token.kind for token in find_course_tokens(text)]


# --------------------------------------------------------------------- the entry certificate
@pytest.mark.parametrize("text,expected", [
    (TITLE_CERT, True),
    (f"oi, segue: {TITLE_CERT.lower()} obrigada", True),
    (f"{COURSE_CERT} {TITLE_CERT}", True),
    (_mistyped(TITLE_CERT), False),
    (COURSE_CERT, False),
    (MACHINE_CERT, False),
    (DELIVERY, False),
    ("", False),
    ("no code here", False),
])
def test_only_a_sound_title_certificate_is_an_entry(text, expected):
    assert has_entry_certificate(text) is expected


# --------------------------------------------------------------------- the course tokens
def test_course_tokens_leave_out_only_the_title_certificate():
    text = "\n".join((OPENING, TITLE_CERT, DELIVERY, CREDIT, COURSE_CERT))
    assert [t.kind for t in find_tokens(text)] == [
        "opening", "certificate", "delivery", "credit", "certificate"]
    assert kinds(text) == ["opening", "delivery", "credit", "certificate"]
    assert kinds(TITLE_CERT) == []


def test_a_mistyped_title_certificate_stays_so_it_can_be_answered():
    (token,) = find_course_tokens(_mistyped(TITLE_CERT))
    assert token.kind == "certificate" and token.crc_ok is False


# --------------------------------------------------------------------- what wakes the assistant
@pytest.mark.parametrize("text,guest,team", [
    (DELIVERY, True, True),
    (CREDIT, True, True),
    (COURSE_CERT, True, True),
    (_mistyped(TITLE_CERT), True, True),
    (OPENING, True, False),                          # the team publishes opening codes
    (f"{OPENING}\n{DELIVERY}", True, True),
    (TITLE_CERT, False, False),
    (f"{TITLE_CERT}\n{OPENING}", True, False),
    ("", False, False),
    ("good morning, everyone", False, False),
])
def test_token_wakes(text, guest, team):
    assert token_wakes(text, is_guest=True) is guest
    assert token_wakes(text, is_guest=False) is team


@pytest.mark.parametrize("value", NOT_TEXT)
def test_a_value_that_is_not_text_carries_nothing(value):
    assert has_entry_certificate(value) is False
    assert find_course_tokens(value) == ()
    assert token_wakes(value, is_guest=True) is False
