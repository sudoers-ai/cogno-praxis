"""The storage of a league in the memory of one process, for tests and for trying things out.

One class for each protocol of :mod:`cogno_praxis.league.stores`, and one for the texts a company wrote
(:class:`~cogno_praxis.league.texts.OwnTexts`). They answer what the application's own stores have to answer,
so what runs over these runs over a database::

    from cogno_praxis.league.memory import InMemoryMembersStore, InMemoryPeople, InMemoryWaitingListStore
    from cogno_praxis.league.records import Member

    people = InMemoryPeople()
    await people.register("scope-1", "contact-1", "Ana")    # the application knows the person first
    members, waits = InMemoryMembersStore(people), InMemoryWaitingListStore(people)
    await members.claim(Member("scope-1", 7, contact="contact-1", channel="whatsapp"))

* **The people are one table**, :class:`InMemoryPeople`. The members and the waits are read from it, so the
  stores of one league are built over the same one. Like the application's, it is filled before anybody is a
  member, and a contact it does not know is refused.
* **A company is always asked for.** An empty one is refused, and what belongs to another is not there.
* **One hero is one person.** A number that is no hero (``True``, ``7.0``, ``None``) is nobody's, and what
  would leave two people under one hero is refused.
* **What comes out is a copy** wherever it could be changed, and what goes in is copied too.
* **Two instants are compared as instants**, whatever zone each was written in. One with no zone is in UTC,
  and an ``at`` that cannot be read is refused.

**The rules of a row** are the ``validate_*`` functions, one for each record, and :func:`plain_sheet` for the
document of an exam. They ask nothing of the storage, so a store over a database can use them too. Every
refusal is a :class:`~cogno_praxis.league.errors.LeagueDataError` with a closed word, the field and what is
wrong with it (``"title_invalid"``, ``"scope_required"``), and never the value.

``rename`` and ``put`` are in no protocol. They are how a test or a demonstration writes what the application
writes by itself: a room, a configuration, or a member as they already are. ``register`` is the one an entry
asks the application for.

Nothing here waits for anything, so each method runs whole before another one starts, and of two callers only
one wins. That holds inside one event loop, not between threads.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from typing import Any, Optional, Union

from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import MAX_BAND, MIN_BAND, STATE_ACTIVE
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.exam import PASSED_AT_KEY, has_passed
from cogno_praxis.league.promotion import MAX_TITLE
from cogno_praxis.league.records import (
    _MAX_HERO,
    BATCH_SENDING,
    BATCH_SENT,
    BATCH_STATES,
    DECISION_APPROVE,
    DECISION_SPONSOR_AGREES,
    MEMBER_STATES,
    QUEUE_SUBJECTS,
    REQUEST_DECIDED_FROM,
    REQUEST_DECIDED_TO,
    REQUEST_DECISIONS,
    REQUEST_LIVE,
    REQUEST_OPEN,
    REQUEST_ORIGINS,
    REQUEST_STATES,
    ROOM_COURSE_ID_RE,
    ROOM_KINDS,
    ROOM_OF_COURSE,
    ROOM_STATES,
    SENT_KINDS,
    SENT_UNCAPPED,
    TERM_ALERT,
    TERM_MARKS,
    TERM_WARN,
    TITLE_BY_LEAGUE,
    TITLE_SOURCES,
    WAIT_JOINED,
    WAIT_OPEN,
    WAIT_STATES,
    WAIT_TOLD,
    ActiveMember,
    Batch,
    Exit,
    Loan,
    Member,
    QueueItem,
    ReadyGroup,
    Room,
    Sent,
    StoredConfig,
    StoredExam,
    Term,
    TitleRequest,
    Waiting,
    _whole,
)
from cogno_praxis.league.registry import EXIT_STATES
from cogno_praxis.league.sponsor import SponsorLink
from cogno_praxis.league.stores import Rise
from cogno_praxis.league.tokens import LEAGUE_COURSE

__all__ = [
    "InMemoryPeople", "InMemoryMembersStore", "InMemoryRoomsStore", "InMemoryWaitingListStore",
    "InMemoryQueueStore", "InMemoryBatchesStore", "InMemorySendLedger", "InMemoryLeagueConfigStore",
    "InMemoryOwnTexts",
    "validate_member", "validate_request", "validate_exit", "validate_loan", "validate_room",
    "validate_waiting", "validate_item", "validate_batch", "validate_sent", "validate_exam_id", "plain_sheet",
]

#: The most places of a room, and the most tries or items of a batch.
_MAX_PLACES = 1_000_000
_MAX_COUNT = 10_000_000
_START = datetime.min.replace(tzinfo=timezone.utc)


# ── one value ────────────────────────────────────────────────────────────────────────────────────────
def _scope(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise LeagueDataError("scope_required")


def _string(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise LeagueDataError(f"{name}_invalid")


def _text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise LeagueDataError(f"{name}_invalid")


def _number(value: object, lo: int, hi: int, name: str) -> None:
    if not _whole(value, lo, hi):
        raise LeagueDataError(f"{name}_invalid")


def _hero(value: object, name: str = "hero") -> None:
    _number(value, 1, _MAX_HERO, name)


def _one_of(value: object, words: "Iterable[str]", name: str) -> None:
    if not isinstance(value, str) or value not in words:
        raise LeagueDataError(f"{name}_invalid")


def _switch(value: object, name: str) -> None:
    if type(value) is not bool:
        raise LeagueDataError(f"{name}_invalid")


def _instant(value: object, name: str = "at") -> datetime:
    """The instant an ISO string says. One with no zone is in UTC."""
    text = value if isinstance(value, str) else ""
    moment = None
    try:
        # Python 3.10 does not read the «Z» of UTC.
        moment = datetime.fromisoformat(f"{text[:-1]}+00:00" if text.endswith("Z") else text)
    except ValueError:
        pass                         # refused below, so that the value does not ride along with the refusal
    if moment is None:
        raise LeagueDataError(f"{name}_invalid")
    return moment.replace(tzinfo=timezone.utc) if moment.utcoffset() is None else moment


def _moments(rec: object, *names: str) -> None:
    """Each of these is a text, or has not happened. The text is not read: a damaged one is handed back as it
    is, for the module that reads it to refuse."""
    for name in names:
        if getattr(rec, name) is not None:
            _string(getattr(rec, name), name)


def _strings(rec: object, *names: str) -> None:
    for name in names:
        _string(getattr(rec, name), name)


# ── one row ──────────────────────────────────────────────────────────────────────────────────────────
def validate_member(rec: Member) -> None:
    """Whether a member may be stored, with the request, the exit and the loan they carry, which have to be
    their own. A sponsor was said by the member, and only one that was said is confirmed."""
    _scope(rec.scope)
    _hero(rec.hero)
    _text(rec.contact, "contact")
    _text(rec.channel, "channel")
    _number(rec.title, 0, MAX_TITLE, "title")
    _one_of(rec.title_by, TITLE_SOURCES, "title_by")
    _number(rec.age_band, MIN_BAND, MAX_BAND, "age_band")
    _one_of(rec.state, MEMBER_STATES, "state")
    _strings(rec, "name", "entry_group", "github", "public_name")
    _moments(rec, "title_at", "certificate_day", "created_at")
    for name in ("sponsor_set", "sponsor_confirmed", "public"):
        _switch(getattr(rec, name), name)
    if rec.sponsor is not None:
        _hero(rec.sponsor, "sponsor")
    if (rec.sponsor is not None and not rec.sponsor_set) or (rec.sponsor is None and rec.sponsor_confirmed):
        raise LeagueDataError("sponsor_invalid")
    if rec.request is not None:
        validate_request(rec.request)
        _of_member(rec, rec.request, "request")
    if rec.exit is not None:
        validate_exit(rec.exit)
        _of_member(rec, rec.exit, "exit")
    if rec.loan is not None:
        validate_loan(rec.loan)
        _of_member(rec, rec.loan, "loan")


def _of_member(rec: Member, own: "Union[TitleRequest, Exit, Loan]", name: str) -> None:
    if (own.scope, own.hero) != (rec.scope, rec.hero):
        raise LeagueDataError(f"{name}_of_another")


def validate_request(rec: TitleRequest) -> None:
    _scope(rec.scope)
    _hero(rec.hero)
    _number(rec.from_title, 0, MAX_TITLE, "from_title")
    _number(rec.to_title, 1, MAX_TITLE, "to_title")
    _one_of(rec.origin, REQUEST_ORIGINS, "origin")
    _one_of(rec.state, REQUEST_STATES, "state")
    if rec.sponsor is not None:
        _hero(rec.sponsor, "sponsor")
    if rec.decided_by is not None:
        _hero(rec.decided_by, "decided_by")
    _moments(rec, "opened_at", "sponsor_at", "decided_at")


def validate_exit(rec: Exit) -> None:
    _scope(rec.scope)
    _hero(rec.hero)
    _one_of(rec.state, EXIT_STATES, "state")
    _moments(rec, "left_at")
    _string(rec.by, "by")


def validate_loan(rec: Loan) -> None:
    """Whether a loan may be stored. Only its form is judged: what is owed and when are the rules of
    :mod:`cogno_praxis.league.economy`. One with no due date is refused, because it would never repay
    (:func:`cogno_praxis.league.records.contract_of`)."""
    _scope(rec.scope)
    _hero(rec.hero)
    _hero(rec.sponsor, "sponsor")
    if rec.sponsor == rec.hero:
        raise LeagueDataError("sponsor_invalid")
    terms = rec.terms
    if not isinstance(terms, LoanTerms):
        raise LeagueDataError("terms_invalid")
    _number(terms.principal, 0, _MAX_HERO, "principal")
    _number(terms.owed, 0, _MAX_HERO, "owed")
    _number(terms.return_pct, 0, 100, "return_pct")
    _number(terms.repay_pct, 0, 100, "repay_pct")
    if not isinstance(terms.due_on, date) or isinstance(terms.due_on, datetime):
        raise LeagueDataError("due_on_invalid")
    _moments(rec, "opened_on")


def validate_room(rec: Room) -> None:
    """Whether a room may be stored. A room of a course has no title, and its course is not the reserved
    word :data:`~cogno_praxis.league.tokens.LEAGUE_COURSE`."""
    _scope(rec.scope)
    _text(rec.id, "id")
    _one_of(rec.kind, ROOM_KINDS, "kind")
    _one_of(rec.state, ROOM_STATES, "state")
    _strings(rec, "name", "channel", "group", "invite", "course", "story", "parent", "origin_scene")
    if rec.title is not None:
        _number(rec.title, 0, MAX_TITLE, "title")
        if rec.kind == ROOM_OF_COURSE:
            raise LeagueDataError("title_invalid")
    if rec.course and (not ROOM_COURSE_ID_RE.fullmatch(rec.course) or rec.course == LEAGUE_COURSE):
        raise LeagueDataError("course_invalid")
    _number(rec.minimum, 0, _MAX_PLACES, "minimum")
    if rec.capacity is not None:
        _number(rec.capacity, 0, _MAX_PLACES, "capacity")
    _number(rec.story_version, 0, _MAX_COUNT, "story_version")
    _number(rec.edition, 0, _MAX_COUNT, "edition")
    _moments(rec, "starts_on", "ends_on", "created_at", "updated_at")


def validate_waiting(rec: Waiting) -> None:
    _scope(rec.scope)
    _hero(rec.hero)
    _text(rec.contact, "contact")
    _number(rec.title, 0, MAX_TITLE, "title")
    _text(rec.channel, "channel")
    _one_of(rec.state, WAIT_STATES, "state")
    if rec.room is not None:
        _text(rec.room, "room")
    _moments(rec, "told_at", "joined_at")
    if rec.since is not None:
        _instant(rec.since, "since")


def validate_item(rec: QueueItem) -> None:
    """Whether an arrival may wait in the queue. ``id``, ``batch`` and ``received_at`` are the store's."""
    _scope(rec.scope)
    _text(rec.channel, "channel")
    _text(rec.group, "group")
    _one_of(rec.subject, QUEUE_SUBJECTS, "subject")
    _text(rec.key, "key")
    _strings(rec, "contact", "shown_name", "outcome", "message")


