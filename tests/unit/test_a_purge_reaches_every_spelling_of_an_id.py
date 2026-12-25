"""Deleting a person takes their rows however the id was written, and nobody else's.

A row can hold an id with a blank around it and a host can ask with another one. The deletion answers
the count and nothing else, so a row it misses is personal data nobody knows is still there. One table
(``tests/purge_table.py``) runs here on the in-memory store and on the statements of the Postgres one,
over tables that are lists; the integration suite runs it on a real server.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from cogno_praxis.scheduler import InMemoryAppointmentStore
from tests.purge_table import BLANKS, CASE_IDS, CASES, check_purge


class _Cursor:
    """What one statement answered."""

    def __init__(self, found: "list[tuple[Any, ...]]", rowcount: int) -> None:
        self.found, self.rowcount = found, rowcount

    def fetchall(self) -> "list[tuple[Any, ...]]":
        return self.found


class _Tables:
    """A connection over two lists of rows. It reads the statements the store writes, no others: an
    ``INSERT``, and a ``SELECT`` or ``DELETE`` whose ``WHERE`` is the scope and then one ``AND`` or one
    ``OR`` of comparisons. It remembers what it was asked."""

    _TERM = re.compile(r"strpos\((\w+), %s\) > 0|(\w+) = ANY\(%s\)|(\w+) = %s")

    def __init__(self) -> None:
        self.rows: "dict[str, list[dict[str, Any]]]" = {"appointments": [], "schedule_hosts": []}
        self.asked: "list[tuple[str, list[Any]]]" = []

    def execute(self, sql: str, params: Any = ()) -> _Cursor:
        sql, left = " ".join(sql.split()), list(params)
        self.asked.append((sql, list(params)))
        insert = re.match(r"INSERT INTO (\w+) \(([^)]*)\)", sql)
        if insert:
            self.rows[insert[1]].append(dict(zip(insert[2].split(", "), left)))
            return _Cursor([], 1)
        found: "list[tuple[Any, ...]]" = []
        touched = 0
        for part in sql.split(" UNION "):
            read = re.fullmatch(r"(?:DELETE|SELECT (?:DISTINCT )?(.+)) FROM (\w+) WHERE (.+?)"
                                r"(?: ORDER BY [\w, ]+)?", part)
            assert read, f"a statement this double does not read: {part}"
            scope, _, rest = read[3].partition(" AND ")
            assert scope == "scope = %s", f"a statement that is not scoped: {part}"
            first, terms = left.pop(0), [(t, left.pop(0)) for t in self._TERM.finditer(rest)]
            join = any if " OR " in rest else all
            hit = [row for row in self.rows[read[2]] if row["scope"] == first
                   and (not terms or join(self._holds(row, *term) for term in terms))]
            touched += len(hit)
            if part.startswith("DELETE"):
                self.rows[read[2]] = [row for row in self.rows[read[2]] if row not in hit]
            else:
                found += [tuple(row[c] for c in read[1].split(", ")) for row in hit]
        assert not left, f"a parameter this double did not place: {sql}"
        return _Cursor(found, touched)

    @staticmethod
    def _holds(row: "dict[str, Any]", term: "re.Match[str]", value: Any) -> bool:
        contains, among, equal = term.groups()
        if contains:
            return value in row[contains]
        return row[among] in value if among else row[equal] == value


def _postgres(tables: _Tables, scope: str) -> Any:
    pytest.importorskip("psycopg")
    from cogno_praxis.scheduler.stores.postgres import PgAppointmentStore

    store = object.__new__(PgAppointmentStore)             # no connection is opened
    store._scope, store._conn = scope, tables              # type: ignore[assignment]
    return store


@pytest.mark.parametrize("stored, asked, gone", CASES, ids=CASE_IDS)
def test_the_purge_table_in_memory(stored, asked, gone):
    check_purge(InMemoryAppointmentStore(), InMemoryAppointmentStore(), stored, asked, gone)


@pytest.mark.parametrize("stored, asked, gone", CASES, ids=CASE_IDS)
def test_the_purge_table_in_the_statements_of_the_postgres_store(stored, asked, gone):
    tables = _Tables()
    check_purge(_postgres(tables, "acme"), _postgres(tables, "other"), stored, asked, gone)


@pytest.mark.parametrize("blank", BLANKS, ids=repr)
def test_a_blank_id_asks_the_database_nothing(blank):
    tables = _Tables()
    assert _postgres(tables, "acme").purge_identity(blank) == 0
    assert tables.asked == []


def test_a_booking_that_arrives_during_the_purge_goes_with_it():
    """The rows are looked for and then deleted, two statements. The ``DELETE`` still names the id, so
    a booking recorded between the two does not outlive the person."""
    from cogno_praxis.scheduler.store import Appointment

    class _Late(_Tables):
        def execute(self, sql: str, params: Any = ()) -> _Cursor:
            if sql.lstrip().startswith("DELETE FROM appointments"):
                _postgres(self, "acme").add(Appointment("late", "dr", "2026-07-01", "09:00", "Ana",
                                                        guest_id="g-1"))
            return super().execute(sql, params)

    tables = _Late()
    assert _postgres(tables, "acme").purge_identity(" g-1 ") == 1
    assert tables.rows["appointments"] == []
