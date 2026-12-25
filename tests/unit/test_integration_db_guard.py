"""The destructive-suite guard, exercised where CI actually runs it.

``tests/integration/conftest.py`` refuses to let the ``DROP TABLE`` suite run anywhere but the
disposable database, on this machine, as the driver itself will open the string. The rule is
asserted here, in the unit tree, and nothing below opens a connection.

The case that motivated it: on 2026-08-04 the integration suite ran with
``COGNO_TEST_PG_DSN`` pointing at the live demo database ``.../cogno`` and dropped
``appointments`` and ``schedule_hosts``.
"""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path

import pytest

_CONFTEST = Path(__file__).resolve().parents[1] / "integration" / "conftest.py"


def _conftest():
    spec = importlib.util.spec_from_file_location("_praxis_integ_conftest", _CONFTEST)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _guard():
    return _conftest().names_a_test_database


def test_refuses_the_live_database_name():
    # the exact DSN shape that did the damage — the demo box's live database
    assert not _guard()("postgresql://postgres:pw@localhost:55435/cogno")


def test_refuses_when_only_the_password_says_test():
    # the old module docstring suggested `postgresql://postgres:test@host:55432/cogno`:
    # "test" appears in the DSN, but the DATABASE is live. Matching the whole string would
    # have let exactly that through.
    assert not _guard()("postgresql://postgres:test@localhost:55432/cogno")


def test_accepts_a_throwaway_database():
    assert _guard()("postgresql://postgres:pw@localhost:55435/cogno_praxis_test")


# ── the destination is what the driver opens, not what the string looks like ─────────────
_OURS = "cogno_praxis_test"
_SAFE = f"postgresql://u:pw@localhost:5432/{_OURS}"

