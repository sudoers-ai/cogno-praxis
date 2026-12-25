"""``league.issuer``: the key and the code of a member's own opening, and who it may be made for. Every hero,
contact and course is invented."""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from cogno_praxis.league import issuer as I
from cogno_praxis.league.entry import EntryOpening, policy_from_mapping
from cogno_praxis.league.keys import discipline_token, read_opening_code
from cogno_praxis.league.records import Member, Term
from cogno_praxis.league.texts import RoomTextRefused, room_text
from cogno_praxis.league.tokens import OPENING, InMemoryTokenStore, TokenRefused

SCOPE, HERO, CONTACT = "scope-kites", 90_417, "contact-iris"
DAY = date(2031, 3, 9)
OPENING_BLOCK = EntryOpening("first_knots", "beginner", hours=15, minutes=30, hint_pct=5)
POLICY = policy_from_mapping({"entry": {"deadline_days": 13}})
MEMBER = Member(SCOPE, HERO, contact=CONTACT, certificate_day="2031-03-09")
#: The code of ``MEMBER`` when its number is 1234567, as it was first written down.
WRITTEN = "OS-2005GK3PQJ00XJGXS07GF0M9DD1XQ78"


def store() -> InMemoryTokenStore:
    return InMemoryTokenStore(max_extras=1, now=lambda: datetime(2031, 3, 9, 15, 30, tzinfo=timezone.utc))


async def entry_code(tokens, member=MEMBER, **kw):
    return await I.issue_entry_code(member, **{"scope": SCOPE, "tokens": tokens, "entry": OPENING_BLOCK,
                                               "policy": POLICY, **kw})


async def personal(tokens, **kw):
    return await I.issue_personal(tokens, **{
        "scope": SCOPE, "event_key": "k", "hero": HERO, "contact": CONTACT, "opened_on": DAY, "days": 13,
        "opening": OPENING_BLOCK, **kw})


# ── the formats ──────────────────────────────────────────────────────────────────────────────────────

def test_the_key_of_the_entry_keeps_its_bytes():
    assert I.entry_key(90_417) == I.entry_key(90_417, 1) == "entrada|90417"
    assert I.entry_key(90_417, 2) == "entrada|90417|v2" and I.entry_key(7, 13) == "entrada|7|v13"
    assert I.ENTRY_GROUP == "liga:entrada"


async def test_the_entry_code_and_its_row_keep_their_bytes(monkeypatch):
    monkeypatch.setattr("cogno_praxis.league.tokens.new_number", lambda: 1_234_567)
    tokens = store()
    assert await entry_code(tokens) == WRITTEN
    row = await tokens.by_number(SCOPE, 1_234_567)
    assert (row.kind, row.event_key, row.group) == (OPENING, "entrada|90417", "liga:entrada")
    assert (row.opened_on, row.due_on) == ("2031-03-09", "2031-03-22")
    assert (row.contact, row.hero, row.course, row.level) == (CONTACT, HERO, "first_knots", "beginner")


async def test_the_code_says_the_hero_the_days_and_the_whole_rate():
    read = read_opening_code(await entry_code(store()))
    assert not read.for_class and read.email_token == HERO
    assert read.discipline_token == discipline_token("first_knots")
    assert (read.opened_on, read.due_on) == (DAY, date(2031, 3, 22))
    assert (read.hours, read.minutes, read.hint_pct) == (15, 30, 5)


# ── the same code, and a new one each round ──────────────────────────────────────────────────────────

async def test_asking_again_gives_the_first_code_whatever_changed():
    tokens = store()
    first = await entry_code(tokens)
    again = await entry_code(tokens, replace(MEMBER, contact="contact-iris-2", certificate_day="2031-05-01"),
                             entry=replace(OPENING_BLOCK, hours=40, minutes=1),
                             policy=policy_from_mapping({"entry": {"deadline_days": 40}}))
    assert again == first
    assert await I.issue_entry(HERO, DAY, scope=SCOPE, contact=CONTACT, tokens=tokens, entry=OPENING_BLOCK,
                               policy=POLICY) == first


async def test_a_new_round_has_a_code_of_its_own_with_days_of_its_own():
    tokens = store()
    first = await entry_code(tokens)
    term = Term(started_at="2031-06-02T15:30:00-03:00", round=2)
    second = await entry_code(tokens, term=term)
    assert second != first and await entry_code(tokens, term=term) == second
    assert read_opening_code(second).opened_on == date(2031, 6, 2)
    assert read_opening_code(second).due_on == date(2031, 6, 15)
    assert {row.event_key for row in await tokens.of_contact(SCOPE, CONTACT)} == {
        "entrada|90417", "entrada|90417|v2"}


@pytest.mark.parametrize("round", [0, -1, None, "2", 2.0, True], ids=repr)
def test_a_round_that_is_no_number_never_gives_the_first_key_again(round):
    with pytest.raises(ValueError):
        I.for_round("k", round)


@pytest.mark.parametrize("member,term,day", [
    (MEMBER, Term(), DAY), (MEMBER, Term(started_at="2031-06-02T15:30:00-03:00"), DAY),
    (MEMBER, Term(started_at="2031-06-02T15:30:00-03:00", round=2), date(2031, 6, 2)),
    (MEMBER, Term(round=2), None), (replace(MEMBER, certificate_day=None), Term(), None),
    (replace(MEMBER, certificate_day=""), Term(), None),
], ids=["certificate", "first_round", "second_round", "no_start", "no_certificate", "empty"])
def test_the_day_the_entry_counts_from(member, term, day):
    assert I.entry_opened_on(member, term) == day