def validate_batch(rec: Batch) -> None:
    _scope(rec.scope)
    _text(rec.id, "id")
    _text(rec.channel, "channel")
    _text(rec.group, "group")
    _one_of(rec.subject, QUEUE_SUBJECTS, "subject")
    _one_of(rec.state, BATCH_STATES, "state")
    _number(rec.size, 0, _MAX_COUNT, "size")
    _number(rec.attempts, 0, _MAX_COUNT, "attempts")
    _moments(rec, "created_at", "sent_at")
    if rec.next_attempt_at is not None:
        _instant(rec.next_attempt_at, "next_attempt_at")


def validate_sent(rec: Sent) -> None:
    """Whether a line may be in the ledger of sends. ``id`` and ``sent_at`` are the store's."""
    _scope(rec.scope)
    _text(rec.channel, "channel")
    _one_of(rec.kind, SENT_KINDS, "kind")
    _text(rec.day, "day")
    _strings(rec, "contact", "ref")
    _switch(rec.ok, "ok")


def validate_exam_id(course: object) -> None:
    """Whether an exam is kept under this name: the id of a course, or
    :data:`~cogno_praxis.league.records.FINAL_EXAM`, which has the shape of one."""
    if not isinstance(course, str) or not ROOM_COURSE_ID_RE.fullmatch(course):
        raise LeagueDataError("course_invalid")


