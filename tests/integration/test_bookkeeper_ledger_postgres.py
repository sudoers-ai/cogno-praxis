"""Integration: the double-entry ledger (`AsyncPgLedger`) against a real Postgres.

What only a real database proves: two concurrent debits of one floored account serialised by the
advisory lock; the additive migration applied over a table that ALREADY holds R$ rows (they
become `unit='BRL'` with no rewrite), run twice; idempotency enforced by the primary key.

This suite is STRICTER than its cash-book neighbour: it does not auto-target a local database.
It runs ONLY when `COGNO_TEST_PG_DSN` is set to `cogno_praxis_test` on this machine — a disposable
database, because these tests DROP and recreate `bookkeeper_transactions` — as
`conftest.why_refused` reads it. Without the variable the whole module skips.

Every account, unit and figure here is invented.
"""

from __future__ import annotations

import asyncio
import os
from datetime import date

import pytest

psycopg = pytest.importorskip("psycopg")

from contextlib import asynccontextmanager  # noqa: E402

from tests.integration.conftest import names_a_test_database  # noqa: E402

DSN = (os.environ.get("COGNO_TEST_PG_DSN") or "").strip()
pytestmark = pytest.mark.skipif(
    not DSN or not names_a_test_database(DSN),
    reason="set COGNO_TEST_PG_DSN to cogno_praxis_test on this machine (these tests DROP TABLE)")

from cogno_praxis.bookkeeper import (                                      # noqa: E402
    InMemoryBookkeeperStore,
    Ledger,
    Leg,
    LedgerError,
)
from cogno_praxis.bookkeeper.stores.postgres import AsyncPgLedger          # noqa: E402

_UNIT = "TOKEN"
_ON = "2026-07-10"


@asynccontextmanager
async def _acquire():
    conn = await psycopg.AsyncConnection.connect(DSN)
    try:
        yield conn
    finally:
        await conn.close()


async def _drop() -> None:
    async with _acquire() as conn:
        await conn.set_autocommit(True)
        await conn.execute("DROP TABLE IF EXISTS bookkeeper_transactions CASCADE")
        await conn.execute("DROP TABLE IF EXISTS bookkeeper_clients CASCADE")


def _ledger(scope: str, *, unit: str = _UNIT, countable: bool = True) -> AsyncPgLedger:
    return AsyncPgLedger(_acquire, scope, unit=unit, countable=countable)


async def test_a_posting_round_trips_and_a_repeated_key_is_idempotent():
    await _drop()
    led = _ledger("acme")
    await led.ensure_schema(partitions=4)

    await led.post("credit:evt-1", [Leg("mint", -1000), Leg("alice", 1000)], "credit", _ON)
    assert await led.balance("alice") == 1000
    assert await led.balance("mint") == -1000

    # the SAME key again writes nothing new — the PK (scope, tx_id) makes it idempotent
    await led.post("credit:evt-1", [Leg("alice", 1000), Leg("mint", -1000)], "credit", _ON)
    assert await led.balance("alice") == 1000

    # the same key with DIFFERENT legs is refused
    with pytest.raises(LedgerError, match="different legs"):
        await led.post("credit:evt-1", [Leg("mint", -9), Leg("alice", 9)], "credit", _ON)
    assert await led.balance("alice") == 1000


async def test_a_fraction_round_trips_through_the_real_column():
    # The unit file runs these cases over a connection that answers as the column does; this is the
    # column itself: `numeric(14,2)`, sent a float and read back as a Decimal.
    await _drop()
    led = _ledger("acme", unit="HOUR", countable=False)
    await led.ensure_schema(partitions=4)
    for i, amount in enumerate((5.5, 5.1, 0.07, 1234.56, 999_999_999_999.99)):
        legs = [Leg("bank", -amount), Leg(f"alice-{i}", amount)]
        await led.post(f"k{i}", legs, "", _ON)
        await led.post(f"k{i}", list(reversed(legs)), "", _ON)      # the same posting, not another
        posted = await led.posting(f"k{i}")
        assert posted is not None and list(posted.legs) == legs
        assert await led.balance(f"alice-{i}") == amount
    with pytest.raises(LedgerError, match="different legs"):
        await led.post("k0", [Leg("bank", -5.51), Leg("alice-0", 5.51)], "", _ON)


async def test_two_concurrent_debits_cannot_both_pass_the_floor():
    await _drop()
    led = _ledger("race")
    await led.ensure_schema(partitions=4)
    await led.post("seed", [Leg("mint", -1000), Leg("alice", 1000)], "seed", _ON)

    async def debit(key: str):
        return await led.post(key, [Leg("alice", -1000), Leg("shop", 1000)], "spend", _ON,
                              floored={"alice"})

    # both try to take alice's whole balance at once; the per-account advisory lock serialises
    # them, so exactly one commits and the other sees the floor.
    results = await asyncio.gather(debit("spend:a"), debit("spend:b"), return_exceptions=True)
    ok = [r for r in results if not isinstance(r, Exception)]
    refused = [r for r in results if isinstance(r, LedgerError)]
    assert len(ok) == 1 and len(refused) == 1
    assert await led.balance("alice") == 0        # never -1000
    assert await led.balance("shop") == 1000


