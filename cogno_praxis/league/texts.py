"""The texts of a league: which ones exist, and how one is filled. The wording is never here.

Everything the league says is written by the application that runs it. A module of the engine declares
the KEY of each text it may ask for, who reads it and the fields it is filled with (:class:`TextSpec`),
and there is no place in that declaration for a sentence. :class:`Texts` holds the wordings the
application brings, and refuses to be built when one is missing or cannot be filled, so a league with a
hole in it does not start instead of answering with one::

    from cogno_praxis.league.texts import Texts, TextSpec

    spec = TextSpec("example.greeting", "private", ("name",))
    texts = Texts([spec], {"en": {"example.greeting": "Hello, {name}."}}, {"en": words}, languages=["en"])
    await texts.render("scope-1", "example.greeting", "en", name="Ana")      # "Hello, Ana."

* **A field is written plainly**, ``{name}``, and only a declared one is filled. A conversion, a format or
  the attribute of a value is an unknown field. A brace of the text itself is doubled, ``{{``.
* **A company may write its own wording** of a text (:class:`OwnTexts`). One that cannot be used never
  stops a reply: the package's goes out in its place, and :data:`~cogno_praxis.league.ports.Events` hears
  :data:`TEXT_BROKEN` with the key and a closed code, never with the text.
* **A text for a whole room is a type of its own**, :data:`~cogno_praxis.league.ports.RoomText`, and
  :func:`room_text` is the only one who makes it. Neither a code that opens a level for one person nor the
  invitation to a group gets through, wherever in the text it came from.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from string import Formatter
from typing import TYPE_CHECKING, Optional, Protocol

from cogno_praxis.league.keys import _UNICODE_FOLD, LeagueKeyError, read_opening_code
from cogno_praxis.league.ports import Events, RoomText
from cogno_praxis.league.scan import _LOOSE, _STRICT_FIXED, _read_fixed

if TYPE_CHECKING:
    from cogno_praxis.league.phrasebook import Words

__all__ = [
    "AUDIENCES", "TextSpec", "OwnTexts", "Texts",
    "SHARED_TEXTS", "shared",
    "Problem", "PackRefused",
    "FILE_MISSING", "KEY_TWICE", "KEY_UNKNOWN", "KEY_MISSING", "BAD_TYPE",
    "TEXT_EMPTY", "TEXT_TOO_LONG", "UNKNOWN_FIELD", "LOOSE_BRACE", "GROUP_INVITE",
    "UNKNOWN_LANGUAGE", "PERSONAL_CODE", "TEXT_BROKEN",
    "RoomTextRefused", "MAX_ROOM_TEXT", "room_text",
    "fields_of", "fill", "text_defect", "has_group_invite",
    "is_language", "shown_key", "wording_problems", "wording_gaps",
]

#: Who reads a text: a whole room, one person, whoever runs the league, or a model.
AUDIENCES = ("room", "private", "team", "model")

# ── the closed words of a refusal ────────────────────────────────────────────────────────────────────
FILE_MISSING = "file_missing"
KEY_TWICE = "key_twice"
KEY_UNKNOWN = "key_unknown"
KEY_MISSING = "key_missing"
BAD_TYPE = "bad_type"
TEXT_EMPTY = "text_empty"
TEXT_TOO_LONG = "text_too_long"
#: The wording asks for a field its key does not have, or does not write it plainly.
UNKNOWN_FIELD = "unknown_field"
#: A brace was left open, or closed and never opened.
LOOSE_BRACE = "loose_brace"
#: A room text that carries the invitation to a group: whoever reads it would walk in uninvited.
GROUP_INVITE = "group_invite"
#: A wording in a language no text is read in.
UNKNOWN_LANGUAGE = "unknown_language"
#: A room text that carries the opening code of one person: no room would ever get it.
PERSONAL_CODE = "personal_code"

#: What :data:`~cogno_praxis.league.ports.Events` hears when a company's own wording is not used. Its
#: fields are ``scope``, ``key`` and ``code``, one of the words above.
TEXT_BROKEN = "text_broken"

_KEY = re.compile(r"[a-z][a-z0-9_]{0,63}(?:\.[a-z0-9_]{1,64}){0,4}")
_FIELD = re.compile(r"[a-z][a-z0-9_]{0,63}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}")


@dataclass(frozen=True)
class TextSpec:
    """One text the engine may ask for. There is no place here for its wording.

    ``fields`` are the names it is filled with, all of them, every time. ``editable`` tells a page that a
    company may write its own. ``language`` is for a text that exists in one language only, and
    ``max_chars`` for one with a limit. A text for a model is handed over as it is written: it has no
    fields, and its braces are its own.

    A declaration that makes no sense is refused with ``ValueError`` when the module that has it is
    imported."""

    key: str
    audience: str                       # one of AUDIENCES
    fields: "tuple[str, ...]" = ()
    editable: bool = False              # the application may offer it for editing
    language: "Optional[str]" = None    # the only language it exists in
    max_chars: "Optional[int]" = None

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not _KEY.fullmatch(self.key):
            raise ValueError("key must be lower-case words joined by dots")
        if self.audience not in AUDIENCES:
            raise ValueError(f"{self.key}: audience must be one of {AUDIENCES}")
        if (not isinstance(self.fields, tuple) or len(set(self.fields)) != len(self.fields)
                or not all(isinstance(f, str) and _FIELD.fullmatch(f) for f in self.fields)):
            raise ValueError(f"{self.key}: fields must be a tuple of different names")
        if self.audience == "model" and self.fields:
            raise ValueError(f"{self.key}: a text for a model has no fields")
        if type(self.editable) is not bool:
            raise ValueError(f"{self.key}: editable must be a bool")
        if self.language is not None and not is_language(self.language):
            raise ValueError(f"{self.key}: language must be a language code")
        if self.max_chars is not None and (type(self.max_chars) is not int or self.max_chars < 1):
            raise ValueError(f"{self.key}: max_chars must be a positive int")


class OwnTexts(Protocol):
    """The wordings a company wrote for itself."""

    async def read(self, scope: str, key: str, language: str) -> "Optional[str]":
        """The company's own wording of ``key``, or ``None``: it uses the package's."""


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a package: the ``file`` it is in, the ``key`` in that file, and why, as a closed
    word. It never has the value."""

    file: str
    key: str
    reason: str

    def __str__(self) -> str:
        return f"{self.file}: {self.key or '-'}: {self.reason}"


