"""The check of who joins an entry group: who is written to, how many at a time, what the team is told, and that
a doubt writes to nobody."""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta

import pytest

from cogno_praxis.league.deadline import TermConfig
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    BLOCK_RECEPTION, ROOM_ENTRY, ROOM_OF_COURSE, ROOM_OPEN, ROOM_PLANNED, SENT_PACKAGE, SENT_RECEPTION_NOTICE,
    SENT_RECEPTION_TEAM, SUBJECT_CERTIFICATE, SUBJECT_RECEPTION, SUBJECT_WELCOME, Batch, Member, QueueItem, Room,
    Sent, Term,
)
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.workers import reception
from cogno_praxis.league.workers.day_welcome import Joined, record_joins
from cogno_praxis.league.workers.pace import PaceRules, fraction_of, person_digest
from cogno_praxis.league.workers.reception import (
    BAND, NO_CERTIFICATE, NOT_MEASURED, OK, TEAM, Known, ReceptionConfig, ReceptionNumbers, ReceptionRules,
    ReceptionWorker, Standing, before_the_check, is_reception, notice_ref, reception_change, reception_config,
    reception_limits, standing_of, was_told, written_block,
)
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_workers import (
    CHANNEL, SCOPE, ZONE, Batches, Clock, Config, Down, Heard, Ledger, Members, Outbox, Queue, Rooms, lowest,
    over_memory, stopped_before_the_save,
)

GROUP, SINCE = "room-a", "2031-05-06T12:00:00-05:00"
NUMBERS = ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 8, 50), grace_hours=(30, 5, 60),
                           max_removals_day=(2, 0, 7))
PACE = PaceRules(per_day=40, pause_s=(6.0, 9.0), gap_parts=(0.5, 2.0))
RULES = ReceptionRules(numbers=NUMBERS, pace=PACE, hours=(9, 18), cut_after=timedelta(minutes=6))
BLOCK = {"check": True, "check_since": SINCE, "write_first": True}
NOTICE = says("reception.notice")


def data(limits=None, **block) -> dict:
    return {"entry": {"enabled": True}, "owner_alert": {"contact_id": "team-1"}, "limits": limits or {},
            "reception": {**BLOCK, **block}}


def forms(channel: str, address: str) -> "tuple[str, ...]":
    """Two ways of writing a number, for the tests: with and without the 0 in front."""
    bare = address.lstrip("0")
    return ("0" + bare, bare) if channel == CHANNEL else (address,)


class Directory(dict):
    """The contacts of the application, by the address they were written with."""

    async def find(self, scope, channel, address):
        found = self.get(address)
        if isinstance(found, Exception):
            raise found
        return found


def told_team(*who: str, outcome: str = "delivered") -> str:
    return says("team.reception", who=f"<people {'|'.join(who)} +0>", notice=f"<outcome {outcome}>")


class World:
    """An entry group of one company. The clock starts at 14:00, two hours after the check was switched on."""

    def __init__(self, config=None, *, rules=RULES, **more) -> None:
        self.clock, self.sender, self.heard = Clock(), Outbox(), Heard()
        self.batches, self.ledger = Batches(), Ledger()
        self.config = Config(data() if config is None else config)
        self.queue, self.members, self.directory = Queue(self.batches), Members(), Directory()
        self.rooms = Rooms(Room(scope=SCOPE, id=GROUP, title=0, channel=CHANNEL, group=GROUP, state=ROOM_OPEN))
        self.rules, self.more, self.term, self._n = rules, more, None, 0
        self.runner = self.worker()

    def _id(self) -> str:
        self._n += 1
        return f"b{self._n}"

    def worker(self, **more) -> ReceptionWorker:
        return ReceptionWorker(**{**dict(
            queue=self.queue, batches=self.batches, config=self.config, ledger=self.ledger, sender=self.sender,
            texts=marker_texts(reception.TEXTS), language="en", now=self.clock, rules=self.rules,
            members=self.members, rooms=self.rooms, directory=self.directory, forms=forms,
            term=lambda data: self.term, events=self.heard, new_batch_id=self._id, sleep=self.clock.sleep,
            draw=lowest), **self.more, **more})

    async def join(self, *numbers: str, group: str = GROUP, name: str = "", channel: str = CHANNEL) -> None:
        for number in numbers:
            await record_joins(self.queue, scope=SCOPE, channel=channel, group=group,
                               members=[Joined(number, name)], at=self.clock().isoformat(),
                               same_number=lambda a, b: a == b, subject=SUBJECT_RECEPTION)
            self.clock.ahead(seconds=1)

    def member(self, number: str, **more) -> None:
        self.members.all.append(Member(**{**dict(scope=SCOPE, hero=len(self.members.all) + 1, contact=number,
                                                 state="active", age_band=5), **more}))

    def written(self) -> "list[str]":
        return [sent[4] for sent in self.sender.to("address")]

    def team(self) -> "list[str]":
        return [sent[3] for sent in self.sender.to("contact")]

    def standings(self) -> dict:
        return {fields["standing"]: fields["n"] for fields in self.heard.of("reception_checked")}


# ── who is written to ────────────────────────────────────────────────────────────────────────────────

