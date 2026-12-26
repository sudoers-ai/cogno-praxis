"""``league.promotion_chat``: a title is granted once, by the one who may, and only while everything it asks for
holds. Every hero, contact, course, company and number here is invented."""

from __future__ import annotations

import asyncio
import datetime as dt
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league import promotion_chat as P
from cogno_praxis.league import rooms, sponsorship
from cogno_praxis.league.book import debt_account, hero_account
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import (
    LEVELS,
    hero_code,
    make_hero_code,
    make_league_credit_code,
    make_title_code,
    read_badge_code,
    read_credit_code,
    title_of_code,
)
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.promotion import Missing
from cogno_praxis.league.promotion_chat import PromotionAction, PromotionCommand, RequestResult
from cogno_praxis.league.records import Exit, Room, Sent, TitleRequest
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.titles import PromotionDefaults
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, LeagueToken
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_sponsor import (
    CONFIG,
    HERO,
    NOW,
    OTHER,
    ROOT,
    SCOPE,
    SPONSOR,
    World,
    config,
    contact_of,
    family,
    loan,
    member,
)

A = PromotionAction
TEXTS = marker_texts(list(dict.fromkeys([*sponsorship.TEXTS, *P.TEXTS, *rooms.TEXTS])), languages=("en", "pt"))
DEFAULTS = PromotionDefaults(
    member_opens=True, wait_days=6, retry_days=12, days_range=(2, 90), team_opens_from=6, root_ok_from=5,
    rules={"2": {"courses": 2, "badges": 0}, "3": {"courses": 3, "badges": 4}, "5": {"courses": 0, "badges": 0},
           "6": {"courses": 0, "badges": 0}})
TODAY, AT = NOW.date(), NOW.isoformat()
OWES = config(economy={"enabled": True})
NOTHING, REFUSED = says("promotion.no_effect"), says("promotion.refused")
LEFT = Exit(scope=SCOPE, hero=SPONSOR, state="retired")
ROOM = Room(scope=SCOPE, id="r2", title=2, channel="telegram", invite="https://t.me/+two", state="aberta")


def world(*members, work=("knots", "kites"), tokens=True, **more) -> World:
    """A world with the texts of both modules. ``work`` are the courses :data:`HERO` has done at the level of the
    second title."""
    made = World(*(members or family()), texts=TEXTS, **more)
    made.promotion = P.PromotionPorts(sponsor=made.ports, defaults=DEFAULTS, tokens=made.tokens if tokens else None)
    made.work = work
    return made


async def worked(world, hero=HERO, level=LEVELS[1], scope=SCOPE):
    for course in world.work:
        await world.tokens.issue(LeagueToken(
            scope, CREDIT, f"t:{hero}:{course}:{level}", group="group-1", contact=contact_of(hero), hero=hero,
            course=course, level=level, value=40, reason=REASON_WORK, complete=True))


async def ask(on, action, hero=None, who=HERO, *, text="a message", ports=None, **more):
    await worked(on)
    given = {"scope": SCOPE, "channel": "telegram", "contact": contact_of(who), "config": CONFIG,
             "command": lambda said: None if action is None else PromotionCommand(action, hero),
             "ports": ports or on.promotion, "now": NOW, "language": "en", **more}
    return await P.reply(text, **given)


async def request(on, origin="member", **more) -> RequestResult:
    await worked(on)
    who = {"contact": contact_of(HERO)} if origin == "member" else {"hero": HERO}
    given = {"scope": SCOPE, "config": CONFIG, "origin": origin, "door": None, "now": NOW, "language": "en",
             **who, **more}
    return await P.request_promotion(given.pop("ports", on.promotion), **given)


def waiting(**more) -> TitleRequest:
    """A request of :data:`HERO` that waits for :data:`SPONSOR`."""
    return TitleRequest(**{"scope": SCOPE, "hero": HERO, "from_title": 1, "to_title": 2, "origin": "member",
                           "sponsor": SPONSOR, "opened_at": (NOW - dt.timedelta(days=1)).isoformat(), **more})


def notice(request, who=SPONSOR, **more) -> Sent:
    ref = f"{HERO}:{request.to_title}:{request.opened_at}"
    return Sent(**{"scope": SCOPE, "channel": "telegram", "kind": "aviso_titulo", "day": "2031-03-12",
                   "contact": contact_of(who), "ref": ref, "ok": True, "sent_at": AT, **more})


TO_SPONSOR = says("promotion.to_sponsor", code=hero_code(HERO), title="<title 2>")


async def credits(on, who) -> "list[LeagueToken]":
    return [t for t in await on.tokens.of_hero(SCOPE, who) if t.reason == "extra"]


# ── what a message brings, and when nothing answers ──────────────────────────────────────────────────

TITLE = make_title_code(hero=OTHER, title=3, number=9)


@pytest.mark.parametrize("text,title", [
    (TITLE, 3), (f"see {TITLE.lower()}.", 3), (f"{make_hero_code(hero=HERO, number=0)} {TITLE}", 3),
    (make_hero_code(hero=HERO, number=0), None), (TITLE[:-1] + "9", None), ("BRASAO-", None), (None, None),
], ids=["alone", "lower", "after_a_hero", "hero", "wrong", "cut", "none"])
def test_a_pasted_code_of_a_title(text, title):
    assert P.pasted_title(text) == title


async def test_a_pasted_title_is_a_mark():
    on = world()
    assert await ask(on, A.ASK, text=TITLE) == says("hero.title_pasted")
    assert on.members.writes == []


@pytest.mark.parametrize("block", [None, {}, {"enabled": 1}, {"enabled": "true"}, {"enabled": False}],
                         ids=["none", "empty", "one", "text", "off"])
async def test_a_company_that_did_not_turn_it_on_has_an_ordinary_turn(block):
    on = world(*family(request=waiting()))
    for action in A:
        assert await ask(on, action, HERO, who=SPONSOR, config={**CONFIG, "promotion": block}) is None
    assert await ask(on, None, text=TITLE, config={**CONFIG, "promotion": block}) is None
    assert on.members.writes == on.heard == []


async def test_the_words_of_a_command_are_the_application_s():
    on, heard = world(), []
    assert await ask(on, None, command=lambda text: heard.append(text), text="UP") is None
    assert heard == ["UP"] and await ask(on, A.ASK, text=None) is None


@pytest.mark.parametrize("change,word", [({"scope": ""}, "scope_required"),
                                         ({"now": NOW.replace(tzinfo=None)}, "zone_required")])
async def test_a_company_and_a_zone_are_required(change, word):
    on = world()
    for action in (A.ASK, A.REQUESTS):
        with pytest.raises(LeagueDataError, match=word):
            await ask(on, action, **change)
    with pytest.raises(LeagueDataError, match=word):
        await request(on, **change)
    assert on.members.writes == []


