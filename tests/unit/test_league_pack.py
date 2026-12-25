"""``league.pack`` and ``league.check``: a folder is refused for one closed reason per mistake, all of them at
once, and no value in it is ever shown. Everything in the folders is invented."""

from __future__ import annotations

import ast
import copy
import dataclasses
import datetime as dt
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from cogno_praxis.league import check
from cogno_praxis.league import pack as P
from cogno_praxis.league.keys import LEVELS, make_opening_code
from cogno_praxis.league.pack import Course, PackRefused, Problem, load_pack
from cogno_praxis.league.question_bank import BankGrammar, QuestionLines
from cogno_praxis.league.texts import SHARED_TEXTS, Texts, TextSpec

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "league_pack"
SECRET = "@@VALUE@@"
FILES = {name: json.loads((EXAMPLE / name).read_text(encoding="utf-8"))
         for name in ("league.json", "texts/en.json", "phrases/en.json")}


def _write(folder: Path, files: dict) -> Path:
    """The example with ``files`` over it. ``None`` leaves a file out, and bytes are written as they are."""
    for name, content in {**FILES, **files}.items():
        if content is None:
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
    return folder


def _league(**changes) -> dict:
    """``league.json`` of the example with some fields changed. ``KeyError`` takes one out."""
    data = {**copy.deepcopy(FILES["league.json"]), **changes}
    return {key: value for key, value in data.items() if value is not KeyError}


def _found(folder: Path) -> "list[tuple[str, str, str]]":
    with pytest.raises(PackRefused) as refused:
        load_pack(folder)
    problems = refused.value.problems
    shown = str(refused.value) + repr(refused.value) + repr(problems)
    assert SECRET not in shown and all(p.reason in P.REASONS for p in problems)
    # Nothing that caused it is kept, so a traceback does not show it either.
    assert refused.value.__cause__ is None and refused.value.__context__ is None
    return [(p.file, p.key, p.reason) for p in problems]


# ── a package that can be used ───────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_example_is_a_package():
    pack = load_pack(EXAMPLE)
    assert (pack.name, pack.languages, pack.parts, pack.gaps) == ("Example League", ("en",), (), ())
    assert len(pack.titles) == 7 and pack.titles[0] == "White" and pack.titles[6] == "Black"
    assert pack.courses == (Course("example_course", "Example Course", 12),)
    assert dict(pack.badges) == {1: "Example Badge"}
    assert dict(pack.documents) == {"questions": "Example questions:", "exams": "Example exam:"}
    assert [spec.key for spec in pack.specs] == ["example.greeting", "example.receipt", "example.team_note"]
    assert not any(spec.editable for spec in pack.specs)    # nobody offers a text for editing by omission
    texts = Texts(pack.specs, pack.wording, pack.words, languages=pack.languages)
    assert await texts.render("scope-1", "example.greeting", "en", name="Ana") == "Hello, Ana."
    words = texts.words("en")
    assert (words.word("title", "6"), words.word("registry_title", "0"), words.word("badge", "1")) == (
        "Black", "White", "Example Badge")
    assert load_pack(str(EXAMPLE)).wording == pack.wording


def test_a_package_shows_no_name_and_no_text(tmp_path):
    folder = _write(tmp_path, {
        "league.json": _league(name=SECRET, titles=[SECRET] * 7, badges={"3": SECRET},
                               courses=[{"id": "c_1", "name": SECRET, "steps": 0}],
                               documents={"questions": f"a {SECRET}:", "exams": f"b {SECRET}:"}),
        "texts/en.json": {**FILES["texts/en.json"], "example.greeting": SECRET}})
    assert SECRET not in repr(load_pack(folder))


