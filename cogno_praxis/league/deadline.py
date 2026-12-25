"""The deadline of a member: the days they have to finish the course path, as a rule.

On the way a member is told how long is left, twice, and when the time is over they are OUT: no
code is given to them until they bring their entry certificate again, which starts a new ROUND with whole
days. What they finished stays theirs::

    from cogno_praxis.league.deadline import due_step, term_config

    config = term_config(stored, defaults=OUR_TERM, limits=OUR_LIMITS)    # None: there is no deadline
    due_step(term, config, today)                                        # "warn", "alert", "return" or None

**The configuration** is the ``term`` block, read closed. The numbers are the application's: ``defaults`` is
what a key left out is worth and ``limits`` the range of each one. A key of ``limits`` the engine has no use
for is checked with the others and handed back in ``extras``::

    {"term": {"enabled": true, "warn_day": 12, "alert_day": 21, "return_day": 28, "hour": 9,
              "room_message": false}}

**A date that cannot be read is said**, with :class:`TermUnreadable`. It is never «nothing is due», nor «they
are out».

Everything is pure but :class:`TermPort`, the two reads and the one write of a conversation.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import entry_enabled
from cogno_praxis.league.path import CoursePath, course_path, finished_courses
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import TERM_ALERT, TERM_RETURN, TERM_WARN, Term
from cogno_praxis.league.stores import MembersStore
from cogno_praxis.league.tokens import LeagueToken

__all__ = [
    "OUT_OF_ORDER", "TERM_STEP", "TermConfig", "TermUnreadable", "TermPort",
    "term_config", "written_block", "term_change", "term_limits",
    "is_out", "days_in", "term_end", "due_step", "courses_left",
]

#: Why a change is refused when the days would not come one after the other.
OUT_OF_ORDER = "term_days_out_of_order"
#: What :data:`~cogno_praxis.league.ports.Events` hears when a member starts a new round.
TERM_STEP = "term_step"

#: The whole numbers of the block the engine reads. Each one is the field of :class:`TermConfig` with its
#: name.
_NUMBERS = ("warn_day", "alert_day", "return_day", "hour")
_SWITCH = "room_message"


@dataclass(frozen=True)
class TermConfig:
    """The deadline of a league: the day of each step, counted from the start of the round, the hour of the
    day the notices start at, and whether the room hears of them. ``extras`` are the other numbers of the
    block."""

    warn_day: int
    alert_day: int
    return_day: int
    hour: int
    room_message: bool = False
    extras: "Mapping[str, int]" = field(default_factory=dict)

    def _in_order(self) -> bool:
        return self.warn_day < self.alert_day < self.return_day


Limits = Mapping[str, tuple[int, int]]


def term_limits(limits: Limits) -> "dict[str, list[int]]":
    """The range of each number of the ``term`` block, for a form."""
    return {key: list(_range(limits, key)) for key in _keys(limits)}


def _keys(limits: Limits) -> "tuple[str, ...]":
    """The numbers of the block. The application says the range of each one the engine reads."""
    missing = [key for key in _NUMBERS if key not in limits]
    if missing or "enabled" in limits or _SWITCH in limits:
        raise ValueError("limits has the range of each number of the term block, and of numbers alone")
    return tuple(limits)


def _range(limits: Limits, key: str) -> "tuple[int, int]":
    lo, hi = limits[key]
    return lo, hi


def _over(config: TermConfig, numbers: "Mapping[str, int]", **more: Any) -> TermConfig:
    """``config`` with each of ``numbers`` where it belongs."""
    more |= {key: value for key, value in numbers.items() if key in _NUMBERS}
    extras = {key: value for key, value in numbers.items() if key not in _NUMBERS}
    return replace(config, extras={**config.extras, **extras}, **more)


def written_block(block: object, *, defaults: TermConfig, limits: Limits) -> "Optional[TermConfig]":
    """The deadline a stored ``term`` block writes down over ``defaults``, switched on or not. ``None`` when a
    key is malformed or out of its range, or when the days are not in order. A number is an int: ``"15:30"``
    is not an hour of the block, and neither is ``15.5``, so no reading ever drops the minutes of one."""
    block = block if isinstance(block, Mapping) else {}
    numbers: "dict[str, int]" = {}
    for key in _keys(limits):
        if key in block:
            value, (lo, hi) = block[key], _range(limits, key)
            if type(value) is not int or not lo <= value <= hi:     # a bool is an int subclass
                return None
            numbers[key] = value
    in_room = block.get(_SWITCH, defaults.room_message)
    if not isinstance(in_room, bool):
        return None
    config = _over(defaults, numbers, room_message=in_room)
    return config if config._in_order() else None


def term_config(data: object, *, defaults: TermConfig, limits: Limits) -> "Optional[TermConfig]":
    """The ``term`` block of a league's configuration, or ``None`` when there is no deadline. There is none
    either without a course path, which says what there is to finish, or with the entry off, because the
    certificate is the only way back.

    ``enabled`` must be the boolean ``True``, and a block :func:`written_block` cannot read is off whole."""
    block = data.get("term") if isinstance(data, Mapping) else None
    if (not isinstance(block, Mapping) or block.get("enabled") is not True
            or course_path(data) is None or not entry_enabled(data)):
        return None
    return written_block(block, defaults=defaults, limits=limits)


def term_change(change: object, block: object, *, defaults: TermConfig, limits: Limits) -> "dict[str, Any]":
    """``change`` as it may be written over the stored ``block``. A number out of its range is held at the
    limit. A ``ValueError`` with a closed word for the rest: ``unknown_field``, ``bad_value`` or
    :data:`OUT_OF_ORDER`."""
    keys = _keys(limits)
    if not isinstance(change, Mapping) or any(key not in ("enabled", _SWITCH, *keys) for key in change):
        raise ValueError("unknown_field")
    out: "dict[str, Any]" = {}
    for key, value in change.items():
        if type(value) is not (int if key in keys else bool):
            raise ValueError("bad_value")
        if key in keys:
            lo, hi = _range(limits, key)
            value = min(max(value, lo), hi)
        out[key] = value
    before = written_block(block, defaults=defaults, limits=limits) or defaults
    if not _over(before, {key: value for key, value in out.items() if key in keys})._in_order():
        raise ValueError(OUT_OF_ORDER)
    return out


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────
_INSTANT = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ].*)?", re.ASCII | re.DOTALL)


class TermUnreadable(ValueError):
    """A stored date of a member's deadline is there and cannot be read. Nobody can say what is due."""


