"""``league.private_chat``: the code of a member goes to that member, in private, and is the same every time.
Every hero, contact, course, link and company here is invented."""

from __future__ import annotations

import datetime as dt
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league import private_chat as C
from cogno_praxis.league import rooms
from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.entry import EntryDecision, EntryOpening
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import LEVELS, hero_code, read_opening_code
from cogno_praxis.league.path import PathRequest, course_path
from cogno_praxis.league.private_chat import EntryPackage, PrivatePorts, entry_package
from cogno_praxis.league.private_link import private_link
from cogno_praxis.league.records import QUEUE_SUBJECTS, Room, Term
from cogno_praxis.league.site_lines import SiteLabels, SponsorCodeConfig
from cogno_praxis.league.sponsor import make_sponsor_code
from cogno_praxis.league.texts import PackRefused, RoomTextRefused, room_text
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken
from tests.unit._league_entry import (
    CLOSED,
    CONTACT,
    HERO,
    NOW,
    POLICY,
    SCOPE,
    Members,
    certificate,
    entry_ports,
    member,
)
from tests.unit._league_marker import marker_texts, says
from tests.unit._league_wire import encode_certificate

OTHER, FRIEND = 7001, "contact-2"
WHOLE = encode_certificate(hero=HERO, version=2, field=5 << 12, day=CLOSED)
LINK = "https://t.me/+lamp-room"
LABELS = SiteLabels(sponsor="Mentor", github="Code page", nobody="no one")
SPECS = [*C.TEXTS, *rooms.TEXTS]
TEXTS = marker_texts(SPECS, languages=("en", "pt"))
RATE = {"hours": 15, "minutes": 30, "hint_pct": 5}
PATH = course_path({
    "entry": {"enabled": True, "discipline": "knots", "deadline_days": 13},
    "path": {"enabled": True, "done_at": "beginner", "courses": ["knots", "kites"],
             "levels": {level: RATE for level in LEVELS}}})
UNTIL = "<day 2031-03-22>"
OUT = Term(started_at="2031-01-02T08:00:00-03:00", round=1, out_at="2031-02-02T08:00:00-03:00")


class Rooms:
    def __init__(self, invite=LINK):
        self.invite = invite

    async def list(self, scope, **which):
        return [Room(scope=scope, id="a", title=which["title"], channel=which["channel"], invite=self.invite)]


class List:
    def __init__(self):
        self.waits = []

    async def enroll(self, rec):
        self.waits.append(rec)
        return rec


class Exams:
    scope = SCOPE

    def __init__(self, *passed, counts=True):
        self.passed, self.asked = passed, []
        self.exams = self._exams if counts else None

    async def _exams(self, contact, hero):
        self.asked.append((contact, hero))
        return self.passed

    async def invitation(self, contact, exam):
        return f"\n\n<exam {contact} {exam}>"


def ports(members, entry=None, **more) -> PrivatePorts:
    return PrivatePorts(entry=entry_ports(members, **(entry or {})), texts=more.pop("texts", TEXTS),
                        labels=LABELS, **more)


async def ask(on, cert=None, text="", **more) -> "EntryPackage | None":
    given = {"scope": SCOPE, "channel": "telegram", "contact": CONTACT, "now": NOW, "language": "en", **more}
    return await entry_package(text, cert, ports=on, **given)


async def credit(on, course, level, contact=CONTACT):
    await on.entry.tokens.issue(LeagueToken(
        SCOPE, CREDIT, f"t:{HERO}:{course}:{level}", group="group-1", contact=contact, hero=HERO,
        course=course, level=level, value=40, reason=REASON_WORK, complete=True))


# ── what a message brings ────────────────────────────────────────────────────────────────────────────

TWIN = encode_certificate(hero=HERO, version=2, field=(1 << 15) | (5 << 12), day=CLOSED)
STRANGER = encode_certificate(hero=OTHER, version=2, field=5 << 12, day=CLOSED)
COURSE = encode_certificate(hero=OTHER, version=1, field=77, day=CLOSED)
WRONG = WHOLE[:-1] + ("2" if WHOLE[-1] != "2" else "3")


