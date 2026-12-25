"""The course path: courses in sequence, and which code a member gets next.

A league may put its courses in order. A member walks them with personal opening codes: a level opens when the
one before it, in the same course, was delivered whole, and a course opens when the one before it was
finished. This module says which step a member is at and makes the code of it. It writes no sentence::

    from cogno_praxis.league.path import CODE, course_path, next_step, step_code

    path = course_path(config)                     # None: the league has no path, and nothing below runs
    credits, openings = await store.of_hero(scope, hero), await store.of_contact(scope, contact)
    step = next_step(path, credits, openings, hero=hero)
    if step.state == CODE:
        code, due_on = await step_code(path, step, tokens=store, scope=scope, hero=hero, contact=contact,
                                       today=today)

**The tokens are the record.** There is no other table: a level is done when the member has its work credit
with ``complete`` true, and a course is open when the member has the opening of its first level, whose event
key is ``trilha|<hero>|<course>|beginner``. The first course is always open.

**The configuration** is the ``path`` block, read closed: absent, or malformed in any part, there is no path.
The deadline of a code is the entry's (``entry.deadline_days``)::

    {"path": {"enabled": true, "done_at": "beginner", "courses": ["kites", "sundials"],
              "levels": {"beginner": {"hours": 15, "minutes": 30, "hint_pct": 0}, "junior": {...}, ...}}}

**What a member types** is read with the words of the application (:class:`PathWords`): how its members say
«code», how they call a level, and what the ids of its courses have in common. There is no default for them.

A store that fails is an exception for the caller, so «it is open» is never said of something not stored.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Optional, TypeGuard

from cogno_praxis.league.entry import EntryOpening, entry_opening_from_mapping, policy_from_mapping
from cogno_praxis.league.issuer import deadline_days, entry_key, for_round, issue_personal
from cogno_praxis.league.keys import LEVELS
from cogno_praxis.league.ports import Events
from cogno_praxis.league.tokens import (
    CREDIT,
    OPENING,
    REASON_WORK,
    RESERVED_COURSES,
    LeagueToken,
    TokenStore,
    is_course,
)
from cogno_praxis.textfold import fold

__all__ = [
    "CODE", "NEEDS_DELIVERY", "NEEDS_CERTIFICATE", "DONE", "PATH_RESERVED",
    "Rate", "CoursePath", "PathRequest", "PathStep", "Citation", "PathWords",
    "course_path", "course_names", "read_citation", "read_request", "resembles_path",
    "path_key", "finished_courses", "next_step", "step_code", "open_next",
]

#: Where a member may be (:class:`PathStep`).
CODE = "code"
NEEDS_DELIVERY = "needs_delivery"
NEEDS_CERTIFICATE = "needs_certificate"
DONE = "done"
#: What :data:`~cogno_praxis.league.ports.Events` hears of a path that is on and has a reserved word among its
#: courses: which one, and how many times.
PATH_RESERVED = "path_reserved"


@dataclass(frozen=True)
class Rate:
    """What a level pays, as its code says it: the coins per hour, the minutes it is expected to take and the
    discount of a hint."""

    hours: int
    minutes: int
    hint_pct: int


@dataclass(frozen=True)
class CoursePath:
    """The path of one league, already checked. ``courses`` is the order, ``levels`` the rate of each level,
    and ``done_at`` the level whose delivery finishes a course. A code is good for ``deadline_days``.
    ``entry`` is the opening a newcomer gets, which may be the first step of the path and is still the
    entry's."""

    courses: "tuple[str, ...]"
    levels: "Mapping[str, Rate]"
    done_at: str
    deadline_days: int
    entry: EntryOpening

    def after(self, course: str) -> "Optional[str]":
        """The course after ``course``, or ``None`` for the last one and for one that is not on the path."""
        if course not in self.courses[:-1]:
            return None
        return self.courses[self.courses.index(course) + 1]

    def is_entry(self, course: str, level: str) -> bool:
        """Whether this is the opening a newcomer gets."""
        return (course, level) == (self.entry.discipline_id, self.entry.level)


@dataclass(frozen=True)
class PathRequest:
    """What a request names: a course of the path, a level, both or neither."""

    course: "Optional[str]" = None
    level: "Optional[str]" = None


