"""``league.mission_talk``: which message looks like something a member was told to send, and whose turns are looked at.

The codes come from the engine's own writers, and every community, word, name and number is made up.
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

from cogno_praxis.league import mission_talk as T
from cogno_praxis.league.entry import STATE_ACTIVE, STATE_BLOCKED
from cogno_praxis.league.keys import email_token, hero_code
from cogno_praxis.league.mission_talk import AlertSettings, MissionWords
from tests.unit._regex_steps import growth, patterns_of

DATA = dict(words=("lanterna", "lanternas", "mapa"), never_paid=("lanterna", "lanternas"),
            tags=("guilda", "marinheiros"), team_roles=("ADMIN", "KEEPER"),
            every_minutes=90, least_minutes=30, most_minutes=600)
WORDS = MissionWords(**DATA)
OTHERS = MissionWords(words=("bussola",), never_paid=(), tags=("clube",), team_roles=("PILOT",),
                      every_minutes=5, least_minutes=1, most_minutes=5)
NOBODY = MissionWords(words=(), never_paid=(), tags=(), team_roles=(), every_minutes=1, least_minutes=1, most_minutes=1)
HERO = email_token("ana@example.com")
SHOWN = hero_code(HERO)
#: A delivery, an opening code and a credit, of the engine's own encoder.
DELIVERY, OPENING, CREDIT = (
    "LIGA2-34RNK-F33YS-86ZG3-N400F-M8G0G-0G000-000Z5-GG", "OS-34RNKF33YS8079G7GGA000000FM8X9W",
    "CREDITO-353JEJD3YS8M05000FNGK0G")


def looks(text: object, words: MissionWords = WORDS, *, media: bool = False, name: str = "", recent: bool = False
          ) -> bool:
    return T.looks_like_delivery(text, words=words, with_media=media, assistant=name, recent_word=recent)


def league(text: object, words: MissionWords = WORDS) -> bool:
    return T.names_the_league(text, words=words)


# ── what is of the engine, and what is of a community ────────────────────────────────────────────

def test_the_module_opens_nothing_and_logs_nothing():
    tree = ast.parse(Path(T.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    froms = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names | froms == {
        "__future__", "re", "collections.abc", "dataclasses", "typing", "cogno_praxis.textfold",
        "cogno_praxis.league._words", "cogno_praxis.league.entry", "cogno_praxis.league.scan"}


def test_everything_of_a_community_is_given_and_nothing_of_it_has_a_default():
    fields = {f.name: f for f in dataclasses.fields(MissionWords) if f.init}
    assert set(fields) == set(DATA) and all(f.kw_only for f in fields.values())
    assert all(f.default is f.default_factory is dataclasses.MISSING for f in fields.values())
    needed = {T.alert_settings: {"words"}, T.counts: {"words"}, T.has_mission_word: {"words"},
              T.names_the_league: {"words"}, T.may_call: {"words"},
              T.looks_like_delivery: {"words", "with_media", "assistant", "recent_word"}}
    for function, names in needed.items():
        given = {p.name: p for p in inspect.signature(function).parameters.values() if p.kind is p.KEYWORD_ONLY}
        assert set(given) == names and all(p.default is p.empty for p in given.values()), function


@pytest.mark.parametrize("field", ["words", "never_paid", "tags"])
def test_a_word_that_no_message_could_match_is_refused_and_not_repeated(field):
    for wrong in (("Lanterna",), ("lanterna azul",), ("",), ("l\u00e2mpada",), ("#guilda",), (7,), "lanterna", None,
                  iter(("lanterna",))):
        with pytest.raises(ValueError) as refused:
            MissionWords(**{**DATA, field: wrong})
        assert str(refused.value) == f"{field}: each is one word, in small letters and with no accent"


@pytest.mark.parametrize("change, said", [
    ({"never_paid": ("lanterna", "farol")}, "never_paid: each is one of words"),
    *[({"team_roles": wrong}, "team_roles: each is a role in capitals")
      for wrong in (("admin",), ("ADMIN ",), ("",), (None,), (7,), "ADMIN", None)],
    pytest.param({"team_roles": iter(("ADMIN",))}, "team_roles: each is a role in capitals",
                 id="{'team_roles': an iterator}-team_roles: each is a role in capitals"),
    *[({name: wrong}, "the minutes are whole and above zero, and the usual ones are within the limits")
      for name in ("every_minutes", "least_minutes", "most_minutes")
      for wrong in (0, -5, 45.0, "90", None, True, float("nan"), float("inf"))],
    *[(dict(zip(("least_minutes", "every_minutes", "most_minutes"), wrong)),
       "the minutes are whole and above zero, and the usual ones are within the limits")
      for wrong in ((30, 29, 600), (30, 601, 600), (600, 90, 30), (0, 1, 2))]],
    ids=lambda value: value if isinstance(value, str) else ascii(value)[:60])
def test_what_has_the_wrong_form_is_refused(change, said):
    with pytest.raises(ValueError) as refused:
        MissionWords(**{**DATA, **change})
    assert str(refused.value) == said


def test_what_was_given_is_kept_once_each_and_does_not_change():
    given = {name: [*value, *value] for name, value in DATA.items() if isinstance(value, tuple)
             and name != "team_roles"}
    roles = ["ADMIN", "KEEPER"]
    words = MissionWords(**{**DATA, **given, "team_roles": roles})
    roles.append("GUEST")
    assert words == WORDS and hash(words) == hash(WORDS) and words.team_roles == ("ADMIN", "KEEPER")
    with pytest.raises(dataclasses.FrozenInstanceError):
        words.tags = ()


def test_the_same_engine_reads_each_community_by_its_own_words():
    def both(ask, text, **how):
        return [ask(text, words=words, **how) for words in (WORDS, OTHERS, NOBODY)]
    for text, whose in (("cade a lanterna", 0), ("cade o mapa", 0), ("cade a bussola", 1)):
        mine = [whose == 0, whose == 1, False]
        assert both(T.has_mission_word, text) == both(T.may_call, text) == mine
        assert [looks(text, words, media=True) for words in (WORDS, OTHERS, NOBODY)] == mine
    # Of its own words, each community says which ones nobody writes about a payment.
    assert both(T.names_the_league, "a lanterna") == [True, False, False]
    assert not any(both(T.names_the_league, "o mapa da bussola"))
    assert both(T.names_the_league, "#GuildaDoMar") == [True, False, False]
    assert both(T.names_the_league, "#clube") == [False, True, False]
    for text in ("a miss\u00e3o", f"meu her\u00f3i {SHOWN}", "brasao-7k2m"):
        assert both(T.names_the_league, text) == [True] * 3, text
    member = {"hero": HERO}
    for role, out in (("ADMIN", 0), ("keeper ", 0), ("pilot", 1), ("GUEST", None), ("", None), (None, None)):
        got = [T.counts(role, member, words=words) for words in (WORDS, OTHERS, NOBODY)]
        assert got == [out != 0, out != 1, True], role


# ── the company's switch, and whose turns count ──────────────────────────────────────────────────

def test_the_alerts_are_off_until_a_company_turns_them_on():
    def read(block, words=WORDS):
        return T.alert_settings({"student_alert": block, "other": 1}, words=words)
    for data in (None, {}, [], "student_alert", 7, {"student_alert": None}, {"student_alert": True},
                 {"student_alert": [True]}):
        assert T.alert_settings(data, words=WORDS) == AlertSettings(False, 90), data
    assert read({"enabled": True}) == AlertSettings(True, 90)
    assert read({"enabled": True}, OTHERS) == AlertSettings(True, 5)
    for value in (1, "true", "yes", [True], None, False, 1.0):
        assert read({"enabled": value, "every_minutes": 60}) == AlertSettings(False, 60), value
    for minutes, every in ((30, 30), (31, 31), (600, 600), (29, 90), (601, 90), (0, 90), (-60, 90), (60.0, 90),
                           ("60", 90), (True, 90), (None, 90), (float("nan"), 90), (float("inf"), 90),
                           (10 ** 400, 90)):
        assert read({"enabled": True, "every_minutes": minutes}) == AlertSettings(True, every), minutes
    # A switch is no number, also where one minute is enough.
    assert [read({"enabled": True, "every_minutes": one}, OTHERS).every_minutes for one in (1, True)] == [1, 5]


def test_whose_turns_are_looked_at():
    def counts(member, role="GUEST"):
        return T.counts(role, member, words=WORDS)
    for state in ({}, {"state": None}, {"state": ""}, {"state": STATE_ACTIVE}):
        assert counts({"hero": HERO, **state}) is True
        for role in ("ADMIN", "admin", " Keeper "):
            assert counts({"hero": HERO, **state}, role) is False, role
    for role in ("KEEPERS", "GUEST", "", None, 7):
        assert counts({"hero": 1}, role) is True, role
    for member in (None, [], "ana", 7, {}, {"hero": None}, {"hero": 0}, {"hero": -1}, {"hero": True},
                   {"hero": "1"}, {"hero": 1.0}, {"hero": 1, "state": STATE_BLOCKED},
                   {"hero": 1, "state": "Active"}, {"hero": 1, "state": 1}):
        assert counts(member) is False, member


# ── the words of a mission ───────────────────────────────────────────────────────────────────────

def test_the_words_every_league_has():
    assert T.MISSION_WORDS == frozenset(
        "missao missoes insignia insignias desafio desafios tarefa tarefas entrega entregas comprovante comprovantes"
        " certificado certificados print prints mission missions badge badges challenge challenges quest quests task"
        " tasks assignment assignments certificate certificates screenshot screenshots proof mision misiones reto"
        " retos tarea tareas comprobante comprobantes captura capturas".split())
    for word in (*T.MISSION_WORDS, *DATA["words"]):
        for text in (word, word.upper(), f"olha: {word}!", f"1/{word}/2"):
            assert T.has_mission_word(text, words=WORDS), text
            assert looks(text, media=True) and looks(f"{text} https://example.com"), text
        for text in (f"{word}x", f"x{word}", f"{word}2", ""):
            assert not T.has_mission_word(text, words=WORDS) and not looks(text, media=True), text
    for text in ("miss\u00e3o", "MISS\u00d5ES", "ins\u00edgnia", "misio\u0301n", "ma\u0301pa"):
        assert T.has_mission_word(text, words=WORDS), text


def test_what_nobody_writes_about_a_payment():
    never = {"missao", "missoes", "insignia", "insignias", "mission", "missions", "badge", "badges", "mision",
             "misiones", "lanterna", "lanternas"}
    assert {word for word in (*T.MISSION_WORDS, *DATA["words"]) if league(f"segue: {word}, ok")} == never
    for text in ("comprovante do pix", "print do pagamento", "recibo 2064", "", None, 7, ["insignia"]):
        assert not league(text), text


def test_the_codes_of_a_league_name_it():
    for text in ("brasao-7k2m", "BRAS\u00c3O-7K2M", "minha bras\u00e3o\u20117k", "afil-9q", "AFIL\u22129Q3X", SHOWN,
                 f"sou {SHOWN}.", SHOWN.replace("-", "\u2013"), "LIGA-ABCDEF", "liga-7k2m", "Liga-abc9", "#guilda",
                 "#GUILDA2031", "x#guilda", "#Marinheiros"):
        assert league(text) and looks(text), text
    for text in ("brasao 7k2m", "brasao-", "xbrasao-7k", "1afil-9q", "afil\u00e7-9", "liga-me", "liga-abcdef",
                 "LIGA-ABCDE", "LIGA-ABCDEFG", "a liga-7k2", "religa-7k2m", "LIGA-7K2M9Q1234X", "guilda", "# guilda",
                 "#guil", "liga"):
        assert not league(text) and not looks(text), text


# ── what looks like a delivery ───────────────────────────────────────────────────────────────────

def test_a_code_the_engine_reads_is_a_delivery_only_when_it_is_not_accepted():
    """One that is accepted is answered by whoever reads it."""
    for code in (DELIVERY, OPENING, CREDIT):
        for text in (code, f"segue {code} ok", code.lower()):
            assert not looks(text), text
        cut, wrong = code[:-3], code[:-1] + ("A" if code[-1] != "A" else "B")
        for text in (cut, f"segue {cut} ok", wrong, f"{code}\n{wrong}", f"{wrong}\n{code}"):
            assert looks(text), text
    for text in ("CREDITO-7", "credito-x", "LIGA2-A", "CERT-9K2M", "cert-abc-2031-x", "OS\u2011A1234",
                 "OS-ABCDEFGHIJKLMNOPQ9", f"{OPENING[:20]} {CREDIT}"):
        assert looks(text), text
    for text in ("CERT-BR avisou de novo", "os-moveis novos", "OS-X 2031", "OS-9", "xOS-1234", "credito- 7", "LIGA2",
                 "concert-2031", "cert-ab 9999"):
        assert not looks(text), text


def test_something_to_show_and_a_word_of_a_mission():
    for word, media, recent, link in itertools.product((False, True), repeat=4):
        text = ("segue a tarefa" if word else "segue isto") + (" https://example.com/p" if link else "")
        expected = (word or recent) and (media or link)
        assert looks(text, media=media, recent=recent) is expected, (word, media, recent, link)
    for link in ("http://a", "HTTPS://EXAMPLE.COM", "www.example", "example.com/a", "a.b.example.com/x",
                 "x (example.com/a)"):
        assert looks(f"tarefa {link}") and not looks(link), link
    for no_link in ("https:// ", "www.", "example.com", "example.com/", "ana@example.com/a", "nota 2.0/3", "e/ou",
                    "//example.com/a", "a.b/c"):
        assert not looks(f"tarefa {no_link}"), no_link


def test_who_calls_the_assistant_by_its_name():
    for name, called in (("Orion", "orion"), ("Sable Fox", "SABLE  fox"), ("\u00d3rion 9", "orion-9"),
                         ("@Orion!", "orion")):
        for text in (f"{called}, o que vem depois?", f"entreguei a tarefa, {called}", f"ol\u00e1 {called} ?"):
            assert looks(text, name=name), (name, text)
            assert T.may_call(text, words=WORDS)
        for text in (f"oi {called}", f"x{called}x, e a tarefa?", "e a tarefa?", "o que vem depois?"):
            assert not looks(text, name=name), (name, text)
    assert not looks("sable e a fox, e a tarefa?", name="Sable Fox")
    for nobody in ("", " ", "!", "a", "@"):
        assert not looks("a tarefa a ? !", name=nobody), nobody
    assert not T.may_call("oi orion", words=WORDS)
    assert T.may_call("oi orion?", words=WORDS) and T.may_call("\u037e?", words=WORDS)


def test_a_text_is_read_up_to_the_limit():
    for size, there in ((4000, True), (4001, False)):
        for said in ("tarefa", "#guilda", "brasao-7", "LIGA-ABCDEF", "orion?"):
            text = f" {said}".rjust(size)
            name = "Orion" if said == "orion?" else ""
            assert looks(text, media=said == "tarefa", name=name) is there, (said, size)
        assert T.has_mission_word(" tarefa".rjust(size), words=WORDS) is league(" missao".rjust(size)) is there
        assert T.may_call("?".rjust(size), words=WORDS) is there


@pytest.mark.parametrize("value", [None, 7, b"a tarefa", ["a tarefa"], {"a": "tarefa"}, ""], ids=repr)
def test_what_is_no_text_says_nothing(value):
    assert not league(value) and not T.has_mission_word(value, words=WORDS) and not T.may_call(value, words=WORDS)
    assert not looks(value, name="Orion") and not looks(value, media=True)
    assert looks(value, media=True, recent=True), "a picture with no caption, right after a word of a mission"


# ── the work ─────────────────────────────────────────────────────────────────────────────────────

PATTERNS = {**patterns_of(T), **{f"{who} code": words._shapes.code for who,
                                 words in (("guild", WORDS), ("nobody", NOBODY))}}


@pytest.mark.parametrize("name", PATTERNS)
def test_a_hostile_text_twice_as_long_is_twice_the_work(name):
    """Counted in tries, and never in seconds."""
    times, made_of = growth(PATTERNS[name], also=[("", unit, tail) for unit, tail in itertools.product(
        ("OS-", "CERT-A", "LIGA2-", "liga-a", "brasao-", "#guilda", "a.b/", "a.a.", "www.a ", "x-"), ("", "9", " "))])
    assert times < 2.5, made_of


def test_what_is_ahead_of_many_short_prefixes_is_looked_at_once(monkeypatch):
    counted: "Counter[str]" = Counter()

    class Seen:
        def match(self, text, at, _real=T._UP_TO_A_DIGIT):
            counted["run"] += 1
            return _real.match(text, at)
    monkeypatch.setattr(T, "_UP_TO_A_DIGIT", Seen())
    for n in (100, 400):
        for tail, codes in (("", []), ("99", [*range(0, 3 * n, 9)])):
            counted.clear()
            found = T._codes("OS-" * n + tail)
            assert counted == {"run": 1}
            assert found == [at for at in codes
                             if at + 7 <= 3 * n + len(tail)], "each takes the four characters after it"


def test_where_a_code_begins_is_where_the_whole_pattern_would_find_it():
    """The same as one pattern that looks ahead of each short prefix, which reads a text of them once for each."""
    whole = re.compile(rf"{T._EDGE}(?:(?:LIGA2|CREDITO){T._HYPHEN}[A-Z0-9]"
                       rf"|(?:OS|CERT){T._HYPHEN}(?=[A-Z-]*[0-9])[A-Z0-9-]{{4}})", re.I)
    pieces, found = ("OS-", "CERT-", "cert\u2011", "LIGA2-", "AB", "7", "-", " ", "\u017f"), 0
    for made in itertools.product(pieces, repeat=5):
        text = "".join(made)
        expected = [m.start() for m in whole.finditer(text)]
        assert T._codes(text) == expected, ascii(text)
        found += bool(expected)
    assert found > 10000
