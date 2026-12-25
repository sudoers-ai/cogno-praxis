"""A call that does not say who is asking reads no appointment and changes none.

Only the host knows who is calling, and it says so with a role. The rule was the other way round: with
no role the owner of a row was not checked, and a filter, or nothing at all, read the whole agenda. A
host that forgot one argument opened every booking to whoever was writing. Now the missing role is
refused before the store is asked, a role this vertical does not know reads its own bookings and changes
nothing, and only the oversight roles, spelled as they are, see the rest.
"""

from __future__ import annotations

import copy
from datetime import date
from typing import Any, Callable

import pytest

from cogno_praxis.scheduler import Host, InMemoryAppointmentStore, SchedulerError, SchedulerService
from cogno_praxis.scheduler.catalog import KIND_PRODUCT, KIND_SERVICE, CatalogItem
from cogno_praxis.scheduler.server import build_server
from cogno_praxis.scheduler.store import CANCELED, COMPLETED, CONFIRMED, PENDING, Appointment

_TODAY = date(2026, 6, 30)            # a Tuesday
_DAY, _NEXT = "2026-07-01", "2026-07-02"

NO_ROLE = "the caller's role is missing"
NO_IDENTITY = "this role sees only its own appointments"
NOT_YOURS = "not yours to modify"

#: Nobody's role. The last four are not text: a host in Python can hand one over.
MISSING: "list[Any]" = [None, "", " ", "   ", "\t\n", "\u00a0", 0, True, ["ADMIN"], b"ADMIN"]
#: A role nobody configured. The last six only look like one of those that see everything.
UNKNOWN = ["MANAGER", "OWNER", "0", "*", "GUEST,ADMIN", "ADMINISTRATOR", " ADMIN ", "ADMIN\n",
           "adm\u0131n", "\u017fupervisor", "\u017fECRETARY", "\uff21\uff24\uff2d\uff29\uff2e"]
OVERSIGHT = ["ADMIN", "SUPERVISOR", "SECRETARY", "admin", "Supervisor"]
IDENTITIES = ["g-ana", "dr_a", "boss", "", "   ", None]
#: What a caller can name to read more than their own.
FILTERS = [{}, {"with_name": "Bia"}, {"host_id": "dr_b"}, {"guest_id": "g-bia"}, {"guest_id": ""},
           {"status": "CANCELED"}, {"include_history": True}]

CHANGES: "dict[str, Callable[..., Any]]" = {
    "cancel": lambda svc, key, **who: svc.cancel(key, "no longer needed", **who),
    "confirm": lambda svc, key, **who: svc.update_status(key, CONFIRMED, **who),
    "complete": lambda svc, key, **who: svc.update_status(key, COMPLETED, **who),
    "reschedule": lambda svc, key, **who: svc.reschedule(key, _NEXT, "15:00", **who),
}


class _Agenda(InMemoryAppointmentStore):
    """The in-memory store, and what it was asked once ``watch`` is set."""

    watch = False

    def __getattribute__(self, name: str) -> Any:
        if name in {"list", "get", "add", "update", "list_hosts", "get_host", "add_if_free",
                    "update_if_free"} and object.__getattribute__(self, "watch"):
            raise AssertionError(f"the store was asked: {name}")
        return super().__getattribute__(name)


def _agenda(catalog: "tuple[CatalogItem, ...]" = ()) -> "tuple[SchedulerService, _Agenda]":
    store = _Agenda()
    for host_id in ("dr_a", "dr_b"):
        store.hosts[host_id] = Host(host_id, f"Dr. {host_id}", "GP")
    for key, host_id, day, time, name, guest, status in [
            ("ana", "dr_a", _DAY, "09:00", "Ana", "g-ana", PENDING),
            ("bia", "dr_b", _DAY, "09:00", "Bia", "g-bia", PENDING),
            ("staff", "dr_b", _DAY, "10:00", "Zilda", "", CONFIRMED),       # booked by the team
            ("block", "dr_a", _DAY, "11:00", "", "", CONFIRMED),
            ("gone", "dr_b", _DAY, "14:00", "Otto", "g-otto", CANCELED),
            ("past", "dr_b", "2026-06-01", "09:00", "Eva", "g-eva", CONFIRMED)]:
        store.add(Appointment(appointment_id=key, host_id=host_id, date=day, time=time, with_name=name,
                              guest_id=guest, host_name=f"Dr. {host_id}", status=status))
    return SchedulerService(store, today=lambda: _TODAY, catalog=catalog), store


