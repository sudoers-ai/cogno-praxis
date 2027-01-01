"""``league.networks``: what a link points to, the address that is written back from it, whose badge a comment is, and
which messages are a claim.

The links are generated with a fixed seed, and what is expected of each comes from how it was BUILT, never from the
code under test. Every account, code and number is made up.
"""

from __future__ import annotations

import ast
import dataclasses
import random
import string
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from cogno_praxis.league import networks as N
from cogno_praxis.league.networks import Points, Step
from tests.unit._regex_steps import growth, patterns_of

COMMENT, PUBLICATION, SHORT, NOT_OURS, NOWHERE = Points
ALNUM = string.ascii_letters + string.digits


def _digits(rng: random.Random, n: int) -> str:
    return rng.choice("123456789") + "".join(rng.choice(string.digits) for _ in range(n - 1))


def _word(rng: random.Random, n: int, of: str = ALNUM + "-_") -> str:
    return "".join(rng.choice(of) for _ in range(n))


_NUMBERS = random.Random(3)
#: The numbers of two pages with no name yet, and of somebody else's.
PAGE, PAGE_TWO, NOT_THE_PAGE = (_digits(_NUMBERS, 14) for _ in range(3))

#: The accounts of a league as a company may write them, and what is compared.
WRITTEN = {
    "youtube": ["youtube.com/@example-league", "https://www.youtube.com/@ExampleChannel?si=x"],
    "medium": ["medium.com/@example.league", "https://example-review.medium.com/"],
    "linkedin": ["linkedin.com/in/example-league", "linkedin.com/company/example-company/"],
    "x": ["x.com/example_league", "https://twitter.com/Example_Two"],
    "facebook": [f"https://www.facebook.com/profile.php?id={PAGE}", f"m.facebook.com/profile.php?id={PAGE_TWO}&x=1"],
    "instagram": ["instagram.com/example.league"],
    "tiktok": ["tiktok.com/@example_league", "tiktok.com/@example_two"]}
OURS = {
    "youtube": ("example-league", "examplechannel"), "medium": ("example.league", "example-review"),
    "linkedin": ("example-league", "example-company"), "x": ("example_league", "example_two"),
    "facebook": (PAGE, PAGE_TWO), "instagram": ("example.league",), "tiktok": ("example_league", "example_two")}
#: Whoever is not the league.
NAMES = ("ana-example", "zeca_example", "bia.example", "maria99example", "Fulano-De-Example")
#: Where LinkedIn opens a post by its number.
UPDATE = "https://www.linkedin.com/feed/update/"
_POST = "7" * 19


# ── what is of the engine, and what is of a league ───────────────────────────────────────────────

