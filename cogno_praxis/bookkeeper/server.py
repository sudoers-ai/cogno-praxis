"""The ``bookkeeper`` (financial) vertical as a FastMCP server.

A thin MCP wrapper over :class:`BookkeeperService`. The host connects via ``cogno-mcp``
(``MCPDispatcher``), so the EGO sees these as ordinary tools. Tool ``annotations``
(readOnlyHint / destructiveHint) flow through cogno-mcp into the EGO's read-only mask +
confirmation gate.

``remove_by_search`` is mutating and deliberately carries NO ``destructiveHint`` — the one tool
here that does not, and the reason is the whole distinction between the EGO's second and third
confirmation gates:

    gate B  ``destructiveHint`` → ``requires_confirmation``, decided per tool NAME, BEFORE the
            call runs. It can say a deletion is coming; it can never say WHICH row.
    gate C  the call RAN, READ, and says about THIS call "I did not commit — ask first", with
            the date, the description and the amount it selected, plus the siblings the same
            accent-folded substring query also caught.

Gate B PRE-EMPTS gate C by construction: a tool it holds never executes, so the grounded
question is never asked. Under the old annotation this tool's gate-C proposal — shipped in #89 —
could not fire at all. The annotation is not a protection this drops but a protection it moves
to the channel that can carry the per-CALL fact; the write path here is unreachable without
``confirm_tx_id``, an id the caller can only have learned from a proposal (``service`` pins that
structurally, and ``tests/unit/test_tool_annotations.py`` measures it rather than believing it)
— and which the proposal no longer PRINTS, so the only route to it is the ``_meta`` channel and
the layer that asks the human. See :func:`_removal_proposal_text` for what that cost twice.

``build_server(service)`` is the only injection seam (the host builds a service over its own
store adapter). There is no module-level ``mcp``: importing this module opens nothing, whatever the
environment holds, and only running it reads ``COGNO_BOOKKEEPER_DSN`` / ``COGNO_PG_DSN``.

Run standalone (stdio; in memory without a DSN):  ``python -m cogno_praxis.bookkeeper.server``
"""

from __future__ import annotations

import os
from datetime import date
from typing import Optional

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent, ToolAnnotations

from cogno_praxis.bookkeeper.arithmetic import MathError, evaluate, format_number
from cogno_praxis.bookkeeper.engine import BookkeeperError
from cogno_praxis.bookkeeper.service import BookkeeperService, RemovalProposal
from cogno_praxis.bookkeeper.store import BookkeeperStore, InMemoryBookkeeperStore


# ── The gate-C channel: how this server tells cogno-anima "I ran, I read, I did not commit" ──
#
# These two keys are cogno-mcp's (``cogno_mcp.META_NEEDS_CONFIRMATION`` /
# ``META_CONFIRM_ARGUMENTS``) and they are DUPLICATED here rather than imported: this vertical
# has no runtime dependency on the bridge — a host may reach these tools in-process, or over a
# transport that is not MCP — and a skill that could only speak gate C by importing its client
# would have the dependency arrow backwards.
#
# A duplicated contract needs a pin in BOTH directions, which is what
# ``tests/integration/test_bookkeeper_via_mcp.py`` does: it asserts these literals ARE the
# constants cogno-mcp reads, so renaming a key on either side is red rather than silent. Silent
# is the direction that matters here — a key nobody reads makes the proposal look like a commit.
_META_NEEDS_CONFIRMATION = "cogno-mcp/needs_confirmation"
_META_CONFIRM_ARGUMENTS = "cogno-mcp/confirm_arguments"


# ── _REFUSALS_RAISE: why a write that wrote nothing may not RETURN a sentence ─────────────
#
# A FastMCP tool that RETURNS is a successful call, and cogno-mcp stamps a successful call on a
# non-read-only tool as ``ToolResult(ok=True, side_effect=True)`` — the exact pair
# ``committed_this_turn`` counts as "this turn wrote". So on the three mutating tools here a
# polite sentence about NOT writing declared a write.
#
# Measured on one production turn: ``remove_by_search`` matched nothing, answered "No
# transaction of yours matches ... — nothing removed.", and the turn came out
# ``guards.committed=True``. **Escrita declarada, zero linhas escritas** — and the cost is not
# the bad number itself: ``committed`` is what the promise auditor and the grounding rules read
# to ask "was there a write behind this claim?", so a false TRUE does not make the
# anti-fabrication net fail, it SWITCHES IT OFF. From there "registei a sua despesa" looks
# supported by a write that never happened. One turn in 1007 — one case, not a class.
#
# Raising lands as ``isError`` → ``ok=False`` → ``side_effect=False``, and the sentence still
# reaches the model as ``ToolResult.error`` (fed back so it self-corrects), so nothing the
# contact is told changes. It is the rule ``coordinator/service.py`` already states for
# ``send_schedule_to_calendar`` ("**It RAISES on every path that did not send**") and the one
# ``companies/server.py`` adopted for its refusals; these three were the siblings both of those
# notes were describing.
#
# What is NOT covered here, deliberately: an IDEMPOTENT no-op — a call that changed nothing
# because the desired state already held ("was ALREADY CONFIRMED — no change was made"). That
# is a result the judge has been taught to read, and re-labelling it as a failure is a
# different question with a different answer.