@dataclass(frozen=True)
class PathStep:
    """Where a member is. ``state`` says which of the others are filled:

    * :data:`CODE`: the code of ``level`` of ``course`` may be given;
    * :data:`NEEDS_DELIVERY`: ``level`` of ``course`` opens with the delivery of ``previous``;
    * :data:`NEEDS_CERTIFICATE`: ``next`` opens with the certificate of ``course``;
    * :data:`DONE`: every level of every course is done."""

    state: str
    course: str = ""
    level: str = ""
    previous: str = ""
    next: str = ""


# ── the configuration ────────────────────────────────────────────────────────────────────────────────

def _whole(value: object, lo: int, hi: int) -> "TypeGuard[int]":
    return type(value) is int and lo <= value <= hi     # a bool is an int subclass, and is not a number


def _rate(block: object) -> "Optional[Rate]":
    if not isinstance(block, Mapping):
        return None
    hours, minutes, hint_pct = (block.get(key) for key in ("hours", "minutes", "hint_pct"))
    # The limits are those of the code. A level that pays nothing is never credited, so it would never be done
    # and the path would stop at it.
    if not (_whole(hours, 1, 1023) and _whole(minutes, 0, 1023) and _whole(hint_pct, 0, 100)):
        return None
    return Rate(hours, minutes, hint_pct)


def course_path(data: object, *, scope: str = "",
                events: "Optional[Events]" = None) -> "Optional[CoursePath]":
    """The path in a league's configuration, or ``None`` when there is none. ``enabled`` must be the boolean
    ``True``, ``courses`` a list of distinct ids (:func:`~cogno_praxis.league.tokens.is_course`), ``levels``
    the four levels with whole numbers in range, and ``done_at`` one of them. It never raises.

    One reserved word (:data:`~cogno_praxis.league.tokens.RESERVED_COURSES`) among the courses switches the whole
    path off, and a member only sees that no code comes. ``events`` hears :data:`PATH_RESERVED` for each of those
    words, with ``scope``: give both where the configuration is loaded."""
    block = data.get("path") if isinstance(data, Mapping) else None
    if not isinstance(data, Mapping) or not isinstance(block, Mapping) or block.get("enabled") is not True:
        return None
    courses, levels, done_at = block.get("courses"), block.get("levels"), block.get("done_at")
    if events is not None and isinstance(courses, list):
        for word in RESERVED_COURSES:
            if word in courses:
                events(PATH_RESERVED, {"scope": scope, "course": word, "n": courses.count(word)})
    if (not isinstance(courses, list) or not courses or not all(is_course(course) for course in courses)
            or len(set(courses)) != len(courses)):
        return None
    if not isinstance(levels, Mapping) or set(levels) != set(LEVELS):
        return None
    rates = {level: rate for level in LEVELS if (rate := _rate(levels[level])) is not None}
    if len(rates) != len(LEVELS) or not isinstance(done_at, str) or done_at not in LEVELS:
        return None
    return CoursePath(courses=tuple(courses), levels=rates, done_at=done_at,
                      deadline_days=deadline_days(policy_from_mapping(data)),
                      entry=entry_opening_from_mapping(data))


# ── what a request names ─────────────────────────────────────────────────────────────────────────────
_WORD = re.compile(r"[a-z0-9_]+")


