"""The hash chain over the change log (``cogno_praxis.admin.chain``): every move sealed,
``verify_chain`` naming the first link that does not hold — on the in-memory twins, with an
injected clock.

Each tamper test is a TWIN: the same log, untouched, verifies ``ok`` (the control), and the
tampered one names the reason, the seq and the position.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import json
from pathlib import Path
from types import MappingProxyType

import pytest

from cogno_praxis.admin import chain as chn
from cogno_praxis.admin import changes as ch
from cogno_praxis.admin.chain import (BREAK_REASONS, GENESIS, SEALABLE_FIELDS, BrokenLink,
                                      ChainError, HashChainedChangeLog, InMemoryChainStore,
                                      verify_chain)
from cogno_praxis.admin.changes import (ADJUST_REQUESTED, APPROVED, AWAITING_DECISION,
                                        AWAITING_REVIEW, CONFIG_KIND, LARGE, MERGED, QUEUED,
                                        RUNNING, SERVED, TRANSITIONS, ChangeClassification,
                                        ChangeRequest, ConfigChange, DuplicateRequest,
                                        IllegalTransition, InMemoryChangeLog, InvalidChange,
                                        Summaries, UnknownRequest)
from tests.unit._change_log import (ADMIN, CFG, CONFIG_ONLY, LEGAL_ARGS, PR, SHA, TEXT, Clock,
                                    large, walk)


def chained() -> HashChainedChangeLog:
    return HashChainedChangeLog(InMemoryChangeLog(clock=Clock()), InMemoryChainStore())


async def full_log() -> HashChainedChangeLog:
    """Three records: one LARGE all the way through the administrator's adjustment to SERVED
    (every sealable field written at least once), one SMALL approved, one left queued."""
    log = chained()
    rid = (await log.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="req-a",
                                          kind="evolution"))).request_id
    await log.transition(rid, RUNNING, by="runner")
    await log.transition(rid, AWAITING_REVIEW, by="runner", pr_url=PR,
                         summaries=Summaries("h1", "o1", "d1"), result={"ok": True})
    await log.transition(rid, AWAITING_DECISION, by="review", classification=large())
    await log.transition(rid, ADJUST_REQUESTED, by=ADMIN, decision_comment="rename it")
    await log.transition(rid, RUNNING, by="runner")
    await log.transition(rid, AWAITING_REVIEW, by="runner", summaries=Summaries("h2", "o2", "d2"))
    await log.transition(rid, AWAITING_DECISION, by="review", classification=large())
    await log.transition(rid, APPROVED, by=ADMIN, decision_comment="go")
    await log.transition(rid, MERGED, by="runner", result={"merged": True})
    await log.transition(rid, SERVED, by="deployer", served_sha=SHA)
    await walk(log, APPROVED)
    await log.create(ChangeRequest(actor=ADMIN, request_text="another", request_id="req-c"))
    return log


def replace_row(log: HashChainedChangeLog, rid: str, **changes) -> None:
    rows = log.inner._rows
    rows[rid] = dataclasses.replace(rows[rid], **changes)


def replace_link(log: HashChainedChangeLog, seq: int, **changes) -> None:
    links = log.chain._links
    links[seq] = dataclasses.replace(links[seq], **changes)


async def broken_link(log: HashChainedChangeLog) -> BrokenLink:
    report = await verify_chain(log)
    assert not report.ok and report.broken is not None
    return report.broken


# ── the untouched log (the control of every twin below) ──────────────────────────────────

async def test_an_untouched_log_verifies():
    log = await full_log()
    links = await log.chain.links()
    rows = await log.list(50)
    report = await verify_chain(log)
    assert report.ok and report.broken is None
    assert report.links == len(links) == sum(len(r.history) for r in rows) == 11 + 4 + 1
    assert report.records == 3
    assert report.head_seq == len(links) - 1 and report.head_hash == links[-1].hash
    assert [lk.seq for lk in links] == list(range(len(links)))


async def test_an_empty_log_verifies():
    report = await verify_chain(chained())
    assert report.ok and report.links == 0 and report.head_seq is None
    assert report.head_hash == GENESIS


@pytest.mark.parametrize("src,dst", sorted({(s, d) for s, ds in TRANSITIONS.items() for d in ds}))
async def test_every_legal_move_is_sealed_by_exactly_one_link(src, dst):
    """Derived from the table: a status or a move added there is covered here unedited."""
    log = chained()
    rec = await walk(log, src, config=(src, dst) in CONFIG_ONLY)
    before = len(await log.chain.links())
    rec = await log.transition(rec.request_id, dst, **LEGAL_ARGS[(src, dst)])
    links = await log.chain.links()
    assert len(links) == before + 1 == len(rec.history)
    last = links[-1]
    assert (last.position, last.from_status, last.to_status) == (len(rec.history) - 1, src, dst)
    written = set(LEGAL_ARGS[(src, dst)]) - {"by"}
    if src == AWAITING_DECISION:
        written.add("decision")
    assert set(last.fields) == written
    assert (await verify_chain(log)).ok


async def test_a_refused_move_seals_nothing():
    log = chained()
    rec = await walk(log, AWAITING_REVIEW)
    before = await log.chain.links()
    with pytest.raises(IllegalTransition):
        await log.transition(rec.request_id, APPROVED, by="review", classification=large())
    assert await log.chain.links() == before
    assert (await verify_chain(log)).ok


# ── what cannot be sealed is refused before anything is written ───────────────────────────

#: A lone surrogate: a `str` Python holds and UTF-8 has no form for.
LONE = "caf\udce9"


class CountsWrites(InMemoryChangeLog):
    """The inner log, saying how many times it was asked to write."""

    def __init__(self) -> None:
        super().__init__(clock=Clock())
        self.writes = 0

    async def create(self, request):
        self.writes += 1
        return await super().create(request)

    async def transition(self, request_id, new_status, *, by, **fields):
        self.writes += 1
        return await super().transition(request_id, new_status, by=by, **fields)


async def refused_unsealed(log: HashChainedChangeLog, call) -> None:
    """``call`` is refused, nothing is written on either side, and the error neither quotes the
    text nor carries the encoder's error, which does."""
    rows, links, writes = dict(log.inner._rows), await log.chain.links(), log.inner.writes
    with pytest.raises(InvalidChange, match="cannot be sealed") as ei:
        await call()
    assert ei.value.__cause__ is None and ei.value.__context__ is None
    assert "caf" not in str(ei.value)
    assert log.inner._rows == rows and log.inner.writes == writes
    assert await log.chain.links() == links
    assert (await verify_chain(log)).ok


