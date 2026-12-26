"""The conversation of a delivery: a member pastes the code of their work, answers one question about it, and
gets the codes of their coins.

There is no model in it. Every step is a rule, every text is asked for by its key, and the application hands
in all that is outside: the stores, the questions, the channel and the clock (:class:`DeliveryPorts`)::

    from cogno_praxis.league.delivery import PRIVATE_ROOM, DeliveryPorts, Student, handle

    ports = DeliveryPorts(scope="scope-1", tokens=store, banks=read_banks, members=members, sender=sender,
                          texts=texts, language="en", now=now, config=config, badges=badges, items=items)
    reply = await handle(text, student=Student("contact-1", "Ana"), room="room-a", state=state, ports=ports)
    reply.text           # what the room reads, or None: this message is not the league's
    reply.private        # what became of the message sent to Ana alone, or None: there was none

* **One delivery is credited once.** The event of a work credit is the hero, the course, the level and the
  total, and the event of a question the hero, the course and the level. The same code again gives the same
  codes back.
* **A code is credited only to its owner.** It carries a hero, and that has to be the hero of who pastes it:
  by their e-mail, and by the league's record of the contact. When neither can tell, nothing is credited
  (:attr:`DeliveryPorts.unknown_owner`). In a private chat only the record of an active member counts.
* **The question is taken before it is answered.** :meth:`QuestionState.take` is atomic, so of two answers at
  once one is graded, and what is sent to the member is sent by that one. A place among those a release asks
  is taken before the question opens.
* **What is private goes to the person who spoke, in private.** The right option, the reason and a price
  never go in a room, and whatever a room reads passes
  :func:`~cogno_praxis.league.texts.room_text`. A message whose answer was lost is said in
  :attr:`Reply.private` and is not sent again.
* **What cannot be checked credits nothing.** A store, a bank or a book that fails is ``delivery.try_again``.

The same conversation runs in a member's private chat, with :data:`PRIVATE_ROOM` as its room. The other half,
what follows an answer, is :mod:`cogno_praxis.league.answer`.

**The open question** is one JSON document a person, kept by the application behind :class:`QuestionState`.
There are questions open at any time, so its keys do not change. It has the right letter, so nobody shows it
or logs it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, NamedTuple, Optional, Protocol, TypeGuard, runtime_checkable

from cogno_praxis.league._book_reads import CheckedBook, open_loan
from cogno_praxis.league.awards import TEXTS as AWARD_TEXTS
from cogno_praxis.league.awards import BadgeNumbers, award_badge, badges_held, check_certificate
from cogno_praxis.league.book import Economy, pending_purchase, post_credits
from cogno_praxis.league.coins import coin_credit
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import (
    CALL_IDS,
    LEVEL_BY_LETTER,
    LEVELS,
    CreditKind,
    DeliveryKey,
    LeagueKeyError,
    OpeningCode,
    OwnerMatch,
    check_owner,
    discipline_token,
    make_credit_code,
    read_delivery,
)
from cogno_praxis.league.path_chat import PathChat, course_opened, with_level_opened
from cogno_praxis.league.ports import Delivery, EconomyPort, Events, Now, Sender, outcome_of
from cogno_praxis.league.question_bank import (
    LETTERS,
    BankQuestion,
    BankUnavailable,
    QuestionBank,
    QuestionBanks,
    options_lines,
)
from cogno_praxis.league.records import STATE_ACTIVE
from cogno_praxis.league.scan import Token, find_tokens, parse_choice
from cogno_praxis.league.stores import MembersStore
from cogno_praxis.league.texts import RoomTextRefused, Texts, TextSpec, room_text, shared
from cogno_praxis.league.tokens import (
    CREDIT,
    LEAGUE_COURSE,
    OPENING,
    REASON_QUESTION,
    REASON_WORK,
    LeagueToken,
    TokenRefused,
    TokenStore,
    credit_of,
)

__all__ = [
    "PRIVATE_ROOM", "TEXTS", "DELIVERY_RESULTS", "ANSWER_RESULTS",
    "DeliveryDefaults", "DeliveryConfig", "delivery_config", "question_coins",
    "Student", "Reply", "QuestionState", "ItemWords", "DeliveryPorts", "OpenQuestion", "read_open_question",
    "handle",
]

#: The «room» of what is delivered in a member's private chat: where its question is asked, and the group its
#: credits are stored under. Stored: the word does not change.
PRIVATE_ROOM = "liga:privado"

TEXTS = (
    *shared("delivery.try_again"),
    # why nothing was credited
    TextSpec("delivery.one_code_per_message", "room"),
    TextSpec("delivery.broken_code", "room"),
    TextSpec("delivery.opening_pasted", "room"),
    TextSpec("delivery.credit_pasted", "room"),
    TextSpec("delivery.course_not_here", "room"),
    TextSpec("delivery.other_person", "room"),
    TextSpec("delivery.no_registration", "room"),
    TextSpec("delivery.no_open_level", "room"),
    TextSpec("delivery.no_open_level_private", "private"),
    TextSpec("economy.buy_first", "private", ("course", "price", "free")),
    # the question
    TextSpec("delivery.question", "room", ("name", "course", "level", "item")),
    TextSpec("delivery.how_to_answer", "room", ("deadline",)),
    TextSpec("delivery.second_question", "room"),
    TextSpec("delivery.how_to_answer_again", "room"),
    TextSpec("delivery.room_pays_more", "private", ("here", "room")),
    TextSpec("delivery.letter_only", "room"),
    TextSpec("delivery.no_question_open", "room"),
    # the codes
    TextSpec("delivery.right", "room", ("name",)),
    TextSpec("delivery.wrong", "room", ("name",)),
    TextSpec("delivery.work_only", "room", ("name",)),
    TextSpec("delivery.work_no_question_today", "room", ("name",)),
    TextSpec("delivery.work_round_over", "room", ("name",)),
    TextSpec("delivery.already_one", "room", ("course", "level")),
    TextSpec("delivery.already_many", "room", ("course",)),
    TextSpec("delivery.work_block", "room", ("level", "coins", "code")),
    TextSpec("delivery.question_block", "room", ("coins", "code")),
    TextSpec("badge.second_try", "room", ("code",)),
    TextSpec("badge.referral", "room", ("name", "code")),
    # the explanation, and what a room is told of it
    TextSpec("delivery.explain", "private", ("name", "course", "level")),
    TextSpec("delivery.explain_right", "private", ("option",)),
    TextSpec("delivery.explain_why", "private", ("reason",)),
    TextSpec("delivery.explain_material", "private", ("material",)),
    TextSpec("delivery.explain_end", "private"),
    TextSpec("delivery.private_sent_right", "room"),
    TextSpec("delivery.private_sent_wrong", "room"),
    TextSpec("delivery.private_failed", "room"),
)

#: The ``result`` of what ``events`` hears as ``delivery``: a code was pasted.
DELIVERY_RESULTS = ("two_codes", "broken", "opening_pasted", "credit_pasted", "unknown_course", "unverified",
                    "other_person", "no_registration", "nothing", "already", "not_bought", "round_over",
                    "no_question", "question")
#: The ``result`` of what it hears as ``answer``: something was said with a question open, or a letter with
#: none.
ANSWER_RESULTS = ("no_question", "not_a_letter", "unreadable", "not_graded", "right", "wrong")


# ── the numbers ──────────────────────────────────────────────────────────────────────────────────────

def _share(value: object) -> "Optional[float]":
    """A fraction in ``(0, 1]``, or ``None`` when it is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        return None
    return float(value)


