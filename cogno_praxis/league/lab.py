"""The judging of a practice lab: a question, an answer, a pasted package and a pair of certificates. Pure.

A student works through a lab with an assistant of their own and pastes the result in a private chat.
This module checks it with fixed rules, without a model and without a store:

* :func:`check_answer` judges one answer against the accepted ones, and :func:`max_attempts` says how
  many tries the question allows, out of the caller's own :class:`AttemptLimits`;
* :func:`read_package` reads the ``LAB1`` package the student pasted, and :func:`check_pair` checks the
  two certificates in it, the student's and the machine's, with their pair seal when there is one;
* :func:`choose_variation` picks the reading for the next step;
* :func:`validate_answer_sheet` checks an answer sheet before it is saved, and
  :func:`public_answer_sheet` shows it WITHOUT its answers.

A question and its accepted answers never share a structure, so a reply built from a
:class:`Question` cannot give the answer away. Every outcome is a closed code, in the bytes it is stored
in; the sentences are the caller's. A checksum only proves a certificate was typed right: whether it
belongs to the person who sent it is for the caller to check.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from cogno_praxis.league.keys import (
    LeagueKeyError,
    discipline_token,
    read_certificate,
    read_pair_seal,
)
from cogno_praxis.league.scan import parse_choice
from cogno_praxis.textfold import fold

__all__ = [
    "CHOICE", "NUMBER", "WORD", "QUESTION_KINDS",
    "RIGHT", "WRONG", "UNREADABLE", "RESULTS",
    "ADVANCED", "TECHNIQUE", "ATTENTION", "READING", "VARIATIONS",
    "CONCEPT", "COMMAND", "ENVIRONMENT", "DIFFICULTIES",
    "PACKAGE_OK", "PACKAGE_TOO_LONG", "PACKAGE_NO_MARKER", "PACKAGE_INCOMPLETE", "PACKAGE_BAD_STEP",
    "PACKAGE_RESULTS",
    "PAIR_OK", "PAIR_BAD_STUDENT", "PAIR_BAD_MACHINE", "PAIR_NOT_A_STUDENT", "PAIR_NOT_A_MACHINE",
    "PAIR_SAME_HERO", "PAIR_DAYS_DIFFER", "PAIR_DISCIPLINES_DIFFER", "PAIR_BAD_SEAL",
    "PAIR_SEAL_MISMATCH", "PAIR_RESULTS", "STUDENT_VERSIONS",
    "LabDataError", "Question", "LabPackage", "CheckedPair", "AttemptLimits",
    "read_package", "check_pair", "check_answer", "max_attempts", "choose_variation", "lab_enabled",
    "validate_answer_sheet", "count_answer_sheet", "answer_sheet_sha", "public_answer_sheet",
]

#: The kinds of question: a letter among those offered, a whole number, or a word or short phrase.
CHOICE = "escolha"
NUMBER = "numero"
WORD = "palavra"
QUESTION_KINDS = (CHOICE, NUMBER, WORD)
#: The result of judging one answer. :data:`UNREADABLE` means the text is not an answer of this kind (a
#: letter that was not offered, a text that is no number), and must not spend an attempt.
RIGHT = "certo"
WRONG = "errado"
UNREADABLE = "ilegivel"
RESULTS = (RIGHT, WRONG, UNREADABLE)
#: The readings a next step may open with.
ADVANCED = "avancado"
TECHNIQUE = "tecnica"
ATTENTION = "atencao"
READING = "leitura"
VARIATIONS = (ADVANCED, TECHNIQUE, ATTENTION, READING)
#: The categories of difficulty a package may report.
CONCEPT = "conceito"
COMMAND = "comando"
ENVIRONMENT = "ambiente"
DIFFICULTIES = (CONCEPT, COMMAND, ENVIRONMENT)
#: The result of reading a package: readable, over the size limit, without its marker, with a line
#: missing, or with a step that is not a positive number.
PACKAGE_OK = "pacote_ok"
PACKAGE_TOO_LONG = "pacote_grande"
PACKAGE_NO_MARKER = "sem_lab1"
PACKAGE_INCOMPLETE = "pacote_incompleto"
PACKAGE_BAD_STEP = "etapa_invalida"
PACKAGE_RESULTS = (PACKAGE_OK, PACKAGE_TOO_LONG, PACKAGE_NO_MARKER, PACKAGE_INCOMPLETE,
                   PACKAGE_BAD_STEP)
#: The result of checking a pair of certificates. Only :data:`PAIR_OK` accepts it.
PAIR_OK = "par_ok"
PAIR_BAD_STUDENT = "aluno_invalido"
PAIR_BAD_MACHINE = "maquina_invalida"
PAIR_NOT_A_STUDENT = "aluno_nao_e_aluno"
PAIR_NOT_A_MACHINE = "maquina_nao_e_v3"
PAIR_SAME_HERO = "mesmo_heroi"
PAIR_DAYS_DIFFER = "dias_diferentes"
PAIR_DISCIPLINES_DIFFER = "disciplinas_diferentes"
PAIR_BAD_SEAL = "selo_invalido"
PAIR_SEAL_MISMATCH = "selo_nao_confere"
PAIR_RESULTS = (PAIR_OK, PAIR_BAD_STUDENT, PAIR_BAD_MACHINE, PAIR_NOT_A_STUDENT,
                PAIR_NOT_A_MACHINE, PAIR_SAME_HERO, PAIR_DAYS_DIFFER,
                PAIR_DISCIPLINES_DIFFER, PAIR_BAD_SEAL, PAIR_SEAL_MISMATCH)
#: The certificate versions a student's half may have: 1 a discipline, 2 a title, 4 a student file.
#: Version 3 is a machine.
STUDENT_VERSIONS = (1, 2, 4)


class LabDataError(ValueError):
    """A value this module cannot work with: an unknown kind of question, or a faulty answer sheet. The
    message has the id of the question and a code, never the accepted answer."""


def lab_enabled(data: object) -> bool:
    """Whether the ``lab`` block of the configuration is switched on. It fails closed: only the boolean
    ``True`` is on."""
    d = data if isinstance(data, Mapping) else {}
    lab: Any = d.get("lab") if isinstance(d.get("lab"), Mapping) else {}
    return lab.get("enabled") is True


@dataclass(frozen=True)
class Question:
    """One question, as the judging needs it: its id, its kind and, for a choice, the letters it offers.
    The accepted answers are not here."""

    id: str
    kind: str
    options: "tuple[str, ...]" = field(default=())


@dataclass(frozen=True)
class LabPackage:
    """A package that was read. ``code`` is one of :data:`PACKAGE_RESULTS`, and on a refusal the other
    fields are empty. ``student`` and ``machine`` are the certificates as they were pasted, and they are
    left out of the ``repr``, so that a log of the package does not carry them. ``difficulties`` has the
    CATEGORIES only: the free text of those lines is dropped."""

    code: str
    student: str = field(default="", repr=False)
    machine: str = field(default="", repr=False)
    discipline: str = ""
    step: "int | None" = None
    difficulties: "tuple[str, ...]" = field(default=())

    @property
    def ok(self) -> bool:
        """Whether the package could be read."""
        return self.code == PACKAGE_OK


@dataclass(frozen=True)
class CheckedPair:
    """The verdict on a pair of certificates. ``code`` is one of :data:`PAIR_RESULTS`, and on a refusal the
    other fields are empty. ``student`` and ``machine`` are one-way hero tokens, ``student_v`` the version
    of the student's half and ``day`` the day both were closed."""

    code: str
    student: "int | None" = None
    machine: "int | None" = None
    discipline_token: "int | None" = None
    student_v: "int | None" = None
    day: "dt.date | None" = None

    @property
    def ok(self) -> bool:
        """Whether the pair was accepted."""
        return self.code == PAIR_OK