REFUSED = {
    # a name is allowed or it is not: containing the word is not being on the list
    "latest": ("postgresql://u:pw@localhost/latest", {}, "'latest'"),
    "longer name": (f"postgresql://u:pw@localhost/{_OURS}_2", {}, "it opens"),
    "other case": (f"postgresql://u:pw@localhost/{_OURS.upper()}", {}, "it opens"),
    "trailing blank": (f"postgresql://u:pw@localhost/{_OURS}%20", {}, "it opens"),
    # the path is not where the connection goes
    "dbname parameter": (f"{_SAFE}?dbname=cogno", {}, "'cogno'"),
    "encoded dbname parameter": (f"{_SAFE}?dbname=cog%6Eo", {}, "'cogno'"),
    "encoded path": ("postgresql://u:pw@localhost/%63ogno", {}, "'cogno'"),
    "blank dbname parameter": (f"{_SAFE}?dbname=", {}, "names no database"),
    # a keyword/value string has no path at all
    "keywords": (f"host=localhost dbname=cogno application_name={_OURS}", {}, "'cogno'"),
    "keyword twice": (f"dbname={_OURS} host=localhost dbname=cogno", {}, "'cogno'"),
    "keywords in the name": (f"postgresql://localhost/dbname=x%20password=pw%20{_OURS}", {},
                             "another database"),
    # what the string leaves out, the environment fills
    "PGDATABASE": ("postgresql://u:pw@localhost", {"PGDATABASE": "cogno"}, "'cogno'"),
    "no name anywhere": ("postgresql://u:pw@localhost/", {}, "names no database"),
    "blank name wins": ("host=localhost dbname=''", {"PGDATABASE": _OURS}, "names no database"),
    # a service file decides on its own
    "service parameter": (f"{_SAFE}?service=main", {}, "service file"),
    "service keyword": (f"service=main dbname={_OURS} host=localhost", {}, "service file"),
    "PGSERVICE": (_SAFE, {"PGSERVICE": "main"}, "service file"),
    # the right name on somebody else's server
    "remote host": (f"postgresql://u:pw@example.com/{_OURS}", {}, "not on this machine"),
    "host parameter": (f"{_SAFE}?host=db.example.com", {}, "not on this machine"),
    "hostaddr parameter": (f"{_SAFE}?hostaddr=192.0.2.7", {}, "not on this machine"),
    "PGHOSTADDR": (_SAFE, {"PGHOSTADDR": "192.0.2.7"}, "not on this machine"),
    "PGHOST": (f"postgresql:///{_OURS}", {"PGHOST": "db.example.com"}, "not on this machine"),
    "one of two hosts": (f"postgresql://localhost,db.example.com/{_OURS}", {}, "not on this machine"),
    # a list of hosts is tried in turn, so every one of them has to be here
    "a socket and a remote": (f"host=/x,db.example.com dbname={_OURS}", {}, "not on this machine"),
    "a remote and a socket": (f"host=db.example.com,/x dbname={_OURS}", {}, "not on this machine"),
    "two remotes": (f"host=a,b dbname={_OURS}", {}, "not on this machine"),
    "an abstract socket and a remote": (f"host=@x,db.example.com dbname={_OURS}", {},
                                        "not on this machine"),
    "a list of addresses": (f"{_SAFE}?hostaddr=127.0.0.1,192.0.2.7", {}, "not on this machine"),
    "a list in PGHOST": (f"postgresql:///{_OURS}", {"PGHOST": "/x,db.example.com"},
                         "not on this machine"),
    # the name is ours and somebody uses it: the database in use, however each string spells it
    "in use": (_SAFE, {"COGNO_PG_DSN": _SAFE}, "the database COGNO_PG_DSN opens"),
    "in use, another host name": (_SAFE, {"COGNO_PG_DSN": f"postgresql://x@127.0.0.1/{_OURS}"},
                                  "the database COGNO_PG_DSN opens"),
    "in use, as keywords": (_SAFE, {"COGNO_PG_DSN": f"host=/tmp dbname={_OURS}"},
                            "the database COGNO_PG_DSN opens"),
    "in use, one of two ports": (_SAFE, {"COGNO_PG_DSN": f"host=/a,/b port=1,5432 dbname={_OURS}"},
                                 "the database COGNO_PG_DSN opens"),
    # the driver reads a port as a number, however it is written
    "in use, a port with a zero in front": (
        _SAFE, {"COGNO_PG_DSN": f"postgresql://localhost:05432/{_OURS}"},
        "the database COGNO_PG_DSN opens"),
    "in use, our own port with a zero in front": (
        f"host=localhost port=05432 dbname={_OURS}", {"COGNO_PG_DSN": _SAFE},
        "the database COGNO_PG_DSN opens"),
    "in use, PGPORT with a zero in front": (
        f"postgresql://localhost/{_OURS}", {"PGPORT": "05432", "COGNO_PG_DSN": _SAFE},
        "the database COGNO_PG_DSN opens"),
    "in use, a list of ports with a zero in front": (
        _SAFE, {"COGNO_PG_DSN": f"host=/a,/b port=1,005432 dbname={_OURS}"},
        "the database COGNO_PG_DSN opens"),
    "in use, blanks around the port": (
        _SAFE, {"COGNO_PG_DSN": f"host=localhost port=' 5432 ' dbname={_OURS}"},
        "the database COGNO_PG_DSN opens"),
    "in use, named by the user": (_SAFE, {"COGNO_PG_DSN": f"postgresql://{_OURS}@localhost"},
                                  "the database COGNO_PG_DSN opens"),
    "in use, through a service": (_SAFE, {"COGNO_PG_DSN": "service=main"},
                                  "the database COGNO_PG_DSN opens"),
    "in use, unreadable": (_SAFE, {"COGNO_PG_DSN": "mysql://x:pw@localhost/y"},
                           "the database COGNO_PG_DSN opens"),
    # what the driver cannot read, nobody can vouch for
    "blank": ("", {}, "names no database"),
    "a bare name": (_OURS, {}, "cannot be read"),
    "unknown parameter": (f"{_SAFE}?nonsense=1", {}, "cannot be read"),
    "another scheme": (f"mysql://u:pw@localhost/{_OURS}", {}, "cannot be read"),
}

ACCEPTED = {
    "url": (_SAFE, {}),
    "short scheme": (f"postgres://127.0.0.1/{_OURS}", {}),
    "ipv6": (f"postgresql://[::1]:5432/{_OURS}", {}),
    "encoded": ("postgresql://localhost/cogno%5Fpraxis%5Ftest", {}),
    "socket": (f"postgresql://%2Fvar%2Frun%2Fpostgresql/{_OURS}", {}),
    "socket parameter": (f"postgresql://u:pw@/{_OURS}?host=/tmp/pg", {}),
    "keywords": (f"host=localhost port=5432 user=u password=pw dbname={_OURS}", {}),
    "PGDATABASE": ("postgresql://u:pw@localhost", {"PGDATABASE": _OURS}),
    "the string wins": (_SAFE, {"PGDATABASE": "cogno", "PGHOST": "db.example.com"}),
    "two hosts, both here": (f"host=/tmp/pg,localhost,127.0.0.1 dbname={_OURS}", {}),
    "another database in use": (_SAFE, {"COGNO_PG_DSN": "postgresql://u:pw@localhost:5432/cogno"}),
    "a port that is no number opens nothing": (
        _SAFE, {"COGNO_PG_DSN": f"host=localhost port=abc dbname={_OURS}"}),
    "the same name on another port": (_SAFE, {"COGNO_PG_DSN": f"postgresql://localhost:6000/{_OURS}"}),
    "a blank variable": (_SAFE, {"COGNO_PG_DSN": "  "}),
}


