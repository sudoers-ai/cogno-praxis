"""The badge a public profile earns: what a message must carry to claim it, and what the page must show.

A league may give a badge to whoever follows its account on GitHub, stars its repository and writes their hero
code in the bio of their profile. They send the link of the profile, the application reads the page, and these
are the two rules around that reading::

    from cogno_praxis.league import profile_badge

    claim = profile_badge.asked("github.com/ana-example", own_account="example-league")
    # Asked(shape=<Shape.CLAIM>, alone=True), and its login is "ana-example"
    page = profile_badge.Facts(person=True, profile=7, bio="#LIGA002R9H", follows=True, starred=None)
    profile_badge.judge(page, hero=90417, registered=())
    # Judged(verdict=<Verdict.LATER>): nobody could read the stars, and that is not «no star»

* :func:`asked` reads a message, and :func:`profile_typed` what an operator types. The account to follow is
  the league's own (``own_account``): to name it is no claim. No account is written in this module.
* :class:`Facts` is what was read of a profile, in three states. A fact nobody could read is ``None``, and
  ``None`` is never «no».
* :func:`judge` turns the facts into a verdict, or into the list of everything that is missing.
* :func:`heroes_in` and :func:`certain_in` are the hero codes written in a text, however they are written.
* :func:`login_form` is the ONE rule for the form of a GitHub login, also for
  :mod:`cogno_praxis.league.site_lines`.

Nothing here opens an address, and nothing is logged. No ``repr`` has a login, a bio or a code.
"""

from __future__ import annotations

import enum
import re
import unicodedata
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlsplit

from cogno_praxis.league.keys import LeagueKeyError, read_hero_code
from cogno_praxis.league.networks import HOSTS
from cogno_praxis.league.scan import find_tokens

__all__ = [
    "asked", "profile_typed", "Asked", "Shape",
    "Facts", "Verdict", "Judged", "judge", "FOLLOW", "STAR", "BIO", "EVERYTHING", "MAX_BIO",
    "heroes_in", "certain_in", "login_form", "plain", "trimmed", "LINK",
]

#: The three things a profile must show, in the order they are named when missing.
FOLLOW, STAR, BIO = EVERYTHING = ("follow", "star", "bio")

#: The longest message that is read; a longer one is no claim.
_MAX_TEXT = 4000
#: The longest bio that is read, over six times what the site takes. A longer one is a fact nobody measured,
#: so a code past the end is never overlooked.
MAX_BIO = 1000

# 1 to 39 of [A-Za-z0-9-], with no hyphen at an end and no two together. An «@», a slash, a dot or a space
# makes the whole value fail. ASCII only, and no case-insensitive match over it: that one would fold
# look-alikes such as U+212A into ASCII and take a login no account can have.
_LOGIN = re.compile(r"\A(?!-)(?!.*--)[A-Za-z0-9-]{1,39}(?<!-)\Z", re.ASCII)

#: First segments of github.com that are pages of the site, never a person.
_PAGES = frozenset({
    "about", "account", "advisories", "api", "apps", "auth", "blog", "business", "changelog", "codespaces",
    "collections", "contact", "copilot", "customer-stories", "dashboard", "discussions", "education",
    "enterprise", "enterprises", "events", "explore", "features", "feed", "gist", "gists", "github-copilot",
    "home", "integrations", "issues", "join", "listings", "login", "logout", "marketplace", "mobile",
    "models", "new", "news", "nonprofit", "notifications", "oauth", "organizations", "orgs", "partners",
    "premium-support", "pricing", "pulls", "readme", "resources", "search", "security", "sessions",
    "settings", "showcases", "signup", "site", "solutions", "sponsors", "stars", "status", "support", "team",
    "teams", "terms", "topics", "trending", "users", "watching", "why-github", "wiki"})

