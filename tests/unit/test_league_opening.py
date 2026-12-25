"""``league.opening``: the plan of a class's openings, the event key, the codes, and what stops them. Every
company, group and course is invented."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from cogno_praxis.league import opening as O
from cogno_praxis.league.keys import discipline_token, read_opening_code
from cogno_praxis.league.opening import (
    LevelChange,
    LevelRequest,
    OpeningOutdated,
    OpeningPartial,
    OpeningRefused,
    open_class,
    plan_openings,
)
from cogno_praxis.league.tokens import OPENING, InMemoryTokenStore

TODAY = date(2031, 3, 9)
LEVELS = {"beginner": LevelRequest("2031-04-18", 12, 0, 0), "junior": LevelRequest("2031-05-06", 15, 30, 5),
          "mid": LevelRequest("2031-05-06", 33, 75, 15), "senior": LevelRequest("2031-06-30", 41, 95, 25)}
#: The code of the junior level when its number is 1234567, as it was first written down.
WRITTEN = "OS-2000001K3PCGXJGYFG7GF0M9DD1V1EM"


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2031, 3, 9, 15, 30, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def store(cls=InMemoryTokenStore) -> InMemoryTokenStore:
    return cls(max_extras=1, now=Clock())


def asked(**kw) -> dict:
    return {"scope": "scope-kites", "group": "group-harbour", "course": "kites", "levels": LEVELS,
            "today": TODAY, "refused": (), **kw}


async def last(tokens, level="beginner"):
    return await tokens.class_opening("scope-kites", "group-harbour", "kites", level)


# ── the formats ──────────────────────────────────────────────────────────────────────────────────────

def test_the_key_of_an_opening_keeps_its_bytes():
    plan = plan_openings(**asked())
    assert [O.opening_key(plan, level) for level in plan.levels] == [
        "abertura|group-harbour|kites|beginner|2031-04-18|12|0|0",
        "abertura|group-harbour|kites|junior|2031-05-06|15|30|5",
        "abertura|group-harbour|kites|mid|2031-05-06|33|75|15",
        "abertura|group-harbour|kites|senior|2031-06-30|41|95|25"]


async def test_the_code_and_the_row_keep_their_bytes(monkeypatch):
    monkeypatch.setattr("cogno_praxis.league.tokens.new_number", lambda: 1_234_567)
    tokens = store()
    issued = await open_class(tokens, **asked(levels={"junior": LEVELS["junior"]}))
    assert [(i.level, i.due_on, i.number, i.code) for i in issued] == [
        ("junior", date(2031, 5, 6), 1_234_567, WRITTEN)]
    row = await tokens.by_number("scope-kites", 1_234_567)
    assert row.event_key == "abertura|group-harbour|kites|junior|2031-05-06|15|30|5"
    assert (row.kind, row.group, row.hero, row.contact, row.opened_on) == (
        OPENING, "group-harbour", 0, "", "2031-03-09")


async def test_the_code_says_the_whole_rate():
    read = {i.level: read_opening_code(i.code) for i in await open_class(store(), **asked())}
    assert list(read) == ["beginner", "junior", "mid", "senior"]
    assert all(code.for_class and code.discipline_token == discipline_token("kites") for code in read.values())
    assert {level: (c.hours, c.minutes, c.hint_pct, c.due_on.isoformat()) for level, c in read.items()} == {
        level: (a.hours, a.minutes, a.hint_pct, a.due_on) for level, a in LEVELS.items()}
    assert {code.opened_on for code in read.values()} == {TODAY}


# ── asking again ─────────────────────────────────────────────────────────────────────────────────────

async def test_asking_again_on_another_day_gives_the_same_codes():
    tokens = store()
    first = await open_class(tokens, **asked())
    assert await open_class(tokens, **asked(today=TODAY + timedelta(days=3))) == first


@pytest.mark.parametrize("name,now,before", [
    ("due_on", "2031-06-01", "2031-05-06"), ("hours", 16, 15), ("minutes", 31, 30), ("hint_pct", 6, 5)])
async def test_an_opening_that_was_replaced_is_not_given_out_again(name, now, before):
    tokens, old = store(), {"junior": LEVELS["junior"]}
    await open_class(tokens, **asked(levels=old))
    new = await open_class(tokens, **asked(levels={"junior": replace(LEVELS["junior"], **{name: now})}))
    with pytest.raises(OpeningOutdated) as said:
        await open_class(tokens, **asked(levels=old))
    assert said.value.issued == ()
    assert said.value.outdated == (("junior", (LevelChange(name, now, before),)),)
    assert (await last(tokens, "junior")).number == new[0].number
    assert str(said.value) == "outdated: junior"


async def test_the_levels_that_are_open_stand_beside_one_that_was_replaced():
    tokens = store()
    first = {"beginner": LEVELS["beginner"]}
    await open_class(tokens, **asked(levels=first))
    await open_class(tokens, **asked(levels={"beginner": LevelRequest("2031-07-01", 14, 0, 0)}))
    with pytest.raises(OpeningOutdated) as said:
        await open_class(tokens, **asked(levels={**first, "mid": LEVELS["mid"]}))
    assert [i.level for i in said.value.issued] == ["mid"]
    assert said.value.outdated == (("beginner", (LevelChange("due_on", "2031-07-01", "2031-04-18"),
                                                 LevelChange("hours", 14, 12))),)
    assert (await last(tokens, "mid")).number == said.value.issued[0].number


async def test_each_class_and_each_company_has_its_own():
    tokens = store()
    first = await open_class(tokens, **asked())
    others = [await open_class(tokens, **asked(**change)) for change in (
        {"group": "group-tower"}, {"scope": "scope-lamps"}, {"course": "lamps"})]
    assert await open_class(tokens, **asked()) == first
    assert len({i.code for run in (first, *others) for i in run}) == 16


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────

def test_a_plan_has_what_was_asked_in_the_order_of_the_levels():
    plan = plan_openings(**asked(levels=dict(reversed(LEVELS.items())), scope=" scope-kites ", group=" g ",
                                 course=" kites "))
    assert (plan.scope, plan.group, plan.course, plan.opened_on) == ("scope-kites", "g", "kites", TODAY)
    assert [level.level for level in plan.levels] == ["beginner", "junior", "mid", "senior"]
    assert plan.levels[1] == O.LevelPlan("junior", date(2031, 5, 6), 15, 30, 5)


@pytest.mark.parametrize("due_on", ["2031-03-09", "2115-09-19"], ids=["today", "the_last_day"])
def test_the_first_and_the_last_deadline(due_on):
    assert plan_openings(**asked(levels={"mid": LevelRequest(due_on, 0, 0, 0)})).levels[0].hours == 0


def one(level="mid", due_on="2031-05-06", hours=15, minutes=30, hint_pct=5) -> dict:
    return {"levels": {level: LevelRequest(due_on, hours, minutes, hint_pct)}}


BAD = {
    "no_company": {"scope": ""}, "blank_company": {"scope": "  "}, "company_none": {"scope": None},
    "no_group": {"group": " "}, "no_course": {"course": ""}, "refused_course": {"refused": {"kites"}},
    "course_id": {"course": "Kites"}, "course_hyphen": {"course": "kites-2"}, "leagues_own": {"course": "liga"},
    "final_exam": {"course": "_exit"}, "today_none": {"today": None},
    "today_time": {"today": datetime(2031, 3, 9)},
    "no_levels": {"levels": {}}, "level": one("expert"), "a_level_too_many": {
        "levels": {**LEVELS, "expert": LEVELS["mid"]}},
    "past": one(due_on="2031-03-08"), "not_a_day": one(due_on="2031-02-30"), "day_none": one(due_on=None),
    "day_type": one(due_on=date(2031, 5, 6)), "too_far": one(due_on="2115-09-20"),
    "hours": one(hours=1024), "hours_below": one(hours=-1), "hours_bool": one(hours=True),
    "hours_clock": one(hours="15:30"), "hours_float": one(hours=15.5), "minutes": one(minutes=1024),
    "minutes_nan": one(minutes=float("nan")), "hint": one(hint_pct=101),
    "first_level_minutes": one("beginner", minutes=30, hint_pct=0),
    "first_level_hint": one("beginner", minutes=0, hint_pct=5),
}


@pytest.mark.parametrize("change", BAD.values(), ids=BAD)
async def test_a_bad_request_is_refused_whole(change):
    tokens = store()
    with pytest.raises(OpeningRefused):
        plan_openings(**asked(**change))
    with pytest.raises(OpeningRefused):
        await open_class(tokens, **asked(**change))
    assert tokens._rows == {}


@pytest.mark.parametrize("name,change", [
    ("scope", {"scope": ""}), ("group", {"group": ""}), ("course", {"course": ""}), ("hours", one(hours=1024)),
    ("minutes", one(minutes=1024)), ("hint_pct", one(hint_pct=101)), ("due_on", one(due_on="soon"))],
    ids=lambda v: v if isinstance(v, str) else "")
def test_a_refusal_says_which_field(name, change):
    with pytest.raises(OpeningRefused, match=f"^{name} "):
        plan_openings(**asked(**change))


def test_the_highest_rate_and_the_whole_hint_are_accepted():
    level, = plan_openings(**asked(**one(hours=1023, minutes=1023, hint_pct=100))).levels
    assert (level.hours, level.minutes, level.hint_pct) == (1023, 1023, 100)


def test_before_the_first_day_of_the_codes_there_is_no_deadline():
    with pytest.raises(OpeningRefused):
        plan_openings(**asked(today=date(2025, 1, 1), **one(due_on="2025-12-31")))
    assert plan_openings(**asked(today=date(2025, 1, 1), **one(due_on="2026-01-01"))).levels


@pytest.mark.parametrize("change", [
    {"group": "secret|group", "course": "Secret"}, {"levels": {"secret": LEVELS["mid"]}}, one(due_on="secret")],
    ids=["course", "level", "day"])
def test_a_refusal_never_has_the_value(change):
    with pytest.raises(OpeningRefused) as said:
        plan_openings(**asked(**change))
    assert "secret" not in str(said.value).lower() and said.value.__cause__ is None


# ── a failure half way ───────────────────────────────────────────────────────────────────────────────

class Failing(InMemoryTokenStore):
    """Fails at the third level: when it is written, when it is read back, or by not finding it."""

    how = "issue"

    async def issue(self, token):
        if token.level == "mid" and self.how == "issue":
            raise ConnectionError("db at secret-address")
        return await super().issue(token)

    async def class_opening(self, scope, group, course, level):
        if level == "mid" and self.how == "read":
            raise TimeoutError("db at secret-address")
        return None if level == "mid" and self.how == "none" else await super().class_opening(
            scope, group, course, level)


@pytest.mark.parametrize("how,error", [("issue", "ConnectionError"), ("read", "TimeoutError"),
                                       ("none", "LookupError")])
async def test_a_failure_says_where_it_stopped_and_asking_again_finishes(how, error):
    tokens = store(Failing)
    tokens.how = how
    with pytest.raises(OpeningPartial) as said:
        await open_class(tokens, **asked())
    assert (said.value.level, said.value.error) == ("mid", error)
    assert [i.level for i in said.value.issued] == ["beginner", "junior"]
    assert str(said.value) == f"{error}: mid" and said.value.__suppress_context__
    tokens.how = ""
    again = await open_class(tokens, **asked())
    assert tuple(again[:2]) == said.value.issued and [i.level for i in again] == list(LEVELS)


async def test_a_row_of_one_member_is_never_given_to_a_class():
    class Confused(InMemoryTokenStore):
        async def issue(self, token):
            return replace(await super().issue(token), hero=5, contact="contact-otto")

    with pytest.raises(OpeningPartial) as said:
        await open_class(store(Confused), **asked())
    assert said.value.issued == () and said.value.error == "TokenRefused"


async def test_nothing_printed_has_a_code_or_a_group():
    issued = await open_class(store(), **asked())
    shown = repr((issued, plan_openings(**asked()), OpeningOutdated(issued, []), OpeningPartial(issued, "mid", "E")))
    for hidden in (*(i.code for i in issued), *(str(i.number) for i in issued), "group-harbour"):
        assert hidden not in shown
