"""The tokens a league issues: the one table behind its codes and its coins, and the rules of a row.

A token is one thing the league gave: an opening, a credit, a badge, or the place of a member among those
who are asked a question. The codes a person copies are made from the stored row (:func:`opening_code_of`,
:func:`badge_code_of`), so asking twice gives the same bytes, and a member's coins are the sum of their
credits::

    from cogno_praxis.league.tokens import OPENING, InMemoryTokenStore, LeagueToken, opening_code_of

    store = InMemoryTokenStore(max_extras=2, now=clock)
    row = await store.issue(LeagueToken(
        "scope-1", OPENING, "opening-of-the-kites", group="group-1", course="kites", level="beginner",
        opened_on="2031-03-09", due_on="2031-03-19", hours=15, minutes=30))
    opening_code_of(row)                                   # "OS-..."

* **One event, one token.** ``event_key`` names the event. Issuing it again returns the first row, whatever
  day it is, and using it for another thing is refused (:func:`check_reissue`).
* **A number is a credential.** With what is printed beside it, it is enough to make the code again. It
  comes from :mod:`secrets`, two of them are compared by :func:`same_number`, and neither it nor who the
  token belongs to is in the ``repr`` or in the message of an exception.
* **Every refusal is a** :class:`TokenRefused`, before anything is written. Its message never has the value.

The application keeps the table behind :class:`TokenStore`, with the same functions deciding what a row may
be. :class:`InMemoryTokenStore` is the one for tests and for trying things out.
"""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from typing import Optional, Protocol, TypeGuard, runtime_checkable

from cogno_praxis.league.book import Credit
from cogno_praxis.league.keys import (
    EPOCH,
    LEVELS,
    TITLE_DECISION_BASE,
    BadgeKind,
    make_badge_code,
    make_opening_code,
)
from cogno_praxis.league.ports import Now
from cogno_praxis.league.records import COURSE_ID_RE, FINAL_EXAM

__all__ = [
    "OPENING", "CREDIT", "BADGE", "QUESTION_PLACE", "TOKEN_KINDS",
    "REASON_WORK", "REASON_QUESTION", "REASON_EXTRA", "REASONS", "LEAGUE_COURSE", "RESERVED_COURSES",
    "LeagueToken", "TokenRefused", "TokenStore", "InMemoryTokenStore",
    "is_course", "new_number", "same_number", "validate_token", "check_reissue", "check_extras",
    "question_place", "opening_code_of", "badge_code_of", "credit_of",
]

# ── the stored words ─────────────────────────────────────────────────────────────────────────────────
# Rows already written hold them, so the names are English and the bytes stay.

#: A level opens: for a whole class, or for one member.
OPENING = "abertura"
#: Coins for one member, for one of :data:`REASONS`.
CREDIT = "credito"
#: A badge of one member. ``value`` is its number, and it is worth no coins.
BADGE = "insignia"
#: A member's place among those a release asks a question. It is no credit and is worth no coins.
QUESTION_PLACE = "vaga"
TOKEN_KINDS = (OPENING, CREDIT, BADGE, QUESTION_PLACE)

REASON_WORK = "trabalho"
REASON_QUESTION = "pergunta"
REASON_EXTRA = "extra"
REASONS = (REASON_WORK, REASON_QUESTION, REASON_EXTRA)

#: What the league's own credits and badges have as their course, because they belong to none. The limit of
#: extra credits is a course's and does not count them, so no real course may have this id
#: (:func:`is_course`).
LEAGUE_COURSE = "liga"

# ── the widths of the codes ──────────────────────────────────────────────────────────────────────────
_NUMBER_MAX = (1 << 24) - 1
_VALUE_MAX = (1 << 14) - 1
_HERO_MAX = (1 << 30) - 1
_DAY_MAX = (1 << 15) - 1
_RATE_MAX = (1 << 10) - 1
_HINT_MAX = 100
_TRIES = 8
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


class TokenRefused(ValueError):
    """The token cannot be what it says, or its event already names another one. Nothing was written, and the
    message says which field, never its value."""


