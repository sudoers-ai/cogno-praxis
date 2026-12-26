"""How a periodic run sends a private notice once: what the ledger of sends already says, and one send. Internal.

A send is booked before it is made (:meth:`~cogno_praxis.league.stores.SendLedger.reserve`), so of two runs one
sends. A booking with no answer after it is a send nobody knows the end of, and it is never made again.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import replace
from datetime import datetime
from typing import Any, Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery, Now, outcome_of
from cogno_praxis.league.records import Sent
from cogno_praxis.league.stores import LeagueConfigStore, SendLedger

__all__ = ["REFUSED_MARK", "NO_CHANNEL", "time_of", "config_of", "lines_of", "instant", "Lines", "deliver"]

#: What the line of a refused try has after the ``ref`` of the send. Stored: the word does not change.
REFUSED_MARK = "|refused"
#: The channel of a line that has none. Stored too.
NO_CHANNEL = "-"


def time_of(scope: object, now: Now) -> datetime:
    """The time of a run over one company. Without a company or a zone there is no run."""
    at = now()
    if not (isinstance(scope, str) and scope.strip()) or at.utcoffset() is None:
        raise LeagueDataError("a run belongs to a company, and its time has a zone")
    return at


async def config_of(store: LeagueConfigStore, scope: str) -> "dict[str, Any]":
    """The configuration of a company, empty when it has none."""
    stored = await store.read(scope)
    if stored is None:
        return {}
    if stored.scope != scope or not isinstance(stored.data, dict):
        raise LeagueDataError("config_unreadable")
    return stored.data


async def lines_of(ledger: SendLedger, scope: str, kind: str) -> "list[Sent]":
    """The lines of one kind. With one of another company among them, the ledger was not read."""
    lines = await ledger.of_kind(scope, kind)
    if any(line.scope != scope for line in lines):
        raise LeagueDataError("ledger_unreadable")
    return lines


def instant(stored: str, now: datetime) -> datetime:
    """A stored instant, comparable with ``now``. One without a zone is in the zone of ``now``."""
    when = datetime.fromisoformat(stored)
    return when.replace(tzinfo=now.tzinfo) if when.tzinfo is None else when


class Lines:
    """What the lines of one kind (:func:`lines_of`) say, read once in a run. ``grace_s`` is how long a booking
    without an answer may still be the send of another run."""

    def __init__(self, lines: "Iterable[Sent]", *, now: datetime, grace_s: float = 0) -> None:
        self._now, self._grace_s = now, grace_s
        self._lines: "dict[str, Sent]" = {}
        self._refused: "dict[str, set[str]]" = {}
        for line in lines:
            if line.ref.endswith(REFUSED_MARK):
                self._refused.setdefault(line.ref.removesuffix(REFUSED_MARK), set()).add(line.day)
            else:
                self._lines[line.ref] = line

    def told(self, ref: str) -> bool:
        """Whether it is known to have arrived."""
        line = self._lines.get(ref)
        return line is not None and line.ok

    def gone(self, ref: str) -> "Optional[bool]":
        """``True``: it was sent, or cut short, and it is never sent again. ``False``: another run may have it in
        hand. ``None``: there is no try to speak of."""
        line = self._lines.get(ref)
        if line is None:
            return None
        return line.ok or line.sent_at is None or (
            self._now - instant(line.sent_at, self._now)).total_seconds() > self._grace_s

    def in_hand(self) -> int:
        """How many messages of today may be on their way: booked, with no answer, and not cut short."""
        today = self._now.date().isoformat()
        return sum(line.day == today and self.gone(ref) is False for ref, line in self._lines.items())

    def days_refused(self, ref: str) -> int:
        return len(self._refused.get(ref, ()))

    def refused_today(self, ref: str) -> bool:
        return self._now.date().isoformat() in self._refused.get(ref, ())


async def deliver(ledger: SendLedger, line: Sent, send: "Callable[[], Awaitable[object]]", *, at: str,
                  tried: "Callable[[Delivery], None]", repeat_unsure: bool, again: bool) -> "Optional[Delivery]":
    """Book ``line``, send, and write down what became of it. ``None`` when another run had booked it: nothing
    was sent. ``tried`` hears the outcome before anything is written, so a ledger that fails then does not
    hide that a message left.

    With ``again`` a refusal frees the booking and leaves a line of its own, so another day tries again.
    Without it the booking stays: one try for each ``ref``. ``repeat_unsure`` takes an answer that was lost for
    a refusal."""
    if not await ledger.reserve(line, at=at):
        return None
    outcome = await outcome_of(send())
    if outcome is Delivery.UNSURE and repeat_unsure is True:
        outcome = Delivery.REFUSED
    tried(outcome)
    if outcome is Delivery.DELIVERED:
        await ledger.confirm(line.scope, line.kind, line.ref, at=at)
    elif outcome is Delivery.REFUSED and again:
        await ledger.record(replace(line, ref=line.ref + REFUSED_MARK), at=at)
        await ledger.release(line.scope, line.kind, line.ref, at=at)
    return outcome
