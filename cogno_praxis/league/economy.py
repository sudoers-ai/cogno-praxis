"""The league's token economy — pure integer rules, no infra.

A member who finished the work earns knowledge tokens; a sponsor lends a newcomer a starting
balance, and the newcomer pays it back as they advance. This module is only that arithmetic and
those verdicts: it reads plain integers the caller holds — a balance, an amount still owed, a
title — and returns an amount or a verdict from a closed list. It stores nothing, reads no clock
(the caller passes dates in), opens no connection, and logs nothing.

Every number here is a PARAMETER with a default, never a hidden constant: the loan size, the
return, the share repaid as the member advances, the due window, the price fraction and the
minimum title all arrive by keyword and fall back to the league's current values only when the
caller gives none. The yield of a course and the root's ceiling read a :class:`YieldTable` the
same way — the per-item worth of a level is a property of the catalogue, handed in, not baked in.

The vocabulary is this library's own English (``loan``, ``sponsor``, ``title``, ``credit``,
``statement``); the host maps its own names onto it. The statement CODE a member pastes back is
:func:`cogno_praxis.league.keys.make_statement_code`.
"""

from __future__ import annotations

import datetime as dt
import enum
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from cogno_praxis.league.keys import LEVELS

__all__ = [
    "DEFAULT_LOAN",
    "DEFAULT_RETURN_PCT",
    "DEFAULT_REPAY_PCT",
    "DEFAULT_DUE_DAYS",
    "DEFAULT_PRICE_PCT",
    "DEFAULT_MIN_TITLE",
    "YieldTable",
    "DEFAULT_YIELD",
    "LoanTerms",
    "LoanVerdict",
    "PurchaseVerdict",
    "course_work_yield",
    "course_question_yield",
    "master_balance",
    "price",
    "amount_owed",
    "loan_open",
    "repayment",
    "free_balance",
    "capacity",
    "loan_verdict",
    "purchase_verdict",
]

# --------------------------------------------------------------------- parameters
# The league's current values. Every rule takes the same number by keyword; these are only the
# fallback when a caller passes none, so a host that tunes the economy changes one argument, not
# a constant buried in a formula.
DEFAULT_LOAN = 1_000          # K, the starting balance a sponsor lends a newcomer
DEFAULT_RETURN_PCT = 20       # the sponsor's return: the amount OWED is the loan plus this percent
DEFAULT_REPAY_PCT = 70        # the share of each of the debtor's credits that repays, before due
DEFAULT_DUE_DAYS = 60         # days from the loan's opening to its due date
DEFAULT_PRICE_PCT = 60        # a paid course costs this percent of its WORK yield (no questions)
DEFAULT_MIN_TITLE = 1         # the lowest title that may lend (a Hero)


# --------------------------------------------------------------------- the catalogue's yield
@dataclass(frozen=True)
class YieldTable:
    """The per-item worth of the work and the questions at each level — a property of the
    catalogue, received by parameter, never hidden here.

    * ``step_value`` — the tokens one beginner step is worth.
    * ``call_value`` — the tokens one call is worth, per level (``junior``/``mid``/``senior``).
    * ``question_value`` — the tokens one correct question is worth, per level.
    * ``calls_per_level`` — how many calls a full course has at each non-beginner level.
    * ``questions_per_level`` — how many questions a full course counts at each level.

    The defaults are the league's current scale, each number the full-worth value the companion
    app's own coin formula yields for that level (a step 20; a call 40 / 140 / 360; a question,
    half an hour of the level, 10 / 20 / 35 / 60)."""

    step_value: int = 20
    call_value: Mapping[str, int] = field(
        default_factory=lambda: {"junior": 40, "mid": 140, "senior": 360})
    question_value: Mapping[str, int] = field(
        default_factory=lambda: {"beginner": 10, "junior": 20, "mid": 35, "senior": 60})
    calls_per_level: Mapping[str, int] = field(
        default_factory=lambda: {"junior": 3, "mid": 3, "senior": 3})
    questions_per_level: Mapping[str, int] = field(
        default_factory=lambda: {level: 1 for level in LEVELS})


DEFAULT_YIELD = YieldTable()


