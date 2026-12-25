"""The administrator's decision (``cogno_praxis.admin.decision.decide``): the keyword gate for a
LARGE request, nothing recorded on a refusal, every accepted decision sealed in the chain, the
race between reading SMALL and the move, and the keyword leaving nowhere.

Every keyword here is invented.
"""

from __future__ import annotations

import ast
import dataclasses
import itertools
import logging
from pathlib import Path

import pytest

from cogno_praxis.admin import decision as dec
from cogno_praxis.admin.chain import HashChainedChangeLog, InMemoryChainStore, verify_chain
from cogno_praxis.admin.changes import (ADJUST_REQUESTED, APPROVED, AWAITING_DECISION,
                                        AWAITING_REVIEW, REFUSED, RUNNING, ChangeRequest,
                                        IllegalTransition, InMemoryChangeLog, InvalidChange,
                                        Summaries, UnknownRequest)
from cogno_praxis.admin.decision import DECISION_REASONS, decide
from cogno_praxis.admin.decision_keyword import MIN_KEYWORD_CHARS
from tests.unit._change_log import ADMIN, PR, TEXT, Clock, large, small, walk

FAKE = "kw-fake-harrow-7731"
WRONG = "kw-wrong-harrow-0042"


def chained() -> HashChainedChangeLog:
    return HashChainedChangeLog(InMemoryChangeLog(clock=Clock()), InMemoryChainStore())


async def in_review(log, rid: str, **fields):
    await log.create(ChangeRequest(actor=ADMIN, request_text=TEXT, request_id=rid))
    await log.transition(rid, RUNNING, by="runner")
    return await log.transition(rid, AWAITING_REVIEW, by="runner", pr_url=PR,
                                summaries=Summaries("h", "o", "d"), **fields)


async def large_waiting(rid: str = "req-l"):
    log = chained()
    await in_review(log, rid)
    await log.transition(rid, AWAITING_DECISION, by="review", classification=large())
    return log


async def snapshot(log, rid):
    return await log.get(rid), tuple(await log.chain.links())


# ── LARGE: the keyword decides ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("decision,comment", [(APPROVED, "go"), (REFUSED, None),
                                              (ADJUST_REQUESTED, "rename it")])
async def test_the_right_keyword_records_and_seals(decision, comment):
    log = await large_waiting()
    _, links0 = await snapshot(log, "req-l")
    out = await decide(log, "req-l", decision, FAKE, by=ADMIN, comment=comment, secret=FAKE)
    assert out.recorded and out.reason == "ok"
    assert out.record is not None and out.record.status == out.record.decision == decision
    assert out.record.decision_comment == (comment or "")
    links = await log.chain.links()
    assert len(links) == len(links0) + 1 and "decision" in links[-1].fields
    assert (await verify_chain(log)).ok


@pytest.mark.parametrize("decision", [APPROVED, REFUSED, ADJUST_REQUESTED])
@pytest.mark.parametrize("keyword,secret,reason", [
    (WRONG, FAKE, "mismatch"),
    (FAKE + " x", FAKE, "mismatch"),
    ("", FAKE, "missing"),
    (None, FAKE, "missing"),
    (FAKE, None, "keyword_not_configured"),
    (FAKE, "  ", "keyword_not_configured"),
    ("", "", "keyword_not_configured"),
])
async def test_a_refusal_records_nothing(decision, keyword, secret, reason):
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    out = await decide(log, "req-l", decision, keyword, by=ADMIN, comment="go", secret=secret)
    assert (out.recorded, out.reason, out.record) == (False, reason, None)
    assert await snapshot(log, "req-l") == before         # no move, no link, no field
    assert (await verify_chain(log)).ok


# ── what the configured keyword allows ───────────────────────────────────────────────────

#: Configured, and weak by its form (``keyword_strength``). Invented.
WEAK = {"one_character": "k", "short": "kw-harrow-77", "digits": "90210773118273645",
        "one_word": "harrowharrowplough", "low_entropy": "ab-ab-ab-ab-ab-ab-ab"}


