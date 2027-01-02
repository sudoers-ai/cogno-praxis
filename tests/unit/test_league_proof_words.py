"""``league.proof_words``: what a message with no link says of a badge, for any community.

A message is put together from what it is expected to be, so what is expected of it comes from how it was BUILT and
never from the code under test. Every community, word, title, label and name is made up.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import itertools
import re
from pathlib import Path

import pytest

from cogno_praxis.league import proof_words as W
from cogno_praxis.league.networks import flat
from cogno_praxis.league.proof_words import About, ProofWords, Told
from tests.unit._regex_steps import growth, patterns_of

PHOTO, FILE, CLIP = "[photo from the contact]", "[file from the contact]", "[clip from the contact]"
DATA = dict(
    picture=PHOTO, media=(FILE, CLIP), own_words=("orion", "vega"), community=("guilda",), wide=("lanterna",),
    story=("cronica",), titles=("farol vazio", "mapa de sal", "cronica da baia"),
    chapter_numbers=("1", "2", "um", "dois"), chapter_count=("3", "tres"), chapter_of=("guilda", "almanaque"))
GUILD = ProofWords(**DATA)
#: Another community, with a longer story, names of more than one word and another label.
CLUB = ProofWords(
    picture="[imagem]", media=(), own_words=("atlas",), community=("clube do mapa",), wide=("bussola",),
    story=("cantiga do norte",), titles=("varanda de vidro",), chapter_numbers=("1", "2", "3", "4", "vinte e um"),
    chapter_count=("22", "vinte e dois"), chapter_of=("clube",))
NOBODY = ProofWords(picture="[imagem]", **{name: () for name in DATA if name != "picture"})

MISSION, CHAPTER = Told(About.MISSION, "youtube"), Told(About.CHAPTER)


def badge(network: str = "") -> Told:
    return Told(About.BADGE, network)


def told(text: object, *, names=(), **how) -> "Told | None":
    return W.told(text, words=GUILD, names=names, **how)


def wordless(text: str, words: ProofWords = GUILD, names=()) -> bool:
    return W.wordless(text, words=words, names=names)


def photo(caption: str, shown: str = "", label: str = PHOTO) -> str:
    return f"{caption}\n{label} {shown}"


# ── what is of the engine, and what is of a community ────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    """It imports what reads a text, and the engine's own readers. No network, no log, no clock."""
    tree = ast.parse(Path(W.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module: {a.name for a in n.names} for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | set(froms) == {
        "__future__", "enum", "re", "collections.abc", "dataclasses", "typing", "cogno_praxis.league._words",
        "cogno_praxis.league.networks", "cogno_praxis.league.scan"}
    assert froms["cogno_praxis.league.networks"] == {"filler", "flat", "names_in"}


FUNCTIONS = (W.told, W.typed, W.burst, W.wordless, W.refused_but_ours, W.answered_when_refused, W.question_in)


def test_everything_of_a_community_is_given_and_nothing_of_it_has_a_default():
    fields = {f.name: f for f in dataclasses.fields(ProofWords) if f.init}
    assert set(fields) == set(DATA) and all(f.kw_only for f in fields.values())
    assert all(f.default is f.default_factory is dataclasses.MISSING for f in fields.values())
    for name in DATA:
        with pytest.raises(TypeError):
            ProofWords(**{key: value for key, value in DATA.items() if key != name})
    called = (W.told, W.wordless, W.answered_when_refused)       # and these, how the assistant is called in the room
    for function, needed in itertools.product(FUNCTIONS, ("words", "names")):
        given = inspect.signature(function).parameters.get(needed)
        if needed == "words" or function in called:
            assert (given.kind, given.default) == (given.KEYWORD_ONLY, given.empty), function
        else:
            assert given is None, function


WORDS = [name for name in DATA if name not in ("picture", "media")]


@pytest.mark.parametrize("field", WORDS)
def test_a_word_that_no_message_could_match_is_refused_and_not_repeated(field):
    for wrong in ("Lamparina", "lampi\u00e3o", "lampiao ", " lampiao", "lampiao  azul", "lampiao|azul", "lampi.o",
                  "lampiao-azul", "", " ", "lampiao\n", "\uff4campiao", None, 7, b"lampiao", ("lampiao",)):
        with pytest.raises(ValueError) as refused:
            ProofWords(**{**DATA, field: ("farol", wrong)})
        assert str(refused.value) == (f"{field}: each is {'one word, ' if field == 'own_words' else ''}"
                                      "in small letters and with no accent"), "and never which one"
    for wrong in ("farol", None, 7, iter(("farol",)), (word for word in ("farol",))):
        with pytest.raises(ValueError, match=f"^{field}: "):
            ProofWords(**{**DATA, field: wrong})


def test_the_assistant_is_called_by_one_word():
    for field in WORDS:
        if field == "own_words":
            with pytest.raises(ValueError, match="^own_words: each is one word, "):
                ProofWords(**{**DATA, field: ("farol azul",)})
        else:
            assert getattr(ProofWords(**{**DATA, field: ("farol azul",)}), field) == ("farol azul",)


@pytest.mark.parametrize("label", [
    "", "photo", "[photo", "photo]", "[]", "[a]b]", "[a[b]", "[a\nb]", " [a]", "[a] ", "[a]\n", None, 7, b"[a]",
    ("[a]",)], ids=repr)
def test_a_label_is_one_line_between_brackets(label):
    for change in ({"picture": label}, {"media": (FILE, label)}):
        with pytest.raises(ValueError, match="^a label is one line between brackets$"):
            ProofWords(**{**DATA, **change})


def test_the_label_of_a_picture_is_no_label_of_anything_else():
    for media in ((PHOTO,), (FILE, PHOTO), FILE, None, 7):
        with pytest.raises(ValueError, match="^media: the labels of what is not a picture$"):
            ProofWords(**{**DATA, "media": media})


def test_what_was_given_is_kept_once_each_and_does_not_change():
    given = {name: [*value, *value] for name, value in DATA.items() if name in WORDS}
    words = ProofWords(**{**DATA, **given, "media": [FILE, CLIP]})
    for value in given.values():
        value.append("another")
    assert words == GUILD and hash(words) == hash(GUILD)
    assert {name: getattr(words, name) for name in DATA} == DATA
    with pytest.raises(dataclasses.FrozenInstanceError):
        words.community = ("clube",)
    # One word changed is another community, and its messages are read with the new one.
    renamed = dataclasses.replace(GUILD, community=("clube",))
    seen = photo("", "canal do clube, github")
    assert renamed != GUILD and W.told(seen, words=renamed, names=(), picture=True) == badge("github")
    assert W.refused_but_ours("o clube", words=renamed) and not W.refused_but_ours("o clube", words=GUILD)


def test_the_same_engine_reads_each_community_by_its_own_words():
    def both(text, **how):
        return [W.told(text, words=words, names=(), **how) for words in (GUILD, CLUB)]
    for mine, theirs in (("li a cronica", "li a cantiga do norte"),
                         ("terminei o farol vazio", "terminei a varanda de vidro"),
                         ("pergunta do mapa de sal", "pergunta da varanda de vidro"),
                         ("pergunta do capitulo 2 do almanaque", "pergunta do capitulo 2 do clube"),
                         ("li os capitulos tres", "li os capitulos vinte e um")):
        expected = mine != "li os capitulos tres"              # «tres» is how many there are, and no chapter
        assert both(mine) == [CHAPTER if expected else None, None], mine
        assert both(theirs) == [None, CHAPTER], theirs
    assert both(photo("", "canal da guilda no github"), picture=True) == [badge("github"), None]
    assert both("[imagem] canal do clube do mapa no github", picture=True) == [None, badge("github")]
    for text, whose in (("cade a lanterna?", 0), ("cade a bussola?", 1), ("a guilda", 0), ("o clube do mapa", 1),
                        ("o clube", None),
                        ("a cronica", 0), ("a cantiga do norte", 1), ("a cantiga", None)):
        assert [W.refused_but_ours(text, words=words) for words in (GUILD, CLUB)] == [whose == 0, whose == 1], text
    for name, whose in (("Orion", 0), ("vega", 0), ("Atlas", 1)):
        for words, label in ((GUILD, PHOTO), (CLUB, "[imagem]")):
            assert wordless(photo(name, label=label), words) is ([GUILD, CLUB][whose] is words)


def test_a_community_with_no_words_of_its_own_is_read_by_the_words_of_the_language():
    def read(text, **how):
        return W.told(text, words=NOBODY, names=(), **how)
    assert read("me inscrevi no canal") == MISSION and read("comentei no github") == badge("github")
    assert read("pergunta do capitulo 1") == CHAPTER          # «capítulo» is a word of the language
    for text in ("li a cronica", "li o capitulo 1", "pergunta da cronica", "pergunta", "orion"):
        assert read(text) is None, text
    assert read("[imagem] canal da guilda no github", picture=True) == badge("github")        # «canal»
    assert read("[imagem] pagina da guilda no github", picture=True) is None
    assert not W.refused_but_ours("a guilda, a cronica e a lanterna", words=NOBODY)
    assert W.refused_but_ours("o capitulo", words=NOBODY) and wordless("[imagem]", NOBODY)


# ── what a message is about ──────────────────────────────────────────────────────────────────────

JOINED = ["me inscrevi", "j\u00e1 estou inscrito", "estou inscrita", "fiz a inscri\u00e7\u00e3o", "segui", "sigo",
          "estou seguindo"]
LIKED = ["curti", "deixei curtido", "est\u00e1 curtida", "deixei um like", "dois likes", "dei joinha"]
WROTE = ["comentei", "deixei um coment\u00e1rio", "fiz dois coment\u00e1rios", "est\u00e1 comentado", "foi comentada"]
NAMED = ["ins\u00edgnia", "ins\u00edgnias", "badge", "badges", "miss\u00e3o", "miss\u00f5es"]
SHOWN = ["print", "prints", "printei", "screenshot", "capturas", "imagem", "imagens", "foto"]
WATCHED = ["canal", "v\u00eddeo", "epis\u00f3dio", "epis\u00f3dios", "lives", "ep"]
#: How people write each site.
SITES = {"youtube": "YouTube", "github": "Git Hub", "linkedin": "LinkedIn", "instagram": "insta", "tiktok": "tik tok",
         "medium": "Medium", "facebook": "facebook", "x": "Twitter"}


@pytest.mark.parametrize("site", SITES)
def test_what_was_done_on_a_site_that_is_named(site):
    for said in (*JOINED, *LIKED, *WROTE, *(f"ganhei a {name}" for name in NAMED)):
        text = f"{said} na p\u00e1gina do {SITES[site]}"
        mission = site == "youtube" and said in (*JOINED, *LIKED)
        assert told(text) == (MISSION if mission else badge(site)), text
        assert told(text.upper()) == told(text) and told(flat(text)) == told(text), text
    # Who followed and commented has the code of the comment to send.
    assert told(f"segui e comentei no {SITES[site]}") == badge(site)


@pytest.mark.parametrize("watched", WATCHED)
def test_a_video_or_a_channel_of_no_site_is_of_the_one_that_has_them(watched):
    assert {said: told(f"{said} no {watched}") for said in JOINED} == dict.fromkeys(JOINED, MISSION)
    assert {said: told(f"{said} no {watched}") for said in WROTE} == dict.fromkeys(WROTE, badge("youtube"))
    # To like a video is what anybody tells of any video. With a proof of it, it is the badge.
    assert {said: told(f"{said} o {watched}") for said in LIKED} == dict.fromkeys(LIKED)
    assert {said: told(f"{said} o {watched}, olha o print") for said in LIKED} == dict.fromkeys(LIKED, MISSION)


def test_a_proof_or_a_badge_beside_what_was_done():
    for done, shown in itertools.product((*JOINED, *LIKED, *WROTE), SHOWN):
        assert told(f"{done}, olha a {shown}") == badge(), (done, shown)
    for name, shown in itertools.product(NAMED, SHOWN):
        assert told(f"segue a {shown} da {name}") == badge(), (name, shown)
    for name, done in itertools.product(NAMED, (*JOINED, *LIKED, *WROTE)):
        assert told(f"{done}, cade a {name}?") == badge(), (name, done)
    for alone in (*JOINED, *LIKED, *WROTE, *NAMED, *SHOWN):
        assert told(f"{alone} hoje cedo") is None, alone


@pytest.mark.parametrize("text", [
    "", "   ", "bom dia", "como instalo o python?", "qual a \u00faltima miss\u00e3o?", "quem ganhou a ins\u00edgnia?",
    "o github caiu?", "meu linkedin est\u00e1 desatualizado", "segui o passo a passo do github e travou",
    "sigo esse tutorial do youtube desde ontem", "segui as dicas da aula no github",
    "estou seguindo os exemplos do medium", "segui tudo no github", "segui sem o github",
    "me inscrevi em duas vagas pelo linkedin", "fiz a inscri\u00e7\u00e3o na vaga do linkedin",
    "comentei no grupo do zap", "segui o canal do telegram", "me inscrevi no curso em v\u00eddeo",
    "comentei no discord, olha o print", "gostei do v\u00eddeo", "li o livro todo", "li o capitulo 9", "insignias",
    None, 7, b"me inscrevi no canal", ["me inscrevi no canal"]], ids=repr)
def test_what_is_about_something_else_goes_on(text):
    assert told(text) is None


def test_another_place_to_follow_or_comment_says_nothing_unless_a_site_is_named():
    for place in ("telegram", "whatsapp", "whats app", "zap", "discord", "twitch", "spotify", "curso", "grupos",
                  "newsletter", "site", "aula", "vaga"):
        assert told(f"segui o canal do {place}") is None, place
        assert told(f"ganhei a insignia do github no {place}") == badge("github"), place


def test_what_somebody_applies_for_is_not_followed():
    assert told("me inscrevi no linkedin") == badge("linkedin")
    assert told("me inscrevi na vaga do linkedin") is None
    assert told("me inscrevi na vaga do linkedin, e a insignia?") == badge("linkedin")      # the badge is named


def test_two_sites_are_a_badge_of_no_one_site():
    assert told("faltam as insignias do github e do linkedin") == badge()
    assert told("comentei no github e no linkedin") is None
    assert told("comentei no video, e as insignias do github e do linkedin?") == badge()


def test_a_message_with_a_link_or_a_code_of_the_league_is_read_by_whoever_reads_those():
    said = "me inscrevi no canal"
    assert told(said) == MISSION
    for link in ("https://example.com/a", "HTTP://example.com", "www.example.com"):
        assert told(f"{said} {link}") is None
    code = "OS-34RNKF33YS8079G7GGA000000FM8X9W"                # the engine's own example
    assert told(f"{said} {code}") is None and told(photo(said, code), picture=True) is None
    # A link that a model read in the picture is nobody's: the caption is what is read.
    assert told(photo(said, "https://example.com/a"), picture=True) == MISSION


def test_who_is_called_says_nothing():
    for text in ("@orion me inscrevi no canal", "@github, me inscrevi no canal", "Sable Fox, me inscrevi no canal"):
        assert told(text, names=("Sable Fox",)) == MISSION, text
    # An assistant that has the name of a site is not the site.
    assert told("Octo Medium, comentei no video") == badge("medium")
    for names in (("Octo Medium",), ["", "octo medium", "!"], {"OCTO  M\u00c9DIUM"}):
        assert told("Octo Medium, comentei no video", names=names) == badge("youtube"), names
    for asked in (W.told, W.wordless, W.answered_when_refused):
        with pytest.raises(ValueError, match="^names is a collection of names$"):
            asked(photo("oi"), words=GUILD, names="Sable Fox", **({} if asked is W.wordless else {"picture": True}))


# ── a chapter, and the whole story ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "pergunta da cronica", "me manda a pergunta sobre a cronica", "perguntas da historia cronica",
    "pergunta do cap\u00edtulo 2", "quero a pergunta do cap dois", "pergunta sobre os cap\u00edtulos",
    "pergunta do cap\u00edtulo 9", "pergunta do farol vazio", "perguntas de farol vazio",
    "pergunta sobre mapa de sal", "li a cr\u00f4nica", "terminei a cronica da baia", "acabei O FAROL VAZIO",
    "conclu\u00ed o cap\u00edtulo um", "j\u00e1 li os cap\u00edtulos 1 e 2", "li tudo, falta a pergunta da cronica",
    "li o cap\u00edtulo 2 da guilda", "pergunta do cap\u00edtulo 1 do almanaque",
    "li o cap\u00edtulo 1 da hist\u00f3ria", "li o cap\u00edtulo 1 de novo", "pergunta do cap\u00edtulo 1 de hoje",
    "li a cronica no cap\u00edtulo 1 do livro"])
