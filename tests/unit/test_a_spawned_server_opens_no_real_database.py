"""A vertical's server opens a database only when it is RUN, and the suites that run one hand it none.

Two halves of one accident. A developer's shell can carry the address of a real database; the suites
under ``tests/integration`` spawn the servers as child processes; and a server that finds an address
connects, creates its tables and writes. So the child's environment is a closed list with no address
in it (``tests/integration/child_env.py``), and importing a server's module connects to nothing.

Nothing here opens a connection: the driver's ``connect`` is replaced, and says when it was called.
"""

from __future__ import annotations

import importlib.util
import re
import runpy
from pathlib import Path

import pytest

import cogno_praxis
from tests.integration.child_env import CARRIED, child_env

_ROOT = Path(__file__).resolve().parents[2]
_INTEGRATION = _ROOT / "tests" / "integration"
_SERVERS = sorted((Path(cogno_praxis.__file__).parent).glob("*/server.py"))

_MARK = "marker-7f3a"
_DSN = f"postgresql://u:{_MARK}@db.example.com:5432/{_MARK}"
#: Everything a server, or the driver under it, takes an address or a credential from.
_ADDRESSES = ("COGNO_PG_DSN", "COGNO_BOOKKEEPER_DSN", "COGNO_COMPANY_DSN", "COGNO_SCHEDULER_DSN",
              "COGNO_TEST_PG_DSN", "COGNO_COORDINATOR_GOOGLE_TOKEN", "COGNO_COORDINATOR_SMTP",
              "DATABASE_URL", "PGHOST", "PGHOSTADDR", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE",
              "PGSERVICE", "PGPASSFILE", "SOME_VARIABLE_NOBODY_THOUGHT_OF")


# ── the child's environment ─────────────────────────────────────────────────────────────────
def test_a_child_is_given_no_address_and_no_credential():
    parent = {**{name: _DSN for name in _ADDRESSES}, "PATH": "/usr/bin", "HOME": "/root"}
    child = child_env(_ROOT, parent)
    assert _MARK not in repr(child), "the child was handed an address"
    assert child == {"PATH": "/usr/bin", "HOME": "/root", "PYTHONPATH": str(_ROOT)}


def test_the_real_environment_is_filtered_the_same_way(monkeypatch):
    for name in _ADDRESSES:
        monkeypatch.setenv(name, _DSN)
    child = child_env(_ROOT)
    assert _MARK not in repr(child)
    assert set(child) <= {*CARRIED, "PYTHONPATH"}


def test_the_child_imports_this_checkout_first():
    assert child_env(_ROOT, {"PYTHONPATH": "/elsewhere"})["PYTHONPATH"].split(":")[0] == str(_ROOT)


def test_every_suite_that_spawns_a_server_uses_that_environment():
    spawning = [f for f in sorted(_INTEGRATION.glob("*.py")) if "stdio_session(" in f.read_text()]
    assert len(spawning) >= 6, f"the scan matched only {[f.name for f in spawning]}"
    for f in spawning:
        source = f.read_text()
        assert "os.environ" not in source, f"{f.name} hands a child the environment of the shell"
        assert re.search(r"^_ENV = child_env\(_ROOT\)$", source, re.M), f.name
        for call in re.findall(r"stdio_session\(sys\.executable[^)]*\)", source):
            assert re.search(r"env=(_ENV|env)\)$", call), f"{f.name} spawns with {call}"


# ── importing a server ──────────────────────────────────────────────────────────────────────
class _Opened(Exception):
    """The driver was asked for a connection."""


@pytest.fixture
def driver(monkeypatch) -> "list[str]":
    """A driver that refuses every connection and remembers who asked, under a shell full of DSNs."""
    psycopg = pytest.importorskip("psycopg")
    asked: "list[str]" = []

    def connect(dsn: str = "", **_: object) -> None:
        asked.append(dsn)
        raise _Opened

    monkeypatch.setattr(psycopg, "connect", connect)
    for name in ("COGNO_PG_DSN", "COGNO_BOOKKEEPER_DSN", "COGNO_COMPANY_DSN", "COGNO_SCHEDULER_DSN"):
        monkeypatch.setenv(name, _DSN)
    return asked


def test_the_scan_sees_the_servers():
    assert {p.parent.name for p in _SERVERS} >= {"admin", "bookkeeper", "companies", "coordinator",
                                                 "scheduler"}


@pytest.mark.parametrize("server", _SERVERS, ids=lambda p: p.parent.name)
def test_importing_a_server_connects_to_nothing(server, driver):
    spec = importlib.util.spec_from_file_location(f"_fresh_{server.parent.name}_server", server)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)                 # the module's body runs again, from its file
    assert driver == [], "a mere import opened the database the environment names"
    assert callable(module.build_server)


@pytest.mark.parametrize("vertical", ["bookkeeper", "companies", "scheduler"])
@pytest.mark.filterwarnings("ignore:.*found in sys.modules.*:RuntimeWarning")
def test_running_the_same_server_does_open_it(vertical, driver):
    """The control: with these variables the driver IS reached, so an empty list above says something."""
    with pytest.raises(_Opened):
        runpy.run_module(f"cogno_praxis.{vertical}.server", run_name="__main__")
    assert driver == [_DSN]