@pytest.mark.parametrize("verified", [False, True])
@pytest.mark.parametrize("decision", [APPROVED, ADJUST_REQUESTED])
@pytest.mark.parametrize("weak", sorted(WEAK))
async def test_a_weak_keyword_approves_and_adjusts_nothing(weak, decision, verified):
    """Whatever was given, and whoever vouches that it was: the right word, a wrong one and none
    read the same."""
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    for keyword in (WEAK[weak], WRONG, None):
        out = await decide(log, "req-l", decision, keyword, by=ADMIN, comment="go",
                           secret=WEAK[weak], keyword_verified=verified)
        assert (out.recorded, out.reason, out.record) == (False, "keyword_not_configured", None)
    assert await snapshot(log, "req-l") == before


@pytest.mark.parametrize("weak", sorted(WEAK))
async def test_a_weak_keyword_can_still_refuse(weak):
    """Refusing only lowers the risk, so it goes through while the keyword is replaced — with it."""
    log = await large_waiting()
    out = await decide(log, "req-l", REFUSED, WRONG, by=ADMIN, secret=WEAK[weak])
    assert (out.recorded, out.reason) == (False, "mismatch")
    out = await decide(log, "req-l", REFUSED, WEAK[weak], by=ADMIN, secret=WEAK[weak])
    assert out.recorded and out.record.status == REFUSED
    assert (await verify_chain(log)).ok


@pytest.mark.parametrize("decision", [APPROVED, REFUSED, ADJUST_REQUESTED])
@pytest.mark.parametrize("secret", [None, "", " \n", 7, "?!.,;:?!.,;:?!.,;:", "\u200b\ufeff"],
                         ids=repr)
@pytest.mark.parametrize("keyword_verified", [False, True])
async def test_no_keyword_records_nothing_whoever_vouches(decision, secret, keyword_verified):
    """The entry guard's verdict stands for the keyword GIVEN. With none configured (absent, blank,
    only punctuation, only what no screen shows) there is nothing it could have found."""
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    out = await decide(log, "req-l", decision, secret, by=ADMIN, comment="go", secret=secret,
                       keyword_verified=keyword_verified)
    assert (out.recorded, out.reason) == (False, "keyword_not_configured")
    assert await snapshot(log, "req-l") == before


async def test_the_minimum_is_the_edge_of_the_door():
    """:data:`MIN_KEYWORD_CHARS` characters approve, one fewer does not."""
    at_the_minimum = "ab-cd-ef-gh-ij-k"
    assert len(at_the_minimum) == MIN_KEYWORD_CHARS
    for secret, recorded in ((at_the_minimum[:-1], False), (at_the_minimum[:-1] + "!", False),
                             (at_the_minimum, True)):
        log = await large_waiting()
        out = await decide(log, "req-l", APPROVED, secret, by=ADMIN, secret=secret)
        assert out.recorded is recorded, secret


async def test_the_secret_has_no_default():
    log = await large_waiting()
    with pytest.raises(TypeError, match="secret"):
        await decide(log, "req-l", APPROVED, FAKE, by=ADMIN)           # type: ignore[call-arg]


async def test_a_refusal_logs_the_closed_reason_only(caplog):
    caplog.set_level(logging.DEBUG)
    log = await large_waiting()
    await decide(log, "req-l", APPROVED, WRONG, by=ADMIN, secret=FAKE)
    assert [(r.levelno, r.getMessage()) for r in caplog.records if r.name == dec.__name__] == [
        (logging.WARNING, "stage=admin event=decision_refused reason=mismatch")]


async def test_an_unclassified_request_needs_the_keyword_too():
    """Fail-closed on the reading, and the lifecycle refuses the move even with the keyword."""
    log = chained()
    await in_review(log, "req-u")
    out = await decide(log, "req-u", APPROVED, None, by=ADMIN, secret=None)
    assert (out.recorded, out.reason) == (False, "keyword_not_configured")
    with pytest.raises(IllegalTransition):
        await decide(log, "req-u", APPROVED, FAKE, by=ADMIN, secret=FAKE)


async def test_a_config_request_needs_the_keyword():
    """It carries no classification, so it is never read as small."""
    log = chained()
    rec = await walk(log, AWAITING_DECISION, config=True)
    assert rec.classification is None
    out = await decide(log, rec.request_id, APPROVED, WRONG, by=ADMIN, secret=FAKE)
    assert (out.recorded, out.reason) == (False, "mismatch")
    out = await decide(log, rec.request_id, APPROVED, FAKE, by=ADMIN, secret=FAKE)
    assert out.recorded and out.record.status == APPROVED


