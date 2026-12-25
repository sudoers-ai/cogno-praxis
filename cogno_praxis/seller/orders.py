"""Orders — the record a charge is raised against, and its status trail.

A sale starts ``created``, moves to ``charge_sent`` when the charge goes out, and ends ``paid`` or
``cancelled``. ONLY the permitted moves are allowed and ``cancelled`` is final
(:meth:`OrderStore.transition` refuses anything else with a reason from a CLOSED set). A mistaken
``paid`` can be re-opened (``paid → charge_sent | created``) but ONLY by the team
(``by_kind="staff"``), and that undo leaves an event like any other move. Every accepted move
writes an :class:`OrderEvent` in the same step, so the trail can never drift from the status it
records.

The ``total`` is a :class:`~decimal.Decimal` and NEVER a float — a sale's money is exact, and the
float nearest ``"150.10"`` is not ``150.10``. A commission rides two OPTIONAL decimals,
``commission_rate`` and ``commission_amount``: ``None`` means NOT CALCULATED, never ``0`` — and a
store never computes them, it only keeps what ``create`` is handed. ``ref`` is the short handle,
UNIQUE per tenant (1–25 ASCII alphanumerics, what a Pix ``txid`` admits); ``items`` is whatever
the catalogue produced for the lines.

``identity_id`` (the customer) sits on the order AND on its events, so an adapter can erase one
contact's whole history by ``(tenant_id, identity_id)`` in one key. WHO on the team made a move is
the host's audit, never a field here — ``by_kind`` records only ``system``/``staff``/``validator``.

This module owns the rules, the port (:class:`OrderStore`) and the in-memory store. A persistent
adapter is the host's, and shares :func:`transition_reason` with the store here. Nothing is logged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional, Protocol, runtime_checkable

from cogno_praxis.authorship import recorded_by

__all__ = [
    "EVENT_KINDS", "ORDER_METHODS", "ORDER_STATUSES", "TRANSITION_FORBIDDEN", "TRANSITION_OK",
    "TRANSITION_REASONS", "TRANSITION_UNKNOWN_KIND", "TRANSITION_UNKNOWN_ORDER",
    "TRANSITION_UNKNOWN_STATUS", "InMemoryOrderStore", "Order", "OrderEvent", "OrderStore",
    "PaidByCustomer", "transition_reason", "valid_ref",
]

#: The closed status vocabulary and the two methods a charge can go out on (``''`` = not set).
ORDER_STATUSES = ("created", "charge_sent", "paid", "cancelled")
ORDER_METHODS = ("", "pix", "card")

#: Who the actor behind a move is, at the grain an event keeps — never a name or an id.
EVENT_KINDS = ("system", "staff", "validator")

#: The PERMITTED moves for ANY actor. ``cancelled`` is a dead end; ``paid`` leaves only by the
#: staff-only undo below. A status missing from both maps is a dead end by construction.
_PERMITTED: "dict[str, frozenset[str]]" = {
    "created": frozenset({"charge_sent", "paid", "cancelled"}),
    "charge_sent": frozenset({"paid", "cancelled"}),
}

#: The STAFF-ONLY undo of a mistaken ``paid`` — re-opening a sale somebody marked paid by error.
#: ONLY ``by_kind="staff"`` may do it (``system``/``validator`` are refused, FORBIDDEN); the move
#: is recorded as an event like any other, so the trail holds the undo.
_STAFF_ONLY: "dict[str, frozenset[str]]" = {
    "paid": frozenset({"charge_sent", "created"}),
}

#: The CLOSED set of reasons ``transition`` can return. ``""`` means it happened.
TRANSITION_OK = ""
TRANSITION_UNKNOWN_ORDER = "unknown_order"
TRANSITION_FORBIDDEN = "forbidden_transition"
TRANSITION_UNKNOWN_STATUS = "unknown_status"
TRANSITION_UNKNOWN_KIND = "unknown_kind"
TRANSITION_REASONS = (
    TRANSITION_OK, TRANSITION_UNKNOWN_ORDER, TRANSITION_FORBIDDEN,
    TRANSITION_UNKNOWN_STATUS, TRANSITION_UNKNOWN_KIND,
)

_REF_RE = re.compile(r"\A[A-Za-z0-9]{1,25}\Z")


def valid_ref(ref: str) -> bool:
    """``ref`` is 1–25 ASCII alphanumerics — what a Pix ``txid`` admits, and nothing else."""
    return bool(_REF_RE.match(ref))


def transition_reason(from_status: str, to: str, by_kind: str) -> str:
    """The closed-vocabulary verdict on the move ``from_status → to`` by ``by_kind``.

    Whether the order EXISTS and whether ``by_kind`` is in the alphabet are the caller's checks
    (``transition`` makes them before calling this). The actor matters for ONE move: the
    staff-only undo of a mistaken ``paid`` (``paid → charge_sent | created``); every other
    permitted move is open to any kind. ``""`` (:data:`TRANSITION_OK`) means permitted. One
    definition, shared by the in-memory store and any persistent adapter."""
    if to not in ORDER_STATUSES:
        return TRANSITION_UNKNOWN_STATUS
    if to in _PERMITTED.get(from_status, frozenset()):
        return TRANSITION_OK
    if by_kind == "staff" and to in _STAFF_ONLY.get(from_status, frozenset()):
        return TRANSITION_OK
    return TRANSITION_FORBIDDEN


@dataclass(frozen=True)
class Order:
    """One sale. ``total`` is a ``Decimal`` and the two commission fields are ``Decimal`` or
    ``None`` (never a float, never ``0`` for "not computed"); ``__post_init__`` refuses anything
    else, so a float cannot enter a store through any door."""

    tenant_id: str
    order_id: str
    ref: str
    identity_id: str
    total: Decimal
    persona_id: str = ""
    session_uuid: str = ""
    items: "tuple[Any, ...]" = ()
    currency: str = "R$"
    status: str = "created"
    method: str = ""
    commission_rate: Optional[Decimal] = None
    commission_amount: Optional[Decimal] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    #: WHEN the contact first SAID they paid this order. ``None`` = no claim yet, NEVER a fake
    #: time. Stamped once, set-if-null (:meth:`OrderStore.mark_claimed`); it moves no status.
    claimed_paid_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        if not valid_ref(self.ref):
            raise ValueError(f"orders.ref must be 1–25 alphanumerics, got {self.ref!r}")
        if self.status not in ORDER_STATUSES:
            raise ValueError(f"orders.status {self.status!r} not in {ORDER_STATUSES}")
        if self.method not in ORDER_METHODS:
            raise ValueError(f"orders.method {self.method!r} not in {ORDER_METHODS}")
        # `bool` is an `int` but not a `Decimal`; a float is rejected here, the strongest door.
        if not isinstance(self.total, Decimal):
            raise TypeError(f"orders.total must be Decimal, not {type(self.total).__name__}")
        for name, value in (("commission_rate", self.commission_rate),
                            ("commission_amount", self.commission_amount)):
            if value is not None and not isinstance(value, Decimal):
                raise TypeError(
                    f"orders.{name} must be Decimal or None (NULL = not computed, never a "
                    f"float, never 0), not {type(value).__name__}")


@dataclass(frozen=True)
class OrderEvent:
    """One status move on an order, written in the same step as the move itself. The actor is
    ``by_kind`` (``system``/``staff``/``validator``) — WHO is the host's audit, not here."""

    tenant_id: str
    order_id: str
    identity_id: str
    at: datetime
    from_status: str
    to_status: str
    by_kind: str


