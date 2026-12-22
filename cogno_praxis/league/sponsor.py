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
* :func:`make_sponsor_code` and :func:`read_sponsor_code` mint and read the short ``AFIL-``
  sponsor code a member hands a newcomer to name them as its sponsor in the sign-up form; the
  code names no one and carries no check digit — existence and single use are the host's record.

A hero is this library's one-way token for an e-mail (:func:`cogno_praxis.league.keys.hero_code`
writes it, :func:`cogno_praxis.league.keys.read_hero_code` reads it); it is a plain integer here,
never a name or an address. The map is the caller's, read-only; this module stores nothing.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from typing import Mapping, Protocol

from cogno_praxis.league.keys import _ALPHABET, LeagueKeyError, Reason

__all__ = [
    "MAX_SPONSOR_HOPS",
    "SPONSOR_CODE_PREFIX",
    "SponsorLink",
    "ChainVerdict",
    "SponsorWrite",
    "chain_verdict",
    "sponsor_write",
    "second_level_allowed",
    "hero_allowed",
    "make_sponsor_code",
    "read_sponsor_code",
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


# --------------------------------------------------------------------- sponsor code
# A member who already belongs invites one other person by handing them a short code the newcomer
# types into the sign-up form's sponsor field. The code names no one: it is a 40-bit number the
# host minted and keeps a record of — whether a code exists, is still open, and is spent once, is
# the host's table, never this module's. Here it is only packed to text and read back.
#
# The written form is ``AFIL-XXXX-XXXX``: the ``AFIL-`` prefix, then eight Crockford-base32
# symbols (:data:`cogno_praxis.league.keys._ALPHABET`, no I/L/O/U) in two groups of four. Eight
# symbols carry exactly 40 bits, so the number round-trips with no padding and there is NO check
# digit — the code is a lookup key, and the host's record is what tells a real code from a forged
# one. ``cogno_praxis.league.scan.find_tokens`` deliberately does NOT surface ``AFIL-`` from free
# text: a sponsor code is read only from the one field a newcomer pastes it into.
SPONSOR_CODE_PREFIX = "AFIL"
_SPONSOR_BITS = 40
_SPONSOR_SYMBOLS = _SPONSOR_BITS // 5  # 8 base32 symbols cover 40 bits exactly
_SPONSOR_MAX = 1 << _SPONSOR_BITS

# A reader's eye and some keyboards confuse I/L with 1 and O with 0; Crockford base32 omits
# I/L/O/U, so those look-alikes are folded to the digit they resemble when a code is READ. U has
# no digit to fold to and stays U, which the canonical form then refuses.
_SPONSOR_LOOKALIKES = str.maketrans("ILO", "110")
# The one authority on a valid written code. The character class is the alphabet minus I/L/O/U.
_SPONSOR_CANON_RE = re.compile(r"^AFIL-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$")


def make_sponsor_code(v40: int) -> str:
    """Pack a 40-bit number into the written sponsor code ``AFIL-XXXX-XXXX``.

    ``v40`` is the host's minted number, ``0 <= v40 < 2**40``; a value outside that range (or a
    ``bool``, or a non-integer) is a caller bug and raises :class:`ValueError`, not a league
    refusal. The result is always in canonical form and always readable by
    :func:`read_sponsor_code`."""
    if isinstance(v40, bool) or not isinstance(v40, int):
        raise ValueError("sponsor code value must be an int")
    if not 0 <= v40 < _SPONSOR_MAX:
        raise ValueError("sponsor code value out of 40-bit range")
    symbols = "".join(
        _ALPHABET[(v40 >> shift) & 0x1F]
        for shift in range(_SPONSOR_BITS - 5, -1, -5)
    )
    return f"{SPONSOR_CODE_PREFIX}-{symbols[:4]}-{symbols[4:]}"


def read_sponsor_code(text: str) -> str:
    """Read a sponsor code from what a newcomer typed and return its canonical ``AFIL-XXXX-XXXX``
    form, or raise :class:`LeagueKeyError`.

    The input is treated as text from a stranger and read leniently: letter case is ignored, the
    spaces and the middle hyphen are optional, and the I/L/O look-alikes are folded to 1/1/0. The
    ``AFIL`` prefix is matched BEFORE the look-alikes are folded — the prefix itself holds an I
    and an L, so folding first would turn ``AFIL`` into ``AF11`` and a genuine prefix could no
    longer be told from a typo. A text with no ``AFIL`` prefix (an empty one included) is
    :data:`Reason.NOT_A_CODE`; a body that is not eight symbols is :data:`Reason.BAD_SIZE`; a
    symbol outside the alphabet (``U``, say) is :data:`Reason.BAD_CHAR`. The returned string names
    no one and carries no check digit: whether that code exists, is unspent and is this reader's
    to use is the host's record, never this module's."""
    if not isinstance(text, str):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    compact = re.sub(r"[\s-]+", "", text).upper()
    if not compact.startswith(SPONSOR_CODE_PREFIX):
        raise LeagueKeyError(Reason.NOT_A_CODE)
    body = compact[len(SPONSOR_CODE_PREFIX):].translate(_SPONSOR_LOOKALIKES)
    if len(body) != _SPONSOR_SYMBOLS:
        raise LeagueKeyError(Reason.BAD_SIZE)
    canonical = f"{SPONSOR_CODE_PREFIX}-{body[:4]}-{body[4:]}"
    if _SPONSOR_CANON_RE.fullmatch(canonical) is None:
        raise LeagueKeyError(Reason.BAD_CHAR)
    return canonical
