"""League entry, batching and rate rules — pure functions, no infra.

This module decides, from plain integers and timestamps, what a membership certificate means for
a sender, when a room announcement is due, how to compose it, and whether a system-initiated
message is allowed under the daily cap and spacing. It stores nothing, reads no clock and opens
no connection: the caller passes the current time in as ``now`` and holds every record.

It imports from the certificate reader only the two WIRE constants it must agree with it on —
the certificate version this logic acts on and the title ceiling — so a single edit moves both.
It does NOT import the reader itself: the certificate's fields — its ``version``, ``title`` and
``age_band`` — arrive here as plain integers, so the decoding logic and these rules still change
in parallel. A caller reads the certificate elsewhere and hands the integers over.

The vocabulary is this library's own English. The config mapping :func:`policy_from_mapping`
reads uses English keys too; a host that stores the configuration under other names maps it to
these before calling.
"""

from __future__ import annotations

import datetime as dt
import enum
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from cogno_praxis.league.keys import _CERT_V2_MAX_TITLE, _CERT_VERSION_V2

__all__ = [
    "ENTRY_VERSION",
    "MIN_TITLE",
    "MAX_TITLE",
    "MIN_BAND",
    "MAX_BAND",
    "STATE_ACTIVE",
    "STATE_PENDING_EMAIL",
    "STATE_BLOCKED",
    "EntryDecision",
    "EntryRecord",
    "EntryOutcome",
    "LeaguePolicy",
    "decide_entry",
    "batch_due",
    "compose_batch",
    "remaining_today",
    "send_allowance",
    "release_waitlist",
    "owner_alert_due",
    "policy_from_mapping",
    "EntryOpening",
    "entry_enabled",
    "entry_opening_from_mapping",
]

# The certificate version this entry logic understands, and the title ceiling, both taken from
# the token reader so the WIRE facts have one home. A certificate of any other version is not ours
# to act on here (an older version carries no title or age band); the caller keeps its own path
# for those.
ENTRY_VERSION = _CERT_VERSION_V2

MIN_TITLE, MAX_TITLE = 0, _CERT_V2_MAX_TITLE  # title 0 is the entry rank; higher are earned
MIN_BAND, MAX_BAND = 0, 7  # the declared age band, a 3-bit field

# A membership record's state. The names are this library's own English identifiers.
STATE_ACTIVE = "active"
STATE_PENDING_EMAIL = "pending_email"
STATE_BLOCKED = "blocked"


class EntryDecision(enum.Enum):
    """The closed list of entry decisions. The ``value`` is a short, stable code safe to log; it
    never carries a name, a hero code or any sender text."""

    NEW = "new"  # title 0, no record yet, the sender is free: create the membership
    AGAIN_SAME = "again_same"  # the same owner presents a title they already hold (or lower)
    OTHER_NUMBER = "other_number"  # the hero belongs to a different sender: the first one wins
    SENDER_HAS_OTHER_HERO = "sender_has_other_hero"  # this sender already holds another hero
    TITLE_NEEDS_RECORD = "title_needs_record"  # a title above 0 with no membership to raise
    TITLE_UNCONFIRMED = "title_unconfirmed"  # a title above what the record confirms
    TITLE_CONFIRMED = "title_confirmed"  # a title the record already confirms, recognised
    PENDING_EMAIL = "pending_email"  # e-mail confirmation is required and not yet done
    UNSUPPORTED = "unsupported"  # wrong version, out-of-range fields, or a blocked record


@dataclass(frozen=True)
class EntryRecord:
    """The membership a hero already has, as much of it as the decision needs. ``hero`` keys it,
    ``owner`` is the sender address that claimed it first, ``title`` is the title the record
    currently confirms, and ``state`` is one of the ``STATE_*`` constants."""

    hero: int
    owner: str
    title: int
    state: str = STATE_ACTIVE


@dataclass(frozen=True)
class EntryOutcome:
    """A decision plus the two room gates the caller enforces. ``name_in_room`` is whether this
    person may be named in the public room announcement; ``room_link_allowed`` is whether this
    person may be handed a room link. An age band that the policy marks ``no_name`` is never named
    and ``no_room`` is never linked, whatever the decision."""

    decision: EntryDecision
    name_in_room: bool
    room_link_allowed: bool