def test_what_the_ports_ask_for():
    on = world()
    with pytest.raises(PackRefused):
        P.PromotionPorts(sponsor=World().ports, defaults=DEFAULTS)
    with pytest.raises(FrozenInstanceError):
        on.promotion.tokens = None
    assert repr(on.promotion) == (
        f"PromotionPorts(sponsor={on.ports!r}, defaults={DEFAULTS!r}, unreadable_debt_blocks=True)")


def test_the_words_that_are_heard_and_stored():
    assert (P.PROMOTION, P.PROMOTION_NOTICE, P.PROMOTION_FAILED) == (
        "promotion", "promotion_notice", "promotion_failed")
    assert [action.value for action in A] == ["ask", "my_title", "approve", "refuse", "requests"]
    with pytest.raises(FrozenInstanceError):
        PromotionCommand(A.ASK).hero = HERO
    with pytest.raises(FrozenInstanceError):
        RequestResult("sent").result = "pending"


def test_the_texts_it_asks_for():
    fields = {spec.key: spec.fields for spec in P.TEXTS if spec.fields}
    assert fields == {
        "promotion.requested": ("title",), "promotion.missing": ("courses", "badges"),
        "promotion.wait": ("deadline",), "promotion.to_sponsor": ("code", "title"),
        "promotion.approved": ("credit",), "promotion.protege_approved": ("code", "credit", "room"),
        "promotion.list": ("list",)}
    assert {(s.audience, s.editable) for s in P.TEXTS} == {("private", True)} and len(P.TEXTS) == 19


# ── a member asks ────────────────────────────────────────────────────────────────────────────────────

async def test_a_member_asks_and_the_sponsor_is_told_once():
    on = world()
    assert await ask(on, A.ASK) == says("promotion.requested", title="<title 2>")
    kept = on.members.of().request
    assert kept == waiting(opened_at=AT)
    assert on.sender.sent == [(SCOPE, contact_of(SPONSOR), TO_SPONSOR)]
    assert on.ledger.lines == [notice(kept)] and kept.opened_at in on.ledger.lines[0].ref
    assert await ask(on, A.ASK) == says("promotion.already_asked")
    assert len(on.sender.sent) == 1 and on.members.of().title == 1
    assert on.words(P.PROMOTION) == [{"result": "sent", "title": 2}, {"result": "pending", "title": 2}]
    assert on.words(P.PROMOTION_NOTICE) == [{"channel": "telegram", "to": "sponsor", "outcome": "delivered"}]


async def test_two_messages_at_once_open_one_request():
    on = world()
    await worked(on)
    done = await asyncio.gather(*(request(on) for _ in range(3)))
    assert sorted(r.result for r in done) == ["pending", "pending", "sent"]
    assert len(on.members.writes) == len(on.sender.sent) == 1


async def test_the_team_vouches_for_the_work_and_for_nothing_else():
    on = world(work=())
    result = await request(on, "team")
    assert (result.result, result.title, result.told) == ("sent", 2, True)
    assert on.members.of().request.origin == "team" and result.request == on.members.of().request
    assert (await request(world(*family(sponsor_confirmed=False)), "team")).result == "no_sponsor"
    assert (await request(world(*family(title=5)), "team")).result == "capped"
    nobody = await request(world(), "team", hero=4444)
    assert (nobody.result, nobody.title, nobody.told) == ("unknown", 0, False)


@pytest.mark.parametrize("change", [
    {"origin": "member", "contact": None, "hero": HERO}, {"origin": "member", "contact": "contact-1", "hero": HERO},
    {"origin": "member", "contact": None}, {"origin": "team", "hero": None}, {"origin": "boss"},
    {"origin": "team", "hero": HERO, "contact": "contact-1"},
], ids=["a_member_by_hero", "both", "nobody", "team_nobody", "neither", "team_both"])
async def test_a_request_says_whose_it_is(change):
    on = world()
    with pytest.raises(LeagueDataError, match="who_required"):
        await request(on, **{"contact": None, "hero": None, **change})
    assert on.members.writes == []


@pytest.mark.parametrize("change,config_,work,result,text", [
    ({"sponsor_confirmed": False}, {}, ("knots",), "no_sponsor", says("promotion.no_sponsor")),
    ({"sponsor": 4444}, {}, ("knots",), "no_sponsor", says("promotion.no_sponsor")),
    ({"state": "blocked"}, {}, ("knots",), "inactive", says("entry.title_pending")),
    ({"exit": LEFT}, {}, ("knots",), "inactive", says("entry.title_pending")),
    ({"title": 5}, {}, (), "team_only", says("entry.title_pending")),
    ({}, {"member_opens": False}, ("knots",), "team_only", says("entry.title_pending")),
    ({}, {}, ("knots",), "missing", says("promotion.missing", courses="1", badges="0")),
    ({"title": 2}, {}, ("knots",), "missing", says("promotion.missing", courses="3", badges="4")),
    ({}, {"rules": {}}, ("knots",), "no_rule", says("entry.title_pending")),
    ({"title": 6}, {}, (), "not_next", says("entry.title_pending")),
], ids=["no_sponsor", "unknown_sponsor", "blocked", "left", "team_only", "team_opens", "some_work", "no_work",
        "no_rule", "highest"])
async def test_what_keeps_a_member_from_asking(change, config_, work, result, text):
    on = world(*family(**change), work=work)
    data = config(promotion=config_)
    assert await ask(on, A.ASK, config=data) == text
    target = on.members.of().title + 1
    assert on.words(P.PROMOTION) == [{"result": result, "title": target if target <= 6 else 0}]
    assert on.members.writes == on.sender.sent == []


async def test_a_member_does_not_go_above_their_sponsor():
    on = world()
    on.members.change(SPONSOR, title=1)
    assert await ask(on, A.ASK) == says("promotion.capped") and on.members.writes == []


async def test_what_is_missing_comes_with_the_result():
    result = await request(world(work=()))
    assert result == RequestResult("missing", 2, missing=Missing(courses=2, badges=0))


async def test_nobody_asks_for_somebody_who_is_no_member():
    on = world()
    assert await ask(on, A.ASK, who=99) is None and await ask(on, A.ASK, contact="") is None
    assert on.words(P.PROMOTION) == [{"result": "unknown", "title": 0}] * 2


@pytest.mark.parametrize("call,told", [
    ("by_contact", (P.PROMOTION_FAILED, "member")), ("by_hero", (P.PROMOTION_FAILED, "member")),
    ("chain", ("chain_unreadable", None)), ("open_request", (P.PROMOTION_FAILED, "open"))],
    ids=["by_contact", "by_hero", "chain", "open_request"])
