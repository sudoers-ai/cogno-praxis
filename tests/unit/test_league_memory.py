"""``league.memory``: the stores of a league in memory answer what the protocols promise."""

from __future__ import annotations

import ast
import dataclasses
import inspect
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from cogno_praxis.league import exam, memory, stores, texts
from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import STATE_ACTIVE, STATE_BLOCKED, STATE_PENDING_EMAIL
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.memory import (
    InMemoryBatchesStore,
    InMemoryLeagueConfigStore,
    InMemoryMembersStore,
    InMemoryOwnTexts,
    InMemoryPeople,
    InMemoryQueueStore,
    InMemoryRoomsStore,
    InMemorySendLedger,
    InMemoryWaitingListStore,
    plain_sheet,
)
from cogno_praxis.league.records import (
    BATCH_FAILED,
    BATCH_SENDING,
    BATCH_SENT,
    DECISION_APPROVE,
    DECISION_EXPIRE,
    DECISION_REFUSE,
    DECISION_SPONSOR_AGREES,
    FINAL_EXAM,
    REQUEST_APPROVED,
    REQUEST_EXPIRED,
    REQUEST_OPEN,
    REQUEST_REFUSED,
    REQUEST_SPONSOR_AGREED,
    ROOM_CLOSED,
    ROOM_ENTRY,
    ROOM_OF_COURSE,
    ROOM_OPEN,
    SENT_CALL,
    SENT_GALLERY,
    SENT_PACKAGE,
    SUBJECT_CERTIFICATE,
    SUBJECT_WELCOME,
    TERM_ALERT,
    TERM_RETURN,
    TERM_WARN,
    TITLE_BY_LEAGUE,
    TITLE_BY_TEAM,
    WAIT_JOINED,
    WAIT_LEFT,
    WAIT_OPEN,
    WAIT_TOLD,
    ActiveMember,
    Batch,
    Exit,
    Loan,
    Member,
    QueueItem,
    ReadyGroup,
    Room,
    Sent,
    StoredConfig,
    StoredExam,
    Term,
    TitleRequest,
    Waiting,
)
from cogno_praxis.league.registry import EXIT_RETIRED
from cogno_praxis.league.sponsor import SponsorLink
from cogno_praxis.league.sponsor_codes import MintResult, RedeemResult, mint_code, open_codes, redeem_code
from cogno_praxis.league.stores import Rise

HERE, THERE = "scope-1", "scope-2"
CHANNEL = "telegram"
HERO, OTHER, THIRD = 31, 17, 58


def at(hour: int, minute: int = 0) -> str:
    return f"2031-03-09T{hour:02d}:{minute:02d}:00+00:00"


NOON = at(12)
#: The same instant as noon, in another zone and with the «Z» of UTC.
SAME_NOON = ("2031-03-09T09:00:00-03:00", "2031-03-09T12:00:00Z", "2031-03-09T12:00:00")
NOT_A_SCOPE = (None, "", "   ", 7, True)
NOT_A_HERO = (None, True, 31.0, "31", 0, -1, 1 << 30)
NOT_AN_INSTANT = (None, "", "soon", 7, "2031-13-01T00:00:00+00:00")


def terms(**new) -> LoanTerms:
    return LoanTerms(**{"principal": 50, "owed": 65, "due_on": date(2031, 5, 1), "return_pct": 30,
                        "repay_pct": 40, **new})


class League:
    """The stores of one league over one table of people."""

    def __init__(self):
        self.people = InMemoryPeople()
        self.members = InMemoryMembersStore(self.people)
        self.waits = InMemoryWaitingListStore(self.people)

    async def know(self, hero: int, scope: str = HERE) -> str:
        await self.people.register(scope, f"person-{hero}", f"Keeper {hero}")
        return f"person-{hero}"

    async def join(self, hero: int, scope: str = HERE, **new) -> Member:
        rec = Member(scope, hero, contact=await self.know(hero, scope), **{
            "channel": CHANNEL, "state": STATE_ACTIVE, "created_at": NOON, **new})
        created, member = await self.members.claim(rec)
        assert created
        return member

    async def sponsored(self, hero: int, sponsor: int, *, confirmed: bool = True) -> None:
        await self.join(hero)
        assert await self.members.set_sponsor(HERE, hero, sponsor, at=NOON)
        if confirmed:
            assert await self.members.confirm_sponsor(HERE, hero, sponsor, at=NOON)


@pytest.fixture
def league() -> League:
    return League()


# ── the shape ────────────────────────────────────────────────────────────────────────────────────────
STORES = [
    (InMemoryMembersStore, stores.MembersStore), (InMemoryRoomsStore, stores.RoomsStore),
    (InMemoryWaitingListStore, stores.WaitingListStore), (InMemoryQueueStore, stores.QueueStore),
    (InMemoryBatchesStore, stores.BatchesStore), (InMemorySendLedger, stores.SendLedger),
    (InMemoryLeagueConfigStore, stores.LeagueConfigStore), (InMemoryOwnTexts, texts.OwnTexts)]


@pytest.mark.parametrize("store, protocol", STORES, ids=[s.__name__ for s, _ in STORES])
def test_a_store_has_the_methods_of_its_protocol_as_they_are_declared(store, protocol):
    declared = {name: f for name, f in vars(protocol).items()
                if inspect.isfunction(f) and not name.startswith("_")}
    assert declared
    for name, method in declared.items():
        mine = getattr(store, name)
        assert inspect.iscoroutinefunction(mine)
        assert inspect.signature(mine) == inspect.signature(method), name


def test_there_is_a_store_for_every_protocol():
    assert {protocol.__name__ for _, protocol in STORES} == {
        *(name for name in stores.__all__ if name != "Rise"), "OwnTexts"}
    assert {store.__name__ for store, _ in STORES} | {"InMemoryPeople"} == {
        name for name in memory.__all__ if name.startswith("InMemory")}


def test_nothing_waits_between_a_check_and_its_write():
    """A method with no wait in it runs whole, so two callers never both win."""
    tree = ast.parse(Path(memory.__file__).read_text(encoding="utf-8"))
    assert not [node for node in ast.walk(tree) if isinstance(node, (ast.Await, ast.AsyncWith, ast.AsyncFor))]


# ── the company, the hero and the instant of every question ──────────────────────────────────────────
def _questions(scope, *, hero=HERO, when=NOON):
    """Every method that names a company, asked about ``scope``."""
    league = League()
    m, w = league.members, league.waits
    batches = InMemoryBatchesStore()
    queue, ledger = InMemoryQueueStore(batches), InMemorySendLedger()
    config, own = InMemoryLeagueConfigStore(), InMemoryOwnTexts()
    request = TitleRequest(scope, hero)
    return {
        "claim": m.claim(Member(scope, hero, contact="p", channel=CHANNEL)),
        "by_hero": m.by_hero(scope, hero), "by_contact": m.by_contact(scope, "p"),
        "set_title": m.set_title(scope, hero, 1, TITLE_BY_TEAM, at=when, only_lower=False),
        "set_sponsor": m.set_sponsor(scope, hero, OTHER, at=when),
        "confirm_sponsor": m.confirm_sponsor(scope, hero, OTHER, at=when),
        "set_github": m.set_github(scope, hero, "keeper"),
        "set_public": m.set_public(scope, hero, True, at=when),
        "chain": m.chain(scope, hero, 3), "confirmed_proteges": m.confirmed_proteges(scope, hero, 3),
        "open_request": m.open_request(request, at=when),
        "decide_request": m.decide_request(scope, hero, 1, DECISION_APPROVE, at=when),
        "requests_of_sponsor": m.requests_of_sponsor(scope, hero),
        "save_loan": m.save_loan(scope, hero, Loan(scope, hero, OTHER, terms())), "loans": m.loans(scope),
        "new_sponsor_code": m.new_sponsor_code(scope, hero, code="c", at=when),
        "sponsor_code": m.sponsor_code(scope, "c"),
        "use_sponsor_code": m.use_sponsor_code(scope, "c", protege=OTHER, at=when),
        "sponsor_codes_of": m.sponsor_codes_of(scope, hero),
        "exams_of_contact": m.exams_of_contact(scope, "p"),
        "save_exam": m.save_exam(scope, hero, "kites", {}, rev=0), "term_of": m.term_of(scope, hero),
        "mark_term": m.mark_term(scope, hero, TERM_WARN, round=1, at=when),
        "new_round": m.new_round(scope, hero, round=1, at=when), "active_members": m.active_members(scope),
        "enroll": w.enroll(Waiting(scope, hero, contact="p", channel=CHANNEL)),
        "waiting": w.waiting(scope, 0, CHANNEL),
        "mark_told": w.mark_told(scope, hero, 0, CHANNEL, room="r", at=when),
        "mark_joined": w.mark_joined(scope, hero, 0, CHANNEL, at=when),
        "occupancy": w.occupancy(scope, 0, CHANNEL, "r"),
        "list": InMemoryRoomsStore().list(scope),
        "add": queue.add(QueueItem(scope, CHANNEL, "g", SUBJECT_WELCOME, key="k"), at=when),
        "claim_batch": queue.claim_batch(scope, CHANNEL, "g", SUBJECT_WELCOME, batch="b", at=when),
        "items_of": queue.items_of(scope, "b"), "release_batch": queue.release_batch(scope, "b"),
        "save": batches.save(Batch(scope, "b", CHANNEL, "g", SUBJECT_WELCOME)),
        "mark": batches.mark(scope, "b", BATCH_SENT, at=when),
        "claim_attempt": batches.claim_attempt(scope, "b", attempts=0, at=when),
        "count_day": ledger.count_day(scope, "2031-03-09"), "last_at": ledger.last_at(scope),
        "record": ledger.record(Sent(scope, CHANNEL, SENT_CALL, "2031-03-09"), at=when),
        "reserve": ledger.reserve(Sent(scope, CHANNEL, SENT_CALL, "2031-03-09", ref="r"), at=when),
        "confirm": ledger.confirm(scope, SENT_CALL, "r", at=when),
        "release": ledger.release(scope, SENT_CALL, "r", at=when),
        "was_told": ledger.was_told(scope, SENT_CALL, "r"), "ref_sent": ledger.ref_sent(scope, SENT_CALL, "r"),
        "of_kind": ledger.of_kind(scope, SENT_CALL),
        "config.read": config.read(scope), "texts.read": own.read(scope, "k", "en"),
    }


async def _answers(questions) -> "tuple[dict[str, object], dict[str, str]]":
    """What was answered, and the word of each refusal."""
    answers, said = {}, {}
    for name, question in questions.items():
        try:
            answers[name] = await question
        except LeagueDataError as error:
            said[name] = str(error)
    return answers, said


async def _refusals(questions) -> "dict[str, str]":
    return (await _answers(questions))[1]


@pytest.mark.parametrize("scope", NOT_A_SCOPE, ids=repr)
async def test_a_question_with_no_company_is_refused(scope):
    questions = _questions(scope)
    methods = {name for _, protocol in STORES for name, f in vars(protocol).items()
               if inspect.isfunction(f) and not name.startswith("_")}
    assert {name.split(".")[-1] for name in questions} == methods - {"ready", "sending"}
    assert await _refusals(questions) == dict.fromkeys(questions, "scope_required")