async def test_the_migration_is_additive_over_a_table_with_existing_cash_book_rows():
    await _drop()
    # Build the PRE-ledger table: bookkeeper_transactions WITHOUT unit/account, with one R$ row.
    async with _acquire() as conn:
        await conn.set_autocommit(True)
        await conn.execute(
            """CREATE TABLE bookkeeper_transactions (
                   tx_id text NOT NULL, scope text NOT NULL, kind text NOT NULL,
                   identity_id text NOT NULL DEFAULT '', description text NOT NULL DEFAULT '',
                   amount numeric(14,2) NOT NULL, tx_date date NOT NULL,
                   client_id text NOT NULL DEFAULT '', client_name text NOT NULL DEFAULT '',
                   created_at text NOT NULL DEFAULT '',
                   PRIMARY KEY (scope, tx_id)) PARTITION BY HASH (scope)""")
        for k in range(4):
            await conn.execute(
                f"CREATE TABLE bookkeeper_transactions_p{k} PARTITION OF bookkeeper_transactions "
                f"FOR VALUES WITH (MODULUS 4, REMAINDER {k})")
        await conn.execute(
            "INSERT INTO bookkeeper_transactions (scope, tx_id, kind, amount, tx_date) "
            "VALUES ('acme', 'old-1', 'income', 50.00, '2026-07-01')")

    led = _ledger("acme")
    # applying the migration TWICE is a no-op the second time
    await led.ensure_schema(partitions=4)
    await led.ensure_schema(partitions=4)

    async with _acquire() as conn:
        # the pre-existing R$ row now reads as unit='BRL' with an empty account — no rewrite
        row = await (await conn.execute(
            "SELECT unit, account FROM bookkeeper_transactions WHERE tx_id = 'old-1'")).fetchone()
        assert row == ("BRL", "")
        # and the account index exists
        idx = await (await conn.execute(
            "SELECT 1 FROM pg_indexes WHERE indexname = 'idx_bk_tx_scope_account'")).fetchone()
        assert idx is not None

    # the ledger works over the migrated table, and the old R$ row is not a leg of any account
    await led.post("credit:evt-1", [Leg("mint", -5), Leg("alice", 5)], "credit", _ON)
    assert await led.balance("alice") == 5


# ── read a posting / an account by key, and the twins agree ─────────────────────────────────
async def test_posting_of_an_unwritten_key_is_none():
    await _drop()
    led = _ledger("read")
    await led.ensure_schema(partitions=4)
    assert await led.posting("credit:evt-1") is None


async def test_posting_returns_the_same_legs_in_write_order_and_the_same_date():
    await _drop()
    led = _ledger("read")
    await led.ensure_schema(partitions=4)
    legs = [Leg("mint", -5), Leg("alice", 5)]
    await led.post("credit:evt-1", legs, "credit", _ON)
    got = await led.posting("credit:evt-1")
    assert got is not None
    assert list(got.legs) == legs      # same legs, in write order
    assert got.on == _ON
    assert got.unit == _UNIT


async def test_legs_of_an_account_only_this_unit_and_scope():
    await _drop()
    led = _ledger("read")
    other = AsyncPgLedger(_acquire, "read", unit="POINT")   # same scope, another unit
    await led.ensure_schema(partitions=4)
    await led.post("credit:evt-1", [Leg("mint", -5), Leg("alice", 5)], "credit", _ON)
    await other.post("credit:evt-1", [Leg("mint", -9), Leg("alice", 9)], "credit", _ON)
    alice = await led.legs("alice")
    assert alice == [Leg("alice", 5)]                       # the POINT leg is not in this unit


async def test_the_twins_agree_on_posting_and_legs_over_the_same_sequence():
    """The sync `Ledger` (in memory) and `AsyncPgLedger` (Postgres), posted the SAME sequence,
    read back the same legs and the same `on` from `posting`/`legs` — memo aside, which the async
    write path does not store."""
    await _drop()
    sync = Ledger(InMemoryBookkeeperStore(), unit=_UNIT, today=lambda: date(2026, 7, 10))
    apg = _ledger("twins")
    await apg.ensure_schema(partitions=4)

    sequence = [
        ("mint:1", [Leg("mint", -30), Leg("alice", 30)], "2026-07-10"),
        ("spend:1", [Leg("alice", -5), Leg("shop", 5)], "2026-07-11"),
        ("mint:1", [Leg("mint", -30), Leg("alice", 30)], "2026-07-10"),  # repeat: a no-op
    ]
    for key, legs, on in sequence:
        sync.post(key, legs, "memo", on)
        await apg.post(key, legs, "memo", on)

    for key, legs, on in sequence[:2]:
        s, a = sync.posting(key), await apg.posting(key)
        assert s is not None and a is not None
        assert list(s.legs) == list(a.legs) == legs
        assert s.on == a.on == on

    for account in ("mint", "alice", "shop"):
        assert sync.legs(account) == await apg.legs(account)
    assert sync.posting("never") is None
    assert await apg.posting("never") is None
