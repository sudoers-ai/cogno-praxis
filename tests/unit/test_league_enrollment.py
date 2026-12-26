"""``league.enrollment``: a certificate makes one person a member, once, and gives nothing to anybody else.
Every hero, contact, name and company here is invented."""

from __future__ import annotations

import asyncio
import datetime as dt
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.enrollment import EntryRegistered, receive_certificate, register_entry
from cogno_praxis.league.entry import EntryDecision, EntryOpening
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.issuer import issue_entry_code
from cogno_praxis.league.keys import hero_code, read_certificate, read_opening_code
from cogno_praxis.league.records import Member, QueueItem, Term
from cogno_praxis.league.site_lines import SiteLines, SponsorCodeConfig, SponsorCodeLine, SponsorLine
from cogno_praxis.league.sponsor import make_sponsor_code
from cogno_praxis.league.tokens import OPENING as KIND_OPENING
from tests.unit._league_entry import (
    CLOSED,
    CONTACT,
    HERO,
    NOW,
    OPENING,
    POLICY,
    SCOPE,
    Members,
    certificate,
    entry_ports,
    member,
)
from tests.unit._league_wire import encode_certificate

OTHER, FRIEND = 7001, "contact-2"
LINES = SiteLines(OTHER, "ana-example")
OUT = Term(started_at="2031-01-02T08:00:00-03:00", round=1, out_at="2031-02-02T08:00:00-03:00")


async def enter(members, cert=None, *, ports=None, **more) -> EntryRegistered:
    given = {"scope": SCOPE, "channel": "telegram", "contact": CONTACT, "name": "Ana", "now": NOW, **more}
    return await register_entry(cert or certificate(), ports=ports or entry_ports(members), **given)


async def paste(members, cert=None, *, ports=None, **more):
    given = {"scope": SCOPE, "channel": "telegram", "group": "group-1", "contact": CONTACT, "name": "Ana",
             "message": "m-1", "now": NOW, **more}
    return await receive_certificate(cert or certificate(), ports=ports or entry_ports(members), **given)


# ── the first time ───────────────────────────────────────────────────────────────────────────────────

async def test_a_newcomer_is_a_member_with_the_code_of_the_entry():
    members = Members()
    ports = entry_ports(members)
    entered = await enter(members, ports=ports, group="group-1")
    assert (entered.outcome.decision, entered.created) == (EntryDecision.NEW, True)
    assert members.rows == [entered.member] == [Member(
        scope=SCOPE, hero=HERO, contact=CONTACT, channel="telegram", name="Ana", title=0, title_by="cert_site",
        age_band=5, state="active", certificate_day="2031-03-09", created_at="2031-03-12T22:30:00-03:00",
        entry_group="group-1")]
    assert members.names == {(SCOPE, CONTACT): "Ana"}
    code = read_opening_code(entered.code)
    assert (code.for_class, code.minutes, code.due_on) == (False, 30, dt.date(2031, 3, 22))
    [row] = await ports.tokens.of_contact(SCOPE, CONTACT)
    assert (row.kind, row.event_key, row.contact, row.course) == (
        KIND_OPENING, f"entrada|{HERO}", CONTACT, "knots")
    assert await issue_entry_code(entered.member, scope=SCOPE, tokens=ports.tokens, entry=OPENING,
                                  policy=POLICY) == entered.code


async def test_the_certificate_as_it_is_written():
    members = Members()
    cert = read_certificate(encode_certificate(hero=HERO, version=2, field=5 << 12, day=CLOSED))
    assert (await enter(members, cert)).outcome.decision is EntryDecision.NEW
    assert (members.rows[0].hero, members.rows[0].certificate_day) == (HERO, "2031-03-09")


async def test_a_newcomer_with_no_name_is_known_by_their_hero():
    members = Members()
    entered = await enter(members, certificate(band=0), name="")
    assert (entered.member.name, entered.member.age_band, entered.member.entry_group) == ("", 0, "")
    assert members.names == {(SCOPE, CONTACT): hero_code(HERO)}


async def test_a_company_without_a_course_for_the_entry_gives_no_code():
    members = Members()
    ports = entry_ports(members, entry=EntryOpening(""))
    entered = await enter(members, ports=ports)
    assert (entered.created, entered.code) == (True, None) and await ports.tokens.of_contact(SCOPE, CONTACT) == []