def _no_nul(found: "dict[str, Any]") -> "dict[str, Any]":
    return {key: value.replace("\x00", "") if isinstance(value, str) else value
            for key, value in found.items()}


def plain_sheet(sheet: object) -> "dict[str, Any]":
    """The document of an exam as the next read gives it: written as JSON and read again. What is not plain
    JSON is refused, and so is a document with a ``rev`` of its own, because the revision is the store's.

    The NUL character is taken out of the values that are text. It says nothing, and some databases have no
    place for it."""
    plain = None
    if isinstance(sheet, dict) and "rev" not in sheet:
        try:
            plain = json.loads(json.dumps(sheet, allow_nan=False), object_hook=_no_nul)
        except (TypeError, ValueError, RecursionError):
            pass                     # refused below, as an instant is
    if plain is None:
        raise LeagueDataError("sheet_invalid")
    return dict(plain)


# ── the people, and who of them is a member ──────────────────────────────────────────────────────────
@dataclass(repr=False)
class _Person:
    """What the league keeps about one person of a company. The codes are those of a sponsor."""

    contact: str
    name: str
    member: "Optional[Member]" = None
    term: "Optional[Term]" = None
    exams: "dict[str, StoredExam]" = field(default_factory=dict)
    codes: "dict[str, dict[str, Any]]" = field(default_factory=dict)
    waits: "dict[str, Waiting]" = field(default_factory=dict)


class InMemoryPeople:
    """The people an application knows: the table :class:`InMemoryMembersStore` and
    :class:`InMemoryWaitingListStore` read, which they share."""

    def __init__(self) -> None:
        self._rows: "dict[str, dict[str, _Person]]" = {}

    async def register(self, scope: str, contact: str, name: str = "") -> None:
        """Make a person known. One who already is keeps the name they have. It is what an entry is given as
        :attr:`~cogno_praxis.league.enrollment.EntryPorts.register`."""
        _scope(scope)
        _text(contact, "contact")
        _string(name, "name")
        self._rows.setdefault(scope, {}).setdefault(contact, _Person(contact, name))

    def rename(self, scope: str, contact: str, name: str) -> None:
        """Change the name a person is known by."""
        _string(name, "name")
        self._known(scope, contact).name = name

    def _of(self, scope: str) -> "list[_Person]":
        _scope(scope)
        return list(self._rows.get(scope, {}).values())

    def _find(self, scope: str, contact: object) -> "Optional[_Person]":
        _scope(scope)
        return self._rows.get(scope, {}).get(contact) if isinstance(contact, str) else None

    def _known(self, scope: str, contact: object) -> _Person:
        person = self._find(scope, contact)
        if person is None:
            raise LeagueDataError("contact_unknown")
        return person

    def _hero(self, scope: str, hero: object) -> "Optional[tuple[_Person, Member]]":
        """The person with this hero, and what is stored of them."""
        _scope(scope)
        if not _whole(hero, 1, _MAX_HERO):
            return None
        return next((pair for pair in self._members(scope) if pair[1].hero == hero), None)

    def _members(self, scope: str) -> "list[tuple[_Person, Member]]":
        """Every member of a company, by hero. The name is always the one the person has now."""
        found = [(person, replace(person.member, name=person.name))
                 for person in self._of(scope) if person.member is not None]
        return sorted(found, key=lambda pair: pair[1].hero)


