"""One conversation of a delivery, whole and in memory: the documents, the tokens, the person and the room.
Everything is invented. The texts are markers (``_league_marker``), so a test reads which one was asked for::

    rig = Rig(quota=2)
    await rig.opens("beginner")                     # the class's opening code
    reply = await rig.delivers()                    # the member pastes the code of their work
    reply = await rig.answers(right=True)
"""

from __future__ import annotations

import asyncio
import json
from datetime import date

from cogno_praxis.league import awards, delivery, path_chat
from cogno_praxis.league.keys import EPOCH
from cogno_praxis.league.question_bank import BankUnavailable, QuestionBanks, parse_bank
from cogno_praxis.league.tokens import CREDIT, OPENING, InMemoryTokenStore, LeagueToken
from tests.unit._league_documents import BANK, COURSE, Heard, bank_text, question
from tests.unit._league_doubles import CONTACT, HERO, SCOPE, Clock, Outbox, People, member
from tests.unit._league_marker import marker_texts
from tests.unit._league_wire import encode_delivery

ROOM = "room-tea"
NAME = "Iris Fable"
#: What each level pays an hour. No two are alike, so a wrong one shows.
HOURS = {"beginner": 50, "junior": 90, "mid": 130, "senior": 210}
LETTER = {"beginner": "i", "junior": "j", "mid": "p", "senior": "s"}
STEPS = ("1", "2", "3", "4")                       # the fourth is an extra one
SPECS = [*delivery.TEXTS, *awards.TEXTS, *path_chat.TEXTS]
TEXTS = marker_texts(SPECS)
CONFIG = dict(question_share=0.4, second_share=0.25, private_share=0.75, open_seconds=5_400,
              seen_seconds=864_000)
BADGES = awards.BadgeNumbers(second_try=3, referral=4, top_title=11)
ITEMS = delivery.ItemWords(step="step", call="call")

DOCUMENT = bank_text(question("G-1", "step 1"), question("G-2", "step 2", right="A"),
                     question("G-3", "step 9", right="D"), head="Steps: 1, 2, 3, 4\nExtras: 4\n") + \
    "## Upper floor\n\n" + question("U-1", "call j1", right="B") + question("U-2", "call j2") + \
    "## Attic\n\n" + question("A-1", "call p1") + "## Roof\n\n" + question("R-1", "call s1", right="A")


def a_bank(document: str = DOCUMENT, name: "str | None" = "Tea blending"):
    return parse_bank(document, BANK, name=name)


class Pocket:
    """The one open question of a person. What it was asked is counted, and ``broken`` calls fail."""

    def __init__(self) -> None:
        self.blob: "str | None" = None
        self.ttl = 0
        self.saved = 0
        self.broken: "set[str]" = set()

    async def save(self, blob: str, *, ttl_s: int) -> None:
        if "save" in self.broken:
            raise ConnectionError(f"no route for {CONTACT}")
        self.blob, self.ttl, self.saved = blob, ttl_s, self.saved + 1

    async def take(self) -> "str | None":
        if "take" in self.broken:
            raise ConnectionError(f"no route for {CONTACT}")
        blob, self.blob = self.blob, None
        return blob

    @property
    def open(self) -> dict:
        assert self.blob is not None, "no question is open"
        return json.loads(self.blob)


class Rig:
    """A member and a room. ``more`` goes to :class:`~cogno_praxis.league.delivery.DeliveryPorts`."""

    def __init__(self, *, quota: int = 0, answers: tuple = (), hero: int = HERO, contact: str = CONTACT,
                 emails: tuple = (), tokens=None, document: str = DOCUMENT,
                 name: "str | None" = "Tea blending", **more) -> None:
        self.hero = hero
        self.clock = more.pop("clock", None) or Clock()
        self.tokens = tokens if tokens is not None else InMemoryTokenStore(max_extras=1, now=self.clock)
        self.outbox, self.heard, self.pocket = Outbox(*answers), Heard(), Pocket()
        self.bank = a_bank(document, name)
        self.banks: object = QuestionBanks({self.bank.course: self.bank})
        self.student = delivery.Student(contact, NAME, emails)
        self.last: "str | None" = None
        self.ports = delivery.DeliveryPorts(**{
            "scope": SCOPE, "tokens": self.tokens, "banks": self.read_banks,
            "members": People(member(hero, contact)), "sender": self.outbox, "texts": TEXTS, "language": "en",
            "now": self.clock, "config": delivery.DeliveryConfig(**CONFIG, quota=quota), "badges": BADGES,
            "items": ITEMS, "events": self.heard, **more})

    async def read_banks(self):
        await asyncio.sleep(0)                     # another message may be read meanwhile
        if isinstance(self.banks, BaseException):
            raise self.banks
        return self.banks

    def banks_down(self) -> None:
        self.banks = BankUnavailable("list_documents")

    async def opens(self, level: str = "beginner", *, scope: str = SCOPE, hero: int = 0, contact: str = "",
                    course: str = COURSE, hours: "int | None" = None, minutes: int = 0,
                    due: str = "2031-03-20", group: str = ROOM) -> int:
        """Issue the opening code of a level, and return its number."""
        row = await self.tokens.issue(LeagueToken(
            scope, OPENING, f"opening|{group}|{course}|{level}|{due}|{hero}|{hours}", group=group,
            contact=contact, hero=hero, course=course, level=level, opened_on="2031-03-01", due_on=due,
            hours=HOURS[level] if hours is None else hours, minutes=minutes))
        self.openings = {**getattr(self, "openings", {}), level: row.number}
        return row.number

    def code(self, *, steps=("1", "2", "3"), calls=(), openings: "dict | None" = None,
             hero: "int | None" = None, referred: "int | None" = None, course: str = COURSE,
             declared=STEPS) -> str:
        """The code the member's application writes: the steps and the calls that are done, today, and the
        opening of each level."""
        given = self.openings if openings is None else openings
        return encode_delivery(
            hero=self.hero if hero is None else hero, discipline_id=course, step_ids=declared,
            base_day=(date(2031, 3, 5) - EPOCH).days, steps={step: 0 for step in steps},
            calls={call: (2, 0, 0, 0) for call in calls}, referred_hero=referred,
            openings={LETTER[level]: number for level, number in given.items()})

    async def says(self, text: object, *, room: str = ROOM, **more) -> delivery.Reply:
        return await delivery.handle(text, student=self.student, room=room, state=self.pocket,
                                     ports=self.ports, **more)

    async def delivers(self, *, room: str = ROOM, avoid: "str | None" = None, **code) -> delivery.Reply:
        return await self.says(self.code(**code), room=room, avoid_statement=avoid)

    async def answers(self, right: bool, *, room: str = ROOM) -> delivery.Reply:
        letter = self.pocket.open["letra"]
        return await self.says(letter if right else "ABCD"["ABCD".index(letter) - 1], room=room)

    async def credits(self, reason: "str | None" = None, *, hero: "int | None" = None) -> "list[LeagueToken]":
        rows = await self.tokens.of_hero(SCOPE, self.hero if hero is None else hero)
        assert all(row.kind == CREDIT for row in rows)
        return [row for row in rows if reason in (None, row.reason)]

    def results(self, what: str = "delivery") -> "list[str]":
        return [fields["result"] for fields in self.heard.of(what)]


#: The document of a course that says its steps and has no question.
NO_QUESTIONS = bank_text(head="Steps: 1, 2, 3, 4\nExtras: 4\n")
