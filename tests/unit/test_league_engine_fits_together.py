"""The modules of the league over each other, instead of over a double of each.

A module of ``cogno_praxis.league`` takes another one, or a store, as a parameter, and its own tests give it the
least that will do. Here four stories go through the real ones, from the first message to the last. Each is told
twice: over the stores of :mod:`cogno_praxis.league.memory`, the same ones from beginning to end, and over the
doubles the modules were written against. What everybody reads, what ``events`` hears, what is on the ledger and
what is left on the record of a member have to be the same. Every hero, contact, course and number is invented."""

from __future__ import annotations

import datetime as dt
from collections.abc import Awaitable, Callable
from dataclasses import replace
from functools import partial
from itertools import count

import pytest

from cogno_praxis.league import delivery, exam_chat, path_chat, private_chat, rooms, sponsorship
from cogno_praxis.league import book as B
from cogno_praxis.league import economy_chat, promotion_chat
from cogno_praxis.league import tokens as tokens_module
from cogno_praxis.league.deadline import TermConfig, TermPort
from cogno_praxis.league.enrollment import EntryPorts, receive_certificate
from cogno_praxis.league.entry import EntryDecision
from cogno_praxis.league.exam_chat import ExamAction, ExamCommand, ExamPorts, Who, bind_exams
from cogno_praxis.league.exam_document import ExamDocuments
from cogno_praxis.league.grader import Grader
from cogno_praxis.league.keys import hero_code, read_certificate, read_opening_code
from cogno_praxis.league.memory import (
    InMemoryBatchesStore,
    InMemoryLeagueConfigStore,
    InMemoryMembersStore,
    InMemoryPeople,
    InMemoryQueueStore,
    InMemoryRoomsStore,
    InMemorySendLedger,
    InMemoryWaitingListStore,
)
from cogno_praxis.league.path import PathRequest, PathWords, course_path
from cogno_praxis.league.promotion_chat import PromotionAction, PromotionCommand, PromotionPorts
from cogno_praxis.league.records import (
    FINAL_EXAM,
    ROOM_OF_TITLE,
    ROOM_OPEN,
    ROOM_PLANNED,
    SENT_KINDS,
    SUBJECT_RECEPTION,
    Room,
    StoredConfig,
    Term,
)
from cogno_praxis.league.scan import parse_choice
from cogno_praxis.league.site_lines import SiteLabels
from cogno_praxis.league.sponsorship import SponsorAction, SponsorCommand, SponsorPorts, resend_hero_codes
from cogno_praxis.league.titles import PromotionDefaults
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken
from cogno_praxis.league.workers import day_welcome, deadline_tick, economy_tick, reception, room_batch, waiting_list
from cogno_praxis.league.workers.day_welcome import DailyWelcomeWorker, Joined, WelcomeRules, record_joins
from cogno_praxis.league.workers.deadline_tick import DeadlineTick
from cogno_praxis.league.workers.economy_tick import EconomyTick
from cogno_praxis.league.workers.pace import PaceRules, SendPace
from cogno_praxis.league.workers.packages import PackageSender
from cogno_praxis.league.workers.reception import Known, ReceptionNumbers, ReceptionRules, ReceptionWorker
from cogno_praxis.league.workers.room_batch import BatchRules, RoomBatchWorker
from cogno_praxis.league.workers.waiting_list import WaitingListWorker, WaitingRules
from tests.unit import _league_doubles as D
from tests.unit import _league_economy as W
from tests.unit import _league_entry as E
from tests.unit import _league_exams as X
from tests.unit import _league_sponsor as S
from tests.unit import _league_workers as Q
from tests.unit._league_delivery import SPECS as DELIVERY_SPECS
from tests.unit._league_delivery import Rig
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_wire import encode_certificate

#: Every module that speaks, with one package of texts for all of them, as an application has.
TEXTS = marker_texts(list(dict.fromkeys([
    *DELIVERY_SPECS, *exam_chat.TEXTS, *private_chat.TEXTS, *rooms.TEXTS, *sponsorship.TEXTS, *promotion_chat.TEXTS,
    *economy_chat.TEXTS, *economy_tick.TEXTS, *deadline_tick.TEXTS, *room_batch.TEXTS, *waiting_list.TEXTS,
    *day_welcome.TEXTS, *reception.TEXTS])))