async def test_somebody_with_no_certificate_is_told_in_private_and_the_team_is_told_about_them():
    world = World()
    await world.join("5550042", name="Ana")
    at = world.clock().isoformat()
    await world.runner.tick()
    assert world.sender.sent == [("address", SCOPE, CHANNEL, GROUP, "5550042", NOTICE),
                                 ("contact", SCOPE, "team-1", told_team("Ana"))]
    notice, team = world.ledger.lines
    ref = f"room-a:{hashlib.sha256(b'05550042').hexdigest()[:12]}:2031-05-06"
    assert (notice.kind, notice.ref, notice.contact, notice.ok, notice.day) == (
        "recepcao_aviso", ref, "5550042", True, "2031-05-06")
    assert (team.kind, team.ref, team.contact, team.ok, team.day) == (
        "recepcao_equipe", "recepcao:b1", "team-1", True, "2031-05-06")
    assert notice.sent_at == team.sent_at == at
    assert world.batches.saved == [Batch(scope=SCOPE, id="b1", channel=CHANNEL, group=GROUP, subject="recepcao",
                                         size=1, state="enviando", attempts=1, created_at=at)]
    assert [b.state for b in world.batches.all.values()] == ["enviado"] and world.queue.waiting() == []
    assert world.heard == [
        ("reception_told", {"scope": SCOPE, "channel": CHANNEL, "outcome": "delivered"}),
        ("reception_checked", {"scope": SCOPE, "channel": CHANNEL, "standing": NO_CERTIFICATE, "n": 1, "error": ""})]


async def test_a_name_that_is_none_is_the_end_of_the_number():
    world = World()
    await world.join("+1 555-00-42@server-2", name="www.example.org")
    await world.join("5550043")
    world.directory["5550043"] = Known("5550043", team=False, name="Bento")
    await world.runner.tick()
    assert world.team() == [told_team("<unnamed 0042>", "Bento")]


async def test_a_member_and_the_team_are_left_alone():
    asked = []

    async def wrote(*who):
        asked.append(who)

    world = World(wrote_before=wrote)
    world.member("71")
    world.member("72-app")
    world.directory.update({"72": Known("72-app", team=False), "73": Known("73"), "074": Known("x", team=None)})
    await world.join("71", "72", "73", "74")
    await world.runner.tick()
    assert world.sender.sent == world.ledger.lines == asked == [] and world.standings() == {OK: 2, TEAM: 2}
    assert world.queue.waiting() == []


async def test_a_member_is_found_however_the_number_is_written():
    world = World()
    world.member("71")
    await world.join("071")
    await world.runner.tick()
    assert world.sender.sent == [] and world.standings() == {OK: 1}


@pytest.mark.parametrize("change", [{"state": "blocked"}, {"state": "pending_email"}], ids=["blocked", "pending"])
async def test_a_member_who_is_not_active_has_no_certificate(change):
    world = World()
    world.member("71", **change)
    await world.join("71")
    await world.runner.tick()
    assert world.written() == ["71"]


async def test_a_member_whose_time_is_over_has_none_either():
    world = World()
    world.member("71")
    world.member("72")
    world.members.terms[(SCOPE, 1)] = Term(out_at="2031-05-01T09:00:00-05:00")
    await world.join("71", "72")
    await world.runner.tick()
    assert world.written() == []                # there is no deadline in this league
    world.term = TermConfig(warn_day=1, alert_day=2, return_day=3, hour=9)
    await world.join("71", "72")
    await world.runner.tick()
    assert world.written() == ["71"]


async def test_who_joined_before_the_check_is_not_checked():
    world = World(data(check_since="2031-05-06T14:00:01-05:00"))
    await world.join("71", "72")
    await world.runner.tick()
    assert world.written() == ["72"] and world.standings() == {"outside": 1, NO_CERTIFICATE: 1}


async def test_what_waits_for_another_worker_is_not_touched():
    world = World()
    for subject in (SUBJECT_CERTIFICATE, SUBJECT_WELCOME):
        await world.queue.add(QueueItem(scope=SCOPE, channel=CHANNEL, group=GROUP, subject=subject, key="7"),
                              at=world.clock().isoformat())
        await world.batches.save(Batch(scope=SCOPE, id=subject, channel=CHANNEL, group=GROUP, subject=subject))
    for _ in range(3):
        await world.runner.tick()
        world.clock.ahead(minutes=5)
    assert world.sender.sent == world.heard == [] and len(world.queue.waiting()) == 2
    assert [batch.state for batch in world.batches.all.values()] == ["enviando"] * 2
    world.config.by_scope[SCOPE] = "what"               # and what is wrong there is not of this one to say
    await world.runner.tick()
    assert world.heard == []


# ── a minor is never named ───────────────────────────────────────────────────────────────────────────

async def test_a_member_with_no_room_for_their_age_is_only_told_to_the_team_and_never_by_name():
    world = World({**data(), "bands": {"no_room": [6]}})
    world.member("5550042", age_band=1, name="Ana")
    world.member("5550043", age_band=6, name="Bento")
    world.directory["5550042"] = Known("5550042", team=False, name="Ana")
    await world.join("5550042", name="Ana")
    await world.join("5550043", name="Bento")
    await world.runner.tick()
    assert world.written() == []
    assert world.team() == [says("team.reception_band", who="<people <unnamed 0042>|<unnamed 0043> +0>")]
    assert world.ledger.lines[0].ref.startswith("band:room-a:") and not world.ledger.lines[0].ok
    assert [line.kind for line in world.ledger.lines] == ["recepcao_equipe"] * 3
    await world.join("5550042")
    await world.runner.tick()                   # the same day again: the line is there
    assert len(world.team()) == 1


