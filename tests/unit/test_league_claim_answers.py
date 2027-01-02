"""``league.claim_answers``: the answer of whoever runs a league to a claim that waits.

What is expected of a command comes from how it was BUILT. The words are of communities that do not exist, and the
numbers of claims are made up.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import itertools
import re
from pathlib import Path

import pytest

from cogno_praxis.league import claim_answers as C
from cogno_praxis.league.claim_answers import CONFIRM, LIST, REFUSE, Answer, AnswerWords
from tests.unit._regex_steps import growth, patterns_of

DATA = dict(confirm="aceito", refuse="devolvo", listing="fila")
WORDS = AnswerWords(**DATA)
OTHERS = AnswerWords(confirm="valido", refuse="barro", listing="pendencias")


def read(text: object, words: AnswerWords = WORDS) -> "Answer | None":
    return C.read_answer(text, words=words)


def near(text: object, words: AnswerWords = WORDS) -> "set[int]":
    return set(C.numbers_said(text, words=words))


# ── what is of the engine, and what is of a community ────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    tree = ast.parse(Path(C.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | froms == {"__future__", "re", "dataclasses", "typing", "cogno_praxis.league._words",
                             "cogno_praxis.league.networks"}


def test_the_words_of_a_community_are_given_and_none_has_a_default():
    fields = {f.name: f for f in dataclasses.fields(AnswerWords)}
    assert set(fields) == set(DATA) and all(f.kw_only and f.default is dataclasses.MISSING for f in fields.values())
    for function in (C.read_answer, C.numbers_said):
        words = inspect.signature(function).parameters["words"]
        assert (words.kind, words.default) == (words.KEYWORD_ONLY, words.empty)
    with pytest.raises(dataclasses.FrozenInstanceError):
        WORDS.confirm = "outro"


@pytest.mark.parametrize("field", DATA)
def test_a_word_no_command_could_have_is_refused_and_not_repeated(field):
    for wrong in ("", "Aceito", "est\u00e1", "aceito ja", " aceito", "a.b", None, 7, ("aceito",)):
        with pytest.raises(ValueError) as refused:
            AnswerWords(**{**DATA, field: wrong})
        assert str(refused.value) == f"{field}: each is one word, in small letters and with no accent"
    taken = [word for name, word in DATA.items() if name != field]
    for wrong in (*taken, "7315", "aceito2", "o", "os", "e", "numero", "numeros", "pedido", "pedidos", "motivo"):
        with pytest.raises(ValueError) as refused:
            AnswerWords(**{**DATA, field: wrong})
        assert str(refused.value) == "the words of a command are three, letters alone, and none of those beside them"


def test_the_same_engine_obeys_each_community_by_its_own_words():
    for words, other in ((WORDS, OTHERS), (OTHERS, WORDS)):
        assert read(f"{words.confirm} 7315", words) == Answer(CONFIRM, 7315)
        assert read(f"{other.confirm} 7315", words) is None
        assert read(f"{words.refuse} 7315 7", words) == Answer(REFUSE, 7315, 7)
        assert read(f"{other.refuse} 7315 7", words) is None
        assert read(words.listing, words) == Answer(LIST) and read(other.listing, words) is None
        # Its own words sound like an answer wherever they are. The other's do not.
        assert near(f"eu {words.confirm} esse 7315", words) == near(f"eu {words.refuse} esse 7315", words) == {7315}
        assert not near(f"eu {other.confirm} esse 7315", words) and not near(f"eu {other.refuse} esse 7315", words)


# ── the command ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, answer", [
    ("aceito 7315", Answer(CONFIRM, 7315)), ("ACEITO 7315.", Answer(CONFIRM, 7315)),
    ("  Aceito   o pedido: 7315! ", Answer(CONFIRM, 7315)),
    ("aceito o n\u00famero 0042", Answer(CONFIRM, 42)), ("aceito\n7315", Answer(CONFIRM, 7315)),
    ("aceito aceito 7315", Answer(CONFIRM, 7315)),
    ("devolvo 7315", Answer(REFUSE, 7315)), ("devolvo 7315 2", Answer(REFUSE, 7315, 2)),
    ("Devolvo #7315 - motivo 12", Answer(REFUSE, 7315, 12)),
    ("devolvo o pedido 7315, motivo 0", Answer(REFUSE, 7315, 0)),
    ("devolvo 7315 1 e 2", Answer(REFUSE, 7315)),     # two reasons are none
    ("devolvo os pedidos 7315 e", Answer(REFUSE, 7315)), ("devolvo 7315 98765", Answer(REFUSE, 7315, 98765)),
    ("fila", Answer(LIST)), ("Fila!", Answer(LIST)),
    # Two claims, two answers, or a confirmation with anything after its number.
    ("aceito 7315 e 2064", Answer(LIST)), ("devolvo 7315 e 2064", Answer(LIST)), ("aceito 7315 2", Answer(LIST)),
    ("aceito 7315\ndevolvo 2064 1", Answer(LIST)), ("devolvo 7315 aceito", Answer(LIST)),
    ("devolvo aceito 7315", Answer(LIST))])
def test_what_a_whole_message_asks_for(text, answer):
    assert read(text) == answer and near(text) <= {7315, 2064, 42}


@pytest.mark.parametrize("text", [
    "", "aceito", "devolvo", "Aceito!", "aceito o pedido", "devolvo motivo 2", "aceito 731", "aceito 73150",
    "aceito 2 7315", "devolvo 2 7315", "7315", "7315 aceito", "o pedido 7315 aceito", "aceito sim 7315",
    "aceito 7315 obrigado", "devolvo o 7315 da Bia", "fila 7315", "a fila", "aceito7315", "aceito 73 15",
    "aceito \u0667\u0663\u0661\u0665", "nao aceito 7315", None, 7, b"aceito 7315", ["aceito 7315"]], ids=repr)
def test_what_is_no_command_decides_nothing(text):
    assert read(text) is None


def test_every_command_is_read_as_it_was_built():
    beside = ("", "o ", "os pedidos ", "numero ", "motivo ")
    for word, (before, after), first, rest in itertools.product(
            (WORDS.confirm, WORDS.refuse), itertools.product(beside, repeat=2), ("7315", "731", "73150"),
            ((), ("3",), ("3", "9"), ("2064",), ("3", "2064"))):
        text = f"{word} {before}{first} " + " ".join(after + number for number in rest)
        confirms = word == WORDS.confirm
        if len(first) != 4:
            expected = None
        elif "2064" in rest or confirms and rest:
            expected = Answer(LIST)
        else:
            expected = Answer(CONFIRM if confirms else REFUSE, 7315, int(rest[0]) if len(rest) == 1 else None)
        assert read(text) == expected, text


def test_a_number_with_more_digits_than_python_reads_is_no_reason():
    for digits in ("9" * 20, "9" * 5000):
        got = read(f"devolvo 7315 {digits}")
        assert (got.action, got.number) == (REFUSE, 7315) and got.reason in (None, 10 ** 20 - 1)
        assert read(f"aceito {digits}") is None and near(f"ok {digits}") == set()


# ── what sounds like an answer ───────────────────────────────────────────────────────────────────

def test_the_numbers_of_what_sounds_like_an_answer():
    for said in ("confirma", "confirmado", "pode confirmar", "recusa", "recusado", "aprovo", "aprovado", "libera",
                 "liberar", "rejeita", "nego", "ok", "OK,", "sim", "n\u00e3o", "aceito esse", "eu devolvo"):
        assert near(f"{said} 7315") == {7315} and near(f"{said} 7315 e 2064") == {7315, 2064}, said
        assert near(f"{said} 731 e 73150") == near(said) == set(), said
    assert near("7315") == near(" 7315! ") == {7315} and near("0042") == {42}


@pytest.mark.parametrize("text", [
    "a sala 7315 abre quando?", "7315 2064", "o codigo 7315", "nenhum 7315", "okay 7315", "simples 7315",
    "confirm 7315", "neg 7315", "reconfirmo 7315", "ok7315", "sim 73a15", "", None, 7, b"ok 7315"], ids=repr)
def test_a_number_in_any_other_message_is_no_answer(text):
    assert near(text) == set()


def test_no_record_shows_the_number_of_a_claim():
    assert repr(read("devolvo 7315 2")) == "Answer(action='refuse', reason=2)"


# ── the work ─────────────────────────────────────────────────────────────────────────────────────

def test_a_hostile_text_twice_as_long_is_twice_the_work():
    """Each word of a message is looked at by itself, from its first letter to its last."""
    assert set(patterns_of(C)) == {"_NEAR"}
    one_word = re.compile(rf"\A(?:{C._NEAR.pattern})\Z")
    assert growth(one_word, also=[("confirm", "a", "1"), ("", "confirma", "1")])[0] < 2.5