async def test_a_store_that_is_down_opens_nothing(call, told):
    on = world()
    on.members.down = {call}
    assert await ask(on, A.ASK) is None
    assert on.members.writes == on.sender.sent == []
    assert "secret" not in repr(on.heard) and str(HERO) not in repr(on.heard)
    assert on.words(P.PROMOTION)[0]["result"] == "unknown"
    assert [(word, fields.get("step")) for word, fields in on.heard if word != P.PROMOTION] == [told]


class _Broken:
    """A store of tokens that cannot be read. ``down`` has the calls that fail."""

    def __init__(self, tokens, *down):
        self.tokens, self.down = tokens, down

    def __getattr__(self, name):
        real = getattr(self.tokens, name)

        async def call(*args, **more):
            if name in self.down:
                raise TimeoutError("x")
            return await real(*args, **more)
        return call


async def test_work_that_cannot_be_read_is_not_said_to_be_missing():
    on = world()
    broken = replace(on.promotion, tokens=_Broken(on.tokens, "of_hero"))
    assert await ask(on, A.ASK, ports=broken) is None
    assert await ask(on, A.ASK, ports=replace(on.promotion, tokens=None)) is None
    assert on.words(P.PROMOTION_FAILED) == [{"step": "progress", "error": "TimeoutError"}]
    assert on.words(P.PROMOTION) == [{"result": "unknown", "title": 2}] * 2
    one = config(promotion={"rules": {"2": {"courses": 4, "badges": 0}}})
    assert await ask(on, A.ASK, ports=broken, config=one) is None and on.members.writes == []
    # A title that asks for no work does not need it, and the team does not either.
    free = config(promotion={"rules": {"2": {"courses": 0, "badges": 0}}})
    assert (await request(world(), ports=broken, config=free)).result == "sent"
    assert (await request(world(), "team", ports=broken)).result in ("sent", "pending")


async def test_a_sponsor_who_cannot_be_read_is_not_said_to_be_below():
    on = world()
    real = on.members.by_hero

    async def by_hero(scope, hero):
        if hero == SPONSOR:
            raise ConnectionError("x")
        return await real(scope, hero)
    on.members.by_hero = by_hero
    assert await ask(on, A.ASK) is None and on.members.writes == []

    # Nor is one who is no longer there, and nobody goes up to the first title under them.
    async def gone(scope, hero):
        return None if hero == SPONSOR else await real(scope, hero)
    on.members.by_hero = gone
    on.members.change(title=0)
    first = config(promotion={"rules": {"1": {"courses": 0, "badges": 0}}})
    assert await ask(on, A.ASK, config=first) is None and on.members.writes == []
    # Under the root there is nothing to read: its title is the highest by rule.
    direct = world(member(ROOT, title=0), member(HERO, sponsor=ROOT, sponsor_confirmed=True))
    assert await ask(direct, A.ASK) == says("promotion.requested", title="<title 2>")


async def test_the_root_has_nobody_above_to_go_up():
    assert (await request(world(), contact=contact_of(ROOT), config=config(
        promotion={"rules": {"1": {"courses": 0, "badges": 0}}}))).result == "capped"


# ── a request that waited, and one that was refused ──────────────────────────────────────────────────

LONG_AGO = "2031-03-01T10:00:00-03:00"


async def test_a_request_nobody_answered_is_over_on_its_day():
    on = world(*family(request=waiting(opened_at=LONG_AGO)))
    result = await request(on)
    assert (result.result, result.title, result.retry_on) == ("wait", 2, dt.date(2031, 3, 19))
    assert on.members.writes == [("decide", SCOPE, HERO, 2, "expirar", None, "2031-03-07T10:00:00-03:00")]
    assert on.sender.sent == [] and on.members.of().request.state == "expirado"
    assert await ask(on, A.ASK) == says("promotion.wait", deadline="<day 2031-03-19>")
    later = NOW + dt.timedelta(days=8)
    assert await ask(on, A.ASK, now=later) == says("promotion.requested", title="<title 2>")


@pytest.mark.parametrize("opened,over", [("2031-03-06T22:30:00-03:00", True), ("2031-03-06T22:30:01-03:00", False),
                                         ("2031-03-07T01:30:00Z", True), ("2031-03-01T10:00:00", True),
                                         ("one day", False)],
                         ids=["to_the_second", "a_second_less", "utc", "no_zone", "unreadable"])
async def test_when_a_request_is_over(opened, over):
    on = world(*family(request=waiting(opened_at=opened)))
    assert (await request(on)).result == ("wait" if over else "sent")
    if over:
        assert dt.datetime.fromisoformat(on.members.of().request.decided_at).utcoffset() is not None


@pytest.mark.parametrize("call", ["decide_request", "by_hero"])
async def test_a_request_that_cannot_be_closed_opens_and_tells_nothing(call):
    on = world(*family(request=waiting(opened_at=LONG_AGO)))
    if call == "decide_request":
        on.members.down = {call}
    else:
        real = on.members.decide_request

        async def decide_request(*args, **more):
            done = await real(*args, **more)
            on.members.down = {call}
            return done
        on.members.decide_request = decide_request
    assert (await request(on)).result == "unknown"
    assert on.sender.sent == [] and on.words(P.PROMOTION_FAILED) == [
        {"step": "expire" if call == "decide_request" else "member", "error": "ConnectionError"}]


async def test_a_request_the_sponsor_agreed_to_does_not_expire():
    on = world(*family(request=waiting(opened_at=LONG_AGO, state="aprovado_padrinho")))
    assert await ask(on, A.ASK) == says("promotion.already_asked")
    assert on.members.writes == on.sender.sent == []


@pytest.mark.parametrize("state", ["recusado", "expirado"])
async def test_who_was_refused_waits_to_ask_again(state):
    decided = (NOW - dt.timedelta(days=12) + dt.timedelta(seconds=1)).isoformat()
    on = world(*family(request=waiting(state=state, decided_at=decided)))
    assert await ask(on, A.ASK) == says("promotion.wait", deadline="<day 2031-03-12>")
    assert on.members.writes == []
    assert (await request(on, now=NOW + dt.timedelta(seconds=1))).result == "sent"


async def test_a_refusal_without_a_day_says_none():
    for decided in (None, "one day"):
        on = world(*family(request=waiting(state="recusado", decided_at=decided)))
        assert await ask(on, A.ASK) == says("promotion.wait", deadline="")


async def test_who_was_granted_a_title_asks_for_the_next_at_once():
    on = world(*family(title=2, request=waiting(state="aprovado", decided_at=AT)), work=())
    assert (await request(on, "team")).title == 3


# ── the notice to the sponsor ────────────────────────────────────────────────────────────────────────

