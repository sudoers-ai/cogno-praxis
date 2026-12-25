"""The package of a league: the folder with everything the engine does not know. Strict, and read once.

The engine knows the rules. The names, the courses and every sentence are the application's, and a package
is where it writes them::

    <folder>/
        league.json              the league: its titles, courses, badges and documents
        texts/<language>.json    the wording of each text, by key
        phrases/<language>.json  how that language says a value (cogno_praxis.league.phrasebook)

:func:`load_pack` reads the folder and answers a :class:`Pack`, or refuses the whole of it with
:class:`~cogno_praxis.league.texts.PackRefused` and every problem it found. A problem is a file, a key and
a closed word (:data:`REASONS`), never the value. A file, a key or a field that has no place in a package
is a problem too, so there is nowhere to leave a question or an answer key by mistake. ``documents`` has the
words each kind of document begins its title with, and they end in a colon, as in the grammars that read them.

``parts`` names the modules of the engine the league uses (:data:`PARTS`), and with them the texts the
package must have, those each module declares in its ``TEXTS``. ``own_texts`` declares the ones only the
application asks for. The first of ``languages`` is complete; what another one leaves out goes out in the
first, and is listed in ``Pack.gaps``. ``python -m cogno_praxis.league.check <folder>`` says all this
without starting anything.

``examples/league_pack`` is a whole package, small and invented. An application that keeps its wording
elsewhere needs no folder: it builds :class:`~cogno_praxis.league.texts.Texts` itself, and goes through the
same checks.
"""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Optional

from cogno_praxis.league.keys import TITLE_DECISION_BASE
from cogno_praxis.league.phrasebook import Phrasebook, phrase_defects
from cogno_praxis.league.promotion import MAX_TITLE
from cogno_praxis.league.question_bank import _title_words
from cogno_praxis.league.texts import (
    BAD_TYPE,
    FILE_MISSING,
    GROUP_INVITE,
    KEY_MISSING,
    KEY_TWICE,
    KEY_UNKNOWN,
    LOOSE_BRACE,
    PERSONAL_CODE,
    TEXT_EMPTY,
    TEXT_TOO_LONG,
    UNKNOWN_FIELD,
    UNKNOWN_LANGUAGE,
    PackRefused,
    Problem,
    TextSpec,
    has_group_invite,
    is_language,
    shown_key,
    wording_gaps,
    wording_problems,
)
from cogno_praxis.league.tokens import is_course

if TYPE_CHECKING:
    from cogno_praxis.league.phrasebook import Words

__all__ = [
    "Problem", "PackRefused", "Course", "Pack", "load_pack", "PARTS", "REASONS", "MAX_FILE_BYTES",
    "MAX_NAME_CHARS", "FILE_UNKNOWN", "FILE_TOO_BIG", "BAD_JSON", "PART_UNKNOWN", "TITLES_NOT_SEVEN",
]

FILE_UNKNOWN = "file_unknown"
FILE_TOO_BIG = "file_too_big"
BAD_JSON = "bad_json"
PART_UNKNOWN = "part_unknown"
TITLES_NOT_SEVEN = "titles_not_seven"
#: Every reason a package is refused for.
REASONS = (
    FILE_MISSING, FILE_UNKNOWN, FILE_TOO_BIG, BAD_JSON, BAD_TYPE, KEY_TWICE, KEY_UNKNOWN, KEY_MISSING,
    PART_UNKNOWN, TITLES_NOT_SEVEN, TEXT_EMPTY, TEXT_TOO_LONG, UNKNOWN_FIELD, LOOSE_BRACE,
    GROUP_INVITE, PERSONAL_CODE, UNKNOWN_LANGUAGE)

#: The modules of the engine that speak, by their path in this package. One that this version does not have
#: yet is :data:`PART_UNKNOWN`.
PARTS = (
    "awards", "path_chat", "answer", "delivery", "rooms", "enrollment", "private_chat", "sponsorship",
    "promotion_chat", "exam_chat", "economy_chat",
    "workers.economy_tick", "workers.deadline_tick", "workers.room_batch", "workers.waiting_list",
    "workers.day_welcome", "workers.reception")

