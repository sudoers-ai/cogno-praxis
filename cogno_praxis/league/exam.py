"""An exam in a private chat: its rules, one person's record of it, the clock and the score. Pure.

An exam is a list of questions asked one at a time, each with its own time. There are two kinds:
:data:`RELEASE` lets a member skip a course they already master, and :data:`EXIT` closes the path.
Both follow the same rules, and the caller writes them all down in an :class:`ExamConfig`: how many
questions, the pass mark, the weights, the times and the waits. The library has no default for any.

One person's record of one exam is an :class:`ExamSheet`. Every step takes a sheet and returns a new
one, so there is nothing to roll back; :func:`to_json` and :func:`from_json` are its stored form::

    OFFERED -> RULES -> ASKING <-> BETWEEN -> GRADING -> PASSED | FAILED | UNGRADED
                 ^                                          |        |
                 +------------- after the wait -------------+        +-> the exits of GRADING

* The clock is the ARRIVAL time of a message, handed in by the caller. An empty answer, or one past
  the limit and its tolerance, is worth 0.
* Hand every time in **UTC**. Python compares and adds two times of the same ``ZoneInfo`` by the clock on
  the wall, so on the night that clock goes back an answer given three minutes after its question can
  read as sent before it, and a limit can move by an hour.
* The score is the fraction of criteria met, weighted by level and compared with the pass mark as an
  exact number. No float decides an exam.
* A verdict that is absent, short or not made of booleans leaves the sheet :data:`UNGRADED`: it is
  neither a pass nor a fail, the answers stay and no attempt is spent.

The module has no questions, no criteria and no answers to compare with: the caller draws the
questions and hands back verdicts. See ``docs/LEAGUE.md`` for an example.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Any, Optional, Protocol

from cogno_praxis.league.keys import LEVELS

__all__ = [
    "RELEASE", "EXIT", "KINDS",
    "EXAM_LEVELS", "JUNIOR", "MID", "SENIOR",
    "EASY", "MEDIUM", "HARD", "DIFFICULTIES",
    "OFFERED", "RULES", "ASKING", "BETWEEN", "GRADING", "PASSED", "FAILED", "UNGRADED", "STATES",
    "UNREADABLE",
    "BEFORE", "ON_TIME", "LATE", "ABANDONED",
    "InvalidTransition", "UnreadableSheet",
    "ExamConfig", "exam_config", "exam_limits", "written_block", "exam_change",
    "DrawnQuestion", "Item", "Answer", "ExamSheet",
    "opens_at", "may_try", "offer", "show_rules", "release_attempt", "start", "limit", "situation",
    "answer", "pause", "resume", "interrupt", "annul",
    "to_grade", "score", "grade", "Missing", "what_was_missing",
    "PASSED_AT_KEY", "has_passed", "to_json", "from_json",
]

#: The two kinds of exam, as they are stored.
RELEASE = "release"
EXIT = "exit"
KINDS = (RELEASE, EXIT)
#: The levels an exam asks about: every level but the first, which is always walked.
EXAM_LEVELS = LEVELS[1:]
JUNIOR, MID, SENIOR = EXAM_LEVELS
EASY, MEDIUM, HARD = DIFFICULTIES = ("easy", "medium", "hard")
# The states of a sheet, as they are stored.
OFFERED = "offered"
RULES = "rules"
ASKING = "asking"
BETWEEN = "between"
GRADING = "grading"
PASSED = "passed"
FAILED = "failed"
UNGRADED = "ungraded"
STATES = (OFFERED, RULES, ASKING, BETWEEN, GRADING, PASSED, FAILED, UNGRADED)
#: What a listing shows for a record :func:`from_json` refuses. It is not a state and is never stored.
UNREADABLE = "unreadable"
# Where a message falls against the open question (:func:`situation`): before it was asked, in time,
# late (it is the answer, worth 0), or so late that the question closes and the message is ordinary
# conversation.
BEFORE = "before"
ON_TIME = "on_time"
LATE = "late"
ABANDONED = "abandoned"


class InvalidTransition(Exception):
    """A step the sheet's state does not admit. It carries closed words only."""

    def __init__(self, action: str, state: "Optional[str]") -> None:
        super().__init__(f"{action}:{state}")
        self.action, self.state = action, state


class UnreadableSheet(Exception):
    """A stored record that cannot be read. It is not «no record»: taken as absent, it would give back
    the attempts already spent. It carries nothing of the record."""