def course_work_yield(steps: int, *, table: YieldTable = DEFAULT_YIELD) -> int:
    """The WORK tokens a course yields — its beginner steps plus its calls, NOT its questions.

    ``steps`` is how many beginner steps the course has (the only part that varies course to
    course; the calls are fixed by the table). This is the number a paid course's :func:`price`
    is a fraction of. A negative step count is read as zero."""
    total = max(0, int(steps)) * table.step_value
    for level, count in table.calls_per_level.items():
        total += count * table.call_value[level]
    return total


def course_question_yield(*, table: YieldTable = DEFAULT_YIELD) -> int:
    """The tokens a full course's correct questions yield — one part of the root's ceiling, and
    never part of a course's price."""
    return sum(count * table.question_value[level]
               for level, count in table.questions_per_level.items())


def master_balance(step_counts: Iterable[int], *, table: YieldTable = DEFAULT_YIELD) -> int:
    """The most the catalogue can ever yield — the root's ceiling (R3).

    ``step_counts`` is the beginner-step count of each course the catalogue holds; every course
    also carries the fixed calls and questions of ``table``. The root is read at this balance and
    it only grows: the caller recomputes it when the catalogue grows and never lets it shrink.
    With the design's catalogue (nine courses, sixty steps) this is 16 905."""
    question = course_question_yield(table=table)
    return sum(course_work_yield(steps, table=table) + question for steps in step_counts)


# --------------------------------------------------------------------- price and loan
def price(work_yield: int, *, pct: int = DEFAULT_PRICE_PCT) -> int:
    """What a paid course costs: ``pct`` percent of its WORK yield, floored to a whole token (the
    questions never count). A 1 720-token course costs 1 032. The price is paid into the root's
    account. A negative yield is read as zero."""
    return max(0, int(work_yield)) * pct // 100


def amount_owed(loan: int = DEFAULT_LOAN, *, return_pct: int = DEFAULT_RETURN_PCT) -> int:
    """The amount a loan must repay: the principal plus ``return_pct`` percent of it, floored. A
    1 000-token loan at 20 percent owes 1 200."""
    loan = max(0, int(loan))
    return loan + loan * return_pct // 100


@dataclass(frozen=True)
class LoanTerms:
    """The frozen terms of a loan, fixed the day it opens. ``principal`` is K, ``owed`` is what
    repays it (principal plus the return), ``due_on`` is when it falls due, and ``return_pct`` /
    ``repay_pct`` are the rates it was opened under — so a later change to the league's defaults
    never moves an open loan's terms."""

    principal: int
    owed: int
    due_on: dt.date
    return_pct: int
    repay_pct: int


def loan_open(
    opened_on: dt.date,
    *,
    loan: int = DEFAULT_LOAN,
    return_pct: int = DEFAULT_RETURN_PCT,
    repay_pct: int = DEFAULT_REPAY_PCT,
    due_days: int = DEFAULT_DUE_DAYS,
) -> LoanTerms:
    """The terms a loan freezes the day it opens: the owed amount, the due date ``due_days`` after
    ``opened_on``, and the rates in force. The caller records these with the loan and never
    recomputes them — a loan is read on its own terms, not today's."""
    return LoanTerms(
        principal=max(0, int(loan)),
        owed=amount_owed(loan, return_pct=return_pct),
        due_on=opened_on + dt.timedelta(days=int(due_days)),
        return_pct=return_pct,
        repay_pct=repay_pct,
    )


def repayment(credit: int, outstanding: int, *, overdue: bool,
              repay_pct: int = DEFAULT_REPAY_PCT) -> int:
    """How much of one of the debtor's credits repays the loan.

    Before the due date, ``repay_pct`` percent of the credit, rounded UP so the last token is not
    left stuck; on or after the due date, the whole credit (R7/R8c). Either way, never more than
    is still ``outstanding`` — the rest stays with the member. ``overdue`` is decided by the
    CREDIT's own date against the due date, by the caller. Negatives are read as zero."""
    credit = max(0, int(credit))
    outstanding = max(0, int(outstanding))
    if overdue:
        share = credit
    else:
        share = (credit * repay_pct + 99) // 100  # ceil, so a 70% share never under-pays the tail
    return min(outstanding, share)


