"""The ``scheduler`` (agenda) vertical as a FastMCP server.

A thin MCP wrapper over :class:`SchedulerService`. The host connects to this server
via ``cogno-mcp`` (``MCPDispatcher``), so the EGO sees these as ordinary tools. Tool
``annotations`` (readOnlyHint / destructiveHint) flow through cogno-mcp into the
EGO's read-only mask + confirmation gate — e.g. ``cancel_appointment`` is destructive
and the EGO will hold it for confirmation.

``build_server(service)`` is the **only injection seam**: the host builds a service
over its own ``AppointmentStore`` adapter and runs it (see ``examples/run_with_db.py``).
The module-level ``mcp`` below is an **in-memory demo** for standalone runs and tests.

Run the demo standalone (stdio):  ``python -m cogno_praxis.scheduler.server``
"""

from __future__ import annotations

import json
import os
from datetime import date
from typing import Annotated, Optional

from pydantic import Field as _ArgField   # the PARAMETER-description Field (distinct from render.Field)
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from cogno_praxis.money import money_brl
from cogno_praxis.render import Field, render_block
from cogno_praxis.scheduler.appointment_registry import listing_cell, listing_id
from cogno_praxis.scheduler.catalog import (
    CatalogTotalError,
    catalog_from_config,
    catalog_total,
    is_price_on_request,
    render_service_catalog,
    resolve_item_token,
)
from cogno_praxis.scheduler.engine import SchedulerConfig
from cogno_praxis.scheduler.service import (
    RESOLVE_DATE_DESCRIPTION,
    RESOLVE_DATE_SCHEDULER_SUFFIX,
    SchedulerService,
    format_date,
    host_label,
    resolve_date_answer,
)
from cogno_praxis.scheduler.store import (
    COMPLETED,
    CONFIRMED,
    Appointment,
    AppointmentStore,
    Host,
    InMemoryAppointmentStore,
)

# ── the availability line and its reader, in ONE module (quem imprime, lê) ────────────
# `check_availability` (inside `build_server`) is the ONLY place a FREE slot is printed, in
# two shapes:
#   1. "Free slots for {name} ({host_id}) on {date}: 09:00, 10:00"
#   2. "{name} ({host_id}) has no free slots on {date}. Next available day is {ndate}:
#       14:00, 15:00 — offer this to the client."   (the overflow: the slots are {ndate}'s)
# `free_slots_of` below is their structured reader. A consumer that needs to know which
# (host, day, hour) a read showed as FREE — the host's retention guard, which refuses to ARM
# a held booking on an hour no availability read of THIS turn returned — parses it HERE rather
# than re-greppping the line somewhere else, so a change to the wording breaks the round-trip
# twin in this repo (`tests/unit/test_free_slots_of.py`) and never a downstream consumer in
# silence. Pure; never raises.
import re as _re

_FREE_SLOTS_RE = _re.compile(r"Free slots for (?P<who>.+?) on (?P<day>\d{4}-\d{2}-\d{2}): (?P<slots>.+)$")
_NEXT_DAY_RE = _re.compile(
    r"(?P<who>.+?) has no free slots on \d{4}-\d{2}-\d{2}\. "
    r"Next available day is (?P<day>\d{4}-\d{2}-\d{2}): (?P<slots>.+?)"
    r"(?: — offer this to the client\.)?$")
_HOST_ID_RE = _re.compile(r"\(([^()]*)\)\s*$")     # the "(host_id)" tail of "Name (host_id)"
_HHMM_RE = _re.compile(r"\b(\d{1,2}:\d{2})\b")


def _host_id_from_who(who: str) -> str:
    """``"Dr. Tavorin (dr_silva)"`` → ``"dr_silva"``; a bare ``"dr_silva"`` → itself. The echoed
    professional is ``f"{host.name} ({host.host_id})"`` (check_availability), so the id is the
    parenthesised tail; a form with no tail is used whole (the id is all there is)."""
    tail = _HOST_ID_RE.search(who.strip())
    return (tail.group(1).strip() if tail else who.strip())