def _term_of(person: _Person, member: Member) -> Term:
    """The deadline as it runs: the first round counts from the day they became a member."""
    term = person.term or Term()
    return term if term.started_at is not None else replace(term, started_at=member.created_at)


class InMemoryMembersStore:
    """:class:`~cogno_praxis.league.stores.MembersStore` over the people of ``people``.

    Of a claim it keeps what an entry says: the hero, the contact and the channel, the title and who gave it,
    the age band, the state, the day of the certificate and the group. The rest of the record is not said by
    an entry, and a claim that carries it does not write it. The name is the one the application
    registered."""

    def __init__(self, people: InMemoryPeople) -> None:
        self._people = people

    def put(self, rec: Member, *, term: "Optional[Term]" = None,
            exams: "Optional[Mapping[str, StoredExam]]" = None) -> None:
        """Keep a member as they are, with everything the record says, in the place of what was kept of them.
        A ``term`` and the ``exams`` that are not given stay. An exam is kept as it comes, also a damaged
        one, which is how a test gets one to read."""
        validate_member(rec)
        person = self._people._known(rec.scope, rec.contact)
        holder = self._people._hero(rec.scope, rec.hero)
        if holder is not None and holder[0] is not person:
            raise LeagueDataError("hero_of_another")
        if person.member is not None and person.member.hero != rec.hero:
            raise LeagueDataError("contact_of_another")
        if term is not None:
            _number(term.round, 1, _MAX_HERO, "round")
            _moments(term, "started_at", "warned_at", "alerted_at", "out_at")
        for course, exam in (exams or {}).items():
            validate_exam_id(course)
            if not isinstance(exam, StoredExam) or exam.sheet is None:
                raise LeagueDataError("sheet_invalid")
            _number(exam.rev, 0, _MAX_HERO, "rev")
        person.member = rec
        person.term = term or person.term
        person.exams = {**person.exams, **copy.deepcopy(dict(exams or {}))}

    def _write(self, person: _Person, member: Member) -> Member:
        person.member = member
        return member

    async def claim(self, rec: Member) -> "tuple[bool, Member]":
        validate_member(rec)
        person = self._people._known(rec.scope, rec.contact)
        winner = self._people._hero(rec.scope, rec.hero)
        if winner is None and person.member is not None:
            winner = self._people._hero(rec.scope, person.member.hero)       # one person, one hero
        if winner is not None:
            return False, winner[1]
        return True, self._write(person, Member(
            rec.scope, rec.hero, contact=rec.contact, channel=rec.channel, name=person.name, title=rec.title,
            title_by=rec.title_by, age_band=rec.age_band, state=rec.state, title_at=rec.title_at,
            certificate_day=rec.certificate_day, created_at=rec.created_at, entry_group=rec.entry_group))

    async def by_hero(self, scope: str, hero: int) -> "Optional[Member]":
        found = self._people._hero(scope, hero)
        return None if found is None else found[1]

    async def by_contact(self, scope: str, contact: str) -> "Optional[Member]":
        person = self._people._find(scope, contact)
        return None if person is None or person.member is None else replace(person.member, name=person.name)

    async def set_title(self, scope: str, hero: int, title: int, title_by: str, *, at: str,
                        only_lower: bool) -> "Union[Member, Rise, None]":
        _number(title, 0, MAX_TITLE, "title")
        _one_of(title_by, TITLE_SOURCES, "title_by")
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None:
            return None
        person, member = found
        if only_lower is not False and title > member.title:
            return Rise.REFUSED
        return self._write(person, replace(member, title=title, title_by=title_by, title_at=at))

    async def set_sponsor(self, scope: str, hero: int, sponsor: "Optional[int]", *, at: str) -> bool:
        if sponsor is not None:
            _hero(sponsor, "sponsor")
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None or found[1].sponsor_set:
            return False
        self._write(found[0], replace(found[1], sponsor=sponsor, sponsor_set=True))
        return True

    async def confirm_sponsor(self, scope: str, protege: int, sponsor: int, *, at: str) -> bool:
        _instant(at)
        found = self._people._hero(scope, protege)
        if (found is None or not _whole(sponsor, 1, _MAX_HERO) or found[1].sponsor != sponsor
                or found[1].sponsor_confirmed):
            return False
        self._write(found[0], replace(found[1], sponsor_confirmed=True))
        return True

    async def set_github(self, scope: str, hero: int, github: "Optional[str]") -> "Optional[Member]":
        if github is not None:
            _text(github, "github")
        found = self._people._hero(scope, hero)
        return None if found is None else self._write(found[0], replace(found[1], github=github or ""))

    async def set_public(self, scope: str, hero: int, public: bool, *, public_name: str = "",
                         at: str) -> "Optional[Member]":
        _switch(public, "public")
        _string(public_name, "public_name")
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None:
            return None
        person, member = found
        return self._write(person, replace(member, public=public,
                                           public_name=public_name if public else member.public_name))

    async def chain(self, scope: str, hero: int, max_hops: int) -> "dict[int, SponsorLink]":
        _number(max_hops, 0, _MAX_HERO, "max_hops")
        links: "dict[int, SponsorLink]" = {}
        found = self._people._hero(scope, hero)
        while found is not None and found[1].hero not in links and len(links) <= max_hops:
            member = found[1]
            links[member.hero] = SponsorLink(sponsor=member.sponsor, active=member.state == STATE_ACTIVE,
                                             confirmed=member.sponsor_confirmed)
            found = self._people._hero(scope, member.sponsor)
        return links

    async def confirmed_proteges(self, scope: str, hero: int, max_hops: int) -> "list[int]":
        _number(max_hops, 0, _MAX_HERO, "max_hops")
        members = [member for _, member in self._people._members(scope)]
        if not _whole(hero, 1, _MAX_HERO):
            return []
        found: "list[int]" = []
        level = [hero]
        for _ in range(min(max_hops, len(members))):
            # A member has one sponsor, so nobody but the first is reached twice, and only through a circle.
            level = [member.hero for sponsor in level for member in members
                     if member.sponsor == sponsor and member.sponsor_confirmed and member.hero != hero]
            found += level
        return found

    async def open_request(self, rec: TitleRequest, *, at: str) -> "tuple[bool, Optional[TitleRequest]]":
        validate_request(rec)
        _instant(at)
        found = self._people._hero(rec.scope, rec.hero)
        if found is None:
            return False, None
        person, member = found
        if member.request is not None and member.request.state in REQUEST_LIVE:
            return False, member.request
        if member.title != rec.from_title:
            return False, None
        new = replace(rec, state=REQUEST_OPEN, opened_at=at, sponsor_at=None, decided_at=None,
                      decided_by=None)
        self._write(person, replace(member, request=new))
        return True, new

    async def decide_request(self, scope: str, hero: int, to_title: int, decision: str, *,
                             by: "Optional[int]" = None, title_by: str = TITLE_BY_LEAGUE,
                             at: str) -> "tuple[bool, Optional[TitleRequest]]":
        _one_of(decision, REQUEST_DECISIONS, "decision")
        _one_of(title_by, TITLE_SOURCES, "title_by")
        if by is not None:
            _hero(by, "by")
        _instant(at)
        found = self._people._hero(scope, hero)
        request = None if found is None else found[1].request
        if (found is None or request is None or not _whole(to_title, 1, MAX_TITLE)
                or request.to_title != to_title):
            return False, None
        person, member = found
        state = REQUEST_DECIDED_TO[decision]
        if request.state == state:
            return False, request
        if request.state not in REQUEST_DECIDED_FROM[decision] or member.title != request.from_title:
            return False, None
        if decision == DECISION_SPONSOR_AGREES:
            new = replace(request, state=state, sponsor_at=at)
        else:
            new = replace(request, state=state, decided_at=at, decided_by=by)
        member = replace(member, request=new)
        if decision == DECISION_APPROVE:
            member = replace(member, title=to_title, title_by=title_by, title_at=at)
        self._write(person, member)
        return True, new

    async def requests_of_sponsor(self, scope: str, sponsor: int, *,
                                  states: "Optional[tuple[str, ...]]" = None) -> "list[TitleRequest]":
        if isinstance(states, str):
            raise LeagueDataError("states_invalid")      # one word would find every state inside it
        requests = [member.request for _, member in self._people._members(scope)]
        return [request for request in requests
                if request is not None and _whole(sponsor, 1, _MAX_HERO) and request.sponsor == sponsor
                and (states is None or request.state in states)]

    async def save_loan(self, scope: str, protege: int, loan: Loan) -> bool:
        _hero(protege, "protege")
        validate_loan(loan)
        if (loan.scope, loan.hero) != (scope, protege):
            raise LeagueDataError("loan_of_another")
        found = self._people._hero(scope, protege)
        if found is None or found[1].loan is not None:
            return False
        self._write(found[0], replace(found[1], loan=loan))
        return True

    async def loans(self, scope: str) -> "list[Loan]":
        return [member.loan for _, member in self._people._members(scope) if member.loan is not None]

    def _owner(self, scope: str, code: str) -> "Optional[tuple[_Person, Member]]":
        _text(code, "code")
        return next((pair for pair in self._people._members(scope) if code in pair[0].codes), None)

    async def new_sponsor_code(self, scope: str, hero: int, *, code: str,
                               at: str) -> "Optional[dict[str, Any]]":
        """As the protocol says. A code that another sponsor has is refused: answering it would give two
        people the same one."""
        owner = self._owner(scope, code)
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None:
            return None
        if owner is not None and owner[0] is not found[0]:
            raise LeagueDataError("code_of_another")
        return dict(found[0].codes.setdefault(code, {"at": at}))

    async def sponsor_code(self, scope: str, code: str) -> "Optional[dict[str, Any]]":
        owner = self._owner(scope, code)
        return None if owner is None else {"sponsor": owner[1].hero, **owner[0].codes[code]}

    async def use_sponsor_code(self, scope: str, code: str, *, protege: int, at: str) -> "Optional[int]":
        _hero(protege, "protege")
        _instant(at)
        owner = self._owner(scope, code)
        if owner is None or "used_by" in owner[0].codes[code]:
            return None
        owner[0].codes[code].update(used_by=protege, used_at=at)
        return owner[1].hero

    async def sponsor_codes_of(self, scope: str, hero: int) -> "dict[str, dict[str, Any]]":
        found = self._people._hero(scope, hero)
        return {} if found is None else copy.deepcopy(found[0].codes)

    async def exams_of_contact(self, scope: str, contact: str) -> "dict[str, StoredExam]":
        person = self._people._find(scope, contact)
        return {} if person is None else copy.deepcopy(person.exams)

    async def save_exam(self, scope: str, hero: int, course: str, sheet: "dict[str, Any]", *,
                        rev: int) -> "Optional[StoredExam]":
        validate_exam_id(course)
        _number(rev, 0, _MAX_HERO - 1, "rev")
        new = StoredExam(rev=rev + 1, sheet=plain_sheet(sheet))
        found = self._people._hero(scope, hero)
        if found is None or found[0].exams.get(course, StoredExam()).rev != rev:
            return None
        found[0].exams[course] = new
        return copy.deepcopy(new)

    async def term_of(self, scope: str, hero: int) -> "Optional[Term]":
        found = self._people._hero(scope, hero)
        return None if found is None else _term_of(*found)

    async def mark_term(self, scope: str, hero: int, mark: str, *, round: int, at: str) -> bool:
        _one_of(mark, TERM_MARKS, "mark")
        _number(round, 1, _MAX_HERO, "round")
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None:
            return False
        term = _term_of(*found)
        if mark == TERM_WARN:
            given, marked = term.warned_at, replace(term, warned_at=at)
        elif mark == TERM_ALERT:
            given, marked = term.alerted_at, replace(term, alerted_at=at)
        else:
            given, marked = term.out_at, replace(term, out_at=at)
        if term.round != round or given is not None:
            return False
        found[0].term = marked
        return True

    async def new_round(self, scope: str, hero: int, *, round: int, at: str) -> bool:
        _number(round, 1, _MAX_HERO, "round")
        _instant(at)
        found = self._people._hero(scope, hero)
        if found is None:
            return False
        term = _term_of(*found)
        if term.round != round or term.out_at is None:
            return False
        found[0].term = Term(started_at=at, round=round + 1)
        return True

    async def active_members(self, scope: str) -> "list[ActiveMember]":
        """As the protocol says. An exam that cannot be read is not a passed one, and is only left out here:
        :meth:`exams_of_contact` hands it back."""
        return [ActiveMember(
            scope=member.scope, hero=member.hero, contact=member.contact, channel=member.channel,
            title=member.title, term=_term_of(person, member),
            exams_passed={course: exam.sheet[PASSED_AT_KEY] for course, exam in person.exams.items()
                          if has_passed(exam.sheet)})
            for person, member in self._people._members(scope)
            if member.state == STATE_ACTIVE and member.exit is None]


