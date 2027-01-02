"""``league.member_accounts``: which account a message gives as its writer's own, what somebody asks about theirs, and
what stays of one that is seen again.

The sentences are put together from a site, a way of saying it and an account, so what is expected of each comes from
how it was BUILT. Every account, name and sentence is made up.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import itertools
import re
from collections import Counter
from pathlib import Path

import pytest

from cogno_praxis.league import member_accounts as M
from cogno_praxis.league.member_accounts import AccountWords, Asks, Given, Said
from cogno_praxis.league.networks import NETWORKS
from tests.unit._regex_steps import growth, patterns_of

G, Y, D, L, X, F, IG, T = "github", "youtube", "medium", "linkedin", "x", "facebook", "instagram", "tiktok"
SAID, SENT, READ = M.SAID, M.SENT, M.READ
DATA = dict(own_account="example-league", examples=("your-login", "sample.name9"), own_words=("orion", "vega"),
            greeted=("orion",))
WORDS = AccountWords(**DATA)
#: Another community, with its own account, its own example and another name for the assistant.
OTHERS = AccountWords(own_account="example-guild", examples=("somebody",), own_words=("atlas",), greeted=("atlas",))
#: The accounts the league publishes from, by their site.
OURS = {IG: ("example_league",), X: ("example_league",), Y: ("example-league",)}


def given(text: object, words: AccountWords = WORDS, ours=OURS, **how) -> Said:
    return M.given(text, words=words, ours=ours, **how)


def read(text: object, words: AccountWords = WORDS, **how) -> "set[tuple[str, str, str]]":
    return {(one.site, one.account, one.strength) for one in given(text, words, **how).accounts}


# ── what is of the engine, and what is of a community ────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    """It imports what reads a text, and the engine's own readers. No network, no log, no clock."""
    tree = ast.parse(Path(M.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module: {a.name for a in n.names} for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | set(froms) == {
        "__future__", "re", "collections.abc", "dataclasses", "typing", "cogno_praxis.textfold",
        "cogno_praxis.league", "cogno_praxis.league._words", "cogno_praxis.league.networks",
        "cogno_praxis.league.scan"}
    assert froms["cogno_praxis.league"] == {"profile_badge"}
    # Only the public names of the two modules whose tables it reads: what they keep to themselves may change there.
    assert not [name for names in froms.values() for name in names if name.startswith("_")]
    assert not re.findall(r"\bgithub\._\w+", Path(M.__file__).read_text(encoding="utf-8"))


def test_the_words_that_are_stored():
    assert M.SITES == {G: "GitHub", **{key: net.name for key, net in NETWORKS.items()}}
    assert M.STRENGTHS == ("sent", "said", "read") == (SENT, SAID, READ)
    assert M.WAYS == ("entry", "private", "room", "badge", "past") == (M.ENTRY, M.PRIVATE, M.ROOM, M.BADGE, M.PAST)
    assert (M.LIST, M.FORGET, M.ALL) == ("list", "forget", "")


def test_everything_of_a_community_is_given_and_nothing_of_it_has_a_default():
    fields = {f.name: f for f in dataclasses.fields(AccountWords) if f.init}
    assert set(fields) == set(DATA) and all(f.kw_only for f in fields.values())
    assert all(f.default is f.default_factory is dataclasses.MISSING for f in fields.values())
    for function, needed in ((M.account_in, ["words"]), (M.given, ["words", "ours"]), (M.asks, ["words"]),
                             (M.merged, ["day", "how", "may_keep"])):
        required = [p.name for p in inspect.signature(function).parameters.values()
                    if p.kind is p.KEYWORD_ONLY and p.default is p.empty]
        assert required == needed, function


WRONG = {
    "own_account": (("", "@example-league", "example-league ", "https://github.com/example-league", "a--b", None, 7,
                     ("a",)),
                    "own_account is a login, with no @ and no address"),
    "examples": ((("your-login", "Your-Login"), ("your login",), ("",), (None,), (7,), ("github.com/your-login",),
                  "ana", None, 7, iter(("your-login",))),
                 "examples: each is an account of a site, in small letters"),
    "own_words": ((("Orion",), ("orion star",), ("",), ("\u00f3rion",), (7,), "orion", None, iter(("orion",))),
                  "own_words: each is one word, in small letters and with no accent"),
    "greeted": ((("Orion",), ("orion star",), ("",), (7,), "orion", None),
                "greeted: each is one word, in small letters and with no accent")}


@pytest.mark.parametrize("field", WRONG)
def test_what_has_the_wrong_form_is_refused_and_not_repeated(field):
    wrongs, said = WRONG[field]
    for wrong in wrongs:
        with pytest.raises(ValueError) as refused:
            AccountWords(**{**DATA, field: wrong})
        assert str(refused.value) == said, "and never which one"


def test_who_is_greeted_is_somebody_the_assistant_is_called_by():
    for greeted in (("atlas",), ("orion", "atlas")):
        with pytest.raises(ValueError, match="^greeted: each is one of own_words$"):
            AccountWords(**{**DATA, "greeted": greeted})


def test_what_was_given_is_kept_once_each_and_does_not_change():
    own, examples = ["orion", "vega", "orion"], ["your-login", "sample.name9"]
    words = AccountWords(**{**DATA, "own_words": own, "examples": examples})
    own.append("atlas")
    examples.append("somebody")
    assert words == WORDS and hash(words) == hash(WORDS) and words.own_words == ("orion", "vega")
    with pytest.raises(dataclasses.FrozenInstanceError):
        words.own_account = "another"


def test_the_same_engine_reads_each_community_by_its_own_data():
    """To each of them its own account and the account of its example are nobody's, and the other's are of somebody."""
    for mine, theirs in ((WORDS, OTHERS), (OTHERS, WORDS)):
        for account in (theirs.own_account, theirs.examples[0]):
            for text in (f"meu GitHub \u00e9 github.com/{account.title()}", f"https://github.com/{account}"):
                assert read(text, mine) and not read(text, theirs), text
            assert M.account_in(f"https://github.com/{account}", words=mine) == (G, account)
            assert M.account_in(f"https://github.com/{account}", words=theirs) is None
        # The assistant's name says nothing beside an account, and is no account.
        (own, other) = (mine.own_words[0], theirs.own_words[0])
        assert given(f"{own}, meu GitHub \u00e9 github.com/ana-example", mine).whole
        assert not given(f"{other}, meu GitHub \u00e9 github.com/ana-example", mine).whole
        assert not read(f"meu GitHub \u00e9 {own}", mine, aloud=True)
        assert read(f"meu GitHub \u00e9 {other}", mine, aloud=True)
        assert M.asks(f"{own}, apague meu GitHub", words=mine) == Asks(M.FORGET, G)
        assert M.asks(f"{other}, apague meu GitHub", words=mine) is None
    # The accounts a league publishes from are its own only.
    for text in ("meu insta \u00e9 @example_league", "https://www.instagram.com/example_league",
                 "minhas redes:\ninsta: @example_league"):
        assert not read(text) and {row[:2] for row in read(text, ours={})} == {(IG, "example_league")}, text
        assert read(text, ours={X: ("example_league",)}), "the one of another site is another's"
    # On GitHub too, when it has more than the one of `own_account`: said, sent alone, or as a plain word.
    for text in ("meu GitHub \u00e9 github.com/exampleguild", "github.com/ExampleGuild",
                 "GitHub: github.com/exampleguild", "meu GitHub \u00e9 exampleguild"):
        for how in ({"aloud": True}, {"aloud": True, "room": True}):
            assert read(text, **how) and not read(text, ours={G: ("exampleguild",)}, **how), text


def test_the_accounts_of_the_league_are_a_collection_for_each_site():
    """In one text, an account inside the league's would be the league's, and an iterator is empty the second time."""
    for text, wrong in itertools.product(("meu insta \u00e9 @league", "bom dia", None),
                                         ("example_league", None, 7, iter(("example_league",)))):
        with pytest.raises(ValueError, match="^ours: the accounts of each site, as a collection$"):
            given(text, ours={X: (), IG: wrong})
    for theirs in ([], ["example_league"], {"example_league"}, frozenset(("example_league",))):
        assert read("meu insta \u00e9 @league", ours={IG: theirs}) == {(IG, "league", SAID)}


def test_a_community_whose_assistant_has_no_name():
    quiet = AccountWords(own_account="example-league", examples=(), own_words=(), greeted=())
    assert read("meu GitHub \u00e9 github.com/ana-example", quiet) == {(G, "ana-example", SAID)}
    assert read("meu GitHub \u00e9 github.com/your-login", quiet) and M.asks("oi, apague meu GitHub", words=quiet)
    assert not M.asks("apague meu", words=quiet) and not read("", quiet)


# ── the address of a person's page ───────────────────────────────────────────────────────────────

#: An account of each site, and how people call the site.
ACCOUNT = {G: "ana-example", Y: "ana-example", D: "ana.example", L: "ana-example-9f8e7d6c", X: "ana_example",
           F: "anaexample9", IG: "ana.example", T: "ana.example"}
CALLED = {G: ("GitHub", "git hub", "git"), Y: ("YouTube", "you tube", "yt"), D: ("Medium",),
          L: ("LinkedIn", "linked in"),
          X: ("X", "twitter"), F: ("Facebook", "face", "fb"), IG: ("Instagram", "insta", "ig"),
          T: ("TikTok", "tik tok")}


def test_an_account_and_the_address_it_is_written_as_are_the_same_thing():
    assert set(ACCOUNT) == set(CALLED) == set(M.SITES)
    written = {site: M.address(site, account) for site, account in ACCOUNT.items()}
    assert written == {
        G: "github.com/ana-example", Y: "youtube.com/@ana-example", D: "medium.com/@ana.example",
        L: "linkedin.com/in/ana-example-9f8e7d6c", X: "x.com/ana_example", F: "facebook.com/anaexample9",
        IG: "instagram.com/ana.example", T: "tiktok.com/@ana.example"}
    for site, account in ACCOUNT.items():
        for link in (written[site], f"https://{written[site]}", f"https://www.{M.address(site, account.upper())}/"):
            assert M.account_in(link, words=WORDS) == (site, account), link
        assert M.is_account(site, account) and not M.is_account(site, account.upper())
        # An address, and nothing else with it: whose it is, in a sentence, is for `given` to say.
        assert M.account_in(f"da Bia, {written[site]}", words=WORDS) is None, site
    # A person of Facebook with no name has a number, which is no path of it.
    assert M.address(F, "9" * 15) == f"facebook.com/profile.php?id={'9' * 15}"
    assert M.account_in(M.address(F, "9" * 15), words=WORDS) == (F, "9" * 15)


@pytest.mark.parametrize("site", [*ACCOUNT, "orkut", "", None], ids=str)
def test_nothing_that_is_no_account_can_pass_for_one(site):
    for value in (None, 7, True, b"ana", ("ana",), "", " ", "ana example", "ana\nexample", "ana\n", "ana@example",
                  "a" * 101, "https://example.com/ana", "ana/example", "\u212aarl", "an\u0430"):
        assert M.is_account(site, value) is False, value
    assert M.is_account(site, "ana99") is (site in ACCOUNT)
    assert M.is_account(site, "ana\u00e99") is (site == L)     # the one site that writes a name with its accents


def test_how_long_an_account_may_be():
    for site, least, most in ((G, 1, 39), (Y, 3, 30), (D, 2, 50), (L, 3, 100), (X, 1, 15), (F, 5, 50), (IG, 1, 30),
                              (T, 2, 24)):
        sizes = (least - 1, least, most, most + 1)
        assert [M.is_account(site, "a" * size) for size in sizes] == [False, True, True, False], site


@pytest.mark.parametrize("link, account", [
    ("https://github.com/Ana-Example?tab=stars", (G, "ana-example")),
    ("https://ana-example.medium.com/", (D, "ana-example")),
    ("https://ana-example.medium.com/about", (D, "ana-example")),
    ("https://www.youtube.com/@ana-example/playlists", (Y, "ana-example")),
    ("https://medium.com/@ana.example/lists", (D, "ana.example")),
    ("https://pt.linkedin.com/in/z%C3%A9-example-4?trk=x", (L, "z\u00e9-example-4")),
    ("https://x.com/ana_example/likes", (X, "ana_example")),
    ("https://www.linkedin.com/in/ana-example/recent-activity/all/", (L, "ana-example")),
    ("https://twitter.com/Ana_Example", (X, "ana_example")),
    ("https://www.facebook.com/ana.example.9", (F, "anaexample9")),
    ("https://www.instagram.com/ana.example/tagged/", (IG, "ana.example")),
    ("https://www.tiktok.com/@ana.example?lang=pt", (T, "ana.example"))])
def test_the_page_of_one_person_gives_the_account_and_nothing_else_of_the_address(link, account):
    assert M.account_in(link, words=WORDS) == account and read(link) == {(*account, SENT)}


NOBODYS = [
    # a thing somebody did, or a part of a page that not everybody has
    "https://github.com/ana-example/course", "https://gist.github.com/ana-example",
    "https://x.com/ana_example/status/123456",
    "https://www.youtube.com/watch?v=abcdefghijk", "https://youtu.be/abcdefghijk",
    "https://www.youtube.com/@ana-example/videos/two",
    "https://www.instagram.com/p/ZyXwVu98765/", "https://www.instagram.com/ana.example/p/ZyXwVu98765/",
    "https://www.facebook.com/ana.example/posts/123456", "https://www.tiktok.com/@ana.example/video/123456",
    "https://medium.com/@ana.example/a-text-0123456789ab", "https://ana-example.medium.com/a-text-0123456789ab",
    "https://www.linkedin.com/posts/ana-example_activity-123456-abcd",
    # a page of the site, of an organisation, or of nobody in particular
    "https://github.com/", "https://github.com/explore", "https://github.com/orgs/example", "https://x.com/home",
    "https://x.com/i",
    "https://www.youtube.com/channel/UCzyxwvutsrqponmlkjihgfe", "https://www.youtube.com/shorts/zyxwvutsrqp",
    "https://www.instagram.com/explore", "https://www.instagram.com/accounts",
    "https://www.facebook.com/groups/example",
    "https://www.facebook.com/marketplace", "https://www.facebook.com/home.php", "https://www.facebook.com/profile.php",
    "https://www.linkedin.com/company/example", "https://www.linkedin.com/in/", "https://medium.com/example-magazine",
    # a short address, which says nothing, and what is no address of a site
    "https://lnkd.in/zyxwvut", "https://vm.tiktok.com/ZMzyxwvu9/", "https://www.facebook.com/share/9ZyXwVuTsR/",
    f"https://{'a:b'}@github.com/ana-example", "https://example.com/ana-example", "ana-example", "",
    # the league's own, and the one of an example
    "https://github.com/example-league", "https://github.com/your-login", "https://www.instagram.com/sample.name9"]


@pytest.mark.parametrize("link", NOBODYS)
def test_an_address_that_is_not_the_page_of_one_person_names_nobody(link):
    assert M.account_in(link, words=WORDS) is None
    for text, room in itertools.product((link, f"meu perfil \u00e9 {link}", f"minhas redes:\n{link}"), (False, True)):
        assert not read(text, room=room), text


# ── what a message gives ─────────────────────────────────────────────────────────────────────────

MINE = ["meu {n} \u00e9 {v}", "Meu {n}: {v}", "MEU {n} \u00c9 {v}", "meu {n} e\u0301 {v}", "o meu {n} \u00e9 o {v}",
        "meu {n} = {v}", "meu {n} -> {v}", "meu {n} e {v}", "este \u00e9 o meu {n} novo: {v}", "{v} \u00e9 o meu {n}",
        "{v} is my {n}", "{v}: mi {n}", "Oi! meu {n} agora \u00e9 {v}", "minha conta no {n} \u00e9 {v}",
        "o endere\u00e7o do meu {n} \u00e9 {v}, valeu", "my {n} is {v}", "my new user on {n}: {v}",
        "mi cuenta de {n} es {v}", "boa noite, meu {n} \u00e9 {v} e hoje falto \u00e0 aula",
        "sobre a prova, meu {n} \u00e9 {v}", "Dados: meu {n} \u00e9 {v}", "Equipe, segue: meu {n} \u00e9 {v}"]
NOT_MINE = ["o {n} da minha prima \u00e9 {v}", "o {n} \u00e9 {v}", "her {n} is {v}", "nosso {n} \u00e9 {v}",
            "teu {n} \u00e9 {v}", "{v} \u00e9 do meu time no {n}", "no meu {n} acompanho {v}",
            "pro meu {n} copiei {v}", "I saw {v} on my {n}", "meu {n} n\u00e3o \u00e9 {v}", "my {n} is not {v}",
            "mi {n} ya no es {v}", "meu {n} era {v}", "my old {n} is {v}", "meu antigo {n} \u00e9 {v}",
            "meu {n} \u00e9 {v}?", "is my {n} {v}?", "esque\u00e7a meu {n}: {v}", "delete my {n} {v}",
            "Caio: meu {n} \u00e9 {v}", "my sister: my {n} is {v}", ": meu {n} \u00e9 {v}",
            "recado do Caio:\nmeu {n} \u00e9 {v}", "ele disse que meu {n} \u00e9 {v}", "she wrote my {n} is {v}",
            "segundo o site meu {n} \u00e9 {v}", "por exemplo, meu {n} \u00e9 {v}", "se meu {n} \u00e9 {v} eu entro",
            "suponha que meu {n} \u00e9 {v}", "write my {n} is {v}", "digite assim: meu {n} \u00e9 {v}",
            "\"meu {n} \u00e9 {v}\"", "\u201cmeu {n} \u00e9 {v}\u201d", "\u2018my {n} is {v}\u2019",
            "\u00abmi {n} es {v}\u00bb", "\"meu {n} \u00e9 {v}", "> meu {n} \u00e9 {v}",
            "[09:41] Caio\nmeu {n} \u00e9 {v}", "09:41 meu {n} \u00e9 {v}",
            "Caio, [2/3/31 9:41 PM]\nmeu {n} \u00e9 {v}", "sigam meu {n} e {v}", "abre meu {n} e o {v}",
            "meu {n} tem um amigo {v}", "gostei do {v} no {n}", "o Caio usa {v}, meu {n}",
            "a turma gosta de {v}: meu {n}"]
# One of these words in the sentence is enough: it was theirs once, somebody else is heard, or it is to be
# forgotten.
NOT_MINE += [f"meu {{n}} \u00e9 {{v}}, {word}" for word in (
    "n\u00e3o", "nunca", "nem", "era", "foi", "antigo", "antiga", "velho", "velha", "ex", "old", "was", "not",
    "isn", "wasn", "no es", "ya no", "disse", "disseram", "falou", "falaram", "mandou", "mandaram", "escreveu",
    "perguntou", "perguntaram", "said", "wrote", "told", "dijo", "escribio", "apague", "apaga", "apagar",
    "esque\u00e7a", "esquece", "esquecer", "remova", "remove", "remover", "exclua", "exclui", "excluir", "tira",
    "tire", "delete", "forget", "borra")]


@pytest.mark.parametrize("site", ACCOUNT)
def test_every_site_is_read_in_every_way_of_saying_it(site):
    account, page = ACCOUNT[site], f"https://{M.address(site, ACCOUNT[site])}"
    for shape, name, value in itertools.product(MINE, CALLED[site], (page, f"@{account}")):
        text = shape.format(n=name, v=value)
        assert read(text) == {(site, account, SAID)}, text
        assert read(text, room=True) == {(site, account, SAID)}, text
    for shape, name, value, how in itertools.product(
            NOT_MINE, CALLED[site], (page, f"@{account}"), ({}, {"room": True}, {"aloud": True})):
        text = shape.format(n=name, v=value)
        assert given(text, **how) == Said(), text


def test_an_account_has_many_names():
    for said in ("meu canal do YouTube \u00e9", "meu canal no youtube:", "meu novo perfil do YouTube \u00e9 o",
                 "my personal page on YouTube is"):
        assert read(f"{said} youtube.com/@ana-example") == {(Y, "ana-example", SAID)}, said
    # «My» and what it is called, with no site: the address says which.
    for said in ("meu perfil", "minha p\u00e1gina", "meu link", "meu endere\u00e7o novo", "my profile",
                 "mi cuenta personal", "meu novo canal"):
        for site, account in ACCOUNT.items():
            text = f"{said}: {M.address(site, account)}"
            assert read(text) == {(site, account, SAID)}, text
        assert not read(f"{said}: @ana.example"), "an «@» of no site"
    assert read(f"meu GitHub \u00e9 {M.address(IG, 'ana.example')}") == set(), "one site said, and another given"


def test_a_name_of_facebook_has_no_dots_and_its_number_has_a_length():
    for name, account in (("ana.example.9", "anaexample9"), ("Ana.Example.9", "anaexample9"),
                          ("1234.56789", "123456789"), ("1234.567", None)):
        assert read(f"meu face \u00e9 @{name}") == ({(F, account, SAID)} if account else set()), name


def test_two_accounts_in_one_message():
    page, other = "github.com/ana-example", "linkedin.com/in/ana-example"
    both = {(G, "ana-example", SAID), (L, "ana-example", SAID)}
    for text in (f"meu GitHub \u00e9 {page} e meu LinkedIn \u00e9 {other}", f"meu git: {page}\nmeu linkedin: {other}",
                 f"meu git e {page}, meu linkedin e {other}", f"my GitHub is {page}; my LinkedIn is {other}",
                 f"minhas redes:\nGitHub: {page}\nLinkedIn: {other}", f"my socials are {page} and {other}",
                 f"mis redes {page} {other}", f"oi minhas contas s\u00e3o:\n{page}\n{other}"):
        assert read(text) == both, text
    # Two of one site, or one of theirs and one more, are a doubt.
    for text in (f"meu GitHub \u00e9 {page}\nmeu GitHub \u00e9 github.com/bia-example",
                 f"meu GitHub \u00e9 {page} ou github.com/bia-example", "meu insta \u00e9 @ana.example, @bia.example",
                 f"GitHub: {page}\nGitHub: github.com/bia-example",
                 f"meu GitHub \u00e9 {page} e o do Caio github.com/bia-example"):
        assert read(text) == set(), text
    the_same = f"meu GitHub \u00e9 https://{page}/"
    another = "meu insta \u00e9 @ana.example\nmeu insta \u00e9 @bia.example"
    for text in (f"meu GitHub \u00e9 {page}\n{the_same}", f"meu GitHub \u00e9 {page}\n{another}"):
        assert read(text) == {(G, "ana-example", SAID)}, text


def test_an_e_with_no_accent_is_and_unless_the_phrase_opens_what_they_say():
    for opens in ("", "oi, ", "bom dia professor, ", "gente ", "correcao: ", "sobre a prova, "):
        for value in ("github.com/ana-example", "@ana-example"):
            expected = {(G, "ana-example", SAID)} if opens != "sobre a prova, " else set()
            assert read(f"{opens}meu git e {value}") == expected, (opens, value)
            for verb in ("\u00e9", "\u00c9", "e\u0301"):                 # the accent may be a character of its own
                assert read(f"{opens}meu git {verb} {value}") == {(G, "ana-example", SAID)}, (opens, value)
    for hands_over in ("segue", "olha", "veja", "anota", "pode anotar", "visitem"):
        assert read(f"{hands_over} meu git e github.com/ana-example") == set(), hands_over
        assert read(f"{hands_over} meu git: github.com/ana-example") == {(G, "ana-example", SAID)}, hands_over
    # After one «e» that is «and», so is the next.
    assert read("visitem meu git e @ana-example, meu insta e @ana.example") == set()
    assert read("visitem meu git e @ana-example, meu insta \u00e9 @ana.example") == {(IG, "ana.example", SAID)}


def test_an_address_in_the_next_line_is_of_the_phrase_that_asks_for_it():
    for said in ("Meu GitHub \u00e9:", "meu git", "o link do meu GitHub \u00e9", "my GitHub is", "meu perfil:\n"):
        assert read(f"{said}\ngithub.com/ana-example") == {(G, "ana-example", SAID)}, said
    for said in ("o GitHub dela \u00e9:", "meu GitHub n\u00e3o \u00e9:", "Caio:\nmeu GitHub \u00e9:",
                 "meu GitHub \u00e9 legal."):
        assert read(f"{said}\ngithub.com/ana-example") == set(), said
    for ends in "?;!.":                                       # the phrase ended, and the address is of no phrase
        assert read(f"esse \u00e9 meu GitHub{ends} github.com/ana-example") == set(), ends


def test_an_address_alone_was_sent_and_nobody_said_whose_it_is():
    for site, account in ACCOUNT.items():
        page, name = M.address(site, account), CALLED[site][0]
        for text in (page, f"oi, segue {page}", f"{name}: {page}", f"{name} {page}", f"{name}: @{account}"):
            assert read(text) == {(site, account, SENT)}, text
            # In a room only GitHub's is taken so: any other is a page that people show one another.
            one = site == G and text.endswith(page) and not text.startswith("oi")
            assert read(text, room=True) == ({(site, account, SENT)} if one else set()), text
        for text in (f"olha {page}", f"veja {page}", f"{page} muito bom", f"conhecem {page}?", f"oi\n{page}\n?"):
            assert read(text) == set(), text
        # Asked, it is nobody's. Only GitHub's own reader takes the sign for the end of the address.
        assert read(f"{page}?") == ({(site, account, SENT)} if site == G else set()), page
    listed = "github.com/ana-example\nlinkedin.com/in/ana-example"
    for text in (listed, f"{listed}, @ana.example"):                          # an «@» of no site says nothing
        assert read(text) == {(G, "ana-example", SENT), (L, "ana-example", SENT)}, text
        assert read(text, room=True) == set(), text
    assert read(f"minhas redes:\n{listed}", room=True) == {(G, "ana-example", SAID), (L, "ana-example", SAID)}
    assert read(listed.replace("\n", "\nminhas redes:\n")) == set(), "what came before it is of nobody"
    for text in ("@ana.example", "@ana.example meu GitHub", "ana-example", "insta",
                 *(f"{name}@example.com" for names in CALLED.values() for name in names)):      # an e-mail address
        assert read(text) == read(text, room=True) == set(), text


def test_in_a_room_an_at_beside_the_phrase_may_be_somebody_being_called():
    for text in ("meu insta @ana.example", "segue meu insta @ana.example", "my insta, @ana.example"):
        assert read(text) == {(IG, "ana.example", SAID)} and read(text, room=True) == set(), text
    for text in ("meu insta \u00e9 @ana.example", "meu insta: @ana.example", "@vega meu insta \u00e9 @ana.example",
                 "my insta is @ana.example"):
        assert read(text, room=True) == {(IG, "ana.example", SAID)}, text
    assert read("@vega meu git github.com/ana-example", room=True) == {(G, "ana-example", SAID)}


ALOUD = ["meu GitHub \u00e9 {}", "meu git hub: {}", "oi, meu GitHub \u00e9 {}!",
         "meu usu\u00e1rio do GitHub \u00e9 {}", "my GitHub is {}", "mi GitHub es {}", "meu GitHub e {}"]


def test_a_plain_word_is_a_name_only_where_the_person_reads_back_what_was_kept():
    for shape in ALOUD:
        text = shape.format("anaexample")
        assert given(text, aloud=True) == Said((Given(G, "anaexample", SAID, True),), True), text
        assert read(text) == read(text, room=True) == set(), text
        for word in ("privado", "novo", "lindo", "fechada", "bloqueado", "hackeado", "dele", "oficial", "private",
                     "cerrado", "online", "vega", "obrigada", "your-login", "example-league"):
            assert read(shape.format(word), aloud=True) == set(), (shape, word)
    for text in ("meu insta \u00e9 ana.example", "meu x \u00e9 anaexample", "meu face \u00e9 anaexample",
                 "meu GitHub \u00e9 anaexample?", "meu GitHub n\u00e3o \u00e9 anaexample",
                 "meu GitHub \u00e9 muito completo", "meu GitHub \u00e9\nanaexample", "meu GitHub \u00e9 a",
                 "se meu GitHub \u00e9 anaexample", "Caio: meu GitHub \u00e9 anaexample",
                 "o Caio disse, meu GitHub \u00e9 anaexample", "n\u00e3o, meu GitHub \u00e9 anaexample",
                 "o GitHub dela \u00e9 anaexample", "abre meu GitHub e comenta",
                 "meu GitHub \u00e9 anaexample. E o seu"):
        expected = {(IG, "ana.example", SAID)} if "insta" in text else set()      # «my x is ten» is no account of X
        assert read(text, aloud=True) == expected, text
    # A word is never read beside an address: what the address says is enough.
    assert read("meu insta \u00e9 anaexample github.com/ana-example", aloud=True) == set()


def test_only_a_message_that_says_nothing_else_is_answered_with_what_was_kept():
    page = "github.com/ana-example"
    for text in (f"meu GitHub \u00e9 {page}", f"oi professora, tudo bem, meu GitHub novo \u00e9 {page}, obrigada",
                 f"{page} \u00e9 o meu GitHub", page, f"Meu GitHub:\n{page}",
                 f"minhas redes:\nGitHub: {page}\ninsta: @ana.example", f"hi, my GitHub is {page} thanks",
                 f"Orion, pode anotar: meu GitHub \u00e9 {page}",
                 f"meu GitHub \u00e9 {page} e meu insta \u00e9 @ana.example"):
        assert given(text).accounts and given(text).whole, text
    for text in (f"meu GitHub \u00e9 {page}, falta a prova", f"meu GitHub \u00e9 {page}. Que dia \u00e9 a aula?",
                 f"meu GitHub \u00e9 {page}\n{page}/curso", f"Atlas, meu GitHub \u00e9 {page}",
                 f"meu GitHub \u00e9 {page} e o Caio veio"):
        assert given(text).accounts and not given(text).whole, text


def test_who_speaks_before_a_colon():
    page = "github.com/ana-example"
    for before in ("Oi", "Orion", "Segue", "Dados", "Meus links", "Bom dia, equipe", "1", "Meu GitHub", "Correcao",
                   "Here is my link"):
        assert read(f"{before}: meu GitHub \u00e9 {page}") == {(G, "ana-example", SAID)}, before
    for before in ("Caio", "Atlas", "A resposta", "123", "", "Example", "Texto do professor", "oi Caio"):
        for end in (" ", "\n"):
            assert read(f"{before}:{end}meu GitHub \u00e9 {page}") == set(), before
    # From there on the words are theirs, to the end of the message.
    assert read(f"Caio:\nbom dia.\nmeu GitHub \u00e9 {page}") == set()
    assert read(f"meu GitHub \u00e9 {page}\nCaio:\nmeu insta \u00e9 @bia.example") == {(G, "ana-example", SAID)}


def test_a_message_that_is_not_read():
    said = "meu GitHub \u00e9 github.com/ana-example"
    for value in (None, 7, b"meu GitHub", [said], "", "   ", "\n"):
        assert given(value) == Said() and M.asks(value, words=WORDS) is None, value
    assert read(said)
    assert not read(f"{said}\nOS-34RNKF33YS8079G7GGA000000FM8X9W")      # a code of the league, its own example
    for size, there in ((4000, True), (4001, False)):
        assert bool(read(f"{said}\n".ljust(size, "x"))) is there


def test_a_character_that_looks_like_another_or_like_none():
    """A full-width one is the plain one, a space that does not break is a space, and one nobody sees is not there."""
    for odd in ("meu insta \u00e9 \uff20ana.example", "meu insta \u00e9 @ana\u200b.example",
                "meu\u00a0insta: @ana.example", "meu in\u200bsta \u00e9 @ana.example",
                "\uff4d\uff45\uff55 insta \u00e9 @ana.example"):
        assert read(odd) == {(IG, "ana.example", SAID)}, ascii(odd)
    assert read("meu insta \u00e9 @an\u0430.example") == set(), "a letter of another alphabet is no letter of these"


def test_a_message_has_room_for_so_many_addresses():
    said = "\nmeu GitHub \u00e9 github.com/ana-example"
    for many, there in ((199, True), (200, False)):
        assert bool(read("github.com/b " * many + said)) is there, many
    assert read("@b " * 900 + said), "the addresses take their places first"


def test_a_character_no_keyboard_writes_stands_for_nothing():
    """While a message is read, each address in it is one of these. One that was typed is none of them."""
    page = "github.com/ana-example"
    for odd in ("\ue000", "\ue001", "\uf8ff"):
        for text in (f"meu GitHub \u00e9 {odd}", f"{odd} {page} meu GitHub \u00e9 {odd}",
                     f"{page} veja, meu GitHub \u00e9 {odd}"):
            assert read(text) == set(), ascii(text)
    assert read(f"meu GitHub \u00e9 \ue000{page}") == {(G, "ana-example", SAID)}


# ── what somebody asks ───────────────────────────────────────────────────────────────────────────

ASKED = {
    M.LIST: ["qual \u00e9 o meu {}?", "Qual meu {}", "voc\u00ea sabe o meu {}?", "vc guardou meu {}",
             "what is my {}?", "do you have my {}?", "cu\u00e1l es mi {}?", "tu tienes mi {}",
             "qual \u00e9 o meu link do {} que voc\u00ea tem aqui?", "which is my {} you have here?"],
    M.FORGET: ["apague meu {}", "pode deletar o meu {}?", "quero que esque\u00e7a o meu {}",
               "remova meu {} por favor", "please forget my {}", "could you delete my {}", "i want to delete my {}",
               "quiero borrar mi {}", "esse n\u00e3o \u00e9 o meu {}",
               "essa n\u00e3o \u00e9 mais a minha conta do {}", "that is not my {} anymore", "ese no es mi {}",
               "exclua a minha conta do {}", "tira meu {}"]}


@pytest.mark.parametrize("what", ASKED)
def test_what_a_whole_message_asks_about_ones_own(what):
    for shape in ASKED[what]:
        for site, names in CALLED.items():
            for name in names:
                for text in (shape.format(name), f"oi, por favor {shape.format(name)}",
                             f"Orion, {shape.format(name.upper())}"):
                    assert M.asks(text, words=WORDS) == Asks(what, site), text
                    assert not given(text, aloud=True).accounts, "who asks gives no account"
    for shape in ("quais s\u00e3o as minhas {}?", "voc\u00ea tem todas as minhas {}",
                  "what are my {}") if what == M.LIST else (
            "apague todas as minhas {}", "delete all my {} please"):
        for every in ("redes", "redes sociais", "perfis", "socials", "social networks"):
            assert M.asks(shape.format(every), words=WORDS) == Asks(what, M.ALL), (shape, every)


@pytest.mark.parametrize("text", [
    "apague o GitHub", "apague o GitHub da Bia", "apague meu", "apague minha conta", "quais contas vencem hoje?",
    "qual \u00e9 o GitHub da turma?", "como apago meu GitHub?", "n\u00e3o apague meu GitHub", "apaguei meu GitHub",
    "meu GitHub \u00e9 github.com/ana-example", "quero meu GitHub", "apague meu GitHub amanh\u00e3",
    "caio, apague meu GitHub", "esse GitHub n\u00e3o \u00e9 meu", "isso n\u00e3o \u00e9 meu", "what is GitHub?",
    "meu GitHub", "vega, qual \u00e9 o meu GitHub", "qual \u00e9 o meu x da quest\u00e3o"])
def test_what_asks_for_something_else_goes_on(text):
    assert M.asks(text, words=WORDS) is None


def test_a_question_at_the_limit_is_read_and_one_over_it_is_not():
    for size, there in ((160, True), (161, False)):
        assert (M.asks("apague meu GitHub".ljust(size, "!"), words=WORDS) is not None) is there


# ── what stays ───────────────────────────────────────────────────────────────────────────────────

DAYS = ("2031-03-01", "2031-03-02", "2031-03-03")


def merged(kept, seen, day=DAYS[1], how=M.PRIVATE, may_keep=lambda site: True):
    return M.merged(kept, seen, day=day, how=how, may_keep=may_keep)


def test_what_stays_of_an_account_that_is_seen_again():
    """Every card there can be, every account that can be given and every door, against the rule said in words."""
    every = itertools.product(("ana", "bia"), M.STRENGTHS, M.WAYS, DAYS, DAYS)
    cards = [{"rev": 3, "account": account, "strength": strength, "how": how, "first": first, "last": last, "note": 7}
             for account, strength, how, first, last in every if first <= last]
    reached: "Counter[str]" = Counter()
    for card, strength, word, how, day in itertools.product(cards, M.STRENGTHS, (False, True), M.WAYS, DAYS):
        before, got = dict(card), merged(card, Given(G, "ana", strength, word), day, how)
        new = {"account": "ana", "strength": strength, "how": how, "first": day, "last": day}
        if card["account"] == "ana":
            stronger = M.STRENGTHS.index(strength) > M.STRENGTHS.index(card["strength"])
            stays = {**card, "first": min(card["first"], day), "last": max(card["last"], day)} | (
                {"strength": strength, "how": how} if stronger else {})
            stays.pop("rev")
            expected = None if stays == {k: v for k, v in card.items() if k != "rev"} else stays
        else:
            expected = None if word or (strength == SENT and card["strength"] != SENT) else new
        assert got == expected and card == before, "and the card itself does not change"
        reached["as it is" if got is None else "seen again" if "note" in got else "another"] += 1
        # A card with nothing in it takes any of them, and one they had forgotten only their own word.
        for empty in ({}, {"rev": 3}, {"account": ""}):
            assert merged(empty, Given(G, "ana", strength, word), day, how) == new
        theirs = strength == SAID and how in (M.PRIVATE, M.ROOM)
        for gone in ({"rev": 3, "removed": DAYS[0]}, {**card, "removed": DAYS[0]}):
            assert merged(gone, Given(G, "ana", strength, word), day, how) == (new if theirs else None)
    assert min(reached.values()) > 1000 and len(reached) == 3, reached


def test_who_may_have_one_kept_is_asked_of_the_company():
    asked: "list[str]" = []
    for answer, kept in ((True, True), (False, False), (None, False), (1, False), ("yes", False), ([True], False)):
        for site in M.SITES:
            got = merged({}, Given(site, "ana99", SAID), may_keep=lambda of: asked.append(of) or answer)
            assert (got is not None) is kept, answer
            assert merged({"account": "bia99", "strength": SENT, "how": M.ROOM, "first": DAYS[0], "last": DAYS[0]},
                          Given(site, "ana99", SAID), may_keep=lambda of: answer) is None or kept
    assert asked == [*M.SITES] * 6
    # A company that keeps GitHub's of anybody, and the others' of adults.
    for adult in (True, False):
        kept_of = [site for site in M.SITES if merged({}, Given(site, "ana99"), may_keep=lambda of: of == G or adult)]
        assert kept_of == ([*M.SITES] if adult else [G])


def test_a_word_that_is_never_stored_is_refused():
    for seen, how in ((Given(G, "ana"), "email"), (Given(G, "ana"), ""), (Given(G, "ana"), None),
                      (Given(G, "ana", "sure"), M.PRIVATE)):
        with pytest.raises(ValueError, match="^how is one of WAYS, and a strength one of STRENGTHS$"):
            merged({}, seen, how=how)


# ── an account is a person's ─────────────────────────────────────────────────────────────────────

def test_no_record_shows_an_account():
    got = given("meu GitHub \u00e9 github.com/ana-example e meu insta \u00e9 @ana.example")
    assert len(got.accounts) == 2 and repr(got) == (
        "Said(accounts=(Given(site='github', strength='said', word=False),"
        " Given(site='instagram', strength='said', word=False)), whole=True)")
    assert "ana" not in repr(M._Value(G, "ana-example")) and "_lists" not in repr(WORDS)


# ── the work ─────────────────────────────────────────────────────────────────────────────────────

PATTERNS = {**patterns_of(M), **{f"{name} {n}": one for name, value in vars(M).items() if isinstance(value, tuple)
                                 for n, one in enumerate(value) if isinstance(one, re.Pattern)},
            **{f"question {n}": shape for n, (_what, shape) in enumerate(WORDS._lists.questions)}}
V = "\ue000"
HOSTILE = [("", unit, tail) for tail in ("", "x") for unit in (
    "meu ", "meu git ", f"meu git e {V} ", "link do meu ", "meu link do ", f"{V} ", f"{V} e ", "a, ", "a : ", ", se ",
    "se a ", "oi ", "por favor ", "qual meu ", "apague meu ", "[1/1/31 ", "\u201c", "\"", "a. ", "git: ",
    "minhas redes ")] + [
    ("meu git ", "e ", "x"), ("meu git ", ": ", "x"), ("meu git", " novo", "x"), ("meu", " link do", " x"),
    (f"{V} ", "e ", "x"), ("se ", "que ", "x"),
    ("apague meu ", "link do ", "x"), ("qual ", "meu ", "git"), ("[1/1/31]", " ", "x"), ("aaa", "!", "x"),
    ("minhas redes ", "a ", "x")]


@pytest.mark.parametrize("name", PATTERNS)
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds."""
    times, made_of = growth(PATTERNS[name], also=HOSTILE)
    assert times < 2.5, made_of


def test_a_message_full_of_addresses_reads_each_of_them_once(monkeypatch):
    counted: "Counter[str]" = Counter()
    read_it = M.account_in
    monkeypatch.setattr(M, "account_in", lambda link, *, words: counted.update([link]) or read_it(link, words=words))
    for n in (30, 120):
        counted.clear()
        given("\n".join(f"meu GitHub \u00e9 github.com/a{k}" for k in range(n)))
        assert len(counted) == n and set(counted.values()) == {1}
