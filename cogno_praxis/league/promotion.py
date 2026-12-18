"""Title-promotion rules for the learning league — pure, no infra.

A member may rise one title at a time, and a title only goes up with the sponsor's approval. These
rules decide, from plain integers and a read-only sponsor-chain verdict, whether a target title
may be granted, what a title's requirement still asks for, and whether the target stays within the
sponsor's own title. Nothing here reaches a database, a network, a model, a clock or a log: a
caller computes the chain verdict (:func:`cogno_praxis.league.sponsor.chain_verdict`) and the
member's progress, hands them in, and gets back a verdict from a closed list.

* :class:`TitleRule` and :func:`rules_from_mapping` — the per-title requirement (how many distinct
  disciplines at the title's level, and how many distinct badges), read from a configuration
  mapping; a title with no rule never passes on its own.
* :class:`Progress`, :class:`Missing` and :func:`requirements_missing` — what a member has, what a
  rule asks for, and what is still missing in numbers. The badge count leaves out the reserved
  decision band (:func:`cogno_praxis.league.keys.is_reserved_decision`).
* :func:`within_sponsor_cap` — the one place the ceiling lives: a protégé may tie the sponsor's
  title but never pass it. The root is read as the maximum title, so a caller passes it in.
* :func:`promotion_verdict` — the one function that decides a promotion, in a fixed order.

A title is a plain integer, 0 (the entry rank) through 6; a hero is this library's one-way token
for an e-mail, never a name or an address. The maps and counts are the caller's, read-only; this
module stores nothing.
"""

from __future__ import annotations

import enum
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TypeGuard

from cogno_praxis.league.keys import _MAX_TITLE, BadgeCode, is_reserved_decision
from cogno_praxis.league.sponsor import ChainVerdict

__all__ = [
    "MAX_TITLE",
    "TEAM_OPENS_FROM",
    "ORIGIN_MEMBER",
    "ORIGIN_TEAM",
    "TitleRule",
    "rules_from_mapping",
    "Progress",
    "Missing",
    "requirements_missing",
    "within_sponsor_cap",
    "PromotionVerdict",
    "promotion_verdict",
]

# The title ceiling, taken from the same wire constant the certificate reader and the entry rules
# use, so the fact that titles top out at 6 has one home. The root of the sponsor chain is read as
# this maximum title (:func:`within_sponsor_cap`).
MAX_TITLE = _MAX_TITLE

# The lowest title a member may NOT request on their own: titles at or above it are opened by the
# team only (the owner's nomination), and the sponsor still approves. The recommended default is 5,
# so a member may ask for titles 1..4 and the team opens 5 and 6. A caller may raise or lower it.
TEAM_OPENS_FROM = 5

# Who opened a request. The team path vouches for the work, so it skips the title's rule; anything
# that is not the team is treated as the member (stricter), and a member cannot open a team-only
# title.
ORIGIN_MEMBER = "member"
ORIGIN_TEAM = "team"


@dataclass(frozen=True)
class TitleRule:
    """What a title asks of a member, in counts. ``courses`` is how many DISTINCT disciplines the
    member must have completed at the title's level; ``badges`` is how many DISTINCT badges the
    Cogno must have emitted (the reserved decision band never counts). Both are clamped to ``>= 0``
    at construction."""

    courses: int
    badges: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "courses", max(0, int(self.courses)))
        object.__setattr__(self, "badges", max(0, int(self.badges)))


