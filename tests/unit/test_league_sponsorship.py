"""``league.sponsorship``: a sponsor speaks for their own protégés, the code of a hero goes out once, and what
cannot be read opens nothing. Every hero, contact, room, link and company here is invented."""

from __future__ import annotations

import asyncio
import datetime as dt
import functools
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league import sponsorship as S
from cogno_praxis.league.book import debt_account, hero_account
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import BadgeKind, hero_code, make_badge_code, make_hero_code, make_title_code
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import Sent
from cogno_praxis.league.registry import hero_seal
from cogno_praxis.league.site_lines import SponsorCodeConfig
from cogno_praxis.league.sponsor import make_sponsor_code
from cogno_praxis.league.sponsorship import HeroSend, SponsorAction, SponsorCommand, send_hero_code_once
from cogno_praxis.league.texts import PackRefused
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_sponsor import (
    CONFIG,
    ECONOMY,
    ECONOMY_DEFAULTS,
    HERO,
    NOW,
    OTHER,
    ROOT,
    SCOPE,
    SPONSOR,
    Configs,
    World,
    config,
    contact_of,
    course_room,
    family,
    loan,
    member,
)

A = SponsorAction
CODES = SponsorCodeConfig(enabled=True, ttl_days=20, max_open=2)
#: The code of :data:`HERO` as everybody has it since the first one went out.
HERO_BADGE = "BRASAO-2005GK20000BZZR00000001AA0"
TODAY = NOW.date()


async def ask(world, action, hero=None, who=SPONSOR, *, text="a message", seal="", code="", ports=None, **more):
    given = {"scope": SCOPE, "channel": "telegram", "contact": contact_of(who), "config": CONFIG,
             "command": lambda said: None if action is None else SponsorCommand(action, hero, seal, code),
             "ports": ports or world.ports, "now": NOW, "language": "en", "codes": CODES, **more}
    return await S.reply(text, **given)


async def send(world, hero=HERO, **more):
    given = {"scope": SCOPE, "hero": hero, "config": CONFIG, "now": NOW, "language": "en", **more}
    return await send_hero_code_once(given.pop("ports", world.ports), **given)


def line(hero=HERO, **more) -> Sent:
    return Sent(**{"scope": SCOPE, "channel": "telegram", "kind": "heroi", "day": "2031-03-12",
                   "contact": contact_of(hero), "ref": str(hero), "ok": True, "sent_at": NOW.isoformat(), **more})


CODE_SAID = says("hero.code", code=make_hero_code(hero=HERO, number=0))
NOTHING = says("sponsor.no_effect")


# ── what a company configured, and what a message brings ─────────────────────────────────────────────

@pytest.mark.parametrize("block,root,capped,floor", [
    (None, None, True, 1), ({}, None, True, 1), ({"root": "7"}, None, True, 1), ({"root": True}, None, True, 1),
    ({"root": 0}, None, True, 1), ({"root": 1 << 30}, None, True, 1),
    ({"root": (1 << 30) - 1}, (1 << 30) - 1, True, 1),
    ({"root": 1, "cap_by_sponsor_title": False, "min_hero_title": 0}, 1, False, 0),
    ({"cap_by_sponsor_title": 0, "min_hero_title": -1}, None, True, 1),
    ({"cap_by_sponsor_title": "no", "min_hero_title": True}, None, True, 1),
    ({"cap_by_sponsor_title": None, "min_hero_title": "3"}, None, True, 1), ({"min_hero_title": 3}, None, True, 3),
], ids=["none", "empty", "text", "bool", "zero", "too_high", "highest", "off", "falsy", "words", "null", "floor"])
def test_what_the_company_says_of_its_sponsors(block, root, capped, floor):
    data = {"sponsor": block}
    assert (S.root_hero(data), S.capped_by_title(data), S.min_hero_title(data)) == (root, capped, floor)


def test_a_configuration_that_is_not_one_has_no_root():
    assert S.root_hero(None) is S.root_hero([]) is None
    assert (S.capped_by_title(None), S.min_hero_title("x")) == (True, 1)


def test_the_code_of_a_hero_does_not_change():
    assert make_hero_code(hero=HERO, number=0) == HERO_BADGE


TITLE = make_title_code(hero=HERO, title=2, number=7)
RULE = make_badge_code(hero=HERO, kind=BadgeKind.RULE, value=9, number=3)


@pytest.mark.parametrize("text,hero", [
    (HERO_BADGE, HERO), (f"look: {HERO_BADGE.lower()}!", HERO), (f"{RULE} {TITLE} {HERO_BADGE}", HERO),
    (f"{HERO_BADGE} {make_hero_code(hero=OTHER, number=0)}", HERO), (TITLE, None), (RULE, None),
    (HERO_BADGE[:-1] + "9", None), ("BRASAO-", None), ("hello", None), (None, None), (7, None),
], ids=["alone", "lower", "after_others", "first_of_two", "title", "rule", "wrong", "cut", "words", "none",
        "number"])
def test_a_pasted_code_of_a_hero(text, hero):
    assert S.pasted_hero(text) == hero


async def test_whoever_pastes_the_code_of_a_hero_is_told_if_it_is_theirs():
    world = World(*family())
    assert await ask(world, None, who=HERO, text=HERO_BADGE) == says("hero.code_pasted")
    assert await ask(world, None, who=SPONSOR, text=HERO_BADGE) == says("hero.code_of_another")
    assert await ask(world, None, who=99, text=HERO_BADGE) == says("hero.code_of_another")
    assert [(h["action"], h["result"]) for h in world.words(S.SPONSORSHIP)] == [
        ("pasted", "own"), ("pasted", "another"), ("pasted", "another")]
    assert await ask(world, None, text="hello") is None
    off = config(sponsor={"enabled": False})
    assert await ask(world, None, text=HERO_BADGE, config=off) is None


# ── each command is behind its own switch ────────────────────────────────────────────────────────────

SWITCH = {A.COURSE_ROOMS: "sponsor", A.CONFIRM: "sponsor", A.APPEAR: "registry", A.LEAVE: "registry",
          A.CHECK: "registry", A.NEW_CODE: "codes", A.USE_CODE: "codes"}


