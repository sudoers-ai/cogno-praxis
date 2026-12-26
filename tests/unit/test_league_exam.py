"""``league.exam``: the configuration, the attempt, the clock, the score and the wait.

The clock is an argument, and every id and every rule is invented.
"""

from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, fields, replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league import exam as E

T0 = datetime(2030, 1, 7, 12, 0, tzinfo=timezone.utc)
SEC, HOUR, DAY = timedelta(seconds=1), timedelta(hours=1), timedelta(days=1)
#: The rules the caller of these tests writes down, with both kinds of exam off.
RULES = E.ExamConfig(
    pass_pct=65, weights={"junior": 3, "mid": 4, "senior": 5}, minutes={"junior": 9, "mid": 7, "senior": 8},
    retry_hours=30, attempts=2, cooldown_days=12, tolerance=45 * SEC, abandoned_after=timedelta(minutes=20),
    composition=((E.JUNIOR, E.HARD), (E.MID, E.EASY), (E.MID, E.MEDIUM), (E.SENIOR, E.EASY), (E.SENIOR, E.HARD)))
CFG = replace(RULES, release=True)
TEXT = "the student's own words"


@dataclass(frozen=True)
class Drawn:
    id: str
    level: str
    open: bool


def drawn(n: int = 0) -> "list[Drawn]":
    return [Drawn(f"q{n}-{k}", level, level != "junior") for k, (level, _) in enumerate(CFG.composition)]


def answered(sheet: "E.ExamSheet | None" = None, junior: bool = True, *, now: datetime = T0,
             n: int = 0) -> E.ExamSheet:
    """An attempt answered on time to the end, waiting for its grading."""
    sheet = E.start(E.show_rules(sheet, CFG, now), CFG, drawn(n), now)
    while True:
        correct = None if sheet.item.open else junior
        sheet, _ = E.answer(sheet, CFG, now + SEC, TEXT, correct=correct)
        if sheet.state == E.GRADING:
            return sheet
        sheet = E.resume(sheet, now)


def graded(sheet: E.ExamSheet, mid=(True, True), senior=(True, True), *, now: datetime = T0) -> E.ExamSheet:
    """Grade with each open question all right or all wrong."""
    right = dict(zip([i.id for i, _ in E.to_grade(sheet)], (*mid, *senior)))
    return E.grade(sheet, CFG, {q: [r, r] for q, r in right.items()}, dict.fromkeys(right, 2), now)


def failed(sheet: "E.ExamSheet | None", now: datetime, n: int = 0) -> E.ExamSheet:
    return graded(answered(sheet, False, now=now, n=n), (False, False), (False, False), now=now)


def at_question(k: int) -> E.ExamSheet:
    sheet = E.start(E.show_rules(None, CFG, T0), CFG, drawn(), T0)
    for _ in range(k):
        sheet, _ = E.answer(sheet, CFG, T0, "", correct=False)
        sheet = E.resume(sheet, T0)
    return sheet


# ── the stored form ──────────────────────────────────────────────────────────────────────────────
STORED = (
    '{"state": "between", "round": 1, "used": 2, "seen": ["old-1", "q0-0", "q0-1"], "round_seen": '
    '["q0-0", "q0-1"], "items": [{"id": "q0-0", "level": "junior", "open": false}, {"id": "q0-1", '
    '"level": "mid", "open": true}, {"id": "q0-2", "level": "senior", "open": true}], "answers": '
    '[{"met": 1, "of": 1}, {"met": null, "of": 1, "text": "words", "spoken": true}], "asked_at": '
    'null, "paused": true, "closed_at": "2030-01-06T12:00:00+00:00", "passed_at": null, "score": 58}')


def test_the_stored_form_keeps_its_bytes():
    sheet = E.from_json(json.loads(STORED))
    assert json.dumps(E.to_json(sheet)) == STORED
    assert sheet.closed_at == T0 - DAY and sheet.answers[1] == E.Answer(None, 1, "words", True)


def test_the_stored_words():
    assert E.STATES == ("offered", "rules", "asking", "between", "grading", "passed", "failed", "ungraded")
    assert (E.KINDS, E.EXAM_LEVELS, E.DIFFICULTIES) == (
        ("release", "exit"), ("junior", "mid", "senior"), ("easy", "medium", "hard"))
    assert (E.BEFORE, E.ON_TIME, E.LATE, E.ABANDONED) == ("before", "on_time", "late", "abandoned")
    assert (E.PASSED_AT_KEY, E.UNREADABLE) == ("passed_at", "unreadable")


