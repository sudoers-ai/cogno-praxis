"""The token book of a league: loans, purchases, charges and the yield of the catalogue, as postings.

:mod:`cogno_praxis.league.economy` says what a rule allows and what it costs. This module applies it to
a double-entry ledger (:mod:`cogno_praxis.bookkeeper.ledger`): each function reads the balances it
needs, asks for the verdict and writes ONE balanced posting under a key that names the event, so
running it again moves nothing.

* :func:`post_credits` books what a member earned and repays an open loan out of it;
* :func:`lend`, :func:`buy` and :func:`charge` move tokens between members;
* :func:`raise_root_ceiling` credits the root member with what the catalogue can yield;
* :func:`standing` and :func:`statement_code` say where a member is.

The caller supplies the book (:func:`token_ledger` over Postgres, :class:`InMemoryTokenLedger` for tests),
the root member's account, a place to keep the terms of a loan (:class:`SaveContract`) and, if it wants
one, a hook that hears of each write (:data:`EventHook`). This module logs nothing.

**Lock the member who pays.** The ledger keeps an account from going below zero, but «only the FREE
balance may be spent» weighs two accounts, so the caller serialises the operations of one member: the
sponsor in :func:`lend`, the buyer in :func:`buy`, the debtor in :func:`charge` and
:func:`post_credits`. If the lock is an advisory lock of the same database, its key must not be the one
the ledger takes for an account, ``<scope>/<unit>/<account>``.

That lock does not order two sponsors who lend to the same newcomer, since each one holds a lock of
their own. :func:`lend` settles it by the book: the first posting is the loan, and the other sponsor
pays nothing and is told that the loan is already there.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple, Optional, Protocol

from cogno_praxis.bookkeeper.ledger import Ledger, LedgerError, Leg, Posting
from cogno_praxis.bookkeeper.store import InMemoryBookkeeperStore
from cogno_praxis.league.economy import (
    LoanTerms,
    LoanVerdict,
    PurchaseVerdict,
    capacity,
    course_question_yield,
    course_work_yield,
    free_balance,
    loan_open,
    loan_verdict,
    price,
    purchase_verdict,
    repayment,
)
from cogno_praxis.league.keys import EPOCH, StatementState, make_statement_code

if TYPE_CHECKING:
    from cogno_praxis.bookkeeper.stores.postgres import AsyncPgLedger

__all__ = [
    "TOKEN_UNIT", "token_ledger", "InMemoryTokenLedger",
    "MINT_ACCOUNT", "DEBTS_ACCOUNT", "hero_account", "debt_account", "catalog_account",
    "CREDIT_PREFIX", "LOAN_PREFIX", "CHARGE_PREFIX", "PURCHASE_PREFIX", "ROOT_PREFIX",
    "credit_key", "loan_key", "charge_key", "purchase_key", "root_key",
    "CatalogCourse", "Economy", "EconomyDefaults", "economy_config", "economy_change",
    "Standing", "standing",
    "ACTION_POST_CREDITS", "ACTION_ROOT", "ACTION_LEND", "ACTION_BUY", "ACTION_CHARGE",
    "ACTION_STATEMENT", "ACTION_TICK", "ACTION_PURGE", "ACTIONS",
    "RESULT_OK", "RESULT_REFUSED", "RESULTS", "EventHook",
    "Credit", "Contract", "post_credits", "raise_root_ceiling",
    "SaveContract", "LoanResult", "lend",
    "course_price", "PendingPurchase", "pending_purchase", "PurchaseResult", "buy",
    "ChargeResult", "charge", "statement_code",
]

#: The unit of a token posting. Keep the tokens in a scope of their own as well, apart from money.
TOKEN_UNIT = "TOKEN"


def token_ledger(acquire: Any, scope: str) -> "AsyncPgLedger":
    """The token ledger of one ``scope`` over Postgres. ``acquire`` yields an async connection as a context
    manager. It needs the ``postgres`` extra."""
    from cogno_praxis.bookkeeper.stores.postgres import AsyncPgLedger
    return AsyncPgLedger(acquire, scope, unit=TOKEN_UNIT)


class InMemoryTokenLedger:
    """The same async surface as :func:`token_ledger`, in the memory of this process: for tests and
    development. ``store`` lets two ledgers share their postings."""

    def __init__(self, *, unit: str = TOKEN_UNIT, countable: bool = True,
                 today: Any = None, store: Optional[InMemoryBookkeeperStore] = None) -> None:
        self._store = store if store is not None else InMemoryBookkeeperStore()
        self._ledger = Ledger(self._store, unit=unit, countable=countable, today=today)

    async def ensure_schema(self, *, partitions: int = 8) -> None:
        """Nothing to do: it is here so that the two ledgers can take each other's place."""
        return None

    async def post(self, key: str, legs: "list[Leg]", memo: str = "", on: str = "", *,
                   floored: Any = ()) -> Posting:
        return self._ledger.post(key, legs, memo, on, floored=floored)

    async def balance(self, account: str) -> int:
        return self._ledger.balance(account)

    async def legs(self, account: str) -> "list[Leg]":
        return self._ledger.legs(account)

    async def posting(self, key: str) -> "Optional[Posting]":
        return self._ledger.posting(key)