@pytest.mark.parametrize("member", [
    {"age_band": 1, "state": "blocked"}, {"age_band": 1}, {"age_band": 3, "state": "blocked"}],
    ids=["blocked", "time over", "a band the company added"])
async def test_a_minor_with_no_certificate_is_not_named_to_the_team(member):
    world = World({**data(), "bands": {"no_name": [3]}})
    world.member("5550042", **member)
    world.members.terms[(SCOPE, 1)] = Term(out_at="2031-05-01T09:00:00-05:00")
    world.term = TermConfig(warn_day=1, alert_day=2, return_day=3, hour=9)
    world.directory["5550042"] = Known("5550042", team=False, name="Ana")
    await world.join("5550042", name="Ana")
    await world.runner.tick()
    assert world.written() == ["5550042"] and world.team() == [told_team("<unnamed 0042>")]
    assert "Ana" not in str(world.sender.sent) + str(world.heard)


# ── written to first, once ───────────────────────────────────────────────────────────────────────────

async def test_who_never_wrote_in_private_is_written_to_only_with_the_switch():
    asked = []

    async def wrote(scope, channel, address):
        asked.append((scope, channel, address))
        return address == "72-app"

    world = World(data(write_first=False), wrote_before=wrote)
    world.directory["72"] = Known("72-app", team=False)
    await world.join("71", "72")
    await world.runner.tick()
    assert world.written() == ["72"] and asked == [(SCOPE, CHANNEL, "71"), (SCOPE, CHANNEL, "72-app")]
    assert world.team() == ["\n".join([told_team("<unnamed 71>", outcome="refused"), told_team("<unnamed 72>")])]
    assert world.heard.of("reception_told")[0]["outcome"] == "refused"
    assert [(line.contact, line.ok) for line in world.ledger.of(SENT_RECEPTION_NOTICE)] == [("71", False), ("72", True)]


@pytest.mark.parametrize("answer", ["yes", 1, None], ids=str)
async def test_only_a_true_says_that_somebody_wrote(answer):
    async def wrote(*_):
        return answer

    world = World(data(write_first=False), wrote_before=wrote)
    await world.join("71")
    await world.runner.tick()
    await world.worker(wrote_before=None).tick()
    assert world.written() == []


async def _elsewhere(world: World, **ahead) -> None:
    """The same person joins another entry group, some time later."""
    world.clock.ahead(**ahead)
    world.rooms.all.append(replace(world.rooms.all[0], id="room-b", group="room-b"))
    await world.join("71", group="room-b")
    await world.runner.tick()


@pytest.mark.parametrize("answer", [Delivery.DELIVERED, Delivery.REFUSED, Delivery.UNSURE], ids=str)
async def test_the_first_message_to_somebody_is_the_only_one(answer):
    world = World()
    world.sender.answers = [answer]
    await world.join("71")
    await world.runner.tick()
    await _elsewhere(world, days=9)
    assert world.written() == ["71"]
    assert world.team()[1] == told_team("<unnamed 71>", outcome="refused")


async def test_a_package_was_a_first_message_too():
    world = World()
    world.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_PACKAGE, day="2031-01-01", contact="071",
                               ref="b0:7", sent_at="2031-01-01T10:00:00-05:00")]
    await world.join("71", "72")
    await world.runner.tick()
    assert world.written() == ["72"]


async def test_the_weaker_option_writes_again_in_another_group_and_on_another_day():
    world = World(repeat_first=True)
    await world.join("71")
    await world.runner.tick()
    await _elsewhere(world, hours=1)
    assert world.written() == ["71", "71"]
    await world.join("71")
    world.clock.ahead(hours=1)
    await world.runner.tick()
    assert world.written() == ["71", "71"]      # the same group and day
    world.clock.ahead(days=1)
    await world.join("71")
    await world.runner.tick()
    assert world.written() == ["71"] * 3


@pytest.mark.parametrize("value", [1, "true", None], ids=str)
async def test_only_the_boolean_arms_the_weaker_option(value):
    world = World(repeat_first=value)
    await world.join("71")
    await world.runner.tick()
    await _elsewhere(world, days=1)
    assert world.written() == ["71"]


async def test_who_wrote_before_is_told_of_each_group():
    async def wrote(*_):
        return True

    world = World(data(write_first=False), wrote_before=wrote)
    await world.join("71")
    await world.runner.tick()
    await _elsewhere(world, days=1)
    assert world.written() == ["71", "71"]


async def test_the_same_join_twice_is_one_notice():
    world = World()
    await world.join("71", "071")
    await world.runner.tick()
    await world.join("71")
    world.clock.ahead(hours=1)
    await world.runner.tick()
    assert world.written() == ["71"] and len(world.team()) == 1


# ── how many ─────────────────────────────────────────────────────────────────────────────────────────

