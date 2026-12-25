"""The questions of an exam, read from a document of the application, and the draw of an attempt.

An exam has a document of its own, told apart by its title (:func:`is_exam_title`). It is never a document
of :mod:`cogno_praxis.league.question_bank`: those questions are asked in a room, and an exam's would be
drawn into it. :func:`load_exams` finds the documents and :func:`parse_exam` reads one::

    Course: tea_blending                 (an exam that skips a course)
    Exam: whole path                     (or this: the exam of the whole path, whose questions each
                                          have their own «Course:»)

    Level: Upper floor                   (a question starts at its level, and each field is ONE line)
    Difficulty: plain
    Question: ...
    Subject: ...                         (what a person reads when they miss it)
    Reading: ...                         (where to study it)
    A) ...                               (four options, A to D, and the letter)
    Answer: B
    Criterion: ...                       (or criteria, for an answer in the person's own words)

What comes before the first question is free prose but for the one line that says which exam it is. The words
of those lines are the application's, in an :class:`ExamGrammar`. The first level of an exam
(:data:`~cogno_praxis.league.exam.JUNIOR`) has options, the last has criteria, and the middle one may have
either. A question of a bank may be copied here: its «- A)» is read, and its reason is read and dropped.

**A question has no number.** Its id is made of its level and its statement, so inserting or moving questions
never makes a person's record point at another one. A statement that is rewritten is a NEW question.

**A malformed document is refused whole**, unlike a bank, which skips a bad question: an exam that is short
of a question is one nobody may take, and its author has to hear of it. The refusal is a closed word and the
NUMBER of a line (:class:`ExamDocumentRefused`), never a word of the document.

**The answer never leaves by accident.** An :class:`ExamQuestion` has neither the letter nor the criteria,
and no ``repr`` has a text of the document. :meth:`ExamDocument.options_for` and
:meth:`ExamDocument.is_right` read the letter. :meth:`ExamDocument.criteria` is for whoever grades an open
answer, and for nobody else. Keep every other reader away with
:class:`~cogno_praxis.league.answer_keys.AnswerKeySeal`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Optional

from cogno_praxis.league.exam import (
    DIFFICULTIES,
    EXAM_LEVELS,
    EXIT,
    JUNIOR,
    RELEASE,
    SENIOR,
    ExamConfig,
)
from cogno_praxis.league.ports import Events
from cogno_praxis.league.question_bank import (
    LETTERS,
    BankCache,
    Label,
    QuestionLines,
    ShuffledQuestion,
    _answer_line,
    _distinct,
    _line,
    _normalised,
    _seed,
    _Shelf,
    _shuffled,
    _spellings,
    _title_words,
    _whole,
    _written,
)
from cogno_praxis.league.records import COURSE_ID_RE
from cogno_praxis.textfold import fold

__all__ = [
    "EXAM_REFUSED", "EXAM_FAILED", "EXAM_REASONS",
    "ExamGrammar", "ExamDocumentRefused", "ExamQuestion", "ExamDocument", "ExamDocuments",
    "is_exam_title", "parse_exam", "load_exams",
]

#: What :func:`load_exams` tells ``events``: a document was refused, a read failed.
EXAM_REFUSED = "exam_document_refused"
EXAM_FAILED = "exam_document_failed"
#: Every reason a document is refused for. The first four are :func:`load_exams`'s own.
EXAM_REASONS = (
    "open_profile", "no_served_version", "repeated_exam", "not_text",
    "bad_kind", "no_course", "bad_course", "no_questions",
    "no_level", "unknown_level", "repeated_question", "unknown_line", "repeated_line",
    "no_statement", "bad_difficulty", "no_subject", "no_material", "material_too_long",
    "options_and_criteria", "bad_options", "bad_answer", "bad_criteria",
    "senior_with_options", "junior_with_criteria",
)

# What begins the seed of a draw, of an order of options and of an id. A person's record has ids, and an exam
# under way has orders, that were made with them, so their bytes do not change.
_DRAW = "prova"
_ORDER = "ordem"
_ID = "id"

#: The dash of a bank's option may be left out. Any letter opens one, so a fifth is caught and not read as text.
_OPTION = re.compile(r"^(?:-\s*)?([A-Za-z])\)\s*(.+)$")
#: A rule of Markdown between two questions says nothing.
_RULE = re.compile(r"[-*_]{3,}")


@dataclass(frozen=True, kw_only=True)
class ExamGrammar:
    """The words of an exam's document, and the numbers that are the league's. Nothing here has a default, and
    a grammar that could not be read one way only is a ``ValueError`` with the name of the field.

    ``title`` marks the title and ends with a colon. ``lines`` are those of the bank. ``kind`` is the label of
    the line that says the exam is the one of the whole path, and ``kind_exit`` what is written there.
    ``levels`` and ``difficulties`` say what each written word means. ``exit_per_course`` is how many
    questions of each course an attempt at that exam has. An open question has from ``min_criteria`` to
    ``max_criteria`` criteria."""

    title: str
    lines: QuestionLines
    kind: Label
    kind_exit: str
    level: Label
    difficulty: Label
    subject: Label
    criterion: Label
    levels: "Mapping[str, str]"
    difficulties: "Mapping[str, str]"
    exit_per_course: int
    min_criteria: int
    max_criteria: int

    def __post_init__(self) -> None:
        _title_words(self.title)
        _distinct(**self.lines._labels(), kind=self.kind, level=self.level, difficulty=self.difficulty,
                  subject=self.subject, criterion=self.criterion)
        if not isinstance(self.kind_exit, str) or not _normalised(self.kind_exit):
            raise ValueError("kind_exit")
        _written(self.levels, EXAM_LEVELS, "levels")
        _written(self.difficulties, DIFFICULTIES, "difficulties")
        _whole(self.exit_per_course, 1, "exit_per_course")
        _whole(self.min_criteria, 1, "min_criteria")
        _whole(self.max_criteria, self.min_criteria, "max_criteria")


def is_exam_title(title: object, *, grammar: ExamGrammar) -> bool:
    """Whether this is the title of an exam. It is the ONE reading of that mark: ask it here to load an exam,
    to refuse opening one to more readers and to seal one (:mod:`cogno_praxis.league.answer_keys`). Case,
    accents and spaces do not count, so a title typed another way never leaves the answers open."""
    words = r"\s+".join(map(re.escape, _title_words(grammar.title)))
    return re.match(rf"\s*{words}\s*:", fold(str(title or ""))) is not None


class ExamDocumentRefused(Exception):
    """A document that cannot be used as an exam. ``reason`` is one of :data:`EXAM_REASONS` and ``line`` the
    line it was found at (0: the whole document). It carries no word of the document."""

    def __init__(self, reason: str, line: int = 0) -> None:
        super().__init__(f"{reason}:{line}")
        self.reason, self.line = reason, line


@dataclass(frozen=True)
class ExamQuestion:
    """One question as a person may see it, without the letter or the criteria. ``options`` is empty for an
    open question; for another, show the ones of :meth:`ExamDocument.options_for`, which are shuffled."""

    id: str
    course: str
    level: str
    difficulty: str
    statement: str = field(repr=False)
    options: "tuple[str, ...]" = field(repr=False)
    subject: str = field(repr=False)
    material: str = field(repr=False)

    @property
    def open(self) -> bool:
        """Whether it is answered in the person's own words."""
        return not self.options


