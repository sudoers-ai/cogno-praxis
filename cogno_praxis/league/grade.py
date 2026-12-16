"""The grade of a delivery — exact arithmetic, no infra.

A delivery is graded in two stages:

* the **work grade** (0–10): each part of the work has a weight, and within a part the score is
  proportional to how much was done. The weights, the full set of valid items per part, and
  whether a part is required are supplied by the caller as a :class:`Rubric` — never hidden
  constants here, because they are a property of the discipline, not of this library. The
  weights sum to the 0–10 scale;
* the **final grade** (0–10): a share of the work grade, plus a share from one multiple-choice
  question (its full worth on a first-try answer, a configurable fraction on a second, nothing
  when both tries miss), plus a share from group participation (none, half, or full). The three
  shares, the second-try fraction, and the cap that applies when a REQUIRED part is incomplete
  are a :class:`GradeConfig` (60% / 30% / 10%, half, and 6.9 by default).

Only what the delivery token records and the rules the caller passes feed the grade. This
library stores nothing and keeps no balance.

Every number is exact (:class:`~fractions.Fraction`) until the one rounding rule
(:func:`round_grade`): one decimal place, half away from zero, applied once per grade. Keeping
the value exact until the end means no intermediate rounding can nudge a tie.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Iterable, Union

from cogno_praxis.league.keys import DeliveryKey

__all__ = [
    "GRADE_SCALE",
    "round_grade",
    "QuestionResult",
    "Participation",
    "GradeConfig",
    "GradePart",
    "Rubric",
    "PartScore",
    "WorkGrade",
    "grade_work",
    "final_grade",
]

GRADE_SCALE = Decimal(10)
_QUANTUM = Decimal("0.1")

Exact = Union[Fraction, Decimal, int]


def round_grade(value: Exact) -> Decimal:
    """The one rounding rule: one decimal place, commercial half-up (a tie rounds away from
    zero). The value stays exact up to here, so no earlier rounding can move a tie."""
    tenths = Fraction(value) * 10
    n = math.floor(abs(tenths) + Fraction(1, 2))
    return (Decimal(n if tenths >= 0 else -n) / 10).quantize(_QUANTUM)


class QuestionResult(enum.Enum):
    """How the post-delivery question went."""

    FIRST_TRY = enum.auto()
    SECOND_TRY = enum.auto()
    FAILED = enum.auto()


class Participation(enum.Enum):
    """Group participation. The value is the fraction of the participation share it earns."""

    NONE = Decimal(0)
    HALF = Decimal("0.5")
    FULL = Decimal(1)


@dataclass(frozen=True)
class GradeConfig:
    """The weights of the final grade and the two tunables, received by parameter.

    ``work``, ``question`` and ``participation`` are shares of the whole and MUST sum to 100%.
    ``second_try`` is the fraction a question earns when answered right on the second attempt.
    ``required_cap`` is the ceiling applied to the final grade when a required part is not
    complete. The defaults are the league's: 60 / 30 / 10, half, and 6.9."""

    work: Decimal = Decimal("0.6")
    question: Decimal = Decimal("0.3")
    participation: Decimal = Decimal("0.1")
    second_try: Decimal = Decimal("0.5")
    required_cap: Decimal = Decimal("6.9")

    def __post_init__(self) -> None:
        shares = {"work": self.work, "question": self.question, "participation": self.participation,
                  "second_try": self.second_try}
        for name, v in shares.items():
            if isinstance(v, bool) or not isinstance(v, (int, Decimal)):
                raise ValueError(f"{name} must be an int or Decimal")
            if not Decimal(0) <= Decimal(v) <= Decimal(1):
                raise ValueError(f"{name} must be between 0 and 1")
        if isinstance(self.required_cap, bool) or not isinstance(self.required_cap, (int, Decimal)):
            raise ValueError("required_cap must be an int or Decimal")
        if not Decimal(0) <= Decimal(self.required_cap) <= GRADE_SCALE:
            raise ValueError(f"required_cap must be between 0 and {GRADE_SCALE}")
        if self.work + self.question + self.participation != Decimal(1):
            raise ValueError("work + question + participation must sum to 100%")