def free_slots_of(result: str) -> "dict[tuple[str, str], set[str]]":
    """Parse a ``check_availability`` result into ``{(host_id, YYYY-MM-DD): {HH:MM, …}}`` — the
    slots a read showed as FREE, keyed by professional and day. Both printed shapes (the direct
    listing and the full-day overflow that offers the NEXT day's slots) are read; the overflow's
    slots are filed under the day they belong to (the next day), never the full day. Anything
    else — an error, a "no slots" line, a listing — yields ``{}``. Pure; never raises.

    This is the reader half of the availability line printed above; the two live in one module on
    purpose (one grammar, one parser), and the round-trip twin proves that printing a set of slots
    and reading them back with this function returns the same set."""
    text = str(result or "")
    out: "dict[tuple[str, str], set[str]]" = {}
    for pat in (_FREE_SLOTS_RE, _NEXT_DAY_RE):
        m = pat.search(text)
        if not m:
            continue
        host_id = _host_id_from_who(m.group("who"))
        hours = set(_HHMM_RE.findall(m.group("slots")))
        if host_id and hours:
            out[(host_id, m.group("day"))] = hours
        break
    return out


def _status_reply(appt: Appointment, changed: bool) -> str:
    """Shared wording for the status verbs — a no-op must SAY it was a no-op.

    The idempotent path is not an error (a judge-rejected retry re-issues the same call), but
    the caller has to be able to tell "I changed it" from "it was already like that", or the
    model celebrates a change that never happened — the live bulk-confirm bug."""
    if not changed:
        return (f"Appointment {appt.appointment_id} was ALREADY {appt.status} — no change "
                f"was made. If you meant a different appointment, list them again.")
    return f"Appointment {appt.appointment_id} is now {appt.status}."


def _day_header(iso: str) -> str:
    """``"2026-09-09"`` → ``"quarta-feira, 9 de setembro de 2026 (2026-09-09)"``.

    Both forms, once per day instead of once per row, and each is there for a different reader.

    The SPOKEN half is the one this listing never had. Until now every row carried an ISO date
    and nothing else, so a persona answering "quando é a minha consulta?" had to work out the
    weekday itself — the arithmetic behind the live incident ``format_date`` was written for (a
    persona handed "2026-07-25 (Saturday)" and still voicing "sexta-feira"). This is that same
    function, not a second date formatter: a listing that named the weekday differently from
    the tool that resolves dates would be two answers to one question.

    The ISO half is what a follow-up is computed from — ``check_availability`` and
    ``reschedule_appointment`` both take ``YYYY-MM-DD`` — and it is HOISTED here precisely
    because it is constant within a day: paying for it once per group instead of once per row
    is the whole compression this pattern offers.

    A date this cannot read keeps its raw string as its own header, so the row is still filed
    and still carries its date. It never returns ``""`` for a non-empty input: that would send
    the row to the end of the block with no date at all, which is the one outcome worse than an
    ugly header."""
    raw = str(iso).strip()
    try:
        spoken = format_date(date.fromisoformat(raw),
                             os.environ.get("COGNO_SCHEDULER_LANG", "pt"))
    except (TypeError, ValueError):
        return raw
    return f"{spoken} ({raw})"


def _appt_record(a: Appointment) -> "dict[str, str]":
    """One appointment as the SIX fields the listing may show, chosen one at a time.

    A self-block (``block_schedule``) has no guest name — its marker lives in ``notes`` (e.g.
    "Bloqueado"). The old render dropped ``notes`` and left an empty name, so a block came out
    as a nameless ``[CONFIRMED]`` row that the EGO/voicer could not tell apart from a client
    booking (the doctor's 16/17 block was invisible). It is surfaced explicitly, in the field
    that answers "who".

    ``id`` is on this line and looks like noise. It is not removable:
    ``cogno_anima.tools.IdProvenanceDispatcher`` refuses ``cancel``/``confirm``/``complete``/
    ``reschedule`` unless the ``appointment_id`` appeared as a SUBSTRING in a read earlier in
    the SAME turn. So it goes LAST, where the eye arrives after the facts — never away.

    ``day`` is in the record and NOT in :data:`_APPT_FIELDS`: it is the grouping key, so it is
    rendered once as a header instead of once per row. A key a caller did not choose has no
    path into a line, which is the whole discipline of the shared renderer.

    The three free texts (the name, the professional's, the note of a block) go through
    ``listing_cell``: the line is read back by position, and a name that carried the separator or
    a bracketed status would be read as cells of its own, or, with something shaped like an
    appointment's id in it, as an id this listing never read. An ordinary name keeps its bytes, and
    so does the professional's id when it stands in for the name."""
    who = (listing_cell(a.with_name) if a.with_name.strip()
           else f"[BLOQUEIO: {listing_cell(a.notes) or 'Bloqueado'}]")
    return {"day": _day_header(a.date), "time": a.time, "who": who,
            "host": listing_cell(a.host_name) or listing_id(a.host_id),
            "status": f"[{a.status}]", "id": a.appointment_id}