@dataclass(frozen=True, kw_only=True)
class DeliveryConfig:
    """What a delivery of one company is worth and how long its question is open.

    * ``question_share`` is what a question answered at once is worth, as a part of the level's coins per hour
      (the ``hours`` of the opening). ``second_share`` is the part of that a second try is worth, and
      ``private_share`` the part when it is asked in private;
    * a question is open for ``open_seconds``. Those a member missed are remembered for ``seen_seconds``, and so
      is a second try nobody answered: it comes back as a second try;
    * ``quota`` is how many members of each release are asked. With 0 everybody is, whatever the day."""

    question_share: float
    second_share: float
    private_share: float
    open_seconds: int
    seen_seconds: int
    quota: int = 0

    def __post_init__(self) -> None:
        if any(_share(one) is None for one in (self.question_share, self.second_share, self.private_share)):
            raise ValueError("a share is above 0 and up to 1")
        if any(type(n) is not int or n < 1 for n in (self.open_seconds, self.seen_seconds)):
            raise ValueError("the seconds are whole, and at least 1")
        if type(self.quota) is not int or self.quota < 0:
            raise ValueError("the quota is a whole number")


@dataclass(frozen=True, kw_only=True)
class DeliveryDefaults:
    """What the application gives a company that wrote down nothing. ``quota`` is only for one that asks for a
    limit and does not say which, and ``max_quota`` is the highest it may say."""

    question_share: float
    second_share: float
    private_share: float
    open_seconds: int
    seen_seconds: int
    quota: int
    max_quota: int

    def __post_init__(self) -> None:
        DeliveryConfig(question_share=self.question_share, second_share=self.second_share,
                       private_share=self.private_share, open_seconds=self.open_seconds,
                       seen_seconds=self.seen_seconds, quota=self.quota)
        if type(self.max_quota) is not int or not 1 <= self.quota <= self.max_quota:
            raise ValueError("the quota is at least 1, and not above max_quota")


def delivery_config(data: object, *, defaults: DeliveryDefaults) -> DeliveryConfig:
    """Read the ``question`` and ``quota`` blocks of a configuration. It never raises: a share that is not one
    is the default's. With no ``quota`` block there is no limit; in one, 0 or less is no limit, and what is
    not a whole number is the default's::

        {"question": {"hours": 0.4, "second_try": 0.25, "private": 0.8}, "quota": {"first": 12}}"""
    given = data if isinstance(data, Mapping) else {}
    question, limit = given.get("question"), given.get("quota")
    question = question if isinstance(question, Mapping) else {}
    quota = 0
    if isinstance(limit, Mapping):
        first = limit.get("first")
        quota = min(max(0, first), defaults.max_quota) if type(first) is int else defaults.quota
    return DeliveryConfig(
        question_share=_share(question.get("hours")) or defaults.question_share,
        second_share=_share(question.get("second_try")) or defaults.second_share,
        private_share=_share(question.get("private")) or defaults.private_share,
        open_seconds=defaults.open_seconds, seen_seconds=defaults.seen_seconds, quota=quota)


def _half_up(value: float) -> int:
    return int(value + 0.5)


def question_coins(rate: int, attempt: int, config: DeliveryConfig, *, private: bool = False) -> int:
    """The coins of a right answer. ``rate`` is the coins per hour of the level, as its opening says it. Each
    share is of the number before it, and each one is rounded, a half up."""
    coins = _half_up(max(0, rate) * config.question_share)
    if private:
        coins = _half_up(coins * config.private_share)
    return coins if attempt <= 1 else _half_up(coins * config.second_share)


# ── who, where and with what ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Student:
    """Who wrote the message, as the application resolved them: the opaque id of the contact, the name they
    are called by, and their e-mails, which are only compared with the hero of a code."""

    id: str = field(repr=False)
    name: str = field(repr=False)
    emails: "tuple[str, ...]" = field(default=(), repr=False)