def test_who_asks_about_the_story_or_has_read_it(text):
    assert told(text) == CHAPTER and told(f"Vega, {text}!") == CHAPTER


@pytest.mark.parametrize("text", [
    "pergunta", "tenho uma pergunta", "pergunta da prova", "pergunta rapida sobre a cronica", "a cronica",
    "gostei da cronica", "a cronica, li", "cap\u00edtulo 2", "cap\u00edtulo 2, li", "li o cap\u00edtulo",
    "li o cap 2", "li o cap\u00edtulo 3", "li o cap\u00edtulo 12", "li o cap\u00edtulo tres", "ali a cronica",
    "pergunta do cap\u00edtulo 2 do livro", "li o cap\u00edtulo 1 da apostila",
    "li os cap\u00edtulos 1 e 2 do manual", "pergunta do cap\u00edtulo 4 5 6 da apostila",
    "li o cap\u00edtulo um e dois do livro"])
def test_what_is_of_another_book_or_says_too_little(text):
    assert told(text) is None


def test_what_a_question_is_about_is_found_with_the_number_of_its_chapter():
    def found(text, words=GUILD):
        at = W.question_in(flat(text), words=words)
        return at and at[0]
    asked = found("ent\u00e3o, a pergunta da hist\u00f3ria do cap\u00edtulo 2, por favor")
    assert asked == "pergunta da historia do capitulo 2"
    assert found("perguntas sobre os 3 cap\u00edtulos tres") == "perguntas sobre os 3 capitulos tres"
    assert found("pergunta do cap\u00edtulo 9") == "pergunta do capitulo"
    assert found("pergunta do 2 cap") == "pergunta do 2 cap"
    assert found("pergunta do cap\u00edtulo 21", CLUB) == "pergunta do capitulo"      # and never «capítulo 2»
    assert found("pergunta do cap\u00edtulo vinte e um", CLUB) == "pergunta do capitulo vinte e um"
    assert found("pergunta dos vinte e dois cap\u00edtulos", CLUB) == "pergunta dos vinte e dois capitulos"
    for text in ("pergunta", "a pergunta \u00e9 outra", "cronica", "pergunta nova da cronica", ""):
        assert found(text) is None, text


