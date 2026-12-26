"""The reply to a room: when it goes, what it says, what goes in private first, and that one reply is one send."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from functools import partial

import pytest

from cogno_praxis.league.entry import policy_from_mapping
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.gallery import GalleryRules, send_gallery_item
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    SENT_GALLERY, SENT_PACKAGE, SENT_TEAM_NOTICE, SUBJECT_CERTIFICATE, SUBJECT_DELIVERY, SUBJECT_RECEPTION,
    SUBJECT_WELCOME, Batch, QueueItem, ReadyGroup, Sent,
)
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.workers import room_batch
from cogno_praxis.league.workers.pace import PaceRules, SendPace
from cogno_praxis.league.workers.packages import PackageSender
from cogno_praxis.league.workers.reception import ReceptionNumbers
from cogno_praxis.league.workers.room_batch import BatchRules, RoomBatchWorker
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_workers import (
    CHANNEL, SCOPE, Batches, Clock, Config, Heard, Ledger, Outbox, Queue, lowest,
    over_memory, stopped_before_the_save,
)

GROUP = "room-a"
RULES = BatchRules(attempts=4, retry_after=timedelta(seconds=45), cut_after=timedelta(minutes=2))
DATA = {"batch": {"quiet_s": 10, "max_s": 60, "max_names": 4}, "private": {"wa": "+1 555 0100", "tg": "@a_bot"},
        "owner_alert": {"contact_id": "team-1"}}
PRIVATE = {**DATA, "entry": {"enabled": True}, "reception": {"private": True, "write_first": True}}
NUMBERS = ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 10, 50), grace_hours=(30, 5, 60),
                           max_removals_day=(2, 0, 7))
PACE = PaceRules(per_day=40, pause_s=(6.0, 9.0), gap_parts=(0.5, 2.0))
LATE, LOST = says("team.batch_failed"), says("team.batch_unsure")
LINK = "https://wa.me/15550100?text=%3Cbatch.touch_phrase%3E%20cert"


def named(*names: str, rest: int = 0) -> str:
    return f"<people {'|'.join(names)} +{rest}>"


def reply(*names: str, rest: int = 0, link: str = LINK) -> str:
    return says("batch.room", names=named(*names, rest=rest), link=link)


class World:
    """A company and as many runners as a test wants. Nobody has arrived yet, and it is 14:00."""

    def __init__(self, data=None, *, runners: int = 1, rules=RULES, private: bool = False, pace=PACE,
                 **more) -> None:
        self.clock, self.sender, self.heard = Clock(), Outbox(), Heard()
        self.batches, self.ledger = Batches(), Ledger()
        self.config, self.queue = Config(data or (PRIVATE if private else DATA)), Queue(self.batches)
        self.rules, self.more, self._n, self.invitation = rules, more, 0, True
        self.packages = PackageSender(ledger=self.ledger, sender=self.sender, numbers=NUMBERS,
                                      pace=SendPace(self.ledger, pace, draw=lowest), compose=self.compose,
                                      forms=lambda channel, address: (address,)) if private else None
        self.runners = [self.worker() for _ in range(runners)]

    async def compose(self, scope, channel, contact, data, now):
        return f"package {contact}" + " https://t.me/+abc" * self.invitation

    def _id(self) -> str:
        self._n += 1
        return f"b{self._n}"

    def worker(self, **more) -> RoomBatchWorker:
        return RoomBatchWorker(**{**dict(
            queue=self.queue, batches=self.batches, config=self.config, ledger=self.ledger, sender=self.sender,
            texts=marker_texts(room_batch.TEXTS), language="en", now=self.clock, rules=self.rules,
            packages=self.packages, events=self.heard, new_batch_id=self._id), **self.more, **more})

    async def paste(self, *names: str, group: str = GROUP, channel: str = CHANNEL, **more) -> None:
        for name in names:
            await self.queue.add(QueueItem(**{**dict(
                scope=SCOPE, channel=channel, group=group, subject=SUBJECT_CERTIFICATE, key=f"k-{name}",
                contact=f"c-{name}", shown_name=name, outcome="new"), **more}), at=self.clock().isoformat())

    async def seconds(self, n: int, step: int = 5) -> None:
        for _ in range(0, n, step):
            for runner in self.runners:
                await runner.tick()
            self.clock.ahead(seconds=step)

    def replied(self) -> "list[str]":
        return [sent[4] for sent in self.sender.to("room")]

    def private(self) -> "list[str]":
        return [sent[2] for sent in self.sender.to("contact") if sent[2] != "team-1"]

    def team(self) -> "list[str]":
        return [sent[3] for sent in self.sender.to("contact") if sent[2] == "team-1"]

    def states(self) -> "list[str]":
        return [batch.state for batch in self.batches.all.values()]


# ── when it goes, and what it says ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("runners", [1, 2])
async def test_one_message_for_everybody_who_arrived(runners):
    world = World(runners=runners)
    await world.paste("Ana", "Bento")
    await world.seconds(10)
    assert world.sender.sent == []
    at = world.clock().isoformat()
    await world.seconds(300)
    assert world.sender.sent == [("room", SCOPE, CHANNEL, GROUP, reply("Ana", "Bento"))]
    assert world.batches.saved == [Batch(scope=SCOPE, id="b1", channel=CHANNEL, group=GROUP, subject="cert", size=2,
                                         state="enviando", attempts=0, created_at=at, next_attempt_at=at)]
    assert world.batches.marks == [("b1", "enviado", 1)] and world.ledger.lines == []
    assert world.heard == [("batch_sent", {"scope": SCOPE, "channel": CHANNEL, "n": 2, "names": 2})]


@pytest.mark.parametrize("stores", [lambda world: world, over_memory], ids=["double", "memory"])
@pytest.mark.parametrize("between", ["save", "sending"], ids=["first try", "second try"])
async def test_a_batch_that_two_processes_read_together_is_one_message(between, stores):
    """The other process works between what this one read, or wrote, and its try."""
    world = stores(World(runners=0))
    await world.paste("Ana")
    world.clock.ahead(minutes=2)
    first, other, went = world.worker(), world.worker(), []
    if between == "sending":
        world.sender.answers = [Delivery.REFUSED]
        await first.tick()
        world.clock.ahead(minutes=2)
        world.sender.sent.clear()
    asked = getattr(world.batches, between)

    async def and_the_other_one_works(*what):
        answer = await asked(*what)
        if not went:
            went.append(1)
            await other.tick()
        return answer
    setattr(world.batches, between, and_the_other_one_works)
    await first.tick()
    assert went and world.replied() == [reply("Ana")] and len(world.sender.sent) == 1


async def test_people_who_keep_arriving_do_not_hold_the_first_for_ever():
    world = World()
    for n in range(12):
        await world.paste(f"Ana{chr(65 + n)}")
        await world.seconds(5)
    assert world.replied() == []
    await world.seconds(5)
    assert len(world.replied()) == 1 and world.queue.waiting() == []


async def test_names_are_said_up_to_a_number_and_who_has_none_is_not_counted():
    world = World()
    await world.paste("Ana", "Bento", "", "www.example.org", "Carla", "Davi", "Elis", "Fabio")
    await world.seconds(15)
    assert world.replied() == [reply("Ana", "Bento", "Carla", "Davi", rest=2)]
    assert world.heard == [("batch_sent", {"scope": SCOPE, "channel": CHANNEL, "n": 8, "names": 4})]


async def test_with_nobody_to_name_it_still_goes():
    world = World()
    await world.paste("", key="7")
    await world.seconds(15)
    assert world.replied() == [reply()]


@pytest.mark.parametrize("channel, data, text", [
    ("telegram", DATA, reply("Ana", link="https://t.me/a_bot?start=liga_cert")),
    (CHANNEL, {**DATA, "private": {}}, says("batch.room_no_link", names=named("Ana"))),
    ("web", DATA, says("batch.room_no_link", names=named("Ana")))], ids=["telegram", "no number", "another channel"])
async def test_the_link_is_the_one_of_the_channel(channel, data, text):
    world = World(data)
    await world.paste("Ana", channel=channel)
    await world.seconds(15)
    assert world.sender.sent == [("room", SCOPE, channel, GROUP, text)]


async def test_each_room_and_each_company_has_its_own():
    world = World()
    world.config.by_scope["scope-2"] = {**DATA, "private": {"wa": "777"}}
    await world.paste("Ana")
    await world.paste("Bento", group="room-b")
    await world.paste("Carla", scope="scope-2")
    await world.seconds(15)
    assert world.sender.sent == [
        ("room", SCOPE, CHANNEL, GROUP, reply("Ana")), ("room", SCOPE, CHANNEL, "room-b", reply("Bento")),
        ("room", "scope-2", CHANNEL, GROUP, reply("Carla", link=LINK.replace("15550100", "777")))]


async def test_what_is_not_a_certificate_is_not_replied_to_and_said_once():
    world = World()
    for subject in (SUBJECT_WELCOME, SUBJECT_RECEPTION, SUBJECT_DELIVERY):
        await world.paste("Ana", subject=subject)
        await world.batches.save(Batch(scope=SCOPE, id=subject, channel=CHANNEL, group=GROUP, subject=subject,
                                       next_attempt_at=world.clock().isoformat()))
    await world.seconds(300)
    assert world.sender.sent == [] and world.states() == ["enviando"] * 3 and len(world.queue.waiting()) == 3
    assert world.heard == [("batch_no_worker", {"scope": SCOPE, "channel": CHANNEL, "subject": "liga2"})]
    old = "2031-05-06T13:00:00-05:00"

    async def ready(at):
        return [ReadyGroup(SCOPE, CHANNEL, GROUP, "Ana wrote this", old, old, 1)] * 2

    world.queue.ready = ready
    await world.seconds(10)
    assert world.heard[1:] == [("batch_no_worker", {"scope": SCOPE, "channel": CHANNEL, "subject": "unknown"})]


# ── one reply, one send ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("runners", [1, 2])
@pytest.mark.parametrize("refusals, sends", [(1, 2), (3, 4), (4, 4)])
async def test_a_refusal_is_tried_again_so_many_times_and_then_the_team_is_told(runners, refusals, sends):
    world = World(runners=runners)
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED] * refusals
    times = []
    world.sender.before = lambda sent: times.append(world.clock())
    await world.seconds(1800)
    lost = refusals == 4
    assert world.replied() == [reply("Ana")] * sends and world.team() == [LATE] * lost
    assert times[1] - times[0] == timedelta(seconds=45)
    assert world.states() == ["falhou" if lost else "enviado"]
    assert world.batches.marks == [("b1", "enviando" if n < sends else world.states()[0], n)
                                   for n in range(1, sends + 1)]
    assert world.heard.of("batch_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "attempts": n, "error": "refused"} for n in range(1, refusals + 1)]
    assert world.heard.of("batch_team_told") == [
        {"scope": SCOPE, "channel": CHANNEL, "outcome": "delivered"}] * lost
    assert [(line.kind, line.ref, line.contact, line.ok, line.day) for line in world.ledger.lines] == [
        ("aviso_dono", "b1", "team-1", True, "2031-05-06")] * lost


@pytest.mark.parametrize("runners", [1, 2])
@pytest.mark.parametrize("answer", [Delivery.UNSURE, None, True, TimeoutError("cut")], ids=range(4))
async def test_an_answer_that_was_lost_is_never_repeated(answer, runners):
    world = World(runners=runners)
    await world.paste("Ana")
    world.sender.answers = [answer]
    await world.seconds(1800)
    assert world.replied() == [reply("Ana")] and world.team() == [LOST] and world.states() == ["falhou"]
    assert world.heard.of("batch_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "unconfirmed"}]


async def test_the_weaker_option_repeats_it_as_a_refusal():
    world = World(repeat_unsure=True)
    await world.paste("Ana")
    world.sender.answers = [Delivery.UNSURE, OSError("cut")]
    await world.seconds(600)
    assert world.replied() == [reply("Ana")] * 3 and world.team() == [] and world.states() == ["enviado"]
    assert {fields["error"] for fields in world.heard.of("batch_failed")} == {"unconfirmed"}
    world = World(repeat_unsure=True)
    await world.paste("Ana")
    world.sender.answers = [Delivery.UNSURE] * 4
    await world.seconds(600)
    assert world.replied() == [reply("Ana")] * 4 and world.team() == [LATE]


@pytest.mark.parametrize("value", [1, "true", None], ids=str)
async def test_only_the_boolean_arms_the_weaker_option(value):
    world = World(repeat_unsure=value)
    await world.paste("Ana")
    world.sender.answers = [Delivery.UNSURE]
    await world.seconds(600)
    assert len(world.replied()) == 1


async def test_who_arrives_between_two_tries_is_in_the_message():
    world = World()
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(15)
    world.clock.ahead(seconds=35)
    await world.paste("Bento")              # five seconds before the second try
    await world.seconds(10)
    assert world.replied()[1:] == [reply("Ana", "Bento")] and world.queue.waiting() == []
    assert world.batches.marks == [("b1", "enviando", 1), ("b1", "enviado", 2)]


async def test_who_waited_enough_while_another_reply_is_tried_again_has_their_own():
    world = World()
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(15)
    await world.paste("Bento")
    await world.seconds(60)
    assert world.replied() == [reply("Ana"), reply("Bento"), reply("Ana")]


async def test_a_try_is_due_at_an_instant_whatever_zone_it_is_written_in():
    world = World()
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(15)
    key, batch = next(iter(world.batches.all.items()))
    due = datetime.fromisoformat(batch.next_attempt_at)
    world.batches.all[key] = replace(batch, next_attempt_at=due.astimezone(timezone(timedelta(hours=9))).isoformat())
    world.clock.when = due - timedelta(seconds=1)
    await world.seconds(1, step=1)
    assert len(world.replied()) == 1
    await world.seconds(1, step=1)
    assert len(world.replied()) == 2


async def test_with_no_contact_nobody_is_told():
    world = World({**DATA, "owner_alert": {}}, rules=replace(RULES, attempts=1))
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(60)
    assert world.team() == [] and world.heard.of("batch_team_told")[0]["outcome"] == "no_contact"
    assert [(line.kind, line.contact, line.ok) for line in world.ledger.of(SENT_TEAM_NOTICE)] == [("aviso_dono", "", False)]


async def test_a_team_that_did_not_answer_is_not_told_again():
    world = World(rules=replace(RULES, attempts=1))
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED, Delivery.UNSURE]
    await world.seconds(600)
    assert world.team() == [LATE] and world.heard.of("batch_team_told")[0]["outcome"] == "unsure"
    assert [line.ok for line in world.ledger.lines] == [False]
    # and one that another runner told is not said a second time
    world = World(rules=replace(RULES, attempts=1))
    world.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_TEAM_NOTICE, day="2031-05-06",
                               contact="team-1", ref="b1", sent_at="2031-05-06T14:00:00-05:00")]
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(60)
    assert world.team() == [] and world.heard.of("batch_team_told") == []


async def test_a_text_no_room_may_read_is_as_a_refusal():
    world = World()
    texts = marker_texts(room_batch.TEXTS)
    good, texts._words = texts._words, {"en": None}
    world.runners = [world.worker(texts=texts)]
    await world.paste("Ana")
    await world.seconds(15)
    assert world.sender.sent == []
    assert world.heard.of("batch_failed")[0] == {
        "scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "AttributeError"}
    texts._words = good
    await world.seconds(60)
    assert world.replied() == [reply("Ana")]


# ── a restart, and a storage that fails ──────────────────────────────────────────────────────────────

class Cut(BaseException):
    """The process went down in the middle."""


async def test_a_try_that_a_restart_cut_is_closed_without_another():
    world = World(runners=2)
    await world.paste("Ana")
    world.sender.answers = [Cut()]
    with pytest.raises(Cut):
        await world.seconds(60)
    world.runners = [world.worker(), world.worker()]
    await world.seconds(120)
    assert world.states() == ["enviando"] and world.team() == []        # another may be sending it
    await world.seconds(5)
    assert world.states() == ["falhou"] and world.team() == [LOST] and len(world.replied()) == 1
    assert world.heard.of("batch_failed") == [
        {"scope": SCOPE, "channel": CHANNEL, "attempts": 1, "error": "interrupted"}]


async def test_the_weaker_option_makes_it_again_at_once():
    world = World(repeat_unsure=True)
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED, Cut()]
    with pytest.raises(Cut):
        await world.seconds(120)
    world.runners = [world.worker()]
    await world.runners[0].tick()
    assert world.replied() == [reply("Ana")] * 3 and world.states() == ["enviado"]
    assert world.batches.marks[-2:] == [("b1", "enviando", 1), ("b1", "enviado", 2)]
    # a batch that was claimed and never saved is one too, and whoever arrived since goes in it
    world = World(repeat_unsure=True)
    await world.paste("Ana")
    await world.queue.claim_batch(SCOPE, CHANNEL, GROUP, SUBJECT_CERTIFICATE, batch="b0", at=world.clock().isoformat())
    await world.paste("Bento")
    await world.runners[0].tick()
    assert world.replied() == [reply("Ana", "Bento")] and world.batches.marks[0] == ("b0", "enviando", 0)


async def test_the_time_a_try_is_seen_starts_again_when_it_is_on_its_way_again():
    world = World()
    batch = Batch(scope=SCOPE, id="slow", channel=CHANNEL, group=GROUP, subject=SUBJECT_CERTIFICATE, attempts=1)
    await world.batches.save(batch)
    await world.seconds(100)
    await world.batches.save(replace(batch, next_attempt_at=(world.clock() + timedelta(hours=1)).isoformat()))
    await world.seconds(5)
    await world.batches.save(batch)
    await world.seconds(120)
    assert world.states() == ["enviando"]
    await world.seconds(5)
    assert world.states() == ["falhou"]


async def test_a_reply_that_was_delivered_and_could_not_be_written_down_is_not_repeated():
    world = World()
    await world.paste("Ana")
    world.batches.fails = {"mark"}
    await world.seconds(15)
    world.batches.fails = set()
    await world.seconds(600)
    assert world.replied() == [reply("Ana")] and world.team() == [LOST]


async def test_a_storage_that_fails_before_the_room_is_reached_costs_no_try():
    world = World()
    await world.paste("Ana")
    world.queue.fails = {"items_of"}
    await world.seconds(15)
    assert world.sender.sent == [] and world.batches.marks == [("b1", "enviando", 0)]
    assert world.heard.of("batch_failed") == [{"scope": SCOPE, "channel": CHANNEL, "attempts": 0, "error": "Down"}]
    world.queue.fails = set()
    await world.seconds(60)
    assert world.replied() == [reply("Ana")] and world.states() == ["enviado"]


@pytest.mark.parametrize("runners", [1, 2])
async def test_people_who_were_taken_and_never_replied_to_go_back(runners):
    world = World(runners=runners)
    await world.paste("Ana", "Bento")
    world.batches.fails = {"save"}
    await world.seconds(15)
    assert world.queue.waiting() == [] and world.sender.sent == []
    world.batches.fails = set()
    await world.seconds(110)
    await world.paste("Carla")
    await world.seconds(5)
    assert world.sender.sent == []              # another runner may be writing it down
    await world.seconds(60)
    assert world.replied() == [reply("Ana", "Bento", "Carla")] and world.team() == []
    assert sorted(world.states()) == ["enviado", "falhou"] and world.batches.marks[0] == ("b1", "falhou", 0)
    assert len(world.heard.of("batch_failed")) == 1


async def test_a_batch_whose_people_were_erased_replies_to_nobody():
    world = World()
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(15)
    world.queue.items = []
    await world.seconds(60)
    assert len(world.sender.sent) == 1 and world.states() == ["enviado"]


@pytest.mark.parametrize("stores", [lambda world: world, over_memory], ids=["double", "memory"])
async def test_a_stop_between_the_claim_and_the_save_loses_nobody(stores):
    world = stores(World(runners=0))
    await world.paste("Ana", "Bento")
    world.clock.ahead(minutes=2)
    await stopped_before_the_save(world, world.worker().tick)
    world.runners = [world.worker()]
    await world.seconds(3_600, step=30)
    assert len(world.replied()) == 1 and "Ana|Bento" in world.replied()[0]


async def test_a_group_that_another_runner_took_leaves_no_batch():
    world = World()
    await world.paste("Ana")

    async def nobody(*_, **__):
        return []

    world.queue.claim_batch = nobody
    await world.seconds(60)
    assert world.batches.saved == [] and world.sender.sent == [] and world.heard == []


async def test_one_that_fails_does_not_stop_the_others():
    world = World()
    world.config.by_scope["scope-0"] = "what"
    await world.paste("Ana", scope="scope-0")
    await world.paste("Bento", scope=" ")
    await world.paste("Carla")
    for name, due in (("bad", "soon"), ("good", world.clock().isoformat())):
        await world.batches.save(Batch(scope=SCOPE, id=name, channel=CHANNEL, group="room-z", attempts=2,
                                       subject=SUBJECT_CERTIFICATE, next_attempt_at=due))
    await world.seconds(15)
    assert world.replied() == [reply("Carla")] and world.batches.all[(SCOPE, "good")].state == "enviado"
    assert {(fields["scope"], fields["attempts"], fields["error"]) for fields in world.heard.of("batch_failed")} == {
        (SCOPE, 2, "LeagueDataError"), (" ", 0, "LeagueDataError"), ("scope-0", 0, "LeagueDataError")}


async def test_a_clock_with_no_zone_sends_nothing():
    world = World()
    await world.paste("Ana")
    world.clock.when = world.clock.when.replace(tzinfo=None)
    with pytest.raises(LeagueDataError, match="zone_required"):
        await world.runners[0].tick()
    assert world.sender.sent == []


# ── the packages first ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("invitation, key", [(True, "batch.room_sent_private"), (False, "batch.room_sent_private_short")])
async def test_each_member_gets_theirs_before_the_room_is_told(invitation, key):
    world = World(private=True)
    world.invitation = invitation
    await world.paste("Ana", "Bento")
    await world.seconds(60, step=1)
    assert [sent[0] for sent in world.sender.sent] == ["contact", "contact", "room"]
    assert world.private() == ["c-Ana", "c-Bento"]
    assert world.replied() == [says(key, names=named("Ana", "Bento"))]
    assert [line.ref for line in world.ledger.of(SENT_PACKAGE)] == ["b1:k-Ana", "b1:k-Bento"]


async def test_one_package_with_no_invitation_makes_the_text_the_short_one():
    world = World(private=True)

    async def compose(scope, channel, contact, data, now):
        return "https://t.me/+abc" if contact == "c-Ana" else "no way in"

    world.packages._compose = compose
    await world.paste("Ana", "Bento")
    await world.seconds(60, step=1)
    assert world.replied() == [says("batch.room_sent_private_short", names=named("Ana", "Bento"))]


async def test_a_package_that_waits_holds_the_reply_and_who_arrives_meanwhile_has_their_own():
    world = World(private=True)
    await world.paste("Ana", "Bento")
    await world.seconds(12, step=1)
    assert world.private() == ["c-Ana"] and world.replied() == []
    batch = world.batches.all[(SCOPE, "b1")]
    assert (batch.state, batch.attempts) == ("enviando", 0)
    assert datetime.fromisoformat(batch.next_attempt_at) == datetime(2031, 5, 6, 14, 0, 16, tzinfo=world.clock().tzinfo)
    await world.paste("Carla")
    await world.seconds(6, step=1)
    assert world.replied() == [says("batch.room_sent_private", names=named("Ana", "Bento"))]
    assert [item.shown_name for item in world.queue.waiting()] == ["Carla"]
    assert world.batches.marks[-1] == ("b1", "enviado", 1)


@pytest.mark.parametrize("answer", [Delivery.REFUSED, Delivery.UNSURE], ids=str)
async def test_when_a_package_is_not_known_to_have_arrived_the_room_has_the_link(answer):
    world = World(private=True)
    await world.paste("Ana", "Bento")
    world.sender.answers = [answer]
    await world.seconds(60, step=1)
    assert world.private() == ["c-Ana", "c-Bento"] and world.replied() == [reply("Ana", "Bento")]


@pytest.mark.parametrize("more", [{"outcome": "other_number"}, {"outcome": ""}, {"contact": ""}], ids=str)
async def test_who_is_no_member_gets_none_and_the_room_has_the_link(more):
    world = World(private=True)
    await world.paste("Ana", **more)
    await world.paste("Bento")
    await world.seconds(60, step=1)
    assert world.private() == ["c-Bento"] and world.replied() == [reply("Ana", "Bento")]


@pytest.mark.parametrize("outcome", ["new", "again_same", "title_confirmed"])
async def test_every_member_gets_one(outcome):
    world = World(private=True)
    await world.paste("Ana", outcome=outcome)
    await world.seconds(15)
    assert world.private() == ["c-Ana"]


async def test_a_reply_that_is_tried_again_repeats_no_package():
    world = World(private=True, runners=2)
    await world.paste("Ana")
    world.sender.before = lambda sent: world.sender.answers.append(
        Delivery.REFUSED if sent[0] == "room" and len(world.replied()) < 2 else Delivery.DELIVERED)
    await world.seconds(600)
    assert world.private() == ["c-Ana"]
    assert world.replied() == [says("batch.room_sent_private", names=named("Ana"))] * 3


async def test_without_the_switch_or_the_sender_nothing_goes_in_private():
    world = World(DATA, private=True)
    await world.paste("Ana")
    await world.seconds(15)
    assert world.private() == [] and world.replied() == [reply("Ana")]
    world = World(PRIVATE)
    await world.paste("Ana")
    await world.seconds(15)
    assert world.private() == [] and world.replied() == [reply("Ana")]


async def test_a_day_that_is_full_leaves_the_link():
    world = World(private=True, pace=replace(PACE, per_day=1))
    await world.paste("Ana", "Bento")
    await world.seconds(60, step=1)
    assert world.private() == ["c-Ana"] and world.replied() == [reply("Ana", "Bento")]


# ── what comes after ─────────────────────────────────────────────────────────────────────────────────

async def test_after_a_reply_that_was_delivered_and_only_then():
    seen = []

    async def gallery(**asked):
        seen.append(asked)
        raise RuntimeError("c-Ana")

    world = World(gallery=gallery)
    await world.paste("Ana")
    world.sender.answers = [Delivery.REFUSED]
    await world.seconds(15)
    assert seen == []
    await world.seconds(60)
    assert seen == [dict(scope=SCOPE, channel=CHANNEL, group=GROUP, data=DATA, policy=policy_from_mapping(DATA),
                         now=seen[0]["now"])]
    assert world.states() == ["enviado"] and len(world.replied()) == 2
    assert world.heard[-1] == ("batch_gallery_failed", {"scope": SCOPE, "channel": CHANNEL, "error": "RuntimeError"})


async def test_the_gallery_of_the_league_takes_what_it_is_given():
    block = {"enabled": True, "items": [{"url": "https://example.org/lamp", "kind": "photo", "caption": "A lamp"}]}
    world = World({**DATA, "gallery_media": block})
    rules = GalleryRules(kinds=("photo",), per_day=2, per_day_range=(0, 5), max_items=9, max_url=99, max_caption=99)
    world.runners = [world.worker(gallery=partial(send_gallery_item, rules=rules, ledger=world.ledger,
                                                  sender=world.sender))]
    await world.paste("Ana")
    await world.seconds(60)
    assert world.replied() == [reply("Ana"), "A lamp\nhttps://example.org/lamp"]
    assert [line.ok for line in world.ledger.of(SENT_GALLERY)] == [True]


# ── what it is built with ────────────────────────────────────────────────────────────────────────────

def test_the_texts_it_asks_for():
    assert [(t.key, t.audience, t.fields, t.editable) for t in room_batch.TEXTS] == [
        ("batch.room", "room", ("names", "link"), True), ("batch.room_no_link", "room", ("names",), False),
        ("batch.room_sent_private", "room", ("names",), True),
        ("batch.room_sent_private_short", "room", ("names",), True), ("batch.touch_phrase", "private", (), False),
        ("team.batch_unsure", "team", (), False), ("team.batch_failed", "team", (), False)]
    with pytest.raises(PackRefused):
        World().worker(texts=marker_texts(room_batch.TEXTS[1:]))


@pytest.mark.parametrize("wrong", [
    {"attempts": 0}, {"attempts": True}, {"attempts": 2.0}, {"retry_after": timedelta(0)}, {"cut_after": timedelta(0)}],
    ids=range(5))
def test_rules_that_are_none_are_refused(wrong):
    with pytest.raises(ValueError):
        replace(RULES, **wrong)


def test_the_rules_have_no_default():
    with pytest.raises(TypeError):
        BatchRules()
    with pytest.raises(FrozenInstanceError):
        replace(RULES, attempts=1).attempts = 9


async def test_a_batch_has_an_id_of_its_own():
    world = World()
    world.more = {"new_batch_id": RoomBatchWorker.__init__.__kwdefaults__["new_batch_id"], "events": None}
    world.runners = [world.worker()]
    await world.paste("Ana")
    await world.paste("Bento", group="room-b")
    await world.seconds(15)
    assert len({name for _, name in world.batches.all}) == 2 and len(world.replied()) == 2
