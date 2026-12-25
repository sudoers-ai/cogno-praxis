"""``league.deadline``: the ``term`` block read closed, the day of each step, and a new round. The numbers, the
heroes and the courses are invented."""

from __future__ import annotations

import asyncio
import copy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from cogno_praxis.league import deadline as D
from cogno_praxis.league.deadline import (
    TermConfig,
    TermPort,
    TermUnreadable,
    courses_left,
    days_in,
    due_step,
    is_out,
    term_change,
    term_config,
    term_end,
    written_block,
)
from cogno_praxis.league.path import course_path
from cogno_praxis.league.records import TERM_ALERT, TERM_RETURN, TERM_WARN, Term
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, LeagueToken

SCOPE, HERO = "scope-kites", 90_417
RATE = {"hours": 15, "minutes": 30, "hint_pct": 5}
DATA = {"entry": {"enabled": True, "discipline": "knots", "deadline_days": 13},
        "path": {"enabled": True, "done_at": "beginner", "courses": ["knots", "kites", "lamps"],
                 "levels": {level: RATE for level in ("beginner", "junior", "mid", "senior")}}}
RULES = TermConfig(warn_day=12, alert_day=21, return_day=28, hour=9, extras={"fee_pct": 4})
LIMITS = {"warn_day": (2, 90), "alert_day": (2, 90), "return_day": (3, 91), "hour": (7, 19), "fee_pct": (0, 40)}
ASK = {"defaults": RULES, "limits": LIMITS}
START = date(2031, 3, 9)


def data(**term) -> dict:
    return {**copy.deepcopy(DATA), "term": {"enabled": True, **term}}


def term(**kw) -> Term:
    return Term(**{"started_at": "2031-03-09T15:30:00-03:00", **kw})


def day(n: int) -> date:
    return START + timedelta(days=n)


# ── the configuration ────────────────────────────────────────────────────────────────────────────────

def test_the_block_says_the_days_and_what_is_left_out_is_the_default():
    assert term_config(data(), **ASK) == RULES and RULES.room_message is False
    assert term_config(data(warn_day=5, alert_day=8, return_day=10, hour=7, fee_pct=0, room_message=True),
                       **ASK) == TermConfig(5, 8, 10, 7, True, {"fee_pct": 0})
    assert term_config(data(hour=19), **ASK) == replace(RULES, hour=19)
    assert term_config(data(), defaults=replace(RULES, room_message=True), limits=LIMITS).room_message is True


def test_a_number_the_engine_has_no_use_for_is_checked_and_handed_back():
    assert term_config(data(fee_pct=17), **ASK).extras == {"fee_pct": 17}
    assert term_config(data(fee_pct=41), **ASK) is None and term_config(data(fee_pct="17"), **ASK) is None
    assert term_config(data(other=5), **ASK) == RULES and RULES.extras == {"fee_pct": 4}


CROOKED = {
    "none": None, "list": [], "empty": {}, "no_block": DATA, "block_none": {**DATA, "term": None},
    "block_list": {**DATA, "term": []}, "block_empty": {**DATA, "term": {}}, "on_text": data(enabled="true"),
    "on_one": data(enabled=1), "off": data(enabled=False), "day_text": data(warn_day="5"),
    "day_bool": data(warn_day=True), "day_below": data(warn_day=1), "day_above": data(return_day=92),
    "day_none": data(return_day=None), "same_as_alert": data(warn_day=21), "same_as_return": data(alert_day=28),
    "return_first": data(return_day=20), "hour_below": data(hour=6), "hour_above": data(hour=20),
    "hour_minutes": data(hour="15:30"), "hour_text": data(hour="15"), "hour_half": data(hour=15.5),
    "hour_float": data(hour=15.0), "hour_nan": data(hour=float("nan")), "room_text": data(room_message="yes"),
    "room_one": data(room_message=1), "room_none": data(room_message=None),
    "no_path": {**data(), "path": {**DATA["path"], "enabled": False}},
    "no_entry": {**data(), "entry": {**DATA["entry"], "enabled": False}},
}


@pytest.mark.parametrize("crooked", CROOKED.values(), ids=CROOKED)
def test_a_crooked_block_or_no_path_or_no_entry_is_no_deadline(crooked):
    assert term_config(crooked, **ASK) is None


def test_a_block_is_read_whether_or_not_it_is_on():
    assert written_block({"enabled": False, "hour": 15}, **ASK) == replace(RULES, hour=15)
    assert written_block(None, **ASK) == written_block([], **ASK) == RULES
    assert written_block({"hour": "15:30"}, **ASK) is None
    assert written_block({}, defaults=replace(RULES, warn_day=71), limits=LIMITS) is None


def test_the_ranges_for_a_form():
    assert D.term_limits(LIMITS) == {"warn_day": [2, 90], "alert_day": [2, 90], "return_day": [3, 91],
                                     "hour": [7, 19], "fee_pct": [0, 40]}


