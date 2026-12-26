"""An exam as a conversation: what a member reads and writes, in a private chat, from the offer to the result.

It joins three modules that decide nothing on their own: the rule (:mod:`cogno_praxis.league.exam`), the
questions (:mod:`cogno_praxis.league.exam_document`) and the record (``MembersStore``). :func:`handle` reads
one message and returns the ONE text that answers it, or ``None`` when the message is not the exam's::

    from cogno_praxis.league.exam_chat import ExamPorts, Who, bind_exams, handle

    ports = bind_exams(ExamPorts(config=config, chat=chat, members=members, tokens=tokens, exams=exams,
                                 reader=grader, now=now, command=command, letter=letter))
    text = await handle(message, Who(contact), ports, arrival=arrival)

* **What a message means is read by the application** (``command``, ``letter``), and each command counts only
  in the state that asked for it. While a question is open everything the member writes is its answer, but for
  a code of the league, which has its own reader, and for a command alone, which shows the question again.
* **Every step is stored before it is said**, over the revision it was read at. When another message wrote
  first, nothing of this one is written, and it is decided again from what is stored: two that arrive together
  never move an exam twice, and an attempt is graded once.
* **The clock is the ARRIVAL of the message.** One nobody measured counts as received now, with no tolerance.
* **The answers stay in the document.** It is asked for at each message and not kept. No text says which
  option was right, what a criterion is or, before the end, whether an answer was; the summary of a failed
  attempt has only the level, the subject and the material. ``events`` hears closed words and numbers.

An exam is known by the id of its course, or by :data:`~cogno_praxis.league.records.FINAL_EXAM` for the one of
the whole path. Passing the exam of a course counts as its certificate: the next one opens, and its code comes
with the result. Every text is of the company of ``chat``, and so is everything that is read and written.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Protocol

from cogno_praxis.league import exam as rule
from cogno_praxis.league.awards import certificate_waits
from cogno_praxis.league.deadline import is_out
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.exam import ExamConfig, ExamSheet
from cogno_praxis.league.exam_document import ExamDocument, ExamDocuments
from cogno_praxis.league.grader import Reading
from cogno_praxis.league.keys import LEVELS
from cogno_praxis.league.path import (
    CODE,
    NEEDS_CERTIFICATE,
    PathRequest,
    PathStep,
    finished_courses,
    next_step,
    open_next,
)
from cogno_praxis.league.path_chat import PathChat, code_block
from cogno_praxis.league.ports import EconomyPort, Now
from cogno_praxis.league.question_bank import options_lines
from cogno_praxis.league.records import FINAL_EXAM, STATE_ACTIVE, Member
from cogno_praxis.league.scan import find_tokens, parse_choice
from cogno_praxis.league.stores import MembersStore
from cogno_praxis.league.texts import TextSpec, shared
from cogno_praxis.league.tokens import TokenStore

__all__ = [
    "TEXTS", "BY_EXAM", "WRITE_ATTEMPTS", "MAX_READINGS", "ExamAction", "ExamCommand", "OpenAnswerReader", "NextOpened",
    "OpenNext", "ExamPorts", "Who",
    "has_code", "handle", "leaves_letter", "exams_that_count", "open_next_course", "bind_exams",
    "offer_block",
]

_RESULT = ("score", "pass_mark", "items", "when")
_QUESTION = ("i", "n", "level", "minutes", "question")

TEXTS = (
    *shared("path.try_again", "path.needs_certificate", "term.out", "delivery.try_again"),
    TextSpec("exam.offer", "private", ("course",)),
    TextSpec("exam.rules", "private",
             ("n", "course", "minutes_junior", "minutes_mid", "minutes_senior", "pass_mark")),
    TextSpec("exam.question_choice", "private", (*_QUESTION, "options")),
    TextSpec("exam.question_open", "private", _QUESTION),
    TextSpec("exam.between", "private"),
    TextSpec("exam.paused", "private"),
    TextSpec("exam.time_over", "private"),
    TextSpec("exam.passed", "private", ("score", "course", "next")),
    TextSpec("exam.passed_last", "private", ("score", "course")),
    TextSpec("exam.failed", "private", (*_RESULT, "course")),
    TextSpec("exam.failed_item", "private", ("level", "topic", "material")),
    TextSpec("exam.too_early", "private", ("when",)),
    TextSpec("exam.ungraded", "private"),
    TextSpec("exam.no_exam_first_course", "private"),
    TextSpec("exam.final_offer", "private", ("n",)),
    TextSpec("exam.final_passed", "private", ("score",)),
    TextSpec("exam.final_failed", "private", _RESULT),
)

#: What moved the path, in the ``by`` of what ``events`` hears.
BY_EXAM = "exam"
#: How many times one message is decided when others keep writing first, when the application does not say
#: (:attr:`ExamPorts.write_attempts`).
WRITE_ATTEMPTS = 4
#: How many times the open answers of one attempt are read, when the application does not say
#: (:attr:`ExamPorts.max_readings`).
MAX_READINGS = 5


# ── what the application gives ───────────────────────────────────────────────────────────────────────

class ExamAction(enum.Enum):
    """What a member may ask of an exam."""

    SKIP = "skip"            # be examined on a course instead of doing it
    EXIT = "exit"            # the exam of the whole path
    COURSE = "course"        # do the course that was offered with its exam
    START = "start"          # begin, after the rules
    NOW = "now"              # the next question
    LATER = "later"          # go on another time
    CONTINUE = "continue"    # go on with what was left
    GRADE = "grade"          # grade an attempt that was left without a grade


@dataclass(frozen=True)
class ExamCommand:
    """A whole message that is one of the actions. ``course`` is the one a :attr:`ExamAction.SKIP` names."""

    action: ExamAction
    course: "Optional[str]" = None

    def __post_init__(self) -> None:
        if not isinstance(self.action, ExamAction):        # its value alone would be no command at all
            raise ValueError("a command has an action")


class OpenAnswerReader(Protocol):
    """Who reads the open answers of a finished attempt (:class:`cogno_praxis.league.grader.Grader`)."""

    async def read(self, *, scope: str, sheet: ExamSheet, exam: ExamDocument, bill_to: Any) -> Reading: ...


@dataclass(frozen=True)
class NextOpened:
    """The course that passing an exam opened, already STORED: its name, and the block with its code."""

    name: str
    block: str = field(repr=False)


#: ``open_next(course, hero, contact)`` opens the course after the one just passed. ``None`` when there was
#: nothing to open. A member may ask again, so it answers the same each time.
OpenNext = Callable[[str, int, str], Awaitable[Optional[NextOpened]]]


@dataclass(frozen=True)
class ExamPorts:
    """What the conversation of one company reaches, bound to one message.

    * ``config`` has the rules of its exams, and ``chat`` its path, its texts and its name;
    * ``exams`` reads its documents and raises when it cannot: no document is «there is no exam»;
    * ``command(text)`` is the command a whole message is, and ``letter(text, spoken)`` the option it chooses;
    * ``open_next`` opens the next course. :func:`bind_exams` fills it in, and without it a pass opens
      nothing;
    * ``economy`` is the token book, when the company has one: who owes a loan waits;
    * ``code_prefixes`` is what the other codes of the application begin with, without the hyphen
      (:func:`has_code`);
    * ``max_readings`` is how many times the open answers of one attempt are read before it is left for a
      person. ``events`` then hears ``exam_given_up``, once. The answers stay in the record, and a record with
      its ``unread`` back at 0 is read again;
    * ``write_attempts`` is how many times one message is decided when others keep writing first. After the
      last one it is ``delivery.try_again``, and the exam stays as it was stored."""

    config: ExamConfig
    chat: PathChat
    members: MembersStore = field(repr=False)
    tokens: TokenStore = field(repr=False)
    exams: "Callable[[], Awaitable[ExamDocuments]]" = field(repr=False)
    reader: OpenAnswerReader = field(repr=False)
    now: Now = field(repr=False)
    command: "Callable[[str], Optional[ExamCommand]]" = field(repr=False)
    letter: "Callable[[str, bool], Optional[str]]" = field(repr=False)
    open_next: "Optional[OpenNext]" = field(default=None, repr=False)
    economy: "Optional[EconomyPort]" = field(default=None, repr=False)
    code_prefixes: "tuple[str, ...]" = ()
    max_readings: int = MAX_READINGS
    write_attempts: int = WRITE_ATTEMPTS

    def __post_init__(self) -> None:
        if type(self.max_readings) is not int or self.max_readings < 1:
            raise ValueError("an attempt is read at least once")
        if type(self.write_attempts) is not int or self.write_attempts < 1:
            raise ValueError("a message is decided at least once")
        if not isinstance(self.code_prefixes, tuple) or not all(
                isinstance(one, str) and one.isalnum() for one in self.code_prefixes):
            raise ValueError("a prefix is letters and digits")
        self.chat.texts.require(TEXTS)

    @property
    def scope(self) -> str:
        return self.chat.scope

    def moment(self) -> datetime:
        """The time, in the zone of the company: the day of a code is that one."""
        return _aware(self.now())


@dataclass(frozen=True)
class Who:
    """Who writes, to the company of the ports. The team talks ABOUT the league, so with ``from_team`` only a
    request that names a course begins anything. ``bill_to`` goes to the reader of the open answers as it
    is."""

    contact: str = field(repr=False)
    from_team: bool = False
    bill_to: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (isinstance(self.contact, str) and self.contact.strip()):
            raise LeagueDataError("contact_required")


def _aware(moment: datetime) -> datetime:
    if moment.utcoffset() is None:
        raise LeagueDataError("zone_required")
    return moment


# ── what a message says ──────────────────────────────────────────────────────────────────────────────

#: The league's own codes that :func:`~cogno_praxis.league.scan.find_tokens` leaves to their readers.
_OWN_PREFIXES = ("BRASAO", "AFIL")
#: What the link to a private chat writes.
_LINK = re.compile(r"/start\b", re.IGNORECASE)


def has_code(text: str, prefixes: "tuple[str, ...]" = ()) -> bool:
    """Whether a message has a code of the league in it, which is never the answer to a question. ``prefixes``
    are those of the codes only the application knows."""
    names = "|".join(map(re.escape, (*_OWN_PREFIXES, *prefixes)))
    return bool(find_tokens(text)) or _LINK.match(text) is not None or re.search(
        rf"\b(?:{names})-[A-Z0-9]{{4}}", text, re.IGNORECASE) is not None


# ── the conversation ─────────────────────────────────────────────────────────────────────────────────

class _Disputed(Exception):
    """Another message wrote this exam first, and nothing of this one was written."""


async def _member(ports: ExamPorts, contact: str) -> "Optional[Member]":
    """The active member who writes, or ``None``."""
    member = await ports.members.by_contact(ports.scope, contact)
    if (member is None or member.scope != ports.scope or member.state != STATE_ACTIVE
            or member.exit is not None):
        return None
    return member


async def handle(text: str, who: Who, ports: ExamPorts, *, arrival: "Optional[datetime]" = None,
                 spoken: bool = False) -> "Optional[str]":
    """Answer one private message, or ``None`` when it is not the exam's. ``arrival`` is when it was received,
    and ``spoken`` says it came as audio.

    It raises only while nobody knows yet whether the message is the exam's. From there on what fails is
    ``delivery.try_again``, the exam stays as it was stored, and ``events`` hears the class of the error."""
    member = await _member(ports, who.contact)
    if member is None:
        return None
    command = ports.command(text)
    turn = _Turn(text=text, command=command, who=who, ports=ports, hero=member.hero, arrival=arrival,
                 spoken=spoken)
    try:
        for _ in range(ports.write_attempts):
            try:
                return await turn.decide()
            except _Disputed:
                turn.disputed = True
        raise _Disputed
    except Exception as exc:
        if command is None and turn.asking is None:
            raise
        ports.chat.tell("exam_chat_failed", error=type(exc).__name__)
        return ports.chat.texts.packaged("delivery.try_again", ports.chat.language)


@dataclass
class _Turn:
    """One message while it is decided. ``disputed`` says an earlier decision of it lost to another message,
    and ``asking`` is the exam that had a question open when it was read."""

    text: str = field(repr=False)
    command: "Optional[ExamCommand]"
    who: Who
    ports: ExamPorts
    hero: int
    arrival: "Optional[datetime]" = None
    spoken: bool = False
    disputed: bool = False
    asking: "Optional[str]" = None
    sheets: "dict[str, tuple[int, ExamSheet]]" = field(default_factory=dict, repr=False)

    # ── the record ───────────────────────────────────────────────────────────────────────────────────
    async def read(self) -> None:
        stored = await self.ports.members.exams_of_contact(self.ports.scope, self.who.contact)
        self.sheets = {}
        for course in (*self.ports.chat.path.courses, FINAL_EXAM):
            if course in stored:
                sheet = rule.from_json(stored[course].sheet)
                if sheet is None:                  # a record of nothing is a damaged one, not a new exam
                    raise rule.UnreadableSheet("record")
                self.sheets[course] = (stored[course].rev, sheet)

    async def _save(self, course: str, sheet: ExamSheet) -> None:
        rev = self.sheets[course][0] if course in self.sheets else 0
        saved = await self.ports.members.save_exam(self.ports.scope, self.hero, course, rule.to_json(sheet),
                                                   rev=rev)
        if saved is None:
            raise _Disputed
        self.sheets[course] = (saved.rev, sheet)

    def _in(self, *states: str) -> "Optional[str]":
        """The exam that is in one of ``states``: the final one, or that of the furthest course."""
        return next((course for course in (FINAL_EXAM, *reversed(self.ports.chat.path.courses))
                     if course in self.sheets and self.sheets[course][1].state in states), None)

    def _offered(self) -> "Optional[str]":
        """The course that was last offered with its exam. The final one takes the place of no course."""
        return next((course for course in reversed(self.ports.chat.path.courses)
                     if course in self.sheets and self.sheets[course][1].state == rule.OFFERED), None)

    async def exam(self, course: str) -> "Optional[ExamDocument]":
        exams = await self.ports.exams()
        if course != FINAL_EXAM:
            return exams.for_course(course)
        # The final one asks about every course that has an exam of its own, and about nothing else.
        final = exams.final
        return final if final is not None and set(final.courses) == set(
            self.ports.chat.path.courses[1:]) else None

    def _seed(self, course: str, sheet: ExamSheet) -> str:
        """The same all along one attempt, so that a letter means the option it was read beside. Its bytes do
        not change: an attempt under way was drawn and shown with them."""
        return (f"{self.ports.scope}|{self.hero}|{course}|{sheet.round}|{sheet.used}"
                f"|{sheet.items[0].id if sheet.items else len(sheet.seen)}")

    def _now(self) -> datetime:
        """The time, as the rule asks for it."""
        return self.ports.moment().astimezone(timezone.utc)

    async def say(self, key: str, **values: object) -> str:
        return await self.ports.chat.say(key, **{name: str(value) for name, value in values.items()})

    async def name(self, course: str) -> str:
        """The name a member reads. The final exam is called by the courses it asks about."""
        chat = self.ports.chat
        if course != FINAL_EXAM:
            return await chat.course_name(course)
        return chat.texts.words(chat.language).together(
            [await chat.course_name(one) for one in chat.path.courses[1:]])

    # ── which step ───────────────────────────────────────────────────────────────────────────────────
    async def decide(self) -> "Optional[str]":
        await self.read()
        course = self._in(rule.ASKING)
        if course is not None:
            self.asking = course
            return None if has_code(self.text, self.ports.code_prefixes) else await self._answered(course)
        if self.disputed and self.asking is not None:
            # Two messages for one question, and the other one was the answer.
            stored = self.sheets.get(self.asking)
            return await self._standing(self.asking) if stored is not None and stored[1].state in (
                rule.BETWEEN, rule.GRADING, rule.UNGRADED, rule.PASSED, rule.FAILED) else None
        if self.command is None:
            return None
        action, named = self.command.action, self.command.course
        if self._moves_on(action, named) and is_out(await self.ports.chat.term_of(self.hero)):
            return await self.say("term.out")
        if action is ExamAction.SKIP:
            return await self._skip(named)
        if action is ExamAction.EXIT:
            return await self._asked(FINAL_EXAM) if self.ports.config.is_open(rule.EXIT) else None
        if action is ExamAction.COURSE and (course := self._offered()) is not None:
            return await self._code_of(course)
        if action is ExamAction.START and (course := self._in(rule.RULES)) is not None:
            return await self._start(course)
        if action in (ExamAction.NOW, ExamAction.LATER, ExamAction.CONTINUE) and (
                course := self._in(rule.BETWEEN)) is not None:
            sheet = self.sheets[course][1]
            if action is ExamAction.CONTINUE or (action is ExamAction.NOW and not sheet.paused):
                return await self._next(course)
            if action is ExamAction.LATER and not sheet.paused:
                await self._save(course, rule.pause(sheet))
                return await self.say("exam.paused")
            return None                            # it is paused, and the word is about something else
        if action in (ExamAction.CONTINUE, ExamAction.GRADE) and (
                course := self._in(rule.GRADING, rule.UNGRADED)) is not None:
            return await self._grade(course)
        if action is ExamAction.CONTINUE and (course := self._in(rule.RULES)) is not None:
            return await self._rules(course)
        return None

    def _moves_on(self, action: ExamAction, named: "Optional[str]") -> bool:
        """Whether this command would begin or resume an exam, or give a code, which is what a member who is
        out does not get. Answering the open question, putting it off and having a finished exam graded are
        none of these."""
        config = self.ports.config
        if action is ExamAction.SKIP:
            return config.is_open(rule.RELEASE) and not (
                self.who.from_team and named is None and self._offered() is None)
        return ((action is ExamAction.EXIT and config.is_open(rule.EXIT))
                or (action is ExamAction.COURSE and self._offered() is not None)
                or (action in (ExamAction.START, ExamAction.CONTINUE) and self._in(rule.RULES) is not None)
                or (action in (ExamAction.NOW, ExamAction.CONTINUE) and self._in(rule.BETWEEN) is not None))

    async def _standing(self, course: str) -> str:
        """What this exam last said, from its record alone."""
        state = self.sheets[course][1].state
        if state == rule.BETWEEN:
            return await self.say("exam.between")
        if state in (rule.PASSED, rule.FAILED):
            return await self._result(course)
        return await self._grade(course)

    # ── the exam, or the course ──────────────────────────────────────────────────────────────────────
    async def _skip(self, course: "Optional[str]") -> "Optional[str]":
        if not self.ports.config.is_open(rule.RELEASE):
            return None
        if course is None:
            course = self._offered()
            if course is None and self.who.from_team:
                return None
            course = course or (await self._step()).course or None
        if course is None:
            return None
        if course == self.ports.chat.path.courses[0]:
            return await self.say("exam.no_exam_first_course")
        return await self._asked(course)

    async def _asked(self, course: str) -> "Optional[str]":
        """An exam was asked for: where it stands, what comes before it, or its rules."""
        ports = self.ports
        sheet = self.sheets[course][1] if course in self.sheets else None
        if sheet is not None and sheet.state == rule.PASSED:
            return await self._result(course)
        if sheet is not None and sheet.state in (rule.GRADING, rule.UNGRADED):
            return await self._grade(course)
        if sheet is not None and sheet.state == rule.BETWEEN:
            if not sheet.paused:
                await self._save(course, rule.pause(sheet))
            return await self.say("exam.paused")
        exam = await self.exam(course)
        if exam is None or not exam.is_complete(ports.config):
            return None                            # there is no such exam here
        if course == FINAL_EXAM:
            if await self.finished() != frozenset(ports.chat.path.courses):
                return None                        # it is not theirs yet, and there is nothing to say of it
        else:
            step = await self._step(PathRequest(course, LEVELS[0]))
            if step.state == NEEDS_CERTIFICATE:
                return await self.say("path.needs_certificate", course=await self.name(step.course),
                                      next=await self.name(step.next))
        now = self._now()
        if not rule.may_try(sheet, ports.config, now):
            if course == FINAL_EXAM and sheet is not None and sheet.state == rule.FAILED:
                return await self._result(course)          # it says when, and names no course
            return await self.say("exam.too_early", when=self._when(sheet))
        await self._save(course, rule.show_rules(sheet, ports.config, now))
        return await self._rules(course)

    async def _step(self, request: "Optional[PathRequest]" = None) -> PathStep:
        """Where the member is on the path."""
        ports = self.ports
        return next_step(ports.chat.path, await ports.tokens.of_hero(ports.scope, self.hero),
                         await ports.tokens.of_contact(ports.scope, self.who.contact), request,
                         await exams_that_count(ports, self.who.contact, self.hero), hero=self.hero)

    async def finished(self) -> "frozenset[str]":
        """The courses the member has finished, by a certificate or by an exam."""
        ports = self.ports
        return finished_courses(ports.chat.path, await ports.tokens.of_hero(ports.scope, self.hero),
                                await exams_that_count(ports, self.who.contact, self.hero))

    async def _code_of(self, course: str) -> "Optional[str]":
        """The member does the course: here is its code again. The offer stands, so it is not repeated."""
        step = await self._step(PathRequest(course, None))
        if step.state != CODE:
            return None
        chat = self.ports.chat
        return await code_block(replace(chat, invites=None), step, tokens=self.ports.tokens, hero=self.hero,
                                contact=self.who.contact, today=self.ports.moment().date(),
                                round=(await chat.term_of(self.hero)).round)

    async def _rules(self, course: str) -> str:
        config = self.ports.config
        return await self.say(
            "exam.rules", n=len(config.composition), course=await self.name(course),
            pass_mark=config.pass_pct,
            **{f"minutes_{level}": config.minutes[level] for level in rule.EXAM_LEVELS})

    def _when(self, sheet: "Optional[ExamSheet]") -> str:
        """The first whole minute the next attempt is open at, in the zone of the company."""
        opens = rule.opens_at(sheet, self.ports.config)
        if opens is None:
            raise LookupError("no wait to tell")
        chat = self.ports.chat
        return chat.texts.words(chat.language).moment(
            (opens + timedelta(seconds=59)).astimezone(self.ports.moment().tzinfo))

    # ── the questions ────────────────────────────────────────────────────────────────────────────────
    async def _start(self, course: str) -> str:
        sheet, exam = self.sheets[course][1], await self.exam(course)
        drawn = exam.draw(self.ports.config, attempt=sheet.attempt, seen=sheet.seen,
                          round_seen=sheet.round_seen, seed=self._seed(course, sheet)) if exam else None
        if exam is None or drawn is None:
            raise LookupError("the exam is gone")
        return await self._ask(course, exam, rule.start(sheet, self.ports.config, drawn, self._now()))

    async def _next(self, course: str) -> str:
        sheet, exam = self.sheets[course][1], await self.exam(course)
        if exam is None or exam.by_id(sheet.items[len(sheet.answers)].id) is None:
            return await self._interrupted(course)
        return await self._ask(course, exam, rule.resume(sheet, self._now()))

    async def _ask(self, course: str, exam: ExamDocument, sheet: ExamSheet) -> str:
        """Store the question as asked, and then ask it."""
        text = await self._question(course, exam, sheet)
        await self._save(course, sheet)
        item = sheet.item
        if item is not None:
            self.ports.chat.tell("exam_question", kind=_kind(course), level=item.level,
                                 mode="open" if item.open else "choice")
        return text

    async def _question(self, course: str, exam: ExamDocument, sheet: ExamSheet) -> str:
        """The open question, as it is read. Of its answer it has nothing: the options are in the order of
        this attempt, and which one is right stays behind."""
        item = sheet.item
        question = exam.by_id(item.id) if item is not None else None
        if item is None or question is None:
            raise LookupError("there is no question to show")
        values = {"i": sheet.number, "n": len(sheet.items), "level": self.ports.chat.level_name(item.level),
                  "minutes": self.ports.config.minutes[item.level], "question": question.statement}
        if item.open:
            return await self.say("exam.question_open", **values)
        shown = exam.options_for(item.id, self._seed(course, sheet))
        if shown is None:
            raise LookupError("there are no options to show")
        return await self.say("exam.question_choice", options=options_lines(shown.options), **values)

    def _arrived(self) -> datetime:
        """When the message counts as received."""
        if self.arrival is None:
            return self._now() + self.ports.config.tolerance
        return _aware(self.arrival).astimezone(timezone.utc)

    def leaves_letter(self) -> bool:
        """Whether a letter is NOT for the open question: that one is answered in the member's own words, or
        its time is not running."""
        course = self._in(rule.ASKING)
        sheet = self.sheets[course][1] if course is not None else None
        return sheet is not None and sheet.item is not None and (
            sheet.item.open
            or rule.situation(sheet, self.ports.config, self._arrived()) != rule.ON_TIME)

    async def _answered(self, course: str) -> "Optional[str]":
        sheet, config, exam = self.sheets[course][1], self.ports.config, await self.exam(course)
        item = sheet.item
        if exam is None or item is None or exam.by_id(item.id) is None:
            return await self._interrupted(course)
        arrived = self._arrived()
        when = rule.situation(sheet, config, arrived)
        letter = None if item.open else self.ports.letter(self.text, self.spoken)
        if when == rule.BEFORE or (when == rule.ON_TIME and (
                not self.text.strip() or self.command is not None or (letter is None and not item.open))):
            # It is no answer: written before the question was read, a command, or no letter where one was
            # asked for. The question is shown again, and its time goes on.
            return await self._question(course, exam, sheet)
        after, when = rule.answer(
            sheet, config, arrived, self.text, spoken=self.spoken,
            correct=exam.is_right(item.id, letter, self._seed(course, sheet)) if letter else None)
        await self._save(course, after)
        self.ports.chat.tell("exam_answered", level=item.level, via="audio" if self.spoken else "text",
                             late=when != rule.ON_TIME)
        if after.state == rule.GRADING:
            return await self._grade(course)
        if when == rule.ABANDONED:
            # Long after the question: it closed with nothing, and this message is about something else.
            return await self.decide()
        return await self.say("exam.between" if when == rule.ON_TIME else "exam.time_over")

    # ── the end ──────────────────────────────────────────────────────────────────────────────────────
    async def _interrupted(self, course: str) -> str:
        """A question left the document in the middle of the exam."""
        sheet = self.sheets[course][1]
        await self._save(course, rule.interrupt(sheet))
        self._graded(course, sheet, rule.UNGRADED)
        return await self.say("exam.ungraded")

    async def _grade(self, course: str) -> str:
        """Have the open answers read, against the answers as the document has them now, and close the
        attempt. What cannot be read leaves it without a grade, and each reading has a cost, so there are
        ``max_readings`` of them."""
        ports = self.ports
        sheet, exam = self.sheets[course][1], await self.exam(course)
        lost = exam is None or len(sheet.answers) < len(sheet.items) or any(
            not exam.criteria(item.id) for item, _answer in rule.to_grade(sheet))
        if lost or exam is None:
            if sheet.state != rule.UNGRADED:
                return await self._interrupted(course)
            if exam is None:                       # the whole document is out, and may be on its way back
                return await self.say("exam.ungraded")
            # It can never be graded. It is not spent, and after the rules there is another draw.
            await self._save(course, replace(rule.annul(sheet), unread=0))
            return await self._rules(course)
        if sheet.unread >= ports.max_readings:
            return await self.say("exam.ungraded")
        read = await ports.reader.read(scope=ports.scope, sheet=sheet, exam=exam, bill_to=self.who.bill_to)
        graded = rule.grade(sheet, ports.config, read.verdicts, read.criteria, self._now())
        graded = replace(graded, unread=sheet.unread + 1 if graded.state == rule.UNGRADED else 0)
        await self._save(course, graded)
        self._graded(course, sheet, graded.state)
        if graded.unread >= ports.max_readings:
            ports.chat.tell("exam_given_up", kind=_kind(course), attempt=sheet.attempt, n=graded.unread)
        return await self._result(course)

    def _graded(self, course: str, sheet: ExamSheet, result: str) -> None:
        self.ports.chat.tell("exam_graded", kind=_kind(course), result=result, attempt=sheet.attempt)

    async def _result(self, course: str) -> str:
        """The result as it is recorded. Asked again, it is the same."""
        sheet, config = self.sheets[course][1], self.ports.config
        if sheet.state not in (rule.PASSED, rule.FAILED):
            return await self.say("exam.ungraded")
        if sheet.score is None:                    # a grade nobody wrote down is not one to tell
            raise rule.UnreadableSheet("score")
        if sheet.state == rule.PASSED:
            return await self._passed(course, sheet.score)
        exam = await self.exam(course)
        items = [await self.say("exam.failed_item", level=self.ports.chat.level_name(one.level),
                                topic=one.subject, material=one.material)
                 for one in rule.what_was_missing(sheet, exam.topics() if exam is not None else {})]
        values = {"score": sheet.score, "pass_mark": config.pass_pct, "items": "\n".join(items),
                  "when": self._when(sheet)}
        if course == FINAL_EXAM:
            return await self.say("exam.final_failed", **values)
        return await self.say("exam.failed", course=await self.name(course), **values)

    async def _passed(self, course: str, score: int) -> str:
        """The next course is only named once its opening is stored. After the last one comes the final
        exam."""
        if course == FINAL_EXAM:
            return await self.say("exam.final_passed", score=score)
        chat, opened, again = self.ports.chat, None, ""
        name = await self.name(course)
        if self.ports.open_next is not None:
            try:
                opened = await self.ports.open_next(course, self.hero, self.who.contact)
            except Exception as exc:               # the pass is stored, and what it opens can be asked again
                chat.tell("exam_chat_failed", error=type(exc).__name__)
                again = "\n\n" + await self.say("path.try_again")
        if opened is None:
            return (await self.say("exam.passed_last", score=score, course=name) + again
                    + await chat.invitation(self.who.contact, FINAL_EXAM))
        text = await self.say("exam.passed", score=score, course=name, next=opened.name)
        return f"{text}\n\n{opened.block}"


async def leaves_letter(text: str, who: Who, ports: ExamPorts, *,
                        arrival: "Optional[datetime]" = None) -> bool:
    """Whether this message is a letter alone that the exam under way does not take: its open question is
    answered in the member's own words, or its time is not running. A delivery that waits for a letter then
    gets it first, and with none waiting it is the exam's like any other message."""
    if parse_choice(text) is None:
        return False
    turn = _Turn(text=text, command=None, who=who, ports=ports, hero=0, arrival=arrival)
    await turn.read()
    return turn.leaves_letter()


