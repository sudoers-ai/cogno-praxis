"""``league.tokens``: the formats of a row and its codes, the rules of a token, and the store in memory.

``CONTRACT`` is what any :class:`~cogno_praxis.league.tokens.TokenStore` keeps. Every company, hero, contact,
group and course is invented."""

from __future__ import annotations

import asyncio
import inspect
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league import tokens as T
from cogno_praxis.league.book import Credit
from cogno_praxis.league.keys import (
    BadgeKind,
    discipline_token,
    is_hero_code,
    make_hero_code,
    make_title_code,
    read_badge_code,
    read_opening_code,
    title_of_code,
)
from cogno_praxis.league.tokens import (
    BADGE,
    CREDIT,
    LEAGUE_COURSE,
    OPENING,
    QUESTION_PLACE,
    REASON_EXTRA,
    REASON_QUESTION,
    REASON_WORK,
    InMemoryTokenStore,
    LeagueToken,
    TokenRefused,
    TokenStore,
)

SCOPE, OTHER = "scope-kites", "scope-lamps"
HERO, CONTACT, GROUP, COURSE = 90_417, "contact-iris", "group-harbour", "kites"
#: The codes of the rows below, as they were first written down.
OPENING_OF_A_CLASS = "OS-2000001K3PCGXJGY6G7GF0M9DD1RQ94"
OPENING_OF_A_MEMBER = "OS-2005GK3K3PCGXJGY6G7GF0M9DD1XEHG"
BADGE_BY_RULE = "BRASAO-2005GK20000402RJTT3G000MSM"
START = datetime(2031, 3, 9, 15, 30, tzinfo=timezone(timedelta(hours=-3)))