class PackRefused(Exception):
    """A package that cannot be used, with every problem found in it (``problems``). The message is the list,
    one to a line, and no value is in it."""

    problems: "tuple[Problem, ...]"

    def __init__(self, problems: "Iterable[Problem]") -> None:
        self.problems = tuple(problems)
        super().__init__("\n".join(str(p) for p in self.problems))


# ── reading a wording ────────────────────────────────────────────────────────────────────────────────

def is_language(code: object) -> bool:
    """Whether ``code`` has the form of a language code (``en``, ``pt-BR``)."""
    return isinstance(code, str) and _LANGUAGE.fullmatch(code) is not None


def fields_of(text: str) -> "frozenset[str]":
    """The fields ``text`` asks for, as they are written: one with a conversion or a format is not its name,
    so it is no declared field. ``ValueError`` for a brace left open."""
    return frozenset(f"{name}!{conversion or ''}:{form}" if conversion or form else name
                     for _, name, form, conversion in Formatter().parse(text) if name is not None)


def fill(text: str, values: "Mapping[str, str]") -> str:
    """``text`` with its fields filled, once: a brace inside a value is only a brace."""
    return "".join(literal + (values[name] if name is not None else "")
                   for literal, name, _, _ in Formatter().parse(text))


# The link of a group, whatever the channel. A link to the assistant's own private chat (``wa.me``, or
# ``t.me`` with a name) is not one.
_INVITE = re.compile("|".join((
    r"tg://join",
    r"(?:telegram|t)\.me/(?:joinchat|\+)",
    r"chat\.whatsapp\.com",
)), re.IGNORECASE)


def has_group_invite(text: str) -> bool:
    """Whether ``text`` carries an invitation to a group."""
    return isinstance(text, str) and _INVITE.search(text) is not None


