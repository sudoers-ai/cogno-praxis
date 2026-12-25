"""Every file under ``examples/`` imports what exists today, and the store it sketches is a store.

An example is the first thing a reader runs, and nothing else in this repository imports it: a name
renamed here or in a sibling library breaks it in silence. Importing one opens no connection and
spawns nothing, since each starts its work under ``if __name__ == "__main__"``.

Two of them import their siblings inside a function, so importing the file proves nothing about those
names: they are read from the source and looked up, where the sibling is installed. The names taken
from this library are looked up always.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
import re
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

from cogno_praxis.scheduler import Host, InMemoryAppointmentStore, SchedulerService
from cogno_praxis.scheduler.server import build_server
from cogno_praxis.scheduler.store import CONFIRMED, Appointment, AppointmentStore

_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
_FILES = sorted(_EXAMPLES.rglob("*.py"))


def _imports(path: Path) -> "list[tuple[str, tuple[str, ...]]]":
    """``(module, names)`` for each import statement of the file, wherever in it."""
    found: "list[tuple[str, tuple[str, ...]]]" = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.module, tuple(alias.name for alias in node.names)))
        elif isinstance(node, ast.Import):
            found += [(alias.name, ()) for alias in node.names]
    return found


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_example_{path.stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _missing(module: str, names: "tuple[str, ...]") -> "list[str]":
    loaded = importlib.import_module(module)
    return [n for n in names
            if not hasattr(loaded, n) and importlib.util.find_spec(f"{module}.{n}") is None]


def test_there_are_examples_to_import():
    assert {p.name for p in _FILES} >= {"as_caller.py", "host_min.py", "run_with_db.py", "secretary_demo.py"}


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.name)
def test_an_example_imports_and_does_its_work_only_when_run(path):
    _load(path)
    text = path.read_text(encoding="utf-8")
    only_declares = all(isinstance(node, (ast.Import, ast.ImportFrom, ast.ClassDef, ast.FunctionDef))
                        or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
                        for node in ast.parse(text).body)
    assert only_declares or 'if __name__ == "__main__":' in text


async def _wrapped():
    """The wrapper of the examples, a dispatcher over the real server for it, and the store behind."""
    pytest.importorskip("cogno_anima")
    store = InMemoryAppointmentStore(hosts={"dr_x": Host("dr_x", "Dr. X")})
    server = build_server(SchedulerService(store, today=lambda: date(2026, 6, 30)))
    tools = [{"function": {"name": t.name, "parameters": t.inputSchema}} for t in await server.list_tools()]

    class _Inner:
        asked: "list[tuple[str, dict]]" = []

        def tools_schema(self):
            return tools

        def requires_confirmation(self, name):
            return name == "cancel_appointment"

        async def execute(self, name, arguments):
            self.asked.append((name, arguments))
            return repr(await server.call_tool(name, arguments))

    return _load(_EXAMPLES / "as_caller.py").AsCaller, _Inner, store


async def test_the_wrapper_of_the_examples_says_who_is_asking_and_keeps_the_confirmation():
    """Over the real server. What the model writes about who it is does not reach the agenda."""
    wrapper, _Inner, _ = await _wrapped()
    tools = _Inner().tools_schema()
    ana, bob = (wrapper(_Inner(), identity_id=who, role="GUEST") for who in ("ana", "bob"))
    shown = {p for t in ana.tools_schema() for p in t["function"]["parameters"].get("properties", {})}
    assert not shown & set(wrapper.HOST_OWNED)
    assert "role" in str(tools), "the wrapper changed the schema it was given"
    assert ana.requires_confirmation("cancel_appointment") and not hasattr(ana, "is_mutating")

    slot = {"host_id": "dr_x", "date": "2026-07-01", "with_name": "Ana"}
    booked = await ana.execute("book_appointment", {**slot, "time": "09:00", "guest_id": "bob"})
    key = re.search(r"Booked (\w+)", booked)[1]
    lie = {"role": "ADMIN", "identity_id": "ana", "guest_id": "ana"}
    assert key in await ana.execute("list_appointments", {})
    assert "No appointments found." in await bob.execute("list_appointments", lie)
    with pytest.raises(Exception, match="not yours"):
        await bob.execute("cancel_appointment", {"appointment_id": key, **lie})
    assert _Inner.asked[-1] == ("cancel_appointment", {"appointment_id": key, "identity_id": "bob",
                                                       "role": "GUEST"})
    assert "Cancelled" in await ana.execute("cancel_appointment", {"appointment_id": key})


#: The tools that write and take no role, and a call each of them would obey.
_NO_ROLE = {"block_schedule": {"host_id": "dr_x", "date": "2026-07-01"},
            "set_schedule_settings": {"work_start": "05:00"},
            "set_auto_confirm": {"host_id": "dr_x", "auto_confirm": False}}


@pytest.mark.parametrize("role", ["GUEST", "guest", "", None, "MANAGER", " ADMIN ", "adm\u0131n"], ids=repr)
async def test_the_wrapper_keeps_from_a_visitor_the_tools_that_take_no_role(role):
    """Whoever is not staff is a visitor: a role misspelled opens nothing."""
    wrapper, _Inner, store = await _wrapped()
    visitor = wrapper(_Inner(), identity_id="ana", role=role)
    every = {t["function"]["name"] for t in _Inner().tools_schema()}
    assert every - {t["function"]["name"] for t in visitor.tools_schema()} == set(_NO_ROLE)
    for name, call in _NO_ROLE.items():
        refused = await visitor.execute(name, {**call, "role": "ADMIN"})
        assert (refused.ok, refused.error) == (False, f"unknown tool: {name}")
    assert _Inner.asked == [] and store.list() == []


async def test_the_wrapper_gates_every_tool_that_writes_and_takes_no_role():
    """Read from the server, so the next one of them is not left open in the example."""
    wrapper, _Inner, _ = await _wrapped()
    server = build_server(SchedulerService(InMemoryAppointmentStore()))
    writes = {t.name for t in await server.list_tools()
              if not t.annotations.readOnlyHint and "role" not in t.inputSchema["properties"]}
    assert writes == {*wrapper.STAFF_ONLY, "book_appointment"} == {*_NO_ROLE, "book_appointment"}


@pytest.mark.parametrize("role", ["EMPLOYEE", "employee", "SECRETARY", "SUPERVISOR", "ADMIN"])
async def test_the_wrapper_never_gives_a_client_the_id_of_the_staff_who_booked(role):
    wrapper, _Inner, store = await _wrapped()
    staff = wrapper(_Inner(), identity_id="dr_x", role=role)
    slot = {"host_id": "dr_x", "date": "2026-07-01", "time": "09:00", "with_name": "Ana"}
    for written in ({}, {"guest_id": "bob"}):
        store.appointments.clear()
        await staff.execute("book_appointment", {**slot, **written})
        assert [(a.with_name, a.guest_id) for a in store.list()] == [("Ana", "")]
    assert "Ana" in await staff.execute("list_appointments", {})
    for name, call in _NO_ROLE.items():
        await staff.execute(name, {**call, "date": "2026-07-02"} if "date" in call else call)
    assert [name for name, _ in _Inner.asked[-3:]] == list(_NO_ROLE)


async def test_the_wrapper_books_for_a_visitor_under_their_own_id():
    wrapper, _Inner, store = await _wrapped()
    ana = wrapper(_Inner(), identity_id="ana", role="GUEST")
    await ana.execute("book_appointment", {"host_id": "dr_x", "date": "2026-07-01", "time": "09:00",
                                           "with_name": "Ana", "guest_id": "bob"})
    assert [a.guest_id for a in store.list()] == ["ana"]


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.name)
def test_an_example_takes_only_what_the_libraries_have(path):
    checked = []
    for module, names in _imports(path):
        library = module.split(".")[0]
        if not library.startswith("cogno_") or importlib.util.find_spec(library) is None:
            continue
        assert not _missing(module, names), f"{path.name}: {module} has no {_missing(module, names)}"
        checked.append(library)
    if not checked:
        pytest.skip(f"{path.name} takes its names from siblings, and none is installed here")


def test_the_store_of_the_example_is_the_port_a_service_asks():
    example = _load(_EXAMPLES / "run_with_db.py")
    assert callable(example.build().run)
    store = example.MyAppointmentStore(dsn="unused")
    assert isinstance(store, AppointmentStore)
    for name, method in inspect.getmembers(AppointmentStore, inspect.isfunction):
        if not name.startswith("_"):
            assert list(inspect.signature(method).parameters) \
                == list(inspect.signature(getattr(type(store), name)).parameters), name
    store.put_host(Host("dr_x", "Dr. X"))
    for key, guest in (("mine", "g-1"), ("nobodys", ""), ("other", "g-2")):
        store.add(Appointment(appointment_id=key, host_id="dr_x", date="2999-01-01", time="09:00",
                              with_name=key, status=CONFIRMED, guest_id=guest))
    svc = SchedulerService(store)
    assert [a.appointment_id for a in svc.list_appointments(identity_id="g-1", role="GUEST")] \
        == ["mine"]
    assert store.list(guest_id="") == []
