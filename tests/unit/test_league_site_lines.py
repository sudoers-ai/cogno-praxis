"""``league.site_lines``: the two lines under a certificate are read by their form, and recorded once, for the
member they came from. Every hero, code, login and company here is invented."""

from __future__ import annotations

import datetime as dt
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league import site_lines as L
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import hero_code
from cogno_praxis.league.records import Member
from cogno_praxis.league.site_lines import (
    SiteLabels,
    SiteLines,
    SponsorCodeConfig,
    SponsorCodeLine,
    SponsorLine,
    read_site_lines,
    record_site_lines,
)
from cogno_praxis.league.sponsor import MAX_SPONSOR_HOPS, SponsorLink, make_sponsor_code
from cogno_praxis.league.sponsor_codes import RedeemResult

NOW = dt.datetime(2031, 3, 9, 15, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
AT = NOW.isoformat()
LABELS = SiteLabels(sponsor="Mentor (code)", github="Code page", nobody="Straße")
SPONSOR, NEW, THIRD = 90417, 7001, 7002
CODE = make_sponsor_code(41)
MEMBER = Member(scope="one", hero=NEW, contact="contact-1", state="active")
CODES = SponsorCodeConfig(enabled=True, ttl_days=20, max_open=3)


class Members:
    """The part of the store the lines are written through. Each write is kept, with what it was given."""

    def __init__(self, links=None, codes=None, broken=()):
        self.links = links or {}
        self.codes = codes or {}
        self.broken = broken
        self.writes: "list[tuple]" = []
        self.asked: "list[tuple]" = []

    def _may(self, name):
        if name in self.broken:
            raise ConnectionError("secret-address")

    async def set_github(self, scope, hero, github):
        self._may("set_github")
        self.writes.append(("github", scope, hero, github))

    async def set_sponsor(self, scope, hero, sponsor, *, at):
        self.writes.append(("sponsor", scope, hero, sponsor, at))
        return True

    async def chain(self, scope, hero, max_hops):
        self._may("chain")
        self.asked.append((scope, hero, max_hops))
        return self.links

    async def sponsor_code(self, scope, code):
        return self.codes.get((scope, code))

    async def by_hero(self, scope, hero):
        return Member(scope=scope, hero=hero, state="active")

    async def use_sponsor_code(self, scope, code, *, protege, at):
        self.writes.append(("use", scope, code, protege, at))
        return self.codes[(scope, code)]["sponsor"]


async def record(store, lines, member=MEMBER, **more):
    given = {"now": NOW, "sponsor_on": True, "codes": CODES, **more}
    return await record_site_lines(store, member, lines, **given)


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,sponsor", [
    (f"Mentor (code): {hero_code(SPONSOR)}", SPONSOR),
    (f"a line\r\n  mentor (CODE):{hero_code(SPONSOR).lower()}  \rlast", SPONSOR),
    (f"a line\rMentor (code): {hero_code(SPONSOR)}", SPONSOR),
    ("Mentor (code): STRASSE", SponsorLine.NOBODY),
    (f"Mentor (code): {CODE.lower()}", SponsorCodeLine(CODE)),
    ("Mentor (code):", SponsorLine.INVALID),
    ("Mentor (code): somebody nice", SponsorLine.INVALID),
    ("Mentor (code): LIGA-002R9", SponsorLine.INVALID),
    (f"Mentor (code): {hero_code(SPONSOR)}\nMentor (code): {hero_code(SPONSOR)}", SPONSOR),
    (f"Mentor (code): {hero_code(SPONSOR)}\nMentor (code): {hero_code(THIRD)}", SponsorLine.INVALID),
    (f"Mentor (code): {hero_code(SPONSOR)}\nMentor (code): straße", SponsorLine.INVALID),
    (f"Mentor (code): {hero_code(SPONSOR)}\nMentor (code): ?", SponsorLine.INVALID),
    ("Mentor (code): ?\nMentor (code): !", SponsorLine.INVALID),
    (f"my Mentor (code): {hero_code(SPONSOR)}", SponsorLine.ABSENT),
    (f"Mentor (code) : {hero_code(SPONSOR)}", SponsorLine.ABSENT),
    (f"Mentor code: {hero_code(SPONSOR)}", SponsorLine.ABSENT),
    ("", SponsorLine.ABSENT), (None, SponsorLine.ABSENT), (90417, SponsorLine.ABSENT),
], ids=["hero", "untidy", "after_a_return", "nobody", "code", "empty", "words", "short", "twice", "two", "hero_and_nobody",
        "hero_and_words", "two_unread", "inside_a_line", "space_before_colon", "label_is_no_pattern", "blank",
        "none", "number"])
def test_who_the_sponsor_line_names(text, sponsor):
    assert read_site_lines(text, LABELS).sponsor == sponsor


