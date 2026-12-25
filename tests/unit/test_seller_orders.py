"""``cogno_praxis.seller.orders``: the money is exact, the moves are closed, the trail is whole.

The ``Decimal`` goes in and comes back EXACT and anything else is refused at construction; the two
commission fields are ``Decimal`` or ``None``, where ``None`` means "not calculated"; ``ref`` is
unique per tenant; every permitted move happens and every other one is refused with a reason of the
closed set; one event is written per move; and one tenant never reads another's rows.

Every id, name and value here is invented.
"""

from __future__ import annotations

import dataclasses
import itertools
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cogno_praxis.seller import orders
from cogno_praxis.seller.orders import (EVENT_KINDS, ORDER_METHODS, ORDER_STATUSES,
                                        TRANSITION_FORBIDDEN, TRANSITION_OK, TRANSITION_REASONS,
                                        TRANSITION_UNKNOWN_KIND, TRANSITION_UNKNOWN_ORDER,
                                        TRANSITION_UNKNOWN_STATUS, InMemoryOrderStore, Order,
                                        OrderEvent, OrderStore, PaidByCustomer, transition_reason,
                                        valid_ref)

T0 = datetime(2031, 3, 1, 9, 0, tzinfo=timezone.utc)


def _order(**kw: object) -> Order:
    base: "dict[str, object]" = dict(tenant_id="tenant-a", order_id="o-1", ref="REF7QW",
                                     identity_id="contact-1", total=Decimal("150.10"))
    base.update(kw)
    return Order(**base)  # type: ignore[arg-type]


# ── the money ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad", [150.10, 15010, True, "150.10", None, float("nan")])
def test_a_total_that_is_not_a_decimal_is_refused_at_construction(bad):
    with pytest.raises(TypeError, match="orders.total must be Decimal"):
        _order(total=bad)


@pytest.mark.parametrize("text", [
    "0", "0.00", "-0.00", "0.01", "150.10", "150.1", "1E+2", "0.1", "0.30000000000000004",
    "99999999999999999999999999.99", "-12.34", "1.005", "0.000000000000000001"])
async def test_the_decimal_comes_back_with_the_same_digits_and_the_same_exponent(text):
    store = InMemoryOrderStore()
    await store.create(_order(total=Decimal(text)))
    got = await store.get("tenant-a", "o-1")
    assert got is not None
    # `str` and not `==`: "150.1" equals "150.10" as a number and is another writing of it
    assert str(got.total) == str(Decimal(text)) and isinstance(got.total, Decimal)


async def test_the_nearest_float_is_not_the_amount():
    store = InMemoryOrderStore()
    await store.create(_order(total=Decimal("150.10")))
    got = await store.get("tenant-a", "o-1")
    assert got is not None and got.total != Decimal(150.10)


def test_a_commission_is_a_decimal_or_none_and_none_is_not_zero():
    filled = _order(commission_rate=Decimal("0.0750"), commission_amount=Decimal("11.26"))
    assert (filled.commission_rate, filled.commission_amount) == (Decimal("0.0750"),
                                                                  Decimal("11.26"))
    bare = _order()
    assert bare.commission_rate is None and bare.commission_amount is None
    for field in ("commission_rate", "commission_amount"):
        for bad in (0.075, 0, "0.075"):
            with pytest.raises(TypeError, match=f"orders.{field} must be Decimal or None"):
                _order(**{field: bad})


async def test_a_commission_nobody_calculated_stays_none_through_the_store():
    store = InMemoryOrderStore()
    await store.create(_order())
    got = await store.get("tenant-a", "o-1")
    assert got is not None and got.commission_rate is None and got.commission_amount is None


# ── ref, status, method ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ref,ok", [
    ("REF7QW", True), ("A" * 25, True), ("a", True), ("0", True),
    ("", False), ("A" * 26, False), ("REF-7QW", False), ("REF 7QW", False), ("REF7QW\n", False),
    ("RÉF", False), ("\uff21BC", False), ("REF_1", False)])
def test_a_ref_is_1_to_25_ascii_alphanumerics(ref, ok):
    assert valid_ref(ref) is ok
    if ok:
        assert _order(ref=ref).ref == ref
    else:
        with pytest.raises(ValueError, match="orders.ref"):
            _order(ref=ref)