@dataclass(frozen=True)
class LeaguePolicy:
    """The validated, clamped league configuration. See :func:`policy_from_mapping`.

    * ``per_day`` — the daily cap on messages the system INITIATES (1..200).
    * ``spacing_s`` — the minimum seconds between two system-initiated messages (0..3600).
    * ``paused`` — when true, nothing the system initiates goes out.
    * ``quiet_s`` — a room batch closes after this many seconds with no new arrival (5..120).
    * ``max_s`` — a room batch closes this many seconds after its first arrival, come what may
      (20..600).
    * ``max_names`` — the most names a room batch prints; the rest become a count (1..20).
    * ``deadline_days`` — days from the certificate's day to the first-steps deadline (1..60).
    * ``no_room_bands`` — age bands that never receive a room link (band 1 is always among them).
    * ``no_name_bands`` — age bands never named in the public room (band 1 is always among them).
    * ``confirm_email`` — whether a new member must confirm an e-mail before entry completes.
    """

    per_day: int
    spacing_s: int
    paused: bool
    quiet_s: int
    max_s: int
    max_names: int
    deadline_days: int
    no_room_bands: frozenset[int]
    no_name_bands: frozenset[int]
    confirm_email: bool


# --------------------------------------------------------------------- the entry decision
def decide_entry(
    version: int,
    title: int | None,
    age_band: int | None,
    hero: int,
    sender: str,
    record: EntryRecord | None,
    sender_hero: int | None,
    policy: LeaguePolicy,
) -> EntryOutcome:
    """Decide what a certificate means for a sender. Pure; the caller holds every record.

    ``version``/``title``/``age_band``/``hero`` are the certificate's fields as integers.
    ``sender`` is the address that sent it. ``record`` is the membership this hero already has, or
    ``None``. ``sender_hero`` is the hero this sender already holds, or ``None`` (one number holds
    one hero). ``policy`` supplies the age-band gates and the e-mail switch.

    Order of the rules:

    1. A wrong version, a title or age band that is not an ``int`` in range, a record whose state
       is not one this library knows (anything but ``STATE_ACTIVE`` or ``STATE_PENDING_EMAIL``,
       which includes ``STATE_BLOCKED``), or a record for a different hero than the one presented
       → ``UNSUPPORTED``.
    2. A record the sender does not own → ``OTHER_NUMBER``: the first number to claim a hero keeps
       it; a certificate forwarded from another number does not move it.
    3. A record the sender owns: e-mail still pending → ``PENDING_EMAIL``; a title at or below the
       one on file → ``AGAIN_SAME`` (the entry title, or any title below the one on file) or
       ``TITLE_CONFIRMED`` (an earned title already confirmed); a title above the one on file →
       ``TITLE_UNCONFIRMED`` (never auto-raised). Whether a room link follows is read from
       ``record.title`` (the membership already held), not from the title on the certificate.
    4. No record: the sender already holds another hero → ``SENDER_HAS_OTHER_HERO``; a title above
       0 → ``TITLE_NEEDS_RECORD`` (only title 0 opens a membership); e-mail required →
       ``PENDING_EMAIL``; otherwise → ``NEW``.

    ``bool`` is not an ``int`` here: ``True``/``False`` passed as a title or age band is
    ``UNSUPPORTED``, not read as 1/0.
    """
    if (
        version != ENTRY_VERSION
        or type(title) is not int
        or not (MIN_TITLE <= title <= MAX_TITLE)
        or type(age_band) is not int
        or not (MIN_BAND <= age_band <= MAX_BAND)
        or (record is not None and record.state not in (STATE_ACTIVE, STATE_PENDING_EMAIL))
        or (record is not None and record.hero != hero)
    ):
        return _outcome(EntryDecision.UNSUPPORTED, age_band, policy)

    if record is not None:
        if record.owner != sender:
            return _outcome(EntryDecision.OTHER_NUMBER, age_band, policy)
        if policy.confirm_email and record.state == STATE_PENDING_EMAIL:
            return _outcome(EntryDecision.PENDING_EMAIL, age_band, policy)
        if title < record.title or (title == record.title == 0):
            return _outcome(EntryDecision.AGAIN_SAME, age_band, policy)
        if title == record.title:
            return _outcome(EntryDecision.TITLE_CONFIRMED, age_band, policy)
        return _outcome(EntryDecision.TITLE_UNCONFIRMED, age_band, policy)

    if sender_hero is not None and sender_hero != hero:
        return _outcome(EntryDecision.SENDER_HAS_OTHER_HERO, age_band, policy)
    if title > MIN_TITLE:
        return _outcome(EntryDecision.TITLE_NEEDS_RECORD, age_band, policy)
    if policy.confirm_email:
        return _outcome(EntryDecision.PENDING_EMAIL, age_band, policy)
    return _outcome(EntryDecision.NEW, age_band, policy)


