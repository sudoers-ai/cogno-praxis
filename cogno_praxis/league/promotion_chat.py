"""Going up a title, in private: a member asks, their sponsor answers, and what follows is given once.

The application says which messages are a command (``command``), and :func:`reply` answers whoever wrote. The
team opens a request for a member through :func:`request_promotion`, the same function a member's own goes
through::

    ports = PromotionPorts(sponsor=sponsor_ports, defaults=DEFAULTS, tokens=tokens)
    answer = await reply(text, scope="scope-1", channel="telegram", contact="contact-1", config=config,
                         command=read_command, ports=ports, now=now, language="en")

* **Only one person decides.** It is the sponsor the request names, or the root when that sponsor has left.
  From a title the company says (``root_ok_from``) both are needed, the sponsor first. Anybody else has one
  answer, which does not say if there is such a member or such a request.
* **Everything is asked again when somebody approves**: the debt, the sponsors, the work and the title of the
  sponsor. A member with an overdue debt does not go up, neither do they when the debt cannot be read
  (:func:`debt_door`). A loan that is still in time keeps nobody.
* **A title is granted once.** The store says which call moved the request
  (:meth:`~cogno_praxis.league.stores.MembersStore.decide_request`), and only that one gives the code of the
  title and the reward, and tells the member. Whoever approves again reads the same answer.
* What cannot be read is not said: nobody is told how much is missing, or that nothing waits for them, when
  that is not known.

Every word is the application's (:data:`TEXTS`). Nothing is logged: ``events`` hears :data:`PROMOTION`,
:data:`PROMOTION_NOTICE` and :data:`PROMOTION_FAILED`, with closed words and never a hero, a code or a name.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import policy_from_mapping
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import LEVELS, hero_code, make_league_credit_code, title_of_code
from cogno_praxis.league.ports import Delivery, outcome_of
from cogno_praxis.league.promotion import (
    MAX_TITLE,
    ORIGIN_MEMBER,
    ORIGIN_TEAM,
    Missing,
    Progress,
    PromotionVerdict,
    promotion_verdict,
    requirements_missing,
)
from cogno_praxis.league.records import (
    DECISION_APPROVE,
    DECISION_EXPIRE,
    DECISION_REFUSE,
    DECISION_SPONSOR_AGREES,
    REQUEST_APPROVED,
    REQUEST_DECIDED_TO,
    REQUEST_LIVE,
    REQUEST_OPEN,
    REQUEST_REFUSED,
    REQUEST_SPONSOR_AGREED,
    SENT_TITLE_NOTICE,
    STATE_ACTIVE,
    Member,
    Sent,
    TitleRequest,
    contract_of,
)
from cogno_praxis.league.registry_file import effective_title, read_chain_verdict
from cogno_praxis.league.rooms import TEXTS as _ROOM_TEXTS
from cogno_praxis.league.rooms import room_line
from cogno_praxis.league.sponsor_codes import _place_and_time
from cogno_praxis.league.sponsorship import (
    HeroSend,
    SponsorPorts,
    _badges_in,
    _block,
    _by_contact,
    _by_hero,
    _instant,
    _may_send,
    _send_once,
    _standing_of,
    min_hero_title,
    root_hero,
    send_hero_code_once,
)
from cogno_praxis.league.texts import TextSpec, shared
from cogno_praxis.league.titles import (
    DebtDoor,
    PromotionConfig,
    PromotionDefaults,
    debt_blocks_title,
    issue_title,
    may_ask_again,
    progress_of,
    promotion_config,
    promotion_enabled,
    request_expired,
    title_rules,
)
from cogno_praxis.league.tokens import CREDIT, LEAGUE_COURSE, REASON_EXTRA, LeagueToken, TokenStore

__all__ = [
    "TEXTS", "PROMOTION", "PROMOTION_NOTICE", "PROMOTION_FAILED",
    "PromotionAction", "PromotionCommand", "PromotionPorts", "pasted_title",
    "RequestResult", "request_promotion", "debt_door", "reply",
]

#: The texts this module asks for, besides those of :mod:`cogno_praxis.league.rooms`.
TEXTS = (
    TextSpec("hero.title_pasted", "private", editable=True),
    TextSpec("promotion.requested", "private", ("title",), editable=True),
    TextSpec("promotion.missing", "private", ("courses", "badges"), editable=True),
    TextSpec("promotion.capped", "private", editable=True),
    TextSpec("promotion.no_sponsor", "private", editable=True),
    TextSpec("promotion.already_asked", "private", editable=True),
    TextSpec("promotion.wait", "private", ("deadline",), editable=True),
    TextSpec("promotion.in_debt", "private", editable=True),
    TextSpec("promotion.to_sponsor", "private", ("code", "title"), editable=True),
    TextSpec("promotion.no_request", "private", editable=True),
    TextSpec("promotion.approved", "private", ("credit",), editable=True),
    TextSpec("promotion.sponsor_agreed", "private", editable=True),
    TextSpec("promotion.refused", "private", editable=True),
    TextSpec("promotion.no_effect", "private", editable=True),
    TextSpec("promotion.protege_approved", "private", ("code", "credit", "room"), editable=True),
    TextSpec("promotion.protege_refused", "private", editable=True),
    TextSpec("promotion.list", "private", ("list",), editable=True),
    TextSpec("promotion.list_empty", "private", editable=True),
    *shared("entry.title_pending"),
)

#: What ``events`` hears of each request and each answer to one: ``scope``, ``result``, a closed word, and
#: ``title``, the one that was asked for, 0 when there is none.
PROMOTION = "promotion"
#: What it hears of a message to somebody else: ``scope``, ``channel``, ``to`` (``sponsor`` or ``protege``)
#: and ``outcome``, a value of :class:`~cogno_praxis.league.ports.Delivery` or ``held``.
PROMOTION_NOTICE = "promotion_notice"
#: What it hears when something could not be read or given: ``scope``, ``step`` and ``error``, the class of
#: the exception.
PROMOTION_FAILED = "promotion_failed"

#: The two who are rewarded for a title, as the key of the event has them. Stored: the words do not change.
_PROTEGE, _SPONSOR = "afilhado", "padrinho"
#: The group of a token whose owner came in through none.
_NO_GROUP = "liga"
#: No credit is worth more: its value has 14 bits.
_MAX_CREDIT = (1 << 14) - 1


# ── what a message brings ────────────────────────────────────────────────────────────────────────────

class PromotionAction(enum.Enum):
    """What somebody may ask here."""

    ASK = "ask"              # a member asks for the next title
    MY_TITLE = "my_title"    # and for the code of the one they have
    APPROVE = "approve"      # a sponsor answers the request of a protégé
    REFUSE = "refuse"
    REQUESTS = "requests"    # and asks which of them wait for an answer


@dataclass(frozen=True)
class PromotionCommand:
    """A command, as the application read it. ``hero`` is the protégé of an answer, ``None`` when the code
    that came with it cannot be read."""

    action: PromotionAction
    hero: "Optional[int]" = None


def pasted_title(text: object) -> "Optional[int]":
    """The title whose code (:func:`~cogno_praxis.league.titles.issue_title`) is in ``text``, the first one
    that reads, or ``None``. It is a mark and buys nothing."""
    return next((title for badge in _badges_in(text) if (title := title_of_code(badge)) is not None), None)


# ── what is reached ──────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PromotionPorts:
    """What this module reads, writes and speaks through: the ports of
    :mod:`~cogno_praxis.league.sponsorship`, with its economy, what the company did not configure
    (``defaults``), and the ``tokens``. Without those nobody has any work to show, and no code or reward is
    given.

    A debt that cannot be read keeps a member from going up. ``unreadable_debt_blocks`` lets them pass when it
    is ``False``."""

    sponsor: SponsorPorts
    defaults: PromotionDefaults
    tokens: "Optional[TokenStore]" = field(default=None, repr=False)
    unreadable_debt_blocks: bool = True

    def __post_init__(self) -> None:
        self.sponsor.texts.require((*TEXTS, *_ROOM_TEXTS))


def debt_door(ports: SponsorPorts, config: "Mapping[str, Any]", *, now: datetime) -> "Optional[DebtDoor]":
    """How :func:`~cogno_praxis.league.titles.debt_blocks_title` learns if a member of this company owes: a
    loan with something to repay, after the day it was due. ``None`` when the company has no economy.

    The door reads the book and the member each time it is asked. It answers ``None`` when it cannot tell: the
    book was not given or cannot be read, a balance is not one, or something is owed under terms that are not
    there."""
    if _block(config, "economy").get("enabled") is not True:
        return None

    async def door(scope: str, hero: int) -> "Optional[bool]":
        try:
            member = await _by_hero(ports, scope, hero)
            if member is None or ports.economy is None:
                raise LeagueDataError("debt_unknown")
            # The size of a loan says how many could be lent to, which nobody asks here.
            at = await _standing_of(ports.economy.ledger(scope), member, today=now.date(), loan=1)
            loan = None if contract_of(member.loan) is None else member.loan
            if at.owed > 0 and (loan is None or (loan.scope, loan.hero) != (scope, hero)):
                raise LeagueDataError("loan_unreadable")
            return at.in_debt
        except Exception as exc:
            ports._tell(PROMOTION_FAILED, scope, step="debt", error=type(exc).__name__)
            return None

    return door


# ── a request ────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RequestResult:
    """What became of a request. ``result`` is a closed word:

    * ``sent``: it waits for the sponsor, and ``told`` is whether the notice arrived in this call;
    * ``pending``: it was waiting already, and the sponsor had been told;
    * ``wait``: the last one was refused or expired, and ``retry_on`` is the day of the next, ``None`` when
      that cannot be read;
    * ``blocked``: the member has an overdue debt, or nobody can tell;
    * ``missing``: the work is not done yet, and ``missing`` is what is left of it;
    * ``no_sponsor``, ``capped``, ``not_next``, ``team_only``, ``no_rule`` and ``inactive``: a verdict of
      :func:`~cogno_praxis.league.promotion.promotion_verdict`;
    * ``unknown``: no such member, or something that has to be known could not be read.

    ``title`` is the one that was asked for, and ``request`` the stored request, if one was reached."""

    result: str
    title: int = 0
    request: "Optional[TitleRequest]" = None
    missing: "Optional[Missing]" = None
    retry_on: "Optional[date]" = None
    told: bool = False


_REFUSALS = {
    PromotionVerdict.NOT_NEXT: "not_next",
    PromotionVerdict.TEAM_ONLY: "team_only",
    PromotionVerdict.NO_CHAIN: "no_sponsor",
    PromotionVerdict.INACTIVE: "inactive",
    PromotionVerdict.CAPPED: "capped",
    PromotionVerdict.MISSING: "missing",
    PromotionVerdict.NO_RULE: "no_rule",
}
#: What a member reads for each result. ``unknown`` has no text: it is an ordinary turn.
_SAID = {
    "sent": "promotion.requested", "pending": "promotion.already_asked", "wait": "promotion.wait",
    "blocked": "promotion.in_debt", "missing": "promotion.missing", "no_sponsor": "promotion.no_sponsor",
    "capped": "promotion.capped", "not_next": "entry.title_pending", "team_only": "entry.title_pending",
    "no_rule": "entry.title_pending", "inactive": "entry.title_pending",
}


async def request_promotion(ports: PromotionPorts, *, scope: str, config: "Mapping[str, Any]", origin: str,
                            door: "Optional[DebtDoor]", now: datetime, language: str,
                            contact: "Optional[str]" = None, hero: "Optional[int]" = None) -> RequestResult:
    """Open a request for the next title of a member, and tell the sponsor who answers it.

    A member (:data:`~cogno_praxis.league.promotion.ORIGIN_MEMBER`) is who writes, by their ``contact``, and
    never a ``hero`` somebody typed. The team (:data:`~cogno_praxis.league.promotion.ORIGIN_TEAM`) says the
    ``hero``. It vouches for the work, and for nothing else: the debt, the sponsors and the title of the
    sponsor count all the same. ``door`` is :func:`debt_door`'s answer, and has to be given.

    A request that waited too long is closed here, as of the day it was over. One that still waits is not
    opened again: its sponsor is told, if they never were. ``language`` is the sponsor's.

    A store that fails opens nothing. Raises :class:`~cogno_praxis.league.errors.LeagueDataError` for a call
    that does not say who, or that mixes the two."""
    _place_and_time(scope, now)
    by = {ORIGIN_MEMBER: (contact, hero), ORIGIN_TEAM: (hero, contact)}.get(origin)
    if by is None or by[0] is None or by[1] is not None:
        raise LeagueDataError("who_required")
    turn = _Turn(ports=ports, scope=scope, channel="", contact=contact or "", config=config, door=door,
                 now=now, language=language)
    result = await turn.ask(hero)
    turn.did(result.result, result.title)
    return result


# ── the private chat ─────────────────────────────────────────────────────────────────────────────────

async def reply(text: str, *, scope: str, channel: str, contact: str, config: "Mapping[str, Any]",
                command: "Callable[[str], Optional[PromotionCommand]]", ports: PromotionPorts, now: datetime,
                language: str) -> "Optional[str]":
    """The private answer to a command of :class:`PromotionAction` or to a pasted code of a title, or ``None``
    for an ordinary turn, which is every turn of a company that did not turn promotion on.

    It is for ``contact`` and for nobody else. The debt is asked with :func:`debt_door`, when a member asks
    and when somebody approves."""
    _place_and_time(scope, now)
    if not isinstance(text, str) or not promotion_enabled(config):
        return None
    door = debt_door(ports.sponsor, config, now=now)
    turn = _Turn(ports=ports, scope=scope, channel=channel, contact=contact, config=config, door=door,
                 now=now, language=language)
    if pasted_title(text) is not None:
        return await turn.say("hero.title_pasted")
    asked = command(text)
    if asked is None:
        return None
    if asked.action is PromotionAction.ASK:
        return await turn.answer(await request_promotion(
            ports, scope=scope, config=config, origin=ORIGIN_MEMBER, door=door, now=now, language=language,
            contact=contact))
    if asked.action is PromotionAction.MY_TITLE:
        return await turn.my_title()
    if asked.action is PromotionAction.APPROVE:
        return await turn.decide(asked.hero, approve=True)
    if asked.action is PromotionAction.REFUSE:
        return await turn.decide(asked.hero, approve=False)
    return await turn.requests()


@dataclass(frozen=True, repr=False)
class _Case:
    """A request somebody answers. ``decider`` is who does it first: the sponsor it names, or the root in
    their place."""

    sender: Member
    protege: Member
    request: TitleRequest
    sponsor: "Optional[Member]"
    decider: "Optional[int]"
    root: "Optional[int]"
    rules: PromotionConfig

    @property
    def answers(self) -> bool:
        """Whether the request waits for whoever wrote."""
        waits_for = self.root if self.request.state == REQUEST_SPONSOR_AGREED else self.decider
        return waits_for is not None and self.sender.hero == waits_for

    @property
    def answered(self) -> bool:
        """Whether whoever wrote may read what became of it."""
        return self.sender.hero in (self.decider, self.root)

    @property
    def needs_the_root(self) -> bool:
        """Whether the word of the sponsor is not enough, and is the one that comes now."""
        return (self.request.state == REQUEST_OPEN and self.request.to_title >= self.rules.root_ok_from
                and self.decider != self.root)


@dataclass(frozen=True, repr=False)
class _Turn:
    """One message of one person, or one request of the team."""

    ports: PromotionPorts
    scope: str
    channel: str
    contact: str
    config: "Mapping[str, Any]"
    door: "Optional[DebtDoor]"
    now: datetime
    language: str

    async def say(self, key: str, **fields: str) -> str:
        return await self.ports.sponsor.texts.render(self.scope, key, self.language, **fields)

    def did(self, result: str, title: int = 0) -> None:
        self.ports.sponsor._tell(PROMOTION, self.scope, result=result,
                                 title=title if title <= MAX_TITLE else 0)

    def _failed(self, step: str, exc: BaseException) -> None:
        self.ports.sponsor._tell(PROMOTION_FAILED, self.scope, step=step, error=type(exc).__name__)

    def _sent(self, channel: str, to: str, outcome: str) -> None:
        self.ports.sponsor._tell(PROMOTION_NOTICE, self.scope, channel=channel, to=to, outcome=outcome)

    async def _member(self, hero: "Optional[int]" = None) -> "Optional[Member]":
        """The member with this hero, or whoever writes, and ``None`` when they cannot be read as well:
        nothing is opened, decided or given for somebody nobody could read."""
        people = self.ports.sponsor
        try:
            return (await _by_contact(people, self.scope, self.contact) if hero is None
                    else await _by_hero(people, self.scope, hero))
        except Exception as exc:
            self._failed("member", exc)
            return None

    def _title_name(self, title: int) -> str:
        try:
            return self.ports.sponsor.texts.words(self.language).word("title", str(title))
        except KeyError:
            return str(title)

    # ── a member asks ────────────────────────────────────────────────────────────────────────────────

    async def answer(self, result: RequestResult) -> "Optional[str]":
        """What the member reads for a result of :func:`request_promotion`."""
        key, fields = _SAID.get(result.result), {}
        if key is None:
            return None
        if result.result == "sent":
            fields = {"title": self._title_name(result.title)}
        elif result.missing is not None:
            fields = {"courses": str(result.missing.courses), "badges": str(result.missing.badges)}
        elif result.result == "wait":
            day = result.retry_on
            fields = {"deadline": "" if day is None
                      else self.ports.sponsor.texts.words(self.language).day(day)}
        return await self.say(key, **fields)

    async def ask(self, hero: "Optional[int]") -> RequestResult:
        origin = ORIGIN_MEMBER if hero is None else ORIGIN_TEAM
        member = await self._member(hero)
        rules = promotion_config(self.config, defaults=self.ports.defaults)
        if member is not None and member.request is not None and request_expired(
                member.request, self.now, rules.wait_days):
            member = await self._expire(member, member.request, rules)
        if member is None:
            return RequestResult("unknown")
        title, request = member.title + 1, member.request
        if request is not None and request.state in REQUEST_LIVE:
            told = await self._tell_sponsor(request) if request.state == REQUEST_OPEN else None
            return RequestResult("pending" if told is None else "sent", request.to_title, request,
                                 told=told is True)
        if request is not None and not may_ask_again(request, self.now, rules.retry_days):
            return RequestResult("wait", title, request, retry_on=self._retry_day(request, rules))
        if origin == ORIGIN_MEMBER and not rules.member_opens:
            return RequestResult("team_only", title)
        if await self._owes(member):
            return RequestResult("blocked", title)
        verdict, missing = await self._judge(member, title, origin, rules)
        if verdict is not PromotionVerdict.OK:
            return RequestResult("unknown" if verdict is None else _REFUSALS[verdict], title, missing=missing)
        try:
            opened, request = await self.ports.sponsor.members.open_request(TitleRequest(
                scope=self.scope, hero=member.hero, from_title=member.title, to_title=title, origin=origin,
                sponsor=member.sponsor), at=self.now.isoformat())
        except Exception as exc:
            self._failed("open", exc)
            return RequestResult("unknown", title)
        if opened is not True or request is None:
            return RequestResult("pending", title, request)      # another call was first
        return RequestResult("sent", title, request, told=await self._tell_sponsor(request) is True)

    async def _expire(self, member: Member, request: TitleRequest,
                      rules: PromotionConfig) -> "Optional[Member]":
        """Close a request nobody answered as of the day it was over, so that the time to ask again counts
        from there, and read the member again."""
        try:
            over = _instant(str(request.opened_at), self.now) + timedelta(days=rules.wait_days)
            await self.ports.sponsor.members.decide_request(
                self.scope, member.hero, request.to_title, DECISION_EXPIRE, at=over.isoformat())
        except Exception as exc:
            self._failed("expire", exc)
            return None
        return await self._member(member.hero)

    def _retry_day(self, request: TitleRequest, rules: PromotionConfig) -> "Optional[date]":
        try:
            return (_instant(str(request.decided_at), self.now) + timedelta(days=rules.retry_days)).date()
        except (ValueError, OverflowError):
            return None

    async def _owes(self, member: Member) -> bool:
        return await debt_blocks_title(self.door, self.scope, member.hero,
                                       unreadable_blocks=self.ports.unreadable_debt_blocks,
                                       events=self.ports.sponsor.events)

    async def _judge(self, member: Member, title: int, origin: str, rules: PromotionConfig) \
            -> "tuple[Optional[PromotionVerdict], Optional[Missing]]":
        """The verdict of :func:`~cogno_praxis.league.promotion.promotion_verdict`, with what is missing when
        that is it. No verdict when the sponsors could not be read, or when what could not be read is all that
        is in the way."""
        people, root = self.ports.sponsor, root_hero(self.config)
        chain = await read_chain_verdict(people.members, self.scope, member.hero, root=root,
                                         events=people.events)
        if chain is None:
            return None, None
        sponsor, sponsor_title = None, 0
        if member.sponsor is not None:
            sponsor = await self._member(member.sponsor)
            sponsor_title = effective_title(member.sponsor, sponsor.title if sponsor is not None else 0,
                                            root=root)
        rule = title_rules(self.config, defaults=self.ports.defaults).get(title)
        progress = None if origin == ORIGIN_TEAM else await self._progress(member.hero, title)
        verdict = promotion_verdict(
            current_title=member.title, target_title=title, origin=origin,
            active=member.state == STATE_ACTIVE, exited=member.exit is not None, chain=chain,
            sponsor_title=sponsor_title, rule=rule, progress=progress or Progress(disciplines=0),
            team_opens_from=rules.team_opens_from)
        if verdict is PromotionVerdict.CAPPED and sponsor is None and member.sponsor is not None:
            return None, None
        if verdict is not PromotionVerdict.MISSING or rule is None:
            return verdict, None
        return (None, None) if progress is None else (verdict, requirements_missing(rule, progress))

    async def _progress(self, hero: int, title: int) -> "Optional[Progress]":
        if self.ports.tokens is None:
            return None
        try:
            return await progress_of(self.ports.tokens, self.scope, hero, title=title)
        except Exception as exc:
            self._failed("progress", exc)
            return None

    async def _tell_sponsor(self, request: TitleRequest) -> "Optional[bool]":
        """Tell whoever answers ``request`` that it waits for them, once for each request. ``None`` when it
        was already done, and else whether it arrived now. What is held by the pause or by a limit is told the
        next time the member asks."""
        people = self.ports.sponsor
        if people.ledger is None or people.sender is None or request.sponsor is None:
            return False
        ref = f"{request.hero}:{request.to_title}:{request.opened_at}"
        try:
            if await people.ledger.ref_sent(self.scope, SENT_TITLE_NOTICE, ref):
                return None
            to = await _by_hero(people, self.scope, request.sponsor)
            if to is not None and to.exit is not None:
                root = root_hero(self.config)
                to = None if root is None else await _by_hero(people, self.scope, root)
            if to is None or not to.contact:
                return False
            if not await _may_send(people.ledger, self.scope, self.config, self.now):
                self._sent(to.channel, "sponsor", HeroSend.HELD.value)
                return False
            text = await self.say("promotion.to_sponsor", code=hero_code(request.hero),
                                  title=self._title_name(request.to_title))
            outcome = await _send_once(people, people.ledger, people.sender, Sent(
                scope=self.scope, channel=to.channel, kind=SENT_TITLE_NOTICE, contact=to.contact, ref=ref),
                text, now=self.now)
        except Exception as exc:
            self._failed("notice", exc)
            return False
        if outcome is None:
            return None
        self._sent(to.channel, "sponsor", outcome.value)
        return outcome is Delivery.DELIVERED

    async def my_title(self) -> "Optional[str]":
        """The code of the title a member has, the same one every time."""
        member = await self._member()
        if member is None:
            return None
        if member.title < 1:
            return await self.say("promotion.no_request")
        return await self._title_code(member, member.title, self.channel) or None

    async def _title_code(self, member: Member, title: int, channel: str) -> "Optional[str]":
        """The code of a title, ``""`` with nowhere to keep it or nobody to give it to, and ``None`` when it
        failed."""
        if self.ports.tokens is None or not member.contact:
            return ""
        try:
            return await issue_title(
                self.ports.tokens, scope=self.scope, group=member.entry_group or channel or _NO_GROUP,
                contact=member.contact, hero=member.hero, title=title)
        except Exception as exc:
            self._failed("title_code", exc)
            return None

    # ── a sponsor answers ────────────────────────────────────────────────────────────────────────────

    async def decide(self, hero: "Optional[int]", *, approve: bool) -> str:
        """The answer of a sponsor, or of the root, to the request of ``hero``."""
        nothing = await self.say("promotion.no_effect")
        protege = None if hero is None else await self._member(hero)
        request = None if protege is None else protege.request
        if protege is None or request is None:
            self.did("no_effect")
            return nothing
        case, done = await self._case(protege, request), None
        if case is not None:
            done = await (self._approve(case) if approve else self._refuse(case))
        if done is None:
            self.did("no_effect", request.to_title)
        return nothing if done is None else done

    async def _case(self, protege: Member, request: TitleRequest) -> "Optional[_Case]":
        sender = await self._member()
        if sender is None or request.sponsor is None:
            return None
        root, sponsor = root_hero(self.config), await self._member(request.sponsor)
        left = sponsor is not None and sponsor.exit is not None
        return _Case(sender=sender, protege=protege, request=request, sponsor=sponsor,
                     decider=root if left else request.sponsor, root=root,
                     rules=promotion_config(self.config, defaults=self.ports.defaults))

    async def _move(self, case: _Case, decision: str) -> "Optional[bool]":
        """Take ``decision``. Whether this call did it, and ``None`` when it does not apply any more."""
        moved, kept = await self.ports.sponsor.members.decide_request(
            self.scope, case.protege.hero, case.request.to_title, decision, by=case.sender.hero,
            at=self.now.isoformat())
        if moved is True:
            return True
        return False if kept is not None and kept.state == REQUEST_DECIDED_TO[decision] else None

    async def _approve(self, case: _Case) -> "Optional[str]":
        request = case.request
        if request.state == REQUEST_APPROVED:
            return await self._granted(case, first=False) if case.answered else None
        if not case.answers or await self._owes(case.protege):
            return None
        verdict, _missing = await self._judge(case.protege, request.to_title, request.origin, case.rules)
        if verdict is not PromotionVerdict.OK:
            return None
        if case.needs_the_root:
            if await self._move(case, DECISION_SPONSOR_AGREES) is None:
                return None
            self.did("sponsor_agreed", request.to_title)
            return await self.say("promotion.sponsor_agreed")
        moved = await self._move(case, DECISION_APPROVE)
        return None if moved is None else await self._granted(case, first=moved)

    async def _refuse(self, case: _Case) -> "Optional[str]":
        if case.request.state == REQUEST_REFUSED:
            if not case.answered:
                return None
        else:
            moved = await self._move(case, DECISION_REFUSE) if case.answers else None
            if moved is None:
                return None
            if moved:
                await self._tell_protege(case.protege, "promotion.protege_refused")
        self.did("refused", case.request.to_title)
        return await self.say("promotion.refused")

    async def _granted(self, case: _Case, *, first: bool) -> str:
        """What follows a title that was granted. Nothing here takes it back. Each reward is the same credit
        however often it is asked for, so the same answer given again makes up for one the store lost. Only the
        sponsor the request names reads the code of theirs."""
        title = case.request.to_title
        credit = await self._reward(case.sponsor, case.protege.hero, title, _SPONSOR,
                                    case.rules.reward_sponsor)
        if first:
            await self._give(case)
        else:
            await self._reward(case.protege, case.protege.hero, title, _PROTEGE, case.rules.reward_member)
        self.did("approved", title)
        return await self.say("promotion.approved",
                              credit=credit if case.sender.hero == case.request.sponsor else "")

    async def _give(self, case: _Case) -> None:
        """What a member gets with a title: its code, the reward, the line about the room, and the code of a
        hero when this is the title that makes them one."""
        hero, title = case.protege.hero, case.request.to_title
        member = await self._member(hero) or replace(case.protege, title=title)
        code = await self._title_code(member, title, member.channel)
        credit = await self._reward(member, hero, title, _PROTEGE, case.rules.reward_member)
        if code is not None:         # without it there is nothing to tell yet: they may ask for it
            await self._tell_protege(member, "promotion.protege_approved", code=code, credit=credit,
                                     room=await self._room_of(member))
        if case.request.from_title < min_hero_title(self.config) <= title:
            await send_hero_code_once(self.ports.sponsor, scope=self.scope, hero=hero, config=self.config,
                                      now=self.now, language=self.language)

    async def _reward(self, member: "Optional[Member]", protege: int, title: int, who: str,
                      amounts: "Mapping[str, Any]") -> str:
        """The code of the credit for a title, or ``""`` when there is none. The event is the TITLE of this
        protégé and not the member who is paid, so a sponsor has one for each protégé."""
        amount = amounts.get(str(title))
        if (self.ports.tokens is None or member is None or not member.contact
                or type(amount) is not int or amount <= 0):
            return ""
        try:
            kept = await self.ports.tokens.issue(LeagueToken(
                scope=self.scope, kind=CREDIT, reason=REASON_EXTRA,
                event_key=f"subida:{protege}:{title}:{who}",
                group=member.entry_group or member.channel or _NO_GROUP, contact=member.contact,
                hero=member.hero, course=LEAGUE_COURSE, level=LEVELS[0], value=min(amount, _MAX_CREDIT)))
            if (kept.scope, kept.kind, kept.hero) != (self.scope, CREDIT, member.hero):
                raise LeagueDataError("credit_of_another")
            return make_league_credit_code(hero=kept.hero, value=kept.value, number=kept.number)
        except Exception as exc:
            self._failed("reward", exc)
            return ""

    async def _room_of(self, member: Member) -> str:
        """The line about the room of the new title, or ``""``. Nobody is put on a waiting list here."""
        try:
            return await room_line(
                member, channel=member.channel or self.channel, now=self.now,
                no_room_bands=policy_from_mapping(self.config).no_room_bands, rooms=self.ports.sponsor.rooms,
                waiting=None, texts=self.ports.sponsor.texts, language=self.language)
        except Exception as exc:
            self._failed("room", exc)
            return ""

    async def _tell_protege(self, member: Member, key: str, **fields: str) -> None:
        sender = self.ports.sponsor.sender
        if sender is None or not member.contact:
            return
        try:
            text = await self.say(key, **fields)
        except Exception as exc:
            self._failed("notice", exc)
            return
        outcome = await outcome_of(sender.to_contact(self.scope, member.contact, text))
        self._sent(member.channel, "protege", outcome.value)

    async def requests(self) -> "Optional[str]":
        """The requests that wait for whoever writes, by the code of the protégé and the title: never a
        name."""
        members = self.ports.sponsor.members
        try:
            sender = await _by_contact(self.ports.sponsor, self.scope, self.contact)
            waiting = [] if sender is None else await members.requests_of_sponsor(
                self.scope, sender.hero, states=REQUEST_LIVE)
            if any(sender is None or (r.scope, r.sponsor) != (self.scope, sender.hero) for r in waiting):
                raise LeagueDataError("request_of_another")
        except Exception as exc:
            self._failed("requests", exc)
            return None
        self.did("requests")
        if not waiting:
            return await self.say("promotion.list_empty")
        return await self.say("promotion.list", list="\n".join(
            f"{hero_code(r.hero)} \u2192 {self._title_name(r.to_title)}" for r in waiting))