async def test_a_notice_that_was_held_goes_out_the_next_time_they_ask():
    on = world()
    asked = says("promotion.requested", title="<title 2>")
    assert await ask(on, A.ASK, config=config(limits={"paused": True})) == asked
    assert on.sender.sent == on.ledger.lines == []
    assert on.words(P.PROMOTION_NOTICE) == [{"channel": "telegram", "to": "sponsor", "outcome": "held"}]
    again = await request(on, config=config(limits={"paused": True}))
    assert (again.result, again.told) == ("sent", False)                                # still not told
    result = await request(on)
    assert (result.result, result.told, len(on.sender.sent)) == ("sent", True, 1)
    assert (await request(on)).result == "pending"


async def test_a_notice_that_was_refused_goes_again_and_one_that_was_lost_does_not():
    on = world(answers=(Delivery.REFUSED, Delivery.UNSURE, Delivery.DELIVERED))
    assert [((r := await request(on)).result, r.told) for _ in range(3)] == [
        ("sent", False), ("sent", False), ("pending", False)]
    asked = on.members.of().request
    assert on.ledger.lines == [notice(asked, ref=notice(asked).ref + "|refused", ok=False), notice(asked, ok=False)]
    assert [h["outcome"] for h in on.words(P.PROMOTION_NOTICE)] == ["refused", "unsure"]


async def test_the_notice_of_a_sponsor_who_left_goes_to_the_root():
    on = world()
    on.members.change(SPONSOR, exit=LEFT)
    assert (await request(on)).told and [c for _s, c, _t in on.sender.sent] == [contact_of(ROOT)]
    alone = world()
    alone.members.change(SPONSOR, exit=LEFT)
    alone.members.rows.pop((SCOPE, ROOT))
    result = await request(alone)
    assert (result.result, result.told, alone.sender.sent) == ("sent", False, [])


@pytest.mark.parametrize("setup", ["ledger", "sender", "contact", "ref_sent", "reserve", "count_day"])
async def test_a_sponsor_who_cannot_be_told_does_not_stop_the_request(setup):
    on = world(**({setup: None} if setup in ("ledger", "sender") else {}))
    if setup == "contact":
        on.members.change(SPONSOR, contact="")
    on.ledger.down = {setup}
    result = await request(on)
    assert (result.result, result.told) == ("sent", False)
    assert on.sender.sent == [] and on.members.of().request.state == "aberto"
    assert [h["step"] for h in on.words(P.PROMOTION_FAILED)] == (
        ["notice"] if setup in ("ref_sent", "reserve", "count_day") else [])
    assert (await request(on)).result == "sent"                     # they were not told, so it is not «waiting»


async def test_a_request_nobody_can_answer_is_told_to_nobody():
    """One without a sponsor, and one whose sponsor left in a company that did not say who its root is."""
    for sponsor in (None, SPONSOR):
        on = world(*family(request=waiting(sponsor=sponsor)))
        on.members.change(SPONSOR, exit=LEFT)
        result = await request(on, config=config(sponsor={"root": None}))
        assert (result.result, result.told, on.sender.sent) == ("sent", False, [])
        assert on.words(P.PROMOTION_FAILED) == []


# ── the debt ─────────────────────────────────────────────────────────────────────────────────────────

IN_DEBT = says("promotion.in_debt")
LATE, IN_TIME = loan(TODAY - dt.timedelta(1)), loan(TODAY)


async def with_debt(terms, owed=5, **more):
    on = world(*family(loan=terms, **more))
    if owed:
        await on.economy.owe(HERO, owed)
    return on


async def test_who_owes_does_not_ask_and_is_not_approved():
    on = await with_debt(LATE)
    assert await ask(on, A.ASK, config=OWES) == IN_DEBT
    assert on.words(P.PROMOTION) == [{"result": "blocked", "title": 2}] and on.members.writes == []
    # Whoever got into debt after asking does not go up either, and the sponsor is not told of the debt.
    later = await with_debt(LATE, request=waiting())
    assert await ask(later, A.APPROVE, HERO, who=SPONSOR, config=OWES) == NOTHING
    assert later.members.of().title == 1 and later.members.writes == later.sender.sent == []
    assert later.members.of().request.state == "aberto"
    # And when it is paid, or while there is time, they do.
    for free in (await with_debt(LATE, 0, request=waiting()), await with_debt(IN_TIME, request=waiting())):
        await ask(free, A.APPROVE, HERO, who=SPONSOR, config=OWES)
        assert free.members.of().title == 2


async def test_a_loan_that_is_still_in_time_keeps_nobody_from_asking():
    asks = await with_debt(IN_TIME)
    assert await ask(asks, A.ASK, config=OWES) == says("promotion.requested", title="<title 2>")
    team = await with_debt(IN_TIME)
    door = P.debt_door(team.ports, OWES, now=NOW)
    assert (await request(team, "team", door=door)).result == "sent"


async def test_the_root_and_the_team_approve_no_debtor():
    agreed = waiting(from_title=4, to_title=5, state="aprovado_padrinho")
    on = await with_debt(LATE, title=4, request=agreed)
    assert await ask(on, A.APPROVE, HERO, who=ROOT, config=OWES) == NOTHING and on.members.writes == []
    team = await with_debt(LATE)
    door = P.debt_door(team.ports, OWES, now=NOW)
    assert (await request(team, "team", door=door)).result == "blocked"


async def test_a_door_that_fails_lets_nobody_through():
    async def door(scope, hero):
        raise TimeoutError("x")
    on = world()
    assert (await request(on, "team", door=door)).result == "blocked" and on.members.writes == []
    assert on.heard[0] == ("debt_unreadable", {"scope": SCOPE, "error": "TimeoutError"})


WRONG = {"none": None, "bool": False, "below": -1, "text": "0", "float": 0.0, "down": ConnectionError("x")}


@pytest.mark.parametrize("account", [hero_account(HERO), debt_account(HERO)], ids=["balance", "debt"])
@pytest.mark.parametrize("wrong", list(WRONG))
async def test_a_debt_that_cannot_be_read_is_not_no_debt(account, wrong):
    on = world(*family(request=waiting()))
    on.economy.wrong[account] = WRONG[wrong]
    assert await P.debt_door(on.ports, OWES, now=NOW)(SCOPE, HERO) is None
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, config=OWES) == NOTHING
    assert on.members.of().title == 1 and on.members.writes == []
    on.members.change(request=None)
    assert await ask(on, A.ASK, config=OWES) == IN_DEBT
    assert {"step": "debt", "error": type(WRONG[wrong]).__name__ if wrong == "down" else "LeagueDataError"} in \
        on.words(P.PROMOTION_FAILED)