@dataclass(frozen=True, repr=False)
class _Key:
    """The letter OR the criteria of one question. Its ``repr`` says nothing."""

    letter: "Optional[str]"
    criteria: "tuple[str, ...]"


class ExamDocument:
    """The questions of ONE exam, with the answers behind three methods."""

    def __init__(self, kind: str, course: "Optional[str]", questions: "Iterable[ExamQuestion]",
                 keys: "Mapping[str, _Key]", *, exit_per_course: int) -> None:
        #: :data:`~cogno_praxis.league.exam.RELEASE` or :data:`~cogno_praxis.league.exam.EXIT`.
        self.kind = kind
        #: The course this exam skips; ``None`` for the one of the whole path.
        self.course = course
        self.questions: "tuple[ExamQuestion, ...]" = tuple(questions)
        #: The courses it asks about, in an order that does not depend on the document's.
        self.courses: "tuple[str, ...]" = tuple(sorted({question.course for question in self.questions}))
        self._per_course = exit_per_course
        self._by_id = {question.id: question for question in self.questions}
        self._keys = dict(keys)

    def by_id(self, question_id: str) -> "Optional[ExamQuestion]":
        return self._by_id.get(question_id)

    def topics(self) -> "dict[str, tuple[str, str]]":
        """The subject and the material of each question, by its id: all that a summary may say of one. It is
        what :func:`cogno_praxis.league.exam.what_was_missing` takes."""
        return {question.id: (question.subject, question.material) for question in self.questions}

    # ── the draw ─────────────────────────────────────────────────────────────────────────────────────
    def _places(self, config: ExamConfig, attempt: int) -> "list[tuple[str, str, str]]":
        """The level, the difficulty and the course of each question of an attempt. In the exam of the whole
        path the courses take turns, so over the attempts every place goes through them all."""
        return [(level, difficulty, self.courses[(place + attempt - 1) % len(self.courses)])
                for place, (level, difficulty) in enumerate(config.composition)]

    def _fits(self, config: ExamConfig) -> bool:
        """Whether an attempt can be made of these courses at all."""
        asked = len(config.composition)
        return asked > 0 and bool(self.courses) and (
            self.kind == RELEASE or len(self.courses) * self._per_course == asked)

    def is_complete(self, config: ExamConfig) -> bool:
        """Whether a whole round of ``config.attempts`` attempts fits without repeating a question. When it
        does not, do not offer the exam."""
        attempts, asked = config.attempts, len(config.composition)
        if type(attempts) is not int or attempts < 1 or not self._fits(config):
            return False
        if attempts * asked > len(self.questions):
            return False
        there = Counter((q.level, q.difficulty, q.course) for q in self.questions)
        needed = Counter(place for attempt in range(1, attempts + 1)
                         for place in self._places(config, attempt))
        return all(there[place] >= times for place, times in needed.items())

    def draw(self, config: ExamConfig, *, attempt: int, seen: "Sequence[str]" = (),
             round_seen: "Collection[str]" = (), seed: str) -> "Optional[tuple[ExamQuestion, ...]]":
        """The questions of one attempt, in the order they are asked, or ``None`` when the document cannot
        fill it.

        ``attempt`` is the attempt in its round, from 1. ``seen`` has every question this person was ever
        shown, the one seen longest ago first, and ``round_seen`` those of this round, which do not come back
        in it: the fields of an :class:`~cogno_praxis.league.exam.ExamSheet`. Questions never seen go first,
        in an order made of ``seed`` and the id; then the ones seen longest ago. The same arguments always
        give the same draw."""
        _whole(attempt, 1, "attempt")
        _named(seed)
        if not self._fits(config):
            return None
        age = {question_id: place for place, question_id in enumerate(seen)}
        taken = set(round_seen)
        drawn: "list[ExamQuestion]" = []
        for wanted in self._places(config, attempt):
            free = [q for q in self.questions
                    if (q.level, q.difficulty, q.course) == wanted and q.id not in taken]
            if not free:
                return None
            chosen = min(free, key=lambda q: (age.get(q.id, -1), _seed(_DRAW, seed, q.id), q.id))
            taken.add(chosen.id)
            drawn.append(chosen)
        return tuple(drawn)

    # ── the only readers of the answers ──────────────────────────────────────────────────────────────
    def options_for(self, question_id: str, seed: str) -> "Optional[ShuffledQuestion]":
        """The options of a question in the order of THIS ``seed``, and the letter that is right in it.
        ``None`` for an open question or an unknown id."""
        _named(seed)
        question, key = self._by_id.get(question_id), self._keys.get(question_id)
        if question is None or key is None or key.letter is None:
            return None
        return _shuffled(question.options, key.letter, _ORDER, seed, question_id)

    def is_right(self, question_id: str, letter: str, seed: str) -> "Optional[bool]":
        """Whether ``letter`` is the right one in the order :meth:`options_for` gave for the same ``seed``.
        ``None`` when the question has no options here."""
        shown = self.options_for(question_id, seed)
        return None if shown is None else letter.strip().upper() == shown.right_letter

    def criteria(self, question_id: str) -> "tuple[str, ...]":
        """The criteria of an open question, for its grader ALONE: never for a persona, a log or the person who
        answers. Empty for a question with options or an unknown id."""
        key = self._keys.get(question_id)
        return key.criteria if key is not None else ()

    def __repr__(self) -> str:
        return f"ExamDocument({self.kind!r}, {self.course!r}, {len(self.questions)})"


