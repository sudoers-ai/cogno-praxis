"""The record of an ADMINISTRATIVE CHANGE that awaits a decision — ``ChangeLog``, by ``request_id``.

A change request is what a platform administrator asks for ("add X to the scheduling vertical's
skills"). It is recorded ``queued``; a runner picks it up (``running``) and opens a pull request,
and the result comes back with a three-layer summary (``awaiting_review``); a SMALL change is
approved there, a LARGE one waits for the administrator (``awaiting_decision``), who approves,
refuses or asks for an adjustment — and an adjustment goes back to ``running``. An approved pull
request is ``merged``, and the record is ``served`` once the deployment serves a commit that
contains it (``served_sha``). A CONFIGURATION request (:data:`CONFIG_KIND`) has no pull request: it
waits for the administrator straight from the queue, and the host applies it.

**One way to change a record: :meth:`ChangeLog.transition`.** ``create`` writes the first state
and ``transition`` every later one; there is no ``update``, no ``set_field``, no ``save``. Every
rule of the lifecycle lives in ONE pure function, :func:`apply_transition`. A store adapter calls
it under its own lock, so the in-memory twin and a database adapter cannot disagree about what is
legal, and a wrapper that intercepts ``transition`` (:mod:`.chain`) sees every change the record
will ever undergo.

**The status alphabet is CLOSED** (:data:`STATUSES`) and the legal moves are a table
(:data:`TRANSITIONS`); anything else raises :class:`IllegalTransition`. Beyond the table, five
rules that a table cannot carry:

* a SMALL change is approved from ``awaiting_review``; a LARGE one cannot be — it must go to
  ``awaiting_decision``, and only a large one may (:data:`SIZES`);
* a classification only ESCALATES: once ``large``, a later classification cannot make it
  ``small`` again (otherwise a re-run after an adjustment could skip the administrator);
* the decision out of ``awaiting_decision`` — and a withdrawal — is the REQUESTER's: ``by``
  must be the record's ``actor``, so the runner cannot approve its own work;
* ``awaiting_review`` needs a ``pr_url`` (no pull request, nothing to review: that run is
  ``failed``), ``adjust_requested`` needs a non-blank comment saying what to adjust, and
  ``served`` needs the full ``served_sha``;
* each field may be written only on the moves that produce it (:data:`FIELDS_BY_SOURCE`).

**A decision is taken once.** No status leads back to ``awaiting_decision`` except through a new
run and a new review, so a second decision on the same record is an :class:`IllegalTransition`.
There is no expiry here: a request waits for as long as its administrator leaves it waiting.

**Which persona fields a configuration request may set is the caller's**
(:class:`ConfigChange` takes ``allowed``, with no default): this module names none.

**The history is append-only.** Every record carries ``history``, a tuple of
:class:`HistoryEntry` ``{at, from, to, by}`` starting with the creation (``from`` = ``None``).
:func:`apply_transition` returns a NEW record whose history is the old one plus exactly one
entry; the record and everything in it are frozen (tuples, frozen dataclasses, a read-only
mapping), so a caller holding a record cannot edit what the store holds.

**No log line.** This module logs nothing: a request's text is the administrator's, a summary is
the runner's, and ``LOGGING.md``'s rule is that no line carries text somebody else wrote. Errors
name statuses and field names (closed sets), never a value.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass, field, replace
from dataclasses import field as dataclass_field   # `ConfigChange` has a member named `field`
from datetime import datetime, timezone
from types import MappingProxyType
from typing import (Any, Callable, Collection, Mapping, Optional, Protocol, Sequence, Union,
                    runtime_checkable)

from cogno_praxis.admin.impact import KINDS

# ── the closed alphabet ──────────────────────────────────────────────────────────────────

QUEUED = "queued"
RUNNING = "running"
AWAITING_REVIEW = "awaiting_review"
AWAITING_DECISION = "awaiting_decision"
APPROVED = "approved"
REFUSED = "refused"
ADJUST_REQUESTED = "adjust_requested"
MERGED = "merged"
SERVED = "served"
FAILED = "failed"
WITHDRAWN = "withdrawn"

STATUSES: "frozenset[str]" = frozenset({
    QUEUED, RUNNING, AWAITING_REVIEW, AWAITING_DECISION, APPROVED, REFUSED,
    ADJUST_REQUESTED, MERGED, SERVED, FAILED, WITHDRAWN,
})

#: The legal moves. A status absent from the keys has no way out (terminal).
TRANSITIONS: "Mapping[str, frozenset[str]]" = MappingProxyType({
    # Recorded; the runner picks it up — or the requester takes it back before it starts. A
    # CONFIG request (:data:`CONFIG_KIND`) skips the runner: the host classifies it, closed, and
    # it waits for the administrator at once.
    QUEUED: frozenset({RUNNING, WITHDRAWN, AWAITING_DECISION}),
    # It ran: it opened a pull request (review) or it did not / it errored (failed).
    RUNNING: frozenset({AWAITING_REVIEW, FAILED}),
    # Review classifies it: small → approved here; large → the administrator decides. A pull
    # request that turns out unusable on review is failed.
    AWAITING_REVIEW: frozenset({APPROVED, AWAITING_DECISION, FAILED}),
    # Only the requester leaves this state (see the `by == actor` rule).
    AWAITING_DECISION: frozenset({APPROVED, REFUSED, ADJUST_REQUESTED}),
    # The run is resumed with the requester's comment — or the requester drops it.
    ADJUST_REQUESTED: frozenset({RUNNING, WITHDRAWN}),
    # Approved is not merged: the merge itself can still fail. A CONFIG request is not merged
    # either: the host APPLIES it, and it is `served` (live) the moment it was written.
    APPROVED: frozenset({MERGED, FAILED, SERVED}),
    # The change is in the repository; it is `served` only when the commit the deployment runs
    # contains it. A forward move only: nothing leads back from `served`.
    MERGED: frozenset({SERVED}),
})

TERMINAL: "frozenset[str]" = frozenset(STATUSES - set(TRANSITIONS))

#: The three outcomes of the administrator's decision; ``decision`` is set only by these moves.
DECISIONS: "frozenset[str]" = frozenset({APPROVED, REFUSED, ADJUST_REQUESTED})

SMALL = "small"
LARGE = "large"
SIZES: "frozenset[str]" = frozenset({SMALL, LARGE})

#: A CONFIGURATION request: ONE field of ONE persona of ONE tenant, set to a value the request
#: carries (:class:`ConfigChange`). The host classifies it, closed — nothing free to interpret —
#: so it never goes to the runner: it moves ``queued → awaiting_decision`` at once, the
#: administrator decides with the keyword, and the host writes it (``approved → served``, the
#: previous value kept in ``result``). Not one of :data:`~.impact.KINDS`, which are the
#: classifier's alphabet.
CONFIG_KIND = "config"

#: Every kind a record may carry: what the requester DECLARES (:data:`~.impact.KINDS`, the closed
#: alphabet :func:`~.impact.classify` reads) and the configuration kind. ``None`` = not declared.
RECORD_KINDS: "tuple[str, ...]" = KINDS + (CONFIG_KIND,)

#: Which fields a move may write, by the status it LEAVES. ``decision`` is never passed: it is
#: derived from the move. ``request_id``, ``actor``, ``request_text``, ``kind``, ``config``,
#: ``created_at``, ``status`` and ``history`` are never writable after ``create``.
FIELDS_BY_SOURCE: "Mapping[str, frozenset[str]]" = MappingProxyType({
    QUEUED: frozenset(),
    RUNNING: frozenset({"classification", "summaries", "pr_url", "result"}),
    AWAITING_REVIEW: frozenset({"classification", "summaries"}),
    AWAITING_DECISION: frozenset({"decision_comment"}),
    ADJUST_REQUESTED: frozenset(),
    APPROVED: frozenset({"result"}),
    MERGED: frozenset({"served_sha"}),
})

WRITABLE_FIELDS: "frozenset[str]" = frozenset().union(*FIELDS_BY_SOURCE.values())

#: A request id is a short opaque token: a host may put it on a command line, in a branch name or
#: into a derived identifier, so it is held to a shape that cannot carry anything else. ALWAYS
#: ``fullmatch``: with ``match``, ``$`` also matches before ONE trailing newline, and
#: ``"chg-0001\n"`` would pass.
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: A git object id, full length (SHA-1 or SHA-256), lowercase — never an abbreviation, which
#: stops being unique as the repository grows.
#: ``\Z``, not ``$``: the id is the whole string, with no line break after it.
GIT_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")

#: The most records one :meth:`ChangeLog.list` returns.
MAX_LIST = 500


# ── errors (messages carry closed values only — never a request's or a summary's text) ──────

class ChangeLogError(Exception):
    """Base of everything this module raises on purpose."""


class UnknownRequest(ChangeLogError, KeyError):
    """No record has this ``request_id``."""


class DuplicateRequest(ChangeLogError):
    """``create`` was given a ``request_id`` that already exists."""


class IllegalTransition(ChangeLogError):
    """The move is not in :data:`TRANSITIONS`, or a lifecycle rule refuses it."""


class InvalidChange(ChangeLogError, ValueError):
    """A field is unknown, not writable on this move, or malformed."""


# ── the record ───────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ChangeClassification:
    """The size a RECORD keeps: ``small``/``large``, the reasons (opaque text), and who set it (an
    opaque label, e.g. ``"review"``). Not :class:`cogno_praxis.admin.impact.Classification`, which
    is what the classifier answers and names nobody: a record says who."""

    size: str
    reasons: "tuple[str, ...]" = ()
    by: str = ""

    def __post_init__(self) -> None:
        if self.size not in SIZES:
            raise InvalidChange(f"classification.size must be one of {sorted(SIZES)}")
        if not isinstance(self.reasons, tuple) or not all(
                isinstance(r, str) for r in self.reasons):
            raise InvalidChange("classification.reasons must be a tuple of str")
        if not isinstance(self.by, str) or not self.by.strip():
            raise InvalidChange("classification.by must be a non-blank str")

    def to_json(self) -> "dict[str, Any]":
        return {"size": self.size, "reasons": list(self.reasons), "by": self.by}

    @classmethod
    def from_json(cls, raw: "Mapping[str, Any]") -> "ChangeClassification":
        return cls(size=raw.get("size", ""), reasons=tuple(raw.get("reasons") or ()),
                   by=raw.get("by", ""))


@dataclass(frozen=True)
class Summaries:
    """The three layers of the summary the administrator reads, as OPAQUE text: a one-line
    ``headline``, an ``overview`` paragraph, and the ``detail``. This module never reads them."""

    headline: str = ""
    overview: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        for name in ("headline", "overview", "detail"):
            if not isinstance(getattr(self, name), str):
                raise InvalidChange(f"summaries.{name} must be a str")

    def to_json(self) -> "dict[str, str]":
        return {"headline": self.headline, "overview": self.overview, "detail": self.detail}

    @classmethod
    def from_json(cls, raw: "Mapping[str, Any]") -> "Summaries":
        return cls(headline=raw.get("headline", ""), overview=raw.get("overview", ""),
                   detail=raw.get("detail", ""))


@dataclass(frozen=True)
class HistoryEntry:
    """One move. ``from_status`` is ``None`` on the creation entry only."""

    at: datetime
    from_status: "Optional[str]"
    to_status: str
    by: str

    def to_json(self) -> "dict[str, Any]":
        return {"at": _iso(self.at), "from": self.from_status, "to": self.to_status,
                "by": self.by}

    @classmethod
    def from_json(cls, raw: "Mapping[str, Any]") -> "HistoryEntry":
        return cls(at=_parse_iso(raw["at"]), from_status=raw.get("from"),
                   to_status=raw["to"], by=raw["by"])


Scalar = Union[str, int, float, bool, None]


@dataclass(frozen=True)
class ConfigChange:
    """What a :data:`CONFIG_KIND` request sets: ``field`` of the persona ``persona_id`` of tenant
    ``tenant_id``, to ``value``. Written once, at ``create``; opaque text to this module, which
    never reads ``value``.

    ``allowed`` is the CLOSED list of the fields a change may touch. It is the caller's and it has
    **no default**: a list this library guessed would open a field nobody chose to open. A
    ``field`` outside it cannot be built, whether it comes from a caller or from a stored record
    (:meth:`from_json`), and an empty list refuses every field. The list stays with the change so
    that a copy (``dataclasses.replace``) is held to it too; it is not part of the change's
    identity — not in its ``repr``, its equality or its JSON."""

    tenant_id: str
    persona_id: str
    field: str
    value: str
    allowed: "Collection[str]" = dataclass_field(repr=False, compare=False)

    def __post_init__(self) -> None:
        # A bare string is a collection too — of its letters: it is refused, not read as a list.
        if isinstance(self.allowed, (str, bytes)) or not isinstance(self.allowed, Collection):
            raise InvalidChange("config.allowed must be a collection of field names")
        object.__setattr__(self, "allowed", tuple(self.allowed))
        for name in ("tenant_id", "persona_id"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v.strip():
                raise InvalidChange(f"config.{name} must be a non-blank str")
        if self.field not in self.allowed:
            raise InvalidChange(f"config.field must be one of {list(self.allowed)}")
        if not isinstance(self.value, str):
            raise InvalidChange("config.value must be a str")

    def to_json(self) -> "dict[str, str]":
        return {"tenant_id": self.tenant_id, "persona_id": self.persona_id,
                "field": self.field, "value": self.value}

    @classmethod
    def from_json(cls, raw: "Mapping[str, Any]", *, allowed: "Collection[str]") -> "ConfigChange":
        return cls(tenant_id=raw.get("tenant_id", ""), persona_id=raw.get("persona_id", ""),
                   field=raw.get("field", ""), value=raw.get("value", ""), allowed=allowed)


@dataclass(frozen=True)
class ChangeRequest:
    """What ``create`` takes. ``request_id`` is minted when omitted."""

    actor: str
    request_text: str
    request_id: "Optional[str]" = None
    #: One of :data:`RECORD_KINDS`, or ``None`` (not declared). Written once, at ``create``.
    kind: "Optional[str]" = None
    #: A :data:`CONFIG_KIND` request's change — present exactly when ``kind`` is config.
    config: "Optional[ConfigChange]" = None


@dataclass(frozen=True)
class ChangeRecord:
    request_id: str
    created_at: datetime
    updated_at: datetime
    actor: str
    request_text: str
    status: str
    #: What the requester declared (:data:`RECORD_KINDS`), or ``None``. Never writable after
    #: ``create``.
    kind: "Optional[str]" = None
    classification: "Optional[ChangeClassification]" = None
    summaries: "Optional[Summaries]" = None
    decision: "Optional[str]" = None
    decision_comment: str = ""
    pr_url: "Optional[str]" = None
    result: "Optional[Mapping[str, Scalar]]" = None
    #: The commit the deployment served when the record moved to ``served``.
    served_sha: "Optional[str]" = None
    history: "tuple[HistoryEntry, ...]" = field(default=())
    #: A config request's change (:class:`ConfigChange`); ``None`` for every other kind. Never
    #: writable after ``create``.
    config: "Optional[ConfigChange]" = None


# ── the one definition of the lifecycle ──────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat()


def _parse_iso(raw: str) -> datetime:
    return datetime.fromisoformat(raw).astimezone(timezone.utc)


def _require_aware(at: datetime) -> datetime:
    if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
        raise InvalidChange("the clock must return an aware datetime")
    return at.astimezone(timezone.utc)


def _require_label(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidChange(f"{name} must be a non-blank str")
    return value


def require_requester(record: ChangeRecord, by: Any) -> None:
    """WHO MAY DECIDE, and who may withdraw: the record's own ``actor``, and nobody whose label
    merely looks like it. :func:`apply_transition` asks it of the move, and
    :func:`~.decision.decide` before it reads anything else about the decision."""
    if _require_label(by, "by") != record.actor:
        raise IllegalTransition("the decision is the requester's: `by` must be the actor")


def mint_request_id() -> str:
    return uuid.uuid4().hex


def frozen_result(raw: Any) -> "Mapping[str, Scalar]":
    """A FLAT mapping of str → scalar, copied and made read-only. Nested values are refused:
    a result is a few facts about a run (ok, cost, session, turns), not a document — and a
    nested list would be a mutable hole in a frozen record. Public for a store adapter, which
    rebuilds the ``result`` of a stored row with it."""
    if not isinstance(raw, Mapping):
        raise InvalidChange("result must be a mapping of str to scalars")
    out: "dict[str, Scalar]" = {}
    for k, v in raw.items():
        if not isinstance(k, str):
            raise InvalidChange("result keys must be str")
        if v is not None and not isinstance(v, (str, int, float, bool)):
            raise InvalidChange("result values must be str, int, float, bool or None")
        if isinstance(v, float) and not math.isfinite(v):
            raise InvalidChange("result values must be finite")
        out[k] = v
    return MappingProxyType(out)


def _valid_pr_url(raw: Any) -> str:
    if (not isinstance(raw, str) or not raw.startswith("https://")
            or any(c.isspace() for c in raw) or len(raw) > 500):
        raise InvalidChange("pr_url must be an https URL with no whitespace")
    return raw


def _coerce_field(name: str, value: Any) -> Any:
    if name == "classification":
        if not isinstance(value, ChangeClassification):
            raise InvalidChange("classification must be a ChangeClassification")
        return value
    if name == "summaries":
        if not isinstance(value, Summaries):
            raise InvalidChange("summaries must be a Summaries")
        return value
    if name == "pr_url":
        return _valid_pr_url(value)
    if name == "result":
        return frozen_result(value)
    if name == "served_sha":
        if not isinstance(value, str) or not GIT_SHA_RE.match(value):
            raise InvalidChange("served_sha must be a full lowercase git SHA")
        return value
    if name == "decision_comment":
        if not isinstance(value, str):
            raise InvalidChange("decision_comment must be a str")
        return value
    raise InvalidChange(f"unknown field: {name}")         # pragma: no cover - filtered above


def new_record(request: ChangeRequest, *, at: datetime) -> ChangeRecord:
    """The ``queued`` record ``create`` writes, with its creation entry."""
    if not isinstance(request, ChangeRequest):
        raise InvalidChange("create takes a ChangeRequest")
    actor = _require_label(request.actor, "actor")
    if not isinstance(request.request_text, str) or not request.request_text.strip():
        raise InvalidChange("request_text must be a non-blank str")
    rid = request.request_id if request.request_id is not None else mint_request_id()
    if not isinstance(rid, str) or not REQUEST_ID_RE.fullmatch(rid):
        raise InvalidChange("request_id must match REQUEST_ID_RE")
    if request.kind is not None and request.kind not in RECORD_KINDS:
        raise InvalidChange(f"kind must be None or one of {list(RECORD_KINDS)}")
    if (request.kind == CONFIG_KIND) != (request.config is not None):
        raise InvalidChange("a config request carries exactly one ConfigChange, and only it")
    if request.config is not None and not isinstance(request.config, ConfigChange):
        raise InvalidChange("config must be a ConfigChange")
    at = _require_aware(at)
    return ChangeRecord(
        request_id=rid, created_at=at, updated_at=at, actor=actor,
        request_text=request.request_text, status=QUEUED, kind=request.kind,
        config=request.config,
        history=(HistoryEntry(at=at, from_status=None, to_status=QUEUED, by=actor),))


def apply_transition(record: ChangeRecord, new_status: str, *, by: str, at: datetime,
                     **fields: Any) -> ChangeRecord:
    """The record after ``record.status → new_status``, or a raise. PURE: it reads nothing but
    its arguments, and every adapter calls it — the lifecycle has ONE definition."""
    if new_status not in STATUSES:
        raise IllegalTransition("unknown status (not in STATUSES)")
    src = record.status
    if new_status not in TRANSITIONS.get(src, frozenset()):
        raise IllegalTransition(f"{src} → {new_status} is not a legal move")
    by = _require_label(by, "by")
    at = _require_aware(at)

    unknown = sorted(set(fields) - WRITABLE_FIELDS)
    if unknown:
        raise InvalidChange(f"not writable through transition: {unknown}")
    allowed = FIELDS_BY_SOURCE.get(src, frozenset())
    misplaced = sorted(set(fields) - allowed)
    if misplaced:
        raise InvalidChange(f"{src} → {new_status} may not write: {misplaced}")
    changes = {name: _coerce_field(name, value) for name, value in fields.items()}

    # A classification only escalates.
    new_cls = changes.get("classification")
    if (new_cls is not None and record.classification is not None
            and record.classification.size == LARGE and new_cls.size == SMALL):
        raise IllegalTransition("a large classification cannot be lowered to small")
    cls = new_cls if new_cls is not None else record.classification

    # A CONFIG request has its own edges, and only it may take them: it never goes to the runner,
    # it waits for the administrator straight from the queue, and it is never adjusted (nothing
    # runs it again) — the host writes it (`approved → served`) or it fails.
    config = record.kind == CONFIG_KIND
    if config and new_status in (RUNNING, ADJUST_REQUESTED, MERGED):
        raise IllegalTransition("a config request is applied by the host, never run or merged")
    if src == QUEUED and new_status == AWAITING_DECISION and not config:
        raise IllegalTransition("only a config request waits for the owner straight from queued")
    if src == APPROVED and new_status == SERVED:
        if not config:
            raise IllegalTransition("approved → served is a config request's applier only")
        if not changes.get("result"):
            raise IllegalTransition("an applied config request records its result")
    if src == AWAITING_REVIEW and new_status == APPROVED:
        if cls is None or cls.size != SMALL:
            raise IllegalTransition("only a SMALL change is approved without the owner")
    if new_status == AWAITING_DECISION and not config:
        if cls is None or cls.size != LARGE:
            raise IllegalTransition("only a LARGE change waits for the owner's decision")
    if src == AWAITING_DECISION or new_status == WITHDRAWN:
        require_requester(record, by)
    if new_status == AWAITING_REVIEW and not changes.get("pr_url", record.pr_url):
        raise IllegalTransition("awaiting_review needs a pr_url (no PR: the run is failed)")
    if new_status == MERGED and not record.pr_url:
        raise IllegalTransition("merged needs the record's pr_url")
    if new_status == SERVED and not config and not changes.get("served_sha"):
        raise IllegalTransition("served needs the served_sha the host serves")
    if new_status == ADJUST_REQUESTED and not str(changes.get("decision_comment", "")).strip():
        raise IllegalTransition("adjust_requested needs a comment saying what to adjust")

    if src == AWAITING_DECISION:
        changes["decision"] = new_status
    entry = HistoryEntry(at=at, from_status=src, to_status=new_status, by=by)
    return replace(record, status=new_status, updated_at=at,
                   history=record.history + (entry,), **changes)


# ── the canonical bytes (what the hash chain seals) ──────────────────────────────────────

def record_to_json(record: ChangeRecord) -> "dict[str, Any]":
    return {
        "request_id": record.request_id,
        "created_at": _iso(record.created_at),
        "updated_at": _iso(record.updated_at),
        "actor": record.actor,
        "request_text": record.request_text,
        "kind": record.kind,
        "status": record.status,
        "classification": (record.classification.to_json()
                           if record.classification is not None else None),
        "summaries": record.summaries.to_json() if record.summaries is not None else None,
        "decision": record.decision,
        "decision_comment": record.decision_comment,
        "pr_url": record.pr_url,
        "result": dict(record.result) if record.result is not None else None,
        "served_sha": record.served_sha,
        "history": [e.to_json() for e in record.history],
        "config": record.config.to_json() if record.config is not None else None,
    }


def canonical_json(value: Any) -> bytes:
    """The ONE canonical JSON encoding of the change log: sorted keys, no whitespace
    (``separators=(",", ":")``), UTF-8 (``ensure_ascii=False``), no NaN/Infinity. The hash
    chain (:mod:`.chain`) hashes these bytes; changing them breaks every chain already
    written."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def canonical_record_bytes(record: ChangeRecord) -> bytes:
    """:func:`canonical_json` of :func:`record_to_json`: every field and the whole history, so an
    edit of any of them changes the bytes."""
    return canonical_json(record_to_json(record))


