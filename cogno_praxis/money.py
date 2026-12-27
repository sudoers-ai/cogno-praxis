"""Numbers as people write them: one reader of the separators, and one writer of money.

«1.250» is one thousand two hundred and fifty to one reader and one and a quarter to another, and a rate
or an expense read a thousand times too small looks like any other number. :func:`value_of` is the one
place where the dots and the commas of a number are read. Its callers decide the rest: what may stand
around the number, what a second number means, and what happens when there is none.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal, Optional, Union

__all__ = ["money_brl", "value_of"]

#: One separator only, before groups of exactly three digits: «1.250», «12.500», «1,250,000».
_IN_THREES = re.compile(r"-?\d{1,3}([.,])\d{3}(?:\1\d{3})*")
#: What is left when the separators are read.
_PLAIN = re.compile(r"-?\d+(?:\.\d+)?")


def value_of(number: str, *, lone_comma: 'Literal["decimal", "thousands"]') -> Optional[Decimal]:
    """The value of ONE amount as it is written, digits with dots and commas (and the sign, if it opens
    the text). ``None`` when they do not make one number: «1.2.3», «12,3,4», «».

    - Both separators: the last one is the decimal point. «1.500,50» is «1,500.50».
    - Only dots, in groups of three: thousands. «1.250» is 1250, because money has two decimals and a dot
      before three digits cannot be a decimal point. For a number that is no money («87.125%») it can:
      :func:`cogno_praxis.coordinator.pay.parse_quantity` reads those.
    - Only commas, in groups of three: what ``lone_comma`` says. The same arithmetic would make «1,250» a
      thousand, but the comma is the decimal point of whoever writes Portuguese, and three decimals are
      typed. ``"decimal"`` is for the person who types an amount, ``"thousands"`` for a text that may be
      in either grammar.
    - One separator anywhere else is the decimal point: «120.5», «12,5»."""
    if _IN_THREES.fullmatch(number) and ("," not in number or lone_comma == "thousands"):
        text = re.sub(r"[.,]", "", number)
    else:
        point, other = (",", ".") if number.rfind(",") > number.rfind(".") else (".", ",")
        text = number.replace(other, "").replace(point, ".")
    return Decimal(text) if _PLAIN.fullmatch(text) else None


#: en-US grouping onto pt-BR grouping in ONE pass: ``str.translate`` maps each character of the ORIGINAL
#: string, so the two separators swap instead of chasing each other.
_TO_PT_BR = str.maketrans({",": ".", ".": ","})


def money_brl(value: Union[float, Decimal]) -> str:
    """``1250.0`` → ``"R$ 1.250,00"``: a dot between the thousands, a comma before the cents.

    A person reads the figure as it is written here. The voice is told to keep the figures of a tool as
    they are, and one that changed on the way to the reply is flagged, so nothing downstream can put it in
    the grammar the contact writes in. The sign is after the symbol: ``R$ -1.250,00``."""
    return f"R$ {value:,.2f}".translate(_TO_PT_BR)
