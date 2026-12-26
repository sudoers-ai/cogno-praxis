"""Going up a title: a company's rules for it, what a member has done, the request and the code.

:mod:`cogno_praxis.league.promotion` judges a request. This module reads what it judges by, out of the
company's configuration and the tokens a member was given, and issues the code of a title that was granted.
The numbers of a league are the application's, all of them, and none has a value here::

    config = promotion_config(data, defaults=DEFAULTS)
    progress = await progress_of(tokens, scope, hero, title=3)      # distinct courses, and the badges

* **A member who owes does not go up, and is asked twice:** when they request a title and when somebody
  grants it. Whoever got into debt in between would go up all the same. :func:`debt_blocks_title` is the
  question of both, and the door it is given says what owing is. That of
  :func:`~cogno_praxis.league.promotion_chat.debt_door` is a loan with something to repay after the day it was
  due.
* **One title of one hero is one code.** A grant that arrives twice gives the same code again.
* No clock is read. A time that cannot be read lapses no request, and lets nobody ask again.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import LEVELS, TITLE_DECISION_BASE, read_badge_code
from cogno_praxis.league.ports import Events
from cogno_praxis.league.promotion import MAX_TITLE, Progress, TitleRule, rules_from_mapping
from cogno_praxis.league.records import (
    REQUEST_APPROVED,
    REQUEST_EXPIRED,
    REQUEST_OPEN,
    REQUEST_REFUSED,
    TitleRequest,
)
from cogno_praxis.league.tokens import (
    BADGE,
    CREDIT,
    LEAGUE_COURSE,
    REASON_WORK,
    LeagueToken,
    TokenStore,
    badge_code_of,
)

__all__ = [
    "PromotionDefaults", "PromotionConfig", "DebtDoor",
    "promotion_enabled", "promotion_config", "title_rules",
    "level_of_title", "progress_of", "title_key", "issue_title",
    "request_expired", "expired_requests", "may_ask_again", "debt_blocks_title",
]

#: Whether a member of a company owes: True, False, or ``None`` when it could not be read.
DebtDoor = Callable[[str, int], Awaitable[Optional[bool]]]


@dataclass(frozen=True)
class PromotionDefaults:
    """What holds where a company configured nothing. No field has a value of its own.

    ``rules`` is in the shape :func:`~cogno_praxis.league.promotion.rules_from_mapping` reads, and
    ``days_range`` the least and the most both waits may be."""

    member_opens: bool
    wait_days: int
    retry_days: int
    days_range: "tuple[int, int]"
    team_opens_from: int
    root_ok_from: int
    rules: "Mapping[str, Mapping[str, int]]"


@dataclass(frozen=True)
class PromotionConfig:
    """One company's promotion.

    * ``member_opens`` is whether a member may open a request, or only the team;
    * ``wait_days`` is how long a sponsor has to answer, and ``retry_days`` how long a member waits after a
      request that was refused or expired;
    * a title from ``team_opens_from`` up is opened by the team, and one from ``root_ok_from`` up needs the
      sponsor and the team;
    * ``reward_member`` and ``reward_sponsor`` are the tokens each title gives, as they were configured."""

    enabled: bool
    member_opens: bool
    wait_days: int
    retry_days: int
    team_opens_from: int
    root_ok_from: int
    rules: Mapping
    reward_member: Mapping
    reward_sponsor: Mapping


def _mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _within(value: object, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(low, min(high, value))


def promotion_enabled(data: object) -> bool:
    """Whether the company turned promotion on. Only the boolean is a yes."""
    return _mapping(_mapping(data).get("promotion")).get("enabled") is True


def promotion_config(data: object, *, defaults: PromotionDefaults) -> PromotionConfig:
    """Read the ``promotion`` block of a company, and never raise for what is in it: a number out of its
    range goes to the end of it, and one that is not a number is the default. A ``member_opens`` that is
    there and is not a boolean is a no."""
    block = _mapping(_mapping(data).get("promotion"))
    rules, reward = block.get("rules"), _mapping(block.get("reward"))
    return PromotionConfig(
        enabled=promotion_enabled(data),
        member_opens=block.get("member_opens", defaults.member_opens) is True,
        wait_days=_within(block.get("wait_days"), *defaults.days_range, defaults.wait_days),
        retry_days=_within(block.get("retry_days"), *defaults.days_range, defaults.retry_days),
        team_opens_from=_within(block.get("team_opens_from"), 1, MAX_TITLE, defaults.team_opens_from),
        root_ok_from=_within(block.get("root_ok_from"), 1, MAX_TITLE, defaults.root_ok_from),
        rules=rules if isinstance(rules, Mapping) else defaults.rules,
        reward_member=_mapping(reward.get("member")), reward_sponsor=_mapping(reward.get("sponsor")))


def title_rules(data: object, *, defaults: PromotionDefaults) -> "dict[int, TitleRule]":
    """What each title asks for in this company. A title without a rule that can be read is not there, and
    nobody gets to it on their own."""
    return rules_from_mapping(promotion_config(data, defaults=defaults).rules)


def level_of_title(title: int) -> str:
    """The level of work a title counts courses at: the first title at the first level, and so on. The
    titles past the last level count at the last."""
    return LEVELS[min(max(title, 1), len(LEVELS)) - 1]


async def progress_of(tokens: TokenStore, scope: str, hero: int, *, title: int) -> Progress:
    """What a member has done towards ``title``: how many different courses they were credited work in at
    the level of that title, and their badges.

    At the first level a course counts when it was delivered whole. The league's own course never does. The
    code of a title is a badge too, and :func:`~cogno_praxis.league.promotion.requirements_missing` leaves
    it out."""
    level = level_of_title(title)
    courses = {t.course for t in await tokens.of_hero(scope, hero)
               if t.kind == CREDIT and t.reason == REASON_WORK and t.level == level
               and t.course != LEAGUE_COURSE and (t.complete or level != LEVELS[0])}
    badges = tuple(read_badge_code(badge_code_of(t)) for t in await tokens.badges_of(scope, hero))
    return Progress(disciplines=len(courses), badges=badges)


def title_key(hero: int, title: int) -> str:
    """The event of a title that was granted. Rows already stored have it, so its bytes do not change."""
    return f"titulo:{hero}:{title}"


async def issue_title(tokens: TokenStore, *, scope: str, group: str, contact: str, hero: int, title: int,
                      level: str = LEVELS[0]) -> str:
    """Issue the code of a title that was granted, or answer the one it already has.

    Whoever calls has judged the request: nothing is asked here. Raises
    :class:`~cogno_praxis.league.errors.LeagueDataError` for a title that does not exist, whose number
    would be the mark of a hero, and for a row that is another member's."""
    if isinstance(title, bool) or not isinstance(title, int) or not 1 <= title <= MAX_TITLE:
        raise LeagueDataError("title_invalid")
    value = TITLE_DECISION_BASE + title
    kept = await tokens.issue(LeagueToken(
        scope=scope, kind=BADGE, event_key=title_key(hero, title), group=group, contact=contact, hero=hero,
        course=LEAGUE_COURSE, level=level, value=value))
    if (kept.hero, kept.value) != (hero, value):
        raise LeagueDataError("title_of_another")
    return badge_code_of(kept)


