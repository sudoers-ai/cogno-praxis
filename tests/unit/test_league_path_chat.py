"""``league.path_chat``: the block a reply gains when a level or a course opens, what a room may read of it,
and who a code is sent to. Every hero, contact, course and number is invented."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import date

import pytest

from cogno_praxis.league import path_chat as C
from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.keys import read_opening_code
from cogno_praxis.league.path import CODE, PathStep, PathWords, course_path
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import FINAL_EXAM, STATE_BLOCKED, Term
from cogno_praxis.league.texts import PackRefused, room_text
from cogno_praxis.league.tokens import CREDIT, OPENING, REASON_WORK, InMemoryTokenStore, LeagueToken
from tests.unit._league_documents import Heard
from tests.unit._league_doubles import (
    CONTACT,
    HERO,
    OTHER_SCOPE,
    SCOPE,
    Clock,
    Outbox,
    People,
    Purse,
    member,
)
from tests.unit._league_marker import marker_texts, says

LEVELS = ("beginner", "junior", "mid", "senior")
CONFIG = {
    "private": {"wa": "+1 555 0100", "tg": "@example_bot"},
    "entry": {"enabled": True, "discipline": "first_knots", "level": "beginner", "hours": 12,
              "deadline_days": 11},
    "path": {"enabled": True, "done_at": "beginner", "courses": ["kites", "sundials", "deep_wells"],
             "levels": {level: {"hours": 12 + n, "minutes": 30, "hint_pct": 0}
                        for n, level in enumerate(LEVELS)}}}
#: «Shadows» has no word of the id ``sundials``: a phrase with it does not say which course it asks for.
NAMES = {"kites": "Kites", "sundials": "Shadows", "deep_wells": "Deep wells"}
WORDS = PathWords(levels={level: level for level in LEVELS}, heads=("ask",), joins=("course", "level"))
TODAY = date(2031, 3, 9)
TEXTS = marker_texts([*C.TEXTS])


async def course_name(course: str) -> str:
    return NAMES[course]


def a_chat(**more) -> C.PathChat:
    return C.PathChat(**{
        "scope": SCOPE, "path": course_path(CONFIG), "config": CONFIG, "channel": "whatsapp",
        "course_name": course_name, "texts": TEXTS, "language": "en", "words": WORDS,
        "asks_code": lambda phrase: "path.ask" in phrase, **more})


def a_store() -> InMemoryTokenStore:
    return InMemoryTokenStore(max_extras=1, now=Clock())


async def done(store, course="kites", *levels, hero=HERO, complete=True):
    for level in levels or ("beginner",):
        await store.issue(LeagueToken(
            SCOPE, CREDIT, f"t:{hero}:{course}:{level}:45", group="room-a", contact=CONTACT, hero=hero,
            course=course, level=level, value=45, reason=REASON_WORK, complete=complete))


async def after_level(chat, store, *, private=False, **more):
    return await C.level_opened(chat, **{"course": "kites", "finished": "beginner", "private": private,
                                         "tokens": store, "hero": HERO, "contact": CONTACT, "today": TODAY,
                                         **more})


async def after_certificate(chat, store, *, private=False, members=None, economy=None, **more):
    return await C.course_opened(chat, **{
        "course": "kites", "hero": HERO, "private": private, "tokens": store, "contact": CONTACT,
        "members": members or People(member()), "economy": economy, "today": TODAY, **more})


async def openings(store, contact=CONTACT):
    return [row for row in await store.of_contact(SCOPE, contact) if row.kind == OPENING]


def the_code(text: str) -> str:
    """The one opening code in a text."""
    (code,) = [word.rstrip(">") for word in text.replace("code=", " ").split() if word.startswith("OS-")]
    return code


# ── a level ──────────────────────────────────────────────────────────────────────────────────────────

async def test_in_private_the_next_level_comes_with_its_code():
    store, heard = a_store(), Heard()
    await done(store)
    text = await after_level(a_chat(events=heard), store, private=True)
    code = the_code(text)
    assert text == says("path.code", level="<level junior>", course="Kites", deadline="<day 2031-03-20>",
                        code=code)
    read = read_opening_code(code)
    assert (read.email_token, read.level, read.hours, read.due_on) == (HERO, "junior", 13, date(2031, 3, 20))
    assert heard == [("path_opened", {"scope": SCOPE, "by": "delivery", "where": "private",
                                      "level": "junior"})]
    assert await after_level(a_chat(), store, private=True) == text           # the same one, every time


async def test_a_room_reads_how_to_ask_and_never_the_code():
    store = a_store()
    await done(store)
    text = await after_level(a_chat(), store)
    link = ("https://wa.me/15550100?text=%3Cpath.ask%20course%3DKites%20level%3D%3Clevel%20junior%3E%3E")
    assert text == says("path.level_open", level="<level junior>", course="Kites", link=link)
    assert await openings(store) == [] and room_text(text) == text


async def test_a_name_that_would_ask_for_something_else_gives_place_to_the_id():
    store = a_store()
    await done(store, "sundials")
    text = await after_level(a_chat(), store, course="sundials")
    assert "course=Shadows" in text and "text=%3Cpath.ask%20course%3Dsundials%20" in text
    text = await after_level(a_chat(channel="telegram"), store, course="sundials")
    assert text == says("path.level_open_no_link", level="<level junior>", course="sundials")


async def test_a_phrase_the_private_chat_would_not_take_as_a_request_is_not_written():
    store, asked = a_store(), []
    await done(store)

    def never(phrase):
        asked.append(phrase)
        return False
    assert "text=%3Cpath.ask%20course%3Dkites%20" in await after_level(a_chat(asks_code=never), store)
    assert asked == [says("path.ask", course="Kites", level="<level junior>")]


@pytest.mark.parametrize("without", [
    {"channel": "telegram"}, {"channel": "webchat"}, {"config": {}}, {"config": {"private": {"wa": ""}}},
], ids=["telegram", "webchat", "no_config", "no_number"])
async def test_without_a_link_that_can_ask_for_it_the_room_says_what_to_write(without):
    store = a_store()
    await done(store)
    assert await after_level(a_chat(**without), store) == says(
        "path.level_open_no_link", level="<level junior>", course="Kites")


@pytest.mark.parametrize("why", ["not_whole", "no_credit", "of_another", "off_the_path", "last_level"])
async def test_nothing_is_said_of_a_level_that_did_not_open(why):
    store, more = a_store(), {}
    if why == "not_whole":
        await done(store, complete=False)
    if why == "of_another":
        await done(store, hero=HERO + 1)
    if why == "off_the_path":
        await done(store, "lanterns")
        more = {"course": "lanterns"}
    if why == "last_level":
        await done(store, "kites", *LEVELS)
        more = {"finished": "senior"}
    heard = Heard()
    assert await after_level(a_chat(events=heard), store, private=True, **more) == ""
    assert heard == [] and await openings(store) == []


async def test_a_reply_gains_the_block_only_for_the_level_it_finished():
    store, chat = a_store(), a_chat(channel="telegram")
    await done(store)
    where = {"course": "kites", "tokens": store, "hero": HERO, "contact": CONTACT, "today": TODAY,
             "private": False}
    whole = {**where, "level": "beginner", "complete": ("beginner",)}
    said = says("path.level_open_no_link", level="<level junior>", course="Kites")
    assert await C.with_level_opened("Codes", chat, **whole) == f"Codes\n\n{said}"
    assert await C.with_level_opened("Codes", chat, **{**whole, "level": "junior"}) == "Codes"
    assert await C.with_level_opened("Codes", None, **whole) == "Codes"
    assert await C.with_level_opened("Codes", chat, **{**whole, "course": "lanterns"}) == "Codes"


# ── the code sent in private ─────────────────────────────────────────────────────────────────────────

async def test_the_code_goes_to_who_spoke_and_the_room_is_told_it_arrived():
    store, outbox, heard = a_store(), Outbox(), Heard()
    await done(store)
    text = await after_level(a_chat(sender=outbox, events=heard), store)
    assert text == says("path.sent_in_private", level="<level junior>", course="Kites")
    ((scope, contact, sent),) = outbox.sent
    (row,) = await openings(store)
    assert (scope, contact) == (SCOPE, CONTACT) and read_opening_code(the_code(sent)).number == row.number
    assert heard[0] == ("path_private", {"scope": SCOPE, "delivery": "delivered"})


@pytest.mark.parametrize("answer", [Delivery.REFUSED, Delivery.UNSURE, True, None, RuntimeError(CONTACT)],
                         ids=["refused", "unsure", "a_bool", "nothing", "raises"])
async def test_a_code_not_known_to_have_arrived_is_sent_once_and_the_room_says_how_to_ask(answer):
    store, outbox, heard = a_store(), Outbox(answer), Heard()
    await done(store)
    text = await after_level(a_chat(sender=outbox, events=heard), store)
    assert text.startswith("<path.level_open ") and "OS-" not in text
    assert len(outbox.sent) == 1
    word = "refused" if answer is Delivery.REFUSED else "unsure"
    assert heard.of("path_private") == [{"scope": SCOPE, "delivery": word}]


async def test_the_opening_is_stored_before_the_code_is_sent():
    store, seen = a_store(), []
    await done(store)

    class Looks(Outbox):
        async def to_contact(self, scope, contact, text):
            seen.append(len(await openings(store)))
            return await super().to_contact(scope, contact, text)
    await after_level(a_chat(sender=Looks()), store)
    assert seen == [1]


async def test_in_a_private_chat_nothing_is_sent_apart():
    store, outbox = a_store(), Outbox()
    await done(store)
    assert "OS-" in await after_level(a_chat(sender=outbox), store, private=True)
    assert outbox.sent == []


# ── a course ─────────────────────────────────────────────────────────────────────────────────────────

async def test_the_certificate_of_the_holder_opens_the_next_course():
    store, heard = a_store(), Heard()
    await done(store)
    text = await after_certificate(a_chat(events=heard), store, private=True)
    assert text == says("path.code", level="<level beginner>", course="Shadows", deadline="<day 2031-03-20>",
                        code=the_code(text))
    (row,) = await openings(store)
    assert (row.course, row.level) == ("sundials", "beginner")
    assert row.event_key == f"trilha|{HERO}|sundials|beginner"
    assert heard == [("path_opened", {"scope": SCOPE, "by": "certificate", "where": "private",
                                      "level": "beginner"})]
    assert await after_certificate(a_chat(), store, private=True) == text and len(await openings(store)) == 1


async def test_a_room_is_told_which_course_opened():
    store, heard = a_store(), Heard()
    await done(store)
    text = await after_certificate(a_chat(events=heard), store)
    assert heard == [("path_opened", {"scope": SCOPE, "by": "certificate", "where": "room",
                                      "level": "beginner"})]
    assert text.startswith("<path.course_open course=Shadows link=https://wa.me/15550100?text=")
    assert "OS-" not in text and len(await openings(store)) == 1
    assert await after_certificate(a_chat(channel="telegram"), store) == says(
        "path.course_open_no_link", course="sundials")
    outbox = Outbox()
    assert await after_certificate(a_chat(sender=outbox), store) == says(
        "path.sent_in_private", level="<level beginner>", course="Shadows")
    assert "OS-" in outbox.texts[0]


@pytest.mark.parametrize("who", ["nobody", "another_hero", "not_active", "another_company", "no_record"])
async def test_a_certificate_that_is_not_of_the_active_member_who_pasted_it_opens_nothing(who):
    store, heard = a_store(), Heard()
    await done(store)
    await done(store, hero=HERO + 1)

    class Wrong(People):
        async def by_contact(self, scope, contact):
            return member(scope=OTHER_SCOPE)
    members = {"nobody": People(member(contact="contact-rui")), "another_hero": People(member(HERO + 1)),
               "not_active": People(member(state=STATE_BLOCKED)), "another_company": Wrong(),
               "no_record": People()}[who]
    assert await after_certificate(a_chat(events=heard), store, private=True, members=members) == ""
    assert await C.course_opened(a_chat(), course="kites", hero=HERO, private=True, members=None,
                                 economy=None, tokens=store, contact=CONTACT, today=TODAY) == ""
    assert await openings(store) == [] and heard == []


async def test_a_course_that_is_not_finished_or_has_none_after_it_opens_nothing():
    store = a_store()
    assert await after_certificate(a_chat(), store, private=True) == ""
    await done(store, "deep_wells")
    assert await after_certificate(a_chat(), store, private=True, course="deep_wells") == ""
    assert await after_certificate(a_chat(), store, private=True, course="lanterns") == ""
    assert await openings(store) == []


async def test_who_owes_waits_and_a_book_that_cannot_be_read_opens_nothing():
    store, purse, heard = a_store(), Purse(), Heard()
    await done(store)
    await purse.owes(HERO, 30)
    assert await after_certificate(a_chat(), store, private=True, economy=purse) == ""
    purse.broken = ConnectionError("no route")
    text = await after_certificate(a_chat(events=heard), store, private=True, economy=purse)
    assert text == says("path.try_again") and await openings(store) == []
    assert heard == [("debt_unreadable", {"scope": SCOPE, "error": "ConnectionError"})]
    assert "OS-" in await after_certificate(a_chat(), store, private=True, economy=Purse())


async def test_the_last_course_offers_the_last_exam_in_private_alone():
    store, asked = a_store(), []
    await done(store, "deep_wells")

    async def invites(contact, exam):
        asked.append((contact, exam))
        return "<offer>"
    chat = a_chat(invites=invites)
    assert await after_certificate(chat, store, private=True, course="deep_wells") == "<offer>"
    assert await after_certificate(chat, store, course="deep_wells") == ""
    assert asked == [(CONTACT, FINAL_EXAM)]


async def test_the_exam_of_a_course_is_offered_under_its_first_code_only():
    store, asked = a_store(), []
    await done(store)

    async def invites(contact, exam):
        asked.append(exam)
        return f"<offer {exam}>"
    chat = a_chat(invites=invites)
    assert (await after_certificate(chat, store, private=True)).endswith(">\n\n<offer sundials>")
    assert (await after_level(chat, store, private=True)).endswith("OS-" + the_code(
        await after_level(a_chat(), store, private=True))[3:] + " course=Kites deadline=<day 2031-03-20>"
        " level=<level junior>>")
    assert asked == ["sundials"]


# ── the deadline ─────────────────────────────────────────────────────────────────────────────────────

async def test_who_is_out_reads_the_way_back_and_the_room_reads_nothing():
    out = Term(round=1, out_at="2031-03-01T09:00:00+00:00")
    store, people = a_store(), People(member(), terms={HERO: out})
    await done(store)
    chat = a_chat(term=TermPort(SCOPE, people), sender=Outbox())
    for after in (after_level, after_certificate):
        assert await after(chat, store, private=True) == says("term.out")
        assert await after(chat, store) == ""
    assert chat.sender.sent == [] and await openings(store) == []


async def test_a_new_round_has_its_own_codes():
    store = a_store()
    await done(store)
    first = the_code(await after_level(a_chat(), store, private=True))
    chat = a_chat(term=TermPort(SCOPE, People(member(), terms={HERO: Term(round=2)})))
    assert the_code(await after_level(chat, store, private=True)) != first
    assert the_code(await after_certificate(chat, store, private=True))
    assert sorted((row.course, row.event_key.rpartition("|")[2]) for row in await openings(store)) == [
        ("kites", "junior"), ("kites", "v2"), ("sundials", "v2")]


# ── what fails ───────────────────────────────────────────────────────────────────────────────────────

class Down:
    def __getattr__(self, name):
        async def fails(*args, **more):
            raise ConnectionError(f"no route for {CONTACT}")
        return fails


@pytest.mark.parametrize("private", [True, False], ids=["private", "room"])
async def test_what_fails_is_try_again_and_is_told_by_its_class(private):
    heard = Heard()
    chat = a_chat(events=heard)
    assert await after_level(chat, Down(), private=private) == says("path.try_again")
    assert await after_certificate(chat, Down(), private=private) == says("path.try_again")
    assert heard == [("path_failed", {"scope": SCOPE, "by": by, "error": "ConnectionError"})
                     for by in ("delivery", "certificate")]


async def test_a_deadline_that_cannot_be_read_gives_no_code():
    store = a_store()
    await done(store)
    chat = a_chat(term=TermPort(SCOPE, People(member(), broken=("term_of",))))
    assert await after_level(chat, store, private=True) == says("path.try_again")
    assert await openings(store) == []


class Own:
    """A company's own wordings, or a store of them that is down."""

    def __init__(self, texts):
        self.texts = texts

    async def read(self, scope, key, language):
        if self.texts is None:
            raise ConnectionError("no route")
        return self.texts.get(key)


