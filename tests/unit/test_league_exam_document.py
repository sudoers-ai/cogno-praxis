"""``league.exam_document``: the document of an exam, the draw of an attempt, the answers and the loader.

Everything is invented. An answer and a criterion carry a marker nothing else has, so a leak is a search.
"""

from __future__ import annotations

import ast
import inspect
import re
import time
from collections import Counter
from dataclasses import FrozenInstanceError, fields, replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from cogno_praxis.league import exam as E
from cogno_praxis.league import exam_document as X
from cogno_praxis.league.question_bank import BankCache, BankUnavailable, load_banks
from tests.unit._league_documents import (
    BANK, COURSE, EXAM, REFUSED, SECRETS, Heard, Shelf, bank_text, document, exam_question, owner, question)

TITLE = "Example exam: tea"
RULES = E.ExamConfig(
    release=True, exit=True, pass_pct=65, weights={"junior": 3, "mid": 4, "senior": 5},
    minutes={"junior": 9, "mid": 7, "senior": 8}, retry_hours=30, attempts=2, cooldown_days=12,
    composition=((E.JUNIOR, E.HARD), (E.MID, E.EASY), (E.MID, E.MEDIUM), (E.SENIOR, E.EASY)),
    tolerance=timedelta(seconds=45), abandoned_after=timedelta(minutes=20))
#: The exam of the whole path: six places, for three questions of each of two courses.
PATH = replace(RULES, composition=(
    (E.JUNIOR, E.HARD), (E.JUNIOR, E.MEDIUM), (E.MID, E.EASY), (E.MID, E.MEDIUM), (E.SENIOR, E.EASY),
    (E.SENIOR, E.HARD)))
COURSES = ("kite_making", COURSE)
WRITTEN = {**{level: word.capitalize() for word, level in EXAM.levels.items()},
           **{level: word for word, level in EXAM.difficulties.items()}}
SEED = "scope-1|31"


def exam_text(rules: E.ExamConfig = RULES, *, each: int = 3, head: str = f"Course: {COURSE}",
              courses: "tuple[str, ...]" = ()) -> str:
    """A whole document, with ``each`` questions for every place. A question is named after its place."""
    text = f"# An exam\n\nA note for the team.\n{head}\n\n"
    for level, difficulty in dict.fromkeys(rules.composition):
        for k in range(each):
            for course in courses or ("",):
                name = "-".join(filter(None, (level, difficulty, course, str(k))))
                text += exam_question(WRITTEN[level], WRITTEN[difficulty], name, course=course)
    return text


def path_text(each: int = 2) -> str:
    return exam_text(PATH, each=each, head="Exam: whole path", courses=COURSES)


def parsed(text: str) -> X.ExamDocument:
    return X.parse_exam(text, EXAM)


def named(exam: X.ExamDocument, name: str) -> X.ExamQuestion:
    return next(q for q in exam.questions if q.statement == f"What is {name}?")


async def load(store, scope="scope-1", persona="tutor", **how) -> X.ExamDocuments:
    given = dict(grammar=EXAM, refused_profiles=REFUSED, owner_key=owner)
    return await X.load_exams(store, scope, persona, **{**given, **how})


# ── the document ─────────────────────────────────────────────────────────────────────────────────────
def test_what_a_cache_shares_does_not_change():
    exam = parsed(exam_text())
    for one in (EXAM, exam.questions[0], X.ExamDocuments({COURSE: exam}, None), X._Key("A", ())):
        with pytest.raises(FrozenInstanceError):
            setattr(one, fields(one)[0].name, None)


def test_a_whole_document_is_read():
    exam = parsed(exam_text())
    assert (exam.kind, exam.course, exam.courses, len(exam.questions)) == (E.RELEASE, COURSE, (COURSE,), 12)
    asked, own_words = named(exam, "junior-hard-0"), named(exam, "senior-easy-2")
    assert (asked.course, asked.level, asked.difficulty, asked.open) == (COURSE, E.JUNIOR, E.HARD, False)
    assert asked.options == tuple(f"{'@@RIGHT@@ ' if x == 'B' else ''}option {x} of junior-hard-0" for x in "ABCD")
    assert (own_words.level, own_words.difficulty, own_words.open, own_words.options) == (E.SENIOR, E.EASY, True, ())
    assert exam.criteria(own_words.id) == ("@@CRITERION@@ one of senior-easy-2", "@@CRITERION@@ two of senior-easy-2")
    assert exam.topics()[asked.id] == ("subject of junior-hard-0", "reading of junior-hard-0")
    assert exam.by_id(asked.id) is asked and exam.by_id("junior-0") is None