@pytest.mark.parametrize("action", list(A), ids=lambda a: a.value)
async def test_a_command_is_behind_its_own_switch(action):
    for only in ("sponsor", "registry", "codes"):
        world = World(*family())
        answer = await ask(world, action, HERO, who=HERO, code="AFIL-0000-0000",
                           config=config(sponsor={"enabled": only == "sponsor"},
                                         registry={"enabled": only == "registry"}),
                           codes=replace(CODES, enabled=only == "codes"))
        assert (answer is not None) is (SWITCH[action] == only), only
        assert only == SWITCH[action] or not world.members.writes
    assert await ask(World(*family()), action, HERO, config={}, codes=None) is None
    truthy = {"sponsor": {"enabled": 1}, "registry": {"enabled": "yes"}}
    assert await ask(World(*family()), action, HERO, config=truthy, codes=replace(CODES, enabled=1)) is None


async def test_the_words_of_a_command_are_the_application_s():
    world, heard = World(*family()), []
    assert await ask(world, None, command=lambda text: heard.append(text), text="GO") is None
    assert heard == ["GO"]
    assert await S.reply(None, scope=SCOPE, channel="", contact="", config=CONFIG, ports=world.ports, now=NOW,
                         language="en", command=lambda text: SponsorCommand(A.LEAVE)) is None


@pytest.mark.parametrize("change,word", [({"scope": ""}, "scope_required"),
                                         ({"now": NOW.replace(tzinfo=None)}, "zone_required")])
async def test_a_company_and_a_zone_are_required(change, word):
    world = World(*family())
    with pytest.raises(LeagueDataError, match=word):
        await ask(world, A.LEAVE, **change)
    with pytest.raises(LeagueDataError, match=word):
        await send(world, **change)
    assert world.members.writes == world.sender.sent == []


def test_what_the_ports_ask_for():
    world = World()
    with pytest.raises(PackRefused):
        S.SponsorPorts(members=world.members, texts=marker_texts([S.TEXTS[0]]))
    with pytest.raises(LeagueDataError, match="economy_defaults_required"):
        replace(world.ports, economy_defaults=None)
    with pytest.raises(FrozenInstanceError):
        world.ports.sender = None
    assert repr(world.ports) == f"SponsorPorts(economy_defaults={ECONOMY_DEFAULTS!r}, repeat_unsure=False)"


def test_the_words_that_are_heard_do_not_change():
    assert (S.SPONSORSHIP, S.HERO_CODE_SENT, S.SPONSOR_NOTICE, S.SPONSOR_FAILED, S.BOOK_WRITE) == (
        "sponsorship", "hero_code_sent", "sponsor_notice", "sponsor_failed", "economy")
    assert [action.value for action in A] == [
        "course_rooms", "confirm", "appear", "leave", "check", "new_code", "use_code"]
    assert [sent.value for sent in HeroSend] == ["sent", "held", "no"]


def test_a_command_shows_no_code():
    with pytest.raises(FrozenInstanceError):
        SponsorCommand(A.LEAVE).hero = HERO
    empty = SponsorCommand(A.LEAVE)
    assert (empty.hero, empty.seal, empty.code) == (None, "", "")
    assert repr(SponsorCommand(A.USE_CODE, seal="ABCD1234", code="AFIL-0000-0001")) == \
        "SponsorCommand(action=<SponsorAction.USE_CODE: 'use_code'>, hero=None)"


def test_the_texts_it_asks_for():
    fields = {spec.key: spec.fields for spec in S.TEXTS if spec.fields}
    assert fields == {
        "rooms.course_rooms": ("rooms",), "hero.code": ("code",), "sponsor_code.new": ("code", "days"),
        "sponsor_code.limit": ("n", "list"), "registry.found": ("name", "title", "since", "seal"),
        "registry.listed": ("code", "name", "title", "github", "sponsor", "status"),
        "economy.loan_received": ("amount", "due", "pct")}
    assert {s.key for s in S.TEXTS if not s.editable} == {"hero.code_of_another", "team.registry_left"}
    assert {s.key for s in S.TEXTS if s.audience != "private"} == {"team.registry_left"}
    assert len(S.TEXTS) == 26


# ── the word of a sponsor ────────────────────────────────────────────────────────────────────────────

async def test_a_sponsor_confirms_their_protege_and_the_code_goes_out_once():
    world = World(*family(title=2, sponsor_confirmed=False))
    assert await ask(world, A.CONFIRM, HERO) == says("sponsor.confirmed")
    assert world.members.writes == [("confirm", SCOPE, HERO, SPONSOR, NOW.isoformat())]
    assert world.sender.sent == [(SCOPE, contact_of(HERO), CODE_SAID)]
    assert world.ledger.lines == [line()]
    assert await ask(world, A.CONFIRM, HERO) == NOTHING           # said once
    assert len(world.sender.sent) == len(world.members.writes) == 1
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["confirmed", "no_effect"]
    assert world.words(S.HERO_CODE_SENT) == [{"channel": "telegram", "outcome": "delivered"}]


@pytest.mark.parametrize("hero,who", [(None, SPONSOR), (4444, SPONSOR), (HERO, OTHER), (HERO, 99), (HERO, HERO),
                                      (HERO, ROOT)],
                         ids=["unreadable", "unknown", "of_another", "no_member", "themselves", "root"])
async def test_nobody_else_speaks_for_a_member_and_all_read_the_same(hero, who):
    world = World(*family(sponsor_confirmed=False), member(OTHER, sponsor=ROOT, sponsor_confirmed=True))
    assert await ask(world, A.CONFIRM, hero, who=who) == NOTHING
    assert world.members.writes == world.sender.sent == []
    assert world.words(S.SPONSORSHIP) == [
        {"channel": "telegram", "action": "confirm", "result": "no_effect", "n": 0}]


async def test_a_protege_above_the_sponsor_waits_for_them():
    world = World(*family(title=6, sponsor_confirmed=False))
    assert await ask(world, A.CONFIRM, HERO) == says("sponsor.title_capped")
    assert world.members.writes == []
    assert world.words(S.SPONSORSHIP)[0]["result"] == "title_capped"
    assert await ask(world, A.CONFIRM, HERO, config=config(sponsor={"cap_by_sponsor_title": False})) == \
        says("sponsor.confirmed")
    same = World(*family(title=5, sponsor_confirmed=False))
    assert await ask(same, A.CONFIRM, HERO) == says("sponsor.confirmed")


