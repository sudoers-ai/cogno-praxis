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
from pathlib import Path
from types import ModuleType

import pytest

from cogno_praxis.scheduler import Host, SchedulerService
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
    assert {p.name for p in _FILES} >= {"host_min.py", "run_with_db.py", "secretary_demo.py"}


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.name)
def test_an_example_imports_and_does_its_work_only_when_run(path):
    _load(path)
    assert 'if __name__ == "__main__":' in path.read_text(encoding="utf-8")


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
    assert svc.list_appointments(identity_id="", role="GUEST") == []