async def test_what_nobody_wrote_is_not_there():
    answers, said = await _answers(_questions(HERE))
    assert said == {"claim": "contact_unknown", "enroll": "contact_unknown"}
    wins = {name for _, protocol in STORES for name, f in vars(protocol).items()
            if inspect.isfunction(f) and inspect.signature(f).return_annotation == "bool"}
    sent_here = {"reserve", "was_told", "ref_sent"}             # the send of the list is booked, and confirmed
    assert {name: answers[name] for name in wins} == {name: name in sent_here for name in wins}
    for name in ("by_hero", "by_contact", "set_title", "set_github", "set_public", "new_sponsor_code", "sponsor_code",
                 "use_sponsor_code", "save_exam", "term_of", "mark_told", "mark_joined", "last_at",
                 "config.read", "texts.read"):
        assert answers[name] is None, name


async def test_an_instant_that_cannot_be_read_is_refused_by_whoever_is_given_one():
    timed = {name for _, protocol in STORES for name, f in vars(protocol).items()
             if inspect.isfunction(f) and "at" in inspect.signature(f).parameters} - {"ready"}
    for when in NOT_AN_INSTANT:
        said = await _refusals(_questions(HERE, when=when))
        assert {name for name, word in said.items() if word == "at_invalid"} == timed, repr(when)
        with pytest.raises(LeagueDataError, match="^at_invalid$") as refusal:
            await InMemoryQueueStore(InMemoryBatchesStore()).ready(when)
        assert refusal.value.__context__ is None                      # the parser's error has the value in it


async def test_a_value_of_another_kind_is_nobody_s(league):
    """Not even one that cannot be the key of a mapping."""
    await league.join(HERO)
    await league.waits.enroll(wait())
    assert await league.members.by_contact(HERE, ["person-31"]) is None
    assert await league.waits.waiting(HERE, 1, [CHANNEL]) == []
    assert await InMemoryBatchesStore().mark(HERE, ["b"], BATCH_SENT, at=NOON) is None
    with pytest.raises(LeagueDataError, match="^scope_required$"):
        await league.members.by_hero("", None)


@pytest.mark.parametrize("hero", NOT_A_HERO, ids=repr)
async def test_a_number_that_is_no_hero_is_nobody_s(league, hero):
    member = await league.join(HERO, title=1)
    await league.join(1)
    await league.sponsored(9, 1)
    await league.members.open_request(TitleRequest(HERE, 9, 0, 1, sponsor=1), at=NOON)
    await league.join(8)
    await league.members.open_request(TitleRequest(HERE, 8, 0, 1), at=NOON)
    m = league.members
    assert await m.set_sponsor(HERE, HERO, None, at=NOON)
    assert await m.by_hero(HERE, hero) is None
    assert await m.set_title(HERE, hero, 0, TITLE_BY_TEAM, at=NOON, only_lower=False) is None
    assert await m.set_sponsor(HERE, hero, OTHER, at=NOON) is False
    assert await m.confirm_sponsor(HERE, HERO, hero, at=NOON) is False
    assert await m.chain(HERE, hero, 3) == {} and await m.confirmed_proteges(HERE, hero, 3) == []
    assert await m.requests_of_sponsor(HERE, hero) == []
    assert await m.new_sponsor_code(HERE, hero, code="c", at=NOON) is None
    assert await m.save_exam(HERE, hero, "kites", {}, rev=0) is None
    assert await m.term_of(HERE, hero) is None
    assert await m.by_hero(HERE, HERO) == dataclasses.replace(member, sponsor_set=True)


async def test_one_company_never_sees_another(league):
    """The same hero, contact, group, batch and reference in two companies are two of each."""
    m, w = league.members, league.waits
    for scope, title in ((HERE, 1), (THERE, 2)):
        await league.join(HERO, scope, title=title)
        await m.set_sponsor(scope, HERO, OTHER, at=NOON)
        await w.enroll(Waiting(scope, HERO, contact="person-31", title=0, channel=CHANNEL, since=NOON))
        await m.save_exam(scope, HERO, "kites", {"in": scope}, rev=0)
        await m.save_loan(scope, HERO, Loan(scope, HERO, OTHER, terms(owed=65 + title)))
        await m.open_request(TitleRequest(scope, HERO, title, title + 1, sponsor=OTHER), at=NOON)
        await m.new_sponsor_code(scope, HERO, code="same", at=at(title))
    assert await m.confirm_sponsor(THERE, HERO, OTHER, at=NOON)
    assert await m.confirmed_proteges(HERE, OTHER, 3) == []
    assert await m.confirmed_proteges(THERE, OTHER, 3) == [HERO]
    assert (await m.by_hero(HERE, HERO)).title == 1 and (await m.by_contact(THERE, "person-31")).title == 2
    assert [loan.terms.owed for loan in await m.loans(HERE)] == [66]
    assert [rec.to_title for rec in await m.requests_of_sponsor(THERE, OTHER)] == [3]
    assert (await m.exams_of_contact(HERE, "person-31"))["kites"].sheet == {"in": HERE}
    assert await m.use_sponsor_code(HERE, "same", protege=THIRD, at=NOON) == HERO
    assert await m.sponsor_code(THERE, "same") == {"sponsor": HERO, "at": at(2)}
    assert await w.mark_told(HERE, HERO, 0, CHANNEL, room="r", at=NOON)
    assert await w.occupancy(HERE, 0, CHANNEL, "r") == 1 and await w.occupancy(THERE, 0, CHANNEL, "r") == 0
    assert [rec.scope for rec in await w.waiting(THERE, 0, CHANNEL)] == [THERE]
    assert [rec.scope for rec in await m.active_members(HERE)] == [HERE]


async def test_one_company_never_sees_the_sends_of_another():
    batches = InMemoryBatchesStore()
    queue, ledger = InMemoryQueueStore(batches), InMemorySendLedger()
    config, own = InMemoryLeagueConfigStore(), InMemoryOwnTexts()
    for scope in (HERE, THERE):
        await queue.add(item(scope=scope), at=NOON)
        await batches.save(batch(scope=scope, next_attempt_at=NOON))
        assert await ledger.reserve(sent(scope=scope), at=NOON)
        config.put(StoredConfig(scope, {"of": scope}))
        own.put(scope, "k", "en", f"text of {scope}")
    asked = (CHANNEL, "group-1", SUBJECT_WELCOME)
    assert len(await queue.claim_batch(HERE, *asked, batch="b", at=NOON)) == 1
    assert await queue.items_of(THERE, "b") == [] and await queue.release_batch(THERE, "b") == 0
    await queue.add(item(scope=THERE, group="group-2"), at=NOON)
    taken = await queue.claim_batch(THERE, CHANNEL, "group-2", SUBJECT_WELCOME, batch="b", at=NOON)
    assert [(rec.scope, rec.group) for rec in taken] == [(THERE, "group-2")] == [
        (rec.scope, rec.group) for rec in await queue.items_of(THERE, "b")]
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=NOON)
    assert await batches.claim_attempt(THERE, "b", attempts=0, at=NOON)
    await ledger.confirm(HERE, SENT_CALL, "call-1", at=NOON)
    assert await ledger.was_told(HERE, SENT_CALL, "call-1")
    assert await ledger.was_told(THERE, SENT_CALL, "call-1") is False
    await ledger.release(HERE, SENT_CALL, "call-1", at=NOON)
    await ledger.release(THERE, SENT_CALL, "call-1", at=NOON)
    assert len(await ledger.of_kind(HERE, SENT_CALL)) == 1 and await ledger.last_at(THERE) is None
    assert (await config.read(THERE)).data == {"of": THERE}
    assert await own.read(HERE, "k", "en") == "text of scope-1"


# ── the people ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_name_of_a_member_is_the_one_the_application_knows(league):
    await league.join(HERO, name="another name")
    assert (await league.members.by_hero(HERE, HERO)).name == "Keeper 31"
    await league.people.register(HERE, "person-31", "A second name")
    assert (await league.members.by_contact(HERE, "person-31")).name == "Keeper 31"
    league.people.rename(HERE, "person-31", "A new name")
    with pytest.raises(LeagueDataError, match="^name_invalid$"):
        league.people.rename(HERE, "person-31", None)
    assert (await league.members.by_contact(HERE, "person-31")).name == "A new name"
    assert (await league.members.by_hero(HERE, HERO)).name == "A new name"


@pytest.mark.parametrize("args, word", [
    ((HERE, "", "n"), "contact_invalid"), ((HERE, " ", "n"), "contact_invalid"),
    ((HERE, None, "n"), "contact_invalid"), ((HERE, "p", None), "name_invalid"),
    (("", "p", "n"), "scope_required"),
], ids=repr)
async def test_a_person_who_cannot_be_known(args, word):
    with pytest.raises(LeagueDataError, match=f"^{word}$"):
        await InMemoryPeople().register(*args)


async def test_a_person_may_be_known_with_no_name(league):
    await league.people.register(HERE, "person-31")
    _, member = await league.members.claim(dataclasses.replace(MEMBER, name="Keeper"))
    assert member.name == ""


def test_a_person_nobody_knows_has_no_name():
    with pytest.raises(LeagueDataError, match="^contact_unknown$"):
        InMemoryPeople().rename(HERE, "person-31", "A name")


# ── one person, one hero ─────────────────────────────────────────────────────────────────────────────
async def test_the_first_to_claim_a_hero_has_it(league):
    member = await league.join(HERO, title=2, title_by=TITLE_BY_TEAM, certificate_day="2031-03-08",
                               entry_group="group-1", title_at=at(9), age_band=5)
    assert member == Member(
        HERE, HERO, contact="person-31", channel=CHANNEL, name="Keeper 31", title=2, title_by=TITLE_BY_TEAM,
        age_band=5, state=STATE_ACTIVE, title_at=at(9), certificate_day="2031-03-08", created_at=NOON, entry_group="group-1")
    await league.know(OTHER)
    again = Member(HERE, HERO, contact="person-17", channel="x", entry_group="group-2")
    assert await league.members.claim(again) == (False, member)
    assert await league.members.by_contact(HERE, "person-17") is None
    assert await league.members.claim(dataclasses.replace(member, entry_group="group-2")) == (False, member)


async def test_a_person_who_has_a_hero_does_not_get_another(league):
    member = await league.join(HERO)
    assert await league.members.claim(dataclasses.replace(member, hero=OTHER)) == (False, member)
    assert await league.members.by_hero(HERE, OTHER) is None
    await league.join(OTHER)
    taken = dataclasses.replace(member, contact="person-17")
    assert await league.members.claim(taken) == (False, member)       # who has the hero, not the one who asks


async def test_a_claim_keeps_only_what_an_entry_says(league):
    contact = await league.know(HERO)
    _, member = await league.members.claim(Member(
        HERE, HERO, contact=contact, channel=CHANNEL, sponsor=OTHER, sponsor_set=True, sponsor_confirmed=True,
        github="keeper", public=True, public_name="Keeper", request=TitleRequest(HERE, HERO),
        exit=Exit(HERE, HERO, EXIT_RETIRED), loan=Loan(HERE, HERO, OTHER, terms())))
    assert member == Member(HERE, HERO, contact=contact, channel=CHANNEL, name="Keeper 31")
    assert await league.members.by_hero(HERE, HERO) == member