# ── a picture, and what a model read in it ───────────────────────────────────────────────────────

def test_a_picture_alone_is_read_by_what_it_shows():
    def alone(shown, caption=""):
        return told(photo(caption, shown), picture=True)
    for caption in ("", "Oi!", "bom dia", "@orion", "Orion, segue", "ol\u00e1 \U0001f642"):
        assert alone("Canal no YouTube com o bot\u00e3o Inscrito", caption) == MISSION, caption
    assert alone("v\u00eddeo do YouTube com Curtir marcado") == alone("YouTube, bot\u00e3o Gostei ativo") == MISSION
    assert alone("YouTube: coment\u00e1rio com um c\u00f3digo") == badge("youtube")
    assert alone("perfil no LinkedIn, Seguindo") == badge("linkedin")
    assert alone("ins\u00edgnia do GitHub") == badge("github")
    assert alone("p\u00e1gina da Guilda no Instagram") == badge("instagram")
    assert alone("um canal no Medium") == badge("medium")
    assert alone("lista: ins\u00edgnia GitHub, ins\u00edgnia LinkedIn") == badge()
    for shown in ("", "um gato na janela", "GitHub e LinkedIn", "tela do GitHub com um erro", "bot\u00e3o Inscrito",
                  "a Guilda", "ins\u00edgnia prateada"):
        assert alone(shown) is None, shown


