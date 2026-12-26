"""``league.delivery``: what a pasted delivery is worth, to whom, once, and the question it opens. Every hero,
contact, course, number and document is invented."""

from __future__ import annotations

import ast
import asyncio
import json
from dataclasses import FrozenInstanceError, fields, replace
from datetime import date
from pathlib import Path

import pytest

from cogno_praxis.bookkeeper.ledger import LedgerError
from cogno_praxis.league import delivery as D
from cogno_praxis.league.book import CatalogCourse, Economy, debt_account, hero_account, purchase_key
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.keys import (
    LEVELS,
    CreditKind,
    email_token,
    hero_code,
    make_credit_code,
    read_badge_code,
)
from cogno_praxis.league.path import PathWords, course_path
from cogno_praxis.league.path_chat import PathChat
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import STATE_BLOCKED, Loan
from cogno_praxis.league.texts import PackRefused
from cogno_praxis.league.tokens import (
    BADGE,
    CREDIT,
    LEAGUE_COURSE,
    REASON_EXTRA,
    REASON_QUESTION,
    REASON_WORK,
    InMemoryTokenStore,
    LeagueToken,
    TokenRefused,
    badge_code_of,
    opening_code_of,
)
from tests.unit._league_delivery import (
    CONFIG,
    COURSE,
    HOURS,
    NAME,
    NO_QUESTIONS,
    ROOM,
    SPECS,
    Rig,
)
from tests.unit._league_documents import SECRETS, bank_text, question
from tests.unit._league_doubles import (
    CONTACT,
    HERO,
    OTHER_SCOPE,
    SCOPE,
    Clock,
    People,
    Purse,
    certificate,
    member,
)
from tests.unit._league_marker import marker_texts, says

PRIVATE = D.PRIVATE_ROOM


async def a_rig(*levels: str, **more) -> Rig:
    rig = Rig(**more)
    for level in levels or ("beginner",):
        await rig.opens(level)
    return rig


def asked_first(rig: Rig, question: str, level: str = "beginner") -> str:
    """The first question of a delivery, as the room reads it."""
    known = rig.bank.by_id(question)
    shuffled = rig.bank.shuffle(known, rig.hero, attempt=1)
    return "\n\n".join([
        says("delivery.question", name=NAME, course="Tea blending", level=f"<level {level}>",
             item=known.item),
        known.statement, "\n".join(f"{x}) {option}" for x, option in zip("ABCD", shuffled.options)),
        says("delivery.how_to_answer", deadline="<duration 5400>")])


def work(row: LeagueToken) -> str:
    return says("delivery.work_block", level=f"<level {row.level}>", coins=str(row.value), code=code_of(row))


def code_of(row: LeagueToken) -> str:
    kind = CreditKind.WORK if row.reason == REASON_WORK else CreditKind.QUESTION
    return make_credit_code(hero=row.hero, discipline_id=row.course, level=row.level, kind=kind,
                            value=row.value, number=row.number)


# ── the formats ──────────────────────────────────────────────────────────────────────────────────────

async def test_the_open_question_keeps_the_keys_of_its_document():
    rig = await a_rig()
    await rig.delivers(referred=777)
    pid = rig.pocket.open["pid"]
    assert json.loads(rig.pocket.blob) == {
        "hero": HERO, "curso": COURSE, "nivel": "beginner", "pid": pid,
        "letra": rig.bank.shuffle(rig.bank.by_id(pid), HERO).right_letter, "tentativa": 1, "ids": [pid],
        "novos": {"beginner": 150}, "itens": ["step 1", "step 2", "step 3"],
        "ate": rig.clock.at.timestamp() + 5_400, "completos": ["beginner"], "indicou": 777, "taxa": 50,
        "sala": ROOM}
    assert list(rig.pocket.open) == ["hero", "curso", "nivel", "pid", "letra", "tentativa", "ids", "novos",
                                     "itens", "ate", "completos", "indicou", "taxa", "sala"]
    assert rig.pocket.ttl == 5_400 and D.PRIVATE_ROOM == "liga:privado"


WRITTEN = {"hero": 7, "curso": "kites", "nivel": "junior", "pid": "U-1", "letra": "C", "tentativa": 2,
           "ids": ["U-1", "U-4"], "novos": {"junior": 60}, "itens": ["call j1"], "ate": 1.9e9,
           "completos": ["junior"], "indicou": 0, "taxa": 30, "sala": "room-b"}


def test_a_question_that_was_stored_reads_back_as_it_was_written():
    read = D.read_open_question(json.dumps(WRITTEN))
    assert json.loads(read.dump()) == WRITTEN
    assert (read.hero, read.course, read.level, read.question, read.letter, read.attempt) == (
        7, "kites", "junior", "U-1", "C", 2)
    assert (read.new, read.until, read.rate, read.room) == ({"junior": 60}, 1.9e9, 30, "room-b")
    assert "C" not in repr(read) and "kites" not in repr(read)
    least = D.read_open_question(json.dumps({**WRITTEN, "hero": 1, "novos": {"junior": 1}}))
    assert (least.hero, least.new) == (1, {"junior": 1})


@pytest.mark.parametrize("older, complete", [
    ({"trilha": True}, ("beginner",)), ({"trilha": False}, ()), ({"trilha": 1}, ()), ({}, ()),
    ({"completos": None, "trilha": True}, ()), ({"completos": ["senior", "junior"]}, ("junior", "senior")),
], ids=["steps_done", "steps_not_done", "not_a_bool", "nothing_said", "newer_key_wins", "in_order"])
def test_a_document_written_before_a_key_existed_is_still_read(older, complete):
    d = {key: value for key, value in WRITTEN.items() if key not in ("completos", "indicou", "taxa", "sala",
                                                                      "ids", "itens", "ate")}
    read = D.read_open_question(json.dumps({**d, **older}))
    assert (read.complete, read.referrer, read.rate, read.room, read.asked, read.items, read.until) == (
        complete, 0, 0, "", (), (), None)


@pytest.mark.parametrize("wrong", [
    {"hero": "7"}, {"hero": 0}, {"hero": True}, {"nivel": "expert"}, {"letra": "E"}, {"letra": "AB"},
    {"letra": ""}, {"letra": 1}, {"tentativa": 3}, {"tentativa": 0}, {"tentativa": True}, {"tentativa": "1"},
    {"novos": {"junior": 0}}, {"novos": {"expert": 5}}, {"novos": {"junior": "60"}}, {"novos": None},
    {"ids": "U-1"}, {"ids": [1]}, {"itens": {}}, {"completos": "junior"}, {"indicou": -1}, {"taxa": 1.5},
    {"curso": 3}, {"pid": None}, {"fechada": True},
], ids=lambda wrong: "-".join(f"{key}_{value!r}" for key, value in wrong.items()))
def test_half_a_question_is_no_question(wrong):
    assert D.read_open_question(json.dumps({**WRITTEN, **wrong})) is None


@pytest.mark.parametrize("blob", [None, "", "{", "[]", "3", "null", '"a"'], ids=repr)
def test_what_is_not_a_document_is_no_question(blob):
    assert D.read_open_question(blob) is None


@pytest.mark.parametrize("until", [None, 0, -5, True, "1.9e9", 1e30, 10 ** 400, float("nan"), float("inf")],
                         ids=["none", "zero", "negative", "bool", "text", "far", "huge", "nan", "infinite"])
def test_a_deadline_that_is_no_time_is_not_known(until):
    assert D.read_open_question(json.dumps({**WRITTEN, "ate": until})).until is None


async def test_the_events_of_the_credits_keep_their_bytes():
    rig = await a_rig()
    await rig.delivers()
    await rig.answers(right=True)
    rows = await rig.credits()
    assert [row.event_key for row in rows if row.reason == REASON_WORK] == [f"t:{HERO}:{COURSE}:beginner:150"]
    assert [row.event_key for row in rows if row.reason == REASON_QUESTION] == [f"p:{HERO}:{COURSE}:beginner"]
    assert {(row.group, row.contact) for row in rows} == {(ROOM, CONTACT)}


