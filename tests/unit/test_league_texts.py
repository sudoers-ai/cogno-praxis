"""``league.texts``: a league with a hole in its texts does not start, a company's own wording never stops a
reply, and a code that belongs to one person does not reach a room. Every wording is a marker."""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league import pack
from cogno_praxis.league import texts as T
from cogno_praxis.league.keys import LEVELS, make_opening_code
from cogno_praxis.league.private_link import private_link
from cogno_praxis.league.texts import PackRefused, Problem, RoomTextRefused, Texts, TextSpec, room_text
from tests.unit._league_marker import MarkerWords, marker_texts, marker_wording, says

NOTE = TextSpec("lamp.note", "private", ("name", "count"), editable=True)
HALL = TextSpec("lamp.hall", "room", ("name", "code"), editable=True)
CREW = TextSpec("lamp.crew", "team")
READER = TextSpec("lamp.reader", "model", language="en")
SHORT = TextSpec("lamp.short", "private", ("name",), max_chars=30)
SPECS = (NOTE, HALL, CREW, READER, SHORT)
SCOPE = "scope-9"


def _code(hero: "int | None") -> str:
    return make_opening_code(
        email=None, hero=hero, discipline_id="lamps", level=LEVELS[1], opened_on=dt.date(2031, 3, 9),
        due_on=dt.date(2031, 3, 19), hours=2, minutes=30, hint_pct=20, number=417)


ONE_PERSON = _code(612_345_678)
WHOLE_CLASS = _code(None)


class Own:
    """The company's own wordings, by key and language, with what was asked."""

    def __init__(self, **wording):
        self.wording = {tuple(k.split("__")): v for k, v in wording.items()}
        self.asked: list = []

    async def read(self, scope, key, language):
        self.asked.append((scope, key, language))
        return self.wording.get((key.replace(".", "_"), language))


class Heard(list):
    def __call__(self, name, fields):
        self.append((name, dict(fields)))


def _problems(call) -> "list[tuple[str, str, str]]":
    with pytest.raises(PackRefused) as refused:
        call()
    return [(p.file, p.key, p.reason) for p in refused.value.problems]


def _build(specs=SPECS, wording=None, *, languages=("en",), words=None):
    wording = marker_wording(specs, languages) if wording is None else wording
    return Texts(specs, wording, {c: MarkerWords() for c in languages} if words is None else words,
                 languages=languages)


def _scrambled(code: str) -> str:
    """The code with one character of its end changed: it is all there and does not check."""
    return code[:-1] + ("2" if code[-1] != "2" else "3")


# ── a declaration ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("arguments", [
    dict(key="Lamp.note"), dict(key="lamp note"), dict(key="lamp..note"), dict(key=".lamp"), dict(key=""),
    dict(key="lamp.note\n"), dict(key=7), dict(audience="everybody"), dict(audience=None),
    dict(fields=["name"]), dict(fields=("name", "name")), dict(fields=("Name",)), dict(fields=("a.b",)),
    dict(fields=("0",)), dict(fields=(1,)), dict(fields="name"), dict(editable=1), dict(editable="no"),
    dict(language="EN"), dict(language=""), dict(max_chars=0), dict(max_chars=True), dict(max_chars=2.5),
    dict(audience="model", fields=("name",)),
], ids=str)
def test_a_declaration_that_makes_no_sense_is_refused(arguments):
    with pytest.raises(ValueError):
        TextSpec(**{"key": "lamp.note", "audience": "private", **arguments})


def test_a_declaration_has_no_place_for_a_sentence():
    assert list(TextSpec.__dataclass_fields__) == [
        "key", "audience", "fields", "editable", "language", "max_chars"]


