"""``cogno_praxis.money``: how the dots and the commas of a number are read, and how an amount is written.

Three readers share it, and what each one answers for the same text is in one table here: the ledger
(``parse_amount``), the pay rules (``parse_money``, and ``parse_quantity`` for hours and percentages) and
the values a business declares (``declared_values``). Where two of them differ, they differ on purpose.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from cogno_praxis import declared_values
from cogno_praxis.bookkeeper.engine import BookkeeperError, parse_amount
from cogno_praxis.coordinator import CoordinatorConfig, parse_bonus_tiers, parse_money
from cogno_praxis.coordinator.pay import parse_quantity
from cogno_praxis.money import money_brl, value_of

# ── one number, its separators ───────────────────────────────────────────────────────────

#: ``(written, read where a lone comma is the decimal point, read where it groups thousands)``.
_WRITTEN = [
    ("120", "120", "120"),
    ("0", "0", "0"),
    ("1.250", "1250", "1250"),
    ("12.500", "12500", "12500"),
    ("1.250.000", "1250000", "1250000"),
    ("1.250.000.000", "1250000000", "1250000000"),
    ("0.125", "125", "125"),
    ("-1.250", "-1250", "-1250"),
    ("120.5", "120.5", "120.5"),
    ("120.50", "120.50", "120.50"),
    ("1.2345", "1.2345", "1.2345"),
    ("1250.000", "1250.000", "1250.000"),           # four digits before it: the dot groups nothing
    ("12,5", "12.5", "12.5"),
    ("1,250", "1.250", "1250"),
    ("1,250,000", None, "1250000"),
    ("1250,000", "1250.000", "1250.000"),
    ("1.500,50", "1500.50", "1500.50"),
    ("1,500.50", "1500.50", "1500.50"),
    ("1.250.000,75", "1250000.75", "1250000.75"),
    ("1,250,000.75", "1250000.75", "1250000.75"),
    ("1.250,000", "1250.000", "1250.000"),
    ("-1.500,50", "-1500.50", "-1500.50"),
    *((junk, None, None) for junk in (
        "", " ", ".", ",", "-", "5.", "5,", ".5", ",5", "1.2.3", "1.25.000", "1.2500.000", "12,3,4",
        "1,2.3,4", "1.2,3.4", "1 250", "R$ 1", "1-2", "--1", "1.250\n", "1e3", "inf", "nan", "1_000")),
]


@pytest.mark.parametrize("written,decimal,thousands", _WRITTEN)
def test_a_number_is_read_by_its_separators(written, decimal, thousands):
    for lone_comma, expected in (("decimal", decimal), ("thousands", thousands)):
        assert value_of(written, lone_comma=lone_comma) == (None if expected is None else Decimal(expected))


# ── the readers that share it ────────────────────────────────────────────────────────────

#: ``(written, the ledger, a rate, hours or a percentage, a declared value)``; ``None`` is a refusal.
_READERS = [
    ("1.250", 1250.0, 1250.0, 1.25, 1250),
    ("12.500", 12500.0, 12500.0, 12.5, 12500),
    ("1.250.000", 1250000.0, 1250000.0, None, 1250000),
    ("87.125", 87125.0, 87125.0, 87.125, 87125),
    ("120", 120.0, 120.0, 120.0, 120),
    ("120,00", 120.0, 120.0, 120.0, 120),
    ("120.00", 120.0, 120.0, 120.0, 120),
    ("1.920,00", 1920.0, 1920.0, 1920.0, 1920),
    ("1,920.00", 1920.0, 1920.0, 1920.0, 1920),
    ("1,250", None, 1.25, 1.25, 1250),              # in Portuguese the comma is the decimal point; the ledger asks
    ("1,250,000", None, None, None, 1250000),
    ("0.500", None, 0.5, 0.5, 500),                 # a rate that opens with a zero has no thousands
    ("050.000", None, 50.0, 50.0, 50000),
    ("1250,000", 1250.0, 1250.0, 1250.0, 1250000),
    ("1250.000", 1250.0, 1250.0, 1250.0, 1250000),
    ("1.2.3", None, None, None, 123),
    ("1,2.3,4", None, None, None, None),
]


def _ledger(written: str) -> "float | None":
    try:
        return parse_amount(written)
    except BookkeeperError:
        return None


@pytest.mark.parametrize("written,ledger,rate,quantity,declared", _READERS)
def test_what_each_reader_answers_for_the_same_text(written, ledger, rate, quantity, declared):
    assert (_ledger(written), parse_money(written), parse_quantity(written)) == (ledger, rate, quantity)
    assert (_ledger(f"R$ {written}"), parse_money(f"R$ {written}")) == (ledger, rate)
    assert declared_values._amount(written) == declared


# ── a rate and a band of the pay rules are money; hours and percentages are not ──────────

@pytest.mark.parametrize("written,value", [
    ("R$ 1.250", 1250.0), ("1.250", 1250.0), ("12.500", 12500.0), ("1.250.000", 1250000.0),
    ("R$1.250,00", 1250.0), ("1.250,5", 1250.5), ("120,00", 120.0), ("120.00", 120.0), ("r$ 1.250", 1250.0),
])
def test_a_rate_and_a_band_pay_the_amount_that_was_written(written, value):
    """«R$ 1.250» was one real and twenty-five cents: a rate wrong by a factor of a thousand."""
    config = CoordinatorConfig(f"PAY_RATE_PER_HOUR: {written}\nIBOPE_BONUS: 80-89 = {written}; 90+ = 40\n")
    assert config.pay_rate_per_hour == value
    assert [t.per_hour for t in config.ibope_bonus] == [value, 40.0]
    assert config.ibope_bonus_unreadable == ()


def test_hours_and_percentages_keep_a_dot_as_the_decimal_point():
    config = CoordinatorConfig("HOURS_PER_CLASS: 4.125\nIBOPE_MIN_RESPONSE_PCT: 87.125\n")
    assert (config.hours_per_class, config.ibope_min_response_pct) == (4.125, 87.125)
    (band, top), unread = parse_bonus_tiers("87.125-92.375 = 1.250; 95.125+ = 2.500")
    assert (band.low, band.high, band.per_hour) == (87.125, 92.375, 1250.0)
    assert (top.low, top.high, top.per_hour, unread) == (95.125, None, 2500.0, ())


@pytest.mark.parametrize("raw,money,quantity", [
    ("-1.250", -1250.0, -1.25), ("R$ -45,00", -45.0, -45.0), ("-0.500", -0.5, -0.5),
    ("", None, None), ("  ", None, None), (None, None, None), ("R$", None, None),
    ("inf", None, None), ("-inf", None, None), ("nan", None, None), ("1e3", None, None),
    ("1.250 / hora", None, None), ("R$ 1.250 e 50", None, None),
])
def test_the_sign_is_kept_and_what_is_no_number_is_refused(raw, money, quantity):
    assert (parse_money(raw), parse_quantity(raw)) == (money, quantity)


def test_a_value_that_is_no_text_has_no_thousands():
    """A float prints with a dot, and that dot is its decimal point."""
    assert parse_money(87.125) == parse_quantity(87.125) == 87.125
    assert parse_money(Decimal("1.250")) == 1.25


# ── the writer ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value,written", [
    (1250.0, "R$ 1.250,00"), (Decimal("1234567.891"), "R$ 1.234.567,89"), (-45, "R$ -45,00"),
    (0.005, "R$ 0,01"), (float("inf"), "R$ inf"), (float("-inf"), "R$ -inf"), (float("nan"), "R$ nan"),
])
def test_an_amount_is_written_as_a_person_reads_it(value, written):
    assert money_brl(value) == written


@pytest.mark.parametrize("value", [0.01, 0.5, 45.0, 999.99, 1000.0, 1250.0, 12500.9, 1234567.89])
def test_what_is_written_reads_back_as_the_same_amount(value):
    written = money_brl(value)
    assert parse_amount(written) == parse_money(written) == value
    assert declared_values.declared_values(written) == (written,)