@pytest.mark.parametrize("dsn, env, why", REFUSED.values(), ids=list(REFUSED))
def test_what_does_not_certainly_open_our_database_is_refused(dsn, env, why):
    m = _conftest()
    assert why in m.why_refused(dsn, env)
    assert not m.names_a_test_database(dsn, env)
    assert "pw" not in m.why_refused(dsn, env), "the refusal quoted the password"


@pytest.mark.parametrize("dsn", [
    f"postgresql://u:pw/leaked?host=@localhost/{_OURS}",
    f"postgresql://u:pw/leaked?host=x@localhost:5432/{_OURS}",
    "postgresql://u:pw/leaked?application_name=@localhost:5432/cogno",
    "postgres://u:p@pw/leaked?host=y@localhost/cogno",
    "postgresql://pw/leaked?host=@localhost/cogno"],
    ids=["empty host", "a host", "another parameter", "an at sign before it", "no user"])
def test_a_password_split_by_the_parser_is_not_repeated_as_a_name(dsn):
    """A slash nobody escaped ends the address inside the password, and the piece after it is what the
    driver takes for the database: the refusal does not print it."""
    m = _conftest()
    assert (m._as_the_driver_reads(dsn, {}) or {}).get("dbname") == "leaked", "the premise"
    why = m.why_refused(dsn, {})
    assert "it opens another database" in why
    assert "leaked" not in why and "pw" not in why


def test_a_name_that_is_certainly_a_name_is_still_said():
    # an escaped slash, and an address with a password that needs no escaping
    for dsn in ("postgresql://u:pw%2Fx@localhost/cogno", "postgresql://u:p?w@localhost:5432/cogno",
                "postgresql:///cogno?host=/tmp", "host=localhost password=p@w/x dbname=cogno"):
        assert "it opens 'cogno'" in _conftest().why_refused(dsn, {}), dsn


@pytest.mark.parametrize("variable", ["COGNO_PG_DSN", "COGNO_BOOKKEEPER_DSN", "COGNO_COMPANY_DSN",
                                      "COGNO_SCHEDULER_DSN"])
def test_every_variable_a_server_of_this_package_reads_names_a_database_in_use(variable):
    assert variable in _conftest().why_refused(_SAFE, {variable: _SAFE})


@pytest.mark.parametrize("dsn, env", ACCEPTED.values(), ids=list(ACCEPTED))
def test_what_certainly_opens_our_database_is_accepted(dsn, env):
    assert _conftest().why_refused(dsn, env) == ""