@pytest.mark.parametrize("terms", [
    None, loan("2031-03-01"), replace(IN_TIME, hero=OTHER), replace(IN_TIME, scope="scope-2"),
    replace(IN_TIME, terms=None)], ids=["none", "no_day", "of_another", "of_another_company", "no_terms"])
async def test_something_owed_under_no_terms_is_not_no_debt(terms):
    on = await with_debt(terms, request=waiting())
    assert await P.debt_door(on.ports, OWES, now=NOW)(SCOPE, HERO) is None
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, config=OWES) == NOTHING


async def test_one_coin_owed_under_no_terms_is_owed():
    on = await with_debt(None, owed=1, request=waiting())
    assert await P.debt_door(on.ports, OWES, now=NOW)(SCOPE, HERO) is None


async def test_the_door_of_a_company():
    on = await with_debt(LATE)
    door = P.debt_door(on.ports, OWES, now=NOW)
    assert await door(SCOPE, HERO) is True and await door(SCOPE, SPONSOR) is False
    assert await door(SCOPE, 4444) is await door("scope-2", HERO) is None        # nobody there to owe
    assert await P.debt_door(on.ports, OWES, now=NOW - dt.timedelta(days=1))(SCOPE, HERO) is False
    assert on.words(P.PROMOTION_FAILED) == [{"step": "debt", "error": "LeagueDataError"}] * 2
    # An economy that is on and whose book was not given is one that cannot be read.
    assert await P.debt_door(replace(on.ports, economy=None), OWES, now=NOW)(SCOPE, HERO) is None
    for off in ({}, {"economy": None}, {"economy": {"enabled": 1}}, {"economy": {"enabled": "true"}}, None):
        assert P.debt_door(on.ports, off, now=NOW) is None
    # A catalogue that cannot be read stops what is sold, not what is owed.
    assert await P.debt_door(on.ports, config(economy={"enabled": True, "catalog": "?"}), now=NOW)(SCOPE, HERO)


async def test_a_company_may_let_an_unreadable_debt_pass_and_never_a_known_one():
    on = world()
    on.economy.wrong[debt_account(HERO)] = None
    lenient = replace(on.promotion, unreadable_debt_blocks=False)
    assert await ask(on, A.ASK, config=OWES, ports=lenient) == says("promotion.requested", title="<title 2>")
    owing = await with_debt(LATE)
    assert await ask(owing, A.ASK, config=OWES,
                     ports=replace(owing.promotion, unreadable_debt_blocks=False)) == IN_DEBT


# ── a sponsor answers ────────────────────────────────────────────────────────────────────────────────

def credit_of(token) -> str:
    return make_league_credit_code(hero=token.hero, value=token.value, number=token.number)


async def test_a_sponsor_approves_and_everything_is_given_once():
    on = world(*family(request=waiting(), entry_group="group-7"), rooms=(ROOM,))
    first = await ask(on, A.APPROVE, HERO, who=SPONSOR)
    now = on.members.of()
    assert (now.title, now.request.state, now.request.decided_by, now.request.decided_at) == (
        2, "aprovado", SPONSOR, AT)
    [paid], [earned] = await credits(on, SPONSOR), await credits(on, HERO)
    assert (paid.event_key, paid.value, paid.group) == (f"subida:{HERO}:2:padrinho", 45, "telegram")
    assert (earned.event_key, earned.value, earned.group) == (f"subida:{HERO}:2:afilhado", 70, "group-7")
    assert {(t.course, t.level, t.kind, t.reason) for t in (paid, earned)} == {
        ("liga", LEVELS[0], "credito", "extra")}
    assert first == says("promotion.approved", credit=credit_of(paid))
    [badge] = await on.tokens.badges_of(SCOPE, HERO)
    code = await ask(on, A.MY_TITLE)
    assert title_of_code(read_badge_code(code)) == 2
    assert (badge.event_key, badge.group) == (f"titulo:{HERO}:2", "group-7")
    assert on.told(HERO) == [
        says("promotion.protege_approved", code=code, credit=credit_of(earned),
             room=says("rooms.invite", link=ROOM.invite)),
        says("hero.code", code=make_hero_code(hero=HERO, number=0))]
    # The same answer again: nothing new is given, and nobody is told again.
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == first
    assert len(on.sender.sent) == 2 and len(on.members.writes) == 1
    assert (len(await credits(on, SPONSOR)), len(await credits(on, HERO))) == (1, 1)
    assert on.words(P.PROMOTION) == [{"result": "approved", "title": 2}] * 2
    assert on.words(P.PROMOTION_NOTICE) == [{"channel": "telegram", "to": "protege", "outcome": "delivered"}]


def test_the_credit_of_the_league_does_not_change():
    code = make_league_credit_code(hero=HERO, value=45, number=77)
    assert code == "CREDITO-2005GK2000080B80016NHY0"
    assert (read_credit_code(code).discipline_token, read_credit_code(code).value) == (0, 45)


async def test_two_approvals_at_once_pay_once():
    on = world(*family(request=waiting()))
    answers = await asyncio.gather(*(ask(on, A.APPROVE, HERO, who=SPONSOR) for _ in range(4)))
    [paid] = await credits(on, SPONSOR)
    assert set(answers) == {says("promotion.approved", credit=credit_of(paid))}
    assert len(await credits(on, HERO)) == 1 and len(on.told(HERO)) == 2
    assert [w[4] for w in on.members.writes] == ["aprovar"] and on.members.of().title == 2


@pytest.mark.parametrize("who", [OTHER, 99, HERO, ROOT], ids=["a_member", "no_member", "themselves", "root"])
@pytest.mark.parametrize("state", ["aberto", "aprovado", "recusado", "expirado"])
@pytest.mark.parametrize("action", [A.APPROVE, A.REFUSE], ids=["approve", "refuse"])
async def test_nobody_else_answers_for_a_sponsor(who, state, action):
    on = world(*family(request=waiting(state=state, decided_at=AT)),
               member(OTHER, title=6, sponsor=ROOT, sponsor_confirmed=True))
    done = {("aprovado", A.APPROVE), ("recusado", A.REFUSE)}
    # The root may read what became of a request, and decides nothing in the place of a sponsor who is there.
    expected = NOTHING if who != ROOT or (state, action) not in done else (
        says("promotion.approved", credit="") if action is A.APPROVE else REFUSED)
    assert await ask(on, action, HERO, who=who) == expected
    assert on.members.writes == on.sender.sent == []


