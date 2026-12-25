"""Shared pieces of the administrative-change tests: an injected clock, invented data, and a legal
path through the lifecycle to every status — derived from the table, so a move added to it without
its arguments fails in ``test_admin_changes.py``."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from cogno_praxis.admin.changes import (ADJUST_REQUESTED, APPROVED, AWAITING_DECISION,
                                        AWAITING_REVIEW, CONFIG_KIND, FAILED, LARGE, MERGED,
                                        QUEUED, REFUSED, RUNNING, SERVED, SMALL, WITHDRAWN,
                                        ChangeClassification, ChangeRequest, ConfigChange,
                                        InMemoryChangeLog, Summaries)

ADMIN = "admin-marlow"
PR = "https://github.com/example-org/example-repo/pull/7"
SHA = "c" * 40                                  # a hand-written SHA, nobody's commit
TEXT = "please add the trellis-prune skill to the florist vertical"

#: The fields the tests open to a configuration request. The library has no list of its own.
FIELDS = ("greeting", "house_rules")


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.t += timedelta(seconds=1)
        return self.t


def small() -> ChangeClassification:
    return ChangeClassification(size=SMALL, reasons=("one file",), by="review")


def large() -> ChangeClassification:
    return ChangeClassification(size=LARGE, reasons=("new skill",), by="review")


CFG = ConfigChange(tenant_id="tenant-7", persona_id="persona-a", field="greeting", value="hello",
                   allowed=FIELDS)

#: For every LEGAL move, the arguments that satisfy its rules.
LEGAL_ARGS: "dict[tuple[str, str], dict]" = {
    (QUEUED, RUNNING): {"by": "runner"},
    (QUEUED, WITHDRAWN): {"by": ADMIN},
    (RUNNING, AWAITING_REVIEW): {"by": "runner", "pr_url": PR,
                                 "summaries": Summaries("h", "o", "d")},
    (RUNNING, FAILED): {"by": "runner", "result": {"ok": False, "subtype": "error"}},
    (AWAITING_REVIEW, APPROVED): {"by": "review", "classification": small()},
    (AWAITING_REVIEW, AWAITING_DECISION): {"by": "review", "classification": large()},
    (AWAITING_REVIEW, FAILED): {"by": "review"},
    (AWAITING_DECISION, APPROVED): {"by": ADMIN, "decision_comment": "go"},
    (AWAITING_DECISION, REFUSED): {"by": ADMIN},
    (AWAITING_DECISION, ADJUST_REQUESTED): {"by": ADMIN, "decision_comment": "rename it"},
    (ADJUST_REQUESTED, RUNNING): {"by": "runner"},
    (ADJUST_REQUESTED, WITHDRAWN): {"by": ADMIN},
    (APPROVED, MERGED): {"by": "runner", "result": {"merged": True}},
    (APPROVED, FAILED): {"by": "runner"},
    (MERGED, SERVED): {"by": "deployer", "served_sha": SHA},
    # a CONFIG request's own two edges
    (QUEUED, AWAITING_DECISION): {"by": "host"},
    (APPROVED, SERVED): {"by": ADMIN, "result": {"previous": "old", "applied": True}},
}

#: The edges only a CONFIG request may take…
CONFIG_ONLY: "frozenset[tuple[str, str]]" = frozenset({(QUEUED, AWAITING_DECISION),
                                                      (APPROVED, SERVED)})
#: …and its own path to the statuses it can be in.
CONFIG_PATH_TO: "dict[str, list[str]]" = {
    QUEUED: [],
    AWAITING_DECISION: [AWAITING_DECISION],
    APPROVED: [AWAITING_DECISION, APPROVED],
}

#: A path from `queued` to every status, through legal moves only.
PATH_TO: "dict[str, list[str]]" = {
    QUEUED: [],
    RUNNING: [RUNNING],
    AWAITING_REVIEW: [RUNNING, AWAITING_REVIEW],
    AWAITING_DECISION: [RUNNING, AWAITING_REVIEW, AWAITING_DECISION],
    APPROVED: [RUNNING, AWAITING_REVIEW, APPROVED],
    REFUSED: [RUNNING, AWAITING_REVIEW, AWAITING_DECISION, REFUSED],
    ADJUST_REQUESTED: [RUNNING, AWAITING_REVIEW, AWAITING_DECISION, ADJUST_REQUESTED],
    MERGED: [RUNNING, AWAITING_REVIEW, APPROVED, MERGED],
    SERVED: [RUNNING, AWAITING_REVIEW, APPROVED, MERGED, SERVED],
    FAILED: [RUNNING, FAILED],
    WITHDRAWN: [WITHDRAWN],
}


async def walk(log, status: str, *, config: bool = False, text: str = TEXT):
    """A new record of ``log``, taken to ``status`` through legal moves."""
    if config:
        rec = await log.create(ChangeRequest(actor=ADMIN, request_text=text, kind=CONFIG_KIND,
                                             config=CFG))
    else:
        rec = await log.create(ChangeRequest(actor=ADMIN, request_text=text))
    for nxt in (CONFIG_PATH_TO if config else PATH_TO)[status]:
        rec = await log.transition(rec.request_id, nxt, **LEGAL_ARGS[(rec.status, nxt)])
    assert rec.status == status
    return rec


async def at_status(status: str, *, config: bool = False):
    log = InMemoryChangeLog(clock=Clock())
    return log, await walk(log, status, config=config)