# The accounts. The account of a hero and of a debt have a floor of zero. The other three have none:
# what they are below zero is what was created, and ``dividas`` mirrors the sum of the debts.
MINT_ACCOUNT = "criacao"
DEBTS_ACCOUNT = "dividas"


def hero_account(hero: int) -> str:
    """The balance of one member."""
    return f"heroi:{hero}"


def debt_account(hero: int) -> str:
    """What one member still owes. Its floor is what keeps a repayment from paying more than the debt."""
    return f"divida:{hero}"


def catalog_account(course: str) -> str:
    """What the root member was credited for one course, as a negative balance."""
    return f"catalogo:{course}"


# The posting keys. The same key always names the same event, and none may have a «#», which the
# ledger keeps for its own ids.
CREDIT_PREFIX = "cria:"
LOAN_PREFIX = "emp:"
CHARGE_PREFIX = "cob:"
PURCHASE_PREFIX = "preco:"
ROOT_PREFIX = "mestre:"


def credit_key(event_key: str) -> str:
    """The posting of one credit. ``event_key`` is the event's in the WHOLE book: see :class:`Credit`."""
    return f"{CREDIT_PREFIX}{event_key}"


def loan_key(protege: int) -> str:
    """The posting that opens the loan of a protégé. There is one per protégé, ever."""
    return f"{LOAN_PREFIX}{protege}"


def charge_key(protege: int, paid_before: int) -> str:
    """The posting of one charge. What was paid before is part of the key, so a charge after another
    repayment is a new event."""
    return f"{CHARGE_PREFIX}{protege}:{paid_before}"


def purchase_key(hero: int, course: str) -> str:
    """The posting of one member's purchase of one course."""
    return f"{PURCHASE_PREFIX}{hero}:{course}"


def root_key(course: str, total: int) -> str:
    """The posting that lifts the root member to a course's whole yield."""
    return f"{ROOT_PREFIX}{course}:{total}"


# The range of each number of the configuration.
_MIN_TITLE_MAX = 6
_LOAN_RANGE = (1, (1 << 20) - 1)
_PCT_RANGE = (0, 100)
_DUE_DAYS_RANGE = (0, 36_500)
_MIN_TITLE_RANGE = (0, _MIN_TITLE_MAX)
# The range of each default. A block may set the days to 0, but a league cannot have that as its usual term.
_DEFAULTS_RANGES = {
    "loan": _LOAN_RANGE, "return_pct": _PCT_RANGE, "repay_pct": _PCT_RANGE,
    "due_days": (1, _DUE_DAYS_RANGE[1]), "price_pct": _PCT_RANGE, "min_title": _MIN_TITLE_RANGE}


@dataclass(frozen=True)
class CatalogCourse:
    """A course of the catalogue: its id and how many steps count towards its yield."""

    course: str
    steps: int


@dataclass(frozen=True)
class Economy:
    """The ``economy`` block of a league's configuration, already checked by :func:`economy_config`. ``since``
    is the day it began, ``free`` the courses that cost nothing, ``order`` the courses on sale, in order, and
    ``catalog`` the steps of each course."""

    since: "Optional[dt.date]"
    loan: int
    return_pct: int
    repay_pct: int
    due_days: int
    price_pct: int
    min_title: int
    free: "tuple[str, ...]"
    order: "tuple[str, ...]"
    catalog: "tuple[CatalogCourse, ...]"