def test_the_texts_more_than_one_module_asks_for():
    assert {s.key: (s.audience, s.fields, s.editable) for s in T.SHARED_TEXTS} == {
        "path.code": ("private", ("level", "course", "deadline", "code"), False),
        "path.try_again": ("private", (), False),
        "path.needs_certificate": ("private", ("next", "course"), False),
        "term.out": ("private", (), True),
        "entry.band_without_room": ("private", (), True),
        "entry.title_pending": ("private", (), True),
        "team.batch_failed": ("team", (), False),
        "delivery.try_again": ("room", (), False)}
    assert T.shared("term.out", "path.code") == (T.SHARED_TEXTS[3], T.SHARED_TEXTS[0])
    with pytest.raises(KeyError):
        T.shared("lamp.note")


# ── one wording ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, defect", [
    ("{name}", None), ("{count} {name} {count}", None), ("plain", None), ("{{name}}", None),
    ("{other}", "unknown_field"), ("{}", "unknown_field"), ("{0}", "unknown_field"),
    ("{name.real}", "unknown_field"), ("{name[0]}", "unknown_field"),
    ("{name!r}", "unknown_field"), ("{name:>9}", "unknown_field"),
    ("{name:{count}}", "unknown_field"), ("{ name }", "unknown_field"),
    ("{name", "loose_brace"), ("name}", "loose_brace"), ("{", "loose_brace"),
    ("", "text_empty"), (" \n\t", "text_empty"), (None, "bad_type"), (7, "bad_type"), (b"x", "bad_type"),
], ids=repr)
def test_why_a_wording_cannot_be_used(text, defect):
    assert T.text_defect(NOTE, text) == defect


def test_the_fields_a_wording_asks_for():
    assert T.fields_of("{name} {{x}} {count}{name}") == {"name", "count"}
    assert T.fields_of("plain") == frozenset()
    with pytest.raises(ValueError):
        T.fields_of("{name")


def test_the_limit_of_a_text_counts_its_characters():
    assert T.text_defect(SHORT, "é" * 30) is None
    assert T.text_defect(SHORT, "é" * 31) == "text_too_long"
    assert T.text_defect(TextSpec("lamp.one", "team", max_chars=1), "é") is None


def test_a_text_for_a_model_is_handed_over_as_it_is():
    assert T.text_defect(READER, '{"kept": {') is None
    assert T.text_defect(READER, "") == "text_empty"


@pytest.mark.parametrize("text, invite", [
    ("https://chat.whatsapp.com/AAAA", True), ("CHAT.WhatsApp.com/x", True), ("t.me/+aa", True),
    ("https://telegram.me/joinchat/aa", True), ("tg://join?invite=aa", True), ("T.ME/JoinChat/a", True),
    ("https://wa.me/5500", False), ("https://t.me/lamp_bot?start=a", False), ("plain", False), (None, False),
], ids=repr)
def test_an_invitation_to_a_group(text, invite):
    assert T.has_group_invite(text) is invite
    if isinstance(text, str):
        assert (T.text_defect(HALL, text) == "group_invite") is invite
        assert T.text_defect(NOTE, text) is None    # one person may be invited


@pytest.mark.parametrize("text, defect", [
    (ONE_PERSON, "personal_code"), (f"{{name}} {ONE_PERSON.lower()}, {{code}}", "personal_code"),
    (f"{{name}}{ONE_PERSON}{{code}}", "personal_code"), (f"{{{{{ONE_PERSON}}}}}", "personal_code"),
    (_scrambled(ONE_PERSON), "personal_code"), (f"{ONE_PERSON} t.me/+a", "group_invite"),
    (WHOLE_CLASS, None), ("{code}", None), ("OS-{code}", None), (f"{ONE_PERSON[:12]}{{code}}", None),
    ("OS-{name}{code}", None), ("a" * T.MAX_ROOM_TEXT, None), ("a" * (T.MAX_ROOM_TEXT + 1), "text_too_long"),
], ids=["code", "in_a_sentence", "between_fields", "in_braces", "mistyped", "and_an_invitation", "class", "field",
        "field_after_the_prefix", "cut_by_a_field", "two_fields", "longest", "too_long"])