@pytest.mark.parametrize("value,login", [
    ("ana-example", "ana-example"), ("  A1  ", "A1"), ("a" * 39, "a" * 39), ("a" * 40, ""), ("", ""),
    ("-ana", ""), ("ana-", ""), ("ana--ex", ""), ("@ana", ""), ("ana/lamp", ""), ("ana.example", ""),
    ("ana example", ""), ("\N{KELVIN SIGN}ite", ""), ("an\N{LATIN SMALL LETTER LONG S}a", ""), ("ana\u0660", ""),
])
def test_a_login_has_the_form_of_one(value, login):
    assert read_site_lines(f"Code page: {value}", LABELS).github == login


@pytest.mark.parametrize("text", ["Code page: ana\nCode page: ana", "Code page: ana\nCode page:"])
def test_two_logins_are_none(text):
    assert read_site_lines(text, LABELS) == SiteLines()


def test_the_two_lines_together_in_any_place():
    text = f"I am in!\ncode PAGE: ana-example\n\nCERT-000\nMentor (code): {hero_code(SPONSOR)}"
    assert read_site_lines(text, LABELS) == SiteLines(sponsor=SPONSOR, github="ana-example")


def test_what_was_read_is_not_shown():
    lines = read_site_lines(f"Mentor (code): {CODE}\nCode page: ana-example", LABELS)
    assert CODE not in repr(lines) and "ana-example" not in repr(lines)


@pytest.mark.parametrize("value,name", [(LABELS, "nobody"), (SponsorCodeLine(CODE), "code"),
                                        (SiteLines(), "github"), (CODES, "enabled")],
                         ids=["labels", "code", "lines", "config"])
def test_what_was_read_does_not_change(value, name):
    with pytest.raises(FrozenInstanceError):
        setattr(value, name, getattr(value, name))


def test_the_words_of_a_line_without_a_sponsor():
    assert [line.value for line in SponsorLine] == ["absent", "nobody", "invalid"]


@pytest.mark.parametrize("change", [
    {"sponsor": ""}, {"github": "Code:"}, {"nobody": " no"}, {"sponsor": "a\nb"}, {"sponsor": None},
    {"nobody": 5}, {"github": "MENTOR (CODE)"},
], ids=["empty", "colon", "space", "line", "none", "number", "same"])
def test_labels_that_cannot_be_told_apart_are_refused(change):
    with pytest.raises(ValueError):
        replace(LABELS, **change)


# ── the switches ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data,on", [
    ({"sponsor": {"enabled": True}}, True), ({"sponsor": {"enabled": 1}}, False),
    ({"sponsor": {"enabled": "true"}}, False), ({"sponsor": {}}, False), ({"sponsor": True}, False),
    ({"afil": {"enabled": True}}, False), ({}, False), (None, False),
])
def test_only_true_records_sponsors(data, on):
    assert L.sponsor_enabled(data) is on


DEFAULTS = SponsorCodeConfig(enabled=True, ttl_days=20, max_open=3)
LIMITS = {"ttl_days": (2, 90), "max_open": (1, 8)}


@pytest.mark.parametrize("block,config", [
    ({"enabled": True, "ttl_days": 12, "max_open": 6}, (True, 12, 6)),
    ({"enabled": True, "ttl_days": 1, "max_open": 0}, (True, 2, 1)),
    ({"enabled": True, "ttl_days": 91, "max_open": 9}, (True, 90, 8)),
    ({"enabled": True, "ttl_days": True, "max_open": "6"}, (True, 20, 3)),
    ({"enabled": "yes", "ttl_days": 12.5}, (False, 20, 3)), ({}, (False, 20, 3)), (["enabled"], (False, 20, 3)),
])
def test_the_invitation_codes_of_a_company(block, config):
    read = L.sponsor_code_config({"afil": block}, defaults=DEFAULTS, limits=LIMITS)
    assert (read.enabled, read.ttl_days, read.max_open) == config


def test_no_configuration_has_no_invitation_codes():
    assert L.sponsor_code_config(None, defaults=DEFAULTS, limits=LIMITS) == replace(DEFAULTS, enabled=False)


# ── recording ────────────────────────────────────────────────────────────────────────────────────────

async def test_a_named_sponsor_and_a_login_are_recorded_for_the_member():
    store = Members()
    assert await record(store, SiteLines(SPONSOR, "ana-example")) is None
    assert store.writes == [("github", "one", NEW, "ana-example"), ("sponsor", "one", NEW, SPONSOR, AT)]
    assert store.asked == [("one", SPONSOR, MAX_SPONSOR_HOPS)]


async def test_nobody_is_recorded_too_and_asks_for_no_chain():
    store = Members(broken=("chain",))
    await record(store, SiteLines(SponsorLine.NOBODY))
    assert store.writes == [("sponsor", "one", NEW, None, AT)]