class InMemoryWaitingListStore:
    """:class:`~cogno_praxis.league.stores.WaitingListStore` over the people of ``people``."""

    def __init__(self, people: InMemoryPeople) -> None:
        self._people = people

    def _waits(self, scope: str, title: int, channel: str) -> "list[tuple[_Person, Waiting]]":
        found = [(person, person.waits[channel]) for person in self._people._of(scope)
                 if isinstance(channel, str) and channel in person.waits]
        return [pair for pair in found if _whole(title, 0, MAX_TITLE) and pair[1].title == title]

    async def enroll(self, rec: Waiting) -> Waiting:
        """As the protocol says. A hero is one person here too: one that is somebody else's, as a member or
        in a wait of this channel, is refused, and so is a member under another hero."""
        validate_waiting(rec)
        person = self._people._known(rec.scope, rec.contact)
        kept = person.waits.get(rec.channel)
        if kept is not None and (kept.state, kept.title) == (WAIT_OPEN, rec.title):
            return kept
        heroes = {(other.contact, held.hero) for other in self._people._of(rec.scope)
                  for held in (other.member, other.waits.get(rec.channel)) if held is not None}
        if any((contact == rec.contact) != (hero == rec.hero) for contact, hero in heroes):
            raise LeagueDataError("hero_of_another")
        person.waits[rec.channel] = rec
        return rec

    async def waiting(self, scope: str, title: int, channel: str) -> "list[Waiting]":
        """As the protocol says. One that does not say since when is the last."""
        found = [rec for _, rec in self._waits(scope, title, channel) if rec.state == WAIT_OPEN]
        return sorted(found, key=lambda rec: (
            rec.since is None, _instant(rec.since) if rec.since is not None else _START, rec.hero))

    def _change(self, scope: str, hero: int, title: int, channel: str, **new: Any) -> "Optional[Waiting]":
        for person, rec in self._waits(scope, title, channel):
            if _whole(hero, 1, _MAX_HERO) and rec.hero == hero:
                person.waits[channel] = replace(rec, **new)
                return person.waits[channel]
        return None

    async def mark_told(self, scope: str, hero: int, title: int, channel: str, *, room: str,
                        at: str) -> "Optional[Waiting]":
        _text(room, "room")
        _instant(at)
        return self._change(scope, hero, title, channel, state=WAIT_TOLD, room=room, told_at=at)

    async def mark_joined(self, scope: str, hero: int, title: int, channel: str, *,
                          at: str) -> "Optional[Waiting]":
        _instant(at)
        return self._change(scope, hero, title, channel, state=WAIT_JOINED, joined_at=at)

    async def occupancy(self, scope: str, title: int, channel: str, room: str) -> int:
        return sum(rec.room == room and rec.state in (WAIT_TOLD, WAIT_JOINED)
                   for _, rec in self._waits(scope, title, channel))