def test_a_room_wording_that_no_room_would_get_is_refused_at_the_start(text, defect):
    assert T.text_defect(HALL, text) == defect
    built = [("texts/en.json", "lamp.hall", defect)] if defect else []
    wording = {"en": {**marker_wording(SPECS)["en"], "lamp.hall": text}}
    assert [(p.file, p.key, p.reason) for p in T.wording_problems(SPECS, wording, languages=["en"])] == built
    if defect:      # and it is the truth: nothing the fields could say would let it through
        for value in ("", "x", " ", WHOLE_CLASS):
            with pytest.raises(RoomTextRefused):
                room_text(T.fill(text, {"name": value, "code": value}))


def test_one_person_may_be_given_their_own_code():
    for spec in (NOTE, CREW, READER):
        assert T.text_defect(spec, ONE_PERSON) is None


# ── the package ──────────────────────────────────────────────────────────────────────────────────────

def test_a_key_without_wording_stops_the_start():
    wording = marker_wording(SPECS)
    del wording["en"]["lamp.crew"], wording["en"]["lamp.reader"]
    assert _problems(lambda: _build(wording=wording)) == [
        ("texts/en.json", "lamp.crew", "key_missing"), ("texts/en.json", "lamp.reader", "key_missing")]


def test_every_problem_is_said_at_once_and_no_value_is():
    wording = {"en": {"lamp.note": "@@VALUE@@ {other}", "lamp.crew": "@@VALUE@@ {", "lamp.reader": "x",
                      "lamp.hall": "@@VALUE@@ t.me/+a", "lamp.short": "@@VALUE@@" * 4,
                      "lamp.gone": "@@VALUE@@", "@@VALUE@@ as a key": "x"}}
    with pytest.raises(PackRefused) as refused:
        _build(wording=wording)
    assert [str(p) for p in refused.value.problems] == [
        "texts/en.json: lamp.note: unknown_field", "texts/en.json: lamp.crew: loose_brace",
        "texts/en.json: lamp.hall: group_invite", "texts/en.json: lamp.short: text_too_long",
        "texts/en.json: lamp.gone: key_unknown", "texts/en.json: ?: key_unknown"]
    assert str(refused.value).count("\n") == 5
    assert "@@VALUE@@" not in str(refused.value) + repr(refused.value) + repr(refused.value.problems)


def test_one_key_declared_twice():
    other = TextSpec("lamp.crew", "private")
    assert _problems(lambda: _build((*SPECS, other), marker_wording(SPECS))) == [
        ("league.json", "lamp.crew", "key_twice")]
    assert _build((*SPECS, CREW)).spec("lamp.crew") is CREW    # the same words twice are one


@pytest.mark.parametrize("languages, problem", [
    ((), "bad_type"), (("EN",), "bad_type"), ((None,), "bad_type"), (("en", "en"), "key_twice"),
    (("pt-BR", "pt-br"), "key_twice"),
], ids=str)
def test_the_languages_of_a_package(languages, problem):
    found = _problems(lambda: _build((), {}, languages=languages, words={"en": MarkerWords()}))
    assert ("league.json", "languages", problem) in found


def test_a_wording_or_words_in_a_language_the_league_does_not_speak():
    wording = {**marker_wording(SPECS), "pt": {}, "@@VALUE@@": {}}
    assert _problems(lambda: _build(wording=wording)) == [
        ("texts/pt.json", "", "unknown_language"), ("?", "", "unknown_language")]
    assert _problems(lambda: _build(words={"en": MarkerWords(), "pt": MarkerWords(), "@": 1})) == [
        ("phrases/pt.json", "", "unknown_language"), ("?", "", "unknown_language")]
    assert _problems(lambda: _build(words={})) == [("phrases/en.json", "", "file_missing")]


