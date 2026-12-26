"""The periodic run over the token book of a company: what a conversation left undone is done here.

An answer never waits for the book, so a credit may not be booked, an overdue loan has nobody to charge it, and
a loan may be in the book without its terms. :meth:`EconomyTick.run` puts it right, and running it again, or
twice at once, moves nothing more::

    from cogno_praxis.league.workers.economy_tick import EconomyTick

    tick = EconomyTick(config=config, economy=economy, members=members, tokens=tokens, ledger=ledger,
                       texts=texts, language="en", now=now, root_account=root_account,
                       defaults=OUR_ECONOMY, hours=(9, 20))
    summary = await tick.run("scope-1")          # TickSummary: every field is a count

1. the root member is credited with what the catalogue grew;
2. a loan whose terms were lost is written again, from its posting;
3. the credits since the economy began are booked, each repaying the open loan;
4. the overdue loans are charged;
5. who still owes is told, once a day. It is counted, and **nothing is sent** unless ``send`` is ``True``;
6. what is still missing from the book is counted.

**A member the book cannot speak for is left as they are**, counted in ``held``, and the others go on. A store
that is down is an exception: the run stops, and the next one starts again.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple, Optional

from cogno_praxis.league._book_reads import (
    ECONOMY_FAILED,
    BookUnreadable,
    CheckedBook,
    booked_loan,
    credits_by_hero,
    day_in,
    due_day,
    hearing,
    hero_of,
    is_hero,
    open_loan,
    tell_failed,
)
from cogno_praxis.league.book import (
    ACTION_TICK,
    RESULT_OK,
    Credit,
    Economy,
    EconomyDefaults,
    EventHook,
    charge,
    credit_key,
    debt_account,
    economy_config,
    hero_account,
    post_credits,
    raise_root_ceiling,
)
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import policy_from_mapping, send_allowance
from cogno_praxis.league.keys import EPOCH
from cogno_praxis.league.ports import Delivery, EconomyPort, Events, Now, Sender
from cogno_praxis.league.records import SENT_DUE_NOTICE, STATE_ACTIVE, Loan, Sent
from cogno_praxis.league.stores import LeagueConfigStore, MembersStore, SendLedger
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.tokens import TokenStore
from cogno_praxis.league.workers._notices import (
    NO_CHANNEL,
    Lines,
    config_of,
    deliver,
    instant,
    lines_of,
    time_of,
)

__all__ = ["TEXTS", "ECONOMY_FAILED", "TickSummary", "EconomyTick"]

#: ``charged`` is what THIS run took from the member, which is ``"0"`` when an earlier one did, and ``debt`` is
#: what they still owe.
TEXTS = (TextSpec("economy.due", "private", ("charged", "debt"), editable=True),)


class TickSummary(NamedTuple):
    """What one run did. Every field is a count, and never says who."""

    courses: int = 0      # the courses the root member was credited for
    heroes: int = 0       # the members whose credits were gone through
    charges: int = 0      # the overdue loans something was taken for
    contracts: int = 0    # the loans whose terms were written again
    notices: int = 0      # the members who owe past the day and were not told today
    sent: int = 0         # the ones who were told now
    unbooked: int = 0     # the credits that are still not in the book
    held: int = 0         # the members the book could not speak for


@dataclass(repr=False)
class _Run:
    """One run over one company."""

    scope: str
    data: "dict[str, Any]"
    rules: Economy
    book: CheckedBook
    at: datetime
    hear: EventHook
    loans: "dict[int, Loan]" = field(default_factory=dict)
    credits: "dict[int, list[Credit]]" = field(default_factory=dict)
    charged: "dict[int, int]" = field(default_factory=dict)
    held: "set[int]" = field(default_factory=set)

    @property
    def today(self) -> date:
        return self.at.date()


class EconomyTick:
    """The run, for every company of an application.

    * ``root_account`` reads the account of the root member off a company's configuration, ``None`` without one;
    * ``hours`` are the first hour of the day a notice may go out at, and the one it stops at;
    * ``send`` sends the notices, through ``sender``. With anything but ``True`` they are only counted. One that
      was refused, or whose answer was lost, is not tried again on the same day."""

    def __init__(self, *, config: LeagueConfigStore, economy: EconomyPort, members: MembersStore,
                 tokens: TokenStore, ledger: SendLedger, texts: Texts, language: str, now: Now,
                 root_account: "Callable[[Mapping[str, Any]], Optional[str]]", defaults: EconomyDefaults,
                 hours: "tuple[int, int]", sender: "Optional[Sender]" = None, send: bool = False,
                 events: "Optional[Events]" = None) -> None:
        first, last = hours
        if type(first) is not int or type(last) is not int or not 0 <= first < last <= 24:
            raise ValueError("hours are two whole hours of a day, in order")
        if send is True and sender is None:
            raise ValueError("a notice needs a channel to go out on")
        texts.require(TEXTS)
        self._config, self._economy, self._members, self._tokens = config, economy, members, tokens
        self._ledger, self._texts, self._language, self._now = ledger, texts, language, now
        self._root_account, self._defaults, self._hours = root_account, defaults, (first, last)
        self._sender, self._events = sender if send is True else None, events

    async def run(self, scope: str) -> TickSummary:
        """One company. One without an economy is a read of its configuration, and nothing else."""
        at = time_of(scope, self._now)
        data = await config_of(self._config, scope)
        rules = economy_config(data, defaults=self._defaults)
        if rules is None:
            return TickSummary()
        run = _Run(scope, data, rules, CheckedBook(self._economy.ledger(scope)), at,
                   hearing(self._events, scope))
        courses = await self._raise_root(run)
        for loan in await self._members.loans(scope):
            if loan.scope == scope and is_hero(loan.hero):
                run.loans[loan.hero] = loan
            else:
                tell_failed(self._events, scope, "loans", BookUnreadable("loan"))
        since = (rules.since or EPOCH).isoformat()
        run.credits, refused = credits_by_hero(await self._tokens.credits_since(scope, since), scope=scope,
                                               today=run.today)
        if refused:
            tell_failed(self._events, scope, "tokens", BookUnreadable("credit"))
        contracts = await self._write_lost_terms(run)
        heroes = await self._book_credits(run)
        charges = await self._charge_overdue(run)
        notices, sent = await self._tell_who_owes(run)
        unbooked = refused + await self._unbooked(run)
        run.hear(ACTION_TICK, RESULT_OK, unbooked)
        return TickSummary(courses, heroes, charges, contracts, notices, sent, unbooked, len(run.held))

    def _hold(self, run: _Run, hero: int, exc: BookUnreadable) -> None:
        """Leave a member as they are for the rest of the run. One who is held run after run needs a person."""
        run.held.add(hero)
        tell_failed(self._events, run.scope, "tick", exc)

    # ── the book ─────────────────────────────────────────────────────────────────────────────────────

    async def _raise_root(self, run: _Run) -> int:
        """Under the lock of the root member: two runs that read two catalogues would each credit the whole of
        their own."""
        account = self._root_account(run.data)
        if account is None:
            return 0
        root = hero_of(account)
        if root is None:
            tell_failed(self._events, run.scope, "root", BookUnreadable("root"))
            return 0
        try:
            async with self._economy.hero_lock(run.scope, root):
                return await raise_root_ceiling(run.book, root_account=account, catalog=run.rules.catalog,
                                                on_event=run.hear)
        except BookUnreadable as exc:
            tell_failed(self._events, run.scope, "root", exc)
            return 0

    async def _write_lost_terms(self, run: _Run) -> int:
        """The loans that are in the book and lost their terms, of the members with credits. It comes before the
        credits, because a credit booked without the terms of the loan never repays it."""
        written = 0
        for hero in [h for h in run.credits if h not in run.loans]:
            try:
                loan = await self._terms_from_book(run, hero)
            except BookUnreadable as exc:
                self._hold(run, hero, exc)
                continue
            if loan is None:
                continue
            if await self._members.save_loan(run.scope, hero, loan):
                written += 1
                run.loans[hero] = loan
                continue
            person = await self._members.by_hero(run.scope, hero)      # somebody else wrote them first
            if person is not None and person.loan is not None:
                run.loans[hero] = person.loan
        return written

    @staticmethod
    async def _terms_from_book(run: _Run, hero: int) -> "Optional[Loan]":
        """The loan of a member as its posting has it. The day it is due and the percentages are not in the
        book, so they are the ones the league has now."""
        booked = await booked_loan(run.book, hero)
        if booked is None:
            return None
        opened = day_in(booked.opened_on)
        if opened is None:
            raise BookUnreadable("loan")
        return Loan(run.scope, hero, booked.sponsor, LoanTerms(
            principal=booked.principal, owed=booked.owed, due_on=opened + timedelta(days=run.rules.due_days),
            return_pct=run.rules.return_pct, repay_pct=run.rules.repay_pct), opened.isoformat())

    async def _book_credits(self, run: _Run) -> int:
        heroes = 0
        for hero, credits in run.credits.items():
            if hero in run.held:
                continue
            try:
                async with self._economy.hero_lock(run.scope, hero):
                    contract = await open_loan(run.book, run.loans.get(hero), scope=run.scope, hero=hero)
                    await post_credits(run.book, hero=hero, credits=credits, contract=contract,
                                       on_event=run.hear)
            except BookUnreadable as exc:
                self._hold(run, hero, exc)
                continue
            heroes += 1
        return heroes

    async def _overdue(self, run: _Run) -> "list[tuple[int, Loan, int]]":
        """The loans past their day with something still owed, and how much. One whose day cannot be read is here
        too, for :func:`open_loan` to refuse."""
        found = []
        for hero, loan in run.loans.items():
            due = due_day(loan)
            if hero in run.held or (due is not None and due >= run.today):
                continue
            try:
                owed = await run.book.balance(debt_account(hero))
            except BookUnreadable as exc:
                self._hold(run, hero, exc)
                continue
            if owed > 0:
                found.append((hero, loan, owed))
        return found

    async def _charge_overdue(self, run: _Run) -> int:
        for hero, loan, _owed in await self._overdue(run):
            try:
                async with self._economy.hero_lock(run.scope, hero):
                    contract = await open_loan(run.book, loan, scope=run.scope, hero=hero)
                    if contract is None:
                        continue            # another run took the last of it
                    done = await charge(run.book, protege=hero, sponsor=contract.sponsor,
                                        loan_owed=loan.terms.owed, on_event=run.hear)
            except BookUnreadable as exc:
                self._hold(run, hero, exc)
                continue
            if done.charged > 0:
                run.charged[hero] = done.charged
        return len(run.charged)

    async def _unbooked(self, run: _Run) -> int:
        """The credits without a posting of their own. An event another member was already paid for is not in
        the book for this one."""
        missing = 0
        for hero, credits in run.credits.items():
            for credit in credits:
                posting = await run.book.posting(credit_key(credit.key))
                if posting is None or not any(leg.account == hero_account(hero) for leg in posting.legs):
                    missing += 1
        return missing

    # ── the notice ───────────────────────────────────────────────────────────────────────────────────

    async def _tell_who_owes(self, run: _Run) -> "tuple[int, int]":
        """Tell each member who owes past the day, once a day, under the pause, the day's limit and the spacing
        of the league. Returns how many were still to be told, and how many were."""
        overdue, sender = await self._overdue(run), self._sender
        if not overdue:
            return 0, 0
        day = run.today.isoformat()
        lines = Lines(await lines_of(self._ledger, run.scope, SENT_DUE_NOTICE), now=run.at)
        due = [(hero, owed, ref) for hero, _loan, owed in overdue if not lines.told(ref := f"{hero}:{day}")]
        if sender is None or not self._hours[0] <= run.at.hour < self._hours[1]:
            return len(due), 0
        policy = policy_from_mapping(run.data)
        last_at = await self._ledger.last_at(run.scope)
        last = instant(last_at, run.at) if last_at else None
        before = await self._ledger.count_day(run.scope, day)
        sent = 0
        for hero, owed, ref in due:
            if not send_allowance(before + sent, policy.per_day, last, policy.spacing_s, policy.paused,
                                  run.at)[0]:
                break
            if lines.refused_today(ref) or lines.gone(ref) is not None:
                continue
            outcome = await self._notice(run, sender, hero, ref, owed)
            if outcome is not None:
                last = run.at
            sent += outcome is Delivery.DELIVERED
        return len(due), sent

    async def _notice(self, run: _Run, sender: Sender, hero: int, ref: str, owed: int) -> "Optional[Delivery]":
        """The notice of one member, or ``None`` when nobody was written to: they left, there is no way to reach
        them, or another run has it."""
        person = await self._members.by_hero(run.scope, hero)
        if (person is None or person.scope != run.scope or person.hero != hero or not person.contact
                or person.state != STATE_ACTIVE or person.exit is not None):
            return None
        contact = person.contact
        text = await self._texts.render(run.scope, "economy.due", self._language,
                                        charged=str(run.charged.get(hero, 0)), debt=str(owed))
        line = Sent(scope=run.scope, channel=person.channel or NO_CHANNEL, kind=SENT_DUE_NOTICE,
                    day=run.today.isoformat(), contact=contact, ref=ref)
        return await deliver(self._ledger, line, lambda: sender.to_contact(run.scope, contact, text),
                             at=run.at.isoformat(), tried=lambda outcome: None, repeat_unsure=False, again=True)