@pytest.mark.parametrize("text,hero", [
    (WHOLE, HERO), (f"I am in!\n{WHOLE.lower()} thanks", HERO), (f"{COURSE}\n{WHOLE}", HERO),
    (f"{WRONG} {WHOLE}", HERO), (COURSE, None), (WRONG, None), (WHOLE[:-3], None), ("hello", None), ("", None),
    (None, None), (f"{WHOLE} and {STRANGER}", None), (f"{STRANGER} and {WHOLE}", None),
], ids=["whole", "in_a_message", "after_a_course", "after_a_wrong_one", "of_a_course", "wrong", "cut", "words",
        "empty", "none", "two_heroes", "two_heroes_turned"])
def test_the_entry_certificate_of_a_message(text, hero):
    found = C.entry_certificate(text)
    assert (found and found.hero) == hero


def test_two_certificates_of_one_hero_are_the_first():
    assert C.entry_certificate(f"{TWIN} {WHOLE}").title == 1
    assert C.entry_certificate(f"{WHOLE} {TWIN}").title == 0


@pytest.mark.parametrize("text,cut", [
    (WHOLE[:11], True), (f"see {WHOLE[:14].lower()}", True), (WHOLE[:15] + "...", True), ("CERT-ABCDEF-8", True),
    ("CERT-ABCDEF-3", False), ("cert-server", False), ("CERT-ABCDEF", False), ("CERT-0021", False),
    ("CERT-002R9HX", False), (f"X{WHOLE[:11]}", False), (WHOLE, False), (WRONG, False), ("", False), (None, False),
    (f"{WHOLE[:11]}! {WHOLE}", False), (f"{WHOLE[:11]}! {hero_code(HERO)}", True),
], ids=["hero_alone", "lower", "dots", "no_digit", "no_version", "a_word", "six_letters", "short", "long",
        "inside_a_word", "whole", "wrong", "empty", "none", "cut_and_whole", "cut_and_hero"])
def test_a_certificate_that_was_cut(text, cut):
    assert C.is_cut_certificate(text) is cut


PHRASE = "  I want to join  "


@pytest.mark.parametrize("text,phrase,touch,alone", [
    ("/start liga_room-a", "", True, True), (" /START  liga_cert \n", PHRASE, True, True),
    ("/start", PHRASE, False, False), ("/start liga_", PHRASE, False, False), ("/start lamp_1", PHRASE, False, False),
    ("/start liga_a b", PHRASE, False, False), ("go /start liga_a", PHRASE, False, False),
    ("i WANT to\njoin", PHRASE, True, True), ("I want to join cert", PHRASE, True, True),
    ("I want to join lamp", PHRASE, True, False), ("Can I? I want to join", PHRASE, True, False),
    ("I want to join", "", False, False), ("", "", False, False), ("", "  ", False, False),
    ("hello", PHRASE, False, False), (None, PHRASE, False, False), (7, "", False, False),
], ids=["start", "start_untidy", "bare_start", "no_reference", "another_payload", "two_words", "not_first",
        "phrase", "with_reference", "with_a_word", "inside", "no_phrase", "empty", "blank_phrase", "other",
        "none", "number"])
def test_a_touch_of_the_link(text, phrase, touch, alone):
    assert (C.is_touch(text, phrase=phrase), C.is_touch_alone(text, phrase=phrase)) == (touch, alone)


@pytest.mark.parametrize("ref", QUEUE_SUBJECTS)
def test_the_links_of_a_room_are_touches(ref):
    config = {"private": {"tg": "example_bot"}}
    start = private_link("telegram", config, ref).rpartition("?start=")[2]
    assert C.is_touch_alone(f"/start {start}", phrase="") and C.is_touch_alone(f"I want to join {ref}", phrase=PHRASE)


# ── the welcome ──────────────────────────────────────────────────────────────────────────────────────

