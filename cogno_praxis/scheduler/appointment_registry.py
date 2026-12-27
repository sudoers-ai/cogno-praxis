"""The appointments a turn READ — ``list_appointments`` results parsed back, by id.

A held ``reschedule_appointment``/``cancel_appointment`` carries only ``appointment_id`` and the
new slot. A sentence that asks a person to confirm it has to say WHOSE appointment it is and WHEN
it was, and those facts live in the listing the turn read, never in the held call. A model may
also have picked an id that is not the contact's, so a host reads the titular from the listing
instead of trusting the sentence a model would write.

:func:`appointments_from_reads` is the reader half of the listing that
:mod:`cogno_praxis.scheduler.server` prints (``_APPT_FIELDS`` = ``time · who · host · [status] ·
id``, through :func:`cogno_praxis.render.render_block`, under a ``day`` header that carries
``(YYYY-MM-DD)``). The two live in one package so that a change to the line breaks the round-trip
twin (``tests/unit/test_appointment_registry.py``) and never a consumer in silence.

The other three compare names over the host's directory of professionals (``{host_id, name, …}``
rows). They are stricter than :mod:`cogno_praxis.scheduler.names` on purpose: that module finds the
professional a person MEANT by a loose name, and these decide whether two names already written
down are the same one, before a write.

Pure; never raises. An unreadable line is skipped, and an empty map means there is nothing to
ground a sentence on, which a caller should read as «do not hold the write».

A name is somebody else's text, and the line has a grammar. :func:`listing_cell` is the one place
where the two meet: the printer passes every free text through it, and the comparisons here do the
same to both names, so what was printed still compares equal to what was stored. Then they drop the
accents and the case (:func:`cogno_praxis.textfold.fold`): a name is the same name typed without them.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from cogno_praxis.render import SEP
from cogno_praxis.scheduler.store import VALID_STATUS
from cogno_praxis.textfold import fold

__all__ = [
    "appointments_from_reads",
    "host_id_for_name",
    "listing_cell",
    "listing_id",
    "professional_name",
    "same_person",
]

_SEP = SEP.strip()                            # split on the bare dot, strip the spaces of each cell
_ISO_RE = re.compile(r"\((\d{4}-\d{2}-\d{2})\)")
_STATUS_RE = re.compile(r"^\[[A-Z]+\]$")      # [CONFIRMED] / [PENDING] — the listing's status cell
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
_LIST_TOOL = "list_appointments"

# What a free text may not carry into a cell: the separator, every line break ``splitlines`` knows,
# a status in its brackets and a date in its parentheses. Both are the PRINTER'S marks.
_BREAKS_RE = re.compile(f"[{re.escape(_SEP)}\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
_STATUS_IN_TEXT_RE = re.compile(rf"\[({'|'.join(VALID_STATUS)})\]", re.IGNORECASE)
_DATE_IN_TEXT_RE = re.compile(r"(?<!\()\(+(\d{4}-\d{2}-\d{2})\)+")
# An appointment's id is 8 hex digits (``SchedulerService.book``), and a longer run of them holds one.
_ID_IN_TEXT_RE = re.compile(r"[0-9a-f]{8,}", re.IGNORECASE)


def listing_id(value: Any) -> str:
    """An id of the host's own catalogue as ONE cell of the listing.

    The separator and every line break become a space, ``[CONFIRMED]`` and the other statuses take
    parentheses, and ``(2026-07-20)`` loses its own. Any other text comes back with the same bytes,
    but for the spaces at its ends, so the id printed is the one a later call has to pass. Pure."""
    text = str(value or "").strip()
    flat = _BREAKS_RE.sub(" ", text)
    if flat != text:
        flat = " ".join(flat.split())
    return _DATE_IN_TEXT_RE.sub(r"\1", _STATUS_IN_TEXT_RE.sub(r"(\1)", flat))


def listing_cell(value: Any) -> str:
    """A name or a note as ONE cell of the listing: text that cannot pass for the line's grammar.

    What :func:`listing_id` does, and one thing more: a run of eight or more hex digits is hyphenated
    in fours. Eight of them are the shape of an appointment's id, and a host lets a write through when
    its id was in a read of the turn, so a name that carried one would vouch for an appointment nobody
    listed. The digits stay: ``5c7d19f2`` is printed ``5c7d-19f2``, and a telephone in a note reads
    ``9988-7766``. Pure."""
    return _ID_IN_TEXT_RE.sub(
        lambda run: "-".join(run[0][i:i + 4] for i in range(0, len(run[0]), 4)), listing_id(value))


def _row(cells: "list[str]") -> "tuple[str, dict[str, str]] | None":
    """``(appointment_id, {who, host, time})`` of one printed row, or ``None`` for any other line.

    Read from the END, where the cells are the printer's own: the id, the status before it, the
    professional before that. ``who`` is what is left after the time, so a listing printed before
    the cells were cleaned still gives the whole name."""
    if len(cells) < 2 or not _STATUS_RE.match(cells[-2]):
        return None
    left = cells[:-2]
    # the time is the first cell, or the second when the line carries its own day
    at = next((i for i, c in enumerate(left[:2]) if _TIME_RE.match(c)), -1)
    host = left.pop() if len(left) > at + 1 else ""
    who = SEP.join(left[at + 1:]) if at >= 0 else (left[-1] if left else "")
    return cells[-1], {"who": who, "host": host, "time": left[at] if at >= 0 else ""}


def appointments_from_reads(executions: Any) -> "dict[str, dict]":
    """``{appointment_id: {"who", "host", "date", "time"}}`` read from this turn's OK
    ``list_appointments`` results. ``executions`` are the turn's tool calls, each with ``tool``,
    ``ok`` and ``result``. ``date`` is the group header's ISO (carried down to the ``- `` rows
    under it) and never comes from a row; under a header with no ISO date it is ``""``. ``host`` is
    the professional's NAME on the row (the cell right before the status), which resolves the
    professional of a held reschedule, a call that carries no ``host_id``.
    A line the parser cannot place is left out. Never raises."""
    out: "dict[str, dict]" = {}
    for ex in executions or ():
        try:
            if str(getattr(ex, "tool", "") or "") != _LIST_TOOL:
                continue
            if not getattr(ex, "ok", False):
                continue
            current_iso = ""
            for raw in str(getattr(ex, "result", "") or "").splitlines():
                line = raw.strip()
                listed = line.startswith("- ")
                cells = [c.strip() for c in line[2 if listed else 0:].split(_SEP)]
                cells = [c for c in cells if c]
                if not cells:
                    continue
                row = _row(cells)
                # a day: a header of its own, or the cell before the time in a listing of one
                if not listed and (row is None or _TIME_RE.match(cells[1])):
                    m = _ISO_RE.search(cells[0])
                    current_iso = m.group(1) if m else ""
                if row is not None:
                    out[row[0]] = {**row[1], "date": current_iso}
        except Exception:      # noqa: BLE001 — a read that cannot be parsed costs no turn
            continue
    return out


def professional_name(scheduler_hosts: Any, host_id: Any) -> str:
    """The visible NAME of the bookable professional ``host_id`` in the directory
    ``scheduler_hosts`` (a list of ``{host_id, name, …}``), or ``""`` when the directory is absent
    or the id is not in it. A booking proposal names the professional from this AUTHORITATIVE
    source, never from the model. Pure; never raises."""
    hid = str(host_id or "")
    if not hid:
        return ""
    for h in scheduler_hosts or []:
        try:
            if isinstance(h, Mapping) and str(h.get("host_id") or "") == hid:
                return str(h.get("name") or "")
        except Exception:      # noqa: BLE001 — a row that cannot be read names nobody
            continue
    return ""


def host_id_for_name(scheduler_hosts: Any, name: Any) -> str:
    """The bookable ``host_id`` whose directory NAME matches ``name`` (the professional read off a
    ``list_appointments`` row), or ``""`` when the directory is absent or no professional matches.

    The reverse of :func:`professional_name`, over the same directory. Matching is EXACT on the
    normalised full token set (:func:`same_person`'s rule), never a subset, so a held reschedule's
    new slot is checked against the professional the appointment actually sits with, and a blank
    ``name`` (no line was read) resolves to nothing. Two or more bookable professionals with that
    same name, accents aside, resolve to nothing too: the line cannot tell which one the appointment
    sits with, and the first of two is a guess. Pure; never raises."""
    want = _norm_tokens(name)
    if not want:
        return ""
    found: "set[str]" = set()
    for h in scheduler_hosts or []:
        try:
            if isinstance(h, Mapping) and _norm_tokens(h.get("name")) == want:
                hid = str(h.get("host_id") or "")
                if hid:
                    found.add(hid)
        except Exception:      # noqa: BLE001 — a row that cannot be read names nobody
            continue
    return next(iter(found)) if len(found) == 1 else ""


def _norm_tokens(name: Any) -> "frozenset[str]":
    """The words of a name as they are compared: as the listing prints it, without accent or case."""
    return frozenset(t for t in re.split(r"\s+", fold(listing_cell(name))) if t)


def same_person(a: Any, b: Any) -> bool:
    """Is the appointment's titular the SAME person as the speaker? Only when their normalised
    full token sets are EQUAL — never when one is a subset of the other. Accents and case are no part
    of the comparison: «João da Silva» is «Joao da Silva».

    A shared FIRST NAME is not an identity: «Ana» is not «Ana Beatriz Quostral», and reading the
    subset as the same person would let a visitor own a stranger's booking and move it. It matters
    because a host may ask this before it holds a write, to say who the appointment belongs to: the
    vertical's own ownership check runs later, when the write does. The cost
    is a person whose DISPLAY name is a short form of their booking name («Teodulo» and «Teodulo
    Varnisk»): they are treated as NOT the owner and get a refusal instead of a write over a
    guessed identity, which is the safe side. Empty on either side is False."""
    ta, tb = _norm_tokens(a), _norm_tokens(b)
    return bool(ta) and ta == tb