async def test_the_root_has_the_highest_title():
    world = World(*family())
    world.members.change(SPONSOR, title=6, sponsor_confirmed=False)
    assert await ask(world, A.CONFIRM, SPONSOR, who=ROOT) == says("sponsor.confirmed")


async def test_two_confirmations_at_once_count_once():
    world = World(*family(title=2, sponsor_confirmed=False))
    answers = await asyncio.gather(*(ask(world, A.CONFIRM, HERO) for _ in range(3)))
    assert sorted(answers) == sorted([says("sponsor.confirmed"), NOTHING, NOTHING])
    assert sorted(h["result"] for h in world.words(S.SPONSORSHIP)) == ["confirmed", "no_effect", "no_effect"]
    assert len(world.sender.sent) == len(world.members.writes) == 1


async def test_a_confirmation_from_above_reaches_who_was_waiting_for_it():
    below = member(OTHER, title=2, sponsor=HERO, sponsor_confirmed=True)
    world = World(*family(title=2, sponsor_confirmed=False), below)
    await ask(world, A.CONFIRM, HERO)
    assert [contact for _s, contact, _t in world.sender.sent] == [contact_of(HERO), contact_of(OTHER)]
    # With time between two sends the first goes, the next is held, and a member below it is not even read.
    third = member(OTHER + 1, title=2, sponsor=HERO, sponsor_confirmed=True)
    slow = World(*family(title=2, sponsor_confirmed=False), below, third)
    await ask(slow, A.CONFIRM, HERO, config=config(limits={"spacing_s": 60}))
    assert slow.words(S.HERO_CODE_SENT) == [{"channel": "telegram", "outcome": "delivered"},
                                            {"channel": "telegram", "outcome": "held"}]
    # And when the member's own is held, nobody below is tried.
    paused = World(*family(title=2, sponsor_confirmed=False), below)
    assert await ask(paused, A.CONFIRM, HERO, config=config(limits={"paused": True})) == says("sponsor.confirmed")
    assert [h["outcome"] for h in paused.words(S.HERO_CODE_SENT)] == ["held"]


async def test_the_descendants_that_cannot_be_read_get_nothing():
    world = World(*family(sponsor_confirmed=False))
    world.members.down = {"confirmed_proteges"}
    assert await ask(world, A.CONFIRM, HERO) == says("sponsor.confirmed")
    assert world.words(S.SPONSOR_FAILED) == [{"step": "proteges", "error": "ConnectionError"}]


async def test_a_number_that_seems_to_have_two_heroes_is_nobody():
    """The contact of the sponsor is on the row of another hero, and nobody can tell who writes."""
    world = World(*family(sponsor_confirmed=False))
    real = world.members.by_hero

    async def by_hero(scope, hero):
        found = await real(scope, hero)
        return replace(found, contact="contact-9") if hero == SPONSOR else found
    world.members.by_hero = by_hero
    for action in (A.CONFIRM, A.COURSE_ROOMS, A.APPEAR, A.LEAVE, A.NEW_CODE, A.USE_CODE):
        with pytest.raises(LeagueDataError, match="another"):
            await ask(world, action, HERO)
    assert world.members.writes == []


@pytest.mark.parametrize("change", [{"scope": "scope-2"}, {"hero": OTHER}, {"contact": "contact-9"}],
                         ids=["company", "hero", "contact"])
async def test_a_store_that_answers_with_somebody_else_is_refused(change):
    world = World(*family(sponsor_confirmed=False))

    async def by_contact(scope, contact):
        return replace(world.members.of(SPONSOR), **change)
    world.members.by_contact = by_contact
    with pytest.raises(LeagueDataError, match="another"):
        await ask(world, A.CONFIRM, HERO)


@pytest.mark.parametrize("change", [{"hero": SPONSOR}, {"scope": "scope-2"}], ids=["hero", "company"])
async def test_a_code_that_brings_somebody_else_is_refused(change):
    world = World(*family(title=2, public=True))

    async def by_hero(scope, hero):
        return replace(world.members.of(hero), **change)
    world.members.by_hero = by_hero
    with pytest.raises(LeagueDataError, match="another"):
        await ask(world, A.CHECK, HERO)
    assert await send(world) is HeroSend.NO and world.sender.sent == []


async def test_nobody_has_to_listen():
    world = World(*family(sponsor_confirmed=False), events=None)
    world.members.down = {"confirmed_proteges"}
    assert await ask(world, A.CONFIRM, HERO) == says("sponsor.confirmed") and world.heard == []


async def test_nobody_reaches_another_company():
    there = [replace(m, scope="scope-2") for m in family(sponsor_confirmed=False)]
    world = World(*there)
    assert await ask(world, A.CONFIRM, HERO) == NOTHING
    assert await ask(world, A.COURSE_ROOMS) is await ask(world, A.APPEAR) is None
    assert await ask(world, A.CHECK, HERO) == says("registry.not_found")
    assert await send(world) is HeroSend.NO
    assert world.members.writes == world.sender.sent == []
    assert await ask(world, A.CONFIRM, HERO, scope="scope-2") == says("sponsor.confirmed")


@pytest.mark.parametrize("who", ["", "   ", None], ids=["empty", "blank", "none"])
async def test_somebody_who_is_not_identified_is_nobody(who):
    world = World(*family(), member(OTHER, contact=who or ""))
    assert await ask(world, A.CONFIRM, HERO, contact=who) == NOTHING
    assert await ask(world, A.NEW_CODE, contact=who) is None
    assert world.members.writes == []


# ── the loan that comes with it ──────────────────────────────────────────────────────────────────────

LENDS = config(economy=ECONOMY)
LENT = says("economy.loan_received", amount="60", due="2031-03-23", pct="35")


async def balances(world, hero):
    book = world.economy.ledger(SCOPE)
    return await book.balance(hero_account(hero)), await book.balance(debt_account(hero))


