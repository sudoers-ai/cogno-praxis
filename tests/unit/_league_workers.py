"""The least of an application that the workers of the league need, for their tests: the stores in memory, as
``cogno_praxis.league.stores`` describes them, channels that write down what they were asked to send, and a
clock that only moves when it is told to.

Every store has ``fails``, the names of the calls that raise, so a test can take one away.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from cogno_praxis.league import memory
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    BATCH_SENDING, BATCH_SENT, SENT_UNCAPPED, WAIT_JOINED, WAIT_OPEN, WAIT_TOLD, Batch, Member, QueueItem,
    ReadyGroup, Room, Sent, StoredConfig, Term,
)

ZONE = timezone(timedelta(hours=-5))
SCOPE = "scope-1"
CHANNEL = "whatsapp"


class Down(Exception):
    """A storage that did not answer."""


class Clock:
    def __init__(self, when: "datetime | None" = None) -> None:
        self.when = when or datetime(2031, 5, 6, 14, 0, tzinfo=ZONE)
        self.slept: "list[float]" = []

    def __call__(self) -> datetime:
        return self.when

    def ahead(self, **span: float) -> datetime:
        self.when += timedelta(**span)
        return self.when

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.when += timedelta(seconds=seconds)


class Heard(list):
    """What ``events`` was told."""

    def __call__(self, event: str, fields) -> None:
        self.append((event, dict(fields)))

    def of(self, event: str) -> "list[dict]":
        return [fields for name, fields in self if name == event]


class _Store:
    def __init__(self) -> None:
        self.fails: "set[str]" = set()

    def _up(self, name: str) -> None:
        if name in self.fails:
            raise Down


class Config(_Store):
    def __init__(self, data=None, scope: str = SCOPE) -> None:
        super().__init__()
        self.by_scope = {} if data is None else {scope: data}

    async def read(self, scope: str):
        self._up("read")
        data = self.by_scope.get(scope)
        return None if data is None else StoredConfig(scope=scope, data=data)


class Members(_Store):
    def __init__(self, *members: Member) -> None:
        super().__init__()
        self.all, self.terms = list(members), {}

    async def by_hero(self, scope: str, hero: int):
        self._up("by_hero")
        return next((m for m in self.all if (m.scope, m.hero) == (scope, hero)), None)

    async def by_contact(self, scope: str, contact: str):
        self._up("by_contact")
        return next((m for m in self.all if (m.scope, m.contact) == (scope, contact)), None)

    async def term_of(self, scope: str, hero: int) -> "Term | None":
        self._up("term_of")
        return self.terms.get((scope, hero))


class Rooms(_Store):
    def __init__(self, *rooms: Room) -> None:
        super().__init__()
        self.all = list(rooms)

    async def list(self, scope: str, *, title=None, channel=None, state=None, course=None):
        self._up("list")
        return [r for r in self.all if r.scope == scope and state in (None, r.state)]


class Waits(_Store):
    def __init__(self) -> None:
        super().__init__()
        self.all: list = []

    def _of(self, scope, title, channel) -> list:
        return [w for w in self.all if (w.scope, w.title, w.channel) == (scope, title, channel)]

    async def enroll(self, rec):
        self._up("enroll")
        for wait in self.all:
            if (wait.scope, wait.contact, wait.channel) == (rec.scope, rec.contact, rec.channel):
                if (wait.state, wait.title) == (WAIT_OPEN, rec.title):
                    return wait
                self.all.remove(wait)
                break
        self.all.append(rec)
        return rec

    async def waiting(self, scope, title, channel):
        self._up("waiting")
        return sorted((w for w in self._of(scope, title, channel) if w.state == WAIT_OPEN),
                      key=lambda w: (w.since or "~", w.hero))

    def _change(self, scope, hero, title, channel, **new):
        for wait in self._of(scope, title, channel):
            if wait.hero == hero:
                self.all[self.all.index(wait)] = changed = replace(wait, **new)
                return changed
        return None

    async def mark_told(self, scope, hero, title, channel, *, room, at):
        self._up("mark_told")
        return self._change(scope, hero, title, channel, state=WAIT_TOLD, room=room, told_at=at)

    async def mark_joined(self, scope, hero, title, channel, *, at):
        return self._change(scope, hero, title, channel, state=WAIT_JOINED, joined_at=at)

    async def occupancy(self, scope, title, channel, room):
        self._up("occupancy")
        return sum(w.room == room and w.state in (WAIT_TOLD, WAIT_JOINED) for w in self._of(scope, title, channel))


def over_memory(world):
    """The queue, the batches and the sends of a world kept by the stores of ``league.memory``."""
    world.batches, world.ledger = memory.InMemoryBatchesStore(), memory.InMemorySendLedger()
    world.queue = memory.InMemoryQueueStore(world.batches)
    return world


async def stopped_before_the_save(world, tick):
    """One tick of a process that stops when it has the people and before it saves their batch."""
    async def stops(rec):
        raise SystemExit
    kept, world.batches.save = world.batches.save, stops
    try:
        await tick()
    except SystemExit:
        world.batches.save = kept
        return
    raise AssertionError("nothing was taken")


class Ledger(_Store):
    def __init__(self) -> None:
        super().__init__()
        self.lines: "list[Sent]" = []

    def of(self, kind: str) -> "list[Sent]":
        return [line for line in self.lines if line.kind == kind]

    def _add(self, rec: Sent, at: str, ok: bool) -> Sent:
        self.lines.append(replace(rec, id=len(self.lines) + 1, ok=ok, sent_at=at))
        return self.lines[-1]

    async def count_day(self, scope, day):
        self._up("count_day")
        return sum(1 for line in self.lines
                   if line.scope == scope and line.day == day and line.ok and line.kind not in SENT_UNCAPPED)

    async def last_at(self, scope):
        self._up("last_at")
        return max((line.sent_at for line in self.lines
                    if line.scope == scope and line.kind not in SENT_UNCAPPED),
                   key=datetime.fromisoformat, default=None)

    async def record(self, rec, *, at):
        self._up("record")
        return self._add(rec, at, rec.ok)

    async def reserve(self, rec, *, at):
        self._up("reserve")
        if any((line.scope, line.kind, line.ref) == (rec.scope, rec.kind, rec.ref) for line in self.lines):
            return False
        self._add(rec, at, False)
        return True

    async def confirm(self, scope, kind, ref, *, at):
        self._up("confirm")
        self.lines = [replace(line, ok=True, sent_at=at) if (line.scope, line.kind, line.ref) == (scope, kind, ref)
                      else line for line in self.lines]

    async def release(self, scope, kind, ref, *, at):
        self._up("release")
        self.lines = [line for line in self.lines
                      if (line.scope, line.kind, line.ref, line.ok, line.sent_at) != (scope, kind, ref, False, at)]

    async def was_told(self, scope, kind, ref):
        self._up("was_told")
        return any((line.scope, line.kind, line.ref, line.ok) == (scope, kind, ref, True) for line in self.lines)

    async def of_kind(self, scope, kind):
        self._up("of_kind")
        return [line for line in self.lines if (line.scope, line.kind) == (scope, kind)]


class Batches(_Store):
    def __init__(self) -> None:
        super().__init__()
        self.all: "dict[tuple[str, str], Batch]" = {}
        self.saved: "list[Batch]" = []
        self.marks: "list[tuple]" = []

    async def save(self, rec: Batch) -> Batch:
        self._up("save")
        self.saved.append(rec)
        self.all[(rec.scope, rec.id)] = replace(rec, created_at=None)
        return rec

    async def sending(self) -> "list[Batch]":
        self._up("sending")
        return [batch for batch in self.all.values() if batch.state == BATCH_SENDING]

    async def mark(self, scope, batch, state, *, at, attempts=None, next_attempt_at=None):
        self._up("mark")
        self.marks.append((batch, state, attempts))
        kept = self.all.get((scope, batch))
        if kept is None:
            return None
        self.all[(scope, batch)] = replace(
            kept, state=state, attempts=kept.attempts if attempts is None else attempts,
            next_attempt_at=next_attempt_at, sent_at=at if state == BATCH_SENT else kept.sent_at)
        return self.all[(scope, batch)]

    async def claim_attempt(self, scope, batch, *, attempts, at):
        self._up("claim_attempt")
        kept = self.all.get((scope, batch))
        if (kept is None or kept.state != BATCH_SENDING or kept.attempts != attempts or not kept.next_attempt_at
                or datetime.fromisoformat(kept.next_attempt_at) > datetime.fromisoformat(at)):
            return False
        self.all[(scope, batch)] = replace(kept, attempts=attempts + 1, next_attempt_at=None)
        return True


class Queue(_Store):
    """A batch that no store has yet is opened by the claim, as in a storage that keeps it with its items."""

    def __init__(self, batches: Batches) -> None:
        super().__init__()
        self.batches, self.items = batches, []

    @staticmethod
    def _key(item):
        return item.scope, item.channel, item.group, item.subject

    async def add(self, rec: QueueItem, *, at):
        self._up("add")
        if not rec.key.strip() or rec.batch is not None:
            raise ValueError("an item that is added has a key and is in no batch")
        for item in self.items:
            if item.batch is None and (self._key(item), item.key) == (self._key(rec), rec.key):
                return item
        self.items.append(replace(rec, id=len(self.items) + 1, batch=None, received_at=at))
        return self.items[-1]

    def waiting(self, subject: "str | None" = None) -> "list[QueueItem]":
        return [item for item in self.items if item.batch is None and subject in (None, item.subject)]

    async def ready(self, at):
        self._up("ready")
        groups: dict = {}
        for item in self.waiting():
            if datetime.fromisoformat(item.received_at) <= datetime.fromisoformat(at):
                groups.setdefault(self._key(item), []).append(item.received_at)
        return [ReadyGroup(*key, first=min(times), last=max(times), n=len(times))
                for key, times in sorted(groups.items())]

    async def claim_batch(self, scope, channel, group, subject, *, batch, at):
        self._up("claim_batch")
        taken = []
        for k, item in enumerate(self.items):
            if item.batch is None and self._key(item) == (scope, channel, group, subject):
                self.items[k] = replace(item, batch=batch)
                taken.append(self.items[k])
        if taken and (scope, batch) not in self.batches.all:
            self.batches.all[(scope, batch)] = Batch(scope=scope, id=batch, channel=channel, group=group,
                                                     subject=subject, size=len(taken))
        return taken

    async def items_of(self, scope, batch):
        self._up("items_of")
        return [item for item in self.items if (item.scope, item.batch) == (scope, batch)]

    async def release_batch(self, scope, batch):
        self._up("release_batch")
        kept = self.batches.all.get((scope, batch))
        if kept is not None and kept.state != BATCH_SENDING:
            return 0
        back = 0
        for k, item in enumerate(self.items):
            if (item.scope, item.batch) == (scope, batch) and not any(
                    (self._key(other), other.key) == (self._key(item), item.key) for other in self.waiting()):
                self.items[k] = replace(item, batch=None)
                back += 1
        return back


class Outbox:
    """The channels. ``answers`` are what the next sends come to, in order, and then ``always``; one that is an
    exception is raised. ``before`` is called with each send before it is answered."""

    def __init__(self, always: object = Delivery.DELIVERED) -> None:
        self.sent: "list[tuple]" = []
        self.answers: list = []
        self.always = always
        self.before: "Callable[[tuple], None]" = lambda sent: None

    async def _answer(self, *sent):
        self.before(sent)
        self.sent.append(sent)
        answer = self.answers.pop(0) if self.answers else self.always
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def to_contact(self, scope, contact, text):
        return await self._answer("contact", scope, contact, text)

    async def to_address(self, scope, channel, group, address, text):
        return await self._answer("address", scope, channel, group, address, text)

    async def to_room(self, scope, channel, group, text):
        return await self._answer("room", scope, channel, group, text)

    def to(self, way: str) -> "list[tuple]":
        return [sent for sent in self.sent if sent[0] == way]


def lowest(low: float, high: float) -> float:
    """A draw that is always the least."""
    return low
