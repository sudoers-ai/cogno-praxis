"""League coins — the app's integer formula, the matched emitted code, and the work-credit
decision.

The coin amounts are recomputed with :func:`coin_value` inside the assertions rather than
written as magic numbers, so the test states the rule, not a snapshot of it. A level only earns
when the token NAMES an emitted opening code whose number, discipline and owner match.
"""

from __future__ import annotations

import datetime as dt

from cogno_praxis.league.coins import HINTS_CAP, coin_credit, coin_value, new_credit
from cogno_praxis.league.keys import EPOCH, make_opening_code, read_delivery, read_opening_code
from tests.unit._league_wire import encode_delivery

STEP_IDS = ("1", "2", "3", "4", "5")
_LETTER = {"beginner": "i", "junior": "j", "mid": "p", "senior": "s"}


def rule(level, *, opened, due, hours, minutes=0, hint_pct=0, number=1, email="ana@example",
         discipline_id="track_one"):
    return read_opening_code(make_opening_code(
        email=email, discipline_id=discipline_id, level=level, opened_on=opened, due_on=due,
        hours=hours, minutes=minutes, hint_pct=hint_pct, number=number))


def a_key(steps=None, calls=None, base_day=0, openings=None):
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=base_day, steps=steps or {}, calls=calls or {},
                            openings=openings or {})
    return read_delivery(token, discipline_id="track_one", step_ids=STEP_IDS)


# --------------------------------------------------------------------- the formula
def test_sixty_and_sixty_one_minutes_at_the_boundary():
    on_time = coin_value(hours=10, minutes=60, hint_pct=0, hints=0, seconds=60 * 60, days_late=0)
    over = coin_value(hours=10, minutes=60, hint_pct=0, hints=0, seconds=61 * 60, days_late=0)
    assert over < on_time  # 3600s is on time (100%); 3660s drops to 80%


def test_the_second_and_third_hint_cost_more():
    first_free = coin_value(hours=10, minutes=60, hint_pct=10, hints=1, seconds=0, days_late=0)
    second = coin_value(hours=10, minutes=60, hint_pct=10, hints=2, seconds=0, days_late=0)
    third = coin_value(hours=10, minutes=60, hint_pct=10, hints=3, seconds=0, days_late=0)
    assert first_free > second > third  # the first hint is free; each further one discounts
    assert HINTS_CAP == 3


def test_lateness_steps_down_at_zero_one_seven_and_eight_days():
    c = {dd: coin_value(hours=10, minutes=0, hint_pct=0, hints=0, seconds=0, days_late=dd)
         for dd in (0, 1, 7, 8)}
    assert c[0] > c[1] == c[7] > c[8]  # on time; within a week; past a week


# --------------------------------------------------------------------- the matched code
OPENED, DUE, ARR = dt.date(2026, 2, 1), dt.date(2026, 3, 1), dt.date(2026, 2, 20)


def test_only_a_named_and_matching_code_counts():
    key = a_key(calls={"j1": (2, 0, 0, 30), "p1": (2, 0, 0, 30)}, openings={"j": 10})
    junior = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=10)
    result = coin_credit(key, [junior], arrived_on=ARR)
    assert set(result.per_level) == {"junior"}  # mid is neither named nor emitted
    assert all(e.level == "junior" for e in result.entries)


def test_two_codes_for_one_level_either_order_pick_the_named_number():
    key = a_key(calls={"j1": (2, 0, 0, 30)}, openings={"j": 10})
    j10 = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=10)
    j99 = rule("junior", opened=OPENED, due=DUE, hours=99, minutes=30, number=99)
    r1 = coin_credit(key, [j10, j99], arrived_on=ARR)
    r2 = coin_credit(key, [j99, j10], arrived_on=ARR)
    assert r1.per_level == r2.per_level  # order does not matter; number 10 is the one named
    expected = coin_value(10, 30, 0, 0, 30 * 60, (OPENED - DUE).days)  # hours 10, not 99
    assert r1.entries[0].coins == expected


def test_a_code_of_another_discipline_does_not_count():
    key = a_key(calls={"j1": (2, 0, 0, 30)}, openings={"j": 10})
    other = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=10,
                 discipline_id="another_track")
    assert coin_credit(key, [other], arrived_on=ARR).per_level == {}


def test_a_code_of_another_student_does_not_count_but_a_class_code_does():
    key = a_key(calls={"j1": (2, 0, 0, 30)}, openings={"j": 10})
    someone_else = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=10,
                        email="bruno@example")
    assert coin_credit(key, [someone_else], arrived_on=ARR).per_level == {}
    class_code = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=10,
                      email=None)
    assert set(coin_credit(key, [class_code], arrived_on=ARR).per_level) == {"junior"}


