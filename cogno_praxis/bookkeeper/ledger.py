"""A generic double-entry ledger — the base any financial feature records against.

The cash-book (``service.py``, ``server.py``) answers one business's income and expenses in R$.
This module is the layer under it: a **unit-and-account** ledger where value moves in balanced
postings, each one idempotent under a caller-chosen key, and no row is ever deleted. It owns no
money semantics and no persona; it is ``unit``, ``account``, ``entry``, ``leg``, ``scope`` and
nothing above them. A host builds one over a store (the in-memory default here, or the Postgres
adapter in ``stores/postgres.py``) and posts to it in process — there is no model-facing tool.

Three rules are the whole contract:

* **a posting is balanced** — its legs sum to zero, or :class:`Ledger.post` refuses. Value is
  only ever MOVED between accounts, never created or destroyed by a posting.
* **a key is a posting** — ``post`` is keyed, and the same key always names the same posting.
  Re-posting an identical key is a no-op that returns what is there; re-posting a key with
  DIFFERENT legs is refused. The store's primary key ``(scope, tx_id)`` makes this hold under a
  race too (``stores/postgres.py``).
* **an account may have a floor** — a ``floored`` account may not be driven below zero. The debit
  of a floored account reads its balance under a per-account lock and the posting is refused if it
  would breach the floor, so two concurrent debits cannot both pass.

A **countable** unit (the default) moves in whole units — a leg amount must be an ``int``, and a
float is refused — because a thing you can count has no cents. A non-countable unit (``countable=
False``) carries the cash-book's own precision, two decimal places: 5.5 is written, read back and
re-posted as 5.5, and an amount with more places than the book keeps is refused instead of being
recorded as another number. Sums, comparisons and floors are taken in whole hundredths, never on
binary floats.

Nothing here logs.
"""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Iterable, Optional, Protocol, runtime_checkable

from cogno_praxis.bookkeeper.engine import LEG, BookkeeperError, resolve_date
from cogno_praxis.bookkeeper.store import Transaction

_ORDINAL = itertools.count()


def _stamp() -> str:
    """A strictly-increasing creation stamp (wall clock + a process ordinal) — legs are keyed by
    ``tx_id``, so this is only a tiebreaker, never an identity."""
    return f"{datetime.now(timezone.utc).isoformat()}-{next(_ORDINAL):09d}"


def _leg_index(tx: Transaction) -> int:
    """The ``<i>`` of a leg's ``<key>#<i>`` id — the write order a posting is reassembled in."""
    return int(tx.tx_id.rsplit("#", 1)[1])


class LedgerError(BookkeeperError):
    """A double-entry rule was broken — unbalanced legs, a key reused with different legs, a
    floor breach, or a bad amount. A subclass of :class:`BookkeeperError` so one ``except`` in a
    host catches both the cash-book's and the ledger's refusals."""


#: No leg reaches this: the table's column is ``numeric(14,2)``, twelve digits before the point.
_MAX_AMOUNT = 10 ** 12


@dataclass(frozen=True)
class Leg:
    """One signed movement of one account. A debit is negative, a credit positive.

    ``amount`` is typed for the countable unit this module is written for. In a non-countable
    ledger it is a ``float`` of at most two decimals, the cash-book's own type for money."""

    account: str
    amount: int


@dataclass(frozen=True)
class Posting:
    """A balanced set of legs written (or already present) under one ``key``."""

    key: str
    unit: str
    memo: str
    on: str
    legs: tuple[Leg, ...]


@runtime_checkable
class LedgerStore(Protocol):
    """The slice of a store the ledger writes legs to and reads balances from. The in-memory
    default (``InMemoryBookkeeperStore``) satisfies it; the host plugs its own. A leg shares the
    cash-book's row type (``Transaction`` with ``kind='leg'``) so both live in one table and the
    cash-book reads filter the legs out — wall (b)."""

    def add_leg(self, tx: Transaction) -> None: ...
    def legs_of_key(self, key: str) -> list[Transaction]: ...
    def legs_of_account(self, account: str, unit: str) -> list[Transaction]: ...


