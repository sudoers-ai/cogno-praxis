"""What the conversation and the periodic run both read of the token book. Internal.

:mod:`cogno_praxis.league.book` takes the numbers it is given. Here they are read so that nothing is taken for
an amount it is not:

* a balance is a whole number, and it is never below zero where the account has a floor;
* a debt is repaid to who the BOOK says lent it, and only while the stored loan agrees with the book;
* a credit belongs to the company and to the member it is booked for.

What does not hold is :class:`BookUnreadable`. Nothing is booked, sold or said on it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Any, NamedTuple, Optional

from cogno_praxis.league.book import (
    DEBTS_ACCOUNT,
    Contract,
    Credit,
    EventHook,
    debt_account,
    hero_account,
    loan_key,
)
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import Loan, contract_of
from cogno_praxis.league.tokens import LeagueToken, TokenRefused, credit_of

__all__ = ["ECONOMY", "ECONOMY_FAILED", "BookUnreadable", "CheckedBook", "BookedLoan", "booked_loan",
           "open_loan", "hero_of", "is_hero", "day_in", "due_day", "credits_by_hero", "hearing", "tell_failed"]

#: What :data:`~cogno_praxis.league.ports.Events` hears of each write on the book, with the words of
#: :data:`~cogno_praxis.league.book.EventHook`: ``scope``, ``action``, ``result`` and ``n``.
ECONOMY = "economy"
#: What it hears when something was left as it was, because it could not be read: ``scope``, ``where`` and the
#: class of the ``error``.
ECONOMY_FAILED = "economy_failed"

_HERO_MAX = (1 << 30) - 1
#: No token is worth more: its value has 14 bits.
_COINS_MAX = (1 << 14) - 1
_HEROES = hero_account(0)[:-1]
_DEBTS = debt_account(0)[:-1]
_NUMBER = re.compile(r"[1-9][0-9]{0,9}")


class BookUnreadable(LeagueDataError):
    """The book, or what is stored about it, does not say what has to be known. The message is a closed word."""


def is_hero(value: object) -> bool:
    return type(value) is int and 1 <= value <= _HERO_MAX


def hero_of(account: object) -> "Optional[int]":
    """The hero of a ``hero_account``, written exactly as it writes one, or ``None`` for any other account."""
    if not isinstance(account, str) or not account.startswith(_HEROES):
        return None
    digits = account[len(_HEROES):]
    hero = int(digits) if _NUMBER.fullmatch(digits) else 0
    return hero if is_hero(hero) else None


def day_in(instant: object) -> "Optional[date]":
    """The day an ISO instant is written with, or ``None``."""
    try:
        return date.fromisoformat(instant[:10]) if isinstance(instant, str) else None
    except ValueError:
        return None


class CheckedBook:
    """A company's ledger, which refuses to answer with a balance that is not one."""

    def __init__(self, ledger: Any) -> None:
        self._ledger = ledger

    async def balance(self, account: str) -> int:
        value = await self._ledger.balance(account)
        if type(value) is not int or (value < 0 and account.startswith((_HEROES, _DEBTS))):
            raise BookUnreadable("balance")
        return value

    async def posting(self, key: str) -> Any:
        return await self._ledger.posting(key)

    async def post(self, key: str, legs: Any, *args: Any, **kw: Any) -> Any:
        return await self._ledger.post(key, legs, *args, **kw)


class BookedLoan(NamedTuple):
    """A loan as the book has it: who lent, how much, what it repays, and the day of the posting."""

    sponsor: int
    principal: int
    owed: int
    opened_on: "Optional[str]"


async def booked_loan(book: CheckedBook, hero: int) -> "Optional[BookedLoan]":
    """The loan of ``hero`` in the book, or ``None`` when nobody lent to them. A posting that is not, leg by
    leg, one that :func:`~cogno_praxis.league.book.lend` writes is unreadable."""
    posting = await book.posting(loan_key(hero))
    if posting is None:
        return None
    legs = {leg.account: leg.amount for leg in posting.legs}
    lenders = [other for account in legs if (other := hero_of(account)) is not None and other != hero]
    principal, owed = legs.get(hero_account(hero), 0), legs.get(debt_account(hero), 0)
    if (len(posting.legs) != 4 or len(lenders) != 1 or principal < 1 or owed < 1
            or legs != {hero_account(lenders[0]): -principal, hero_account(hero): principal,
                        debt_account(hero): owed, DEBTS_ACCOUNT: -owed}):
        raise BookUnreadable("loan")
    return BookedLoan(lenders[0], principal, owed, posting.on)


async def open_loan(book: CheckedBook, loan: "Optional[Loan]", *, scope: str,
                    hero: int) -> "Optional[Contract]":
    """The terms the open debt of ``hero`` repays under, or ``None`` when nothing is owed.

    With something owed, the stored ``loan`` and the book have to agree on who lent and on how much. A credit
    is booked once, so one booked without its terms would never repay: it waits instead."""
    owed = await book.balance(debt_account(hero))
    if owed == 0:
        return None
    contract, booked = contract_of(loan), await booked_loan(book, hero)
    if (loan is None or contract is None or booked is None or loan.scope != scope or loan.hero != hero
            or contract.sponsor != booked.sponsor or loan.terms.owed != booked.owed or owed > booked.owed):
        raise BookUnreadable("loan")
    return contract


def due_day(loan: "Optional[Loan]") -> "Optional[date]":
    """The day a stored loan is due, or ``None`` when there is none or it cannot be read."""
    contract = contract_of(loan)
    return contract.due_on if contract is not None else None


def credits_by_hero(rows: "Iterable[LeagueToken]", *, scope: str,
                    today: date) -> "tuple[dict[int, list[Credit]], int]":
    """What the book takes from ``rows``, by member, and how many of them it cannot take: a row of another
    company, or one worth something that no token is worth. One whose day cannot be read is of ``today``."""
    out: "dict[int, list[Credit]]" = {}
    refused = 0
    for row in rows:
        try:
            credit = credit_of(row)
        except TokenRefused:
            refused += 1
            continue
        if credit is None:
            continue
        if row.scope != scope or not 0 <= row.coins <= _COINS_MAX:
            refused += 1
            continue
        if day_in(credit.issued_at) is None:
            credit = credit._replace(issued_at=today.isoformat())
        out.setdefault(row.hero, []).append(credit)
    return out, refused


def hearing(events: "Optional[Events]", scope: str) -> EventHook:
    """The hook of the book, as ``events`` hears it."""
    def hear(action: str, result: str, n: int) -> None:
        if events is not None:
            events(ECONOMY, {"scope": scope, "action": action, "result": result, "n": n})
    return hear


def tell_failed(events: "Optional[Events]", scope: str, where: str, exc: BaseException) -> None:
    """By the class alone: what a store raises can quote its row."""
    if events is not None:
        events(ECONOMY_FAILED, {"scope": scope, "where": where, "error": type(exc).__name__})