#: The largest file of a package.
MAX_FILE_BYTES = 1 << 20
#: The longest name of a title, a course, a badge or a document.
MAX_NAME_CHARS = 200
_MAX_DIGITS = 18
_LEAGUE = "league.json"
_FOLDERS = ("texts", "phrases")
_LEAGUE_KEYS = ("pack", "name", "languages", "titles", "courses", "badges", "documents", "parts", "own_texts")
_COURSE_KEYS = ("id", "name", "steps")
_DOCUMENTS = ("questions", "exams")
_SPEC_KEYS = ("audience", "fields", "editable", "language", "max_chars")
_BADGE_NUMBER = re.compile(r"0|[1-9][0-9]{0,4}")
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")


@dataclass(frozen=True)
class Course:
    """One course: its id, its name, and how many steps it has."""

    id: str
    name: str = field(repr=False)
    steps: int


@dataclass(frozen=True)
class Pack:
    """A package that was read whole and can be used. Its ``repr`` shows no name and no text.

    ``specs``, ``wording``, ``words`` and ``languages`` are what
    :class:`~cogno_praxis.league.texts.Texts` is built with."""

    name: str = field(repr=False)
    languages: "tuple[str, ...]"                            # the first one is complete
    titles: "tuple[str, ...]" = field(repr=False)           # exactly seven
    courses: "tuple[Course, ...]"
    badges: "Mapping[int, str]" = field(repr=False)
    documents: "Mapping[str, str]" = field(repr=False)      # how each title begins, with its «:»
    parts: "tuple[str, ...]"                                # the engine modules this package serves
    specs: "tuple[TextSpec, ...]" = field(repr=False)       # what those ask for, and the application's own
    wording: "Mapping[str, Mapping[str, str]]" = field(repr=False)
    words: "Mapping[str, Words]" = field(repr=False)
    gaps: "tuple[Problem, ...]" = ()                        # what another language leaves to the first


# ── reading one file ─────────────────────────────────────────────────────────────────────────────────

class _KeyTwice(ValueError):
    def __init__(self, key: str) -> None:
        super().__init__(KEY_TWICE)
        self.key = key


def _once(pairs: "list[tuple[str, Any]]") -> "dict[str, Any]":
    """The object of these pairs. ``json`` keeps the last of two equal keys and says nothing."""
    out: "dict[str, Any]" = {}
    for key, value in pairs:
        if key in out:
            raise _KeyTwice(key)
        out[key] = value
    return out


def _number(digits: str) -> int:
    if len(digits) > _MAX_DIGITS:
        raise ValueError("a number of a package is short")
    return int(digits)


def _no_constant(name: str) -> None:
    raise ValueError("NaN and the infinities are not JSON")


def _read(folder: Path, file: str, found: "list[Problem]") -> "Optional[dict[str, Any]]":
    """The object in one file, or ``None`` with the reason added to ``found``."""
    path = folder / file
    if not path.is_file():
        found.append(Problem(file, "", FILE_MISSING))
        return None
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        found.append(Problem(file, "", FILE_TOO_BIG))
        return None
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_once, parse_int=_number,
                          parse_constant=_no_constant)
    except _KeyTwice as twice:
        found.append(Problem(file, shown_key(twice.key), KEY_TWICE))
        return None
    except (ValueError, RecursionError):
        found.append(Problem(file, "", BAD_JSON))
        return None
    if not isinstance(data, dict):
        found.append(Problem(file, "", BAD_TYPE))
        return None
    return data


def _strangers(folder: Path, known: "Iterable[str]", prefix: str, found: "list[Problem]") -> None:
    """A problem for every entry of ``folder`` that has no place in a package."""
    names = sorted(entry.name for entry in folder.iterdir()) if folder.is_dir() else []
    for name in names:
        if name not in known:
            found.append(Problem(prefix + (name if _FILE_NAME.fullmatch(name) else "?"), "", FILE_UNKNOWN))


# ── reading league.json ──────────────────────────────────────────────────────────────────────────────