@dataclass(frozen=True)
class PathWords:
    """The words the members of a league use, folded (:func:`cogno_praxis.textfold.fold`), one by one.

    * ``levels``: how each level is called, and which one it is;
    * ``heads``: what a code is called («code», «voucher»). ``short_heads`` are other names for it that are
      also ordinary words, so one counts only when none of ``heads`` is there and a word it goes with follows
      it;
    * ``joins``: what may stand between that and a name («of», «the», «level»). ``stays`` are the words there
      that say something about the code itself, and are left in what remains of the message. ``opening`` are
      those of them that only the league says;
    * ``prefix``: what the id of every course begins with, before the first ``_``, or ``""``. ``common`` are
      the words of an id that do not tell one course from another;
    * ``subjects``: what a course may be called even when it is not on the path, and ``tails`` the words that
      go on with such a name;
    * ``slips``: the usual misspellings of a word of an id."""

    levels: "Mapping[str, str]"
    heads: "Collection[str]"
    joins: "Collection[str]"
    short_heads: "Mapping[str, Collection[str]]" = field(default_factory=dict)
    stays: "Collection[str]" = ()
    opening: "Collection[str]" = ()
    prefix: str = ""
    common: "Collection[str]" = ()
    subjects: "Collection[str]" = ()
    tails: "Collection[str]" = ()
    slips: "Mapping[str, Sequence[str]]" = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not set(self.levels.values()) <= set(LEVELS):
            raise ValueError("a level word names no level")
        groups = (self.levels, self.heads, self.joins, self.short_heads, *self.short_heads.values(),
                  self.stays, self.opening, self.common, self.subjects, self.tails, self.slips,
                  *self.slips.values(), (self.prefix,) if self.prefix else ())
        for group in groups:
            if isinstance(group, str) or not all(_WORD.fullmatch(word) for word in group):
                raise ValueError("the words of a path are given folded, one by one")
        if set(self.heads) & {*self.joins, *self.stays, *self.opening}:
            raise ValueError("a word for a code cannot be one that may stand after it")

    def is_off_path(self, word: str) -> bool:
        """Whether a word that is no course of the path is the name of a course all the same."""
        return self.has_prefix(word) or word in self.subjects

    def has_prefix(self, word: str) -> bool:
        return bool(self.prefix) and word.startswith(f"{self.prefix}_")


def course_names(courses: "Sequence[str]", words: PathWords) -> "dict[tuple[str, ...], str]":
    """Every way to write a course of the path, as a run of words, taken from its id: the id itself, its words
    without the prefix, and those that tell it apart. A run that two courses share names neither."""
    common = set(words.common)
    names: "dict[tuple[str, ...], Optional[str]]" = {}
    for course in courses:
        parts = [part for part in course.split("_") if part]
        whole = tuple(parts[1:] if parts[:1] == [words.prefix] else parts)
        own = tuple(part for part in parts if part not in common)
        for name in dict.fromkeys(((course,), whole, own)):
            if set(name) - common and not set(name) <= set(words.levels):
                names[name] = None if name in names else course
    return {name: course for name, course in names.items() if course is not None}


@dataclass(frozen=True)
class Citation:
    """How a message names the code it asks for. ``request`` is what it names, ``None`` when that is a course
    that is not on the path. ``rest`` is the message, folded, without the course and the level, which is what
    is left to read as «I want the code». ``only_league`` says nobody outside the league would write it: the
    whole name of a course, a course with a level, or the opening of a course. «The code of python» alone may
    be anybody's program. ``off_path`` says the course is not on the path, and no course of the path is named
    beside it."""

    request: "Optional[PathRequest]"
    rest: str = field(repr=False)
    only_league: bool = False
    off_path: bool = False


def read_citation(text: object, path: CoursePath, words: PathWords) -> Citation:
    """The level and the course that are JOINED to the word for a code in ``text``.

    Only what is joined to it counts. In «I finished the beginner, where is my code?» the level is what they
    have done and not what they ask for."""
    if not isinstance(text, str):
        return Citation(None, "")
    ws = [word for word in (part.strip("_") for part in _WORD.findall(fold(text))) if word]
    names = course_names(path.courses, words)
    longest = sorted(names, key=len, reverse=True)
    heads = [i for i, word in enumerate(ws) if word in words.heads] or [
        i for i, (word, after) in enumerate(zip(ws, ws[1:])) if after in words.short_heads.get(word, ())]
    for i in heads:
        course: "Optional[str]" = None
        level: "Optional[str]" = None
        off_path = full_name = False
        stays: "list[str]" = []        # words of the stretch that remain in ``rest``
        pending: "list[str]" = []      # joining words that have not led to a name yet
        said_opening = False
        j = i + 1
        while j < len(ws):
            word = ws[j]
            name = next((n for n in longest if tuple(ws[j:j + len(n)]) == n), None)
            if name is not None:
                full_name = full_name or (course is None and (len(name) > 1 or "_" in name[0]))
                course, j, pending = course or names[name], j + len(name), []
            elif word in words.levels:
                level, j, pending = level or words.levels[word], j + 1, []
            elif words.is_off_path(word) or (off_path and word in words.tails):
                full_name = full_name or words.has_prefix(word)
                off_path, j, pending = True, j + 1, []
            elif word in words.stays or word in words.opening:
                said_opening = said_opening or word in words.opening
                stays += [*pending, word]
                j, pending = j + 1, []
            elif word in words.joins:
                # After what is named, the prefix alone is the name of the whole and says nothing.
                if word == words.prefix and (course or level):
                    pending = []
                else:
                    pending.append(word)
                j += 1
            else:
                break
        if off_path or course or level:
            rest = " ".join([*ws[:i + 1], *stays, *pending, *ws[j:]]).replace("_", " ")
            only_league = bool((course or off_path) and (full_name or level or said_opening))
            if off_path:
                return Citation(None, rest, only_league, off_path=course is None)
            return Citation(PathRequest(course, level), rest, only_league)
    return Citation(PathRequest(), " ".join(ws).replace("_", " "))


