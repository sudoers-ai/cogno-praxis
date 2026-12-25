"""A non-countable unit keeps its fraction, in memory and over Postgres.

What is written is what is read back, and what is read back is the same posting when it is posted
again. The two books run the same cases: ``Ledger`` over the in-memory store, and ``AsyncPgLedger``
over a connection that answers as the table does — amounts come back as ``Decimal`` at the column's
two decimals, never as the float that was sent. The real table is
``tests/integration/test_bookkeeper_ledger_postgres.py``'s.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from cogno_praxis.bookkeeper import InMemoryBookkeeperStore, Ledger, LedgerError, Leg
from cogno_praxis.bookkeeper.stores.postgres import AsyncPgLedger

_ON = "2026-07-10"
_UNIT = "HOUR"


class _Table:
    """The five statements the ledger sends, answered from a list of rows."""

    def __init__(self) -> None:
        self.rows: "dict[str, tuple[str, str, Decimal, date]]" = {}
        self._answer: "list[tuple]" = []

    @asynccontextmanager
    async def acquire(self):
        yield self

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def execute(self, sql: str, params: tuple = ()) -> "_Table":
        if sql.startswith("INSERT"):
            _, tx_id, _, amount, on, unit, account = params
            stored = Decimal(str(amount)).quantize(Decimal("0.01"))
            self.rows.setdefault(tx_id, (unit, account, stored, date.fromisoformat(on)))
        elif "LIKE" in sql:
            unit, key = params[2], params[3].replace("\\", "").removesuffix("%")
            found = [(t, a, q, d) for t, (u, a, q, d) in self.rows.items()
                     if u == unit and t.startswith(key)]
            self._answer = found if "tx_date" in sql else [(a, q) for _, a, q, _ in found]
        elif "SUM(amount)" in sql:
            self._answer = [(sum((q for _, q in self._of(params)), Decimal(0)),)]
        elif sql.startswith("SELECT account, amount"):
            self._answer = self._of(params)
        else:
            assert "pg_advisory_xact_lock" in sql, f"a statement this table does not know: {sql}"
        return self

    def _of(self, params: tuple) -> "list[tuple[str, Decimal]]":
        return [(a, q) for u, a, q, _ in self.rows.values() if (u, a) == (params[2], params[3])]

    async def fetchall(self) -> "list[tuple]":
        return self._answer

    async def fetchone(self) -> tuple:
        return self._answer[0]


class _InMemory:
    """``Ledger`` with the awaited surface of its Postgres twin."""

    def __init__(self, countable: bool) -> None:
        self._ledger = Ledger(InMemoryBookkeeperStore(), unit=_UNIT, countable=countable)

    def __getattr__(self, name: str) -> Any:
        async def call(*args: Any, **kwargs: Any) -> Any:
            return getattr(self._ledger, name)(*args, **kwargs)
        return call


def _book(kind: str, *, countable: bool = False) -> Any:
    if kind == "memory":
        return _InMemory(countable)
    return AsyncPgLedger(_Table().acquire, "acme", unit=_UNIT, countable=countable)


both = pytest.mark.parametrize("kind", ["memory", "postgres"])
#: 5.1 and 0.07 have no exact binary form; the last is the largest the column holds.
FRACTIONS = [5.5, 5.1, 0.07, 0.01, 1234.56, 999_999_999_999.99]


def _move(amount: Any) -> "list[Leg]":
    return [Leg("bank", -amount), Leg("alice", amount)]


# ── it comes back as it went in ─────────────────────────────────────────────────────────────
@both
@pytest.mark.parametrize("amount", FRACTIONS)
async def test_a_fraction_is_read_back_as_it_was_written(kind, amount):
    book = _book(kind)
    posted = await book.post("k1", _move(amount), "", _ON)
    assert posted.legs == (Leg("bank", -amount), Leg("alice", amount))
    assert await book.legs("alice") == [Leg("alice", amount)]
    assert await book.legs("bank") == [Leg("bank", -amount)]
    assert (await book.posting("k1")).legs == posted.legs
    assert await book.balance("alice") == amount


@both
@pytest.mark.parametrize("amount", FRACTIONS)
async def test_the_same_key_with_the_same_fraction_is_the_same_posting(kind, amount):
    book = _book(kind)
    first = await book.post("k1", _move(amount), "", _ON)
    again = await book.post("k1", list(reversed(_move(amount))), "", _ON)
    assert set(again.legs) == set(first.legs)
    assert await book.balance("alice") == amount            # and it was not written twice


@both
async def test_the_same_key_with_another_fraction_is_still_refused(kind):
    book = _book(kind)
    await book.post("k1", _move(5.5), "", _ON)
    for other in (5.51, 5.0, 5):
        with pytest.raises(LedgerError, match="different legs"):
            await book.post("k1", _move(other), "", _ON)
    assert await book.balance("alice") == 5.5


@both
async def test_a_decimal_and_a_float_name_the_same_amount(kind):
    book = _book(kind)
    await book.post("k1", _move(Decimal("5.10")), "", _ON)
    await book.post("k1", _move(5.1), "", _ON)
    assert await book.legs("alice") == [Leg("alice", 5.1)]


# ── sums and floors are taken in hundredths ─────────────────────────────────────────────────
@both
async def test_three_fractions_that_balance_on_paper_balance_here(kind):
    book = _book(kind)
    assert 0.1 + 0.2 - 0.3 != 0                             # what a float sum would have said
    await book.post("k1", [Leg("a", 0.1), Leg("b", 0.2), Leg("bank", -0.3)], "", _ON)
    with pytest.raises(LedgerError, match=r"they sum to 0\.01\)"):
        await book.post("k2", [Leg("a", 0.11), Leg("b", 0.2), Leg("bank", -0.3)], "", _ON)


@both
@pytest.mark.parametrize("first, second, held, past", [
    (0.7, 0.1, 0.8, 0.81),                                  # 0.7 + 0.1 is 0.7999999999999999
    (0.1, 0.19, 0.29, 0.3),                                 # 0.29 * 100 is 28.999999999999996
])
async def test_a_floor_is_reached_exactly_and_never_passed(kind, first, second, held, past):
    book = _book(kind)
    await book.post("in-1", _move(first), "", _ON)
    await book.post("in-2", _move(second), "", _ON)
    assert await book.balance("alice") == held
    with pytest.raises(LedgerError, match="below its floor"):
        await book.post("out-1", [Leg("alice", -past), Leg("shop", past)], "", _ON,
                        floored={"alice"})
    await book.post("out-2", [Leg("alice", -held), Leg("shop", held)], "", _ON, floored={"alice"})
    assert await book.balance("alice") == 0


# ── what is not an amount is refused, and nothing is written ────────────────────────────────
@both
@pytest.mark.parametrize("bad, why", [
    (float("nan"), "finite"), (float("inf"), "finite"), (float("-inf"), "finite"),
    (Decimal("NaN"), "finite"), (Decimal("sNaN"), "finite"), (Decimal("Infinity"), "finite"),
    (True, "not bool"), ("5.5", "not str"), (None, "not NoneType"),
    (5.555, "two decimal places"), (Decimal("1E-30"), "two decimal places"),
    (1e12, "10\\*\\*12"), (-10 ** 12, "10\\*\\*12"), (10 ** 5000, "10\\*\\*12"),
    (Decimal("1E+999999"), "10\\*\\*12"),
], ids=["nan", "inf", "-inf", "dec-nan", "dec-snan", "dec-inf", "bool", "str", "none", "3-places",
        "tiny", "too-large", "too-negative", "5000-digits", "huge-exponent"])
async def test_what_is_not_an_amount_is_refused(kind, bad, why):
    book = _book(kind)
    with pytest.raises(LedgerError, match=why):
        await book.post("k1", [Leg("bank", -5.5), Leg("alice", bad)], "", _ON)
    assert await book.posting("k1") is None


# ── a countable unit is what it was ─────────────────────────────────────────────────────────
@both
@pytest.mark.parametrize("bad", [5.5, 5.0, Decimal("5"), True, float("nan")], ids=repr)
async def test_a_countable_unit_still_moves_in_whole_units(kind, bad):
    book = _book(kind, countable=True)
    with pytest.raises(LedgerError, match="whole units"):
        await book.post("k1", [Leg("bank", -5), Leg("alice", bad)], "", _ON)


@both
async def test_a_countable_amount_is_an_int_all_the_way(kind):
    book = _book(kind, countable=True)
    await book.post("k1", _move(5), "", _ON)
    await book.post("k1", _move(5), "", _ON)
    values = [await book.balance("alice"), (await book.legs("alice"))[0].amount,
              (await book.posting("k1")).legs[1].amount]
    assert values == [5, 5, 5] and {type(v) for v in values} == {int}
    with pytest.raises(LedgerError, match="10\\*\\*12"):
        await book.post("k2", _move(10 ** 5000), "", _ON)