async def test_a_newcomer_reads_the_code_and_the_way_to_their_room():
    members = Members()
    on = ports(members, rooms=Rooms())
    text = f"Sou Ana e entrei na Liga!\n{WHOLE}\nMentor: {hero_code(OTHER)}\nCode page: ana-example"
    package = await ask(on, C.entry_certificate(text), text, sponsor_on=True)
    assert package.text == "\n".join([
        says("entry.welcome", code=package.code, deadline=UNTIL), says("rooms.invite", link=LINK)])
    assert (package.decision, package.created) == (EntryDecision.NEW, True)
    assert read_opening_code(package.code).due_on == dt.date(2031, 3, 22)
    [row] = members.rows
    assert (row.name, row.channel, row.entry_group, row.sponsor, row.github) == (
        "Ana", "telegram", "", OTHER, "ana-example")
    assert package.member.hero == HERO and on.entry.queue.items == []


async def test_the_code_of_an_entry_is_not_asked_for_twice():
    """The entry has stored it by then, so a store that goes down after that takes nothing from the welcome."""
    asked = []

    class Once(InMemoryTokenStore):
        async def issue(self, token):
            asked.append(token.kind)
            if len(asked) > 1:
                raise TimeoutError
            return await super().issue(token)

    on = ports(Members(), {"tokens": Once(max_extras=1, now=lambda: NOW)})
    package = await ask(on, certificate())
    assert package.text.startswith(says("entry.welcome", code=package.code, deadline=UNTIL)) and len(asked) == 1


async def test_an_invitation_code_waits_for_its_switch():
    members, code = Members(), make_sponsor_code(41)
    on = ports(members)
    await ask(on, certificate(), f"Mentor: {code}\nCode page: ana-example")
    assert members.heard == members.writes == []
    await ask(on, certificate(), f"Mentor: {code}", codes=SponsorCodeConfig(True, 20, 3))
    assert members.heard == [("sponsor_code", {"scope": SCOPE, "outcome": "not_found"})]


async def test_asking_again_gives_the_same():
    members = Members()
    on = ports(members, rooms=Rooms())
    first = await ask(on, certificate())
    for again in (await ask(on, certificate()), await ask(on), await ask(on, now=NOW + dt.timedelta(days=5))):
        assert (again.text, again.code) == (first.text, first.code)
        assert (again.decision, again.created) == (EntryDecision.AGAIN_SAME, False)
    assert len(await on.entry.tokens.of_contact(SCOPE, CONTACT)) == 1


async def test_the_deadline_that_is_said_is_the_one_in_the_code():
    members = Members()
    on = ports(members)
    first = await ask(on, certificate())
    later = replace(on, entry=replace(on.entry, policy=replace(POLICY, deadline_days=20)))
    assert (await ask(later)).text == first.text == says("entry.welcome", code=first.code, deadline=UNTIL)


async def test_the_youngest_have_a_welcome_of_their_own():
    waiting = List()
    on = ports(Members(), rooms=Rooms(), waiting=waiting)
    package = await ask(on, certificate(band=1))
    assert package.text == "\n".join([
        says("entry.welcome_first_band", code=package.code, deadline=UNTIL), says("entry.band_without_room")])
    assert (await ask(on)).text == package.text and waiting.waits == []


async def test_without_a_room_they_are_on_the_list():
    waiting = List()
    package = await ask(ports(Members(), rooms=Rooms(invite=""), waiting=waiting), certificate(), channel="whatsapp")
    assert package.text.endswith("\n" + says("rooms.waiting"))
    [wait] = waiting.waits
    assert (wait.hero, wait.contact, wait.channel, wait.since) == (HERO, CONTACT, "whatsapp", NOW.isoformat())


async def test_no_code_is_never_a_blank_one():
    entry = {"entry": EntryOpening("")}
    package = await ask(ports(Members(), entry, rooms=Rooms()), certificate())
    assert (package.text, package.code) == (says("rooms.invite", link=LINK), None)
    assert await ask(ports(Members(), entry), certificate()) is None


async def test_the_language_of_who_reads():
    on = ports(Members(), rooms=Rooms())
    package = await ask(on, certificate(), language="pt")
    assert package.text == "\n".join([
        says("entry.welcome", _in="pt", code=package.code, deadline=UNTIL),
        says("rooms.invite", _in="pt", link=LINK)])
    assert (await ask(on, certificate(OTHER), language="pt")).text == says("entry.other_contact", _in="pt")


