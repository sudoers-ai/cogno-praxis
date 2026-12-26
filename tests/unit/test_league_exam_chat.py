"""``league.exam_chat``: an exam from the offer to the result, one message at a time. What a member reads,
what is stored, and what nobody ever reads: the answers. Every course, question, word and number is
invented."""

from __future__ import annotations

import asyncio
import json
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league import exam as rule
from cogno_praxis.league import exam_chat as E
from cogno_praxis.league import path_chat as C
from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.exam import UnreadableSheet
from cogno_praxis.league.exam_chat import ExamAction as Do
from cogno_praxis.league.exam_chat import ExamCommand, ExamPorts, NextOpened, Who
from cogno_praxis.league.exam_document import ExamDocuments
from cogno_praxis.league.grader import Grader, Reading
from cogno_praxis.league.path import PathWords, course_path, open_next
from cogno_praxis.league.records import FINAL_EXAM, STATE_BLOCKED, Exit, Term
from cogno_praxis.league.scan import parse_choice
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken
from tests.unit._league_documents import Heard
from tests.unit._league_doubles import (
    CONTACT,
    HERO,
    OTHER_SCOPE,
    SCOPE,
    ZONE,
    Clock,
    Purse,
    certificate,
    member,
)
from tests.unit._league_exams import (
    CONFIG,
    COURSES,
    Reads,
    Records,
    an_exam,
    compose,
    fence,
    giving,
    the_exams,
    the_final,
)
from tests.unit._league_marker import marker_texts, says

LEVELS = ("beginner", "junior", "mid", "senior")
DATA = {
    "private": {"wa": "+1 555 0100"},
    "entry": {"enabled": True, "discipline": "first_knots", "level": "beginner", "hours": 12,
              "deadline_days": 11},
    "path": {"enabled": True, "done_at": "beginner", "courses": list(COURSES),
             "levels": {level: {"hours": 12, "minutes": 30, "hint_pct": 0} for level in LEVELS}}}
NAMES = {"kites": "Kites", "sundials": "Sundials", "deep_wells": "Deep wells", "lanterns": "Lanterns"}
ALL_THREE = "<together Sundials|Deep wells|Lanterns>"
SPECS = {spec.key: spec for spec in (*C.TEXTS, *E.TEXTS)}
TEXTS = marker_texts([*SPECS.values()])
COMMANDS = {"skip": ExamCommand(Do.SKIP), "final": ExamCommand(Do.EXIT), "do it": ExamCommand(Do.COURSE),
            "start": ExamCommand(Do.START), "now": ExamCommand(Do.NOW), "later": ExamCommand(Do.LATER),
            "go on": ExamCommand(Do.CONTINUE), "grade": ExamCommand(Do.GRADE),
            **{f"skip {course}": ExamCommand(Do.SKIP, course) for course in (*COURSES, "juggling")}}
#: An answer that meets both criteria of an open question, and one that meets the first.
BOTH, HALF = "@@SAID@@ amber and birch", "@@SAID@@ amber"
RULES = says("exam.rules", n="3", minutes_junior="2", minutes_mid="6", minutes_senior="9", course="Sundials",
             pass_mark="60")


async def course_name(course: str) -> str:
    return NAMES[course]


def letter(text: str, spoken: bool) -> "str | None":
    return "B" if spoken and text == "bee" else parse_choice(text)


class Exam:
    """One member in front of the exams of a company, and all the application gives them."""

    def __init__(self, *, exams: "ExamDocuments | None" = None, done: "tuple[str, ...]" = ("kites",),
                 term: "Term | None" = None, reads: "object | None" = None, bound: bool = True,
                 records: "Records | None" = None, chat: "dict | None" = None, hero: int = HERO,
                 clock: "Clock | None" = None, **more: object) -> None:
        self.clock, self.heard, self.hero = clock or Clock(), Heard(), hero
        self.records = records or Records(member(hero), terms={hero: term} if term else None)
        self.tokens = InMemoryTokenStore(max_extras=1, now=self.clock)
        self.documents = exams or the_exams()
        self.asked = 0
        self.model = reads if isinstance(reads, Reads) else Reads()
        reader = Grader(
            backend_for=giving(self.model), compose_for=giving(compose), fence=fence,
            strip_reasoning=str, timeout_s=30.0, on_usage=None, events=self.heard)
        self.ports = ExamPorts(**{
            "config": CONFIG, "members": self.records, "tokens": self.tokens, "exams": self.read_documents,
            "reader": reader, "now": self.clock, "command": COMMANDS.get, "letter": letter,
            "chat": C.PathChat(**{
                "scope": SCOPE, "path": course_path(DATA), "config": DATA, "channel": "whatsapp",
                "course_name": course_name, "texts": TEXTS, "language": "en",
                "words": PathWords(levels={level: level for level in LEVELS}, heads=("ask",), joins=()),
                "asks_code": lambda phrase: True, "term": TermPort(SCOPE, self.records),
                "events": self.heard, **(chat or {})}), **more})
        if bound:
            self.ports = E.bind_exams(self.ports)
        self.who, self.done = Who(CONTACT), list(done)

    async def read_documents(self) -> ExamDocuments:
        self.asked += 1
        if isinstance(self.documents, BaseException):
            raise self.documents
        return self.documents

    async def finish(self, *courses: str) -> None:
        """Each course is delivered whole, and its certificate opens the next one."""
        for course in courses:
            await self.tokens.issue(LeagueToken(
                SCOPE, CREDIT, f"t:{self.hero}:{course}", group="room-a", contact=CONTACT, hero=self.hero,
                course=course, level="beginner", value=45, reason=REASON_WORK, complete=True))
            await self.open_after(course)

    async def open_after(self, course: str) -> None:
        await open_next(self.ports.chat.path, course, tokens=self.tokens, scope=SCOPE, hero=self.hero,
                        contact=CONTACT, today=self.clock.at.date())

    async def says(self, *texts: str, arrival: object = ..., **more) -> "str | None":
        """The answer to the last of ``texts``, each said a second after the one before."""
        await self.finish(*self.done)
        self.done, answer = [], None
        for text in texts:
            self.clock.pass_(seconds=1)
            answer = await E.handle(text, self.who, self.ports,
                                    arrival=self.clock.at if arrival is ... else arrival, **more)
        return answer

    async def offer(self, course: str = "sundials") -> str:
        await self.finish(*self.done)
        self.done = []
        return await E.offer_block(course, self.who, self.ports)

    def sheet(self, course: str = "sundials") -> rule.ExamSheet:
        read = rule.from_json(json.loads(self.records.kept[SCOPE, self.hero, course][1]))
        assert read is not None
        return read

    def right(self, course: str = "sundials") -> str:
        """The letter that is right in the open question. The seed is written out here: what is stored was
        drawn and shown with it, so it never changes."""
        sheet = self.sheet(course)
        exam = self.documents.final if course == FINAL_EXAM else self.documents.for_course(course)
        shown = exam.options_for(sheet.item.id, f"{SCOPE}|{self.hero}|{course}|{sheet.round}|{sheet.used}"
                                                f"|{sheet.items[0].id}")
        return shown.right_letter

    async def takes(self, *answers: str, course: str = "sundials", ask: "str | None" = None) -> "str | None":
        """An attempt, from its rules to its result. ``"right"`` and ``"wrong"`` are letters."""
        text = await self.says(ask or f"skip {course}", "start")
        for n, answer in enumerate(answers):
            if n:
                await self.says("now")
            if answer in ("right", "wrong"):
                right = self.right(course)
                answer = right if answer == "right" else next(x for x in "ABCD" if x != right)
            text = await self.says(answer)
        return text