MEMBER = Member(HERE, HERO, contact="person-31", channel=CHANNEL, state=STATE_ACTIVE)
REQUEST = TitleRequest(HERE, HERO)
LOAN = Loan(HERE, HERO, OTHER, terms(), opened_on="2031-03-09")
ROOM = Room(HERE, "room-1")
WAIT = Waiting(HERE, HERO, contact="person-31", channel=CHANNEL)
ITEM = QueueItem(HERE, CHANNEL, "group-1", SUBJECT_WELCOME, key="31")
BATCH = Batch(HERE, "b", channel=CHANNEL, group="group-1", subject=SUBJECT_WELCOME)
SENT = Sent(HERE, CHANNEL, SENT_CALL, "2031-03-09", ref="call-1")
#: What a number is not, whatever the field.
NOT_A_NUMBER = (True, 1.0, "1", float("nan"), -1)
NOT_A_TEXT = (None, 7, "", "  ")

BAD = [
    (memory.validate_member, MEMBER, {
        "hero": NOT_A_HERO, "contact": NOT_A_TEXT, "channel": NOT_A_TEXT, "title": (*NOT_A_NUMBER, None, 7),
        "title_by": ("nobody", None, ["equipe"]), "age_band": (*NOT_A_NUMBER, None, 8), "state": ("gone", None),
        "name": (None,), "entry_group": (None,), "github": (None,), "public_name": (None,),
        "title_at": (7,), "certificate_day": (date(2031, 3, 9),), "created_at": (datetime(2031, 3, 9),),
        "sponsor_set": (None, 1), "sponsor_confirmed": (True, 0), "public": ("yes",), "sponsor": (OTHER, 0)}),
    (memory.validate_request, REQUEST, {
        "hero": NOT_A_HERO, "from_title": (*NOT_A_NUMBER, 7), "to_title": (*NOT_A_NUMBER, 0, 7),
        "origin": ("somebody",), "state": ("lost",), "sponsor": (0, True), "decided_by": (0, "31"),
        "opened_at": (7,), "sponsor_at": (7,), "decided_at": (7,)}),
    (memory.validate_exit, Exit(HERE, HERO, EXIT_RETIRED), {
        "hero": NOT_A_HERO, "state": ("active", None, ["retired"]), "left_at": (7,), "by": (None,)}),
    (memory.validate_loan, LOAN, {
        "hero": NOT_A_HERO, "sponsor": (*NOT_A_HERO, HERO), "terms": (None, {}),
        "opened_on": (date(2031, 3, 9),)}),
    (memory.validate_room, ROOM, {
        "id": NOT_A_TEXT, "kind": ("garden",), "state": ("lost",), "name": (None,), "channel": (None,),
        "group": (None,), "invite": (None,), "story": (None,), "parent": (None,), "origin_scene": (None,),
        "title": (*NOT_A_NUMBER, 7), "course": ("Kites", "kites\n", "k" * 65, "liga", None, 0),
        "minimum": (*NOT_A_NUMBER, None, 1_000_001), "capacity": (*NOT_A_NUMBER, 1_000_001),
        "story_version": (*NOT_A_NUMBER, None), "edition": (*NOT_A_NUMBER, None),
        "starts_on": (7,), "ends_on": (7,), "created_at": (7,), "updated_at": (7,)}),
    (memory.validate_waiting, WAIT, {
        "hero": NOT_A_HERO, "contact": NOT_A_TEXT, "title": (*NOT_A_NUMBER, None, 7), "channel": NOT_A_TEXT,
        "state": ("lost",), "room": ("", 7), "since": ("soon", 7), "told_at": (7,), "joined_at": (7,)}),
    (memory.validate_item, ITEM, {
        "channel": NOT_A_TEXT, "group": NOT_A_TEXT, "subject": ("weather",), "key": NOT_A_TEXT,
        "contact": (None,), "shown_name": (None,), "outcome": (None,), "message": (7,)}),
    (memory.validate_batch, BATCH, {
        "id": NOT_A_TEXT, "channel": NOT_A_TEXT, "group": NOT_A_TEXT, "subject": ("weather",),
        "state": ("lost",), "size": (*NOT_A_NUMBER, 10_000_001), "attempts": (*NOT_A_NUMBER, 10_000_001),
        "created_at": (7,), "next_attempt_at": ("soon", 7), "sent_at": (7,)}),
    (memory.validate_sent, SENT, {
        "channel": NOT_A_TEXT, "kind": ("weather",), "day": NOT_A_TEXT, "contact": (None,), "ref": (None,),
        "ok": (None, 1)}),
]
BAD_FIELDS = [(check, rec, name, value) for check, rec, fields in BAD
              for name, values in {"scope": NOT_A_SCOPE, **fields}.items() for value in values]


@pytest.mark.parametrize("check, rec, fields", BAD, ids=[check.__name__ for check, _, _ in BAD])
def test_every_field_of_a_record_has_a_rule(check, rec, fields):
    """The fields that are not in the table are the store's own, or a record with a rule of its own."""
    check(rec)
    free = {"validate_member": {"request", "exit", "loan"}, "validate_item": {"id", "batch", "received_at"},
            "validate_sent": {"id", "sent_at"}}
    assert ({field.name for field in dataclasses.fields(rec)} - {"scope", *fields}
            == free.get(check.__name__, set()))


@pytest.mark.parametrize("check, rec, name, value", BAD_FIELDS, ids=[
    f"{check.__name__}-{name}-{number}" for number, (check, _, name, _) in enumerate(BAD_FIELDS)])
def test_a_row_with_a_value_of_another_shape_is_refused(check, rec, name, value):
    with pytest.raises(LeagueDataError) as said:
        check(dataclasses.replace(rec, **{name: value}))
    word = {"scope": "scope_required"}.get(name, f"{name}_invalid")
    if check is memory.validate_member and name == "sponsor_confirmed" and value is True:
        word = "sponsor_invalid"                                 # nobody was named, so nobody agreed
    assert str(said.value) == word


@pytest.mark.parametrize("new, word", [
    ({"principal": -1}, "principal"), ({"owed": True}, "owed"), ({"owed": None}, "owed"),
    ({"return_pct": 101}, "return_pct"), ({"return_pct": -1}, "return_pct"), ({"repay_pct": 101}, "repay_pct"),
    ({"repay_pct": 1.0}, "repay_pct"), ({"due_on": None}, "due_on"), ({"due_on": "2031-05-01"}, "due_on"),
    ({"due_on": datetime(2031, 5, 1)}, "due_on"),
], ids=repr)
def test_the_terms_of_a_loan_that_would_not_repay_are_refused(new, word):
    memory.validate_loan(LOAN)
    memory.validate_loan(dataclasses.replace(LOAN, terms=terms(return_pct=100, repay_pct=0, principal=0)))
    memory.validate_loan(dataclasses.replace(LOAN, terms=terms(return_pct=0, repay_pct=100, owed=0)))
    with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
        memory.validate_loan(dataclasses.replace(LOAN, terms=terms(**new)))


@pytest.mark.parametrize("rec", [
    dataclasses.replace(MEMBER, hero=(1 << 30) - 1, title=6, age_band=7), dataclasses.replace(MEMBER, hero=1),
    dataclasses.replace(MEMBER, sponsor=OTHER, sponsor_set=True, sponsor_confirmed=True),
    dataclasses.replace(MEMBER, sponsor_set=True)], ids=["highest", "lowest", "sponsored", "no_sponsor"])
def test_a_member_at_the_end_of_each_range(rec):
    memory.validate_member(rec)


@pytest.mark.parametrize("sponsor", [0, True, "17"], ids=repr)
def test_a_sponsor_who_is_no_hero_is_refused_also_when_they_were_said(sponsor):
    with pytest.raises(LeagueDataError, match="^sponsor_invalid$"):
        memory.validate_member(dataclasses.replace(MEMBER, sponsor=sponsor, sponsor_set=True))


def test_a_room_of_a_course():
    room = dataclasses.replace(ROOM, kind=ROOM_OF_COURSE, course="kites-and-lamps_2")
    memory.validate_room(room)
    memory.validate_room(dataclasses.replace(ROOM, title=0, minimum=1_000_000, capacity=0))
    with pytest.raises(LeagueDataError, match="^title_invalid$"):
        memory.validate_room(dataclasses.replace(room, title=0))


@pytest.mark.parametrize("name, own", [
    ("request", REQUEST), ("exit", Exit(HERE, HERO, EXIT_RETIRED)), ("loan", LOAN)],
    ids=["request", "exit", "loan"])
def test_what_a_member_carries_is_their_own(name, own):
    memory.validate_member(dataclasses.replace(MEMBER, **{name: own}))
    for new in ({"hero": THIRD}, {"scope": THERE}):
        with pytest.raises(LeagueDataError, match=f"^{name}_of_another$"):
            memory.validate_member(dataclasses.replace(MEMBER, **{name: dataclasses.replace(own, **new)}))
    with pytest.raises(LeagueDataError, match="_invalid$"):
        memory.validate_member(dataclasses.replace(MEMBER, **{name: dataclasses.replace(own, hero=0)}))


async def test_each_store_checks_what_it_is_given(league):
    await league.know(HERO)
    batches = InMemoryBatchesStore()
    queue, ledger = InMemoryQueueStore(batches), InMemorySendLedger()
    bad = {
        "claim": league.members.claim(dataclasses.replace(MEMBER, title=7)),
        "open_request": league.members.open_request(dataclasses.replace(REQUEST, to_title=7), at=NOON),
        "save_loan": league.members.save_loan(HERE, HERO, dataclasses.replace(LOAN, sponsor=HERO)),
        "enroll": league.waits.enroll(dataclasses.replace(WAIT, title=7)),
        "add": queue.add(dataclasses.replace(ITEM, key=""), at=NOON),
        "save": batches.save(dataclasses.replace(BATCH, size=-1)),
        "record": ledger.record(dataclasses.replace(SENT, day=""), at=NOON),
        "reserve": ledger.reserve(dataclasses.replace(SENT, day=""), at=NOON)}
    assert set(await _refusals(bad)) == set(bad)
    for put in (lambda: league.members.put(dataclasses.replace(MEMBER, title=7)),
                lambda: InMemoryRoomsStore([dataclasses.replace(ROOM, title=7)])):
        with pytest.raises(LeagueDataError, match="^title_invalid$"):
            put()


# ── a member, whole ──────────────────────────────────────────────────────────────────────────────────
WHOLE = Member(
    HERE, HERO, contact="person-31", channel=CHANNEL, name="Keeper 31", title=1, title_by=TITLE_BY_LEAGUE,
    state=STATE_ACTIVE, created_at=NOON, sponsor=OTHER, sponsor_set=True, sponsor_confirmed=True, github="keeper",
    public=True, public_name="Keeper", request=dataclasses.replace(REQUEST, from_title=1, to_title=2),
    exit=Exit(HERE, HERO, EXIT_RETIRED, left_at=NOON, by="person-1"), loan=LOAN)


async def test_a_member_is_put_as_they_are(league):
    await league.know(HERO)
    league.members.put(WHOLE, term=Term("soon", 3), exams={"kites": StoredExam(4, ["damaged"])})
    assert await league.members.by_hero(HERE, HERO) == WHOLE
    assert await league.members.term_of(HERE, HERO) == Term("soon", 3)
    assert await league.members.exams_of_contact(HERE, "person-31") == {"kites": StoredExam(4, ["damaged"])}
    league.members.put(dataclasses.replace(WHOLE, exit=None), exams={"lamps": StoredExam(1, {})})
    assert (await league.members.by_hero(HERE, HERO)).exit is None
    assert (await league.members.term_of(HERE, HERO)).round == 3
    assert set(await league.members.exams_of_contact(HERE, "person-31")) == {"kites", "lamps"}


