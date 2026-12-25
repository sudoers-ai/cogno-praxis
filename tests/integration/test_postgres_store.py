"""Integration: the Postgres AppointmentStore against a real Postgres.

Needs no DSN: the suite aims at ``cogno_praxis_test`` on the local server by itself and
auto-skips when nothing is listening there (see ``conftest.resolve_test_dsn``).
``COGNO_TEST_PG_DSN`` overrides. These tests ``DROP TABLE``, so it must open that same database
on this machine or ``conftest.py`` aborts the run at collection — the example this docstring
used to carry ended in ``/cogno``, the demo box's LIVE database.

Proves the full scheduler flow round-trips through Postgres, the ``appointments`` table is
HASH(scope)-partitioned, and scope isolates tenants.
"""

from __future__ import annotations

import logging
import threading
from datetime import date

import pytest

psycopg = pytest.importorskip("psycopg")

from tests.integration.conftest import resolve_test_dsn  # noqa: E402

DSN = resolve_test_dsn()      # COGNO_TEST_PG_DSN, else `cogno_praxis_test` on the local server
pytestmark = pytest.mark.skipif(not DSN, reason="no Postgres reachable (see tests/integration/conftest.py)")

from cogno_praxis.scheduler import Host, SchedulerService            # noqa: E402
from cogno_praxis.scheduler.catalog import KIND_SERVICE, CatalogItem  # noqa: E402
from cogno_praxis.scheduler.service import SchedulerError            # noqa: E402
from cogno_praxis.scheduler.store import Appointment                 # noqa: E402
from cogno_praxis.scheduler.stores.postgres import PgAppointmentStore  # noqa: E402
from tests.purge_table import CASE_IDS, CASES, check_purge           # noqa: E402

_TODAY = date(2026, 6, 30)   # Tuesday → 2026-07-01 is a working Wednesday


def _drop_and_store(scope: str) -> PgAppointmentStore:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS appointments CASCADE")
        c.execute("DROP TABLE IF EXISTS schedule_hosts CASCADE")
    return PgAppointmentStore(DSN, scope)


def test_full_scheduler_flow_through_postgres():
    store = _drop_and_store("acme")
    store.add_host(Host("dr_silva", "Dr. Tavorin", "GP"))
    svc = SchedulerService(store, today=lambda: _TODAY)

    appt = svc.book("dr_silva", "2026-07-01", "09:00", "Zilda")
    assert appt.status == "CONFIRMED"                       # dr_silva auto_confirms
    assert "09:00" not in svc.check_availability("dr_silva", "2026-07-01")

    moved = svc.reschedule(appt.appointment_id, "2026-07-01", "11:00", role="ADMIN")
    assert moved.time == "11:00" and moved.appointment_id == appt.appointment_id

    svc.cancel(appt.appointment_id, role="ADMIN")
    assert "11:00" in svc.check_availability("dr_silva", "2026-07-01")
    store.close()


def test_partitioned_by_hash_scope_and_isolated():
    s1 = _drop_and_store("t1")
    s1.add_host(Host("h", "H"))
    s2 = PgAppointmentStore(DSN, "t2")          # second tenant, same tables
    s2.add_host(Host("h", "H"))

    with psycopg.connect(DSN) as c:
        n = c.execute(
            "SELECT count(*) FROM pg_inherits i JOIN pg_class p ON i.inhparent = p.oid "
            "WHERE p.relname = 'appointments'").fetchone()[0]
        assert n == 8                            # 8 HASH(scope) partitions

    svc1 = SchedulerService(s1, today=lambda: _TODAY)
    svc1.book("h", "2026-07-01", "09:00", "Zilda")
    assert len(s1.list()) == 1 and len(s2.list()) == 0   # t2 never sees t1's rows
    s1.close()
    s2.close()


def _catalog_rows(scope: str) -> int:
    """The scope's catalog counted in the TABLE — not through the store that wrote it."""
    with psycopg.connect(DSN, autocommit=True) as c:
        return c.execute("SELECT count(*) FROM schedule_hosts WHERE scope = %s",
                         (scope,)).fetchone()[0]


