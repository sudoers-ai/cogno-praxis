"""What the workers of this package read the same way: the clock, an instant of the storage, the
configuration, the contact of whoever runs the league, and the one notice that contact gets about one thing.

A value that cannot be read is an exception here, never an empty one: the worker stops at it, sends nothing
and says so.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any, Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery, Events, Now, Sender, outcome_of
from cogno_praxis.league.records import Sent
from cogno_praxis.league.stores import LeagueConfigStore, SendLedger

__all__ = ["REFUSED_MARK", "required", "moment", "instant", "whole", "settings", "team_contact", "digest",
           "lines_of", "book_refusal", "tell_team", "Told"]

#: What the ledger has after the ``ref`` of a send that was refused
#: (:class:`~cogno_praxis.league.stores.SendLedger`). Stored: the word does not change.
REFUSED_MARK = "|refused"


def required(*values: object) -> None:
    """Refuse a call that does not say whose it is, or where it goes."""
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise LeagueDataError("destination_required")


def moment(now: Now) -> datetime:
    """The time, which has to have its zone: the day and the hour of every limit are taken from it."""
    value = now()
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise LeagueDataError("zone_required")
    return value


def instant(value: object) -> datetime:
    """An instant as the storage gives it back. One with no zone cannot be compared with another."""
    try:
        read = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        read = None
    if read is None or read.utcoffset() is None:
        raise LeagueDataError("instant_unreadable")
    return read


def whole(value: object) -> int:
    """A count of the storage. ``None``, a word or a number below zero is not «none»."""
    if type(value) is not int or value < 0:
        raise LeagueDataError("count_unreadable")
    return value


async def settings(config: LeagueConfigStore, scope: str) -> "Mapping[str, Any]":
    """The configuration of a company, empty when it wrote none."""
    stored = await config.read(scope)
    if stored is None:
        return {}
    if not isinstance(stored.data, Mapping):
        raise LeagueDataError("config_unreadable")
    return stored.data


def team_contact(data: "Mapping[str, Any]") -> str:
    """The contact the ``owner_alert`` block names, or ``""``."""
    block = data.get("owner_alert")
    contact = block.get("contact_id") if isinstance(block, Mapping) else None
    # The id of a chat may be stored as a number.
    return str(contact or "") if isinstance(contact, str) or type(contact) is int else ""


def digest(text: str) -> str:
    """The first 12 hex digits of a sha256: how a line of the ledger tells one person from another without
    saying who. Stored: its length does not change."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


async def lines_of(ledger: SendLedger, scope: str, kind: str) -> "list[Sent]":
    """The lines of one kind. A ledger that answers anything else, or the lines of another company, was not
    read."""
    lines = await ledger.of_kind(scope, kind)
    if not isinstance(lines, list) or not all(
            isinstance(line, Sent) and line.scope == scope and line.kind == kind for line in lines):
        raise LeagueDataError("ledger_unreadable")
    return lines


async def book_refusal(ledger: SendLedger, line: Sent, *, at: str, mark: str = REFUSED_MARK) -> None:
    """Write down that the send reserved at ``at`` did not arrive, or why else it is over, so that it may be
    tried again."""
    await ledger.record(replace(line, ref=line.ref + mark), at=at)
    await ledger.release(line.scope, line.kind, line.ref, at=at)


class Told:
    """:data:`~cogno_praxis.league.ports.Events` with the company and the channel already said."""

    def __init__(self, events: "Optional[Events]") -> None:
        self._events = events

    def __call__(self, event: str, scope: str, channel: str = "", **fields: object) -> None:
        if self._events is not None:
            self._events(event, {"scope": scope, "channel": channel, **fields})


async def tell_team(line: Sent, text: str, *, ledger: SendLedger, sender: Sender,
                    at: str) -> "Optional[Delivery]":
    """Send ``text`` to the contact of ``line``, once for its ``ref``. ``None`` when nothing was sent: the
    notice was already booked, by this runner or by another, or the company names no contact.

    The line is booked before the send, and it stays as it is when the notice does not arrive: one notice,
    one try."""
    if not await ledger.reserve(line, at=at) or not line.contact:
        return None
    outcome = await outcome_of(sender.to_contact(line.scope, line.contact, text))
    if outcome is Delivery.DELIVERED:
        await ledger.confirm(line.scope, line.kind, line.ref, at=at)
    return outcome