#: The longest package that is read, measured before any parsing.
_PACKAGE_MAX_CHARS = 4000
#: The line of a Markdown code fence an assistant may wrap the package in.
_FENCE_RE = re.compile(r"^\s*`{3,}.*$")
#: A difficulty line: a position, the category, and fields that are not read.
_DIFFICULTY_RE = re.compile(r"^\s*\d+\s*\|\s*([^|]*)")


def _package_lines(text: str) -> "list[str] | None":
    """The lines after the ``LAB1`` marker, without the code fences, or ``None`` without a marker."""
    plain = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in plain.split("\n") if not _FENCE_RE.match(ln)]
    for i, ln in enumerate(lines):
        if ln.strip().upper() == "LAB1":
            return lines[i + 1:]
    return None


def _value(text: str) -> str:
    """A value without the quotes or backticks an assistant may wrap it in."""
    return text.strip().strip("`'\"").strip()


def read_package(text: object) -> LabPackage:
    """Read the ``LAB1`` package a student pasted.

    A code fence, any text before the marker and CRLF line endings are accepted. The lines ``aluno:``,
    ``maquina:`` and ``disciplina:`` are required and ``etapa:`` must be a positive number. The
    certificates are returned as pasted; :func:`check_pair` judges them."""
    if not isinstance(text, str):
        return LabPackage(code=PACKAGE_NO_MARKER)
    if len(text) > _PACKAGE_MAX_CHARS:
        return LabPackage(code=PACKAGE_TOO_LONG)
    lines = _package_lines(text)
    if lines is None:
        return LabPackage(code=PACKAGE_NO_MARKER)

    fields: "dict[str, str]" = {}
    difficulties: "list[str]" = []
    for ln in lines:
        m = _DIFFICULTY_RE.match(ln)
        if m is not None:
            category = m.group(1).strip().lower()
            if category in DIFFICULTIES:
                difficulties.append(category)
            continue
        key, sep, rest = ln.partition(":")
        if not sep:
            continue
        name = key.strip().lower()
        if name in ("aluno", "maquina", "disciplina", "etapa") and name not in fields:
            fields[name] = _value(rest)

    student = fields.get("aluno", "")
    machine = fields.get("maquina", "")
    discipline = fields.get("disciplina", "")
    if not student or not machine or not discipline:
        return LabPackage(code=PACKAGE_INCOMPLETE)
    raw_step = fields.get("etapa", "")
    if not re.fullmatch(r"\d+", raw_step) or int(raw_step) < 1:
        return LabPackage(code=PACKAGE_BAD_STEP)
    return LabPackage(code=PACKAGE_OK, student=student, machine=machine, discipline=discipline,
                      step=int(raw_step), difficulties=tuple(difficulties))


