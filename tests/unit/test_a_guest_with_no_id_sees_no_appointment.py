"""A caller scoped to their own rows, with no id, owns none: no booking without an owner, no block.

A booking can be taken for somebody the host has no id for, and a professional's block has no client
at all: both carry a blank ``guest_id``. A GUEST can arrive blank too. Matching blank to blank would
show that visitor the name and the hour of every such booking, and when the professional is away.

The same for the rule's other half: the blanks around an id are not part of it, in the row or in the
caller, and nothing else about an id is folded.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from cogno_praxis.scheduler import Host, InMemoryAppointmentStore, SchedulerError, SchedulerService
from cogno_praxis.scheduler.engine import SchedulerConfig
from cogno_praxis.scheduler.server import build_server
from cogno_praxis.scheduler.store import CANCELED, COMPLETED, CONFIRMED, PENDING, Appointment

_TODAY = date(2026, 6, 30)            # a Tuesday
_DAY = "2026-07-01"
BLANKS = [None, "", "   ", "\t\n"]
#: Every role that sees its own rows only, an unknown one included.
SCOPED_ROLES = ["GUEST", "guest", "EMPLOYEE", "SOMETHING_NEW"]


def _agenda(**config: Any) -> "tuple[SchedulerService, InMemoryAppointmentStore]":
    store = InMemoryAppointmentStore()
    store.hosts["dr_silva"] = Host("dr_silva", "Dr. Tavorin", "GP")
    svc = SchedulerService(store, today=lambda: _TODAY,
                           config=SchedulerConfig(config) if config else None)
    rows = [("nobodys", "Zilda", "", "09:00", CONFIRMED), ("block", "", "", "10:00", CONFIRMED),
            ("spaces", "Rute", "   ", "11:00", CONFIRMED), ("gone", "Otto", "", "13:00", CANCELED),
            ("ana", "Ana", "g-ana", "14:00", CONFIRMED), ("old", "Ana", "g-ana ", "15:00", CONFIRMED),
            ("bob", "Bob", "g-ana2", "16:00", CONFIRMED)]
    for key, name, guest, time, status in rows:
        store.add(Appointment(appointment_id=key, host_id="dr_silva", date=_DAY, time=time,
                              with_name=name, status=status, guest_id=guest))
    return svc, store


def _ids(rows: "list[Appointment]") -> "set[str]":
    return {a.appointment_id for a in rows}


# ── nobody ──────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("include_history", [False, True])
@pytest.mark.parametrize("role", SCOPED_ROLES)
@pytest.mark.parametrize("blank", BLANKS)
def test_a_scoped_caller_with_no_id_is_refused(blank, role, include_history):
    svc, _ = _agenda()
    with pytest.raises(SchedulerError, match="no identity"):
        svc.list_appointments(identity_id=blank, role=role, include_history=include_history)


@pytest.mark.parametrize("filters", [{"with_name": "Zilda"}, {"host_id": "dr_silva"},
                                     {"guest_id": ""}, {"guest_id": "g-ana"},
                                     {"status": "CONFIRMED"}, {"status": "CANCELED"}],
                         ids=lambda f: "+".join(f"{k}={v}" for k, v in f.items()))
def test_no_filter_widens_what_a_guest_with_no_id_sees(filters):
    svc, _ = _agenda()
    with pytest.raises(SchedulerError, match="no identity"):
        svc.list_appointments(identity_id="", role="GUEST", **filters)


@pytest.mark.parametrize("blank", ["   ", "\t\n"])
def test_a_blank_id_with_no_role_is_not_the_whole_scope(blank):
    svc, _ = _agenda()
    with pytest.raises(SchedulerError, match="role is missing"):
        svc.list_appointments(identity_id=blank)


@pytest.mark.parametrize("blank", BLANKS)
@pytest.mark.parametrize("key", ["nobodys", "block", "spaces"])
def test_a_guest_with_no_id_changes_no_row_that_has_no_owner(key, blank):
    svc, store = _agenda()
    for change in (lambda: svc.cancel(key, identity_id=blank, role="GUEST"),
                   lambda: svc.update_status(key, CANCELED, identity_id=blank, role="GUEST"),
                   lambda: svc.reschedule(key, "2026-07-02", "09:00", identity_id=blank,
                                          role="GUEST")):
        with pytest.raises(SchedulerError, match="not yours"):
            change()
    assert (store.get(key).status, store.get(key).date) == (CONFIRMED, _DAY)


async def test_the_tool_does_not_tell_that_guest_that_the_agenda_is_empty():
    svc, _ = _agenda()
    with pytest.raises(Exception) as refused:
        await build_server(svc).call_tool("list_appointments", {"identity_id": "", "role": "GUEST"})
    said = str(refused.value)
    assert "no identity" in said and "No appointments found." not in said
    assert "Zilda" not in said and "09:00" not in said and "10:00" not in said


# ── somebody ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("caller", ["g-ana", "g-ana ", " g-ana"])
def test_a_guest_reads_and_changes_their_own_rows_a_blank_around_the_id_included(caller):
    svc, store = _agenda()
    assert _ids(svc.list_appointments(identity_id=caller, role="GUEST")) == {"ana", "old"}
    assert svc.cancel("old", identity_id=caller, role="GUEST")[1] is True
    with pytest.raises(SchedulerError, match="not yours"):
        svc.cancel("bob", identity_id=caller, role="GUEST")


# ── no role: nobody said who is calling, so nothing is read and nothing changes ──────────────
@pytest.mark.parametrize("who, filters", [
    ("", {}), ("", {"guest_id": "g-ana"}), ("g-ana", {}), ("g-ana", {"host_id": "dr_silva"}),
    ("g-ana", {"guest_id": "g-ana2"}), ("g-ana", {"with_name": "Zilda"}),
], ids=["nobody", "nobody, a guest", "a guest", "a guest, an agenda", "a guest, another one",
        "a guest, a name"])
async def test_a_listing_without_a_role_is_refused_whatever_id_and_filter_are_given(who, filters):
    svc, store = _agenda()
    with pytest.raises(SchedulerError, match="role is missing"):
        svc.list_appointments(identity_id=who or None, **filters)
    with pytest.raises(Exception, match="role is missing") as refused:
        await build_server(svc).call_tool("list_appointments", {"identity_id": who, **filters})
    assert not [key for key in store.appointments if key in str(refused.value)]


@pytest.mark.parametrize("tool, arguments, before, after", [
    ("cancel_appointment", {}, (CONFIRMED, _DAY), (CANCELED, _DAY)),
    ("confirm_appointment", {}, (PENDING, _DAY), (CONFIRMED, _DAY)),
    ("complete_appointment", {}, (CONFIRMED, "2026-06-30"), (COMPLETED, "2026-06-30")),
    ("reschedule_appointment", {"new_date": "2026-07-02", "new_time": "09:00"}, (CONFIRMED, _DAY),
     (CONFIRMED, "2026-07-02"))], ids=["cancel", "confirm", "complete", "reschedule"])
async def test_a_change_without_a_role_is_refused_even_to_the_owner_of_the_row(
        tool, arguments, before, after):
    """Only the host knows who is calling. The same call WITH the role is the owner's, and goes."""
    svc, store = _agenda()
    row = store.get("bob")
    row.status, row.date = before
    server, call = build_server(svc), {"appointment_id": "bob", **arguments}
    for who, role, said in (("g-ana2", {}, "role is missing"), ("g-ana", {}, "role is missing"),
                            ("g-ana", {"role": "GUEST"}, "not yours")):
        with pytest.raises(Exception, match=said):
            await server.call_tool(tool, {**call, "identity_id": who, **role})
        assert (store.get("bob").status, store.get("bob").date) == before
    await server.call_tool(tool, {**call, "identity_id": "g-ana2", "role": "GUEST"})
    assert (store.get("bob").status, store.get("bob").date) == after