@dataclass(frozen=True, kw_only=True)
class EconomyDefaults:
    """What each number of the ``economy`` block is worth when the block leaves it out. They are the
    league's to decide, so the caller writes them all: the size of a loan, the sponsor's return and the
    share of a credit that repays, in percent, the days to repay, the price of a course in percent of its
    work, and the lowest title that may lend.

    A number that makes no sense is refused with ``ValueError`` when the object is built: each is an int, a
    loan is at least 1 token, a percentage is from 0 to 100, the days to repay are at least 1, and a title is
    from 0 to 6."""

    loan: int
    return_pct: int
    repay_pct: int
    due_days: int
    price_pct: int
    min_title: int

    def __post_init__(self) -> None:
        for name, (lo, hi) in _DEFAULTS_RANGES.items():
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise ValueError(f"{name} must be an int from {lo} to {hi}")


def _clamp(value: object, limits: "tuple[int, int]", default: int) -> int:
    """``value`` held to its limits, or ``default`` when it is not an int. A bool is not one."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    lo, hi = limits
    return max(lo, min(hi, value))


def _ids(value: object) -> "tuple[str, ...]":
    """The non-empty strings of a list, in order."""
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(v for v in value if isinstance(v, str) and v)


def _since(value: object) -> "Optional[dt.date]":
    """An ISO date, or ``None``."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _catalog(value: object) -> "Optional[tuple[CatalogCourse, ...]]":
    """The courses, or ``None`` when the catalogue is malformed. One that is absent is empty, not malformed."""
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        return None
    out: "list[CatalogCourse]" = []
    for item in value:
        if not isinstance(item, Mapping):
            return None
        course = item.get("course")
        steps = item.get("steps")
        if not isinstance(course, str) or not course:
            return None
        if isinstance(steps, bool) or not isinstance(steps, int) or steps < 0:
            return None
        out.append(CatalogCourse(course=course, steps=steps))
    return tuple(out)


def economy_config(data: object, *, defaults: EconomyDefaults) -> "Optional[Economy]":
    """The ``economy`` block of a league's configuration, or ``None`` when the economy is off.

    ``enabled`` must be the boolean ``True``. A number out of its range is held at the limit, and one that is
    left out or is not an int takes its value of ``defaults``. A malformed ``catalog`` turns the whole block
    off, since the prices are read from it."""
    d = data if isinstance(data, Mapping) else {}
    raw = d.get("economy")
    block = raw if isinstance(raw, Mapping) else {}
    if block.get("enabled") is not True:
        return None
    catalog = _catalog(block.get("catalog"))
    if catalog is None:
        return None
    return Economy(
        since=_since(block.get("since")),
        loan=_clamp(block.get("loan"), _LOAN_RANGE, defaults.loan),
        return_pct=_clamp(block.get("return_pct"), _PCT_RANGE, defaults.return_pct),
        repay_pct=_clamp(block.get("repay_pct"), _PCT_RANGE, defaults.repay_pct),
        due_days=_clamp(block.get("due_days"), _DUE_DAYS_RANGE, defaults.due_days),
        price_pct=_clamp(block.get("price_pct"), _PCT_RANGE, defaults.price_pct),
        min_title=_clamp(block.get("min_title"), _MIN_TITLE_RANGE, defaults.min_title),
        free=_ids(block.get("free")),
        order=_ids(block.get("order")),
        catalog=catalog,
    )


#: :func:`economy_change` refuses a number that is not an int before it would take one of these.
_NO_DEFAULTS = EconomyDefaults(loan=1, return_pct=0, repay_pct=0, due_days=1, price_pct=0, min_title=0)


def economy_change(change: Mapping) -> "dict[str, Any]":
    """``change`` as it may be written over the stored block, and as :func:`economy_config` will read it back.

    A number out of its range is held at the limit, and ``enabled`` becomes a real bool. ``ValueError`` with
    ``catalog`` for a malformed catalogue, or ``bad_value`` for any other value that would be dropped or
    replaced on the read."""
    from pydantic import TypeAdapter
    read = economy_config({"economy": {**change, "enabled": True}}, defaults=_NO_DEFAULTS)
    if read is None:
        raise ValueError("catalog")
    out = dict(change)
    for key, value in change.items():
        if key == "enabled":
            try:
                out[key] = TypeAdapter(bool).validate_python(value)
            except ValueError:
                raise ValueError("bad_value") from None
        elif key == "since":
            if read.since is None:
                raise ValueError("bad_value")
        elif key in ("free", "order"):
            if not isinstance(value, (list, tuple)) or len(getattr(read, key)) != len(value):
                raise ValueError("bad_value")
        elif key != "catalog":
            if type(value) is not int:
                raise ValueError("bad_value")
            out[key] = getattr(read, key)
    return out