def _cents(amount: object) -> int:
    """An amount as whole hundredths, the precision the book keeps.

    Every sum, comparison and floor goes through here. A row read back from the table is a
    ``Decimal`` and the caller's amount a ``float``: ``Decimal("5.10") == 5.1`` is false, and
    three floats that balance on paper need not add up to zero."""
    return int((Decimal(str(amount)) * 100).to_integral_value(ROUND_HALF_UP))


def _stored_amount(amount: Any, *, countable: bool) -> Any:
    """A stored amount as a leg carries it: a whole ``int`` for a countable unit, else a ``float``
    of two decimals."""
    return int(amount) if countable else _cents(amount) / 100


def _checked_amount(amount: Any, *, countable: bool) -> Any:
    """The amount a leg may carry, or :class:`LedgerError`.

    A ``bool`` is not a quantity, a value that is not a finite number is not an amount, and one the
    column cannot hold — too large, or with more than two decimals — is refused, not altered."""
    if countable:
        if type(amount) is not int:
            raise LedgerError(
                f"a countable unit moves in whole units; {amount!r} is not an int")
    elif isinstance(amount, bool) or not isinstance(amount, (int, float, Decimal)):
        raise LedgerError(f"a leg amount is a number, not {type(amount).__name__}")
    elif not isinstance(amount, int) and not Decimal(amount).is_finite():
        raise LedgerError("a leg amount is a finite number")
    if not -_MAX_AMOUNT < amount < _MAX_AMOUNT:
        raise LedgerError("a leg amount must stay below 10**12, the most the book can hold")
    if countable:
        return amount
    exact = Decimal(str(amount))
    if exact != exact.quantize(Decimal("0.01")):
        raise LedgerError("a leg amount has at most two decimal places; round it before posting")
    return _stored_amount(amount, countable=False)


def check_legs(legs: Iterable[Leg], *, countable: bool) -> tuple[Leg, ...]:
    """Validate a posting's legs and return them as a tuple, or raise :class:`LedgerError`.

    Balanced (sum zero), non-empty, every account named, and every amount one the unit can carry:
    a plain ``int`` for a countable unit (``type(a) is int``; a ``bool`` is not a count and a
    ``float`` with no exact cents is not a whole unit), a finite number of at most two decimals
    for a non-countable one."""
    legs = tuple(legs)
    if not legs:
        raise LedgerError("a posting needs at least one leg")
    checked = []
    for leg in legs:
        if not leg.account:
            raise LedgerError("every leg names an account")
        checked.append(Leg(leg.account, _checked_amount(leg.amount, countable=countable)))
    total = sum(_cents(leg.amount) for leg in checked)
    if total != 0:
        raise LedgerError(
            f"the legs of a posting must sum to zero (they sum to {_shown(total)}); value is moved "
            "between accounts, never created or destroyed")
    return tuple(checked)


def _shown(total: int) -> str:
    """A sum of hundredths as the reader wrote its amounts: 100 → "1", 150 → "1.5"."""
    return f"{Decimal(total) / 100:f}"


def _same_posting(existing: Iterable[Leg], proposed: Iterable[Leg]) -> bool:
    """True if two sets of legs are the same posting — same (account, amount) multiset, any order."""
    return (Counter((leg.account, _cents(leg.amount)) for leg in existing)
            == Counter((leg.account, _cents(leg.amount)) for leg in proposed))