def test_a_second_language_may_leave_things_out(tmp_path):
    folder = _write(tmp_path, {
        "league.json": _league(languages=["en", "pt-BR"]),
        "texts/pt-BR.json": {"example.greeting": "{name}!"}, "phrases/pt-BR.json": {"unnamed": "?{tail}"}})
    pack = load_pack(folder)
    gaps = [(gap.file, gap.key, gap.reason) for gap in pack.gaps]
    assert gaps[:2] == [("texts/pt-BR.json", "example.receipt", "key_missing"),
                        ("texts/pt-BR.json", "example.team_note", "key_missing")]
    assert ("phrases/pt-BR.json", "people.more", "key_missing") in gaps
    assert ("phrases/pt-BR.json", "unnamed", "key_missing") not in gaps
    texts = Texts(pack.specs, pack.wording, pack.words, languages=pack.languages)
    assert texts.packaged("example.greeting", "pt", name="Bo") == "Hello, Bo."   # «pt» is not «pt-BR»
    assert texts.packaged("example.greeting", "pt-BR", name="Bo") == "Bo!"
    assert texts.words("pt-BR").unnamed("12") == "?12" and texts.words("pt-BR").people(["a"], 2) == "a (+2)"
    assert texts.words("pt-BR").word("title", "1") == "Yellow"


# ── one broken folder for each reason ────────────────────────────────────────────────────────────────

L, T, W = "league.json", "texts/en.json", "phrases/en.json"
TEXTS = FILES[T]
PHRASES = FILES[W]
OWN = FILES[L]["own_texts"]
COURSE = FILES[L]["courses"][0]
ONE_PERSON = make_opening_code(
    email=None, hero=612_345_678, discipline_id="lamps", level=LEVELS[1], opened_on=dt.date(2031, 3, 9),
    due_on=dt.date(2031, 3, 19), hours=2, minutes=30, hint_pct=20, number=417)

