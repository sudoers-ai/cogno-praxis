"""What a member reads when the course path moves: a level opened, or a course did.

:mod:`cogno_praxis.league.path` decides the step and makes its code. This module writes the one block a reply
gains when a delivery finishes a level, or when a certificate opens a course. The application binds a
:class:`PathChat` to each message; a league without a path has none, and its replies are as they were::

    from cogno_praxis.league.path_chat import PathChat, with_level_opened

    chat = PathChat(scope="scope-1", path=path, config=config, channel="whatsapp", course_name=course_name,
                    texts=texts, language="en", words=words, asks_code=asks_code)
    reply = await with_level_opened(reply, chat, level="beginner", complete=("beginner",), course="kites",
                                    private=True, tokens=store, hero=hero, contact=contact, today=today)

* **A room never reads a code.** It reads what opened and how to ask for the code in private. A company may
  have the code sent there at once (``sender``): it goes to the very person who spoke, and the room says so
  only when it is known to have arrived.
* **Nothing is said to be open that is not stored.** The step is read back from the tokens after the credit is
  in, and a course is named after its opening is.
* **It never raises**, so the codes a reply already has always go out. What fails is ``path.try_again``, and
  ``events`` hears the class of the error.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from cogno_praxis.league.awards import certificate_waits
from cogno_praxis.league.deadline import TermPort, is_out
from cogno_praxis.league.keys import LEVELS
from cogno_praxis.league.path import (
    CODE,
    CoursePath,
    PathRequest,
    PathStep,
    PathWords,
    next_step,
    open_next,
    read_request,
    step_code,
)
from cogno_praxis.league.ports import Delivery, EconomyPort, Events, Sender, outcome_of
from cogno_praxis.league.private_link import private_link
from cogno_praxis.league.records import FINAL_EXAM, STATE_ACTIVE, Term
from cogno_praxis.league.stores import MembersStore
from cogno_praxis.league.texts import Texts, TextSpec, shared
from cogno_praxis.league.tokens import TokenStore

__all__ = [
    "TEXTS", "BY_DELIVERY", "BY_CERTIFICATE", "PathChat",
    "code_block", "level_opened", "course_opened", "with_level_opened",
]

TEXTS = (
    *shared("path.code", "path.try_again", "term.out"),
    TextSpec("path.level_open", "room", ("level", "course", "link")),
    TextSpec("path.level_open_no_link", "room", ("level", "course")),
    TextSpec("path.course_open", "room", ("course", "link")),
    TextSpec("path.course_open_no_link", "room", ("course",)),
    TextSpec("path.sent_in_private", "room", ("level", "course"), editable=True),
    TextSpec("path.ask", "private", ("level", "course")),
)

#: What moved the path: the ``by`` of what ``events`` hears.
BY_DELIVERY = "delivery"
BY_CERTIFICATE = "certificate"


@dataclass(frozen=True)
class PathChat:
    """The path of one company, bound to one message.

    * ``config`` is the company's configuration, where the handles of the private chat are, and ``channel``
      the family of channels the message came by. ``course_name`` says how a course is called.
    * ``words`` and ``asks_code`` are how the private chat will read the phrase of a link: what it names, and
      whether it asks for a code at all. A phrase that would be read as something else is not written.
    * ``term`` is there when the company has a deadline. Who is out gets no code.
    * ``exams`` and ``invites`` are there when it has exams, and both are for a private chat alone:
      ``exams(contact, hero)`` are the courses an exam finished, and ``invites(contact, exam)`` the block that
      offers one, a course's or :data:`~cogno_praxis.league.records.FINAL_EXAM`, ``""`` when it is not theirs
      to take.
    * ``sender`` is there when the company has the codes of a room sent in private."""

    scope: str
    path: CoursePath
    config: "Mapping[str, Any]" = field(repr=False)
    channel: str
    course_name: "Callable[[str], Awaitable[str]]" = field(repr=False)
    texts: Texts = field(repr=False)
    language: str
    words: PathWords = field(repr=False)
    asks_code: "Callable[[str], bool]" = field(repr=False)
    term: "Optional[TermPort]" = field(default=None, repr=False)
    exams: "Optional[Callable[[str, int], Awaitable[Collection[str]]]]" = field(default=None, repr=False)
    invites: "Optional[Callable[[str, str], Awaitable[str]]]" = field(default=None, repr=False)
    sender: "Optional[Sender]" = field(default=None, repr=False)
    events: "Optional[Events]" = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (isinstance(self.scope, str) and self.scope.strip()):
            raise ValueError("a path belongs to a company")
        if self.term is not None and self.term.scope != self.scope:
            raise ValueError("the deadline is of another company")
        self.texts.require(TEXTS)

    async def term_of(self, hero: int) -> Term:
        """The round this hero is in: the first one, with no clock, when the company has no deadline."""
        return await self.term.read(hero) if self.term is not None else Term()

    async def invitation(self, contact: str, exam: str) -> str:
        """The offer of ``exam`` as the block that closes a reply, with what separates it, or ``""``."""
        block = await self.invites(contact, exam) if self.invites is not None else ""
        return f"\n\n{block}" if block else ""

    async def say(self, key: str, **fields: str) -> str:
        """One text of the path, in the company's own wording when it has one."""
        return await self.texts.render(self.scope, key, self.language, **fields)

    def level_name(self, level: str) -> str:
        return self.texts.words(self.language).word("level", level)

    def tell(self, event: str, **fields: object) -> None:
        if self.events is not None:
            self.events(event, {"scope": self.scope, **fields})