def test_a_text_of_one_language_lives_only_there():
    here = TextSpec("lamp.local", "private", language="pt")
    assert _problems(lambda: _build((here,), {"en": {}}, languages=("en",))) == [
        ("league.json", "lamp.local", "unknown_language")]
    misplaced = {"en": {"lamp.local": "x"}, "pt": {}}
    assert _problems(lambda: _build((here,), misplaced, languages=("en", "pt"))) == [
        ("texts/en.json", "lamp.local", "unknown_language"),
        ("texts/pt.json", "lamp.local", "key_missing")]
    built = _build((here,), languages=("en", "pt"))
    assert built.packaged("lamp.local", "en") == says("lamp.local", _in="pt")
    assert built.language_of("lamp.local", "en") == "pt"


def test_what_another_language_leaves_out_is_a_gap_and_goes_out_in_the_first():
    wording = marker_wording(SPECS, ("en", "pt"))
    del wording["pt"]["lamp.crew"]
    assert T.wording_problems(SPECS, wording, languages=("en", "pt")) == []
    assert T.wording_gaps(SPECS, wording, languages=("en", "pt")) == [
        Problem("texts/pt.json", "lamp.crew", "key_missing")]
    built = _build(wording=wording, languages=("en", "pt"))
    assert built.packaged("lamp.crew", "pt") == says("lamp.crew")
    assert built.packaged("lamp.short", "pt", name="Bo") == says("lamp.short", _in="pt", name="Bo")


def test_a_module_that_asks_for_a_text_the_package_does_not_have_does_not_start():
    texts = marker_texts(SPECS)
    texts.require(SPECS)
    texts.require([TextSpec("lamp.crew", "team")])
    assert _problems(lambda: texts.require([
        CREW, TextSpec("lamp.gone", "private"), TextSpec("lamp.note", "private", ("name",))])) == [
        ("league.json", "lamp.gone", "key_missing"), ("league.json", "lamp.note", "key_twice")]


def test_the_package_does_not_change_under_the_texts():
    wording = marker_wording(SPECS)
    built = _build(wording=wording)
    wording["en"]["lamp.crew"] = "{"
    assert built.packaged("lamp.crew", "en") == says("lamp.crew")


# ── one text, filled ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_text_is_filled_with_its_fields():
    texts = marker_texts(SPECS, languages=("en", "pt"))
    assert await texts.render(SCOPE, "lamp.note", "en", name="Bo", count="3") == says(
        "lamp.note", name="Bo", count="3")
    assert await texts.render(SCOPE, "lamp.crew", "pt") == says("lamp.crew", _in="pt")


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, read", [
    ("pt", "pt"), ("PT", "pt"), ("pt_PT", "pt"), ("pt-BR", "pt-BR"), (" pt_br ", "pt-BR"), ("en-GB", "en"),
    ("fr", "en"), ("", "en"), (None, "en"),
], ids=repr)
async def test_a_language_is_read_as_the_package_has_it(asked, read):
    own = Own()
    texts = marker_texts(SPECS, languages=("en", "pt", "pt-BR"), own=own)
    said = says("lamp.crew", _in=None if read == "en" else read)
    assert await texts.render(SCOPE, "lamp.crew", asked) == said
    assert own.asked == [(SCOPE, "lamp.crew", read)]
    assert texts.language_of("lamp.crew", asked) == read


def test_the_words_of_a_language():
    en, pt = MarkerWords(), MarkerWords()
    texts = _build(languages=("en", "pt"), words={"en": en, "pt": pt})
    assert texts.words("pt-BR") is pt and texts.words("en") is en and texts.words("fr") is en
    assert _build(languages=("en", "pt"), words={"en": en}).words("pt") is en


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["{count}", "{", "}}", "{name}", "{0.real}"])
async def test_a_brace_inside_a_value_is_only_a_brace(value):
    texts = marker_texts(SPECS, own=Own(lamp_note__en="{{{name}}} {count}"))
    assert await texts.render(SCOPE, "lamp.note", "en", name=value, count="3") == "{" + value + "} 3"
    fields = {"name": value, "count": "3"}
    assert texts.packaged("lamp.note", "en", **fields) == says("lamp.note", **fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {}, {"name": "Bo"}, {"name": "Bo", "count": "3", "extra": "x"}, {"name": "Bo", "count": 3},
    {"name": None, "count": "3"}], ids=str)