@pytest.mark.parametrize("change,ports,decision", [
    ({"title": 2}, {}, EntryDecision.TITLE_NEEDS_RECORD), ({"version": 1}, {}, EntryDecision.UNSUPPORTED),
    ({}, {"policy": replace(POLICY, confirm_email=True)}, EntryDecision.PENDING_EMAIL),
], ids=["title", "version", "email"])
async def test_only_a_newcomer_with_the_first_title_enters(change, ports, decision):
    members = Members()
    entered = await enter(members, certificate(**change), ports=entry_ports(members, **ports), lines=LINES,
                          sponsor_on=True)
    assert entered == EntryRegistered(entered.outcome, False, None, None)
    assert entered.outcome.decision is decision and members.rows == members.writes == []
    assert members.names == {}


# ── one number, one hero ─────────────────────────────────────────────────────────────────────────────

async def test_the_same_certificate_twice_is_one_entry():
    members = Members()
    ports = entry_ports(members)
    first = await enter(members, ports=ports, group="group-1")
    again = await enter(members, ports=ports, group="group-2", name="Bia")
    assert (again.outcome.decision, again.created, again.code) == (EntryDecision.AGAIN_SAME, False, None)
    assert members.rows == [first.member] == [again.member]
    assert len(await ports.tokens.of_contact(SCOPE, CONTACT)) == 1


async def test_the_same_certificate_twice_at_once_is_one_entry():
    members = Members()
    ports = entry_ports(members)
    both = await asyncio.gather(enter(members, ports=ports), enter(members, ports=ports))
    assert [e.outcome.decision for e in both] == [EntryDecision.NEW, EntryDecision.AGAIN_SAME]
    assert [e.created for e in both] == [True, False] and both[0].member == both[1].member
    assert both[1].code is None and len(members.rows) == 1


async def test_a_certificate_somebody_else_sent_gives_them_nothing():
    owner = member()
    members = Members(owner)
    ports = entry_ports(members)
    entered = await enter(members, ports=ports, contact=FRIEND, lines=LINES, sponsor_on=True)
    assert entered == EntryRegistered(entered.outcome, False, None, None)
    assert entered.outcome.decision is EntryDecision.OTHER_NUMBER
    assert members.rows == [owner] and members.writes == []
    assert await ports.tokens.of_contact(SCOPE, CONTACT) == await ports.tokens.of_contact(SCOPE, FRIEND) == []


async def test_two_numbers_with_the_same_certificate_at_once():
    members = Members()
    ports = entry_ports(members)
    first, second = await asyncio.gather(
        enter(members, ports=ports), enter(members, ports=ports, contact=FRIEND, lines=LINES, sponsor_on=True))
    assert first.created and first.code and second.outcome.decision is EntryDecision.OTHER_NUMBER
    assert (second.created, second.member, second.code) == (False, None, None)
    assert [m.contact for m in members.rows] == [CONTACT] and members.writes == []


async def test_a_number_that_has_a_hero_does_not_take_another():
    mine = member(OTHER)
    members = Members(mine)
    entered = await enter(members, lines=LINES, sponsor_on=True)
    assert entered == EntryRegistered(entered.outcome, False, None, None)
    assert entered.outcome.decision is EntryDecision.SENDER_HAS_OTHER_HERO
    assert members.rows == [mine] and members.writes == []


async def test_a_number_with_a_hero_and_the_certificate_of_somebody():
    members = Members(member(OTHER), member(contact=FRIEND))
    entered = await enter(members)
    assert (entered.outcome.decision, entered.member) == (EntryDecision.OTHER_NUMBER, None)


async def test_two_certificates_of_one_number_at_once():
    members = Members()
    ports = entry_ports(members)
    first, second = await asyncio.gather(
        enter(members, ports=ports),
        enter(members, certificate(OTHER), ports=ports, lines=LINES, sponsor_on=True))
    assert first.created and second.outcome.decision is EntryDecision.SENDER_HAS_OTHER_HERO
    assert (second.created, second.member, second.code) == (False, None, None)
    assert [m.hero for m in members.rows] == [HERO] and members.writes == []


async def test_a_number_that_seems_to_have_two_heroes_is_refused():
    members = Members(member(OTHER), member())
    entered = await enter(members, lines=LINES, sponsor_on=True)
    assert entered.outcome.decision is EntryDecision.SENDER_HAS_OTHER_HERO
    assert entered.code is None and members.writes == []


