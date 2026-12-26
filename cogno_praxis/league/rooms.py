"""The line a member reads about the room of their title: the way in, the waiting list, or neither.

:func:`room_line` is the one place that hands out the invitation of a room, and it answers for ONE person, in
private::

    line = await room_line(member, channel="telegram", now=now, no_room_bands={1}, rooms=rooms,
                           waiting=waiting, texts=texts, language="en")

* An age band without a room never sees an invitation, and is on no list.
* Somebody waits only when there is a list to be on. Without one the line is ``""``: nobody is told that they
  will hear from a list that does not exist.
* Whoever was told about a room and did not find it open any more waits for the next one, and whoever went up
  waits for a room of the title they have now
  (:meth:`~cogno_praxis.league.stores.WaitingListStore.enroll`).
* An open room without an invitation is no room yet.

What it says is the application's (:data:`TEXTS`).
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.records import ROOM_OPEN, WAIT_OPEN, Member, Waiting
from cogno_praxis.league.sponsor_codes import _place_and_time
from cogno_praxis.league.stores import RoomsStore, WaitingListStore
from cogno_praxis.league.texts import Texts, TextSpec, shared

__all__ = ["TEXTS", "band_without_room", "room_line"]

#: The texts this module asks for.
TEXTS = (
    TextSpec("rooms.invite", "private", ("link",), editable=True),
    TextSpec("rooms.waiting", "private", editable=True),
    *shared("entry.band_without_room"),
)


def band_without_room(member: Member, no_room_bands: "Collection[int]") -> bool:
    """Whether the member's age band is one of those that have no room."""
    return member.age_band in no_room_bands


async def room_line(member: Member, *, channel: str, now: datetime, no_room_bands: "Collection[int]",
                    rooms: "Optional[RoomsStore]", waiting: "Optional[WaitingListStore]", texts: Texts,
                    language: str) -> str:
    """What to tell ``member`` about a room of their title on ``channel``, or ``""`` for nothing.

    The first open room with an invitation is theirs to join. When there is none, they are put on the waiting
    list and told so. ``rooms`` or ``waiting`` is ``None`` in a league that has none. An error of a store is
    raised, and so is a store that answers a wait that is over or of another title: nobody is told that they
    are on a list they are not on."""
    _place_and_time(member.scope, now)
    if band_without_room(member, no_room_bands):
        return await texts.render(member.scope, "entry.band_without_room", language)
    if rooms is not None:
        for room in await rooms.list(member.scope, title=member.title, channel=channel, state=ROOM_OPEN):
            if room.invite and room.scope == member.scope:
                return await texts.render(member.scope, "rooms.invite", language, link=room.invite)
    if waiting is None:
        return ""
    wait = await waiting.enroll(Waiting(
        scope=member.scope, hero=member.hero, contact=member.contact, title=member.title, channel=channel,
        state=WAIT_OPEN, since=now.isoformat()))
    if (wait.state, wait.title) != (WAIT_OPEN, member.title):
        raise LeagueDataError("not_on_the_list")
    return await texts.render(member.scope, "rooms.waiting", language)