def read_request(text: object, path: CoursePath, words: PathWords) -> "Optional[PathRequest]":
    """Which course and level a request for a code names: an empty :class:`PathRequest` when neither, and
    ``None`` when it is a course that is not on the path, or no text. Whether the message asks for a code at
    all is for the caller to say."""
    return read_citation(text, path, words).request


def resembles_path(title: str, path: CoursePath, words: PathWords, *,
                   resembles: "Callable[[str, Sequence[str]], bool]") -> bool:
    """Whether a title has a word that tells a course of the path apart, or one a slip away from it. It may be
    that course, so nobody is told that it is not. ``resembles`` is the application's rule of when a word is
    close to one of the spellings it is given."""
    own = {part for course in path.courses for part in course.split("_") if part} - set(words.common)
    spellings = [(part, *words.slips.get(part, ())) for part in sorted(own)]
    return any(resembles(word, ways) for word in fold(title).split() for ways in spellings)


# ── the step ─────────────────────────────────────────────────────────────────────────────────────────

def path_key(hero: int, course: str, level: str, round: int = 1) -> str:
    """The event of a personal opening of the path: one per hero, course, level and round."""
    return for_round(f"trilha|{hero}|{course}|{level}", round)


def _opens_course(token: LeagueToken, hero: int) -> bool:
    """Whether this is the opening of a course for ``hero``, in whatever round: a course stays open."""
    if token.kind != OPENING or token.hero != hero:
        return False
    key = path_key(hero, token.course, LEVELS[0])
    return token.event_key == key or token.event_key.startswith(f"{key}|v")


def _done(credits: "Iterable[LeagueToken]") -> "set[tuple[str, str]]":
    """Each ``(course, level)`` that was delivered whole."""
    return {(token.course, token.level) for token in credits
            if token.kind == CREDIT and token.reason == REASON_WORK and token.complete is True}


def finished_courses(path: CoursePath, credits: "Iterable[LeagueToken]",
                     exams: "Collection[str]" = ()) -> "frozenset[str]":
    """The courses of the path a member has finished: the delivery of ``path.done_at`` is whole, which is what
    a certificate says, or the course is in ``exams``, the ones whose exam was passed. It is the one
    definition of it, for opening the next course and for everything that waits for the end of the path."""
    done = _done(credits)
    return frozenset(course for course in path.courses if (course, path.done_at) in done or course in exams)


