"""Every public door of the bookkeeper treats a caller with no identity as the author of nothing.

The entries of a book carry who recorded them, and that column can be blank. A caller can arrive
blank too, when the host has no id for them. Matching blank to blank would hand such a caller every
entry whose author was never recorded, to read and to delete; and ``None``, which the store port
reads as "no filter", would hand over everybody's.

The doors are ENUMERATED from the service, not listed: a public method either takes an
``identity_id``, and is then called here with a blank one, or stands in ``_ASKS_NOBODY``, the closed
list of the doors that are not about anybody's entries. A new door is in one of the two or this
file fails. The other half matters as much: the same doors, called by somebody, still answer.
"""

from __future__ import annotations

import inspect
from datetime import date
from typing import Any

import pytest

from cogno_praxis.bookkeeper import (
    INCOME,
    OUTCOME,
    BookkeeperError,
    BookkeeperService,
    BookkeeperStore,
    InMemoryBookkeeperStore,
    Transaction,
)
from cogno_praxis.bookkeeper.server import build_server

BLANKS = ["", "   ", "\t\n", None]
#: Every role that is not an oversight one, a missing and an unknown one included.
SCOPED_ROLES = ["", None, "EMPLOYEE", "GUEST", "SOMETHING_NEW"]

#: The doors that take no caller, and why each may: the client list is the business's reference
#: data, and the two notes are constants.
_ASKS_NOBODY = {"list_clients", "usage_note", "help_note"}

#: What a door is called with, by parameter name. The query matches every entry, and the removal
#: is already confirmed for an entry with no author: the widest call there is.
_ARGUMENTS: "dict[str, Any]" = {
    "query": "", "confirm_tx_id": "ghost-out", "date_from": "", "date_to": "",
    "description": "new entry", "amount": 5, "client_name": "", "tx_date": "",
}

#: The entries in the book before any call. Two have no author, one a whitespace one.
_SEEDED = {
    "ghost-in": ("", INCOME, "quartz lantern"),
    "ghost-out": ("", OUTCOME, "velvet compass"),
    "space-out": ("   ", OUTCOME, "copper thimble"),
    "emp-in": ("emp-1", INCOME, "amber whistle"),
    "emp-out": ("emp-1", OUTCOME, "walnut anchor"),
}


class _HostStore(InMemoryBookkeeperStore):
    """A store of the host's own that filters as a plain table does: ``author = <the id given>``.

    The service answers for the rule by itself, whatever is under the port."""

    def list(self, *, identity_id=None, **filters):  # type: ignore[no-untyped-def, override]
        rows = super().list(**filters)
        return rows if identity_id is None else [t for t in rows if t.identity_id == identity_id]


def _book(store_type: "type[InMemoryBookkeeperStore]" = InMemoryBookkeeperStore,
          ) -> "tuple[BookkeeperService, InMemoryBookkeeperStore]":
    store = store_type()
    for tx_id, (author, kind, description) in _SEEDED.items():
        store.add(Transaction(tx_id=tx_id, kind=kind, identity_id=author, description=description,
                              amount=31.0, tx_date="2026-07-01", created_at=tx_id))
    return BookkeeperService(store, today=lambda: date(2026, 7, 10)), store


def _doors() -> "dict[str, inspect.Signature]":
    return {name: inspect.signature(getattr(BookkeeperService, name))
            for name in dir(BookkeeperService)
            if not name.startswith("_") and callable(getattr(BookkeeperService, name))}


def _asking() -> "list[str]":
    return sorted(n for n, sig in _doors().items() if "identity_id" in sig.parameters)


def _call(svc: BookkeeperService, door: str, identity_id: object, role: object) -> object:
    given = {**_ARGUMENTS, "identity_id": identity_id, "role": role}
    names = [p for p in _doors()[door].parameters if p != "self"]
    missing = [p for p in names if p not in given]
    assert not missing, f"{door} takes {missing}: say in _ARGUMENTS what to call it with"
    return getattr(svc, door)(**{p: given[p] for p in names})


def _descriptions(answer: object) -> "set[str]":
    return {d for _, _, d in _SEEDED.values() if d in repr(answer)}


# ── the enumeration ─────────────────────────────────────────────────────────────────────────
def test_every_public_door_asks_who_is_calling_or_is_on_the_closed_list():
    doors = set(_doors())
    assert {"get_summary", "search", "remove_by_search"} <= set(_asking()), "the scan lost a door"
    assert doors - set(_asking()) == _ASKS_NOBODY, (
        "a public method of the service takes no `identity_id`: scope it to the caller, or add it "
        "to _ASKS_NOBODY with the reason it is nobody's entry it answers about")


