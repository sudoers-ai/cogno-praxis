"""What a message of a member looks like, for whoever watches that nobody is left without an answer.

A member sends what the app told them to send, and sometimes nothing useful comes back. To notice it,
something has to say that THIS message was a delivery, or a question to the assistant, and that it came from a
member whose turns are looked at. It is read from closed lists of words and from the codes of the league, and
decides nothing::

    from cogno_praxis.league import mission_talk

    words = mission_talk.MissionWords(
        words=("lanterna", "lanternas"), never_paid=("lanterna",), tags=("guilda",), team_roles=("ADMIN",),
        every_minutes=90, least_minutes=30, most_minutes=600)
    mission_talk.looks_like_delivery("minha lanterna", words=words, with_media=True, assistant="Orion",
                                     recent_word=False)      # True: a picture, and a word of a mission
    mission_talk.names_the_league("comprovante do pix", words=words)                             # False

* :class:`MissionWords` is what is of ONE community, with the numbers of its alerts. It has no default, and it
  is checked when it is built. :data:`MISSION_WORDS` are the words every league has.
* :func:`counts` says whose turns are looked at, and :func:`alert_settings` whether the company asked for it.
* :func:`looks_like_delivery` reads a message: a code nobody accepted, or something to show with a word of a
  mission, or the assistant called by its name.
* :func:`has_mission_word`, :func:`names_the_league` and :func:`may_call` are its parts, for whoever asks
  before looking anything up.

The words are Portuguese, English and Spanish. Nothing is logged.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from cogno_praxis.league._words import either, folded
from cogno_praxis.league.entry import STATE_ACTIVE
from cogno_praxis.league.scan import find_tokens
from cogno_praxis.textfold import fold

__all__ = [
    "MissionWords", "MISSION_WORDS", "AlertSettings", "alert_settings", "counts",
    "has_mission_word", "names_the_league", "may_call", "looks_like_delivery",
]

#: How much of a text is read. A longer one is read up to here.
_MAX_TEXT = 4000
_WORD = re.compile(r"[^\W_]+")

#: The words every league has for what its members are asked to send, in the three languages, as they are
#: compared: whole, in small letters and with no accent.
MISSION_WORDS = frozenset({
    "missao", "missoes", "insignia", "insignias", "desafio", "desafios", "tarefa", "tarefas", "entrega",
    "entregas", "comprovante", "comprovantes", "certificado", "certificados", "print", "prints", "mission",
    "missions", "badge", "badges", "challenge", "challenges", "quest", "quests", "task", "tasks",
    "assignment", "assignments", "certificate", "certificates", "screenshot", "screenshots", "proof",
    "mision", "misiones", "reto", "retos", "tarea", "tareas", "comprobante", "comprobantes", "captura",
    "capturas"})
#: The ones that nobody writes about a payment. The others are what any picture is called, or what a shop
#: sells.
_NEVER_PAID = frozenset({
    "missao", "missoes", "insignia", "insignias", "mission", "missions", "badge", "badges", "mision",
    "misiones"})

#: No letter or digit before it, and any hyphen a keyboard or a page may put in a code.
_EDGE, _HYPHEN = r"(?<![^\W_])", "[-\u2010-\u2015\u2212]"
#: A badge or an invitation, which no reader of a room takes. Read folded.
_BADGE_CODE = rf"{_EDGE}(?:brasao|afil){_HYPHEN}[a-z0-9]"
#: A hero's own code. Its body has a digit, or is six capitals: «liga-me» is a verb.
_HERO_CODE = re.compile(
    rf"{_EDGE}(?i:liga){_HYPHEN}(?:(?=[A-Za-z]*[0-9])[A-Za-z0-9]{{4,10}}|[A-Z]{{6}})(?![^\W_])")
#: What :mod:`cogno_praxis.league.scan` reads, and what may come between a short prefix and a digit.
_SCANNED = re.compile(rf"{_EDGE}(?:(?:LIGA2|CREDITO){_HYPHEN}[A-Z0-9]"
                      rf"|(?P<short>(?:OS|CERT){_HYPHEN})[A-Z0-9-]{{4}})", re.IGNORECASE)
_UP_TO_A_DIGIT = re.compile(r"([A-Z-]*)([0-9]?)", re.IGNORECASE)
#: An address: with a scheme, with ``www.``, or a domain and a path.
_LINK = re.compile(r"https?://\S|(?<![\w@./-])www\.\w"
                   r"|(?<![\w@./-])[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){0,4}\.[a-z]{2,24}/\S", re.IGNORECASE)


# ── the words of one community ───────────────────────────────────────────────────────────────────────

class _Shapes(NamedTuple):
    mission: "frozenset[str]"
    never_paid: "frozenset[str]"
    code: "re.Pattern[str]"


@dataclass(frozen=True, kw_only=True)
class MissionWords:
    """What is of ONE community in these messages, and the numbers of its alerts. What has the wrong form is a
    ``ValueError``."""

    #: Its own words for what it asks of a member, beside :data:`MISSION_WORDS`: one word each, in small
    #: letters and with no accent, in every form they are written in.
    words: "Collection[str]"
    #: Which of ``words`` nobody writes about a payment. The others say nothing in the picture of a receipt.
    never_paid: "Collection[str]"
    #: The tags its app writes in a post, without the `#`. One that only BEGINS so counts too.
    tags: "Collection[str]"
    #: The roles that run the company, in capitals: nobody is alerted about their turns.
    team_roles: "Collection[str]"
    #: Minutes between two alerts about the same person and the same thing, when the company does not say, and
    #: the least and the most it may say.
    every_minutes: int
    least_minutes: int
    most_minutes: int
    _shapes: _Shapes = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ("words", "never_paid", "tags"):
            object.__setattr__(self, name, folded(name, getattr(self, name), one=True))
        if not set(self.never_paid) <= set(self.words):
            raise ValueError("never_paid: each is one of words")
        roles = self.team_roles
        if isinstance(roles, str) or not isinstance(roles, Collection) or not all(
                isinstance(role, str) and role and role == role.strip().upper() for role in roles):
            raise ValueError("team_roles: each is a role in capitals")
        object.__setattr__(self, "team_roles", tuple(roles))
        minutes = (1, self.least_minutes, self.every_minutes, self.most_minutes)
        if not all(type(n) is int for n in minutes) or sorted(minutes) != list(minutes):
            raise ValueError("the minutes are whole and above zero, and the usual ones are within the limits")
        object.__setattr__(self, "_shapes", _Shapes(
            mission=MISSION_WORDS.union(self.words), never_paid=_NEVER_PAID.union(self.never_paid),
            code=re.compile(rf"{_BADGE_CODE}|#(?:{either(self.tags)})")))


# ── the company's switch, and whose turns count ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class AlertSettings:
    """Whether a company asked to be alerted, and how many minutes there are between two alerts."""

    enabled: bool
    every_minutes: int


def alert_settings(data: object, *, words: MissionWords) -> AlertSettings:
    """The ``student_alert`` block of the configuration of a company, ``{"enabled": true, "every_minutes":
    90}``. On by the boolean ``true`` and by nothing else; an interval that is not a whole number of minutes
    within the limits of ``words`` is the usual one."""
    block = data.get("student_alert") if isinstance(data, Mapping) else None
    if not isinstance(block, Mapping):
        return AlertSettings(False, words.every_minutes)
    minutes = block.get("every_minutes")
    if type(minutes) is not int or not words.least_minutes <= minutes <= words.most_minutes:
        minutes = words.every_minutes
    return AlertSettings(block.get("enabled") is True, minutes)


def counts(role: object, member: object, *, words: MissionWords) -> bool:
    """Is this contact a member whose turns are looked at? ``member`` is the record of the league about them,
    a mapping with their ``hero`` and a ``state`` that is active, or, as an older record has it, not there.
    Never somebody of the team, whatever record they have."""
    if not isinstance(member, Mapping) or str(role or "").strip().upper() in words.team_roles:
        return False
    hero = member.get("hero")
    return type(hero) is int and hero > 0 and (member.get("state") or STATE_ACTIVE) == STATE_ACTIVE


# ── what a message looks like ────────────────────────────────────────────────────────────────────────

def _read(text: object) -> "tuple[str, str]":
    """What is read of ``text``, and the same folded."""
    raw = text[:_MAX_TEXT] if isinstance(text, str) else ""
    return raw, fold(raw)


def has_mission_word(text: object, *, words: MissionWords) -> bool:
    """Does this message have a word of a mission, one of every league or one of this community?"""
    return not words._shapes.mission.isdisjoint(_WORD.findall(_read(text)[1]))


def names_the_league(text: object, *, words: MissionWords) -> bool:
    """Does this message name something that no payment has: the code of a badge or of a hero, or a
    mission?"""
    raw, plain = _read(text)
    if words._shapes.code.search(plain) or _HERO_CODE.search(raw):
        return True
    return not words._shapes.never_paid.isdisjoint(_WORD.findall(plain))


def may_call(text: object, *, words: MissionWords) -> bool:
    """May this message call the assistant by its name? What the last case of :func:`looks_like_delivery`
    needs besides the name, so that nobody looks a name up for plain talk."""
    return has_mission_word(text, words=words) or "?" in _read(text)[1]


def _codes(text: str) -> "list[int]":
    """Where each code of a kind the engine reads begins. One with a short prefix has a digit ahead, or it is
    prose; what is ahead of several of them is looked at once."""
    found: "list[int]" = []
    at, ahead, digit = 0, -1, False
    while m := _SCANNED.search(text, at):
        begins = m.end("short")                                # -1: its prefix is a long one
        run = _UP_TO_A_DIGIT.match(text, begins) if begins > ahead else None
        if run is not None:
            ahead, digit = run.end(1), bool(run[2])
        code = begins < 0 or digit
        found += [m.start()] if code else []
        at = m.end() if code else m.start() + 1
    return found


def _refused_code(text: str) -> bool:
    """A code of the kinds the engine reads that it does NOT accept here: cut, mistyped, or with another
    hyphen."""
    found = _codes(text)
    for begin, end in zip(found, [*found[1:], len(text)]):
        if not any(token.crc_ok for token in find_tokens(text[begin:end])):
            return True
    return False


def _in_a_row(said: "Sequence[str]", name: str) -> bool:
    wanted = " ".join(_WORD.findall(fold(name)))
    return len(wanted) > 1 and f" {wanted} " in f" {' '.join(said)} "


def looks_like_delivery(text: object, *, words: MissionWords, with_media: bool, assistant: str,
                        recent_word: bool) -> bool:
    """Does this message look like something the app told a member to send, or a question to the assistant?

    * it carries a code: a badge, an invitation, a hero's, or one of the engine's that the engine does not
      accept;
    * or there is a picture or a document (``with_media``), or a link, and a word of a mission here or, with
      ``recent_word``, in what the same person wrote there a moment ago;
    * or it calls the assistant by its name, ``assistant``, and has a word of a mission or a question mark.
      ``""`` is an assistant with no name, which nobody calls."""
    raw, plain = _read(text)
    if words._shapes.code.search(plain) or _HERO_CODE.search(raw) or _refused_code(raw):
        return True
    said = _WORD.findall(plain)
    mission = not words._shapes.mission.isdisjoint(said)
    if (mission or recent_word) and (with_media or _LINK.search(raw)):
        return True
    return (mission or "?" in plain) and _in_a_row(said, assistant)