class Standing(NamedTuple):
    """Where a member is: the whole balance, what is still owed, the part that is free to spend, whether a
    loan is overdue, and how many newcomers the free part could carry."""

    balance: int
    owed: int
    free: int
    in_debt: bool
    capacity: int


def standing(*, balance: int, owed: int, due_on: "Optional[dt.date]", today: dt.date,
             loan: int) -> Standing:
    """Build a :class:`Standing` from the member's two balances and the due date of the loan, if there is one."""
    free = free_balance(balance, owed)
    in_debt = owed > 0 and due_on is not None and today > due_on
    return Standing(
        balance=int(balance),
        owed=int(owed),
        free=free,
        in_debt=in_debt,
        capacity=capacity(free, loan),
    )


# The words of an event. The last two actions are for the caller's own work on the book: a periodic run
# and the removal of a league.
ACTION_POST_CREDITS = "sincronizar"
ACTION_ROOT = "mestre"
ACTION_LEND = "emprestar"
ACTION_BUY = "comprar"
ACTION_CHARGE = "cobrar"
ACTION_STATEMENT = "extrato"
ACTION_TICK = "tique"
ACTION_PURGE = "purga"
ACTIONS = frozenset({
    ACTION_POST_CREDITS, ACTION_ROOT, ACTION_LEND, ACTION_BUY,
    ACTION_CHARGE, ACTION_STATEMENT, ACTION_TICK, ACTION_PURGE,
})
# ``RESULT_REFUSED`` means the ledger refused the posting. Nothing is raised, and the operation may be run
# again.
RESULT_OK = "ok"
RESULT_REFUSED = "falha_livro"
RESULTS = frozenset({RESULT_OK, RESULT_REFUSED})


#: Hears of each write, as ``(action, result, n)``: a word of :data:`ACTIONS`, one of :data:`RESULTS` and
#: how many things moved. It never gets a member, a code or an amount. It must not raise.
EventHook = Callable[[str, str, int], None]


def _emit(on_event: "Optional[EventHook]", action: str, result: str, n: int) -> None:
    """Tell the hook, when there is one. A word outside the two closed lists is not passed on."""
    if on_event is None or action not in ACTIONS or result not in RESULTS:
        return
    on_event(action, result, int(n))


#: The memo of a posting that repays a debt.
_REPAYMENT_MEMO = "quitacao"


class Credit(NamedTuple):
    """Something a member earned: the ``key`` of its event, its worth in ``coins`` and the ISO time it was
    issued at.

    The key names ONE event in the whole book, not one per member. Two members whose credits have the same
    key are the same event: the second gets nothing, and is still counted as booked. Put the member in the
    key, as in ``"7:work-1"``, unless the event already belongs to one member only."""

    key: str
    coins: int
    issued_at: str


class Contract(NamedTuple):
    """The terms an open loan repays under: the sponsor, the due date and the share of each credit that repays
    before it. What is still owed is not here, because the book knows."""

    sponsor: int
    due_on: dt.date
    repay_pct: int


def _day_of(issued_at: str) -> dt.date:
    """The day of an ISO time, or today when it cannot be read, so that a credit is not lost to a bad stamp."""
    try:
        return dt.date.fromisoformat((issued_at or "")[:10])
    except ValueError:
        return dt.date.today()


async def _credit_legs(book: Any, hero: int, credit: Credit,
                       contract: "Optional[Contract]") -> "tuple[list[Leg], list[str], bool]":
    """The legs of one credit, the accounts with a floor, and whether it repays. The debt is read from the
    book now, so a second try after another repayment works on the lower debt."""
    m = max(0, int(credit.coins))
    legs = [Leg(MINT_ACCOUNT, -m), Leg(hero_account(hero), m)]
    floored = [hero_account(hero), debt_account(hero)]
    repays = False
    if contract is not None:
        owed = await book.balance(debt_account(hero))
        overdue = _day_of(credit.issued_at) > contract.due_on
        r = repayment(m, owed, overdue=overdue, repay_pct=contract.repay_pct)
        if r > 0:
            legs += [Leg(hero_account(hero), -r), Leg(hero_account(contract.sponsor), r),
                     Leg(debt_account(hero), -r), Leg(DEBTS_ACCOUNT, r)]
            floored.append(hero_account(contract.sponsor))
            repays = True
    return legs, floored, repays


