"""The record of an administrative change (``cogno_praxis.admin.changes``): the closed lifecycle,
the rules a table cannot carry, and an append-only history — on the in-memory twin, with an
injected clock.

A database adapter calls the SAME :func:`apply_transition`, so what holds here holds there.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import inspect
import itertools
import json
import textwrap
from datetime import datetime, timezone

import pytest

from cogno_praxis.admin import changes as ch
from cogno_praxis.admin import impact
from cogno_praxis.admin.changes import (ADJUST_REQUESTED, APPROVED, AWAITING_DECISION,
                                        AWAITING_REVIEW, CONFIG_KIND, FAILED, LARGE, MERGED,
                                        QUEUED, REFUSED, RUNNING, SERVED, STATUSES,
                                        TERMINAL, TRANSITIONS, WITHDRAWN, ChangeClassification,
                                        ChangeRequest, ConfigChange, IllegalTransition,
                                        InMemoryChangeLog, InvalidChange, Summaries,
                                        UnknownRequest)
from tests.unit._change_log import (ADMIN, CFG, CONFIG_ONLY, FIELDS, LEGAL_ARGS, PATH_TO, PR, SHA,
                                    TEXT, Clock, at_status, large, small)


# ── the alphabet and the table ───────────────────────────────────────────────────────────

def test_the_alphabet_is_closed_and_the_table_names_only_it():
    assert STATUSES == {QUEUED, RUNNING, AWAITING_REVIEW, AWAITING_DECISION, APPROVED, REFUSED,
                        ADJUST_REQUESTED, MERGED, SERVED, FAILED, WITHDRAWN}
    for src, dsts in TRANSITIONS.items():
        assert src in STATUSES and dsts <= STATUSES
    assert TERMINAL == {REFUSED, SERVED, FAILED, WITHDRAWN}
    assert set(LEGAL_ARGS) == {(s, d) for s, ds in TRANSITIONS.items() for d in ds}
    assert set(PATH_TO) == STATUSES


@pytest.mark.parametrize("src,dst", sorted(itertools.product(sorted(STATUSES), repeat=2)))
async def test_every_move_is_legal_exactly_when_the_table_says(src, dst):
    """All 121 pairs. A legal one succeeds with its arguments; an illegal one raises
    IllegalTransition even when handed the most permissive arguments, and leaves the stored
    record exactly as it was."""
    log, rec = await at_status(src, config=(src, dst) in CONFIG_ONLY)
    if dst in TRANSITIONS.get(src, frozenset()):
        new = await log.transition(rec.request_id, dst, **LEGAL_ARGS[(src, dst)])
        assert new.status == dst
        assert new.history[-1].from_status == src and new.history[-1].to_status == dst
    else:
        with pytest.raises(IllegalTransition):
            await log.transition(rec.request_id, dst, by=ADMIN)
        assert await log.get(rec.request_id) == rec


async def test_an_unknown_status_is_illegal():
    log, rec = await at_status(QUEUED)
    for bad in ("done", "", "RUNNING", None, 3):
        with pytest.raises(IllegalTransition, match="unknown status"):
            await log.transition(rec.request_id, bad, by="runner")


async def test_a_decision_is_taken_once():
    """SINGLE USE: after a decision the record has left ``awaiting_decision``, so the same decision
    again — or the opposite one — is refused, by the requester too."""
    for first in (APPROVED, REFUSED, ADJUST_REQUESTED):
        log, rec = await at_status(AWAITING_DECISION)
        rec = await log.transition(rec.request_id, first,
                                   **LEGAL_ARGS[(AWAITING_DECISION, first)])
        for again in (APPROVED, REFUSED, ADJUST_REQUESTED):
            with pytest.raises(IllegalTransition):
                await log.transition(rec.request_id, again, by=ADMIN, decision_comment="again")
        assert await log.get(rec.request_id) == rec


# ── served: forward only ─────────────────────────────────────────────────────────────────

def test_served_leads_nowhere_and_failed_is_reached_only_while_there_is_work():
    assert {src for src, dsts in TRANSITIONS.items() if SERVED in dsts} == {MERGED, APPROVED}
    assert TRANSITIONS[MERGED] == {SERVED}
    assert {src for src, dsts in TRANSITIONS.items() if FAILED in dsts} \
        == {RUNNING, AWAITING_REVIEW, APPROVED}


async def test_served_needs_a_full_sha_and_only_merged_writes_it():
    log, rec = await at_status(MERGED)
    assert rec.served_sha is None
    with pytest.raises(IllegalTransition, match="served_sha"):
        await log.transition(rec.request_id, SERVED, by="deployer")
    for bad in ("c" * 7, "C" * 40, "g" * 40, "c" * 41, "c" * 39, "c" * 63, "", 7, None,
                "c" * 40 + "\n", "d" * 64 + "\n", "\n" + "c" * 40, "c" * 40 + " ",
                "c" * 40 + "\n" + "c" * 40):
        with pytest.raises(InvalidChange, match="served_sha"):
            await log.transition(rec.request_id, SERVED, by="deployer", served_sha=bad)
    assert (await log.transition(rec.request_id, SERVED, by="deployer",
                                 served_sha="d" * 64)).served_sha == "d" * 64
    log, rec = await at_status(APPROVED)
    with pytest.raises(InvalidChange, match="may not write"):
        await log.transition(rec.request_id, MERGED, by="runner", served_sha=SHA)


# ── the rules beyond the table ───────────────────────────────────────────────────────────

async def test_a_large_change_is_never_approved_at_review():
    log, rec = await at_status(AWAITING_REVIEW)
    with pytest.raises(IllegalTransition, match="SMALL"):
        await log.transition(rec.request_id, APPROVED, by="review", classification=large())
    with pytest.raises(IllegalTransition, match="SMALL"):           # no classification at all
        await log.transition(rec.request_id, APPROVED, by="review")
    with pytest.raises(IllegalTransition, match="LARGE"):
        await log.transition(rec.request_id, AWAITING_DECISION, by="review",
                             classification=small())
    with pytest.raises(IllegalTransition, match="LARGE"):
        await log.transition(rec.request_id, AWAITING_DECISION, by="review")


async def test_a_classification_only_escalates():
    """Large, then an adjustment and a re-run: the re-run cannot reclassify it small and skip the
    administrator. Small → large is allowed (escalation)."""
    log, rec = await at_status(ADJUST_REQUESTED)
    assert rec.classification.size == LARGE
    rec = await log.transition(rec.request_id, RUNNING, by="runner")
    with pytest.raises(IllegalTransition, match="lowered"):
        await log.transition(rec.request_id, AWAITING_REVIEW, by="runner", pr_url=PR,
                             classification=small())
    rec = await log.transition(rec.request_id, AWAITING_REVIEW, by="runner", pr_url=PR)
    with pytest.raises(IllegalTransition):
        await log.transition(rec.request_id, APPROVED, by="review")
    # control: escalation small → large is legal
    log2, r2 = await at_status(RUNNING)
    r2 = await log2.transition(r2.request_id, AWAITING_REVIEW, by="runner", pr_url=PR,
                               classification=small())
    r2 = await log2.transition(r2.request_id, AWAITING_DECISION, by="review",
                               classification=large())
    assert r2.classification.size == LARGE


@pytest.mark.parametrize("dst", [APPROVED, REFUSED, ADJUST_REQUESTED])
async def test_the_decision_is_the_requesters(dst):
    """WHO MAY DECIDE: the record's own actor, and nobody whose label merely looks like it."""
    log, rec = await at_status(AWAITING_DECISION)
    args = dict(LEGAL_ARGS[(AWAITING_DECISION, dst)])
    for impostor in ("runner", "review", ADMIN + "x", ADMIN.upper(), " " + ADMIN):
        args["by"] = impostor
        with pytest.raises(IllegalTransition, match="requester"):
            await log.transition(rec.request_id, dst, **args)
    args["by"] = ADMIN
    new = await log.transition(rec.request_id, dst, **args)
    assert new.decision == dst