def the_code(text: str) -> str:
    (code,) = [word.rstrip(">") for word in text.replace("code=", " ").split() if word.startswith("OS-")]
    return code


def code_of(course: str, text: str, level: str = "beginner", day: str = "2031-03-20") -> str:
    return says("path.code", level=f"<level {level}>", course=NAMES[course], deadline=f"<day {day}>",
                code=the_code(text))


# ── the offer, and doing the course ──────────────────────────────────────────────────────────────────

async def test_an_offer_is_stored_before_it_is_made():
    case = Exam()
    assert await case.offer() == says("exam.offer", course="Sundials")
    assert case.sheet().state == rule.OFFERED
    assert case.heard == [("exam_offered", {"scope": SCOPE, "kind": "release"})]


async def test_who_does_the_course_gets_its_code_and_may_still_change_their_mind():
    case = Exam()
    await case.offer()
    code = await case.says("do it")
    assert code == code_of("sundials", code) and await case.says("do it") == code
    assert case.sheet().state == rule.OFFERED
    assert await case.says("skip") == RULES and case.sheet().state == rule.RULES
    assert await case.offer() == ""                       # it is on its way
    assert await case.says("do it") is None               # and no longer what was asked
    # An offer of a course that is not open: there is no code to give, and its exam is not theirs yet.
    case = Exam()
    case.records.put("deep_wells", rule.to_json(rule.ExamSheet(rule.OFFERED)))
    assert await case.says("do it") is None
    assert await case.says("skip") == says("path.needs_certificate", course="Sundials", next="Deep wells")


async def test_the_open_course_is_the_one_skipped_when_none_is_named():
    case = Exam()
    assert await case.says("skip") == RULES
    assert await case.says("go on") == RULES == await case.says("skip")
    assert list(case.records.kept) == [(SCOPE, HERO, "sundials")]


async def test_with_every_level_done_there_is_no_course_left_to_skip():
    case = Exam(done=())
    for level in LEVELS:
        for course in COURSES:
            await case.tokens.issue(LeagueToken(
                SCOPE, CREDIT, f"t:{course}:{level}", group="room-a", contact=CONTACT, hero=HERO,
                course=course, level=level, value=45, reason=REASON_WORK, complete=True))
    for course in COURSES[:-1]:
        await case.open_after(course)
    assert await case.says("skip") is None and case.asked == 0


LEFT = Exit("asked", "2031-01-01T00:00:00+00:00", "done")
OUT = Term(round=1, out_at="2031-03-01T09:00:00+00:00")


@pytest.mark.parametrize("more, course", [
    ({"config": replace(CONFIG, release=False)}, "sundials"),
    ({"config": replace(CONFIG, exit=False), "done": COURSES}, FINAL_EXAM),
    ({"exams": ExamDocuments()}, "sundials"),
    ({"exams": ExamDocuments({"sundials": an_exam(each=1)})}, "sundials"),
    ({"exams": ExamDocuments({"kites": an_exam("kites")}), "done": ()}, "kites"),
    ({}, "juggling"),
    ({"done": ("kites", "sundials")}, "sundials"),
    ({"done": COURSES[:3]}, FINAL_EXAM),
    ({"done": COURSES, "exams": ExamDocuments({}, None)}, FINAL_EXAM),
    ({"done": COURSES, "exams": ExamDocuments({}, the_final(courses=COURSES[:3]))}, FINAL_EXAM),
    ({"term": OUT}, "sundials"),
    ({"records": Records()}, "sundials"),
    ({"records": Records(member(state=STATE_BLOCKED))}, "sundials"),
    ({"records": Records(member(exit=LEFT))}, "sundials"),
], ids=["release_off", "final_off", "no_document", "not_whole", "first_course", "off_the_path", "finished",
        "courses_missing", "no_final", "final_of_other_courses", "out", "nobody", "not_active", "left"])
async def test_nothing_is_offered_when_there_is_no_exam_for_them(more, course):
    case = Exam(**more)
    assert await case.offer(course) == "" and case.records.kept == {} and case.heard == []


async def test_a_member_who_waits_is_not_offered_the_exam():
    case = Exam()
    await case.takes("wrong", "no", "no")
    told = len(case.heard)
    assert case.sheet().state == rule.FAILED and await case.offer() == "" and len(case.heard) == told
    case.clock.pass_(hours=10)
    assert await case.offer() == says("exam.offer", course="Sundials")
    assert case.sheet().used == 1 and await case.offer() == says("exam.offer", course="Sundials")


async def test_an_offer_that_cannot_be_stored_is_not_made():
    case = Exam()
    case.records.broken.add("save_exam")
    assert await case.offer() == ""
    assert case.heard == [("exam_chat_failed", {"scope": SCOPE, "error": "RuntimeError"})]


async def test_the_offer_goes_under_the_first_code_of_a_course():
    case = Exam()
    await case.finish("kites")
    text = await C.course_opened(
        case.ports.chat, course="kites", hero=HERO, private=True, members=case.records, economy=None,
        tokens=case.tokens, contact=CONTACT, today=case.clock.at.date())
    assert text == code_of("sundials", text) + "\n\n" + says("exam.offer", course="Sundials")


# ── a whole exam ─────────────────────────────────────────────────────────────────────────────────────

async def test_an_exam_that_is_passed_from_the_rules_to_the_next_course():
    case = Exam()
    assert await case.says("skip sundials") == RULES
    first = await case.says("start")
    sheet, exam = case.sheet(), case.documents.for_course("sundials")
    question = exam.by_id(sheet.item.id)
    shown = first.partition("options=")[2].partition(" question=")[0].splitlines()
    assert [line[:3] for line in shown] == ["A) ", "B) ", "C) ", "D) "]
    assert {line[3:] for line in shown} == set(question.options)
    assert first == says("exam.question_choice", i="1", n="3", level="<level junior>", minutes="2",
                         question=question.statement, options="\n".join(shown))
    assert await case.says(case.right()) == says("exam.between")
    second = await case.says("now")
    assert second == says("exam.question_open", i="2", n="3", level="<level mid>", minutes="6",
                          question=exam.by_id(case.sheet().item.id).statement)
    assert await case.says(BOTH) == says("exam.between")
    assert (await case.says("now")).startswith("<exam.question_open i=3 level=<level senior> minutes=9 n=3")
    result = await case.says(BOTH, spoken=True)
    assert result == (says("exam.passed", score="100", course="Sundials", next="Deep wells")
                      + "\n\n" + code_of("deep_wells", result)
                      + "\n\n" + says("exam.offer", course="Deep wells"))
    graded = case.sheet()
    assert (graded.state, graded.score, graded.used) == (rule.PASSED, 100, 1)
    at = {"scope": SCOPE}
    assert case.heard == [
        ("exam_question", {**at, "kind": "release", "level": "junior", "mode": "choice"}),
        ("exam_answered", {**at, "level": "junior", "via": "text", "late": False}),
        ("exam_question", {**at, "kind": "release", "level": "mid", "mode": "open"}),
        ("exam_answered", {**at, "level": "mid", "via": "text", "late": False}),
        ("exam_question", {**at, "kind": "release", "level": "senior", "mode": "open"}),
        ("exam_answered", {**at, "level": "senior", "via": "audio", "late": False}),
        ("exam_read", {**at, "asked": 2, "read": 2}),
        ("exam_graded", {**at, "kind": "release", "result": "passed", "attempt": 1}),
        ("exam_offered", {**at, "kind": "release"}),
        ("path_opened", {**at, "by": "exam", "where": "private", "level": "beginner"})]


