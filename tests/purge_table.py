"""The deletion of one person from an agenda, as one table every store answers.

``tests/unit/test_a_purge_reaches_every_spelling_of_an_id.py`` runs it on the in-memory store and on
the SQL of the Postgres one, and ``tests/integration/test_postgres_store.py`` on a real server. A row
that survives a deletion is silent, so each case says which rows go and the check reads all the
others, in the company that asked and in its neighbour.

Every id and name here is invented.
"""

from __future__ import annotations

from typing import Any

from cogno_praxis.scheduler.store import CONFIRMED, Appointment, Host

#: One id, as a host may ask for it and as a row may have stored it.
SPELLINGS = ("g-1", " g-1", "g-1 ", "  g-1  ", "\tg-1\n")
BLANKS = ("", "   ", "\t\n", None)

_THEIRS = frozenset({"their agenda", "their older agenda", "their booking", "their older booking"})
#: ``(stored, asked, the appointments that go)``.
CASES: "list[tuple[str, Any, frozenset[str]]]" = [
    *((stored, asked, _THEIRS) for stored in SPELLINGS for asked in SPELLINGS),
    # nobody is the owner of nothing: neither the rows with no owner nor anybody else's
    *((stored, blank, frozenset()) for stored in ("g-1", "g-1 ") for blank in BLANKS),
    # an id is taken whole, and only the blanks AROUND it are left out
    ("g-1 ", "g-10", frozenset({"longer id"})),
    ("g-1 ", "G-1", frozenset({"other case"})),
    ("g-1 ", "g -1", frozenset({"blank inside"})),
    ("g-1 ", "g-", frozenset()),
    ("g-1 ", "%", frozenset()),
]
CASE_IDS = [f"stored {stored!r}, asked {asked!r}" for stored, asked, _ in CASES]


def _older(stored: str) -> "tuple[str, str]":
    """Two more spellings of the same id, one only the schedule holds and one only the catalogue. No
    question of :data:`CASES` is asked in either, so a store finds each where it is or not at all."""
    return f"\r{stored}", f"{stored}\r"


def _seed(store: Any, stored: str) -> None:
    in_the_schedule, in_the_catalogue = _older(stored)
    for host_id in (stored, in_the_catalogue, "g-10", "dr"):
        store.put_host(Host(host_id, "Dr. Tavorin", "GP"))
    rows = [("their agenda", stored, "c-7", "Zilda"),
            ("their older agenda", in_the_schedule, "c-8", "Ivo"), ("their booking", "dr", stored, "Ana"),
            # a spelling no professional's row has: only the listing of a guest finds it
            ("their older booking", "dr", f"{stored} ", "Ana"),
            ("longer id", "g-10", "g-10", "Bob"), ("longer at the front", "dr", "xg-1", "Cid"),
            ("other case", "dr", "G-1", "Eva"), ("blank inside", "dr", "g -1", "Rui"),
            ("no owner", "dr", "", "Rute"), ("blank owner", "dr", "  ", "Otto"),
            ("a block", "dr", "", "")]
    for hour, (key, host_id, guest_id, name) in enumerate(rows, start=8):
        store.add(Appointment(appointment_id=key, host_id=host_id, guest_id=guest_id, with_name=name,
                              date="2026-07-01", time=f"{hour:02}:00", status=CONFIRMED))


def _held(store: Any) -> "tuple[set[str], set[str]]":
    return ({a.appointment_id for a in store.list()}, {h.host_id for h in store.list_hosts()})


def check_purge(store: Any, neighbour: Any, stored: str, asked: Any, gone: "frozenset[str]") -> None:
    """One case: ``store`` and ``neighbour`` are two companies, empty, over the same tables."""
    _seed(store, stored)
    _seed(neighbour, stored)
    appointments, hosts = _held(store)
    no_longer_listed = ({stored, _older(stored)[1]} if gone == _THEIRS
                        else {"g-10"} if "longer id" in gone else set())

    assert store.purge_identity(asked) == len(gone)

    assert _held(store) == (appointments - gone, hosts - no_longer_listed)
    assert _held(neighbour) == (appointments, hosts), "another company's rows were touched"
    assert store.purge_identity(asked) == 0