@dataclass(frozen=True, kw_only=True)
class ExamConfig:
    """The rules of a league's exams: which kinds are on, the pass mark in percent, the weight and the
    minutes of each level, the hours to wait between attempts, the attempts of a round and the days of
    rest after it.

    ``composition`` is what an exam is made of, in the order it is asked: ``(level, difficulty)`` per
    question, and so also how many questions there are. ``tolerance`` is how long after its limit an answer
    still counts. Past its limit by more than ``abandoned_after``, a question is closed and the message is
    not its answer.

    Both kinds are off until they are switched on. Nothing else has a default: a rule of an exam is the
    league's to decide. The caller builds one of these with its own rules, and :func:`exam_config` lays the
    stored block over it."""

    release: bool = False
    exit: bool = False
    pass_pct: int
    weights: "Mapping[str, int]"
    minutes: "Mapping[str, int]"
    retry_hours: int
    attempts: int
    cooldown_days: int
    composition: "tuple[tuple[str, str], ...]"
    tolerance: timedelta
    abandoned_after: timedelta

    def is_open(self, kind: str) -> bool:
        """Whether this kind of exam is on."""
        return {RELEASE: self.release, EXIT: self.exit}.get(kind, False)


def _whole(value: object, lo: int, hi: int) -> bool:
    """Whether ``value`` is an int within the range. A bool is not one."""
    return type(value) is int and lo <= value <= hi


#: The whole-number keys of the ``exam`` block: the field each one fills, and its range.
_NUMBERS = {"pass_pct": ("pass_pct", 1, 100), "retry_hours": ("retry_hours", 1, 720),
            "attempts": ("attempts", 1, 10), "cooldown_days": ("cooldown_days", 1, 365)}
#: The keys that carry one whole number per level.
_PER_LEVEL = {"weights": ("weights", 1, 100), "minutes": ("minutes", 1, 60)}
#: The switch of each kind, off when it is left out.
_SWITCHES = {"release": "release", "exit": "exit"}


def exam_config(data: object, *, has_path: bool, defaults: ExamConfig) -> "Optional[ExamConfig]":
    """The ``exam`` block of a league's configuration, or ``None`` when exams are off. ``has_path`` is
    whether the league has a course path at all: without one there is no exam.

    ``enabled`` must be the boolean ``True``. A number left out takes its value of ``defaults``, and a
    switch left out is off whatever ``defaults`` says. A key that is present and malformed, or out of its
    range, turns the whole block off, so an exam never runs under a rule nobody wrote. ``composition``,
    ``tolerance`` and ``abandoned_after`` are not keys of the block and always come from ``defaults``."""
    block = data.get("exam") if isinstance(data, Mapping) else None
    if not has_path or not isinstance(block, Mapping) or block.get("enabled") is not True:
        return None
    fields: "dict[str, Any]" = dict.fromkeys(_SWITCHES.values(), False)
    for key, name in _SWITCHES.items():
        if key in block:
            if not isinstance(block[key], bool):
                return None
            fields[name] = block[key]
    for key, (name, lo, hi) in _NUMBERS.items():
        if key in block:
            if not _whole(block[key], lo, hi):
                return None
            fields[name] = block[key]
    for key, (name, lo, hi) in _PER_LEVEL.items():
        if key in block:
            value = block[key]
            if (not isinstance(value, Mapping) or set(value) != set(EXAM_LEVELS)
                    or not all(_whole(v, lo, hi) for v in value.values())):
                return None
            fields[name] = dict(value)
    return replace(defaults, **fields)


def exam_limits() -> "dict[str, list[int]]":
    """The range of each number of the ``exam`` block, for a form."""
    return {key: [lo, hi] for key, (_name, lo, hi) in (*_NUMBERS.items(), *_PER_LEVEL.items())}


def written_block(block: object, *, defaults: ExamConfig) -> "Optional[ExamConfig]":
    """The rules an ``exam`` block writes down over ``defaults``, switched on or not; ``None`` when it is
    malformed."""
    return exam_config({"exam": {**(block if isinstance(block, Mapping) else {}), "enabled": True}},
                       has_path=True, defaults=defaults)