@dataclass(frozen=True)
class Progress:
    """What a caller has measured about a member, enough to weigh one title's rule against it.

    ``disciplines`` is how many DISTINCT disciplines the member completed at the TARGET title's
    level — the caller maps a title to its level and counts, which is the host's knowledge, not
    this library's. ``badges`` are the badge codes the Cogno emitted for the member;
    :func:`requirements_missing` counts the DISTINCT ones that count toward a title and leaves out
    the reserved decision band (titles and the hero mark), so a title code can never satisfy a
    badge requirement."""

    disciplines: int
    badges: tuple[BadgeCode, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Missing:
    """What a title's rule still asks for, in numbers. ``courses`` and ``badges`` are how many more
    of each are needed, never negative; ``anything`` is true while either is above zero."""

    courses: int
    badges: int

    @property
    def anything(self) -> bool:
        return self.courses > 0 or self.badges > 0


def _distinct_countable_badges(badges: Iterable[BadgeCode]) -> int:
    """How many DISTINCT badges count toward a title's ``badges`` requirement: the reserved
    decision band (titles and the hero mark) is left out, and two badges that share kind,
    discipline and value count once."""
    seen = {
        (int(code.kind), code.discipline_token, code.value)
        for code in badges
        if not is_reserved_decision(code)
    }
    return len(seen)


def requirements_missing(rule: TitleRule, progress: Progress) -> Missing:
    """What ``rule`` still asks for, given ``progress``, in numbers.

    ``courses`` missing is the rule's course count less the distinct disciplines the member
    completed at the title's level; ``badges`` missing is the rule's badge count less the distinct
    badges the Cogno emitted, with the reserved decision band ignored
    (:func:`cogno_praxis.league.keys.is_reserved_decision`), so a title code never counts toward a
    badge requirement. Neither goes below zero."""
    return Missing(
        courses=max(0, rule.courses - max(0, progress.disciplines)),
        badges=max(0, rule.badges - _distinct_countable_badges(progress.badges)),
    )


def within_sponsor_cap(title: int, sponsor_title: int) -> bool:
    """Whether a protégé's target ``title`` stays within the sponsor's own ``sponsor_title``.

    A protégé may TIE the sponsor's title but never pass it, so the test is ``title <=
    sponsor_title``. The root of the chain is read as the maximum title, so a caller passes
    :data:`MAX_TITLE` for it. A title that is not a real ``int`` (``bool`` included, or ``None``)
    is never within the cap, so a stray value cannot slip a promotion through. This is the ONE
    definition of the sponsor ceiling."""
    if isinstance(title, bool) or not isinstance(title, int):
        return False
    if isinstance(sponsor_title, bool) or not isinstance(sponsor_title, int):
        return False
    return title <= sponsor_title


def rules_from_mapping(config: Mapping) -> dict[int, TitleRule]:
    """Build ``title -> TitleRule`` for titles 1..:data:`MAX_TITLE` from a configuration mapping.

    ``config`` is the ``rules`` mapping, keyed by the title as a string or an int::

        {"1": {"courses": 1, "badges": 0}, "2": {"courses": 1, "badges": 0}, ...}

    A title with no entry, an entry that is not a mapping, or counts that are not real integers is
    ABSENT from the result — the title never passes on its own, which
    :func:`promotion_verdict` reports as :data:`PromotionVerdict.NO_RULE`. Counts are clamped to
    ``>= 0`` by :class:`TitleRule`. A ``config`` that is not a mapping is read as an empty one."""
    config = config if isinstance(config, Mapping) else {}
    out: dict[int, TitleRule] = {}
    for title in range(1, MAX_TITLE + 1):
        entry = config.get(str(title))
        if entry is None:
            entry = config.get(title)
        if not isinstance(entry, Mapping):
            continue
        courses = entry.get("courses")
        badges = entry.get("badges")
        if not _is_int(courses):
            continue
        if not _is_int(badges):
            continue
        out[title] = TitleRule(courses=courses, badges=badges)
    return out


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


class PromotionVerdict(enum.Enum):
    """Why a title promotion does or does not go through. Only :data:`OK` grants; the ``value`` is
    a short, stable code safe to log, and never a hero, a name or a title in clear."""

    OK = "ok"                    # every rule passes: the promotion may be granted
    NOT_NEXT = "not_next"        # the target is not the current title plus one (or out of range)
    TEAM_ONLY = "team_only"      # a member asked for a title only the team may open
    NO_CHAIN = "no_chain"        # the sponsor chain is not VALID (unconfirmed, broken, no root)
    INACTIVE = "inactive"        # the member is not active, or has left the registry
    CAPPED = "capped"            # the target passes the sponsor's own title
    MISSING = "missing"          # the title's requirement is not met yet
    NO_RULE = "no_rule"          # no rule is configured for this title: it never passes on its own


def promotion_verdict(
    *,
    current_title: int,
    target_title: int,
    origin: str,
    active: bool,
    exited: bool,
    chain: ChainVerdict,
    sponsor_title: int,
    rule: "TitleRule | None",
    progress: Progress,
    team_opens_from: int = TEAM_OPENS_FROM,
) -> PromotionVerdict:
    """Decide whether ``target_title`` may be granted to a member. Pure; the caller holds every
    record and computes the chain verdict.

    The checks, in this order:

    1. ``current_title`` or ``target_title`` is not a real ``int`` (``bool`` included), or the
       target is outside 1..:data:`MAX_TITLE` → :data:`PromotionVerdict.NOT_NEXT`.
    2. the member is not ``active``, or has ``exited`` the registry → :data:`INACTIVE`.
    3. the sponsor ``chain`` is not :data:`cogno_praxis.league.sponsor.ChainVerdict.VALID`
       → :data:`NO_CHAIN` (a VALID verdict computed with confirmation required is how the caller
       carries "the sponsor confirmed the link").
    4. the target is not exactly ``current_title + 1`` → :data:`NOT_NEXT` (one title at a time).
    5. a non-team request for a title at or above ``team_opens_from`` → :data:`TEAM_ONLY`.
    6. the target passes the sponsor's own title → :data:`CAPPED`
       (:func:`within_sponsor_cap`; the root is :data:`MAX_TITLE`).
    7. a team request vouches for the work and skips the rule → :data:`OK`.
    8. no ``rule`` for this title → :data:`NO_RULE`; the rule is not met → :data:`MISSING`;
       otherwise → :data:`OK`.

    ``origin`` is :data:`ORIGIN_TEAM` for a team-opened request and anything else is treated as a
    member request (stricter). ``sponsor_title`` is the sponsor's CURRENT title; pass
    :data:`MAX_TITLE` when the sponsor is the root."""
    if (
        isinstance(current_title, bool) or not isinstance(current_title, int)
        or isinstance(target_title, bool) or not isinstance(target_title, int)
        or not 1 <= target_title <= MAX_TITLE
    ):
        return PromotionVerdict.NOT_NEXT
    if not active or exited:
        return PromotionVerdict.INACTIVE
    if chain is not ChainVerdict.VALID:
        return PromotionVerdict.NO_CHAIN
    if target_title != current_title + 1:
        return PromotionVerdict.NOT_NEXT
    is_team = origin == ORIGIN_TEAM
    if not is_team and target_title >= team_opens_from:
        return PromotionVerdict.TEAM_ONLY
    if not within_sponsor_cap(target_title, sponsor_title):
        return PromotionVerdict.CAPPED
    if is_team:
        return PromotionVerdict.OK
    if rule is None:
        return PromotionVerdict.NO_RULE
    if requirements_missing(rule, progress).anything:
        return PromotionVerdict.MISSING
    return PromotionVerdict.OK
