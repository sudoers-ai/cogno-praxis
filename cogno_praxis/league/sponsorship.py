"""What a sponsor and a member settle in private: the word of the sponsor, the code of a hero, the rooms of
the courses, the public registry and the invitation codes.

The application says which messages are a command (``command``), and :func:`reply` answers whoever wrote::

    ports = SponsorPorts(members=members, texts=texts, rooms=rooms, ledger=ledger, sender=sender)
    answer = await reply(text, scope="scope-1", channel="telegram", contact="contact-1", config=config,
                         command=read_command, ports=ports, now=now, language="en")

* **A sponsor speaks for their own protégés.** Any other code has one answer, which does not say if there is
  such a member, and nothing is written.
* **The code of a hero goes out once** (:func:`send_hero_code_once`), to its owner alone, however many of the
  things that may send it happen together. It is booked before it is sent. An answer that was lost is not sent
  again.
* **What cannot be read opens nothing**: a chain gives no room, a key gives no seal, and a balance lends
  nothing.
* A command belongs to one switch of the company. When that one is off the answer is ``None``, an ordinary
  turn, whatever the others say.

Every word is the application's (:data:`TEXTS`). Nothing is logged: ``events`` hears :data:`SPONSORSHIP`,
:data:`HERO_CODE_SENT`, :data:`SPONSOR_NOTICE`, :data:`SPONSOR_FAILED` and :data:`BOOK_WRITE`, with closed
words and never a hero, a code or a name.
"""

from __future__ import annotations

import enum
import hmac
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Optional

from cogno_praxis.league.book import (
    Economy,
    EconomyDefaults,
    Standing,
    debt_account,
    economy_config,
    hero_account,
    lend,
    standing,
)
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import policy_from_mapping, send_allowance
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import (
    BadgeCode,
    LeagueKeyError,
    hero_code,
    is_hero_code,
    make_hero_code,
    read_badge_code,
)
from cogno_praxis.league.names import public_name
from cogno_praxis.league.ports import Delivery, EconomyPort, Events, Now, Sender, outcome_of
from cogno_praxis.league.promotion import MAX_TITLE
from cogno_praxis.league.records import (
    ROOM_OF_COURSE,
    ROOM_OPEN,
    SENT_HERO_CODE,
    SENT_TEAM_NOTICE,
    STATE_ACTIVE,
    Loan,
    Member,
    Room,
    Sent,
    contract_of,
)
from cogno_praxis.league.registry import STATUS_HERO, STATUS_STUDENT, hero_seal, listing_allowed
from cogno_praxis.league.registry_file import effective_title, read_chain_verdict, registry_enabled
from cogno_praxis.league.site_lines import SponsorCodeConfig, sponsor_enabled
from cogno_praxis.league.sponsor import MAX_SPONSOR_HOPS, ChainVerdict, hero_allowed
from cogno_praxis.league.sponsor_codes import (
    MintResult,
    RedeemResult,
    _place_and_time,
    mint_code,
    redeem_code,
)
from cogno_praxis.league.stores import LeagueConfigStore, MembersStore, RoomsStore, SendLedger
from cogno_praxis.league.texts import Texts, TextSpec, shared

__all__ = [
    "TEXTS", "SPONSORSHIP", "HERO_CODE_SENT", "SPONSOR_NOTICE", "SPONSOR_FAILED", "BOOK_WRITE",
    "root_hero", "capped_by_title", "min_hero_title",
    "SponsorAction", "SponsorCommand", "SponsorPorts", "pasted_hero", "reply",
    "HeroSend", "send_hero_code_once", "resend_hero_codes",
]