async def test_a_round_holds_the_others_on_the_queue_and_spends_nothing_of_the_ledger():
    world = World()
    await world.join(*[f"7{n}" for n in range(8)])
    begin = world.clock()
    await world.runner.tick()
    assert world.written() == ["70", "71", "72"]                # the least draw: one fewer than four
    assert world.clock.slept == [6.0, 6.0]
    assert [line.sent_at for line in world.ledger.of(SENT_RECEPTION_NOTICE)] == [
        (begin + timedelta(seconds=6 * n)).isoformat() for n in range(3)]
    waiting = world.queue.waiting()
    assert [item.key for item in waiting] == [f"7{n}" for n in range(3, 8)]
    assert [item.received_at for item in waiting] == [
        datetime(2031, 5, 6, 14, 0, n, tzinfo=ZONE).isoformat() for n in range(3, 8)]
    assert world.standings() == {NO_CERTIFICATE: 3, "held": 5}
    assert world.team() == [told_team("<unnamed 70>", "<unnamed 71>", "<unnamed 72>")]

    last = world.ledger.of(SENT_RECEPTION_NOTICE)[-1]
    free = datetime.fromisoformat(last.sent_at) + timedelta(minutes=20 * (0.5 + 1.5 * fraction_of(last.ref)))
    world.clock.when = free - timedelta(microseconds=1)
    await world.worker().tick()                                 # a restart does not make it shorter
    assert len(world.written()) == 3 and len(world.queue.waiting()) == 5
    assert world.heard.of("reception_failed") == [] and len(world.batches.all) == 1
    world.clock.when = free
    await world.worker().tick()
    assert world.written() == [f"7{n}" for n in range(6)]


async def test_the_company_says_how_many_and_how_long():
    world = World(data(write_batch=2, write_gap_minutes=50), draw=lambda low, high: high)
    await world.join(*[f"7{n}" for n in range(8)])
    await world.runner.tick()
    assert world.written() == ["70", "71", "72"] and world.clock.slept == [9.0, 9.0]
    last = world.ledger.of(SENT_RECEPTION_NOTICE)[-1]
    free = datetime.fromisoformat(last.sent_at) + timedelta(minutes=50 * (0.5 + 1.5 * fraction_of(last.ref)))
    for when, n in ((free - timedelta(seconds=1), 3), (free, 6)):
        world.clock.when = when
        await world.runner.tick()
        assert len(world.written()) == n


async def test_two_groups_of_a_channel_share_the_round_and_the_longest_wait_goes_first():
    world = World()
    world.rooms.all.append(replace(world.rooms.all[0], id="room-b", group="room-b"))
    world.rooms.all.append(replace(world.rooms.all[0], id="room-c", group="room-c", channel="telegram"))
    await world.join("70", "71", group="room-b")
    await world.join("72", "73")
    await world.join("74", group="room-c", channel="telegram")
    await world.runner.tick()
    assert world.written() == ["70", "71", "72", "74"]
    assert [item.key for item in world.queue.waiting()] == ["73"]
    world.clock.ahead(days=1)
    await world.join("75", "76", "77", group="room-b")
    await world.join("78")
    world.queue.items = [item for item in world.queue.items if item.key != "73"]
    await world.runner.tick()
    assert world.written()[4:] == ["75", "76", "77"] and len(world.batches.all) == 4    # room-a is not opened


async def test_the_first_to_join_goes_first_whatever_the_order_of_the_queue():
    world = World(data(write_batch=2))
    await world.join("70", "71", "72")
    world.queue.items.reverse()
    await world.runner.tick()
    assert world.written() == ["70"] and [item.key for item in world.queue.waiting()] == ["71", "72"]


async def test_a_day_has_so_many_and_the_others_wait_for_the_next():
    world = World(rules=replace(RULES, pace=replace(PACE, per_day=1)))
    await world.join("70", "71")
    await world.runner.tick()
    assert world.written() == ["70"]            # a round of one
    world = World(rules=replace(RULES, pace=replace(PACE, per_day=2)))
    await world.join(*[f"7{n}" for n in range(5)])
    await world.runner.tick()
    assert world.written() == ["70", "71"]
    world.clock.ahead(hours=2)
    await world.runner.tick()
    assert len(world.written()) == 2 and len(world.queue.waiting()) == 3 and len(world.batches.all) == 1
    world.clock.ahead(hours=21)
    await world.runner.tick()
    assert world.written() == ["70", "71", "72", "73"]


async def test_a_day_that_another_worker_fills_ends_the_round():
    world = World(rules=replace(RULES, pace=replace(PACE, per_day=4)))
    await world.join("70", "71", "72")

    def package(sent):
        at = world.clock().isoformat()
        world.ledger.lines += [Sent(scope=SCOPE, channel="telegram", kind=SENT_PACKAGE, day=at[:10], contact="9",
                                    ref=f"b0:{len(world.ledger.lines)}", sent_at=at)] * (sent[0] == "address")

    world.sender.before = package
    await world.runner.tick()
    assert world.written() == ["70", "71"] and [item.key for item in world.queue.waiting()] == ["72"]


async def test_who_may_not_be_written_to_takes_nobody_s_place():
    async def wrote(scope, channel, address):
        return address in ("78", "79")

    world = World(data(write_first=False), wrote_before=wrote)
    await world.join(*[f"7{n}" for n in range(10)])
    await world.runner.tick()
    assert world.written() == ["78", "79"] and world.queue.waiting() == []
    assert world.clock.slept == [6.0]


async def test_a_round_that_cannot_start_writes_to_nobody_in_either_group():
    world = World(rules=replace(RULES, pace=replace(PACE, per_day=1)))
    world.rooms.all.append(replace(world.rooms.all[0], id="room-b", group="room-b"))
    await world.join("70")
    await world.runner.tick()
    world.clock.ahead(hours=2)
    await world.join("71")
    await world.join("72", group="room-b")
    await world.runner.tick()
    assert world.written() == ["70"] and len(world.queue.waiting()) == 2
    assert len(world.batches.all) == 1 and world.heard.of("reception_failed") == []


