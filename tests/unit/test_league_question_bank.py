"""``league.question_bank``: the document of questions, the choice, the order of the options and the loader.

Everything is invented. An answer carries a marker nothing else has, so a leak is a search.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import time
from dataclasses import FrozenInstanceError, fields, replace
from itertools import permutations
from types import SimpleNamespace

import pytest

from cogno_praxis.league import question_bank as Q
from tests.unit._league_documents import (
    BANK, COURSE, LINES, REFUSED, SECRETS, Heard, Shelf, bank_text, document, owner, question)

TITLE = "Example questions: questions about tea"


def read(*questions: str, **how) -> Q.QuestionBank:
    bank = Q.parse_bank(bank_text(*questions, **how), BANK)
    assert bank is not None
    return bank


def many(n: int = 6) -> Q.QuestionBank:
    """A bank of ``n`` questions, whose right letters go A, B, C, D and again."""
    return read(*(question(f"G-{k}", f"step {k}", right=Q.LETTERS[(k - 1) % 4]) for k in range(1, n + 1)))


async def load(store, scope="scope-1", persona="tutor", **how) -> Q.QuestionBanks:
    given = dict(grammar=BANK, refused_profiles=REFUSED, owner_key=owner)
    return await Q.load_banks(store, scope, persona, **{**given, **how})


# ── the document ─────────────────────────────────────────────────────────────────────────────────────
def test_a_document_is_read():
    text = (bank_text(question("G-1", "step 1"), question("G-2", "step 2", right="A"),
                      head="Steps: 1, 2, 3 and 10\nExtras: 3, 4")
            + "## Roof\n\n" + question("R-1", "The  Lamp"))
    bank = Q.parse_bank(text, BANK, name="Tea")
    assert (bank.course, bank.name, bank.steps, bank.extras, bank.skipped) == (COURSE, "Tea", (1, 2, 3, 10), (3,), 0)
    assert [(q.id, q.level, q.item) for q in bank.questions] == [
        ("G-1", "beginner", "step 1"), ("G-2", "beginner", "step 2"), ("R-1", "senior", "The  Lamp")]
    first = bank.by_id("G-1")
    assert first.statement == "What is G-1?"
    assert first.options == ("option A of G-1", "option B of G-1", "@@RIGHT@@ option C of G-1", "option D of G-1")
    assert bank.by_level("beginner") == bank.questions[:2] and bank.by_level("mid") == ()
    assert bank.by_id("G-9") is None


def test_the_answer_is_what_two_methods_give():
    bank = read(question("G-1"), question("G-2", right="A"), question("G-3", lines=(
        "Question: Which one?", *(f"- {x}) {x}" for x in "ABCD"), "Answer: D")))
    assert [bank.right_letter(q) for q in ("G-1", "G-2", "G-3", "G-4")] == ["C", "A", "D", None]
    told = bank.explain("G-1")
    assert (told.statement, told.right_option) == ("What is G-1?", "@@RIGHT@@ option C of G-1")
    assert (told.why, told.material) == ("@@WHY@@ G-1", "@@READING@@ G-1")
    assert (bank.explain("G-3").why, bank.explain("G-3").material) == (None, None)
    assert bank.explain("G-4") is None


def test_a_header_without_an_item_is_a_question_and_its_item_may_have_a_dot():
    bank = read(question("G-1", ""), question("G-2", "step 1 · the kettle"))
    assert ([q.item for q in bank.questions], bank.skipped) == (["", "step 1 · the kettle"], 0)


def test_the_answer_may_have_two_spellings_and_a_label_a_number():
    grammar = replace(BANK, steps="Steps of 9", extras="Extras of 2",
                      lines=replace(LINES, answer=("Reply", "Answer"), max_material=1))
    bank = Q.parse_bank(bank_text(question("G-1"), question("G-2").replace("Answer:", "Reply:"),
                                  head="Steps of 9: 1 2\nExtras of 2: 1"), grammar)
    assert (len(bank.questions), bank.steps, bank.extras) == (2, (1, 2), (1,))
    assert bank.explain("G-2").material == "@"


def test_a_label_may_have_two_spellings_and_the_material_has_a_limit():
    text = bank_text(question("G-1")).replace("Why:", "Because:").replace("@@READING@@ G-1", "m" * 41)
    told = Q.parse_bank(text, BANK).explain("G-1")
    assert (told.why, told.material) == ("@@WHY@@ G-1", "m" * 40)


@pytest.mark.parametrize("head, steps, extras", [
    ("", None, ()), ("Steps: none", (), ()), ("Extras: 1", None, ()), ("Steps: 2 1 2\nExtras: 2 7", (2, 1, 2), (2,)),
    ("Steps: 1, 1234567, 000012", (1, 12), ()), ("Steps: " + "9" * 5000, (), ()),
    ("Steps: 1\nSteps: 2", (1,), ()), ("Steps: 1 2\nExtras: 1\nExtras: 2", (1, 2), (1,)), (" Steps: 1", None, ())],
    ids=["none", "no_number", "extras_alone", "both", "long_numbers", "a_line_of_digits", "twice", "extras_twice",
         "indented"])
def test_the_steps_of_a_course(head, steps, extras):
    """Steps nobody wrote are ``None``, and an extra step is always one of the steps."""
    bank = read(question("G-1"), head=head)
    assert (bank.steps, bank.extras) == (steps, extras)


GOOD = ("Question: Which one?", "- A) a", "- B) b", "- C) c", "- D) d", "Answer: B")
BROKEN = {
    "no_statement": question("G-2", lines=GOOD[1:]),
    "three_options": question("G-2", lines=(*GOOD[:4], GOOD[5])),
    "five_options": question("G-2", lines=(*GOOD, "- E) e")),
    "a_lower_case_option": question("G-2", lines=(*GOOD, "- a) e")),
    "an_option_twice": question("G-2", lines=(*GOOD, "- A) other")),
    "an_option_twice_before_the_others": question("G-2", lines=(*GOOD[:2], "- A) other", *GOOD[2:])),
    "no_answer": question("G-2", lines=GOOD[:5]),
    "two_answers": question("G-2", lines=(*GOOD, "Answer: B")),
    "an_answer_that_is_no_letter": question("G-2", lines=(*GOOD[:5], "Answer: Between")),
    "an_answer_of_two_letters": question("G-2", lines=(*GOOD[:5], "Answer: B or C")),
    "an_answer_of_two_letters_and_a_good_one": question("G-2", lines=(*GOOD[:5], "Answer: B or C", "Answer: C")),
    "a_good_answer_and_one_of_two_letters": question("G-2", lines=(*GOOD[:5], "Answer: C", "Answer: B or C")),
    "an_answer_with_a_slash": question("G-2", lines=(*GOOD[:5], "Answer: B/C")),
    "an_answer_that_is_a_list": question("G-2", lines=(*GOOD[:5], "Answer: B, C")),
    "an_answer_with_its_reason": question("G-2", lines=(*GOOD[:5], "Answer: B because of the leaf")),
    "an_answer_with_two_marks": question("G-2", lines=(*GOOD[:5], "Answer: B.)")),
    "the_id_of_another_level": question("U-2"),
    "the_id_of_another_question": question("G-1", right="A"),
    "no_dot_in_its_header": question("G-2").replace("·", "-"),
    "no_id": question(""),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
@pytest.mark.parametrize("last", [False, True], ids=["in_the_middle", "at_the_end"])
def test_a_bad_question_is_skipped_and_counted_and_the_others_stay(name, last):
    after = () if last else (question("G-3"),)
    bank = read(question("G-1"), BROKEN[name], *after)
    assert [q.id for q in bank.questions] == ["G-1", *(["G-3"] if after else [])]
    assert (bank.skipped, bank.right_letter("G-1")) == (1, "C")


def text_after() -> Q.BankGrammar:
    """The same words, for documents that have something after the letter."""
    return replace(BANK, lines=replace(LINES, text_after_answer=True))


def answered(line: str, grammar: Q.BankGrammar = BANK) -> "tuple[str | None, int]":
    """The letter of a question whose line of the answer is ``line``, and how many were skipped."""
    bank = Q.parse_bank(bank_text(question("G-2", lines=(*GOOD[:5], line))), grammar)
    return bank.right_letter("G-2"), bank.skipped


@pytest.mark.parametrize("line", ["Answer: B", "Answer: B.", "Answer: B)", "Answer:B", "Answer: B   ", "Answer: B. \t",
                                  "Answer: B)\u00a0"], ids=repr)
def test_an_answer_is_its_letter_alone(line):
    """One mark after it and the spaces nobody sees do not count."""
    assert answered(line) == ("B", 0)
    assert answered(line, text_after()) == ("B", 0)


@pytest.mark.parametrize("line", ["Answer: B or C", "Answer: B/C", "Answer: B, C", "Answer: B because of the leaf",
                                  "Answer: B.)", "Answer: B) the dry one"], ids=repr)
def test_what_follows_the_letter_is_dropped_only_when_the_grammar_says_so(line):
    assert answered(line) == (None, 1)
    assert answered(line, text_after()) == ("B", 0)


@pytest.mark.parametrize("line", ["Answer: Between", "Answer: E", "Answer: b", "Answer: (B)"], ids=repr)
def test_what_is_no_letter_is_no_answer_in_either_reading(line):
    assert answered(line) == (None, 1)
    assert answered(line, text_after()) == (None, 1)


#: «answer», in the words of a document: the English one, the Portuguese one, and one of each.
WORDS = {"english": ("Answer", "Answer"), "portuguese": ("Resposta", "Resposta"), "one_of_each": ("Answer", "Resposta")}


@pytest.mark.parametrize("first, second", [
    ("B or C", "C"), ("C", "B or C"), ("B/C", "C"), ("B or C", "B or C"), ("C", "C"), ("Between", "C")], ids=repr)
@pytest.mark.parametrize("words", sorted(WORDS))
def test_two_lines_of_an_answer_are_two_whatever_follows_their_letters(words, first, second, caplog):
    """A question with one of them is skipped, as with two good ones, and nothing it says is told. A line with
    no letter never was an answer, and is none beside a good one."""
    one, other = WORDS[words]
    grammar = replace(BANK, lines=replace(LINES, answer=tuple(dict.fromkeys((one, other)))))
    lines = (*GOOD[:5], f"{one}: {first}", f"{other}: {second}")
    with caplog.at_level(0):
        bank = Q.parse_bank(bank_text(question("G-2", lines=lines), question("G-3")
                                      .replace("Answer:", f"{one}:")), grammar)
    wanted = ("C", 0) if first == "Between" else (None, 1)
    assert (bank.right_letter("G-2"), bank.skipped, bank.right_letter("G-3")) == (*wanted, "C")
    assert (caplog.records, repr(bank)) == ([], f"QuestionBank('{COURSE}', {len(bank.questions)}, skipped={wanted[1]})")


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

    assert answered(f"Answer: B{after}") == (None, 1)
    assert cost(f"Answer: B{after}") < 50 * cost("Why: " + "x" * 100_000)


def test_a_bad_question_before_another_heading_is_counted_too():
    text = bank_text(BROKEN["no_answer"]) + "## Roof\n\n" + question("R-1")
    bank = Q.parse_bank(text, BANK)
    assert ([q.id for q in bank.questions], bank.skipped) == (["R-1"], 1)


def test_a_heading_the_grammar_does_not_know_opens_no_level():
    text = bank_text(question("G-1")) + "## Cellar\n\n" + question("G-2") + "##   GROUND   flóor\n\n" + question("G-3")
    bank = Q.parse_bank(text, BANK)
    assert ([q.id for q in bank.questions], bank.skipped) == (["G-1", "G-3"], 1)


def test_a_document_without_its_course_is_no_bank():
    assert Q.parse_bank(bank_text(question("G-1")).replace("Course:", "Curse:"), BANK) is None
    assert read(question("G-1"), course="a\nCourse: b").course == "a"


# ── the answer never leaves by accident ──────────────────────────────────────────────────────────────
def test_no_repr_and_no_exception_has_an_answer():
    bank = many()
    asked = bank.questions[0]
    seen = [bank, Q.QuestionBanks({COURSE: bank}), *bank.questions, bank.shuffle(asked, 31), bank.explain("G-1"),
            vars(bank), Q.BankCache(), Q._Block("G-1", "beginner", "step 1", {"C": SECRETS[0]}, why=SECRETS[1])]
    with pytest.raises(Q.BankUnavailable) as refused:
        bank.shuffle(replace(asked, id="G-99"), 31)
    text = "\n".join(map(repr, [*seen, refused.value])) + str(refused.value)
    assert not [secret for secret in SECRETS if secret in text]
    assert "option" not in text and "What is" not in text and "step" not in repr(asked)
    assert repr(bank) == "QuestionBank('tea_blending', 6, skipped=0)"
    assert "right_letter" not in repr(bank.shuffle(asked, 31))


def test_what_a_cache_shares_does_not_change():
    bank = many()
    asked = bank.questions[0]
    for one in (LINES, BANK, asked, bank.shuffle(asked, 31), bank.explain("G-1"), Q.QuestionBanks({COURSE: bank}),
                Q._Answer("A", None, None)):
        with pytest.raises(FrozenInstanceError):
            setattr(one, fields(one)[0].name, None)


def test_a_course_that_is_not_an_id_is_not_in_a_repr():
    assert repr(read(question("G-1"), course="Ana, room 7")) == "QuestionBank(None, 1, skipped=0)"


def test_only_two_methods_read_the_answers():
    """Anywhere in the module: a new method, or a function, that reads the map has to be looked at here."""
    readers: "set[str]" = set()

    def look(node, inside):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inside = [*inside, node.name]
        if isinstance(node, ast.Attribute) and node.attr == "_answers":
            readers.add(".".join(inside))
        for child in ast.iter_child_nodes(node):
            look(child, inside)

    look(ast.parse(inspect.getsource(Q)), [])
    assert readers == {"QuestionBank.__init__", "QuestionBank.right_letter", "QuestionBank.explain"}


# ── the choice, and the order of the options ─────────────────────────────────────────────────────────
def pinned() -> Q.QuestionBank:
    questions = [Q.BankQuestion(f"G-{k}", "beginner", f"step {k}", f"statement {k}",
                                tuple(f"{x}{k}" for x in "abcd")) for k in range(1, 7)]
    answers = {f"G-{k}": Q._Answer("CADBAC"[k - 1], None, None) for k in range(1, 7)}
    return Q.QuestionBank(COURSE, questions, answers, level_words=BANK.level_words)


@pytest.mark.parametrize("hero, attempt, round, chosen", [
    (31, 1, 0, "G-4"), (31, 2, 0, "G-4"), (31, 1, 7, "G-1"), (32, 1, 0, "G-4"), (1_073_741_823, 1, 0, "G-3")])
def test_the_choice_does_not_change(hero, attempt, round, chosen):
    """People have open questions: another version has to choose the same ones."""
    assert pinned().pick("beginner", hero, attempt=attempt, round=round).id == chosen


@pytest.mark.parametrize("question_id, hero, attempt, options, letter", [
    ("G-1", 31, 1, "c1 a1 d1 b1", "A"), ("G-1", 31, 2, "b1 c1 d1 a1", "B"),
    ("G-1", 32, 1, "d1 b1 a1 c1", "D"), ("G-6", 31, 1, "a6 d6 c6 b6", "C")])
def test_the_order_of_the_options_does_not_change(question_id, hero, attempt, options, letter):
    """An answer given today to a question asked yesterday is read in yesterday's order."""
    bank = pinned()
    shown = bank.shuffle(bank.by_id(question_id), hero, attempt=attempt)
    assert (" ".join(shown.options), shown.right_letter) == (options, letter)


