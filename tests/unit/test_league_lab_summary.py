"""``league.lab_summary``: reading a rating, and folding lab records into counts that name nobody.

The replies are in Portuguese because they are the input under test. Every record is invented.
"""

from __future__ import annotations

import pytest

from cogno_praxis.league.lab_summary import HELP_STEPS, read_rating, summarize_lab

NOTHING = {"disponivel": False, "cursos": []}


@pytest.mark.parametrize("text, rating", [
    ("3", 3), ("nota 2", 2), (" NOTA: 5 ;", 5), ("1 / 5", 1), ("2/5", 2), ("3 em 5", 3), ("5 de 5", 5),
    ("Dois", 2), ("CINCO", 5), ("nota: duas", 2), ("tres em cinco", 3), ("três", 3), ("um", 1), ("1?!", 1),
    ("★ ★", 2), ("★★★  ", 3), ("⭐", 1), ("⭐⭐⭐⭐", 4)])
def test_a_rating_alone(text, rating):
    assert read_rating(text) == (rating, False)


@pytest.mark.parametrize("text, rating", [
    ("3, meio longa", 3), ("5 bem explicado", 5), ("nota 2 - faltou tempo", 2), ("1/5 confusa", 1),
    ("dois, li com sono", 2)])
def test_a_rating_with_a_comment(text, rating):
    assert read_rating(text) == (rating, True)


@pytest.mark.parametrize("text", [
    "10", "0", "7", "2,5", "2 ou 5", "entre 2 e 5", "5/5 ou 1", "oi", "", "   ", "nota", "★★★★★★", "★ boa",
    "trinta", "dois minutos", "tres perguntas: posso?", "um ou dois", "dois de cinco, longa", "3x", "5²x",
    "4" * 5000, "nota " + "4" * 5000 + ", longa", "0" * 5000 + "4", {"nota": 2}, ["2"], 2.0, 2, None])
def test_what_is_not_one_clear_rating(text):
    assert read_rating(text) == (None, False)


def test_the_summary_keeps_its_shape():
    assert HELP_STEPS == ("dica", "explicacao", "pergunta", "demonstracao")
    bags = [
        {"example_course:fim": {}},
        {"example_course:3": {"maquina": 4242, "teto": True, "nota": 5, "attempts": {"a": 2, "b": 2, "c": 3},
                              "dificuldades": [{"refez": True, "ajuda": "demonstracao", "tipo": "comando"}]}},
        {"example_course:fim": {}, "example_course:3": {"teto": True, "nota": 2, "attempts": {"a": 1}, "dificuldades": [
            {"refez": False, "ajuda": "dica", "tipo": "conceito"},
            {"refez": True, "ajuda": "dica", "tipo": "comando"},
            {"refez": False, "ajuda": "pergunta", "tipo": "ambiente"}]}},
        {"example_course:fim": {}, "example_course:3": {}}]
    out = summarize_lab(bags)
    assert out == {"disponivel": True, "cursos": [{
        "curso": "example_course", "terminaram": 3, "comecaram": 4, "etapas": [{
            "etapa": "3", "registraram": 3, "notas": 2, "nota_media": 3.5, "tentativas_media": 4.0,
            "no_teto": 2, "refez_sozinho": 2, "dificuldades": 4,
            "ajuda": {"demonstracao": 1, "pergunta": 1, "explicacao": 0, "dica": 2}}]}]}
    assert "4242" not in repr(out) and "maquina" not in repr(out)


def test_an_average_of_nothing_is_none_and_never_zero():
    stage = summarize_lab([{"example_course:1": {}}])["cursos"][0]["etapas"][0]
    assert (stage["registraram"], stage["notas"], stage["nota_media"], stage["tentativas_media"]) == (
        1, 0, None, None)


def test_a_field_of_the_wrong_kind_is_not_counted():
    stage = summarize_lab([
        {"c:1": {"teto": 1, "nota": 9, "attempts": {"a": "two", "b": False},
                 "dificuldades": [None, {"refez": 1, "ajuda": "sing"}]}},
        {"c:1": {"dificuldades": 7, "attempts": [3], "nota": False}}])["cursos"][0]["etapas"][0]
    assert (stage["notas"], stage["nota_media"], stage["tentativas_media"], stage["no_teto"]) == (0, None, None, 0)
    assert (stage["dificuldades"], stage["refez_sozinho"], sum(stage["ajuda"].values())) == (1, 0, 0)


def test_a_count_too_large_to_average_has_no_average():
    stage = summarize_lab([{"c:1": {"attempts": {"q1": 10**400}}}])["cursos"][0]["etapas"][0]
    assert (stage["registraram"], stage["tentativas_media"]) == (1, None)


@pytest.mark.parametrize("bags", [
    [], None, "x", ["x", 7, {"no colon": {}, "a:b:c": {}, ":1": {}, "c:": {}, 7: {}}, {"c:1": "not a record"}]])
def test_malformed_records_are_left_out(bags):
    assert summarize_lab(bags) == NOTHING


def test_stages_are_in_number_order_and_courses_in_name_order():
    out = summarize_lab([{"beta:2": {}, "beta:10": {}, "beta:1": {}, "beta:extra": {}, "alpha:1": {}}])
    assert [(c["curso"], [e["etapa"] for e in c["etapas"]]) for c in out["cursos"]] == [
        ("alpha", ["1"]), ("beta", ["1", "2", "10", "extra"])]


def test_a_stage_that_is_not_a_plain_number_is_in_name_order():
    huge = "7" * 5000
    out = summarize_lab([{"beta:²": {}, f"beta:{huge}": {}, "beta:extra": {}, "beta:12": {}}])
    assert [e["etapa"] for e in out["cursos"][0]["etapas"]] == ["12", huge, "extra", "²"]