TEXTS = (
    TextSpec("rooms.course_rooms", "private", ("rooms",), editable=True),
    TextSpec("rooms.course_rooms_none", "private", editable=True),
    TextSpec("sponsor.special_access", "private", editable=True),
    TextSpec("sponsor.confirmed", "private", editable=True),
    TextSpec("sponsor.no_effect", "private", editable=True),
    TextSpec("sponsor.title_capped", "private", editable=True),
    TextSpec("hero.code", "private", ("code",), editable=True),
    TextSpec("hero.code_pasted", "private", editable=True),
    TextSpec("hero.code_of_another", "private"),
    TextSpec("sponsor_code.new", "private", ("code", "days"), editable=True),
    TextSpec("sponsor_code.limit", "private", ("n", "list"), editable=True),
    TextSpec("sponsor_code.not_allowed", "private", editable=True),
    TextSpec("sponsor_code.linked", "private", editable=True),
    TextSpec("sponsor_code.not_found", "private", editable=True),
    TextSpec("sponsor_code.already", "private", editable=True),
    TextSpec("registry.listed", "private", ("code", "name", "title", "github", "sponsor", "status"),
             editable=True),
    TextSpec("registry.not_listed", "private", editable=True),
    TextSpec("registry.removed", "private", editable=True),
    TextSpec("registry.found", "private", ("name", "title", "since", "seal"), editable=True),
    TextSpec("registry.seal_ok", "private", editable=True),
    TextSpec("registry.seal_bad", "private", editable=True),
    TextSpec("registry.not_found", "private", editable=True),
    TextSpec("team.registry_left", "team"),
    TextSpec("economy.loan_received", "private", ("amount", "due", "pct"), editable=True),
    TextSpec("economy.agreed_without_loan", "private", editable=True),
    *shared("entry.band_without_room"),
)

#: What ``events`` hears of a command: ``scope``, ``channel``, ``action`` (a value of :class:`SponsorAction`,
#: or ``pasted`` for the code of a hero), ``result``, a closed word, and ``n``, how many rooms were given.
SPONSORSHIP = "sponsorship"
#: What it hears each time the code of a hero could go out: ``scope``, ``channel`` and ``outcome``, a value of
#: :class:`~cogno_praxis.league.ports.Delivery` or ``held``.
HERO_CODE_SENT = "hero_code_sent"
#: What it hears of a notice: ``scope``, ``what`` (``loan`` to a protégé, ``registry_left`` to the team) and
#: ``outcome``.
SPONSOR_NOTICE = "sponsor_notice"
#: What it hears when something could not be read, sent or written down: ``scope``, ``step`` and ``error``,
#: the class of the exception.
SPONSOR_FAILED = "sponsor_failed"
#: What it hears of a loan on the book, with the words of :data:`~cogno_praxis.league.book.EventHook`:
#: ``scope``, ``action``, ``result`` and ``n``.
BOOK_WRITE = "economy"

_MAX_HERO = (1 << 30) - 1
#: The line of a refused try has this after the ``ref`` of the send
#: (:class:`~cogno_praxis.league.records.Sent`).
_REFUSED_MARK = "|refused"
#: The channel of a line that has none.
_NO_CHANNEL = "-"


# ── what a company configured ────────────────────────────────────────────────────────────────────────

def _block(config: object, name: str) -> "Mapping[str, Any]":
    block = config.get(name) if isinstance(config, Mapping) else None
    return block if isinstance(block, Mapping) else {}


def root_hero(config: object) -> "Optional[int]":
    """The hero every chain of sponsors has to reach (``sponsor.root``), or ``None`` when the company has not
    said who that is. Without one no chain is valid."""
    root = _block(config, "sponsor").get("root")
    return root if type(root) is int and 1 <= root <= _MAX_HERO else None


def capped_by_title(config: object) -> bool:
    """Whether a sponsor may only confirm a protégé whose title is not above their own
    (``sponsor.cap_by_sponsor_title``). Only the boolean ``False`` turns it off."""
    return _block(config, "sponsor").get("cap_by_sponsor_title") is not False


def min_hero_title(config: object) -> int:
    """The lowest title of a hero (``sponsor.min_hero_title``). What is not a title number is the
    default of :func:`~cogno_praxis.league.sponsor.hero_allowed`."""
    title = _block(config, "sponsor").get("min_hero_title")
    return title if type(title) is int and title >= 0 else 1


# ── what a message brings ────────────────────────────────────────────────────────────────────────────

class SponsorAction(enum.Enum):
    """What somebody may ask here. Each one is behind one switch of the company: the rooms and the word of a
    sponsor behind ``sponsor``, the three of the registry behind ``registry``, and the codes behind
    ``afil``."""

    COURSE_ROOMS = "course_rooms"    # a member asks for the rooms of the courses
    CONFIRM = "confirm"              # a sponsor says that a protégé is theirs
    APPEAR = "appear"                # a member goes into the public registry
    LEAVE = "leave"                  # and out of it
    CHECK = "check"                  # anybody asks if a code is of a hero of the registry
    NEW_CODE = "new_code"            # a member draws an invitation code
    USE_CODE = "use_code"            # and somebody who has no sponsor yet uses one


