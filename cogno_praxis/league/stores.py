"""What the league asks of the application's storage, as protocols over :mod:`cogno_praxis.league.records`.

The package keeps nothing. Each protocol is one table, or a part of one, and holds only what the modules
that run the league call. The application implements them over its database, and what each method promises
is written in its docstring, because the modules lean on it:

* **who writes first wins, and only one is told so.** A method that answers ``bool`` or ``(bool, record)``
  is True for the ONE call that wrote, whatever the number of processes, and the caller pays, sends or
  announces on nothing else. Do the check and the write in one statement, or under one lock;
* **a store does not invent a row.** Asked about a member, a room or a batch it does not have, it answers
  ``None``, ``False`` or an empty list;
* **an outage is an exception**, never an empty answer, which would read as «nobody is there»;
* **a damaged record is handed back as it is**, for the module that reads it to refuse. Left out, or given
  as ``None``, it would read as «no record»: an exam would begin again, and give back the attempts spent;
* **the store does not read the clock.** ``at`` is the instant of the event, as an ISO string, and the
  caller passes the same one to everything it writes together.

``scope`` is always the first argument of a question, and one company never sees another's rows. Only the
two sweeps, :meth:`QueueStore.ready` and :meth:`BatchesStore.sending`, look at every company at once, and
each record they give says whose it is.
"""

from __future__ import annotations

import enum
from collections.abc import Sequence
from typing import Any, Optional, Protocol, Union, runtime_checkable

from cogno_praxis.league.records import (
    TITLE_BY_LEAGUE,
    ActiveMember,
    Batch,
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
)
from cogno_praxis.league.sponsor import SponsorLink

__all__ = [
    "Rise", "MembersStore", "RoomsStore", "WaitingListStore", "QueueStore", "BatchesStore", "SendLedger",
    "LeagueConfigStore",
]


class Rise(enum.Enum):
    """What :meth:`MembersStore.set_title` answers when it was told only to lower a title and the one asked
    for is higher. Nothing was written: a title goes up by a request that somebody decides."""

    REFUSED = "refused"


