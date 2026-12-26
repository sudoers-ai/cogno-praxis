"""``league.economy_chat``: what a member reads of their own tokens, and a course that is paid for once."""

from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime
from typing import Any

import pytest

from cogno_praxis.league import book as B
from cogno_praxis.league import economy_chat as C
from cogno_praxis.league.economy import course_work_yield, price
from cogno_praxis.league.economy_chat import EconomyAction, EconomyCommand
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import StatementState, discipline_token, hero_code, read_statement_code
from cogno_praxis.league.records import STATE_BLOCKED, STATE_PENDING_EMAIL, Exit
from cogno_praxis.league.texts import Texts
from cogno_praxis.league.tokens import BADGE, OPENING, REASON_EXTRA, REASON_QUESTION
from tests.unit import _league_economy as W
from tests.unit._league_economy import HERO, OTHER, ROOT, SCOPE, SPONSOR, THIRD, TODAY, credit, member
from tests.unit._league_marker import MarkerWords, marker_texts, says

KITES = price(course_work_yield(4), pct=50)
LAMPS = price(course_work_yield(5), pct=50)
NONE = "<filler none>"


def command(text: str) -> "EconomyCommand | None":
    """How this application writes the commands."""
    verb, _, course = text.partition(" ")
    if verb == "purchase":
        return EconomyCommand(EconomyAction.BUY, course or None)
    return {"funds": EconomyCommand(EconomyAction.BALANCE),
            "mine": EconomyCommand(EconomyAction.PROTEGES)}.get(text)


class World:
    def __init__(self, *people: Any, tokens: "tuple[Any, ...]" = ()) -> None:
        self.members = W.Members(*(people or (member(),)))
        self.tokens, self.economy, self.events = W.Tokens(*tokens), W.Economy(), W.Events()
        self.texts = marker_texts(C.TEXTS)
        self.ask = {"scope": SCOPE, "contact": f"contact-{HERO}", "config": W.config(), "language": "en",
                    "command": command, "root_account": W.root_account, "defaults": W.DEFAULTS,
                    "protege_hops": 2, "now": W.at}

    async def say(self, text: str, **kw: Any) -> "str | None":
        given = {"economy": self.economy, "members": self.members, "tokens": self.tokens, "texts": self.texts,
                 "events": self.events, **self.ask, **kw}
        return await C.reply(text, **given)

    @property
    def book(self) -> W.Ledger:
        return self.economy.ledger(SCOPE)


def code_of(answer: "str | None") -> str:
    assert answer is not None
    return answer.split("statement=")[1].rstrip(">")


def failures(world: World) -> "list[tuple[object, object]]":
    return [(e["where"], e["error"]) for e in world.events.of(C.ECONOMY_FAILED)]


# ── the declaration ──────────────────────────────────────────────────────────────────────────────────

def test_the_texts_say_who_reads_them_and_with_what():
    assert {s.key: s.fields for s in C.TEXTS} == {
        "economy.statement": ("balance", "free", "debt", "due", "course", "price", "statement"),
        "economy.proteges": ("proteges",), "economy.bought": ("course", "balance"),
        "economy.already_bought": ("course", "statement"), "economy.not_enough": ("course", "missing"),
        "economy.in_debt": (), "economy.course_free": ("course",), "economy.course_refused": ("course",)}
    assert {(s.audience, s.editable) for s in C.TEXTS} == {("private", True)}
    assert [action.value for action in EconomyAction] == ["balance", "proteges", "buy"]
    with pytest.raises(FrozenInstanceError):
        EconomyCommand(EconomyAction.BUY, "kites").course = "maps"  # type: ignore[misc]
    assert C._Turn.__repr__ is object.__repr__                   # it holds a contact


# ── an ordinary turn ─────────────────────────────────────────────────────────────────────────────────