async def test_a_wait_that_reaches_the_night_leaves_the_others_for_the_morning():
    world = World()
    world.clock.when = world.clock.when.replace(hour=17, minute=59, second=48)
    await world.join("70", "71", "72")          # 17:59:51 when the pass starts
    await world.runner.tick()
    assert world.written() == ["70", "71"] and [item.key for item in world.queue.waiting()] == ["72"]


@pytest.mark.parametrize("hour, n", [(8, 0), (9, 1), (17, 1), (18, 0)])
async def test_a_notice_goes_out_in_its_hours(hour, n):
    world = World(data(check_since="2031-05-06T00:00:00-05:00"))
    world.clock.when = world.clock.when.replace(hour=hour)
    await world.join("70")
    await world.runner.tick()
    assert len(world.written()) == n and len(world.queue.waiting()) == 1 - n
    assert len(world.batches.all) == n


async def test_a_pause_holds_everybody_and_loses_nobody():
    world = World(data({"paused": True}))
    await world.join("70")
    await world.runner.tick()
    assert world.sender.sent == [] and world.batches.all == {} and len(world.queue.waiting()) == 1
    world.config.by_scope[SCOPE] = data()
    await world.runner.tick()
    assert world.written() == ["70"]


# ── a check that is off ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("config", [
    data(check=False), data(check="true"), data(check_since=""), data(write_batch=99), {},
    {**data(), "entry": {"enabled": False}}, {**data(), "limits": {"paused": True}, "entry": {}},
], ids=["off", "not a boolean", "no instant", "malformed", "none", "no entry", "paused too"])
async def test_switched_off_the_joins_are_let_go_and_nobody_is_written_to(config):
    world = World(config)
    await world.join("70")
    await world.runner.tick()
    assert world.sender.sent == world.ledger.lines == world.queue.waiting() == []
    assert [batch.state for batch in world.batches.all.values()] == ["enviado"]


@pytest.mark.parametrize("change", [
    {"state": ROOM_PLANNED}, {"kind": ROOM_ENTRY}, {"kind": ROOM_OF_COURSE}, {"group": ""}, {"group": "room-z"}],
    ids=["planned", "the gate", "a course", "no group", "another group"])
async def test_a_group_that_is_no_entry_group_is_let_go(change):
    world = World()
    world.rooms.all = [replace(world.rooms.all[0], **change)]
    await world.join("70")
    await world.runner.tick()
    assert world.sender.sent == world.queue.waiting() == []


@pytest.mark.parametrize("contact", ["", None], ids=["empty", "none"])
async def test_with_no_contact_the_person_is_told_and_the_team_is_not(contact):
    world = World({**data(), "owner_alert": {"contact_id": contact}})
    await world.join("70")
    await world.runner.tick()
    assert world.written() == ["70"] and world.team() == [] and world.ledger.of(SENT_RECEPTION_TEAM) == []


# ── a message that did not arrive ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, outcome", [
    (Delivery.REFUSED, "refused"), (Delivery.UNSURE, "unsure"), (True, "unsure"), (OSError("70"), "unsure")],
    ids=range(4))
async def test_a_notice_that_did_not_arrive_is_said_to_the_team_and_not_sent_again(answer, outcome):
    world = World()
    world.sender.answers = [answer]
    await world.join("70")
    await world.runner.tick()
    await world.join("70")
    world.clock.ahead(hours=1)
    await world.runner.tick()
    assert world.written() == ["70"] and world.team() == [told_team("<unnamed 70>", outcome=outcome)]
    assert [line.ok for line in world.ledger.of(SENT_RECEPTION_NOTICE)] == [False]


async def test_who_could_not_be_booked_is_not_written_to():
    world = World()
    await world.join("70")
    world.ledger.fails = {"reserve"}
    await world.runner.tick()
    assert world.sender.sent == []
    assert world.heard == [("reception_failed", {"scope": SCOPE, "channel": CHANNEL, "error": "Down"})]


# ── a doubt ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("store, call", [("members", "by_contact"), ("directory", ""), ("members", "term_of")])
async def test_somebody_who_cannot_be_looked_up_is_asked_about_again(store, call):
    world = World()
    world.member("71")
    world.term = TermConfig(warn_day=1, alert_day=2, return_day=3, hour=9)
    if call:
        world.members.fails = {call}
    else:
        world.directory["71"] = RuntimeError("71")
    await world.join("71")
    await world.runner.tick()
    assert world.sender.sent == world.ledger.lines == []
    assert [(item.key, item.received_at) for item in world.queue.waiting()] == [("71", "2031-05-06T14:00:00-05:00")]
    assert [fields["standing"] for fields in world.heard.of("reception_checked")] == [NOT_MEASURED] * 2
    assert world.heard[0][1]["error"] in ("Down", "RuntimeError") and "71" not in str(world.heard)
    world.members.fails = set()
    world.directory.clear()
    await world.runner.tick()
    assert world.queue.waiting() == [] and world.standings()[OK] == 1


@pytest.mark.parametrize("kind", [SENT_RECEPTION_NOTICE, SENT_PACKAGE])
async def test_a_ledger_that_cannot_be_read_holds_the_round_and_loses_nobody(kind):
    world = World()
    await world.join("70")
    world.ledger.lines = [Sent(scope=SCOPE, channel="telegram", kind=kind, day="2030-01-01", contact="9",
                               ref="a:b:c", sent_at="some day")]
    await world.runner.tick()
    world.ledger.lines, world.ledger.fails = [], {"of_kind"}
    await world.runner.tick()
    assert world.sender.sent == [] and len(world.queue.waiting()) == 1 and world.batches.all == {}
    assert [fields["error"] for fields in world.heard.of("reception_failed")] == ["LeagueDataError", "Down"]