@dataclass(frozen=True)
class Reply:
    """What a message is answered with. ``text`` is ``None`` when there is nothing to say where it was
    written. ``private`` is what became of the message sent to this person alone, the explanation of an answer
    or the price of a course, and ``None`` when there was none. Nothing sends one again: one that did not
    arrive is for the application to deal with."""

    text: "Optional[str]" = field(default=None, repr=False)
    private: "Optional[Delivery]" = None


@runtime_checkable
class QuestionState(Protocol):
    """The ONE open question of a person, bound by the application to the company, the channel and the person.
    It is not bound to a room: where a question was asked is in the document. What it keeps has the right
    letter in it, so it is never shown or logged."""

    async def save(self, blob: str, *, ttl_s: int) -> None:
        """Keep the document for ``ttl_s`` seconds, in the place of the one that was there."""

    async def take(self) -> "Optional[str]":
        """Return the document and remove it, in one atomic step: of two calls at once, one gets it."""


@dataclass(frozen=True)
class ItemWords:
    """What the documents of questions write before the id of a step and of a call, so that a question can be
    about something the member did. An open question has them in it."""

    step: str
    call: str

    def __post_init__(self) -> None:
        if not all(isinstance(word, str) and word.strip() for word in (self.step, self.call)):
            raise ValueError("a step and a call have a word each")

    def done(self, key: DeliveryKey) -> "tuple[str, ...]":
        """Everything a delivery shows done."""
        return (*(f"{self.step} {step.item_id}" for step in key.steps if step.done),
                *(f"{self.call} {call.item_id}" for call in key.calls if call.state == 2))


@dataclass(frozen=True, kw_only=True)
class DeliveryPorts:
    """All a conversation of one company reaches. It is refused when the package of texts has not every text
    this module and :mod:`~cogno_praxis.league.awards` ask for.

    * ``banks`` reads the questions and raises
      :class:`~cogno_praxis.league.question_bank.BankUnavailable` when it cannot;
    * ``members`` is the league's record of who is who. Without it a private delivery credits nothing;
    * ``economy`` is the token book, and ``prices`` what a course costs in it. Without them no coin is booked
      and no course waits to be bought;
    * ``path`` is the course path, bound to this message.

    Two options are weaker, are armed only by ``True``, and are for an application that already works so.
    ``unknown_owner`` credits, in a room, a code nobody can tell the owner of: the contact has no e-mail and
    the league has no record of them, so it may be anybody's. ``openings_of_others`` lets a delivery count a
    level opened with the personal code of another hero, which skips the order of a path."""

    scope: str
    tokens: TokenStore = field(repr=False)
    banks: "Callable[[], Awaitable[QuestionBanks]]" = field(repr=False)
    members: "Optional[MembersStore]" = field(repr=False)
    sender: Sender = field(repr=False)
    texts: Texts = field(repr=False)
    language: str
    now: Now = field(repr=False)
    config: DeliveryConfig
    badges: BadgeNumbers
    items: ItemWords
    economy: "Optional[EconomyPort]" = field(default=None, repr=False)
    prices: "Optional[Economy]" = field(default=None, repr=False)
    path: "Optional[PathChat]" = field(default=None, repr=False)
    events: "Optional[Events]" = field(default=None, repr=False)
    unknown_owner: bool = False
    openings_of_others: bool = False

    def __post_init__(self) -> None:
        if not (isinstance(self.scope, str) and self.scope.strip()):
            raise ValueError("a delivery belongs to a company")
        if self.path is not None and self.path.scope != self.scope:
            raise ValueError("the path is of another company")
        self.texts.require((*TEXTS, *AWARD_TEXTS))

    def moment(self) -> datetime:
        """The time, which has to know its zone: the day of a delivery is the company's."""
        moment = self.now()
        if moment.utcoffset() is None:
            raise LeagueDataError("zone_required")
        return moment

    def say(self, key: str, **values: str) -> str:
        return self.texts.packaged(key, self.language, **values)

    def level_name(self, level: str) -> str:
        return self.texts.words(self.language).word("level", level)

    def tell(self, event: str, **values: object) -> None:
        if self.events is not None:
            self.events(event, {"scope": self.scope, **values})

    def reply(self, room: str, text: str, private: "Optional[Delivery]" = None) -> Reply:
        """The only way a text becomes a reply. One for a room passes
        :func:`~cogno_praxis.league.texts.room_text`, and in place of one that does not goes
        ``delivery.try_again``."""
        if room != PRIVATE_ROOM:
            try:
                text = room_text(text)
            except RoomTextRefused:
                self.tell("room_text_refused")
                text = room_text(self.say("delivery.try_again"))
        return Reply(text, private)

    async def send(self, student: Student, text: str) -> Delivery:
        """Send ``text`` to who wrote the message, in private. It is the one send of this conversation."""
        delivery = await outcome_of(self.sender.to_contact(self.scope, student.id, text))
        self.tell("delivery_private", delivery=delivery.value)
        return delivery


# ── the open question ────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True, repr=False)
class OpenQuestion:
    """A question that waits for its answer, with everything the answer needs. ``new`` is the work that is
    credited when it closes, ``asked`` the ids this member has seen, and ``until`` when it stops waiting."""

    hero: int
    course: str
    level: str
    question: str
    letter: str
    attempt: int
    asked: "tuple[str, ...]"
    new: "Mapping[str, int]"
    items: "tuple[str, ...]"
    until: "Optional[float]"
    complete: "tuple[str, ...]"
    referrer: int
    rate: int
    room: str

    def dump(self) -> str:
        """The document, with the keys :func:`read_open_question` reads. They never change."""
        return json.dumps({
            "hero": self.hero, "curso": self.course, "nivel": self.level, "pid": self.question,
            "letra": self.letter, "tentativa": self.attempt, "ids": list(self.asked), "novos": dict(self.new),
            "itens": list(self.items), "ate": self.until, "completos": list(self.complete),
            "indicou": self.referrer, "taxa": self.rate, "sala": self.room})


