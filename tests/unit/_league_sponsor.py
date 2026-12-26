"""The least of an application that a sponsor and a title need, for the tests of ``league.sponsorship`` and
``league.promotion_chat``: members, a ledger of sends, a channel, rooms and a book that keep the promises of
``league.stores`` and ``league.ports``. Every read gives way to the other tasks, so two calls at once really
meet. Every hero, contact, company and number is invented."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
from dataclasses import replace

from cogno_praxis.bookkeeper.ledger import Leg
from cogno_praxis.league import sponsorship
from cogno_praxis.league.book import (
    DEBTS_ACCOUNT,
    MINT_ACCOUNT,
    EconomyDefaults,
    InMemoryTokenLedger,
    debt_account,
    hero_account,
)
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import (
    REQUEST_DECIDED_FROM,
    REQUEST_DECIDED_TO,
    REQUEST_LIVE,
    ROOM_OF_COURSE,
    ROOM_OPEN,
    Loan,
    Member,
    Room,
    StoredConfig,
)
from cogno_praxis.league.sponsor import SponsorLink
from cogno_praxis.league.tokens import InMemoryTokenStore
from tests.unit._league_marker import marker_texts

ZONE = dt.timezone(dt.timedelta(hours=-3))
NOW = dt.datetime(2031, 3, 12, 22, 30, tzinfo=ZONE)
SCOPE = "scope-1"
#: The root, a sponsor, a protégé, and somebody else.
ROOT, SPONSOR, HERO, OTHER = 5001, 7001, 90417, 8123
TEXTS = marker_texts([*sponsorship.TEXTS], languages=("en", "pt"))
CONFIG = {
    "sponsor": {"enabled": True, "root": ROOT, "min_hero_title": 2}, "registry": {"enabled": True},
    "promotion": {"enabled": True, "reward": {"member": {"2": 70, "3": 20}, "sponsor": {"2": 45, "3": 10}}},
    "limits": {"per_day": 9, "spacing_s": 0}, "bands": {"no_room": [1, 2]},
    "owner_alert": {"contact_id": "team-1"}}
ECONOMY = {"enabled": True, "loan": 60, "return_pct": 25, "repay_pct": 35, "due_days": 11, "min_title": 2,
           "catalog": [], "order": [], "free": []}
ECONOMY_DEFAULTS = EconomyDefaults(loan=1, return_pct=0, repay_pct=0, due_days=1, price_pct=0, min_title=0)


def contact_of(hero: int) -> str:
    return f"contact-{hero}"


def member(hero: int = HERO, **more) -> Member:
    return Member(**{"scope": SCOPE, "hero": hero, "contact": contact_of(hero), "channel": "telegram",
                     "name": "Ana", "title": 1, "age_band": 5, "state": "active", "sponsor_set": True,
                     "certificate_day": "2031-01-20", "created_at": "2031-01-25T10:00:00-03:00", **more})


def family(**hero) -> "list[Member]":
    """The root, a confirmed sponsor under it and a confirmed protégé under them, who is as ``hero`` says."""
    return [member(ROOT, title=0), member(SPONSOR, title=5, sponsor=ROOT, sponsor_confirmed=True),
            member(**{"sponsor": SPONSOR, "sponsor_confirmed": True, **hero})]


class Down:
    """A store of which some calls fail: ``down`` has their names."""

    def __init__(self) -> None:
        self.down: "set[str]" = set()

    async def _step(self, name: str) -> None:
        await asyncio.sleep(0)
        if name in self.down:
            raise ConnectionError("postgres://user:secret@host/90417")


class Members(Down):
    def __init__(self, *members: Member) -> None:
        super().__init__()
        self.rows = {(m.scope, m.hero): m for m in members}
        self.codes: "dict[tuple[str, str], dict]" = {}
        self.writes: "list[tuple]" = []

    def of(self, hero: int = HERO, scope: str = SCOPE) -> Member:
        return self.rows[(scope, hero)]

    def change(self, hero: int = HERO, scope: str = SCOPE, **fields) -> Member:
        self.rows[(scope, hero)] = replace(self.rows[(scope, hero)], **fields)
        return self.rows[(scope, hero)]

    def _wrote(self, *what) -> None:
        self.writes.append(what)

    async def by_hero(self, scope, hero):
        await self._step("by_hero")
        assert type(hero) is int
        return self.rows.get((scope, hero))

    async def by_contact(self, scope, contact):
        await self._step("by_contact")
        return next((m for m in self.rows.values() if (m.scope, m.contact) == (scope, contact)), None)

    async def chain(self, scope, hero, max_hops):
        await self._step("chain")
        links, m = {}, self.rows.get((scope, hero))
        while m is not None and m.hero not in links and len(links) <= max_hops:
            links[m.hero] = SponsorLink(m.sponsor, m.state == "active", m.sponsor_confirmed)
            m = self.rows.get((scope, m.sponsor))
        return links

    async def confirmed_proteges(self, scope, hero, max_hops):
        await self._step("confirmed_proteges")
        found, level = [], [hero]
        while level and max_hops:
            level = sorted(m.hero for m in self.rows.values() if m.scope == scope and m.sponsor in level
                           and m.sponsor_confirmed and m.hero not in found)
            found, max_hops = found + level, max_hops - 1
        return found

    async def confirm_sponsor(self, scope, protege, sponsor, *, at):
        await self._step("confirm_sponsor")
        m = self.rows.get((scope, protege))
        if m is None or m.sponsor != sponsor or m.sponsor_confirmed:
            return False
        self._wrote("confirm", scope, protege, sponsor, at)
        self.change(protege, scope, sponsor_confirmed=True)
        return True

    async def set_sponsor(self, scope, hero, sponsor, *, at):
        await self._step("set_sponsor")
        if self.rows[(scope, hero)].sponsor_set:
            return False
        self._wrote("sponsor", scope, hero, sponsor, at)
        self.change(hero, scope, sponsor=sponsor, sponsor_set=True)
        return True

    async def set_public(self, scope, hero, public, *, public_name="", at):
        await self._step("set_public")
        self._wrote("public", scope, hero, public, public_name, at)
        return self.change(hero, scope, public=public, **({"public_name": public_name} if public else {}))

    async def set_github(self, scope, hero, github):
        await self._step("set_github")
        self._wrote("github", scope, hero, github)
        return self.change(hero, scope, github=github or "")

    async def save_loan(self, scope, protege, loan):
        await self._step("save_loan")
        self._wrote("loan", scope, protege, loan)
        self.change(protege, scope, loan=loan)
        return True

    async def open_request(self, rec, *, at):
        await self._step("open_request")
        m = self.rows[(rec.scope, rec.hero)]
        if m.request is not None and m.request.state in REQUEST_LIVE:
            return False, m.request
        if m.title != rec.from_title:
            return False, None
        self._wrote("open", rec.scope, rec.hero, rec.to_title, at)
        return True, self.change(rec.hero, rec.scope, request=replace(rec, opened_at=at)).request

    async def decide_request(self, scope, hero, to_title, decision, *, by=None, title_by="cogno", at):
        await self._step("decide_request")
        m = self.rows[(scope, hero)]
        now, then = m.request, REQUEST_DECIDED_TO[decision]
        if now is None or now.to_title != to_title:
            return False, None
        if now.state == then:
            return False, now
        if now.state not in REQUEST_DECIDED_FROM[decision] or m.title != now.from_title:
            return False, None
        self._wrote("decide", scope, hero, to_title, decision, by, at)
        stamp = {"sponsor_at": at} if decision == "aprovar_padrinho" else {"decided_at": at, "decided_by": by}
        title = {"title": to_title, "title_by": title_by} if decision == "aprovar" else {}
        return True, self.change(hero, scope, request=replace(now, state=then, **stamp), **title).request

    async def requests_of_sponsor(self, scope, sponsor, *, states=None):
        await self._step("requests_of_sponsor")
        return [m.request for m in self.rows.values() if m.scope == scope and m.request is not None
                and m.request.sponsor == sponsor and m.request.state in states]

    async def new_sponsor_code(self, scope, hero, *, code, at):
        await self._step("new_sponsor_code")
        return dict(self.codes.setdefault((scope, code), {"sponsor": hero, "at": at}))

    async def sponsor_code(self, scope, code):
        await self._step("sponsor_code")
        return self.codes.get((scope, code))

    async def use_sponsor_code(self, scope, code, *, protege, at):
        await self._step("use_sponsor_code")
        row = self.codes.get((scope, code))
        if row is None or "used_by" in row:
            return None
        row.update(used_by=protege, used_at=at)
        return row["sponsor"]

    async def sponsor_codes_of(self, scope, hero):
        await self._step("sponsor_codes_of")
        return {code: row for (where, code), row in self.codes.items()
                if where == scope and row["sponsor"] == hero}


class Ledger(Down):
    def __init__(self) -> None:
        super().__init__()
        self.lines: "list" = []

    def _of(self, scope, kind, ref):
        return [line for line in self.lines if (line.scope, line.kind, line.ref) == (scope, kind, ref)]

    async def count_day(self, scope, day):
        await self._step("count_day")
        return sum(line.ok for line in self.lines if (line.scope, line.day) == (scope, day))

    async def last_at(self, scope):
        await self._step("last_at")
        return max((line.sent_at for line in self.lines if line.scope == scope), default=None)

    async def record(self, rec, *, at):
        await self._step("record")
        self.lines.append(replace(rec, sent_at=at))
        return self.lines[-1]

    async def reserve(self, rec, *, at):
        await self._step("reserve")
        if self._of(rec.scope, rec.kind, rec.ref):
            return False
        self.lines.append(replace(rec, sent_at=at, ok=False))
        return True

    async def confirm(self, scope, kind, ref, *, at):
        await self._step("confirm")
        done = self._of(scope, kind, ref)
        self.lines = [replace(line, ok=True, sent_at=at) if line in done else line for line in self.lines]

    async def release(self, scope, kind, ref, *, at):
        await self._step("release")
        gone = [line for line in self._of(scope, kind, ref) if not line.ok and line.sent_at == at]
        self.lines = [line for line in self.lines if line not in gone]

    async def ref_sent(self, scope, kind, ref):
        await self._step("ref_sent")
        return any(line.ok for line in self._of(scope, kind, ref))


class Sender:
    """A channel. ``answers`` are what each send becomes, the last one for all that follow."""

    def __init__(self, *answers: object) -> None:
        self.answers, self.sent = list(answers or [Delivery.DELIVERED]), []

    async def to_contact(self, scope, contact, text):
        await asyncio.sleep(0)
        self.sent.append((scope, contact, text))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class Rooms(Down):
    def __init__(self, *rooms: Room) -> None:
        super().__init__()
        self.rooms, self.asked = list(rooms), []

    async def list(self, scope, **which):
        await self._step("list")
        self.asked.append((scope, which))
        return [room for room in self.rooms if all(getattr(room, k) == v for k, v in which.items())]


def course_room(name: str, invite: str, **more) -> Room:
    return Room(**{"scope": SCOPE, "id": name, "kind": ROOM_OF_COURSE, "name": name, "channel": "telegram",
                   "invite": invite, "state": ROOM_OPEN, **more})


class Economy:
    """The books of the companies, in memory. ``wrong`` has the balance to answer for an account instead of the
    real one, and an exception there is raised."""

    def __init__(self) -> None:
        self.books: "dict[str, InMemoryTokenLedger]" = {}
        self.wrong: "dict[str, object]" = {}
        self.locked: "list[tuple]" = []

    def ledger(self, scope):
        book = self.books.setdefault(scope, InMemoryTokenLedger())
        return _Book(book, self.wrong)

    @contextlib.asynccontextmanager
    async def hero_lock(self, scope, hero):
        self.locked.append((scope, hero))
        yield

    async def give(self, hero: int, coins: int, scope: str = SCOPE) -> None:
        await self.ledger(scope).post(f"given:{hero}:{coins}", [Leg(MINT_ACCOUNT, -coins),
                                                               Leg(hero_account(hero), coins)])

    async def owe(self, hero: int, coins: int, scope: str = SCOPE) -> None:
        await self.ledger(scope).post(f"owed:{hero}:{coins}", [Leg(DEBTS_ACCOUNT, -coins),
                                                              Leg(debt_account(hero), coins)])


class _Book:
    def __init__(self, book, wrong) -> None:
        self._book, self._wrong = book, wrong
        self.post, self.posting = book.post, book.posting

    async def balance(self, account):
        answer = self._wrong.get(account)
        if isinstance(answer, Exception):
            raise answer
        return await self._book.balance(account) if account not in self._wrong else answer


def loan(due_on: dt.date, hero: int = HERO, **more) -> Loan:
    return Loan(**{"scope": SCOPE, "hero": hero, "sponsor": SPONSOR, "opened_on": "2031-02-01",
                   "terms": LoanTerms(principal=60, owed=75, due_on=due_on, return_pct=25, repay_pct=35), **more})


class Configs:
    def __init__(self, data) -> None:
        self.data = data

    async def read(self, scope):
        return None if self.data is None else StoredConfig(scope=scope, data=self.data)


class World:
    """Everything together. ``ports`` has them all, and ``heard`` what the events hook heard."""

    def __init__(self, *members: Member, answers: "tuple" = (), rooms: "tuple" = (), **more) -> None:
        self.members, self.ledger, self.sender = Members(*members), Ledger(), Sender(*answers)
        self.rooms, self.economy = Rooms(*rooms), Economy()
        self.tokens = InMemoryTokenStore(max_extras=1, now=lambda: NOW)
        self.heard: "list[tuple]" = []
        self.ports = sponsorship.SponsorPorts(**{
            "members": self.members, "texts": TEXTS, "rooms": self.rooms, "ledger": self.ledger,
            "sender": self.sender, "economy": self.economy, "economy_defaults": ECONOMY_DEFAULTS,
            "seal_key": lambda scope: f"key of {scope}".encode(),
            "events": lambda word, fields: self.heard.append((word, dict(fields))), **more})

    def words(self, event: str) -> "list[dict]":
        """What was heard of ``event``, without the company."""
        return [{k: v for k, v in fields.items() if k != "scope"} for word, fields in self.heard if word == event]

    def told(self, hero: int) -> "list[str]":
        return [text for _scope, contact, text in self.sender.sent if contact == contact_of(hero)]


def config(**blocks) -> dict:
    """:data:`CONFIG` with some of its blocks changed, key by key."""
    return {**CONFIG, **{name: {**CONFIG.get(name, {}), **block} for name, block in blocks.items()}}
