"""``league.rooms``: who reads the invitation of a room, who waits for one, and who is told neither. Every
room, link and company here is invented."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from cogno_praxis.league import rooms as R
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.memory import InMemoryPeople, InMemoryWaitingListStore
from cogno_praxis.league.records import Member, Room, Waiting
from cogno_praxis.league.texts import RoomTextRefused, room_text
from tests.unit._league_marker import marker_texts, says

NOW = dt.datetime(2031, 3, 9, 15, 0, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
MEMBER = Member(scope="one", hero=90417, contact="contact-1", title=2, age_band=4, state="active")
LINK = "https://t.me/+lamp-room"
TEXTS = marker_texts(R.TEXTS, languages=("en", "pt"))


class Rooms:
    def __init__(self, *rooms):
        self.rooms, self.asked = rooms, []

    async def list(self, scope, **which):
        self.asked.append((scope, which))
        return list(self.rooms)


class List:
    def __init__(self, broken=False):
        self.waits, self.broken = [], broken

    async def enroll(self, rec):
        if self.broken:
            raise ConnectionError
        self.waits.append(rec)
        return rec


def room(id, invite="", scope="one"):
    return Room(scope=scope, id=id, title=2, channel="telegram", invite=invite, state="aberta")


async def line(member=MEMBER, rooms=None, waiting=None, **more):
    given = {"channel": "telegram", "now": NOW, "no_room_bands": {1, 2}, "texts": TEXTS, "language": "en", **more}
    return await R.room_line(member, rooms=rooms, waiting=waiting, **given)


async def test_the_first_room_with_an_invitation_is_the_one():
    rooms, waiting = Rooms(room("a"), room("b", LINK), room("c", LINK + "-2")), List()
    assert await line(rooms=rooms, waiting=waiting) == says("rooms.invite", link=LINK)
    assert rooms.asked == [("one", {"title": 2, "channel": "telegram", "state": "aberta"})]
    assert waiting.waits == []
    assert await line(rooms=rooms, language="pt") == says("rooms.invite", _in="pt", link=LINK)


@pytest.mark.parametrize("rooms", [None, Rooms(), Rooms(room("a")), Rooms(room("a", LINK, scope="two"))],
                         ids=["no_store", "no_room", "no_invitation", "another_company"])
async def test_without_a_room_they_wait_for_one(rooms):
    waiting = List()
    assert await line(rooms=rooms, waiting=waiting) == says("rooms.waiting")
    assert waiting.waits == [Waiting(scope="one", hero=90417, contact="contact-1", title=2, channel="telegram",
                                     state="esperando", since=NOW.isoformat())]
    assert await line(rooms=rooms) == ""        # and with no list, nobody is promised a place on it


async def test_who_was_told_or_went_up_is_on_the_list_that_they_read_they_are_on():
    people = InMemoryPeople()
    await people.register("one", "contact-1", "Ana")
    waiting, rooms = InMemoryWaitingListStore(people), Rooms()
    later = NOW + dt.timedelta(days=2)

    async def on_the_list(title):
        return [(wait.hero, wait.since) for wait in await waiting.waiting("one", title, "telegram")]
    assert await line(rooms=rooms, waiting=waiting) == says("rooms.waiting")
    await waiting.mark_told("one", 90417, 2, "telegram", room="a", at=NOW.isoformat())
    assert await on_the_list(2) == []
    # The room they were told about is full by now, so they wait for the next one.
    assert await line(rooms=rooms, waiting=waiting, now=later) == says("rooms.waiting")
    assert await on_the_list(2) == [(90417, later.isoformat())]
    up = replace(MEMBER, title=3)
    assert await line(up, rooms=rooms, waiting=waiting, now=later) == says("rooms.waiting")
    assert await on_the_list(2) == [] and await on_the_list(3) == [(90417, later.isoformat())]


@pytest.mark.parametrize("kept", [{"state": "avisado"}, {"state": "entrou"}, {"title": 1}],
                         ids=["told", "joined", "another_title"])
async def test_a_store_that_kept_another_wait_promises_nothing(kept):
    class Keeps(List):
        async def enroll(self, rec):
            return replace(rec, **kept)
    with pytest.raises(LeagueDataError, match="not_on_the_list"):
        await line(waiting=Keeps())


async def test_a_list_that_fails_promises_nothing():
    with pytest.raises(ConnectionError):
        await line(waiting=List(broken=True))


@pytest.mark.parametrize("band", [1, 2])
async def test_a_band_without_a_room_reads_no_invitation_and_does_not_wait(band):
    rooms, waiting = Rooms(room("a", LINK)), List()
    assert await line(replace(MEMBER, age_band=band), rooms, waiting) == says("entry.band_without_room")
    assert rooms.asked == waiting.waits == []


def test_which_bands_have_no_room():
    assert R.band_without_room(replace(MEMBER, age_band=1), {1}) is True
    assert R.band_without_room(MEMBER, {1}) is False


@pytest.mark.parametrize("change,more,word", [
    ({"scope": ""}, {}, "scope_required"), ({}, {"now": NOW.replace(tzinfo=None)}, "zone_required"),
])
async def test_a_company_and_a_zone_are_required(change, more, word):
    rooms, waiting = Rooms(room("a", LINK)), List()
    with pytest.raises(LeagueDataError, match=word):
        await line(replace(MEMBER, **change), rooms, waiting, **more)
    assert rooms.asked == waiting.waits == []


def test_the_texts_it_asks_for():
    assert {spec.key: (spec.audience, spec.fields, spec.editable) for spec in R.TEXTS} == {
        "rooms.invite": ("private", ("link",), True), "rooms.waiting": ("private", (), True),
        "entry.band_without_room": ("private", (), True)}


async def test_an_invitation_is_never_a_text_for_a_room():
    with pytest.raises(RoomTextRefused):
        room_text(await line(rooms=Rooms(room("a", LINK))))