@dataclass(frozen=True)
class SponsorCommand:
    """A command, as the application read it.

    ``hero`` is the protégé of a :attr:`~SponsorAction.CONFIRM` and the hero of a
    :attr:`~SponsorAction.CHECK`, ``None`` when the code that came with it cannot be read. ``seal`` is what
    was given to be compared with, ``""`` when nothing was, and ``code`` the invitation code."""

    action: SponsorAction
    hero: "Optional[int]" = None
    seal: str = field(default="", repr=False)
    code: str = field(default="", repr=False)


_BADGE = re.compile(r"BRASAO-[A-Z0-9][A-Z0-9-]*", re.IGNORECASE)


def _badges_in(text: object) -> "Iterator[BadgeCode]":
    """The badge codes in ``text`` that read, in order."""
    if not isinstance(text, str):
        return
    for found in _BADGE.finditer(text):
        try:
            yield read_badge_code(found.group(0).upper())
        except LeagueKeyError:
            continue


def pasted_hero(text: object) -> "Optional[int]":
    """The hero whose code (:func:`~cogno_praxis.league.keys.make_hero_code`) is in ``text``, the first one
    that reads, or ``None``. It is a mark and buys nothing. The badge of a title or of an ordinary decision is
    not one."""
    return next((badge.email_token for badge in _badges_in(text) if is_hero_code(badge)), None)


# ── what is reached ──────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SponsorPorts:
    """What this module reads, writes and speaks through. Only the members and the texts have to be there:

    * without ``rooms`` there is no course room to give;
    * without ``ledger`` or ``sender`` no code of a hero goes out, and the team is told nothing;
    * without ``economy`` nobody lends. ``economy_defaults`` goes with it;
    * ``seal_key`` gives the key of ONE company, the one
      :func:`~cogno_praxis.league.registry_file.build_registry_file` had. Without it, or without an answer, no
      code is confirmed as a hero's.

    ``repeat_unsure``, when it is ``True``, takes an answer that was lost for a refusal, so the same message
    may arrive twice."""

    members: MembersStore = field(repr=False)
    texts: Texts = field(repr=False)
    rooms: "Optional[RoomsStore]" = field(default=None, repr=False)
    ledger: "Optional[SendLedger]" = field(default=None, repr=False)
    sender: "Optional[Sender]" = field(default=None, repr=False)
    economy: "Optional[EconomyPort]" = field(default=None, repr=False)
    economy_defaults: "Optional[EconomyDefaults]" = None
    seal_key: "Optional[Callable[[str], Optional[bytes]]]" = field(default=None, repr=False)
    events: "Optional[Events]" = field(default=None, repr=False)
    repeat_unsure: bool = False

    def __post_init__(self) -> None:
        self.texts.require(TEXTS)
        if self.economy is not None and self.economy_defaults is None:
            raise LeagueDataError("economy_defaults_required")

    def _tell(self, event: str, scope: str, **fields: object) -> None:
        if self.events is not None:
            self.events(event, {"scope": scope, **fields})

    def _failed(self, scope: str, step: str, exc: BaseException) -> None:
        """By the class alone: what a store raises can quote its row."""
        self._tell(SPONSOR_FAILED, scope, step=step, error=type(exc).__name__)


def _checked(member: "Optional[Member]", **expected: object) -> "Optional[Member]":
    """``member``, when it is the one that was asked for. A store that answers with somebody else is
    refused."""
    if member is not None and any(getattr(member, name) != value for name, value in expected.items()):
        raise LeagueDataError("member_of_another")
    return member


async def _by_contact(ports: SponsorPorts, scope: str, contact: str) -> "Optional[Member]":
    """The member who writes. Somebody the application does not identify is nobody. The hero has to be theirs
    from both sides: with another contact on the row of the hero, nobody can tell who writes."""
    if not isinstance(contact, str) or not contact.strip():
        return None
    member = _checked(await ports.members.by_contact(scope, contact), scope=scope, contact=contact)
    if member is None:
        return None
    held = await _by_hero(ports, scope, member.hero)
    if held is None or held.contact != contact:
        raise LeagueDataError("hero_of_another")
    return held


async def _by_hero(ports: SponsorPorts, scope: str, hero: int) -> "Optional[Member]":
    return _checked(await ports.members.by_hero(scope, hero), scope=scope, hero=hero)