def _day(instant: "Optional[str]") -> "Optional[date]":
    """The day written in a stored instant, which is the company's because the store was given the time in its
    zone. ``None`` when the thing has not happened."""
    if instant is None or instant == "":
        return None
    found = _INSTANT.fullmatch(instant) if isinstance(instant, str) else None
    try:
        return date.fromisoformat(found[1] if found else "")
    except ValueError:
        raise TermUnreadable("a stored date of the term cannot be read") from None


def is_out(term: Term) -> bool:
    """Whether the time of this round is over and no other has started."""
    return term.out_at is not None


def days_in(term: Term, today: date) -> "Optional[int]":
    """The days since this round started, or ``None`` when it has no start: nobody's deadline is running."""
    started = _day(term.started_at)
    return (today - started).days if started is not None else None


def term_end(term: Term, config: TermConfig, *, alerted: "Optional[date]" = None) -> "Optional[date]":
    """The day this round ends, or ``None`` when it has no start. After the alert it is never sooner than the
    days the league itself puts between the two, so an alert that went out late moves the end with it and
    nobody is out without the notice they were promised. ``alerted`` is the day of an alert that is about
    to go out."""
    started = _day(term.started_at)
    if started is None:
        return None
    end = started + timedelta(days=config.return_day)
    alerted = alerted or _day(term.alerted_at)
    if alerted is None:
        return end
    return max(end, alerted + timedelta(days=config.return_day - config.alert_day))


def due_step(term: Term, config: TermConfig, today: date) -> "Optional[str]":
    """The step (:data:`~cogno_praxis.league.records.TERM_MARKS`) this member's clock has reached and that
    they did not get yet, or ``None``. It is one at a time: a warning whose days have passed is not given
    after the alert, and nobody is out before they were alerted. Somebody who finished the path has no clock,
    which is for :func:`courses_left` to say."""
    if is_out(term):
        return None
    days = days_in(term, today)
    if days is None:
        return None
    if term.alerted_at is None:
        if days >= config.alert_day:
            return TERM_ALERT
        return TERM_WARN if days >= config.warn_day and term.warned_at is None else None
    end = term_end(term, config)
    return TERM_RETURN if end is not None and today >= end else None


def courses_left(path: CoursePath, credits: "Iterable[LeagueToken]",
                 exams: "Collection[str]" = ()) -> "tuple[str, ...]":
    """The courses a member has not finished (:func:`~cogno_praxis.league.path.finished_courses`), in the
    order of the path. With none left the clock is stopped."""
    finished = finished_courses(path, credits, exams)
    return tuple(course for course in path.courses if course not in finished)


# ── what a conversation asks ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TermPort:
    """The deadline of one company, for whatever hands out a code. It exists only when there is a deadline,
    and it raises what the store raises: one who cannot tell never gives a code."""

    scope: str
    members: MembersStore = field(repr=False)
    events: "Optional[Events]" = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (isinstance(self.scope, str) and self.scope.strip()):
            raise ValueError("a deadline belongs to a company")

    async def read(self, hero: int) -> Term:
        """The round this hero is in. One the league has no record of is in the first, with no clock."""
        return await self.members.term_of(self.scope, hero) or Term()

    async def reopen(self, hero: int, *, now: datetime) -> Term:
        """The owner of the entry certificate brought it back: if they are out, a new round starts at ``now``,
        which is the time in the company's zone and is stored whole. For anybody else nothing is written. Of
        two messages at once, one starts the round and both read it."""
        if now.utcoffset() is None:
            raise ValueError("now must know its zone")
        term = await self.read(hero)
        if not is_out(term):
            return term
        if await self.members.new_round(self.scope, hero, round=term.round, at=now.isoformat()) \
                and self.events is not None:
            self.events(TERM_STEP, {"scope": self.scope, "step": "reopen", "result": "ok", "n": 1})
        return await self.read(hero)
