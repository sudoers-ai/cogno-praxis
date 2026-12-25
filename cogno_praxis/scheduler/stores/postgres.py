"""Postgres ``AppointmentStore`` adapter (psycopg 3).

Follows the ecosystem data standard (see cogno-host DATA_MODEL.md): every row carries the
opaque ``scope`` the host composes, and the high-volume ``appointments`` table is
**``PARTITION BY HASH(scope)``** over N buckets (engram's pattern — zero DDL per tenant).
The scheduler is single-tenant-per-instance, so the adapter is **bound to one scope** at
construction and stamps/filters it on every row; the ``AppointmentStore`` Protocol stays
scope-free. ``pip install cogno-praxis[postgres]``.
"""

from __future__ import annotations

import logging
from typing import Optional

import psycopg

from cogno_praxis.authorship import caller_id, recorded_by
from cogno_praxis.logsafe import id_sha
from cogno_praxis.scheduler.store import ACTIVE_STATUS, Appointment, Host, SlotTakenError

logger = logging.getLogger(__name__)

_ACTIVE = tuple(ACTIVE_STATUS)
# Rendered into the partial index predicate. Built explicitly (sorted, quoted) rather than by
# interpolating the tuple: ``repr`` of a 1-element tuple emits a trailing comma — ``IN ('X',)``
# — which Postgres rejects, and frozenset order is not stable across processes.
_ACTIVE_SQL_LIST = ", ".join(f"'{s}'" for s in sorted(ACTIVE_STATUS))
# Bumped whenever the predicate changes: ``CREATE INDEX IF NOT EXISTS`` matches on NAME only,
# so reusing the name after editing ACTIVE_STATUS would silently keep enforcing the OLD
# predicate. A new name forces the new index to be built.
_SLOT_INDEX = "ux_appt_active_slot_v1"