def exam_change(change: object, block: object, *, defaults: ExamConfig) -> "dict[str, Any]":
    """``change`` as it may be written over the stored ``block``.

    A number out of its range is held at the limit, and the levels a change leaves out are filled in from
    the block over ``defaults``. The block is read whole or not at all. A ``ValueError`` with
    ``unknown_field`` or ``bad_value`` for the rest."""
    if not isinstance(change, Mapping) or any(
            k not in ("enabled", *_SWITCHES, *_NUMBERS, *_PER_LEVEL) for k in change):
        raise ValueError("unknown_field")
    written = written_block(block, defaults=defaults) or defaults
    out: "dict[str, Any]" = {}
    for key, value in change.items():
        if key in _NUMBERS:
            if type(value) is not int:
                raise ValueError("bad_value")
            _name, lo, hi = _NUMBERS[key]
            out[key] = min(max(value, lo), hi)
        elif key in _PER_LEVEL:
            name, lo, hi = _PER_LEVEL[key]
            if not isinstance(value, Mapping) or any(
                    n not in EXAM_LEVELS or type(v) is not int for n, v in value.items()):
                raise ValueError("bad_value")
            out[key] = {**getattr(written, name),
                        **{n: min(max(v, lo), hi) for n, v in value.items()}}
        elif isinstance(value, bool):
            out[key] = value
        else:
            raise ValueError("bad_value")
    return out


class DrawnQuestion(Protocol):
    """What :func:`start` reads of a drawn question."""

    @property
    def id(self) -> str: ...
    @property
    def level(self) -> str: ...
    @property
    def open(self) -> bool: ...


@dataclass(frozen=True)
class Item:
    """One question of the current attempt. ``open`` is one answered in the person's own words."""

    id: str
    level: str
    open: bool


@dataclass(frozen=True)
class Answer:
    """The answer to one question, worth ``met`` of ``of`` criteria. ``met`` is ``None`` while an open
    answer has not been read, and only then is ``text`` kept. ``spoken`` says it came as audio."""

    met: "Optional[int]"
    of: int = 1
    text: "Optional[str]" = field(default=None, repr=False)
    spoken: bool = False


_ZERO = Answer(met=0)


@dataclass(frozen=True)
class ExamSheet:
    """One person's record of ONE exam. The fields have the names of the stored form.

    ``round`` counts the rounds started before this one, each of ``ExamConfig.attempts`` attempts, and
    ``used`` the attempts spent in it. ``seen`` has every question the person was ever shown, the oldest
    first, and ``round_seen`` those of this round. ``asked_at`` is when the open question was asked.
    ``paused`` says the person asked to go on later, ``closed_at`` when the last attempt was graded (the
    wait counts from it) and ``score`` is the last score, as shown. ``unread`` is how many times whoever keeps
    the record had this attempt read and got no grade. No function here changes it, and the stored form has it
    only when it is above 0."""

    state: str
    round: int = 0
    used: int = 0
    seen: "tuple[str, ...]" = ()
    round_seen: "tuple[str, ...]" = ()
    items: "tuple[Item, ...]" = ()
    answers: "tuple[Answer, ...]" = ()
    asked_at: "Optional[datetime]" = None
    paused: bool = False
    closed_at: "Optional[datetime]" = None
    passed_at: "Optional[datetime]" = None
    score: "Optional[int]" = None
    unread: int = 0

    @property
    def attempt(self) -> int:
        """The current attempt of this round, from 1."""
        return self.used + (0 if self.state in (PASSED, FAILED) else 1)

    @property
    def number(self) -> int:
        """The open question's number, from 1; 0 when none is open."""
        return len(self.answers) + 1 if self.state == ASKING else 0

    @property
    def item(self) -> "Optional[Item]":
        """The open question, or ``None``."""
        return self.items[len(self.answers)] if self.state == ASKING else None