BROKEN = {
    "file_missing": [({L: None}, [(L, "", "file_missing")]),
                     ({T: None}, [(T, "", "file_missing")]),
                     ({T: None, W: None}, [(T, "", "file_missing"), (W, "", "file_missing")])],
    "file_unknown": [({"questions.json": {"a": SECRET}}, [("questions.json", "", "file_unknown")]),
                     ({"texts/pt.json": {"a": SECRET}}, [("texts/pt.json", "", "file_unknown")]),
                     ({"phrases/notes.txt": b"@@VALUE@@"}, [("phrases/notes.txt", "", "file_unknown")]),
                     ({f"{SECRET} x.json": {}}, [("?", "", "file_unknown")]),
                     ({"answers/en.json": {"a": SECRET}}, [("answers", "", "file_unknown")])],
    "file_too_big": [({T: b" " * P.MAX_FILE_BYTES + b"{}"}, [(T, "", "file_too_big")])],
    "bad_json": [({L: b'{"pack": 1, "@@VALUE@@"'}, [(L, "", "bad_json")]),
                 ({T: b""}, [(T, "", "bad_json")]), ({T: b"\xff\xfe"}, [(T, "", "bad_json")]),
                 ({T: b'\xef\xbb\xbf{}'}, [(T, "", "bad_json")]),
                 ({L: b'{"pack": NaN}'}, [(L, "", "bad_json")]),
                 ({L: b'{"pack": ' + b"9" * 5_000 + b"}"}, [(L, "", "bad_json")]),
                 ({L: b'{"pack": ' + b"9" * 19 + b"}"}, [(L, "", "bad_json")]),
                 ({W: b"[" * 100_000}, [(W, "", "bad_json")])],
    "bad_type": [({L: [SECRET]}, [(L, "", "bad_type")]), ({T: SECRET}, [(T, "", "bad_type")]),
                 ({L: _league(pack=2)}, [(L, "pack", "bad_type")]),
                 ({L: _league(pack=True)}, [(L, "pack", "bad_type")]),
                 ({L: _league(pack=1.0)}, [(L, "pack", "bad_type")]),
                 ({L: _league(name=[SECRET])}, [(L, "name", "bad_type")]),
                 ({L: _league(name=f"{SECRET}\n")}, [(L, "name", "bad_type")]),
                 ({L: _league(languages="en")}, [(L, "languages", "bad_type")]),
                 ({L: _league(languages=[])}, [(L, "languages", "bad_type")]),
                 ({L: _league(languages=["en", SECRET])}, [(L, "languages", "bad_type")]),
                 ({L: _league(titles={"0": SECRET})}, [(L, "titles", "bad_type")]),
                 ({L: _league(titles=[*"abcdef", 7])}, [(L, "titles", "bad_type")]),
                 ({L: _league(courses={})}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[SECRET])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "id": f"{SECRET} 1"}])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "id": "c\n"}])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "id": "liga"}])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "id": "_exit"}])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "id": 7}])}, [(L, "courses", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "steps": -1}])},
                  [(L, "courses.example_course", "bad_type")]),
                 ({L: _league(courses=[{**COURSE, "steps": True}])},
                  [(L, "courses.example_course", "bad_type")]),
                 ({L: _league(badges=[SECRET])}, [(L, "badges", "bad_type")]),
                 ({L: _league(badges={"1": 7})}, [(L, "badges.1", "bad_type")]),
                 ({L: _league(documents=SECRET)}, [(L, "documents", "bad_type")]),
                 ({L: _league(documents={"questions": "Bank:", "exams": SECRET})},
                  [(L, "documents.exams", "bad_type")]),
                 ({L: _league(documents={"questions": f" {SECRET}:", "exams": ":"})},
                  [(L, "documents.questions", "bad_type"), (L, "documents.exams", "bad_type")]),
                 ({L: _league(parts=SECRET)}, [(L, "parts", "bad_type")]),
                 ({L: _league(own_texts={**OWN, "example.more": SECRET})}, [(L, "example.more", "bad_type")]),
                 ({L: _league(own_texts={**OWN, "example.more": {"audience": SECRET}})},
                  [(L, "example.more", "bad_type")]),
                 ({L: _league(own_texts={**OWN, "example.more": {"audience": ["room"]}})},
                  [(L, "example.more", "bad_type")]),
                 ({L: _league(own_texts={**OWN, "example.more": {"audience": "room", "fields": [[SECRET]]}})},
                  [(L, "example.more", "bad_type")]),
                 ({L: _league(own_texts={**OWN, "example.more": {"audience": "room", "fields": "ab"}})},
                  [(L, "example.more", "bad_type")]),
                 ({L: _league(own_texts={**OWN, f"{SECRET} x": {"audience": "room"}})},
                  [(L, "?", "bad_type")]),
                 ({T: {**TEXTS, "example.greeting": [SECRET]}}, [(T, "example.greeting", "bad_type")]),
                 ({W: {**PHRASES, "day": 7}}, [(W, "day", "bad_type")])],
    "key_twice": [({T: b'{"example.greeting": "@@VALUE@@", "example.greeting": "x"}'},
                   [(T, "example.greeting", "key_twice")]),
                  ({T: b'{"@@VALUE@@ a": "x", "@@VALUE@@ a": "x"}'}, [(T, "?", "key_twice")]),
                  ({L: _league(languages=["en", "en"])}, [(L, "languages", "key_twice")]),
                  ({L: _league(courses=[COURSE, {**COURSE, "name": SECRET}])},
                   [(L, "courses.example_course", "key_twice")]),
                  ({L: _league(documents={"questions": "Exam:", "exams": "EXAM: 2:"})},
                   [(L, "documents", "key_twice")]),
                  ({L: _league(documents={"questions": "EXAM: 2:", "exams": "Exam:"})},
                   [(L, "documents", "key_twice")]),
                  ({L: _league(documents={"questions": "Próva:", "exams": "prova:"})},
                   [(L, "documents", "key_twice")]),
                  ({L: _league(documents={"questions": "The  exam:", "exams": "the exam :"})},
                   [(L, "documents", "key_twice")])],
    "key_unknown": [({L: _league(answers=SECRET)}, [(L, "answers", "key_unknown")]),
                    ({L: {**_league(), f"{SECRET} a": 1}}, [(L, "?", "key_unknown")]),
                    ({L: _league(courses=[{**COURSE, "price": SECRET}])}, [(L, "courses", "key_unknown")]),
                    ({L: _league(badges={"01": SECRET})}, [(L, "badges", "key_unknown")]),
                    ({L: _league(badges={SECRET: "x"})}, [(L, "badges", "key_unknown")]),
                    ({L: _league(badges={"16376": SECRET})}, [(L, "badges", "key_unknown")]),
                    ({L: _league(badges={"\u0661": SECRET})}, [(L, "badges", "key_unknown")]),
                    ({L: _league(documents={**FILES[L]["documents"], "keys": SECRET})},
                     [(L, "documents", "key_unknown")]),
                    ({L: _league(own_texts={**OWN, "example.greeting": {
                        "audience": "private", "fields": ["name"], "wording": SECRET}})},
                     [(L, "example.greeting", "key_unknown")]),
                    ({T: {**TEXTS, "example.more": SECRET}}, [(T, "example.more", "key_unknown")]),
                    ({W: {**PHRASES, "month": SECRET}}, [(W, "month", "key_unknown")])],
    "key_missing": [({L: _league(name=KeyError)}, [(L, "name", "key_missing")]),
                    ({L: _league(languages=KeyError)}, [(L, "languages", "key_missing")]),
                    ({L: _league(titles=KeyError, own_texts=KeyError), T: {}},
                     [(L, "titles", "key_missing"), (L, "own_texts", "key_missing")]),
                    ({L: _league(courses=[{"id": "c1", "name": SECRET}])}, [(L, "courses", "key_missing")]),
                    ({L: _league(documents={"exams": f"{SECRET}:"})}, [(L, "documents", "key_missing")]),
                    ({L: _league(own_texts={**OWN, "example.more": {}})},
                     [(L, "example.more", "key_missing")]),
                    ({T: {k: v for k, v in TEXTS.items() if k != "example.receipt"}},
                     [(T, "example.receipt", "key_missing")]),
                    ({W: {k: v for k, v in PHRASES.items() if k != "day"}}, [(W, "day", "key_missing")])],
    "part_unknown": [({L: _league(parts=["lamps"])}, [(L, "lamps", "part_unknown")]),
                     ({L: _league(parts=[SECRET, 7, None, ["awards"]])}, [(L, "?", "part_unknown")] * 4),
                     ({L: _league(parts=["keys"])}, [(L, "keys", "part_unknown")])],
    "titles_not_seven": [({L: _league(titles=[SECRET] * 6)}, [(L, "titles", "titles_not_seven")]),
                         ({L: _league(titles=[SECRET] * 8)}, [(L, "titles", "titles_not_seven")])],
    "text_empty": [({L: _league(name=" ")}, [(L, "name", "text_empty")]),
                   ({L: _league(titles=[*"abcdef", ""])}, [(L, "titles", "text_empty")]),
                   ({L: _league(courses=[{**COURSE, "name": ""}])},
                    [(L, "courses.example_course", "text_empty")]),
                   ({L: _league(documents={"questions": "", "exams": "x:"})},
                    [(L, "documents.questions", "text_empty")]),
                   ({T: {**TEXTS, "example.greeting": "\n"}}, [(T, "example.greeting", "text_empty")]),
                   ({W: {**PHRASES, "unnamed": ""}}, [(W, "unnamed", "text_empty")])],
    "text_too_long": [({L: _league(badges={"1": SECRET * 23})}, [(L, "badges.1", "text_too_long")]),
                      ({L: _league(own_texts={**OWN, "example.greeting": {
                          "audience": "private", "fields": ["name"], "max_chars": 9}})},
                       [(T, "example.greeting", "text_too_long")])],
    "unknown_field": [({T: {**TEXTS, "example.greeting": "@@VALUE@@ {name.real}"}},
                       [(T, "example.greeting", "unknown_field")]),
                      ({W: {**PHRASES, "day": "{hour}"}}, [(W, "day", "unknown_field")])],
    "loose_brace": [({T: {**TEXTS, "example.greeting": "@@VALUE@@ {name"}},
                     [(T, "example.greeting", "loose_brace")]),
                    ({W: {**PHRASES, "day": "}"}}, [(W, "day", "loose_brace")])],
    "group_invite": [({L: _league(own_texts={**OWN, "example.greeting": {"audience": "room"}}),
                       T: {**TEXTS, "example.greeting": "@@VALUE@@ t.me/+a"}},
                      [(T, "example.greeting", "group_invite")]),
                     ({L: _league(titles=[*"abcdef", "https://chat.whatsapp.com/a"])},
                      [(L, "titles", "group_invite")])],
    "personal_code": [({L: _league(own_texts={**OWN, "example.greeting": {"audience": "room"}}),
                        T: {**TEXTS, "example.greeting": f"@@VALUE@@ {ONE_PERSON}"}},
                       [(T, "example.greeting", "personal_code")])],
    "unknown_language": [({L: _league(own_texts={**OWN, "example.greeting": {
        "audience": "private", "fields": ["name"], "language": "pt"}})},
        [(T, "example.greeting", "unknown_language"), (L, "example.greeting", "unknown_language")])],
}
CASES = [(files, found) for cases in BROKEN.values() for files, found in cases]