def test_an_unknown_status_or_method_is_refused_at_construction():
    for status in ORDER_STATUSES:
        assert _order(status=status).status == status
    for method in ORDER_METHODS:
        assert _order(method=method).method == method
    with pytest.raises(ValueError, match="orders.status"):
        _order(status="refunded")
    with pytest.raises(ValueError, match="orders.method"):
        _order(method="cash")


@pytest.mark.parametrize("ref", ["OTHER1", "REF7QW"])
@pytest.mark.parametrize("status", ORDER_STATUSES)
async def test_an_order_is_never_written_over(status, ref):
    """The id of an order that exists is an error, with another ``ref`` as with its own, and what
    was stored is what is still there: the row, its handle and its trail."""
    store = InMemoryOrderStore()
    await store.create(_order())
    if status != "created":
        assert await store.transition("tenant-a", "o-1", status, by_kind="staff") == (True, "")
    before = (await store.get("tenant-a", "o-1"), await store.events("tenant-a", "o-1"))
    with pytest.raises(ValueError, match="orders.(order_id 'o-1'|ref 'REF7QW') already used"):
        await store.create(_order(ref=ref, total=Decimal("1.00"), identity_id="contact-2"))
    assert (await store.get("tenant-a", "o-1"), await store.events("tenant-a", "o-1")) == before
    assert await store.by_ref("tenant-a", "OTHER1") is None
    assert await store.by_ref("tenant-a", "REF7QW") == before[0]
    assert len(await store.list("tenant-a")) == 1
    # the same id in another tenant is another order
    await store.create(_order(tenant_id="tenant-b", ref="OTHER1"))
    assert await store.get("tenant-a", "o-1") == before[0]


async def test_a_ref_is_unique_in_a_tenant_and_free_in_another():
    store = InMemoryOrderStore()
    await store.create(_order())
    with pytest.raises(ValueError, match="already used"):
        await store.create(_order(order_id="o-2"))
    await store.create(_order(tenant_id="tenant-b", order_id="o-3", identity_id="contact-2"))
    mine, theirs = await store.by_ref("tenant-a", "REF7QW"), await store.by_ref("tenant-b", "REF7QW")
    assert mine is not None and theirs is not None
    assert (mine.order_id, theirs.order_id) == ("o-1", "o-3")
    assert await store.by_ref("tenant-a", "NOPE") is None


# ── the moves ─────────────────────────────────────────────────────────────────────────────
#: The whole table, written out: ``(from, to) → who may do it``. Everything else is refused.
_ALLOWED = {
    ("created", "charge_sent"): set(EVENT_KINDS),
    ("created", "paid"): set(EVENT_KINDS),
    ("created", "cancelled"): set(EVENT_KINDS),
    ("charge_sent", "paid"): set(EVENT_KINDS),
    ("charge_sent", "cancelled"): set(EVENT_KINDS),
    ("paid", "charge_sent"): {"staff"},
    ("paid", "created"): {"staff"},
}


@pytest.mark.parametrize("start,to,kind",
                         list(itertools.product(ORDER_STATUSES, ORDER_STATUSES, EVENT_KINDS)))
def test_the_whole_transition_table(start, to, kind):
    allowed = kind in _ALLOWED.get((start, to), set())
    assert transition_reason(start, to, kind) == (TRANSITION_OK if allowed
                                                  else TRANSITION_FORBIDDEN)


def test_the_reasons_are_a_closed_set():
    assert transition_reason("created", "refunded", "staff") == TRANSITION_UNKNOWN_STATUS
    assert transition_reason("no such status", "paid", "staff") == TRANSITION_FORBIDDEN
    assert set(TRANSITION_REASONS) == {
        TRANSITION_OK, TRANSITION_UNKNOWN_ORDER, TRANSITION_FORBIDDEN, TRANSITION_UNKNOWN_STATUS,
        TRANSITION_UNKNOWN_KIND}


