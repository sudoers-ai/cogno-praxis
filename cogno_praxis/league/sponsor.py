"""Sponsor-chain rules for the learning league — pure, no infra.

A member may name another member as their sponsor; the sponsors form a chain that, to open a
second-level room, must reach a configured ROOT by a path of registered, active, confirmed
links with no cycle and no unbounded depth. Nothing here reaches a database, a network, a model,
a clock or a log: a caller hands in the hero being checked, a read-only map of the links it
holds, and the root, and gets back a verdict from a closed list.

* :func:`chain_verdict` walks the chain and returns why it does or does not open — only
  :data:`ChainVerdict.VALID` opens a gate.
* :func:`sponsor_write` decides whether a declared sponsor may be recorded for a hero; a sponsor
  already set is kept, come what may (the link is immutable once written).
* :func:`second_level_allowed` is the one place the gate's two facts — a valid chain and an age
  band that is allowed a room — are combined.
* :func:`hero_allowed` is the one place the two facts that turn a member into a Hero — a valid,
  confirmed chain and a title at or above a floor — are combined.

A hero is this library's one-way token for an e-mail (:func:`cogno_praxis.league.keys.hero_code`
writes it, :func:`cogno_praxis.league.keys.read_hero_code` reads it); it is a plain integer here,
never a name or an address. The map is the caller's, read-only; this module stores nothing.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Mapping, Protocol

__all__ = [
    "MAX_SPONSOR_HOPS",
    "SponsorLink",
    "ChainVerdict",
    "SponsorWrite",
    "chain_verdict",
    "sponsor_write",
    "second_level_allowed",
    "hero_allowed",
]

# The ceiling on how many sponsor edges a chain may cross before it is refused as too deep. It
# bounds the work a forged or looped map can force, and is far above any real chain.
MAX_SPONSOR_HOPS = 100


@dataclass(frozen=True)
class SponsorLink:
    """What a caller knows about one hero's sponsorship.

    * ``sponsor`` — the hero that sponsors this one, or ``None`` when none is recorded.
    * ``active`` — whether this hero's membership is live; a blocked or e-mail-pending member is
      NOT active, so it closes the chain below it.
    * ``confirmed`` — whether the sponsor confirmed this hero as their protégé.
    """

    sponsor: int | None
    active: bool
    confirmed: bool


class ChainVerdict(enum.Enum):
    """Why a sponsor chain does or does not open a second-level gate. Only ``VALID`` opens; the
    ``value`` is a short, stable code safe to log, and never a hero or an e-mail."""

    VALID = "valid"
    NO_ROOT = "no_root"               # no root is configured
    NOT_REGISTERED = "not_registered"  # the hero being checked holds no link
    UNKNOWN_SPONSOR = "unknown_sponsor"  # a link points at a hero with no link of its own
    INACTIVE = "inactive"             # a hero on the path is not active (blocked/pending)
    CYCLE = "cycle"                   # the path loops back on itself
    NO_SPONSOR = "no_sponsor"         # a hero on the path names no sponsor and is not the root
    UNCONFIRMED = "unconfirmed"       # a link was not confirmed by its sponsor
    TOO_DEEP = "too_deep"             # the path crosses more than ``max_hops`` edges


def chain_verdict(
    hero: int,
    links: Mapping[int, SponsorLink],
    root: int | None,
    *,
    require_confirmed: bool = True,
    max_hops: int = MAX_SPONSOR_HOPS,
) -> ChainVerdict:
    """Walk the sponsor chain from ``hero`` toward ``root`` and report why it does or does not
    open a second-level gate.

    ``links`` is the caller's read-only map of hero → :class:`SponsorLink`; ``root`` is the one
    hero the chain must reach (the root needs no link of its own — reaching it is enough).
    ``require_confirmed`` is the policy's choice of whether every link must be confirmed;
    ``max_hops`` bounds the depth.

    The checks, in order, at each hero on the path: the root is reached (``VALID``); the hero
    holds no link (``NOT_REGISTERED`` for the first, ``UNKNOWN_SPONSOR`` thereafter); the hero is
    not active (``INACTIVE``); the path has looped (``CYCLE``); the hero names no sponsor
    (``NO_SPONSOR``); the link is unconfirmed while confirmation is required (``UNCONFIRMED``);
    the path is too deep (``TOO_DEEP``). A ``root`` of ``None`` is ``NO_ROOT`` before anything
    else — an unconfigured root never opens a gate."""
    if root is None:
        return ChainVerdict.NO_ROOT
    seen: set[int] = set()
    node = hero
    hops = 0
    first = True
    while True:
        if node == root:
            return ChainVerdict.VALID
        link = links.get(node)
        if link is None:
            return ChainVerdict.NOT_REGISTERED if first else ChainVerdict.UNKNOWN_SPONSOR
        first = False
        if not link.active:
            return ChainVerdict.INACTIVE
        if node in seen:
            return ChainVerdict.CYCLE
        seen.add(node)
        if link.sponsor is None:
            return ChainVerdict.NO_SPONSOR
        if require_confirmed and not link.confirmed:
            return ChainVerdict.UNCONFIRMED
        hops += 1
        if hops > max_hops:
            return ChainVerdict.TOO_DEEP
        node = link.sponsor


class SponsorWrite(enum.Enum):
    """The verdict of :func:`sponsor_write`. The ``value`` is a short, stable code safe to log."""

    KEEP = "keep"              # a sponsor is already set; it is immutable, so nothing is written
    SELF = "self"              # the declared sponsor is the hero itself
    CYCLE = "cycle"            # writing it would make the chain reach back to the hero
    WRITE = "write"            # record the declared sponsor
    WRITE_NONE = "write_none"  # record "no sponsor" (the member declared none)


def sponsor_write(
    declared: int | None,
    hero: int,
    already_set: bool,
    links: Mapping[int, SponsorLink],
) -> SponsorWrite:
    """Decide whether a ``declared`` sponsor may be recorded for ``hero``.

    A sponsor already recorded is kept whatever is declared (``KEEP``): the link is written once
    and never changes. Otherwise a declared ``None`` records "no sponsor" (``WRITE_NONE``); a
    sponsor equal to the hero is refused (``SELF``); a sponsor whose chain already reaches the
    hero is refused (``CYCLE``); anything else is recorded (``WRITE``). A declared sponsor that
    holds no link of its own is written all the same — it may join later — and the gate, not this
    function, decides what an unregistered sponsor means (:func:`chain_verdict`)."""
    if already_set:
        return SponsorWrite.KEEP
    if declared is None:
        return SponsorWrite.WRITE_NONE
    if declared == hero:
        return SponsorWrite.SELF
    node: int | None = declared
    visited: set[int] = set()
    while node is not None:
        if node == hero:
            return SponsorWrite.CYCLE
        if node in visited:
            break  # a pre-existing loop that does not touch the hero — the write is still fine
        visited.add(node)
        link = links.get(node)
        node = link.sponsor if link is not None else None
    return SponsorWrite.WRITE


class _RoomPolicy(Protocol):
    """The one fact :func:`second_level_allowed` needs from a policy: the age bands that are
    never given a room link."""

    no_room_bands: frozenset[int]


def second_level_allowed(
    verdict: ChainVerdict,
    age_band: int,
    policy: _RoomPolicy,
) -> bool:
    """Whether a second-level room opens: the chain is :data:`ChainVerdict.VALID` AND the age
    band is not one the policy keeps out of rooms. The one place the gate's two facts meet."""
    return verdict is ChainVerdict.VALID and age_band not in policy.no_room_bands


def hero_allowed(verdict: ChainVerdict, title: int, *, min_title: int = 1) -> bool:
    """Whether a member may become a Hero: the sponsor chain is :data:`ChainVerdict.VALID` AND the
    member holds a title at or above ``min_title``. Anything else is ``False``.

    A VALID verdict computed with confirmation required (:func:`chain_verdict`'s default) means the
    sponsor confirmed the link, so passing such a verdict is how the caller carries "confirmed" in.
    The one place the two facts that make a Hero meet. A ``title`` that is not a real ``int``
    (``bool`` included, or ``None``) is ``False``, never an accidental promotion."""
    if verdict is not ChainVerdict.VALID:
        return False
    if isinstance(title, bool) or not isinstance(title, int):
        return False
    return title >= min_title
