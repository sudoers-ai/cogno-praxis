"""The waiting list of a room: who is told that it opened, how many at a time, what happens to a message that
did not arrive, and the one notice the team gets about a room that is still to be opened."""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.memory import InMemoryPeople, InMemoryWaitingListStore
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    ROOM_ENTRY, ROOM_FULL, ROOM_OPEN, ROOM_PLANNED, SENT_ROOM_NOTICE, SENT_TEAM_NOTICE, WAIT_JOINED, WAIT_OPEN,
    WAIT_TOLD, Member, Room, Sent,
)
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.workers import waiting_list
from cogno_praxis.league.workers._base import settings
from cogno_praxis.league.workers.waiting_list import WaitingListWorker, WaitingRules, enroll, mark_joined
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_workers import (
    CHANNEL, SCOPE, ZONE, Clock, Config, Heard, Ledger, Members, Outbox, Rooms, Waits, lowest,
)

RULES = WaitingRules(at_once=50, max_refusals=2, pause_s=(3.0, 5.0), team_gap=timedelta(hours=30), hours=(9, 18),
                     grace_s=480)
OPEN = Room(scope=SCOPE, id="room-3", title=3, channel=CHANNEL, group="room-3", state=ROOM_OPEN,
            invite="https://example.org/in/3")
FREE = {"limits": {"per_day": 50, "spacing_s": 0}}


class App:
    def __init__(self, data=None, *rooms: Room, rules=RULES, **more) -> None:
        self.clock, self.sender, self.heard = Clock(), Outbox(), Heard()
        self.waits, self.ledger, self.config = Waits(), Ledger(), Config(FREE if data is None else data)
        self.members, self.rooms = Members(), Rooms(*(rooms or (OPEN,)))
        self.rules, self.more = rules, more

    def worker(self, **more) -> WaitingListWorker:
        return WaitingListWorker(**{**dict(
            waits=self.waits, rooms=self.rooms, members=self.members, config=self.config, ledger=self.ledger,
            sender=self.sender, texts=marker_texts(waiting_list.TEXTS), language="en", now=self.clock,
            rules=self.rules, events=self.heard, sleep=self.clock.sleep, draw=lowest), **self.more, **more})

    async def join(self, *heroes: int, title: int = 3, band: int = 5, state: str = "active") -> None:
        for hero in heroes:
            self.members.all.append(Member(scope=SCOPE, hero=hero, contact=f"c-{hero}", channel=CHANNEL,
                                           title=title, age_band=band, state=state))
            await enroll(self.waits, scope=SCOPE, hero=hero, contact=f"c-{hero}", title=title, channel=CHANNEL,
                         at=self.clock.ahead(seconds=1).isoformat())

    def told(self) -> "list[str]":
        return [sent[2] for sent in self.sender.sent]

    def open_waits(self) -> "list[int]":
        return [wait.hero for wait in self.waits.all if wait.state == WAIT_OPEN]


def _ref(app: App, hero: int, room: str = "room-3") -> str:
    since = next(w.since for w in app.waits.all if w.hero == hero)
    since = datetime.fromisoformat(since).astimezone(timezone.utc).isoformat()
    return f"{room}:{hashlib.sha256(f'{hero}:{since}'.encode()).hexdigest()[:12]}"


# ── who is told, and in what order ───────────────────────────────────────────────────────────────────

async def test_a_room_that_opens_tells_who_waits_the_first_to_arrive_first():
    app = App()
    await app.join(71, 70, 72)
    assert await app.worker().release(SCOPE, OPEN) == 3
    assert app.sender.sent == [("contact", SCOPE, c, says("rooms.opened", link=OPEN.invite))
                               for c in ("c-71", "c-70", "c-72")]
    assert app.open_waits() == []
    assert {(w.state, w.room) for w in app.waits.all} == {(WAIT_TOLD, "room-3")}
    assert [(line.kind, line.contact, line.ref, line.ok, line.day) for line in app.ledger.lines] == [
        ("aviso_sala", c, _ref(app, int(c[2:])), True, "2031-05-06") for c in ("c-71", "c-70", "c-72")]
    assert app.heard == [("waiting_released", {"scope": SCOPE, "channel": CHANNEL, "title": 3, "n": 3})]


@pytest.mark.parametrize("change", [
    {"title": None}, {"state": ROOM_PLANNED}, {"state": ROOM_FULL}, {"invite": ""}, {"kind": ROOM_ENTRY}],
    ids=["no title", "planned", "full", "no invitation", "entry"])
async def test_a_room_that_is_not_open_tells_nobody(change):
    app = App()
    await app.join(70)
    assert await app.worker().release(SCOPE, replace(OPEN, **change)) == 0
    app.rooms.all = [replace(OPEN, **change)]
    await app.worker().release_due(SCOPE)
    assert app.sender.sent == app.ledger.lines == app.heard == []


async def test_only_who_waits_for_this_title_on_this_channel():
    app = App()
    await app.join(70, title=4)
    await app.join(71)
    await enroll(app.waits, scope=SCOPE, hero=72, contact="c-72", title=3, channel="telegram", at="2031-01-01")
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-71"]


@pytest.mark.parametrize("change", [
    {"age_band": 1}, {"age_band": 6}, {"state": "blocked"}, {"state": "pending"}, {"contact": "c-90"}],
    ids=["the youngest", "a band the company added", "blocked", "pending", "somebody else's wait"])
async def test_who_may_not_have_a_room_keeps_waiting_and_the_next_is_told(change):
    app = App({**FREE, "bands": {"no_room": [6]}})
    await app.join(70, 71)
    app.members.all[0] = replace(app.members.all[0], **change)
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-71"] and app.open_waits() == [70]