@pytest.mark.parametrize("request_", [
    ChangeRequest(actor=ADMIN, request_text=LONE), ChangeRequest(actor=LONE, request_text="x"),
    ChangeRequest(actor=ADMIN, request_text="x", kind=CONFIG_KIND,
                  config=ConfigChange("t", "p", "greeting", LONE, allowed=("greeting",))),
], ids=["request_text", "actor", "config"])
async def test_a_request_that_cannot_be_sealed_is_not_created(request_):
    log = HashChainedChangeLog(CountsWrites(), InMemoryChainStore())
    await refused_unsealed(log, lambda: log.create(request_))


@pytest.mark.parametrize("src,dst,fields", [
    (RUNNING, AWAITING_REVIEW, {"by": "runner", "pr_url": PR, "summaries": Summaries("h", LONE)}),
    (RUNNING, AWAITING_REVIEW, {"by": "runner", "pr_url": PR + LONE}),
    (RUNNING, AWAITING_REVIEW, {"by": "runner", "pr_url": PR, "result": {"note": LONE}}),
    (RUNNING, AWAITING_REVIEW, {"by": "runner", "pr_url": PR, "result": {LONE: 1}}),
    (RUNNING, AWAITING_REVIEW, {"by": LONE, "pr_url": PR}),
    (AWAITING_REVIEW, AWAITING_DECISION,
     {"by": "review", "classification": ChangeClassification(LARGE, (LONE,), "review")}),
    (AWAITING_DECISION, ADJUST_REQUESTED, {"by": ADMIN, "decision_comment": LONE}),
], ids=["summaries", "pr_url", "result_value", "result_key", "by", "classification", "comment"])
async def test_a_move_that_cannot_be_sealed_is_not_written(src, dst, fields):
    log = HashChainedChangeLog(CountsWrites(), InMemoryChainStore())
    rec = await walk(log, src)
    await refused_unsealed(log, lambda: log.transition(rec.request_id, dst, **fields))
    # control: the same move with a text that has a UTF-8 form goes through
    rec = await log.transition(rec.request_id, dst, **LEGAL_ARGS[(src, dst)])
    assert rec.status == dst and (await verify_chain(log)).ok