def test_every_part_of_the_seed_changes_the_choice():
    bank, other = many(12), many(12)
    other.course = "kite_making"
    words = Q.QuestionBank(COURSE, bank.questions, {}, level_words={"beginner": "other"})
    heroes = range(1, 60)

    def chosen(a_bank, **how):
        return [a_bank.pick("beginner", hero, **how).id for hero in heroes]

    base = chosen(bank)
    assert base == chosen(many(12)) and len(set(base)) == 12
    for changed in (chosen(other), chosen(words), chosen(bank, attempt=2), chosen(bank, round=20)):
        assert changed != base


def test_a_question_about_what_was_done_is_preferred():
    bank = many()
    for hero in range(1, 20):
        assert bank.pick("beginner", hero, done_items=["STEP  2", "", "step 5"]).id in {"G-2", "G-5"}
        assert bank.pick("beginner", hero, done_items=["step 99"]) == bank.pick("beginner", hero)


def test_what_was_asked_is_avoided_while_something_else_is_left():
    bank = many()
    for hero in range(1, 20):
        done = ["step 1", "step 2"]
        assert bank.pick("beginner", hero, done_items=done, avoid_ids=["G-1"]).id == "G-2"
        # The items are all used: the choice is any other of the level, and none that was asked.
        wider = bank.pick("beginner", hero, done_items=done, avoid_ids=["G-1", "G-2"]).id
        assert wider in {"G-3", "G-4", "G-5", "G-6"}
        # Nothing is left: one that was asked comes back, and it is still about the items.
        assert bank.pick("beginner", hero, done_items=done,
                         avoid_ids=[q.id for q in bank.questions]).id in {"G-1", "G-2"}
        last = bank.pick("beginner", hero)
        assert bank.pick("beginner", hero, avoid_statement=last.statement) != last
    one = many(1)
    assert one.pick("beginner", 31, avoid_statement="What is G-1?").id == "G-1"