# ── the entry guard's verdict ────────────────────────────────────────────────────────────

async def test_a_keyword_the_entry_guard_verified_stands_for_it():
    log = await large_waiting()
    out = await decide(log, "req-l", APPROVED, None, by=ADMIN, secret=FAKE, keyword_verified=True)
    assert out.recorded and out.reason == "ok"


@pytest.mark.parametrize("claim", ["true", "True", 1, [True], object()], ids=["str-true", "str-True", "int-1", "list-true", "object"])
async def test_only_the_literal_true_is_that_verdict(claim):
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    out = await decide(log, "req-l", APPROVED, None, by=ADMIN, secret=FAKE,
                       keyword_verified=claim)
    assert (out.recorded, out.reason) == (False, "missing")
    assert await snapshot(log, "req-l") == before


# ── SMALL: no keyword ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("keyword,secret", [(None, None), (WRONG, FAKE)])
async def test_a_small_decision_needs_no_keyword(keyword, secret):
    log = chained()
    await in_review(log, "req-s", classification=small())
    out = await decide(log, "req-s", APPROVED, keyword, by="review", secret=secret)
    assert (out.recorded, out.reason) == (True, "not_required")
    assert out.record is not None and out.record.status == APPROVED
    assert out.record.classification == small()           # pinned, unchanged
    assert "classification" in (await log.chain.links())[-1].fields
    assert (await verify_chain(log)).ok


# ── the race: read SMALL, escalated to LARGE before the move ─────────────────────────────

class EscalatesAfterRead(HashChainedChangeLog):
    """`get` reads the record, then — before returning that now-stale reading — another writer
    (the review) escalates it to LARGE and moves it to `awaiting_decision`, through the chain."""

    async def get(self, request_id):
        stale = await super().get(request_id)
        if stale.status == AWAITING_REVIEW:
            await super().transition(request_id, AWAITING_DECISION, by="review",
                                     classification=large())
        return stale


def racing() -> EscalatesAfterRead:
    return EscalatesAfterRead(InMemoryChangeLog(clock=Clock()), InMemoryChainStore())


async def test_the_race_read_small_escalated_to_large_is_refused():
    log = racing()
    await in_review(log, "req-r", classification=small())
    with pytest.raises(InvalidChange):
        await decide(log, "req-r", APPROVED, None, by=ADMIN, secret=None)
    rec = await HashChainedChangeLog.get(log, "req-r")
    assert rec.status == AWAITING_DECISION and rec.decision is None    # NOT approved
    assert rec.classification == large()
    assert (await verify_chain(log)).ok                    # the escalation sealed, nothing else


async def test_the_race_is_real_without_the_pin():
    """The broken world, as a twin: the SAME stale reading, and the move sent WITHOUT the pinned
    classification, approves a LARGE request with no keyword."""
    log = racing()
    await in_review(log, "req-r", classification=small())
    stale = await log.get("req-r")
    assert stale.classification == small()
    rec = await log.transition("req-r", APPROVED, by=ADMIN)
    assert rec.status == APPROVED and rec.classification == large()


async def test_escalated_in_place_is_refused_by_the_one_way_rule():
    """Read SMALL; the record is reclassified LARGE but still in `awaiting_review`: the pin would
    LOWER it, which the lifecycle refuses."""
    class ReclassifiesInPlace(HashChainedChangeLog):
        async def get(self, request_id):
            stale = await super().get(request_id)
            self.inner._rows[request_id] = dataclasses.replace(stale, classification=large())
            return stale

    log = ReclassifiesInPlace(InMemoryChangeLog(clock=Clock()), InMemoryChainStore())
    await in_review(log, "req-r", classification=small())
    links = await log.chain.links()
    with pytest.raises(IllegalTransition, match="lowered"):
        await decide(log, "req-r", APPROVED, None, by=ADMIN, secret=None)
    assert (await HashChainedChangeLog.get(log, "req-r")).status == AWAITING_REVIEW
    assert await log.chain.links() == links


# ── the edges ────────────────────────────────────────────────────────────────────────────