async def test_a_wait_of_nobody_the_league_knows_is_told_nothing():
    app = App()
    await app.join(70)
    app.members.all = []
    assert await app.worker().release(SCOPE, OPEN) == 0
    app.members.all = [Member(scope=SCOPE, hero=70, contact="", state="active", age_band=5)]
    app.waits.all = [replace(app.waits.all[0], contact="")]
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.sender.sent == []


async def test_another_company_sees_nothing():
    app = App()
    await app.join(70)
    app.members.all.append(Member(scope="scope-2", hero=70, contact="c-70", state="active"))
    assert await app.worker().release("scope-2", replace(OPEN, scope="scope-2")) == 0
    with pytest.raises(LeagueDataError, match="room_of_another"):
        await app.worker().release("scope-2", OPEN)
    for scope, room in (("", OPEN), (" ", OPEN), (SCOPE, replace(OPEN, channel="")), (SCOPE, replace(OPEN, id=""))):
        with pytest.raises(LeagueDataError, match="destination_required"):
            await app.worker().release(scope, room)
    for ask in (app.worker().release_due, app.worker().tell_owners):
        with pytest.raises(LeagueDataError, match="destination_required"):
            await ask("")
    assert app.sender.sent == []


async def test_a_clock_with_no_zone_tells_nobody():
    app = App()
    await app.join(70)
    app.clock.when = app.clock.when.replace(tzinfo=None)
    with pytest.raises(LeagueDataError, match="zone_required"):
        await app.worker().release(SCOPE, OPEN)
    assert app.sender.sent == []


# ── how many ─────────────────────────────────────────────────────────────────────────────────────────

async def test_the_day_takes_so_many_and_the_next_day_the_others():
    app = App({"limits": {"per_day": 4, "spacing_s": 0}})
    await app.join(*range(70, 76))
    worker = app.worker()
    assert [await worker.release(SCOPE, OPEN) for _ in range(2)] == [4, 0]
    app.clock.ahead(days=1)
    assert await worker.release(SCOPE, OPEN) == 2
    assert app.told() == [f"c-{n}" for n in range(70, 76)]


async def test_a_paused_league_tells_nobody_and_loses_nobody():
    app = App({"limits": {"per_day": 4, "spacing_s": 0, "paused": True},
               "owner_alert": {"contact_id": "team-1"}}, OPEN, replace(OPEN, id="room-4", state=ROOM_PLANNED))
    await app.join(70, 71)
    await app.worker().release_due(SCOPE)
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == [] and app.open_waits() == [70, 71]


async def test_two_messages_are_as_far_apart_as_the_company_says():
    app = App({"limits": {"per_day": 9, "spacing_s": 40}})
    await app.join(70, 71)
    worker = app.worker()
    assert await worker.release(SCOPE, OPEN) == 1
    app.clock.ahead(seconds=39)
    assert await worker.release(SCOPE, OPEN) == 0
    app.clock.ahead(seconds=1)
    assert await worker.release(SCOPE, OPEN) == 1
    assert app.told() == ["c-70", "c-71"] and app.clock.slept == []


async def test_one_call_never_tells_the_whole_list_and_waits_between_two_people():
    draws = []

    def draw(low, high):
        draws.append((low, high))
        return [4.5, -1.0, 99.0][len(draws) - 1]

    app = App(rules=replace(RULES, at_once=4), draw=draw)
    await app.join(*range(70, 80))
    begin = app.clock()
    assert await app.worker().release(SCOPE, OPEN) == 4
    assert draws == [(3.0, 5.0)] * 3
    assert app.clock.slept == [4.5, 3.0, 5.0]       # a draw out of its range is held at the end of it
    assert [line.sent_at for line in app.ledger.lines] == [
        (begin + timedelta(seconds=s)).isoformat() for s in (0, 4.5, 7.5, 12.5)]


async def test_who_does_not_answer_counts_among_the_tries_of_a_call():
    app = App(rules=replace(RULES, at_once=3))
    await app.join(*range(70, 80))
    app.sender.always = Delivery.REFUSED
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.told() == ["c-70", "c-71", "c-72"] and len(app.clock.slept) == 2


async def test_a_call_that_reaches_the_next_day_stops():
    app = App({"limits": {"per_day": 5, "spacing_s": 0}})
    await app.join(70, 71, 72)
    app.clock.when = datetime(2031, 5, 6, 23, 59, 56, tzinfo=ZONE)
    assert await app.worker().release(SCOPE, OPEN) == 2
    assert app.told() == ["c-70", "c-71"]


async def test_a_room_takes_no_more_people_than_it_has_places_for():
    room = replace(OPEN, capacity=3)
    app = App(None, room)
    await app.join(*range(70, 76))
    worker = app.worker()
    assert await worker.release(SCOPE, room) == 3
    await mark_joined(app.waits, room, hero=70, at="2031-05-06T15:00:00-05:00")
    assert await worker.release(SCOPE, room) == 0           # joined or only told, the place is taken
    assert await worker.release(SCOPE, replace(room, capacity=4)) == 1
    assert await worker.release(SCOPE, replace(room, capacity=2)) == 0
    assert app.told() == ["c-70", "c-71", "c-72", "c-73"]


@pytest.mark.parametrize("call", ["count_day", "last_at", "of_kind", "reserve"])
async def test_a_ledger_that_does_not_answer_tells_nobody(call):
    app = App()
    await app.join(70)
    app.ledger.fails = {call}
    await app.worker().release_due(SCOPE)
    assert app.sender.sent == [] and app.open_waits() == [70]
    assert app.heard == [("waiting_failed", {"scope": SCOPE, "channel": CHANNEL, "title": 3, "error": "Down"})]


def _answers(value):
    async def ask(*_, **__):
        return value
    return ask