# ── the port ─────────────────────────────────────────────────────────────────────────────

@runtime_checkable
class ChangeLog(Protocol):
    """The store of change requests. ``transition`` is the ONLY way a record changes. An adapter
    builds the first record with :func:`new_record` and every later one with
    :func:`apply_transition`, and holds the row between the read and the write."""

    async def create(self, request: ChangeRequest) -> ChangeRecord: ...

    async def get(self, request_id: str) -> ChangeRecord: ...

    async def list(self, limit: int = 50,
                   status: "Optional[str]" = None) -> "Sequence[ChangeRecord]": ...

    async def transition(self, request_id: str, new_status: str, *, by: str,
                         **fields: Any) -> ChangeRecord: ...


def check_list_args(limit: Any, status: Any) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST:
        raise InvalidChange(f"limit must be an int in 1..{MAX_LIST}")
    if status is not None and status not in STATUSES:
        raise InvalidChange("status must be None or one of STATUSES")


class InMemoryChangeLog:
    """The twin: a dict of frozen records. Same rules, same clock seam, same order of
    ``list`` (newest first, then ``request_id`` descending)."""

    def __init__(self, *, clock: "Callable[[], datetime]" = _utcnow) -> None:
        self._clock = clock
        self._rows: "dict[str, ChangeRecord]" = {}

    async def create(self, request: ChangeRequest) -> ChangeRecord:
        rec = new_record(request, at=self._clock())
        if rec.request_id in self._rows:
            raise DuplicateRequest("request_id already exists")
        self._rows[rec.request_id] = rec
        return rec

    async def get(self, request_id: str) -> ChangeRecord:
        try:
            return self._rows[request_id]
        except KeyError:
            raise UnknownRequest("no such request_id") from None

    async def list(self, limit: int = 50,
                   status: "Optional[str]" = None) -> "Sequence[ChangeRecord]":
        check_list_args(limit, status)
        rows = [r for r in self._rows.values() if status is None or r.status == status]
        rows.sort(key=lambda r: (r.created_at, r.request_id), reverse=True)
        return rows[:limit]

    async def transition(self, request_id: str, new_status: str, *, by: str,
                         **fields: Any) -> ChangeRecord:
        current = await self.get(request_id)
        rec = apply_transition(current, new_status, by=by, at=self._clock(), **fields)
        self._rows[request_id] = rec
        return rec


__all__ = [
    "ADJUST_REQUESTED", "APPROVED", "AWAITING_DECISION", "AWAITING_REVIEW", "CONFIG_KIND",
    "ChangeClassification", "ChangeLog", "ChangeLogError", "ChangeRecord", "ChangeRequest",
    "ConfigChange", "DECISIONS", "DuplicateRequest", "FAILED", "FIELDS_BY_SOURCE", "GIT_SHA_RE",
    "HistoryEntry", "IllegalTransition", "InMemoryChangeLog", "InvalidChange", "LARGE",
    "MAX_LIST", "MERGED", "QUEUED", "RECORD_KINDS", "REFUSED", "REQUEST_ID_RE", "RUNNING",
    "SERVED", "SIZES", "SMALL", "STATUSES", "Scalar", "Summaries", "TERMINAL", "TRANSITIONS",
    "UnknownRequest", "WITHDRAWN", "WRITABLE_FIELDS", "apply_transition",
    "canonical_json", "canonical_record_bytes", "check_list_args", "frozen_result",
    "mint_request_id", "new_record", "record_to_json", "require_requester",
]
