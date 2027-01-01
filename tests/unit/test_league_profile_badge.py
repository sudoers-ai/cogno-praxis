"""``league.profile_badge``: what a claim is, whose code a bio has, and what earns the badge.

The cases are generated, and what is expected of each comes from how it was BUILT, never from the code under test.
Every login, league, hero and code is made up.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import itertools
import random
import re
import string
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from cogno_praxis.league import networks, site_lines
from cogno_praxis.league import profile_badge as P
from cogno_praxis.league.keys import email_token, hero_code, make_title_code, read_hero_code
from cogno_praxis.league.profile_badge import Asked, Facts, Judged, Shape, Verdict
from cogno_praxis.league.site_lines import SiteLabels, read_site_lines
from tests.unit._regex_steps import growth, patterns_of

#: The account a league follows, its repository, and the account of another league.
ACCOUNT, REPOSITORY, SECOND = "example-league", "example-league/example-course", "example-guild"


def mark(of: int) -> str:
    """A hero's code as it is shown to be copied: `#LIGA` and six characters."""
    return "#" + hero_code(of).replace("-", "")


def asked(text: object) -> "Asked | None":
    return P.asked(text, own_account=ACCOUNT)


HEROES = [email_token(f"h{n}@example.invalid") for n in range(60)]
OWN, OTHER = HEROES[0], HEROES[1]
SIX = mark(OWN)[5:]