@pytest.mark.parametrize("call, value", [
    ("count_day", None), ("count_day", -1), ("count_day", "0"), ("count_day", True), ("count_day", 2),
    ("last_at", "yesterday"), ("last_at", "2031-05-06T10:00:00"), ("last_at", 7),
    ("of_kind", None), ("of_kind", ()), ("of_kind", ["line"]),
    ("of_kind", [Sent(scope="scope-2", channel=CHANNEL, kind=SENT_ROOM_NOTICE)]),
    ("of_kind", [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_TEAM_NOTICE)]),
], ids=range(13))
async def test_a_ledger_that_cannot_be_read_is_not_an_empty_one(call, value):
    app = App()
    await app.join(70)
    setattr(app.ledger, call, _answers(value))
    await app.worker().release_due(SCOPE)
    assert app.sender.sent == []
    assert app.heard.of("waiting_failed")[0]["error"] == "LeagueDataError"


@pytest.mark.parametrize("value", [None, -1, "0"], ids=["none", "below zero", "text"])
async def test_a_room_that_cannot_count_who_is_in_it_lets_nobody_in(value):
    app = App(None, replace(OPEN, capacity=9))
    await app.join(70)
    app.waits.occupancy = _answers(value)
    await app.worker().release_due(SCOPE)
    assert app.sender.sent == [] and app.heard.of("waiting_failed")


async def test_a_configuration_that_cannot_be_read_tells_nobody():
    app = App(["limits"])
    await app.join(70)
    await app.worker().release_due(SCOPE)
    assert app.sender.sent == [] and app.heard.of("waiting_failed")
    app.config.by_scope = {}            # one that was never written is the engine's own
    assert await app.worker().release(SCOPE, OPEN) == 1


# ── a message that did not arrive ────────────────────────────────────────────────────────────────────

async def test_who_refuses_does_not_hold_the_others_and_is_tried_so_many_times():
    app = App()
    await app.join(70, 71)
    app.sender.answers = [Delivery.REFUSED]
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.open_waits() == [70]
    assert [(line.contact, line.ref, line.ok) for line in app.ledger.lines] == [
        ("c-70", _ref(app, 70) + "|refused", False), ("c-71", _ref(app, 71), True)]
    app.sender.always = Delivery.REFUSED
    for _ in range(4):
        await app.worker().release(SCOPE, OPEN)
    assert app.told() == ["c-70", "c-71", "c-70"]
    assert app.heard.of("waiting_notice") == [
        {"scope": SCOPE, "channel": CHANNEL, "title": 3, "outcome": "refused"}] * 2
    # another room of the same title asks again: the count is of one room
    assert await app.worker().release(SCOPE, replace(OPEN, id="room-9")) == 0
    assert app.told()[-1] == "c-70" and len(app.told()) == 4


async def test_a_refusal_costs_nothing_of_the_day():
    app = App({"limits": {"per_day": 1, "spacing_s": 0}})
    await app.join(70, 71)
    app.sender.answers = [Delivery.REFUSED]
    assert await app.worker().release(SCOPE, OPEN) == 0     # one place in the day, and 70 is the first
    assert await app.worker().release(SCOPE, OPEN) == 1


@pytest.mark.parametrize("answer", [Delivery.UNSURE, None, True, OSError("cut")], ids=range(4))
async def test_an_answer_that_was_lost_is_asked_again_after_the_others(answer):
    app = App({"limits": {"per_day": 2, "spacing_s": 0}})
    await app.join(70, 71, 72)
    app.sender.answers = [answer]
    assert await app.worker().release(SCOPE, OPEN) == 1
    for _ in range(3):
        assert await app.worker().release(SCOPE, OPEN) == 0     # it may have arrived: the day is full
    app.clock.ahead(days=1)
    assert await app.worker().release(SCOPE, OPEN) == 2
    assert app.told() == ["c-70", "c-71", "c-72", "c-70"] and app.open_waits() == []
    assert app.heard.of("waiting_notice") == [
        {"scope": SCOPE, "channel": CHANNEL, "title": 3, "outcome": "unsure"}]
    assert [(line.ref, line.ok) for line in app.ledger.lines if line.contact == "c-70"] == [
        (_ref(app, 70) + "|unsure", False), (_ref(app, 70), True)]


@pytest.mark.parametrize("n, minutes", [(12, 1), (12, 20), (40, 30)], ids=["a minute", "20 minutes", "half an hour"])
async def test_a_channel_that_was_down_for_a_while_loses_nobody(n, minutes):
    app = App({"limits": {"per_day": 20, "spacing_s": 0}}, rules=replace(RULES, at_once=2, max_refusals=4))
    await app.join(*range(1, n + 1))
    begin, got = app.clock(), set()

    async def to_contact(scope, contact, text):
        if app.clock() - begin < timedelta(minutes=minutes):
            raise ConnectionError("down")
        got.add(contact)
        return Delivery.DELIVERED
    app.sender.to_contact = to_contact
    for _ in range(60):
        await app.worker().release_due(SCOPE)
        app.clock.ahead(minutes=3)
    for _ in range(80):
        await app.worker().release_due(SCOPE)
        app.clock.ahead(hours=1)
    assert len(got) == n and app.open_waits() == []


@pytest.mark.parametrize("outcome", [Delivery.UNSURE, Delivery.REFUSED], ids=["no answer", "refused"])
async def test_who_is_never_reached_does_not_hold_the_ones_behind(outcome):
    app = App({"limits": {"per_day": 20, "spacing_s": 0}}, rules=replace(RULES, at_once=2, max_refusals=4))
    await app.join(*range(1, 31))
    tries = []

    async def to_contact(scope, contact, text):
        tries.append(contact)
        return outcome if int(contact[2:]) <= 20 else Delivery.DELIVERED
    app.sender.to_contact = to_contact
    for _ in range(24 * 8):
        await app.worker().release_due(SCOPE)
        app.clock.ahead(hours=1)
    assert app.open_waits() == list(range(1, 21))
    assert {tries.count(f"c-{n}") for n in range(1, 21)} == {4}         # and then it is for a person
    assert {tries.count(f"c-{n}") for n in range(21, 31)} == {1}


