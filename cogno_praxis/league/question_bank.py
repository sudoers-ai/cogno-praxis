"""The questions of a course, read from a document of the application, with the answers kept apart.

A persona keeps the questions of its course in a DOCUMENT, not in a table. :func:`load_banks` finds those
documents in the application's store, reads the original bytes of the served version and turns each one into
a :class:`QuestionBank`, one per course. No model reads any of it, and nothing here speaks.

The document is plain text. Its marks are fixed; its words are the application's, in a :class:`BankGrammar`::

    Course: tea_blending
    Steps: 1, 2, 3
    Extras: 3

    ## Ground floor                     (a heading opens a level)
    ### G-1 · step 1                    (an id, whose first letter is the level's, and what it is about)
    Question: Which leaf is rolled by hand?
    - A) ...                            (exactly four options, A to D)
    Answer: C
    Why: ...
    Reading: ...

A question that is not in this form is skipped and counted, because one bad question must not take the bank
down. (An exam is the opposite: see :mod:`cogno_praxis.league.exam_document`.) The letter of an answer is
alone on its line, but for one «.» or «)»: a line that says «B or C» is no answer, and never B.

**The answer never leaves by accident.** A :class:`BankQuestion` has no field for it. The letter and the
reason are in a private map that two methods read: :meth:`QuestionBank.right_letter`, and
:meth:`QuestionBank.explain` for a question that is already closed. Of the document, a ``repr`` shows a
question's id and level and the id of the course, and an exception shows nothing. The options are never
shown: one of them is the right one.

**It fails closed, with a reason.** A document that a reader of ``refused_profiles`` may open is refused:
its answers would be within reach of whoever is asked the questions. A read that fails raises
:class:`BankUnavailable`, so «could not read» is never taken for «there is no question».
"""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Union

from cogno_praxis.league.keys import LEVELS
from cogno_praxis.league.ports import Events
from cogno_praxis.league.records import COURSE_ID_RE
from cogno_praxis.league.tokens import is_course
from cogno_praxis.textfold import fold

__all__ = [
    "LETTERS", "BANK_READ", "BANK_REFUSED", "BANK_FAILED", "BANK_REASONS",
    "Label", "QuestionLines", "BankGrammar",
    "BankQuestion", "ShuffledQuestion", "Explanation", "BankUnavailable",
    "QuestionBank", "QuestionBanks", "BankCache",
    "is_bank_title", "parse_bank", "load_banks", "options_lines",
]

#: The letters of the options, in the order of the document.
LETTERS = "ABCD"
#: What :func:`load_banks` tells ``events``: a bank was read, a document was refused, a read failed.
BANK_READ = "bank_read"
BANK_REFUSED = "bank_refused"
BANK_FAILED = "bank_failed"
#: Every reason :data:`BANK_REFUSED` carries.
BANK_REASONS = ("open_profile", "no_served_version", "no_course", "bad_course", "repeated_course")

#: How a label may be written, without its colon: one spelling, or a tuple of them.
Label = Union[str, "tuple[str, ...]"]

#: What begins the seed of an order of options, and what joins the parts of a seed. People have open questions
#: in the orders they made, so their bytes do not change.
_ORDER = "ordem"
_JOINT = "\x1f"
#: Between the id of a question and what it is about.
_DOT = "·"
_HEADING = re.compile(r"^##\s+(.+)$")
_HEADER = re.compile(r"^###\s+(.+)$")
#: Any letter opens an option, so a fifth one or a lower-case one is caught by the «exactly A to D» check and
#: never read as four.
_OPTION = re.compile(r"^-\s*([A-Za-z])\)\s*(.+)$")
#: A run of 1 to 6 digits, so a line of thousands of them gives no giant number.
_STEP = re.compile(r"(?<!\d)\d{1,6}(?!\d)")


def _normalised(text: "Optional[str]") -> str:
    """The one spelling two headings, two items or two statements are compared by: folded, with every run of
    white space as one space."""
    return " ".join(fold(text).split())