async def test_the_word_of_a_sponsor_lends_and_the_protege_reads_the_terms():
    world = World(*family(sponsor_confirmed=False))
    await world.economy.give(SPONSOR, 100)
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == says("sponsor.confirmed")
    assert (await balances(world, SPONSOR), await balances(world, HERO)) == ((40, 0), (60, 75))
    kept = world.members.of().loan
    assert (kept.scope, kept.hero, kept.sponsor, kept.opened_on) == (SCOPE, HERO, SPONSOR, "2031-03-12")
    assert (kept.terms.principal, kept.terms.owed, kept.terms.due_on) == (60, 75, dt.date(2031, 3, 23))
    assert world.told(HERO) == [LENT]
    assert world.economy.locked == [(SCOPE, SPONSOR)]
    assert world.words(S.SPONSOR_NOTICE) == [{"what": "loan", "outcome": "delivered"}]
    assert world.words(S.BOOK_WRITE) == [{"action": "emprestar", "result": "ok", "n": 1}]
    # Said again: nothing moves, and nobody is told twice.
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == NOTHING
    assert await balances(world, SPONSOR) == (40, 0) and world.told(HERO) == [LENT]
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["confirmed", "confirmed"]
    assert world.words(S.SPONSOR_FAILED) == []


async def test_a_sponsor_who_may_not_lend_yet_says_it_again_later():
    world = World(*family(sponsor_confirmed=False))
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == says("economy.agreed_without_loan")
    assert world.members.of().sponsor_confirmed and world.members.of().loan is None and world.told(HERO) == []
    await world.economy.give(SPONSOR, 60)
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == NOTHING
    assert world.told(HERO) == [LENT] and await balances(world, SPONSOR) == (0, 0)


@pytest.mark.parametrize("due", [TODAY + dt.timedelta(1), TODAY - dt.timedelta(1), None],
                         ids=["on_track", "overdue", "no_terms"])
async def test_a_sponsor_who_owes_lends_nothing(due):
    world = World(*family(sponsor_confirmed=False))
    if due is not None:
        world.members.change(SPONSOR, loan=loan(due, hero=SPONSOR, sponsor=ROOT))
    await world.economy.give(SPONSOR, 500)
    await world.economy.owe(SPONSOR, 1)
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == says("economy.agreed_without_loan")
    assert await balances(world, HERO) == (0, 0)


@pytest.mark.parametrize("who", [OTHER, 99, HERO, ROOT], ids=["a_member", "no_member", "themselves", "root"])
async def test_nobody_lends_to_the_protege_of_another(who):
    """The protégé is confirmed already, so only whose they are keeps the tokens where they are."""
    world = World(*family(), member(OTHER, title=6, sponsor=ROOT, sponsor_confirmed=True))
    for hero in (OTHER, HERO, ROOT):
        await world.economy.give(hero, 500)
    assert await ask(world, A.CONFIRM, HERO, who=who, config=LENDS) == NOTHING
    assert await balances(world, HERO) == (500, 0) and world.members.of().loan is None
    assert world.sender.sent == world.members.writes == world.economy.locked == []


async def test_a_title_too_low_lends_nothing_and_the_root_lends_at_any():
    low = config(economy={**ECONOMY, "min_title": 6})
    world = World(*family(sponsor_confirmed=False))
    await world.economy.give(SPONSOR, 500)
    await world.economy.give(ROOT, 500)
    assert await ask(world, A.CONFIRM, HERO, config=low) == says("economy.agreed_without_loan")
    world.members.change(SPONSOR, sponsor_confirmed=False)
    assert await ask(world, A.CONFIRM, SPONSOR, who=ROOT, config=low) == says("sponsor.confirmed")
    assert await balances(world, SPONSOR) == (560, 75)


@pytest.mark.parametrize("account", [hero_account(SPONSOR), debt_account(SPONSOR)], ids=["balance", "debt"])
@pytest.mark.parametrize("wrong", [None, True, -1, "500", 9.0, ConnectionError("x")],
                         ids=["none", "bool", "below", "text", "float", "down"])
async def test_a_book_that_cannot_be_read_lends_nothing_and_undoes_nothing(account, wrong):
    world = World(*family(sponsor_confirmed=False))
    await world.economy.give(SPONSOR, 500)
    world.economy.wrong[account] = wrong
    assert await ask(world, A.CONFIRM, HERO, config=LENDS) == says("sponsor.confirmed")
    assert world.members.of().sponsor_confirmed and world.members.of().loan is None
    assert await balances(world, HERO) == (0, 0) and world.told(HERO) == []
    assert [h["step"] for h in world.words(S.SPONSOR_FAILED)] == ["loan"]


async def test_two_words_at_once_lend_once():
    world = World(*family())
    await world.economy.give(SPONSOR, 500)
    await asyncio.gather(*(ask(world, A.CONFIRM, HERO, config=LENDS) for _ in range(3)))
    assert await balances(world, HERO) == (60, 75) and world.told(HERO) == [LENT]


@pytest.mark.parametrize("setup", ["no_port", "off", "broken"])
async def test_without_an_economy_the_word_is_only_that(setup):
    world = World(*family(sponsor_confirmed=False), **({"economy": None} if setup == "no_port" else {}))
    await world.economy.give(SPONSOR, 500)
    block = {"no_port": ECONOMY, "off": {**ECONOMY, "enabled": 1}, "broken": {**ECONOMY, "catalog": "?"}}[setup]
    assert await ask(world, A.CONFIRM, HERO, config=config(economy=block)) == says("sponsor.confirmed")
    assert await ask(world, A.CONFIRM, HERO, config=config(economy=block)) == NOTHING
    assert await balances(world, HERO) == (0, 0)
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["confirmed", "no_effect"]


async def test_a_loan_nobody_can_be_told_of_stands():
    for change in ("sender", "contact", "text", "refused"):
        world = World(*family(sponsor_confirmed=False), answers=(Delivery.REFUSED,))
        ports = world.ports
        if change == "sender":
            ports = replace(ports, sender=None)
        elif change == "contact":
            world.members.change(contact="")
        elif change == "text":
            ports = replace(ports, texts=_Texts(ports.texts, "economy.loan_received"))
        await world.economy.give(SPONSOR, 500)
        assert await ask(world, A.CONFIRM, HERO, config=LENDS, ports=ports) == says("sponsor.confirmed"), change
        assert await balances(world, HERO) == (60, 75)
        assert [h["outcome"] for h in world.words(S.SPONSOR_NOTICE)] == (["refused"] if change == "refused" else [])
        assert [h["step"] for h in world.words(S.SPONSOR_FAILED)] == (["loan_notice"] if change == "text" else [])