def test_a_caption_says_what_the_picture_is_of():
    def read(caption, shown=""):
        return told(photo(caption, shown), picture=True)
    # A badge needs nothing else. What was done has to show somewhere: in the caption or in the picture.
    assert read("minha ins\u00edgnia") == badge() and read("minha ins\u00edgnia", "tela do GitHub") == badge("github")
    for shown in ("tela do LinkedIn", "duas p\u00e1ginas", "um perfil", "uma publica\u00e7\u00e3o", "um v\u00eddeo",
                  "um cap\u00edtulo", "coment\u00e1rio azul"):
        assert read("comentei", shown) is not None, shown
    assert read("comentei") is None and read("comentei essa linha do programa", "um erro em vermelho") is None
    assert read("comentei, olha a captura") == badge() and read("comentei no post") == badge()
    assert read("me inscrevi", "um canal") == MISSION and read("curti", "tela do YouTube") == MISSION
    assert read("segui e comentei", "tela do YouTube") == badge("youtube")
    # What was done is what the person says, whatever else is in the picture. Who names only a badge says nothing of
    # it, and then the picture does.
    assert read("me inscrevi", "v\u00eddeo do YouTube, 9 coment\u00e1rios") == MISSION
    assert read("quero a ins\u00edgnia", "canal no YouTube, Inscrito") == MISSION
    assert read("print do GitHub") == badge("github") and read("olha o GitHub") is None and read("print") is None
    assert read("comentei no grupo", "tela do LinkedIn") == badge("linkedin")
    # «Gostei» is a button only in what describes a picture.
    assert read("gostei do v\u00eddeo", "um v\u00eddeo") is None
    # The caption wins over what is shown, and a caption that names no site takes the one that is.
    assert read("comentei no Medium", "tela do GitHub") == badge("medium")
    assert read("comentei", "tela do GitHub e do Medium, um post") == badge()