def test_a_git_sha_is_the_whole_string():
    """The pattern is public and callers ``match`` it: the end it names is the end."""
    for good in ("c" * 40, "0123456789abcdef" * 4):
        assert ch.GIT_SHA_RE.match(good) and ch.GIT_SHA_RE.search(good)
        for tail in ("\n", "\r\n", " ", "\x00", "a"):
            assert not ch.GIT_SHA_RE.match(good + tail) and not ch.GIT_SHA_RE.search(good + tail)


async def test_the_requester_rule_is_one_function():
    """What the move asks and what a caller may ask before it, with one answer."""
    _, rec = await at_status(AWAITING_DECISION)
    ch.require_requester(rec, ADMIN)
    with pytest.raises(IllegalTransition, match="requester"):
        ch.require_requester(rec, ADMIN + " ")
    for blank in ("", "  ", None, 7):
        with pytest.raises(InvalidChange, match="`by`|by must be"):
            ch.require_requester(rec, blank)


@pytest.mark.parametrize("src", [QUEUED, ADJUST_REQUESTED])
async def test_only_the_requester_withdraws(src):
    log, rec = await at_status(src)
    with pytest.raises(IllegalTransition, match="requester"):
        await log.transition(rec.request_id, WITHDRAWN, by="runner")
    assert (await log.transition(rec.request_id, WITHDRAWN, by=ADMIN)).status == WITHDRAWN


