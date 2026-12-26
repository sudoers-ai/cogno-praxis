"""The reader of an exam's OPEN answers, which asks a model.

A question answered in a person's own words has criteria (:mod:`cogno_praxis.league.exam_document`). One call
for each answer carries the question, its criteria and what the person wrote, and what comes back is a yes or
a no to EACH of them. No score goes in or comes out: that is :func:`cogno_praxis.league.exam.grade`, over what
is returned here::

    from cogno_praxis.league.exam import grade
    from cogno_praxis.league.grader import Grader

    grader = Grader(backend_for=backend_for, compose_for=compose_for, fence=fence,
                    strip_reasoning=strip_reasoning, timeout_s=45.0, on_usage=None)
    read = await grader.read(scope="scope-1", sheet=sheet, exam=exam)
    sheet = grade(sheet, config, read.verdicts, read.criteria, now)

* **It fails closed.** Only one JSON boolean for each criterion, in order, in a reply that is nothing else,
  is a reading. A crooked reply, one that quotes a verdict, a criterion too many or too few, a time that ran out, a model that is down or a prompt that cannot be composed
  is ``None`` for that answer, and ``grade`` then leaves the attempt without a grade: no 0, and no pass.
* **The answers are received and never kept.** The criteria come with the ``exam`` of each call and go to one
  place, the function that composes the prompt of this reader. They are in no result, ``repr``, error or
  event. A letter is not even asked for: a question with options is graded where it is answered, with no
  model.
* **What the person wrote is data.** It reaches the prompt inside a fence it cannot close, and the prompt is
  refused when anything OUTSIDE the fence depends on it (:func:`read_one`).

The words of the prompt are the application's, and so are the fence, the model and the ledger of what it
costs. Whether the spend is allowed is asked before this.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Protocol

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.exam import ExamSheet, to_grade
from cogno_praxis.league.exam_document import ExamDocument
from cogno_praxis.league.ports import Events

__all__ = [
    "NO_CRITERIA", "NO_PROMPT", "NO_MODEL", "TIMED_OUT", "CALL_FAILED", "BAD_REPLY", "UNREAD_REASONS",
    "Backend", "OpenAnswer", "ComposePrompt", "AnswerReading", "Reading", "Grader",
    "read_reply", "read_one",
]

# ── why an answer has no reading ─────────────────────────────────────────────────────────────────────
NO_CRITERIA = "no_criteria"     #: the question left the document, or has no criteria
NO_PROMPT = "no_prompt"         #: the prompt could not be composed, or let the answer out of its fence
NO_MODEL = "no_model"           #: the company has no model for this
TIMED_OUT = "timeout"
CALL_FAILED = "call_failed"
BAD_REPLY = "bad_reply"         #: the model answered, and it is not one boolean for each criterion
UNREAD_REASONS = (NO_CRITERIA, NO_PROMPT, NO_MODEL, TIMED_OUT, CALL_FAILED, BAD_REPLY)


class Backend(Protocol):
    """A model, as :class:`Grader` calls it. Its ``model``, when it has one, is the name the spend is filed
    under."""

    async def generate(self, system: str, prompt: str, /) -> "tuple[str, Optional[int], Optional[int]]":
        """The reply, and the tokens that went in and out (``None``: nobody counted them)."""


@dataclass(frozen=True)
class OpenAnswer:
    """One open answer and what it is read against. ``spoken`` says it came as audio. It has the criteria, so
    it goes to whoever composes the prompt of the reader and to nobody else; its ``repr`` shows neither them,
    nor the question, nor the answer."""

    id: str
    question: str = field(repr=False)
    criteria: "tuple[str, ...]" = field(repr=False)
    text: str = field(repr=False)
    spoken: bool = False


#: ``compose_prompt(answer, fenced)`` gives the ``(system, prompt)`` of one call. The ``text`` of this
#: ``answer`` is empty: what the person wrote is ``fenced``, to be put in ``prompt`` once and as it is.
ComposePrompt = Callable[[OpenAnswer, str], tuple[str, str]]


# ── the prompt ───────────────────────────────────────────────────────────────────────────────────────
#: Two answers nobody gave. With the real one they say whether the rest of a prompt depends on the answer.
_PROBES = ("?", "!")


def _fenced(text: str, fence: "Callable[[str], str]") -> str:
    """``text`` inside its fence. ``ValueError`` when either mark of the fence is also in the text, in
    capitals or not, or changes with it: the text could then close the fence itself."""
    block, marks = fence(text), set()
    for one in (block, *map(fence, _PROBES)):
        first, _, rest = one.partition("\n")
        marks.add((first.casefold(), rest.rpartition("\n")[2].casefold()))
    if len(marks) != 1 or any(not mark.strip() or block.casefold().count(mark) != 1 for mark in marks.pop()):
        raise ValueError("the fence can be closed from inside")
    return block


def _outside(composed: "tuple[str, str]", block: str) -> "tuple[str, str, str]":
    """All of a prompt but the block, which has to be in it once and not in the system."""
    system, prompt = composed
    if block in system or prompt.count(block) != 1:
        raise ValueError("the answer is in the prompt once, and in its fence")
    before, _, after = prompt.partition(block)
    return system, before, after


def _compose(answer: OpenAnswer, compose_prompt: ComposePrompt,
             fence: "Callable[[str], str]") -> "tuple[str, str]":
    """The prompt of one answer. It raises when the fence does not hold, and when what is outside the fence is
    not the same for another answer, so nothing a person writes can pass for a question, a criterion or an
    instruction."""
    asked = replace(answer, text="")
    block = _fenced(answer.text, fence)
    system, prompt = compose_prompt(asked, block)
    around = {_outside((system, prompt), block)}
    for probe in _PROBES:
        other = fence(probe)
        around.add(_outside(compose_prompt(asked, other), other))
    if len(around) != 1:
        raise ValueError("the prompt changes with the answer")
    return system, prompt


# ── the reply ────────────────────────────────────────────────────────────────────────────────────────

#: A reply that is one code block and nothing else.
_BLOCK = re.compile(r"```(?:json)?(.*)```", re.DOTALL | re.IGNORECASE)


def _once(pairs: "list[tuple[str, Any]]") -> "dict[str, Any]":
    """A key written twice is not a verdict: ``json`` would keep the last one in silence."""
    read = dict(pairs)
    if len(read) != len(pairs):
        raise ValueError("a key is repeated")
    return read


def read_reply(raw: object, expected: int, *,
               strip_reasoning: "Callable[[str], str]") -> "Optional[tuple[bool, ...]]":
    """One boolean for each criterion, or ``None`` when the reply is anything else. The reply is
    ``{"criteria": [{"n": 1, "met": true}, ...]}`` and nothing else, alone or alone in one code block, with
    exactly ``expected`` entries numbered from 1 in order. An object with a word beside it is no verdict: a
    model that refuses an answer quotes it, and the member can have written the object there. Only a JSON
    boolean is a verdict: ``"true"`` and 1 are not. ``strip_reasoning`` takes out what a model thinks aloud
    before it answers. It never raises."""
    if not isinstance(raw, str) or type(expected) is not int or expected < 1:
        return None
    try:
        text = strip_reasoning(raw).strip()
        block = _BLOCK.fullmatch(text)
        read = json.loads(block[1] if block is not None else text, object_pairs_hook=_once)
    except Exception:
        return None
    lines = read.get("criteria") if isinstance(read, dict) else None
    if not isinstance(lines, list) or len(lines) != expected:
        return None
    verdicts: "list[bool]" = []
    for n, line in enumerate(lines, start=1):
        if not isinstance(line, dict) or type(line.get("n")) is not int or line["n"] != n:
            return None
        met = line.get("met")
        if not isinstance(met, bool):
            return None
        verdicts.append(met)
    return tuple(verdicts)


# ── one call ─────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AnswerReading:
    """What one call gave: a boolean for each criterion, or ``None`` and why (``reason``, one of
    :data:`UNREAD_REASONS`, with the class of the ``error``). ``model`` is ``""`` and the tokens are ``None``
    when nobody said them, which is not «nothing was spent»."""

    verdicts: "Optional[tuple[bool, ...]]"
    reason: str = ""
    error: str = ""
    model: str = ""
    tokens_in: "Optional[int]" = None
    tokens_out: "Optional[int]" = None


def _tokens(count: object) -> "Optional[int]":
    return count if type(count) is int and count >= 0 else None


async def _call(backend: Any, composed: "tuple[str, str]", expected: int, *,
                strip_reasoning: "Callable[[str], str]", timeout_s: float) -> AnswerReading:
    try:
        raw, tokens_in, tokens_out = await asyncio.wait_for(backend.generate(*composed), timeout_s)
    except (asyncio.TimeoutError, TimeoutError) as exc:
        return AnswerReading(None, TIMED_OUT, type(exc).__name__)
    except Exception as exc:      # by its class alone: the message of a provider can quote the prompt
        return AnswerReading(None, CALL_FAILED, type(exc).__name__)
    verdicts = read_reply(raw, expected, strip_reasoning=strip_reasoning)
    model = getattr(backend, "model", None)
    return AnswerReading(verdicts, "" if verdicts is not None else BAD_REPLY,
                         model=model if isinstance(model, str) else "",
                         tokens_in=_tokens(tokens_in), tokens_out=_tokens(tokens_out))


async def read_one(backend: Backend, answer: OpenAnswer, *, compose_prompt: ComposePrompt,
                   fence: "Callable[[str], str]", strip_reasoning: "Callable[[str], str]",
                   timeout_s: float) -> AnswerReading:
    """Read ONE open answer. What fails is a reading without verdicts, and never an exception.

    ``fence`` gives a text between two different lines, the marks, neither of which can be in it. No call is
    made (:data:`NO_PROMPT`) when the fence does not hold, when ``compose_prompt`` does not put the block in
    the prompt exactly once, or when anything outside the block changes with what the person wrote."""
    _check_timeout(timeout_s)
    if not answer.criteria:
        return AnswerReading(None, NO_CRITERIA)
    try:
        composed = _compose(answer, compose_prompt, fence)
    except Exception as exc:
        return AnswerReading(None, NO_PROMPT, type(exc).__name__)
    return await _call(backend, composed, len(answer.criteria), strip_reasoning=strip_reasoning,
                       timeout_s=timeout_s)


def _check_timeout(timeout_s: object) -> None:
    if (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s) or timeout_s <= 0):
        raise ValueError("timeout_s is a number of seconds above 0")


# ── the whole attempt ────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Reading:
    """The two arguments :func:`cogno_praxis.league.exam.grade` asks for, by the id of the question: the
    verdicts, and HOW MANY criteria there are. It has none of the criteria."""

    verdicts: "Mapping[str, Optional[tuple[bool, ...]]]" = field(default_factory=dict)
    criteria: "Mapping[str, int]" = field(default_factory=dict)


def _open_answers(sheet: ExamSheet, exam: ExamDocument) -> "tuple[OpenAnswer, ...]":
    """The open answers nobody read yet, with their criteria. One whose question left the document has
    none."""
    found: "list[OpenAnswer]" = []
    for item, answer in to_grade(sheet):
        question = exam.by_id(item.id)
        found.append(OpenAnswer(id=item.id, question=question.statement if question is not None else "",
                                criteria=exam.criteria(item.id), text=answer.text or "",
                                spoken=answer.spoken))
    return tuple(found)


class Grader:
    """Reads the open answers of a finished attempt, all at once.

    * ``backend_for(scope, bill_to)`` gives the :class:`Backend` of a company, and ``compose_for(scope)`` what
      composes its prompt (:data:`ComposePrompt`), in the company's own words when it has them. One that
      raises leaves the attempt without a grade: nobody is graded by a rule their company replaced.
    * ``fence`` and ``strip_reasoning`` are those of :func:`read_one`, and ``timeout_s`` how long one answer
      may take, the retries of the transport included.
    * ``on_usage(scope, readings, backend, bill_to)`` hears of every call that was made, read or not. ``None``
      records nothing, and has to be said. One that fails does not cost a member their grade."""

    def __init__(self, *, backend_for: "Callable[[str, Any], Awaitable[Any]]",
                 compose_for: "Callable[[str], Awaitable[ComposePrompt]]", fence: "Callable[[str], str]",
                 strip_reasoning: "Callable[[str], str]", timeout_s: float,
                 on_usage: "Optional[Callable[[str, Sequence[AnswerReading], Any, Any], Awaitable[None]]]",
                 events: "Optional[Events]" = None) -> None:
        _check_timeout(timeout_s)
        self._backend_for = backend_for
        self._compose_for = compose_for
        self._fence = fence
        self._strip_reasoning = strip_reasoning
        self._timeout_s = timeout_s
        self._on_usage = on_usage
        self._events = events

    async def read(self, *, scope: str, sheet: ExamSheet, exam: ExamDocument,
                   bill_to: Any = None) -> Reading:
        """The verdicts of the open answers of ``sheet``, against the answers in ``exam``. ``bill_to`` goes to
        ``backend_for`` and ``on_usage`` as it is.

        It never raises for a model, a store or a ledger that failed. When one answer cannot be read whatever
        the model says, no call is made: the attempt would have no grade all the same."""
        if not (isinstance(scope, str) and scope.strip()):
            raise LeagueDataError("scope_required")
        waiting = _open_answers(sheet, exam)
        counts = {answer.id: len(answer.criteria) for answer in waiting}
        unread = Reading(dict.fromkeys(counts), counts)
        if not waiting:
            return unread
        lost = sum(not answer.criteria for answer in waiting)
        if lost:
            self._unread(scope, NO_CRITERIA, n=lost)
            return unread
        try:
            compose_prompt = await self._compose_for(scope)
            composed = [_compose(answer, compose_prompt, self._fence) for answer in waiting]
        except Exception as exc:
            self._unread(scope, NO_PROMPT, type(exc).__name__, n=len(waiting))
            return unread
        try:
            backend = await self._backend_for(scope, bill_to)
            if backend is None:
                raise LookupError("the company has no model")
        except Exception as exc:
            self._unread(scope, NO_MODEL, type(exc).__name__, n=len(waiting))
            return unread
        readings = await asyncio.gather(*(
            _call(backend, one, counts[answer.id], strip_reasoning=self._strip_reasoning,
                  timeout_s=self._timeout_s) for answer, one in zip(waiting, composed)))
        for reading in readings:
            if reading.verdicts is None:
                self._unread(scope, reading.reason, reading.error)
        self._tell("exam_read", scope, asked=len(readings),
                   read=sum(reading.verdicts is not None for reading in readings))
        if self._on_usage is not None:
            try:
                await self._on_usage(scope, readings, backend, bill_to)
            except Exception as exc:
                self._tell("exam_usage_failed", scope, error=type(exc).__name__)
        return Reading({answer.id: reading.verdicts for answer, reading in zip(waiting, readings)}, counts)

    def _unread(self, scope: str, reason: str, error: str = "", *, n: int = 1) -> None:
        self._tell("exam_unread", scope, reason=reason, n=n, error=error)

    def _tell(self, event: str, scope: str, **fields: object) -> None:
        if self._events is not None:
            self._events(event, {"scope": scope, **fields})
