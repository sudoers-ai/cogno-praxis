"""The pace of the messages the league writes first, in private, to people who may not expect them: a few, a
wait, a few more, and only so many in a day.

Two workers write such messages, the check of who joins (:mod:`cogno_praxis.league.workers.reception`) and the
package of a newcomer (:mod:`cogno_praxis.league.workers.packages`). They share one pace, because it is one
number that writes them all, and the ledger is where they share it::

    from cogno_praxis.league.workers.pace import PaceRules, SendPace

    rules = PaceRules(per_day=9, pause_s=(12.0, 25.0), gap_parts=(0.8, 1.2))
    pace = SendPace(ledger, rules)
    wait = await pace.turn("scope-1", "whatsapp", ref, most=2, gap_minutes=15, now=now)
    # None: this one goes now. Otherwise how long to wait before asking again.

* **A round** has about ``most`` messages, one fewer or one more by chance, with a random wait of ``pause_s``
  between two of them.
* **Between two rounds** of a channel there is a part of ``gap_minutes``, from the first to the second of
  ``gap_parts``. Which part comes from the reference of the last message, so every pass and every process
  gets the same one, and a restart does not make it shorter.
* **A day** has ``per_day`` of them in a company, on all its channels. Every line of the ledger counts,
  whether or not the message arrived.

There is no way to leave a limit out, and none has a default. A ledger that does not answer, or that has a
line that cannot be read, raises: it is never a day with nothing sent.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.records import SENT_PACKAGE, SENT_RECEPTION_NOTICE, Sent
from cogno_praxis.league.stores import SendLedger
from cogno_praxis.league.workers._base import digest, instant, lines_of

__all__ = [
    "PaceRules", "DayFull", "Draw", "Forms", "first_messages", "left_today", "gap_end", "round_is_free",
    "fraction_of", "round_size", "pause_of", "person_digest", "had_a_first_message", "SendPace",
]

#: A number between two, by chance: ``random.uniform``, or a test's own.
Draw = Callable[[float, float], float]
#: Every way the application may have written an address of a channel down. One number may have more than one.
Forms = Callable[[str, str], Sequence[str]]


@dataclass(frozen=True)
class PaceRules:
    """The limits a company does not write itself: the messages of one day, the shortest and the longest wait
    between two of a round, in seconds, and the shortest and the longest part of the wait between two
    rounds."""

    per_day: int
    pause_s: "tuple[float, float]"
    gap_parts: "tuple[float, float]"

    def __post_init__(self) -> None:
        if type(self.per_day) is not int or self.per_day < 1:
            raise ValueError("per_day is a whole number from 1 up")
        for low, high in (self.pause_s, self.gap_parts):
            if not all(type(n) in (int, float) for n in (low, high)) or not 0 < low <= high < float("inf"):
                raise ValueError("pause_s and gap_parts are the least and the most, and the least is over 0")


class DayFull(Exception):
    """The company has written first to as many people as one day takes."""


# ── who a message was for ────────────────────────────────────────────────────────────────────────────

def person_digest(channel: str, address: str, forms: Forms) -> str:
    """How the ledger names a person: the same for every way their address is written."""
    written = forms(channel, address)
    if isinstance(written, str) or not written or not all(isinstance(form, str) and form for form in written):
        raise LeagueDataError("address_unreadable")
    return digest(min(written))


def had_a_first_message(lines: "Iterable[Sent]", person: str, forms: Forms) -> bool:
    """Whether the league already wrote first to this person, about anything, whether or not it arrived.
    ``person`` is a :func:`person_digest`."""
    return any((person_digest(line.channel, line.contact, forms) if line.kind == SENT_PACKAGE
                else line.ref.split(":")[-2]) == person for line in lines)


# ── what the ledger says ─────────────────────────────────────────────────────────────────────────────

async def first_messages(ledger: SendLedger, scope: str) -> "list[Sent]":
    """Every message the company wrote first in private. A line with no channel, day or reference, or with an
    instant that cannot be read, could hide a limit that was reached: it raises
    :class:`~cogno_praxis.league.errors.LeagueDataError`."""
    lines = [*await lines_of(ledger, scope, SENT_RECEPTION_NOTICE),
             *await lines_of(ledger, scope, SENT_PACKAGE)]
    for line in lines:
        instant(line.sent_at)
        # Who a message was for is in the reference of a notice, and in the contact of a package.
        said = (line.ref.count(":") >= 2 if line.kind == SENT_RECEPTION_NOTICE
                else bool(line.contact and line.ref))
        if not (line.channel and line.day and said):
            raise LeagueDataError("ledger_unreadable")
    return lines


def left_today(lines: "Iterable[Sent]", now: datetime, rules: PaceRules) -> int:
    """How many more messages the day takes."""
    day = now.date().isoformat()
    return rules.per_day - sum(1 for line in lines if line.day == day)


def fraction_of(ref: str) -> float:
    """A number from 0 up to 1 that is always the same for this reference."""
    return int.from_bytes(hashlib.sha256(ref.encode("utf-8")).digest()[:8], "big") / 2 ** 64


def gap_end(lines: "Iterable[Sent]", channel: str, gap_minutes: int,
            rules: PaceRules) -> "tuple[Optional[datetime], str]":
    """When the next round of a channel may start, and the reference of the last message sent there. ``(None,
    "")`` when there was none."""
    last = max(((instant(line.sent_at), line.ref) for line in lines if line.channel == channel), default=None)
    if last is None:
        return None, ""
    least, most = rules.gap_parts
    part = least + (most - least) * fraction_of(last[1])
    return last[0] + timedelta(minutes=gap_minutes * part), last[1]


async def round_is_free(ledger: SendLedger, scope: str, channel: str, gap_minutes: int, now: datetime,
                        rules: PaceRules) -> bool:
    """Whether a new round may start on this channel: the wait since the last message is over, and the day
    takes one more."""
    lines = await first_messages(ledger, scope)
    end, _ = gap_end(lines, channel, gap_minutes, rules)
    return (end is None or now >= end) and left_today(lines, now, rules) > 0


# ── the chance ───────────────────────────────────────────────────────────────────────────────────────

def round_size(most: int, draw: Draw) -> int:
    """How many messages a round has: ``most``, one fewer or one more, and never none."""
    return max(1, min(most + 1, int(draw(most - 1, most + 2))))


def pause_of(rules: PaceRules, draw: Draw) -> float:
    """The wait between two messages of a round, in seconds. A draw out of the range is held at its end."""
    low, high = rules.pause_s
    return min(high, max(low, draw(low, high)))


# ── the packages, which cannot wait inside a pass ────────────────────────────────────────────────────

@dataclass
class _Round:
    size: int
    sent: int = 0
    last: str = ""
    next_at: "Optional[datetime]" = None


class SendPace:
    """The pace for a worker that never sleeps: the wait between two messages is an instant to come back at.
    Keep one for each process, because it has the rounds that are open. A round goes on only while the last
    message of the ledger is its own, so two workers never have one each on the same channel."""

    def __init__(self, ledger: SendLedger, rules: PaceRules, *, draw: Draw = random.uniform) -> None:
        self._ledger, self._rules, self._draw = ledger, rules, draw
        self._rounds: "dict[tuple[str, str], _Round]" = {}

    async def turn(self, scope: str, channel: str, ref: str, *, most: int, gap_minutes: int,
                   now: datetime) -> "Optional[timedelta]":
        """``None``: the message ``ref`` goes now, and its place in the round is taken. Otherwise, how long to
        wait before asking again. :class:`DayFull` when the day takes no more. A restart forgets the round, so
        the next one waits for its whole time."""
        lines = await first_messages(self._ledger, scope)
        if left_today(lines, now, self._rules) < 1:
            raise DayFull
        end, last = gap_end(lines, channel, gap_minutes, self._rules)
        going = self._rounds.get((scope, channel))
        if end is None or now >= end:
            going = self._rounds[(scope, channel)] = _Round(round_size(most, self._draw))
        elif going is None or going.last != last or going.sent >= going.size:
            return end - now
        elif going.next_at is not None and now < going.next_at:
            return going.next_at - now
        going.sent, going.last = going.sent + 1, ref
        going.next_at = now + timedelta(seconds=pause_of(self._rules, self._draw))
        return None