def _seed(*parts: object) -> int:
    """A stable number out of its parts. It is SHA-256 and not ``hash()``, which changes with the process: the
    same person has to get the same question after a restart."""
    raw = _JOINT.join(str(part) for part in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def _whole(value: object, least: int, name: str) -> int:
    """``value``, refused by ``name`` when it is not a whole number from ``least`` up."""
    if type(value) is not int or value < least:
        raise ValueError(name)
    return value


# ── the words of the documents ───────────────────────────────────────────────────────────────────────
def _spellings(label: object, name: str) -> "tuple[str, ...]":
    """The spellings of a label. A ``ValueError`` with the field's name when one could not head a line."""
    out = (label,) if isinstance(label, str) else tuple(label) if isinstance(label, tuple) else ()
    if not out or any(not isinstance(one, str) or not one.isprintable() or one != one.strip() or not one
                      or one.endswith(":") for one in out):
        raise ValueError(name)
    return out


def _distinct(**labels: object) -> None:
    """Refuse two labels with a spelling in common: a line would belong to whichever is asked first."""
    seen: "set[str]" = set()
    for name, label in labels.items():
        for one in _spellings(label, name):
            if one in seen:
                raise ValueError(name)
            seen.add(one)


def _line(label: Label) -> "re.Pattern[str]":
    """«label: value», on a line. The value is one greedy capture, which the reader strips: a lazy one before
    trailing spaces costs the square of their number."""
    return re.compile(rf"^(?:{'|'.join(map(re.escape, _spellings(label, 'label')))}):\s*(.+)$")


def _answer_line(lines: QuestionLines) -> "re.Pattern[str]":
    """«answer: letter», on a line, for a bank and an exam alike. Nothing follows the letter but one «.» or «)»
    and spaces, unless ``text_after_answer`` drops what does."""
    after = r"\b" if lines.text_after_answer else r"[.)]?\s*$"
    return re.compile(rf"^(?:{'|'.join(map(re.escape, _spellings(lines.answer, 'answer')))}):\s*([A-D]){after}")


def _title_words(title: object) -> "tuple[str, ...]":
    """The words of the title that marks a kind of document, folded and without the colon that ends it. A
    ``ValueError`` when it is not words and a colon: a shorter mark would take other documents with it."""
    if not isinstance(title, str) or not title.isprintable() or not title.endswith(":"):
        raise ValueError("title")
    words = tuple(fold(title[:-1]).split())
    if not words or title != title.strip():
        raise ValueError("title")
    return words


def _written(words: object, allowed: "Collection[str]", name: str) -> "dict[str, str]":
    """A map from what a document writes to one of ``allowed``, by the normalised spelling."""
    if not isinstance(words, Mapping) or not words:
        raise ValueError(name)
    out: "dict[str, str]" = {}
    for written, meant in words.items():
        key = _normalised(written) if isinstance(written, str) else ""
        if not key or key in out or meant not in allowed:
            raise ValueError(name)
        out[key] = meant
    return out


@dataclass(frozen=True, kw_only=True)
class QuestionLines:
    """The lines a question has in a bank and in an exam alike, so a question may be copied from one to the
    other. ``max_material`` is how many characters of the material are kept.

    ``text_after_answer`` reads the first letter of an answer and drops what follows it. It is unsafe: «B or C»
    is then B, and whoever answers C is told they are wrong. It is for documents that already have a reason on
    that line, once somebody has looked at each of them."""

    course: Label
    question: Label
    answer: Label
    why: Label
    material: Label
    max_material: int
    text_after_answer: bool = False

    def __post_init__(self) -> None:
        _distinct(**self._labels())
        _whole(self.max_material, 1, "max_material")
        if type(self.text_after_answer) is not bool:
            raise ValueError("text_after_answer")

    def _labels(self) -> "dict[str, Label]":
        return {"course": self.course, "question": self.question, "answer": self.answer, "why": self.why,
                "material": self.material}


@dataclass(frozen=True, kw_only=True)
class BankGrammar:
    """The words of a document of questions. All of them are the application's, and a grammar that could not
    be read one way only is a ``ValueError`` with the name of the field.

    ``title`` begins the title of the document and ends with a colon. What follows is the name people are
    shown, less one of ``name_openings`` («questions about»). ``sections`` says which level each heading
    opens; another heading opens none, and its questions are left out. ``id_letters`` is the first letter of
    the ids of a level. ``level_words`` is the word of each level inside the seed of a choice: people have
    been asked questions chosen with it, so it never changes."""

    title: str
    name_openings: "tuple[str, ...]" = ()
    sections: "Mapping[str, str]"
    level_words: "Mapping[str, str]"
    id_letters: "Mapping[str, str]"
    lines: QuestionLines
    steps: Label
    extras: Label

    def __post_init__(self) -> None:
        _title_words(self.title)
        if self.name_openings != ():
            _spellings(self.name_openings if isinstance(self.name_openings, tuple) else None, "name_openings")
        levels = set(_written(self.sections, LEVELS, "sections").values())
        for name, given in (("level_words", self.level_words), ("id_letters", self.id_letters)):
            if (not isinstance(given, Mapping) or not levels <= set(given)
                    or any(not isinstance(word, str) or not word.strip() for word in given.values())):
                raise ValueError(name)
        if any(len(letter) != 1 for letter in self.id_letters.values()):
            raise ValueError("id_letters")
        _distinct(**self.lines._labels(), steps=self.steps, extras=self.extras)

    def shown_name(self, title: str) -> "Optional[str]":
        """The name of a course for a person, out of its document's title; ``None`` when it has none."""
        rest = title[len(self.title):].strip()
        openings = "|".join(r"\s+".join(map(re.escape, one.split())) for one in self.name_openings)
        if openings:
            rest = re.sub(rf"^(?:{openings})\s+(?=.)", "", rest, count=1, flags=re.IGNORECASE | re.DOTALL)
        return rest.strip() or None


def is_bank_title(title: object, *, grammar: BankGrammar) -> bool:
    """Whether this is the title of a document of questions. Case and accents count, as they are written."""
    return isinstance(title, str) and title.startswith(grammar.title)


# ── a bank ───────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class BankQuestion:
    """One question as a person may see it, without its answer.

    ``options`` has the four texts in the order of the document; a person is shown them shuffled, by
    :meth:`QuestionBank.shuffle`. ``item`` is what the question is about, and a question about something the
    person did is preferred."""

    id: str
    level: str
    item: str = field(repr=False)
    statement: str = field(repr=False)
    options: "tuple[str, ...]" = field(repr=False)


@dataclass(frozen=True)
class ShuffledQuestion:
    """The options in the order one person is shown them, and the letter that is right in THAT order. The
    caller keeps the letter to compare the reply with, so it never has to read the answers."""

    options: "tuple[str, ...]" = field(repr=False)
    right_letter: str = field(repr=False)


@dataclass(frozen=True)
class Explanation:
    """What a person who has already answered may be told, in private. It has no letter: the order was theirs.
    ``why`` and ``material`` are ``None`` when the document has none; the material goes through as written, and
    a link in it is neither followed nor checked."""

    statement: str = field(repr=False)
    right_option: str = field(repr=False)
    why: "Optional[str]" = field(repr=False)
    material: "Optional[str]" = field(repr=False)


@dataclass(frozen=True, repr=False)
class _Answer:
    """The answer to one question. Its ``repr`` says nothing."""

    letter: str
    why: "Optional[str]"
    material: "Optional[str]"


class BankUnavailable(Exception):
    """The questions could not be read. It is not «there are none». ``reason`` is a closed word: the read that
    failed (``list_documents``, ``get_original``), or ``unknown_question``. Nothing of the document and nothing
    of the store's own error is in it, nor chained to it: a store's message may have its address."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _shuffled(options: "tuple[str, ...]", letter: str, *seed: object) -> ShuffledQuestion:
    order = list(range(len(options)))
    random.Random(_seed(*seed)).shuffle(order)
    return ShuffledQuestion(options=tuple(options[place] for place in order),
                            right_letter=LETTERS[order.index(LETTERS.index(letter))])


class QuestionBank:
    """The questions of ONE course. The answers are behind :meth:`right_letter` and :meth:`explain`."""

    def __init__(self, course: str, questions: "Iterable[BankQuestion]", answers: "Mapping[str, _Answer]", *,
                 level_words: "Mapping[str, str]", steps: "Optional[tuple[int, ...]]" = None,
                 extras: "Iterable[int]" = (), skipped: int = 0, name: "Optional[str]" = None) -> None:
        #: The id of the course. It is the key everywhere; :attr:`display_name` is only shown.
        self.course = course
        self.name = name
        #: The steps of the course; ``None`` when the document does not say them.
        self.steps = steps
        #: The steps that give nothing and that a finished course may lack. Always some of :attr:`steps`.
        self.extras: "tuple[int, ...]" = tuple(extras)
        #: How many questions were left out for being malformed.
        self.skipped = skipped
        self.questions: "tuple[BankQuestion, ...]" = tuple(questions)
        self._level_words = dict(level_words)
        self._by_id = {question.id: question for question in self.questions}
        self._answers = dict(answers)

    @property
    def display_name(self) -> str:
        """The name of the course for a person: the document's, or the id when it has none."""
        return self.name or self.course

    def by_level(self, level: str) -> "tuple[BankQuestion, ...]":
        return tuple(question for question in self.questions if question.level == level)

    def by_id(self, question_id: str) -> "Optional[BankQuestion]":
        """The question with this id, to show again one that is still open."""
        return self._by_id.get(question_id)

    def pick(self, level: str, hero: int, *, attempt: int = 1, done_items: "Iterable[str]" = (),
             avoid_statement: "Optional[str]" = None, avoid_ids: "Iterable[str]" = (),
             round: int = 0) -> "Optional[BankQuestion]":
        """One question of ``level`` for ``hero``. The same arguments always give the same one.

        It is about one of ``done_items`` when there is such a question. It is none of ``avoid_ids`` (those
        already asked) and not ``avoid_statement`` (the last one the room read) while another is left: what is
        avoided widens the choice from the items to the whole level before it is asked again. ``round`` tells
        one delivery of a level from a later one, so the later one asks something else. ``None`` when the
        level has no question."""
        _whole(hero, 1, "hero")
        _whole(attempt, 1, "attempt")
        _whole(round, 0, "round")
        candidates = self.by_level(level)
        done = {_normalised(item) for item in done_items if item}
        pool = tuple(q for q in candidates if _normalised(q.item) in done) or candidates
        used = {str(one) for one in avoid_ids if one}
        if used:
            pool = (tuple(q for q in pool if q.id not in used)
                    or tuple(q for q in candidates if q.id not in used) or pool)
        if avoid_statement is not None:
            pool = tuple(q for q in pool if q.statement != avoid_statement) or pool
        if not pool:
            return None
        word = self._level_words[level]
        return min(pool, key=lambda q: (_seed(q.id, hero, self.course, word, attempt, round), q.id))

    def shuffle(self, question: BankQuestion, hero: int, *, attempt: int = 1) -> ShuffledQuestion:
        """The options of ``question`` in the order of this ``hero`` and ``attempt``, always the same. A
        question that is not of this bank as it stands is :class:`BankUnavailable`: its options would be
        shown with the letter of another."""
        _whole(hero, 1, "hero")
        _whole(attempt, 1, "attempt")
        letter = self.right_letter(question.id)
        if letter is None or self._by_id.get(question.id) != question:
            raise BankUnavailable("unknown_question")
        return _shuffled(question.options, letter, _ORDER, question.id, hero, attempt)

    # ── the only two readers of the answers ──────────────────────────────────────────────────────────
    def right_letter(self, question_id: str) -> "Optional[str]":
        """The right letter in the order of the DOCUMENT; ``None`` for an unknown id."""
        answer = self._answers.get(question_id)
        return answer.letter if answer is not None else None

    def explain(self, question_id: str) -> "Optional[Explanation]":
        """The statement, the right option and the reason; ``None`` for an unknown id. Call it only for a
        question that is CLOSED, and tell it only in private: that is the caller's to see to."""
        answer, question = self._answers.get(question_id), self._by_id.get(question_id)
        if answer is None or question is None:
            return None
        return Explanation(statement=question.statement,
                           right_option=question.options[LETTERS.index(answer.letter)],
                           why=answer.why, material=answer.material)

    def __repr__(self) -> str:
        course = self.course if COURSE_ID_RE.fullmatch(self.course) else None
        return f"QuestionBank({course!r}, {len(self.questions)}, skipped={self.skipped})"


@dataclass(frozen=True)
class QuestionBanks:
    """The banks of one persona, by course."""

    by_course: "Mapping[str, QuestionBank]" = field(default_factory=dict)

    def for_course(self, course: str) -> "Optional[QuestionBank]":
        return self.by_course.get(course)

    @property
    def courses(self) -> "tuple[str, ...]":
        return tuple(self.by_course)


class BankCache:
    """What was read of each document, for the version it was read from. One version of a document is kept:
    the next one takes its place, and the questions that were withdrawn go with it.

    It does not know who may read a document. :func:`load_banks` asks that every time, before it looks here."""

    def __init__(self) -> None:
        self._kept: "dict[tuple[str, str, str], tuple[int, Any]]" = {}

    def get(self, scope: str, persona: str, document: str, version: int) -> Any:
        kept = self._kept.get((scope, persona, document))
        return kept[1] if kept is not None and kept[0] == version else None

    def put(self, scope: str, persona: str, document: str, version: int, read: Any) -> None:
        self._kept[(scope, persona, document)] = (version, read)


# ── the reader of the document ───────────────────────────────────────────────────────────────────────
@dataclass(repr=False)
class _Block:
    """One question while its lines are read. It has the answer, so its ``repr`` says nothing either."""

    id: str
    level: str
    item: str
    options: "dict[str, str]" = field(default_factory=dict)
    statement: "Optional[str]" = None
    letter: "Optional[str]" = None
    why: "Optional[str]" = None
    material: "Optional[str]" = None
    repeated: bool = False


def _numbers(text: str) -> "tuple[int, ...]":
    return tuple(int(number) for number in _STEP.findall(text))


def parse_bank(text: str, grammar: BankGrammar, *, name: "Optional[str]" = None) -> "Optional[QuestionBank]":
    """Read a document of questions; ``None`` when it does not say its course.

    A question is skipped, and counted in :attr:`QuestionBank.skipped`, when it has no statement, options that
    are not exactly A to D, no answer or two, an id that is not of its level, or the id of another."""
    lines = grammar.lines
    course_line, steps_line, extras_line, question_line, why_line, material_line = map(_line, (
        lines.course, grammar.steps, grammar.extras, lines.question, lines.why, lines.material))
    answer_line = _answer_line(lines)
    # A letter with something after it is no answer, and beside a good one it is a second.
    letter_and_more = _answer_line(replace(lines, text_after_answer=True))
    sections = _written(grammar.sections, LEVELS, "sections")

    course: "Optional[str]" = None
    steps: "Optional[tuple[int, ...]]" = None
    extras: "Optional[tuple[int, ...]]" = None
    level: "Optional[str]" = None
    block: "Optional[_Block]" = None
    questions: "list[BankQuestion]" = []
    answers: "dict[str, _Answer]" = {}
    skipped = 0

    def close(done: "Optional[_Block]") -> int:
        """File a question that ended. How many were skipped by it: 0 or 1."""
        if done is None:
            return 0
        if (done.statement is None or done.letter is None or done.repeated
                or tuple(sorted(done.options)) != tuple(LETTERS)
                or done.id[:1] != grammar.id_letters[done.level]
                or done.id in answers):      # the letter of the first one would be graded by the second
            return 1
        questions.append(BankQuestion(id=done.id, level=done.level, item=done.item, statement=done.statement,
                                      options=tuple(done.options[letter] for letter in LETTERS)))
        answers[done.id] = _Answer(done.letter, done.why, done.material)
        return 0

    for line in text.splitlines():
        if course is None and (found := course_line.match(line)):
            course = found.group(1).strip()
        elif steps is None and (found := steps_line.match(line)):
            steps = _numbers(found.group(1))
        elif extras is None and (found := extras_line.match(line)):
            extras = _numbers(found.group(1))
        elif found := _HEADER.match(line):
            skipped += close(block)
            block = None
            parts = [part.strip() for part in found.group(1).split(_DOT, 1)]
            if level is not None and len(parts) == 2 and parts[0]:
                block = _Block(id=parts[0], level=level, item=parts[1])
            else:
                skipped += 1
        elif found := _HEADING.match(line):
            skipped += close(block)
            block = None
            level = sections.get(_normalised(found.group(1)))
        elif block is None:
            continue
        elif found := question_line.match(line):
            block.statement = found.group(1).strip()
        elif found := _OPTION.match(line):
            block.repeated = block.repeated or found.group(1) in block.options
            block.options[found.group(1)] = found.group(2).strip()
        elif found := answer_line.match(line):
            block.repeated = block.repeated or block.letter is not None
            block.letter = found.group(1)
        elif found := why_line.match(line):
            block.why = found.group(1).strip()
        elif found := material_line.match(line):
            block.material = found.group(1).strip()[:lines.max_material]
        elif letter_and_more.match(line):
            block.repeated = True
    skipped += close(block)
    if course is None:
        return None
    known = frozenset(steps or ())
    return QuestionBank(course, questions, answers, level_words=grammar.level_words, steps=steps,
                        extras=(step for step in extras or () if step in known), skipped=skipped, name=name)


# ── the documents of a persona ───────────────────────────────────────────────────────────────────────
class _Shelf:
    """The documents of ONE persona of ONE company, for a reader of answers. It says why a document may not
    be used, and it never lets a failed read look like an empty shelf."""

    def __init__(self, kind: str, store: Any, scope: str, persona: str, *,
                 refused_profiles: "Collection[str]", owner_key: "Callable[[str, str], str]",
                 events: "Optional[Events]") -> None:
        for name, value in (("scope", scope), ("persona", persona)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(name)
        if isinstance(refused_profiles, (str, bytes)) or not refused_profiles or any(
                not isinstance(one, str) or not fold(one).strip() for one in refused_profiles):
            raise ValueError("refused_profiles")
        self._refused = tuple(fold(one).strip() for one in refused_profiles)
        self._owner = owner_key(scope, persona)
        if not isinstance(self._owner, str) or not self._owner.strip():
            raise ValueError("owner_key")
        self._kind, self._store, self._events = kind, store, events
        self._whose = {"scope": scope, "persona": persona}

    def tell(self, what: str, **fields: object) -> None:
        if self._events is not None:
            self._events(f"{self._kind}_{what}", {**self._whose, **fields})

    def refuse(self, reason: str, line: int = 0) -> None:
        """A document is left out. ``line`` is 0 when the reason is not about one line."""
        self.tell("refused", reason=reason, line=line)

    async def _read(self, op: str, read: "Callable[[], Awaitable[Any]]") -> Any:
        try:
            return await read()
        except Exception as exc:
            error = type(exc).__name__
        # Out of the ``except``, so the store's exception is not chained to this one.
        raise self._failed(op, error)

    def _failed(self, op: str, error: str) -> BankUnavailable:
        self.tell("failed", op=op, error=error)
        return BankUnavailable(op)

    async def documents(self) -> "list[Any]":
        async def read() -> "list[Any]":
            return list(await self._store.list_documents(self._owner))
        listed: "list[Any]" = await self._read("list_documents", read)
        return listed

    def _is_open(self, reader: object) -> bool:
        """Whether one of the readers of a document is a refused one, by itself or with more after it, as in
        «visitor@desk». One that cannot be read counts as refused."""
        said = fold(reader).strip() if isinstance(reader, str) else ""
        return not said or any(said == name or (said.startswith(name) and not said[len(name)].isalnum())
                               for name in self._refused)

    def served_version(self, document: Any) -> "Optional[int]":
        """The version of a document that may be used, or ``None`` after saying why there is none. It asks who
        reads the document every time, whatever is in a cache."""
        readers = getattr(document, "profiles", None)
        if not isinstance(readers, Collection) or isinstance(readers, (str, bytes)) or any(
                map(self._is_open, readers)):
            self.refuse("open_profile")
            return None
        version = getattr(getattr(document, "active", None), "version", None)
        if type(version) is not int:
            self.refuse("no_served_version")
            return None
        return version

    async def original(self, document_id: str, version: int) -> bytes:
        """The bytes of the served version. The store that has none of a version it serves has failed."""
        raw = await self._read("get_original", lambda: self._store.get_original(
            self._owner, document_id, version=version))
        if not isinstance(raw, bytes):
            raise self._failed("get_original", "NoBytes")
        return raw


async def load_banks(store: Any, scope: str, persona: str, *, grammar: BankGrammar,
                     refused_profiles: "Collection[str]", owner_key: "Callable[[str, str], str]",
                     cache: "Optional[BankCache]" = None, events: "Optional[Events]" = None) -> QuestionBanks:
    """The banks of a persona, from its documents whose title begins with ``grammar.title``.

    ``store`` answers ``list_documents(owner)``, whose documents have ``id``, ``title``, ``profiles`` and
    ``active.version``, and ``get_original(owner, id, version=...)``, which is the bytes. ``owner_key(scope,
    persona)`` is the owner of those documents. ``refused_profiles`` are the readers no document of answers
    may have: name every one that stands for the people who are asked, or for a whole room. An empty one is
    a ``ValueError``.

    A document is refused, told to ``events`` with one of :data:`BANK_REASONS` and left out when a refused
    reader may open it, when no version of it is served, when it does not say its course or says one that is
    not an id, and when an earlier document has the same course. A read that fails raises
    :class:`BankUnavailable`. Nothing is kept from one call to the next but what is in ``cache``."""
    shelf = _Shelf("bank", store, scope, persona, refused_profiles=refused_profiles, owner_key=owner_key,
                   events=events)
    banks: "dict[str, QuestionBank]" = {}
    for document in await shelf.documents():
        title: Any = getattr(document, "title", None)
        if not is_bank_title(title, grammar=grammar):
            continue
        version = shelf.served_version(document)
        if version is None:
            continue
        document_id = str(getattr(document, "id", ""))
        bank: Any = cache.get(scope, persona, document_id, version) if cache is not None else None
        fresh = not isinstance(bank, QuestionBank)
        if fresh:
            raw = await shelf.original(document_id, version)
            bank = parse_bank(raw.decode("utf-8-sig", "replace"), grammar, name=grammar.shown_name(title))
            if bank is None or not is_course(bank.course):
                shelf.refuse("no_course" if bank is None else "bad_course")
                continue
            if cache is not None:
                cache.put(scope, persona, document_id, version, bank)
        if bank.course in banks:
            shelf.refuse("repeated_course")
            continue
        banks[bank.course] = bank
        if fresh:
            shelf.tell("read", course=bank.course, questions=len(bank.questions), skipped=bank.skipped)
    return QuestionBanks(banks)


def options_lines(options: "Iterable[str]") -> str:
    """The options as a person reads them, each on its line after its letter."""
    return "\n".join(f"{letter}) {text}" for letter, text in zip(LETTERS, options))
