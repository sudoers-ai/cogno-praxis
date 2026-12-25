"""In every vertical with an owner on its rows, a caller with no identity owns none of them.

Three verticals scope a row to whoever recorded it, or to whoever it is for: the bookkeeper, the
companies vertical and the scheduler. A row can have no owner and a caller can have no id, and the two
blanks are not a match. The rule lives in ``cogno_praxis.authorship``; this file asks every DOOR.

The doors are ENUMERATED from the servers and the services, never listed by hand: a tool that takes an
identity is called here without one, in every way a host can leave it out and under every role that
sees its own rows only; a door that takes none stands in ``asks_nobody``, a closed list with its
reasons. A new door is in one of the two or this file fails.
"""

from __future__ import annotations

import copy
import inspect
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable

import pytest

from cogno_praxis.bookkeeper import BookkeeperService, InMemoryBookkeeperStore, Transaction
from cogno_praxis.bookkeeper.server import build_server as bookkeeper_server
from cogno_praxis.companies import Company, CompanyService, InMemoryCompanyStore
from cogno_praxis.companies.server import build_server as companies_server
from cogno_praxis.scheduler import Host, InMemoryAppointmentStore, SchedulerService
from cogno_praxis.scheduler.server import build_server as scheduler_server
from cogno_praxis.scheduler.store import CONFIRMED, PENDING, Appointment

#: The parameters by which a door learns whose row it is about.
_IDENTITY = ("identity_id", "guest_id")
#: The ways a host has of sending nobody. The first leaves the argument out of the call.
_LEFT_OUT = object()
BLANKS = {"left out": _LEFT_OUT, "empty": "", "spaces": "   ", "a tab and a line": "\t\n"}


@dataclass(frozen=True)
class Vertical:
    build: "Callable[[], tuple[Any, Any]]"          # ``(service, rows)``, rows as a dict by id
    server: "Callable[[Any], Any]"
    marks: "tuple[str, ...]"                        # what an answer would carry of a seeded row
    roles: "tuple[str, ...]"                        # every role that sees its own rows only
    calls: "dict[str, list[dict[str, Any]]]"        # a tool that takes an identity → its widest calls
    asks_nobody: "dict[str, str]"                   # a tool that takes none → why it may
    in_process: "dict[str, str]"                    # the same for the methods of the service


def _book() -> "tuple[Any, Any]":
    store = InMemoryBookkeeperStore()
    for key, author, kind, text in (("ghost-in", "", "income", "quartz lantern"),
                                    ("ghost-out", "", "outcome", "velvet compass"),
                                    ("space", "   ", "outcome", "copper thimble"),
                                    ("emp", "emp-1", "outcome", "walnut anchor")):
        store.add(Transaction(tx_id=key, kind=kind, identity_id=author, description=text, amount=31.0,
                              tx_date="2026-07-01", created_at=key))
    return BookkeeperService(store, today=lambda: date(2026, 7, 10)), store.txs


def _companies() -> "tuple[Any, Any]":
    store = InMemoryCompanyStore()
    for key, author in (("quartz", ""), ("velvet", "   "), ("walnut", "lead-1")):
        store.upsert(Company(company_id=key, name=key.title(), cnpj="", segment=f"{key} goods",
                             created_by_user_id=author))
    return CompanyService(store), store.companies


def _agenda() -> "tuple[Any, Any]":
    store = InMemoryAppointmentStore()
    store.hosts["dr_silva"] = Host("dr_silva", "Dr. Tavorin", "GP")
    for key, name, guest, time, status, notes in (
            ("ghost", "Zilda", "", "09:00", CONFIRMED, ""), ("wait", "Rute", "", "10:00", PENDING, ""),
            ("block", "", "", "11:00", CONFIRMED, "congress"),
            ("space", "Otto", "   ", "13:00", CONFIRMED, ""), ("ana", "Ana", "g-ana", "14:00",
                                                               CONFIRMED, "")):
        store.add(Appointment(appointment_id=key, host_id="dr_silva", date="2026-07-01", time=time,
                              with_name=name, status=status, guest_id=guest, notes=notes))
    return SchedulerService(store, today=lambda: date(2026, 6, 30)), store.appointments


_REFERENCE = "reference data of the business, or a constant: no row of anybody"
_STAFF = "a setting or an agenda of the business: which roles hold the tool is the host's decision"

