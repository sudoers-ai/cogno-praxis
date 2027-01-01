"""The link a member sends: which site it is of, what it points to there, and whether the message that
carries it is the claim of a badge.

A league may give a badge to whoever comments on one of its publications and sends the link of that comment.
Seven sites are known, in one table (:data:`HOSTS`). Nothing here opens an address: what is said of a link is
read off the link itself, and what a link does not say is left for whoever opens it::

    from cogno_praxis.league import networks

    ours = {"youtube": [networks.handle_of("youtube", "youtube.com/@example-league")]}
    link = networks.read_link("https://youtu.be/abcdefghijk?si=x", ours)     # Points.PUBLICATION
    networks.address(link)               # "https://www.youtube.com/watch?v=abcdefghijk"
    networks.event_key(link, hero=7)     # "i:youtube:h:7"

* :data:`NETWORKS` are the sites, with the name a person reads. Which badge each gives is the application's.
* :func:`handle_of` reads a page of the league as a company writes it. No page is written in this module.
* :func:`read_link` keeps what the site itself numbers, and :func:`address` writes the link back from that.
* :func:`event_key` is the event of the badge: one comment never serves two heroes.
* :func:`step` says what becomes of a message that has one link. The words it reads are Portuguese, and the
  ones people call the assistant by are the application's (``own_words``, always given: ``()`` is none).
* :func:`filler` are the words that say nothing in a message, with those among them.

Stored forms, which do not change: what :func:`event_key` and :func:`address` answer.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import parse_qs, unquote, urlsplit

from cogno_praxis.textfold import fold

__all__ = [
    "NETWORKS", "HOSTS", "Network", "Points", "Link", "Step",
    "network_of", "handle_of", "read_link", "address", "event_key",
    "flat", "names_in", "filler", "other_heroes", "step",
]


@dataclass(frozen=True)
class Network:
    """A site whose links are read."""

    key: str
    #: The name as it is written to a person.
    name: str


#: The sites by their key, in the order they are named to a person.
NETWORKS: "dict[str, Network]" = {n.key: n for n in (
    Network("youtube", "YouTube"), Network("medium", "Medium"), Network("linkedin", "LinkedIn"),
    Network("x", "X"), Network("facebook", "Facebook"), Network("instagram", "Instagram"),
    Network("tiktok", "TikTok"))}

#: Host -> the key of its site: the one place where a site is added. A name under one of them (`m.`, `pt-br.`)
#: is the same site.
HOSTS: "dict[str, str]" = {
    "youtube.com": "youtube", "youtu.be": "youtube", "medium.com": "medium", "linkedin.com": "linkedin",
    "lnkd.in": "linkedin", "x.com": "x", "twitter.com": "x", "facebook.com": "facebook", "fb.com": "facebook",
    "fb.watch": "facebook", "instagram.com": "instagram", "tiktok.com": "tiktok"}


class Points(enum.Enum):
    """What a link points to, as far as the link itself says."""

    COMMENT = "comment"            # what ONE person wrote: a comment, a reply, a response. It serves one hero
    PUBLICATION = "publication"    # a video, a post, a chapter: many heroes send the same one
    SHORT = "short"                # an address that only the site can open
    NOT_OURS = "not_ours"          # it names another owner, where the league's has to be
    NOWHERE = "nowhere"            # a profile, a channel, a search: nobody finds a comment from it


@dataclass(frozen=True)
class Link:
    """What was kept of a link: enough to write it back, and nothing else of it."""

    network: str
    points: Points
    #: What the site calls the publication, where it has more than one word for it. Never a person's.
    kind: str = ""
    publication: str = field(default="", repr=False)
    #: The comment, and after a full stop the answer to it, when the link is of an answer.
    comment: str = field(default="", repr=False)


# ── the addresses ────────────────────────────────────────────────────────────────────────────────────

# Whoever opens an address may be a machine, and whoever sent the link chose the letters of its codes. So no
# shape has room for a sentence: 24 letters in a row at the most, and none where a site has longer codes
# (`_spelled`).
_VIDEO = re.compile(r"\A[A-Za-z0-9_-]{11}\Z")
_YOUTUBE_COMMENT = re.compile(r"\AUg[A-Za-z0-9_-]{24}(?:\.[A-Za-z0-9_-]{22})?\Z")
_STORY = re.compile(r"(?:\A|-)([0-9a-f]{8,16})\Z")
_LINKEDIN_POST = re.compile(r"\b(activity|share|ugcPost)[-:]([0-9]{10,25})(?![0-9])")
_LINKEDIN_COMMENT = re.compile(r"\((?:urn:li:)?(activity|share|ugcPost):([0-9]{10,25}),([0-9]{10,25})\)")
_CODE = re.compile(r"\A[A-Za-z0-9_-]{5,16}\Z")
_DIGITS = re.compile(r"\A[0-9]{8,25}\Z")
#: The long code Facebook gives to a post.
_FACEBOOK_POST = re.compile(r"\Apfbid[A-Za-z0-9]{20,100}\Z")
#: A page of Facebook that has no name yet: its number, alone or after what somebody called it.
_FACEBOOK_NUMBER = re.compile(r"(?:\A|-)([0-9]{8,25})\Z")
_FACEBOOK_NAME = re.compile(r"\A[a-z0-9]{5,50}\Z")
_FACEBOOK_KINDS = {"posts": "post", "videos": "video", "photos": "photo"}
_HANDLE = re.compile(r"\A[\w.-]{1,100}\Z")

#: What a reader below says of a link: what it points to, the kind, the publication and the comment.
_Said = tuple[Points, str, str, str]
_NOWHERE = (Points.NOWHERE, "", "", "")
_NOT_OURS = (Points.NOT_OURS, "", "", "")


def network_of(link: str) -> "tuple[str, str, list[str], dict[str, str]]":
    """The key of the site ``link`` is of, its host without `www.`, the segments of its path and its query
    (the first value of each name). The key is ``""`` for any other site, for an address with credentials or a
    port of its own, and for what cannot be read."""
    try:
        parts = urlsplit(link if "://" in link else "https://" + link)
        if parts.username is not None or parts.password is not None or parts.port not in (None, 80, 443):
            return "", "", [], {}
        host = (parts.hostname or "").lower().removeprefix("www.")
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
    except ValueError:
        return "", "", [], {}
    key = next((net for site, net in HOSTS.items() if host == site or host.endswith("." + site)), "")
    return key, host, [unquote(s) for s in parts.path.split("/") if s], query


def _facebook_page(text: str) -> str:
    """A page of Facebook as it is compared: its number, or its name in small letters and without the full
    stops, which that site does not tell apart. ``""`` for neither."""
    number = _FACEBOOK_NUMBER.search(text)
    if number:
        return number.group(1)
    name = text.lower().replace(".", "")
    return name if _FACEBOOK_NAME.match(name) and not text.lower().endswith(".php") else ""


def handle_of(network: str, address: object) -> str:
    """The account whose page ``address`` is, in small letters, or ``""``: it is not the page of ONE account
    of ``network``. It reads a page as a league writes its own: `youtube.com/@name`, or
    `linkedin.com/company/name`. One of Facebook may have no name yet, and is then known by its number."""
    if not isinstance(address, str):
        return ""
    key, host, path, query = network_of(address.strip())
    if key != network:
        return ""
    if network == "facebook":
        if path == ["profile.php"]:
            return query["id"] if _DIGITS.match(query.get("id", "")) else ""
        if len(path) == 3 and path[0] == "people":             # where that site sends a visitor with no login
            return path[2] if _DIGITS.match(path[2]) else ""
        return _facebook_page(path[0]) if len(path) == 1 else ""
    name = path[0] if len(path) == 1 else ""
    if network == "linkedin":
        name = path[1] if len(path) == 2 and path[0] in ("in", "company", "school", "showcase") else ""
    elif network == "medium" and not path:
        name = _medium_writer(host)
    elif network in ("youtube", "medium", "tiktok") and not name.startswith("@"):
        name = ""
    name = name.removeprefix("@").lower()
    return name if _HANDLE.match(name) else ""


def _short(kind: str, code: str) -> _Said:
    return (Points.SHORT, kind, code, "") if _CODE.match(code) else _NOWHERE


def _shared(path: "list[str]", kinds: "tuple[str, ...]") -> _Said:
    """What a site's own «share» button gives: `share/<code>`, or `share/<kind>/<code>`."""
    if len(path) == 3 and path[1] in kinds:
        return _short(f"share/{path[1]}", path[2])
    return _short("share", path[1]) if len(path) == 2 else _NOWHERE


