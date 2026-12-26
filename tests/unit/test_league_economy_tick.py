"""``league.workers.economy_tick``: what was left undone is done once, whatever the number of runs."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from cogno_praxis.league import book as B
from cogno_praxis.league.economy import course_question_yield, course_work_yield
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import hero_code
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import SENT_DUE_NOTICE, SENT_TERM, STATE_BLOCKED, Exit, Sent, StoredConfig
from cogno_praxis.league.texts import PackRefused, Texts
from cogno_praxis.league.workers import economy_tick as T
from cogno_praxis.league.workers.economy_tick import EconomyTick, TickSummary
from tests.unit import _league_economy as W
from tests.unit._league_economy import HERO, OTHER, ROOT, SCOPE, SPONSOR, THIRD, credit, member
from tests.unit._league_marker import MarkerWords, marker_texts, says

COURSES = {"knots": 3, "kites": 4, "lamps": 5}
CEILING = sum(course_work_yield(n) + course_question_yield() for n in COURSES.values())
LATE = date(2031, 2, 1)                    # a loan of this day was due on the 21st, 16 days before the tests
DAY = "2031-03-09"


class World:
    def __init__(self, *people: Any, tokens: "tuple[Any, ...]" = (), answers: "tuple[Any, ...]" = ()) -> None:
        self.members = W.Members(*(people or (member(), member(SPONSOR))))
        self.tokens, self.economy, self.events = W.Tokens(*tokens), W.Economy(), W.Events()
        self.configs, self.sends, self.channel = W.Configs(), W.Sends(), W.Channel(*answers)
        self.now = W.at()

    def tick(self, **kw: Any) -> EconomyTick:
        return EconomyTick(**{
            "config": self.configs, "economy": self.economy, "members": self.members, "tokens": self.tokens,
            "ledger": self.sends, "texts": marker_texts(T.TEXTS), "language": "en", "now": lambda: self.now,
            "root_account": W.root_account, "defaults": W.DEFAULTS, "hours": (9, 20), "sender": self.channel,
            "events": self.events, **kw})

    async def run(self, scope: str = SCOPE, **kw: Any) -> TickSummary:
        return await self.tick(**kw).run(scope)

    @property
    def book(self) -> W.Ledger:
        return self.economy.ledger(SCOPE)

    def rules(self, scope: str = SCOPE, **block: Any) -> None:
        self.configs.data[scope] = W.config(**block)

    def limits(self, **limits: Any) -> None:
        self.configs.data[SCOPE] = {**W.config(), "limits": limits}

    def failures(self) -> "list[tuple[object, object]]":
        return [(e["where"], e["error"]) for e in self.events.of(T.ECONOMY_FAILED)]


UNREADABLE = "BookUnreadable"


# ── the whole run ────────────────────────────────────────────────────────────────────────────────────

async def test_one_run_does_everything_and_another_moves_nothing():
    w = World(member(), member(SPONSOR), member(THIRD),
              tokens=(credit("a", 30, hero=THIRD), credit("b", 20, hero=THIRD), credit("c", 9)))
    await W.lend(w.economy, w.members, on=LATE)
    assert await w.run() == TickSummary(courses=3, heroes=2, charges=1, contracts=0, notices=0, sent=0)
    # 70 lent and 9 earned before the loan: 40 % of the 9 repaid 4, and the charge took the other 73 owed.
    assert (await W.balance(w.economy, HERO), await W.debt(w.economy, HERO)) == (2, 0)
    assert (await W.balance(w.economy, THIRD), await W.balance(w.economy, ROOT)) == (50, CEILING)
    assert await W.balance(w.economy, SPONSOR) == 500 - 70 + 77
    assert w.events.of("economy") == [{"scope": SCOPE, "action": action, "result": "ok", "n": n} for action, n in (
        ("mestre", 3), ("sincronizar", 2), ("sincronizar", 1), ("cobrar", 1), ("tique", 0))]
    keys = list(w.book.keys)
    assert keys == [f"mestre:{c}:{course_work_yield(n) + course_question_yield()}" for c, n in COURSES.items()] \
        + ["cria:a", "cria:b", "cria:c", f"cob:{HERO}:4"]
    assert await w.run() == TickSummary(heroes=2) and w.book.keys == keys
    assert w.events.of(T.ECONOMY_FAILED) == []


async def test_two_runs_at_once_do_the_work_of_one():
    w = World(member(), member(SPONSOR), member(THIRD),
              tokens=(credit("a", 30, hero=THIRD), credit("c", 9), credit("d", 5)))
    await W.lend(w.economy, w.members, on=LATE)
    await W.lend(w.economy, w.members, protege=THIRD, sponsor=SPONSOR, on=LATE, saved=False)
    w.rules(due_days=5)
    w.limits(per_day=9, spacing_s=0)
    runs = await asyncio.gather(*(w.run(send=True) for _ in range(4)))
    assert sum(r.courses for r in runs) == 3 and sum(r.contracts for r in runs) == 1
    assert sum(r.charges for r in runs) == 2 and all(r.unbooked == r.held == 0 for r in runs)
    assert len(w.book.keys) == len(set(w.book.keys)) == 3 + 3 + 2
    assert await W.balance(w.economy, ROOT) == CEILING
    total = sum([await W.balance(w.economy, h) for h in (HERO, SPONSOR, THIRD)])
    assert total == 2 * 500 + 30 + 9 + 5                # what was lent and repaid only changed hands
    assert len(w.channel.sent) == len({m[1] for m in w.channel.sent}) == sum(r.sent for r in runs)


async def test_a_run_and_a_purchase_at_once_do_not_spend_the_same_tokens():
    from cogno_praxis.league import economy_chat as C
    w = World(tokens=(credit("a", 3_000),))
    await W.lend(w.economy, w.members, on=LATE)

    async def buys() -> "str | None":
        return await C.reply("x", scope=SCOPE, contact=f"contact-{HERO}", config=W.config(), economy=w.economy,
                             members=w.members, tokens=w.tokens, texts=marker_texts(C.TEXTS), language="en",
                             command=lambda _t: C.EconomyCommand(C.EconomyAction.BUY, "kites"),
                             root_account=W.root_account, defaults=W.DEFAULTS, protege_hops=2, now=W.at)

    await asyncio.gather(buys(), w.run(), buys(), w.run())
    price = B.course_price(B.economy_config(W.config(), defaults=W.DEFAULTS), "kites")
    bought = f"preco:{HERO}:kites" in w.book.keys
    assert await W.balance(w.economy, HERO) == 70 + 3_000 - 77 - (price if bought else 0)
    assert await W.debt(w.economy, HERO) == 0 and w.book.keys.count("cria:a") == 1


# ── whose it is, and when ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data", [None, {}, W.config(enabled=False), W.config(enabled=1), {"economy": None},
                                  W.config(catalog="x")], ids=["none", "empty", "off", "one", "null", "crooked"])
async def test_a_company_without_an_economy_is_one_read(data):
    w = World(tokens=(credit("a"),))
    w.configs.data = {} if data is None else {SCOPE: data}
    w.members.broken, w.tokens.broken, w.sends.broken = {"loans"}, {"credits_since"}, {"of_kind"}
    assert await w.run() == TickSummary() and w.economy.books == {} and w.events.told == []


async def test_one_company_does_not_touch_another():
    w = World(member(), member(SPONSOR), member(scope=OTHER), member(SPONSOR, scope=OTHER),
              tokens=(credit("a", 30), credit("a", 7, scope=OTHER)))
    w.rules(OTHER)
    await W.lend(w.economy, w.members, on=LATE, scope=OTHER)
    await w.run()
    assert await W.balance(w.economy, HERO) == 30 and await W.debt(w.economy, HERO, scope=OTHER) == 77
    assert w.economy.ledger(OTHER).keys == []
    await w.run(OTHER)
    assert await W.debt(w.economy, HERO, scope=OTHER) == 0 and await W.balance(w.economy, HERO) == 30


async def test_a_configuration_or_a_row_of_another_company_is_not_used():
    w = World(member(), member(SPONSOR), tokens=(credit("a", 30),))

    async def read(scope):
        return StoredConfig(OTHER, W.config())

    with pytest.raises(LeagueDataError):
        await w.run(config=type("C", (), {"read": staticmethod(read)})())
    assert w.economy.books == {}

    async def credits_since(scope, since):
        return [credit("b", 30, scope=OTHER), credit("c", 30, hero=THIRD), credit("d", -1), credit("e", "30")]

    w.tokens.credits_since = credits_since
    w.members.stray = [replace(await W.lend(w.economy, w.members, on=LATE), scope=OTHER)]
    out = await w.run()
    assert (out.heroes, out.unbooked, out.charges) == (1, 3, 1)
    assert await W.balance(w.economy, HERO) == 0 and await W.balance(w.economy, THIRD) == 30
    assert w.failures() == [("loans", UNREADABLE), ("tokens", UNREADABLE)]


@pytest.mark.parametrize("scope, now", [("", None), (" ", None), (None, None), (SCOPE, datetime(2031, 3, 9, 10))],
                         ids=["empty", "blank", "none", "no_zone"])
async def test_a_run_says_whose_it_is_and_in_what_zone(scope, now):
    w = World()
    w.now = now or w.now
    with pytest.raises(LeagueDataError):
        await w.run(scope)
    assert w.economy.books == {}


@pytest.mark.parametrize("change", [
    {"hours": (9, 9)}, {"hours": (20, 9)}, {"hours": (-1, 9)}, {"hours": (9, 25)}, {"hours": (9.5, 20)},
    {"hours": (9, 20.5)}, {"hours": (True, 20)}, {"send": True, "sender": None},
], ids=["empty", "backwards", "below", "above", "half", "half_end", "bool", "no_channel"])
def test_a_run_that_cannot_be_is_not_built(change):
    with pytest.raises(ValueError):
        World().tick(**change)


def test_the_texts_are_there_from_the_start():
    assert [(s.key, s.audience, s.fields, s.editable) for s in T.TEXTS] == [
        ("economy.due", "private", ("charged", "debt"), True)]
    with pytest.raises(PackRefused):
        World().tick(texts=Texts([], {"en": {}}, {"en": MarkerWords()}, languages=["en"]))


@pytest.mark.parametrize("method", ["loans", "credits_since", "by_hero", "of_kind", "read"])
async def test_a_store_that_is_down_stops_the_run_and_the_next_one_goes_on(method):
    w = World(tokens=(credit("a", 30),))
    await W.lend(w.economy, w.members, on=LATE)
    await W.purse(w.economy, HERO, -40)                # not enough to repay, so there is somebody to tell
    stores = (w.members, w.tokens, w.sends, w.configs)
    for store in stores:
        store.broken = {method}
    with pytest.raises(ConnectionError):
        await w.run(send=True)
    for store in stores:
        store.broken = set()
    out = await w.run(send=True)
    assert out.sent == 1 and out.unbooked == 0 and await W.debt(w.economy, HERO) == 77 - 12 - 48


async def test_a_run_with_nobody_overdue_does_not_read_the_ledger_of_sends():
    w = World(tokens=(credit("a", 30),))
    await W.lend(w.economy, w.members)
    w.sends.broken = {"of_kind"}
    assert (await w.run(send=True)).heroes == 1


# ── the root member ──────────────────────────────────────────────────────────────────────────────────

async def test_the_root_member_is_credited_only_with_what_grew():
    w = World()
    assert (await w.run()).courses == 3 and w.economy.locked == [(SCOPE, ROOT)]
    w.rules(catalog=[{"course": "knots", "steps": 2}, {"course": "kites", "steps": 6}])
    assert (await w.run()).courses == 1
    assert await W.balance(w.economy, ROOT) == CEILING + course_work_yield(6) - course_work_yield(4)
    w.configs.data[SCOPE] = {**W.config(), "root": None}
    assert (await w.run()).courses == 0 and w.failures() == []


async def test_two_runs_over_two_catalogues_credit_the_larger_one():
    w = World()
    small, large = W.config(), W.config(catalog=[{"course": c, "steps": 9} for c in COURSES])

    async def one(data):
        await w.run(config=W.Configs(**{SCOPE: data}))

    await asyncio.gather(one(small), one(large), one(small), one(large))
    assert await W.balance(w.economy, ROOT) == 3 * (course_work_yield(9) + course_question_yield())


@pytest.mark.parametrize("account", ["", "divida:9", "heroi:0", "heroi:x", 9])
async def test_an_account_that_is_not_a_heros_is_credited_with_nothing(account):
    w = World(tokens=(credit("a", 30),))
    out = await w.run(root_account=lambda data: account)
    assert (out.courses, out.heroes) == (0, 1) and w.failures() == [("root", UNREADABLE)]
    assert w.book.keys == ["cria:a"]


async def test_a_catalogue_that_cannot_be_read_off_the_book_stops_only_the_root():
    w = World(tokens=(credit("a", 30),))
    w.book.lies = {B.catalog_account("knots"): None}
    out = await w.run()
    assert (out.courses, out.heroes, out.held) == (0, 1, 0) and w.failures() == [("root", UNREADABLE)]
    assert await W.balance(w.economy, ROOT) == 0


# ── the credits ──────────────────────────────────────────────────────────────────────────────────────

async def test_the_credits_are_asked_from_the_day_the_economy_began():
    w = World()
    await w.run()
    w.rules(since=None)
    await w.run()
    assert w.tokens.asked == [(SCOPE, "2031-01-05"), (SCOPE, B.EPOCH.isoformat())]


async def test_a_credit_the_book_refuses_is_counted_until_it_goes_in():
    w = World(tokens=(credit("a", 30), credit("b", 20, hero=THIRD)))
    post = w.book.post

    async def refuses(key, *args, **kw):
        if key == "cria:a":
            raise B.LedgerError("refused")
        return await post(key, *args, **kw)

    w.book.post = refuses
    assert (await w.run()).unbooked == 1
    assert [e["n"] for e in w.events.of("economy") if e["action"] == B.ACTION_TICK] == [1]
    w.book.post = post
    assert (await w.run()).unbooked == 0 and await W.balance(w.economy, HERO) == 30


async def test_an_event_that_was_paid_to_somebody_else_is_not_in_the_book_for_this_one():
    w = World(tokens=(credit("a", 30), credit("a", 30, hero=THIRD)))
    assert (await w.run()).unbooked == 1
    assert sorted([await W.balance(w.economy, HERO), await W.balance(w.economy, THIRD)]) == [0, 30]


async def test_a_credit_with_no_day_is_of_the_day_of_the_run():
    w = World(tokens=(credit("a", 30, day=None),))
    w.now = W.at(days=40)
    await w.run()
    assert (await w.book.true.posting("cria:a")).on == "2031-04-18"


# ── the terms that were lost ─────────────────────────────────────────────────────────────────────────

async def test_the_terms_that_were_lost_are_written_again_and_the_credits_repay():
    w = World(tokens=(credit("a", 30, day="2031-03-05T12:00:00+00:00"),))
    lost = await W.lend(w.economy, w.members, saved=False)
    assert (await w.run()).contracts == 1
    assert w.members.rows[SCOPE, HERO].loan == lost and lost.sponsor == SPONSOR
    assert (await W.debt(w.economy, HERO), await W.balance(w.economy, HERO)) == (65, 88)
    assert await w.run() == TickSummary(heroes=1)


def test_a_run_shows_nothing_of_what_it_holds():
    assert T._Run.__repr__ is object.__repr__


async def test_a_member_nobody_knows_does_not_stop_the_others():
    w = World(member(THIRD), member(SPONSOR), tokens=(credit("a", 30), credit("b", 20, hero=THIRD)))
    await W.lend(w.economy, w.members)
    out = await w.run()
    assert (out.contracts, out.heroes, out.held, out.unbooked) == (0, 1, 1, 1)
    assert await W.balance(w.economy, THIRD) == 20


async def test_terms_somebody_else_wrote_first_are_the_ones_used():
    w = World(tokens=(credit("a", 30),))
    loan = await W.lend(w.economy, w.members, saved=False)
    theirs = replace(loan, terms=replace(loan.terms, repay_pct=100))

    async def save_loan(scope, protege, _loan):
        w.members.change(protege, loan=theirs)
        return False

    w.members.save_loan = save_loan
    assert (await w.run()).contracts == 0 and await W.debt(w.economy, HERO) == 47


CROOKED_POSTINGS = {
    "no_lender": lambda legs: [*legs[1:], B.Leg("x", -70)],
    "two_lenders": lambda legs: [B.Leg(B.hero_account(SPONSOR), -30), B.Leg(B.hero_account(ROOT), -40), *legs[1:]],
    "debt_from_elsewhere": lambda legs: [*legs[:3], B.Leg("x", -77)],
    "more_than_was_lent": lambda legs: [legs[0], B.Leg(B.hero_account(HERO), 71), legs[2],
                                        B.Leg(B.DEBTS_ACCOUNT, -78)],
    "extra_leg": lambda legs: [*legs, B.Leg("x", 5), B.Leg("y", -5)],
    "split_leg": lambda legs: [legs[0], legs[1], B.Leg(B.debt_account(HERO), 70), B.Leg(B.debt_account(HERO), 7),
                               legs[3]],
    "nothing_lent": lambda legs: [B.Leg(legs[0].account, 0), B.Leg(legs[1].account, 0), *legs[2:]],
    "nothing_to_repay": lambda legs: [*legs[:2], B.Leg(legs[2].account, 0), B.Leg(legs[3].account, 0)],
    "each_leg_twice": lambda legs: [*legs, *legs],
    "lender_was_paid": lambda legs: [B.Leg(legs[0].account, 70), B.Leg(legs[1].account, -70), *legs[2:]],
    "debt_below_zero": lambda legs: [*legs[:2], B.Leg(legs[2].account, -77), B.Leg(legs[3].account, 77)],
    "backwards": lambda legs: [B.Leg(leg.account, -leg.amount) for leg in legs],
    "nothing_owed": lambda legs: legs[:2],
}


@pytest.mark.parametrize("crook", CROOKED_POSTINGS.values(), ids=list(CROOKED_POSTINGS))
async def test_a_posting_that_is_not_a_loan_leaves_the_member_for_a_person(crook):
    w = World(member(), member(SPONSOR), tokens=(credit("a", 30), credit("b", 20, hero=THIRD)))
    legs = [B.Leg(B.hero_account(SPONSOR), -70), B.Leg(B.hero_account(HERO), 70),
            B.Leg(B.debt_account(HERO), 77), B.Leg(B.DEBTS_ACCOUNT, -77)]
    await w.book.true.post(B.loan_key(HERO), crook(legs), "", DAY)
    out = await w.run()
    assert (out.contracts, out.heroes, out.held, out.unbooked) == (0, 1, 1, 1)
    assert w.members.rows[SCOPE, HERO].loan is None and w.failures() == [("tick", UNREADABLE)]
    assert await W.balance(w.economy, THIRD) == 20


async def test_a_loan_of_one_token_without_a_return_is_a_loan():
    w = World(tokens=(credit("a", 1, day="2031-03-05T12:00:00+00:00"),))
    w.rules(loan=1, return_pct=0, repay_pct=100)
    loan = await W.lend(w.economy, w.members, saved=False, rules=W.config(loan=1, return_pct=0, repay_pct=100))
    assert (loan.terms.principal, loan.terms.owed) == (1, 1)
    assert (await w.run()).contracts == 1 and w.members.rows[SCOPE, HERO].loan == loan
    assert await W.debt(w.economy, HERO) == 0


@pytest.mark.parametrize("day", ["soon", "", None], ids=["word", "empty", "none"])
async def test_a_posting_without_a_readable_day_is_not_dated_today(day):
    w = World(tokens=(credit("a", 30),))
    await W.lend(w.economy, w.members, saved=False)
    posting = w.book.posting

    async def undated(key):
        found = await posting(key)
        return replace(found, on=day) if found is not None and key == B.loan_key(HERO) else found

    w.book.posting = undated
    out = await w.run()
    assert (out.contracts, out.held, w.members.rows[SCOPE, HERO].loan) == (0, 1, None)
    assert await W.debt(w.economy, HERO) == 77 and "cria:a" not in w.book.keys


# ── the overdue loans ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("days, charged", [(20, 0), (21, 1)])
async def test_a_loan_is_charged_from_the_day_after_it_is_due(days, charged):
    w = World()
    await W.lend(w.economy, w.members, on=W.TODAY - timedelta(days=days))
    assert (await w.run()).charges == charged
    assert await W.debt(w.economy, HERO) == 77 - 70 * charged


async def test_a_debt_of_one_token_is_charged_and_told():
    w = World(member(), member(SPONSOR), member(THIRD))
    rules = W.config(loan=1, return_pct=0)
    for hero in (HERO, THIRD):
        await W.lend(w.economy, w.members, protege=hero, on=LATE, rules=rules)
    await W.purse(w.economy, THIRD, -1)
    assert (await w.run(send=True))[2:6] == (1, 0, 1, 1)
    assert w.channel.sent == [(SCOPE, f"contact-{THIRD}", says("economy.due", charged="0", debt="1"))]


async def test_a_debtor_is_charged_again_only_for_what_came_in():
    w = World()
    await W.lend(w.economy, w.members, on=LATE)
    assert (await w.run()).charges == 1 and (await w.run()).charges == 0
    assert (await W.balance(w.economy, HERO), await W.debt(w.economy, HERO)) == (0, 7)
    await W.purse(w.economy, HERO, 4)
    assert (await w.run()).charges == 1
    await W.purse(w.economy, HERO, 9, key="more")
    assert (await w.run()).charges == 1 and (await w.run()).charges == 0
    assert (await W.balance(w.economy, HERO), await W.debt(w.economy, HERO)) == (6, 0)
    assert [k for k in w.book.keys if k.startswith("cob:")] == [f"cob:{HERO}:{n}" for n in (0, 70, 74)]
    assert await W.balance(w.economy, SPONSOR) == 500 - 70 + 77


async def test_a_debt_is_only_paid_to_who_lent_it():
    w = World(member(), member(SPONSOR), member(THIRD))
    loan = await W.lend(w.economy, w.members, on=LATE)
    crooked = (replace(loan, sponsor=THIRD), replace(loan, sponsor=HERO), replace(loan, sponsor=0),
               replace(loan, terms=replace(loan.terms, owed=70)), replace(loan, terms=replace(loan.terms, owed=100)),
               replace(loan, terms=replace(loan.terms, due_on=None)))
    for stored in crooked:
        w.members.change(HERO, loan=stored)
        w.events.told = []
        out = await w.run(send=True)
        assert (out.charges, out.held, out.notices) == (0, 1, 0) and w.failures() == [("tick", UNREADABLE)]
    assert await W.balance(w.economy, HERO) == 70 and w.channel.sent == []
    w.members.change(HERO, loan=loan)
    assert (await w.run()).charges == 1


async def test_a_debt_that_cannot_be_read_holds_the_credits_of_a_member_without_a_loan():
    w = World(tokens=(credit("a", 30), credit("b", 20, hero=THIRD)))
    w.book.lies = {B.debt_account(HERO): None}
    out = await w.run()
    assert (out.heroes, out.held, out.unbooked, w.failures()) == (1, 1, 1, [("tick", UNREADABLE)])


@pytest.mark.parametrize("answer", [None, float("nan"), 70.0, "70", True, -1],
                         ids=["none", "nan", "float", "text", "yes", "below_zero"])
@pytest.mark.parametrize("account", [B.hero_account(HERO), B.debt_account(HERO)], ids=["balance", "debt"])
async def test_a_member_whose_balance_cannot_be_read_does_not_stop_the_others(account, answer):
    w = World(member(), member(SPONSOR), member(THIRD), tokens=(credit("b", 5, hero=THIRD),))
    await W.lend(w.economy, w.members, on=LATE)
    await W.lend(w.economy, w.members, protege=THIRD, on=LATE)
    w.book.lies = {account: answer}
    out = await w.run(send=True)
    assert (out.charges, out.held) == (1, 1) and w.failures() == [("tick", UNREADABLE)]
    assert await W.debt(w.economy, HERO) == 77 and await W.balance(w.economy, HERO) == 70
    assert await W.debt(w.economy, THIRD) == 77 - 5 - 70 and len(w.channel.sent) == 1
    assert w.channel.sent[0][1] == f"contact-{THIRD}"


# ── the notice ───────────────────────────────────────────────────────────────────────────────────────

async def debtor(w: World) -> World:
    await W.lend(w.economy, w.members, on=LATE)
    return w


async def test_the_notice_is_counted_and_not_sent_until_the_application_says():
    w = await debtor(World())
    for send in (False, 1, "true", None):
        out = await w.run(send=send)
        assert (out.notices, out.sent) == (1, 0)
    assert w.channel.sent == [] and w.sends.lines == []


async def test_a_channel_alone_sends_nothing():
    w = await debtor(World())
    out = await EconomyTick(config=w.configs, economy=w.economy, members=w.members, tokens=w.tokens, ledger=w.sends,
                            texts=marker_texts(T.TEXTS), language="en", now=W.at, root_account=W.root_account,
                            defaults=W.DEFAULTS, hours=(0, 24), sender=w.channel).run(SCOPE)
    assert (out.notices, out.sent, w.channel.sent) == (1, 0, [])


async def test_who_owes_is_told_once_a_day_with_what_this_run_took():
    w = await debtor(World())
    assert await w.run(send=True) == TickSummary(courses=3, charges=1, notices=1, sent=1)
    assert w.channel.sent == [(SCOPE, f"contact-{HERO}", says("economy.due", charged="70", debt="7"))]
    line = w.sends.lines[0]
    assert (line.kind, line.ref, line.day, line.channel, line.contact, line.ok, line.sent_at) == (
        "aviso_vencimento", f"{HERO}:{DAY}", DAY, "whatsapp", f"contact-{HERO}", True, w.now.isoformat())
    assert await w.run(send=True) == TickSummary() and len(w.channel.sent) == 1
    w.now += timedelta(days=1)
    assert (await w.run(send=True)).sent == 1
    assert w.channel.sent[-1][-1] == says("economy.due", charged="0", debt="7")


@pytest.mark.parametrize("answers", [(Delivery.REFUSED,), (Delivery.UNSURE,), (TimeoutError("contact-secret"),),
                                     (None,), (True,)], ids=["refused", "unsure", "raised", "none", "true"])
async def test_a_notice_that_did_not_arrive_is_not_tried_again_that_day(answers):
    w = await debtor(World(answers=answers))
    for minutes in (0, 60, 240):
        w.now = W.at(12) + timedelta(minutes=minutes)
        assert (await w.run(send=True))[4:6] == (1, 0)
    assert len(w.channel.sent) == 1
    ref = f"{HERO}:{DAY}" + ("|refused" if answers == (Delivery.REFUSED,) else "")
    assert w.sends.seen() == [(SENT_DUE_NOTICE, ref, False)]
    w.now, w.channel.answers = W.at(12, days=1), [Delivery.DELIVERED]
    assert (await w.run(send=True)).sent == 1 and len(w.channel.sent) == 2


async def test_a_notice_another_run_has_in_hand_is_not_sent():
    w = await debtor(World())

    async def another():
        w.channel.before = None
        assert (await w.run(send=True)).sent == 0

    w.channel.before = another
    assert (await w.run(send=True)).sent == 1 and len(w.channel.sent) == 1


@pytest.mark.parametrize("hour, sent", [(8, 0), (9, 1), (19, 1), (20, 0)])
async def test_the_notices_go_out_between_two_hours(hour, sent):
    w = await debtor(World())
    w.now = W.at(hour)
    out = await w.run(send=True)
    assert (out.notices, out.sent, len(w.channel.sent)) == (1, sent, sent)


@pytest.mark.parametrize("hour", [0, 23])
async def test_the_notices_may_go_out_the_whole_day(hour):
    w = await debtor(World())
    w.now = W.at(hour)
    assert (await w.run(send=True, hours=(0, 24))).sent == 1


async def two_debtors() -> World:
    w = World(member(), member(SPONSOR), member(THIRD))
    await W.lend(w.economy, w.members, on=LATE)
    await W.lend(w.economy, w.members, protege=THIRD, on=LATE)
    return w


async def test_the_notices_keep_the_pause_the_limit_and_the_spacing_of_the_league():
    w = await two_debtors()
    w.limits(per_day=9, spacing_s=0, paused=True)
    assert (await w.run(send=True))[4:6] == (2, 0)
    w.limits(per_day=1, spacing_s=0)
    assert (await w.run(send=True))[4:6] == (2, 1)
    assert (await w.run(send=True))[4:6] == (1, 0)
    w.limits(per_day=9, spacing_s=600)
    w.now += timedelta(seconds=599)
    assert (await w.run(send=True))[4:6] == (1, 0)
    w.now += timedelta(seconds=1)
    assert (await w.run(send=True))[4:6] == (1, 1) and len(w.channel.sent) == 2


async def test_the_spacing_and_the_limit_hold_inside_one_run_and_count_what_others_sent():
    w = await two_debtors()
    w.limits(per_day=9, spacing_s=60)
    assert (await w.run(send=True)).sent == 1 and len(w.channel.sent) == 1
    w = await two_debtors()
    w.sends.add(Sent(SCOPE, "-", SENT_TERM, DAY, ref="x"), at=W.at(9).isoformat(), ok=True)
    w.sends.add(Sent(OTHER, "-", SENT_TERM, DAY, ref="x"), at=W.at(9).isoformat(), ok=True)
    w.limits(per_day=2, spacing_s=0)
    assert (await w.run(send=True)).sent == 1


async def test_a_refused_notice_spends_the_spacing_but_not_the_limit():
    w = await two_debtors()
    w.limits(per_day=1, spacing_s=0)
    w.channel.answers = [Delivery.REFUSED, Delivery.DELIVERED]
    assert (await w.run(send=True)).sent == 1 and len(w.channel.sent) == 2
    w = await two_debtors()
    w.limits(per_day=1, spacing_s=60)
    w.channel.answers = [Delivery.REFUSED, Delivery.DELIVERED]
    assert (await w.run(send=True)).sent == 0 and len(w.channel.sent) == 1


@pytest.mark.parametrize("change", [{"contact": ""}, {"state": STATE_BLOCKED}, {"exit": Exit(SCOPE, THIRD, "left")}],
                         ids=["no_contact", "blocked", "left"])
async def test_who_cannot_be_written_to_or_left_is_not_written_to(change):
    w = await two_debtors()
    w.members.change(THIRD, **change)          # the first of the two, by hero
    w.limits(per_day=9, spacing_s=60)          # nobody was written to, so the spacing does not run
    out = await w.run(send=True)
    assert (out.notices, out.sent) == (2, 1) and [m[1] for m in w.channel.sent] == [f"contact-{HERO}"]
    assert [ref for _k, ref, _ok in w.sends.seen()] == [f"{HERO}:{DAY}"]


async def test_the_notice_goes_to_the_member_that_was_asked_for():
    w = await debtor(World())
    for stranger in (member(THIRD), member(scope=OTHER), None):
        async def by_hero(scope, hero, stranger=stranger):
            return stranger
        w.members.by_hero = by_hero
        assert (await w.run(send=True)).sent == 0
    assert w.channel.sent == [] and w.sends.lines == []


async def test_a_line_without_a_channel_and_a_ledger_of_another_company():
    w = await debtor(World(member(channel=""), member(SPONSOR)))
    await w.run(send=True)
    assert w.sends.lines[0].channel == "-"

    async def of_kind(scope, kind):
        return [replace(w.sends.lines[0], scope=OTHER)]

    w.sends.of_kind = of_kind
    with pytest.raises(LeagueDataError):
        await w.run(send=True)
    assert len(w.channel.sent) == 1


async def test_what_is_told_and_what_is_answered_never_say_who():
    w = World(tokens=(credit("a", 30), credit("z", -4)), answers=(TimeoutError("Ana Prado"),))
    await W.lend(w.economy, w.members, on=LATE)
    out = await w.run(send=True)
    w.members.change(HERO, loan=None)
    w.book.lies = {B.debt_account(HERO): None}
    await w.run(send=True)
    told = repr(w.events.told) + repr(out)
    for secret in (str(HERO), hero_code(HERO), "contact-", "Ana", str(SPONSOR), "77"):
        assert secret not in told
    assert all(set(fields) in ({"scope", "action", "result", "n"}, {"scope", "where", "error"})
               for _, fields in w.events.told)
    assert await w.run(events=None) is not None
