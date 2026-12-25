"""What the league keeps about people, rooms, sends and queues: the records and the stored words. Pure.

The package has no database. The application keeps the rows, and the modules that run the league read
and write them through the protocols of :mod:`cogno_praxis.league.stores`, in the records below. Every
record belongs to one ``scope`` (a company), a member is a ``hero`` (the number of
:func:`~cogno_praxis.league.keys.hero_code`), ``contact`` is the application's opaque id of a person on
a ``channel``, and ``group`` is the id of a conversation there::

    from cogno_praxis.league.records import Loan, contract_of

    contract_of(None)                              # None: no loan, so a credit repays nothing
    contract_of(Loan("scope-1", 9, 7, terms))      # Contract(sponsor=7, due_on=..., repay_pct=...)

**The words of a stored column are constants, and their bytes do not change.** Rows already written
hold them, so a constant has an English name and keeps the stored word as its value.

**What a person typed is out of the ``repr``.** A name, an address, a contact, an invitation to a group,
an exam's document and a configuration do not show when a record is printed or ends up in a traceback.

A record is a value: it is frozen and it checks nothing. Whoever writes a row validates it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any, Optional, TypeGuard

from cogno_praxis.league.book import Contract
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import (
    STATE_ACTIVE,
    STATE_BLOCKED,
    STATE_PENDING_EMAIL,
    EntryDecision,
)
from cogno_praxis.league.promotion import ORIGIN_MEMBER, ORIGIN_TEAM

__all__ = [
    "COURSE_ID_RE", "ROOM_COURSE_ID_RE",
    "TITLE_BY_CERTIFICATE", "TITLE_BY_LEAGUE", "TITLE_BY_TEAM", "TITLE_SOURCES",
    "MEMBER_STATES",
    "ROOM_ENTRY", "ROOM_OF_TITLE", "ROOM_OF_COURSE", "ROOM_KINDS",
    "ROOM_PLANNED", "ROOM_OPEN", "ROOM_FULL", "ROOM_CLOSED", "ROOM_STATES",
    "WAIT_OPEN", "WAIT_TOLD", "WAIT_JOINED", "WAIT_LEFT", "WAIT_STATES",
    "SUBJECT_CERTIFICATE", "SUBJECT_DELIVERY", "SUBJECT_WELCOME", "SUBJECT_RECEPTION", "QUEUE_SUBJECTS",
    "BATCH_SENDING", "BATCH_SENT", "BATCH_FAILED", "BATCH_STATES",
    "SENT_ROOM_NOTICE", "SENT_TEAM_NOTICE", "SENT_WELCOME", "SENT_NARRATION", "SENT_HERO_CODE",
    "SENT_TITLE_NOTICE", "SENT_DUE_NOTICE", "SENT_CALL", "SENT_GALLERY", "SENT_TERM", "SENT_TERM_ROOM",
    "SENT_PACKAGE", "SENT_RECEPTION_NOTICE", "SENT_RECEPTION_REMOVAL", "SENT_RECEPTION_TEAM",
    "SENT_KINDS", "SENT_UNCAPPED",
    "REQUEST_OPEN", "REQUEST_SPONSOR_AGREED", "REQUEST_APPROVED", "REQUEST_REFUSED", "REQUEST_EXPIRED",
    "REQUEST_STATES", "REQUEST_LIVE", "REQUEST_ORIGINS",
    "DECISION_SPONSOR_AGREES", "DECISION_APPROVE", "DECISION_REFUSE", "DECISION_EXPIRE",
    "REQUEST_DECISIONS", "REQUEST_DECIDED_FROM", "REQUEST_DECIDED_TO",
    "FINAL_EXAM", "TERM_WARN", "TERM_ALERT", "TERM_RETURN", "TERM_MARKS",
    "BLOCK_EXAM", "BLOCK_TERM", "BLOCK_RECEPTION", "BLOCK_NEWS", "CONFIG_BLOCKS",
    "MEMBER_DECISIONS", "OWNER_DECISIONS",
    "Member", "TitleRequest", "Exit", "Loan", "StoredExam", "Term", "ActiveMember",
    "Room", "Waiting", "QueueItem", "Batch", "ReadyGroup", "Sent", "StoredConfig",
    "contract_of", "contract_of_member",
]

# ── the id of a course ───────────────────────────────────────────────────────────────────────────────
# Two rules, on purpose: a room's course may have a hyphen, and rows with one exist. Use them with
# ``fullmatch``, because ``match`` with a ``$`` would let a line break through at the end.

#: The shape of a course of the path, or of a document. Two words of this shape are reserved, so whether one is
#: a course is asked of :func:`cogno_praxis.league.tokens.is_course`.
COURSE_ID_RE = re.compile(r"[a-z0-9_]{1,64}")
#: The course of a room.
ROOM_COURSE_ID_RE = re.compile(r"[a-z0-9_-]{1,64}")

# ── a member ─────────────────────────────────────────────────────────────────────────────────────────
#: Who gave a member the title they hold: their certificate, a promotion of the league, or the team.
TITLE_BY_CERTIFICATE = "cert_site"
TITLE_BY_LEAGUE = "cogno"
TITLE_BY_TEAM = "equipe"
TITLE_SOURCES = (TITLE_BY_CERTIFICATE, TITLE_BY_LEAGUE, TITLE_BY_TEAM)
#: The states of a membership, the words of :mod:`cogno_praxis.league.entry`. The states of a member who
#: left are :data:`cogno_praxis.league.registry.EXIT_STATES`.
MEMBER_STATES = (STATE_ACTIVE, STATE_PENDING_EMAIL, STATE_BLOCKED)

# ── a room, and the wait for one ─────────────────────────────────────────────────────────────────────
#: The entry room is where people arrive. The other rooms belong to a title or to a course, never to both.
ROOM_ENTRY = "portao"
ROOM_OF_TITLE = "sala"
ROOM_OF_COURSE = "curso"
ROOM_KINDS = (ROOM_ENTRY, ROOM_OF_TITLE, ROOM_OF_COURSE)
ROOM_PLANNED = "planejada"
ROOM_OPEN = "aberta"
ROOM_FULL = "cheia"
ROOM_CLOSED = "encerrada"
ROOM_STATES = (ROOM_PLANNED, ROOM_OPEN, ROOM_FULL, ROOM_CLOSED)
WAIT_OPEN = "esperando"
WAIT_TOLD = "avisado"
WAIT_JOINED = "entrou"
WAIT_LEFT = "saiu"
WAIT_STATES = (WAIT_OPEN, WAIT_TOLD, WAIT_JOINED, WAIT_LEFT)

# ── the queue, its batches and the sends ─────────────────────────────────────────────────────────────
#: What an item of the queue is about.
SUBJECT_CERTIFICATE = "cert"
SUBJECT_DELIVERY = "liga2"
SUBJECT_WELCOME = "boas_vindas"
SUBJECT_RECEPTION = "recepcao"
QUEUE_SUBJECTS = (SUBJECT_CERTIFICATE, SUBJECT_DELIVERY, SUBJECT_WELCOME, SUBJECT_RECEPTION)
BATCH_SENDING = "enviando"
BATCH_SENT = "enviado"
BATCH_FAILED = "falhou"
BATCH_STATES = (BATCH_SENDING, BATCH_SENT, BATCH_FAILED)
#: What the league sends without being asked, by kind. A line of the ledger of sends has one of them.
SENT_ROOM_NOTICE = "aviso_sala"              # a place in a room, to one person who waited for it
SENT_TEAM_NOTICE = "aviso_dono"              # to whoever runs the league
SENT_WELCOME = "boas_vindas"                 # the greeting of the day, in a room
SENT_NARRATION = "narracao"                  # a recorded scene, in a room
SENT_HERO_CODE = "heroi"                     # their code, to a member
SENT_TITLE_NOTICE = "aviso_titulo"           # a title request, to the sponsor who answers it
SENT_DUE_NOTICE = "aviso_vencimento"         # an overdue loan, to who owes it
SENT_CALL = "chamado"                        # the next call of a story, in a room
SENT_GALLERY = "portao"                      # a link of the gallery, in a room
SENT_TERM = "prazo"                          # a step of a member's own deadline, in private
SENT_TERM_ROOM = "prazo_sala"                # the line about it in the room
SENT_PACKAGE = "pacote"                      # what a newcomer gets in private
# The reception is not the entry room: it is who joins the group of an open room.
SENT_RECEPTION_NOTICE = "recepcao_aviso"     # to who joined such a group without a certificate
SENT_RECEPTION_REMOVAL = "recepcao_saida"    # a removal from it
SENT_RECEPTION_TEAM = "recepcao_equipe"      # what one pass over it found, to the team
SENT_KINDS = (
    SENT_ROOM_NOTICE, SENT_TEAM_NOTICE, SENT_WELCOME, SENT_NARRATION, SENT_HERO_CODE, SENT_TITLE_NOTICE,
    SENT_DUE_NOTICE, SENT_CALL, SENT_GALLERY, SENT_TERM, SENT_TERM_ROOM, SENT_PACKAGE,
    SENT_RECEPTION_NOTICE, SENT_RECEPTION_REMOVAL, SENT_RECEPTION_TEAM)
#: The kinds that spend nothing of the day's limit and do not move its spacing. Each one answers what one
#: person has just done, or tells the team about it.
SENT_UNCAPPED = (SENT_PACKAGE, SENT_RECEPTION_NOTICE, SENT_RECEPTION_REMOVAL, SENT_RECEPTION_TEAM)

# ── a request for a title ────────────────────────────────────────────────────────────────────────────
REQUEST_OPEN = "aberto"
REQUEST_SPONSOR_AGREED = "aprovado_padrinho"
REQUEST_APPROVED = "aprovado"
REQUEST_REFUSED = "recusado"
REQUEST_EXPIRED = "expirado"
REQUEST_STATES = (REQUEST_OPEN, REQUEST_SPONSOR_AGREED, REQUEST_APPROVED, REQUEST_REFUSED, REQUEST_EXPIRED)
#: The states that still wait for a decision. A member has at most one request in them.
REQUEST_LIVE = (REQUEST_OPEN, REQUEST_SPONSOR_AGREED)
REQUEST_ORIGINS = (ORIGIN_MEMBER, ORIGIN_TEAM)
DECISION_SPONSOR_AGREES = "aprovar_padrinho"
DECISION_APPROVE = "aprovar"
DECISION_REFUSE = "recusar"
DECISION_EXPIRE = "expirar"
REQUEST_DECISIONS = (DECISION_SPONSOR_AGREES, DECISION_APPROVE, DECISION_REFUSE, DECISION_EXPIRE)
#: The state machine of a request: the states each decision may be taken from, and the one it leads to. A
#: request the sponsor has already agreed to does not expire, because the league is the one that is late.
REQUEST_DECIDED_FROM: "Mapping[str, tuple[str, ...]]" = MappingProxyType({
    DECISION_SPONSOR_AGREES: (REQUEST_OPEN,),
    DECISION_APPROVE: (REQUEST_OPEN, REQUEST_SPONSOR_AGREED),
    DECISION_REFUSE: (REQUEST_OPEN, REQUEST_SPONSOR_AGREED),
    DECISION_EXPIRE: (REQUEST_OPEN,)})
REQUEST_DECIDED_TO: "Mapping[str, str]" = MappingProxyType({
    DECISION_SPONSOR_AGREES: REQUEST_SPONSOR_AGREED,
    DECISION_APPROVE: REQUEST_APPROVED,
    DECISION_REFUSE: REQUEST_REFUSED,
    DECISION_EXPIRE: REQUEST_EXPIRED})

# ── exams, the deadline and the configuration ────────────────────────────────────────────────────────
#: The key of the exam that ends the path. Every other key of a member's exams is a course.
FINAL_EXAM = "_exit"
#: The steps of a member's deadline. Each is recorded once per round.
TERM_WARN = "warn"
TERM_ALERT = "alert"
TERM_RETURN = "return"
TERM_MARKS = (TERM_WARN, TERM_ALERT, TERM_RETURN)
#: The blocks of the configuration that are written one at a time. An absent one is switched off.
BLOCK_EXAM = "exam"
BLOCK_TERM = "term"
BLOCK_RECEPTION = "reception"
BLOCK_NEWS = "news"
CONFIG_BLOCKS = (BLOCK_EXAM, BLOCK_TERM, BLOCK_RECEPTION, BLOCK_NEWS)

# ── the decisions on an entry ────────────────────────────────────────────────────────────────────────
#: The outcomes, as an item of the queue stores them, in which the sender is a recognised member.
MEMBER_DECISIONS: "frozenset[str]" = frozenset(d.value for d in (
    EntryDecision.NEW, EntryDecision.AGAIN_SAME, EntryDecision.TITLE_CONFIRMED))
#: The decisions in which the certificate is the sender's own, so what came with it is their declaration
#: and may be recorded. In every other one it may be somebody else's.
OWNER_DECISIONS: "frozenset[EntryDecision]" = frozenset({
    EntryDecision.NEW, EntryDecision.AGAIN_SAME, EntryDecision.TITLE_CONFIRMED,
    EntryDecision.TITLE_UNCONFIRMED})


# ── the records ──────────────────────────────────────────────────────────────────────────────────────
# An instant is an ISO string, as the store wrote it, and ``None`` when the thing has not happened. A field
# that ends in ``_at`` is an instant, and one that ends in ``_on`` is a day. The ``repr`` of a record shows
# nothing a person typed, no address, and no id of a room or a group, which can have a phone number in it.

@dataclass(frozen=True)
class Member:
    """One member of the league: one person, one hero. ``contact`` is the first number the person came
    from, and ``name`` the one the application knows.

    * ``title`` and who gave it (:data:`TITLE_SOURCES`), ``age_band`` and ``state``
      (:data:`MEMBER_STATES`), which is blocked when nobody says it;
    * ``entry_group`` is the group the first certificate was pasted in, ``""`` for one sent in private.
      Like ``channel``, it is written once;
    * ``sponsor`` is a hero or ``None``, and ``sponsor_set`` tells «said they have none» from «has not
      said». ``sponsor_confirmed`` is the sponsor's own word;
    * ``public`` is the member's choice to be listed, under ``public_name``;
    * ``request``, ``exit`` and ``loan`` are the title request, the way out and the loan, if there is
      one. The balance of a loan is never here: the book has it."""

    scope: str
    hero: int
    contact: str = field(default="", repr=False)
    channel: str = ""
    name: str = field(default="", repr=False)
    title: int = 0
    title_by: str = TITLE_BY_CERTIFICATE
    age_band: int = 0
    state: str = STATE_BLOCKED
    title_at: "Optional[str]" = None
    certificate_day: "Optional[str]" = None
    created_at: "Optional[str]" = None
    entry_group: str = field(default="", repr=False)
    sponsor: "Optional[int]" = None
    sponsor_set: bool = False
    sponsor_confirmed: bool = False
    github: str = field(default="", repr=False)
    public: bool = False
    public_name: str = field(default="", repr=False)
    request: "Optional[TitleRequest]" = None
    exit: "Optional[Exit]" = None
    loan: "Optional[Loan]" = None


@dataclass(frozen=True)
class TitleRequest:
    """One request for a title, the only one a member has. ``origin`` is who opened it
    (:data:`REQUEST_ORIGINS`), ``sponsor`` the hero whose word it needs, and ``decided_by`` the hero who
    took the last decision."""

    scope: str
    hero: int
    from_title: int = 0
    to_title: int = 1
    origin: str = ORIGIN_MEMBER
    sponsor: "Optional[int]" = None
    state: str = REQUEST_OPEN
    opened_at: "Optional[str]" = None
    sponsor_at: "Optional[str]" = None
    decided_at: "Optional[str]" = None
    decided_by: "Optional[int]" = None


@dataclass(frozen=True)
class Exit:
    """How a member left the registry. ``state`` is one of
    :data:`cogno_praxis.league.registry.EXIT_STATES`, and ``by`` the opaque id of who recorded it."""

    scope: str
    hero: int
    state: str
    left_at: "Optional[str]" = None
    by: str = field(default="", repr=False)


@dataclass(frozen=True)
class Loan:
    """One loan of a sponsor to a protégé, written once. ``hero`` is the protégé, who owes, and ``sponsor``
    the hero who lent. ``opened_on`` is the day it was made. The numbers are the frozen
    :class:`~cogno_praxis.league.economy.LoanTerms`; what is still owed is in the book."""

    scope: str
    hero: int
    sponsor: int
    terms: LoanTerms
    opened_on: "Optional[str]" = None


@dataclass(frozen=True)
class StoredExam:
    """One member's record of one exam, as it is stored. ``sheet`` is the document
    :func:`cogno_praxis.league.exam.from_json` reads, ``None`` only when there is none yet: a damaged one is
    here as it was stored. ``rev`` is the revision it was read at, 0 without a record, and the one a write
    has to name."""

    rev: int = 0
    sheet: "Any" = field(default=None, repr=False)


@dataclass(frozen=True)
class Term:
    """One member's deadline. ``started_at`` is when the clock of this ``round`` began, the member's
    ``created_at`` when nothing else started it, and the other three are when each of :data:`TERM_MARKS`
    happened in it. With ``out_at`` set, the member is out until a new round begins."""

    started_at: "Optional[str]" = None
    round: int = 1
    warned_at: "Optional[str]" = None
    alerted_at: "Optional[str]" = None
    out_at: "Optional[str]" = None


@dataclass(frozen=True)
class ActiveMember:
    """What the daily run over the deadlines reads of a member: how to reach them, their clock, and when
    each exam was passed (``{<course>: <when>}``)."""

    scope: str
    hero: int
    contact: str = field(default="", repr=False)
    channel: str = ""
    title: int = 0
    term: Term = field(default_factory=Term)
    exams_passed: "dict[str, str]" = field(default_factory=dict)


@dataclass(frozen=True)
class Room:
    """One room of the league. ``kind`` is one of :data:`ROOM_KINDS`: a room of a title has ``title``, and a
    room of a course has ``course`` and no title. ``group`` is ``""`` until the room is tied to a group, and
    ``invite``, the link that lets somebody in, is ``""`` until it is made.

    ``story`` to ``origin_scene`` are for a room that is told a story."""

    scope: str
    id: str = field(repr=False)
    kind: str = ROOM_OF_TITLE
    name: str = field(default="", repr=False)
    title: "Optional[int]" = None
    channel: str = ""
    group: str = field(default="", repr=False)
    invite: str = field(default="", repr=False)
    course: str = ""
    minimum: int = 0
    capacity: "Optional[int]" = None
    state: str = ROOM_PLANNED
    story: str = ""
    story_version: int = 0
    edition: int = 0
    starts_on: "Optional[str]" = None
    ends_on: "Optional[str]" = None
    parent: str = field(default="", repr=False)
    origin_scene: str = ""
    created_at: "Optional[str]" = None
    updated_at: "Optional[str]" = None


@dataclass(frozen=True)
class Waiting:
    """One member who waits for a room of ``title`` on ``channel``. ``room`` is the one they were told
    about."""

    scope: str
    hero: int
    contact: str = field(default="", repr=False)
    title: int = 0
    channel: str = ""
    room: "Optional[str]" = field(default=None, repr=False)
    state: str = WAIT_OPEN
    since: "Optional[str]" = None
    told_at: "Optional[str]" = None
    joined_at: "Optional[str]" = None


@dataclass(frozen=True)
class QueueItem:
    """One arrival that waits for a reply to the whole room. ``key`` is the hero in text, or the ADDRESS of
    somebody who joined and has no hero, so it is as private as ``contact`` and is never logged.
    ``shown_name`` is the name that may be said there, ``""`` when the person is not to be named. The store
    gives ``id``, and ``batch`` is ``None`` until a batch takes the item."""

    scope: str
    channel: str
    group: str = field(repr=False)
    subject: str
    key: str = field(default="", repr=False)
    contact: str = field(default="", repr=False)
    shown_name: str = field(default="", repr=False)
    outcome: str = ""
    message: str = ""
    id: int = 0
    batch: "Optional[str]" = None
    received_at: "Optional[str]" = None


@dataclass(frozen=True)
class Batch:
    """One reply to several items of the queue. It is stored before it is sent, so one that a restart cut
    short is found again in :data:`BATCH_SENDING`."""

    scope: str
    id: str
    channel: str = ""
    group: str = field(default="", repr=False)
    subject: str = ""
    size: int = 0
    state: str = BATCH_SENDING
    attempts: int = 0
    created_at: "Optional[str]" = None
    next_attempt_at: "Optional[str]" = None
    sent_at: "Optional[str]" = None


@dataclass(frozen=True)
class ReadyGroup:
    """The items of one group and subject that no batch has taken: the first and the last arrival, and how
    many. :func:`cogno_praxis.league.entry.batch_due` says whether it is time to reply."""

    scope: str
    channel: str
    group: str = field(repr=False)
    subject: str
    first: str
    last: str
    n: int


@dataclass(frozen=True)
class Sent:
    """One line of the ledger of what the league sent without being asked. ``kind`` is one of
    :data:`SENT_KINDS` and ``day`` the day in the company's zone. ``ok`` is True only when it was delivered:
    a line without it is a send that failed, or one that was reserved and has no answer yet.

    ``ref`` names the event, so the same one is not sent twice. The ledger takes one reservation for each
    ``kind`` and ``ref``, so what goes to one person says who in it. That of :data:`SENT_ROOM_NOTICE` is
    the person who waited AND the room: two people may wait for the same one, and a person who was told
    about a room is told about the next one too.

    A send that was refused is a line of its own, under the ``ref`` it had with ``|refused`` after it, so
    the event itself is free to be tried again and the refusals are still counted."""

    scope: str
    channel: str
    kind: str
    day: str = ""
    contact: str = field(default="", repr=False)
    ref: str = field(default="", repr=False)
    ok: bool = False
    id: int = 0
    sent_at: "Optional[str]" = None


@dataclass(frozen=True)
class StoredConfig:
    """The configuration of one company's league. ``data`` is the JSON document, which each module reads
    with its own defaults, and ``version`` the one a write has to name."""

    scope: str
    data: "dict[str, Any]" = field(default_factory=dict, repr=False)
    version: int = 0
    updated_at: "Optional[str]" = None
    updated_by: str = field(default="", repr=False)


# ── from a stored loan to what the book repays ───────────────────────────────────────────────────────
_MAX_HERO = (1 << 30) - 1


def _whole(value: object, lo: int, hi: int) -> "TypeGuard[int]":
    """Whether ``value`` is an int from ``lo`` to ``hi``. A bool is not one."""
    return type(value) is int and lo <= value <= hi


def contract_of(loan: "Any") -> "Optional[Contract]":
    """The terms a stored :class:`Loan` repays under, for
    :func:`cogno_praxis.league.book.post_credits`, or ``None`` when there is no loan.

    A loan that cannot be read is ``None`` too, so a credit is booked whole and nothing is paid to the
    wrong hero: one with no due date, a sponsor who is not a hero or is the debtor, or a share that is
    not a percentage. What is still owed is not lost by it, because the book keeps the debt."""
    terms = getattr(loan, "terms", None)
    due_on = getattr(terms, "due_on", None)
    # A datetime is a date to ``isinstance``, and comparing the two raises in the middle of a posting.
    if not isinstance(due_on, date) or isinstance(due_on, datetime):
        return None
    sponsor = getattr(loan, "sponsor", None)
    repay_pct = getattr(terms, "repay_pct", None)
    if not _whole(sponsor, 1, _MAX_HERO) or not _whole(repay_pct, 0, 100):
        return None
    if sponsor == getattr(loan, "hero", None):
        return None
    return Contract(sponsor=sponsor, due_on=due_on, repay_pct=repay_pct)


def contract_of_member(member: "Any") -> "Optional[Contract]":
    """:func:`contract_of` the loan of a :class:`Member`."""
    return contract_of(getattr(member, "loan", None))
