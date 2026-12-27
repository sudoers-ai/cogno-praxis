"""One money grammar in this repo, and one function that writes it.

``bookkeeper`` #116 established the rule and paid for it: of the 19 money tokens contacts typed
at that vertical, 18 carried a comma decimal; of the 160 the tools answered with, 159 carried a
dot. The two halves of one conversation in two grammars, with nothing downstream reconciling
them — the voice prompt forbids the voicer from trying, and the preserved-term backstop flags it
if it does.

The writer is :func:`cogno_praxis.money.money_brl`. The ledger, the pay block and the shared
renderer each had a copy of it, and each keeps the name it is called by: the names are pinned here
as ONE object, so a copy cannot come back.

The values are the ones #116 was written for: the thousands separator is where the en-US reading
turns ``R$ 1.250`` into one and twenty-five.
"""

from __future__ import annotations

import pytest

from cogno_praxis import render
from cogno_praxis.bookkeeper.server import _brl
from cogno_praxis.coordinator import fmt_money
from cogno_praxis.money import money_brl

_TABLE = [
    (0.0, "R$ 0,00"),
    (0.5, "R$ 0,50"),
    (45.0, "R$ 45,00"),
    (1250.0, "R$ 1.250,00"),
    (12500.9, "R$ 12.500,90"),
    (1234567.89, "R$ 1.234.567,89"),
    # The sign lands INSIDE, after the symbol. Recorded as it is rather than as it ought to
    # be: whether "R$ -1.250,00" or "-R$ 1.250,00" is right for a ledger is the bookkeeper's
    # question, and a shared renderer that quietly answered it differently would be the second
    # grammar this file exists to prevent.
    (-1250.0, "R$ -1.250,00"),
]


@pytest.mark.parametrize("value,expected", _TABLE)
def test_the_writer_writes_pt_br_money(value, expected):
    assert money_brl(value) == expected


def test_the_ledger_the_pay_block_and_the_renderer_have_the_one_writer():
    assert _brl is money_brl and fmt_money is money_brl and render.money_brl is money_brl
    assert "money_brl" in render.__all__