def every_state() -> "dict[str, E.ExamSheet]":
    waiting = answered()
    between, _ = E.answer(at_question(3), CFG, T0, TEXT, spoken=True)
    sheets = [E.offer(None, CFG, T0), E.show_rules(None, CFG, T0), at_question(3), between, waiting,
              graded(waiting), failed(None, T0), E.grade(waiting, CFG, {}, {}, T0)]
    return {s.state: s for s in sheets}


@pytest.mark.parametrize("state", E.STATES)
def test_every_state_survives_the_store(state):
    sheet = every_state()[state]
    assert E.from_json(json.loads(json.dumps(E.to_json(sheet)))) == sheet
    assert "unread" not in E.to_json(sheet)              # the key is there only when there is something in it
    tried = replace(sheet, unread=3)
    assert E.to_json(tried) == {**E.to_json(sheet), "unread": 3} and E.from_json(E.to_json(tried)) == tried
    for wrong in (-1, True, "3", None, 1.0):
        with pytest.raises(E.UnreadableSheet):
            E.from_json({**E.to_json(sheet), "unread": wrong})


def test_no_record_is_none_and_a_broken_one_is_an_error():
    assert E.from_json(None) is None
    good = E.to_json(every_state()[E.BETWEEN])
    for broken in ({}, [], "x", good | {"state": "other"}, good | {"used": "3"}, good | {"used": True},
                   good | {"answers": []}, good | {"asked_at": T0.isoformat()}, good | {"paused": None},
                   good | {"closed_at": "yesterday"}, good | {"closed_at": "2030-01-07T12:00:00"},
                   good | {"passed_at": T0.isoformat()}, good | {"items": good["items"][:1]},
                   good | {"answers": [{"met": 3, "of": 2}]}, good | {"answers": [{"met": None, "of": 1}]}):
        with pytest.raises(E.UnreadableSheet) as err:
            E.from_json(broken)
        assert err.value.__context__ is None and str(err.value) == "record"


def test_whether_an_exam_was_passed_is_read_from_the_record_alone():
    assert E.has_passed(E.to_json(graded(answered()))) is True
    for other in (E.to_json(failed(None, T0)), {}, None, "x"):
        assert E.has_passed(other) is False


# ── the score ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("junior, mid, senior, shown, passes", [
    (True, (True, True), (True, False), 76, True),                      # 16 points of 21
    (False, (True, False), (True, True), 67, True),                     # 14
    (False, (True, True), (True, True), 86, True),                      # 18
    (True, (False, False), (True, True), 62, False),                    # 13
    (False, (True, True), (True, False), 62, False),                    # 13
    (True, (True, True), (False, False), 52, False)])                   # 11
def test_what_the_mark_of_65_percent_means(junior, mid, senior, shown, passes):
    sheet = graded(answered(junior=junior), mid, senior)
    assert (sheet.score, sheet.state) == (shown, E.PASSED if passes else E.FAILED)
    assert sheet.passed_at == (T0 if passes else None)


def test_a_score_below_the_mark_is_never_shown_as_the_mark():
    assert E.score([(1, 649, 1000)], 65) == (64, False)
    assert E.score([(1, 13, 20)], 65) == (65, True)
    assert E.score([(1, 1, 1)], 100) == (100, True)


def test_an_open_question_is_worth_its_fraction_of_the_criteria():
    sheet = answered()
    ids = [i.id for i, _ in E.to_grade(sheet)]
    verdicts = dict(zip(ids, ([True, True, False], [True] * 3, [True] * 3, [False, False, True])))
    assert E.grade(sheet, CFG, verdicts, dict.fromkeys(ids, 3), T0).score == 78        # 16.33 of 21


# ── the clock ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("k, minutes", [(0, 9), (1, 7), (2, 7), (3, 8), (4, 8)])
def test_each_level_has_its_own_time(k, minutes):
    sheet, end = at_question(k), T0 + timedelta(minutes=minutes)
    assert E.limit(sheet, CFG) == end
    for arrival, when in ((end - SEC, E.ON_TIME), (end + 45 * SEC, E.ON_TIME), (end + 46 * SEC, E.LATE),
                          (end + timedelta(minutes=20), E.LATE),
                          (end + timedelta(minutes=20, seconds=1), E.ABANDONED), (T0 - SEC, E.BEFORE)):
        assert E.situation(sheet, CFG, arrival) == when


def test_a_late_answer_is_worth_zero_and_is_not_kept():
    sheet, when = E.answer(at_question(2), CFG, T0 + timedelta(minutes=8), TEXT)
    assert (when, sheet.state, sheet.paused) == (E.LATE, E.BETWEEN, False)
    assert sheet.answers[-1] == E.Answer(met=0)