def test_sync_hosts_reconciles_catalog():
    # A professional removed from the tenant catalog must leave the persisted catalog too —
    # upsert-only seeding left ghost doctors bookable forever. Appointments keep their rows.
    # This is the half an empty list must NOT cost (see the next test): shrinking still works.
    store = _drop_and_store("clinic")
    store.add_host(Host("ghost", "Dr. Ghost", "Cardio"))
    store.add_host(Host("dr_real", "Dr. Real", "GP"))

    store.sync_hosts([Host("dr_real", "Dr. Real", "Endócrino"), Host("dr_new", "Dr. New", "GP")])
    hosts = {h.host_id: h for h in store.list_hosts()}
    assert set(hosts) == {"dr_real", "dr_new"}              # ghost gone, new added
    assert hosts["dr_real"].role == "Endócrino"             # kept host still upserted
    assert _catalog_rows("clinic") == 2                     # and the TABLE agrees
    store.close()


def test_sync_hosts_empty_list_keeps_the_whole_scope(caplog):
    # An empty list used to run `DELETE FROM schedule_hosts WHERE scope = %s` — no `NOT IN`,
    # the entire tenant catalog in one statement. It reaches here from a caller that cannot
    # tell "this tenant has nobody" from "nothing came back", and only one of those readings
    # is worth a catalog. The assertion is on the TABLE, not on the return value.
    store = _drop_and_store("clinic")
    for host_id in ("p_one", "p_two", "p_three"):
        store.add_host(Host(host_id, host_id.upper(), "GP"))
    assert _catalog_rows("clinic") == 3

    with caplog.at_level(logging.WARNING, logger="cogno_praxis.scheduler.stores.postgres"):
        store.sync_hosts([])

    assert _catalog_rows("clinic") == 3                     # 3 of 3 survive the empty list
    assert {h.host_id for h in store.list_hosts()} == {"p_one", "p_two", "p_three"}
    # And the operator who emptied the list by mistake is told the configuration did nothing.
    assert any("sync_hosts_empty_refused" in r.getMessage() for r in caplog.records)
    store.close()


def test_sync_hosts_empty_list_is_silent_when_there_was_nothing_to_lose(caplog):
    # The refusal warns about a catalog it KEPT. A tenant that legitimately has no bookable
    # professionals loses nothing, so it must not warn — a warning that fires on the normal
    # case is one nobody reads on the day it means something.
    store = _drop_and_store("clinic")
    assert _catalog_rows("clinic") == 0

    with caplog.at_level(logging.WARNING, logger="cogno_praxis.scheduler.stores.postgres"):
        store.sync_hosts([])

    assert _catalog_rows("clinic") == 0
    assert not [r for r in caplog.records if "sync_hosts_empty_refused" in r.getMessage()]
    store.close()


def test_purge_identity_removes_host_and_guest_rows():
    # Parent parity (delete_identity → DELETE schedule.appointments WHERE host OR guest):
    # deleting an identity must take its appointments (both sides) and its catalog entry —
    # orphans otherwise resurface when the same channel id is ever re-registered.
    store = _drop_and_store("clinic")
    store.add_host(Host("dr_gone", "Dr. Gone", "GP"))
    store.add_host(Host("dr_stays", "Dr. Stays", "GP"))
    svc = SchedulerService(store, today=lambda: _TODAY)
    svc.book("dr_gone", "2026-07-01", "09:00", "Zilda", guest_id="ana_id")
    svc.book("dr_stays", "2026-07-01", "09:00", "Gone Person", guest_id="dr_gone")
    svc.book("dr_stays", "2026-07-01", "10:00", "Bia", guest_id="bia_id")

    removed = store.purge_identity("dr_gone")
    assert removed == 2                                     # host-side + guest-side rows
    assert {h.host_id for h in store.list_hosts()} == {"dr_stays"}
    left = svc.list_appointments(host_id="dr_stays", role="ADMIN")
    assert [a.guest_id for a in left] == ["bia_id"]         # unrelated booking untouched
    assert store.purge_identity("") == 0
    store.close()


@pytest.mark.parametrize("stored, asked, gone", CASES, ids=CASE_IDS)
def test_the_purge_table_through_postgres(stored, asked, gone):
    # The same table the in-memory store answers in the unit suite, on the server that deletes.
    store = _drop_and_store("acme")
    neighbour = PgAppointmentStore(DSN, "other")            # another company, same tables
    try:
        check_purge(store, neighbour, stored, asked, gone)
    finally:
        store.close()
        neighbour.close()


