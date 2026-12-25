"""``league.sponsor_codes``: a code is drawn within a limit, spent once, and never says why it was refused.
Every hero, code and company here is invented."""

from __future__ import annotations

import asyncio
import datetime as dt
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league import sponsor_codes as S
from cogno_praxis.league.entry import STATE_BLOCKED, STATE_PENDING_EMAIL
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.records import Exit, Member
from cogno_praxis.league.sponsor import MAX_SPONSOR_HOPS, SponsorLink, make_sponsor_code
from cogno_praxis.league.sponsor_codes import MintResult, RedeemResult, mint_code, open_codes, redeem_code

NOW = dt.datetime(2031, 3, 9, 15, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
SPONSOR, NEW, OTHER = 101, 202, 303
A, B, C = (make_sponsor_code(n) for n in (1, 2, 3))


class Members:
    """The part of the store this module uses, for two companies. Each call is kept, writes included."""

    def __init__(self, *members: Member) -> None:
        self.members = {(m.scope, m.hero): m for m in members}
        self.codes: "dict[tuple[str, str], dict]" = {}
        self.calls: "list[tuple]" = []

    def put(self, code, *, scope="one", sponsor=SPONSOR, at=NOW, **more):
        at = at.isoformat() if isinstance(at, dt.datetime) else at
        self.codes[(scope, code)] = {"sponsor": sponsor, "at": at, "used_by": None, "used_at": None, **more}

    async def sponsor_codes_of(self, scope, hero):
        self.calls.append(("of", scope, hero))
        return {c: {k: v for k, v in row.items() if k != "sponsor"}
                for (s, c), row in self.codes.items() if s == scope and row["sponsor"] == hero}

    async def sponsor_code(self, scope, code):
        row = self.codes.get((scope, code))
        return None if row is None else dict(row)

    async def new_sponsor_code(self, scope, hero, *, code, at):
        self.calls.append(("new", scope, hero, code, at))
        if (scope, hero) not in self.members:
            return None
        self.put(code, scope=scope, sponsor=hero, at=at)
        return self.codes[(scope, code)]

    async def use_sponsor_code(self, scope, code, *, protege, at):
        self.calls.append(("use", scope, code, protege, at))
        row = self.codes.get((scope, code))
        if row is None or row["used_by"] is not None:
            return None
        row.update(used_by=protege, used_at=at)
        return row["sponsor"]

    async def by_hero(self, scope, hero):
        self.calls.append(("hero", scope, hero))
        await asyncio.sleep(0)
        return self.members.get((scope, hero))

    async def chain(self, scope, hero, max_hops):
        self.calls.append(("chain", scope, hero, max_hops))
        links = {}
        while (member := self.members.get((scope, hero))) is not None and hero not in links:
            links[hero] = SponsorLink(member.sponsor, member.state == "active", member.sponsor_confirmed)
            hero = member.sponsor
        return links

    async def set_sponsor(self, scope, hero, sponsor, *, at):
        self.calls.append(("set", scope, hero, sponsor, at))
        member = self.members[(scope, hero)]
        if member.sponsor_set:
            return False
        self.members[(scope, hero)] = replace(member, sponsor=sponsor, sponsor_set=True)
        return True

    @property
    def writes(self):
        return [c for c in self.calls if c[0] in ("new", "use", "set")]


def _member(hero=SPONSOR, *, scope="one", **more) -> Member:
    return Member(**{"scope": scope, "hero": hero, "state": "active", "age_band": 4, **more})


def _league(**sponsor) -> Members:
    return Members(_member(**sponsor), _member(NEW), _member(OTHER))


async def _mint(store, member=None, *, now=NOW, **more):
    heard = []
    out = await mint_code(store, _member() if member is None else member, now=now,
                          **{"ttl_days": 20, "max_open": 2, "no_room_bands": {1}, **more},
                          events=lambda word, fields: heard.append((word, dict(fields))))
    return out, heard


async def _redeem(store, code=A, *, scope="one", protege=NEW, protege_set=False, now=NOW, ttl_days=20):
    heard = []
    out = await redeem_code(store, scope=scope, protege=protege, protege_set=protege_set, code=code,
                            ttl_days=ttl_days, now=now,
                            events=lambda word, fields: heard.append((word, dict(fields))))
    assert heard == [("sponsor_code", {"scope": scope, "outcome": out.value})]
    return out


def test_the_words_of_a_result_do_not_change():
    assert [r.value for r in MintResult] == ["generated", "limit", "not_allowed"]
    assert [r.value for r in RedeemResult] == ["linked", "not_found", "already"]


# ── drawing a code ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_member_draws_a_code_and_it_is_kept_as_theirs(monkeypatch):
    asked = []
    monkeypatch.setattr(S.secrets, "randbits", lambda bits: asked.append(bits) or 1)
    store = _league()
    out, heard = await _mint(store)
    assert out == (MintResult.MINTED, A, []) and asked == [40]
    assert store.writes == [("new", "one", SPONSOR, A, "2031-03-09T15:00:00-03:00")]
    assert heard == [("sponsor_code", {"scope": "one", "outcome": "generated"})]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"state": STATE_BLOCKED}, {"state": STATE_PENDING_EMAIL}, {"age_band": 1},
    {"exit": Exit("one", SPONSOR, "retired")}])