async def test_a_company_has_its_own_words_and_the_packages_when_they_cannot_be_read():
    store = a_store()
    await done(store)
    own = marker_texts([*C.TEXTS], own=Own({"path.level_open_no_link": "{course}: {level} is open"}))
    assert await after_level(a_chat(texts=own, channel="telegram"), store) == "Kites: <level junior> is open"
    down = marker_texts([*C.TEXTS], own=Own(None))
    assert await after_level(a_chat(texts=down), store) == says("path.try_again")


# ── how it is built ──────────────────────────────────────────────────────────────────────────────────

def test_a_chat_belongs_to_one_company_and_has_every_text():
    with pytest.raises(ValueError):
        a_chat(scope=" ")
    with pytest.raises(ValueError):
        a_chat(term=TermPort(OTHER_SCOPE, People()))
    with pytest.raises(PackRefused):
        a_chat(texts=marker_texts([*C.TEXTS[1:]]))


async def test_the_code_of_a_step_that_is_not_open_is_not_made():
    step = PathStep(CODE, course="kites", level="junior")
    where = {"tokens": a_store(), "hero": HERO, "contact": CONTACT, "today": TODAY}
    assert "OS-" in await C.code_block(a_chat(), step, **where)
    with pytest.raises(ValueError):
        await C.code_block(a_chat(), replace(step, state="done"), **where)


async def test_a_code_is_of_the_first_round_when_nobody_says_which():
    step, store = PathStep(CODE, course="kites", level="junior"), a_store()
    where = {"hero": HERO, "contact": CONTACT, "today": TODAY}
    first = await C.code_block(a_chat(), step, tokens=store, **where)
    assert await C.code_block(a_chat(), step, tokens=store, round=1, **where) == first
    assert await C.code_block(a_chat(), step, tokens=store, round=2, **where) != first


def test_what_it_keeps_of_a_message_does_not_show_and_does_not_change():
    chat = a_chat(sender=Outbox())
    assert repr(chat) == f"PathChat(scope={SCOPE!r}, path={chat.path!r}, channel='whatsapp', language='en')"
    with pytest.raises(FrozenInstanceError):
        chat.scope = OTHER_SCOPE


def test_a_company_words_two_of_these_texts_itself():
    assert {spec.key for spec in C.TEXTS if spec.editable} == {"path.sent_in_private", "term.out"}
