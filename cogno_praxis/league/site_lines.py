"""The two lines a sign-up page may write under a newcomer's certificate: who sponsors them, and their GitHub
login.

A newcomer copies what the page wrote and sends it whole. Each line is a label, a ``:`` and a value, and
what the labels are is the application's (:class:`SiteLabels`)::

    from cogno_praxis.league.site_lines import SiteLabels, read_site_lines

    labels = SiteLabels(sponsor="Mentor", github="Code page", nobody="no one")
    read_site_lines("Mentor: LIGA-002R9H\\nCode page: ana-example", labels)
    # SiteLines(sponsor=90417), and its github is "ana-example"

A sponsor is named by the code of their hero or by an invitation code of theirs
(:mod:`cogno_praxis.league.sponsor_codes`). Reading is pure and judges the form alone. A line that cannot be
read says so, and is never taken as «no sponsor».

:func:`record_site_lines` writes down what was read, behind two switches of the company:

* the lines are the declaration of whoever sent them, so they are recorded for the member the certificate
  belongs to and for nobody else (:data:`~cogno_praxis.league.records.OWNER_DECISIONS`);
* who sponsors a member is written once. A chain that cannot be read writes nothing, because nobody can tell
  whether the new link would close a circle.

Nothing is logged. The ``events`` hook hears :data:`SITE_LINES_FAILED`, with the scope, the step and the class
of the error.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Union

from cogno_praxis.league.keys import LeagueKeyError, read_hero_code
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import Member
from cogno_praxis.league.sponsor import (
    MAX_SPONSOR_HOPS,
    SponsorLink,
    SponsorWrite,
    read_sponsor_code,
    sponsor_write,
)
from cogno_praxis.league.sponsor_codes import RedeemResult, _place_and_time, redeem_code
from cogno_praxis.league.stores import MembersStore

__all__ = [
    "SITE_LINES_FAILED",
    "SiteLabels", "SponsorLine", "SponsorCodeLine", "SiteLines", "read_site_lines",
    "sponsor_enabled", "SponsorCodeConfig", "sponsor_code_config",
    "record_site_lines",
]

#: What :data:`~cogno_praxis.league.ports.Events` hears when a line was read and could not be recorded. Its
#: fields are ``scope``, ``step`` (``chain`` here, ``record`` in :mod:`cogno_praxis.league.enrollment`) and
#: ``error``, the class of the exception.
SITE_LINES_FAILED = "site_lines_failed"


# ── what the page wrote ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SiteLabels:
    """How the page writes the two lines: the label of each, without its ``:``, and the word that stands for
    «nobody sponsors me». They are read in any case."""

    sponsor: str
    github: str
    nobody: str

    def __post_init__(self) -> None:
        for label in (self.sponsor, self.github, self.nobody):
            if not isinstance(label, str) or not label or label != label.strip() or re.search(r"[:\r\n]", label):
                raise ValueError("a label is one line, with no colon and no space around it")
        if self.sponsor.casefold() == self.github.casefold():
            raise ValueError("the two lines have different labels")


class SponsorLine(enum.Enum):
    """What the line about the sponsor said when it named nobody."""

    ABSENT = "absent"      # there is no such line
    NOBODY = "nobody"      # the member says that nobody sponsors them
    INVALID = "invalid"    # it cannot be read, or two lines name different people


@dataclass(frozen=True)
class SponsorCodeLine:
    """The invitation code of a sponsor, in its canonical form. Whose it is, and whether it can still be used,
    is for :func:`~cogno_praxis.league.sponsor_codes.redeem_code` to say."""

    code: str = field(repr=False)


@dataclass(frozen=True)
class SiteLines:
    """The two lines. ``sponsor`` is the hero that was named, a code, or a :class:`SponsorLine`. ``github`` is
    a login with the form of one, or ``""``."""

    sponsor: "Union[SponsorLine, SponsorCodeLine, int]" = SponsorLine.ABSENT
    github: str = field(default="", repr=False)


# 1 to 39 of ``[A-Za-z0-9-]``, with no hyphen at an end and no two together. A handle with its «@», an address
# or «user/repository» is not a login, and neither is a letter that only looks like one of these.
_LOGIN = re.compile(r"(?!-)(?!.*--)[A-Za-z0-9-]{1,39}(?<!-)", re.ASCII)


def _value_of(line: str, label: str) -> "Optional[str]":
    found = re.match(re.escape(label) + ":", line, re.IGNORECASE)
    return line[found.end():].strip() if found else None


def _read_sponsor(value: str, nobody: str) -> "Union[SponsorLine, SponsorCodeLine, int]":
    if value.casefold() == nobody.casefold():
        return SponsorLine.NOBODY
    try:
        return read_hero_code(value)
    except LeagueKeyError:
        pass
    try:
        return SponsorCodeLine(read_sponsor_code(value))
    except LeagueKeyError:
        return SponsorLine.INVALID


def read_site_lines(text: object, labels: SiteLabels) -> SiteLines:
    """The two lines in ``text``, wherever they are in it. A line counts when it is that and nothing else.

    The same sponsor said twice is that sponsor, and two different ones are :attr:`SponsorLine.INVALID`. Two
    logins are none, even when they are the same."""
    if not isinstance(text, str):
        return SiteLines()
    sponsors: "set[Union[SponsorLine, SponsorCodeLine, int]]" = set()
    logins: "list[str]" = []
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip()
        value = _value_of(line, labels.sponsor)
        if value is not None:
            sponsors.add(_read_sponsor(value, labels.nobody))
            continue
        value = _value_of(line, labels.github)
        if value is not None:
            logins.append(value)
    sponsor: "Union[SponsorLine, SponsorCodeLine, int]" = SponsorLine.ABSENT
    if sponsors:
        sponsor = sponsors.pop() if len(sponsors) == 1 else SponsorLine.INVALID
    github = logins[0] if len(logins) == 1 and _LOGIN.fullmatch(logins[0]) else ""
    return SiteLines(sponsor=sponsor, github=github)


# ── the two switches ─────────────────────────────────────────────────────────────────────────────────

def _block(data: object, name: str) -> "Mapping[str, Any]":
    block = data.get(name) if isinstance(data, Mapping) else None
    return block if isinstance(block, Mapping) else {}


def sponsor_enabled(data: object) -> bool:
    """Whether the company records sponsors: ``sponsor.enabled`` is the boolean ``True``, and nothing else
    is."""
    return _block(data, "sponsor").get("enabled") is True


@dataclass(frozen=True)
class SponsorCodeConfig:
    """The invitation codes of a company: whether there are any, for how many days one is good, and how many a
    sponsor may have open at once."""

    enabled: bool
    ttl_days: int
    max_open: int


def sponsor_code_config(data: object, *, defaults: SponsorCodeConfig,
                        limits: "Mapping[str, tuple[int, int]]") -> SponsorCodeConfig:
    """The ``afil`` block of a league's configuration. The numbers are the application's: ``defaults`` is what
    a key that is missing or is not an int is worth, and ``limits`` the range of ``ttl_days`` and of
    ``max_open``, where a number outside is held at the limit. ``enabled`` must be the boolean ``True`` in the
    block, whatever the defaults say. It never raises for what is stored."""
    block = _block(data, "afil")

    def number(key: str, default: int) -> int:
        lo, hi = limits[key]
        value = block.get(key)
        return max(lo, min(hi, value)) if type(value) is int else default     # a bool is an int subclass

    return SponsorCodeConfig(
        enabled=block.get("enabled") is True,
        ttl_days=number("ttl_days", defaults.ttl_days),
        max_open=number("max_open", defaults.max_open))


# ── writing them down ────────────────────────────────────────────────────────────────────────────────

async def record_site_lines(store: MembersStore, member: Member, lines: SiteLines, *, now: datetime,
                            sponsor_on: bool, codes: "Optional[SponsorCodeConfig]" = None,
                            events: "Optional[Events]" = None) -> "Optional[RedeemResult]":
    """Record ``lines`` as what ``member`` declared, in the member's own company.

    The caller has already decided that the certificate is theirs. ``sponsor_on`` is
    :func:`sponsor_enabled` and lets in the login, which the last one wins, and a sponsor named by their hero
    or declared as nobody. ``codes`` lets in an invitation code. Each line waits for its own switch only.

    Answers what became of an invitation code, and ``None`` for everything else. An error of the store is
    raised, except the one of reading the chain of the sponsor: it writes no sponsor, and ``events`` hears of
    it."""
    _place_and_time(member.scope, now)
    if sponsor_on is True and lines.github:
        await store.set_github(member.scope, member.hero, lines.github)
    declared = lines.sponsor
    if isinstance(declared, SponsorCodeLine):
        if codes is None or codes.enabled is not True:
            return None
        return await redeem_code(
            store, scope=member.scope, protege=member.hero, protege_set=member.sponsor_set,
            code=declared.code, ttl_days=codes.ttl_days, now=now, events=events)
    if sponsor_on is not True or declared in (SponsorLine.ABSENT, SponsorLine.INVALID):
        return None
    sponsor = None if isinstance(declared, SponsorLine) else declared
    links: "Mapping[int, SponsorLink]" = {}
    if sponsor is not None:
        try:
            links = await store.chain(member.scope, sponsor, MAX_SPONSOR_HOPS)
        except Exception as exc:
            if events is not None:
                events(SITE_LINES_FAILED,
                       {"scope": member.scope, "step": "chain", "error": type(exc).__name__})
            return None
    if sponsor_write(sponsor, member.hero, member.sponsor_set, links) in (
            SponsorWrite.WRITE, SponsorWrite.WRITE_NONE):
        await store.set_sponsor(member.scope, member.hero, sponsor, at=now.isoformat())
    return None