ORDINARY = {
    "no_economy": ("funds", {"economy": None}), "no_command": ("hello", {}), "no_text": (None, {}),
    "no_such_command": ("funds", {"command": lambda text: EconomyCommand("buy", "kites")}),
    "off": ("funds", {"config": W.config(enabled=False)}), "on_text": ("funds", {"config": W.config(enabled="true")}),
    "no_block": ("funds", {"config": {}}), "no_config": ("funds", {"config": None}),
    "bad_catalog": ("funds", {"config": W.config(catalog=[{"course": "kites"}])}),
    "stranger": ("funds", {"contact": "contact-0"}), "no_contact": ("funds", {"contact": ""}),
    "of_another_company": ("funds", {"scope": OTHER}),
}


@pytest.mark.parametrize("text, change", ORDINARY.values(), ids=list(ORDINARY))
async def test_what_is_not_the_economys_is_an_ordinary_turn(text, change):
    w = World(tokens=(credit("k1"),))
    assert await w.say(text, **change) is None
    assert w.events.told == [] and w.economy.locked == [] and not any(b.keys for b in w.economy.books.values())


async def test_a_member_of_another_company_is_not_this_ones():
    w = World()

    async def by_contact(scope, contact):
        return member(scope=OTHER)

    w.members.by_contact = by_contact
    assert await w.say("funds") is None and w.economy.locked == []


@pytest.mark.parametrize("change", [
    {"state": STATE_PENDING_EMAIL}, {"state": STATE_BLOCKED}, {"exit": Exit(SCOPE, HERO, "left")},
], ids=["pending", "blocked", "left"])
async def test_only_an_active_member_is_answered_unless_the_application_says(change):
    w = World(member(**change), tokens=(credit("k1"),))
    for refused in ({}, {"any_state": False}, {"any_state": 1}, {"any_state": "true"}):
        assert await w.say("funds", **refused) is None
        assert await w.say("purchase kites", **refused) is None
    assert w.economy.locked == []
    assert "balance=30" in await w.say("funds", any_state=True)


@pytest.mark.parametrize("change", [
    {"scope": ""}, {"scope": " "}, {"scope": None}, {"now": lambda: datetime(2031, 3, 9)}, {"protege_hops": 0},
    {"protege_hops": True}, {"protege_hops": None},
], ids=["empty", "blank", "none", "no_zone", "no_hop", "hop_bool", "hop_none"])
async def test_a_call_that_does_not_say_whose_or_when_is_refused(change):
    w = World(tokens=(credit("k1"),))
    with pytest.raises(LeagueDataError):
        await w.say("funds", **change)
    assert w.economy.locked == []


# ── the balance ──────────────────────────────────────────────────────────────────────────────────────

async def test_the_balance_books_what_was_earned_and_says_it_with_its_code():
    w = World(tokens=(credit("k1", 30), credit("k2", 12, day="2030-12-01T08:00:00+00:00")))
    answer = await w.say("funds")
    code = code_of(answer)
    assert answer == says("economy.statement", balance="42", free="42", debt="0", due=NONE, course="kites",
                          price=str(KITES), statement=code)
    read = read_statement_code(code)
    assert (read.hero, read.day, read.balance, read.free, read.open_amount, read.due) == (HERO, TODAY, 42, 42,
                                                                                         0, None)
    assert (read.state, read.next_course, read.price) == (StatementState.NO_LOAN, discipline_token("kites"), KITES)
    assert (read.debtors, read.incoming, read.capacity) == (0, 0, 0)
    assert w.book.keys == ["cria:k2", "cria:k1"]                # the oldest first, by the key of its event
    assert w.economy.locked == [(SCOPE, HERO)]
    assert w.events.of("economy") == [
        {"scope": SCOPE, "action": "sincronizar", "result": "ok", "n": 2},
        {"scope": SCOPE, "action": "extrato", "result": "ok", "n": 1}]


async def test_asking_twice_books_a_credit_once_and_gives_the_same_code():
    w = World(tokens=(credit("k1", 30),))
    assert await w.say("funds") == await w.say("funds")
    assert await W.balance(w.economy, HERO) == 30 and w.book.keys == ["cria:k1"]


async def test_two_messages_at_once_book_a_credit_once():
    w = World(tokens=tuple(credit(f"k{n}", 5) for n in range(6)))
    first, second = await asyncio.gather(w.say("funds"), w.say("funds"))
    assert first == second and "balance=30" in first
    assert await W.balance(w.economy, HERO) == 30 and len(w.book.keys) == 6