async def test_who_was_tried_the_least_is_tried_first():
    app = App(rules=replace(RULES, at_once=2, max_refusals=9))
    await app.join(70, 71, 72)
    app.sender.always = Delivery.UNSURE
    for _ in range(4):
        await app.worker().release(SCOPE, OPEN)
    assert app.told() == ["c-70", "c-71", "c-72", "c-70", "c-71", "c-72", "c-70", "c-71"]


async def test_an_answer_that_was_lost_is_one_of_the_day_and_keeps_the_time_between_two():
    app = App({"limits": {"per_day": 2, "spacing_s": 0}}, OPEN, replace(OPEN, id="room-4", title=4))
    await app.join(70, title=4)
    await app.join(71, 72)
    app.sender.answers = [Delivery.UNSURE]
    assert await app.worker().release(SCOPE, app.rooms.all[1]) == 0
    assert app.heard.of("waiting_released") == []
    assert await app.worker().release(SCOPE, OPEN) == 1         # the other of the two
    assert app.told() == ["c-70", "c-71"]
    lines = app.ledger.lines
    lines[:] = [replace(line, day="2031-05-05") if line.contact == "c-70" else line for line in lines]
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-70", "c-71", "c-72"]

    app = App({"limits": {"per_day": 9, "spacing_s": 40}})
    await app.join(70, 71)
    app.sender.answers = [Delivery.UNSURE]
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.told() == ["c-70"]
    app = App({"limits": {"per_day": 9, "spacing_s": 40}}, repeat_unsure=True)
    await app.join(70, 71)
    app.sender.answers = [Delivery.UNSURE]
    await app.worker().release(SCOPE, OPEN)
    assert app.told() == ["c-70", "c-71"]                       # there it is no send at all

    app = App({"limits": {"per_day": 1, "spacing_s": 0}}, repeat_unsure=True)
    await app.join(70)
    app.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day="2031-05-06", contact="c-8",
                             ref="room-8:0123456789ab", sent_at="2031-05-06T09:00:00-05:00")]
    assert await app.worker().release(SCOPE, OPEN) == 1


async def test_an_answer_that_was_lost_holds_its_place():
    room = replace(OPEN, capacity=1)
    app = App(None, room)
    await app.join(70, 71)
    app.sender.always = Delivery.UNSURE
    for _ in range(5):
        assert await app.worker().release(SCOPE, room) == 0
    assert app.told() == ["c-70", "c-70"]                       # its own, also when it is tried no more
    # Whoever may have the link needs no other place to be told again.
    app = App(None, room)
    await app.join(70, 71)
    app.sender.answers = [Delivery.UNSURE]
    assert [await app.worker().release(SCOPE, room) for _ in range(3)] == [0, 1, 0]
    assert app.told() == ["c-70", "c-70"]


async def test_the_weaker_option_repeats_it_as_a_refusal():
    app = App({"limits": {"per_day": 2, "spacing_s": 0}}, repeat_unsure=True)
    await app.join(70, 71, 72)
    app.sender.answers = [Delivery.UNSURE, Delivery.DELIVERED, Delivery.UNSURE]
    assert await app.worker().release(SCOPE, OPEN) == 1         # it takes no place in the day
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert await app.worker().release(SCOPE, OPEN) == 1         # 70 has no try left, and holds nobody
    assert app.told() == ["c-70", "c-71", "c-70", "c-72"]
    assert [line.ref.endswith("|refused") for line in app.ledger.lines] == [True, False, True, False]


@pytest.mark.parametrize("value", [1, "true", None, "yes"], ids=str)
async def test_only_the_boolean_arms_the_weaker_option(value):
    app = App({"limits": {"per_day": 1, "spacing_s": 0}}, repeat_unsure=value)
    await app.join(70)
    app.sender.answers = [Delivery.UNSURE]
    for _ in range(2):
        await app.worker().release(SCOPE, OPEN)
    assert app.told() == ["c-70"]                               # it was the one of the day


@pytest.mark.parametrize("weaker, mark", [(False, "|unsure"), (True, "|refused")], ids=["as it comes", "weaker"])
async def test_a_fall_between_the_booking_and_the_answer_is_an_answer_that_was_lost(weaker, mark):
    app = App(repeat_unsure=weaker)
    await app.join(70)
    booked = Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day="2031-05-06", contact="c-70",
                  ref=_ref(app, 70), sent_at=app.clock().isoformat())
    app.ledger.lines = [booked]
    app.clock.ahead(seconds=RULES.grace_s)
    if not weaker:                                              # it may still be on its way in another process
        assert await app.worker().release(SCOPE, OPEN) == 0 and app.ledger.lines == [booked]
    app.clock.ahead(seconds=1)
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert [(line.ref, line.ok) for line in app.ledger.lines] == [
        (_ref(app, 70) + mark, False), (_ref(app, 70), True)]


async def test_a_booking_that_may_be_on_its_way_holds_its_place():
    room = replace(OPEN, capacity=1)
    app = App(None, room)
    await app.join(70, 71)
    app.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day="2031-05-06", contact="c-70",
                             ref=_ref(app, 70), sent_at=app.clock().isoformat())]
    assert await app.worker().release(SCOPE, room) == 0 and app.sender.sent == []