# ── the numbers ──────────────────────────────────────────────────────────────────────────────────────
DEFAULTS = D.DeliveryDefaults(**CONFIG, quota=6, max_quota=400)


def test_the_blocks_of_the_configuration_are_read_over_the_defaults():
    config = D.delivery_config({"question": {"hours": 0.3, "second_try": 1, "private": 0.9},
                                "quota": {"first": 12}}, defaults=DEFAULTS)
    assert config == D.DeliveryConfig(question_share=0.3, second_share=1.0, private_share=0.9,
                                      open_seconds=5_400, seen_seconds=864_000, quota=12)
    untouched = D.DeliveryConfig(**CONFIG, quota=0)
    for data in (None, [], {}, {"question": None, "quota": None}, {"question": [], "quota": 3}):
        assert D.delivery_config(data, defaults=DEFAULTS) == untouched


@pytest.mark.parametrize("share", [0, -0.5, 1.01, True, "0.5", None, float("nan"), float("inf"), 10 ** 400],
                         ids=["zero", "negative", "above_one", "bool", "text", "none", "nan", "infinite",
                              "huge"])
def test_a_share_that_is_not_one_is_the_defaults(share):
    config = D.delivery_config({"question": {"hours": share, "second_try": share, "private": share}},
                               defaults=DEFAULTS)
    assert config == D.DeliveryConfig(**CONFIG)


@pytest.mark.parametrize("first, quota", [
    (0, 0), (-3, 0), (1, 1), (400, 400), (401, 400), (10 ** 400, 400), (True, 6), ("9", 6), (9.0, 6),
    (None, 6),
], ids=["off", "negative", "one", "most", "above", "huge", "bool", "text", "float", "nothing"])
def test_the_quota_that_a_block_asks_for(first, quota):
    assert D.delivery_config({"quota": {"first": first}}, defaults=DEFAULTS).quota == quota
    assert D.delivery_config({"quota": {}}, defaults=DEFAULTS).quota == 6


@pytest.mark.parametrize("wrong", [
    {"question_share": 0}, {"second_share": 1.5}, {"private_share": True}, {"question_share": float("nan")},
    {"open_seconds": 0}, {"seen_seconds": 1.5}, {"open_seconds": True}, {"quota": -1}, {"quota": True},
], ids=lambda wrong: "-".join(f"{key}_{value!r}" for key, value in wrong.items()))
def test_a_configuration_that_makes_no_sense_is_refused(wrong):
    with pytest.raises(ValueError):
        D.DeliveryConfig(**{**CONFIG, **wrong})
    with pytest.raises(ValueError):
        D.DeliveryDefaults(**{**CONFIG, "quota": 6, "max_quota": 400, **wrong})


@pytest.mark.parametrize("wrong", [{"quota": 0}, {"max_quota": 5}, {"max_quota": True}, {"max_quota": 9.0}],
                         ids=lambda wrong: "-".join(f"{key}_{value!r}" for key, value in wrong.items()))
def test_the_default_quota_is_a_limit_within_the_highest(wrong):
    with pytest.raises(ValueError):
        D.DeliveryDefaults(**{**CONFIG, "quota": 6, "max_quota": 400, **wrong})


def test_the_default_quota_may_be_one_and_may_be_the_highest():
    assert D.DeliveryConfig(**{**CONFIG, "open_seconds": 1}).open_seconds == 1
    assert D.DeliveryDefaults(**{**CONFIG, "quota": 1, "max_quota": 1}).quota == 1


def test_the_coins_of_a_question_round_a_half_up_at_each_share():
    whole = D.DeliveryConfig(**{**CONFIG, "question_share": 1})
    assert [D.question_coins(rate, 1, whole) for rate in (-9, 0, 1)] == [0, 0, 1]
    config = D.DeliveryConfig(**CONFIG)
    assert [D.question_coins(rate, 1, config) for rate in (50, 90, 7, 1, 0, -9)] == [20, 36, 3, 0, 0, 0]
    assert [D.question_coins(rate, 2, config) for rate in (50, 90, 14, 6)] == [5, 9, 2, 1]
    assert [D.question_coins(rate, 1, config, private=True) for rate in (50, 90, 25)] == [15, 27, 8]
    assert [D.question_coins(rate, 2, config, private=True) for rate in (50, 90, 25)] == [4, 7, 2]


@pytest.mark.parametrize("words", [("", "call"), ("step", " "), (None, "call")], ids=repr)
def test_an_item_has_a_word(words):
    with pytest.raises(ValueError):
        D.ItemWords(*words)


# ── a delivery opens a question, and credits nothing yet ─────────────────────────────────────────────

async def test_a_delivery_is_answered_with_a_question_and_no_coins():
    rig = await a_rig()
    reply = await rig.delivers()
    assert reply == D.Reply(asked_first(rig, rig.pocket.open["pid"]))
    assert await rig.credits() == [] and rig.outbox.sent == []
    assert rig.heard == [("delivery", {"scope": SCOPE, "result": "question", "level": "beginner",
                                       "levels": 1})]


async def test_the_question_is_about_something_they_did():
    rig = await a_rig()
    await rig.delivers(steps=("2",))
    assert rig.pocket.open["pid"] == "G-2"
    rig = await a_rig("beginner", "junior")
    await rig.delivers(steps=("1",), calls=("j2",))
    assert rig.pocket.open["pid"] == "U-2" and rig.pocket.open["itens"] == ["step 1", "call j2"]


async def test_a_later_delivery_of_a_level_chooses_its_question_again():
    many = bank_text(*(question(f"G-{n}", f"step {n % 3 + 1}") for n in range(1, 13)),
                     head="Steps: 1, 2, 3, 4\nExtras: 4\n")
    for hero in range(700, 712):
        rig = await a_rig(hero=hero, document=many)
        said = {"done_items": ("step 1", "step 2")}
        await rig.delivers(steps=("1", "2"))
        assert rig.pocket.open["pid"] == rig.bank.pick("beginner", hero, attempt=1, round=0, **said).id
        rig.pocket.blob = json.dumps({**rig.pocket.open, "pid": "G-77", "tentativa": 2, "ids": []})
        await rig.delivers(steps=("1", "2"))
        assert rig.pocket.open["pid"] == rig.bank.pick("beginner", hero, attempt=2, round=0, **said).id
        rig.pocket.blob = None
        await rig.tokens.issue(LeagueToken(
            SCOPE, CREDIT, "k", group=ROOM, contact=CONTACT, hero=hero, course=COURSE, level="beginner",
            value=50, reason=REASON_WORK))
        await rig.delivers(steps=("1", "2"))
        assert rig.pocket.open["pid"] == rig.bank.pick("beginner", hero, attempt=1, round=50, **said).id


async def test_the_last_question_the_room_read_is_not_asked_again():
    rig = await a_rig()
    await rig.delivers(steps=("1", "2"))
    first = rig.bank.by_id(rig.pocket.open["pid"])
    rig = await a_rig()
    await rig.delivers(steps=("1", "2"), avoid=first.statement)
    assert rig.pocket.open["pid"] != first.id


async def test_nothing_of_the_answer_is_in_what_a_room_reads_or_in_what_is_told():
    rig = await a_rig("beginner", "junior")
    seen = [await rig.delivers(calls=("j1",)), await rig.answers(right=False)]
    for blob in (D.read_open_question(rig.pocket.blob), rig.ports, *seen):
        assert not any(secret in repr(blob) for secret in SECRETS)
    seen.append(await rig.answers(right=False))
    # An option is read with the others: what may not be there is which one is right.
    said = "\n".join(reply.text for reply in seen) + repr(rig.heard)
    assert "@@WHY@@" not in said and "@@READING@@" not in said and "explain" not in said
    assert "@@RIGHT@@" not in seen[-1].text and "@@WHY@@" in rig.outbox.texts[0]


# ── the work: what counts, and what it is worth ──────────────────────────────────────────────────────

