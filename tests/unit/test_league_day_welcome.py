"""The welcome of the day: who is on it, that it goes out once, and what becomes of one that did not arrive."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    SENT_TEAM_NOTICE, SENT_WELCOME, SUBJECT_CERTIFICATE, SUBJECT_RECEPTION, SUBJECT_WELCOME, Batch, QueueItem,
    Sent,
)
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.workers import day_welcome
from cogno_praxis.league.workers.day_welcome import (
    DailyWelcomeWorker, Joined, WelcomeOption, WelcomeRules, record_joins, registers_newcomers, welcome_option,
)
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_workers import (
    CHANNEL, SCOPE, ZONE, Batches, Clock, Config, Heard, Ledger, Outbox, Queue, over_memory,
    stopped_before_the_save,
)

GROUP = "room-a"
RULES = WelcomeRules(attempts=4, retry_after=timedelta(minutes=15), cut_after=timedelta(minutes=4), max_names=4,
                     default_hour=None)
ON = {"boas_vindas": {"grupos": {GROUP: {"enabled": True, "hora": 14}}}, "owner_alert": {"contact_id": "team-1"}}
LATE, LOST = says("team.batch_failed"), says("team.welcome_unsure")


def same(a: str, b: str) -> bool:
    """Two ways of writing one number, for the tests: with and without the 0 in front."""
    return a.lstrip("0") == b.lstrip("0")


def hello(*names: str, rest: int = 0) -> str:
    return says("welcome.day", names=f"<people {'|'.join(names)} +{rest}>", n=str(rest))


class World:
    """A company, its storage and as many runners as a test wants. The clock starts at 14:00."""

    def __init__(self, data=None, *, runners: int = 1, rules=RULES, **more) -> None:
        self.clock, self.sender, self.heard = Clock(), Outbox(), Heard()
        self.batches, self.ledger, self.config = Batches(), Ledger(), Config(ON if data is None else data)
        self.queue, self.rules, self.more, self._n = Queue(self.batches), rules, more, 0
        self.runners = [self.worker() for _ in range(runners)]

    def _id(self) -> str:
        self._n += 1
        return f"b{self._n}"

    def worker(self, **more) -> DailyWelcomeWorker:
        return DailyWelcomeWorker(**{**dict(
            queue=self.queue, batches=self.batches, config=self.config, ledger=self.ledger, sender=self.sender,
            texts=marker_texts(day_welcome.TEXTS), language="en", now=self.clock, rules=self.rules,
            events=self.heard, new_batch_id=self._id), **self.more, **more})

    async def join(self, *names: str, group: str = GROUP, **more) -> None:
        await record_joins(self.queue, scope=SCOPE, channel=CHANNEL, group=group, same_number=same,
                           members=[Joined(f"a-{name}", name) for name in names],
                           at=self.clock().isoformat(), **more)

    async def minutes(self, n: int) -> None:
        for _ in range(n):
            for runner in self.runners:
                await runner.tick()
            self.clock.ahead(minutes=1)

    def greeted(self) -> "list[str]":
        return [sent[4] for sent in self.sender.to("room")]

    def team(self) -> "list[str]":
        return [sent[3] for sent in self.sender.to("contact")]

    def states(self) -> "list[str]":
        return [batch.state for batch in self.batches.all.values()]


# ── one message, once a day ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("runners", [1, 2])
async def test_everybody_who_joined_is_in_one_message(runners):
    world = World(runners=runners)
    await world.join("Ana", "Bento")
    at = world.clock().isoformat()
    await world.minutes(120)
    assert world.sender.sent == [("room", SCOPE, CHANNEL, GROUP, hello("Ana", "Bento"))]
    assert world.batches.saved == [Batch(scope=SCOPE, id="b1", channel=CHANNEL, group=GROUP, subject="boas_vindas",
                                         size=2, state="enviando", attempts=1, created_at=at)]
    assert world.states() == ["enviado"] and world.queue.waiting() == []
    line, = world.ledger.lines
    assert (line.kind, line.ref, line.ok, line.day) == ("boas_vindas", "room-a:2031-05-06", True, "2031-05-06")
    assert world.heard == [("welcome_sent", {"scope": SCOPE, "channel": CHANNEL, "n": 2})]


async def test_who_joins_after_it_waits_for_the_next_day():
    world = World()
    await world.join("Ana")
    await world.minutes(5)
    await world.join("Bento")
    await world.minutes(23 * 60)
    assert world.greeted() == [hello("Ana")]
    await world.minutes(120)
    assert world.greeted() == [hello("Ana"), hello("Bento")]


async def test_names_are_said_up_to_a_number_and_everybody_counts():
    world = World()
    await world.join("Ana", "www.example.org", "", "Bento", "Carla", "Davi", "Elis")
    await world.runners[0].tick()
    assert world.greeted() == [hello("Ana", "Bento", "Carla", "Davi", rest=3)]


async def test_with_no_name_to_say_the_greeting_has_none():
    world = World()
    await world.join("@somebody", "")
    world.queue.items[0] = replace(world.queue.items[0], shown_name="@somebody")     # stored some other way
    await world.runners[0].tick()
    assert world.greeted() == [says("welcome.day_no_names")]
    assert world.heard == [("welcome_sent", {"scope": SCOPE, "channel": CHANNEL, "n": 0})]


@pytest.mark.parametrize("hour, sent", [(13, 0), (14, 1), (15, 0)])
async def test_it_goes_out_in_its_hour(hour, sent):
    world = World()
    world.clock.when = world.clock.when.replace(hour=hour, minute=59)
    await world.join("Ana")
    await world.runners[0].tick()
    assert len(world.sender.sent) == len(world.ledger.lines) == sent
    assert len(world.queue.waiting()) == 1 - sent


async def test_a_pause_takes_nobody_and_afterwards_one_message_has_them_all():
    world = World({**ON, "limits": {"paused": True}})
    await world.join("Ana")
    await world.minutes(24 * 60)
    await world.join("Bento")
    assert world.sender.sent == world.ledger.lines == [] and len(world.queue.waiting()) == 2
    world.config.by_scope[SCOPE] = ON
    await world.runners[0].tick()
    assert world.greeted() == [hello("Ana", "Bento")]


async def test_each_group_and_each_company_has_its_own():
    both = {"boas_vindas": {"grupos": {GROUP: {"enabled": True, "hora": 14}, "room-b": {"enabled": True, "hora": 15}}}}
    world = World(both)
    world.config.by_scope["scope-2"] = {"boas_vindas": {"grupos": {GROUP: {"enabled": False, "hora": 14}}}}
    await world.join("Ana")
    await world.join("Bento", group="room-b")
    await record_joins(world.queue, scope="scope-2", channel=CHANNEL, group=GROUP, members=[Joined("a-9", "Elis")],
                       at=world.clock().isoformat(), same_number=same)
    await world.minutes(120)
    assert [(sent[1], sent[3], sent[4]) for sent in world.sender.sent] == [
        (SCOPE, GROUP, hello("Ana")), (SCOPE, "room-b", hello("Bento"))]
    assert [item.scope for item in world.queue.waiting()] == ["scope-2"]


async def test_what_waits_for_another_worker_is_not_touched():
    world = World()
    world.ledger.fails = {"reserve"}        # not even the day is booked
    for subject in (SUBJECT_CERTIFICATE, SUBJECT_RECEPTION):
        await world.queue.add(QueueItem(scope=SCOPE, channel=CHANNEL, group=GROUP, subject=subject, key="7"),
                              at=world.clock().isoformat())
        await world.batches.save(Batch(scope=SCOPE, id=subject, channel=CHANNEL, group=GROUP, subject=subject))
    await world.minutes(60)
    assert world.sender.sent == world.heard == [] and world.states() == ["enviando"] * 2
    assert len(world.queue.waiting()) == 2


# ── a welcome that did not arrive ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("runners", [1, 2])
@pytest.mark.parametrize("refusals, sends", [(1, 2), (3, 4), (4, 4)])
async def test_a_refusal_is_tried_again_in_the_same_hour_and_then_the_next_day(runners, refusals, sends):
    world = World(runners=runners)
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED] * refusals
    times = []
    world.sender.before = lambda sent: times.append((sent[0], world.clock().minute))
    await world.minutes(23 * 60)
    lost = refusals == 4
    assert [minute for way, minute in times if way == "room"] == [0, 15, 30, 45][:sends]
    assert world.team() == ([LATE] if lost else [])
    assert world.states() == ["falhou" if lost else "enviado"]
    assert [fields["attempts"] for fields in world.heard.of("welcome_failed")] == list(range(1, refusals + 1))
    assert {fields["error"] for fields in world.heard.of("welcome_failed")} == {"refused"}
    assert world.heard.of("welcome_team_told") == [
        {"scope": SCOPE, "channel": CHANNEL, "outcome": "delivered"}] * lost
    assert world.batches.marks == [("b1", "enviando" if n < sends else world.states()[0], n)
                                   for n in range(1, sends + 1)]
    await world.minutes(48 * 60)
    assert world.greeted() == [hello("Ana")] * (sends + lost) and len(world.team()) == lost


async def test_the_notice_to_the_team_is_booked_under_the_batch():
    world = World(rules=replace(RULES, attempts=1))
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    line = world.ledger.of(SENT_TEAM_NOTICE)[0]
    assert (line.kind, line.ref, line.contact, line.ok, line.day) == (
        "aviso_dono", "b1", "team-1", True, "2031-05-06")
    assert not world.ledger.of(SENT_WELCOME)[0].ok and len(world.queue.waiting()) == 1


async def test_a_team_that_another_runner_told_is_not_told_again():
    world = World(rules=replace(RULES, attempts=1))
    await world.ledger.reserve(Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_TEAM_NOTICE, day="2031-05-06",
                                    contact="team-1", ref="b1"), at=world.clock().isoformat())
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    assert world.team() == [] and world.heard.of("welcome_team_told") == []


@pytest.mark.parametrize("answer", [Delivery.REFUSED, OSError("cut")], ids=["refused", "lost"])
async def test_a_notice_to_the_team_is_tried_once(answer):
    world = World(rules=replace(RULES, attempts=1), runners=2)
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED, answer]
    await world.minutes(23 * 60)
    assert world.team() == [LATE]
    assert [line.ok for line in world.ledger.of(SENT_TEAM_NOTICE)] == [False]


async def test_with_no_contact_nobody_is_told_and_the_welcome_is_not_lost():
    world = World({**ON, "owner_alert": None}, rules=replace(RULES, attempts=1))
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    assert world.team() == [] and world.heard.of("welcome_team_told")[0]["outcome"] == "no_contact"
    world.clock.ahead(days=1)
    await world.runners[0].tick()
    assert world.greeted() == [hello("Ana")] * 2


@pytest.mark.parametrize("answer", [Delivery.UNSURE, None, True, ConnectionError("cut")], ids=range(4))
async def test_an_answer_that_was_lost_is_never_repeated(answer):
    world = World(runners=2)
    await world.join("Ana")
    world.sender.answers = [answer]
    await world.minutes(48 * 60)
    assert world.greeted() == [hello("Ana")] and world.team() == [LOST]
    assert world.states() == ["falhou"] and world.queue.waiting() == []
    assert world.heard.of("welcome_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "unconfirmed"}]


async def test_a_text_that_cannot_be_said_is_as_a_refusal():
    class Wordless:
        def people(self, shown, rest):
            raise KeyError("people")

    world = World()
    texts = marker_texts(day_welcome.TEXTS)
    good, texts._words = texts._words, {"en": Wordless()}
    world.runners = [world.worker(texts=texts)]
    await world.join("Ana")
    await world.minutes(1)
    assert world.sender.sent == [] and world.heard.of("welcome_failed")[0]["error"] == "KeyError"
    texts._words = good
    await world.minutes(20)
    assert world.greeted() == [hello("Ana")]


async def test_who_joins_between_two_tries_is_in_the_message():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    await world.join("Bento")
    await world.minutes(20)
    assert world.greeted()[1:] == [hello("Ana", "Bento")]


async def test_the_hour_that_ends_ends_the_tries():
    world = World(rules=replace(RULES, retry_after=timedelta(minutes=20)))
    world.clock.when = world.clock.when.replace(minute=39)
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED] * 2
    await world.minutes(120)
    assert world.greeted() == [hello("Ana")] * 2 and world.team() == [LATE]
    world = World(rules=replace(RULES, retry_after=timedelta(minutes=20)))
    world.clock.when = world.clock.when.replace(minute=40)
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    assert world.states() == ["falhou"] and world.team() == [LATE] and len(world.queue.waiting()) == 1


async def test_a_day_that_ends_ends_the_tries_even_when_the_hour_has_the_same_number():
    world = World(rules=replace(RULES, retry_after=timedelta(hours=24)))
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    assert world.states() == ["falhou"]


async def test_a_try_that_is_not_due_reads_and_writes_nothing():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    world.batches.fails, world.config.fails = {"claim_attempt", "mark"}, {"read"}
    world.clock.ahead(minutes=14)
    await world.runners[0].tick()
    assert len(world.heard.of("welcome_failed")) == 1
    world.clock.ahead(minutes=1)
    await world.runners[0].tick()
    assert len(world.heard.of("welcome_failed")) == 2


@pytest.mark.parametrize("ahead", [{"hours": 1}, {"days": 1}], ids=["an hour", "a day"])
async def test_a_try_that_comes_too_late_is_closed_and_the_people_go_back(ahead):
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.runners[0].tick()
    world.clock.ahead(**ahead)
    await world.runners[0].tick()
    assert world.heard.of("welcome_failed")[1] == {
        "scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "hour_over"}
    assert world.team() == [LATE] and world.states()[0] == "falhou"
    await world.minutes(24 * 60)
    assert world.greeted() == [hello("Ana")] * 2


@pytest.mark.parametrize("off", [
    {}, {"boas_vindas": {"grupos": {GROUP: {"enabled": False, "hora": 14}}}}], ids=["no block", "a switch"])
async def test_a_welcome_switched_off_between_two_tries_is_closed_in_silence(off):
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    world.config.by_scope[SCOPE] = {**off, "owner_alert": {"contact_id": "team-1"}}
    await world.minutes(30)
    assert world.team() == [] and world.states() == ["falhou"] and len(world.queue.waiting()) == 1
    assert [fields["error"] for fields in world.heard.of("welcome_failed")] == ["refused", "hour_over"]
    world.config.by_scope[SCOPE] = ON
    await world.minutes(24 * 60)
    assert world.greeted() == [hello("Ana")] * 2


async def test_a_pause_holds_a_try_too_and_counts_none():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    world.config.by_scope[SCOPE] = {**ON, "limits": {"paused": True}}
    await world.minutes(30)
    assert len(world.sender.sent) == 1 and next(iter(world.batches.all.values())).attempts == 1
    world.config.by_scope[SCOPE] = ON
    await world.minutes(1)
    assert len(world.sender.sent) == 2


async def test_a_try_is_due_at_an_instant_whatever_zone_it_is_written_in():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    key, batch = next(iter(world.batches.all.items()))
    due = datetime.fromisoformat(batch.next_attempt_at).astimezone(timezone(timedelta(hours=9)))
    world.batches.all[key] = replace(batch, next_attempt_at=due.isoformat())
    await world.minutes(14)
    assert len(world.sender.sent) == 1
    await world.minutes(1)
    assert world.greeted() == [hello("Ana")] * 2


async def test_a_try_that_another_runner_took_is_not_made():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)

    async def taken(*_, **__):
        return False

    world.batches.claim_attempt = taken
    await world.minutes(40)
    assert len(world.sender.sent) == 1 and world.states() == ["enviando"]


async def test_a_group_of_no_company_is_not_welcomed():
    world = World()
    world.config.by_scope[" "] = ON
    await world.queue.add(QueueItem(scope=" ", channel=CHANNEL, group=GROUP, subject=SUBJECT_WELCOME, key="7"),
                          at=world.clock().isoformat())
    await world.runners[0].tick()
    assert world.sender.sent == world.ledger.lines == [] and world.heard[0][1]["error"] == "LeagueDataError"


async def test_a_batch_whose_people_were_erased_greets_nobody():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(1)
    world.queue.items = []
    await world.minutes(59)
    assert len(world.sender.sent) == 1 and world.states() == ["falhou"]


# ── a restart ────────────────────────────────────────────────────────────────────────────────────────

async def test_a_restart_between_two_tries_loses_nothing_and_repeats_nothing():
    world = World()
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    for minutes in (1, 13, 2, 60):
        await world.minutes(minutes)
        world.runners = [world.worker()]
    assert world.greeted() == [hello("Ana")] * 2 and world.states() == ["enviado"]


async def test_a_send_that_a_restart_cut_is_closed_without_another():
    world = World(runners=2)
    await world.join("Ana")
    await world.queue.claim_batch(SCOPE, CHANNEL, GROUP, SUBJECT_WELCOME, batch="cut", at=world.clock().isoformat())
    await world.batches.save(Batch(scope=SCOPE, id="cut", channel=CHANNEL, group=GROUP, subject=SUBJECT_WELCOME,
                                   size=1, attempts=2))
    await world.minutes(4)
    assert world.states() == ["enviando"] and world.sender.sent == []      # another may be sending it
    await world.minutes(1)
    assert world.states() == ["falhou"] and world.sender.sent == [("contact", SCOPE, "team-1", LOST)]
    assert world.heard.of("welcome_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "attempts": 2, "error": "interrupted"}]
    await world.minutes(26 * 60)
    assert world.greeted() == []                                            # it may have been read


async def test_the_time_a_send_is_seen_starts_again_when_it_is_on_its_way_again():
    world = World()
    batch = Batch(scope=SCOPE, id="slow", channel=CHANNEL, group=GROUP, subject=SUBJECT_WELCOME, attempts=1)
    await world.batches.save(batch)
    await world.minutes(3)
    await world.batches.save(replace(batch, next_attempt_at=world.clock.when.replace(minute=30).isoformat()))
    await world.minutes(3)
    await world.batches.save(batch)
    await world.minutes(4)
    assert world.states() == ["enviando"]
    await world.minutes(1)
    assert world.states() == ["falhou"]


async def test_a_welcome_that_was_delivered_and_could_not_be_written_down_is_not_repeated():
    world = World()
    await world.join("Ana")
    world.ledger.fails = {"confirm"}
    await world.minutes(1)
    world.ledger.fails = set()
    await world.minutes(26 * 60)
    assert world.greeted() == [hello("Ana")] and world.team() == [LOST]


# ── a storage that fails before anything is sent ─────────────────────────────────────────────────────

@pytest.mark.parametrize("runners", [1, 2])
@pytest.mark.parametrize("undo", ["", "release_batch", "mark", "release"])
@pytest.mark.parametrize("broken", ["claim_batch", "save", "nothing"])
async def test_a_day_that_was_booked_and_not_used_is_open_again(broken, undo, runners):
    world = World(runners=runners)
    await world.join("Ana", "Bento")
    store = {"claim_batch": world.queue, "save": world.batches, "nothing": world.queue}[broken]
    if broken == "nothing":
        async def nobody(*_, **__):
            return []
        claim, world.queue.claim_batch = world.queue.claim_batch, nobody
    store.fails = {broken}
    undoes = {"release_batch": world.queue, "mark": world.batches, "release": world.ledger}.get(undo)
    if undoes is not None:
        undoes.fails = undoes.fails | {undo}
    await world.minutes(2)
    assert world.sender.sent == [] and bool(world.ledger.lines) == bool(undo)
    assert len(world.heard.of("welcome_failed")) >= bool(undo) + (broken != "nothing")
    if broken == "nothing":
        world.queue.claim_batch = claim
    for each in (world.queue, world.batches, world.ledger):
        each.fails = set()
    await world.minutes(58)
    assert world.greeted() == [hello("Ana", "Bento")] and world.team() == []
    await world.join("Carla")
    await world.minutes(60)
    assert len(world.sender.sent) == 1


@pytest.mark.parametrize("stores", [lambda world: world, over_memory], ids=["double", "memory"])
async def test_a_stop_between_the_claim_and_the_save_loses_nobody(stores):
    world = stores(World(runners=0))
    await world.join("Ana", "Bento")
    await stopped_before_the_save(world, world.worker().tick)
    world.runners = [world.worker()]
    await world.minutes(26 * 60)
    assert world.greeted() == [hello("Ana", "Bento")]


async def test_a_day_that_cannot_be_booked_has_no_welcome_and_loses_nobody():
    world = World()
    await world.join("Ana")
    world.ledger.fails = {"reserve"}
    await world.runners[0].tick()
    assert world.sender.sent == [] and len(world.queue.waiting()) == 1
    assert world.heard == [("welcome_failed", {"scope": SCOPE, "channel": CHANNEL, "attempts": 0, "error": "Down"})]


async def test_the_open_batches_that_cannot_be_listed_do_not_cost_the_day():
    world = World()
    await world.join("Ana")
    world.batches.fails = {"sending"}
    await world.runners[0].tick()
    assert world.greeted() == [hello("Ana")]
    assert world.heard[0] == ("welcome_failed", {"scope": "", "channel": "", "attempts": 0, "error": "Down"})


async def test_a_batch_that_fails_does_not_stop_the_others():
    world = World()
    await world.join("Ana")
    for name, due in (("bad", "soon"), ("good", "2031-05-06T13:59:00-05:00")):
        await world.batches.save(Batch(scope=SCOPE, id=name, channel=CHANNEL, group=f"room-{name}", attempts=1,
                                       subject=SUBJECT_WELCOME, next_attempt_at=due))
    await world.runners[0].tick()
    assert world.batches.all[(SCOPE, "good")].state == "falhou"
    assert world.batches.all[(SCOPE, "bad")].state == "enviando"
    assert world.heard.of("welcome_failed")[0]["error"] == "LeagueDataError"
    assert world.greeted() == [hello("Ana")]


async def test_a_clock_with_no_zone_sends_nothing():
    world = World()
    await world.join("Ana")
    world.clock.when = world.clock.when.replace(tzinfo=None)
    with pytest.raises(LeagueDataError, match="zone_required"):
        await world.runners[0].tick()
    assert world.sender.sent == []


# ── who is left out, and who is registered ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer", [True, None, "no"], ids=str)
async def test_only_who_is_surely_not_muted_is_welcomed(answer):
    asked = []

    async def muted(scope, channel, group, address):
        asked.append((scope, channel, group, address))
        return False if address == "a-Bento" else answer

    world = World(muted=muted)
    await world.join("Ana", "Bento")
    await world.runners[0].tick()
    assert world.greeted() == [hello("Bento")]
    assert asked == [(SCOPE, CHANNEL, GROUP, "a-Ana"), (SCOPE, CHANNEL, GROUP, "a-Bento")]


def _fails(times: int):
    """A list of who is left out that cannot be read so many times, and then leaves out nobody."""
    calls = []

    async def muted(*_):
        calls.append(1)
        if len(calls) <= times:
            raise TimeoutError("a-Ana")
        return False
    return muted


async def test_who_is_left_out_could_not_be_read_and_everybody_is_welcomed_by_the_next_try():
    world = World(muted=_fails(1))
    await world.join("Ana", "Bento")
    await world.minutes(60)
    assert world.greeted() == [hello("Ana", "Bento")] and world.team() == []
    assert world.heard == [
        ("welcome_failed", {"scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "TimeoutError"}),
        ("welcome_sent", {"scope": SCOPE, "channel": CHANNEL, "n": 2})]


async def test_with_no_try_left_they_go_back_on_the_queue_and_the_team_is_told_so():
    world = World(muted=_fails(RULES.attempts))
    await world.join("Ana", "Bento")
    await world.minutes(60)
    assert world.greeted() == [] and [item.shown_name for item in world.queue.waiting()] == ["Ana", "Bento"]
    assert world.team() == [LATE] and world.states() == ["falhou"]
    assert [fields["error"] for fields in world.heard.of("welcome_failed")] == ["TimeoutError"] * RULES.attempts
    await world.minutes(24 * 60)
    assert world.greeted() == [hello("Ana", "Bento")]


@pytest.mark.parametrize("call", ["claim_batch", "items_of"])
async def test_a_second_try_that_cannot_read_its_people_did_not_reach_the_room(call):
    world = World()
    await world.join("Ana", "Bento")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(14)
    world.queue.fails = {call}
    await world.minutes(3)
    world.queue.fails = set()
    assert len(world.greeted()) == 1 and world.heard[-1][1]["error"] == "Down"
    await world.minutes(43)
    assert world.greeted() == [hello("Ana", "Bento")] * 2 and world.team() == []
    assert world.states() == ["enviado"] and world.queue.waiting() == []


async def test_a_day_when_everybody_is_muted_has_no_welcome():
    async def muted(*_):
        return True

    registered = []

    async def register(*seen):
        registered.append(seen)

    world = World({**ON, "boas_vindas": {**ON["boas_vindas"], "register_newcomers": True}},
                  muted=muted, register=register)
    await world.join("Ana")
    await world.minutes(26 * 60)
    assert world.sender.sent == [] and world.states() == ["enviado"] and world.queue.waiting() == []
    assert world.batches.marks == [("b1", "enviado", 1)] and len(registered) == 1


@pytest.mark.parametrize("switch", [True, 1, "true", None], ids=str)
async def test_who_was_welcomed_is_registered_only_with_the_switch(switch):
    seen = []

    async def register(scope, channel, group, items):
        seen.append((scope, channel, group, [item.contact for item in items], len(world.sender.sent)))

    world = World({**ON, "boas_vindas": {**ON["boas_vindas"], "register_newcomers": switch}}, register=register)
    await world.join("Ana", "Bento")
    await world.runners[0].tick()
    assert seen == ([(SCOPE, CHANNEL, GROUP, ["a-Ana", "a-Bento"], 1)] if switch is True else [])
    assert registers_newcomers(world.config.by_scope[SCOPE]) is (switch is True)


async def test_who_goes_back_on_the_queue_is_registered_with_the_welcome_they_get():
    seen = []

    async def register(scope, channel, group, items):
        seen.append(world.clock().day)

    world = World({**ON, "boas_vindas": {**ON["boas_vindas"], "register_newcomers": True}}, register=register,
                  rules=replace(RULES, attempts=1))
    await world.join("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.minutes(25 * 60)
    assert seen == [7]


async def test_who_got_a_lost_answer_is_registered_too_and_a_failure_costs_nothing():
    async def register(*_):
        raise RuntimeError("a-Ana")

    world = World({**ON, "boas_vindas": {**ON["boas_vindas"], "register_newcomers": True}}, register=register)
    await world.join("Ana")
    world.sender.answers = [Delivery.UNSURE]
    await world.runners[0].tick()
    assert world.states() == ["falhou"]
    assert world.heard[-1] == ("welcome_join_failed", {"scope": SCOPE, "channel": CHANNEL, "error": "RuntimeError"})


# ── what the company switched on ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("block, option", [
    ({"grupos": {GROUP: {"enabled": True, "hora": 0}}}, WelcomeOption(True, 0)),
    ({"grupos": {GROUP: {"enabled": True, "hora": 23}}}, WelcomeOption(True, 23)),
    ({"hora_padrao": 7, "grupos": {GROUP: {"enabled": True}}}, WelcomeOption(True, 7)),
    ({"hora_padrao": 7, "grupos": {GROUP: {"enabled": True, "hora": 11}}}, WelcomeOption(True, 11)),
    ({"grupos": {GROUP: {"enabled": True}}}, WelcomeOption(True, 5)),
    ({"grupos": {GROUP: {"enabled": 1, "hora": 11}}}, WelcomeOption(False, 11)),
    ({"grupos": {GROUP: {"enabled": "true", "hora": 11}}}, WelcomeOption(False, 11)),
    ({"grupos": {GROUP: {"hora": 11}}}, WelcomeOption(False, 11)),
    ({"grupos": {GROUP: {"enabled": True, "hora": 24}}}, WelcomeOption()),
    ({"grupos": {GROUP: {"enabled": True, "hora": -1}}}, WelcomeOption()),
    ({"grupos": {GROUP: {"enabled": True, "hora": "9"}}}, WelcomeOption()),
    ({"grupos": {GROUP: {"enabled": True, "hora": True}}}, WelcomeOption()),
    ({"grupos": {GROUP: True}}, WelcomeOption()), ({"grupos": [GROUP]}, WelcomeOption()),
    ({"grupos": {"room-b": {"enabled": True, "hora": 9}}}, WelcomeOption()), ([], WelcomeOption()),
], ids=range(16))
def test_the_option_of_a_group(block, option):
    assert welcome_option({"boas_vindas": block}, GROUP, default_hour=5) == option


@pytest.mark.parametrize("data", [None, [], "x", {}, {"boas_vindas": None}], ids=range(5))
def test_a_configuration_that_says_nothing_welcomes_nobody(data):
    assert welcome_option(data, GROUP, default_hour=5) == WelcomeOption()
    assert registers_newcomers(data) is False


async def test_the_hour_of_a_group_that_has_none_is_the_rule_s():
    data = {"boas_vindas": {"grupos": {GROUP: {"enabled": True}}}}
    for hour, sent in ((None, 0), (13, 0), (14, 2)):
        world = World(data, rules=replace(RULES, default_hour=hour))
        await world.join("Ana")
        world.sender.answers = [Delivery.REFUSED]
        await world.minutes(20)
        assert len(world.sender.sent) == sent


# ── who joined ───────────────────────────────────────────────────────────────────────────────────────

async def test_the_assistant_is_not_a_newcomer_and_a_bad_member_does_not_lose_the_others():
    queue, heard = Queue(Batches()), Heard()
    members = [Joined("bot-1", "Bot"), Joined("0042", "Me"), Joined("  ", "Nobody"), Joined(None, "Nobody"),
               Joined(" 77 ", "Ana"), Joined("77", "Ana"), Joined("88", "t.me/x")]
    items = await record_joins(queue, scope=SCOPE, channel=CHANNEL, group=GROUP, members=members, same_number=same,
                               at="2031-05-06T14:00:00-05:00", bot_ids=["bot-1", ""], own_ids=["", "42"],
                               events=heard)
    assert [(i.key, i.contact, i.shown_name, i.subject, i.outcome) for i in queue.items] == [
        ("77", "77", "Ana", "boas_vindas", ""), ("88", "88", "", "boas_vindas", "")]
    assert [item.key for item in items] == ["77", "77", "88"]
    assert heard == [("welcome_join_failed", {"scope": SCOPE, "channel": CHANNEL, "error": "AttributeError"})]


async def test_the_check_of_who_joins_is_recorded_under_its_own_subject():
    world = World()
    await world.join("Ana", subject=SUBJECT_RECEPTION)
    assert [item.subject for item in world.queue.items] == ["recepcao"]
    world.queue.fails = {"add"}
    await world.join("Bento")           # with nobody to hear of it, still no exception
    for missing in ({"scope": ""}, {"channel": ""}, {"group": ""}):
        with pytest.raises(LeagueDataError, match="destination_required"):
            await record_joins(world.queue, **{**dict(scope=SCOPE, channel=CHANNEL, group=GROUP, members=(), at="",
                                                      same_number=same), **missing})


def test_a_person_does_not_show_in_a_repr():
    assert "77" not in repr(Joined("77", "Ana")) and "Ana" not in repr(Joined("77", "Ana"))
    assert Joined("77").name == ""
    for made in (Joined("77"), RULES, WelcomeOption(True, 9)):
        with pytest.raises(FrozenInstanceError):
            setattr(made, next(iter(vars(made))), None)


# ── what it is built with ────────────────────────────────────────────────────────────────────────────

def test_the_texts_it_asks_for():
    assert [(t.key, t.audience, t.fields, t.editable) for t in day_welcome.TEXTS] == [
        ("welcome.day", "room", ("names", "n"), True), ("welcome.day_no_names", "room", (), False),
        ("team.welcome_unsure", "team", (), False), ("team.batch_failed", "team", (), False)]
    with pytest.raises(PackRefused):
        World().worker(texts=marker_texts(day_welcome.TEXTS[1:]))


def test_a_batch_has_an_id_of_its_own():
    world = World()
    worker = DailyWelcomeWorker(queue=world.queue, batches=world.batches, config=world.config, ledger=world.ledger,
                                sender=world.sender, texts=marker_texts(day_welcome.TEXTS), language="en",
                                now=world.clock, rules=RULES)
    assert worker._new_batch_id() != worker._new_batch_id()


@pytest.mark.parametrize("wrong", [
    {"attempts": 0}, {"attempts": True}, {"max_names": 0}, {"max_names": 2.0}, {"retry_after": timedelta(0)},
    {"cut_after": timedelta(0)}, {"default_hour": 24}, {"default_hour": -1}, {"default_hour": "9"},
    {"default_hour": False}], ids=range(10))
def test_rules_that_are_none_are_refused(wrong):
    with pytest.raises(ValueError):
        replace(RULES, **wrong)


def test_the_rules_have_no_default():
    with pytest.raises(TypeError):
        WelcomeRules()
    assert replace(RULES, attempts=1, max_names=1, default_hour=0).default_hour == 0
    assert replace(RULES, default_hour=23).default_hour == 23


def test_the_clock_of_these_tests_has_a_zone():
    assert Clock()().utcoffset() == ZONE.utcoffset(None)
