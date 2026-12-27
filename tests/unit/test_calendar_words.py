"""``calendar_words`` is the one table of the months and of the weekdays.

What is pinned here: which words the readers know and the number of each, the names as a person reads
them, the languages a date can be written in, and that no other module of the package keeps a table of
its own, but for the exceptions named here. Where one of these words is a date is the scheduler's question (``test_date_mentions.py``).
"""

from __future__ import annotations

import ast
import re
from datetime import date
from pathlib import Path

import pytest

import cogno_praxis
from cogno_praxis import email_fields
from cogno_praxis.calendar_words import (
    MONTH_NAMES,
    MONTHS,
    MONTHS_AFTER_DE,
    WEEKDAY_NAMES,
    WEEKDAYS,
    language,
)
from cogno_praxis.coordinator import server as coordinator_server
from cogno_praxis.coordinator import service as coordinator_service
from cogno_praxis.coordinator.service import month_label
from cogno_praxis.scheduler import format_date
from cogno_praxis.textfold import fold

# ── the words ────────────────────────────────────────────────────────────────────────────

_MONTH_WORDS = {
    1: "janeiro january enero jan ene",
    2: "fevereiro february febrero fev feb",
    3: "marco march marzo mar",
    4: "abril april abr apr",
    5: "maio may mayo mai",
    6: "junho june junio jun",
    7: "julho july julio jul",
    8: "agosto august aug",
    9: "setembro september septiembre setiembre sep sept",
    10: "outubro october octubre oct",
    11: "novembro november noviembre nov",
    12: "dezembro december diciembre dec dic",
}
_WEEKDAY_WORDS = ("segunda monday lunes", "terca tuesday martes", "quarta wednesday miercoles",
                  "quinta thursday jueves", "sexta friday viernes", "sabado saturday", "domingo sunday")


def test_the_words_of_each_month_and_of_each_weekday():
    assert MONTHS == {word: number for number, words in _MONTH_WORDS.items() for word in words.split()}
    assert MONTHS_AFTER_DE == {"ago": 8, "set": 9, "out": 10, "dez": 12}
    assert WEEKDAYS == {word: index for index, words in enumerate(_WEEKDAY_WORDS) for word in words.split()}


@pytest.mark.parametrize("lang", ["pt", "en", "es"])
def test_each_language_names_the_same_twelve_months_and_seven_days(lang):
    assert [MONTHS[fold(name)] for name in MONTH_NAMES[lang]] == list(range(1, 13))
    assert [WEEKDAYS[fold(name).split("-")[0]] for name in WEEKDAY_NAMES[lang]] == list(range(7))


def test_no_word_has_two_meanings():
    """Not in one table, where the second would replace the first in silence, nor across two."""
    said = [(fold(name), number) for names in MONTH_NAMES.values() for number, name in enumerate(names, 1)]
    assert len(dict(said)) == len(set(said))
    tables = [set(MONTHS), set(MONTHS_AFTER_DE), set(WEEKDAYS)]
    assert len(set().union(*tables)) == sum(map(len, tables))


# ── the names a person reads ─────────────────────────────────────────────────────────────

def test_the_written_names_keep_their_accents_and_their_case():
    assert WEEKDAY_NAMES["pt"] == ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
                                   "sexta-feira", "sábado", "domingo")
    assert WEEKDAY_NAMES["es"] == ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
    assert [n for n in (*MONTH_NAMES["pt"], *MONTH_NAMES["es"]) if n != fold(n)] == ["março"]
    assert all(n == fold(n).capitalize() for n in (*MONTH_NAMES["en"], *WEEKDAY_NAMES["en"]))


def test_the_labels_built_from_the_names_are_the_ones_people_read():
    assert coordinator_server._MONTH_LABELS_PT == (
        "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
        "Outubro", "Novembro", "Dezembro")
    assert coordinator_service._MONTH_LABELS == (
        "", "January", "February", "March", "April", "May", "June", "July", "August", "September",
        "October", "November", "December")


@pytest.mark.parametrize("lang,spoken", [
    ("es", "sábado, 25 de julio de 2026"), ("es_MX", "sábado, 25 de julio de 2026"),
    ("es-419", "sábado, 25 de julio de 2026"), ("en_US", "Saturday, July 25, 2026"),
    (" PT-br ", "sábado, 25 de julho de 2026"), ("pt", "sábado, 25 de julho de 2026"),
    ("", "sábado, 25 de julho de 2026"), ("fr", "sábado, 25 de julho de 2026"),
])
def test_a_date_is_written_in_the_language_however_the_code_is_spelled(lang, spoken):
    assert format_date(date(2026, 7, 25), lang) == spoken