def test_two_sided_visibility_survives_postgres():
    # The doctor-sees-the-guest's-booking fix, end-to-end vs real Postgres: a guest books with a
    # professional (auto_confirm off → PENDING); the SAME row must be found by BOTH the doctor
    # (host_id) and the guest (guest_id), and guest_id must persist on the row.
    store = _drop_and_store("clinic")
    store.add_host(Host("dr_heitor", "Dr. Heitor Lacerda", "Cardio", auto_confirm=False))
    svc = SchedulerService(store, today=lambda: _TODAY)

    appt = svc.book("dr_heitor", "2026-07-01", "09:00", "Zilda",
                    guest_id="ana_id", host_name="Dr. Heitor Lacerda")
    assert appt.status == "PENDING"

    # EMPLOYEE view (host_id) sees the guest's PENDING booking
    doc = svc.list_appointments(identity_id="dr_heitor", role="EMPLOYEE")
    assert [a.appointment_id for a in doc] == [appt.appointment_id]
    assert doc[0].guest_id == "ana_id" and doc[0].host_name == "Dr. Heitor Lacerda"

    # GUEST view (guest_id) sees the same row; a different guest sees nothing
    assert [a.appointment_id for a in svc.list_appointments(identity_id="ana_id", role="GUEST")] \
        == [appt.appointment_id]
    assert svc.list_appointments(identity_id="bob_id", role="GUEST") == []

    # SUPERVISOR sees all; the guest_id column is really persisted (raw SQL)
    assert len(svc.list_appointments(identity_id="x", role="SUPERVISOR")) == 1
    with psycopg.connect(DSN) as c:
        row = c.execute("SELECT guest_id, host_name FROM appointments "
                        "WHERE scope='clinic' AND appointment_id=%s",
                        (appt.appointment_id,)).fetchone()
    assert row == ("ana_id", "Dr. Heitor Lacerda")
    store.close()


def test_a_guest_with_no_id_reads_no_row_and_a_blank_around_an_id_is_not_part_of_it():
    store = _drop_and_store("acme")
    store.add_host(Host("dr_silva", "Dr. Tavorin", "GP"))
    svc = SchedulerService(store, today=lambda: _TODAY)
    nobodys = svc.book("dr_silva", "2026-07-01", "09:00", "Zilda")          # a booking with no owner
    (block,) = svc.block_schedule("dr_silva", "2026-07-01", start_time="10:00")
    mine = svc.book("dr_silva", "2026-07-01", "11:00", "Ana", guest_id=" g-1 ")
    other = svc.book("dr_silva", "2026-07-01", "14:00", "Bob", guest_id="g-10")
    assert store.get(mine.appointment_id).guest_id == "g-1"                 # recorded without them
    with psycopg.connect(DSN, autocommit=True) as c:                        # a row written before
        c.execute("UPDATE appointments SET guest_id = 'g-1 ' WHERE appointment_id = %s",
                  (mine.appointment_id,))
    for blank in (None, "", "  "):
        with pytest.raises(SchedulerError, match="no identity"):        # refused, not an empty agenda
            svc.list_appointments(identity_id=blank, role="GUEST", include_history=True)
    for blank in ("", "  "):
        assert store.list(guest_id=blank) == []
    for caller in ("g-1", " g-1"):
        assert [a.appointment_id for a in svc.list_appointments(identity_id=caller, role="GUEST")] \
            == [mine.appointment_id]
    assert svc.cancel(mine.appointment_id, identity_id="g-1", role="GUEST")[1]
    assert {a.appointment_id for a in store.list()} \
        == {nobodys.appointment_id, block.appointment_id, mine.appointment_id, other.appointment_id}
    store.close()


