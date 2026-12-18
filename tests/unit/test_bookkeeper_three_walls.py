"""The three walls that keep one book out of another.

The cash-book answers a business's income and expenses in R$. The double-entry ledger records a
DIFFERENT unit against named accounts. They may share one table, so three independent walls keep
a cash-book read from ever seeing a leg:

* **(a) scope** — a book is one opaque scope and every query is `scope = <this one>` (equality),
  so a ledger in another scope is simply not in the cash-book's rows;
* **(b) unit/kind** — the cash-book reads take only `kind in (income, outcome)` and `unit = BRL`,
  so a leg planted in the SAME scope, in another unit, is still invisible to them;
* **(c) path** — the model-facing MCP server exposes the cash-book only; the ledger has no tool
  and is reached in process, so no model turn can post a leg or name the ledger's scope.

Each wall has its own test below. Every name and figure is invented.
"""

from __future__ import annotations

from datetime import date

from cogno_praxis.bookkeeper import (
    INCOME,
    LEG,
    BookkeeperService,
    InMemoryBookkeeperStore,
    Ledger,
    Leg,
    Transaction,
)
from cogno_praxis.bookkeeper.server import build_server

_TODAY = date(2026, 7, 10)


def _cash_book(store: InMemoryBookkeeperStore) -> BookkeeperService:
    svc = BookkeeperService(store, today=lambda: _TODAY)
    svc.add_income("corte", 50, "e1", client_name="Alpha")
    svc.add_outcome("luz", 80, "e1")
    return svc


def _rs_view(svc: BookkeeperService) -> tuple:
    """The three cash-book reads, as one comparable value."""
    summary = svc.get_summary("e1", "ADMIN")
    return (summary["total_income"], summary["total_outcome"], summary["net"],
            summary["income_count"], summary["outcome_count"],
            tuple(t["tx_id"] for t in svc.search("", "e1", "ADMIN")),
            svc.remove_by_search("corte", "e1").needs_confirmation)


# ── wall (a): scope ─────────────────────────────────────────────────────────────────────────
def test_a_ledger_in_another_scope_is_invisible_to_the_cash_book():
    rs_store = InMemoryBookkeeperStore()           # the R$ book — scope "T"
    svc = _cash_book(rs_store)
    before = _rs_view(svc)

    other = InMemoryBookkeeperStore()              # a token book — a sub-scope of "T"
    led = Ledger(other, unit="TOKEN", today=lambda: _TODAY)
    led.post("credit:evt-1", [Leg("mint", -1000), Leg("alice", 1000)], "credit", "2026-07-10")

    assert _rs_view(svc) == before                 # the other scope changed nothing here
    assert led.balance("alice") == 1000            # and the ledger is unaffected by the R$ book


# ── wall (b): unit/kind ─────────────────────────────────────────────────────────────────────
def test_a_leg_planted_in_the_cash_books_own_scope_is_invisible():
    store = InMemoryBookkeeperStore()
    svc = _cash_book(store)
    before = _rs_view(svc)

    # An ADVERSARIAL leg, right in the R$ scope, in the token unit. The scope wall does not
    # catch it; the unit/kind wall must.
    store.add_leg(Transaction(tx_id="adv#0", kind=LEG, identity_id="e1", description="x",
                              amount=999, tx_date="2026-07-10", unit="TOKEN", account="alice"))
    # And a real ledger sharing THIS store writes its legs here too.
    led = Ledger(store, unit="TOKEN", today=lambda: _TODAY)
    led.post("credit:evt-1", [Leg("mint", -1000), Leg("alice", 1000)], "credit", "2026-07-10")

    assert _rs_view(svc) == before                 # summary, search and removal all unchanged
    assert led.balance("alice") == 1999            # the ledger sees its own legs and the planted one


def test_the_cash_book_filter_is_both_kind_and_unit():
    store = InMemoryBookkeeperStore()
    # a row that is a cash-book kind but a foreign unit, and one that is BRL but a leg: neither
    # is a cash-book row, so list() returns neither.
    store.add(Transaction(tx_id="a", kind=INCOME, identity_id="e1", description="foreign unit",
                          amount=10, tx_date="2026-07-10", unit="TOKEN"))
    store.add_leg(Transaction(tx_id="b#0", kind=LEG, identity_id="e1", description="brl leg",
                              amount=10, tx_date="2026-07-10", unit="BRL", account="x"))
    assert store.list() == []


# ── wall (c): path ──────────────────────────────────────────────────────────────────────────
async def test_the_model_facing_server_exposes_no_ledger_tool():
    tools = {t.name for t in await build_server().list_tools()}
    # the cash-book tools are there; nothing that posts or reads the double-entry ledger is
    assert "add_income" in tools and "get_summary" in tools
    assert not (tools & {"post", "balance", "legs", "ledger", "post_leg", "ledger_post"})
    for name in tools:
        assert "ledger" not in name and "leg" not in name


def test_the_server_module_does_not_wire_the_ledger():
    import inspect

    from cogno_praxis.bookkeeper import server

    src = inspect.getsource(server)
    assert "Ledger" not in src and "AsyncPgLedger" not in src, (
        "the ledger is in-process only; the model-facing server must not reach it")