async def test_a_result_asked_again_is_the_same_and_counts_once():
    case = Exam()
    first = await case.takes("right", BOTH, BOTH)
    kept, asked = dict(case.records.kept), len(case.model.asked)
    again = await case.says("skip sundials")
    assert again.partition("\n\n")[0] == first.partition("\n\n")[0] and the_code(again) == the_code(first)
    assert case.records.kept[SCOPE, HERO, "sundials"] == kept[SCOPE, HERO, "sundials"]
    assert len(case.model.asked) == asked and case.sheet().used == 1
    assert await case.says("grade") is None


async def test_an_exam_that_is_failed_says_what_to_study_and_when_to_come_back():
    case = Exam(clock=Clock(hour=23, minute=50))
    text = await case.takes("wrong", BOTH, HALF)
    exam, sheet = case.documents.for_course("sundials"), case.sheet()
    junior, _mid, senior = (exam.by_id(item.id) for item in sheet.items)
    items = "\n".join(says("exam.failed_item", level=f"<level {one.level}>", topic=one.subject,
                           material=one.material) for one in (junior, senior))
    opens = sheet.closed_at + timedelta(hours=10)
    when = f"<moment {(opens + timedelta(seconds=59)).astimezone(ZONE).isoformat()}>"
    assert text == says("exam.failed", course="Sundials", score="54", pass_mark="60", items=items, when=when)
    assert when.startswith("<moment 2031-03-10T09:5") and "+05:30" in when      # the day of the company
    # Until then it is not opened again, and the attempt is spent once.
    case.clock.at = opens.astimezone(ZONE) - timedelta(seconds=2)
    assert await case.says("skip sundials") == says("exam.too_early", when=when)
    assert await case.says("skip sundials") == RULES and case.sheet().used == 1


async def test_no_question_comes_back_in_a_round_and_the_long_rest_begins_another():
    case = Exam()
    await case.takes("wrong", "no", "no")
    first = case.sheet()
    case.clock.pass_(hours=11)
    await case.takes("wrong", "no", "no")
    second = case.sheet()
    assert second.used == 2 and not {i.id for i in first.items} & {i.id for i in second.items}
    assert second.seen == second.round_seen == tuple(i.id for i in (*first.items, *second.items))
    case.clock.pass_(hours=11)
    assert (await case.says("skip sundials")).startswith("<exam.too_early")
    case.clock.pass_(days=5)
    await case.takes("wrong", "no", "no")
    third = case.sheet()
    assert (third.round, third.used) == (1, 1) and third.items == first.items       # the oldest ones first


async def test_a_question_the_first_hero_of_all_has_seen_waits_its_turn_too():
    exam = an_exam()
    for hero in (1, 2):
        for old in exam.questions[:2]:
            case = Exam(hero=hero)
            case.records.put("sundials", rule.to_json(rule.ExamSheet(rule.RULES, seen=(old.id,))), hero=hero)
            await case.says("start")
            assert case.sheet().item.id != old.id and case.sheet().seen[0] == old.id
            case.records.put("sundials", rule.to_json(
                rule.ExamSheet(rule.RULES, used=1, seen=(old.id,), round_seen=(old.id,))), hero=hero)
            await case.says("start")
            assert case.sheet().item.id != old.id and case.sheet().round_seen[0] == old.id


async def test_the_draw_and_the_order_of_the_options_are_those_of_one_attempt():
    asked, exam = [], an_exam()

    class Watched:
        def __getattr__(self, name):
            return getattr(exam, name)

        def draw(self, config, **more):
            asked.append(("draw", more["seed"]))
            return exam.draw(config, **more)

        def options_for(self, question_id, seed):
            asked.append(("options", seed))
            return exam.options_for(question_id, seed)

        def is_right(self, question_id, letter, seed):
            asked.append(("right", seed))
            return exam.is_right(question_id, letter, seed)
    case = Exam(exams=ExamDocuments({"sundials": Watched()}))
    case.records.put("sundials", rule.to_json(rule.ExamSheet(rule.RULES, round=2, used=1, seen=("a", "b"))))
    first = await case.says("start")
    assert await case.says("which one is it?") == first          # shown again, in the same order
    await case.says("A")
    began = f"{SCOPE}|{HERO}|sundials|2|1|"
    of_attempt = began + case.sheet().items[0].id
    assert asked == [("draw", began + "2"), ("options", of_attempt), ("options", of_attempt),
                     ("right", of_attempt)]


async def test_what_is_stored_has_the_same_keys_as_always_and_its_times_in_utc():
    case = Exam()
    await case.says("skip sundials", "start", "A", "now", BOTH, "now")
    kept = json.loads(case.records.kept[SCOPE, HERO, "sundials"][1])
    ids = [item["id"] for item in kept["items"]]
    assert kept == {
        "state": "asking", "round": 0, "used": 0, "seen": ids, "round_seen": ids,
        "items": [{"id": ids[0], "level": "junior", "open": False},
                  {"id": ids[1], "level": "mid", "open": True},
                  {"id": ids[2], "level": "senior", "open": True}],
        "answers": [{"met": kept["answers"][0]["met"], "of": 1},
                    {"met": None, "of": 1, "text": BOTH, "spoken": False}],
        "asked_at": case.clock.at.astimezone(timezone.utc).isoformat(), "paused": False, "closed_at": None,
        "passed_at": None, "score": None}
    assert kept["asked_at"] == "2031-03-09T10:00:06+00:00"
    await case.says(BOTH)
    assert json.loads(case.records.kept[SCOPE, HERO, "sundials"][1])["closed_at"].endswith("+00:00")


async def test_a_record_with_its_times_in_another_zone_is_read_all_the_same():
    case = Exam()
    await case.says("skip sundials", "start")
    kept = json.loads(case.records.kept[SCOPE, HERO, "sundials"][1])
    kept["asked_at"] = datetime.fromisoformat(kept["asked_at"]).astimezone(
        timezone(timedelta(hours=-8))).isoformat()
    case.records.put("sundials", kept)
    case.clock.pass_(minutes=2, seconds=18)
    assert await case.says(case.right()) == says("exam.between")


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("seconds, measured, said, met", [
    (120, True, "exam.between", 1), (140, True, "exam.between", 1), (141, True, "exam.time_over", 0),
    (120, False, "exam.between", 1), (121, False, "exam.time_over", 0),
    (1500 + 120, True, "exam.time_over", 0)])
async def test_an_answer_counts_by_when_it_arrived(seconds, measured, said, met):
    case = Exam()
    await case.says("skip sundials", "start")
    right = case.right()
    case.clock.pass_(seconds=seconds - 1)
    arrival = case.clock.at + timedelta(seconds=1) if measured else None
    assert await case.says(right, arrival=arrival) == says(said)
    assert case.sheet().answers[0].met == met
    assert case.heard[-1] == ("exam_answered", {"scope": SCOPE, "level": "junior", "via": "text",
                                                "late": said != "exam.between"})


async def test_a_message_written_before_the_question_is_not_its_answer():
    case = Exam()
    asked = await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    assert await case.says("A", arrival=case.clock.at - timedelta(seconds=1)) == asked
    assert case.records.kept == kept


async def test_long_after_the_question_a_message_is_about_something_else():
    case = Exam()
    await case.says("skip sundials", "start")
    case.clock.pass_(hours=3)
    assert await case.says("good morning") is None
    assert (case.sheet().state, case.sheet().answers[0].met, case.sheet().paused) == (rule.BETWEEN, 0, True)
    assert await case.says("now") is None                 # it is paused, and the word may be about anything
    assert await case.says("later") is None
    assert (await case.says("go on")).startswith("<exam.question_open i=2")
    case.clock.pass_(hours=3)
    assert (await case.says("go on")).startswith("<exam.question_open i=3")      # the same message goes on


