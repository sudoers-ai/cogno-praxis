"""``league.awards``: when a pasted certificate is genuine, who is told of a debt, and a badge given once.
Every hero, contact, course and number is invented."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league import awards as A
from cogno_praxis.league.book import debt_account
from cogno_praxis.league.keys import (
    LEVELS,
    TITLE_DECISION_BASE,
    BadgeKind,
    hero_code,
    read_badge_code,
)
from cogno_praxis.league.scan import find_tokens
from cogno_praxis.league.tokens import BADGE, CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken
from tests.unit._league_documents import Heard
from tests.unit._league_doubles import (
    CONTACT,
    COURSE,
    HERO,
    OTHER_SCOPE,
    SCOPE,
    Clock,
    Purse,
    certificate,
)
from tests.unit._league_marker import marker_texts, says

BADGES = A.BadgeNumbers(second_try=3, referral=4, top_title=11)
TEXTS = marker_texts([*A.TEXTS], languages=("en", "pt"))


def a_store(clock=None) -> InMemoryTokenStore:
    return InMemoryTokenStore(max_extras=1, now=clock or Clock())


async def work(store, *, scope=SCOPE, hero=HERO, course=COURSE, level="beginner", complete=True, value=45):
    return await store.issue(LeagueToken(
        scope, CREDIT, f"t:{hero}:{course}:{level}:{value}", group="room-a", contact=CONTACT, hero=hero,
        course=course, level=level, value=value, reason=REASON_WORK, complete=complete))


async def badge(store, number, *, hero=HERO, scope=SCOPE, key=None):
    return await store.issue(LeagueToken(
        scope, BADGE, key or f"i:{hero}:{number}", group="room-a", contact=CONTACT, hero=hero, course=COURSE,
        level="beginner", value=number))


async def check(store, token=None, **more):
    async def course_name(course):
        return f"The {course}"
    return await A.check_certificate(token or certificate(), **{
        "scope": SCOPE, "tokens": store, "texts": TEXTS, "language": "en", "badges": BADGES,
        "course_name": course_name, "now": Clock(), **more})


GENUINE = says("certificate.course_ok", hero=hero_code(HERO), course="The tea_blending",
               day="<day 2031-03-09>")


# ── the certificate ──────────────────────────────────────────────────────────────────────────────────

async def test_the_first_level_delivered_whole_makes_it_genuine():
    store, heard = a_store(), Heard()
    await work(store)
    (found,) = find_tokens(f"is this one good? {certificate().text}")
    assert await check(store, found, events=heard) == GENUINE
    assert heard == [("certificate", {"scope": SCOPE, "result": "genuine"})]


@pytest.mark.parametrize("what", [
    {"hero": HERO ^ 1}, {"course": "kites"}, {"level": "junior"}, {"complete": False}, {"scope": OTHER_SCOPE},
], ids=lambda what: next(iter(what)))
async def test_any_other_record_does_not(what):
    store, heard = a_store(), Heard()
    await work(store, **what)
    assert await check(store, events=heard) == says("certificate.not_found")
    assert heard == [("certificate", {"scope": SCOPE, "result": "not_found"})]


async def test_the_language_is_the_one_that_was_asked():
    assert await check(a_store(), language="pt") == says("certificate.not_found", _in="pt")


async def test_the_day_is_the_one_the_work_was_confirmed_on_in_the_zone_of_the_company():
    # 20:00 of the 8th in UTC is already the 9th five hours and a half to the east.
    store = a_store(lambda: datetime(2031, 3, 8, 20, 0, tzinfo=timezone.utc))
    await work(store)
    assert "<day 2031-03-09>" in await check(store)
    west = Clock()
    west.at = datetime(2031, 5, 1, tzinfo=timezone(timedelta(hours=-3)))
    assert "<day 2031-03-08>" in await check(store, now=west)
    with pytest.raises(ValueError, match="zone_required"):
        await check(store, now=lambda: datetime(2031, 5, 1))


async def test_a_day_nobody_wrote_down_is_an_error_and_not_a_verdict():
    store = a_store()
    row = await work(store)
    store._rows[SCOPE] = [replace(row, issued_at=None)]
    with pytest.raises(ValueError):
        await check(store)
    store._rows[SCOPE] = [replace(row, issued_at="2031-04-02T23:59:00")]      # with no zone it is as written
    assert "<day 2031-04-02>" in await check(store)


async def test_the_top_title_is_the_badge_of_that_number():
    store = a_store()
    title = certificate(field=A.TITLE_FIELD)
    await work(store)
    await badge(store, 3)
    heard = Heard()
    assert await check(store, title, events=heard) == says("certificate.title_not_found")
    assert heard == [("certificate", {"scope": SCOPE, "result": "not_found"})]
    await badge(store, 11, hero=HERO + 1)
    assert await check(store, title) == says("certificate.title_not_found")
    await badge(store, 11)
    assert await check(store, title) == says(
        "certificate.title_ok", hero=hero_code(HERO), day="<day 2031-03-09>")
    assert A.TITLE_FIELD == (1 << 20) - 1


async def test_a_letter_that_was_changed_is_told_apart_from_a_certificate_nobody_confirmed():
    good, heard = certificate(), Heard()
    broken = replace(good, text=good.text[:-1] + ("7" if good.text[-1] != "7" else "8"), crc_ok=False)
    assert await check(a_store(), broken, events=heard) == says("certificate.broken")
    assert heard == [("certificate", {"scope": SCOPE, "result": "broken"})]


@pytest.mark.parametrize("version, field", [(2, 0), (3, None), (4, None)], ids=["title", "machine", "file"])
async def test_a_certificate_that_is_not_of_a_course_has_no_answer_here(version, field):
    store = a_store()
    await work(store)
    assert await check(store, certificate(version=version, field=field)) is None


async def test_a_store_that_is_down_is_not_a_verdict():
    class Down:
        async def of_hero(self, scope, hero):
            raise ConnectionError("no route")
    with pytest.raises(ConnectionError):
        await check(Down())


# ── the line of whose it is, the debt and what it opens ──────────────────────────────────────────────

async def greeted(hero):
    return f"<title of {hero}>"


async def nobody(hero):
    return None


async def test_the_holder_is_greeted_and_anybody_else_is_not():
    store = a_store()
    await work(store)
    assert await check(store, title_line=greeted) == f"{GENUINE}\n<title of {HERO}>"
    assert await check(store, title_line=nobody) == GENUINE
    assert await check(a_store(), title_line=greeted) == says("certificate.not_found")


async def test_a_line_that_fails_leaves_the_verdict():
    async def broken(hero):
        raise RuntimeError(f"the title of {CONTACT}")
    store, heard = a_store(), Heard()
    await work(store)
    assert await check(store, title_line=broken, events=heard) == GENUINE
    assert heard.of("title_line_failed") == [{"scope": SCOPE, "error": "RuntimeError"}]


async def test_a_debt_is_told_to_who_owes_and_to_nobody_else():
    store, purse = a_store(), Purse()
    await work(store)
    await purse.owes(HERO, 70)
    assert await check(store, title_line=greeted, economy=purse) == says("certificate.waits")
    assert await check(store, title_line=nobody, economy=purse) == GENUINE
    assert await check(store, economy=purse) == GENUINE                       # a room has no such line
    await purse.moves(debt_account(HERO), -70)
    assert await check(store, title_line=greeted, economy=purse) == f"{GENUINE}\n<title of {HERO}>"


async def test_the_book_of_another_company_is_not_asked():
    store, purse = a_store(), Purse()
    await work(store)
    await purse.owes(HERO, 1, scope=OTHER_SCOPE)               # one token is a debt
    assert await A.certificate_waits(purse, SCOPE, HERO) is False
    assert await A.certificate_waits(purse, OTHER_SCOPE, HERO) is True


async def test_a_book_that_cannot_be_read_is_not_somebody_who_owes_nothing():
    purse, heard, store = Purse(), Heard(), a_store()
    await work(store)
    purse.broken = ConnectionError("postgres://somewhere")
    assert await A.certificate_waits(purse, SCOPE, HERO, events=heard) is None
    assert heard == [("debt_unreadable", {"scope": SCOPE, "error": "ConnectionError"})]
    # The verdict is true whatever is owed, so it stands.
    assert await check(store, title_line=greeted, economy=purse, events=heard) == (
        f"{GENUINE}\n<title of {HERO}>")
    assert len(heard.of("debt_unreadable")) == 2
    assert await A.certificate_waits(None, SCOPE, HERO) is False


@pytest.mark.parametrize("balance", [None, "70", True, 70.0, -1, -300], ids=repr)
async def test_a_balance_that_is_no_number_of_coins_is_not_known(balance):
    class Odd:
        def ledger(self, scope):
            return self

        async def balance(self, account):
            return balance
    assert await A.certificate_waits(Odd(), SCOPE, HERO) is None


async def test_what_a_certificate_opened_closes_the_reply():
    store, asked = a_store(), []
    await work(store)

    async def opens(course, hero):
        asked.append((course, hero))
        return "<opened>"

    async def opens_nothing(course, hero):
        return ""
    assert await check(store, open_course=opens) == f"{GENUINE}\n\n<opened>"
    assert await check(store, open_course=opens_nothing) == GENUINE
    assert await check(store, certificate(HERO ^ 1), open_course=opens) == says("certificate.not_found")
    assert asked == [(COURSE, HERO)]


# ── the badges ───────────────────────────────────────────────────────────────────────────────────────

async def give(store, number=3, **more):
    return await A.award_badge(number, **{
        "tokens": store, "scope": SCOPE, "group": "room-a", "contact": CONTACT, "hero": HERO,
        "course": COURSE, "level": "beginner", **more})


async def test_a_badge_is_given_once_and_its_event_keeps_its_bytes():
    store, heard = a_store(), Heard()
    code = await give(store, events=heard)
    read = read_badge_code(code)
    assert (read.email_token, read.kind, read.value) == (HERO, BadgeKind.RULE, 3)
    (row,) = await store.badges_of(SCOPE, HERO)
    assert (row.event_key, row.group, row.contact) == (f"i:{HERO}:3", "room-a", CONTACT)
    assert await give(store, course="kites", group="room-b", events=heard) is None
    assert heard == [("badge_given", {"scope": SCOPE, "badge": 3})]
    assert await give(store, 4) and await give(store, hero=HERO + 1) and await give(store, scope=OTHER_SCOPE)


async def test_a_badge_that_cannot_be_recorded_is_told_and_costs_nothing():
    class Down:
        async def badges_of(self, scope, hero):
            raise ConnectionError(f"for {CONTACT}")
    heard = Heard()
    assert await give(Down(), events=heard) is None
    assert heard == [("badge_failed", {"scope": SCOPE, "error": "ConnectionError"})]


@pytest.mark.parametrize("wrong", [
    {"hero": HERO + 1}, {"value": 4}, {"scope": OTHER_SCOPE}, {"kind": CREDIT},
], ids=lambda wrong: next(iter(wrong)))
async def test_the_code_of_a_row_that_is_not_the_one_asked_for_is_never_made(wrong):
    class Odd(InMemoryTokenStore):
        async def issue(self, token):
            return replace(await super().issue(token), **wrong)
    heard = Heard()
    assert await give(Odd(max_extras=1, now=Clock()), events=heard) is None
    assert heard.of("badge_failed") == [{"scope": SCOPE, "error": "TokenRefused"}]


async def held(store, **more):
    return await A.badges_held(HERO, **{"tokens": store, "scope": SCOPE, "texts": TEXTS, "language": "en",
                                        "badges": BADGES, **more})


async def test_the_badges_held_come_back_with_their_first_codes():
    store = a_store()
    codes = [await give(store, 3), await give(store, 4)]
    await badge(store, 11)
    await badge(store, 9)
    await badge(store, TITLE_DECISION_BASE + 1, key="somebody decided")
    await badge(store, 3, hero=HERO + 1)
    assert await held(store) == [says("badge.held", badge="<badge 3>", code=codes[0]),
                                 says("badge.held", badge="<badge 4>", code=codes[1])]
    assert await held(a_store()) == []


async def test_badges_that_cannot_be_read_are_told():
    class Down:
        async def badges_of(self, scope, hero):
            raise ConnectionError(f"for {CONTACT}")
    heard = Heard()
    assert await held(Down(), events=heard) == []
    assert heard == [("badge_failed", {"scope": SCOPE, "error": "ConnectionError"})]


@pytest.mark.parametrize("numbers", [
    (0, 4, 11), (3, 3, 11), (3, 4, 4), (True, 4, 11), (3, 4, TITLE_DECISION_BASE), (3, 4, "11"), (3, -4, 11),
    (3, 4.0, 11),
], ids=repr)
def test_the_numbers_of_the_badges_are_three_different_ones(numbers):
    assert A.BadgeNumbers(1, 2, TITLE_DECISION_BASE - 1).second_try == 1
    with pytest.raises(ValueError):
        A.BadgeNumbers(*numbers)


def test_the_words_of_a_verdict_are_a_closed_list():
    assert A.CERTIFICATE_RESULTS == ("genuine", "not_found", "broken") and LEVELS[0] == "beginner"