LABELS = SiteLabels(sponsor="Mentor", github="Code page", nobody="no one")
LEVELS = ("beginner", "junior", "mid", "senior")
RATE = {"hours": 12, "minutes": 30, "hint_pct": 0}


async def memory_members(*members, terms=None) -> "tuple[InMemoryPeople, InMemoryMembersStore]":
    people = InMemoryPeople()
    store = InMemoryMembersStore(people)
    for one in members:
        await people.register(one.scope, one.contact, one.name)
        store.put(one, term=(terms or {}).get(one.hero))
    return people, store


def memory_config(scope: str, data: dict) -> InMemoryLeagueConfigStore:
    store = InMemoryLeagueConfigStore()
    store.put(StoredConfig(scope=scope, data=data))
    return store


def the_code(text: str) -> str:
    (code,) = [word.rstrip(">") for word in text.replace("code=", " ").split() if word.startswith("OS-")]
    return code


@pytest.fixture
def twice(monkeypatch) -> "Callable[[Callable[[bool], Awaitable[dict]]], Awaitable[tuple[dict, dict]]]":
    """Tell a story over the stores in memory, and again over the doubles. The number of a token is drawn, so
    here each telling draws the same ones."""
    async def tell(story) -> "tuple[dict, dict]":
        told = []
        for memory in (True, False):
            monkeypatch.setattr(tokens_module, "new_number", count(1).__next__)
            told.append(await story(memory))
        return told[0], told[1]
    return tell


async def lines(ledger, scope: str) -> "list[tuple]":
    """What a ledger has, by kind."""
    if hasattr(ledger, "lines"):
        found = [line for line in ledger.lines if line.scope == scope]
    else:
        found = [line for kind in SENT_KINDS for line in await ledger.of_kind(scope, kind)]
    return sorted((line.kind, line.ref, line.contact, line.day, line.ok) for line in found)


# ── an entry, its sponsor and a title ────────────────────────────────────────────────────────────────

RISE = S.config(economy=S.ECONOMY, promotion={"reward": {"member": {"1": 70}, "sponsor": {"1": 45}}},
                sponsor={"min_hero_title": 1})
TITLES = PromotionDefaults(
    member_opens=True, wait_days=6, retry_days=12, days_range=(2, 90), team_opens_from=6, root_ok_from=5,
    rules={"1": {"courses": 2, "badges": 0}})


