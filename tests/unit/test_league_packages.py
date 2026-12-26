"""The package of a newcomer in private: who gets one, when it is its turn, and that one package is one send."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import timedelta

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import SENT_PACKAGE, SENT_RECEPTION_NOTICE, Sent
from cogno_praxis.league.workers.pace import PaceRules, SendPace, person_digest
from cogno_praxis.league.workers.packages import PackageDelivery, PackageSender
from cogno_praxis.league.workers.reception import ReceptionNumbers
from tests.unit._league_workers import CHANNEL, SCOPE, Clock, Heard, Ledger, Outbox, lowest

NUMBERS = ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 10, 50), grace_hours=(30, 5, 60),
                           max_removals_day=(2, 0, 7))
PACE = PaceRules(per_day=40, pause_s=(6.0, 9.0), gap_parts=(0.5, 2.0))
ON = {"entry": {"enabled": True}, "reception": {"private": True, "write_first": True}}
DELIVERED, REFUSED, UNSURE = PackageDelivery(Delivery.DELIVERED), PackageDelivery(Delivery.REFUSED), \
    PackageDelivery(Delivery.UNSURE)


def forms(channel: str, address: str) -> "tuple[str, ...]":
    return ("0" + address.lstrip("0"), address.lstrip("0"))


class App:
    def __init__(self, data=ON, *, pace=PACE, text="the package", **more) -> None:
        self.clock, self.sender, self.heard, self.ledger = Clock(), Outbox(), Heard(), Ledger()
        self.data, self.text, self.asked, self.wrote = data, text, [], set()
        self.packages = PackageSender(**{**dict(
            ledger=self.ledger, sender=self.sender, pace=SendPace(self.ledger, pace, draw=lowest), numbers=NUMBERS,
            forms=forms, compose=self.compose, wrote_before=self.wrote_before, events=self.heard), **more})

    async def compose(self, *asked):
        self.asked.append(asked)
        if isinstance(self.text, Exception):
            raise self.text
        return self.text

    async def wrote_before(self, scope, channel, address):
        return (scope, channel, address) in self.wrote

    async def deliver(self, contact="71", ref="b1:7", **more) -> PackageDelivery:
        return await self.packages.deliver(**{**dict(scope=SCOPE, channel=CHANNEL, contact=contact, ref=ref,
                                                     data=self.data, now=self.clock()), **more})

    def written(self) -> "list[str]":
        return [sent[2] for sent in self.sender.sent]


async def test_a_package_is_booked_and_goes_to_the_member_in_private():
    app = App()
    app.sender.before = lambda sent: booked.extend(app.ledger.lines)
    booked: list = []
    assert await app.deliver() == DELIVERED
    assert app.sender.sent == [("contact", SCOPE, "71", "the package")]
    assert app.asked == [(SCOPE, CHANNEL, "71", ON, app.clock())]
    line, = app.ledger.lines
    assert booked == [replace(line, ok=False)]
    assert (line.kind, line.ref, line.contact, line.day, line.ok, line.channel) == (
        "pacote", "b1:7", "71", "2031-05-06", True, CHANNEL)
    assert app.heard == [("package_private", {"scope": SCOPE, "channel": CHANNEL, "outcome": "delivered",
                                              "error": ""})]


@pytest.mark.parametrize("text, invitation", [
    ("see https://chat.whatsapp.com/abc", True), ("see https://t.me/+abc", True), ("see https://t.me/name", False)],
    ids=range(3))
async def test_it_says_whether_the_way_into_a_group_was_in_it(text, invitation):
    app = App(text=text)
    assert await app.deliver() == PackageDelivery(Delivery.DELIVERED, invitation)
    assert await app.deliver() == PackageDelivery(Delivery.DELIVERED, invitation)
    assert (await app.deliver(ref="b1:8", contact="72")).invitation is invitation       # held
    app.packages = App(text=text, pace=PACE).packages
    assert (await app.deliver(data={**ON, "reception": {"private": True}})).invitation is invitation


# ── one package, one send ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, first", [
    (Delivery.DELIVERED, DELIVERED), (Delivery.REFUSED, REFUSED), (Delivery.UNSURE, UNSURE), (True, UNSURE),
    (OSError("71"), UNSURE)], ids=range(5))
async def test_asking_again_sends_nothing_and_says_what_became_of_it(answer, first):
    app = App()
    app.sender.answers = [answer]
    assert await app.deliver() == first
    assert app.heard[0][1]["outcome"] == first.outcome.value and len(app.heard) == 1
    for _ in range(2):
        # the line of a refusal says only that it is not known to have arrived
        assert await app.deliver() == (DELIVERED if first == DELIVERED else UNSURE)
    assert app.written() == ["71"] and len(app.ledger.lines) == 1 and len(app.heard) == 1


async def test_a_package_that_another_runner_booked_is_not_sent():
    app = App()
    real = app.ledger.of_kind

    async def before(scope, kind):
        return []

    app.ledger.of_kind = before
    await app.ledger.reserve(Sent(scope=SCOPE, channel=CHANNEL, kind=SENT_PACKAGE, day="2031-05-06", contact="71",
                                  ref="b1:7"), at=app.clock().isoformat())
    assert await app.deliver() == UNSURE
    await app.ledger.confirm(SCOPE, SENT_PACKAGE, "b1:7", at=app.clock().isoformat())
    app.ledger.of_kind = real
    assert await app.deliver() == DELIVERED and app.sender.sent == []


# ── who gets one ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data", [
    {}, None, {**ON, "entry": {"enabled": False}}, {**ON, "reception": {"private": False, "write_first": True}},
    {**ON, "reception": {"private": "true", "write_first": True}},
    {**ON, "reception": {"private": True, "write_batch": 99}}], ids=range(6))
async def test_a_company_that_did_not_switch_it_on_sends_none(data):
    app = App()
    assert app.packages.enabled(data) is False and app.packages.enabled(ON) is True
    assert await app.deliver(data=data) == REFUSED
    assert app.asked == app.sender.sent == app.ledger.lines == app.heard == []


@pytest.mark.parametrize("text", [None, ""], ids=["none", "empty"])
async def test_with_nothing_for_them_nothing_is_sent(text):
    app = App(text=text)
    assert await app.deliver() == REFUSED
    assert app.sender.sent == app.ledger.lines == app.heard == []


async def test_who_never_wrote_in_private_is_written_to_only_with_the_switch():
    app = App({**ON, "reception": {"private": True}})
    app.wrote = {(SCOPE, CHANNEL, "72"), ("scope-2", CHANNEL, "71")}
    assert await app.deliver() == REFUSED
    assert app.sender.sent == app.ledger.lines == []
    assert app.heard == [("package_private", {"scope": SCOPE, "channel": CHANNEL, "outcome": "refused", "error": ""})]
    assert await app.deliver("72", "b1:8") == DELIVERED
    bare = App({**ON, "reception": {"private": True}}, wrote_before=None)
    assert await bare.deliver("72", "b1:8") == REFUSED


@pytest.mark.parametrize("answer", ["yes", 1, None], ids=str)
async def test_only_a_true_says_that_somebody_wrote(answer):
    async def wrote(*_):
        return answer

    assert await App({**ON, "reception": {"private": True}}, wrote_before=wrote).deliver() == REFUSED


@pytest.mark.parametrize("kind, ref, contact", [
    (SENT_PACKAGE, "b0:7", "071"), (SENT_RECEPTION_NOTICE, f"room-a:{person_digest(CHANNEL, '71', forms)}:2031-01-01", "")],
    ids=["a package", "a notice"])
async def test_the_first_message_to_somebody_is_the_only_one(kind, ref, contact):
    app = App()
    app.ledger.lines = [Sent(scope=SCOPE, channel=CHANNEL, kind=kind, day="2031-01-01", contact=contact, ref=ref,
                             sent_at="2031-01-01T10:00:00-05:00")]
    assert await app.deliver() == REFUSED and app.sender.sent == [] and len(app.ledger.lines) == 1
    app.wrote = {(SCOPE, CHANNEL, "71")}            # somebody who answers is in a conversation
    assert await app.deliver() == DELIVERED
    weaker = App(repeat_first=True)
    weaker.ledger.lines = app.ledger.lines[:1]
    assert await weaker.deliver() == DELIVERED


@pytest.mark.parametrize("value", [1, "true", None], ids=str)
async def test_only_the_boolean_arms_the_weaker_option(value):
    app = App(repeat_first=value)
    assert await app.deliver() == DELIVERED
    app.clock.ahead(days=1)
    assert await app.deliver(ref="b2:7") == REFUSED


# ── when it is its turn ──────────────────────────────────────────────────────────────────────────────

async def test_a_package_that_is_not_its_turn_waits_and_books_nothing():
    app = App()
    assert await app.deliver() == DELIVERED
    assert await app.deliver("72", "b1:8") == PackageDelivery(None, False, timedelta(seconds=6))
    assert app.written() == ["71"] and len(app.ledger.lines) == 1 and len(app.heard) == 1
    app.clock.ahead(seconds=6)
    assert await app.deliver("72", "b1:8") == DELIVERED
    app.clock.ahead(seconds=6)
    assert await app.deliver("73", "b1:9") == DELIVERED             # three: one fewer than four
    app.clock.ahead(seconds=6)
    assert (await app.deliver("74", "b1:10")).wait > timedelta(minutes=9)
    # one that already went takes no place, whenever it is asked for
    assert await app.deliver("72", "b1:8") == DELIVERED


async def test_a_company_that_writes_to_fewer_at_a_time_waits_longer():
    app = App({**ON, "reception": {"private": True, "write_first": True, "write_batch": 2, "write_gap_minutes": 50}})
    assert await app.deliver() == DELIVERED
    app.clock.ahead(seconds=6)
    assert timedelta(minutes=24) < (await app.deliver("72", "b1:8")).wait <= timedelta(minutes=100)


async def test_a_day_that_is_full_sends_no_more_and_the_room_says_how_to_ask():
    app = App(pace=replace(PACE, per_day=1))
    assert await app.deliver() == DELIVERED
    app.clock.ahead(hours=3)
    assert await app.deliver("72", "b1:8") == REFUSED
    assert app.written() == ["71"] and len(app.ledger.lines) == 1 and app.heard[-1][1]["error"] == "DayFull"


# ── what fails ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("call", ["of_kind", "reserve"])
async def test_a_ledger_that_does_not_answer_sends_nothing(call):
    app = App()
    app.ledger.fails = {call}
    assert await app.deliver() == REFUSED and app.sender.sent == []
    assert app.heard == [("package_private", {"scope": SCOPE, "channel": CHANNEL, "outcome": "refused",
                                              "error": "Down"})]


async def test_a_package_that_cannot_be_written_is_not_sent():
    app = App(text=RuntimeError("71"))
    assert await app.deliver() == REFUSED and app.sender.sent == app.ledger.lines == []
    assert app.heard[0][1]["error"] == "RuntimeError" and "71" not in str(app.heard)


async def test_one_that_was_delivered_and_could_not_be_written_down_was_delivered():
    app = App()
    app.ledger.fails = {"confirm"}
    assert await app.deliver() == DELIVERED
    assert app.heard[0][1] == {"scope": SCOPE, "channel": CHANNEL, "outcome": "delivered", "error": "Down"}
    assert await app.deliver() == UNSURE and app.written() == ["71"]


@pytest.mark.parametrize("missing", [{"scope": ""}, {"channel": " "}, {"contact": ""}, {"ref": ""}], ids=str)
async def test_a_call_that_does_not_say_whose_it_is_is_refused(missing):
    app = App()
    with pytest.raises(LeagueDataError, match="destination_required"):
        await app.deliver(**missing)
    assert app.sender.sent == app.asked == []


def test_what_became_of_a_package_does_not_change():
    with pytest.raises(FrozenInstanceError):
        DELIVERED.outcome = None


async def test_it_works_with_nobody_to_hear_of_it():
    assert await App(events=None).deliver() == DELIVERED
