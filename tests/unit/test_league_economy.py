"""The token economy's pure rules: yields, price, loan terms, repayment, balances and verdicts.

A cross-implementation vector pins the yield table to the companion app's own numbers: the per
level rate (coins per hour, expected minutes, hint discount) is the app's, and the full-worth
value of each item, run through the SAME coin formula this library already carries, must match
the economy's defaults — so the two implementations start from one set of numbers. Only numbers
travel here; this repository is public and carries no name, e-mail or discipline id.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.coins import coin_value
from cogno_praxis.league.economy import (
    DEFAULT_LOAN,
    DEFAULT_YIELD,
    LoanVerdict,
    PurchaseVerdict,
    YieldTable,
    amount_owed,
    capacity,
    course_question_yield,
    course_work_yield,
    free_balance,
    loan_open,
    loan_verdict,
    master_balance,
    price,
    purchase_verdict,
    repayment,
)


# --------------------------------------------------------------------- cross-impl vector
# The companion app's per-level rate, read (numbers only) from its tests/cogno_teste.py TABELA:
# coins per hour, the expected minutes (0 = untimed), the per-paid-hint discount percent.
APP_RATE = {
    "beginner": (20, 0, 0),
    "junior": (40, 60, 10),
    "mid": (70, 120, 20),
    "senior": (120, 180, 30),
}


def test_work_values_match_the_app_coin_formula():
    # A beginner step is the beginner rate, untimed; a call is its level's rate at the expected
    # time. The economy's defaults must equal what the shared coin formula yields.
    rate, mins, disc = APP_RATE["beginner"]
    assert DEFAULT_YIELD.step_value == coin_value(rate, mins, disc, 0, 0, 0) == 20
    for level in ("junior", "mid", "senior"):
        rate, mins, disc = APP_RATE[level]
        assert DEFAULT_YIELD.call_value[level] == coin_value(rate, mins, disc, 0, 0, 0)
    assert dict(DEFAULT_YIELD.call_value) == {"junior": 40, "mid": 140, "senior": 360}


def test_question_values_are_half_an_hour_of_the_level():
    # A correct question is worth half an hour of the level's rate.
    for level, (rate, _mins, _disc) in APP_RATE.items():
        assert DEFAULT_YIELD.question_value[level] == rate // 2
    assert dict(DEFAULT_YIELD.question_value) == {
        "beginner": 10, "junior": 20, "mid": 35, "senior": 60}


# --------------------------------------------------------------------- yields and the ceiling
def test_course_work_yield_is_steps_plus_the_nine_calls():
    # Nine calls (three each of junior/mid/senior) sum to 1 620; five beginner steps make 1 720.
    assert course_work_yield(0) == 3 * 40 + 3 * 140 + 3 * 360 == 1620
    assert course_work_yield(5) == 1720
    assert course_work_yield(-3) == 1620  # a negative step count reads as zero


def test_course_question_yield_is_one_per_level():
    assert course_question_yield() == 10 + 20 + 35 + 60 == 125


def test_master_balance_of_the_design_catalogue_is_16905():
    # Nine courses, sixty beginner steps in total; every course carries the fixed calls and
    # questions. 60*20 + 9*1620 + 9*125 = 16 905.
    steps = [12, 5, 8, 6, 7, 4, 6, 7, 5]
    assert sum(steps) == 60
    assert master_balance(steps) == 16905


def test_master_balance_respects_a_custom_table():
    table = YieldTable(step_value=10)
    assert master_balance([5], table=table) == course_work_yield(5, table=table) + 125


# --------------------------------------------------------------------- price
@pytest.mark.parametrize("work,expected", [
    (1720, 1032),   # the design's example
    (1860, 1116),
    (0, 0),
    (1, 0),         # 60% of 1 floors to 0
    (99, 59),       # floors down
    (100, 60),
])
def test_price_is_sixty_percent_floored(work, expected):
    assert price(work) == expected


def test_price_takes_a_custom_percent():
    assert price(1000, pct=50) == 500


# --------------------------------------------------------------------- loan terms
def test_amount_owed_is_principal_plus_return():
    assert amount_owed(1000) == 1200
    assert amount_owed(1000, return_pct=0) == 1000
    assert amount_owed(500, return_pct=20) == 600


def test_loan_open_freezes_the_terms():
    terms = loan_open(dt.date(2027, 1, 1))
    assert terms.principal == 1000
    assert terms.owed == 1200
    assert terms.due_on == dt.date(2027, 1, 1) + dt.timedelta(days=60)
    assert terms.return_pct == 20 and terms.repay_pct == 70


# --------------------------------------------------------------------- repayment
def test_repayment_before_due_is_seventy_percent_rounded_up():
    assert repayment(640, 1200, overdue=False) == 448          # 70% exact
    assert repayment(100, 1200, overdue=False) == 70
    assert repayment(1, 1200, overdue=False) == 1              # ceil keeps the last token moving
    assert repayment(3, 1200, overdue=False) == 3              # ceil(2.1) == 3


def test_repayment_after_due_is_the_whole_credit():
    assert repayment(300, 200, overdue=True) == 200            # capped at what is owed
    assert repayment(300, 1000, overdue=True) == 300


def test_repayment_never_exceeds_what_is_owed():
    assert repayment(1000, 50, overdue=False) == 50
    assert repayment(1000, 0, overdue=False) == 0
    assert repayment(-5, 100, overdue=True) == 0


# --------------------------------------------------------------------- balances
@pytest.mark.parametrize("balance,outstanding,expected", [
    (1192, 752, 440),   # the X7 case: collected 752, 440 free
    (1000, 1200, 0),    # owes more than held: free is zero, never negative
    (500, 0, 500),
    (300, -10, 300),    # a negative outstanding is read as zero
])
def test_free_balance(balance, outstanding, expected):
    assert free_balance(balance, outstanding) == expected


@pytest.mark.parametrize("free,expected", [
    (16905, 16), (15905, 15), (1000, 1), (999, 0), (0, 0), (-5, 0),
])
def test_capacity(free, expected):
    assert capacity(free) == expected


def test_capacity_refuses_a_non_positive_loan():
    with pytest.raises(ValueError):
        capacity(1000, loan=0)


# --------------------------------------------------------------------- loan verdict
def _loan(**over):
    base = dict(enabled=True, has_open_loan=False, in_debt=False, title=1,
                free=DEFAULT_LOAN, loan=DEFAULT_LOAN)
    base.update(over)
    return loan_verdict(**base)


def test_loan_verdict_order():
    assert _loan(enabled=False) is LoanVerdict.OFF
    assert _loan(enabled=False, has_open_loan=True) is LoanVerdict.OFF  # OFF wins first
    assert _loan(has_open_loan=True) is LoanVerdict.HAS_LOAN
    assert _loan(has_open_loan=True, in_debt=True) is LoanVerdict.HAS_LOAN  # HAS_LOAN before debt
    assert _loan(in_debt=True) is LoanVerdict.IN_DEBT
    assert _loan(in_debt=True, title=0) is LoanVerdict.IN_DEBT  # debt before right
    assert _loan(title=0) is LoanVerdict.NO_RIGHT
    assert _loan(title=0, free=0) is LoanVerdict.NO_RIGHT       # right before room
    assert _loan(free=DEFAULT_LOAN - 1) is LoanVerdict.NO_ROOM
    assert _loan() is LoanVerdict.OK


def test_loan_verdict_title_type():
    assert _loan(title=True) is LoanVerdict.NO_RIGHT   # a bool is never a title
    assert _loan(title=6) is LoanVerdict.OK
    assert _loan(title=2, min_title=3) is LoanVerdict.NO_RIGHT


def test_loan_verdict_room_is_the_full_loan():
    assert _loan(free=DEFAULT_LOAN) is LoanVerdict.OK
    assert _loan(free=DEFAULT_LOAN - 1) is LoanVerdict.NO_ROOM


# --------------------------------------------------------------------- purchase verdict
def _buy(**over):
    base = dict(is_free=False, course_price=1032, already_bought=False, in_debt=False,
                free=2000)
    base.update(over)
    return purchase_verdict(**base)


def test_purchase_verdict_order():
    assert _buy(is_free=True) is PurchaseVerdict.FREE
    assert _buy(is_free=True, course_price=None) is PurchaseVerdict.FREE  # free wins first
    assert _buy(course_price=None) is PurchaseVerdict.REFUSED_COURSE
    assert _buy(already_bought=True) is PurchaseVerdict.BOUGHT
    assert _buy(already_bought=True, in_debt=True) is PurchaseVerdict.BOUGHT  # owned wins over debt
    assert _buy(in_debt=True) is PurchaseVerdict.IN_DEBT
    assert _buy(in_debt=True, free=0) is PurchaseVerdict.IN_DEBT  # debt before short
    assert _buy(free=1031) is PurchaseVerdict.SHORT
    assert _buy(free=1032) is PurchaseVerdict.OK
    assert _buy() is PurchaseVerdict.OK