@dataclass(frozen=True)
class LeagueToken:
    """One token, as it is asked for and as it is stored. The store gives ``number``, ``coins`` and
    ``issued_at``, and what a caller puts there is ignored.

    * An opening has a ``course``, a ``level``, the day it is good until (``due_on``), and a rate: ``hours``
      is coins PER HOUR, ``minutes`` what the level is expected to take, ``hint_pct`` the discount of a hint.
      With no ``contact`` and ``hero`` 0 it is a class's, and with both it is one member's own.
    * A credit has a ``reason`` and a ``value``. For :data:`REASON_WORK` the value is the TOTAL the member
      reached in that level, and the store works out in ``coins`` what it adds. ``complete`` says the
      delivery had the whole level in it.
    * The ``opened_on`` of a question's place is the time its release was issued, not a day."""

    scope: str
    kind: str
    event_key: str = field(repr=False)
    number: int = field(default=0, repr=False)
    group: str = field(default="", repr=False)
    contact: str = field(default="", repr=False)
    hero: int = field(default=0, repr=False)
    course: str = ""
    level: str = ""
    coins: int = 0
    value: int = 0
    reason: str = ""
    opened_on: "Optional[str]" = None
    due_on: "Optional[str]" = None
    hours: int = 0
    minutes: int = 0
    hint_pct: int = 0
    issued_at: "Optional[str]" = None
    complete: bool = False


# ── one field ────────────────────────────────────────────────────────────────────────────────────────

def _is_whole(value: object, lo: int, hi: int) -> "TypeGuard[int]":
    """Whether ``value`` is an int from ``lo`` to ``hi``. A bool is not one."""
    return type(value) is int and lo <= value <= hi


def _whole(value: object, lo: int, hi: int, name: str) -> None:
    if not _is_whole(value, lo, hi):
        raise TokenRefused(f"{name} must be an int in {lo}..{hi}")


def _text(value: object, name: str) -> None:
    if not (isinstance(value, str) and value.strip()):
        raise TokenRefused(f"{name} must be a non-empty string")


def _day(value: object, name: str) -> date:
    """The day a stored ``YYYY-MM-DD`` names, when a code can carry it."""
    day = None
    if isinstance(value, str) and _DAY.fullmatch(value):
        try:
            day = date.fromisoformat(value)
        except ValueError:
            pass
    if day is None:
        raise TokenRefused(f"{name} must be a day (YYYY-MM-DD)")
    if not 0 <= (day - EPOCH).days <= _DAY_MAX:
        raise TokenRefused(f"{name} is outside the days a code can carry")
    return day


#: The two words that look like the id of a course and are none. A course called :data:`LEAGUE_COURSE` would
#: have no limit of extra credits, and one called :data:`~cogno_praxis.league.records.FINAL_EXAM` would be
#: passed by the last exam.
RESERVED_COURSES = (LEAGUE_COURSE, FINAL_EXAM)


def is_course(value: object) -> "TypeGuard[str]":
    """Whether ``value`` may be the id of a course that opens:
    :data:`~cogno_praxis.league.records.COURSE_ID_RE`, and none of :data:`RESERVED_COURSES`."""
    return (isinstance(value, str) and COURSE_ID_RE.fullmatch(value) is not None
            and value not in RESERVED_COURSES)


# ── the number ───────────────────────────────────────────────────────────────────────────────────────

def new_number() -> int:
    """A number for a token, 24 random bits that are never all zero. Whether the company already has it is for
    the store to see, and then it takes another."""
    return secrets.randbelow(_NUMBER_MAX) + 1


def same_number(one: object, other: object) -> bool:
    """Whether two numbers are the same, in a time that does not say how much of them is. What is not a
    number of a token, 0 included, is the same as nothing."""
    if not (_is_whole(one, 1, _NUMBER_MAX) and _is_whole(other, 1, _NUMBER_MAX)):
        return False
    return hmac.compare_digest(one.to_bytes(3, "big"), other.to_bytes(3, "big"))


# ── the rules both stores share ──────────────────────────────────────────────────────────────────────

