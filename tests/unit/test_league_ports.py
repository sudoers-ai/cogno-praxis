"""``league.ports`` and ``league.stores``: what a send that failed counts as, and the shape of what the
application has to write."""

from __future__ import annotations

import asyncio
import dataclasses
import inspect

import pytest

from cogno_praxis.league import exam, ports, stores
from cogno_praxis.league.ports import Delivery, outcome_of
from cogno_praxis.league.entry import STATE_ACTIVE
from cogno_praxis.league.records import (
    SENT_ROOM_NOTICE,
    SENT_UNCAPPED,
    ActiveMember,
    Member,
    Sent,
    StoredExam,
    Term,
    Waiting,
)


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


# ── the clock and the exams of a member ──────────────────────────────────────────────────────────────
# What an application checks of its own store. Each promise is a function over the store, tried on one that
# keeps it and on ones that break it.

ARRIVED = "2031-03-09T10:00:00+00:00"


class Members:
    """The part of :class:`~cogno_praxis.league.stores.MembersStore` that has a clock and exams, in memory."""

    def __init__(self):
        self.rows: "dict[tuple[str, int], Member]" = {}
        self.sheets: "dict[tuple[str, int], dict[str, StoredExam]]" = {}

    async def claim(self, rec):
        winner = self.rows.setdefault((rec.scope, rec.hero), rec)
        return winner is rec, winner

    async def term_of(self, scope, hero):
        member = self.rows.get((scope, hero))
        return None if member is None else Term(started_at=member.created_at)

    async def active_members(self, scope):
        return [ActiveMember(scope, hero, member.contact, member.channel, member.title,
                             await self.term_of(scope, hero))
                for (owner, hero), member in sorted(self.rows.items()) if owner == scope]

    async def save_exam(self, scope, hero, course, sheet, *, rev):
        kept = self.sheets.setdefault((scope, hero), {})
        if (scope, hero) not in self.rows or kept.get(course, StoredExam()).rev != rev:
            return None
        kept[course] = StoredExam(rev + 1, sheet)
        return (await self.exams_of_contact(scope, self.rows[scope, hero].contact))[course]

    async def exams_of_contact(self, scope, contact):
        return {course: stored for (owner, hero), sheets in self.sheets.items()
                if owner == scope and self.rows[owner, hero].contact == contact
                for course, stored in sheets.items()}


async def _a_new_member_has_a_clock(store) -> None:
    await store.claim(Member("scope-1", 31, "person-31", "telegram", state=STATE_ACTIVE, created_at=ARRIVED))
    assert await store.term_of("scope-1", 31) == Term(started_at=ARRIVED, round=1)
    assert [member.term for member in await store.active_members("scope-1")] == [Term(started_at=ARRIVED)]
    assert await store.term_of("scope-1", 17) is None and await store.term_of("scope-2", 31) is None


async def _a_damaged_exam_is_handed_back(store, damaged) -> None:
    await store.claim(Member("scope-1", 31, "person-31", created_at=ARRIVED))
    await store.save_exam("scope-1", 31, "lamps", damaged, rev=0)
    exams = await store.exams_of_contact("scope-1", "person-31")
    stored = exams.get("lamps", StoredExam())
    assert stored.sheet is not None, "it reads as no record, and the exam starts again"
    assert (stored.sheet, stored.rev) == (damaged, 1)
    with pytest.raises(exam.UnreadableSheet):
        exam.from_json(stored.sheet)


DAMAGED = ({}, [], "", 0, {"state": "lit"}, "lamp")


@pytest.mark.asyncio
async def test_a_new_member_has_a_clock_from_the_day_they_arrived():
    await _a_new_member_has_a_clock(Members())


@pytest.mark.asyncio
@pytest.mark.parametrize("damaged", DAMAGED, ids=repr)
async def test_a_damaged_exam_is_not_the_absence_of_one(damaged):
    await _a_damaged_exam_is_handed_back(Members(), damaged)


class NoClock(Members):
    async def term_of(self, scope, hero):
        return Term() if (scope, hero) in self.rows else None