async def _is_hero(ports: SponsorPorts, member: Member, config: object) -> bool:
    """Whether a member is a hero, by the one rule of the file, of a check and of the code: a chain of
    sponsors that reaches the root, confirmed all the way, and the title."""
    root = root_hero(config)
    chain = await read_chain_verdict(ports.members, member.scope, member.hero, root=root, events=ports.events)
    return chain is ChainVerdict.VALID and hero_allowed(
        chain, effective_title(member.hero, member.title, root=root), min_title=min_hero_title(config))


def _instant(stored: str, now: datetime) -> datetime:
    """A stored instant that can be compared with ``now``. One without a zone is in the zone of ``now``."""
    # Python 3.10 does not read the «Z» of UTC.
    when = datetime.fromisoformat(f"{stored[:-1]}+00:00" if stored.endswith("Z") else stored)
    return when.replace(tzinfo=now.tzinfo) if when.utcoffset() is None else when


def _day(stored: "Optional[str]") -> "Optional[date]":
    """The day a stored instant is written with, or ``None``."""
    try:
        return date.fromisoformat(str(stored)[:10])
    except ValueError:
        return None


async def _balance(book: Any, account: str) -> int:
    """A balance, when it is one. Neither of the accounts that are read here goes below zero."""
    value = await book.balance(account)
    if type(value) is not int or value < 0:
        raise LeagueDataError("balance_unreadable")
    return value


async def _standing_of(book: Any, member: Member, *, today: date, loan: int) -> Standing:
    """Where a member is with their tokens, read from the book now."""
    balance = await _balance(book, hero_account(member.hero))
    owed, terms = await _balance(book, debt_account(member.hero)), contract_of(member.loan)
    return standing(balance=balance, owed=owed, due_on=None if terms is None else terms.due_on, today=today,
                    loan=loan)


# ── one send ─────────────────────────────────────────────────────────────────────────────────────────

async def _may_send(ledger: SendLedger, scope: str, config: "Mapping[str, Any]", now: datetime) -> bool:
    """Whether the company's pause, its limit of the day and the time between two sends let one out now. A
    ledger that contradicts itself is an error, and never an empty day."""
    policy = policy_from_mapping(config)
    sent, last = await ledger.count_day(scope, now.date().isoformat()), await ledger.last_at(scope)
    if type(sent) is not int or sent < 0 or (sent > 0 and last is None):
        raise LeagueDataError("ledger_unreadable")
    ok, _wait = send_allowance(sent, policy.per_day, None if last is None else _instant(last, now),
                               policy.spacing_s, policy.paused, now)
    return ok


async def _send_once(ports: SponsorPorts, ledger: SendLedger, sender: Sender, line: Sent, text: str, *,
                     now: datetime) -> "Optional[Delivery]":
    """Book ``line``, send ``text`` to its contact, and write down what became of it. ``None`` when the ledger
    already has this event: nothing is sent.

    A refusal frees the event for another try and leaves a line of its own. An answer that was lost leaves the
    booking, so nobody sends it again. Once the message is out an error of the ledger changes neither."""
    at = now.isoformat()
    line = replace(line, channel=line.channel or _NO_CHANNEL, day=now.date().isoformat())
    if await ledger.reserve(line, at=at) is not True:
        return None
    outcome = await outcome_of(sender.to_contact(line.scope, line.contact, text))
    if outcome is Delivery.UNSURE and ports.repeat_unsure is True:
        outcome = Delivery.REFUSED
    try:
        if outcome is Delivery.DELIVERED:
            await ledger.confirm(line.scope, line.kind, line.ref, at=at)
        elif outcome is Delivery.REFUSED:
            await ledger.record(replace(line, ref=line.ref + _REFUSED_MARK), at=at)
            await ledger.release(line.scope, line.kind, line.ref, at=at)
    except Exception as exc:
        ports._failed(line.scope, "ledger", exc)
    return outcome


class HeroSend(enum.Enum):
    """What :func:`send_hero_code_once` did. Whoever sends to many in a row stops at the first :attr:`HELD`:
    the others would be held too."""

    SENT = "sent"    # it was tried, and the ledger says what became of it
    HELD = "held"    # the pause, the limit of the day or the time between two sends: nothing was booked
    NO = "no"        # not a hero, already tried, nobody to send to, or something that could not be read