async def test_decision_is_derived_never_passed():
    log, rec = await at_status(AWAITING_DECISION)
    with pytest.raises(InvalidChange):
        await log.transition(rec.request_id, REFUSED, by=ADMIN, decision=APPROVED)
    new = await log.transition(rec.request_id, REFUSED, by=ADMIN, decision_comment="no")
    assert new.decision == REFUSED and new.decision_comment == "no"


async def test_review_needs_a_pr_and_adjust_needs_a_comment():
    log, rec = await at_status(RUNNING)
    with pytest.raises(IllegalTransition, match="pr_url"):
        await log.transition(rec.request_id, AWAITING_REVIEW, by="runner")
    log, rec = await at_status(AWAITING_DECISION)
    for blank in ({}, {"decision_comment": ""}, {"decision_comment": "   "}):
        with pytest.raises(IllegalTransition, match="comment"):
            await log.transition(rec.request_id, ADJUST_REQUESTED, by=ADMIN, **blank)
    with pytest.raises(InvalidChange, match="decision_comment"):
        await log.transition(rec.request_id, ADJUST_REQUESTED, by=ADMIN, decision_comment=7)


async def test_merged_needs_the_records_pr():
    """The lifecycle cannot reach ``approved`` without one; a row written around it can."""
    _, rec = await at_status(APPROVED)
    with pytest.raises(IllegalTransition, match="pr_url"):
        ch.apply_transition(dataclasses.replace(rec, pr_url=None), MERGED, by="runner",
                            at=rec.updated_at)


@pytest.mark.parametrize("bad", ["http://x/pull/1", "github.com/x", "https://x/ y", 7, "",
                                 "https://" + "a" * 500])
async def test_a_pr_url_is_an_https_url(bad):
    log, rec = await at_status(RUNNING)
    with pytest.raises(InvalidChange):
        await log.transition(rec.request_id, AWAITING_REVIEW, by="runner", pr_url=bad)


async def test_fields_are_written_only_by_the_moves_that_produce_them():
    log, rec = await at_status(QUEUED)
    with pytest.raises(InvalidChange, match="may not write"):
        await log.transition(rec.request_id, RUNNING, by="runner", pr_url=PR)
    log, rec = await at_status(AWAITING_DECISION)
    with pytest.raises(InvalidChange, match="may not write"):
        await log.transition(rec.request_id, APPROVED, by=ADMIN, classification=small())


@pytest.mark.parametrize("name", ["status", "history", "actor", "request_text", "request_id",
                                  "kind", "config", "created_at", "updated_at", "decision",
                                  "bogus"])
async def test_no_identity_field_is_writable_through_transition(name):
    """Asked of the rules directly (``request_id`` cannot even reach the store's ``**fields``:
    Python refuses it as a duplicate of the positional) and, where it can, of the store too."""
    log, rec = await at_status(RUNNING)
    with pytest.raises(InvalidChange, match="not writable"):
        ch.apply_transition(rec, FAILED, by="runner", at=rec.updated_at, **{name: "x"})
    if name != "request_id":
        with pytest.raises(InvalidChange, match="not writable"):
            await log.transition(rec.request_id, FAILED, by="runner", **{name: "x"})
    assert await log.get(rec.request_id) == rec