async def test_a_time_with_no_zone_is_refused():
    case = Exam()
    await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    text = await case.says("A", arrival=datetime(2031, 3, 9, 10, 0))
    assert text == says("delivery.try_again") and case.records.kept == kept
    assert case.heard[-1] == ("exam_chat_failed", {"scope": SCOPE, "error": "LeagueDataError"})
    case.ports = replace(case.ports, now=lambda: datetime(2031, 3, 9, 10, 0))
    assert await case.says("A", arrival=None) == says("delivery.try_again")


# ── what is an answer ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["", "  ", "I think it is the second", "now", "skip", "grade"])
async def test_what_is_no_letter_shows_the_question_again(text):
    case = Exam()
    asked = await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    assert await case.says(text) == asked and case.records.kept == kept


async def test_an_open_question_takes_any_words_but_a_command():
    case = Exam()
    asked = await case.says("skip sundials", "start", "A", "now")
    assert await case.says("later") == asked == await case.says(" ")
    assert await case.says("B") == says("exam.between")           # a letter is what they answered
    assert case.sheet().answers[1] == rule.Answer(None, text="B")

    def no_letter(text, spoken):
        raise AssertionError("nobody chooses an option here")
    case.ports = replace(case.ports, letter=no_letter)
    await case.says("now")
    await case.says("aloud", spoken=True)
    assert case.heard[-1][0] == "exam_graded" and "RULE spoken=True" in repr(case.model.asked)
    assert "RULE spoken=False" in repr(case.model.asked)


async def test_a_letter_said_aloud_is_read_as_the_application_reads_it():
    case = Exam()
    asked = await case.says("skip sundials", "start")
    assert await case.says("bee") == asked
    assert await case.says("bee", spoken=True) == says("exam.between")
    assert len(case.sheet().answers) == 1


async def test_a_code_of_the_league_is_for_its_own_reader():
    case = Exam(code_prefixes=("PRIZE",))
    await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    for text in (certificate().text, "prize-AB12-CD34", "/start hello", "my BRASAO-AB12"):
        assert await case.says(text) is None
    assert case.records.kept == kept


@pytest.mark.parametrize("text, prefixes, has", [
    ("BRASAO-ABCD-1234", (), True), ("this is afil-ab12", (), True), ("/START welcome", (), True),
    ("please /start", (), False), ("/starting", (), False), ("BRASAO-AB", (), False),
    ("a prize-AB12", (), False), ("a prize-AB12", ("PRIZE",), True), ("surprize-AB12", ("PRIZE",), False),
    ("left join and where", ("PRIZE", "GIFT"), False), ("GIFT-0000", ("PRIZE", "GIFT"), True),
    ("", (), False)])
def test_what_is_a_code(text, prefixes, has):
    assert E.has_code(text, prefixes) is has


async def test_a_message_that_is_not_the_exams_reads_no_document():
    case = Exam()
    for text in ("good morning", "B", "now", "later", "go on", "grade", "start", "do it"):
        assert await case.says(text) is None
    assert case.asked == 0 and case.heard == [] and case.records.kept == {}


# ── between two questions ────────────────────────────────────────────────────────────────────────────

async def test_an_exam_can_be_put_off_and_taken_up_again():
    case = Exam()
    await case.says("skip sundials", "start", "A")
    assert await case.says("later") == says("exam.paused") and case.sheet().paused
    assert await case.says("now") is None and await case.says("later") is None
    writes = len(case.records.saved)
    assert await case.says("skip sundials") == says("exam.paused") and len(case.records.saved) == writes
    case.clock.pass_(days=2)
    assert (await case.says("go on")).startswith("<exam.question_open i=2")
    await case.says("words")
    # Asked for by its name between two questions, it is put off as well.
    assert await case.says("skip sundials") == says("exam.paused") and case.sheet().paused
    assert await case.offer() == ""


# ── what comes before an exam ────────────────────────────────────────────────────────────────────────

async def test_the_course_before_has_to_be_finished_first():
    case = Exam(done=())
    assert await case.says("skip sundials") == says("path.needs_certificate", course="Kites", next="Sundials")
    assert await case.says("skip lanterns") == says("path.needs_certificate", course="Deep wells",
                                                    next="Lanterns")
    assert await case.says("skip kites") == says("exam.no_exam_first_course") == await case.says("skip")
    assert await case.says("final") is None
    assert case.records.kept == {}


@pytest.mark.parametrize("more, text", [
    ({"config": replace(CONFIG, release=False)}, "skip sundials"),
    ({"config": replace(CONFIG, release=False)}, "skip"),
    ({"config": replace(CONFIG, exit=False), "done": COURSES}, "final"),
    ({"exams": ExamDocuments()}, "skip sundials"), ({"exams": ExamDocuments({"sundials": an_exam(each=1)})},
                                                    "skip sundials"),
    ({}, "skip juggling"), ({}, "final"), ({"exams": ExamDocuments(), "done": COURSES}, "final"),
    ({"done": COURSES, "exams": ExamDocuments({}, the_final(courses=COURSES[:3]))}, "final")])
async def test_an_exam_that_does_not_exist_is_an_ordinary_message(more, text):
    case = Exam(**more)
    assert await case.says(text) is None and case.records.kept == {} and case.heard == []


async def test_the_team_begins_an_exam_only_by_its_name():
    case = Exam()
    case.who = Who(CONTACT, from_team=True)
    assert await case.says("skip") is None and case.asked == 0
    assert await case.says("skip sundials") == RULES
    case = Exam()
    await case.offer()
    case.who = Who(CONTACT, from_team=True)
    assert await case.says("skip") == RULES               # it was offered to them, so they know what it is


@pytest.mark.parametrize("text, team, offered, more, said", [
    ("skip", True, False, {}, None), ("skip", True, True, {}, says("term.out")),
    ("skip", False, False, {}, says("term.out")), ("skip sundials", True, False, {}, says("term.out")),
    ("skip", False, False, {"config": replace(CONFIG, release=False)}, None),
    ("skip sundials", False, True, {"config": replace(CONFIG, release=False)}, None),
    ("final", False, False, {"config": replace(CONFIG, exit=False)}, None)])
async def test_who_is_out_is_told_so_only_when_they_ask_for_an_exam(text, team, offered, more, said):
    case = Exam(term=OUT, **more)
    case.who = Who(CONTACT, from_team=team)
    if offered:
        case.records.put("sundials", rule.to_json(rule.ExamSheet(rule.OFFERED)))
    assert await case.says(text) == said


# ── the exam of the whole path ───────────────────────────────────────────────────────────────────────

async def test_the_final_exam_is_offered_when_every_course_is_finished():
    case = Exam(done=COURSES)
    assert await case.offer(FINAL_EXAM) == says("exam.final_offer", n="3")
    assert case.heard == [("exam_offered", {"scope": SCOPE, "kind": "exit"})]
    assert await case.says("do it") is None               # it takes the place of no course
    rules = await case.says("final")
    assert rules == RULES.replace("course=Sundials", f"course={ALL_THREE}")
    assert await case.takes("right", BOTH, BOTH, course=FINAL_EXAM, ask="final") == says(
        "exam.final_passed", score="100")
    assert await case.says("final") == says("exam.final_passed", score="100")
    assert ("exam_graded", {"scope": SCOPE, "kind": "exit", "result": "passed", "attempt": 1}) in case.heard
    sheet = case.sheet(FINAL_EXAM)
    asked = [case.documents.final.by_id(item.id).course for item in sheet.items]
    assert sorted(asked) == sorted(COURSES[1:])


