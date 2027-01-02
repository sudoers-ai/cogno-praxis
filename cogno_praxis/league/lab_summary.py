"""A practice lab in numbers: the rating a student gives, and the counts a team sees. Pure.

:func:`read_rating` reads a rating of 1 to 5 out of a short reply, without a model.
:func:`summarize_lab` folds the lab records of many students into counts per course and stage. It names
nobody: only courses, stages and numbers leave this module.
"""

from __future__ import annotations

import re
from typing import Any

from cogno_homeo.vocabulary.counting import NUMBER_WORDS

from cogno_praxis.textfold import fold

__all__ = ["HELP_STEPS", "read_rating", "summarize_lab"]

#: The steps of help an assistant may declare for a difficulty, from the lightest, as they are stored.
HELP_STEPS = ("dica", "explicacao", "pergunta", "demonstracao")
# The number words a rating may be written in, 1 to 5, in Portuguese and already folded. They are data: the
# language of the league's replies.
_WORD_NUMBER = {word: number for word, number in NUMBER_WORDS["pt"].items() if 1 <= number <= 5}
# The two star glyphs a rating may use.
_STARS = "\u2605\u2b50"
# A scale after the number, which is part of the rating: «/5», «de 5», «em 5», or spelled out.
_SCALE_RE = re.compile(r"^(?:/\s*(?:5|cinco)|de\s+(?:5|cinco)|em\s+(?:5|cinco))(?![0-9a-z])")
# Punctuation and spaces at the end of a reply.
_TRAILING_RE = re.compile(r"[\s.!?,;:]+$")
# What may stand between a number and a comment.
_SEPARATOR_RE = re.compile(r"[\s,;:.\-]")
# What must stand between a number that was spelled out and a comment: a space alone makes it a phrase.
_PUNCT_SEP_RE = re.compile(r"[,;:.\-]")


def _star_rating(text: str) -> int | None:
    """The rating of a text made of one to five stars and nothing else, or ``None``."""
    core = text.replace(" ", "")
    if not core or any(ch not in _STARS for ch in core):
        return None
    return len(core) if 1 <= len(core) <= 5 else None


def _leading_number(text: str) -> tuple[int | None, str, bool]:
    """The number a text opens with, as ``(value, rest, from_word)``. ``from_word`` says it was spelled out.
    A number of thousands of digits, which an int is not read from, is no number."""
    m = re.match(r"\d+", text)
    if m:
        try:
            return int(m.group()), text[m.end():], False
        except ValueError:
            return None, text, False
    m = re.match(r"[a-z]+", text)
    if m and m.group() in _WORD_NUMBER:
        return _WORD_NUMBER[m.group()], text[m.end():], True
    return None, text, False


def read_rating(text: Any) -> tuple[int | None, bool]:
    """Read a rating of 1 to 5. Returns ``(rating, has_comment)``.

    ``rating`` is ``None`` when the text is not a single clear rating: ``0``, ``7``, ``"2,5"`` and
    ``"2 ou 5"`` are refused, never rounded. ``has_comment`` says more text came with the rating, which the
    caller may want to answer."""
    if not isinstance(text, str):
        return None, False
    s = _TRAILING_RE.sub("", fold(text).strip())
    if not s:
        return None, False

    stars = _star_rating(s)
    if stars is not None:
        return stars, False

    s = re.sub(r"^nota\b[\s:.\-]*", "", s).strip()
    if not s:
        return None, False

    value, rest_raw, from_word = _leading_number(s)
    if value is None or not 1 <= value <= 5:
        return None, False

    rest = rest_raw.strip()
    if rest == "":
        return value, False

    scale = _SCALE_RE.match(rest)
    if scale is not None:
        tail = rest[scale.end():].strip()
        if tail == "":
            return value, False
        if re.search(r"\d", tail) or from_word:
            return None, False
        return value, True

    if _SEPARATOR_RE.match(rest_raw) is None:
        return None, False
    if from_word and _PUNCT_SEP_RE.match(rest_raw) is None:
        return None, False
    tail = _SEPARATOR_RE.sub("", rest, count=1).strip()
    if re.search(r"\d", tail):
        return None, False
    return value, True


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _split_key(key: Any) -> tuple[str, str] | None:
    """``"course:stage"`` as a pair, or ``None``."""
    if not isinstance(key, str) or key.count(":") != 1:
        return None
    disc, stage = key.split(":")
    if not disc or not stage:
        return None
    return disc, stage


