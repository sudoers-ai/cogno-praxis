"""The ``EXTRATO-`` statement code: minting, reading, the round trip and the field limits.

The code carries no name and no secret — only opaque numbers and the one-way hero token — so the
fictional values here are safe in a public repository.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.keys import (
    EPOCH,
    LeagueKeyError,
    Reason,
    StatementCode,
    StatementState,
    make_statement_code,
    read_statement_code,
)


def _full(**over) -> str:
    base = dict(
        hero=622632230,
        day=dt.date(2027, 5, 15),
        balance=1520,
        free=490,
        open_amount=1200,
        due=dt.date(2027, 3, 2),
        state=StatementState.ON_TRACK,
        next_course=777,
        price=1032,
        debtors=2,
        incoming=430,
        capacity=16,
    )
    base.update(over)
    return make_statement_code(**base)


def test_round_trip_preserves_every_field():
    code = _full()
    s = read_statement_code(code)
    assert isinstance(s, StatementCode)
    assert s.hero == 622632230
    assert s.day == dt.date(2027, 5, 15)
    assert s.balance == 1520
    assert s.free == 490
    assert s.open_amount == 1200
    assert s.due == dt.date(2027, 3, 2)
    assert s.state is StatementState.ON_TRACK
    assert s.next_course == 777
    assert s.price == 1032
    assert s.debtors == 2
    assert s.incoming == 430
    assert s.capacity == 16


def test_code_shape_and_prefix():
    code = _full()
    assert code.startswith("EXTRATO-")
    # 202 payload bits + 16 CRC = 218, base32 is ceil(218/5) = 44 characters after the prefix.
    assert len(code[len("EXTRATO-"):]) == 44


@pytest.mark.parametrize("state", list(StatementState))
def test_every_state_round_trips(state):
    assert read_statement_code(_full(state=state)).state is state


def test_no_loan_writes_a_zero_due_and_reads_as_none():
    s = read_statement_code(_full(due=None, state=StatementState.NO_LOAN, open_amount=0))
    assert s.due is None


def test_no_next_course_writes_a_zero_token_and_reads_as_none():
    assert read_statement_code(_full(next_course=None)).next_course is None


def test_reader_tolerates_lowercase_spaces_and_lookalikes():
    code = _full()
    messy = code.lower().replace("EXTRATO".lower(), "extrato ").replace("-", " - ")
    assert read_statement_code(messy).hero == 622632230


def test_a_corrupt_code_is_refused():
    code = _full()
    flipped = code[:-1] + ("Z" if code[-1] != "Z" else "0")
    with pytest.raises(LeagueKeyError) as exc:
        read_statement_code(flipped)
    assert exc.value.reason in (Reason.CORRUPT, Reason.UNKNOWN_VERSION)


def test_not_a_code_is_refused():
    with pytest.raises(LeagueKeyError) as exc:
        read_statement_code("CREDITO-353JEJD3YS8M05000FNGK0G")
    assert exc.value.reason is Reason.NOT_A_CODE


@pytest.mark.parametrize("bad", [None, 123, object()], ids=["none", "int", "object"])
def test_a_non_string_is_refused(bad):
    with pytest.raises(LeagueKeyError) as exc:
        read_statement_code(bad)
    assert exc.value.reason is Reason.NOT_A_CODE


def test_a_zero_hero_is_refused_on_mint():
    with pytest.raises(ValueError):
        _full(hero=0)


@pytest.mark.parametrize("hero", [True, 1.0, "x"])
def test_a_non_int_hero_is_refused_on_mint(hero):
    with pytest.raises(ValueError):
        _full(hero=hero)


def test_a_value_wider_than_its_field_is_refused():
    with pytest.raises(ValueError):
        _full(balance=1 << 20)        # the balance field is 20 bits
    with pytest.raises(ValueError):
        _full(capacity=1 << 8)        # the capacity field is 8 bits
    with pytest.raises(ValueError):
        _full(hero=1 << 30)           # the hero field is 30 bits


def test_the_day_is_measured_from_the_epoch():
    code = _full(day=EPOCH)
    assert read_statement_code(code).day == EPOCH


def test_state_must_be_a_statement_state():
    with pytest.raises(ValueError):
        _full(state=1)