def _ids(rows: "list[Appointment]") -> "set[str]":
    return {a.appointment_id for a in rows}


# ── nobody said who is asking ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", MISSING, ids=repr)
def test_a_call_without_a_role_is_refused(role):
    """Whatever id and filter come with it, and in one sentence: it says nothing of what was asked."""
    svc, store = _agenda()
    before = copy.deepcopy(store.appointments)
    store.watch = True
    said = set()
    for who in IDENTITIES:
        for filters in FILTERS:
            with pytest.raises(SchedulerError, match=NO_ROLE) as refused:
                svc.list_appointments(identity_id=who, role=role, **filters)
            said.add(str(refused.value))
        for change in CHANGES.values():
            for key in ("ana", "bia", "block", "no such id"):
                with pytest.raises(SchedulerError, match=NO_ROLE) as refused:
                    change(svc, key, identity_id=who, role=role)
                said.add(str(refused.value))
    store.watch = False
    assert store.appointments == before
    assert len(said) == 1


def test_a_call_that_leaves_the_role_out_is_refused_too():
    svc, store = _agenda()
    store.watch = True
    with pytest.raises(SchedulerError, match=NO_ROLE):
        svc.list_appointments()
    for change in CHANGES.values():
        with pytest.raises(SchedulerError, match=NO_ROLE):
            change(svc, "ana")


@pytest.mark.parametrize("service_id, catalogue_says", [
    ("service:cut", None), ("product:oil", "is a PRODUCT"), ("service:nope", "bookable services are")])
def test_a_reschedule_says_nothing_of_the_catalogue_before_it_knows_who_asks(service_id, catalogue_says):
    svc, store = _agenda((CatalogItem("service:cut", KIND_SERVICE, "Cut", all_hosts=True),
                          CatalogItem("product:oil", KIND_PRODUCT, "Oil")))
    if catalogue_says:                         # what a caller who said who they are is told
        with pytest.raises(SchedulerError, match=catalogue_says):
            svc.reschedule("ana", _NEXT, "15:00", identity_id="g-ana", role="GUEST", service_id=service_id)
    store.watch = True
    with pytest.raises(SchedulerError, match=NO_ROLE):
        svc.reschedule("ana", _NEXT, "15:00", service_id=service_id)


@pytest.mark.parametrize("role", ["GUEST", "guest", "EMPLOYEE", *UNKNOWN])
@pytest.mark.parametrize("blank", ["", "   ", "\t\n", None], ids=repr)
def test_a_caller_without_an_identity_sees_no_row(blank, role):
    """Refused aloud: an empty list would say that there is nothing on the agenda."""
    svc, store = _agenda()
    store.watch = True
    for filters in FILTERS:
        with pytest.raises(SchedulerError, match=NO_IDENTITY):
            svc.list_appointments(identity_id=blank, role=role, **filters)
    store.watch = False
    for change in CHANGES.values():
        for key in ("staff", "block", "ana"):
            with pytest.raises(SchedulerError, match=NOT_YOURS):
                change(svc, key, identity_id=blank, role=role)


def test_a_refused_call_does_not_sweep_the_past():
    svc, store = _agenda()
    for who in ({}, {"role": ""}, {"role": "GUEST"}, {"role": "EMPLOYEE", "identity_id": " "}):
        with pytest.raises(SchedulerError):
            svc.list_appointments(**who)
        assert store.get("past").status == CONFIRMED
    svc.list_appointments(identity_id="g-ana", role="GUEST")
    assert store.get("past").status == COMPLETED


# ── a role nobody configured ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", UNKNOWN, ids=repr)
def test_an_unknown_role_reads_its_own_bookings_and_changes_nothing(role):
    svc, store = _agenda()
    before = copy.deepcopy(store.appointments)
    for who, own in (("g-ana", {"ana"}), ("g-bia", {"bia"}), ("dr_a", set()), ("boss", set())):
        for filters in FILTERS[:5]:
            assert _ids(svc.list_appointments(identity_id=who, role=role, **filters)) == own
        for change in CHANGES.values():
            for key in ("ana", "bia", "staff", "block"):
                with pytest.raises(SchedulerError, match=NOT_YOURS):
                    change(svc, key, identity_id=who, role=role)
    before["past"].status = COMPLETED                          # the sweep of a read that was answered
    assert store.appointments == before