def test_an_abandoned_question_closes_and_gives_the_conversation_back():
    sheet, when = E.answer(at_question(0), CFG, T0 + HOUR, "hello", correct=True)
    assert (when, sheet.state, sheet.paused, sheet.answers[-1].met) == (E.ABANDONED, E.BETWEEN, True, 0)
    last, _ = E.answer(at_question(4), CFG, T0 + HOUR, "hello")
    assert (last.state, last.paused) == (E.GRADING, False)


def test_a_message_sent_before_the_question_changes_nothing():
    sheet = at_question(0)
    assert E.answer(sheet, CFG, T0 - SEC, "A", correct=True) == (sheet, E.BEFORE)


@pytest.mark.parametrize("k", [0, 2])
def test_an_empty_answer_is_worth_zero(k):
    sheet, when = E.answer(at_question(k), CFG, T0 + SEC, " \n ", correct=None)
    assert when == E.ON_TIME and sheet.answers[-1] == E.Answer(met=0)


def test_a_time_without_a_zone_is_refused():
    with pytest.raises(ValueError):
        E.situation(at_question(0), CFG, T0.replace(tzinfo=None))


# ── the steps ────────────────────────────────────────────────────────────────────────────────────
def test_the_whole_walk_with_a_pause_of_days():
    sheet = E.offer(None, CFG, T0)
    assert sheet.state == E.OFFERED
    sheet = E.show_rules(sheet, CFG, T0)
    assert (sheet.state, sheet.attempt, sheet.number, sheet.item) == (E.RULES, 1, 0, None)
    sheet = E.start(sheet, CFG, drawn(), T0)
    assert (sheet.state, sheet.number, sheet.seen) == (E.ASKING, 1, ("q0-0",))
    sheet, _ = E.answer(sheet, CFG, T0 + SEC, "A", correct=True)
    sheet = E.pause(sheet)
    assert (sheet.state, sheet.paused) == (E.BETWEEN, True)
    sheet = E.resume(sheet, T0 + 3 * DAY)
    assert (sheet.number, sheet.paused, sheet.asked_at) == (2, False, T0 + 3 * DAY)
    assert sheet.seen == sheet.round_seen == ("q0-0", "q0-1")


def test_a_step_out_of_order_is_refused():
    rules, asking, done = E.show_rules(None, CFG, T0), at_question(0), graded(answered())
    for name, step in (
            ("start:asking", lambda: E.start(asking, CFG, drawn(), T0)), ("next:asking", lambda: E.resume(asking, T0)),
            ("later:rules", lambda: E.pause(rules)), ("answer:rules", lambda: E.answer(rules, CFG, T0, "A")),
            ("grade:asking", lambda: E.grade(asking, CFG, {}, {}, T0)),
            ("offer:asking", lambda: E.offer(asking, CFG, T0)), ("limit:rules", lambda: E.limit(rules, CFG)),
            ("rules:passed", lambda: E.show_rules(done, CFG, T0 + 99 * DAY)),
            ("summary:asking", lambda: E.what_was_missing(asking, {})),
            ("interrupt:rules", lambda: E.interrupt(rules)), ("annul:rules", lambda: E.annul(rules)),
            ("release:None", lambda: E.release_attempt(None, CFG, T0))):
        with pytest.raises(E.InvalidTransition) as err:
            step()
        assert str(err.value) == name == f"{err.value.action}:{err.value.state}"


def test_a_draw_that_is_not_the_exam_is_refused():
    rules = E.show_rules(None, CFG, T0)
    for draw in (drawn()[:4], drawn()[::-1], [replace(q, id="same") for q in drawn()]):
        with pytest.raises(ValueError):
            E.start(rules, CFG, draw, T0)
    with pytest.raises(ValueError):                                     # an exam of no questions is not one
        E.start(rules, replace(CFG, composition=()), [], T0)


def test_a_question_with_options_needs_its_verdict():
    with pytest.raises(ValueError):
        E.answer(at_question(0), CFG, T0, "A")


def test_an_attempt_that_cannot_go_on_is_dropped_without_being_spent():
    broken = E.interrupt(at_question(2))
    assert (broken.state, broken.asked_at, broken.used) == (E.UNGRADED, None, 0)
    assert E.grade(broken, CFG, {}, {}, T0) == broken                   # it can never be graded
    back = E.annul(broken)
    assert (back.state, back.items, back.answers, back.used) == (E.RULES, (), (), 0)
    assert back.seen == broken.seen == ("q0-0", "q0-1", "q0-2")