async def test_each_level_is_paid_by_its_own_opening():
    rig = await a_rig("beginner", "junior", "senior")
    await rig.delivers(steps=("1", "2"), calls=("j1", "j3", "s2"))
    assert rig.pocket.open["novos"] == {"beginner": 100, "junior": 180, "senior": 210}
    assert (rig.pocket.open["nivel"], rig.pocket.open["taxa"]) == ("senior", 210)


async def test_an_extra_step_earns_nothing_and_is_not_missed():
    rig = await a_rig()
    await rig.delivers(steps=("1", "2", "3", "4"))
    assert rig.pocket.open["novos"] == {"beginner": 150} and rig.pocket.open["completos"] == ["beginner"]
    rig = await a_rig()
    await rig.delivers(steps=("1", "2", "4"))
    assert rig.pocket.open["novos"] == {"beginner": 100} and rig.pocket.open["completos"] == []


async def test_a_level_is_whole_with_all_of_its_calls():
    rig = await a_rig(*LEVELS)
    await rig.delivers(steps=("1",), calls=("j1", "j2", "j3", "p1", "p2", "s1", "s2", "s3"))
    assert rig.pocket.open["completos"] == ["junior", "senior"]


async def test_a_course_that_does_not_say_its_steps_is_never_whole():
    rig = await a_rig("beginner", "junior", document=bank_text(head=""))
    await rig.delivers(steps=(), declared=(), calls=("j1", "j2", "j3"))
    assert [(row.level, row.complete) for row in await rig.credits()] == [("junior", True)]


async def test_a_code_made_before_the_course_gained_a_step_is_still_of_the_course():
    rig = await a_rig(document=bank_text(head="Steps: 1, 2, 3, 4\n"))
    await rig.delivers(declared=("1", "2", "3"))
    assert [(row.value, row.complete) for row in await rig.credits()] == [(150, False)]


@pytest.mark.parametrize("which", ["unknown", "another_course", "a_credit", "another_company",
                                   "another_level"])
async def test_a_number_that_is_not_the_opening_of_the_level_opens_nothing(which):
    rig = await a_rig()
    number = rig.openings["beginner"]
    if which == "unknown":
        number = number % 1_000 + 1
    if which == "another_course":
        number = await rig.opens(course="kites")
    if which == "a_credit":
        number = (await rig.tokens.issue(LeagueToken(
            SCOPE, CREDIT, "k", group=ROOM, contact="contact-rui", hero=5, course=COURSE, level="beginner",
            value=9, reason=REASON_WORK))).number
    if which == "another_company":
        number = await rig.opens(scope=OTHER_SCOPE)
    if which == "another_level":
        number = await rig.opens("junior")
    reply = await rig.delivers(openings={"beginner": number})
    assert reply.text == says("delivery.no_open_level") and rig.results() == ["nothing"]
    assert (await rig.delivers(openings={"beginner": number}, room=PRIVATE)).text == says(
        "delivery.no_open_level_private")
    assert await rig.credits() == [] and rig.pocket.blob is None


async def test_the_rate_of_the_question_is_the_one_of_the_level_it_is_about():
    """Two openings of the same level, one of them named for another: the question pays by the right one."""
    rig = Rig()
    rich = await rig.opens("junior", hours=900)
    right = await rig.opens("junior")
    await rig.delivers(openings={"beginner": rich, "junior": right}, calls=("j1",))
    assert (rig.pocket.open["taxa"], rig.pocket.open["novos"]) == (90, {"junior": 90})
    rig = Rig()
    right, poor = await rig.opens(), await rig.opens(hours=1)
    await rig.delivers(openings={"beginner": right, "junior": poor}, calls=("j1",))
    assert (rig.pocket.open["taxa"], rig.pocket.open["novos"]) == (50, {"beginner": 150})


async def test_a_credit_of_theirs_and_a_row_of_another_company_are_no_opening():
    class Mixed(InMemoryTokenStore):
        async def by_number(self, scope, number):
            return replace(await super().by_number(scope, number), scope=OTHER_SCOPE)
    rig = await a_rig(tokens=Mixed(max_extras=1, now=Clock()))
    assert (await rig.delivers()).text == says("delivery.no_open_level")
    rig = Rig()
    credit = await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "k", group=ROOM, contact=CONTACT, hero=HERO, course=COURSE, level="beginner", value=9,
        reason=REASON_WORK))
    assert (await rig.delivers(openings={"beginner": credit.number})).text == says("delivery.no_open_level")


async def test_the_personal_opening_of_another_hero_opens_nothing_unless_the_application_says_so():
    rig = Rig()
    number = await rig.opens(hero=HERO + 1, contact="contact-rui")
    assert (await rig.delivers()).text == says("delivery.no_open_level")
    for armed in (True, 1, "yes"):
        other = Rig(tokens=rig.tokens, openings_of_others=armed)
        reply = await other.delivers(openings={"beginner": number})
        assert (reply.text == says("delivery.no_open_level")) is (armed is not True)
    own = Rig()
    await own.opens(hero=HERO, contact=CONTACT)
    assert (await own.delivers()).text.startswith("<delivery.question ")


async def test_an_opening_that_does_not_say_when_it_opened_still_counts():
    rig = await a_rig()
    rig.tokens._rows[SCOPE] = [replace(row, opened_on=None) for row in rig.tokens._rows[SCOPE]]
    await rig.delivers()
    assert rig.pocket.open["novos"] == {"beginner": 150}


async def test_a_late_step_is_paid_late_by_the_day_of_the_company():
    """23:00 in the company is already another day elsewhere. The deadline is counted in the company's."""
    rig = Rig(clock=Clock(2031, 3, 20, 23, 0))
    await rig.opens(due="2031-03-04")
    await rig.delivers(steps=("1",))
    assert rig.pocket.open["novos"] == {"beginner": 38}          # one day late: three quarters of 50


# ── whose code it is ─────────────────────────────────────────────────────────────────────────────────
MINE = "iris@example.org"


async def test_the_code_of_another_person_credits_nothing():
    for rig in (await a_rig(emails=(MINE,)), await a_rig(members=People(member(HERO + 1)))):
        reply = await rig.delivers()
        assert reply == D.Reply(says("delivery.other_person")) and rig.results() == ["other_person"]
        assert await rig.credits() == [] and rig.pocket.saved == 0 and rig.outbox.sent == []


async def test_the_record_of_the_contact_wins_over_an_email_that_matches():
    hero = email_token(MINE)
    rig = await a_rig(hero=hero, emails=(MINE,), members=People(member(HERO)))
    assert (await rig.delivers()).text == says("delivery.other_person")
    for members in (None, People()):                     # their own e-mail is enough in a room
        rig = await a_rig(hero=hero, emails=("  IRIS@example.org ",), members=members)
        assert (await rig.delivers()).text.startswith("<delivery.question ")


@pytest.mark.parametrize("members", [None, People()], ids=["no_records", "not_in_them"])
async def test_a_code_nobody_can_tell_the_owner_of_credits_nothing(members):
    rig = await a_rig(members=members)
    assert (await rig.delivers()).text == says("delivery.no_registration")
    assert rig.results() == ["no_registration"] and rig.pocket.saved == 0
    for armed in (True, 1, "true"):
        rig = await a_rig(members=members, unknown_owner=armed)
        assert (await rig.delivers()).text.startswith("<delivery.question ") is (armed is True)


@pytest.mark.parametrize("armed", [False, True], ids=["default", "armed"])
async def test_in_private_only_the_record_of_an_active_member_counts(armed):
    hero = email_token(MINE)
    for members in (People(), People(member(hero, state=STATE_BLOCKED))):
        rig = await a_rig(hero=hero, emails=(MINE,), members=members, unknown_owner=armed)
        assert (await rig.delivers(room=PRIVATE)).text == says("delivery.no_registration")
    rig = await a_rig(members=None, unknown_owner=armed)
    assert (await rig.delivers(room=PRIVATE)).text == says("delivery.try_again")
    assert rig.results() == ["unverified"]