@pytest.mark.parametrize("bad", [{"nested": {"a": 1}}, {"l": [1]}, {1: "k"}, "flat",
                                 {"f": float("nan")}, {"f": float("inf")}])
async def test_a_result_is_a_flat_mapping_of_scalars(bad):
    log, rec = await at_status(RUNNING)
    with pytest.raises(InvalidChange):
        await log.transition(rec.request_id, FAILED, by="runner", result=bad)


@pytest.mark.parametrize("field,bad", [("classification", "small"),
                                       ("classification", impact.Classification("small")),
                                       ("summaries", {"headline": "h"})])
async def test_a_field_of_another_type_is_refused(field, bad):
    """The classifier's own answer is not a record's classification: it names nobody."""
    log, rec = await at_status(RUNNING)
    with pytest.raises(InvalidChange, match=field):
        await log.transition(rec.request_id, AWAITING_REVIEW, by="runner", pr_url=PR,
                             **{field: bad})


@pytest.mark.parametrize("kw", [{"size": "medium"}, {"size": None}, {"reasons": ["a list"]},
                                {"reasons": (1,)}, {"by": ""}, {"by": "  "}, {"by": None}])
def test_a_classification_says_a_known_size_its_reasons_and_who(kw):
    with pytest.raises(InvalidChange):
        ChangeClassification(**{"size": LARGE, "reasons": ("r",), "by": "review", **kw})


def test_the_summaries_are_text():
    with pytest.raises(InvalidChange, match="overview"):
        Summaries("h", None, "d")                              # type: ignore[arg-type]


async def test_by_is_required_and_the_clock_must_be_aware():
    log, rec = await at_status(QUEUED)
    for bad in ("", "  ", None):
        with pytest.raises(InvalidChange):
            await log.transition(rec.request_id, RUNNING, by=bad)
    naive = InMemoryChangeLog(clock=lambda: datetime(2026, 1, 1, 12, 0))
    with pytest.raises(InvalidChange, match="aware"):
        await naive.create(ChangeRequest(actor=ADMIN, request_text="x"))
    assert (await InMemoryChangeLog().create(ChangeRequest(actor=ADMIN, request_text="x"))
            ).created_at.tzinfo is timezone.utc                 # the default clock is aware


# ── create / get / list ──────────────────────────────────────────────────────────────────

async def test_create_writes_queued_with_its_creation_entry():
    log = InMemoryChangeLog(clock=Clock())
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="chg-0001"))
    assert rec.status == QUEUED and rec.request_id == "chg-0001"
    assert rec.created_at == rec.updated_at == rec.history[0].at
    assert rec.history == (ch.HistoryEntry(rec.created_at, None, QUEUED, ADMIN),)
    with pytest.raises(ch.DuplicateRequest):
        await log.create(ChangeRequest(actor=ADMIN, request_text="again", request_id="chg-0001"))
    minted = await log.create(ChangeRequest(actor=ADMIN, request_text="x"))
    assert ch.REQUEST_ID_RE.fullmatch(minted.request_id)


@pytest.mark.parametrize("bad", [
    ChangeRequest(actor="", request_text="x"),
    ChangeRequest(actor=ADMIN, request_text="  "),
    ChangeRequest(actor=ADMIN, request_text="x", request_id="a b"),
    ChangeRequest(actor=ADMIN, request_text="x", request_id="-flag"),
    ChangeRequest(actor=ADMIN, request_text="x", request_id="x" * 65),
    ChangeRequest(actor=ADMIN, request_text="x", request_id=7),           # type: ignore[arg-type]
    ChangeRequest(actor=ADMIN, request_text="x", kind="bugfix"),          # outside the alphabet
    ChangeRequest(actor=ADMIN, request_text="x", kind=""),
    ChangeRequest(actor=ADMIN, request_text="x", kind=CONFIG_KIND,
                  config={"field": "greeting"}),                          # type: ignore[arg-type]
    {"actor": ADMIN, "request_text": "x"},
])
async def test_create_refuses_a_malformed_request(bad):
    with pytest.raises(InvalidChange):
        await InMemoryChangeLog(clock=Clock()).create(bad)