async def a_newcomer_rises(memory: bool) -> dict:
    """A newcomer brings a certificate, their sponsor confirms and lends, and they get their first title."""
    before = S.family()[:2]
    room = Room(scope=S.SCOPE, id="r1", title=1, channel="telegram", invite="https://t.me/+one", state=ROOM_OPEN)
    contact, sponsor = S.contact_of(S.HERO), S.contact_of(S.SPONSOR)
    world = S.World(*before, rooms=(room,), texts=TEXTS)
    people, members = await memory_members(*before)
    entered = members if memory else E.Members(*before)
    entry = EntryPorts(
        members=entered, queue=E.Queue(), tokens=world.tokens, policy=E.POLICY, entry=E.OPENING,
        register=people.register if memory else entered.register, events=world.ports.events)
    chat = private_chat.PrivatePorts(entry=entry, texts=TEXTS, labels=LABELS, rooms=world.rooms)

    cert = encode_certificate(hero=S.HERO, version=2, field=5 << 12, day=E.CLOSED)
    text = f"{cert}\nMentor: {hero_code(S.SPONSOR)}\nCode page: ana-example"
    package = await private_chat.entry_package(
        text, private_chat.entry_certificate(text), scope=S.SCOPE, channel="telegram", contact=contact, now=S.NOW,
        ports=chat, language="en", sponsor_on=True)
    assert package.decision is EntryDecision.NEW and package.created
    assert read_opening_code(package.code).email_token == S.HERO

    if not memory:                                  # the double of the entry hands its people to the other one
        world.members = members = S.Members(*entered.rows)
    ports = replace(world.ports, members=members, **(
        {"rooms": InMemoryRoomsStore([room]), "ledger": InMemorySendLedger()} if memory else {}))
    rise = PromotionPorts(sponsor=ports, defaults=TITLES, tokens=world.tokens)
    given = {"scope": S.SCOPE, "channel": "telegram", "config": RISE, "now": S.NOW, "language": "en"}

    async def sponsoring(who: str, command: SponsorCommand):
        return await sponsorship.reply("a message", contact=who, command=lambda _: command, ports=ports, **given)

    async def rising(who: str, action: PromotionAction, hero=None):
        return await promotion_chat.reply(
            "a message", contact=who, command=lambda _: PromotionCommand(action, hero), ports=rise, **given)

    await world.economy.give(S.SPONSOR, 500)
    said = [package.text, await sponsoring(sponsor, SponsorCommand(SponsorAction.CONFIRM, S.HERO)),
            await rising(contact, PromotionAction.ASK)]
    for course in ("knots", "kites"):
        await world.tokens.issue(LeagueToken(
            S.SCOPE, CREDIT, f"t:{S.HERO}:{course}:beginner", group="group-1", contact=contact, hero=S.HERO,
            course=course, level="beginner", value=40, reason=REASON_WORK, complete=True))
    said += [await rising(contact, PromotionAction.ASK), await rising(sponsor, PromotionAction.REQUESTS),
             await rising(sponsor, PromotionAction.APPROVE, S.HERO), await rising(contact, PromotionAction.MY_TITLE),
             await rising(sponsor, PromotionAction.APPROVE, S.HERO)]
    after_release = partial(resend_hero_codes, ports=ports, config=memory_config(S.SCOPE, RISE) if memory
                            else S.Configs(RISE), now=lambda: S.NOW, language="en")
    book = world.economy.ledger(S.SCOPE)
    return {
        "said": said, "sent": world.sender.sent, "heard": world.heard, "resent": await after_release(S.SCOPE),
        "lines": await lines(ports.ledger, S.SCOPE), "member": await members.by_hero(S.SCOPE, S.HERO),
        "coins": [await book.balance(B.hero_account(hero)) for hero in (S.HERO, S.SPONSOR)],
        "owed": await book.balance(B.debt_account(S.HERO)),
        "tokens": [(row.kind, row.event_key, row.value, row.number)
                   for row in await world.tokens.of_contact(S.SCOPE, contact)]}


async def test_an_entry_a_sponsor_and_a_title_are_the_same_over_the_real_stores(twice):
    story, doubles = await twice(a_newcomer_rises)
    member = story["member"]
    assert (member.sponsor, member.sponsor_confirmed, member.title, member.github) == (S.SPONSOR, True, 1, "ana-example")
    assert (story["owed"], member.loan.terms.principal) == (75, 60)
    assert says("sponsor.confirmed") == story["said"][1] and story["said"][2] == says(
        "promotion.missing", courses="2", badges="0")
    assert story["said"][3] == says("promotion.requested", title="<title 1>")
    # Approving again says the same and gives nothing more: one title, one reward, one loan.
    assert story["said"][7] == story["said"][5] and story["said"][5].startswith("<promotion.approved")
    assert story["coins"] == [60, 440] and [key for _kind, key, _value, _number in story["tokens"]].count(
        f"titulo:{S.HERO}:1") == 1
    assert any("https://t.me/+one" in text for _scope, _contact, text in story["sent"])
    # On the record the name is the one the application knows them by, and a title has the day it was given. The
    # doubles keep neither.
    assert doubles["member"] == replace(member, name="", title_at=None)
    assert (member.name, member.title_at) == (hero_code(S.HERO), S.NOW.isoformat())
    assert {**story, "member": None} == {**doubles, "member": None}


# ── a delivery, its course and an exam ───────────────────────────────────────────────────────────────