def _aware(moment: datetime) -> datetime:
    """``moment``, refused when it has no time zone."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("naive datetime")
    return moment


def opens_at(sheet: "Optional[ExamSheet]", config: ExamConfig) -> "Optional[datetime]":
    """When the next attempt opens after a failed one, or ``None`` when there is no wait. The last attempt
    of a round is followed by the long rest and any other by the short one."""
    if sheet is None or sheet.closed_at is None or sheet.state not in (FAILED, OFFERED):
        return None
    wait = (timedelta(days=config.cooldown_days) if sheet.used >= config.attempts
            else timedelta(hours=config.retry_hours))
    return sheet.closed_at + wait


def may_try(sheet: "Optional[ExamSheet]", config: ExamConfig, now: datetime) -> bool:
    """Whether a new attempt may be offered, or its rules shown, now. ``False`` for an attempt under way
    and for an exam already passed."""
    if sheet is not None and sheet.state not in (OFFERED, RULES, FAILED):
        return False
    when = opens_at(sheet, config)
    return when is None or _aware(now) >= when


def offer(sheet: "Optional[ExamSheet]", config: ExamConfig, now: datetime) -> ExamSheet:
    """The exam was offered to the person."""
    if not may_try(sheet, config, now):
        raise InvalidTransition("offer", sheet.state if sheet else None)
    return ExamSheet(state=OFFERED) if sheet is None else replace(sheet, state=OFFERED)


def show_rules(sheet: "Optional[ExamSheet]", config: ExamConfig, now: datetime) -> ExamSheet:
    """The person chose the exam and is told its rules. After the long rest a new round starts here: the
    attempts are whole again and the questions of the last round may come back."""
    if not may_try(sheet, config, now):
        raise InvalidTransition("rules", sheet.state if sheet else None)
    if sheet is None:
        return ExamSheet(state=RULES)
    if sheet.used >= config.attempts:
        sheet = replace(sheet, round=sheet.round + 1, used=0, round_seen=())
    return replace(sheet, state=RULES, closed_at=None)


def release_attempt(sheet: "Optional[ExamSheet]", config: ExamConfig, now: datetime) -> ExamSheet:
    """The team ends the wait after a failed attempt, and changes nothing else."""
    if sheet is None or sheet.state not in (FAILED, OFFERED) or may_try(sheet, config, now):
        raise InvalidTransition("release", sheet.state if sheet else None)
    return replace(sheet, state=OFFERED, closed_at=None)


def start(sheet: ExamSheet, config: ExamConfig, questions: "Iterable[DrawnQuestion]",
          now: datetime) -> ExamSheet:
    """The exam starts: ``questions`` is the draw, in the order of ``config.composition``, and the first one
    is asked at ``now``. A draw that does not match, or an empty one, raises ``ValueError``."""
    if sheet.state != RULES:
        raise InvalidTransition("start", sheet.state)
    items = tuple(Item(id=p.id, level=p.level, open=p.open) for p in questions)
    if (not items or [i.level for i in items] != [level for level, _ in config.composition]
            or len({i.id for i in items}) != len(items)):
        raise ValueError("draw does not match the exam")
    return _ask(replace(sheet, items=items, answers=(), score=None), now)


def _ask(sheet: ExamSheet, now: datetime) -> ExamSheet:
    """Open the next question. It counts as seen from now, when it is shown, and not from the draw."""
    qid = sheet.items[len(sheet.answers)].id
    return replace(sheet, state=ASKING, asked_at=_aware(now), paused=False,
                   seen=(*(v for v in sheet.seen if v != qid), qid),
                   round_seen=(*(v for v in sheet.round_seen if v != qid), qid))


def limit(sheet: ExamSheet, config: ExamConfig) -> datetime:
    """When the open question's time ends, as the person is told, without the tolerance."""
    item = sheet.item
    if item is None or sheet.asked_at is None:
        raise InvalidTransition("limit", sheet.state)
    return sheet.asked_at + timedelta(minutes=config.minutes[item.level])


def situation(sheet: ExamSheet, config: ExamConfig, arrival: datetime) -> str:
    """Where a message that arrived at ``arrival`` falls: :data:`BEFORE`, :data:`ON_TIME`, :data:`LATE` or
    :data:`ABANDONED`."""
    end = limit(sheet, config)
    if sheet.asked_at is not None and _aware(arrival) < sheet.asked_at:
        return BEFORE
    if arrival <= end + config.tolerance:
        return ON_TIME
    return LATE if arrival <= end + config.abandoned_after else ABANDONED


def answer(sheet: ExamSheet, config: ExamConfig, arrival: datetime, text: str, *,
           correct: "Optional[bool]" = None, spoken: bool = False) -> "tuple[ExamSheet, str]":
    """Take a message as the answer to the open question. Returns the new sheet and the
    :func:`situation`, which says whether the message WAS the answer.

    ``correct`` must be given for a question with options: whether the letter is the right one. An open
    answer is kept as written until :func:`grade`. An empty answer, or one out of time, is worth 0 and is
    not kept. After the last question the sheet is :data:`GRADING`."""
    item = sheet.item
    if item is None:
        raise InvalidTransition("answer", sheet.state)
    when = situation(sheet, config, arrival)
    if when == BEFORE:
        return sheet, when
    reply = _ZERO
    if when == ON_TIME and text.strip():
        if item.open:
            reply = Answer(met=None, text=text, spoken=spoken)
        elif not isinstance(correct, bool):
            raise ValueError("a question with options needs its verdict")
        else:
            reply = Answer(met=int(correct))
    answers = (*sheet.answers, reply)
    finished = len(answers) == len(sheet.items)
    return replace(sheet, state=GRADING if finished else BETWEEN, answers=answers, asked_at=None,
                   paused=when == ABANDONED and not finished), when