def validate_token(token: LeagueToken, *, max_extras: int) -> None:
    """Refuse a token whose fields are not its kind's, before it is written.

    ``max_extras`` is how many extra credits a member may have in one level of a course. With 0 the league
    gives none, and one is refused here. How many the member already has is :func:`check_extras`."""
    _whole(max_extras, 0, _VALUE_MAX, "max_extras")
    for name in ("scope", "event_key", "course", "group"):
        _text(getattr(token, name), name)
    if token.level not in LEVELS:
        raise TokenRefused("level is not one of the levels")
    _whole(token.hours, 0, _RATE_MAX, "hours")
    _whole(token.minutes, 0, _RATE_MAX, "minutes")
    _whole(token.hint_pct, 0, _HINT_MAX, "hint_pct")
    if type(token.complete) is not bool:
        raise TokenRefused("complete must be a bool")
    if token.complete and (token.kind, token.reason) != (CREDIT, REASON_WORK):
        raise TokenRefused("only a work credit says a level is complete")
    if token.kind not in TOKEN_KINDS:
        raise TokenRefused("kind is not one of the kinds")
    if token.kind != CREDIT and token.reason != "":
        raise TokenRefused("only a credit has a reason")

    if token.kind == OPENING:
        _whole(token.hero, 0, _HERO_MAX, "hero")
        if token.hero or token.contact != "":
            _member(token)
        _whole(token.coins, 0, 0, "coins")
        _whole(token.value, 0, 0, "value")
        due = _day(token.due_on, "due_on")
        if token.opened_on and _day(token.opened_on, "opened_on") > due:
            raise TokenRefused("opened_on is after due_on")
        return

    _member(token)
    if token.due_on:
        raise TokenRefused("only an opening has a due_on")
    if token.kind == CREDIT:
        if token.reason not in REASONS:
            raise TokenRefused("reason is not one of the reasons")
        _whole(token.value, 1, _VALUE_MAX, "value")
        check_extras(token, 0, max_extras=max_extras)
        return
    _whole(token.coins, 0, 0, "coins")
    if token.kind == BADGE:
        _whole(token.value, 0, _VALUE_MAX, "value")
    else:
        _whole(token.value, 0, 0, "value")
        _text(token.opened_on, "opened_on")


def _member(token: LeagueToken) -> None:
    """One person's token says who, both by the hero and by the contact."""
    _text(token.contact, "contact")
    _whole(token.hero, 1, _HERO_MAX, "hero")


def check_extras(token: LeagueToken, held: int, *, max_extras: int) -> None:
    """Refuse one extra credit more than ``max_extras``, for who already has ``held`` in this level of this
    course. The league's own (:data:`LEAGUE_COURSE`) and every other token pass."""
    if (token.kind, token.reason) == (CREDIT, REASON_EXTRA) and token.course != LEAGUE_COURSE \
            and held >= max_extras:
        raise TokenRefused("no more extra credits in this level of this course")


#: What an event may not change. The rest may, and the first row is still the answer: a new deadline, and the
#: contact or the group, because the same member may come from another channel.
_FIXED = ("scope", "kind", "reason", "hero", "course", "level")


def check_reissue(existing: LeagueToken, asked: LeagueToken) -> None:
    """Refuse an event key that already names another token. ``existing`` is the row the key found, on a plain
    repeat and after a race alike.

    A badge belongs to a member whatever the course that gave it, so only the member and the badge count. The
    key of a work credit is the delivery, so the same one with another total is refused too."""
    fixed = ("scope", "kind", "hero", "value") if BADGE in (existing.kind, asked.kind) else _FIXED
    for name in fixed:
        if getattr(existing, name) != getattr(asked, name):
            raise TokenRefused(f"the event already has a token with another {name}")
    if existing.reason == REASON_WORK and existing.value != asked.value:
        raise TokenRefused("the work of the event already has another total")


def question_place(scope: str, *, group: str, course: str, level: str, since: str, hero: int,
                   contact: str) -> LeagueToken:
    """The token of a member's place in one release: the opening of ``level`` in ``group`` that was issued at
    ``since``. The next class of the same level is another release and starts empty."""
    return LeagueToken(scope, QUESTION_PLACE, f"vaga:{hero}:{group}:{course}:{level}:{since}", group=group,
                       contact=contact, hero=hero, course=course, level=level, opened_on=since)


# ── from a row to what is said of it ─────────────────────────────────────────────────────────────────

def opening_code_of(token: LeagueToken) -> str:
    """The ``OS-`` of a stored opening, made from the row and from nothing else: its number, its days and its
    rate. ``hero`` 0 is a whole class's code. Any other is one member's own: it goes to them in private, and
    :func:`~cogno_praxis.league.texts.room_text` refuses it in a room."""
    if token.kind != OPENING or not _is_whole(token.number, 1, _NUMBER_MAX):
        raise TokenRefused("only a stored opening has an opening code")
    return make_opening_code(
        email=None, hero=None if token.hero == 0 else token.hero, discipline_id=token.course,
        level=token.level, opened_on=_day(token.opened_on, "opened_on"), due_on=_day(token.due_on, "due_on"),
        hours=token.hours, minutes=token.minutes, hint_pct=token.hint_pct, number=token.number)