def _ran_out(attempt: object, until: "Optional[float]", now: datetime) -> bool:
    """Whether a second try let its time go by. It is still stored, to be a second try when it comes back. A
    first one is not: the store forgets it with its time."""
    return attempt == 2 and until is not None and until <= now.timestamp()


def _document(blob: "Optional[str]") -> "dict[str, Any]":
    try:
        read = json.loads(blob) if blob else None
    except ValueError:
        return {}
    return read if isinstance(read, dict) else {}


def _strings(value: object) -> "TypeGuard[list[str]]":
    return isinstance(value, list) and all(isinstance(one, str) for one in value)


def _count(value: object, least: int = 0) -> bool:
    return type(value) is int and value >= least


#: No question is open until later than this, in seconds: it is thousands of years away.
_FAR = 1e11


def _until(document: "Mapping[str, Any]") -> "Optional[float]":
    until = document.get("ate")
    if isinstance(until, bool) or not isinstance(until, (int, float)) or not 0 < until < _FAR:
        return None
    return float(until)


def read_open_question(blob: "Optional[str]") -> "Optional[OpenQuestion]":
    """Read a stored question. ``None`` when there is none, when it is only the mark of a closed one, and when
    any part of it cannot be read: half a question is not graded."""
    d = _document(blob)
    if not d or d.get("fechada") is True:
        return None
    new, asked, items = d.get("novos"), d.get("ids", []), d.get("itens", [])
    referrer, rate = d.get("indicou") or 0, d.get("taxa") or 0
    # One written before ``completos`` existed says only that the steps of the first level were all done.
    complete = d.get("completos", [LEVELS[0]] if d.get("trilha") is True else []) or []
    if not (_count(d.get("hero"), 1) and _count(referrer) and _count(rate)
            and _count(d.get("tentativa"), 1) and d["tentativa"] <= 2
            and d.get("nivel") in LEVELS and isinstance(d.get("letra"), str) and len(d["letra"]) == 1
            and d["letra"] in LETTERS and all(isinstance(d.get(key), str) for key in ("curso", "pid"))
            and isinstance(new, dict) and all(level in LEVELS and _count(n, 1) for level, n in new.items())
            and _strings(asked) and _strings(items) and _strings(complete)):
        return None
    return OpenQuestion(
        hero=d["hero"], course=d["curso"], level=d["nivel"], question=d["pid"], letter=d["letra"],
        attempt=d["tentativa"], asked=tuple(asked), new=dict(new), items=tuple(items), until=_until(d),
        complete=tuple(level for level in LEVELS if level in complete), referrer=referrer, rate=rate,
        room=str(d.get("sala") or ""))


class _Seen(NamedTuple):
    hero: int
    course: str
    ids: "tuple[str, ...]"


def _read_seen(blob: "Optional[str]") -> "Optional[_Seen]":
    """The mark a missed question leaves in its place: whose it was, and the questions they have seen."""
    d = _document(blob)
    if d.get("fechada") is not True or not _count(d.get("hero"), 1) or not isinstance(d.get("curso"), str) \
            or not _strings(d.get("ids")):
        return None
    return _Seen(d["hero"], d["curso"], tuple(d["ids"]))


async def put_back(state: QuestionState, blob: str, ports: DeliveryPorts) -> None:
    """Keep a document for the time it has LEFT: looking at a question gives nobody more. A second try is kept
    for ``seen_seconds`` longer, with no more time to be answered (:func:`_ran_out`)."""
    document, config = _document(blob), ports.config
    until = _until(document)
    left = int(until - ports.moment().timestamp()) if until is not None else config.open_seconds
    if document.get("tentativa") == 2 and until is not None:
        left = min(left, config.open_seconds) + config.seen_seconds
    else:
        left = min(left, max(config.open_seconds, config.seen_seconds))
    await state.save(blob, ttl_s=max(1, left))


async def _open_in(room: str, state: QuestionState, ports: DeliveryPorts) -> "Optional[str]":
    """Take the question that was asked in ``room``. One asked elsewhere is answered where it was asked, the
    mark of a closed one is no question, and neither is one whose time is over: all are put back."""
    blob = await state.take()
    if blob is None:
        return None
    document = _document(blob)
    if (document.get("fechada") is not True and document.get("sala") in (None, "", room)
            and not _ran_out(document.get("tentativa"), _until(document), ports.moment())):
        return blob
    await put_back(state, blob, ports)
    return None


async def remember_seen(state: QuestionState, question: OpenQuestion, ports: DeliveryPorts) -> None:
    """Leave the mark of a question that was missed, so a later delivery does not ask one whose answer the
    member has read. The credits are out already, so a failure costs at worst a question asked twice."""
    try:
        await put_back(state, json.dumps({
            "fechada": True, "hero": question.hero, "curso": question.course,
            "ids": sorted({*question.asked, question.question}),
            "ate": ports.moment().timestamp() + ports.config.seen_seconds}), ports)
    except Exception as exc:
        ports.tell("seen_not_kept", error=type(exc).__name__)


# ── the texts of more than one line ──────────────────────────────────────────────────────────────────

def joined(blocks: "Iterable[str]") -> str:
    """The blocks of a reply, a blank line apart, so that a channel that cuts a long message cuts between
    them. A code is alone in its line."""
    return "\n\n".join(block for block in blocks if block)


