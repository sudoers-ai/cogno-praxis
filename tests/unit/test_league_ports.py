"""``league.ports`` and ``league.stores``: what a send that failed counts as, and the shape of what the
application has to write."""

from __future__ import annotations

import asyncio
import dataclasses
import inspect

import pytest

from cogno_praxis.league import ports, stores
from cogno_praxis.league.ports import Delivery, outcome_of
from cogno_praxis.league.records import SENT_ROOM_NOTICE, SENT_UNCAPPED, Sent, Waiting


# ── a send ───────────────────────────────────────────────────────────────────────────────────────────

def test_the_words_of_a_delivery():
    assert {d.name: d.value for d in Delivery} == {
        "DELIVERED": "delivered", "REFUSED": "refused", "UNSURE": "unsure"}


async def _answers(value):
    return value


async def _raises(error):
    raise error


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", list(Delivery), ids=lambda d: d.value)
async def test_a_send_that_answers_is_believed(answer):
    assert await outcome_of(_answers(answer)) is answer


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [None, True, 1, "delivered", {"ok": True}, "refused"],
                         ids=["none", "true", "one", "word", "mapping", "other_word"])
async def test_an_answer_of_another_kind_is_not_a_delivery(answer):
    assert await outcome_of(_answers(answer)) is Delivery.UNSURE


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError("x"), TimeoutError(), ConnectionError()],
                         ids=["runtime", "timeout", "connection"])
async def test_a_send_that_raises_may_have_arrived(error):
    assert await outcome_of(_raises(error)) is Delivery.UNSURE


@pytest.mark.asyncio
async def test_a_task_that_is_cancelled_is_still_cancelled():
    with pytest.raises(asyncio.CancelledError):
        await outcome_of(_raises(asyncio.CancelledError()))


# ── the shape of a store ─────────────────────────────────────────────────────────────────────────────
#: A method that is renamed or leaves here breaks the application that implements it.
METHODS = {
    "MembersStore": {
        "claim", "by_hero", "by_contact", "set_title", "set_sponsor", "confirm_sponsor", "set_github",
        "set_public", "chain", "confirmed_proteges", "open_request", "decide_request",
        "requests_of_sponsor", "save_loan", "loans", "new_sponsor_code", "sponsor_code",
        "use_sponsor_code", "sponsor_codes_of", "exams_of_contact", "save_exam", "term_of", "mark_term",
        "new_round", "active_members"},
    "RoomsStore": {"list"},
    "WaitingListStore": {"enroll", "waiting", "mark_told", "mark_joined", "occupancy"},
    "QueueStore": {"add", "ready", "claim_batch", "items_of", "release_batch"},
    "BatchesStore": {"save", "sending", "mark", "claim_attempt"},
    "SendLedger": {"count_day", "last_at", "record", "reserve", "confirm", "release", "was_told",
                   "ref_sent", "of_kind"},
    "LeagueConfigStore": {"read"},
}
#: The only questions about every company at once.
SWEEPS = {("QueueStore", "ready"), ("BatchesStore", "sending")}


def _methods(protocol) -> "dict[str, inspect.Signature]":
    return {name: inspect.signature(f) for name, f in vars(protocol).items()
            if inspect.isfunction(f) and not name.startswith("_")}


ALL = [(name, method) for name, methods in METHODS.items() for method in sorted(methods)]


def test_the_stores_and_their_methods():
    named = {name for name in stores.__all__ if name != "Rise"}
    assert named == set(METHODS)
    assert {name: set(_methods(getattr(stores, name))) for name in named} == METHODS


@pytest.mark.parametrize("name, method", ALL, ids=[f"{n}.{m}" for n, m in ALL])
def test_a_store_is_asked_by_company_and_never_reads_the_clock(name, method):
    protocol = getattr(stores, name)
    assert inspect.iscoroutinefunction(getattr(protocol, method))
    first, *others = list(_methods(protocol)[method].parameters.values())[1:] or [None]
    if (name, method) in SWEEPS:
        assert first is None or first.name == "at"
        return
    # A record says whose it is. Everything else is asked with the company first.
    assert first.name in ("scope", "rec")
    for parameter in (first, *others):
        assert parameter.name not in ("now", "today")
        if parameter.name in ("at", "only_lower"):
            assert parameter.kind is parameter.KEYWORD_ONLY and parameter.default is parameter.empty


@pytest.mark.parametrize("name", sorted(METHODS))
def test_a_store_that_misses_a_method_is_told_apart(name):
    protocol = getattr(stores, name)
    whole = type("Whole", (), dict.fromkeys(METHODS[name], lambda self: None))
    assert isinstance(whole(), protocol)
    for method in METHODS[name]:
        short = type("Short", (), dict.fromkeys(METHODS[name] - {method}, lambda self: None))
        assert not isinstance(short(), protocol)