@pytest.mark.parametrize("limits", [
    {k: v for k, v in LIMITS.items() if k != "hour"}, {**LIMITS, "enabled": (0, 1)},
    {**LIMITS, "room_message": (0, 1)}], ids=["one_missing", "enabled", "room_message"])
def test_limits_that_leave_a_number_out_are_a_mistake_of_the_application(limits):
    with pytest.raises(ValueError):
        term_config(data(), defaults=RULES, limits=limits)
    with pytest.raises(ValueError):
        term_change({}, {}, defaults=RULES, limits=limits)


@pytest.mark.parametrize("change,block,written", [
    ({"hour": 15}, {}, {"hour": 15}), ({"hour": 99, "fee_pct": -5}, {}, {"hour": 19, "fee_pct": 0}),
    ({"enabled": False, "room_message": True}, None, {"enabled": False, "room_message": True}),
    ({"warn_day": 0}, {}, {"warn_day": 2}), ({"alert_day": 13}, {}, {"alert_day": 13}),
    ({"warn_day": 40}, {"alert_day": 47, "return_day": 71}, {"warn_day": 40}),
    ({"warn_day": 20}, {"alert_day": "x", "return_day": 5}, {"warn_day": 20}), ({}, {}, {}),
], ids=["one", "held", "switches", "held_below", "in_order", "over_the_block", "crooked_block", "nothing"])
def test_a_change(change, block, written):
    assert term_change(change, block, **ASK) == written


@pytest.mark.parametrize("change,block,word", [
    ({"day": 5}, {}, "unknown_field"), ([], {}, "unknown_field"), (None, {}, "unknown_field"),
    ({"extras": {}}, {}, "unknown_field"), ({"hour": "15:30"}, {}, "bad_value"), ({"hour": 15.5}, {}, "bad_value"),
    ({"hour": True}, {}, "bad_value"), ({"enabled": 1}, {}, "bad_value"), ({"room_message": "yes"}, {}, "bad_value"),
    ({"warn_day": 21}, {}, "term_days_out_of_order"), ({"return_day": 21}, {}, "term_days_out_of_order"),
    ({"alert_day": 12}, {}, "term_days_out_of_order"),
    ({"warn_day": 9}, {"warn_day": 5, "alert_day": 9}, "term_days_out_of_order"),
], ids=lambda v: v if isinstance(v, str) else "")
def test_a_change_that_is_refused(change, block, word):
    with pytest.raises(ValueError) as said:
        term_change(change, block, **ASK)
    assert str(said.value) == word


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("n,kw,step", [
    (-1, {}, None), (0, {}, None), (11, {}, None), (12, {}, TERM_WARN), (20, {}, TERM_WARN),
    (12, {"warned_at": "2031-03-21"}, None), (20, {"warned_at": "2031-03-21"}, None),
    (21, {"warned_at": "2031-03-21"}, TERM_ALERT), (21, {}, TERM_ALERT), (400, {}, TERM_ALERT),
    (27, {"alerted_at": "2031-03-30"}, None), (28, {"alerted_at": "2031-03-30"}, TERM_RETURN),
    (90, {"alerted_at": "2031-03-30"}, TERM_RETURN),
    (28, {"alerted_at": "2031-03-30", "out_at": "2031-04-06"}, None),
], ids=lambda v: v if isinstance(v, str) or v is None else str(v) if isinstance(v, int) else "-".join(v))
def test_the_step_of_each_day(n, kw, step):
    assert due_step(term(**kw), RULES, day(n)) == step


def test_an_alert_that_went_out_late_moves_the_end():
    assert term_end(term(), RULES) == day(28)
    assert term_end(term(alerted_at="2031-03-28T10:05:00-03:00"), RULES) == day(28)
    late = term(alerted_at="2031-04-02T10:05:00-03:00")
    assert term_end(late, RULES) == day(31) == term_end(term(), RULES, alerted=day(24))
    assert [due_step(late, RULES, day(n)) for n in (28, 30, 31)] == [None, None, TERM_RETURN]


@pytest.mark.parametrize("started_at,n", [
    ("2031-03-09T15:30:00-03:00", 4), ("2031-03-09T23:59:59.999999-03:00", 4), ("2031-03-09 00:00", 4),
    ("2031-03-09", 4), ("2031-03-10T00:30:00+00:00", 3), (None, None), ("", None)], ids=repr)
def test_the_days_are_those_of_the_calendar_the_time_was_written_in(started_at, n):
    assert days_in(Term(started_at=started_at), day(4)) == n


@pytest.mark.parametrize("bad", ["yesterday-secret", "2031-02-30", "2031-03-0", "20310309", "2031-03-09x", 7],
                         ids=repr)