PATH_DATA = {
    "private": {"wa": "+1 555 0100"},
    "entry": {"enabled": True, "discipline": "first_knots", "level": "beginner", "hours": 12, "deadline_days": 11},
    "path": {"enabled": True, "done_at": "beginner", "courses": [D.COURSE, "sundials", "deep_wells"],
             "levels": {level: RATE for level in LEVELS}}}
EXAM_COMMANDS = {"skip": ExamCommand(ExamAction.SKIP), "start": ExamCommand(ExamAction.START),
                 "now": ExamCommand(ExamAction.NOW), "do it": ExamCommand(ExamAction.COURSE)}
#: The open questions weigh more than the first, so a member who answers both passes with any letter.
ANSWERS = ("A", "@@SAID@@ amber and birch", "@@SAID@@ amber and birch")


async def a_member_goes_on(memory: bool) -> dict:
    """A course is delivered in private, its certificate opens the next one, and an exam finishes that one."""
    here = D.member(channel="whatsapp", name="Iris")
    terms = {D.HERO: Term(started_at="2031-03-01T09:00:00+05:30")}
    members = (await memory_members(here, terms=terms))[1] if memory else X.Records(here, terms=terms)
    rig = Rig(members=members, texts=TEXTS, hero=D.HERO)

    async def course_name(course: str) -> str:
        return course.title()

    async def given(value, *_asked, **_more):
        return value

    async def documents() -> ExamDocuments:
        return X.the_exams()

    exams = bind_exams(ExamPorts(
        config=X.CONFIG, members=members, tokens=rig.tokens, exams=documents, now=rig.clock,
        command=EXAM_COMMANDS.get, letter=lambda text, spoken: parse_choice(text),
        reader=Grader(backend_for=partial(given, X.Reads()), compose_for=partial(given, X.compose), fence=X.fence,
                      strip_reasoning=str, timeout_s=30.0, on_usage=None, events=rig.heard),
        chat=path_chat.PathChat(
            scope=D.SCOPE, path=course_path(PATH_DATA), config=PATH_DATA, channel="whatsapp",
            course_name=course_name, texts=TEXTS, language="en", asks_code=lambda phrase: True, sender=rig.outbox,
            words=PathWords(levels={level: level for level in LEVELS}, heads=("ask",), joins=()),
            term=TermPort(D.SCOPE, members), events=rig.heard)))
    rig.ports = replace(rig.ports, path=exams.chat)
    private = delivery.PRIVATE_ROOM
    said = []

    async def examined(text: str) -> None:
        rig.clock.pass_(seconds=1)
        said.append(await exam_chat.handle(text, Who(D.CONTACT), exams, arrival=rig.clock.at))

    await rig.opens("beginner", hero=D.HERO, contact=D.CONTACT)
    said += [(await rig.delivers(room=private)).text, (await rig.answers(False, room=private)).text,
             (await rig.answers(True, room=private)).text]
    said.append((await rig.says(D.certificate().text, room=private)).text)
    await examined("skip")
    await examined("start")
    for n, answer in enumerate(ANSWERS):
        if n:
            await examined("now")
        await examined(answer)
    # The code they ask for by name comes from the private chat, which knows the exams by the same path.
    chat = private_chat.PrivatePorts(
        entry=EntryPorts(members=members, queue=E.Queue(), tokens=rig.tokens, register=course_name,
                         policy=E.POLICY, entry=E.OPENING, term=TermPort(D.SCOPE, members), events=rig.heard),
        texts=TEXTS, labels=LABELS, path=exams.chat.path, course_name=course_name, exams=exams.chat)
    asked = await private_chat.entry_package(
        "a request", None, scope=D.SCOPE, channel="whatsapp", contact=D.CONTACT, now=rig.clock(), ports=chat,
        language="en", request=PathRequest(course="deep_wells", level=None))
    said.append(asked.text)
    kept = await members.exams_of_contact(D.SCOPE, D.CONTACT)
    return {"said": said, "heard": list(rig.heard), "sent": rig.outbox.sent,
            "sheets": {course: (exam.rev, exam.sheet) for course, exam in kept.items()},
            "tokens": [(row.kind, row.event_key, row.value) for row in await rig.tokens.of_contact(D.SCOPE, D.CONTACT)]}