@pytest.mark.parametrize("value,expected", [
    ("pt", "pt"), ("pt_BR", "pt"), (" PT-br ", "pt"), ("en", "en"), ("EN-us", "en"),
    ("en_US.UTF-8", "en"), ("es", "es"), ("es_MX", "es"), ("es-419", "es"), ("ES", "es"),
    ("", "pt"), ("  ", "pt"), (None, "pt"), (5, "pt"), ("fr", "pt"), ("esperanto", "pt"), ("-es", "pt"),
])
def test_language_is_one_of_three_and_portuguese_by_default(value, expected):
    assert language(value) == expected


# ── the coordinator reads the same table ─────────────────────────────────────────────────

@pytest.mark.parametrize("word,label", [
    ("março", "March"), ("Mar", "March"), ("September", "September"), ("set", "September"),
    ("out", "October"), ("dez", "December"), ("ago", "August"),
    ("enero", "January"), ("Setiembre", "September"), ("DICIEMBRE", "December"), ("ene", "January"),
])
def test_a_month_filter_reads_every_word_of_the_table(word, label):
    assert month_label(word) == label


# ── no second table ──────────────────────────────────────────────────────────────────────

_PACKAGE = Path(cogno_praxis.__file__).resolve().parent
_WORDS = {*MONTHS, *MONTHS_AFTER_DE, *WEEKDAYS}
_LIMIT = 6
_REPLY_PATTERN = ("a pattern over a reply as it was written, with its accents: it has the short names as "
                  "endings of the long ones and other forms of a date in the same alternation")
_IMPORTS_NOTHING = ("this module imports nothing of the package (test_email_field_providers.py): it has a "
                    "copy of the Portuguese names, compared with the table below")
#: What holds this many of the words and is no second table, or is one that is compared, with the reason.
_NOT_A_TABLE = {
    ("grounding.py", "_EN_MONTHS"): _REPLY_PATTERN,
    ("grounding.py", "_ES_MONTHS"): _REPLY_PATTERN,
    ("grounding.py", "_PT_MONTHS"): _REPLY_PATTERN,
    ("email_fields.py", "_PT_MONTHS"): _IMPORTS_NOTHING,
    ("email_fields.py", "_WEEKDAY_NAMES"): _IMPORTS_NOTHING,
}


def _literals_with_the_words(tree: ast.AST) -> "set[str]":
    """The name (or the line) of each tuple, list, set, dict or string of a module that holds
    ``_LIMIT`` or more of the words. A docstring is prose, and what is inside a table is that table."""
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    displays = (ast.Tuple, ast.List, ast.Set, ast.Dict)
    found = set()
    for node in ast.walk(tree):
        text = isinstance(node, ast.Constant) and isinstance(node.value, str)
        if not (text or isinstance(node, displays)) or isinstance(parent.get(node), ast.Expr):
            continue
        strings = [n.value for n in ast.walk(node)
                   if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        if len(_WORDS & set(re.findall("[a-z]+", fold(" ".join(strings))))) < _LIMIT:
            continue
        name, above = f"line {getattr(node, 'lineno', 0)}", parent.get(node)
        while above is not None and not isinstance(above, (ast.Assign, ast.AnnAssign)):
            above = parent.get(above)
        if above is not None:
            target = above.targets[0] if isinstance(above, ast.Assign) else above.target
            name = ast.unparse(target)
        found.add(name)
    return found


def test_no_other_module_keeps_a_table_of_months_or_weekdays():
    """A copy is how one reader learned a name that the next one did not know."""
    found = {(str(path.relative_to(_PACKAGE)), name) for path in _PACKAGE.rglob("*.py")
             if path.name != "calendar_words.py"
             for name in _literals_with_the_words(ast.parse(path.read_text(encoding="utf-8")))}
    assert found - set(_NOT_A_TABLE) == set(), "build it from cogno_praxis.calendar_words"
    assert set(_NOT_A_TABLE) - found == set(), "an exception for something that is not there any more"


def test_the_copy_in_the_email_fields_is_the_table():
    assert email_fields._PT_MONTHS == ("", *MONTH_NAMES["pt"])
    assert email_fields._WEEKDAY_NAMES == tuple(n.removesuffix("-feira") for n in WEEKDAY_NAMES["pt"])


@pytest.mark.parametrize("source,name", [
    ('A = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho")', "A"),
    ('B: dict[str, int] = {"mon": 0, "monday": 0, "tuesday": 1, "lunes": 0, "martes": 1, "jueves": 3, '
     '"viernes": 4}', "B"),
    ('import re\nC = re.compile(r"jan|fev|mar|abr|mai|jun")', "C"),
    ('def f(m):\n    return ["set", "out", "nov", "dez", "ene", "dic"][m]', "line 2"),
])
def test_control_a_second_table_is_found(source, name):
    assert name in _literals_with_the_words(ast.parse(source))


def test_control_a_docstring_and_five_words_are_no_table():
    source = '"""jan fev mar abr mai jun jul"""\nD = ("jan", "fev", "mar", "abr", "mai")'
    assert _literals_with_the_words(ast.parse(source)) == set()
