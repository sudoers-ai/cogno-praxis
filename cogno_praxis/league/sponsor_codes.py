"""The invitation codes of a sponsor: draw one, list them, redeem one.

A member who belongs draws a short code (:func:`cogno_praxis.league.sponsor.make_sponsor_code`) and hands
it to somebody new. Whoever redeems it has that member recorded as their sponsor. Nothing else follows
from it: the sponsor has still to confirm, and no title, code of a hero, token or message comes out of
here. The rows are the application's, behind :class:`~cogno_praxis.league.stores.MembersStore`::

    result, code, open_already = await mint_code(store, member, ttl_days=20, max_open=3,
                                                 no_room_bands={1}, now=now)

* A code is spent ONCE, and before the sponsor is written. Of two people who redeem it together one has a
  sponsor, and the other is told there is no such code.
* Every reason not to accept a code has the same answer, so that nobody learns from it whose code it is or
  what became of it.
* A code that cannot be dated is expired. The clock is ``now``, and it has a zone.

Nothing is logged. The ``events`` hook hears ``sponsor_code``, with the scope and one closed word.
"""

from __future__ import annotations

import enum
import secrets
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from cogno_praxis.league.entry import STATE_ACTIVE
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import LeagueKeyError
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import Member
from cogno_praxis.league.sponsor import (
    MAX_SPONSOR_HOPS,
    SponsorWrite,
    make_sponsor_code,
    read_sponsor_code,
    sponsor_write,
)
from cogno_praxis.league.stores import MembersStore

__all__ = [
    "MintResult", "RedeemResult", "SponsorCode",
    "mint_code", "open_codes", "redeem_code",
]

#: How often a code is drawn again when somebody already has it.
_DRAWS = 3


class MintResult(enum.Enum):
    """What :func:`mint_code` did. The value is a closed word."""

    MINTED = "generated"
    LIMIT = "limit"              # as many codes are open as the member may have: they are listed
    NOT_ALLOWED = "not_allowed"  # not an active member, one who left, or a band without a room


class RedeemResult(enum.Enum):
    """What :func:`redeem_code` did. The value is a closed word."""

    LINKED = "linked"            # the code is spent and the sponsor recorded
    NOT_FOUND = "not_found"      # it cannot be used, for a reason that is not told
    ALREADY = "already"          # this member has said who sponsors them, and that does not change


@dataclass(frozen=True)
class SponsorCode:
    """One code of a sponsor. ``used_by`` is the hero who redeemed it, ``expired`` is only said of a code
    nobody used, and ``open_until`` is ``None`` for a code that cannot be dated."""

    code: str = field(repr=False)
    at: "Optional[str]" = None
    used_by: "Optional[int]" = None
    used_at: "Optional[str]" = None
    expired: bool = True
    open_until: "Optional[str]" = None


def _place_and_time(scope: str, now: datetime) -> None:
    if not isinstance(scope, str) or not scope:
        raise LeagueDataError("scope_required")
    if now.utcoffset() is None:
        raise LeagueDataError("zone_required")


def _ends(row: "Mapping[str, Any]", ttl_days: int) -> "Optional[datetime]":
    """When a stored code stops being open, or ``None`` when it does not say when it was drawn."""
    try:
        return datetime.fromisoformat(str(row.get("at"))) + timedelta(days=ttl_days)
    except (ValueError, OverflowError):
        return None


def _is_open(row: "Mapping[str, Any]", ttl_days: int, now: datetime) -> bool:
    """Nobody used it and it has not expired. A code with a time and no zone cannot be dated."""
    ends = _ends(row, ttl_days)
    return row.get("used_by") is None and ends is not None and ends.utcoffset() is not None and now < ends


def _tell(events: "Optional[Events]", scope: str, outcome: str) -> None:
    if events is not None:
        events("sponsor_code", {"scope": scope, "outcome": outcome})