async def test_what_the_weaker_option_repeats_is_one_of_the_tries():
    app = App(repeat_unsure=True)
    await app.join(70)
    line = Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day="2031-05-06", contact="c-70",
                ref=_ref(app, 70), sent_at="2031-05-06T09:00:00-05:00")
    app.ledger.lines = [replace(line, ref=line.ref + "|refused"), line]
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.sender.sent == [] and [line.ref[-8:] for line in app.ledger.lines] == ["|refused"] * 2


async def test_the_other_runner_that_booked_first_is_the_one_that_sends():
    app = App()
    await app.join(70, 71)
    ref, at = _ref(app, 70), app.clock().isoformat()
    line = Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day=at[:10], contact="c-70", ref=ref)
    held = app.ledger.lines
    app.ledger.of_kind = _answers([])           # read before the other booked it
    held.append(replace(line, sent_at=at))
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-71"]


async def test_a_fall_after_the_delivery_is_mended_without_a_second_message():
    app = App()
    await app.join(70, 71)
    app.waits.fails = {"mark_told"}
    await app.worker().release_due(SCOPE)
    assert app.told() == ["c-70"] and app.open_waits() == [70, 71] and app.heard.of("waiting_failed")
    app.waits.fails = set()
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-70", "c-71"] and app.open_waits() == []
    assert app.waits.all[0].told_at == app.ledger.lines[0].sent_at


# ── the lines from before a reference had the person in it ───────────────────────────────────────────

def _old(contact: str, ok: bool, at: str = "2031-05-06T14:30:00-05:00", ref: str = "room-3") -> Sent:
    return Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_ROOM_NOTICE, day=at[:10], contact=contact, ref=ref,
                ok=ok, sent_at=at)


async def test_the_refusals_of_an_older_ledger_still_count():
    app = App()
    await app.join(70, 71, 72)
    app.ledger.lines = [_old("c-70", False), _old("c-70", False), _old("c-71", False),
                        _old("c-72", False, ref="room-8"), _old("c-72", False, ref="room-8")]
    app.clock.ahead(hours=1)
    assert await app.worker().release(SCOPE, OPEN) == 2
    assert app.told() == ["c-71", "c-72"]


async def test_who_an_older_ledger_says_was_told_is_not_told_again():
    app = App()
    await app.join(70, 71)
    app.ledger.lines = [_old("c-70", True), _old("c-71", True, at="2031-05-06T13:59:59-05:00")]
    app.clock.ahead(hours=1)
    assert await app.worker().release(SCOPE, OPEN) == 1
    # 71 got on the list after that line, so it is about a wait that is over
    assert app.told() == ["c-71"]
    assert app.waits.all[0].told_at == "2031-05-06T14:30:00-05:00"


async def test_a_line_from_the_same_second_as_the_wait_is_about_it():
    app = App()
    await app.join(70)
    app.ledger.lines = [_old("c-70", True, at=app.waits.all[0].since)]
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.sender.sent == [] and app.open_waits() == []


async def test_a_wait_with_no_date_is_told_once_too():
    app = App()
    await app.join(70, 71)
    app.waits.all = [replace(wait, since=None) for wait in app.waits.all]
    app.ledger.lines = [_old("c-70", True, at="2030-01-01T00:00:00-05:00")]
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-71"] and app.open_waits() == []


async def test_who_gets_on_the_list_again_is_told_again():
    app = App()
    await app.join(70)
    assert await app.worker().release(SCOPE, OPEN) == 1
    app.clock.ahead(days=2)
    await app.join(70)
    assert app.open_waits() == [70]
    assert await app.worker().release(SCOPE, replace(OPEN, id="room-9")) == 1       # the next one of the title
    app.clock.ahead(days=2)
    await app.join(70)
    assert await app.worker().release(SCOPE, OPEN) == 1
    assert app.told() == ["c-70"] * 3


async def test_the_same_wait_written_in_another_zone_is_the_same():
    app = App()
    await app.join(70)
    app.sender.always = Delivery.UNSURE
    for _ in range(2):
        await app.worker().release(SCOPE, OPEN)
    since = datetime.fromisoformat(app.waits.all[0].since)
    app.waits.all = [replace(app.waits.all[0], since=since.astimezone(timezone(timedelta(hours=3))).isoformat())]
    assert await app.worker().release(SCOPE, OPEN) == 0
    assert app.told() == ["c-70", "c-70"]                       # the two tries there are


# ── the pass over every room ─────────────────────────────────────────────────────────────────────────

async def test_one_room_that_fails_does_not_stop_the_others_nor_what_comes_after():
    app = App(None, replace(OPEN, id="room-1", title=1), OPEN)
    await app.join(70, title=1)
    await app.join(71)
    asked, seen = app.waits.waiting, []

    async def waiting(scope, title, channel):
        if title == 1:
            raise RuntimeError("c-70")
        return await asked(scope, title, channel)

    async def after(scope):
        seen.append((scope, app.told()))
        raise KeyError("c-71")

    app.waits.waiting = waiting
    await app.worker(after_release=after).release_due(SCOPE)
    assert app.told() == ["c-71"] and seen == [(SCOPE, ["c-71"])]
    assert app.heard.of("waiting_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "title": 1, "error": "RuntimeError"},
        {"scope": SCOPE, "channel": "", "title": None, "error": "KeyError"}]


async def test_a_room_that_is_not_open_is_not_looked_at():
    app = App(None, replace(OPEN, id="room-1", channel="", state=ROOM_PLANNED))
    await app.worker().release_due(SCOPE)
    assert app.heard == []


async def test_it_works_with_nobody_to_hear_of_it():
    app = App(events=None)
    await app.join(70)
    await app.worker().release_due(SCOPE)
    assert app.told() == ["c-70"]


# ── on the list, and in the room ─────────────────────────────────────────────────────────────────────