def test_a_level_without_questions_has_none_to_ask():
    assert many().pick("senior", 31) is None and many().pick("other", 31) is None


def test_the_right_letter_follows_its_option_in_every_order():
    bank, orders = many(4), set()
    for asked in bank.questions:
        for hero in range(1, 200):
            shown = bank.shuffle(asked, hero)
            place = Q.LETTERS.index(shown.right_letter)
            assert shown.options[place].startswith("@@RIGHT@@") and sorted(shown.options) == sorted(asked.options)
            orders.add(tuple(asked.options.index(option) for option in shown.options))
    assert orders == set(permutations(range(4)))


def test_who_says_no_attempt_and_no_round_is_in_the_first():
    bank = pinned()
    for hero in range(1, 30):
        asked = bank.pick("beginner", hero)
        assert asked == bank.pick("beginner", hero, attempt=1, round=0)
        assert bank.shuffle(asked, hero) == bank.shuffle(asked, hero, attempt=1)


def test_a_question_without_its_answer_is_not_shown_and_not_explained():
    whole = pinned()
    asked = whole.questions[0]
    no_answer = Q.QuestionBank(COURSE, whole.questions, {}, level_words=BANK.level_words)
    no_question = Q.QuestionBank(COURSE, (), {asked.id: Q._Answer("A", None, None)}, level_words=BANK.level_words)
    assert no_answer.skipped == 0
    for bank in (no_answer, no_question):
        assert bank.explain(asked.id) is None
        with pytest.raises(Q.BankUnavailable, match="^unknown_question$"):
            bank.shuffle(asked, 31)