#: The listing's columns, in reading order. The STATUS bracket is not decoration either:
#: ``cogno_praxis.scheduler.grounding`` reads ``[PENDING]``/``[CONFIRMED]`` out of this very
#: text with a regex, and the host's booking notifier reads a bracketed status too.
#: ``cogno_praxis.scheduler.appointment_registry`` reads the whole line back, by position.
_APPT_FIELDS = ("time", "who", "host", "status", Field("id"))


def build_server(service: Optional[SchedulerService] = None, *, name: str = "cogno-scheduler") -> FastMCP:
    """Build a FastMCP server bound to a service (inject a store-backed one in prod/tests)."""
    svc = service or SchedulerService()
    mcp = FastMCP(name)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_schedulable_hosts() -> str:
        """List the people/resources that can be booked."""
        hosts = svc.list_hosts()
        if not hosts:
            return "No schedulable hosts are configured."
        return "\n".join(f"{h.host_id}: {host_label(h)}" for h in hosts)

    # `description=` and not a docstring, because the docstring WAS the second copy. This is
    # one tool as far as a model is concerned — the host publishes the same name to every
    # other persona — and it was described twice, in words that had already drifted. FastMCP
    # reads this parameter in preference to the docstring, so the shared core reaches the
    # model verbatim and the scheduler-only tail is appended, declared, from the same module.
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True),
              description=RESOLVE_DATE_DESCRIPTION + RESOLVE_DATE_SCHEDULER_SUFFIX)
    def resolve_date(expression: str) -> str:
        # Deliberately no docstring: see the description= above. The SECRETARY sees THIS
        # tool (a module owns its domain, so the module's copy wins the CompositeDispatcher's
        # first-wins name collision), the other personas see the host's builtin, and both now
        # read one text. The spoken form is the point — the live incident behind it is a
        # persona reading "2026-07-25 (Saturday)" and still voicing "sexta-feira". Handing it
        # the words removes the arithmetic.
        iso = svc.resolve_date(expression)
        spoken = format_date(date.fromisoformat(iso),
                             os.environ.get("COGNO_SCHEDULER_LANG", "pt"))
        return resolve_date_answer(iso, spoken)

    # ``list_services`` is a NEW read tool (the catalog reader). It is DIGEST-NEUTRAL on the host
    # surface until the host grants it in ``scheduler_rbac`` (a later change): an un-granted
    # tool is stripped before the EGO/SCOPE sees it, so a tenant's prompt digests do not move. The
    # ``service_id`` ARGUMENT of book/check is NOT added to these tool schemas here — adding it to
    # a tool the host already offers would move EVERY tenant's digest. It lives on the SERVICE
    # methods (`SchedulerService.book/check_availability`, product-guarded) for the duration-aware booking to drive
    # and for the host to surface per-tenant (behind a mask for tenants with a catalog, in a later change).
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_services(total_of: str = "") -> str:
        """List the services (name, how long, price, who performs it) and the products (name,
        price) this business offers — call it for "quais serviços?", "o que vocês fazem?",
        "quanto custa X?". A PRODUCT is described and priced but NEVER scheduled.

        ``total_of``: a comma-separated list of service/product names (or ids) to ADD UP, for
        "quanto fica corte + manicure?". The total is summed HERE, in code, from the published
        prices — never estimate it yourself. An item with no published value, or two different
        currencies, comes back saying so instead of a number."""
        catalog = svc.catalog
        body = render_service_catalog(catalog, svc.list_hosts())
        tokens = [t.strip() for t in (total_of or "").split(",") if t.strip()]
        if not tokens:
            return body
        resolved: list[str] = []
        for tok in tokens:
            it = resolve_item_token(tok, catalog)
            if it is None:
                return (f"{body}\n\nTotal: não encontrei o item {tok!r} no catálogo — "
                        f"confirme o nome com a lista acima.")
            resolved.append(it.item_id)
        try:
            total, currency, lines = catalog_total(resolved, catalog)
        except CatalogTotalError as exc:
            return f"{body}\n\nTotal: {exc}."
        named = " + ".join(f"{name} ({value})" for name, value in lines)
        priced = [value for _, value in lines if not is_price_on_request(value)]
        amount = money_brl(total).removeprefix("R$ ")          # the currency is the catalog's own
        if len(priced) < len(lines):
            # At least one item is "a combinar": it is never summed as 0. The priced part is
            # still shown when there is one; a set that is ALL "a combinar" stays "a combinar".
            tail = f"{currency} {amount} + a combinar" if priced else "a combinar"
            return f"{body}\n\nTotal ({named}): {tail}"
        return f"{body}\n\nTotal ({named}): {currency} {amount}"

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def check_availability(
            host_id: str, date: str, host_name: str = "",
            service_id: Annotated[str, _ArgField(description=(
                "The catalog service the client wants (the id list_services prints). With it, the "
                "free starts are the ones where the service's WHOLE duration fits; a PRODUCT id is "
                "refused. Without it, the tenant's fixed slot is used."))] = "") -> str:
        """List free time slots for a professional on a date (YYYY-MM-DD, from tomorrow on).

        Pass ``host_name`` = the professional AS THE CLIENT NAMED THEM whenever the client named
        someone. It is checked against ``host_id``: if the two are different people, or if
        either is not in ``list_schedulable_hosts``, this refuses and hands you the roster to
        offer — it never quietly reads a different agenda than the one you asked for.

        When the requested day is FULL, this also names the next day that has openings so you
        can OFFER it — do not dead-end the user; propose the overflow day (and its slots)."""
        # Resolve ONCE and echo the professional we resolved TO, never the string we were
        # handed. The old echo replayed the caller's own `host_id`, so a substitution by
        # `resolve_agenda` (a name-slug, a lone specialty) came back looking like agreement.
        host = svc.resolve_agenda(host_id, host_name)
        # Parentheses, not brackets: `cogno_host.scheduler_notify` reads the booking STATUS with
        # `re.search(r"\[(\w+)\]")`, and a bracketed id would win that search.
        who = f"{host.name} ({host.host_id})"
        free = svc.check_availability(host.host_id, date, service_id=service_id)
        # The two shapes below are the ONLY free-slot lines; `free_slots_of` (module top) is
        # their reader. Change the wording here and the round-trip twin there breaks first.
        if free:
            return f"Free slots for {who} on {date}: " + ", ".join(free)
        # Full day → look ahead so the secretary can offer the overflow instead of dead-ending.
        nxt = svc.next_available_day(host.host_id, date)
        if nxt is None:
            return f"{who} has no free slots on {date} (and none in the next two weeks)."
        ndate, nslots = nxt
        return (f"{who} has no free slots on {date}. "
                f"Next available day is {ndate}: " + ", ".join(nslots)
                + " — offer this to the client.")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def book_appointment(
            host_id: str, date: str, time: str, with_name: str,
            notes: str = "", guest_id: str = "", host_name: str = "", persona_id: str = "",
            service_id: Annotated[str, _ArgField(description=(
                "The catalog service being booked (the id list_services prints). The booking "
                "occupies the service's whole duration and the professional must be one who "
                "performs it; a PRODUCT id is refused. Without it, the tenant's fixed slot is "
                "used."))] = "") -> str:
        """Book an appointment with a professional at a date/time for a client (status PENDING).

        ``host_name`` is the professional AS THE CLIENT NAMED THEM — pass it whenever the client
        named someone. It is not a label: it is CHECKED against ``host_id``, and a call whose id
        and name are two different people writes nothing and comes back asking. So does an id or
        a name that ``list_schedulable_hosts`` does not list. Booking the wrong person's agenda
        costs two people a day; asking costs one question.

        ``guest_id`` is the client's STABLE id (host-injected) so the professional sees the
        booking in their own agenda; ``with_name`` is the client's display name.

        ``persona_id`` is HOST-INJECTED and is not yours to choose: it records WHICH PERSONA
        booked, which is a fact about the turn and not about the request. Leave it out."""
        appt = svc.book(host_id, date, time, with_name, notes,
                        guest_id=guest_id, host_name=host_name, persona_id=persona_id,
                        service_id=service_id)
        # The row's OWN host, from the catalogue — the old line echoed the caller's `host_name`,
        # so a booking that landed on one agenda could announce another professional entirely.
        return (f"Booked {appt.appointment_id}: {with_name} with {appt.host_name} "
                f"({appt.host_id}) on {date} at {time} [{appt.status}].")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def block_schedule(host_id: str, date: str, start_time: str = "", end_time: str = "",
                       description: str = "") -> str:
        """Make a host unavailable, removing slots from availability (a self-occupation).

        No start_time blocks the WHOLE working day; start_time alone blocks one slot; both
        block every slot in [start_time, end_time). Refuses if a client booking sits in the
        range.

        ONE DAY PER CALL. For several days, call once per day.

        Use it whenever someone says they will be AWAY, not only when they say "block":
        "vou entrar de férias", "vou viajar", "não vou atender na sexta", "estarei fora
        semana que vem", "tenho um congresso terça", "Dr. Tavorin is out on Friday",
        "block the afternoon". If the dates are missing, ask which ones — do not look for
        an absence record, there is none: an absence IS a block on this agenda.
        """
        blocks = svc.block_schedule(host_id, date, start_time=start_time,
                                    end_time=end_time, description=description)
        if not blocks:
            return f"{host_id} had no free slots to block on {date} (already taken/blocked)."
        return (f"Blocked {host_id} on {date} at: "
                f"{', '.join(b.time for b in blocks)} [{blocks[0].notes}].")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_appointments(with_name: str = "", host_id: str = "", identity_id: str = "",
                          role: str = "", guest_id: str = "", status: str = "",
                          include_history: bool = False) -> str:
        """List the LIVE appointments (PENDING/CONFIRMED) with role-based visibility.

        The host injects ``identity_id`` + ``role``: a GUEST sees only their own bookings, an
        EMPLOYEE only their own agenda, a SUPERVISOR/ADMIN everything. ``host_id``/``guest_id``/
        ``with_name`` are optional explicit filters used when no role is given.

        When the user asks for ONE status ("os pendentes", "as confirmadas"), pass ``status``
        (PENDING/CONFIRMED/COMPLETED/CANCELED) — do NOT list everything and filter yourself.

        Canceled and completed appointments are hidden by default. Set ``include_history=True``
        WHENEVER the turn is about an appointment that is no longer live — the user names a
        past date ("ontem", "na semana passada", a date already gone), reports a no-show, asks
        what was cancelled, or wants to correct something already closed. Without it those rows
        do not exist for you and you will answer that there is nothing there.

        Note a past appointment is terminalized automatically: a CONFIRMED one whose day has
        passed becomes COMPLETED on its own. So "fulano não veio ontem" is ALWAYS a history
        lookup, never a live one."""
        appts = svc.list_appointments(
            identity_id=identity_id or None, role=role or None,
            host_id=host_id or None, guest_id=guest_id or None, with_name=with_name or None,
            status=status or None, include_history=include_history)
        if not appts:
            if status.strip():
                # Same scope, no status filter: an empty STATUS-filtered list is a dead end
                # the model misreads as "nothing to act on" ("cancela meu agendamento" →
                # lists PENDING → finds nothing → gives up while the row sits CONFIRMED).
                # Say that rows with OTHER statuses exist so it recovers with a plain list.
                others = svc.list_appointments(
                    identity_id=identity_id or None, role=role or None,
                    host_id=host_id or None, guest_id=guest_id or None,
                    with_name=with_name or None, status=None,
                    include_history=include_history)
                if others:
                    return (f"No {status.strip().upper()} appointments found, but there ARE "
                            f"{len(others)} appointment(s) with another status — call "
                            f"list_appointments again WITHOUT `status` to see them.")
                return f"No {status.strip().upper()} appointments found."
            # The UNFILTERED empty case falls through: `render_block` renders `empty` for an
            # empty list, so "No appointments found." has ONE definition instead of two.
            # `scheduler/grounding.LIST_EMPTY_RE` matches that sentence and nothing after it,
            # which is why no note or footer may ever be attached to this call.
        # Sorted HERE, and the grouping is why. `render_block` never reorders — it starts a
        # new header whenever the key changes — so an unsorted list renders its days out of
        # sequence, and a listing whose headers read 6 July, 1 July, 2 July is worse than the
        # flat form it replaced. The store returns rows in its own order and a rescheduled
        # appointment keeps its old position; that was invisible while every line carried its
        # own date and is not invisible now. Measured on the 48-call probe (call 027,
        # `include_history=True` after a reschedule) rather than reasoned about.
        #
        # ISO dates sort lexicographically, which is the whole reason this vertical stores
        # them that way; a date the store could not keep in that form sorts by its raw string
        # and still renders, under a header of its own.
        rows = sorted(appts, key=lambda a: (a.date, a.time))
        return render_block([_appt_record(a) for a in rows], fields=_APPT_FIELDS,
                            empty="No appointments found.", group_by=lambda r: str(r["day"]))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def reschedule_appointment(appointment_id: str, new_date: str, new_time: str,
                               identity_id: str = "", role: str = "") -> str:
        """Move an existing appointment to a new date/time in ONE step (keeps the same id).

        Use this for "remarcar" / "mudar o horário" / "trocar para outro dia" — NOT a
        separate cancel + book. Get the appointment_id first (list_appointments) and call
        resolve_date for a relative new date. The new slot must be free and in the future."""
        appt = svc.reschedule(appointment_id, new_date, new_time,
                              identity_id=identity_id or None, role=role or None)
        return (f"Rescheduled {appt.appointment_id}: {appt.with_name} with {appt.host_id} "
                f"is now on {appt.date} at {appt.time} [{appt.status}].")

    # ── one verb, one tool ──────────────────────────────────────────────────────────
    # These two replaced `update_appointment_status(appointment_id, new_status)` on 2026-08-18,
    # and the reason is a CAPABILITY gate, not ergonomics. MCP carries destructiveness per TOOL
    # (`destructiveHint`), and the host's confirmation gate reads it by NAME
    # (`ToolPolicyDispatcher.requires_confirmation(name)` — no arguments). One tool spanning a
    # free-text status therefore spanned opposite risks: `cancel_appointment` is held for
    # confirmation, and the very same effect was reachable through the non-destructive twin.
    # Measured, not reasoned: `update_appointment_status(id, "CANCELED")` cancelled the
    # appointment and freed the slot, with `destructiveHint=None`. The prompt already told the
    # model to cancel via `cancel_appointment` ("Use update_appointment_status to move
    # CONFIRMED/COMPLETED") — the code just did not enforce what the prompt promised.
    #
    # Splitting also drops two transitions the model never had business making: back to PENDING,
    # and to CANCELED by another name. `svc.update_status` keeps the general contract for host
    # code; what changed is what the MODEL can reach.
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def confirm_appointment(appointment_id: str, identity_id: str = "",
                            role: str = "") -> str:
        """Confirm an appointment — accept a PENDING request, or re-activate a canceled one.

        Use this for "confirma o da Odete", "pode confirmar", "aceito". To CANCEL, call
        ``cancel_appointment`` — this tool never cancels.

        The ids MUST come from a ``list_appointments`` call in THIS conversation turn —
        never from memory of an earlier turn (the agenda may have changed since)."""
        return _status_reply(*svc.update_status(
            appointment_id, CONFIRMED, identity_id=identity_id or None, role=role or None))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def complete_appointment(appointment_id: str, identity_id: str = "",
                             role: str = "") -> str:
        """Mark an appointment as COMPLETED — the consultation happened.

        Use this for "já atendi", "foi realizada", "concluído". To CANCEL a no-show or a
        withdrawal, call ``cancel_appointment`` — this tool never cancels.

        The ids MUST come from a ``list_appointments`` call in THIS conversation turn —
        never from memory of an earlier turn (the agenda may have changed since)."""
        return _status_reply(*svc.update_status(
            appointment_id, COMPLETED, identity_id=identity_id or None, role=role or None))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    def cancel_appointment(appointment_id: str, reason: str = "",
                           identity_id: str = "", role: str = "") -> str:
        """Cancel an existing appointment by id (optionally with a reason)."""
        appt, changed = svc.cancel(appointment_id, reason,
                                   identity_id=identity_id or None, role=role or None)
        if not changed:
            return (f"Appointment {appt.appointment_id} was ALREADY {appt.status} — no change "
                    f"was made. If you meant a different appointment, list them again.")
        suffix = f" — {appt.cancel_reason}" if appt.cancel_reason else ""
        # ``with {host_id}`` mirrors reschedule's shape so the host can parse who to notify.
        return (f"Cancelled {appt.appointment_id} ({appt.with_name} with {appt.host_id} "
                f"on {appt.date} at {appt.time}){suffix}.")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_schedule_settings() -> str:
        """BUSINESS HOURS and scheduling rules of the clinic/office itself — when it is OPEN.

        Call this for "what are your opening/business hours?", "when are you open?", "do you
        open on Saturdays?", "what time do you close?", "how long is an appointment?", "do you
        break for lunch?" — anything about the ESTABLISHMENT's schedule.

        NOT to be confused with:
          * ``list_schedulable_hosts`` — WHICH PROFESSIONALS work here (people, specialties);
          * ``check_availability`` — FREE SLOTS on a given date for a given professional.
        A question about the venue's hours is answered here, never guessed from the
        professional list (a reply that states hours without this read is a fabrication).

        Returns hours, lunch window, weekend policy, slot duration and booking policy.
        """
        s = svc.get_settings()
        return "Schedule settings: " + ", ".join(f"{k}={v}" for k, v in s.items())

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def set_schedule_settings(
        work_start: str = "", work_end: str = "", lunch_start: str = "", lunch_end: str = "",
        slot_duration_minutes: Optional[int] = None,
        work_saturdays: Optional[bool] = None, work_sundays: Optional[bool] = None,
        booking_window_days: Optional[int] = None, cooldown_days: Optional[int] = None,
        max_active_per_client: Optional[int] = None,
    ) -> str:
        """Change the tenant's scheduling rules (only the fields you pass change).

        Times are 'HH:MM'. Use for "abre às 08:00", "passa a atender sábados",
        "máximo 1 agendamento por cliente". Re-computes the available slots immediately.

        The change applies to the CURRENTLY RUNNING service only; it is not written to durable
        storage, so it is lost when the server restarts (persisting is done wherever the config
        is stored — e.g. the host's tenant config). The result says so, in every host, and
        never reads as a saved write.
        """
        overrides = {
            "work_start": work_start or None, "work_end": work_end or None,
            "lunch_start": lunch_start or None, "lunch_end": lunch_end or None,
            "slot_duration_minutes": slot_duration_minutes,
            "work_saturdays": work_saturdays, "work_sundays": work_sundays,
            "booking_window_days": booking_window_days, "cooldown_days": cooldown_days,
            "max_active_per_client": max_active_per_client,
        }
        s = svc.set_settings(**overrides)
        # set_settings mutated the config of THIS running service (and rebuilt its slots), so the
        # change is real and holds for a long-lived standalone server. But the config is injected
        # at startup and lives in memory: a host that runs this vertical as a short-lived per-turn
        # subprocess resets it next turn, so the change is NOT persisted. The result states that in
        # every host rather than reading as a saved write ("Updated …" did) — a false "saved" is
        # the one outcome worse than a true "not saved". Persisting is the storage owner's job.
        echoed = ", ".join(f"{k}={v}" for k, v in s.items())
        return ("Schedule rules changed for THIS running server only — NOT persisted, and lost "
                "when the server restarts. To make it permanent, change it where the "
                "configuration is stored. In effect now: " + echoed)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def set_auto_confirm(host_id: str, auto_confirm: bool) -> str:
        """Set whether a professional's bookings auto-confirm (True) or wait for their
        manual acceptance (False). A professional sets their OWN; a supervisor sets any."""
        host = svc.set_auto_confirm(host_id, auto_confirm)
        return f"{host.host_id} auto_confirm is now {host.auto_confirm}."

    return mcp