def question_text(ports: DeliveryPorts, question: BankQuestion, options: "Sequence[str]", *, room: str,
                  level: str, attempt: int, rate: int, name: str, course: str) -> str:
    """The question, as it is asked. Only a first try says of whom, of what course and of what level."""
    if attempt == 1:
        head = ports.say("delivery.question", name=name, course=course, level=ports.level_name(level),
                         item=question.item)
        duration = ports.texts.words(ports.language).duration(ports.config.open_seconds)
        how = ports.say("delivery.how_to_answer", deadline=duration)
    else:
        head, how = ports.say("delivery.second_question"), ports.say("delivery.how_to_answer_again")
    note = ""
    if room == PRIVATE_ROOM:
        here = question_coins(rate, attempt, ports.config, private=True)
        there = question_coins(rate, attempt, ports.config)
        if there > here > 0:
            note = ports.say("delivery.room_pays_more", here=str(here), room=str(there))
    return joined([head, question.statement, options_lines(options), how, note])


# ── the credits ──────────────────────────────────────────────────────────────────────────────────────

_KINDS = {REASON_WORK: CreditKind.WORK, REASON_QUESTION: CreditKind.QUESTION}


def credit_code(row: LeagueToken) -> str:
    """The code of a credit, for the member's application."""
    return make_credit_code(hero=row.hero, discipline_id=row.course, level=row.level, kind=_KINDS[row.reason],
                            value=row.value, number=row.number)


def credit_block(row: LeagueToken, ports: DeliveryPorts) -> str:
    """A credit as a member reads it: what it is for, what it is worth in all, and its code."""
    if row.reason == REASON_WORK:
        return ports.say("delivery.work_block", level=ports.level_name(row.level), coins=str(row.value),
                         code=credit_code(row))
    return ports.say("delivery.question_block", coins=str(row.value), code=credit_code(row))


async def _credit(ports: DeliveryPorts, asked: LeagueToken) -> LeagueToken:
    """Issue one credit, and refuse a row that is not the one that was asked for: its code would be somebody
    else's. The value is the store's, which has the highest total of a level."""
    row = await ports.tokens.issue(asked)
    if any(getattr(row, name) != getattr(asked, name)
           for name in ("scope", "kind", "reason", "hero", "course", "level")):
        raise TokenRefused("the store answered with another token")
    return row


async def credit_work(ports: DeliveryPorts, *, student: Student, room: str, hero: int, course: str,
                      new: "Mapping[str, int]", complete: "Sequence[str]") -> "list[LeagueToken]":
    """Credit the work of each level in ``new`` with the total it reached, and return the credits. A level in
    ``complete`` was delivered whole, and its credit says so."""
    return [await _credit(ports, LeagueToken(
        ports.scope, CREDIT, f"t:{hero}:{course}:{level}:{new[level]}", group=room, contact=student.id,
        hero=hero, course=course, level=level, value=new[level], reason=REASON_WORK,
        complete=level in complete)) for level in sorted(new, key=LEVELS.index)]


async def credit_question(ports: DeliveryPorts, *, student: Student, room: str, hero: int, course: str,
                          level: str, coins: int) -> LeagueToken:
    """Credit the question of a level, one for each hero, and return the credit."""
    return await _credit(ports, LeagueToken(
        ports.scope, CREDIT, f"p:{hero}:{course}:{level}", group=room, contact=student.id, hero=hero,
        course=course, level=level, value=coins, reason=REASON_QUESTION))


async def book_credits(ports: DeliveryPorts, hero: int) -> None:
    """Post the hero's credits to the token book, each one once, repaying the loan they have open. It comes
    after the codes are made and never holds the reply: what fails is told to ``events``, and is posted by the
    next delivery or by the application's own run.

    A credit is posted once, so one posted without the terms of the loan would never repay it. When nobody can
    say whether they have a loan, or the book has a debt whose terms are lost or are not the ones it was made
    with, nothing is posted now (``BookUnreadable``): a person puts the loan right, or the periodic run writes
    its terms again."""
    if ports.economy is None:
        return
    try:
        credits = [credit for row in await ports.tokens.of_hero(ports.scope, hero)
                   if (credit := credit_of(row)) is not None]
        if not credits:
            return
        member = await ports.members.by_hero(ports.scope, hero) if ports.members is not None else None
        async with ports.economy.hero_lock(ports.scope, hero):
            book = CheckedBook(ports.economy.ledger(ports.scope))
            contract = await open_loan(book, getattr(member, "loan", None), scope=ports.scope, hero=hero)
            posted = await post_credits(book, hero=hero, credits=credits, contract=contract)
        if posted < len(credits):
            ports.tell("credits_not_booked", n=len(credits) - posted)
    except Exception as exc:
        ports.tell("booking_failed", error=type(exc).__name__)


async def referral_block(ports: DeliveryPorts, referrer: int, *, student: Student, room: str, course: str,
                         level: str) -> "list[str]":
    """The badge of who brought this member (``referrer``, 0 for nobody), when it is given now."""
    code = await award_badge(ports.badges.referral, tokens=ports.tokens, scope=ports.scope, group=room,
                             contact=student.id, hero=referrer, course=course, level=level,
                             events=ports.events) if referrer else None
    return [ports.say("badge.referral", name=student.name, code=code)] if code else []


# ── the message ──────────────────────────────────────────────────────────────────────────────────────

