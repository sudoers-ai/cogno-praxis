# cogno-praxis

> 📖 *The story behind it* (in Portuguese): A História do Bit — [Chapter 09 · when intelligence learned to act](https://medium.com/@aquino.vale/cap%C3%ADtulo-09-a-era-dos-agentes-quando-a-intelig%C3%AAncia-aprendeu-a-agir-57b36771e457): specialization and working toward goals. Full playlist: [A História do Bit](https://www.youtube.com/playlist?list=PLN6BLxkzCZuM).

**The Cogno business verticals, as standalone MCP servers.**

πρᾶξις = *action / practice* — the **applied layer**: ready-made, open-source
business verticals on top of the Cogno substrate. Each vertical is an **independent FastMCP server** the host orchestrates
via [`cogno-mcp`](https://github.com/sudoers-ai/cogno-mcp). Verticals own their
domain logic + data (behind their own store ports); the host stays the thin
**assembler** — persona, pipeline, dispatcher composition, RBAC, orchestration rules.

```
vertical (FastMCP server) ──(stdio/HTTP)──▶ cogno-mcp MCPDispatcher ──▶ EGO / cogno-soma
   owns: domain logic + data                                              owns: orchestration
```

The architecture follows MCP's grain: verticals are **separate processes**, decoupled
by protocol, deployable/scalable/ownable independently (even by external partners).
Two layers of "business rules" stay separate: **orchestration** rules live in the host;
**domain** rules live in the vertical.

## Verticals

| Vertical | What it is | Tools |
|---|---|---|
| **scheduler** | the agenda capability — ships the **SECRETARY** persona, the universal reception/scheduling front door for any client | `list_schedulable_hosts`, `resolve_date`, `check_availability`, `book_appointment`, `block_schedule`, `list_appointments`, `reschedule_appointment`, `confirm_appointment`, `complete_appointment`, `cancel_appointment`, `get_schedule_settings`, `set_schedule_settings`, `set_auto_confirm` |
| **bookkeeper** | the financial capability — ships the **BOOKKEEPER** persona (parent SaaS ANALYST): records income/expenses, tracks clients, produces summaries. See [`docs/BOOKKEEPER.md`](docs/BOOKKEEPER.md) | `add_income`, `add_outcome`, `get_summary`, `list_clients`, `search`, `remove_by_search`, `get_usage`, `math`, `help` |
| **coordinator** | the academic capability — ships the **COORDINATOR** persona: reads class schedules across a tenant's course spreadsheets, checks grade/attendance deadlines, estimates a professor's OWN pay from tenant-declared figures (a coordinator/supervisor: any professor's, or every professor's one block each), finds open slots, swaps a class, and mails a professor their classes as a calendar. See [`docs/COORDINATOR.md`](docs/COORDINATOR.md) | `get_professor_schedule`, `get_class_group_schedule`, `get_professor_info`, `check_deadlines`, `get_weekly_briefing`, `check_ibope_status`, `daily_checks`, `estimate_professor_pay`, `find_replacement_slot`, `preview_schedule_to_calendar`, `send_schedule_to_calendar`, `confirm_swap`, `record_class_response` |
| **companies** | the brand-registration capability — **transversal**: it belongs to no persona's domain, and a front-desk persona carries it beside its own vertical. Rows are keyed by the accent-folded company name (a frozen key fold, deliberately not the ecosystem's `casefold`: changing it needs a key migration), so registering one again UPDATES it — and a field a registration or an update is not given is left exactly as it was. Scoped by identity: staff see the business's companies, anyone else sees the ones they registered | `company_registration`, `list_companies`, `company_search`, `company_update`, `company_delete` |
| **admin** | the READ-ONLY vertical of the **NEO** administrator persona, which talks only to the platform administrator and improves the other verticals' skills by requesting changes from the host's bridge (prompt v2). It reads the package (each vertical's prompts and tool surface, read from the source and never by building its server), and ships two pure rule modules: the size of a proposed change and its three-layer summary. Its tools write nothing. Beside them the package owns how such a change [waits for a decision](#administrative-changes-awaiting-a-decision-no-server-imported-in-process). See [`docs/ADMIN.md`](docs/ADMIN.md) | `list_verticals`, `get_vertical_config` |

The tool lists are the `@mcp.tool` functions of each vertical's `server.py`, in the order the
server registers them; a host's RBAC decides which of them a given reader is offered.

Two behaviours worth knowing before reading further, each written up in its own document:

- **A discipline that names nothing is said, not guessed.** `get_professor_schedule` asked for a
  `discipline` that matches no subject answers with the unfiltered upcoming classes and OPENS
  with a `NO SUCH DISCIPLINE` line naming the disciplines the sheet knows — a line a host may
  read back ([`docs/COORDINATOR.md`](docs/COORDINATOR.md),
  [`docs/HOST_INTEGRATION.md` §6.2](docs/HOST_INTEGRATION.md)).
- **AI cost is not a ledger figure.** The BOOKKEEPER's `get_usage` returns no number: it says
  where AI usage is metered. Its prompts send a question about AI cost by cut (message, day,
  conversation, persona, user, month) to the host's `token_cost_analytics` when that tool is on
  the table ([`docs/BOOKKEEPER.md`](docs/BOOKKEEPER.md)).

More verticals (restaurant, veterinary, …) follow the same shape.

### The calendar export (`send_schedule_to_calendar`)

One of the coordinator's three writes (with `confirm_swap` and `record_class_response`), and the
only one that leaves the house: it reads the
professor's upcoming classes — through the very same `get_professor_schedule` and therefore the
same role scoping — and e-mails them as **one** `.ics` with **one `VEVENT` per class**. One
message with every class in it, because that is what a calendar imports in a single action.

Three things about it are worth knowing before you wire it:

- **The `UID` is derived from CONTENT** — class group + discipline + date (+ hour when the sheet
  has one), normalized and digested — never from the spreadsheet ROW. A row index is a
  *position*: insert one class at the top of the sheet and every index below it shifts, so
  row-derived identifiers would make the next send duplicate the professor's whole term instead
  of updating it. Send it again after a room change and the entries update in place.
- **Delivery is a port, and the mailbox belongs to ONE tenant.** `CalendarSender`
  (`coordinator/ics.py`) is injected into `build_server(service, sender=…)` when the host has
  already resolved it, or `build_server(service, sender_for=…)` — a callable asked **on every
  calendar tool call**, which is what a process serving more than one tenant needs.
  `coordinator/mailer.py` is the SMTP adapter over
  [`cogno-herald`](https://github.com/sudoers-ai/cogno-herald) — an **optional** dependency
  (not declared as an extra; install it alongside from PyPI: `pip install cogno-herald`). The mailbox
  is **only ever what THIS tenant declared** (`COGNO_COORDINATOR_SMTP`, or whatever `sender_for`
  answers): nothing declared → **no sender**, and the tool refuses honestly and sends
  **nothing**. It deliberately does **not** fall back to the deployment's `SMTP_*` — a booking
  invite does, because every tenant's confirmations should leave, but a class calendar is an
  institution writing to its own faculty and a tenant that declared no mailbox has not asked to
  write to anybody. It never swallows a message either.
- **The recipient is resolved by the system, never chosen by the model**, in a declared order:
  the caller's own address from the host's directory (`identity_email`, only for the person the
  host authenticated); the tenant's professors tab; and — for the coordination only, when the
  tab has no address — the host's **registry of identities** (`identity_directory`, injected by
  the host as `[{"label", "email"}]`). For the coordination the professor has to be named in FULL,
  a title aside: a part of a name («Ana», which is also inside «Mariana») is refused naming who it
  could be, and nothing is sent. The registry address used is the one under that professor's whole
  name, as the sheets write it; a label that is only part of it is not enough. Two
  labels for that professor with different addresses are refused (naming the labels, never an
  address); nobody in the registry is the refusal of before. When the address came from the
  registry, the proposal's line says so: `→ <address> (from the Cogno registry — the professors
  tab has no address for <professor>)`. Measured on a production tenant (2026-10-22): a professor
  with no address on the tab and one in the registry, and the calendar refused.
- **The tab's address must be ONE e-mail (2026-11-02).** The cell is asked
  `cogno_praxis.email_address.is_one_address` — the host's rule (cogno-host #1242), `fullmatch`,
  rewritten here because praxis does not import the host. A cell that is not one address (two
  «@», a blank inside, two addresses, a line break) is REFUSED: «NOT SENT — invalid_recipient: …»,
  on the send and on the preview, one log line `stage=coordinator event=email_refused
  reason=invalid_recipient path=calendar source=professors_tab count=<n>` with no address, and no
  fall-through to the registry (the tab is the address the tenant recorded for this; mailing
  another one would be repairing the record behind them). Declared boundary: the tab reader trims
  every cell when it reads the tab, so a blank at an END never reaches this question.
- **Every path that did not send RAISES**, so the MCP bridge reports `ok=False` /
  `side_effect=False` and the turn is never recorded as a write that did not happen. The one
  non-error answer starts with `SENT:`.
- **The question is asked by a READ, not by the gate.** `preview_schedule_to_calendar` is the
  read-only half: same arguments, same rows, same refusals — it answers with the exact count,
  the period the filter actually applied and the recipient the send would resolve, prefixed
  `NOT SENT`, and mails nothing. It exists because a confirmation gate stops the send by NAME
  *before* it can read, so the skill never learns what it would be sending and the only thing
  left for any layer downstream to show a professor is the raw argument. Measured live on
  2026-09-06: the contact was asked *"Confirmo: esta ação — 2026-09. Posso seguir?"*. A gate
  cannot ask the skill's question for it; a read that runs can. Same relationship
  `find_replacement_slot` has with `confirm_swap`. The period clause is **conditional** — a
  request that filtered by no month claims none, because echoing the caller's own string back
  is how a listing spanning two months gets proposed as one of them.

Zones: an hour travels with the tenant's `TZID` (`COGNO_COORDINATOR_TZ`, stamped by the host
from its own `tenant_tz`). No hour column, or no declared zone → an **all-day** event. Never a
floating time, never raw UTC.

### Templated e-mail fields (`cogno_praxis.email_fields`)

A tenant writes an e-mail template — a subject and a body — with markers, and the host sends it
when a request asks for it. This module is the **closed list of markers** and the pure code that
fills them; the host owns the send, the confirmation and the audit. The model writes the free
text of the request (`[conteudo]`) and the values of the tenant's FREE tags, copied from the
conversation, the persona's rules or a tool it read this turn; every other value is filled in code.

**The markers are the eight that serve every persona; a persona's own values are the TENANT's
tags (R-T13, 2026-10-22).** The owner's rule: «preciso de algo genérico. Quando entrar uma persona
nova, faço via tags personalizadas, senão teria que fazer via código». `GENERIC_FIELDS` are THE
list — `known_markers(persona)` answers it for every persona — and come from the tenant's records,
the tenant, the request or the clock, so every persona's template may use them and every persona
fills them:

| generic marker | value |
|---|---|
| `[nome]`, `[email]` | the recipient's name and address, from the tenant's records (the address stops the send when empty, even if the body never quotes it) |
| `[empresa]` | the tenant's name |
| `[mes]` | the month of the request, `YYYY-MM` → «outubro/2026» |
| `[data]` | today in the tenant's zone, in words: «7 de outubro de 2026» |
| `[assinatura]` | the display name of the persona that sends |
| `[solicitante]` | the name of the person who asked for the e-mail |
| `[conteudo]` | the free text, at most once per template, never in the subject |

**No persona has markers of its own.** `FIELD_PROVIDERS` is EMPTY, and a test pins it so: a new
persona is served by the tenant's tags, never by code. Until R-T13 the `COORDINATOR` had five,
filled by a field provider from one read of its schedule; they are now the tenant's FREE tags
(below), and the coordination fills them by COPYING what its tools print — the arithmetic stays in
the tools (`docs/COORDINATOR.md`, «The tools PRINT every value a templated e-mail copies»):

| the coordination's tag (the tenant's, FREE) | what the persona passes, copied from |
|---|---|
| `[aulas]` | records `mês · dia · data · horário · disciplina · turma`, one per class, from `get_professor_schedule` (`dia` and `mês` are derivations of `data`, checked by code) |
| `[disciplinas]` | records `{disciplina}`, the disciplines of those classes |
| `[valor_por_aula]` | text: the `Valor por aula` line of `estimate_professor_pay` |
| `[valores_por_bonus]` | records `{faixa, valor}`: the `*Valores por faixa de bônus*` section |
| `[total]` | text: the line under `*Total*` (or the base, when the rules declare no band) |

`EMAIL_FIELDS` is the eight. The provider machinery stays, generic, over the empty registry: a
`FieldProvider` would **declare** fields and read nothing (this module imports no service);
`provider_fields(fields)` answers `{}` for every template, and `template_needs_month(fields)`
whether it needs the month at all (it says `[mes]`) — a template that needs none must never make
anybody invent one.

`[cpf_cnpj]` was removed by the owner's decision (no personal data beyond the recipient's own
name and address) and `[contrato]` arrives with the attachment in phase E3; a template using
either is refused, for every persona. So is any `[` that does not open a known marker — that is
what catches `[nmoe]`. There is no marker for the sender's mailbox: `[assinatura]` is the
persona and `[solicitante]` the person who asked, and no marker quotes a third person's data.

**The tenant's own markers — company tags with a FIXED value (2026-10-21).** Beside the
markers above, a tenant may declare tags of its own, `{name: value}`, valid in EVERY persona's
template: `[horario_atendimento]` → «de segunda a sexta, das 8h às 18h». The name is
`CUSTOM_TAG_NAME` (`[a-z][a-z0-9_]{1,30}`: lowercase, no accent, no space) and is never a marker
of `EMAIL_FIELDS` nor a reserved name (`[cpf_cnpj]`, `[contrato]`); the coordination's five are
ordinary names since R-T13. The value is plain text, one line
or several (line breaks and tabs are the only control characters), at most
`MAX_CUSTOM_TAG_CHARS` (500) characters, and a tenant holds at most `MAX_CUSTOM_TAGS` (50). It is
the business's DATA and never an instruction: a host that lets it into a prompt fences it like
any other text of the tenant.

- `normalise_custom_tags(raw)` → `(stored, refusals)`, the SAVE door: every refusal named, and
  nothing stored on any refusal. `parse_custom_tags(raw)` is the TURN door: what the save would
  keep, the rest dropped, never a refusal. `custom_tag_problems(name, value)` is the one rule
  both apply.
- `validate_template(…, custom_tags=…)` accepts the tenant's tags (a mapping, or just the names)
  beside the persona's markers, in any persona; with the values, a tag that spans lines is refused in the
  subject. A name that cannot be a tag is ignored, so it unlocks nothing. With no `custom_tags`
  the verdict is the one of before, byte for byte. `removed_tags=` is the turn's reading: the
  names of tags the tenant REMOVED, so a template whose tag was removed after it was saved still
  exists; a name never declared (a typo) is refused at both doors.
- `fill_email_fields` fills a company tag from `EmailContext.custom_tags`, before any provider and
  in any persona — the value is the tenant's, not a persona's read. A tag the context no longer
  carries is `missing` with «tag personalizada removida» (its source:
  «as tags personalizadas da empresa»), so the send asks the requester instead of sending.
- Tags filled by code and HTML values are not here: a FIXED tag's
  value is plain text, and the HTML form of an e-mail shows it escaped (its own `http(s)://` URLs
  as links, like the template's text; a FREE tag's value is what the conversation said, never
  linked).

**The SCOPE of a company tag — every persona, or the ones the tenant names (R-T16, 2026-10-22).**
The owner: «são por persona. Mas no caso as que existem são só do coordinator». A tag, fixed or
free, may carry a scope `{name: [persona id, …]}` and then serves those personas only; no scope
(absent, or an empty list) is every persona, the behaviour of before.

- `normalise_custom_tag_scopes(raw, tags, personas)` → `(stored, refusals)`, the SAVE door:
  `personas` is the HOST's catalogue of business personas (this library has none), an id outside
  it is a refusal that names it, the ids are stored stripped, de-duplicated and sorted, an empty
  list is not stored, and nothing is stored on any refusal. `parse_custom_tag_scopes(raw, tags)`
  is the TURN door: what the save would keep (catalogue aside), the rest dropped — an id the
  catalogue no longer has NARROWS the tag, it never widens it. `tag_in_scope(name, persona,
  scopes)` and `tags_in_scope(map, persona, scopes)` are the reading (`persona=None` reads no
  scope).
- `validate_template(…, tag_scopes=…, scope_refusal=…)`: for a persona outside a tag's scope the
  tag is not a marker — never listed among those it may use, and refused with a sentence that
  names the scope. `scope_refusal(where, name, ids)` is the CALLER's composer (a host names a
  persona the way its panel does); without one, or when it fails, the sentence is
  `default_scope_refusal`, by the ids. With no `tag_scopes` the verdict is the one of before.
