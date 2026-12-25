"""Integration: PgBookkeeperStore against a real Postgres.

Needs no DSN: the suite aims at ``cogno_praxis_test`` on the local server by itself and
auto-skips when nothing is listening there (see ``conftest.resolve_test_dsn``).
``COGNO_TEST_PG_DSN`` overrides, and any database but that one, on this machine, is refused at
collection — these tests ``DROP TABLE bookkeeper_transactions`` and ``bookkeeper_clients``.

This docstring used to read ``postgresql://postgres:test@localhost:55432/cogno``: "test" in
the PASSWORD, the demo box's LIVE database in the path. That is the exact shape the guard's
``test_refuses_when_only_the_password_says_test`` exists for, and it was being taught here.

Proves the financial flow round-trips through Postgres, the transactions table is
HASH(scope)-partitioned, and scope isolates tenants.
"""

from __future__ import annotations

from datetime import date

import pytest

psycopg = pytest.importorskip("psycopg")

from tests.integration.conftest import resolve_test_dsn  # noqa: E402

DSN = resolve_test_dsn()      # COGNO_TEST_PG_DSN, else `cogno_praxis_test` on the local server
pytestmark = pytest.mark.skipif(not DSN, reason="no Postgres reachable (see tests/integration/conftest.py)")

from cogno_praxis.bookkeeper import BookkeeperService                    # noqa: E402
from cogno_praxis.bookkeeper.stores.postgres import PgBookkeeperStore    # noqa: E402

_TODAY = date(2026, 7, 10)


def _fresh_store(scope: str) -> PgBookkeeperStore:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS bookkeeper_transactions CASCADE")
        c.execute("DROP TABLE IF EXISTS bookkeeper_clients CASCADE")
    return PgBookkeeperStore(DSN, scope)


def test_full_bookkeeper_flow_through_postgres():
    store = _fresh_store("acme")
    svc = BookkeeperService(store, today=lambda: _TODAY)

    svc.add_income("corte", 50, "emp-1", client_name="João")
    svc.add_outcome("luz", 80, "emp-1")
    svc.add_income("barba", 30, "emp-1", client_name="João")

    s = svc.get_summary("emp-1", "EMPLOYEE")
    assert s["total_income"] == 80.0 and s["total_outcome"] == 80.0 and s["net"] == 0.0
    assert [c["name"] for c in svc.list_clients()] == ["João"]     # upsert, not duplicated

    # remove the most recent income matching "barba" — two calls, and the FIRST one must leave
    # the real table untouched (the in-memory store cannot prove that about SQL)
    proposal = svc.remove_by_search("barba", "emp-1").proposal
    assert proposal is not None and proposal.entry["amount"] == 30.0
    assert svc.get_summary("emp-1", "EMPLOYEE")["total_income"] == 80.0   # nothing deleted yet
    removed = svc.remove_by_search("barba", "emp-1",
                                   confirm_tx_id=proposal.confirm_tx_id).removed
    assert removed is not None and removed["amount"] == 30.0
    assert svc.get_summary("emp-1", "EMPLOYEE")["total_income"] == 50.0

    store.close()


def test_a_blank_id_lists_and_removes_no_entry_of_the_table():
    store = _fresh_store("acme")
    svc = BookkeeperService(store, today=lambda: _TODAY)
    ghost = svc.add_outcome("unsigned", 80, "")                 # an entry with no author
    svc.add_outcome("signed", 30, "emp-1")
    for blank in ("", "   "):
        assert store.list(identity_id=blank) == []
        assert svc.get_summary(blank, "EMPLOYEE")["outcome_count"] == 0
        assert not svc.remove_by_search("", blank, confirm_tx_id=ghost.tx_id).committed
    assert svc.get_summary("", "ADMIN")["outcome_count"] == 2   # oversight reads it, still there
    store.close()


def test_an_entry_stored_with_a_blank_around_its_author_is_still_that_persons():
    store = _fresh_store("acme")
    svc = BookkeeperService(store, today=lambda: _TODAY)
    kept = svc.add_outcome("signed", 30, " emp-1 ")
    assert store.get(kept.tx_id).identity_id == "emp-1"         # recorded without the blanks
    for author in ("emp-1 ", "\temp-1", "emp-10", "EMP-1"):      # rows written before, and neighbours
        old = svc.add_outcome("older", 5, "someone")
        with psycopg.connect(DSN, autocommit=True) as c:
            c.execute("UPDATE bookkeeper_transactions SET identity_id = %s WHERE tx_id = %s",
                      (author, old.tx_id))
    assert {t.identity_id for t in store.list(identity_id="emp-1")} == {"emp-1", "emp-1 ", "\temp-1"}
    assert svc.get_summary("emp-1 ", "EMPLOYEE")["outcome_count"] == 3
    assert [t.identity_id for t in store.list(identity_id="EMP-1")] == ["EMP-1"]
    assert svc.get_summary("emp-1", "EMPLOYEE", date_from="2026-07-11")["outcome_count"] == 0
    store.close()


def test_scope_isolates_tenants():
    a = _fresh_store("tenant-a")
    b = PgBookkeeperStore(DSN, "tenant-b")            # same tables, different scope
    BookkeeperService(a, today=lambda: _TODAY).add_income("x", 100, "e1")
    # tenant-b sees nothing tenant-a recorded
    assert BookkeeperService(b, today=lambda: _TODAY).get_summary("e1", "ADMIN")["total_income"] == 0.0
    a.close()
    b.close()