async def test_one_group_that_fails_does_not_stop_the_others():
    world = World()
    world.config.by_scope["scope-0"] = "what"
    await world.queue.add(QueueItem(scope="scope-0", channel=CHANNEL, group=GROUP, subject=SUBJECT_RECEPTION,
                                    key="1", contact="1"), at="2031-05-06T13:00:00-05:00")
    await world.queue.add(QueueItem(scope=SCOPE, channel=CHANNEL, group="", subject=SUBJECT_RECEPTION, key="2",
                                    contact="2"), at="2031-05-06T13:00:00-05:00")
    await world.join("70")
    await world.runner.tick()
    assert world.written() == ["70"] and len(world.heard.of("reception_failed")) == 2
    assert [item.key for item in world.queue.waiting()] == ["1", "2"]


async def test_a_clock_with_no_zone_writes_to_nobody():
    world = World()
    await world.join("70")
    world.clock.when = world.clock.when.replace(tzinfo=None)
    with pytest.raises(LeagueDataError, match="zone_required"):
        await world.runner.tick()
    assert world.sender.sent == []


# ── a restart ────────────────────────────────────────────────────────────────────────────────────────

async def test_the_people_of_a_batch_that_a_restart_cut_go_back_and_nobody_is_told_twice():
    world = World()
    await world.join("70", "71", "72")

    class Cut(BaseException):
        pass

    world.sender.answers = [Delivery.DELIVERED, Cut()]
    with pytest.raises(Cut):
        await world.runner.tick()
    assert world.written() == ["70", "71"] and world.queue.waiting() == []
    world.runner = world.worker()
    for minutes in (0, 5):
        world.clock.ahead(minutes=minutes)
        await world.runner.tick()
        assert world.queue.waiting() == []      # it may still be going
    world.clock.ahead(minutes=1)
    await world.runner.tick()
    assert world.batches.all[(SCOPE, "b1")].state == "enviado"
    world.clock.ahead(hours=1)
    await world.runner.tick()
    assert world.written() == ["70", "71", "72"] and world.queue.waiting() == []


async def test_a_restart_near_the_close_tells_nobody_again_the_next_day():
    async def wrote(*_):
        return True

    class Cut(BaseException):
        pass

    world = World(data(write_first=False), wrote_before=wrote)
    world.clock.when = world.clock.when.replace(hour=17, minute=55)
    await world.join("70", "71", "72")
    world.sender.answers = [Delivery.DELIVERED, Cut()]
    with pytest.raises(Cut):
        await world.runner.tick()
    world.runner = world.worker()
    for _ in range(2 * 24 * 12):
        world.clock.ahead(minutes=5)
        await world.runner.tick()
    assert world.written() == ["70", "71", "72"] and world.queue.waiting() == []
    # Whoever joins again after the notice is somebody the league has something to say to.
    await world.join("70")
    await world.runner.tick()
    assert world.written() == ["70", "71", "72", "70"]


async def test_a_batch_that_cannot_go_back_is_tried_again_and_does_not_stop_the_pass():
    world = World()
    await world.batches.save(Batch(scope=SCOPE, id="old", channel=CHANNEL, group="room-z", subject=SUBJECT_RECEPTION))
    await world.runner.tick()
    await world.join("70")
    world.clock.ahead(minutes=6)
    world.queue.fails = {"release_batch"}
    await world.runner.tick()
    assert world.written() == ["70"] and world.batches.all[(SCOPE, "old")].state == "enviando"
    assert world.heard.of("reception_failed") == [{"scope": SCOPE, "channel": CHANNEL, "error": "Down"}]
    world.queue.fails = set()
    await world.runner.tick()
    old = world.batches.all[(SCOPE, "old")]
    assert (old.state, old.attempts) == ("enviado", 1)


@pytest.mark.parametrize("stores", [lambda world: world, over_memory], ids=["double", "memory"])
async def test_a_stop_between_the_claim_and_the_save_loses_nobody(stores):
    world = stores(World())
    await world.join("70")
    await stopped_before_the_save(world, world.worker().tick)
    world.runner = world.worker()
    for _ in range(60):
        await world.runner.tick()
        world.clock.ahead(minutes=1)
    assert world.written() == ["70"]


async def test_a_group_that_another_runner_took_leaves_no_batch():
    world = World()
    await world.join("70")

    async def nobody(*_, **__):
        return []

    world.queue.claim_batch = nobody
    await world.runner.tick()
    assert world.batches.all == {} and world.batches.saved == [] and world.sender.sent == []


# ── where somebody stands ────────────────────────────────────────────────────────────────────────────

async def _standing(world: World, address: str = "71", scope: str = SCOPE, **more) -> Standing:
    return await standing_of(scope, CHANNEL, address, **{**dict(
        data=world.config.by_scope[SCOPE], directory=world.directory, members=world.members, forms=forms,
        term=lambda data: world.term, events=world.heard), **more})