async def mint_code(store: MembersStore, member: Member, *, ttl_days: int, max_open: int,
                    no_room_bands: "Collection[int]", now: datetime,
                    events: "Optional[Events]" = None) -> "tuple[MintResult, Optional[str], list[str]]":
    """Draw one code for ``member``, in the member's own company.

    Answers the result, the new code (or ``None``) and, only at the limit, the codes that are still open.
    A code that was used or has expired does not count towards ``max_open``. A draw somebody already has is
    drawn again, a few times, and then refused."""
    _place_and_time(member.scope, now)
    if (member.state != STATE_ACTIVE or member.exit is not None or member.age_band in no_room_bands):
        _tell(events, member.scope, "not_allowed")
        return MintResult.NOT_ALLOWED, None, []
    held = await store.sponsor_codes_of(member.scope, member.hero)
    still_open = sorted(code for code, row in held.items() if _is_open(row, ttl_days, now))
    if len(still_open) >= max_open:
        _tell(events, member.scope, "limit")
        return MintResult.LIMIT, None, still_open
    for _ in range(_DRAWS):
        code = make_sponsor_code(secrets.randbits(40))
        if await store.sponsor_code(member.scope, code) is not None:
            continue
        if await store.new_sponsor_code(member.scope, member.hero, code=code, at=now.isoformat()) is None:
            _tell(events, member.scope, "not_allowed")      # the store does not know this member
            return MintResult.NOT_ALLOWED, None, []
        _tell(events, member.scope, "generated")
        return MintResult.MINTED, code, []
    _tell(events, member.scope, "collision")
    return MintResult.NOT_ALLOWED, None, []


async def open_codes(store: MembersStore, *, scope: str, hero: int, ttl_days: int,
                     now: datetime) -> "list[SponsorCode]":
    """EVERY code of a sponsor, by the code: the open ones, the used and the expired, each saying which it
    is. For whoever runs the league: ``used_by`` says who a sponsor brought."""
    _place_and_time(scope, now)
    held = await store.sponsor_codes_of(scope, hero)
    codes = []
    for code, row in sorted(held.items()):
        ends = _ends(row, ttl_days)
        codes.append(SponsorCode(
            code=code, at=row.get("at"), used_by=row.get("used_by"), used_at=row.get("used_at"),
            expired=row.get("used_by") is None and not _is_open(row, ttl_days, now),
            open_until=None if ends is None else ends.isoformat()))
    return codes


async def redeem_code(store: MembersStore, *, scope: str, protege: int, protege_set: bool, code: str,
                      ttl_days: int, now: datetime,
                      events: "Optional[Events]" = None) -> RedeemResult:
    """Record the owner of ``code`` as the sponsor of ``protege``, once.

    ``protege_set`` is :attr:`~cogno_praxis.league.records.Member.sponsor_set`: somebody who has said who
    sponsors them, or that nobody does, keeps that, and the code is not spent. Nor is it when it cannot be
    read, is unknown, used or expired, when its owner is not an active member, or when the link would name
    the member itself or close a circle."""
    _place_and_time(scope, now)
    result = await _redeem(store, scope=scope, protege=protege, protege_set=protege_set, code=code,
                           ttl_days=ttl_days, now=now)
    _tell(events, scope, result.value)
    return result


async def _redeem(store: MembersStore, *, scope: str, protege: int, protege_set: bool, code: str,
                  ttl_days: int, now: datetime) -> RedeemResult:
    if protege_set is not False:
        return RedeemResult.ALREADY
    try:
        code = read_sponsor_code(code)
    except LeagueKeyError:
        return RedeemResult.NOT_FOUND
    row = await store.sponsor_code(scope, code)
    if row is None or not _is_open(row, ttl_days, now):
        return RedeemResult.NOT_FOUND
    hero = row.get("sponsor")
    if not isinstance(hero, int) or isinstance(hero, bool):
        return RedeemResult.NOT_FOUND
    sponsor = await store.by_hero(scope, hero)
    if sponsor is None or sponsor.state != STATE_ACTIVE or sponsor.exit is not None:
        return RedeemResult.NOT_FOUND
    links = await store.chain(scope, hero, MAX_SPONSOR_HOPS)
    if sponsor_write(hero, protege, False, links) is not SponsorWrite.WRITE:
        return RedeemResult.NOT_FOUND
    # The code is spent first, and only for the owner that was looked at above: nobody is sponsored
    # through a code another person spent, and nobody by a member that was not checked.
    if await store.use_sponsor_code(scope, code, protege=protege, at=now.isoformat()) != hero:
        return RedeemResult.NOT_FOUND
    if not await store.set_sponsor(scope, protege, hero, at=now.isoformat()):
        return RedeemResult.ALREADY             # they said it somewhere else in the meantime
    return RedeemResult.LINKED
