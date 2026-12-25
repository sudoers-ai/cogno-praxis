"""``league.titles``: the numbers of a company, what a member has done, the window of a request, the code of a
title and the debt that keeps it. Every hero, course and number here is invented."""

from __future__ import annotations

import datetime as dt
from dataclasses import FrozenInstanceError, fields, replace
from types import SimpleNamespace

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import (
    HERO_DECISION_VALUE,
    TITLE_DECISION_BASE,
    make_title_code,
    read_badge_code,
    title_of_code,
)
from cogno_praxis.league.promotion import Progress, TitleRule, requirements_missing
from cogno_praxis.league.records import REQUEST_STATES, TitleRequest
from cogno_praxis.league.titles import (
    PromotionDefaults,
    debt_blocks_title,
    expired_requests,
    issue_title,
    level_of_title,
    may_ask_again,
    progress_of,
    promotion_config,
    promotion_enabled,
    request_expired,
    title_key,
    title_rules,
)
from cogno_praxis.league.tokens import BADGE, CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken

ZONE = dt.timezone(dt.timedelta(hours=-3))
NOW = dt.datetime(2031, 3, 9, 15, 0, tzinfo=ZONE)
RULES = {"1": {"courses": 2, "badges": 0}, "3": {"courses": 1, "badges": 4}}
DEFAULTS = PromotionDefaults(member_opens=True, wait_days=6, retry_days=12, days_range=(2, 90),
                             team_opens_from=4, root_ok_from=3, rules=RULES)
HERO = 101


class Tokens:
    """The tokens of one member, and one row to an event."""

    def __init__(self, *rows):
        self.rows, self.asked = list(rows), []

    async def of_hero(self, scope, hero):
        self.asked.append((scope, hero))
        return [r for r in self.rows if r.kind != BADGE]

    async def badges_of(self, scope, hero):
        self.asked.append((scope, hero))
        return [r for r in self.rows if r.kind == BADGE]

    async def issue(self, token):
        for row in self.rows:
            if (row.scope, row.event_key) == (token.scope, token.event_key):
                return row
        self.rows.append(replace(token, number=len(self.rows) + 1))
        return self.rows[-1]


# ── the configuration ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("data", [
    None, [], {}, {"promotion": None}, {"promotion": "yes"}, {"promotion": {}},
    {"promotion": {"enabled": "true"}}, {"promotion": {"enabled": 1}}])
def test_promotion_is_off_without_a_yes_and_the_rest_is_the_default(data):
    assert promotion_enabled(data) is False
    config = promotion_config(data, defaults=DEFAULTS)
    assert vars(config) == {
        "enabled": False, "member_opens": True, "wait_days": 6, "retry_days": 12, "team_opens_from": 4,
        "root_ok_from": 3, "rules": RULES, "reward_member": {}, "reward_sponsor": {}}
    assert promotion_config(data, defaults=replace(DEFAULTS, member_opens=False)).member_opens is False


def test_what_a_company_configured_holds():
    block = {"enabled": True, "member_opens": False, "wait_days": 2, "retry_days": 90, "team_opens_from": 1,
             "root_ok_from": 6, "rules": {"2": {"courses": 7, "badges": 1}},
             "reward": {"member": {"1": 5}, "sponsor": {"1": 3}}}
    config = promotion_config({"promotion": block}, defaults=DEFAULTS)
    assert promotion_enabled({"promotion": block}) is True
    assert vars(config) == {**{k: v for k, v in block.items() if k != "reward"},
                            "reward_member": {"1": 5}, "reward_sponsor": {"1": 3}}
    assert promotion_config({"promotion": {"member_opens": True}}, defaults=DEFAULTS).member_opens is True


@pytest.mark.parametrize("name,low,high,default", [
    ("wait_days", 2, 90, 6), ("retry_days", 2, 90, 12), ("team_opens_from", 1, 6, 4),
    ("root_ok_from", 1, 6, 3)])
def test_a_number_out_of_its_range_goes_to_the_end_of_it(name, low, high, default):
    def read(value):
        return getattr(promotion_config({"promotion": {name: value}}, defaults=DEFAULTS), name)

    assert (read(low - 1), read(low), read(high), read(high + 1)) == (low, low, high, high)
    assert [read(bad) for bad in ("5", None, True, 5.0, [5])] == [default] * 5


@pytest.mark.parametrize("said", ["false", "no", 0, None, 1])
def test_a_member_opens_that_cannot_be_read_is_a_no(said):
    assert promotion_config({"promotion": {"member_opens": said}}, defaults=DEFAULTS).member_opens is False


@pytest.mark.parametrize("block", [
    {"rules": "none"}, {"rules": None}, {"reward": 3}, {"reward": {"member": 3, "sponsor": [1]}}])
def test_a_block_that_cannot_be_read_does_not_break_a_turn(block):
    config = promotion_config({"promotion": block}, defaults=DEFAULTS)
    assert (config.rules, config.reward_member, config.reward_sponsor) == (RULES, {}, {})


