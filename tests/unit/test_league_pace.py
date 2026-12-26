"""The pace of what the league writes first in private: the size of a round, the wait between two messages and
between two rounds, the messages of a day, and a ledger that cannot be read."""

from __future__ import annotations

import hashlib
import random
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.records import SENT_PACKAGE, SENT_RECEPTION_NOTICE, SENT_RECEPTION_TEAM, Sent
from cogno_praxis.league.workers.pace import (
    DayFull, PaceRules, SendPace, first_messages, fraction_of, gap_end, had_a_first_message, left_today, pause_of,
    person_digest, round_is_free, round_size,
)
from tests.unit._league_workers import CHANNEL, SCOPE, Clock, Down, Ledger, lowest

RULES = PaceRules(per_day=30, pause_s=(6.0, 9.0), gap_parts=(0.5, 2.0))
GAP = 20


def forms(channel: str, address: str) -> "tuple[str, ...]":
    """Two ways of writing a number, for the tests: with and without the 0 in front."""
    bare = address.lstrip("0")
    return ("0" + bare, bare) if channel == CHANNEL else (address,)


def line(ref: str, at, *, kind: str = SENT_PACKAGE, channel: str = CHANNEL, contact: str = "77",
         scope: str = SCOPE, ok: bool = False) -> Sent:
    return Sent(scope=scope, channel=channel, kind=kind, day=at.date().isoformat(), contact=contact, ref=ref, ok=ok,
                sent_at=at.isoformat())


class Turns:
    """Packages that ask for their turn, and are booked when they get it."""

    def __init__(self, rules: PaceRules = RULES, draw=lowest, most: int = 3) -> None:
        self.clock, self.ledger, self.most = Clock(), Ledger(), most
        self.pace = SendPace(self.ledger, rules, draw=draw)

    async def ask(self, ref: str, *, channel: str = CHANNEL, scope: str = SCOPE, book: bool = True):
        now = self.clock()
        wait = await self.pace.turn(scope, channel, ref, most=self.most, gap_minutes=GAP, now=now)
        if wait is None and book:
            self.ledger.lines.append(line(ref, now, channel=channel, scope=scope))
        return wait


def part(ref: str) -> timedelta:
    n = int(hashlib.sha256(ref.encode()).hexdigest()[:16], 16) / 2 ** 64
    return timedelta(minutes=GAP * (0.5 + 1.5 * n))


# ── a round ──────────────────────────────────────────────────────────────────────────────────────────

async def test_a_round_has_so_many_messages_with_a_wait_between_two_and_then_a_longer_one():
    turns = Turns(most=3)                       # the least draw: one fewer than three
    assert await turns.ask("b:1") is None
    assert await turns.ask("b:2") == timedelta(seconds=6)
    turns.clock.ahead(seconds=5)
    assert await turns.ask("b:2") == timedelta(seconds=1)
    turns.clock.ahead(seconds=1)
    assert await turns.ask("b:2") is None
    end = turns.clock() + part("b:2")
    turns.clock.ahead(seconds=60)
    assert await turns.ask("b:3") == end - turns.clock()
    turns.clock.when = end - timedelta(microseconds=1)
    assert await turns.ask("b:3") == timedelta(microseconds=1)
    turns.clock.when = end
    assert await turns.ask("b:3") is None
    assert await turns.ask("b:4") == timedelta(seconds=6)


async def test_a_new_process_waits_for_the_whole_time():
    turns = Turns()
    assert await turns.ask("b:1") is None
    turns.clock.ahead(seconds=30)
    turns.pace = SendPace(turns.ledger, RULES, draw=lowest)
    assert await turns.ask("b:2") == part("b:1") - timedelta(seconds=30)


async def test_a_message_of_another_worker_ends_the_round():
    turns = Turns()
    assert await turns.ask("b:1") is None
    turns.clock.ahead(seconds=10)
    ref = "room:0123456789ab:2031-05-06"
    turns.ledger.lines.append(line(ref, turns.clock(), kind=SENT_RECEPTION_NOTICE))
    assert await turns.ask("b:2") == part(ref)