@pytest.mark.parametrize("hero,change", [
    (None, {}), (4444, {}), (HERO, {"request": None}), (HERO, {"request": waiting(sponsor=None)}),
    (HERO, {"request": waiting(state="expirado")}), (HERO, {"title": 3, "request": waiting()}),
], ids=["unreadable", "unknown", "no_request", "no_sponsor", "over", "another_title"])
async def test_every_case_with_nothing_to_decide_reads_the_same(hero, change):
    for action in (A.APPROVE, A.REFUSE):
        on = world(*family(**{"request": waiting(), **change}))
        assert await ask(on, action, hero, who=SPONSOR) == NOTHING
        assert on.members.writes == on.sender.sent == []
        assert on.words(P.PROMOTION)[-1]["result"] == "no_effect" and on.words(P.PROMOTION_FAILED) == []


async def test_a_code_that_cannot_be_read_is_nobody_and_not_whoever_writes():
    on = world(*family(request=waiting(sponsor=HERO)))
    for action in (A.APPROVE, A.REFUSE):
        assert await ask(on, action, None) == NOTHING
    assert on.words(P.PROMOTION) == [{"result": "no_effect", "title": 0}] * 2 and on.members.writes == []


@pytest.mark.parametrize("change,config_,work", [
    ({"sponsor_confirmed": False}, {}, ("knots",)), ({"state": "blocked"}, {}, ("knots",)),
    ({"exit": LEFT}, {}, ("knots",)), ({}, {"rules": {}}, ("knots",)), ({}, {}, ()),
    ({}, {"team_opens_from": 2}, ("knots",)),
], ids=["unconfirmed", "blocked", "left", "no_rule", "no_work", "team_only"])
async def test_everything_is_asked_again_when_somebody_approves(change, config_, work):
    on = world(*family(request=waiting(), **change), work=work)
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, config=config(promotion=config_)) == NOTHING
    assert on.members.of().title == 1 and on.members.writes == on.sender.sent == []
    assert await credits(on, SPONSOR) == []


async def test_a_sponsor_who_is_below_by_now_approves_nothing():
    on = world(*family(request=waiting()))
    on.members.change(SPONSOR, title=1)
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == NOTHING and on.members.of().title == 1


async def test_a_request_of_the_team_is_approved_without_the_work():
    on = world(*family(request=waiting(origin="team")), work=())
    await ask(on, A.APPROVE, HERO, who=SPONSOR)
    assert on.members.of().title == 2


BIG = {"title": 4, "request": waiting(from_title=4, to_title=5)}
AGREED = says("promotion.sponsor_agreed")


async def test_a_high_title_needs_the_sponsor_and_then_the_root():
    on = world(*family(**BIG))
    assert await ask(on, A.APPROVE, HERO, who=ROOT) == NOTHING                    # the sponsor goes first
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == AGREED
    now = on.members.of()
    assert (now.title, now.request.state, now.request.sponsor_at) == (4, "aprovado_padrinho", AT)
    assert on.sender.sent == [] and await credits(on, SPONSOR) == []
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == NOTHING                 # and does not grant it alone
    assert on.members.of().title == 4
    paying = config(promotion={"reward": {"sponsor": {"5": 8}, "member": {}}})
    assert await ask(on, A.APPROVE, HERO, who=ROOT, config=paying) == says("promotion.approved", credit="")
    assert on.members.of().title == 5 and on.members.of().request.decided_by == ROOT
    [paid] = await credits(on, SPONSOR)
    # The credit is the sponsor's, who reads it by saying it again.
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, config=paying) == says(
        "promotion.approved", credit=credit_of(paid))
    assert [h["result"] for h in on.words(P.PROMOTION)] == [
        "no_effect", "sponsor_agreed", "no_effect", "approved", "approved"]


async def test_two_words_of_the_sponsor_at_once_agree_once():
    on = world(*family(**BIG))
    answers = await asyncio.gather(*(ask(on, A.APPROVE, HERO, who=SPONSOR) for _ in range(3)))
    assert set(answers) == {AGREED} and len(on.members.writes) == 1 and on.members.of().title == 4


async def test_who_was_a_hero_already_is_not_made_one_by_the_next_title():
    on = world(*family(title=2, request=waiting(from_title=2, to_title=3, origin="team")))
    await ask(on, A.APPROVE, HERO, who=SPONSOR)
    [told] = on.told(HERO)
    assert on.members.of().title == 3 and told.startswith("<promotion.protege_approved")


async def test_the_root_alone_is_enough_for_who_it_sponsors():
    on = world(member(ROOT, title=0), member(HERO, title=4, sponsor=ROOT, sponsor_confirmed=True,
                                             request=waiting(from_title=4, to_title=5, sponsor=ROOT)))
    await ask(on, A.APPROVE, HERO, who=ROOT)
    assert on.members.of().title == 5


async def test_the_root_answers_for_a_sponsor_who_left():
    for title in (2, 5):
        on = world(*family(title=title - 1, request=waiting(from_title=title - 1, to_title=title)))
        on.members.change(SPONSOR, exit=LEFT)
        assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == NOTHING
        await ask(on, A.APPROVE, HERO, who=ROOT)
        assert on.members.of().title == title
        assert len(on.told(HERO)) == (2 if title == 2 else 1)       # past the title of a hero no code goes out
    alone = world(*family(request=waiting()))
    alone.members.change(SPONSOR, exit=LEFT)
    assert await ask(alone, A.APPROVE, HERO, who=ROOT, config=config(sponsor={"root": None})) == NOTHING


async def test_a_number_that_seems_to_have_two_heroes_decides_nothing():
    on = world(*family(request=waiting()))

    async def by_contact(scope, contact):
        return member(SPONSOR, contact="contact-9") if contact == "contact-9" else None
    on.members.by_contact = by_contact
    assert await ask(on, A.APPROVE, HERO, contact="contact-9") == NOTHING and on.members.of().title == 1
    assert on.words(P.PROMOTION_FAILED) == [{"step": "member", "error": "LeagueDataError"}]


async def test_nobody_decides_in_another_company():
    on = world(*family(request=waiting()), *(replace(m, scope="scope-2") for m in family()))
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, scope="scope-2") == NOTHING
    assert await ask(on, A.REQUESTS, who=SPONSOR, scope="scope-2") == says("promotion.list_empty")
    assert on.members.writes == []


# ── what is given ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("amount,value", [
    (1, 1), (16383, 16383), (99999, 16383), (0, None), (-5, None), (True, None), ("9", None), (2.0, None),
    (None, None)], ids=["least", "most", "over", "zero", "below", "bool", "text", "float", "none"])
async def test_a_reward_is_a_number_of_tokens_or_nothing(amount, value):
    on = world(*family(request=waiting()))
    reward = {"reward": {"sponsor": {"2": amount}, "member": {"2": amount}}}
    answer = await ask(on, A.APPROVE, HERO, who=SPONSOR, config=config(promotion=reward))
    assert [t.value for t in await credits(on, SPONSOR)] == [t.value for t in await credits(on, HERO)] == (
        [] if value is None else [value])
    assert (answer == says("promotion.approved", credit="")) is (value is None)
    assert on.words(P.PROMOTION_FAILED) == []