def text_defect(spec: TextSpec, text: str) -> "Optional[str]":
    """Why ``text`` cannot be the wording of ``spec``, as a closed code, or ``None`` when it can. It is the
    check of a package and of whatever page saves a company's own wording.

    For a room it refuses what :func:`room_text` would refuse whatever the fields say, so that a wording
    nobody can be sent stops the start and not each send."""
    if not isinstance(text, str):
        return BAD_TYPE
    if not text.strip():
        return TEXT_EMPTY
    if spec.max_chars is not None and len(text) > spec.max_chars:
        return TEXT_TOO_LONG
    if spec.audience == "model":
        return None
    try:
        asked = fields_of(text)
    except ValueError:
        return LOOSE_BRACE
    if not asked <= set(spec.fields):
        return UNKNOWN_FIELD
    if spec.audience == "room":
        if len(text) > MAX_ROOM_TEXT:
            return TEXT_TOO_LONG
        if has_group_invite(text):
            return GROUP_INVITE
        # A field cuts a code in two: whether its value would complete one is only known when it is sent.
        if _has_personal_code(fill(text, dict.fromkeys(spec.fields, "!"))):
            return PERSONAL_CODE
    return None


def _filled(spec: TextSpec, wording: str, values: "Mapping[str, str]") -> str:
    return wording if spec.audience == "model" else fill(wording, values)


# ── what a whole room may read ───────────────────────────────────────────────────────────────────────
#: The longest text that can be checked. No channel takes a message near it.
MAX_ROOM_TEXT = 65_536
_OPENING = re.compile("OS-", re.IGNORECASE)


class RoomTextRefused(ValueError):
    """The text carries a code that belongs to one person or the invitation to a group, or it cannot be
    checked. The message never shows it."""


def _has_personal_code(text: str) -> bool:
    """Whether ``text`` carries an opening code that is not a whole class's. It is read as
    :func:`~cogno_praxis.league.scan.find_tokens` reads one, with two differences on the safe side: a code
    glued to the word before it counts, and so does one that is all there and does not check, because a
    person may still repair it."""
    flat = text.translate(_UNICODE_FOLD)
    for start in _OPENING.finditer(flat):
        broken = False
        for skip in (_STRICT_FIXED, _LOOSE):
            token, _ = _read_fixed("OS", "opening", flat, start.end(), skip)
            try:
                if token is not None and not read_opening_code(token.text).for_class:
                    return True
            except LeagueKeyError:
                # Read across spaces, any long enough run of words is «a code that does not check».
                broken = broken or skip is _STRICT_FIXED
        if broken:
            return True
    return False


def room_text(text: str) -> RoomText:
    """``text`` as one a whole room may read. :class:`RoomTextRefused` when it carries the opening code of one
    person, or the invitation to a group (:func:`has_group_invite`): anybody there could use it. It is the
    filled text that is read, so it does not matter which field brought it."""
    if not isinstance(text, str) or len(text) > MAX_ROOM_TEXT:
        raise RoomTextRefused("the text cannot be checked")
    if _has_personal_code(text):
        raise RoomTextRefused("the text carries a code that belongs to one person")
    if has_group_invite(text):
        raise RoomTextRefused("the text carries the invitation to a group")
    return RoomText(text)


# ── the texts more than one module asks for ──────────────────────────────────────────────────────────
#: Each is declared once, here, and taken by its key with :func:`shared`.
SHARED_TEXTS = (
    TextSpec("path.code", "private", ("level", "course", "deadline", "code")),
    TextSpec("path.try_again", "private"),
    TextSpec("path.needs_certificate", "private", ("next", "course")),
    TextSpec("term.out", "private", editable=True),
    TextSpec("entry.band_without_room", "private", editable=True),
    TextSpec("entry.title_pending", "private", editable=True),
    TextSpec("team.batch_failed", "team"),
    TextSpec("delivery.try_again", "room"),
)


def shared(*keys: str) -> "tuple[TextSpec, ...]":
    """The shared declarations with these keys, for a module's own ``TEXTS``. ``KeyError`` for another."""
    by_key = {spec.key: spec for spec in SHARED_TEXTS}
    return tuple(by_key[key] for key in keys)


# ── a whole package of them ──────────────────────────────────────────────────────────────────────────

_SPECS_FILE = "league.json"


def _texts_file(language: str) -> str:
    return f"texts/{language}.json"


def _phrases_file(language: str) -> str:
    return f"phrases/{language}.json"


def shown_key(key: object) -> str:
    """``key`` as a problem may show it. One that has not the form of a key may be a sentence, or a name."""
    return key if isinstance(key, str) and _KEY.fullmatch(key) else "?"