def test_the_exam_of_the_whole_path_has_the_course_in_each_question():
    for written in ("whole path", "WHOLE   Path"):
        exam = parsed(path_text().replace("whole path", written))
        assert (exam.kind, exam.course, exam.courses) == (E.EXIT, None, COURSES)
    assert Counter(q.course for q in exam.questions) == {course: 12 for course in COURSES}


def test_a_question_of_a_bank_may_be_copied_here():
    """With its dashes and its reason, which is dropped. The middle level may have options."""
    copied = question("G-1").split("\n", 2)[2].replace("Question:", "Level: ÁTTIC\nDifficulty: Mixed\nSubject: s\n---\n  Question:")
    exam = parsed(f"Course: {COURSE}\n{copied}")
    (asked,) = exam.questions
    assert (asked.level, asked.difficulty, len(asked.options), asked.material) == (E.MID, E.MEDIUM, 4, "@@READING@@ G-1")
    assert "@@WHY@@" not in repr([vars(exam), vars(asked), exam.topics()])
    shown = exam.options_for(asked.id, SEED)
    assert shown.options["ABCD".index(shown.right_letter)] == "@@RIGHT@@ option C of G-1"


@pytest.mark.parametrize("level, written, question_id", [
    ("Upper floor", "Which leaf is rolled?", "junior-9f5dca233a0b67ed"),
    ("Attic", "Which leaf is rolled?", "mid-28dbe50ac62bdad5"),
    ("Roof", "WHICH   léaf is rolled? ", "senior-d0c2b211cc782f76")])
def test_the_id_of_a_question_does_not_change(level, written, question_id):
    """The record of a person has it. It is the level and the statement, however it is typed."""
    text = f"Course: {COURSE}\n{exam_question(level, 'plain', 'x')}".replace("What is x?", written)
    assert [q.id for q in parsed(text).questions] == [question_id]


def test_a_question_that_moves_keeps_its_id():
    before = {q.statement: q.id for q in parsed(exam_text()).questions}
    new = exam_question("Upper floor", "steep", "new")
    after = parsed(exam_text().replace("Level:", new + "Level:", 1)).questions
    assert len(after) == 13 and after[0].statement not in before
    assert all(before.get(q.statement, q.id) == q.id for q in after)


def only(level: str, *lines: str, head: str = f"Course: {COURSE}") -> str:
    return "\n".join([head, f"Level: {level}", *lines])


BASE = ("Difficulty: plain", "Question: @@RIGHT@@?", "Subject: @@WHY@@", "Reading: @@READING@@")
OPTIONS = tuple(f"{x}) @@RIGHT@@ {x}" for x in "ABCD")
POINT = "Criterion: @@CRITERION@@"
#: Every reason of the reader, with the line it is found at.
BROKEN = {
    "bad_kind": ("Exam: @@RIGHT@@\n", 0),
    "no_course": (only("Attic", *BASE, POINT, head="# @@RIGHT@@"), 0),
    "bad_course": ("Course: @@RIGHT@@ here\n", 0),
    "no_questions": (f"# @@RIGHT@@\nCourse: {COURSE}\n", 0),
    "no_level": ("\n".join([f"Course: {COURSE}", *BASE, POINT]), 2),
    "unknown_level": (only("Ground floor", *BASE, POINT), 2),
    "repeated_question": (only("Attic", *BASE, POINT, "Level: Attic", *BASE, POINT), 8),
    "unknown_line": (only("Attic", *BASE[:2], "@@RIGHT@@ and a second line", *BASE[2:], POINT), 5),
    "repeated_line": (only("Attic", *BASE, BASE[1], POINT), 7),
    "no_statement": (only("Attic", BASE[0], *BASE[2:], POINT), 2),
    "bad_difficulty": (only("Attic", "Difficulty: @@RIGHT@@", *BASE[1:], POINT), 2),
    "no_subject": (only("Attic", *BASE[:2], BASE[3], POINT), 2),
    "no_material": (only("Attic", *BASE[:3], POINT), 2),
    "material_too_long": (only("Attic", *BASE[:3], "Reading: " + "m" * 41, POINT), 2),
    "options_and_criteria": (only("Attic", *BASE, *OPTIONS, "Answer: A", POINT), 2),
    "bad_options": (only("Attic", *BASE, *OPTIONS[:3], "Answer: A"), 2),
    "bad_answer": (only("Attic", *BASE, *OPTIONS, "Answer: @@RIGHT@@"), 11),
    "bad_criteria": (only("Attic", *BASE), 2),
    "senior_with_options": (only("Roof", *BASE, *OPTIONS, "Answer: A"), 2),
    "junior_with_criteria": (only("Upper floor", *BASE, POINT), 2),
}