class _Texts:
    """The texts of a company, of which one cannot be read."""

    def __init__(self, texts, broken):
        self.texts, self.broken, self.require, self.words = texts, broken, texts.require, texts.words

    async def render(self, scope, key, language, /, **fields):
        if key == self.broken:
            raise ConnectionError("x")
        return await self.texts.render(scope, key, language, **fields)


# ── the code of a hero ───────────────────────────────────────────────────────────────────────────────

async def test_two_processes_send_the_code_once():
    world = World(*family(title=2))
    done = await asyncio.gather(*(send(world) for _ in range(4)))
    assert sorted(d.value for d in done) == ["no", "no", "no", "sent"]
    assert world.sender.sent == [(SCOPE, contact_of(HERO), CODE_SAID)] and world.ledger.lines == [line()]
    assert await send(world, now=NOW + dt.timedelta(days=40)) is HeroSend.NO


@pytest.mark.parametrize("change,config_,hero", [
    ({"title": 1}, CONFIG, HERO), ({"sponsor_confirmed": False}, CONFIG, HERO),
    ({"state": "blocked"}, CONFIG, HERO), ({"contact": ""}, CONFIG, HERO),
    ({"sponsor": None}, CONFIG, HERO), ({}, CONFIG, 4444), ({}, CONFIG, ROOT),
    ({}, config(sponsor={"root": None}), HERO), ({}, config(sponsor={"enabled": "true"}), HERO),
], ids=["title", "unconfirmed", "blocked", "contact", "no_sponsor", "unknown", "root", "no_root", "off"])
async def test_who_gets_no_code(change, config_, hero):
    world = World(*family(**{"title": 2, **change}))
    assert await send(world, hero, config=config_) is HeroSend.NO
    assert world.sender.sent == world.ledger.lines == world.heard == []


async def test_without_a_ledger_or_a_channel_nothing_is_even_read():
    for missing in ("ledger", "sender"):
        world = World(*family(title=2), **{missing: None})
        world.members.down = {"by_hero"}
        assert await send(world) is HeroSend.NO and world.heard == []


@pytest.mark.parametrize("limits,lines,held", [
    ({"paused": True}, [], True), ({"per_day": 1}, [{"ref": "x"}], True),
    ({"per_day": 1}, [{"ref": "x", "ok": False}], False),
    ({"per_day": 1}, [{"ref": "x", "day": "2031-03-11"}], False),
    ({"spacing_s": 60}, [{"ref": "x", "sent_at": (NOW - dt.timedelta(seconds=59)).isoformat()}], True),
    ({"spacing_s": 60}, [{"ref": "x", "sent_at": (NOW - dt.timedelta(seconds=60)).isoformat()}], False),
    ({"spacing_s": 60}, [{"ref": "x", "sent_at": "2031-03-13T01:29:30Z"}], True),
    ({"spacing_s": 60}, [{"ref": "x", "sent_at": "2031-03-13T01:29:00Z"}], False),
    ({"spacing_s": 60}, [{"ref": "x", "sent_at": "2031-03-12T22:29:30"}], True),
], ids=["paused", "limit", "one_that_failed", "yesterday", "too_soon", "soon_enough", "utc",
        "utc_soon_enough", "no_zone"])
async def test_the_pause_and_the_limits_hold_the_code(limits, lines, held):
    world = World(*family(title=2))
    world.ledger.lines = before = [line(**fields) for fields in lines]
    assert await send(world, config=config(limits=limits)) is (HeroSend.HELD if held else HeroSend.SENT)
    assert (world.ledger.lines == before) is held and len(world.sender.sent) == (not held)
    assert world.words(S.HERO_CODE_SENT)[0]["outcome"] == ("held" if held else "delivered")


@pytest.mark.parametrize("count,last", [
    (None, None), ("0", None), (True, "2031-03-11T10:00:00-03:00"), (-1, None), (1, None), (0, "soon"), (0, "")],
    ids=["none", "text", "bool", "below", "no_last", "not_a_time", "empty"])
async def test_a_ledger_that_cannot_be_read_sends_nothing(count, last):
    world = World(*family(title=2))

    async def count_day(scope, day):
        return count

    async def last_at(scope):
        return last
    world.ledger.count_day, world.ledger.last_at = count_day, last_at
    assert await send(world) is HeroSend.NO
    assert world.sender.sent == [] and world.words(S.SPONSOR_FAILED)[0]["step"] == "hero_code"


@pytest.mark.parametrize("call", ["by_hero", "ref_sent", "count_day", "last_at", "reserve"])
async def test_a_store_that_is_down_sends_nothing_and_raises_nothing(call):
    world = World(*family(title=2))
    world.members.down = world.ledger.down = {call}
    assert await send(world) is HeroSend.NO
    assert world.sender.sent == []
    assert world.words(S.SPONSOR_FAILED) == [{"step": "hero_code", "error": "ConnectionError"}]
    assert "secret" not in repr(world.heard) and str(HERO) not in repr(world.heard)


async def test_a_chain_that_cannot_be_read_makes_nobody_a_hero():
    world = World(*family(title=2))
    world.members.down = {"chain"}
    assert await send(world) is HeroSend.NO and world.sender.sent == []
    assert world.heard == [("chain_unreadable", {"scope": SCOPE, "error": "ConnectionError"})]


async def test_a_refusal_is_tried_again_and_leaves_a_line():
    world = World(*family(title=2), answers=(Delivery.REFUSED, Delivery.DELIVERED))
    assert await send(world) is HeroSend.SENT
    assert world.ledger.lines == [line(ref=f"{HERO}|refused", ok=False)]
    assert await send(world) is HeroSend.SENT
    assert world.ledger.lines == [line(ref=f"{HERO}|refused", ok=False), line()]
    assert [h["outcome"] for h in world.words(S.HERO_CODE_SENT)] == ["refused", "delivered"]


@pytest.mark.parametrize("answer", [Delivery.UNSURE, TimeoutError("x"), True, None],
                         ids=["unsure", "raised", "a_bool", "nothing"])
async def test_an_answer_that_was_lost_is_not_sent_again(answer):
    world = World(*family(title=2), answers=(answer, Delivery.DELIVERED))
    assert await send(world) is HeroSend.SENT
    assert world.ledger.lines == [line(ok=False)]
    assert await send(world) is HeroSend.NO and len(world.sender.sent) == 1
    # Unless the application prefers that it may arrive twice.
    for option, times in ((True, 2), (1, 1)):
        again = World(*family(title=2), answers=(answer, Delivery.DELIVERED), repeat_unsure=option)
        await send(again)
        await send(again)
        assert len(again.sender.sent) == times