class _League:
    """What ``league.json`` says, field by field. Each reader adds what is wrong to ``found`` and goes on, so
    one run lists everything."""

    def __init__(self, data: "dict[str, Any]", found: "list[Problem]") -> None:
        self._data = data
        self._found = found
        self._keys(data, _LEAGUE_KEYS, _LEAGUE_KEYS, "")
        if "pack" in data and not (type(data["pack"]) is int and data["pack"] == 1):
            self._bad("pack", BAD_TYPE)
        self.name = self._name(data["name"], "name") if "name" in data else ""
        self.languages = self._languages()
        self.titles = self._titles()
        self.courses = self._courses()
        self.badges = self._badges()
        self.documents = self._documents()
        self.parts, self.specs = self._parts()
        self.specs += self._own_texts()

    def _bad(self, key: str, reason: str) -> None:
        self._found.append(Problem(_LEAGUE, key, reason))

    def _keys(self, given: "Mapping[str, Any]", known: "Iterable[str]", needed: "Iterable[str]",
              at: str) -> None:
        for key in given:
            if key not in known:
                self._bad(at or shown_key(key), KEY_UNKNOWN)
        for key in needed:
            if key not in given:
                self._bad(at or key, KEY_MISSING)

    def _is(self, key: str, kind: type) -> bool:
        """Whether ``key`` is there and is a list or an object. A missing one was already said."""
        if key in self._data and not isinstance(self._data[key], kind):
            self._bad(key, BAD_TYPE)
        return isinstance(self._data.get(key), kind)

    def _name(self, value: object, key: str) -> str:
        """A name somebody may read in a room, in one line."""
        if not isinstance(value, str) or not value.isprintable():
            self._bad(key, BAD_TYPE)
        elif not value.strip():
            self._bad(key, TEXT_EMPTY)
        elif len(value) > MAX_NAME_CHARS:
            self._bad(key, TEXT_TOO_LONG)
        elif has_group_invite(value):
            self._bad(key, GROUP_INVITE)
        else:
            return value
        return ""

    def _languages(self) -> "tuple[str, ...]":
        """The languages, or none of them when the list cannot be used."""
        if not self._is("languages", list):
            return ()
        codes = self._data["languages"]
        if not codes or not all(is_language(code) for code in codes):
            self._bad("languages", BAD_TYPE)
            return ()
        if len({code.lower() for code in codes}) != len(codes):
            self._bad("languages", KEY_TWICE)
            return ()
        return tuple(codes)

    def _titles(self) -> "tuple[str, ...]":
        if not self._is("titles", list):
            return ()
        if len(self._data["titles"]) != MAX_TITLE + 1:
            self._bad("titles", TITLES_NOT_SEVEN)
        return tuple(self._name(title, "titles") for title in self._data["titles"])

    def _courses(self) -> "tuple[Course, ...]":
        out: "list[Course]" = []
        for entry in self._data["courses"] if self._is("courses", list) else ():
            if not isinstance(entry, dict):
                self._bad("courses", BAD_TYPE)
                continue
            self._keys(entry, _COURSE_KEYS, _COURSE_KEYS, "courses")
            if not set(_COURSE_KEYS) <= set(entry):
                continue
            course, steps = entry["id"], entry["steps"]
            if not is_course(course):
                self._bad("courses", BAD_TYPE)
                continue
            if type(steps) is not int or steps < 0:
                self._bad(f"courses.{course}", BAD_TYPE)
                continue
            if any(known.id == course for known in out):
                self._bad(f"courses.{course}", KEY_TWICE)
            out.append(Course(course, self._name(entry["name"], f"courses.{course}"), steps))
        return tuple(out)

    def _badges(self) -> "dict[int, str]":
        out: "dict[int, str]" = {}
        for number, name in self._data["badges"].items() if self._is("badges", dict) else ():
            # The numbers from there up are kept for the codes of a hero and of a title.
            if not _BADGE_NUMBER.fullmatch(number) or int(number) >= TITLE_DECISION_BASE:
                self._bad("badges", KEY_UNKNOWN)
            else:
                out[int(number)] = self._name(name, f"badges.{number}")
        return out

    def _documents(self) -> "dict[str, str]":
        if not self._is("documents", dict):
            return {}
        given = self._data["documents"]
        self._keys(given, _DOCUMENTS, _DOCUMENTS, "documents")
        out: "dict[str, str]" = {}
        marks: "list[str]" = []
        for key in _DOCUMENTS:
            if key in given and (name := self._name(given[key], f"documents.{key}")):
                out[key] = name
                try:                # the rule of the grammars these are given to, so that none refuses one later
                    marks.append(" ".join(_title_words(name)) + ":")
                except ValueError:
                    self._bad(f"documents.{key}", BAD_TYPE)
        # A document is told apart by how its title begins. If one of these begins the other, an exam would be
        # read as a document of questions, and its answers with it.
        if len(marks) == len(_DOCUMENTS) and (marks[0].startswith(marks[1]) or marks[1].startswith(marks[0])):
            self._bad("documents", KEY_TWICE)
        return out

    def _parts(self) -> "tuple[tuple[str, ...], tuple[TextSpec, ...]]":
        parts: "list[str]" = []
        specs: "list[TextSpec]" = []
        for part in self._data["parts"] if self._is("parts", list) else ():
            asked = _texts_of(part) if part in PARTS else None
            if asked is None:
                self._bad(shown_key(part), PART_UNKNOWN)
            elif part in parts:
                self._bad(part, KEY_TWICE)
            else:
                parts.append(part)
                specs.extend(asked)
        return tuple(parts), tuple(specs)

    def _own_texts(self) -> "tuple[TextSpec, ...]":
        out: "list[TextSpec]" = []
        for key, entry in self._data["own_texts"].items() if self._is("own_texts", dict) else ():
            shown = shown_key(key)
            if not isinstance(entry, dict):
                self._bad(shown, BAD_TYPE)
                continue
            self._keys(entry, _SPEC_KEYS, ("audience",), shown)
            fields = entry.get("fields", [])
            try:
                out.append(TextSpec(
                    key, entry["audience"], tuple(fields) if isinstance(fields, list) else fields,
                    entry.get("editable", False), entry.get("language"), entry.get("max_chars")))
            except KeyError:
                continue
            except (ValueError, TypeError):
                self._bad(shown, BAD_TYPE)
        return tuple(out)


