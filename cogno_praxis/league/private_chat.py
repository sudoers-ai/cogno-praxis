"""What a member reads in the private chat when they send their entry certificate, or touch the link that
brought them there.

:func:`entry_package` is the whole answer: the welcome with the code of their first steps, and the line about
the room of their title. It is also the answer to somebody who asks for a code, when the company has a course
path::

    package = await entry_package(text, entry_certificate(text), scope="scope-1", channel="telegram",
                                  contact="contact-1", now=now, ports=ports, language="en")
    package.text        # what to send, to this contact and to nobody else

* **A code is for the private chat alone.** The answer is a plain ``str``, and
  :func:`~cogno_praxis.league.texts.room_text` refuses one with a code in it. Nothing here writes to a group,
  and no code is in a ``repr`` or in what ``events`` hears.
* **Asking again gives the same code**, with its first deadline.
* **Who is blocked, or out of time, gets no code and no invitation.** A touch is decided by the same rule as
  a certificate, over the member's own record.
* ``None`` means that there is nothing to say here, and the message is an ordinary one.

Reading a message is pure: :func:`entry_certificate`, :func:`is_cut_certificate`, :func:`is_touch` and
:func:`is_touch_alone`. What is said is the application's (:data:`TEXTS`). Nothing is logged. ``events`` hears
:data:`PATH_STEP` and :data:`PATH_FAILED`, with closed words.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Protocol

from cogno_praxis.league.deadline import is_out
from cogno_praxis.league.enrollment import EntryPorts, _known, _of, _place, register_entry
from cogno_praxis.league.entry import ENTRY_VERSION, EntryDecision, decide_entry
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.issuer import issue_entry_code
from cogno_praxis.league.keys import LEVELS, Certificate, LeagueKeyError, read_certificate, read_opening_code
from cogno_praxis.league.names import name_from_phrase
from cogno_praxis.league.path import (
    CODE,
    DONE,
    NEEDS_CERTIFICATE,
    CoursePath,
    PathRequest,
    next_step,
    step_code,
)
from cogno_praxis.league.records import FINAL_EXAM, MEMBER_DECISIONS, QUEUE_SUBJECTS, Member, Term
from cogno_praxis.league.rooms import TEXTS as _ROOM_TEXTS
from cogno_praxis.league.rooms import band_without_room, room_line
from cogno_praxis.league.scan import find_tokens
from cogno_praxis.league.site_lines import SiteLabels, SponsorCodeConfig, read_site_lines
from cogno_praxis.league.stores import RoomsStore, WaitingListStore
from cogno_praxis.league.texts import Texts, TextSpec, shared

__all__ = [
    "TEXTS", "PATH_STEP", "PATH_FAILED", "OFF_PATH",
    "entry_certificate", "is_cut_certificate", "is_touch", "is_touch_alone",
    "ExamOffers", "PrivatePorts", "EntryPackage", "entry_package",
]

#: The texts this module asks for, besides those of :mod:`cogno_praxis.league.rooms`.
TEXTS = (
    TextSpec("entry.welcome", "private", ("code", "deadline"), editable=True),
    TextSpec("entry.welcome_first_band", "private", ("code", "deadline"), editable=True),
    TextSpec("entry.other_contact", "private", editable=True),
    TextSpec("entry.broken_certificate", "private", editable=True),
    TextSpec("entry.not_yet", "private"),
    TextSpec("entry.email_needed", "private"),
    TextSpec("path.needs_delivery", "private", ("level", "course", "previous")),
    TextSpec("path.course_outside", "private"),
    TextSpec("path.all_done", "private"),
    *shared("path.code", "path.try_again", "path.needs_certificate", "term.out", "entry.title_pending"),
)

#: What ``events`` hears of a member who asked for a code: ``scope``, ``state`` (a state of
#: :class:`~cogno_praxis.league.path.PathStep`, or :data:`OFF_PATH`) and ``level``, ``""`` when there is none.
PATH_STEP = "path_step"
OFF_PATH = "off_path"
#: What it hears when the step could not be read or its code not stored: ``scope``, ``by`` (``request``) and
#: ``error``, the class of the exception.
PATH_FAILED = "path_failed"


# ── what a message brings ────────────────────────────────────────────────────────────────────────────

def entry_certificate(text: object) -> "Optional[Certificate]":
    """The entry certificate in ``text``, the first one that reads, or ``None``. A certificate of a course is
    not one. With the certificates of TWO heroes there is none: a number keeps the hero it enters with, and
    nobody can tell which of them is the sender."""
    if not isinstance(text, str):
        return None
    found: "list[Certificate]" = []
    for token in find_tokens(text):
        try:
            certificate = read_certificate(token.text)
        except LeagueKeyError:
            continue                    # another code, or a wrong letter
        if certificate.version == ENTRY_VERSION:
            found.append(certificate)
    return found[0] if len({certificate.hero for certificate in found}) == 1 else None


# The hero's six characters, and the end of that group. A word of six letters has that shape too, so a digit
# is required in it, or the character of the version after it.
_CUT = re.compile(
    r"(?<![A-Za-z0-9])CERT-(?:(?=[A-Z]*[0-9])[0-9A-TV-Z]{6}(?![0-9A-Za-z])|[A-TV-Z]{6}-[4-8])", re.IGNORECASE)


def is_cut_certificate(text: object) -> bool:
    """Whether ``text`` has the beginning of a certificate and no whole one: it was cut on the way. One of the
    right length with a wrong letter is another thing, which
    :func:`~cogno_praxis.league.scan.find_tokens` reports."""
    return (isinstance(text, str) and _CUT.search(text) is not None
            and not any(token.kind == "certificate" for token in find_tokens(text)))


# What a link of :mod:`cogno_praxis.league.private_link` sends on Telegram. Any other ``/start`` is not ours.
_START = re.compile(r"/start\s+liga_[A-Za-z0-9_-]+", re.IGNORECASE)


def is_touch(text: object, *, phrase: str) -> bool:
    """Whether ``text`` came from a link of the league to the private chat: the ``/start`` of its own, or a
    message with ``phrase`` in it, which is what the link writes for the person where it cannot send one.
    With ``""`` for it only the first is known."""
    if not isinstance(text, str):
        return False
    said = " ".join(text.split())
    phrase = phrase.strip().casefold()
    return _START.fullmatch(said) is not None or (phrase != "" and phrase in said.casefold())


def is_touch_alone(text: object, *, phrase: str) -> bool:
    """Whether ``text`` is a touch and nothing else: the ``/start`` of the league, or ``phrase`` alone or with
    the reference of the link (one of :data:`~cogno_praxis.league.records.QUEUE_SUBJECTS`) after it.

    Somebody who is no member gets a fixed answer only for this. A question written around the phrase is a
    question."""
    if not isinstance(text, str):
        return False
    said = " ".join(text.split())
    phrase = " ".join(phrase.split()).casefold()
    return _START.fullmatch(said) is not None or (
        phrase != "" and said.casefold() in (phrase, *(f"{phrase} {ref}" for ref in QUEUE_SUBJECTS)))


# ── what is reached ──────────────────────────────────────────────────────────────────────────────────

class ExamOffers(Protocol):
    """The exams of one company, as a private chat knows them. ``exams(contact, hero)`` are the courses an
    exam finished, and it is ``None`` when none counts."""

    @property
    def scope(self) -> str: ...

    @property
    def exams(self) -> "Optional[Callable[[str, int], Awaitable[Collection[str]]]]": ...

    async def invitation(self, contact: str, exam: str) -> str:
        """The offer of the exam of a course, or of :data:`~cogno_praxis.league.records.FINAL_EXAM`, as the
        block that closes a reply, with what separates it. ``""`` when it is not theirs to take."""


@dataclass(frozen=True)
class PrivatePorts:
    """What the private chat reads and writes. ``labels`` are how the site writes its two lines. A league may
    have no ``rooms``, no list of who is ``waiting`` for one, no course ``path`` and no ``exams``.
    ``course_name`` says how a course is called: without it, or without an answer, it is its id."""

    entry: EntryPorts
    texts: Texts = field(repr=False)
    labels: SiteLabels
    rooms: "Optional[RoomsStore]" = field(default=None, repr=False)
    waiting: "Optional[WaitingListStore]" = field(default=None, repr=False)
    path: "Optional[CoursePath]" = None
    course_name: "Optional[Callable[[str], Awaitable[str]]]" = field(default=None, repr=False)
    exams: "Optional[ExamOffers]" = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.texts.require((*TEXTS, *_ROOM_TEXTS))


@dataclass(frozen=True)
class EntryPackage:
    """What to send, in ``text``, to the contact it was asked for and to nobody else.

    ``decision`` is ``None`` for a touch of somebody who is no member. ``created`` is whether this call made
    them one. ``code`` is the code in the text, if there is one, and ``member`` the record of who asked."""

    text: str = field(repr=False)
    decision: "Optional[EntryDecision]" = None
    created: bool = False
    code: "Optional[str]" = field(default=None, repr=False)
    member: "Optional[Member]" = None


#: What is read by whom the decision does not recognise. Every other one is about the certificate itself.
_REFUSED = {
    EntryDecision.OTHER_NUMBER: "entry.other_contact",
    EntryDecision.SENDER_HAS_OTHER_HERO: "entry.other_contact",
    EntryDecision.PENDING_EMAIL: "entry.email_needed",
    EntryDecision.TITLE_NEEDS_RECORD: "entry.title_pending",
    EntryDecision.TITLE_UNCONFIRMED: "entry.title_pending",
}


# ── the answer ───────────────────────────────────────────────────────────────────────────────────────

async def entry_package(text: str, cert: "Optional[Certificate]", *, scope: str, channel: str, contact: str,
                        now: datetime, ports: PrivatePorts, language: str, sponsor_on: bool = False,
                        codes: "Optional[SponsorCodeConfig]" = None, touch_alone: bool = False,
                        request: "Optional[PathRequest]" = None,
                        off_path: bool = False) -> "Optional[EntryPackage]":
    """The answer to ``contact``, who sent ``cert`` in ``text``, or no certificate: a touch, or a request.

    A certificate is an entry (:func:`~cogno_praxis.league.enrollment.register_entry`), with the name the site
    wrote in ``text`` and its two lines. Without one the member is looked up by ``contact``. Somebody who is
    none is told what is missing when ``touch_alone`` says they wrote nothing else, and otherwise it is
    ``None``.

    ``request`` is what a request for a code names, for a company with a path: the member reads the step they
    are at. ``off_path`` says that it names a course that is not on it. A step that is the entry's own is
    answered with the whole package.

    A member whose time is over gets no code and reads the way back. Bringing the certificate is that way.
    An error of a store is raised, except in the step of the path, which answers that it can be asked again."""
    entry = ports.entry
    _place(scope, contact, now, entry)
    if ports.exams is not None and ports.exams.scope != scope:
        raise LeagueDataError("scope_of_another")
    created = False
    code: "Optional[str]" = None
    if cert is not None:
        registered = await register_entry(
            cert, scope=scope, channel=channel, contact=contact, name=name_from_phrase(text), now=now,
            ports=entry, lines=read_site_lines(text, ports.labels), sponsor_on=sponsor_on, codes=codes)
        decision, member = registered.outcome.decision, registered.member
        created, code = registered.created, registered.code
    else:
        member = _of(scope, await entry.members.by_contact(scope, contact))
        if member is None:
            if not touch_alone:
                return None
            return EntryPackage(await ports.texts.render(scope, "entry.not_yet", language))
        # As if they had brought the certificate of the title they hold.
        decision = decide_entry(ENTRY_VERSION, member.title, member.age_band, member.hero, contact,
                                _known(member), member.hero, entry.policy).decision
        if member.contact != contact:
            member = None

    async def fixed(key: str) -> EntryPackage:
        return EntryPackage(await ports.texts.render(scope, key, language), decision, created, None, member)

    if member is None or decision.value not in MEMBER_DECISIONS:
        return await fixed(_REFUSED.get(decision, "entry.broken_certificate"))
    term = Term() if entry.term is None else await entry.term.read(member.hero)
    if is_out(term):
        return await fixed("term.out")
    if off_path:
        package = await fixed("path.course_outside")
        _tell(entry, PATH_STEP, scope, state=OFF_PATH, level="")
        return package
    if ports.path is not None and request is not None:
        answer = await _step(ports.path, request, member, now, ports, language, term.round)
        if answer is not None:
            return EntryPackage(answer[0], decision, created, answer[1], member)

    if code is None:
        code = await issue_entry_code(member, scope=scope, tokens=entry.tokens, entry=entry.entry,
                                      policy=entry.policy, term=term)
    no_room_bands = entry.policy.no_room_bands
    said: "list[str]" = []
    if code is not None:
        key = "entry.welcome_first_band" if band_without_room(member, no_room_bands) else "entry.welcome"
        # The deadline is the one in the code: a policy that changed since does not move it.
        said.append(await ports.texts.render(
            scope, key, language, code=code,
            deadline=ports.texts.words(language).day(read_opening_code(code).due_on)))
    said.append(await room_line(
        member, channel=channel, now=now, no_room_bands=no_room_bands, rooms=ports.rooms,
        waiting=ports.waiting, texts=ports.texts, language=language))
    whole = "\n".join(line for line in said if line)
    return EntryPackage(whole, decision, created, code, member) if whole else None


async def _step(path: CoursePath, request: PathRequest, member: Member, now: datetime, ports: PrivatePorts,
                language: str, round: int) -> "Optional[tuple[str, Optional[str]]]":
    """What a member who asks for a code reads, and the code in it. ``None`` for the step that is the entry's.

    It never raises. What fails is ``path.try_again``: a code that was not stored is not given, and no level
    is said to be open."""
    scope, hero, contact, texts, exams = member.scope, member.hero, member.contact, ports.texts, ports.exams

    async def course(id: str) -> str:
        return (await ports.course_name(id) if ports.course_name is not None else "") or id

    def level(id: str) -> str:
        return texts.words(language).word("level", id)

    code: "Optional[str]" = None
    try:
        tokens = ports.entry.tokens
        passed = await exams.exams(contact, hero) if exams is not None and exams.exams is not None else ()
        step = next_step(path, await tokens.of_hero(scope, hero), await tokens.of_contact(scope, contact),
                         request, passed, hero=hero)
        if step.state == CODE:
            if path.is_entry(step.course, step.level):
                return None
            code, until = await step_code(path, step, tokens=tokens, scope=scope, hero=hero, contact=contact,
                                          today=now.date(), round=round)
            text = await texts.render(
                scope, "path.code", language, level=level(step.level), course=await course(step.course),
                deadline=texts.words(language).day(until), code=code)
        elif step.state == NEEDS_CERTIFICATE:
            text = await texts.render(scope, "path.needs_certificate", language,
                                      next=await course(step.next), course=await course(step.course))
        elif step.state == DONE:
            text = await texts.render(scope, "path.all_done", language)
        else:
            text = await texts.render(
                scope, "path.needs_delivery", language, level=level(step.level),
                course=await course(step.course), previous=level(step.previous))
        if exams is not None:
            # Under the first code of a course, its exam: that is where they may still choose it instead. And
            # under whatever is read by who asks for «my code», the last one, when it is theirs to take.
            if step.state == CODE and step.level == LEVELS[0]:
                text += await exams.invitation(contact, step.course)
            if request == PathRequest():
                text += await exams.invitation(contact, FINAL_EXAM)
    except Exception as exc:
        _tell(ports.entry, PATH_FAILED, scope, by="request", error=type(exc).__name__)
        try:
            return await texts.render(scope, "path.try_again", language), None
        except Exception:                      # the company's own texts are down too
            return texts.packaged("path.try_again", language), None
    _tell(ports.entry, PATH_STEP, scope, state=step.state, level=step.level)
    return text, code


def _tell(entry: EntryPorts, event: str, scope: str, **fields: object) -> None:
    if entry.events is not None:
        entry.events(event, {"scope": scope, **fields})