def test_every_reason_has_a_folder():
    assert set(BROKEN) == set(P.REASONS) and len(P.REASONS) == 17
    assert all(reason in [r for _, _, r in found] for reason, cases in BROKEN.items() for _, found in cases)


@pytest.mark.parametrize("files, found", CASES,
                         ids=[f"{reason}-{k}" for reason, cases in BROKEN.items() for k in range(len(cases))])
def test_a_folder_that_is_refused(tmp_path, capsys, files, found):
    folder = _write(tmp_path, files)
    assert _found(folder) == found
    assert check.main([str(folder)]) == check.REFUSED == 1
    out = capsys.readouterr()
    assert out.err == "" and out.out.splitlines() == [f"{f}: {k or '-'}: {r}" for f, k, r in found]


@pytest.mark.parametrize("mark", [
    "Exam:", "Prova  final:", "exam :", "Exam: 2:", "Exam", ":", " Exam:", "Exam: ", "\u00a0:"], ids=ascii)
def test_a_package_and_a_grammar_take_the_same_marks(tmp_path, mark):
    lines = QuestionLines(course="Course", question="Question", answer="Answer", why="Why", material="Material",
                          max_material=90)

    def taken(read) -> bool:
        try:
            read()
        except (PackRefused, ValueError):
            return False
        return True

    folder = _write(tmp_path, {L: _league(documents={"questions": "Bank of questions:", "exams": mark})})
    assert taken(lambda: load_pack(folder)) is taken(lambda: BankGrammar(
        title=mark, sections={"First": LEVELS[0]}, level_words={LEVELS[0]: "first"}, id_letters={LEVELS[0]: "F"},
        lines=lines, steps="Steps", extras="Extras"))


