"""The waiting list of a room: who waits is told when it opens, a few at a time, and the team is told when
enough people wait for one that is still to be opened.

A member whose room is not open yet gets on the list with :func:`enroll`. The application calls
:meth:`WaitingListWorker.release` when a room opens, :meth:`~WaitingListWorker.release_due` every few minutes
and :meth:`~WaitingListWorker.tell_owners` now and then, for each company::

    from cogno_praxis.league.workers.waiting_list import WaitingListWorker, WaitingRules

    rules = WaitingRules(at_once=2, max_refusals=4, pause_s=(8.0, 16.0),
                         team_gap=timedelta(days=2), hours=(9, 18), grace_s=480)
    worker = WaitingListWorker(waits=waits, rooms=rooms, members=members, config=config, ledger=ledger,
                               sender=sender, texts=texts, language="en", now=now, rules=rules)
    await worker.release_due("scope-1")

**Who is told.** An active member whose age band may have a room, the first to arrive first, and no more than
there are free places. Whoever is not told keeps the place they have.

**How many.** The company's limits decide (:func:`~cogno_praxis.league.entry.policy_from_mapping`): the pause,
the sends of the day and the time between two. Over them, one call tries ``at_once`` people and waits a random
part of ``pause_s`` between two tries. A ledger that does not answer, or answers something that cannot be
read, tells nobody.

**One message to one person about one room.** It is booked before it is sent. One that did not arrive, or whose
answer was lost, is tried again by a later call, ``max_refusals`` times in all, whatever became of each. After
a lost answer the person may have the link: the send is one of the day's, their place counts as taken, and
whoever was not tried yet goes first. It also means that somebody may get the message twice. When the tries
are over and an answer was lost, :meth:`~WaitingListWorker.tell_owners` tells the team how many people that is.

Nothing here limits the hour of the day a person is told at: it is for the application's timer.
"""

from __future__ import annotations

import asyncio
import random
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from cogno_praxis.league.entry import (
    STATE_ACTIVE, LeaguePolicy, owner_alert_due, policy_from_mapping, release_waitlist, send_allowance,
)
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery, Events, Now, Sender, outcome_of
from cogno_praxis.league.records import (
    ROOM_OF_TITLE, ROOM_OPEN, ROOM_PLANNED, SENT_ROOM_NOTICE, SENT_TEAM_NOTICE, Room, Sent, Waiting,
)
from cogno_praxis.league.stores import (
    LeagueConfigStore, MembersStore, RoomsStore, SendLedger, WaitingListStore,
)
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.workers._base import (
    REFUSED_MARK, Told, book_refusal, digest, instant, lines_of, moment, required, settings, team_contact,
    whole,
)

__all__ = [
    "TEXTS", "RELEASED", "NOTICE", "TEAM_TOLD", "UNANSWERED", "FAILED",
    "WaitingRules", "enroll", "mark_joined", "WaitingListWorker",
]