async def test_a_blocked_member_is_not_let_in_again():
    members = Members(member(state="blocked"))
    entered = await enter(members, lines=LINES, sponsor_on=True)
    assert entered.outcome.decision is EntryDecision.UNSUPPORTED and members.writes == []


# ── what a store answers ─────────────────────────────────────────────────────────────────────────────

class Confused(Members):
    """A store that breaks one promise."""

    def __init__(self, *members, claims=None, hero=None, contact=None):
        super().__init__(*members)
        self.claims, self.hero, self.contact = claims, hero, contact

    async def by_hero(self, scope, hero):
        return self.hero

    async def by_contact(self, scope, contact):
        return self.contact

    async def claim(self, rec):
        return self.claims


@pytest.mark.parametrize("answer", [
    {"claims": (True, member(scope="scope-2"))}, {"claims": (False, member(scope="scope-2"))},
    {"claims": (True, member(OTHER))}, {"claims": (True, member(contact=FRIEND))},
    {"hero": member(scope="scope-2")}, {"contact": member(scope="scope-2")},
], ids=["claimed_elsewhere", "lost_elsewhere", "another_hero", "another_contact", "hero_elsewhere",
        "contact_elsewhere"])
async def test_a_row_of_somebody_else_is_no_entry(answer):
    members = Confused(**answer)
    ports = entry_ports(members)
    with pytest.raises(LeagueDataError):
        await enter(members, ports=ports, lines=LINES, sponsor_on=True)
    assert members.writes == [] and await ports.tokens.of_contact(SCOPE, CONTACT) == []
    assert ports.queue.items == []


async def test_only_true_is_a_claim_that_was_won():
    members = Confused(claims=(1, member()))
    entered = await enter(members)
    assert (entered.created, entered.code) == (False, None)
    assert entered.outcome.decision is EntryDecision.AGAIN_SAME


async def test_a_code_that_could_not_be_stored_can_be_asked_for_again():
    class Down:
        async def issue(self, token):
            raise ConnectionError

    members = Members()
    with pytest.raises(ConnectionError):
        await enter(members, ports=entry_ports(members, tokens=Down()))
    assert (await enter(members)).outcome.decision is EntryDecision.AGAIN_SAME


# ── coming back ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("title", [0, 3], ids=["again", "confirmed"])
async def test_who_was_out_starts_a_new_round(title):
    members = Members(member(title=title))
    members.terms[(SCOPE, HERO)] = OUT
    await enter(members, certificate(title=title), ports=entry_ports(members, term=TermPort(SCOPE, members)))
    assert members.terms[(SCOPE, HERO)] == Term(started_at=NOW.isoformat(), round=2)


@pytest.mark.parametrize("sent", [{"cert": certificate(title=3)}, {"contact": FRIEND}],
                         ids=["a_higher_title", "somebody_else"])
async def test_nobody_else_starts_it(sent):
    members = Members(member())
    members.terms[(SCOPE, HERO)] = OUT
    await enter(members, ports=entry_ports(members, term=TermPort(SCOPE, members)), **sent)
    assert members.terms[(SCOPE, HERO)] == OUT


async def test_a_newcomer_starts_no_new_round():
    members = Members()
    members.terms[(SCOPE, HERO)] = OUT
    assert (await enter(members, ports=entry_ports(members, term=TermPort(SCOPE, members)))).created
    assert members.terms[(SCOPE, HERO)] == OUT


# ── the lines of the site ────────────────────────────────────────────────────────────────────────────

RECORDED = [("github", SCOPE, HERO, "ana-example"), ("sponsor", SCOPE, HERO, OTHER, NOW.isoformat())]


@pytest.mark.parametrize("before,title", [((), 0), ((member(),), 0), ((member(title=3),), 3), ((member(),), 3)],
                         ids=["new", "again", "confirmed", "unconfirmed"])
async def test_the_owner_of_the_hero_says_who_sponsors_them(before, title):
    members = Members(*before)
    await enter(members, certificate(title=title), lines=LINES, sponsor_on=True)
    assert members.writes == RECORDED


@pytest.mark.parametrize("send", [enter, paste], ids=["private", "room"])
async def test_the_lines_wait_for_their_switches(send):
    code = SiteLines(SponsorCodeLine(make_sponsor_code(41)), "ana-example")
    await send(members := Members(), lines=LINES)
    await send(members, lines=code, codes=SponsorCodeConfig(True, 20, 3))
    assert members.writes == []
    assert members.heard == [("sponsor_code", {"scope": SCOPE, "outcome": "not_found"})]