def _texts_of(part: str) -> "Optional[tuple[TextSpec, ...]]":
    """The texts a part of the engine declares, or ``None`` when this version has no such part."""
    name = f"{__name__.rpartition('.')[0]}.{part}"
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as missing:
        if missing.name == name:
            return None
        raise
    return getattr(module, "TEXTS", None)


# ── the whole folder ─────────────────────────────────────────────────────────────────────────────────

def _phrasebooks(league: _League, phrases: "Mapping[str, dict[str, Any]]") -> "dict[str, Words]":
    titles = {str(number): title for number, title in enumerate(league.titles)}
    badges = {str(number): name for number, name in league.badges.items()}
    names = {"title": titles, "registry_title": titles, "badge": badges}
    first = Phrasebook(phrases[league.languages[0]], names=names)
    return {code: Phrasebook(phrases[code], names=names, base=first) for code in league.languages}


def load_pack(folder: "Path | str") -> Pack:
    """Read a package, whole, or raise :class:`~cogno_praxis.league.texts.PackRefused` with every problem.

    It imports the modules ``parts`` names, all of this package, and nothing else. An ``OSError`` means the
    folder could not be read, and says nothing about what is in it."""
    folder = Path(folder)
    found: "list[Problem]" = []
    _strangers(folder, (_LEAGUE, *_FOLDERS), "", found)
    data = _read(folder, _LEAGUE, found)
    if data is None:
        raise PackRefused(found)
    league = _League(data, found)
    files: "dict[str, dict[str, dict[str, Any]]]" = {name: {} for name in _FOLDERS}
    if league.languages:
        for name in _FOLDERS:
            _strangers(folder / name, [f"{code}.json" for code in league.languages], f"{name}/", found)
            for code in league.languages:
                content = _read(folder, f"{name}/{code}.json", found)
                if content is not None:
                    files[name][code] = content
        # A file that was not read has said so already, and its keys are not missing one by one.
        read = tuple(code for code in league.languages if code in files["texts"])
        if league.languages[0] in read:
            unread = set(league.languages) - set(read)
            found += wording_problems([spec for spec in league.specs if spec.language not in unread],
                                      files["texts"], languages=read)
    gaps: "list[Problem]" = []
    for code, content in files["phrases"].items():
        for path, reason in phrase_defects(content):
            optional = reason == KEY_MISSING and code != league.languages[0]
            (gaps if optional else found).append(Problem(f"phrases/{code}.json", shown_key(path), reason))
    if found:
        raise PackRefused(found)
    return Pack(
        name=league.name, languages=league.languages, titles=league.titles, courses=league.courses,
        badges=MappingProxyType(league.badges), documents=MappingProxyType(league.documents),
        parts=league.parts, specs=tuple(dict.fromkeys(league.specs)),
        wording=MappingProxyType(files["texts"]),
        words=MappingProxyType(_phrasebooks(league, files["phrases"])),
        gaps=(*wording_gaps(league.specs, files["texts"], languages=league.languages), *gaps))