#: ``EXTRATO-`` is pasted into the companion application: its bytes do not change.
async def test_the_statement_keeps_its_bytes():
    w = World(member(sponsor=SPONSOR, sponsor_confirmed=True), member(SPONSOR), tokens=(credit("k1", 30),))
    await W.lend(w.economy, w.members)
    assert code_of(await w.say("funds")) == GOLDEN


GOLDEN = "EXTRATO-2005GK23PA005G001E00423Q2WRXK00D900000001C2G"


async def test_a_debt_of_one_token_is_a_debt():
    rules = W.config(loan=1, return_pct=0)
    w = World(member(), member(SPONSOR), member(THIRD, sponsor=HERO, sponsor_confirmed=True))
    await W.lend(w.economy, w.members, rules=rules)
    await W.lend(w.economy, w.members, protege=THIRD, sponsor=HERO, rules=rules)
    read = read_statement_code(code_of(await w.say("funds")))
    assert (read.open_amount, read.state, read.debtors, read.incoming) == (1, StatementState.ON_TRACK, 1, 1)
    assert "<loan on_track>" in await w.say("mine")


@pytest.mark.parametrize("day, state", [(20, StatementState.ON_TRACK), (21, StatementState.IN_DEBT)])
async def test_an_open_loan_is_on_track_until_the_day_after_it_is_due(day, state):
    w = World(member(), member(SPONSOR))
    loan = await W.lend(w.economy, w.members, on=TODAY)
    answer = await w.say("funds", now=lambda: W.at(days=day))
    assert (loan.terms.principal, loan.terms.owed, loan.terms.due_on) == (70, 77, date(2031, 3, 29))
    assert answer.startswith("<economy.statement balance=70 course=kites debt=77 due=<day 2031-03-29> free=0 ")
    assert read_statement_code(code_of(answer)).state is state


async def test_a_credit_repays_the_open_loan_and_a_loan_that_is_over_is_paid():
    w = World(member(), member(SPONSOR), tokens=(credit("k1", 30, day="2031-03-05T12:00:00+00:00"),))
    await W.lend(w.economy, w.members)
    assert "balance=88 " in await w.say("funds")                       # 70 lent, 30 earned, 40 % of it repaid
    assert (await W.debt(w.economy, HERO), await W.balance(w.economy, SPONSOR)) == (65, 442)
    w.tokens.rows.append(credit("k2", 400, day="2031-03-06T12:00:00+00:00"))
    answer = await w.say("funds")
    read = read_statement_code(code_of(answer))
    assert (read.open_amount, read.state, read.due) == (0, StatementState.PAID, date(2031, 3, 21))
    assert "debt=0 due=<day 2031-03-21>" in answer and await W.balance(w.economy, SPONSOR) == 507


async def test_the_next_course_is_the_first_on_sale_that_is_not_free_nor_bought_and_has_a_price():
    w = World(tokens=(credit("k1", 3_000),))
    assert "course=kites " in await w.say("funds")
    await w.say("purchase kites")
    assert f"course=lamps debt=0 due={NONE} free={3_000 - KITES} price={LAMPS} " in await w.say("funds")
    unknown = W.config(order=["stars", "kites", "lamps"])              # «stars» is not in the catalogue
    assert "course=lamps " in await w.say("funds", config=unknown)
    await w.say("purchase lamps")
    answer = await w.say("funds")
    assert f"course={NONE} " in answer and " price=0 " in answer
    read = read_statement_code(code_of(answer))
    assert (read.next_course, read.price) == (None, 0)


async def test_the_statement_has_the_debts_of_the_proteges_of_this_company():
    w = World(member(), member(SPONSOR, sponsor=HERO, sponsor_confirmed=True),
              member(THIRD, sponsor=HERO, sponsor_confirmed=True), member(7, sponsor=HERO),
              member(9, sponsor=THIRD, sponsor_confirmed=True), member(8, sponsor=9, sponsor_confirmed=True))
    for hero in (SPONSOR, 7, 8):
        await W.lend(w.economy, w.members, protege=hero, sponsor=HERO)
    await W.lend(w.economy, w.members, protege=THIRD, sponsor=HERO, scope=OTHER)
    read = read_statement_code(code_of(await w.say("funds")))
    assert (read.debtors, read.incoming) == (1, 77)
    assert read.capacity == read.free // 70 and read.free == 3 * 500 - 3 * 70