async def _post_credit(book: Any, *, hero: int, credit: Credit,
                       contract: "Optional[Contract]",
                       on_event: "Optional[EventHook]") -> bool:
    """Book one credit, and say whether it is in the book. A refusal is either the same credit booked by
    somebody else, which is a success, or a balance that moved, which is worth one more try."""
    key = credit_key(credit.key)
    for last in (False, True):
        legs, floored, repays = await _credit_legs(book, hero, credit, contract)
        memo = _REPAYMENT_MEMO if repays else ""
        try:
            await book.post(key, legs, memo, _day_of(credit.issued_at).isoformat(),
                            floored=floored)
            return True
        except LedgerError:
            if await book.posting(key) is not None:
                return True
            if last:
                _emit(on_event, ACTION_POST_CREDITS, RESULT_REFUSED, 1)
                return False
    return False


async def post_credits(book: Any, *, hero: int, credits: "Iterable[Credit]",
                       contract: "Optional[Contract]" = None,
                       on_event: "Optional[EventHook]" = None) -> int:
    """Book a member's credits, oldest first, each repaying the open loan if ``contract`` is given.

    Returns how many of them are in the book, whether they went in now or before. It does not raise for a
    refusal of the ledger: that credit is left for the next run."""
    posted = 0
    for credit in sorted(credits, key=lambda c: c.issued_at):
        if await _post_credit(book, hero=hero, credit=credit, contract=contract,
                              on_event=on_event):
            posted += 1
    _emit(on_event, ACTION_POST_CREDITS, RESULT_OK, posted)
    return posted


async def raise_root_ceiling(book: Any, *, root_account: "Optional[str]",
                             catalog: "Iterable[CatalogCourse]",
                             on_event: "Optional[EventHook]" = None) -> int:
    """Credit the root member with what the catalogue can yield: one posting per course that grew.

    The ceiling of a course never goes down. One that lost steps, or left the catalogue, changes nothing,
    because its tokens may be lent already. Without a root account nothing is posted. Returns how many
    courses grew."""
    if root_account is None:
        return 0
    question = course_question_yield()
    grown = 0
    for entry in catalog:
        ceiling = course_work_yield(entry.steps) + question
        minted = -(await book.balance(catalog_account(entry.course)))
        delta = ceiling - minted
        if delta <= 0:
            continue
        key = root_key(entry.course, ceiling)
        try:
            await book.post(key, [Leg(catalog_account(entry.course), -delta),
                                  Leg(root_account, delta)])
            grown += 1
        except LedgerError:
            if await book.posting(key) is None:
                _emit(on_event, ACTION_ROOT, RESULT_REFUSED, 1)
    _emit(on_event, ACTION_ROOT, RESULT_OK, grown)
    return grown


async def _free_of(book: Any, hero: int) -> "tuple[int, int, int]":
    """The balance, the debt and the free part of one member, read from the book now."""
    balance = await book.balance(hero_account(hero))
    owed = await book.balance(debt_account(hero))
    return balance, owed, free_balance(balance, owed)


class SaveContract(Protocol):
    """Where the caller keeps the terms of a loan. It is awaited after the loan is in the book, and it may be
    called again for the same protégé when two callers race, so it must keep the first terms."""

    async def __call__(self, *, protege: int, sponsor: int, terms: LoanTerms,
                       opened_on: str) -> Any: ...


class LoanResult(NamedTuple):
    """What :func:`lend` did: the verdict, whether a loan is in the book, and the terms when it was opened by
    this call."""

    verdict: LoanVerdict
    lent: bool
    terms: "Optional[LoanTerms]"