@pytest.mark.parametrize("reason", sorted(BROKEN))
def test_a_malformed_document_is_refused_whole_by_a_closed_word(reason):
    text, line = BROKEN[reason]
    with pytest.raises(X.ExamDocumentRefused) as refused:
        parsed(text)
    assert (refused.value.reason, refused.value.line, str(refused.value)) == (reason, line, f"{reason}:{line}")
    assert not [secret for secret in SECRETS if secret in repr(refused.value)]


@pytest.mark.parametrize("text, reason, line", [
    (f"Exam: whole path\nCourse: {COURSE}\n", "bad_kind", 0), ("Course: a\nCourse: b\n", "repeated_line", 2),
    ("Exam: whole path\nExam: whole path\n", "repeated_line", 2), ("Course: " + "c" * 65, "bad_course", 0),
    (only("Attic", *BASE, POINT, head="Exam: whole path"), "no_course", 2),
    (only("Attic", *BASE, POINT, "Course: Ana", head="Exam: whole path"), "bad_course", 2),
    (only("Attic", *BASE, POINT, "Course: kite_making"), "bad_course", 2),
    ("Course: liga\n", "bad_course", 0), ("Course: _exit\n", "bad_course", 0),     # reserved: no course has them
    (only("Attic", *BASE, POINT, "Course: _exit", head="Exam: whole path"), "bad_course", 2),
    (only("Attic", *BASE, *OPTIONS), "bad_answer", 2), (only("Attic", *BASE, "Answer: A"), "bad_options", 2),
    (only("Attic", *BASE, *OPTIONS, "E) e", "Answer: A"), "bad_options", 2),
    (only("Attic", *BASE, *OPTIONS, "- A) other", "Answer: A"), "repeated_line", 11),
    (only("Attic", *BASE, *OPTIONS, "Answer: A", "Answer: A"), "repeated_line", 12),
    (only("Attic", *BASE, *OPTIONS, "Answer: E"), "bad_answer", 11),
    (only("Attic", *BASE[1:], POINT), "bad_difficulty", 2),
    (only("Attic", "Difficulty: other", BASE[1], BASE[3], POINT), "bad_difficulty", 2), (only("Attic", *BASE, *[POINT] * 4), "bad_criteria", 2),
    (only("Attic", "Question:", *BASE[2:], POINT), "unknown_line", 3), ("", "no_course", 0),
    ("Question: Which one?", "no_level", 1), ("Course: a\n\nDifficulty: plain", "no_level", 3),
    ("Exam: other\nCourse: a\nLevel: Attic", "bad_kind", 0)],
    ids=["two_kinds", "two_courses", "two_exams", "a_long_course", "no_own_course", "a_bad_own_course",
         "one_course_too_many", "the_leagues_own_word", "the_last_exams_word", "a_question_of_the_last_exam",
         "no_answer", "no_options", "five_options", "an_option_twice", "two_answers",
         "a_letter_out_of_range", "no_difficulty", "two_things_wrong", "four_criteria", "an_empty_field", "nothing", "no_level",
         "no_level_after_a_blank", "a_kind_nobody_knows"])
def test_the_other_ways_to_be_malformed(text, reason, line):
    with pytest.raises(X.ExamDocumentRefused) as refused:
        parsed(text)
    assert (refused.value.reason, refused.value.line) == (reason, line)


def text_after() -> X.ExamGrammar:
    """The same words, for documents that have something after the letter."""
    return replace(EXAM, lines=replace(EXAM.lines, text_after_answer=True))


def answered(line: str, grammar: X.ExamGrammar = EXAM) -> "tuple[str, int]":
    """The letter of the question whose line of the answer is ``line``, the 11th, and no line; or the reason the
    document is refused for, and its line."""
    try:
        exam = X.parse_exam(only("Attic", *BASE, *OPTIONS, line), grammar)
    except X.ExamDocumentRefused as refused:
        return refused.reason, refused.line
    shown = exam.options_for(exam.questions[0].id, SEED)
    return shown.options["ABCD".index(shown.right_letter)][-1], 0


@pytest.mark.parametrize("line", ["Answer: B", "Answer: B.", "Answer: B)", "Answer:B", "Answer: B   ", "Answer: B. \t",
                                  "Answer: B)\u00a0"], ids=repr)
def test_an_answer_is_its_letter_alone(line):
    """As in a bank: a question may be copied from one to the other."""
    assert answered(line) == ("B", 0)
    assert answered(line, text_after()) == ("B", 0)


@pytest.mark.parametrize("line", ["Answer: B or C", "Answer: B/C", "Answer: B, C", "Answer: B because of the leaf",
                                  "Answer: B.)", "Answer: B) the dry one"], ids=repr)