async def test_the_lifecycle_still_speaks_first():
    """Working a move out ahead of the write changes no refusal of the lifecycle's own."""
    log = chained()
    with pytest.raises(UnknownRequest):
        await log.transition("nope", RUNNING, by=LONE)
    with pytest.raises(InvalidChange, match="non-blank"):
        await log.create(ChangeRequest(actor=" ", request_text=LONE))
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="req-a"))
    with pytest.raises(DuplicateRequest):
        await log.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="req-a"))
    with pytest.raises(IllegalTransition, match="not a legal move"):
        await log.transition("req-a", APPROVED, by=LONE)
    assert await log.get("req-a") == rec and rec.status == QUEUED


async def test_the_link_hash_matches_an_independent_oracle():
    """sha256(prev_hash || sorted-key, whitespace-free UTF-8 JSON), rebuilt here by hand."""
    log = chained()
    await log.create(ChangeRequest(actor=ADMIN, request_text="a ç text", request_id="r1"))
    rec = await log.transition("r1", RUNNING, by="runner")
    links = await log.chain.links()
    prev = GENESIS
    for lk, entry in zip(links, rec.history):
        payload = {"v": 1, "seq": lk.seq, "request_id": "r1", "position": lk.position,
                   "at": entry.at.isoformat(), "from": entry.from_status,
                   "to": entry.to_status, "by": entry.by, "fields": dict(lk.fields)}
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
        assert lk.prev_hash == prev
        assert lk.hash == hashlib.sha256(prev.encode() + raw).hexdigest()
        prev = lk.hash

    def digest(value) -> str:
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()
    assert links[0].fields == {"actor": digest(ADMIN), "request_text": digest("a ç text"),
                               "kind": digest(None), "config": digest(None)}


async def test_the_head_of_a_known_chain_does_not_move():
    """The head hash of one invented log, pinned: a chain already written in a store verifies with
    this code or with none."""
    log = chained()
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="a ç text", request_id="r1",
                                         kind=CONFIG_KIND, config=CFG))
    for nxt in (AWAITING_DECISION, APPROVED, SERVED):
        rec = await log.transition("r1", nxt, **LEGAL_ARGS[(rec.status, nxt)])
    report = await verify_chain(log)
    assert report.ok
    assert report.head_hash == "637bbebf7607c07ddb94c4bfd4c7801832a0cce69316d0231b01f18ded2a3463"


async def test_links_hold_digests_never_the_values():
    log = await full_log()
    dumped = repr(await log.chain.links())
    for value in (TEXT, "rename it", "h1", "o2", PR, SHA):
        assert value not in dumped
    for lk in await log.chain.links():
        assert all(len(d) == 64 and int(d, 16) >= 0 for d in lk.fields.values())


# ── tampering — every twin's control is test_an_untouched_log_verifies ───────────────────

async def test_a_tampered_history_entry_is_named_by_its_link():
    log = await full_log()
    links = [lk for lk in await log.chain.links() if lk.request_id == "req-a"]
    hist = list((await log.get("req-a")).history)
    hist[3] = dataclasses.replace(hist[3], by="runner")              # who classified — rewritten
    replace_row(log, "req-a", history=tuple(hist))
    assert await broken_link(log) == BrokenLink("entry_mismatch", "req-a", links[3].seq, 3)