def test_ids_that_differ_in_case_are_two_guests():
    svc, _ = _agenda()
    assert svc.list_appointments(identity_id="G-ANA", role="GUEST") == []
    with pytest.raises(SchedulerError, match="not yours"):
        svc.cancel("ana", identity_id="G-ANA", role="GUEST")


def test_the_professional_and_the_oversight_roles_read_what_they_did():
    svc, store = _agenda()
    live = set(store.appointments) - {"gone"}
    assert _ids(svc.list_appointments(identity_id="dr_silva", role="EMPLOYEE")) == live
    for role in ("SUPERVISOR", "ADMIN", "SECRETARY"):
        for who in ("boss", "", None):                     # the role reads the agenda, not the id
            assert _ids(svc.list_appointments(identity_id=who, role=role)) == live


def test_a_booking_records_the_guest_without_the_blanks_around_the_id():
    svc, store = _agenda(max_active_per_client=1)
    first = svc.book("dr_silva", "2026-07-02", "09:00", "Cid", guest_id=" g-cid ")
    assert store.get(first.appointment_id).guest_id == "g-cid"
    assert _ids(svc.list_appointments(identity_id="g-cid", role="GUEST")) == {first.appointment_id}
    with pytest.raises(SchedulerError, match="already has an active appointment"):
        svc.book("dr_silva", "2026-07-02", "10:00", "Cid", guest_id="g-cid")


# ── the stores ──────────────────────────────────────────────────────────────────────────────
class _Connection:
    """Answers the rows it was given and remembers what it was asked."""

    def __init__(self, rows: "list[tuple]") -> None:
        self.asked: "list[tuple[str, list]]" = []
        self.rows = rows

    def execute(self, sql: str, params: Any = ()) -> "_Connection":
        self.asked.append((sql, list(params)))
        return self

    def fetchall(self) -> "list[tuple]":
        return self.rows


def _postgres(guests: "list[str]") -> "tuple[Any, _Connection]":
    pytest.importorskip("psycopg")
    from cogno_praxis.scheduler.stores.postgres import PgAppointmentStore

    store = object.__new__(PgAppointmentStore)             # no connection is opened
    conn = _Connection([(f"a{i}", "dr_silva", _DAY, "09:00", "Ana", CONFIRMED, "", "", guest, "",
                         "", "", 0, "") for i, guest in enumerate(guests)])
    store._scope, store._conn = "acme", conn
    return store, conn


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_the_stores_list_nothing_for_a_blank_guest(blank):
    _, memory = _agenda()
    assert memory.list(guest_id=blank) == []
    postgres, conn = _postgres(["", "g-ana"])
    assert postgres.list(guest_id=blank) == []
    assert conn.asked == [], "the table was asked for the rows of a blank guest"


def test_the_stores_answer_the_rows_of_that_guest_and_no_others():
    _, memory = _agenda()
    assert _ids(memory.list(guest_id="g-ana")) == {"ana", "old"}
    assert _ids(memory.list()) == set(memory.appointments)
    # the table narrows by containment, so what it hands back holds other guests too
    postgres, conn = _postgres(["g-ana", "g-ana ", "g-ana2", "G-ANA", ""])
    assert [a.guest_id for a in postgres.list(guest_id=" g-ana")] == ["g-ana", "g-ana "]
    assert "strpos(guest_id, %s) > 0" in conn.asked[-1][0]
    assert conn.asked[-1][1] == ["acme", "g-ana"]
    assert len(postgres.list()) == 5                        # no filter: every row, as before