def _read_cert(token: object):
    """The certificate, or ``None`` when it does not read."""
    try:
        return read_certificate(token)  # type: ignore[arg-type]
    except LeagueKeyError:
        return None


def check_pair(student: object, machine: object, discipline: object,
               seal: object = None) -> CheckedPair:
    """Check that two certificates, and the pair seal when there is one, belong together.

    The first problem found is the answer, in this order: the student's certificate must read and be a
    student's; the machine's must read and be a machine's; they must be two heroes, closed on the same day
    and of the discipline named; and the seal must read and name this very pair."""
    c_student = _read_cert(student)
    if c_student is None:
        return CheckedPair(code=PAIR_BAD_STUDENT)
    if c_student.version not in STUDENT_VERSIONS:
        return CheckedPair(code=PAIR_NOT_A_STUDENT)

    c_machine = _read_cert(machine)
    if c_machine is None:
        return CheckedPair(code=PAIR_BAD_MACHINE)
    if c_machine.version != 3:
        return CheckedPair(code=PAIR_NOT_A_MACHINE)

    if c_student.hero == c_machine.hero:
        return CheckedPair(code=PAIR_SAME_HERO)
    if c_student.closed_on != c_machine.closed_on:
        return CheckedPair(code=PAIR_DAYS_DIFFER)

    disc = c_machine.discipline_token
    from_line = discipline_token(discipline) if isinstance(discipline, str) and discipline else None
    if from_line != disc:
        return CheckedPair(code=PAIR_DISCIPLINES_DIFFER)
    if c_student.discipline_token is not None and c_student.discipline_token != disc:
        return CheckedPair(code=PAIR_DISCIPLINES_DIFFER)

    if seal is not None:
        try:
            s = read_pair_seal(seal)  # type: ignore[arg-type]
        except LeagueKeyError:
            return CheckedPair(code=PAIR_BAD_SEAL)
        if (s.student != c_student.hero or s.machine != c_machine.hero
                or s.discipline_token != disc or s.sealed_on != c_machine.closed_on
                or s.student_cert_version != c_student.version):
            return CheckedPair(code=PAIR_SEAL_MISMATCH)

    return CheckedPair(code=PAIR_OK, student=c_student.hero, machine=c_machine.hero,
                       discipline_token=disc, student_v=c_student.version, day=c_machine.closed_on)


@dataclass(frozen=True, kw_only=True)
class AttemptLimits:
    """How many tries each question allows, which is the league's to decide, so none has a default.

    ``two_options`` is for a choice between two letters, where a second try is a sure hit, and
    ``more_options`` for a longer one; ``number`` and ``word`` are for the other two kinds."""

    two_options: int
    more_options: int
    number: int
    word: int


def _as_tuple(accepted: object) -> tuple:
    """The accepted answers as a tuple. ``None``, a bool and a mapping are no answer at all, and never an
    answer that reads «None» or «True»."""
    if accepted is None or isinstance(accepted, bool) or isinstance(accepted, Mapping):
        return ()
    if isinstance(accepted, (str, bytes)) or isinstance(accepted, int):
        return (accepted,)
    if isinstance(accepted, Iterable):
        return tuple(accepted)
    return (accepted,)