- `fill_email_fields` reads `EmailContext.custom_tag_scopes`: a tag outside the scope of the
  persona it fills for is `missing`, naming the scope — never filled, fixed or free.

**FREE company tags — no fixed value, filled from the conversation (2026-10-22).** The owner:
«preciso q seja flexivel e chamada pelo usuario»; «o template terá tags que devem ser preenchidas
conforme as mensagens com o agente». A company tag whose value is EMPTY is FREE: it is stored in
the SAME map as `{name: ""}` (so every non-empty string stored before still reads as the fixed tag
it was), and `free_tags(tags)` names the free ones. Everything else is the company tag's: the
name grammar, the reservation of the standard markers and of the reserved names, the removed
path.

- The value comes from the conversation: `EmailContext.free_tag_values` (`{name: value}`, the
  host takes it from the executor's call). `fill_email_fields` fills a free tag from it as ONE
  line of plain text (`free_value`: every run of blanks and line breaks one space, so it never
  breaks a subject), at most `MAX_CUSTOM_TAG_CHARS` characters and with no control character
  (`free_value_problems`). A value given for a fixed tag, a standard marker or a name that is no
  tag is never read: a fixed tag stays fixed.
- **Or a LIST OF RECORDS (R-T13)** — the rows a tool printed: `[{key: value}, …]`, at most
  `MAX_RECORDS`, each record at most `MAX_RECORD_KEYS` (12) keys of at most `MAX_RECORD_KEY_CHARS`
  (40) characters, each cell ONE line of plain text of at most `MAX_CUSTOM_TAG_CHARS` (a number as
  written, `None` as empty; a yes/no, a list or an object is refused). `free_records_problems` is
  the rule and `free_records` the reading; a list the rule refuses is `missing` with that
  sentence, an empty list is a value nobody said. Its text is `records_text`, its HTML a TABLE
  (below). A list for a tag the SUBJECT cites is `missing` — pass `in_subject=` (the subject's
  markers); without it `render_email` refuses the multi-line subject.
- **Where a cell came from.** `record_cells_unverified(records, month=…, is_literal=…)` →
  `((index, key), …)` of every non-empty cell that is neither LITERAL — the host's
  `is_literal(cell)`: written in a successful read of this turn, under the host's fold — nor a
  DERIVATION checked here, generic for any record with a `data` cell: `dia` must be the weekday of
  that date and `mês` its month, the year from the cell or else from `month` (the send's). A wrong
  derivation is unverified like a cell nobody read; a record with no `data` holds `dia`/`mês` to
  the literal rule. A `data` cell carrying a year the read did not print passes only as its literal
  `dd/mm` with the year of the send's month (a wrong year is unverified); in the HTML, a `data`
  cell `dd/mm` of the send's month is shown `dd/mm/aa` (`records_html(…, month=…)`), never in the
  text. Only keys come back, never a cell. The host asks it before handing a list to the fill, and
  asks the requester instead of composing when anything comes back.
- Not said → `missing`, with «o pedido não disse o que pôr nesta tag» (its source:
  «o que o solicitante disser na conversa»), so the send ASKS. With the tenant's hint the reason ends
  with it: «… nesta tag: a disciplina da aula remarcada».
- The hint is optional, for a free tag only, the tenant's plain text on ONE line, at most
  `MAX_CUSTOM_TAG_HINT_CHARS` (120) characters: `custom_tag_hint_problems(name, hint, tags)` is
  the rule, `normalise_custom_tag_hints(raw, tags)` the SAVE door (every refusal named, nothing
  stored on any refusal) and `parse_custom_tag_hints(raw, tags)` the TURN door;
  `EmailContext.custom_tag_hints` carries them to the fill. A host that puts a hint in a prompt
  shapes and fences it like any other text of the tenant.

- `validate_template(subject, body, persona=…)` → the refusals in words, `()` when valid. A
  template may use `known_markers(persona)` — the eight — and the tenant's tags; the verdict is
  the same for every persona (R-T13: a template of the front desk that says `[aulas]` is saved
  when the tenant declared that tag, and refused as an unknown marker when it did not — exactly as
  the coordination's). From 2026-10-22 until R-T13 the coordination's five were valid in its
  template only; from 2026-10-21 until 2026-10-22, in every persona.
- `known_markers(persona=None)` → the eight, as a person reads them. Every refusal that lists the
  markers lists exactly these.
- `fields_for(persona)` → the markers that persona can FILL: the eight (no persona has a
  provider). `CoordinatorService.email_context` is gone with the provider (R-T13): nothing reads a
  persona's data into an e-mail but the persona itself, through its tools.
- `fill_email_fields(fields, context, persona=…, in_subject=…)` → `(values, missing)`; a
  non-empty `missing` names each field, its source and the reason, and the send asks instead of
  sending. The answer is the same for every `persona=`. The generic markers are filled from
  `EmailContext` (`recipient_name`, `recipient_email`, `tenant_name`, `month`, `conteudo`,
  `today`, `persona_name`, `requester_name`); a marker the template does not use is never asked
  for.
- `render_email(subject, body, values)` → one-pass substitution (a marker inside a value stays
  text); `email_digest(subject, body)` is what a proposal records and a confirmation compares.
- `render_email_forms(subject, body, values, context, appearance=…)` → `(subject, text, html)`,
  the ONE place the two forms of an e-mail are joined (2026-10-22). `text` is what the requester
  is shown and confirms and what `email_digest` covers. `html` is `""` unless the BODY carries a
  FREE tag whose value is a list of records (R-T13; until then, a provider's marker); every other
  e-mail stays plain text, byte for byte `render_email`'s — a figure alone included.
  `force_html=True` draws the document anyway, for a PREVIEW only (the tenant's rich text, the
  header, the signature; the free tags as the placeholder the caller put in `values`; no row
  invented) — a send never sets it, and the real table is seen only at the send.
- **Tables are GENERIC: a list of records in, tables out** (the owner's rule: «preciso de algo
  genérico» — a new persona's e-mail is made with tags, not with code).
  - **The records.** `as_records(value)` reads a list of records: each `{key: text}`, at most
    `MAX_RECORDS`.
  - **The tables.** `records_html(records, colors=…)` draws one column per key, in order, and
    leaves out a column nobody filled.
  - **The text.** `records_text(records)` writes one line per record.
  - **Three keys have a meaning,** compared folded:
    - `turma` splits the records into one table (and one text block) per value, titled «Turma
      <value>», in the order of the code;
    - `disciplina` colours each distinct value with ONE colour across the e-mail
      (`record_colors`: by first appearance, the tenant's accent first, `DEFAULT_PALETTE`
      cycled), in HTML on the discipline's cell and on its row's `data` cell (R-T18);
    - a record whose keys are only `mes`/`dia`/`data`/`horario`/`disciplina`/`turma`, with a
      `data` and a `disciplina`, is the dated line «06/10 (ter) 19:00 — Disciplina».
  - **Any other record is one line by how many keys it shows** (the group key aside, R-T13): ONE
    key → its value (a list of values: «Redes»); TWO filled keys → «first: second» («Sem bônus:
    R$ 2.880,00»); more → «chave: valor · …». In HTML, records of one key are a LIST, not a
    one-column table.
- `render_email_html(…)` → the HTML document, after the owner's model e-mail:
  - A free tag whose value is a list of records, ALONE on a line of the template, is its tables
    (`records_html`), the colours counted over every list of the e-mail. The coordination's
    `[aulas]` is one table per class group, Mês · Dia · Data · Horário (when the group has one) ·
    Disciplina, the discipline's colour on its cell and on the Data cell, Mês and Dia white.
    **Mês and Dia are derived when the records do not bring them** (R-T18): a TIMETABLE — a table
    whose columns are only the dated keys, with a `data` and a `disciplina` — leads with Mês · Dia
    · Data, and a record without `mês`/`dia` (or with it empty) gets «out.-26» and «ter.» from the
    date its Data cell shows. A record that brings them shows its own (the sheet's). A date that
    does not read, or is shown with no year (a `dd/mm` of another month than the send's), leaves
    both cells empty and the row goes on; a derived column empty in every row is not drawn. The
    words are the module's own pt-BR tables, the language of every word the renderer writes. The
    TEXT never carries a derived cell: it is what the requester confirms, byte for byte as before.
    Its `[valores_por_bonus]` is a two-column table (Faixa · Valor); its `[disciplinas]` a list. No value is bold by its NAME (until R-T13 `[total]` and
    `[valor_por_aula]` were): emphasis is the template's.
  - **The tenant's text is simple rich text — four rules, nothing else of Markdown.** A blank
    line separates paragraphs. A line opened by «•» or «·» is a list item, and a line opened by
    «-» stays a line with its dash. A line that ends with «:» and is at most
    `MAX_HEADING_CHARS` (40) characters is a bold title. An `http(s)://` URL in the tenant's own
    text (or a FIXED company tag's value) is a link. A value the model, a read or the
    conversation wrote is never linked, and that includes a FREE tag's.
  - **Header and signature.** A header carries the sender's name: the appearance's, else the
    tenant's. When the tenant configured a signature, a block follows: the logo on the left with
    a thin rule, then the persona's name in bold, department, phone, e-mail and site, and below
    them up to four social links (each its icon when one is configured, else its name).
  - **Safe by construction.** Every value and the template's own text are escaped, and the
    styles are inline. The only images are the logo and the icons the appearance configured
    (`http`/`https`, with `alt`). No style sheet, no script, no tracking pixel.
  - **The same e-mail.** One pass, like the text. A table is drawn only from rows whose text IS
    the value the text part carries.
- **The text of a list of records.** The coordination's `[aulas]` is a «Turma X» block per class
  group, each line «06/10 (ter) 19:00 — Disciplina» with the weekday — byte for byte what its
  provider wrote before R-T13, from the records its tools print (pinned over a corpus,
  `tests/unit/test_the_coordination_by_the_generic_path.py`). When the e-mail goes out as HTML and
  the tenant configured a signature, its lines follow the body after a blank line
  (`email_signature_text`).
- **The tenant's appearance** (`EmailAppearance`): sender name, accent colour (`#RRGGBB`), logo
  URL, department, e-mail, phone, site, and up to four social links (`{label, url, icon_url}`).
  `normalise_email_appearance(raw)` → `(stored, refusals)` is the SAVE door: every refusal is
  named and nothing is stored on any. A URL is `http://` or `https://` with a host; `javascript:`,
  `data:` and every other scheme are refused, and so are blanks and quotes. There is no free HTML.
  `parse_email_appearance(raw)` is the TURN door: it drops what the save would refuse, field by
  field and link by link.

**Prompt-only personas.** Two personas ship here with **no tools of their own** — just the
four prompt slots (`system`, `voice`, `scope`, `limits`) as package data, loaded by the host's
`PersonaSpec`: **`closer/`** (a commercial diagnostic that runs the tenant's declared
checklist) and **`interviewer/`** (interviews, forms and checklists, one question per turn,
a consolidated summary at the end). They get the host's *system* skills like every persona
(the date anchor and `resolve_date`, staff notify/directory) and nothing else. The persona's
display name is never in these files — `system.txt` says `{identity_label}`/`{tenant_name}`
and the host overlays the tenant's `display_name` — so one prompt serves every tenant's
"Carol" or "Tony". The CONTACT's name can also travel by reference instead of in line:
`cogno_praxis.contact_wording.by_reference(vertical, slot, text)` swaps every sentence that
carries `{identity_label}` for a wording that points at the name through `{contact_reference}`,
which the host fills (see `docs/HOST_INTEGRATION.md`); the files themselves do not change. Any domain script (a content calendar, a campaign table) belongs in the
tenant's `custom_rules`, not in the base prompt: a base prompt that carries a domain script
competes with the tenant's own and the model obeys both (measured on the CLOSER, 2026-09-05).

**Capability vs persona.** `scheduler` is the *capability* (the agenda machine); the
**SECRETARY** is the default *persona* that ships with it (prompt slots in
`scheduler/prompts/`) — the out-of-the-box front door that works for any company with
zero config. A company that needs a richer receptionist adds its **own** persona
host-side (via cogno-persona), targeting this same `scheduler` capability and composing
extra tool sources with `CompositeDispatcher` — **without** touching the scheduler.

The SECRETARY's `system` text has a second, shorter wording beside the first,
`system_compact.txt`: the same rules, each said once, one per line, and each line naming the tool it
is about, so a host that leaves out the lines of the tools a role does not have leaves out whole
rules. **It is off until a host asks for it** with
`load_prompt(prompts_dir, "system.txt", version="compact")`; without `version`, `system.txt` is read
as before. **A deployment whose executor is a local model keeps `system.txt`**: on `qwen3:8b`, shorter
texts lost cases both times they were measured. See
[`docs/HOST_INTEGRATION.md`](docs/HOST_INTEGRATION.md), section 3. The coordinator has one too, under
the same label ([`docs/COORDINATOR.md`](docs/COORDINATOR.md)).

## Administrative changes awaiting a decision (no server, imported in process)

**The charter of `cogno_praxis.admin` is wider than its two read-only tools.** The package also owns
the machinery by which a privileged change waits for the administrator's decision. A host imports it
and drives it; no tool reaches it, and it keeps no secret, reads no environment and opens no
connection.

| Module | What it is |
|---|---|
| **`admin.changes`** | the record of a change and its closed lifecycle, one pure function (`apply_transition`) every store calls: only the requester decides, a decision is taken once, a size only escalates, each field is written by its own moves, and the history only grows. The fields a configuration request may set are the caller's, with no default |
| **`admin.decision_keyword`** | the keyword a large decision needs: compared in constant time, refused when none is configured, never logged, returned or quoted. It also says how strong the configured one is and takes it out of a text, whatever its case, width, accents, separators, the punctuation around it or the characters no screen shows inside it. The keyword is a parameter with no default |
| **`admin.chain`** | a tamper-evident hash chain over any change log: every move is sealed (one that cannot be is refused before it is written), and `verify_chain` names the first link that does not hold |
| **`admin.decision`** | the one door from a decision to the record: who asks, what the configured keyword allows, the keyword, then one sealed move; a refusal records nothing |

The database adapter, the routes, who may be told that a keyword was refused, and running, merging
or applying the change are the host's. See
[`docs/ADMIN.md`](docs/ADMIN.md#administrative-changes-awaiting-a-decision).

## Pure rule packages (no server, imported in process)

Not every capability is an MCP server. `cogno_praxis.league` is a **pure rule package** a host
imports directly — no FastMCP server, no database, no network, no model of its own and no registered
tool. It is the arithmetic and parsing of a learning league where a companion app does
the work and the Cogno reads and mints short codes over the chat. What an engine module writes, sends or
asks a model goes through a ledger, a store, a channel or a model the host hands it, and no sentence a
person reads is in the package. The host holds every record and decides which functions a persona may reach. Every
function treats its input as text from a stranger. Some answer a bad one with a verdict and others refuse
by raising: a reader of a code raises `LeagueKeyError`, whose `Reason` comes from a closed list, a token
that cannot be stored raises `TokenRefused`, and a check of stored data raises `LeagueDataError`,
`LabDataError` or `UnreadableSheet`. The host catches those, so a forged code is a refusal it can branch on
and never a crash.

| Module | What it is |
|---|---|
| **`league.keys`** | reads a `LIGA2-` delivery token, a `CERT-` membership certificate (a finished discipline, a machine, a student file or a title, by version), a `DUPLA-` pair seal that binds a student's certificate to a machine's, and the `OS-`/`CREDITO-` codes the Cogno itself mints — each a short, self-describing Crockford-base32 bit-pack with a CRC-16 trailer, every refusal a `Reason` from a closed list. Ownership is checked by comparing one-way *hero* tokens against a contact's e-mails, so a token carries no name or address |
| **`league.scan`** | finds the `OS-`/`LIGA2-`/`CREDITO-`/`CERT-` codes in the raw text of a message (before any model runs) tells a newcomer's entry certificate from course work, says whether a group message should wake the assistant, and reads a single `A`/`B`/`C`/`D` answer, nothing looser |
| **`league.entry`** | pure entry, batching and rate rules over plain integers and timestamps: what a certificate means for a sender, when a room announcement is due and how to compose it, and whether a system-initiated message fits the daily cap and spacing; also reads the `entry` block of the configuration (the on/off switch, which fails closed, and the first-steps opening) |
| **`league.names`** | what part of a newcomer's name may be repeated in a public room: a plain run of letters, up to 40 characters, never a link, a handle or an invisible character; and the name inside the sign-up page's one fixed sentence |
| **`league.coins`** | reproduces the companion app's integer coin formula, so the app's preview and the Cogno's award agree coin for coin; the rate for a level comes from the opening code the Cogno emitted for it |
| **`league.grade`** | the work grade and the final grade, exact until a single rounding rule, from a `Rubric` and a `GradeConfig` the caller supplies (the weights belong to the discipline, not to the library) |
| **`league.sponsor`** | the sponsor-chain rules and the gates they open, and the short `AFIL-XXXX-XXXX` sponsor code a member hands a newcomer to name them as its sponsor — eight Crockford-base32 symbols, no check digit (existence and single use are the host's record), and deliberately NOT surfaced from free text by `league.scan` |
| **`league.story`**, **`league.narration`**, **`league.rotation`**, **`league.play`**, **`league.private_link`** | telling a story to a group: the shape of a story and of its recorded narrations, with a tolerant reader and a strict gate each; which part of a call goes out next, read back from the references of the past sends; a story on a schedule; and the link that opens the private chat. Imported by module path; a save they refuse raises `league.errors.LeagueDataError` with a closed word. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.exam`**, **`league.lab`**, **`league.lab_summary`** | an exam of timed questions as an immutable record, under rules the caller writes down, graded by exact fractions and failing closed when a verdict is missing; the judging of a practice lab — an answer, a pasted package, a pair of certificates, an answer sheet whose public view has nothing that depends on its answers; and its counts per stage. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.question_bank`**, **`league.exam_document`**, **`league.answer_keys`** | the questions a class is asked and the document of an exam, read from documents of the application in its own words, with the answers behind the few methods that need them; the choice and the order of the options, always the same for the same person; and a wrapper that keeps an answer key away from every reader but its loader. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.book`** | the loans, purchases, charges and credits of the league's tokens as idempotent postings on the bookkeeper's double-entry ledger, the one the host hands it. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.records`**, **`league.stores`**, **`league.ports`**, **`league.texts`**, **`league.phrasebook`**, **`league.pack`** | what the engine asks of the application: the records it stores, the protocols of its storage and channels, and its texts. A module declares the key and the fields of a text and never its wording; a package of texts is read whole or refused, and `python -m cogno_praxis.league.check <folder>` says why. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.tokens`**, **`league.issuer`**, **`league.path`**, **`league.opening`**, **`league.deadline`** | the codes of a league and when each one is given: the token record and its store, a member's own opening, the path of courses, the opening for a class, and the days a member has. They return codes to the caller and never send one. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.sponsor_codes`**, **`league.registry_file`**, **`league.titles`** | the codes a sponsor invites people with, drawn within a limit, listed, and spent once; the public file of the registry, the same bytes for the same rows; and going up a title, from the rules of a company to the code. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.gallery`**, **`league.animation`** | the pictures and links a team chose for a room, sent one at a time within the limits of the day, and never twice when the first send may have arrived; and an uploaded GIF checked at every frame and made into an animated WebP. The conversion needs Pillow: `pip install "cogno-praxis[images]"`. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.memory`** | the stores of a league in the memory of one process, for tests and for trying things out, and the rules of each row they keep, which a store over a database can use too. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.enrollment`**, **`league.private_chat`**, **`league.site_lines`**, **`league.rooms`** | the entry of a member: what a certificate does for whoever sent it, in a room and in private; the private answer with the code, which is the same every time; the two lines a sign-up page writes; and the line about the room of a title. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.delivery`**, **`league.answer`**, **`league.awards`**, **`league.path_chat`** | the work a member delivers: whose code it is and the question it opens, the letter that credits it once, the badges and the course certificates, and what a reply gains when a level or a course opens. A room reads how to ask for a code and never the code. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.networks`**, **`league.profile_badge`** | the link a member sends for a badge: which of seven sites it is of, what it points to there, the address written back from it with no tracking and nobody's name, and whether the message claims the badge; and the link of a GitHub profile, with whether what its page shows earns one. One comment is one event, whoever sends it. A fact nobody could read is never a «no». Nothing is opened. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.proof_words`**, **`league.member_accounts`**, **`league.story_question`**, **`league.mission_talk`**, **`league.claim_answers`** | what a member says with no link, read from closed lists of words: the badge they tell of or send a picture of, the accounts they give as their own, the question they ask for about a story, what looks like something they were told to send, and the answer of the team to a claim that waits. The names, titles, words and numbers of a community come in one object for each, with no default. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.exam_chat`**, **`league.grader`** | an exam as a private conversation, each step stored before it is said; and its open answers read by a model of the application, one yes or no for each criterion, or no grade at all. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.sponsorship`**, **`league.promotion_chat`** | a sponsor and a title: the word of a sponsor for their own protégés, with the loan that comes with it; the code of a hero, once; the rooms of the courses, the public registry and the invitation codes; and going up a title, granted once and never to a member whose loan is overdue. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.economy_chat`**, **`league.workers.economy_tick`**, **`league.workers.deadline_tick`** | the token book in private, where a course is paid for once and what cannot be read is not said; and the two periodic runs over a company, the one that books what a conversation left out and the one that tells each step of a deadline once. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |
| **`league.workers.room_batch`**, **`league.workers.packages`**, **`league.workers.pace`**, **`league.workers.reception`**, **`league.workers.day_welcome`**, **`league.workers.waiting_list`** | what runs on a timer next to the rooms: one reply for everybody who pasted a certificate, the package of each in private, how many people may be written to first, who joined with no certificate, one greeting a day, and who is told that a room opened. Imported by module path. See [`docs/LEAGUE.md`](docs/LEAGUE.md) |

The engine modules in use, each with invented data (these examples run as tests):

```python
from datetime import datetime
from types import SimpleNamespace
from cogno_praxis.league import narration, play, private_link, rotation, story

# league.story: the gate of a save, and the story a group belongs to
tale = story.validate_story({"n": 1, "title": "The Lighthouse", "versions": [
    {"n": 1, "group": "room-a", "calls": [
        {"id": "call-1", "title": "The first lamp", "opening": "The keeper was gone.",
         "narration": {"text": "The lamp was still warm.", "audio": {"scene": "scene-1"}}},
        {"id": "call-2", "title": "The stairs", "opening": "Somebody had swept them."}]}]})
calls = tale["versions"][0]["calls"]
assert story.story_by_group([tale]) == {"room-a": 1}

# league.narration: a scene and the versions of it that were recorded
scenes = narration.read_narrations([{"id": "scene-1", "title": "The first lamp", "versions": [
    {"n": 1, "text": "The lamp was still warm.", "voice": "voice_a", "audio": {"sha256": "a" * 64}}]}])
assert narration.next_version_n(scenes[0]) == 2

# league.rotation: what goes out next, from the references of the sends already made
sent = SimpleNamespace(ref=rotation.make_call_ref(1, 1, "call-1", "t", "-", "-", "-", "room-a"),
                       day="2030-01-07")
assert rotation.plan_call(calls[0], [sent], 1, 1, "room-a", scenes)["narration"] == "audio"

# league.play: the same story on a schedule. The usual settings are the application's
usual = {"time": "17:45", "jitter_min": 20, "days": ["sat"], "from_call": "", "on_end": "wait", "tone": ""}
settings = play.validate_settings({"days": ["wed", "mon"]}, call_ids=["call-1", "call-2"], defaults=usual)
assert play.schedule_rule(settings) == "weekly mon,wed 17:45 ~20"
left = play.remaining_calls(calls, [("call-1", "2030-01-07")], from_call="", started_on="2030-01-07",
                            on_end=settings["on_end"], n=3)
assert play.preview(settings, left, datetime(2030, 1, 8, 8, 0), 3)[0]["date"] == "2030-01-09"

# league.private_link: the way from the room to the private chat
assert private_link.private_link("telegram", {"private": {"tg": "@example_bot"}}, "room a") == (
    "https://t.me/example_bot?start=liga_room-a")
```

```python
from datetime import datetime, timedelta, timezone
from cogno_praxis.league import exam, lab, lab_summary

# league.exam: the rules are the application's, and none has a default
rules = exam.ExamConfig(
    release=True, pass_pct=65, weights={"junior": 3, "mid": 4, "senior": 5},
    minutes={"junior": 9, "mid": 7, "senior": 8}, retry_hours=30, attempts=2, cooldown_days=12,
    composition=((exam.JUNIOR, exam.HARD),), tolerance=timedelta(seconds=45),
    abandoned_after=timedelta(minutes=20))
now = datetime(2030, 1, 7, 12, 0, tzinfo=timezone.utc)
sheet = exam.start(exam.show_rules(None, rules, now), rules, [exam.Item("q1", "junior", open=False)], now)
sheet, when = exam.answer(sheet, rules, now + timedelta(minutes=2), "B", correct=True)
sheet = exam.grade(sheet, rules, {}, {}, now + timedelta(minutes=2))
assert (when, sheet.state, sheet.score) == (exam.ON_TIME, exam.PASSED, 100)

# league.lab: an answer is judged by fixed rules, and the public view of a sheet has no answers
question = lab.Question("steps", lab.NUMBER)
assert lab.check_answer(question, "1.200", ["1200"]) == lab.RIGHT
assert lab.max_attempts(question, lab.AttemptLimits(two_options=2, more_options=4, number=5, word=6)) == 5
answers = {"perguntas": [{"id": "steps", "tipo": lab.NUMBER, "aceitas": ["1200"]}]}
lab.validate_answer_sheet(answers)
assert "1200" not in repr(lab.public_answer_sheet(answers))

# league.lab_summary: a rating out of a short reply, and counts that name nobody
assert lab_summary.read_rating("4/5, the second step was hard") == (4, True)
counts = lab_summary.summarize_lab([{"example_course:1": {"nota": 4}}, {"example_course:1": {"nota": 5}}])
assert counts["cursos"][0]["etapas"][0]["nota_media"] == 4.5
```

```python
from functools import partial

from cogno_praxis.league import answer_keys, exam_document, question_bank

# league.question_bank: the words of the document are the application's
lines = question_bank.QuestionLines(
    course="Course", question="Question", answer="Answer", why="Why", material="Reading", max_material=200)
grammar = question_bank.BankGrammar(
    title="Example questions:", sections={"Ground floor": "beginner"}, level_words={"beginner": "ember"},
    id_letters={"beginner": "G"}, lines=lines, steps="Steps", extras="Extras")
bank = question_bank.parse_bank("""Course: tea_blending
## Ground floor
### G-1 · step 1
Question: Which leaf is rolled by hand?
- A) The green one
- B) The dry one
- C) The young one
- D) The old one
Answer: C
""", grammar)
asked = bank.pick("beginner", hero=31)
shown = bank.shuffle(asked, hero=31)
assert shown.options["ABCD".index(shown.right_letter)] == "The young one"
assert "young" not in repr((bank, asked, shown))

# league.exam_document: the mark in a title has one reading
exams = exam_document.ExamGrammar(
    title="Example exam:", lines=lines, kind="Exam", kind_exit="whole path", level="Level",
    difficulty="Difficulty", subject="Subject", criterion="Criterion", levels={"upper floor": "junior"},
    difficulties={"plain": "easy"}, exit_per_course=3, min_criteria=1, max_criteria=3)
is_key = partial(exam_document.is_exam_title, grammar=exams)
assert is_key("EXAMPLE  exam : tea") and not is_key("Example questions: tea")

# league.answer_keys: a store without them
sealed = answer_keys.AnswerKeySeal(store := object(), sealed=is_key)
assert not hasattr(sealed, "delete_document")      # a method nobody named is not there
```

```python
import asyncio
from cogno_praxis.league import book

# league.book: what a member earned, booked once however many times it is sent
async def main():
    ledger = book.InMemoryTokenLedger()
    credit = book.Credit("7:work-1", 120, "2030-01-07")     # the member is part of the key
    for _ in range(2):
        assert await book.post_credits(ledger, hero=7, credits=[credit]) == 1
    assert await ledger.balance(book.hero_account(7)) == 120

asyncio.run(main())
```

```python
import asyncio
import datetime as dt

from cogno_praxis.league import pack, phrasebook, ports, records, stores, texts

# league.pack: a folder with everything the engine does not know, whole or refused
league = pack.load_pack("examples/league_pack")
assert league.titles[0] == "White" and league.gaps == ()

# league.texts: a text is asked for by its key and filled with its fields
said = texts.Texts(league.specs, league.wording, league.words, languages=league.languages)
greeting = said.render("scope-1", "example.greeting", "en", name="Ana")
assert asyncio.run(greeting) == "Hello, Ana."
assert texts.room_text("The room is open.") == "The room is open."

# league.phrasebook: how a language says a value
assert phrasebook.WORD_GROUPS["status"] == ("hero", "student")
assert said.words("en").duration(5_400) == "1 hour & 30 minutes"
assert said.words("en").day(dt.date(2031, 3, 9)) == "2031-03-09"

# league.records: what the application stores, in words that do not change
room = records.Room("scope-1", "r1", name="Example Room", title=2)
assert "Example Room" not in repr(room)

# league.stores: the protocols the application writes over its database
assert not isinstance(object(), stores.RoomsStore)


# league.ports: a send that raised may have arrived
async def lost():
    raise TimeoutError

assert asyncio.run(ports.outcome_of(lost())) is ports.Delivery.UNSURE
```

```python
import asyncio
import datetime as dt

from cogno_praxis.league import deadline, issuer, opening, path, tokens
from cogno_praxis.league.entry import entry_opening_from_mapping, policy_from_mapping
from cogno_praxis.league.keys import read_opening_code
from cogno_praxis.league.records import Term

rate = {"hours": 15, "minutes": 30, "hint_pct": 5}
stored = {"entry": {"enabled": True, "discipline": "knots", "deadline_days": 13, **rate},
          "path": {"enabled": True, "done_at": "beginner", "courses": ["knots", "kites"],
                   "levels": {level: rate for level in ("beginner", "junior", "mid", "senior")}},
          "term": {"enabled": True}}
today, whose = dt.date(2031, 3, 9), {"scope": "scope-1", "hero": 90417, "contact": "contact-1"}

# league.tokens: one row for each thing the league gave. The table is the application's; this one is in memory
store = tokens.InMemoryTokenStore(max_extras=1, now=lambda: dt.datetime.now(dt.timezone.utc))

# league.path: where a member is, and the code of an open step
courses = path.course_path(stored)
step = path.next_step(courses, [], [], hero=90417)
assert (step.state, step.course, step.level) == ("code", "knots", "beginner")
code, until = asyncio.run(path.step_code(courses, step, tokens=store, today=today, **whose))
assert until == dt.date(2031, 3, 22) and read_opening_code(code).minutes == 30

# league.issuer: the code a member was welcomed with is the same one, however often it is asked for
welcome = issuer.issue_entry(opened_on=today, tokens=store, entry=entry_opening_from_mapping(stored),
                             policy=policy_from_mapping(stored), **whose)
assert asyncio.run(welcome) == code

# league.opening: the levels of a course, for a whole class
levels = {"beginner": opening.LevelRequest("2031-04-20", hours=15, minutes=0, hint_pct=0)}
(level,) = asyncio.run(opening.open_class(store, scope="scope-1", group="group-1", course="kites",
                                          levels=levels, today=today, refused=()))
assert read_opening_code(level.code).for_class and level.code not in repr(level)

# league.deadline: the step that is due
rules = deadline.TermConfig(warn_day=12, alert_day=21, return_day=28, hour=9)
limits = {"warn_day": (2, 90), "alert_day": (2, 90), "return_day": (3, 91), "hour": (7, 19)}
config = deadline.term_config(stored, defaults=rules, limits=limits)
assert deadline.due_step(Term(started_at="2031-03-09T15:30:00-03:00"), config, dt.date(2031, 3, 21)) == "warn"
```

```python
import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace

from cogno_praxis.league import registry_file, sponsor_codes, titles
from cogno_praxis.league.records import TitleRequest
from cogno_praxis.league.sponsor import make_sponsor_code

now = datetime(2031, 3, 9, 12, tzinfo=timezone.utc)

# league.sponsor_codes: the codes of a sponsor, out of the application's store
async def sponsor_codes_of(scope, hero):
    return {make_sponsor_code(4_321): {"at": "2031-03-01T12:00:00+00:00", "used_by": None, "used_at": None}}
members = SimpleNamespace(sponsor_codes_of=sponsor_codes_of)
(held,) = asyncio.run(sponsor_codes.open_codes(members, scope="scope-1", hero=7, ttl_days=20, now=now))
assert held.open_until == "2031-03-21T12:00:00+00:00" and held.code not in repr(held)

# league.titles: when a request expires, and which level a title counts
request = TitleRequest("scope-1", 7, opened_at="2031-03-01T12:00:00+00:00")
assert titles.request_expired(request, now, wait_days=8)
assert not titles.request_expired(request, now, wait_days=9)
assert titles.level_of_title(2) == "junior"

# league.registry_file: the public file, with the names of your own titles
row = registry_file.RegistryRow(hero=7, active=True, public=True, age_band=4, title=1, public_name="Ana",
                                certificate_day=date(2031, 1, 2), since=date(2031, 1, 3))
data = registry_file.build_registry_file(
    [row], key=b"a key of your own", day=date(2031, 3, 9), titles=["a", "b", "c", "d", "e", "f", "g"],
    status_words={"hero": "hero", "student": "student"})
assert '"nome": "Ana"' in data.decode()
assert not registry_file.registry_enabled({"registry": {"enabled": "yes"}})
```

```python
# league.gallery: what a room may be shown, and which item goes next
from cogno_praxis.league import gallery

rules = gallery.GalleryRules(kinds=("photo", "drawing"), per_day=2, per_day_range=(0, 5), max_items=12,
                             max_url=400, max_caption=120)
block = gallery.validate_gallery({"enabled": True, "items": [
    {"url": "https://example.org/lamp.png", "kind": "photo", "caption": "The lamp"},
    {"url": "https://example.org/tree", "kind": "drawing"}]}, rules=rules)
assert gallery.link_text(block["items"][0]) == "The lamp\nhttps://example.org/lamp.png"
assert gallery.least_sent(block["items"][:1], [], "room-a") == block["items"][0]
```

```python
# league.animation: the name of a stored file
from cogno_praxis.league import animation

assert animation.is_sha256("0f" * 32) and not animation.is_sha256("../lamp")
```

```python
import asyncio

from cogno_praxis.league import memory
from cogno_praxis.league.records import Member


# league.memory: the stores of the protocols, in one process
async def one_person_one_hero():
    people = memory.InMemoryPeople()
    await people.register("scope-1", "contact-1", "Ana")
    members = memory.InMemoryMembersStore(people)
    ana = Member("scope-1", 7, contact="contact-1", channel="whatsapp", created_at="2031-03-09T12:00:00+00:00")
    assert (await members.claim(ana))[0]
    created, winner = await members.claim(Member("scope-1", 8, contact="contact-1", channel="whatsapp"))
    assert not created and winner.hero == 7
    assert await members.by_hero("scope-2", 7) is None


asyncio.run(one_person_one_hero())
```

```python
import asyncio
import datetime as dt

from cogno_praxis.league import enrollment, private_chat, rooms, site_lines
from cogno_praxis.league.entry import EntryDecision, policy_from_mapping
from cogno_praxis.league.keys import read_certificate
from cogno_praxis.league.records import Member

# league.site_lines: the labels are the application's
labels = site_lines.SiteLabels(sponsor="Mentor", github="Code page", nobody="no one")
lines = site_lines.read_site_lines("Mentor: LIGA-002R9H\nCode page: ana-example", labels)
assert (lines.sponsor, lines.github) == (90417, "ana-example")
assert site_lines.read_site_lines("Mentor: ?", labels).sponsor is site_lines.SponsorLine.INVALID

# league.private_chat: what a message brings, before anything is read or written
certificate = private_chat.entry_certificate("I am in!\nCERT-002R9H-82G0-0ES9-B1R")
assert certificate == read_certificate("CERT-002R9H-82G0-0ES9-B1R") and certificate.title == 0
assert private_chat.is_cut_certificate("CERT-002R9H-82G0-0E")
assert private_chat.is_touch_alone("/start liga_cert", phrase="I want to join")
assert not private_chat.is_touch_alone("Hi! I want to join", phrase="I want to join")

# league.rooms: an age band without a room gets no invitation
member = Member(scope="scope-1", hero=90417, contact="contact-1", age_band=1, state="active")
assert rooms.band_without_room(member, {1})


# league.enrollment: the certificate of somebody else gives nothing
class Members:
    async def by_hero(self, scope, hero):
        return member

    async def by_contact(self, scope, contact):
        return None


ports = enrollment.EntryPorts(members=Members(), queue=None, tokens=None, register=None, entry=None,
                              policy=policy_from_mapping({}))
entered = asyncio.run(enrollment.register_entry(
    certificate, scope="scope-1", channel="telegram", contact="contact-2", name="Bia", ports=ports,
    now=dt.datetime(2031, 3, 9, 15, tzinfo=dt.timezone.utc)))
assert entered.outcome.decision is EntryDecision.OTHER_NUMBER      # the first number keeps the hero
assert entered.member is None and entered.code is None
```

```python
# league.delivery: what a question is worth, with the numbers of your own league
import asyncio
from types import SimpleNamespace

from cogno_praxis.league import answer, delivery

defaults = delivery.DeliveryDefaults(question_share=0.4, second_share=0.25, private_share=0.75, open_seconds=5400,
                                     seen_seconds=864000, quota=6, max_quota=400)
config = delivery.delivery_config({"question": {"hours": 0.8}}, defaults=defaults)
assert [delivery.question_coins(50, attempt, config) for attempt in (1, 2)] == [40, 10]
assert delivery.question_coins(50, 1, config, private=True) == 30
assert config.quota == 0                                       # no block, no quota
assert delivery.delivery_config({"quota": {}}, defaults=defaults).quota == 6

# league.answer: half of a stored question is not graded. These ports only repeat what they are asked for
ports = SimpleNamespace(tell=lambda event, **fields: None, say=lambda key: key,
                        reply=lambda room, text: delivery.Reply(text))
closed = asyncio.run(answer.answer_question(
    '{"letra": "B"}', "B", student=delivery.Student("contact-1", "Ana"), room="room-1", state=None, ports=ports))
assert closed.text == "delivery.try_again" and closed.private is None
```

```python
# league.awards: a badge is given once
import asyncio
from datetime import datetime, timezone

from cogno_praxis.league import awards
from cogno_praxis.league.tokens import InMemoryTokenStore

store = InMemoryTokenStore(max_extras=1, now=lambda: datetime(2031, 3, 9, 12, tzinfo=timezone.utc))


async def give():
    return await awards.award_badge(3, tokens=store, scope="scope-1", group="room-1", contact="contact-1", hero=7,
                                    course="kites", level="beginner")

assert asyncio.run(give()).startswith("BRASAO-")
assert asyncio.run(give()) is None
```

```python
# league.networks: a comment is one event, whoever sends its link. The accounts of the league are yours
from cogno_praxis.league import networks

accounts = {"youtube": [networks.handle_of("youtube", "https://www.youtube.com/@Example-League")]}
comment = networks.read_link("https://youtu.be/abcdefghijk?lc=Ug0123456789abcdefghijklmn&si=x", accounts)
assert comment.points is networks.Points.COMMENT
assert networks.address(comment) == "https://www.youtube.com/watch?v=abcdefghijk&lc=Ug0123456789abcdefghijklmn"
assert networks.event_key(comment, hero=90417) == networks.event_key(comment, hero=7001)
video = networks.read_link("https://youtu.be/abcdefghijk", accounts)
assert networks.event_key(video, hero=90417) != networks.event_key(video, hero=7001)

# A message with one link: is it a claim? The words people call your assistant by are yours too, and always given
where = {"room": False, "called": False, "entry": False, "registered": ()}
said = networks.step("pronto, Orion", (), (), 90417, video.points, own_words=["Orion"], **where)
assert said is networks.Step.TAKE
assert networks.step("pronto, Orion", (), (), 90417, video.points, own_words=(), **where) is networks.Step.LEAVE
```

```python
# league.profile_badge: whoever follows your account, stars your repository and writes their code in the bio
from cogno_praxis.league import networks, profile_badge

claim = profile_badge.asked("here: github.com/Ana-Example", own_account="example-league")
assert (claim.shape, claim.login) == (profile_badge.Shape.CLAIM, "ana-example")
assert profile_badge.asked("github.com/example-league", own_account="example-league") is None      # your own page

# Your application reads the page. A fact it could not read stays None, and nobody hears a «no» for it
page = profile_badge.Facts(person=True, profile=7, bio="kites #LIGA002R9H", follows=False, starred=None)
assert profile_badge.judge(page, hero=90417, registered=()).verdict is profile_badge.Verdict.LATER
page = profile_badge.Facts(person=True, profile=7, bio="kites #LIGA002R9H", follows=False, starred=True)
assert profile_badge.judge(page, hero=90417, registered=()).missing == ("follow",)

# The link of another site in the same message goes on to league.networks
other = profile_badge.asked("done! youtu.be/abcdefghijk", own_account="example-league")
assert networks.read_link(other.link, {}).points is networks.Points.PUBLICATION
```

```python
# league.proof_words: a member writes that they did it, or sends a picture. The words of a community are yours
from cogno_praxis.league import proof_words

words = proof_words.ProofWords(
    picture="[photo from the contact]", media=(), own_words=("orion",), community=("guilda",), wide=("lanterna",),
    story=("cronica",), titles=("farol vazio",), chapter_numbers=("1", "2"), chapter_count=("3",), chapter_of=("guilda",))
said = proof_words.told("Orion, me inscrevi no canal", words=words, names=())
assert (said.about, said.network) == (proof_words.About.MISSION, "youtube")
assert proof_words.told("me inscrevi numa vaga do LinkedIn", words=words, names=()) is None      # something else

# What a model read in a picture is not what the person typed: a link there is nobody's claim
message = "minha insígnia [photo from the contact] github.com/ana-example"
assert proof_words.typed(message, words=words, picture=True) == "minha insígnia "
assert proof_words.told(message, words=words, names=(), picture=True).network == "github"
```

```python
# league.member_accounts: the accounts a member gives as their own, and never somebody else's
from cogno_praxis.league import member_accounts

words = member_accounts.AccountWords(
    own_account="example-league", examples=("your-login",), own_words=("orion",), greeted=("orion",))
said = member_accounts.given("Meu GitHub é github.com/Ana-Example", words=words, ours={})
(mine,) = said.accounts
assert (mine.site, mine.account, said.whole) == ("github", "ana-example", True)
assert "ana" not in repr(said)                                           # an account is a person's
assert not member_accounts.given("o GitHub da Bia é github.com/bia-example", words=words, ours={}).accounts
assert member_accounts.asks("apague meu GitHub", words=words).what == member_accounts.FORGET

# One account of each site is kept. Whether it may be is for your company to say
seen = {"day": "2031-03-02", "how": member_accounts.PRIVATE}
card = member_accounts.merged({}, mine, **seen, may_keep=lambda site: True)
assert member_accounts.address("github", card["account"]) == "github.com/ana-example"
assert member_accounts.merged({}, mine, **seen, may_keep=lambda site: False) is None
```

```python
# league.story_question: who asks for the question about a story, and which question a letter answers
from datetime import datetime, timedelta, timezone
from cogno_praxis.league import proof_words, story_question

proof = proof_words.ProofWords(
    picture="[photo from the contact]", media=(), own_words=("orion",), community=("guilda",), wide=(),
    story=("cronica",), titles=("farol vazio", "cronica da baia"), chapter_numbers=("1", "2"), chapter_count=("3",),
    chapter_of=("guilda",))
words = story_question.StoryWords(proof=proof, whole=("cronica da baia",), beside=("faroleiro",))
asked = story_question.asks_for("terminei o capítulo 2, manda a pergunta da crônica", words=words)
assert asked is story_question.Asks.STORY
assert story_question.asks_for("quem acertou a pergunta da crônica?", words=words, alone=True) is None        # talk

# How long a question lasts is yours. Its text, its options and its answer never come here
kept = {"question": "q-7", "asked_at": "2031-03-02T20:00:00-03:00"}
now = datetime(2031, 3, 3, 8, 0, tzinfo=timezone(timedelta(hours=-3)))
assert story_question.open_question(kept, now, lasts=timedelta(hours=24)).question == "q-7"
assert story_question.open_question(kept, now, lasts=timedelta(hours=2)) is None
```

```python
# league.mission_talk: who sent what they were told to send, so that nobody is left without an answer
from cogno_praxis.league import mission_talk

words = mission_talk.MissionWords(
    words=("lanterna",), never_paid=("lanterna",), tags=("guilda",), team_roles=("ADMIN",),
    every_minutes=90, least_minutes=30, most_minutes=600)
turn = {"words": words, "assistant": "Orion", "recent_word": False}
assert mission_talk.looks_like_delivery("minha lanterna", with_media=True, **turn)
assert mission_talk.looks_like_delivery("Orion, o que vem depois?", with_media=False, **turn)
assert not mission_talk.looks_like_delivery("boa noite", with_media=True, **turn)
assert mission_talk.counts("GUEST", {"hero": 90417}, words=words)
assert not mission_talk.counts("ADMIN", {"hero": 90417}, words=words)                         # one of the team
assert mission_talk.alert_settings({"student_alert": {"enabled": True}}, words=words).every_minutes == 90
```

```python
# league.claim_answers: whoever runs a league answers a claim that waits, by its number
from cogno_praxis.league import claim_answers

words = claim_answers.AnswerWords(confirm="aceito", refuse="devolvo", listing="fila")
answer = claim_answers.read_answer("Devolvo o pedido 7315, motivo 2", words=words)
assert (answer.action, answer.number, answer.reason) == (claim_answers.REFUSE, 7315, 2)
assert claim_answers.read_answer("aceito 7315 e 2064", words=words).action == claim_answers.LIST      # two: show the list
assert claim_answers.read_answer("pode aceitar o 7315, ok?", words=words) is None
assert claim_answers.numbers_said("pode aceitar o 7315, ok?", words=words) == {7315}       # and show how to answer
```

```python
# league.path_chat: a member who finished a level reads the code of the next one, in private
import asyncio
from datetime import date, datetime, timezone

from cogno_praxis.league import path_chat
from cogno_praxis.league.keys import LEVELS
from cogno_praxis.league.path import PathWords, course_path
from cogno_praxis.league.texts import Texts
from cogno_praxis.league.tokens import CREDIT, REASON_WORK, InMemoryTokenStore, LeagueToken

data = {"entry": {"enabled": True, "discipline": "knots", "deadline_days": 13},
        "path": {"enabled": True, "done_at": "beginner", "courses": ["kites", "lamps"],
                 "levels": {level: {"hours": 12, "minutes": 30, "hint_pct": 0} for level in LEVELS}}}
wording = {spec.key: " ".join([spec.key, *("{" + name + "}" for name in spec.fields)]) for spec in path_chat.TEXTS}


class Words:
    def word(self, group, name):
        return name

    def day(self, day):
        return day.isoformat()


async def course_name(course):
    return course.title()


async def after_the_first_level(private):
    store = InMemoryTokenStore(max_extras=1, now=lambda: datetime(2031, 3, 9, 12, tzinfo=timezone.utc))
    chat = path_chat.PathChat(
        scope="scope-1", path=course_path(data), config=data, channel="whatsapp", course_name=course_name,
        texts=Texts(path_chat.TEXTS, {"en": wording}, {"en": Words()}, languages=("en",)), language="en",
        words=PathWords(levels={level: level for level in LEVELS}, heads=("open",), joins=()),
        asks_code=lambda phrase: True)
    await store.issue(LeagueToken("scope-1", CREDIT, "7:kites:work", group="room-1", contact="contact-1", hero=7,
                                  course="kites", level="beginner", value=45, reason=REASON_WORK, complete=True))
    return await path_chat.level_opened(chat, course="kites", finished="beginner", private=private, tokens=store,
                                        hero=7, contact="contact-1", today=date(2031, 3, 9))

assert "OS-" in asyncio.run(after_the_first_level(True))
assert "OS-" not in asyncio.run(after_the_first_level(False))   # a room reads only that the level is open
```

```python
# league.grader: one yes or no for each criterion, or no reading at all
import asyncio

from cogno_praxis.league import exam_chat, grader


class Backend:
    model = "example-model"

    async def generate(self, system, prompt):
        return '{"criteria": [{"n": 1, "met": true}, {"n": 2, "met": false}]}', 40, 12


def compose(answer, fenced):
    return "Judge each criterion.", "\n".join([answer.question, *answer.criteria, fenced])


answer = grader.OpenAnswer("q1", "Why has a kite a tail?", ("It keeps it steady.", "It adds drag."), "To fly straight.")
reading = asyncio.run(grader.read_one(
    Backend(), answer, compose_prompt=compose, strip_reasoning=str, timeout_s=45.0,
    fence=lambda text: "<answer>\n" + text.replace("<", "") + "\n</answer>"))
assert reading.verdicts == (True, False)
assert grader.read_reply('{"criteria": [{"n": 1, "met": "true"}]}', 1, strip_reasoning=str) is None

# league.exam_chat: what a message is, while a question waits for its answer
command = exam_chat.ExamCommand(exam_chat.ExamAction.SKIP, course="kites")
assert command.action.value == "skip"
assert exam_chat.has_code("here it is: BRASAO-ABCD-1234") and not exam_chat.has_code("a kite has a tail")
assert exam_chat.has_code("GIFT-7Q2M", prefixes=("GIFT",))
```

```python
import asyncio
import datetime as dt

from cogno_praxis.league import promotion_chat, rooms, sponsorship
from cogno_praxis.league.keys import make_hero_code
from cogno_praxis.league.promotion import ORIGIN_TEAM
from cogno_praxis.league.records import Member
from cogno_praxis.league.texts import Texts
from cogno_praxis.league.titles import PromotionDefaults

# league.sponsorship: what a company configured, and what a message brings
config = {"sponsor": {"enabled": True, "root": 5001}, "promotion": {"enabled": True}}
assert sponsorship.root_hero(config) == 5001 and sponsorship.capped_by_title(config)
code = make_hero_code(hero=90417, number=0)
assert sponsorship.pasted_hero(f"look: {code}") == 90417
assert promotion_chat.pasted_title(code) is None                    # a hero is not a title

# every word is the application's: here each text is its own key
specs = list(dict.fromkeys([*sponsorship.TEXTS, *promotion_chat.TEXTS, *rooms.TEXTS]))
words = {spec.key: spec.key + "".join(" {" + name + "}" for name in spec.fields) for spec in specs}


class Words:
    def word(self, group, name):
        return name

    def day(self, date):
        return date.isoformat()


member = Member(scope="scope-1", hero=90417, contact="contact-1", title=1, state="active")


class Members:
    async def by_hero(self, scope, hero):
        return member


ports = promotion_chat.PromotionPorts(
    sponsor=sponsorship.SponsorPorts(members=Members(),
                                     texts=Texts(specs, {"en": words}, {"en": Words()}, languages=("en",))),
    defaults=PromotionDefaults(member_opens=True, wait_days=6, retry_days=12, days_range=(2, 90),
                               team_opens_from=6, root_ok_from=5, rules={}))


async def nobody_can_tell(scope, hero):
    return None


# league.promotion_chat: a debt that cannot be read is not «owes nothing»
result = asyncio.run(promotion_chat.request_promotion(
    ports, scope="scope-1", config=config, origin=ORIGIN_TEAM, hero=90417, door=nobody_can_tell,
    now=dt.datetime(2031, 3, 9, 15, tzinfo=dt.timezone.utc), language="en"))
assert (result.result, result.title) == ("blocked", 2)
```

```python
# league.economy_chat: a balance is read off the book, for the member who asks
import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace

from cogno_praxis.league import economy_chat
from cogno_praxis.league.book import EconomyDefaults, InMemoryTokenLedger
from cogno_praxis.league.texts import Texts
from cogno_praxis.league.workers import deadline_tick, economy_tick

texts = Texts(economy_chat.TEXTS, {"en": {s.key: " ".join([s.key, *("{" + name + "}" for name in s.fields)])
                                          for s in economy_chat.TEXTS}}, {"en": None}, languages=["en"])
members = SimpleNamespace()                                      # your MembersStore


async def ask(text, economy):
    return await economy_chat.reply(
        text, scope="scope-1", contact="contact-1", config={"economy": {"enabled": True}}, economy=economy,
        members=members, tokens=None, texts=texts, language="en",
        command=lambda t: economy_chat.EconomyCommand(economy_chat.EconomyAction.BALANCE) if t == "funds" else None,
        root_account=lambda config: None, protege_hops=2, now=lambda: datetime(2031, 3, 9, tzinfo=timezone.utc),
        defaults=EconomyDefaults(loan=70, return_pct=10, repay_pct=40, due_days=20, price_pct=50, min_title=2))

port = SimpleNamespace(ledger=lambda scope: InMemoryTokenLedger(), hero_lock=lambda scope, hero: nullcontext())
assert asyncio.run(ask("hello", port)) is None                   # no command: an ordinary turn
assert asyncio.run(ask("funds", None)) is None                   # no economy

# league.workers.economy_tick: every field of a summary is a count
assert economy_tick.TickSummary(charges=2)._asdict() == {
    "courses": 0, "heroes": 0, "charges": 2, "contracts": 0, "notices": 0, "sent": 0, "unbooked": 0, "held": 0}

# league.workers.deadline_tick: the texts a package must have to use it
assert {s.key: s.audience for s in deadline_tick.TEXTS} == {
    "term.notice": "private", "term.alert": "private", "term.over": "private", "term.room_over": "room",
    "team.term": "team"}
```

```python
# league.workers.pace: writing first to people, a few at a time
from datetime import datetime, timedelta, timezone

from cogno_praxis.league.records import SENT_PACKAGE, Sent
from cogno_praxis.league.workers import day_welcome, pace, reception

rules = pace.PaceRules(per_day=12, pause_s=(8, 15), gap_parts=(0.5, 1.5))
at = datetime(2031, 3, 9, 12, tzinfo=timezone.utc)
sent = Sent(scope="scope-1", channel="telegram", kind=SENT_PACKAGE, day="2031-03-09", contact="contact-1",
            ref="batch-1:7", ok=True, sent_at=at.isoformat())
assert pace.left_today([sent], at, rules) == 11
end, last = pace.gap_end([sent], "telegram", 40, rules)
assert last == "batch-1:7" and timedelta(minutes=20) <= end - at <= timedelta(minutes=60)
person = pace.person_digest("telegram", "contact-1", lambda channel, address: (address,))
assert pace.had_a_first_message([sent], person, lambda channel, address: (address,))

# league.workers.day_welcome: the greeting of a group is off until somebody switches it on
config = {"boas_vindas": {"grupos": {"room-1": {"enabled": True, "hora": 9}, "room-2": {"enabled": "yes"}}}}
assert day_welcome.welcome_option(config, "room-1") == day_welcome.WelcomeOption(enabled=True, hour=9)
assert not day_welcome.welcome_option(config, "room-2").enabled

# league.workers.reception: the check counts from an instant, so nobody who was already there is written to
numbers = reception.ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 10, 50), grace_hours=(30, 5, 60),
                                     max_removals_day=(2, 0, 7))
assert not reception.reception_config({"reception": {"check": True}}, numbers=numbers).check
change = reception.reception_change({"check": True}, {}, numbers=numbers, at=at.isoformat())
assert reception.reception_config({"reception": change}, numbers=numbers).since == at.isoformat()
```

```python
import asyncio
from datetime import datetime, timedelta, timezone

from cogno_praxis.league import memory
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import SUBJECT_CERTIFICATE, Member, QueueItem, StoredConfig
from cogno_praxis.league.texts import Texts
from cogno_praxis.league.workers import packages, pace, room_batch, waiting_list
from cogno_praxis.league.workers.reception import ReceptionNumbers

DATA = {"batch": {"quiet_s": 10, "max_s": 60, "max_names": 4}, "entry": {"enabled": True},
        "reception": {"private": True, "write_first": True}}
clock = [datetime(2031, 3, 9, 14, tzinfo=timezone.utc)]


class Channel:
    def __init__(self):
        self.sent = []

    async def to_contact(self, scope, contact, text):
        self.sent.append((contact, text))
        return Delivery.DELIVERED

    async def to_room(self, scope, channel, group, text):
        self.sent.append((group, text))
        return Delivery.DELIVERED


class Words:
    def word(self, group, name):
        return name

    def people(self, shown, rest):
        return " and ".join(shown)


async def compose(scope, channel, contact, data, now):
    return f"your code, {contact}"


async def a_minute_in_a_room():
    batches, ledger, config, channel = (memory.InMemoryBatchesStore(), memory.InMemorySendLedger(),
                                        memory.InMemoryLeagueConfigStore(), Channel())
    queue = memory.InMemoryQueueStore(batches)
    config.put(StoredConfig("scope-1", DATA))
    wording = {spec.key: " ".join([spec.key, *("{" + name + "}" for name in spec.fields)]) for spec in room_batch.TEXTS}

    # league.workers.packages: each one in private, once, when it is their turn
    private = packages.PackageSender(
        ledger=ledger, sender=channel, compose=compose, forms=lambda channel, address: (address,),
        pace=pace.SendPace(ledger, pace.PaceRules(per_day=12, pause_s=(8, 15), gap_parts=(0.5, 1.5))),
        numbers=ReceptionNumbers(write_batch=(4, 2, 6), write_gap_minutes=(20, 10, 50), grace_hours=(30, 5, 60),
                                 max_removals_day=(2, 0, 7)))

    # league.workers.room_batch: one reply for everybody, after their packages
    worker = room_batch.RoomBatchWorker(
        queue=queue, batches=batches, config=config, ledger=ledger, sender=channel, language="en",
        texts=Texts(room_batch.TEXTS, {"en": wording}, {"en": Words()}, languages=("en",)), now=lambda: clock[0],
        rules=room_batch.BatchRules(attempts=4, retry_after=timedelta(minutes=1), cut_after=timedelta(minutes=2)),
        packages=private)
    for n, name in enumerate(("Ana", "Bia"), start=1):
        await queue.add(QueueItem(scope="scope-1", channel="telegram", group="room-1", subject=SUBJECT_CERTIFICATE,
                                  key=str(n), contact=f"contact-{n}", shown_name=name, outcome="new"),
                        at=clock[0].isoformat())
    for _ in range(20):
        clock[0] += timedelta(seconds=5)
        await worker.tick()
    assert [to for to, _text in channel.sent] == ["contact-1", "contact-2", "room-1"]
    assert "Ana and Bia" in channel.sent[-1][1]


async def a_wait():
    # league.workers.waiting_list: a person keeps the place, and the date, they first got
    people = memory.InMemoryPeople()
    await people.register("scope-1", "contact-1", "Ana")
    waits = memory.InMemoryWaitingListStore(people)
    await memory.InMemoryMembersStore(people).claim(Member("scope-1", 7, contact="contact-1", channel="telegram"))
    asks = {"scope": "scope-1", "hero": 7, "contact": "contact-1", "title": 2, "channel": "telegram"}
    first = await waiting_list.enroll(waits, **asks, at="2031-03-09T12:00:00+00:00")
    assert await waiting_list.enroll(waits, **asks, at="2031-03-10T12:00:00+00:00") == first


asyncio.run(a_minute_in_a_room())
asyncio.run(a_wait())
```

See [`docs/HOST_INTEGRATION.md` §9](docs/HOST_INTEGRATION.md).

## Selling: what a sale leaves behind (no server, imported in process)

The **SELLER** persona is prompts only and never charges. What the sale leaves behind is a set of
**rules, ports and in-memory stores** under `cogno_praxis.seller`, which a host imports and drives
itself: no FastMCP server, no tool, no network, no model, no database, and no log line. A
persistent adapter, the encryption at rest, the routes and every sentence a person reads are the
host's.

| Module | What it is |
|---|---|
| **`seller.orders`** | the order a charge is raised against: an exact `Decimal` total (a float is refused at construction), the closed table of status moves, the staff-only undo of a mistaken `paid`, one event per move, and the `OrderStore` port with its in-memory store |
| **`seller.receipts`** | the pure rules over the file a contact sends to show they paid: the closed list of types and the size ceiling, the open order it is filed against, the retention that never reaches an open order. It reads no amount and moves no order. The three sentences a person reads are the caller's (`ReceiptPhrases`, no default) |
| **`seller.receipt_store`** | the `OrderReceiptStore` port, its in-memory store with an atomic per-order cap, and the deadline sweep |
| **`seller.item_images`** | the images of one catalogue item: the format read from the magic bytes, the pixel budget checked before a decode, the re-encode that writes the pixels and no metadata, one main image per item, and what saving the catalogue again moves or removes. The re-encode needs Pillow: `pip install "cogno-praxis[images]"`; without it the call raises `ImagingUnavailable` and the rest of the module works |

See [`docs/SELLER.md`](docs/SELLER.md).

## Stored e-mail templates and their preview (no server, imported in process)

`cogno_praxis.email_fields` (above) says what a template may hold and renders it. Two modules sit on
it, and neither ships a template or a sentence a host cannot replace:

| Module | What it is |
|---|---|
| **`email_templates`** | the templates a tenant stores per persona, through two doors that share their checks: `normalise_templates` refuses by name at the save, `parse_templates` drops the same ones in a turn, and `refused_stored` says which and why. It also reads the tenant's tags, hints, sources and scopes from its settings. The refusals are `TemplateTexts` |
| **`email_preview`** | `preview_template`: the send's own render over an invented context, always with the HTML and the signature, which a send draws only when its body carries a table. The invented values are `PreviewTexts` |

A value never becomes markup, a second header line or a marker. See
[`docs/EMAIL_TEMPLATES.md`](docs/EMAIL_TEMPLATES.md).

## Quickstart — a complete agent in 15 minutes

The fastest way to *feel* the whole stack: `examples/secretary_demo.py` runs the
full cognitive pipeline (cogno-soma over the cogno-anima stages) against local
Ollama, with this repo's scheduler vertical served as a real MCP subprocess and
the bundled SECRETARY persona doing the talking:

```bash
# 1. local models (the download dominates the 15 minutes)
ollama pull qwen3:8b && ollama pull nomic-embed-text

# 2. the Cogno chain, from PyPI, and then cogno-homeo from git: this repo asks for its 0.1.3, which is
#    not on PyPI yet
pip install cogno-homeo cogno-synapse cogno-anima cogno-soma "cogno-mcp[mcp]"
pip install "cogno-homeo @ git+https://github.com/sudoers-ai/cogno-homeo.git"

# 3. this repo + the demo
git clone https://github.com/sudoers-ai/cogno-praxis && cd cogno-praxis
pip install -e .
python examples/secretary_demo.py --trace     # --trace shows the cognition live
```

Then just talk, in any language:

```
você> oi, queria marcar uma consulta com o dr silva amanhã às 9 da manhã
  [NOUMENO]  "Hello, I would like to schedule an appointment with Dr. Tavorin tomorrow at 9…"  (pt → en)
  [NER]      ACTION_REQUEST · NEUTRAL · domains=['HEALTH'] · pii_risk=NONE
  [ID]       route=EGO · goal=NEW · turn=1
  [EGO]      resolve_date(expression=tomorrow) ✓
  [EGO]      check_availability(host_id=dr_silva, date=2026-07-11) ✗   ← Saturday: rejected
  [EGO]      book_appointment(host_id=dr_silva, date=2026-07-13, time=09:00, …) ✓
  [JUDGE]    approved=True
SECRETARY> Oi, Zilda! 😊 Amanhã, 11/07, não tem expediente aos sábados, então sua
           consulta com o Dr. Tavorin foi marcada para o próximo dia útil, 13/07, às 9h. ✅
```

That weekend recovery is the pipeline working as designed: the vertical's
working-day rule rejected the tool call, the EGO self-corrected, the judge
approved, and the voice explained — all on a free 8B local model.

## Run a vertical

```bash
pip install "cogno-homeo @ git+https://github.com/sudoers-ai/cogno-homeo.git"   # 0.1.3, not on PyPI yet
pip install -e .                    # from a clone of this repo; pulls the mcp SDK
python -m cogno_praxis.scheduler.server      # serves the demo over stdio
```

The host connects to it with cogno-mcp:

```python
import sys
from cogno_mcp import MCPDispatcher, stdio_session

async with stdio_session(sys.executable, args=["-m", "cogno_praxis.scheduler.server"]) as s:
    # `AsCaller` is examples/as_caller.py: who is writing, said by the host in every call
    dispatcher = AsCaller(await MCPDispatcher.create(s), identity_id="ana", role="GUEST")
    # bind to the SECRETARY persona + run the pipeline:
    await pipe.run_turn(ctx, cfg, dispatcher=dispatcher)     # cogno-soma
```

**The agenda refuses a call that does not carry the caller's role.** Listing, confirming, completing,
moving and cancelling take `identity_id` and `role`, which the host fills and the model never sees. See
[`docs/HOST_INTEGRATION.md` §8](docs/HOST_INTEGRATION.md), «Whose rows a call may touch».

Tool **annotations** (`readOnlyHint` / `destructiveHint`) flow through cogno-mcp into
the EGO's read-only mask + confirmation gate — e.g. `cancel_appointment` is destructive,
so the EGO holds it for confirmation.

## Anatomy of a vertical (`scheduler`)

- `store.py` — domain types (`Host`, `Appointment`) + an `AppointmentStore` **port**
  (Protocol) with an in-memory default. Appointments are structured domain data, not
  conversation memory, so the vertical owns its store (host plugs a real DB adapter);
  `cogno-engram` stays for episodic/KG memory.
- `service.py` — pure scheduling logic (book / cancel / availability / status
  lifecycle + the "from tomorrow on" rule) over the store. It also reads the dates a person writes, in
  Portuguese, English and Spanish, with the names of the package's one table of months and weekdays,
  `cogno_praxis/calendar_words.py` ([`docs/HOST_INTEGRATION.md` §10.1](docs/HOST_INTEGRATION.md)).
- `server.py` — the thin FastMCP wrapper exposing the service as annotated tools.
  `build_server(service)` is the only injection seam (see `examples/run_with_db.py`).
- `appointment_registry.py` — the reader half of the `list_appointments` listing:
  `appointments_from_reads` gives whose each appointment is, with whom and when, by id, so a
  confirmation names the appointment from what was read and not from what a model wrote. The names it
  compares (`same_person`, `host_id_for_name`) are whole names, without accent or case.

> **Config is in memory, not in the store.** The tenant's rules (hours / lunch / weekends /
> slot) are injected once at service construction and held in memory; appointments are the only
> thing the store persists. `set_schedule_settings` therefore changes the **currently running**
> server's rules and nothing more — a real change on a long-lived standalone server, but lost on
> restart, and reset every turn for a host that runs this vertical as a short-lived per-turn
> subprocess. The tool's result says so and never reads as a saved write; persisting a rule
> change is the storage owner's job (e.g. the host writes its own tenant config and re-injects
> it on the next turn).
- `prompts/` — the bundled **SECRETARY** persona slots (system / scope / limits / voice),
  loaded by the host via `cogno-persona`, and a second wording of the first
  (`system_compact.txt`, labelled `compact` by `system_meta.json`), read only by a host that asks
  for it. The capability is persona-agnostic; SECRETARY is simply its default face.

A vertical's tool **wins the name** over a host builtin (the dispatcher is first-wins and
module sources come first) — if a vertical ships a tool, it is because that tool matters to
the domain. The flip side: a model then sees *your* shell, so improvements to the host's
builtin never reach personas using your module. Put the behaviour in `service.py` and keep
both shells thin — `resolve_date` exports its parser **and** its spoken-form renderer, which
the host's builtin imports rather than copying. See
[`docs/HOST_INTEGRATION.md` §6.1](docs/HOST_INTEGRATION.md).

## The Cogno ecosystem

`cogno-praxis` is one organ of **[Cogno](https://github.com/sudoers-ai)** — a family of
small, composable, Apache-2.0 libraries that together form a complete
conversational-agent platform. Each library owns a single concern and stays
infra-agnostic; a **host** assembles them into a running agent:

![The Cogno ecosystem](docs/assets/cogno-ecosystem.svg)

The open-source libraries are the organs; the **host is the body** that joins
them. Our reference host — `cogno-host`, with its `cogno-ui` dashboard — is the
private product layer, but it holds no special powers: everything it does rides
on the public seams documented in each library's `docs/HOST_INTEGRATION.md`, so
you can assemble a body of your own.

## Development

```bash
pip install -e ".[dev]"
pytest tests/unit -q            # service + server (in-process), no network
pytest tests/integration -q     # scheduler server over stdio via cogno-mcp (the real loop)
                                # + the Postgres store, against `cogno_praxis_test` on the
                                # local server — taken from COGNO_PG_DSN if the shell exports
                                # one, else libpq's PGHOST/PGPORT/PGUSER/PGPASSWORD (whose
                                # defaults are what CI's postgres service serves). Auto-skips
                                # if nothing is listening. Those tests DROP TABLE, so the
                                # database NAME is never taken from any of them: it is always
                                # `cogno_praxis_test`. COGNO_TEST_PG_DSN overrides the server,
                                # and a connection that does not certainly end in that database
                                # on this machine is refused at collection.
ruff check cogno_praxis tests examples scripts && mypy cogno_praxis scripts   # as CI runs them
python examples/host_min.py     # spawn the server + run a reception flow
```

CI runs the two suites together under a coverage gate
(`pytest tests -q --cov=cogno_praxis --cov-fail-under=90`).

## Documentation

Every `.md` of this repository.

- [`docs/TESTING.md`](docs/TESTING.md) — the minimum testing standard every pull request meets:
  the four levels (unit, integration, end-to-end, bench), each declared RUN or N/A in the PR's
  fixed declaration block. The same text, byte for byte, in host, praxis and the dashboard;
  `tests/unit/test_testing_standard_is_the_shared_text.py` pins its digest.
- [`docs/HOST_INTEGRATION.md`](docs/HOST_INTEGRATION.md) — how a host connects a vertical: the
  boundary, connect + bind, the personas and their prompt slots, persistence, the tool policy the
  EGO's gates read, adding a vertical, and §8, the environment each vertical's server reads.
- [`docs/BOOKKEEPER.md`](docs/BOOKKEEPER.md) — the financial vertical: its tools, why
  `remove_by_search` asks a second question, and what counts as a source for a figure.
- [`docs/COORDINATOR.md`](docs/COORDINATOR.md) — the academic vertical: deadlines, the discipline
  that names nothing, the free slot, the holiday read by its base name, `confirm_swap`'s empty
  professor, the coordination's e-mail through the tenant's tags and what the tools print for it,
  the rehearsal seed.
- [`docs/ADMIN.md`](docs/ADMIN.md) — the administrative changes that await a decision (the
  lifecycle, the keyword, the hash chain and `decide`), and the read-only vertical of the NEO
  administrator persona: its
  two tools, why the tool surface is read from the source, the closed rules of a change's size, and
  the three-layer summary. Wiring it into a host is the host's.
- [`docs/SELLER.md`](docs/SELLER.md) — what a sale leaves behind: the order and its moves, the
  payment receipts, the images of a catalogue item; the library's half and the host's.
- [`docs/EMAIL_TEMPLATES.md`](docs/EMAIL_TEMPLATES.md) — the stored e-mail templates and their
  preview: the two doors, the settings keys, the sentences a host replaces, what a value can never do.
- [`docs/BOOKKEEPER_PLAN.md`](docs/BOOKKEEPER_PLAN.md) — **historical.** The approved plan that
  ported the bookkeeper, in three phases across this repository and the host. It names files in
  other repositories and a count of tools that has since grown; `docs/BOOKKEEPER.md` is the
  vertical as built.
- [`docs/NEO_SCOPE.md`](docs/NEO_SCOPE.md) — the scope lock on the admin persona's pull requests.
  It runs on every pull request and applies to the bridge's accounts (`scripts/neo_bridge_logins`),
  `neo/…` branches and branches imitating the prefix; a person's other pull request runs and
  passes with "not a NEO pull request". It allows only `cogno_praxis/`, never the admin package, the build, the
  workflows, the checker or the docs, and the head must be linear on one merge base. It never allows editing a test; new unit tests are allowed
  only behind `NEO_MAY_ADD_TESTS`, which is off by default. The doc lists what it refuses, by rule,
  and why it runs on `pull_request_target`.
- [`LOGGING.md`](LOGGING.md) — every log event the library emits, the class of every value a line carries, and what is never logged (no name, no id, no text of the tenant's).
- [`CHANGELOG.md`](CHANGELOG.md) — every change, newest first.

Apache-2.0.