@pytest.mark.parametrize("answer,call", [(Delivery.DELIVERED, "confirm"), (Delivery.REFUSED, "record"),
                                         (Delivery.REFUSED, "release")])
async def test_a_ledger_that_fails_after_the_send_repeats_nothing(answer, call):
    world = World(*family(title=2), answers=(answer,))
    world.ledger.down = {call}
    assert await send(world) is HeroSend.SENT
    world.ledger.down = set()
    assert await send(world) is HeroSend.NO and len(world.sender.sent) == 1
    assert world.words(S.SPONSOR_FAILED) == [{"step": "ledger", "error": "ConnectionError"}]


async def test_a_member_without_a_channel_is_booked_under_a_dash():
    world = World(*family(title=2, channel=""))
    assert await send(world) is HeroSend.SENT
    assert world.ledger.lines == [line(channel="-")]


async def test_the_code_is_said_in_the_language_that_was_asked_for():
    world = World(*family(title=2))
    await send(world, language="pt-BR")
    assert world.told(HERO) == [says("hero.code", _in="pt", code=HERO_BADGE)]


async def test_what_was_held_goes_out_another_day():
    below = [member(OTHER + n, title=2, sponsor=SPONSOR, sponsor_confirmed=True) for n in range(3)]
    world = World(*family(title=2), *below, member(66, title=2, sponsor=SPONSOR))
    data = config(limits={"per_day": 2})
    later = functools.partial(S.resend_hero_codes, ports=world.ports, config=Configs(data), language="en")
    assert await later(SCOPE, now=lambda: NOW) == 2       # SPONSOR has title 5 and is a hero too
    assert await later(SCOPE, now=lambda: NOW) == 0
    assert [h["outcome"] for h in world.words(S.HERO_CODE_SENT)] == ["delivered", "delivered", "held", "held"]
    assert await later(SCOPE, now=lambda: NOW + dt.timedelta(days=1)) == 2
    assert await later(SCOPE, now=lambda: NOW + dt.timedelta(days=2)) == 1
    assert sorted(contact for _s, contact, _t in world.sender.sent) == sorted(
        contact_of(h) for h in (SPONSOR, HERO, OTHER, OTHER + 1, OTHER + 2))


@pytest.mark.parametrize("data", [None, {}, config(sponsor={"enabled": False}), config(sponsor={"root": None})],
                         ids=["no_config", "empty", "off", "no_root"])
async def test_a_company_without_sponsors_resends_nothing(data):
    world = World(*family(title=2))
    world.members.down = {"confirmed_proteges"}
    assert await S.resend_hero_codes(SCOPE, ports=world.ports, config=Configs(data), now=lambda: NOW,
                                     language="en") == 0
    assert world.heard == []


async def test_a_pass_that_cannot_read_who_to_send_to_sends_nothing():
    world = World(*family(title=2))
    world.members.down = {"confirmed_proteges"}
    assert await S.resend_hero_codes(SCOPE, ports=world.ports, config=Configs(CONFIG), now=lambda: NOW,
                                     language="en") == 0
    assert world.words(S.SPONSOR_FAILED) == [{"step": "proteges", "error": "ConnectionError"}]


async def test_a_pass_is_over_one_company():
    world = World(*family(title=2))

    class Wrong(Configs):
        async def read(self, scope):
            return replace(await super().read(scope), scope="scope-2")
    with pytest.raises(LeagueDataError, match="another"):
        await S.resend_hero_codes(SCOPE, ports=world.ports, config=Wrong(CONFIG), now=lambda: NOW, language="en")
    with pytest.raises(LeagueDataError, match="scope_required"):
        await S.resend_hero_codes("", ports=world.ports, config=Configs(CONFIG), now=lambda: NOW, language="en")


# ── the rooms of the courses ─────────────────────────────────────────────────────────────────────────

ROOMS = (course_room("Knots", "https://t.me/+knots"), course_room("Kites", "https://t.me/+kites"),
         course_room("No link", ""), course_room("Closed", "https://t.me/+c", state="cheia"),
         course_room("Title", "https://t.me/+t", kind="sala"),
         course_room("Far", "https://t.me/+f", channel="whatsapp"))


async def test_a_member_whose_sponsors_reach_the_root_reads_the_open_rooms():
    world = World(*family(title=2), rooms=ROOMS)
    assert await ask(world, A.COURSE_ROOMS, who=HERO) == says(
        "rooms.course_rooms", rooms="Knots: https://t.me/+knots\nKites: https://t.me/+kites")
    assert world.told(HERO) == [CODE_SAID]                 # and the code that had not gone out does
    assert world.words(S.SPONSORSHIP) == [
        {"channel": "telegram", "action": "course_rooms", "result": "given", "n": 2}]
    assert await ask(world, A.COURSE_ROOMS, who=99) is None


async def test_the_room_of_another_company_is_never_given():
    class Leaky:
        async def list(self, scope, **which):
            return [course_room("Theirs", "https://t.me/+theirs", scope="scope-2")]
    world = World(*family(), rooms=ROOMS)
    none = says("rooms.course_rooms_none")
    assert await ask(world, A.COURSE_ROOMS, who=HERO, ports=replace(world.ports, rooms=Leaky())) == none
    assert await ask(world, A.COURSE_ROOMS, who=HERO, ports=replace(world.ports, rooms=None)) == none
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["none", "none"]


@pytest.mark.parametrize("change,config_", [
    ({"sponsor_confirmed": False}, CONFIG), ({"sponsor": None}, CONFIG), ({"sponsor": HERO}, CONFIG),
    ({"state": "blocked"}, CONFIG), ({}, config(sponsor={"root": None})),
], ids=["unconfirmed", "no_sponsor", "circle", "blocked", "no_root"])
async def test_no_other_member_reads_a_room(change, config_):
    world = World(*family(**change), rooms=ROOMS)
    assert await ask(world, A.COURSE_ROOMS, who=HERO, config=config_) == says("sponsor.special_access")
    assert world.rooms.asked == world.sender.sent == []
    assert world.words(S.SPONSORSHIP)[0]["result"] == "special"