def test_the_label_of_a_file_hides_what_was_read_in_it():
    for label in (FILE, CLIP, FILE[:-1] + " \u00b7 3 pages]"):
        text = photo("minha ins\u00edgnia", "tela do GitHub", label)
        assert told(text, picture=True) is None, label
        assert told(photo("minha ins\u00edgnia do GitHub", "tela do LinkedIn", label),
                    picture=True) == badge("github"), label


def test_nothing_is_a_label_unless_a_picture_came():
    assert told(photo("me inscrevi no canal", "www.example.com"), picture=True) == MISSION
    assert told(photo("me inscrevi no canal", "www.example.com")) is None      # anybody can type the label
    assert told(f"ganhei a insignia {PHOTO} github") == badge("github")
    assert told(f"ganhei a insignia {PHOTO} github", picture=True) == badge("github")


def test_a_caption_at_the_limit_is_read_and_one_over_it_is_not():
    said = "me inscrevi no canal"
    for size, expected in ((300, MISSION), (301, None)):
        text = said.ljust(size, "!")
        assert told(text) == told(f"{text}{PHOTO} {'x' * 900}", picture=True) == expected, size


# ── what a person typed, and what a model read ───────────────────────────────────────────────────

def test_what_was_typed_is_what_comes_before_the_label():
    for label in (PHOTO, FILE, CLIP, PHOTO[:-1] + " \u00b7 2 of 9]", FILE[:-1] + "x" * 60 + "]"):
        assert W.typed(f"oi {label} tchau", words=GUILD, picture=True) == "oi ", label
        assert W.typed(f"oi {label} tchau", words=GUILD) == f"oi {label} tchau"
    for no_label in ("[imagem]", PHOTO[:-1], FILE[:-1] + "x" * 61 + "]", FILE[:-1] + "\n]", "[PHOTO FROM THE CONTACT]"):
        assert W.typed(f"oi {no_label} tchau", words=GUILD, picture=True) == f"oi {no_label} tchau", no_label
    assert W.typed(f"{FILE} a {PHOTO} b", words=GUILD, picture=True) == ""
    assert W.typed("", words=GUILD, picture=True) == ""