# ── the rooms ────────────────────────────────────────────────────────────────────────────────────────
class InMemoryRoomsStore:
    """:class:`~cogno_praxis.league.stores.RoomsStore`, with the rooms it is given."""

    def __init__(self, rooms: "Iterable[Room]" = ()) -> None:
        self._rooms: "dict[tuple[str, str], Room]" = {}
        for room in rooms:
            self.put(room)

    def put(self, rec: Room) -> None:
        """Keep a room, in the place of the one that has its id."""
        validate_room(rec)
        self._rooms[(rec.scope, rec.id)] = rec

    async def list(self, scope: str, *, title: "Optional[int]" = None, channel: "Optional[str]" = None,
                   state: "Optional[str]" = None, course: "Optional[str]" = None) -> "Sequence[Room]":
        """As the protocol says, by id."""
        _scope(scope)
        if title is not None and type(title) is not int:
            raise LeagueDataError("title_invalid")
        asked = {"title": title, "channel": channel, "state": state, "course": course}
        return sorted((room for room in self._rooms.values() if room.scope == scope
                       and all(value is None or getattr(room, name) == value
                               for name, value in asked.items())), key=lambda room: room.id)


# ── the queue, its batches and the sends ─────────────────────────────────────────────────────────────
class InMemoryBatchesStore:
    """:class:`~cogno_praxis.league.stores.BatchesStore`. The ``created_at`` of a batch is not kept: nothing
    of the league reads it back, and an application may have no place for it."""

    def __init__(self) -> None:
        self._batches: "dict[tuple[str, str], Batch]" = {}

    def _find(self, scope: str, batch: str) -> "Optional[Batch]":
        _scope(scope)
        return self._batches.get((scope, batch)) if isinstance(batch, str) else None

    def _open(self, rec: Batch) -> None:
        """Keep the batch a claim made, unless it is there already."""
        self._batches.setdefault((rec.scope, rec.id), rec)

    async def save(self, rec: Batch) -> Batch:
        validate_batch(rec)
        self._batches[(rec.scope, rec.id)] = replace(rec, created_at=None)
        return rec

    async def sending(self) -> "list[Batch]":
        return [self._batches[key] for key in sorted(self._batches)
                if self._batches[key].state == BATCH_SENDING]

    async def mark(self, scope: str, batch: str, state: str, *, at: str, attempts: "Optional[int]" = None,
                   next_attempt_at: "Optional[str]" = None) -> "Optional[Batch]":
        """Write what became of a try. A ``next_attempt_at`` that is not given is none."""
        _one_of(state, BATCH_STATES, "state")
        _instant(at)
        if attempts is not None:
            _number(attempts, 0, _MAX_COUNT, "attempts")
        if next_attempt_at is not None:
            _instant(next_attempt_at, "next_attempt_at")
        kept = self._find(scope, batch)
        if kept is None:
            return None
        self._batches[(scope, batch)] = new = replace(
            kept, state=state, attempts=kept.attempts if attempts is None else attempts,
            next_attempt_at=next_attempt_at, sent_at=at if state == BATCH_SENT else kept.sent_at)
        return new

    async def claim_attempt(self, scope: str, batch: str, *, attempts: int, at: str) -> bool:
        _number(attempts, 0, _MAX_COUNT, "attempts")
        now = _instant(at)
        kept = self._find(scope, batch)
        if (kept is None or kept.state != BATCH_SENDING or kept.attempts != attempts
                or kept.next_attempt_at is None or _instant(kept.next_attempt_at) > now):
            return False
        self._batches[(scope, batch)] = replace(kept, attempts=attempts + 1, next_attempt_at=None)
        return True