@runtime_checkable
class MembersStore(Protocol):
    """The members of the league, one person to one hero."""

    async def claim(self, rec: Member) -> "tuple[bool, Member]":
        """Make ``rec`` a member, once. ``(True, rec)`` for the call that did it, and ``(False, winner)``
        with the member that was already there: the one who has this hero, or this contact's own. The
        application registers the person first: a ``contact`` it does not know is refused with
        :class:`~cogno_praxis.league.errors.LeagueDataError`."""

    async def by_hero(self, scope: str, hero: int) -> "Optional[Member]": ...

    async def by_contact(self, scope: str, contact: str) -> "Optional[Member]": ...

    async def set_title(self, scope: str, hero: int, title: int, title_by: str, *, at: str,
                        only_lower: bool) -> "Union[Member, Rise, None]":
        """Write a title by hand. With ``only_lower``, one above the current title is
        :attr:`Rise.REFUSED`, and the current title is read under the same lock as the write. The caller
        always says which: a title that goes up without a request skips every rule of a promotion."""

    async def set_sponsor(self, scope: str, hero: int, sponsor: "Optional[int]", *, at: str) -> bool:
        """Record who sponsors ``hero``, or that nobody does (``None``). It is written once and never
        changes: False when it was already said, or the hero is unknown."""

    async def confirm_sponsor(self, scope: str, protege: int, sponsor: int, *, at: str) -> bool:
        """Record the sponsor's own word, only when ``sponsor`` is the one ``protege`` named and it was not
        given before."""

    async def set_github(self, scope: str, hero: int, github: "Optional[str]") -> "Optional[Member]":
        """The last write wins, and ``None`` erases it."""

    async def set_public(self, scope: str, hero: int, public: bool, *, public_name: str = "",
                         at: str) -> "Optional[Member]":
        """List the member in the registry, or take them out. Only a listing writes ``public_name``, and it
        stays as it was then, so a later change of the person's name does not reach a public page."""

    async def chain(self, scope: str, hero: int, max_hops: int) -> "dict[int, SponsorLink]":
        """The link of ``hero`` and of the sponsors above, at most ``max_hops`` of them, stopping at a cycle
        or at a sponsor nobody knows. It is what :func:`cogno_praxis.league.sponsor.chain_verdict`
        reads."""

    async def confirmed_proteges(self, scope: str, hero: int, max_hops: int) -> "list[int]":
        """The heroes whose confirmed sponsors lead to ``hero``, at most ``max_hops`` below, each once."""

    async def open_request(self, rec: TitleRequest, *, at: str) -> "tuple[bool, Optional[TitleRequest]]":
        """Open a request. ``(True, new)`` for the call that did, ``(False, live)`` when one still waits
        for a decision, ``(False, None)`` for an unknown hero or one whose title is no longer
        ``from_title``."""

    async def decide_request(self, scope: str, hero: int, to_title: int, decision: str, *,
                             by: "Optional[int]" = None, title_by: str = TITLE_BY_LEAGUE,
                             at: str) -> "tuple[bool, Optional[TitleRequest]]":
        """Take one of :data:`~cogno_praxis.league.records.REQUEST_DECISIONS` on a live request, by the
        state machine of :mod:`~cogno_praxis.league.records`.

        ``(True, new)`` for the ONE call that moved it, ``(False, current)`` when it was already so, and
        ``(False, None)`` when it does not apply: no request, another ``to_title``, or a member whose
        title moved since. An approval writes the title in the same transaction."""

    async def requests_of_sponsor(self, scope: str, sponsor: int, *,
                                  states: "Optional[tuple[str, ...]]" = None) -> "list[TitleRequest]":
        """The requests that name this sponsor, by hero: in any state, or only in ``states``."""

    async def save_loan(self, scope: str, protege: int, loan: Loan) -> bool:
        """Keep the terms of a loan, once: False when the protégé already has one, or is unknown."""

    async def loans(self, scope: str) -> "list[Loan]":
        """The loan of every member who has one, by hero."""

    async def new_sponsor_code(self, scope: str, hero: int, *, code: str,
                               at: str) -> "Optional[dict[str, Any]]":
        """Keep one code of a sponsor and answer it as stored (``at``, ``used_by``, ``used_at``). A code
        that is already there keeps what it has. ``None`` for an unknown hero."""

    async def sponsor_code(self, scope: str, code: str) -> "Optional[dict[str, Any]]":
        """Whose code it is: ``sponsor``, ``at``, ``used_by`` and ``used_at``, or ``None``."""

    async def use_sponsor_code(self, scope: str, code: str, *, protege: int, at: str) -> "Optional[int]":
        """Spend a code: the sponsor's hero for the ONE call that did, and ``None`` for a code that is
        unknown or already spent."""

    async def sponsor_codes_of(self, scope: str, hero: int) -> "dict[str, dict[str, Any]]":
        """Every code of a sponsor, spent or not, by the code."""

    async def exams_of_contact(self, scope: str, contact: str) -> "dict[str, StoredExam]":
        """Every exam a person has a record of, by course (and
        :data:`~cogno_praxis.league.records.FINAL_EXAM`).

        The store does not judge a ``sheet``. A damaged one is handed back as it is, whatever it is, and
        :func:`cogno_praxis.league.exam.from_json` refuses it with
        :class:`~cogno_praxis.league.exam.UnreadableSheet`. It is never left out and never ``None``, which
        is «no record»: the exam would start again."""

    async def save_exam(self, scope: str, hero: int, course: str, sheet: "dict[str, Any]", *,
                        rev: int) -> "Optional[StoredExam]":
        """Write the whole document over the revision ``rev`` it was read at, and answer it as the next
        read will give it. ``None`` when somebody wrote in between, or the hero is unknown: nothing was
        written, so read it and decide again."""

    async def term_of(self, scope: str, hero: int) -> "Optional[Term]":
        """The deadline of a member, or ``None`` for an unknown hero.

        A member whose clock was never started has one too: the first round, counted from the
        ``created_at`` of the :class:`~cogno_praxis.league.records.Member`. Answer it in ``started_at``,
        because a deadline without a start never runs, and the member would stay for good."""

    async def mark_term(self, scope: str, hero: int, mark: str, *, round: int, at: str) -> bool:
        """Record one of :data:`~cogno_praxis.league.records.TERM_MARKS`, once in a round and only while
        ``round`` is still the member's."""

    async def new_round(self, scope: str, hero: int, *, round: int, at: str) -> bool:
        """Start the round after ``round``, for a member who was put out in it."""

    async def active_members(self, scope: str) -> "list[ActiveMember]":
        """Every active member who has not left, by hero, those who are out included. The ``term`` of each
        is the one :meth:`term_of` answers, with its start."""