#: A link: one with a scheme or `www.`, or one of the known sites written bare. Never one inside a longer
#: address. The sites are the ones of :data:`cogno_praxis.league.networks.HOSTS`, and GitHub.
LINK = re.compile(r"(?:(?<![@./=&?-])https?://|(?<![\w@./=&?-])(?:www\.|github\.com/|(?:[a-z0-9-]+\.){0,3}(?:"
                  + "|".join(map(re.escape, HOSTS)) + r")/))[^\s<>\"'`«»“”()\[\]{}|\\]+", re.IGNORECASE)
#: What a link may end in; anything else at its end is the sentence's.
_LINK_END = "/-=&%#+"
#: The line of a profile, as the whole message.
_LINE = re.compile(r"\A\s*github\s*:\s*(\S+)\s*\Z", re.IGNORECASE)
#: A hero's mark: `LIGA`, at most one separator and exactly six characters, with no letter or digit glued to
#: either end. The hyphen may be a typographic one, as in the readers of `league.keys`.
_MARK = re.compile("(?<![^\\W_])(?ai:LIGA[ \\-_.\u00b7\u2010-\u2015\u2212]?([A-Z0-9]{6}))(?![^\\W_])")
#: A full-width character is the plain one, and a space that does not break is a space. No other character
#: turns into another: «º» after a name in a link would be an «o» of it, and the name another person's.
_PLAIN = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)} | {c: " " for c in (0x00A0, 0x2007, 0x202F, 0x3000)}
#: Letters no hero code is written with: whoever types one means `1`, `1` or `0`.
_READ_AS_DIGITS = frozenset("ILO")


class Shape(enum.Enum):
    """What a message is, as far as its links say."""

    CLAIM = "claim"                    # one GitHub profile
    BAD_LOGIN = "bad_login"            # one github.com address of one segment that no account can have
    OTHER_NETWORK = "other_network"    # links of the sites of `league.networks` only: no claim of this badge


@dataclass(frozen=True)
class Asked:
    """What a message asks for. ``login`` is in small letters, and only on a :attr:`Shape.CLAIM`."""

    shape: Shape
    login: str = field(default="", repr=False)
    #: The message is the link and nothing else, or the one line «GitHub: login».
    alone: bool = False
    #: The hero codes written in the message, outside its links. Never who is asking.
    heroes: "frozenset[int]" = field(default=frozenset(), repr=False)
    #: Those of ``heroes`` that can be nothing but a code (:func:`certain_in`).
    certain: "frozenset[int]" = field(default=frozenset(), repr=False)
    #: Only on a :attr:`Shape.OTHER_NETWORK`: the link, and what the message says beside it and the codes of
    #: ``certain``. ``read_link`` and ``step`` of :mod:`cogno_praxis.league.networks` take them from here.
    link: str = field(default="", repr=False)
    around: str = field(default="", repr=False)
    #: The links, when they are several and no two the same; ``link`` is then empty.
    links: "tuple[str, ...]" = field(default=(), repr=False)

    def other_code(self, hero: int) -> "Optional[int]":
        """The ONE code the message carries, when it is not ``hero``'s: what somebody sends as their own.
        ``None`` with their own beside it, and with two or more, which is a list of people."""
        if hero in self.heroes or len(self.certain) != 1:
            return None
        return next(iter(self.certain))


# ── a text, its links and its codes ──────────────────────────────────────────────────────────────────

def plain(text: str) -> str:
    """``text`` as it is read: plain characters, and no invisible one."""
    return "".join(c for c in text.translate(_PLAIN) if unicodedata.category(c) != "Cf")


def _read_mark(mark: "re.Match[str]") -> "Optional[tuple[int, bool]]":
    """The hero code of one ``mark`` and whether it can be nothing else, or ``None``: it is no code."""
    six = mark.group(1).upper()
    try:
        hero = read_hero_code("LIGA-" + six)
    except LeagueKeyError:
        return None
    digits = sum(c.isdigit() for c in six)
    tagged = mark.string[mark.start() - 1:mark.start()] == "#"
    return hero, 0 < digits < 6 or (tagged and (digits > 0 or not _READ_AS_DIGITS & set(six)))