# --------------------------------------------------------------------- balances
def free_balance(balance: int, outstanding: int) -> int:
    """The part of a balance that is free to spend: the balance minus what is still owed, never
    below zero (R-livre). The owed amount is the member's guarantee, not their money: a loan is
    never spent, only its surplus."""
    return max(0, int(balance) - max(0, int(outstanding)))


def capacity(free: int, loan: int = DEFAULT_LOAN) -> int:
    """How many newcomers a free balance can carry at once: the free balance divided by one loan
    (R5). A loan of zero or less has no meaning and is refused."""
    if int(loan) <= 0:
        raise ValueError("loan must be positive")
    return max(0, int(free)) // int(loan)


# --------------------------------------------------------------------- verdicts
class LoanVerdict(enum.Enum):
    """Why a sponsor may or may not open a loan for a newcomer. Only :data:`OK` lends; the
    ``value`` is a short, stable code safe to log, never a hero or an e-mail."""

    OFF = "off"              # the economy is not enabled
    HAS_LOAN = "has_loan"    # the sponsor still owes their OWN open loan (R10)
    IN_DEBT = "in_debt"      # the sponsor carries a debt and may not operate (R8)
    NO_RIGHT = "no_right"    # the sponsor's title is below the minimum to lend (R10)
    NO_ROOM = "no_room"      # the sponsor's free balance is below one loan (R5/R10)
    OK = "ok"                # the loan may open


def loan_verdict(
    *,
    enabled: bool,
    has_open_loan: bool,
    in_debt: bool,
    title: int,
    free: int,
    loan: int = DEFAULT_LOAN,
    min_title: int = DEFAULT_MIN_TITLE,
) -> LoanVerdict:
    """Whether a sponsor may lend, by R10 — in order: the economy is on; the sponsor has no open
    loan of their own; the sponsor is not in debt; the sponsor's title is at or above
    ``min_title``; the sponsor's free balance is at least one loan. The first that fails names the
    reason. A ``title`` that is not a real ``int`` (``bool`` included) never lends.

    The one-open-loan-per-newcomer ceiling is NOT decided here: it is the caller's idempotent
    loan-event key, which a repeated request lands on without lending twice."""
    if not enabled:
        return LoanVerdict.OFF
    if has_open_loan:
        return LoanVerdict.HAS_LOAN
    if in_debt:
        return LoanVerdict.IN_DEBT
    if isinstance(title, bool) or not isinstance(title, int) or title < min_title:
        return LoanVerdict.NO_RIGHT
    if int(free) < int(loan):
        return LoanVerdict.NO_ROOM
    return LoanVerdict.OK


class PurchaseVerdict(enum.Enum):
    """Why a member may or may not buy a course. Only :data:`OK` buys; the ``value`` is a short,
    stable code safe to log."""

    FREE = "free"                      # the course is free (the first journey): nothing to buy
    REFUSED_COURSE = "refused_course"  # the course has no price — unknown or not for sale
    BOUGHT = "bought"                  # the member already bought it (a repeat): same statement
    IN_DEBT = "in_debt"                # the member carries a debt and may not buy (R8)
    SHORT = "short"                    # the member's free balance is below the price
    OK = "ok"                          # the purchase may go through


def purchase_verdict(
    *,
    is_free: bool,
    course_price: int | None,
    already_bought: bool,
    in_debt: bool,
    free: int,
) -> PurchaseVerdict:
    """Whether a member may buy a course, in order: the course is free; the course has no price;
    the member already owns it; the member is in debt; the member's free balance covers the
    price. The first that holds names the outcome.

    ``course_price`` is the course's price (from :func:`price`), or ``None`` when the course is
    not one that can be bought — an unknown id or a discipline the league does not sell."""
    if is_free:
        return PurchaseVerdict.FREE
    if course_price is None:
        return PurchaseVerdict.REFUSED_COURSE
    if already_bought:
        return PurchaseVerdict.BOUGHT
    if in_debt:
        return PurchaseVerdict.IN_DEBT
    if int(free) < int(course_price):
        return PurchaseVerdict.SHORT
    return PurchaseVerdict.OK