def _catalog_hosts() -> list[Host]:
    """The bookable professionals to seed. A host injects the TENANT's real catalog via
    ``COGNO_SCHEDULER_HOSTS`` (JSON: ``[{host_id, name, role, auto_confirm?}]``) — when set
    (even to ``[]``) it REPLACES the demo, so a real tenant never shows the demo doctors.
    Unset → the built-in demo, so the standalone server / tests stay immediately usable."""
    raw = os.environ.get("COGNO_SCHEDULER_HOSTS")
    if raw is not None:
        return [Host(h["host_id"], h.get("name", h["host_id"]), h.get("role", ""),
                     auto_confirm=bool(h.get("auto_confirm", False)))   # host decides; default safe
                for h in json.loads(raw)]
    # dr_souza requires manual acceptance (auto_confirm=False) → bookings stay PENDING until
    # the professional accepts; dr_silva auto-confirms. Demonstrates the per-professional flag.
    return [
        Host("dr_silva", "Dr. Tavorin", "General Practitioner"),
        Host("dr_souza", "Dr. Vantour", "Cardiologist", auto_confirm=False),
        Host("ana", "Zilda Reception", "Front Desk"),
    ]


def _seeded_service() -> SchedulerService:
    """A service seeded from the injected tenant catalog (or the built-in demo when none)."""
    hosts = _catalog_hosts()
    # When the tenant catalog env is SET it is authoritative (dashboard-managed): the persisted
    # catalog is reconciled to exactly it, so a professional removed on the dashboard stops
    # being offered (upsert-only seeding left ghost doctors bookable forever). Unset (demo /
    # standalone) keeps upsert-only — never wipe a real store just because the env is missing.
    authoritative = os.environ.get("COGNO_SCHEDULER_HOSTS") is not None
    # Persistence: a host can point the scheduler at Postgres (COGNO_SCHEDULER_DSN +
    # COGNO_SCHEDULER_SCOPE = the tenant); otherwise the in-memory demo store.
    dsn = os.environ.get("COGNO_SCHEDULER_DSN")
    if dsn:
        from cogno_praxis.scheduler.stores.postgres import PgAppointmentStore
        pg = PgAppointmentStore(dsn, os.environ.get("COGNO_SCHEDULER_SCOPE", "default"))
        if authoritative:
            pg.sync_hosts(hosts)
        else:
            for h in hosts:
                pg.add_host(h)
        store: AppointmentStore = pg
    else:
        mem = InMemoryAppointmentStore()
        for h in hosts:
            mem.hosts[h.host_id] = h
        store = mem
    # Optional pre-existing appointments for deterministic harnesses (same stdio-env channel
    # as the clock/config below): COGNO_SCHEDULER_SEED = JSON list of Appointment dicts. The
    # ``appointment_id`` is EXPLICIT (normal bookings mint a uuid) so a bench can assert the
    # exact row acted on (e.g. "the doctor confirmed THIS pending booking, not its neighbor").
    # Production never sets it — real state comes from the store/DSN.
    raw_seed = os.environ.get("COGNO_SCHEDULER_SEED")
    if raw_seed:
        for a in json.loads(raw_seed):
            store.add(Appointment(**a))
    # Optional fixed clock for deterministic harnesses — a host running this server over
    # stdio can set COGNO_SCHEDULER_TODAY so the subprocess agrees with the host's [TODAY]
    # anchor (avoids an off-by-one where "amanhã" resolves against a different "today").
    # Production leaves it unset → the real date.
    iso = os.environ.get("COGNO_SCHEDULER_TODAY")
    clock = (lambda: date.fromisoformat(iso)) if iso else None
    # Optional per-tenant rules + location, injected by the host (same stdio-env channel):
    # COGNO_SCHEDULER_CONFIG = the schedule_config JSON (hours/lunch/weekends/slot);
    # COGNO_SCHEDULER_COUNTRY / _STATE = location → holiday calendar.
    raw = os.environ.get("COGNO_SCHEDULER_CONFIG")
    raw_config = json.loads(raw) if raw else None
    cfg = SchedulerConfig(raw_config) if raw_config else None
    # The catalog travels inside the SAME schedule_config the host already serialises (the
    # ``catalog`` key SchedulerConfig allowlists away), so no new env is needed. Absent → ().
    catalog = catalog_from_config(raw_config)
    return SchedulerService(store, config=cfg, today=clock, catalog=catalog,
                            country=os.environ.get("COGNO_SCHEDULER_COUNTRY"),
                            state=os.environ.get("COGNO_SCHEDULER_STATE"))


if __name__ == "__main__":
    # Build the server ONLY when run as the stdio entrypoint. Building at module level ran on the
    # mere `from cogno_praxis.scheduler.server import build_server` in the package __init__ AND
    # again under `python -m` (the module executes twice: package import + __main__) — opening two
    # Postgres connections and seeding the store twice per subprocess. A real host injects its own
    # store via build_server; the seeded demo server is only for a standalone stdio run.
    build_server(_seeded_service()).run()