def _marks(text: object) -> "Iterator[tuple[int, bool]]":
    """Every hero code written in ``text``, each with whether it can be nothing else."""
    if isinstance(text, str):
        yield from filter(None, map(_read_mark, _MARK.finditer(plain(text[:_MAX_TEXT]))))


def heroes_in(text: object) -> "frozenset[int]":
    """Every hero code written in ``text``: with or without `#` and the hyphen, in any case. For codes that
    are then looked for among known ones: «liga sempre» has the form of one too."""
    return frozenset(hero for hero, _ in _marks(text))


def certain_in(text: object) -> "frozenset[int]":
    """The codes of :func:`heroes_in` that can be nothing else, for one that may be of nobody known: it mixes
    letters and digits, or has a `#` before it and only letters a code has. «liga sempre», «liga 190190» and
    the tag «#LIGAPYTHON» are words."""
    return frozenset(hero for hero, certain in _marks(text) if certain)


def login_form(value: object) -> bool:
    """Whether ``value`` has the form of a GitHub login. The form only: nobody is asked whether it exists."""
    return isinstance(value, str) and _LOGIN.match(value) is not None


def trimmed(link: str) -> str:
    """``link`` without the punctuation, the formatting or the emoji written right after it. An accent is part
    of its letter, and stays."""
    end = len(link)
    while end and not (link[end - 1].isalnum() or link[end - 1] in _LINK_END
                       or unicodedata.combining(link[end - 1])):
        end -= 1
    return link[:end]


def _host_and_path(link: str) -> "tuple[str, list[str]]":
    """The host of ``link``, with no `www.`, and the segments of its path. ``("", [])`` for one with
    credentials or a port of its own, and for what cannot be read."""
    try:
        parts = urlsplit(link if "://" in link else "https://" + link)
        if parts.username is not None or parts.password is not None or parts.port not in (None, 80, 443):
            return "", []
        host = (parts.hostname or "").lower()
    except ValueError:
        return "", []
    return host.removeprefix("www."), [s for s in parts.path.split("/") if s]


# ── what a message asks for ──────────────────────────────────────────────────────────────────────────

def _own(account: str) -> str:
    """The league's own account as a login is compared. ``ValueError`` when it has not the form of one."""
    if not login_form(account):
        raise ValueError("own_account is a login, with no @ and no address")
    return account.lower()


def _claim(login: str, own: str, alone: bool, heroes: "frozenset[int]" = frozenset(),
           certain: "frozenset[int]" = frozenset()) -> "Optional[Asked]":
    login = login.lower()
    if login == own or login in _PAGES:
        return None
    return Asked(Shape.CLAIM, login, alone, heroes, certain)


def asked(text: object, *, own_account: str) -> "Optional[Asked]":
    """What ``text`` asks for, or ``None``: it is no claim. ``own_account`` is the league's account, the one
    its members are asked to follow: one without the form of a login is a ``ValueError``.

    A claim has the page of ONE person on GitHub, once or more. A repository, a page of another site, the
    league's own account, two people or a bare `@name` is no claim. Neither is a message with a code of the
    league in it: the reader of that code answers it. A message whose links are all of the sites of
    :mod:`cogno_praxis.league.networks` comes back as :attr:`Shape.OTHER_NETWORK`: no claim of THIS badge, and
    they are read there. The same link twice is one."""
    own = _own(own_account)
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT or find_tokens(text):
        return None
    flat = plain(text)
    links = tuple(dict.fromkeys(trimmed(m.group(0)) for m in LINK.finditer(flat)))
    around = LINK.sub(" ", flat)
    codes = heroes_in(around), certain_in(around)
    if not links:
        line = _LINE.match(flat)
        return _claim(line.group(1), own, True) if line and login_form(line.group(1)) else None
    logins, bad, networks, others = set(), False, 0, 0
    for link in links:
        host, path = _host_and_path(link)
        if host == "github.com" and len(path) == 1 and path[0].lower() not in _PAGES:
            name = path[0].removeprefix("@")
            if login_form(name):
                logins.add(name.lower())
            else:
                bad = True
        elif host != "github.com":
            others += 1
            networks += bool(path) and any(host == n or host.endswith("." + n) for n in HOSTS)
    logins.discard(own)
    alone = not others and re.sub(r"[\W_]+", "", around).casefold() in ("", "github")
    if len(logins) == 1:
        return _claim(logins.pop(), own, alone, *codes)
    if logins:
        return None
    if bad:
        return Asked(Shape.BAD_LOGIN, "", alone, *codes)
    if networks == len(links):
        said = _MARK.sub(lambda mark: " " if (_read_mark(mark) or (0, False))[1] else mark.group(0), around)
        one, several = (links[0], ()) if len(links) == 1 else ("", links)
        return Asked(Shape.OTHER_NETWORK, "", not re.sub(r"[\W_]+", "", around), *codes, one, said.strip(),
                     several)
    return None