async def handle(text: str, *, student: Student, room: str, state: QuestionState, ports: DeliveryPorts,
                 avoid_statement: "Optional[str]" = None) -> Reply:
    """Answer ONE message, or say that it is not the league's (``Reply(None)``).

    ``text`` is as it was written: a delivery, another code of the league, the letter that answers a question,
    or anything else. With a question open here, anything else is told that a letter is expected, and the
    question stays. In :data:`PRIVATE_ROOM` it is the person's ordinary conversation, and only a code or a
    letter with a question open there is answered. ``avoid_statement`` is the last question this room read, so
    the next member is not asked the same.

    Call it for one message of a person at a time. It does not raise for what fails: that is
    ``delivery.try_again``, and ``events`` hears the class of the error. A
    :class:`~cogno_praxis.league.errors.LeagueDataError` is for a call that does not say who wrote, or where,
    or in which zone the day is."""
    if not all(isinstance(value, str) and value.strip() for value in (student.id, room)):
        raise LeagueDataError("destination_required")
    ports.moment()
    try:
        return await _dispatch(text, student, room, state, ports, avoid_statement)
    except Exception as exc:
        ports.tell("delivery_failed", error=type(exc).__name__)
        return ports.reply(room, ports.say("delivery.try_again"))


async def _dispatch(text: str, student: Student, room: str, state: QuestionState, ports: DeliveryPorts,
                    avoid_statement: "Optional[str]") -> Reply:
    def refused(result: str, key: str) -> Reply:
        ports.tell("delivery", result=result, level="", levels=0)
        return ports.reply(room, ports.say(key))

    codes = find_tokens(text)
    deliveries = [code for code in codes if code.kind == "delivery"]
    if len(deliveries) > 1:
        return refused("two_codes", "delivery.one_code_per_message")
    if deliveries:
        if not deliveries[0].crc_ok:
            return refused("broken", "delivery.broken_code")
        return await _deliver(deliveries[0], student, room, state, ports, avoid_statement, refused)
    certificate = next((code for code in codes if code.kind == "certificate"), None)
    if certificate is not None:
        return await _certificate(certificate, student, room, ports)
    if any(code.kind == "opening" for code in codes):
        return refused("opening_pasted", "delivery.opening_pasted")
    if codes:
        return refused("credit_pasted", "delivery.credit_pasted")

    letter = parse_choice(text)
    private = room == PRIVATE_ROOM
    if private and letter is None:
        return Reply(None)
    try:
        blob = await _open_in(room, state, ports)
    except Exception as exc:
        if not private:
            raise
        # A letter may be anything in a private chat, so a store that is down does not take the message.
        ports.tell("delivery_failed", error=type(exc).__name__)
        return Reply(None)
    if letter is not None and blob is not None:
        from cogno_praxis.league.answer import answer_question      # the other half, which imports this one
        return await answer_question(blob, letter, student=student, room=room, state=state, ports=ports)
    if private or (letter is None and blob is None):
        return Reply(None)
    if blob is None:
        ports.tell("answer", result="no_question", attempt=0)
        return ports.reply(room, ports.say("delivery.no_question_open"))
    await put_back(state, blob, ports)
    ports.tell("answer", result="not_a_letter", attempt=0)
    return ports.reply(room, ports.say("delivery.letter_only"))


async def _certificate(certificate: Token, student: Student, room: str, ports: DeliveryPorts) -> Reply:
    async def course_name(course: str) -> str:
        try:
            bank = (await ports.banks()).for_course(course)
        except BankUnavailable:
            return course                  # the name is only shown, and the verdict does not need it
        return bank.display_name if bank is not None else course

    async def open_course(course: str, hero: int) -> str:
        if ports.path is None:
            return ""
        return await course_opened(
            ports.path, course=course, hero=hero, private=room == PRIVATE_ROOM, members=ports.members,
            economy=ports.economy, tokens=ports.tokens, contact=student.id, today=ports.moment().date())

    verdict = await check_certificate(
        certificate, scope=ports.scope, tokens=ports.tokens, texts=ports.texts, language=ports.language,
        badges=ports.badges, course_name=course_name, now=ports.moment, open_course=open_course,
        events=ports.events)
    return Reply(None) if verdict is None else ports.reply(room, verdict)


# ── the delivery ─────────────────────────────────────────────────────────────────────────────────────

async def _refusal(hero: int, student: Student, room: str,
                   ports: DeliveryPorts) -> "Optional[tuple[str, str]]":
    """Why a code of ``hero`` credits nothing when this person pastes it, as the result and the key of the
    text, or ``None`` when it may. It is the one place that says whose code it is."""
    other, unverified = ("other_person", "delivery.other_person"), ("unverified", "delivery.try_again")
    unknown, private = ("no_registration", "delivery.no_registration"), room == PRIVATE_ROOM
    owner = check_owner(hero, student.emails)
    if owner is OwnerMatch.OTHER:
        return other
    if ports.members is None:
        if private:
            return unverified
        member = None
    else:
        try:
            member = await ports.members.by_contact(ports.scope, student.id)
        except Exception as exc:
            ports.tell("delivery_failed", error=type(exc).__name__)
            return unverified
    if member is not None and (member.scope != ports.scope or member.hero != hero):
        return other
    if private:
        return None if member is not None and member.state == STATE_ACTIVE else unknown
    if member is None and owner is OwnerMatch.UNKNOWN and ports.unknown_owner is not True:
        return unknown
    return None


def _course_of(code: Token, banks: QuestionBanks) -> "Optional[tuple[QuestionBank, DeliveryKey]]":
    """The course a delivery is of: the one whose id and steps are those the code was made with."""
    for course, bank in banks.by_course.items():
        try:
            return bank, read_delivery(code.text, discipline_id=course,
                                       step_ids=tuple(str(step) for step in bank.steps or ()))
        except LeagueKeyError:
            continue
    return None


@dataclass(frozen=True, repr=False)
class _Work:
    """What one delivery is worth: the opening each level was done with, the total of each level now, the ones
    that grew since they were credited, the credits the hero has, and the levels that are whole."""

    openings: "Mapping[str, LeagueToken]"
    totals: "Mapping[str, int]"
    credited: "Mapping[str, int]"
    new: "Mapping[str, int]"
    credits: "Sequence[LeagueToken]"
    complete: "tuple[str, ...]"