def pause(sheet: ExamSheet) -> ExamSheet:
    """The person goes on later."""
    if sheet.state != BETWEEN:
        raise InvalidTransition("later", sheet.state)
    return replace(sheet, paused=True)


def resume(sheet: ExamSheet, now: datetime) -> ExamSheet:
    """The next question is asked at ``now``."""
    if sheet.state != BETWEEN:
        raise InvalidTransition("next", sheet.state)
    return _ask(sheet, now)


def interrupt(sheet: ExamSheet) -> ExamSheet:
    """The attempt cannot go on, because one of its questions no longer exists. It becomes
    :data:`UNGRADED` and is not spent; :func:`annul` is the way out."""
    if sheet.state not in (ASKING, BETWEEN, GRADING):
        raise InvalidTransition("interrupt", sheet.state)
    return replace(sheet, state=UNGRADED, asked_at=None, paused=False)


def annul(sheet: ExamSheet) -> ExamSheet:
    """Drop an attempt that can never be graded, without spending it. The person is back at the rules, and
    what they were shown stays seen."""
    if sheet.state != UNGRADED:
        raise InvalidTransition("annul", sheet.state)
    return replace(sheet, state=RULES, items=(), answers=(), closed_at=None, score=None)


def to_grade(sheet: ExamSheet) -> "tuple[tuple[Item, Answer], ...]":
    """The open answers nobody read yet. When there are none, :func:`grade` needs no verdict."""
    return tuple((i, r) for i, r in zip(sheet.items, sheet.answers) if r.met is None)


def score(parts: "Iterable[tuple[int, int, int]]", pass_pct: int) -> "tuple[int, bool]":
    """The score as shown and whether it passes, from ``(weight, met, total)`` per question.

    The decision is exact. The number shown is rounded half up, except that a score below the pass mark
    never reads as the mark: with a mark of 65, 64.9 percent is shown as 64."""
    parts = tuple(parts)
    points = sum((Fraction(weight * met, total) for weight, met, total in parts), Fraction(0))
    pct = points * 100 / sum(weight for weight, _, _ in parts)
    shown = int(pct + Fraction(1, 2))
    return (shown, True) if pct >= pass_pct else (min(shown, pass_pct - 1), False)


def _count_met(verdict: object, expected: object) -> "Optional[int]":
    """How many criteria a verdict meets, or ``None`` when it is not one: exactly ``expected`` values,
    each a real boolean."""
    if (not isinstance(verdict, Sequence) or not _whole(expected, 1, 100)
            or len(verdict) != expected or not all(isinstance(v, bool) for v in verdict)):
        return None
    return sum(verdict)


def grade(sheet: ExamSheet, config: ExamConfig, verdicts: "Mapping[str, Optional[Sequence[bool]]]",
          criteria: "Mapping[str, int]", now: datetime) -> ExamSheet:
    """Close the attempt. ``verdicts`` has one boolean per criterion for each open question, or ``None``
    when it could not be read, and ``criteria`` says how many criteria each one has.

    One unusable verdict makes the whole attempt :data:`UNGRADED`: the answers stay, and this may be
    called again. Otherwise the texts leave the sheet, the attempt is spent and the state is
    :data:`PASSED` or :data:`FAILED`."""
    if sheet.state not in (GRADING, UNGRADED):
        raise InvalidTransition("grade", sheet.state)
    _aware(now)
    if len(sheet.answers) < len(sheet.items):
        return sheet
    read: "list[tuple[int, int]]" = []
    for item, reply in zip(sheet.items, sheet.answers):
        met, total = reply.met, reply.of
        if met is None:
            total = criteria.get(item.id, 0)
            met = _count_met(verdicts.get(item.id), total)
        if met is None:
            return replace(sheet, state=UNGRADED)
        read.append((met, total))
    shown, passed = score(
        ((config.weights[i.level], c, t) for i, (c, t) in zip(sheet.items, read)), config.pass_pct)
    return replace(sheet, state=PASSED if passed else FAILED, used=sheet.used + 1,
                   answers=tuple(Answer(met=c, of=t) for c, t in read),
                   closed_at=now, passed_at=now if passed else None, score=shown)


@dataclass(frozen=True)
class Missing:
    """One line of what was missing: the level, the subject and where to study it."""

    level: str
    subject: str
    material: str