@pytest.mark.parametrize("line", [SponsorLine.ABSENT, SponsorLine.INVALID])
async def test_a_line_that_says_nothing_writes_no_sponsor(line):
    store = Members()
    await record(store, SiteLines(line, "ana-example"))
    assert store.writes == [("github", "one", NEW, "ana-example")]


async def test_a_sponsor_is_said_once():
    store = Members()
    said = replace(MEMBER, sponsor=THIRD, sponsor_set=True)
    await record(store, SiteLines(SPONSOR), said)
    await record(store, SiteLines(SponsorLine.NOBODY), replace(said, sponsor=None))
    assert store.writes == []


@pytest.mark.parametrize("sponsor,links", [
    (NEW, {}),
    (SPONSOR, {SPONSOR: SponsorLink(THIRD, True, True), THIRD: SponsorLink(NEW, True, False)}),
], ids=["themselves", "a_circle"])
async def test_nobody_is_their_own_sponsor(sponsor, links):
    store = Members(links)
    await record(store, SiteLines(sponsor))
    assert store.writes == []


async def test_a_chain_that_cannot_be_read_writes_no_sponsor():
    store, heard = Members(broken=("chain",)), []
    assert await record(store, SiteLines(SPONSOR, "ana-example"), events=lambda *e: heard.append(e)) is None
    assert store.writes == [("github", "one", NEW, "ana-example")]
    assert heard == [("site_lines_failed", {"scope": "one", "step": "chain", "error": "ConnectionError"})]
    assert await record(store, SiteLines(SPONSOR)) is None       # with nobody to tell


async def test_a_login_that_is_not_written_is_said():
    store = Members(broken=("set_github",))
    with pytest.raises(ConnectionError):
        await record(store, SiteLines(SPONSOR, "ana-example"))
    assert store.writes == []


async def test_an_invitation_code_is_redeemed_in_the_company_of_the_member():
    row = {"sponsor": SPONSOR, "at": (NOW - dt.timedelta(days=19)).isoformat(), "used_by": None}
    store, heard = Members(codes={("one", CODE): row}), []
    lines = SiteLines(SponsorCodeLine(CODE), "ana-example")
    assert await record(store, lines, events=lambda *e: heard.append(e)) is RedeemResult.LINKED
    assert store.writes == [("github", "one", NEW, "ana-example"), ("use", "one", CODE, NEW, AT),
                            ("sponsor", "one", NEW, SPONSOR, AT)]
    assert heard == [("sponsor_code", {"scope": "one", "outcome": "linked"})]
    assert await record(store, lines, replace(MEMBER, scope="two")) is RedeemResult.NOT_FOUND
    assert await record(store, lines, replace(MEMBER, sponsor_set=True)) is RedeemResult.ALREADY
    row["at"] = (NOW - dt.timedelta(days=21)).isoformat()
    assert await record(store, lines) is RedeemResult.NOT_FOUND


@pytest.mark.parametrize("sponsor_on,codes,lines,kinds", [
    (False, CODES, SiteLines(SPONSOR, "ana"), []),
    (False, CODES, SiteLines(SponsorLine.NOBODY, "ana"), []),
    (False, CODES, SiteLines(SponsorCodeLine(CODE), "ana"), ["use", "sponsor"]),
    (True, None, SiteLines(SponsorCodeLine(CODE), "ana"), ["github"]),
    (True, replace(CODES, enabled=False), SiteLines(SponsorCodeLine(CODE), "ana"), ["github"]),
    (True, replace(CODES, enabled=1), SiteLines(SponsorCodeLine(CODE), "ana"), ["github"]),
    (True, None, SiteLines(SPONSOR), ["sponsor"]),
    (1, None, SiteLines(SPONSOR, "ana"), []),
], ids=["hero_off", "nobody_off", "code_alone", "no_codes", "codes_off", "codes_not_true", "sponsor_alone",
        "sponsor_not_true"])
async def test_each_line_waits_for_its_own_switch(sponsor_on, codes, lines, kinds):
    store = Members(codes={("one", CODE): {"sponsor": SPONSOR, "at": AT, "used_by": None}})
    await record(store, lines, sponsor_on=sponsor_on, codes=codes)
    assert [write[0] for write in store.writes] == kinds


@pytest.mark.parametrize("change,more,word", [
    ({"scope": ""}, {}, "scope_required"), ({}, {"now": NOW.replace(tzinfo=None)}, "zone_required"),
])
async def test_a_company_and_a_zone_are_required(change, more, word):
    store = Members()
    with pytest.raises(LeagueDataError, match=word):
        await record(store, SiteLines(SPONSOR, "ana-example"), replace(MEMBER, **change), **more)
    assert store.writes == store.asked == []