# ── the roles there are ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", ["GUEST", "guest"])
def test_a_guest_reads_and_changes_their_own_whatever_they_name(role):
    svc, _ = _agenda()
    for filters in FILTERS[:5]:
        assert _ids(svc.list_appointments(identity_id="g-ana", role=role, **filters)) == {"ana"}
    for key in ("bia", "staff", "block"):
        with pytest.raises(SchedulerError, match=NOT_YOURS):
            svc.cancel(key, identity_id="g-ana", role=role)
    assert svc.cancel("ana", identity_id="g-ana", role=role)[1] is True


def test_a_professional_reads_and_changes_their_own_agenda():
    svc, _ = _agenda()
    for filters in FILTERS[:5]:
        assert _ids(svc.list_appointments(identity_id="dr_a", role="EMPLOYEE", **filters)) \
            == {"ana", "block"}
    with pytest.raises(SchedulerError, match=NOT_YOURS):
        svc.update_status("bia", CONFIRMED, identity_id="dr_a", role="EMPLOYEE")
    assert svc.update_status("ana", CONFIRMED, identity_id="dr_a", role="EMPLOYEE")[1] is True


@pytest.mark.parametrize("role", OVERSIGHT)
@pytest.mark.parametrize("who", ["boss", "", None], ids=repr)
def test_an_oversight_role_may_narrow_by_an_explicit_filter(who, role):
    svc, _ = _agenda()
    for filters, seen in [({}, {"ana", "bia", "staff", "block"}), ({"host_id": "dr_b"}, {"bia", "staff"}),
                          ({"with_name": "bia"}, {"bia"}), ({"guest_id": "g-ana"}, {"ana"}),
                          ({"host_id": "dr_a", "guest_id": "g-bia"}, set()),
                          ({"guest_id": ""}, set()), ({"host_id": "dr_b", "status": "PENDING"}, {"bia"})]:
        assert _ids(svc.list_appointments(identity_id=who, role=role, **filters)) == seen
    assert svc.cancel("bia", identity_id=who, role=role)[1] is True


def test_a_store_is_asked_only_for_the_filters_that_were_given():
    """An adapter written before one of the filters existed still answers a listing that has none."""
    class _Older(InMemoryAppointmentStore):
        def list(self, *, host_id=None):
            return super().list(host_id=host_id)

    store = _Older()
    store.add(Appointment("a", "dr_a", _DAY, "09:00", "Ana"))
    svc = SchedulerService(store, today=lambda: _TODAY)
    assert _ids(svc.list_appointments(role="ADMIN")) == {"a"}
    assert _ids(svc.list_appointments(role="ADMIN", host_id="dr_a")) == {"a"}


# ── the tools ───────────────────────────────────────────────────────────────────────────────
async def test_every_tool_that_declares_a_role_refuses_without_one():
    """Read from the schemas, so the next tool that takes a role is asked the same."""
    svc, store = _agenda()
    server = build_server(svc)
    tools = {t.name: t.inputSchema for t in await server.list_tools()
             if "role" in t.inputSchema.get("properties", {})}
    assert len(tools) >= 5
    before = copy.deepcopy(store.appointments)
    given = {"appointment_id": "ana", "new_date": _NEXT, "new_time": "15:00"}
    for name, schema in tools.items():
        needed = {k: given[k] for k in schema.get("required", [])}
        store.watch = True
        for role in ({}, {"role": ""}, {"role": "   "}, {"role": "\t\n"}):
            for who in ({}, {"identity_id": ""}, {"identity_id": "g-ana"}, {"identity_id": "dr_a"}):
                with pytest.raises(Exception, match=NO_ROLE):
                    await server.call_tool(name, {**needed, **who, **role})
        store.watch = False
    assert store.appointments == before


async def test_the_two_refusals_name_no_role_and_no_appointment():
    """A model reads them. A role in the sentence is an invitation to fill the field with it."""
    svc, _ = _agenda()
    server = build_server(svc)
    said = []
    for tool, call in (("cancel_appointment", {"appointment_id": "bia"}),
                       ("list_appointments", {"role": "GUEST", "with_name": "Bia"})):
        with pytest.raises(Exception) as refused:
            await server.call_tool(tool, call)
        said.append(str(refused.value).partition(f"{tool}: ")[2])
    assert said == [
        "the host did not say who is asking: the caller's role is missing. The host passes it with "
        "every call; never fill it in yourself",
        "the host did not say who is asking: this role sees only its own appointments and no identity "
        "came with it"]