async def test_a_record_that_cannot_be_read_credits_nothing():
    for room in (ROOM, PRIVATE):
        rig = await a_rig(members=People(member(), broken=("by_contact",)), unknown_owner=True)
        assert (await rig.delivers(room=room)).text == says("delivery.try_again")
        assert await rig.credits() == [] and rig.pocket.saved == 0
        assert rig.heard.of("delivery_failed") == [{"scope": SCOPE, "error": "RuntimeError"}]


async def test_the_record_of_another_company_is_not_theirs():
    class Mixed(People):
        async def by_contact(self, scope, contact):
            return member(scope=OTHER_SCOPE)
    rig = await a_rig(members=Mixed(), unknown_owner=True)
    assert (await rig.delivers()).text == says("delivery.other_person")


# ── once ─────────────────────────────────────────────────────────────────────────────────────────────

async def test_the_same_code_again_gives_the_same_codes_and_no_coins():
    rig = await a_rig("beginner", "junior")
    await rig.delivers(calls=("j1",))
    await rig.answers(right=True)
    rows = await rig.credits()
    reply = await rig.delivers(calls=("j1",))
    beginner, junior, question = (next(row for row in rows if (row.reason, row.level) == key) for key in (
        (REASON_WORK, "beginner"), (REASON_WORK, "junior"), (REASON_QUESTION, "junior")))
    assert reply.text == "\n\n".join([
        says("delivery.already_many", course="Tea blending"), work(beginner), work(junior),
        says("delivery.question_block", coins="36", code=code_of(question))])
    assert await rig.credits() == rows
    assert [fields for fields in rig.heard.of("delivery")] == [
        {"scope": SCOPE, "result": "question", "level": "junior", "levels": 2},
        {"scope": SCOPE, "result": "already", "level": "junior", "levels": 0}]
    assert len(rig.outbox.sent) == 1                         # the explanation is not sent again


async def test_only_the_codes_of_that_course_and_of_those_levels_come_back():
    rig = await a_rig("beginner", "junior", document=NO_QUESTIONS)
    await rig.delivers(calls=("j1",))
    await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "elsewhere", group=ROOM, contact=CONTACT, hero=HERO, course="kites", level="beginner",
        value=900, reason=REASON_WORK))
    row = next(row for row in await rig.credits() if (row.course, row.level) == (COURSE, "beginner"))
    await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "prize", group=ROOM, contact=CONTACT, hero=HERO, course=COURSE, level="beginner",
        value=7, reason=REASON_EXTRA))
    # A smaller total with a number after it: the code that comes back is the one of the highest.
    rig.tokens._rows[SCOPE].append(replace(row, event_key="smaller", number=9999, value=40, coins=40))
    assert (await rig.delivers()).text == "\n\n".join([
        says("delivery.already_one", course="Tea blending", level="<level beginner>"), code_of(row)])


async def test_one_code_alone_is_said_as_one():
    rig = await a_rig()
    await rig.delivers()
    await rig.answers(right=False)
    await rig.answers(right=False)
    (row,) = await rig.credits()
    assert (await rig.delivers()).text == "\n\n".join([
        says("delivery.already_one", course="Tea blending", level="<level beginner>"), code_of(row)])


async def test_with_a_badge_to_give_back_one_credit_is_said_with_it():
    rig = await a_rig()
    await rig.delivers()
    await rig.answers(right=False)
    await rig.answers(right=False)
    badge = await rig.tokens.issue(LeagueToken(
        SCOPE, BADGE, f"i:{HERO}:4", group=ROOM, contact=CONTACT, hero=HERO, course=COURSE, level="beginner",
        value=4))
    (row,) = await rig.credits()
    assert (await rig.delivers()).text == "\n\n".join([
        says("delivery.already_many", course="Tea blending"), work(row),
        says("badge.held", badge="<badge 4>", code=badge_code_of(badge))])


async def test_only_what_grew_is_credited():
    rig = await a_rig("beginner", "junior")
    await rig.delivers(steps=("1",))
    await rig.answers(right=True)
    await rig.delivers(steps=("1", "2"), calls=("j1",))
    assert rig.pocket.open["novos"] == {"beginner": 100, "junior": 90}
    await rig.answers(right=True)
    values = [(row.level, row.value, row.coins) for row in await rig.credits(REASON_WORK)]
    assert sorted(values) == [("beginner", 50, 50), ("beginner", 100, 50), ("junior", 90, 90)]
    # The highest total of each level is the one that comes back.
    assert "coins=100 " in (await rig.delivers(steps=("1", "2"), calls=("j1",))).text


async def test_the_question_of_a_level_is_paid_once():
    rig = await a_rig()
    await rig.delivers(steps=("1",))
    await rig.answers(right=True)
    reply = await rig.delivers(steps=("1", "2"))
    row = max(await rig.credits(REASON_WORK), key=lambda credit: credit.value)
    assert reply.text == "\n\n".join([says("delivery.work_only", name=NAME), code_of(row)])
    assert rig.results()[-1] == "no_question" and rig.pocket.blob is None and row.coins == 50
    assert len(await rig.credits(REASON_QUESTION)) == 1


async def test_two_answers_at_once_are_graded_once():
    rig = await a_rig()
    await rig.delivers()
    letter = rig.pocket.open["letra"]
    replies = await asyncio.gather(*(rig.says(letter) for _ in range(5)))
    assert sorted(reply.text.split()[0] for reply in replies) == ["<delivery.no_question_open>"] * 4 + [
        "<delivery.right"]
    assert len(rig.outbox.sent) == 1 and len(await rig.credits(REASON_QUESTION)) == 1


async def test_the_same_delivery_twice_at_once_credits_once():
    rig = await a_rig(document=NO_QUESTIONS)
    await asyncio.gather(*(rig.delivers() for _ in range(5)))
    assert [(row.value, row.coins) for row in await rig.credits()] == [(150, 150)]


async def test_a_store_that_answers_with_another_token_gives_no_code():
    class Mixed(InMemoryTokenStore):
        wrong: dict = {}

        async def issue(self, token):
            return replace(await super().issue(token), **self.wrong)
    for wrong in ({"hero": HERO + 1}, {"scope": OTHER_SCOPE}, {"course": "kites"}, {"level": "senior"},
                  {"reason": REASON_QUESTION}, {"kind": BADGE}):
        rig = Rig(tokens=Mixed(max_extras=1, now=Clock()), document=NO_QUESTIONS)
        await rig.opens()
        rig.tokens.wrong = wrong
        assert (await rig.delivers()).text == says("delivery.try_again")
        assert rig.heard.of("delivery_failed") == [{"scope": SCOPE, "error": TokenRefused.__name__}]


# ── pasting it again with the question open ──────────────────────────────────────────────────────────

async def test_the_same_delivery_keeps_its_question_its_try_and_its_deadline():
    rig = await a_rig()
    first = await rig.delivers()
    before = rig.pocket.open
    rig.clock.pass_(minutes=20)
    assert await rig.delivers() == first
    assert rig.pocket.open == before and rig.pocket.ttl == 70 * 60
    late = await a_rig()
    await late.delivers()
    late.clock.pass_(hours=2)                              # one the application still had is not given more
    await late.delivers()
    assert late.pocket.ttl == 1 and late.pocket.open == before
    second = await rig.answers(right=False)
    rig.clock.pass_(minutes=5)
    assert await rig.delivers() == second
    assert rig.pocket.open["tentativa"] == 2 and rig.pocket.open["ate"] == before["ate"]
    assert rig.pocket.ttl == 65 * 60 + 864_000              # the try is remembered for longer than it is open


async def test_the_question_moves_to_where_the_code_is_pasted():
    rig = await a_rig()
    await rig.delivers()
    pid = rig.pocket.open["pid"]
    note = says("delivery.room_pays_more", here="15", room="20")
    assert (await rig.delivers(room=PRIVATE)).text == f"{asked_first(rig, pid)}\n\n{note}"
    assert rig.pocket.open["sala"] == PRIVATE and rig.pocket.open["pid"] == pid
    assert (await rig.says("A")).text == says("delivery.no_question_open")
    assert rig.pocket.open["pid"] == pid