async def test_decide_refuses_an_unchained_log():
    with pytest.raises(TypeError, match="HashChainedChangeLog"):
        await decide(InMemoryChangeLog(clock=Clock()), "x", APPROVED, FAKE,   # type: ignore
                     by=ADMIN, secret=FAKE)


@pytest.mark.parametrize("bad", ["merged", "awaiting_decision", "", None, "APPROVED"])
async def test_only_a_decision_is_decided(bad):
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    with pytest.raises(InvalidChange, match="decision must be one of"):
        await decide(log, "req-l", bad, FAKE, by=ADMIN, secret=FAKE)
    assert await snapshot(log, "req-l") == before


async def test_the_keyword_does_not_make_somebody_else_the_requester():
    """WHO MAY DECIDE comes before the keyword, whether it is checked here or at the entry, and a
    wrong one is not told from the right one."""
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    for keyword, verified in itertools.product((FAKE, WRONG, None), (False, True)):
        with pytest.raises(IllegalTransition, match="requester"):
            await decide(log, "req-l", APPROVED, keyword, by="runner", secret=FAKE,
                         keyword_verified=verified)
    assert await snapshot(log, "req-l") == before


@pytest.mark.parametrize("by", ["runner", "review", ADMIN + "x", ADMIN.upper(), " " + ADMIN, "",
                                None], ids=repr)
@pytest.mark.parametrize("in_state", [AWAITING_DECISION, AWAITING_REVIEW])
async def test_who_is_not_the_requester_gets_one_answer(by, in_state, caplog):
    """Right, wrong, missing, vouched for, none configured, a weak one, the keyword in the comment:
    the same refusal, word for word, and no line in the log to tell them apart by."""
    caplog.set_level(1)
    log = await large_waiting()
    rid = "req-l"
    if in_state == AWAITING_REVIEW:                       # not classified: it needs the keyword too
        rid = (await in_review(log, "req-u")).request_id
    before = await snapshot(log, rid)
    answers = set()
    for keyword, secret in [(FAKE, FAKE), (WRONG, FAKE), ("", FAKE), (None, FAKE), (FAKE, None),
                            ("k", "k"), ("x", "k")]:
        for verified in (False, True):
            for comment in (None, "go", FAKE):
                with pytest.raises((IllegalTransition, InvalidChange)) as ei:
                    await decide(log, rid, APPROVED, keyword, by=by, secret=secret,
                                 comment=comment, keyword_verified=verified)
                answers.add((type(ei.value), str(ei.value)))
    assert len(answers) == 1, answers
    assert [r for r in caplog.records if r.name == dec.__name__] == []
    assert await snapshot(log, rid) == before


async def test_a_decision_is_taken_once_keyword_or_not():
    log = await large_waiting()
    await decide(log, "req-l", REFUSED, FAKE, by=ADMIN, secret=FAKE)
    after = await snapshot(log, "req-l")
    for again in (APPROVED, REFUSED):
        with pytest.raises(IllegalTransition):
            await decide(log, "req-l", again, FAKE, by=ADMIN, secret=FAKE)
    assert await snapshot(log, "req-l") == after


async def test_an_unknown_request_is_said_to_be_unknown():
    with pytest.raises(UnknownRequest):
        await decide(chained(), "nope", APPROVED, FAKE, by=ADMIN, secret=FAKE)


def test_the_reasons_are_closed():
    assert DECISION_REASONS == {"ok", "not_required", "mismatch", "keyword_not_configured",
                                "missing"}


# ── the keyword never leaves ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("written", [FAKE, FAKE.upper(), "kw-fake\u2014harrow-7731",
                                     "kw-fa\u200bke-harrow-7731", "kw-fa\ufe0fke-harrow-7731",
                                     "kw-fake\u034f-harrow-7731", "kw-\u3164fake-harrow-7731",
                                     "k\u20ddw-fake-harrow-7731", "kw-fake-harrow-77\x0031",
                                     "kw-fake-har\nrow-7731", "kw-fake-\r\nharrow-7731",
                                     "kw\u2212fake-harrow\ufe587731"])