@dataclass(frozen=True)
class PaidByCustomer:
    """What one contact paid for in a window, in ONE currency (two are two rows, never one sum)."""

    identity_id: str
    currency: str
    orders: int
    total: Decimal


@runtime_checkable
class OrderStore(Protocol):
    """``(tenant_id, order_id)`` → the sale, with ``ref`` UNIQUE per tenant.

    A persistent adapter shares the rows across workers; :class:`InMemoryOrderStore` is for
    development and tests. The total arrives READY — the store keeps it, never computes it."""

    async def create(self, order: Order) -> None:
        """Store a NEW order. ``ValueError`` when its ``order_id`` or its ``ref`` is already used
        in the tenant: a create never writes over an order."""
        ...

    async def get(self, tenant_id: str, order_id: str) -> Optional[Order]:
        ...

    async def by_ref(self, tenant_id: str, ref: str) -> Optional[Order]:
        ...

    async def list(self, tenant_id: str, *, status: Optional[str] = None,
                   identity_id: Optional[str] = None, limit: int = 100) -> "List[Order]":
        """The tenant's orders, most recent first, optionally filtered by ``status`` and/or by
        ``identity_id`` (the contact), so a rule about ONE contact reads that contact's own
        orders and never the whole tenant's. ``identity_id=None`` is "no filter"; a BLANK one is
        nobody's, so it lists nothing, never the orders with no customer. The blanks around an id
        are not part of it (:func:`cogno_praxis.authorship.recorded_by`)."""
        ...

    async def paid_by_customer(self, tenant_id: str, *, since: datetime,
                               until: datetime) -> "List[PaidByCustomer]":
        """What each contact of the tenant paid for in ``[since, until)``: the orders that are
        ``paid`` NOW, by the day of their last change (``updated_at`` — no payment date is kept),
        one row per contact and currency. An order reopened or cancelled is not in it."""
        ...

    async def transition(self, tenant_id: str, order_id: str, to: str, *,
                         by_kind: str) -> "tuple[bool, str]":
        """Move the order to ``to`` and write the event atomically. The staff-only undo of a
        mistaken ``paid`` (``paid → charge_sent | created``) requires ``by_kind="staff"``.
        Returns ``(ok, reason)``, ``reason`` from :data:`TRANSITION_REASONS` (``""`` on
        success)."""
        ...

    async def events(self, tenant_id: str, order_id: str) -> "List[OrderEvent]":
        ...

    async def mark_claimed(self, tenant_id: str, ref: str, *, at: datetime) -> bool:
        """Stamp WHEN the contact first claimed they paid the order ``ref``. SET-IF-NULL: the
        first claim wins and a later one does not move it; returns ``True`` only when it was set
        now. An unknown ``ref`` is a no-op (``False``). This is not a status move — the order
        stays where it is until the team marks it paid."""
        ...