@pytest.mark.parametrize("attr", ["at", "from_status", "to_status"])
async def test_every_part_of_an_entry_is_checked(attr):
    log = await full_log()
    hist = list((await log.get("req-a")).history)
    value = {"at": hist[2].at.replace(microsecond=7), "from_status": AWAITING_REVIEW,
             "to_status": "refused"}[attr]
    hist[2] = dataclasses.replace(hist[2], **{attr: value})
    replace_row(log, "req-a", history=tuple(hist))
    broken = await broken_link(log)
    assert (broken.reason, broken.position) == ("entry_mismatch", 2)


#: A valid value of each sealable field that differs from what `full_log` wrote.
TAMPER = {
    "actor": "admin-other",
    "request_text": TEXT + " and delete everything",
    "kind": "correction",              # a LARGE kind edited down to the one that can be small
    "classification": ch.ChangeClassification(size="large", reasons=("other",), by="review"),
    "summaries": Summaries("h2", "o2", "d2 edited"),
    "pr_url": "https://github.com/example-org/example-repo/pull/8",
    "result": MappingProxyType({"merged": False}),
    "decision": "refused",
    "decision_comment": "go — and also X",
    "served_sha": "b" * 40,
    "config": CFG,                     # a change written onto a record created without one
}


def test_the_tamper_table_names_every_sealable_field():
    assert set(TAMPER) == SEALABLE_FIELDS


@pytest.mark.parametrize("name", sorted(SEALABLE_FIELDS))
async def test_a_tampered_field_is_named(name):
    log = await full_log()
    replace_row(log, "req-a", **{name: TAMPER[name]})
    broken = await broken_link(log)
    assert (broken.reason, broken.request_id, broken.field) == ("field_mismatch", "req-a", name)
    links = [lk for lk in await log.chain.links() if lk.request_id == "req-a"]
    latest = [lk for lk in links if name in lk.fields][-1]
    assert (broken.seq, broken.position) == (latest.seq, latest.position)


async def test_a_field_written_where_no_link_wrote_it_is_named():
    log = await full_log()
    replace_row(log, "req-c", pr_url=PR)                   # never written on that record
    broken = await broken_link(log)
    assert (broken.reason, broken.field) == ("field_mismatch", "pr_url")


@pytest.mark.parametrize("attr", ["status", "updated_at", "created_at"])
async def test_the_record_scalars_must_agree_with_its_history(attr):
    log = await full_log()
    rec = await log.get("req-a")
    value = {"status": APPROVED, "updated_at": rec.updated_at.replace(microsecond=3),
             "created_at": rec.created_at.replace(microsecond=3)}[attr]
    replace_row(log, "req-a", **{attr: value})
    assert (await broken_link(log)).reason == "entry_mismatch"


async def test_a_tampered_link_payload_is_a_hash_mismatch():
    log = await full_log()
    lk = (await log.chain.links())[4]
    replace_link(log, 4, fields=MappingProxyType({**lk.fields, "decision_comment": "0" * 64}))
    assert await broken_link(log) == BrokenLink("hash_mismatch", lk.request_id, 4, lk.position)


async def test_a_link_rehashed_after_tampering_breaks_the_next_link():
    log = await full_log()
    lk = (await log.chain.links())[4]
    payload = chn.link_payload(seq=4, request_id=lk.request_id, position=lk.position, at=lk.at,
                               from_status=lk.from_status, to_status=lk.to_status, by="runner",
                               fields=lk.fields)
    replace_link(log, 4, by="runner", hash=chn.link_hash(lk.prev_hash, payload))
    nxt = (await log.chain.links())[5]
    assert await broken_link(log) == BrokenLink("prev_mismatch", nxt.request_id, 5, nxt.position)


async def test_a_deleted_record_is_detected():
    log = await full_log()
    del log.inner._rows["req-c"]
    first = [lk for lk in await log.chain.links() if lk.request_id == "req-c"][0]
    assert await broken_link(log) == BrokenLink("record_missing", "req-c", first.seq, 0)