async def test_each_permitted_move_writes_one_event_and_each_refused_one_none():
    store = InMemoryOrderStore()
    await store.create(_order())
    move = store.transition
    assert await move("tenant-a", "o-1", "charge_sent", by_kind="system") == (True, "")
    assert await move("tenant-a", "o-1", "paid", by_kind="validator") == (True, "")
    assert await move("tenant-a", "o-1", "charge_sent", by_kind="system") == (
        False, TRANSITION_FORBIDDEN)
    assert await move("tenant-a", "o-1", "charge_sent", by_kind="staff") == (True, "")
    assert await move("tenant-a", "o-1", "cancelled", by_kind="staff") == (True, "")
    assert await move("tenant-a", "o-1", "created", by_kind="staff") == (
        False, TRANSITION_FORBIDDEN)
    events = await store.events("tenant-a", "o-1")
    assert all(isinstance(e, OrderEvent) and e.identity_id == "contact-1" for e in events)
    assert [(e.from_status, e.to_status, e.by_kind) for e in events] == [
        ("created", "charge_sent", "system"), ("charge_sent", "paid", "validator"),
        ("paid", "charge_sent", "staff"), ("charge_sent", "cancelled", "staff")]
    moved = await store.get("tenant-a", "o-1")
    assert moved is not None and moved.status == "cancelled"
    assert moved.updated_at == events[-1].at              # the row and its last event agree
    assert await store.events("tenant-b", "o-1") == []


async def test_an_unknown_order_status_or_kind_is_named():
    store = InMemoryOrderStore()
    await store.create(_order())
    assert await store.transition("tenant-a", "o-9", "paid", by_kind="system") == (
        False, TRANSITION_UNKNOWN_ORDER)
    assert await store.transition("tenant-b", "o-1", "paid", by_kind="system") == (
        False, TRANSITION_UNKNOWN_ORDER)
    assert await store.transition("tenant-a", "o-1", "refunded", by_kind="system") == (
        False, TRANSITION_UNKNOWN_STATUS)
    assert await store.transition("tenant-a", "o-1", "paid", by_kind="customer") == (
        False, TRANSITION_UNKNOWN_KIND)
    assert await store.events("tenant-a", "o-1") == []


def test_a_record_is_never_edited_in_place():
    row = PaidByCustomer("contact-1", "R$", 1, Decimal("1"))
    event = OrderEvent("tenant-a", "o-1", "contact-1", T0, "created", "paid", "staff")
    for record, field in ((_order(), "total"), (event, "to_status"), (row, "total")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, field, None)


async def test_the_moments_given_are_kept_and_the_missing_ones_stamped():
    store = InMemoryOrderStore()
    before = datetime.now(timezone.utc)
    await store.create(_order(order_id="o-1", ref="R1", created_at=T0))
    await store.create(_order(order_id="o-2", ref="R2", created_at=T0,
                              updated_at=T0 + timedelta(hours=1)))
    await store.create(_order(order_id="o-3", ref="R3"))
    given, both, neither = [await store.get("tenant-a", f"o-{i}") for i in (1, 2, 3)]
    assert (given.created_at, given.updated_at) == (T0, T0)
    assert (both.created_at, both.updated_at) == (T0, T0 + timedelta(hours=1))
    assert before <= neither.created_at == neither.updated_at <= datetime.now(timezone.utc)


# ── reads ─────────────────────────────────────────────────────────────────────────────────
async def test_a_listing_is_the_tenants_newest_first_and_filtered():
    store = InMemoryOrderStore()
    for i, (who, status) in enumerate([("contact-1", "created"), ("contact-2", "paid"),
                                       ("contact-1", "paid")]):
        await store.create(_order(order_id=f"o-{i}", ref=f"R{i}", identity_id=who, status=status,
                                  created_at=T0 + timedelta(hours=i)))
    await store.create(_order(tenant_id="tenant-b", order_id="o-9", ref="R9"))

    async def ids(**kw: object) -> "list[str]":
        return [o.order_id for o in await store.list("tenant-a", **kw)]  # type: ignore[arg-type]

    assert await ids() == ["o-2", "o-1", "o-0"]
    assert await ids(status="paid") == ["o-2", "o-1"]
    assert await ids(identity_id="contact-1") == ["o-2", "o-0"]
    assert await ids(identity_id="contact-1", status="paid") == ["o-2"]
    assert await ids(limit=2) == ["o-2", "o-1"]
    assert await ids(limit=0) == [] and await ids(limit=-3) == []


