"""The package of a newcomer, sent to them in private: what the reply to a room leaves out of it.

Somebody pasted a certificate in a group. While the company has ``private`` on, in the ``reception`` block,
what they get is not said there: :class:`PackageSender` sends it to each of them, at the pace of the reception
(:mod:`cogno_praxis.league.workers.pace`)::

    from cogno_praxis.league.workers.packages import PackageSender

    packages = PackageSender(ledger=ledger, sender=sender, pace=SendPace(ledger, rules.pace),
                             numbers=rules.numbers, forms=forms, compose=compose, wrote_before=wrote_before)
    sent = await packages.deliver("scope-1", "whatsapp", contact, ref=ref, data=data, now=now)
    sent.outcome      # Delivery.DELIVERED, REFUSED or UNSURE; None when it has to wait for sent.wait

``compose(scope, channel, contact, data, now)`` is the application's: the text for this member, the same one
it answers when they ask for it, or ``None`` when there is nothing for them. It only composes. What decides
whether the message goes, and when, is here.

**One package, one send.** ``ref`` is its line in the ledger, booked before it goes. Asking again for the same
one sends nothing and says what became of it, and the line stays after a refusal, so nobody is tried twice.

**Somebody who never wrote in private is written to only with** ``write_first``, and once: whoever already got
a first message, a package or the notice of the reception, gets no other. A package that does not go is
``REFUSED``, and the room then says how to ask for it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import entry_enabled
from cogno_praxis.league.ports import Delivery, Events, Sender, outcome_of
from cogno_praxis.league.records import SENT_PACKAGE, Sent
from cogno_praxis.league.stores import SendLedger
from cogno_praxis.league.texts import has_group_invite
from cogno_praxis.league.workers._base import Told, required
from cogno_praxis.league.workers.pace import (
    Forms, SendPace, first_messages, had_a_first_message, person_digest,
)
from cogno_praxis.league.workers.reception import ReceptionConfig, ReceptionNumbers, reception_config

__all__ = ["PACKAGE", "Compose", "PackageDelivery", "PackageSender"]

#: What :data:`~cogno_praxis.league.ports.Events` hears, with ``scope`` and ``channel``: what became of a
#: package (``outcome``, and ``error``, the class of an exception). One that has to wait is not told.
PACKAGE = "package_private"

#: Writes the package of one member, from the scope, the channel, the contact, the configuration and the time.
Compose = Callable[[str, str, str, Mapping[str, Any], datetime], Awaitable[Optional[str]]]


@dataclass(frozen=True)
class PackageDelivery:
    """What became of one package. ``outcome`` is ``None`` when it was not its turn: nothing was sent, and it
    may be asked for again after ``wait``. ``invitation`` is whether it carries the way into a group."""

    outcome: "Optional[Delivery]"
    invitation: bool = False
    wait: "Optional[timedelta]" = None


class PackageSender:
    """Sends the packages of the companies that want them in private. Keep one for each process, because its
    ``pace`` has the rounds that are open.

    ``wrote_before(scope, channel, address)`` says whether somebody already wrote to the assistant in private,
    and only a ``True`` does.

    ``repeat_first=True`` is weaker, and is for an application that already works that way: somebody who never
    wrote in private gets a package for each batch they are in, also after a notice."""

    def __init__(self, *, ledger: SendLedger, sender: Sender, pace: SendPace, numbers: ReceptionNumbers,
                 forms: Forms, compose: Compose,
                 wrote_before: "Optional[Callable[[str, str, str], Awaitable[bool]]]" = None,
                 events: "Optional[Events]" = None, repeat_first: bool = False) -> None:
        self._ledger, self._sender, self._pace = ledger, sender, pace
        self._numbers, self._forms, self._compose = numbers, forms, compose
        self._wrote_before, self._tell = wrote_before, Told(events)
        self._repeat_first = repeat_first is True

    def enabled(self, data: object) -> bool:
        """Whether the company wants the packages in private. The entry has to be on too."""
        return reception_config(data, numbers=self._numbers).private and entry_enabled(data)

    async def deliver(self, scope: str, channel: str, contact: str, *, ref: str, data: "Mapping[str, Any]",
                      now: datetime) -> PackageDelivery:
        """Send ONE member their package, if it is their turn. It raises only for a call that does not say
        whose it is: what fails is ``REFUSED``, or what the channel had already answered."""
        required(scope, channel, contact, ref)
        config = reception_config(data, numbers=self._numbers)
        outcome, invitation, error = Delivery.REFUSED, False, ""
        try:
            text = await self._compose(scope, channel, contact, data, now) if self.enabled(data) else None
            if not text:
                return PackageDelivery(outcome)
            invitation = has_group_invite(text)
            line = Sent(scope=scope, channel=channel, kind=SENT_PACKAGE, day=now.date().isoformat(),
                        contact=contact, ref=ref)
            at = now.isoformat()
            lines = await first_messages(self._ledger, scope)
            if not any(sent.ref == ref for sent in lines if sent.kind == SENT_PACKAGE):
                if not await self._may_write(line, lines, config):
                    self._tell(PACKAGE, scope, channel, outcome=outcome.value, error="")
                    return PackageDelivery(outcome, invitation)
                wait = await self._pace.turn(scope, channel, ref, most=config.write_batch,
                                             gap_minutes=config.write_gap_minutes, now=now)
                if wait is not None:
                    return PackageDelivery(None, invitation, wait)
            if not await self._ledger.reserve(line, at=at):
                told = await self._ledger.was_told(scope, SENT_PACKAGE, ref)
                return PackageDelivery(Delivery.DELIVERED if told is True else Delivery.UNSURE, invitation)
            outcome = await outcome_of(self._sender.to_contact(scope, contact, text))
            if outcome is Delivery.DELIVERED:
                await self._ledger.confirm(scope, SENT_PACKAGE, ref, at=at)
        except Exception as exc:         # the reply to the room does not depend on it
            error = type(exc).__name__
        self._tell(PACKAGE, scope, channel, outcome=outcome.value, error=error)
        return PackageDelivery(outcome, invitation)

    async def _may_write(self, line: Sent, lines: "list[Sent]", config: ReceptionConfig) -> bool:
        """Whether somebody may be written to: they wrote before, or it is the first message they ever get."""
        if self._wrote_before is not None \
                and await self._wrote_before(line.scope, line.channel, line.contact) is True:
            return True
        return config.write_first and (self._repeat_first or not had_a_first_message(
            lines, person_digest(line.channel, line.contact, self._forms), self._forms))
