"""The check of who joins an entry group: whoever has no certificate is told so, in private and only once, and
the team is told about them.

The application records who joined with :func:`~cogno_praxis.league.workers.day_welcome.record_joins`, under
the subject of the reception, and calls :meth:`ReceptionWorker.tick` every minute::

    from cogno_praxis.league.workers.pace import PaceRules
    from cogno_praxis.league.workers.reception import ReceptionNumbers, ReceptionRules, ReceptionWorker

    numbers = ReceptionNumbers(write_batch=(2, 1, 5), write_gap_minutes=(15, 5, 60),
                               grace_hours=(48, 1, 96), max_removals_day=(0, 0, 3))
    rules = ReceptionRules(numbers=numbers, hours=(9, 18), cut_after=timedelta(minutes=20),
                           pace=PaceRules(per_day=9, pause_s=(12.0, 25.0), gap_parts=(0.8, 1.2)))
    worker = ReceptionWorker(queue=queue, batches=batches, config=config, ledger=ledger, sender=sender,
                             texts=texts, language="en", now=now, rules=rules, members=members, rooms=rooms,
                             directory=directory, forms=forms, term=term, wrote_before=wrote_before)
    await worker.tick()

A company switches it on in the ``reception`` block of its configuration (:func:`reception_config`)::

    {"reception": {"check": true, "check_since": "2031-05-06T09:00:00-05:00", "write_first": false,
                   "write_batch": 2, "write_gap_minutes": 15}}

**Who is written to.** Somebody who joined after the check was switched on and is nobody's active member, when
they already wrote to the assistant in private. With ``write_first`` so is somebody who never did, ONCE:
whoever got a message like this one is not written to again, about any group and on any day. Everybody else is
only told to the team, and so, without a name, is a member who is too young for a room.

**How many.** A round of a channel, some minutes, another round, and so many in a day
(:mod:`cogno_praxis.league.workers.pace`), in the hours of :class:`ReceptionRules` and never while the league
is paused. Whoever does not fit stays on the queue as they arrived, with nothing on the ledger.

**A doubt writes to nobody.** A person whose record cannot be read stays on the queue, a block that cannot be
read is off whole, and a ledger that cannot be read holds the round.

Nobody is taken out of a group here. The ``remove`` switch and its numbers are read and checked, for an
application that does.
"""

from __future__ import annotations

import asyncio
import random
import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timedelta
from typing import Any, NamedTuple, Optional, Protocol

from cogno_praxis.league.deadline import TermConfig, is_out
from cogno_praxis.league.entry import STATE_ACTIVE, entry_enabled, policy_from_mapping
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.names import public_name
from cogno_praxis.league.ports import Delivery, Events, Now, Sender, outcome_of
from cogno_praxis.league.records import (
    BATCH_SENT, BLOCK_RECEPTION, ROOM_OF_TITLE, ROOM_OPEN, SENT_RECEPTION_NOTICE,
    SENT_RECEPTION_TEAM, SUBJECT_RECEPTION, Batch, Member, QueueItem, ReadyGroup, Room, Sent,
)
from cogno_praxis.league.stores import (
    BatchesStore, LeagueConfigStore, MembersStore, QueueStore, RoomsStore, SendLedger,
)
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.workers._base import (
    Told, instant, lines_of, moment, required, settings, team_contact, tell_team,
)
from cogno_praxis.league.workers.pace import (
    Draw, Forms, PaceRules, first_messages, gap_end, had_a_first_message, left_today, pause_of, person_digest,
    round_size,
)

__all__ = [
    "TEXTS", "CHECKED", "NOTICE", "FAILED",
    "ReceptionNumbers", "ReceptionConfig", "reception_limits", "written_block", "reception_config",
    "reception_change",
    "OUTSIDE", "TEAM", "OK", "BAND", "NO_CERTIFICATE", "NOT_MEASURED", "HELD",
    "Known", "Directory", "Standing", "is_reception", "before_the_check", "standing_of", "notice_ref",
    "was_told",
    "ReceptionRules", "ReceptionWorker",
]

