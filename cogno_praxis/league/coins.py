"""League coin arithmetic for a delivery — the app's integer formula, reproduced. Pure, no infra.

The Cogno awards every coin, so this is the one place the amount is computed. It reads WHAT the
delivery token records; the rate for each level — hours, the expected minutes, the per-hint
discount and the deadline — comes from the code the Cogno itself EMITTED for that level, passed
in by the caller. A level with no matching emitted code earns nothing.

A token's dates are stamped by the student's own clock, so they are untrusted: each item's date
is pinned to its level's window — not before the level opened, not after the delivery arrived —
so the clock cannot move it outside the window.

The arithmetic is integer throughout, matching the app coin for coin, so the app's preview and
the Cogno's award agree. This module stores nothing; the host keeps the balance and decides what
to credit (see :func:`new_credit`).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Iterable

from cogno_praxis.league.keys import (
    LEVEL_BY_LETTER,
    DeliveryKey,
    OpeningCode,
    discipline_token,
)

__all__ = [
    "HINTS_CAP",
    "coin_value",
    "CoinEntry",
    "CoinResult",
    "coin_credit",
    "WorkCredit",
    "new_credit",
]

HINTS_CAP = 3  # the app pays for at most this many hints; the first is free


def _time_factor(minutes: int, seconds: int) -> int:
    if minutes <= 0:
        return 100
    expected = minutes * 60
    if seconds <= expected:
        return 100
    if seconds <= 2 * expected:
        return 80
    return 60


def _deadline_factor(days_late: int) -> int:
    if days_late <= 0:
        return 100
    if days_late <= 7:
        return 75
    return 50


def coin_value(hours: int, minutes: int, hint_pct: int, hints: int, seconds: int,
               days_late: int) -> int:
    """The app's coin formula, in integers.

    ``hours``/``minutes``/``hint_pct`` are the emitted rate; ``hints`` is how many were used,
    ``seconds`` the time spent, ``days_late`` the days from the resolution to the deadline."""
    paid = max(0, min(hints, HINTS_CAP) - 1)
    base = minutes if minutes > 0 else 60
    num = (hours * base * max(0, 100 - hint_pct * paid)
           * _time_factor(minutes, seconds) * _deadline_factor(days_late))
    den = 60 * 100 ** 3
    return max(1, (2 * num + den) // (2 * den))


@dataclass(frozen=True)
class CoinEntry:
    kind: str  # "step" or "call"
    item_id: str
    level: str
    coins: int


@dataclass(frozen=True)
class CoinResult:
    entries: tuple[CoinEntry, ...]
    per_level: dict[str, int]
    total: int


def _pin(item_date: dt.date, opened_on: dt.date, arrived_on: dt.date) -> dt.date:
    """Pin an item's date to its level's window: not before the level opened, not after the
    delivery arrived. An arrival before the opening pins to the opening (the floor wins), so the
    clock cannot move it outside the window."""
    return max(min(item_date, arrived_on), opened_on)


def coin_credit(key: DeliveryKey, emitted: Iterable[OpeningCode], *,
                arrived_on: dt.date) -> CoinResult:
    """The coins a delivery earns, per item and per level.

    ``emitted`` are opening codes the Cogno issued; a level counts only when an emitted code
    MATCHES the one the token names for it — same code number, same discipline, and for the
    class or for this very hero. A step uses the beginner rate with no time or hints; a call uses
    its level's rate, the hints it used and the time it spent. Each item's date is pinned between
    its OWN level's opening (the beginner's for a step) and ``arrived_on`` before the deadline is
    measured, so work done before the level opened counts as on time."""
    disc = discipline_token(key.discipline_id)
    named = {LEVEL_BY_LETTER[ref.level_letter]: ref.number for ref in key.openings}
    by_level = {code.level: code for code in emitted
                if named.get(code.level) == code.number
                and code.discipline_token == disc
                and code.email_token in (0, key.hero)}
    entries: list[CoinEntry] = []

    beginner = by_level.get("beginner")
    if beginner is not None:
        for step in key.steps:
            if step.done and step.done_on is not None:
                when = _pin(step.done_on, beginner.opened_on, arrived_on)
                value = coin_value(beginner.hours, 0, 0, 0, 0, (when - beginner.due_on).days)
                entries.append(CoinEntry("step", step.item_id, "beginner", value))

    for call in key.calls:
        if call.state != 2 or call.resolved_on is None:
            continue
        level = LEVEL_BY_LETTER[call.item_id[0]]  # call ids always start i/j/p/s
        rule = by_level.get(level)
        if rule is None:
            continue
        when = _pin(call.resolved_on, rule.opened_on, arrived_on)
        value = coin_value(rule.hours, rule.minutes, rule.hint_pct, call.hints or 0,
                           (call.minutes or 0) * 60, (when - rule.due_on).days)
        entries.append(CoinEntry("call", call.item_id, level, value))

    per_level: dict[str, int] = {}
    for entry in entries:
        per_level[entry.level] = per_level.get(entry.level, 0) + entry.coins
    return CoinResult(entries=tuple(entries), per_level=per_level, total=sum(per_level.values()))


@dataclass(frozen=True)
class WorkCredit:
    """The outcome of a work-credit decision for one level.

    ``total`` is the accumulated coin total to stamp in the credit token (a WORK credit carries
    the running total, so the app can keep the largest it sees). ``new_coins`` is what this
    delivery adds — the total beyond what was already credited, never negative. ``emit`` is
    whether a new token is worth issuing: ``False`` when ``new_coins`` is zero (a re-read or an
    earlier delivery) and there is nothing to send."""

    total: int
    new_coins: int
    emit: bool


def new_credit(level_total_now: int, already_credited: int) -> WorkCredit:
    """The work-credit decision for a level: the accumulated total to put in the token and the
    new coins (the total beyond what was already credited, never negative). When there are no new
    coins, ``emit`` is ``False`` — no new token is issued."""
    new_coins = max(0, level_total_now - already_credited)
    return WorkCredit(total=level_total_now, new_coins=new_coins, emit=new_coins > 0)