# ── what is of the engine, and what is of a league ───────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    """It imports what reads a text, and the engine's own readers. No network, no log, no clock."""
    tree = ast.parse(Path(P.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module: {a.name for a in n.names} for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | set(froms) == {
        "__future__", "enum", "re", "unicodedata", "collections.abc", "dataclasses", "typing", "urllib.parse",
        "cogno_praxis.league.keys", "cogno_praxis.league.scan", "cogno_praxis.league.networks"}
    assert froms["cogno_praxis.league.networks"] == {"HOSTS"}


def test_the_three_things_a_profile_must_show():
    assert P.EVERYTHING == (P.FOLLOW, P.STAR, P.BIO) == ("follow", "star", "bio")


@pytest.mark.parametrize("function", [P.asked, P.profile_typed], ids=["asked", "profile_typed"])
def test_the_account_of_the_league_is_given_and_has_the_form_of_one(function):
    account = inspect.signature(function).parameters["own_account"]
    assert (account.kind, account.default) == (account.KEYWORD_ONLY, account.empty)
    with pytest.raises(TypeError):
        function("https://github.com/ana-example")
    for wrong in ("", " ", "@example-league", "example-league ", "example-league\n", "example-league/example-course",
                  "https://github.com/example-league", "-league", "a--b", "a" * 40, "\u212aarl", None, 7, ["example"]):
        for text in ("https://github.com/ana-example", "ana-example", "no link", "", None):
            with pytest.raises(ValueError) as refused:
                function(text, own_account=wrong)
            assert str(refused.value) == "own_account is a login, with no @ and no address", "and never which one"


@pytest.mark.parametrize("own, other", [(ACCOUNT, SECOND), (SECOND, ACCOUNT)])
def test_another_league_follows_another_account(own, other):
    """To each of them the account it follows is no claim, however it is written, and the other's is a profile like
    any other."""
    for text in (f"https://github.com/{own}", f"GitHub: {own.upper()}", f"github.com/{own.title()}/"):
        for function in (P.asked, P.profile_typed):
            for account in (own, own.upper()):
                assert function(text, own_account=account) is None
            assert function(text, own_account=other) == Asked(Shape.CLAIM, own, True)
    beside = f"https://github.com/ana-example https://github.com/{own}"
    assert P.asked(beside, own_account=own) == Asked(Shape.CLAIM, "ana-example", True)
    assert P.asked(beside, own_account=other) is None          # two people
    assert P.profile_typed(own, own_account=own) is None
    assert P.profile_typed(own, own_account=other) == Asked(Shape.CLAIM, own, True)


# ── the form of a login ──────────────────────────────────────────────────────────────────────────

LOGINS = [
    ("ana", True), ("a", True), ("Ana-Example-9", True), ("0", True), ("a" * 39, True), ("a" * 40, False),
    ("", False), ("-ana", False), ("ana-", False), ("a--b", False), ("@ana", False), ("ana example", False),
    ("ana/repo", False), ("ana.example", False), ("ana_example", False), ("jos\u00e9", False), ("ana\n", False),
    ("\u212aarl", False), ("\u017fam", False), ("\uff41na", False), ("an\u0430", False), ("ana\u200b", False),
    ("ana\u0660", False), ("..", False), ("%2e", False)]


@pytest.mark.parametrize("login, ok", [*LOGINS, (None, False), (7, False), (b"ana", False), (["ana"], False)], ids=repr)
def test_the_form_of_a_login(login, ok):
    assert P.login_form(login) is ok


def test_a_line_of_a_page_and_a_message_have_one_rule_for_a_login(monkeypatch):
    """The two readers of a login never disagree: there is no second rule."""
    labels = SiteLabels(sponsor="Mentor", github="Code page", nobody="no one")
    for login, ok in LOGINS:
        # The reader of the lines takes the spaces around a value off first.
        login, ok = login.strip(), ok or login == "ana\n"
        assert read_site_lines(f"Code page: {login}", labels).github == (login if ok else ""), login
        assert (P.profile_typed(login, own_account=ACCOUNT) is not None) is ok, login
    assert site_lines.login_form is P.login_form
    heard: "list[str]" = []
    monkeypatch.setattr(site_lines, "login_form", lambda value: bool(heard.append(value)))
    assert read_site_lines("Code page: ana-example", labels).github == "" and heard == ["ana-example"]


# ── what a claim is ──────────────────────────────────────────────────────────────────────────────

URL = "https://github.com/ana-example"
CLAIMS = {
    "https": URL,
    "http and a last slash": "http://github.com/ana-example/",
    "no scheme": "github.com/ana-example",
    "www, no scheme": "www.github.com/ana-example",
    "a tab": "https://www.github.com/ana-example?tab=repositories",
    "a fragment": URL + "#readme",
    "small letters": "HTTPS://GitHub.com/Ana-Example",
    "with an at": "https://github.com/@ana-example",
    "the port of the web": "https://github.com:443/ana-example",
    "the site's line": "GitHub: ana-example",
    "the site's line, a link": "  github :  " + URL,
    "bold": f"*{URL}*",
    "angle brackets": f"<{URL}>",
    "a full stop": URL + ".",
    "an emoji glued to it": URL + "\U0001f64f\U0001f3fd",
    "invisible characters": "\u200b" + URL.replace("-", "\u200b-\u00ad") + "\u2060",
    "full-width characters": "https://github\uff0ecom/\uff41na\uff0dexample",
    "twice": f"{URL} {URL.upper()}/",
    "beside the league's own": f"{URL} https://github.com/{ACCOUNT} https://github.com/{REPOSITORY}",
}


@pytest.mark.parametrize("text", CLAIMS.values(), ids=CLAIMS.keys())
def test_the_link_alone_is_a_claim(text):
    assert asked(text) == Asked(Shape.CLAIM, "ana-example", True)


@pytest.mark.parametrize("text", [
    f"este \u00e9 o meu perfil: {URL}, tchau!", f"perfil:{URL}", f"oi ({URL})", f"{URL} https://example.com/ana",
    f"{URL} e o v\u00eddeo https://youtu.be/a", f"here is my profile {URL}",
    f"\u043f\u0440\u0438\u0432\u0435\u0442 {URL}"])
def test_a_link_inside_a_sentence_is_a_claim_that_is_not_alone(text):
    assert asked(text) == Asked(Shape.CLAIM, "ana-example", False)


REFUSED = {
    "nothing": "", "spaces": "  \n", "no link": "my github", "a bare name": "@ana-example",
    "a name": "ana-example",
    "a repository": URL + "/project", "a deep page": URL + "/project/issues/3",
    "a gist": "https://gist.github.com/ana-example", "a site of pages": "https://ana-example.github.io",
    "raw files": "https://raw.githubusercontent.com/ana-example/x", "the first page": "https://github.com/",
    "no path": "https://github.com", "a page of the site": "https://github.com/explore",
    "a page of the site, capitals": "https://github.com/Customer-Stories",
    "a page of the site, line": "GitHub: explore", "an organisation's page": "https://github.com/orgs/example",
    "the league": f"https://github.com/{ACCOUNT}", "the league, line": f"GitHub: {ACCOUNT}",
    "the league's repository": f"https://github.com/{REPOSITORY}",
    "two people": f"{URL} https://github.com/zeca-example", "another forge": "https://gitlab.com/ana-example",
    "a host that ends otherwise": "https://github.com.evil.invalid/ana-example",
    "a host that begins otherwise": "https://notgithub.com/ana-example",
    "a host with a look-alike letter": "https://g\u0131thub.com/ana-example",
    "a host with a look-alike dot": "https://github\u2024com/ana-example",
    "github in the path": "https://evil.invalid/github.com/ana-example",
    "github in a bare path": "evil.invalid/github.com/ana-example",
    "github in the query": f"https://evil.invalid/?u={URL}",
    "a port": "https://github.com:8443/ana-example", "a port that is none": "https://github.com:x/ana-example",
    "port zero": "https://github.com:0/ana-example",
    "another scheme": "ftp://github.com/ana-example",
    "a line with more": "GitHub: ana-example and more", "a line inside a text": "hi\nGitHub: ana-example",
    "too long": URL + " " + "x" * 4000,
    "a code of the league": f"{URL}\nOS-34RNKF33YS8079G7GGA000000FM8X9W",     # the engine's own example
    "not text": None, "a number": 7, "bytes": URL.encode(),
}


@pytest.mark.parametrize("text", REFUSED.values(), ids=REFUSED.keys())
def test_what_is_no_claim(text):
    assert asked(text) is None


@pytest.mark.parametrize("before", ["?u=", "?a&", "?", "a-", "a.", "a/", "a@"])
@pytest.mark.parametrize("link", [URL, "github.com/ana-example", "www.github.com/ana-example"])
def test_a_link_inside_a_longer_address_is_no_claim(before, link):
    """Nobody who sends the address of another page gives the profile that is written in it."""
    assert asked(f"evil.invalid/{before}{link}") is None
    assert asked(f"evil.invalid/ {link}") is not None, "with a space between them it is a link of its own"


@pytest.mark.parametrize("who", ["a:b@", "a@", "@", ":@"])
def test_a_link_with_credentials_is_no_claim(who):
    """Of this badge or of another, with a hero's code or not. With no scheme it is the address of somebody's mail."""
    for scheme, www, site in itertools.product(
            ("https://", ""), ("www.", ""), ("github.com/ana-example", "youtu.be/abc")):
        link = f"{scheme}{who}{www}{site}"
        assert asked(link) is None and asked(f"{link} {mark(OWN)}") is None
        assert P.profile_typed(link, own_account=ACCOUNT) is None


@pytest.mark.parametrize("name", [
    "ana_example", "-ana", "ana--example", "jos\u00e9", "jose\u0301", "a" * 40, "ana.example", "%61na", "ana\u00ba",
    "ana\u00b2", "\u212aana", "\u017fana", "ana\u2014example",
    "ana-", "ana%", "ana&", "ana=", "ana+", "@@ana"], ids=ascii)
def test_an_address_no_account_can_have(name):
    """Among them the ones that a compatibility form, a lost accent or a lost sign would turn into another person's."""
    assert asked(f"https://github.com/{name}") == Asked(Shape.BAD_LOGIN, "", True)
    assert asked(f"https://github.com/{name} {mark(OWN)}") == Asked(Shape.BAD_LOGIN, "", False, {OWN}, {OWN})


@pytest.mark.parametrize("link", [
    "https://youtu.be/abc", "https://www.youtube.com/@ana", "https://ana.medium.com/text", "https://medium.com/@ana/x",
    "https://www.linkedin.com/posts/ana", "https://lnkd.in/x", "https://x.com/ana/status/1", "https://twitter.com/ana",
    "https://www.facebook.com/ana", "https://m.facebook.com/ana", "https://fb.watch/x",
    "https://www.instagram.com/p/x/", "https://www.tiktok.com/@ana/video/1", "www.tiktok.com/@ana/video/1",
    # Written with no scheme and no `www.`: an application shows them like this, and so people copy them.
    "youtu.be/abc", "youtube.com/watch?v=abc&lc=def", "m.facebook.com/ana", "pt-br.facebook.com/ana",
    "X.com/ana/status/1"])
def test_the_one_link_of_another_site_comes_back_with_what_is_said_beside_it(link):
    """No claim of this badge, whatever is said: the rule of that site reads both (``networks.step``)."""
    for text, alone, codes, words in ((link, True, set(), []), (f"({link})!", True, set(), []),
                                      (f"look {link}", False, set(), ["look"]),
                                      (f"done {link} {mark(OWN)}", False, {OWN}, ["done"])):
        got = asked(text)
        assert got == Asked(Shape.OTHER_NETWORK, "", alone, codes, codes, link, got.around)
        assert re.findall(r"\w+", got.around) == words
    assert asked(f"{link} {link}") == Asked(Shape.OTHER_NETWORK, "", True, link=link), "the same twice is one"
    assert asked(f"{link} https://example.com/x") is None
    assert asked(f"{link} {URL}").shape is Shape.CLAIM
    other = "https://youtu.be/xyz"
    several = asked(f"{link}\n{other} {mark(OWN)} done {link}")
    assert several == Asked(Shape.OTHER_NETWORK, "", False, {OWN}, {OWN}, "", several.around, (link, other))
    assert re.findall(r"\w+", several.around) == ["done"] and "abc" not in repr(several)
    assert asked(f"{link} {other} https://example.com/x") is None is asked(f"{link} {other} https://youtube.com")


def test_a_code_leaves_what_is_said_and_a_word_stays():
    """«A liga sempre…» has the form of a code. Only what can be nothing else is no word of the sentence."""
    link, codes = "https://youtu.be/abc", (f"#LIGA{SIX}", f"LIGA-{SIX}", f"liga {SIX.lower()}")
    for code in codes:
        assert re.findall(r"\w+", asked(f"fiz {code} {link} tudo").around) == ["fiz", "tudo"]
    said = asked(f"a liga sempre foi assim {link}")
    assert len(said.heroes) == 1 and not said.certain and said.around == "a liga sempre foi assim"
    assert "abc" not in repr(said) and "sempre" not in repr(said)


def test_a_message_goes_from_one_rule_to_the_other():
    """What :func:`asked` leaves of a message is what ``networks.step`` takes."""
    ours = {"youtube": ["example-league"]}
    for said, step in (("segue o link", networks.Step.TAKE), ("achei muito legal", networks.Step.LEAVE),
                       (f"achei muito legal {mark(OWN)}", networks.Step.TAKE), (mark(OTHER), networks.Step.OTHER_MARK)):
        got = asked(f"{said} https://youtu.be/abcdefghijk")
        link = networks.read_link(got.link, ours)
        assert networks.step(got.around, got.heroes, got.certain, OWN, link.points, room=False, called=False,
                             entry=False, registered=(), own_words=()) is step


@pytest.mark.parametrize("link", [
    "https://xx.com/ana", "https://youtube.com.evil.invalid/x", "https://youtube.com", "https://notx.com/a",
    "xx.com/ana", "notyoutube.com/abc", "youtube.com.evil.invalid/x", "evil.invalid/youtube.com/x", "youtube.com",
    "the channel youtube.com", "https://youtu.be:8080/abc"])
def test_a_link_of_any_other_site_is_no_claim(link):
    assert asked(link) is None and asked(f"{link} {mark(OWN)}") is None


def test_every_site_of_the_one_table_is_found_in_a_message():
    for host in networks.HOSTS:
        for link in (f"{host}/a", f"www.{host}/a", f"https://m.{host}/a", f"m.{host}/a", host.upper() + "/a"):
            assert asked(f"look: {link}").link == link


def test_a_site_is_added_in_one_place(monkeypatch):
    """A host in the table of ``networks`` is found in a message, and read there, with nothing else written."""
    link = "videos.example/watch?v=abcdefghijk"
    assert not P.LINK.search(link) and networks.read_link(link, {}) is None
    monkeypatch.setitem(networks.HOSTS, "videos.example", "youtube")
    spec = importlib.util.spec_from_file_location("profile_badge_again", P.__file__)
    again = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, again)
    spec.loader.exec_module(again)
    got = again.asked(f"look {link}", own_account=ACCOUNT)
    assert got.shape is again.Shape.OTHER_NETWORK and got.link == link
    assert networks.read_link(got.link, {}).network == "youtube"


def test_the_codes_of_a_claim_are_read_outside_its_links():
    assert asked(f"{URL} {mark(OWN)}").heroes == {OWN}
    assert asked(f"{mark(OWN)}\n{URL}\n{hero_code(OTHER)}").heroes == {OWN, OTHER}
    assert asked(f"{URL}?x={mark(OWN)[1:]}").heroes == frozenset()
    assert not asked(f"{URL} {mark(OTHER)}").alone            # somebody else's code is something said


def test_a_made_up_message_is_read_as_it_was_built():
    rng = random.Random(5)
    words = ("oi", "fiz", "tudo", "here", "my", "perfil", "!", "gracias", "\U0001f64f", "do", "GitHub", "\u4f60\u597d")
    for n in range(4000):
        login = _login(rng)
        link = rng.choice(["https://", "http://", "", "https://www.", "www."]) + "github.com/" \
            + "".join(rng.choice((c, c.upper())) for c in login) + rng.choice(["", "/", "?tab=stars", "/?a=1", "#x"])
        heroes = set(rng.sample(HEROES, rng.choice([0, 0, 1, 1, 2])))
        said, written = rng.sample(words, rng.randint(0, 5)), {h: _written(rng, h) for h in heroes}
        certain = {h for h, text in written.items() if _certain(text)}
        parts = [link, *written.values(), *said]
        rng.shuffle(parts)
        got = asked(rng.choice([" ", "\n", " \n "]).join(parts))
        assert got is not None and (got.shape, got.login) == (Shape.CLAIM, login), n
        assert (got.heroes, got.certain) == (heroes, certain), n
        # The one code beside the link, when it is not the asker's.
        for asking in (*heroes, HEROES[n % 60]):
            alone = certain if len(certain) == 1 and asking not in heroes else {None}
            assert {got.other_code(asking)} == alone, n
        # «GitHub» beside its own link says nothing more, and neither do marks and emoji.
        assert got.alone is (not heroes and not set(said) - {"!", "\U0001f64f", "GitHub"}), n


@pytest.mark.parametrize("typed, login", [
    ("ana-example", "ana-example"), ("  Ana-Example ", "ana-example"),
    (URL, "ana-example"), (f" {URL}/ ", "ana-example"),
    ("github.com/ana-example", "ana-example"), ("GitHub: ana-example", "ana-example")])
def test_what_an_operator_may_type(typed, login):
    assert P.profile_typed(typed, own_account=ACCOUNT) == Asked(Shape.CLAIM, login, True)


@pytest.mark.parametrize("typed", [
    "", " ", "@ana-example", "ana example", "jos\u00e9", ACCOUNT, "explore", f"https://github.com/{ACCOUNT}",
    URL + "/x", f"{URL} hi", f"{URL} https://github.com/zeca-example", "https://youtu.be/x",
    "https://github.com/ana_example", f"{URL} {mark(OWN)}", None, 7, ["ana"]], ids=repr)
def test_what_an_operator_may_not_type(typed):
    assert P.profile_typed(typed, own_account=ACCOUNT) is None


# ── a text, its links and its codes ──────────────────────────────────────────────────────────────

def test_a_text_as_it_is_read():
    assert P.plain("\uff2c\uff29\uff27\uff21\u00a0\u200b7\u2060 \u3000\uff0d") == "LIGA 7  -"
    assert P.plain("ana\u00ba jose\u0301 \u212a \u017f \u00b2") == "ana\u00ba jose\u0301 \u212a \u017f \u00b2"


@pytest.mark.parametrize("link, left", [
    ("https://example.com/a).", "https://example.com/a"), ("example.com/a/", "example.com/a/"),
    ("example.com/?a=", "example.com/?a="), ("example.com/a\U0001f64f\U0001f3fd!", "example.com/a"),
    ("example.com/jose\u0301,", "example.com/jose\u0301"), ("example.com/a*_~", "example.com/a"), ("...", ""), ("", "")])
def test_what_is_written_right_after_a_link_is_not_of_it(link, left):
    assert P.trimmed(link) == left


@pytest.mark.parametrize("text", [
    f"#LIGA{SIX}", f"LIGA{SIX}", f"LIGA-{SIX}", f"liga {SIX.lower()}", f"#liga_{SIX}", f"Liga\u2013{SIX}",
    f"[#LIGA{SIX}]", f"(LIGA-{SIX})", f"dev | #LIGA{SIX} | sp", f"\U0001f98a#LIGA{SIX}\U0001f98a", f"#L\u200bIGA{SIX}",
    f"_#LIGA{SIX}_", f"Liga Example #LIGA{SIX}", f"LIGA{SIX}.", f"\uff03\uff2c\uff29\uff27\uff21{SIX}",
    f"a liga LIGA{SIX}", *(f"#LIGA{sep}{SIX}" for sep in " -_.\u00b7\u00a0\u202f\uff0d"),
    *(f"#LIGA{dash}{SIX}" for dash in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212")], ids=ascii)
def test_a_code_counts_however_it_is_written(text):
    assert P.heroes_in(text) == {OWN}


@pytest.mark.parametrize("text", [
    "", SIX, f"#{SIX}", f"LIGA{SIX}X", f"LIGA{SIX}9", f"xLIGA{SIX}", f"9LIGA{SIX}", f"LIGA{SIX[:5]}",
    f"LIGA{SIX}\u00e9", f"\u00e9LIGA{SIX}", f"LIGA  {SIX}", f"LIGA/{SIX}", f"LIGA{SIX[:3]} {SIX[3:]}", "#LIGAUUUUUU",
    "#LIGA000000", f"aLIGA-{SIX}", f"LIGA-{SIX}a", None, 7, ["LIGA" + SIX]], ids=repr)
def test_what_is_no_code(text):
    assert P.heroes_in(text) == frozenset() == P.certain_in(text)


@pytest.mark.parametrize("text", [
    f"#L\u0131GA{SIX}", f"#LI\u0262A{SIX}", f"#LIG\u0410{SIX}", f"#LIG\u0391{SIX}", "#LIGA\u212aMNPQ7",
    "#LIGA7MNPQ\u212a", "#LIGA\u017f3K4M5", "#LIGA3K4M5\u0660"], ids=ascii)
def test_a_letter_that_only_looks_like_one_writes_no_code(text):
    """A look-alike in a bio is nobody's code: it would be read as the code of whoever it looks like."""
    assert P.heroes_in(text) == frozenset() == P.certain_in(text)
    assert P.heroes_in("#LIGAKMNPQ7") and P.heroes_in("#LIGA7MNPQK")


@pytest.mark.parametrize("six, tagged, bare", [
    ("3K4M5N", True, True), ("KMNPQ7", True, True), ("234567", True, False), ("KMNPQR", True, False),
    ("PYTHON", False, False), ("BRASIL", False, False), ("SEMPRE", True, False), ("3O4KIL", True, True),
    ("KNIGHT", False, False), ("KETTLE", False, False)])                   # one letter a code has not is enough
def test_a_code_that_can_be_nothing_else(six, tagged, bare):
    """For a code nobody has there is no list to look it up in: a word or a number of six is not one, unless it is
    written as it is shown to be copied."""
    of = {read_hero_code("LIGA-" + six)}
    for text in (f"#LIGA{six}", f"dev \uff03liga{six.lower()} sp", f"(#Liga-{six})", f"#L\u200bIGA{six}"):
        assert P.heroes_in(text) == of and P.certain_in(text) == (of if tagged else set()), text
    for text in (f"LIGA{six}", f"me liga {six.lower()}", f"LIGA-{six}", f"# LIGA{six}", f"#dev LIGA{six}"):
        assert P.heroes_in(text) == of and P.certain_in(text) == (of if bare else set()), text


# ── the verdict ──────────────────────────────────────────────────────────────────────────────────

def _login(rng: random.Random) -> str:
    size = rng.randint(1, 20)
    raw = "".join(rng.choice(string.ascii_lowercase + string.digits + "-") for _ in range(size)).strip("-")
    while "--" in raw:
        raw = raw.replace("--", "-")
    return "p" + raw if not raw or raw in P._PAGES or raw == ACCOUNT else raw


def _written(rng: random.Random, of: int) -> str:
    """A hero's code in one of the forms that count."""
    six = hero_code(of)[5:]
    word = rng.choice(["LIGA", "liga", "Liga", "#LIGA", "#liga", "\uff03LIGA"]) \
        + rng.choice(["", "-", " ", "_", "\u2013"])
    return rng.choice(["", "[", "(", "\u200b", "\U0001f98a", "*"]) + word + rng.choice([six, six.lower()]) \
        + rng.choice(["", "]", ")", ".", "\u2060", "\U0001f98a", "*"])


def _certain(written: str) -> bool:
    """Whether what :func:`_written` made can be nothing but a code: a `#` before it, or digits among letters."""
    six = [c for c in written if c.isalnum()][4:]
    return "#" in written or "\uff03" in written or 0 < sum(c.isdigit() for c in six) < 6


def _glued(rng: random.Random, of: int) -> str:
    """The same code spoiled: it counts for nobody."""
    six, glue = hero_code(of)[5:], rng.choice("xZ7\u00e9")
    return rng.choice([f"LIGA{six}{glue}", f"{glue}LIGA{six}", f"LIGA{six[:5]}", f"#{six}", f"LIGA  {six}"])


NOISE = ("dev", "python", "#LIGAPYTHON", "Liga Example", "sp \U0001f98a\U0001f64f", "hero", "@liga", "LIGA", "#LIGA",
         "ligado", "data & AI", "he/she", "caf\u00e9")


def test_a_wrong_hero_never_earns_and_a_doubt_is_never_a_no():
    """24,000 profiles, each judged for a hero. What is expected is known from how the bio was put together."""
    rng = random.Random(6)
    seen = {v: 0 for v in Verdict}
    noise = set().union(*(P.heroes_in(n) for n in NOISE))     # «#LIGAPYTHON» has the form of a code: nobody's
    assert not noise & set(HEROES)
    for n in range(24_000):
        asking = rng.choice(HEROES)
        members = set(rng.sample(HEROES, 40)) | {asking}
        there = {asking} if rng.random() < .6 else set()
        there |= set(rng.sample(HEROES, rng.choice([0, 0, 0, 1, 2])))
        spoiled = rng.sample(HEROES, rng.choice([0, 0, 1])) + ([asking] if rng.random() < .15 else [])
        written = {h: _written(rng, h) for h in there}
        parts = [*written.values(), *(_glued(rng, h) for h in spoiled), *rng.sample(NOISE, rng.randint(0, 3))]
        rng.shuffle(parts)
        bio = rng.choice([" | ", ", ", "\n"]).join(parts)

        def fact(chance: float = .75):
            return None if rng.random() < .08 else rng.random() < chance
        person, follows, starred = fact(.95), fact(), fact()
        read_bio = None if rng.random() < .05 else bio
        beside = rng.random() < .1                            # the message has a code that is not the asker's
        got = P.judge(Facts(person, 1000 + n, read_bio, follows, starred), hero=asking, registered=members,
                      other_code=beside)
        seen[got.verdict] += 1

        read = person is True and read_bio is not None
        others = there & members - {asking}
        nobodys = {h for h in there - members if _certain(written[h])}
        lacking = tuple(k for k, ok in (("follow", follows), ("star", starred), ("bio", asking in there)) if not ok)
        if person is False:
            expected = (Verdict.NOT_FOUND, ())
        elif read and others:
            expected = (Verdict.OTHER_HERO, ())
        elif not (read and asking in there) and (beside or read and nobodys):
            expected = (Verdict.WRONG_CODE, ())
        elif not read or follows is None or starred is None:
            expected = (Verdict.LATER, ())
        elif lacking:
            expected = (Verdict.MISSING, lacking)
        else:
            expected = (Verdict.EARNED, ())
        assert (got.verdict, got.missing) == expected, n
    assert min(seen.values()) > 700, seen                     # every verdict was really reached


STATES = (None, False, True)


@pytest.mark.parametrize("person, follows, starred", list(itertools.product(STATES, repeat=3)), ids=repr)
def test_a_fact_nobody_could_read_is_never_a_no(person, follows, starred):
    """Every combination of the three states: only what was read is said, and only when everything was."""
    for profile, bio in itertools.product((0, 7), (None, "", "dev", mark(OWN), f"{mark(OWN)} dev")):
        got = P.judge(Facts(person, profile, bio, follows, starred), hero=OWN, registered=())
        measured = person is True and profile > 0 and None not in (bio, follows, starred)
        there = bio is not None and mark(OWN) in bio
        if person is False:
            assert got == Judged(Verdict.NOT_FOUND)
        elif not measured:
            assert got == Judged(Verdict.LATER)
        elif follows and starred and there:
            assert got == Judged(Verdict.EARNED)
        else:
            missing = [name for name, ok in (("follow", follows), ("star", starred), ("bio", there)) if ok is False]
            assert got == Judged(Verdict.MISSING, tuple(missing)) and missing


FULL = Facts(True, 7, f"dev {mark(OWN)}", True, True)


def test_the_plain_cases():
    assert P.judge(FULL, hero=OWN, registered=()) == Judged(Verdict.EARNED)
    assert P.judge(FULL, hero=OTHER, registered={OWN}) == Judged(Verdict.OTHER_HERO)
    assert P.judge(Facts(True, 7, "dev", True, True), hero=OWN, registered=()) == Judged(Verdict.MISSING, ("bio",))
    assert P.judge(Facts(True, 7, "", False, False), hero=OWN, registered=()) == Judged(
        Verdict.MISSING, ("follow", "star", "bio"))
    assert P.judge(Facts(), hero=OWN, registered=()) == Judged(Verdict.LATER)


def test_a_code_that_is_not_the_heros_is_told_as_such_and_never_as_a_missing_one():
    """The code comes from the e-mail typed where it was made, and the league knows the one of the certificate. Somebody
    whose two e-mails differ does everything right with a code of nobody here."""
    def judged(bio, *rest, other_code=False, registered=()):
        return P.judge(Facts(True, 7, bio, *rest), hero=OWN, registered=registered, other_code=other_code)
    wrong = Judged(Verdict.WRONG_CODE)
    for rest in ((True, True), (False, False), (None, None)):          # it needs nothing but the bio
        assert judged(f"dev {mark(OTHER)}", *rest) == wrong
        assert judged("dev", *rest, other_code=True) == wrong          # the code came in the message
    assert P.judge(Facts(), hero=OWN, registered=(), other_code=True) == wrong
    assert P.judge(Facts(person=False), hero=OWN, registered=(), other_code=True) == Judged(Verdict.NOT_FOUND)
    # With their own in the bio the badge is theirs, whatever else is written there or in the message.
    assert judged(f"{mark(OWN)} {mark(OTHER)}", True, True, other_code=True) == Judged(Verdict.EARNED)
    assert judged(mark(OWN), False, True, other_code=True) == Judged(Verdict.MISSING, ("follow",))
    # A member's code in the bio stays what it was, and a word of six letters is no code of anybody.
    assert judged(mark(OTHER), True, True, other_code=True, registered={OTHER}) == Judged(Verdict.OTHER_HERO)
    assert judged("dev #LIGAPYTHON, a liga sempre", True, True) == Judged(Verdict.MISSING, ("bio",))


@pytest.mark.parametrize("change", [
    {"profile": 0}, {"profile": -1}, {"profile": True}, {"profile": "7"}, {"profile": 7.0}, {"person": 1},
    {"person": "yes"}, {"follows": 1}, {"follows": "true"}, {"starred": 1}, {"starred": "no"}, {"bio": 7},
    {"bio": f"{mark(OWN)} " + "x" * P.MAX_BIO}], ids=repr)
def test_a_fact_that_is_not_plain_is_not_measured(change):
    facts = Facts(**{**{"person": True, "profile": 7, "bio": mark(OWN), "follows": True, "starred": True}, **change})
    assert P.judge(facts, hero=OWN, registered={OWN, OTHER}) == Judged(Verdict.LATER)


def test_two_heroes_in_one_bio_give_nothing_to_either():
    both = Facts(True, 7, f"{mark(OWN)} {mark(OTHER)}", True, True)
    for asking in (OWN, OTHER):
        assert P.judge(both, hero=asking, registered={OWN, OTHER}).verdict is Verdict.OTHER_HERO
        # A code nobody of the company has is no other hero, and beside their own it says nothing.
        assert P.judge(both, hero=asking, registered={asking}).verdict is Verdict.EARNED


def test_no_record_shows_a_name_a_bio_or_a_code():
    """An object that reaches a log line, or the message of an exception, says nothing of anybody."""
    shown = repr(asked(f"{URL} {mark(OWN)}")) + repr(FULL) + repr(P.judge(FULL, hero=OWN, registered=()))
    for private in ("ana-example", str(OWN), SIX, "dev", "=7"):
        assert private not in shown


def test_a_title_code_is_no_hero_of_a_bio():
    assert P.heroes_in(make_title_code(hero=OWN, title=2, number=5)) == frozenset()


# ── a text at the limit, over it, and of whoever wants ───────────────────────────────────────────

@pytest.mark.parametrize("filler", [" ", "x", "!", "\u200b", "\U0001f64f"], ids=ascii)
def test_a_message_at_the_limit_is_read_and_one_over_it_is_no_claim(filler):
    assert asked(f"{URL} ".ljust(4000, filler)).login == "ana-example"
    assert asked(f"{URL} ".ljust(4001, filler)) is None


def test_a_bio_at_the_limit_is_read_to_its_end_and_one_over_it_is_not_measured():
    assert P.MAX_BIO == 1000
    for size, verdict in ((1000, Verdict.EARNED), (1001, Verdict.LATER)):
        bio = mark(OWN).rjust(size)
        assert P.judge(Facts(True, 7, bio, True, True), hero=OWN, registered=()).verdict is verdict
    # Nothing is said of a longer one, not even whose the codes at its beginning are.
    long = Facts(True, 7, f"{mark(OTHER)} ".ljust(1001), True, True)
    assert P.judge(long, hero=OWN, registered={OTHER}) == Judged(Verdict.LATER)


@pytest.mark.parametrize("name", patterns_of(P))
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds."""
    times, made_of = growth(patterns_of(P)[name])
    assert times < 2.5, made_of


def test_the_count_sees_a_pattern_that_starts_over():
    """What the test above would say of a careless pattern, and of the one it is about without its first look back."""
    assert growth(re.compile(r"[a-z]+!"))[0] > 3
    careless = P.LINK.pattern.replace(r"(?<![\w@./=&?-])", "")
    assert careless != P.LINK.pattern and growth(re.compile(careless, re.IGNORECASE))[0] > 3


def test_a_message_full_of_links_or_of_codes_is_read_once_for_each(monkeypatch):
    counted: "Counter[str]" = Counter()
    monkeypatch.setattr(P, "urlsplit", lambda link: counted.update(["link"]) or urlsplit(link))
    monkeypatch.setattr(P, "read_hero_code", lambda code: counted.update(["code"]) or read_hero_code(code))
    for n in (50, 200):
        links = " ".join(f"youtu.be/{k:04}" for k in range(n))
        counted.clear()
        assert len(asked(links).links) == n and counted == {"link": n}
        assert asked(f"{links} {links.split()[0]}").links == tuple(links.split()) and counted == {"link": 2 * n}
        counted.clear()
        codes = " ".join(mark(hero) for hero in range(1, n + 1))
        # Once for all of them, once for the certain ones and once for what is said beside the link.
        assert len(asked(f"youtu.be/a {codes}").heroes) == n and counted == {"link": 1, "code": 3 * n}
        counted.clear()
        P.judge(Facts(True, 7, codes[:P.MAX_BIO], True, True), hero=OWN, registered=())
        assert counted["code"] <= 2 * P.MAX_BIO // len(mark(1))
