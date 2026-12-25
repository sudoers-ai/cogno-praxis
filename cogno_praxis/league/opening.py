"""Open the levels of a course for a class: the plan, the tokens and the codes.

:func:`plan_openings` checks a request and writes nothing, so it is also what a dry run shows.
:func:`open_class` issues one token per level and returns the codes to who asked::

    from cogno_praxis.league.opening import LevelRequest, open_class

    issued = await open_class(
        store, scope="scope-1", group="group-1", course="kites", today=today, refused=(),
        levels={"beginner": LevelRequest("2031-04-20", hours=15, minutes=0, hint_pct=0)})

* **Asking again gives the same codes, byte for byte.** The event key has the group, the course, the level,
  the deadline and the whole rate, minutes included, and the code is made from the stored row, so a repeat on
  another day still opens on the first one. Another deadline, or another rate, is another opening.
* **An opening that a newer one replaced is not given out again.** The class would be told an old deadline, so
  that level is refused with :class:`OpeningOutdated`, and the others of the same request stand.
* **A failure half way is said**, with :class:`OpeningPartial`: the levels before it are stored, and asking
  again finishes the rest.

``hours`` is coins per hour, the rate of :func:`cogno_praxis.league.coins.coin_value`, and not a time. The
first level is paid by the hour alone, so its minutes and its hint are 0.

Nothing here sends a message or writes a log. The codes go to who asked for them, and what is raised names a
level or a field, never a code, a group or what a store said.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from cogno_praxis.league.keys import EPOCH, LEVELS
from cogno_praxis.league.tokens import (
    OPENING,
    LeagueToken,
    TokenStore,
    check_reissue,
    is_course,
    opening_code_of,
    same_number,
)

__all__ = [
    "OpeningRefused", "OpeningOutdated", "OpeningPartial",
    "LevelRequest", "LevelPlan", "OpeningPlan", "IssuedOpening", "LevelChange",
    "plan_openings", "opening_key", "open_class",
]

_RATE_MAX = (1 << 10) - 1
_HINT_MAX = 100
_DAY_MAX = (1 << 15) - 1


@dataclass(frozen=True)
class LevelRequest:
    """What is asked for one level: the last day (``YYYY-MM-DD``), the coins per hour, the minutes it is
    expected to take and the discount of a hint, in percent."""

    due_on: str
    hours: int
    minutes: int
    hint_pct: int


@dataclass(frozen=True)
class LevelPlan:
    """One level of a plan, checked."""

    level: str
    due_on: date
    hours: int
    minutes: int
    hint_pct: int


@dataclass(frozen=True)
class OpeningPlan:
    """A checked request, before anything is written. ``levels`` are in the order of
    :data:`~cogno_praxis.league.keys.LEVELS`."""

    scope: str
    group: str = field(repr=False)
    course: str
    opened_on: date
    levels: "tuple[LevelPlan, ...]"


@dataclass(frozen=True)
class IssuedOpening:
    """One level that is open: until when, and the number and the code of its token."""

    level: str
    due_on: date
    number: int = field(repr=False)
    code: str = field(repr=False)


@dataclass(frozen=True)
class LevelChange:
    """One field in which the opening that stands differs from the one that was asked for: ``due_on``,
    ``hours``, ``minutes`` or ``hint_pct``. A deadline is ``YYYY-MM-DD`` in both."""

    name: str
    current: "str | int | None"
    asked: "str | int"


class OpeningRefused(ValueError):
    """The request was refused, and nothing was written."""


class OpeningOutdated(Exception):
    """A newer opening replaced one that was asked for again. ``outdated`` has each of those levels and what
    is different in the one that stands, and ``issued`` the levels of the same request that are open, and
    stored."""

    def __init__(self, issued: "Sequence[IssuedOpening]",
                 outdated: "Sequence[tuple[str, tuple[LevelChange, ...]]]") -> None:
        super().__init__("outdated: " + ", ".join(level for level, _changes in outdated))
        self.issued = tuple(issued)
        self.outdated = tuple(outdated)


class OpeningPartial(Exception):
    """The store failed at ``level``. ``issued`` are the levels before it, which are stored, and ``error`` is
    the class of the failure, without its message."""

    def __init__(self, issued: "Sequence[IssuedOpening]", level: str, error: str) -> None:
        super().__init__(f"{error}: {level}")
        self.issued = tuple(issued)
        self.level = level
        self.error = error


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────

def _text(value: object, name: str) -> str:
    if not (isinstance(value, str) and value.strip()):
        raise OpeningRefused(f"{name} must be a non-empty string")
    return value.strip()


def _whole(value: object, hi: int, name: str, level: str) -> int:
    if type(value) is not int or not 0 <= value <= hi:     # a bool is an int subclass, and is not a number
        raise OpeningRefused(f"{name} of {level} must be an int in 0..{hi}")
    return value


def _level(level: str, asked: LevelRequest, today: date) -> LevelPlan:
    hours = _whole(asked.hours, _RATE_MAX, "hours", level)
    minutes = _whole(asked.minutes, _RATE_MAX, "minutes", level)
    hint_pct = _whole(asked.hint_pct, _HINT_MAX, "hint_pct", level)
    if level == LEVELS[0] and (minutes or hint_pct):
        raise OpeningRefused(f"{level} is paid by the hour alone: its minutes and its hint_pct are 0")
    try:
        due_on = date.fromisoformat(asked.due_on)
    except (TypeError, ValueError):
        raise OpeningRefused(f"due_on of {level} must be a day (YYYY-MM-DD)") from None
    if due_on < today:
        raise OpeningRefused(f"due_on of {level} is in the past")
    if not 0 <= (due_on - EPOCH).days <= _DAY_MAX:
        raise OpeningRefused(f"due_on of {level} is outside the days a code can carry")
    return LevelPlan(level, due_on, hours, minutes, hint_pct)


def plan_openings(*, scope: str, group: str, course: str, levels: "Mapping[str, LevelRequest]", today: date,
                  refused: "Collection[str]") -> OpeningPlan:
    """Check a request and return its plan. :class:`OpeningRefused` at the first thing that is wrong.

    ``today`` is the day in the company's zone, so a class that opens late in the evening may still close on
    that day. ``refused`` are the courses the application does not open, for a reason only it knows."""
    scope, group, course = _text(scope, "scope"), _text(group, "group"), _text(course, "course")
    if course in refused:
        raise OpeningRefused("the course is one that does not open")
    if not is_course(course):
        raise OpeningRefused("course is not the id of a course")
    if not isinstance(today, date) or isinstance(today, datetime):
        raise OpeningRefused("today must be a day")
    if not levels:
        raise OpeningRefused("no level was asked for")
    if not set(levels) <= set(LEVELS):
        raise OpeningRefused("a level is not one of the levels")
    return OpeningPlan(scope, group, course, today,
                       tuple(_level(level, levels[level], today) for level in LEVELS if level in levels))


def opening_key(plan: OpeningPlan, level: LevelPlan) -> str:
    """The event of one level of a plan. Everything the class is told is in it, so any change is another
    one."""
    return (f"abertura|{plan.group}|{plan.course}|{level.level}|{level.due_on.isoformat()}"
            f"|{level.hours}|{level.minutes}|{level.hint_pct}")


# ── the tokens ───────────────────────────────────────────────────────────────────────────────────────

def _changes(asked: LevelPlan, current: LeagueToken) -> "tuple[LevelChange, ...]":
    pairs = (("due_on", current.due_on, asked.due_on.isoformat()), ("hours", current.hours, asked.hours),
             ("minutes", current.minutes, asked.minutes), ("hint_pct", current.hint_pct, asked.hint_pct))
    return tuple(LevelChange(name, now, then) for name, now, then in pairs if now != then)


async def open_class(tokens: TokenStore, *, scope: str, group: str, course: str,
                     levels: "Mapping[str, LevelRequest]", today: date,
                     refused: "Collection[str]") -> "list[IssuedOpening]":
    """Open the levels of ``course`` for the class of ``group``, and return each one with its code. The
    request is :func:`plan_openings`'s, and is refused whole before anything is written.
    :class:`OpeningOutdated` and :class:`OpeningPartial` carry what was opened before them."""
    plan = plan_openings(scope=scope, group=group, course=course, levels=levels, today=today, refused=refused)
    issued: "list[IssuedOpening]" = []
    outdated: "list[tuple[str, tuple[LevelChange, ...]]]" = []
    for level in plan.levels:
        try:
            asked = LeagueToken(
                plan.scope, OPENING, opening_key(plan, level), group=plan.group, course=plan.course,
                level=level.level, opened_on=plan.opened_on.isoformat(), due_on=level.due_on.isoformat(),
                hours=level.hours, minutes=level.minutes, hint_pct=level.hint_pct)
            row = await tokens.issue(asked)
            check_reissue(row, asked)
            current = await tokens.class_opening(plan.scope, plan.group, plan.course, level.level)
            if current is None:
                raise LookupError
            code = opening_code_of(row)
        except Exception as exc:
            # The message of a store may have its address in it, so only the class goes on.
            raise OpeningPartial(issued, level.level, type(exc).__name__) from None
        if same_number(current.number, row.number):
            issued.append(IssuedOpening(level.level, level.due_on, row.number, code))
        else:
            outdated.append((level.level, _changes(level, current)))
    if outdated:
        raise OpeningOutdated(issued, outdated)
    return issued
