# The `bookkeeper` vertical

The **bookkeeper** is a Cogno business vertical — a standalone FastMCP server the host
orchestrates via `cogno-mcp`, exactly like the `scheduler`. It backs the **BOOKKEEPER**
persona (ported from the parent SaaS `ANALYST`): a financial bookkeeper / business analyst
that records income (entradas) and expenses (saídas), tracks clients, and produces summaries
for small service businesses.

It mirrors the scheduler's layering and stays **tenant-agnostic**: multi-tenancy is the host
pointing at the right store/scope, never a column the vertical filters. Identity fields are
opaque strings the host resolves/authorizes.

## Layers

| File | Role |
|---|---|
| `engine.py` | Pure rules — amount/date validation, defaults, summary aggregation. No I/O. The dots and commas of an amount are read by `cogno_praxis.money.value_of` («An amount, read and written» below). |
| `store.py` | Domain types (`Client`, `Transaction`) + the `BookkeeperStore` Protocol + `InMemoryBookkeeperStore`. `Transaction` carries `unit`/`account` for the ledger (below). |
| `ledger.py` | The generic double-entry ledger (`Ledger`, `Leg`, `Posting`) — balanced postings, idempotency by key, account floors. No money semantics, no tool, no logging. |
| `stores/postgres.py` | `PgBookkeeperStore` (the cash-book adapter) + `AsyncPgLedger` (the ledger over the host's async pool) + the additive schema migration. |
| `service.py` | `BookkeeperService` — orchestrates engine+store, applies **role visibility** (EMPLOYEE sees own; oversight sees all; a blank identity recorded nothing, see «Host integration»). Raises `BookkeeperError`; the server maps to recoverable tool errors. |
| `server.py` | `build_server(service)` → FastMCP. `python -m cogno_praxis.bookkeeper.server` runs the stdio server; importing the module opens nothing. |
| `prompts/{system,scope,limits,voice}.txt` | The BOOKKEEPER persona prompts (the host loads them). |

## Tools (LLM-facing)

| Tool | Annotation | Notes |
|---|---|---|
| `add_income` | mutating | Record revenue (optional client). The executor CALLS it; the host holds it and asks the user (see below). |
| `add_outcome` | mutating | Record an expense. The executor CALLS it; the host holds it and asks the user (see below). |
| `get_summary` | read-only | Totals + breakdown by period (day/week/month or date range). |
| `list_clients` | read-only | Known clients with revenue totals. |
| `search` | read-only | Keyword/date search across transactions. |
| `remove_by_search` | mutating, **asks by itself** | **Two calls.** The first READS and answers with the exact entry it would remove (date, description, amount, id) plus the siblings the same query matched — nothing is deleted, and the reply carries the gate-C flag so the EGO holds the turn there. The second, carrying `confirm_tx_id`, deletes that one row. It carries **no `destructiveHint`**: Gate-B would hold it by name *before* it ran, and the grounded question would never be asked. |
| `get_usage` | read-only | AI token/usage — **delegated to the host's metering** (see decision #4). It returns no figure: it says the AI-cost report is a staff tool of the host and is not on this turn, and that AI cost is never in the books. AI COST by cut (message, day, week, month, conversation, persona, user, model; a time cut split by model with `by="model"`) is the host's `token_cost_analytics`: the persona text (`prompts/system.txt`, `prompts/limits.txt`) sends cost there whenever it is among the turn's tools, and the judge counts its figures as grounded — and its «Not available» for a cut the ledger does not carry (per client, per expense category), reported as such, as correct; `get_usage` is the fallback when it is not offered (request 66a0acf2). |
| `math` | read-only | Exact arithmetic over numbers the user gave (`+ - * / **` and parentheses; decimals with `.`): a readjustment, a markup, a split. It does NOT read the books — totals and balances come from `get_summary`/`search`. A malformed expression answers `ERROR: …` with what to send instead. |
| `help` | read-only | Scope guardrail: what the bookkeeper does / redirect off-topic. |

Mutation/destructiveness travels as MCP `ToolAnnotations` → the host EGO's read-only mask +
confirmation gate. Recording (`add_*`) is *mutating but not destructive*, so this library does
not hold it; the prompt tells the executor to CALL it (the scheduler's convention, "CALL the tool,
never negotiate it in prose") and **presumes a host that holds every write** until the user agrees
— the reference host does, for every mutating tool nobody exempted. Asking in prose first and
calling only after the "sim" made such a host ask twice. A host WITHOUT that gate must add its own
confirmation instruction: a model told to call a write nobody holds records without asking. A
question about an entry, or an entry with a detail missing, is answered or asked about and calls
nothing (`tests/unit/test_the_bookkeeper_calls_the_write.py`). `remove_by_search` uses neither:
it raises **Gate-C** from inside the call, which is why it must NOT declare `destructiveHint` —
the two gates cannot both hold, because B stops the call before C could speak.

### Why `remove_by_search` asks a second question

An annotation is read per tool **name**, before anything runs. It can say *a deletion is coming*
and it can never say *what would be deleted* — the tool name is identical for every removal, while
which row an accent- and case-folded substring query selects (`matches_query`, the ecosystem's
fold: NFKD, marks removed, `casefold`, so «Strasse» finds «Straße»), of what value, of what date,
and whether it selected three siblings alongside it, is knowable only **after** the read. So
`remove_by_search` reads first and proposes the row, quoting it; a second call naming that row's
`confirm_tx_id` commits it.

That is also why the tool drops `destructiveHint`. Gate B holds by name and **before** the call, so
a tool it holds never runs and the grounded question is never asked — measured in
`tests/integration/test_o_portao_C_dispara_sobre_a_cadeia.py` against a byte-identical twin that
differs only in the annotation. What replaces the hold is not a promise but a shape: the write path
is unreachable without `confirm_tx_id`, an id the caller can only have learned from the proposal,
so it does not fit in the same step — and the moment the proposal arrives the EGO's loop stops.
The proposal's reply carries `_meta["cogno-mcp/needs_confirmation"]` (and the argument name in
`cogno-mcp/confirm_arguments`); **without that flag the proposal would be recorded as a write**,
because the bridge reports `side_effect = mutating and not asks`.

Two things this buys beyond the wording of the question:

* **Ambiguity stops being silent.** `"internet"` matches January's, February's and March's bill.
  The one-shot version deleted the most recent and nobody — not the user, not the model, not the
  trace — learned the other two existed.
* **The row cannot drift.** Confirmation is a row **id**, not a yes/no. If a newer matching entry
  is recorded between the proposal and the confirmation, "the most recent match" would be a
  different row; pinning the id deletes what was proposed, or nothing.

This is the vertical half of the EGO's third confirmation gate (`cogno_anima.types.ToolResult.
needs_confirmation` — *the skill ran, read, and is asking about THIS call*). `cogno-mcp` carries the
flag: its dispatcher maps `_meta["cogno-mcp/needs_confirmation"]` onto
`ToolResult.needs_confirmation`. It did not when this section was first written (measured
2026-09-02, `grep -rn needs_confirmation` in that repo: zero hits), and the proposal travelled as
ordinary tool text; the two-step is what protects the ledger either way.

## An amount, read and written

`cogno_praxis.money` holds the one reader of the separators, `value_of(number, lone_comma=…)`, and the one
writer, `money_brl`. `parse_amount`, the reader of the tools here, refuses a text with no number or with
two, and hands the one it finds to `value_of`:

| Written | Recorded |
|---|---|
| «R$ 1.500,50», «1,500.50» | 1500.50: with both separators, the last one is the decimal point |
| «R$ 1.250», «1.250.000» | 1250 and 1250000: dots in groups of three are thousands |
| «R$ 2.000,00 (dois mil reais)», «dois mil reais (2.000,00)» | 2000: the words say it again. The second form is recorded only when the two are the same amount and stand side by side: «dois mil reais (200)» and «dez parcelas de 10» are nothing |
| «150 ou 200», «1.2.3» | nothing. The tool says to ask for the amount |
| «2 mil», «1,5k», «1 bilhão», «mil e 500», «um milhão 900», «150 ou vinte» | nothing either: a word multiplies the figure, or a number stands beside it in words, and the figure alone is another amount |
| «50 centavos», «10%», «2 dúzias», «3 vezes», «metade de 150» | nothing: the word makes the figure something else |
| «1,250», «0.500» | nothing: no amount has three decimals. The first is a thousand in English and in Mexico |
| «-150», «−150», «menos 150» | nothing: an amount is positive, and a sign may be typed or said |

The figure is read as it is written beside any other word: «45 kits» is 45, and «US$ 150» is 150 of the unit of
the ledger.

**Known limits.** The reader is not complete: what it does not read with certainty it refuses, and the forms below
are the known exceptions. The figure is recorded, and it is not the amount. They were found with generated texts, so
there may be others. When a text may hold one of them, ask for the amount as a single number.

| Written | Recorded |
|---|---|
| «2½» | 2 |
| «2 (mil) reais», «R$ 2.000,00 (mil reais)», «150 (duas parcelas)» | 2, 2000 and 150: a parenthesis with no digits is not compared with the figure |
| «dos 50», «150, doce», «once pesos o 20 pesos» | 50, 150 and 20: «dos», «doce» and «once» are other words in Portuguese and in English, so they are read as no number |
| «one grand 250» | 250 |

`cogno_praxis.declared_values` (next section) reads the separators the same way, except that «1,250» is 1250 there: the
rules of a business may be written in either grammar, and the value is only compared. An amount a tool prints
is always in the Portuguese grammar, `R$ 1.250,00`.

## Values the business declared are a source

A business can write fixed values into a persona's configured rules (a rent, an hourly rate, a
fee) and the persona quotes them with no tool. The reply-grounding backstop
(`bookkeeper/grounding.py: ground_reply`) takes them as `declared_values=` — the literal values of
the rules the host resolved for this contact's role, extracted by the ONE grammar in
`cogno_praxis.declared_values` (money, percentages, dates, numbers with a unit of time; never a
name or a sentence):

- `fabricated_entry`: three FORMS, three rules, and every value in the reply declared is the
  precondition for any exemption:
  - the **possessive stative** — first person of `ter`/`tener` + the participle ("tenho
    registrado R$ 10,00", "temos registrados", "tengo registrado") — describes what the persona
    HOLDS and is exempted by a FACT of the record: no ledger write (`add_income`, `add_outcome`,
    `remove_by_search`, or any call with `side_effect`) was CALLED this turn, succeeded or not.
    Not by the host's `is_read_query`, which is a guess made before execution and was measured
    False on turns that were in fact reads — the stative kept firing on exactly those;
  - the **bare participle** ("Registrado! R$ 10,00", "the recorded income is $1,440.00") still
    needs `is_read_query`: "registra o aluguel" → "Registrado! R$ 10,00" with nothing written is
    the fabricated receipt, and in it no write was called either, so the fact cannot separate
    it. Beside a stative, only the stative clause is excused;
  - the **explicit claim** ("registrei", "I've recorded", "registré") is never exempted by a
    declared price.
  - KNOWN LIMIT: "registra o aluguel" → "Tenho registrado: R$ 10,00 do aluguel." with nothing
    written passes — the form is a description and this rule does not read the request. On the
    demo box's whole corpus (569 traces) the stative appeared 8 times: every affirming one
    answered a question, the two after a write request were negations, none was a receipt.
- `conjured_totals`: a total that IS a declared value is not conjured; a derived one (a sum, a
  monthly total from an hourly rate) is written nowhere and still fires.
- No declared values → the rules read exactly as before.

The pt, en and es bundles share one split: explicit claim (first person, "acabei de / just",
copula + participle) fires always; the bare attributive participle only on a turn that read
nothing and declared nothing (and, since `source_reads=`, whose declared source read does not hold
every value — see the next section). `prompts/limits.txt` says the same thing to the judge: a financial
value comes from a tool call or from the values the business declared; computed values are not
declared, and a recorded entry is confirmed only by the tool that recorded it.

## A document the host DECLARES a source read is a source

A host can offer the BOOKKEEPER a read over what the business WROTE — its documents — beside the
ledger tools this vertical ships. A reply answering from that read quotes the document's figures,
and often its words: a document that says «receitas registradas» gets a draft that says it too.
`ground_reply` read that as a receipt on a turn with no LEDGER read (rule 1, the attributive
participle) or as conjured totals (rule 3, «total»/«entradas» beside money), and rewrote a correct,
judge-approved answer into «Deixa eu consultar…» — measured 10 of 10 turns on a rehearsal tenant
(2026-09-29): 8 by rule 1 (always the POST-nominal participle, «… mensal registrada», «… meses
registrados»), 2 by rule 3 («líquido», «total») — and 4 of the 8 carried «líquido» as well, so the
two rules are excused together.

`ground_reply(..., source_reads=)` takes the host's declaration: the names of ITS tools that read
the business's material. **No tool name is written in this repo** — a read is a source because the
host said so, and an undeclared read of the same document grounds nothing. The exemption is by
VALUE: every money value in the reply (at least one) must be written in the result of a successful
(`ok`) call to a declared tool, compared through the one grammar of `cogno_praxis.declared_values`
(«R$ 4.500» in the document and «R$ 4.500,00» in the reply are one value). The whole result is
read, not a trace excerpt — a long document's figures sit far past one.

- `fabricated_entry`: only the ATTRIBUTIVE participle — the one that follows a word it describes,
  «as receitas registradas», «os valores registrados no contrato» — is excused, and only when no
  ledger write was CALLED this turn (the fact the stative exemption reads). Never excused:
  - the RECEIPT shape, the participle OPENING its clause («Registrado! R$ 150,00», «Lançado:
    R$ 500,00», «Lançada a despesa de R$ 50,00») — even when the document holds that value: a
    document grounds a figure, never an act, and the likeliest amount of a fabricated receipt is a
    price the business itself wrote;
  - the EXPLICIT claim («registrei», copula + participle, «acabei de lançar»).
- `conjured_totals`: a total the document WROTE is not conjured; a total COMPUTED from it (a sum of
  its rows, a year worked out from a month) is written nowhere and still fires.
- One value the document does not hold, a read that failed, or a read nobody declared → the rule
  reads exactly as before. No declaration → every verdict as before (a digest over 896 verdicts,
  taken on `main` before the parameter existed, pins it).
- KNOWN LIMITS (pinned in `test_a_source_read_grounds_the_listing_never_the_receipt.py`): a receipt
  with a word — or its value's comma — before the participle («Tudo registrado: R$ 150,00»,
  «Vistoria registrada: R$ 150,00», «R$ 150,00 registrado!») reads as the listing when a declared
  read holds every value and no write was called. That is the exposure a LEDGER read already has
  for ANY value, narrowed to values the document wrote. And a presentational ESTAR two words before
  the participle («Aqui estão os valores registrados») is the explicit branch's copula + participle,
  never excused. In English the attributive participle comes BEFORE its noun, so a clause-initial
  «Recorded income: $1,440.00» reads as the receipt shape and is not excused — the strict side;
  only pt was measured.
- The scheduler accepts the keyword and reads nothing from it: its rule 6 already admits a
  registered-material read by the value it returns (`MATERIAL_READ_TOOLS`), and moving that set
  onto the host's declaration is a change of its own.

**The stative decision is public API** (`cogno_praxis.bookkeeper.grounding.__all__`), because a
host's own generic net reads the same participle and, with a copy of this rule, rewrote what this
rule had passed:

- `write_attempted(tools) -> bool` — a ledger write was CALLED this turn (succeeded, failed or
  refused), or any call carries `side_effect`;
- `mask_possessive_stative(reply, locale) -> str` — the reply with the possessive-stative clauses
  blanked out (unchanged for a locale without the pattern, en, or an unsupported one);
- `mask_declared_stative(reply, *, tools, declared_values, locale) -> str` — the decision itself:
  the masked reply when every value is declared and no write was called, the reply unchanged
  otherwise. `ground_reply` reads it too, so the two readers cannot disagree.

A host calls these instead of copying the pattern; `tests/unit/test_the_public_stative_api.py`
pins their shape and meaning.

## The scope covers what the business OWNS, not only its ledger

`prompts/scope.txt` is the definition the host's relevance guard classifies a BOOKKEEPER turn
against. Its ALLOW paragraph opens with «any message about the business's finances» and then lists
ledger operations only, and the guard reads the list, not the opening. A question that a
published document answers, about what the business owns (its investments, what a property cost
to build or renovate), was BLOCKED even though the document's section titles were in the guard's
prompt. So the problem was the definition, not the prompt's structure.

One sentence after the list names the business's own **assets and investments**, "whether they
come from the ledger or from its documents". It is on the same line, byte for byte as measured
(production guard, n=5): that question went from BLOCK 5/5 to ALLOW 5/5, and an out-of-scope
control stayed BLOCK 5/5 either way. The other verticals' definitions also list only their tools'
operations, and they were not widened, because none of them was measured.
`tests/unit/test_bookkeeper_scope_names_assets_and_investments.py` pins that the sentence is in
the ALLOW paragraph. It also pins that the file without it is `main`'s byte for byte, and that
every neighbouring `scope.txt` is unchanged.

## The double-entry ledger

Under the cash-book sits a generic **double-entry ledger** (`ledger.py`), the layer any financial
feature records against. It owns no money semantics and no persona — only `unit`, `account`,
`entry`, `leg`, `scope` — and it has **no model-facing tool**: a host posts to it in process.

`Ledger(store, *, unit, countable=True, today=...)` over any `LedgerStore` (the in-memory
`InMemoryBookkeeperStore` satisfies it; production uses `AsyncPgLedger` over the host's pool).
Three rules are the whole contract:

- **a posting is balanced** — `post(key, legs, memo="", on="", *, floored=())` writes `Leg`s whose
  amounts sum to zero, or refuses with `LedgerError`. Value is only MOVED between accounts.
- **a key is a posting** — the leg id is `<key>#<i>` and the store's primary key `(scope, tx_id)`
  makes a key idempotent: the same key with the same legs is a no-op that returns the posting
  already there; the same key with DIFFERENT legs is refused. A correction is a reversing posting
  under a NEW key — the ledger has **no delete**.
- **an account may have a floor** — an account named in `floored` may not be driven below zero; a
  debit of it reads its balance (under a per-account advisory lock, in `AsyncPgLedger`) and the
  posting is refused if it would breach the floor, so two concurrent debits cannot both pass.

A **countable** unit (the default) moves in whole units — a leg amount must be an `int`; a `float`
(or a `bool`) is refused. A non-countable unit (`countable=False`) keeps the cash-book's precision,
two decimals: an `int`, a `float` or a `Decimal` goes in, a `float` comes back, and 5.5 is 5.5 in
`posting`, `legs` and `balance` and when the same key is posted again. Sums, comparisons and floors
are taken in whole hundredths. In either kind of unit an amount the `numeric(14,2)` column cannot
hold as it was given is refused with `LedgerError` and nothing is written: NaN, an infinity, more
than two decimals, 10**12 or more. `balance(account)`, `legs(account)` and `posting(key)` are the reads —
all three on `Ledger` and on `AsyncPgLedger` alike.

`posting(key)` returns the `Posting` under a key (its legs, in write order, and the `on` date it
was written with) or `None` when the key names none — read only from this ledger's unit and scope.
It is how a host tells a key already posted (a re-post of it would be a no-op) from one it has yet
to write, without posting to find out, and tells a `LedgerError` for *a key reused with other legs*
from one for *a floor breach*. The `AsyncPgLedger` write path stores no memo, so its `posting`
reads `memo` back blank; the legs and the date are what the read is for.

### The three walls between the ledger and the cash-book

A leg may share the cash-book's table (`bookkeeper_transactions`, as `kind='leg'`). Three
independent walls keep a cash-book read from ever seeing one, each with its own test
(`tests/unit/test_bookkeeper_three_walls.py`, and the Postgres contract for the live ones):

1. **scope** — a book is one opaque scope and every store query is `scope = <this one>`
   (equality), so a ledger in another scope is not in the cash-book's rows.
2. **unit/kind** — the cash-book reads (`get_summary`, `search`, `remove_by_search`) take only
   `kind in (income, outcome)` **and** `unit = 'BRL'`, so a leg planted in the SAME scope in
   another unit is still invisible to them.
3. **path** — the model-facing MCP server exposes the cash-book tools only; the ledger has no
   tool and is reached in process, so no model turn can post a leg or name the ledger's scope.

### Migration on a live table

`bookkeeper_transactions` holds real cash-books, so the ledger's columns arrive by an **additive,
idempotent** migration (`AsyncPgLedger.ensure_schema`, mirrored by the sync store's
`_ensure_schema`): `ADD COLUMN IF NOT EXISTS unit text NOT NULL DEFAULT 'BRL'` and `… account text
NOT NULL DEFAULT ''` **before** the `(scope, account)` index. A constant `DEFAULT` is a
metadata-only change — no existing row is rewritten, and every row written before the columns
existed reads as a `BRL` entry with no account. Running the migration twice is a no-op.

## Host integration

The host spawns this server over stdio and injects per-tenant config through the environment
(the same channel the scheduler uses):

- `COGNO_BOOKKEEPER_DSN` — Postgres DSN (usually the shared `COGNO_PG_DSN`); unset → in-memory demo.
- `COGNO_BOOKKEEPER_SCOPE` — the tenant scope (opaque; the store partitions/scopes by it).
- `COGNO_BOOKKEEPER_TODAY` — a fixed clock (ISO date) so the subprocess agrees with the host's
  `[TODAY]` anchor in deterministic harnesses; unset → real date.

Role visibility is the host's concern: it wraps the dispatcher (`RoleScopedDispatcher`) to pin
the caller's `identity_id` + role, so an EMPLOYEE only sees their own transactions and an
oversight role sees the whole scope — the vertical only maps role→visibility (mechanics).

A caller with no id (`""`, whitespace, `None`) recorded nothing (`cogno_praxis/authorship.py`, the
one rule this vertical and `companies` read). `get_summary` counts no entry for them, `search` finds
none and `remove_by_search` proposes and deletes none; an entry recorded with no author is read by
an oversight role only. `BookkeeperStore.list(identity_id=None)` is the port's "no filter" and a
blank string is nobody's, so a store of your own lists nothing for it. The blanks around an id are
not part of it, in the caller or in the row: an entry stored as `"emp-1 "` is `emp-1`'s, so a store
of your own compares with `authorship.recorded_by`. Nothing else is folded, and `EMP-1` is not
`emp-1`. Every public method of the service that takes a caller is
enumerated by `tests/unit/test_every_bookkeeper_door_refuses_a_blank_caller.py`, and every tool of
the three verticals with an owner on their rows by
`tests/unit/test_every_door_refuses_a_caller_without_identity.py`.

See `docs/HOST_INTEGRATION.md` for the scheduler's wiring; the bookkeeper mirrors it. The full
port plan (phases, tests, benches), historical, is in `docs/BOOKKEEPER_PLAN.md`.
