"""What the league asks of the application besides its storage: the channels, the token book, the clock and
the log.

Nothing here has an implementation. A message goes out through a :class:`Sender`, tokens move through an
:class:`EconomyPort`, the time is a :data:`Now` the caller passes, and what happened is told to
:data:`Events`, which the application writes down in its own words.

:func:`outcome_of` is the one reading of a send: one that raises, or answers anything but a
:class:`Delivery`, is :attr:`Delivery.UNSURE`, because the message may have arrived::

    from cogno_praxis.league.ports import Delivery, outcome_of

    if await outcome_of(sender.to_contact(scope, contact, text)) is Delivery.DELIVERED:
        await ledger.confirm(scope, kind, ref, at=at)
"""

from __future__ import annotations

import enum
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any, NewType, Protocol

__all__ = ["RoomText", "Now", "Events", "Delivery", "Sender", "EconomyPort", "outcome_of"]

#: A text that may be read by a whole room. Only :func:`cogno_praxis.league.texts.room_text` makes one, after
#: it has checked that no code in it belongs to one person and that it invites nobody to a group.
RoomText = NewType("RoomText", str)
#: The time, with its zone. No module of the package reads the clock itself.
Now = Callable[[], datetime]
#: Hears of what happened, as a closed word and its closed fields: never a text somebody wrote. It must not
#: raise.
Events = Callable[[str, Mapping[str, object]], None]


class Delivery(enum.Enum):
    """What became of one message."""

    DELIVERED = "delivered"
    REFUSED = "refused"    # it did not arrive: sending it again repeats nothing
    UNSURE = "unsure"      # the answer was lost: only the waiting list sends it again on its own


class Sender(Protocol):
    """The application's channels. A call that raises counts as :attr:`Delivery.UNSURE`, by
    :func:`outcome_of`."""

    async def to_contact(self, scope: str, contact: str, text: str) -> Delivery:
        """A private message to a person the application knows."""

    async def to_address(self, scope: str, channel: str, group: str, address: str, text: str) -> Delivery:
        """A private message to somebody met in a group, which says what connection to use."""

    async def to_room(self, scope: str, channel: str, group: str, text: RoomText) -> Delivery:
        """A message everybody in the group reads."""


class EconomyPort(Protocol):
    """The token book of a company, and the lock under which one hero's credits are booked."""

    def ledger(self, scope: str) -> Any:
        """The ledger :mod:`cogno_praxis.league.book` writes on."""

    def hero_lock(self, scope: str, hero: int) -> "AbstractAsyncContextManager[None]":
        """Held around each operation of the member who pays, as :mod:`cogno_praxis.league.book` asks."""


async def outcome_of(send: "Awaitable[object]") -> Delivery:
    """Await one call of a :class:`Sender` and say what became of it. It never raises for a send that failed;
    a task that is cancelled is still cancelled."""
    try:
        answer = await send
    except Exception:
        return Delivery.UNSURE
    return answer if isinstance(answer, Delivery) else Delivery.UNSURE