def badge_code_of(token: LeagueToken) -> str:
    """The ``BRASAO-`` of a stored badge. A value from
    :data:`~cogno_praxis.league.keys.TITLE_DECISION_BASE` up is a title or the mark of a hero, which somebody
    decided. Any other is given by a rule."""
    if token.kind != BADGE or not _is_whole(token.number, 1, _NUMBER_MAX):
        raise TokenRefused("only a stored badge has a badge code")
    kind = BadgeKind.DECISION if token.value >= TITLE_DECISION_BASE else BadgeKind.RULE
    return make_badge_code(hero=token.hero, kind=kind, value=token.value, number=token.number)


def credit_of(token: LeagueToken) -> "Optional[Credit]":
    """What the token book takes from a token, or ``None`` when there is nothing to take: only work and
    questions make new tokens, and only for a member. An amount that is not a whole number is refused, never
    booked as nothing, because an event is booked once."""
    if token.kind != CREDIT or token.reason not in (REASON_WORK, REASON_QUESTION):
        return None
    if not _is_whole(token.hero, 1, _HERO_MAX) or not token.event_key:
        return None
    if type(token.coins) is not int:
        raise TokenRefused("coins must be an int")
    return Credit(token.event_key, max(0, token.coins), token.issued_at or "")


# ── the store ────────────────────────────────────────────────────────────────────────────────────────

@runtime_checkable
class TokenStore(Protocol):
    """The tokens of every company, as the application keeps them. An outage is an exception, and never an
    empty answer. ``scope`` is always there, and one company never sees another's rows.

    A member is the ``hero``, whatever the channel, so credits, badges and totals are read by hero, and hero 0
    is nobody. The Postgres of an application has to keep what :class:`InMemoryTokenStore` keeps."""

    async def issue(self, token: LeagueToken) -> LeagueToken:
        """Store the token and return its row, or the row its event already has. The event is unique in the
        company, and so is the number. For :data:`REASON_WORK`, a total that did not grow writes nothing and
        returns the highest there is; do the read and the write under one lock of the member's level, or two
        deliveries at once are paid twice."""

    async def by_number(self, scope: str, number: int) -> "Optional[LeagueToken]":
        """The row with this number, or ``None``. The number alone proves nothing: whoever saw a code in a room
        can write another one with the same number in it, and this finds the row. Before an opening code that
        somebody brought is honoured, compare ALL of it with :func:`opening_code_of` of the row."""

    async def class_opening(self, scope: str, group: str, course: str, level: str) -> "Optional[LeagueToken]":
        """The last opening a class was given, by ``issued_at`` and then by ``number``. A member's own is
        never one."""

    async def of_contact(self, scope: str, contact: str) -> "list[LeagueToken]":
        """Everything that was given to a contact, by number."""

    async def of_hero(self, scope: str, hero: int) -> "list[LeagueToken]":
        """The credits of a member, and only the credits, by number."""

    async def badges_of(self, scope: str, hero: int) -> "list[LeagueToken]":
        """The badges of a member, by ``value``."""

    async def coin_total(self, scope: str, hero: int, *, course: "Optional[str]" = None) -> int: ...

    async def credited_work(self, scope: str, hero: int, course: str, level: str) -> int:
        """The highest total of work a member was credited in a level."""

    async def take_question_place(self, scope: str, *, group: str, course: str, level: str, since: str,
                                  hero: int, contact: str, quota: int) -> bool:
        """Whether the member may be asked in this release (:func:`question_place`): they already have a
        place, or fewer than ``quota`` members do and this call took one. Count and write under one lock of
        the release."""

    async def credits_since(self, scope: str, since: str) -> "list[LeagueToken]":
        """The credits issued at or after ``since``, the oldest first. A day is its first instant in UTC."""