def test_concurrent_booking_of_one_slot_yields_exactly_one_appointment():
    """The check-then-insert race, closed by ``ux_appt_active_slot``.

    ``book()`` reads availability and then inserts; two turns of the SAME tenant run
    concurrently (host locks are per-session, and the MCP tools are threadpool-dispatched),
    so both can clear the check. Only the partial unique index makes the loser lose — and it
    must lose as a domain SchedulerError carrying alternatives, not a psycopg traceback."""
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))

    booked, refused = [], []
    barrier = threading.Barrier(2)

    def _book(name: str, guest: str) -> None:
        s = PgAppointmentStore(DSN, "clinic")          # an independent connection per "turn"
        svc = SchedulerService(s, today=lambda: _TODAY)
        barrier.wait()                                  # maximise the overlap
        try:
            booked.append(svc.book("h1", "2026-07-01", "10:00", name, guest_id=guest))
        except SchedulerError as exc:
            refused.append(str(exc))
        finally:
            s.close()

    threads = [threading.Thread(target=_book, args=a)
               for a in (("Zilda", "g_ana"), ("Bob", "g_bob"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(booked) == 1 and len(refused) == 1
    assert "already booked" in refused[0] and "Free slots" in refused[0]
    with psycopg.connect(DSN) as c:
        active = c.execute(
            "SELECT count(*) FROM appointments WHERE scope='clinic' AND status IN "
            "('PENDING','CONFIRMED') AND date='2026-07-01' AND time='10:00'").fetchone()[0]
    assert active == 1, "double booking survived the constraint"
    store.close()


def test_slot_constraint_still_allows_rebook_and_history():
    """The index is PARTIAL for a reason: only ACTIVE rows hold a slot. Re-booking the same
    slot after a cancel, and stacking CANCELED history on it, must both stay legal."""
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))
    svc = SchedulerService(store, today=lambda: _TODAY)

    first = svc.book("h1", "2026-07-01", "10:00", "Zilda", guest_id="g_ana")
    # same client re-issuing the identical booking is idempotent (EGO↔judge retry safety)
    assert svc.book("h1", "2026-07-01", "10:00", "Zilda",
                    guest_id="g_ana").appointment_id == first.appointment_id

    svc.cancel(first.appointment_id, reason="freed", role="ADMIN")
    second = svc.book("h1", "2026-07-01", "10:00", "Bob", guest_id="g_bob")
    assert second.appointment_id != first.appointment_id

    svc.cancel(second.appointment_id, reason="freed again", role="ADMIN")
    third = svc.book("h1", "2026-07-01", "10:00", "Carol", guest_id="g_carol")
    with psycopg.connect(DSN) as c:
        rows = c.execute(
            "SELECT count(*) FROM appointments WHERE scope='clinic' AND date='2026-07-01' "
            "AND time='10:00'").fetchone()[0]
    assert rows == 3 and third.status == "CONFIRMED"   # two CANCELED + one live
    store.close()


def test_preexisting_duplicates_degrade_instead_of_killing_the_store(caplog):
    """Creating the unique index FAILS on a table that already holds conflicting active rows.
    That must not take the scheduler down at construction: it logs and falls back to the
    service-level pre-check (the pre-existing guard)."""
    store = _drop_and_store("clinic")
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP INDEX IF EXISTS ux_appt_active_slot_v1")
        for aid in ("dup1", "dup2"):
            c.execute("INSERT INTO appointments (appointment_id, scope, host_id, date, time, "
                      "with_name, status) VALUES (%s,'clinic','h1','2026-07-01','10:00','X',"
                      "'CONFIRMED')", (aid,))
    with caplog.at_level(logging.WARNING, logger="cogno_praxis.scheduler.stores.postgres"):
        again = PgAppointmentStore(DSN, "clinic")       # must NOT raise
    assert "event=slot_uniqueness_unavailable" in " ".join(r.getMessage()
                                                           for r in caplog.records)
    again.close()
    store.close()


def _hidden_from_scan(store, appointment_id: str):
    """Make a row invisible to the service's pre-checks while it IS in the table — i.e. it
    appeared between the check and the write. That is the race, deterministically."""
    real = store.list
    store.list = lambda **kw: [a for a in real(**kw) if a.appointment_id != appointment_id]


def test_every_write_path_reports_a_slot_race_in_domain_terms():
    """The unique index guards INSERT *and* UPDATE, so ``book`` is not the only path that can
    lose a race. reschedule / update_status / block_schedule must each answer with a
    SchedulerError the model can act on — never a raw psycopg UniqueViolation."""
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))
    svc = SchedulerService(store, today=lambda: _TODAY)

    # reschedule onto a slot occupied after its own pre-check
    mine = svc.book("h1", "2026-07-01", "09:00", "Zilda", guest_id="g_ana")
    store.add(Appointment(appointment_id="rival1", host_id="h1", date="2026-07-01",
                          time="10:00", with_name="Bob", status="CONFIRMED"))
    _hidden_from_scan(store, "rival1")
    with pytest.raises(SchedulerError, match="already booked"):
        svc.reschedule(mine.appointment_id, "2026-07-01", "10:00", role="ADMIN")

    # update_status reviving a CANCELED appointment whose slot was retaken
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))
    svc = SchedulerService(store, today=lambda: _TODAY)
    old = svc.book("h1", "2026-07-02", "09:00", "Zilda", guest_id="g_ana")
    svc.cancel(old.appointment_id, reason="freed", role="ADMIN")
    store.add(Appointment(appointment_id="rival2", host_id="h1", date="2026-07-02",
                          time="09:00", with_name="Carol", status="CONFIRMED"))
    with pytest.raises(SchedulerError, match="now booked by someone else"):
        svc.update_status(old.appointment_id, "CONFIRMED", role="ADMIN")

    # block_schedule racing a client booking
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))
    svc = SchedulerService(store, today=lambda: _TODAY)
    store.add(Appointment(appointment_id="rival3", host_id="h1", date="2026-07-03",
                          time="14:00", with_name="Cliente", status="CONFIRMED"))
    _hidden_from_scan(store, "rival3")
    with pytest.raises(SchedulerError, match="just booked by a client"):
        svc.block_schedule("h1", "2026-07-03", start_time="14:00")
    store.close()