def test_the_real_environment_is_the_one_read_by_default(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.7")
    assert not _guard()(_SAFE)


def test_without_the_driver_nothing_can_be_read_and_nothing_is_accepted(monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg.pq", None)
    assert "cannot be read" in _conftest().why_refused(_SAFE, {})


# ── blast radius: it aborts the dangerous run, not every run ─────────────────────────────
#
# Four of the six integration modules (the MCP-over-stdio ones) never open a Postgres
# connection. A stale COGNO_TEST_PG_DSN must not stop those: a guard annoying enough to be
# worked around is a guard that stops guarding. Subprocesses, because the abort ends the
# session it fires in.

_LIVE_DSN = "postgresql://x:y@localhost:5432/cogno"


def _run(target: str):
    import os
    import subprocess
    import sys
    return subprocess.run(
        [sys.executable, "-m", "pytest", target, "-q", "-p", "no:cacheprovider",
         "--co", "-q"],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True,
        env={**os.environ, "COGNO_TEST_PG_DSN": _LIVE_DSN},
    )


def test_a_live_dsn_does_not_block_the_mcp_tests():
    r = _run("tests/integration/test_scheduler_via_mcp.py")
    assert "refusing to run" not in r.stdout, r.stdout[-1500:]
    assert r.returncode == 0, r.stdout[-1500:]


def test_a_live_dsn_does_block_the_destructive_module():
    """``--co`` opens no connection — so if the abort still fires, it fired FIRST.

    That distinction is the whole guard: a check that runs inside a fixture has already let
    ``pytest`` reach the point where the next statement is ``DROP TABLE``. ``cogno-host``
    carried exactly that shape (a session-scoped autouse fixture) until 2026-08-26.
    """
    r = _run("tests/integration/test_postgres_store.py")
    assert "refusing to run" in r.stdout, r.stdout[-1500:]
    assert "cogno" in r.stdout, "the abort must NAME the database it refused"
    assert r.returncode != 0


# ── the convention the guard rests on ────────────────────────────────────────────────────
#
# The trigger is a collected test whose module exposes a module-level ``DSN``. That makes the
# guard fail OPEN for a future module that reads COGNO_TEST_PG_DSN some other way — it would
# connect, DROP, and never trip the abort. Assert the convention instead of trusting it.

def test_every_module_reading_the_dsn_exposes_it_as_a_module_attribute():
    import re

    integ = Path(__file__).resolve().parents[1] / "integration"
    scanned = [f for f in sorted(integ.glob("test_*.py"))
               if "COGNO_TEST_PG_DSN" in f.read_text() or "resolve_test_dsn" in f.read_text()]
    offenders = [f.name for f in scanned if not re.search(r"^DSN\s*=", f.read_text(), re.M)]
    # A scan that matches nothing passes for free. Since the modules stopped reading the
    # variable directly (they call `resolve_test_dsn` now), the match term is the thing that
    # can silently go stale — so assert it still finds them.
    assert len(scanned) >= 2, f"the scan matched only {[f.name for f in scanned]}"
    assert not offenders, (
        f"{offenders} read COGNO_TEST_PG_DSN but expose no module-level `DSN`, so "
        f"pytest_collection_modifyitems in tests/integration/conftest.py cannot see them "
        f"and would let a DROP TABLE run against a live database."
    )


# ── the disposable database is the DEFAULT ───────────────────────────────────────────────
#
# Owner, 2026-08-26: "Já temos um test só para os testes de integração, isso deveria ser
# padrão." The guard turned the 2026-08-04 mistake into a refusal; this turns it into
# something nobody has to remember. What makes it safe is not a check but a construction:
# the database name is never carried in from anywhere, it is written.

def test_the_default_is_always_the_disposable_database():
    m = _conftest()
    # the very DSN that caused the outage, handed in as the ambient one
    got = m.default_test_dsn({"COGNO_PG_DSN": "postgresql://postgres:pw@localhost:55435/cogno"})
    assert got == "postgresql://postgres:pw@localhost:55435/cogno_praxis_test"
    assert m.names_a_test_database(got)


def test_the_default_keeps_the_server_and_credentials_it_was_given():
    # host, port, user and password ride across — only the database is replaced. Otherwise
    # "the default" would mean "a server nobody is running", i.e. a permanent skip.
    got = _conftest().default_test_dsn({"COGNO_PG_DSN": "postgresql://u:p@localhost:6000/cogno"})
    assert got == "postgresql://u:p@localhost:6000/cogno_praxis_test"


def test_no_ambient_dsn_falls_back_to_libpq_defaults_which_is_what_ci_serves():
    m = _conftest()
    assert m.default_test_dsn({}) == "postgresql://postgres:postgres@localhost:5432/cogno_praxis_test"
    assert m.default_test_dsn({"PGHOST": "db", "PGPORT": "6543", "PGUSER": "u", "PGPASSWORD": "s"}) \
        == "postgresql://u:s@db:6543/cogno_praxis_test"


def test_a_REMOTE_ambient_dsn_is_not_adopted():
    """`cogno_praxis_test` on someone's managed instance is not ours to create, let alone DROP."""
    got = _conftest().default_test_dsn({"COGNO_PG_DSN": "postgresql://u:p@db.prod.example.com:5432/cogno"})
    assert "prod.example.com" not in got
    assert got == "postgresql://postgres:postgres@localhost:5432/cogno_praxis_test"


def test_every_default_names_a_test_database_whatever_the_environment_says():
    m = _conftest()
    for env in ({}, {"COGNO_PG_DSN": _LIVE_DSN}, {"COGNO_PG_DSN": "postgresql:///cogno"},
                {"PGHOST": "h", "COGNO_PG_DSN": "postgresql://a:b@127.0.0.1/postgres"},
                {"COGNO_PG_DSN": "postgresql://a:b@localhost/x?dbname=cogno"},
                {"COGNO_PG_DSN": "postgresql://a:b@localhost/x?host=db.example.com"},
                {"COGNO_PG_DSN": "host=localhost dbname=cogno"},
                {"PGDATABASE": "cogno"}):
        assert m.names_a_test_database(m.default_test_dsn(env), env), env


@pytest.mark.parametrize("env", [
    {"PGHOST": "db.example.com"}, {"PGHOSTADDR": "192.0.2.7"}, {"PGSERVICE": "main"}],
    ids=lambda env: next(iter(env)))
def test_a_default_that_is_not_certainly_ours_is_a_skip_and_is_never_probed(env, monkeypatch):
    # Nobody named a database, so there is nothing to refuse out loud, and nothing to connect to.
    m = _conftest()
    monkeypatch.setattr(m, "_server_is_listening", lambda dsn: pytest.fail("it was probed"))
    assert m.resolve_test_dsn(env) == ""


def test_the_default_is_the_one_database_on_the_list():
    # `_TEST_DATABASE` and the allow-list are two halves of one rule; if the constant were ever
    # renamed alone, the default would build a DSN its own guard refuses.
    m = _conftest()
    assert m._ALLOWED_DATABASES == {m._TEST_DATABASE} == {_OURS}


def test_the_default_is_a_skip_when_somebody_uses_the_disposable_database(monkeypatch):
    m = _conftest()
    monkeypatch.setattr(m, "_server_is_listening", lambda dsn: pytest.fail("it was probed"))
    assert m.resolve_test_dsn({"COGNO_PG_DSN": _SAFE}) == ""


class _Dialled:
    """``socket.create_connection`` that opens nothing: the addresses in ``up`` answer."""

    def __init__(self, *up: "tuple[str, int]") -> None:
        self.up, self.asked = up, []

    def __call__(self, address, timeout=None):
        self.asked.append(address)
        if address not in self.up:
            raise ConnectionRefusedError(111, "refused")
        return contextlib.nullcontext()


@pytest.mark.parametrize("up, listening, asked", [
    ([("127.0.0.1", 6001)], True, [("localhost", 6000), ("127.0.0.1", 6001)]),
    ([("localhost", 6000)], True, [("localhost", 6000)]),
    ([], False, [("localhost", 6000), ("127.0.0.1", 6001)])],
    ids=["the first refuses", "the first answers", "both refuse"])
def test_the_probe_tries_each_server_of_a_list_as_the_driver_does(up, listening, asked, monkeypatch):
    m, dialled = _conftest(), _Dialled(*up)
    monkeypatch.setattr(m.socket, "create_connection", dialled)
    dsn = f"postgresql://localhost:06000,127.0.0.1:6001/{_OURS}"
    assert m._server_is_listening(dsn) is listening
    assert dialled.asked == asked


def test_the_probe_goes_past_a_socket_that_is_not_there_and_a_port_that_is_no_number(monkeypatch, tmp_path):
    m, dialled = _conftest(), _Dialled(("localhost", 6001))
    monkeypatch.setattr(m.socket, "create_connection", dialled)
    assert m._server_is_listening(f"host={tmp_path}/gone,localhost,localhost port=1,abc,6001 dbname={_OURS}")
    assert dialled.asked == [("localhost", 6001)]
    assert m._server_is_listening(f"host={tmp_path} dbname={_OURS}"), "the folder of a socket is there"


def test_an_explicit_dsn_still_wins_including_a_dangerous_one():
    # It must NOT be quietly corrected: the collection guard has to see it and say the name
    # out loud, or the person keeps a live DSN in their shell and never learns.
    assert _conftest().resolve_test_dsn({"COGNO_TEST_PG_DSN": _LIVE_DSN}) == _LIVE_DSN


def test_nothing_listening_means_skip_exactly_as_before():
    # port 1 answers nowhere; the modules' own `skipif(not DSN)` then does what it always did
    assert _conftest().resolve_test_dsn({"COGNO_PG_DSN": "postgresql://u:p@127.0.0.1:1/cogno"}) == ""