#: en-US grouping onto pt-BR grouping, in ONE pass. ``str.translate`` maps each character
#: from the ORIGINAL string, so the two separators swap rather than chase each other — a
#: two-step ``.replace`` would turn every "," into "." and then every "." back into ",".
_TO_PT_BR = str.maketrans({",": ".", ".": ","})


def _brl(v: float) -> str:
    """``1250.0`` → ``"R$ 1.250,00"``. pt-BR grouping: '.' thousands, ',' decimal.

    This emitted the en-US grammar — ``"R$ 1,250.00"`` — and that is not cosmetic here, for
    three reasons that compound.

    It is the grammar the CONTACT does not use. Over the whole ``turn_traces`` table: of the
    19 money tokens contacts typed at this vertical, 18 carry a comma decimal (``R$ 45,00``);
    of the 160 the tools answered with, 159 carried a dot decimal (``R$ 45.00``). The two
    halves of one conversation in two grammars.

    Nothing downstream reconciled them, and the voice prompt forbids trying: it says to keep
    tool-formatted figures intact, and the SUPEREGO's preserved-term backstop flags a figure
    the executor grounded that appears ALTERED in the reply — so a voicer that localised the
    number would be the one flagged.

    And it is the repo's own declaration of the format: ``cogno_praxis.grounding._PT.money``
    recognises ``1.234,56`` while ``_EN.money`` recognises ``1,234.56``. The anti-fabrication
    money anchor for the pt bundle was reading for one grammar while this function wrote the
    other; a reply quoting a bare en-formatted figure did not match it at all.
    """
    return f"R$ {v:,.2f}".translate(_TO_PT_BR)


def _entry_line(t: dict) -> str:
    return f"{t['date']} [{t['kind']}] {t['description']} = {_brl(t['amount'])}"


def _removal_proposal_text(p: RemovalProposal, query: str) -> str:
    """Render a proposal that QUOTES the ledger it just read — and NOT the id that commits it.

    The grounding of this text is the point, not a nicety: a question phrased per tool name can
    only say "this deletes something", while this one names the date, the description and the
    amount that the query actually selected — and says how many siblings it also matched, which
    is the ambiguity a bare "confirma?" hides. It deliberately does NOT start with the
    ``Removed: `` marker the grounding backstop reads (``bookkeeper/grounding.py``): nothing was
    removed, and the marker is how the rest of the system knows the difference.

    **The id is not in here, and that is the point.** A printed secret is not a secret, it is a
    suggestion. This text used to end with ``confirm_tx_id='a1b2c3…'`` and an instruction to
    call the tool again — i.e. it handed the model the commit key and told it to use it. What
    the model did with that is measured, twice, in ``turn_traces``: it put a VALUE in the id
    field (``confirm_tx_id="45.00"`` on turn 1380; ``confirm_tx_id="45"`` on turn 1420) — and on
    1420 it did so **with the correct id in the text it had just been handed**. That is not the
    model failing a copy; it is the text inviting a copy that nothing needed. The id travels in
    the block's ``_meta`` instead, to the layer that asks the human and replays the call, so the
    only route from proposal to commit runs through the confirmation. Same shape, same reason,
    as ``companies/server.py``'s ``_deletion_proposal_text``.

    What the contact needs in order to DECIDE stays, all of it: the date, the description and
    the amount of the row this would remove, and every sibling the same query also matched. A
    proposal the contact cannot check is not a confirmation — dropping the id must not cost the
    line that identifies which R$ 45,00 is on the table.
    """
    lines = [f"NOT REMOVED — nothing was deleted. Searching {query!r} in YOUR entries selected:",
             f"  {_entry_line(p.entry)}"]
    if p.others:
        lines.append(f"{len(p.others)} other entry(ies) also match {query!r} and were left alone:")
        lines.extend(f"  {_entry_line(o)}" for o in p.others)
    lines.append(
        "Tell the user EXACTLY which entry (date, description, amount) you are about to remove "
        "and get their agreement. Do NOT call remove_by_search again yourself: this removal is "
        "already held, and it commits only after the user agrees.")
    return "\n".join(lines)