async def level_opened(chat: PathChat, *, course: str, finished: str, private: bool, tokens: TokenStore,
                       hero: int, contact: str, today: date) -> str:
    """The block a reply gains when a delivery finished the level ``finished`` of ``course``: the next one is
    open. ``""`` for a course that is not on the path, and after the last level. In ``private`` it has the
    code; in a room it says how to ask for it."""
    if course not in chat.path.courses or finished == LEVELS[-1]:
        return ""
    level = LEVELS[LEVELS.index(finished) + 1]
    try:
        # Read from what is STORED: the level is open only when the credit of the one before it is there.
        step = next_step(chat.path, await tokens.of_hero(chat.scope, hero),
                         await tokens.of_contact(chat.scope, contact), PathRequest(course, level), hero=hero)
        if step.state != CODE:
            return ""
        term = await chat.term_of(hero)
        if is_out(term):
            return await _out(chat, private)
        block = await _opened(chat, step, private, "path.level_open", tokens=tokens, hero=hero,
                              contact=contact, today=today, round=term.round)
    except Exception as exc:
        return await _try_again(chat, BY_DELIVERY, exc)
    chat.tell("path_opened", by=BY_DELIVERY, where=_where(private), level=level)
    return block


async def course_opened(chat: PathChat, *, course: str, hero: int, private: bool,
                        members: "Optional[MembersStore]", economy: "Optional[EconomyPort]",
                        tokens: TokenStore, contact: str, today: date) -> str:
    """The block the reply to a GENUINE certificate of ``course`` gains: the course after it is open. It is
    stored first, and pasting the certificate again finds the same opening with the same code.

    After the last course nothing opens, and in private the block is the offer of the last exam. ``""`` when
    there is nothing to say: the certificate is not of the ACTIVE member who pasted it, that member still owes
    a loan (their certificate waits for it), or the course is not finished. When the book cannot say whether
    they owe, nothing opens and it is ``path.try_again``."""
    last = course == chat.path.courses[-1] and private and chat.invites is not None
    if (chat.path.after(course) is None and not last) or members is None:
        return ""
    try:
        member = await members.by_contact(chat.scope, contact)
        if member is None or member.scope != chat.scope or member.hero != hero \
                or member.state != STATE_ACTIVE:
            return ""
        waits = await certificate_waits(economy, chat.scope, hero, events=chat.events)
        if waits is None:
            return await chat.say("path.try_again")
        if waits:
            return ""
        if last:
            return (await chat.invitation(contact, FINAL_EXAM)).strip()
        term = await chat.term_of(hero)
        if is_out(term):
            return await _out(chat, private)
        after = await open_next(chat.path, course, tokens=tokens, scope=chat.scope, hero=hero,
                                contact=contact, today=today, round=term.round)
        if after is None:
            return ""
        block = await _opened(chat, PathStep(CODE, course=after, level=LEVELS[0]), private,
                              "path.course_open", tokens=tokens, hero=hero, contact=contact, today=today,
                              round=term.round)
    except Exception as exc:
        return await _try_again(chat, BY_CERTIFICATE, exc)
    chat.tell("path_opened", by=BY_CERTIFICATE, where=_where(private), level=LEVELS[0])
    return block