async def test_a_final_exam_that_is_failed_names_no_course():
    case = Exam(done=COURSES)
    text = await case.takes("right", HALF, "no", course=FINAL_EXAM, ask="final")
    assert text.startswith("<exam.final_failed items=<exam.failed_item") and "pass_mark=60 score=29" in text
    assert "Sundials" not in text and await case.says("final") == text == await case.says("final")
    assert case.sheet(FINAL_EXAM).used == 1
    # Offered and with a wait again, because the company made it longer: there is no result to repeat.
    case.records.put(FINAL_EXAM, rule.to_json(replace(case.sheet(FINAL_EXAM), state=rule.OFFERED)))
    assert (await case.says("final")).startswith("<exam.too_early when=<moment ")


async def test_after_the_last_course_comes_the_offer_of_the_final_exam():
    case = Exam(done=COURSES[:3])
    text = await case.takes("right", BOTH, BOTH, course="lanterns")
    assert text == (says("exam.passed_last", score="100", course="Lanterns") + "\n\n"
                    + says("exam.final_offer", n="3"))


# ── two messages at once ─────────────────────────────────────────────────────────────────────────────

async def test_two_answers_that_arrive_together_are_one_answer():
    case = Exam()
    await case.says("skip sundials", "start")
    before, case.records.together = len(case.records.saved), 2
    said = await asyncio.gather(*(E.handle(text, case.who, case.ports, arrival=case.clock.at)
                                  for text in ("A", "B")))
    assert said == [says("exam.between")] * 2
    assert len(case.records.saved) == before + 1 and len(case.sheet().answers) == 1
    assert len(case.heard.of("exam_answered")) == 1


async def test_two_last_answers_that_arrive_together_are_graded_once():
    case = Exam()
    await case.says("skip sundials", "start", "A", "now", BOTH, "now")
    case.records.together = 2
    said = await asyncio.gather(*(E.handle(text, case.who, case.ports, arrival=case.clock.at)
                                  for text in (BOTH, "nothing")))
    assert case.sheet().used == 1 and case.sheet().state in (rule.PASSED, rule.FAILED)
    assert len(case.heard.of("exam_graded")) == 1
    assert len({text.partition("\n\n")[0] for text in said}) == 1          # both read the one result


async def test_an_attempt_that_two_messages_have_graded_is_spent_once():
    case = await ungraded()
    case.records.together = 2
    said = await asyncio.gather(*(E.handle("grade", case.who, case.ports) for _ in range(2)))
    assert case.sheet().used == 1 and len(case.heard.of("exam_graded")) == 2       # one that had no grade
    assert sorted(text is None for text in said) == [False, True]


async def test_one_that_never_gets_to_write_is_told_to_try_again():
    for said, times in (({}, E.WRITE_ATTEMPTS), ({"write_attempts": 1}, 1), ({"write_attempts": 6}, 6)):
        case = Exam(**said)
        tries = []

        async def lost(*what, **more):
            tries.append(what)
            return None
        case.records.save_exam = lost
        assert await case.says("skip sundials") == says("delivery.try_again")
        assert len(tries) == times and case.records.kept == {}
        assert [what for what, _fields in case.heard] == ["exam_chat_failed"]
    for wrong in (0, -1, True, 2.0, None):
        with pytest.raises(ValueError, match="^a message is decided at least once$"):
            Exam(write_attempts=wrong)


async def test_an_answer_whose_question_is_gone_by_then_is_an_ordinary_message():
    case = Exam()
    await case.says("skip sundials", "start")

    async def lost(*what, **more):
        case.records.put("sundials", rule.to_json(rule.ExamSheet(rule.RULES)))
        return None
    case.records.save_exam = lost
    assert await case.says("A") is None


async def test_when_the_other_message_ended_the_exam_this_one_reads_its_result():
    case = Exam()
    await case.takes("wrong", "no", "no")
    failed = rule.to_json(case.sheet())
    case.clock.pass_(hours=11)
    await case.says("skip sundials", "start")

    async def lost(*what, **more):
        case.records.put("sundials", failed)
        case.documents = ExamDocuments()                  # and with the document away it names no subject
        return None
    case.records.save_exam = lost
    text = await case.says("A")
    assert text.startswith("<exam.failed course=Sundials items= pass_mark=60 score=0 when=<moment ")


# ── an attempt without a grade ───────────────────────────────────────────────────────────────────────

async def ungraded() -> Exam:
    """An attempt whose answers nobody could read. The model answers again after it."""
    case = Exam(reads=Reads(ConnectionError("@@SAID@@")))
    text = await case.takes("right", BOTH, BOTH)
    assert text == says("exam.ungraded")
    case.model.instead = None
    return case


async def test_what_nobody_could_read_is_neither_a_pass_nor_a_fail():
    case = await ungraded()
    sheet = case.sheet()
    assert (sheet.state, sheet.score, sheet.used, sheet.closed_at) == (rule.UNGRADED, None, 0, None)
    assert [answer.text for answer in sheet.answers] == [None, BOTH, BOTH]
    assert case.heard[-1] == ("exam_graded", {"scope": SCOPE, "kind": "release", "result": "ungraded",
                                              "attempt": 1})
    assert await case.offer() == ""
    for ask in ("grade", "go on", "skip sundials"):
        again = await ungraded()
        assert (await again.says(ask)).startswith("<exam.passed course=Sundials next=Deep wells score=100>")
        assert again.sheet().used == 1


async def test_an_attempt_nobody_can_read_goes_to_the_model_a_few_times_and_is_then_reported():
    case = Exam(reads=Reads("I would rather say it in words."))
    assert await case.takes("right", BOTH, BOTH) == says("exam.ungraded")
    calls = len(case.model.asked)                          # one for each of the open answers
    assert calls == 2 and case.heard.of("exam_given_up") == []
    for _ in range(12):
        assert await case.says("grade") == says("exam.ungraded")
    assert len(case.model.asked) == E.MAX_READINGS * calls == 10
    assert case.heard.of("exam_given_up") == [
        {"scope": SCOPE, "kind": "release", "attempt": 1, "n": E.MAX_READINGS}]
    sheet = case.sheet()
    assert (sheet.state, sheet.used, sheet.unread) == (rule.UNGRADED, 0, E.MAX_READINGS)
    assert [answer.text for answer in sheet.answers] == [None, BOTH, BOTH]        # for a person to read
    # A person who put it right gives the attempt its readings back.
    case.model.instead = None
    case.records.put("sundials", rule.to_json(replace(sheet, unread=0)))
    assert (await case.says("grade")).startswith("<exam.passed course=Sundials")
    assert case.sheet().unread == 0


async def test_how_many_times_an_attempt_is_read_is_the_application_s_to_say():
    for tries in (1, 3):
        case = Exam(reads=Reads("no"), max_readings=tries)
        await case.takes("right", BOTH, BOTH)
        for _ in range(5):
            await case.says("grade")
        assert len(case.model.asked) == 2 * tries and len(case.heard.of("exam_given_up")) == 1
    for wrong in (0, -1, True, 2.0, None):
        with pytest.raises(ValueError):
            Exam(max_readings=wrong)


async def test_what_was_not_read_is_forgotten_with_the_attempt():
    case = await ungraded()
    assert case.sheet().unread == 1
    whole, case.documents = case.documents, ExamDocuments({"sundials": an_exam("lanterns")})
    assert await case.says("grade") == RULES and case.sheet().unread == 0
    case.documents = whole
    case = await ungraded()
    await case.says("grade")
    assert (case.sheet().state, case.sheet().unread) == (rule.PASSED, 0)


