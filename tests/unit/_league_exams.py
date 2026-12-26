"""Whole exams for the tests, with everything in them invented: the documents of a path of four courses, the
rules of an attempt of three questions, and a reader of answers that is a set of words.

Two documents made with another ``right`` and another ``criterion`` ask the SAME questions and differ in their
answers alone, so what reads the same with both has no answer in it.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from cogno_praxis.league.exam import (
    EASY,
    HARD,
    JUNIOR,
    MEDIUM,
    MID,
    SENIOR,
    ExamConfig,
    ExamSheet,
    answer,
    offer,
    resume,
    show_rules,
    start,
)
from cogno_praxis.league.exam_document import ExamDocument, ExamDocuments, parse_exam
from cogno_praxis.league.records import Member, StoredExam
from tests.unit._league_documents import EXAM
from tests.unit._league_doubles import HERO, SCOPE, People

COURSES = ("kites", "sundials", "deep_wells", "lanterns")
GRAMMAR = replace(EXAM, exit_per_course=1)
CONFIG = ExamConfig(
    release=True, exit=True, pass_pct=60, weights={JUNIOR: 2, MID: 3, SENIOR: 7},
    minutes={JUNIOR: 2, MID: 6, SENIOR: 9}, retry_hours=10, attempts=2, cooldown_days=5,
    composition=((JUNIOR, MEDIUM), (MID, EASY), (SENIOR, HARD)), tolerance=timedelta(seconds=20),
    abandoned_after=timedelta(minutes=25))
#: The level and the difficulty of each question of an attempt, as the documents write them.
PLACES = (("Upper floor", "mixed"), ("Attic", "plain"), ("Roof", "steep"))
#: How a criterion begins. The reader of these tests finds an answer that has the word after it.
CRITERION = "@@CRITERION@@ says"
START = datetime(2031, 3, 9, 10, 0, tzinfo=timezone.utc)


def _question(level: str, difficulty: str, name: str, course: str, right: str, criterion: str) -> str:
    options = [f"{x}) option {x} of {name}" for x in "ABCD"] + [f"Answer: {right}"]
    criteria = [f"Criterion: {criterion} {word}" for word in ("amber", "birch")]
    return "\n".join([
        f"Level: {level}", f"Difficulty: {difficulty}", f"Question: What is {name}?",
        f"Subject: subject of {name}", f"Reading: reading of {name}",
        *([f"Course: {course}"] if course else []),
        *(options if level == "Upper floor" else criteria)]) + "\n\n"


def an_exam(course: str = "sundials", *, right: str = "B", criterion: str = CRITERION,
            each: int = 2) -> ExamDocument:
    """The exam that skips ``course``, with ``each`` questions of each kind."""
    return parse_exam(f"Course: {course}\n\n" + "".join(
        _question(level, difficulty, f"{course} {level} {n}", "", right, criterion)
        for level, difficulty in PLACES for n in range(each)), GRAMMAR)


def the_final(*, right: str = "B", criterion: str = CRITERION, courses: "tuple[str, ...]" = COURSES[1:],
              ) -> ExamDocument:
    """The exam of the whole path."""
    return parse_exam("Exam: Whole path\n\n" + "".join(
        _question(level, difficulty, f"last {course} {level}", course, right, criterion)
        for level, difficulty in PLACES for course in courses), GRAMMAR)


def the_exams(**key: str) -> ExamDocuments:
    return ExamDocuments({course: an_exam(course, **key) for course in COURSES[1:]}, the_final(**key))


def a_sheet(exam: ExamDocument, *texts: str, letter: str = "A", seed: str = "one", spoken: bool = False,
            config: ExamConfig = CONFIG, at: datetime = START) -> ExamSheet:
    """An attempt with every question answered, that waits to be graded. ``texts`` are the open answers, and
    ``letter`` the option chosen, in the order of ``seed``."""
    sheet = show_rules(offer(None, config, at), config, at)
    drawn = exam.draw(config, attempt=1, seed=seed)
    assert drawn is not None
    sheet, said = start(sheet, config, drawn, at), list(texts)
    for n, question in enumerate(drawn):
        if n:
            sheet = resume(sheet, at)
        sheet, _when = answer(sheet, config, at, said.pop(0) if question.open else letter, spoken=spoken,
                              correct=None if question.open else exam.is_right(question.id, letter, seed))
    return sheet


# ── what the application gives the reader ────────────────────────────────────────────────────────────

def fence(text: str) -> str:
    """Two marks nobody can write: what looks like one in the text loses its brackets."""
    body = text.replace("<<", "").replace(">>", "")
    return f"<<answer>>\n{body}\n<</answer>>"


def compose(answer, fenced: str) -> "tuple[str, str]":
    criteria = "\n".join(answer.criteria)
    return f"RULE spoken={answer.spoken}", f"{answer.question}\n{criteria}\n{fenced}"


def reply(*met: object, first: int = 1) -> str:
    return json.dumps({"criteria": [{"n": n, "met": one} for n, one in enumerate(met, start=first)]})


class Reads:
    """A model that finds a criterion met when the answer has its last word. What it was asked is in
    ``asked``, and ``instead`` is what it does in place of answering: an error, a reply, or a call to
    await."""

    model = "example-model"

    def __init__(self, instead: object = None, *, tokens: object = (11, 7)) -> None:
        self.instead, self.tokens = instead, tokens
        self.asked: "list[tuple[str, str]]" = []

    async def generate(self, system, prompt):
        self.asked.append((system, prompt))
        if callable(self.instead):
            await self.instead()
        if isinstance(self.instead, BaseException):
            raise self.instead
        if self.instead is not None and not callable(self.instead):
            return (self.instead, *self.tokens)
        head, said = prompt.split("<<answer>>\n")
        return (reply(*(line.rpartition(" ")[2] in said for line in head.splitlines() if " says " in line)),
                *self.tokens)


def giving(value: object):
    """An async function that answers ``value``, or raises it, whatever it is asked."""
    async def given(*asked, **more):
        if isinstance(value, BaseException):
            raise value
        return value
    return given


# ── the records of the members ───────────────────────────────────────────────────────────────────────

class Records(People):
    """:class:`People` with the exams of each member. A record is kept as JSON text, by company and hero, and
    a write has to name the revision it read. ``saved`` has every write that was made, and ``together`` makes
    that many readers wait for each other, so that they all read the same thing."""

    def __init__(self, *members: Member, **more: object) -> None:
        super().__init__(*members, **more)                          # type: ignore[arg-type]
        self.kept: "dict[tuple[str, int, str], tuple[int, str]]" = {}
        self.saved: "list[tuple[int, str, dict]]" = []
        self.together = 0
        self._here = asyncio.Event()

    async def exams_of_contact(self, scope: str, contact: str) -> "dict[str, StoredExam]":
        self._asked("exams_of_contact")
        who = await self.by_contact(scope, contact)
        read = {course: StoredExam(rev, json.loads(text)) for (of, hero, course), (rev, text)
                in self.kept.items() if who is not None and (of, hero) == (scope, who.hero)}
        if self.together:
            self.together -= 1
            if not self.together:
                self._here.set()
            await self._here.wait()
        return read

    async def save_exam(self, scope: str, hero: int, course: str, sheet: dict, *,
                        rev: int) -> "StoredExam | None":
        self._asked("save_exam")
        if self.kept.get((scope, hero, course), (0, ""))[0] != rev:
            return None
        self.put(course, sheet, hero=hero, scope=scope)
        self.saved.append((hero, course, sheet))
        return StoredExam(rev + 1, sheet)

    def put(self, course: str, sheet: object, *, hero: int = HERO, scope: str = SCOPE) -> None:
        """Write a record from outside, whatever it is."""
        rev = self.kept.get((scope, hero, course), (0, ""))[0]
        self.kept[scope, hero, course] = (rev + 1, json.dumps(sheet))