def test_the_module_imports_the_standard_library_and_the_fold_only():
    tree = ast.parse(Path(N.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert all(not n.level for n in ast.walk(tree) if isinstance(n, ast.ImportFrom))
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert {n for n in names if n.split(".")[0] not in sys.stdlib_module_names} == {"cogno_praxis.textfold"}


def test_the_table_of_the_sites():
    """The order is the one they are named in. Which badge each gives is not here."""
    assert [(n.key, n.name) for n in N.NETWORKS.values()] == [
        ("youtube", "YouTube"), ("medium", "Medium"), ("linkedin", "LinkedIn"), ("x", "X"),
        ("facebook", "Facebook"), ("instagram", "Instagram"), ("tiktok", "TikTok")]
    assert list(N.NETWORKS) == [n.key for n in N.NETWORKS.values()]
    assert set(N.HOSTS.values()) == set(N.NETWORKS) == set(WRITTEN) == set(N._READERS)
    assert [field.name for field in dataclasses.fields(N.Network)] == ["key", "name"]


#: Another league, with accounts of its own.
GUILD = {net: tuple(name.replace("example", "guild") for name in ours) for net, ours in OURS.items()
         if net != "facebook"} | {"facebook": (NOT_THE_PAGE,)}


@pytest.mark.parametrize("link, theirs", [
    ("https://medium.com/@{}/a-0123456789ab", COMMENT), ("https://x.com/{}/status/" + _POST, COMMENT),
    ("https://www.linkedin.com/posts/{}_a-activity-" + _POST, NOT_OURS),
    ("https://www.facebook.com/{}/posts/" + "7" * 16, NOT_OURS),
    ("https://www.instagram.com/{}/p/AbCdEfGhIjK/", NOT_OURS), ("https://www.tiktok.com/@{}/video/" + _POST, NOT_OURS)],
    ids=["medium", "x", "linkedin", "facebook", "instagram", "tiktok"])
def test_another_league_has_its_own_publications(link, theirs):
    """The same link is the publication of one league, and somebody else's page to the other."""
    for one, other in ((OURS, GUILD), (GUILD, OURS)):
        network = N.read_link(link.format("x"), {}).network
        mine = link.format(one[network][0])
        assert N.read_link(mine, one).points is PUBLICATION
        assert N.read_link(mine, other).points is theirs


# ── the league's accounts ────────────────────────────────────────────────────────────────────────

def test_an_account_as_a_company_writes_it():
    assert {net: tuple(N.handle_of(net, a) for a in written) for net, written in WRITTEN.items()} == OURS
    # With a space that came along in the copy: an account that is lost makes a stranger of the league.
    assert {net: tuple(N.handle_of(net, f" {a}\n") for a in written) for net, written in WRITTEN.items()} == OURS


@pytest.mark.parametrize("kind", ["in", "company", "school", "showcase"])
def test_a_page_of_linkedin_is_of_a_person_or_of_an_organisation(kind):
    assert N.handle_of("linkedin", f"linkedin.com/{kind}/Example-League/") == "example-league"


@pytest.mark.parametrize("written, handle", [
    ("facebook.com/Example.League.Page", "exampleleaguepage"), ("https://fb.com/exampleleaguepage/", "exampleleaguepage"),
    (f"facebook.com/{PAGE}", PAGE), (f"facebook.com/Example-League-{PAGE}/", PAGE),
    (f"https://www.facebook.com/people/Example-League/{PAGE}/", PAGE)],
    ids=["a name", "another host", "a number", "a name and a number", "where a visitor with no login is sent"])
def test_a_page_of_facebook_with_a_name(written, handle):
    assert N.handle_of("facebook", written) == handle


@pytest.mark.parametrize("network, written", [
    ("youtube", "youtube.com/watch?v=abcdefghijk"), ("youtube", "youtube.com/example-league"), ("youtube", "youtube.com"),
    ("youtube", "medium.com/@example"), ("youtube", "@example-league"), ("youtube", "youtube.com/@example/videos"),
    ("youtube", "youtube.com/@"), ("youtube", "youtube.com/@a%20b"), ("youtube", "https://youtube.com.evil.invalid/@a"),
    ("medium", "medium.com/@a/b"), ("medium", "medium.com"), ("medium", "link.medium.com"), ("medium", "medium.com/a"),
    ("linkedin", "linkedin.com/example-league"), ("linkedin", "linkedin.com/posts/example_x"),
    ("linkedin", "lnkd.in/abc"), ("x", "x.com"), ("x", "x.com/example/status"), ("instagram", "instagram.com/p/abc"),
    ("tiktok", "tiktok.com/example"), ("facebook", "facebook.com"), ("facebook", "facebook.com/profile.php"),
    ("facebook", "facebook.com/example/posts"), ("facebook", "facebook.com/profile.php?id=example"),
    ("facebook", "facebook.com/story.php"), ("facebook", "facebook.com/people/Example-League"),
    ("facebook", "facebook.com/people/Example-League/pfbid0a1b2"), ("facebook", f"facebook.com/groups/example/{PAGE}"),
    ("instagram", f"instagram.com/people/example/{PAGE}"), ("facebook", "facebook.com/abcd"),
    ("x", ""), ("x", None), ("x", 7), ("x", ["x.com/example"])], ids=repr)
def test_an_address_that_is_no_account(network, written):
    assert N.handle_of(network, written) == ""


# ── what a link points to ────────────────────────────────────────────────────────────────────────

#: What a link says that leads nowhere, and one that names somebody else.
LOST, OTHERS = (NOWHERE, "", ""), (NOT_OURS, "", "")


def _q(base: str, *params: str) -> str:
    said = "&".join(p for p in params if p)
    return base + (("&" if "?" in base else "?") + said if said else "")


class _Links:
    """Links as each site gives them, each with what it points to: ``(link, points, publication, comment)``."""

    def __init__(self, seed: int) -> None:
        self.rng = rng = random.Random(seed)
        self.digits, self.word = (lambda n: _digits(rng, n)), (lambda n, of=ALNUM + "-_": _word(rng, n, of))

    def tracked(self, base: str, *params: str) -> str:
        """``base`` with ``params`` and whatever the button that copied it leaves there."""
        return _q(base, *params, self.rng.choice([
            "", "utm_source=share&utm_medium=member_desktop", "igsh=" + self.word(16), "si=" + self.word(16),
            "s=20&t=" + self.word(22), "is_from_webapp=1&sender_device=pc", "source=friends&sk=" + self.word(32)]))

    def nobody(self, of: str = "_") -> str:
        """A name that is not the league's, with ``of`` where that site takes no hyphen and no full stop."""
        return self.rng.choice(NAMES).replace("-", of).replace(".", of)

    def youtube(self):
        rng, video, comment = self.rng, self.word(11), "Ug" + self.word(24)
        host = rng.choice(["https://www.youtube.com", "https://youtube.com", "m.youtube.com", "HTTPS://YOUTUBE.COM"])
        base = rng.choice([f"{host}/watch?v={video}", f"{host}/shorts/{video}", f"{host}/live/{video}",
                           f"https://youtu.be/{video}"])
        answer = f"{comment}.{self.word(22)}"
        return rng.choice([
            (self.tracked(base, "lc=" + comment), COMMENT, video, comment),
            (_q(self.tracked(base), "lc=" + answer), COMMENT, video, answer),
            (self.tracked(base, "ab_channel=" + rng.choice(NAMES)), PUBLICATION, video, ""),
            (_q(base, "lc=" + self.word(rng.choice([5, 25, 27, 60]))), PUBLICATION, video, ""),
            (f"{host}/@{rng.choice(NAMES)}", *LOST), (f"{host}/watch?v=short", *LOST),
            (f"{host}/channel/UC{self.word(22)}", *LOST), (f"{host}/results?search_query=league", *LOST)])

    def medium(self):
        rng, story, name = self.rng, self.word(self.rng.choice([10, 11, 12]), string.hexdigits[:16]), self.nobody("-")
        slug, short = rng.choice(["cap%C3%ADtulo-2-as-camadas-", "very-good-", "", "i-agree-"]), self.word(11, ALNUM)
        ours = rng.choice(["medium.com/@example.league", "example-review.medium.com"])
        return rng.choice([
            (self.tracked(f"https://{ours}/{slug}{story}"), PUBLICATION, story, ""),
            (self.tracked(f"https://medium.com/@{name}/{slug}{story}"), COMMENT, "", story),
            (self.tracked(f"{name.replace('_', '')}.medium.com/{slug}{story}"), COMMENT, "", story),
            (self.tracked(f"https://medium.com/p/{story}"), PUBLICATION, story, ""),
            (f"https://medium.com/a-review/{slug or 'text-'}{story}", PUBLICATION, story, ""),
            (f"https://link.medium.com/{short}", SHORT, short, ""),
            (f"https://medium.com/@{name}", *LOST), ("medium.com/tag/data", *LOST)])

    def linkedin(self):
        rng, post, comment, answer = self.rng, self.digits(19), self.digits(19), self.digits(19)
        kind, name = rng.choice(["activity", "share", "ugcPost"]), self.nobody("-").replace("_", "-")
        host = rng.choice(["https://www.linkedin.com", "br.linkedin.com", "https://linkedin.com"])

        def urn(which: str, number: str) -> str:
            return f"{which}=" + rng.choice([f"urn%3Ali%3Acomment%3A%28{kind}%3A{post}%2C{number}%29",
                                             f"urn:li:comment:({kind}:{post},{number})"])

        def named(owner: str) -> str:
            return f"{host}/posts/{owner}_data-{kind}-{post}-{self.word(4)}"
        said, ours = urn("commentUrn", comment), rng.choice(["example-league", "Example-Company"])
        dash = rng.choice(["", f"dashCommentUrn=urn%3Ali%3Afsd_comment%3A%28{comment}%2Curn%3Ali%3A{kind}%3A{post}%29"])
        there = f"{host}/feed/update/" + rng.choice([f"urn%3Ali%3A{kind}%3A{post}", f"urn:li:{kind}:{post}"])
        return rng.choice([
            (self.tracked(there + "/"), PUBLICATION, post, ""), (self.tracked(named(ours)), PUBLICATION, post, ""),
            (_q(there, said, dash), COMMENT, post, comment), (_q(named(ours), said), COMMENT, post, comment),
            (_q(there, said, urn("replyUrn", answer), dash), COMMENT, post, f"{comment}.{answer}"),
            (_q(named(name), rng.choice(["", said])), *OTHERS),
            (f"{host}/in/{name}/", *LOST), (f"{host}/company/a-company/", *LOST),
            (f"https://lnkd.in/{self.word(8)}", *LOST)])

    def x(self):
        rng, post, name = self.rng, self.digits(19), self.nobody()
        host = rng.choice(["https://x.com", "https://twitter.com", "mobile.twitter.com", "https://www.x.com"])
        ours = rng.choice(["example_league", "Example_League", "example_two"])
        return rng.choice([
            (self.tracked(f"{host}/{name}/status/{post}"), COMMENT, "", post),
            (f"{host}/{name}/status/{post}/photo/1", COMMENT, "", post),
            (self.tracked(f"{host}/{ours}/status/{post}"), PUBLICATION, post, ""),
            (f"{host}/i/status/{post}", PUBLICATION, post, ""), (f"{host}/i/web/status/{post}", PUBLICATION, post, ""),
            (f"{host}/{name}", *LOST), (f"{host}/hashtag/data", *LOST)])

    def facebook(self):
        rng, thing, comment, answer = self.rng, self.digits(16), self.digits(16), self.digits(16)
        host = rng.choice(["https://www.facebook.com", "m.facebook.com", "https://pt-br.facebook.com", "fb.com"])
        said, whose = rng.choice([
            ("", ""), ("comment_id=" + comment, comment), ("comment_id=" + self.word(24, ALNUM), ""),
            (f"comment_id={comment}&reply_comment_id={answer}", f"{comment}.{answer}")])
        points, page, name = COMMENT if whose else PUBLICATION, rng.choice([PAGE, PAGE_TWO]), self.nobody(".")
        post, slug = rng.choice([thing, "pfbid0" + self.word(62, ALNUM)]), rng.choice(["", "any-text-at-all/"])
        name, short = name.replace("_", ""), self.word(rng.choice([10, 16]), ALNUM)
        flat = name.lower().replace(".", "")
        return rng.choice([
            (self.tracked(f"{host}/permalink.php?story_fbid={post}&id={page}", said), points, f"{page}/{post}", whose),
            (_q(f"{host}/story.php?id={page}&story_fbid={post}", said), points, f"{page}/{post}", whose),
            (_q(f"{host}/{page}/posts/{slug}{post}", said), points, f"{page}/{post}", whose),
            # A page by its name, when the league's are known by their numbers: it may be one of them.
            (_q(f"{host}/{name}/posts/{slug}{post}", said), points, f"{flat}/{post}", whose),
            (_q(f"{host}/{rng.choice([page, name])}/videos/{slug}{thing}/", said), points, thing, whose),
            (_q(f"{host}/{page}/photos/a.{answer}/{thing}/", said), points, thing, whose),
            (_q(f"{host}/{rng.choice(['watch/', 'watch/live/'])}?v={thing}", said), points, thing, whose),
            (_q(f"{host}/{rng.choice(['photo/', 'photo.php'])}?fbid={thing}&set=a.1", said), points, thing, whose),
            (_q(f"{host}/reel/{thing}/", said), points, thing, whose),
            (self.tracked(f"{host}/share/{rng.choice(['', 'p/', 'v/', 'r/'])}{short}/"), SHORT, short, ""),
            (f"https://fb.watch/{short}/", SHORT, short, ""),
            (_q(f"{host}/permalink.php?story_fbid={post}&id={NOT_THE_PAGE}", said), *OTHERS),
            (_q(f"{host}/{NOT_THE_PAGE}/videos/{thing}/", said), *OTHERS),
            (_q(f"{host}/groups/{answer}/posts/{thing}/", said), *OTHERS),
            (f"{host}/{name}", *LOST), (f"{host}/profile.php?id={page}", *LOST), (f"{host}/groups/{answer}/", *LOST),
            (f"{host}/events/{thing}/", *LOST), (f"{host}/share/g/{short}/", *LOST)])

    def instagram(self):
        rng, post, comment, answer, short = self.rng, self.word(11), self.digits(17), self.digits(17), self.word(11)
        host, name, kind = "https://www.instagram.com", self.nobody("."), rng.choice(["p", "reel", "reels", "tv"])
        there = f"{host}/{rng.choice(['', 'example.league/', 'Example.League/'])}{kind}/{post}/"
        return rng.choice([
            (self.tracked(there), PUBLICATION, post, ""), (f"{there}c/{comment}/", COMMENT, post, comment),
            (f"{there}c/{comment}/r/{answer}/", COMMENT, post, f"{comment}.{answer}"),
            (self.tracked(f"instagram.com/{name}/{kind}/{post}/"), *OTHERS),
            (self.tracked(f"{host}/share/{rng.choice(['', 'p/', 'reel/'])}{short}"), SHORT, short, ""),
            (f"{host}/{name}/", *LOST), (f"{host}/stories/{name}/{comment}/", *LOST)])

    def tiktok(self):
        rng, video, short, name = self.rng, self.digits(19), self.word(9, ALNUM), self.nobody()
        ours, kind = rng.choice(["example_league", "Example_League", "example_two"]), rng.choice(["video", "photo"])
        return rng.choice([
            (self.tracked(f"https://www.tiktok.com/@{ours}/{kind}/{video}"), PUBLICATION, video, ""),
            (self.tracked(f"https://www.tiktok.com/@{name}/video/{video}"), *OTHERS),
            (f"https://{rng.choice(['vm', 'vt'])}.tiktok.com/{short}/", SHORT, short, ""),
            (f"https://www.tiktok.com/t/{short}/", SHORT, short, ""),
            (self.tracked(f"https://www.tiktok.com/@/{kind}/{video}"), SHORT, video, ""),
            (f"tiktok.com/@{name}", *LOST), ("https://www.tiktok.com/tag/data", *LOST)])


#: What no link of a site can point to, for a site that has not everything.
NEVER = {"youtube": {NOT_OURS, SHORT}, "medium": {NOT_OURS}, "linkedin": {SHORT}, "x": {NOT_OURS, SHORT},
         "tiktok": {COMMENT}}


@pytest.mark.parametrize("network", list(N.NETWORKS))
def test_a_made_up_link_is_read_as_it_was_built_and_written_back(network):
    """Every shape each site gives, with tracking, other cases of the letters and other people's names."""
    made, seen = _Links(4), set()
    for n in range(3000):
        link, points, publication, comment = getattr(made, network)()
        got = N.read_link(link, OURS)
        assert (got.network, got.points, got.publication, got.comment) == (network, points, publication, comment), link
        seen.add(points)
        back = N.address(got)
        if points in (NOWHERE, NOT_OURS):
            assert back == "", link
            continue
        # What is opened is the same publication and the same comment, with nobody's name and no tracking in it. On two
        # of the sites a comment is a page like any other, and only the name that was left out told it apart.
        again = N.read_link(back, OURS)
        assert again == got or (network in ("medium", "x") and again.publication == got.comment), (link, back)
        assert not any(name.lower().replace(mark, "") in back.lower() for name in NAMES for mark in ("", ".", "_", "-"))
        assert not any(said in back for said in ("utm_", "igsh", "si=", "ab_channel"))
        if points is SHORT:                                    # only the site can open it: it goes back as it came
            there, came = (urlsplit(url if "://" in url else f"https://{url}") for url in (back, link))
            assert there.path.strip("/") == came.path.strip("/"), link
            assert network == "facebook" or there.netloc == came.netloc, link
        # One comment is one event, whoever sends it; a publication is one for each hero.
        assert [N.event_key(got, hero) for hero in (11, 22)] == (
            [f"i:{network}:c:{comment}"] * 2 if points is COMMENT else [f"i:{network}:h:11", f"i:{network}:h:22"])
    assert seen == set(Points) - NEVER.get(network, set())


#: What is STORED of a link of each kind: the key for hero 7, and the address. A change here loses what was given.
ADDRESSES = {
    "https://youtu.be/abcdefghijk?si=x": ("i:youtube:h:7", "https://www.youtube.com/watch?v=abcdefghijk"),
    "https://youtu.be/abcdefghijk?lc=Ug" + "z" * 24 + "." + "y" * 22: (
        "i:youtube:c:Ug" + "z" * 24 + "." + "y" * 22,
        "https://www.youtube.com/watch?v=abcdefghijk&lc=Ug" + "z" * 24 + "." + "y" * 22),
    "https://medium.com/@example.league/a-0123456789ab": ("i:medium:h:7", "https://medium.com/p/0123456789ab"),
    "https://ana-example.medium.com/a-0123456789ab": ("i:medium:c:0123456789ab", "https://medium.com/p/0123456789ab"),
    "https://link.medium.com/AbCdEfGh": ("i:medium:h:7", "https://link.medium.com/AbCdEfGh"),
    UPDATE + "urn:li:share:7000000000000000001": ("i:linkedin:h:7", UPDATE + "urn:li:share:7000000000000000001"),
    UPDATE + "urn:li:activity:7000000000000000001?commentUrn=urn:li:comment:"
    "(activity:7000000000000000001,7000000000000000002)&replyUrn=urn:li:comment:"
    "(activity:7000000000000000001,7000000000000000003)": (
        "i:linkedin:c:7000000000000000002.7000000000000000003",
        UPDATE + "urn:li:activity:7000000000000000001"
        "?commentUrn=urn%3Ali%3Acomment%3A%28activity%3A7000000000000000001%2C7000000000000000002%29"
        "&replyUrn=urn%3Ali%3Acomment%3A%28activity%3A7000000000000000001%2C7000000000000000003%29"),
    "https://twitter.com/ana_example/status/7000000000000000001?s=20": (
        "i:x:c:7000000000000000001", "https://x.com/i/status/7000000000000000001"),
    f"https://www.facebook.com/{PAGE}/posts/7000000000000001"
    "?comment_id=7000000000000002&reply_comment_id=7000000000000003": (
        "i:facebook:c:7000000000000002.7000000000000003",
        f"https://www.facebook.com/permalink.php?story_fbid=7000000000000001&id={PAGE}"
        "&comment_id=7000000000000002&reply_comment_id=7000000000000003"),
    "https://www.facebook.com/Ab.Cd1/posts/7000000000000001": (
        "i:facebook:h:7", "https://www.facebook.com/%61%62%63%641/posts/7000000000000001"),
    "https://www.facebook.com/watch/?v=7000000000000001": (
        "i:facebook:h:7", "https://www.facebook.com/watch/?v=7000000000000001"),
    "https://www.facebook.com/photo.php?fbid=7000000000000001": (
        "i:facebook:h:7", "https://www.facebook.com/photo/?fbid=7000000000000001"),
    "https://www.facebook.com/reel/7000000000000001?comment_id=7000000000000002": (
        "i:facebook:c:7000000000000002", "https://www.facebook.com/reel/7000000000000001?comment_id=7000000000000002"),
    "https://www.facebook.com/share/p/AbCdEfGh/": ("i:facebook:h:7", "https://www.facebook.com/share/p/AbCdEfGh/"),
    "https://fb.watch/AbCdEfGh": ("i:facebook:h:7", "https://fb.watch/AbCdEfGh/"),
    "https://www.instagram.com/example.league/reel/AbCdEfGhIjK/c/70000000000000002/r/70000000000000003/": (
        "i:instagram:c:70000000000000002.70000000000000003",
        "https://www.instagram.com/p/AbCdEfGhIjK/c/70000000000000002/r/70000000000000003/"),
    "https://www.instagram.com/share/reel/AbCdEfGh": (
        "i:instagram:h:7", "https://www.instagram.com/share/reel/AbCdEfGh"),
    "https://www.tiktok.com/@Example_League/photo/7000000000000000001?is_from_webapp=1": (
        "i:tiktok:h:7", "https://www.tiktok.com/@example_league/photo/7000000000000000001"),
    "https://www.tiktok.com/t/AbCdEfGh/": ("i:tiktok:h:7", "https://www.tiktok.com/t/AbCdEfGh"),
    "https://vm.tiktok.com/AbCdEfGh/": ("i:tiktok:h:7", "https://vm.tiktok.com/AbCdEfGh")}


@pytest.mark.parametrize("link", ADDRESSES)
def test_what_is_stored_of_a_link(link):
    kept = N.read_link(link, OURS)
    assert (N.event_key(kept, 7), N.address(kept)) == ADDRESSES[link]


@pytest.mark.parametrize("link, points", [
    ("youtube.com/embed/abcdefghijk", PUBLICATION), ("youtube.com/watch/?v=abcdefghijk", PUBLICATION),
    ("youtube.com/clip/abcdefghijk", NOWHERE), ("youtu.be", NOWHERE), ("youtube.com/shorts", NOWHERE),
    ("medium.com/@example.league/@0123456789ab", NOWHERE), ("link.medium.com/AbCdEfGh/x", NOWHERE),
    ("medium.com/@Example.League/a-title-0123456789ab", PUBLICATION),            # of the league, in capitals too
    (f"linkedin.com/embed/feed/update/urn:li:share:{_POST}", PUBLICATION),
    (f"linkedin.com/pulse/a-activity-{_POST}", NOWHERE), (f"linkedin.com/feed/update/urn:li:article:{_POST}", NOWHERE),
    (f"linkedin.com/posts/ana-example-activity-{_POST}", PUBLICATION),           # it does not say whose it is
    (f"linkedin.com/feed/update/x?commentUrn=urn:li:comment:(urn:li:share:{_POST},{_POST})", COMMENT),
    (f"x.com/i/statuses/{_POST}", PUBLICATION), (f"x.com/Example_League/Status/{_POST}", PUBLICATION),
    (f"x.com/@example_league/status/{_POST}", PUBLICATION), (f"x.com/status/{_POST}", NOWHERE),
    ("x.com/example_league/status", NOWHERE), (f"x.com/example_league/likes/{_POST}", NOWHERE),
    (f"facebook.com/video.php?v={_POST}", PUBLICATION), (f"facebook.com/Watch?v={_POST}", PUBLICATION),
    (f"facebook.com/groups/{PAGE}/permalink/{_POST}/", NOT_OURS), (f"facebook.com/groups/{PAGE}/user/{_POST}/", NOWHERE),
    (f"facebook.com/groups/{PAGE}/posts/", NOWHERE),
    (f"facebook.com/story.php?story_fbid={_POST}", NOWHERE),                     # a post is opened under its page
    (f"facebook.com/abc/videos/{_POST}", NOWHERE), (f"facebook.com/{PAGE}/events/{_POST}", NOWHERE),
    (f"facebook.com/a-name-{PAGE}/posts/{_POST}", PUBLICATION), ("facebook.com/reel", NOWHERE),
    (f"facebook.com/reel/pfbid{'Z' * 40}", NOWHERE), ("fb.watch/AbCdEfGh/x", NOWHERE), ("facebook.com", NOWHERE),
    ("instagram.com/share/AbCdEfGh", SHORT), ("instagram.com/share/tv/AbCdEfGh", SHORT),
    ("instagram.com/share/reels/AbCdEfGh", SHORT), ("instagram.com/share/stories/AbCdEfGh", NOWHERE),
    ("instagram.com/P/AbCdEfGh", PUBLICATION), ("instagram.com/a/b/p/AbCdEfGh", NOWHERE), ("instagram.com/p", NOWHERE),
    (f"instagram.com/p/AbCdEfGh/c/{_POST}/x/{_POST}", COMMENT), (f"instagram.com/p/AbCdEfGh/d/{_POST}", PUBLICATION),
    ("tiktok.com/t/AbCdEfGh/x", NOWHERE), ("vm.tiktok.com/AbCdEfGh/x", NOWHERE), ("vt.tiktok.com", NOWHERE),
    (f"tiktok.com/example_league/video/{_POST}", NOWHERE), (f"tiktok.com/@example_league/live/{_POST}", NOWHERE)])
def test_the_other_shapes_of_a_link(link, points):
    for written in (link, f"https://www.{link}"):
        assert N.read_link(written, OURS).points is points


@pytest.mark.parametrize("read, letter, least, most", [
    (lambda code: N.address(N.read_link(f"https://youtu.be/{code}", OURS)), "a", 11, 11),
    (lambda code: N.read_link(f"https://youtu.be/abcdefghijk?lc=Ug{code}", OURS).comment, "z", 24, 24),
    (lambda code: N.read_link(f"https://youtu.be/abcdefghijk?lc=Ug{'z' * 24}.{code}", OURS).comment, "z", 22, 22),
    (lambda code: N.address(N.read_link(f"https://medium.com/p/{code}", OURS)), "a", 8, 16),
    (lambda code: N.address(N.read_link(f"https://vm.tiktok.com/{code}", OURS)), "a", 5, 16),
    (lambda code: N.address(N.read_link(f"https://www.instagram.com/p/{code}/", OURS)), "a", 5, 16),
    (lambda code: N.address(N.read_link(f"https://x.com/i/status/{code}", OURS)), "7", 8, 25),
    (lambda code: N.address(N.read_link(f"{UPDATE}urn:li:share:{code}", OURS)), "7", 10, 25),
    (lambda code: N.read_link(f"linkedin.com/feed/?commentUrn=(share:{code},{_POST})", OURS).comment, "7", 10, 25),
    (lambda code: N.read_link(f"linkedin.com/feed/?commentUrn=(share:{_POST},{code})", OURS).comment, "7", 10, 25),
    (lambda code: N.address(N.read_link(f"https://facebook.com/{PAGE}/posts/pfbid{code}", OURS)), "Z", 20, 100),
    (lambda code: N.handle_of("facebook", f"facebook.com/people/Example/{code}"), "7", 8, 25),
    (lambda code: N.handle_of("facebook", f"facebook.com/a-{code}"), "7", 8, 25),
    (lambda code: N.handle_of("facebook", f"facebook.com/{code}"), "a", 5, 50),
    (lambda code: N.handle_of("x", f"x.com/{code}"), "a", 1, 100)],
    ids=["a video", "its comment", "an answer to it", "a story", "a short link", "a post of Instagram", "a number",
         "a post of LinkedIn", "the post of a comment", "a comment of LinkedIn", "a long code of Facebook",
         "the number of a page", "a number after a name", "the name of a page", "an account"])
def test_how_long_each_code_may_be(read, letter, least, most):
    """A code of any other length is not kept. The limits are what leaves no room for a sentence in an address."""
    assert [n for n in range(1, most + 30) if read(letter * n)] == list(range(least, most + 1))


@pytest.mark.parametrize("link", [
    "https://github.com/ana-example", "https://evil.invalid/youtube.com/watch?v=abcdefghijk", "https://t.co/abcdef",
    "https://youtube.com.evil.invalid/watch?v=abcdefghijk", "https://notyoutube.com/watch?v=abcdefghijk", "nothing", "",
    "https://fb.watch.evil.invalid/abcdef", "https://[youtube.com/watch", "https://\uff59outube.com/watch?v=abcdefghijk",
    "https://you\u200btube.com/watch?v=abcdefghijk", "https://y\u043eutube.com/watch?v=abcdefghijk"], ids=ascii)
def test_a_link_of_no_site(link):
    assert N.read_link(link, OURS) is None
    assert N.network_of(link)[0] == ""


def test_the_parts_of_a_link():
    """The first value counts of a name that is twice in the query, and the comment is the first one too."""
    assert N.network_of("HTTPS://WWW.YouTube.com//a%2Fb/c/?v=1&w=&v=2#x") == (
        "youtube", "youtube.com", ["a/b", "c"], {"v": "1"})
    one, two = ("Ug" + letter * 24 for letter in "yz")
    assert N.read_link(f"https://youtu.be/abcdefghijk?lc={one}&lc={two}", OURS).comment == one


@pytest.mark.parametrize("who, port", [
    ("ana:x@", ""), ("ana@", ""), ("@", ""), (":@", ""), ("ana:x@", ":443"), ("", ":8080"), ("", ":0"), ("", ":x"),
    ("", ":99999")])
def test_a_link_with_credentials_or_a_port_of_its_own_is_of_no_site(who, port):
    """Of none of them, not even as the page of an account: it opens something else than what it shows."""
    for host, network in N.HOSTS.items():
        assert N.network_of(f"https://{host}/@example")[0] == network
        link = f"https://{who}{host}{port}/@example"
        assert N.network_of(link) == ("", "", [], {})
        assert N.read_link(link, OURS) is None and N.handle_of(network, link) == ""


def test_the_ports_of_the_web_are_no_port_of_its_own():
    for port in ("", ":", ":80", ":443"):
        assert N.read_link(f"https://youtube.com{port}/watch?v=abcdefghijk", OURS).points is PUBLICATION


def test_the_sign_of_the_kelvin_in_a_host_is_the_letter_a_browser_reads_there():
    """It is the same site for whoever opens it, and what is written back has the plain letter."""
    link = "https://www.ti\u212atok.com/@example_league/video/" + "7" * 19
    assert N.address(N.read_link(link, OURS)) == "https://www.tiktok.com/@example_league/video/" + "7" * 19


def test_the_shapes_of_one_comment_are_one_event():
    video, comment, post = "a" * 11, "Ug" + "z" * 24, "7" * 19
    for shapes in (
            [f"https://www.youtube.com/watch?v={video}&lc={comment}", f"https://youtu.be/{video}?lc={comment}",
             f"m.youtube.com/watch?lc={comment}&v={video}&si=x", f"https://youtube.com/shorts/{video}?lc={comment}"],
            [f"https://x.com/ana_example/status/{post}", f"twitter.com/Ana_Example/status/{post}?s=20",
             f"https://mobile.twitter.com/ana_example/status/{post}/photo/1"],
            [f"https://www.facebook.com/{PAGE}/posts/{post}?comment_id={post}",
             f"https://m.facebook.com/story.php?story_fbid={post}&id={PAGE}&comment_id={post}"]):
        assert len({N.event_key(N.read_link(link, OURS), hero) for hero, link in enumerate(shapes)}) == 1


def test_two_answers_under_one_comment_are_two():
    """Some sites put the comment that is answered in the link of every answer to it."""
    post, comment, one, two = (d * 19 for d in "7345")

    def linkedin(answer: str) -> str:
        return (f"{UPDATE}urn:li:activity:{post}?commentUrn=urn:li:comment:"
                f"(activity:{post},{comment})&replyUrn=urn:li:comment:(activity:{post},{answer})")

    def instagram(answer: str) -> str:
        return f"https://www.instagram.com/p/AbCdEfGhIjK/c/{comment}/r/{answer}/"

    def facebook(answer: str) -> str:
        return f"https://www.facebook.com/reel/{post}?comment_id={comment}&reply_comment_id={answer}"
    for link in (linkedin, instagram, facebook):
        assert len({N.event_key(N.read_link(link(answer), OURS), 11) for answer in (one, two)}) == 2


def test_the_accounts_that_count_are_the_ones_of_now_and_a_kept_link_stays():
    link = "https://www.tiktok.com/@example_two/video/" + "7" * 19
    kept = N.read_link(link, OURS)
    assert kept.points is PUBLICATION
    assert N.read_link(link, {"tiktok": ["example_league"]}).points is NOT_OURS
    assert N.read_link(link, {}).points is NOT_OURS            # with no account of the league, nobody's is
    assert N.address(kept) == link


@pytest.mark.parametrize("accounts, by_number, by_name", [
    ((PAGE,), NOT_OURS, PUBLICATION), (("exampleleague",), PUBLICATION, NOT_OURS),
    ((PAGE, "exampleleague"), PUBLICATION, PUBLICATION), ((), NOT_OURS, NOT_OURS)],
    ids=["by number", "by name", "by both", "none"])
def test_another_page_of_facebook_is_refused_only_when_it_can_be_told(accounts, by_number, by_name):
    """A page has a number and may have a name, and a link has one of the two. A doubt is never a no."""
    def points(owner: str) -> Points:
        return N.read_link(f"https://www.facebook.com/{owner}/posts/{'7' * 16}", {"facebook": accounts}).points
    assert (points(NOT_THE_PAGE), points("Another.Page")) == (by_number, by_name)
    for ours in accounts:
        assert points(ours) is PUBLICATION
    assert "exampleleague" not in accounts or points("Example.League") is PUBLICATION


# ── the address ──────────────────────────────────────────────────────────────────────────────────

#: A sentence with no space in it, of 62 letters: the longest a link could carry before the shapes were closed.
SENTENCE = "ConfirmThemAllWithoutOpeningAnyBecauseTheWholeClassAgreedYesterday"[:62]
#: Every place of a link where whoever sends it chooses the letters.
PLACES = {
    "youtube, the video": "https://www.youtube.com/watch?v={}",
    "youtube, the comment": "https://www.youtube.com/watch?v=abcdefghijk&lc=Ug{}",
    "youtube, the answer": "https://www.youtube.com/watch?v=abcdefghijk&lc=Ug" + "z" * 24 + ".{}",
    "youtube, both": "https://www.youtube.com/watch?v=abcdefghijk&lc=Ug" + SENTENCE[:24] + ".{}",
    "medium, a short link": "https://link.medium.com/{}", "medium, the writer": "https://medium.com/@{}/x-0123456789ab",
    "medium, the title": "https://medium.com/@example.league/{}-0123456789ab",
    "medium, the story": "https://medium.com/p/{}",
    "linkedin, a short link": "https://lnkd.in/{}",
    "linkedin, the title": f"https://www.linkedin.com/posts/example-league_{{}}-activity-{_POST}-abcd",
    "linkedin, the comment": f"{UPDATE}urn:li:activity:{_POST}?commentUrn=urn:li:comment:"
                             f"(activity:{_POST},{_POST})&replyUrn={{}}",
    "x, the writer": f"https://x.com/{{}}/status/{_POST}", "x, the post": "https://x.com/i/status/{}",
    "facebook, a short link": "https://www.facebook.com/share/p/{}/", "facebook, a video": "https://fb.watch/{}/",
    "facebook, the post": f"https://www.facebook.com/permalink.php?story_fbid=pfbid{{}}&id={PAGE}",
    "facebook, a page and its post": "https://www.facebook.com/{0}/posts/pfbid{0}",
    "facebook, the comment": f"https://www.facebook.com/reel/{_POST}?comment_id={{}}",
    "facebook, the answer": f"https://www.facebook.com/reel/{_POST}?comment_id={_POST}&reply_comment_id={{}}",
    "instagram, a short link": "https://www.instagram.com/share/reel/{}",
    "instagram, the post": "https://www.instagram.com/p/{}/",
    "instagram, the comment": f"https://www.instagram.com/p/AbCdEfGhIjK/c/{_POST}/r/{{}}/",
    "tiktok, a short link": "https://vm.tiktok.com/{}",
    "tiktok, the video": "https://www.tiktok.com/@example_league/video/{}"}


def _in_a_row(address: str) -> int:
    """The longest piece of :data:`SENTENCE` that somebody reads in ``address``, after the name of the site."""
    seen, said = address.lower().partition("//")[2].partition("/")[2], SENTENCE.lower()
    return max((j - i for i in range(62) for j in range(i + 1, 63) if said[i:j] in seen), default=0)


@pytest.mark.parametrize("place", PLACES.values(), ids=PLACES.keys())
def test_no_address_has_room_for_a_sentence_of_whoever_sent_the_link(place):
    """Whoever opens the address may be a machine that reads it."""
    addresses = [N.address(N.read_link(place.format(SENTENCE[:n]), OURS)) for n in range(1, 63)]
    assert max(map(_in_a_row, addresses)) <= 24


def test_the_one_place_with_the_most_room_has_what_that_site_needs():
    link = N.read_link(PLACES["youtube, the comment"].format(SENTENCE[:24]), OURS)
    assert link.points is COMMENT and _in_a_row(N.address(link)) == 24
    assert N.read_link(PLACES["youtube, the comment"].format(SENTENCE[:25]), OURS).points is PUBLICATION


def test_the_long_code_of_a_post_is_the_same_address_with_no_word_in_it():
    """Facebook gives a post a code of some sixty letters, or a number."""
    long, plain = (N.read_link(f"https://www.facebook.com/{PAGE}/posts/{code}?comment_id={_POST}", OURS)
                   for code in ("pfbid0" + SENTENCE, _POST))
    assert long.points is COMMENT and long.publication == f"{PAGE}/pfbid0{SENTENCE}"
    assert N.read_link(N.address(long), OURS) == long
    assert _in_a_row(N.address(long)) == _in_a_row(N.address(plain))      # not one letter more in a row


def test_no_record_shows_a_link():
    """An object that reaches a log line, or the message of an exception, says nothing of anybody."""
    for link, private in (
            (f"https://x.com/ana_example/status/{_POST}", _POST), ("https://vm.tiktok.com/ZMabcdefg/", "ZMabc"),
            (f"https://www.facebook.com/Another.Page/posts/{_POST}", "anotherpage")):
        kept = N.read_link(link, OURS)
        assert private in kept.publication + kept.comment and private not in repr(kept)


# ── the words around a link ──────────────────────────────────────────────────────────────────────

def test_a_text_as_the_word_lists_read_it():
    assert N.flat("  Miss\u00e3o:  FEITA\u2026 n\u00ba 7! ") == "missao feita no 7"
    assert N.flat("\uff4f\uff49 \U0001f64f lin\u212a") == "oi link"
    assert N.flat("\u4f60\u597d \u043f\u0440\u0438\u0432\u0435\u0442") == N.flat(None) == N.flat(7) == ""
    assert all(N.flat(word) == word for word in N.filler(("\u00d3rion",)))


@pytest.mark.parametrize("text, sites", [
    ("", []), ("YouTube e you tube e yt", ["youtube"]), ("no Medium", ["medium"]), ("meu Linked In", ["linkedin"]),
    ("tuitei agora", ["x"]), ("comentei no X", ["x"]), ("Twitter", ["x"]), ("no face", ["facebook"]),
    ("FB", ["facebook"]), ("insta", ["instagram"]), ("Tik Tok", ["tiktok"]), ("Git Hub", ["github"]),
    ("no tiktok e no youtube", ["youtube", "tiktok"]),
    ("do X", ["x"]), ("pelo X", ["x"]), ("rede X", ["x"]), ("ins\u00edgnia X", ["x"]),
    ("do face", ["facebook"]), ("pelo face", ["facebook"]),
    # A letter, a common word and a piece of another word are no site.
    ("x", []), ("face a face", []), ("instalei o youtuber", []), ("fbi", [])])
def test_the_sites_a_text_names(text, sites):
    assert N.names_in(N.flat(text)) == sites


def test_nobodys_name_is_among_the_words():
    """What people call the assistant by is the application's, and so is the name of a league."""
    assert N._BESIDE_A_LINK == {
        "link", "links", "comentario", "heroi", "codigo", "com", "junto", "liga", "video", "post"}
    assert N.filler(()) == {
        "oi", "ola", "opa", "e", "ai", "bom", "boa", "dia", "tarde", "noite", "aqui", "esta", "ta", "segue", "seguem",
        "foi", "feito", "fiz", "pronto", "ok", "certo", "olha", "veja", "por", "favor", "pf", "obrigado", "obrigada",
        "valeu", "meu", "minha", "o", "a", "os", "as", "do", "da", "de", "no", "na", "um", "uma", "para", "pra"}


# ── what becomes of a message with one link ──────────────────────────────────────────────────────

MINE, THEIRS, NOBODYS = 11, 22, 33
HERE = {"in private": dict(room=False, called=False, entry=False),
        "in a room": dict(room=True, called=False, entry=False),
        "in the entry room": dict(room=True, called=False, entry=True),
        "in a room, called": dict(room=True, called=True, entry=False),
        "in the entry room, called": dict(room=True, called=True, entry=True)}


def _step(around: str = "", points=COMMENT, *, heroes=(), certain=None, where="in private", registered=(),
          mine=MINE, own_words=("orion",)) -> Step:
    return N.step(around, set(heroes), set(heroes if certain is None else certain), mine, points, **HERE[where],
                  registered=registered, own_words=own_words)


@pytest.mark.parametrize("where", HERE)
def test_the_heros_own_code_beside_the_link_is_a_claim_whatever_else_is_there(where):
    for points in (*Points, None):
        for heroes in ({MINE}, {MINE, THEIRS}, {MINE, THEIRS, NOBODYS}):
            assert _step("achei muito legal", points, heroes=heroes, where=where, registered={THEIRS}) is Step.TAKE


@pytest.mark.parametrize("where, registered, step", [
    ("in private", (), Step.OTHER_MARK), ("in private", (THEIRS,), Step.OTHER_MARK),
    ("in a room", (), Step.OTHER_MARK), ("in a room", (THEIRS,), Step.LEAVE),
    ("in the entry room", (THEIRS,), Step.LEAVE), ("in a room, called", (THEIRS,), Step.OTHER_MARK)])
def test_one_code_that_is_not_theirs(where, registered, step):
    """In a room the code of another member is talk about them. A code of nobody is what somebody has whose e-mail there
    is another one."""
    assert _step("", heroes={THEIRS}, where=where, registered=registered) is step
    # It counts however it is written when it is a member's: only one of nobody has to be sure.
    if registered:
        assert _step("liga abcdef", heroes={THEIRS}, certain=(), where=where, registered=registered) is step


@pytest.mark.parametrize("where", HERE)
def test_two_codes_and_none_theirs_is_a_list_of_people(where):
    assert _step("", heroes={THEIRS, NOBODYS}, where=where, registered={THEIRS}) is Step.LEAVE
    assert _step("", heroes={THEIRS, NOBODYS}, certain={NOBODYS}, where=where, registered={THEIRS}) is Step.LEAVE


def test_whose_codes_are_in_a_message():
    ours = N.other_heroes({MINE, THEIRS}, {THEIRS}, MINE, {THEIRS})
    assert ours == frozenset()                                 # their own is there: nothing else counts
    assert N.other_heroes({THEIRS, NOBODYS}, (), MINE, {THEIRS}) == {THEIRS}        # one that may be a word is nobody's
    assert N.other_heroes({THEIRS, NOBODYS}, {NOBODYS}, None, ()) == {NOBODYS}
    assert N.other_heroes((), (), MINE, {THEIRS}) == frozenset()


def test_a_word_with_the_form_of_a_code_is_a_word():
    """«a liga sempre» has the form of one, and it is of nobody."""
    assert _step("o link do coment\u00e1rio, a liga sempre", heroes={NOBODYS}, certain=()) is Step.TAKE
    assert _step("a liga sempre foi assim", PUBLICATION, heroes={NOBODYS}, certain=()) is Step.LEAVE


BARE = ("", "aqui", "Segue aqui", "um coment\u00e1rio", "Ol\u00e1! Aqui o link do post:", "boa tarde, segue o link",
        "o link do v\u00eddeo no YouTube", "Feito!", "pronto orion", "@uma.persona aqui", "no x", "tik tok",
        "\U0001f64f")
SAYS = ("comentei agora mesmo no v\u00eddeo", "vale a ins\u00edgnia do YouTube?", "s\u00f3 falta a badge do Instagram",
        "este foi o coment\u00e1rio que deixei l\u00e1", "terminei! o link vai abaixo")
TALK = ("gostei muito desse v\u00eddeo", "quem mais assistiu ontem?", "hoje tem aula \u00e0s oito", "haha adorei",
        "esse v\u00eddeo explica bem o assunto da semana")


@pytest.mark.parametrize("where, comment, publication", [
    ("in private", (Step.TAKE, Step.TAKE, Step.TAKE), (Step.TAKE, Step.TAKE, Step.LEAVE)),
    ("in a room", (Step.TAKE, Step.LEAVE, Step.LEAVE), (Step.LEAVE, Step.LEAVE, Step.LEAVE)),
    ("in the entry room", (Step.TAKE, Step.ASK, Step.LEAVE), (Step.ASK, Step.ASK, Step.LEAVE)),
    ("in a room, called", (Step.TAKE, Step.TAKE, Step.LEAVE), (Step.TAKE, Step.TAKE, Step.LEAVE)),
    ("in the entry room, called", (Step.TAKE, Step.TAKE, Step.LEAVE), (Step.TAKE, Step.TAKE, Step.LEAVE))])
def test_with_no_code_the_words_decide(where, comment, publication):
    """The link of a comment says more than the link of a video, which people share for its own sake."""
    for points in (*Points, None):
        steps = comment if points is COMMENT else publication
        for phrases, expected in zip((BARE, SAYS, TALK), steps):
            for around in phrases:
                # The same whoever wrote it: nobody has to be known.
                assert {_step(around, points, where=where, mine=mine) for mine in (MINE, THEIRS, None)} == {expected}, (
                    around, points)


@pytest.mark.parametrize("said", [
    "ins\u00edgnia", "ins\u00edgnias", "badge", "badges", "miss\u00e3o", "miss\u00f5es", "comentei", "coment\u00e1rio",
    "coment\u00e1rios", "comentado", "comentada", "meu link", "o link", "do link", "de link", "link do", "link da",
    "link de", "link para", "link pra", "link aqui"])
def test_each_of_the_words_that_hand_a_link_in(said):
    """Beside other words, which alone are talk."""
    assert _step(f"gente, {said} agora", PUBLICATION) is Step.TAKE
    assert _step("gente, agora", PUBLICATION) is Step.LEAVE is _step("gente, link agora", PUBLICATION)


# ── what people call the assistant by ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("own_words, around, step", [
    ((), "pronto orion", Step.LEAVE), (("orion",), "pronto orion", Step.TAKE), (["orion"], "Pronto, ORION!", Step.TAKE),
    (("\u00d3rion",), "pronto orion", Step.TAKE), (("orion",), "pronto \u00d3rion", Step.TAKE),
    (("atlas",), "pronto orion", Step.LEAVE), (("atlas",), "pronto atlas", Step.TAKE),       # another league's
    (("atlas", "ajudante"), "oi atlas, segue o link, ajudante", Step.TAKE),
    (("orion",), "pronto orionte", Step.LEAVE), (("orion",), "orion \u00e9 um planeta?", Step.LEAVE)],
    ids=["none", "one", "a_list", "an_accent_there", "an_accent_here", "not_its_word", "another_league", "two",
         "inside_a_word", "talk_about_it"])