# ── who gets nothing ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("before,sent,decision,key", [
    ([member(contact=FRIEND)], {"cert": certificate()}, "other_number", "entry.other_contact"),
    ([member(OTHER)], {"cert": certificate()}, "sender_has_other_hero", "entry.other_contact"),
    ([], {"cert": certificate(title=2)}, "title_needs_record", "entry.title_pending"),
    ([member()], {"cert": certificate(title=2)}, "title_unconfirmed", "entry.title_pending"),
    ([], {"cert": certificate(version=1)}, "unsupported", "entry.broken_certificate"),
    ([member(state="blocked")], {"cert": certificate()}, "unsupported", "entry.broken_certificate"),
    ([member(state="blocked")], {}, "unsupported", "entry.broken_certificate"),
], ids=["of_somebody_else", "has_another_hero", "a_title_first", "a_higher_title", "a_course", "blocked",
        "blocked_touch"])
async def test_who_is_not_recognised_gets_no_code_and_no_invitation(before, sent, decision, key):
    members, waiting = Members(*before), List()
    on = ports(members, rooms=Rooms(), waiting=waiting, path=PATH)
    package = await ask(on, request=PathRequest(), touch_alone=True, sponsor_on=True,
                        text="Mentor: no one\nCode page: ana-example", **sent)
    assert (package.decision.value, package.text) == (decision, says(key))
    assert (package.code, package.created) == (None, False) and waiting.waits == []
    assert await on.entry.tokens.of_contact(SCOPE, CONTACT) == []
    assert members.writes == [] or decision == "title_unconfirmed"      # a member, who may say who they are
    assert package.member is None or package.member.contact == CONTACT


async def test_an_email_that_was_not_confirmed():
    policy = {"policy": replace(POLICY, confirm_email=True)}
    for before, sent in ([], certificate()), ([member(state="pending_email")], None):
        package = await ask(ports(Members(*before), policy, rooms=Rooms()), sent)
        assert (package.decision, package.text) == (EntryDecision.PENDING_EMAIL, says("entry.email_needed"))
        assert package.code is None


async def test_a_touch_of_who_is_no_member():
    on = ports(Members(member(OTHER, FRIEND)), rooms=Rooms(), waiting=List())
    assert await ask(on) is None
    package = await ask(on, touch_alone=True)
    assert package == EntryPackage(says("entry.not_yet"), None, False, None, None)


async def test_a_member_the_store_gives_for_another_contact():
    class Confused(Members):
        async def by_contact(self, scope, contact):
            return self.rows[0]

    on = ports(Confused(member(contact=FRIEND)), rooms=Rooms())
    package = await ask(on)
    assert (package.text, package.code, package.member) == (says("entry.other_contact"), None, None)
    with pytest.raises(LeagueDataError):
        await ask(ports(Confused(member(scope="scope-2")), rooms=Rooms()))


async def test_nothing_of_another_company_is_reached():
    members = Members(member(scope="scope-2"), member(OTHER, FRIEND, scope="scope-2"))
    on = ports(members, rooms=Rooms())
    assert await ask(on) is None
    assert (await ask(on, certificate())).created
    with pytest.raises(LeagueDataError, match="scope_of_another"):
        await ask(ports(members, {"term": TermPort("scope-2", members)}))
    exams = Exams()
    exams.scope = "scope-2"
    with pytest.raises(LeagueDataError, match="scope_of_another"):
        await ask(ports(members, exams=exams))
    for change, word in ({"scope": ""}, "scope"), ({"contact": ""}, "contact"), ({"now": NOW.replace(tzinfo=None)}, "zone"):
        with pytest.raises(LeagueDataError, match=f"{word}_required"):
            await ask(on, **change)


# ── the deadline ─────────────────────────────────────────────────────────────────────────────────────

