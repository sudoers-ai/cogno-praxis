"""``league.story_question``: which message asks for the question about a story, which question a letter answers, and
when there is another.

Every community, title, day and question is made up.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import itertools
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from cogno_praxis.league import story_question as S
from cogno_praxis.league.proof_words import ProofWords
from cogno_praxis.league.story_question import Asks, OpenQuestion, StoryWords
from tests.unit._regex_steps import growth, patterns_of

PHOTO = "[photo from the contact]"
GUILD = ProofWords(
    picture=PHOTO, media=(), own_words=("orion",), community=("guilda",), wide=(), story=("cronica",),
    titles=("farol vazio", "mapa de sal", "cronica da baia"), chapter_numbers=("1", "2", "um", "dois"),
    chapter_count=("3", "tres"), chapter_of=("guilda",))
CLUB = ProofWords(
    picture=PHOTO, media=(), own_words=("atlas",), community=("clube",), wide=(), story=("cantiga do norte",),
    titles=("varanda de vidro", "varanda", "a cantiga toda"), chapter_numbers=("1", "2", "3", "4"), chapter_count=("5",),
    chapter_of=("clube",))
DATA = dict(proof=GUILD, whole=("cronica da baia",), beside=("faroleiro", "lanterna"))
WORDS = StoryWords(**DATA)
#: Of the whole story is also a title that begins as the one of a chapter does.
OTHERS = StoryWords(proof=CLUB, whole=("a cantiga toda", "varanda de vidro"), beside=("vidraceiro",))


def asks(text: object, words: StoryWords = WORDS, **how) -> "Asks | None":
    return S.asks_for(text, words=words, **how)


# ── what is of the engine, and what is of a community ────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    """Nothing it imports opens a file, a connection or a log, and the time of now is always given."""
    source = Path(S.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | froms == {
        "__future__", "enum", "re", "collections.abc", "dataclasses", "datetime", "typing",
        "cogno_praxis.league._words", "cogno_praxis.league.networks", "cogno_praxis.league.proof_words"}
    assert ".now(" not in source and "utcnow" not in source and ".today(" not in source


def test_everything_of_a_community_is_given_and_nothing_of_it_has_a_default():
    fields = {f.name: f for f in dataclasses.fields(StoryWords) if f.init}
    assert set(fields) == set(DATA) and all(f.kw_only for f in fields.values())
    assert all(f.default is f.default_factory is dataclasses.MISSING for f in fields.values())
    for function, needed in ((S.asks_for, "words"), (S.open_question, "lasts"), (S.insists, "within")):
        given = inspect.signature(function).parameters[needed]
        assert (given.kind, given.default) == (given.KEYWORD_ONLY, given.empty), function


@pytest.mark.parametrize("field, wrongs, said", [
    ("proof", (None, DATA, "words", OTHERS), "proof: the words of the community, as a ProofWords"),
    ("whole", (("Cronica da baia",), ("",), ("cr\u00f4nica da baia",), "cronica da baia", None, (7,)),
     "whole: each is in small letters and with no accent"),
    ("whole", (("cronica",), ("o mapa",), ("cronica da baia", "varanda")),
     "whole: each is one of the titles of the story"),
    ("beside", (("Faroleiro",), ("faroleiro da baia",), ("",), "faroleiro", None),
     "beside: each is one word, in small letters and with no accent")], ids=["proof", "whole", "title", "beside"])
def test_what_has_the_wrong_form_is_refused_and_not_repeated(field, wrongs, said):
    for wrong in wrongs:
        with pytest.raises(ValueError) as refused:
            StoryWords(**{**DATA, field: wrong})
        assert str(refused.value) == said, "and never which one"


def test_the_same_engine_reads_each_community_by_its_own_story():
    for text, mine, theirs in (
            ("pergunta da cronica", Asks.STORY, None), ("pergunta da cantiga do norte", None, Asks.STORY),
            ("pergunta sobre cronica da baia", Asks.STORY, None), ("pergunta sobre a cantiga toda", None, Asks.STORY),
            ("pergunta sobre mapa de sal", Asks.CHAPTER, None), ("pergunta da varanda", None, Asks.CHAPTER),
            ("pergunta da varanda de vidro", None, Asks.STORY), ("pergunta dos 3 capitulos", Asks.STORY, Asks.CHAPTER),
            ("pergunta dos 5 capitulos", None, Asks.STORY), ("pergunta do capitulo 4", Asks.CHAPTER, Asks.CHAPTER)):
        assert (asks(text), asks(text, OTHERS)) == (mine, theirs), text
    for text, mine, theirs in (("orion, pergunta do capitulo 2", True, False),
                               ("atlas, pergunta do capitulo 2", False, True),
                               ("pergunta do capitulo 2 pelo faroleiro", False, False),
                               ("faroleiro: pergunta do capitulo 2", True, False),
                               ("vidraceiro: pergunta do capitulo 2", False, True)):
        assert [asks(text, words, alone=True) is not None for words in (WORDS, OTHERS)] == [mine, theirs], text
    bare = StoryWords(proof=dataclasses.replace(GUILD, story=(), titles=()), whole=(), beside=())
    assert asks("pergunta da cronica", bare) is None and asks("pergunta do capitulo 1", bare) is Asks.CHAPTER
    assert asks("pergunta dos 3 capitulos", bare) is Asks.STORY


# ── what a message asks for ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("quero a pergunta da cr\u00f4nica", Asks.STORY), ("li a cronica", Asks.STORY),
    ("terminei a cronica da baia", Asks.STORY), ("perguntas sobre os tr\u00eas cap\u00edtulos", Asks.STORY),
    ("acabei os cap\u00edtulos 1 e 2 da cronica", Asks.CHAPTER), ("pergunta do cap\u00edtulo 1", Asks.CHAPTER),
    ("pergunta do cap dois", Asks.CHAPTER), ("pergunta do cap\u00edtulo 3", Asks.CHAPTER),
    ("li o farol vazio", Asks.CHAPTER), ("pergunta do mapa de sal", Asks.CHAPTER),
    ("pergunta sobre os cap\u00edtulos", Asks.CHAPTER),
    # What the question is asked ABOUT decides, and not what else was read.
    ("terminei o cap\u00edtulo 2, manda a pergunta da cronica", Asks.STORY),
    ("li a cronica, quero a pergunta do cap\u00edtulo 1", Asks.CHAPTER),
    ("li o farol vazio, a pergunta da cronica da baia?", Asks.STORY),
    ("li o farol vazio e a cronica da baia", Asks.CHAPTER)])
def test_what_a_message_asks_for(text, expected):
    assert asks(text) is asks(f"Orion, {text}") is asks(f"@orion {text}") is expected


@pytest.mark.parametrize("text", [
    "", "pergunta", "tenho uma pergunta", "gostei da cronica", "me inscrevi no canal", "minha insignia do github",
    "pergunta do capitulo 1 do livro", "https://example.com/a pergunta da cronica", None, 7,
    b"pergunta da cronica"], ids=repr)
def test_what_asks_for_no_question(text):
    assert asks(text) is None and asks(text, alone=True) is None


def test_the_request_of_a_picture_is_in_its_caption():
    assert asks(f"pergunta da cronica\n{PHOTO} capitulo 1", picture=True) is Asks.STORY
    assert asks(f"oi\n{PHOTO} pergunta da cronica", picture=True) is None
    assert asks(f"li a cronica\n{PHOTO} o farol vazio", picture=True) is Asks.STORY


ALONE = [
    "pergunta da cronica", "Quero a pergunta da cr\u00f4nica, por favor!", "me manda a pergunta da cronica",
    "oi orion, pode enviar a pergunta da cronica?", "li os 3 cap\u00edtulos, manda a pergunta da cronica",
    "li todos os textos, quero a pergunta da cronica", "terminei os dez textos: pergunta da cronica",
    "li os 7 cap\u00edtulos, pergunta da cronica agora", "quero a ins\u00edgnia faroleiro: pergunta da cronica",
    "gostaria de receber a pergunta da cronica"]
TALK = [
    "li a cronica", "algu\u00e9m respondeu a pergunta da cronica?", "a pergunta da cronica \u00e9 dif\u00edcil",
    "pergunta da cronica \u00e0s dez", "a pergunta da cronica \u00e9 7", "quem tem a pergunta da cronica",
    "quero a ins\u00edgnia vidraceiro: pergunta da cronica", "@bia pergunta da cronica",
    "manda a pergunta da cronica pra Bia", "li os onze textos, pergunta da cronica"]


def test_in_a_room_only_a_message_that_is_the_request_counts():
    assert {text: asks(text, alone=True) for text in ALONE} == dict.fromkeys(ALONE, Asks.STORY)
    assert {text: asks(text, alone=True) for text in TALK} == dict.fromkeys(TALK)
    assert all(asks(text) is not None for text in (*ALONE, *TALK)), "to the assistant, each of them asks"
    assert asks("pergunta do cap\u00edtulo 2", alone=True) is Asks.CHAPTER
    for size, there in ((80, True), (81, False)):
        assert (asks("pergunta da cronica".ljust(size, "!"), alone=True) is not None) is there
        assert (asks("  pergunta da cronica".ljust(size, "!") + "!!  ", alone=True) is not None) is there


# ── what is kept of a member ─────────────────────────────────────────────────────────────────────

HERE = timezone(timedelta(hours=-3))
AT = datetime(2031, 3, 2, 20, 0, tzinfo=HERE)
DAY, MOMENT, SECOND = timedelta(hours=24), timedelta(minutes=10), timedelta(seconds=1)


def leaf(**more) -> dict:
    return {"question": "q-7", "asked_at": AT.isoformat(), **more}


@pytest.mark.parametrize("lasts", [DAY, timedelta(hours=2)], ids=["a_day", "two_hours"])
def test_a_question_is_open_from_when_it_is_asked_and_for_as_long_as_it_lasts(lasts):
    for after, there in ((-SECOND, False), (timedelta(0), True), (SECOND, True), (lasts, True),
                         (lasts + SECOND, False)):
        got = S.open_question(leaf(), AT + after, lasts=lasts)
        assert got == (OpenQuestion("q-7", AT) if there else None), after


def test_a_question_that_was_answered_is_open_only_to_what_arrived_before():
    closed = leaf(closed_at=(AT + MOMENT).isoformat())
    for after, there in ((SECOND, True), (MOMENT, True), (MOMENT + SECOND, False)):
        got = S.open_question(closed, AT + after, lasts=DAY)
        assert got == (OpenQuestion("q-7", AT, answered=True) if there else None), after
    for unreadable in ("", "yesterday", 7, "2031-13-02"):
        assert S.open_question(leaf(closed_at=unreadable), AT + SECOND, lasts=DAY) is None, unreadable


def test_one_more_letter_right_after_a_wrong_one_insists():
    wrong = leaf(closed_at=AT.isoformat(), next_day="2031-03-03")
    for within in (MOMENT, timedelta(minutes=2)):
        for after, there in ((-SECOND, False), (timedelta(0), True), (within, True), (within + SECOND, False)):
            assert S.insists(wrong, AT + after, within=within) is there, after
    for kept in (leaf(closed_at=AT.isoformat()), leaf(closed_at=AT.isoformat(), next_day=None),
                 leaf(next_day="2031-03-03"), leaf(closed_at="soon", next_day="2031-03-03")):
        assert not S.insists(kept, AT, within=MOMENT), kept


def test_there_is_another_on_the_day_that_was_kept():
    for day, there in (("2031-03-03", True), ("2031-03-02", False), ("2031-03-01", False),
                       ("2031-03-03T00:30:00+00:00", False), ("2031-03-03T03:30:00+00:00", True),
                       (None, False), ("", False), ("soon", False), (7, False)):
        assert S.waits(leaf(next_day=day), AT) is there, day
    assert not S.waits(leaf(), AT)


def test_a_time_is_read_on_the_clock_it_is_compared_with():
    far = AT.astimezone(timezone(timedelta(hours=9)))
    assert S.open_question(leaf(asked_at=far.isoformat()), AT, lasts=DAY).asked_at.utcoffset() == timedelta(hours=-3)
    for when in (AT, far, AT.astimezone(timezone.utc)):
        got = S.open_question(leaf(), when, lasts=DAY)
        assert got.asked_at == AT and got.asked_at.tzinfo is when.tzinfo
    # A time with no zone, on either side, is on the clock of the other.
    bare = AT.replace(tzinfo=None)
    assert S.open_question(leaf(asked_at=bare.isoformat()), AT, lasts=DAY).asked_at == AT
    assert S.open_question(leaf(), bare, lasts=DAY).asked_at == bare


@pytest.mark.parametrize("kept", [
    None, [], "q-7", 7, {}, {"question": None, "asked_at": AT.isoformat()}, {"question": 7, "asked_at": AT.isoformat()},
    {"question": "q-7"}, leaf(asked_at=None), leaf(asked_at="soon"), leaf(asked_at=7)], ids=repr)
def test_what_cannot_be_read_is_a_question_nobody_is_asked(kept):
    assert S.open_question(kept, AT, lasts=DAY) is None
    assert not S.insists(kept, AT, within=MOMENT) and not S.waits(kept, AT)


def test_a_day_outside_the_calendar_is_one_that_cannot_be_read():
    """The first and the last day there are, kept in a zone that puts them a few hours before or after."""
    for edge in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00"):
        for when in (AT, AT.astimezone(timezone.utc)):
            assert S.open_question(leaf(asked_at=edge), when, lasts=DAY) is None
            assert S.open_question(leaf(closed_at=edge), when, lasts=DAY) is None
            assert not S.insists(leaf(closed_at=edge, next_day="2031-03-03"), when, within=MOMENT)
            assert not S.waits(leaf(next_day=edge), when)


@pytest.mark.parametrize("wrong", [timedelta(0), -SECOND, 24, 24.0, "24", None, True], ids=repr)
def test_how_long_is_a_time_longer_than_nothing(wrong):
    for kept in (leaf(), leaf(closed_at=AT.isoformat(), next_day="2031-03-03"), None):
        with pytest.raises(ValueError, match="^lasts is a time longer than nothing$"):
            S.open_question(kept, AT, lasts=wrong)
        with pytest.raises(ValueError, match="^within is a time longer than nothing$"):
            S.insists(kept, AT, within=wrong)


def test_what_was_kept_is_not_changed():
    kept = leaf(closed_at=AT.isoformat(), next_day="2031-03-03")
    before = dict(kept)
    for after in (timedelta(0), DAY):
        S.open_question(kept, AT + after, lasts=DAY)
        S.insists(kept, AT + after, within=MOMENT)
        S.waits(kept, AT + after)
    assert kept == before


# ── the work ─────────────────────────────────────────────────────────────────────────────────────

PATTERNS = {**patterns_of(S), **{f"{who} {name}": shape for who, words in (("guild", WORDS), ("club", OTHERS))
                                 for name, shape in words._shapes._asdict().items() if name != "asking"}}


@pytest.mark.parametrize("name", PATTERNS)
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds."""
    times, made_of = growth(PATTERNS[name], also=[("", unit, tail) for unit, tail in itertools.product(
        ("cinco ", "capitulo ", "capitulo 1 ", "3 capitulos ", "varanda de ", "cantiga do "), ("", "x"))])
    assert times < 2.5, made_of
