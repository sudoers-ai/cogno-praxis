"""Who recorded a row — the one rule every vertical that scopes by author reads.

A caller's identity arrives as an opaque string the host injects, and a row carries the identity
of whoever recorded it. Both can be blank: a host that has no id for the caller passes none, and
the author column of every store here defaults to ``''``. **An empty id is nobody, and nobody is
the author of nothing** — comparing the two values alone would call an unidentified caller the
author of every row whose author was never recorded.

The blanks around an id are not part of it, on EITHER side: a door records an id without them, and
a row stored with one still belongs to the person it names. Nothing else is folded. The id is
opaque, so ``EMP-1`` and ``emp-1`` are two people.

``None`` is the same nobody. It matters where a store reads ``identity_id=None`` as "no filter":
a missing id handed through would widen the read to everyone's rows instead of narrowing it to
none.

Pure: no store, no role. Whether a role sees rows it did not record is each vertical's own
question, asked before this one.
"""

from __future__ import annotations


def caller_id(identity_id: object) -> str:
    """The id of whoever is asking, without surrounding blanks — ``""`` when nobody is."""
    return identity_id.strip() if isinstance(identity_id, str) else ""


def recorded_by(author_id: object, identity_id: object) -> bool:
    """Did ``identity_id`` record the row whose author is ``author_id``? A blank id recorded nothing."""
    me = caller_id(identity_id)
    return bool(me) and caller_id(author_id) == me