TEXTS = (
    TextSpec("reception.notice", "private", editable=True),
    TextSpec("team.reception", "team", ("who", "notice"), editable=True),
    TextSpec("team.reception_band", "team", ("who",), editable=True),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears, always with ``scope`` and ``channel``: how many
#: people of a batch had each standing (``standing``, ``n``, and ``error`` when it could not be read); what
#: became of one notice (``outcome``); a group or a batch failed (``error``).
CHECKED = "reception_checked"
NOTICE = "reception_told"
FAILED = "reception_failed"


# ── what the company switched on ─────────────────────────────────────────────────────────────────────

#: The switches of the block and its numbers, by the name of their key, and the instant ``check`` counts from.
_SWITCHES = ("private", "check", "write_first", "remove")
_SINCE = "check_since"


@dataclass(frozen=True)
class ReceptionNumbers:
    """The whole numbers of the block: what each is worth when the block does not say, the least it may say
    and the most. It has no default.

    * ``write_batch`` is about how many people one round writes to;
    * ``write_gap_minutes`` is about how long there is between two rounds;
    * ``grace_hours`` and ``max_removals_day`` are for an application that takes people out."""

    write_batch: "tuple[int, int, int]"
    write_gap_minutes: "tuple[int, int, int]"
    grace_hours: "tuple[int, int, int]"
    max_removals_day: "tuple[int, int, int]"

    def __post_init__(self) -> None:
        for key, (usual, low, high) in self.ranges().items():
            least = 1 if key in ("write_batch", "write_gap_minutes") else 0
            if not all(type(n) is int for n in (usual, low, high)) or not least <= low <= usual <= high:
                raise ValueError(f"{key} is what it is worth, the least and the most")

    def ranges(self) -> "dict[str, tuple[int, int, int]]":
        """Each number by its key."""
        return {each.name: getattr(self, each.name) for each in fields(self)}


@dataclass(frozen=True)
class ReceptionConfig:
    """What the company switched on, each off unless it says so. ``private`` sends the package of a newcomer
    in private (:mod:`cogno_praxis.league.workers.packages`), and ``since`` is the instant ``check`` counts
    from, ``""`` when it is off."""

    write_batch: int
    write_gap_minutes: int
    grace_hours: int
    max_removals_day: int
    private: bool = False
    check: bool = False
    write_first: bool = False
    remove: bool = False
    since: str = ""


def reception_limits(numbers: ReceptionNumbers) -> "dict[str, list[int]]":
    """The range of each number of the block, for a form."""
    return {key: [low, high] for key, (_, low, high) in numbers.ranges().items()}


def _off(numbers: ReceptionNumbers) -> ReceptionConfig:
    return ReceptionConfig(write_batch=numbers.write_batch[0], write_gap_minutes=numbers.write_gap_minutes[0],
                           grace_hours=numbers.grace_hours[0], max_removals_day=numbers.max_removals_day[0])


def written_block(block: object, *, numbers: ReceptionNumbers) -> "Optional[ReceptionConfig]":
    """What a stored block writes down, whether or not it takes effect. ``None`` when a key that is there is
    malformed: a switch is a boolean, and a number a whole one in its range."""
    block = block if isinstance(block, Mapping) else {}
    said: "dict[str, Any]" = {}
    for key in _SWITCHES:
        if key in block:
            if not isinstance(block[key], bool):
                return None
            said[key] = block[key]
    for key, (_, low, high) in numbers.ranges().items():
        if key in block:
            value = block[key]
            if type(value) is not int or not low <= value <= high:     # a bool is an int subclass
                return None
            said[key] = value
    since = block.get(_SINCE, "")
    return replace(_off(numbers), **said, since=since) if isinstance(since, str) else None


def reception_config(data: object, *, numbers: ReceptionNumbers) -> ReceptionConfig:
    """The ``reception`` block of a configuration as it takes effect. One that is malformed is off whole,
    ``check`` needs the instant it counts from and ``remove`` needs ``check``."""
    written = written_block(data.get(BLOCK_RECEPTION) if isinstance(data, Mapping) else None, numbers=numbers)
    if written is None:
        return _off(numbers)
    check = written.check and bool(written.since)
    return replace(written, check=check, remove=written.remove and check,
                   since=written.since if check else "")


def reception_change(change: object, block: object, *, numbers: ReceptionNumbers,
                     at: str) -> "dict[str, Any]":
    """``change`` as it may be written over the stored ``block``. A number out of its range is held at the
    limit, and ``check`` is stamped with ``at`` when it goes from off to on, so nobody who was already there
    is written to. A ``ValueError`` with a closed word for the rest: ``unknown_field``, which the instant
    itself is, or ``bad_value``."""
    ranges = numbers.ranges()
    if not isinstance(change, Mapping) or any(key not in _SWITCHES and key not in ranges for key in change):
        raise ValueError("unknown_field")
    out: "dict[str, Any]" = {}
    for key, value in change.items():
        if type(value) is not (int if key in ranges else bool):
            raise ValueError("bad_value")
        if key in ranges:
            _, low, high = ranges[key]
            value = min(max(value, low), high)
        out[key] = value
    if out.get("check") is True and not reception_config({BLOCK_RECEPTION: block}, numbers=numbers).check:
        out[_SINCE] = at
    return out


# ── who joined, read at the moment it matters ────────────────────────────────────────────────────────

#: Not somebody to check: they joined before the check was on.
OUTSIDE = "outside"
#: A contact of the team, whatever they are in the league.
TEAM = "team"
#: An active member.
OK = "ok"
#: An active member whose band may not have a room: only the team is told.
BAND = "band"
#: Nobody's active member, or one whose time is over.
NO_CERTIFICATE = "no_certificate"
#: Something could not be read. Nothing is done, and the next pass asks again.
NOT_MEASURED = "not_measured"
#: Somebody with no certificate who did not fit in the round. Only the pass says it.
HELD = "held"


@dataclass(frozen=True)
class Known:
    """Somebody the application has as a contact. ``team`` is whether they are of the company, and only a
    ``False`` says they are not."""

    contact: str = field(repr=False)
    team: bool = True
    name: str = field(default="", repr=False)


class Directory(Protocol):
    """The contacts of the application."""

    async def find(self, scope: str, channel: str, address: str) -> "Optional[Known]":
        """Who has exactly this address, or ``None``. It is asked for each way the address may be written."""


class Standing(NamedTuple):
    """Where somebody stands in an entry group: one of the words above, who the directory says they are, and
    whether they are not to be named to anybody because of their age."""

    word: str
    known: "Optional[Known]" = None
    nameless: bool = False


def is_reception(room: Room) -> bool:
    """Whether a room is an entry group: one of a title, open, with a group behind it."""
    return room.kind == ROOM_OF_TITLE and room.state == ROOM_OPEN and bool(room.group)


def before_the_check(received_at: object, since: str) -> bool:
    """Whether somebody who joined at ``received_at`` did it before the check counts. An instant that cannot
    be read is before: the person is left alone."""
    try:
        return instant(received_at) < instant(since)
    except LeagueDataError:
        return True


async def standing_of(scope: str, channel: str, address: str, *, data: object, directory: Directory,
                      members: MembersStore, forms: Forms, term: "Callable[[object], Optional[TermConfig]]",
                      events: "Optional[Events]" = None) -> Standing:
    """Where ``address``, as the channel names it, stands in an entry group. It is the one reading of it, for
    the pass that tells people and for whoever stops answering them. It never raises: what cannot be read is
    :data:`NOT_MEASURED`.

    ``term`` reads the deadline of the league (:func:`cogno_praxis.league.deadline.term_config`, with the
    application's numbers). A number may be written in more than one way, and each may be somebody else. Then
    the reading that writes to nobody is the one that counts: one contact of the team, or one member in the
    league, is enough."""
    try:
        required(scope, channel, address)
        written = [address, *(form for form in forms(channel, address) if form != address)]
        found = [known for form in written
                 if (known := await directory.find(scope, channel, form)) is not None]
        team = next((known for known in found if known.team is not False), None)
        if team is not None:
            return Standing(TEAM, team)
        people: "dict[int, Member]" = {}
        for contact in dict.fromkeys([*(known.contact for known in found if known.contact), *written]):
            member = await members.by_contact(scope, contact)
            if member is not None:
                people[member.hero] = member
        policy = policy_from_mapping(data if isinstance(data, Mapping) else {})
        in_league = [member for member in people.values() if member.state == STATE_ACTIVE]
        if in_league and term(data) is not None:
            in_league = [member for member in in_league
                         if (time := await members.term_of(scope, member.hero)) is None or not is_out(time)]
        known = found[0] if found else None
        nameless = any(member.age_band in policy.no_room_bands | policy.no_name_bands
                       for member in people.values())
        if not in_league:
            return Standing(NO_CERTIFICATE, known, nameless)
        band = any(member.age_band in policy.no_room_bands for member in in_league)
        return Standing(BAND if band else OK, known, nameless)
    except Exception as exc:
        Told(events)(CHECKED, scope, channel, standing=NOT_MEASURED, n=1, error=type(exc).__name__)
        return Standing(NOT_MEASURED)


def _person_in(group: str, channel: str, address: str, forms: Forms) -> str:
    return f"{group}:{person_digest(channel, address, forms)}:"


def notice_ref(group: str, channel: str, address: str, day: str, *, forms: Forms) -> str:
    """The reference of the notice to one person about one group on one day. The person is a digest, the same
    for every way their address is written, so the reference does not say who they are."""
    return f"{_person_in(group, channel, address, forms)}{day}"


async def was_told(ledger: SendLedger, *, scope: str, group: str, channel: str, address: str, since: str,
                   forms: Forms) -> bool:
    """Whether somebody has a notice about this group since the check was switched on. The line counts,
    whether or not the message arrived: not reaching somebody is no reason to answer them."""
    required(scope, group, channel, address)
    begin = _person_in(group, channel, address, forms)
    return any(line.ref.startswith(begin) and not before_the_check(line.sent_at, since)
               for line in await lines_of(ledger, scope, SENT_RECEPTION_NOTICE))


# ── the pass that tells people ───────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ReceptionRules:
    """What the application says of the check. It has no default.

    * ``numbers`` are those of the block, and ``pace`` the limits a company does not write;
    * ``hours`` are the ones a notice may go out in, the first included and the last not;
    * ``cut_after`` is how long a batch is seen open before it is one that a restart cut. It is longer than
      the longest round, or a second runner would take the people of a round that is still going."""

    numbers: ReceptionNumbers
    pace: PaceRules
    hours: "tuple[int, int]"
    cut_after: timedelta

    def __post_init__(self) -> None:
        first, last = self.hours
        if not all(type(h) is int for h in (first, last)) or not 0 <= first < last <= 24:
            raise ValueError("hours are the first one and the one after the last")
        if self.cut_after <= timedelta(seconds=(self.numbers.write_batch[2] + 1) * self.pace.pause_s[1]):
            raise ValueError("cut_after is longer than the longest round")


@dataclass
class _Round:
    size: int
    sent: int = 0


#: Who the team is told about: the people under each text, and under what became of the notice to them.
_Lines = dict[tuple[str, str], list[str]]


class ReceptionWorker:
    """Checks who joined an entry group and tells the ones with no certificate. Run one at a time for a
    company: the limits are counted before each send, and two runners may each count the same.

    ``wrote_before(scope, channel, address)`` says whether somebody already wrote to the assistant in private,
    and only a ``True`` does. Without it nobody did, so only ``write_first`` lets a notice out. ``sleep`` and
    ``draw`` are the wait and the chance.

    ``repeat_first=True`` is weaker, and is for an application that already works that way: somebody who never
    wrote in private is written to again for another group, and on another day."""

    def __init__(self, *, queue: QueueStore, batches: BatchesStore, config: LeagueConfigStore,
                 ledger: SendLedger, sender: Sender, texts: Texts, language: str, now: Now,
                 rules: ReceptionRules, members: MembersStore, rooms: RoomsStore, directory: Directory,
                 forms: Forms,
                 term: "Callable[[object], Optional[TermConfig]]",
                 wrote_before: "Optional[Callable[[str, str, str], Awaitable[bool]]]" = None,
                 events: "Optional[Events]" = None,
                 new_batch_id: "Callable[[], str]" = lambda: uuid.uuid4().hex,
                 sleep: "Callable[[float], Awaitable[Any]]" = asyncio.sleep, draw: Draw = random.uniform,
                 repeat_first: bool = False) -> None:
        texts.require(TEXTS)
        self._queue, self._batches, self._config = queue, batches, config
        self._ledger, self._sender = ledger, sender
        self._texts, self._language, self._now, self._rules = texts, language, now, rules
        self._members, self._rooms, self._directory = members, rooms, directory
        self._forms, self._term, self._wrote_before = forms, term, wrote_before
        self._events, self._tell, self._new_batch_id = events, Told(events), new_batch_id
        self._sleep, self._draw = sleep, draw
        self._repeat_first = repeat_first is True
        self._open: "dict[tuple[str, str], datetime]" = {}      # when each open batch was first seen

    async def tick(self) -> None:
        """One pass over every company. The groups of a channel share one round, and the one that waits the
        longest goes first. A group that fails is told to ``events`` and does not stop the others."""
        now = moment(self._now)
        await self._resume(now)
        rounds: "dict[tuple[str, str], _Round]" = {}
        for ready in sorted(await self._queue.ready(now.isoformat()), key=lambda ready: str(ready.first)):
            if ready.subject == SUBJECT_RECEPTION:
                try:
                    await self._check(ready, now, rounds)
                except Exception as exc:
                    self._tell(FAILED, ready.scope, ready.channel, error=type(exc).__name__)

    async def _resume(self, now: datetime) -> None:
        """Put back on the queue the people of a batch that a restart cut. The ledger says who was told."""
        batches = [batch for batch in await self._batches.sending() if batch.subject == SUBJECT_RECEPTION]
        self._open = {key: self._open.get(key, now) for key in ((batch.scope, batch.id) for batch in batches)}
        for batch in batches:
            if now - self._open[(batch.scope, batch.id)] >= self._rules.cut_after:
                try:
                    await self._queue.release_batch(batch.scope, batch.id)
                    await self._over(batch, now)
                except Exception as exc:
                    self._tell(FAILED, batch.scope, batch.channel, error=type(exc).__name__)

    async def _over(self, batch: Batch, now: datetime) -> None:
        await self._batches.mark(batch.scope, batch.id, BATCH_SENT, at=now.isoformat(), attempts=1)

    def _may_speak(self, now: datetime) -> bool:
        first, after = self._rules.hours
        return first <= now.hour < after

    async def _check(self, ready: ReadyGroup, now: datetime, rounds: "dict[tuple[str, str], _Round]") -> None:
        required(ready.scope, ready.channel, ready.group)
        data = await settings(self._config, ready.scope)
        config = reception_config(data, numbers=self._rules.numbers)
        on = config.check and entry_enabled(data)
        turn = (ready.scope, ready.channel)
        if on:
            # Held before anybody is taken from the queue: they wait, and none is lost.
            if policy_from_mapping(data).paused or not self._may_speak(now):
                return
            if turn not in rounds:
                rounds[turn] = _Round(await self._free_round(ready, config, now))
            if rounds[turn].sent >= rounds[turn].size:
                return
        at = now.isoformat()
        batch = Batch(scope=ready.scope, id=self._new_batch_id(), channel=ready.channel, group=ready.group,
                      subject=SUBJECT_RECEPTION, size=ready.n, attempts=1, created_at=at)
        # The claim comes first: a storage may keep a batch with its items, and with none there is no batch.
        items = await self._queue.claim_batch(batch.scope, batch.channel, batch.group, SUBJECT_RECEPTION,
                                              batch=batch.id, at=at)
        if not items:
            return
        await self._batches.save(batch)
        # Switched off since, or an entry group no more: who joined is let go, and nobody is written to.
        if on and any(is_reception(room) and room.group == batch.group
                      for room in await self._rooms.list(batch.scope)):
            people = await self._tell_people(batch, items, data, config, rounds[turn])
            await self._tell_team(batch, data, people, at)
        await self._over(batch, now)

    async def _free_round(self, ready: ReadyGroup, config: ReceptionConfig, now: datetime) -> int:
        """How many people a round that starts now may write to: 0 while it is too soon, or the day is
        full."""
        lines = await first_messages(self._ledger, ready.scope)
        end, _ = gap_end(lines, ready.channel, config.write_gap_minutes, self._rules.pace)
        if end is not None and now < end:
            return 0
        return min(round_size(config.write_batch, self._draw), left_today(lines, now, self._rules.pace))

    # ── the people ───────────────────────────────────────────────────────────────────────────────────

    async def _tell_people(self, batch: Batch, items: "Sequence[QueueItem]", data: "Mapping[str, Any]",
                           config: ReceptionConfig, going: _Round) -> _Lines:
        """Tell the people of one batch, the first to join first, and answer who the TEAM is told about."""
        counts: "dict[str, int]" = {}
        team: _Lines = {}
        for item in sorted(items, key=lambda item: str(item.received_at)):
            standing = Standing(OUTSIDE)
            if not before_the_check(item.received_at, config.since):
                standing = await standing_of(
                    batch.scope, batch.channel, item.contact, data=data, directory=self._directory,
                    members=self._members, forms=self._forms, term=self._term, events=self._events)
            word = standing.word
            writes = word == NO_CERTIFICATE and await self._may_write(batch, item, standing.known, config)
            if writes and not await self._fits(going, batch.scope):
                word = HELD
            counts[word] = counts.get(word, 0) + 1
            if word in (NOT_MEASURED, HELD):
                # Back on the queue as they arrived, for another pass.
                await self._queue.add(replace(item, batch=None), at=str(item.received_at))
            elif word == BAND:
                if await self._book(batch, item, SENT_RECEPTION_TEAM, "band:"):
                    team.setdefault(("team.reception_band", ""), []).append(self._who("", item.contact))
            elif word == NO_CERTIFICATE and (line := await self._book(batch, item, SENT_RECEPTION_NOTICE)):
                outcome = Delivery.REFUSED
                if writes:
                    going.sent += 1
                    outcome = await self._notify(batch.group, line)
                self._tell(NOTICE, batch.scope, batch.channel, outcome=outcome.value)
                name = item.shown_name or (standing.known.name if standing.known is not None else "")
                team.setdefault(("team.reception", outcome.value), []).append(
                    self._who("" if standing.nameless else name, item.contact))
        for word, n in sorted(counts.items()):
            self._tell(CHECKED, batch.scope, batch.channel, standing=word, n=n, error="")
        return team

    async def _may_write(self, batch: Batch, item: QueueItem, known: "Optional[Known]",
                         config: ReceptionConfig) -> bool:
        """Whether somebody may be written to: they wrote before, or it is the first message they ever get."""
        contact = known.contact if known is not None and known.contact else item.contact
        if self._wrote_before is not None \
                and await self._wrote_before(batch.scope, batch.channel, contact) is True:
            return True
        return config.write_first and (self._repeat_first or not had_a_first_message(
            await first_messages(self._ledger, batch.scope),
            person_digest(batch.channel, item.contact, self._forms), self._forms))

    async def _fits(self, going: _Round, scope: str) -> bool:
        """Whether the round takes one more, after the wait there is between two. The wait may be long, so the
        hour is read again, and the day with it."""
        if going.sent >= going.size:
            return False
        if going.sent:
            await self._sleep(pause_of(self._rules.pace, self._draw))
        now = moment(self._now)
        return self._may_speak(now) and left_today(await first_messages(self._ledger, scope), now,
                                                   self._rules.pace) > 0

    async def _book(self, batch: Batch, item: QueueItem, kind: str, mark: str = "") -> "Optional[Sent]":
        """Book one line about somebody, now. ``None`` when it is there: the same person twice, or a batch
        that a restart cut. A restart may be of another day, so any notice since they joined is the one."""
        if kind == SENT_RECEPTION_NOTICE and await was_told(
                self._ledger, scope=batch.scope, group=batch.group, channel=batch.channel, address=item.contact,
                since=str(item.received_at), forms=self._forms):
            return None
        at = moment(self._now).isoformat()      # the waits count: the next round is counted from here
        ref = notice_ref(batch.group, batch.channel, item.contact, at[:10], forms=self._forms)
        line = Sent(scope=batch.scope, channel=batch.channel, kind=kind, day=at[:10], contact=item.contact,
                    ref=f"{mark}{ref}", sent_at=at)
        return line if await self._ledger.reserve(line, at=at) else None

    async def _notify(self, group: str, line: Sent) -> Delivery:
        """Send ONE person the notice. Its line is booked and stays, whatever the answer is."""
        text = await self._texts.render(line.scope, "reception.notice", self._language)
        outcome = await outcome_of(
            self._sender.to_address(line.scope, line.channel, group, line.contact, text))
        if outcome is Delivery.DELIVERED:
            await self._ledger.confirm(line.scope, line.kind, line.ref, at=str(line.sent_at))
        return outcome

    # ── the team ─────────────────────────────────────────────────────────────────────────────────────

    def _who(self, name: str, contact: str) -> str:
        """How the team reads a person: the name, when it may be shown, or the end of the number."""
        digits = re.sub(r"\D", "", contact.split("@", 1)[0])
        return public_name(name) or self._texts.words(self._language).unnamed(digits[-4:])

    async def _tell_team(self, batch: Batch, data: "Mapping[str, Any]", people: _Lines, at: str) -> None:
        """ONE message to the contact of the ``owner_alert`` block about everybody of a batch."""
        contact = team_contact(data)
        if not people or not contact:
            return
        words, parts = self._texts.words(self._language), []
        for (key, outcome), who in people.items():
            said = {"notice": words.word("outcome", outcome)} if outcome else {}
            parts.append(await self._texts.render(batch.scope, key, self._language, who=words.people(who, 0),
                                                  **said))
        await tell_team(Sent(scope=batch.scope, channel=batch.channel, kind=SENT_RECEPTION_TEAM, day=at[:10],
                             contact=contact, ref=f"recepcao:{batch.id}"),
                        "\n".join(parts), ledger=self._ledger, sender=self._sender, at=at)