def wording_problems(specs: "Sequence[TextSpec]", wording: "Mapping[str, Mapping[str, str]]", *,
                     languages: "Sequence[str]") -> "list[Problem]":
    """Everything wrong with the wordings of a package, in the order of its languages. ``languages`` are the
    ones it speaks, and the first has every text. The others may leave some out (:func:`wording_gaps`)."""
    found: "list[Problem]" = []
    by_key: "dict[str, TextSpec]" = {}
    for spec in specs:
        if by_key.setdefault(spec.key, spec) != spec:
            found.append(Problem(_SPECS_FILE, spec.key, KEY_TWICE))
    if not languages or not all(is_language(code) for code in languages):
        return [*found, Problem(_SPECS_FILE, "languages", BAD_TYPE)]
    if len({_folded(code) for code in languages}) != len(languages):
        found.append(Problem(_SPECS_FILE, "languages", KEY_TWICE))
    for code in wording:
        if code not in languages:
            found.append(Problem(_texts_file(code) if is_language(code) else "?", "", UNKNOWN_LANGUAGE))
    for code in languages:
        texts = wording.get(code, {})
        for key, text in texts.items():
            known = by_key.get(key)
            if known is None:
                found.append(Problem(_texts_file(code), shown_key(key), KEY_UNKNOWN))
            elif known.language is not None and known.language != code:
                found.append(Problem(_texts_file(code), key, UNKNOWN_LANGUAGE))
            elif (defect := text_defect(known, text)) is not None:
                found.append(Problem(_texts_file(code), key, defect))
    for spec in by_key.values():
        home = spec.language or languages[0]
        if home not in languages:
            found.append(Problem(_SPECS_FILE, spec.key, UNKNOWN_LANGUAGE))
        elif spec.key not in wording.get(home, {}):
            found.append(Problem(_texts_file(home), spec.key, KEY_MISSING))
    return found


def wording_gaps(specs: "Sequence[TextSpec]", wording: "Mapping[str, Mapping[str, str]]", *,
                 languages: "Sequence[str]") -> "list[Problem]":
    """The texts a language other than the first leaves out. They go out in the first one, so nothing is
    refused for them."""
    return [Problem(_texts_file(code), spec.key, KEY_MISSING)
            for code in languages[1:] for spec in dict.fromkeys(specs)
            if spec.language is None and spec.key not in wording.get(code, {})]


