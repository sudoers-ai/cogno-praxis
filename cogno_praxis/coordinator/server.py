"""The ``coordinator`` (academic-schedule) vertical as a FastMCP server.

A thin MCP wrapper over :class:`CoordinatorService`. The host connects via ``cogno-mcp``, so the
EGO sees these as ordinary tools; ``confirm_swap`` is annotated destructive so the EGO holds it
for confirmation. ``build_server(service)`` is the injection seam — the host builds a service
over its Google-download :class:`SpreadsheetStore` adapter and the tenant's parsed config. The
module-level demo reads ``COGNO_COORDINATOR_RULES`` (the custom_rules text) + an in-memory sheet
for standalone runs.

RBAC: the host injects ``identity_label`` + ``role`` (its RoleScopedDispatcher) so the service
scopes a professor to their own classes; an oversight role may query anyone.

Run the demo standalone (stdio):  ``python -m cogno_praxis.coordinator.server``
"""

from __future__ import annotations

import os
import re
from typing import Callable, Mapping, Optional, Sequence

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from datetime import date

from cogno_praxis.coordinator.ics import CalendarEvent, CalendarSender
from cogno_praxis.coordinator.config import CoordinatorConfig
from cogno_praxis.coordinator.footers import unmatched_discipline_line
from cogno_praxis.coordinator.pay import render_faculty_pay_block, render_pay_block
from cogno_praxis.coordinator.seed import apply_seed
from cogno_praxis.coordinator.service import (
    ALL_PROFESSORS,
    _OVERSIGHT_ROLES,
    CalendarProposal,
    CoordinatorAccessError,
    CoordinatorConfigError,
    CoordinatorError,
    CoordinatorService,
    RECIPIENT_FROM_REGISTRY,
    _norm,
    _parse_date,
    _shown,
)
from cogno_praxis.coordinator.store import InMemorySpreadsheetStore
from cogno_praxis.coordinator.types import ClassEntry, DailyChecks, ReadReport


def _says_the_same_date(cell: str, e: ClassEntry) -> bool:
    """Is this cell just the entry's date said again?

    A tenant's sheet may spend three columns on one day — the live layout is ``Mês | Dia | Data``
    and all three carry the identical value, which reached the model as
    ``Mês: 2026-09-08 00:00:00 | Dia: 2026-09-08 00:00:00 | Data: 2026-09-08 00:00:00``. Three
    readings of one fact is noise the reader has to reconcile before it can answer, and it
    crowded out the one thing the line did NOT say: which class group the class belongs to.

    The test is the DATE, not the column name: a column is folded away only when it parses to the
    very same day (or repeats the raw string verbatim, for a date that could not be parsed at
    all). A ``Dia`` holding "Terça" is a different fact and survives; so does a second, DIFFERENT
    date. Nothing is guessed from a header."""
    if cell.strip() == e.date_str.strip():
        return True
    parsed = _parse_date(cell)
    return bool(e.when and parsed and parsed == e.when)


#: The mark a line carries when it is the discipline's LAST class (computed over the whole sheet,
#: not the asked window — see
#: :meth:`~cogno_praxis.coordinator.service.CoordinatorService.get_professor_schedule`). Contact-
#: facing like the month header above it, so Portuguese for the same reason ``_MONTH_LABELS_PT``
#: is: it is the word a professor reads on the line. Named, not inlined, so a renderer that later
#: owns the channel dressing owns this too.
_LAST_CLASS_MARK = "última aula da disciplina"


def _has_listable_content(e: ClassEntry) -> bool:
    """Does this entry carry anything a reader could use — a date, or a non-empty cell?

    An aggregated sheet keeps blank rows (no date AND no content), and ``_fmt_entry`` renders one
    as nothing but its class-group label (``Turma: DSA_33``), so an unfiltered read answered with
    dozens of those lines and buried the real classes. A row with NO date but WITH content (a
    note, an undated meeting) is still worth showing and is kept — the test is CONTENT, never the
    date alone."""
    return bool(e.date_str.strip() or any(c.strip() for c in e.cells))


def _fmt_entry(e: ClassEntry) -> str:
    """One class as a compact line: its CLASS GROUP, ONE date, then every other non-empty
    header:cell verbatim, so the model never has to guess column meaning.

    ``Turma`` leads because it is the field a professor teaching four groups needs first and the
    only one the line never had: the group is the spreadsheet's own key, the tenant's label, and
    it reached a human only inside an error message. The date follows once, normalized
    DD/MM/YYYY like the rest of the system."""
    parts: list[str] = []
    if e.sheet_key.strip():
        parts.append(f"Turma: {e.sheet_key.strip()}")
    if e.date_str.strip():
        parts.append(f"Data: {e.date_str.strip()}")
    parts += [f"{h}: {c}" for h, c in zip(e.header, e.cells)
              if c.strip() and not _says_the_same_date(c, e)]
    return " | ".join(parts) if parts else e.date_str


#: The footer a professor's OWN read carries when rows with a name like theirs were left out
#: because they could not be confirmed as theirs. It names nobody and counts nothing — either
#: would tell the reader how many similar people the sheet holds.
UNCONFIRMED_SIMILAR_LINE = (
    "(Some rows on this schedule carry a name similar to yours that could not be confirmed as "
    "yours, so they are NOT included above. Ask the administrator to check how your name is "
    "registered. Do not guess whose they are, and do not add them.)")


#: The footer a read carries when the 30-day default window held classes back. Named ONCE here so
#: a second reader can recognise it by import rather than by copying the literal — the host appends
#: a fixed "covers the next 30 days" line to any reply or held delivery built from a windowed read,
#: and that predicate matches on THIS string. `_fmt_report` is the sole writer of it; the text is
#: unchanged (byte-for-byte what the literal said), only given a name.
BEYOND_HORIZON_NOTE = (
    "(This list covers the next 30 days — this tool's default window when no period was "
    "asked for. Later classes are one argument away: call again with `month` set to the "
    "month the user names. Offer to look further ahead; do not say how many are out "
    "there.)")


def _fmt_head(report: Optional[ReadReport]) -> str:
    """The line a read owes ABOVE its classes: the ``discipline`` it was asked for and could not
    find (M6-c), or ``""``.

    The only report line that is the ANSWER rather than a note about the list. It was the first
    footer under the listing, and measured on a real read of this shape the reply listed the
    classes and dropped the miss 3 times in 5 — the contact never learned the name matched
    nothing. Written here, ahead of the list, it is the first thing the executor, the judge and
    the voice read. Every other report line stays a footer, and so does the turma miss: its
    list is EMPTY, so its "No classes found." already says it at the top."""
    if report is None or not report.unmatched_discipline:
        return ""
    # One definition, written and read back in `footers` — the host's «você quis dizer»
    # (VQD-2(a)) reads this list as a CLOSED alphabet, so every name is a JSON literal.
    return unmatched_discipline_line(report.unmatched_discipline, report.known_disciplines)