async def test_a_turn_that_was_taken_and_not_used_costs_nothing():
    turns = Turns()
    turns.ledger.lines.append(line("b:0", turns.clock() - timedelta(hours=9)))
    assert await turns.ask("b:1", book=False) is None
    # the ledger has not heard of it: there is no wait to count from, so a new round starts
    assert await turns.ask("b:2") is None
    turns.clock.ahead(seconds=6)
    assert await turns.ask("b:3") is None


async def test_each_channel_and_each_company_has_its_own_round():
    turns = Turns()
    assert await turns.ask("b:1") is None
    assert await turns.ask("b:2", channel="telegram") is None
    assert await turns.ask("b:3", scope="scope-2") is None
    assert await turns.ask("b:4") == timedelta(seconds=6)


async def test_the_draws_are_asked_for_the_right_range_and_held_in_it():
    asked = []

    def draw(low, high):
        asked.append((low, high))
        return high * 10

    turns = Turns(draw=draw)
    assert await turns.ask("b:1") is None
    assert asked == [(2, 5), (6.0, 9.0)]
    assert await turns.ask("b:2") == timedelta(seconds=9)


# ── a day ────────────────────────────────────────────────────────────────────────────────────────────

async def test_a_day_takes_so_many_on_every_channel_together():
    turns = Turns(replace(RULES, per_day=2))
    assert await turns.ask("b:1") is None and await turns.ask("b:2", channel="telegram") is None
    for channel in (CHANNEL, "telegram", "web"):
        with pytest.raises(DayFull):
            await turns.ask("b:3", channel=channel)
    assert await turns.ask("b:3", scope="scope-2") is None      # another company has its own day
    turns.clock.ahead(days=1)
    assert await turns.ask("b:3") is None


async def test_every_line_counts_delivered_or_not():
    clock, ledger = Clock(), Ledger()
    ledger.lines = [line("b:1", clock(), ok=True), line("b:2", clock()),
                    line("room:0123456789ab:2031-05-06", clock(), kind=SENT_RECEPTION_NOTICE),
                    line("b:0", clock() - timedelta(days=1)), line("recepcao:b", clock(), kind=SENT_RECEPTION_TEAM)]
    lines = await first_messages(ledger, SCOPE)
    assert [each.ref for each in lines] == ["room:0123456789ab:2031-05-06", "b:1", "b:2", "b:0"]
    assert left_today(lines, clock(), RULES) == 27


# ── between two rounds ───────────────────────────────────────────────────────────────────────────────

async def test_the_wait_between_two_rounds_is_from_the_last_message_of_the_channel():
    clock, ledger = Clock(), Ledger()
    early, late = clock() - timedelta(hours=3), clock() - timedelta(minutes=1)
    assert gap_end([], CHANNEL, GAP, RULES) == (None, "")
    ledger.lines = [line("b:9", late), line("b:1", early), line("b:5", clock(), channel="telegram")]
    lines = await first_messages(ledger, SCOPE)
    assert gap_end(lines, CHANNEL, GAP, RULES) == (late + part("b:9"), "b:9")
    assert gap_end(lines, "web", GAP, RULES) == (None, "")
    assert not await round_is_free(ledger, SCOPE, CHANNEL, GAP, clock(), RULES)
    assert await round_is_free(ledger, SCOPE, "web", GAP, clock(), RULES)
    assert not await round_is_free(ledger, SCOPE, "web", GAP, clock(), replace(RULES, per_day=3))
    assert await round_is_free(ledger, SCOPE, "web", GAP, clock(), replace(RULES, per_day=4))
    assert await round_is_free(ledger, SCOPE, CHANNEL, GAP, late + part("b:9"), RULES)
    assert not await round_is_free(ledger, SCOPE, CHANNEL, GAP, late + part("b:9") - timedelta(microseconds=1), RULES)


def test_the_part_of_a_wait_is_the_reference_s_own():
    assert fraction_of("b:9") == int(hashlib.sha256(b"b:9").hexdigest()[:16], 16) / 2 ** 64
    parts = [fraction_of(f"b:{n}") for n in range(400)]
    assert 0 <= min(parts) < 0.05 and 0.95 < max(parts) < 1