def what_was_missing(sheet: ExamSheet, topics: "Mapping[str, tuple[str, str]]") -> "tuple[Missing, ...]":
    """The questions of the graded attempt that were not fully met, in order. ``topics`` has ``(subject,
    material)`` per question id, so nothing else of a question can get in here; a question it does not
    have is left out."""
    if sheet.state not in (PASSED, FAILED):
        raise InvalidTransition("summary", sheet.state)
    return tuple(Missing(i.level, *topics[i.id]) for i, r in zip(sheet.items, sheet.answers)
                 if r.met != r.of and i.id in topics)


#: The key of the stored form that says when the exam was passed.
PASSED_AT_KEY = "passed_at"


def has_passed(stored: Any) -> bool:
    """Whether a STORED record says its exam was passed, without reading the rest of it."""
    return isinstance(stored, Mapping) and bool(stored.get(PASSED_AT_KEY))


def _iso(moment: "Optional[datetime]") -> "Optional[str]":
    return moment.isoformat() if moment is not None else None


def to_json(sheet: ExamSheet) -> "dict[str, Any]":
    """The sheet as plain JSON values."""
    return {
        "state": sheet.state, "round": sheet.round, "used": sheet.used,
        "seen": list(sheet.seen), "round_seen": list(sheet.round_seen),
        "items": [{"id": i.id, "level": i.level, "open": i.open} for i in sheet.items],
        "answers": [{"met": r.met, "of": r.of,
                     **({"text": r.text, "spoken": r.spoken} if r.text is not None else {})}
                    for r in sheet.answers],
        "asked_at": _iso(sheet.asked_at), "paused": sheet.paused,
        "closed_at": _iso(sheet.closed_at), PASSED_AT_KEY: _iso(sheet.passed_at),
        "score": sheet.score, **({"unread": sheet.unread} if sheet.unread else {}),
    }


def from_json(raw: object) -> "Optional[ExamSheet]":
    """Read :func:`to_json` back. ``None`` is ``None`` (the person has no record); anything that is not a
    whole record raises :class:`UnreadableSheet`."""
    if raw is None:
        return None
    try:
        sheet = _read(raw)
    except (KeyError, TypeError, ValueError, AttributeError):
        sheet = None
    if sheet is None:
        # raised outside the ``except``, so that no stored value rides along
        raise UnreadableSheet("record")
    return sheet


def _read(raw: Any) -> "Optional[ExamSheet]":
    def moment(key: str) -> "Optional[datetime]":
        return None if raw[key] is None else _aware(datetime.fromisoformat(raw[key]))

    sheet = ExamSheet(
        state=raw["state"], round=raw["round"], used=raw["used"],
        seen=tuple(raw["seen"]), round_seen=tuple(raw["round_seen"]),
        items=tuple(Item(i["id"], i["level"], i["open"]) for i in raw["items"]),
        answers=tuple(Answer(r["met"], r["of"], r.get("text"), r.get("spoken", False))
                      for r in raw["answers"]),
        asked_at=moment("asked_at"), paused=raw["paused"], closed_at=moment("closed_at"),
        passed_at=moment(PASSED_AT_KEY), score=raw["score"], unread=raw.get("unread", 0))
    n_items, n_answers = len(sheet.items), len(sheet.answers)
    # How many answers each state may hold.
    fits = {ASKING: n_answers < n_items, BETWEEN: 0 < n_answers < n_items,
            UNGRADED: n_answers <= n_items and n_items > 0}.get(
        sheet.state, sheet.state in (OFFERED, RULES) or n_answers == n_items > 0)
    valid = (
        sheet.state in STATES and fits
        and all(_whole(n, 0, 10**6) for n in (sheet.round, sheet.used, sheet.unread))
        and all(isinstance(v, str) for v in (*sheet.seen, *sheet.round_seen))
        and all(isinstance(i.id, str) and i.level in EXAM_LEVELS and isinstance(i.open, bool)
                for i in sheet.items)
        and all(_whole(r.of, 1, 100)
                and (isinstance(r.text, str) if r.met is None
                     else _whole(r.met, 0, r.of))
                for r in sheet.answers)
        and isinstance(sheet.paused, bool)
        and (sheet.asked_at is not None) == (sheet.state == ASKING)
        and (sheet.passed_at is not None) == (sheet.state == PASSED)
        and (sheet.score is None or _whole(sheet.score, 0, 100)))
    return sheet if valid else None
