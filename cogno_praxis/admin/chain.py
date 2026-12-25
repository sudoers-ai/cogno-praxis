"""A tamper-evident hash chain over a :class:`~.changes.ChangeLog` — a WRAPPER, never a change to
the store.

:class:`HashChainedChangeLog` implements ``ChangeLog`` by delegating to any inner one, and after
every ``create`` and every ``transition`` it SEALS the move as one link in a
:class:`ChainStore`. :func:`verify_chain` re-reads the chain and the log and names the first link
that does not hold.

**One GLOBAL chain, not one chain per record — and why.** Every link carries a global ``seq``
(0, 1, 2, …) and the ``prev_hash`` of the link before it, whatever record that one belonged to.
Per record, deleting a WHOLE record together with its links leaves nothing behind that points at
it: the other chains are intact and the gap is invisible. With one chain the deleted links were
somebody's ``prev_hash``, so the next link no longer matches (``prev_mismatch``/``seq_gap``), and
a record deleted from the log alone leaves links that name it (``record_missing``). The price is
that appends are serialised across records — a database store takes one lock for all of them —
which costs nothing at the volume of administrative changes.

**The limits, declared: two things are not detectable from inside.** A truncation of the TAIL: if
the LAST links of the chain are removed together with the records they sealed, what remains is a
shorter chain that verifies. And a rewrite by somebody who can write to BOTH stores, the records
and the links: no hash here is keyed by a secret, so they can edit a record, compute every link
from there on again, and what they leave verifies. The chain is evidence against whoever writes to
one of the two. Only an anchor kept somewhere else — the ``head_seq``/``head_hash`` that
:class:`ChainReport` exposes, written down by whoever audits — shows either. No anchor is
published by this module.

**What one link hashes.** ``hash = sha256(prev_hash || canonical_json(payload))``, hex, where
``prev_hash`` is the previous link's hash (:data:`GENESIS` for ``seq`` 0) as ASCII bytes and
``canonical_json`` is THE canonical encoding of the change log (:func:`.changes.canonical_json`:
sorted keys, no whitespace, UTF-8). The payload is the transition entry plus the fields the move
wrote::

    {"v": 1, "seq": n, "request_id": …, "position": i, "at": <ISO-8601 UTC>,
     "from": <status|null>, "to": <status>, "by": <label>,
     "fields": {<field name>: <sha256 of canonical_json(value)>, …}}

``position`` is the index of the move in the record's ``history`` (0 = the creation), so a
replay or a reorder inside a record is visible on its own. The creation seals ``actor``,
``request_text``, ``kind`` (``null`` when the requester declared none) and ``config`` (``null``
for every kind but the configuration one); a transition seals the fields it was given plus
``decision`` when it derives one (a move out of ``awaiting_decision``).

**Digests, not values.** A link keeps the SHA-256 of each field's canonical value, never the
value: the administrator's request text and the runner's summaries are not copied into a second
table. A digest is enough to verify — the current value of every field must match the digest of
the LATEST link that wrote it, and a field no link wrote must still hold its default — and a past
value that a later move overwrote is still committed to by the chain, it simply cannot be read
back from it.

**What cannot be sealed is refused before anything is written.** The wrapper works the move out and
seals it, on the side, before it asks the inner log to write it: a text that has no UTF-8 form (a
lone surrogate), or any other value with no canonical JSON, is an ``InvalidChange`` that quotes
nothing, and neither the record nor the chain has moved.

**A crash between the move and its seal** leaves a history entry with no link; ``verify_chain``
reports it as ``unsealed_entry`` — loud, never silent. A wrapper over ANY log cannot put both in
one transaction.

**Bounds of the verification**: every record the chain names is fetched with ``get``; records
written AROUND the wrapper (no link at all) are looked for among the newest
:data:`~.changes.MAX_LIST`, because the port has no other way to enumerate them.

No log line: a broken chain is a :class:`ChainReport` the caller reads; nothing here writes
the administrator's text or a digest anywhere but the store.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence, runtime_checkable

from cogno_praxis.admin.changes import (AWAITING_DECISION, MAX_LIST, WRITABLE_FIELDS, ChangeLog,
                                        ChangeLogError, ChangeRecord, ChangeRequest,
                                        InvalidChange, UnknownRequest, apply_transition,
                                        canonical_json, new_record, record_to_json)

#: The ``prev_hash`` of the first link.
GENESIS = "0" * 64

#: The version of the payload shape; part of every hash.
PAYLOAD_VERSION = 1

#: What the creation link seals (beyond the entry itself). ``config`` joined the list after the
#: first chains were written: a link older than that does not name it, and the verification then
#: reads the field's DEFAULT, ``null`` (:data:`_DEFAULTS`) — so an older chain verifies unchanged.
CREATE_FIELDS: "frozenset[str]" = frozenset({"actor", "request_text", "kind", "config"})

#: The creation fields every record ALWAYS had, and that therefore have no default to fall back
#: on: a record whose creation link does not seal them is broken, never "older" than them.
_ALWAYS_SEALED: "frozenset[str]" = frozenset({"actor", "request_text", "kind"})

#: Every field a link may seal. ``decision`` is derived by the move, never passed.
SEALABLE_FIELDS: "frozenset[str]" = frozenset(CREATE_FIELDS | WRITABLE_FIELDS | {"decision"})

#: Why a chain does not hold — the closed alphabet of :attr:`BrokenLink.reason`.
BREAK_REASONS: "frozenset[str]" = frozenset({
    "seq_gap",            # the seqs are not 0, 1, 2, … in order
    "prev_mismatch",      # a link's prev_hash is not the hash of the link before it
    "hash_mismatch",      # a link's hash is not sha256(prev_hash || canonical payload)
    "record_missing",     # a link names a request_id the log does not have
    "entry_mismatch",     # a history entry differs from its link (at/from/to/by), or a link
                          # names a position the history does not have
    "unsealed_entry",     # the history has an entry no link seals
    "field_mismatch",     # a field's current value is not what its latest link sealed
    "unchained_record",   # a record in the log that no link names at all
})


class ChainError(ChangeLogError):
    """The chain store refused an append (e.g. a position sealed twice)."""


def _iso(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat()


def field_digest(value: Any) -> str:
    """SHA-256 hex of the canonical JSON of one field's JSON form."""
    return hashlib.sha256(canonical_json(value)).hexdigest()