def _ensure_schema(conn: "psycopg.Connection", partitions: int) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schedule_hosts (
               scope text NOT NULL, host_id text NOT NULL, name text NOT NULL,
               role text NOT NULL DEFAULT '', auto_confirm boolean NOT NULL DEFAULT true,
               PRIMARY KEY (scope, host_id))""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS appointments (
               appointment_id text NOT NULL, scope text NOT NULL, host_id text NOT NULL,
               date text NOT NULL, time text NOT NULL, with_name text NOT NULL,
               status text NOT NULL, cancel_reason text NOT NULL DEFAULT '',
               notes text NOT NULL DEFAULT '',
               guest_id text NOT NULL DEFAULT '', host_name text NOT NULL DEFAULT '',
               persona_id text NOT NULL DEFAULT '',
               service_id text NOT NULL DEFAULT '',
               duration_minutes integer NOT NULL DEFAULT 0,
               value_text text NOT NULL DEFAULT '',
               PRIMARY KEY (appointment_id, scope)
           ) PARTITION BY HASH (scope)""")
    # Migration-safe: add the two-sided-identity columns to a pre-existing table.
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS guest_id text NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS host_name text NOT NULL DEFAULT ''")
    # The same migration-safety, and it is not a formality: `appointments` EXISTS on every
    # deployed box, so the `CREATE TABLE IF NOT EXISTS` above is a no-op there and a column
    # added only inside it would never appear in production.
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS persona_id text NOT NULL DEFAULT ''")
    # The service a slot occupies — additive, nullable-with-default, no backfill: an old
    # row reads ``duration_minutes=0`` and is treated as a fixed slot, exactly as before.
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS service_id text NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS duration_minutes integer NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE appointments ADD COLUMN IF NOT EXISTS value_text text NOT NULL DEFAULT ''")
    for k in range(partitions):
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS appointments_p{k} PARTITION OF appointments "
            f"FOR VALUES WITH (MODULUS {partitions}, REMAINDER {k})")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_appt_scope_host_date "
        "ON appointments (scope, host_id, date)")
    _ensure_slot_uniqueness(conn)
    # The guest-side visibility query (a GUEST's own bookings) is keyed by (scope, guest_id).
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_appt_scope_guest "
        "ON appointments (scope, guest_id)")


def _host(row: tuple) -> Host:
    return Host(host_id=row[0], name=row[1], role=row[2], auto_confirm=row[3])


# The canonical column order for an appointment SELECT (kept in sync with ``_appt``).
_APPT_COLS = ("appointment_id, host_id, date, time, with_name, status, cancel_reason, "
              "notes, guest_id, host_name, persona_id, service_id, duration_minutes, value_text")


def _ensure_slot_uniqueness(conn: "psycopg.Connection") -> None:
    """The atomic guard against double-booking.

    ``book()`` is check-then-insert: it reads ``booked_times`` and then inserts. Two turns for
    the same tenant run concurrently (host locks are per-SESSION, and the scheduler's sync MCP
    tools are dispatched from a threadpool), so both can pass the check and insert the same
    slot. Only a constraint closes that window.

    PARTIAL by design — it must cover only the statuses that still occupy a slot, so
    cancel→rebook and the pile of CANCELED/COMPLETED history rows on a slot stay legal.
    ``scope`` leads the column list because Postgres requires a unique index on a partitioned
    table to contain the partition key.

    Creation can fail for reasons outside our control — pre-existing duplicate rows, another
    process building the same index concurrently (this takes ACCESS EXCLUSIVE on the parent
    and every partition, and ``IF NOT EXISTS`` re-checks nothing after it unblocks), a lock
    timeout, or missing privileges. None of those may take the whole scheduler down at
    construction, so each is logged and the service-level pre-check remains the guard."""
    try:
        conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {_SLOT_INDEX} "                    # nosec B608
            "ON appointments (scope, host_id, date, time) "
            f"WHERE status IN ({_ACTIVE_SQL_LIST})")
    except psycopg.errors.UniqueViolation:
        logger.warning(
            "stage=scheduler event=slot_uniqueness_unavailable reason=duplicate_active_rows "
            "action=%s",
            "SELECT scope,host_id,date,time,count(*) FROM appointments "
            f"WHERE status IN ({_ACTIVE_SQL_LIST}) GROUP BY 1,2,3,4 HAVING count(*)>1")
    except psycopg.errors.DuplicateTable:
        # A sibling process won the race and built it; the index exists, which is all we wanted.
        logger.debug("stage=scheduler event=slot_uniqueness_built_concurrently")
    except psycopg.Error as exc:
        # The SQLSTATE and the class: a Postgres message quotes the row it tripped on.
        logger.warning("stage=scheduler event=slot_uniqueness_unavailable reason=%s error=%s",
                       getattr(exc, "sqlstate", None) or "unknown", type(exc).__name__)


def _slot_taken(exc: "psycopg.errors.UniqueViolation", a: Appointment) -> Exception:
    """Map a unique violation to the domain error — but ONLY the slot one.

    The table has a second unique constraint (the ``(appointment_id, scope)`` primary key), and
    reporting an id collision as "slot taken" would send the caller down the wrong path — it
    would hunt for a conflicting appointment, find none, and then offer the contested slot as
    free. So the primary key is re-raised untouched.

    Postgres reports the violated index of the *partition*, not the parent
    (``appointments_p3_scope_host_id_date_time_idx``, ``appointments_p3_pkey``), so the parent
    index name never appears here — match the ``_pkey`` suffix instead."""
    if str(getattr(exc.diag, "constraint_name", "") or "").endswith("_pkey"):
        return exc
    return SlotTakenError(f"{a.time} on {a.date} is already booked for {a.host_id}")


def _appt(row: tuple) -> Appointment:
    return Appointment(appointment_id=row[0], host_id=row[1], date=row[2], time=row[3],
                       with_name=row[4], status=row[5], cancel_reason=row[6], notes=row[7],
                       guest_id=row[8], host_name=row[9],
                       # POSICIONAL: uma coluna nova em `_APPT_COLS` tem de entrar aqui no mesmo
                       # lugar, ou e lida para o campo seguinte. O `len(row) >` deixa uma linha
                       # curta degradar (uma leitura contra uma base ainda por migrar); nao
                       # torna a ORDEM segura.
                       persona_id=(row[10] or "") if len(row) > 10 else "",
                       service_id=(row[11] or "") if len(row) > 11 else "",
                       duration_minutes=int(row[12] or 0) if len(row) > 12 else 0,
                       value_text=(row[13] or "") if len(row) > 13 else "")


class PgAppointmentStore:
    """A psycopg-backed ``AppointmentStore`` bound to one ``scope`` (the tenant)."""

    def __init__(self, dsn: str, scope: str, *, partitions: int = 8) -> None:
        if not scope or not scope.strip():
            raise ValueError("scope must be a non-empty string")
        self._scope = scope
        self._conn = psycopg.connect(dsn, autocommit=True)
        _ensure_schema(self._conn, partitions)

    def close(self) -> None:
        self._conn.close()

    # ── hosts (catalog write port + seed/admin) ─────────────────────────
    def put_host(self, host: Host) -> None:
        """Persist a host's current state (the Protocol write port used by, e.g.,
        ``set_auto_confirm``). ``get_host`` rebuilds a ``Host`` from a row, so a mutation of
        the returned object is a mutation of a throwaway — it must be written back here, or it
        is lost at the end of the turn. Same idempotent upsert as ``add_host``."""
        self.add_host(host)

    def add_host(self, host: Host) -> None:
        self._conn.execute(
            """INSERT INTO schedule_hosts (scope, host_id, name, role, auto_confirm)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (scope, host_id) DO UPDATE
               SET name = EXCLUDED.name, role = EXCLUDED.role,
                   auto_confirm = EXCLUDED.auto_confirm""",
            (self._scope, host.host_id, host.name, host.role, host.auto_confirm))

    def purge_identity(self, identity_id: str) -> int:
        """Remove every scheduler row tied to a deleted identity (host side, guest side and
        the bookable-catalog entry). Returns the number of appointments removed.

        The parent enforced this with FKs + an explicit ``DELETE FROM schedule.appointments
        WHERE host_identity_id = X OR guest_identity_id = X`` inside ``delete_identity``; here
        the identities table belongs to the HOST's schema (possibly another database), so no
        cross-schema FK can exist — the host calls this on identity deletion instead. Without
        it, a deleted professional's appointments linger and resurface the moment the same
        channel id is ever re-registered (live: a re-onboarded contact promoted to EMPLOYEE
        inherited a week of old test bookings).

        The blanks around an id are not part of it, in the argument or in a row
        (:mod:`cogno_praxis.authorship`), so a row written before ids were trimmed goes too. A
        blank id is nobody's: it removes nothing. :meth:`InMemoryAppointmentStore.purge_identity`
        answers the same."""
        me = caller_id(identity_id)
        if not me:
            return 0
        # The tables only narrow, by containment, and `recorded_by` decides, as in `list`. The two
        # ids are named in the DELETE as well: a row written after these reads goes with the rest.
        booked = [a.appointment_id for a in self.list(guest_id=me)]
        spelled = [identity_id, me, *(host_id for (host_id,) in self._conn.execute(
            "SELECT DISTINCT host_id FROM appointments WHERE scope = %s AND strpos(host_id, %s) > 0 "
            "UNION "
            "SELECT host_id FROM schedule_hosts WHERE scope = %s AND strpos(host_id, %s) > 0",
            (self._scope, me, self._scope, me)).fetchall() if recorded_by(host_id, me))]
        cur = self._conn.execute(
            "DELETE FROM appointments WHERE scope = %s "
            "AND (host_id = ANY(%s) OR guest_id = ANY(%s) OR appointment_id = ANY(%s))",
            (self._scope, spelled, spelled, booked))
        self._conn.execute(
            "DELETE FROM schedule_hosts WHERE scope = %s AND host_id = ANY(%s)",
            (self._scope, spelled))
        return cur.rowcount or 0

    def sync_hosts(self, hosts: "list[Host]") -> None:
        """Make the scope's catalog EXACTLY ``hosts``: upsert each and delete the rest.

        Used when the injected tenant catalog (``COGNO_SCHEDULER_HOSTS``) is authoritative —
        a professional removed on the dashboard must stop being offered/bookable, not linger
        from an old seed (upsert-only left ghost doctors in the catalog). Appointments keep
        their ``host_id`` (history is preserved); only the bookable catalog shrinks.

        **An EMPTY list never deletes.** It used to mean "make the catalog empty" and ran a
        ``DELETE`` with no ``NOT IN`` — the whole scope, in one statement. The list arrives
        from a caller that cannot tell its two meanings apart: ``COGNO_SCHEDULER_HOSTS="[]"``
        is what a host emits both when a tenant really has no bookable professionals AND when
        whatever it asked for the list came back with nothing. One of those readings costs a
        real catalog and no reply undoes it, so the ambiguity is resolved the only way a
        destructive primitive may resolve one: it keeps what is there and says so.

        Shrinking still works, and that is the half worth naming: a NON-empty list removes
        everyone missing from it, so a professional taken off the dashboard still stops being
        bookable. What no longer has a door is "remove the LAST one" — un-flagging the final
        professional leaves them persisted, and emptying the catalog is done by deleting the
        identity (``purge_identity``, the targeted removal the host already calls). A stale
        offer is recoverable by the operator the warning reaches; a deleted catalog is not."""
        if not hosts:
            row = self._conn.execute(
                "SELECT count(*) FROM schedule_hosts WHERE scope = %s",
                (self._scope,)).fetchone()
            kept = int(row[0]) if row else 0
            if kept:
                # Only when there is something to lose. A tenant that legitimately has no
                # professionals would otherwise warn on every start, and a warning that fires
                # for the normal case is one nobody reads on the day it means something.
                logger.warning(
                    "stage=scheduler event=sync_hosts_empty_refused scope_sha=%s kept=%d — "
                    "an empty catalog cannot be told apart from a catalog nobody sent, so the "
                    "persisted professionals were KEPT rather than deleted. Remove them one by "
                    "one (a non-empty list still shrinks) or delete the identity.",
                    id_sha(self._scope), kept)
            return
        for h in hosts:
            self.add_host(h)
        self._conn.execute(
            "DELETE FROM schedule_hosts WHERE scope = %s AND NOT (host_id = ANY(%s))",
            (self._scope, [h.host_id for h in hosts]))

    def list_hosts(self) -> list[Host]:
        rows = self._conn.execute(
            "SELECT host_id, name, role, auto_confirm FROM schedule_hosts "
            "WHERE scope = %s ORDER BY host_id", (self._scope,)).fetchall()
        return [_host(r) for r in rows]

    def get_host(self, host_id: str) -> Optional[Host]:
        row = self._conn.execute(
            "SELECT host_id, name, role, auto_confirm FROM schedule_hosts "
            "WHERE scope = %s AND host_id = %s", (self._scope, host_id)).fetchone()
        return _host(row) if row else None

    # ── appointments ───────────────────────────────────────────────────
    def booked_times(self, host_id: str, date: str) -> set[str]:
        rows = self._conn.execute(
            "SELECT time FROM appointments WHERE scope = %s AND host_id = %s "
            "AND date = %s AND status = ANY(%s)",
            (self._scope, host_id, date, list(_ACTIVE))).fetchall()
        return {r[0] for r in rows}

    def add(self, appointment: Appointment) -> None:
        a = appointment
        try:
            self._insert(self._conn, a)
        except psycopg.errors.UniqueViolation as exc:
            raise _slot_taken(exc, a) from exc

    def _update_row(self, conn: "psycopg.Connection", a: Appointment) -> None:
        """One UPDATE of an appointment row — shared by ``update`` and ``update_if_free``."""
        conn.execute(
            """UPDATE appointments SET host_id = %s, date = %s, time = %s, with_name = %s,
                   status = %s, cancel_reason = %s, notes = %s, guest_id = %s, host_name = %s,
                   service_id = %s, duration_minutes = %s, value_text = %s
               WHERE scope = %s AND appointment_id = %s""",
            (a.host_id, a.date, a.time, a.with_name, a.status, a.cancel_reason, a.notes,
             a.guest_id, a.host_name, a.service_id, a.duration_minutes, a.value_text,
             self._scope, a.appointment_id))

    def _insert(self, conn: "psycopg.Connection", a: Appointment) -> None:
        """One INSERT of an appointment row, columns in ``_APPT_COLS`` order + scope. Shared by
        ``add`` (its own autocommit statement) and ``add_if_free`` (inside the locked transaction),
        so the row shape is written in ONE place."""
        conn.execute(
            """INSERT INTO appointments (appointment_id, scope, host_id, date, time,
                   with_name, status, cancel_reason, notes, guest_id, host_name,
                   persona_id, service_id, duration_minutes, value_text)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (a.appointment_id, self._scope, a.host_id, a.date, a.time, a.with_name,
             a.status, a.cancel_reason, a.notes, a.guest_id, a.host_name, a.persona_id,
             a.service_id, a.duration_minutes, a.value_text))

    def add_if_free(self, appointment: Appointment, *, slot_minutes: int) -> None:
        """Insert a row only if its interval overlaps no ACTIVE booking on the same
        professional/day — the atomic guard for booking by DURATION.

        The fixed-slot adapter leaned on a UNIQUE INDEX over ``(scope, host_id, date, time)``, which
        only catches two bookings that START at the same minute. With variable durations two
        intervals can overlap from DIFFERENT starts (10:00+120 vs 10:30+30), and that index does
        not see them. The decision rule is **first-committer-wins**: a per-(scope, host_id, date)
        ``pg_advisory_xact_lock`` serialises the read-then-insert for ONE professional/day, so two
        concurrent books for the same professional/interval cannot both pass — the first to commit
        wins, the second reads its row and is refused (``SlotTakenError`` → the service's recoverable
        answer with free alternatives). The lock key carries ``host_id``, so a booking for a
        DIFFERENT professional at the same time never waits on this one: both commit.

        An existing row with ``duration_minutes=0`` (a legacy/fixed-slot booking) is measured at
        ``slot_minutes`` via ``COALESCE(NULLIF(...))``. The new row already carries its concrete
        duration (the service resolves it before calling). ``block_schedule`` passes through here
        too. The old unique index stays (harmless, redundant for equal starts)."""
        a = appointment
        try:
            with self._conn.transaction():
                self._lock_and_refuse_overlap(a, slot_minutes)
                self._insert(self._conn, a)
        except psycopg.errors.UniqueViolation as exc:
            raise _slot_taken(exc, a) from exc

    def _lock_and_refuse_overlap(self, a: Appointment, slot_minutes: int) -> None:
        """Inside the caller's transaction: take the per-(scope, host_id, date) advisory lock, read
        the day's ACTIVE intervals (``a`` itself excluded) and raise :class:`SlotTakenError` on an
        overlap. ONE place for the read-under-lock, shared by the insert and the update."""
        start = int(a.time.split(":")[0]) * 60 + int(a.time.split(":")[1])
        end = start + (a.duration_minutes or slot_minutes)
        self._conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"{self._scope}/{a.host_id}/{a.date}",))
        rows = self._conn.execute(
            "SELECT time, COALESCE(NULLIF(duration_minutes, 0), %s) "
            "FROM appointments WHERE scope = %s AND host_id = %s AND date = %s "
            "AND status = ANY(%s) AND appointment_id <> %s",
            (slot_minutes, self._scope, a.host_id, a.date, list(_ACTIVE),
             a.appointment_id)).fetchall()
        for t, dur in rows:
            o_start = int(t.split(":")[0]) * 60 + int(t.split(":")[1])
            o_end = o_start + int(dur)
            if start < o_end and o_start < end:
                raise SlotTakenError(
                    f"{a.time} on {a.date} is already booked for {a.host_id}")

    def update_if_free(self, appointment: Appointment, *, slot_minutes: int) -> None:
        """Rewrite a row that MOVES or REVIVES (reschedule; a status back to the live agenda) only
        if its interval then overlaps no other ACTIVE booking — under the SAME advisory lock as
        :meth:`add_if_free`, so a reschedule and a concurrent book for the same professional/day
        cannot both commit overlapping intervals from different starts (the unique index sees only
        equal starts). A row that is not active occupies nothing: written without the scan."""
        a = appointment
        try:
            with self._conn.transaction():
                if a.status in _ACTIVE:
                    self._lock_and_refuse_overlap(a, slot_minutes)
                self._update_row(self._conn, a)
        except psycopg.errors.UniqueViolation as exc:
            raise _slot_taken(exc, a) from exc

    def get(self, appointment_id: str) -> Optional[Appointment]:
        row = self._conn.execute(
            f"SELECT {_APPT_COLS} FROM appointments WHERE scope = %s AND appointment_id = %s",
            (self._scope, appointment_id)).fetchone()
        return _appt(row) if row else None

    def list(self, *, host_id: Optional[str] = None, guest_id: Optional[str] = None,
             with_name: Optional[str] = None) -> list[Appointment]:
        if guest_id is not None and not caller_id(guest_id):
            return []                    # nobody's bookings: a blank id owns no row, and no block
        sql = f"SELECT {_APPT_COLS} FROM appointments WHERE scope = %s"
        params: list = [self._scope]
        if host_id is not None:
            sql += " AND host_id = %s"
            params.append(host_id)
        if guest_id is not None:
            # The table only narrows: a row whose guest CONTAINS the id, so one stored with a blank
            # around it is among them. `recorded_by` decides, below, as it does in every store.
            sql += " AND strpos(guest_id, %s) > 0"
            params.append(caller_id(guest_id))
        if with_name is not None:
            sql += " AND lower(with_name) = lower(%s)"
            params.append(with_name)
        sql += " ORDER BY date, time"
        found = [_appt(r) for r in self._conn.execute(sql, params).fetchall()]
        if guest_id is None:
            return found
        return [a for a in found if recorded_by(a.guest_id, guest_id)]

    def update(self, appointment: Appointment) -> None:
        a = appointment
        try:
            self._update_row(self._conn, a)
        except psycopg.errors.UniqueViolation as exc:
            raise _slot_taken(exc, a) from exc