@pytest.mark.parametrize("asked, theirs", [
    ("", []), ("   ", []), ("\t\n", []),              # nobody is the customer of no order
    ("contact-1", ["o-2", "o-1"]), (" contact-1 ", ["o-2", "o-1"]), ("contact-10", ["o-3"]),
    ("CONTACT-1", []), (None, ["o-4", "o-3", "o-2", "o-1", "o-0"])],
    ids=["empty", "spaces", "a tab and a line", "the id", "blanks around it", "a longer id",
         "another case", "no filter"])
async def test_a_listing_by_contact_has_the_orders_of_that_contact_and_none_without_an_owner(
        asked, theirs):
    store = InMemoryOrderStore()
    for i, who in enumerate(["", "contact-1", "contact-1 ", "contact-10", "  "]):
        await store.create(_order(order_id=f"o-{i}", ref=f"R{i}", identity_id=who,
                                  created_at=T0 + timedelta(hours=i)))
    assert [o.order_id for o in await store.list("tenant-a", identity_id=asked)] == theirs


async def test_a_listing_nobody_bounded_is_a_hundred():
    store = InMemoryOrderStore()
    for i in range(101):
        await store.create(_order(order_id=f"o-{i}", ref=f"R{i}"))
    assert len(await store.list("tenant-a")) == 100
    assert len(await store.list("tenant-a", limit=101)) == 101


async def test_what_each_contact_paid_is_one_row_per_currency_and_a_half_open_window():
    store = InMemoryOrderStore()
    rows = [("contact-1", "R$", "0.10", 0), ("contact-1", "R$", "0.20", 1),
            ("contact-1", "US$", "5.00", 1), ("contact-2", "R$", "7.00", 2)]
    for i, (who, currency, total, hours) in enumerate(rows):
        await store.create(_order(order_id=f"o-{i}", ref=f"R{i}", identity_id=who, status="paid",
                                  currency=currency, total=Decimal(total),
                                  updated_at=T0 + timedelta(hours=hours)))
    await store.create(_order(order_id="o-open", ref="OPEN", updated_at=T0))      # not paid
    got = await store.paid_by_customer("tenant-a", since=T0, until=T0 + timedelta(hours=2))
    # 0.10 + 0.20 is 0.30 exactly, and the row AT ``until`` is outside
    assert got == [PaidByCustomer("contact-1", "R$", 2, Decimal("0.30")),
                   PaidByCustomer("contact-1", "US$", 1, Decimal("5.00"))]
    assert await store.paid_by_customer("tenant-b", since=T0, until=T0 + timedelta(days=9)) == []


async def test_a_claim_is_stamped_once_and_moves_no_status():
    store = InMemoryOrderStore()
    await store.create(_order(status="charge_sent"))
    assert await store.mark_claimed("tenant-a", "REF7QW", at=T0) is True
    assert await store.mark_claimed("tenant-a", "REF7QW", at=T0 + timedelta(days=1)) is False
    assert await store.mark_claimed("tenant-a", "NOPE", at=T0) is False
    assert await store.mark_claimed("tenant-b", "REF7QW", at=T0) is False
    got = await store.get("tenant-a", "o-1")
    assert got is not None and got.claimed_paid_at == T0 and got.status == "charge_sent"


def test_the_in_memory_store_is_the_port_and_the_module_exports_what_it_names():
    assert isinstance(InMemoryOrderStore(), OrderStore)
    assert all(hasattr(orders, name) for name in orders.__all__)


async def test_the_newest_order_comes_first_whatever_its_id():
    store = InMemoryOrderStore()
    for order_id, ref, days in (("o-1", "R1", 2), ("o-2", "R2", 3), ("o-3", "R3", 1)):
        await store.create(_order(order_id=order_id, ref=ref, created_at=T0 + timedelta(days=days)))
    assert [o.order_id for o in await store.list("tenant-a")] == ["o-2", "o-1", "o-3"]