async def with_level_opened(text: str, chat: "Optional[PathChat]", *, level: str,
                            complete: "Collection[str]", course: str, private: bool, tokens: TokenStore,
                            hero: int, contact: str, today: date) -> str:
    """``text``, the reply that closes a delivery, with the block of the level that ``level`` opened. It is
    ``text`` itself when there is no path or the delivery did not finish ``level``.

    ``level`` is the highest one the delivery is ABOUT. A delivery has every earlier level in it too, and
    those opened the ones after them when they were delivered."""
    if chat is None or level not in complete:
        return text
    block = await level_opened(chat, course=course, finished=level, private=private, tokens=tokens, hero=hero,
                               contact=contact, today=today)
    return f"{text}\n\n{block}" if block else text


async def code_block(chat: PathChat, step: PathStep, *, tokens: TokenStore, hero: int, contact: str,
                     today: date, round: int = 1) -> str:
    """The code of an open step, for the member and for a PRIVATE chat. Under the first code of a course goes
    the offer of its exam, because that is where a member may still choose the exam instead."""
    code, due_on = await step_code(chat.path, step, tokens=tokens, scope=chat.scope, hero=hero,
                                   contact=contact, today=today, round=round)
    text = await chat.say("path.code", level=chat.level_name(step.level),
                          course=await chat.course_name(step.course),
                          deadline=chat.texts.words(chat.language).day(due_on), code=code)
    return text + (await chat.invitation(contact, step.course) if step.level == LEVELS[0] else "")


# ── the parts of a block ─────────────────────────────────────────────────────────────────────────────

async def _opened(chat: PathChat, step: PathStep, private: bool, key: str, *, tokens: TokenStore, hero: int,
                  contact: str, today: date, round: int) -> str:
    """The block of an open step. ``key`` is the room's line with a link, and ``<key>_no_link`` the other."""
    if private or chat.sender is not None:
        block = await code_block(chat, step, tokens=tokens, hero=hero, contact=contact, today=today,
                                 round=round)
    if private:
        return block
    if chat.sender is not None:
        # The opening is stored by now, so whatever becomes of this message the same code can be asked for.
        # One whose answer was lost is not sent again: the room then says how to ask.
        delivery = await outcome_of(chat.sender.to_contact(chat.scope, contact, block))
        chat.tell("path_private", delivery=delivery.value)
        if delivery is Delivery.DELIVERED:
            return await chat.texts.room(chat.scope, "path.sent_in_private", chat.language,
                                         level=chat.level_name(step.level),
                                         course=await chat.course_name(step.course))
    return await _in_room(chat, step, key)


async def _in_room(chat: PathChat, step: PathStep, key: str) -> str:
    """The room's line. Only a WhatsApp link can carry the phrase that says WHICH code is asked for, so on
    another channel, or with no private number, the line says what to write."""
    level, course = chat.level_name(step.level), await chat.course_name(step.course)
    written = course                       # the course, as the member will write it in private
    phrase = await chat.say("path.ask", level=level, course=written)
    if (not chat.asks_code(phrase)
            or read_request(phrase, chat.path, chat.words) != PathRequest(step.course, step.level)):
        # A name with none of the words of the course's id would ask for another code: the id instead.
        written = step.course
        phrase = await chat.say("path.ask", level=level, course=written)
    link = private_link(chat.channel, dict(chat.config), "", phrase=phrase) if chat.channel == "whatsapp" \
        else ""
    fields = {"course": course, "link": link} if link else {"course": written}
    if step.level != LEVELS[0]:            # the first level opens with its course, and is not said
        fields["level"] = level
    return await chat.texts.room(chat.scope, key if link else f"{key}_no_link", chat.language, **fields)


async def _out(chat: PathChat, private: bool) -> str:
    """For who is out nothing opens. In private they read the way back, and a room reads nothing of it."""
    return await chat.say("term.out") if private else ""


async def _try_again(chat: PathChat, by: str, exc: Exception) -> str:
    chat.tell("path_failed", by=by, error=type(exc).__name__)
    try:
        return await chat.say("path.try_again")
    except Exception:                      # the company's own texts are down too
        return chat.texts.packaged("path.try_again", chat.language)


def _where(private: bool) -> str:
    return "private" if private else "room"
