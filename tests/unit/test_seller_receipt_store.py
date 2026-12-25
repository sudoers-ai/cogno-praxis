"""``cogno_praxis.seller.receipt_store``: the cap is atomic, the sweep never touches an open order.

Every id and file here is invented.
"""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cogno_praxis.seller.orders import InMemoryOrderStore, Order
from cogno_praxis.seller.receipt_store import (InMemoryOrderReceiptStore, OrderReceipt,
                                               OrderReceiptStore, purge_expired_receipts)
from cogno_praxis.seller.receipts import MAX_RECEIPTS_PER_ORDER

NOW = datetime(2031, 3, 10, 12, 0, tzinfo=timezone.utc)


def _receipt(rid: str = "x1", *, ref: str = "R1", who: str = "contact-1", tenant: str = "tenant-a",
             created_at: "datetime | None" = None) -> OrderReceipt:
    return OrderReceipt(tenant_id=tenant, identity_id=who, order_ref=ref, receipt_id=rid,
                        mime="image/png", size=2, content="YWI=", created_at=created_at)


async def test_put_answers_the_prior_count_and_none_over_the_cap():
    store = InMemoryOrderReceiptStore()
    assert [await store.put(_receipt(f"x{i}")) for i in range(4)] == [0, 1, 2, None]
    assert await store.count_for_order("tenant-a", "R1") == MAX_RECEIPTS_PER_ORDER == 3
    # the cap is per order and per tenant
    assert await store.put(_receipt("y1", ref="R2")) == 0
    assert await store.put(_receipt("y2", tenant="tenant-b")) == 0


async def test_the_cap_is_the_callers_when_it_says_so():
    store = InMemoryOrderReceiptStore(max_per_order=1)
    assert [await store.put(_receipt(f"x{i}")) for i in range(2)] == [0, None]


async def test_files_sent_at_once_have_one_first_and_never_pass_the_cap():
    store = InMemoryOrderReceiptStore()
    priors = await asyncio.gather(*(store.put(_receipt(f"c{i}")) for i in range(6)))
    assert sorted(p for p in priors if p is not None) == [0, 1, 2]
    assert priors.count(None) == 3
    assert await store.count_for_order("tenant-a", "R1") == 3


async def test_a_listing_is_oldest_first_and_a_row_is_read_in_its_tenant_and_order():
    store = InMemoryOrderReceiptStore()
    await store.put(_receipt("late", created_at=NOW))
    await store.put(_receipt("b", created_at=NOW - timedelta(days=1)))
    await store.put(_receipt("a", created_at=NOW - timedelta(days=1)))
    rows = await store.list_for_order("tenant-a", "R1")
    assert [r.receipt_id for r in rows] == ["a", "b", "late"]
    got = await store.get("tenant-a", "R1", "b")
    assert got is not None and (got.content, got.mime, got.size) == ("YWI=", "image/png", 2)
    assert await store.get("tenant-a", "R1", "nope") is None
    assert await store.get("tenant-b", "R1", "b") is None
    assert await store.get("tenant-a", "R2", "b") is None
    assert await store.list_for_order("tenant-b", "R1") == []


async def test_a_receipt_with_no_moment_is_stamped_and_one_with_it_is_kept():
    store = InMemoryOrderReceiptStore()
    before = datetime.now(timezone.utc)
    await store.put(_receipt("stamped"))
    await store.put(_receipt("given", created_at=NOW))
    stamped, given = (await store.get("tenant-a", "R1", "stamped"),
                      await store.get("tenant-a", "R1", "given"))
    assert stamped is not None and stamped.created_at is not None and given is not None
    assert before <= stamped.created_at <= datetime.now(timezone.utc)
    assert given.created_at == NOW


async def test_erasing_a_contact_reaches_only_their_rows():
    store = InMemoryOrderReceiptStore()
    await store.put(_receipt("mine"))
    await store.put(_receipt("mine-too", ref="R2"))
    await store.put(_receipt("theirs", ref="R2", who="contact-2"))
    await store.put(_receipt("other-tenant", tenant="tenant-b"))
    assert await store.delete_for_identity("tenant-a", "contact-1") == 2
    assert await store.count_for_order("tenant-a", "R1") == 0
    assert [r.receipt_id for r in await store.list_for_order("tenant-a", "R2")] == ["theirs"]
    assert await store.count_for_order("tenant-b", "R1") == 1
    assert await store.delete_for_identity("tenant-a", "contact-1") == 0


@pytest.mark.parametrize("asked, gone", [
    ("", set()), ("   ", set()), ("\t\n", set()), (None, set()),     # nobody sent no file
    ("contact-1", {"mine", "spaced"}), (" contact-1 ", {"mine", "spaced"}),
    ("contact-10", {"longer"}), ("CONTACT-1", set())],
    ids=["empty", "spaces", "a tab and a line", "none", "the id", "blanks around it", "a longer id",
         "another case"])
