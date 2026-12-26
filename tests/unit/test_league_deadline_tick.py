"""``league.workers.deadline_tick``: each step of a member's deadline is told once, in private."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest

from cogno_praxis.league.deadline import TermConfig
from cogno_praxis.league.keys import hero_code
from cogno_praxis.league.memory import InMemorySendLedger
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    FINAL_EXAM,
    ROOM_CLOSED,
    ROOM_OF_COURSE,
    ROOM_OF_TITLE,
    ROOM_OPEN,
    SENT_DUE_NOTICE,
    SENT_TEAM_NOTICE,
    SENT_TERM,
    SENT_TERM_ROOM,
    STATE_BLOCKED,
    Room,
    Sent,
    Term,
)
from cogno_praxis.league.texts import PackRefused, Texts
from cogno_praxis.league.workers import deadline_tick as T
from cogno_praxis.league.workers.deadline_tick import DeadlineTick
from tests.unit import _league_economy as W
from tests.unit._league_economy import HERO, OTHER, SCOPE, SPONSOR, THIRD, credit, member
from tests.unit._league_marker import MarkerWords, marker_texts, says

RATE = {"hours": 15, "minutes": 30, "hint_pct": 5}
RULES = TermConfig(warn_day=12, alert_day=21, return_day=28, hour=9)
LIMITS = {"warn_day": (2, 90), "alert_day": (2, 90), "return_day": (3, 91), "hour": (7, 19)}
TEAM = "contact-team"


def rules(*, limits: "dict | None" = None, **term: Any) -> "dict[str, Any]":
    return {"entry": {"enabled": True, "discipline": "knots", "deadline_days": 13},
            "path": {"enabled": True, "done_at": "beginner", "courses": ["knots", "kites", "lamps"],
                     "levels": {level: RATE for level in ("beginner", "junior", "mid", "senior")}},
            "term": {"enabled": True, **term}, "owner_alert": {"contact_id": TEAM},
            "limits": {"per_day": 9, "spacing_s": 0, **(limits or {})}}


def started(days: int, **kw: Any) -> Term:
    """A round that began ``days`` before the day of the tests."""
    return Term(**{"started_at": W.at(15, days=-days).isoformat(), **kw})


class World:
    def __init__(self, days: "int | None" = None, *, answers: "tuple[Any, ...]" = (), rooms: "tuple" = (),
                 people: "tuple" = (), **config: Any) -> None:
        self.members = W.Members(*(people or (member(),)))
        if days is not None:
            self.members.terms[SCOPE, HERO] = started(days)
        self.tokens, self.sends, self.rooms = W.Tokens(), W.Sends(), W.Rooms(*rooms)
        self.channel, self.events = W.Channel(*answers), W.Events()
        self.configs = W.Configs(**{SCOPE: rules(**config)})
        self.now, self.names = W.at(10), []

    def tick(self, **kw: Any) -> DeadlineTick:
        async def course_name(scope: str, course: str) -> str:
            self.names.append(scope)
            return course.title()

        return DeadlineTick(**{
            "config": self.configs, "members": self.members, "tokens": self.tokens, "ledger": self.sends,
            "rooms": self.rooms, "sender": self.channel, "texts": marker_texts(T.TEXTS), "language": "en",
            "now": lambda: self.now, "course_name": course_name, "defaults": RULES, "limits": LIMITS,
            "last_hour": 20, "retry_days": 2, "grace_s": 900, "events": self.events, **kw})

    async def run(self, scope: str = SCOPE, **kw: Any) -> T.TickEnd:
        ended = await self.tick(**kw).run(scope)
        assert isinstance(ended, T.TickEnd)
        return ended

    def term(self, hero: int = HERO) -> Term:
        return self.members.terms[SCOPE, hero]

    def private(self) -> "list[tuple[str, str]]":
        return [(m[1], m[2]) for m in self.channel.sent if len(m) == 3 and m[1] != TEAM]

    def steps(self) -> "list[tuple[object, object, object]]":
        return [(e["step"], e["result"], e["n"]) for e in self.events.of(T.TERM_STEP)]

    def failures(self) -> "list[object]":
        return [e["error"] for e in self.events.of(T.TERM_FAILED)]


ALL = "<together Knots|Kites|Lamps>"
OVER = says("term.over", days="28")


def test_the_texts_say_who_reads_them_and_with_what():
    assert [(s.key, s.audience, s.fields, s.editable) for s in T.TEXTS] == [
        ("term.notice", "private", ("days", "missing", "date"), True),
        ("term.alert", "private", ("n", "date", "missing"), True),
        ("term.over", "private", ("days",), True), ("term.room_over", "room", (), True),
        ("team.term", "team", ("n",), True)]
    with pytest.raises(PackRefused):
        World().tick(texts=Texts([], {"en": {}}, {"en": MarkerWords()}, languages=["en"]))


@pytest.mark.parametrize("change", [
    {"last_hour": 0}, {"last_hour": 25}, {"last_hour": True}, {"last_hour": 20.5}, {"retry_days": 0},
    {"retry_days": 1.5}, {"retry_days": True}, {"grace_s": -1}, {"grace_s": float("nan")},
], ids=["hour_0", "hour_25", "hour_bool", "hour_half", "no_day", "half_day", "day_bool", "below", "nan"])
def test_a_run_that_cannot_be_is_not_built(change):
    with pytest.raises(ValueError):
        World().tick(**change)


def test_a_run_shows_nothing_of_what_it_holds():
    assert T._Run.__repr__ is object.__repr__


def test_the_ends_of_each_number_are_numbers_too():
    for change in ({"last_hour": 1}, {"last_hour": 24}, {"retry_days": 1}, {"grace_s": 0}):
        assert World().tick(**change) is not None


# ── the three steps ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("days, said", [
    (11, None), (12, says("term.notice", days="12", missing=ALL, date="<day 2031-03-25>")),
    (20, says("term.notice", days="20", missing=ALL, date="<day 2031-03-17>")),
    (21, says("term.alert", n="7", missing=ALL, date="<day 2031-03-16>")),
    (50, says("term.alert", n="7", missing=ALL, date="<day 2031-03-16>")),
])
async def test_each_member_reads_the_step_they_reached(days, said):
    w = World(days)
    await w.run()
    assert w.private() == ([(f"contact-{HERO}", said)] if said else [])


async def test_a_step_is_told_once_and_recorded_when_it_was_delivered():
    w = World(12)
    await w.run()
    assert w.term() == replace(started(12), warned_at=w.now.isoformat()) and w.steps() == [("warn", "sent", 1)]
    line = w.sends.lines[0]
    assert (line.kind, line.ref, line.day, line.channel, line.contact, line.ok) == (
        "prazo", f"warn|{HERO}|1", "2031-03-09", "whatsapp", f"contact-{HERO}", True)
    for hours in (1, 24, 48):
        w.now = W.at(10) + timedelta(hours=hours)
        await w.run()
    assert len(w.private()) == 1 and len(w.sends.lines) == 1


async def test_the_whole_way_out_and_a_new_round():
    w = World(12)
    told = []
    for day in range(0, 30):
        w.now = W.at(10, days=day)
        before = len(w.private())
        await w.run()
        told += [(day, text.split()[0].rstrip(">")) for _c, text in w.private()[before:]]
    assert told == [(0, "<term.notice"), (9, "<term.alert"), (16, "<term.over")]
    assert w.members.marks == [(HERO, "warn"), (HERO, "alert"), (HERO, "return")]
    assert w.term().out_at == W.at(10, days=16).isoformat() and w.private()[-1][1] == OVER
    w.members.terms[SCOPE, HERO] = Term(started_at=W.at(10, days=30).isoformat(), round=2)
    w.now = W.at(10, days=42)
    await w.run()
    assert w.sends.lines[-1].ref == f"warn|{HERO}|2" and len(w.private()) == 4


async def test_being_out_is_recorded_before_it_is_told_and_stays_when_the_message_does_not_arrive():
    w = World(30, answers=(Delivery.REFUSED,))
    w.members.terms[SCOPE, HERO] = started(30, alerted_at=W.at(days=-9).isoformat())
    seen = []

    async def look():
        seen.append(w.term().out_at)

    w.channel.before = look
    await w.run()
    assert seen[0] == w.now.isoformat() == w.term().out_at
    assert (SENT_TERM, f"return|{HERO}|1|refused", False) in w.sends.seen()
    w.now = W.at(15)
    await w.run()
    assert len(w.private()) == 1                        # once a day
    w.now, w.channel.answers = W.at(10, days=1), [Delivery.DELIVERED]
    await w.run()
    assert [text for _c, text in w.private()] == [OVER, OVER]


async def test_somebody_out_who_cannot_be_reached_is_given_up_on_and_stays_out():
    w = gone_out(answers=(Delivery.REFUSED,))
    w.configs.data[SCOPE]["owner_alert"] = None
    for day in range(5):
        w.now = W.at(10, days=day)
        await w.run()
    assert len(w.private()) == 2 and w.term().out_at == W.at(10).isoformat()
    assert w.members.marks == [(HERO, "return")]


async def test_a_line_left_by_a_run_that_was_cut_does_not_keep_a_member_in():
    w = gone_out()
    w.sends.add(Sent(SCOPE, "-", SENT_TERM, "2031-03-08", ref=f"return|{HERO}|1"), at=W.at(8).isoformat(), ok=True)
    await w.run()
    assert w.term().out_at == w.now.isoformat() and w.private() == []


async def test_who_is_already_out_is_told_even_when_the_tokens_are_down():
    w = World(30)
    w.members.terms[SCOPE, HERO] = started(30, out_at=W.at(8).isoformat())
    w.tokens.broken = {"of_hero"}
    await w.run()
    assert w.private() == [(f"contact-{HERO}", OVER)] and w.failures() == []


async def test_a_mark_another_run_made_is_not_told_by_this_one():
    w = World(30)
    w.members.terms[SCOPE, HERO] = started(30, alerted_at=W.at(days=-9).isoformat())

    async def mark_term(*args, **kw):
        return False

    w.members.mark_term = mark_term
    await w.run()
    assert w.channel.sent == [] and w.sends.lines == []


async def test_what_is_left_is_what_the_member_did_not_finish():
    w = World(12)
    w.tokens.rows = [replace(credit("k1", 30), complete=True)]
    await w.run()
    assert "missing=<together Kites|Lamps>" in w.private()[0][1] and w.names == [SCOPE, SCOPE]
    w = World(12)
    w.members.exams[SCOPE, HERO] = {"kites": "2031-02-01", FINAL_EXAM: "2031-02-02"}
    await w.run()
    assert "missing=<together Knots|Lamps>" in w.private()[0][1]


async def test_who_finished_the_path_has_no_clock():
    w = World(40)
    w.members.exams[SCOPE, HERO] = dict.fromkeys(("knots", "kites", "lamps"), "2031-02-01")
    await w.run()
    w.members.terms[SCOPE, HERO] = started(40, alerted_at=W.at(days=-10).isoformat())
    await w.run()
    assert w.channel.sent == [] and w.term().out_at is None


async def test_who_is_not_active_or_has_no_clock_is_not_written_to():
    w = World(40, people=(member(state=STATE_BLOCKED), member(THIRD)))
    await w.run()
    assert w.channel.sent == [] and w.sends.lines == [] and w.failures() == []


# ── two runs, a restart and a channel that fails ─────────────────────────────────────────────────────

async def test_of_two_runs_at_once_one_sends():
    for days in (12, 21, 30):
        w = World(days)
        if days == 30:
            w.members.terms[SCOPE, HERO] = started(30, alerted_at=W.at(days=-9).isoformat())
        await asyncio.gather(*(w.run() for _ in range(4)))
        assert len(w.private()) == 1, days
        assert sum(n for step, _r, n in w.steps() if step != "team") == 1


@pytest.mark.parametrize("answer", [Delivery.UNSURE, TimeoutError("contact-secret"), None, True],
                         ids=["unsure", "raised", "none", "true"])
async def test_a_message_whose_answer_was_lost_is_never_sent_again(answer):
    w = World(12, answers=(answer,))
    await w.run()
    assert w.term().warned_at is None and w.steps() == [("warn", "unsure", 1)]
    w.now += timedelta(seconds=900)
    await w.run()
    assert w.term().warned_at is None and len(w.private()) == 1       # it may still be in the hands of a run
    w.now += timedelta(seconds=1)
    await w.run()
    assert w.term().warned_at == w.now.isoformat() and len(w.private()) == 1
    assert w.sends.seen() == [(SENT_TERM, f"warn|{HERO}|1", False)]


async def test_an_application_may_have_a_lost_answer_tried_again_the_next_day():
    for asked in (1, "true", False):
        w = World(12, answers=(Delivery.UNSURE,))
        await w.run(repeat_unsure=asked)
        assert w.sends.seen() == [(SENT_TERM, f"warn|{HERO}|1", False)]
    w = World(12, answers=(Delivery.UNSURE, Delivery.DELIVERED))
    await w.run(repeat_unsure=True)
    assert w.sends.seen() == [(SENT_TERM, f"warn|{HERO}|1|refused", False)]
    assert w.steps() == [("warn", "refused", 1)]
    w.now = W.at(10, days=1)
    await w.run(repeat_unsure=True)
    assert len(w.private()) == 2 and w.term().warned_at == w.now.isoformat()


async def test_a_refused_message_is_tried_once_a_day_and_then_counts_as_given():
    w = World(12, answers=(Delivery.REFUSED,))
    for day, hour, tries, marked in ((0, 10, 1, False), (0, 15, 1, False), (1, 10, 2, False), (1, 18, 2, True),
                                     (2, 10, 2, True)):
        w.now = W.at(hour, days=day)
        await w.run()
        assert (len(w.private()), w.term().warned_at is not None) == (tries, marked), (day, hour)
    assert w.sends.seen() == [(SENT_TERM, f"warn|{HERO}|1|refused", False)] * 2
    assert {line.day for line in w.sends.lines} == {"2031-03-09", "2031-03-10"}
    assert w.steps() == [("warn", "refused", 1)] * 2


async def test_somebody_with_no_way_to_be_reached_does_not_stop_their_clock():
    w = World(12, people=(member(contact="", channel=""),))
    for day in range(3):
        w.now = W.at(10, days=day)
        await w.run()
    assert w.channel.sent == [] and w.term().warned_at is not None
    assert [(line.channel, line.ref) for line in w.sends.lines] == [("-", f"warn|{HERO}|1|refused")] * 2


async def test_a_run_that_was_cut_between_the_booking_and_the_answer_is_not_repeated():
    w = World(12)
    w.sends.broken = {"confirm"}
    await w.run()
    assert w.failures() == ["ConnectionError"] and w.steps() == [("warn", "sent", 1)]
    w.sends.broken, w.now = set(), W.at(11)
    await w.run()
    assert len(w.private()) == 1 and w.term().warned_at == w.now.isoformat()


async def test_a_delivery_whose_mark_was_lost_is_recorded_by_the_next_run():
    w = World(21)
    w.members.broken = {"mark_term"}
    await w.run()
    assert w.term().alerted_at is None and len(w.private()) == 1
    w.members.broken = set()
    await w.run()
    assert w.term().alerted_at == w.now.isoformat() and len(w.private()) == 1


async def test_a_line_with_no_instant_is_a_message_that_left():
    w = World(12)
    w.sends.lines = [Sent(SCOPE, "-", SENT_TERM, "2031-03-08", ref=f"warn|{HERO}|1")]
    w.sends.last_at = lambda scope: asyncio.sleep(0)
    await w.run()
    assert w.channel.sent == [] and w.term().warned_at is not None


# ── the limits of the league ─────────────────────────────────────────────────────────────────────────

def three(days: int = 12, **config: Any) -> World:
    w = World(people=(member(), member(SPONSOR), member(THIRD)), **config)
    for hero in (HERO, SPONSOR, THIRD):
        w.members.terms[SCOPE, hero] = started(days, **(
            {"alerted_at": W.at(days=-9).isoformat()} if days >= 28 else {}))
    return w


@pytest.mark.parametrize("hour, sent", [(8, 0), (9, 1), (19, 1), (20, 0)])
async def test_the_messages_leave_between_two_hours(hour, sent):
    w = World(12)
    w.now = W.at(hour)
    await w.run()
    assert len(w.private()) == sent


async def test_a_pause_stops_everything_and_the_day_has_a_limit():
    w = three(limits={"paused": True})
    await w.run()
    assert w.channel.sent == []
    w = World(30, limits={"paused": True})
    w.members.terms[SCOPE, HERO] = started(30, out_at=W.at(8).isoformat())
    await w.run()
    assert w.channel.sent == []                         # nor is the team told
    w = three(limits={"per_day": 2})
    await w.run()
    assert len(w.private()) == 2
    await w.run()
    assert len(w.private()) == 2
    w.now = W.at(10, days=1)
    await w.run()
    assert len(w.private()) == 3


def a_crowd(ledger: Any, days: int = 12, people: int = 12, **config: Any) -> World:
    """Members who all reached the same step, over a ledger."""
    w = World(people=tuple(member(HERO + n) for n in range(people)), **config)
    for n in range(people):
        w.members.terms[SCOPE, HERO + n] = started(days, **(
            {"alerted_at": W.at(days=-9).isoformat()} if days >= 28 else {}))
    w.sends = ledger()
    return w


LEDGERS = pytest.mark.parametrize("ledger", [W.Sends, InMemorySendLedger], ids=["double", "memory"])


@LEDGERS
@pytest.mark.parametrize("days", [12, 30], ids=["warn", "return"])
@pytest.mark.parametrize("limits, sent", [({"per_day": 3}, 3), ({"per_day": 20, "spacing_s": 120}, 1)],
                         ids=["the_day", "the_spacing"])
@pytest.mark.parametrize("ticks", [2, 4])
async def test_runs_at_the_same_time_keep_the_limits_of_one(ledger, days, limits, sent, ticks):
    w = a_crowd(ledger, days, limits=limits)
    ended = await asyncio.gather(*(w.run() for _ in range(ticks)))
    assert len(w.private()) == sent
    assert sorted(end.value for end in ended) == ["busy"] * (ticks - 1) + ["done"]


@LEDGERS
async def test_a_run_that_begins_while_another_sends_counts_what_that_one_has_in_hand(ledger):
    """Three members are told when the second run comes, and the answer to a fourth is still to arrive."""
    w, ended = a_crowd(ledger, limits={"per_day": 4}), []

    async def another():
        if len(w.channel.sent) == 3:
            w.channel.before = None
            ended.append(await w.run())

    w.channel.before = another
    assert await w.run() is T.TickEnd.DONE
    assert len(w.private()) == 4 and ended == [T.TickEnd.DONE]


@LEDGERS
async def test_a_run_that_finds_another_at_work_stops_and_the_next_one_goes_on(ledger):
    w, ended = a_crowd(ledger, people=4), []

    async def another():
        if len(w.channel.sent) == 1:
            w.channel.before = None
            ended.append(await w.run())

    w.channel.before = another                          # the first run is overtaken at its second member
    assert await w.run() is T.TickEnd.BUSY and ended == [T.TickEnd.DONE]
    assert sorted(w.private()) == [(f"contact-{HERO + n}", w.private()[0][1]) for n in range(4)]
    assert await w.run() is T.TickEnd.DONE and len(w.private()) == 4 and w.failures() == []


@pytest.mark.parametrize("method", ["active_members", "of_kind", "last_at", "count_day", "of_hero"])
async def test_whatever_another_run_does_while_this_one_reads_is_seen(method):
    w = a_crowd(W.Sends, limits={"per_day": 1})
    store = next(store for store in (w.members, w.sends, w.tokens) if hasattr(store, method))
    asked = getattr(store, method)

    async def late(*args):
        setattr(store, method, asked)
        assert await w.run() is T.TickEnd.DONE
        return await asked(*args)

    setattr(store, method, late)
    await w.run()
    assert len(w.private()) == 1 and w.failures() == []


@LEDGERS
async def test_the_rooms_are_under_the_limits_of_one_run_too(ledger):
    w = a_crowd(ledger, 30, people=1, rooms=tuple(room(f"r{n}") for n in range(6)), room_message=True,
                limits={"per_day": 3})
    ended = await asyncio.gather(*(w.run() for _ in range(4)))
    assert len([m for m in w.channel.sent if m[1] != TEAM]) == 3 and T.TickEnd.DONE in ended
    w = a_crowd(ledger, 30, people=1, rooms=tuple(room(f"r{n}") for n in range(6)), room_message=True,
                limits={"per_day": 3})
    w.members.terms[SCOPE, HERO] = started(30, out_at=W.at(8).isoformat())
    await w.sends.record(Sent(SCOPE, "-", SENT_TERM, "2031-03-09", ref=f"return|{HERO}|1", ok=True),
                         at=W.at(8).isoformat())
    ended = await asyncio.gather(*(w.run() for _ in range(4)))
    assert len([m for m in w.channel.sent if m[1] != TEAM]) == 2 and T.TickEnd.DONE in ended


async def test_a_member_or_a_room_that_is_listed_twice_is_not_another_run():
    w = gone_out(rooms=(room("g1"), room("g1")), room_message=True)
    listed = w.members.active_members

    async def twice(scope):
        return [*await listed(scope), *await listed(scope)]

    w.members.active_members = twice
    assert await w.run() is T.TickEnd.DONE
    assert len(w.private()) == 1 and len([m for m in w.channel.sent if len(m) == 4]) == 1


async def test_a_run_says_how_it_ended():
    w = World(12)
    assert [end.value for end in T.TickEnd] == ["done", "busy", "off", "failed"]
    assert await w.run() is T.TickEnd.DONE
    for change in ({"enabled": False}, {"limits": {"paused": True}}):
        assert await World(12, **change).run() is T.TickEnd.OFF
    w.now = W.at(20)
    assert await w.run() is T.TickEnd.OFF
    w.configs.broken = {"read"}
    assert await w.run() is T.TickEnd.FAILED


async def test_what_the_league_already_sent_that_day_counts():
    w = three(limits={"per_day": 2})
    w.sends.add(Sent(SCOPE, "-", SENT_DUE_NOTICE, "2031-03-09", ref="x"), at=W.at(9).isoformat(), ok=True)
    await w.run()
    assert len(w.private()) == 1


async def test_the_messages_leave_one_at_a_time():
    w = three(limits={"spacing_s": 300})
    for seconds, sent in ((0, 1), (299, 1), (300, 2), (599, 2), (600, 3)):
        w.now = W.at(10) + timedelta(seconds=seconds)
        await w.run()
        assert len(w.private()) == sent, seconds


async def test_a_refusal_spends_the_spacing_and_not_the_limit():
    w = three(limits={"per_day": 1})
    w.channel.answers = [Delivery.REFUSED, Delivery.DELIVERED]
    await w.run()
    assert len(w.private()) == 2 and w.steps() == [("warn", "refused", 1), ("warn", "sent", 1)]
    w = three(limits={"spacing_s": 60})
    w.channel.answers = [Delivery.REFUSED, Delivery.DELIVERED]
    await w.run()
    assert len(w.private()) == 1


async def test_nobody_goes_out_before_there_is_room_to_tell_them():
    w = three(30, limits={"spacing_s": 300})
    await w.run()
    assert [w.term(h).out_at is None for h in (SPONSOR, THIRD, HERO)] == [False, True, True]
    assert not any(m[1] == TEAM for m in w.channel.sent)               # the count is not whole yet
    for k in (1, 2):
        w.now = W.at(10) + timedelta(seconds=300 * k)
        await w.run()
    assert [m[-1] for m in w.channel.sent if m[1] == TEAM] == [says("team.term", n="3")]
    w = three(30, limits={"per_day": 1})
    await w.run()
    assert [m[-1] for m in w.channel.sent if m[1] == TEAM] == [says("team.term", n="1")]
    assert w.term(HERO).out_at is None


async def test_only_a_return_that_waits_for_the_spacing_holds_the_count_back():
    for terms in ({HERO: started(30, out_at=W.at(8).isoformat())},                       # out, and not told yet
                  {HERO: started(30, out_at=W.at(8, days=-1).isoformat()), THIRD: started(12)}):
        w = World(people=(member(), member(THIRD)), limits={"spacing_s": 300})
        for hero, term in terms.items():
            w.members.terms[SCOPE, hero] = term
        w.sends.add(Sent(SCOPE, "-", SENT_DUE_NOTICE, "2031-03-09", ref="x"), at=W.at(10).isoformat(), ok=True)
        w.now = W.at(10, minute=1)
        await w.run()
        assert [m[1] for m in w.channel.sent] == [TEAM]


async def test_once_somebody_waits_the_tokens_of_the_others_are_not_read():
    w = World(people=(member(), member(THIRD)), limits={"spacing_s": 300})
    for hero in (HERO, THIRD):
        w.members.terms[SCOPE, hero] = started(30, warned_at=W.at(8, days=-9).isoformat(),
                                               alerted_at=W.at(8, days=-8).isoformat())
    w.sends.add(Sent(SCOPE, "-", SENT_DUE_NOTICE, "2031-03-09", ref="x"), at=W.at(10).isoformat(), ok=True)
    w.now = W.at(10, minute=1)
    await w.run()
    assert w.channel.sent == [] and len(w.tokens.asked) == 1


async def test_the_last_send_is_compared_whatever_the_zone_it_was_stored_in():
    for stored, sent in ((W.at(10).astimezone(timezone.utc).isoformat(), 0), ("2031-03-09T10:00:00", 0),
                         ("2031-03-09T09:00:00", 1),
                         (W.at(9).astimezone(timezone.utc).isoformat(), 1)):
        w = World(12, limits={"spacing_s": 300})
        w.sends.add(Sent(SCOPE, "-", SENT_DUE_NOTICE, "2031-03-08", ref="x"), at=stored, ok=True)
        w.now = W.at(10, minute=1)
        await w.run()
        assert len(w.private()) == sent, stored


# ── the rooms and the team ───────────────────────────────────────────────────────────────────────────

def room(group: str, *, scope: str = SCOPE, **kw: Any) -> Room:
    return Room(scope, f"id-{group}", **{"kind": ROOM_OF_TITLE, "title": 3, "channel": "whatsapp", "group": group,
                                         "state": ROOM_OPEN, **kw})


ROOMS = (room("g1"), room("g2"), room("g3", title=2), room("g4", channel="telegram"), room("g5", state=ROOM_CLOSED),
         room("g6", kind=ROOM_OF_COURSE), room(""), room("g7", scope=OTHER))


def gone_out(**kw: Any) -> World:
    w = World(30, **kw)
    w.members.terms[SCOPE, HERO] = started(30, alerted_at=W.at(days=-9).isoformat())
    return w


async def test_the_rooms_of_the_title_hear_one_line_a_day_without_a_name():
    w = gone_out(rooms=ROOMS, room_message=True)
    await w.run()
    said = [m for m in w.channel.sent if len(m) == 4]
    assert said == [(SCOPE, "whatsapp", g, says("term.room_over")) for g in ("g1", "g2")]
    assert [(line.kind, line.ref, line.day, line.channel, line.contact, line.ok) for line in w.sends.lines
            if line.kind == SENT_TERM_ROOM] == [("prazo_sala", f"{g}:2031-03-09", "2031-03-09", "whatsapp", "", True)
                                                for g in ("g1", "g2")]
    assert ("room", "sent", 2) in w.steps()
    for hours in (1, 24):
        w.now = W.at(10) + timedelta(hours=hours)
        await w.run()
    assert len([m for m in w.channel.sent if len(m) == 4]) == 2


async def test_the_rooms_hear_nothing_unless_the_company_says():
    w = gone_out(rooms=ROOMS)
    await w.run()
    assert not [m for m in w.channel.sent if len(m) == 4]


@pytest.mark.parametrize("answer", [Delivery.REFUSED, Delivery.UNSURE, TimeoutError("g1")],
                         ids=["refused", "unsure", "raised"])
@pytest.mark.parametrize("repeat", [False, True])
async def test_a_room_that_did_not_take_the_line_hears_nothing_more_that_day(answer, repeat):
    w = gone_out(rooms=(room("g1"),), room_message=True, answers=(Delivery.DELIVERED, answer))
    await w.run(repeat_unsure=repeat)
    w.now = W.at(12)
    await w.run(repeat_unsure=repeat)
    assert len([m for m in w.channel.sent if len(m) == 4]) == 1
    assert (SENT_TERM_ROOM, "g1:2031-03-09", False) in w.sends.seen()


async def test_a_room_under_the_limits_waits_and_one_that_fails_does_not_stop_the_others():
    w = gone_out(rooms=ROOMS, room_message=True, limits={"per_day": 2})
    await w.run()
    assert [m[2] for m in w.channel.sent if len(m) == 4] == ["g1"]

    w = gone_out(rooms=ROOMS, room_message=True)
    listed = w.rooms.list

    async def strays(scope, **asked):
        return [room("g0", scope=OTHER), *await listed(scope, **asked)]

    w.rooms.list = strays
    await w.run()
    assert [m[2] for m in w.channel.sent if len(m) == 4] == ["g1", "g2"] and w.failures() == ["LeagueDataError"]
    assert any(m[1] == TEAM for m in w.channel.sent)


async def test_the_team_is_told_how_many_went_out_since_they_were_last_told():
    w = three(30)
    w.members.terms[SCOPE, THIRD] = started(27, alerted_at=W.at(days=-6).isoformat())
    await w.run()
    line = next(e for e in w.sends.lines if e.kind == SENT_TEAM_NOTICE)
    assert (line.kind, line.ref, line.day, line.channel, line.contact, line.ok) == (
        "aviso_dono", "prazo:2031-03-09", "2031-03-09", "-", TEAM, True)
    await w.run()
    w.now = W.at(10, days=1)
    await w.run()
    w.now = W.at(10, days=2)
    await w.run()
    assert [m[-1] for m in w.channel.sent if m[1] == TEAM] == [says("team.term", n="2"), says("team.term", n="1")]


async def test_a_notice_to_the_team_that_did_not_arrive_is_counted_again_the_next_day():
    w = gone_out(answers=(Delivery.DELIVERED, Delivery.REFUSED, Delivery.DELIVERED))
    await w.run()
    w.now = W.at(15)
    await w.run()
    assert len([m for m in w.channel.sent if m[1] == TEAM]) == 1
    w.now = W.at(10, days=1)
    await w.run()
    assert [m[-1] for m in w.channel.sent if m[1] == TEAM] == [says("team.term", n="1")] * 2


async def test_another_notice_to_the_team_is_not_this_one():
    for ref, ok, told in (("room:1", True, True), ("prazo:2031-03-08", False, True),
                          ("prazo:2031-03-08", True, False)):
        w = World(30)
        w.members.terms[SCOPE, HERO] = started(30, out_at=W.at(8).isoformat())
        w.sends.add(Sent(SCOPE, "-", SENT_TEAM_NOTICE, "2031-03-08", ref=ref), at=W.at(9).isoformat(), ok=ok)
        await w.run()
        assert any(m[1] == TEAM for m in w.channel.sent) is told, (ref, ok)


async def test_a_line_to_the_team_with_no_instant_says_nothing_about_when():
    w = gone_out()
    w.sends.lines = [Sent(SCOPE, "-", SENT_TEAM_NOTICE, "2031-03-08", ref="prazo:2031-03-08", ok=True)]
    w.sends.last_at = lambda scope: asyncio.sleep(0)
    await w.run()
    assert any(m[1] == TEAM for m in w.channel.sent) and w.failures() == []


async def test_with_nobody_out_the_lines_to_the_team_are_not_read():
    w = World(12)
    await w.run()
    assert w.sends.asked == [SENT_TERM]


@pytest.mark.parametrize("block", [None, {}, {"contact_id": ""}, {"contact_id": None}, "x"],
                         ids=["none", "empty", "blank", "null", "text"])
async def test_with_no_contact_for_the_team_the_count_waits(block):
    w = gone_out()
    w.configs.data[SCOPE]["owner_alert"] = block
    await w.run()
    assert not any(line.kind == SENT_TEAM_NOTICE for line in w.sends.lines) and w.failures() == []


async def test_the_notice_to_the_team_is_not_under_the_limit_of_the_day():
    w = gone_out(limits={"per_day": 1, "spacing_s": 300})
    await w.run()
    assert [m[1] for m in w.channel.sent] == [f"contact-{HERO}", TEAM]


# ── what cannot be read, and whose it is ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data", [None, {}, {"term": {"enabled": True}}, rules(enabled=False), rules(hour=30)],
                         ids=["none", "empty", "no_path", "off", "crooked"])
async def test_a_company_without_a_deadline_is_one_read(data):
    w = World(40)
    w.configs.data = {} if data is None else {SCOPE: data}
    w.sends.broken, w.members.broken = {"last_at", "of_kind"}, {"active_members"}
    await w.run()
    assert w.events.told == [] and w.channel.sent == []


async def test_a_member_who_cannot_be_read_does_not_stop_the_others():
    w = three()
    w.members.terms[SCOPE, SPONSOR] = Term(started_at="the other day")
    listed, of_hero = w.members.active_members, w.tokens.of_hero

    async def with_a_stray(scope):
        return [replace((await listed(scope))[0], scope=OTHER), *await listed(scope)]

    async def another_ones(scope, hero):
        return [credit("k1", hero=SPONSOR)] if hero == THIRD else await of_hero(scope, hero)

    w.members.active_members, w.tokens.of_hero = with_a_stray, another_ones
    await w.run()
    assert [contact for contact, _t in w.private()] == [f"contact-{HERO}"]
    assert sorted(w.failures()) == ["LeagueDataError", "LeagueDataError", "TermUnreadable"]
    assert w.events.of(T.TERM_FAILED)[0] == {"scope": SCOPE, "error": "LeagueDataError"}


@pytest.mark.parametrize("store, method", [
    ("configs", "read"), ("sends", "last_at"), ("sends", "of_kind"), ("sends", "count_day"),
    ("members", "active_members")])
async def test_a_run_never_raises_and_sends_nothing_it_is_not_sure_of(store, method):
    w = World(12)
    getattr(w, store).broken = {method}
    await w.run()
    assert w.failures() == ["ConnectionError"] and w.channel.sent == []
    await w.run(events=None)


async def test_a_run_says_whose_it_is_and_in_what_zone():
    w = World(12)
    for scope in ("", " ", None):
        await w.run(scope)
    w.now = datetime(2031, 3, 9, 10)
    await w.run()
    assert w.failures() == ["LeagueDataError"] * 4 and w.channel.sent == []


async def test_the_lines_and_the_configuration_of_another_company_are_not_read():
    w = World(12)
    stray = Sent(OTHER, "-", SENT_TERM, "2031-03-09", ref="x", sent_at=W.at().isoformat())
    w.sends.of_kind = lambda scope, kind: asyncio.sleep(0, [stray])
    await w.run()
    assert w.failures() == ["LeagueDataError"] and w.channel.sent == []

    w = World(12)
    w.configs.data[OTHER] = rules()
    w.members.put(member(scope=OTHER, contact="contact-other"))
    w.members.terms[OTHER, HERO] = started(12)
    await w.run(OTHER)
    assert [m[:2] for m in w.channel.sent] == [(OTHER, "contact-other")] and w.term().warned_at is None
    await w.run()
    assert [m[:2] for m in w.channel.sent][1:] == [(SCOPE, f"contact-{HERO}")]


async def test_what_is_told_never_says_who():
    w = three(30, room_message=True, rooms=(room("g1"),))
    w.channel.answers = [Delivery.DELIVERED, TimeoutError("Ana Prado"), Delivery.REFUSED, Delivery.DELIVERED]
    w.members.terms[SCOPE, 7] = Term(started_at="Ana Prado")
    w.members.put(member(7))
    await w.run()
    assert w.events.told == [
        ("term_failed", {"scope": SCOPE, "error": "TermUnreadable"}),
        ("term_step", {"scope": SCOPE, "step": "return", "result": "refused", "n": 1}),
        ("term_step", {"scope": SCOPE, "step": "return", "result": "sent", "n": 1}),
        ("term_step", {"scope": SCOPE, "step": "return", "result": "unsure", "n": 1}),
        ("term_step", {"scope": SCOPE, "step": "room", "result": "sent", "n": 1}),
        ("term_step", {"scope": SCOPE, "step": "team", "result": "sent", "n": 1})]
    assert hero_code(HERO) not in repr(w.sends.lines) and "contact-" not in repr(w.sends.lines)


async def test_the_day_is_the_one_of_the_company():
    w = World(12)
    w.now = W.at(19).astimezone(timezone(timedelta(hours=9)))         # it is already the 10th there, 7 in the morning
    await w.run(limits={**LIMITS, "hour": (0, 23)}, defaults=replace(RULES, hour=7))
    assert [line.day for line in w.sends.lines] == ["2031-03-10"] and w.now.date() == date(2031, 3, 10)