async def test_who_is_out_reads_the_way_back_and_takes_it():
    members = Members()
    on = ports(members, {"term": TermPort(SCOPE, members)}, path=PATH, rooms=Rooms())
    first = await ask(on, certificate())
    members.terms[(SCOPE, HERO)] = OUT
    for sent in ({}, {"request": PathRequest()}, {"off_path": True}):
        out = await ask(on, **sent)
        assert (out.text, out.code, out.member) == (says("term.out"), None, members.rows[0])
    back = await ask(on, certificate())
    assert back.code not in (None, first.code) and (await ask(on)).code == back.code
    assert read_opening_code(back.code).due_on == dt.date(2031, 3, 25)       # 13 days after they came back
    step = await ask(on, request=PathRequest("knots", "beginner"))
    assert step.code == back.code
    await credit(on, "knots", "beginner")
    junior = await ask(on, request=PathRequest())
    [row] = [t for t in await on.entry.tokens.of_contact(SCOPE, CONTACT) if t.level == "junior"]
    assert row.event_key == f"trilha|{HERO}|knots|junior|v2" and junior.code


# ── the step of the path ─────────────────────────────────────────────────────────────────────────────

async def names(course):
    return {"knots": "First knots"}.get(course, "")


async def on_the_path(*done, passed=(), **more):
    members = Members(member())
    on = ports(members, path=PATH, rooms=Rooms(), **more)
    for course, level in done:
        await credit(on, course, level)
    return on, members


async def test_a_step_that_is_open_gives_its_code():
    on, members = await on_the_path(("knots", "beginner"), course_name=names)
    package = await ask(on, request=PathRequest())
    assert package.text == says("path.code", level="<level junior>", course="First knots",
                                deadline="<day 2031-03-25>", code=package.code)
    assert read_opening_code(package.code).level == "junior" and package.decision is EntryDecision.AGAIN_SAME
    assert package.member == members.rows[0] and not package.created
    assert members.heard == [("path_step", {"scope": SCOPE, "state": "code", "level": "junior"})]
    on = replace(on, exams=Exams())         # it is no first level: no exam is offered under it
    again = await ask(on, request=PathRequest("knots", "junior"), now=NOW + dt.timedelta(days=1))
    assert again.text == package.text


async def test_the_step_of_the_entry_is_the_whole_package():
    on, members = await on_the_path(exams=Exams())
    package = await ask(on, request=PathRequest())
    assert package.text == (await ask(on)).text and members.heard == []
    assert package.text.startswith(says("entry.welcome", code=package.code, deadline=UNTIL))


async def test_a_step_that_waits_says_for_what():
    on, members = await on_the_path(course_name=names)
    junior = await ask(on, request=PathRequest("knots", "junior"))
    assert (junior.text, junior.code) == (says(
        "path.needs_delivery", level="<level junior>", course="First knots", previous="<level beginner>"), None)
    kites = await ask(on, request=PathRequest("kites"))
    assert (kites.text, kites.code) == (says("path.needs_certificate", next="kites", course="First knots"), None)
    assert [fields for _event, fields in members.heard] == [
        {"scope": SCOPE, "state": "needs_delivery", "level": "junior"},
        {"scope": SCOPE, "state": "needs_certificate", "level": ""}]
    assert await on.entry.tokens.of_contact(SCOPE, CONTACT) == []


async def test_the_end_of_the_path():
    on, _members = await on_the_path(*[(c, level) for c in PATH.courses for level in LEVELS])
    assert (await ask(on, request=PathRequest())).text == says("path.needs_certificate", next="kites", course="knots")
    on = replace(on, exams=Exams("knots", "kites"))
    package = await ask(on, request=PathRequest("kites"))
    assert (package.text, package.code) == (says("path.all_done"), None)
    package = await ask(on, request=PathRequest())
    assert package.text == says("path.all_done") + f"\n\n<exam {CONTACT} _exit>"


async def test_a_course_an_exam_opened_offers_its_own():
    exams = Exams("knots")
    on, _members = await on_the_path(exams=exams)
    package = await ask(on, request=PathRequest("kites"))
    assert package.text == says("path.code", level="<level beginner>", course="kites", deadline="<day 2031-03-25>",
                                code=package.code) + f"\n\n<exam {CONTACT} kites>"
    assert exams.asked == [(CONTACT, HERO)]
    assert (await ask(on, request=PathRequest())).text == package.text + f"\n\n<exam {CONTACT} _exit>"
    on, _members = await on_the_path(exams=Exams("knots", counts=False))        # exams that open nothing
    assert (await ask(on, request=PathRequest("kites"))).code is None


