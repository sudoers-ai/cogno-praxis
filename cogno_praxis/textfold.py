"""One accent-and-case fold for every comparison this package makes between two texts.

Two spellings of the same word («José», «JOSE», «jose») fold to the same string, so a search, a name
or an answer compares equal whatever keyboard it was typed on. The result is for COMPARING: it is
never shown, and never the text itself.
"""

from __future__ import annotations

import unicodedata
from typing import Optional

__all__ = ["fold"]


def fold(text: "Optional[str]") -> str:
    """``text`` with its accents and its case removed; ``None`` folds to ``""``.

    The order is NFKD, then the combining marks dropped, then ``casefold``. Decomposing FIRST is what
    makes the fold idempotent: a compatibility letter such as «𝐀» decomposes to an upper-case one, so
    a case change before it would be undone. Letters without a decomposition («ł», «李») are kept."""
    folded = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()