def _group_of(item: QueueItem) -> "tuple[str, str, str, str]":
    return item.scope, item.channel, item.group, item.subject


def _wait_of(item: QueueItem) -> "tuple[str, ...]":
    """What is one item while it waits: the same arrival, of the same person, to the same room."""
    return (*_group_of(item), item.key)


class InMemoryQueueStore:
    """:class:`~cogno_praxis.league.stores.QueueStore`. ``batches`` are the ones the same league saves: the
    items of a batch that was sent, or given up, do not go back on the queue."""

    def __init__(self, batches: InMemoryBatchesStore) -> None:
        self._batches = batches
        self._items: "dict[int, QueueItem]" = {}

    def _due(self, at: str) -> "list[QueueItem]":
        """The items that no batch has taken and that arrived by ``at``, the first to arrive first."""
        now = _instant(at)
        due = [item for item in self._items.values()
               if item.batch is None and _instant(item.received_at) <= now]
        return sorted(due, key=lambda item: (_instant(item.received_at), item.id))

    async def add(self, rec: QueueItem, *, at: str) -> QueueItem:
        """Put an arrival on the queue, and answer it. While one still waits it is answered instead, as it
        is."""
        validate_item(rec)
        _instant(at)
        for item in self._items.values():
            if item.batch is None and _wait_of(item) == _wait_of(rec):
                return item
        new = replace(rec, id=len(self._items) + 1, batch=None, received_at=at)
        self._items[new.id] = new
        return new

    async def ready(self, at: str) -> "list[ReadyGroup]":
        groups: "dict[tuple[str, str, str, str], list[str]]" = {}
        for item in self._due(at):
            groups.setdefault(_group_of(item), []).append(item.received_at or "")
        return [ReadyGroup(*key, first=groups[key][0], last=groups[key][-1], n=len(groups[key]))
                for key in sorted(groups)]

    async def claim_batch(self, scope: str, channel: str, group: str, subject: str, *, batch: str,
                          at: str) -> "list[QueueItem]":
        """As the protocol says, and the batch is one of ``batches``. It is one reply to one group: an id
        another group already used is refused, because the reply would name the people of both."""
        _scope(scope)
        _text(batch, "batch")
        asked = (scope, channel, group, subject)
        if any(item.scope == scope and item.batch == batch and _group_of(item) != asked
               for item in self._items.values()):
            raise LeagueDataError("batch_of_another")
        taken = [replace(item, batch=batch) for item in self._due(at) if _group_of(item) == asked]
        self._items.update({item.id: item for item in taken})
        if taken:
            self._batches._open(Batch(scope=scope, id=batch, channel=channel, group=group, subject=subject,
                                      size=len(taken)))
        return sorted(taken, key=lambda item: item.id)

    async def items_of(self, scope: str, batch: str) -> "list[QueueItem]":
        _scope(scope)
        _text(batch, "batch")
        return [item for item in self._items.values() if (item.scope, item.batch) == (scope, batch)]

    async def release_batch(self, scope: str, batch: str) -> int:
        """As the protocol says. A batch that is only claimed was not sent, so its items go back."""
        _text(batch, "batch")
        kept = self._batches._find(scope, batch)
        if kept is not None and kept.state != BATCH_SENDING:
            return 0
        waiting = {_wait_of(item) for item in self._items.values() if item.batch is None}
        back = 0
        for item in list(self._items.values()):
            if (item.scope, item.batch) == (scope, batch) and _wait_of(item) not in waiting:
                waiting.add(_wait_of(item))
                self._items[item.id] = replace(item, batch=None)
                back += 1
        return back