@pytest.mark.parametrize("rid", ["chg-0001\n", "chg-0001\r\n", "\nchg-0001", "chg\n0001"],
                         ids=["trailing-lf", "trailing-crlf", "leading-lf", "inner-lf"])
async def test_create_refuses_a_request_id_with_a_newline(rid):
    """``re.match`` with a ``$`` accepts ONE trailing newline, and a host puts the id on a command
    line and in a branch name. CONTROL: the same id without it is created."""
    log = InMemoryChangeLog(clock=Clock())
    with pytest.raises(InvalidChange):
        await log.create(ChangeRequest(actor=ADMIN, request_text="x", request_id=rid))
    assert (await log.create(ChangeRequest(actor=ADMIN, request_text="x",
                                           request_id="chg-0001"))).request_id == "chg-0001"


async def test_get_and_transition_on_an_unknown_id():
    log = InMemoryChangeLog(clock=Clock())
    with pytest.raises(UnknownRequest):
        await log.get("nope")
    with pytest.raises(UnknownRequest):
        await log.transition("nope", RUNNING, by="runner")


async def test_list_is_newest_first_filtered_and_bounded():
    log = InMemoryChangeLog(clock=Clock())
    ids = [(await log.create(ChangeRequest(actor=ADMIN, request_text=f"r{i}"))).request_id
           for i in range(4)]
    await log.transition(ids[1], RUNNING, by="runner")
    assert [r.request_id for r in await log.list(10)] == ids[::-1]
    assert [r.request_id for r in await log.list(2)] == ids[::-1][:2]
    assert [r.request_id for r in await log.list(10, status=RUNNING)] == [ids[1]]
    assert await log.list(10, status=MERGED) == []
    for bad_limit in (0, -1, ch.MAX_LIST + 1, True, "5"):
        with pytest.raises(InvalidChange):
            await log.list(bad_limit)
    with pytest.raises(InvalidChange):
        await log.list(5, status="done")


def test_the_twin_implements_the_port_and_routes_every_change_through_the_rules():
    assert isinstance(InMemoryChangeLog(), ch.ChangeLog)

    def calls(fn) -> "set[str]":
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        return {n.func.id for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "apply_transition" in calls(InMemoryChangeLog.transition)
    assert "new_record" in calls(InMemoryChangeLog.create)


# ── the history is append-only ───────────────────────────────────────────────────────────

async def test_every_move_appends_exactly_one_entry_and_keeps_the_rest():
    log = InMemoryChangeLog(clock=Clock())
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="x"))
    for nxt in PATH_TO[SERVED]:
        before = rec
        rec = await log.transition(rec.request_id, nxt, **LEGAL_ARGS[(rec.status, nxt)])
        assert rec.history[:-1] == before.history
        assert len(rec.history) == len(before.history) + 1
        last = rec.history[-1]
        assert (last.from_status, last.to_status) == (before.status, nxt)
        assert last.at == rec.updated_at > before.updated_at
    assert [e.to_status for e in rec.history] == [QUEUED, *PATH_TO[SERVED]]


async def test_a_record_and_its_history_cannot_be_edited_in_place():
    _, rec = await at_status(MERGED)
    assert isinstance(rec.history, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.history[0].to_status = MERGED                  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.status = QUEUED                                # type: ignore[misc]
    with pytest.raises(TypeError):
        rec.result["merged"] = False                       # type: ignore[index]


async def test_the_caller_cannot_reach_the_stored_result_through_its_argument():
    log, rec = await at_status(RUNNING)
    mine = {"ok": False}
    rec = await log.transition(rec.request_id, FAILED, by="runner", result=mine)
    mine["ok"] = True
    assert (await log.get(rec.request_id)).result["ok"] is False


# ── the kind, and the configuration request ──────────────────────────────────────────────

def test_the_kinds_are_the_classifiers_plus_config():
    assert ch.RECORD_KINDS == tuple(impact.KINDS) + (CONFIG_KIND,)


@pytest.mark.parametrize("kind", [None, *impact.KINDS])
async def test_create_keeps_the_declared_kind_and_the_json_carries_it(kind):
    log = InMemoryChangeLog(clock=Clock())
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="x", kind=kind))
    assert rec.kind == kind and ch.record_to_json(rec)["kind"] == kind