class InMemoryOrderStore:
    """Process-local orders, for development and tests. A deployment injects its own adapter."""

    def __init__(self) -> None:
        self._orders: "dict[tuple[str, str], Order]" = {}
        self._by_ref: "dict[tuple[str, str], str]" = {}        # (tenant, ref) → order_id
        self._events: "dict[tuple[str, str], list[OrderEvent]]" = {}

    async def create(self, order: Order) -> None:
        if (order.tenant_id, order.ref) in self._by_ref:
            raise ValueError(
                f"orders.ref {order.ref!r} already used in tenant {order.tenant_id!r}")
        if (order.tenant_id, order.order_id) in self._orders:
            raise ValueError(
                f"orders.order_id {order.order_id!r} already used in tenant {order.tenant_id!r}")
        now = order.created_at or datetime.now(timezone.utc)
        stored = replace(order, created_at=now, updated_at=order.updated_at or now)
        self._orders[(order.tenant_id, order.order_id)] = stored
        self._by_ref[(order.tenant_id, order.ref)] = order.order_id

    async def get(self, tenant_id: str, order_id: str) -> Optional[Order]:
        return self._orders.get((tenant_id, order_id))

    async def by_ref(self, tenant_id: str, ref: str) -> Optional[Order]:
        order_id = self._by_ref.get((tenant_id, ref))
        return self._orders.get((tenant_id, order_id)) if order_id else None

    async def list(self, tenant_id: str, *, status: Optional[str] = None,
                   identity_id: Optional[str] = None, limit: int = 100) -> "List[Order]":
        rows = [o for (t, _oid), o in self._orders.items()
                if t == tenant_id and (status is None or o.status == status)
                and (identity_id is None or recorded_by(o.identity_id, identity_id))]
        rows.sort(key=lambda o: (o.created_at or datetime.min, o.order_id), reverse=True)
        return rows[:max(0, int(limit))]

    async def paid_by_customer(self, tenant_id: str, *, since: datetime,
                               until: datetime) -> "List[PaidByCustomer]":
        sums: "dict[tuple[str, str], tuple[int, Decimal]]" = {}
        for (tenant, _oid), o in self._orders.items():
            if (tenant == tenant_id and o.status == "paid" and o.updated_at is not None
                    and since <= o.updated_at < until):
                count, total = sums.get((o.identity_id, o.currency), (0, Decimal(0)))
                sums[(o.identity_id, o.currency)] = (count + 1, total + o.total)
        return [PaidByCustomer(identity_id=who, currency=currency, orders=count, total=total)
                for (who, currency), (count, total) in sorted(sums.items())]

    async def transition(self, tenant_id: str, order_id: str, to: str, *,
                         by_kind: str) -> "tuple[bool, str]":
        if by_kind not in EVENT_KINDS:
            return (False, TRANSITION_UNKNOWN_KIND)
        order = self._orders.get((tenant_id, order_id))
        if order is None:
            return (False, TRANSITION_UNKNOWN_ORDER)
        reason = transition_reason(order.status, to, by_kind)
        if reason != TRANSITION_OK:
            return (False, reason)
        now = datetime.now(timezone.utc)
        self._orders[(tenant_id, order_id)] = replace(order, status=to, updated_at=now)
        self._events.setdefault((tenant_id, order_id), []).append(
            OrderEvent(tenant_id=tenant_id, order_id=order_id, identity_id=order.identity_id,
                       at=now, from_status=order.status, to_status=to, by_kind=by_kind))
        return (True, TRANSITION_OK)

    async def events(self, tenant_id: str, order_id: str) -> "List[OrderEvent]":
        return list(self._events.get((tenant_id, order_id), []))

    async def mark_claimed(self, tenant_id: str, ref: str, *, at: datetime) -> bool:
        order_id = self._by_ref.get((tenant_id, ref), "")
        order = self._orders.get((tenant_id, order_id)) if order_id else None
        if order is None or order.claimed_paid_at is not None:
            return False
        self._orders[(tenant_id, order_id)] = replace(order, claimed_paid_at=at)
        return True