async def test_a_reading_with_half_the_verdicts_leaves_no_grade():
    class Half:
        async def read(self, *, scope, sheet, exam, bill_to):
            return Reading({item.id: (True,) for item in sheet.items}, {item.id: 2 for item in sheet.items})
    case = Exam(reader=Half())
    assert await case.takes("right", BOTH, BOTH) == says("exam.ungraded") and case.sheet().used == 0


async def test_who_pays_goes_to_the_reader_as_it_is():
    heard, bill_to = [], object()

    class Reader:
        async def read(self, **what):
            heard.append(what)
            return Reading()
    case = Exam(reader=Reader())
    case.who = Who(CONTACT, bill_to=bill_to)
    await case.takes("right", BOTH, BOTH)
    ((what),) = heard
    assert what["bill_to"] is bill_to and what["scope"] == SCOPE and set(what) == {
        "scope", "sheet", "exam", "bill_to"}


async def test_a_question_that_left_the_document_closes_the_attempt_and_does_not_spend_it():
    for texts, asked in [(("start",), "A"), (("start", "A"), "now")]:
        case = Exam()
        await case.says("skip sundials", *texts)
        shown, whole = case.sheet().seen, case.documents
        case.documents = ExamDocuments({"sundials": an_exam("lanterns")})      # none of its questions
        assert await case.says(asked) == says("exam.ungraded")
        assert case.heard[-1] == ("exam_graded", {"scope": SCOPE, "kind": "release", "result": "ungraded",
                                                  "attempt": 1})
        assert (case.sheet().state, case.sheet().used) == (rule.UNGRADED, 0)
        # With the document away nothing is decided, and with it back there is another draw.
        case.documents = ExamDocuments()
        assert await case.says("grade") == says("exam.ungraded")
        case.documents = whole
        assert await case.says("grade") == RULES
        assert (case.sheet().state, case.sheet().used, case.sheet().seen) == (rule.RULES, 0, shown)


async def test_an_open_answer_with_no_criteria_left_is_not_graded():
    case = Exam()
    await case.says("skip sundials", "start", "A", "now", BOTH, "now")
    case.documents = ExamDocuments()
    assert await case.says(BOTH) == says("exam.ungraded")
    case = await ungraded()
    kept = dict(case.records.kept)
    case.documents = ExamDocuments()                      # away, and it may come back
    assert await case.says("grade") == says("exam.ungraded") and case.records.kept == kept
    case.documents = ExamDocuments({"sundials": an_exam("lanterns")})
    assert await case.says("grade") == RULES and case.model.asked and case.sheet().used == 0


async def test_an_attempt_left_waiting_for_its_grade_is_graded_when_asked():
    # As it is stored when what followed the last answer never ran.
    for gone in (None, ExamDocuments(), ExamDocuments({"sundials": an_exam("lanterns")})):
        case = await ungraded()
        case.records.put("sundials", rule.to_json(replace(case.sheet(), state=rule.GRADING)))
        if gone is None:
            assert (await case.says("go on")).startswith("<exam.passed course=Sundials")
            continue
        case.documents = gone
        assert await case.says("go on") == says("exam.ungraded")
        assert (case.sheet().state, case.sheet().used) == (rule.UNGRADED, 0)
        assert case.heard[-1] == ("exam_graded", {"scope": SCOPE, "kind": "release", "result": "ungraded",
                                                  "attempt": 1})


async def test_a_question_that_has_no_options_any_more_is_not_shown_with_none():
    case = Exam()
    await case.says("skip sundials", "start", "A")
    kept = json.loads(case.records.kept[SCOPE, HERO, "sundials"][1])
    kept["items"][1]["open"] = False                      # it was one to choose from when it was drawn
    case.records.put("sundials", kept)
    assert await case.says("now") == says("delivery.try_again") and case.sheet().state == rule.BETWEEN
    assert case.heard[-1] == ("exam_chat_failed", {"scope": SCOPE, "error": "LookupError"})


# ── who is out, and who owes ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state, texts", [
    (None, ("skip", "skip sundials", "final")), (rule.OFFERED, ("do it", "skip")),
    (rule.RULES, ("start", "go on")), (rule.BETWEEN, ("now", "go on"))])
async def test_who_is_out_begins_and_resumes_nothing(state, texts):
    case = Exam(term=OUT)
    if state is not None:
        sheet = rule.ExamSheet(state)
        if state == rule.BETWEEN:
            items = tuple(rule.Item(q.id, q.level, q.open) for q in an_exam().questions[::2])
            sheet = replace(sheet, items=items, answers=(rule.Answer(1),))
        case.records.put("sundials", rule.to_json(sheet))
    kept = dict(case.records.kept)
    for text in texts:
        assert await case.says(text) == says("term.out")
    assert case.records.kept == kept


async def test_who_is_out_still_answers_puts_off_and_has_an_exam_graded():
    case = Exam()
    await case.says("skip sundials", "start")
    case.records.terms[SCOPE, HERO] = OUT
    assert await case.says("A") == says("exam.between")
    assert await case.says("later") == says("exam.paused")
    case = await ungraded()
    case.records.terms[SCOPE, HERO] = OUT
    # The pass is theirs, and it opens nothing while they are out.
    before = await case.tokens.of_contact(SCOPE, CONTACT)
    assert await case.says("grade") == says("exam.passed_last", score="100", course="Sundials")
    assert case.sheet().state == rule.PASSED
    assert await case.tokens.of_contact(SCOPE, CONTACT) == before


async def test_a_word_that_moves_nothing_does_not_ask_for_the_deadline():
    case = Exam()
    case.records.broken.add("term_of")
    for text in ("later", "grade", "start", "good morning", "do it"):
        assert await case.says(text) is None
    assert await case.says("skip sundials") == says("delivery.try_again")


async def test_who_owes_a_loan_passes_and_waits():
    purse = Purse()
    await purse.owes(HERO, 30)
    case = Exam(economy=purse)
    assert await case.takes("right", BOTH, BOTH) == says("exam.passed_last", score="100", course="Sundials")
    assert await E.exams_that_count(case.ports, CONTACT, HERO) == frozenset()
    assert await case.says("skip deep_wells") == says("path.needs_certificate", course="Sundials",
                                                      next="Deep wells")
    await purse.owes(HERO, -30)
    assert await E.exams_that_count(case.ports, CONTACT, HERO) == {"sundials"}
    assert case.ports.chat.exams is not None                      # and the path of these ports knows it
    assert await case.ports.chat.exams(CONTACT, HERO) == {"sundials"}
    assert (await case.says("skip sundials")).startswith("<exam.passed course=Sundials next=Deep wells")


async def test_a_book_that_cannot_be_read_does_not_say_they_owe_nothing():
    purse = Purse()
    case = Exam(economy=purse)
    await case.says("skip sundials")
    purse.broken = ConnectionError(CONTACT)
    # Nobody passed anything yet, so there is no debt to ask about.
    assert await E.exams_that_count(case.ports, CONTACT, HERO) == frozenset()
    assert "debt_unreadable" not in repr(case.heard)
    text = await case.takes("right", BOTH, BOTH, ask="go on")
    assert text == says("exam.passed_last", score="100", course="Sundials") + "\n\n" + says("path.try_again")
    assert case.sheet().state == rule.PASSED
    told = [("debt_unreadable", {"scope": SCOPE, "error": "ConnectionError"}),
            ("exam_chat_failed", {"scope": SCOPE, "error": "LeagueDataError"})]
    assert case.heard[-4:] == told * 2                    # the next course, and the offer of the final exam
    with pytest.raises(LeagueDataError):
        await E.exams_that_count(case.ports, CONTACT, HERO)
    assert await case.offer("deep_wells") == ""
    purse.broken = None
    assert (await case.says("skip sundials")).startswith("<exam.passed course=Sundials next=Deep wells")