@pytest.mark.parametrize("src,dst", sorted(CONFIG_ONLY))
async def test_the_config_edges_are_a_config_requests_only(src, dst):
    """A CODE request cannot take a config edge — it would skip the review (`queued →
    awaiting_decision`) or be served with no merge (`approved → served`). CONTROL: a config
    request takes it."""
    log, rec = await at_status(src)
    with pytest.raises(IllegalTransition, match="config request"):
        await log.transition(rec.request_id, dst, **LEGAL_ARGS[(src, dst)])
    assert await log.get(rec.request_id) == rec
    clog, crec = await at_status(src, config=True)
    assert (await clog.transition(crec.request_id, dst, **LEGAL_ARGS[(src, dst)])).status == dst


@pytest.mark.parametrize("src,dst", [(QUEUED, RUNNING), (AWAITING_DECISION, ADJUST_REQUESTED),
                                     (APPROVED, MERGED)])
async def test_a_config_request_is_never_run_adjusted_or_merged(src, dst):
    log, rec = await at_status(src, config=True)
    with pytest.raises(IllegalTransition, match="never run or merged"):
        await log.transition(rec.request_id, dst, **LEGAL_ARGS[(src, dst)])


async def test_an_applied_config_request_records_its_result():
    log, rec = await at_status(APPROVED, config=True)
    for empty in ({}, {"result": {}}):
        with pytest.raises(IllegalTransition, match="result"):
            await log.transition(rec.request_id, SERVED, by=ADMIN, **empty)


@pytest.mark.parametrize("kw", [{"kind": CONFIG_KIND}, {"config": CFG},
                                {"kind": "correction", "config": CFG}])
async def test_kind_config_and_its_change_come_together(kw):
    with pytest.raises(InvalidChange, match="exactly one"):
        await InMemoryChangeLog(clock=Clock()).create(
            ChangeRequest(actor=ADMIN, request_text="x", **kw))


_CONFIG = {"tenant_id": "tenant-7", "persona_id": "persona-a", "field": "greeting", "value": "x"}


@pytest.mark.parametrize("kw", [{"field": "is_enabled"}, {"field": ""}, {"field": "greet"},
                                {"persona_id": " "}, {"tenant_id": ""}, {"tenant_id": 7},
                                {"value": None}])
def test_a_config_change_sets_an_allowed_field_of_a_named_persona(kw):
    with pytest.raises(InvalidChange):
        ConfigChange(**{**_CONFIG, **kw}, allowed=FIELDS)
    with pytest.raises(InvalidChange):
        ConfigChange.from_json({**_CONFIG, **kw}, allowed=FIELDS)


def test_the_list_of_fields_has_no_default():
    with pytest.raises(TypeError, match="allowed"):
        ConfigChange(**_CONFIG)                               # type: ignore[call-arg]
    with pytest.raises(TypeError, match="allowed"):
        ConfigChange.from_json(_CONFIG)                       # type: ignore[call-arg]


@pytest.mark.parametrize("allowed", [(), frozenset(), "greeting,house_rules", b"greeting", None,
                                     7, iter(FIELDS)],
                         ids=["empty", "empty_set", "str", "bytes", "none", "int", "iterator"])
def test_a_list_that_opens_nothing_or_is_not_a_list_refuses_every_field(allowed):
    """A bare string is a collection of its letters, so it is refused before any field is read."""
    for name in ("greeting", "g"):
        with pytest.raises(InvalidChange):
            ConfigChange(**{**_CONFIG, "field": name}, allowed=allowed)


def test_the_list_stays_with_the_change_and_outside_its_identity():
    mine = ["greeting"]
    change = ConfigChange(**_CONFIG, allowed=mine)
    mine.append("house_rules")                                # too late to widen it
    with pytest.raises(InvalidChange):
        dataclasses.replace(change, field="house_rules")
    assert dataclasses.replace(change, value="y").value == "y"
    other = ConfigChange(**_CONFIG, allowed=FIELDS)
    assert change == other and hash(change) == hash(other)
    assert "allowed" not in repr(change) and change.to_json() == _CONFIG
    assert ConfigChange.from_json(change.to_json(), allowed=FIELDS) == change


# ── what a store writes and reads back ───────────────────────────────────────────────────