async def test_a_sponsor_is_paid_for_each_protege_and_each_title():
    on = world(*family(request=waiting()), member(OTHER, sponsor=SPONSOR, sponsor_confirmed=True,
                                                  request=waiting(hero=OTHER, origin="team")))
    await ask(on, A.APPROVE, HERO, who=SPONSOR)
    await ask(on, A.APPROVE, OTHER, who=SPONSOR)
    on.members.change(request=waiting(from_title=2, to_title=3, origin="team"))
    await ask(on, A.APPROVE, HERO, who=SPONSOR)
    assert sorted(t.event_key for t in await credits(on, SPONSOR)) == [
        f"subida:{OTHER}:2:padrinho", f"subida:{HERO}:2:padrinho", f"subida:{HERO}:3:padrinho"]


async def test_a_credit_of_another_is_never_shown():
    on = world(*family(request=waiting()))
    real = on.tokens.issue

    class Mixed(_Broken):
        async def issue(self, token):
            kept = await real(token)
            return replace(kept, hero=OTHER) if token.kind == CREDIT else kept
    ports = replace(on.promotion, tokens=Mixed(on.tokens))
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, ports=ports) == says("promotion.approved", credit="")
    assert on.words(P.PROMOTION_FAILED) == [{"step": "reward", "error": "LeagueDataError"}] * 2
    assert on.told(HERO)[0].startswith("<promotion.protege_approved code=BRASAO-")


async def test_a_grant_stands_whatever_fails_after_it():
    """The title was granted: the sponsor reads so, and what failed is told to the hook."""
    for down, steps, told in ((("issue",), ["reward", "title_code", "reward"], 1), (("badges_of",), [], 2)):
        on = world(*family(request=waiting(origin="team")))
        ports = replace(on.promotion, tokens=_Broken(on.tokens, *down))
        answer = await ask(on, A.APPROVE, HERO, who=SPONSOR, ports=ports)
        assert answer.startswith("<promotion.approved") and on.members.of().title == 2
        assert [h["step"] for h in on.words(P.PROMOTION_FAILED)] == steps and len(on.told(HERO)) == told
    no_room = world(*family(request=waiting()))
    no_room.rooms.down = {"list"}
    await ask(no_room, A.APPROVE, HERO, who=SPONSOR)
    assert "room=>" in no_room.told(HERO)[0] and no_room.words(P.PROMOTION_FAILED)[0]["step"] == "room"
    lost = world(*family(request=waiting()), answers=(TimeoutError("x"),))
    await ask(lost, A.APPROVE, HERO, who=SPONSOR)
    assert lost.words(P.PROMOTION_NOTICE)[0]["outcome"] == "unsure" and lost.members.of().title == 2


async def test_a_reward_the_store_lost_is_given_when_the_sponsor_says_it_again():
    on = world(*family(request=waiting(), entry_group="group-7"))
    down = replace(on.promotion, tokens=_Broken(on.tokens, "issue"))
    await worked(on)
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR, ports=down) == says("promotion.approved", credit="")
    assert await credits(on, SPONSOR) == await credits(on, HERO) == []
    for _ in range(3):
        answer = await ask(on, A.APPROVE, HERO, who=SPONSOR)
        [paid], [earned] = await credits(on, SPONSOR), await credits(on, HERO)
        assert answer == says("promotion.approved", credit=credit_of(paid))
        assert (paid.value, earned.value, earned.event_key, earned.group) == (
            45, 70, f"subida:{HERO}:2:afilhado", "group-7")
    assert len(on.members.writes) == 1 and len(on.told(HERO)) == 1       # the hero's code, and nobody twice


async def test_a_reward_is_not_given_again_for_a_request_that_was_refused():
    on = world(*family(request=waiting(state="recusado", decided_at=AT)))
    for action in (A.APPROVE, A.REFUSE):
        await ask(on, action, HERO, who=SPONSOR)
    assert await credits(on, SPONSOR) == await credits(on, HERO) == []


async def test_a_protege_nobody_can_reach_goes_up_all_the_same():
    for change in ({"contact": ""}, {}):
        on = world(*family(request=waiting(), **change), **({} if change else {"sender": None}))
        answer = await ask(on, A.APPROVE, HERO, who=SPONSOR)
        assert answer.startswith("<promotion.approved") and on.members.of().title == 2 and on.sender.sent == []
        assert on.words(P.PROMOTION_NOTICE) == on.words(P.PROMOTION_FAILED) == []
        assert len(await credits(on, HERO)) == (not change)          # a token always has an owner


async def test_a_sponsor_who_is_not_there_is_paid_nothing():
    on = world(*family(request=waiting(sponsor=4444, state="aprovado", decided_at=AT)))
    assert await ask(on, A.APPROVE, HERO, who=ROOT) == says("promotion.approved", credit="")
    assert on.words(P.PROMOTION_FAILED) == [] and on.members.writes == []


async def test_without_a_store_of_tokens_there_is_a_title_and_no_code():
    on = world(*family(request=waiting(origin="team")), tokens=False)
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == says("promotion.approved", credit="")
    assert on.told(HERO)[0] == says("promotion.protege_approved", code="", credit="", room="")
    assert await ask(on, A.MY_TITLE) is None and on.words(P.PROMOTION_FAILED) == []


async def test_the_new_room_is_told_even_when_the_member_cannot_be_read_again():
    old_room = replace(ROOM, id="r1", title=1, invite="https://t.me/+one")
    on = world(*family(request=waiting()), rooms=(ROOM, old_room))
    real = on.members.decide_request

    async def decide_request(*args, **more):
        done = await real(*args, **more)
        on.members.down = {"by_hero"}
        return done
    on.members.decide_request = decide_request
    await ask(on, A.APPROVE, HERO, who=SPONSOR)
    assert ROOM.invite in on.told(HERO)[0]


async def test_the_band_without_a_room_and_a_member_without_a_channel():
    young = world(*family(request=waiting(), age_band=2), rooms=(ROOM,))
    await ask(young, A.APPROVE, HERO, who=SPONSOR)
    assert says("entry.band_without_room") in young.told(HERO)[0]
    mute = world(*family(request=waiting(), channel=""), rooms=(ROOM,))
    await ask(mute, A.APPROVE, HERO, who=SPONSOR)
    assert ROOM.invite in mute.told(HERO)[0]
    assert {t.group for t in await credits(mute, HERO)} == {"liga"}


# ── a sponsor refuses ────────────────────────────────────────────────────────────────────────────────