def test_a_folder_says_everything_at_once(tmp_path):
    folder = _write(tmp_path, {
        "extra.json": {}, L: _league(pack=3, titles=[], parts=["lamps"]),
        T: {**TEXTS, "example.greeting": "{x}"}, W: {**PHRASES, "day": ""}})
    assert _found(folder) == [
        ("extra.json", "", "file_unknown"), (L, "pack", "bad_type"), (L, "titles", "titles_not_seven"),
        (L, "lamps", "part_unknown"), (T, "example.greeting", "unknown_field"), (W, "day", "text_empty")]


def test_only_what_a_second_language_leaves_out_is_a_gap(tmp_path):
    folder = _write(tmp_path, {L: _league(languages=["en", "pt"]), "texts/pt.json": {},
                               "phrases/pt.json": {"day": "{hour}", "unnamed": "", "month": SECRET}})
    assert _found(folder) == [("phrases/pt.json", "day", "unknown_field"),
                              ("phrases/pt.json", "unnamed", "text_empty"),
                              ("phrases/pt.json", "month", "key_unknown")]


def test_a_file_that_was_not_read_is_said_once(tmp_path):
    folder = _write(tmp_path, {
        L: _league(languages=["en", "pt"], own_texts={**OWN, "example.more": {
            "audience": "private", "language": "pt"}}),
        "texts/pt.json": b"{", "phrases/pt.json": {}})
    assert _found(folder) == [("texts/pt.json", "", "bad_json")]


