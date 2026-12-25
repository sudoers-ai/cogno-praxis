"""``league.phrasebook``: the phrases of a package say a value, and a phrase that is missing or cannot be
filled is found before anything is said. Every phrase is invented."""

from __future__ import annotations

import copy
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from cogno_praxis.league import phrasebook as P
from cogno_praxis.league.phrasebook import Phrasebook, phrase_defects

PHRASES = {
    "words": {
        "level": {"beginner": "L-a", "junior": "L-b", "mid": "L-c", "senior": "L-d"},
        "status": {"hero": "S-h", "student": "S-s"},
        "loan": {"no_loan": "D-0", "on_track": "D-1", "in_debt": "D-2", "paid": "D-3"},
        "outcome": {"delivered": "O-d", "refused": "O-r", "unsure": "O-u"},
        "filler": {"none": "F-n", "no_sponsor": "F-s"},
    },
    "day": "{day}/{month}/{year}", "moment": "{day}.{month} @ {hour}h{minute}",
    "duration": {"minute": "{n}min", "minutes": "{n}mins", "hour": "{n}hr", "hours": "{n}hrs"},
    "together": {"between": "; ", "last": " + "},
    "people": {"all": "[{names}]", "more": "[{names}] ~{n}", "none_shown": "~{n}"},
    "unnamed": "#{tail}",
}
NAMES = {"title": {"0": "T-zero", "6": "{T}-six"}, "registry_title": {"0": "R-zero"}, "badge": {"12": "B"}}
BOOK = Phrasebook(PHRASES, names=NAMES)


def _with(path: str, value) -> dict:
    """:data:`PHRASES` with one leaf changed, or taken out when ``value`` is ``KeyError``."""
    out = copy.deepcopy(PHRASES)
    *way, last = path.split(".")
    here = out
    for step in way:
        here = here[step]
    if value is KeyError:
        del here[last]
    else:
        here[last] = value
    return out


# ── saying a value ───────────────────────────────────────────────────────────────────────────────────

def test_every_word_the_engine_asks_for():
    said = {(group, name): BOOK.word(group, name) for group, names in P.WORD_GROUPS.items() for name in names}
    assert said == {(group, name): word for group, words in PHRASES["words"].items()
                    for name, word in words.items()}


def test_the_names_the_engine_asks_for():
    # A name here that changes leaves every package without a word.
    assert dict(P.WORD_GROUPS) == {
        "level": ("beginner", "junior", "mid", "senior"), "status": ("hero", "student"),
        "loan": ("no_loan", "on_track", "in_debt", "paid"),
        "outcome": ("delivered", "refused", "unsure"), "filler": ("none", "no_sponsor")}
    assert P.NAME_GROUPS == ("title", "registry_title", "badge")


def test_a_title_and_a_badge_are_said_by_their_number():
    assert BOOK.word("title", "0") == "T-zero" and BOOK.word("registry_title", "0") == "R-zero"
    assert BOOK.word("title", "6") == "{T}-six"     # a name is a name, whatever is in it
    assert BOOK.word("badge", "12") == "B"


@pytest.mark.parametrize("group, name", [("title", "7"), ("badge", "1"), ("level", "expert"), ("x", "y"),
                                         ("filler", "")])
def test_a_word_that_is_not_there_is_not_an_empty_one(group, name):
    with pytest.raises(KeyError):
        BOOK.word(group, name)
    with pytest.raises(KeyError):
        Phrasebook(PHRASES).word("title", "0")


def test_a_day_and_a_moment():
    assert BOOK.day(dt.date(2031, 3, 9)) == "09/03/2031"
    assert BOOK.day(dt.date(801, 12, 31)) == "31/12/0801"
    late = dt.datetime(2031, 3, 9, 23, 5, 59, tzinfo=dt.timezone.utc)
    assert BOOK.moment(late) == "09.03 @ 23h05"
    # The hour is the one of the zone it came in.
    assert BOOK.moment(late.astimezone(ZoneInfo("Asia/Tokyo"))) == "10.03 @ 08h05"


@pytest.mark.parametrize("seconds, said", [
    (0, "1min"), (59, "1min"), (60, "1min"), (119, "1min"), (120, "2mins"), (3_599, "59mins"),
    (3_600, "1hr"), (3_660, "1hr + 1min"), (5_400, "1hr + 30mins"), (7_200, "2hrs"), (7_325, "2hrs + 2mins"),
    (360_000, "100hrs"),
])
def test_a_span_of_time(seconds, said):
    assert BOOK.duration(seconds) == said