async def test_a_chain_that_cannot_be_read_gives_no_room():
    world = World(*family(), rooms=ROOMS)
    world.members.down = {"chain"}
    assert await ask(world, A.COURSE_ROOMS, who=HERO) == says("sponsor.special_access")
    assert world.rooms.asked == [] and world.heard[0][0] == "chain_unreadable"


async def test_a_band_without_a_room_reads_why():
    world = World(*family(age_band=2), rooms=ROOMS)
    assert await ask(world, A.COURSE_ROOMS, who=HERO) == says("entry.band_without_room")
    assert world.rooms.asked == [] and world.words(S.SPONSORSHIP)[0]["result"] == "band"


# ── the public registry ──────────────────────────────────────────────────────────────────────────────

def listed(**more) -> dict:
    return says("registry.listed", **{
        "code": hero_code(HERO), "name": "Ana", "title": "<registry_title 2>", "github": "<filler none>",
        "sponsor": "<filler no_sponsor>", "status": "<status hero>", **more})


async def test_a_member_goes_into_the_registry_and_reads_what_it_says():
    world = World(*family(title=2, name="Ana 7"))
    assert await ask(world, A.APPEAR, who=HERO) == listed(name="")
    assert world.members.writes == [("public", SCOPE, HERO, True, "", NOW.isoformat())]
    world.members.change(name="Ana", github="ana-example")
    world.members.change(SPONSOR, public=True)
    assert await ask(world, A.APPEAR, who=HERO) == listed(github="ana-example", sponsor=hero_code(SPONSOR))
    assert world.members.of().public_name == "Ana"
    assert world.words(S.SPONSORSHIP)[0] == {"channel": "telegram", "action": "appear", "result": "listed", "n": 0}
    assert await ask(world, A.APPEAR, who=99) is None


@pytest.mark.parametrize("hero,sponsor,shown", [
    ({"sponsor_confirmed": False}, {}, False), ({"sponsor": None}, {}, False), ({}, {"public": False}, False),
    ({}, {"state": "blocked"}, False), ({}, {"age_band": 2}, False), ({}, {}, True), ({"sponsor": 4444}, {}, False),
], ids=["unconfirmed", "nobody", "not_listed", "blocked", "minor", "listed", "unknown"])
async def test_a_sponsor_is_only_shown_as_the_file_does(hero, sponsor, shown):
    world = World(*family(title=2, **hero))
    world.members.change(SPONSOR, **{"public": True, **sponsor})
    answer = await ask(world, A.APPEAR, who=HERO)
    assert (f"sponsor={hero_code(SPONSOR)}" in answer) is shown


async def test_a_student_and_the_root_read_what_they_are():
    world = World(*family(title=1))
    assert await ask(world, A.APPEAR, who=HERO) == listed(title="<registry_title 1>", status="<status student>")
    world.members.change(ROOT, sponsor=SPONSOR, sponsor_confirmed=True)       # whatever is stored for it
    world.members.change(SPONSOR, public=True)
    assert await ask(world, A.APPEAR, who=ROOT) == listed(code=hero_code(ROOT), title="<registry_title 6>")
    for unknown in (9, -1):
        world.members.change(title=unknown)
        assert "<registry_title 0>" in await ask(world, A.APPEAR, who=HERO)


@pytest.mark.parametrize("change", [{"age_band": 0}, {"age_band": 1}, {"age_band": 2}, {"state": "blocked"}],
                         ids=["unknown", "child", "teen", "blocked"])
async def test_who_may_not_be_listed_is_not_told_why(change):
    world = World(*family(**change))
    assert await ask(world, A.APPEAR, who=HERO) == says("registry.not_listed")
    assert world.members.writes == [] and world.words(S.SPONSORSHIP)[0]["result"] == "refused"


LEFT = says("registry.removed")


async def test_leaving_is_at_once_and_the_team_hears_it_once():
    world = World(*family(public=True, public_name="Ana", github="ana-example"))
    assert await ask(world, A.LEAVE, who=HERO) == LEFT
    now = world.members.of()
    assert (now.public, now.github, now.public_name) == (False, "", "Ana")
    assert world.sender.sent == [(SCOPE, "team-1", says("team.registry_left"))]
    assert world.ledger.lines == [line(kind="aviso_dono", contact="team-1", ref=f"herois_sair|{HERO}")]
    assert world.words(S.SPONSOR_NOTICE) == [{"what": "registry_left", "outcome": "delivered"}]
    world.members.change(public=True)
    assert await ask(world, A.LEAVE, who=HERO) == LEFT and len(world.sender.sent) == 1
    assert world.words(S.SPONSORSHIP)[0] == {"channel": "telegram", "action": "leave", "result": "left", "n": 0}


async def test_anybody_who_leaves_reads_the_same():
    world = World(*family(public=False))
    assert await ask(world, A.LEAVE, who=99) == LEFT and world.members.writes == []
    assert await ask(world, A.LEAVE, who=HERO) == LEFT and not world.members.of().public
    assert world.sender.sent == []


@pytest.mark.parametrize("change", [
    {"owner_alert": {}}, {"owner_alert": {"contact_id": None}}, {"owner_alert": "team-1"}, {"ledger": None},
    {"sender": None}], ids=["nobody", "null", "text", "no_ledger", "no_channel"])
async def test_a_team_that_cannot_be_told_changes_nothing(change):
    ports = {k: v for k, v in change.items() if k != "owner_alert"}
    world = World(*family(public=True), **ports)
    data = {**CONFIG, **{k: v for k, v in change.items() if k == "owner_alert"}}
    assert await ask(world, A.LEAVE, who=HERO, config=data) == LEFT
    assert not world.members.of().public and world.sender.sent == [] and world.words(S.SPONSOR_NOTICE) == []


async def test_a_notice_to_the_team_that_was_refused_is_tried_the_next_time():
    world = World(*family(public=True), answers=(Delivery.REFUSED, Delivery.UNSURE, Delivery.DELIVERED))
    for sent in (1, 2, 2):
        world.members.change(public=True)
        assert await ask(world, A.LEAVE, who=HERO) == LEFT and len(world.sender.sent) == sent
    assert [h["outcome"] for h in world.words(S.SPONSOR_NOTICE)] == ["refused", "unsure"]


SEAL = "HY5RVGPT"      # what a website already has for this hero, day and key


