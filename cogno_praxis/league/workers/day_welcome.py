"""The welcome of the day: one message to a group for everybody who joined it since the last one.

The application records who joined with :func:`record_joins` and calls :meth:`DailyWelcomeWorker.tick` every
minute::

    from cogno_praxis.league.workers.day_welcome import DailyWelcomeWorker, Joined, WelcomeRules, record_joins

    await record_joins(queue, scope="scope-1", channel="whatsapp", group="room-a", at=at,
                       members=[Joined("4470001", "Ana")], own_ids=["4470009"], same_number=same_number)

    rules = WelcomeRules(attempts=2, retry_after=timedelta(minutes=5), cut_after=timedelta(minutes=2),
                         max_names=6, default_hour=None)
    worker = DailyWelcomeWorker(queue=queue, batches=batches, config=config, ledger=ledger, sender=sender,
                                texts=texts, language="en", now=now, rules=rules)
    await worker.tick()

A group is welcomed only when the company switched it on, in the configuration::

    {"boas_vindas": {"grupos": {"room-a": {"enabled": true, "hora": 9}}, "register_newcomers": false}}

**Once a day.** It goes out in the hour the group has, and the day is booked before anything is sent. While
the league is paused everybody waits, and one message has them all when it is over.

**A send that surely did not arrive is tried again** in the same hour, ``attempts`` times in all. After the
last one the people go back on the queue for the next day and the team is told. **One whose answer was lost is
not**: the group may have read it, so it is closed, the people do not go back and the team is asked to look.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import compose_batch, policy_from_mapping
from cogno_praxis.league.names import public_name
from cogno_praxis.league.ports import Delivery, Events, Now, Sender, outcome_of
from cogno_praxis.league.records import (
    BATCH_FAILED, BATCH_SENDING, BATCH_SENT, SENT_TEAM_NOTICE, SENT_WELCOME, SUBJECT_WELCOME, Batch,
    QueueItem, ReadyGroup, Sent,
)
from cogno_praxis.league.stores import BatchesStore, LeagueConfigStore, QueueStore, SendLedger
from cogno_praxis.league.texts import RoomText, Texts, TextSpec, shared
from cogno_praxis.league.workers._base import (
    Told, instant, moment, required, settings, team_contact, tell_team,
)

__all__ = [
    "TEXTS", "WELCOMED", "FAILED", "TEAM_TOLD", "JOIN_FAILED",
    "WelcomeOption", "welcome_option", "registers_newcomers", "Joined", "record_joins",
    "WelcomeRules", "DailyWelcomeWorker",
]

TEXTS = (
    TextSpec("welcome.day", "room", ("names", "n"), editable=True),
    TextSpec("welcome.day_no_names", "room"),
    TextSpec("team.welcome_unsure", "team"),
    *shared("team.batch_failed"),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears, always with ``scope`` and ``channel``: a welcome was
#: delivered (``n``, the names in it); one was not, or a group failed (``attempts``, ``error``); the team was
#: told (``outcome``, or :data:`NO_CONTACT`); somebody who joined was not recorded or registered (``error``).
WELCOMED = "welcome_sent"
FAILED = "welcome_failed"
TEAM_TOLD = "welcome_team_told"
JOIN_FAILED = "welcome_join_failed"

#: The ``error`` of a welcome that ended without an exception: the channel refused it, its answer was lost, a
#: restart cut it, or its hour was over before it could be tried again.
REFUSED, UNCONFIRMED, INTERRUPTED, HOUR_OVER = "refused", "unconfirmed", "interrupted", "hour_over"
#: The ``outcome`` of a notice to a team that has no contact.
NO_CONTACT = "no_contact"

#: The block of the configuration, and its words. Stored: they do not change.
_BLOCK, _GROUPS, _HOUR, _DEFAULT_HOUR = "boas_vindas", "grupos", "hora", "hora_padrao"


# ── what the company switched on ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class WelcomeOption:
    """Whether a group has a welcome, and the hour of the day it goes out at, from 0 to 23."""

    enabled: bool = False
    hour: "Optional[int]" = None


def _block(data: object) -> "Mapping[str, Any]":
    block = data.get(_BLOCK) if isinstance(data, Mapping) else None
    return block if isinstance(block, Mapping) else {}


def welcome_option(data: object, group: str, *, default_hour: "Optional[int]" = None) -> WelcomeOption:
    """What the configuration says of ``group``. ``enabled`` has to be the boolean ``True`` and the hour a
    whole number from 0 to 23: the group's own, or the one the block has for every group, or
    ``default_hour``. Without one of them there is no welcome."""
    block = _block(data)
    groups = block.get(_GROUPS)
    own = groups.get(group) if isinstance(groups, Mapping) else None
    if not isinstance(own, Mapping):
        return WelcomeOption()
    hour = own.get(_HOUR, block.get(_DEFAULT_HOUR, default_hour))
    if type(hour) is not int or not 0 <= hour <= 23:
        return WelcomeOption()
    return WelcomeOption(enabled=own.get("enabled") is True, hour=hour)


def registers_newcomers(data: object) -> bool:
    """Whether the company wants whoever is welcomed registered as a contact: only the boolean ``True``."""
    return _block(data).get("register_newcomers") is True


# ── who joined ───────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Joined:
    """Somebody who joined a group, by the address the channel knows them by. ``name`` is what they call
    themselves there."""

    address: str = field(repr=False)
    name: str = field(default="", repr=False)


async def record_joins(queue: QueueStore, *, scope: str, channel: str, group: str,
                       members: "Iterable[Joined]", at: str, same_number: "Callable[[str, str], bool]",
                       bot_ids: "Iterable[str]" = (), own_ids: "Iterable[str]" = (),
                       subject: str = SUBJECT_WELCOME,
                       events: "Optional[Events]" = None) -> "list[QueueItem]":
    """Put on the queue who joined ``group``, and answer the items. Somebody who already waits there is one.

    The application's own assistant is not a newcomer: it is left out when its address is one of ``bot_ids``,
    or the same number as one of ``own_ids``, which ``same_number`` says (one number may be written in more
    than one way). A name that may not be read in a room (:func:`~cogno_praxis.league.names.public_name`) is
    not stored, and the person still counts. One who cannot be recorded is told to ``events`` and does not
    lose the others.

    ``subject`` is :data:`~cogno_praxis.league.records.SUBJECT_WELCOME`, or
    :data:`~cogno_praxis.league.records.SUBJECT_RECEPTION` for the check of who joins an entry group."""
    required(scope, channel, group)
    known = {bot for bot in bot_ids if bot}
    own = [number for number in own_ids if number]
    recorded: "list[QueueItem]" = []
    for member in members:
        try:
            address = member.address.strip()
            if not address or address in known or any(same_number(address, number) for number in own):
                continue
            recorded.append(await queue.add(QueueItem(
                scope=scope, channel=channel, group=group, subject=subject, key=address, contact=address,
                shown_name=public_name(member.name)), at=at))
        except Exception as exc:
            Told(events)(JOIN_FAILED, scope, channel, error=type(exc).__name__)
    return recorded


# ── the pass ─────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class WelcomeRules:
    """How a welcome is sent. It has no default.

    * ``attempts`` is how many times one is tried, and ``retry_after`` the time between two;
    * ``cut_after`` is how long a send is seen on its way before it is one that a restart cut: longer than any
      send takes;
    * ``max_names`` is how many names are said before the others are a number;
    * ``default_hour`` is the hour of a group that has none, or ``None`` when such a group has no welcome."""

    attempts: int
    retry_after: timedelta
    cut_after: timedelta
    max_names: int
    default_hour: "Optional[int]"

    def __post_init__(self) -> None:
        if any(type(n) is not int or n < 1 for n in (self.attempts, self.max_names)):
            raise ValueError("attempts and max_names are whole numbers from 1 up")
        if self.retry_after <= timedelta(0) or self.cut_after <= timedelta(0):
            raise ValueError("retry_after and cut_after are times")
        if self.default_hour is not None and (type(self.default_hour) is not int
                                              or not 0 <= self.default_hour <= 23):
            raise ValueError("default_hour is an hour of the day, or None")


class DailyWelcomeWorker:
    """Sends the welcome of each group, once a day. Two runners send it once.

    ``register(scope, channel, group, items)`` writes the people of a welcome down as contacts, after it is
    over and only with :func:`registers_newcomers`. ``muted(scope, channel, group, address)`` says who is left
    out of the welcome, because they were told to show a certificate and did not: only somebody it answers
    ``False`` for is welcomed. When it raises, nobody was greeted, and the try is over as one the room
    refused: it is made again, and with none left the people go back on the queue."""

    def __init__(self, *, queue: QueueStore, batches: BatchesStore, config: LeagueConfigStore,
                 ledger: SendLedger, sender: Sender, texts: Texts, language: str, now: Now,
                 rules: WelcomeRules,
                 register: "Optional[Callable[[str, str, str, Sequence[QueueItem]], Awaitable[Any]]]" = None,
                 muted: "Optional[Callable[[str, str, str, str], Awaitable[bool]]]" = None,
                 events: "Optional[Events]" = None,
                 new_batch_id: "Callable[[], str]" = lambda: uuid.uuid4().hex) -> None:
        texts.require(TEXTS)
        self._queue, self._batches, self._config = queue, batches, config
        self._ledger, self._sender = ledger, sender
        self._texts, self._language, self._now, self._rules = texts, language, now, rules
        self._register, self._muted, self._tell = register, muted, Told(events)
        self._new_batch_id = new_batch_id
        self._on_its_way: "dict[tuple[str, str], datetime]" = {}    # when each send was first seen
        self._unsent: "dict[str, tuple[Batch, Sent]]" = {}          # days this one booked and did not use

    async def tick(self) -> None:
        """One pass over every company. A group that fails is told to ``events`` and does not stop the
        others."""
        now = moment(self._now)
        await self._give_back(now)
        await self._open_batches(now)
        for ready in await self._queue.ready(now.isoformat()):
            if ready.subject == SUBJECT_WELCOME:
                try:
                    await self._first_try(ready, now)
                except Exception as exc:
                    self._failed(ready, type(exc).__name__)

    # ── the batches that are still open: one that waits to be tried again, or a send that was cut ─────

    async def _open_batches(self, now: datetime) -> None:
        try:
            batches = [batch for batch in await self._batches.sending() if batch.subject == SUBJECT_WELCOME]
        except Exception as exc:        # the next pass sees them, and today's welcome goes on
            self._tell(FAILED, "", attempts=0, error=type(exc).__name__)
            return
        going = {(batch.scope, batch.id) for batch in batches if not batch.next_attempt_at}
        self._on_its_way = {key: seen for key, seen in self._on_its_way.items() if key in going}
        for batch in batches:
            try:
                if batch.next_attempt_at:
                    await self._try_again(batch, batch.next_attempt_at, now)
                else:
                    await self._close_cut(batch, now)
            except Exception as exc:
                self._failed(batch, type(exc).__name__)

    async def _close_cut(self, batch: Batch, now: datetime) -> None:
        """Close a send nobody finished. Another runner may be in the middle of it, so it is only cut when it
        has been seen for ``cut_after``."""
        seen = self._on_its_way.setdefault((batch.scope, batch.id), now)
        if now - seen >= self._rules.cut_after:
            await self._close(batch, await settings(self._config, batch.scope), now, INTERRUPTED,
                              notice="team.welcome_unsure")

    async def _try_again(self, batch: Batch, due: str, now: datetime) -> None:
        """Make the next try when it is time, in the hour of the first one. Whoever joined since goes in the
        same message."""
        when = instant(due).astimezone(now.tzinfo)
        if when > now:
            return
        data = await settings(self._config, batch.scope)
        if policy_from_mapping(data).paused:
            return
        at = now.isoformat()
        if not await self._batches.claim_attempt(batch.scope, batch.id, attempts=batch.attempts, at=at):
            return
        option = welcome_option(data, batch.group, default_hour=self._rules.default_hour)
        if not option.enabled or when.date() != now.date() or now.hour != option.hour:
            await self._close(batch, data, now, HOUR_OVER, give_back=True,
                              notice="team.batch_failed" if option.enabled else "")
            return
        try:
            await self._queue.claim_batch(batch.scope, batch.channel, batch.group, SUBJECT_WELCOME,
                                          batch=batch.id, at=at)
            items = await self._queue.items_of(batch.scope, batch.id)
        except Exception:       # the room was not reached, so this was no try
            await self._batches.mark(batch.scope, batch.id, BATCH_SENDING, at=at, attempts=batch.attempts,
                                     next_attempt_at=(now + self._rules.retry_after).isoformat())
            raise
        if items:
            await self._send(replace(batch, attempts=batch.attempts + 1), items, data, now)
        else:           # everybody was erased since: there is nobody to greet, and nothing to tell the team
            await self._batches.mark(batch.scope, batch.id, BATCH_FAILED, at=at)

    # ── the first try of the day ─────────────────────────────────────────────────────────────────────

    async def _first_try(self, ready: ReadyGroup, now: datetime) -> None:
        required(ready.scope, ready.channel, ready.group)
        data = await settings(self._config, ready.scope)
        option = welcome_option(data, ready.group, default_hour=self._rules.default_hour)
        if not option.enabled or now.hour != option.hour or policy_from_mapping(data).paused:
            return
        at = now.isoformat()
        day = Sent(scope=ready.scope, channel=ready.channel, kind=SENT_WELCOME, day=at[:10],
                   ref=f"{ready.group}:{at[:10]}", sent_at=at)
        # Booked before anybody is taken from the queue: from here on no other welcome goes out today.
        if not await self._ledger.reserve(day, at=at):
            return
        batch = Batch(scope=ready.scope, id=self._new_batch_id(), channel=ready.channel, group=ready.group,
                      subject=SUBJECT_WELCOME, size=ready.n, attempts=1, created_at=at)
        self._unsent[batch.id] = batch, day
        try:
            # The claim comes first: a storage may keep a batch with its items, and with none there is no
            # batch.
            items = await self._queue.claim_batch(batch.scope, batch.channel, batch.group, SUBJECT_WELCOME,
                                                  batch=batch.id, at=at)
            if items:
                await self._batches.save(batch)
                del self._unsent[batch.id]
        finally:
            await self._give_back(now)
        if items:
            await self._send(batch, items, data, now)

    async def _give_back(self, now: datetime) -> None:
        """Undo each day this worker booked and did not use: the people first, and the day last, so that it is
        never open while somebody is still out of the queue. What fails is tried again by the next pass."""
        for batch, day in list(self._unsent.values()):
            try:
                await self._queue.release_batch(batch.scope, batch.id)
                await self._batches.mark(batch.scope, batch.id, BATCH_FAILED, at=now.isoformat())
                await self._ledger.release(day.scope, day.kind, day.ref, at=str(day.sent_at))
                del self._unsent[batch.id]
            except Exception as exc:
                self._failed(batch, type(exc).__name__)

    # ── one try ──────────────────────────────────────────────────────────────────────────────────────

    async def _send(self, batch: Batch, items: "Sequence[QueueItem]", data: "Mapping[str, Any]",
                    now: datetime) -> None:
        at = now.isoformat()
        outcome, error, names = Delivery.REFUSED, REFUSED, 0
        try:
            if self._muted is not None:
                items = [item for item in items if await self._muted(
                    batch.scope, batch.channel, batch.group, item.contact) is False]
            if not items:               # everybody is left out
                await self._batches.mark(batch.scope, batch.id, BATCH_SENT, at=at, attempts=batch.attempts)
                await self._registered(batch, data)
                return
            text, names = await self._text(batch.scope, items)
        except Exception as exc:        # nothing was sent, so it is as a refusal
            error = type(exc).__name__
        else:
            outcome = await self._to_the_group(batch, text)
        if outcome is Delivery.DELIVERED:
            # The day before the batch: a fall between the two never opens the day again.
            await self._ledger.confirm(batch.scope, SENT_WELCOME, f"{batch.group}:{at[:10]}", at=at)
            await self._batches.mark(batch.scope, batch.id, BATCH_SENT, at=at, attempts=batch.attempts)
            self._tell(WELCOMED, batch.scope, batch.channel, n=names)
            await self._registered(batch, data)
            return
        if outcome is Delivery.UNSURE:
            await self._close(batch, data, now, UNCONFIRMED, notice="team.welcome_unsure")
            return
        again = now + self._rules.retry_after
        if batch.attempts >= self._rules.attempts or (again.date(), again.hour) != (now.date(), now.hour):
            await self._close(batch, data, now, error, notice="team.batch_failed", give_back=True)
            return
        self._failed(batch, error, batch.attempts)
        # The tries are said every time: whoever joined since the last one came into the batch with none.
        await self._batches.mark(batch.scope, batch.id, BATCH_SENDING, at=at, attempts=batch.attempts,
                                 next_attempt_at=again.isoformat())

    async def _to_the_group(self, batch: Batch, text: RoomText) -> Delivery:
        return await outcome_of(self._sender.to_room(batch.scope, batch.channel, batch.group, text))

    async def _text(self, scope: str, items: "Sequence[QueueItem]") -> "tuple[RoomText, int]":
        """The greeting, and how many names it says. Everybody counts, also who has no name that may be
        said."""
        names, _ = compose_batch([name for item in items if (name := public_name(item.shown_name))],
                                 self._rules.max_names)
        if not names:
            return await self._texts.room(scope, "welcome.day_no_names", self._language), 0
        rest = len(items) - len(names)
        said = self._texts.words(self._language).people(names, rest)
        return await self._texts.room(scope, "welcome.day", self._language, names=said, n=str(rest)), len(names)

    async def _close(self, batch: Batch, data: "Mapping[str, Any]", now: datetime, error: str, *, notice: str,
                     give_back: bool = False) -> None:
        """The welcome of the day is over without a delivery. ``give_back`` is for one that surely nobody
        read: its people go back on the queue while the batch is still open, as the storage asks."""
        at = now.isoformat()
        self._failed(batch, error, batch.attempts)
        if give_back:
            await self._queue.release_batch(batch.scope, batch.id)
        await self._batches.mark(batch.scope, batch.id, BATCH_FAILED, at=at, attempts=batch.attempts)
        if notice:
            line = Sent(scope=batch.scope, channel=batch.channel, kind=SENT_TEAM_NOTICE, day=at[:10],
                        contact=team_contact(data), ref=batch.id)
            outcome = await tell_team(line, await self._texts.render(batch.scope, notice, self._language),
                                      ledger=self._ledger, sender=self._sender, at=at)
            if outcome is not None or not line.contact:
                self._tell(TEAM_TOLD, batch.scope, batch.channel,
                           outcome=outcome.value if outcome is not None else NO_CONTACT)
        await self._registered(batch, data)

    async def _registered(self, batch: Batch, data: "Mapping[str, Any]") -> None:
        """Hand over the people of a batch that is over. Whoever went back on the queue is in it no more, and
        is registered with the welcome they get."""
        if self._register is None or not registers_newcomers(data):
            return
        try:
            items = await self._queue.items_of(batch.scope, batch.id)
            if items:
                await self._register(batch.scope, batch.channel, batch.group, items)
        except Exception as exc:        # a contact that is not written down never undoes a welcome
            self._tell(JOIN_FAILED, batch.scope, batch.channel, error=type(exc).__name__)

    def _failed(self, where: "Batch | ReadyGroup", error: str, attempts: int = 0) -> None:
        self._tell(FAILED, where.scope, where.channel, attempts=attempts, error=error)