@pytest.mark.parametrize("change", [{"id": "G-9"}, {"options": ("w", "x", "y", "z")}, {"statement": "Another?"}],
                         ids=["unknown", "other_options", "other_statement"])
def test_a_question_of_another_bank_has_no_order_here(change):
    """The same id may be another question in another version of the document."""
    bank = many()
    with pytest.raises(Q.BankUnavailable) as refused:
        bank.shuffle(replace(bank.questions[0], **change), 31)
    assert refused.value.reason == "unknown_question"


@pytest.mark.parametrize("name, value", [
    ("hero", 0), ("hero", -1), ("hero", None), ("hero", "31"), ("hero", True), ("hero", 31.0),
    ("attempt", 0), ("attempt", None), ("attempt", "1"), ("attempt", True), ("round", -1), ("round", None),
    ("round", "0")], ids=str)
def test_whose_question_it_is_must_be_said(name, value):
    bank = many()
    given = {"hero": 31, name: value}
    hero = given.pop("hero")
    with pytest.raises(ValueError, match=f"^{name}$"):
        bank.pick("beginner", hero, **given)
    if name != "round":
        with pytest.raises(ValueError, match=f"^{name}$"):
            bank.shuffle(bank.questions[0], hero, **given)


def test_the_options_as_they_are_read():
    assert Q.options_lines(("a leaf", "a kite", "a knot", "a lamp")) == "A) a leaf\nB) a kite\nC) a knot\nD) a lamp"