def test_the_rules_are_the_companys_or_the_default_and_never_both():
    assert title_rules({}, defaults=DEFAULTS) == {1: TitleRule(courses=2, badges=0),
                                                  3: TitleRule(courses=1, badges=4)}
    assert title_rules({"promotion": {"rules": {"2": {"courses": 1, "badges": 1}, "5": "x"}}},
                       defaults=DEFAULTS) == {2: TitleRule(courses=1, badges=1)}


def test_no_number_of_a_league_is_in_the_library():
    with pytest.raises(TypeError):
        PromotionDefaults()
    with pytest.raises(TypeError):
        type(promotion_config({}, defaults=DEFAULTS))()
    assert len(fields(PromotionDefaults)) == 7
    for frozen in (DEFAULTS, promotion_config({}, defaults=DEFAULTS)):
        with pytest.raises(FrozenInstanceError):
            frozen.wait_days = 1


# ── what a member has done ───────────────────────────────────────────────────────────────────────────
def test_each_title_counts_work_at_its_level():
    assert [level_of_title(t) for t in range(-1, 8)] == [
        "beginner", "beginner", "beginner", "junior", "mid", "senior", "senior", "senior", "senior"]


def _credit(course, level, **more):
    return LeagueToken(**{"scope": "one", "kind": CREDIT, "event_key": f"{course}:{level}", "number": 1,
                          "hero": HERO, "course": course, "level": level, "reason": REASON_WORK,
                          "complete": True, **more})


@pytest.mark.asyncio
async def test_progress_counts_different_courses_at_the_level_of_the_title():
    tokens = Tokens(
        _credit("lamps", "beginner"), _credit("lamps", "beginner"), _credit("boats", "beginner"),
        _credit("trees", "beginner", complete=False), _credit("liga", "beginner"),
        _credit("maps", "beginner", reason="pergunta"), _credit("bells", "beginner", kind="vaga_pergunta"),
        _credit("lamps", "junior", complete=False), _credit("liga", "junior"))
    assert (await progress_of(tokens, "one", HERO, title=1)).disciplines == 2
    assert (await progress_of(tokens, "one", HERO, title=2)).disciplines == 1      # whole or not
    assert (await progress_of(tokens, "one", HERO, title=3)).disciplines == 0
    assert set(tokens.asked) == {("one", HERO)}


@pytest.mark.asyncio
async def test_a_title_is_no_badge_towards_the_next():
    tokens = Tokens(LeagueToken(scope="one", kind=BADGE, event_key="b", number=8, hero=HERO, value=12))
    await issue_title(tokens, scope="one", group="g", contact="c", hero=HERO, title=1)
    progress = await progress_of(tokens, "one", HERO, title=2)
    assert [b.value for b in progress.badges] == [12, TITLE_DECISION_BASE + 1]
    assert requirements_missing(TitleRule(courses=0, badges=2), progress).badges == 1


# ── the code of a title ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_title_has_one_code_however_often_it_is_granted():
    tokens = Tokens()
    given = {"scope": "one", "group": "g", "contact": "c", "hero": HERO, "title": 3}
    code = await issue_title(tokens, **given)
    assert await issue_title(tokens, **given) == code == make_title_code(hero=HERO, title=3, number=1)
    assert title_of_code(read_badge_code(code)) == 3
    row, = tokens.rows
    assert (row.scope, row.kind, row.event_key, row.group, row.contact, row.hero, row.course, row.level,
            row.value) == ("one", "insignia", "titulo:101:3", "g", "c", HERO, "liga", "beginner",
                           TITLE_DECISION_BASE + 3)
    await issue_title(tokens, **{**given, "scope": "two"}, level="mid")
    assert len(tokens.rows) == 2 and tokens.rows[1].level == "mid"


@pytest.mark.asyncio
async def test_the_store_of_the_package_keeps_a_title_and_counts_its_courses():
    tokens = InMemoryTokenStore(max_extras=1, now=lambda: NOW)
    given = {"scope": "one", "group": "g", "contact": "c", "hero": HERO, "title": 2}
    code = await issue_title(tokens, **given)
    assert await issue_title(tokens, **given) == code and title_of_code(read_badge_code(code)) == 2
    for course in ("lamps", "boats"):
        await tokens.issue(replace(_credit(course, "beginner"), group="g", contact="c", value=5))
    progress = await progress_of(tokens, "one", HERO, title=1)
    assert progress.disciplines == 2 and [title_of_code(b) for b in progress.badges] == [2]
    assert await progress_of(tokens, "two", HERO, title=1) == Progress(disciplines=0)


def test_the_event_of_a_title_keeps_its_bytes():
    assert title_key(7, 2) == "titulo:7:2"


@pytest.mark.asyncio
@pytest.mark.parametrize("title", [0, 7, -1, True, "3", None])
async def test_a_title_that_does_not_exist_is_not_issued(title):
    # One above the last is the number that says who is a hero.
    assert TITLE_DECISION_BASE + 7 == HERO_DECISION_VALUE
    tokens = Tokens()
    with pytest.raises(LeagueDataError, match="^title_invalid$"):
        await issue_title(tokens, scope="one", group="g", contact="c", hero=HERO, title=title)
    assert tokens.rows == []
    for ends in (1, 6):
        assert await issue_title(tokens, scope="one", group="g", contact="c", hero=HERO, title=ends)