# ── the ledger of sends ──────────────────────────────────────────────────────────────────────────────

class Ledger:
    """:class:`~cogno_praxis.league.stores.SendLedger` in memory, as its docstrings promise it."""

    def __init__(self):
        self.lines: "list[Sent]" = []

    def _of(self, scope, kind, ref):
        return [line for line in self.lines if (line.scope, line.kind, line.ref) == (scope, kind, ref)]

    async def count_day(self, scope, day):
        return sum(line.ok and line.kind not in SENT_UNCAPPED for line in self.lines
                   if (line.scope, line.day) == (scope, day))

    async def last_at(self, scope):
        return max((line.sent_at for line in self.lines
                    if line.scope == scope and line.kind not in SENT_UNCAPPED), default=None)

    async def record(self, rec, *, at):
        self.lines.append(dataclasses.replace(rec, id=len(self.lines) + 1, sent_at=at))
        return self.lines[-1]

    async def reserve(self, rec, *, at):
        if self._of(rec.scope, rec.kind, rec.ref):
            return False
        await self.record(dataclasses.replace(rec, ok=False), at=at)
        return True

    async def confirm(self, scope, kind, ref, *, at):
        gone = self._of(scope, kind, ref)
        self.lines = [dataclasses.replace(line, ok=True, sent_at=at) if line in gone else line
                      for line in self.lines]

    async def release(self, scope, kind, ref, *, at):
        gone = [line for line in self._of(scope, kind, ref) if line.sent_at == at and not line.ok]
        self.lines = [line for line in self.lines if line not in gone]

    async def was_told(self, scope, kind, ref):
        return any(line.ok for line in self._of(scope, kind, ref))

    async def ref_sent(self, scope, kind, ref):
        return await self.was_told(scope, kind, ref)

    async def of_kind(self, scope, kind):
        return [line for line in self.lines if (line.scope, line.kind) == (scope, kind)]


def _notice(wait: Waiting, ref: str) -> Sent:
    return Sent(wait.scope, wait.channel, SENT_ROOM_NOTICE, "2031-03-09", wait.contact, ref)


@pytest.mark.asyncio
async def test_two_people_who_wait_for_the_same_room_are_both_told():
    ledger = Ledger()
    assert isinstance(ledger, stores.SendLedger)
    first, second = (Waiting("scope-1", hero, f"person-{hero}", 2, "telegram", "room-7") for hero in (31, 17))
    for wait in (first, second):
        assert await ledger.reserve(_notice(wait, wait.contact), at="2031-03-09T10:00:00")
        assert not await ledger.reserve(_notice(wait, wait.contact), at="2031-03-09T10:00:01")
    # One arrives and the other was never tried: only the one that was not tried may be sent again.
    await ledger.confirm("scope-1", SENT_ROOM_NOTICE, first.contact, at="2031-03-09T10:00:02")
    await ledger.release("scope-1", SENT_ROOM_NOTICE, second.contact, at="2031-03-09T10:00:00")
    assert await ledger.was_told("scope-1", SENT_ROOM_NOTICE, first.contact)
    assert not await ledger.was_told("scope-1", SENT_ROOM_NOTICE, second.contact)
    assert not await ledger.reserve(_notice(first, first.contact), at="2031-03-09T10:05:00")
    assert await ledger.reserve(_notice(second, second.contact), at="2031-03-09T10:05:00")
    assert await ledger.count_day("scope-1", "2031-03-09") == 1


@pytest.mark.asyncio
async def test_the_room_as_the_reference_would_tell_one_person_only():
    ledger = Ledger()
    first, second = (Waiting("scope-1", hero, f"person-{hero}", 2, "telegram", "room-7") for hero in (31, 17))
    assert await ledger.reserve(_notice(first, first.room), at="2031-03-09T10:00:00")
    assert not await ledger.reserve(_notice(second, second.room), at="2031-03-09T10:00:00")


def test_a_title_that_did_not_go_up_is_not_a_member():
    assert [rise.value for rise in stores.Rise] == ["refused"]


@pytest.mark.parametrize("name, arguments", [
    ("to_contact", ["scope", "contact", "text"]),
    ("to_address", ["scope", "channel", "group", "address", "text"]),
    ("to_room", ["scope", "channel", "group", "text"]),
])
def test_the_three_ways_out(name, arguments):
    signature = _methods(ports.Sender)[name]
    assert list(signature.parameters)[1:] == arguments
    assert signature.parameters["text"].annotation == ("RoomText" if name == "to_room" else "str")
    assert inspect.iscoroutinefunction(getattr(ports.Sender, name))
    assert set(_methods(ports.Sender)) == {"to_contact", "to_address", "to_room"}


def test_the_token_book_and_its_lock():
    assert {name: list(s.parameters)[1:] for name, s in _methods(ports.EconomyPort).items()} == {
        "ledger": ["scope"], "hero_lock": ["scope", "hero"]}