@dataclass(frozen=True)
class ChainLink:
    seq: int
    request_id: str
    position: int
    at: datetime
    from_status: "Optional[str]"
    to_status: str
    by: str
    fields: "Mapping[str, str]"
    prev_hash: str
    hash: str


def link_payload(*, seq: int, request_id: str, position: int, at: datetime,
                 from_status: "Optional[str]", to_status: str, by: str,
                 fields: "Mapping[str, str]") -> "dict[str, Any]":
    return {"v": PAYLOAD_VERSION, "seq": seq, "request_id": request_id, "position": position,
            "at": _iso(at), "from": from_status, "to": to_status, "by": by,
            "fields": dict(fields)}


def link_hash(prev_hash: str, payload: "Mapping[str, Any]") -> str:
    """``sha256(prev_hash || canonical_json(payload))`` — the ONE definition of a link's hash."""
    return hashlib.sha256(prev_hash.encode("ascii") + canonical_json(payload)).hexdigest()


def _payload_of(link: ChainLink) -> "dict[str, Any]":
    return link_payload(seq=link.seq, request_id=link.request_id, position=link.position,
                        at=link.at, from_status=link.from_status, to_status=link.to_status,
                        by=link.by, fields=link.fields)


def seal_after(tail: "Optional[ChainLink]", record: ChangeRecord,
               names: "frozenset[str]") -> ChainLink:
    """The link that seals ``record``'s LAST history entry, chained after ``tail``. PURE."""
    unknown = sorted(set(names) - SEALABLE_FIELDS)
    if unknown:
        raise ChainError(f"not a sealable field: {unknown}")
    entry = record.history[-1]
    as_json = record_to_json(record)
    digests = MappingProxyType({n: field_digest(as_json[n]) for n in sorted(names)})
    seq = 0 if tail is None else tail.seq + 1
    prev = GENESIS if tail is None else tail.hash
    kw: "dict[str, Any]" = dict(seq=seq, request_id=record.request_id,
                                position=len(record.history) - 1, at=entry.at,
                                from_status=entry.from_status, to_status=entry.to_status,
                                by=entry.by, fields=digests)
    return ChainLink(prev_hash=prev, hash=link_hash(prev, link_payload(**kw)), **kw)


# ── the store of links ───────────────────────────────────────────────────────────────────

Seal = Callable[["Optional[ChainLink]"], ChainLink]


@runtime_checkable
class ChainStore(Protocol):
    """Append-only. ``append`` reads the tail, calls ``make(tail)`` and stores what it returns —
    ATOMICALLY with respect to every other ``append`` (one global chain)."""

    async def append(self, make: Seal) -> ChainLink: ...

    async def links(self) -> "Sequence[ChainLink]": ...      # every link, by seq


