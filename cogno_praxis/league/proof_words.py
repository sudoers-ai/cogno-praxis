"""What a member says of a badge in a message with no link: a picture sent as proof, or the thing told in
words.

:mod:`cogno_praxis.league.networks` reads the link of a comment. Many members send none: they send a picture
of the screen, or write «I subscribed, I liked it». This module says what such a message is about, from closed
lists of words. A message that has none of these shapes is not answered from here, and goes on as before::

    from cogno_praxis.league import proof_words

    words = proof_words.ProofWords(
        picture="[photo from the contact]", media=("[file from the contact]",), own_words=("orion",),
        community=("guilda",), wide=("lanterna",), story=("cronica",), titles=("farol vazio",),
        chapter_numbers=("1", "2", "um", "dois"), chapter_count=("3", "tres"), chapter_of=("guilda",))
    proof_words.told("Orion, me inscrevi no canal", words=words, names=())      # a MISSION, of "youtube"
    proof_words.told("li o capítulo 2", words=words, names=())                  # a CHAPTER

* :class:`ProofWords` is everything that is of ONE community. It has no default, and it is checked when it is
  built. An empty collection is a community that has no such word, and it matches nothing.
* :func:`told` reads a message of a hero, before anything else is read. ``names`` is how the assistant is
  called in the room where it was written, beside ``own_words``, and ``()`` when it has no other name there.
* :func:`refused_but_ours` is wider, and :func:`answered_when_refused` wider still. They are asked AFTER a
  turn, about a message that whoever guards the conversation refused.
* :func:`typed` and :func:`burst` tell what a person typed from what a model read in what they sent. A link or
  a code that a model read in a picture is nobody's claim.
* :func:`question_in` finds what «pergunta» is about, also for :mod:`cogno_praxis.league.story_question`.

The words it knows are Portuguese, and so are the ones a community adds. Nothing is logged.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple, Optional

from cogno_praxis.league._words import either, folded
from cogno_praxis.league.networks import filler, flat, names_in
from cogno_praxis.league.scan import find_tokens

__all__ = [
    "ProofWords", "About", "Told",
    "told", "typed", "burst", "wordless", "refused_but_ours", "answered_when_refused", "question_in",
]

#: The longest caption, or message, that is read. A longer one says something else too.
_MAX = 300


class About(enum.Enum):
    """What a message with no link is about."""

    MISSION = "mission"        # the channel followed, or a video liked: nothing of it can be looked up
    BADGE = "badge"            # a badge: the comment with the code of the hero, and its link
    CHAPTER = "chapter"        # the question about a chapter, or about the whole story


@dataclass(frozen=True)
class Told:
    """What :func:`told` read."""

    about: About
    #: A key of :data:`cogno_praxis.league.networks.NETWORKS`, or ``github``. ``""``: the message does not
    #: say.
    network: str = ""


# ── the words of the language ────────────────────────────────────────────────────────────────────────

_BADGE = re.compile(r"\b(?:insignias?|badges?|missao|missoes)\b")
#: To follow an ACCOUNT. «Segui o passo a passo», or a video, is how somebody begins to tell of an error.
_JOINED = re.compile(r"\b(?:inscrevi|inscrit[oa]|inscricao|(?:segui|sigo|seguindo)"
                     r"(?! (?:(?:os?|as?|uma?|ess[ea]|est[ea]|seu|sua) )*(?:passos?|tutoria(?:l|is)|videos?"
                     r"|aulas?|episodios?|guias?|exemplos?|dicas?|conselhos?|instruc(?:ao|oes)|roteiros?"
                     r"|materia(?:l|is)|tudo|sem)\b))\b")
_LIKED = re.compile(r"\b(?:curti|curtid[oa]s?|likes?|joinha)\b")
_WROTE = re.compile(r"\b(?:comentei|comentarios?|comentad[oa])\b")
_PROOF = re.compile(r"\b(?:prints?|printei|screenshots?|capturas?|imagem|imagens|fotos?)\b")
_VIDEO = re.compile(r"\b(?:canal|videos?|episodios?|lives?|ep)\b")
_PAGE = re.compile(r"\b(?:paginas?|perfil|posts?|publicac(?:ao|oes)|capitulos?)\b")
#: Where else somebody joins, follows or comments.
_ELSEWHERE = re.compile(r"\b(?:telegram|whats ?app|zap|discord|twitch|spotify|cursos?|grupos?|newsletter|site"
                        r"|aula|vagas?)\b")
#: What somebody applies for, also on a network.
_JOB = re.compile(r"\bvagas?\b")
#: How whoever describes a picture names a like: by the button. In a caption these are other things («gostei
#: da aula»).
_BUTTON = re.compile(r"\b(?:curtir|gostei)\b")
_ADDRESS = re.compile(r"https?://|www\.", re.IGNORECASE)
_READ_IT = re.compile(r"\b(?:li|terminei|acabei|conclui)\b")
#: What may stand between «pergunta» and what it is about, one word each.
_ABOUT_WHAT = frozenset({
    "sobre", "da", "do", "de", "dos", "a", "o", "as", "os", "historia", "capitulo", "capitulos", "cap"})


# ── the words of one community ───────────────────────────────────────────────────────────────────────

class _Shapes(NamedTuple):
    """What the words of one community make of the shapes of this module."""

    label: "re.Pattern[str]"
    filler: "frozenset[str]"
    question: "re.Pattern[str]"
    #: What somebody reads: a chapter with its number, or the story.
    read: "re.Pattern[str]"
    story: "re.Pattern[str]"
    another: "re.Pattern[str]"
    ours: "re.Pattern[str]"
    wide: "re.Pattern[str]"


@dataclass(frozen=True, kw_only=True)
class ProofWords:
    """What is of ONE community in these messages. Each word is as :func:`cogno_praxis.league.networks.flat`
    leaves a text, and one that is not is a ``ValueError``: small letters without accents, and one space
    between two words."""

    #: The label that stands between a caption and what a model read in the picture, with its brackets.
    picture: str
    #: The labels of whatever else a person sends and a model reads. In the text each may say a little more
    #: before its last bracket: how many pages were read.
    media: "Collection[str]"
    #: What people call the assistant by, one word each. They say nothing.
    own_words: "Collection[str]"
    #: What the community is called. In a picture of a site, it is the page of the league.
    community: "Collection[str]"
    #: What else is enough to say that a REFUSED message was about the league, beside the names of the
    #: community, the names of the story and the words of the language.
    wide: "Collection[str]"
    #: What its story is called, and the titles in it: the one of each chapter, and the one of the whole. With
    #: no article before them: «pergunta do farol vazio» has another.
    story: "Collection[str]"
    titles: "Collection[str]"
    #: The numbers of the chapters that somebody may say they read, as people write them: «2», «dois».
    chapter_numbers: "Collection[str]"
    #: How many there are, when people say all of them: «os 3 capítulos», «os três capítulos».
    chapter_count: "Collection[str]"
    #: What a chapter may be OF and still be of the story, beside «história»: «o capítulo 2 da guilda». Of
    #: anything else it is the chapter of a book.
    chapter_of: "Collection[str]"
    _shapes: _Shapes = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ("own_words", "community", "wide", "story", "titles", "chapter_numbers", "chapter_count",
                     "chapter_of"):
            object.__setattr__(self, name, folded(name, getattr(self, name), one=name == "own_words"))
        media = self.media
        if isinstance(media, str) or not isinstance(media, Collection) or self.picture in media:
            raise ValueError("media: the labels of what is not a picture")
        labels = (self.picture, *media)
        if not all(isinstance(label, str) and re.fullmatch(r"\[[^\[\]\n]+\]", label) for label in labels):
            raise ValueError("a label is one line between brackets")
        object.__setattr__(self, "media", tuple(media))
        object.__setattr__(self, "_shapes", self._made(labels))

    def _made(self, labels: "Sequence[str]") -> _Shapes:
        numbers, count, names = self.chapter_numbers, self.chapter_count, (*self.story, *self.titles)
        # In a group that repeats, each alternative is ONE word and none is there twice: a message that can be
        # read in two ways at each word takes twice the time with each word it has.
        between = _ABOUT_WHAT.union((number for number in numbers if number.isdigit()),
                                    *(said.split() for said in (*self.story, *count)))
        every = either((*numbers, *count))
        spelt = {word for number in (*numbers, *count) for word in number.split()
                 if not word.isdigit() and word != "e"}
        begun = "|".join(re.escape(label[:-1]) for label in labels)
        return _Shapes(
            # What may follow is short: with no end to it, a text that opens many labels and closes none takes
            # the square of its length.
            label=re.compile(rf"(?:{begun})[^\]\n]{{0,60}}\]"),
            filler=filler(self.own_words),
            question=re.compile(rf"\bperguntas? (?:(?:{either(between)}) )*"
                                rf"(?:{either(names)}|capitulos?|cap)\b(?: (?:{every})\b)?"),
            read=re.compile(rf"\b(?:capitulos? (?:{either(numbers)})|{either(names)})\b"),
            story=re.compile(rf"\b(?:{either(names)})\b"),
            # A chapter OF something else, «o capítulo 3 do livro de Python»: whoever asks about that one asks
            # the persona.
            another=re.compile(rf"\b(?:capitulos?|cap)(?:(?: e)? (?:\d+|{either(spelt)}))* "
                               r"(?:de|do|da|dos|das) "
                               rf"(?!(?:historia|novo|hoje|{either(self.chapter_of)})\b)"),
            ours=re.compile(rf"\b(?:canal|{either(self.community)})\b"),
            wide=re.compile(r"\b(?:insignias?|badges?|missao|missoes|herois?|capitulo"
                            rf"|{either((*self.community, *self.story, *self.wide))})\b"))


# ── a message, and what a model read in it ───────────────────────────────────────────────────────────

def _apart(text: str, words: ProofWords) -> "tuple[str, str, str]":
    """``text``, ONE message, in three: what the person typed, the label of what they sent, what a model read
    in it."""
    label = words._shapes.label.search(text)
    return (text, "", "") if label is None else (text[:label.start()], label[0], text[label.end():])


def typed(text: str, *, words: ProofWords, picture: bool = False) -> str:
    """What the person wrote of ``text``, a message as the turn has it: of a picture, or of a document, its
    caption alone. ``picture``: something of this message was read by a model. Without it the label is what it
    looks like, a sentence that anybody can type."""
    return _apart(text, words)[0] if picture else text


def burst(text: str, parts: "Sequence[str]" = (), *, words: ProofWords, picture: bool = False
          ) -> "tuple[str, bool]":
    """The messages of ONE turn as one message, and whether a picture is in it: what the person typed in all
    of them, then what a model read in the pictures. ``parts`` are the messages that arrived together, and
    ``text`` is the turn's, which is what comes back when each of them was typed.

    Without this, the link somebody sends right after a picture is taken for something the picture shows."""
    split = [_apart(part, words) for part in parts]
    if not any(label for _said, label, _seen in split):
        return text, picture
    said = "\n".join(filter(None, (caption.strip() for caption, _label, _seen in split)))
    shown = [seen.strip() for _said, label, seen in split if label == words.picture]
    return (f"{said}\n{words.picture} " + "\n".join(shown), True) if shown else (said, False)


# ── what it is about ─────────────────────────────────────────────────────────────────────────────────

def _plain(caption: str, names: "Collection[str]") -> str:
    """``caption`` for the word lists, without a mention and without what the assistant is called by."""
    if isinstance(names, str):
        raise ValueError("names is a collection of names")
    plain = flat(re.sub(r"@\S+", " ", caption))
    for name in filter(None, map(flat, names)):
        plain = " ".join(re.sub(rf"\b{name}\b", " ", plain).split())
    return plain


def _done(plain: str) -> bool:
    return any(said.search(plain) for said in (_JOINED, _LIKED, _WROTE))


def _of(plain: str, network: str, seen: str = "") -> Told:
    """``plain`` says what was done; ``seen``, what the picture shows, only helps to tell where."""
    video = network == "youtube" or (not network and _VIDEO.search(f"{plain} {seen}"))
    if video and (_JOINED.search(plain) or _LIKED.search(plain)) and not _WROTE.search(plain):
        return Told(About.MISSION, "youtube")
    return Told(About.BADGE, network or ("youtube" if video and _WROTE.search(plain) else ""))


def question_in(plain: str, *, words: ProofWords) -> "Optional[re.Match[str]]":
    """Where ``plain``, a text as :func:`cogno_praxis.league.networks.flat` leaves it, asks for a question of
    the story: «pergunta», what it is about, and the number after «capítulo». ``None``: it asks for none."""
    return words._shapes.question.search(plain)


def wordless(text: str, *, words: ProofWords, names: "Collection[str]") -> bool:
    """Whether the picture in ``text`` came with no word of the person's own: nothing, a mention, how the
    assistant is called (``names``, as for :func:`told`), or a greeting."""
    return words.picture in text and set(
        _plain(typed(text, words=words, picture=True), names).split()) <= words._shapes.filler


def told(text: object, *, words: ProofWords, names: "Collection[str]", picture: bool = False
         ) -> "Optional[Told]":
    """What a hero's message is about, or ``None``: it has none of these shapes. ``picture``: a picture of
    this message was read. ``names``: how the assistant is called in the room, left out of what the message
    says.

    ``None`` for a message with a link, and for one with a code of the league in it: whoever reads that link
    or that code answers it."""
    if not isinstance(text, str) or not text.strip() or find_tokens(text):
        return None
    caption, label, shown = _apart(text, words) if picture else (text, "", "")
    if len(caption) > _MAX or _ADDRESS.search(caption):
        return None
    shapes, plain = words._shapes, _plain(caption, names)
    finished = _READ_IT.search(plain)
    if (shapes.question.search(plain) or finished and shapes.read.search(plain, finished.end())) and (
            shapes.story.search(plain) or not shapes.another.search(plain)):
        return Told(About.CHAPTER)
    named = names_in(plain)
    network = named[0] if len(named) == 1 else ""
    done, badge = _done(plain) and not _JOB.search(plain), _BADGE.search(plain)
    if label == words.picture:
        return _pictured(plain, flat(shown), network, done, bool(badge), shapes)
    if _ELSEWHERE.search(plain) and not network:
        return None
    if network:
        return _of(plain, network) if badge or done else None
    if len(named) > 1 and badge:
        return Told(About.BADGE)
    if done and _VIDEO.search(plain) and (_JOINED.search(plain) or _WROTE.search(plain)):
        return _of(plain, "")
    if done and _PROOF.search(plain) or badge and (_PROOF.search(plain) or done):
        return _of(plain, "")
    return None


def _pictured(plain: str, seen: str, network: str, done: bool, badge: bool, shapes: _Shapes
              ) -> "Optional[Told]":
    """The same for a caption, ``plain``, over a picture that shows ``seen``."""
    shown = names_in(seen)
    there = shown[0] if len(shown) == 1 else ""
    if set(plain.split()) <= shapes.filler:                    # the picture alone
        seen = _BUTTON.sub("curti", seen)
        if there and (_done(seen) or _BADGE.search(seen) or shapes.ours.search(seen)):
            return _of(seen, there)
        return Told(About.BADGE) if len(shown) > 1 and _BADGE.search(seen) else None
    # What was done has to show somewhere: «comentei essa linha» is a caption for a picture of anything.
    both = f"{plain} {seen}"
    somewhere = (network or there or _PROOF.search(plain) or _VIDEO.search(both) or _PAGE.search(both)
                 or _done(seen))
    if badge or done and somewhere or network and _PROOF.search(plain):
        return _of(plain if done else both, network or there, seen)
    return None


# ── after a refusal ──────────────────────────────────────────────────────────────────────────────────

def refused_but_ours(text: object, *, words: ProofWords, picture: bool = False) -> bool:
    """Whether a message that was refused was about the league after all. Only for that: a word is enough
    here, and most messages with one of them are somebody else's to answer."""
    plain = flat(text)
    named = names_in(plain)
    return bool(told(text, words=words, names=(), picture=picture) or words._shapes.wide.search(plain)
                or (picture and len(named) == 1)
                or (_done(plain) and (_VIDEO.search(plain) or _PAGE.search(plain) or len(named) == 1)))


def answered_when_refused(text: object, *, words: ProofWords, names: "Collection[str]",
                          picture: bool = False) -> bool:
    """Whether a hero whose message was refused reads an answer about the league instead: the message was
    about it (:func:`refused_but_ours`), or was a picture with no word of their own, of which nobody can say
    what it was about."""
    return refused_but_ours(text, words=words, picture=picture) or (
        picture and wordless(str(text), words=words, names=names))