def test_the_messages_of_one_turn_are_one_message():
    def burst(*parts, text="the turn", **how):
        return W.burst(text, parts, words=GUILD, **how)
    # Each of them typed: the turn is as it came.
    assert burst() == burst("oi", "tudo bem?") == ("the turn", False)
    assert burst("oi", picture=True) == ("the turn", True)
    # What was typed comes first, wherever it was written, and then what was read in the pictures.
    link = "https://example.com/a"
    assert burst(f" oi \n{PHOTO} um gato ", link) == (f"oi\n{link}\n{PHOTO} um gato", True)
    assert burst(f"{PHOTO} um", f"dois {PHOTO} tres", "quatro") == (f"dois\nquatro\n{PHOTO} um\ntres", True)
    assert burst(f"{PHOTO} um") == (f"\n{PHOTO} um", True)
    # A file is no picture, and what a model read in it is not what they typed.
    assert burst(f"veja {FILE} um livro", link, picture=True) == (f"veja\n{link}", False)
    assert burst(f"{FILE} um livro", f"oi {PHOTO} um gato") == (f"oi\n{PHOTO} um gato", True)
    assert burst(f"{CLIP[:-1]} \u00b7 9 s] um gato") == ("", False)


def test_the_link_sent_right_after_a_picture_is_the_persons():
    """The turn has it after the label, where only what a model read is."""
    turn = (f"{PHOTO} um perfil no GitHub", "me inscrevi no canal")
    joined, picture = W.burst("\n".join(turn), turn, words=GUILD, picture=True)
    assert W.typed("\n".join(turn), words=GUILD, picture=True) == ""
    assert W.typed(joined, words=GUILD, picture=picture).strip() == "me inscrevi no canal"