# ── the protégés ─────────────────────────────────────────────────────────────────────────────────────

async def test_the_proteges_are_codes_and_states_and_never_a_name():
    people = [member(n, sponsor=HERO, sponsor_confirmed=True, name=f"Rui {n}") for n in (21, 22, 23, 24)]
    w = World(member(), *people)
    await W.lend(w.economy, w.members, protege=22, sponsor=HERO, on=date(2031, 3, 1))
    await W.lend(w.economy, w.members, protege=23, sponsor=HERO, on=date(2031, 2, 1))
    await W.lend(w.economy, w.members, protege=24, sponsor=HERO, on=date(2031, 2, 1))
    paid = w.members.rows[SCOPE, 24].loan
    await B.charge(w.book, protege=24, sponsor=HERO, loan_owed=paid.terms.owed)
    await W.purse(w.economy, 24, 50)
    await B.charge(w.book, protege=24, sponsor=HERO, loan_owed=paid.terms.owed)
    answer = await w.say("mine")
    states = {21: "no_loan", 22: "on_track", 23: "in_debt", 24: "paid"}
    assert answer == says("economy.proteges", proteges="\n".join(
        f"{hero_code(n)} \u2014 <loan {state}>" for n, state in states.items()))
    assert "Rui" not in answer and w.economy.locked == []


async def test_nobody_yet_and_how_far_down_the_application_looks():
    w = World(member(), member(SPONSOR, sponsor=THIRD, sponsor_confirmed=True), member(THIRD),
              member(7, sponsor=SPONSOR, sponsor_confirmed=True))
    assert await w.say("mine") == says("economy.proteges", proteges=NONE)
    assert await w.say("mine", no_proteges="(nobody)") == says("economy.proteges", proteges="(nobody)")
    w.members.change(THIRD, sponsor=HERO, sponsor_confirmed=True)
    nearest = f"{hero_code(THIRD)} \u2014 <loan no_loan>"
    assert await w.say("mine", protege_hops=1) == says("economy.proteges", proteges=nearest)    # the lowest it takes
    down = [hero_code(hero) for hero in (THIRD, SPONSOR, 7)]
    for hops in (2, 3):
        answer = await w.say("mine", protege_hops=hops)
        assert [code for code in down if code in answer] == down[:hops]


# ── a course ─────────────────────────────────────────────────────────────────────────────────────────

async def test_a_course_is_paid_to_the_root_member_and_only_once():
    w = World(tokens=(credit("k1", 1_000),))
    assert await w.say("purchase kites") == says("economy.bought", course="kites", balance=str(1_000 - KITES))
    assert await W.balance(w.economy, ROOT) == KITES and w.book.keys == ["cria:k1", f"preco:{HERO}:kites"]
    assert w.events.of("economy")[-1] == {"scope": SCOPE, "action": "comprar", "result": "ok", "n": 1}
    again = await w.say("purchase kites")
    assert again == says("economy.already_bought", course="kites", statement=code_of(again))
    assert read_statement_code(code_of(again)).balance == 1_000 - KITES
    assert await W.balance(w.economy, HERO) == 1_000 - KITES and len(w.book.keys) == 2


async def test_two_purchases_at_once_are_one():
    w = World(tokens=(credit("k1", 1_000),))
    answers = await asyncio.gather(*(w.say("purchase kites") for _ in range(4)))
    assert sorted(a.split()[0] for a in answers) == ["<economy.already_bought"] * 3 + ["<economy.bought"]
    assert (await W.balance(w.economy, HERO), await W.balance(w.economy, ROOT)) == (1_000 - KITES, KITES)


async def test_two_courses_at_once_do_not_spend_the_same_tokens():
    w = World(tokens=(credit("k1", KITES + LAMPS - 1),))
    answers = await asyncio.gather(w.say("purchase kites"), w.say("purchase lamps"))
    assert answers == [says("economy.bought", course="kites", balance=str(LAMPS - 1)),
                       says("economy.not_enough", course="lamps", missing="1")]