class NoTerm(Members):
    async def term_of(self, scope, hero):
        return None


class NoClockInTheRun(Members):
    async def active_members(self, scope):
        return [dataclasses.replace(member, term=Term()) for member in await super().active_members(scope)]


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [NoClock, NoTerm, NoClockInTheRun], ids=lambda c: c.__name__)
async def test_a_store_whose_deadline_never_runs_is_found(broken):
    with pytest.raises(AssertionError):
        await _a_new_member_has_a_clock(broken())


class AsNoRecord(Members):
    async def exams_of_contact(self, scope, contact):
        return {course: dataclasses.replace(stored, sheet=None)
                for course, stored in (await super().exams_of_contact(scope, contact)).items()}


class LeftOut(Members):
    async def exams_of_contact(self, scope, contact):
        return {}

    async def save_exam(self, scope, hero, course, sheet, *, rev):
        self.sheets[scope, hero] = {course: StoredExam(rev + 1, sheet)}


class Repaired(Members):
    async def exams_of_contact(self, scope, contact):
        return {course: dataclasses.replace(stored, sheet={"state": "new"})
                for course, stored in (await super().exams_of_contact(scope, contact)).items()}


@pytest.mark.asyncio
@pytest.mark.parametrize("damaged", DAMAGED, ids=repr)
@pytest.mark.parametrize("broken", [AsNoRecord, LeftOut, Repaired], ids=lambda c: c.__name__)
async def test_a_store_that_forgets_a_damaged_exam_is_found(broken, damaged):
    with pytest.raises(AssertionError):
        await _a_damaged_exam_is_handed_back(broken(), damaged)


@pytest.mark.parametrize("method, words", [
    ("term_of", ("started_at", "created_at", "never runs")),
    ("active_members", ("term_of",)),
    ("exams_of_contact", ("as it is", "UnreadableSheet", "no record")),
])
def test_what_an_implementer_is_told(method, words):
    """The docstring is the whole contract: a promise that is not in it is one nobody keeps."""
    told = " ".join((inspect.getdoc(getattr(stores.MembersStore, method)) or "").split())
    assert [word for word in words if word not in told] == []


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


def _who_and_where(wait: Waiting) -> str:
    return f"{wait.contact}|{wait.room}"


async def _tell(ledger, wait, answer: Delivery, *, at: str, ref=_who_and_where) -> bool:
    """One try of a notice, as the docstrings of the ledger say it: whether it was this caller's to make."""
    line = _notice(wait, ref(wait))
    if not await ledger.reserve(line, at=at):
        return False
    if answer is Delivery.DELIVERED:
        await ledger.confirm(line.scope, line.kind, line.ref, at=at)
    elif answer is Delivery.REFUSED:
        await ledger.record(dataclasses.replace(line, ref=f"{line.ref}|refused"), at=at)
        await ledger.release(line.scope, line.kind, line.ref, at=at)
    return True


@pytest.mark.asyncio
async def test_two_people_who_wait_for_the_same_room_are_both_told():
    ledger = Ledger()
    assert isinstance(ledger, stores.SendLedger)
    first, second = (Waiting("scope-1", hero, f"person-{hero}", 2, "telegram", "room-7") for hero in (31, 17))
    for wait in (first, second):
        assert await ledger.reserve(_notice(wait, _who_and_where(wait)), at="2031-03-09T10:00:00")
        assert not await ledger.reserve(_notice(wait, _who_and_where(wait)), at="2031-03-09T10:00:01")
    # One arrives and the other was never tried: only the one that was not tried may be sent again.
    told, untold = _who_and_where(first), _who_and_where(second)
    await ledger.confirm("scope-1", SENT_ROOM_NOTICE, told, at="2031-03-09T10:00:02")
    await ledger.release("scope-1", SENT_ROOM_NOTICE, untold, at="2031-03-09T10:00:00")
    assert await ledger.was_told("scope-1", SENT_ROOM_NOTICE, told)
    assert not await ledger.was_told("scope-1", SENT_ROOM_NOTICE, untold)
    assert not await ledger.reserve(_notice(first, told), at="2031-03-09T10:05:00")
    assert await ledger.reserve(_notice(second, untold), at="2031-03-09T10:05:00")
    assert await ledger.count_day("scope-1", "2031-03-09") == 1


