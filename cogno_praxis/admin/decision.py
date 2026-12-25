"""The administrator's decision on a change request: the keyword gate, then ONE chained transition.

:func:`decide` is the only path this package offers from a decision to the log. For a request
that :func:`.decision_keyword.requires_keyword` (LARGE — or not classified at all, fail-closed) it
asks three things, in this order, and stops at the first that does not hold:

1. **who asks** — ``by`` is the record's requester (:func:`.changes.require_requester`), else the
   lifecycle's own ``IllegalTransition``. Nothing about the keyword is read before it, so the
   answer to anybody else is one and the same, whatever they gave as the keyword;
2. **what the configured keyword allows** — none configured: nothing. A WEAK one (anything
   :func:`.decision_keyword.keyword_strength` does not call ``ok``: fewer than
   :data:`.decision_keyword.MIN_KEYWORD_CHARS` characters, only digits, one word…) can only
   ``refuse`` the request: refusing lowers the risk, approving and adjusting do not;
3. **the keyword** — :func:`.decision_keyword.check_decision_keyword` is ``ok``.

A refusal at 2 or 3 records NOTHING — no transition, no link, no field. Then the move goes through
a :class:`.chain.HashChainedChangeLog` (anything else is a ``TypeError``: an unchained decision is
not offered), so every accepted decision is sealed in the chain.

**The race it closes.** The keyword requirement is read off the record ``decide`` fetched, and
the record can move between that read and the transition: read SMALL in ``awaiting_review``,
then escalated to LARGE and moved to ``awaiting_decision`` by another writer — an approve sent
on the stale reading would land on a LARGE request without the keyword. So when the keyword is
NOT required, the move carries the SMALL classification it read (``classification=<that
one>``), and :func:`.changes.apply_transition` — the one lifecycle definition, run under the
store's own lock — refuses it if the record changed: ``classification`` is not writable out of
``awaiting_decision`` (``InvalidChange``), and a ``large`` cannot be lowered to ``small``
(``IllegalTransition``). The pinned classification is the same value the record already holds,
so on the honest path it changes nothing but leaves the seal saying it was checked.

**The keyword is not stored by the way.** A comment that carries it would be recorded, sealed and
shown back with the record, so it is refused (``InvalidChange``, quoting nothing) and nothing is
recorded. The check comes AFTER the keyword gate: a caller who has not given the keyword learns
only that it was refused, never whether the comment held it.

**One log line, and it carries a closed reason only**: ``event=decision_refused
reason=<mismatch|keyword_not_configured|missing>`` at WARNING — never the keyword, the value
provided, the request id or the request's text (``LOGGING.md``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from cogno_praxis.admin.chain import HashChainedChangeLog
from cogno_praxis.admin.changes import (DECISIONS, REFUSED, ChangeRecord, InvalidChange,
                                        require_requester)
from cogno_praxis.admin.decision_keyword import (KEYWORD_REASONS, NOT_CONFIGURED, OK, STRONG,
                                                 WEAK_PUNCTUATION, KeywordCheck,
                                                 carries_decision_keyword, check_decision_keyword,
                                                 keyword_strength, requires_keyword)

log = logging.getLogger(__name__)

NOT_REQUIRED = "not_required"

#: The closed alphabet of :attr:`DecisionOutcome.reason`: the keyword's own reasons, plus
#: ``not_required`` for a SMALL request.
DECISION_REASONS: "frozenset[str]" = KEYWORD_REASONS | {NOT_REQUIRED}


@dataclass(frozen=True)
class DecisionOutcome:
    """``recorded`` is True only when the transition happened; ``record`` is then the record
    after it, else ``None``. ``reason`` is from :data:`DECISION_REASONS`."""

    recorded: bool
    reason: str
    record: "Optional[ChangeRecord]" = None


def _keyword_gate(decision: str, keyword: Any, *, secret: "Optional[str]",
                  verified: bool) -> KeywordCheck:
    """What the configured keyword allows, then whether it was given. ``verified`` stands for the
    second and never for the first."""
    strength = keyword_strength(secret)
    unusable = strength in (NOT_CONFIGURED, WEAK_PUNCTUATION)
    if unusable or (strength != STRONG and decision != REFUSED):
        return KeywordCheck(ok=False, reason=NOT_CONFIGURED)
    if verified:
        return KeywordCheck(ok=True, reason=OK)
    return check_decision_keyword(keyword, secret=secret)


async def decide(change_log: HashChainedChangeLog, request_id: str, decision: str,
                 keyword: Any, *, by: str, secret: "Optional[str]",
                 comment: "Optional[str]" = None,
                 keyword_verified: bool = False) -> DecisionOutcome:
    """Record ``decision`` (``approved``/``refused``/``adjust_requested``) on ``request_id``.

    ``keyword`` is what the administrator gave and ``secret`` the configured one, with no default:
    a caller that has none says ``None`` and every large decision is refused. A weak one records a
    ``refused`` and nothing else; the reason is then ``keyword_not_configured`` too, and
    :func:`.decision_keyword.keyword_strength` says which. ``by`` must be the record's requester:
    anybody else is refused before the keyword is read.

    ``keyword_verified`` is for a host whose entry guard already found the keyword in the
    administrator's message (:func:`.decision_keyword.carries_decision_keyword`) and removed it
    before anything read the text, so it never reaches here: the guard's verdict, which only the
    server may set, stands for it. The literal ``True`` only — anything else checks ``keyword``.
    It stands for the keyword GIVEN, not for the one configured: ``secret`` is still required,
    and a missing or weak one allows no more than it does without it.

    A keyword refusal is an OUTCOME (``recorded=False``); a move the lifecycle refuses raises
    the lifecycle's own error (``IllegalTransition``/``InvalidChange``/``UnknownRequest``), and
    in both cases nothing is recorded."""
    if not isinstance(change_log, HashChainedChangeLog):
        raise TypeError("decide records through a HashChainedChangeLog")
    if decision not in DECISIONS:
        raise InvalidChange(f"decision must be one of {sorted(DECISIONS)}")

    current = await change_log.get(request_id)
    fields: "dict[str, Any]" = {}
    if comment is not None:
        fields["decision_comment"] = comment

    if requires_keyword(current.classification):
        require_requester(current, by)
        check = _keyword_gate(decision, keyword, secret=secret, verified=keyword_verified is True)
        if not check.ok:
            log.warning("stage=admin event=decision_refused reason=%s", check.reason)
            return DecisionOutcome(recorded=False, reason=check.reason)
        if carries_decision_keyword(comment, secret=secret):
            raise InvalidChange("the comment carries the decision keyword; nothing was recorded")
        reason = OK
    else:
        # The race guard: carry the SMALL classification that made the keyword unnecessary.
        fields["classification"] = current.classification
        reason = NOT_REQUIRED

    rec = await change_log.transition(request_id, decision, by=by, **fields)
    return DecisionOutcome(recorded=True, reason=reason, record=rec)


__all__ = ["DECISION_REASONS", "DecisionOutcome", "NOT_REQUIRED", "decide"]
