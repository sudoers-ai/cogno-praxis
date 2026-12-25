"""``league.book``: the tokens of a league as postings on a double-entry ledger.

The book is the in-memory twin of the Postgres one, so nothing here needs a database. Every member,
course, amount and rule is invented.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import MISSING, fields, replace

import pytest

from cogno_praxis.bookkeeper.ledger import LedgerError, Leg
from cogno_praxis.league import book as B
from cogno_praxis.league.economy import (
    LoanVerdict,
    PurchaseVerdict,
    course_question_yield,
    course_work_yield,
    master_balance,
)
from cogno_praxis.league.keys import StatementState, read_statement_code

TODAY, DUE = dt.date(2030, 1, 7), dt.date(2030, 2, 21)
ROOT, ANN, BEN, CAL = 1, 7, 9, 11
#: The numbers the caller of these tests decides.
NUMBERS = B.EconomyDefaults(loan=800, return_pct=25, repay_pct=40, due_days=45, price_pct=35, min_title=2)
ROOT_ACCOUNT = B.hero_account(ROOT)


def _book() -> B.InMemoryTokenLedger:
    return B.InMemoryTokenLedger(today=lambda: TODAY)


def _economy(**block) -> B.Economy:
    economy = B.economy_config({"economy": {
        "enabled": True, "order": ["course_a"], "free": ["course_free"],
        "catalog": [{"course": "course_a", "steps": 5}], **block}}, defaults=NUMBERS)
    assert economy is not None
    return economy


async def _earn(book, hero, coins):
    await B.post_credits(book, hero=hero, credits=[B.Credit(f"seed-{hero}-{coins}", coins, "2030-01-02")])


async def _open_loan(book, *, protege=ANN, sponsor=ROOT, amount=800, owed=1_000):
    await book.post(B.loan_key(protege), [
        Leg(B.hero_account(sponsor), -amount), Leg(B.hero_account(protege), amount),
        Leg(B.debt_account(protege), owed), Leg(B.DEBTS_ACCOUNT, -owed)])


async def _balances(book, *heroes):
    return [(await book.balance(B.hero_account(h)), await book.balance(B.debt_account(h))) for h in heroes]


class Contracts:
    """Where the terms of a loan are kept: the first ones stay."""

    def __init__(self):
        self.kept: dict = {}

    async def __call__(self, *, protege, sponsor, terms, opened_on):
        self.kept.setdefault(protege, (sponsor, terms, opened_on))


class Overtaken:
    """A book in which ``rival`` runs just before the next posting, as when two callers both read an empty key.
    With ``silent`` a posting that lost says nothing, as the Postgres ledger does; without it, it raises, as
    the in-memory one does."""

    def __init__(self, book, rival, *, silent):
        self._book, self._rival, self._silent = book, rival, silent
        self.balance, self.posting = book.balance, book.posting

    async def post(self, *args, **kwargs):
        rival, self._rival = self._rival, None
        if rival is not None:
            await rival()
        try:
            await self._book.post(*args, **kwargs)
        except LedgerError:
            if not self._silent:
                raise


class Moving:
    """A book that refuses the next postings: «refuse» writes nothing, «raced» finds the event written by
    somebody else."""

    def __init__(self, book, *plan):
        self._book, self._plan = book, list(plan)
        self.balance, self.posting = book.balance, book.posting

    async def post(self, *args, **kwargs):
        step = self._plan.pop(0) if self._plan else "ok"
        if step != "refuse":
            await self._book.post(*args, **kwargs)
        if step != "ok":
            raise LedgerError("moved")


# ── what is stored ───────────────────────────────────────────────────────────────────────────────
def test_the_accounts_and_the_keys_keep_their_bytes():
    assert (B.TOKEN_UNIT, B.MINT_ACCOUNT, B.DEBTS_ACCOUNT) == ("TOKEN", "criacao", "dividas")
    assert (B.hero_account(7), B.debt_account(7), B.catalog_account("course_a")) == (
        "heroi:7", "divida:7", "catalogo:course_a")
    assert (B.credit_key("ev-1"), B.loan_key(7), B.charge_key(7, 256), B.purchase_key(7, "course_a"),
            B.root_key("course_a", 1_500)) == ("cria:ev-1", "emp:7", "cob:7:256", "preco:7:course_a",
                                               "mestre:course_a:1500")


def test_the_words_of_an_event_keep_their_bytes():
    assert B.ACTIONS == {"sincronizar", "mestre", "emprestar", "comprar", "cobrar", "extrato", "tique", "purga"}
    assert B.RESULTS == {"ok", "falha_livro"}


async def test_a_repayment_keeps_the_memo_it_is_booked_with():
    book = _book()
    await _open_loan(book)
    await B.post_credits(book, hero=ANN, credits=[B.Credit("e", 120, "2030-01-07T10:00:00")],
                         contract=B.Contract(ROOT, DUE, 40))
    posting = await book.posting("cria:e")
    assert (posting.memo, posting.on, posting.unit) == ("quitacao", "2030-01-07", "TOKEN")


# ── the configuration ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("data", [None, [], {}, {"economy": None}, {"economy": {}}, {"economy": {"enabled": "true"}},
                                  {"economy": {"enabled": 1}}])
def test_the_economy_is_off_until_it_is_switched_on(data):
    assert B.economy_config(data, defaults=NUMBERS) is None


def test_no_number_of_the_economy_has_a_default():
    assert all(f.default is MISSING for f in fields(B.EconomyDefaults))
    with pytest.raises(TypeError, match="defaults"):
        B.economy_config({"economy": {"enabled": True}})


@pytest.mark.parametrize("wrong", [
    {"loan": 0}, {"loan": -800}, {"loan": 1 << 20}, {"loan": True}, {"loan": "800"}, {"loan": 800.0},
    {"return_pct": -1}, {"return_pct": 101}, {"repay_pct": -1}, {"repay_pct": 101}, {"price_pct": -1},
    {"price_pct": 101}, {"due_days": 0}, {"due_days": -45}, {"due_days": 36_501}, {"due_days": None},
    {"min_title": -1}, {"min_title": 7}])
def test_a_default_that_makes_no_sense_is_refused_when_it_is_built(wrong):
    with pytest.raises(ValueError, match=f"^{next(iter(wrong))} must be an int from "):
        replace(NUMBERS, **wrong)


def test_a_default_at_its_limit_is_accepted():
    for numbers in ({"loan": 1, "return_pct": 0, "repay_pct": 0, "due_days": 1, "price_pct": 0, "min_title": 0},
                    {"loan": (1 << 20) - 1, "return_pct": 100, "repay_pct": 100, "due_days": 36_500,
                     "price_pct": 100, "min_title": 6}):
        economy = B.economy_config({"economy": {"enabled": True}}, defaults=B.EconomyDefaults(**numbers))
        assert {name: getattr(economy, name) for name in numbers} == numbers


def test_a_number_left_out_takes_the_value_the_caller_gives_and_is_held_to_the_limits():
    assert B.economy_config({"economy": {"enabled": True}}, defaults=NUMBERS) == B.Economy(
        since=None, loan=800, return_pct=25, repay_pct=40, due_days=45, price_pct=35, min_title=2,
        free=(), order=(), catalog=())
    held = _economy(loan=5_000_000, return_pct=180, repay_pct=-30, min_title=40, due_days=True, price_pct="35",
                    since="yesterday", free=["a", "", 7, "b"], order="a")
    assert (held.loan, held.return_pct, held.repay_pct, held.min_title) == ((1 << 20) - 1, 100, 0, 6)
    assert (held.due_days, held.price_pct, held.since, held.free, held.order) == (45, 35, None, ("a", "b"), ())
    assert _economy(since="2030-01-01").since == dt.date(2030, 1, 1)
    assert _economy(catalog=None).catalog == ()


@pytest.mark.parametrize("catalog", [
    "x", 7, ["b"], [{"steps": 4}], [{"steps": 4, "course": ""}], [{"course": "b"}], [{"steps": -3, "course": "b"}],
    [{"steps": False, "course": "b"}], [{"steps": "4", "course": "b"}]])
def test_a_malformed_catalogue_turns_the_economy_off(catalog):
    assert B.economy_config({"economy": {"enabled": True, "catalog": catalog}}, defaults=NUMBERS) is None
    with pytest.raises(ValueError, match="^catalog$"):
        B.economy_change({"catalog": catalog})


def test_a_change_is_what_the_configuration_will_read_back():
    change = {"enabled": "yes", "loan": 10**9, "since": "2030-01-01", "free": ["a"], "order": [],
              "catalog": [{"course": "c", "steps": 1}]}
    assert B.economy_change(change) == {**change, "enabled": True, "loan": (1 << 20) - 1}
    assert B.economy_change({"enabled": "off"}) == {"enabled": False}


@pytest.mark.parametrize("change", [{"enabled": "perhaps"}, {"since": "yesterday"}, {"free": ["a", ""]},
                                    {"order": "a"}, {"loan": "800"}, {"loan": True}])
def test_a_change_the_configuration_would_drop_is_refused(change):
    with pytest.raises(ValueError, match="^bad_value$"):
        B.economy_change(change)


# ── the books ────────────────────────────────────────────────────────────────────────────────────
async def test_the_in_memory_book_keeps_the_rules_of_the_ledger():
    book = _book()
    await book.ensure_schema()
    legs = [Leg(B.MINT_ACCOUNT, -50), Leg(B.hero_account(ANN), 50)]
    await book.post("cria:x", legs)
    await book.post("cria:x", legs)                                     # the same event, once
    assert await book.balance(B.hero_account(ANN)) == 50
    assert [leg.amount for leg in await book.legs(B.MINT_ACCOUNT)] == [-50]
    with pytest.raises(LedgerError):
        await book.post("preco:7:c", [Leg(B.hero_account(ANN), -60), Leg(ROOT_ACCOUNT, 60)],
                        floored=[B.hero_account(ANN)])


def test_the_postgres_book_has_the_same_surface():
    pytest.importorskip("psycopg")
    ledger = B.token_ledger(lambda: None, "example/tokens")
    assert (ledger._scope, ledger._unit, ledger._countable) == ("example/tokens", "TOKEN", True)
    for name in ("ensure_schema", "post", "balance", "legs", "posting"):
        assert callable(getattr(ledger, name)) and callable(getattr(_book(), name))


# ── credits ──────────────────────────────────────────────────────────────────────────────────────
async def test_a_credit_repays_the_loan_and_is_booked_once():
    book, contract = _book(), B.Contract(sponsor=ROOT, due_on=DUE, repay_pct=40)
    await _open_loan(book)
    for _ in range(2):
        credit = B.Credit(key="work-1", coins=120, issued_at="2030-01-07T10:00:00")
        assert await B.post_credits(book, hero=ANN, credits=[credit], contract=contract) == 1
        assert await _balances(book, ANN, ROOT) == [(872, 952), (-800 + 48, 0)]
    assert (await book.balance(B.MINT_ACCOUNT), await book.balance(B.DEBTS_ACCOUNT)) == (-120, -952)


async def test_credits_go_in_by_age_and_never_repay_more_than_the_debt():
    book = _book()
    await _open_loan(book, amount=100, owed=150)
    overdue = B.Contract(ROOT, dt.date(2030, 1, 1), 40)
    credits = [B.Credit("late", 100, "2030-01-05"), B.Credit("early", 100, "2030-01-02")]
    assert await B.post_credits(book, hero=ANN, credits=credits, contract=overdue) == 2
    assert await _balances(book, ANN, ROOT) == [(100 + 200 - 150, 0), (-100 + 150, 0)]
    legs = {k: [leg.amount for leg in (await book.posting(k)).legs] for k in ("cria:early", "cria:late")}
    assert legs == {"cria:early": [-100, 100, -100, 100, -100, 100], "cria:late": [-100, 100, -50, 50, -50, 50]}


async def test_without_a_loan_the_balance_is_the_sum_of_the_credits():
    book = _book()
    credits = [B.Credit("a", 50, "2030-01-01"), B.Credit("b", 30, "not a date"), B.Credit("c", -9, "2030-01-03")]
    assert await B.post_credits(book, hero=ANN, credits=credits) == 3
    assert await _balances(book, ANN) == [(80, 0)]
    assert (await book.posting("cria:a")).memo == "" and await book.posting("cria:z") is None


async def test_the_key_of_a_credit_names_one_event_in_the_whole_book():
    book = _book()
    for hero in (ANN, BEN):                                             # the same key for two members
        assert await B.post_credits(book, hero=hero, credits=[B.Credit("work-1", 50, "2030-01-07")]) == 1
    assert await _balances(book, ANN, BEN) == [(50, 0), (0, 0)]         # the second got nothing
    book = _book()
    for hero in (ANN, BEN):                                             # the member in the key
        assert await B.post_credits(book, hero=hero, credits=[B.Credit(f"{hero}:work-1", 50, "2030-01-07")]) == 1
    assert await _balances(book, ANN, BEN) == [(50, 0), (50, 0)]


async def test_a_credit_the_ledger_refuses_is_tried_once_more_and_then_left():
    credit, events = [B.Credit("a", 50, "2030-01-01")], []
    for plan, booked, words in ((["refuse"], 1, ["ok"]), (["raced"], 1, ["ok"]),
                                (["refuse", "refuse"], 0, ["falha_livro", "ok"])):
        events.clear()
        book = Moving(_book(), *plan)
        assert await B.post_credits(book, hero=ANN, credits=credit,
                                    on_event=lambda *e: events.append(e)) == booked
        assert [(a, r) for a, r, _ in events] == [("sincronizar", w) for w in words]
        assert events[-1][2] == booked
    assert await B.post_credits(book, hero=ANN, credits=credit) == 1     # the next run books it


# ── the root member ──────────────────────────────────────────────────────────────────────────────
async def test_the_root_grows_with_the_catalogue_and_never_shrinks():
    book, worth = _book(), lambda steps: course_work_yield(steps) + course_question_yield()

    async def raised(*courses):
        grown = await B.raise_root_ceiling(book, root_account=ROOT_ACCOUNT,
                                           catalog=[B.CatalogCourse(c, s) for c, s in courses])
        return grown, await book.balance(ROOT_ACCOUNT)
    assert await raised(("a", 5)) == (1, worth(5))
    assert await raised(("a", 10)) == (1, worth(10))
    assert await raised(("a", 3)) == await raised() == (0, worth(10))
    assert await raised(("a", 10), ("b", 5)) == (1, worth(10) + worth(5))
    assert await raised(("a", 10), ("b", 5)) == (0, master_balance([10, 5]))


async def test_no_root_no_posting_and_a_refusal_is_told():
    book, events = _book(), []
    catalog = [B.CatalogCourse("a", 5)]
    assert await B.raise_root_ceiling(book, root_account=None, catalog=catalog) == 0
    assert await book.balance(B.catalog_account("a")) == 0
    for step, told in (("refuse", [("mestre", "falha_livro", 1), ("mestre", "ok", 0)]), ("raced", [("mestre", "ok", 0)])):
        events.clear()
        await B.raise_root_ceiling(Moving(_book(), step), root_account=ROOT_ACCOUNT, catalog=catalog,
                                   on_event=lambda *e: events.append(e))
        assert events == told


# ── a loan ───────────────────────────────────────────────────────────────────────────────────────
async def _lend(book, contracts, **kwargs):
    return await B.lend(book, contracts, **{
        "sponsor": ANN, "protege": BEN, "economy": _economy(), "title": 2, "has_open_loan": False,
        "in_debt": False, "today": TODAY, **kwargs})


async def test_a_sponsor_lends_once_and_the_terms_are_kept():
    book, contracts = _book(), Contracts()
    refused = await _lend(book, contracts, has_open_loan=True)
    assert refused == (LoanVerdict.HAS_LOAN, False, None)
    assert (await _lend(book, contracts)).verdict is LoanVerdict.NO_ROOM
    assert contracts.kept == {} and await book.posting("emp:9") is None
    await _earn(book, ANN, 1_500)
    result = await _lend(book, contracts)
    assert (result.verdict, result.lent) == (LoanVerdict.OK, True)
    assert (result.terms.principal, result.terms.owed) == (800, 1_000)
    assert contracts.kept == {BEN: (ANN, result.terms, "2030-01-07")}
    assert await _balances(book, ANN, BEN) == [(700, 0), (800, 1_000)]
    assert await book.balance(B.DEBTS_ACCOUNT) == -1_000
    assert await _lend(book, contracts) == (LoanVerdict.OK, True, None)     # a repeat moves nothing
    assert await _balances(book, ANN, BEN) == [(700, 0), (800, 1_000)]


@pytest.mark.parametrize("silent", [False, True], ids=["the loser is refused", "the loser is not told"])
async def test_of_two_sponsors_who_lend_at_once_only_the_one_who_paid_has_the_contract(silent):
    book, saved, events, rival = _book(), [], [], []
    for sponsor in (ANN, CAL):
        await _earn(book, sponsor, 1_500)

    async def save(**terms):
        saved.append(terms)

    async def cal_lends():
        rival.append(await _lend(book, save, sponsor=CAL))

    late = await _lend(Overtaken(book, cal_lends, silent=silent), save, sponsor=ANN,
                       on_event=lambda *e: events.append(e))
    assert (rival[0].lent, rival[0].terms.owed) == (True, 1_000)
    assert late == (LoanVerdict.OK, True, None)                         # as if the loan had been there
    assert [terms["sponsor"] for terms in saved] == [CAL]               # and nothing is saved for ANN
    assert events == [("emprestar", "ok", 0)]
    assert await _balances(book, ANN, CAL, BEN) == [(1_500, 0), (700, 0), (800, 1_000)]
    assert (await book.posting(B.loan_key(BEN))).legs[0] == Leg(B.hero_account(CAL), -800)


async def test_a_sponsor_whose_own_posting_was_there_first_keeps_the_contract():
    book, contracts = _book(), Contracts()                              # two runs of the same loan
    await _earn(book, ANN, 1_500)
    result = await _lend(Overtaken(book, lambda: _lend(book, contracts), silent=True), contracts)
    assert (result.lent, result.terms.owed, contracts.kept[BEN][0]) == (True, 1_000, ANN)
    assert await _balances(book, ANN, BEN) == [(700, 0), (800, 1_000)]


async def test_the_book_goes_first_and_the_loan_stands_if_the_terms_are_not_kept():
    book = _book()
    await _earn(book, ANN, 1_500)

    async def broken(**_kwargs):
        raise RuntimeError("no store")
    with pytest.raises(RuntimeError):
        await _lend(book, broken)
    assert await book.posting(B.loan_key(BEN)) is not None


async def test_a_loan_the_ledger_refuses_is_not_kept_and_one_that_raced_is():
    for step, lent, told in (("refuse", False, ("emprestar", "falha_livro", 1)), ("raced", True, ("emprestar", "ok", 1))):
        book, contracts, events = _book(), Contracts(), []
        await _earn(book, ANN, 1_500)
        result = await _lend(Moving(book, step), contracts, on_event=lambda *e: events.append(e))
        assert (result.lent, bool(contracts.kept), events) == (lent, lent, [told])


# ── a purchase ───────────────────────────────────────────────────────────────────────────────────
async def _buy(book, course="course_a", **kwargs):
    return await B.buy(book, **{"hero": ANN, "course": course, "economy": _economy(), "in_debt": False,
                                "root_account": ROOT_ACCOUNT, **kwargs})


async def test_a_course_is_paid_to_the_root_once():
    book, cost = _book(), B.course_price(_economy(), "course_a")
    assert cost == 602
    await _earn(book, ANN, 500)
    assert await _buy(book) == (PurchaseVerdict.SHORT, False, cost)
    assert await B.pending_purchase(book, hero=ANN, course="course_a", economy=_economy()) == (cost, 500)
    await _earn(book, ANN, 1_500)
    assert await _buy(book, root_account=None) == (PurchaseVerdict.OK, False, cost)
    assert await _buy(book, in_debt=True) == (PurchaseVerdict.IN_DEBT, False, cost)
    assert await _buy(book) == (PurchaseVerdict.OK, True, cost)
    assert await _buy(book) == (PurchaseVerdict.BOUGHT, True, cost)
    assert await _balances(book, ANN, ROOT) == [(2_000 - cost, 0), (cost, 0)]
    assert await B.pending_purchase(book, hero=ANN, course="course_a", economy=_economy()) is None


async def test_a_course_that_is_free_or_not_on_sale_is_not_bought():
    book = _book()
    await _earn(book, ANN, 5_000)
    economy = _economy(order=["course_a", "course_without_steps"])
    assert await _buy(book, "course_free", economy=economy) == (PurchaseVerdict.FREE, False, None)
    for course in ("course_free", "course_other", "course_without_steps"):
        assert B.course_price(economy, course) is None
        assert await B.pending_purchase(book, hero=ANN, course=course, economy=economy) is None
    assert await _buy(book, "course_other", economy=economy) == (PurchaseVerdict.REFUSED_COURSE, False, None)
    assert await _balances(book, ANN) == [(5_000, 0)]


async def test_a_purchase_the_ledger_refuses_and_one_that_raced():
    for step, bought, told in (("refuse", False, ("comprar", "falha_livro", 1)), ("raced", True, ("comprar", "ok", 1))):
        book, events = _book(), []
        await _earn(book, ANN, 2_000)
        result = await _buy(Moving(book, step), on_event=lambda *e: events.append(e))
        assert (result.bought, events) == (bought, [told])


# ── an overdue loan ──────────────────────────────────────────────────────────────────────────────
async def test_a_charge_takes_what_there_is_up_to_the_debt():
    book = _book()
    await _open_loan(book)
    await B.post_credits(book, hero=ANN, credits=[B.Credit("w", 640, "2030-01-07")], contract=B.Contract(ROOT, DUE, 40))
    assert await _balances(book, ANN) == [(1_184, 744)]
    assert await B.charge(book, protege=ANN, sponsor=ROOT, loan_owed=1_000) == (744, 0)
    assert await _balances(book, ANN, ROOT) == [(440, 0), (200, 0)]
    assert (await book.posting("cob:7:256")).memo == "quitacao"
    assert await B.charge(book, protege=ANN, sponsor=ROOT, loan_owed=1_000) == (0, 0)


async def test_a_charge_that_does_not_cover_the_debt_leaves_the_rest_owed():
    book = _book()
    await _open_loan(book)
    assert await B.charge(book, protege=ANN, sponsor=ROOT, loan_owed=1_000) == (800, 200)
    assert await _balances(book, ANN, ROOT) == [(0, 200), (0, 0)]
    overdue = B.Contract(ROOT, dt.date(2030, 1, 1), 40)
    await B.post_credits(book, hero=ANN, credits=[B.Credit("work-8", 260, "2030-01-07")], contract=overdue)
    assert await _balances(book, ANN, ROOT) == [(60, 0), (200, 0)]      # past the due date it all repays


async def test_a_charge_the_ledger_refuses_and_one_that_raced():
    for step, charged, told in (("refuse", (0, 1_000), ("cobrar", "falha_livro", 1)),
                                ("raced", (800, 200), ("cobrar", "ok", 1))):
        book, events = _book(), []
        await _open_loan(book)
        assert await B.charge(Moving(book, step), protege=ANN, sponsor=ROOT, loan_owed=1_000,
                              on_event=lambda *e: events.append(e)) == charged
        assert events == [told]


# ── the hook ─────────────────────────────────────────────────────────────────────────────────────
def test_the_hook_hears_only_the_closed_words():
    events: "list[tuple]" = []
    for action, result in (("tique", "ok"), ("Ann bought course_a", "ok"), ("tique", "Ann")):
        B._emit(lambda *e: events.append(e), action, result, 3)
    B._emit(None, "tique", "ok", 3)
    assert events == [("tique", "ok", 3)]


# ── where a member is ────────────────────────────────────────────────────────────────────────────
def test_the_standing_of_a_member():
    def at(balance, owed, due_on=None, today=TODAY):
        return B.standing(balance=balance, owed=owed, due_on=due_on, today=today, loan=800)
    assert at(2_970, 410) == B.Standing(balance=2_970, owed=410, free=2_560, in_debt=False, capacity=3)
    assert (at(55, 610).free, at(55, 610).capacity) == (0, 0)
    assert at(0, 35, DUE, DUE).in_debt is False
    assert at(0, 35, DUE, DUE + dt.timedelta(days=1)).in_debt is True
    assert at(0, 0, DUE, DUE + dt.timedelta(days=1)).in_debt is False


def _statement(**fields):
    return B.statement_code(**{
        "hero": ANN, "day": TODAY, "balance": 640, "free": 15, "open_amount": 777, "due": DUE,
        "state": StatementState.ON_TRACK, "next_course": 54_021, "price": 415, "debtors": 3, "incoming": 260,
        "capacity": 1, **fields})


STATEMENT = "EXTRATO-200000E2VP0180000Y01GJ2YGGTC2G06FG600G80F5W0"


def test_the_statement_keeps_its_bytes_and_reads_back():
    assert _statement() == STATEMENT
    code = read_statement_code(_statement())
    assert (code.hero, code.day, code.balance, code.free, code.open_amount, code.due) == (
        ANN, TODAY, 640, 15, 777, DUE)
    assert (code.state, code.next_course, code.price, code.debtors, code.incoming, code.capacity) == (
        StatementState.ON_TRACK, 54_021, 415, 3, 260, 1)


def test_a_value_that_does_not_fit_is_held_at_the_limit():
    events: "list[tuple]" = []
    code = read_statement_code(_statement(
        hero=0, day="x", balance=5_000_000, free=True, open_amount=-1, due="x", state="x", next_course=0,
        debtors=400, capacity=300, on_event=lambda *e: events.append(e)))
    assert (code.hero, code.balance, code.free, code.open_amount, code.debtors, code.capacity) == (
        1, (1 << 20) - 1, 0, 0, 255, 255)
    assert (code.day, code.due, code.next_course, code.state) == (
        B.EPOCH, None, None, StatementState.NO_LOAN)
    assert read_statement_code(_statement(due=None, next_course=None)).due is None
    assert read_statement_code(_statement(due=B.EPOCH)).due is None     # day 0 says «no due date»
    assert events == [("extrato", "ok", 1)]