# A whole number as it is written in Brazil: digits, or groups of three with «.», and cents that are
# all zero.
_INTEGER_RE = re.compile(r"^(\d{1,3}(?:\.\d{3})+|\d+)(?:,0+)?$")
#: A run of spaces, read as one in a word answer.
_SPACES_RE = re.compile(r"\s+")


def _fold_word(text: str) -> str:
    """A word answer without case, accents or doubled spaces."""
    return _SPACES_RE.sub(" ", fold(text)).strip()


def _bare_word(text: str) -> str:
    """The text without the quotes around it and the punctuation at its end."""
    return text.strip().strip("'\"`").rstrip(".!?").strip()


def _read_integer(text: object) -> "int | None":
    """The whole number in the text, or ``None``. A «R$» in front, spaces, «.» between thousands and a
    «,00» at the end are accepted. A number with more digits than an int is read from (thousands of them)
    is not one."""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if s[:2].upper() == "R$":
        s = s[2:]
    s = s.replace(" ", "")
    m = _INTEGER_RE.match(s)
    if m is None:
        return None
    try:
        return int(m.group(1).replace(".", ""))
    except ValueError:
        return None


def _accepted_integer(value: Any) -> "int | None":
    """An accepted number: a text is read the way a reply is, so «1.000» is a thousand on both sides."""
    if isinstance(value, str):
        return _read_integer(value)
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def check_answer(question: "Question", reply: object,
                 accepted: object) -> str:
    """Judge one answer. Returns one of :data:`RESULTS`.

    ``accepted`` is one accepted value or several. A letter counts only among those the question offers, a
    number is compared as a number, and a word without case, accents, doubled spaces, the quotes around it
    or the punctuation at its end. An unknown kind raises :class:`LabDataError`."""
    kind = question.kind
    accepted_t = _as_tuple(accepted)
    if kind == CHOICE:
        letter = parse_choice(reply if isinstance(reply, str) else "")
        options = {str(o).strip().upper() for o in question.options}
        if letter is None or letter not in options:
            return UNREADABLE
        return RIGHT if letter in {str(a).strip().upper() for a in accepted_t} else WRONG
    if kind == NUMBER:
        n = _read_integer(reply)
        if n is None:
            return UNREADABLE
        return RIGHT if n in {_accepted_integer(a) for a in accepted_t} else WRONG
    if kind == WORD:
        target = _fold_word(reply if isinstance(reply, str) else "")
        if not target:
            return UNREADABLE
        accepted_set = {_fold_word(str(a)) for a in accepted_t}
        if target in accepted_set or _bare_word(target) in accepted_set:
            return RIGHT
        return WRONG
    raise LabDataError(f"tipo must be one of {QUESTION_KINDS}, not {kind!r}")


def max_attempts(question: "Question", limits: AttemptLimits) -> int:
    """How many tries a question allows, out of ``limits``. An unknown kind raises :class:`LabDataError`."""
    if question.kind == CHOICE:
        return limits.two_options if len(question.options) <= 2 else limits.more_options
    if question.kind == NUMBER:
        return limits.number
    if question.kind == WORD:
        return limits.word
    raise LabDataError(f"tipo must be one of {QUESTION_KINDS}, not {question.kind!r}")


def _package_difficulties(package: object) -> "tuple[str, ...]":
    """The difficulty categories of a package given as a mapping."""
    if not isinstance(package, Mapping):
        return ()
    raw = package.get("dificuldades")
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes)):
        return ()
    return tuple(str(d).strip().lower() for d in raw)


def _hit_the_limit_before(history: object) -> bool:
    """Whether the step before ran out of tries on some question. Only the boolean ``True`` says so."""
    h = history if isinstance(history, Mapping) else {}
    return h.get("teto_na_etapa_anterior") is True


#: What a choice offers: one capital letter.
_LETTER_RE = re.compile(r"^[A-Z]$")


def _sheet_questions(data: object) -> list:
    """The questions of an answer sheet, or an empty list."""
    if not isinstance(data, Mapping):
        return []
    p = data.get("perguntas")
    return list(p) if isinstance(p, (list, tuple)) else []