# ── the words of the application ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("field, value", [
    ("title", ""), ("title", ":"), ("title", "Example questions"), ("title", " Example questions:"), ("title", None),
    ("title", "Example\nquestions:"),
    ("name_openings", "questions about"), ("name_openings", ("",)),
    ("sections", {}), ("sections", {"Attic": "other"}), ("sections", {" ": "mid"}),
    ("sections", {"Attic": "mid", "áttic": "senior"}), ("sections", None),
    ("sections", ["Attic"]), ("sections", {7: "mid"}), ("level_words", {**BANK.level_words, "mid": 7}),
    ("level_words", {"beginner": "ember"}), ("level_words", {**BANK.level_words, "mid": " "}), ("level_words", None),
    ("id_letters", {**BANK.id_letters, "mid": "AA"}), ("id_letters", {**BANK.id_letters, "mid": ""}),
    ("id_letters", {"beginner": "G"}),
    ("steps", ""), ("steps", ()), ("steps", "Steps:"), ("steps", "Course"), ("steps", ("Step", "Because")),
    ("extras", "Steps"), ("extras", None), ("extras", ["Extras"]), ("extras", " Extras")], ids=repr)
def test_a_grammar_that_reads_two_ways_is_refused(field, value):
    with pytest.raises(ValueError, match=f"^{field}$"):
        replace(BANK, **{field: value})