async def test_a_delivery_a_course_and_an_exam_are_the_same_over_the_real_stores(twice):
    story, doubles = await twice(a_member_goes_on)
    second_try, certified, passed, asked = story["said"][2], story["said"][3], story["said"][-2], story["said"][-1]
    assert says("badge.second_try", code="").split("code=")[0] in second_try
    assert "level=<level junior>" in second_try
    # The certificate opens the next course, and its exam is offered under the code.
    assert read_opening_code(the_code(certified)).discipline_token != 0
    assert certified.endswith(says("exam.offer", course="Sundials"))
    # Passing it opens the one after, and the private chat gives the very same code.
    assert "course=Deep_Wells" in passed and the_code(passed) == the_code(asked)
    assert story["sheets"]["sundials"][1] and FINAL_EXAM not in story["sheets"]
    assert story == doubles


# ── the economy in conversation, and the two runs ────────────────────────────────────────────────────

TERM = TermConfig(warn_day=12, alert_day=21, return_day=28, hour=9)
TERM_LIMITS = {"warn_day": (2, 90), "alert_day": (2, 90), "return_day": (3, 91), "hour": (7, 19)}


def economy_data() -> dict:
    """A course on sale, that has a delivery to be made, and a deadline."""
    data = W.config(order=["knots", D.COURSE], free=["knots"],
                    catalog=[{"course": "knots", "steps": 3}, {"course": D.COURSE, "steps": 4}])
    return {**data, **PATH_DATA, "term": {"enabled": True}, "owner_alert": {"contact_id": "team-1"}}


async def a_course_is_paid(memory: bool) -> dict:
    """A member owes for a loan, buys a course, delivers it, and the two runs of the day go over the company."""
    data, lender = economy_data(), 7001
    people = [D.member(channel="whatsapp", name="Iris", title=3, sponsor=lender, sponsor_set=True,
                       sponsor_confirmed=True, age_band=5, created_at="2031-02-01T09:00:00+05:30"),
              D.member(lender, "contact-7001", channel="whatsapp", name="Bento", title=6, age_band=5)]
    terms = {D.HERO: Term(started_at="2031-02-24T09:00:00+05:30"),
             lender: Term(started_at="2031-03-08T09:00:00+05:30")}
    economy, heard, channel = W.Economy(), W.Events(), W.Channel()
    doubles = W.Members(*people)
    loan = await W.lend(economy, doubles, protege=D.HERO, sponsor=lender, on=dt.date(2031, 2, 1), scope=D.SCOPE,
                        rules=data)
    await W.purse(economy, D.HERO, 900, scope=D.SCOPE)
    if memory:
        members = (await memory_members(*doubles.rows.values(), terms=terms))[1]
        config, ledger = memory_config(D.SCOPE, data), InMemorySendLedger()
        kept_rooms = InMemoryRoomsStore()
    else:
        members, config, ledger, kept_rooms = doubles, W.Configs(**{D.SCOPE: data}), W.Sends(), W.Rooms()
        members.terms = {(D.SCOPE, hero): term for hero, term in terms.items()}
    rules = B.economy_config(data, defaults=W.DEFAULTS)
    rig = Rig(members=members, texts=TEXTS, economy=economy, prices=rules, events=heard)
    now = dt.datetime(2031, 3, 9, 10, 0, tzinfo=D.ZONE)
    rig.clock.at = now
    said = []

    async def tokens():
        """The double of the conversation and of the run is a list of rows, so it is given what there is now."""
        return rig.tokens if memory else W.Tokens(*await rig.tokens.credits_since(D.SCOPE, "2031-01-01"))

    def command(text: str):
        verb, _, course = text.partition(" ")
        return economy_chat.EconomyCommand(economy_chat.EconomyAction(verb), course or None)

    async def asks(text: str, contact: str = D.CONTACT) -> None:
        said.append(await economy_chat.reply(
            text, scope=D.SCOPE, contact=contact, config=data, economy=economy, members=members,
            tokens=await tokens(), texts=TEXTS, language="en", command=command, root_account=W.root_account,
            defaults=W.DEFAULTS, protege_hops=2, now=lambda: now, events=heard))

    async def course_name(scope: str, course: str) -> str:
        return course.title()

    async def runs() -> tuple:
        on = {"config": config, "members": members, "tokens": await tokens(), "ledger": ledger, "sender": channel,
              "texts": TEXTS, "language": "en", "now": lambda: now, "events": heard}
        summary = await EconomyTick(**on, economy=economy, root_account=W.root_account, defaults=W.DEFAULTS,
                                    hours=(9, 20), send=True).run(D.SCOPE)
        await DeadlineTick(**on, rooms=kept_rooms, course_name=course_name, defaults=TERM, limits=TERM_LIMITS,
                           last_hour=20, retry_days=2, grace_s=900).run(D.SCOPE)
        return summary

    await rig.opens("beginner", hero=D.HERO, contact=D.CONTACT)
    private = delivery.PRIVATE_ROOM
    said.append((await rig.delivers(room=private)).text)          # it is on sale, and they have not bought it
    await asks("balance")
    await asks(f"buy {D.COURSE}")                                 # nobody who owes past the day buys
    await asks("proteges", "contact-7001")
    summaries = [await runs()]                                    # the loan is charged
    await asks(f"buy {D.COURSE}")
    said += [(await rig.delivers(room=private)).text, (await rig.answers(True, room=private)).text]
    await asks("balance")
    await asks("proteges", "contact-7001")
    keys = list(economy.ledger(D.SCOPE).keys)
    summaries.append(await runs())
    assert economy.ledger(D.SCOPE).keys == keys                   # the answer had booked it all
    return {"said": said, "summaries": summaries, "sent": channel.sent, "heard": heard.told, "keys": keys,
            "lines": await lines(ledger, D.SCOPE), "loan": loan,
            "terms": [member.term for member in await members.active_members(D.SCOPE)]}