def _stage_sort_key(stage: str) -> tuple[int, Any]:
    """Numbered stages first, in order; then the rest by name."""
    if stage.isdecimal():
        try:
            return (0, int(stage))
        except ValueError:              # more digits than an int is read from
            pass
    return (1, stage)


def _mean(values: list[int]) -> float | None:
    try:
        return round(sum(values) / len(values), 2) if values else None
    except OverflowError:               # an int too large for a float
        return None


def summarize_lab(bags: Any) -> dict[str, Any]:
    """The lab records of many students as counts per course and stage.

    Each item of ``bags`` is one student's ``{"<course>:<stage>": record}``, with ``"<course>:fim"`` for a
    course they finished. The result is ``{"disponivel", "cursos"}``. An average is ``None`` when there is
    nothing to average, or a count is too large to be averaged, and never 0. A malformed bag, key or record is left out."""
    if not isinstance(bags, list):
        bags = []

    # course -> stage -> what was counted
    courses: dict[str, dict[str, dict[str, Any]]] = {}
    started: dict[str, int] = {}
    finished: dict[str, int] = {}

    for bag in bags:
        if not isinstance(bag, dict):
            continue
        disciplines_here: set[str] = set()
        finished_here: set[str] = set()
        for key, record in bag.items():
            parts = _split_key(key)
            if parts is None:
                continue
            disc, stage = parts
            if stage == "fim":
                finished_here.add(disc)
                disciplines_here.add(disc)
                continue
            if not isinstance(record, dict):
                continue
            disciplines_here.add(disc)
            acc = courses.setdefault(disc, {}).setdefault(
                stage,
                {
                    "registraram": 0,
                    "notas": [],
                    "tentativas": [],
                    "no_teto": 0,
                    "dificuldades": 0,
                    "ajuda": dict.fromkeys(HELP_STEPS, 0),
                    "refez_sozinho": 0,
                },
            )
            acc["registraram"] += 1

            rating = record.get("nota")
            if isinstance(rating, int) and not isinstance(rating, bool) and 1 <= rating <= 5:
                acc["notas"].append(rating)

            attempts = record.get("attempts")
            if isinstance(attempts, dict):
                counts = [v for v in attempts.values() if _is_int(v)]
                if counts:
                    acc["tentativas"].append(sum(counts))

            if record.get("teto") is True:
                acc["no_teto"] += 1

            difficulties = record.get("dificuldades")
            if isinstance(difficulties, list):
                for d in difficulties:
                    if not isinstance(d, dict):
                        continue
                    acc["dificuldades"] += 1
                    help_step = d.get("ajuda")
                    if help_step in acc["ajuda"]:
                        acc["ajuda"][help_step] += 1
                    if d.get("refez") is True:
                        acc["refez_sozinho"] += 1

        for disc in disciplines_here:
            started[disc] = started.get(disc, 0) + 1
        for disc in finished_here:
            finished[disc] = finished.get(disc, 0) + 1

    listed = []
    for disc in sorted(courses.keys() | started.keys()):
        stages = []
        for stage in sorted(courses.get(disc, {}), key=_stage_sort_key):
            acc = courses[disc][stage]
            stages.append(
                {
                    "etapa": stage,
                    "registraram": acc["registraram"],
                    "notas": len(acc["notas"]),
                    "nota_media": _mean(acc["notas"]),
                    "tentativas_media": _mean(acc["tentativas"]),
                    "no_teto": acc["no_teto"],
                    "dificuldades": acc["dificuldades"],
                    "ajuda": dict(acc["ajuda"]),
                    "refez_sozinho": acc["refez_sozinho"],
                }
            )
        listed.append(
            {
                "curso": disc,
                "comecaram": started.get(disc, 0),
                "terminaram": finished.get(disc, 0),
                "etapas": stages,
            }
        )

    return {"disponivel": bool(listed), "cursos": listed}