@pytest.mark.asyncio
async def test_the_room_as_the_reference_would_tell_one_person_only():
    ledger = Ledger()
    first, second = (Waiting("scope-1", hero, f"person-{hero}", 2, "telegram", "room-7") for hero in (31, 17))
    assert await ledger.reserve(_notice(first, first.room), at="2031-03-09T10:00:00")
    assert not await ledger.reserve(_notice(second, second.room), at="2031-03-09T10:00:00")


@pytest.mark.asyncio
async def test_a_person_is_told_about_the_next_room_too():
    first = Waiting("scope-1", 31, "person-31", 2, "telegram", "room-7")
    later = dataclasses.replace(first, title=3, room="room-9")
    for ref, told in ((_who_and_where, True), (lambda wait: wait.contact, False)):
        ledger = Ledger()
        assert await _tell(ledger, first, Delivery.DELIVERED, at="2031-03-09T10:00:00", ref=ref)
        assert not await _tell(ledger, first, Delivery.DELIVERED, at="2031-03-09T10:05:00", ref=ref)
        assert await _tell(ledger, later, Delivery.DELIVERED, at="2031-06-09T10:00:00", ref=ref) is told


@pytest.mark.asyncio
async def test_a_refused_send_is_counted_and_may_be_tried_again():
    ledger = Ledger()
    wait = Waiting("scope-1", 31, "person-31", 2, "telegram", "room-7")
    ref = _who_and_where(wait)
    for minute in range(3):
        assert await _tell(ledger, wait, Delivery.REFUSED, at=f"2031-03-09T10:0{minute}:00")
        lines = await ledger.of_kind("scope-1", SENT_ROOM_NOTICE)
        assert [(line.ref, line.contact, line.ok) for line in lines] == [
            (f"{ref}|refused", "person-31", False)] * (minute + 1)
    assert await ledger.count_day("scope-1", "2031-03-09") == 0
    assert await ledger.last_at("scope-1") == "2031-03-09T10:02:00"     # a try is a try for the spacing
    assert await _tell(ledger, wait, Delivery.DELIVERED, at="2031-03-09T10:03:00")
    assert await ledger.was_told("scope-1", SENT_ROOM_NOTICE, ref)
    assert not await _tell(ledger, wait, Delivery.DELIVERED, at="2031-03-09T10:04:00")


@pytest.mark.asyncio
async def test_a_send_nobody_knows_the_end_of_is_not_tried_again():
    ledger = Ledger()
    wait = Waiting("scope-1", 31, "person-31", 2, "telegram", "room-7")
    assert await _tell(ledger, wait, Delivery.UNSURE, at="2031-03-09T10:00:00")
    assert not await _tell(ledger, wait, Delivery.DELIVERED, at="2031-03-09T10:05:00")
    assert not await ledger.was_told("scope-1", SENT_ROOM_NOTICE, _who_and_where(wait))


@pytest.mark.parametrize("told, words", [
    (Sent, ("the person who waited AND the room", "``|refused``")),
    (stores.SendLedger, ("``|refused``", "release")),
    (stores.SendLedger.record, ("already there",)),
    (stores.SendLedger.release, ("refused",)),
], ids=["sent", "ledger", "record", "release"])
def test_what_the_ledger_tells_of_a_reference_and_of_a_refusal(told, words):
    text = " ".join((inspect.getdoc(told) or "").split())
    assert [word for word in words if word not in text] == []


@pytest.mark.parametrize("name, words", [
    ("mark_told", ("``title`` says which wait it is, and is never left out", "ONE statement", "``None``")),
    ("mark_joined", ("``title`` says which wait", ":meth:`mark_told`", "``None``")),
])
def test_what_the_waiting_list_tells_of_the_title_of_a_wait(name, words):
    text = " ".join((inspect.getdoc(getattr(stores.WaitingListStore, name)) or "").split())
    assert [word for word in words if word not in text] == []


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