@pytest.mark.parametrize("share, hours", [(1.0, 50), (0.75, 1), (0.1, 5)],
                         ids=["the_same", "nothing", "none_here"])
async def test_the_room_is_named_only_when_it_pays_more(share, hours):
    rig = Rig()
    rig.ports = replace(rig.ports, config=replace(rig.ports.config, private_share=share))
    await rig.opens(hours=hours)
    assert "delivery.room_pays_more" not in (await rig.delivers(room=PRIVATE)).text
    rig = Rig()
    rig.ports = replace(rig.ports, config=replace(rig.ports.config, private_share=0.6))
    await rig.opens(hours=5)
    note = says("delivery.room_pays_more", here="1", room="2")
    assert (await rig.delivers(room=PRIVATE)).text.endswith(note)


async def test_a_question_the_document_no_longer_has_gives_place_to_another_of_the_same_try():
    rig = await a_rig()
    await rig.delivers()
    await rig.answers(right=False)
    rig.pocket.blob = json.dumps({**rig.pocket.open, "pid": "G-77", "ids": ["G-1", "G-2"]})
    await rig.delivers()
    assert (rig.pocket.open["pid"], rig.pocket.open["tentativa"]) == ("G-3", 2)
    assert rig.pocket.open["ids"] == ["G-1", "G-2", "G-3"]


async def test_the_try_is_not_that_of_another_hero_or_of_another_course():
    for other in ({"hero": HERO + 1}, {"curso": "kites"}):
        rig = await a_rig()
        rig.pocket.blob = json.dumps({**WRITTEN, "hero": HERO, "curso": COURSE, "nivel": "beginner",
                                      "pid": "G-1", "ids": ["G-1"], **other})
        await rig.delivers()
        assert rig.pocket.open["tentativa"] == 1 and len(rig.pocket.open["ids"]) == 1


async def test_a_question_of_another_level_is_not_kept_for_this_one():
    rig = await a_rig("beginner", "junior")
    await rig.delivers()
    await rig.delivers(calls=("j1",))
    assert (rig.pocket.open["nivel"], rig.pocket.open["pid"]) == ("junior", "U-1")


# ── the quota of a release ───────────────────────────────────────────────────────────────────────────

async def places(rig: Rig, *heroes: int, level: str = "beginner", quota: int = 99) -> None:
    row = await rig.tokens.by_number(SCOPE, rig.openings[level])
    for hero in heroes:
        assert await rig.tokens.take_question_place(
            SCOPE, group=row.group, course=COURSE, level=level, since=row.issued_at, hero=hero,
            contact=f"contact-{hero}", quota=quota)


async def test_with_no_place_left_the_work_is_credited_and_no_question_opens():
    rig = await a_rig(quota=2)
    await places(rig, 501, 502)
    reply = await rig.delivers()
    (row,) = await rig.credits()
    assert reply.text == "\n\n".join([says("delivery.work_round_over", name=NAME), code_of(row)])
    assert rig.results() == ["round_over"] and rig.pocket.saved == 0


async def test_the_place_is_taken_before_the_question_opens():
    rig = await a_rig(quota=2)
    await places(rig, 501)
    rig.pocket.broken = {"save"}
    assert (await rig.delivers()).text == says("delivery.try_again")       # the question never opened
    late = Rig(quota=2, tokens=rig.tokens, hero=503, contact="contact-503")
    assert (await late.delivers(openings=rig.openings)).text.startswith("<delivery.work_round_over ")
    rig.pocket.broken = set()
    assert (await rig.delivers()).text.startswith("<delivery.question ")   # and the place is still theirs


async def test_who_has_a_question_open_keeps_it_when_the_places_run_out():
    rig = await a_rig(quota=1)
    first = await rig.delivers()
    rig.clock.pass_(days=60)
    assert await rig.delivers() == first


async def test_another_level_and_another_company_are_other_releases():
    rig = await a_rig("beginner", "junior", quota=1)
    await places(rig, 501)
    assert (await rig.delivers(calls=("j1",))).text.startswith("<delivery.question ")


@pytest.mark.parametrize("quota", [0, 3], ids=["no_quota", "quota"])
async def test_the_day_after_the_deadline_ends_a_round_that_has_a_quota(quota):
    rig = Rig(quota=quota, clock=Clock(2031, 3, 20, 23, 59))
    await rig.opens(due="2031-03-20")
    assert (await rig.delivers()).text.startswith("<delivery.question ")
    late = Rig(quota=quota, clock=Clock(2031, 3, 21, 0, 1))
    await late.opens(due="2031-03-20")
    reply = await late.delivers()
    assert reply.text.startswith("<delivery.work_round_over " if quota else "<delivery.question ")


async def test_a_place_that_is_not_surely_given_is_not_given():
    class Vague(InMemoryTokenStore):
        async def take_question_place(self, scope, **place):
            return None
    rig = Rig(quota=5, tokens=Vague(max_extras=1, now=Clock()))
    await rig.opens()
    assert (await rig.delivers()).text.startswith("<delivery.work_round_over ")


async def test_an_opening_with_no_date_has_no_release_to_count():
    rig = await a_rig(quota=5)
    rig.tokens._rows[SCOPE] = [replace(row, issued_at=None) for row in rig.tokens._rows[SCOPE]]
    assert (await rig.delivers()).text == says("delivery.try_again") and await rig.credits() == []


# ── a level with no question ─────────────────────────────────────────────────────────────────────────

async def test_without_a_question_the_work_is_credited_at_once():
    rig = await a_rig(document=NO_QUESTIONS)
    reply = await rig.delivers(steps=("1", "2"))
    (row,) = await rig.credits()
    assert reply.text == "\n\n".join([says("delivery.work_no_question_today", name=NAME), code_of(row)])
    assert (row.value, row.complete) == (100, False) and rig.results() == ["no_question"]
    await rig.delivers()
    assert {row.value: row.complete for row in await rig.credits()} == {100: False, 150: True}
    assert {event for event, _fields in rig.heard} == {"delivery"}               # with no book, no word of it


async def test_the_first_delivery_gives_a_badge_to_who_brought_them():
    rig = await a_rig(document=NO_QUESTIONS)
    reply = await rig.delivers(referred=777)
    (badge,) = await rig.tokens.badges_of(SCOPE, 777)
    code = reply.text.rpartition("code=")[2].split()[0]
    assert says("badge.referral", name=NAME, code=code) in reply.text
    assert (read_badge_code(code).email_token, badge.value, badge.event_key) == (777, 4, "i:777:4")
    # Somebody else who names them brings no second one, and neither does this member's next delivery.
    friend = Rig(tokens=rig.tokens, hero=88, contact="contact-rui", document=NO_QUESTIONS)
    assert "badge" not in (await friend.delivers(openings=rig.openings, referred=777)).text


@pytest.mark.parametrize("before, given", [("work", False), ("league", True)])
async def test_only_a_first_delivery_brings_a_badge(before, given):
    rig = await a_rig(document=NO_QUESTIONS)
    await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "before", group=ROOM, contact=CONTACT, hero=HERO, level="beginner", value=5,
        course="kites" if before == "work" else LEAGUE_COURSE,
        reason=REASON_WORK if before == "work" else REASON_EXTRA))
    assert ("<badge.referral" in (await rig.delivers(referred=777)).text) is given


async def test_nobody_brings_themselves():
    rig = await a_rig(document=NO_QUESTIONS)
    assert "badge" not in (await rig.delivers(referred=HERO)).text
    assert await rig.tokens.badges_of(SCOPE, HERO) == []


# ── the other things a person writes ─────────────────────────────────────────────────────────────────