# ── the refusal ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("store_type", [InMemoryBookkeeperStore, _HostStore])
@pytest.mark.parametrize("role", SCOPED_ROLES)
@pytest.mark.parametrize("blank", BLANKS)
@pytest.mark.parametrize("door", _asking())
def test_a_blank_caller_reads_nothing_and_removes_nothing(door, blank, role, store_type):
    svc, store = _book(store_type)
    try:
        answer = _call(svc, door, blank, role)
    except BookkeeperError:
        answer = None                                       # a refusal in words is a refusal
    assert _descriptions(answer) == set(), f"{door} showed a blank caller entries of the book"
    assert set(_SEEDED) <= set(store.txs), f"{door} deleted an entry for a blank caller"


@pytest.mark.parametrize("blank", BLANKS)
def test_the_totals_of_a_blank_caller_count_no_entry(blank):
    svc, _ = _book()
    s = svc.get_summary(blank, "EMPLOYEE")
    assert (s["total_income"], s["total_outcome"], s["income_count"], s["outcome_count"]) \
        == (0, 0, 0, 0)


@pytest.mark.parametrize("blank", BLANKS)
def test_what_a_blank_caller_records_has_no_author(blank):
    svc, _ = _book()
    tx = svc.add_income("new entry", 5, blank)
    assert tx.identity_id == ""
    assert svc.search("new entry", blank, "") == []


# ── the inverse: somebody is still answered ─────────────────────────────────────────────────
def test_somebody_reads_their_own_entries_and_only_those():
    for door in _asking():
        if "role" in _doors()[door].parameters:
            svc, _ = _book()
            assert _descriptions(_call(svc, door, "emp-1", "EMPLOYEE")) \
                == {"amber whistle", "walnut anchor"}, door


def test_oversight_reads_the_whole_book_the_entries_with_no_author_included():
    for door in _asking():
        if "role" in _doors()[door].parameters:
            for who in ("boss-1", "", None):               # the role reads the book, not the id
                svc, _ = _book()
                assert _descriptions(_call(svc, door, who, "SUPERVISOR")) \
                    == {d for _, _, d in _SEEDED.values()}, door


def test_somebody_removes_their_own_entry():
    svc, store = _book()
    assert svc.remove_by_search("walnut", "emp-1", confirm_tx_id="emp-out").committed
    assert set(store.txs) == set(_SEEDED) - {"emp-out"}


@pytest.mark.parametrize("record", ["add_income", "add_outcome"])
def test_an_id_is_recorded_without_the_blanks_around_it(record):
    svc, store = _book()
    tx = getattr(svc, record)("paper boat", 9, " emp-1 ")
    assert store.txs[tx.tx_id].identity_id == "emp-1"
    assert [t["description"] for t in svc.search("paper", "emp-1", "EMPLOYEE")] == ["paper boat"]


@pytest.mark.parametrize("caller", ["emp-1", "emp-1 ", " emp-1"])
def test_an_entry_stored_with_a_blank_around_its_author_is_still_that_persons(caller):
    svc, store = _book()
    store.add(Transaction(tx_id="old", kind=OUTCOME, identity_id="emp-1 ", description="tin kite",
                          amount=7.0, tx_date="2026-07-02", created_at="z"))
    assert [t["tx_id"] for t in svc.search("tin kite", caller, "EMPLOYEE")] == ["old"]
    assert svc.get_summary(caller, "EMPLOYEE")["outcome_count"] == 2
    assert svc.remove_by_search("tin kite", caller, confirm_tx_id="old").committed
    assert "old" not in store.txs


def test_ids_that_differ_in_case_are_two_people():
    svc, store = _book()
    assert _descriptions(svc.search("", "EMP-1", "EMPLOYEE")) == set()
    svc.add_outcome("glass acorn", 4, "EMP-1")
    assert [t["description"] for t in svc.search("glass", "EMP-1", "EMPLOYEE")] == ["glass acorn"]
    assert svc.search("glass", "emp-1", "EMPLOYEE") == []
    assert not svc.remove_by_search("walnut", "EMP-1", confirm_tx_id="emp-out").committed
    assert "emp-out" in store.txs


# ── the dates of a read narrow it, and never widen it ───────────────────────────────────────
@pytest.mark.parametrize("dates, counted", [
    ({}, (2, 3)), ({"date_from": "2026-07-02"}, (1, 1)), ({"date_to": "2026-07-01"}, (1, 2)),
    ({"date_from": "2026-07-01", "date_to": "2026-07-01"}, (1, 2)),
    ({"date_from": "2026-08-01"}, (0, 0))], ids=["all", "from", "to", "one day", "none"])