async def test_a_person_has_one_wait_on_a_channel_and_keeps_their_place():
    waits = Waits()
    first = await enroll(waits, scope=SCOPE, hero=70, contact="c-70", title=3, channel=CHANNEL, at="2031-01-01")
    again = await enroll(waits, scope=SCOPE, hero=70, contact="c-70", title=3, channel=CHANNEL, at="2031-02-02")
    assert again == first and len(waits.all) == 1
    assert (first.state, first.since, first.title) == ("esperando", "2031-01-01", 3)
    moved = await enroll(waits, scope=SCOPE, hero=70, contact="c-70", title=4, channel=CHANNEL, at="2031-02-02")
    assert (moved.since, moved.title) == ("2031-02-02", 4) and waits.all == [moved]
    for missing in ({"scope": ""}, {"contact": ""}, {"channel": " "}):
        with pytest.raises(LeagueDataError, match="destination_required"):
            await enroll(waits, **{**dict(scope=SCOPE, hero=71, contact="c", title=3, channel=CHANNEL,
                                          at="2031-01-01"), **missing})


async def test_the_first_message_in_the_room_says_who_got_there():
    app = App()
    await app.join(70)
    at = "2031-05-07T08:00:00-05:00"
    for room in (replace(OPEN, kind=ROOM_ENTRY), replace(OPEN, title=None), replace(OPEN, title=5)):
        assert await mark_joined(app.waits, room, hero=70, at=at) is None
    assert app.open_waits() == [70]
    joined = await mark_joined(app.waits, OPEN, hero=70, at=at)
    assert (joined.state, joined.joined_at) == (WAIT_JOINED, at)
    assert await mark_joined(app.waits, OPEN, hero=99, at=at) is None


class _IgnoresTheTitle(InMemoryWaitingListStore):
    """What the protocol forbids: it writes on the wait a person has on the channel, whatever its title is."""

    def _change(self, scope, hero, title, channel, **new):
        for person in self._people._of(scope):
            if person.waits[channel].hero == hero:
                return super()._change(scope, hero, person.waits[channel].title, channel, **new)
        return None


async def _of(store):
    people = InMemoryPeople()
    await people.register(SCOPE, "c-70", "Ana")
    return store(people)


@pytest.mark.parametrize("store, kept", [
    (lambda people: Waits(), True), (InMemoryWaitingListStore, True), (_IgnoresTheTitle, False)], ids=[
        "double", "memory", "a store that ignores the title"])
async def test_who_goes_up_while_a_message_is_on_its_way_stays_on_the_list_of_the_new_title(store, kept):
    higher = replace(OPEN, id="room-4", title=4, group="room-4", invite="https://example.org/in/4")
    app = App(None, OPEN, higher)
    app.waits = await _of(store)
    await app.join(70)

    async def goes_up_and_asks_again(scope, contact, text):
        app.sender.to_contact = arrives
        app.members.all[0] = replace(app.members.all[0], title=4)
        await enroll(app.waits, scope=SCOPE, hero=70, contact="c-70", title=4, channel=CHANNEL,
                     at=app.clock.ahead(seconds=1).isoformat())
        return await arrives(scope, contact, text)
    arrives, app.sender.to_contact = app.sender.to_contact, goes_up_and_asks_again
    assert await app.worker().release(SCOPE, OPEN) == 1
    waiting = [(wait.hero, wait.state) for wait in await app.waits.waiting(SCOPE, 4, CHANNEL)]
    assert waiting == ([(70, WAIT_OPEN)] if kept else [])
    # Nor does going into the room of the title they had, whose link they got.
    joined = await mark_joined(app.waits, OPEN, hero=70, at=app.clock().isoformat())
    assert (joined is None) is kept
    assert await app.worker().release(SCOPE, higher) == int(kept)
    assert app.sender.sent[1:] == ([("contact", SCOPE, "c-70", says("rooms.opened", link=higher.invite))] if kept
                                   else [])


# ── the team ─────────────────────────────────────────────────────────────────────────────────────────

def _planned(name: str, title: int, minimum: int = 2) -> Room:
    return Room(scope=SCOPE, id=name, title=title, channel=CHANNEL, state=ROOM_PLANNED, minimum=minimum)


async def _team(*rooms: Room, **more) -> App:
    app = App({**FREE, "owner_alert": {"contact_id": "team-1"}}, *rooms, **more)
    for room in rooms:
        await app.join(*(room.title * 100 + n for n in range(2)), title=room.title)
    return app


def _ready(title: int, n: int = 2) -> str:
    return says("team.waiting_ready", n=str(n), title=f"<title {title}>")


async def test_the_team_is_told_once_that_enough_people_wait_for_a_room():
    app = await _team(_planned("room-5", 5))
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == [("contact", SCOPE, "team-1", _ready(5))]
    line, = app.ledger.lines
    assert (line.kind, line.contact, line.ref, line.ok, line.day) == (
        "aviso_dono", "team-1", "room-5", True, "2031-05-06")
    assert app.heard == [("waiting_team_told", {"scope": SCOPE, "channel": CHANNEL, "title": 5, "n": 2})]
    app.clock.ahead(days=4)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 1


@pytest.mark.parametrize("change", [
    {"minimum": 3}, {"state": ROOM_OPEN}, {"title": None}, {"kind": ROOM_ENTRY}],
    ids=["too few", "already open", "no title", "entry"])
async def test_a_room_that_is_not_due_says_nothing_to_the_team(change):
    app = await _team(_planned("room-5", 5))
    app.rooms.all = [replace(app.rooms.all[0], **change)]
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == app.ledger.lines == []


