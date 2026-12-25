"""Texts for the tests of a module that speaks. Every wording is a MARKER: the key of the text and the value
of each field, so a test reads what was asked for and no sentence is written anywhere::

    TEXTS = marker_texts([*delivery.TEXTS], languages=("en", "pt"))
    assert reply == says("path.try_again")
    assert reply == says("path.code", level="<level junior>", course="c1", deadline="<day 2031-03-09>",
                         code=code)
    assert other == says("path.try_again", _in="pt")
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from cogno_praxis.league.texts import Texts, TextSpec


def _marker(key: str, language: "str | None", fields: "list[str]") -> str:
    return "<" + " ".join([f"{language}:{key}" if language else key, *fields]) + ">"


def marker_wording(specs: "Sequence[TextSpec]", languages: "Sequence[str]" = ("en",)) -> "dict[str, dict]":
    """The marker of every text, in each language it exists in."""
    return {code: {spec.key: _marker(spec.key, code if code != languages[0] else None,
                                     [f"{name}={{{name}}}" for name in sorted(spec.fields)])
                   for spec in specs if spec.language in (None, code)}
            for code in languages}


def says(key: str, /, *, _in: "str | None" = None, **fields: str) -> str:
    """What :func:`marker_texts` answers for ``key``. ``_in`` is a language that is not the first."""
    return _marker(key, _in, [f"{name}={fields[name]}" for name in sorted(fields)])


class MarkerWords:
    """:class:`~cogno_praxis.league.phrasebook.Words` that say which value they were given."""

    def word(self, group: str, name: str) -> str:
        return f"<{group} {name}>"

    def day(self, day: date) -> str:
        return f"<day {day:%Y-%m-%d}>"

    def moment(self, when: datetime) -> str:
        return f"<moment {when.isoformat()}>"

    def duration(self, seconds: int) -> str:
        return f"<duration {seconds}>"

    def together(self, items: "Sequence[str]") -> str:
        return f"<together {'|'.join(items)}>"

    def people(self, shown: "Sequence[str]", rest: int) -> str:
        return f"<people {'|'.join(shown)} +{rest}>"

    def unnamed(self, tail: str) -> str:
        return f"<unnamed {tail}>"


def marker_texts(specs: "Sequence[TextSpec]", *, languages: "Sequence[str]" = ("en",), own=None,
                 events=None) -> Texts:
    """:class:`~cogno_praxis.league.texts.Texts` with a marker for each of ``specs``."""
    return Texts(specs, marker_wording(specs, languages), {code: MarkerWords() for code in languages},
                 languages=languages, own=own, events=events)