def test_a_picture_with_no_word_of_the_persons_own():
    def alone(caption, **how):
        return wordless(photo(caption, "um gato"), **how)
    for caption in ("", "  ", "\U0001f642", "@orion", "Orion", "oi, bom dia!", "ol\u00e1 Vega, segue"):
        assert alone(caption), caption
    assert not alone("Sable Fox") and alone("Sable Fox", names=("Sable Fox",)) and not alone("o gato")
    assert not wordless("oi") and not wordless(photo("oi", label=FILE))


# ── after a refusal ──────────────────────────────────────────────────────────────────────────────

def test_a_word_is_enough_once_a_message_was_refused():
    def ours(text, **how):
        return W.refused_but_ours(text, words=GUILD, **how)
    for word in ("ins\u00edgnia", "badges", "miss\u00e3o", "miss\u00f5es", "her\u00f3i", "her\u00f3is",
                 "cap\u00edtulo", "guilda", "cr\u00f4nica", "lanterna"):
        assert ours(f"e a {word}?") and not ours(f"e a x{word}x?") and told(f"e a {word}?") is None, word
    places = ("v\u00eddeo", "post", "perfil", "p\u00e1ginas", "cap\u00edtulos", "GitHub")
    for done, where in itertools.product(("me inscrevi", "curti", "comentei"), places):
        assert ours(f"{done} o {where}") and not ours(f"vi o {where}") and not ours(f"{done} ontem"), (done, where)
    assert not ours("segui o Git Hub e o LinkedIn") and ours("me inscrevi no canal")
    # Also what `told` leaves for others: a job, a link, a message that is too long.
    for text in ("me inscrevi na vaga do LinkedIn", "segui no GitHub https://example.com/a",
                 f"curti {'x' * 300} GitHub"):
        assert told(text) is None and ours(text), text
    assert ours("olha o GitHub", picture=True) and not ours("olha o GitHub")
    assert not ours("GitHub e LinkedIn", picture=True)
    assert not ours("o farol vazio") and ours("li o farol vazio")      # a title alone is anybody's words
    for nothing in ("", "bom dia", "como instalo o python?", None, 7):
        assert not ours(nothing) and not ours(nothing, picture=True), nothing