def _fmt_report(report: ReadReport, *, discipline: bool = True) -> str:
    """The footer lines a read owes the reader: what was HIDDEN, and what could not be READ.

    Both are conditional, and that is the whole design. A permanent "showing from today onward"
    would train the reader to believe things are being withheld on every turn, including the
    turns where nothing was; a permanent "all spreadsheets read" is noise. They appear when they
    are TRUE and are silent otherwise.

    **Only ONE of these lines is an incompleteness, and they must not be worded alike.** Three
    of the four are windows and filters working; ``errors`` is the one that is not.

    ``errors`` is one: a spreadsheet could not be read, so the answer really is partial and the
    reader needs to know HOW MUCH is missing. It COUNTS, deliberately.

    ``hidden_past`` is not, and neither is ``beyond_horizon`` — they are the same fact said at
    the two ends of one window. The list is whole for the window the tool chose; the window is a
    default, not a failure. So this line carries ONE BIT — *something lies outside the window,
    and here is the argument that widens it* — and never a MEASUREMENT of what is outside.

    **That distinction was bought, not designed.** The line used to quantify the outside
    ("N earlier class(es) matching this request were not listed"). It was written for the
    EXECUTOR, as the offer of a next step. But a tool result has ONE reader-facing string and no
    second channel: ``ToolResult.output`` is a single field, and the SUPEREGO judge is handed the
    same bytes verbatim inside ``<tool_output>``. So the judge read that sentence as the
    execution admitting it had left work undone. Measured over a live conversation on
    2026-09-06: of the four occurrences of one ordinary follow-up question, THREE were rejected
    by the judge, and the critiques quote this line back — "did not clarify that there are N
    previous classes not listed", and, most plainly, "included a note about omitted earlier
    classes ... which could be seen as incomplete". The note had become the accusation. Each
    rejection spent a correction round, and the loop then steered the executor into answering
    about the past instead of the question actually asked.

    A COUNT is only actionable as a deficit, and the one reader that acts on a deficit is the
    one grading completeness. A BIT plus an argument name is actionable by the executor and by
    nobody else — which is as close to addressing a single recipient as this contract allows
    (inventing a second channel is the core's business, not a skill's). The ``unmatched_turma``
    line above already speaks this way: it names the argument to change, not the size of the
    miss. Note also what this line does NOT claim: it never says the list is complete, because a
    failed spreadsheet can be cut from the SAME read and the two lines would then contradict
    each other.

    ``free_by_word`` is the one other COUNT, and it is not a window: it counts rows that ARE on
    the list (open slots whose cell carries a free-slot label as a word inside a sentence,
    ``service._is_free_by_word``), so it can be checked against the list above it and it makes
    the rule visible in the trace. It admits no deficit; it is worded as a reading."""
    lines: list[str] = []
    if report.unmatched_turma:
        known = ", ".join(report.known_turmas) or "(none configured)"
        lines.append(
            f'NO SUCH CLASS GROUP: "{report.unmatched_turma}" does not name any configured class '
            f"group. The groups are: {known}. If the request was not about a class group at all, "
            f"call again with `turma` empty — a word like \"de\" is usually a preposition, not a "
            f"group.")
    if discipline and report.unmatched_discipline:
        # A caller that writes `_fmt_head` above its list passes `discipline=False`, so the
        # line is said ONCE. Any other caller keeps it here rather than losing it.
        lines.append(_fmt_head(report))
    if report.hidden_past:
        lines.append(
            "(This list covers today onward — this tool's default window. Earlier classes are "
            "one argument away: call again with `include_past=true`, but only if the user asks "
            "about the past.)")
    if report.beyond_horizon:
        lines.append(BEYOND_HORIZON_NOTE)
    if report.unconfirmed_similar:
        lines.append(UNCONFIRMED_SIMILAR_LINE)
    if report.free_by_word:
        lines.append(
            f"({report.free_by_word} of the open slots above are written on the sheet as a "
            f"sentence that carries the free-slot label — e.g. \"reserved for a make-up class, "
            f"if needed\" — with no professor and no class named; they are open slots like "
            f"the others.)")
    if report.errors:
        detail = "; ".join(f"{e.sheet_key}: {e.message}" for e in report.errors)
        lines.append(
            f"PARTIAL RESULT — {len(report.errors)} spreadsheet(s) could not be read: {detail}. "
            f"Everything above was read normally; say which spreadsheet is unavailable.")
    return "\n".join(lines)