# ── the wait ─────────────────────────────────────────────────────────────────────────────────────
def test_the_short_wait_between_attempts_and_the_long_rest_after_the_last():
    sheet, now = None, T0
    for n, wait in enumerate((30 * HOUR, 12 * DAY), start=1):
        sheet = failed(sheet, now, n)
        assert (sheet.used, sheet.attempt, sheet.round) == (n, n, 0)
        assert E.opens_at(sheet, CFG) == now + wait
        assert not E.may_try(sheet, CFG, now + wait - SEC)
        with pytest.raises(E.InvalidTransition):
            E.show_rules(sheet, CFG, now + wait - SEC)
        now += wait
        assert E.may_try(sheet, CFG, now)
    assert E.opens_at(E.offer(sheet, CFG, now), CFG) == now             # an offer does not move the wait
    fresh = E.show_rules(sheet, CFG, now)
    assert (fresh.round, fresh.used, fresh.attempt, fresh.round_seen) == (1, 0, 1, ())
    assert len(fresh.seen) == 10 and E.opens_at(fresh, CFG) is None


def test_the_team_may_end_the_wait():
    sheet = failed(None, T0)
    freed = E.release_attempt(sheet, CFG, T0 + HOUR)
    assert (freed.state, freed.used, freed.score) == (E.OFFERED, 1, 0)
    assert E.may_try(freed, CFG, T0 + HOUR)
    with pytest.raises(E.InvalidTransition):
        E.release_attempt(sheet, CFG, T0 + 2 * DAY)                     # there is no wait to end


def test_the_second_attempt_keeps_the_round():
    sheet = E.show_rules(failed(None, T0), CFG, T0 + 30 * HOUR)
    assert (sheet.round, sheet.attempt, len(sheet.round_seen)) == (0, 2, 5)


def test_a_question_seen_again_goes_to_the_end_of_the_line():
    sheet = E.ExamSheet(state=E.RULES, seen=("q0-0", "old"))
    assert E.start(sheet, CFG, drawn(), T0).seen == ("old", "q0-0")


# ── the grading fails closed ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("verdict", [None, [], [True], [True, True, True], ["true", True], [1, 1], "ab",
                                     {"n": True, "m": True}])
def test_a_verdict_that_is_not_one_leaves_the_exam_ungraded(verdict):
    sheet = answered()
    ids = [i.id for i, _ in E.to_grade(sheet)]
    verdicts = {q: [True, True] for q in ids} | {ids[2]: verdict}
    out = E.grade(sheet, CFG, verdicts, dict.fromkeys(ids, 2), T0)
    assert out == replace(sheet, state=E.UNGRADED)                      # answers kept, nothing spent
    assert (out.used, out.attempt, E.may_try(out, CFG, T0 + 99 * DAY)) == (0, 1, False)
    again = graded(out, now=T0 + DAY)
    assert (again.state, again.used) == (E.PASSED, 1)


def test_a_missing_verdict_or_count_is_ungraded():
    sheet = answered()
    ids = [i.id for i, _ in E.to_grade(sheet)]
    assert E.grade(sheet, CFG, {}, dict.fromkeys(ids, 2), T0).state == E.UNGRADED
    assert E.grade(sheet, CFG, {q: [True] for q in ids}, {}, T0).state == E.UNGRADED


def test_nothing_to_read_needs_no_verdict():
    sheet, _ = E.answer(at_question(4), CFG, T0, "")
    assert E.to_grade(sheet) == ()
    assert E.grade(sheet, CFG, {}, {}, T0).score == 0


def test_the_answers_leave_the_record_when_graded_and_no_repr_has_them():
    sheet = answered()
    assert TEXT in json.dumps(E.to_json(sheet)) and TEXT not in repr(sheet)
    assert TEXT not in json.dumps(E.to_json(graded(sheet)))


def test_what_was_missing_is_the_subject_and_the_material():
    sheet = graded(answered(junior=False), (True, True), (False, True))
    topics = {i.id: (f"subject {i.id}", f"material {i.id}") for i in sheet.items}
    assert E.what_was_missing(sheet, topics) == (
        E.Missing("junior", "subject q0-0", "material q0-0"), E.Missing("senior", "subject q0-3", "material q0-3"))
    del topics["q0-0"]
    assert [m.level for m in E.what_was_missing(sheet, topics)] == ["senior"]


