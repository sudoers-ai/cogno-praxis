"""What an entry certificate does: who it makes a member, and who it does not.

:func:`register_entry` decides with :func:`cogno_praxis.league.entry.decide_entry`, and writes what follows.
:func:`receive_certificate` is the same for one pasted in a room, which is answered later, together with the
others that came with it::

    received = await receive_certificate(cert, scope="scope-1", channel="telegram", group="group-1",
                                         contact="contact-1", name="Ana", message="", now=now, ports=ports)
    received.decision, received.created        # EntryDecision.NEW, True

* **One number has one hero, and one hero has one number.** The first to arrive keeps it. The store says who
  that was (:meth:`~cogno_praxis.league.stores.MembersStore.claim`), and whoever lost is decided again by the
  row that won. A number that seems to have two heroes is refused.
* **A certificate can be copied.** Nothing is written for a member because of one that somebody else sent, and
  whoever sent it is not told whose it is: the answer has no record of another person.
* **The code of the entry goes to its owner alone.** What comes back for a room has none. The code is stored by
  then, and its owner asks for it in private (:mod:`cogno_praxis.league.private_chat`).
* The same certificate sent again changes nothing, except for a member whose time was over: it starts their
  next round.

Nothing is logged and no text is written. The ``events`` hook hears
:data:`~cogno_praxis.league.site_lines.SITE_LINES_FAILED` when the two lines of the site could not be
recorded: the entry counts all the same.
"""

from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Protocol

from cogno_praxis.league.deadline import TermPort
from cogno_praxis.league.entry import (
    MIN_TITLE,
    STATE_ACTIVE,
    EntryDecision,
    EntryOpening,
    EntryOutcome,
    EntryRecord,
    LeaguePolicy,
    decide_entry,
)
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.issuer import issue_entry
from cogno_praxis.league.keys import Certificate, hero_code
from cogno_praxis.league.names import public_name
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import (
    OWNER_DECISIONS,
    SUBJECT_CERTIFICATE,
    TITLE_BY_CERTIFICATE,
    Member,
    QueueItem,
)
from cogno_praxis.league.site_lines import SITE_LINES_FAILED, SiteLines, SponsorCodeConfig, record_site_lines
from cogno_praxis.league.sponsor_codes import _place_and_time
from cogno_praxis.league.stores import MembersStore, QueueStore
from cogno_praxis.league.texts import TextSpec
from cogno_praxis.league.tokens import TokenStore

__all__ = [
    "TEXTS", "Register", "EntryPorts", "EntryRegistered", "EntryReceived",
    "register_entry", "receive_certificate",
]

#: The texts this module asks for: none. A package may list it among its parts.
TEXTS: "tuple[TextSpec, ...]" = ()


class Register(Protocol):
    """How the application makes somebody known to it."""

    def __call__(self, scope: str, contact: str, name: str, /) -> "Awaitable[object]":
        """Make ``contact`` a person the application knows, under ``name``. One it already knows keeps what
        they have."""


@dataclass(frozen=True)
class EntryPorts:
    """What an entry reads and writes. ``policy`` and ``entry`` are the company's own
    (:mod:`cogno_praxis.league.entry`), and ``term`` is its deadline, ``None`` when it has none."""

    members: MembersStore = field(repr=False)
    queue: QueueStore = field(repr=False)
    tokens: TokenStore = field(repr=False)
    register: Register = field(repr=False)
    policy: LeaguePolicy
    entry: EntryOpening
    term: "Optional[TermPort]" = None
    events: "Optional[Events]" = field(default=None, repr=False)


@dataclass(frozen=True)
class EntryRegistered:
    """What became of a certificate. ``created`` is whether this call made them a member. ``member`` is the
    record of whoever sent it, for the hero of the certificate, and ``None`` when that hero is not theirs.
    ``code`` is the first code of a new member. It is for them, in private."""

    outcome: EntryOutcome
    created: bool
    member: "Optional[Member]"
    code: "Optional[str]" = field(repr=False)


@dataclass(frozen=True)
class EntryReceived:
    """What became of a certificate that was pasted in a room, as in :class:`EntryRegistered`. It has no code:
    whoever asks for theirs does it in private."""

    decision: EntryDecision
    created: bool
    member: "Optional[Member]"


def _place(scope: str, contact: str, now: datetime, ports: EntryPorts) -> None:
    """Refuse a call that does not say whose it is, and a deadline of another company."""
    _place_and_time(scope, now)
    if not isinstance(contact, str) or not contact.strip():
        raise LeagueDataError("contact_required")
    if ports.term is not None and ports.term.scope != scope:
        raise LeagueDataError("scope_of_another")


def _of(scope: str, member: "Optional[Member]") -> "Optional[Member]":
    if member is not None and member.scope != scope:
        raise LeagueDataError("scope_of_another")
    return member


def _known(member: Member) -> EntryRecord:
    """A member, as much of them as the decision reads."""
    return EntryRecord(hero=member.hero, owner=member.contact, title=member.title, state=member.state)