#: Month names for the listing header, in the contact's language.
#:
#: Portuguese, and DECLARED here rather than read from ``calendar.month_name`` — the same carve-
#: out the repo grants Portuguese domain data (the slang map, the birth-context regex): this
#: string is not internal prose, it is the text a professor reads. ``calendar.month_name``
#: answers in the SERVER's locale, which on this deployment is the container's, which is C —
#: "September" in the middle of a Portuguese reply.
#:
#: One entry per month, index = month number. Delete one and that month loses its name, which is
#: what ``test_coordinator_listing.py`` exists to catch.
_MONTH_LABELS_PT: tuple[str, ...] = (
    "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)


def _month_header(when: date) -> str:
    """``*Setembro de 2026*`` — the group header for one month, bold.

    **ONE asterisk, because WhatsApp's bold is ``*text*`` and not ``**text**``.** This shipped
    with two, on the premise that "WhatsApp and Telegram both render ``**text**``". That premise
    is false for the channel these replies actually reach a professor through: WhatsApp renders
    a single pair and passes a double pair through UNCHANGED, so every month header a contact
    received arrived with the asterisks VISIBLE. Nothing anywhere converts markup on the way
    out — not this vertical, not the host, not the gateway — so what this function writes is
    what a person reads, byte for byte.

    ``coordinator/pay.py`` had it right the whole time (``_H = "*{}*"``, with the reason in a
    comment beside it), which is the sharpest evidence available that this was a slip rather
    than a disagreement: one package, two renderers, one of them already correct.

    **This is a DRESSING, not the design.** The real answer is that a vertical emits STRUCTURE
    — grouping, order, which fields — and a GATEWAY translates it to the channel's dialect
    once, at the end, over the whole voiced text (``*x*`` on WhatsApp, ``<b>x</b>`` on Telegram,
    Markdown left alone on the web). That adapter does not exist yet, and until it does this
    single asterisk is what makes WhatsApp work. Whoever builds it should know there is an
    asterisk here waiting to be normalized, and that Telegram TOLERATES this one meanwhile.

    A month the table does not name falls back to its number rather than raising — a listing is
    not the place to discover a bad constant, and ``09/2026`` is still readable."""
    name = _MONTH_LABELS_PT[when.month] if when.month < len(_MONTH_LABELS_PT) else ""
    return f"*{name} de {when.year}*" if name else f"*{when.month:02d}/{when.year}*"


def _entry_status(e: ClassEntry, defaults: tuple[str, ...], column: str) -> str:
    """This row's status, but ONLY when it is not the ordinary one — else ``""``.

    Read by HEADER NAME (the tenant's ``COLUMN_STATUS``), never by position, and compared with
    ``_norm`` so accents and case do not decide whether a professor is warned."""
    want = _norm(column)
    if not want:
        return ""
    for h, c in zip(e.header, e.cells):
        if _norm(h) != want:
            continue
        val = c.strip()
        if not val or any(_norm(val) == _norm(d) for d in defaults):
            return ""
        return val
    return ""


def _fmt_line(e: ClassEntry, *, defaults: tuple[str, ...] = (), status_column: str = "",
              professor: bool = False,
              names: "Optional[Mapping[str, str]]" = None, time: str = "") -> str:
    """One class as the line a professor actually reads: ``08/09 · DE_09 · Bancos NoSQL``.

    Three facts, in the order the eye needs them under a header that already fixed the month:
    the DAY, the class GROUP, the DISCIPLINE. Plus the status, and only when it is not the
    ordinary one.

    **The day carries the class HOUR when the sheet records one** (``time``, canonical
    ``HH:MM``; R-T13, 2026-10-22): ``08/09 19:00 · DE_09 · Bancos NoSQL``. The hour is part of
    the DAY field, so the class group stays the middle one. It is printed because a templated
    e-mail is now filled by the persona COPYING what this line says — the classes of the month
    with their hour, as the e-mail always listed them — and a value the tool never printed is a
    value the persona would have to make up. ``""`` (a sheet with no ``COLUMN_TIME``, or a row
    whose hour cell is empty) prints the line exactly as before.

    **What this drops is the point.** The old line was ``Turma: X | Data: Y | Disciplina: Z``
    with every remaining non-empty column appended as ``Header: value`` — a label on every field
    of every row, repeating on all 33 lines the words the reader learned on the first one, and
    the year repeating under a header that just said it. The class group loses its ``Turma``
    prefix here because the header of the line beside it never needed one either.

    **The one field that comes BACK, labelled, is the professor — and only on a supervision
    list** (``professor=True``, decided by :func:`_professor_per_line`). A professor reading
    their own list is the professor on every line, so the name would be the year repeating
    under its header. A coordinator reading the master schedule is not: measured on 2026-09-22
    (turn 112) the master list came back as 128 lines of ``data · turma · disciplina`` with no
    name anywhere, and the reply said, truthfully, «não consegui associar os professores às
    turmas». The label stays on this one field because the line's other fields are bare and a
    fourth bare token reads as a status. A row whose professor cell is empty gets no part —
    nothing is written that the sheet did not.

    **The name it prints is the PERSON's, not the row's** (``names``, from
    :meth:`~cogno_praxis.coordinator.service.CoordinatorService.canonical_professor_names`).
    A schedule cell is where a name is TYPED and the identity directory is where it is
    DECLARED, and on the live turn this comes from they disagreed: the briefing printed the
    schedule's spelling, the model passed that spelling to the tool that notifies a person, the
    directory does not carry it, and the owner was asked for the full name of the professor he
    had just asked us to warn. A spelling the map does not resolve renders exactly as the sheet
    writes it, so a tenant with no faculty records reads what it always read.

    ``_fmt_entry`` above keeps the labelled form, and that is not an oversight: it renders the
    DESCRIPTION of a calendar event, where there is no listing around the line to give a bare
    field its meaning."""
    day = e.when.strftime("%d/%m") if e.when else e.date_str.strip()
    if day and time:
        day = f"{day} {time}"
    parts = [p for p in (day, e.sheet_key.strip(), e.subject.strip()) if p]
    status = _entry_status(e, defaults, status_column)
    if status:
        parts.append(status)
    if e.is_last_class:
        parts.append(_LAST_CLASS_MARK)
    if professor and e.professor.strip():
        shown = (names or {}).get(_norm(e.professor), "").strip() or e.professor.strip()
        parts.append(f"Professor: {shown}")
    return " · ".join(parts) if parts else e.date_str


def _professor_per_line(entries: list[ClassEntry], role: str) -> bool:
    """Does this list need the professor on every line? Only when the CALLER is an oversight
    role AND the list covers MORE THAN ONE professor — both, because either alone is a list
    that already answers "whose class is this". A non-oversight caller is pinned to their own
    name by ``_visible``, so their list is theirs whatever it contains; an oversight list of one
    professor (``professor=<name>``) is that person's, and renders byte for byte as before."""
    if role.upper() not in _OVERSIGHT_ROLES:
        return False
    return len({_norm(e.professor) for e in entries if e.professor.strip()}) > 1


def _status_args(svc: CoordinatorService) -> dict:
    """The tenant's sheet vocabulary for a line, as the keyword arguments the listing takes: its
    status labels (``defaults``, ``status_column``) and how to read a class's HOUR (``time_of``,
    :meth:`~cogno_praxis.coordinator.service.CoordinatorService.entry_time` — ``""`` for a sheet
    with no ``COLUMN_TIME``).

    One reader of ``cfg`` instead of six: the six read tools all render the same lines, and a
    seventh arriving later must not have to remember to pass this. The host's out-of-process
    daily sweep splats it into :func:`daily_checks_text` too (the public door below), so the
    hour reaches that digest with no change on its side."""
    return {"defaults": svc.cfg.status_default_labels, "status_column": svc.cfg.column_status,
            "time_of": svc.entry_time}


def _canonical_names(svc: CoordinatorService, entries: list[ClassEntry],
                     role: str) -> "Optional[Mapping[str, str]]":
    """The spelling each professor in ``entries`` should be SHOWN under — ``None`` when this
    listing names nobody.

    The gate is :func:`_professor_per_line`, the very predicate that decides whether a name is
    printed at all: a professor's own list is theirs and carries no name, so it resolves
    nothing and renders byte for byte as it always did. Only a supervision list over more than
    one professor asks, and it asks the service
    (:meth:`~cogno_praxis.coordinator.service.CoordinatorService.canonical_professor_names`),
    which is where the rule lives.
    """
    if not _professor_per_line(entries, role):
        return None
    return svc.canonical_professor_names(entries)


def _listing(svc: CoordinatorService, entries: list[ClassEntry], *, empty: str,
             report: Optional[ReadReport] = None, role: str = "") -> str:
    """One read tool's answer: :func:`_fmt_list` over the tenant's status vocabulary and the
    CANONICAL spelling of every professor it names.

    The six read tools render through this one door for the same reason they already share
    :func:`_status_args` — a seventh arriving later must not have to remember either of them,
    and a listing that forgot the names would hand the next reader a spelling the identity
    directory does not carry, which is the measured defect this exists for.
    """
    return _fmt_list(entries, empty=empty, report=report, role=role,
                     names=_canonical_names(svc, entries, role), **_status_args(svc))


def _hour_order(entries: list[ClassEntry], times: "Mapping[int, str]") -> list[ClassEntry]:
    """``entries`` with each run of classes on the SAME date ordered by hour — a class with no
    hour after the timed ones of its day, ties in their order. Nothing moves across dates: the
    order the caller handed over between days is kept, whatever it was."""
    out: list[ClassEntry] = []
    i = 0
    while i < len(entries):
        j = i + 1
        if entries[i].when is not None:
            while j < len(entries) and entries[j].when == entries[i].when:
                j += 1
        out += sorted(entries[i:j], key=lambda x: times.get(id(x)) or "99:99")
        i = j
    return out


# A contact detail written INSIDE a declared cell — an e-mail, a phone (with its optional
# country/area code), a number written with a leading ``+``, or a wa.me link — so a group grid can
# scrub one from the professor/discipline/status/date it prints. The phone branch needs the 4-to-5
# then 4 digit TAIL of a real number (``\d{4,5}`` then a separator then ``\d{4}``), so an hour
# ``19:00``, a date ``20.07.2026``, a term ``2026/2`` and a room ``Sala 302`` are left whole. The
# phone branch never STARTS inside an hour, a date or another number, so a legitimate number written
# right before a phone (``Sala 302 98765-4321``, ``19:00 98765-4321``) survives; two four-digit years
# in a row (``2025-2026``) read as a span of academic years, not a phone, and are kept. A number
# written with a ``+`` and a wa.me link (in any case) each come out WHOLE through their own branch,
# the ``+`` branch stopping before an hour or a ``(2026)`` written after it. The e-mail branch is
# ``local@host``.
_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*"                                   # e-mail
    r"|(?i:(?:https?://)?wa\.me/\+?\d+)"                              # wa.me link, any case, whole
    r"|\+\d{1,3}(?:[\s.()-]*\d){6,}(?![\d:)])"                        # "+" number, whole; stops before 19:00 / (2026)
    r"|(?<!\d)(?<!\d[:.])"                                            # never start inside 19:00, 20.07 or a number
    r"(?:(?:\+|00)?55[\s.-]?)?"                                       # country code
    r"(?:\(?\d{2}\)?[\s.-]?)?"                                        # area code
    r"(?!(?:19|20)\d\d[\s.-](?:19|20)\d\d(?!\d))"                     # two years in a row are not a phone
    r"(?:9[\s.-]?\d{4}|\d{4,5})[\s.-]?\d{4}(?!\d)")                   # the number

# Run ONLY on a field a contact was actually cut from: trim the punctuation that joined the detail
# on (`` - ``, `` / ``), and drop a bare ``()`` left where one sat between brackets. Neither touches
# a field no contact was cut from, so a declared cell that legitimately ends in ``)`` or carries a
# trailing ``:`` (``Machine Learning (EAD)``, ``Revisão:``) keeps every character. Note ``)`` is
# NOT in the tail set — only an EMPTY pair is removed, never a closing bracket with content.
_CONTACT_TAIL = re.compile(r"[\s\-–—/|,;(]+$")
_CONTACT_EMPTY_BRACKETS = re.compile(r"\([\s\-–—/|,;:]*\)")


def _strip_contact(line: str, keep: "tuple[str, ...]" = ()) -> str:
    """One rendered line with any contact detail taken out of each « · » field, and a field left
    with nothing but its label (``Professor:``) or nothing at all dropped whole.

    The group grid a whole room reads prints declared cells verbatim, and a secretary may have
    typed an e-mail or a phone into one (into the professor cell, or appended to the discipline);
    this removes it WITHOUT inventing a field the sheet never had. It runs per field so a contact
    in one never eats the next. Trimming and dropping run ONLY where a contact was actually cut,
    so a cell that merely ends in ``)`` or ``:`` keeps every character; a field named in ``keep``
    (the class-group key, which may itself read like a number — ``Turma 2025-2026``) is passed
    through untouched."""
    kept: list[str] = []
    for field in line.split(" · "):
        if field in keep:
            kept.append(field)
            continue
        cleaned = _CONTACT.sub("", field)
        if cleaned != field:                     # trim/drop ONLY where a contact was cut
            cleaned = re.sub(r"\s{2,}", " ", _CONTACT_TAIL.sub("", _CONTACT_EMPTY_BRACKETS.sub("", cleaned))).strip()
            if not cleaned or cleaned.endswith(":"):
                continue
        kept.append(cleaned)
    return " · ".join(kept)