# ── a ledger that cannot be read ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("wrong", [
    {"sent_at": None}, {"sent_at": "today"}, {"sent_at": "2031-05-06T10:00:00"}, {"day": ""}, {"channel": ""},
    {"contact": ""}, {"ref": ""}, {"scope": "scope-2"}, {"kind": SENT_RECEPTION_NOTICE, "ref": "room:0123456789ab"},
    {"channel": "telegram", "sent_at": None},
], ids=range(10))
async def test_a_line_that_cannot_be_read_holds_everything(wrong):
    turns = Turns()
    bad = replace(line("b:1", turns.clock() - timedelta(days=40)), **wrong)

    async def of_kind(scope, kind):
        return [bad] if kind == SENT_PACKAGE and "kind" not in wrong or kind == bad.kind else []

    turns.ledger.of_kind = of_kind
    with pytest.raises(LeagueDataError):
        await turns.ask("b:2")
    with pytest.raises(LeagueDataError):
        await round_is_free(turns.ledger, SCOPE, CHANNEL, GAP, turns.clock(), RULES)


async def test_a_ledger_that_does_not_answer_holds_everything():
    turns = Turns()
    turns.ledger.fails = {"of_kind"}
    with pytest.raises(Down):
        await turns.ask("b:1")


async def test_a_notice_says_who_it_is_for_in_its_reference():
    ledger = Ledger()
    ledger.lines = [line("room:0123456789ab:2031-05-06", Clock()(), kind=SENT_RECEPTION_NOTICE, contact="")]
    assert len(await first_messages(ledger, SCOPE)) == 1


# ── who a message was for ────────────────────────────────────────────────────────────────────────────

def test_a_person_is_the_same_however_their_number_is_written():
    want = hashlib.sha256(b"077").hexdigest()[:12]
    assert person_digest(CHANNEL, "77", forms) == person_digest(CHANNEL, "077", forms) == want
    assert person_digest("telegram", "77", forms) != want


@pytest.mark.parametrize("written", [(), "77", ("77", ""), ("77", None), None], ids=range(5))
def test_an_address_with_no_form_is_nobody(written):
    with pytest.raises(LeagueDataError, match="address_unreadable"):
        person_digest(CHANNEL, "77", lambda channel, address: written)


def test_a_first_message_was_about_anything():
    at = Clock()()
    person = person_digest(CHANNEL, "77", forms)
    notice = line(f"a:group:{person}:2030-01-01", at, kind=SENT_RECEPTION_NOTICE, contact="")
    assert had_a_first_message([notice], person, forms)
    assert had_a_first_message([line("b:7", at, contact="077")], person, forms)
    assert not had_a_first_message([line(f"{person}:7", at, contact="78"), replace(notice, ref="a:b:c")], person, forms)
    assert not had_a_first_message([], person, forms)


# ── the chance ───────────────────────────────────────────────────────────────────────────────────────

def test_a_round_is_one_fewer_one_more_and_never_none():
    rng = random.Random(4)
    assert {round_size(4, rng.uniform) for _ in range(300)} == {3, 4, 5}
    assert {round_size(1, rng.uniform) for _ in range(300)} == {1, 2}
    assert round_size(4, lambda low, high: high) == 5 and round_size(4, lambda low, high: -7) == 1


def test_the_wait_between_two_messages_is_in_its_range():
    rng = random.Random(4)
    waits = [pause_of(RULES, rng.uniform) for _ in range(300)]
    assert 6 <= min(waits) < 6.2 and 8.8 < max(waits) <= 9
    assert pause_of(RULES, lambda low, high: 0) == 6 and pause_of(RULES, lambda low, high: 1e9) == 9


@pytest.mark.parametrize("wrong", [
    {"per_day": 0}, {"per_day": None}, {"per_day": True}, {"per_day": 2.5}, {"pause_s": (0, 9)},
    {"pause_s": (9, 8)}, {"pause_s": (1, float("inf"))}, {"pause_s": (float("nan"), 2)}, {"pause_s": ("6", 9)},
    {"gap_parts": (0, 1)}, {"gap_parts": (1.2, 0.8)}, {"gap_parts": (True, 2)}], ids=range(12))
def test_a_pace_that_is_none_is_refused(wrong):
    with pytest.raises(ValueError):
        replace(RULES, **wrong)


def test_the_pace_has_no_default():
    with pytest.raises(TypeError):
        PaceRules()
    assert replace(RULES, per_day=1, pause_s=(1, 1), gap_parts=(1, 1)).per_day == 1
    with pytest.raises(FrozenInstanceError):
        RULES.per_day = 99