# ── the configuration ────────────────────────────────────────────────────────────────────────────
def config(**block) -> "E.ExamConfig | None":
    return E.exam_config({"exam": {"enabled": True, **block}}, has_path=True, defaults=RULES)


def test_a_number_left_out_takes_the_value_the_caller_gives():
    cfg = config(release=True)
    assert cfg == CFG and config(release=True, attempts=4) == replace(CFG, attempts=4)
    assert cfg.is_open(E.RELEASE) and not cfg.is_open(E.EXIT) and not cfg.is_open("other")


def test_a_switch_left_out_is_off_whatever_the_caller_gives():
    on = replace(RULES, release=True, exit=True)
    assert E.exam_config({"exam": {"enabled": True}}, has_path=True, defaults=on) == RULES


RULE_FIELDS = [f.name for f in fields(E.ExamConfig) if f.name not in ("release", "exit")]


@pytest.mark.parametrize("name", RULE_FIELDS)
def test_no_rule_of_an_exam_has_a_default(name):
    assert {f.name for f in fields(E.ExamConfig) if f.default is not MISSING} == {"release", "exit"}
    assert all(f.default_factory is MISSING for f in fields(E.ExamConfig))
    with pytest.raises(TypeError, match=name):
        E.ExamConfig(**{k: getattr(RULES, k) for k in RULE_FIELDS if k != name})


def test_every_reader_of_the_block_asks_for_the_rules():
    for call in (lambda: E.exam_config({}, has_path=True), lambda: E.written_block({}),
                 lambda: E.exam_change({}, {})):
        with pytest.raises(TypeError, match="defaults"):
            call()


@pytest.mark.parametrize("data", [None, {}, [], {"exam": None}, {"exam": True}, {"exam": {}},
                                  {"exam": {"enabled": "true"}}, {"exam": {"enabled": 1}},
                                  {"exam": {"enabled": False, "release": True}}])
def test_absent_or_off_is_off(data):
    assert E.exam_config(data, has_path=True, defaults=CFG) is None


def test_without_a_course_path_there_is_no_exam():
    assert E.exam_config({"exam": {"enabled": True, "release": True}}, has_path=False, defaults=CFG) is None


@pytest.mark.parametrize("block", [
    {"release": "yes"}, {"exit": 1}, {"pass_pct": 0}, {"pass_pct": 101}, {"pass_pct": 65.0}, {"pass_pct": True},
    {"attempts": 0}, {"retry_hours": "30"}, {"cooldown_days": -1}, {"weights": {"junior": 3, "mid": 4}},
    {"weights": {"junior": 3, "mid": 4, "senior": 0}}, {"minutes": [9, 7, 8]},
    {"minutes": {"junior": 9, "mid": 7, "senior": 8, "beginner": 9}}, {"minutes": None}])
def test_a_malformed_key_turns_the_whole_block_off(block):
    assert config(**({"release": True} | block)) is None
    assert E.written_block(block, defaults=RULES) is None


def test_what_the_company_writes_is_what_runs():
    block = dict(release=False, exit=True, pass_pct=80, weights={"junior": 2, "mid": 2, "senior": 2},
                 minutes={"junior": 1, "mid": 2, "senior": 9}, retry_hours=1, attempts=5, cooldown_days=30)
    assert config(**block) == E.written_block({**block, "enabled": False}, defaults=CFG) == replace(RULES, **block)


def test_a_change_is_held_to_the_limits_and_filled_in_from_the_block():
    assert E.exam_limits() == {"pass_pct": [1, 100], "retry_hours": [1, 720], "attempts": [1, 10],
                               "cooldown_days": [1, 365], "weights": [1, 100], "minutes": [1, 60]}
    stored = {"weights": {"junior": 4, "mid": 5, "senior": 6}}
    assert E.exam_change({"enabled": False, "pass_pct": 500, "attempts": 0, "weights": {"mid": 999},
                          "minutes": {"senior": 2}}, stored, defaults=RULES) == {
        "enabled": False, "pass_pct": 100, "attempts": 1, "weights": {"junior": 4, "mid": 100, "senior": 6},
        "minutes": {"junior": 9, "mid": 7, "senior": 2}}
    for change, word in (({"other": 1}, "unknown_field"), ("x", "unknown_field"), ({"pass_pct": "7"}, "bad_value"),
                         ({"pass_pct": True}, "bad_value"), ({"weights": {"beginner": 1}}, "bad_value"),
                         ({"minutes": {"mid": "4"}}, "bad_value"), ({"release": 1}, "bad_value")):
        with pytest.raises(ValueError, match=f"^{word}$"):
            E.exam_change(change, stored, defaults=RULES)
