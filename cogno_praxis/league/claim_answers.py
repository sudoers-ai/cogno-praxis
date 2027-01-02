"""The answer of whoever runs a league to a claim that waits: «aceito 7315», «devolvo 7315 2».

Somebody of the team answers a claim by its number, in a chat. What counts is the WHOLE message and a closed
grammar, because a claim that is confirmed gives a badge, and no model takes part. An answer that is not clear
decides nothing::

    from cogno_praxis.league import claim_answers

    words = claim_answers.AnswerWords(confirm="aceito", refuse="devolvo", listing="fila")
    claim_answers.read_answer("Devolvo o pedido 7315, motivo 2", words=words)
    # Answer(action="refuse", reason=2), and its number is 7315
    claim_answers.read_answer("aceito 7315 e 2064", words=words)          # Answer(action="list"): two claims
    claim_answers.numbers_said("pode aceitar o 7315, ok?", words=words)   # frozenset({7315})

* :class:`AnswerWords` are the words of ONE community: the two that decide and the one that asks for the list.
* :func:`read_answer` reads the command. One number a message.
* :func:`numbers_said` reads the numbers of a message that is no command and sounds like an answer all the
  same, so that whoever wrote it is shown how to answer, and never told that it is done.

A claim has a number of four digits, and a reason any other. The words around them are Portuguese. Nothing is
logged, and no ``repr`` has the number of a claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from cogno_praxis.league._words import folded
from cogno_praxis.league.networks import flat

__all__ = ["AnswerWords", "LIST", "CONFIRM", "REFUSE", "Answer", "read_answer", "numbers_said"]

LIST, CONFIRM, REFUSE = "list", "confirm", "refuse"

#: How many digits the number of a claim has.
_DIGITS = 4
#: What may stand in a command beside its word and its numbers.
_BESIDE = frozenset({"o", "os", "e", "numero", "numeros", "pedido", "pedidos", "motivo"})
#: How somebody answers a claim in words that are not the command.
_NEAR = re.compile(r"(?:confirm|recus|aprov|liber|rejeit|neg)[a-z]+|ok|sim|nao")


@dataclass(frozen=True, kw_only=True)
class AnswerWords:
    """The words of ONE community, as it tells its team to write them: one word each, in small letters and
    with no accent, and no two the same. A word of the wrong form is a ``ValueError``."""

    #: The word that gives the badge, and the one that does not.
    confirm: str
    refuse: str
    #: The word that, as the whole message, asks for the claims that wait.
    listing: str

    def __post_init__(self) -> None:
        for name in ("confirm", "refuse", "listing"):
            folded(name, (getattr(self, name),), one=True)
        given = {self.confirm, self.refuse, self.listing}
        if len(given) != 3 or given & _BESIDE or not all(word.isalpha() for word in given):
            raise ValueError("the words of a command are three, letters alone, and none of those beside them")


@dataclass(frozen=True)
class Answer:
    """What was asked for: :data:`LIST`, :data:`CONFIRM` or :data:`REFUSE`."""

    action: str
    number: int = field(default=0, repr=False)
    #: The number of the reason, with a :data:`REFUSE`. ``None``: it gives none, or more than one.
    reason: "Optional[int]" = None


def _whole(digits: str) -> "Optional[int]":
    try:
        return int(digits)
    except ValueError:                                         # thousands of them, more than Python reads
        return None


def read_answer(text: object, *, words: AnswerWords) -> "Optional[Answer]":
    """What the WHOLE message asks for, or ``None``. The word that confirms with no number is never an answer:
    it may be the «yes» to something else.

    One number a message. Two claims, two answers, or a confirmation with anything after its number decide
    nothing and are answered with the list: left to a model, they could read as done."""
    plain = flat(text)
    if plain == words.listing:
        return Answer(LIST)
    said, decides = plain.split(), (words.confirm, words.refuse)
    if not said or said[0] not in decides or not all(
            word.isdigit() or word in _BESIDE or word in decides for word in said):
        return None
    numbers = [word for word in said if word.isdigit()]
    if not numbers or len(numbers[0]) != _DIGITS:
        return None
    claim, rest = numbers[0], numbers[1:]
    confirms = words.confirm in said
    if confirms and (rest or words.refuse in said) or any(len(number) == _DIGITS for number in rest):
        return Answer(LIST)
    if confirms:
        return Answer(CONFIRM, int(claim))
    return Answer(REFUSE, int(claim), _whole(rest[0]) if len(rest) == 1 else None)


def numbers_said(text: object, *, words: AnswerWords) -> "frozenset[int]":
    """The numbers of four digits in a message that is no :func:`read_answer` and reads as an answer all the
    same: «aprovado 7315», «ok, 7315», «7315». None for any other.

    Nothing is decided by it. When one of them is a claim that waits, answer with the list, which says how to
    answer: a model would say «confirmed», and it would not be."""
    said = flat(text).split()
    numbers = [word for word in said if word.isdigit() and len(word) == _DIGITS]
    near = said == numbers[:1] or any(
        word in (words.confirm, words.refuse) or _NEAR.fullmatch(word) for word in said)
    return frozenset(map(int, numbers)) if near else frozenset()