# ── the path ─────────────────────────────────────────────────────────────────────────────────────────

def _kind(course: str) -> str:
    return rule.EXIT if course == FINAL_EXAM else rule.RELEASE


async def exams_that_count(ports: ExamPorts, contact: str, hero: int) -> "frozenset[str]":
    """The courses this member has finished by an EXAM, as they count today. An exam is worth a certificate,
    so it waits where one waits: while the member owes a loan it opens nothing. When the book cannot say
    whether they owe, it raises :class:`~cogno_praxis.league.errors.LeagueDataError`. The final exam is no
    course."""
    stored = await ports.members.exams_of_contact(ports.scope, contact)
    passed = frozenset(course for course, one in stored.items()
                       if course != FINAL_EXAM and rule.has_passed(one.sheet))
    if not passed:
        return passed
    waits = await certificate_waits(ports.economy, ports.scope, hero, events=ports.chat.events)
    if waits is None:
        raise LeagueDataError("debt_unreadable")
    return frozenset() if waits else passed


async def open_next_course(ports: ExamPorts, course: str, hero: int, contact: str) -> "Optional[NextOpened]":
    """The :data:`OpenNext` of :func:`bind_exams`: the course after ``course`` opens as a certificate opens
    it, over the same row, and its code is the one the path always gives. ``None`` when it is the last course,
    when what they passed does not count yet (:func:`exams_that_count`), and for a member who is out: they
    keep the pass, and nothing opens."""
    chat, today = ports.chat, ports.moment().date()
    term = await chat.term_of(hero)
    if is_out(term):
        return None
    after = await open_next(chat.path, course, tokens=ports.tokens, scope=ports.scope, hero=hero,
                            contact=contact, today=today, round=term.round,
                            exams=await exams_that_count(ports, contact, hero))
    if after is None:
        return None
    block = await code_block(chat, PathStep(CODE, course=after, level=LEVELS[0]), tokens=ports.tokens,
                             hero=hero, contact=contact, today=today, round=term.round)
    chat.tell("path_opened", by=BY_EXAM, where="private", level=LEVELS[0])
    return NextOpened(await chat.course_name(after), block)