async def test_who_may_not_draw_a_code_gets_none(change):
    store = _league(**change)
    out, heard = await _mint(store, _member(**change))
    assert out == (MintResult.NOT_ALLOWED, None, []) and store.calls == []
    assert heard == [("sponsor_code", {"scope": "one", "outcome": "not_allowed"})]


@pytest.mark.asyncio
async def test_a_member_the_store_does_not_know_is_not_handed_a_code_nobody_kept():
    out, heard = await _mint(Members())
    assert out == (MintResult.NOT_ALLOWED, None, []) and heard[0][1]["outcome"] == "not_allowed"


@pytest.mark.asyncio
async def test_at_the_limit_the_open_codes_are_listed_and_none_is_drawn():
    store = _league()
    for code in (C, A):
        store.put(code)
    out, heard = await _mint(store)
    assert out == (MintResult.LIMIT, None, [A, C]) and store.writes == []
    assert heard == [("sponsor_code", {"scope": "one", "outcome": "limit"})]
    assert (await _mint(store, max_open=3))[0][0] is MintResult.MINTED


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [
    {"used_by": NEW}, {"at": NOW - dt.timedelta(days=20)}, {"at": None}, {"at": ""}, {"at": "soon"},
    {"at": "2031-03-09T10:00:00"}, {"at": "9999-12-30T00:00:00+00:00"},
    {"scope": "two"}, {"sponsor": OTHER}])
async def test_a_code_that_is_not_open_or_not_theirs_does_not_count(row):
    store = _league()
    store.put(B, **row)
    assert (await _mint(store, max_open=1))[0][0] is MintResult.MINTED


@pytest.mark.asyncio
async def test_a_code_is_open_until_the_moment_it_ends():
    store = _league()
    store.put(B, at=NOW - dt.timedelta(days=20) + dt.timedelta(seconds=1))
    assert (await _mint(store, max_open=1))[0] == (MintResult.LIMIT, None, [B])


@pytest.mark.asyncio
async def test_a_draw_somebody_has_is_drawn_again_and_then_refused(monkeypatch):
    store = _league()
    store.put(A, sponsor=OTHER)
    draws = iter([1, 1, 2, 1, 1, 1, 2])
    monkeypatch.setattr(S.secrets, "randbits", lambda bits: next(draws))
    assert (await _mint(store))[0] == (MintResult.MINTED, B, [])
    out, heard = await _mint(store)
    assert out == (MintResult.NOT_ALLOWED, None, []) and next(draws) == 2          # three draws, no more
    assert heard == [("sponsor_code", {"scope": "one", "outcome": "collision"})]
    assert store.codes[("one", A)]["sponsor"] == OTHER


@pytest.mark.asyncio
async def test_without_a_company_or_a_zone_nothing_is_read():
    store, naive = _league(), NOW.replace(tzinfo=None)
    for call in (
            _mint(store, _member(scope="")), _mint(store, now=naive),
            redeem_code(store, scope="", protege=NEW, protege_set=False, code=A, ttl_days=20, now=NOW),
            redeem_code(store, scope="one", protege=NEW, protege_set=False, code=A, ttl_days=20, now=naive),
            open_codes(store, scope=None, hero=SPONSOR, ttl_days=20, now=NOW),
            open_codes(store, scope=5, hero=SPONSOR, ttl_days=20, now=NOW),
            open_codes(store, scope="one", hero=SPONSOR, ttl_days=20, now=naive)):
        with pytest.raises(LeagueDataError, match="^(scope|zone)_required$"):
            await call
    assert store.calls == []