class Texts:
    """The texts of one application. A problem in the package raises :class:`PackRefused`, with all of them.

    ``specs`` are the declarations (the ``TEXTS`` of each module the application uses, and its own),
    ``wording`` the sentences by language and key, and ``words`` how each language says a value. ``languages``
    are the ones the league speaks, the first of them complete. A language that is asked for is read as the
    package has it: the very one, then the part before the ``-`` or the ``_``, then the first."""

    def __init__(self, specs: "Sequence[TextSpec]", wording: "Mapping[str, Mapping[str, str]]",
                 words: "Mapping[str, Words]", *, languages: "Sequence[str]",
                 own: "Optional[OwnTexts]" = None, events: "Optional[Events]" = None) -> None:
        problems = wording_problems(specs, wording, languages=languages)
        if not problems:
            problems = [Problem(_phrases_file(code) if is_language(code) else "?", "", UNKNOWN_LANGUAGE)
                        for code in words if code not in languages]
            if languages[0] not in words:
                problems.append(Problem(_phrases_file(languages[0]), "", FILE_MISSING))
        if problems:
            raise PackRefused(problems)
        self._specs = {spec.key: spec for spec in specs}
        self._first = languages[0]
        self._languages = {_folded(code): code for code in languages}
        self._wording = {code: dict(wording.get(code, {})) for code in languages}
        self._words = {code: words.get(code, words[self._first]) for code in languages}
        self._own = own
        self._events = events

    # ── what there is ────────────────────────────────────────────────────────────────────────────────

    def require(self, specs: "Sequence[TextSpec]") -> None:
        """Called when a speaking object is built, with its module's ``TEXTS``. A key without wording, or one
        the package declares another way, stops the start with :class:`PackRefused`."""
        problems = [Problem(_SPECS_FILE, spec.key, KEY_MISSING if known is None else KEY_TWICE)
                    for spec in specs if (known := self._specs.get(spec.key)) != spec]
        if problems:
            raise PackRefused(problems)

    def spec(self, key: str) -> "Optional[TextSpec]":
        """The declaration of ``key``, or ``None`` when the package has no such text."""
        return self._specs.get(key)

    def language_of(self, key: str, language: str) -> str:
        """The language ``key`` is read in, and a company's own wording of it is stored in, when ``language``
        is asked for. ``KeyError`` for a text that does not exist."""
        return self._specs[key].language or self._language(language)

    def words(self, language: str) -> Words:
        """How ``language`` says a value."""
        return self._words[self._language(language)]

    def entries(self, language: str) -> "list[dict[str, object]]":
        """What an editing page lists, in the order they were declared: ``key``, ``audience``, ``fields``,
        ``editable`` and ``wording``, the package's own. A text with one language or with a limit has
        ``language`` or ``max_chars`` too."""
        return [{
            "key": spec.key, "audience": spec.audience, "fields": list(spec.fields),
            "editable": spec.editable, "wording": self._packaged(spec, language),
            **({"language": spec.language} if spec.language else {}),
            **({"max_chars": spec.max_chars} if spec.max_chars else {}),
        } for spec in self._specs.values()]

    # ── one text, filled ─────────────────────────────────────────────────────────────────────────────

    async def render(self, scope: str, key: str, language: str, /, **fields: str) -> str:
        """The text of ``key`` for this company, filled: its own wording if it has one that can be used, else
        the package's. ``fields`` are the declared ones, all of them, already as they are to be read;
        ``TypeError`` for any other call, and ``KeyError`` for a text that does not exist."""
        spec = self._asked(key, fields)
        own = await self._own_wording(spec, scope, language)
        return _filled(spec, self._packaged(spec, language) if own is None else own, fields)

    async def room(self, scope: str, key: str, language: str, /, **fields: str) -> RoomText:
        """:meth:`render` for a whole room. The text has to be declared for one (``ValueError``), and it goes
        through :func:`room_text`. When it is the company's own wording that does not pass, the package's
        goes out; when it is a value, :class:`RoomTextRefused` is raised and nothing does."""
        spec = self._asked(key, fields)
        if spec.audience != "room":
            raise ValueError(f"{key} is not a text for a room")
        own = await self._own_wording(spec, scope, language)
        if own is not None:
            said = _filled(spec, own, fields)
            try:
                return room_text(said)
            except RoomTextRefused:
                self._broken(scope, spec, GROUP_INVITE if has_group_invite(said) else PERSONAL_CODE)
        return room_text(_filled(spec, self._packaged(spec, language), fields))

    def packaged(self, key: str, language: str, /, **fields: str) -> str:
        """The package's wording, filled, never the company's own."""
        spec = self._asked(key, fields)
        return _filled(spec, self._packaged(spec, language), fields)

    # ── the parts of it ──────────────────────────────────────────────────────────────────────────────

    def _language(self, asked: str) -> str:
        code = _folded(asked)
        return self._languages.get(code) or self._languages.get(code.split("-", 1)[0]) or self._first

    def _asked(self, key: str, fields: "Mapping[str, str]") -> TextSpec:
        """The declaration of ``key``. A call with other fields is a mistake in the code that makes it, and it
        fails whatever the wording is, so the first test of that code finds it."""
        spec = self._specs[key]
        if set(fields) != set(spec.fields):
            raise TypeError(f"{key} is filled with {spec.fields}")
        if not all(isinstance(value, str) for value in fields.values()):
            raise TypeError(f"{key}: the value of a field is a str")
        return spec

    def _packaged(self, spec: TextSpec, language: str) -> str:
        code = spec.language or self._language(language)
        texts = self._wording[code]
        return texts[spec.key] if spec.key in texts else self._wording[self._first][spec.key]

    async def _own_wording(self, spec: TextSpec, scope: str, language: str) -> "Optional[str]":
        """The company's own wording when there is one and it can be filled. A store that fails is not a
        wording that is missing: its error goes to the caller."""
        if self._own is None:
            return None
        own = await self._own.read(scope, spec.key, spec.language or self._language(language))
        if own is None or own == "":
            return None
        defect = text_defect(spec, own)
        if defect is not None:
            self._broken(scope, spec, defect)
            return None
        return own

    def _broken(self, scope: str, spec: TextSpec, code: str) -> None:
        if self._events is not None:
            self._events(TEXT_BROKEN, {"scope": scope, "key": spec.key, "code": code})


def _folded(language: object) -> str:
    """A language code for comparing: «pt_BR», « PT-br » and «pt-BR» are the same."""
    return language.strip().lower().replace("_", "-") if isinstance(language, str) else ""