# Decisions that recognise the sender as a current member of a room (so a room link may follow),
# and the one decision that announces a brand-new member in the room.
_LINKED = frozenset(
    {EntryDecision.NEW, EntryDecision.AGAIN_SAME, EntryDecision.TITLE_CONFIRMED}
)
_NAMED = frozenset({EntryDecision.NEW})


def _outcome(decision: EntryDecision, age_band: int | None, policy: LeaguePolicy) -> EntryOutcome:
    name_in_room = decision in _NAMED and age_band not in policy.no_name_bands
    room_link_allowed = decision in _LINKED and age_band not in policy.no_room_bands
    return EntryOutcome(decision, name_in_room, room_link_allowed)


# --------------------------------------------------------------------- the batched reply
def batch_due(
    first_at: dt.datetime,
    last_at: dt.datetime,
    now: dt.datetime,
    quiet_s: float,
    max_s: float,
) -> bool:
    """Whether a room batch should close now. It closes when ``quiet_s`` have passed since the
    last arrival (``last_at``) OR ``max_s`` have passed since the first (``first_at``). The
    comparison is ``>=``: at exactly ``quiet_s`` or ``max_s`` the batch is due."""
    quiet_elapsed = (now - last_at).total_seconds()
    total_elapsed = (now - first_at).total_seconds()
    return quiet_elapsed >= quiet_s or total_elapsed >= max_s


def compose_batch(names: Sequence[str], max_names: int) -> tuple[tuple[str, ...], int]:
    """Split a batch into the names to print and the count of the rest. At most ``max_names``
    names are shown; everyone beyond that becomes the integer ``rest``."""
    cut = max(0, max_names)
    shown = tuple(names[:cut])
    rest = max(0, len(names) - cut)
    return shown, rest


# --------------------------------------------------------------------- the send rate
def remaining_today(sent_today: int, cap: int, paused: bool) -> int:
    """How many system-initiated messages may still go out today: none while ``paused``,
    otherwise the daily ``cap`` less what already went out (``sent_today``), never negative.

    This is the ONE definition of the daily room the pause and the cap leave; both
    :func:`send_allowance` and :func:`release_waitlist` read it, so the pause has a single home."""
    if paused:
        return 0
    return max(0, cap - sent_today)


def send_allowance(
    sent_today: int,
    cap: int,
    last_sent_at: dt.datetime | None,
    spacing_s: float,
    paused: bool,
    now: dt.datetime,
) -> tuple[bool, int | None]:
    """Whether a system-initiated message may go out now, and the seconds to wait if not.

    Returns ``(ok, wait_s)``. When paused, or the daily ``cap`` is reached (no room left per
    :func:`remaining_today`), ``ok`` is ``False`` and ``wait_s`` is ``None`` (no short wait clears
    it — a pause is lifted elsewhere, a cap at the day's turn). When too soon after
    ``last_sent_at``, ``ok`` is ``False`` and ``wait_s`` is the whole seconds still to wait,
    rounded UP. Otherwise ``(True, 0)``."""
    if remaining_today(sent_today, cap, paused) <= 0:
        return False, None
    if last_sent_at is not None:
        remaining = spacing_s - (now - last_sent_at).total_seconds()
        if remaining > 0:
            return False, int(math.ceil(remaining))
    return True, 0


def release_waitlist(
    waiting: Sequence,
    slots: int | None,
    sent_today: int,
    cap: int,
    paused: bool,
) -> tuple:
    """The oldest-first prefix of ``waiting`` to release now: the smallest of how many wait, how
    many room ``slots`` are free (``None`` means no cap) and how many sends the day still permits
    (:func:`remaining_today` of ``sent_today``, ``cap`` and ``paused`` — zero while paused).
    ``waiting`` must already be ordered oldest first."""
    limits = [len(waiting), remaining_today(sent_today, cap, paused)]
    if slots is not None:
        limits.append(max(0, slots))
    return tuple(waiting[: min(limits)])


def owner_alert_due(waiting: int, minimum: int, alerted: bool) -> bool:
    """Whether to alert the owner that a room has enough people waiting. True once the count
    ``waiting`` reaches ``minimum`` (at least 1) and no alert has gone out yet; the ``alerted``
    flag makes it fire only once."""
    return not alerted and waiting >= max(1, minimum)


