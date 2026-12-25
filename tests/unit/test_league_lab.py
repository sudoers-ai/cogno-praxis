"""``league.lab``: judging an answer, a pasted package, a pair of certificates and an answer sheet.

Certificates and seals are encoded here for invented heroes and an invented course, so a refusal
comes from the rule under test and never from a mistyped code. The questions are invented too, and so
are the limits of tries.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from dataclasses import MISSING, fields

import pytest

from cogno_praxis.league import lab as L
from cogno_praxis.league.keys import discipline_token
from tests.unit._league_wire import encode_certificate, encode_pair_seal

COURSE, OTHER_COURSE = "example_course", "other_course"
STUDENT, MACHINE, OTHER = 0x111111, 0x222222, 0x333333
DAY, NEXT_DAY = dt.date(2030, 1, 7), dt.date(2030, 1, 8)


def _cert(hero, version, *, course=COURSE, day=DAY):
    return encode_certificate(hero=hero, version=version, day=day,
                              field=0 if version == 2 else discipline_token(course))


def _seal(*, student=STUDENT, machine=MACHINE, course=COURSE, version=4, day=DAY):
    return encode_pair_seal(student=student, machine=machine, disc_token=discipline_token(course),
                            student_cert_version=version, day=day)


V4, V3 = _cert(STUDENT, 4), _cert(MACHINE, 3)


# ── the stored codes ─────────────────────────────────────────────────────────────────────────────
def test_every_code_keeps_its_bytes():
    assert L.QUESTION_KINDS == ("escolha", "numero", "palavra")
    assert L.RESULTS == ("certo", "errado", "ilegivel")
    assert L.VARIATIONS == ("avancado", "tecnica", "atencao", "leitura")
    assert L.DIFFICULTIES == ("conceito", "comando", "ambiente")
    assert L.PACKAGE_RESULTS == ("pacote_ok", "pacote_grande", "sem_lab1", "pacote_incompleto", "etapa_invalida")
    assert L.PAIR_RESULTS == (
        "par_ok", "aluno_invalido", "maquina_invalida", "aluno_nao_e_aluno", "maquina_nao_e_v3",
        "mesmo_heroi", "dias_diferentes", "disciplinas_diferentes", "selo_invalido", "selo_nao_confere")


# ── an answer ────────────────────────────────────────────────────────────────────────────────────
CASES = [
    ("a letter, written in several ways", "escolha", "ABCD", "B",
     {"certo": ["B", "letra B", "(b)"], "errado": ["A"], "ilegivel": ["não sei", "", "AB", None]}),
    ("a letter that was not offered spends no attempt", "escolha", "AB", ("A",),
     {"certo": ["a"], "errado": ["B"], "ilegivel": ["C", "D"]}),
    ("a number, with currency, thousands and zero cents", "numero", "", 1234,
     {"certo": ["1234", "1.234", "R$ 1.234,00", "r$1234", " 1234 "], "errado": ["9"],
      "ilegivel": ["abc", "", "12,50", "1.5", "ten", "12%", 1234]}),
    ("one of several numbers, some written as text", "numero", "", ["7", 8, "x", None],
     {"certo": ["7", "8"], "errado": ["9"]}),
    ("an accepted number is read the way a reply is", "numero", "", ["1.000", "R$ 2.500,00"],
     {"certo": ["1.000", "1000", "R$ 1.000,00", "2500", "2.500"], "errado": ["1", "100", "2"]}),
    ("a word, without case, accents or doubled spaces", "palavra", "", ["group by", "Índice"],
     {"certo": ["GROUP  BY", " indice ", "índice.", "`indice`", '"indice"', "Indice!"],
      "errado": ["index", "hello"], "ilegivel": ["", "   ", None]}),
    ("slashes count", "palavra", "", "c:\\in/out", {"certo": ["C:\\IN/OUT"], "errado": ["c:inout"]}),
    ("no accepted answer is matched by nothing", "palavra", "", None, {"errado": ["none", "None"]}),
    ("nor is a bool", "palavra", "", True, {"errado": ["True"]}),
    ("nor the keys of a mapping", "palavra", "", {"lamp": 1}, {"errado": ["lamp"]}),
    ("nor any other object by accident", "numero", "", 2.5, {"errado": ["3"], "certo": ["2"]}),
]


@pytest.mark.parametrize("kind, options, accepted, results", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_an_answer_is_judged(kind, options, accepted, results):
    question = L.Question("q1", kind, tuple(options))
    for result, replies in results.items():
        for reply in replies:
            assert L.check_answer(question, reply, accepted) == result, reply


LIMITS = L.AttemptLimits(two_options=2, more_options=4, number=5, word=6)


@pytest.mark.parametrize("question, tries", [
    (L.Question("q", L.CHOICE, ("A", "B")), 2), (L.Question("q", L.CHOICE, ("A", "B", "C")), 4),
    (L.Question("q", L.CHOICE, ("A", "B", "C", "D")), 4), (L.Question("q", L.NUMBER), 5),
    (L.Question("q", L.WORD), 6)])
def test_how_many_attempts_a_question_allows_is_the_callers(question, tries):
    assert L.max_attempts(question, LIMITS) == tries
    assert all(f.default is MISSING for f in fields(L.AttemptLimits))
    with pytest.raises(TypeError, match="limits"):
        L.max_attempts(question)


def test_a_number_of_thousands_of_digits_is_no_number():
    huge, question = "8" * 5000, L.Question("q", "numero")
    for reply in (huge, "R$ " + huge, "8" + ".888" * 1700, huge + ",00"):
        assert L.check_answer(question, reply, 8) == "ilegivel"
    assert L.check_answer(question, "8", (huge, float("inf"), 8)) == "certo"
    assert L.check_answer(question, "8", (huge, float("inf"))) == "errado"
    with pytest.raises(L.LabDataError, match="^q1: bad_number$"):
        L.validate_answer_sheet({"perguntas": [{"id": "q1", "tipo": "numero", "aceitas": [huge]}]})


def test_an_unknown_kind_is_refused():
    question = L.Question("q", "other")
    for call in (lambda: L.check_answer(question, "x", "y"), lambda: L.max_attempts(question, LIMITS)):
        with pytest.raises(L.LabDataError, match="tipo must be one of"):
            call()


# ── the package ──────────────────────────────────────────────────────────────────────────────────
def _package(student=V4, machine=V3, course=COURSE, step="1", extra=()):
    return "\n".join(["LAB1", f"aluno: {student}", f"maquina: {machine}", f"disciplina: {course}",
                      f"etapa: {step}", f"dificuldades: {len(extra)}", *extra]) + "\n"


def test_a_package_is_read():
    package = L.read_package(_package(step="07"))
    assert package.ok and package == L.LabPackage("pacote_ok", V4, V3, COURSE, 7, ())


def test_the_repr_of_a_package_does_not_show_the_certificates():
    package = L.read_package(_package())
    assert (package.student, package.machine) == (V4, V3)
    assert V4 not in repr(package) and V3 not in repr(package) and "CERT-" not in repr(package)


def test_what_an_assistant_wraps_a_package_in_is_accepted():
    body = _package(student=f"`{V4}`").replace("\n", "\r\n")
    package = L.read_package("Here it is:\r\n```text\r\n" + body + "```\r\naluno: ignored\r\n")
    assert package.ok and (package.student, package.machine, package.step) == (V4, V3, 1)


def test_a_difficulty_gives_its_category_and_never_its_text():
    package = L.read_package(_package(extra=[
        "1|conceito|explicacao|nao|the words of the student", "2| Ambiente |dica|sim|more of them",
        "3|stuck on a command", "a line without a colon"]))
    assert package.difficulties == (L.CONCEPT, L.ENVIRONMENT)
    assert "words" not in repr(package) and "stuck" not in repr(package)


@pytest.mark.parametrize("text, code", [
    (_package() + "x" * 4000, "pacote_grande"), (None, "sem_lab1"), ("", "sem_lab1"),
    (_package().replace("LAB1", "LAB2"), "sem_lab1"), (_package(course=""), "pacote_incompleto"),
    ("LAB1\naluno: x\ndisciplina: y\netapa: 1", "pacote_incompleto"), (_package(step="one"), "etapa_invalida"),
    (_package(step="0"), "etapa_invalida"), (_package(step="-1"), "etapa_invalida")])
def test_a_package_that_does_not_read_has_a_code_and_nothing_else(text, code):
    package = L.read_package(text)
    assert package == L.LabPackage(code) and not package.ok


# ── the pair of certificates ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("version", L.STUDENT_VERSIONS)
def test_a_pair_is_accepted_with_and_without_its_seal(version):
    want = L.CheckedPair("par_ok", STUDENT, MACHINE, discipline_token(COURSE), version, DAY)
    for seal in (None, _seal(version=version)):
        assert L.check_pair(_cert(STUDENT, version), V3, COURSE, seal) == want and want.ok


@pytest.mark.parametrize("code, args", [
    ("aluno_invalido", (V4[:-1] + ("2" if V4[-1] != "2" else "3"), V3, COURSE)),
    ("aluno_invalido", (None, V3, COURSE)),
    ("aluno_nao_e_aluno", (_cert(STUDENT, 3), V3, COURSE)),
    ("maquina_invalida", (V4, "not a code", COURSE)),
    ("maquina_invalida", (V4, _cert(MACHINE, 5), COURSE)),
    ("maquina_nao_e_v3", (V4, _cert(MACHINE, 4), COURSE)),
    ("mesmo_heroi", (V4, _cert(STUDENT, 3), COURSE)),
    ("dias_diferentes", (V4, _cert(MACHINE, 3, day=NEXT_DAY), COURSE)),
    ("disciplinas_diferentes", (V4, V3, OTHER_COURSE)),
    ("disciplinas_diferentes", (V4, V3, None)),
    ("disciplinas_diferentes", (V4, _cert(MACHINE, 3, course=OTHER_COURSE), OTHER_COURSE)),
    ("selo_invalido", (V4, V3, COURSE, "DUPLA-ABC")),
    ("selo_nao_confere", (V4, V3, COURSE, _seal(student=OTHER))),
    ("selo_nao_confere", (V4, V3, COURSE, _seal(version=2))),
    ("selo_nao_confere", (V4, V3, COURSE, _seal(day=NEXT_DAY)))])
def test_a_pair_is_refused_with_a_code_and_nothing_else(code, args):
    assert L.check_pair(*args) == L.CheckedPair(code) and not L.CheckedPair(code).ok


# ── the next step and the switch ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("package, history, variation", [
    ({"dificuldades": []}, {}, "avancado"), ({}, None, "avancado"), (None, {}, "avancado"),
    ({"dificuldades": "conceito"}, {}, "avancado"), ({"dificuldades": ["other"]}, {}, "avancado"),
    ({"dificuldades": ["conceito"]}, {}, "tecnica"), ({"dificuldades": ["comando", "Conceito "]}, {}, "tecnica"),
    ({"dificuldades": ["comando"]}, {}, "atencao"), ({"dificuldades": ["ambiente"]}, {}, "atencao"),
    ({"dificuldades": ["conceito"]}, {"teto_na_etapa_anterior": True}, "leitura"),
    ({"dificuldades": ["conceito"]}, {"teto_na_etapa_anterior": "yes"}, "tecnica")])
def test_the_variation_of_the_next_step(package, history, variation):
    assert L.choose_variation(package, history) == variation


def test_the_lab_is_off_until_it_is_switched_on():
    assert L.lab_enabled({"lab": {"enabled": True}}) is True
    for data in (None, {}, {"lab": None}, {"lab": {}}, {"lab": {"enabled": "true"}}, {"lab": {"enabled": 1}}):
        assert L.lab_enabled(data) is False


# ── the answer sheet ─────────────────────────────────────────────────────────────────────────────
HIDDEN = "quillfeather"          # an accepted answer nothing else can contain
SHEET = {"course_version": "v1", "perguntas": [
    {"id": "q1", "tipo": "escolha", "opcoes": ["a", "B"], "aceitas": ["B"]},
    {"id": "q2", "tipo": "numero", "aceitas": [42, "1.000"]},
    {"id": "q3", "tipo": "palavra", "aceitas": [HIDDEN]}], "variacoes": {"s1": {"leitura": "Read it twice."}}}
SHA = "9b87a30e3aea"


def test_the_public_view_of_a_sheet_never_has_its_answers():
    L.validate_answer_sheet(SHEET)
    public = L.public_answer_sheet(SHEET)
    assert public == {
        "perguntas": [{"id": "q1", "tipo": "escolha", "opcoes": ["A", "B"]}, {"id": "q2", "tipo": "numero"},
                      {"id": "q3", "tipo": "palavra"}],
        "variacoes": {"s1": {"leitura": "Read it twice."}}, "course_version": "v1",
        "n": 3, "por_tipo": {"escolha": 1, "numero": 1, "palavra": 1}}
    assert HIDDEN not in repr(public) and "aceitas" not in repr(public)


#: The same questions with other answers: other values, other lengths and another number of them.
OTHER_ANSWERS = [
    (["A"], [42, "1.000"], [HIDDEN]), (["A", "B"], [42, "1.000"], [HIDDEN]), (["B"], [7], [HIDDEN]),
    (["B"], [42, "1.000"], ["x"]), (["B"], [42, "1.000"], [HIDDEN, "x", "a longer answer than the others"]),
    ("B", 42, HIDDEN)]


@pytest.mark.parametrize("answers", OTHER_ANSWERS)
def test_the_public_view_does_not_depend_on_the_answers(answers):
    """Whoever holds the view and a guess learns nothing from comparing them: every sheet with these
    questions has this same view, so no field of it is a digest, a length or a count of the answers."""
    other = copy.deepcopy(SHEET)
    for question, accepted in zip(other["perguntas"], answers):
        question["aceitas"] = accepted
    L.validate_answer_sheet(other)
    assert L.answer_sheet_sha(other) != L.answer_sheet_sha(SHEET)       # the sheets do differ
    assert L.public_answer_sheet(other) == L.public_answer_sheet(SHEET)


def test_the_public_view_has_no_fingerprint_of_anything():
    public = L.public_answer_sheet(SHEET)
    assert set(public) == {"perguntas", "variacoes", "course_version", "n", "por_tipo"}
    assert {key for question in public["perguntas"] for key in question} == {"id", "tipo", "opcoes"}
    assert not re.search(r"[0-9a-f]{16}", repr(public))


def test_the_fingerprint_keeps_its_bytes_and_does_not_depend_on_the_order_of_the_keys():
    assert L.answer_sheet_sha(SHEET)[:12] == SHA
    assert L.answer_sheet_sha(dict(reversed(SHEET.items()))) == L.answer_sheet_sha(SHEET)
    assert L.answer_sheet_sha({**SHEET, "course_version": "v2"}) != L.answer_sheet_sha(SHEET)
    assert L.answer_sheet_sha(None) == L.answer_sheet_sha({})


@pytest.mark.parametrize("sheet, message", [
    (None, "gabarito: not_a_mapping"), ({}, "gabarito: no_questions"), ({"perguntas": []}, "gabarito: no_questions"),
    ({"perguntas": ["x"]}, "gabarito: question_not_a_mapping"),
    ({"perguntas": [{"id": " "}]}, "gabarito: question_without_id"),
    ({"perguntas": [SHEET["perguntas"][0]] * 2}, "q1: duplicate_id")])
def test_a_sheet_that_is_not_one_is_refused(sheet, message):
    with pytest.raises(L.LabDataError) as err:
        L.validate_answer_sheet(sheet)
    assert str(err.value) == message


@pytest.mark.parametrize("question, code", [
    ({"tipo": "essay", "aceitas": [HIDDEN]}, "unknown_type"), ({"tipo": "palavra"}, "missing_answer"),
    ({"tipo": "escolha", "aceitas": [HIDDEN]}, "bad_options"),
    ({"tipo": "escolha", "opcoes": ["AB"], "aceitas": ["A"]}, "bad_options"),
    ({"tipo": "escolha", "opcoes": ["A", "B"], "aceitas": [HIDDEN]}, "answer_not_in_options"),
    ({"tipo": "numero", "aceitas": [HIDDEN]}, "bad_number"), ({"tipo": "numero", "aceitas": [True]}, "bad_number"),
    ({"tipo": "palavra", "aceitas": [" "]}, "bad_word"), ({"tipo": "palavra", "aceitas": [{"x": HIDDEN}]}, "bad_word")])
def test_a_refusal_names_the_question_and_a_code_never_the_answer(question, code):
    with pytest.raises(L.LabDataError) as err:
        L.validate_answer_sheet({"perguntas": [{"id": "q7", **question}]})
    assert str(err.value) == f"q7: {code}"


def test_a_stored_sheet_that_is_malformed_is_shown_without_an_error():
    assert L.count_answer_sheet(None) == {"n": 0, "por_tipo": {"escolha": 0, "numero": 0, "palavra": 0}}
    public = L.public_answer_sheet({"perguntas": ["x", {"id": "q1", "tipo": "escolha", "opcoes": "AB"}]})
    assert public["perguntas"] == [{"id": "q1", "tipo": "escolha"}] and public["variacoes"] == {}
