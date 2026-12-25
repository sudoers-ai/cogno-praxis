"""The store of the receipts contacts send — the port, the in-memory store and the deadline sweep.

A receipt row holds the FILE, so a persistent adapter encrypts it at rest: ``content`` is the
base64 of the bytes (:func:`cogno_praxis.seller.receipts.encode_content`), a ``str`` a text cipher
takes unchanged. The row carries ``identity_id`` (the customer), so erasing one contact reaches
their receipts by ``(tenant_id, identity_id)`` in one key, as it reaches their orders.

Who may read a receipt is the host's rule. Nothing here is logged: not the bytes, not the size,
not a name.

:class:`InMemoryOrderReceiptStore` keeps the rows in plaintext in the process, for development and
tests. :func:`purge_expired_receipts` is the deadline sweep a host schedules; the rule it applies
is :func:`cogno_praxis.seller.receipts.receipt_expired`.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, List, Optional, Protocol, runtime_checkable

from cogno_praxis.authorship import recorded_by
from cogno_praxis.seller.receipts import MAX_RECEIPTS_PER_ORDER, receipt_expired

__all__ = ["InMemoryOrderReceiptStore", "OrderReceipt", "OrderReceiptStore",
           "purge_expired_receipts"]


@dataclass(frozen=True)
class OrderReceipt:
    """One receipt a contact sent for an order. ``content`` is the base64 of the file bytes (a
    persistent adapter encrypts that column); ``size`` is the raw byte length; ``mime`` the
    file's declared type; ``receipt_id`` an opaque id the host mints. A listing shows the
    metadata; only a download reads ``content``."""

    tenant_id: str
    identity_id: str
    order_ref: str
    receipt_id: str
    mime: str
    size: int
    content: str
    created_at: Optional[datetime] = None


@runtime_checkable
class OrderReceiptStore(Protocol):
    """``(tenant_id, order_ref)`` → the receipts filed against the order."""

    async def put(self, receipt: OrderReceipt) -> "Optional[int]":
        """Store one receipt ATOMICALLY. Counting the order's receipts and writing the new one are
        ONE step under a per-order lock, so two files sent at once cannot both read a count of
        zero. Returns the PRIOR count (0, 1, …) when it was stored, or ``None`` when the per-order
        cap (:data:`~cogno_praxis.seller.receipts.MAX_RECEIPTS_PER_ORDER`) was already reached —
        so the caller that got ``0`` is the only one that announces the order's first receipt."""
        ...

    async def count_for_order(self, tenant_id: str, order_ref: str) -> int:
        """How many receipts the order already has."""
        ...

    async def list_for_order(self, tenant_id: str, order_ref: str) -> "List[OrderReceipt]":
        """The order's receipts, oldest first. A persistent adapter may leave ``content`` empty
        here: a listing shows the metadata."""
        ...

    async def get(self, tenant_id: str, order_ref: str,
                  receipt_id: str) -> "Optional[OrderReceipt]":
        """One receipt WITH its ``content``, in clear."""
        ...

    async def purge_expired(self, orders: Any, *, now: datetime, retention_days: int) -> int:
        """Delete every receipt of a CLOSED order past ``retention_days``; how many went. A
        receipt of an order still in ``charge_sent`` is kept
        (:func:`~cogno_praxis.seller.receipts.receipt_expired`)."""
        ...


class InMemoryOrderReceiptStore:
    """Process-local receipts, in plaintext, for development and tests."""

    def __init__(self, *, max_per_order: int = MAX_RECEIPTS_PER_ORDER) -> None:
        self._max = max_per_order
        self._rows: "dict[tuple[str, str], list[OrderReceipt]]" = {}
        self._locks: "dict[tuple[str, str], asyncio.Lock]" = {}

    def _lock(self, key: "tuple[str, str]") -> asyncio.Lock:
        # Created synchronously (no await between the get and the set), so two coroutines racing to
        # the SAME order get the SAME lock — the atomicity the cap and the "first receipt" need.
        lk = self._locks.get(key)
        if lk is None:
            lk = self._locks[key] = asyncio.Lock()
        return lk

    async def put(self, receipt: OrderReceipt) -> "Optional[int]":
        key = (receipt.tenant_id, receipt.order_ref)
        async with self._lock(key):
            prior = len(self._rows.get(key, ()))
            if prior >= self._max:
                return None
            stored = receipt if receipt.created_at is not None else _with_now(receipt)
            self._rows.setdefault(key, []).append(stored)
            return prior

    async def count_for_order(self, tenant_id: str, order_ref: str) -> int:
        return len(self._rows.get((tenant_id, order_ref), ()))

    async def list_for_order(self, tenant_id: str, order_ref: str) -> "List[OrderReceipt]":
        rows = list(self._rows.get((tenant_id, order_ref), ()))
        rows.sort(key=lambda r: (r.created_at or datetime.min.replace(tzinfo=timezone.utc),
                                 r.receipt_id))
        return rows

    async def get(self, tenant_id: str, order_ref: str,
                  receipt_id: str) -> "Optional[OrderReceipt]":
        for r in self._rows.get((tenant_id, order_ref), ()):
            if r.receipt_id == receipt_id:
                return r
        return None

    async def purge_expired(self, orders: Any, *, now: datetime, retention_days: int) -> int:
        removed = 0
        for key in list(self._rows.keys()):
            tenant_id, order_ref = key
            order = await orders.by_ref(tenant_id, order_ref) if orders is not None else None
            # An order that no longer exists leaves no deadline to read: its receipts go with the
            # contact's erasure, so a missing order here is simply nothing to sweep.
            if order is None:
                continue
            if receipt_expired(order, now, retention_days=retention_days):
                removed += len(self._rows.pop(key, ()))
        return removed

    async def delete_for_identity(self, tenant_id: str, identity_id: str) -> int:
        """Erase one contact's receipts in one tenant; how many went. A blank id is nobody's: it
        erases nothing, never the receipts with no sender. The blanks around an id are not part of
        it (:func:`cogno_praxis.authorship.recorded_by`)."""
        removed = 0
        for key in list(self._rows.keys()):
            kept = [r for r in self._rows[key]
                    if not (r.tenant_id == tenant_id and recorded_by(r.identity_id, identity_id))]
            removed += len(self._rows[key]) - len(kept)
            if kept:
                self._rows[key] = kept
            else:
                self._rows.pop(key, None)
        return removed


def _with_now(receipt: OrderReceipt) -> OrderReceipt:
    return replace(receipt, created_at=datetime.now(timezone.utc))


async def purge_expired_receipts(receipts: Any, orders: Any, *, now: "Optional[datetime]" = None,
                                 retention_days: int) -> int:
    """The deadline sweep: delete the receipts of orders closed more than ``retention_days`` ago,
    keep those of orders still in ``charge_sent``. Returns the count.

    Delegates to the store's own ``purge_expired`` (a join in a database, an iteration in memory),
    so there is ONE deadline rule (:func:`cogno_praxis.seller.receipts.receipt_expired`) behind
    both. ``receipts=None`` — a host with no such store — is nothing to sweep."""
    if receipts is None:
        return 0
    when = now if now is not None else datetime.now(timezone.utc)
    return await receipts.purge_expired(orders, now=when, retention_days=retention_days)