def validate_answer_sheet(data: object) -> None:
    """Check an answer sheet before it is saved, and raise :class:`LabDataError` on the first fault.

    A sheet is ``{"perguntas": [...], "variacoes"?, "course_version"?}`` and a question ``{"id", "tipo",
    "opcoes"?, "aceitas"}``. The ids are unique; a choice offers capital letters and accepts some of them; a
    number accepts whole numbers; a word accepts texts that are not empty. The error names the question and
    a code, NEVER the value, so it can be shown to whoever is saving the sheet."""
    if not isinstance(data, Mapping):
        raise LabDataError("gabarito: not_a_mapping")
    questions = data.get("perguntas")
    if not isinstance(questions, (list, tuple)) or not questions:
        raise LabDataError("gabarito: no_questions")
    seen: set = set()
    for item in questions:
        if not isinstance(item, Mapping):
            raise LabDataError("gabarito: question_not_a_mapping")
        qid = item.get("id")
        if not isinstance(qid, str) or not qid.strip():
            raise LabDataError("gabarito: question_without_id")
        if qid in seen:
            raise LabDataError(f"{qid}: duplicate_id")
        seen.add(qid)
        kind = item.get("tipo")
        if kind not in QUESTION_KINDS:
            raise LabDataError(f"{qid}: unknown_type")
        accepted = _as_tuple(item.get("aceitas"))
        if not accepted:
            raise LabDataError(f"{qid}: missing_answer")
        if kind == CHOICE:
            options = item.get("opcoes")
            letters = [str(o).strip().upper() for o in options] if isinstance(
                options, (list, tuple)) else []
            if not letters or any(not _LETTER_RE.match(x) for x in letters):
                raise LabDataError(f"{qid}: bad_options")
            if any(str(a).strip().upper() not in set(letters) for a in accepted):
                raise LabDataError(f"{qid}: answer_not_in_options")
        elif kind == NUMBER:
            for a in accepted:
                if type(a) is bool:
                    raise LabDataError(f"{qid}: bad_number")
                if isinstance(a, int):
                    continue
                if not isinstance(a, str) or _read_integer(a) is None:
                    raise LabDataError(f"{qid}: bad_number")
        else:
            if any(not isinstance(a, str) or not a.strip() for a in accepted):
                raise LabDataError(f"{qid}: bad_word")


def count_answer_sheet(data: object) -> dict:
    """How many questions a sheet has, and of which kinds."""
    by_kind = dict.fromkeys(QUESTION_KINDS, 0)
    questions = _sheet_questions(data)
    for item in questions:
        kind = item.get("tipo") if isinstance(item, Mapping) else None
        if kind in by_kind:
            by_kind[kind] += 1
    return {"n": len(questions), "por_tipo": by_kind}


def answer_sheet_sha(data: object) -> str:
    """A fingerprint of the whole sheet, answers included, to tell one from another. FOR STAFF ONLY: show it
    to somebody who may read the sheet itself, and never to a student, in a room or on a public page. With
    the questions in hand, the answers of a short sheet are found by trying every one against it. That is
    why :func:`public_answer_sheet` does not carry it."""
    blob = json.dumps(data if isinstance(data, Mapping) else {},
                      sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def public_answer_sheet(data: object) -> dict:
    """The sheet without its answers: the questions, the variations and how many questions there are of each
    kind. Nothing here depends on the accepted answers: there is no answer, no fingerprint, no length and
    no count of how many a question accepts. The variations are the caller's own texts, passed on as they
    are."""
    d = data if isinstance(data, Mapping) else {}
    questions = []
    for item in _sheet_questions(d):
        if not isinstance(item, Mapping):
            continue
        pub = {"id": item.get("id"), "tipo": item.get("tipo")}
        if item.get("tipo") == CHOICE and isinstance(item.get("opcoes"), (list, tuple)):
            pub["opcoes"] = [str(o).strip().upper() for o in item["opcoes"]]
        questions.append(pub)
    out: "dict[str, Any]" = {
        "perguntas": questions,
        "variacoes": d.get("variacoes") if isinstance(d.get("variacoes"), Mapping) else {},
        "course_version": d.get("course_version")}
    out.update(count_answer_sheet(d))
    return out


def choose_variation(package: object, history: object) -> str:
    """The reading the next step opens with, one of :data:`VARIATIONS`.

    :data:`READING` when the step before ran out of tries on some question; otherwise from the difficulties
    of the package: :data:`TECHNIQUE` for a concept, :data:`ATTENTION` for a command or the environment, and
    :data:`ADVANCED` when there are none, or none that is known."""
    difficulties = _package_difficulties(package)
    if _hit_the_limit_before(history):
        return READING
    if not difficulties:
        return ADVANCED
    if CONCEPT in difficulties:
        return TECHNIQUE
    if COMMAND in difficulties or ENVIRONMENT in difficulties:
        return ATTENTION
    return ADVANCED