async def send_hero_code_once(ports: SponsorPorts, *, scope: str, hero: int, config: "Mapping[str, Any]",
                              now: datetime, language: str) -> HeroSend:
    """Send ``hero`` the code that says they are one, once in their life, if they are.

    Every place where a member may become a hero calls it: the word of their sponsor or of somebody above, a
    new title, and the request for the rooms. The root is a hero by rule and gets none. It never raises for a
    store or a channel that is down: the member asks for the rooms another day, or :func:`resend_hero_codes`
    finds them."""
    _place_and_time(scope, now)
    if (not sponsor_enabled(config) or ports.ledger is None or ports.sender is None
            or hero == root_hero(config)):
        return HeroSend.NO
    try:
        member = await _by_hero(ports, scope, hero)
        if member is None or not member.contact or not await _is_hero(ports, member, config):
            return HeroSend.NO
        if await ports.ledger.ref_sent(scope, SENT_HERO_CODE, str(hero)):
            return HeroSend.NO
        if not await _may_send(ports.ledger, scope, config, now):
            ports._tell(HERO_CODE_SENT, scope, channel=member.channel, outcome=HeroSend.HELD.value)
            return HeroSend.HELD
        text = await ports.texts.render(scope, "hero.code", language,
                                        code=make_hero_code(hero=hero, number=0))
        outcome = await _send_once(ports, ports.ledger, ports.sender, Sent(
            scope=scope, channel=member.channel, kind=SENT_HERO_CODE, contact=member.contact, ref=str(hero)),
            text, now=now)
    except Exception as exc:
        ports._failed(scope, "hero_code", exc)
        return HeroSend.NO
    if outcome is None:
        return HeroSend.NO
    ports._tell(HERO_CODE_SENT, scope, channel=member.channel, outcome=outcome.value)
    return HeroSend.SENT


async def _send_below(ports: SponsorPorts, *, scope: str, hero: int, config: "Mapping[str, Any]",
                      now: datetime, language: str) -> int:
    """Send their code to the confirmed protégés below ``hero``, until one is held. Answers how many went."""
    try:
        below = list(await ports.members.confirmed_proteges(scope, hero, MAX_SPONSOR_HOPS))
    except Exception as exc:
        ports._failed(scope, "proteges", exc)
        return 0
    sent = 0
    for protege in below:
        done = await send_hero_code_once(ports, scope=scope, hero=protege, config=config, now=now,
                                         language=language)
        if done is HeroSend.HELD:
            break
        sent += done is HeroSend.SENT
    return sent


async def resend_hero_codes(scope: str, *, ports: SponsorPorts, config: LeagueConfigStore, now: Now,
                            language: str) -> int:
    """Send the codes that were held: one pass over every confirmed protégé below the root, which stops at the
    first one that is held again. Answers how many went out.

    It is for whoever runs something periodically over a company, with the rest given beforehand::

        after_release = functools.partial(resend_hero_codes, ports=ports, config=config_store, now=now,
                                          language="en")
        await after_release("scope-1")"""
    at = now()
    _place_and_time(scope, at)
    stored = await config.read(scope)
    if stored is None:
        return 0
    if stored.scope != scope:
        raise LeagueDataError("config_of_another")
    root = root_hero(stored.data)
    if root is None or not sponsor_enabled(stored.data):
        return 0
    return await _send_below(ports, scope=scope, hero=root, config=stored.data, now=at, language=language)


# ── the private chat ─────────────────────────────────────────────────────────────────────────────────

async def reply(text: str, *, scope: str, channel: str, contact: str, config: "Mapping[str, Any]",
                command: "Callable[[str], Optional[SponsorCommand]]", ports: SponsorPorts, now: datetime,
                language: str, codes: "Optional[SponsorCodeConfig]" = None) -> "Optional[str]":
    """The private answer to a command of :class:`SponsorAction` or to a pasted code of a hero, or ``None``
    for an ordinary turn. ``codes`` are the company's invitation codes
    (:func:`~cogno_praxis.league.site_lines.sponsor_code_config`).

    It is for ``contact`` and for nobody else. An error of a store is raised, unless something was already
    done that the answer has to tell."""
    _place_and_time(scope, now)
    if not isinstance(text, str):
        return None
    turn = _Turn(ports=ports, scope=scope, channel=channel, contact=contact, config=config, now=now,
                 language=language)
    asked = command(text)
    sponsors = sponsor_enabled(config)
    if asked is None:
        hero = pasted_hero(text) if sponsors else None
        return None if hero is None else await turn.pasted(hero)
    if sponsors:
        if asked.action is SponsorAction.COURSE_ROOMS:
            return await turn.course_rooms()
        if asked.action is SponsorAction.CONFIRM:
            return await turn.confirm(asked.hero)
    if registry_enabled(config):
        if asked.action is SponsorAction.APPEAR:
            return await turn.appear()
        if asked.action is SponsorAction.LEAVE:
            return await turn.leave()
        if asked.action is SponsorAction.CHECK:
            return await turn.check(asked.hero, asked.seal)
    if codes is not None and codes.enabled is True:
        if asked.action is SponsorAction.NEW_CODE:
            return await turn.new_code(codes)
        if asked.action is SponsorAction.USE_CODE:
            return await turn.use_code(asked.code, codes)
    return None