async def test_each_other_code_has_its_answer():
    rig = await a_rig()
    code, opening = rig.code(), opening_code_of(await rig.tokens.by_number(SCOPE, rig.openings["beginner"]))
    credit = make_credit_code(hero=HERO, discipline_id=COURSE, level="junior", kind=CreditKind.WORK, value=3,
                              number=9)
    broken = code[:-1] + ("7" if code[-1] != "7" else "8")
    cases = [(f"{code} {rig.code(steps=('1',))}", "one_code_per_message", "two_codes"),
             (broken, "broken_code", "broken"), (f"look: {opening}", "opening_pasted", "opening_pasted"),
             (f"{credit} {opening}", "opening_pasted", "opening_pasted"),
             (credit, "credit_pasted", "credit_pasted"),
             (rig.code(course="kites"), "course_not_here", "unknown_course"),
             (rig.code(declared=("1", "2", "9")), "course_not_here", "unknown_course")]
    for text, key, result in cases:
        assert (await rig.says(text)).text == says(f"delivery.{key}")
        assert rig.heard[-1] == ("delivery", {"scope": SCOPE, "result": result, "level": "", "levels": 0})
    assert rig.pocket.saved == 0 and await rig.credits() == []


async def test_a_message_that_is_not_the_leagues_has_no_answer():
    rig = await a_rig()
    for text in ("good morning", "", None, 7, "A or B?"):
        assert await rig.says(text) == D.Reply(None)
    assert (await rig.says("b")).text == says("delivery.no_question_open")
    assert rig.heard == [("answer", {"scope": SCOPE, "result": "no_question", "attempt": 0})]
    assert rig.pocket.saved == 0


async def test_with_a_question_open_a_letter_is_expected_and_the_question_stays():
    rig = await a_rig()
    await rig.delivers()
    before = rig.pocket.blob
    rig.clock.pass_(minutes=30)
    assert (await rig.says("what is this?")).text == says("delivery.letter_only")
    assert rig.pocket.blob == before and rig.pocket.ttl == 60 * 60
    rig.clock.pass_(days=2)
    await rig.says("what is this?")
    assert rig.pocket.ttl == 1
    assert rig.heard.of("answer") == [{"scope": SCOPE, "result": "not_a_letter", "attempt": 0}] * 2


@pytest.mark.parametrize("attempt, until, ttl", [
    (1, None, 5_400), (2, None, 5_400), (1, 1e10, 864_000), (2, 1e10, 869_400)],
    ids=["unknown", "unknown_second", "far_away", "far_away_second"])
async def test_a_question_put_back_never_stays_longer_than_the_configuration_says(attempt, until, ttl):
    rig = await a_rig()
    rig.pocket.blob = json.dumps({**WRITTEN, "sala": ROOM, "ate": until, "tentativa": attempt})
    await rig.says("hello")
    assert rig.pocket.ttl == ttl


async def test_in_private_only_a_letter_with_a_question_open_there_is_answered():
    rig = await a_rig()
    for text in ("good morning", "b"):
        assert await rig.says(text, room=PRIVATE) == D.Reply(None)
    await rig.delivers()
    before = rig.pocket.blob
    for text in ("good morning", "b"):
        assert await rig.says(text, room=PRIVATE) == D.Reply(None)
    assert rig.pocket.blob == before
    await rig.delivers(room=PRIVATE)
    assert await rig.says("good morning", room=PRIVATE) == D.Reply(None)
    assert (await rig.answers(right=True, room=PRIVATE)).text.startswith("<delivery.right ")


async def test_a_certificate_is_answered_and_leaves_the_question_alone():
    rig = await a_rig()
    await rig.delivers()
    before = rig.pocket.blob
    assert (await rig.says(certificate().text)).text == says("certificate.not_found")
    assert rig.pocket.blob == before
    assert rig.heard[-1] == ("certificate", {"scope": SCOPE, "result": "not_found"})
    await rig.answers(right=True)
    assert (await rig.says(certificate().text)).text == says(
        "certificate.course_ok", hero=hero_code(HERO), course="Tea blending", day="<day 2031-03-09>")
    await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "kites", group=ROOM, contact=CONTACT, hero=HERO, course="kites", level="beginner",
        value=9, reason=REASON_WORK, complete=True))
    assert "course=kites " in (await rig.says(certificate(course="kites").text)).text    # it has no document
    rig.banks_down()
    assert "course=tea_blending " in (await rig.says(certificate().text)).text
    assert rig.heard.of("delivery_failed") == []
    assert await rig.says(certificate(version=2, field=0).text) == D.Reply(None)


# ── the course path ──────────────────────────────────────────────────────────────────────────────────
PATH = {"private": {"wa": "+1 555 0100"},
        "entry": {"enabled": True, "discipline": "first_knots", "level": "beginner", "hours": 12,
                  "deadline_days": 11},
        "path": {"enabled": True, "done_at": "beginner", "courses": [COURSE, "kites"],
                 "levels": {level: {"hours": HOURS[level], "minutes": 0, "hint_pct": 0} for level in LEVELS}}}


def on_a_path(**more) -> PathChat:
    async def course_name(course: str) -> str:
        return course
    return PathChat(**{"scope": SCOPE, "path": course_path(PATH), "config": PATH, "channel": "telegram",
                       "course_name": course_name, "texts": marker_texts(SPECS), "language": "en",
                       "words": PathWords(levels={"junior": "junior"}, heads=("ask",),
                                          joins=("course", "level")),
                       "asks_code": lambda phrase: True, **more})


async def test_the_reply_that_closes_a_delivery_says_what_opened():
    opened = says("path.level_open_no_link", level="<level junior>", course=COURSE)
    rig = await a_rig(path=on_a_path(), document=NO_QUESTIONS)
    assert (await rig.delivers()).text.endswith(f"\n\n{opened}")
    assert (await rig.delivers()).text.endswith(f"\n\n{opened}")               # and pasted again, too
    rig = await a_rig(path=on_a_path(), document=NO_QUESTIONS)
    assert "path." not in (await rig.delivers(steps=("1", "2"))).text
    rig = await a_rig(path=on_a_path(), quota=1)
    await places(rig, 501)
    assert (await rig.delivers()).text.endswith(f"\n\n{opened}")
    rig = await a_rig(path=on_a_path(), document=NO_QUESTIONS)
    assert "<path.code code=OS-" in (await rig.delivers(room=PRIVATE)).text


async def test_on_a_path_nobody_runs_out_of_their_own_opening():
    for path, words in ((on_a_path(), "<delivery.question "), (None, "<delivery.work_round_over ")):
        rig = Rig(quota=1, path=path, clock=Clock(2031, 4, 30))
        await rig.opens(hero=HERO, contact=CONTACT)
        assert (await rig.delivers()).text.startswith(words)
    rig = Rig(quota=1, path=on_a_path(), clock=Clock(2031, 4, 30))      # the opening of the class ends
    await rig.opens()
    assert (await rig.delivers()).text.startswith("<delivery.work_round_over ")


async def test_a_genuine_certificate_opens_the_next_course():
    rig = await a_rig(path=on_a_path(), document=NO_QUESTIONS)
    await rig.delivers()
    assert (await rig.says(certificate().text)).text.endswith(
        "\n\n" + says("path.course_open_no_link", course="kites"))
    assert (await rig.says(certificate().text, room=PRIVATE)).text.rpartition("\n\n")[2].startswith(
        "<path.code code=OS-")


# ── the course that waits to be bought ───────────────────────────────────────────────────────────────

def prices(**more) -> Economy:
    return Economy(**{"loan": 100, "return_pct": 10, "repay_pct": 40, "due_days": 30, "price_pct": 50,
                      "min_title": 2, "since": date(2031, 3, 1), "free": (), "order": (COURSE,),
                      "catalog": (CatalogCourse(COURSE, 3),), **more})


#: Half of what the work of the course pays by the engine's own table: 3 steps and the 9 calls.
BUY_FIRST = says("economy.buy_first", course=COURSE, price="840", free="0")


async def test_a_course_that_was_not_bought_credits_nothing_and_the_price_is_told_in_private():
    rig = await a_rig(economy=Purse(), prices=prices())
    assert await rig.delivers() == D.Reply(None, Delivery.DELIVERED)
    assert rig.outbox.sent == [(SCOPE, CONTACT, BUY_FIRST)]
    assert rig.heard[0] == ("delivery", {"scope": SCOPE, "result": "not_bought", "level": "beginner",
                                         "levels": 0})
    assert await rig.credits() == [] and rig.pocket.saved == 0
    assert await rig.delivers(room=PRIVATE) == D.Reply(BUY_FIRST) and len(rig.outbox.sent) == 1


