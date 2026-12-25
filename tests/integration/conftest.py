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


def why_refused(dsn: str, env: Mapping[str, str] | None = None) -> str:
    """Why these suites may not ``DROP TABLE`` through ``dsn``; ``""`` when they may.

    They may when the connection certainly ends in one of ``_ALLOWED_DATABASES`` on this machine.
    Everything else is refused, a string whose destination is not certain included. The answer
    never carries the string.
    """
    read = _as_the_driver_reads(dsn, env)
    if read is None:
        return "its connection string cannot be read the way the driver reads it"
    if "service" in read or "servicefile" in read:
        return "it goes through a connection service file, which decides the server on its own"
    database = read.get("dbname", "")
    if not database:
        return "it names no database, so the driver would choose one"
    if database not in _ALLOWED_DATABASES:
        shown = repr(database) if re.fullmatch(r"[\w.-]{1,63}", database) else "another database"
        return (f"it opens {shown}, and these suites run only in "
                f"{' or '.join(map(repr, sorted(_ALLOWED_DATABASES)))}")
    for key in ("host", "hostaddr"):
        host = read.get(key, "")
        if host.lower() not in _LOCAL_HOSTS and not host.startswith(("/", "@")):   # a socket is local
            return "its server is not on this machine"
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
    read = _as_the_driver_reads(dsn) or {}
    host = read.get("hostaddr") or read.get("host") or "localhost"
    if host.startswith("/"):
        return os.path.exists(host)
    try:
        with socket.create_connection((host, int(read.get("port") or 5432)), _PROBE_TIMEOUT_S):
            return True
    except (OSError, ValueError):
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