def test_what_follows_the_letter_refuses_the_document_unless_the_grammar_drops_it(line):
    assert answered(line) == ("bad_answer", 11)
    assert answered(line, text_after()) == ("B", 0)


@pytest.mark.parametrize("line", ["Answer: Between", "Answer: E", "Answer: b", "Answer: (B)"], ids=repr)
def test_what_is_no_letter_is_no_answer_in_either_reading(line):
    assert answered(line) == ("bad_answer", 11)
    assert answered(line, text_after()) == ("bad_answer", 11)


@pytest.mark.parametrize("lines, line", [
    (("Answer: B or @@RIGHT@@", "Answer: C"), 11), (("Answer: C", "Answer: B or @@RIGHT@@"), 12)],
    ids=["before_a_good_one", "after_a_good_one"])
def test_an_exam_with_two_answers_is_refused_with_a_word_and_a_line_alone(lines, line, caplog):
    with caplog.at_level(0), pytest.raises(X.ExamDocumentRefused) as refused:
        X.parse_exam(only("Attic", *BASE, *OPTIONS, *lines), EXAM)
    assert (refused.value.reason, refused.value.line) == ("bad_answer", line)
    assert "@@RIGHT@@" not in f"{refused.value!r} {refused.value}" and caplog.records == []


@pytest.mark.parametrize("after", [" " + "x" * 100_000, " " * 100_000 + "x", "." * 100_000, " ." * 50_000], ids=[
    "text", "spaces", "marks", "spaces_and_marks"])
def test_a_long_line_after_the_letter_costs_what_a_long_line_costs(after):
    """A ratio to another field of the same length. A pattern that goes back over the line would be thousands."""
    def cost(line: str) -> float:
        def once() -> float:
            started = time.process_time()
            answered(line)
            return time.process_time() - started
        return min(once() for _ in range(5))

    assert answered(f"Answer: B{after}") == ("bad_answer", 11)
    assert cost(f"Answer: B{after}") < 50 * cost("Why: " + "x" * 100_000)


def test_every_reason_has_a_document_and_every_word_is_in_the_list():
    raised = set(re.findall(r'(?:ExamDocumentRefused|refuse)\("([a-z_]+)"', inspect.getsource(X)))
    returned = set(re.findall(r'"((?:no|bad|material|options|senior|junior)_[a-z_]+)"', inspect.getsource(X._Reader)))
    loader = {"open_profile", "no_served_version", "repeated_exam", "not_text"}
    assert set(BROKEN) | loader == set(X.EXAM_REASONS) and len(X.EXAM_REASONS) == len(set(X.EXAM_REASONS))
    assert raised and returned and raised | returned <= set(X.EXAM_REASONS)


@pytest.mark.parametrize("n", [1, 2, 3])
def test_an_open_question_has_as_many_criteria_as_the_grammar_says(n):
    (asked,) = parsed(only("Attic", *BASE, *[POINT] * n)).questions
    assert asked.open and len(parsed(only("Attic", *BASE, *[POINT] * n)).criteria(asked.id)) == n


def test_the_material_may_be_as_long_as_the_limit():
    assert len(parsed(only("Attic", *BASE[:3], "Reading: " + "m" * 40, POINT)).questions[0].material) == 40


# ── the draw ─────────────────────────────────────────────────────────────────────────────────────────
def pinned(rules: E.ExamConfig, courses: "tuple[str, ...]", each: int) -> X.ExamDocument:
    """An exam whose ids are the names of the places."""
    alone = len(courses) == 1
    questions = [X.ExamQuestion("-".join((level, difficulty, *(() if alone else (course,)), str(k))), course, level,
                                difficulty, "", tuple("wxyz"), "", "")
                 for level, difficulty in rules.composition for course in courses for k in range(each)]
    return X.ExamDocument(E.RELEASE if alone else E.EXIT, courses[0] if alone else None, questions,
                          {q.id: X._Key("B", ()) for q in questions}, exit_per_course=3)


@pytest.mark.parametrize("attempt, seed, drawn", [
    (1, "scope-1|31", "junior-hard-1 mid-easy-1 mid-medium-2 senior-easy-2"),
    (2, "scope-1|31", "junior-hard-1 mid-easy-1 mid-medium-2 senior-easy-2"),
    (1, "scope-1|44", "junior-hard-3 mid-easy-1 mid-medium-1 senior-easy-2")])
def test_the_draw_does_not_change(attempt, seed, drawn):
    exam = pinned(RULES, (COURSE,), 4)
    assert [q.id for q in exam.draw(RULES, attempt=attempt, seed=seed)] == drawn.split()