async def test_a_sponsor_refuses_and_the_protege_is_told_once():
    on = world(*family(request=waiting()))
    assert await ask(on, A.REFUSE, HERO, who=SPONSOR) == REFUSED
    now = on.members.of()
    assert (now.title, now.request.state, now.request.decided_by) == (1, "recusado", SPONSOR)
    assert await ask(on, A.REFUSE, HERO, who=SPONSOR) == REFUSED
    assert on.sender.sent == [(SCOPE, contact_of(HERO), says("promotion.protege_refused"))]
    assert await credits(on, SPONSOR) == [] and len(on.members.writes) == 1
    assert await ask(on, A.APPROVE, HERO, who=SPONSOR) == NOTHING
    assert on.words(P.PROMOTION)[0] == {"result": "refused", "title": 2}


async def test_a_notice_that_cannot_be_written_does_not_undo_the_refusal():
    class Mute:
        def __getattr__(self, name):
            return getattr(TEXTS, name)

        def render(self, scope, key, language, **fields):
            if key == "promotion.protege_refused":
                raise KeyError(key)
            return TEXTS.render(scope, key, language, **fields)
    on = world(*family(request=waiting()))
    ports = replace(on.promotion, sponsor=replace(on.ports, texts=Mute()))
    assert await ask(on, A.REFUSE, HERO, who=SPONSOR, ports=ports) == REFUSED
    assert on.members.of().request.state == "recusado" and on.sender.sent == []
    assert on.words(P.PROMOTION_FAILED) == [{"step": "notice", "error": "KeyError"}]


async def test_two_refusals_at_once_are_told_once():
    on = world(*family(request=waiting()))
    assert await asyncio.gather(*(ask(on, A.REFUSE, HERO, who=SPONSOR) for _ in range(3))) == [REFUSED] * 3
    assert on.told(HERO) == [says("promotion.protege_refused")]


async def test_after_the_word_of_the_sponsor_only_the_root_refuses():
    on = world(*family(title=4, request=waiting(from_title=4, to_title=5, state="aprovado_padrinho")))
    assert await ask(on, A.REFUSE, HERO, who=SPONSOR) == NOTHING
    assert await ask(on, A.REFUSE, HERO, who=ROOT) == REFUSED and on.members.of().request.decided_by == ROOT


async def test_an_answer_and_its_opposite_at_once_are_one_answer():
    on = world(*family(request=waiting()))
    answers = await asyncio.gather(ask(on, A.APPROVE, HERO, who=SPONSOR), ask(on, A.REFUSE, HERO, who=SPONSOR))
    assert answers.count(NOTHING) == 1 and len(on.members.writes) == 1
    assert (on.members.of().title == 2) is (on.members.of().request.state == "aprovado")


# ── the title they have, and who waits ───────────────────────────────────────────────────────────────

async def test_the_code_of_a_title_is_the_same_every_time():
    on = world()
    code = await ask(on, A.MY_TITLE)
    assert title_of_code(read_badge_code(code)) == 1 and await ask(on, A.MY_TITLE, channel="whatsapp") == code
    assert [t.group for t in await on.tokens.badges_of(SCOPE, HERO)] == ["telegram"]
    assert await ask(world(*family(title=0)), A.MY_TITLE) == says("promotion.no_request")
    assert await ask(on, A.MY_TITLE, who=99) is None


async def test_a_code_that_cannot_be_read_is_not_said():
    on = world(work=())
    assert await ask(on, A.MY_TITLE, ports=replace(on.promotion, tokens=_Broken(on.tokens, "issue"))) is None
    assert on.words(P.PROMOTION_FAILED) == [{"step": "title_code", "error": "TimeoutError"}]


async def test_a_sponsor_reads_who_waits_for_them():
    on = world(*family(request=waiting()), member(OTHER, title=4, sponsor=SPONSOR, sponsor_confirmed=True,
                                                  request=waiting(hero=OTHER, from_title=4, to_title=5,
                                                                  state="aprovado_padrinho")),
               member(66, request=waiting(hero=66, state="recusado")))
    assert await ask(on, A.REQUESTS, who=SPONSOR) == says(
        "promotion.list", list=f"{hero_code(HERO)} \u2192 <title 2>\n{hero_code(OTHER)} \u2192 <title 5>")
    empty = says("promotion.list_empty")
    assert await ask(on, A.REQUESTS, who=ROOT) == await ask(on, A.REQUESTS, who=99) == empty
    assert on.words(P.PROMOTION) == [{"result": "requests", "title": 0}] * 3


async def test_requests_that_cannot_be_read_are_not_none():
    on = world(*family(request=waiting()))
    for call in ("requests_of_sponsor", "by_contact"):
        on.members.down = {call}
        assert await ask(on, A.REQUESTS, who=SPONSOR) is None
    on.members.down = set()
    for change in ({"scope": "scope-2"}, {"sponsor": OTHER}):
        async def requests_of_sponsor(scope, sponsor, *, states):
            return [replace(waiting(), **change)]
        on.members.requests_of_sponsor = requests_of_sponsor
        assert await ask(on, A.REQUESTS, who=SPONSOR) is None
    assert [h["step"] for h in on.words(P.PROMOTION_FAILED)] == ["requests"] * 4


async def test_a_title_without_a_name_is_its_number():
    class Nameless:
        def __getattr__(self, name):
            return getattr(TEXTS, name)

        def words(self, language):
            class Words:
                def word(self, group, name):
                    raise KeyError(name)
            return Words()
    on = world(*family(request=waiting()))
    ports = replace(on.promotion, sponsor=replace(on.ports, texts=Nameless()))
    assert await ask(on, A.REQUESTS, who=SPONSOR, ports=ports) == says(
        "promotion.list", list=f"{hero_code(HERO)} \u2192 2")


async def test_the_answers_are_in_the_language_that_was_asked_for():
    on = world()
    assert await ask(on, A.ASK, language="pt") == says("promotion.requested", _in="pt", title="<title 2>")
    assert on.told(SPONSOR) == [says("promotion.to_sponsor", _in="pt", code=hero_code(HERO), title="<title 2>")]


async def test_nothing_that_is_heard_names_anybody():
    on = world(answers=(TimeoutError("contact-90417"),))
    await ask(on, A.ASK, config=OWES)
    for action, who in ((A.REQUESTS, SPONSOR), (A.APPROVE, SPONSOR), (A.APPROVE, OTHER), (A.MY_TITLE, HERO)):
        await ask(on, action, HERO, who=who, config=OWES)
    assert on.members.of().title == 2
    for private in (str(HERO), str(SPONSOR), hero_code(HERO), "Ana", "contact-", "BRASAO-", "CREDITO-"):
        assert private not in repr(on.heard)