def test_a_number_that_was_not_emitted_does_not_count():
    key = a_key(calls={"j1": (2, 0, 0, 30)}, openings={"j": 10})
    wrong_number = rule("junior", opened=OPENED, due=DUE, hours=10, minutes=30, number=20)
    assert coin_credit(key, [wrong_number], arrived_on=ARR).per_level == {}


# --------------------------------------------------------------------- per-item credit
def test_a_future_clock_is_clamped_to_the_arrival():
    base = (dt.date(2026, 2, 1) - EPOCH).days
    key = a_key(calls={"j1": (2, 400, 1, 45)}, base_day=base, openings={"j": 7})
    arrived, due = dt.date(2026, 3, 1), dt.date(2026, 2, 15)
    junior = rule("junior", opened=dt.date(2026, 2, 1), due=due, hours=10, minutes=30,
                  hint_pct=10, number=7)
    result = coin_credit(key, [junior], arrived_on=arrived)
    expected = coin_value(hours=10, minutes=30, hint_pct=10, hints=1, seconds=45 * 60,
                          days_late=(arrived - due).days)
    assert result.entries[0].coins == expected


def test_a_step_uses_the_beginner_rate_with_no_minutes_or_hints():
    base = (dt.date(2026, 2, 1) - EPOCH).days
    key = a_key(steps={"1": 5}, base_day=base, openings={"i": 3})  # step done 2026-02-06
    beginner = rule("beginner", opened=dt.date(2026, 2, 1), due=dt.date(2026, 3, 1), hours=20,
                    number=3)
    result = coin_credit(key, [beginner], arrived_on=dt.date(2026, 2, 20))
    expected = coin_value(hours=20, minutes=0, hint_pct=0, hints=0, seconds=0,
                          days_late=(dt.date(2026, 2, 6) - dt.date(2026, 3, 1)).days)
    assert result.per_level["beginner"] == expected and result.total == expected


def test_each_level_is_floored_at_its_own_opening():
    base = (dt.date(2026, 2, 1) - EPOCH).days  # both items dated 2026-02-01
    key = a_key(steps={"1": 0}, calls={"j1": (2, 0, 0, 30)}, base_day=base,
                openings={"i": 1, "j": 2})
    beginner = rule("beginner", opened=dt.date(2026, 2, 1), due=dt.date(2026, 2, 10), hours=20,
                    number=1)
    junior = rule("junior", opened=dt.date(2026, 2, 20), due=dt.date(2026, 2, 28), hours=10,
                  minutes=30, number=2)
    result = coin_credit(key, [beginner, junior], arrived_on=dt.date(2026, 3, 1))
    assert set(result.per_level) == {"beginner", "junior"}
    step = next(e for e in result.entries if e.kind == "step")
    call = next(e for e in result.entries if e.kind == "call")
    assert step.coins == coin_value(20, 0, 0, 0, 0, (dt.date(2026, 2, 1) - dt.date(2026, 2, 10)).days)
    # the call resolved BEFORE junior's opening -> pinned to 2026-02-20
    assert call.coins == coin_value(10, 30, 0, 0, 30 * 60,
                                    (dt.date(2026, 2, 20) - dt.date(2026, 2, 28)).days)


def test_work_done_before_the_level_opened_counts_on_time():
    base = (dt.date(2026, 1, 15) - EPOCH).days  # step done before the level opens
    key = a_key(steps={"1": 0}, base_day=base, openings={"i": 1})
    beginner = rule("beginner", opened=dt.date(2026, 2, 1), due=dt.date(2026, 2, 10), hours=20,
                    number=1)
    result = coin_credit(key, [beginner], arrived_on=dt.date(2026, 3, 1))
    assert result.per_level["beginner"] == coin_value(20, 0, 0, 0, 0, days_late=0)


# --------------------------------------------------------------------- the work-credit decision
def test_first_delivery_credits_the_whole_total():
    decision = new_credit(level_total_now=120, already_credited=0)
    assert decision.total == 120 and decision.new_coins == 120 and decision.emit is True


def test_a_repeated_delivery_adds_nothing():
    decision = new_credit(level_total_now=120, already_credited=120)
    assert decision.total == 120 and decision.new_coins == 0 and decision.emit is False


def test_a_second_part_of_the_level_credits_only_the_difference():
    decision = new_credit(level_total_now=200, already_credited=120)
    assert decision.total == 200 and decision.new_coins == 80 and decision.emit is True


def test_a_total_below_what_was_credited_is_never_negative():
    decision = new_credit(level_total_now=90, already_credited=120)
    assert decision.total == 90 and decision.new_coins == 0 and decision.emit is False