# --------------------------------------------------------------------- the config
def _clamp_int(value: object, lo: int, hi: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(lo, min(hi, value))


def _bands(value: object, default: tuple[int, ...]) -> frozenset[int]:
    if not isinstance(value, (list, tuple)):
        return frozenset(default)
    kept = {
        b
        for b in value
        if isinstance(b, int) and not isinstance(b, bool) and MIN_BAND <= b <= MAX_BAND
    }
    # The default bands (band 1) are always kept: the configuration may ADD bands that are never
    # named or linked, it may not remove the ones the league always protects.
    return frozenset(kept) | frozenset(default)


def policy_from_mapping(config: Mapping) -> LeaguePolicy:
    """Build a :class:`LeaguePolicy` from a nested mapping, clamping each number to its range and
    falling back to the default when a value is missing or the wrong type. The shape is::

        {
          "limits": {"per_day": 20, "spacing_s": 120, "paused": false},
          "batch":  {"quiet_s": 20, "max_s": 90, "max_names": 10},
          "entry":  {"deadline_days": 10},
          "bands":  {"no_room": [1], "no_name": [1]},
          "confirm_email": false,
        }

    Ranges: ``per_day`` 1..200, ``spacing_s`` 0..3600, ``quiet_s`` 5..120, ``max_s`` 20..600,
    ``max_names`` 1..20, ``deadline_days`` 1..60. Age bands keep only integers in 0..7, and the
    default bands (band 1) are always among them. ``config`` that is not a mapping at all (``None``
    or any other type) is read as an empty one, so every field falls back to its default."""
    config = _as_mapping(config)
    limits = _as_mapping(config.get("limits"))
    batch = _as_mapping(config.get("batch"))
    entry = _as_mapping(config.get("entry"))
    bands = _as_mapping(config.get("bands"))
    return LeaguePolicy(
        per_day=_clamp_int(limits.get("per_day"), 1, 200, 20),
        spacing_s=_clamp_int(limits.get("spacing_s"), 0, 3600, 120),
        paused=bool(limits.get("paused", False)),
        quiet_s=_clamp_int(batch.get("quiet_s"), 5, 120, 20),
        max_s=_clamp_int(batch.get("max_s"), 20, 600, 90),
        max_names=_clamp_int(batch.get("max_names"), 1, 20, 10),
        deadline_days=_clamp_int(entry.get("deadline_days"), 1, 60, 10),
        no_room_bands=_bands(bands.get("no_room"), (1,)),
        no_name_bands=_bands(bands.get("no_name"), (1,)),
        confirm_email=bool(config.get("confirm_email", False)),
    )


def _as_mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


# --------------------------------------------------------------------- the entry block
@dataclass(frozen=True)
class EntryOpening:
    """The fixed parameters of the first-steps opening code a new member receives. The fields are
    the ones :func:`cogno_praxis.league.keys.make_opening_code` takes under the same names.
    ``discipline_id`` is the discipline the opening is minted for; empty means that no entry
    opening is minted."""

    discipline_id: str
    level: str = "beginner"
    hours: int = 0
    minutes: int = 0
    hint_pct: int = 0


def entry_enabled(config: object) -> bool:
    """Whether the ``entry.enabled`` switch of the configuration is on. Fails CLOSED: a missing
    block, a missing key, or any value other than the boolean ``True`` (``"true"`` and ``1``
    included) is off, so a league that never configured the entry does not register anyone."""
    return _as_mapping(_as_mapping(config).get("entry")).get("enabled") is True


def entry_opening_from_mapping(config: object) -> EntryOpening:
    """Build an :class:`EntryOpening` from the ``entry`` block of the mapping
    :func:`policy_from_mapping` reads. The shape is::

        {"entry": {"discipline": "example_course", "level": "beginner",
                   "hours": 10, "minutes": 5, "hint_pct": 50}}

    A missing block, or a field that is missing or of the wrong type, falls back to its default:
    no discipline, ``"beginner"`` and zeros. The numbers are NOT clamped here; the code mint
    checks its own ranges."""
    entry = _as_mapping(_as_mapping(config).get("entry"))

    def integer(key: str) -> int:
        value = entry.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    discipline = entry.get("discipline")
    level = entry.get("level")
    return EntryOpening(
        discipline_id=discipline if isinstance(discipline, str) else "",
        level=level if isinstance(level, str) and level else "beginner",
        hours=integer("hours"),
        minutes=integer("minutes"),
        hint_pct=integer("hint_pct"),
    )