def test_the_draw_of_the_whole_path_does_not_change():
    exam = pinned(PATH, COURSES, 2)
    k, t = COURSES
    assert [q.id for q in exam.draw(PATH, attempt=1, seed=SEED)] == [
        f"junior-hard-{k}-1", f"junior-medium-{t}-0", f"mid-easy-{k}-1", f"mid-medium-{t}-1", f"senior-easy-{k}-1",
        f"senior-hard-{t}-1"]
    assert [q.id for q in exam.draw(PATH, attempt=2, seed=SEED)] == [
        f"junior-hard-{t}-1", f"junior-medium-{k}-0", f"mid-easy-{t}-0", f"mid-medium-{k}-1", f"senior-easy-{t}-1",
        f"senior-hard-{k}-0"]


@pytest.mark.parametrize("question_id, seed, options, letter", [
    ("junior-hard-0", "scope-1|31", "xwzy", "A"), ("junior-hard-0", "scope-1|44", "xwzy", "A"),
    ("junior-hard-1", "scope-1|31", "yxwz", "B")])
def test_the_order_of_the_options_does_not_change(question_id, seed, options, letter):
    """A letter is read in the order its question was shown in, before and after a new version."""
    shown = pinned(RULES, (COURSE,), 4).options_for(question_id, seed)
    assert ("".join(shown.options), shown.right_letter) == (options, letter)


@pytest.mark.parametrize("text, rules", [(exam_text(each=2), RULES), (path_text(), PATH)], ids=["course", "path"])
def test_a_round_never_repeats_a_question(text, rules):
    exam = parsed(text)
    assert exam.is_complete(rules)
    for person in range(30):
        seen: "list[str]" = []
        for attempt in range(1, rules.attempts + 1):
            drawn = exam.draw(rules, attempt=attempt, seen=seen, round_seen=seen, seed=f"scope-1|{person}")
            assert [(q.level, q.difficulty) for q in drawn] == list(rules.composition)
            seen += [q.id for q in drawn]
        assert len(seen) == len(set(seen)) == rules.attempts * len(rules.composition)


def test_the_courses_of_the_path_take_turns():
    exam = parsed(path_text())
    turns = [[q.course for q in exam.draw(PATH, attempt=attempt, seed=SEED)] for attempt in (1, 2)]
    assert turns == [list(COURSES) * 3, list(reversed(COURSES)) * 3]
    three = (*COURSES, "zither_tuning")
    exam = X.parse_exam(exam_text(PATH, head="Exam: whole path", courses=three), replace(EXAM, exit_per_course=2))
    for attempt, turn in ((1, three), (2, (three[1], three[2], three[0])), (3, (three[2], three[0], three[1]))):
        assert [q.course for q in exam.draw(PATH, attempt=attempt, seed=SEED)] == [*turn, *turn]


def test_two_places_of_the_same_kind_get_two_questions():
    rules = replace(RULES, composition=((E.MID, E.EASY), (E.MID, E.EASY), (E.JUNIOR, E.HARD)))
    exam = parsed(exam_text(rules, each=2))
    for person in range(30):
        drawn = exam.draw(rules, attempt=1, seed=f"scope-1|{person}")
        assert len({q.id for q in drawn}) == 3
    assert exam.is_complete(replace(rules, attempts=1)) and not exam.is_complete(rules)


def test_the_one_seen_longest_ago_comes_back_first_unless_one_was_never_seen():
    exam = parsed(exam_text())
    place = [q.id for q in exam.questions if (q.level, q.difficulty) == (E.MID, E.EASY)]
    for oldest in place:
        seen = [oldest, *(q for q in place if q != oldest)]
        assert exam.draw(RULES, attempt=1, seen=seen, seed=SEED)[1].id == oldest
        assert exam.draw(RULES, attempt=1, seen=seen[1:], seed=SEED)[1].id == oldest      # never seen
        assert exam.draw(RULES, attempt=1, seen=seen, round_seen=[oldest], seed=SEED)[1].id == seen[1]
    assert exam.draw(RULES, attempt=1, seen=place, round_seen=place, seed=SEED) is None


def test_an_exam_that_cannot_fill_a_round_is_not_offered():
    exam = parsed(exam_text(each=2))
    assert exam.is_complete(RULES) and not exam.is_complete(replace(RULES, attempts=3))
    short = parsed(exam_text(each=2).replace(exam_question("Roof", "plain", "senior-easy-1"), ""))
    assert not short.is_complete(RULES) and short.is_complete(replace(RULES, attempts=1))
    moved = parsed(exam_text(each=2).replace("Difficulty: mixed", "Difficulty: plain", 1))
    assert len(moved.questions) == 8 and not moved.is_complete(RULES)


