"""The certificate somebody pastes, and the badges a conversation gives.

A ``CERT-`` is written by the member's own application and its checksum only catches a typing mistake, so
anybody can compute one. What makes it genuine is the league's record: the first level of that course,
delivered whole by that hero. A certificate of the top title is looked up among the badges instead::

    from cogno_praxis.league.awards import BadgeNumbers, check_certificate

    badges = BadgeNumbers(second_try=3, referral=4, top_title=11)      # the numbers of your own list
    verdict = await check_certificate(token, scope="scope-1", tokens=store, texts=texts, language="en",
                                      badges=badges, course_name=course_name, now=now)
    # the text to answer with, or None: this certificate is not of a course

* **The verdict says the day the league confirmed the work**, and not the one the certificate claims.
* **A debt is told to the one who owes, and to nobody else.** The book is asked only when ``title_line``
  recognised the certificate as the sender's own.
* **A badge is given once.** One that cannot be recorded is told to ``events`` and never costs a member the
  coins they were given before it.

A store that fails is an exception for the caller, so «could not look» is never «it is not genuine».
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import astuple, dataclass
from datetime import date, datetime
from typing import Optional

from cogno_praxis.league.book import debt_account
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import (
    LEVELS,
    TITLE_DECISION_BASE,
    LeagueKeyError,
    discipline_token,
    hero_code,
    read_certificate,
)
from cogno_praxis.league.ports import EconomyPort, Events, Now
from cogno_praxis.league.scan import Token
from cogno_praxis.league.texts import Texts, TextSpec
from cogno_praxis.league.tokens import BADGE, LeagueToken, TokenStore, badge_code_of, check_reissue

__all__ = [
    "TITLE_FIELD", "TEXTS", "CERTIFICATE_RESULTS", "BadgeNumbers",
    "check_certificate", "certificate_waits", "award_badge", "badges_held",
]

#: The course field of a certificate of the top title: all of its 20 bits set.
TITLE_FIELD = 0xFFFFF

TEXTS = (
    TextSpec("certificate.course_ok", "room", ("hero", "course", "day")),
    TextSpec("certificate.title_ok", "room", ("hero", "day")),
    TextSpec("certificate.not_found", "room"),
    TextSpec("certificate.title_not_found", "room"),
    TextSpec("certificate.broken", "room"),
    TextSpec("certificate.waits", "private"),
    TextSpec("badge.held", "room", ("badge", "code")),
)

#: What :data:`~cogno_praxis.league.ports.Events` hears as the ``result`` of ``certificate``.
CERTIFICATE_RESULTS = ("genuine", "not_found", "broken")


@dataclass(frozen=True)
class BadgeNumbers:
    """The numbers, in the application's own list of badges, of the three the engine knows: right on the
    second try, somebody they brought delivered for the first time, and the top title. The first two are given
    here, and the last one is only looked up."""

    second_try: int
    referral: int
    top_title: int

    def __post_init__(self) -> None:
        numbers = astuple(self)
        if not all(type(n) is int and 1 <= n < TITLE_DECISION_BASE for n in numbers) \
                or len(set(numbers)) != len(numbers):
            raise ValueError("the badges have three different numbers, below those of a title")


# ── the certificate ──────────────────────────────────────────────────────────────────────────────────

async def check_certificate(token: Token, *, scope: str, tokens: TokenStore, texts: Texts, language: str,
                            badges: BadgeNumbers, course_name: "Callable[[str], Awaitable[str]]", now: Now,
                            title_line: "Optional[Callable[[int], Awaitable[Optional[str]]]]" = None,
                            economy: "Optional[EconomyPort]" = None,
                            open_course: "Optional[Callable[[str, int], Awaitable[str]]]" = None,
                            events: "Optional[Events]" = None) -> "Optional[str]":
    """The answer to a pasted certificate, or ``None`` when it is not one of a course: the entry reads those.

    ``title_line`` gets the hero of a genuine certificate and answers the line this member is greeted with
    when it is the SENDER's own, else ``None``. It is personal: give it in private only. The holder who still
    owes reads ``certificate.waits`` in place of the verdict. ``open_course`` gets the course and the hero and
    answers what the certificate opened, which closes the reply.

    A line that fails leaves the verdict as it is, and so does a book that cannot be read: what the
    certificate says is true either way. Both are told to ``events``. A record that cannot be read is
    raised."""
    def told(result: str) -> None:
        if events is not None:
            events("certificate", {"scope": scope, "result": result})

    try:
        certificate = read_certificate(token.text)
    except LeagueKeyError:
        told("broken")
        return texts.packaged("certificate.broken", language)
    if certificate.version != 1:
        return None
    hero, words = certificate.hero, texts.words(language)

    async def genuine(key: str, issued_at: "Optional[str]", **fields: str) -> str:
        told("genuine")
        verdict = texts.packaged(key, language, hero=hero_code(hero), day=words.day(_day(issued_at, now)),
                                 **fields)
        line = None
        if title_line is not None:
            try:
                line = await title_line(hero)
            except Exception as exc:
                _failed(events, "title_line_failed", scope, exc)
        if not line:
            return verdict
        if await certificate_waits(economy, scope, hero, events=events) is True:
            return texts.packaged("certificate.waits", language)
        return f"{verdict}\n{line}"

    if certificate.discipline_token == TITLE_FIELD:
        for badge in await tokens.badges_of(scope, hero):
            if badge.value == badges.top_title:
                return await genuine("certificate.title_ok", badge.issued_at)
        told("not_found")
        return texts.packaged("certificate.title_not_found", language)

    for credit in await tokens.of_hero(scope, hero):
        if (credit.complete is True and credit.level == LEVELS[0]
                and discipline_token(credit.course) == certificate.discipline_token):
            verdict = await genuine("certificate.course_ok", credit.issued_at,
                                    course=await course_name(credit.course))
            opened = await open_course(credit.course, hero) if open_course is not None else ""
            return f"{verdict}\n\n{opened}" if opened else verdict
    told("not_found")
    return texts.packaged("certificate.not_found", language)


async def certificate_waits(economy: "Optional[EconomyPort]", scope: str, hero: int, *,
                            events: "Optional[Events]" = None) -> "Optional[bool]":
    """Whether the certificate of ``hero`` waits for a loan they still owe. ``None`` when the book could not
    say, which is not «they owe nothing», and is told to ``events``. Without an economy nobody owes."""
    if economy is None:
        return False
    try:
        owed = await economy.ledger(scope).balance(debt_account(hero))
        if type(owed) is not int or owed < 0:
            raise TypeError("a debt is a whole number, and never below zero")
    except Exception as exc:
        _failed(events, "debt_unreadable", scope, exc)
        return None
    return owed > 0


def _day(issued_at: "Optional[str]", now: Now) -> date:
    """The day of a stored instant, in the zone of ``now``. ``ValueError`` when nobody can tell it."""
    zone = now().tzinfo
    if zone is None:
        raise LeagueDataError("zone_required")
    when = datetime.fromisoformat(issued_at or "")
    return (when if when.utcoffset() is None else when.astimezone(zone)).date()


# ── the badges ───────────────────────────────────────────────────────────────────────────────────────

async def award_badge(number: int, *, tokens: TokenStore, scope: str, group: str, contact: str, hero: int,
                      course: str, level: str, events: "Optional[Events]" = None) -> "Optional[str]":
    """Give badge ``number`` to ``hero`` and return its code, or ``None`` when they have it already or it
    could not be recorded. ``contact`` is the person whose message earned it, ``course`` and ``level`` what
    they delivered. It never raises."""
    try:
        if any(badge.value == number for badge in await tokens.badges_of(scope, hero)):
            return None
        asked = LeagueToken(scope, BADGE, f"i:{hero}:{number}", group=group, contact=contact, hero=hero,
                            course=course, level=level, value=number)
        badge = await tokens.issue(asked)
        check_reissue(badge, asked)
        code = badge_code_of(badge)
    except Exception as exc:
        _failed(events, "badge_failed", scope, exc)
        return None
    if events is not None:
        events("badge_given", {"scope": scope, "badge": number})
    return code


async def badges_held(hero: int, *, tokens: TokenStore, scope: str, texts: Texts, language: str,
                      badges: BadgeNumbers, events: "Optional[Events]" = None) -> "list[str]":
    """One block for each badge this module gives that ``hero`` holds, with the code they were first given.
    A title, and a badge somebody decided, are not listed. It never raises."""
    given, words = (badges.second_try, badges.referral), texts.words(language)
    try:
        return [texts.packaged("badge.held", language, badge=words.word("badge", str(badge.value)),
                               code=badge_code_of(badge))
                for badge in await tokens.badges_of(scope, hero) if badge.value in given]
    except Exception as exc:
        _failed(events, "badge_failed", scope, exc)
        return []


def _failed(events: "Optional[Events]", what: str, scope: str, exc: Exception) -> None:
    """Tell the hook what could not be done, by the CLASS of the error: its message may have anything."""
    if events is not None:
        events(what, {"scope": scope, "error": type(exc).__name__})