def _days_have_passed(since: "Optional[str]", days: int, now: datetime) -> bool:
    """Whether ``days`` went by since a stored time. When only one of the two has a zone, neither is read
    with it. A time that cannot be read is never far enough."""
    text = str(since)
    try:
        # Python 3.10 does not read the «Z» of UTC, and a request with one would never expire.
        start = datetime.fromisoformat(f"{text[:-1]}+00:00" if text.endswith("Z") else text)
    except ValueError:
        return False
    if (start.tzinfo is None) != (now.tzinfo is None):
        start, now = start.replace(tzinfo=None), now.replace(tzinfo=None)
    return start + timedelta(days=days) <= now


def request_expired(request: TitleRequest, now: datetime, wait_days: int) -> bool:
    """Whether a request waited ``wait_days`` for its sponsor and got no answer. One that the sponsor
    agreed to waits for the team, and does not expire. Nothing is written: who asks decides it."""
    return request.state == REQUEST_OPEN and _days_have_passed(request.opened_at, wait_days, now)


def expired_requests(requests: "Iterable[TitleRequest]", now: datetime,
                     wait_days: int) -> "list[TitleRequest]":
    """The requests of :func:`request_expired`, in the order they came."""
    return [r for r in requests if request_expired(r, now, wait_days)]


def may_ask_again(request: "Optional[TitleRequest]", now: datetime, retry_days: int) -> bool:
    """Whether a member whose last request is ``request`` may open another: with none or an approved one
    at once, and ``retry_days`` after it was refused or expired. Not while one waits for an answer."""
    if request is None or request.state == REQUEST_APPROVED:
        return True
    return (request.state in (REQUEST_REFUSED, REQUEST_EXPIRED)
            and _days_have_passed(request.decided_at, retry_days, now))


async def debt_blocks_title(door: "Optional[DebtDoor]", scope: str, hero: int, *,
                            unreadable_blocks: bool = True, events: "Optional[Events]" = None) -> bool:
    """Whether a debt keeps ``hero`` from going up. Ask it when a title is REQUESTED and again when it is
    GRANTED, on a fresh read.

    ``door`` is ``None`` for a company with no economy, where nobody owes. A door that answers ``None`` could
    not read the debt, and that blocks unless ``unreadable_blocks`` is turned off. One that raises always
    blocks. The hook hears ``debt_unreadable`` for both."""
    if door is None:
        return False
    try:
        owes, error = await door(scope, hero), "no_answer"
    except Exception as exc:  # noqa: BLE001 - a door that is down opens no title
        owes, error, unreadable_blocks = None, type(exc).__name__, True
    if owes is None:
        if events is not None:
            events("debt_unreadable", {"scope": scope, "error": error})
        return unreadable_blocks
    return owes is not False
