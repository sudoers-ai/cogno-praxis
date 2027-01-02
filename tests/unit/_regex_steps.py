"""How much work a pattern is, in steps and not in seconds: a clock says how busy the machine is.

:func:`steps` walks a pattern as :mod:`re` parses it, in the order :mod:`re` tries it, and counts every try. Only
the walk is written here. Whether ONE character or one edge fits is asked of :mod:`re` itself, and :func:`steps`
fails when what it found is not what :mod:`re` finds. The engine skips tries that cannot succeed, so the count is
never less than its work.
"""

from __future__ import annotations

import re
from collections.abc import Collection

try:
    from re import _compiler, _constants, _parser
except ImportError:                                            # Python 3.10
    import sre_compile as _compiler
    import sre_constants as _constants
    import sre_parse as _parser

_CHARACTER = (_constants.LITERAL, _constants.NOT_LITERAL, _constants.IN, _constants.ANY)
_ALPHABET = re.ASCII | re.UNICODE | re.LOCALE
#: More tries than a text of a few hundred letters is worth. A pattern that can read each word of it in two ways takes
#: twice as many with each word, and would be walked for ever.
_MOST = 3_000_000


class _Walk:
    def __init__(self, text: str) -> None:
        self.text, self.count = text, 0
        self._asked: "dict[tuple, re.Pattern[str]]" = {}

    def _fits(self, node, at: int, flags: int) -> bool:
        """Whether ``node``, one character or one edge, is there at ``at``."""
        self.count += 1
        assert self.count < _MOST, "it tries again and again"
        if (id(node), flags) not in self._asked:
            piece = _parser.SubPattern(_parser.State(), [node])
            self._asked[id(node), flags] = _compiler.compile(piece, flags)
        return self._asked[id(node), flags].match(self.text, at) is not None

    def ends(self, nodes, at: int, flags: int):
        """Every place where ``nodes`` may end when they begin at ``at``, in the order they are tried."""
        if not nodes:
            yield at
            return
        for end in self._node(nodes[0], at, flags):
            yield from self.ends(nodes[1:], end, flags)

    def _node(self, node, at: int, flags: int):
        op, arg = node
        if op in _CHARACTER:
            if self._fits(node, at, flags):
                yield at + 1
        elif op is _constants.AT:
            if self._fits(node, at, flags):
                yield at
        elif op is _constants.BRANCH:
            for way in arg[1]:
                yield from self.ends(way.data, at, flags)
        elif op is _constants.SUBPATTERN:
            _, on, off, inner = arg
            yield from self.ends(inner.data, at, ((flags & ~_ALPHABET if on & _ALPHABET else flags) | on) & ~off)
        elif op in (_constants.ASSERT, _constants.ASSERT_NOT):
            side, inner = arg
            start = at - inner.getwidth()[0] if side < 0 else at
            there = start >= 0 and next(self.ends(inner.data, start, flags), None) is not None
            if there is (op is _constants.ASSERT):
                yield at
        elif op is _constants.MAX_REPEAT:
            yield from self._repeat(*arg, at, flags)
        elif op is _constants.MIN_REPEAT:
            yield from self._few(*arg, at, flags)
        elif op is _constants.FAILURE:                         # `(?!)`, what no text fits
            return
        else:
            raise NotImplementedError(f"this walk has no {op}")

    def _repeat(self, least: int, most: int, inner, at: int, flags: int):
        if len(inner.data) == 1 and inner.data[0][0] in _CHARACTER:
            end = at
            while end - at < most and self._fits(inner.data[0], end, flags):
                end += 1
            for back in range(end, at + least - 1, -1):        # the longest first, and one letter less each time
                self.count += 1
                yield back
            return
        if most:
            for end in self.ends(inner.data, at, flags):
                yield from self._repeat(max(least - 1, 0), most - 1, inner, end, flags)
        if not least:
            yield at

    def _few(self, least: int, most: int, inner, at: int, flags: int):
        """The same of a repeat that takes as little as it can: the shortest first."""
        if not least:
            self.count += 1
            yield at
        if most:
            for end in self.ends(inner.data, at, flags):
                yield from self._few(max(least - 1, 0), most - 1, inner, end, flags)


def steps(pattern: "re.Pattern[str]", text: str) -> int:
    """How many tries it takes to find every match of ``pattern`` in ``text``."""
    tree, walk = _parser.parse(pattern.pattern, pattern.flags), _Walk(text)
    found, at = [], 0
    while at <= len(text):
        end = next(walk.ends(tree.data, at, tree.state.flags), None)
        found += [(at, end)] if end is not None else []
        at = at + 1 if end is None or end == at else end
    assert found == [match.span() for match in pattern.finditer(text)], "the walk is not the one of `re`"
    return walk.count


def patterns_of(module) -> "dict[str, re.Pattern[str]]":
    """Every pattern ``module`` keeps, alone or in a table, by its name: a new one is measured too."""
    return {f"{name} {key}".strip(): one for name, value in vars(module).items()
            for key, one in (value.items() if isinstance(value, dict) else [("", value)])
            if isinstance(one, re.Pattern)}


#: What a hostile text is made of: how it begins, what it repeats and how it ends. A careless pattern reads each of
#: them again from every letter of it.
_MADE_OF = (
    ("", "a", ""), ("", "a", "!"), ("", "a-", ""), ("", "a.", "/"), ("", " ", "x"), ("", "-", ""), ("", "0", "x"),
    ("", "-0", ""), ("", "@", " "), ("", "e\u0301", ""), ("", "\u212a", ""), ("", "https://", ""), ("https://", "a", " "),
    ("", "www.", ""), ("", "youtube.com", ""), ("", "x.youtube.com ", ""), ("github", " ", "x"), ("github:", " ", ""),
    ("github:", "a", " b"), ("github:a", " ", "b"), ("", "LIGA-", ""), ("", "LIGA00000", ""), ("", "#LIGA002R9H ", ""),
    ("", "activity-1", ""), ("", "(activity:1234567890,", ""), ("", "link ", ""), ("", "no ", "y"), ("", "you ", ""),
    ("", "insignia", ""), ("Ug", "z", "."), ("pfbid", "Z", "/"), ("", "0123456789abcdef-", ""))


def growth(pattern: "re.Pattern[str]", size: int = 120, also: "Collection[tuple[str, str, str]]" = ()
           ) -> "tuple[float, str]":
    """How many times the work is when a hostile text is twice as long, at the worst, and what that text is made
    of. A pattern that reads each letter a fixed number of times answers 2, and one that starts over from each, 4.
    ``also`` are texts made for this pattern, as the ones of :data:`_MADE_OF`: with what it begins by, again and
    again."""
    def work(head: str, unit: str, tail: str, n: int) -> int:
        return steps(pattern, head + (unit * n)[:n] + tail)
    return max((work(*made, 2 * size) / work(*made, size), repr(made)) for made in (*_MADE_OF, *also))
