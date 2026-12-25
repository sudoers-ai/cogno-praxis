"""A message to a whole room is a ``RoomText``, and only ``room_text`` makes one: everything the engine gives
to ``to_room`` comes from there, and nothing makes the type by hand to get around the check."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

LEAGUE = Path(__file__).resolve().parents[2] / "cogno_praxis" / "league"
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _name(node: "ast.AST | None") -> str:
    """The last name of ``a``, ``a.b`` or of the annotation ``"a"``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    return str(getattr(node, "id", getattr(node, "value", "")))


def _checked(value: "ast.AST | None") -> bool:
    """Whether an expression is a call of ``texts.room(...)`` or of ``room_text(...)``."""
    if isinstance(value, ast.Await):
        value = value.value
    if not isinstance(value, ast.Call):
        return False
    owner = value.func.value if isinstance(value.func, ast.Attribute) else None
    return _name(value.func) == "room_text" or (_name(value.func) == "room"
                                                and _name(owner).lstrip("_") == "texts")


def _values(function: ast.AST, name: str) -> "list[bool]":
    """For each place ``name`` gets a value in ``function``, whether that value was checked."""
    given: "dict[int, ast.AST | None]" = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            given.update({id(target): node.value for target in node.targets})
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            given[id(node.target)] = node.value
    return [_name(node.annotation) == "RoomText" if isinstance(node, ast.arg)
            else _checked(given.get(id(node)))
            for node in ast.walk(function)
            if isinstance(node, ast.arg) and node.arg == name
            or isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)]


def _text_of(call: ast.Call) -> "ast.AST | None":
    named = [keyword.value for keyword in call.keywords if keyword.arg == "text"]
    if named or len(call.args) < 4 or any(isinstance(arg, ast.Starred) for arg in call.args):
        return named[0] if named else None
    return call.args[3]


def _open_doors(source: str) -> "list[int]":
    """The lines that send a room what nobody checked, or make the type by hand."""
    bad: "list[int]" = []

    def look(node: ast.AST, function: ast.AST) -> None:
        if isinstance(node, _FUNCTIONS):
            function = node
        sent = isinstance(node, ast.Call) and _name(node.func) == "to_room"
        if sent:
            text = _text_of(node)
            values = _values(function, text.id) if isinstance(text, ast.Name) else [_checked(text)]
            if not values or not all(values):
                bad.append(node.lineno)
        elif isinstance(node, ast.Call) and "RoomText" in (
                _name(node.func), *(_name(arg) for arg in node.args[:1] if _name(node.func) == "cast")):
            bad.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "to_room":
            bad.append(node.lineno)     # handed over without being called: nobody sees what it is given
        for child in ast.iter_child_nodes(node):
            if not (sent and child is node.func):
                look(child, function)

    look(ast.parse(source), ast.Module([], []))
    return bad


MODULES = sorted(LEAGUE.rglob("*.py"))


@pytest.mark.parametrize("path", MODULES, ids=[p.relative_to(LEAGUE).as_posix() for p in MODULES])
def test_a_room_only_gets_what_was_checked(path):
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    # The one place that makes the type is the end of ``room_text``.
    made = ["    return RoomText(text)"] if path.name == "texts.py" else []
    assert [lines[number - 1] for number in _open_doors(source)] == made


@pytest.mark.parametrize("body", [
    "await s.to_room(a, b, c, await self._texts.room(a, 'k', 'en'))",
    "await s.to_room(a, b, c, room_text(batch.text))", "await s.to_room(a, b, c, text=room_text(x))",
    "t = await texts.room(a, 'k', 'en')\n    await s.to_room(a, b, c, t)",
    "if (t := room_text(x)):\n        await outcome_of(s.to_room(a, b, c, t))",
    "t: RoomText = room_text(x)\n    await s.to_room(a, b, c, t)", "await s.to_room(a, b, c, ready)",
], ids=["filled", "stored", "named", "kept", "walrus", "typed", "argument"])
def test_a_text_that_was_checked(body):
    assert _open_doors(f"async def f(s, texts, x, ready: RoomText):\n    {body}\n") == []


@pytest.mark.parametrize("body", [
    "await s.to_room(a, b, c, x)", "await s.to_room(a, b, c, 'k')", "await s.to_room(a, b, c, f'{x}')",
    "await s.to_room(a, b, c, await texts.render(a, 'k', 'en'))", "await s.to_room(a, b, c, batch.text)",
    "await s.to_room(a, b, c, room.room(x))", "await s.to_room(*x)", "await s.to_room(a, *x, room_text(x))",
    "await s.to_room(a, b, c, **x)", "await s.to_room(a, b, c, elsewhere)", "p = partial(s.to_room, a)",
    "await s.to_room(a, b, c, RoomText(x))", "t = cast(RoomText, x)", "t = cast('RoomText', x)",
    "t = room_text(x)\n    t += x\n    await s.to_room(a, b, c, t)",
    "t = room_text(x)\n    for t in x:\n        await s.to_room(a, b, c, t)",
    "ready = x\n    await s.to_room(a, b, c, ready)", "await s.to_room(a, b, c, room_text(x) + x)",
], ids=range(18))
def test_a_text_that_was_not_checked_is_found(body):
    assert _open_doors(f"async def f(s, texts, x, ready: RoomText):\n    {body}\n") != []