VERTICALS: "dict[str, Vertical]" = {
    "bookkeeper": Vertical(
        build=_book, server=bookkeeper_server,
        marks=("quartz lantern", "velvet compass", "copper thimble", "walnut anchor"),
        roles=("", "EMPLOYEE", "GUEST", "SOMETHING_NEW"),
        calls={
            "add_income": [{"description": "new", "amount": "5"}],
            "add_outcome": [{"description": "new", "amount": "5"}],
            "get_summary": [{}, {"date_from": "2026-07-01", "date_to": "2026-07-01"}],
            "search": [{"query": q} for q in ("quartz", "velvet", "thimble", "31")],
            "remove_by_search": [{"query": "velvet", "confirm_tx_id": "ghost-out"},
                                 {"query": "31", "confirm_tx_id": "space"}, {"query": "lantern"}]},
        asks_nobody={name: _REFERENCE for name in ("list_clients", "get_usage", "math", "help")},
        in_process={name: _REFERENCE for name in ("list_clients", "usage_note", "help_note")}),
    "companies": Vertical(
        build=_companies, server=companies_server, marks=("goods",),
        roles=("", "GUEST", "SOMETHING_NEW"),
        calls={
            "company_registration": [{"company_name": "Quartz", "segment": "taken"},
                                     {"company_name": "Velvet", "segment": "taken"},
                                     {"company_name": "Brand New"}],
            "list_companies": [{}],
            "company_search": [{"query": "quartz"}, {"query": "velvet"}, {"query": "walnut"}],
            "company_update": [{"company_id": k, "segment": "taken"} for k in ("quartz", "velvet")],
            "company_delete": [{"company_id": k} for k in ("quartz", "velvet", "walnut")]},
        asks_nobody={},
        in_process={"get": "a row by its key, for the host itself",
                    "list_companies": "every row, for the host itself",
                    "registration_payload": "a row the caller already has",
                    "search_payload": "a row the caller already has", "help_note": _REFERENCE}),
    "scheduler": Vertical(
        build=_agenda, server=scheduler_server,
        marks=("Zilda", "Rute", "Otto", "congress", "09:00", "10:00", "11:00", "13:00"),
        # No role at all is the standalone demo's call, which no identity scopes: a host sends one.
        roles=("GUEST", "EMPLOYEE", "SOMETHING_NEW"),
        calls={
            "book_appointment": [{"host_id": "dr_silva", "date": "2026-07-02", "time": "15:00",
                                  "with_name": "Cid"}],
            "list_appointments": [{}, {"include_history": True}, {"with_name": "Zilda"},
                                  {"host_id": "dr_silva"}, {"status": "PENDING"}],
            "reschedule_appointment": [{"appointment_id": k, "new_date": "2026-07-02",
                                        "new_time": "16:00"} for k in ("ghost", "block", "space")],
            "confirm_appointment": [{"appointment_id": "wait"}],
            "complete_appointment": [{"appointment_id": "ghost"}],
            "cancel_appointment": [{"appointment_id": k} for k in ("ghost", "wait", "block", "space")]},
        asks_nobody={**{name: _REFERENCE for name in ("list_schedulable_hosts", "resolve_date",
                                                      "list_services", "check_availability")},
                     **{name: _STAFF for name in ("block_schedule", "get_schedule_settings",
                                                  "set_schedule_settings", "set_auto_confirm")}},
        in_process={**{name: _REFERENCE for name in ("check_availability", "list_hosts", "resolve_date",
                                                     "next_available_day", "resolve_agenda")},
                    **{name: _STAFF for name in ("block_schedule", "get_settings", "set_settings",
                                                 "set_auto_confirm")}}),
}


async def _ask(server: Any, tool: str, arguments: "dict[str, Any]") -> str:
    """What the tool says, in an answer or in a refusal."""
    try:
        return repr(await server.call_tool(tool, arguments))
    except Exception as exc:  # noqa: BLE001 — a refusal in words is a refusal, whatever its class
        return str(exc)