class InMemoryChainStore:
    """The twin. ``append`` does not await between reading the tail and storing the link, so it
    is atomic on one event loop."""

    def __init__(self) -> None:
        self._links: "list[ChainLink]" = []
        self._positions: "set[tuple[str, int]]" = set()

    async def append(self, make: Seal) -> ChainLink:
        link = make(self._links[-1] if self._links else None)
        key = (link.request_id, link.position)
        if key in self._positions:
            raise ChainError("this (request_id, position) is already sealed")
        self._positions.add(key)
        self._links.append(link)
        return link

    async def links(self) -> "Sequence[ChainLink]":
        return tuple(self._links)


# ── the wrapper ──────────────────────────────────────────────────────────────────────────

def _written(record: ChangeRecord, fields: "Mapping[str, Any]") -> "frozenset[str]":
    """The names the last move of ``record`` wrote: the ``fields`` it was given, and ``decision``
    when it derived one."""
    derived = {"decision"} if record.history[-1].from_status == AWAITING_DECISION else set()
    return frozenset(derived.union(fields))


#: The instant of a move that is worked out and never written.
_NO_INSTANT = datetime(2000, 1, 1, tzinfo=timezone.utc)


def _require_sealable(record: ChangeRecord, names: "frozenset[str]") -> None:
    """Raise ``InvalidChange`` when :func:`seal_after` could not seal ``record``'s last move. The
    error quotes nothing and carries no other one: the encoder's own names the text."""
    try:
        seal_after(None, record, names)
        sealable = True
    except ValueError:                                   # UnicodeEncodeError is one
        sealable = False
    if not sealable:
        raise InvalidChange("a value of this change cannot be sealed (a text that is not valid "
                            "Unicode); nothing was recorded")


class HashChainedChangeLog:
    """A :class:`~.changes.ChangeLog` whose every move is sealed in ``chain``. Reads pass
    through untouched. A move that could not be sealed is refused before ``inner`` is asked to
    write it, by the lifecycle's own two functions, run once more on the side."""

    def __init__(self, inner: ChangeLog, chain: ChainStore) -> None:
        if not isinstance(inner, ChangeLog):
            raise TypeError("inner must implement ChangeLog")
        if isinstance(inner, HashChainedChangeLog):
            raise TypeError("the log is already chained")
        if not isinstance(chain, ChainStore):
            raise TypeError("chain must implement ChainStore")
        self.inner = inner
        self.chain = chain

    async def create(self, request: ChangeRequest) -> ChangeRecord:
        _require_sealable(new_record(request, at=_NO_INSTANT), CREATE_FIELDS)
        rec = await self.inner.create(request)
        await self.chain.append(lambda tail: seal_after(tail, rec, CREATE_FIELDS))
        return rec

    async def get(self, request_id: str) -> ChangeRecord:
        return await self.inner.get(request_id)

    async def list(self, limit: int = 50,
                   status: "Optional[str]" = None) -> "Sequence[ChangeRecord]":
        return await self.inner.list(limit, status)

    async def transition(self, request_id: str, new_status: str, *, by: str,
                         **fields: Any) -> ChangeRecord:
        current = await self.inner.get(request_id)
        ahead = apply_transition(current, new_status, by=by, at=_NO_INSTANT, **fields)
        _require_sealable(ahead, _written(ahead, fields))
        rec = await self.inner.transition(request_id, new_status, by=by, **fields)
        sealed = _written(rec, fields)
        await self.chain.append(lambda tail: seal_after(tail, rec, sealed))
        return rec


# ── verification ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class BrokenLink:
    """The first place the chain does not hold. ``seq``/``position`` are ``None`` when there is
    no link to name (an unsealed entry has a position but no seq; an unchained record has
    neither). ``field`` is a field NAME (closed set), never a value."""

    reason: str
    request_id: str
    seq: "Optional[int]" = None
    position: "Optional[int]" = None
    field: "Optional[str]" = None


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    links: int
    records: int
    head_seq: "Optional[int]" = None
    head_hash: str = GENESIS
    broken: "Optional[BrokenLink]" = None


def _defaults() -> "Mapping[str, Any]":
    """The JSON form of every sealable field on a record no move has written — DERIVED from a
    fresh record, not written by hand."""
    fresh = new_record(ChangeRequest(actor="x", request_text="x", request_id="x"),
                       at=datetime(2000, 1, 1, tzinfo=timezone.utc))
    js = record_to_json(fresh)
    return MappingProxyType({n: js[n] for n in SEALABLE_FIELDS - _ALWAYS_SEALED})


_DEFAULTS = _defaults()