async def test_what_was_just_earned_pays_for_the_course_in_the_same_message():
    w = World()
    assert await w.say("purchase kites") == says("economy.not_enough", course="kites", missing=str(KITES))
    w.tokens.rows.append(credit("k1", KITES - 1))
    assert await w.say("purchase kites") == says("economy.not_enough", course="kites", missing="1")
    w.tokens.rows.append(credit("k2", 1))
    assert await w.say("purchase kites") == says("economy.bought", course="kites", balance="0")


async def test_only_the_free_part_of_a_balance_buys():
    w = World(member(), member(SPONSOR), tokens=(credit("k1", KITES, day="2031-02-01T12:00:00+00:00"),))
    await W.lend(w.economy, w.members)
    have, owe = 70 + KITES, 77
    missing = says("economy.not_enough", course="kites", missing=str(KITES - (have - owe)))
    assert await w.say("purchase kites") == missing


async def test_who_owes_past_the_day_buys_nothing():
    w = World(member(), member(SPONSOR))
    await W.lend(w.economy, w.members, on=date(2031, 2, 1))
    await W.purse(w.economy, HERO, 5_000)
    assert await w.say("purchase kites") == says("economy.in_debt")
    assert await W.balance(w.economy, HERO) == 5_070


async def test_a_course_that_is_free_or_not_on_sale_is_said_so():
    w = World(tokens=(credit("k1", 1_000),))
    assert await w.say("purchase knots") == says("economy.course_free", course="knots")
    for course in ("stars", "KITES", "a#b"):
        assert await w.say(f"purchase {course}") == says("economy.course_refused", course=course)
    assert await w.say("purchase") == says("economy.course_refused", course="")
    assert await W.balance(w.economy, HERO) == 1_000


async def test_with_nobody_to_pay_nothing_is_sold():
    w = World(tokens=(credit("k1", 1_000),))
    assert await w.say("purchase kites", config={**W.config(), "root": None}) is None
    assert await W.balance(w.economy, HERO) == 1_000 and failures(w) == []


@pytest.mark.parametrize("account", ["", "x", "heroi:", "heroi:0", "heroi:07", "heroi:-3", "heroi:٣",
                                     "heroi:1073741824", "divida:9", 9, " heroi:9", "heroi:9\n"])
async def test_the_price_is_only_paid_to_the_account_of_a_hero(account):
    w = World(tokens=(credit("k1", 1_000),))
    assert await w.say("purchase kites", root_account=lambda data: account) is None
    assert w.book.keys == [] and failures(w) == [("chat", "BookUnreadable")]


@pytest.mark.parametrize("root", [1, (1 << 30) - 1])
async def test_the_root_member_may_be_any_hero(root):
    w = World(tokens=(credit("k1", 1_000),))
    assert (await w.say("purchase kites", root_account=lambda data: B.hero_account(root))).startswith(
        "<economy.bought ")
    assert await W.balance(w.economy, root) == KITES


async def test_the_floor_of_the_book_holds_when_its_balance_was_wrong():
    w = World(tokens=(credit("k1", KITES - 1),))
    w.book.lies = {B.hero_account(HERO): 9_999}
    assert await w.say("purchase kites") is None
    assert await W.balance(w.economy, HERO) == KITES - 1 and f"preco:{HERO}:kites" not in w.book.keys


# ── what cannot be read ──────────────────────────────────────────────────────────────────────────────

NOT_A_BALANCE = {"none": None, "nan": float("nan"), "half": 1.5, "whole_float": 900.0, "text": "900", "yes": True,
                 "below_zero": -1, "down": ConnectionError("contact-secret")}