async def test_erasing_a_contact_takes_their_rows_however_the_id_was_written_and_no_ownerless_one(
        asked, gone):
    store, senders = InMemoryOrderReceiptStore(), {"mine": "contact-1", "spaced": "contact-1 ",
                                                   "longer": "contact-10", "unsigned": "", "blank": "  "}
    for rid, who in senders.items():
        await store.put(_receipt(rid, ref=rid, who=who))
        await store.put(_receipt(rid, ref=rid, who=who, tenant="tenant-b"))
    assert await store.delete_for_identity("tenant-a", asked) == len(gone)
    assert {r for r in senders if await store.count_for_order("tenant-a", r)} == set(senders) - gone
    assert {r for r in senders if await store.count_for_order("tenant-b", r)} == set(senders)


async def test_the_sweep_takes_the_closed_and_old_and_leaves_every_open_order():
    store, orders = InMemoryOrderReceiptStore(), InMemoryOrderStore()
    for ref, status, days in [("OLDPAID", "paid", 100), ("OLDGONE", "cancelled", 100),
                              ("NEWPAID", "paid", 10), ("OPEN", "charge_sent", 100)]:
        await orders.create(Order(tenant_id="tenant-a", order_id=f"o-{ref}", ref=ref,
                                  identity_id="contact-1", total=Decimal("10.00"), status=status,
                                  updated_at=NOW - timedelta(days=days)))
        await store.put(_receipt(f"r-{ref}", ref=ref))
    await store.put(_receipt("r-orphan", ref="NOORDER"))
    assert await purge_expired_receipts(store, orders, now=NOW, retention_days=90) == 2
    left = {ref: await store.count_for_order("tenant-a", ref)
            for ref in ("OLDPAID", "OLDGONE", "NEWPAID", "OPEN", "NOORDER")}
    assert left == {"OLDPAID": 0, "OLDGONE": 0, "NEWPAID": 1, "OPEN": 1, "NOORDER": 1}
    assert await purge_expired_receipts(store, None, now=NOW, retention_days=0) == 0


@pytest.mark.parametrize("theirs", ["charge_sent", "paid", None], ids=["open", "recent", "none"])
async def test_the_sweep_reads_each_order_in_its_own_tenant(theirs):
    """Two companies with the same ``ref``: one's order is closed and old, the other's is open, is
    recent, or is not there. Only the first one's receipts go, whichever was stored first."""
    for first, second in (("tenant-a", "tenant-b"), ("tenant-b", "tenant-a")):
        store, orders = InMemoryOrderReceiptStore(), InMemoryOrderStore()
        for tenant, status, days in (("tenant-a", "paid", 100), ("tenant-b", theirs, 10)):
            if status is not None:
                await orders.create(Order(tenant_id=tenant, order_id="o-1", ref="SAME",
                                          identity_id="contact-1", total=Decimal("10.00"),
                                          status=status, updated_at=NOW - timedelta(days=days)))
        for tenant in (first, second):
            for n in range(2):
                await store.put(_receipt(f"{tenant}-{n}", ref="SAME", tenant=tenant))
        assert await purge_expired_receipts(store, orders, now=NOW, retention_days=90) == 2
        assert await store.list_for_order("tenant-a", "SAME") == []
        assert [r.receipt_id for r in await store.list_for_order("tenant-b", "SAME")] == [
            "tenant-b-0", "tenant-b-1"]
        assert await purge_expired_receipts(store, orders, now=NOW, retention_days=90) == 0


async def test_the_sweep_reads_the_clock_when_no_moment_is_given_and_nothing_with_no_store():
    store, orders = InMemoryOrderReceiptStore(), InMemoryOrderStore()
    await orders.create(Order(tenant_id="tenant-a", order_id="o-1", ref="R1", identity_id="c",
                              total=Decimal("1"), status="paid",
                              updated_at=datetime.now(timezone.utc) - timedelta(days=8)))
    await store.put(_receipt())
    assert await purge_expired_receipts(store, orders, retention_days=9) == 0
    assert await purge_expired_receipts(store, orders, retention_days=7) == 1
    assert await purge_expired_receipts(None, orders, retention_days=0) == 0


def test_the_in_memory_store_is_the_port():
    assert isinstance(InMemoryOrderReceiptStore(), OrderReceiptStore)


async def test_the_oldest_file_comes_first_whatever_its_id():
    store = InMemoryOrderReceiptStore()
    for rid, days in (("x1", 2), ("x2", 3), ("x3", 1)):
        await store.put(_receipt(rid, created_at=NOW + timedelta(days=days)))
    rows = await store.list_for_order("tenant-a", "R1")
    assert [r.receipt_id for r in rows] == ["x3", "x1", "x2"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        rows[0].content = ""          # type: ignore[misc]