def test_the_smallest_exam_is_one_question():
    rules = replace(RULES, attempts=1, composition=((E.MID, E.EASY),))
    exam = parsed(exam_text(rules, each=1))
    assert exam.is_complete(rules) and exam.draw(rules, attempt=1, seed=SEED) == exam.questions
    assert parsed(exam_text(each=1)).is_complete(replace(RULES, attempts=1))
    empty = X.ExamDocument(E.RELEASE, COURSE, (), {}, exit_per_course=1)
    assert not empty.is_complete(rules) and empty.draw(rules, attempt=1, seed=SEED) is None


@pytest.mark.parametrize("change", [
    {"attempts": 0}, {"attempts": -1}, {"attempts": None}, {"attempts": True}, {"attempts": 1.0},
    {"attempts": 10 ** 12}, {"composition": ()}], ids=str)
def test_a_rule_that_says_nothing_offers_no_exam(change):
    """No attempt, or an attempt of no question, would fit any document."""
    assert parsed(exam_text()).is_complete(replace(RULES, **change)) is False


def test_an_attempt_of_no_question_is_not_a_draw():
    assert parsed(exam_text()).draw(replace(RULES, composition=()), attempt=1, seed=SEED) is None


def test_the_path_needs_its_number_of_courses():
    three = exam_text(PATH, each=2, head="Exam: whole path", courses=(*COURSES, "knot_tying"))
    one = exam_text(PATH, each=4, head="Exam: whole path", courses=(COURSE,))
    for text in (three, one):
        assert not parsed(text).is_complete(PATH) and parsed(text).draw(PATH, attempt=1, seed=SEED) is None


@pytest.mark.parametrize("given, name", [
    ({"attempt": 0}, "attempt"), ({"attempt": None}, "attempt"), ({"attempt": True}, "attempt"),
    ({"attempt": "1"}, "attempt"), ({"seed": ""}, "seed"), ({"seed": " "}, "seed"), ({"seed": None}, "seed")], ids=str)
def test_a_draw_has_to_say_whose_and_which_it_is(given, name):
    exam = parsed(exam_text())
    with pytest.raises(ValueError, match=f"^{name}$"):
        exam.draw(RULES, **{"attempt": 1, "seed": SEED, **given})
    if name == "seed":
        with pytest.raises(ValueError, match="^seed$"):
            exam.options_for(exam.questions[0].id, **given)
        with pytest.raises(ValueError, match="^seed$"):
            exam.is_right(exam.questions[0].id, "A", **given)


def test_a_draw_starts_an_attempt_and_its_topics_say_what_was_missing():
    """The questions and the topics fit what :mod:`cogno_praxis.league.exam` asks for."""
    from datetime import datetime, timezone
    now, exam = datetime(2030, 1, 7, tzinfo=timezone.utc), parsed(exam_text())
    sheet = E.start(E.show_rules(None, RULES, now), RULES, exam.draw(RULES, attempt=1, seed=SEED), now)
    shown = exam.options_for(sheet.item.id, SEED)
    right = exam.is_right(sheet.item.id, shown.right_letter, SEED)
    sheet, _ = E.answer(sheet, RULES, now, shown.right_letter, correct=right)
    assert right is True and sheet.answers[0].met == 1
    while sheet.state != E.GRADING:
        sheet, _ = E.answer(E.resume(sheet, now), RULES, now, "In their own words.")
    asked = {item.id: len(exam.criteria(item.id)) for item, _ in E.to_grade(sheet)}
    assert asked and set(asked.values()) == {2}
    sheet = E.grade(sheet, RULES, {q: [False, False] for q in asked}, asked, now)
    missing = E.what_was_missing(sheet, exam.topics())
    assert {m.subject for m in missing} <= {q.subject for q in exam.questions} and missing


# ── the answers ──────────────────────────────────────────────────────────────────────────────────────
def test_the_letter_follows_its_option():
    exam, orders = parsed(exam_text(each=1)), set()
    asked = named(exam, "junior-hard-0")
    for person in range(200):
        seed = f"scope-1|{person}"
        shown = exam.options_for(asked.id, seed)
        orders.add(shown.options)
        assert shown.options["ABCD".index(shown.right_letter)].startswith("@@RIGHT@@")
        assert [x for x in "ABCD" if exam.is_right(asked.id, x, seed)] == [shown.right_letter]
        assert exam.is_right(asked.id, f" {shown.right_letter.lower()} ", seed) is True
    assert len(orders) == 24


def test_a_question_without_options_has_no_letter_and_one_with_them_no_criteria():
    exam = parsed(exam_text(each=1))
    asked, own_words = named(exam, "junior-hard-0"), named(exam, "mid-easy-0")
    for question_id in (own_words.id, "junior-0"):
        assert exam.options_for(question_id, SEED) is None and exam.is_right(question_id, "A", SEED) is None
    assert exam.criteria(asked.id) == () and exam.criteria("junior-0") == ()