@runtime_checkable
class RoomsStore(Protocol):
    """The rooms of the league."""

    async def list(self, scope: str, *, title: "Optional[int]" = None, channel: "Optional[str]" = None,
                   state: "Optional[str]" = None, course: "Optional[str]" = None) -> "Sequence[Room]":
        """The rooms that match every argument given. ``title`` never gives a room of a course."""


@runtime_checkable
class WaitingListStore(Protocol):
    """Who waits for a room. A person has one wait on each channel."""

    async def enroll(self, rec: Waiting) -> Waiting:
        """Put a member on the list of ``rec.title``, and answer the wait they have on that channel now.

        **Whoever calls this is on that list when it returns.** What it answers is open
        (:data:`~cogno_praxis.league.records.WAIT_OPEN`) and of ``rec.title``, and :meth:`waiting` answers it:

        * a wait of theirs that is open and of that title stays as it is, with its place and its date;
        * any other one of theirs on the channel ends, and ``rec`` is in its place: one that is over, because
          they were told, went in or left, and one of another title. Nothing of the old one stays, so in
          :meth:`occupancy` the place it had is free;
        * without any, ``rec`` is the wait.

        It is decided and written in ONE statement. Two messages of one person that arrive together leave
        one wait, and both answer it."""

    async def waiting(self, scope: str, title: int, channel: str) -> "list[Waiting]":
        """Who still waits, the first to arrive first."""

    async def mark_told(self, scope: str, hero: int, title: int, channel: str, *, room: str,
                        at: str) -> "Optional[Waiting]":
        """Write on ONE wait that its person was told about ``room``, and answer that wait as it is now:
        :data:`~cogno_praxis.league.records.WAIT_TOLD`, with the ``room`` and ``at`` in ``told_at``.

        **``title`` says which wait it is, and is never left out.** It is the one ``hero`` has on ``channel``
        for a room of ``title``. This is called after a message arrived, and a message takes a while: somebody
        who went up in between and asked again is on the list of another title by now (:meth:`enroll`). Then
        nothing is written, that wait stays open with its place and its date, and the answer is ``None``. A
        store that looks for the person and the channel alone closes it, and loses them: they read that they
        are on a list, and no room of it is told to them until they ask once more.

        It is ONE statement, with the title in what it looks for. One that reads the wait and writes it back
        has the same hole in between."""

    async def mark_joined(self, scope: str, hero: int, title: int, channel: str, *,
                          at: str) -> "Optional[Waiting]":
        """Write on ONE wait that its person is in the room, and answer that wait as it is now:
        :data:`~cogno_praxis.league.records.WAIT_JOINED`, with ``at`` in ``joined_at`` and the ``room`` they
        were told about. ``title`` says which wait, as in :meth:`mark_told`: somebody who goes into the room
        of the title they had stays on the list of the one they have, and the answer is ``None``."""

    async def occupancy(self, scope: str, title: int, channel: str, room: str) -> int:
        """How many places of ``room`` are taken: whoever was told about it, joined or not, and did not get on
        the list again since."""