class InMemorySendLedger:
    """:class:`~cogno_praxis.league.stores.SendLedger`."""

    def __init__(self) -> None:
        self._lines: "list[Sent]" = []
        self._last = 0

    def _of(self, scope: str) -> "list[Sent]":
        _scope(scope)
        return [line for line in self._lines if line.scope == scope]

    def _event(self, scope: str, kind: str, ref: str) -> "list[Sent]":
        return [line for line in self._of(scope) if (line.kind, line.ref) == (kind, ref)]

    def _add(self, rec: Sent, *, at: str, ok: bool) -> Sent:
        self._last += 1
        line = replace(rec, id=self._last, sent_at=at, ok=ok)
        self._lines.append(line)
        return line

    async def count_day(self, scope: str, day: str) -> int:
        return sum(line.day == day and line.ok and line.kind not in SENT_UNCAPPED for line in self._of(scope))

    async def last_at(self, scope: str) -> "Optional[str]":
        times = [line.sent_at for line in self._of(scope) if line.kind not in SENT_UNCAPPED]
        return max(times, key=_instant, default=None)

    async def record(self, rec: Sent, *, at: str) -> Sent:
        validate_sent(rec)
        _instant(at)
        return self._add(rec, at=at, ok=rec.ok)

    async def reserve(self, rec: Sent, *, at: str) -> bool:
        """As the protocol says. A send with no ``ref`` is refused: every other one of its kind would be the
        same event."""
        validate_sent(rec)
        _text(rec.ref, "ref")
        _instant(at)
        if self._event(rec.scope, rec.kind, rec.ref):
            return False
        self._add(rec, at=at, ok=False)
        return True

    async def confirm(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        _instant(at)
        sent = {line.id for line in self._event(scope, kind, ref)}
        self._lines = [replace(line, ok=True, sent_at=at) if line.id in sent else line
                       for line in self._lines]

    async def release(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        booked = _instant(at)
        undone = {line.id for line in self._event(scope, kind, ref)
                  if not line.ok and _instant(line.sent_at) == booked}
        self._lines = [line for line in self._lines if line.id not in undone]

    async def was_told(self, scope: str, kind: str, ref: str) -> bool:
        return any(line.ok for line in self._event(scope, kind, ref))

    async def ref_sent(self, scope: str, kind: str, ref: str) -> bool:
        return any(line.ok for line in self._event(scope, kind, ref))

    async def of_kind(self, scope: str, kind: str) -> "list[Sent]":
        """The lines of one kind, by ``ref`` and then by the instant."""
        return sorted((line for line in self._of(scope) if line.kind == kind),
                      key=lambda line: (line.ref, _instant(line.sent_at)))


# ── what a company wrote ─────────────────────────────────────────────────────────────────────────────
class InMemoryLeagueConfigStore:
    """:class:`~cogno_praxis.league.stores.LeagueConfigStore`."""

    def __init__(self) -> None:
        self._configs: "dict[str, StoredConfig]" = {}

    def put(self, rec: StoredConfig) -> None:
        """Keep the configuration of a company, in the place of the one it had."""
        _scope(rec.scope)
        if not isinstance(rec.data, dict):
            raise LeagueDataError("data_invalid")
        _number(rec.version, 0, _MAX_HERO, "version")
        self._configs[rec.scope] = copy.deepcopy(rec)

    async def read(self, scope: str) -> "Optional[StoredConfig]":
        _scope(scope)
        return copy.deepcopy(self._configs.get(scope))


class InMemoryOwnTexts:
    """:class:`~cogno_praxis.league.texts.OwnTexts`."""

    def __init__(self) -> None:
        self._texts: "dict[tuple[str, str, str], str]" = {}

    def put(self, scope: str, key: str, language: str, text: str) -> None:
        """Keep the wording a company wrote for ``key``, in the place of the one it had."""
        _scope(scope)
        for name, value in (("key", key), ("language", language), ("text", text)):
            _text(value, name)
        self._texts[(scope, key, language)] = text

    async def read(self, scope: str, key: str, language: str) -> "Optional[str]":
        _scope(scope)
        return self._texts.get((scope, key, language))