async def test_the_economy_in_conversation_and_the_two_runs_are_the_same_over_the_real_stores(twice):
    story, doubles = await twice(a_course_is_paid)
    first, second = story["summaries"]
    assert (first.charges, first.courses, first.unbooked, first.held) == (1, 2, 0, 0)
    assert second == economy_tick.TickSummary(heroes=1)
    priced, _balance, refused, owes, bought = story["said"][:5]
    assert priced.startswith("<economy.buy_first") and refused == says("economy.in_debt")
    assert owes == says("economy.proteges", proteges=f"{hero_code(D.HERO)} \u2014 <loan in_debt>")
    assert bought.startswith("<economy.bought") and story["said"][-1].endswith("<loan paid>>")
    # The member hears of their deadline once, from the second of the runs.
    assert [(kind, ok) for kind, _ref, _contact, _day, ok in story["lines"]] == [("prazo", True)]
    assert [term.warned_at is not None for term in story["terms"]] == [False, True]
    assert not [fields for name, fields in story["heard"] if name.endswith("_failed")]
    assert story == doubles


# ── the queue, the packages, the waiting list and the reception ──────────────────────────────────────

GROUP = "group-1"
NUMBERS = ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 10, 50), grace_hours=(30, 5, 60),
                           max_removals_day=(2, 0, 7))
PACE = PaceRules(per_day=40, pause_s=(6.0, 9.0), gap_parts=(0.5, 2.0))
OFFICE = {
    "entry": {"enabled": True, "discipline": "knots", "deadline_days": 13}, "limits": {"per_day": 40, "spacing_s": 0},
    "batch": {"quiet_s": 10, "max_s": 60, "max_names": 4}, "private": {"wa": "+1 555 0100"},
    "owner_alert": {"contact_id": "team-1"}, "sponsor": {"enabled": True, "root": 5001, "min_hero_title": 2},
    "reception": {"private": True, "write_first": True, "check": True, "check_since": "2031-05-06T12:00:00-05:00"},
    "boas_vindas": {"grupos": {GROUP: {"enabled": True, "hora": 14}}}}


class WorkersLedger(Q.Ledger):
    """The double of the workers, with the one question more that the code of a hero asks."""

    async def ref_sent(self, scope, kind, ref):
        return await self.was_told(scope, kind, ref)