async def test_a_member_is_not_put_in_the_place_of_another(league):
    await league.join(HERO)
    await league.join(OTHER)
    await league.know(THIRD)
    for hero, contact, word in ((HERO, "person-58", "hero_of_another"), (HERO, "person-17", "hero_of_another"),
                                (THIRD, "person-31", "contact_of_another"), (9, "nobody", "contact_unknown")):
        with pytest.raises(LeagueDataError, match=f"^{word}$"):
            league.members.put(dataclasses.replace(MEMBER, hero=hero, contact=contact))
    assert await league.members.by_contact(HERE, "person-58") is None


@pytest.mark.parametrize("given, word", [
    ({"term": Term(NOON, 0)}, "round"), ({"term": Term(NOON, True)}, "round"), ({"term": Term(7)}, "started_at"),
    ({"exams": {"Kites": StoredExam(1, {})}}, "course"), ({"exams": {"kites": StoredExam(1)}}, "sheet"),
    ({"exams": {"kites": {"state": "new"}}}, "sheet"), ({"exams": {"kites": StoredExam(-1, {})}}, "rev"),
], ids=repr)
async def test_what_is_put_with_a_member_is_checked_before_anything_is_written(league, given, word):
    await league.know(HERO)
    with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
        league.members.put(MEMBER, **given)
    assert await league.members.by_hero(HERE, HERO) is None


# ── the title by hand, the sponsor and the listing ───────────────────────────────────────────────────
async def test_a_title_is_written_by_hand(league):
    member = await league.join(HERO, title=2)
    m = league.members
    lower = await m.set_title(HERE, HERO, 1, TITLE_BY_TEAM, at=at(13), only_lower=True)
    assert lower == dataclasses.replace(member, title=1, title_by=TITLE_BY_TEAM, title_at=at(13))
    assert (await m.set_title(HERE, HERO, 1, TITLE_BY_TEAM, at=at(14), only_lower=True)).title_at == at(14)
    assert (await m.set_title(HERE, HERO, 6, TITLE_BY_LEAGUE, at=at(15), only_lower=False)).title == 6
    assert await m.set_title(HERE, OTHER, 1, TITLE_BY_TEAM, at=NOON, only_lower=False) is None
    for title, by, word in ((7, TITLE_BY_TEAM, "title"), (True, TITLE_BY_TEAM, "title"), (1, "me", "title_by")):
        with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
            await m.set_title(HERE, HERO, title, by, at=NOON, only_lower=False)


@pytest.mark.parametrize("only_lower", [True, None, 0, "", "no"], ids=repr)
async def test_a_title_goes_up_by_hand_only_when_it_is_said_so(league, only_lower):
    member = await league.join(HERO, title=1)
    said = await league.members.set_title(HERE, HERO, 2, TITLE_BY_TEAM, at=NOON, only_lower=only_lower)
    assert said is Rise.REFUSED
    assert await league.members.by_hero(HERE, HERO) == member


@pytest.mark.parametrize("sponsor", [OTHER, None])
async def test_a_sponsor_is_said_once(league, sponsor):
    member = await league.join(HERO)
    m = league.members
    assert await m.set_sponsor(HERE, HERO, sponsor, at=NOON)
    for again in (THIRD, None, OTHER):
        assert await m.set_sponsor(HERE, HERO, again, at=NOON) is False
    assert await m.by_hero(HERE, HERO) == dataclasses.replace(member, sponsor=sponsor, sponsor_set=True)
    assert await m.set_sponsor(HERE, THIRD, OTHER, at=NOON) is False
    with pytest.raises(LeagueDataError, match="^sponsor_invalid$"):
        await m.set_sponsor(HERE, HERO, 0, at=NOON)


async def test_only_the_sponsor_who_was_named_confirms_and_once(league):
    await league.join(HERO)
    m = league.members
    assert await m.confirm_sponsor(HERE, HERO, OTHER, at=NOON) is False
    await m.set_sponsor(HERE, HERO, OTHER, at=NOON)
    assert await m.confirm_sponsor(HERE, HERO, THIRD, at=NOON) is False
    assert not (await m.by_hero(HERE, HERO)).sponsor_confirmed
    assert await m.confirm_sponsor(HERE, HERO, OTHER, at=NOON)
    assert await m.confirm_sponsor(HERE, HERO, OTHER, at=NOON) is False
    assert (await m.by_hero(HERE, HERO)).sponsor_confirmed
    assert await m.confirm_sponsor(HERE, THIRD, OTHER, at=NOON) is False


async def test_the_address_of_a_member_s_work(league):
    member = await league.join(HERO)
    m = league.members
    assert await m.set_github(HERE, HERO, "keeper") == dataclasses.replace(member, github="keeper")
    assert (await m.set_github(HERE, HERO, "kites")).github == "kites"
    assert await m.set_github(HERE, HERO, None) == member == await m.by_hero(HERE, HERO)
    assert await m.set_github(HERE, OTHER, "keeper") is None
    for bad in ("", " ", 7):
        with pytest.raises(LeagueDataError, match="^github_invalid$"):
            await m.set_github(HERE, HERO, bad)


async def test_the_public_name_stays_as_it_was_when_they_were_listed(league):
    await league.join(HERO)
    m = league.members
    listed = await m.set_public(HERE, HERO, True, public_name="Keeper of Kites", at=NOON)
    assert (listed.public, listed.public_name) == (True, "Keeper of Kites")
    league.people.rename(HERE, "person-31", "A new name")
    out = await m.set_public(HERE, HERO, False, public_name="another", at=NOON)
    assert (out.public, out.public_name, out.name) == (False, "Keeper of Kites", "A new name")
    assert (await m.set_public(HERE, HERO, True, at=NOON)).public_name == ""
    assert await m.set_public(HERE, OTHER, True, at=NOON) is None
    for public, name, word in ((1, "", "public"), (None, "", "public"), (True, None, "public_name")):
        with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
            await m.set_public(HERE, HERO, public, public_name=name, at=NOON)


async def test_the_chain_of_sponsors(league):
    await league.join(1, state=STATE_BLOCKED)
    await league.sponsored(2, 1)
    await league.sponsored(3, 2, confirmed=False)
    m = league.members
    whole = {3: SponsorLink(2, True, False), 2: SponsorLink(1, True, True), 1: SponsorLink(None, False, False)}
    assert await m.chain(HERE, 3, 2) == whole == await m.chain(HERE, 3, 99)
    assert list(await m.chain(HERE, 3, 2)) == [3, 2, 1]
    assert list(await m.chain(HERE, 3, 1)) == [3, 2]
    assert list(await m.chain(HERE, 3, 0)) == [3]
    assert await m.chain(HERE, 9, 5) == {}
    await league.sponsored(4, 77)                                     # a sponsor nobody knows
    assert list(await m.chain(HERE, 4, 5)) == [4]
    await m.set_sponsor(HERE, 1, 3, at=NOON)                          # a cycle
    assert list(await m.chain(HERE, 2, 99)) == [2, 1, 3]
    for hops in (-1, True, None, 2.0):
        for question in (m.chain, m.confirmed_proteges):
            with pytest.raises(LeagueDataError, match="^max_hops_invalid$"):
                await question(HERE, 3, hops)


async def test_the_proteges_below_a_sponsor(league):
    await league.join(5)
    for hero, sponsor in ((9, 5), (7, 5), (2, 9), (1, 7), (4, 2)):
        await league.sponsored(hero, sponsor)
    await league.sponsored(6, 5, confirmed=False)
    await league.sponsored(3, 6)
    m = league.members
    assert await m.confirmed_proteges(HERE, 5, 9) == [7, 9, 1, 2, 4]
    assert await m.confirmed_proteges(HERE, 5, 2) == [7, 9, 1, 2]
    assert await m.confirmed_proteges(HERE, 5, 1) == [7, 9]
    assert await m.confirmed_proteges(HERE, 5, 0) == [] == await m.confirmed_proteges(HERE, 4, 9)
    await m.set_sponsor(HERE, 5, 4, at=NOON)
    await m.confirm_sponsor(HERE, 5, 4, at=NOON)                      # a cycle: each one once, never the start
    assert await m.confirmed_proteges(HERE, 5, 99) == [7, 9, 1, 2, 4]
    assert await m.confirmed_proteges(HERE, 6, 9) == [3] and await m.confirmed_proteges(HERE, 1, 9) == []
    await league.sponsored(8, 1)
    assert await m.confirmed_proteges(HERE, 1, 9) == [8]


# ── a request for a title ────────────────────────────────────────────────────────────────────────────
async def _requested(league, **new) -> TitleRequest:
    await league.join(HERO, title=1)
    opened, request = await league.members.open_request(
        TitleRequest(HERE, HERO, 1, 2, sponsor=OTHER, **new), at=at(13))
    assert opened
    return request


async def test_a_request_is_opened_once(league):
    request = await _requested(league, state=REQUEST_APPROVED, opened_at=at(1), sponsor_at=at(2),
                               decided_at=at(3), decided_by=THIRD)
    assert request == TitleRequest(HERE, HERO, 1, 2, sponsor=OTHER, state=REQUEST_OPEN, opened_at=at(13))
    m = league.members
    assert (await m.by_hero(HERE, HERO)).request == request
    assert await m.open_request(TitleRequest(HERE, HERO, 1, 3), at=at(14)) == (False, request)
    await m.decide_request(HERE, HERO, 2, DECISION_SPONSOR_AGREES, at=at(14))
    opened, live = await m.open_request(TitleRequest(HERE, HERO, 1, 3), at=at(15))
    assert (opened, live.state) == (False, REQUEST_SPONSOR_AGREED)
    await m.decide_request(HERE, HERO, 2, DECISION_REFUSE, at=at(15))
    assert await m.open_request(TitleRequest(HERE, HERO, 2, 3), at=at(16)) == (False, None)
    opened, new = await m.open_request(TitleRequest(HERE, HERO, 1, 3), at=at(16))
    assert (opened, new.to_title, new.decided_at) == (True, 3, None)
    assert await m.open_request(TitleRequest(HERE, OTHER, 0, 1), at=at(16)) == (False, None)


@pytest.mark.parametrize("path, state", [
    ((DECISION_APPROVE,), REQUEST_APPROVED), ((DECISION_SPONSOR_AGREES, DECISION_APPROVE), REQUEST_APPROVED),
    ((DECISION_REFUSE,), REQUEST_REFUSED), ((DECISION_SPONSOR_AGREES, DECISION_REFUSE), REQUEST_REFUSED),
    ((DECISION_EXPIRE,), REQUEST_EXPIRED), ((DECISION_SPONSOR_AGREES,), REQUEST_SPONSOR_AGREED)], ids=repr)
async def test_a_request_is_decided_once(league, path, state):
    request = await _requested(league)
    before = await league.members.by_hero(HERE, HERO)
    m = league.members
    for number, decision in enumerate(path):
        moved, new = await m.decide_request(HERE, HERO, 2, decision, by=THIRD, at=at(14 + number))
        assert moved and new.state != request.state
    last = at(13 + len(path))
    agreed = at(14) if path[0] == DECISION_SPONSOR_AGREES else None
    decided = path[-1] != DECISION_SPONSOR_AGREES
    assert new == dataclasses.replace(
        request, state=state, sponsor_at=agreed, decided_at=last if decided else None,
        decided_by=THIRD if decided else None)
    title = {"title": 2, "title_by": TITLE_BY_LEAGUE, "title_at": last} if state == REQUEST_APPROVED else {}
    assert await m.by_hero(HERE, HERO) == dataclasses.replace(before, request=new, **title)
    assert await m.decide_request(HERE, HERO, 2, path[-1], by=OTHER, at=at(20)) == (False, new)
    assert (await m.by_hero(HERE, HERO)).request == new