def build_server(service: Optional[BookkeeperService] = None, *,
                 name: str = "cogno-bookkeeper") -> FastMCP:
    """Build a FastMCP server bound to a service (inject a store-backed one in prod/tests)."""
    svc = service or BookkeeperService()
    mcp = FastMCP(name)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def add_income(description: str, amount: str, identity_id: str = "",
                   client: str = "", date: str = "") -> str:
        """Record an income (entrada). The system holds the call and asks the user to confirm."""
        # The refusal RAISES rather than returning "ERROR: ..." — see _REFUSALS_RAISE.
        tx = svc.add_income(description, amount, identity_id, client_name=client, tx_date=date)
        who = f" ({tx.client_name})" if tx.client_name else ""
        return f"Income recorded: {tx.description}{who} = {_brl(tx.amount)} on {tx.tx_date}."

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def add_outcome(description: str, amount: str, identity_id: str = "", date: str = "") -> str:
        """Record an expense (saída). The system holds the call and asks the user to confirm."""
        # The refusal RAISES rather than returning "ERROR: ..." — see _REFUSALS_RAISE.
        tx = svc.add_outcome(description, amount, identity_id, tx_date=date)
        return f"Expense recorded: {tx.description} = {_brl(tx.amount)} on {tx.tx_date}."

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_summary(identity_id: str = "", role: str = "", date_from: str = "",
                    date_to: str = "") -> str:
        """Financial summary — totals + entries, scoped to the caller's role."""
        s = svc.get_summary(identity_id, role, date_from=date_from, date_to=date_to)
        lines = [f"Income:  {_brl(s['total_income'])} ({s['income_count']} entries)",
                 f"Expense: {_brl(s['total_outcome'])} ({s['outcome_count']} entries)",
                 f"Net:     {_brl(s['net'])}"]
        for t in s["incomes"] + s["outcomes"]:
            tag = "+" if t["kind"] == "income" else "-"
            who = f" ({t['client']})" if t["client"] else ""
            lines.append(f"  {tag} {t['date']} {t['description']}{who}: {_brl(t['amount'])}")
        return "\n".join(lines)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def list_clients() -> str:
        """List known clients."""
        clients = svc.list_clients()
        if not clients:
            return "No clients recorded yet."
        return "\n".join(f"{c['client_id']}: {c['name']}" for c in clients)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def search(query: str, identity_id: str = "", role: str = "", date_from: str = "",
               date_to: str = "") -> str:
        """Search transactions by keyword or by exact amount (and optional date range).

        "material" matches the description; "45", "45,00" and "R$ 45,00" all match every
        entry whose amount is exactly 45.00 (never 450.00)."""
        hits = svc.search(query, identity_id, role, date_from=date_from, date_to=date_to)
        if not hits:
            return f"No transactions match {query!r}."
        return "\n".join(f"{t['date']} [{t['kind']}] {t['description']}: {_brl(t['amount'])}"
                         for t in hits)

    # Mutating, and NOT declared destructive — see the module docstring. ``destructiveHint``
    # would make gate B hold this tool by NAME and it would never run, so the grounded question
    # below could never be asked. The hold it gives up is not lost: the call itself raises gate
    # C, per CALL, with what it read.
    #
    # No return annotation, deliberately, and it is a real constraint rather than a style
    # choice: FastMCP builds ``outputSchema`` from the return type and then VALIDATES against
    # it, so a ``-> str`` here makes returning a ``TextContent`` raise (measured on mcp 1.16.0:
    # "Input should be a valid string"). Annotating the union instead would keep the schema, but
    # it would advertise an MCP transport type as this tool's business payload and dump the
    # envelope into ``structuredContent``. The proposal's PROSE is the point; the schema for it
    # was ``{result: string}``, which said nothing. Same choice, same reason, as cogno-mcp's own
    # reference server. ``call_tool`` therefore returns a bare block list for this ONE tool.
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False))
    def remove_by_search(query: str, identity_id: str = "", confirm_tx_id: str = ""):
        """Remove YOUR most recent transaction matching the query. TWO STEPS — destructive.

        The query selects on an entry's DESCRIPTION/client OR on its exact AMOUNT: "45",
        "45,00" and "R$ 45,00" all find the 45.00 entry, and none of them finds the 450.00
        one. Prefer the words when you have them — a figure can be shared by several entries,
        and then this answers with all of them and you must ask WHICH.

        Called with the query alone it deletes NOTHING: it searches your entries and answers
        with the exact entry it would remove (date, description, amount) and lists any other
        entry the same query also matched. Relay that entry to the user and get their
        agreement; the confirmation is carried back for you.

        confirm_tx_id: HOST-SUPPLIED. Never invent, guess or copy it — a value you write here
            is refused and the removal is proposed again.
        """
        outcome = svc.remove_by_search(query, identity_id, confirm_tx_id=confirm_tx_id)
        if outcome.removed is not None:
            return f"Removed: {_entry_line(outcome.removed)}."
        if outcome.proposal is None:
            # NOTHING MATCHED, so nothing was deleted — and a RETURN here would have the MCP
            # bridge stamp this call ``side_effect=True``. See _REFUSALS_RAISE. It still RAISES,
            # so the turn does not declare a write it did not make; what changed is the SENTENCE.
            #
            # A lookup that came up empty is not a failure, and the old wording could not say so.
            # It reaches the model on ``ToolResult.error`` — the channel a model reads as "the
            # thing you tried did not work" — and the model duly relayed it: over the whole
            # ``turn_traces`` table, three turns drafted "Não consegui remover" / "Não foi
            # possível remover", one adding "A despesa permanece registrada". Nothing was
            # attempted, so nothing failed.
            #
            # Worse than the invented failure is the claim underneath it — that the entry is not
            # in the books. This tool cannot know that: it searched ONE wording, over the rows of
            # ONE identity. Saying it to the owner of those books is a false statement about their
            # own data, which is not an error message but misinformation they will act on.
            #
            # So the sentence says what happened (a search, empty), what it does NOT establish
            # (absence), and what to do next (list, then ASK). ``nothing removed.`` is kept
            # verbatim: ``grounding.NO_MATCH_MARKER`` greps it as a substring and
            # ``tests/unit/test_a_write_that_wrote_nothing.py`` pins the pair.
            raise BookkeeperError(
                f"Searched YOUR entries for {query!r} by description and by amount and found "
                "none — nothing removed. This was a LOOKUP that came up empty: nothing was "
                "attempted and nothing failed. Do NOT tell the user the removal failed, and do "
                "NOT tell them the entry is not in the system — you searched one wording, over "
                "the entries recorded under this identity only. Call get_summary (or search) to "
                "list what is actually there, then ASK the user which entry they mean.")
        # The prose stays the text; the machine-readable half rides in the block's ``_meta``
        # beside it. ``confirm_arguments`` names the argument THIS tool needs in order to
        # commit — the vertical's own business, never invented by the layer above.
        return TextContent(
            type="text",
            text=_removal_proposal_text(outcome.proposal, query),
            _meta={_META_NEEDS_CONFIRMATION: True,
                   _META_CONFIRM_ARGUMENTS: {
                       "confirm_tx_id": outcome.proposal.confirm_tx_id}},
        )

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_usage() -> str:
        """AI cost/tokens when the host's token_cost_analytics is NOT among this turn's tools:
        says that report is not available here. Returns no figures — AI cost is never in the
        books."""
        return svc.usage_note()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def math(expression: str) -> str:
        """Compute an arithmetic expression EXACTLY: + - * / ** and parentheses over numbers
        the user gave you (a price, a percentage, a quantity). Use it for reajustes, markups,
        rateios, juros simples — e.g. '1850 * 1.08', '(1200 - 340) / 4'. NEVER do arithmetic
        in your head. Decimals use '.', never ',' (1234.56). This does NOT read the books:
        totals, balances and period summaries come from get_summary/search — never fetch
        entries in order to add them up here."""
        try:
            value = evaluate(expression)
        except MathError as exc:
            # Recoverable: the EGO feeds the text back so the model can fix the expression.
            # Say what to DO, not only which forms exist — an error naming only forms gets
            # the same wrong input reworded (the resolve_date lesson).
            return (f"ERROR: could not compute {expression!r}: {exc}. Send a plain arithmetic "
                    "expression over the numbers you already have, e.g. '1850 * 1.08'. "
                    "If a number is missing, ASK the user for it instead of guessing.")
        return f"{expression} = {format_number(value)}"

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def help() -> str:
        """What the bookkeeper does (scope guardrail)."""
        return svc.help_note()

    return mcp


def _seeded_service() -> BookkeeperService:
    """Build a service from the injected per-tenant env (Postgres when a DSN is set)."""
    dsn = os.environ.get("COGNO_BOOKKEEPER_DSN") or os.environ.get("COGNO_PG_DSN")
    store: BookkeeperStore
    if dsn:
        from cogno_praxis.bookkeeper.stores.postgres import PgBookkeeperStore
        store = PgBookkeeperStore(dsn, os.environ.get("COGNO_BOOKKEEPER_SCOPE", "default"))
    else:
        store = InMemoryBookkeeperStore()
    iso = os.environ.get("COGNO_BOOKKEEPER_TODAY")
    clock = (lambda: date.fromisoformat(iso)) if iso else None
    return BookkeeperService(store, today=clock)


if __name__ == "__main__":
    # Build the server ONLY when run as the stdio entrypoint, like the scheduler and the companies
    # vertical: at module level it ran on a mere import of `build_server`, and an import that finds
    # a DSN in the environment would open that database and run its DDL.
    build_server(_seeded_service()).run()
