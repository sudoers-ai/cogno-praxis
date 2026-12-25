"""A safety gate on the database the destructive integration tests target.

The Postgres store tests here are destructive by design — ``_drop_and_store`` opens with
``DROP TABLE appointments CASCADE`` so each test starts from a known schema. That is fine
against a disposable database and catastrophic against a live one.

It is easy to point them at a live one: a dev shell usually already has ``COGNO_PG_DSN``
exported, and copying it into ``COGNO_TEST_PG_DSN`` is a single keystroke away. The
module docstring of ``test_postgres_store.py`` even used to *suggest* a DSN ending in
``/cogno`` — the demo box's live database name.

That is not hypothetical. On 2026-08-04 this suite ran against the live demo database and
dropped ``appointments`` and ``schedule_hosts``; ``cogno-engram``'s equivalent suite, run in
the same batch, dropped ``memories``/``knowledge_nodes``/``knowledge_edges`` and recreated
them with an 8-dimension embedding column against a 768-dimension embedder — an outage of the
memory layer, not just data loss. ``cogno-host`` already had this exact guard and was the only
repo of the three that refused. This is that guard, ported.

Since 2026-08-26 the disposable database is also the DEFAULT destination: with
``COGNO_TEST_PG_DSN`` unset, ``resolve_test_dsn`` aims at ``cogno_praxis_test`` on the local
server the shell already points at, and returns ``""`` (→ the old skip) when nothing is
listening there. Nobody types a database name, so nobody can type the wrong one.
"""

from __future__ import annotations

import os
import re
import socket
from collections.abc import Mapping
from functools import lru_cache
from urllib.parse import quote, urlsplit, urlunsplit

import pytest

# The databases these suites may DROP TABLE in, by EXACT name. A name that merely contains the word
# ("latest" does) says nothing about whether somebody is willing to lose what is inside.
_TEST_DATABASE = "cogno_praxis_test"
_ALLOWED_DATABASES = frozenset({"cogno_praxis_test"})
_DSN_ENV = "COGNO_TEST_PG_DSN"

# Only a server on this machine. A test database's name on somebody's managed instance is not
# ours to drop, whoever typed the address.
_LOCAL_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1", "0.0.0.0"})

# The variables this package reads a database in use from. The name of a disposable database is not
# proof that nobody lives in it: when one of these opens that very database, somebody does.
_LIVE_DSN_ENVS = ("COGNO_PG_DSN", "COGNO_BOOKKEEPER_DSN", "COGNO_COMPANY_DSN", "COGNO_SCHEDULER_DSN")

# What libpq takes from the environment when the string leaves it out, among the keywords that
# decide WHERE a connection goes.
_FROM_THE_ENVIRONMENT = {"service": "PGSERVICE", "dbname": "PGDATABASE", "host": "PGHOST",
                         "hostaddr": "PGHOSTADDR", "port": "PGPORT"}


