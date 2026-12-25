"""Company registration — the domain logic, over a :class:`CompanyStore`.

Ported from the host's ``company_registration`` skill + ``company_adapter`` (2026-09-06). Two
rules travel with it unchanged, and both are refusals BEFORE the store is touched:

* **an empty name is refused** — the row's whole meaning is its name;
* **CNPJ: optional to give, VALIDATED when given.** A company registration with no tax number
  is a normal registration — plenty of a tenant's clients are informal, and refusing them would
  make the vertical useless for exactly the contacts it was built for. A registration with a
  WRONG one is worse than one with none: it is a legal identifier that will be read back,
  copied into an invoice and matched against a public register, and nobody downstream
  re-checks it.

**A refused write is never a success.** Every path out of :meth:`CompanyService.register` that
did not reach the store raises :class:`CompanyError`; the server turns that into an MCP error
result, which is ``ok=False`` at the EGO. That mapping is not decoration — see the note in
``server.py`` on why this vertical does NOT use the sibling verticals' ``return "ERROR: ..."``
convention.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from cogno_praxis.authorship import caller_id, recorded_by
from cogno_praxis.companies.confirmations import (
    DEFAULT_CONFIRMATION_TTL_S,
    ConfirmationStore,
    InMemoryConfirmationStore,
    confirmation_subject,
    mint_token,
)
from cogno_praxis.companies.identifiers import (
    cnpj_is_acceptable,
    company_id_for,
    fold,
    normalize_cnpj,
)
from cogno_praxis.companies.store import (
    Company,
    CompanyStore,
    InMemoryCompanyStore,
    is_oversight,
)


# The ONE refusal for a write to a company that is not the caller's — `_mine_or_refuse` (update,
# delete) and `register` over a name already on file. One text, so the two write paths leave the
# same auditable outcome and a reader of the trace cannot tell them apart by wording.
_NOT_YOURS = ("Essa empresa foi cadastrada por outra pessoa — só posso alterar ou remover as "
              "que você mesmo cadastrou.")


class CompanyError(RuntimeError):
    """A call that was REFUSED — nothing was written.

    Used for a REFUSAL, never for "you may not see that". The difference is deliberate and it
    is the lesson of a live turn: a limit that leaves this vertical as an ERROR arrives at the
    contact as *"não consegui acessar"* — the voice reads a failure and apologises for the
    system instead of stating the boundary. So the READ tools never raise for scope: they
    answer normally and SAY the limit in their own words (:meth:`CompanyService.scope_note`).

    The WRITE tools DO raise on a cross-identity attempt, and that is not an exception to the
    rule but the other half of it. A mutating tool that returned a limit as ordinary text comes
    back through cogno-mcp as ``ToolResult(ok=True, side_effect=True)`` — a write that never
    happened, counted by the host's ``committed_this_turn`` and shown to every anti-fabrication
    net as a commit. So the transport for those is an error and the WORDING is a limit, which
    is the most this layer can do about it; the reason is written here rather than left for the
    next reader to rediscover from the two rules pulling against each other.
    """


@dataclass(frozen=True)
class DeletionProposal:
    """What :meth:`CompanyService.delete` answers when it has READ but not committed.

    ``confirm_token`` is a **one-time secret this proposal MINTED** — random, bound to the
    ``(identity, company)`` pair, valid for a bounded time and spendable once. It is what makes
    the second call a second call: the caller cannot have it before the first one ran.

    Until 2026-09-06 this field was ``confirm_company_id`` and the prose here claimed it "can
    only be learned from this proposal". That was **false**: it was the row's own
    ``company_id``, which is the tool's required first argument and is derived from the
    accent-folded name, so a single call with the id on both ends removed the company with
    nothing proposed to anybody. Measured through the real chain, then fixed here rather than
    re-described. See :mod:`cogno_praxis.companies.confirmations`.

    Gate C is still the right gate for this tool, for the reason that has not changed: gate B
    decides by tool NAME before anything runs and can only say "a deletion is coming"; this one
    ran, read the row, and can say WHICH company.
    """

    company: Company
    confirm_token: str


@dataclass(frozen=True)
class FieldChange:
    """One field that MOVED, named the way the caller names it.

    ``field`` is the ARGUMENT name (``segment``, ``guidelines``, …) and not a prose label, on
    purpose: the reader of this is the model that just chose an argument, and the one thing it
    has to be able to check is whether the field it changed is the field the user named. A
    pretty label would be readable and uncheckable.
    """

    field: str
    before: str
    after: str


@dataclass(frozen=True)
class UpdateOutcome:
    """What :meth:`CompanyService.update` wrote — the row AND the fields that moved.

    The pair travels together because the answer has to name the change and not only the
    result: a company line rendered after the write reads the same whether the caller corrected
    the segment it meant to or overwrote the brand guidelines it did not mention.
    """

    company: Company
    changes: "tuple[FieldChange, ...]"


@dataclass(frozen=True)
class DeletionOutcome:
    """Either the row LEFT (``removed``) or a grounded question was asked (``proposal``)."""

    removed: "Optional[Company]" = None
    proposal: "Optional[DeletionProposal]" = None


class CompanyService:
    """Register and read back the companies of one scope. Sync, like its store port."""

    def __init__(self, store: Optional[CompanyStore] = None, *,
                 clock: Callable[[], float] = time.time,
                 confirmations: Optional[ConfirmationStore] = None,
                 confirmation_ttl_s: float = DEFAULT_CONFIRMATION_TTL_S) -> None:
        self.store: CompanyStore = store if store is not None else InMemoryCompanyStore()
        self._clock = clock
        # The in-memory default is right for a test and WRONG for production, and the reason is
        # in `confirmations`: the vertical is a subprocess per turn, so the two steps of a
        # removal run in two processes. `server._seeded_service` injects the Postgres adapter
        # beside the Postgres company store, from the same DSN.
        self.confirmations: ConfirmationStore = (
            confirmations if confirmations is not None else InMemoryConfirmationStore())
        self._confirmation_ttl_s = float(confirmation_ttl_s)

    def register(self, name: str, *, cnpj: str = "", visual_identity: str = "",
                 guidelines: str = "", segment: str = "", identity_id: str = "") -> Company:
        """Persist one company and return the stored row. Raises :class:`CompanyError`.

        ``identity_id`` is the AUTHOR — an opaque string the host injects (it is never a value
        the model chooses). It is recorded on creation and never replaced afterwards.

        **Registering a name already on file is a WRITE to that row**, because the key is the
        name — the same write :meth:`update` makes — so it is decided by the same ownership
        rule (:meth:`_registered_by`) and refused with the same :class:`CompanyError`. Only the
        author corrects a company this way. A company whose author is blank has NO owner, so
        nobody does — identified or anonymous; adopting one is an admin path this vertical does
        not have. There is no staff bypass HERE, deliberately: this tool declares no ``role``,
        so the host injects none, and staff correct someone else's company through
        :meth:`update`, which takes one. A refusal never falls back to "create
        another": a second row for the same name is exactly what the derived key prevents.

        **A field that was NOT supplied is left as it is**, which is the same rule
        :meth:`update` states and, until 2026-09-06, the rule this method did not keep. The tool
        promises that registering a company already on file UPDATES its record, and the row it
        built carried a default for every argument it was not given: measured on the base
        commit, correcting the guidelines of a company that had a CNPJ, a segment and a visual
        identity **wiped all three** — ``EXCLUDED.cnpj``/``EXCLUDED.segment``/
        ``EXCLUDED.visual_identity`` in the store's ``ON CONFLICT``, and the caller had asked to
        change one field. Blanking a field is still not expressible here, exactly as in
        :meth:`update`: it is the rarer act and the ambiguous spelling of it is the dangerous
        one.

        The merge lives HERE and not in the store because both stores would need it and a rule
        two adapters re-derive is a rule the second adapter gets wrong alone — the in-memory
        one already keeps ``created_at``/``created_by`` for exactly this reason, and that is as
        far as a store can reasonably go.
        """
        cname = (name or "").strip()
        if not cname:
            raise CompanyError("company_name is required — say which company to register.")
        clean = normalize_cnpj(cnpj)
        if not cnpj_is_acceptable(clean):
            # NAMING THE FIELD is the requirement, not a nicety: this refusal is fed back to
            # the EGO, and "não consegui cadastrar" with no field named leaves the model
            # guessing which of four arguments to ask about — so it re-sends the same wrong one,
            # or asks for the company name again. The VALUE is deliberately not echoed: the
            # contact typed it and already has it, and repeating a document-shaped number into
            # the reply buys nothing while adding a span for every downstream guard to decide
            # about.
            raise CompanyError(
                "O CNPJ informado (campo `cnpj`) não é válido: confira os 14 dígitos e os "
                "dígitos verificadores, ou deixe o campo em branco — o CNPJ é opcional no "
                "cadastro.")
        key = company_id_for(cname)
        try:
            prior = self.store.get(key)
        except Exception as exc:  # noqa: BLE001 — the merge READS, and a read can fail too
            # Same contract as the upsert below, and it needs saying because this read is new:
            # every path out of `register` that did not reach the store raises `CompanyError`,
            # so the EGO gets a recoverable `ToolResult(ok=False)` and feeds it back. A raw
            # store exception escaping HERE would be wrapped in `ToolExecutionError` and
            # PROPAGATED instead — a Postgres blip would kill the turn rather than let the
            # model say "não consegui cadastrar agora".
            raise CompanyError(
                f"Não consegui salvar o cadastro da empresa agora ({type(exc).__name__}).") from exc
        if prior is not None and not self._registered_by(prior, identity_id):
            raise CompanyError(_NOT_YOURS)
        brand = dict(prior.visual_identity or {}) if prior is not None else {}
        for field, value in (("visual_identity", visual_identity), ("guidelines", guidelines)):
            if value:
                brand[field] = value
        now = self._clock()
        row = Company(company_id=key, name=cname,
                      cnpj=(clean or (prior.cnpj if prior is not None else "")),
                      segment=((segment or "").strip()
                               or (prior.segment if prior is not None else "")),
                      visual_identity=brand, created_by_user_id=caller_id(identity_id),
                      created_at=now, updated_at=now)
        try:
            return self.store.upsert(row)
        except Exception as exc:  # noqa: BLE001 — any store failure is "it did not land"
            # Only the exception's CLASS travels. The message can carry the DSN, a role name or
            # a column value, and this string ends up in the tool's output and from there in a
            # turn trace.
            raise CompanyError(
                f"Não consegui salvar o cadastro da empresa agora ({type(exc).__name__}).") from exc

    def get(self, company_id: str) -> Optional[Company]:
        return self.store.get(company_id)

    def list_companies(self) -> "list[Company]":
        return self.store.list_companies()

    def registration_payload(self, row: Company) -> "dict[str, Any]":
        """The tool's answer, as a MAPPING — rendered by the server, read by the host's focus.

        The keys and their order are the ones the host's native skill produced before this
        vertical existed (``cogno_host/company_registration.py``), and they are preserved
        deliberately: ``cogno_host.company_focus`` decides which company a session is talking
        about by reading ``company_id``/``company_name`` out of this very answer. Renaming a
        key here does not fail anywhere — the focus simply stops moving, and a later planning
        turn is built for the wrong company while the text still reads plausibly.

        ``cnpj`` is the stored, NORMALISED form ('' when none was supplied). It is here so the
        executor can ground a read-back on what LANDED rather than on what the contact typed,
        which is the difference between confirming a record and repeating an argument.

        **Every value now comes off the stored row**, ``segment`` included. The two brand
        fields used to be the ARGUMENTS echoed back, which was already the weaker answer and
        became a false one the day a registration stopped blanking what it was not given: a
        correction supplying only ``guidelines`` echoed ``visual_identity: ''`` for a company
        that has one, and the model reading that back tells the contact their visual identity
        is empty. Same reason as ``cnpj``, one paragraph up — this is what LANDED.
        """
        return {
            "company_id": row.company_id,
            "company_name": row.name,
            "cnpj": row.cnpj,
            "segment": row.segment,
            "visual_identity": str((row.visual_identity or {}).get("visual_identity") or ""),
            "guidelines": str((row.visual_identity or {}).get("guidelines") or ""),
            "message": f"Successfully registered company brand profile for '{row.name}'.",
        }

    # ── visibility ───────────────────────────────────────────────────────────────────────
    @staticmethod
    def _registered_by(row: Company, identity_id: str) -> bool:
        """Did ``identity_id`` register ``row``? A BLANK id registered nothing.

        The ONE ownership rule (:func:`cogno_praxis.authorship.recorded_by`, which the bookkeeper
        reads too), read by :meth:`_visible` (what a scoped caller sees) and by
        :meth:`_mine_or_refuse` (what they may write). It is one function because it was two
        copies and they had drifted: the view refused a blank id, the write gate compared
        ``'' != ''``, found them equal and let the write through.

        The blank case is not an edge. ``created_by_user_id`` defaults to ``''`` — a company
        registered by an anonymous visitor carries it, and so does any row whose author is
        later blanked by an identity purge — and the host STRIPS ``identity_id`` from the call
        when it has no id for the caller (``cogno_host/rbac.py``), so an anonymous visitor
        arrives here as ``''``. Matching blank to blank would hand that visitor every
        authorless company there is.
        """
        return recorded_by(row.created_by_user_id, identity_id)

    def _visible(self, identity_id: str, role: str) -> "list[Company]":
        """Every company this caller may see, newest identity rule first.

        Unscoped for staff; for anyone else, the companies THEY registered. The match is on
        ``created_by_user_id``, the field the host stamps from the authenticated identity — a
        value the model never supplies (the host's RBAC injects ``identity_id`` and PRUNES it
        from the schema the model reads).

        A blank ``identity_id`` on a scoped caller sees NOTHING rather than everything. That is
        the direction a missing value has to take: an anonymous visitor with no id would
        otherwise match every row whose author was also never recorded
        (:meth:`_registered_by`).
        """
        rows = self.store.list_companies()
        if is_oversight(role):
            return rows
        return [c for c in rows if self._registered_by(c, identity_id)]

    def scope_note(self, identity_id: str, role: str) -> str:
        """The LIMIT, in words, for a scoped caller — ``""`` when the caller sees everything.

        It travels appended to the read tools' own answers so that "I found nothing" and "I
        found nothing I am allowed to show you" are never the same sentence to the model. It is
        a limit, not an error: see :class:`CompanyError`.
        """
        if is_oversight(role):
            return ""
        return ("Só posso ver as empresas que você mesmo cadastrou — se a empresa foi "
                "cadastrada por outra pessoa, ela não aparece aqui.")

    def _mine_or_refuse(self, company_id: str, identity_id: str, role: str) -> Company:
        """The company, if this caller may WRITE to it. Raises a limit-worded refusal if not.

        The check is load-bearing and not a formality: ``company_id`` is DERIVED from the
        accent-folded name, so it is GUESSABLE — "Padaria Sol Nascente" is always
        ``padaria-sol-nascente``. A caller who cannot see a company through
        :meth:`_visible` can still name it, so the scope has to be re-decided on the way in
        rather than assumed from how the id was obtained.

        It is re-decided with the SAME rule the view uses (:meth:`_registered_by`), blank id
        included: what a scoped caller may write is exactly what they may see.
        """
        row = self.store.get((company_id or "").strip())
        if row is None:
            raise CompanyError(
                f"Não encontrei nenhuma empresa com o identificador {company_id!r}. "
                "Busque a empresa primeiro e use o identificador que a busca devolver.")
        if not is_oversight(role) and not self._registered_by(row, identity_id):
            raise CompanyError(_NOT_YOURS)
        return row

    # ── reads ────────────────────────────────────────────────────────────────────────────
    def list_visible(self, *, identity_id: str = "", role: str = "") -> "list[Company]":
        """Every company this caller may see. A LISTING, and listings choose nothing."""
        return self._visible(identity_id, role)

    def search(self, query: str, *, identity_id: str = "", role: str = "") -> "list[Company]":
        """The companies this caller may see whose name or CNPJ matches ``query``.

        Accent- and case-insensitive on the name (the same fold the key is derived with, so a
        contact who types "padaria sao joao" finds "Padaria São João"), and digits-only on the
        CNPJ so a punctuated number matches a stored bare one.
        """
        q = fold(query or "", punctuation=True).strip()
        digits = re.sub(r"\D", "", query or "")
        if not q and not digits:
            return []
        out = []
        for c in self._visible(identity_id, role):
            if q and q in fold(c.name, punctuation=True):
                out.append(c)
            elif digits and c.cnpj and digits in c.cnpj:
                out.append(c)
        return out

    # ── writes ───────────────────────────────────────────────────────────────────────────
    def update(self, company_id: str, *, name: str = "", cnpj: str = "",
               visual_identity: str = "", guidelines: str = "", segment: str = "",
               identity_id: str = "", role: str = "") -> UpdateOutcome:
        """Change the fields GIVEN on a company this caller may write to.

        It answers WHICH fields moved and not only the row, because the row alone cannot be
        checked: a company line rendered after the write reads the same whether the caller
        corrected the segment the user named or replaced the brand guidelines nobody mentioned.
        That was the measured loss — «corrige o segmento para X» arriving as
        ``guidelines="X"`` — and naming the change is what makes it visible to the model that
        must read the answer back to the person.

        **A call that changes nothing RAISES**, and the refusal distinguishes "you named no
        field" from "the company already holds those values". Returning would be worse than
        useless: a mutating tool that returns comes back through cogno-mcp as
        ``ToolResult(ok=True, side_effect=True)`` — a write that never happened, counted by the
        host's ``committed_this_turn`` and shown to every anti-fabrication net as a commit. The
        same reasoning as :class:`CompanyError`, applied to a no-op instead of a refusal.

        Only non-empty arguments are applied, and that is a rule with a victim if it is got
        wrong: a partial update that treated "" as "clear this field" would erase the brand
        guidelines of every company whose name a caller merely corrected. Clearing a field is
        not expressible here on purpose — it is a rarer act than correcting one, and the
        ambiguous spelling of it is the dangerous one.

        The NAME is the exception, and it is the sharp edge of this tool: ``company_id`` is
        derived from the name, so renaming a company would key a different row. It is therefore
        applied to the row's ``name`` and the KEY IS LEFT ALONE — the record keeps its identity
        and its history, and the id stops matching the name. That is the lesser of the two
        wrongs: re-keying would mean an insert plus an orphan, which is the same company twice.
        """
        row = self._mine_or_refuse(company_id, identity_id, role)
        clean = normalize_cnpj(cnpj)
        if cnpj and not cnpj_is_acceptable(clean):
            raise CompanyError(
                "O CNPJ informado (campo `cnpj`) não é válido: confira os 14 dígitos e os "
                "dígitos verificadores.")
        brand = dict(row.visual_identity or {})
        # Argument name, value asked for, value on file — in the order the tool documents them.
        # The value in this table is the value that gets WRITTEN below; there is no second
        # reading of the arguments. A report and a write that read the arguments separately
        # drift apart on the first edge case — a whitespace-only `segment` was written and NOT
        # reported, which is a quieter version of the very defect this method now exists to
        # make loud.
        asked = (
            ("name", (name or "").strip(), row.name),
            ("cnpj", clean, row.cnpj),
            ("segment", (segment or "").strip(), row.segment),
            ("visual_identity", visual_identity, str(brand.get("visual_identity") or "")),
            ("guidelines", guidelines, str(brand.get("guidelines") or "")),
        )
        given = {f: new for f, new, _ in asked if new}
        changes = tuple(FieldChange(field=f, before=was, after=new)
                        for f, new, was in asked if new and new != was)
        if not changes:
            if not any(new for _, new, _ in asked):
                raise CompanyError(
                    "Nenhum campo para alterar: envie ao menos um de `name`, `cnpj`, "
                    "`segment`, `visual_identity` ou `guidelines`. Pergunte ao usuário QUAL "
                    "dado ele quer corrigir — não escolha um campo por conta própria.")
            already = ", ".join(f"`{f}` já é {was!r}" for f, new, was in asked if new)
            raise CompanyError(
                f"Nada foi alterado — a empresa já está assim ({already}). Diga isso ao "
                "usuário; NÃO repita a chamada com outro campo.")
        for field in ("visual_identity", "guidelines"):
            if field in given:
                brand[field] = given[field]
        updated = Company(company_id=row.company_id, name=given.get("name", row.name),
                          cnpj=given.get("cnpj", row.cnpj),
                          segment=given.get("segment", row.segment),
                          visual_identity=brand,
                          created_by_user_id=row.created_by_user_id,
                          created_at=row.created_at, updated_at=self._clock())
        try:
            stored = self.store.upsert(updated)
        except Exception as exc:  # noqa: BLE001
            raise CompanyError(
                f"Não consegui salvar a alteração agora ({type(exc).__name__}).") from exc
        return UpdateOutcome(company=stored, changes=changes)

    def delete(self, company_id: str, *, identity_id: str = "", role: str = "",
               confirm_token: str = "") -> DeletionOutcome:
        """Remove a company — in TWO steps, and the first one commits nothing.

        Called without a valid ``confirm_token`` it READS the row, MINTS a one-time token bound
        to ``(identity, company)`` and answers with a proposal naming what it selected. Only a
        second call carrying that token deletes, and it deletes once: the token is spent.

        That is cogno-anima's gate C, and the write path is UNREACHABLE without a token this
        very method produced — which is the difference from the shape this carried until
        2026-09-06, where the "second" argument was the row id the caller had already sent.
        The reachability claim is performed by ``tests/unit/test_tool_annotations.py`` and by
        ``tests/unit/test_companies_deletion_nonce.py``.

        The order of the two checks is load-bearing: ownership FIRST, token second. A caller
        who may not write to this company is refused before anything is minted, so the token
        can never become a way around :meth:`_mine_or_refuse`.
        """
        row = self._mine_or_refuse(company_id, identity_id, role)
        subject = confirmation_subject(identity_id, row.company_id)
        token = (confirm_token or "").strip()
        if not (token and self.confirmations.consume(subject, token, now=self._clock())):
            fresh = mint_token()
            self.confirmations.issue(subject, fresh,
                                     self._clock() + self._confirmation_ttl_s)
            return DeletionOutcome(proposal=DeletionProposal(company=row, confirm_token=fresh))
        try:
            gone = self.store.delete(row.company_id)
        except Exception as exc:  # noqa: BLE001
            raise CompanyError(
                f"Não consegui remover a empresa agora ({type(exc).__name__}).") from exc
        if not gone:
            raise CompanyError("A empresa já não estava cadastrada — nada foi removido.")
        return DeletionOutcome(removed=row)

    def search_payload(self, row: Company, *, note: str = "") -> "dict[str, Any]":
        """The answer to a search that found EXACTLY ONE company — as a MAPPING.

        The shape of a search's answer IS the rule, and that is the whole design here. The
        host's rule for "which company is this session about" is *"registered one just now, use
        it; searched for a SPECIFIC one, use it"*, and it reads the turn's tool answers to
        decide (``cogno_host.company_focus``). One match is the only case that identifies a
        company, so one match is the only case that answers with a machine-readable mapping;
        zero, several, and a listing answer in prose, which the host's parser rejects by
        failing closed. Nothing has to agree about a count across two repos — the count decided
        the SHAPE here, once.

        ``note`` rides INSIDE the mapping rather than after it: a limit appended as a trailing
        line would put text after the mapping, and the host parses the whole answer as one
        Python literal.
        """
        payload: "dict[str, Any]" = {
            "company_id": row.company_id,
            "company_name": row.name,
            "cnpj": row.cnpj,
            "segment": row.segment,
            "visual_identity": str((row.visual_identity or {}).get("visual_identity") or ""),
            "guidelines": str((row.visual_identity or {}).get("guidelines") or ""),
            "message": f"Found exactly one company matching your search: '{row.name}'.",
        }
        if note:
            payload["note"] = note
        return payload

    def help_note(self) -> str:
        """What this vertical does (scope guardrail)."""
        return ("I register the companies/brands this business works with: the name, an "
                "optional CNPJ, the visual identity and the brand guidelines. Registering the "
                "same company again UPDATES its record — it does not create a second one — "
                "and only the person who registered it can do that.")
