"""The least of an application that an entry needs, for the tests of ``league.enrollment`` and
``league.private_chat``: members that keep the promises of ``league.stores``, a queue, and a list of who was
made known. Every read gives way to the other tasks, so two messages at once really meet."""

from __future__ import annotations

import asyncio
import datetime as dt
from dataclasses import replace

from cogno_praxis.league.enrollment import EntryPorts
from cogno_praxis.league.entry import EntryOpening, policy_from_mapping
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import Certificate
from cogno_praxis.league.records import Member, QueueItem, Term
from cogno_praxis.league.sponsor import SponsorLink
from cogno_praxis.league.tokens import InMemoryTokenStore

NOW = dt.datetime(2031, 3, 12, 22, 30, tzinfo=dt.timezone(dt.timedelta(hours=-3)))
CLOSED = dt.date(2031, 3, 9)
SCOPE, HERO, CONTACT = "scope-1", 90417, "contact-1"
POLICY = policy_from_mapping({"entry": {"deadline_days": 13}, "bands": {"no_room": [1, 2], "no_name": [1, 3]}})
OPENING = EntryOpening("knots", hours=15, minutes=30, hint_pct=5)


def certificate(hero: int = HERO, title: int = 0, band: int = 5, **more) -> Certificate:
    return Certificate(**{"version": 2, "hero": hero, "discipline_token": None, "closed_on": CLOSED,
                          "title": title, "age_band": band, **more})


def member(hero: int = HERO, contact: str = CONTACT, **more) -> Member:
    return Member(**{"scope": SCOPE, "hero": hero, "contact": contact, "channel": "telegram", "name": "Ana",
                     "age_band": 5, "state": "active", "certificate_day": CLOSED.isoformat(), **more})


class Members:
    def __init__(self, *members: Member) -> None:
        self.rows = list(members)
        self.known = {(m.scope, m.contact) for m in members}
        self.names: "dict[tuple[str, str], str]" = {}
        self.terms: "dict[tuple[str, int], Term]" = {}
        self.writes: "list[tuple]" = []
        self.down = False

    async def register(self, scope: str, contact: str, name: str) -> None:
        self.known.add((scope, contact))
        self.names.setdefault((scope, contact), name)

    def _find(self, scope, **which):
        return next((m for m in self.rows
                     if m.scope == scope and all(getattr(m, k) == v for k, v in which.items())), None)

    def _change(self, scope, hero, **fields):
        i = next(i for i, m in enumerate(self.rows) if (m.scope, m.hero) == (scope, hero))
        self.rows[i] = replace(self.rows[i], **fields)
        return self.rows[i]

    async def by_hero(self, scope, hero):
        await asyncio.sleep(0)
        return self._find(scope, hero=hero)

    async def by_contact(self, scope, contact):
        await asyncio.sleep(0)
        return self._find(scope, contact=contact)

    async def claim(self, rec):
        await asyncio.sleep(0)
        if (rec.scope, rec.contact) not in self.known:
            raise LeagueDataError("contact_unknown")
        there = self._find(rec.scope, hero=rec.hero) or self._find(rec.scope, contact=rec.contact)
        if there is not None:
            return False, there
        self.rows.append(rec)
        return True, rec

    async def set_github(self, scope, hero, github):
        if self.down:
            raise ConnectionError("secret-address")
        self.writes.append(("github", scope, hero, github))
        return self._change(scope, hero, github=github)

    async def set_sponsor(self, scope, hero, sponsor, *, at):
        self.writes.append(("sponsor", scope, hero, sponsor, at))
        self._change(scope, hero, sponsor=sponsor, sponsor_set=True)
        return True

    async def chain(self, scope, hero, max_hops):
        links = {}
        while (m := self._find(scope, hero=hero)) is not None and hero not in links:
            links[hero] = SponsorLink(m.sponsor, m.state == "active", m.sponsor_confirmed)
            hero = m.sponsor
        return links

    async def sponsor_code(self, scope, code):
        return None

    async def term_of(self, scope, hero):
        return self.terms.get((scope, hero))

    async def new_round(self, scope, hero, *, round, at):
        if self.terms[(scope, hero)].round != round:
            return False
        self.terms[(scope, hero)] = Term(started_at=at, round=round + 1)
        return True


class Queue:
    def __init__(self) -> None:
        self.items: "list[tuple[QueueItem, str]]" = []

    async def add(self, rec, *, at):
        rec = replace(rec, id=len(self.items) + 1)
        self.items.append((rec, at))
        return rec


def tokens() -> InMemoryTokenStore:
    return InMemoryTokenStore(max_extras=1, now=lambda: NOW)


def entry_ports(members: Members, **more) -> EntryPorts:
    """Ports over ``members``. What was heard is in ``members.heard``."""
    members.heard = []
    return EntryPorts(**{
        "members": members, "queue": Queue(), "tokens": tokens(), "register": members.register,
        "policy": POLICY, "entry": OPENING, "events": lambda *event: members.heard.append(event), **more})