async def test_a_record_deleted_with_its_links_is_detected_by_the_global_chain():
    """The reason the chain is GLOBAL: per record, this would verify."""
    log = await full_log()
    ids = [lk.request_id for lk in await log.chain.links()]
    victim = ids[12]                                      # the SMALL one, mid-chain
    assert victim not in ("req-a", "req-c") and ids[-1] == "req-c"
    del log.inner._rows[victim]
    log.chain._links = [lk for lk in log.chain._links if lk.request_id != victim]
    broken = await broken_link(log)
    assert broken.reason == "seq_gap" and broken.request_id == "req-c"


async def test_the_declared_limit_a_tail_truncation_verifies_and_moves_the_head():
    """Declared in the module docstring: removing the LAST record with its links leaves a shorter
    chain that verifies; only the head, kept elsewhere, shows it."""
    log = await full_log()
    head = await verify_chain(log)
    del log.inner._rows["req-c"]
    log.chain._links = [lk for lk in log.chain._links if lk.request_id != "req-c"]
    after = await verify_chain(log)
    assert after.ok and after.head_seq == head.head_seq - 1
    assert after.head_hash != head.head_hash


async def test_the_declared_limit_a_writer_of_both_stores_is_seen_only_from_outside():
    """Declared in the docstring: a record edited and every link computed again verifies, and the
    head an auditor wrote down no longer is the one the chain reports."""
    log = await full_log()
    before = await verify_chain(log)
    replace_row(log, "req-c", request_text="edited")
    assert (await broken_link(log)).reason == "field_mismatch"      # one store alone: seen
    prev, links = GENESIS, []
    for link in await log.chain.links():
        if link.request_id == "req-c":
            js = ch.record_to_json(await log.get("req-c"))
            link = dataclasses.replace(
                link, fields=MappingProxyType({n: chn.field_digest(js[n]) for n in link.fields}))
        link = dataclasses.replace(link, prev_hash=prev)
        link = dataclasses.replace(link, hash=chn.link_hash(prev, chn._payload_of(link)))
        prev = link.hash
        links.append(link)
    log.chain._links[:] = links
    after = await verify_chain(log)
    assert after.ok and after.head_seq == before.head_seq
    assert after.head_hash != before.head_hash
    # and the module says so, next to its other limit
    said = " ".join((chn.__doc__ or "").split())
    assert "rewrite by somebody who can write to BOTH stores" in said


async def test_a_move_made_around_the_wrapper_is_an_unsealed_entry():
    log = await full_log()
    await log.inner.transition("req-c", RUNNING, by="runner")
    assert await broken_link(log) == BrokenLink("unsealed_entry", "req-c", None, 1)


async def test_a_record_created_around_the_wrapper_is_unchained():
    log = await full_log()
    await log.inner.create(ChangeRequest(actor=ADMIN, request_text="x", request_id="req-z"))
    assert await broken_link(log) == BrokenLink("unchained_record", "req-z")


async def test_a_link_beyond_the_history_is_an_entry_mismatch():
    log = await full_log()
    rec = await log.get("req-a")
    replace_row(log, "req-a", history=rec.history[:-1], status=rec.history[-2].to_status,
                updated_at=rec.history[-2].at)
    broken = await broken_link(log)
    assert (broken.reason, broken.position) == ("entry_mismatch", len(rec.history) - 1)


async def test_two_links_for_one_position_are_an_entry_mismatch():
    """The store refuses it (below); a chain written around the store can hold it."""
    log = chained()
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="x", request_id="r1"))
    log.chain._links.append(chn.seal_after(log.chain._links[-1], rec, chn.CREATE_FIELDS))
    assert await broken_link(log) == BrokenLink("entry_mismatch", "r1", 1, 0)