async def lend(book: Any, save_contract: "SaveContract", *, sponsor: int, protege: int,
               economy: Economy, title: int, has_open_loan: bool, in_debt: bool,
               today: dt.date, on_event: "Optional[EventHook]" = None) -> LoanResult:
    """Lend to a protégé what the configuration says, if the sponsor may.

    A protégé has one loan, ever: when it is already in the book the answer is ``lent`` with no terms and
    the sponsor is not weighed again. The posting goes first and :class:`SaveContract` second. If saving
    fails the loan stands, and the caller can find it by its :func:`loan_key`.

    Two sponsors may both find the protégé without a loan. The posting is read back before the terms are
    kept, and the sponsor who is not in it paid nothing: their answer is that of a loan already in the
    book, and nothing is saved for them. ``docs/LEAGUE.md`` says what a store must guarantee for that."""
    key = loan_key(protege)
    if await book.posting(key) is not None:
        _emit(on_event, ACTION_LEND, RESULT_OK, 0)
        return LoanResult(LoanVerdict.OK, True, None)
    _balance, _owed, free = await _free_of(book, sponsor)
    verdict = loan_verdict(enabled=True, has_open_loan=has_open_loan, in_debt=in_debt,
                           title=title, free=free, loan=economy.loan, min_title=economy.min_title)
    if verdict is not LoanVerdict.OK:
        _emit(on_event, ACTION_LEND, RESULT_OK, 0)
        return LoanResult(verdict, False, None)
    terms = loan_open(today, loan=economy.loan, return_pct=economy.return_pct,
                      repay_pct=economy.repay_pct, due_days=economy.due_days)
    legs = [Leg(hero_account(sponsor), -terms.principal),
            Leg(hero_account(protege), terms.principal),
            Leg(debt_account(protege), terms.owed), Leg(DEBTS_ACCOUNT, -terms.owed)]
    try:
        await book.post(key, legs, "", today.isoformat(), floored=[hero_account(sponsor)])
    except LedgerError:
        pass                        # refused, or somebody else's loan is there: the book says which
    # Read back even without a refusal: a store may keep the first posting of a key and say nothing.
    written = await book.posting(key)
    if written is None:
        _emit(on_event, ACTION_LEND, RESULT_REFUSED, 1)
        return LoanResult(verdict, False, None)
    if not any(leg.account == hero_account(sponsor) and leg.amount < 0 for leg in written.legs):
        _emit(on_event, ACTION_LEND, RESULT_OK, 0)
        return LoanResult(LoanVerdict.OK, True, None)
    await save_contract(protege=protege, sponsor=sponsor, terms=terms, opened_on=today.isoformat())
    _emit(on_event, ACTION_LEND, RESULT_OK, 1)
    return LoanResult(verdict, True, terms)


def course_price(economy: Economy, course: str) -> "Optional[int]":
    """The price of a course, or ``None`` when it is not on sale or its steps are not in the catalogue."""
    if course not in economy.order:
        return None
    for c in economy.catalog:
        if c.course == course:
            return price(course_work_yield(c.steps), pct=economy.price_pct)
    return None


class PendingPurchase(NamedTuple):
    """A paid course a member has not bought: its price, and what the member is free to spend."""

    price: int
    free: int


async def pending_purchase(book: Any, *, hero: int, course: str,
                           economy: Economy) -> "Optional[PendingPurchase]":
    """The purchase a member still has to make for a course, or ``None`` when it is free, not on sale or
    bought."""
    if course in economy.free:
        return None
    cost = course_price(economy, course)
    if cost is None:
        return None
    if await book.posting(purchase_key(hero, course)) is not None:
        return None
    _balance, _owed, free = await _free_of(book, hero)
    return PendingPurchase(price=cost, free=free)


class PurchaseResult(NamedTuple):
    """What :func:`buy` did: the verdict, whether the course is bought, and its price when it has one."""

    verdict: PurchaseVerdict
    bought: bool
    price: "Optional[int]"


