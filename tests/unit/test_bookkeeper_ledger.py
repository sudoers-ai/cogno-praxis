"""The generic double-entry ledger — balanced postings, idempotency by key, account floors.

These are the rules a financial feature records against (`cogno_praxis.bookkeeper.ledger`),
tested in memory. The same rules under a real race and a real transaction are the Postgres
contract's (`tests/integration/test_bookkeeper_ledger_postgres.py`).

Every amount here is an invented count in an invented unit; the ledger owns no money semantics.
"""

from __future__ import annotations

from datetime import date

import pytest

from cogno_praxis.bookkeeper import InMemoryBookkeeperStore, Ledger, LedgerError, Leg, Posting

_UNIT = "TOKEN"
_ON = "2026-07-10"


def _ledger(countable: bool = True) -> Ledger:
    return Ledger(InMemoryBookkeeperStore(), unit=_UNIT, countable=countable,
                  today=lambda: date(2026, 7, 10))


# ── balanced ────────────────────────────────────────────────────────────────────────────────
def test_a_balanced_posting_moves_value_between_accounts():
    led = _ledger()
    led.post("k1", [Leg("source", -5), Leg("alice", 5)], "credit", _ON)
    assert led.balance("source") == -5
    assert led.balance("alice") == 5
    assert led.balance("never-touched") == 0


def test_unbalanced_legs_are_refused_and_write_nothing():
    led = _ledger()
    with pytest.raises(LedgerError, match="sum to zero"):
        led.post("k1", [Leg("source", -5), Leg("alice", 4)], "typo", _ON)
    assert led.balance("source") == 0 and led.balance("alice") == 0


def test_a_posting_needs_at_least_one_leg_and_every_leg_an_account():
    led = _ledger()
    with pytest.raises(LedgerError, match="at least one leg"):
        led.post("k1", [], "empty", _ON)
    with pytest.raises(LedgerError, match="names an account"):
        led.post("k1", [Leg("", -5), Leg("alice", 5)], "blank", _ON)


# ── a key is a posting (idempotency) ──────────────────────────────────────────────────────────
def test_the_same_key_with_the_same_legs_is_a_no_op():
    led = _ledger()
    legs = [Leg("source", -5), Leg("alice", 5)]
    led.post("credit:evt-1", legs, "credit", _ON)
    # a second identical post writes nothing new — the balances do not double
    led.post("credit:evt-1", list(reversed(legs)), "credit", _ON)
    assert led.balance("alice") == 5 and led.balance("source") == -5
    assert len(led.legs("alice")) == 1


def test_the_same_key_with_different_legs_is_refused():
    led = _ledger()
    led.post("credit:evt-1", [Leg("source", -5), Leg("alice", 5)], "credit", _ON)
    with pytest.raises(LedgerError, match="already posted with different legs"):
        led.post("credit:evt-1", [Leg("source", -9), Leg("alice", 9)], "credit", _ON)
    assert led.balance("alice") == 5     # the refused re-post changed nothing


def test_a_key_may_not_contain_the_leg_separator():
    led = _ledger()
    with pytest.raises(LedgerError, match="may not contain"):
        led.post("credit#1", [Leg("source", -5), Leg("alice", 5)], "credit", _ON)


# ── a countable unit moves in whole units ───────────────────────────────────────────────────
def test_a_float_leg_in_a_countable_unit_is_refused():
    led = _ledger(countable=True)
    with pytest.raises(LedgerError, match="whole units"):
        led.post("k1", [Leg("source", -5.0), Leg("alice", 5.0)], "credit", _ON)  # type: ignore[list-item]
    assert led.balance("alice") == 0


def test_a_bool_is_not_a_count():
    led = _ledger(countable=True)
    with pytest.raises(LedgerError, match="whole units"):
        led.post("k1", [Leg("source", -1), Leg("alice", True)], "credit", _ON)  # type: ignore[list-item]


def test_a_non_countable_unit_accepts_fractions():
    led = _ledger(countable=False)
    led.post("k1", [Leg("source", -5.5), Leg("alice", 5.5)], "credit", _ON)  # type: ignore[list-item]
    assert led.balance("alice") == 5.5


# ── account floors ────────────────────────────────────────────────────────────────────────────
def test_a_floored_account_may_not_be_driven_negative():
    led = _ledger()
    led.post("seed", [Leg("mint", -10), Leg("alice", 10)], "seed", _ON)
    # alice has 10; a debit of 15 would put her at -5, and she is floored
    with pytest.raises(LedgerError, match="below its floor"):
        led.post("spend", [Leg("alice", -15), Leg("shop", 15)], "spend", _ON,
                 floored={"alice"})
    assert led.balance("alice") == 10         # nothing posted


def test_a_floor_allows_a_debit_down_to_exactly_zero():
    led = _ledger()
    led.post("seed", [Leg("mint", -10), Leg("alice", 10)], "seed", _ON)
    led.post("spend", [Leg("alice", -10), Leg("shop", 10)], "spend", _ON, floored={"alice"})
    assert led.balance("alice") == 0


def test_an_unfloored_account_may_go_negative():
    led = _ledger()
    # 'mint' is debited and NOT floored — it accumulates the negative of what was created
    led.post("seed", [Leg("mint", -10), Leg("alice", 10)], "seed", _ON)
    assert led.balance("mint") == -10


# ── no removal: a correction is a reversing posting, never a delete ─────────────────────────
def test_the_ledger_cannot_delete():
    for name in ("remove", "delete", "remove_by_search", "drop"):
        assert not hasattr(Ledger, name), f"a ledger does not {name}; correct with a reversal"


def test_a_reversal_is_a_posting_under_its_own_key():
    led = _ledger()
    led.post("credit:evt-1", [Leg("source", -5), Leg("alice", 5)], "credit", _ON)
    led.post("reverse:evt-1", [Leg("alice", -5), Leg("source", 5)], "reverse", _ON)
    assert led.balance("alice") == 0 and led.balance("source") == 0
    assert len(led.legs("alice")) == 2       # both movements are on the record, nothing erased


# ── read a posting by key ─────────────────────────────────────────────────────────────────────
def test_posting_of_an_unwritten_key_is_none():
    led = _ledger()
    assert led.posting("credit:evt-1") is None


def test_posting_returns_the_same_legs_in_write_order_and_the_same_date():
    led = _ledger()
    legs = [Leg("source", -5), Leg("alice", 5)]
    led.post("credit:evt-1", legs, "credit", _ON)
    got = led.posting("credit:evt-1")
    assert got == Posting(key="credit:evt-1", unit=_UNIT, memo="credit", on=_ON,
                          legs=(Leg("source", -5), Leg("alice", 5)))


def test_posting_reads_only_this_units_key():
    # the SAME key posted in another unit over the same store is not this ledger's posting
    store = InMemoryBookkeeperStore()
    tokens = Ledger(store, unit="TOKEN", today=lambda: date(2026, 7, 10))
    points = Ledger(store, unit="POINT", today=lambda: date(2026, 7, 10))
    points.post("credit:evt-1", [Leg("source", -5), Leg("alice", 5)], "credit", _ON)
    assert tokens.posting("credit:evt-1") is None
    assert points.posting("credit:evt-1") is not None


def test_posting_round_trips_a_posting_with_more_than_ten_legs():
    # the write order is <key>#<i>; reassembly must sort NUMERICALLY, not as text (#10 < #2)
    led = _ledger()
    legs = [Leg(f"a{i}", 1) for i in range(11)] + [Leg("sink", -11)]
    led.post("spread", legs, "spread", _ON)
    got = led.posting("spread")
    assert got is not None
    assert list(got.legs) == legs