@pytest.mark.parametrize("first, then", [
    (DECISION_SPONSOR_AGREES, DECISION_EXPIRE), (DECISION_REFUSE, DECISION_APPROVE),
    (DECISION_EXPIRE, DECISION_APPROVE), (DECISION_EXPIRE, DECISION_SPONSOR_AGREES),
    (DECISION_REFUSE, DECISION_EXPIRE)], ids=repr)
async def test_a_decision_that_does_not_follow_is_not_taken(league, first, then):
    await _requested(league)
    _, request = await league.members.decide_request(HERE, HERO, 2, first, at=at(14))
    assert await league.members.decide_request(HERE, HERO, 2, then, at=at(15)) == (False, None)
    member = await league.members.by_hero(HERE, HERO)
    assert (member.request, member.title) == (request, 1)


async def test_a_request_is_not_granted_from_another_title(league):
    await _requested(league)
    m = league.members
    await m.set_title(HERE, HERO, 0, TITLE_BY_TEAM, at=at(14), only_lower=True)
    assert await m.decide_request(HERE, HERO, 2, DECISION_APPROVE, at=at(15)) == (False, None)
    assert (await m.by_hero(HERE, HERO)).title == 0


async def test_a_decision_names_the_title_that_was_asked_for(league):
    await _requested(league)
    await league.join(THIRD)
    m = league.members
    for hero, title in ((HERO, 3), (HERO, 1), (HERO, 2.0), (HERO, "2"), (HERO, None), (THIRD, 2), (OTHER, 2)):
        assert await m.decide_request(HERE, hero, title, DECISION_APPROVE, at=at(14)) == (False, None)
    for new, word in (({"decision": "maybe"}, "decision"), ({"by": 0}, "by"), ({"by": True}, "by"),
                      ({"title_by": "me"}, "title_by")):
        with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
            await m.decide_request(HERE, HERO, 2, **{"decision": DECISION_APPROVE, "at": at(14), **new})
    assert (await m.by_hero(HERE, HERO)).title == 1
    _, new = await m.decide_request(HERE, HERO, 2, DECISION_APPROVE, title_by=TITLE_BY_TEAM, at=at(14))
    assert new.decided_by is None and (await m.by_hero(HERE, HERO)).title_by == TITLE_BY_TEAM


async def test_a_title_of_one_is_not_the_word_true(league):
    await league.join(HERO)
    await league.members.open_request(TitleRequest(HERE, HERO, 0, 1), at=NOON)
    assert await league.members.decide_request(HERE, HERO, True, DECISION_APPROVE, at=NOON) == (False, None)


async def test_the_requests_a_sponsor_has_to_answer(league):
    m = league.members
    for hero, sponsor in ((HERO, OTHER), (9, OTHER), (THIRD, 5), (4, None)):
        await league.join(hero)
        await m.open_request(TitleRequest(HERE, hero, 0, 1, sponsor=sponsor), at=NOON)
    await league.join(2)
    await m.decide_request(HERE, HERO, 1, DECISION_REFUSE, at=NOON)
    assert [r.hero for r in await m.requests_of_sponsor(HERE, OTHER)] == [9, HERO]
    assert [r.hero for r in await m.requests_of_sponsor(HERE, OTHER, states=(REQUEST_OPEN,))] == [9]
    assert await m.requests_of_sponsor(HERE, OTHER, states=()) == []
    await m.open_request(TitleRequest(HERE, 2, 0, 1, sponsor=1), at=NOON)
    assert [r.hero for r in await m.requests_of_sponsor(HERE, 1)] == [2]
    with pytest.raises(LeagueDataError, match="^states_invalid$"):
        await m.requests_of_sponsor(HERE, OTHER, states=REQUEST_SPONSOR_AGREED)


# ── a loan and the codes of a sponsor ────────────────────────────────────────────────────────────────
async def test_a_loan_is_kept_once(league):
    m = league.members
    assert await m.save_loan(HERE, HERO, LOAN) is False
    await league.join(HERO)
    await league.join(OTHER)
    assert await m.save_loan(HERE, HERO, LOAN)
    assert await m.save_loan(HERE, HERO, dataclasses.replace(LOAN, terms=terms(owed=1))) is False
    assert await m.save_loan(HERE, OTHER, dataclasses.replace(LOAN, hero=OTHER, sponsor=HERO))
    assert (await m.by_hero(HERE, HERO)).loan == LOAN
    assert [loan.hero for loan in await m.loans(HERE)] == [OTHER, HERO]


@pytest.mark.parametrize("new", [{"hero": THIRD}, {"scope": THERE}], ids=["hero", "company"])
async def test_a_loan_of_another_is_refused(league, new):
    await league.join(HERO)
    with pytest.raises(LeagueDataError, match="^loan_of_another$"):
        await league.members.save_loan(HERE, HERO, dataclasses.replace(LOAN, **new))
    assert await league.members.loans(HERE) == []


@pytest.mark.parametrize("protege", NOT_A_HERO, ids=repr)
async def test_a_loan_is_of_a_member(league, protege):
    await league.join(HERO)
    with pytest.raises(LeagueDataError, match="^protege_invalid$"):
        await league.members.save_loan(HERE, protege, LOAN)


async def test_a_code_of_a_sponsor_is_spent_once(league):
    await league.join(HERO)
    m = league.members
    assert await m.new_sponsor_code(HERE, HERO, code="code-a", at=NOON) == {"at": NOON}
    assert await m.new_sponsor_code(HERE, HERO, code="code-b", at=NOON) == {"at": NOON}
    assert await m.new_sponsor_code(HERE, HERO, code="code-a", at=at(13)) == {"at": NOON}
    assert await m.sponsor_code(HERE, "code-a") == {"sponsor": HERO, "at": NOON}
    assert await m.use_sponsor_code(HERE, "code-a", protege=OTHER, at=at(14)) == HERO
    assert await m.use_sponsor_code(HERE, "code-a", protege=THIRD, at=at(15)) is None
    spent = {"at": NOON, "used_by": OTHER, "used_at": at(14)}
    assert await m.sponsor_code(HERE, "code-a") == {"sponsor": HERO, **spent}
    assert await m.new_sponsor_code(HERE, HERO, code="code-a", at=at(16)) == spent
    assert await m.sponsor_codes_of(HERE, HERO) == {"code-a": spent, "code-b": {"at": NOON}}


async def test_a_code_nobody_has(league):
    await league.join(HERO)
    m = league.members
    assert await m.sponsor_code(HERE, "code-a") is None
    assert await m.use_sponsor_code(HERE, "code-a", protege=OTHER, at=NOON) is None
    assert await m.new_sponsor_code(HERE, OTHER, code="code-a", at=NOON) is None
    assert await m.sponsor_codes_of(HERE, OTHER) == {} == await m.sponsor_codes_of(HERE, HERO)
    for bad in ("", " ", None, 7):
        for question in (m.sponsor_code(HERE, bad), m.new_sponsor_code(HERE, HERO, code=bad, at=NOON),
                         m.use_sponsor_code(HERE, bad, protege=OTHER, at=NOON)):
            with pytest.raises(LeagueDataError, match="^code_invalid$"):
                await question


@pytest.mark.parametrize("protege", NOT_A_HERO, ids=repr)
async def test_a_code_is_not_spent_by_nobody(league, protege):
    await league.join(HERO)
    await league.members.new_sponsor_code(HERE, HERO, code="code-a", at=NOON)
    with pytest.raises(LeagueDataError, match="^protege_invalid$"):
        await league.members.use_sponsor_code(HERE, "code-a", protege=protege, at=NOON)
    assert await league.members.sponsor_codes_of(HERE, HERO) == {"code-a": {"at": NOON}}


async def test_a_code_belongs_to_one_sponsor(league):
    await league.join(HERO)
    await league.join(OTHER)
    m = league.members
    await m.new_sponsor_code(HERE, HERO, code="code-a", at=NOON)
    with pytest.raises(LeagueDataError, match="^code_of_another$"):
        await m.new_sponsor_code(HERE, OTHER, code="code-a", at=NOON)
    assert await m.sponsor_codes_of(HERE, OTHER) == {}


# ── exams ────────────────────────────────────────────────────────────────────────────────────────────
async def test_an_exam_is_written_over_the_revision_it_was_read_at(league):
    await league.join(HERO)
    m = league.members
    assert await m.save_exam(HERE, HERO, "kites", {"state": "new"}, rev=1) is None
    assert await m.exams_of_contact(HERE, "person-31") == {}
    assert await m.save_exam(HERE, HERO, "kites", {"state": "new"}, rev=0) == StoredExam(1, {"state": "new"})
    assert await m.save_exam(HERE, HERO, "kites", {"state": "late"}, rev=0) is None
    assert await m.save_exam(HERE, HERO, "kites", {"state": "open"}, rev=1) == StoredExam(2, {"state": "open"})
    assert await m.save_exam(HERE, HERO, FINAL_EXAM, {}, rev=0) == StoredExam(1, {})
    assert await m.exams_of_contact(HERE, "person-31") == {
        "kites": StoredExam(2, {"state": "open"}), FINAL_EXAM: StoredExam(1, {})}
    assert await m.save_exam(HERE, OTHER, "kites", {}, rev=0) is None
    assert await m.save_exam(HERE, HERO, "kites", {}, rev=(1 << 30) - 2) is None       # the last there may be
    await league.know(OTHER)
    assert await m.exams_of_contact(HERE, "person-17") == {} == await m.exams_of_contact(HERE, "nobody")


async def test_an_exam_is_answered_as_the_next_read_gives_it(league):
    await league.join(HERO)
    given = {"seen": ("a", "b"), 3: "three", "note": "a\x00b", "deep": {"note": "\x00"}, "half": 0.5}
    kept = {"seen": ["a", "b"], "3": "three", "note": "ab", "deep": {"note": ""}, "half": 0.5}
    saved = await league.members.save_exam(HERE, HERO, "kites", given, rev=0)
    assert saved == StoredExam(1, kept) == (await league.members.exams_of_contact(HERE, "person-31"))["kites"]
    assert plain_sheet(given) == kept and given["note"] == "a\x00b"


def _deep() -> dict:
    sheet: dict = {}
    for _ in range(100_000):
        sheet = {"in": sheet}
    return sheet


def _round_about() -> dict:
    sheet: dict = {}
    sheet["in"] = sheet
    return sheet


@pytest.mark.parametrize("sheet", [
    None, [], "new", {"rev": 1}, {"score": float("nan")}, {"score": float("inf")}, {"when": date(2031, 3, 9)},
    {"seen": {"a"}}, {("a",): 1}, _round_about(), _deep()],
    ids=["none", "list", "text", "rev", "nan", "inf", "date", "set", "key", "cycle", "deep"])
async def test_what_is_not_plain_json_is_not_an_exam(league, sheet):
    await league.join(HERO)
    with pytest.raises(LeagueDataError, match="^sheet_invalid$") as said:
        await league.members.save_exam(HERE, HERO, "kites", sheet, rev=0)
    assert said.value.__context__ is None           # the error of the parser has a piece of the document in it
    assert await league.members.exams_of_contact(HERE, "person-31") == {}


