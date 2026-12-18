"""League TITLE codes and the league credit — a reserved DECISION band and a discipline-zero
EXTRA credit, both of which change no existing wire format. Heroes are plain integers here, the
library's one-way token for an e-mail; the people are invented."""

from __future__ import annotations

import pytest

from cogno_praxis.league import (
    HERO_DECISION_VALUE,
    TITLE_DECISION_BASE,
    BadgeKind,
    CreditKind,
    email_token,
    is_hero_code,
    is_reserved_decision,
    make_badge_code,
    make_hero_code,
    make_league_credit_code,
    make_title_code,
    read_badge_code,
    read_credit_code,
    title_of_code,
)

EMAIL = "ana@example.com"


# ── the base and its neighbours ──────────────────────────────────────────────────────────────
def test_the_base_sits_eight_below_the_hero_mark():
    assert TITLE_DECISION_BASE == 16376
    assert HERO_DECISION_VALUE == 16383 == TITLE_DECISION_BASE + 7


# ── titles 1..6 round-trip; 0 and 7 are refused ──────────────────────────────────────────────
@pytest.mark.parametrize("title", [1, 2, 3, 4, 5, 6])
def test_a_title_code_round_trips(title):
    code = make_title_code(hero=email_token(EMAIL), title=title, number=11)
    b = read_badge_code(code)
    assert b.kind is BadgeKind.DECISION
    assert b.discipline_token == 0               # no discipline
    assert b.value == TITLE_DECISION_BASE + title
    assert b.email_token == email_token(EMAIL) and b.number == 11
    assert title_of_code(b) == title


@pytest.mark.parametrize("title", [0, 7, 8, -1])
def test_a_title_out_of_range_is_refused(title):
    with pytest.raises(ValueError):
        make_title_code(hero=7, title=title, number=1)


def test_a_bool_title_is_refused():
    with pytest.raises(ValueError):
        make_title_code(hero=7, title=True, number=1)  # type: ignore[arg-type]


def test_a_title_code_is_byte_for_byte_a_direct_decision_badge():
    hero, number = email_token(EMAIL), 5
    direct = make_badge_code(hero=hero, kind=BadgeKind.DECISION,
                             value=TITLE_DECISION_BASE + 3, number=number)
    assert make_title_code(hero=hero, title=3, number=number) == direct


# ── the reserved band: 16376..16383 are reserved; 0..2 are not; a non-DECISION is not ─────────
@pytest.mark.parametrize("value", range(TITLE_DECISION_BASE, HERO_DECISION_VALUE + 1))
def test_every_value_in_the_band_is_a_reserved_decision(value):
    code = read_badge_code(make_badge_code(hero=7, kind=BadgeKind.DECISION, value=value, number=1))
    assert is_reserved_decision(code) is True


@pytest.mark.parametrize("value", [0, 1, 2, 100, TITLE_DECISION_BASE - 1])
def test_an_ordinary_decision_value_is_not_reserved(value):
    code = read_badge_code(make_badge_code(hero=7, kind=BadgeKind.DECISION, value=value, number=1))
    assert is_reserved_decision(code) is False
    assert title_of_code(code) is None


@pytest.mark.parametrize("kind", [BadgeKind.RESILIENCE, BadgeKind.RULE, BadgeKind.BORDER])
def test_a_non_decision_badge_with_a_reserved_value_is_not_reserved(kind):
    # the same value on a RULE/RESILIENCE/BORDER badge is NOT a reserved decision, and no title
    code = read_badge_code(make_badge_code(
        hero=7, kind=kind, value=TITLE_DECISION_BASE + 2, number=1))
    assert is_reserved_decision(code) is False
    assert title_of_code(code) is None


def test_a_decision_in_the_band_but_with_a_discipline_is_not_reserved():
    code = read_badge_code(make_badge_code(
        hero=7, kind=BadgeKind.DECISION, value=TITLE_DECISION_BASE + 2, number=1,
        discipline_id="track_one"))
    assert is_reserved_decision(code) is False
    assert title_of_code(code) is None


# ── the reserved title 0 and the hero mark are reserved but are not titles ────────────────────
def test_the_reserved_title_zero_and_the_hero_mark_are_reserved_but_not_titles():
    for value in (TITLE_DECISION_BASE, HERO_DECISION_VALUE):
        code = read_badge_code(make_badge_code(
            hero=7, kind=BadgeKind.DECISION, value=value, number=1))
        assert is_reserved_decision(code) is True
        assert title_of_code(code) is None


def test_the_hero_code_is_reserved_but_is_not_a_title():
    b = read_badge_code(make_hero_code(hero=email_token(EMAIL), number=1))
    assert is_hero_code(b) is True
    assert is_reserved_decision(b) is True
    assert title_of_code(b) is None


# ── the league credit: discipline 0, kind EXTRA ───────────────────────────────────────────────
def test_a_league_credit_is_a_discipline_zero_extra():
    code = make_league_credit_code(hero=email_token(EMAIL), value=30, number=77)
    c = read_credit_code(code)
    assert c.discipline_token == 0
    assert c.kind is CreditKind.EXTRA
    assert c.value == 30
    assert c.email_token == email_token(EMAIL) and c.number == 77


@pytest.mark.parametrize("hero", [0, -1, True, 1 << 30])
def test_a_league_credit_refuses_a_bad_hero(hero):
    with pytest.raises(ValueError):
        make_league_credit_code(hero=hero, value=30, number=1)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0, (1 << 14)])
def test_a_league_credit_refuses_a_value_out_of_range(value):
    with pytest.raises(ValueError):
        make_league_credit_code(hero=7, value=value, number=1)