def next_step(path: CoursePath, credits: "Iterable[LeagueToken]", openings: "Iterable[LeagueToken]",
              request: "Optional[PathRequest]" = None, exams: "Collection[str]" = (), *,
              hero: int) -> PathStep:
    """Where ``hero`` is. ``credits`` are the member's (``TokenStore.of_hero``) and ``openings`` the contact's
    tokens (``TokenStore.of_contact``), of which only the path's own openings for this hero count.

    * With nothing named, it is the first level not done of the last course that is open.
    * A level alone is read in the last open course where it is open, one that is not done first.
    * A course alone is its first level not done, and with none, the next open course.
    * What is named is answered when it is open, done or not, so asking again gives the same code. When it is
      not open, the step says what is missing. A course that is not on the path is a ``ValueError``.

    A course in ``exams`` was skipped by its exam. The next one is open and its own levels are proposed no
    more, but when it is named its code is given, to who wants to study it."""
    request = request or PathRequest()
    if request.course is not None and request.course not in path.courses:
        raise ValueError("the course is not on the path")
    done = _done(credits)
    opened = {token.course for token in openings if _opens_course(token, hero)}
    courses = [course for i, course in enumerate(path.courses)
               if i == 0 or course in opened or path.courses[i - 1] in exams]

    def is_open(course: str, level: str) -> bool:
        if level == LEVELS[0]:
            return course in courses
        return (course, LEVELS[LEVELS.index(level) - 1]) in done

    def at(course: str, level: str) -> PathStep:
        if is_open(course, level):
            return PathStep(CODE, course=course, level=level)
        if course not in courses:
            before = path.courses[path.courses.index(course) - 1]
            return PathStep(NEEDS_CERTIFICATE, course=before, next=course)
        return PathStep(NEEDS_DELIVERY, course=course, level=level, previous=LEVELS[LEVELS.index(level) - 1])

    def to_do(course: str) -> "Optional[str]":
        if course in exams and course != request.course:
            return None
        return next((level for level in LEVELS if (course, level) not in done), None)

    if request.level is not None:
        if request.course is not None:
            return at(request.course, request.level)
        where = [course for course in reversed(courses) if is_open(course, request.level)]
        new = [course for course in where if (course, request.level) not in done and course not in exams]
        return at((new or where or courses[-1:])[0], request.level)

    course: "Optional[str]" = request.course or courses[-1]
    while course is not None:
        level = to_do(course)
        if level is not None:
            return at(course, level)
        after = path.after(course)
        if after is not None and after not in courses:
            return PathStep(NEEDS_CERTIFICATE, course=course, next=after)
        course = after
    # The last course is done. A certificate opens a course before the upper levels of the one before are
    # done, so the path only ends when none was left behind.
    for course in path.courses:
        level = to_do(course)
        if level is not None:
            return at(course, level)
    return PathStep(DONE)


# ── the two writes ───────────────────────────────────────────────────────────────────────────────────

async def _open(path: CoursePath, course: str, level: str, *, tokens: TokenStore, scope: str, hero: int,
                contact: str, today: date, round: int) -> "tuple[str, LeagueToken]":
    rate = path.levels[level]
    key = entry_key(hero, round) if path.is_entry(course, level) else path_key(hero, course, level, round)
    return await issue_personal(
        tokens, scope=scope, event_key=key, hero=hero, contact=contact, opened_on=today,
        days=path.deadline_days,
        opening=EntryOpening(course, level, hours=rate.hours, minutes=rate.minutes, hint_pct=rate.hint_pct))


async def step_code(path: CoursePath, step: PathStep, *, tokens: TokenStore, scope: str, hero: int,
                    contact: str, today: date, round: int = 1) -> "tuple[str, date]":
    """The code of a :data:`CODE` step and the day it is good until, for the member and for nobody else.

    ``today`` is the day in the company's zone. Asking again in the same ``round`` gives the first code with
    its first deadline. The step that is also the entry's keeps the entry's event, so it is the very code the
    member was welcomed with. ``ValueError`` for any other step, and for one of a course that is not on the
    path."""
    if step.state != CODE or step.course not in path.courses or step.level not in path.levels:
        raise ValueError("only an open step of the path has a code")
    code, token = await _open(path, step.course, step.level, tokens=tokens, scope=scope, hero=hero,
                              contact=contact, today=today, round=round)
    return code, date.fromisoformat(token.due_on or "")


async def open_next(path: CoursePath, course: str, *, tokens: TokenStore, scope: str, hero: int, contact: str,
                    today: date, exams: "Collection[str]" = (), round: int = 1) -> "Optional[str]":
    """Open the course after ``course`` and return its id, once the opening is stored. ``None``, with nothing
    written, when there is no other course or the member has not finished this one
    (:func:`finished_courses`, read from the store now). The same call again returns the same course over the
    same row. The caller answers for whose certificate, or whose exam, it was."""
    after = path.after(course)
    if after is None:
        return None
    if course not in finished_courses(path, await tokens.of_hero(scope, hero), exams):
        return None
    await _open(path, after, LEVELS[0], tokens=tokens, scope=scope, hero=hero, contact=contact, today=today,
                round=round)
    return after
