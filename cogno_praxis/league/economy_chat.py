"""The token economy in a member's private chat: their balance, their protégés, and a course to buy.

The application says which messages are a command (``command``), and :func:`reply` answers for the member who
wrote, never for another. Every rule is :mod:`cogno_praxis.league.book`'s, and every word is the
application's::

    from cogno_praxis.league.economy_chat import EconomyAction, EconomyCommand, reply

    async def answer(text, contact):
        return await reply(text, scope="scope-1", contact=contact, config=config, economy=economy,
                           members=members, tokens=tokens, texts=texts, language="en", command=read_command,
                           root_account=root_account, defaults=OUR_ECONOMY, protege_hops=2, now=now)

* **``None`` is an ordinary turn**: no command, no economy, or a sender who is no active member.
* **What cannot be read is not said.** A balance, a debt or a protégé that cannot be known gives no statement
  and sells nothing: the answer is ``None`` too, and ``events`` hears :data:`ECONOMY_FAILED`.
* **A purchase happens once.** It is one posting of the member and the course, so a message that arrives again
  finds the course bought. The member's credits are booked before it, under the same lock.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from cogno_praxis.league._book_reads import (
    ECONOMY,
    ECONOMY_FAILED,
    BookUnreadable,
    CheckedBook,
    credits_by_hero,
    due_day,
    hearing,
    hero_of,
    open_loan,
    tell_failed,
)
from cogno_praxis.league.book import (
    Credit,
    Economy,
    EconomyDefaults,
    PurchaseResult,
    Standing,
    buy,
    course_price,
    debt_account,
    economy_config,
    hero_account,
    post_credits,
    purchase_key,
    standing,
    statement_code,
)
from cogno_praxis.league.economy import PurchaseVerdict
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import StatementState, discipline_token, hero_code
from cogno_praxis.league.ports import EconomyPort, Events, Now
from cogno_praxis.league.records import STATE_ACTIVE, Loan, Member
from cogno_praxis.league.stores import MembersStore
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.tokens import TokenStore

__all__ = ["TEXTS", "ECONOMY", "ECONOMY_FAILED", "EconomyAction", "EconomyCommand", "reply"]

TEXTS = (
    TextSpec("economy.statement", "private",
             ("balance", "free", "debt", "due", "course", "price", "statement"), editable=True),
    TextSpec("economy.proteges", "private", ("proteges",), editable=True),
    TextSpec("economy.bought", "private", ("course", "balance"), editable=True),
    TextSpec("economy.already_bought", "private", ("course", "statement"), editable=True),
    TextSpec("economy.not_enough", "private", ("course", "missing"), editable=True),
    TextSpec("economy.in_debt", "private", editable=True),
    TextSpec("economy.course_free", "private", ("course",), editable=True),
    TextSpec("economy.course_refused", "private", ("course",), editable=True),
)


class EconomyAction(enum.Enum):
    """What a member may ask of the economy in private."""

    BALANCE = "balance"
    PROTEGES = "proteges"
    BUY = "buy"


@dataclass(frozen=True)
class EconomyCommand:
    """A command, as the application read it. ``course`` is the id of the course to buy, and only
    :attr:`EconomyAction.BUY` has one."""

    action: EconomyAction
    course: "Optional[str]" = None


async def reply(text: str, *, scope: str, contact: str, config: "Mapping[str, Any]",
                economy: "Optional[EconomyPort]", members: MembersStore, tokens: TokenStore, texts: Texts,
                language: str, command: "Callable[[str], Optional[EconomyCommand]]",
                root_account: "Callable[[Mapping[str, Any]], Optional[str]]", defaults: EconomyDefaults,
                protege_hops: int, now: Now, any_state: bool = False, no_proteges: "Optional[str]" = None,
                events: "Optional[Events]" = None) -> "Optional[str]":
    """The private reply to a command of the economy, or ``None`` for an ordinary turn.

    * ``root_account`` reads the account of the root member, who is paid for a course, off the configuration.
      ``None`` is «nobody to pay», and then nothing is sold;
    * ``protege_hops`` is how far down the sponsors a member sees. Only at 1 are they the ones this member
      lent to;
    * ``any_state``, when it is ``True``, answers a member who is not active as well;
    * ``no_proteges`` stands for an empty list of protégés: without it, the ``none`` of the words of the
      application."""
    if economy is None or not isinstance(text, str):
        return None
    asked = command(text)
    if asked is None:
        return None
    rules = economy_config(config, defaults=defaults)
    if rules is None:
        return None
    at = now()
    if not (isinstance(scope, str) and scope.strip()) or at.utcoffset() is None:
        raise LeagueDataError("an economy belongs to a company, and its time has a zone")
    if type(protege_hops) is not int or protege_hops < 1:
        raise LeagueDataError("protege_hops")
    try:
        texts.require(TEXTS)
        member = await members.by_contact(scope, contact)
        if (member is None or member.scope != scope
                or any_state is not True and (member.state != STATE_ACTIVE or member.exit is not None)):
            return None
        turn = _Turn(scope=scope, member=member, rules=rules, economy=economy,
                     book=CheckedBook(economy.ledger(scope)), members=members, tokens=tokens, texts=texts,
                     language=language, hops=protege_hops, today=at.date(), no_proteges=no_proteges,
                     events=events)
        if asked.action is EconomyAction.BALANCE:
            return await turn.balance()
        if asked.action is EconomyAction.PROTEGES:
            return await turn.proteges()
        if asked.action is EconomyAction.BUY:
            return await turn.buy(asked.course or "", root_account(config))
    except Exception as exc:
        tell_failed(events, scope, "chat", exc)
    return None


@dataclass(frozen=True, repr=False)
class _Turn:
    """One command of one member."""

    scope: str
    member: Member
    rules: Economy
    economy: EconomyPort
    book: CheckedBook
    members: MembersStore
    tokens: TokenStore
    texts: Texts
    language: str
    hops: int
    today: date
    no_proteges: "Optional[str]"
    events: "Optional[Events]"

    # ── the three commands ───────────────────────────────────────────────────────────────────────────

    async def balance(self) -> str:
        credits = await self._credits()
        async with self.economy.hero_lock(self.scope, self.member.hero):
            now = await self._booked(credits)
        code, course, price = await self._statement(now)
        due = due_day(self.member.loan)
        return await self._say(
            "economy.statement", balance=str(now.balance), free=str(now.free), debt=str(now.owed),
            due=self.texts.words(self.language).day(due) if due is not None else self._none(),
            course=course or self._none(), price=str(price), statement=code)

    async def proteges(self) -> str:
        """One line for each protégé, with their code and where their loan is: never a name."""
        lines = []
        for hero in await self._protege_heroes():
            person = await self.members.by_hero(self.scope, hero)
            if person is None or person.scope != self.scope or person.hero != hero:
                raise BookUnreadable("protege")
            owed = await self.book.balance(debt_account(hero))
            state = self._state(person.loan, owed)
            lines.append(f"{hero_code(hero)} \u2014 "
                         f"{self.texts.words(self.language).word('loan', state.name.lower())}")
        empty = self._none() if self.no_proteges is None else self.no_proteges
        return await self._say("economy.proteges", proteges="\n".join(lines) or empty)

    async def buy(self, course: str, root: "Optional[str]") -> "Optional[str]":
        if root is not None and hero_of(root) is None:
            raise BookUnreadable("root")
        credits = await self._credits()
        async with self.economy.hero_lock(self.scope, self.member.hero):
            now = await self._booked(credits)
            done = await buy(self.book, hero=self.member.hero, course=course, economy=self.rules,
                             root_account=root, in_debt=now.in_debt, on_event=hearing(self.events, self.scope))
        return await self._outcome(done, course, now)

    async def _outcome(self, done: PurchaseResult, course: str, now: Standing) -> "Optional[str]":
        verdict = done.verdict
        if verdict is PurchaseVerdict.OK:
            if not done.bought:
                return None                 # nobody to pay, or the book refused: nothing was sold
            balance = await self.book.balance(hero_account(self.member.hero))
            return await self._say("economy.bought", course=course, balance=str(balance))
        if verdict is PurchaseVerdict.BOUGHT:
            code, _course, _price = await self._statement(now)
            return await self._say("economy.already_bought", course=course, statement=code)
        if verdict is PurchaseVerdict.SHORT:
            return await self._say("economy.not_enough", course=course,
                                   missing=str((done.price or 0) - now.free))
        if verdict is PurchaseVerdict.IN_DEBT:
            return await self._say("economy.in_debt")
        return await self._say("economy.course_free" if verdict is PurchaseVerdict.FREE
                               else "economy.course_refused", course=course)

    # ── what they read ───────────────────────────────────────────────────────────────────────────────

    async def _credits(self) -> "list[Credit]":
        """What the member earned. When the tokens cannot be read the book is still true, and the periodic
        run books what is missing."""
        hero = self.member.hero
        try:
            rows = await self.tokens.of_hero(self.scope, hero)
        except Exception as exc:
            tell_failed(self.events, self.scope, "tokens", exc)
            return []
        by_hero, refused = credits_by_hero(rows, scope=self.scope, today=self.today)
        if refused or set(by_hero) - {hero}:
            tell_failed(self.events, self.scope, "tokens", BookUnreadable("credit"))
        return by_hero.get(hero, [])

    async def _booked(self, credits: "list[Credit]") -> Standing:
        """Book the credits and read where the member is. Call it under the member's lock."""
        member, book = self.member, self.book
        contract = await open_loan(book, member.loan, scope=self.scope, hero=member.hero)
        await post_credits(book, hero=member.hero, credits=credits, contract=contract,
                           on_event=hearing(self.events, self.scope))
        return standing(balance=await book.balance(hero_account(member.hero)),
                        owed=await book.balance(debt_account(member.hero)), due_on=due_day(member.loan),
                        today=self.today, loan=self.rules.loan)

    async def _statement(self, now: Standing) -> "tuple[str, Optional[str], int]":
        """The code of the statement, the next course on sale and its price."""
        course, price = await self._next_course()
        debts = [await self.book.balance(debt_account(hero)) for hero in await self._protege_heroes()]
        code = statement_code(
            hero=self.member.hero, day=self.today, balance=now.balance, free=now.free, open_amount=now.owed,
            due=due_day(self.member.loan), state=self._state(self.member.loan, now.owed),
            next_course=discipline_token(course) if course is not None else None, price=price,
            debtors=sum(1 for owed in debts if owed > 0), incoming=sum(debts), capacity=now.capacity,
            on_event=hearing(self.events, self.scope))
        return code, course, price

    async def _next_course(self) -> "tuple[Optional[str], int]":
        """The first course on sale, with a price, that the member did not buy yet."""
        for course in self.rules.order:
            price = None if course in self.rules.free else course_price(self.rules, course)
            if price is not None and await self.book.posting(purchase_key(self.member.hero, course)) is None:
                return course, price
        return None, 0

    async def _protege_heroes(self) -> "list[int]":
        return await self.members.confirmed_proteges(self.scope, self.member.hero, self.hops)

    def _state(self, loan: "Optional[Loan]", owed: int) -> StatementState:
        """Where a loan is, from what is still owed on it. A debt with no readable loan is not «no loan»."""
        due = due_day(loan)
        if owed > 0:
            if due is None:
                raise BookUnreadable("loan")
            return StatementState.IN_DEBT if self.today > due else StatementState.ON_TRACK
        return StatementState.PAID if loan is not None else StatementState.NO_LOAN

    def _none(self) -> str:
        return self.texts.words(self.language).word("filler", "none")

    async def _say(self, key: str, **fields: str) -> str:
        return await self.texts.render(self.scope, key, self.language, **fields)