async def a_day_at_the_door(memory: bool) -> dict:
    """Two certificates and three arrivals in the group of a company, and the day a room opens."""
    clock, sender, heard, made = Q.Clock(), Q.Outbox(), Q.Heard(), []
    planned = Room(scope=Q.SCOPE, id="room-0", kind=ROOM_OF_TITLE, title=0, channel=Q.CHANNEL, group="room-0",
                   state=ROOM_PLANNED, minimum=2, invite="https://chat.whatsapp.com/room0")
    door = Room(scope=Q.SCOPE, id=GROUP, kind=ROOM_OF_TITLE, channel=Q.CHANNEL, group=GROUP, state=ROOM_OPEN)
    before = [S.member(5001, title=0, channel=Q.CHANNEL),
              S.member(7001, title=3, channel=Q.CHANNEL, sponsor=5001, sponsor_confirmed=True)]
    if memory:
        people, members = await memory_members(*before)
        batches, ledger = InMemoryBatchesStore(), InMemorySendLedger()
        queue, waits, kept_rooms = InMemoryQueueStore(batches), InMemoryWaitingListStore(people), InMemoryRoomsStore(
            [planned, door])
        config, register = memory_config(Q.SCOPE, OFFICE), people.register
    else:
        members = E.Members(*before)
        batches, ledger = Q.Batches(), WorkersLedger()
        queue, waits, kept_rooms = Q.Queue(batches), Q.Waits(), Q.Rooms(planned, door)
        config, register = Q.Config(OFFICE), members.register
    tokens = InMemoryTokenStore(max_extras=1, now=clock)
    entry = EntryPorts(members=members, queue=queue, tokens=tokens, register=register, policy=E.POLICY,
                       entry=E.OPENING, events=heard)
    chat = private_chat.PrivatePorts(entry=entry, texts=TEXTS, labels=LABELS, rooms=kept_rooms, waiting=waits)

    def new_id() -> str:
        made.append(1)
        return f"b{len(made)}"

    def forms(channel: str, address: str) -> "tuple[str, ...]":
        return (address,)

    async def compose(scope, channel, contact, data, now) -> "str | None":
        package = await private_chat.entry_package("", None, scope=scope, channel=channel, contact=contact, now=now,
                                                   ports=chat, language="en")
        return package.text if package is not None else None

    class Directory:
        async def find(self, scope, channel, address):
            return Known(address, team=False, name="Caio") if address == "c-3" else None

    on = {"config": config, "ledger": ledger, "sender": sender, "texts": TEXTS, "language": "en", "now": clock,
          "events": heard}
    queued = {**on, "queue": queue, "batches": batches, "new_batch_id": new_id}
    replies = RoomBatchWorker(**queued, rules=BatchRules(
        attempts=4, retry_after=dt.timedelta(seconds=45), cut_after=dt.timedelta(minutes=2)), packages=PackageSender(
            ledger=ledger, sender=sender, pace=SendPace(ledger, PACE, draw=Q.lowest), numbers=NUMBERS, forms=forms,
            compose=compose, events=heard))
    welcome = DailyWelcomeWorker(**queued, rules=WelcomeRules(
        attempts=4, retry_after=dt.timedelta(minutes=15), cut_after=dt.timedelta(minutes=4), max_names=4,
        default_hour=None))
    checked = ReceptionWorker(
        **queued, rules=ReceptionRules(numbers=NUMBERS, pace=PACE, hours=(9, 18), cut_after=dt.timedelta(minutes=6)),
        members=members, rooms=kept_rooms, directory=Directory(), forms=forms, term=lambda data: None,
        sleep=clock.sleep, draw=Q.lowest)
    waiting = WaitingListWorker(
        **on, waits=waits, rooms=kept_rooms, members=members, sleep=clock.sleep, draw=Q.lowest,
        rules=WaitingRules(at_once=50, max_refusals=2, pause_s=(3.0, 5.0), team_gap=dt.timedelta(hours=30),
                           hours=(9, 18), grace_s=480),
        after_release=partial(
            resend_hero_codes, config=config, now=clock, language="en",
            ports=SponsorPorts(members=members if memory else S.Members(*before), texts=TEXTS, ledger=ledger, sender=sender, events=heard)))

    async def joins(*names: str, subject: "str | None" = None) -> None:
        more = {} if subject is None else {"subject": subject}
        await record_joins(queue, scope=Q.SCOPE, channel=Q.CHANNEL, group=GROUP, at=clock().isoformat(),
                           members=[Joined(f"c-{n}", name) for n, name in enumerate(names, 1)],
                           same_number=lambda a, b: a == b, **more)

    async def ticks(seconds: int) -> None:
        for _ in range(0, seconds, 15):
            for worker in (replies, welcome, checked):
                await worker.tick()
            clock.ahead(seconds=15)

    decisions = []
    for n, name in ((1, "Ana Prado"), (2, "Bento Luz"), (1, "Ana Prado")):
        cert = read_certificate(encode_certificate(hero=70 + n, version=2, field=5 << 12, day=dt.date(2031, 5, 5)))
        got = await receive_certificate(
            cert, scope=Q.SCOPE, channel=Q.CHANNEL, group=GROUP, contact=f"c-{n}", name=name, message=f"m{n}",
            now=clock(), ports=entry)
        decisions.append((got.decision, got.created))
    await joins("Ana Prado", "Bento Luz", "Caio Reis")
    await joins("Ana Prado", "Bento Luz", "Caio Reis", subject=SUBJECT_RECEPTION)
    await ticks(3600)
    held = await waits.waiting(Q.SCOPE, 0, Q.CHANNEL)
    await waiting.release_due(Q.SCOPE)
    await waiting.tell_owners(Q.SCOPE)                            # the room is planned: only the team hears
    opened = replace(planned, state=ROOM_OPEN)
    if memory:
        kept_rooms.put(opened)
    else:
        kept_rooms.all[0] = opened
    await waiting.release_due(Q.SCOPE)
    again = len(sender.sent)
    await ticks(600)
    await waiting.release_due(Q.SCOPE)
    await waiting.tell_owners(Q.SCOPE)
    assert len(sender.sent) == again                              # everybody was told, and nobody twice
    return {"decisions": decisions, "sent": sender.sent, "heard": list(heard), "waited": [w.hero for w in held],
            "still": await waits.waiting(Q.SCOPE, 0, Q.CHANNEL), "lines": await lines(ledger, Q.SCOPE),
            "sending": await batches.sending(), "ready": await queue.ready(clock().isoformat()),
            "openings": [(row.event_key, row.number) for n in (1, 2) for row in await tokens.of_contact(Q.SCOPE, f"c-{n}")]}