@pytest.mark.parametrize("verified", [False, True])
async def test_a_comment_that_carries_the_keyword_is_refused_and_records_nothing(written, verified):
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    with pytest.raises(InvalidChange) as ei:
        await decide(log, "req-l", ADJUST_REQUESTED, FAKE, by=ADMIN, secret=FAKE,
                     comment=f"rename it ({written})", keyword_verified=verified)
    assert str(ei.value) == "the comment carries the decision keyword; nothing was recorded"
    assert await snapshot(log, "req-l") == before


async def test_a_comment_that_cannot_be_sealed_records_nothing():
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    with pytest.raises(InvalidChange, match="cannot be sealed"):
        await decide(log, "req-l", ADJUST_REQUESTED, FAKE, by=ADMIN, secret=FAKE,
                     comment="rename it \udce9")
    assert await snapshot(log, "req-l") == before
    assert (await verify_chain(log)).ok


async def test_a_comment_with_a_keyword_that_ends_in_punctuation_is_refused():
    secret = FAKE + "!"
    log = await large_waiting()
    before = await snapshot(log, "req-l")
    for written in (f"{secret} rename it", f"{FAKE}, rename it", f"rename it: {secret}"):
        with pytest.raises(InvalidChange, match="carries the decision keyword"):
            await decide(log, "req-l", ADJUST_REQUESTED, secret, by=ADMIN, secret=secret,
                         comment=written)
    assert await snapshot(log, "req-l") == before


async def test_the_comment_is_no_oracle():
    """A caller without the keyword puts a guess in the comment and reads the same refusal whether
    the guess was right or wrong."""
    log = await large_waiting()
    answers = [await decide(log, "req-l", APPROVED, WRONG, by=ADMIN, secret=FAKE, comment=guess)
               for guess in (FAKE, WRONG)]
    assert answers[0] == answers[1] and answers[0].reason == "mismatch"


async def test_a_comment_on_a_small_request_is_never_stored():
    """`awaiting_review` writes no comment, so the keyword cannot be stored by that way either."""
    log = chained()
    await in_review(log, "req-s", classification=small())
    before = await snapshot(log, "req-s")
    with pytest.raises(InvalidChange, match="may not write") as ei:
        await decide(log, "req-s", APPROVED, None, by="review", secret=FAKE, comment=FAKE)
    assert FAKE not in str(ei.value) and await snapshot(log, "req-s") == before


async def test_the_keyword_appears_in_no_log_exception_record_or_repr(caplog, capsys):
    caplog.set_level(1)
    blobs: "list[str]" = []
    log = await large_waiting()
    for keyword, secret in [(WRONG, FAKE), (FAKE, None), ("", FAKE), (FAKE, FAKE)]:
        out = await decide(log, "req-l", APPROVED, keyword, by=ADMIN, comment="go", secret=secret)
        blobs += [repr(out), str(out)]
    for keyword, by, decision, comment in [(FAKE, "runner", REFUSED, None),
                                           (WRONG, ADMIN, "bogus", None),
                                           (FAKE, ADMIN, APPROVED, FAKE),
                                           (FAKE, ADMIN, APPROVED, None)]:  # already decided
        with pytest.raises(Exception) as ei:
            await decide(log, "req-l", decision, keyword, by=by, comment=comment, secret=FAKE)
        blobs += [repr(ei.value), str(ei.value), "".join(map(str, ei.value.args))]
        assert ei.value.__cause__ is None and ei.value.__context__ is None
    blobs += [repr(await log.get("req-l")), repr(await log.chain.links())]
    out_err = capsys.readouterr()
    blobs += [caplog.text, out_err.out, out_err.err]
    blob = "\n".join(blobs)
    assert "event=decision_refused" in caplog.text         # the logs WERE captured
    assert FAKE not in blob and WRONG not in blob


# ── the two halves of the package do not touch ───────────────────────────────────────────

def test_the_read_only_server_does_not_reach_the_decision_machinery():
    """The tools a model calls stay two reads: neither module of the server imports the record,
    the keyword, the chain or the decision."""
    machinery = {f"cogno_praxis.admin.{m}" for m in ("changes", "decision_keyword", "chain", "decision")}
    package = Path(dec.__file__).parent
    assert all((package / f"{m.rsplit('.', 1)[1]}.py").is_file() for m in machinery)
    for name in ("server.py", "service.py"):
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
            a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert "cogno_praxis.admin.service" in imported or name == "service.py"
        assert not imported & machinery, name
