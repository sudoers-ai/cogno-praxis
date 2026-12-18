"""Integration: the double-entry ledger (`AsyncPgLedger`) against a real Postgres.

What only a real database proves: two concurrent debits of one floored account serialised by the
advisory lock; the additive migration applied over a table that ALREADY holds R$ rows (they
become `unit='BRL'` with no rewrite), run twice; idempotency enforced by the primary key.

This suite is STRICTER than its cash-book neighbour: it does not auto-target a local database.
It runs ONLY when `COGNO_TEST_PG_DSN` is set to a database whose name contains 'test' — set it to
a disposable database and nothing else, because these tests DROP and recreate
`bookkeeper_transactions`. Without the variable the whole module skips.

Every account, unit and figure here is invented.
"""

from __future__ import annotations

import asyncio
import os

import pytest

psycopg = pytest.importorskip("psycopg")

from contextlib import asynccontextmanager  # noqa: E402

from tests.integration.conftest import names_a_test_database  # noqa: E402

DSN = (os.environ.get("COGNO_TEST_PG_DSN") or "").strip()
pytestmark = pytest.mark.skipif(
    not DSN or not names_a_test_database(DSN),
    reason="set COGNO_TEST_PG_DSN to a database whose name contains 'test' (these tests DROP TABLE)")

from cogno_praxis.bookkeeper import Leg, LedgerError                       # noqa: E402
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


def _ledger(scope: str) -> AsyncPgLedger:
    return AsyncPgLedger(_acquire, scope, unit=_UNIT)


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