@pytest.mark.parametrize("new, word", [
    *(({"course": bad}, "course") for bad in ("", "Kites", "kites\n", "k" * 65, None, 7)),
    *(({"rev": bad}, "rev") for bad in (-1, True, None, 1.0, (1 << 30) - 1))], ids=repr)
async def test_an_exam_has_a_course_and_the_revision_it_was_read_at(league, new, word):
    await league.join(HERO)
    with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
        await league.members.save_exam(HERE, HERO, **{"course": "kites", "sheet": {}, "rev": 0, **new})


# ── the deadline ─────────────────────────────────────────────────────────────────────────────────────
async def test_the_clock_of_a_member_starts_the_day_they_arrived(league):
    await league.join(HERO)
    m = league.members
    assert await m.term_of(HERE, HERO) == Term(started_at=NOON)
    assert await m.mark_term(HERE, HERO, TERM_WARN, round=1, at=at(13))
    assert await m.term_of(HERE, HERO) == Term(started_at=NOON, warned_at=at(13))
    assert [rec.term for rec in await m.active_members(HERE)] == [Term(started_at=NOON, warned_at=at(13))]
    assert await m.term_of(HERE, OTHER) is None
    league.members.put(dataclasses.replace(MEMBER, created_at=NOON), term=Term(None, 2))
    assert await m.term_of(HERE, HERO) == Term(NOON, 2)


async def test_each_step_of_a_round_is_recorded_once(league):
    await league.join(HERO)
    m = league.members
    marks = {TERM_WARN: "warned_at", TERM_ALERT: "alerted_at", TERM_RETURN: "out_at"}
    term = Term(NOON)
    for hour, (mark, name) in enumerate(marks.items(), 13):
        assert await m.new_round(HERE, HERO, round=1, at=at(hour)) is False
        assert await m.mark_term(HERE, HERO, mark, round=2, at=at(hour)) is False
        assert await m.mark_term(HERE, HERO, mark, round=1, at=at(hour))
        assert await m.mark_term(HERE, HERO, mark, round=1, at=at(20)) is False
        term = dataclasses.replace(term, **{name: at(hour)})
        assert await m.term_of(HERE, HERO) == term
    assert await m.new_round(HERE, HERO, round=2, at=at(16)) is False
    assert await m.new_round(HERE, HERO, round=1, at=at(16))
    assert await m.new_round(HERE, HERO, round=1, at=at(17)) is False
    assert await m.term_of(HERE, HERO) == Term(at(16), 2)
    assert await m.mark_term(HERE, HERO, TERM_WARN, round=1, at=at(17)) is False
    assert await m.mark_term(HERE, HERO, TERM_WARN, round=2, at=at(17))
    assert await m.mark_term(HERE, OTHER, TERM_WARN, round=1, at=at(17)) is False
    assert await m.new_round(HERE, OTHER, round=1, at=at(17)) is False


@pytest.mark.parametrize("round_", [0, True, None, 1.0, 1 << 30], ids=repr)
async def test_a_round_is_a_whole_number(league, round_):
    await league.join(HERO)
    for question in (league.members.mark_term(HERE, HERO, TERM_WARN, round=round_, at=NOON),
                     league.members.new_round(HERE, HERO, round=round_, at=NOON)):
        with pytest.raises(LeagueDataError, match="^round_invalid$"):
            await question
    with pytest.raises(LeagueDataError, match="^mark_invalid$"):
        await league.members.mark_term(HERE, HERO, "warned", round=1, at=NOON)


async def test_the_run_over_the_deadlines_reads_who_is_active(league):
    m = league.members
    await league.join(HERO, title=2)
    await league.join(OTHER)
    await league.join(5, state=STATE_PENDING_EMAIL)
    await league.join(6, state=STATE_BLOCKED)
    await league.know(7)
    m.put(Member(HERE, 7, contact="person-7", channel=CHANNEL, state=STATE_ACTIVE,
                 exit=Exit(HERE, 7, EXIT_RETIRED)))
    await m.save_exam(HERE, HERO, "kites", {"passed_at": at(15)}, rev=0)
    await m.save_exam(HERE, HERO, "lamps", {"passed_at": None}, rev=0)
    await m.mark_term(HERE, OTHER, TERM_RETURN, round=1, at=at(16))
    assert await m.active_members(HERE) == [
        ActiveMember(HERE, OTHER, contact="person-17", channel=CHANNEL, term=Term(NOON, out_at=at(16))),
        ActiveMember(HERE, HERO, contact="person-31", channel=CHANNEL, title=2, term=Term(NOON),
                     exams_passed={"kites": at(15)})]


async def test_an_exam_that_cannot_be_read_is_not_a_passed_one_and_is_handed_back(league):
    await league.know(HERO)
    damaged = {"kites": StoredExam(0, ["lamp"]), "lamps": StoredExam(2, "lamp"), "bells": StoredExam(1, 0)}
    league.members.put(MEMBER, exams=damaged)
    assert [rec.exams_passed for rec in await league.members.active_members(HERE)] == [{}]
    assert await league.members.exams_of_contact(HERE, "person-31") == damaged


# ── the waits ────────────────────────────────────────────────────────────────────────────────────────
def wait(hero: int = HERO, **new) -> Waiting:
    return Waiting(HERE, hero, **{
        "contact": f"person-{hero}", "title": 1, "channel": CHANNEL, "since": NOON, **new})


async def test_a_person_waits_once_on_each_channel(league):
    await league.know(HERO)
    first = await league.waits.enroll(wait())
    assert first == wait()
    assert await league.waits.enroll(wait(since=at(15))) == first           # they keep their place
    other = await league.waits.enroll(wait(channel="whatsapp", since=at(9)))
    assert await league.waits.waiting(HERE, 1, CHANNEL) == [first]
    assert await league.waits.waiting(HERE, 1, "whatsapp") == [other]
    # Another title is another list, and a person is on one.
    moved = await league.waits.enroll(wait(title=3, since=at(16)))
    assert moved == wait(title=3, since=at(16))
    assert await league.waits.waiting(HERE, 1, CHANNEL) == []
    assert await league.waits.waiting(HERE, 3, CHANNEL) == [moved]
    assert await league.waits.waiting(HERE, 1, "whatsapp") == [other]


@pytest.mark.parametrize("ended", ["told", "joined", "left"])
async def test_who_waited_and_was_told_gets_on_the_list_again(league, ended):
    w = league.waits
    for hero in (HERO, OTHER):
        await league.know(hero)
    if ended == "left":
        await w.enroll(wait(state=WAIT_LEFT))
    else:
        await w.enroll(wait())
        await w.mark_told(HERE, HERO, 1, CHANNEL, room="room-1", at=at(13))
        if ended == "joined":
            await w.mark_joined(HERE, HERO, 1, CHANNEL, at=at(14))
    assert await w.waiting(HERE, 1, CHANNEL) == []
    await w.enroll(wait(OTHER, since=at(15)))
    again = await w.enroll(wait(since=at(16)))
    assert again == wait(since=at(16))                       # nothing of the wait that ended is left in it
    assert [rec.hero for rec in await w.waiting(HERE, 1, CHANNEL)] == [OTHER, HERO]
    assert await w.occupancy(HERE, 1, CHANNEL, "room-1") == 0
    assert await w.enroll(wait(since=at(17))) == again


async def test_a_wait_that_is_replaced_is_still_of_one_hero(league):
    await league.know(HERO)
    await league.know(OTHER)
    await league.waits.enroll(wait())
    await league.waits.enroll(wait(OTHER, since=at(13)))
    with pytest.raises(LeagueDataError, match="^hero_of_another$"):
        await league.waits.enroll(wait(OTHER, contact="person-31", title=2))
    assert [rec.hero for rec in await league.waits.waiting(HERE, 1, CHANNEL)] == [HERO, OTHER]


async def test_the_first_to_arrive_is_the_first_who_waits(league):
    arrivals = {4: "2031-03-09T11:00:00-03:00", 9: at(13), 2: at(13), 8: None, 5: "2031-03-09T12:30:00Z",
                3: None}
    for hero, since in arrivals.items():
        await league.know(hero)
        await league.waits.enroll(wait(hero, since=since))
    assert [rec.hero for rec in await league.waits.waiting(HERE, 1, CHANNEL)] == [5, 2, 9, 4, 3, 8]


async def test_a_place_in_a_room_is_told_and_then_taken(league):
    w = league.waits
    for hero in (HERO, OTHER, THIRD):
        await league.know(hero)
        await w.enroll(wait(hero))
    assert await w.occupancy(HERE, 1, CHANNEL, "room-1") == 0
    told = await w.mark_told(HERE, HERO, 1, CHANNEL, room="room-1", at=at(13))
    assert told == wait(room="room-1", state=WAIT_TOLD, told_at=at(13))
    joined = await w.mark_joined(HERE, HERO, 1, CHANNEL, at=at(14))
    assert joined == dataclasses.replace(told, state=WAIT_JOINED, joined_at=at(14))
    await w.mark_told(HERE, OTHER, 1, CHANNEL, room="room-1", at=at(13))
    await w.mark_told(HERE, THIRD, 1, CHANNEL, room="room-2", at=at(13))
    assert await w.occupancy(HERE, 1, CHANNEL, "room-1") == 2
    assert await w.occupancy(HERE, 1, CHANNEL, "room-2") == 1
    assert await w.occupancy(HERE, 2, CHANNEL, "room-1") == 0 == await w.occupancy(HERE, 1, "x", "room-1")
    assert await w.waiting(HERE, 1, CHANNEL) == []


async def test_a_wait_that_is_not_there_is_not_moved(league):
    await league.know(HERO)
    await league.waits.enroll(wait())
    for hero, title, channel in ((OTHER, 1, CHANNEL), (HERO, 2, CHANNEL), (HERO, 1, "x"), (HERO, True, CHANNEL),
                                 (31.0, 1, CHANNEL), (None, 1, CHANNEL), (HERO, 1, None)):
        assert await league.waits.mark_told(HERE, hero, title, channel, room="r", at=NOON) is None
        assert await league.waits.mark_joined(HERE, hero, title, channel, at=NOON) is None
    assert await league.waits.waiting(HERE, 1, CHANNEL) == [wait()]
    for room in ("", None):
        with pytest.raises(LeagueDataError, match="^room_invalid$"):
            await league.waits.mark_told(HERE, HERO, 1, CHANNEL, room=room, at=NOON)


async def test_a_wait_that_ended_takes_no_place(league):
    for hero, state in ((HERO, WAIT_LEFT), (OTHER, WAIT_OPEN)):
        await league.know(hero)
        await league.waits.enroll(wait(hero, state=state, room="room-1"))
    assert await league.waits.occupancy(HERE, 1, CHANNEL, "room-1") == 0
    assert [rec.hero for rec in await league.waits.waiting(HERE, 1, CHANNEL)] == [OTHER]


async def test_a_wait_is_of_one_person_and_one_hero(league):
    await league.join(HERO)
    await league.know(OTHER)
    await league.know(THIRD)
    w = league.waits
    await w.enroll(wait(OTHER))
    for contact, hero in (("person-58", HERO), ("person-31", 9), ("person-58", OTHER)):
        with pytest.raises(LeagueDataError, match="^hero_of_another$"):
            await w.enroll(wait(hero, contact=contact))
    assert [rec.hero for rec in await w.waiting(HERE, 1, CHANNEL)] == [OTHER]
    assert await w.enroll(wait()) == wait() and await w.enroll(wait(THIRD)) == wait(THIRD)


