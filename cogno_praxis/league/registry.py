"""The public registry rules for the learning league — pure, no infra.

A member may choose to appear in a public registry. An active, opted-in adult appears either as a
HERO — one the host decided earned the title — with the full card, or as a STUDENT with fewer
fields (no day and no seal). These rules decide WHO appears and under which status, seal each listed
hero against
tampering, and hide a sponsor who did not also choose to appear. Nothing here reaches a database,
a network, a model, a clock or a log: a caller hands in the records it holds and the seal key, and
gets back the entries, in order.

* :data:`ADULT_BANDS` and :func:`listing_allowed` — only an active, opted-in adult is listed;
  the adult bands are a fixed constant that no configuration changes.
* :func:`hero_seal` — a short, stable seal over a hero and a day, keyed by a secret the caller
  passes in. The key NEVER lives in this library.
* :func:`registry_entries` — filters the records to those allowed, splits them into heroes and
  students by the record's own ``is_hero`` flag (the library never guesses the status), seals and
  fills a hero's card while a student carries fewer fields (no day, no seal), hides a sponsor who is
  not themselves listed (or whose link is unconfirmed), and orders by hero. A listed member who has
  left carries a REDUCED entry and still appears as the sponsor of their protégés.
* :data:`MINOR_BANDS` and :func:`is_minor_band` — the fixed minor age bands, the mirror of
  :data:`ADULT_BANDS`; a minor is never listed.
* :data:`EXIT_STATES` and :func:`exit_state` — the three states a member who has left carries, and
  the normaliser that returns one of them or ``None``.

A hero is this library's one-way token for an e-mail
(:func:`cogno_praxis.league.keys.hero_code`); it is a plain integer here, never a name or an
address.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from dataclasses import dataclass
from typing import Iterable

__all__ = [
    "ADULT_BANDS",
    "MINOR_BANDS",
    "STATUS_HERO",
    "STATUS_STUDENT",
    "EXIT_RETIRED",
    "EXIT_MISSING",
    "EXIT_MEMORIAL",
    "EXIT_STATES",
    "HeroRecord",
    "RegistryEntry",
    "listing_allowed",
    "is_minor_band",
    "exit_state",
    "hero_seal",
    "registry_entries",
]

# The age bands an adult may hold. Bands 0 (unknown), 1 (child) and 2 (teen) are NEVER listed;
# 3..7 are the adult bands. This is a fixed constant — no policy or configuration widens it, so
# a minor cannot be made listable by a setting.
ADULT_BANDS = frozenset(range(3, 8))

# The age bands of a minor: band 1 (a child, up to 12) and band 2 (a teen, 13..17). Band 0 is
# "unknown" — neither adult nor minor. A fixed constant, the mirror of :data:`ADULT_BANDS`; no
# configuration widens or narrows it. A minor is never listed in the public registry at all
# (:func:`listing_allowed` admits only :data:`ADULT_BANDS`).
MINOR_BANDS = frozenset({1, 2})

# The three states a member who has left carries. Generic English on this library's wire; a host
# maps them to whatever words its own file uses. A member with no exit state is active.
EXIT_RETIRED = "retired"
EXIT_MISSING = "missing"
EXIT_MEMORIAL = "memorial"
EXIT_STATES = frozenset({EXIT_RETIRED, EXIT_MISSING, EXIT_MEMORIAL})

_SEAL_CHARS = 8
_SEAL_MESSAGE_PREFIX = "hero-seal/v1|"
# Crockford base32 (no I, L, O, U) — the same alphabet the hero code uses, so a seal reads back
# cleanly if a person types it.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

# The two statuses a listed member carries. Generic English on the wire of this library; a host
# maps them to whatever words its own file uses.
STATUS_HERO = "hero"
STATUS_STUDENT = "student"


@dataclass(frozen=True)
class HeroRecord:
    """One member's registry facts, as a caller holds them.

    ``active``/``public``/``age_band`` decide whether the member is listed at all. ``is_hero`` —
    which the HOST sets (e.g. from :func:`cogno_praxis.league.sponsor.hero_allowed`), never this
    library — decides whether a listed member appears as a hero (the full card) or as a student
    (fewer fields). ``day`` is carried through to a HERO's entry and feeds the seal; a student's
    entry carries no ``day`` or seal. ``title`` and ``github`` ride through to BOTH statuses.
    ``sponsor`` is the member's sponsor, shown in the entry only if that sponsor is also listed and
    the link is confirmed. ``public_name``, ``github`` and ``title`` are carried as given — the
    library neither reads nor validates them. ``exit_state`` is one of :data:`EXIT_STATES` for a
    member who has left (and ``None`` for an active one): a listed member who has left carries a
    REDUCED entry — only the hero number, the public name, the status and the exit state — while
    still appearing as the sponsor of their protégés (:func:`registry_entries`)."""

    hero: int
    active: bool
    public: bool
    age_band: int
    title: int
    day: dt.date
    sponsor: int | None = None
    sponsor_confirmed: bool = False
    public_name: str | None = None
    github: str | None = None
    is_hero: bool = False
    exit_state: str | None = None


@dataclass(frozen=True)
class RegistryEntry:
    """One listed member, ready for a caller to render. ``status`` is :data:`STATUS_HERO` or
    :data:`STATUS_STUDENT`. ``sponsor`` is ``None`` when the record's sponsor is hidden (not
    listed, or an unconfirmed link). ``title`` and ``github`` are carried for BOTH statuses — a
    student may hold a title without being a hero, and carrying its GitHub login is what stops
    someone else passing themselves off as that student. Only a HERO carries ``day`` and ``seal``
    (:func:`hero_seal` over the hero and the day); for a STUDENT both are ``None``. So a student
    carries the hero number, the public name, the sponsor, the title, the GitHub login and the
    status.

    ``exit_state`` is ``None`` for an active member and one of :data:`EXIT_STATES` for one who has
    left. A member who has left carries a REDUCED entry: the hero number, the public name, the
    status and the exit state, with ``sponsor``, ``title``, ``day``, ``seal`` and ``github`` all
    ``None`` — nothing but the fact that they were here and have gone."""

    hero: int
    status: str
    public_name: str | None
    sponsor: int | None
    title: int | None
    day: dt.date | None
    seal: str | None
    github: str | None
    exit_state: str | None = None


def listing_allowed(active: bool, public: bool, age_band: int) -> bool:
    """Whether a hero may appear in the public registry: active AND opted in AND an adult band.
    A band of 0, 1 or 2 is never listed, whatever ``active`` and ``public`` say."""
    return bool(active) and bool(public) and age_band in ADULT_BANDS


def is_minor_band(age_band: int) -> bool:
    """Whether an age band is a minor's — band 1 (a child) or band 2 (a teen). Band 0 (unknown)
    and the adult bands 3..7 are ``False``. The mirror of membership in :data:`ADULT_BANDS`, read
    off the fixed :data:`MINOR_BANDS`; no configuration changes it."""
    return age_band in MINOR_BANDS


def exit_state(value: object) -> "str | None":
    """Normalise a member's exit state to one of :data:`EXIT_STATES`, or ``None``.

    A known state (:data:`EXIT_RETIRED`, :data:`EXIT_MISSING`, :data:`EXIT_MEMORIAL`) is returned
    as itself; anything else — ``None``, an unknown string, any other type — is ``None``, so the
    library never guesses a member has left from a value it does not recognise."""
    if isinstance(value, str) and value in EXIT_STATES:
        return value
    return None


def hero_seal(key: bytes, hero: int, day: dt.date) -> str:
    """The eight-character Crockford base32 seal over a hero and a day.

    The seal is the first :data:`_SEAL_CHARS` characters of the HMAC-SHA256 of
    ``"hero-seal/v1|<hero>|<day ISO>"`` under ``key``. It is stable for a given key, hero and
    day, differs when the key differs, and reveals neither the day nor anything else about the
    hero. The key is the CALLER's secret and is passed in on every call — it never lives in this
    library. An empty key is refused with :class:`ValueError`."""
    if not key:
        raise ValueError("the seal key must not be empty")
    message = f"{_SEAL_MESSAGE_PREFIX}{hero}|{day.isoformat()}".encode("utf-8")
    digest = hmac.new(key, message, hashlib.sha256).digest()
    # The first 40 bits of the digest, encoded as eight base32 characters.
    value = int.from_bytes(digest[:5], "big")
    return "".join(_ALPHABET[(value >> (5 * (_SEAL_CHARS - 1 - i))) & 31]
                   for i in range(_SEAL_CHARS))


def registry_entries(records: Iterable[HeroRecord], key: bytes) -> list[RegistryEntry]:
    """Turn the records a caller holds into the public registry, in order.

    Only records that pass :func:`listing_allowed` appear — a minor, an inactive or an un-opted-in
    member is out, whatever its ``is_hero`` flag. A listed record's ``is_hero`` splits it: a HERO
    gets its full card — ``title``, ``github``, ``day`` and a :func:`hero_seal` over its hero and
    day — while a STUDENT carries the hero number, the public name, the sponsor, the status, its
    ``title`` and its ``github`` (so it can be told from an impostor), with only ``day`` and ``seal``
    ``None``. A record's sponsor is
    carried only when that sponsor is ALSO listed (as a hero or a student) and the record's link is
    confirmed; otherwise the entry's ``sponsor`` is ``None``, so a member who did not opt in is
    never revealed as someone's sponsor. The entries are ordered by hero."""
    listed = [r for r in records if listing_allowed(r.active, r.public, r.age_band)]
    listed_heroes = {r.hero for r in listed}
    entries = []
    for r in sorted(listed, key=lambda r: r.hero):
        left = exit_state(r.exit_state)
        if left is not None:
            # A member who has left carries a REDUCED entry: hero, name, status and exit state, and
            # nothing else. They stay in ``listed_heroes``, so their protégés still show them as a
            # sponsor — only their OWN card is reduced.
            entries.append(RegistryEntry(
                hero=r.hero,
                status=STATUS_HERO if r.is_hero else STATUS_STUDENT,
                public_name=r.public_name,
                sponsor=None,
                title=None,
                day=None,
                seal=None,
                github=None,
                exit_state=left,
            ))
            continue
        show_sponsor = (
            r.sponsor is not None and r.sponsor_confirmed and r.sponsor in listed_heroes
        )
        sponsor = r.sponsor if show_sponsor else None
        if r.is_hero:
            entries.append(RegistryEntry(
                hero=r.hero,
                status=STATUS_HERO,
                public_name=r.public_name,
                sponsor=sponsor,
                title=r.title,
                day=r.day,
                seal=hero_seal(key, r.hero, r.day),
                github=r.github,
            ))
        else:
            entries.append(RegistryEntry(
                hero=r.hero,
                status=STATUS_STUDENT,
                public_name=r.public_name,
                sponsor=sponsor,
                title=r.title,
                day=None,
                seal=None,
                github=r.github,
            ))
    return entries