def _named(seed: object) -> None:
    """Refuse an empty seed: everybody would get the same draw and the same order."""
    if not isinstance(seed, str) or not seed.strip():
        raise ValueError("seed")


@dataclass(frozen=True)
class ExamDocuments:
    """The exams of one persona: one for each course, and the one of the whole path."""

    by_course: "Mapping[str, ExamDocument]" = field(default_factory=dict)
    final: "Optional[ExamDocument]" = None

    def for_course(self, course: str) -> "Optional[ExamDocument]":
        """The exam that skips ``course``."""
        return self.by_course.get(course)


# ── the reader of the document ───────────────────────────────────────────────────────────────────────
@dataclass(repr=False)
class _Block:
    """One question while its lines are read. It has the answer, so its ``repr`` says nothing."""

    line: int
    level: str
    options: "dict[str, str]" = field(default_factory=dict)
    criteria: "list[str]" = field(default_factory=list)
    fields: "dict[str, str]" = field(default_factory=dict)


class _Reader:
    """The lines of one grammar."""

    def __init__(self, grammar: ExamGrammar) -> None:
        lines = grammar.lines
        self.grammar = grammar
        self.level, self.criterion = _line(grammar.level), _line(grammar.criterion)
        self.levels = _written(grammar.levels, EXAM_LEVELS, "levels")
        self.difficulties = _written(grammar.difficulties, DIFFICULTIES, "difficulties")
        self.answer_heads = tuple(f"{one}:" for one in _spellings(lines.answer, "answer"))
        #: The fields of a question that are one line each.
        self.fields = {
            "statement": _line(lines.question), "difficulty": _line(grammar.difficulty),
            "subject": _line(grammar.subject), "material": _line(lines.material),
            "answer": _answer_line(lines.answer), "why": _line(lines.why), "course": _line(lines.course)}
        #: The lines that say which exam it is.
        self.head = {"course": self.fields["course"], "kind": _line(grammar.kind)}

    def take(self, block: _Block, line: str, number: int) -> None:
        """File one line of a question. One that is none of the format's is refused: left out in silence, the
        second line of a statement would reach a person as half a question."""
        if found := _OPTION.match(line):
            if found.group(1) in block.options:
                raise ExamDocumentRefused("repeated_line", number)
            block.options[found.group(1)] = found.group(2)
            return
        if found := self.criterion.match(line):
            block.criteria.append(found.group(1))
            return
        for name, shape in self.fields.items():
            if found := shape.match(line):
                if name in block.fields:
                    raise ExamDocumentRefused("repeated_line", number)
                block.fields[name] = found.group(1)
                return
        raise ExamDocumentRefused("bad_answer" if line.startswith(self.answer_heads) else "unknown_line", number)

    def close(self, block: _Block, course: str) -> "tuple[ExamQuestion, _Key]":
        """One question, whole, or :class:`ExamDocumentRefused` at the line it starts."""
        given, grammar = block.fields, self.grammar
        chosen = bool(block.options) or "answer" in given
        difficulty = self.difficulties.get(_normalised(given.get("difficulty")))

        def why_not() -> "Optional[str]":
            for name, reason in (("statement", "no_statement"), ("difficulty", "bad_difficulty"),
                                 ("subject", "no_subject"), ("material", "no_material")):
                if name not in given or (name == "difficulty" and difficulty is None):
                    return reason
            if len(given["material"]) > grammar.lines.max_material:
                return "material_too_long"
            if chosen and block.criteria:
                return "options_and_criteria"
            if chosen:
                if block.level == SENIOR:
                    return "senior_with_options"
                if tuple(sorted(block.options)) != tuple(LETTERS):
                    return "bad_options"
                return None if "answer" in given else "bad_answer"
            if not grammar.min_criteria <= len(block.criteria) <= grammar.max_criteria:
                return "bad_criteria"
            return "junior_with_criteria" if block.level == JUNIOR else None

        reason = why_not()
        if reason is not None or difficulty is None:
            raise ExamDocumentRefused(reason or "bad_difficulty", block.line)
        question = ExamQuestion(
            id=f"{block.level}-{_seed(_ID, block.level, _normalised(given['statement'])):016x}",
            course=course, level=block.level, difficulty=difficulty, statement=given["statement"],
            options=tuple(block.options[letter] for letter in LETTERS) if chosen else (),
            subject=given["subject"], material=given["material"])
        return question, _Key(given.get("answer"), tuple(block.criteria))