TEXTS = (
    TextSpec("rooms.opened", "private", ("link",), editable=True),
    TextSpec("team.waiting_ready", "team", ("n", "title")),
    TextSpec("team.waiting_unsure", "team", ("n", "title")),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears, always with ``scope`` and ``channel``: how many
#: people one call told (``title``, ``n``); a message that is not known to have arrived (``title``,
#: ``outcome``); the team was told that a room has enough people (``title``, ``n``), or that people may not
#: know that theirs is open (``title``, ``n``); a room, or what comes after the rooms, failed (``title``,
#: ``error``, the class of the exception).
RELEASED = "waiting_released"
NOTICE = "waiting_notice"
TEAM_TOLD = "waiting_team_told"
UNANSWERED = "waiting_unanswered"
FAILED = "waiting_failed"

#: What the ledger has after the ``ref`` of a message whose answer was lost.
_UNSURE_MARK = "|unsure"
#: What it has after the id of a room, in the notice to the team about who may not know that it is open.
_UNANSWERED_MARK = "|unanswered"
#: The ``ref`` of a message to one person that may have arrived, and was not confirmed.
_MAYBE = re.compile(r":[0-9a-f]{12}(?:\|unsure)?$")


@dataclass(frozen=True)
class WaitingRules:
    """The pace of a waiting list. It has no default.

    * ``at_once`` is how many people one call may try to tell, whoever answers;
    * ``max_refusals`` is how many times one person is tried about one room, refused or without an answer;
    * ``pause_s`` is the shortest and the longest wait between two tries of a call, in seconds;
    * ``team_gap`` is the least time between two notices to the team, whatever the rooms;
    * ``hours`` are the hours the team may be told at, the first included and the last not;
    * ``grace_s`` is how long a message that was booked, and nothing else is known of, may still be on its
      way. After it, the send was cut short."""

    at_once: int
    max_refusals: int
    pause_s: "tuple[float, float]"
    team_gap: timedelta
    hours: "tuple[int, int]"
    grace_s: float

    def __post_init__(self) -> None:
        if any(type(n) is not int or n < 1 for n in (self.at_once, self.max_refusals)):
            raise ValueError("at_once and max_refusals are whole numbers from 1 up")
        low, high = self.pause_s
        if not all(type(s) in (int, float) for s in (low, high)) or not 0 < low <= high < float("inf"):
            raise ValueError("pause_s is the shortest and the longest wait, and there is always one")
        if self.team_gap <= timedelta(0):
            raise ValueError("team_gap is a time")
        first, last = self.hours
        if not all(type(h) is int for h in (first, last)) or not 0 <= first < last <= 24:
            raise ValueError("hours are the first one and the one after the last")
        if type(self.grace_s) not in (int, float) or not 0 <= self.grace_s < float("inf"):
            raise ValueError("grace_s is a time in seconds")


# ── getting on the list, and into the room ───────────────────────────────────────────────────────────

async def enroll(waits: WaitingListStore, *, scope: str, hero: int, contact: str, title: int, channel: str,
                 at: str) -> Waiting:
    """Put a member on the list for a room of ``title``, and answer the wait they have on that channel
    (:meth:`~cogno_praxis.league.stores.WaitingListStore.enroll`). A person has one: somebody already on this
    list keeps their place and their date, and somebody who was told about a room, or waited for another
    title, gets on it now."""
    required(scope, contact, channel)
    return await waits.enroll(Waiting(scope=scope, hero=hero, contact=contact, title=title, channel=channel,
                                      since=at))


async def mark_joined(waits: WaitingListStore, room: Room, *, hero: int, at: str) -> "Optional[Waiting]":
    """Write down that somebody who waited for ``room`` is in it: the first message they send there says so.
    ``None`` for a group that is no room of a title, and for a person who did not wait for that title."""
    if room.kind != ROOM_OF_TITLE or room.title is None:
        return None
    return await waits.mark_joined(room.scope, hero, room.title, room.channel, at=at)


# ── what was already said to one person about one room ───────────────────────────────────────────────

@dataclass
class _Past:
    refused: "list[Optional[str]]" = field(default_factory=list)        # when each of the tries was
    unanswered: "list[Optional[str]]" = field(default_factory=list)
    told_at: "Optional[str]" = None
    booked: "Optional[Sent]" = None     # nobody knows whether this one arrived

    @property
    def tries(self) -> int:
        return len(self.refused) + len(self.unanswered)


def _event_of(room: Room, wait: Waiting) -> str:
    """The reference of the message to one person about one room. Whoever leaves the list and gets on it again
    is told again, so the wait is told by its date too, the same instant however it is written."""
    since = instant(wait.since).astimezone(timezone.utc).isoformat() if wait.since else ""
    return f"{room.id}:{digest(f'{wait.hero}:{since}')}"


def _past_of(room: Room, wait: Waiting, lines: "Sequence[Sent]") -> _Past:
    """What the ledger has about ``wait`` and ``room``. A line whose reference is the room alone was written
    before a reference had the person in it, and its ``contact`` says who."""
    ref, past = _event_of(room, wait), _Past()
    for line in lines:
        if line.ref == room.id and line.contact == wait.contact:
            if not line.ok:
                past.refused.append(line.sent_at)
            elif wait.since is None or instant(line.sent_at) >= instant(wait.since):
                past.told_at = line.sent_at
        elif line.ref == ref + REFUSED_MARK:
            past.refused.append(line.sent_at)
        elif line.ref == ref + _UNSURE_MARK:
            past.unanswered.append(line.sent_at)
        elif line.ref == ref and line.ok:
            past.told_at = line.sent_at
        elif line.ref == ref:
            past.booked = line
    return past


def _may_have_arrived(line: Sent) -> bool:
    """Whether a line is a message nobody knows the end of. A refusal has its mark, and a line from before a
    reference had the person in it counts as one."""
    return not line.ok and _MAYBE.search(line.ref) is not None


def _opens(room: Room) -> bool:
    return room.kind == ROOM_OF_TITLE and room.state == ROOM_OPEN and bool(room.invite)


class WaitingListWorker:
    """Tells who waits, and the team. Run one at a time for a company: the limits are counted before each
    send, and two runners may each count the same.

    ``after_release(scope)`` is called when :meth:`release_due` has looked at every room, for what an
    application does on the same timer. ``sleep`` and ``draw`` are the wait and the chance.

    ``repeat_unsure=True`` is weaker, and is for an application that already works that way: a message whose
    answer was lost is a refusal and nothing else. It costs nothing of the day, no place and no turn, and the
    team is not told of it."""

    def __init__(self, *, waits: WaitingListStore, rooms: RoomsStore, members: MembersStore,
                 config: LeagueConfigStore, ledger: SendLedger, sender: Sender, texts: Texts, language: str,
                 now: Now, rules: WaitingRules,
                 after_release: "Optional[Callable[[str], Awaitable[Any]]]" = None,
                 events: "Optional[Events]" = None,
                 sleep: "Callable[[float], Awaitable[Any]]" = asyncio.sleep,
                 draw: "Callable[[float, float], float]" = random.uniform,
                 repeat_unsure: bool = False) -> None:
        texts.require(TEXTS)
        self._waits, self._rooms, self._members = waits, rooms, members
        self._config, self._ledger, self._sender = config, ledger, sender
        self._texts, self._language, self._now, self._rules = texts, language, now, rules
        self._after_release, self._tell = after_release, Told(events)
        self._sleep, self._draw = sleep, draw
        self._repeat_unsure = repeat_unsure is True

    # ── the people ───────────────────────────────────────────────────────────────────────────────────

    async def release(self, scope: str, room: Room) -> int:
        """Tell the people who wait for a room of this title that ``room`` is open, and answer how many were
        told. A room with no title, with no invitation or that is not open tells nobody.

        It raises what the storage raises, and a :class:`~cogno_praxis.league.errors.LeagueDataError` for an
        answer that cannot be read: then nobody else is told."""
        required(scope, room.id, room.channel)
        if room.scope != scope:
            raise LeagueDataError("room_of_another")
        if room.title is None or not _opens(room):
            return 0
        now = moment(self._now)
        day = now.date().isoformat()
        policy = policy_from_mapping(await settings(self._config, scope))
        waiting = await self._waits.waiting(scope, room.title, room.channel)
        lines = await lines_of(self._ledger, scope, SENT_ROOM_NOTICE)
        sent_today = whole(await self._ledger.count_day(scope, day))
        if not self._repeat_unsure:     # it may have arrived, so it is one of the day's
            sent_today += sum(1 for line in lines if line.day == day and _may_have_arrived(line))
        last = await self._last(scope, sent_today)
        first: "list[tuple[Waiting, _Past]]" = []
        again: "list[tuple[Waiting, _Past]]" = []
        held = 0
        for wait in waiting:
            if not await self._may_have_a_room(wait, policy):
                continue
            past = await self._settled(_past_of(room, wait, lines), now)
            may_know = past.told_at is None and not self._repeat_unsure and bool(past.unanswered or past.booked)
            held += may_know                    # a place they may be on their way to, and no turn before others
            if past.told_at is not None or (past.booked is None and past.tries < self._rules.max_refusals):
                (again if may_know else first).append((wait, past))
        places = await self._places(room)
        # No longer than what is left of the day, so the day needs no other count here.
        due = release_waitlist(first, None if places is None else places - held, sent_today, policy.per_day,
                               policy.paused)
        due += release_waitlist(sorted(again, key=lambda one: one[1].tries), None, sent_today + len(due),
                                policy.per_day, policy.paused)
        tried = told = 0
        for wait, past in due:
            if past.told_at is not None:        # delivered, and the fall came before the list knew
                await self._told(room, wait, past.told_at)
                continue
            if tried >= self._rules.at_once or not send_allowance(
                    sent_today, policy.per_day, last, policy.spacing_s, policy.paused, now)[0]:
                break
            if tried:
                await self._sleep(self._pause())
                now = moment(self._now)
                if now.date().isoformat() != day:       # the counts are those of another day
                    break
            tried += 1
            outcome = await self._tell_one(room, wait, now)
            told += outcome is Delivery.DELIVERED
            if outcome is Delivery.DELIVERED or (outcome is Delivery.UNSURE and not self._repeat_unsure):
                last = now
        if told:
            self._tell(RELEASED, scope, room.channel, title=room.title, n=told)
        return told

    async def release_due(self, scope: str) -> None:
        """:meth:`release` for every open room of the company. One that fails is told to ``events`` and does
        not stop the others."""
        required(scope)
        for room in await self._rooms.list(scope):
            if _opens(room):
                try:
                    await self.release(scope, room)
                except Exception as exc:
                    self._failed(scope, exc, room)
        if self._after_release is not None:
            try:
                await self._after_release(scope)
            except Exception as exc:
                self._failed(scope, exc)

    async def _settled(self, past: _Past, now: datetime) -> _Past:
        """``past`` with a send that was cut short written down as one more try. One that may still be on its
        way is left as it is."""
        line = past.booked
        if line is None or past.told_at is not None or not (
                self._repeat_unsure or (now - instant(line.sent_at)).total_seconds() > self._rules.grace_s):
            return past
        past.booked = None
        if self._repeat_unsure:
            await book_refusal(self._ledger, line, at=str(line.sent_at))
            past.refused.append(line.sent_at)
        else:
            await book_refusal(self._ledger, line, at=str(line.sent_at), mark=_UNSURE_MARK)
            past.unanswered.append(line.sent_at)
        return past

    async def _last(self, scope: str, sent_today: int) -> "Optional[datetime]":
        last = await self._ledger.last_at(scope)
        if last is None and sent_today:
            raise LeagueDataError("ledger_unreadable")      # it counted sends and has no last one
        return None if last is None else instant(last)

    async def _places(self, room: Room) -> "Optional[int]":
        """How many more people fit: whoever was already told holds a place. ``None`` when it has no limit."""
        if room.capacity is None or room.title is None:
            return None
        taken = whole(await self._waits.occupancy(room.scope, room.title, room.channel, room.id))
        return room.capacity - taken

    async def _may_have_a_room(self, wait: Waiting, policy: LeaguePolicy) -> bool:
        """An active member, whose wait is their own and whose band is not kept out of the rooms. Nobody's
        wait is never read as an adult's."""
        member = await self._members.by_hero(wait.scope, wait.hero)
        return (member is not None and bool(wait.contact) and member.contact == wait.contact
                and member.state == STATE_ACTIVE and member.age_band not in policy.no_room_bands)

    def _pause(self) -> float:
        low, high = self._rules.pause_s
        return min(high, max(low, self._draw(low, high)))

    async def _tell_one(self, room: Room, wait: Waiting, now: datetime) -> "Optional[Delivery]":
        """Book, send and write down what became of it. ``None`` when another runner has booked it."""
        text = await self._texts.render(room.scope, "rooms.opened", self._language, link=room.invite)
        at = now.isoformat()
        line = Sent(scope=room.scope, channel=room.channel, kind=SENT_ROOM_NOTICE, day=at[:10],
                    contact=wait.contact, ref=_event_of(room, wait))
        if not await self._ledger.reserve(line, at=at):
            return None
        outcome = await outcome_of(self._sender.to_contact(room.scope, wait.contact, text))
        if outcome is Delivery.DELIVERED:
            await self._ledger.confirm(room.scope, SENT_ROOM_NOTICE, line.ref, at=at)
            await self._told(room, wait, at)
            return outcome
        self._tell(NOTICE, room.scope, room.channel, title=room.title, outcome=outcome.value)
        await book_refusal(self._ledger, line, at=at, mark=REFUSED_MARK if (
            outcome is Delivery.REFUSED or self._repeat_unsure) else _UNSURE_MARK)
        return outcome

    async def _told(self, room: Room, wait: Waiting, at: str) -> None:
        await self._waits.mark_told(room.scope, wait.hero, wait.title, room.channel, room=room.id, at=at)

    # ── the team ─────────────────────────────────────────────────────────────────────────────────────

    async def tell_owners(self, scope: str) -> None:
        """Tell the contact of the ``owner_alert`` block, once for each room that is still planned, that as
        many people as its minimum already wait for it; and, for one that is open, how many people were tried
        for the last time and may not know it, because an answer was lost: once, and again when there are
        others. Not while the league is paused, nor out of ``hours``, and never two in less than ``team_gap``:
        the other rooms wait, and each is told with the number of its own day. A notice that did not arrive, or
        may not have, is made again after the same time, until one surely does."""
        required(scope)
        now = moment(self._now)
        first, after = self._rules.hours
        data = await settings(self._config, scope)
        contact, policy = team_contact(data), policy_from_mapping(data)
        if not first <= now.hour < after or policy.paused or not contact:
            return
        rooms = await self._rooms.list(scope)
        ids = {room.id for room in rooms}
        for room in rooms:
            if room.kind != ROOM_OF_TITLE or room.title is None:
                continue
            try:
                if room.state == ROOM_PLANNED:
                    await self._tell_team(room, room.title, contact, ids, now)
                elif _opens(room) and not self._repeat_unsure:
                    await self._tell_unanswered(room, room.title, contact, ids, policy, now)
            except Exception as exc:
                self._failed(scope, exc, room)

    async def _team_lines(self, scope: str, rooms: "set[str]") -> "list[Sent]":
        """The notices to the team that are about a room. Others have their kind too, and are not read."""
        return [line for line in await lines_of(self._ledger, scope, SENT_TEAM_NOTICE)
                if line.ref.removesuffix(_UNANSWERED_MARK) in rooms]

    def _too_soon(self, lines: "Sequence[Sent]", now: datetime) -> bool:
        return any(now - instant(line.sent_at) < self._rules.team_gap for line in lines)

    async def _tell_unanswered(self, room: Room, title: int, contact: str, rooms: "set[str]",
                               policy: LeaguePolicy, now: datetime) -> None:
        lines = await self._team_lines(room.scope, rooms)
        if self._too_soon(lines, now):
            return
        sends = await lines_of(self._ledger, room.scope, SENT_ROOM_NOTICE)
        over = [past for wait in await self._waits.waiting(room.scope, title, room.channel)
                if (past := _past_of(room, wait, sends)).told_at is None and past.unanswered
                and past.tries >= self._rules.max_refusals and await self._may_have_a_room(wait, policy)]
        if not over:
            return
        last = max(instant(at) for past in over for at in (*past.refused, *past.unanswered))
        if any(line.ok and line.ref == room.id + _UNANSWERED_MARK and instant(line.sent_at) >= last
               for line in lines):
            return
        await self._to_the_team(room, "team.waiting_unsure", room.id + _UNANSWERED_MARK, contact,
                                title=title, n=len(over), told=UNANSWERED, now=now)

    async def _tell_team(self, room: Room, title: int, contact: str, rooms: "set[str]",
                         now: datetime) -> None:
        lines = await self._team_lines(room.scope, rooms)
        done = any(line.ref == room.id and line.ok for line in lines)
        n = len(await self._waits.waiting(room.scope, title, room.channel))
        if not owner_alert_due(n, room.minimum, done) or self._too_soon(lines, now):
            return
        await self._to_the_team(room, "team.waiting_ready", room.id, contact, title=title, n=n, told=TEAM_TOLD,
                                now=now)

    async def _to_the_team(self, room: Room, key: str, ref: str, contact: str, *, title: int, n: int, told: str,
                           now: datetime) -> None:
        text = await self._texts.render(room.scope, key, self._language, n=str(n), title=self._title(title))
        at = now.isoformat()
        line = Sent(scope=room.scope, channel=room.channel, kind=SENT_TEAM_NOTICE, day=at[:10],
                    contact=contact, ref=ref)
        # Booked before it is sent: this line is what holds the next one back.
        await self._ledger.record(line, at=at)
        outcome = await outcome_of(self._sender.to_contact(room.scope, contact, text))
        if outcome is Delivery.DELIVERED:
            await self._ledger.confirm(room.scope, SENT_TEAM_NOTICE, ref, at=at)
            self._tell(told, room.scope, room.channel, title=title, n=n)
        else:
            self._tell(NOTICE, room.scope, room.channel, title=title, outcome=outcome.value)

    def _title(self, title: int) -> str:
        try:
            return self._texts.words(self._language).word("title", str(title)) or str(title)
        except KeyError:
            return str(title)       # a title the application has no word for

    def _failed(self, scope: str, exc: Exception, room: "Optional[Room]" = None) -> None:
        self._tell(FAILED, scope, room.channel if room is not None else "",
                   title=room.title if room is not None else None, error=type(exc).__name__)