async def test_the_final_exam_is_not_a_course_that_counts():
    case = Exam(done=COURSES)
    await case.takes("right", BOTH, BOTH, course=FINAL_EXAM, ask="final")
    assert await E.exams_that_count(case.ports, CONTACT, HERO) == frozenset()


# ── the next course ──────────────────────────────────────────────────────────────────────────────────

async def test_a_pass_opens_the_next_course_only_when_it_is_stored():
    case = Exam(bound=False)
    assert await case.takes("right", BOTH, BOTH) == says("exam.passed_last", score="100", course="Sundials")
    for answer, tail in [(None, ""), (RuntimeError(CONTACT), "\n\n" + says("path.try_again"))]:
        case.ports = replace(case.ports, open_next=giving(answer))
        assert await case.says("skip sundials") == says(
            "exam.passed_last", score="100", course="Sundials") + tail
    case.ports = E.bind_exams(replace(case.ports, open_next=giving(NextOpened("Another", "<its code>"))))
    assert await case.says("skip sundials") == says(
        "exam.passed", score="100", course="Sundials", next="Another") + "\n\n<its code>"


async def test_a_course_opens_for_who_passed_the_one_before_it_and_in_their_round():
    case = Exam()
    assert await E.open_next_course(case.ports, "sundials", HERO, CONTACT) is None       # not passed
    await case.takes("right", BOTH, BOTH)
    first = await E.open_next_course(case.ports, "sundials", HERO, CONTACT)
    again = await E.open_next_course(case.ports, "sundials", HERO, CONTACT)
    assert first is not None and again is not None and first.name == "Deep wells"
    assert the_code(first.block) == the_code(again.block) and "OS-" not in repr(first)
    case.records.terms[SCOPE, HERO] = Term(round=2)
    second = await E.open_next_course(case.ports, "sundials", HERO, CONTACT)
    assert second is not None and the_code(second.block) != the_code(first.block)
    case.records.terms[SCOPE, HERO] = OUT
    assert await E.open_next_course(case.ports, "sundials", HERO, CONTACT) is None
    assert await E.open_next_course(case.ports, "lanterns", HERO, CONTACT) is None


async def test_a_pass_in_a_later_round_opens_nothing_in_the_first():
    case = Exam(term=Term(round=2))
    await case.takes("right", BOTH, BOTH)
    rows = await case.tokens.of_contact(SCOPE, CONTACT)
    keys = [row.event_key for row in rows if row.course == "deep_wells"]
    assert len(keys) == 1 and keys[0].endswith("|v2")


async def test_the_code_of_the_course_is_of_the_round_the_member_is_in():
    case = Exam()
    await case.offer()
    first = the_code(await case.says("do it"))
    case.records.terms[SCOPE, HERO] = Term(round=2)
    assert the_code(await case.says("do it")) != first


# ── a letter two doors wait for ──────────────────────────────────────────────────────────────────────

async def test_a_letter_goes_first_to_a_delivery_when_the_exam_does_not_take_it():
    case = Exam()

    async def leaves(text: str = "B", arrival: object = ...) -> bool:
        return await E.leaves_letter(text, case.who, case.ports,
                                     arrival=case.clock.at if arrival is ... else arrival)
    assert await leaves() is False                        # no exam at all: there is nothing to give up
    await case.says("skip sundials", "start")
    assert await leaves() is False and await leaves(arrival=None) is False
    assert await leaves(arrival=case.clock.at - timedelta(seconds=5)) is True
    case.clock.pass_(minutes=2)
    assert await leaves() is False and await leaves(arrival=None) is False
    case.clock.pass_(seconds=1)
    assert await leaves() is False and await leaves(arrival=None) is True
    case.clock.pass_(minutes=3)
    assert await leaves() is True and await leaves("the second") is False
    await case.says("B")
    assert await leaves() is False                        # between two questions
    await case.says("now")
    assert await leaves() is True                         # this one is answered in words


# ── whose exam it is ─────────────────────────────────────────────────────────────────────────────────

async def test_nobody_reads_or_moves_the_exam_of_another_person():
    other = member(HERO + 1, "contact-rui")
    case = Exam(records=Records(member(), other))
    question = await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    rui = Who("contact-rui")
    for text in ("A", "now", "go on", "grade", "start", "do it"):
        assert await E.handle(text, rui, case.ports, arrival=case.clock.at) is None
    assert await E.leaves_letter("A", rui, case.ports, arrival=None) is False
    assert await E.exams_that_count(case.ports, "contact-rui", HERO + 1) == frozenset()
    assert case.records.kept == kept
    # What they are asked is drawn for them, and none of it moves the first one.
    case.hero = HERO + 1
    await case.finish("kites")
    await E.handle("skip sundials", rui, case.ports, arrival=case.clock.at)
    await E.handle("start", rui, case.ports, arrival=case.clock.at)
    assert case.records.kept[SCOPE, HERO, "sundials"] == kept[SCOPE, HERO, "sundials"]
    case.hero = HERO
    assert await case.says("which?") == question


async def test_an_exam_belongs_to_one_company():
    case = Exam(records=Records(member(), member(scope=OTHER_SCOPE)))
    await case.says("skip sundials", "start")
    there = replace(case.ports, chat=replace(case.ports.chat, scope=OTHER_SCOPE, term=None))
    for text in ("A", "now", "grade", "start"):
        assert await E.handle(text, case.who, there, arrival=case.clock.at) is None
    assert set(case.records.kept) == {(SCOPE, HERO, "sundials")}


@pytest.mark.parametrize("found", [
    None, member(state=STATE_BLOCKED), member(scope=OTHER_SCOPE),
    member(exit=LEFT)], ids=["nobody", "not_active", "elsewhere", "left"])
async def test_only_an_active_member_of_the_company_is_answered(found):
    case = Exam()
    await case.says("skip sundials", "start")
    kept = dict(case.records.kept)
    case.records.by_contact = giving(found)
    assert await case.says("A") is None and await case.says("skip sundials") is None
    assert await case.offer() == "" and case.records.kept == kept


# ── what cannot be read ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("record", [None, {}, {"state": "passed"}, "x", [1], rule.to_json(
    replace(rule.ExamSheet(rule.PASSED), items=(rule.Item("a", "mid", True),), answers=(rule.Answer(9, 2),),
            passed_at=datetime(2031, 1, 1, tzinfo=timezone.utc)))],
    ids=["null", "empty", "cut", "text", "list", "more_than_all"])
async def test_a_record_that_cannot_be_read_never_begins_the_exam_again(record):
    case = Exam()
    case.records.put("sundials", record)
    kept = dict(case.records.kept)
    for text in ("skip sundials", "start", "grade"):
        assert await case.says(text) == says("delivery.try_again")
    assert case.heard == [("exam_chat_failed", {"scope": SCOPE, "error": "UnreadableSheet"})] * 3
    with pytest.raises(UnreadableSheet):
        await case.says("good morning")
    assert await case.offer() == "" and case.records.kept == kept


async def test_a_pass_with_no_score_is_not_told_as_one():
    case = Exam()
    await case.takes("right", BOTH, BOTH)
    kept = json.loads(case.records.kept[SCOPE, HERO, "sundials"][1])
    case.records.put("sundials", {**kept, "score": None})
    assert await case.says("skip sundials") == says("delivery.try_again")


