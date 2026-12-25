"""``league.path``: the configuration read closed, what a request names, the step of a member, and the codes. The
league, its words, its courses, its heroes and its contacts are invented."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from cogno_praxis.league import path as P
from cogno_praxis.league.entry import EntryOpening
from cogno_praxis.league.issuer import ENTRY_GROUP, entry_key, issue_entry
from cogno_praxis.league.entry import policy_from_mapping
from cogno_praxis.league.keys import LEVELS, discipline_token, read_opening_code
from cogno_praxis.league.path import (
    CODE,
    DONE,
    NEEDS_CERTIFICATE,
    NEEDS_DELIVERY,
    PathRequest,
    PathStep,
    PathWords,
    Rate,
    course_path,
    finished_courses,
    next_step,
    open_next,
    read_citation,
    read_request,
    step_code,
)
from cogno_praxis.league.tokens import (
    CREDIT,
    OPENING,
    REASON_QUESTION,
    REASON_WORK,
    InMemoryTokenStore,
    LeagueToken,
    TokenRefused,
)

SCOPE, HERO, CONTACT = "scope-kites", 90_417, "contact-iris"
TODAY = date(2031, 3, 9)
KNOTS, KITES, LAMPS, SAILS = ("trail_first_knots", "trail_kites_from_zero", "trail_lamps_from_zero",
                              "trail_sails_from_zero")
CONFIG = {
    "entry": {"enabled": True, "discipline": KNOTS, "level": "beginner", "hours": 12, "deadline_days": 13},
    "path": {"enabled": True, "done_at": "beginner", "courses": [KNOTS, KITES, LAMPS, SAILS],
             "levels": {"beginner": {"hours": 12, "minutes": 0, "hint_pct": 0},
                        "junior": {"hours": 15, "minutes": 30, "hint_pct": 5},
                        "mid": {"hours": 33, "minutes": 75, "hint_pct": 15},
                        "senior": {"hours": 41, "minutes": 95, "hint_pct": 25}}}}
WORDS = PathWords(
    levels={"novice": "beginner", "junior": "junior", "middle": "mid", "expert": "senior"},
    heads=("code", "voucher"), short_heads={"pass": ("of", "for")},
    joins=("of", "the", "for", "to", "level", "course", "trail", "from"), stays=("new", "again"),
    opening=("opening",), prefix="trail", common=("trail", "from", "zero"),
    subjects=("kites", "lamps", "compass"), tails=("zero",), slips={"kites": ("kytes",)})


def config(**path) -> dict:
    data = copy.deepcopy(CONFIG)
    data["path"].update(path)
    return data


def rates(level: str, **change) -> dict:
    levels = copy.deepcopy(CONFIG["path"]["levels"])
    levels[level].update(change)
    return levels


PATH = course_path(CONFIG)


def done(course: str, level: str, **kw) -> LeagueToken:
    return LeagueToken(**{
        "scope": SCOPE, "kind": CREDIT, "event_key": f"t:{course}:{level}", "group": "group-harbour",
        "contact": CONTACT, "hero": HERO, "course": course, "level": level, "value": 40,
        "reason": REASON_WORK, "complete": True, **kw})


def opened(course: str, hero: int = HERO, round: int = 1, **kw) -> LeagueToken:
    return LeagueToken(**{
        "scope": SCOPE, "kind": OPENING, "event_key": P.path_key(hero, course, "beginner", round),
        "group": ENTRY_GROUP, "contact": CONTACT, "hero": hero, "course": course, "level": "beginner",
        "due_on": "2031-04-18", **kw})


def whole(*courses: str) -> "list[LeagueToken]":
    return [done(course, level) for course in courses for level in LEVELS]


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2031, 3, 9, 15, 30, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def store(cls=InMemoryTokenStore) -> InMemoryTokenStore:
    return cls(max_extras=1, now=Clock())


def who(tokens, **kw) -> dict:
    return {"tokens": tokens, "scope": SCOPE, "hero": HERO, "contact": CONTACT, "today": TODAY, **kw}


# ── the configuration ────────────────────────────────────────────────────────────────────────────────

def test_the_configuration_says_the_order_the_rates_and_the_deadline():
    assert PATH.courses == (KNOTS, KITES, LAMPS, SAILS) and PATH.done_at == "beginner"
    assert PATH.levels == {"beginner": Rate(12, 0, 0), "junior": Rate(15, 30, 5), "mid": Rate(33, 75, 15),
                           "senior": Rate(41, 95, 25)}
    assert PATH.deadline_days == 13 and PATH.entry == EntryOpening(KNOTS, "beginner", 12)
    assert [PATH.after(c) for c in (KNOTS, KITES, LAMPS, SAILS, "other")] == [KITES, LAMPS, SAILS, None, None]
    assert PATH.is_entry(KNOTS, "beginner")
    assert not PATH.is_entry(KNOTS, "junior") and not PATH.is_entry(KITES, "beginner")


def test_the_limits_of_a_rate():
    assert course_path(config(levels=rates("mid", hours=1, minutes=1023, hint_pct=100))) is not None
    assert course_path(config(levels=rates("mid", hours=1023, minutes=0, hint_pct=0))) is not None


CROOKED = {
    "none": None, "list": [], "empty": {}, "no_block": {"path": None}, "block_list": {"path": []},
    "only_on": {"path": {"enabled": True}}, "off": config(enabled=False), "on_text": config(enabled="true"),
    "on_one": config(enabled=1), "no_courses": config(courses=[]), "courses_none": config(courses=None),
    "courses_text": config(courses="kites"), "twice": config(courses=[KNOTS, KNOTS]),
    "course_number": config(courses=[KNOTS, 7]), "course_spaces": config(courses=[KNOTS, "First Knots"]),
    "course_hyphen": config(courses=["first-knots"]), "course_empty": config(courses=[KNOTS, ""]),
    "course_line": config(courses=[KNOTS + "\n"]), "leagues_own": config(courses=[KNOTS, "liga"]),
    "final_exam": config(courses=[KNOTS, "_exit"]), "done_none": config(done_at=None),
    "done_word": config(done_at="novice"), "done_list": config(done_at=["beginner"]),
    "levels_none": config(levels=None), "levels_empty": config(levels={}),
    "level_missing": config(levels={k: v for k, v in CONFIG["path"]["levels"].items() if k != "mid"}),
    "level_more": config(levels={**CONFIG["path"]["levels"], "master": {"hours": 1, "minutes": 0, "hint_pct": 0}}),
    "level_number": config(levels={**CONFIG["path"]["levels"], "mid": 3}),
    "hours_text": config(levels=rates("mid", hours="15:30")), "hours_half": config(levels=rates("mid", hours=15.5)),
    "hours_bool": config(levels=rates("mid", hours=True)), "hours_zero": config(levels=rates("mid", hours=0)),
    "hours_many": config(levels=rates("mid", hours=1024)), "minutes": config(levels=rates("mid", minutes=-1)),
    "minutes_many": config(levels=rates("mid", minutes=1024)), "hint": config(levels=rates("mid", hint_pct=101)),
    "hint_below": config(levels=rates("mid", hint_pct=-1)), "hint_none": config(levels=rates("mid", hint_pct=None)),
}


@pytest.mark.parametrize("data", CROOKED.values(), ids=CROOKED)
def test_a_crooked_configuration_is_no_path(data):
    assert course_path(data) is None


def test_a_path_that_a_reserved_word_switched_off_is_said():
    heard = []

    def read(data):
        heard.clear()
        assert course_path(data, scope="scope-1", events=lambda *event: heard.append(event)) == course_path(data)
        return heard

    assert read(config(courses=[KNOTS, "liga"])) == [
        ("path_reserved", {"scope": "scope-1", "course": "liga", "n": 1})]
    assert read(config(courses=["_exit", KNOTS, "liga", "_exit"])) == [
        ("path_reserved", {"scope": "scope-1", "course": "liga", "n": 1}),
        ("path_reserved", {"scope": "scope-1", "course": "_exit", "n": 2})]
    # a path that is right, one that is off and one that is wrong in another way say nothing
    for quiet in (CONFIG, config(courses=[KNOTS, "liga"], enabled=False), config(courses=[KNOTS, "First Knots"]),
                  config(courses="liga"), None):
        assert read(quiet) == []


# ── what a request names ─────────────────────────────────────────────────────────────────────────────

ALL = PathRequest


@pytest.mark.parametrize("text,request_", [
    (f"I want the opening code of the Junior of {KITES}.", ALL(KITES, "junior")),
    ("I want the CÓDE of the Middle of Lamps from Zero", ALL(LAMPS, "mid")),
    ("the code for First Knots", ALL(KNOTS)), ("send me the code of the expert", ALL(None, "senior")),
    ("where is my opening code of Lamps?", ALL(LAMPS)),
    ("the code again, of the novice of kites", ALL(KITES, "beginner")),
    ("I lost my code, it is the one of kites", ALL()), ("I lost my pass of the junior", ALL(None, "junior")),
    ("a pass, a code of the expert", ALL(None, "senior")),
    ("voucher of the course kites, level novice", ALL(KITES, "beginner")),
    ("the code of the junior of the middle", ALL(None, "junior")), ("the code of kites of lamps", ALL(KITES)),
    ("I want my code", ALL()), ("", ALL()), ("a pass", ALL()), ("the pass junior", ALL()),
    ("I finished the Novice, where is my code?", ALL()), ("I want my code, I finished the Novice", ALL()),
    ("I am a junior of kites and I lost my code", ALL()),
    ("the code of trail_deep_wells", None), ("the code of compass", None), ("the code of compass from zero", None),
    ("the code of the junior of trail_deep_wells", None), (None, None), (7, None), (["code"], None),
], ids=lambda v: v if isinstance(v, str) else "")
def test_what_a_request_names(text, request_):
    assert read_request(text, PATH, WORDS) == request_


@pytest.mark.parametrize("level,word", [(v, k) for k, v in WORDS.levels.items()])
@pytest.mark.parametrize("course,name", [
    (KNOTS, "First Knots"), (KNOTS, "first knots of the Trail"), (KITES, "Kites from Zero"), (KITES, "kites"),
    (LAMPS, LAMPS), (SAILS, "sails")])
def test_every_course_and_level_reads_back(course, name, level, word):
    assert read_request(f"I want the code of the {word.title()} of {name}", PATH, WORDS) == ALL(course, level)


@pytest.mark.parametrize("text,rest,only_league,off_path", [
    ("I want the code of the Junior of kites from zero", "i want the code", True, False),
    ("I want the code of opening of Lamps", "i want the code of opening", True, False),
    ("send the code again, the one of the expert", "send the code again the one of the expert", False, False),
    ("send the code again of the expert", "send the code again", False, False),
    ("send the code of kites of the class", "send the code of the class", False, False),
    ("send the code of the junior to my e-mail", "send the code to my e mail", False, False),
    ("the code of first knots of the trail please", "the code please", True, False),
    ("the code of compass", "the code", False, True), ("the code of trail_deep_wells", "the code", True, True),
    ("the opening code of compass", "the opening code", False, True),
    ("the code of opening of compass", "the code of opening", True, True),
    ("the code of the expert of compass", "the code", True, True),
    ("the code of compass from zero", "the code", False, True),
    ("the code of compass and kites", "the code and kites", False, True),
    ("the code of compass of kites", "the code", False, False),
    ("where is my_code", "where is my code", False, False),
    ("the code of kites from zero of lamps", "the code", True, False),
    ("the code of kites of lamps from zero", "the code", False, False),
    ("the code of trail_lamps_from_zero", "the code", True, False),
    ("the code of zero", "the code of zero", False, False),
    ("the code of the trail opening of lamps", "the code of the trail opening", True, False),
    ("the code opening lamps", "the code opening", True, False),
    ("the code of the junior of the trail opening", "the code opening", False, False),
    ("the code of trail_deep_wells of compass", "the code", True, True),
    ("the code of opening again of lamps", "the code of opening again", True, False),
    ("the code of kites in my_bag", "the code in my bag", False, False),
])
def test_what_is_left_of_the_message(text, rest, only_league, off_path):
    read = read_citation(text, PATH, WORDS)
    assert (read.rest, read.only_league, read.off_path) == (rest, only_league, off_path)
    assert rest not in repr(read)


def test_the_names_of_a_course_come_from_its_id():
    assert P.course_names(PATH.courses, WORDS) == {
        (KNOTS,): KNOTS, ("first", "knots"): KNOTS, (KITES,): KITES, ("kites", "from", "zero"): KITES,
        ("kites",): KITES, (LAMPS,): LAMPS, ("lamps", "from", "zero"): LAMPS, ("lamps",): LAMPS,
        (SAILS,): SAILS, ("sails", "from", "zero"): SAILS, ("sails",): SAILS}


def test_a_name_two_courses_share_names_neither():
    names = P.course_names(["trail_kites", KITES, "from_zero", "trail_junior", "trail", "kites_expert"], WORDS)
    assert names == {("trail_kites",): "trail_kites", (KITES,): KITES, ("kites", "from", "zero"): KITES,
                     ("from_zero",): "from_zero", ("trail_junior",): "trail_junior",
                     ("kites_expert",): "kites_expert", ("kites", "expert"): "kites_expert"}
    path = course_path(config(courses=["trail_kites", KITES]))
    assert read_request("the code of kites from zero", path, WORDS) == ALL(KITES)
    assert read_request("the code of trail_kites", path, WORDS) == ALL("trail_kites")
    assert read_request("the code of kites", path, WORDS) is None


def test_a_course_is_never_named_by_the_words_of_a_level_alone():
    words = PathWords(levels={"junior": "junior"}, heads=("code",), joins=("of",), prefix="trail", common=("trail",))
    assert P.course_names(["trail_junior"], words) == {("trail_junior",): "trail_junior"}


def test_a_league_with_no_prefix_and_no_other_words():
    words = PathWords(levels={"junior": "junior"}, heads=("code",), joins=("of",))
    path = course_path(config(courses=["kites", "deep_wells"]))
    assert read_request("code of deep wells of junior", path, words) == ALL("deep_wells", "junior")
    assert read_request("code of _kites_", path, words) == ALL("kites")
    assert read_citation("code of compass", path, words) == P.Citation(ALL(), "code of compass")


@pytest.mark.parametrize("change", [
    {"levels": {"Júnior": "junior"}}, {"levels": {"novice": "first"}}, {"heads": ("the code",)}, {"heads": "code"},
    {"joins": ("Of",)}, {"short_heads": {"pass": "of"}}, {"short_heads": {"pass": ("of ",)}}, {"stays": ("",)},
    {"prefix": "Trail"}, {"slips": {"kites": ("Kytes",)}}, {"joins": ("of", "code")}, {"stays": ("voucher",)},
    {"opening": ("code",)}, {"subjects": ("wells\n",)},
], ids=lambda change: next(iter(change)))
def test_words_that_would_never_match_are_refused(change):
    with pytest.raises(ValueError):
        replace(WORDS, **change)


@pytest.mark.parametrize("text", ["code " + "again " * 40_000, "code " + "of " * 40_000, "code of " * 20_000],
                         ids=["stays", "joins", "heads"])
def test_a_long_message_is_read_in_time(text):
    started = datetime.now()
    read_citation(text, PATH, WORDS)
    assert datetime.now() - started < timedelta(seconds=5)


def test_a_title_that_resembles_the_path():
    asked = []

    def resembles(word, ways):
        asked.append((word, tuple(ways)))
        return word in ways

    def like(title):
        return P.resembles_path(title, PATH, WORDS, resembles=resembles)

    assert like("deep Kýtes") and like("knots") and not like("deep wells from zero") and not like("")
    assert ("deep", ("kites", "kytes")) in asked and ("knots", ("knots",)) in asked
    assert not {ways[0] for _word, ways in asked} & {"trail", "from", "zero", ""}


# ── the step ─────────────────────────────────────────────────────────────────────────────────────────

def test_the_words_of_a_step():
    assert (CODE, NEEDS_DELIVERY, NEEDS_CERTIFICATE, DONE) == (
        "code", "needs_delivery", "needs_certificate", "done")


def test_the_key_of_the_path_keeps_its_bytes():
    assert P.path_key(90_417, "trail_kites", "beginner") == "trilha|90417|trail_kites|beginner"
    assert P.path_key(7, "kites", "senior", 3) == "trilha|7|kites|senior|v3"


STEPS = {
    "new": ([], [], None, PathStep(CODE, KNOTS, "beginner")),
    "second_level": ([done(KNOTS, "beginner")], [], None, PathStep(CODE, KNOTS, "junior")),
    "third_level": ([done(KNOTS, "beginner"), done(KNOTS, "junior")], [], None, PathStep(CODE, KNOTS, "mid")),
    "course_over": (whole(KNOTS), [], None, PathStep(NEEDS_CERTIFICATE, KNOTS, next=KITES)),
    "next_shut_and_begun_by_the_class": ([*whole(KNOTS), done(KITES, "beginner")], [], None,
                                         PathStep(NEEDS_CERTIFICATE, KNOTS, next=KITES)),
    "next_open": ([done(KNOTS, "beginner")], [opened(KITES)], None, PathStep(CODE, KITES, "beginner")),
    "next_open_in_a_round": ([], [opened(KITES, round=2)], None, PathStep(CODE, KITES, "beginner")),
    "end": (whole(KNOTS, KITES, LAMPS, SAILS), [opened(c) for c in (KITES, LAMPS, SAILS)], None, PathStep(DONE)),
    "left_behind": ([done(KNOTS, "beginner"), *whole(KITES, LAMPS, SAILS)],
                    [opened(c) for c in (KITES, LAMPS, SAILS)], None, PathStep(CODE, KNOTS, "junior")),
    "not_whole": ([done(KNOTS, "beginner", complete=False)], [], None, PathStep(CODE, KNOTS, "beginner")),
    "a_question": ([done(KNOTS, "beginner", reason=REASON_QUESTION)], [], None, PathStep(CODE, KNOTS, "beginner")),
    "not_a_credit": ([done(KNOTS, "beginner", kind=OPENING)], [], None, PathStep(CODE, KNOTS, "beginner")),
    "not_an_opening": ([], [replace(opened(KITES), kind=CREDIT)], None, PathStep(CODE, KNOTS, "beginner")),
    "the_class": ([], [opened(KITES, hero=0)], None, PathStep(CODE, KNOTS, "beginner")),
    "another_key": ([], [opened(KITES, event_key="trilha|90417|trail_kites_from_zero|junior")], None,
                    PathStep(CODE, KNOTS, "beginner")),
    "another_hero": ([], [opened(KITES, hero=5)], None, PathStep(CODE, KNOTS, "beginner")),
    "another_hero_in_the_row": ([], [replace(opened(KITES), hero=5)], None, PathStep(CODE, KNOTS, "beginner")),
    "level": ([done(KNOTS, "beginner")], [], ALL(None, "junior"), PathStep(CODE, KNOTS, "junior")),
    "level_missing": ([], [], ALL(None, "junior"), PathStep(NEEDS_DELIVERY, KNOTS, "junior", "beginner")),
    "level_before": ([done(KNOTS, "beginner")], [opened(KITES)], ALL(None, "junior"),
                     PathStep(CODE, KNOTS, "junior")),
    "level_done": (whole(KNOTS), [opened(KITES)], ALL(None, "junior"), PathStep(CODE, KNOTS, "junior")),
    "level_new_first": ([*whole(KNOTS), done(KITES, "beginner")], [opened(KITES), opened(LAMPS)],
                        ALL(None, "junior"), PathStep(CODE, KITES, "junior")),
    "level_not_done_before_a_done_one": (
        [done(KNOTS, "beginner"), done(KITES, "beginner"), done(KITES, "junior")], [opened(KITES)],
        ALL(None, "junior"), PathStep(CODE, KNOTS, "junior")),
    "level_last_course": ([done(KNOTS, "beginner")], [opened(KITES)], ALL(None, "mid"),
                          PathStep(NEEDS_DELIVERY, KITES, "mid", "junior")),
    "course": ([done(KNOTS, "beginner")], [opened(KITES)], ALL(KNOTS), PathStep(CODE, KNOTS, "junior")),
    "course_shut": ([done(KNOTS, "beginner")], [], ALL(KITES), PathStep(NEEDS_CERTIFICATE, KNOTS, next=KITES)),
    "course_far": ([done(KNOTS, "beginner")], [], ALL(LAMPS), PathStep(NEEDS_CERTIFICATE, KITES, next=LAMPS)),
    "course_done": (whole(KNOTS), [opened(KITES)], ALL(KNOTS), PathStep(CODE, KITES, "beginner")),
    "both": ([done(KITES, "beginner")], [opened(KITES)], ALL(KITES, "junior"), PathStep(CODE, KITES, "junior")),
    "both_shut": ([], [], ALL(KITES, "junior"), PathStep(NEEDS_CERTIFICATE, KNOTS, next=KITES)),
    "both_missing": ([], [opened(KITES)], ALL(KITES, "junior"), PathStep(NEEDS_DELIVERY, KITES, "junior", "beginner")),
    "both_done": ([done(KNOTS, "beginner")], [opened(KITES)], ALL(KNOTS, "beginner"),
                  PathStep(CODE, KNOTS, "beginner")),
    "by_the_class": ([done(KITES, "beginner")], [], ALL(KITES, "junior"), PathStep(CODE, KITES, "junior")),
}


@pytest.mark.parametrize("credits,openings,request_,step", STEPS.values(), ids=STEPS)
def test_the_step(credits, openings, request_, step):
    assert next_step(PATH, credits, openings, request_, hero=HERO) == step


def test_the_openings_of_another_hero_on_the_same_contact_open_nothing():
    openings = [opened(KITES, hero=5), opened(LAMPS, hero=5)]
    assert next_step(PATH, [], openings, hero=5).course == LAMPS
    assert next_step(PATH, [], openings, hero=HERO) == PathStep(CODE, KNOTS, "beginner")


def test_a_course_off_the_path_has_no_step():
    credits = [done("trail_deep_wells", "beginner")]
    for request_ in (ALL("trail_deep_wells"), ALL("trail_deep_wells", "junior")):
        with pytest.raises(ValueError):
            next_step(PATH, credits, [], request_, hero=HERO)


def test_a_course_is_finished_by_its_delivery_or_by_its_exam():
    credits = [done(KNOTS, "beginner"), done(KITES, "junior"), done(LAMPS, "beginner", complete=False),
               done(SAILS, "beginner", reason=REASON_QUESTION)]
    assert finished_courses(PATH, credits) == {KNOTS}
    assert finished_courses(PATH, credits, {KITES, "other"}) == {KNOTS, KITES}
    assert finished_courses(course_path(config(done_at="junior")), credits) == {KITES}


@pytest.mark.parametrize("request_,exams,course,level", [
    (None, {KITES}, LAMPS, "beginner"), (None, {KITES, LAMPS}, SAILS, "beginner"),
    (ALL(KITES, "beginner"), {KITES}, KITES, "beginner"), (ALL(KITES), {KITES}, KITES, "beginner"),
    (ALL(LAMPS), {KITES}, LAMPS, "beginner"), (ALL(None, "beginner"), {LAMPS}, SAILS, "beginner"),
], ids=["next", "two", "by_name_and_level", "by_name", "next_by_name", "level_skips_it"])
def test_the_step_after_an_exam(request_, exams, course, level):
    step = next_step(PATH, [done(KNOTS, "beginner")], [opened(KITES)], request_, exams, hero=HERO)
    assert step == PathStep(CODE, course, level)


def test_a_level_alone_is_read_in_a_course_whose_exam_was_not_passed():
    openings = [opened(c) for c in (KITES, LAMPS, SAILS)]
    step = next_step(PATH, [done(KNOTS, "beginner")], openings, ALL(None, "beginner"), {SAILS}, hero=HERO)
    assert step == PathStep(CODE, LAMPS, "beginner")


def test_a_course_skipped_is_not_proposed_again_and_opens_only_the_next():
    credits, openings = whole(KNOTS, KITES, LAMPS), [opened(c) for c in (KITES, LAMPS, SAILS)]
    assert next_step(PATH, credits, openings, hero=HERO).course == SAILS
    assert next_step(PATH, credits, openings, exams={SAILS}, hero=HERO) == PathStep(DONE)
    far = next_step(PATH, [done(KNOTS, "beginner")], [opened(KITES)], ALL(SAILS), {KITES}, hero=HERO)
    assert far == PathStep(NEEDS_CERTIFICATE, LAMPS, next=SAILS)


# ── the codes ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("course,level,rate", [
    (KNOTS, "junior", (15, 30, 5)), (KITES, "beginner", (12, 0, 0)), (SAILS, "senior", (41, 95, 25))])
async def test_the_code_says_the_hero_the_course_and_the_whole_rate(course, level, rate):
    tokens = store()
    code, due_on = await step_code(PATH, PathStep(CODE, course, level), **who(tokens))
    read = read_opening_code(code)
    assert (read.email_token, read.discipline_token, read.level) == (HERO, discipline_token(course), level)
    assert (read.hours, read.minutes, read.hint_pct) == rate
    assert (read.opened_on, read.due_on, due_on) == (TODAY, date(2031, 3, 22), date(2031, 3, 22))
    row = await tokens.by_number(SCOPE, read.number)
    assert (row.contact, row.hero, row.group) == (CONTACT, HERO, "liga:entrada")
    assert row.event_key == f"trilha|90417|{course}|{level}"
    assert await tokens.class_opening(SCOPE, ENTRY_GROUP, course, level) is None


async def test_asking_again_gives_the_first_code_with_its_first_deadline():
    tokens, step = store(), PathStep(CODE, KITES, "junior")
    first = await step_code(PATH, step, **who(tokens))
    other = course_path(config(levels=rates("junior", hours=16, minutes=31)))
    assert await step_code(other, step, **who(tokens, today=TODAY + timedelta(days=30))) == first


async def test_the_first_step_is_the_code_the_member_was_welcomed_with():
    tokens = store()
    welcome = await issue_entry(HERO, TODAY, scope=SCOPE, contact=CONTACT, tokens=tokens, entry=PATH.entry,
                                policy=policy_from_mapping(CONFIG))
    code, _due_on = await step_code(PATH, PathStep(CODE, KNOTS, "beginner"), **who(tokens))
    assert code == welcome
    assert [row.event_key for row in await tokens.of_contact(SCOPE, CONTACT)] == [entry_key(HERO)]


async def test_a_new_round_has_codes_of_its_own_and_keeps_the_course_open():
    tokens, step, later = store(), PathStep(CODE, KITES, "beginner"), TODAY + timedelta(days=70)
    first = await step_code(PATH, step, **who(tokens))
    second = await step_code(PATH, step, **who(tokens, today=later), round=2)
    assert second[0] != first[0] and second[1] == later + timedelta(days=13)
    assert await step_code(PATH, step, **who(tokens, today=later + timedelta(days=1)), round=2) == second
    entry = await step_code(PATH, PathStep(CODE, KNOTS, "beginner"), **who(tokens), round=2)
    keys = {row.event_key: row for row in await tokens.of_contact(SCOPE, CONTACT)}
    assert "entrada|90417|v2" in keys and entry[1] == date(2031, 3, 22)
    only = [keys["trilha|90417|trail_kites_from_zero|beginner|v2"]]
    assert next_step(PATH, [], only, ALL(KITES), hero=HERO) == step


@pytest.mark.parametrize("step", [
    PathStep(NEEDS_DELIVERY, KITES, "junior", "beginner"), PathStep(NEEDS_CERTIFICATE, KNOTS, next=KITES),
    PathStep(DONE), PathStep(CODE, "trail_deep_wells", "beginner"), PathStep(CODE, KITES, "expert"), PathStep(CODE)],
    ids=["delivery", "certificate", "done", "off_the_path", "no_level", "empty"])
async def test_a_step_that_is_not_open_has_no_code(step):
    tokens = store()
    with pytest.raises(ValueError):
        await step_code(PATH, step, **who(tokens))
    assert tokens._rows == {}


@pytest.mark.parametrize("change", [{"hero": 0, "contact": ""}, {"contact": ""}, {"scope": ""}],
                         ids=["nobody", "no_contact", "no_company"])
async def test_a_code_for_nobody_is_refused(change):
    tokens = store()
    with pytest.raises(TokenRefused):
        await step_code(PATH, PathStep(CODE, KITES, "junior"), **who(tokens, **change))
    assert tokens._rows == {}


async def test_a_certificate_opens_the_next_course_and_only_that_one():
    tokens = store()
    assert await open_next(PATH, KNOTS, **who(tokens)) is None and tokens._rows == {}
    await tokens.issue(done(KNOTS, "beginner"))
    assert await open_next(PATH, KNOTS, **who(tokens)) == KITES
    rows = await tokens.of_contact(SCOPE, CONTACT)
    assert await open_next(PATH, KNOTS, **who(tokens, today=TODAY + timedelta(days=5))) == KITES
    assert await tokens.of_contact(SCOPE, CONTACT) == rows and len(rows) == 2
    credits = await tokens.of_hero(SCOPE, HERO)
    assert next_step(PATH, credits, rows, hero=HERO) == PathStep(CODE, KITES, "beginner")
    assert next_step(PATH, credits, rows, ALL(LAMPS), hero=HERO) == PathStep(NEEDS_CERTIFICATE, KITES, next=LAMPS)


async def test_the_work_of_somebody_else_opens_nothing():
    tokens = store()
    await tokens.issue(done(KNOTS, "beginner", hero=5, contact="contact-otto"))
    await tokens.issue(done(KNOTS, "beginner", scope="scope-lamps"))
    assert await open_next(PATH, KNOTS, **who(tokens)) is None


async def test_an_exam_opens_the_next_course_over_one_row():
    tokens = store()
    assert await open_next(PATH, KITES, **who(tokens)) is None
    for _ in range(2):
        assert await open_next(PATH, KITES, exams={KITES}, **who(tokens)) == LAMPS
    assert await open_next(PATH, KITES, exams={KITES}, round=2, **who(tokens)) == LAMPS
    assert sorted(row.event_key for row in await tokens.of_contact(SCOPE, CONTACT)) == [
        "trilha|90417|trail_lamps_from_zero|beginner", "trilha|90417|trail_lamps_from_zero|beginner|v2"]


@pytest.mark.parametrize("course", [SAILS, "trail_deep_wells"], ids=["last", "off_the_path"])
async def test_after_the_last_course_nothing_opens(course):
    tokens = store()
    await tokens.issue(done(course, "beginner"))
    assert await open_next(PATH, course, exams={course}, **who(tokens)) is None


async def test_a_store_that_fails_is_never_an_open_course():
    class Down(InMemoryTokenStore):
        async def issue(self, token):
            raise ConnectionError

    for call in (step_code(PATH, PathStep(CODE, KNOTS, "junior"), **who(store(Down))),
                 open_next(PATH, KNOTS, exams={KNOTS}, **who(store(Down)))):
        with pytest.raises(ConnectionError):
            await call