def _as_the_driver_reads(dsn: str, env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """``dsn`` as libpq will open it, keyword by keyword; ``None`` when that cannot be known.

    The string is read by the driver's own parser, never by its look: the path of a URL is not
    where a connection goes when a query parameter says otherwise, and a keyword/value string has
    no path at all. No parser (the driver is not installed) and a string it rejects are both
    ``None``, and the parser's own message is dropped: it can quote the password.
    """
    env = os.environ if env is None else env
    try:
        from psycopg.pq import Conninfo                    # libpq's own PQconninfoParse
    except ImportError:
        return None
    try:
        read = {option.keyword.decode(): option.val.decode()
                for option in Conninfo.parse(dsn.encode()) if option.val is not None}
    except Exception:       # noqa: BLE001 — whatever the parser refuses, nothing here can vouch for
        return None
    for key, variable in _FROM_THE_ENVIRONMENT.items():
        if key not in read and env.get(variable) is not None:
            read[key] = env[variable]
    return read


def _is_local(host: str) -> bool:
    """Whether ONE host is this machine: the loopback, no host at all, or a socket."""
    return host.lower() in _LOCAL_HOSTS or host.startswith(("/", "@"))


def _port(written: str) -> int | str:
    """The port as the driver reads it: a number, so ``05432`` is 5432. What is not a number opens
    nothing and stays as it was written."""
    try:
        return int(written)
    except ValueError:
        return written


def _servers(read: Mapping[str, str]) -> list[tuple[str, int | str]]:
    """Every ``(host, port)`` the driver may open: both are lists, and it tries them in turn."""
    hosts = (read.get("hostaddr") or read.get("host") or "").split(",")
    ports = (read.get("port") or "").split(",")
    if len(ports) == 1:                                     # one port serves every host
        ports = ports * len(hosts)
    return [(host or "localhost", _port(port or "5432")) for host, port in zip(hosts, ports)]


def _in_use(read: Mapping[str, str], env: Mapping[str, str]) -> str:
    """The variable of ``_LIVE_DSN_ENVS`` that opens the database ``read`` opens; ``""`` when none.

    The same database is the same name behind the same port. The host is not compared: one machine
    answers to many names, and which of them are this one is not something a string says. A variable
    whose destination cannot be read may open it, so it counts.
    """
    ports = {port for _, port in _servers(read)}
    for variable in _LIVE_DSN_ENVS:
        dsn = (env.get(variable) or "").strip()
        if not dsn:
            continue
        live = _as_the_driver_reads(dsn, env)
        if live is None or "service" in live or "servicefile" in live:
            return variable
        name = live.get("dbname") or live.get("user") or env.get("PGUSER")     # libpq's own default
        if name == read.get("dbname") and ports & {port for _, port in _servers(live)}:
            return variable
    return ""


def _shown(database: str, dsn: str) -> str:
    """The name of a refused database, as the refusal may print it.

    The parser ends the address of a URL at its first slash, so a password with a slash nobody escaped
    is cut there and a piece of it is read as the database. The ``@`` that should have ended the
    password is then past that slash: such a name is not repeated, nor is one with odd characters.
    """
    cut_inside_the_password = "@" in dsn.partition("://")[2].partition("/")[2]
    if cut_inside_the_password or not re.fullmatch(r"[\w.-]{1,63}", database):
        return "another database"
    return repr(database)


def why_refused(dsn: str, env: Mapping[str, str] | None = None) -> str:
    """Why these suites may not ``DROP TABLE`` through ``dsn``; ``""`` when they may.

    They may when the connection certainly ends in one of ``_ALLOWED_DATABASES`` on this machine,
    whichever of its servers answers, and that database is not the one in use. Everything else is
    refused, a string whose destination is not certain included. The answer never carries the string.
    """
    env = os.environ if env is None else env
    read = _as_the_driver_reads(dsn, env)
    if read is None:
        return "its connection string cannot be read the way the driver reads it"
    if "service" in read or "servicefile" in read:
        return "it goes through a connection service file, which decides the server on its own"
    database = read.get("dbname", "")
    if not database:
        return "it names no database, so the driver would choose one"
    if database not in _ALLOWED_DATABASES:
        return (f"it opens {_shown(database, dsn)}, and these suites run only in "
                f"{' or '.join(map(repr, sorted(_ALLOWED_DATABASES)))}")
    if not all(_is_local(host) for key in ("host", "hostaddr") for host in read.get(key, "").split(",")):
        return "its server is not on this machine"
    variable = _in_use(read, env)
    if variable:
        return f"it cannot be told apart from the database {variable} opens"
    return ""


def names_a_test_database(dsn: str, env: Mapping[str, str] | None = None) -> bool:
    """Whether ``dsn`` targets a database safe to DROP TABLE in — see :func:`why_refused`.

    Split out from the collection hook so the rule is unit-testable: the hook ends in
    ``pytest.exit``, which cannot be exercised from inside the same run.
    """
    return not why_refused(dsn, env)


# ── the disposable database is the DEFAULT, not something you have to remember ───────────
#
# The guard above turns the 2026-08-04 mistake into a refusal, but it still leaves the
# person to TYPE a DSN — and the shape that did the damage is the one a dev shell hands
# you. So stop asking. With COGNO_TEST_PG_DSN unset the suite now aims at
# `cogno_praxis_test` on whatever LOCAL server the shell already points at.
#
# The database name is the part that is never carried across: `_for_test_database`
# OVERWRITES it. Handing this function the exact DSN that caused the outage returns the
# disposable one — which is what `tests/unit/test_integration_db_guard.py` pins, in both
# directions.
_PROBE_TIMEOUT_S = 0.5


def _for_test_database(dsn: str) -> str:
    """``dsn`` with its database name REPLACED by this repo's disposable one."""
    return urlunsplit(urlsplit(dsn)._replace(path=f"/{_TEST_DATABASE}"))


def default_test_dsn(env: Mapping[str, str] | None = None) -> str:
    """Where the DSN-using tests go when nobody names a database.

    Server and credentials come from the ambient `COGNO_PG_DSN` when it is local, else from
    libpq's own `PG*` variables (whose defaults are what CI's postgres service container
    serves). The database is always `_TEST_DATABASE` — there is no input that changes it: an
    ambient DSN that would open anything else once renamed, or that is not local, is not adopted.
    """
    env = os.environ if env is None else env
    ambient = (env.get("COGNO_PG_DSN") or "").strip()
    if ambient and not why_refused(_for_test_database(ambient), env):
        return _for_test_database(ambient)
    host = env.get("PGHOST") or "localhost"
    return (f"postgresql://{env.get('PGUSER') or 'postgres'}:"
            f"{env.get('PGPASSWORD') or 'postgres'}@"
            f"{quote(host, safe='') if host.startswith('/') else host}:"
            f"{env.get('PGPORT') or '5432'}/{_TEST_DATABASE}")


@lru_cache(maxsize=None)
def _server_is_listening(dsn: str) -> bool:
    """Whether something answers at ``dsn``'s address — a TCP probe, no query, no auth.

    Keeps the old ergonomics: with no server around, the modules skip exactly as they did
    when the variable was simply unset. A box with no Postgres must not go red.
    """
    for host, port in _servers(_as_the_driver_reads(dsn) or {}):
        if host.startswith("/"):
            if os.path.exists(host):
                return True
            continue
        try:
            with socket.create_connection((host, int(port)), _PROBE_TIMEOUT_S):
                return True
        except (OSError, ValueError):
            continue
    return False


def resolve_test_dsn(env: Mapping[str, str] | None = None) -> str:
    """The DSN the DSN-using tests run against; ``""`` means skip.

    An explicit COGNO_TEST_PG_DSN wins — including a dangerous one, which is the whole
    point: it must reach the collection guard by name rather than be silently corrected.
    """
    env = os.environ if env is None else env
    explicit = (env.get(_DSN_ENV) or "").strip()
    if explicit:
        return explicit
    fallback = default_test_dsn(env)
    if why_refused(fallback, env):
        return ""                    # nobody named a database, and this one is not certainly ours
    return fallback if _server_is_listening(fallback) else ""


def pytest_collection_modifyitems(items) -> None:
    """Abort when a DSN-using test is about to run anywhere but a disposable database.

    Checks the RESOLVED DSN, not the raw variable: the guard has to inspect the same string
    the fixtures will open, or the two can drift apart and only one of them is checked.

    Fires on COLLECTION, not on every session in this directory. Four of the six modules
    here (the MCP-over-stdio ones) never open a Postgres connection, and a stale
    ``COGNO_TEST_PG_DSN`` in someone's shell must not stop them: a guard annoying enough to
    be worked around is a guard that stops guarding. The trigger is a collected test whose
    module reads the DSN — those are the ones that ``DROP TABLE``.

    An unreachable server resolves to ``""``: those modules skip on their own, as before.
    """
    dsn = resolve_test_dsn()
    refusal = why_refused(dsn) if dsn else ""
    if not refusal:
        return
    if not any(getattr(getattr(i, "module", None), "DSN", None) for i in items):
        return                                   # nothing collected would touch that database
    pytest.exit(
        f"refusing to run: {_DSN_ENV} is not a place to DROP TABLE in: {refusal}. These tests "
        f"drop and recreate their tables, which would destroy real data there. Unset {_DSN_ENV} "
        f"and the suite aims at {_TEST_DATABASE!r} on the local server by itself.",
        returncode=pytest.ExitCode.USAGE_ERROR,
    )