# ── the enumeration ─────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", list(VERTICALS))
async def test_every_tool_asks_who_is_calling_or_is_on_the_closed_list(name):
    vertical = VERTICALS[name]
    tools = {t.name: set(t.inputSchema.get("properties", {}))
             for t in await vertical.server(vertical.build()[0]).list_tools()}
    asking = {tool for tool, takes in tools.items() if takes & set(_IDENTITY)}
    assert asking == set(vertical.calls), "a tool that takes an identity has no call in the table"
    assert set(tools) - asking == set(vertical.asks_nobody), (
        "a tool takes no identity: scope it to the caller, or say in asks_nobody why it may")


@pytest.mark.parametrize("name", list(VERTICALS))
def test_every_method_of_a_service_asks_it_too(name):
    vertical = VERTICALS[name]
    service = type(vertical.build()[0])
    doors = {m: set(inspect.signature(getattr(service, m)).parameters) for m in dir(service)
             if not m.startswith("_") and callable(getattr(service, m))}
    assert {m for m, takes in doors.items() if not takes & set(_IDENTITY)} == set(vertical.in_process)


async def test_the_guide_for_hosts_names_every_door_a_role_scopes():
    """A door that takes a role checks no owner without one. The host's guide has them in one table: a
    tool left out of it is one the host does not know it has to send a role with."""
    guide = (Path(__file__).resolve().parents[2] / "docs" / "HOST_INTEGRATION.md").read_text()
    _, _, rest = guide.partition("### Whose rows a call may touch\n")
    table = [line for line in rest.partition("\n## ")[0].splitlines() if line.startswith("| ")]
    vertical = VERTICALS["scheduler"]
    doors = {t.name for t in await vertical.server(vertical.build()[0]).list_tools()
             if "role" in t.inputSchema["properties"]}
    assert {"confirm_appointment", "complete_appointment"} <= doors
    assert {d for d in doors if not any(f"`{d}`" in line.split("|")[1] for line in table)} == set()


# ── the refusal ─────────────────────────────────────────────────────────────────────────────
_DOORS = [(name, tool) for name, vertical in VERTICALS.items() for tool in vertical.calls]


@pytest.mark.parametrize("blank", list(BLANKS))
@pytest.mark.parametrize("name, tool", _DOORS, ids=[f"{n}.{t}" for n, t in _DOORS])
async def test_a_caller_without_identity_reads_no_row_and_changes_none(name, tool, blank):
    vertical, nobody = VERTICALS[name], BLANKS[blank]
    service, rows = vertical.build()
    server, seeded = vertical.server(service), copy.deepcopy(rows)
    takes = {t.name: set(t.inputSchema["properties"]) for t in await server.list_tools()}[tool]
    for role in vertical.roles if "role" in takes else ("",):
        for call in vertical.calls[tool]:
            arguments = {**call, **({"role": role} if role else {})}
            if nobody is not _LEFT_OUT:
                arguments.update({p: nobody for p in _IDENTITY if p in takes})
            said = await _ask(server, tool, arguments)
            shown = [mark for mark in vertical.marks if mark in said]
            assert not shown, f"{tool}({arguments}) showed {shown}: {said}"
            assert {k: rows.get(k) for k in seeded} == seeded, f"{tool}({arguments}) changed a row"
            for key in set(rows) - set(seeded):                 # what it recorded has no owner
                row = rows.pop(key)
                owner = next(getattr(row, f) for f in ("identity_id", "created_by_user_id", "guest_id")
                             if hasattr(row, f))
                assert owner == "", f"{tool} recorded {owner!r} as an author"


# ── the inverse: the same table shows something to whom it belongs, so the silence above counts ──
@pytest.mark.parametrize("name, tool, who, role, mark", [
    ("bookkeeper", "get_summary", "emp-1", "EMPLOYEE", "walnut anchor"),
    ("bookkeeper", "get_summary", "", "ADMIN", "quartz lantern"),
    ("companies", "list_companies", "lead-1", "GUEST", "walnut"),
    ("companies", "list_companies", "", "ADMIN", "quartz"),
    ("scheduler", "list_appointments", "g-ana", "GUEST", "Ana"),
    ("scheduler", "list_appointments", "", "ADMIN", "Zilda")])
async def test_somebody_and_an_oversight_role_are_still_answered(name, tool, who, role, mark):
    vertical = VERTICALS[name]
    said = await _ask(vertical.server(vertical.build()[0]), tool, {"identity_id": who, "role": role})
    assert mark in said
