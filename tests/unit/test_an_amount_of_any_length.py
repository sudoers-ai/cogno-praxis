"""An amount of money is read whole, however long it is.

A person may type any number of digits, and a voice may repeat them. From 27 digits on, ``value_keys``,
``declared_values`` and ``values_declared`` raised ``decimal.InvalidOperation``. The value is the one that
is written: never none at all, which would let the values beside it speak for it, and never another one.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from cogno_praxis.declared_values import declared_values, value_keys, values_declared
from cogno_praxis.scheduler.catalog import _money_decimal

LENGTHS = [1, 25, 26, 27, 28, 29, 40, 5_000]


@pytest.mark.parametrize("digits", LENGTHS)
@pytest.mark.parametrize("shape, sign", [
    ("R$ {n},00", ""), ("R$ {n}", ""), ("US$ {n}.00", ""), ("{n} reais", ""), ("-R$ {n},00", "-"), ("R$ -{n}", "-"),
], ids=["cents", "no cents", "a dot", "the word", "a sign before", "a sign after"])
def test_the_value_is_the_one_that_is_written(digits, shape, sign):
    number = ("4815162342" * 500)[:digits]
    text = shape.format(n=number)
    assert value_keys(text) == [("money", Decimal(f"{sign}{number}.00"))]
    assert declared_values(text) == (text,)


@pytest.mark.parametrize("groups", [8, 9, 10, 400])
def test_so_is_a_bare_amount_with_its_thousands_marked(groups):
    text = "481" + ".516" * groups + ",23"
    assert value_keys(text) == [("money", Decimal("481" + "516" * groups + ".23"))]


@pytest.mark.parametrize("sign", ["", "-"])
def test_two_long_amounts_are_one_value_only_when_every_digit_is(sign):
    """The last digit counts too: a rounded amount would be declared by its neighbour."""
    base = "9" * 39
    here, there = (f"{sign}R$ {base}{last},00" for last in "12")
    assert values_declared(here, [here])
    assert not values_declared(here, [there])


def test_an_amount_nobody_declared_is_not_hidden_by_the_one_beside_it():
    assert values_declared("a aula custa R$ 120,00", ["R$ 120,00"])
    assert not values_declared("a aula custa R$ 120,00 e o total R$ " + "7" * 27 + ",00", ["R$ 120,00"])


def test_a_price_of_the_catalogue_is_read_the_same_way():
    assert _money_decimal("R$ " + "7" * 27) == Decimal("7" * 27 + ".00")


def test_zero_has_no_sign():
    assert str(value_keys("-R$ 0,00")[0][1]) == "0.00"