@pytest.mark.parametrize("seconds", [-1, 1.5, True, None, "60", float("nan")], ids=repr)
def test_a_span_that_is_not_a_number_of_seconds(seconds):
    with pytest.raises(ValueError):
        BOOK.duration(seconds)


@pytest.mark.parametrize("items, said", [
    ([], ""), (["a"], "a"), (["a", "b"], "a + b"), (("a", "b", "c"), "a; b + c"), (["{n}", "{"], "{n} + {")])
def test_a_list_as_it_is_said(items, said):
    assert BOOK.together(items) == said


@pytest.mark.parametrize("shown, rest, said", [
    (["a"], 0, "[a]"), (["a", "b"], 0, "[a; b]"), (["a", "b"], 4, "[a; b] ~4"), ([], 4, "~4"),
    (["{n}"], 1, "[{n}] ~1")])
def test_some_people_and_the_rest(shown, rest, said):
    assert BOOK.people(shown, rest) == said


@pytest.mark.parametrize("tail, said", [("1234", "#1234"), ("5500991234", "#1234"), ("12", "#12")])
def test_somebody_without_a_name_shows_four_characters_and_no_more(tail, said):
    assert BOOK.unnamed(tail) == said


# ── the phrases of a package ─────────────────────────────────────────────────────────────────────────

def test_phrases_that_can_be_used():
    assert phrase_defects(PHRASES) == []


def _paths(data: dict, at: str = "") -> "list[str]":
    return [path for key, value in data.items()
            for path in (_paths(value, f"{at}{key}.") if isinstance(value, dict) else [f"{at}{key}"])]


@pytest.mark.parametrize("path", _paths(PHRASES))
def test_a_phrase_that_is_missing_or_empty_is_found(path):
    assert phrase_defects(_with(path, KeyError)) == [(path, "key_missing")]
    assert phrase_defects(_with(path, "")) == [(path, "text_empty")]
    assert phrase_defects(_with(path, 7)) == [(path, "bad_type")]
    assert phrase_defects(_with(path, "{other}")) == [(path, "unknown_field")]
    assert phrase_defects(_with(path, "{")) == [(path, "loose_brace")]
    # Only what goes between two items may be a space.
    blank = [] if path in ("together.between", "together.last") else [(path, "text_empty")]
    assert phrase_defects(_with(path, " ")) == blank
    for broken in (KeyError, "", 7, "{other}", "{"):
        with pytest.raises(ValueError):
            Phrasebook(_with(path, broken))


@pytest.mark.parametrize("path, value, defects", [
    ("extra", "@@VALUE@@", [("extra", "key_unknown")]),
    ("words.level.expert", "@@VALUE@@", [("words.level.expert", "key_unknown")]),
    ("words.badge", {"1": "x"}, [("words.badge.1", "key_unknown")]),
    ("day", {"a": {"b": {"c": "@@VALUE@@"}}}, [("day.a.b", "key_unknown"), ("day", "key_missing")]),
    ("day", {}, [("day", "bad_type")]), ("day", ["{day}"], [("day", "bad_type")]),
    ("people.all", "{n}", [("people.all", "unknown_field")]),
    ("day", "{day!r}", [("day", "unknown_field")]),
], ids=str)
def test_a_phrase_nobody_asks_for_or_of_another_kind(path, value, defects):
    found = phrase_defects(_with(path, value))
    assert found == defects and "@@VALUE@@" not in str(found)


def test_a_group_that_is_one_word():
    found = phrase_defects({**PHRASES, "people": "x", "together.last": "y"})
    assert ("people", "key_unknown") in found and ("people.all", "key_missing") in found
    assert ("together?last", "key_unknown") in found


def test_phrases_deep_enough_to_break_the_reader_are_only_unknown():
    deep: dict = {}
    for _ in range(5_000):
        deep = {"a": deep}
    assert ("a.a.a", "key_unknown") in phrase_defects({**PHRASES, "a": deep})


def test_a_second_language_leaves_the_rest_to_the_first():
    other = Phrasebook({"unnamed": "?{tail}", "words": {"level": {"mid": "M"}}}, names=NAMES, base=BOOK)
    assert other.unnamed("12") == "?12"
    assert (other.word("level", "mid"), other.word("level", "senior")) == ("M", "L-d")
    assert BOOK.unnamed("12") == "#12"
    for broken in ({"unnamed": "{x}"}, {"extra": "x"}):
        with pytest.raises(ValueError):
            Phrasebook(broken, base=BOOK)


def test_only_a_title_or_a_badge_is_a_name():
    with pytest.raises(ValueError):
        Phrasebook(PHRASES, names={"level": {"mid": "x"}})