async def test_a_number_that_is_two_people_is_read_the_way_that_writes_to_nobody():
    world = World()
    world.member("071", hero=5, state="blocked")
    assert await _standing(world) == Standing(NO_CERTIFICATE)
    world.member("71", hero=6)
    assert await _standing(world) == Standing(OK)
    world.members.all[0] = replace(world.members.all[0], state="active", age_band=1)
    assert await _standing(world) == Standing(BAND, None, True)
    world.term = TermConfig(warn_day=1, alert_day=2, return_day=3, hour=9)
    world.members.terms[(SCOPE, 5)] = Term(out_at="2031-05-01T09:00:00-05:00")
    assert await _standing(world) == Standing(OK, None, True)
    world.members.terms[(SCOPE, 6)] = Term(out_at="2031-05-01T09:00:00-05:00")
    assert await _standing(world) == Standing(NO_CERTIFICATE, None, True)
    guest = world.directory["71"] = Known("71", team=False)
    assert (await _standing(world)).known is guest
    world.directory["071"] = Known("71", team=False, name="another")
    assert (await _standing(world)).known is guest              # the way the channel wrote it comes first
    team = world.directory["071"] = Known("other")
    assert await _standing(world) == Standing(TEAM, team)


async def test_another_company_knows_nobody():
    world = World()
    world.member("71")
    assert (await _standing(world, scope="scope-2")).word == NO_CERTIFICATE
    assert (await _standing(world, scope="")).word == NOT_MEASURED
    assert (await _standing(world, address=" ", events=None)).word == NOT_MEASURED


async def test_a_doubt_is_a_standing_of_its_own():
    world = World()
    assert (await _standing(world, data=None)).word == NO_CERTIFICATE       # nothing is written down
    assert await _standing(world, forms=lambda channel, address: None) == Standing(NOT_MEASURED)
    assert world.heard == [("reception_checked", {"scope": SCOPE, "channel": CHANNEL, "standing": NOT_MEASURED,
                                                  "n": 1, "error": "TypeError"})]


def test_the_words_of_a_standing_and_of_the_subject():
    assert (reception.OUTSIDE, TEAM, OK, BAND, NO_CERTIFICATE, NOT_MEASURED, reception.HELD) == (
        "outside", "team", "ok", "band", "no_certificate", "not_measured", "held")
    bare = ReceptionConfig(write_batch=4, write_gap_minutes=20, grace_hours=30, max_removals_day=2)
    assert not (bare.private or bare.check or bare.write_first or bare.remove or bare.since)


def test_who_the_directory_knows_is_of_the_team_when_it_does_not_say():
    assert Known("71").team is True
    assert "71" not in repr(Known("71", name="Ana")) and "Ana" not in repr(Known("71", name="Ana"))


def test_an_entry_group_is_an_open_room_with_a_group():
    room = Room(scope=SCOPE, id="r", group="r", state=ROOM_OPEN)
    assert is_reception(room) is True
    assert not any(is_reception(replace(room, **change)) for change in (
        {"kind": ROOM_ENTRY}, {"state": ROOM_PLANNED}, {"group": ""}))


@pytest.mark.parametrize("received, before", [
    ("2031-05-06T11:59:59-05:00", True), (SINCE, False), ("2031-05-06T17:00:01+00:00", False),
    ("2031-05-06T16:59:59+00:00", True), ("2031-05-06T23:00:00", True), ("later", True), (None, True)],
    ids=range(7))
def test_an_instant_that_cannot_be_read_is_before_the_check(received, before):
    assert before_the_check(received, SINCE) is before
    assert before_the_check(received, "") is True


# ── who was told ─────────────────────────────────────────────────────────────────────────────────────

async def test_who_has_a_notice_about_the_group_since_the_check():
    world = World()
    await world.join("71")
    await world.runner.tick()

    async def told(**change):
        return await was_told(world.ledger, **{**dict(scope=SCOPE, group=GROUP, channel=CHANNEL, address="071",
                                                      since=SINCE, forms=forms), **change})

    assert await told() is True
    assert [await told(**change) for change in (
        {"group": "room-b"}, {"address": "72"}, {"scope": "scope-2"}, {"since": "2031-05-07T00:00:00-05:00"})
            ] == [False] * 4
    world.ledger.lines[0] = replace(world.ledger.lines[0], ok=False)
    assert await told() is True                 # not reaching somebody is no reason to answer them
    world.ledger.fails = {"of_kind"}
    with pytest.raises(Down):
        await told()
    with pytest.raises(LeagueDataError, match="destination_required"):
        await told(group="")


def test_the_reference_of_a_notice_is_one_per_person_and_does_not_say_who():
    ref = notice_ref(GROUP, CHANNEL, "5550042", "2031-05-06", forms=forms)
    assert ref == notice_ref(GROUP, CHANNEL, "05550042", "2031-05-06", forms=forms)
    assert ref == f"room-a:{person_digest(CHANNEL, '5550042', forms)}:2031-05-06" and "550042" not in ref
    assert ref != notice_ref(GROUP, CHANNEL, "5550043", "2031-05-06", forms=forms)


# ── the block ────────────────────────────────────────────────────────────────────────────────────────

OFF = ReceptionConfig(write_batch=4, write_gap_minutes=20, grace_hours=30, max_removals_day=2)