def _fmt_list(entries: list[ClassEntry], *, empty: str,
              report: Optional[ReadReport] = None,
              defaults: tuple[str, ...] = (), status_column: str = "", role: str = "",
              names: "Optional[Mapping[str, str]]" = None,
              time_of: "Optional[Callable[[ClassEntry], str]]" = None,
              professor: "Optional[bool]" = None,
              undated_declared: bool = False, strip_contact: bool = False) -> str:
    """The listing: classes grouped under a bold month header, in date order.

    ``role`` is the CALLER's, and it decides one thing: whether each dated line names its
    professor (:func:`_professor_per_line` — oversight caller, more than one professor in the
    list). Absent, or any non-oversight role, renders exactly what it always rendered.

    ``names`` is the SPELLING each professor is shown under (:func:`_canonical_names`); it is
    read only where a line names one at all.

    ``time_of`` reads a class's HOUR (:func:`_status_args`); with it, each dated line carries the
    hour the sheet records and the classes of one day are listed by hour (:func:`_hour_order`),
    the order a templated e-mail has always listed them in. Without it — or on a sheet with no
    hour — the listing is the one it always was, byte for byte.

    The last three keywords are the GROUP-GRID mode (:func:`_fmt_group_schedule`), each defaulting
    to the listing's own behaviour so the six read tools render byte for byte as before:
    ``professor`` forces the name onto every line rather than asking ``role`` (``None`` keeps the
    role rule); ``undated_declared`` draws an undated row through :func:`_fmt_line` (declared
    columns only) and keeps it only when a DECLARED field carries something, instead of the
    :func:`_fmt_entry` fallback that prints every remaining cell; ``strip_contact`` scrubs a
    contact detail a declared cell happens to hold (:func:`_strip_contact`).

    **This function is not adding a shape — it is refusing to destroy one.** Measured on the
    box's own turns for 2026-09-06: handed the flat labelled block, the executor's own draft came
    back grouped by month, bold, one line per class, and had even folded four same-discipline
    dates onto one line. Nothing asked it to; that is simply what this data wants to look like.
    Then the voicer discarded that draft's shape and reproduced the flat block instead, because
    ``limits.txt`` told it the raw tool output IS the expected format. The model was right and
    the prompt overruled it. Rendering the shape HERE is what makes the instruction and the
    result the same thing, so nothing downstream has to choose between them.

    Entries whose date could not be parsed keep the labelled ``_fmt_entry`` form and go last,
    with no header of their own: the read deliberately never hides what it cannot date, and a
    row that reached here without a month is exactly the row whose every column is worth
    showing."""
    if not entries:
        body = empty
    else:
        chunks: list[str] = []
        current: Optional[tuple[int, int]] = None
        named = _professor_per_line(entries, role) if professor is None else professor
        times: "dict[int, str]" = (
            {id(e): time_of(e) for e in entries if e.when is not None} if time_of else {})
        if any(times.values()):
            entries = _hour_order(entries, times)
        for e in entries:
            if e.when is None:
                if undated_declared:
                    # The group grid draws an undated row through _fmt_line too, and keeps it only
                    # when a DECLARED field carries something — an undated row whose only content
                    # is an undeclared cell (an e-mail column) is no line at all, not a bare group
                    # label. It falls through to the shared render below, with no month header.
                    if not (e.date_str.strip() or e.subject.strip() or e.professor.strip()):
                        continue
                else:
                    if not _has_listable_content(e):   # a blank row is nothing to list
                        continue
                    chunks.append(f"- {_fmt_entry(e)}")
                    continue
            else:
                key = (e.when.year, e.when.month)
                if key != current:
                    chunks.append(("\n" if chunks else "") + _month_header(e.when))
                    current = key
            line = _fmt_line(e, defaults=defaults, status_column=status_column,
                             professor=named, names=names, time=times.get(id(e), ''))
            if strip_contact:
                line = _strip_contact(line, keep=(e.sheet_key.strip(),))
            chunks.append(f"- {line}")
        body = "\n".join(chunks)
    head = _fmt_head(report)
    if head:
        body = f"{head}\n\n{body}"
    footer = _fmt_report(report, discipline=False) if report else ""
    return f"{body}\n\n{footer}" if footer else body


def _fmt_group_schedule(svc: CoordinatorService, entries: list[ClassEntry], *, empty: str,
                        report: Optional[ReadReport] = None) -> str:
    """A CLASS GROUP's schedule — :func:`_fmt_list` in GROUP-GRID mode: every row (dated or not)
    drawn through :func:`_fmt_line`, the professor NAMED on each, and any contact detail a
    declared cell happens to hold scrubbed (:func:`_strip_contact`).

    **This renderer never reaches ``_fmt_entry``, and that is the whole safety property.** The
    listing falls back to ``_fmt_entry`` — every remaining non-empty cell as ``Header: value`` —
    for a row it cannot date; that was the shape that copied a sheet's e-mail/phone column onto
    the line and is why a class group's grid was held out of a room. Here EVERY row is DECLARED
    COLUMNS ONLY (``COLUMN_DATE``/``COLUMN_TIME``/``COLUMN_SUBJECT``/``COLUMN_PROFESSOR`` and an
    exceptional status), never a cell the sheet merely happens to hold; and even a value typed
    INTO one of those cells that looks like an e-mail or a phone is removed before the line is
    shown. The professor is always named (``professor=True``): a group grid says who teaches, and
    the name is declared data; the e-mail and phone beside it in the sheet are not and never reach
    the line. An undated row kept only when a declared field carries something."""
    return _fmt_list(
        entries, empty=empty, report=report,
        names=(svc.canonical_professor_names(entries) if entries else None),
        professor=True, undated_declared=True, strip_contact=True,
        **_status_args(svc))


#: The section labels of a daily check, in the order a professor needs them: what is happening
#: NOW, then what closes today, then what closes later, then the one nudge that is time-boxed to
#: today. Constants rather than sentences built at the call site — the assembly below picks
#: from this table and adds nothing of its own.
_DAILY_SECTIONS: "dict[str, str]" = {
    "classes": "TODAY'S CLASSES",
    "due_today": "GRADE/ATTENDANCE DEADLINES — the grace window closes TODAY",
    "due_ahead": "GRADE/ATTENDANCE DEADLINES — still inside the window",
    "due_none": "GRADE/ATTENDANCE DEADLINES",
    "ibope": "SURVEY (IBOPE) REMINDER — a discipline's LAST class is today",
}


#: What an EMPTY day says — one sentence, and a named one for the same reason the section labels
#: are named: it is wording, so a renderer will eventually own it, and a test that pinned the
#: English instead of the fact would break on a translation that changed nothing.
_DAILY_NOTHING = (
    "Nothing today: no classes, no grade/attendance deadline inside its window, no survey "
    "reminder. That is a complete answer — say it plainly and do not go looking for something "
    "to report.")