def test_a_question_without_its_key_has_no_order_and_a_key_alone_has_none():
    whole = pinned(RULES, (COURSE,), 1)
    asked, key = whole.questions[0], X._Key("B", ())
    for exam in (X.ExamDocument(E.RELEASE, COURSE, [asked], {}, exit_per_course=1),
                 X.ExamDocument(E.RELEASE, COURSE, [], {asked.id: key}, exit_per_course=1)):
        assert exam.options_for(asked.id, SEED) is None and exam.is_right(asked.id, "B", SEED) is None


def test_no_repr_has_a_word_of_the_document():
    exam = parsed(exam_text(each=1))
    asked = named(exam, "junior-hard-0")
    text = "\n".join(map(repr, [exam, *exam.questions, vars(exam), X.ExamDocuments({COURSE: exam}, exam),
                                exam.options_for(asked.id, SEED), X._Block(1, E.MID, {"A": SECRETS[0]})]))
    assert not [secret for secret in SECRETS if secret in text]
    assert not [word for word in ("option", "What is", "subject of", "reading of") if word in text]
    assert repr(exam) == "ExamDocument('release', 'tea_blending', 4)"


def test_only_two_methods_read_the_answers():
    readers: "set[str]" = set()

    def look(node, inside):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inside = [*inside, node.name]
        if isinstance(node, ast.Attribute) and node.attr == "_keys":
            readers.add(".".join(inside))
        for child in ast.iter_child_nodes(node):
            look(child, inside)

    look(ast.parse(inspect.getsource(X)), [])
    assert readers == {"ExamDocument.__init__", "ExamDocument.options_for", "ExamDocument.criteria"}


# ── the words of the application ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("field, value", [
    ("title", "Example exam"), ("title", ":"), ("title", None), ("kind", "Course"), ("kind", ""), ("kind_exit", " "),
    ("kind_exit", None), ("kind_exit", 7), ("subject", "Level"), ("difficulty", ()), ("subject", "Subject:"), ("criterion", "Why"),
    ("levels", {}), ("levels", {"Ground floor": "beginner"}), ("levels", {"roof": E.SENIOR, "Roof ": E.MID}),
    ("difficulties", {"plain": "simple"}), ("difficulties", None), ("exit_per_course", 0), ("exit_per_course", True),
    ("min_criteria", 0), ("min_criteria", 4), ("max_criteria", 0), ("max_criteria", None)], ids=repr)
def test_a_grammar_that_reads_two_ways_is_refused(field, value):
    name = "max_criteria" if (field, value) == ("min_criteria", 4) else field
    with pytest.raises(ValueError, match=f"^{name}$"):
        replace(EXAM, **{field: value})


@pytest.mark.parametrize("title, marked", [
    (TITLE, True), ("example exam: tea", True), ("  EXAMPLE   Exam : tea", True), ("Éxample exám:", True),
    ("Example\u00a0exam\u2003: tea", True), ("Example examination: tea", False), ("An example exam: tea", False),
    ("Example-exam: tea", False), ("Example exam tea", False), ("Example questions: exam", False), ("", False),
    (None, False), (7, False)], ids=repr)
def test_the_title_of_an_exam(title, marked):
    assert X.is_exam_title(title, grammar=EXAM) is marked


def test_an_exam_may_have_one_question_of_each_course_and_a_grammar_is_written_by_name():
    with pytest.raises(TypeError):
        X.ExamGrammar(*(getattr(EXAM, one.name) for one in fields(EXAM)))
    assert replace(EXAM, exit_per_course=1, min_criteria=1, max_criteria=1).exit_per_course == 1


def test_a_long_title_is_read_in_no_time():
    for title in (" " * 200_000, "example" + " " * 200_000, "example exam" + " " * 200_000 + "x"):
        assert X.is_exam_title(title, grammar=EXAM) is False


# ── the loader ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_exams_of_a_persona_are_read_and_the_banks_are_not():
    store = Shelf((document("  example EXAM: tea"), b"\xef\xbb\xbf" + exam_text().encode()),
                  (document("Example exam: the path", id="d2", version=1), path_text()),
                  (document("Example questions: tea", id="d3"), bank_text(question("G-1"))),
                  (document(None, id="d4"), ""))
    events = Heard()
    exams = await load(store, events=events)
    assert list(exams.by_course) == [COURSE] and exams.for_course(COURSE).kind == E.RELEASE
    assert exams.final.kind == E.EXIT and exams.for_course("kite_making") is None and events == []
    assert store.asked == [("scope-1:tutor",), ("scope-1:tutor", "d1", 3), ("scope-1:tutor", "d2", 1)]
    # The other way about: the loader of the questions a room is asked never opens an exam.
    store.asked.clear()
    banks = await load_banks(store, "scope-1", "tutor", grammar=BANK, refused_profiles=REFUSED, owner_key=owner)
    assert banks.courses == (COURSE,) and store.asked == [("scope-1:tutor",), ("scope-1:tutor", "d3", 3)]