@pytest.mark.parametrize("text", ["funds", "purchase kites", "mine"])
@pytest.mark.parametrize("answer", NOT_A_BALANCE.values(), ids=list(NOT_A_BALANCE))
async def test_a_balance_that_cannot_be_read_says_nothing_and_sells_nothing(text, answer):
    w = World(member(), member(THIRD, sponsor=HERO, sponsor_confirmed=True))
    await W.purse(w.economy, HERO, 5_000)
    accounts = [B.debt_account(THIRD)] if text == "mine" else [B.hero_account(HERO), B.debt_account(HERO)]
    for account in accounts:
        w.book.lies, w.events.told = {account: answer}, []
        assert await w.say(text) is None
        error = type(answer).__name__ if isinstance(answer, Exception) else "BookUnreadable"
        assert failures(w) == [("chat", error)]
    assert await W.balance(w.economy, HERO) == 5_000 and w.book.keys == []


async def test_a_debt_with_no_readable_loan_is_neither_paid_nor_forgotten():
    w = World(member(), member(SPONSOR), tokens=(credit("k1", 1_000),))
    loan = await W.lend(w.economy, w.members, saved=False)
    crooked = {
        "lost": None, "of_another": replace(loan, hero=THIRD), "of_another_company": replace(loan, scope=OTHER),
        "another_lender": replace(loan, sponsor=THIRD), "self": replace(loan, sponsor=HERO),
        "another_sum": replace(loan, terms=replace(loan.terms, owed=78)),
        "less_than_is_owed": replace(loan, terms=replace(loan.terms, owed=1)),
        "no_day": replace(loan, terms=replace(loan.terms, due_on=None)),
        "an_hour": replace(loan, terms=replace(loan.terms, due_on=W.at()))}
    for name, stored in crooked.items():
        w.members.change(HERO, loan=stored)
        for text in ("funds", "purchase kites"):
            w.events.told = []
            assert (await w.say(text), failures(w)) == (None, [("chat", "BookUnreadable")]), name
    # The credit waits: booked now, it would never repay.
    assert (w.book.keys, await W.debt(w.economy, HERO)) == ([], 77)
    w.members.change(HERO, loan=loan)
    assert f"debt={77 - 77} " in await w.say("funds") and await W.balance(w.economy, SPONSOR) == 500 - 70 + 77


@pytest.mark.parametrize("lent", [False, True])
async def test_a_debt_the_loan_does_not_explain_is_not_repaid(lent):
    w = World(member(), member(SPONSOR), tokens=(credit("k1", 1_000),))
    loan = await W.lend(w.economy, w.members, scope=SCOPE if lent else OTHER, saved=False)
    w.members.change(HERO, loan=replace(loan, scope=SCOPE))
    await w.book.true.post("x", [B.Leg(B.debt_account(HERO), 77), B.Leg("x", -77)])
    assert await w.say("funds") is None and failures(w) == [("chat", "BookUnreadable")]
    assert w.book.keys == []


async def test_a_protege_who_cannot_be_read_is_not_said_to_owe_nothing():
    w = World(member(), member(THIRD, sponsor=HERO, sponsor_confirmed=True))
    await W.lend(w.economy, w.members, protege=THIRD, sponsor=HERO, saved=False)
    assert await w.say("mine") is None and failures(w) == [("chat", "BookUnreadable")]


async def test_a_row_that_is_not_the_proteges_is_not_theirs():
    w = World(member(), member(THIRD, sponsor=HERO, sponsor_confirmed=True))
    assert "no_loan" in await w.say("mine")
    for row in (None, member(THIRD, scope=OTHER), member(SPONSOR)):
        async def by_hero(scope, hero, row=row):
            return row
        w.members.by_hero, w.events.told = by_hero, []
        assert await w.say("mine") is None and failures(w) == [("chat", "BookUnreadable")]


@pytest.mark.parametrize("method, text", [("by_contact", "funds"), ("confirmed_proteges", "funds"),
                                          ("confirmed_proteges", "mine"), ("by_hero", "mine")])
async def test_a_store_that_is_down_is_an_ordinary_turn_and_is_told_by_the_class_alone(method, text):
    w = World(member(), member(THIRD, sponsor=HERO, sponsor_confirmed=True))
    w.members.broken = {method}
    assert await w.say(text) is None
    assert w.events.of(C.ECONOMY_FAILED) == [{"scope": SCOPE, "where": "chat", "error": "ConnectionError"}]
    assert await w.say(text, events=None) is None