def shown(**more) -> str:
    return says("registry.found", **{"name": "Ana", "title": "<registry_title 2>", "since": "2031-01-25",
                                     "seal": SEAL, **more})


async def test_a_hero_of_the_registry_is_shown_with_the_seal():
    world = World(*family(title=2, public=True, public_name="Ana", name="Ana Maria"))
    assert hero_seal(f"key of {SCOPE}".encode(), HERO, dt.date(2031, 1, 20)) == SEAL
    assert await ask(world, A.CHECK, HERO, who=99) == shown()
    assert await ask(world, A.CHECK, HERO, seal=SEAL.lower()) == shown() + "\n" + says("registry.seal_ok")
    assert await ask(world, A.CHECK, HERO, seal="HY5RVGP0") == shown() + "\n" + says("registry.seal_bad")
    assert await ask(world, A.CHECK, HERO, seal="HY5RVGP\u212a") == shown() + "\n" + says("registry.seal_bad")
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["found", "seal_ok", "seal_bad", "seal_bad"]
    world.members.change(certificate_day=None)                    # sealed on the day they came in
    assert await ask(world, A.CHECK, HERO) == shown(
        seal=hero_seal(f"key of {SCOPE}".encode(), HERO, dt.date(2031, 1, 25)))


@pytest.mark.parametrize("change", [
    {"public": False}, {"title": 1}, {"sponsor_confirmed": False}, {"state": "blocked"}, {"age_band": 2},
    {"age_band": 0}, {"created_at": None}, {"created_at": "long ago"}, {"scope": "scope-2"},
], ids=["not_listed", "student", "unconfirmed", "blocked", "minor", "no_age", "no_day", "not_a_day", "company"])
async def test_every_other_code_has_the_same_answer(change):
    world = World(*family(**{"title": 2, "public": True, **change}))
    assert await ask(world, A.CHECK, HERO, seal=SEAL) == says("registry.not_found")
    assert await ask(world, A.CHECK, None) == await ask(world, A.CHECK, 4444) == says("registry.not_found")
    assert {h["result"] for h in world.words(S.SPONSORSHIP)} == {"not_found"}


@pytest.mark.parametrize("key", [None, lambda scope: None, lambda scope: b""], ids=["none", "no_answer", "empty"])
async def test_without_the_key_nobody_is_confirmed(key):
    world = World(*family(title=2, public=True), seal_key=key)
    assert await ask(world, A.CHECK, HERO) == says("registry.not_found")
    assert [h["result"] for h in world.words(S.SPONSORSHIP)] == ["not_found"]


async def test_a_chain_that_cannot_be_read_confirms_nobody():
    world = World(*family(title=2, public=True))
    world.members.down = {"chain"}
    assert await ask(world, A.CHECK, HERO) == says("registry.not_found")


# ── the invitation codes ─────────────────────────────────────────────────────────────────────────────

async def test_a_member_draws_a_code_and_at_the_limit_reads_the_open_ones():
    world = World(*family())
    for _ in range(2):
        answer = await ask(world, A.NEW_CODE)
        code = sorted(world.members.codes)[-1][1] if len(world.members.codes) == 1 else None
        assert code is None or answer == says("sponsor_code.new", code=code, days="20")
    held = sorted(code for _scope, code in world.members.codes)
    assert await ask(world, A.NEW_CODE) == says("sponsor_code.limit", n="2", list=", ".join(held))
    assert [fields["outcome"] for word, fields in world.heard if word == "sponsor_code"] == [
        "generated", "generated", "limit"]
    assert await ask(world, A.NEW_CODE, who=99) is None
    young = World(*family(age_band=2))
    assert await ask(young, A.NEW_CODE, who=HERO) == says("sponsor_code.not_allowed") and young.members.codes == {}


async def test_a_code_is_used_once_by_one_person_in_one_company():
    code = make_sponsor_code(77)
    new = [member(hero, sponsor=None, sponsor_set=False) for hero in (OTHER, OTHER + 1)]
    world = World(*family(), *new, *(replace(m, scope="scope-2") for m in new))
    world.members.codes[(SCOPE, code)] = {"sponsor": SPONSOR, "at": NOW.isoformat()}
    there = says("sponsor_code.not_found")
    assert await ask(world, A.USE_CODE, code=code, who=OTHER, scope="scope-2") == there
    answers = await asyncio.gather(*(ask(world, A.USE_CODE, code=code, who=hero) for hero in (OTHER, OTHER + 1)))
    assert sorted(answers) == sorted([says("sponsor_code.linked"), there])
    linked = [m.hero for m in world.members.rows.values() if m.sponsor == SPONSOR and m.hero != HERO]
    assert len(linked) == 1 and world.members.codes[(SCOPE, code)]["used_by"] == linked[0]
    assert not world.members.of(linked[0]).sponsor_confirmed             # the sponsor has still to say so
    assert await ask(world, A.USE_CODE, code=code, who=linked[0]) == says("sponsor_code.already")
    assert await ask(world, A.USE_CODE, code=code, who=99) is None
    assert [fields["outcome"] for word, fields in world.heard if word == "sponsor_code"][-1] == "already"


async def test_a_code_past_its_days_links_nobody():
    code = make_sponsor_code(78)
    world = World(*family(), member(OTHER, sponsor=None, sponsor_set=False))
    world.members.codes[(SCOPE, code)] = {"sponsor": SPONSOR, "at": (NOW - dt.timedelta(days=20)).isoformat()}
    assert await ask(world, A.USE_CODE, code=code, who=OTHER) == says("sponsor_code.not_found")
    assert await ask(world, A.USE_CODE, code="", who=OTHER) == says("sponsor_code.not_found")
    assert world.members.writes == []


async def test_nothing_that_is_heard_names_anybody():
    world = World(*family(title=2, public=True, sponsor_confirmed=False), rooms=ROOMS)
    await world.economy.give(SPONSOR, 500)
    for action, who in ((A.CONFIRM, SPONSOR), (A.COURSE_ROOMS, HERO), (A.CHECK, HERO), (A.LEAVE, HERO),
                        (A.APPEAR, HERO), (A.NEW_CODE, HERO)):
        assert await ask(world, action, HERO, who=who, config=LENDS)
    told = repr(world.heard)
    for private in (str(HERO), str(SPONSOR), hero_code(HERO), HERO_BADGE, "Ana", "contact-", "t.me", "AFIL-"):
        assert private not in told