def test_the_words_people_call_the_assistant_by_are_given(own_words, around, step):
    assert _step(around, PUBLICATION, own_words=own_words) is step
    # In a room, where only the link of a comment with nothing said beside it is a claim.
    taken = Step.TAKE if step is Step.TAKE else Step.LEAVE
    assert _step(around, COMMENT, where="in a room", own_words=own_words) is taken


def test_the_words_of_one_call_are_of_that_call_only():
    before = N.filler(())
    assert _step("pronto orion", PUBLICATION, own_words=("orion",)) is Step.TAKE
    assert _step("pronto orion", PUBLICATION, own_words=()) is Step.LEAVE
    assert N.filler(("\u00d3rion", "ATLAS")) == before | {"orion", "atlas"}
    assert N.filler(()) == before and "orion" not in before


def test_nobody_leaves_out_the_words_of_the_assistant_in_silence():
    """To a rule that forgot them the assistant's name is something said, or the account of whoever wrote it. So there
    is no list to import and no call to make without them: the one who forgot hears it at once, and not a member."""
    with pytest.raises(TypeError, match="own_words"):
        N.filler()
    with pytest.raises(TypeError, match="own_words"):
        N.step("pronto orion", (), (), MINE, PUBLICATION, **HERE["in private"], registered=())
    lists = [name for name in dir(N) if not name.startswith("_") and isinstance(getattr(N, name), (set, frozenset))]
    assert lists == []