async def test_rooms_that_are_ready_together_are_told_apart_and_each_with_its_own_day():
    app = await _team(_planned("room-5", 5), _planned("room-6", 6))
    # a notice of something else, to the same contact, holds none of them
    app.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_TEAM_NOTICE, ref="batch-1", ok=True,
                             day="2031-05-06", contact="team-1", sent_at=app.clock().isoformat())]
    worker = app.worker()
    for _ in range(2):
        await worker.tell_owners(SCOPE)
    await app.join(690, title=6)
    app.clock.when = datetime(2031, 5, 7, 14, 0, tzinfo=ZONE)       # a day later: not thirty hours
    await worker.tell_owners(SCOPE)
    assert [sent[3] for sent in app.sender.sent] == [_ready(5)]
    app.clock.when = datetime(2031, 5, 8, 10, 0, tzinfo=ZONE)
    await worker.tell_owners(SCOPE)
    assert [sent[3] for sent in app.sender.sent] == [_ready(5), _ready(6, n=3)]


async def test_the_time_between_two_notices_ends_at_the_very_second():
    app = await _team(_planned("room-5", 5), _planned("room-6", 6), rules=replace(RULES, team_gap=timedelta(hours=2)))
    await app.worker().tell_owners(SCOPE)
    begin = app.clock()
    app.clock.when = begin + timedelta(hours=2, seconds=-1)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 1
    app.clock.when = begin + timedelta(hours=2)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 2


@pytest.mark.parametrize("hour, told", [(8, 0), (9, 1), (17, 1), (18, 0), (0, 0)])
async def test_the_team_is_told_in_its_hours(hour, told):
    app = await _team(_planned("room-5", 5))
    app.clock.when = app.clock.when.replace(hour=hour)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == told


@pytest.mark.parametrize("block", [None, {}, {"contact_id": ""}, {"contact_id": None}, {"contact_id": ["x"]},
                                   {"contact_id": True}, "team-1"], ids=range(7))
async def test_with_nobody_to_tell_the_notice_is_still_due(block):
    app = await _team(_planned("room-5", 5))
    app.config.by_scope[SCOPE] = {**FREE, "owner_alert": block}
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == app.ledger.lines == []
    app.config.by_scope[SCOPE] = {**FREE, "owner_alert": {"contact_id": 4242}}      # an id may be a number
    await app.worker().tell_owners(SCOPE)
    assert app.told() == ["4242"]


async def test_a_notice_that_was_refused_is_tried_again_another_day():
    app = await _team(_planned("room-5", 5))
    app.sender.answers = [Delivery.REFUSED]
    await app.worker().tell_owners(SCOPE)
    app.clock.ahead(hours=1)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 1
    assert app.heard == [("waiting_notice", {"scope": SCOPE, "channel": CHANNEL, "title": 5, "outcome": "refused"})]
    app.clock.when = datetime(2031, 5, 8, 10, 0, tzinfo=ZONE)
    await app.worker().tell_owners(SCOPE)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 2
    assert await app.ledger.was_told(SCOPE, "aviso_dono", "room-5")


async def test_a_notice_whose_answer_was_lost_is_made_again_after_the_same_time():
    app = await _team(_planned("room-5", 5))
    app.sender.answers = [ConnectionError("cut")]
    begin = app.clock()
    for _ in range(60 * 24):
        await app.worker().tell_owners(SCOPE)
        app.clock.ahead(hours=1)
    assert [sent[3] for sent in app.sender.sent] == [_ready(5)] * 2
    line = app.ledger.of(SENT_TEAM_NOTICE)[-1]
    assert (line.ref, line.ok) == ("room-5", True)
    assert datetime.fromisoformat(line.sent_at) - begin >= RULES.team_gap


# ── who the team is told about, because nobody else can reach them ───────────────────────────────────

async def _gave_up(*heroes: int, **more) -> App:
    """Everybody was tried as many times as there are, and no answer came back."""
    app = App({**FREE, "owner_alert": {"contact_id": "team-1"}}, **more)
    await app.join(*heroes)
    app.sender.always = Delivery.UNSURE
    for _ in range(RULES.max_refusals):
        await app.worker().release_due(SCOPE)
    app.sender.always = Delivery.DELIVERED
    app.sender.sent.clear()
    return app


def _unsure(n: int, title: int = 3) -> str:
    return says("team.waiting_unsure", n=str(n), title=f"<title {title}>")


async def test_the_team_is_told_once_how_many_the_invitation_did_not_surely_reach():
    app = await _gave_up(70, 71)
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == [("contact", SCOPE, "team-1", _unsure(2))]
    line = app.ledger.of(SENT_TEAM_NOTICE)[-1]
    assert (line.contact, line.ref, line.ok, line.day) == ("team-1", "room-3|unanswered", True, "2031-05-06")
    assert app.heard[-1] == ("waiting_unanswered", {"scope": SCOPE, "channel": CHANNEL, "title": 3, "n": 2})
    app.clock.when = datetime(2031, 5, 9, 10, 0, tzinfo=ZONE)
    await app.worker().release_due(SCOPE)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 1 and app.open_waits() == [70, 71]       # they wait for the next room too
    # Somebody else, on another day, is told of; and nobody the team put in the room is.
    app.sender.always = Delivery.UNSURE
    await app.join(72)
    for _ in range(2):
        await app.worker().release_due(SCOPE)
    await mark_joined(app.waits, OPEN, hero=70, at="2031-05-09T10:00:00-05:00")
    app.sender.sent.clear()
    await app.worker().tell_owners(SCOPE)
    assert [sent[3] for sent in app.sender.sent] == [_unsure(2)]


