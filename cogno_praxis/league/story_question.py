"""The question about a story: which message asks for it, which question a letter answers, and when there is
another.

A league that tells a story may ask about it. A member who has read it asks for the question, gets ONE, and
answers with a letter. This is the rule around that question. The question itself, its options and the right
letter are the application's, and nothing here ever holds them::

    from datetime import datetime, timedelta, timezone
    from cogno_praxis.league import story_question

    # `proof` has the story, "cronica", and among its titles the one of the whole, "cronica da baia"
    words = story_question.StoryWords(proof=proof, whole=("cronica da baia",), beside=("faroleiro",))
    story_question.asks_for("quero a pergunta da crônica", words=words)                       # Asks.STORY
    leaf = {"question": "q-7", "asked_at": "2031-03-02T20:00:00-03:00"}
    now = datetime(2031, 3, 3, 8, tzinfo=timezone(timedelta(hours=-3)))
    story_question.open_question(leaf, now, lasts=timedelta(hours=24)).question                       # "q-7"

* :class:`StoryWords` is what is of ONE community, with its
  :class:`~cogno_praxis.league.proof_words.ProofWords`.
* :func:`asks_for` says what a message asks for, in the shapes of
  :func:`cogno_praxis.league.proof_words.told`.
* :func:`open_question`, :func:`insists` and :func:`waits` read what the application kept of a member, a
  mapping with ``question``, ``asked_at``, ``closed_at`` and ``next_day``. How long a question lasts, and how
  soon another letter is one more try at it, are arguments: no number of hours is written here.

What is kept has times in ISO 8601. One with no zone is on the clock of the time it is compared with, and what
cannot be read is a question nobody is asked. The words are Portuguese. Nothing is logged.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import NamedTuple, Optional

from cogno_praxis.league._words import either, folded
from cogno_praxis.league.networks import filler, flat
from cogno_praxis.league.proof_words import About, ProofWords, question_in, told, typed

__all__ = ["StoryWords", "Asks", "asks_for", "OpenQuestion", "open_question", "insists", "waits"]

#: The longest message of a room that is the request and nothing else.
_ALONE = 80


# ── what a message asks for ──────────────────────────────────────────────────────────────────────────

class Asks(enum.Enum):
    """What a message asks for."""

    STORY = "story"            # the question about the whole of it
    CHAPTER = "chapter"        # the one about ONE chapter, which an application may not have


#: What else a message says when it only asks. «Alguém respondeu a pergunta da história?» is talk.
_ASKING = frozenset({
    "eu", "me", "quero", "queria", "gostaria", "preciso", "pode", "poderia", "posso", "manda", "mande",
    "mandar", "envia", "envie", "enviar", "faz", "faca", "fazer", "pedir", "peco", "receber", "responder",
    "agora", "ja", "estou", "li", "ler", "terminei", "acabei", "todos", "textos", "capitulos", "insignia"})
#: How many they read, of a story that grows. It says nothing more only right before what it counts: «a
#: pergunta da história é dez» is talk.
_COUNT = re.compile(r"\b(?:cinco|seis|sete|oito|nove|dez|[5-9]|10) (?=(?:textos|capitulos)\b)")


class _Shapes(NamedTuple):
    title: "re.Pattern[str]"
    chapter: "re.Pattern[str]"
    every: "re.Pattern[str]"
    asking: "frozenset[str]"


@dataclass(frozen=True, kw_only=True)
class StoryWords:
    """What is of ONE community in the question about its story. A word is written as in ``proof``, or it is a
    ``ValueError``."""

    #: The words of the community, with the names of the story, its titles and the numbers of its chapters.
    proof: ProofWords
    #: Which of ``proof.titles`` are of the WHOLE story. Each of the others is of one chapter.
    whole: "Collection[str]"
    #: What a request may say beside «pergunta», one word each, and still be only that: the name of the badge
    #: it is for. «Quero a insígnia Faroleiro: pergunta da história».
    beside: "Collection[str]"
    _shapes: _Shapes = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.proof, ProofWords):
            raise ValueError("proof: the words of the community, as a ProofWords")
        proof, whole = self.proof, folded("whole", self.whole)
        numbers = either((*proof.chapter_numbers, *proof.chapter_count))
        if not set(whole) <= set(proof.titles):
            raise ValueError("whole: each is one of the titles of the story")
        object.__setattr__(self, "whole", whole)
        object.__setattr__(self, "beside", folded("beside", self.beside, one=True))
        object.__setattr__(self, "_shapes", _Shapes(
            title=re.compile(rf"\b(?:{either(proof.titles)})\b"),
            chapter=re.compile(rf"\b(?:capitulos?|cap) (?:{numbers})\b"),
            every=re.compile(rf"\b(?:{either(proof.story)}|(?:{either(proof.chapter_count)}) capitulos)\b"),
            asking=filler(proof.own_words).union(
                _ASKING, self.beside, *(said.split() for said in (*proof.story, *proof.chapter_count)))))


def asks_for(text: object, *, words: StoryWords, picture: bool = False, alone: bool = False
             ) -> "Optional[Asks]":
    """What a hero's message asks for, or ``None``. Its shapes are the ones
    :func:`cogno_praxis.league.proof_words.told` has for a chapter, and ``picture`` is as there: «pergunta»
    with the story or a chapter after it, or that they read it. ``alone``: only a message that IS the request,
    for a room where nobody called the assistant. One that mentions somebody is said to them.

    What the question is asked ABOUT decides, so «terminei o capítulo 2, manda a pergunta da história» asks
    for the one of the story."""
    about = told(text, words=words.proof, names=(), picture=picture)
    if about is None or about.about is not About.CHAPTER or not isinstance(text, str):
        return None
    shapes = words._shapes
    plain = flat(text) if alone else flat(
        re.sub(r"@\S+", " ", typed(text, words=words.proof, picture=picture)))
    asked = question_in(plain, words=words.proof)
    if alone and (asked is None or len(text.strip()) > _ALONE or not set(_COUNT.sub(
            "", f"{plain[:asked.start()]} {plain[asked.end():]}").split()) <= shapes.asking):
        return None
    of = asked[0] if asked is not None else plain
    titles = {title[0] for title in shapes.title.finditer(of)}
    if shapes.chapter.search(of) or titles.difference(words.whole):
        return Asks.CHAPTER
    return Asks.STORY if titles or shapes.every.search(of) else Asks.CHAPTER


# ── what is kept of a member ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OpenQuestion:
    """The question a letter was sent to: its id in the document of the application, when it was asked, and
    whether another letter, sent at the same time, answered it first."""

    question: str
    asked_at: datetime
    answered: bool = False


def _for_a_while(name: str, value: timedelta) -> timedelta:
    if not isinstance(value, timedelta) or value <= timedelta(0):
        raise ValueError(f"{name} is a time longer than nothing")
    return value


def _on_the_clock(stored: object, now: datetime) -> "Optional[datetime]":
    """The ``stored`` time on the clock of ``now``; ``None`` when it cannot be read."""
    try:
        at = datetime.fromisoformat(str(stored))
        if at.tzinfo is None or now.tzinfo is None:
            return at.replace(tzinfo=now.tzinfo)
        return at.astimezone(now.tzinfo)
    except (ValueError, OverflowError):                        # the first day there is, in a zone behind it
        return None


def open_question(kept: object, when: datetime, *, lasts: timedelta) -> "Optional[OpenQuestion]":
    """The question of ``kept`` that was open at ``when``, when a message arrived, or ``None``: there was
    none, it was answered by then, it had been there for longer than ``lasts``, or it had not been asked
    yet."""
    _for_a_while("lasts", lasts)
    if not isinstance(kept, Mapping) or not isinstance(kept.get("question"), str):
        return None
    asked_at, closed_at = (_on_the_clock(kept.get(key), when) for key in ("asked_at", "closed_at"))
    answered = kept.get("closed_at") is not None
    if (asked_at is None or not timedelta(0) <= when - asked_at <= lasts
            or answered and (closed_at is None or closed_at < when)):
        return None
    return OpenQuestion(kept["question"], asked_at, answered)


def insists(kept: object, when: datetime, *, within: timedelta) -> bool:
    """Whether a letter that arrived at ``when`` is one more try at the question they have just got wrong: no
    longer than ``within`` after that answer. It is for the application to say that there is none left today,
    and not for a model, which has the question and its options above that letter and would say whether it is
    the one."""
    _for_a_while("within", within)
    if not isinstance(kept, Mapping) or kept.get("next_day") is None:
        return False
    closed_at = _on_the_clock(kept.get("closed_at"), when)
    return closed_at is not None and timedelta(0) <= when - closed_at <= within


def waits(kept: object, now: datetime) -> bool:
    """Whether they have answered and there is no other question for them yet: ``next_day`` of ``kept`` is the
    first day, on the clock of ``now``, when they may be asked again."""
    day = _on_the_clock(kept.get("next_day"), now) if isinstance(kept, Mapping) else None
    return day is not None and now.date() < day.date()