async def test_the_wait_of_a_newcomer_stays_when_they_become_a_member(league):
    await league.know(1)
    kept = await league.waits.enroll(wait(1))
    await league.join(1)
    assert await league.waits.waiting(HERE, 1, CHANNEL) == [kept]
    assert (await league.waits.mark_told(HERE, 1, 1, CHANNEL, room="room-1", at=NOON)).hero == 1


# ── the rooms ────────────────────────────────────────────────────────────────────────────────────────
async def test_the_rooms_that_match_everything_asked():
    rooms = InMemoryRoomsStore([
        Room(HERE, "room-3", title=1, channel=CHANNEL, state=ROOM_OPEN), Room(THERE, "room-1", title=1),
        Room(HERE, "room-1", title=1, channel="whatsapp", state=ROOM_OPEN),
        Room(HERE, "room-2", kind=ROOM_OF_COURSE, course="kites", channel=CHANNEL),
        Room(HERE, "room-4", kind=ROOM_ENTRY, state=ROOM_CLOSED)])

    async def ids(**asked):
        return [room.id for room in await rooms.list(HERE, **asked)]

    assert await ids() == ["room-1", "room-2", "room-3", "room-4"]
    assert await ids(title=1) == ["room-1", "room-3"]
    assert await ids(title=1, channel=CHANNEL) == ["room-3"]
    assert await ids(state=ROOM_CLOSED) == ["room-4"] and await ids(course="kites") == ["room-2"]
    assert await ids(title=0) == [] == await ids(title=99) == await ids(channel="x")
    for title in (True, "1", 1.0):
        with pytest.raises(LeagueDataError, match="^title_invalid$"):
            await ids(title=title)
    rooms.put(Room(HERE, "room-1", title=2))
    assert await ids(title=1) == ["room-3"] and await ids(title=2) == ["room-1"]


# ── the queue and its batches ────────────────────────────────────────────────────────────────────────
def item(key: str = "31", **new) -> QueueItem:
    return QueueItem(**{"scope": HERE, "channel": CHANNEL, "group": "group-1", "subject": SUBJECT_WELCOME,
                        "key": key, **new})


def batch(**new) -> Batch:
    return Batch(**{"scope": HERE, "id": "b", "channel": CHANNEL, "group": "group-1", "subject": SUBJECT_WELCOME,
                    **new})


@pytest.fixture
def batches() -> InMemoryBatchesStore:
    return InMemoryBatchesStore()


@pytest.fixture
def queue(batches) -> InMemoryQueueStore:
    return InMemoryQueueStore(batches)


async def _take(queue, name="b", when=at(23), **new):
    asked = {"scope": HERE, "channel": CHANNEL, "group": "group-1", "subject": SUBJECT_WELCOME, **new}
    return [rec.key for rec in await queue.claim_batch(**asked, batch=name, at=when)]


async def test_an_arrival_waits_once(queue):
    first = await queue.add(item(shown_name="Keeper", id=99, batch="b", received_at=at(1)), at=NOON)
    assert first == item(shown_name="Keeper", id=1, received_at=NOON)
    assert await queue.add(item(shown_name="another"), at=at(13)) == first
    for other in ({"key": "17"}, {"group": "group-2"}, {"channel": "x"}, {"subject": SUBJECT_CERTIFICATE},
                  {"scope": THERE}):
        assert (await queue.add(item(**other), at=NOON)).id > first.id
    assert await _take(queue) == ["31", "17"]
    assert (await queue.add(item(), at=at(14))).received_at == at(14)          # that one was already answered


async def test_the_groups_that_are_ready(queue):
    await queue.add(item("a", group="group-2"), at=at(14))
    await queue.add(item("b", group="group-2"), at="2031-03-09T10:30:00-03:00")
    await queue.add(item("c", scope=THERE), at=at(11))
    await queue.add(item("d"), at=at(16))
    late = ReadyGroup(HERE, CHANNEL, "group-2", SUBJECT_WELCOME, "2031-03-09T10:30:00-03:00", at(14), 2)
    there = ReadyGroup(THERE, CHANNEL, "group-1", SUBJECT_WELCOME, at(11), at(11), 1)
    assert await queue.ready(at(15)) == [late, there]
    assert [(g.scope, g.group, g.n) for g in await queue.ready(at(16))] == [
        (HERE, "group-1", 1), (HERE, "group-2", 2), (THERE, "group-1", 1)]
    assert await queue.ready(at(10)) == []
    assert await _take(queue, group="group-2") == ["a", "b"]
    assert await queue.ready(at(15)) == [there]


@pytest.mark.parametrize("when", SAME_NOON)
async def test_an_item_is_due_at_its_own_instant_whatever_the_zone(queue, when):
    await queue.add(item("a"), at=NOON)
    await queue.add(item("b"), at=at(12, 1))
    assert [group.n for group in await queue.ready(when)] == [1]
    assert await _take(queue, when=when) == ["a"]


async def test_a_batch_takes_the_group_and_only_one_caller_does(queue):
    for key in ("c", "a", "b"):
        await queue.add(item(key), at=NOON)
    await queue.add(item("other", group="group-2"), at=NOON)
    await queue.add(item("late"), at=at(15))
    assert await _take(queue, when=at(14)) == ["c", "a", "b"]
    assert await _take(queue, "b-2", when=at(14)) == []
    assert [rec.key for rec in await queue.items_of(HERE, "b")] == ["c", "a", "b"]
    assert all(rec.batch == "b" for rec in await queue.items_of(HERE, "b"))
    assert await _take(queue) == ["late"]                                  # the same batch, tried again


async def test_a_claim_leaves_a_batch_that_a_restart_finds(queue, batches):
    await queue.add(item("a"), at=NOON)
    await queue.add(item("b"), at=NOON)
    assert await _take(queue, "empty", group="group-2") == [] == await batches.sending()
    await _take(queue)                                                     # and the process stops here
    assert await batches.sending() == [batch(size=2)]                      # no try is planned: nothing was sent
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=at(13)) is False
    # The one the worker saves takes its place, and whoever comes later does not open it again.
    saved = await batches.save(batch(size=2, next_attempt_at=NOON))
    await queue.add(item("c"), at=NOON)
    assert await _take(queue) == ["c"] and await batches.sending() == [saved]


async def test_a_batch_is_the_reply_to_one_group(queue):
    await queue.add(item("a"), at=NOON)
    await queue.add(item("b", group="group-2"), at=NOON)
    await _take(queue)
    for new in ({"group": "group-2"}, {"channel": "x"}, {"subject": SUBJECT_CERTIFICATE}):
        with pytest.raises(LeagueDataError, match="^batch_of_another$"):
            await _take(queue, **new)
    assert [rec.key for rec in await queue.items_of(HERE, "b")] == ["a"]
    for bad in ("", " ", None):
        for question in (_take(queue, bad), queue.items_of(HERE, bad), queue.release_batch(HERE, bad)):
            with pytest.raises(LeagueDataError, match="^batch_invalid$"):
                await question


async def test_the_items_of_a_batch_that_was_not_sent_go_back_once_each(queue, batches):
    await queue.add(item("a"), at=NOON)
    await _take(queue)
    await queue.add(item("a"), at=at(13))
    await queue.add(item("b"), at=at(13))
    await _take(queue)                                                     # «a» is in the batch twice
    await queue.add(item("c"), at=NOON)
    await _take(queue)
    await queue.add(item("c"), at=at(14))                                  # and «c» already waits again
    await batches.save(batch())
    assert await queue.release_batch(HERE, "b") == 2
    assert [(rec.key, rec.id) for rec in await queue.items_of(HERE, "b")] == [("a", 2), ("c", 4)]
    assert await _take(queue, "b-2") == ["a", "b", "c"]
    assert await queue.release_batch(HERE, "b") == 2 and await queue.release_batch(HERE, "nothing") == 0


@pytest.mark.parametrize("state, back", [(BATCH_SENDING, 1), (BATCH_SENT, 0), (BATCH_FAILED, 0), (None, 1)])
async def test_only_a_batch_that_was_not_sent_is_undone(queue, batches, state, back):
    await queue.add(item(), at=NOON)
    await _take(queue)
    if state is not None:
        await batches.save(batch())
        await batches.mark(HERE, "b", state, at=NOON)
    assert await queue.release_batch(HERE, "b") == back
    assert len(await queue.ready(NOON)) == back


async def test_a_batch_is_stored_before_it_is_sent(batches):
    given = batch(size=2, created_at=at(11), next_attempt_at=at(13))
    assert await batches.save(given) == given
    await batches.save(batch(scope=THERE, id="a"))
    await batches.save(batch(id="a"))
    kept = dataclasses.replace(given, created_at=None)
    assert await batches.sending() == [batch(id="a"), kept, batch(scope=THERE, id="a")]
    failed = await batches.mark(HERE, "a", BATCH_FAILED, at=NOON, attempts=3)
    assert failed == batch(id="a", state=BATCH_FAILED, attempts=3)
    assert (await batches.mark(HERE, "a", BATCH_FAILED, at=NOON, attempts=0)).attempts == 0
    again = await batches.mark(HERE, "b", BATCH_SENDING, at=NOON, next_attempt_at=at(14))
    assert again == dataclasses.replace(kept, next_attempt_at=at(14))
    done = await batches.mark(HERE, "b", BATCH_SENT, at=at(15))
    assert done == dataclasses.replace(kept, state=BATCH_SENT, next_attempt_at=None, sent_at=at(15))
    assert (await batches.mark(HERE, "b", BATCH_FAILED, at=at(16))).sent_at == at(15)
    assert await batches.sending() == [batch(scope=THERE, id="a")]
    assert await batches.mark(HERE, "nothing", BATCH_SENT, at=NOON) is None is await batches.mark(
        HERE, None, BATCH_SENT, at=NOON)


async def test_only_one_runner_takes_a_try(batches):
    await batches.save(batch(attempts=1, next_attempt_at=NOON))
    assert await batches.claim_attempt(HERE, "b", attempts=1, at=at(11, 59)) is False
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=NOON) is False
    assert await batches.claim_attempt(HERE, "nothing", attempts=1, at=NOON) is False
    assert await batches.claim_attempt(HERE, "b", attempts=1, at=NOON)
    assert await batches.sending() == [batch(attempts=2)]
    for attempts in (1, 2):                                                # none is planned
        assert await batches.claim_attempt(HERE, "b", attempts=attempts, at=at(13)) is False


@pytest.mark.parametrize("when", SAME_NOON)
async def test_a_try_is_due_at_its_own_instant_whatever_the_zone(batches, when):
    await batches.save(batch(next_attempt_at=when))
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=at(11, 59)) is False
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=NOON)


@pytest.mark.parametrize("state", [BATCH_SENT, BATCH_FAILED])
async def test_a_batch_that_ended_is_not_tried_again(batches, state):
    await batches.save(batch(state=state, next_attempt_at=NOON))
    assert await batches.claim_attempt(HERE, "b", attempts=0, at=NOON) is False


async def test_what_became_of_a_try_is_checked(batches):
    await batches.save(batch(next_attempt_at=NOON))
    for name, value in (("state", "lost"), ("attempts", -1), ("attempts", True), ("next_attempt_at", "soon"),
                        ("next_attempt_at", "")):
        with pytest.raises(LeagueDataError, match=f"^{name}_invalid$"):
            await batches.mark(HERE, "b", **{"state": BATCH_SENDING, "at": NOON, name: value})
    for attempts in (False, None, 0.0):
        with pytest.raises(LeagueDataError, match="^attempts_invalid$"):
            await batches.claim_attempt(HERE, "b", attempts=attempts, at=NOON)
    assert await batches.sending() == [batch(next_attempt_at=NOON)]