async def test_a_persona_without_exams_has_none():
    exams = await load(Shelf())
    assert (dict(exams.by_course), exams.final) == ({}, None)


@pytest.mark.parametrize("doc, text, reason, line", [
    (document(TITLE, profiles=("TEAM", "VISITOR")), exam_text(), "open_profile", 0),
    (document(TITLE, profiles=("ROOM#7",)), exam_text(), "open_profile", 0),
    (document(TITLE, profiles=None), exam_text(), "open_profile", 0),
    (SimpleNamespace(id="d1", title=TITLE, profiles=(), active=None), "", "no_served_version", 0),
    (document(TITLE), exam_text().encode() + b"\xff", "not_text", 0),
    (document(TITLE), BROKEN["unknown_line"][0], "unknown_line", 5)],
    ids=["a_visitor", "one_room", "nobody_says", "not_served", "not_text", "malformed"])
async def test_a_document_that_cannot_be_used_is_told_and_left_out(doc, text, reason, line):
    events, store = Heard(), Shelf((doc, text), (document("Example exam: path", id="d2"), path_text()))
    exams = await load(store, events=events, cache=BankCache())
    assert (dict(exams.by_course), exams.final.kind) == ({}, E.EXIT)
    assert events == [(X.EXAM_REFUSED, {"scope": "scope-1", "persona": "tutor", "reason": reason, "line": line})]


async def test_two_documents_of_one_exam_are_both_refused():
    """The order of a list must not decide which one a person is graded by."""
    events = Heard()
    store = Shelf((document(TITLE), exam_text()), (document(TITLE, id="d2"), exam_text(each=2)),
                  (document(TITLE, id="d3"), path_text()), (document(TITLE, id="d4"), path_text()),
                  (document(TITLE, id="d5"), exam_text(head="Course: knot_tying")))
    exams = await load(store, events=events)
    assert list(exams.by_course) == ["knot_tying"] and exams.final is None
    assert [fields["reason"] for fields in events.of(X.EXAM_REFUSED)] == ["repeated_exam"] * 2


async def test_the_cache_is_of_a_version_and_never_outlives_a_reader():
    store, cache = Shelf((document(TITLE), exam_text())), BankCache()
    first = (await load(store, cache=cache)).for_course(COURSE)
    assert (await load(store, cache=cache)).for_course(COURSE) is first and len(store.asked) == 3
    assert (await load(store, "scope-2", cache=cache)).for_course(COURSE) is not first
    store.documents[0].active.version = 4
    store.bytes[("d1", 4)] = exam_text(each=2).encode()
    assert len((await load(store, cache=cache)).for_course(COURSE).questions) == 8
    store.documents[0].profiles = ("ROOM",)
    assert dict((await load(store, cache=cache)).by_course) == {}


async def test_what_another_reader_kept_is_not_an_exam():
    cache = BankCache()
    cache.put("scope-1", "tutor", "d1", 3, "a bank")
    assert (await load(Shelf((document(TITLE), exam_text())), cache=cache)).for_course(COURSE) is not None


@pytest.mark.parametrize("op, answer, error", [
    ("list_documents", ConnectionError("db://user:pass@host"), "ConnectionError"),
    ("get_original", TimeoutError("db://user:pass@host"), "TimeoutError"), ("get_original", None, "NoBytes")],
    ids=["list", "bytes", "no_bytes"])
async def test_a_store_that_fails_is_never_an_absent_exam(op, answer, error):
    events = Heard()
    with pytest.raises(BankUnavailable) as failed:
        await load(Shelf((document(TITLE), exam_text()), **{op: answer}), events=events)
    assert events == [(X.EXAM_FAILED, {"scope": "scope-1", "persona": "tutor", "op": op, "error": error})]
    assert failed.value.reason == op and failed.value.__context__ is None


@pytest.mark.parametrize("given", [{"scope": ""}, {"persona": " "}, {"refused_profiles": ()},
                                   {"refused_profiles": "ROOM"}, {"owner_key": lambda scope, persona: ""}], ids=range(5))
async def test_a_reader_that_was_not_told_whose_and_from_whom_reads_nothing(given):
    store = Shelf((document(TITLE), exam_text()))
    with pytest.raises(ValueError):
        await load(store, **given)
    assert store.asked == []