async def buy(book: Any, *, hero: int, course: str, economy: Economy,
              root_account: "Optional[str]", in_debt: bool,
              on_event: "Optional[EventHook]" = None) -> PurchaseResult:
    """Buy a course, paying the root member. A repeat finds the course bought and moves nothing. Without a root
    account there is nobody to pay, and nothing is bought."""
    is_free = course in economy.free
    cost = course_price(economy, course)
    already_bought = await book.posting(purchase_key(hero, course)) is not None
    _balance, _owed, free = await _free_of(book, hero)
    verdict = purchase_verdict(is_free=is_free, course_price=cost, already_bought=already_bought,
                               in_debt=in_debt, free=free)
    if verdict is not PurchaseVerdict.OK:
        _emit(on_event, ACTION_BUY, RESULT_OK, 0)
        return PurchaseResult(verdict, already_bought, cost)
    if root_account is None or cost is None:
        _emit(on_event, ACTION_BUY, RESULT_OK, 0)
        return PurchaseResult(verdict, False, cost)
    key = purchase_key(hero, course)
    legs = [Leg(hero_account(hero), -cost), Leg(root_account, cost)]
    try:
        await book.post(key, legs, "", floored=[hero_account(hero)])
    except LedgerError:
        if await book.posting(key) is None:
            _emit(on_event, ACTION_BUY, RESULT_REFUSED, 1)
            return PurchaseResult(verdict, False, cost)
    _emit(on_event, ACTION_BUY, RESULT_OK, 1)
    return PurchaseResult(verdict, True, cost)


class ChargeResult(NamedTuple):
    """What :func:`charge` did: what it took, and what is still owed."""

    charged: int
    owed: int


async def charge(book: Any, *, protege: int, sponsor: int, loan_owed: int,
                 on_event: "Optional[EventHook]" = None) -> ChargeResult:
    """Charge an overdue loan: move what the debtor has, up to what is owed, to the sponsor. ``loan_owed`` is
    what the loan owed when it was opened."""
    balance = await book.balance(hero_account(protege))
    owed = await book.balance(debt_account(protege))
    c = min(balance, owed)
    if c <= 0:
        _emit(on_event, ACTION_CHARGE, RESULT_OK, 0)
        return ChargeResult(0, owed)
    paid_before = max(0, int(loan_owed) - owed)
    key = charge_key(protege, paid_before)
    legs = [Leg(hero_account(protege), -c), Leg(hero_account(sponsor), c),
            Leg(debt_account(protege), -c), Leg(DEBTS_ACCOUNT, c)]
    try:
        await book.post(key, legs, _REPAYMENT_MEMO,
                        floored=[hero_account(protege), debt_account(protege)])
    except LedgerError:
        if await book.posting(key) is None:
            _emit(on_event, ACTION_CHARGE, RESULT_REFUSED, 1)
            return ChargeResult(0, owed)
    _emit(on_event, ACTION_CHARGE, RESULT_OK, 1)
    return ChargeResult(c, await book.balance(debt_account(protege)))


def _clamp_field(value: object, bits: int) -> int:
    """``value`` held to an unsigned field of ``bits`` bits; 0 when it is not an int."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, min((1 << bits) - 1, value))


def _field_day(value: Any, *, nullable: bool) -> "Optional[dt.date]":
    """A date held to the day field of a statement. Day 0 of a nullable field is ``None``."""
    if value is None:
        return None
    try:
        days = (value - EPOCH).days if isinstance(value, dt.date) else int(value)
    except (TypeError, ValueError):
        return None if nullable else EPOCH
    days = max(0, min((1 << 15) - 1, days))
    if nullable and days == 0:
        return None
    return EPOCH + dt.timedelta(days=days)


def statement_code(*, hero: int, day: dt.date, balance: int, free: int, open_amount: int,
                   due: "Optional[dt.date]", state: StatementState, next_course: "Optional[int]",
                   price: int, debtors: int, incoming: int, capacity: int,
                   on_event: "Optional[EventHook]" = None) -> str:
    """The ``EXTRATO-`` code of a member's standing, for the companion app. A value that does not fit its field
    is held at the limit, and a state that is not one becomes ``NO_LOAN``."""
    hero = _clamp_field(hero, 30) or 1
    raw_course = None if next_course is None else _clamp_field(next_course, 20)
    packed_course = None if not raw_course else raw_course
    code = make_statement_code(
        hero=hero, day=_field_day(day, nullable=False) or EPOCH,
        balance=_clamp_field(balance, 20), free=_clamp_field(free, 20),
        open_amount=_clamp_field(open_amount, 20), due=_field_day(due, nullable=True),
        state=state if isinstance(state, StatementState) else StatementState.NO_LOAN,
        next_course=packed_course, price=_clamp_field(price, 20),
        debtors=_clamp_field(debtors, 8), incoming=_clamp_field(incoming, 20),
        capacity=_clamp_field(capacity, 8))
    _emit(on_event, ACTION_STATEMENT, RESULT_OK, 1)
    return code