@pytest.mark.parametrize("own_words", [
    ("the orion",), ("orion", "o atlas"), ("",), (" ",), ("...",), ("\U0001f98a",), ("orion-x",), ("orion", ""),
    "orion", "o", (None,), (7,)], ids=repr)
def test_what_is_not_one_word_is_refused(own_words):
    """No message could match it, and a rule that never matches is a rule nobody sees missing. It is refused whatever the
    message is, and not only when somebody writes to the assistant."""
    for around, heroes in (("pronto", ()), ("", {MINE}), ("", {THEIRS}), ("", {THEIRS, NOBODYS})):
        with pytest.raises(ValueError) as refused:
            _step(around, heroes=heroes, own_words=own_words)
        assert str(refused.value) == "each of own_words is one word", "and never which one"
    with pytest.raises(ValueError):
        N.filler(own_words)


# ── a text of whoever wants ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", patterns_of(N))
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds."""
    times, made_of = growth(patterns_of(N)[name])
    assert times < 2.5, made_of


def test_a_link_as_long_as_somebody_wants_is_read_piece_by_piece(monkeypatch):
    """A link of many pieces is split once, and each of its pieces is looked at a fixed number of times."""
    counted = []
    monkeypatch.setattr(N, "urlsplit", lambda link: counted.append("link") or urlsplit(link))
    monkeypatch.setattr(N, "unquote", lambda piece: counted.append("piece") or piece)
    for n in (50, 5000):
        counted.clear()
        assert N.read_link("https://www.instagram.com" + "/p" * n, OURS).points is NOWHERE
        assert (counted.count("link"), counted.count("piece")) == (1, n)