@pytest.mark.parametrize("member,term", [
    (replace(MEMBER, certificate_day="friday-secret"), Term()), (MEMBER, Term(started_at="friday-secret", round=2)),
], ids=["certificate", "round"])
async def test_a_day_that_cannot_be_read_is_said_and_gives_no_code(member, term):
    tokens = store()
    with pytest.raises(ValueError) as said:
        await entry_code(tokens, member, term=term)
    assert "friday" not in str(said.value) and await tokens.of_contact(SCOPE, CONTACT) == []


async def test_no_course_or_no_day_is_no_code():
    tokens = store()
    assert await entry_code(tokens, entry=EntryOpening("")) is None
    assert await entry_code(tokens, replace(MEMBER, certificate_day=None)) is None
    assert await tokens.of_contact(SCOPE, CONTACT) == []


# ── whose it is ──────────────────────────────────────────────────────────────────────────────────────

async def test_a_member_of_another_company_has_no_code_here():
    tokens = store()
    with pytest.raises(ValueError):
        await entry_code(tokens, replace(MEMBER, scope="scope-lamps"))
    assert await tokens.of_contact(SCOPE, CONTACT) == []


@pytest.mark.parametrize("change", [
    {"hero": 0, "contact": ""}, {"hero": 0}, {"contact": ""}, {"contact": "  "}, {"scope": ""}, {"hero": None},
    {"hero": -1}, {"hero": 1 << 30}, {"event_key": ""},
], ids=["nobody", "no_hero", "no_contact", "blank_contact", "no_company", "hero_none", "hero_below",
        "hero_too_big", "no_event"])
async def test_a_personal_code_is_never_a_class_code(change):
    tokens = store()
    with pytest.raises(TokenRefused):
        await personal(tokens, **change)
    assert tokens._rows == {}


@pytest.mark.parametrize("hero,contact", [(0, ""), (0, CONTACT), (HERO, "")], ids=["nobody", "no_hero", "no_contact"])
async def test_whose_it_is_does_not_wait_for_the_store_to_ask(hero, contact):
    class Trusting:
        async def issue(self, token):
            raise AssertionError

    with pytest.raises(TokenRefused):
        await personal(Trusting(), hero=hero, contact=contact)


@pytest.mark.parametrize("change", [
    {"days": -1}, {"days": None}, {"days": 1.5}, {"days": True}, {"days": 1 << 15}, {"days": 10 ** 40},
    {"opened_on": date(2025, 12, 31)}, {"opened_on": date(9999, 12, 31)},
], ids=["below", "none", "float", "bool", "too_many", "huge", "too_early", "too_late"])
async def test_days_a_code_cannot_carry_are_refused(change):
    tokens = store()
    with pytest.raises(TokenRefused):
        await personal(tokens, **change)
    assert tokens._rows == {}


async def test_the_longest_and_the_shortest_code():
    code, row = await personal(store(), days=0)
    assert read_opening_code(code).due_on == DAY and row.due_on == "2031-03-09"
    code, _row = await personal(store(), opened_on=date(2026, 1, 1), days=(1 << 15) - 1)
    assert read_opening_code(code).due_on == date(2026, 1, 1) + timedelta(days=(1 << 15) - 1)


@pytest.mark.parametrize("wrong", [
    {"hero": 5}, {"hero": 0, "contact": ""}, {"scope": "scope-lamps"}, {"course": "lamps"}, {"level": "mid"}],
    ids=["another_hero", "a_class", "another_company", "another_course", "another_level"])
async def test_a_row_of_somebody_else_never_becomes_a_code(wrong):
    class Confused(InMemoryTokenStore):
        async def issue(self, token):
            return replace(await super().issue(token), **wrong)

    tokens = Confused(max_extras=1, now=lambda: datetime(2031, 3, 9, tzinfo=timezone.utc))
    with pytest.raises(TokenRefused):
        await personal(tokens)


@pytest.mark.parametrize("word", ["liga", "_exit", "first-knots", "First_knots"])
async def test_what_is_not_a_course_gives_no_code_and_writes_nothing(word):
    entry, tokens = replace(OPENING_BLOCK, discipline_id=word), store()
    with pytest.raises(TokenRefused, match="course"):
        await entry_code(tokens, entry=entry)
    with pytest.raises(TokenRefused, match="course"):
        await I.issue_entry(HERO, DAY, scope=SCOPE, contact=CONTACT, tokens=tokens, entry=entry, policy=POLICY)
    with pytest.raises(TokenRefused, match="course"):
        await personal(tokens, opening=entry)
    assert await tokens.of_contact(SCOPE, CONTACT) == []


async def test_two_heroes_with_one_event_are_refused():
    tokens = store()
    await personal(tokens)
    with pytest.raises(TokenRefused):
        await personal(tokens, hero=5, contact="contact-otto")


async def test_a_store_that_fails_is_said():
    class Down(InMemoryTokenStore):
        async def issue(self, token):
            raise ConnectionError

    with pytest.raises(ConnectionError):
        await entry_code(Down(max_extras=1, now=lambda: datetime(2031, 3, 9, tzinfo=timezone.utc)))


# ── a code is private ────────────────────────────────────────────────────────────────────────────────

async def test_a_room_never_reads_it():
    code = await entry_code(store())
    with pytest.raises(RoomTextRefused):
        room_text(f"here it is: {code}")


@pytest.mark.parametrize("name", ["tokens", "issuer", "path", "opening", "deadline"])
def test_the_modules_that_make_codes_have_no_way_to_a_room_and_no_log(name):
    tree = ast.parse((Path(I.__file__).parent / f"{name}.py").read_text(encoding="utf-8"))
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    used |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    used |= {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
             for alias in node.names}
    assert not used & {"Sender", "RoomText", "room_text", "room", "to_room", "to_address", "to_contact",
                       "logging", "getLogger", "print"}