@pytest.mark.parametrize("answer, became", [
    (Delivery.REFUSED, Delivery.REFUSED), (Delivery.UNSURE, Delivery.UNSURE), (False, Delivery.UNSURE),
    (TimeoutError(CONTACT), Delivery.UNSURE)], ids=["refused", "unsure", "a_bool", "raises"])
async def test_a_price_that_may_not_have_arrived_is_told_to_the_application_alone(answer, became):
    rig = await a_rig(economy=Purse(), prices=prices(), answers=(answer,))
    assert await rig.delivers() == D.Reply(None, became)
    assert len(rig.outbox.sent) == 1
    assert rig.heard.of("delivery_private") == [{"scope": SCOPE, "delivery": became.value}]


async def test_a_course_that_is_theirs_is_not_asked_for():
    bought = Purse()
    await bought.moves(hero_account(HERO), 9, key=purchase_key(HERO, COURSE))
    for more in ({"economy": bought, "prices": prices()},
                 {"economy": Purse(), "prices": prices(free=(COURSE,))},
                 {"economy": Purse(), "prices": prices(order=())},
                 {"economy": Purse(), "prices": prices(since=None)},
                 {"economy": Purse(), "prices": None}, {"economy": None, "prices": prices()}):
        rig = await a_rig(**more)
        assert (await rig.delivers()).text.startswith("<delivery.question ") and rig.outbox.sent == []
    elsewhere = Purse()                                  # bought in another company
    await elsewhere.moves(hero_account(HERO), 9, key=purchase_key(HERO, COURSE), scope=OTHER_SCOPE)
    rig = await a_rig(economy=elsewhere, prices=prices())
    assert (await rig.delivers()).text is None


@pytest.mark.parametrize("issued_at, course, theirs", [
    ("2031-02-28T23:59:00+00:00", COURSE, True), ("2031-03-01T00:00:00+00:00", COURSE, False),
    ("2031-02-28T23:59:00+00:00", "kites", False), (None, COURSE, False), ("long ago", COURSE, False),
], ids=["before", "the_day_itself", "another_course", "no_date", "no_day"])
async def test_who_had_a_credit_before_the_company_began_to_sell_keeps_the_course(issued_at, course, theirs):
    rig = await a_rig(economy=Purse(), prices=prices())
    row = await rig.tokens.issue(LeagueToken(
        SCOPE, CREDIT, "before", group=ROOM, contact=CONTACT, hero=HERO, course=course, level="junior",
        value=5, reason=REASON_WORK))
    rig.tokens._rows[SCOPE] = [replace(one, issued_at=issued_at) if one == row else one
                               for one in rig.tokens._rows[SCOPE]]
    assert ((await rig.delivers()).text is not None) is theirs


async def test_a_free_course_is_not_held_by_a_book_that_cannot_be_read():
    purse = Purse()
    purse.broken = ConnectionError("no route")
    rig = await a_rig(economy=purse, prices=prices(free=(COURSE,)))
    assert (await rig.delivers()).text.startswith("<delivery.question ")


async def test_a_question_that_was_open_does_not_deliver_a_course_that_waits_to_be_bought():
    rig = await a_rig()
    await rig.delivers()
    rig.ports = replace(rig.ports, economy=Purse(), prices=prices())
    assert await rig.delivers() == D.Reply(None, Delivery.DELIVERED) and rig.results()[-1] == "not_bought"


async def test_a_round_whose_day_is_over_is_said_before_any_price():
    rig = Rig(economy=Purse(), prices=prices(), quota=1, clock=Clock(2031, 3, 21, 0, 1))
    await rig.opens(due="2031-03-20")
    assert (await rig.delivers()).text.startswith("<delivery.work_round_over ")


async def test_who_did_not_buy_takes_no_place():
    purse = Purse()
    rig = await a_rig(economy=purse, prices=prices(), quota=2)
    for hero in (501, 502, 503):
        other = Rig(economy=purse, prices=prices(), quota=2, tokens=rig.tokens, hero=hero,
                    contact=f"contact-{hero}")
        assert await other.delivers(openings=rig.openings) == D.Reply(None, Delivery.DELIVERED)
        assert other.results() == ["not_bought"] and other.outbox.sent != []
    await purse.moves(hero_account(HERO), 9, key=purchase_key(HERO, COURSE))
    assert (await rig.delivers()).text.startswith("<delivery.question ")


async def test_with_no_place_left_a_course_still_waits_to_be_bought():
    purse = Purse()
    rig = await a_rig(economy=purse, prices=prices(), quota=1)
    await places(rig, 501)
    assert await rig.delivers() == D.Reply(None, Delivery.DELIVERED) and await rig.credits() == []
    await purse.moves(hero_account(HERO), 9, key=purchase_key(HERO, COURSE))
    assert (await rig.delivers()).text.startswith("<delivery.work_round_over ")
    assert len(await rig.credits()) == 1


async def test_a_book_that_cannot_be_read_credits_nothing():
    purse = Purse()
    purse.broken = ConnectionError("no route")
    for document in (NO_QUESTIONS, None):
        rig = await a_rig(economy=purse, prices=prices(), **({"document": document} if document else {}))
        assert await rig.delivers() == D.Reply(says("delivery.try_again"))
        assert await rig.credits() == [] and rig.pocket.saved == 0 and rig.outbox.sent == []


# ── the token book ───────────────────────────────────────────────────────────────────────────────────

async def test_a_credit_is_booked_once_under_the_lock_of_who_earned_it():
    purse = Purse()
    rig = await a_rig(economy=purse, document=NO_QUESTIONS)
    await rig.delivers(steps=("1",))
    await rig.delivers(steps=("1", "2"))
    await rig.delivers(steps=("1", "2"))
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 100
    assert purse.locked == [(SCOPE, HERO)] * 2
    assert rig.heard.of("booking_failed") == rig.heard.of("credits_not_booked") == []


LOAN = Loan(SCOPE, HERO, 88, LoanTerms(principal=100, owed=110, due_on=date(2031, 4, 30), return_pct=10,
                                       repay_pct=40))


async def test_without_records_there_is_no_loan_and_the_credit_is_booked():
    purse = Purse()
    rig = await a_rig(economy=purse, document=NO_QUESTIONS, members=None, unknown_owner=True)
    await rig.delivers()
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 150 and rig.results() == ["no_question"]
    assert rig.heard.of("booking_failed") == []


async def test_a_credit_repays_the_loan_of_who_earned_it():
    purse = Purse()
    await purse.lends(HERO, sponsor=88, principal=100, owed=110)
    rig = await a_rig(economy=purse, document=NO_QUESTIONS, members=People(member(loan=LOAN)))
    await rig.delivers(steps=("1", "2"))
    book = purse.ledger(SCOPE)
    assert [await book.balance(account) for account in (debt_account(HERO), hero_account(88))] == [70, 40]


@pytest.mark.parametrize("loan", [
    None, replace(LOAN, terms=None), replace(LOAN, terms=replace(LOAN.terms, due_on=None)),
    replace(LOAN, sponsor=77), replace(LOAN, terms=replace(LOAN.terms, owed=60))],
    ids=["lost", "no_terms", "no_day", "another_sponsor", "another_amount"])
async def test_a_debt_without_its_terms_books_nothing_until_they_are_there(loan):
    """The credit would go in whole, once, and the part of it that repays would never come."""
    purse = Purse()
    await purse.lends(HERO, sponsor=88, principal=70, owed=77)
    known = replace(LOAN, terms=replace(LOAN.terms, principal=70, owed=77))
    rig = await a_rig(economy=purse, document=NO_QUESTIONS, members=People(member(loan=loan)))
    book = purse.ledger(SCOPE)
    before = await book.balance(hero_account(HERO))
    assert "CREDITO-" in (await rig.delivers(steps=("1", "2"))).text
    assert await book.balance(hero_account(HERO)) == before and await book.balance(debt_account(HERO)) == 77
    assert rig.heard.of("booking_failed") == [{"scope": SCOPE, "error": "BookUnreadable"}]
    rig.ports = replace(rig.ports, members=People(member(loan=known)))
    await rig.delivers(steps=("1", "2", "3"))                            # the next credit takes both
    assert await book.balance(debt_account(HERO)) == 77 - 40 - 20
    assert await book.balance(hero_account(HERO)) == before + 150 - 60


