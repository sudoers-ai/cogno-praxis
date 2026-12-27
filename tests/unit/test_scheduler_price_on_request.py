"""«Preço a combinar» — a DECLARED "to be agreed" price, for a service whose price is agreed case
by case, e.g. a tattoo.

A ``value_text`` that is EXACTLY one of :data:`PRICE_ON_REQUEST` (compared folded) carries no
money and is still VALID: it is published, summed (never as 0 — surfaced as "a combinar") and
booked by duration + professional like any priced item. "a combinar 50" is NOT a member, so it
stays the unreadable-value refusal. The rare professional name keeps no real person's name reading
as a label.
"""

from __future__ import annotations

from datetime import date

import pytest

from cogno_praxis.scheduler import catalog as C
from cogno_praxis.scheduler.engine import SchedulerConfig
from cogno_praxis.scheduler.server import build_server
from cogno_praxis.scheduler.service import SchedulerService
from cogno_praxis.scheduler.store import Host, InMemoryAppointmentStore

TODAY = date(2026, 7, 6)          # a Monday
TOMORROW = "2026-07-07"           # a Tuesday — a working day


def _salon() -> "list[Host]":
    return [Host("belmira", "Belmira Quostral", "Cabeleireira")]


# ── the predicate: one reader, folded + exact ───────────────────────────────────────────────
def test_is_price_on_request_folds_and_is_exact():
    assert C.is_price_on_request("a combinar") is True
    assert C.is_price_on_request("A Combinar") is True          # case folded
    assert C.is_price_on_request("  sob consulta  ") is True    # surrounding space stripped
    assert C.is_price_on_request("preço a combinar") is True
    assert C.is_price_on_request("PREÇO A COMBINAR") is True    # accents folded
    # not members: a price, a mix, a trailing punctuation, the empty string
    assert C.is_price_on_request("R$ 90,00") is False
    assert C.is_price_on_request("a combinar 50") is False
    assert C.is_price_on_request("a combinar.") is False
    assert C.is_price_on_request("") is False


# ── parse: a declared "a combinar" is VALID, a mix is not ────────────────────────────────────
def test_parse_accepts_each_price_on_request_phrase_as_a_service():
    for phrase in C.PRICE_ON_REQUEST:
        block = f"SERVIÇOS:\n- Tatuagem | 60 min | {phrase} | Belmira\n"
        parse = C.parse_catalog_block(block, _salon())
        assert not parse.invalid, f"{phrase!r} should be a valid value"
        assert parse.services[0].value_text == phrase          # stored as written


def test_parse_accepts_price_on_request_for_a_product():
    block = "PRODUTOS:\n- Pomada artesanal | sob consulta\n"
    parse = C.parse_catalog_block(block, _salon())
    assert not parse.invalid
    assert parse.products[0].value_text == "sob consulta"


def test_parse_refuses_a_price_on_request_mixed_with_a_number():
    """"a combinar 50" is not an exact member → the unreadable-value refusal, as today."""
    block = "SERVIÇOS:\n- Tatuagem | 60 min | a combinar 50 | Belmira\n"
    parse = C.parse_catalog_block(block, _salon())
    assert not parse.items
    assert [i.reason for i in parse.invalid] == [C.REASON_VALUE]


def test_parse_still_refuses_a_plainly_unreadable_value():
    block = "SERVIÇOS:\n- Tatuagem | 60 min | xpto | Belmira\n"
    parse = C.parse_catalog_block(block, _salon())
    assert [i.reason for i in parse.invalid] == [C.REASON_VALUE]


# ── the total: an "a combinar" item is never summed as 0 ─────────────────────────────────────
def _items(dicts):
    return C.validate_item_dicts(dicts, _salon()).items


def test_total_with_an_a_combinar_item_shows_it_and_never_sums_it_as_zero():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]},
        {"kind": "service", "name": "Corte", "value_text": "R$ 30,00",
         "duration_minutes": 30, "host_ids": ["belmira"]}])
    total, currency, lines = C.catalog_total(["service:tatuagem", "service:corte"], items)
    # the priced item alone makes the number — the "a combinar" one is NOT added as 0
    assert (str(total), currency) == ("30.00", "R$")
    assert lines == [("Tatuagem", "a combinar"), ("Corte", "R$ 30,00")]


def test_total_of_only_a_combinar_items_is_zero_but_the_line_carries_the_label():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]}])
    total, _currency, lines = C.catalog_total(["service:tatuagem"], items)
    assert total == 0                                   # nothing priced to add
    assert lines == [("Tatuagem", "a combinar")]        # never dropped, never a number


def test_total_still_refuses_a_truly_missing_value():
    items = _items([{"kind": "product", "name": "Brinde", "value_text": ""}])
    with pytest.raises(C.CatalogTotalError):
        C.catalog_total(["product:brinde"], items)


# ── the render the Secretária reads ──────────────────────────────────────────────────────────
def _text(call_result):
    content = call_result[0]
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text")


def _server_with(items):
    store = InMemoryAppointmentStore()
    store.put_host(Host("belmira", "Belmira Quostral", "Cabeleireira"))
    return build_server(SchedulerService(store, config=SchedulerConfig(),
                                         today=lambda: TODAY, catalog=items))


async def test_list_services_prints_a_combinar_verbatim():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]}])
    out = _text(await _server_with(items).call_tool("list_services", {}))
    assert "Tatuagem — 1 h — a combinar — Belmira Quostral" in out


async def test_total_render_appends_a_combinar_to_the_priced_part():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]},
        {"kind": "service", "name": "Corte", "value_text": "R$ 30,00",
         "duration_minutes": 30, "host_ids": ["belmira"]}])
    out = _text(await _server_with(items).call_tool(
        "list_services", {"total_of": "Tatuagem, Corte"}))
    assert "R$ 30,00 + a combinar" in out
    assert "R$ 0,00" not in out


async def test_a_total_over_a_thousand_is_written_as_every_amount_is():
    items = _items([
        {"kind": "service", "name": name, "value_text": value,
         "duration_minutes": 60, "host_ids": ["belmira"]}
        for name, value in (("Tatuagem", "R$ 1.000,00"), ("Corte", "R$ 250,00"))])
    out = _text(await _server_with(items).call_tool("list_services", {"total_of": "Tatuagem, Corte"}))
    assert out.endswith(": R$ 1.250,00")


async def test_total_render_of_only_a_combinar_is_just_a_combinar():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]}])
    out = _text(await _server_with(items).call_tool(
        "list_services", {"total_of": "Tatuagem"}))
    assert "Total (Tatuagem (a combinar)): a combinar" in out
    assert "R$ 0,00" not in out


# ── the booking: an "a combinar" service books, carrying its label ──────────────────────────
def test_an_a_combinar_service_can_be_booked_and_keeps_its_value():
    items = _items([
        {"kind": "service", "name": "Tatuagem", "value_text": "a combinar",
         "duration_minutes": 60, "host_ids": ["belmira"]}])
    store = InMemoryAppointmentStore()
    store.put_host(Host("belmira", "Belmira Quostral", "Cabeleireira"))
    svc = SchedulerService(store, config=SchedulerConfig(), today=lambda: TODAY, catalog=items)
    appt = svc.book("belmira", TOMORROW, "10:00", "Odilse Trankave Murno",
                    service_id="service:tatuagem")
    assert appt.service_id == "service:tatuagem"
    assert appt.duration_minutes == 60
    assert appt.value_text == "a combinar"              # the label rode onto the row, not a 0
