"""``PgBookkeeperStore`` — the Postgres adapter for the bookkeeper port.

Mirrors ``scheduler/stores/postgres.py``: sync psycopg, autocommit, an opaque ``scope`` column
(the tenant), and HASH(scope) partitioning on the transactional table (``DATA_MODEL`` pattern).
``clients`` is low-volume reference data (not partitioned). Every query filters by ``scope``.

The host points the vertical at this store by setting ``COGNO_BOOKKEEPER_DSN`` +
``COGNO_BOOKKEEPER_SCOPE`` (see ``server.py``).
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Optional

import psycopg

from cogno_praxis.authorship import caller_id, recorded_by
from cogno_praxis.bookkeeper.engine import LEG, resolve_date
from cogno_praxis.bookkeeper.ledger import (
    Leg,
    LedgerError,
    Posting,
    _cents,
    _same_posting,
    _stored_amount,
    check_legs,
)
from cogno_praxis.bookkeeper.store import Client, Transaction

# ── schema, as a list of idempotent statements run in order ─────────────────────────────────
#
# Every statement is additive and re-runnable, so applying the whole list twice (or against a
# table that already holds live R$ rows) is a no-op: the cash-book's existing rows keep their
# data and simply read as unit='BRL' with an empty account, by the column DEFAULTs — a constant
# DEFAULT is a metadata-only change in Postgres (no row rewrite). The two ADD COLUMNs come
# BEFORE the account index, so the column a row is indexed on exists first.
_DDL_CLIENTS = """CREATE TABLE IF NOT EXISTS bookkeeper_clients (
    scope text NOT NULL,
    client_id text NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (scope, client_id))"""

_DDL_TX = """CREATE TABLE IF NOT EXISTS bookkeeper_transactions (
    tx_id text NOT NULL,
    scope text NOT NULL,
    kind text NOT NULL,
    identity_id text NOT NULL DEFAULT '',
    description text NOT NULL DEFAULT '',
    amount numeric(14,2) NOT NULL,
    tx_date date NOT NULL,
    client_id text NOT NULL DEFAULT '',
    client_name text NOT NULL DEFAULT '',
    created_at text NOT NULL DEFAULT '',
    unit text NOT NULL DEFAULT 'BRL',
    account text NOT NULL DEFAULT '',
    PRIMARY KEY (scope, tx_id)
) PARTITION BY HASH (scope)"""

#: The migration for a table that predates the ledger: add the columns (DEFAULT first), then the
#: account index. ``IF NOT EXISTS`` on each makes a second run, or a run on a fresh table that
#: already has the columns, a no-op.
_DDL_ADD_UNIT = ("ALTER TABLE bookkeeper_transactions "
                 "ADD COLUMN IF NOT EXISTS unit text NOT NULL DEFAULT 'BRL'")
_DDL_ADD_ACCOUNT = ("ALTER TABLE bookkeeper_transactions "
                    "ADD COLUMN IF NOT EXISTS account text NOT NULL DEFAULT ''")
_DDL_INDEX_DATE = ("CREATE INDEX IF NOT EXISTS idx_bk_tx_scope_date "
                   "ON bookkeeper_transactions (scope, tx_date DESC)")
_DDL_INDEX_ACCOUNT = ("CREATE INDEX IF NOT EXISTS idx_bk_tx_scope_account "
                      "ON bookkeeper_transactions (scope, account)")


def _ddl_statements(partitions: int) -> list[str]:
    """The ordered, idempotent DDL: tables, partitions, the two added columns, then the indexes
    (the account index last, after the column it covers exists)."""
    stmts = [_DDL_CLIENTS, _DDL_TX]
    for k in range(partitions):
        stmts.append(
            f"CREATE TABLE IF NOT EXISTS bookkeeper_transactions_p{k} "  # nosec B608 — k is an int
            f"PARTITION OF bookkeeper_transactions "
            f"FOR VALUES WITH (MODULUS {partitions}, REMAINDER {k})")
    stmts += [_DDL_ADD_UNIT, _DDL_ADD_ACCOUNT, _DDL_INDEX_DATE, _DDL_INDEX_ACCOUNT]
    return stmts


def _ensure_schema(conn: "psycopg.Connection", partitions: int) -> None:
    for stmt in _ddl_statements(partitions):
        conn.execute(stmt)


def _tx(row: tuple) -> Transaction:
    return Transaction(tx_id=row[0], kind=row[1], identity_id=row[2], description=row[3],
                       amount=float(row[4]), tx_date=row[5].isoformat(),
                       client_id=row[6], client_name=row[7], created_at=row[8])


_TX_COLS = ("tx_id, kind, identity_id, description, amount, tx_date, client_id, client_name, "
            "created_at")


class PgBookkeeperStore:
    """Postgres-backed bookkeeper store, scoped to one tenant. Sync; autocommit."""

    def __init__(self, dsn: str, scope: str, *, partitions: int = 8) -> None:
        self._scope = scope
        self._conn = psycopg.connect(dsn, autocommit=True)
        _ensure_schema(self._conn, partitions)

    def close(self) -> None:
        self._conn.close()

    # clients
    def upsert_client(self, name: str) -> Client:
        row = self._conn.execute(
            "SELECT client_id, name FROM bookkeeper_clients WHERE scope = %s AND lower(name) = lower(%s)",
            (self._scope, name)).fetchone()
        if row:
            return Client(client_id=row[0], name=row[1])
        cid = uuid.uuid4().hex[:12]
        self._conn.execute(
            "INSERT INTO bookkeeper_clients (scope, client_id, name) VALUES (%s, %s, %s)",
            (self._scope, cid, name))
        return Client(client_id=cid, name=name)

    def list_clients(self) -> list[Client]:
        rows = self._conn.execute(
            "SELECT client_id, name FROM bookkeeper_clients WHERE scope = %s ORDER BY name",
            (self._scope,)).fetchall()
        return [Client(client_id=r[0], name=r[1]) for r in rows]

    # transactions
    def add(self, tx: Transaction) -> None:
        self._conn.execute(
            f"INSERT INTO bookkeeper_transactions (scope, {_TX_COLS}) "  # nosec B608 — fixed columns
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (self._scope, tx.tx_id, tx.kind, tx.identity_id, tx.description, tx.amount,
             tx.tx_date, tx.client_id, tx.client_name, tx.created_at))

    def get(self, tx_id: str) -> Optional[Transaction]:
        row = self._conn.execute(
            f"SELECT {_TX_COLS} FROM bookkeeper_transactions WHERE scope = %s AND tx_id = %s",  # nosec B608
            (self._scope, tx_id)).fetchone()
        return _tx(row) if row else None

    def remove(self, tx_id: str) -> None:
        self._conn.execute(
            "DELETE FROM bookkeeper_transactions WHERE scope = %s AND tx_id = %s",
            (self._scope, tx_id))

    def list(self, *, kind: Optional[str] = None, identity_id: Optional[str] = None,
             date_from: Optional[str] = None, date_to: Optional[str] = None) -> list[Transaction]:
        # Wall (b): the cash-book reads see only BRL income/outcome — a leg in the SAME table (and
        # even in the same scope) is invisible here. See store.InMemoryBookkeeperStore.list.
        if identity_id is not None and not caller_id(identity_id):
            return []                    # nobody's entries: a blank id is not the blank author
        sql = (f"SELECT {_TX_COLS} FROM bookkeeper_transactions "  # nosec B608 — fixed columns
               "WHERE scope = %s AND kind IN ('income', 'outcome') AND unit = 'BRL'")
        params: list = [self._scope]
        if kind is not None:
            sql += " AND kind = %s"
            params.append(kind)
        if identity_id is not None:
            # The table only narrows: a row whose author CONTAINS the id, so one stored with a blank
            # around it is among them. `recorded_by` decides, below, as it does in every store.
            sql += " AND strpos(identity_id, %s) > 0"
            params.append(caller_id(identity_id))
        if date_from is not None:
            sql += " AND tx_date >= %s"
            params.append(date_from)
        if date_to is not None:
            sql += " AND tx_date <= %s"
            params.append(date_to)
        sql += " ORDER BY tx_date DESC, created_at DESC"
        found = [_tx(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]
        if identity_id is None:
            return found
        return [t for t in found if recorded_by(t.identity_id, identity_id)]


# ── the double-entry ledger, async, over the host's pool ────────────────────────────────────
#
# The cash-book above is sync + autocommit because it runs in a short-lived MCP subprocess, one
# statement per turn. The ledger is the opposite shape: the host posts to it IN PROCESS, many
# postings per tick, each a read-then-write that must be atomic and serialised against a
# concurrent debit of the same account. So it is async over the host's connection pool — never a
# model-facing tool — and every posting is ONE transaction.
#
# ``_acquire`` is whatever yields an async connection as a context manager: a
# ``psycopg_pool.AsyncConnectionPool.connection`` bound method in production, or a lambda wrapping
# ``psycopg.AsyncConnection.connect`` in a test. The ledger depends on neither by name, so it
# imposes no pool library on the host.


def _escape_like(text: str) -> str:
    r"""Escape LIKE wildcards so a key is matched literally (``\`` is the escape char below)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AsyncPgLedger:
    """A :class:`cogno_praxis.bookkeeper.ledger.Ledger` over Postgres, async, one transaction per
    posting. Keeps the three rules — balanced legs, a key is a posting, an account floor — under a
    real race: the primary key ``(scope, tx_id)`` makes a repeated key idempotent, and a
    per-account ``pg_advisory_xact_lock`` serialises two debits of one floored account so they
    cannot both pass the floor.
    """

    def __init__(self, acquire: Any, scope: str, *, unit: str, countable: bool = True) -> None:
        self._acquire = acquire
        self._scope = scope
        self._unit = unit
        self._countable = countable

    async def ensure_schema(self, *, partitions: int = 8) -> None:
        """Run the idempotent DDL (tables, partitions, the added columns, the indexes). Safe on a
        table that already holds live R$ rows — see ``_ddl_statements``."""
        async with self._acquire() as conn:
            async with conn.transaction():
                for stmt in _ddl_statements(partitions):
                    await conn.execute(stmt)

    async def post(self, key: str, legs: "list[Leg]", memo: str = "", on: str = "", *,
                   floored: "Any" = ()) -> Posting:
        """Write a balanced posting under ``key``, idempotently, honouring account floors — the
        async twin of ``Ledger.post`` and the same refusals (``LedgerError``)."""
        if "#" in key:
            raise LedgerError(f"a posting key may not contain '#': {key!r}")
        legs = list(check_legs(legs, countable=self._countable))
        floored_set = set(floored)
        when = resolve_date(on, date.today())
        async with self._acquire() as conn:
            async with conn.transaction():
                existing = await self._legs_of_key(conn, key)
                if existing:
                    if _same_posting(existing, legs):
                        return Posting(key=key, unit=self._unit, memo=memo, on=when,
                                       legs=tuple(legs))
                    raise LedgerError(
                        f"key {key!r} is already posted with different legs; a key is one posting")
                debited_floored = sorted(
                    {leg.account for leg in legs if leg.amount < 0} & floored_set)
                for account in debited_floored:
                    await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                                       (f"{self._scope}/{self._unit}/{account}",))
                for account in debited_floored:
                    delta = sum(_cents(leg.amount) for leg in legs if leg.account == account)
                    if _cents(await self._balance(conn, account)) + delta < 0:
                        raise LedgerError(
                            f"account {account!r} would go below its floor of 0; nothing was posted")
                for i, leg in enumerate(legs):
                    await conn.execute(
                        "INSERT INTO bookkeeper_transactions "
                        "(scope, tx_id, kind, amount, tx_date, unit, account) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT (scope, tx_id) DO NOTHING",
                        (self._scope, f"{key}#{i}", LEG, leg.amount, when, self._unit,
                         leg.account))
        return Posting(key=key, unit=self._unit, memo=memo, on=when, legs=tuple(legs))

    async def balance(self, account: str) -> int:
        """The account's balance in this ledger's unit (0 if it has no legs)."""
        async with self._acquire() as conn:
            return await self._balance(conn, account)

    async def legs(self, account: str) -> "list[Leg]":
        """Every leg of an account in this ledger's unit and scope, as :class:`Leg` values — the
        async twin of ``Ledger.legs``."""
        async with self._acquire() as conn:
            rows = await (await conn.execute(
                "SELECT account, amount FROM bookkeeper_transactions "
                "WHERE scope = %s AND kind = %s AND unit = %s AND account = %s",
                (self._scope, LEG, self._unit, account))).fetchall()
        return [self._leg(r[0], r[1]) for r in rows]

    async def posting(self, key: str) -> "Optional[Posting]":
        """The posting written under ``key`` in this ledger's unit and scope, or ``None`` — the
        async twin of ``Ledger.posting``. Returns the same legs, in the order they were written,
        and the same ``on`` date. The write path stores no memo, so ``memo`` reads back blank;
        the legs and the date are what a host reads this for."""
        async with self._acquire() as conn:
            rows = await (await conn.execute(
                r"SELECT tx_id, account, amount, tx_date FROM bookkeeper_transactions "
                r"WHERE scope = %s AND kind = %s AND unit = %s AND tx_id LIKE %s ESCAPE '\'",
                (self._scope, LEG, self._unit, _escape_like(key) + "#%"))).fetchall()
        if not rows:
            return None
        rows = sorted(rows, key=lambda r: int(r[0].rsplit("#", 1)[1]))
        legs = tuple(self._leg(r[1], r[2]) for r in rows)
        when = rows[0][3]
        on = when.isoformat() if hasattr(when, "isoformat") else str(when)
        return Posting(key=key, unit=self._unit, memo="", on=on, legs=legs)

    async def _balance(self, conn: Any, account: str) -> int:
        row = await (await conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM bookkeeper_transactions "
            "WHERE scope = %s AND kind = %s AND unit = %s AND account = %s",
            (self._scope, LEG, self._unit, account))).fetchone()
        return _stored_amount(row[0], countable=self._countable)

    def _leg(self, account: str, amount: Any) -> Leg:
        return Leg(account=account, amount=_stored_amount(amount, countable=self._countable))

    async def _legs_of_key(self, conn: Any, key: str) -> "list[Leg]":
        rows = await (await conn.execute(
            r"SELECT account, amount FROM bookkeeper_transactions "
            r"WHERE scope = %s AND kind = %s AND unit = %s AND tx_id LIKE %s ESCAPE '\'",
            (self._scope, LEG, self._unit, _escape_like(key) + "#%"))).fetchall()
        return [self._leg(r[0], r[1]) for r in rows]