@pytest.mark.asyncio
@pytest.mark.parametrize("other", [{"hero": 202}, {"value": TITLE_DECISION_BASE + 2}])
async def test_the_row_of_another_member_or_title_is_not_handed_out(other):
    row = LeagueToken(**{"scope": "one", "kind": BADGE, "event_key": title_key(HERO, 1), "number": 9,
                         "hero": HERO, "value": TITLE_DECISION_BASE + 1, **other})
    with pytest.raises(LeagueDataError, match="^title_of_another$"):
        await issue_title(Tokens(row), scope="one", group="g", contact="c", hero=HERO, title=1)


# ── the window of a request ──────────────────────────────────────────────────────────────────────────
def _request(state="aberto", **more):
    return TitleRequest(scope="one", hero=HERO, state=state, **more)


def _ago(days, seconds=0):
    return (NOW - dt.timedelta(days=days, seconds=seconds)).isoformat()


def test_only_a_request_nobody_answered_expires():
    assert request_expired(_request(opened_at=_ago(6)), NOW, 6) is True
    assert request_expired(_request(opened_at=_ago(6, -1)), NOW, 6) is False
    for state in REQUEST_STATES[1:]:
        assert request_expired(_request(state, opened_at=_ago(60)), NOW, 6) is False


@pytest.mark.parametrize("stored", [None, "", "soon", 5])
def test_a_time_that_cannot_be_read_ends_nothing(stored):
    assert request_expired(_request(opened_at=stored), NOW, 6) is False
    assert may_ask_again(_request("recusado", decided_at=stored), NOW, 6) is False


def test_a_time_written_with_the_letter_of_utc_is_read_on_every_python():
    assert request_expired(_request(opened_at="2031-03-03T18:00:00Z"), NOW, 6) is True
    assert request_expired(_request(opened_at="2031-03-03T18:00:01Z"), NOW, 6) is False
    assert may_ask_again(_request("recusado", decided_at="2031-03-03T18:00:00.000Z"), NOW, 6) is True


def test_a_time_without_a_zone_is_read_on_the_clock_of_the_other():
    assert request_expired(_request(opened_at="2031-03-03T15:00:00"), NOW, 6) is True
    assert request_expired(_request(opened_at="2031-03-03T15:00:01"), NOW, 6) is False
    assert request_expired(_request(opened_at=_ago(6)), NOW.replace(tzinfo=None), 6) is True
    assert request_expired(_request(opened_at="2031-03-03T18:00:00+00:00"), NOW, 6) is True


def test_the_expired_requests_come_in_their_order():
    late, fresh = _request(opened_at=_ago(9)), _request(opened_at=_ago(1))
    later = replace(late, hero=202, opened_at=_ago(7))
    assert expired_requests(iter([late, fresh, later, _request("recusado", opened_at=_ago(9))]), NOW, 6) == [
        late, later]


def test_who_was_refused_waits_and_who_was_approved_does_not():
    assert may_ask_again(None, NOW, 12) is True
    assert may_ask_again(_request("aprovado", decided_at=_ago(0)), NOW, 12) is True
    for state in ("recusado", "expirado"):
        assert may_ask_again(_request(state, decided_at=_ago(12)), NOW, 12) is True
        assert may_ask_again(_request(state, decided_at=_ago(12, -1), opened_at=_ago(40)), NOW, 12) is False
    for state in ("aberto", "aprovado_padrinho", "another"):
        assert may_ask_again(_request(state, opened_at=_ago(60), decided_at=_ago(60)), NOW, 12) is False


# ── the debt ─────────────────────────────────────────────────────────────────────────────────────────
def _door(answer):
    asked = []

    async def door(scope, hero):
        asked.append((scope, hero))
        if isinstance(answer, Exception):
            raise answer
        return answer

    return SimpleNamespace(ask=door, asked=asked)


async def _blocks(answer, **more):
    door, heard = _door(answer), []
    out = await debt_blocks_title(door.ask, "one", HERO, **more,
                                  events=lambda word, fields: heard.append((word, dict(fields))))
    assert door.asked == [("one", HERO)]
    return out, heard


@pytest.mark.asyncio
async def test_who_owes_does_not_go_up_and_who_does_not_does():
    assert await _blocks(True) == (True, []) and await _blocks(False) == (False, [])
    assert await _blocks("a reason") == (True, [])
    assert await debt_blocks_title(None, "one", HERO) is False


@pytest.mark.asyncio
async def test_a_debt_that_cannot_be_read_blocks_and_is_told():
    told = [("debt_unreadable", {"scope": "one", "error": "no_answer"})]
    assert await _blocks(None) == (True, told)
    assert await _blocks(None, unreadable_blocks=False) == (False, told)
    broken = [("debt_unreadable", {"scope": "one", "error": "ConnectionError"})]
    for option in (True, False):
        assert await _blocks(ConnectionError("a secret"), unreadable_blocks=option) == (True, broken)
    assert await debt_blocks_title(_door(None).ask, "one", HERO) is True