def parse_exam(text: str, grammar: ExamGrammar) -> ExamDocument:
    """Read an exam's document. :class:`ExamDocumentRefused` at the first line it cannot read: nothing is
    skipped and nothing is guessed."""
    reader = _Reader(grammar)
    head: "dict[str, str]" = {}
    blocks: "list[_Block]" = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or _RULE.fullmatch(line):
            continue
        if found := reader.level.match(line):
            level = reader.levels.get(_normalised(found.group(1)))
            if level is None:
                raise ExamDocumentRefused("unknown_level", number)
            blocks.append(_Block(line=number, level=level))
        elif blocks:
            reader.take(blocks[-1], line, number)
        elif reader.fields["difficulty"].match(line) or reader.fields["statement"].match(line):
            raise ExamDocumentRefused("no_level", number)      # read as prose, a question would just vanish
        else:
            for name, shape in reader.head.items():
                if found := shape.match(line):
                    if name in head:
                        raise ExamDocumentRefused("repeated_line", number)
                    head[name] = found.group(1)

    kind, course = _which(head, grammar)
    if not blocks:
        raise ExamDocumentRefused("no_questions")
    courses = [_course_of(block, course) for block in blocks]
    questions: "list[ExamQuestion]" = []
    keys: "dict[str, _Key]" = {}
    for block, its_course in zip(blocks, courses):
        question, key = reader.close(block, its_course)
        if question.id in keys:
            raise ExamDocumentRefused("repeated_question", block.line)
        questions.append(question)
        keys[question.id] = key
    return ExamDocument(kind, course, questions, keys, exit_per_course=grammar.exit_per_course)