def _opening_code(row: LeagueToken, *, of_class: bool) -> OpeningCode:
    due_on = date.fromisoformat(row.due_on or "")
    return OpeningCode(
        version=1, email_token=0 if of_class else row.hero, discipline_token=discipline_token(row.course),
        level=row.level, opened_on=date.fromisoformat(row.opened_on) if row.opened_on else due_on,
        due_on=due_on, hours=row.hours, minutes=row.minutes, hint_pct=row.hint_pct, number=row.number)


async def _work_of(key: DeliveryKey, bank: QuestionBank, ports: DeliveryPorts, today: date) -> _Work:
    openings: "dict[str, LeagueToken]" = {}
    others = ports.openings_of_others is True
    for ref in key.openings:
        row = await ports.tokens.by_number(ports.scope, ref.number)
        # A number nobody issued, or issued for something else, opens nothing.
        if (row is not None and row.scope == ports.scope and row.kind == OPENING and row.course == bank.course
                and row.level == LEVEL_BY_LETTER[ref.level_letter]
                and (others or row.hero in (0, key.hero))):
            openings[row.level] = row
    # The code was checked over every step of the course. An extra one earns nothing and is not missed.
    extras = {str(step) for step in bank.extras}
    counted = replace(key, steps=tuple(step for step in key.steps if step.item_id not in extras))
    totals = coin_credit(counted, [_opening_code(row, of_class=others) for row in openings.values()],
                         arrived_on=today).per_level
    credits = await ports.tokens.of_hero(ports.scope, key.hero)
    credited = {level: await ports.tokens.credited_work(ports.scope, key.hero, bank.course, level)
                for level in totals}
    return _Work(openings, totals, credited, {n: total for n, total in totals.items() if total > credited[n]},
                 credits, _complete_levels(key, {str(step) for step in bank.steps or ()} - extras))


def _complete_levels(key: DeliveryKey, steps: "set[str]") -> "tuple[str, ...]":
    """The levels a delivery has whole: the first with every one of ``steps`` done, and there has to be one,
    and each of the others with all of its calls resolved."""
    resolved = {call.item_id for call in key.calls if call.state == 2}
    first = bool(steps) and steps <= {step.item_id for step in key.steps if step.done}
    return tuple(level for level in LEVELS if (first if level == LEVELS[0] else resolved >= {
        call for call in CALL_IDS if LEVEL_BY_LETTER[call[0]] == level}))


async def _deliver(code: Token, student: Student, room: str, state: QuestionState, ports: DeliveryPorts,
                   avoid_statement: "Optional[str]", refused: "Callable[[str, str], Reply]") -> Reply:
    found = _course_of(code, await ports.banks())
    if found is None:
        return refused("unknown_course", "delivery.course_not_here")
    bank, key = found
    course, hero, private = bank.course, key.hero, room == PRIVATE_ROOM
    refusal = await _refusal(hero, student, room, ports)
    if refusal is not None:
        return refused(*refusal)

    now = ports.moment()
    work = await _work_of(key, bank, ports, now.date())

    async def close(result: str, level: str, blocks: "Iterable[str]") -> Reply:
        ports.tell("delivery", result=result, level=level, levels=len(work.new))
        return ports.reply(room, await with_level_opened(
            joined(blocks), ports.path, level=level, complete=work.complete, course=course, private=private,
            tokens=ports.tokens, hero=hero, contact=student.id, today=now.date()))

    if not work.new:
        blocks = await _already(work, bank, hero, ports)
        if not blocks:
            return refused("nothing", f"delivery.no_open_level{'_private' if private else ''}")
        return await close("already", max(work.totals, key=LEVELS.index), blocks)

    top = max(work.new, key=LEVELS.index)
    question, over = await _choose(key, bank, top, work, state, ports, now, avoid_statement)
    # A release whose last day is over says so. Otherwise a course on sale waits to be bought: nothing is
    # credited, no place is taken, and the price is told to this person alone.
    if not over:
        price = await _price(course, hero, work.credits, ports)
        if price is not None:
            ports.tell("delivery", result="not_bought", level=top, levels=0)
            return ports.reply(room, price) if private else Reply(None, await ports.send(student, price))
    # The place is taken before the question opens, so a release never asks more members than it may.
    if question is not None and question.release is not None and not await _has_place(
            question.release, hero, student, ports):
        question, over = None, True
    # A question is credited before its work, so one that is alone is of a delivery that was cut short.
    first = not any(credit.course != LEAGUE_COURSE and credit.reason != REASON_QUESTION
                    for credit in work.credits)
    referrer = key.referred_by if first and key.referred_by and key.referred_by != hero else 0

    if question is not None:
        chosen, attempt, asked, until, _release = question
        shuffled = bank.shuffle(chosen, hero, attempt=attempt)
        rate = work.openings[top].hours
        opened = OpenQuestion(
            hero=hero, course=course, level=top, question=chosen.id, letter=shuffled.right_letter,
            attempt=attempt, asked=tuple(sorted({*asked, chosen.id})), new=work.new,
            items=ports.items.done(key), until=until, complete=work.complete, referrer=referrer, rate=rate,
            room=room)
        await put_back(state, opened.dump(), ports)
        ports.tell("delivery", result="question", level=top, levels=len(work.new))
        return ports.reply(room, question_text(ports, chosen, shuffled.options, room=room, level=top,
                                               attempt=attempt, rate=rate, name=student.name,
                                               course=bank.display_name))

    # Here the codes go out alone. What each of them is worth is said when a question closes.
    blocks = [credit_code(row) for row in await credit_work(
        ports, student=student, room=room, hero=hero, course=course, new=work.new, complete=work.complete)]
    await book_credits(ports, hero)
    blocks += await referral_block(ports, referrer, student=student, room=room, course=course, level=top)
    if over:
        return await close("round_over", top, [ports.say("delivery.work_round_over", name=student.name),
                                               *blocks])
    said = "work_only" if _answered(work.credits, course, top) else "work_no_question_today"
    return await close("no_question", top, [ports.say(f"delivery.{said}", name=student.name), *blocks])


