"""What the league asks of an application, in memory and for the tests alone: a clock that is told the time, a
channel that sends nothing, the records of a few people, and a token book. Every name and number is invented.
"""

from __future__ import annotations

import contextlib
from datetime import date, datetime, timedelta, timezone

from cogno_praxis.league.book import (
    DEBTS_ACCOUNT,
    InMemoryTokenLedger,
    Leg,
    debt_account,
    hero_account,
    loan_key,
)
from cogno_praxis.league.keys import discipline_token
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import STATE_ACTIVE, Member, Term
from cogno_praxis.league.scan import Token
from tests.unit._league_wire import encode_certificate

SCOPE, OTHER_SCOPE = "scope-kites", "scope-lamps"
CONTACT, HERO, COURSE = "contact-iris", 90_417, "tea_blending"
#: The company's zone: late in its day it is already the next one in UTC minus this.
ZONE = timezone(timedelta(hours=5, minutes=30))


class Clock:
    """The time, until it is told another."""

    def __init__(self, year: int = 2031, month: int = 3, day: int = 9, hour: int = 15,
                 minute: int = 30) -> None:
        self.at = datetime(year, month, day, hour, minute, tzinfo=ZONE)

    def __call__(self) -> datetime:
        return self.at

    def pass_(self, **span: int) -> None:
        self.at += timedelta(**span)


class Outbox:
    """A :class:`~cogno_praxis.league.ports.Sender` that keeps what it was given. ``answers`` are what it says
    of each message, in turn, the last one for all the rest: a :class:`Delivery`, or an error to raise."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers) or [Delivery.DELIVERED]
        self.sent: "list[tuple[str, str, str]]" = []

    async def to_contact(self, scope: str, contact: str, text: str) -> object:
        self.sent.append((scope, contact, text))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    @property
    def texts(self) -> "list[str]":
        return [text for _scope, _contact, text in self.sent]


class People:
    """The part of a :class:`~cogno_praxis.league.stores.MembersStore` a conversation reads. ``broken``
    are the calls that fail."""

    def __init__(self, *members: Member, terms: "dict | None" = None, broken: "tuple[str, ...]" = ()) -> None:
        self.members = list(members)
        self.terms = {(SCOPE, hero): term for hero, term in (terms or {}).items()}
        self.broken = set(broken)

    def _asked(self, call: str) -> None:
        if call in self.broken:
            raise RuntimeError(f"no answer for {CONTACT}")

    async def by_contact(self, scope: str, contact: str) -> "Member | None":
        self._asked("by_contact")
        return next((m for m in self.members if (m.scope, m.contact) == (scope, contact)), None)

    async def by_hero(self, scope: str, hero: int) -> "Member | None":
        self._asked("by_hero")
        return next((m for m in self.members if (m.scope, m.hero) == (scope, hero)), None)

    async def term_of(self, scope: str, hero: int) -> "Term | None":
        self._asked("term_of")
        return self.terms.get((scope, hero))


def member(hero: int = HERO, contact: str = CONTACT, **more: object) -> Member:
    return Member(**{"scope": SCOPE, "hero": hero, "contact": contact, "state": STATE_ACTIVE, **more})


class Purse:
    """An :class:`~cogno_praxis.league.ports.EconomyPort` with one ledger for each company. With ``broken`` no
    ledger answers."""

    def __init__(self) -> None:
        self.ledgers: "dict[str, InMemoryTokenLedger]" = {}
        self.broken: "BaseException | None" = None
        self.locked: "list[tuple[str, int]]" = []

    def ledger(self, scope: str) -> InMemoryTokenLedger:
        if self.broken is not None:
            raise self.broken
        return self.ledgers.setdefault(scope, InMemoryTokenLedger())

    @contextlib.asynccontextmanager
    async def hero_lock(self, scope: str, hero: int):
        self.locked.append((scope, hero))
        yield

    async def moves(self, account: str, amount: int, *, key: str = "", scope: str = SCOPE) -> None:
        """Put ``amount`` in an account, or take it out."""
        await self.ledger(scope).post(key or f"{account}:{amount}",
                                      [Leg(account, amount), Leg("else", -amount)])

    async def owes(self, hero: int, amount: int, scope: str = SCOPE) -> None:
        await self.moves(debt_account(hero), amount, scope=scope)

    async def lends(self, hero: int, *, sponsor: int, principal: int, owed: int, scope: str = SCOPE) -> None:
        """The posting of a loan, by a sponsor who had what they lend."""
        await self.moves(hero_account(sponsor), principal, scope=scope)
        await self.ledger(scope).post(loan_key(hero), [
            Leg(hero_account(sponsor), -principal), Leg(hero_account(hero), principal),
            Leg(debt_account(hero), owed), Leg(DEBTS_ACCOUNT, -owed)])


def certificate(hero: int = HERO, course: str = COURSE, *, version: int = 1,
                field: "int | None" = None) -> Token:
    """A certificate as it is found in a message."""
    return Token("certificate", encode_certificate(
        hero=hero, version=version, field=discipline_token(course) if field is None else field,
        day=date(2031, 1, 2)), crc_ok=True)