async def test_a_call_with_other_fields_fails_whatever_the_wording_is(fields):
    texts = marker_texts(SPECS, own=Own(lamp_note__en="no field at all"))
    with pytest.raises(TypeError):
        await texts.render(SCOPE, "lamp.note", "en", **fields)
    with pytest.raises(TypeError):
        texts.packaged("lamp.note", "en", **fields)


@pytest.mark.asyncio
async def test_a_text_that_does_not_exist_is_not_an_empty_reply():
    texts = marker_texts(SPECS)
    for call in (texts.render, texts.room):
        with pytest.raises(KeyError):
            await call(SCOPE, "lamp.gone", "en")
    with pytest.raises(KeyError):
        texts.packaged("lamp.gone", "en")
    with pytest.raises(KeyError):
        texts.language_of("lamp.gone", "en")
    assert texts.spec("lamp.gone") is None


@pytest.mark.asyncio
async def test_a_field_may_be_called_anything():
    spec = TextSpec("lamp.odd", "private", ("scope", "key", "language", "self"))
    fields = {"scope": "a", "key": "b", "language": "c", "self": "d"}
    assert await marker_texts([spec]).render(SCOPE, "lamp.odd", "en", **fields) == says("lamp.odd", **fields)


# ── the company's own wording ────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_company_wording_comes_first_and_only_in_its_language():
    own = Own(lamp_note__en="{count}!{name}", lamp_reader__en="{kept")
    heard = Heard()
    texts = marker_texts(SPECS, languages=("en", "pt"), own=own, events=heard)
    assert await texts.render(SCOPE, "lamp.note", "en", name="Bo", count="3") == "3!Bo"
    assert await texts.render(SCOPE, "lamp.note", "pt", name="Bo", count="3") == says(
        "lamp.note", _in="pt", name="Bo", count="3")
    assert await texts.render(SCOPE, "lamp.reader", "pt") == "{kept"
    assert texts.packaged("lamp.note", "en", name="Bo", count="3") == says("lamp.note", name="Bo", count="3")
    assert heard == []


@pytest.mark.asyncio
@pytest.mark.parametrize("wording, code", [
    ("@@VALUE@@ {other}", "unknown_field"), ("@@VALUE@@ {name.real}", "unknown_field"),
    ("@@VALUE@@ {", "loose_brace"), ("   ", "text_empty"), (["@@VALUE@@"], "bad_type"),
], ids=repr)
async def test_a_company_wording_that_cannot_be_filled_does_not_stop_the_reply(wording, code):
    heard = Heard()
    texts = marker_texts(SPECS, own=Own(lamp_note__en=wording), events=heard)
    assert await texts.render(SCOPE, "lamp.note", "en", name="@@VALUE@@", count="3") == says(
        "lamp.note", name="@@VALUE@@", count="3")
    assert heard == [("text_broken", {"scope": SCOPE, "key": "lamp.note", "code": code})]
    # Nobody has to be listening.
    silent = marker_texts(SPECS, own=Own(lamp_note__en=wording))
    assert await silent.render(SCOPE, "lamp.note", "en", name="Bo", count="3") == says(
        "lamp.note", name="Bo", count="3")


@pytest.mark.asyncio
@pytest.mark.parametrize("nothing", [None, ""])
async def test_no_wording_of_its_own_is_nothing_to_tell(nothing):
    heard = Heard()
    texts = marker_texts(SPECS, own=Own(lamp_crew__en=nothing), events=heard)
    assert await texts.render(SCOPE, "lamp.crew", "en") == says("lamp.crew")
    assert heard == []