async def _already(work: _Work, bank: QuestionBank, hero: int, ports: DeliveryPorts) -> "list[str]":
    """The reply to a delivery that adds nothing: every code this hero has for its levels, as they were first
    given. Nothing when there is none."""
    best: "dict[tuple[str, str], LeagueToken]" = {}
    for row in work.credits:
        if row.course == bank.course and row.level in work.totals and row.reason in _KINDS:
            held = best.get((row.reason, row.level))
            if held is None or row.value > held.value:
                best[row.reason, row.level] = row
    rows = [best[reason, level] for reason in _KINDS for level in LEVELS if (reason, level) in best]
    if not rows:
        return []
    badges = await badges_held(hero, tokens=ports.tokens, scope=ports.scope, texts=ports.texts,
                               language=ports.language, badges=ports.badges, events=ports.events)
    if len(rows) == 1 and rows[0].reason == REASON_WORK and not badges:
        return [ports.say("delivery.already_one", course=bank.display_name,
                          level=ports.level_name(rows[0].level)), credit_code(rows[0])]
    return [ports.say("delivery.already_many", course=bank.display_name),
            *(credit_block(row, ports) for row in rows), *badges]


def _answered(credits: "Iterable[LeagueToken]", course: str, level: str) -> bool:
    """Whether the question of this level was credited. It is asked once for each hero, on any channel."""
    return any((row.reason, row.course, row.level) == (REASON_QUESTION, course, level) for row in credits)


class _Chosen(NamedTuple):
    """The question to ask, which try it is, the ids this member has seen, and until when it is open. With a
    ``release``, it needs one of the places of that opening."""

    question: BankQuestion
    attempt: int
    asked: "tuple[str, ...]"
    until: float
    release: "Optional[LeagueToken]" = None


async def _choose(key: DeliveryKey, bank: QuestionBank, top: str, work: _Work, state: QuestionState,
                  ports: DeliveryPorts, now: datetime,
                  avoid_statement: "Optional[str]") -> "tuple[Optional[_Chosen], bool]":
    """The question a delivery opens, or ``None``, and whether that is because the last day of its release is
    over.

    The question this person has open is taken here, whatever it is of. Pasting the same delivery again keeps
    its question, its try and its deadline, and moves it to where it was pasted. A second try whose time is
    over is asked again as what it was, with a new deadline."""
    hero, course, config = key.hero, bank.course, ports.config
    blob = await state.take()
    if _answered(work.credits, course, top):
        return None, False
    until = now.timestamp() + config.open_seconds
    old, seen = read_open_question(blob), _read_seen(blob)
    attempt = 1
    asked: "tuple[str, ...]" = ()
    same: "Optional[BankQuestion]" = None
    if old is not None and (old.hero, old.course) == (hero, course):
        late = _ran_out(old.attempt, old.until, now)
        attempt, asked = 1 if late and old.level != top else old.attempt, old.asked
        same = bank.by_id(old.question) if old.level == top else None
        if same is not None and not late:
            return _Chosen(same, attempt, asked, old.until or until), False
    elif seen is not None and (seen.hero, seen.course) == (hero, course):
        asked = seen.ids
    opening = work.openings[top]
    # On a path a member works with their own opening, which is a release of one: no class runs out of it.
    limited = config.quota > 0 and not (ports.path is not None and opening.hero == hero)
    if limited and now.date() > date.fromisoformat(opening.due_on or ""):
        return None, True
    question = same or bank.pick(top, hero, attempt=attempt, done_items=ports.items.done(key), avoid_ids=asked,
                                 avoid_statement=avoid_statement, round=work.credited[top])
    if question is None:
        return None, False
    return _Chosen(question, attempt, asked, until, opening if limited else None), False


async def _has_place(release: LeagueToken, hero: int, student: Student, ports: DeliveryPorts) -> bool:
    """Take a place of this release, or find the one this member already has in it."""
    return await ports.tokens.take_question_place(
        ports.scope, group=release.group, course=release.course, level=release.level,
        since=release.issued_at or "", hero=hero, contact=student.id, quota=ports.config.quota) is True


async def _price(course: str, hero: int, credits: "Iterable[LeagueToken]",
                 ports: DeliveryPorts) -> "Optional[str]":
    """What tells a member to buy the course first, or ``None`` when it is theirs: nothing is sold, it is
    free, they bought it, or they had a credit in it before the company began to sell. A book that cannot be
    read is raised, so nothing is credited."""
    economy, prices = ports.economy, ports.prices
    if economy is None or prices is None or prices.since is None or course in prices.free:
        return None
    if any(row.course == course and _before(row.issued_at, prices.since) for row in credits):
        return None
    pending = await pending_purchase(economy.ledger(ports.scope), hero=hero, course=course, economy=prices)
    if pending is None:
        return None
    return ports.say("economy.buy_first", course=course, price=str(pending.price), free=str(pending.free))


def _before(issued_at: "Optional[str]", day: date) -> bool:
    """Whether a credit is of before ``day``. One with no date that can be read is not."""
    try:
        return date.fromisoformat((issued_at or "")[:10]) < day
    except ValueError:
        return False