def test_primary_key_collision_is_not_reported_as_a_taken_slot():
    """Only the slot index means "slot taken". An appointment_id collision (the other unique
    constraint) must surface as itself — mislabelling it would make the caller hunt for a
    conflicting appointment, find none, and offer the contested slot as free."""
    store = _drop_and_store("clinic")
    store.add_host(Host("h1", "Dr. House", auto_confirm=True))
    store.add(Appointment(appointment_id="dup", host_id="h1", date="2026-07-01", time="09:00",
                          with_name="Zilda", status="CONFIRMED"))
    with pytest.raises(psycopg.errors.UniqueViolation):        # NOT SlotTakenError
        store.add(Appointment(appointment_id="dup", host_id="h1", date="2026-07-01",
                              time="11:00", with_name="Bob", status="CONFIRMED"))
    store.close()


# ── a varredura, através do banco de verdade ──────────────────────────────────────────
def _swept_past_row_pg(scope: str):
    """Uma consulta CONFIRMED de ontem, em Postgres, depois de UMA listagem.

    A listagem é o ponto: `_sweep_expired` terminaliza as linhas passadas pela classe
    faturável em toda leitura, então uma CONFIRMED do passado vira COMPLETED sem ninguém
    decidir nada — e ela ESCREVE no banco, o que é justamente o que só a integração prova."""
    from datetime import timedelta

    store = _drop_and_store(scope)
    store.add_host(Host("dr_silva", "Dr. Tavorin", "GP"))
    store.add(Appointment(appointment_id="ontem1", host_id="dr_silva", host_name="Dr. Tavorin",
                          date=(_TODAY - timedelta(days=1)).isoformat(), time="09:00",
                          with_name="Isolde", status="CONFIRMED"))
    svc = SchedulerService(store, today=lambda: _TODAY)
    svc.list_appointments(host_id="dr_silva", role="ADMIN")
    assert store.get("ontem1").status == "COMPLETED", "premissa: a varredura conclui sozinha"
    return svc, store


def test_the_automatic_completion_is_written_to_postgres_not_just_in_memory():
    """A varredura persiste — não é artefato da store de memória.

    Vale medir por aqui porque esta distinção já mordeu neste mesmo arquivo: a revivência com
    slot retomado passava em memória porque só o Postgres levanta `SlotTakenError`. Uma regra
    que a store default não cumpre não é uma regra; uma escrita que só a de memória faz não é
    uma escrita."""
    _svc, store = _swept_past_row_pg("sweep_writes")
    with psycopg.connect(DSN) as c:
        row = c.execute("SELECT status FROM appointments WHERE scope=%s AND appointment_id=%s",
                        ("sweep_writes", "ontem1")).fetchone()
    assert row and row[0] == "COMPLETED", "a conclusão automática não chegou ao banco"