class Clock:
    """A clock that goes on one second each time it is read."""

    def __init__(self, at: datetime = START) -> None:
        self.at = at

    def __call__(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def new_store(**kw) -> InMemoryTokenStore:
    return InMemoryTokenStore(**{"max_extras": 2, "now": Clock(), **kw})


def opening(key="open-a", **kw) -> LeagueToken:
    return LeagueToken(**{"scope": SCOPE, "kind": OPENING, "event_key": key, "group": GROUP, "course": COURSE,
                          "level": "junior", "opened_on": "2031-03-09", "due_on": "2031-04-18", **kw})


def credit(key, value=25, **kw) -> LeagueToken:
    return LeagueToken(**{"scope": SCOPE, "kind": CREDIT, "event_key": key, "group": GROUP, "course": COURSE,
                          "level": "junior", "contact": CONTACT, "hero": HERO, "reason": REASON_QUESTION,
                          "value": value, **kw})


def work(key, value, **kw) -> LeagueToken:
    return credit(key, value, reason=REASON_WORK, **kw)


def badge(value=11, **kw) -> LeagueToken:
    return LeagueToken(**{"scope": SCOPE, "kind": BADGE, "event_key": f"i:{HERO}:{value}", "group": GROUP,
                          "course": COURSE, "level": "beginner", "contact": CONTACT, "hero": HERO,
                          "value": value, **kw})


def place(**kw) -> LeagueToken:
    return T.question_place(SCOPE, **{"group": GROUP, "course": COURSE, "level": "junior", "hero": HERO,
                                      "since": "2031-03-09T18:30:01+00:00", "contact": CONTACT, **kw})


# ── the formats ──────────────────────────────────────────────────────────────────────────────────────

def test_the_stored_words_keep_their_bytes():
    assert T.TOKEN_KINDS == ("abertura", "credito", "insignia", "vaga")
    assert T.REASONS == ("trabalho", "pergunta", "extra")
    assert LEAGUE_COURSE == "liga"


def test_the_key_of_a_place_keeps_its_bytes():
    asked = place(hero=7, group="g|1", since="2031-03-09T15:30:00-03:00")
    assert asked.event_key == "vaga:7:g|1:kites:junior:2031-03-09T15:30:00-03:00"
    assert asked.opened_on == "2031-03-09T15:30:00-03:00" and asked.kind == QUESTION_PLACE


def test_the_code_of_a_class_keeps_its_bytes():
    row = opening(number=1_234_567, hours=15, minutes=30, hint_pct=5)
    assert T.opening_code_of(row) == OPENING_OF_A_CLASS
    read = read_opening_code(OPENING_OF_A_CLASS)
    assert read.for_class and read.number == 1_234_567 and read.level == "junior"
    assert (read.hours, read.minutes, read.hint_pct) == (15, 30, 5)
    assert (read.opened_on.isoformat(), read.due_on.isoformat()) == ("2031-03-09", "2031-04-18")
    assert read.discipline_token == discipline_token(COURSE)


def test_the_code_of_one_member_keeps_its_bytes():
    row = opening(number=1_234_567, hours=15, minutes=30, hint_pct=5, hero=HERO, contact=CONTACT)
    assert T.opening_code_of(row) == OPENING_OF_A_MEMBER
    read = read_opening_code(OPENING_OF_A_MEMBER)
    assert not read.for_class and read.email_token == HERO


@pytest.mark.parametrize("value,code", [(11, "RULE"), (16_375, "RULE"), (16_376, "DECISION")])
def test_a_badge_is_a_rule_or_a_decision_by_its_value(value, code):
    read = read_badge_code(T.badge_code_of(badge(value, number=77)))
    assert (read.kind, read.value, read.number, read.email_token) == (BadgeKind[code], value, 77, HERO)


def test_the_code_of_a_badge_keeps_its_bytes():
    assert T.badge_code_of(badge(11, number=1_234_567)) == BADGE_BY_RULE


def test_a_title_and_a_hero_give_the_code_that_was_first_made():
    title, hero = badge(16_376 + 4, number=501), badge(16_383, number=502)
    assert T.badge_code_of(title) == make_title_code(hero=HERO, title=4, number=501)
    assert title_of_code(read_badge_code(T.badge_code_of(title))) == 4
    assert T.badge_code_of(hero) == make_hero_code(hero=HERO, number=502)
    assert is_hero_code(read_badge_code(T.badge_code_of(hero)))


# ── a code is a credential ───────────────────────────────────────────────────────────────────────────

def test_a_number_comes_from_the_cryptographic_source(monkeypatch):
    asked = []
    monkeypatch.setattr(T.secrets, "randbelow", lambda n: asked.append(n) or n - 1)
    assert T.new_number() == (1 << 24) - 1 and asked == [(1 << 24) - 1]
    monkeypatch.setattr(T.secrets, "randbelow", lambda n: 0)
    assert T.new_number() == 1


def test_numbers_are_compared_in_constant_time(monkeypatch):
    seen = []
    real = T.hmac.compare_digest
    monkeypatch.setattr(T.hmac, "compare_digest", lambda a, b: seen.append((a, b)) or real(a, b))
    assert T.same_number(66_051, 66_051) and not T.same_number(66_051, 66_052)
    assert seen == [(b"\x01\x02\x03", b"\x01\x02\x03"), (b"\x01\x02\x03", b"\x01\x02\x04")]


@pytest.mark.parametrize("one", [0, -1, 1 << 24, True, None, "5", 5.0], ids=repr)
def test_what_is_no_number_is_the_same_as_nothing(one):
    assert not T.same_number(one, one) and not T.same_number(one, 5) and not T.same_number(5, one)


async def test_a_number_is_looked_for_without_stopping_at_the_first_match(monkeypatch):
    store = new_store()
    rows = [await store.issue(credit(f"c-{n}")) for n in range(4)]
    seen = []
    real = T.hmac.compare_digest
    monkeypatch.setattr(T.hmac, "compare_digest", lambda a, b: seen.append(a) or real(a, b))
    assert await store.by_number(SCOPE, rows[0].number) == rows[0]
    assert len(seen) == 4


def test_nothing_that_makes_the_code_or_says_whose_it_is_is_printed():
    shown = repr(opening("abertura|group-harbour|x", number=1_234_567, hero=HERO, contact=CONTACT))
    for hidden in ("1234567", str(HERO), CONTACT, GROUP, "abertura|"):
        assert hidden not in shown
    assert "kites" in shown and "junior" in shown


def test_the_module_writes_no_log():
    source = inspect.getsource(T)
    assert "logging" not in source and "print(" not in source


@pytest.mark.parametrize("row", [
    opening(), opening(number=0), opening(number=1 << 24), credit("c", number=9), badge(number=9),
    opening(number=9, kind=BADGE), opening(number=9, opened_on=None), opening(number=9, due_on=None), opening(number=9, due_on="soon"),
], ids=["not_issued", "zero", "too_big", "credit", "badge", "badge_with_days", "no_start", "no_end", "unreadable"])
def test_only_a_stored_opening_has_its_code(row):
    with pytest.raises(TokenRefused):
        T.opening_code_of(row)


@pytest.mark.parametrize("name", ["opened_on", "due_on"])
def test_a_stored_day_that_cannot_be_read_is_named(name):
    with pytest.raises(TokenRefused) as refused:
        T.opening_code_of(opening(number=9, **{name: "soon"}))
    assert str(refused.value).split()[0] == name


def test_the_first_number_and_the_first_hero_are_like_any_other():
    assert T.same_number(1, 1) and T.same_number((1 << 24) - 1, (1 << 24) - 1) and not T.same_number(1, 2)
    assert T.opening_code_of(opening(number=1)).startswith("OS-")
    assert T.badge_code_of(badge(number=1)).startswith("BRASAO-")
    assert T.credit_of(credit("c", hero=1, coins=5)) == Credit("c", 5, "")


@pytest.mark.parametrize("row", [badge(), badge(number=True), credit("c", number=9), opening(number=9)],
                         ids=["not_issued", "bool", "credit", "opening"])
def test_only_a_stored_badge_has_its_code(row):
    with pytest.raises(TokenRefused):
        T.badge_code_of(row)


# ── the rules of a token ─────────────────────────────────────────────────────────────────────────────

GOOD = {
    "of_a_class": opening(), "of_a_member": opening(hero=HERO, contact=CONTACT), "no_start": opening(opened_on=None),
    "same_day": opening(opened_on="2031-03-09", due_on="2031-03-09"),
    "whole_rate": opening(hours=1023, minutes=1023, hint_pct=100),
    "first_day": opening(opened_on=None, due_on="2026-01-01"),
    "last_day": opening(opened_on=None, due_on="2115-09-19"),
    "question": credit("c"), "work": work("w", 1), "complete": work("w", 16_383, complete=True),
    "extra": credit("x", reason=REASON_EXTRA), "highest_hero": credit("c", hero=(1 << 30) - 1),
    "badge": badge(), "badge_zero": badge(0), "place": place(),
}


@pytest.mark.parametrize("token", GOOD.values(), ids=GOOD)
def test_a_good_token_passes(token):
    T.validate_token(token, max_extras=1)


BAD = {
    "no_scope": opening(scope=""), "blank_scope": opening(scope="  "), "no_key": opening(""),
    "no_course": opening(course=""), "no_group": credit("c", group=" "), "group_none": opening(group=None),
    "level": opening(level="expert"), "level_none": credit("c", level=None),
    "kind": opening(kind="receipt"), "kind_none": opening(kind=None),
    "kind_with_a_release": replace(place(), kind="receipt"),
    "hours": opening(hours=1024), "hours_below": opening(hours=-1), "hours_bool": opening(hours=True),
    "hours_float": opening(hours=15.5), "hours_clock": opening(hours="15:30"),
    "minutes": opening(minutes=1024), "minutes_float": opening(minutes=30.0), "hint": opening(hint_pct=101),
    "minutes_below": opening(minutes=-1), "hint_below": opening(hint_pct=-1),
    "hint_nan": opening(hint_pct=float("nan")),
    "opening_reason": opening(reason=REASON_WORK), "opening_coins": opening(coins=1),
    "opening_value": opening(value=1), "opening_value_below": opening(value=-1),
    "opening_coins_below": opening(coins=-1), "badge_below": badge(-1),
    "place_value_below": replace(place(), value=-1), "opening_complete": opening(complete=True),
    "hero_alone": opening(hero=HERO), "contact_alone": opening(contact=CONTACT),
    "contact_none": opening(contact=None), "contact_blank": opening(hero=HERO, contact="  "),
    "hero_false": opening(hero=False), "hero_too_big": opening(hero=1 << 30, contact=CONTACT),
    "hero_below": opening(hero=-1, contact=CONTACT),
    "no_end": opening(due_on=None), "end_empty": opening(due_on=""), "end_word": opening(due_on="friday"),
    "end_compact": opening(due_on="20310418"), "end_not_a_day": opening(due_on="2031-02-30"),
    "end_with_time": opening(due_on="2031-04-18T15:30"), "end_before_start": opening(due_on="2031-03-08"),
    "before_the_codes": opening(opened_on=None, due_on="2025-12-31"),
    "after_the_codes": opening(opened_on=None, due_on="2115-09-20"), "start_word": opening(opened_on="friday"),
    "credit_nobody": credit("c", hero=0), "credit_no_contact": credit("c", contact=""),
    "credit_reason": credit("c", reason="gift"), "credit_no_reason": credit("c", reason=""),
    "credit_zero": credit("c", 0), "credit_too_big": credit("c", 16_384), "credit_bool": credit("c", True),
    "credit_nan": credit("c", float("nan")), "credit_huge": credit("c", 10 ** 4000),
    "credit_end": credit("c", due_on="2031-04-18"), "question_complete": credit("c", complete=True),
    "complete_int": work("w", 5, complete=1),
    "badge_nobody": badge(hero=0), "badge_no_contact": badge(contact=""), "badge_reason": badge(reason="extra"),
    "badge_coins": badge(coins=1), "badge_coins_below": badge(coins=-1), "badge_too_big": badge(16_384), "badge_end": badge(due_on="2031-04-18"),
    "badge_complete": badge(complete=True),
    "place_nobody": place(hero=0), "place_no_contact": place(contact=""), "place_no_release": place(since=""),
    "place_value": replace(place(), value=1), "place_coins": replace(place(), coins=1),
    "place_reason": replace(place(), reason=REASON_QUESTION), "place_end": replace(place(), due_on="2031-04-18"),
}


@pytest.mark.parametrize("token", BAD.values(), ids=BAD)
async def test_a_bad_token_is_refused_and_nothing_is_written(token):
    store = new_store()
    with pytest.raises(TokenRefused):
        T.validate_token(token, max_extras=1)
    with pytest.raises(TokenRefused):
        await store.issue(token)
    assert store._rows == {}


@pytest.mark.parametrize("token,secret", [
    (opening(due_on="iris-secret"), "iris-secret"), (opening(kind="iris-secret"), "iris-secret"),
    (opening(level="iris-secret"), "iris-secret"), (credit("c", reason="iris-secret"), "iris-secret"),
], ids=["day", "kind", "level", "reason"])
def test_a_refusal_never_has_the_value(token, secret):
    with pytest.raises(TokenRefused) as refused:
        T.validate_token(token, max_extras=1)
    assert secret not in str(refused.value) and refused.value.__cause__ is None


@pytest.mark.parametrize("limit", [None, True, -1, 2.0, "3", float("inf"), float("nan")], ids=repr)
def test_a_limit_of_extras_that_is_no_number_is_refused_and_never_unlimited(limit):
    with pytest.raises(TokenRefused, match="^max_extras "):
        T.validate_token(opening(), max_extras=limit)
    with pytest.raises(TokenRefused, match="^max_extras "):
        new_store(max_extras=limit)


async def test_a_store_may_have_a_limit_of_none():
    store = new_store(max_extras=0)
    with pytest.raises(TokenRefused):
        await store.issue(credit("x", reason=REASON_EXTRA))


def test_with_a_limit_of_none_only_the_leagues_own_extras_pass():
    with pytest.raises(TokenRefused):
        T.validate_token(credit("x", reason=REASON_EXTRA), max_extras=0)
    T.validate_token(credit("x", reason=REASON_EXTRA, course=LEAGUE_COURSE), max_extras=0)
    T.validate_token(credit("c"), max_extras=0)


@pytest.mark.parametrize("value,good", [
    ("kites", True), ("kites_2", True), ("a" * 64, True), ("a" * 65, False), ("", False), ("kites-2", False),
    ("Kites", False), ("kites\n", False), ("kítes", False), (None, False), (7, False),
    ("liga", False), ("_exit", False)], ids=repr)
def test_the_id_of_a_course(value, good):
    assert T.is_course(value) is good


@pytest.mark.parametrize("name,value", [
    ("hours", 1024), ("minutes", 1024), ("hint_pct", 101), ("hero", -1), ("coins", 1), ("value", 1),
    ("due_on", "friday"), ("opened_on", "friday"), ("scope", ""), ("event_key", ""), ("course", ""), ("group", "")])
def test_a_refusal_says_which_field(name, value):
    with pytest.raises(TokenRefused) as refused:
        T.validate_token(opening(**{name: value}), max_extras=1)
    assert str(refused.value).split()[0] == name


@pytest.mark.parametrize("name,token", [
    ("contact", badge(contact="")), ("hero", badge(hero=0)), ("coins", badge(coins=1)), ("value", credit("c", 0)),
    ("value", badge(-1)), ("value", replace(place(), value=1)), ("opened_on", place(since=""))],
    ids=["contact", "hero", "coins", "value", "badge", "place", "opened_on"])
def test_a_refusal_of_a_members_token_says_which_field(name, token):
    with pytest.raises(TokenRefused) as refused:
        T.validate_token(token, max_extras=1)
    assert str(refused.value).split()[0] == name


def test_a_token_says_nothing_it_was_not_given():
    bare = LeagueToken(SCOPE, OPENING, "k")
    assert (bare.number, bare.hero, bare.coins, bare.value, bare.hours, bare.minutes, bare.hint_pct) == (0,) * 7
    assert (bare.opened_on, bare.due_on, bare.issued_at, bare.complete) == (None, None, None, False)


@pytest.mark.parametrize("change", [
    {"scope": OTHER}, {"kind": QUESTION_PLACE}, {"hero": 5}, {"course": "lamps"}, {"level": "mid"},
    {"reason": REASON_EXTRA}, {"kind": BADGE}], ids=lambda c: next(iter(c)))
def test_an_event_is_not_reused_for_another_thing(change):
    existing = credit("same")
    with pytest.raises(TokenRefused) as refused:
        T.check_reissue(existing, replace(existing, **change))
    assert "same" not in str(refused.value) and next(iter(change)) in str(refused.value)


def test_what_an_event_may_change():
    T.check_reissue(opening(), opening(due_on="2031-05-30", group="elsewhere", hours=3))
    T.check_reissue(credit("c", 25), credit("c", 999, contact="contact-iris-2"))
    T.check_reissue(badge(), badge(course="lamps", level="mid"))
    T.check_reissue(work("w", 25), work("w", 25, contact="contact-iris-2"))


def test_the_work_and_the_badge_of_an_event_keep_their_number():
    with pytest.raises(TokenRefused):
        T.check_reissue(work("w", 25), work("w", 26))
    for other in (badge(12), badge(hero=5), badge(scope=OTHER)):
        with pytest.raises(TokenRefused):
            T.check_reissue(badge(11), other)


# ── what the book takes ──────────────────────────────────────────────────────────────────────────────

def test_a_credit_for_the_book():
    row = work("w", 90, coins=30, issued_at="2031-03-09T18:30:01+00:00")
    assert T.credit_of(row) == Credit("w", 30, "2031-03-09T18:30:01+00:00")
    assert T.credit_of(credit("c", coins=25)) == Credit("c", 25, "")
    assert T.credit_of(credit("c", coins=-4)) == Credit("c", 0, "")


@pytest.mark.parametrize("token", [
    opening(coins=5), badge(coins=5), replace(credit("c", coins=5), kind=BADGE), place(), credit("x", coins=5, reason=REASON_EXTRA), credit("c", hero=0),
    credit("c", hero=-3), credit("", coins=5)],
    ids=["opening", "badge", "badge_with_a_reason", "place", "extra", "nobody", "below_zero", "no_event"])
def test_what_makes_no_new_coins(token):
    assert T.credit_of(token) is None


@pytest.mark.parametrize("coins", [None, "25", 2.5, True], ids=repr)
def test_an_amount_that_cannot_be_read_is_not_booked_as_nothing(coins):
    with pytest.raises(TokenRefused):
        T.credit_of(credit("c", coins=coins))


# ── the contract of a store ──────────────────────────────────────────────────────────────────────────

async def keeps_an_opening(store):
    row = await store.issue(opening(hours=15, minutes=30, hint_pct=5))
    assert 1 <= row.number < 1 << 24 and row.issued_at == "2031-03-09T18:30:01+00:00"
    assert row == replace(opening(hours=15, minutes=30, hint_pct=5), number=row.number, issued_at=row.issued_at)
    assert await store.by_number(SCOPE, row.number) == row
    assert await store.class_opening(SCOPE, GROUP, COURSE, "junior") == row
    assert await store.class_opening(SCOPE, GROUP, COURSE, "mid") is None


async def gives_what_only_a_store_gives(store):
    row = await store.issue(credit("c", 25, number=5, coins=9_000, issued_at="1999-01-01"))
    assert row.coins == 25 and row.issued_at.startswith("2031") and await store.coin_total(SCOPE, HERO) == 25


async def returns_the_first_row_of_an_event(store):
    first = await store.issue(opening())
    assert await store.issue(opening(due_on="2031-09-30")) == first
    asked = await store.issue(credit("c", 25))
    assert await store.issue(credit("c", 999, contact="contact-iris-2")) == asked
    assert await store.coin_total(SCOPE, HERO) == 25


async def refuses_an_event_of_somebody_else(store):
    await store.issue(credit("c"))
    with pytest.raises(TokenRefused):
        await store.issue(credit("c", hero=5, contact="contact-otto"))
    with pytest.raises(TokenRefused):
        await store.issue(credit("c", reason=REASON_EXTRA))
    assert await store.of_hero(SCOPE, 5) == []


async def pays_only_what_the_work_grew(store):
    first = await store.issue(work("w-1", 60))
    more = await store.issue(work("w-2", 95, contact="contact-iris-2"))
    assert (first.coins, first.value, more.coins, more.value) == (60, 60, 35, 95)
    for total in (95, 80):
        assert await store.issue(work(f"w-again-{total}", total)) == more
    assert await store.issue(work("w-1", 60)) == first
    assert await store.credited_work(SCOPE, HERO, COURSE, "junior") == 95
    assert await store.coin_total(SCOPE, HERO) == 95 and len(await store.of_hero(SCOPE, HERO)) == 2
    with pytest.raises(TokenRefused):
        await store.issue(work("w-2", 200))


async def counts_the_work_of_each_level_alone(store):
    await store.issue(work("w-1", 60))
    for key, change in (("w-2", {"level": "mid"}), ("w-3", {"course": "lamps"}),
                        ("w-4", {"hero": 5, "contact": "contact-otto"}), ("w-5", {"scope": OTHER})):
        assert (await store.issue(work(key, 60, **change))).coins == 60
    assert await store.credited_work(SCOPE, HERO, COURSE, "senior") == 0
    await store.issue(credit("c", 400))
    assert await store.credited_work(SCOPE, HERO, COURSE, "junior") == 60


async def gives_no_more_extras_than_the_limit(store):
    for n in range(2):
        await store.issue(credit(f"x-{n}", reason=REASON_EXTRA))
    with pytest.raises(TokenRefused):
        await store.issue(credit("x-2", reason=REASON_EXTRA))
    assert (await store.issue(credit("x-1", reason=REASON_EXTRA))).coins == 25          # the same event again
    await store.issue(credit("x-3", reason=REASON_EXTRA, level="mid"))
    for n in range(4):
        await store.issue(credit(f"own-{n}", reason=REASON_EXTRA, course=LEAGUE_COURSE))
    assert await store.coin_total(SCOPE, HERO) == 25 * 7
    assert await store.coin_total(SCOPE, HERO, course=LEAGUE_COURSE) == 100


async def lists_a_member_by_hero(store):
    await store.issue(credit("c-1", 25))
    await store.issue(credit("c-2", 10, course="lamps", contact="contact-iris-2"))
    await store.issue(credit("c-3", 90, hero=5, contact="contact-otto"))
    rows = await store.of_hero(SCOPE, HERO)
    assert {row.event_key for row in rows} == {"c-1", "c-2"}
    assert [row.number for row in rows] == sorted(row.number for row in rows)
    assert await store.coin_total(SCOPE, HERO) == 35
    assert await store.coin_total(SCOPE, HERO, course="lamps") == 10


async def lists_a_contact(store):
    own = await store.issue(opening("mine", hero=HERO, contact=CONTACT))
    paid = await store.issue(credit("c-1"))
    await store.issue(opening("the-class"))
    await store.issue(credit("c-2", hero=5, contact="contact-otto"))
    rows = await store.of_contact(SCOPE, CONTACT)
    assert {row.number for row in rows} == {own.number, paid.number}
    assert [row.number for row in rows] == sorted(row.number for row in rows)
    assert await store.of_contact(SCOPE, "") == []


async def has_nothing_for_hero_zero(store):
    await store.issue(opening())
    assert await store.of_hero(SCOPE, 0) == [] and await store.badges_of(SCOPE, 0) == []
    assert await store.coin_total(SCOPE, 0) == 0 and await store.credited_work(SCOPE, 0, COURSE, "junior") == 0


async def gives_a_badge_once_and_no_coins_for_it(store):
    first = await store.issue(badge(12))
    assert first.coins == 0
    assert await store.issue(badge(12, course="lamps")) == first
    await store.issue(badge(11))
    assert [row.value for row in await store.badges_of(SCOPE, HERO)] == [11, 12]
    assert await store.badges_of(SCOPE, 5) == [] and await store.badges_of(OTHER, HERO) == []
    assert await store.coin_total(SCOPE, HERO) == 0 and await store.of_hero(SCOPE, HERO) == []


async def gives_the_last_opening_of_a_class(store):
    await store.issue(opening("open-a"))
    last = await store.issue(opening("open-b", due_on="2031-05-30"))
    await store.issue(opening("mine", hero=HERO, contact=CONTACT))
    await store.issue(opening("theirs", group="group-tower"))
    assert await store.class_opening(SCOPE, GROUP, COURSE, "junior") == last


async def keeps_the_places_of_a_release(store):
    release = dict(group=GROUP, course=COURSE, level="junior", since="2031-03-09T18:30:01+00:00", quota=2)

    async def take(hero, **change):
        return await store.take_question_place(SCOPE, hero=hero, contact=f"contact-{hero}", **{**release, **change})

    assert [await take(hero) for hero in (1, 2, 3, 1)] == [True, True, False, True]
    assert await take(3, since="2031-06-01T09:00:00+00:00") and await take(3, level="mid")
    assert await take(3, group="group-tower") and await take(3, course="lamps") and await take(3, quota=3)
    assert not await take(4, since="2031-07-01T09:00:00+00:00", quota=0)
    assert await store.coin_total(SCOPE, 1) == 0 and await store.of_hero(SCOPE, 1) == []


async def gives_the_credits_since_a_time(store):
    first = await store.issue(credit("c-1"))
    await store.issue(opening())
    second = await store.issue(work("w-1", 60))
    for since, keys in ((first.issued_at, ["c-1", "w-1"]), (second.issued_at, ["w-1"]), ("2031-03-09", ["c-1", "w-1"]),
                        ("2031-03-09T15:30:03-03:00", ["w-1"]), ("2031-03-10", []), ("2031-03-09T18:30:04", [])):
        assert [row.event_key for row in await store.credits_since(SCOPE, since)] == keys, since


async def keeps_companies_apart(store):
    mine, theirs = await store.issue(credit("same", 25)), await store.issue(credit("same", 90, scope=OTHER))
    await store.issue(opening())
    assert (await store.coin_total(SCOPE, HERO), await store.coin_total(OTHER, HERO)) == (25, 90)
    assert await store.of_hero(OTHER, HERO) == await store.of_contact(OTHER, CONTACT) == [theirs]
    assert await store.credits_since(OTHER, "2031-01-01") == [theirs] and mine != theirs
    assert await store.class_opening(OTHER, GROUP, COURSE, "junior") is None
    if mine.number != theirs.number:
        assert await store.by_number(OTHER, mine.number) is None


CONTRACT = (keeps_an_opening, gives_what_only_a_store_gives, returns_the_first_row_of_an_event,
            refuses_an_event_of_somebody_else, pays_only_what_the_work_grew, counts_the_work_of_each_level_alone,
            gives_no_more_extras_than_the_limit, lists_a_member_by_hero, lists_a_contact,
            has_nothing_for_hero_zero, gives_a_badge_once_and_no_coins_for_it,
            gives_the_last_opening_of_a_class, keeps_the_places_of_a_release, gives_the_credits_since_a_time,
            keeps_companies_apart)


@pytest.mark.parametrize("check", CONTRACT, ids=[check.__name__ for check in CONTRACT])
async def test_the_store_in_memory(check):
    await check(new_store())


def test_the_store_in_memory_is_a_token_store():
    assert isinstance(new_store(), TokenStore)


@pytest.mark.parametrize("scope", ["", "  ", None], ids=repr)
@pytest.mark.parametrize("ask", [
    lambda s, scope: s.by_number(scope, 5), lambda s, scope: s.class_opening(scope, GROUP, COURSE, "junior"),
    lambda s, scope: s.of_contact(scope, CONTACT), lambda s, scope: s.of_hero(scope, HERO),
    lambda s, scope: s.badges_of(scope, HERO), lambda s, scope: s.coin_total(scope, HERO),
    lambda s, scope: s.credited_work(scope, HERO, COURSE, "junior"),
    lambda s, scope: s.credits_since(scope, "2031-01-01"),
    lambda s, scope: s.take_question_place(scope, group=GROUP, course=COURSE, level="junior", since="x",
                                           hero=HERO, contact=CONTACT, quota=2),
], ids=["by_number", "class_opening", "of_contact", "of_hero", "badges_of", "coin_total", "credited_work",
        "credits_since", "take_question_place"])
async def test_a_question_without_a_company_is_refused(ask, scope):
    with pytest.raises(TokenRefused, match="^scope "):
        await ask(new_store(), scope)


@pytest.mark.parametrize("quota", [None, float("nan"), float("inf"), "2", True], ids=repr)
async def test_a_quota_that_is_no_number_is_refused_and_never_unlimited(quota):
    with pytest.raises(TokenRefused):
        await new_store().take_question_place(SCOPE, group=GROUP, course=COURSE, level="junior", since="x",
                                              hero=HERO, contact=CONTACT, quota=quota)


@pytest.mark.parametrize("change", [{"hero": 0}, {"contact": ""}, {"group": ""}, {"course": ""}, {"level": "x"},
                                    {"since": ""}], ids=lambda c: next(iter(c)))
async def test_a_place_that_says_too_little_is_refused(change):
    store = new_store()
    with pytest.raises(TokenRefused):
        await store.take_question_place(SCOPE, **{
            "group": GROUP, "course": COURSE, "level": "junior", "since": "x", "hero": HERO, "contact": CONTACT,
            "quota": 3, **change})
    assert store._rows == {}


async def test_the_credits_since_a_time_are_in_the_order_they_were_issued():
    clock = Clock()
    store = new_store(now=clock)
    await store.issue(credit("later"))
    clock.at = START - timedelta(hours=1)
    await store.issue(credit("sooner"))
    assert [row.event_key for row in await store.credits_since(SCOPE, "2031-03-09")] == ["sooner", "later"]


@pytest.mark.parametrize("since", ["", "yesterday", None, 7], ids=repr)
async def test_a_time_that_cannot_be_read_is_not_an_empty_answer(since):
    with pytest.raises(TokenRefused) as refused:
        await new_store().credits_since(SCOPE, since)
    assert "yesterday" not in str(refused.value)


async def test_events_at_the_same_time_are_one_token_and_one_payment():
    store = new_store()
    same = await asyncio.gather(*(store.issue(credit("same")) for _ in range(5)))
    assert len({row.number for row in same}) == 1
    await asyncio.gather(*(store.issue(work(f"w-{n}", 60)) for n in range(5)))
    assert await store.coin_total(SCOPE, HERO) == 25 + 60
    took = await asyncio.gather(*(store.take_question_place(
        SCOPE, group=GROUP, course=COURSE, level="junior", since="x", hero=hero, contact="c", quota=3)
        for hero in range(1, 9)))
    assert took.count(True) == 3


async def test_a_number_the_company_has_is_not_given_again(monkeypatch):
    store, numbers = new_store(), iter([7, 7, 7, 8, 7])
    monkeypatch.setattr(T, "new_number", lambda: next(numbers))
    assert [(await store.issue(credit(f"c-{n}"))).number for n in range(2)] == [7, 8]
    assert (await store.issue(credit("c", scope=OTHER))).number == 7
    monkeypatch.setattr(T, "new_number", lambda: 7)
    with pytest.raises(RuntimeError):
        await store.issue(credit("c-9"))
    assert len(await store.of_hero(SCOPE, HERO)) == 2


async def test_a_clock_with_no_zone_is_refused():
    with pytest.raises(ValueError):
        await new_store(now=lambda: datetime(2031, 3, 9, 15, 30)).issue(credit("c"))