async def test_when_the_tokens_are_down_the_book_still_answers():
    w = World(tokens=(credit("k1", 30),))
    await W.purse(w.economy, HERO, 8)
    w.tokens.broken = {"of_hero"}
    assert "balance=8 " in await w.say("funds") and failures(w) == [("tokens", "ConnectionError")]
    w.tokens.broken = set()
    assert "balance=38 " in await w.say("funds")


async def test_a_credit_of_somebody_else_or_of_no_sensible_worth_is_not_booked():
    w = World()
    rows = {"another_hero": credit("a", hero=THIRD), "another_company": credit("b", scope=OTHER),
            "below_zero": credit("c", -5), "too_much": credit("d", 1 << 14), "text": credit("e", "30"),
            "nan": credit("f", float("nan")), "yes": credit("g", True), "none": credit("h", None)}

    async def of_hero(scope, hero):
        return [row, credit("good", (1 << 14) - 1)]

    w.tokens.of_hero = of_hero
    for name, row in rows.items():
        w.events.told = []
        assert "balance=16383 " in await w.say("funds"), name
        assert failures(w) == [("tokens", "BookUnreadable")], name
    assert w.book.keys == ["cria:good"] and await W.balance(w.economy, THIRD) == 0


async def test_what_is_no_credit_is_not_booked_and_is_no_mistake():
    extra = credit("a", 30, reason=REASON_EXTRA)
    rows = (extra, replace(extra, kind=BADGE, event_key="b"), replace(credit("c"), kind=OPENING),
            credit("d", hero=HERO, reason=REASON_QUESTION), credit("e", 0), credit(""))
    w = World(tokens=rows)
    assert "balance=30 " in await w.say("funds")
    assert w.book.keys == ["cria:d", "cria:e"] and failures(w) == []


@pytest.mark.parametrize("day", ["", None, "yesterday", "2031-13-40"], ids=["empty", "none", "word", "no_day"])
async def test_a_credit_with_no_readable_day_is_of_today_in_the_company(day):
    w = World(member(), member(SPONSOR), tokens=(credit("k1", 30, day=day),))
    await W.lend(w.economy, w.members, on=date(2031, 3, 1))
    await w.say("funds", now=lambda: W.at(days=30))                     # past the day, so all of it repays
    posted = await w.book.true.posting("cria:k1")
    assert posted.on == "2031-04-08" and await W.debt(w.economy, HERO) == 47


async def test_a_text_that_fails_after_a_purchase_leaves_it_bought():
    w = World(tokens=(credit("k1", 1_000),))

    class Own:
        async def read(self, scope, key, language):
            raise TimeoutError("Ana Prado")

    assert await w.say("purchase kites", texts=marker_texts(C.TEXTS, own=Own())) is None
    assert failures(w) == [("chat", "TimeoutError")]
    assert (await w.say("purchase kites")).startswith("<economy.already_bought course=kites ")
    assert await W.balance(w.economy, HERO) == 1_000 - KITES


async def test_a_package_without_the_texts_books_nothing():
    w = World(tokens=(credit("k1", 1_000),))
    empty = Texts([], {"en": {}}, {"en": MarkerWords()}, languages=["en"])
    assert await w.say("purchase kites", texts=empty) is None
    assert failures(w) == [("chat", "PackRefused")] and w.book.keys == []


async def test_what_is_told_has_no_member_in_it():
    w = World(member(), member(SPONSOR), tokens=(credit("k1", 1_000), credit("x", -4)))
    await W.lend(w.economy, w.members)
    for text in ("funds", "purchase kites", "purchase kites", "mine"):
        await w.say(text)
    w.book.lies = {B.hero_account(HERO): None}
    await w.say("funds")
    told = repr(w.events.told)
    assert {name for name, _ in w.events.told} == {"economy", "economy_failed"} == {C.ECONOMY, C.ECONOMY_FAILED}
    for secret in (str(HERO), hero_code(HERO), "contact-", "Ana", "kites", "1000"):
        assert secret not in told
    assert all(set(fields) in ({"scope", "action", "result", "n"}, {"scope", "where", "error"})
               for _, fields in w.events.told)