def _daily_checks_text(dc: DailyChecks, *, report: Optional[ReadReport] = None,
                       defaults: tuple[str, ...] = (), status_column: str = "",
                       role: str = "",
                       names: "Optional[Mapping[str, str]]" = None,
                       time_of: "Optional[Callable[[ClassEntry], str]]" = None) -> str:
    """The three answers of one day, ASSEMBLED — it renders no line of its own.

    **This is deliberately not a formatter.** Every line here comes out of ``_fmt_list``, the
    same function the other six read tools render with, called once per section under a label
    from :data:`_DAILY_SECTIONS`. No new line shape, no new grouping, no second way to print a
    class — so a channel-aware renderer arriving later replaces THIS function and the four
    labels, and nothing else in the vertical has to move.

    **An empty section is a SENTENCE, never a bare header.** ``_fmt_list`` already answers an
    empty list with its ``empty`` string, which is the mechanism that keeps "nothing today"
    from reaching a model as a header with a void under it — a void is the shape a model fills
    in from memory. And a day that is empty in ALL of them is said ONCE: four sentences saying
    nothing four ways is how "you have nothing today" stops reading as an answer.

    ``names`` is the spelling each professor is shown under, for the sections that name one
    (:func:`_canonical_names`). It is a keyword with a default because this function is a
    PROMISED public name the host's out-of-process sweep calls — a professor's own digest names
    nobody, passes nothing, and renders exactly as it does today. ``time_of`` is the same kind of
    keyword: :func:`_status_args` carries it, so the lines gain the class hour wherever the
    sheet records one; a caller that does not pass it renders as before.

    The deadline sections are two because the DATA is two — a window closing today cannot wait
    and a window with days left can. The per-deadline day COUNT is on
    :attr:`~cogno_praxis.coordinator.types.DeadlineDue.days_left` and is deliberately not
    rendered here: which of "vence hoje" and "faltam 6 dias" a channel says, and how, is
    presentation, and it lands with the renderer.
    """
    footer = _fmt_report(report) if report else ""
    if dc.empty:
        return f"{_DAILY_NOTHING}\n\n{footer}" if footer else _DAILY_NOTHING

    def section(key: str, entries: list[ClassEntry], *, empty: str) -> str:
        return _DAILY_SECTIONS[key] + "\n" + _fmt_list(
            entries, empty=empty, defaults=defaults, status_column=status_column, role=role,
            names=names, time_of=time_of)

    blocks: list[str] = [section("classes", dc.classes_today, empty="No classes today.")]
    for key, group in (("due_today", dc.due_today), ("due_ahead", dc.due_ahead)):
        if group:                             # `empty` is unreachable while the group is non-empty
            blocks.append(section(key, [d.entry for d in group], empty=""))
    if not dc.deadlines:
        blocks.append(section(
            "due_none", [],
            empty="No discipline is inside the grade/attendance window today."))
    blocks.append(section(
        "ibope", dc.ibope_today,
        empty="No discipline has its last class today — no survey reminder."))
    body = "\n\n".join(blocks)
    return f"{body}\n\n{footer}" if footer else body


# -- the PUBLIC door of the daily digest -------------------------------------------------
#
# ``cogno-host``'s ``workers/sofia_daily.py`` renders the professor's daily digest OUT of
# process -- a sweep, not a turn, so it never goes through ``build_server`` -- and until now it
# reached in and imported ``_daily_checks_text`` and ``_status_args`` by their private names.
#
# **A ``_`` name is this library promising nothing.** The host pins us by commit SHA, so an
# ordinary rename here is a refactor we are entitled to make, and the host PR that bumps the
# pin does not touch the import that breaks. What it costs there is not a red build: that
# import sits inside a per-tenant ``except Exception``, which logs the TENANT and never the
# cause -- so every professor silently stops being messaged and the sweep still exits 0.
#
# So the two names are promised. They are ALIASES rather than renames on purpose: the two
# definitions above and the six call sites in ``build_server`` are untouched, so this commit
# adds a promise and moves no code (0 lost / 0 gained under ``refactor_digest --by symbol``,
# but for the two new assignments and the two new ``__all__`` entries). The private names stay
# valid for a consumer pinned to an older revision -- and this comment is what a future
# refactor of either function has to read before renaming it: **the promise is the public
# name**, and an alias that stops pointing at a real implementation is the same silence in a
# new place.
daily_checks_text = _daily_checks_text
status_args = _status_args


def _calendar_proposal_text(p: CalendarProposal,
                            report: Optional[ReadReport] = None) -> str:
    """The question a calendar send owes the professor, GROUNDED in what was just read.

    Every number in it came out of the read: the COUNT is the events that were built, the
    ADDRESS is the one the send would resolve, the PERIOD is the filter that was actually
    applied. Nothing is passed through from the caller's arguments, and nothing is filled in
    when the read did not produce it — a proposal that names a month nobody filtered by, or
    rounds a count, gets an agreement to something other than what arrives.

    **The period clause is CONDITIONAL for exactly that reason.** A request with no month, or
    with a word the resolver could not read as one, filtered by no period at all; the sentence
    then says how many classes and where, and claims no period. The alternative — echoing the
    caller's string — is how "as aulas de outubro" would be proposed as October over a read
    that never filtered.

    It deliberately does NOT start with the ``SENT:`` marker the rest of the system reads as
    proof an e-mail left (``prompts/limits.txt``, ``prompts/voice.txt``): nothing was sent, and
    that marker is how every layer downstream tells the two apart. What it carries instead is a
    ``PROPOSAL:`` marker of its own, and the three facts live on THAT ONE LINE, adjacent.

    **The single line is a defence, not a layout choice.** This text is not what the contact
    reads — a voicer rewrites it first, and on 2026-09-06 that rewrite is exactly where the
    month was lost: the executor's own draft said "1 aula de setembro / 08/09/2026" and the
    reply that reached the professor announced OCTOBER, lifted out of a listing given six turns
    earlier. A count in one sentence and a period in another are two things to re-attach, and a
    re-attachment can go to the wrong list. Glued into one short line they are one fact to copy,
    which is the hardest shape to deform. Nothing here can guarantee the voicer copies it; what
    it can do is make copying the easy path and splitting the deliberate one.
    """
    period = f" of {p.period}" if p.period else ""
    lines = ["NOT SENT — no e-mail has left.",
             f"PROPOSAL: {p.count} class(es){period} → {p.recipient}{_source_clause(p)}",
             "Put THAT ONE LINE to the user, the three facts together and unchanged: the count, "
             "the period and the address are a single fact. Splitting them across sentences, or "
             "taking any of them from an earlier listing in this conversation, is how a period "
             "comes to belong to another month's classes. The classes it covers:"]
    lines += [f"  - {_fmt_event(e)}" for e in p.events]
    if p.dropped:
        lines.append(f"({p.dropped} class(es) carry a date this system could not read and would "
                     f"be left out of that count.)")
    lines.append(
        "Only after an explicit yes, call send_schedule_to_calendar with the SAME "
        "professor/month/turma. NOTHING has been sent by this call.")
    footer = _fmt_report(report) if report else ""
    body = "\n".join(lines)
    return f"{body}\n\n{footer}" if footer else body


def _source_clause(p: CalendarProposal) -> str:
    """Where the address came from — said ONLY when it is the institution's registry (P5).

    The professors tab and the caller's own address are the sources this proposal always had,
    and their text is the text of before, byte for byte. The registry is the fallback a
    coordinator did not choose: the professor recorded no address for calendars, and the one
    used is the address they signed in with. A person agreeing to the send has to know that, so
    it rides ON the proposal line, beside the address it qualifies — the line the reply relays
    whole — rather than on a line of its own the voice may leave out.
    """
    if p.source != RECIPIENT_FROM_REGISTRY:
        return ""
    return (f" (from the Cogno registry — the professors tab has no address for "
            f"{p.target or 'this professor'})")


def _fmt_event(e: CalendarEvent) -> str:
    """One entry a proposal lists, read off the calendar EVENT rather than the sheet row.

    The event is what would actually be created, and it already carries the line a schedule
    read writes (``describe`` renders ``_fmt_entry`` into its description), so the proposal and
    the listing the professor saw a turn earlier read alike instead of being two formats for
    one fact. With no ``describe`` there is still a summary and a day — never nothing, because
    a proposal that lists blank rows is a proposal a person cannot check."""
    return e.description.strip() or f"{e.summary} — {e.day.strftime('%d/%m/%Y')}"


def _fmt_professors(rows: list[dict[str, str]], *, report: Optional[ReadReport] = None) -> str:
    """Faculty records as compact verbatim lines (every non-empty field:value)."""
    body = ("\n".join("- " + " | ".join(f"{k}: {v}" for k, v in r.items() if v.strip())
                      for r in rows) if rows else "No faculty records found.")
    footer = _fmt_report(report) if report else ""
    return f"{body}\n\n{footer}" if footer else body


