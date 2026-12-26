"""What the tests of the economy in conversation and of the two periodic runs stand on: a company in memory,
whose stores keep the promises of ``league.stores`` and can be made to fail, and whose book gives way to
whoever else is running before each operation. Everybody and every number in it is invented."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

from cogno_praxis.league import book as B
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    SENT_UNCAPPED,
    STATE_ACTIVE,
    ActiveMember,
    Loan,
    Member,
    Room,
    Sent,
    StoredConfig,
    Term,
)
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, LeagueToken

SCOPE, OTHER = "scope-north", "scope-south"
ZONE = timezone(timedelta(hours=-3))
#: The member of most tests, who sponsored them, somebody else, and the member who is paid for the courses.
HERO, SPONSOR, THIRD, ROOT = 90_417, 51_208, 73_355, 11
TODAY = date(2031, 3, 9)
DEFAULTS = B.EconomyDefaults(loan=70, return_pct=10, repay_pct=40, due_days=20, price_pct=50, min_title=2)


def at(hour: int = 10, *, days: int = 0, minute: int = 0) -> datetime:
    """An instant of the company, ``days`` after the day of the tests."""
    return datetime(2031, 3, 9, hour, minute, tzinfo=ZONE) + timedelta(days=days)


def config(**economy: Any) -> "dict[str, Any]":
    block = {"enabled": True, "since": "2031-01-05", "order": ["knots", "kites", "lamps"], "free": ["knots"],
             "catalog": [{"course": c, "steps": n} for c, n in (("knots", 3), ("kites", 4), ("lamps", 5))]}
    return {"economy": {**block, **economy}, "root": ROOT, "limits": {"per_day": 5, "spacing_s": 0}}


def root_account(data: Any) -> "str | None":
    return B.hero_account(data["root"]) if data.get("root") else None


def credit(key: str, coins: Any = 30, *, hero: int = HERO, day: "str | None" = "2031-02-01T12:00:00+00:00",
           scope: str = SCOPE, reason: str = REASON_WORK, **kw: Any) -> LeagueToken:
    return LeagueToken(scope, CREDIT, key, hero=hero, course="knots", level="beginner", coins=coins, value=1,
                       reason=reason, issued_at=day, **kw)


class Failing:
    """A store whose methods named in ``broken`` raise an error that quotes what nobody may read."""

    def __init__(self) -> None:
        self.broken: "set[str]" = set()

    def _may(self, name: str) -> None:
        if name in self.broken:
            raise ConnectionError("Ana Prado, contact-secret")


class Ledger:
    """The book of one company, which stops before each operation so that another task runs. ``lies`` are the
    balances it answers instead of the true ones."""

    def __init__(self, today: "Callable[[], date]") -> None:
        self.true = B.InMemoryTokenLedger(today=today)
        self.lies: "dict[str, Any]" = {}
        self.keys: "list[str]" = []

    async def balance(self, account: str) -> Any:
        await asyncio.sleep(0)
        if account in self.lies:
            answer = self.lies[account]
            if isinstance(answer, Exception):
                raise answer
            return answer
        return await self.true.balance(account)

    async def posting(self, key: str) -> Any:
        await asyncio.sleep(0)
        return await self.true.posting(key)

    async def post(self, key: str, legs: Any, memo: str = "", on: str = "", *, floored: Any = ()) -> Any:
        await asyncio.sleep(0)
        new = await self.true.posting(key) is None
        out = await self.true.post(key, legs, memo, on, floored=floored)
        if new:
            self.keys.append(key)
        return out


class Economy:
    """:class:`~cogno_praxis.league.ports.EconomyPort`: a book for each company and a lock for each hero.
    Taking a second lock with one in hand is refused, because two members could wait for each other."""

    def __init__(self, today: "Callable[[], date]" = lambda: TODAY) -> None:
        self._today = today
        self.books: "dict[str, Ledger]" = {}
        self._locks: "defaultdict[tuple[str, int], asyncio.Lock]" = defaultdict(asyncio.Lock)
        self._holding: "set[Any]" = set()
        self.locked: "list[tuple[str, int]]" = []

    def ledger(self, scope: str) -> Ledger:
        return self.books.setdefault(scope, Ledger(self._today))

    @asynccontextmanager
    async def hero_lock(self, scope: str, hero: int):
        task = asyncio.current_task()
        assert task not in self._holding, "a second lock with one in hand"
        async with self._locks[scope, hero]:
            self._holding.add(task)
            self.locked.append((scope, hero))
            try:
                yield
            finally:
                self._holding.discard(task)


class Members(Failing):
    def __init__(self, *people: Member) -> None:
        super().__init__()
        self.rows = {(p.scope, p.hero): p for p in people}
        self.terms: "dict[tuple[str, int], Term]" = {}
        self.exams: "dict[tuple[str, int], dict[str, str]]" = {}
        self.stray: "list[Any]" = []
        self.marks: "list[tuple[int, str]]" = []

    def put(self, person: Member) -> None:
        self.rows[person.scope, person.hero] = person

    def change(self, hero: int, *, scope: str = SCOPE, **fields: Any) -> None:
        self.put(replace(self.rows[scope, hero], **fields))

    async def by_contact(self, scope: str, contact: str) -> "Member | None":
        self._may("by_contact")
        return next((p for (s, _), p in self.rows.items() if s == scope and p.contact == contact), None)

    async def by_hero(self, scope: str, hero: int) -> "Member | None":
        self._may("by_hero")
        return self.rows.get((scope, hero))

    async def confirmed_proteges(self, scope: str, hero: int, max_hops: int) -> "list[int]":
        self._may("confirmed_proteges")
        found, level = [], [hero]
        for _ in range(max_hops):
            level = sorted(p.hero for (s, _), p in self.rows.items()
                           if s == scope and p.sponsor in level and p.sponsor_confirmed)
            found += level
        return found

    async def loans(self, scope: str) -> "list[Loan]":
        self._may("loans")
        return [*self.stray, *sorted((p.loan for (s, _), p in self.rows.items() if s == scope and p.loan),
                                     key=lambda loan: loan.hero)]

    async def save_loan(self, scope: str, protege: int, loan: Loan) -> bool:
        self._may("save_loan")
        person = self.rows.get((scope, protege))
        if person is None or person.loan is not None:
            return False
        self.put(replace(person, loan=loan))
        return True

    async def active_members(self, scope: str) -> "list[ActiveMember]":
        self._may("active_members")
        return [ActiveMember(s, h, p.contact, p.channel, p.title, self.terms.get((s, h), Term()),
                             self.exams.get((s, h), {}))
                for (s, h), p in sorted(self.rows.items()) if s == scope and p.state == STATE_ACTIVE]

    async def mark_term(self, scope: str, hero: int, mark: str, *, round: int, at: str) -> bool:
        self._may("mark_term")
        await asyncio.sleep(0)
        self.marks.append((hero, mark))
        name = {"warn": "warned_at", "alert": "alerted_at", "return": "out_at"}[mark]
        term = self.terms[scope, hero]
        if term.round != round or getattr(term, name) is not None:
            return False
        self.terms[scope, hero] = replace(term, **{name: at})
        return True


class Tokens(Failing):
    def __init__(self, *rows: LeagueToken) -> None:
        super().__init__()
        self.rows = list(rows)
        self.asked: "list[tuple[str, Any]]" = []

    async def of_hero(self, scope: str, hero: int) -> "list[LeagueToken]":
        self._may("of_hero")
        self.asked.append((scope, hero))
        await asyncio.sleep(0)
        return [r for r in self.rows if (r.scope, r.hero) == (scope, hero)]

    async def credits_since(self, scope: str, since: str) -> "list[LeagueToken]":
        self._may("credits_since")
        self.asked.append((scope, since))
        return [r for r in self.rows if r.scope == scope and (r.issued_at or "~") >= since]


class Sends(Failing):
    """:class:`~cogno_praxis.league.stores.SendLedger`."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: "list[Sent]" = []
        self.asked: "list[str]" = []

    def _event(self, scope: str, kind: str, ref: str) -> "list[Sent]":
        return [e for e in self.lines if (e.scope, e.kind, e.ref) == (scope, kind, ref)]

    def add(self, rec: Sent, *, at: str, ok: bool) -> Sent:
        line = replace(rec, id=len(self.lines) + 1, sent_at=at, ok=ok)
        self.lines.append(line)
        return line

    async def count_day(self, scope: str, day: str) -> int:
        self._may("count_day")
        return sum(e.ok and e.day == day and e.kind not in SENT_UNCAPPED for e in self.lines if e.scope == scope)

    async def last_at(self, scope: str) -> "str | None":
        self._may("last_at")
        return max((e.sent_at for e in self.lines if e.scope == scope and e.kind not in SENT_UNCAPPED),
                   key=datetime.fromisoformat, default=None)

    async def record(self, rec: Sent, *, at: str) -> Sent:
        self._may("record")
        return self.add(rec, at=at, ok=rec.ok)

    async def reserve(self, rec: Sent, *, at: str) -> bool:
        self._may("reserve")
        await asyncio.sleep(0)
        if self._event(rec.scope, rec.kind, rec.ref):
            return False
        self.add(rec, at=at, ok=False)
        return True

    async def confirm(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        self._may("confirm")
        self.lines = [replace(e, ok=True, sent_at=at) if (e.scope, e.kind, e.ref) == (scope, kind, ref) else e
                      for e in self.lines]

    async def release(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        self._may("release")
        self.lines = [e for e in self.lines
                      if (e.scope, e.kind, e.ref) != (scope, kind, ref) or e.ok or e.sent_at != at]

    async def of_kind(self, scope: str, kind: str) -> "list[Sent]":
        self._may("of_kind")
        self.asked.append(kind)
        return [e for e in self.lines if (e.scope, e.kind) == (scope, kind)]

    def seen(self) -> "list[tuple[str, str, bool]]":
        return [(e.kind, e.ref, e.ok) for e in self.lines]


class Channel:
    """:class:`~cogno_praxis.league.ports.Sender`: ``answers`` are taken in turn, and the last one stays."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers) or [Delivery.DELIVERED]
        self.sent: "list[tuple[str, ...]]" = []
        self.before: "Callable[[], Awaitable[None]] | None" = None

    async def _answer(self, *message: str) -> Delivery:
        await asyncio.sleep(0)
        if self.before is not None:
            await self.before()
        self.sent.append(message)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def to_contact(self, scope: str, contact: str, text: str) -> Delivery:
        return await self._answer(scope, contact, text)

    async def to_room(self, scope: str, channel: str, group: str, text: str) -> Delivery:
        return await self._answer(scope, channel, group, text)


class Rooms(Failing):
    def __init__(self, *rooms: Room) -> None:
        super().__init__()
        self.rooms = list(rooms)

    async def list(self, scope: str, *, title: "int | None" = None, channel: "str | None" = None,
                   state: "str | None" = None, course: "str | None" = None) -> "list[Room]":
        self._may("list")
        asked = {"title": title, "channel": channel, "state": state, "course": course}
        return [r for r in self.rooms if r.scope == scope
                and all(getattr(r, name) == value for name, value in asked.items() if value is not None)]


class Configs(Failing):
    def __init__(self, **data: Any) -> None:
        super().__init__()
        self.data = {SCOPE: config()} if not data else dict(data)

    async def read(self, scope: str) -> "StoredConfig | None":
        self._may("read")
        return StoredConfig(scope, self.data[scope]) if scope in self.data else None


class Events:
    def __init__(self) -> None:
        self.told: "list[tuple[str, dict[str, object]]]" = []

    def __call__(self, name: str, fields: Any) -> None:
        self.told.append((name, dict(fields)))

    def of(self, name: str) -> "list[dict[str, object]]":
        return [fields for told, fields in self.told if told == name]


def member(hero: int = HERO, **kw: Any) -> Member:
    base = {"contact": f"contact-{hero}", "channel": "whatsapp", "name": "Ana Prado", "title": 3,
            "state": STATE_ACTIVE}
    return Member(kw.pop("scope", SCOPE), hero, **{**base, **kw})


async def lend(economy: Economy, members: Members, *, protege: int = HERO, sponsor: int = SPONSOR,
               on: date = date(2031, 3, 1), scope: str = SCOPE, saved: bool = True, rules: "dict | None" = None,
               purse: int = 500) -> Loan:
    """A loan as ``league.book.lend`` makes it, with a sponsor who has what to lend. ``saved=False`` loses the
    terms, as an application that stops between the two writes does."""
    book, kept = economy.ledger(scope).true, []
    await book.post(f"purse:{sponsor}:{protege}", [B.Leg(B.hero_account(sponsor), purse), B.Leg("x", -purse)])

    async def keep(*, protege: int, sponsor: int, terms: Any, opened_on: str) -> None:
        kept.append(Loan(scope, protege, sponsor, terms, opened_on))

    parsed = B.economy_config(rules or config(), defaults=DEFAULTS)
    done = await B.lend(book, keep, sponsor=sponsor, protege=protege, economy=parsed, title=6,
                        has_open_loan=False, in_debt=False, today=on)
    assert done.lent and kept
    if saved and (scope, protege) in members.rows:
        members.change(protege, scope=scope, loan=kept[0])
    return kept[0]


async def purse(economy: Economy, hero: int, coins: int, *, scope: str = SCOPE, key: str = "gift") -> None:
    """Tokens a member has from before the test."""
    await economy.ledger(scope).true.post(f"{key}:{hero}", [B.Leg(B.hero_account(hero), coins),
                                                            B.Leg("x", -coins)])


async def balance(economy: Economy, hero: int, *, scope: str = SCOPE) -> int:
    return await economy.ledger(scope).true.balance(B.hero_account(hero))


async def debt(economy: Economy, hero: int, *, scope: str = SCOPE) -> int:
    return await economy.ledger(scope).true.balance(B.debt_account(hero))
