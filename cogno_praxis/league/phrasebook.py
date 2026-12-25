"""How the application says a value inside a sentence: a level, a day, a span of time, a list of names.

A text of the league is filled with values that are already words (:mod:`cogno_praxis.league.texts`), and
it is the application that has the words. :class:`Words` is what the engine asks of it, once per language.
:class:`Phrasebook` is that protocol over the phrases of a package, and an application with formatters of
its own passes those instead::

    from cogno_praxis.league.phrasebook import Phrasebook

    phrases = {
        "words": {"level": {"beginner": "Level 1", "junior": "Level 2",
                            "mid": "Level 3", "senior": "Level 4"},
                  "status": {"hero": "hero", "student": "student"},
                  "loan": {"no_loan": "none", "on_track": "open", "in_debt": "late", "paid": "paid"},
                  "outcome": {"delivered": "delivered", "refused": "refused", "unsure": "unsure"},
                  "filler": {"none": "none", "no_sponsor": "none"}},
        "day": "{year}-{month}-{day}", "moment": "{year}-{month}-{day} {hour}:{minute}",
        "duration": {"minute": "{n} minute", "minutes": "{n} minutes",
                     "hour": "{n} hour", "hours": "{n} hours"},
        "together": {"between": ", ", "last": " & "},
        "people": {"all": "{names}", "more": "{names} (+{n})", "none_shown": "(+{n})"},
        "unnamed": "[{tail}]"}
    book = Phrasebook(phrases)
    book.duration(5_400)                       # "1 hour & 30 minutes"
    book.people(["Ana", "Rui"], 3)             # "Ana, Rui (+3)"

A word that is asked for and is not there is a ``KeyError``: a reply with a hole in it does not go out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from types import MappingProxyType
from typing import Any, Protocol

from cogno_praxis.league.keys import LEVELS, StatementState
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.registry import STATUS_HERO, STATUS_STUDENT
from cogno_praxis.league.texts import (
    BAD_TYPE,
    KEY_MISSING,
    KEY_UNKNOWN,
    LOOSE_BRACE,
    TEXT_EMPTY,
    UNKNOWN_FIELD,
    fields_of,
    fill,
)

__all__ = ["Words", "Phrasebook", "WORD_GROUPS", "NAME_GROUPS", "PHRASES", "phrase_defects"]


class Words(Protocol):
    """How the application says a value inside a sentence, in one language."""

    def word(self, group: str, name: str) -> str:
        """The word for ``name`` in a group: one of :data:`WORD_GROUPS`, or of :data:`NAME_GROUPS`, where the
        name is the number of the title or of the badge. ``KeyError`` when there is none."""

    def day(self, day: date) -> str: ...

    def moment(self, when: datetime) -> str:
        """A day and an hour, in the zone ``when`` is in."""

    def duration(self, seconds: int) -> str:
        """A span of time in hours and minutes, rounded down, and never less than a minute."""

    def together(self, items: Sequence[str]) -> str:
        """A list as it is said, with its last item told apart."""

    def people(self, shown: Sequence[str], rest: int) -> str:
        """Some people by name and the rest as a number. ``shown`` may be empty."""

    def unnamed(self, tail: str) -> str:
        """Somebody without a name that can be said, by the last characters of their number."""


#: The groups a package gives words for, with every name the engine asks. ``filler`` is what stands where a
#: value is empty.
WORD_GROUPS: "Mapping[str, tuple[str, ...]]" = MappingProxyType({
    "level": LEVELS,
    "status": (STATUS_HERO, STATUS_STUDENT),
    "loan": tuple(state.name.lower() for state in StatementState),
    "outcome": tuple(outcome.value for outcome in Delivery),
    "filler": ("none", "no_sponsor"),
})
#: The groups named by a number. A title has two names because the public registry may keep its own.
NAME_GROUPS = ("title", "registry_title", "badge")

_DAY = ("year", "month", "day")
#: Every phrase of a package that is not a word, with the fields it may have.
PHRASES: "Mapping[str, tuple[str, ...]]" = MappingProxyType({
    "day": _DAY,
    "moment": (*_DAY, "hour", "minute"),
    "duration.minute": ("n",), "duration.minutes": ("n",), "duration.hour": ("n",), "duration.hours": ("n",),
    "together.between": (), "together.last": (),
    "people.all": ("names",), "people.more": ("names", "n"), "people.none_shown": ("n",),
    "unnamed": ("tail",),
})
#: What goes between two items may be only a space. No other phrase may be blank.
_MAY_BE_BLANK = ("together.between", "together.last")
#: How much of a person's number :meth:`Phrasebook.unnamed` shows, whatever it is given.
_TAIL = 4


def _expected() -> "dict[str, tuple[str, ...]]":
    """Every phrase by its path, with its fields. A word has none."""
    words: "dict[str, tuple[str, ...]]" = {
        f"words.{group}.{name}": () for group, names in WORD_GROUPS.items() for name in names}
    return {**words, **PHRASES}


def _flat(data: "Mapping[str, Any]", depth: int = 3) -> "dict[str, Any]":
    """The leaves of the nested mappings by their path. Nothing the engine knows is deeper than ``depth``, and
    a key with a dot of its own is not a path."""
    out: "dict[str, Any]" = {}
    for key, value in data.items():
        name = str(key).replace(".", "?")
        if isinstance(value, Mapping) and value and depth > 1:
            out.update({f"{name}.{path}": leaf for path, leaf in _flat(value, depth - 1).items()})
        else:
            out[name] = value
    return out


def _defect(path: str, text: object, fields: "tuple[str, ...]") -> "str | None":
    if not isinstance(text, str):
        return BAD_TYPE
    if not text.strip() and not (text and path in _MAY_BE_BLANK):
        return TEXT_EMPTY
    try:
        asked = fields_of(text)
    except ValueError:
        return LOOSE_BRACE
    return None if asked <= set(fields) else UNKNOWN_FIELD


def phrase_defects(phrases: "Mapping[str, Any]") -> "list[tuple[str, str]]":
    """What is wrong with the phrases of a package, as ``(path, closed word)``, the words of
    :mod:`cogno_praxis.league.texts`. A phrase that is left out is ``key_missing``, and one the engine does
    not ask for is ``key_unknown``."""
    expected, given = _expected(), _flat(phrases)
    out = [(path, defect) for path, text in given.items()
           if (defect := _defect(path, text, expected[path]) if path in expected else KEY_UNKNOWN)]
    return out + [(path, KEY_MISSING) for path in expected if path not in given]


class Phrasebook:
    """:class:`Words` over the phrases of a package. ``names`` are the groups of :data:`NAME_GROUPS`, by the
    number in text. ``base`` says what these phrases leave out: the book of the package's first language.

    ``ValueError`` for phrases that cannot be used; :func:`phrase_defects` says which."""

    def __init__(self, phrases: "Mapping[str, Any]", *,
                 names: "Mapping[str, Mapping[str, str]] | None" = None,
                 base: "Phrasebook | None" = None) -> None:
        if any(base is None or reason != KEY_MISSING for _, reason in phrase_defects(phrases)):
            raise ValueError("the phrases cannot be used")
        if not set(names or {}) <= set(NAME_GROUPS):
            raise ValueError("a group of names is a title or a badge")
        self._text: "dict[str, str]" = {**(base._text if base is not None else {}), **_flat(phrases)}
        self._names = {group: dict(words) for group, words in (names or {}).items()}

    def _say(self, path: str, **values: str) -> str:
        return fill(self._text[path], values)

    def word(self, group: str, name: str) -> str:
        return self._names[group][name] if group in NAME_GROUPS else self._say(f"words.{group}.{name}")

    def day(self, day: date) -> str:
        return self._say("day", **_date_fields(day))

    def moment(self, when: datetime) -> str:
        return self._say("moment", **_date_fields(when), hour=f"{when.hour:02d}", minute=f"{when.minute:02d}")

    def duration(self, seconds: int) -> str:
        if type(seconds) is not int or seconds < 0:
            raise ValueError("a duration is a whole number of seconds")
        hours, minutes = divmod(max(1, seconds // 60), 60)
        parts = [self._count("hour", hours)] if hours else []
        return self.together([*parts, self._count("minute", minutes)] if minutes else parts)

    def _count(self, unit: str, n: int) -> str:
        return self._say(f"duration.{unit}" if n == 1 else f"duration.{unit}s", n=str(n))

    def together(self, items: Sequence[str]) -> str:
        if len(items) < 2:
            return "".join(items)
        return self._say("together.last").join((self._say("together.between").join(items[:-1]), items[-1]))

    def people(self, shown: Sequence[str], rest: int) -> str:
        names, n = self._say("together.between").join(shown), str(rest)
        if not shown:
            return self._say("people.none_shown", n=n)
        if rest > 0:
            return self._say("people.more", names=names, n=n)
        return self._say("people.all", names=names)

    def unnamed(self, tail: str) -> str:
        return self._say("unnamed", tail=tail[-_TAIL:])


def _date_fields(day: date) -> "dict[str, str]":
    return {"year": f"{day.year:04d}", "month": f"{day.month:02d}", "day": f"{day.day:02d}"}
