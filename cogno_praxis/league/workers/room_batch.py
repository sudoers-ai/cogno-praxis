"""The reply to a room: one message for everybody who pasted a certificate there in the last moments.

The application puts each entry on the queue and calls :meth:`RoomBatchWorker.tick` every few seconds::

    from cogno_praxis.league.workers.room_batch import BatchRules, RoomBatchWorker

    rules = BatchRules(attempts=2, retry_after=timedelta(seconds=45), cut_after=timedelta(minutes=2))
    worker = RoomBatchWorker(queue=queue, batches=batches, config=config, ledger=ledger, sender=sender,
                             texts=texts, language="en", now=now, rules=rules, packages=packages,
                             gallery=partial(send_gallery_item, rules=gallery_rules, ledger=ledger,
                                             sender=sender))
    await worker.tick()

**When.** A group is replied to when nobody else arrived for a while, or when the first one has waited enough
(``batch`` in the configuration, :func:`~cogno_praxis.league.entry.batch_due`). Everybody who may be named is,
up to a number, and the message carries one link to the private chat.

**The packages first.** While the company sends them in private
(:class:`~cogno_praxis.league.workers.packages.PackageSender`), each member gets theirs before the room is
told, and the message says so in place of the link. When one is not known to have arrived the link stays, and
when one has to wait its turn the whole reply waits.

**One reply, one send.** A try is written down before it is made. One that surely did not arrive is made
again, ``attempts`` times in all, and then the team is told. One whose answer was lost, or that a restart cut,
is not: the room may have read it, so the batch is closed and the team is asked to look.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import LeaguePolicy, batch_due, compose_batch, policy_from_mapping
from cogno_praxis.league.names import public_name
from cogno_praxis.league.ports import Delivery, Events, Now, RoomText, Sender, outcome_of
from cogno_praxis.league.private_link import private_link
from cogno_praxis.league.records import (
    BATCH_FAILED, BATCH_SENDING, BATCH_SENT, MEMBER_DECISIONS, QUEUE_SUBJECTS, SENT_TEAM_NOTICE,
    SUBJECT_CERTIFICATE, SUBJECT_RECEPTION, SUBJECT_WELCOME, Batch, QueueItem, ReadyGroup, Sent,
)
from cogno_praxis.league.stores import BatchesStore, LeagueConfigStore, QueueStore, SendLedger
from cogno_praxis.league.texts import Texts, TextSpec, shared
from cogno_praxis.league.workers._base import (
    Told, instant, moment, required, settings, team_contact, tell_team,
)
from cogno_praxis.league.workers.packages import PackageSender

__all__ = [
    "TEXTS", "SENT", "FAILED", "TEAM_TOLD", "NO_WORKER", "GALLERY_FAILED",
    "BatchRules", "RoomBatchWorker",
]

TEXTS = (
    TextSpec("batch.room", "room", ("names", "link"), editable=True),
    TextSpec("batch.room_no_link", "room", ("names",)),
    TextSpec("batch.room_sent_private", "room", ("names",), editable=True),
    TextSpec("batch.room_sent_private_short", "room", ("names",), editable=True),
    TextSpec("batch.touch_phrase", "private"),
    TextSpec("team.batch_unsure", "team"),
    *shared("team.batch_failed"),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears, always with ``scope`` and ``channel``: a reply was
#: delivered (``n``, the people of the batch, and ``names``, the ones it says); one was not, or a group failed
#: (``attempts``, ``error``); the team was told (``outcome``, or :data:`NO_CONTACT`); the queue has something
#: no worker takes (``subject``), said once; what comes after a reply failed (``error``).
SENT = "batch_sent"
FAILED = "batch_failed"
TEAM_TOLD = "batch_team_told"
NO_WORKER = "batch_no_worker"
GALLERY_FAILED = "batch_gallery_failed"

#: The ``error`` of a reply that ended without an exception: the channel refused it, its answer was lost, or a
#: restart cut it.
REFUSED, UNCONFIRMED, INTERRUPTED = "refused", "unconfirmed", "interrupted"
#: The ``outcome`` of a notice to a team that has no contact.
NO_CONTACT = "no_contact"
#: The ``subject`` of an item of the queue that is not one of the league's.
UNKNOWN = "unknown"


@dataclass(frozen=True)
class BatchRules:
    """How a reply is sent. It has no default.

    * ``attempts`` is how many times one is tried, and ``retry_after`` the time between two;
    * ``cut_after`` is how long a try is seen on its way before it is one that a restart cut: longer than a
      try takes, its packages with it."""

    attempts: int
    retry_after: timedelta
    cut_after: timedelta

    def __post_init__(self) -> None:
        if type(self.attempts) is not int or self.attempts < 1:
            raise ValueError("attempts is a whole number from 1 up")
        if self.retry_after <= timedelta(0) or self.cut_after <= timedelta(0):
            raise ValueError("retry_after and cut_after are times")


class RoomBatchWorker:
    """Replies to the rooms. Two runners send each reply once.

    ``packages`` sends the package of each member in private; without it the room always has the link.
    ``gallery`` is called after a reply is delivered, with ``scope``, ``channel``, ``group``, ``data``,
    ``policy`` and ``now``
    (:func:`cogno_praxis.league.gallery.send_gallery_item`), and nothing it does undoes the reply.

    ``repeat_unsure=True`` is weaker, and is for an application that already works that way: a try whose
    answer was lost is made again as if it had not arrived, and one that a restart cut is made again at once.
    The room may read the reply twice, and two runners at a time send it twice."""

    def __init__(self, *, queue: QueueStore, batches: BatchesStore, config: LeagueConfigStore,
                 ledger: SendLedger, sender: Sender, texts: Texts, language: str, now: Now, rules: BatchRules,
                 packages: "Optional[PackageSender]" = None,
                 gallery: "Optional[Callable[..., Awaitable[Any]]]" = None, events: "Optional[Events]" = None,
                 new_batch_id: "Callable[[], str]" = lambda: uuid.uuid4().hex,
                 repeat_unsure: bool = False) -> None:
        texts.require(TEXTS)
        self._queue, self._batches, self._config = queue, batches, config
        self._ledger, self._sender = ledger, sender
        self._texts, self._language, self._now, self._rules = texts, language, now, rules
        self._packages, self._gallery, self._tell = packages, gallery, Told(events)
        self._new_batch_id, self._repeat_unsure = new_batch_id, repeat_unsure is True
        self._on_its_way: "dict[tuple[str, str], datetime]" = {}    # when each try was first seen
        self._refused: "set[tuple[str, str]]" = set()               # what NO_WORKER already said

    async def tick(self) -> None:
        """One pass over every company: the batches that are still open, and then the groups that are due. One
        that fails is told to ``events`` and does not stop the others."""
        now = moment(self._now)
        await self._open_batches(now)
        for ready in await self._queue.ready(now.isoformat()):
            if self._is_ours(ready):
                try:
                    await self._close_group(ready, now)
                except Exception as exc:
                    self._failed(ready, type(exc).__name__)

    def _is_ours(self, where: "Batch | ReadyGroup") -> bool:
        """Whether an item is a certificate, the one thing this reply is for. The welcome and the reception
        have their own workers; anything else has none, and is said once for each company."""
        if where.subject == SUBJECT_CERTIFICATE:
            return True
        subject = where.subject if where.subject in QUEUE_SUBJECTS else UNKNOWN
        if subject not in (SUBJECT_WELCOME, SUBJECT_RECEPTION) \
                and (where.scope, subject) not in self._refused:
            self._refused.add((where.scope, subject))
            self._tell(NO_WORKER, where.scope, where.channel, subject=subject)
        return False

    # ── a group that is due ──────────────────────────────────────────────────────────────────────────

    async def _close_group(self, ready: ReadyGroup, now: datetime) -> None:
        required(ready.scope, ready.channel, ready.group)
        policy = policy_from_mapping(await settings(self._config, ready.scope))
        if not batch_due(instant(ready.first), instant(ready.last), now, policy.quiet_s, policy.max_s):
            return
        at = now.isoformat()
        # The claim comes first: a storage may keep a batch with its items, and with none there is no batch.
        name = self._new_batch_id()
        items = await self._queue.claim_batch(ready.scope, ready.channel, ready.group, SUBJECT_CERTIFICATE,
                                              batch=name, at=at)
        if items:
            # Its first try is due now, so whoever makes it has to take it first, as any other.
            batch = await self._batches.save(Batch(
                scope=ready.scope, id=name, channel=ready.channel, group=ready.group,
                subject=SUBJECT_CERTIFICATE, size=len(items), created_at=at, next_attempt_at=at))
            await self._try(batch, now, newcomers=False)

    # ── the batches that are still open ──────────────────────────────────────────────────────────────

    async def _open_batches(self, now: datetime) -> None:
        batches = [batch for batch in await self._batches.sending() if self._is_ours(batch)]
        going = {(batch.scope, batch.id) for batch in batches if not batch.next_attempt_at}
        self._on_its_way = {key: seen for key, seen in self._on_its_way.items() if key in going}
        for batch in batches:
            try:
                if not batch.next_attempt_at:
                    await self._cut(batch, now)
                elif instant(batch.next_attempt_at) <= now:
                    # Whoever arrived since the last try goes in the same message. A batch that waits for its
                    # packages takes nobody else in, or it would never end.
                    await self._try(batch, now, newcomers=batch.attempts > 0)
            except Exception as exc:
                self._failed(batch, type(exc).__name__, batch.attempts)

    async def _cut(self, batch: Batch, now: datetime) -> None:
        """A try nobody finished. Another runner may be in the middle of it, so it is only cut when it has
        been seen for ``cut_after``. With no try counted nothing was sent: the people were taken and the batch
        was not written down, so they go back and the group is replied to again."""
        if self._repeat_unsure:
            again = replace(batch, attempts=max(0, batch.attempts - 1), next_attempt_at=now.isoformat())
            await self._mark(again, BATCH_SENDING, now, again.next_attempt_at)
            await self._try(again, now, newcomers=True)
        elif now - self._on_its_way.setdefault((batch.scope, batch.id), now) < self._rules.cut_after:
            return
        elif not batch.attempts:
            await self._queue.release_batch(batch.scope, batch.id)
            await self._mark(batch, BATCH_FAILED, now)
        else:
            await self._give_up(batch, await settings(self._config, batch.scope), now, INTERRUPTED,
                                "team.batch_unsure")

    # ── one try ──────────────────────────────────────────────────────────────────────────────────────

    async def _try(self, batch: Batch, now: datetime, *, newcomers: bool) -> None:
        at = now.isoformat()
        if not await self._batches.claim_attempt(batch.scope, batch.id, attempts=batch.attempts, at=at):
            return
        later = (now + self._rules.retry_after).isoformat()
        try:
            if newcomers:
                await self._queue.claim_batch(batch.scope, batch.channel, batch.group, SUBJECT_CERTIFICATE,
                                              batch=batch.id, at=at)
            items = await self._queue.items_of(batch.scope, batch.id)
            data = await settings(self._config, batch.scope)
            key, wait = await self._in_private(batch, items, data, now)
        except Exception:       # the room was not reached, so this was no try
            await self._mark(batch, BATCH_SENDING, now, later)
            raise
        if not items:           # everybody was erased since: there is nobody to reply to
            await self._mark(batch, BATCH_SENT, now)
            return
        if wait is not None:
            await self._mark(batch, BATCH_SENDING, now, (now + wait).isoformat())
            return
        policy = policy_from_mapping(data)
        made = replace(batch, attempts=batch.attempts + 1)
        outcome, error = Delivery.REFUSED, REFUSED
        names, rest = compose_batch([name for item in items if (name := public_name(item.shown_name))],
                                    policy.max_names)
        try:
            text = await self._text(batch, key, self._texts.words(self._language).people(names, rest), data)
        except Exception as exc:        # nothing was sent, so it is as a refusal
            error = type(exc).__name__
        else:
            outcome = await self._to_room(batch, text)
            error = UNCONFIRMED if outcome is Delivery.UNSURE else REFUSED
        if outcome is Delivery.DELIVERED:
            await self._mark(made, BATCH_SENT, now)
            self._tell(SENT, batch.scope, batch.channel, n=len(items), names=len(names))
            await self._after(batch, data, policy, now)
        elif outcome is Delivery.UNSURE and not self._repeat_unsure:
            await self._give_up(made, data, now, error, "team.batch_unsure")
        elif made.attempts >= self._rules.attempts:
            await self._give_up(made, data, now, error, "team.batch_failed")
        else:
            self._failed(made, error, made.attempts)
            await self._mark(made, BATCH_SENDING, now, later)

    async def _mark(self, batch: Batch, state: str, now: datetime, next_at: "Optional[str]" = None) -> None:
        """Write what became of a batch. The tries are said every time: whoever arrived since the last one
        came into the batch with none."""
        await self._batches.mark(batch.scope, batch.id, state, at=now.isoformat(), attempts=batch.attempts,
                                 next_attempt_at=next_at)

    async def _in_private(self, batch: Batch, items: "Sequence[QueueItem]", data: "Mapping[str, Any]",
                          now: datetime) -> "tuple[str, Optional[timedelta]]":
        """Send each member their package, and answer the text of the room that has no link, or ``""`` for the
        one with it: the company does not work that way, a package is not known to have arrived, or a
        certificate made nobody a member. The second value is how long one has to wait. The ledger sends no
        package twice, however many times the reply is tried."""
        if self._packages is None or not self._packages.enabled(data):
            return "", None
        everybody, invited = True, True
        for item in items:
            if item.outcome not in MEMBER_DECISIONS or not item.contact:
                everybody = False
                continue
            sent = await self._packages.deliver(batch.scope, batch.channel, item.contact,
                                                ref=f"{batch.id}:{item.key}", data=data, now=now)
            if sent.outcome is None:
                return "", sent.wait
            everybody = everybody and sent.outcome is Delivery.DELIVERED
            invited = invited and sent.invitation
        if not everybody:
            return "", None
        return "batch.room_sent_private" if invited else "batch.room_sent_private_short", None

    async def _text(self, batch: Batch, key: str, names: str, data: "Mapping[str, Any]") -> RoomText:
        scope, language = batch.scope, self._language
        if key:
            return await self._texts.room(scope, key, language, names=names)
        phrase = await self._texts.render(scope, "batch.touch_phrase", language)
        link = private_link(batch.channel, dict(data), batch.subject, phrase=phrase)
        if link:
            return await self._texts.room(scope, "batch.room", language, names=names, link=link)
        return await self._texts.room(scope, "batch.room_no_link", language, names=names)

    async def _to_room(self, batch: Batch, text: RoomText) -> Delivery:
        return await outcome_of(self._sender.to_room(batch.scope, batch.channel, batch.group, text))

    async def _after(self, batch: Batch, data: "Mapping[str, Any]", policy: LeaguePolicy,
                     now: datetime) -> None:
        if self._gallery is not None:
            try:
                await self._gallery(scope=batch.scope, channel=batch.channel, group=batch.group, data=data,
                                    policy=policy, now=now)
            except Exception as exc:
                self._tell(GALLERY_FAILED, batch.scope, batch.channel, error=type(exc).__name__)

    # ── the end of one that was not delivered ────────────────────────────────────────────────────────

    async def _give_up(self, batch: Batch, data: "Mapping[str, Any]", now: datetime, error: str,
                       notice: str) -> None:
        """Close the batch and tell the team, once for each batch."""
        self._failed(batch, error, batch.attempts)
        await self._mark(batch, BATCH_FAILED, now)
        at = now.isoformat()
        line = Sent(scope=batch.scope, channel=batch.channel, kind=SENT_TEAM_NOTICE, day=at[:10],
                    contact=team_contact(data), ref=batch.id)
        outcome = await tell_team(line, await self._texts.render(batch.scope, notice, self._language),
                                  ledger=self._ledger, sender=self._sender, at=at)
        if outcome is not None or not line.contact:
            self._tell(TEAM_TOLD, batch.scope, batch.channel,
                       outcome=outcome.value if outcome is not None else NO_CONTACT)

    def _failed(self, where: "Batch | ReadyGroup", error: str, attempts: int = 0) -> None:
        self._tell(FAILED, where.scope, where.channel, attempts=attempts, error=error)