def test_the_largest_file_and_the_last_badge_are_accepted(tmp_path):
    body = json.dumps(TEXTS).encode()
    folder = _write(tmp_path, {T: body + b" " * (P.MAX_FILE_BYTES - len(body)),
                               L: _league(badges={"0": "a", "16375": "b" * P.MAX_NAME_CHARS})})
    assert set(load_pack(folder).badges) == {0, 16_375}


def test_the_limits_of_a_package():
    assert (P.MAX_FILE_BYTES, P.MAX_NAME_CHARS) == (1_048_576, 200)


def test_everything_a_text_of_the_application_may_say(tmp_path):
    folder = _write(tmp_path, {L: _league(own_texts={**OWN, "example.greeting": {
        "audience": "private", "fields": ["name"], "editable": True, "language": "en", "max_chars": 40}},
        courses=[{**COURSE, "steps": 10 ** 17}])})
    pack = load_pack(folder)
    assert pack.specs[0] == TextSpec("example.greeting", "private", ("name",), True, "en", 40)
    assert pack.courses[0].steps == 10 ** 17
    for record in (pack, pack.courses[0], Problem("a", "b", "c")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, dataclasses.fields(record)[0].name, "other")


def test_a_folder_that_is_not_there_has_no_league(tmp_path):
    assert _found(tmp_path / "gone") == [(L, "", "file_missing")]


# ── the parts of the engine ──────────────────────────────────────────────────────────────────────────

NOTE = TextSpec("lamp.note", "private", ("name",))


def _part(monkeypatch, name: str, **contents) -> None:
    module = types.ModuleType(f"cogno_praxis.league.{name}")
    vars(module).update(contents)
    monkeypatch.setitem(sys.modules, module.__name__, module)


def test_the_parts_of_the_engine_that_speak():
    assert P.PARTS == (
        "awards", "path_chat", "answer", "delivery", "rooms", "enrollment", "private_chat", "sponsorship",
        "promotion_chat", "exam_chat", "economy_chat", "workers.economy_tick", "workers.deadline_tick",
        "workers.room_batch", "workers.waiting_list", "workers.day_welcome", "workers.reception")


def _speaks(source: str) -> bool:
    """Whether a module has a ``TEXTS`` of its own."""
    return any(getattr(target, "id", "") == "TEXTS" for node in ast.parse(source).body
               for target in getattr(node, "targets", [getattr(node, "target", None)]))


def test_every_module_that_speaks_is_a_part():
    league = ROOT / "cogno_praxis" / "league"
    speaking = {".".join(path.relative_to(league).with_suffix("").parts) for path in league.rglob("*.py")
                if _speaks(path.read_text(encoding="utf-8"))}
    assert speaking <= set(P.PARTS)
    assert _speaks("TEXTS = ()") and _speaks("TEXTS: tuple = ()") and not _speaks("SHARED_TEXTS = ()")


def test_a_part_brings_the_texts_it_asks_for(tmp_path, monkeypatch):
    _part(monkeypatch, "awards", TEXTS=(NOTE, SHARED_TEXTS[1]))
    _part(monkeypatch, "workers.reception", TEXTS=(SHARED_TEXTS[1],))
    folder = _write(tmp_path, {L: _league(parts=["awards", "workers.reception"])})
    assert _found(folder) == [(T, "lamp.note", "key_missing"), (T, "path.try_again", "key_missing")]
    _write(tmp_path, {L: _league(parts=["awards", "workers.reception"]),
                      T: {**TEXTS, "lamp.note": "{name}", "path.try_again": "x"}})
    pack = load_pack(folder)
    assert pack.parts == ("awards", "workers.reception")
    assert pack.specs[:2] == (NOTE, SHARED_TEXTS[1]) and len(pack.specs) == 5   # the shared one, once