def test_undo_then_cancel_round_trips_through_postgres():
    """O caminho do não-comparecimento, com as duas chamadas coladas — a ordem que funciona."""
    svc, store = _swept_past_row_pg("undo_ok")
    svc.update_status("ontem1", "CONFIRMED", role="ADMIN")
    svc.cancel("ontem1", reason="no-show", role="ADMIN")
    with psycopg.connect(DSN) as c:
        row = c.execute("SELECT status, cancel_reason FROM appointments "
                        "WHERE scope=%s AND appointment_id=%s", ("undo_ok", "ontem1")).fetchone()
    assert row == ("CANCELED", "no-show")


def test_the_sweep_undoes_the_undo_in_postgres_too():
    """Desfazer, algo lista, cancelar — a ordem que uma conversa realmente produz. Agora verde.

    Subiu como `xfail(strict)` no #80 e perde o marcador aqui, no commit que o merece. Vale
    manter contra Postgres pela mesma razão de antes: "é artefato da store de memória?" é
    pergunta legítima neste arquivo."""
    svc, store = _swept_past_row_pg("undo_race")
    svc.update_status("ontem1", "CONFIRMED", role="ADMIN")
    svc.list_appointments(host_id="dr_silva", role="ADMIN")
    svc.cancel("ontem1", reason="no-show", role="ADMIN")
    # O RESULTADO, não uma rota até ele — ver a nota no unitário equivalente.
    assert store.get("ontem1").status == "CANCELED", "o não-comparecimento não ficou registrado"


# ── booking by DURATION: the race the fixed-slot unique index cannot see ──────
#
# DECISION RULE (written before the twin): when two concurrent
# bookings land OVERLAPPING intervals on the SAME professional/day, FIRST-COMMITTER-WINS. The
# ``pg_advisory_xact_lock`` keyed on (scope, host_id, date) serialises the read-then-insert for one
# professional/day, so the first transaction to commit keeps the slot and the second reads its row
# and is refused — a recoverable ``SchedulerError`` with the free alternatives. The lock key carries
# ``host_id``, so two bookings for DIFFERENT professionals at the same time never wait on each
# other: both commit. The old unique index over (scope, host_id, date, time) only catches EQUAL
# starts (10:00 vs 10:00); overlapping intervals from different starts (10:00+120 vs 10:30+30) slip
# straight through it — only the lock closes that window.
_DURATION_CATALOG = (
    CatalogItem(item_id="service:coloracao", kind=KIND_SERVICE, name="coloracao",
                duration_minutes=120, host_ids=("h1", "h2")),
    CatalogItem(item_id="service:manicure", kind=KIND_SERVICE, name="manicure",
                duration_minutes=30, host_ids=("h1", "h2")),
)


