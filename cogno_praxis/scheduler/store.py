"""Domain types + the persistence port for the ``scheduler`` (agenda) vertical.

Appointments are **structured domain data**, not conversation memory — so the
vertical owns its own store port (the homeo pattern: a Protocol + an in-memory
default; the host plugs a real DB adapter). This keeps even the product vertical
infra-agnostic. cogno-engram stays for episodic/KG memory, not appointment rows.

The vertical is **tenant-agnostic**: multi-tenancy is the host pointing at the right
store/adapter (one instance per tenant, or a tenant-scoped DSN), never a column the
vertical filters. Identity fields are **opaque strings** — the host resolves/authorizes
them; the scheduler just persists and echoes them back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable

from cogno_praxis.authorship import caller_id, recorded_by

# Appointment lifecycle (aligned with the parent SaaS scheduler module).
PENDING = "PENDING"        # booked by a guest, awaiting confirmation
CONFIRMED = "CONFIRMED"    # approved
COMPLETED = "COMPLETED"    # finished
CANCELED = "CANCELED"      # canceled by either party
VALID_STATUS: tuple[str, ...] = (PENDING, CONFIRMED, COMPLETED, CANCELED)

# Statuses that still occupy a slot (block availability). A COMPLETED/CANCELED
# appointment frees the slot for future booking.
ACTIVE_STATUS: frozenset[str] = frozenset({PENDING, CONFIRMED})

# Roles whose "my appointments" view is UNSCOPED (sees every agenda in the scope) — the
# oversight roles. EMPLOYEE sees their own host agenda; GUEST sees their own bookings.
# The vertical only maps role→visibility (mechanics); the host decides the role (authorises).
GUEST_ROLE = "GUEST"
EMPLOYEE_ROLE = "EMPLOYEE"
OVERSIGHT_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMIN", "SECRETARY"})


def _minutes_of(hhmm: str) -> int:
    """'HH:MM' → minutes since midnight (the store's own tiny copy — it must not import the engine
    to measure an interval)."""
    h, _, m = hhmm.partition(":")
    return int(h) * 60 + int(m or 0)


class SlotTakenError(RuntimeError):
    """An ``add()`` lost the race for a slot — the backing store refused it because an ACTIVE
    appointment already occupies (host_id, date, time).

    A store that can enforce slot uniqueness atomically (the Postgres adapter, via a partial
    unique index) raises this; the service catches it and answers exactly as its own
    check-then-insert pre-check would have (idempotent re-book, or free alternatives). The
    in-memory default cannot enforce it, so the pre-check is its only guard — fine for the
    single-process dev/demo path it serves."""


@dataclass
class Host:
    """Someone who can be booked (a professional, a room, a resource)."""

    host_id: str
    name: str
    role: str = ""
    # The professional's own choice (the parent's identities.auto_confirm_appointments):
    # True → a guest booking is CONFIRMED immediately; False → it stays PENDING until the
    # professional accepts it (confirm_appointment). Employee-controlled.
    auto_confirm: bool = True


@dataclass
class Appointment:
    appointment_id: str
    host_id: str         # the professional's STABLE id (opaque; == the host identity id)
    date: str            # ISO date "YYYY-MM-DD"
    time: str            # "HH:MM"
    with_name: str       # the client's DISPLAY name (denormalized; NOT a key — see guest_id)
    status: str = PENDING        # PENDING | CONFIRMED | COMPLETED | CANCELED
    cancel_reason: str = ""      # filled when status -> CANCELED
    notes: str = ""
    # The two-sided identity model (parent parity): both parties are STABLE opaque ids, so the
    # same row is found from either side — a guest by ``guest_id``, the professional by ``host_id``
    # — instead of the brittle display-name match ``with_name`` used to do. ``host_name`` is the
    # professional's display name, denormalized like ``with_name`` (the vertical does not own the
    # identity directory, so it can't JOIN labels — it echoes what the host injected).
    guest_id: str = ""           # the client's stable id (empty for a block / nameless hold)
    host_name: str = ""          # the professional's display name (denormalized)
    # WHICH PERSONA booked this. Its sister table already knew — `reminders` carries
    # `persona_id` and this one did not, so the question "who scheduled it?" could be answered
    # about the reminder and not about the appointment that produced it.
    #
    # It is the persona ACTIVE on the turn that wrote the row, not a label chosen here: with
    # several personas serving one tenant, "the base persona" is a guess and the turn knows the
    # truth. The host fills it and falls back to the tenant's base persona only when the turn
    # cannot say (a proactive job, a migration, a caller that predates the field).
    #
    # Empty means UNKNOWN and is left empty on purpose: rows written before the column exist,
    # and stamping them with the base persona would answer the owner's question with a value
    # nobody measured.
    persona_id: str = ""
    # ── the service this slot occupies ──────────────────────────────────────────────
    # A booking made against a catalog SERVICE carries its id, the DURATION the interval occupies,
    # and the value spoken at confirmation. All three are optional and default to "unset": a row
    # written before the catalog, or a tenant without one, has ``service_id=""`` and
    # ``duration_minutes=0`` — and 0 means "use the tenant's fixed slot", so such a row behaves
    # EXACTLY as today (the absence hardens nothing and changes nothing). ``value_text`` is the
    # catalogue's own money literal, grounded by ``declared_values`` — carried so a reschedule
    # keeps the price that was agreed, not whatever the catalog says later.
    service_id: str = ""
    duration_minutes: int = 0
    value_text: str = ""

    @property
    def is_block(self) -> bool:
        """A *block* (host self-occupation / "unavailable") has no client — it occupies a slot
        like any active appointment but is not a real booking. The host creates these via
        ``block_schedule``; the parent modelled them the same way (a CONFIRMED appointment with
        no guest, titled "Indisponível")."""
        return not self.guest_id.strip() and not self.with_name.strip()


@runtime_checkable
class AppointmentStore(Protocol):
    """Persistence port. The host injects a real adapter; the default is in-memory."""

    def list_hosts(self) -> list[Host]: ...
    def get_host(self, host_id: str) -> Optional[Host]: ...
    def put_host(self, host: Host) -> None: ...
    def booked_times(self, host_id: str, date: str) -> set[str]: ...
    def add(self, appointment: Appointment) -> None: ...
    def get(self, appointment_id: str) -> Optional[Appointment]: ...
    # `guest_id=None` is "no filter"; a BLANK one is nobody's, so it lists nothing — never the blocks
    # and the bookings with no owner. The blanks around an id are not part of it, in the argument or
    # in the row (`cogno_praxis.authorship.recorded_by`).
    def list(self, *, host_id: Optional[str] = None, guest_id: Optional[str] = None,
             with_name: Optional[str] = None) -> list[Appointment]: ...
    def update(self, appointment: Appointment) -> None: ...


@dataclass
class InMemoryAppointmentStore:
    """Process-local default. Multi-worker hosts must inject a shared adapter."""

    hosts: dict[str, Host] = field(default_factory=dict)
    appointments: dict[str, Appointment] = field(default_factory=dict)

    def list_hosts(self) -> list[Host]:
        return list(self.hosts.values())

    def get_host(self, host_id: str) -> Optional[Host]:
        return self.hosts.get(host_id)

    def put_host(self, host: Host) -> None:
        self.hosts[host.host_id] = host

    def purge_identity(self, identity_id: str) -> int:
        """Remove every row of a deleted identity: the appointments where it is the professional or
        the guest, and its entry in the bookable catalogue. Returns how many appointments went. The
        blanks around an id are not part of it, in the argument or in a row, and a blank id is
        nobody's: it removes nothing."""
        me = caller_id(identity_id)
        gone = [key for key, a in self.appointments.items()
                if recorded_by(a.host_id, me) or recorded_by(a.guest_id, me)]
        for key in gone:
            del self.appointments[key]
        for host_id in [host_id for host_id in self.hosts if recorded_by(host_id, me)]:
            del self.hosts[host_id]
        return len(gone)

    def booked_times(self, host_id: str, date: str) -> set[str]:
        return {a.time for a in self.appointments.values()
                if a.host_id == host_id and a.date == date and a.status in ACTIVE_STATUS}

    def add(self, appointment: Appointment) -> None:
        self.appointments[appointment.appointment_id] = appointment

    def _refuse_overlap(self, a: Appointment, slot_minutes: int) -> None:
        """Raise :class:`SlotTakenError` when ``a``'s interval overlaps an ACTIVE booking of the same
        professional/day (``a`` itself excluded). A row with ``duration_minutes`` 0 occupies
        ``[time, time+slot_minutes)``. The one interval scan ``add_if_free`` and ``update_if_free``
        share."""
        start = _minutes_of(a.time)
        end = start + (a.duration_minutes or slot_minutes)
        for other in self.appointments.values():
            if (other.host_id != a.host_id or other.date != a.date
                    or other.status not in ACTIVE_STATUS
                    or other.appointment_id == a.appointment_id):
                continue
            o_start = _minutes_of(other.time)
            o_end = o_start + (other.duration_minutes or slot_minutes)
            if start < o_end and o_start < end:
                raise SlotTakenError(
                    f"{a.time} on {a.date} is already booked for {a.host_id}")

    def add_if_free(self, appointment: Appointment, *, slot_minutes: int) -> None:
        """Add a row only if its interval overlaps no ACTIVE booking on the same professional/day —
        the in-memory twin of the Postgres adapter's advisory-locked insert.

        A single process has no race to close, so this is just the interval check the fixed-slot
        store did by equal-start, widened to overlap: a row with ``duration_minutes`` 0 occupies
        ``[time, time+slot_minutes)``; a service row occupies its own duration. On an overlap it
        raises :class:`SlotTakenError`, exactly as the Postgres unique index/lock would, so the
        service answers a lost slot the same way on both stores. A multi-worker host must still
        inject the Postgres adapter — this guard is process-local, like the rest of this default."""
        self._refuse_overlap(appointment, slot_minutes)
        self.appointments[appointment.appointment_id] = appointment

    def update_if_free(self, appointment: Appointment, *, slot_minutes: int) -> None:
        """Rewrite a row only if, once written, its interval overlaps no OTHER ACTIVE booking — the
        guard for a write that MOVES or REVIVES a booking (reschedule, a status back to the live
        agenda). Same scan as :meth:`add_if_free`; a row that is not active occupies nothing and
        is written as is."""
        if appointment.status in ACTIVE_STATUS:
            self._refuse_overlap(appointment, slot_minutes)
        self.appointments[appointment.appointment_id] = appointment

    def get(self, appointment_id: str) -> Optional[Appointment]:
        return self.appointments.get(appointment_id)

    def list(self, *, host_id: Optional[str] = None, guest_id: Optional[str] = None,
             with_name: Optional[str] = None) -> list[Appointment]:
        out = list(self.appointments.values())
        if host_id is not None:
            out = [a for a in out if a.host_id == host_id]
        if guest_id is not None:
            out = [a for a in out if recorded_by(a.guest_id, guest_id)]
        if with_name is not None:
            out = [a for a in out if a.with_name.lower() == with_name.lower()]
        return out

    def update(self, appointment: Appointment) -> None:
        self.appointments[appointment.appointment_id] = appointment