def bind_exams(ports: ExamPorts) -> ExamPorts:
    """``ports`` with the exams on its path (``PathChat.exams``, ``PathChat.invites``) and, when they have
    none, with :func:`open_next_course`. Whoever gives a code through that path then offers the exam under
    it."""
    async def exams(contact: str, hero: int) -> "frozenset[str]":
        return await exams_that_count(ports, contact, hero)

    async def invites(contact: str, course: str) -> str:
        return await offer_block(course, Who(contact), bound)

    async def opens(course: str, hero: int, contact: str) -> "Optional[NextOpened]":
        return await open_next_course(bound, course, hero, contact)

    bound = replace(ports, chat=replace(ports.chat, exams=exams, invites=invites),
                    open_next=ports.open_next or opens)
    return bound


# ── the offer ────────────────────────────────────────────────────────────────────────────────────────

async def offer_block(course: str, who: Who, ports: ExamPorts) -> str:
    """The block that offers one exam: under the code of a course, «do it or be examined on it», and once
    every course is finished, the final one. It is stored before it is made.

    ``""`` when there is nothing to offer: that kind is off, the first course, no whole exam, one already on
    its way, a course already finished, courses still to do before the final one, a wait that is not over, and
    who is out or is not an active member. ``""`` too when anything fails, because it goes under a code that
    is always given."""
    kind, courses = _kind(course), ports.chat.path.courses
    if not ports.config.is_open(kind) or course not in (*courses[1:], FINAL_EXAM):
        return ""
    try:
        member = await _member(ports, who.contact)
        if member is None or is_out(await ports.chat.term_of(member.hero)):
            return ""
        turn = _Turn(text="", command=None, who=who, ports=ports, hero=member.hero)
        done = await turn.finished()
        if done != frozenset(courses) if course == FINAL_EXAM else course in done:
            return ""
        exam = await turn.exam(course)
        if exam is None or not exam.is_complete(ports.config):
            return ""
        block = await _offer(turn, course)
    except Exception as exc:
        ports.chat.tell("exam_chat_failed", error=type(exc).__name__)
        return ""
    if block:
        ports.chat.tell("exam_offered", kind=kind)
    return block


async def _offer(turn: _Turn, course: str) -> str:
    config, now = turn.ports.config, turn._now()
    await turn.read()
    sheet = turn.sheets[course][1] if course in turn.sheets else None
    if (sheet is not None and sheet.state == rule.RULES) or not rule.may_try(sheet, config, now):
        return ""
    await turn._save(course, rule.offer(sheet, config, now))
    if course == FINAL_EXAM:
        return await turn.say("exam.final_offer", n=len(config.composition))
    return await turn.say("exam.offer", course=await turn.name(course))