def _which(head: "Mapping[str, str]", grammar: ExamGrammar) -> "tuple[str, Optional[str]]":
    """The kind of the exam and the course it skips, out of the line that says it."""
    if "kind" in head:
        if _normalised(head["kind"]) != _normalised(grammar.kind_exit) or "course" in head:
            raise ExamDocumentRefused("bad_kind")
        return EXIT, None
    if "course" not in head:
        raise ExamDocumentRefused("no_course")
    if not COURSE_ID_RE.fullmatch(head["course"]):
        raise ExamDocumentRefused("bad_course")
    return RELEASE, head["course"]


def _course_of(block: _Block, course: "Optional[str]") -> str:
    """The course of a question: the document's when it has one, and the question's own when it has not. Never
    both."""
    own = block.fields.get("course")
    if course is not None and own is not None:
        raise ExamDocumentRefused("bad_course", block.line)
    its = course if course is not None else own
    if its is None:
        raise ExamDocumentRefused("no_course", block.line)
    if not COURSE_ID_RE.fullmatch(its):
        raise ExamDocumentRefused("bad_course", block.line)
    return its


async def load_exams(store: Any, scope: str, persona: str, *, grammar: ExamGrammar,
                     refused_profiles: "Collection[str]", owner_key: "Callable[[str, str], str]",
                     cache: "Optional[BankCache]" = None, events: "Optional[Events]" = None) -> ExamDocuments:
    """The exams of a persona, from its documents whose title is an exam's.

    ``store``, ``owner_key`` and ``refused_profiles`` are those of
    :func:`~cogno_praxis.league.question_bank.load_banks`, and a document is refused, told and left out the
    same way, with one of :data:`EXAM_REASONS` and the number of the line. TWO documents of the same exam are
    both refused: the order of a list must not decide which one a person is graded by. Give the exams a
    ``cache`` of their own. A read that fails raises
    :class:`~cogno_praxis.league.question_bank.BankUnavailable`, which is not «there is no exam»."""
    shelf = _Shelf("exam_document", store, scope, persona, refused_profiles=refused_profiles,
                   owner_key=owner_key, events=events)
    read: "list[ExamDocument]" = []
    for document in await shelf.documents():
        if not is_exam_title(getattr(document, "title", None), grammar=grammar):
            continue
        version = shelf.served_version(document)
        if version is None:
            continue
        document_id = str(getattr(document, "id", ""))
        exam: Any = cache.get(scope, persona, document_id, version) if cache is not None else None
        if not isinstance(exam, ExamDocument):
            raw = await shelf.original(document_id, version)
            try:
                exam = parse_exam(raw.decode("utf-8-sig"), grammar)
            except UnicodeDecodeError:
                shelf.refuse("not_text")
                continue
            except ExamDocumentRefused as refused:
                shelf.refuse(refused.reason, refused.line)
                continue
            if cache is not None:
                cache.put(scope, persona, document_id, version, exam)
        read.append(exam)

    # The exam of the whole path has no course, so ``None`` is its key.
    times = Counter(exam.course for exam in read)
    for course in times:
        if times[course] > 1:
            shelf.refuse("repeated_exam")
    alone = {exam.course: exam for exam in read if times[exam.course] == 1}
    return ExamDocuments(by_course={course: exam for course, exam in alone.items() if course is not None},
                         final=alone.get(None))