def profile_typed(value: object, *, own_account: str) -> "Optional[Asked]":
    """The profile an operator typed: a login, or one profile's link and nothing else. ``own_account`` is the
    one :func:`asked` takes."""
    own = _own(own_account)
    if not isinstance(value, str):
        return None
    if login_form(value.strip()):
        return _claim(value.strip(), own, True)
    got = asked(value, own_account=own_account)
    return got if got is not None and got.shape is Shape.CLAIM and got.alone else None


# ── what the page shows ──────────────────────────────────────────────────────────────────────────────

class Verdict(enum.Enum):
    """What a profile is worth to the hero who sent it."""

    EARNED = "earned"
    MISSING = "missing"
    OTHER_HERO = "other_hero"
    WRONG_CODE = "wrong_code"          # the code they use is not the one of the hero they are registered as
    NOT_FOUND = "not_found"
    LATER = "later"                    # something could not be read: nothing is said about the person


@dataclass(frozen=True)
class Facts:
    """What was read of a profile. ``None`` is «not measured», which is never «no»."""

    #: Is there such an account, and is it a person's?
    person: "Optional[bool]" = None
    #: The number of the account, which stays when its owner changes the login. 0: there is no such account.
    profile: int = field(default=0, repr=False)
    bio: "Optional[str]" = field(default=None, repr=False)
    follows: "Optional[bool]" = None
    starred: "Optional[bool]" = None


@dataclass(frozen=True)
class Judged:
    """The verdict, and what it is for."""

    verdict: Verdict
    #: Everything that is missing, at once: some of :data:`FOLLOW`, :data:`STAR` and :data:`BIO`.
    missing: "tuple[str, ...]" = ()


def judge(facts: Facts, *, hero: int, registered: "Collection[int]", other_code: bool = False) -> Judged:
    """The verdict on ``facts`` for ``hero``, the one the caller knows is asking. ``registered`` are the codes
    of the bio that belong to heroes of the company: any of them but ``hero`` ends it, whatever else is there.

    ``other_code``: the claim itself carries a hero code that is not ``hero``'s (:meth:`Asked.other_code`).
    Then, or with a code of nobody known in the bio, somebody whose bio does not have their own is told THAT,
    and not that a code is missing: they see one, and it came from another e-mail than the one they are
    registered with. It needs nothing of the profile but what is already known, so a doubt about the rest does
    not hide it."""
    if facts.person is False:
        return Judged(Verdict.NOT_FOUND)
    read = (facts.person is True and type(facts.profile) is int and facts.profile > 0
            and isinstance(facts.bio, str) and len(facts.bio) <= MAX_BIO)
    codes = heroes_in(facts.bio) if read else frozenset()
    if any(code != hero and code in registered for code in codes):
        return Judged(Verdict.OTHER_HERO)
    if hero not in codes and (other_code or read and certain_in(facts.bio)):
        return Judged(Verdict.WRONG_CODE)
    if not read or not isinstance(facts.follows, bool) or not isinstance(facts.starred, bool):
        return Judged(Verdict.LATER)
    there = {FOLLOW: facts.follows, STAR: facts.starred, BIO: hero in codes}
    missing = tuple(name for name in EVERYTHING if not there[name])
    return Judged(Verdict.MISSING, missing) if missing else Judged(Verdict.EARNED)