async def test_lines_that_fail_do_not_cost_the_entry():
    members = Members()
    members.down = True
    entered = await enter(members, lines=LINES, sponsor_on=True)
    assert entered.created and entered.code
    assert members.heard == [("site_lines_failed", {"scope": SCOPE, "step": "record", "error": "ConnectionError"})]
    assert (await enter(members, ports=entry_ports(members, events=None), lines=LINES, sponsor_on=True)).member


@pytest.mark.parametrize("lines", [None, SiteLines(SponsorLine.INVALID)], ids=["none", "unread"])
async def test_no_lines_write_nothing(lines):
    members = Members()
    await enter(members, lines=lines, sponsor_on=True)
    assert members.writes == members.heard == []


# ── the room ─────────────────────────────────────────────────────────────────────────────────────────

async def test_what_a_room_is_answered_from():
    members = Members()
    ports = entry_ports(members)
    received = await paste(members, ports=ports, lines=LINES, sponsor_on=True)
    assert ports.queue.items == [(QueueItem(
        scope=SCOPE, channel="telegram", group="group-1", subject="cert", key=str(HERO), contact=CONTACT,
        shown_name="Ana", outcome="new", message="m-1", id=1), NOW.isoformat())]
    assert (received.decision, received.created, received.member) == (
        EntryDecision.NEW, True, replace(members.rows[0], github="", sponsor=None, sponsor_set=False))
    assert received.member.entry_group == "group-1" and members.writes == RECORDED


async def test_a_room_never_gets_the_code():
    members = Members()
    ports = entry_ports(members)
    received = await paste(members, ports=ports)
    code = await issue_entry_code(received.member, scope=SCOPE, tokens=ports.tokens, entry=OPENING,
                                  policy=POLICY)
    assert len(await ports.tokens.of_contact(SCOPE, CONTACT)) == 1        # it was stored by then
    assert "code" not in vars(received) and code not in repr(vars(received)) + repr(members.heard)


async def test_every_certificate_is_an_arrival():
    members = Members(member())
    ports = entry_ports(members)
    for contact, message in ((CONTACT, "m-1"), (FRIEND, "m-2")):
        received = await paste(members, ports=ports, contact=contact, message=message)
        assert not received.created
    assert received.member is None
    assert [(item.outcome, item.contact, item.shown_name) for item, _at in ports.queue.items] == [
        ("again_same", CONTACT, ""), ("other_number", FRIEND, "")]


@pytest.mark.parametrize("band,name,shown", [
    (5, "Ana", "Ana"), (2, "Ana", "Ana"), (3, "Ana", ""), (5, "", ""), (5, "t.example/lamp", ""),
], ids=["named", "no_room_has_a_name", "band_without_name", "no_name", "not_a_name"])
async def test_the_name_a_room_may_hear(band, name, shown):
    ports = entry_ports(members := Members())
    await paste(members, certificate(band=band), ports=ports, name=name)
    assert ports.queue.items[0][0].shown_name == shown


# ── whose it is ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("change,word", [
    ({"scope": ""}, "scope_required"), ({"contact": " "}, "contact_required"), ({"contact": None}, "contact_required"),
    ({"now": NOW.replace(tzinfo=None)}, "zone_required"),
])
async def test_a_call_that_does_not_say_whose_it_is(change, word):
    members = Members()
    with pytest.raises(LeagueDataError, match=word):
        await enter(members, **change)
    assert members.rows == [] and members.names == {}


async def test_the_deadline_of_another_company_is_refused():
    members = Members()
    with pytest.raises(LeagueDataError, match="scope_of_another"):
        await enter(members, ports=entry_ports(members, term=TermPort("scope-2", members)))
    assert members.rows == []


async def test_two_companies_do_not_see_each_other():
    members = Members(member(OTHER, scope="scope-2"), member(contact=FRIEND, scope="scope-2"))
    entered = await enter(members)
    assert entered.created and entered.member.scope == SCOPE and len(members.rows) == 3


async def test_what_became_of_it_shows_no_code_and_does_not_change():
    entered = await enter(Members())
    assert entered.code not in repr(entered) and CONTACT not in repr(entered)
    received = await paste(Members())
    ports = entry_ports(Members())
    for value, name in ((entered, "code"), (received, "created"), (ports, "term")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, name, None)
    assert " at 0x" not in repr(ports)          # what is behind a port is not shown either