def _youtube(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    if host == "youtu.be":
        video = path[0] if path else ""
    elif path[:1] == ["watch"]:
        video = query.get("v", "")
    else:
        video = path[1] if len(path) > 1 and path[0] in ("shorts", "live", "embed") else ""
    if not _VIDEO.match(video):
        return _NOWHERE
    comment = query.get("lc", "")
    # A comment of any other shape is left out and the link is the video's: it is never refused for that.
    return (Points.COMMENT, "", video, comment) if _YOUTUBE_COMMENT.match(comment) else (
        Points.PUBLICATION, "", video, "")


def _medium_writer(host: str) -> str:
    """Whose pages are under ``host``, for a writer with an address of their own."""
    return "" if host in ("medium.com", "link.medium.com") else host.removesuffix(".medium.com")


def _medium(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    if host == "link.medium.com":
        return _short("", path[0]) if len(path) == 1 else _NOWHERE
    story = _STORY.search(path[-1]) if path and not path[-1].startswith("@") else None
    if story is None:
        return _NOWHERE
    writer = path[0][1:].lower() if path[0].startswith("@") else _medium_writer(host)
    if writer and writer not in ours:
        return Points.COMMENT, "", "", story.group(1)          # a response is a page of whoever wrote it
    return Points.PUBLICATION, "", story.group(1), ""


def _linkedin(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    if host == "lnkd.in":
        return _NOWHERE                                        # it opens any site
    owner, named, _ = path[1].partition("_") if len(path) > 1 and path[0] == "posts" else ("", "", "")
    if owner and named and owner.lower() not in ours:
        return _NOT_OURS
    comment = _LINKEDIN_COMMENT.search(query.get("commentUrn", ""))
    if comment:
        kind, post, number = comment.groups()
        # The link of an answer has the comment it answers too: two people under one comment are not one.
        answer = _LINKEDIN_COMMENT.search(query.get("replyUrn", ""))
        return Points.COMMENT, kind, post, number + (f".{answer.group(3)}" if answer else "")
    found = _LINKEDIN_POST.search(path[-1]) if path and path[0] in ("posts", "feed", "embed") else None
    return (Points.PUBLICATION, found.group(1), found.group(2), "") if found else _NOWHERE


def _x(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    lower = [s.lower() for s in path]
    at = next((i for i, s in enumerate(lower) if s in ("status", "statuses")), 0)
    if not at or len(path) <= at + 1 or not _DIGITS.match(path[at + 1]):
        return _NOWHERE
    writer = "" if lower[0] == "i" else lower[0].removeprefix("@")
    if writer and writer not in ours:
        return Points.COMMENT, "", "", path[at + 1]            # a reply is a post of whoever wrote it
    return Points.PUBLICATION, "", path[at + 1], ""


def _facebook(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    first = path[0].lower() if path else ""
    if host == "fb.watch":
        return _short("fb.watch", path[0]) if len(path) == 1 else _NOWHERE
    if first == "share":
        return _shared(path, ("p", "v", "r"))
    if first == "groups":                                      # a group is never a page
        return _NOT_OURS if len(path) > 3 and path[2] in ("posts", "permalink") else _NOWHERE
    owner = kind = code = ""
    if first in ("permalink.php", "story.php"):
        owner, kind, code = query.get("id", ""), "post", query.get("story_fbid", "")
    elif first in ("watch", "video.php"):
        kind, code = "video", query.get("v", "")
    elif first in ("photo", "photo.php"):
        kind, code = "photo", query.get("fbid", "")
    elif first == "reel":
        kind, code = "reel", path[-1]
    elif len(path) > 2 and path[1] in _FACEBOOK_KINDS:
        owner, kind, code = path[0], _FACEBOOK_KINDS[path[1]], path[-1]
    page = _facebook_page(owner)
    if not (_DIGITS.match(code) or kind == "post" and _FACEBOOK_POST.match(code)) or (
            not page and (owner or kind == "post")):
        return _NOWHERE
    # A page is written by its number or by its name, and nothing here knows which number a name has. So
    # another page is not the league's only when every one of the league's is known in the way this one is
    # written.
    if page and page not in ours and all(known.isdigit() is page.isdigit() for known in ours):
        return _NOT_OURS
    if kind == "post":
        code = f"{page}/{code}"
    comment, answer = query.get("comment_id", ""), query.get("reply_comment_id", "")
    if not _DIGITS.match(comment):
        return Points.PUBLICATION, kind, code, ""
    return Points.COMMENT, kind, code, comment + (f".{answer}" if _DIGITS.match(answer) else "")


def _instagram(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    if path[:1] == ["share"]:
        return _shared(path, ("p", "reel", "reels", "tv"))
    at = next((i for i, s in enumerate(path[:2]) if s.lower() in ("p", "reel", "reels", "tv")), None)
    if at is None or len(path) <= at + 1 or not _CODE.match(path[at + 1]):
        return _NOWHERE
    if at == 1 and path[0].lower() not in ours:
        return _NOT_OURS
    rest = path[at + 2:]
    if len(rest) < 2 or rest[0] != "c" or not _DIGITS.match(rest[1]):
        return Points.PUBLICATION, "", path[at + 1], ""
    answer = rest[3] if len(rest) > 3 and rest[2] == "r" and _DIGITS.match(rest[3]) else ""
    return Points.COMMENT, "", path[at + 1], rest[1] + (f".{answer}" if answer else "")


def _tiktok(host: str, path: "list[str]", query: "Mapping[str, str]", ours: "Collection[str]") -> _Said:
    if host in ("vm.tiktok.com", "vt.tiktok.com"):
        return _short(host, path[0]) if len(path) == 1 else _NOWHERE
    if path[:1] == ["t"]:
        return _short("www.tiktok.com/t", path[1]) if len(path) == 2 else _NOWHERE
    if (len(path) < 3 or not path[0].startswith("@") or path[1] not in ("video", "photo")
            or not _DIGITS.match(path[2])):
        return _NOWHERE
    owner = path[0][1:].lower()
    if not owner:                                              # what is left of a short link once opened
        return Points.SHORT, f"www.tiktok.com/@/{path[1]}", path[2], ""
    # That site opens a video only under its owner, so the league's own account stays in the address.
    return (Points.PUBLICATION, f"{owner}/{path[1]}", path[2], "") if owner in ours else _NOT_OURS


_READERS: "dict[str, Callable[..., _Said]]" = {
    "youtube": _youtube, "medium": _medium, "linkedin": _linkedin, "x": _x, "facebook": _facebook,
    "instagram": _instagram, "tiktok": _tiktok}


def read_link(link: str, accounts: "Mapping[str, Collection[str]]") -> "Optional[Link]":
    """What ``link`` points to, or ``None``: it is of none of the sites. ``accounts`` are the league's own, by
    the key of the site and as :func:`handle_of` reads them. They are the ones that count NOW: a claim that is
    kept is never read against them again. Where the league has none, no page is the league's: on X and on
    Medium its own post is then the comment of somebody, so take no link of a site until its accounts are there."""
    key, host, path, query = network_of(link)
    if not key:
        return None
    return Link(key, *_READERS[key](host, path, query, frozenset(accounts.get(key, ()))))


def _spelled(piece: str) -> str:
    """``piece`` of an address with each letter by its number. The site reads the same address, and nobody
    reads in it the name of somebody's page, or a sentence where a long code goes."""
    return "".join(c if c.isdigit() else f"%{ord(c):02X}" for c in piece)


def address(link: Link) -> str:
    """The address somebody opens to look for the comment, written from what was kept: no account but the
    league's, no tracking. ``""`` for a link that leads nowhere."""
    kind, post = link.kind, link.publication
    comment, _, answer = link.comment.partition(".")
    if link.points in (Points.NOWHERE, Points.NOT_OURS):
        return ""
    if link.network == "youtube":
        return f"https://www.youtube.com/watch?v={post}" + (f"&lc={link.comment}" if comment else "")
    if link.network == "medium":
        return f"https://link.medium.com/{post}" if link.points is Points.SHORT else (
            f"https://medium.com/p/{comment or post}")
    if link.network == "linkedin":
        asked = [f"{name}=urn%3Ali%3Acomment%3A%28{kind}%3A{post}%2C{number}%29"
                 for name, number in (("commentUrn", comment), ("replyUrn", answer)) if number]
        return ("https://www.linkedin.com/feed/update/"
                f"urn:li:{kind}:{post}") + ("?" + "&".join(asked) if asked else "")
    if link.network == "x":
        return f"https://x.com/i/status/{comment or post}"
    if link.network == "facebook":
        return _facebook_address(link, comment, answer)
    if link.network == "instagram":
        if link.points is Points.SHORT:
            return f"https://www.instagram.com/{kind}/{post}"
        return f"https://www.instagram.com/p/{post}/" + (f"c/{comment}/" if comment else "") + (
            f"r/{answer}/" if answer else "")
    return f"https://{kind}/{post}" if link.points is Points.SHORT else (
        f"https://www.tiktok.com/@{kind}/{post}")


def _facebook_address(link: Link, comment: str, answer: str) -> str:
    kind, post = link.kind, link.publication
    if link.points is Points.SHORT:
        return f"https://fb.watch/{post}/" if kind == "fb.watch" else (
            f"https://www.facebook.com/{kind}/{post}/")
    asked = []
    if kind == "post":
        page, _, code = post.partition("/")
        if page.isdigit():
            path, asked = "permalink.php", [f"story_fbid={_spelled(code)}", f"id={page}"]
        else:
            path = f"{_spelled(page)}/posts/{_spelled(code)}"
    elif kind == "reel":
        path = f"reel/{post}"
    else:
        path, asked = ("watch/", [f"v={post}"]) if kind == "video" else ("photo/", [f"fbid={post}"])
    asked += [f"{name}={number}" for name, number in (
        ("comment_id", comment), ("reply_comment_id", answer)) if number]
    return f"https://www.facebook.com/{path}" + ("?" + "&".join(asked) if asked else "")


def event_key(link: Link, hero: int) -> str:
    """The event key of the badge ``link`` earns ``hero``: by the COMMENT when the link names one, so that it
    never serves two heroes, and by the hero when many of them send the same publication."""
    return f"i:{link.network}:" + (f"c:{link.comment}" if link.points is Points.COMMENT else f"h:{hero}")


# ── the words around a link ──────────────────────────────────────────────────────────────────────────

def flat(text: object) -> str:
    """``text`` for the word lists: small letters without accents, digits, and one space between two words."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", fold(text if isinstance(text, str) else "")).split())


#: How people write each site's name, in a text that is already :func:`flat`.
_NAMES = {name: re.compile(rf"\b(?:{said})(?![a-z0-9])") for name, said in {
    "youtube": r"you ?tube|yt", "medium": r"medium", "linkedin": r"linked ?in",
    "x": r"twitter|tweets?|tuitei|(?:no|do|pelo|rede|insignia) x",
    "facebook": r"facebook|fb|(?:no|do|pelo) face",
    "instagram": r"instagram|insta", "tiktok": r"tik ?tok", "github": r"git ?hub"}.items()}


def names_in(plain: str) -> "list[str]":
    """The sites that ``plain``, a :func:`flat` text, names, by their keys. GitHub is one of them here."""
    return [name for name, said in _NAMES.items() if said.search(plain)]


#: The words of the language that say nothing beside a link or under a picture. They are read with :func:`filler`.
_FILLER = frozenset({
    "oi", "ola", "opa", "e", "ai", "bom", "boa", "dia", "tarde", "noite", "aqui", "esta", "ta", "segue",
    "seguem", "foi", "feito", "fiz", "pronto", "ok", "certo", "olha", "veja", "por", "favor", "pf",
    "obrigado", "obrigada", "valeu", "meu", "minha", "o", "a", "os", "as", "do", "da", "de", "no", "na",
    "um", "uma", "para", "pra"})
#: What says nothing more beside a LINK, as in «the link of my comment».
_BESIDE_A_LINK = frozenset({
    "link", "links", "comentario", "heroi", "codigo", "com", "junto", "liga", "video", "post"})
#: What somebody says when they hand it in.
_SAYS = re.compile(r"\b(?:insignias?|badges?|missao|missoes|comentei|comentarios?|comentad[oa]"
                   r"|(?:meu|o|do|de|link) link|link (?:do|da|de|para|pra|aqui))\b")


def filler(own_words: "Collection[str]") -> "frozenset[str]":
    """The words that say nothing beside a link or under a picture, as :func:`flat` leaves them. ``own_words`` are
    what people call the assistant by, one word each, however it is written, and they say nothing either. ``()``
    is an assistant with no name. What is not ONE word is a ``ValueError``: no message could ever match it.

    There is no list to read without them. To a rule that forgot them the name of the assistant is something said,
    or, in «my GitHub is <name>», the account of whoever wrote it."""
    read = [flat(word) for word in own_words]
    if isinstance(own_words, str) or any(not word or " " in word for word in read):
        raise ValueError("each of own_words is one word")
    return _FILLER | frozenset(read)


def other_heroes(heroes: "Collection[int]", certain: "Collection[int]", mine: "Optional[int]",
                 registered: "Collection[int]") -> "frozenset[int]":
    """The hero codes in a message that are somebody else's: none when the code of ``mine``, who wrote it, is
    there. The three collections are the ones :func:`step` takes. Ask this of a message with no link."""
    return frozenset() if mine in heroes else frozenset({*(set(heroes) & set(registered)), *certain})


class Step(enum.Enum):
    """What becomes of a message with one link of a site, before anything is read."""

    TAKE = "take"                  # a claim: it is answered by what the link points to
    ASK = "ask"                    # it may be one: ask them in PRIVATE to send it there, and keep nothing
    OTHER_MARK = "other_mark"      # the one hero code in it is not the one of the hero who wrote
    LEAVE = "leave"                # it goes on as if this did not exist


def step(around: str, heroes: "Collection[int]", certain: "Collection[int]", mine: "Optional[int]",
         points: "Optional[Points]", *, room: bool, called: bool, entry: bool, registered: "Collection[int]",
         own_words: "Collection[str]") -> Step:
    """What becomes of a message with one link. ``around`` is what it says beside the link and the hero codes,
    ``heroes`` are those codes and ``certain`` the ones that can be nothing else, as whoever read the message
    found them. ``registered`` are the ones of ``heroes`` that belong to heroes of the company. ``mine`` is
    the hero who wrote. ``points`` is ``None`` for a site whose badge is not given. ``entry``: the room is the
    league's entry group, where a newcomer is sent.

    ``own_words`` are what people call the assistant by, as :func:`filler` takes them. They have no default: to
    leave them out would be to lose, with no sign of it, the claim of whoever greets the assistant.

    With no hero code in the message the answer is the same whoever wrote it, so ``mine`` may be ``None`` and
    nobody has to be looked for when it is :attr:`Step.LEAVE`."""
    just = filler(own_words) | _BESIDE_A_LINK
    if mine in heroes:
        return Step.TAKE
    codes = other_heroes(heroes, certain, mine, registered)
    if len(codes) == 1:
        # In a room the code of another member is talk about them, unless the assistant was called.
        return Step.LEAVE if codes & set(registered) and room and not called else Step.OTHER_MARK
    if codes:
        return Step.LEAVE                                      # a list of people
    words = rest = flat(re.sub(r"@\S+", " ", around))
    for name in _NAMES.values():
        rest = name.sub(" ", rest)
    bare = set(rest.split()) <= just
    says = bare or _SAYS.search(words) is not None
    comment = points is Points.COMMENT
    if not room or called:
        return Step.TAKE if says or (comment and not room) else Step.LEAVE
    if comment and bare:
        return Step.TAKE
    return Step.ASK if entry and says else Step.LEAVE