def test_a_date_that_cannot_be_read_is_said_and_never_nothing_due(bad):
    with pytest.raises(TermUnreadable) as said:
        due_step(Term(started_at=bad), RULES, day(40))
    assert "secret" not in str(said.value) and said.value.__cause__ is None
    with pytest.raises(TermUnreadable):
        days_in(Term(started_at=bad), day(40))
    for ask in (due_step(term(), RULES, day(12)), None):
        with pytest.raises(TermUnreadable):
            term_end(term(alerted_at=bad), RULES) if ask else due_step(term(alerted_at=bad), RULES, day(28))


def test_with_no_start_there_is_no_clock_and_when_out_nothing_is_due():
    assert (days_in(Term(), START), term_end(Term(), RULES), due_step(Term(), RULES, day(90))) == (None,) * 3
    assert due_step(Term(out_at="2031-04-06"), RULES, day(90)) is None
    assert is_out(term(out_at="2031-04-06")) and not is_out(term())


def test_what_is_left_to_finish():
    path = course_path(DATA)

    def done(course, level="beginner"):
        return LeagueToken(SCOPE, CREDIT, f"t:{course}:{level}", group="g", contact="c", hero=HERO, course=course,
                           level=level, value=5, reason=REASON_WORK, complete=True)

    assert courses_left(path, []) == ("knots", "kites", "lamps")
    assert courses_left(path, [done("kites"), done("knots", "junior")]) == ("knots", "lamps")
    assert courses_left(path, [done("kites")], {"lamps", "knots"}) == ()


# ── a new round ──────────────────────────────────────────────────────────────────────────────────────

class Members:
    """The two methods of ``MembersStore`` the port calls."""

    def __init__(self, **terms) -> None:
        self.terms = {(SCOPE, HERO): term(**terms)} if terms else {}
        self.writes: "list[tuple]" = []

    async def term_of(self, scope, hero):
        await asyncio.sleep(0)
        return self.terms.get((scope, hero))

    async def new_round(self, scope, hero, *, round, at):
        self.writes.append((scope, hero, round, at))
        now = self.terms.get((scope, hero))
        if now is None or now.round != round or now.out_at is None:
            return False
        self.terms[(scope, hero)] = Term(started_at=at, round=round + 1)
        return True


NOW = datetime(2031, 4, 20, 15, 30, tzinfo=timezone(timedelta(hours=-3)))


async def test_a_hero_with_no_record_is_in_the_first_round_with_no_clock():
    members = Members()
    assert await TermPort(SCOPE, members).read(HERO) == Term()
    assert await TermPort(SCOPE, members).reopen(HERO, now=NOW) == Term() and members.writes == []


async def test_only_who_is_out_starts_a_new_round_and_its_time_is_kept_whole():
    heard = []
    members = Members(warned_at="2031-03-21")
    port = TermPort(SCOPE, members, lambda *event: heard.append(event))
    assert await port.reopen(HERO, now=NOW) == term(warned_at="2031-03-21") and members.writes == heard == []
    members.terms[(SCOPE, HERO)] = term(round=2, out_at="2031-04-06")
    assert await port.reopen(HERO, now=NOW) == Term(started_at="2031-04-20T15:30:00-03:00", round=3)
    assert members.writes == [(SCOPE, HERO, 2, "2031-04-20T15:30:00-03:00")]
    assert heard == [("term_step", {"scope": SCOPE, "step": "reopen", "result": "ok", "n": 1})]
    assert (await port.reopen(HERO, now=NOW + timedelta(minutes=1))).started_at == "2031-04-20T15:30:00-03:00"


async def test_two_messages_at_once_start_one_round():
    heard = []
    port = TermPort(SCOPE, Members(out_at="2031-04-06"), lambda *event: heard.append(event))
    first, second = await asyncio.gather(port.reopen(HERO, now=NOW), port.reopen(HERO, now=NOW + timedelta(minutes=1)))
    assert first == second == Term(started_at=NOW.isoformat(), round=2) and len(heard) == 1


async def test_another_company_has_its_own_rounds():
    members = Members(out_at="2031-04-06")
    assert await TermPort("scope-lamps", members).reopen(HERO, now=NOW) == Term() and members.writes == []


async def test_nobody_has_to_listen():
    assert (await TermPort(SCOPE, Members(out_at="2031-04-06")).reopen(HERO, now=NOW)).round == 2


async def test_a_store_that_fails_is_said():
    class Down(Members):
        async def term_of(self, scope, hero):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        await TermPort(SCOPE, Down()).read(HERO)


async def test_a_time_with_no_zone_starts_nothing():
    members = Members(out_at="2031-04-06")
    with pytest.raises(ValueError):
        await TermPort(SCOPE, members).reopen(HERO, now=NOW.replace(tzinfo=None))
    assert members.writes == []


def test_the_port_printed_has_no_store_and_no_listener():
    assert repr(TermPort(SCOPE, Members(), print)) == "TermPort(scope='scope-kites')"


@pytest.mark.parametrize("scope", ["", "  ", None], ids=repr)
def test_a_deadline_belongs_to_a_company(scope):
    with pytest.raises(ValueError):
        TermPort(scope, Members())