# ── the ledger of sends ──────────────────────────────────────────────────────────────────────────────
def sent(ref: str = "call-1", **new) -> Sent:
    return Sent(**{"scope": HERE, "channel": CHANNEL, "kind": SENT_CALL, "day": "2031-03-09", "ref": ref, **new})


@pytest.fixture
def ledger() -> InMemorySendLedger:
    return InMemorySendLedger()


async def test_a_send_is_booked_once_and_then_confirmed(ledger):
    assert await ledger.reserve(sent(ok=True), at=NOON)
    assert await ledger.reserve(sent(), at=at(13)) is False
    assert await ledger.of_kind(HERE, SENT_CALL) == [sent(id=1, sent_at=NOON)]
    assert await ledger.was_told(HERE, SENT_CALL, "call-1") is False
    assert await ledger.ref_sent(HERE, SENT_CALL, "call-1") is False
    await ledger.confirm(HERE, SENT_CALL, "call-1", at=at(14))
    assert await ledger.was_told(HERE, SENT_CALL, "call-1") and await ledger.ref_sent(HERE, SENT_CALL, "call-1")
    assert await ledger.reserve(sent(), at=at(15)) is False
    assert await ledger.of_kind(HERE, SENT_CALL) == [sent(id=1, sent_at=at(14), ok=True)]
    assert await ledger.reserve(sent("call-2"), at=at(15))
    assert await ledger.reserve(sent(kind=SENT_GALLERY), at=at(15))
    for kind, ref in ((SENT_CALL, "call-2"), (SENT_GALLERY, "call-1"), (None, "call-1"), (SENT_CALL, None)):
        assert (await ledger.was_told(HERE, kind, ref), await ledger.ref_sent(HERE, kind, ref)) == (False, False)


async def test_a_send_with_no_event_is_not_booked(ledger):
    for ref in ("", " "):
        with pytest.raises(LeagueDataError, match="^ref_invalid$"):
            await ledger.reserve(sent(ref), at=NOON)
    assert await ledger.record(sent(""), at=NOON) == sent("", id=1, sent_at=NOON)


@pytest.mark.parametrize("when, left", [(at(13), 1), (NOON, 0), *((same, 0) for same in SAME_NOON)])
async def test_only_the_reservation_of_that_instant_is_undone(ledger, when, left):
    await ledger.reserve(sent(), at=NOON)
    await ledger.reserve(sent("call-2"), at=NOON)
    await ledger.reserve(sent(kind=SENT_GALLERY), at=NOON)
    await ledger.release(HERE, SENT_CALL, "call-1", at=when)
    assert [rec.ref for rec in await ledger.of_kind(HERE, SENT_CALL)] == ["call-1"] * left + ["call-2"]
    assert len(await ledger.of_kind(HERE, SENT_GALLERY)) == 1
    assert await ledger.reserve(sent(), at=at(15)) is (not left)


async def test_a_send_that_was_delivered_is_not_undone(ledger):
    await ledger.reserve(sent(), at=NOON)
    await ledger.confirm(HERE, SENT_CALL, "call-1", at=NOON)
    await ledger.release(HERE, SENT_CALL, "call-1", at=NOON)
    assert await ledger.was_told(HERE, SENT_CALL, "call-1")


async def test_each_refusal_is_a_line_and_the_event_is_free_again(ledger):
    for hour in (12, 13):
        assert await ledger.reserve(sent(), at=at(hour))
        await ledger.record(sent("call-1|refused"), at=at(hour))
        await ledger.release(HERE, SENT_CALL, "call-1", at=at(hour))
    assert [(rec.ref, rec.sent_at, rec.ok) for rec in await ledger.of_kind(HERE, SENT_CALL)] == [
        ("call-1|refused", at(12), False), ("call-1|refused", at(13), False)]
    ids = [rec.id for rec in await ledger.of_kind(HERE, SENT_CALL)]
    assert ids == sorted(set(ids))


async def test_the_sends_of_a_day_and_the_last_one(ledger):
    assert await ledger.last_at(HERE) is None and await ledger.count_day(HERE, "2031-03-09") == 0
    await ledger.record(sent("a", ok=True), at="2031-03-09T10:30:00-03:00")
    await ledger.record(sent("b", ok=True), at=at(13))
    await ledger.record(sent("c", ok=True, day="2031-03-08"), at=at(9))
    await ledger.record(sent("d", ok=True, kind=SENT_PACKAGE), at=at(20))
    assert await ledger.count_day(HERE, "2031-03-09") == 2
    assert await ledger.last_at(HERE) == "2031-03-09T10:30:00-03:00"
    await ledger.reserve(sent("e"), at=at(14))                             # nobody knows how it ended
    assert await ledger.count_day(HERE, "2031-03-09") == 2 and await ledger.last_at(HERE) == at(14)


async def test_the_lines_of_a_kind_come_by_event_and_instant(ledger):
    for ref, when in (("b", at(9)), ("a", at(13)), ("a", "2031-03-09T09:30:00-03:00")):
        await ledger.record(sent(ref), at=when)
    assert [(rec.ref, rec.id) for rec in await ledger.of_kind(HERE, SENT_CALL)] == [("a", 3), ("a", 2), ("b", 1)]


# ── the configuration and the texts of a company ─────────────────────────────────────────────────────
async def test_the_configuration_of_a_company():
    config = InMemoryLeagueConfigStore()
    assert await config.read(HERE) is None
    config.put(StoredConfig(HERE, {"term": {"enabled": True}}, 3, NOON, "person-1"))
    assert await config.read(HERE) == StoredConfig(HERE, {"term": {"enabled": True}}, 3, NOON, "person-1")
    for rec, word in ((StoredConfig(HERE, []), "data_invalid"), (StoredConfig(HERE, {}, -1), "version_invalid"),
                      (StoredConfig("", {}), "scope_required")):
        with pytest.raises(LeagueDataError, match=f"^{word}$"):
            config.put(rec)
    assert (await config.read(HERE)).version == 3


async def test_the_texts_a_company_wrote():
    own = InMemoryOwnTexts()
    own.put(HERE, "lamp.on", "en", "The lamp is on")
    own.put(HERE, "lamp.on", "en", "The lamp is lit")
    assert await own.read(HERE, "lamp.on", "en") == "The lamp is lit"
    assert await own.read(HERE, "lamp.on", "pt") is None is await own.read(HERE, "lamp.off", "en")
    for bad, word in ((("", "en", "t"), "key"), (("k", None, "t"), "language"), (("k", "en", " "), "text")):
        with pytest.raises(LeagueDataError, match=f"^{word}_invalid$"):
            own.put(HERE, *bad)
    with pytest.raises(LeagueDataError, match="^scope_required$"):
        own.put(" ", "k", "en", "t")


# ── a copy in and a copy out ─────────────────────────────────────────────────────────────────────────
async def test_what_a_caller_changes_is_not_what_is_kept(league):
    await league.join(HERO)
    m, config = league.members, InMemoryLeagueConfigStore()
    document, sheet, damaged = {"term": {"on": 1}}, {"seen": ["a"]}, ["a"]
    config.put(StoredConfig(HERE, document))
    saved = await m.save_exam(HERE, HERO, "kites", sheet, rev=0)
    m.put(await m.by_hero(HERE, HERO), exams={"lamps": StoredExam(1, damaged)})
    code = await m.new_sponsor_code(HERE, HERO, code="code-a", at=NOON)
    looked_up, codes = await m.sponsor_code(HERE, "code-a"), await m.sponsor_codes_of(HERE, HERO)
    read, exams = await config.read(HERE), await m.exams_of_contact(HERE, "person-31")
    active = (await m.active_members(HERE))[0]
    for changed in (document["term"], read.data["term"], code, looked_up, codes["code-a"], active.exams_passed):
        changed["used_by"] = "changed"
    for changed in (sheet["seen"], saved.sheet["seen"], exams["kites"].sheet["seen"], exams["lamps"].sheet,
                    damaged):
        changed.append("changed")
    codes["code-b"] = {}
    assert (await config.read(HERE)).data == {"term": {"on": 1}}
    assert await m.sponsor_codes_of(HERE, HERO) == {"code-a": {"at": NOON}}
    assert await m.exams_of_contact(HERE, "person-31") == {
        "kites": StoredExam(1, {"seen": ["a"]}), "lamps": StoredExam(1, ["a"])}
    assert (await m.active_members(HERE))[0].exams_passed == {}


async def test_nothing_a_person_typed_is_shown(league):
    secrets = ("person-31", "Keeper", "code-a", "secret")
    await league.join(HERO)
    await league.members.new_sponsor_code(HERE, HERO, code="code-a", at=NOON)
    await league.members.save_exam(HERE, HERO, "kites", {"note": "secret"}, rev=0)
    person = league.people._find(HERE, "person-31")
    for thing in (league.people, league.members, league.waits, person):
        assert not [word for word in secrets if word in repr(thing)]


# ── the engine over these stores ─────────────────────────────────────────────────────────────────────
AN_HOUR_PAST = datetime(2031, 3, 9, 13, tzinfo=timezone.utc)


async def test_a_member_who_is_out_comes_back_through_the_deadline(league):
    await league.join(HERO)
    port = TermPort(HERE, league.members)
    assert await port.reopen(HERO, now=AN_HOUR_PAST) == Term(NOON)
    await league.members.mark_term(HERE, HERO, TERM_RETURN, round=1, at=NOON)
    assert await port.reopen(HERO, now=AN_HOUR_PAST) == Term(at(13), 2) == await port.read(HERO)


async def test_a_sponsor_s_code_goes_from_the_draw_to_the_link(league):
    sponsor = await league.join(HERO)
    await league.join(OTHER)
    m = league.members
    rules = {"ttl_days": 5, "now": AN_HOUR_PAST}
    result, code, _ = await mint_code(m, sponsor, max_open=1, no_room_bands=(), **rules)
    assert result is MintResult.MINTED
    assert await mint_code(m, sponsor, max_open=1, no_room_bands=(), **rules) == (MintResult.LIMIT, None, [code])
    redeem = {"scope": HERE, "protege": OTHER, "protege_set": False, "code": code, **rules}
    assert await redeem_code(m, **redeem) is RedeemResult.LINKED
    assert await redeem_code(m, **redeem) is RedeemResult.NOT_FOUND
    assert (await m.by_hero(HERE, OTHER)).sponsor == HERO
    assert [(row.used_by, row.used_at) for row in await open_codes(m, scope=HERE, hero=HERO, **rules)] == [
        (OTHER, at(13))]


async def test_an_exam_that_was_passed_is_read_by_the_run(league):
    """What the exam writes for «passed» and what the run over the deadlines reads are the same field."""
    await league.join(HERO)
    sheet = exam.ExamSheet(exam.PASSED, passed_at=AN_HOUR_PAST, items=(exam.Item("lamp", exam.EXAM_LEVELS[0], False),),
                           answers=(exam.Answer(1, 1),))
    saved = await league.members.save_exam(HERE, HERO, "kites", exam.to_json(sheet), rev=0)
    assert exam.from_json(saved.sheet) == sheet
    assert (await league.members.active_members(HERE))[0].exams_passed == {"kites": at(13)}