@pytest.mark.parametrize("field, value", [
    ("course", ""), ("course", 7), ("course", ("Course", 7)), ("question", "Course"), ("answer", "Course"),
    ("answer", "An\nswer"), ("material", "Course"), ("why", ("Why", "Why")), ("max_material", 0), ("max_material", True),
    ("max_material", None), ("max_material", 40.0), ("text_after_answer", "yes"), ("text_after_answer", 1),
    ("text_after_answer", 0), ("text_after_answer", None)], ids=repr)
def test_the_lines_of_a_question_are_refused_the_same_way(field, value):
    with pytest.raises(ValueError, match=f"^{field}$"):
        replace(LINES, **{field: value})


def test_a_grammar_is_written_by_name_and_its_mark_may_be_one_letter():
    with pytest.raises(TypeError):
        Q.QuestionLines("Course", "Question", "Answer", "Why", "Reading", 40)
    assert Q.is_bank_title("Q: tea", grammar=replace(BANK, title="Q:"))


@pytest.mark.parametrize("title, marked", [
    (TITLE, True), ("Example questions:", True), ("example questions: tea", False), (" Example questions: tea", False),
    ("Example exam: tea", False), ("", False), (None, False), (7, False)], ids=repr)
def test_the_title_of_a_bank(title, marked):
    assert Q.is_bank_title(title, grammar=BANK) is marked


@pytest.mark.parametrize("rest, name", [
    (" questions about tea", "tea"), ("QUESTIONS   On  the kite", "the kite"), (" Knots ", "Knots"), ("", None),
    ("   ", None), (" questions about", "questions about"), (" questionson tea", "questionson tea"),
    (" questions about questions about tea", "questions about tea"), (" some questions about tea",
                                                                      "some questions about tea")], ids=repr)
async def test_a_person_reads_the_name_of_the_course_alone(rest, name):
    assert BANK.shown_name(BANK.title + rest) == name
    banks = await load(Shelf((document(BANK.title + rest), bank_text(question("G-1")))))
    assert banks.for_course(COURSE).display_name == (name or COURSE)


def test_a_grammar_without_openings_keeps_the_whole_name():
    assert replace(BANK, name_openings=()).shown_name(TITLE) == "questions about tea"


# ── the loader ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_banks_of_a_persona_are_read_from_the_version_that_is_served():
    kites = bank_text(question("G-1"), BROKEN["no_answer"], course="kite_making")
    store = Shelf((document(TITLE), b"\xef\xbb\xbf" + bank_text(question("G-1")).replace("\n", "\r\n").encode()),
                  (document("Handbook", id="d2"), "Course: knots"),
                  (document("Example questions: kites", id="d3", version=1), kites))
    events = Heard()
    banks = await load(store, events=events)
    assert banks.courses == (COURSE, "kite_making") and banks.for_course("knots") is None
    assert (banks.for_course(COURSE).display_name, banks.for_course("kite_making").display_name) == ("tea", "kites")
    assert store.asked == [("scope-1:tutor",), ("scope-1:tutor", "d1", 3), ("scope-1:tutor", "d3", 1)]
    whose = {"scope": "scope-1", "persona": "tutor"}
    assert events == [(Q.BANK_READ, {**whose, "course": COURSE, "questions": 1, "skipped": 0}),
                      (Q.BANK_READ, {**whose, "course": "kite_making", "questions": 1, "skipped": 1})]