@pytest.mark.parametrize("block, config", [
    (None, OFF), ({}, OFF), ("on", OFF), ({"private": True}, replace(OFF, private=True)),
    ({"check": True}, OFF), ({"check": True, "check_since": ""}, OFF),
    ({"check": True, "check_since": SINCE, "remove": True}, replace(OFF, check=True, since=SINCE, remove=True)),
    ({"check_since": SINCE, "remove": True, "write_first": True}, replace(OFF, write_first=True)),
    ({"private": True, "write_batch": 2, "write_gap_minutes": 50, "grace_hours": 5, "max_removals_day": 0},
     ReceptionConfig(write_batch=2, write_gap_minutes=50, grace_hours=5, max_removals_day=0, private=True)),
    ({"private": True, "write_batch": 1}, OFF), ({"private": True, "write_batch": 7}, OFF),
    ({"private": True, "write_batch": 3.0}, OFF), ({"private": True, "write_batch": True}, OFF),
    ({"private": True, "check": 1}, OFF), ({"private": "true"}, OFF), ({"private": True, "remove": None}, OFF),
    ({"private": True, "check_since": 5}, OFF), ({"private": True, "grace_hours": "30"}, OFF),
], ids=range(18))
def test_a_block_is_read_closed_and_one_that_is_malformed_is_off_whole(block, config):
    assert reception_config({BLOCK_RECEPTION: block}, numbers=NUMBERS) == config


def test_a_configuration_that_is_none_is_off():
    assert reception_config(None, numbers=NUMBERS) == reception_config([], numbers=NUMBERS) == OFF
    # what is written down is shown on a page also when it does not take effect
    assert written_block({"check": True, "remove": True}, numbers=NUMBERS) == replace(OFF, check=True, remove=True)
    assert written_block({"check": 1}, numbers=NUMBERS) is None


def test_the_range_of_each_number():
    assert reception_limits(NUMBERS) == {"write_batch": [2, 6], "write_gap_minutes": [8, 50],
                                         "grace_hours": [5, 60], "max_removals_day": [0, 7]}


@pytest.mark.parametrize("change, block, written", [
    ({"write_batch": 99, "write_gap_minutes": 7}, None, {"write_batch": 6, "write_gap_minutes": 8}),
    ({"grace_hours": 9, "private": True}, {}, {"grace_hours": 9, "private": True}),
    ({"check": True}, {}, {"check": True, "check_since": "NOW"}),
    ({"check": True}, {"check": True}, {"check": True, "check_since": "NOW"}),
    ({"check": True}, {"check": True, "check_since": SINCE}, {"check": True}),
    ({"check": False}, {"check": True, "check_since": SINCE}, {"check": False}), ({}, {}, {}),
], ids=range(7))
def test_a_change_is_held_in_its_range_and_the_check_is_stamped_when_it_goes_on(change, block, written):
    assert reception_change(change, block, numbers=NUMBERS, at="NOW") == written


@pytest.mark.parametrize("change, word", [
    ({"check_since": SINCE}, "unknown_field"), ({"other": 1}, "unknown_field"), (None, "unknown_field"),
    (["check"], "unknown_field"), ({"check": 1}, "bad_value"), ({"check": None}, "bad_value"),
    ({"write_batch": "4"}, "bad_value"), ({"write_batch": True}, "bad_value"), ({"write_batch": 4.0}, "bad_value"),
], ids=range(9))
def test_a_change_that_makes_no_sense_is_refused_with_a_word(change, word):
    with pytest.raises(ValueError, match=f"^{word}$"):
        reception_change(change, {}, numbers=NUMBERS, at="NOW")


@pytest.mark.parametrize("wrong", [
    {"write_batch": (4, 0, 6)}, {"write_batch": (7, 2, 6)}, {"write_batch": (1, 2, 6)}, {"write_batch": (4.0, 2, 6)},
    {"write_gap_minutes": (0, 0, 5)}, {"grace_hours": (0, -1, 5)}, {"max_removals_day": (True, 0, 5)}], ids=range(7))
def test_numbers_that_are_none_are_refused(wrong):
    with pytest.raises(ValueError, match=next(iter(wrong))):
        replace(NUMBERS, **wrong)


# ── what it is built with ────────────────────────────────────────────────────────────────────────────

def test_the_texts_it_asks_for():
    assert [(t.key, t.audience, t.fields, t.editable) for t in reception.TEXTS] == [
        ("reception.notice", "private", (), True), ("team.reception", "team", ("who", "notice"), True),
        ("team.reception_band", "team", ("who",), True)]
    with pytest.raises(PackRefused):
        World().worker(texts=marker_texts(reception.TEXTS[1:]))


@pytest.mark.parametrize("wrong", [
    {"hours": (18, 9)}, {"hours": (9, 25)}, {"hours": (-1, 9)}, {"hours": (9, 9)}, {"hours": ("9", 18)},
    {"cut_after": timedelta(seconds=63)}], ids=range(6))
def test_rules_that_are_none_are_refused(wrong):
    with pytest.raises(ValueError):
        replace(RULES, **wrong)


def test_the_rules_have_no_default():
    for rules in (ReceptionRules, ReceptionNumbers, ReceptionConfig):
        with pytest.raises(TypeError):
            rules()
    for made in (RULES, NUMBERS, OFF, Known("71")):
        with pytest.raises(FrozenInstanceError):
            setattr(made, next(iter(vars(made))), None)
    assert replace(NUMBERS, write_batch=(1, 1, 6), write_gap_minutes=(5, 1, 5), grace_hours=(0, 0, 1))
    longest = replace(RULES, cut_after=timedelta(seconds=64), hours=(0, 24))       # 7 waits of 9 seconds
    assert longest.hours == (0, 24)


async def test_a_worker_has_what_it_needs_of_its_own():
    world = World()
    await world.join("70")
    for name in ("new_batch_id", "sleep", "draw", "events"):
        world.more = {**world.more, name: getattr(ReceptionWorker.__init__, "__kwdefaults__")[name]}
    await world.worker().tick()
    batch, = world.batches.all.values()
    assert len(batch.id) == 32 and world.written() == ["70"]