@pytest.mark.asyncio
async def test_a_store_that_fails_is_not_a_wording_that_is_missing():
    class Down:
        async def read(self, scope, key, language):
            raise ConnectionError

    texts = marker_texts(SPECS, own=Down())
    with pytest.raises(ConnectionError):
        await texts.render(SCOPE, "lamp.crew", "en")
    assert texts.packaged("lamp.crew", "en") == says("lamp.crew")


# ── what a room may read ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    ONE_PERSON, f"a\n{ONE_PERSON}\nb", ONE_PERSON.lower(), f"x{ONE_PERSON}",
    ONE_PERSON.replace("-", "\u2011"),
    ONE_PERSON[:8] + "\u200b" + ONE_PERSON[8:], ONE_PERSON[:8] + "\n" + ONE_PERSON[8:],
    ONE_PERSON[:8] + " " + ONE_PERSON[8:], ONE_PERSON[:3] + " " + ONE_PERSON[3:], WHOLE_CLASS + ONE_PERSON,
    f"{WHOLE_CLASS} {ONE_PERSON}", f"OS-{ONE_PERSON}", _scrambled(ONE_PERSON), _scrambled(WHOLE_CLASS),
], ids=["alone", "in_a_text", "small", "glued", "dash", "invisible", "cut_line", "spaced", "spaced_head",
        "glued_to_a_class", "after_a_class", "twice_the_prefix", "mistyped", "class_mistyped"])
def test_the_code_of_one_person_never_becomes_a_room_text(text):
    with pytest.raises(RoomTextRefused) as refused:
        room_text(text)
    assert ONE_PERSON[3:9] not in str(refused.value) + repr(refused.value)
    assert isinstance(refused.value, ValueError)


@pytest.mark.parametrize("text", [
    WHOLE_CLASS, f"a {WHOLE_CLASS} b {WHOLE_CLASS.lower()}", "plain", "", "OS-", "os-22", "cursos-2 e 3",
    "os-2 alunos novos da turma de hoje", "OS-2 " + "a" * 40,
], ids=["class", "class_twice", "plain", "empty", "prefix", "short", "word", "prose", "prose_that_is_long"])
def test_what_a_room_may_read(text):
    assert room_text(text) == text


@pytest.mark.parametrize("text", [None, b"OS-", 7, "a" * (T.MAX_ROOM_TEXT + 1)],
                         ids=["none", "bytes", "number", "too_long"])
def test_a_text_that_cannot_be_checked_is_not_a_room_text(text):
    with pytest.raises(RoomTextRefused):
        room_text(text)


def test_the_longest_text_is_checked_to_its_end():
    assert T.MAX_ROOM_TEXT == 65_536
    text = "a" * (T.MAX_ROOM_TEXT - len(ONE_PERSON) - 1) + " "
    assert room_text(text + WHOLE_CLASS)
    with pytest.raises(RoomTextRefused):
        room_text(text + ONE_PERSON)


@pytest.mark.asyncio
async def test_a_room_text_is_filled_and_checked():
    texts = marker_texts(SPECS)
    assert await texts.room(SCOPE, "lamp.hall", "en", name="Bo", code=WHOLE_CLASS) == says(
        "lamp.hall", name="Bo", code=WHOLE_CLASS)
    with pytest.raises(RoomTextRefused):
        await texts.room(SCOPE, "lamp.hall", "en", name="Bo", code=ONE_PERSON)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["lamp.note", "lamp.crew", "lamp.reader"])
async def test_a_text_for_somebody_else_is_not_a_room_text(key):
    texts = marker_texts(SPECS)
    fields = dict.fromkeys(texts.spec(key).fields, "x")
    with pytest.raises(ValueError):
        await texts.room(SCOPE, key, "en", **fields)