@runtime_checkable
class QueueStore(Protocol):
    """The arrivals that wait for a reply to the whole room."""

    async def add(self, rec: QueueItem, *, at: str) -> QueueItem: ...

    async def ready(self, at: str) -> "list[ReadyGroup]":
        """The groups with an item that arrived by ``at`` and no batch has taken, of every company."""

    async def claim_batch(self, scope: str, channel: str, group: str, subject: str, *, batch: str,
                          at: str) -> "list[QueueItem]":
        """Give every free item of the group to ``batch``, and answer the ones THIS call took.

        **A claim that takes somebody opens the batch, in the same transaction.** When it returns, and when
        the process stops right after it, :meth:`BatchesStore.sending` answers a batch of that ``scope`` and
        id: in :data:`~cogno_praxis.league.records.BATCH_SENDING`, with no try made and no
        ``next_attempt_at``. That is how a worker finds, after a restart, the people nobody else takes from
        the queue any more. :meth:`BatchesStore.save` writes over it. A batch that is already there stays as
        it is, and a claim that takes nobody opens none."""

    async def items_of(self, scope: str, batch: str) -> "list[QueueItem]":
        """The items of a batch, the oldest first: what a restart needs to send it again."""

    async def release_batch(self, scope: str, batch: str) -> int:
        """Put the items of a batch that was not sent back on the queue, and say how many. One item per
        person goes back; the others, and those of somebody who already waits there, stay."""


@runtime_checkable
class BatchesStore(Protocol):
    """The replies to a whole room, stored before they are sent."""

    async def save(self, rec: Batch) -> Batch:
        """Write a batch down, in the place of the one that its claim opened."""

    async def sending(self) -> "list[Batch]":
        """The batches that were neither sent nor given up, of every company."""

    async def mark(self, scope: str, batch: str, state: str, *, at: str, attempts: "Optional[int]" = None,
                   next_attempt_at: "Optional[str]" = None) -> "Optional[Batch]": ...

    async def claim_attempt(self, scope: str, batch: str, *, attempts: int, at: str) -> bool:
        """Take the next try of a batch that is due: True for the ONE runner that may send it. The batch
        still has to be in :data:`~cogno_praxis.league.records.BATCH_SENDING` with ``attempts`` made, and
        the claim counts one more and leaves no next one."""


@runtime_checkable
class SendLedger(Protocol):
    """What the league sent without being asked. It is what keeps a message from going out twice, and the
    day from having too many. Reserve, send, then write down what became of it:

    * delivered: :meth:`confirm`;
    * refused, so it certainly did not arrive: :meth:`record` the same line with ``|refused`` after its
      ``ref``, and then :meth:`release` the reservation. A reservation that stays would make the first
      refusal the last try, and one released without the line would be tried for ever;
    * unsure: nothing. A line that stays reserved is a send nobody knows the end of, and it is not
      repeated. The waiting list does repeat it, a few times: it writes ``|unsure`` after the ``ref``, and
      then releases, as for a refusal."""

    async def count_day(self, scope: str, day: str) -> int:
        """How many sends of ``day`` were delivered and count towards its limit: not those of
        :data:`~cogno_praxis.league.records.SENT_UNCAPPED`."""

    async def last_at(self, scope: str) -> "Optional[str]":
        """The instant of the last line that counts towards the limit, delivered or not."""

    async def record(self, rec: Sent, *, at: str) -> Sent:
        """Write a line as it is, also when one of this ``kind`` and ``ref`` is already there: each refusal
        of a send is a line."""

    async def reserve(self, rec: Sent, *, at: str) -> bool:
        """Book a send before it is made. True for the ONE caller that may send, and False when the ledger
        has any line of this ``kind`` and ``ref``, delivered or not."""

    async def confirm(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        """The reserved send was delivered."""

    async def release(self, scope: str, kind: str, ref: str, *, at: str) -> None:
        """Undo the reservation made at ``at``, for a send that was never tried or was refused. A line
        somebody booked at another instant, or one that was delivered, stays."""

    async def was_told(self, scope: str, kind: str, ref: str) -> bool:
        """Whether somebody was told this: one of this kind and reference was delivered."""

    async def ref_sent(self, scope: str, kind: str, ref: str) -> bool:
        """The same question, asked before a send. A reservation that was never confirmed answers False
        here, so :meth:`reserve` is what decides who sends."""

    async def of_kind(self, scope: str, kind: str) -> "list[Sent]": ...


@runtime_checkable
class LeagueConfigStore(Protocol):
    """The configuration of a company's league, which the application writes."""

    async def read(self, scope: str) -> "Optional[StoredConfig]": ...