async def test_a_course_that_is_not_on_the_path():
    on, members = await on_the_path()
    package = await ask(on, off_path=True, request=PathRequest())
    assert (package.text, package.code) == (says("path.course_outside"), None)
    assert members.heard == [("path_step", {"scope": SCOPE, "state": "off_path", "level": ""})]
    assert await on.entry.tokens.of_contact(SCOPE, CONTACT) == []


async def test_a_request_where_there_is_no_path_is_a_touch():
    on = ports(Members(member()), rooms=Rooms())
    assert (await ask(on, request=PathRequest())).text == (await ask(on)).text


@pytest.mark.parametrize("own_texts", ["up", "down"])
async def test_a_step_that_fails_can_be_asked_for_again(own_texts):
    class Down:
        async def of_hero(self, scope, hero):
            raise ConnectionError("secret-address")

    class Own:
        async def read(self, scope, key, language):
            if own_texts == "down":
                raise TimeoutError
            return "Later, please" if key == "path.try_again" else None

    members = Members(member())
    on = ports(members, {"tokens": Down()}, path=PATH, texts=marker_texts(SPECS, own=Own()))
    package, text = await ask(on, request=PathRequest()), "Later, please" if own_texts == "up" else says("path.try_again")
    assert (package.text, package.code, package.decision) == (text, None, EntryDecision.AGAIN_SAME)
    assert members.heard == [("path_failed", {"scope": SCOPE, "by": "request", "error": "ConnectionError"})]
    quiet = replace(on, entry=replace(on.entry, events=None))
    assert (await ask(quiet, request=PathRequest())).text == text


async def test_a_reply_that_fails_after_the_code_has_no_code():
    async def broken(course):
        raise ConnectionError

    on, _members = await on_the_path(("knots", "beginner"), course_name=broken)
    package = await ask(on, request=PathRequest())
    assert (package.text, package.code) == (says("path.try_again"), None)


# ── private, and nowhere else ────────────────────────────────────────────────────────────────────────

async def test_no_answer_with_a_code_is_a_text_for_a_room():
    on, members = await on_the_path(("knots", "beginner"))
    for package in (await ask(on), await ask(on, request=PathRequest())):
        assert package.code in package.text
        with pytest.raises(RoomTextRefused):
            room_text(package.text)
        assert package.code not in repr(package) + repr(members.heard) + repr(on)
        assert CONTACT not in repr(package) + repr(members.heard)
    assert {spec.audience for spec in SPECS} == {"private"}


def test_the_texts_it_asks_for():
    own = {spec.key: (spec.fields, spec.editable) for spec in C.TEXTS}
    assert own == {
        "entry.welcome": (("code", "deadline"), True), "entry.welcome_first_band": (("code", "deadline"), True),
        "entry.other_contact": ((), True), "entry.broken_certificate": ((), True), "entry.not_yet": ((), False),
        "entry.email_needed": ((), False), "path.needs_delivery": (("level", "course", "previous"), False),
        "path.course_outside": ((), False), "path.all_done": ((), False),
        "path.code": (("level", "course", "deadline", "code"), False), "path.try_again": ((), False),
        "path.needs_certificate": (("next", "course"), False), "term.out": ((), True),
        "entry.title_pending": ((), True)}


@pytest.mark.parametrize("specs", [C.TEXTS, rooms.TEXTS], ids=["no_room_texts", "no_texts"])
def test_a_text_that_is_missing_stops_the_start(specs):
    with pytest.raises(PackRefused):
        ports(Members(), texts=marker_texts(specs))


async def test_what_was_answered_does_not_change():
    on = ports(Members())
    for value, name in ((await ask(on, certificate()), "text"), (on, "path")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, name, None)
    assert " at 0x" not in repr(replace(on, rooms=Rooms(), waiting=List(), course_name=names, exams=Exams()))