def test_a_summary_between_dates_counts_the_callers_entries_of_those_days(dates, counted):
    svc, store = _book()
    for tx_id, author, kind, day in (("in-2", "emp-1", INCOME, "2026-07-02"),
                                     ("out-1", "emp-1 ", OUTCOME, "2026-07-01"),
                                     ("out-2", "emp-1", OUTCOME, "2026-07-02"),
                                     ("ghost-2", "", OUTCOME, "2026-07-02"),
                                     ("other-2", "emp-2", INCOME, "2026-07-02")):
        store.add(Transaction(tx_id=tx_id, kind=kind, identity_id=author, description=tx_id,
                              amount=2.0, tx_date=day, created_at=tx_id))
    mine = svc.get_summary("emp-1", "EMPLOYEE", **dates)
    assert (mine["income_count"], mine["outcome_count"]) == counted
    for blank in BLANKS:
        nobody = svc.get_summary(blank, "EMPLOYEE", **dates)
        assert (nobody["income_count"], nobody["outcome_count"]) == (0, 0)
        assert (nobody["total_income"], nobody["total_outcome"]) == (0, 0)


# ── the stores ──────────────────────────────────────────────────────────────────────────────
class _Connection:
    """Answers the rows it was given and remembers what it was asked."""

    def __init__(self) -> None:
        self.asked: "list[tuple[str, tuple]]" = []
        self.rows: "list[tuple]" = []

    def execute(self, sql: str, params: tuple = ()) -> "_Connection":
        self.asked.append((sql, params))
        return self

    def fetchall(self) -> list:
        return self.rows


def _postgres() -> "tuple[Any, _Connection]":
    from cogno_praxis.bookkeeper.stores.postgres import PgBookkeeperStore

    store = object.__new__(PgBookkeeperStore)              # no connection is opened
    conn = _Connection()
    store._scope, store._conn = "acme", conn
    return store, conn


def test_the_list_is_the_only_door_of_the_port_that_takes_a_caller():
    taking = {name for name, fn in inspect.getmembers(BookkeeperStore, inspect.isfunction)
              if "identity_id" in inspect.signature(fn).parameters}
    assert taking == {"list"}


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_the_stores_list_nothing_for_a_blank_id(blank):
    _, store = _book()
    assert store.list(identity_id=blank) == []
    postgres, conn = _postgres()
    assert postgres.list(identity_id=blank) == []
    assert conn.asked == [], "the table was asked for the rows of a blank author"


def test_the_stores_read_no_filter_and_an_id_as_before():
    _, store = _book()
    assert {t.tx_id for t in store.list()} == set(_SEEDED)
    assert {t.tx_id for t in store.list(identity_id="emp-1")} == {"emp-in", "emp-out"}
    postgres, conn = _postgres()
    postgres.list()
    postgres.list(identity_id="emp-1")
    (everything, scope_only), (scoped, params) = conn.asked
    assert "identity_id," in everything and "(identity_id" not in everything
    assert scope_only == ("acme",)
    assert "strpos(identity_id, %s) > 0" in scoped and params == ("acme", "emp-1")


def test_the_postgres_store_answers_the_rows_of_that_person_and_no_others():
    """The table narrows by containment, so what it hands back holds other people too."""
    postgres, conn = _postgres()
    conn.rows = [(f"tx-{i}", OUTCOME, author, "x", 1, date(2026, 7, 1), "", "", "")
                 for i, author in enumerate(["emp-1", "emp-1 ", "emp-10", "EMP-1", "temp-1", ""])]
    assert [t.identity_id for t in postgres.list(identity_id=" emp-1")] == ["emp-1", "emp-1 "]
    assert conn.asked[-1][1] == ("acme", "emp-1")
    assert len(postgres.list()) == 6                        # no filter: every row, as before


# ── the tools ───────────────────────────────────────────────────────────────────────────────
async def test_the_tools_called_with_no_identity_show_no_entry():
    svc, store = _book()
    mcp = build_server(svc)
    for tool, arguments in (("get_summary", {}), ("search", {"query": ""})):
        assert _descriptions(await mcp.call_tool(tool, arguments)) == set(), tool
    with pytest.raises(Exception, match="nothing removed"):
        await mcp.call_tool("remove_by_search", {"query": "", "confirm_tx_id": "ghost-out"})
    assert set(store.txs) == set(_SEEDED)