def test_a_picture_nobody_can_explain_is_answered_too():
    def answered(text, names=(), **how):
        return W.answered_when_refused(text, words=GUILD, names=names, **how)
    cat = photo("", "um gato na janela")
    assert answered(cat, picture=True) and not answered(cat) and not W.refused_but_ours(cat, words=GUILD, picture=True)
    assert answered(photo("Sable Fox"), picture=True, names=("Sable Fox",))
    assert not answered(photo("Sable Fox"), picture=True)
    assert not answered(photo("olha o gato"), picture=True) and answered(photo("olha a guilda"), picture=True)
    assert answered("cade a lanterna?") and not answered("bom dia") and not answered(None, picture=True)


def test_no_record_shows_a_message():
    read = told(photo("ana-example comentou, minha insignia", "tela do GitHub de ana-example"), picture=True)
    assert repr(read) == "Told(about=<About.BADGE: 'badge'>, network='github')"
    assert "_shapes" not in repr(GUILD)


# ── the work ─────────────────────────────────────────────────────────────────────────────────────

PATTERNS = {**patterns_of(W), **{f"{who} {name}": shape for who,
                                 words in (("guild", GUILD), ("club", CLUB), ("nobody", NOBODY))
                                 for name, shape in words._shapes._asdict().items() if isinstance(shape, re.Pattern)}}


#: What a hostile text of these patterns repeats, after what makes one begin.
HOSTILE = [("", unit, tail) for unit in ("li ", "capitulo 1 ", "pergunta da ", "segui o ", PHOTO[:-1])
           for tail in ("", "x")] + [
    ("pergunta ", "da ", "x"), ("capitulo ", "1 e ", "x"), ("capitulo ", "1 2 ", "do livro"), ("segui ", "o ", "passo"),
    ("pergunta ", "vinte e ", "x"), ("capitulo ", "vinte e ", "x"), ("li ", "a ", "cronica")]


@pytest.mark.parametrize("name", PATTERNS)
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds, with the words of each community in the patterns."""
    times, made_of = growth(PATTERNS[name], also=HOSTILE)
    assert times < 2.5, made_of


def test_a_word_that_is_in_two_lists_is_read_in_one_way():
    """«do» is in the language and in the name of this story, and «e» in its numbers. A pattern that reads each of them
    in two ways takes twice the time with each word of a text."""
    words = dataclasses.replace(CLUB, story=("cantiga do norte", "norte do norte"),
                                chapter_count=("vinte e dois", "dois"))
    for shape, made in ((words._shapes.question, ("pergunta ", "do norte ", "x")),
                        (words._shapes.another, ("capitulo ", "vinte e dois ", "x"))):
        assert growth(shape, also=[made])[0] < 2.5