async def test_without_records_a_debt_is_one_nobody_has_the_terms_of():
    purse = Purse()
    await purse.owes(HERO, 77)
    rig = await a_rig(economy=purse, document=NO_QUESTIONS, members=None, unknown_owner=True)
    assert "CREDITO-" in (await rig.delivers()).text
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 0
    assert rig.heard.of("booking_failed") == [{"scope": SCOPE, "error": "BookUnreadable"}]


async def test_with_the_loan_unknown_nothing_is_booked_and_the_codes_go_out():
    purse = Purse()
    rig = await a_rig(economy=purse, document=NO_QUESTIONS,
                      members=People(member(loan=LOAN), broken=("by_hero",)))
    assert "CREDITO-" in (await rig.delivers()).text
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 0
    assert rig.heard.of("booking_failed") == [{"scope": SCOPE, "error": "RuntimeError"}]
    rig.ports.members.broken.clear()
    await rig.delivers(steps=("1", "2", "3"))                            # nothing new, so nothing is booked
    await rig.opens("junior")
    await rig.delivers(calls=("j1",))                                    # the next credit takes both
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 240


async def test_a_book_that_refuses_a_credit_is_told_and_the_codes_go_out():
    purse = Purse()
    rig = await a_rig("beginner", "junior", economy=purse, document=NO_QUESTIONS)
    post = purse.ledger(SCOPE).post

    async def refuses_one(key, *args, **more):
        if ":beginner:" in key:
            raise LedgerError(f"no room for {CONTACT}")
        return await post(key, *args, **more)
    purse.ledger(SCOPE).post = refuses_one
    assert "CREDITO-" in (await rig.delivers(calls=("j1", "j2"))).text
    assert rig.heard.of("credits_not_booked") == [{"scope": SCOPE, "n": 1}]
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 180


# ── what fails ───────────────────────────────────────────────────────────────────────────────────────

async def test_what_cannot_be_read_credits_nothing_and_is_told_by_its_class():
    class Down:
        def __init__(self, call: str, real) -> None:
            self.call, self.real = call, real

        def __getattr__(self, name):
            if name != self.call:
                return getattr(self.real, name)

            async def fails(*args, **more):
                raise ConnectionError(f"no route for {CONTACT}")
            return fails
    for call in ("by_number", "of_hero", "credited_work", "issue"):
        rig = await a_rig(document=NO_QUESTIONS)
        rig = Rig(document=NO_QUESTIONS, tokens=Down(call, rig.tokens))
        number = (await rig.tokens.real.class_opening(SCOPE, ROOM, COURSE, "beginner")).number
        reply = await rig.delivers(openings={"beginner": number})
        assert reply == D.Reply(says("delivery.try_again")), call
        assert rig.heard == [("delivery_failed", {"scope": SCOPE, "error": "ConnectionError"})]
    rig = await a_rig()
    rig.banks_down()
    assert (await rig.delivers()).text == says("delivery.try_again")
    assert rig.heard.of("delivery_failed") == [{"scope": SCOPE, "error": "BankUnavailable"}]


async def test_a_state_that_is_down_costs_a_private_chat_nothing():
    rig = await a_rig()
    rig.pocket.broken = {"take"}
    assert (await rig.says("b")).text == says("delivery.try_again")
    assert (await rig.says("hello")).text == says("delivery.try_again")
    assert await rig.says("b", room=PRIVATE) == D.Reply(None)
    assert rig.heard == [("delivery_failed", {"scope": SCOPE, "error": "ConnectionError"})] * 3


@pytest.mark.parametrize("name", ["https://chat.whatsapp.com/abc", "tg://join?invite=x"],
                         ids=["link", "scheme"])
async def test_a_name_that_no_room_may_read_keeps_the_reply_out_of_it(name):
    rig = await a_rig(document=NO_QUESTIONS)
    rig.student = replace(rig.student, name=name)
    assert (await rig.delivers()).text == says("delivery.try_again")
    assert rig.heard.of("room_text_refused") == [{"scope": SCOPE}]
    assert "CREDITO-" in (await rig.delivers()).text               # the codes are theirs all the same


# ── how it is called ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("wrong", [{"room": ""}, {"room": " "}, {"room": None}, {"id": ""}, {"id": None}],
                         ids=lambda wrong: "-".join(f"{key}_{value!r}" for key, value in wrong.items()))
async def test_a_call_that_does_not_say_who_or_where_is_refused(wrong):
    rig = await a_rig()
    rig.student = replace(rig.student, **{key: value for key, value in wrong.items() if key == "id"})
    with pytest.raises(ValueError, match="destination_required"):
        await rig.says("b", room=wrong.get("room", ROOM))


async def test_a_clock_without_a_zone_is_refused():
    rig = await a_rig(now=lambda: Clock().at.replace(tzinfo=None))
    with pytest.raises(ValueError, match="zone_required"):
        await rig.delivers()


def test_the_ports_are_of_one_company_and_have_every_text():
    for wrong in ({"scope": ""}, {"scope": None}, {"path": on_a_path(scope=OTHER_SCOPE)}):
        with pytest.raises(ValueError):
            Rig(**wrong)
    for missing in SPECS:
        if missing in D.TEXTS or missing.key.startswith(("certificate.", "badge.")):
            with pytest.raises(PackRefused):
                Rig(texts=marker_texts([spec for spec in SPECS if spec != missing]))


async def test_what_a_caller_may_leave_out():
    assert D.Student("contact-1", "Ana").emails == () and D.Reply() == D.Reply(None, None)
    rig = await a_rig(events=None)
    assert (await rig.delivers()).text.startswith("<delivery.question ") and rig.heard == []


async def test_the_reply_is_in_the_language_of_the_call():
    rig = await a_rig(texts=marker_texts(SPECS, languages=("en", "pt")), language="pt-BR")
    assert (await rig.says("b")).text == says("delivery.no_question_open", _in="pt")


def test_what_a_message_is_answered_with_does_not_change_under_it():
    rig = Rig()
    question = D.read_open_question(json.dumps(WRITTEN))
    for one in (rig.student, D.Reply("x"), rig.ports, rig.ports.config, rig.ports.items, DEFAULTS, question):
        with pytest.raises(FrozenInstanceError):
            setattr(one, next(iter(vars(one))), None)


def test_what_the_application_hears_is_one_of_these_words():
    assert set(D.DELIVERY_RESULTS) == {
        "two_codes", "broken", "opening_pasted", "credit_pasted", "unknown_course", "unverified",
        "other_person", "no_registration", "nothing", "already", "not_bought", "round_over", "no_question",
        "question"}


def test_nobody_is_in_a_repr():
    rig = Rig(emails=("iris@example.org",))
    for shown in (repr(rig.student), repr(rig.ports), repr(D.Reply("<codes>"))):
        assert not any(secret in shown for secret in (CONTACT, NAME, "iris@", "<codes>", "Outbox"))
    assert [one.name for one in fields(rig.ports) if one.repr] == [
        "scope", "language", "config", "badges", "items", "unknown_owner", "openings_of_others"]


SOURCES = [Path(D.__file__).with_name(f"{name}.py") for name in ("awards", "path_chat", "delivery", "answer")]


@pytest.mark.parametrize("path", SOURCES, ids=[path.stem for path in SOURCES])
def test_a_message_goes_out_only_to_who_spoke(path):
    """No room and no address is written to from here, and each private send is to who wrote."""
    calls = [node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Attribute) and node.attr.startswith("to_")]
    assert {node.attr for node in calls} <= {"to_contact"}
    assert len(calls) == {"path_chat": 1, "delivery": 1}.get(path.stem, 0)
