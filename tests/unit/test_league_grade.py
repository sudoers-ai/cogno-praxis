"""The work grade and the final grade.

A delivery token is built with the tests' wire encoder and read back, then graded against a
rubric and a weight config the caller supplies. The grade comes only from what was done and the
rules passed in; this library stores nothing.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from cogno_praxis.league.grade import (
    GradeConfig,
    GradePart,
    Participation,
    QuestionResult,
    Rubric,
    final_grade,
    grade_work,
    round_grade,
)
from cogno_praxis.league.keys import read_delivery
from tests.unit._league_wire import encode_delivery

STEP_IDS = ("1", "2", "3", "4", "5")
_JUNIOR = ("j1", "j2", "j3")
_MID = ("p1", "p2", "p3")
_SENIOR = ("s1", "s2", "s3")


def key_with(steps_done=(), calls_resolved=()):
    token = encode_delivery(
        email="ana@example", discipline_id="track_one", step_ids=STEP_IDS, n=5, base_day=0,
        steps={s: 0 for s in steps_done},
        calls={c: (2, 0, 0, 10) for c in calls_resolved},
    )
    return read_delivery(token, discipline_id="track_one", step_ids=STEP_IDS)


# Weights 5 / 3 / 1 / 1 = 10; step and junior are required, mid and senior are not.
def rubric(step_ids=frozenset(STEP_IDS)):
    return Rubric(parts=(
        GradePart("step", "step", Decimal(5), frozenset(step_ids), required=True),
        GradePart("junior", "call", Decimal(3), frozenset(_JUNIOR), required=True),
        GradePart("mid", "call", Decimal(1), frozenset(_MID)),
        GradePart("senior", "call", Decimal(1), frozenset(_SENIOR)),
    ))


# --------------------------------------------------------------------- work grade
def test_nothing_done_is_zero():
    assert grade_work(key_with(), rubric()).score == 0


def test_everything_done_is_ten():
    key = key_with(STEP_IDS, _JUNIOR + _MID + _SENIOR)
    assert grade_work(key, rubric()).score == 10


def test_proportional_within_a_part():
    assert grade_work(key_with(("1", "2", "3")), rubric()).score == 3  # 5 * 3/5


def test_an_item_outside_the_rubric_does_not_count():
    # The token marks all five steps done, but the rubric's step part only knows three.
    work = grade_work(key_with(STEP_IDS), rubric(step_ids={"1", "2", "3"}))
    assert next(p for p in work.parts if p.name == "step").done == 3


def test_a_non_required_part_with_no_items_scores_zero_without_dividing():
    empty_mid = Rubric(parts=(
        GradePart("step", "step", Decimal(5), frozenset(STEP_IDS), required=True),
        GradePart("junior", "call", Decimal(3), frozenset(_JUNIOR), required=True),
        GradePart("mid", "call", Decimal(1), frozenset()),
        GradePart("senior", "call", Decimal(1), frozenset(_SENIOR)),
    ))
    work = grade_work(key_with(STEP_IDS, _JUNIOR), empty_mid)
    assert work.score == 8  # the empty mid's weight is lost, not rescaled
    assert next(p for p in work.parts if p.name == "mid").total == 0


# --------------------------------------------------------------------- the grade table
@pytest.mark.parametrize("calls,question,none,half,full", [
    ((), QuestionResult.FIRST_TRY, "6.0", "6.5", "6.9"),            # step only (junior incomplete)
    (_JUNIOR, QuestionResult.FIRST_TRY, "7.8", "8.3", "8.8"),       # up to junior
    (_JUNIOR + _MID, QuestionResult.FIRST_TRY, "8.4", "8.9", "9.4"),
    (_JUNIOR + _MID + _SENIOR, QuestionResult.FIRST_TRY, "9.0", "9.5", "10.0"),
    (_JUNIOR, QuestionResult.SECOND_TRY, "6.3", "6.8", "7.3"),      # junior complete, 2nd try
])
def test_the_grade_table(calls, question, none, half, full):
    work = grade_work(key_with(STEP_IDS, calls), rubric())
    assert final_grade(work, question, Participation.NONE) == Decimal(none)
    assert final_grade(work, question, Participation.HALF) == Decimal(half)
    assert final_grade(work, question, Participation.FULL) == Decimal(full)


def test_a_required_part_incomplete_caps_the_final_grade():
    work = grade_work(key_with(STEP_IDS, _JUNIOR[:2]), rubric())  # 2 of 3 junior -> work 7
    assert work.score == 7
    assert final_grade(work, QuestionResult.FIRST_TRY, Participation.FULL) == Decimal("6.9")


def test_the_work_share_is_sixty_percent_of_the_scale():
    work = grade_work(key_with(STEP_IDS, _JUNIOR + _MID + _SENIOR), rubric())  # work 10
    # no question, no participation: the grade is purely the 60% work band
    assert final_grade(work, QuestionResult.FAILED, Participation.NONE) == Decimal("6.0")


# --------------------------------------------------------------------- the weight config
def test_config_refuses_weights_that_do_not_sum_to_one():
    with pytest.raises(ValueError):
        GradeConfig(work=Decimal("0.7"), question=Decimal("0.3"), participation=Decimal("0.1"))


@pytest.mark.parametrize("kw", [
    {"second_try": Decimal("1.5")},          # a fraction above 1
    {"second_try": Decimal("-0.1")},         # below 0
    {"required_cap": Decimal("11")},         # a cap above the scale
    {"required_cap": Decimal("-1")},         # below 0
    {"work": 0.6, "question": Decimal("0.3"), "participation": Decimal("0.1")},  # a float share
    {"work": Decimal("-0.1"), "question": Decimal("0.6"), "participation": Decimal("0.5")},  # neg
])
def test_config_refuses_out_of_range_or_wrongly_typed_values(kw):
    with pytest.raises(ValueError):
        GradeConfig(**kw)


def test_config_tunes_the_second_try_value():
    work = grade_work(key_with(STEP_IDS, _JUNIOR), rubric())  # work 8, required complete
    cfg = GradeConfig(second_try=Decimal("0.25"))
    # 0.6*8 + 0.3*10*0.25 + 0 = 4.8 + 0.75 = 5.55 -> 5.6
    assert final_grade(work, QuestionResult.SECOND_TRY, Participation.NONE, cfg) == Decimal("5.6")


def test_config_tunes_the_required_cap():
    work = grade_work(key_with(STEP_IDS), rubric())  # junior incomplete -> capped
    cfg = GradeConfig(required_cap=Decimal("5.0"))
    assert final_grade(work, QuestionResult.FIRST_TRY, Participation.FULL, cfg) == Decimal("5.0")


def test_final_grade_refuses_a_score_outside_the_scale():
    class _Fake:
        score = 11
        required_complete = True
    with pytest.raises(ValueError):
        final_grade(_Fake(), QuestionResult.FIRST_TRY, Participation.NONE)


# --------------------------------------------------------------------- exact arithmetic
def test_round_grade_is_half_away_from_zero():
    assert round_grade(Decimal("7.05")) == Decimal("7.1")
    assert round_grade(Decimal("5.64")) == Decimal("5.6")
    assert round_grade(Fraction(17, 4)) == Decimal("4.3")  # 4.25, a tie an exact value keeps
    assert round_grade(Decimal("-0.05")) == Decimal("-0.1")


def test_the_final_grade_rounds_only_once_and_exactly():
    work = grade_work(key_with(STEP_IDS, _JUNIOR + ("p1", "s1")), rubric())
    assert work.score == Fraction(26, 3)  # 5 + 3 + 1/3 + 1/3
    assert final_grade(work, QuestionResult.FIRST_TRY, Participation.NONE) == Decimal("8.2")


# --------------------------------------------------------------------- rubric validation
def test_rubric_refuses_weights_that_do_not_sum_to_the_scale():
    with pytest.raises(ValueError):
        Rubric(parts=(GradePart("step", "step", Decimal(5), frozenset({"1"})),))


def test_rubric_refuses_a_required_part_with_no_items():
    with pytest.raises(ValueError):
        Rubric(parts=(GradePart("step", "step", Decimal(10), frozenset(), required=True),))


def test_gradepart_refuses_a_float_weight():
    with pytest.raises(ValueError):
        GradePart("step", "step", 0.5, frozenset({"1"}))
