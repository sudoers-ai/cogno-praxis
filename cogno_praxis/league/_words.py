"""The words a community gives to a rule of the engine: how they are checked, and what a pattern makes of
them.

A word that is not written as messages are compared would never match, and nobody would know why. An empty one
would match everything, and one with the signs of a pattern what nobody meant. Each is refused when the object
that carries it is built, and the refusal names the field and never the word.
"""

from __future__ import annotations

from collections.abc import Collection

from cogno_praxis.league.networks import flat

__all__ = ["either", "folded"]


def folded(field: str, said: "Collection[str]", *, one: bool = False) -> "tuple[str, ...]":
    """``said``, the words of ``field``, with none of them repeated. Each is as
    :func:`cogno_praxis.league.networks.flat` leaves a text: small letters without accents, digits, and one
    space between two words; with ``one``, a single word. Anything else is a ``ValueError``, and so is one
    text where a collection of them goes. An empty collection is a community that has no such word."""
    if isinstance(said, str) or not isinstance(said, Collection) or not all(
            isinstance(word, str) and word and word == flat(word) and not (one and " " in word)
            for word in said):
        raise ValueError(f"{field}: each is {'one word, ' if one else ''}in small letters and with no accent")
    return tuple(dict.fromkeys(said))


def either(words: "Collection[str]") -> str:
    """The pattern of any of ``words``, which are :func:`folded`. The longest comes first, so that a name
    inside another never hides it. Of no word at all it is a pattern that matches nothing."""
    return "|".join(sorted(set(words), key=lambda word: (-len(word), word))) or "(?!)"