async def test_every_part_of_a_record_reads_back_from_its_json():
    """The round trip a store adapter makes, through JSON text."""
    _, rec = await at_status(SERVED)
    doc = json.loads(json.dumps(ch.record_to_json(rec)))
    assert ChangeClassification.from_json(doc["classification"]) == rec.classification
    assert Summaries.from_json(doc["summaries"]) == rec.summaries
    assert tuple(ch.HistoryEntry.from_json(e) for e in doc["history"]) == rec.history
    assert ch.frozen_result(doc["result"]) == rec.result


async def test_canonical_bytes_are_deterministic_and_cover_the_history():
    _, a = await at_status(MERGED)
    assert ch.canonical_record_bytes(a) == ch.canonical_record_bytes(a)
    tampered = dataclasses.replace(
        a, history=a.history[:-1] + (dataclasses.replace(a.history[-1], by="someone"),))
    assert ch.canonical_record_bytes(tampered) != ch.canonical_record_bytes(a)
    assert b'"history":[' in ch.canonical_record_bytes(a)


def test_canonical_json_is_sorted_compact_utf8():
    assert ch.canonical_json({"b": 1, "a": ["ç", None]}) == '{"a":["ç",null],"b":1}'.encode()
    with pytest.raises(ValueError):
        ch.canonical_json(float("nan"))


async def test_the_stored_encoding_does_not_move():
    """The bytes of one invented record, pinned. A chain already written hashes this encoding: a
    change here breaks every one of them, so it is never a refactor."""
    log = InMemoryChangeLog(clock=Clock())
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="a ç text", request_id="r1",
                                         kind=CONFIG_KIND, config=CFG))
    for nxt in (AWAITING_DECISION, APPROVED, SERVED):
        rec = await log.transition("r1", nxt, **LEGAL_ARGS[(rec.status, nxt)])
    raw = ch.canonical_record_bytes(rec)
    assert raw.startswith(
        b'{"actor":"admin-marlow","classification":null,"config":{"field":"greeting",'
        b'"persona_id":"persona-a","tenant_id":"tenant-7","value":"hello"},'
        b'"created_at":"2026-01-01T12:00:01+00:00","decision":"approved","decision_comment":"go",'
        b'"history":[{"at":"2026-01-01T12:00:01+00:00","by":"admin-marlow","from":null,'
        b'"to":"queued"},')
    assert hashlib.sha256(raw).hexdigest() == "0f600caf4aac9a7c1de197336e57a69d445927444978bb8f737a0938af68ee8b"


# ── an error quotes nothing ──────────────────────────────────────────────────────────────

async def test_no_error_quotes_a_value():
    """Errors name statuses and field names. The request's text, a comment, a URL, a config value
    and a label are somebody's, and an error travels to a log and to a screen."""
    secret_text = "trellis-4417"
    said: "list[str]" = []

    async def refused(coro) -> None:
        with pytest.raises(ch.ChangeLogError) as ei:
            await coro
        said.append(repr(ei.value) + str(ei.value))

    log, rec = await at_status(RUNNING)
    await refused(log.create(ChangeRequest(actor=ADMIN, request_text=secret_text,
                                           request_id=secret_text + "\n")))
    await refused(log.create(ChangeRequest(actor=ADMIN, request_text=secret_text,
                                           kind=secret_text)))
    await refused(log.get(secret_text))
    await refused(log.transition(rec.request_id, secret_text, by="runner"))
    await refused(log.transition(rec.request_id, AWAITING_REVIEW, by="runner", pr_url=secret_text))
    await refused(log.transition(rec.request_id, FAILED, by="runner", result={"k": [secret_text]}))
    await refused(log.list(5, status=secret_text))
    log, rec = await at_status(AWAITING_DECISION)
    await refused(log.transition(rec.request_id, APPROVED, by=secret_text,
                                 decision_comment=secret_text))
    for bad in ({"field": secret_text}, {"tenant_id": "", "value": secret_text}):
        with pytest.raises(InvalidChange) as ei:
            ConfigChange(**{**_CONFIG, **bad}, allowed=FIELDS)
        said.append(repr(ei.value) + str(ei.value))
    assert len(said) == 10 and secret_text not in "\n".join(said)
