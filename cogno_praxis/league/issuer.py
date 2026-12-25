"""The one place where a member's own opening code is made, and the first of them: the one of the entry.

A personal opening is a stored token (:mod:`cogno_praxis.league.tokens`) with the hero and the contact in it,
and its code is made from the stored row. So the code a member lost is given to them again by asking for it
again, byte for byte, with its first deadline::

    from cogno_praxis.league.issuer import issue_entry_code

    code = await issue_entry_code(member, scope="scope-1", tokens=store, entry=opening, policy=policy)

* **The key of the event says whose it is**, ``entrada|<hero>`` for the entry, and there is one per ROUND: a
  member who starts another one gets ``entrada|<hero>|v2``, with new days. The first round has the bare key.
* **The code goes back to who asked, and nowhere else.** Nothing here sends a message or writes a log, and
  there is no text for a room: whoever calls gives the code to the member in private.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from cogno_praxis.league.entry import EntryOpening, LeaguePolicy
from cogno_praxis.league.records import Member, Term
from cogno_praxis.league.tokens import (
    OPENING,
    LeagueToken,
    TokenRefused,
    TokenStore,
    check_reissue,
    is_course,
    opening_code_of,
)

__all__ = [
    "ENTRY_GROUP", "deadline_days", "entry_key", "for_round", "entry_opened_on",
    "issue_entry_code", "issue_entry", "issue_personal",
]

#: The group every personal opening is stored under. It is no conversation: a personal code has no room.
ENTRY_GROUP = "liga:entrada"


def deadline_days(policy: LeaguePolicy) -> int:
    """For how many days a personal code is good."""
    return int(policy.deadline_days)


def for_round(key: str, round: int) -> str:
    """The event ``key`` in one round of the member (:class:`~cogno_praxis.league.records.Term`). Issuing a
    key again returns the first code with its first deadline, so each new round needs a key of its own. The
    first round's is ``key`` itself."""
    if type(round) is not int or round < 1:
        raise ValueError("round must be an int from 1 up")
    return key if round == 1 else f"{key}|v{round}"


def entry_key(hero: int, round: int = 1) -> str:
    """The event of a member's entry code: one per hero and round."""
    return for_round(f"entrada|{hero}", round)


def entry_opened_on(member: Member, term: Term) -> "Optional[date]":
    """The day the deadline of the entry code counts from: the certificate's in the first round, and the one
    the round started on in the others. ``None`` when nobody wrote it down, and ``ValueError`` when what is
    written is not a day."""
    day = member.certificate_day if term.round == 1 else (term.started_at or "")[:10]
    if not day:
        return None
    try:
        return date.fromisoformat(day)
    except ValueError:
        raise ValueError("the day the entry counts from cannot be read") from None


async def issue_entry_code(member: Member, *, scope: str, tokens: TokenStore, entry: EntryOpening,
                           policy: LeaguePolicy, term: Term = Term()) -> "Optional[str]":
    """The entry code of somebody who is already a member, the same one every time it is asked for in a round.
    ``None`` when the league has no course for the entry, or when the day to count from is not known
    (:func:`entry_opened_on`). A member of another company is refused, and so is an entry for what is not a
    course (:func:`~cogno_praxis.league.tokens.is_course`), which is a configuration to repair."""
    if member.scope != scope:
        raise ValueError("the member is of another company")
    opened_on = entry_opened_on(member, term)
    if not entry.discipline_id or opened_on is None:
        return None
    return await issue_entry(member.hero, opened_on, scope=scope, contact=member.contact, tokens=tokens,
                             entry=entry, policy=policy, round=term.round)


async def issue_entry(hero: int, opened_on: date, *, scope: str, contact: str, tokens: TokenStore,
                      entry: EntryOpening, policy: LeaguePolicy, round: int = 1) -> str:
    """The entry code of ``hero``, opened on ``opened_on``, for somebody who has just become a member."""
    code, _token = await issue_personal(
        tokens, scope=scope, event_key=entry_key(hero, round), hero=hero, contact=contact,
        opened_on=opened_on, days=deadline_days(policy), opening=entry)
    return code


async def issue_personal(tokens: TokenStore, *, scope: str, event_key: str, hero: int, contact: str,
                         opened_on: date, days: int, opening: EntryOpening) -> "tuple[str, LeagueToken]":
    """Issue one member's opening, and return its code and its row. Every personal code comes from here.

    ``opening`` says the course, the level and the rate, and the code is good until ``days`` after
    ``opened_on``. All of that counts for a new event only. For a known one the code is the first, whatever
    has changed since.

    With no hero or no contact the token would be a whole class's, and a reserved word is no course
    (:func:`~cogno_praxis.league.tokens.is_course`), so those are refused before anything is written. What the
    store answers is checked before the code is made, so a row of somebody else never becomes a code
    (:class:`~cogno_praxis.league.tokens.TokenRefused`). An error of the store is raised."""
    if not hero or not contact:
        raise TokenRefused("a personal opening says whose it is")
    if not is_course(opening.discipline_id):
        raise TokenRefused("the course of an opening is not a course")
    if type(days) is not int:
        raise TokenRefused("days must be an int")
    try:
        due_on = opened_on + timedelta(days=days)
    except OverflowError:
        raise TokenRefused("opened_on is outside the days a code can carry") from None
    asked = LeagueToken(
        scope, OPENING, event_key, group=ENTRY_GROUP, contact=contact, hero=hero,
        course=opening.discipline_id, level=opening.level, opened_on=opened_on.isoformat(),
        due_on=due_on.isoformat(), hours=opening.hours, minutes=opening.minutes, hint_pct=opening.hint_pct)
    row = await tokens.issue(asked)
    check_reissue(row, asked)
    return opening_code_of(row), row