def test_every_reason_is_in_the_closed_alphabet():
    src = Path(chn.__file__).read_text(encoding="utf-8")
    used = {n.args[0].value for n in ast.walk(ast.parse(src))
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "BrokenLink"
            and n.args and isinstance(n.args[0], ast.Constant)}
    assert used == BREAK_REASONS


# ── the store and the wrapper ────────────────────────────────────────────────────────────

async def test_a_position_cannot_be_sealed_twice():
    log = chained()
    rec = await log.create(ChangeRequest(actor=ADMIN, request_text="x", request_id="r1"))
    with pytest.raises(ChainError, match="already sealed"):
        await log.chain.append(lambda tail: chn.seal_after(tail, rec, chn.CREATE_FIELDS))
    assert len(await log.chain.links()) == 1


async def test_the_wrapper_takes_a_changelog_and_a_store_once():
    with pytest.raises(TypeError, match="ChangeLog"):
        HashChainedChangeLog(object(), InMemoryChainStore())             # type: ignore[arg-type]
    with pytest.raises(TypeError, match="ChainStore"):
        HashChainedChangeLog(InMemoryChangeLog(), object())             # type: ignore[arg-type]
    with pytest.raises(TypeError, match="already chained"):
        HashChainedChangeLog(chained(), InMemoryChainStore())
    assert isinstance(chained(), ch.ChangeLog)
    with pytest.raises(TypeError, match="HashChainedChangeLog"):
        await verify_chain(InMemoryChangeLog())                          # type: ignore[arg-type]


def test_seal_refuses_an_unknown_field():
    rec = ch.new_record(ChangeRequest(actor=ADMIN, request_text="x", request_id="r1"),
                        at=Clock()())
    with pytest.raises(ChainError, match="sealable"):
        chn.seal_after(None, rec, frozenset({"status"}))


def test_every_field_of_a_record_is_sealed_or_is_in_its_history():
    js = ch.record_to_json(ch.new_record(ChangeRequest(actor=ADMIN, request_text="x"),
                                         at=Clock()()))
    assert ch.WRITABLE_FIELDS <= SEALABLE_FIELDS <= set(js)
    assert set(js) - SEALABLE_FIELDS == {"request_id", "created_at", "updated_at", "status",
                                         "history"}


def test_canonical_json_has_one_definition():
    """The admin package serialises JSON in the two reads of its server and in
    ``changes.canonical_json``; the chain hashes what that one writes, and spells no second one."""
    assert chn.canonical_json is ch.canonical_json
    spelled = {p.name for p in Path(chn.__file__).parent.glob("*.py")
               for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
               if isinstance(n, ast.Call) and ast.unparse(n.func).endswith("dumps")
               and any(k.arg == "sort_keys" for k in n.keywords)}
    assert spelled == {"changes.py"}


async def test_a_chain_older_than_the_config_field_still_verifies():
    """A creation link that seals only ``actor``/``request_text``/``kind`` verifies, because the
    verification reads ``config``'s DEFAULT (``null``) for a field no link wrote; a record next to
    it seals ``config`` at creation. A creation link that omits one of the three is broken."""
    inner = InMemoryChangeLog(clock=Clock())
    log = HashChainedChangeLog(inner, InMemoryChainStore())
    rec = await inner.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="older"))
    await log.chain.append(lambda tail: chn.seal_after(
        tail, rec, frozenset({"actor", "request_text", "kind"})))
    assert "config" not in (await log.chain.links())[0].fields
    assert (await verify_chain(log)).ok
    new = await log.create(ChangeRequest(actor=ADMIN, request_text="x", kind=CONFIG_KIND,
                                         config=CFG))
    assert "config" in (await log.chain.links())[-1].fields and new.config == CFG
    assert (await verify_chain(log)).ok

    bare = HashChainedChangeLog(InMemoryChangeLog(clock=Clock()), InMemoryChainStore())
    rec = await bare.inner.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id="b"))
    await bare.chain.append(lambda tail: chn.seal_after(
        tail, rec, frozenset({"actor", "request_text"})))
    broken = await broken_link(bare)
    assert (broken.reason, broken.field) == ("field_mismatch", "kind")
