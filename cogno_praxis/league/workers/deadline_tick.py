"""The daily run over the deadline of the course path: each member is told, in private, what their clock reached.

:mod:`cogno_praxis.league.deadline` says what is due. This module sends it and records it: a warning, an
alert, and the word that the time is over. The day somebody is out, the rooms of their title may hear one line
without a name or a number, and the team is told how many have to leave those rooms, because nobody is removed
from here::

    from cogno_praxis.league.workers.deadline_tick import DeadlineTick

    tick = DeadlineTick(config=config, members=members, tokens=tokens, ledger=ledger, rooms=rooms,
                        sender=sender, texts=texts, language="en", now=now, course_name=course_name,
                        defaults=OUR_TERM, limits=OUR_LIMITS, last_hour=20, retry_days=2, grace_s=900)
    await tick.run("scope-1")

Run it far more often than once a day: the messages leave one at a time, at the spacing of the league, and
what makes a step happen once is its record.

* **A message is booked before it is sent**, so of two runs one sends. When the answer to it is lost nobody
  knows whether it arrived, and it is not sent again.
* **Run one for each company.** A run that finds a member, or a room, another run took after it began stops
  there and answers :attr:`TickEnd.BUSY`: two of them at once would each count the limits of the league for
  themselves.
* **A refused one is tried once a day**, ``retry_days`` days. Then the step counts as given, so that somebody
  who cannot be reached does not stop their own clock.
* **Being out is recorded first, and then told**, because it is a state and not a message. The other two steps
  are recorded once they are delivered.
* **One member who cannot be read does not stop the others**, and one company does not stop the next:
  :meth:`DeadlineTick.run` never raises, and ``events`` hears :data:`TERM_FAILED`.
"""

from __future__ import annotations

import enum
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Optional

from cogno_praxis.league.deadline import (
    TERM_STEP,
    TermConfig,
    TermUnreadable,
    courses_left,
    days_in,
    due_step,
    is_out,
    term_config,
    term_end,
)
from cogno_praxis.league.entry import LeaguePolicy, policy_from_mapping, send_allowance
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.path import CoursePath, course_path
from cogno_praxis.league.ports import Delivery, Events, Now, Sender
from cogno_praxis.league.records import (
    FINAL_EXAM,
    ROOM_OF_TITLE,
    ROOM_OPEN,
    SENT_TEAM_NOTICE,
    SENT_TERM,
    SENT_TERM_ROOM,
    TERM_ALERT,
    TERM_RETURN,
    TERM_WARN,
    ActiveMember,
    Room,
    Sent,
)
from cogno_praxis.league.stores import LeagueConfigStore, MembersStore, RoomsStore, SendLedger
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.tokens import TokenStore
from cogno_praxis.league.workers._notices import (
    NO_CHANNEL,
    Lines,
    config_of,
    deliver,
    instant,
    lines_of,
    time_of,
)

__all__ = ["TEXTS", "TERM_STEP", "TERM_FAILED", "TickEnd", "DeadlineTick"]

