"""``cogno_praxis.league`` has no sentence in it: what is said is the application's, and comes in through
``league.texts``. A sentence here is a constant of three words or more that is not a docstring, the message
of an exception or an annotation."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

LEAGUE = Path(__file__).resolve().parents[2] / "cogno_praxis" / "league"
WORDS = 3
_WORD = re.compile(r"[^\W\d_]\w+")
#: What is there and is not a sentence, by the file and the constant.
NOT_WORDING = {
    ("narration.py", "tuple[bytes, str]"),                              # a type
    ("scan.py", r"(?:@\d+ ?)?(?:(?:letra|alternativa|[ée] a) ?)?[(\[]? ?([abcd]) ?[)\].:]?"),   # a pattern
    # Patterns: how people write the name of a site, and what they say when they hand a link in.
    ("networks.py", "you ?tube|yt"),
    ("networks.py", "twitter|tweets?|tuitei|(?:no|do|pelo|rede|insignia) x"),
    ("networks.py", "facebook|fb|(?:no|do|pelo) face"),
    ("networks.py", r"\b(?:insignias?|badges?|missao|missoes|comentei|comentarios?|comentad[oa]"
                    r"|(?:meu|o|do|de|link) link|link (?:do|da|de|para|pra|aqui))\b"),
    # A pattern: the code of a hero, however it is written.
    ("profile_badge.py", "(?<![^\\W_])(?ai:LIGA[ \\-_.\u00b7\u2010-\u2015\u2212]?([A-Z0-9]{6}))(?![^\\W_])"),
}


def _unread(tree: ast.AST) -> "set[int]":
    """The nodes nobody outside the code reads: docstrings, annotations and what is raised."""
    skipped: "set[int]" = set()
    for node in ast.walk(tree):
        parts: "list[ast.AST | None]" = []
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                parts.append(first)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(node.returns)
        if isinstance(node, (ast.arg, ast.AnnAssign)):
            parts.append(node.annotation)
        if isinstance(node, ast.Raise):
            parts.append(node)
        skipped |= {id(child) for part in parts if part is not None for child in ast.walk(part)}
    return skipped


def _wording(source: str) -> "list[str]":
    """Every sentence of a module. The parts of an f-string are one text."""
    tree = ast.parse(source)
    skipped = _unread(tree)
    texts = []
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.JoinedStr):
            skipped |= {id(part) for part in node.values}
            texts.append("|".join(part.value for part in node.values
                                  if isinstance(part, ast.Constant) and isinstance(part.value, str)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
    return [text for text in texts if re.search(r"\s", text) and len(_WORD.findall(text)) >= WORDS]


MODULES = sorted(LEAGUE.rglob("*.py"))


def test_there_is_something_to_read():
    names = {path.relative_to(LEAGUE).as_posix() for path in MODULES}
    assert {"texts.py", "pack.py", "workers/__init__.py", "narration.py"} <= names


@pytest.mark.parametrize("path", MODULES, ids=[p.relative_to(LEAGUE).as_posix() for p in MODULES])
def test_the_engine_has_no_sentence(path):
    found = {(path.name, text) for text in _wording(path.read_text(encoding="utf-8"))}
    assert found == {known for known in NOT_WORDING if known[0] == path.name}


def test_the_engine_has_no_file_of_texts():
    others = [path.name for path in LEAGUE.rglob("*")
              if path.is_file() and path.suffix != ".py" and "__pycache__" not in path.parts]
    assert others == []


@pytest.mark.parametrize("planted", [
    'REPLY = "The lamp is green"', 'def f(n):\n    return f"The lamp {n} is green"',
    'def f():\n    """Doc."""\n    say("the lamp is green")', 'X = {"en": ["the lamp is green"]}',
    'def f(reply="the lamp is green"): ...', '"""Doc."""\n"the lamp is green"\n',
    "X = 'a lâmpada está verde'",
    'X = ("the "\n     "lamp is "\n     "green")',
], ids=["constant", "f_string", "argument", "nested", "default", "after_the_docstring", "accents", "joined"])
def test_a_sentence_that_is_planted_is_found(planted):
    assert len(_wording(planted)) == 1


@pytest.mark.parametrize("allowed", [
    '"""The lamp is green."""', 'def f():\n    raise ValueError("the lamp is green")',
    'x: "Mapping[str, tuple[int, str]]" = None', 'KEY = "lamp.is_green_now"',
    'X = f"https://lamp.example/{a}?green={b}"',
], ids=["docstring", "exception", "annotation", "key", "address"])
def test_what_nobody_is_told_is_not_wording(allowed):
    assert _wording(allowed) == []