def _moment(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    return moment.replace(tzinfo=timezone.utc) if moment.utcoffset() is None else moment


class InMemoryTokenStore:
    """A :class:`TokenStore` in the memory of one process. ``max_extras`` is the league's limit of extra
    credits (:func:`validate_token`), and ``now`` the clock that stamps ``issued_at``, in UTC. A question with
    no company in it is refused."""

    def __init__(self, *, max_extras: int, now: Now) -> None:
        _whole(max_extras, 0, _VALUE_MAX, "max_extras")
        self._max_extras = max_extras
        self._now = now
        self._rows: "dict[str, list[LeagueToken]]" = {}
        self._lock = asyncio.Lock()

    def _of(self, scope: str, **fields: object) -> "list[LeagueToken]":
        """The rows of one company in which each of ``fields`` has that value."""
        _text(scope, "scope")
        return [row for row in self._rows.get(scope, ())
                if all(getattr(row, name) == value for name, value in fields.items())]

    def _event(self, token: LeagueToken) -> "Optional[LeagueToken]":
        return next(iter(self._of(token.scope, event_key=token.event_key)), None)

    def _add(self, token: LeagueToken, coins: int = 0) -> LeagueToken:
        used = {row.number for row in self._of(token.scope)}
        number = next((n for n in (new_number() for _ in range(_TRIES)) if n not in used), None)
        if number is None:
            raise RuntimeError("no free number was found for the token")
        moment = self._now()
        if moment.utcoffset() is None:
            raise ValueError("the clock must know its zone")
        row = replace(token, number=number, coins=coins, issued_at=moment.astimezone(timezone.utc).isoformat())
        self._rows.setdefault(token.scope, []).append(row)
        return row

    async def issue(self, token: LeagueToken) -> LeagueToken:
        validate_token(token, max_extras=self._max_extras)
        async with self._lock:
            existing = self._event(token)
            if existing is not None:
                check_reissue(existing, token)
                return existing
            if token.kind != CREDIT:
                return self._add(token)
            held = self._of(token.scope, kind=CREDIT, reason=token.reason, hero=token.hero,
                            course=token.course, level=token.level)
            if token.reason != REASON_WORK:
                check_extras(token, len(held), max_extras=self._max_extras)
                return self._add(token, token.value)
            best = max(held, default=None, key=lambda row: row.value)
            if best is None:
                return self._add(token, token.value)
            return self._add(token, token.value - best.value) if token.value > best.value else best

    async def by_number(self, scope: str, number: int) -> "Optional[LeagueToken]":
        found = [row for row in self._of(scope) if same_number(row.number, number)]
        return found[0] if found else None

    async def class_opening(self, scope: str, group: str, course: str, level: str) -> "Optional[LeagueToken]":
        return max(self._of(scope, kind=OPENING, group=group, course=course, level=level, hero=0),
                   default=None, key=lambda row: (_moment(row.issued_at or ""), row.number))

    async def of_contact(self, scope: str, contact: str) -> "list[LeagueToken]":
        rows = self._of(scope, contact=contact)
        return sorted(rows, key=lambda row: row.number) if contact else []

    async def of_hero(self, scope: str, hero: int) -> "list[LeagueToken]":
        return sorted(self._of_member(scope, CREDIT, hero), key=lambda row: row.number)

    async def badges_of(self, scope: str, hero: int) -> "list[LeagueToken]":
        return sorted(self._of_member(scope, BADGE, hero), key=lambda row: row.value)

    async def coin_total(self, scope: str, hero: int, *, course: "Optional[str]" = None) -> int:
        return sum(row.coins for row in self._of_member(scope, CREDIT, hero)
                   if course is None or row.course == course)

    async def credited_work(self, scope: str, hero: int, course: str, level: str) -> int:
        return max((row.value for row in self._of_member(scope, CREDIT, hero)
                    if (row.reason, row.course, row.level) == (REASON_WORK, course, level)), default=0)

    async def take_question_place(self, scope: str, *, group: str, course: str, level: str, since: str,
                                  hero: int, contact: str, quota: int) -> bool:
        place = question_place(scope, group=group, course=course, level=level, since=since, hero=hero,
                               contact=contact)
        validate_token(place, max_extras=self._max_extras)
        if type(quota) is not int:
            raise TokenRefused("quota must be an int")
        async with self._lock:
            if self._event(place) is not None:
                return True
            taken = self._of(scope, kind=QUESTION_PLACE, group=group, course=course, level=level,
                             opened_on=since)
            if len({row.hero for row in taken}) >= quota:
                return False
            self._add(place)
            return True

    async def credits_since(self, scope: str, since: str) -> "list[LeagueToken]":
        try:
            start = _moment(since)
        except (TypeError, ValueError):
            raise TokenRefused("since must be an ISO time") from None
        rows = [(_moment(row.issued_at or ""), row) for row in self._of(scope, kind=CREDIT)]
        rows.sort(key=lambda pair: (pair[0], pair[1].number))
        return [row for moment, row in rows if moment >= start]

    def _of_member(self, scope: str, kind: str, hero: int) -> "list[LeagueToken]":
        """The rows of one kind of a member. Hero 0 is nobody, and nobody has none."""
        rows = self._of(scope, kind=kind, hero=hero)
        return rows if hero else []