TEXTS = (
    TextSpec("term.notice", "private", ("days", "missing", "date"), editable=True),
    TextSpec("term.alert", "private", ("n", "date", "missing"), editable=True),
    TextSpec("term.over", "private", ("days",), editable=True),
    TextSpec("term.room_over", "room", editable=True),
    TextSpec("team.term", "team", ("n",), editable=True),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears when a company, a member, a room or the team was left
#: for another run: ``scope`` and the class of the ``error``.
TERM_FAILED = "term_failed"

#: What the ``ref`` of the notice to the team begins with, before its day. Stored: it does not change.
_TEAM_REF = "prazo:"


class TickEnd(enum.Enum):
    """How a run over one company ended."""

    DONE = "done"
    BUSY = "busy"          #: another run was at work on the same company, and this one stopped
    OFF = "off"            #: no deadline, a pause, or an hour at which nothing leaves
    FAILED = "failed"      #: a store was down, or could not be read


class _Busy(Exception):
    """Another run took what this one was about to send."""


@dataclass(repr=False)
class _Run:
    """One run over one company."""

    scope: str
    data: "dict[str, Any]"
    config: TermConfig
    path: CoursePath
    policy: LeaguePolicy
    now: datetime
    lines: Lines
    in_rooms: Lines
    sent: int
    last: "Optional[datetime]"
    mine: "set[str]" = field(default_factory=set)
    count: "Counter[tuple[str, str]]" = field(default_factory=Counter)

    @property
    def at(self) -> str:
        return self.now.isoformat()

    @property
    def day(self) -> str:
        return self.now.date().isoformat()

    def allowance(self) -> "tuple[bool, Optional[int]]":
        return send_allowance(self.sent, self.policy.per_day, self.last, self.policy.spacing_s,
                              self.policy.paused, self.now)

    def tried(self, step: str, outcome: Delivery) -> None:
        """One message left for the channel: the spacing runs from it, and the day's limit counts what
        arrived."""
        self.last = self.now
        self.sent += outcome is Delivery.DELIVERED
        self.count[step, "sent" if outcome is Delivery.DELIVERED else outcome.value] += 1

    def took(self, ref: str, took: bool) -> bool:
        """``took``, for what was free when this run began: when somebody else has it now, and it was not this
        same run, another one is at work."""
        if not took and ref not in self.mine:
            raise _Busy
        self.mine.add(ref)
        return took


class DeadlineTick:
    """The run, for every company of an application.

    * ``course_name`` says how a company calls a course;
    * ``defaults`` and ``limits`` are the ones of :func:`~cogno_praxis.league.deadline.term_config`;
    * no message leaves from ``last_hour`` on: it waits for the next day;
    * ``retry_days`` is how many days a refused message is tried for;
    * ``grace_s`` is how long a booked message with no answer may still be in the hands of another run;
    * ``repeat_unsure`` takes an answer that was lost for a refusal, so the member may read it twice."""

    def __init__(self, *, config: LeagueConfigStore, members: MembersStore, tokens: TokenStore,
                 ledger: SendLedger, rooms: RoomsStore, sender: Sender, texts: Texts, language: str, now: Now,
                 course_name: "Callable[[str, str], Awaitable[str]]", defaults: TermConfig,
                 limits: "Mapping[str, tuple[int, int]]", last_hour: int, retry_days: int, grace_s: float,
                 repeat_unsure: bool = False, events: "Optional[Events]" = None) -> None:
        if type(last_hour) is not int or not 1 <= last_hour <= 24:
            raise ValueError("last_hour is an hour of the day")
        if type(retry_days) is not int or retry_days < 1 or not grace_s >= 0:
            raise ValueError("retry_days is at least one day, and grace_s is not below zero")
        texts.require(TEXTS)
        self._config, self._members, self._tokens = config, members, tokens
        self._ledger, self._rooms, self._sender = ledger, rooms, sender
        self._texts, self._language, self._now = texts, language, now
        self._course_name, self._defaults, self._limits = course_name, defaults, limits
        self._last_hour, self._retry_days, self._grace_s = last_hour, retry_days, grace_s
        self._repeat_unsure, self._events = repeat_unsure, events

    async def run(self, scope: str) -> TickEnd:
        """One company, and how it ended. One without a deadline is a read of its configuration, and nothing
        else. After :attr:`TickEnd.BUSY` there is nothing to repair: the next run goes on from what is
        booked."""
        try:
            return await self._run(scope)
        except _Busy:
            return TickEnd.BUSY
        except Exception as exc:
            self._failed(scope, exc)
            return TickEnd.FAILED

    async def _run(self, scope: str) -> TickEnd:
        now = time_of(scope, self._now)
        data = await config_of(self._config, scope)
        config, path = term_config(data, defaults=self._defaults, limits=self._limits), course_path(data)
        policy = policy_from_mapping(data)
        if (config is None or path is None or policy.paused
                or not config.hour <= now.hour < self._last_hour):
            return TickEnd.OFF
        # In this order, what another run does is seen whenever it does it: a step it gave after the members were
        # read is in the lines or found taken, and a line is in the counts or in hand.
        members = await self._members.active_members(scope)
        lines, in_rooms = [
            Lines(await lines_of(self._ledger, scope, kind) if read else (), now=now, grace_s=self._grace_s)
            for kind, read in ((SENT_TERM, True), (SENT_TERM_ROOM, config.room_message))]
        last = await self._ledger.last_at(scope)
        sent = await self._ledger.count_day(scope, now.date().isoformat())
        run = _Run(scope=scope, data=data, config=config, path=path, policy=policy, now=now, lines=lines,
                   in_rooms=in_rooms, sent=sent + lines.in_hand() + in_rooms.in_hand(),
                   last=instant(last, now) if last else None)
        try:
            out, waiting = await self._each_member(run, members)
            if config.room_message:
                await self._tell_the_rooms(run, out)
            if not waiting:                 # else the count is not whole yet, and a next run tells it
                await self._tell_the_team(run, out)
        finally:
            for (step, result), n in sorted(run.count.items()):
                self._tell(TERM_STEP, scope, step=step, result=result, n=n)
        return TickEnd.DONE

    # ── each member ──────────────────────────────────────────────────────────────────────────────────

    async def _each_member(self, run: _Run,
                           members: "list[ActiveMember]") -> "tuple[list[ActiveMember], bool]":
        """Give each member the step they reached, while the limits of the league let a message out. Returns who
        is out, and whether somebody whose time is over waits only for the spacing."""
        out: "list[ActiveMember]" = []
        waiting = False
        for member in members:
            try:
                if member.scope != run.scope:
                    raise LeagueDataError("member_unreadable")
                was_out = is_out(member.term)
                step = TERM_RETURN if was_out else due_step(member.term, run.config, run.now.date())
                if was_out:
                    out.append(member)
                if step is None or not await self._still_to_tell(run, member, step):
                    continue
                may, wait_s = run.allowance()               # no seconds: nothing more leaves today
                if not may and (waiting or wait_s is None or was_out or step != TERM_RETURN):
                    continue
                left = () if was_out else await self._left(run, member)
                if not was_out and not left:
                    continue                                # the path is done, and the clock is stopped
                if not may:
                    waiting = True
                    continue
                if step == TERM_RETURN and not was_out:
                    if not run.took(f"out|{member.hero}", await self._mark(run, member, TERM_RETURN)):
                        continue
                    member = replace(member, term=replace(member.term, out_at=run.at))
                    out.append(member)
                await self._tell_member(run, member, step, left)
            except _Busy:
                raise
            except Exception as exc:
                self._failed(run.scope, exc)
        return out, waiting

    @staticmethod
    def _ref(member: ActiveMember, step: str) -> str:
        return f"{step}|{member.hero}|{member.term.round}"

    async def _still_to_tell(self, run: _Run, member: ActiveMember, step: str) -> bool:
        """Whether this step is still to be told. One that was, or that was given up on, is recorded here when
        a restart kept it from being."""
        if step == TERM_RETURN and not is_out(member.term):
            return True
        ref = self._ref(member, step)
        gone = run.lines.gone(ref)
        if gone or run.lines.days_refused(ref) >= self._retry_days:
            if step != TERM_RETURN:
                await self._mark(run, member, step)
            return False
        return gone is None and not run.lines.refused_today(ref)

    async def _left(self, run: _Run, member: ActiveMember) -> "tuple[str, ...]":
        """The courses this member still has to finish."""
        credits = await self._tokens.of_hero(run.scope, member.hero)
        if any(row.scope != run.scope or row.hero != member.hero for row in credits):
            raise LeagueDataError("credits_unreadable")
        return courses_left(run.path, credits, [c for c in member.exams_passed if c != FINAL_EXAM])

    async def _mark(self, run: _Run, member: ActiveMember, step: str) -> bool:
        return await self._members.mark_term(run.scope, member.hero, step, round=member.term.round, at=run.at)

    async def _tell_member(self, run: _Run, member: ActiveMember, step: str, left: "tuple[str, ...]") -> None:
        text = await self._words_of(run, member, step, left)

        async def send() -> Delivery:
            # Nobody to write to is a refusal like any other: it is tried again, and then given up on.
            if not member.contact:
                return Delivery.REFUSED
            return await self._sender.to_contact(run.scope, member.contact, text)

        outcome = await self._send(run, Sent(
            scope=run.scope, channel=member.channel or NO_CHANNEL, kind=SENT_TERM, day=run.day,
            contact=member.contact, ref=self._ref(member, step)), send, step, again=True)
        run.took(self._ref(member, step), outcome is not None)
        if outcome is Delivery.DELIVERED and step != TERM_RETURN:
            await self._mark(run, member, step)

    async def _send(self, run: _Run, line: Sent, send: "Callable[[], Awaitable[object]]", step: str, *,
                    again: bool = False) -> "Optional[Delivery]":
        return await deliver(self._ledger, line, send, at=run.at, again=again,
                             tried=lambda outcome: run.tried(step, outcome),
                             repeat_unsure=self._repeat_unsure)

    # ── the rooms and the team ───────────────────────────────────────────────────────────────────────

    async def _tell_the_rooms(self, run: _Run, out: "list[ActiveMember]") -> None:
        """One line a day in each open room of the title of somebody who went out today, under the same limits.
        A room that did not take it hears nothing more that day."""
        today = {(m.title, m.channel) for m in out if (m.term.out_at or "")[:10] == run.day}
        for title, channel in sorted(today):
            for room in await self._rooms.list(run.scope, title=title, channel=channel, state=ROOM_OPEN):
                if room.kind != ROOM_OF_TITLE or not room.group or not run.allowance()[0]:
                    continue
                try:
                    await self._tell_room(run, room, channel)
                except _Busy:
                    raise
                except Exception as exc:
                    self._failed(run.scope, exc)

    async def _tell_room(self, run: _Run, room: Room, channel: str) -> None:
        if room.scope != run.scope:
            raise LeagueDataError("room_unreadable")
        ref = f"{room.group}:{run.day}"
        if run.in_rooms.gone(ref) is not None:
            return
        text = await self._texts.room(run.scope, "term.room_over", self._language)
        outcome = await self._send(run, Sent(
            scope=run.scope, channel=channel, kind=SENT_TERM_ROOM, day=run.day, ref=ref),
            lambda: self._sender.to_room(run.scope, channel, room.group, text), "room")
        run.took(ref, outcome is not None)

    async def _tell_the_team(self, run: _Run, out: "list[ActiveMember]") -> None:
        """Tell the contact of the ``owner_alert`` block how many went out since they were last told, once a day.
        It is not under the limit or the spacing, because it is no message to a member. With no contact, or
        when it did not arrive, the count waits for the next day."""
        if not out:
            return
        told = [instant(line.sent_at, run.now)
                for line in await lines_of(self._ledger, run.scope, SENT_TEAM_NOTICE)
                if line.ok and line.sent_at and line.ref.startswith(_TEAM_REF)]
        since = max(told, default=None)
        n = sum(1 for m in out if m.term.out_at
                and (since is None or instant(m.term.out_at, run.now) > since))
        block = run.data.get("owner_alert")
        contact = str(block.get("contact_id") or "") if isinstance(block, Mapping) else ""
        if not n or not contact:
            return
        text = await self._texts.render(run.scope, "team.term", self._language, n=str(n))
        await self._send(run, Sent(scope=run.scope, channel=NO_CHANNEL, kind=SENT_TEAM_NOTICE, day=run.day,
                                   contact=contact, ref=f"{_TEAM_REF}{run.day}"),
                         lambda: self._sender.to_contact(run.scope, contact, text), "team")

    # ── the words ────────────────────────────────────────────────────────────────────────────────────

    async def _words_of(self, run: _Run, member: ActiveMember, step: str, left: "tuple[str, ...]") -> str:
        if step == TERM_RETURN:
            return await self._texts.render(run.scope, "term.over", self._language,
                                            days=str(run.config.return_day))
        today, words = run.now.date(), self._texts.words(self._language)
        end = term_end(member.term, run.config, alerted=today if step == TERM_ALERT else None)
        days = days_in(member.term, today)
        if end is None or days is None:
            raise TermUnreadable("a step was due with no clock")
        fields = {"missing": words.together([await self._course_name(run.scope, c) for c in left]),
                  "date": words.day(end)}
        if step == TERM_WARN:
            return await self._texts.render(run.scope, "term.notice", self._language, days=str(days), **fields)
        return await self._texts.render(run.scope, "term.alert", self._language, n=str((end - today).days),
                                        **fields)

    # ── what is told ─────────────────────────────────────────────────────────────────────────────────

    def _failed(self, scope: str, exc: Exception) -> None:
        """By the class alone: what a store raises can quote its row."""
        self._tell(TERM_FAILED, scope, error=type(exc).__name__)

    def _tell(self, event: str, scope: str, **fields: object) -> None:
        if self._events is not None:
            self._events(event, {"scope": scope, **fields})