@pytest.mark.parametrize("call", ["exams_of_contact", "by_contact"])
async def test_a_store_that_is_down_raises_until_the_message_is_known_to_be_the_exams(call):
    case = Exam()
    await case.says("skip sundials", "start")
    case.records.broken.add(call)
    for text in ("A", "good morning"):
        with pytest.raises(RuntimeError):
            await case.says(text)
    if call == "exams_of_contact":
        assert await case.says("skip") == says("delivery.try_again")


async def test_what_fails_while_a_question_is_open_leaves_the_exam_as_it_was():
    case = Exam()
    await case.says("skip sundials", "start")
    kept, whole = dict(case.records.kept), case.documents
    case.documents = ConnectionError(f"no route for {CONTACT}")
    assert await case.says("A") == says("delivery.try_again") and case.records.kept == kept
    assert case.heard[-1] == ("exam_chat_failed", {"scope": SCOPE, "error": "ConnectionError"})
    case.documents = whole
    assert await case.says("A") == says("exam.between")


async def test_an_exam_that_went_away_after_its_rules_is_not_begun():
    case = Exam()
    await case.says("skip sundials")
    for gone in (ExamDocuments(), ExamDocuments({"sundials": an_exam("sundials", each=1)})):
        case.records.put("sundials", rule.to_json(rule.ExamSheet(
            rule.RULES, round_seen=tuple(q.id for q in an_exam(each=1).questions))))
        case.documents = gone
        assert await case.says("start") == says("delivery.try_again")
        assert case.heard[-1] == ("exam_chat_failed", {"scope": SCOPE, "error": "LookupError"})


# ── nobody reads an answer ───────────────────────────────────────────────────────────────────────────

#: One exam that is passed, whatever the letter was, and one that is failed.
SCRIPT = ("skip sundials", "start", "?", "A", "now", BOTH, "later", "go on", BOTH, "grade", "skip sundials",
          "skip deep_wells", "start", "B", "now", HALF, "now", "no", "skip deep_wells")


async def everything(exams: ExamDocuments, said: "tuple[str, ...]", caplog) -> "tuple[list, str]":
    """All a member reads through a script, and all the rest anybody could see of it."""
    case = Exam(exams=exams)
    read = [await case.says(text) for text in said]
    case.documents = ConnectionError("@@")
    failed = await case.says("skip lanterns")
    return read, repr((failed, case.heard, case.ports, case.who, case.records.saved, caplog.messages,
                       E._Turn("", None, case.who, case.ports, HERO)))


def test_the_two_documents_of_these_tests_ask_the_same_and_answer_otherwise():
    one, other = an_exam(), an_exam(right="D", criterion="@@OTHER@@ says")
    assert one.questions == other.questions
    shown, otherwise = (exam.options_for(one.questions[0].id, "s") for exam in (one, other))
    assert shown.options == otherwise.options and shown.right_letter != otherwise.right_letter


async def test_no_answer_is_in_anything_that_is_read_stored_or_told(caplog):
    caplog.set_level(0)
    read, rest = await everything(the_exams(), SCRIPT, caplog)
    assert "@@CRITERION@@" not in repr(read) + rest and "says amber" not in repr(read) + rest
    assert "exam.passed" in read[8] and "exam.failed" in read[17] and "exam.too_early" in read[18]
    # Until an attempt is graded, what is read is the same whatever the answers are.
    for key in ({"right": "A"}, {"right": "C"}, {"right": "D", "criterion": "@@OTHER@@ says"}):
        other, rest = await everything(the_exams(**key), SCRIPT, caplog)
        assert other[:8] == read[:8] and "@@OTHER@@" not in repr(other) + rest


async def test_an_error_that_quotes_the_answers_is_told_by_its_class_alone(caplog):
    caplog.set_level(0)

    class Reader:
        async def read(self, *, scope, sheet, exam, bill_to):
            raise RuntimeError([exam.criteria(item.id) for item in sheet.items])
    case = Exam(reader=Reader())
    assert await case.takes("right", BOTH, BOTH) == says("delivery.try_again")
    assert case.heard[-1] == ("exam_chat_failed", {"scope": SCOPE, "error": "RuntimeError"})
    assert "@@CRITERION@@" not in repr((case.heard, case.records.saved, caplog.messages))
    assert (case.sheet().state, case.sheet().used) == (rule.GRADING, 0)          # and it can still be graded


async def test_right_and_wrong_read_the_same_until_the_end():
    said = []
    for answer in ("right", "wrong"):
        case = Exam()
        await case.says("skip sundials", "start")
        right = case.right()
        chosen = right if answer == "right" else next(x for x in "ABCD" if x != right)
        said.append([await case.says(text) for text in (chosen, "now", "words", "later")])
        said[-1].append(case.heard.of("exam_answered"))
    assert said[0] == said[1]


async def test_the_model_is_never_asked_about_a_letter():
    case = Exam()
    await case.takes("right", BOTH, HALF)
    asked = [prompt.split("\n")[0] for _system, prompt in case.model.asked]
    exam = case.documents.for_course("sundials")
    assert asked == [exam.by_id(item.id).statement for item in case.sheet().items[1:]]


async def test_what_a_person_wrote_leaves_the_record_with_the_grade_and_is_told_to_nobody():
    case = Exam()
    text = await case.takes("wrong", BOTH, HALF)
    assert "@@SAID@@" not in text + repr(case.heard) + case.records.kept[SCOPE, HERO, "sundials"][1]
    turn = E._Turn("@@SAID@@", None, case.who, case.ports, HERO,
                   sheets={"sundials": (1, rule.ExamSheet("x"))})
    assert "@@SAID@@" not in repr(turn) and CONTACT not in repr(turn) and "ExamSheet" not in repr(turn)


# ── how it is built ──────────────────────────────────────────────────────────────────────────────────

def test_every_text_is_private_and_the_package_has_to_have_them_all():
    own = [spec for spec in E.TEXTS if spec.key.startswith("exam.")]
    assert len(own) == 17 and {spec.audience for spec in own} == {"private"}
    assert not any(spec.editable for spec in own)
    with pytest.raises(PackRefused):
        Exam(chat={"texts": marker_texts([spec for key, spec in SPECS.items() if key != "exam.between"])})


@pytest.mark.parametrize("prefixes", ["PRIZE", ("",), ("PRIZE-",), (7,), ["PRIZE"]])
def test_a_prefix_that_is_not_one_is_refused(prefixes):
    with pytest.raises(ValueError):
        Exam(code_prefixes=prefixes)


@pytest.mark.parametrize("contact", ["", " ", None])
def test_somebody_writes(contact):
    with pytest.raises(LeagueDataError):
        Who(contact)


def test_a_command_is_one_of_the_actions():
    assert [action.value for action in Do] == [
        "skip", "exit", "course", "start", "now", "later", "continue", "grade"]
    with pytest.raises(ValueError):
        ExamCommand("skip")                               # type: ignore[arg-type]


def test_what_a_conversation_is_given_does_not_change():
    case = Exam()
    for record, name in [(case.ports, "config"), (case.who, "contact"), (ExamCommand(Do.NOW), "action"),
                         (NextOpened("a", "b"), "name")]:
        with pytest.raises(FrozenInstanceError):
            setattr(record, name, None)
    assert repr(Who(CONTACT, bill_to="@@")) == "Who(from_team=False)"
    assert repr(case.ports) == (f"ExamPorts(config={CONFIG!r}, chat={case.ports.chat!r}, code_prefixes=(), "
                                f"max_readings={E.MAX_READINGS}, write_attempts={E.WRITE_ATTEMPTS})")