def test_overlapping_intervals_for_one_professional_yield_exactly_one():
    """Two concurrent bookings whose intervals OVERLAP from different starts — a 2-hour colour at
    10:00 and a 30-min manicure at 10:30 on the SAME professional. The unique index does not see
    them (different starts); the advisory lock makes the loser lose, as a domain refusal."""
    store = _drop_and_store("salon")
    store.add_host(Host("h1", "Ulpiano Krusvel", auto_confirm=True))

    booked, refused = [], []
    barrier = threading.Barrier(2)

    def _book(service_id: str, time: str, name: str, guest: str) -> None:
        s = PgAppointmentStore(DSN, "salon")               # an independent connection per "turn"
        svc = SchedulerService(s, today=lambda: _TODAY, catalog=_DURATION_CATALOG)
        barrier.wait()                                      # maximise the overlap
        try:
            booked.append(svc.book("h1", "2026-07-01", time, name,
                                    guest_id=guest, service_id=service_id))
        except SchedulerError as exc:
            refused.append(str(exc))
        finally:
            s.close()

    threads = [
        threading.Thread(target=_book, args=("service:coloracao", "10:00", "Belmira", "g_bel")),
        threading.Thread(target=_book, args=("service:manicure", "10:30", "Odilse", "g_odi")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(booked) == 1 and len(refused) == 1, (booked, refused)
    assert "already booked" in refused[0] and "Free slots" in refused[0]
    # No overlap survives: of the two intervals [10:00,12:00) and [10:30,11:00), exactly one row
    # is active for h1 that morning.
    with psycopg.connect(DSN) as c:
        active = c.execute(
            "SELECT count(*) FROM appointments WHERE scope='salon' AND host_id='h1' "
            "AND status IN ('PENDING','CONFIRMED') AND date='2026-07-01'").fetchone()[0]
    assert active == 1, "two overlapping intervals survived"
    store.close()


def test_same_interval_different_professionals_both_commit_through_postgres():
    """The lock key carries ``host_id``: a 2-hour colour at 10:00 with Ulpiano Krusvel and the SAME
    slot with Draventa Simbroe do not contend — one professional's day never blocks another's. Both
    bookings commit."""
    store = _drop_and_store("salon2")
    store.add_host(Host("h1", "Ulpiano Krusvel", auto_confirm=True))
    store.add_host(Host("h2", "Draventa Simbroe", auto_confirm=True))

    booked, refused = [], []
    barrier = threading.Barrier(2)

    def _book(host: str, name: str, guest: str) -> None:
        s = PgAppointmentStore(DSN, "salon2")
        svc = SchedulerService(s, today=lambda: _TODAY, catalog=_DURATION_CATALOG)
        barrier.wait()
        try:
            booked.append(svc.book(host, "2026-07-01", "10:00", name,
                                    guest_id=guest, service_id="service:coloracao"))
        except SchedulerError as exc:
            refused.append(str(exc))
        finally:
            s.close()

    threads = [threading.Thread(target=_book, args=a)
               for a in (("h1", "Belmira", "g_bel"), ("h2", "Odilse", "g_odi"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(booked) == 2 and not refused, (booked, refused)
    assert {a.host_id for a in booked} == {"h1", "h2"}
    store.close()


def test_a_reschedule_and_a_booking_onto_overlapping_intervals_yield_exactly_one():
    """A MOVE races a BOOK for the same professional/day: a 2-hour colour rescheduled to 10:00 and a
    30-min manicure booked at 10:30, concurrently. The reschedule writes through ``update_if_free``
    under the same advisory lock as ``add_if_free``, so exactly one interval survives — the unique
    index alone (equal starts only) would let both commit."""
    store = _drop_and_store("salon3")
    store.add_host(Host("h1", "Quintino Abravel", auto_confirm=True))
    seed = SchedulerService(PgAppointmentStore(DSN, "salon3"), today=lambda: _TODAY,
                            catalog=_DURATION_CATALOG)
    moving = seed.book("h1", "2026-07-01", "14:00", "Belmira", guest_id="g_bel",
                       service_id="service:coloracao")

    done, refused = [], []
    barrier = threading.Barrier(2)

    def _move() -> None:
        s = PgAppointmentStore(DSN, "salon3")
        svc = SchedulerService(s, today=lambda: _TODAY, catalog=_DURATION_CATALOG)
        barrier.wait()
        try:
            done.append(svc.reschedule(moving.appointment_id, "2026-07-01", "10:00", role="ADMIN"))
        except SchedulerError as exc:
            refused.append(str(exc))
        finally:
            s.close()

    def _book() -> None:
        s = PgAppointmentStore(DSN, "salon3")
        svc = SchedulerService(s, today=lambda: _TODAY, catalog=_DURATION_CATALOG)
        barrier.wait()
        try:
            done.append(svc.book("h1", "2026-07-01", "10:30", "Odilse", guest_id="g_odi",
                                 service_id="service:manicure"))
        except SchedulerError as exc:
            refused.append(str(exc))
        finally:
            s.close()

    threads = [threading.Thread(target=_move), threading.Thread(target=_book)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(done) == 1 and len(refused) == 1, (done, refused)
    with psycopg.connect(DSN) as c:
        rows = c.execute(
            "SELECT time, duration_minutes FROM appointments WHERE scope='salon3' AND host_id='h1' "
            "AND status IN ('PENDING','CONFIRMED') AND date='2026-07-01' ORDER BY time").fetchall()
    starts = [(t, d) for t, d in rows]
    assert not (("10:00", 120) in starts and ("10:30", 30) in starts), \
        "a moved interval and a new booking overlap"
    store.close()