@dataclass(frozen=True, repr=False)
class _Turn:
    """One message of one person."""

    ports: SponsorPorts
    scope: str
    channel: str
    contact: str
    config: "Mapping[str, Any]"
    now: datetime
    language: str

    async def _say(self, key: str, **fields: str) -> str:
        return await self.ports.texts.render(self.scope, key, self.language, **fields)

    def _did(self, action: str, result: str, n: int = 0) -> None:
        self.ports._tell(SPONSORSHIP, self.scope, channel=self.channel, action=action, result=result, n=n)

    async def _sender(self) -> "Optional[Member]":
        return await _by_contact(self.ports, self.scope, self.contact)

    def _title_of(self, member: Member) -> int:
        return effective_title(member.hero, member.title, root=root_hero(self.config))

    def _word(self, group: str, name: str) -> str:
        return self.ports.texts.words(self.language).word(group, name)

    async def _send_code(self, hero: int) -> HeroSend:
        return await send_hero_code_once(self.ports, scope=self.scope, hero=hero, config=self.config,
                                         now=self.now, language=self.language)

    async def pasted(self, hero: int) -> str:
        """The code of a hero is a mark. Whoever has that hero is told that it is theirs, and anybody else
        only what it is."""
        sender = await self._sender()
        own = sender is not None and sender.hero == hero
        self._did("pasted", "own" if own else "another")
        return await self._say("hero.code_pasted" if own else "hero.code_of_another")

    # ── the rooms of the courses ─────────────────────────────────────────────────────────────────────

    async def course_rooms(self) -> "Optional[str]":
        """The open rooms of the courses, for a member whose sponsors reach the root. Asking is also when a
        code that never went out to them does."""
        action, member = SponsorAction.COURSE_ROOMS.value, await self._sender()
        if member is None:
            return None
        chain = await read_chain_verdict(self.ports.members, self.scope, member.hero,
                                         root=root_hero(self.config), events=self.ports.events)
        if chain is not ChainVerdict.VALID:
            self._did(action, "special")
            return await self._say("sponsor.special_access")
        await self._send_code(member.hero)
        if member.age_band in policy_from_mapping(self.config).no_room_bands:
            self._did(action, "band")
            return await self._say("entry.band_without_room")
        rooms = await self._open_rooms()
        self._did(action, "given" if rooms else "none", len(rooms))
        if not rooms:
            return await self._say("rooms.course_rooms_none")
        return await self._say("rooms.course_rooms",
                               rooms="\n".join(f"{room.name}: {room.invite}" for room in rooms))

    async def _open_rooms(self) -> "list[Room]":
        if self.ports.rooms is None:
            return []
        rooms = await self.ports.rooms.list(self.scope, channel=self.channel, state=ROOM_OPEN)
        return [room for room in rooms
                if room.kind == ROOM_OF_COURSE and room.invite and room.scope == self.scope]

    # ── the word of a sponsor ────────────────────────────────────────────────────────────────────────

    async def confirm(self, hero: "Optional[int]") -> str:
        """Somebody says that ``hero`` is their protégé. It counts when that member named them, once, and it
        may make a hero of the member and of those below who were only waiting for this.

        With an economy the sponsor lends to the protégé as well, now or on the day they may: saying it again
        tries again."""
        action, nothing = SponsorAction.CONFIRM.value, await self._say("sponsor.no_effect")
        sponsor = await self._sender()
        protege = None if hero is None else await _by_hero(self.ports, self.scope, hero)
        if sponsor is None or protege is None or protege.sponsor != sponsor.hero:
            self._did(action, "no_effect")
            return nothing
        economy = None
        if self.ports.economy is not None and self.ports.economy_defaults is not None:
            economy = economy_config(self.config, defaults=self.ports.economy_defaults)
        if protege.sponsor_confirmed:
            if economy is None:
                self._did(action, "no_effect")
                return nothing
            self._did(action, "confirmed")
            return await self._lend(sponsor, protege, economy, nothing)
        if capped_by_title(self.config) and protege.title > self._title_of(sponsor):
            self._did(action, "title_capped")
            return await self._say("sponsor.title_capped")
        if await self.ports.members.confirm_sponsor(self.scope, protege.hero, sponsor.hero,
                                                    at=self.now.isoformat()) is not True:
            self._did(action, "no_effect")               # somebody else was first
            return nothing
        if await self._send_code(protege.hero) is not HeroSend.HELD:
            await _send_below(self.ports, scope=self.scope, hero=protege.hero, config=self.config,
                              now=self.now, language=self.language)
        self._did(action, "confirmed")
        confirmed = await self._say("sponsor.confirmed")
        return confirmed if economy is None else await self._lend(sponsor, protege, economy, confirmed)

    async def _lend(self, sponsor: Member, protege: Member, economy: Economy, said: str) -> str:
        """Lend to the protégé, and answer ``said``, or why there is no loan. A book that cannot be read does
        not undo what the sponsor said."""
        port, scope = self.ports.economy, self.scope
        if port is None:
            return said

        async def save(*, protege: int, sponsor: int, terms: LoanTerms, opened_on: str) -> None:
            await self.ports.members.save_loan(scope, protege, Loan(
                scope=scope, hero=protege, sponsor=sponsor, terms=terms, opened_on=opened_on))

        def booked(action: str, result: str, n: int) -> None:
            self.ports._tell(BOOK_WRITE, scope, action=action, result=result, n=n)

        try:
            book, today = port.ledger(scope), self.now.date()
            async with port.hero_lock(scope, sponsor.hero):
                at = await _standing_of(book, sponsor, today=today, loan=economy.loan)
                loan = await lend(book, save, sponsor=sponsor.hero, protege=protege.hero, economy=economy,
                                  title=self._title_of(sponsor), has_open_loan=at.owed > 0,
                                  in_debt=at.in_debt, today=today, on_event=booked)
        except Exception as exc:
            self.ports._failed(scope, "loan", exc)
            return said
        if not loan.lent:
            return await self._say("economy.agreed_without_loan")
        if loan.terms is not None:
            await self._tell_loan(protege, loan.terms)
        return said

    async def _tell_loan(self, protege: Member, terms: LoanTerms) -> None:
        """Tell a protégé that they were lent to. The call that opened the loan does it, so it is said once.
        The due day goes as it is stored."""
        if self.ports.sender is None or not protege.contact:
            return
        try:
            text = await self._say("economy.loan_received", amount=str(terms.principal),
                                   due=terms.due_on.isoformat(), pct=str(terms.repay_pct))
        except Exception as exc:
            self.ports._failed(self.scope, "loan_notice", exc)
            return
        outcome = await outcome_of(self.ports.sender.to_contact(self.scope, protege.contact, text))
        self.ports._tell(SPONSOR_NOTICE, self.scope, what="loan", outcome=outcome.value)

    # ── the public registry ──────────────────────────────────────────────────────────────────────────

    async def appear(self) -> "Optional[str]":
        """A member goes into the registry, and reads what the file will say of them. Only an active adult
        does, and whoever may not is not told why. The name is kept as it is now."""
        action, member = SponsorAction.APPEAR.value, await self._sender()
        if member is None:
            return None
        if not listing_allowed(member.state == STATE_ACTIVE, True, member.age_band):
            self._did(action, "refused")
            return await self._say("registry.not_listed")
        name = public_name(member.name)
        await self.ports.members.set_public(self.scope, member.hero, True, public_name=name,
                                            at=self.now.isoformat())
        self._did(action, "listed")
        hero = await _is_hero(self.ports, member, self.config)
        return await self._say(
            "registry.listed", code=hero_code(member.hero), name=name, title=self._registry_title(member),
            github=member.github or self._word("filler", "none"), sponsor=await self._shown_sponsor(member),
            status=self._word("status", STATUS_HERO if hero else STATUS_STUDENT))

    def _registry_title(self, member: Member) -> str:
        """The name the file has for a title. One outside of it is written as the first, as there."""
        title = self._title_of(member)
        return self._word("registry_title", str(title if 0 <= title <= MAX_TITLE else 0))

    async def _shown_sponsor(self, member: Member) -> str:
        """The sponsor the file shows: one who confirmed, and who is in the registry too. The root has
        none."""
        if member.hero != root_hero(self.config) and member.sponsor is not None and member.sponsor_confirmed:
            sponsor = await _by_hero(self.ports, self.scope, member.sponsor)
            if sponsor is not None and _listed(sponsor):
                return hero_code(sponsor.hero)
        return self._word("filler", "no_sponsor")

    async def leave(self) -> str:
        """A member goes out of the registry at once, and their login is forgotten. The team is told once,
        when there was something to take out of the file. The answer is the same for anybody, member or
        not."""
        member = await self._sender()
        if member is not None:
            await self.ports.members.set_public(self.scope, member.hero, False, at=self.now.isoformat())
            await self.ports.members.set_github(self.scope, member.hero, None)
            if _listed(member):
                await self._tell_team(member.hero)
        self._did(SponsorAction.LEAVE.value, "left")
        return await self._say("registry.removed")

    async def _tell_team(self, hero: int) -> None:
        """Tell whoever runs the league (``owner_alert.contact_id``) that the file has to be written again."""
        ledger, sender = self.ports.ledger, self.ports.sender
        contact = str(_block(self.config, "owner_alert").get("contact_id") or "")
        if ledger is None or sender is None or not contact:
            return
        outcome = await _send_once(self.ports, ledger, sender, Sent(
            scope=self.scope, channel=self.channel, kind=SENT_TEAM_NOTICE, contact=contact,
            ref=f"herois_sair|{hero}"), await self._say("team.registry_left"), now=self.now)
        if outcome is not None:
            self.ports._tell(SPONSOR_NOTICE, self.scope, what="registry_left", outcome=outcome.value)

    async def check(self, hero: "Optional[int]", seal: str) -> str:
        """Anybody asks about the code of a hero. One who is in the registry, and IS a hero, is shown with the
        seal, and a ``seal`` that was given is compared with it. Every other code has the same answer."""
        action, nobody = SponsorAction.CHECK.value, await self._say("registry.not_found")
        member = None if hero is None else await _by_hero(self.ports, self.scope, hero)
        if member is None or not _listed(member) or not await _is_hero(self.ports, member, self.config):
            self._did(action, "not_found")
            return nobody
        key = None if self.ports.seal_key is None else self.ports.seal_key(self.scope)
        since = _day(member.created_at)
        if not key or since is None:
            self._did(action, "not_found")
            return nobody
        real = hero_seal(key, member.hero, _day(member.certificate_day) or since)
        card = await self._say("registry.found", name=member.public_name, title=self._registry_title(member),
                               since=since.isoformat(), seal=real)
        if not seal:
            self._did(action, "found")
            return card
        same = hmac.compare_digest(real.encode("utf-8"), seal.upper().encode("utf-8"))
        self._did(action, "seal_ok" if same else "seal_bad")
        return card + "\n" + await self._say("registry.seal_ok" if same else "registry.seal_bad")

    # ── the invitation codes ─────────────────────────────────────────────────────────────────────────

    async def new_code(self, codes: SponsorCodeConfig) -> "Optional[str]":
        """A member draws an invitation code, and at the limit reads the ones that are still open."""
        member = await self._sender()
        if member is None:
            return None
        result, code, still_open = await mint_code(
            self.ports.members, member, ttl_days=codes.ttl_days, max_open=codes.max_open,
            no_room_bands=policy_from_mapping(self.config).no_room_bands, now=self.now,
            events=self.ports.events)
        if code is not None:
            return await self._say("sponsor_code.new", code=code, days=str(codes.ttl_days))
        if result is MintResult.LIMIT:
            return await self._say("sponsor_code.limit", n=str(len(still_open)), list=", ".join(still_open))
        return await self._say("sponsor_code.not_allowed")

    async def use_code(self, code: str, codes: SponsorCodeConfig) -> "Optional[str]":
        """A member who has not said who sponsors them uses an invitation code. It is spent once
        (:func:`~cogno_praxis.league.sponsor_codes.redeem_code`), and why it was not taken is never told."""
        member = await self._sender()
        if member is None:
            return None
        result = await redeem_code(self.ports.members, scope=self.scope, protege=member.hero,
                                   protege_set=member.sponsor_set, code=code, ttl_days=codes.ttl_days,
                                   now=self.now, events=self.ports.events)
        if result is RedeemResult.LINKED:
            return await self._say("sponsor_code.linked")
        return await self._say("sponsor_code.already" if result is RedeemResult.ALREADY
                               else "sponsor_code.not_found")


def _listed(member: Member) -> bool:
    """Whether a member is in the registry now."""
    return listing_allowed(member.state == STATE_ACTIVE, member.public, member.age_band)