@dataclass(frozen=True)
class GradePart:
    """One weighted part of the work.

    ``kind`` is ``"step"`` (graded from the token's step records, done when answered) or
    ``"call"`` (graded from the token's calls, done when resolved). ``item_ids`` is the FULL set
    of valid item ids (strings) in this part for this discipline — the denominator. ``required``:
    if a required part is not complete, the final grade is capped."""

    name: str
    kind: str
    weight: Union[int, Decimal]
    item_ids: frozenset[str]
    required: bool = False

    def __post_init__(self) -> None:
        if self.kind not in ("step", "call"):
            raise ValueError(f"unknown part kind: {self.kind!r}")
        if isinstance(self.weight, bool) or not isinstance(self.weight, (int, Decimal)):
            raise ValueError(f"weight must be an int or Decimal, not {type(self.weight).__name__}")
        if self.weight < 0:
            raise ValueError("weight must be >= 0")
        if not isinstance(self.item_ids, (set, frozenset)) or not all(
            isinstance(i, str) for i in self.item_ids
        ):
            raise ValueError("item_ids must be a set of strings")


@dataclass(frozen=True)
class Rubric:
    """The weights, item sets and required flags of a discipline. The weights define the 0–10
    scale: they must sum to it. A required part with no items is an invalid configuration (there
    would be nothing to complete), and is refused here."""

    parts: tuple[GradePart, ...]

    def __post_init__(self) -> None:
        total = sum((Decimal(p.weight) for p in self.parts), Decimal(0))
        if total != GRADE_SCALE:
            raise ValueError(f"the part weights must sum to {GRADE_SCALE}, not {total}")
        for part in self.parts:
            if part.required and not part.item_ids:
                raise ValueError(f"required part {part.name!r} has no items")


@dataclass(frozen=True)
class PartScore:
    name: str
    done: int
    total: int
    weight: Fraction
    points: Fraction  # weight * done / total, exact; 0 when the part has no items
    required: bool
    complete: bool


@dataclass(frozen=True)
class WorkGrade:
    parts: tuple[PartScore, ...]
    score: Fraction  # exact sum of the parts' points, unrounded
    rounded: Decimal  # round_grade(score)
    required_complete: bool  # every required part is fully done


def _done_ids(key: DeliveryKey, part: GradePart) -> set[str]:
    """The DISTINCT, valid item ids this part counts as done. An id outside ``item_ids`` is
    unknown and does not count; a repeat is already collapsed by the set."""
    if part.kind == "step":
        source: Iterable[tuple[str, bool]] = ((r.item_id, r.done) for r in key.steps)
    else:
        source = ((r.item_id, r.state == 2) for r in key.calls)
    return {item_id for item_id, done in source if done and item_id in part.item_ids}


def grade_work(key: DeliveryKey, rubric: Rubric) -> WorkGrade:
    """Grade the work: each part's points are its weight times the fraction of its items done.

    A part with no items scores zero and never divides by zero; by design, the other parts are
    not rescaled, so that part's weight is simply lost."""
    parts: list[PartScore] = []
    score = Fraction(0)
    required_complete = True
    for part in rubric.parts:
        total = len(part.item_ids)
        done = len(_done_ids(key, part))
        weight = Fraction(part.weight)
        points = Fraction(0) if total == 0 else weight * done / total
        complete = total > 0 and done == total
        if part.required and not complete:
            required_complete = False
        score += points
        parts.append(PartScore(name=part.name, done=done, total=total, weight=weight,
                               points=points, required=part.required, complete=complete))
    return WorkGrade(parts=tuple(parts), score=score, rounded=round_grade(score),
                     required_complete=required_complete)


def final_grade(work: WorkGrade, question: QuestionResult, participation: Participation,
                config: GradeConfig = GradeConfig()) -> Decimal:
    """The final grade on the 0–10 scale, rounded once.

    A share from the work grade, a share from the question (full / ``config.second_try`` / none),
    and a share from participation. When a required part of the work is not complete, the
    (already rounded) grade is capped at ``config.required_cap``. Refuses a work score outside
    the scale."""
    if not (Fraction(0) <= work.score <= Fraction(GRADE_SCALE)):
        raise ValueError(f"work score {work.score} is outside 0..{GRADE_SCALE}")
    question_fraction = {
        QuestionResult.FIRST_TRY: Decimal(1),
        QuestionResult.SECOND_TRY: config.second_try,
        QuestionResult.FAILED: Decimal(0),
    }[question]
    raw = (Fraction(config.work) * work.score
           + Fraction(config.question) * Fraction(GRADE_SCALE) * Fraction(question_fraction)
           + Fraction(config.participation) * Fraction(GRADE_SCALE) * Fraction(participation.value))
    grade = round_grade(raw)
    if not work.required_complete:
        grade = min(grade, Decimal(config.required_cap))
    return grade
