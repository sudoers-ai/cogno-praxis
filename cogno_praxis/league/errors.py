"""The one refusal the league's data readers and validators raise. Pure.

A validator of this package that meets a value it may not store raises :class:`LeagueDataError`.
Where the caller has to tell one refusal from another, the message is a closed, machine-readable
word (``"opening_too_long"``, ``"voice_invalid"``): a route can hand it back as it is, and it never
carries the value that was refused.
"""

from __future__ import annotations

__all__ = ["LeagueDataError"]


class LeagueDataError(ValueError):
    """A value that does not match the league's rules for it. Always this, never a bare
    ``TypeError``: a bad caller value is a refusal, not a crash."""