# ── listing them ─────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_every_code_of_a_sponsor_is_listed_and_says_which_it_is():
    store = _league()
    store.put(C)
    store.put(A, at=NOW - dt.timedelta(days=30), used_by=NEW, used_at="2031-02-10T09:00:00-03:00")
    store.put(B, at=NOW - dt.timedelta(days=20))
    D, E = make_sponsor_code(4), make_sponsor_code(5)
    store.put(D, at=None)
    store.put(E, at="2031-03-09T10:00:00")
    store.put(make_sponsor_code(6), sponsor=OTHER)
    store.put(make_sponsor_code(7), scope="two")
    codes = await open_codes(store, scope="one", hero=SPONSOR, ttl_days=20, now=NOW)
    assert [(c.code, c.used_by, c.used_at, c.expired, c.open_until) for c in codes] == [
        (A, NEW, "2031-02-10T09:00:00-03:00", False, "2031-02-27T15:00:00-03:00"),
        (B, None, None, True, "2031-03-09T15:00:00-03:00"),
        (C, None, None, False, "2031-03-29T15:00:00-03:00"),
        (D, None, None, True, None),
        (E, None, None, True, "2031-03-29T10:00:00")]
    assert codes[2].at == NOW.isoformat()
    assert A not in repr(codes[0])
    with pytest.raises(FrozenInstanceError):
        codes[0].expired = True
    assert S.SponsorCode(A).expired is True                    # said by omission, it is not open


# ── redeeming one ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("typed", [A, A.lower(), f" {A} "])
async def test_a_code_links_the_sponsor_and_is_spent_before_that(typed):
    store = _league()
    store.put(A)
    assert await _redeem(store, typed) is RedeemResult.LINKED
    at = NOW.isoformat()
    assert store.writes == [("use", "one", A, NEW, at), ("set", "one", NEW, SPONSOR, at)]
    linked = store.members[("one", NEW)]
    assert (linked.sponsor, linked.sponsor_set, linked.sponsor_confirmed) == (SPONSOR, True, False)
    assert ("chain", "one", SPONSOR, MAX_SPONSOR_HOPS) in store.calls


@pytest.mark.asyncio
async def test_a_code_is_spent_once():
    store = _league()
    store.put(A)
    both = await asyncio.gather(_redeem(store), _redeem(store, protege=OTHER))
    assert sorted(r.value for r in both) == ["linked", "not_found"]
    assert len([c for c in store.writes if c[0] == "set"]) == 1
    assert await _redeem(store, protege=OTHER) is RedeemResult.NOT_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [True, None, 0, 1, "no"])
async def test_who_has_said_who_sponsors_them_keeps_that_and_the_code(said):
    store = _league()
    store.put(A)
    assert await _redeem(store, protege_set=said) is RedeemResult.ALREADY
    assert store.writes == [] and store.codes[("one", A)]["used_by"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", ["", "OS-1", A[:-1], None, 5])
async def test_what_is_not_a_code_is_not_found(typed):
    assert await _redeem(_league(), typed) is RedeemResult.NOT_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [
    {"scope": "two"}, {"used_by": OTHER}, {"at": NOW - dt.timedelta(days=20)}, {"at": None}, {"at": "soon"},
    {"at": "2031-03-09T10:00:00"}, {"sponsor": None}, {"sponsor": "101"}, {"sponsor": True},
    {"sponsor": 999}, {"sponsor": NEW}])
async def test_a_code_that_cannot_be_used_is_not_found_and_not_spent(row):
    store = Members(_member(), _member(NEW), _member(OTHER), _member(True))
    store.put(A, **row)
    assert await _redeem(store) is RedeemResult.NOT_FOUND and store.writes == []
    assert all(type(call[2]) is int for call in store.calls)     # nobody is looked for by what is no hero


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"state": STATE_BLOCKED}, {"state": STATE_PENDING_EMAIL}, {"exit": Exit("one", SPONSOR, "missing")},
    {"sponsor": NEW, "sponsor_set": True}])
async def test_the_owner_must_be_a_member_and_not_below_the_one_who_redeems(change):
    store = _league(**change)
    store.put(A)
    assert await _redeem(store) is RedeemResult.NOT_FOUND and store.writes == []


@pytest.mark.asyncio
async def test_a_code_that_changed_hands_in_the_meantime_links_nobody():
    store = _league()
    store.put(A)

    async def somebody_else(scope, code, *, protege, at):
        return OTHER

    store.use_sponsor_code = somebody_else
    assert await _redeem(store) is RedeemResult.NOT_FOUND and store.writes == []


@pytest.mark.asyncio
async def test_a_sponsor_said_in_the_meantime_stays():
    store = _league()
    store.put(A)
    store.members[("one", NEW)] = _member(NEW, sponsor=OTHER, sponsor_set=True)
    assert await _redeem(store) is RedeemResult.ALREADY
    assert store.members[("one", NEW)].sponsor == OTHER


@pytest.mark.asyncio
async def test_the_hook_may_be_left_out():
    store = _league()
    _, code, _ = await mint_code(store, _member(), ttl_days=20, max_open=1, no_room_bands=(), now=NOW)
    assert await redeem_code(store, scope="one", protege=NEW, protege_set=False, code=code, ttl_days=20,
                             now=NOW) is RedeemResult.LINKED