def _decide(cert: Certificate, contact: str, record: "Optional[Member]", held: "Optional[int]",
            policy: LeaguePolicy) -> EntryOutcome:
    """The decision for ``contact``, when ``record`` is who has this hero and ``held`` the hero they have."""
    if record is not None and record.contact == contact and held not in (None, record.hero):
        record = None      # a row of theirs for one hero, and one for another: neither says who they are
    return decide_entry(cert.version, cert.title, cert.age_band, cert.hero, contact,
                        None if record is None else _known(record), held, policy)


async def register_entry(cert: Certificate, *, scope: str, channel: str, contact: str, name: str,
                         now: datetime, ports: EntryPorts, group: str = "",
                         lines: "Optional[SiteLines]" = None, sponsor_on: bool = False,
                         codes: "Optional[SponsorCodeConfig]" = None) -> EntryRegistered:
    """Decide what ``cert`` means for ``contact``, and write it down.

    A new member is made known to the application first, under ``name`` or the code of their hero when they
    gave none, and then claims the hero. ``group`` is where the certificate was pasted, ``""`` in private, and
    is kept as it was the first time. The first code is issued when the company has a course for the entry.

    ``lines`` are what the site wrote under it. They are recorded for the owner of the hero, each behind its
    switch (:func:`~cogno_praxis.league.site_lines.record_site_lines`), and an error there is told to
    ``events`` and costs nothing else. Every other error is raised. A member who was written before one of
    them is still a member, and asking again gives what is missing."""
    _place(scope, contact, now, ports)
    record = _of(scope, await ports.members.by_hero(scope, cert.hero))
    sender = _of(scope, await ports.members.by_contact(scope, contact))
    held = None if sender is None else sender.hero
    outcome = _decide(cert, contact, record, held, ports.policy)
    created = False
    code: "Optional[str]" = None

    if outcome.decision is EntryDecision.NEW:
        await ports.register(scope, contact, name or hero_code(cert.hero))
        won, record = await ports.members.claim(Member(
            scope=scope, hero=cert.hero, contact=contact, channel=channel, name=name, title=MIN_TITLE,
            title_by=TITLE_BY_CERTIFICATE, age_band=cert.age_band or 0, state=STATE_ACTIVE,
            certificate_day=cert.closed_on.isoformat(), created_at=now.isoformat(), entry_group=group))
        _of(scope, record)
        created = won is True
        if not created:
            # Somebody was there first: whoever has this hero, or this same number with another one.
            if record.hero != cert.hero:
                held, record = record.hero, None
            outcome = _decide(cert, contact, record, held, ports.policy)
        elif (record.hero, record.contact) != (cert.hero, contact):
            raise LeagueDataError("member_of_another")
        elif ports.entry.discipline_id:
            code = await issue_entry(cert.hero, cert.closed_on, scope=scope, contact=contact,
                                     tokens=ports.tokens, entry=ports.entry, policy=ports.policy)

    member = record if record is not None and record.contact == contact else None
    if member is None or outcome.decision not in OWNER_DECISIONS:
        return EntryRegistered(outcome, created, member, code)
    if ports.term is not None and outcome.decision in (
            EntryDecision.AGAIN_SAME, EntryDecision.TITLE_CONFIRMED):
        await ports.term.reopen(member.hero, now=now)
    if lines is not None:
        try:
            await record_site_lines(ports.members, member, lines, now=now, sponsor_on=sponsor_on, codes=codes,
                                    events=ports.events)
        except Exception as exc:
            if ports.events is not None:
                ports.events(SITE_LINES_FAILED,
                             {"scope": scope, "step": "record", "error": type(exc).__name__})
    return EntryRegistered(outcome, created, member, code)


async def receive_certificate(cert: Certificate, *, scope: str, channel: str, group: str, contact: str,
                              name: str, message: str, now: datetime, ports: EntryPorts,
                              lines: "Optional[SiteLines]" = None, sponsor_on: bool = False,
                              codes: "Optional[SponsorCodeConfig]" = None) -> EntryReceived:
    """:func:`register_entry` for a certificate pasted in ``group``, and an arrival on the queue for each one,
    whatever was decided. ``message`` is the id the channel gave it.

    The name goes with it when the decision and the age band let a room hear it, and when it has the form of
    one (:func:`~cogno_praxis.league.names.public_name`)."""
    entry = await register_entry(
        cert, scope=scope, channel=channel, contact=contact, name=name, now=now, ports=ports, group=group,
        lines=lines, sponsor_on=sponsor_on, codes=codes)
    await ports.queue.add(QueueItem(
        scope=scope, channel=channel, group=group, subject=SUBJECT_CERTIFICATE, key=str(cert.hero),
        contact=contact, shown_name=public_name(name) if entry.outcome.name_in_room else "",
        outcome=entry.outcome.decision.value, message=message), at=now.isoformat())
    return EntryReceived(entry.outcome.decision, entry.created, entry.member)