@pytest.mark.asyncio
async def test_a_company_wording_with_the_code_of_one_person_gives_way_to_the_package():
    heard = Heard()
    texts = marker_texts(SPECS, own=Own(lamp_hall__en=f"{{name}} {ONE_PERSON}"), events=heard)
    assert await texts.room(SCOPE, "lamp.hall", "en", name="Bo", code="x") == says(
        "lamp.hall", name="Bo", code="x")
    assert heard == [("text_broken", {"scope": SCOPE, "key": "lamp.hall", "code": "personal_code"})]


@pytest.mark.asyncio
async def test_a_value_with_the_code_of_one_person_stops_the_room_text_even_with_a_company_wording():
    texts = marker_texts(SPECS, own=Own(lamp_hall__en="{name} {code}"))
    assert await texts.room(SCOPE, "lamp.hall", "en", name="Bo", code=WHOLE_CLASS) == f"Bo {WHOLE_CLASS}"
    with pytest.raises(RoomTextRefused):
        await texts.room(SCOPE, "lamp.hall", "en", name=ONE_PERSON, code=WHOLE_CLASS)


INVITES = ("https://chat.whatsapp.com/Example0", "t.me/+example", "https://telegram.me/joinchat/example",
           "TG://join?invite=example", private_link("telegram", {"private": {"tg": "+example"}}, "entry"))


@pytest.mark.parametrize("invite", INVITES)
def test_the_invitation_to_a_group_never_becomes_a_room_text(invite):
    with pytest.raises(RoomTextRefused) as refused:
        room_text(f"a {invite} b")
    assert "example" not in (str(refused.value) + repr(refused.value)).lower()


def test_a_link_to_the_private_chat_is_not_an_invitation():
    for channel in ("telegram", "whatsapp"):
        link = private_link(channel, {"private": {"wa": "+1 555 0100", "tg": "@example_bot"}}, "entry")
        assert link and room_text(link) == link


def _room_specs() -> "list[TextSpec]":
    """Every room text there is: the ones of this file, the shared ones and those of each part."""
    parts = [spec for part in pack.PARTS for spec in pack._texts_of(part) or ()]
    return [spec for spec in dict.fromkeys((*SPECS, *T.SHARED_TEXTS, *parts)) if spec.audience == "room"]


@pytest.mark.asyncio
@pytest.mark.parametrize("invite", INVITES)
async def test_no_field_of_a_room_text_carries_an_invitation(invite):
    specs = _room_specs()
    assert HALL in specs
    texts = marker_texts(specs)
    for spec in specs:
        fields = dict.fromkeys(spec.fields, "x")
        assert await texts.room(SCOPE, spec.key, "en", **fields) == says(spec.key, **fields)
        for name in spec.fields:
            with pytest.raises(RoomTextRefused):
                await texts.room(SCOPE, spec.key, "en", **{**fields, name: invite})


@pytest.mark.asyncio
async def test_a_company_wording_that_makes_an_invitation_of_a_value_gives_way_to_the_package():
    heard = Heard()
    texts = marker_texts(SPECS, own=Own(lamp_hall__en="{name} https://t.me/{code}"), events=heard)
    assert await texts.room(SCOPE, "lamp.hall", "en", name="Bo", code="+x") == says(
        "lamp.hall", name="Bo", code="+x")
    assert heard == [("text_broken", {"scope": SCOPE, "key": "lamp.hall", "code": "group_invite"})]


# ── the page that edits them ─────────────────────────────────────────────────────────────────────────

def test_what_an_editing_page_lists():
    texts = marker_texts(SPECS, languages=("en", "pt"))
    listed = texts.entries("pt-BR")
    assert [entry["key"] for entry in listed] == [spec.key for spec in SPECS]
    assert listed[0] == {"key": "lamp.note", "audience": "private", "fields": ["name", "count"],
                         "editable": True, "wording": "<pt:lamp.note count={count} name={name}>"}
    assert listed[3] == {"key": "lamp.reader", "audience": "model", "fields": [], "editable": False,
                         "wording": "<lamp.reader>", "language": "en"}
    assert listed[4]["max_chars"] == 30 and "language" not in listed[4]