class Ledger:
    """An in-process double-entry ledger bound to one ``unit`` over a :class:`LedgerStore`.

    A host uses this against the in-memory store for a demo or a test; production records through
    the async Postgres ledger (``stores/postgres.py``), which keeps the same three rules under a
    real transaction and advisory locks.
    """

    def __init__(self, store: LedgerStore, *, unit: str, countable: bool = True,
                 today: Optional[Callable[[], date]] = None) -> None:
        self._store = store
        self._unit = unit
        self._countable = countable
        self._today: Callable[[], date] = today or date.today

    def post(self, key: str, legs: Iterable[Leg], memo: str = "", on: str = "", *,
             floored: Iterable[str] = ()) -> Posting:
        """Write a balanced posting under ``key``, idempotently, honouring account floors.

        ``key`` is the idempotency key: the same key with the same legs returns the posting
        already there and writes nothing; the same key with DIFFERENT legs is refused. A ``#`` in
        a key is refused — the leg id is ``<key>#<i>`` and the separator may not be ambiguous.

        ``on`` is the posting date (ISO ``YYYY-MM-DD``; blank → today). ``memo`` is a short label
        stored on every leg. ``floored`` names the accounts a debit of this posting may not drive
        below zero — a floored account that this posting debits has its balance checked, and the
        posting is refused with :class:`LedgerError` if it would go negative.
        """
        if "#" in key:
            raise LedgerError(f"a posting key may not contain '#': {key!r}")
        legs = check_legs(legs, countable=self._countable)
        floored_set = set(floored)
        when = resolve_date(on, self._today())

        existing = self._legs(self._store.legs_of_key(key))
        if existing:
            if _same_posting(existing, legs):
                return Posting(key=key, unit=self._unit, memo=memo, on=when, legs=legs)
            raise LedgerError(
                f"key {key!r} is already posted with different legs; a key is one posting "
                "(correct it with a reversing posting under a new key, never by rewriting this)")

        # Floor: only an account this posting DEBITS and that the caller floored can breach a
        # floor. Read each such account's balance and refuse before writing anything.
        debited_floored = sorted({leg.account for leg in legs if leg.amount < 0} & floored_set)
        for account in debited_floored:
            delta = sum(_cents(leg.amount) for leg in legs if leg.account == account)
            if _cents(self.balance(account)) + delta < 0:
                raise LedgerError(
                    f"account {account!r} would go below its floor of 0; nothing was posted")

        for i, leg in enumerate(legs):
            self._store.add_leg(Transaction(
                tx_id=f"{key}#{i}", kind=LEG, identity_id="", description=memo,
                amount=leg.amount, tx_date=when, account=leg.account, unit=self._unit,
                created_at=_stamp()))
        return Posting(key=key, unit=self._unit, memo=memo, on=when, legs=legs)

    def balance(self, account: str) -> int:
        """The account's balance in this ledger's unit — the signed sum of its legs (0 if none)."""
        total = sum(_cents(t.amount) for t in self._store.legs_of_account(account, self._unit))
        return _stored_amount(Decimal(total) / 100, countable=self._countable)

    def legs(self, account: str) -> list[Leg]:
        """Every leg of an account in this ledger's unit, as :class:`Leg` values."""
        return self._legs(self._store.legs_of_account(account, self._unit))

    def posting(self, key: str) -> Optional[Posting]:
        """The posting written under ``key`` in this ledger's unit, or ``None`` if the key names
        none here.

        The read that lets a host tell a key ALREADY posted (a re-post of it would be a no-op)
        from one it has yet to write, without posting to find out — and so tell a
        :class:`LedgerError` for *a key reused with other legs* from one for *a floor breach*.
        Returns the same legs, in the order they were written, and the same ``on`` date; it reads
        only this ledger's unit (and, in the store, this scope), so a key reused in another unit
        is not seen.
        """
        rows = sorted((t for t in self._store.legs_of_key(key) if t.unit == self._unit),
                      key=_leg_index)
        if not rows:
            return None
        legs = tuple(self._legs(rows))
        return Posting(key=key, unit=self._unit, memo=rows[0].description, on=rows[0].tx_date,
                       legs=legs)

    def _legs(self, rows: Iterable[Transaction]) -> list[Leg]:
        return [Leg(account=t.account, amount=_stored_amount(t.amount, countable=self._countable))
                for t in rows]