async def test_the_queue_the_packages_the_waiting_list_and_the_reception_are_the_same_over_the_real_stores(twice):
    story, doubles = await twice(a_day_at_the_door)
    assert story["decisions"] == [(EntryDecision.NEW, True), (EntryDecision.NEW, True), (EntryDecision.AGAIN_SAME, False)]
    ways = [(sent[0], sent[3] if sent[0] == "room" else sent[2] if sent[0] == "contact" else sent[4])
            for sent in story["sent"]]
    # The welcome, and then each of the two has their package before the room is answered. Only the third is asked
    # for a certificate. The code of a hero that was held goes out on the timer of the waiting list.
    assert [who for way, who in ways if who in (GROUP, "c-1", "c-2")][:4] == [GROUP, "c-1", "c-2", GROUP]
    assert ways.count(("contact", "contact-7001")) == 1
    assert says("team.waiting_ready", n="2", title="<title 0>") in [sent[-1] for sent in story["sent"]]
    assert [who for way, who in ways if way == "address"] == ["c-3"]
    assert story["waited"] == [71, 72] and story["still"] == story["sending"] == story["ready"] == []
    assert [sent[2] for sent in story["sent"] if sent[-1] == says(
        "rooms.opened", link="https://chat.whatsapp.com/room0")] == ["c-1", "c-2"]
    assert not [fields for name, fields in story["heard"] if name.endswith("_failed")]
    assert story == doubles
