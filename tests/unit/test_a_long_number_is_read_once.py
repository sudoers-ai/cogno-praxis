"""The grammar of the declared values reads a long text once, and reads the values it read before.

A currency word, a percent sign and a unit are looked for after the whole number. Asked from each digit
of a long run of digits and separators, every one of them reads to the end of the run again, and the
time grows with its square. ``_matches`` asks from the first digit, takes the run when there is no
answer, and looks for the bare amounts inside it.

The answer key is the grammar itself, searched from every position: ``_VALUE_RE`` without ``rest``,
the one alternative that is no reading.
"""

from __future__ import annotations

import itertools
import random
import re
import time
from decimal import Decimal

import pytest

from cogno_praxis import declared_values as dv

_EVERY_POSITION = re.compile(dv._VALUE_RE.pattern.replace(dv._REST, ""), re.IGNORECASE)


def _read(matches) -> "list[tuple[str, tuple[int, int]]]":
    return [(m.lastgroup, m.span()) for m in matches]


# ── the same values ─────────────────────────────────────────────────────────────────────

def test_the_answer_key_is_the_grammar_without_the_alternative_that_reads_nothing():
    assert dv._VALUE_RE.pattern.count(dv._REST) == 1
    assert set(dv._VALUE_RE.groupindex) - set(_EVERY_POSITION.groupindex) == {"rest"}


@pytest.mark.parametrize("tokens, size, kinds", [
    (("1", "23", "456", ".", ",", "%", "-", " "), 5, {"pct", "bare"}),
    (("1", "111", ".", ",", ",00", ".00"), 6, {"bare"}),
    (("1", "23", ".", "/", "-", "2026", "h", "_"), 5, {"bare", "date", "unit"}),
], ids=["numbers", "groups", "dates"])
def test_every_short_text_has_the_values_of_the_grammar(tokens, size, kinds):
    seen = set()
    for length in range(size + 1):
        for text in map("".join, itertools.product(tokens, repeat=length)):
            got = _read(dv._matches(text))
            assert got == _read(_EVERY_POSITION.finditer(text)), repr(text)
            seen.update(kind for kind, _ in got)
    assert seen == kinds


def test_generated_texts_have_the_values_of_the_grammar():
    rng = random.Random(7)
    tokens = ["1", "12", "123", "1234", ".", ",", ".", ",", "..", " ", "-", "−", "/", "%", "R$", "€ ", "US$\n",
              " reais", " dias", "h", "min", "_", "days", "d_", "=", ": ", '"', "*", "x", "é", "٣", ",00", ".000",
              "05/10", "2026-10-05", "days=", "-1,00"]
    seen = set()
    for _ in range(6_000):
        text = "".join(rng.choice(tokens) for _ in range(rng.randrange(4, 60)))
        got = _read(dv._matches(text))
        assert got == _read(_EVERY_POSITION.finditer(text)), repr(text)
        seen.update(kind for kind, _ in got)
    assert seen == {"money", "money_word", "pct", "date", "keyed", "unit", "bare"}


@pytest.mark.parametrize("text, keys", [
    ("0." * 40 + "5%", [("pct", Decimal("5"))]),                      # 82 characters, one number
    ("R$ " + "0." * 40 + "5", [("money", Decimal("5.00"))]),
    ("0" * 20_000 + "7 dias", [("unit", Decimal("7"), "d")]),
    ("000." * 12 + "120,00", [("money", Decimal("120.00"))]),         # a bare amount of 13 groups
    ("1." * 10_000 + "120,00 x", [("money", Decimal("1120.00"))]),    # one inside a number that is none
    ("1,00.2,00.3,00", [("money", Decimal(f"{n}.00")) for n in (1, 2, 3)]),
    ("05/10.5%", [("date", 5, 10, None), ("pct", Decimal("5"))]),     # a value that begins inside a run
    ("-1,00.5%", [("money", Decimal("-1.00")), ("pct", Decimal("5"))]),
], ids=["a percentage", "money", "a unit", "groups", "inside", "three", "after a date", "after a sign"])
def test_no_number_is_too_long_and_none_begins_too_late(text, keys):
    assert dv.value_keys(text) == keys


@pytest.mark.parametrize("text", [
    "0." * 40 + "5%", "0" * 20_000 + "7 dias", "000." * 12 + "120,00", "000," * 12 + "120.00",
], ids=["a percentage", "a unit", "groups", "groups by commas"])
def test_a_long_number_is_declared_as_it_is_written(text):
    """Cut in the middle of its zeros, a number keeps its value: only what is quoted shows the cut."""
    assert dv.declared_values(text) == (text,)


def test_a_machine_key_has_two_parts_or_more_and_a_unit_among_them():
    """The pattern of the key against the same rule in words, over every key of up to six pieces."""
    snake = re.compile(dv._SNAKE, re.IGNORECASE)
    seen = 0
    for size in range(1, 7):
        for key in map("".join, itertools.product(("d", "x", "days", "_", "7"), repeat=size)):
            parts = key.split("_")
            is_key = len(parts) > 1 and all(parts) and any(p in dv._KEY_UNIT_WORDS for p in parts)
            assert bool(snake.fullmatch(key)) == is_key, key
            seen += is_key
    assert seen > 1_000


# ── once ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("size", [20, 2_000, 200_000])
def test_a_number_with_nothing_after_it_is_one_reading(size):
    """Counted, not timed: the grammar is asked once for the run, and once for its last digits."""
    run = "1." * (size // 2) + "1 x"
    first = dv._VALUE_RE.search(run)
    assert (first.lastgroup, first.span()) == ("rest", (0, size))
    assert dv._VALUE_RE.search(run, first.end()) is None
    assert [m.span() for m in dv._BARE_RE.finditer("111." * size)] == [(0, 4 * size - 5)]


@pytest.mark.parametrize("unit", [
    "1.", "1,", "1..", "111.", "111,", "1.111.", "1,00.", "12345.",               # digits and separators
    "d_", "x_d_", '"d_',                                                          # the parts of a key
])
def test_a_long_text_costs_what_its_pieces_cost(unit):
    """The same characters, in one text and in 32: about the same work. A search that begins again at
    each digit does up to 32 times as much on the long one, and the line is at 8. Two amounts of CPU
    time are compared, the least of several, and no clock."""
    def cpu(texts: "list[str]") -> float:
        start = time.process_time()
        for text in texts:
            dv.value_keys(text)
        return time.process_time() - start

    pieces = min(cpu([(unit * 250)[:250] + " x"] * 32) for _ in range(5))
    assert any(cpu([(unit * 8_000)[:8_000] + " x"]) < 8 * pieces for _ in range(3))