async def test_bytes_that_are_not_text_do_not_stop_a_bank():
    text = bank_text(question("G-1")).encode().replace(b"What", b"Wh\xfft")
    assert (await load(Shelf((document(TITLE), text)))).for_course(COURSE).by_id("G-1").statement == "Wh\ufffdt is G-1?"


OPEN = [("VISITOR",), ("TEAM", "ROOM"), ["ROOM"], {"ROOM"}, ("visitor",), (" ROOM ",), ("RÓOM",), ("ROOM#7",),
        ("VISITOR@tutor",), ("TEAM", "ROOM_7"), ("TEAM", ""), ("TEAM", None), ("TEAM", 7), "TEAM", b"TEAM", None, 7]


@pytest.mark.parametrize("profiles", OPEN, ids=repr)
async def test_a_document_the_asked_may_open_is_refused_even_when_it_is_in_the_cache(profiles):
    store, cache, events = Shelf((document(TITLE), bank_text(question("G-1")))), Q.BankCache(), Heard()
    assert (await load(store, cache=cache)).courses == (COURSE,)
    store.documents[0].profiles = profiles
    assert (await load(store, cache=cache, events=events)).courses == ()
    assert events == [(Q.BANK_REFUSED, {"scope": "scope-1", "persona": "tutor", "reason": "open_profile",
                                        "line": 0})]


async def test_a_document_that_does_not_say_who_reads_it_is_refused():
    silent = SimpleNamespace(id="d1", title=TITLE, active=SimpleNamespace(version=3))
    assert (await load(Shelf((silent, bank_text(question("G-1")))))).courses == ()


@pytest.mark.parametrize("profiles", [(), ("TEAM",), ["TEAM", "MANAGER"], frozenset({"TEAM"}), ("ROOMMATE",),
                                      ("NO ROOM",)], ids=repr)
async def test_a_document_only_others_open_is_read(profiles):
    store = Shelf((document(TITLE, profiles=profiles), bank_text(question("G-1"))))
    assert (await load(store)).courses == (COURSE,)


@pytest.mark.parametrize("doc, text, reason", [
    (SimpleNamespace(id="d1", title=TITLE, profiles=(), active=None), "", "no_served_version"),
    (document(TITLE, version=None), "", "no_served_version"), (document(TITLE, version="3"), "", "no_served_version"),
    (document(TITLE), "## Roof\n", "no_course"),
    (document(TITLE), bank_text(question("G-1"), course="Ana, room 7"), "bad_course"),
    (document(TITLE), bank_text(question("G-1"), course="c" * 65), "bad_course"),
    (document(TITLE), bank_text(question("G-1"), course="liga"), "bad_course"),
    (document(TITLE), bank_text(question("G-1"), course="_exit"), "bad_course")],
    ids=["not_served", "no_version", "a_version_that_is_no_number", "no_course", "a_name", "too_long",
         "the_leagues_own_word", "the_last_exams_word"])
async def test_a_document_that_cannot_be_used_is_told_and_left_out(doc, text, reason):
    events, other = Heard(), (document("Example questions: kites", id="d2"),
                              bank_text(question("G-1"), course="kite_making"))
    banks = await load(Shelf((doc, text), other), events=events, cache=Q.BankCache())
    assert banks.courses == ("kite_making",)
    assert [fields["reason"] for fields in events.of(Q.BANK_REFUSED)] == [reason] and reason in Q.BANK_REASONS
    assert "Ana" not in repr(events)


async def test_the_second_document_of_a_course_is_refused():
    events = Heard()
    store = Shelf((document(TITLE), bank_text(question("G-1"))), (document(TITLE, id="d2"), bank_text(question("G-2"))))
    for cache in (None, cache := Q.BankCache(), cache):
        events.clear()
        banks = await load(store, events=events, cache=cache)
        assert [q.id for q in banks.for_course(COURSE).questions] == ["G-1"]
        assert [fields["reason"] for fields in events.of(Q.BANK_REFUSED)] == ["repeated_course"]
    assert events.of(Q.BANK_READ) == []      # the last one was all in the cache


class Lost(Exception):
    """A store's own error, with its address."""


