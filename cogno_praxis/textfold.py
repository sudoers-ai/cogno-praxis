"""One accent-and-case fold for every comparison this package makes between two texts.

Two spellings of the same word («José», «JOSE», «jose») fold to the same string, so a search, a name
or an answer compares equal whatever keyboard it was typed on. The result is for COMPARING: it is
never shown, and never the text itself. It is the fold of :mod:`cogno_homeo.vocabulary.text`, which the
sibling packages compare with too; what is no text folds to ``""``, like ``None``.
"""

from __future__ import annotations

from cogno_homeo.vocabulary.text import fold

__all__ = ["fold"]