def _walk(links: "Sequence[ChainLink]") -> "Optional[BrokenLink]":
    prev = GENESIS
    for i, link in enumerate(links):
        if link.seq != i:
            return BrokenLink("seq_gap", link.request_id, link.seq, link.position)
        if link.prev_hash != prev:
            return BrokenLink("prev_mismatch", link.request_id, link.seq, link.position)
        if link_hash(link.prev_hash, _payload_of(link)) != link.hash:
            return BrokenLink("hash_mismatch", link.request_id, link.seq, link.position)
        prev = link.hash
    return None


def _check_record(rec: ChangeRecord, own: "Sequence[ChainLink]") -> "Optional[BrokenLink]":
    rid = rec.request_id
    by_pos = {link.position: link for link in own}
    if len(by_pos) != len(own):
        dup = sorted(own, key=lambda lk: lk.seq)[-1]
        return BrokenLink("entry_mismatch", rid, dup.seq, dup.position)
    for link in sorted(own, key=lambda lk: lk.seq):
        if link.position >= len(rec.history):
            return BrokenLink("entry_mismatch", rid, link.seq, link.position)
        e = rec.history[link.position]
        if (_iso(e.at), e.from_status, e.to_status, e.by) != (
                _iso(link.at), link.from_status, link.to_status, link.by):
            return BrokenLink("entry_mismatch", rid, link.seq, link.position)
    for pos in range(len(rec.history)):
        if pos not in by_pos:
            return BrokenLink("unsealed_entry", rid, None, pos)
    # The record's own scalars must agree with its history (status, the two instants).
    last, first = rec.history[-1], rec.history[0]
    if (rec.status != last.to_status or _iso(rec.updated_at) != _iso(last.at)
            or _iso(rec.created_at) != _iso(first.at)):
        lk = by_pos[len(rec.history) - 1]
        return BrokenLink("entry_mismatch", rid, lk.seq, lk.position)
    # Every sealable field: the digest of the LATEST link (by position) that wrote it.
    js = record_to_json(rec)
    latest: "dict[str, ChainLink]" = {}
    for pos in sorted(by_pos):
        for name in by_pos[pos].fields:
            latest[name] = by_pos[pos]
    for name in sorted(SEALABLE_FIELDS):
        if name in latest:
            if latest[name].fields[name] != field_digest(js[name]):
                lk = latest[name]
                return BrokenLink("field_mismatch", rid, lk.seq, lk.position, name)
        elif js[name] != _DEFAULTS.get(name, object()):
            lk = by_pos[len(rec.history) - 1]
            return BrokenLink("field_mismatch", rid, lk.seq, lk.position, name)
    return None


async def verify_chain(log: HashChainedChangeLog) -> ChainReport:
    """Re-read the chain and the log; ``ok`` or the FIRST link that does not hold.

    Order: the chain itself, link by link (seq, prev_hash, hash); then each record the chain
    names, in the order of its first link (exists, entries, unsealed entries, fields); then the
    records the log has and no link names (among the newest ``MAX_LIST``)."""
    if not isinstance(log, HashChainedChangeLog):
        raise TypeError("verify_chain reads a HashChainedChangeLog")
    links = tuple(await log.chain.links())
    head_seq = links[-1].seq if links else None
    head_hash = links[-1].hash if links else GENESIS

    def report(broken: "Optional[BrokenLink]", records: int) -> ChainReport:
        return ChainReport(ok=broken is None, links=len(links), records=records,
                           head_seq=head_seq, head_hash=head_hash, broken=broken)

    broken = _walk(links)
    if broken is not None:
        return report(broken, 0)

    order: "list[str]" = []
    per: "dict[str, list[ChainLink]]" = {}
    for link in links:
        if link.request_id not in per:
            order.append(link.request_id)
            per[link.request_id] = []
        per[link.request_id].append(link)
    for rid in order:
        try:
            rec = await log.inner.get(rid)
        except UnknownRequest:
            first = per[rid][0]
            return report(BrokenLink("record_missing", rid, first.seq, first.position),
                          len(order))
        broken = _check_record(rec, per[rid])
        if broken is not None:
            return report(broken, len(order))

    for rec in await log.inner.list(MAX_LIST):
        if rec.request_id not in per:
            return report(BrokenLink("unchained_record", rec.request_id), len(order))
    return report(None, len(order))


__all__ = [
    "BREAK_REASONS", "BrokenLink", "CREATE_FIELDS", "ChainError", "ChainLink", "ChainReport",
    "ChainStore", "GENESIS", "HashChainedChangeLog", "InMemoryChainStore", "PAYLOAD_VERSION",
    "SEALABLE_FIELDS", "Seal", "field_digest", "link_hash", "link_payload", "seal_after",
    "verify_chain",
]