@pytest.mark.parametrize("op, answer, error", [
    ("list_documents", Lost("db://user:pass@host"), "Lost"), ("list_documents", None, "TypeError"),
    ("get_original", Lost("db://user:pass@host"), "Lost"), ("get_original", None, "NoBytes"),
    ("get_original", "text", "NoBytes")], ids=["list_lost", "list_none", "bytes_lost", "bytes_none", "bytes_text"])
async def test_a_read_that_fails_is_not_an_empty_shelf(op, answer, error):
    events, cache = Heard(), Q.BankCache()
    store = Shelf((document(TITLE), bank_text(question("G-1"))), **{op: answer})
    with pytest.raises(Q.BankUnavailable) as failed:
        await load(store, events=events, cache=cache)
    assert events == [(Q.BANK_FAILED, {"scope": "scope-1", "persona": "tutor", "op": op, "error": error})]
    assert (failed.value.reason, failed.value.args) == (op, (op,))
    assert failed.value.__cause__ is None and failed.value.__context__ is None
    store.broken.clear()                     # nothing of the failure was kept
    assert (await load(store, cache=cache)).courses == (COURSE,)


async def test_a_task_that_is_cancelled_is_cancelled():
    store = Shelf((document(TITLE), ""), get_original=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await load(store)


@pytest.mark.parametrize("name, given", [
    ("scope", {"scope": ""}), ("scope", {"scope": "  "}), ("scope", {"scope": None}), ("persona", {"persona": ""}),
    ("persona", {"persona": 7}), ("owner_key", {"owner_key": lambda scope, persona: ""}),
    ("owner_key", {"owner_key": lambda scope, persona: None}), ("refused_profiles", {"refused_profiles": ()}),
    ("refused_profiles", {"refused_profiles": "ROOM"}), ("refused_profiles", {"refused_profiles": None}),
    ("refused_profiles", {"refused_profiles": ("ROOM", " ")}), ("refused_profiles", {"refused_profiles": (7,)})],
    ids=range(12))
async def test_a_reader_that_was_not_told_whose_and_from_whom_reads_nothing(name, given):
    store = Shelf((document(TITLE), bank_text(question("G-1"))))
    with pytest.raises(ValueError, match=f"^{name}$"):
        await load(store, **given)
    assert store.asked == []


async def test_a_new_version_takes_the_place_of_the_old_one():
    store, cache = Shelf((document(TITLE), bank_text(question("G-1")))), Q.BankCache()
    first = (await load(store, cache=cache)).for_course(COURSE)
    assert (await load(store, cache=cache)).for_course(COURSE) is first and len(store.asked) == 3
    store.documents[0].active.version = 4
    store.bytes[("d1", 4)] = bank_text(question("G-2")).encode()
    assert [q.id for q in (await load(store, cache=cache)).for_course(COURSE).questions] == ["G-2"]
    assert cache.get("scope-1", "tutor", "d1", 3) is None       # the questions that were withdrawn are gone


async def test_the_cache_of_one_company_is_not_read_by_another():
    cache = Q.BankCache()
    for scope, persona, only in (("scope-1", "tutor", "G-1"), ("scope-2", "tutor", "G-2"), ("scope-1", "guide", "G-3")):
        store = Shelf((document(TITLE), bank_text(question(only))))
        for _again in range(2):
            banks = await load(store, scope, persona, cache=cache)
            assert [q.id for q in banks.for_course(COURSE).questions] == [only]
        assert store.asked[0] == (f"{scope}:{persona}",)


async def test_what_another_reader_kept_is_not_a_bank():
    cache = Q.BankCache()
    cache.put("scope-1", "tutor", "d1", 3, "an exam")
    assert (await load(Shelf((document(TITLE), bank_text(question("G-1")))), cache=cache)).courses == (COURSE,)


async def test_what_is_told_of_a_question_with_two_answers_is_a_count(caplog):
    events, text = Heard(), bank_text(question("G-1"), question("G-2").replace(
        "Answer: C", "Answer: B or @@RIGHT@@\nAnswer: C"))
    with caplog.at_level(0):
        banks = await load(Shelf((document(TITLE), text)), events=events)
    assert banks.for_course(COURSE).right_letter("G-2") is None
    assert events == [(Q.BANK_READ, {"scope": "scope-1", "persona": "tutor", "course": COURSE, "questions": 1,
                                     "skipped": 1})]
    assert caplog.records == []