async def test_who_said_no_or_still_has_a_try_is_not_told_to_the_team():
    app = App({**FREE, "owner_alert": {"contact_id": "team-1"}})
    await app.join(70, 71)
    app.sender.answers = [Delivery.REFUSED, Delivery.UNSURE, Delivery.REFUSED]
    await app.worker().release(SCOPE, OPEN)
    await app.worker().tell_owners(SCOPE)
    assert "team-1" not in app.told()
    # The last try of 71 is refused after the other had no answer: it may have arrived, and it is over.
    app.members.all = [member for member in app.members.all if member.hero == 71]
    await app.worker().release(SCOPE, OPEN)
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent[-1][2:] == ("team-1", _unsure(1))


@pytest.mark.parametrize("lost", [Delivery.REFUSED, Delivery.UNSURE, TimeoutError("lost")], ids=range(3))
async def test_the_notice_about_them_is_made_again_when_it_may_not_have_arrived(lost):
    app = await _gave_up(70)
    app.sender.answers = [lost]
    await app.worker().tell_owners(SCOPE)
    app.clock.ahead(hours=1)
    await app.worker().tell_owners(SCOPE)
    assert len(app.sender.sent) == 1
    app.clock.when = datetime(2031, 5, 8, 10, 0, tzinfo=ZONE)
    for _ in range(2):
        await app.worker().tell_owners(SCOPE)
    assert [sent[3] for sent in app.sender.sent] == [_unsure(1)] * 2


async def test_the_notice_about_them_keeps_the_hours_the_gap_and_the_pause_of_the_team():
    app = await _gave_up(70)
    kept = app.clock.when
    for change in ({"hour": 8}, {"hour": 18}):
        app.clock.when = kept.replace(**change)
        await app.worker().tell_owners(SCOPE)
    app.clock.when = kept
    app.config.by_scope[SCOPE] = {"limits": {"paused": True}, "owner_alert": {"contact_id": "team-1"}}
    await app.worker().tell_owners(SCOPE)
    app.config.by_scope[SCOPE] = FREE
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == []
    app.config.by_scope[SCOPE] = {**FREE, "owner_alert": {"contact_id": "team-1"}}
    app.rooms.all = [_planned("room-5", 5), OPEN]
    await app.join(500, 501, title=5)
    await app.worker().tell_owners(SCOPE)                      # one notice, whatever it is about
    assert [sent[3] for sent in app.sender.sent] == [_ready(5)]
    app.clock.ahead(hours=30)
    app.clock.when = app.clock.when.replace(hour=12)
    app.clock.ahead(days=1)
    await app.worker().tell_owners(SCOPE)
    assert [sent[3] for sent in app.sender.sent] == [_ready(5), _unsure(1)]


@pytest.mark.parametrize("call", ["record", "of_kind"])
async def test_a_notice_that_cannot_be_booked_is_not_sent(call):
    app = await _team(_planned("room-5", 5))
    app.ledger.fails = {call}
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == [] and app.heard.of("waiting_failed")[0]["error"] == "Down"


async def test_a_line_with_no_time_holds_the_notice_back():
    app = await _team(_planned("room-5", 5), _planned("room-6", 6))
    app.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_TEAM_NOTICE, ref="room-6", day="2030-01-01")]
    await app.worker().tell_owners(SCOPE)
    assert app.sender.sent == [] and len(app.heard.of("waiting_failed")) == 2


async def test_a_title_with_no_word_is_said_by_its_number():
    class Wordless:
        def word(self, group, name):
            raise KeyError(name)

    app = await _team(_planned("room-5", 5))
    texts = marker_texts(waiting_list.TEXTS)
    texts._words = {"en": Wordless()}
    await app.worker(texts=texts).tell_owners(SCOPE)
    assert app.sender.sent[0][3] == says("team.waiting_ready", n="2", title="5")


# ── what it is built with ────────────────────────────────────────────────────────────────────────────

def test_the_texts_it_asks_for():
    assert [(t.key, t.audience, t.fields, t.editable) for t in waiting_list.TEXTS] == [
        ("rooms.opened", "private", ("link",), True), ("team.waiting_ready", "team", ("n", "title"), False),
        ("team.waiting_unsure", "team", ("n", "title"), False)]


def test_a_package_without_the_texts_stops_the_start():
    with pytest.raises(PackRefused):
        App().worker(texts=marker_texts(waiting_list.TEXTS[:1]))


@pytest.mark.parametrize("wrong", [
    {"at_once": 0}, {"at_once": True}, {"at_once": 1.5}, {"max_refusals": 0}, {"max_refusals": None},
    {"pause_s": (0, 5)}, {"pause_s": (6, 5)}, {"pause_s": (1, float("inf"))}, {"pause_s": ("1", 5)},
    {"pause_s": (float("nan"), 5)}, {"team_gap": timedelta(0)}, {"team_gap": timedelta(hours=-1)},
    {"hours": (9, 9)}, {"hours": (-1, 9)}, {"hours": (9, 25)}, {"hours": (9.0, 18)}, {"hours": (18, 9)},
    {"grace_s": -1}, {"grace_s": float("nan")}, {"grace_s": True}, {"grace_s": "60"}, {"grace_s": float("inf")},
], ids=range(22))
def test_a_pace_that_is_none_is_refused(wrong):
    with pytest.raises(ValueError):
        replace(RULES, **wrong)


def test_the_pace_has_no_default():
    with pytest.raises(TypeError):
        WaitingRules()
    with pytest.raises(FrozenInstanceError):
        RULES.at_once = 99
    assert replace(RULES, at_once=1, max_refusals=1, pause_s=(1, 1), hours=(0, 24), grace_s=0).hours == (0, 24)


async def test_a_company_that_wrote_nothing_down_has_an_empty_configuration():
    assert await settings(Config(), SCOPE) == {} and await settings(Config({"a": 1}), SCOPE) == {"a": 1}
    for unreadable in ([], "", 0):
        with pytest.raises(LeagueDataError, match="config_unreadable"):
            await settings(Config(unreadable), SCOPE)