def build_server(service: Optional[CoordinatorService] = None, *,
                 name: str = "cogno-coordinator",
                 sender: Optional[CalendarSender] = None,
                 sender_for: "Optional[Callable[[], Optional[CalendarSender]]]" = None,
                 tz_name: Optional[str] = None) -> FastMCP:
    """Build a FastMCP server bound to a service (inject a Sheets-backed one in prod/tests).

    **The calendar mailer is chosen when a tool is CALLED, not when this function runs.** There
    are two seams and they answer two different questions. ``sender`` is one fixed mailbox — a
    host that has already resolved the tenant's, a test that wants a recorder. ``sender_for`` is
    a callable asked on every calendar tool call, which is what a process serving more than one
    tenant needs: the mailbox is a function of WHOSE turn this is, and a value captured here
    would answer for whoever happened to be first. Passing both raises: two seams disagreeing
    about which mailbox this server sends from is the one thing neither can detect.

    Neither → :func:`_demo_sender`, also asked per call, which resolves whatever THIS tenant
    declared. When that is ``None`` the calendar tool refuses honestly and sends nothing — the
    deliberate behaviour of a tenant that declared no mailbox, and now also of a tenant on a box
    that has one it did not ask for.

    ``tz_name`` is the tenant's zone NAME for the exported events' ``TZID``; ``None`` reads
    ``COGNO_COORDINATOR_TZ`` (the host stamps it from its own ``tenant_tz``). Absent, the
    export renders all-day events rather than inventing a zone.
    """
    if sender is not None and sender_for is not None:
        raise ValueError(
            "build_server takes `sender` (one fixed mailbox) or `sender_for` (resolved per "
            "call), never both — a server with two answers to 'which mailbox' cannot tell you "
            "which one a message left by.")
    svc = service or _demo_service()

    def _fixed() -> Optional[CalendarSender]:
        """The one mailbox this server was built with — the ``sender=`` seam, unchanged."""
        return sender

    _resolve_sender: "Callable[[], Optional[CalendarSender]]" = (
        _fixed if sender is not None else
        (sender_for if sender_for is not None else _demo_sender))
    tz = tz_name if tz_name is not None else os.environ.get("COGNO_COORDINATOR_TZ", "")
    mcp = FastMCP(name)

    def _guard(fn):
        """Run a domain call, turning its two failure KINDS into two different sentences.

        An access refusal is a RULE that worked, not a malfunction — labelling it ``ERROR`` is
        how "you may only see your own schedule" came back to a professor as "I could not access
        the schedule". The word the model reads is the word the contact eventually hears."""
        try:
            return fn()
        except CoordinatorAccessError as exc:
            return (f"NOT PERMITTED: {exc} This is an access rule working as intended, not a "
                    f"failure — state the limit plainly and offer what IS allowed.")
        except CoordinatorConfigError as exc:
            # A tenant that has not DECLARED something — or declared it wrongly — is not a system
            # that BROKE, and the two must not share a word. "ERROR" is what a model relays as
            # "não consegui acessar"; this has to reach the contact as configuration somebody can
            # go and fix. Same distinction ``NOT PERMITTED`` draws for a rule that worked.
            # Caught by TYPE: the first cut matched a substring of the message across two files,
            # which is a contract nobody can see and that a reworded sentence silently breaks.
            return (f"NOT CONFIGURED: {exc} This is missing or malformed configuration, not a "
                    f"malfunction — say so plainly and estimate nothing.")
        except CoordinatorError as exc:
            return f"ERROR: {exc}"

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_professor_schedule(professor: str = "", month: str = "", discipline: str = "",
                               turma: str = "", include_past: bool = False,
                               mark_last_class: bool = False,
                               identity_label: str = "", role: str = "",
                               said: str = "") -> str:
        """List a professor's class schedule (aggregated across all course spreadsheets, sorted
        by date, under a bold month header). EVERY line names its class group as its MIDDLE
        field, unlabelled — ``08/09 · DE_09 · Bancos NoSQL``, or ``08/09 19:00 · DE_09 · Bancos
        NoSQL`` when the sheet records the hour — so an unfiltered read already answers "which
        group is this class in?".
        Returns the next 30 days, from today onward. ``include_past`` reaches backwards; a named
        ``month`` or ``discipline`` drops the forward cut, ``turma`` does not.
        ``month`` filters by YYYY-MM, a bare number, or a month name in Portuguese or English
        ("março", "September"). ``discipline`` filters by subject and is typo-tolerant ("machne
        learning" still matches). ``turma`` narrows to one class group or a family of them: a
        bare prefix takes the whole family ("DSA" → DSA_33 and DSA_34) and separators, case and
        spacing do not matter ("DE_09", "de 09", "DE09"). Fill ``turma`` ONLY with a group
        DESIGNATOR the user actually named — never a sentence and never a stray word; a group
        prefix can also be an ordinary Portuguese word, so in "as aulas de outubro" the "de" is a
        preposition and ``turma`` must stay EMPTY. Set ``include_past=True`` ONLY when the user
        explicitly asks about the past ("what I already taught", "my August classes", "the
        history") — naming a month that is already over counts as asking, and needs no flag;
        asking about OTHER CLASS GROUPS is not asking about the past. A professor sees only
        their own classes; a supervisor may name any professor or omit it for the whole master
        schedule. Set ``mark_last_class=True`` ONLY when the user asks which classes are a
        discipline's LAST ("qual a última aula da disciplina?", "which are the final classes?") —
        each line that is its discipline's last then says so. Leave it FALSE for an ordinary
        schedule read and whenever copying the schedule into an e-mail or a record a person
        receives: the mark is a reading aid, not part of the class."""
        report = ReadReport()
        return _guard(lambda: _listing(
            svc,
            svc.get_professor_schedule(professor=professor, month=month, discipline=discipline,
                                       turma=turma, include_past=include_past,
                                       mark_last_class=mark_last_class, report=report,
                                       identity_label=identity_label, role=role, said=said),
            empty="No classes found.", report=report, role=role))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_class_group_schedule(turma: str = "", month: str = "") -> str:
        """List one CLASS GROUP's schedule (its classes under a bold month header): the date, the
        hour when the sheet records one, the discipline and the professor's NAME —
        ``08/09 19:00 · DE_09 · Bancos NoSQL · Professor: Professor A``. This is the group's grid
        a whole room may read; it carries NO contact detail — no e-mail, no phone — only those
        fields. Returns the next 30 days; name a ``month`` (YYYY-MM, a bare number, or a month
        name in Portuguese or English — "março", "September") to read another month, past or
        future. ``turma`` is REQUIRED and names the class group or groups to read: a text that
        names one or several configured groups by their full designator ("DE_09", "Turma DE_09",
        "DE_09 e DE_10", or a sentence that names them). A bare prefix ("DE", "DSA") or a stray
        preposition ("de") names nothing; with no named group this refuses rather than listing the
        whole institution. The room supplies the group; do not fill ``turma`` from the
        conversation."""
        report = ReadReport()
        return _guard(lambda: _fmt_group_schedule(
            svc, svc.get_class_group_schedule(turma=turma, month=month, report=report),
            empty="No classes found for this class group.", report=report))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_professor_info(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Faculty contact/detail lookup from the professors tab (e.g. discipline, workload,
        e-mail, degree). A professor sees only their own record; a supervisor may name anyone or
        omit ``professor`` to list the whole faculty."""
        report = ReadReport()
        return _guard(lambda: _fmt_professors(
            svc.get_professor_info(professor=professor, identity_label=identity_label,
                                   role=role, report=report), report=report))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def check_deadlines(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Disciplines whose LAST class already happened and are still within the 14-day grade/
        attendance grace window (submission still due)."""
        report = ReadReport()
        return _guard(lambda: _listing(
            svc,
            svc.check_deadlines(professor=professor, identity_label=identity_label, role=role,
                                report=report),
            empty="No disciplines within the grade/attendance deadline window.", report=report,
            role=role))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_weekly_briefing(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Classes in the next 7 days (a coordinator's weekly heads-up) — today onward, never
        the past."""
        report = ReadReport()
        return _guard(lambda: _listing(
            svc,
            svc.weekly_briefing(professor=professor, identity_label=identity_label, role=role,
                                report=report),
            empty="No classes in the next 7 days.", report=report, role=role))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def check_ibope_status(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Last classes of a discipline happening TODAY — these need the end-of-course survey
        (IBOPE) reminder to the professor."""
        report = ReadReport()
        return _guard(lambda: _listing(
            svc,
            svc.ibope_status(professor=professor, identity_label=identity_label, role=role,
                             report=report),
            empty="No last classes today — no survey reminders needed.", report=report,
            role=role))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def daily_checks(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Everything today holds for a professor, in ONE call: the classes happening TODAY, the
        grade/attendance deadlines still inside their window (split into the ones whose window
        closes TODAY and the ones with days left), and any discipline whose LAST class is today
        and therefore needs the end-of-course survey (IBOPE) reminder. Use it for "o que tenho
        hoje?", "como está o meu dia", "tem algo pra hoje?" — one call instead of three. It reads
        the same live spreadsheets the individual tools read and WRITES NOTHING. A day with
        nothing in it comes back as one sentence saying so: that is a complete answer, so say it
        plainly and never fill the gap from memory or from an earlier turn. A professor sees only
        their own day; a supervisor may name any professor."""
        report = ReadReport()
        def _run() -> str:
            dc = svc.daily_checks(professor=professor, identity_label=identity_label,
                                  role=role, report=report)
            rows = dc.classes_today + [d.entry for d in dc.deadlines] + dc.ibope_today
            return _daily_checks_text(dc, report=report, role=role,
                                      names=_canonical_names(svc, rows, role),
                                      **_status_args(svc))

        return _guard(_run)

    # READ-ONLY. Two halves, decided INSIDE the service by the caller's role: the caller's own
    # for everyone (``professor`` empty), and — for the oversight roles only — a professor by
    # name or every professor one block each (``professor="*"``). ``professor`` reaches a
    # non-oversight caller only so that a model which tries gets a stated refusal rather than
    # being quietly handed its own numbers under someone else's name.
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def estimate_professor_pay(period: str = "", turma: str = "", professor: str = "",
                               identity_label: str = "", role: str = "") -> str:
        """Estimate what a professor's classes come to: classes in the period × the hours one
        class is worth (HOURS_PER_CLASS) × the institution's declared hourly rate, plus the
        IBOPE bonus when a survey result exists. When the institution also declares a workload
        column, the block ends with a CONTEXT section giving each discipline's total workload
        and what the WHOLE discipline is worth — a different question from the period's pay,
        and never to be presented as it. Use it for "quanto eu recebo/vou receber", "qual minha remuneração", "quanto dá
        o meu mês". ``period`` is a month exactly like get_professor_schedule's ``month``
        ("setembro", "September", "09", "2026-09") and is read WHOLE — classes already given
        this month count, unlike the listing; leave it EMPTY for the current month in full plus
        everything onward, and call once per month when the user names two. ``turma`` narrows
        to one class group. Nothing is written and nothing is sent.
        WHOSE pay — two halves. (1) ``professor`` EMPTY is the CALLER'S OWN pay, for every
        role: a professor asking "quanto eu recebo", and a coordinator asking about their own.
        (2) A coordinator/supervisor may ALSO name a professor ("quanto recebe o professor X"
        → ``professor="X"``, the block then says whose it is) or ask for EVERYONE
        ("os valores de todos os professores", "por professor" → ``professor="*"``, ONE block
        PER PROFESSOR plus a total that says how many people it sums — never call it once per
        class group to build that yourself). A professor who is not the coordination gets
        NOT PERMITTED for any name but their own and for "*": that is the privacy rule, and it
        is stated as a rule. A name that matches two professors is refused too — name one.
        Its answer is a READY-MADE BLOCK — relay it as it came, keeping the bold headers and the
        lines; do not re-add up, re-round or re-order it. If it says the IBOPE result was NOT
        FOUND, that sentence and the hypotheses under it must survive into the reply, all of
        them: they are what stops a single figure being read as the amount that will be paid.
        If it comes back NOT CONFIGURED, this institution has not declared the pay figures —
        say exactly that and do not estimate anything from memory. When that answer says the
        rules DESCRIBE a figure in prose ("found … in the rules, but KEY is not declared"),
        relay that sentence too, with the key names: it tells whoever administers the persona
        exactly which line to add."""
        report = ReadReport()

        def _run() -> str:
            if professor.strip() == ALL_PROFESSORS:
                fac = svc.estimate_faculty_pay(period=period, turma=turma,
                                               identity_label=identity_label, role=role,
                                               report=report)
                if not fac.estimates:
                    return ("No professor is named in the schedule or the faculty records, "
                            "so there is nobody to estimate for. Say that plainly — it is an "
                            "answer, not a failure.")
                block = render_faculty_pay_block(fac)
            else:
                est = svc.estimate_professor_pay(professor=professor, period=period,
                                                 turma=turma, identity_label=identity_label,
                                                 role=role, report=report)
                if not est.groups:
                    whose = f" for {est.professor}" if est.professor else ""
                    empty = (f"No classes found{whose} for this period, so there is nothing to "
                             f"estimate. Say that plainly — it is an answer, not a failure.")
                    # The read record still owes its footer: «no classes» beside rows that were
                    # left out as UNCONFIRMED is only half the truth, and the half that reads
                    # as a whole one.
                    note = _fmt_report(report)
                    return f"{empty}\n\n{note}" if note else empty
                block = render_pay_block(est)
            footer = _fmt_report(report)
            return f"{block}\n\n{footer}" if footer else block

        return _guard(_run)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def find_replacement_slot(professor: str = "", identity_label: str = "", role: str = "") -> str:
        """Open slots (free-slot labels) in the next 21 days — candidates for rescheduling a
        class into via confirm_swap."""
        report = ReadReport()
        return _guard(lambda: _listing(
            svc,
            svc.find_replacement_slot(professor=professor, identity_label=identity_label,
                                      role=role, report=report),
            empty="No open slots in the next 21 days.", report=report, role=role))

    # READ-ONLY, and that annotation is the point rather than a detail. ``send_schedule_to_
    # calendar`` is held before it runs — by its own ``destructiveHint`` and, on a host that
    # gates every write, by name regardless — so the skill never reads and therefore has
    # nothing to base a question on; the contact is asked about a raw argument. A read is held
    # by nobody, so this one RUNS, reads the same rows the send would, and hands back the
    # sentence the send cannot produce for itself. It is the same relationship
    # ``find_replacement_slot`` has with ``confirm_swap``: the read that grounds the write.
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def preview_schedule_to_calendar(professor: str = "", month: str = "", turma: str = "",
                                     identity_label: str = "", role: str = "",
                                     identity_email: str = "",
                                     identity_directory: Optional[Sequence[Mapping[str, str]]] = None
                                     ) -> str:
        """What send_schedule_to_calendar WOULD mail — how many classes, for which period, and
        to which address — WITHOUT sending anything. Call this FIRST, every time, before
        send_schedule_to_calendar: it reads the same schedule the send would and answers with
        the exact count, period and recipient, so you can put those numbers to the user and get
        a yes about the real thing. Take the same ``professor``/``month``/``turma`` you intend
        to send with, and then send with EXACTLY those. Its answer starts with "NOT SENT" —
        nothing left, and you must not say anything did — and carries ONE "PROPOSAL:" line with
        the count, the period and the address together: put that line to the user unchanged,
        never re-assembled from an earlier listing. If it comes back as an ERROR, the send would
        fail the same way: relay that instead of proposing.
        """
        report = ReadReport()
        return _guard(lambda: _calendar_proposal_text(
            svc.preview_schedule_to_calendar(
                sender=_resolve_sender(), professor=professor, month=month, turma=turma,
                identity_label=identity_label, role=role, identity_email=identity_email,
                identity_directory=identity_directory, describe=_fmt_entry, report=report),
            report))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    async def send_schedule_to_calendar(professor: str = "", month: str = "", turma: str = "",
                                        identity_label: str = "", role: str = "",
                                        identity_email: str = "",
                                        identity_directory: Optional[
                                            Sequence[Mapping[str, str]]] = None) -> str:
        """E-mail the professor's UPCOMING classes as ONE calendar file (.ics) they import in a
        single action — "manda minhas aulas pro meu calendário", "envia meu calendário de
        setembro". ``month`` and ``turma`` narrow it exactly like get_professor_schedule; leave
        ``professor`` EMPTY for the caller's own classes. THIS SENDS AN E-MAIL: call
        preview_schedule_to_calendar FIRST with the same arguments, put ITS count, period and
        address to the user, and get an explicit yes BEFORE calling this —
        the system also holds the call and asks. The recipient is resolved by the system from
        the professor's own records and can NOT be chosen here. A professor may only send their
        own calendar; a coordinator/supervisor may send another professor's.
        On success the answer starts with SENT: — and ONLY then did an e-mail leave. Any error
        means NOTHING was sent: say what it says and never claim otherwise."""
        report = ReadReport()
        try:
            count, to, dropped = await svc.send_schedule_to_calendar(
                sender=_resolve_sender(), professor=professor, month=month, turma=turma,
                identity_label=identity_label, role=role, identity_email=identity_email,
                identity_directory=identity_directory, tz_name=tz, describe=_fmt_entry,
                report=report)
        except CoordinatorAccessError as exc:
            # RAISED, not returned as text, and the two halves of that are separate.
            # RAISING is the accounting: a FastMCP tool that RETURNS is a successful call, and
            # the MCP bridge stamps a successful call on a non-read-only tool as a write that
            # happened. Nothing was sent here, so nothing may be recorded as sent.
            # The WORDING is the other half — the same sentence `_guard` writes, because a
            # refusal is a rule working and a model handed the bare word "error" reports a
            # breakdown to the contact.
            raise CoordinatorError(
                f"NOT PERMITTED — nothing was sent. {exc} This is an access rule working as "
                f"intended, not a failure: state the limit plainly and offer what IS allowed."
            ) from exc
        detail = _fmt_report(report)
        extra = (f" ({dropped} class(es) had a date this system could not read and were left "
                 f"out.)" if dropped else "")
        return (f"SENT: {count} class(es) e-mailed to {to} as one calendar attachment.{extra}"
                + (f"\n\n{detail}" if detail else ""))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def confirm_swap(professor: str = "", *, original_date: str, new_date: str,
                     reason: str = "", turma: str = "", discipline: str = "",
                     identity_label: str = "", role: str = "") -> str:
        """Move a professor's class (on ``original_date``) into a free slot (on ``new_date``):
        swaps the content columns, leaving dates fixed. Destructive — confirm with the user
        BEFORE calling. Both dates are DD/MM/YYYY. Leave ``professor`` empty for the caller's
        OWN class: the system resolves it to the caller, as the schedule reads do. The
        coordination sees every professor, so for them ``professor`` must name whose class it is.
        ``turma`` and ``discipline`` say WHICH class when that professor has more than one on
        ``original_date``."""
        # NOT ``_guard``, and that is the whole point of this call site. ``_guard`` RETURNS a
        # sentence, which is right for the six READ tools above it — a read is stamped
        # ``side_effect=False`` whatever it answers. This tool is MUTATING, so a returned
        # "ERROR: ..." / "NOT PERMITTED: ..." is a successful call on a non-read-only tool, and
        # the bridge stamps it as a write that happened: a refused swap declaring a commit.
        # Raising is the accounting — the same reason ``send_schedule_to_calendar`` above
        # raises, stated in ``service.py``: ``isError`` → ``ok=False`` → ``side_effect=False``.
        # The WORDING is kept verbatim from ``_guard``, because a refusal is a rule working and
        # a model handed the bare word "error" reports a breakdown to the contact.
        try:
            src, dst = svc.confirm_swap(professor=professor, original_date=original_date,
                                        new_date=new_date, identity_label=identity_label,
                                        role=role, turma=turma, discipline=discipline)
        except CoordinatorAccessError as exc:
            raise CoordinatorError(
                f"NOT PERMITTED — nothing was swapped. {exc} This is an access rule working as "
                f"intended, not a failure — state the limit plainly and offer what IS allowed."
            ) from exc
        return (f"Swapped: {_shown(src.professor)}'s {_shown(src.subject)} moved from "
                f"{_shown(src.date_str)} to {_shown(dst.date_str)}.")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def record_class_response(class_date: str, answer: str, professor: str = "",
                              turma: str = "", identity_label: str = "", role: str = "") -> str:
        """Record a professor's answer to ONE class invitation (accept / decline).

        ``class_date`` is the DATE OF THE CLASS being answered about (DD/MM or DD/MM/YYYY) and it
        is REQUIRED: a bare "yes" says nothing about which class, and this tool will refuse it
        rather than pick one. ``answer`` is exactly ACCEPTED or DECLINED — translate what the
        contact said into one of those two, and if you cannot tell, ASK instead of calling.
        ``turma`` narrows to one class group when the same date carries more than one class.

        Answering twice the same way changes nothing and says so. Changing an earlier answer is
        allowed and is recorded. If it refuses, the invitation is simply still open — report the
        refusal and ask the professor again.
        """
        # NOT ``_guard``, for the reason written at ``confirm_swap`` above: this tool is MUTATING,
        # so a RETURNED refusal is a successful call that the MCP bridge stamps as a write. The
        # wording is kept verbatim from ``_guard`` because a refusal is a rule working.
        try:
            entry, state, changed = svc.record_class_response(
                class_date=class_date, answer=answer, professor=professor, turma=turma,
                identity_label=identity_label, role=role)
        except CoordinatorAccessError as exc:
            raise CoordinatorError(
                f"NOT PERMITTED — nothing was recorded. {exc} This is an access rule working as "
                f"intended, not a failure — state the limit plainly and offer what IS allowed."
            ) from exc
        what = f"{_shown(entry.date_str)} · {entry.sheet_key} · {_shown(entry.subject)}".strip(" ·")
        if not changed:
            # The no-op says so in the words the house's judge criteria already name, because the
            # alternative reads as a failure: a second "sim" to the same invitation is the SAME
            # answer, and reporting it as one is what stops a re-execution loop from hunting for
            # a change to make. See the NOTHING TO DO clause in the SUPEREGO's criteria.
            return (f"Already {state} — the class on {what} was ALREADY recorded that way, so no "
                    f"change was made. Say so plainly; there is nothing left to do here.")
        return f"Recorded {state} for the class on {what}."

    return mcp


def _demo_service() -> CoordinatorService:
    """Standalone/subprocess: config from COGNO_COORDINATOR_RULES; the store is the Google
    adapter when the host passes an OAuth token (COGNO_COORDINATOR_GOOGLE_TOKEN), else an
    in-memory fake (dev/demo) — empty, unless a seed FILE belongs to the tenant the host names
    for this turn (``seed``: COGNO_COORDINATOR_SEED_FILE + COGNO_COORDINATOR_TENANT). The host
    mints/refreshes the token and injects it per turn."""
    cfg = CoordinatorConfig(os.environ.get("COGNO_COORDINATOR_RULES", ""))
    # WHERE "today" COMES FROM. Not the process clock: this server runs as a stdio subprocess of
    # the host, and the host's container boots in UTC on purpose — so between 21:00 and midnight
    # in São Paulo the process would already believe it is tomorrow, and a class happening TODAY
    # would silently drop out of a list that is now cut at "today onward". The host stamps its
    # OWN anchor (the same date it renders as [HOJE] in the prompt) into COGNO_COORDINATOR_TODAY;
    # reading it is what makes the tool and the prompt incapable of disagreeing. The host has
    # been setting it since the vertical shipped — nothing here read it. Unset (a standalone run)
    # → the real date, exactly like the scheduler and bookkeeper servers.
    iso = os.environ.get("COGNO_COORDINATOR_TODAY")
    clock = (lambda: date.fromisoformat(iso)) if iso else None
    token = os.environ.get("COGNO_COORDINATOR_GOOGLE_TOKEN", "")
    if token:
        from cogno_praxis.coordinator.stores.google_sheets import GoogleSheetsStore
        return CoordinatorService(GoogleSheetsStore(token), cfg, today=clock)
    store = InMemorySpreadsheetStore()
    for _, sid in cfg.spreadsheets.items():
        store.put(sid, cfg.tab_schedule, [["Data", "Dia", "Professor", "Disciplina", "Sala"]])
    # A rehearsal tenant's classes, from a FILE, when the file is THIS tenant's — never over a
    # Google token (above), and only for the spreadsheets these rules name (`seed`).
    apply_seed(store, cfg.spreadsheets.values())
    return CoordinatorService(store, cfg, today=clock)


def _demo_sender() -> Optional[CalendarSender]:
    """The calendar mailer for a standalone/subprocess run: whatever THIS tenant declared in
    ``COGNO_COORDINATOR_SMTP``, else ``None``.

    Called on every calendar tool call, never once at build. The environment of a stdio child
    is the channel a host configures it through, and a host that stamps the variable per turn
    only gets per-turn behaviour if somebody reads it per turn.

    ``None`` is a real, shipped state and not a degraded one: most tenants declare no mail
    server, and the tool's answer there is an honest refusal with zero send. What must never
    happen is the third possibility — a sender that accepts the message and drops it. It no
    longer falls back to the deployment's ``SMTP_*``: see ``mailer`` for why a class calendar
    and a booking invite differ on exactly that point."""
    from cogno_praxis.coordinator.mailer import sender_from_env
    return sender_from_env()


mcp = build_server()

if __name__ == "__main__":
    mcp.run()