def test_a_text_declared_in_two_ways(tmp_path, monkeypatch):
    _part(monkeypatch, "awards", TEXTS=(NOTE,))
    _part(monkeypatch, "answer", TEXTS=(TextSpec("lamp.note", "room", ("name",)),))
    folder = _write(tmp_path, {L: _league(parts=["awards", "answer", "awards"]),
                               T: {**TEXTS, "lamp.note": "{name}"}})
    assert _found(folder) == [(L, "awards", "key_twice"), (L, "lamp.note", "key_twice")]


def test_a_part_this_version_does_not_have(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "PARTS", ("lamps", "awards", "workers.lamps"))
    _part(monkeypatch, "awards")        # a module that declares no texts cannot say what it needs
    folder = _write(tmp_path, {L: _league(parts=["lamps", "awards", "workers.lamps"])})
    assert _found(folder) == [(L, name, "part_unknown") for name in ("lamps", "awards", "workers.lamps")]


def test_only_a_listed_part_is_ever_imported(tmp_path, monkeypatch):
    _part(monkeypatch, "lamps", TEXTS=(NOTE,))      # it speaks, and it is not one of the parts
    imported = []
    monkeypatch.setattr(P.importlib, "import_module", imported.append)
    assert _found(_write(tmp_path, {L: _league(parts=["lamps", "keys", "../lamps"])})) == [
        (L, "lamps", "part_unknown"), (L, "keys", "part_unknown"), (L, "?", "part_unknown")]
    assert imported == []


def test_a_part_that_needs_what_is_not_installed_says_so(tmp_path, monkeypatch):
    def gone(name):
        raise ModuleNotFoundError("no module", name="something_else")

    monkeypatch.setattr(P.importlib, "import_module", gone)
    with pytest.raises(ModuleNotFoundError):
        load_pack(_write(tmp_path, {L: _league(parts=["awards"])}))


# ── the command ──────────────────────────────────────────────────────────────────────────────────────

def test_a_package_that_is_accepted(tmp_path, capsys):
    assert check.main([str(EXAMPLE)]) == check.ACCEPTED == 0
    assert capsys.readouterr() == ("", "")
    folder = _write(tmp_path, {L: _league(languages=["en", "pt"]), "phrases/pt.json": PHRASES,
                               "texts/pt.json": {k: v for k, v in TEXTS.items() if k != "example.receipt"}})
    assert check.main([str(folder)]) == check.ACCEPTED
    assert capsys.readouterr() == ("gap: texts/pt.json: example.receipt: key_missing\n", "")


@pytest.mark.parametrize("argv", [[], ["a", "b"], [str(EXAMPLE / "league.json")], ["/nowhere/at-all"]],
                         ids=["none", "two", "a_file", "not_there"])
def test_a_package_that_could_not_be_read(capsys, argv):
    assert check.main(argv) == check.NOT_READ == 2
    out = capsys.readouterr()
    assert out.out == "" and "/nowhere" not in out.err
    assert out.err == ("not_a_folder\n" if len(argv) == 1 else f"{check.__doc__}\n")


def test_a_folder_the_system_does_not_open(monkeypatch, capsys):
    def closed(folder):
        raise PermissionError(13, "denied", SECRET)

    monkeypatch.setattr(check, "load_pack", closed)
    assert check.main([str(EXAMPLE)]) == check.NOT_READ
    assert capsys.readouterr() == ("", "PermissionError\n")


@pytest.mark.parametrize("folder, code", [(EXAMPLE, 0), (EXAMPLE / "texts", 1), (EXAMPLE / "gone", 2)],
                         ids=["accepted", "refused", "not_read"])
def test_the_command_ends_with_the_code(folder, code):
    done = subprocess.run([sys.executable, "-m", "cogno_praxis.league.check", str(folder)], cwd=ROOT,
                          env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, timeout=60)
    assert done.returncode == code


def test_a_problem_is_a_line():
    assert str(Problem("a.json", "", "bad_json")) == "a.json: -: bad_json"
    assert str(PackRefused([Problem("a", "b", "c"), Problem("d", "e", "f")])) == "a: b: c\nd: e: f"
