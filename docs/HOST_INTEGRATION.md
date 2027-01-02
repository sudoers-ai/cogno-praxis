# Host integration — cogno-praxis

A praxis vertical is a standalone MCP server. The host orchestrates it; it never
imports the host. This guide maps the seams for the `scheduler` vertical — the agenda
capability that ships the **SECRETARY** persona (the others follow the same shape).

## 1. The boundary

| Layer | Owns |
|---|---|
| **vertical (cogno-praxis)** | domain logic + domain data (e.g. appointments) + the tool surface, as a FastMCP server. |
| **cogno-mcp** | the transport bridge: turns the server into a cogno-anima `ToolDispatcher`. |
| **host** | orchestration: persona selection, the pipeline (cogno-soma), dispatcher composition, RBAC/ceiling, when to confirm, metering, channels, conversation memory. |

Two layers of "business rules": **orchestration** rules are the host's; **domain**
rules are the vertical's. Keep them apart — the host never computes a domain answer,
the vertical never decides persona/routing.

## 2. Connect + bind

```python
import sys
from cogno_mcp import MCPDispatcher, stdio_session

async with stdio_session(sys.executable, args=["-m", "cogno_praxis.scheduler.server"]) as s:
    # who is asking, in every call: the agenda refuses one with no role (`examples/as_caller.py`)
    scheduler = AsCaller(await MCPDispatcher.create(s), identity_id=contact.id, role=contact.role)
    # compose with other sources the persona allows:
    from cogno_anima.tools import CompositeDispatcher
    dispatcher = CompositeDispatcher([scheduler, cortex_skills, native_tools])
    await pipe.run_turn(ctx, cfg, dispatcher=dispatcher)     # cogno-soma + SECRETARY persona
```

Transports (stdio / HTTP / SSE) and lifecycle are cogno-mcp's; the host chooses how to
run the server (subprocess for stdio, or a long-running HTTP service it connects to).

## 3. The SECRETARY persona (and adding your own)

`scheduler` is the *capability*; **SECRETARY** is the default *persona* that ships with
it. Its prompt slots live in `cogno_praxis/scheduler/prompts/` (`system.txt`,
`scope.txt`, `limits.txt`, `voice.txt`). Load them via `cogno-persona` and pass them
into the `TurnConfig` (`ego_prompt` / `scope_prompt` / `limits_prompt` / `voice_prompt`).
SECRETARY is the **base/entry persona** the host selects by default and falls back to (it
routes the visitor to specialists) — and it works for any company with zero config.

The prompts carry host-injected placeholders kept literal in the files: `{secretary_name}`,
`{tenant_name}`, `{identity_label}` / `{identity_role}` / `{identity_email}`, and the blocks
`{{ROLE_CAPABILITIES}}` / `{{TENANT_PERSONAS}}`. The host fills them (RBAC, identity,
departments) when it renders the persona — the vertical knows none of it.

### A shorter `system` text, on request (`version="compact"`)

A persona may ship a second wording of its `system` text: `system_compact.txt`, which
`system_meta.json` labels `compact`. `scheduler` and `coordinator` have one. cogno-persona's loader
resolves the label:

```python
from cogno_persona.loader import list_versions, load_prompt

load_prompt(prompts_dir, "system.txt")                      # the text a host reads today
load_prompt(prompts_dir, "system.txt", version="compact")   # the shorter one
list_versions(prompts_dir, "system.txt")                    # {"compact": {"file": …, "date": …, "note": …}}
```

- **It is off by default.** With no `version` the loader never looks at the map, and `system.txt` is
  the file it was, byte for byte. There is no flag in this library.
- **It renders the same way**: the placeholders and the blocks of `system.txt`, in the same order.
  For the contact by reference (below) the slot is still `system`:
  `by_reference("scheduler", "system", compact_text)`.
- **One rule per line, and a line names its tool.** A host that filters tools by role can drop the
  lines whose tools the role does not have, and what it drops is whole rules. The lines that name no
  tool stay for every role; `tests/unit/test_compact_persona_texts.py` lists them.
- **An unknown label answers `system.txt`**, and says so only in the log. A host that wants the short
  text should check `list_versions` once, at start.
- **A deployment whose executor is a local model keeps `system.txt`.** Measured on `qwen3:8b`,
  shorter texts lost cases both times. Measure your own model over your own conversations before
  turning it on: this library does not.

### The contact's name by reference (`cogno_praxis.contact_wording`)

`{identity_label}` puts the contact's display name IN LINE, inside sentences of the persona's
own prompt: 21 places in 11 files (every `system.txt` and `voice.txt` but the scopes, plus
`scheduler/limits.txt`). A display name is text the contact controls. A host that already
hands the turn's third-party data to the model inside a fence can keep the name there and
have the prompt point at it:

```python
from cogno_praxis.contact_wording import CONTACT_REFERENCE, by_reference

text = by_reference("scheduler", "voice", template_text)      # no {identity_label} left
rendered = render(text, {CONTACT_REFERENCE: "«[CONTACT]»", "tenant_name": ..., ...})
```

- **It is opt-in and per call.** Without the call the template is the shipped file, byte for
  byte. There is no flag in this library.
- **`vertical` and `slot`** are the package directory and the file stem
  (`cogno_praxis/<vertical>/prompts/<slot>.txt`). A template with no entry (every `scope.txt`)
  comes back as the same object; so does a text none of the sentences are in.
- **The reference is yours.** Each slot gets exactly ONE `{contact_reference}`; fill it with
  the pointer to the block where you put the name. Fill it in the template you STORE as well:
  it is a constant of your host, not contact data, and it is what tells the two wordings apart
  in a prompt digest.
- **Only swap when the name is really there.** A pointer with no entry behind it is a defect.
  For a contact with no name, do not call `by_reference`: the shipped wording with your
  placeholder label is the right one.
- **Spoken examples carry a marker, never the pointer**: `NAME_MARKER` (`<nome do contato>`),
  with a sentence saying it stands for the name. A reply that contains the marker or your
  reference is a failure worth counting on your side; an instruction is not a guarantee.
- **A `{identity_label}` of your own** (a fragment you compose, another template) is not in
  this table and is not swapped. Decide what it renders to in this mode; failing closed
  (the pointer instead of the name) is the conservative choice.

What a model does with the by-reference sentences is not something this library measures.
Measure it in both wordings before turning it on: the voice must still greet by the right name
and never say «o contato», the marker or the reference in a greeting, and the judge must not
start rejecting a greeting by name.

### `scope.txt` is ONE capability's scope — the host composes the persona's

Each vertical ships a `scope.txt` that answers *"is this request mine?"* for **that capability
alone**. None of them may claim the assistant: a turn routinely carries several capabilities
(another vertical, the host's own skills), and the one whose prompts happen to be the persona's
primary has no way to know what the others are. So every file here states its own IN/OUT lists
and then says, in as many words, that a request another capability offered on this turn serves
is in scope even where this text is silent or appears to forbid it.

That sentence was earned rather than designed. A front desk holding a published-material reader
refused a contact's question about that material, because the scheduler's scope said the
assistant `ONLY handles … scheduling` and listed `homework` under BLOCK — and it kept refusing
after the host put the turn's tool table into the same prompt, and again after the table was
promoted above the definition. Prose that claims exclusivity outranks a rule stacked on top of
it, so the claim had to go.

Two things are NEVER waived by another capability, and each file says so itself: performing a
specialist's actual domain work (diagnose, prescribe, advise) and abusive/unsafe input. A
retraction that waived those would be the guard removed under another name.

**"Abusive" is defined, in the same sentence, in every file that uses the word** (its last
paragraph): an insult or a threat aimed at a PERSON, the assistant included; criticism of what
the assistant wrote, even crude or profane, is a request to change that text. Undefined, the word
was read as TONE — a contact who swore at a message the assistant had proposed was refused for
asking it to write a better one. The sentence is English in the Portuguese files too, so there is
one string to keep equal (the interviewer, whose file also says «ofensivas», opens it with
`"Abusive"/"offensive"`, the one permitted variant); `tests/unit/test_abusive_is_defined_in_every_scope.py` derives the files
from the disk and pins the sameness.

**A message to the team is in scope wherever the notification tool is offered.** The
definitions whose persona the host offers `notify_user` carry the same IN SCOPE line (scheduler,
bookkeeper, interviewer; the coordinator's measured definition already allows it and is left as
it was) for composing, rewriting or sending a message to a staff
member, corrections to a just-proposed or declined message included. The guard's "a request
another capability serves is in scope" clause did not carry it on its own: the definition is the
lever. `tests/unit/test_messages_to_the_team_are_in_scope.py` pins the line and the set.

**The composition is the HOST's.** This repo ships the fragments; which of them a turn gets —
and in what order — is decided where the bindings and the tool surface live.

**Customizing.** A company that needs a richer receptionist does **not** edit the bundled
SECRETARY. It defines its **own** persona (host-side, via cogno-persona) that targets the
same `scheduler` capability and composes extra tool sources (other verticals, cortex
skills, native functions) with `CompositeDispatcher`. The scheduler is reused unchanged;
the new persona just brings its own 4 prompt slots + whatever sources it declares.

## 4. Persistence

The vertical persists through its own port (`AppointmentStore`), defaulting to
in-memory. For production inject a real adapter (Postgres/Redis/your DB) implementing
the Protocol — the server logic is unchanged. Appointments are structured domain data;
keep them out of `cogno-engram` (which is conversation/episodic memory).

**Where the DB connection lives.** There are two ways in, and both end in
`build_server(service)`:

- **The shipped entry point reads the environment.** `python -m cogno_praxis.scheduler.server`
  builds its service in `_seeded_service()`: with `COGNO_SCHEDULER_DSN` set it persists in
  Postgres (`PgAppointmentStore`, scoped by `COGNO_SCHEDULER_SCOPE`); without it, it is the
  in-memory demo with three demo professionals. The scheduler has NO module-level `mcp`: the
  server is built only under `__main__`, because building it on import opened two connections
  per subprocess. The bookkeeper and the companies vertical follow the same rule, so importing
  any of the three opens nothing. §8 lists every variable.
- **Or the host writes its own entry point** that builds the service over its adapter and runs
  it (see `examples/run_with_db.py`):

```python
store = MyPostgresAppointmentStore(dsn=os.environ["SCHEDULER_DSN"])  # connection born here
build_server(SchedulerService(store=store)).run()                    # in the vertical's process
```

The DB connection is created **inside the vertical's own process** and never crosses the
MCP boundary — the host that connects (stdio subprocess or a long-running HTTP service)
need not share the pool. **Multi-tenancy** is just *which* store/DSN you build here (one
process/DSN per tenant), not a column the scheduler filters — it stays tenant-agnostic.

A real adapter must implement the full `AppointmentStore` port, including the **write port**
`put_host` (persist a host's state). `set_auto_confirm` writes the flag back through it,
because `get_host` may return a row-rebuilt copy whose mutation would otherwise be lost.

## 5. Tool policy → EGO gates

Each tool's `annotations` drive the EGO via cogno-mcp:
- `readOnlyHint=True` (reads) → never masked, never gated.
- writes (`book_appointment`) → `is_mutating` true → masked under `ego_readonly`. Not held by
  the core: the scheduler's and the bookkeeper's prompts tell the executor to CALL the write
  (`book_appointment`, `add_income`, `add_outcome`) and let the system ask, so they presume a
  host that holds every mutating tool until the user agrees. A host without that gate adds its
  own confirmation instruction.
- `destructiveHint=True` (`cancel_appointment`) → `requires_confirmation` → the EGO
  holds the call until the host confirms (gate B — by NAME, **before** it runs).
- no `destructiveHint`, but the reply carries `_meta["cogno-mcp/needs_confirmation"]`
  (`remove_by_search`) → gate C: the call RAN, READ, and asks about THIS row. The two are
  exclusive — B pre-empts C, since a tool it holds never executes — so a tool whose danger is
  per-call declares the second and not the first. `_meta["cogno-mcp/confirm_arguments"]` names
  what the host must add to the call once the user agrees; the host holds the consent, the tool
  names the argument.

## 6. Adding a vertical

Mirror `scheduler/`: `store.py` (types + a store Protocol + in-memory default),
`service.py` (pure domain logic), `server.py` (`build_server(service)` → FastMCP with
annotated tools + a `python -m` entry that builds the service from the environment), `prompts/` (the bundled
default persona slots). Keep domain logic in `service.py` (testable without MCP); keep
`server.py` thin.

### 6.1 When your tool has the same name as a host builtin

The host ships cross-cutting builtins — `resolve_date` is the one every persona gets. The
`CompositeDispatcher` is **first-wins** and module sources come **before** the host's extras,
so **your module's tool wins the name**. That is deliberate: if a vertical ships a tool, it
is because the tool matters to that domain, and the host must not override it.

The cost is that a model then sees *your* version, and any improvement made to the host's
builtin never reaches the personas that use your module. That already happened here: on
2026-08-04 the host's `resolve_date` gained a description naming every form the parser
accepts and an error that tells the model to *ask the user*, and the SECRETARY — which uses
the scheduler's copy — got neither. Two shells over one parser had drifted.

**So the rule is: put the behaviour in the library, keep both shells thin.**

    cogno_praxis/scheduler/service.py     ← the parser AND the spoken-form renderer
             ▲                    ▲
    scheduler/server.py     cogno_host/date_tool.py
      (MCP tool)              (host builtin)
             │                    │
        SECRETARY            every other persona

Concretely, when you add a tool that shadows a host builtin:

1. **Export the logic** from `service.py` (or your vertical's equivalent) so the host's
   builtin can import it instead of keeping a second copy. `resolve_date` exports both the
   parser and `format_date`. What it reads is in §10.1.
2. **Match the payload shape.** A model cannot tell the two apart, so they must not read
   differently. `resolve_date` returns
   `2026-07-07 (terça-feira, 7 de julho de 2026). Use the ISO date in tool calls; the written
   form when speaking to the user.` — the spoken form is not decoration: the incident behind
   it is a persona reading `2026-07-25 (Saturday)` and still voicing "sexta-feira". Render by
   index, never `strftime` (`%A` follows the *server* locale).
3. **Match the error text, and make it say what to DO.** `could not resolve` alone left the
   model rewording the same unresolvable phrase and burning a second step on the identical
   failure.
4. **Only promise what you deliver.** A description is a contract: every form it names must
   actually work, and a form that cannot work (a vague span like "semana que vem" — it names
   no single day) must be named as something *not* to call the tool with. See
   `tests/unit/test_resolve_date_contract.py`, which asserts both directions and is the
   template to copy for a new tool.

### 6.2 A footer a host READS BACK is a contract, not prose (2026-10-06, #160)

The coordination tool's `NO SUCH DISCIPLINE` footer lists the disciplines the sheet knows. A host
may read that list back, for example to ask the contact «Não encontrei X. Você quis dizer: A / B?»
with names copied from it (cogno-host's VQD-2(a)). The footer is then a contract between the two
repos, so it has ONE writer and ONE reader, both exported from `cogno_praxis.coordinator`:
`footers.unmatched_discipline_line` writes every name as a JSON string literal, and
`footers.parse_unmatched_discipline` is the only reader. A host imports the reader and never parses
the footer text itself: a host-side regex is a second copy of the format, and the format has
already changed once (the list was joined with `", "`, and a discipline whose name carries a comma
came back as names that are on no sheet). `docs/COORDINATOR.md` has the rule;
`tests/unit/test_footers.py` pins the round trip. Since 2026-10-06 the line OPENS the listing
instead of closing it, and its wording changed: the reader is position-free and reads both the new
line and the old footer, which is what a host that never parses the text itself gets for free.
Each discipline appears once, by its base name: a status note the secretary appended («… - Aula
adiada», «… - reposição do dia 22/09») is not a second discipline. A host that offers options
from the list therefore needs no dedup of its own (`docs/COORDINATOR.md`).

## 7. What stays yours

Real domain data + adapters, RBAC (which identity may reach which vertical), persona
selection, metering, the deploy topology (how/where servers run), auth between host
and server. cogno-praxis is the domain server; you bring the data and the orchestration.

The e-mail templates (`cogno_praxis.email_fields`) split the same way: the module decides which
markers exist, refuses a bad template or a bad company tag in words, and fills in code every value
the model does not write (the model writes `[conteudo]` and a FREE tag's value); storing the
templates and the tenant's company tags, the admin API, the send, the confirmation and the audit
are yours (README, «Templated e-mail fields»). A host passes the
persona a template is saved for to `validate_template(…, persona=…)` — every persona's template may
use the eight generic markers (`known_markers(persona)`: no persona has markers of its own since
R-T13, 2026-10-22) — and the tenant's tags as `custom_tags=` when a template is SAVED, adds
the names of the tags the tenant removed (`removed_tags=`) when the turn reads the stored
ones — so a template whose tag was removed is kept and its send asks — and hands the same tags to
`EmailContext.custom_tags` when it composes. A tag stored EMPTY is FREE (2026-10-22): the host
asks its executor for the value from the conversation and hands it over as
`EmailContext.free_tag_values`, with the tenant's hints (`parse_custom_tag_hints`) as
`EmailContext.custom_tag_hints`; a free tag nobody filled comes back `missing` and the send asks.
Storing the hints, offering the free tags to the executor and fencing the hint in its prompt are
yours. A tag may carry a SCOPE (R-T16): save it through
`normalise_custom_tag_scopes(raw, tags, <your catalogue of business persona ids>)`, read it back
through `parse_custom_tag_scopes`, and hand it to `validate_template(…, tag_scopes=…)` (with your
own `scope_refusal(where, name, ids)` when your panel names a persona otherwise than by its id)
and to `EmailContext.custom_tag_scopes`; offering the executor only the tags in its persona's
scope (`tags_in_scope`) is yours.

**A free tag's value may be a LIST OF RECORDS (R-T13)** — the rows a tool printed, copied by the
executor (`[{key: value}, …]`; the rule is `free_records_problems`). This is how a persona's own
data reaches an e-mail: the coordination's five former markers are free tags the tenant declares,
whose hints point at `get_professor_schedule` and `estimate_professor_pay`, and the executor
passes their rows. Two things are yours:
- **The cells' provenance.** Before you hand a list over, ask
  `record_cells_unverified(records, month=<the send's YYYY-MM>, is_literal=<yours>)`: your
  predicate says whether a cell is written in a SUCCESSFUL read of this turn (under your fold);
  the function adds the derivations it checks (`dia`, `mês` of a record's `data`, and a `data`
  carrying the year of the send's month) and returns the
  `(index, key)` of every cell that is neither. Anything back → treat the tag as missing and ask;
  never compose a cell nobody read. Log keys and counts, never a cell.
- **The subject.** Pass `in_subject=markers_cited(subject)` to `fill_email_fields`, so a list for
  a tag the subject cites comes back `missing` instead of breaking the subject.
`CoordinatorService.email_context` is gone: nothing reads a persona's data into an e-mail but the
persona, through its tools, in the turn.

**The professor a coordinator names.** The pay estimate, the swap, the answer to an invitation and the
calendar act on a whole name only, and otherwise return an error that is a question. What a host has to
know (the rules are in `docs/COORDINATOR.md`, «A write or a send needs a whole name»):

- **The answer comes back inside `professor`**: «Ana Souto Vendrim (Ana Vendrim)», or an e-mail address
  of hers in the parentheses. Pass the argument on as it came; do not look it up in a directory first.
- **Confirm with the user before that answer is used.** The question writes out the call that answers it,
  and no argument of these tools says whether the user was asked: a model can send that call by itself.
  The library bounds what it reaches (the parentheses only choose among cells that may be that
  professor's), and the rest is yours: hold the call and let it through on the user's own yes, showing
  the professor, what stands in the parentheses, the class group and the discipline. A real-model
  conversation is required before the application adopts: whether a model asks, or answers for the user,
  is not something this repository measures.
- **`confirm_swap` has two more optional arguments**, `turma` and `discipline`, for a date on which that
  professor has two classes. The discipline is matched by its whole name, as the refusal lists it.
- **Send `role` with every call.** `estimate_professor_pay` for one's own pay refuses a call without it.
- **The questions show names, and one of them e-mail addresses**, to an oversight role only: the reply
  belongs to whoever asked, not to a room.

**The calendar's registry (P5, 2026-10-22).** `preview_schedule_to_calendar` and
`send_schedule_to_calendar` take a parameter the model must never see: `identity_directory`,
`[{"label": <the identity's display name>, "email": <its address>}, …]` — your registry of
identities. The vertical reads it ONLY for an oversight role and ONLY when the professors tab has
no address for the professor named, who has to be named in full (a part of a name is refused, naming
who it could be). The label whose address is used is a whole name of that professor; a label that is
only part of it is never enough, and two labels with different addresses are refused. Four things are
yours, the same way `identity_email` is:
- **Inject it and prune it** from the schema the model sees — a recipient a model can fill is a
  way to mail a professor's schedule to whoever asks — and overwrite whatever arrived.
- **Who receives it**: which roles (the coordination, never a contact) and which identities
  (yours to filter — staff, active, with an address). An entry without an `@` or a label is
  ignored.
- **Never record it**: it travels below the arguments the executor chose, so a trace, a ledger
  or an audit row of the call must not carry it. Nothing in this package logs it.
- **Its cost**: the vertical re-reads the schedule to resolve the labels, on that path only.

An e-mail whose body carries a free tag holding a list of records also has an HTML form. Compose with `render_email_forms(subject, body, values, context,
appearance=…)` → `(subject, text, html)`: the same `values` and the SAME `EmailContext` the fill
read, and the tenant's appearance from `parse_email_appearance(<what you stored>)`.
- **Sending.** Send `html` beside `text` as `multipart/alternative`
  (`cogno_herald.send_html_email`). An empty `html` means there is none, so send `text` alone.
- **The text is the e-mail.** What the requester confirms, what you audit and what
  `email_digest` covers are `text`, never `render_email`'s body alone: for an HTML e-mail it
  carries the configured signature's lines.
- **Tables for other data.** `records_html(records, colors=record_colors([records],
  appearance))` and `records_text(records)` draw any list of records (`{key: text}`) the same
  way: one column per key, a table per `turma`, a colour per `disciplina` (on its cell and on the
  row's `data` cell). A timetable — only the dated keys, with a `data` and a `disciplina` — leads
  with Mês · Dia · Data, the two DERIVED in the HTML from the date when the records do not bring
  them (R-T18); the text never carries a derived cell, so `email_digest` is unchanged. Hand the
  records over as the read printed them: there is no need to ask the model for the weekday.
- **Storing the appearance.** Whose it is — the tenant's, or one per persona — is yours. Save it through
  `normalise_email_appearance` (answer the refusals with a 4xx and store nothing). Read it back
  through `parse_email_appearance`. The logo and the icons are the only images an e-mail loads,
  and they are the URLs the tenant gave.

## 8. The environment each server reads

A vertical run as `python -m cogno_praxis.<vertical>.server` is configured through the
environment of that process — which, over stdio, is the environment the host gives the child it
spawns. Nothing here is read by the library when a host calls `build_server(service)` with a
service of its own, except the three marked *at call time* and `COGNO_COORDINATOR_TZ`, which the
coordinator's `build_server` reads when it is given no `tz_name=`. `COGNO_COORDINATOR_SMTP` is read
only when `build_server` was given neither `sender=` nor `sender_for=`.

| variable | read by | default | what |
| --- | --- | --- | --- |
| `COGNO_SCHEDULER_DSN` | scheduler | unset = in-memory store | Postgres for appointments and the professionals catalogue |
| `COGNO_SCHEDULER_SCOPE` | scheduler | `default` | the scope of that store — the tenant |
| `COGNO_SCHEDULER_HOSTS` | scheduler | unset = the three demo professionals | the bookable professionals, as JSON `[{host_id, name, role, auto_confirm?}]`. Set — even to `[]` — it is AUTHORITATIVE: with a DSN the persisted catalogue is reconciled to it, except that an empty list never deletes the professionals already there (`event=sync_hosts_empty_refused`) |
| `COGNO_SCHEDULER_CONFIG` | scheduler | unset = the default rules | the schedule configuration as JSON (hours, lunch, weekends, the fixed `slot_duration_minutes`, and `slot_start_granularity_minutes`, default 30, the step between candidate starts when a service is booked by its own duration). Its `catalog` key is the structured services/products the agenda books by duration from; absent → the fixed-slot behaviour |
| `COGNO_SCHEDULER_COUNTRY` / `COGNO_SCHEDULER_STATE` | scheduler | unset = no holiday calendar | the location the holiday calendar is loaded for (needs the `holidays` extra) |
| `COGNO_SCHEDULER_TODAY` | scheduler | unset = the real date | a fixed ISO date, so the child agrees with the day the host anchored in the prompt |
| `COGNO_SCHEDULER_LANG` | scheduler, *at call time* | `pt` | the language a date is spoken in (`resolve_date`, the listings): `pt`, `en` or `es`, in any spelling (`es_MX`, `es-419`). Anything else is `pt` |
| `COGNO_SCHEDULER_SEED` | scheduler | unset | a JSON list of appointments to pre-load, with explicit ids — for a deterministic harness, never production |
| `COGNO_BOOKKEEPER_DSN` | bookkeeper | falls back to `COGNO_PG_DSN`; neither = in-memory | Postgres for the ledger |
| `COGNO_BOOKKEEPER_SCOPE` | bookkeeper | `default` | the scope of that store |
| `COGNO_BOOKKEEPER_TODAY` | bookkeeper | unset = the real date | a fixed ISO date |
| `COGNO_COMPANY_DSN` | companies | falls back to `COGNO_PG_DSN`; neither = in-memory | Postgres for the companies AND for the removal confirmations, which must follow the same store |
| `COGNO_COMPANY_SCOPE` | companies | `default` | the scope of that store |
| `COGNO_COORDINATOR_RULES` | coordinator | empty | the persona's rules, parsed as the coordinator's configuration (`KEY: value` lines) |
| `COGNO_COORDINATOR_GOOGLE_TOKEN` | coordinator | unset = an empty in-memory spreadsheet store | a Google OAuth access token; with it the store is the Google Sheets adapter. The host mints and refreshes it and injects it per turn |
| `COGNO_COORDINATOR_TODAY` | coordinator | unset = the real date | a fixed ISO date |
| `COGNO_COORDINATOR_SEED_FILE` | coordinator | unset = no seed | the path of a JSON file `{"tenant": …, "sheets": {<spreadsheet id>: {<tab>: [[row 1], …]}}}` whose grids go into the in-memory store — a REHEARSAL tenant's classes, never production. Applied only with no Google token, only to the spreadsheet ids the tenant's rules name, used whole or not at all, and only when `COGNO_COORDINATOR_TENANT` is the file's own `tenant` (`coordinator/seed.py`) |
| `COGNO_COORDINATOR_TENANT` | coordinator | unset = no seed is ever applied | the tenant the host runs this turn for. The child inherits the box's environment, so a seed file set on the box reaches every tenant's coordinator: this is what keeps it to the one it names. A host that does not pass it never seeds anything |
| `COGNO_COORDINATOR_TZ` | coordinator, by `build_server` unless `tz_name=` | empty = all-day events | the zone an hour travels with in the calendar export |
| `COGNO_COORDINATOR_SMTP` | coordinator, *at call time* | unset = no sender | ONE tenant's mailbox for the calendar export, as a JSON object; invalid JSON is ignored with a WARNING and the tool refuses |
| `COGNO_RENDER_CHANNEL` | `cogno_praxis.render`, *at call time* | unset = WhatsApp | which channel's bold delimiter a listing uses when the caller names none; an unrecognised name falls to plain text |
| `COGNO_PG_DSN` | bookkeeper, companies | — | the shared DSN the two fall back to |

The admin server (`python -m cogno_praxis.admin.server`) reads no variable at all: it reads the
package's own files (`docs/ADMIN.md`).

The integration tests read two more, never the library: `COGNO_TEST_PG_DSN` and the libpq
variables (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`) — see the README, «Development».

### Whose rows a call may touch

Send `identity_id` and `role` with every scheduler call that takes them. The library does not know who
is calling, so **a call that does not say it is refused**, before the store is asked. No role, a blank
one and a value that is no text are the same: nobody said. A role the vertical does not know is not
staff: it reads the bookings of its own id and changes nothing. A role is read whatever its case and
exactly as it is written otherwise: `" ADMIN "` is one the vertical does not know.

| Door | Whose rows, with a `role` | A blank id | With no `role` |
| --- | --- | --- | --- |
| `list_appointments` | a `GUEST` reads the bookings whose `guest_id` is their id, an `EMPLOYEE` the agenda whose `host_id` is, an oversight role all of them, or the part a filter (`host_id`, `guest_id`, `with_name`) names. For the others a filter is ignored | refused, unless the role is an oversight one | refused, whatever id or filter comes with it |
| `cancel_appointment`, `reschedule_appointment`, `confirm_appointment`, `complete_appointment` | the same rows, and any other is refused; a role the vertical does not know changes none | refused, unless the role is an oversight one | refused, whether or not the appointment exists |
| `purge_identity`, on both scheduler stores | takes no role: the agenda, the bookings and the catalogue entry of that id | removes nothing | call it from your own deletion of a person, never for a visitor |
| `OrderStore.list(identity_id=…)` | takes no role: the orders of that contact. `None` is no filter, the whole tenant | an empty list | the host decides who may ask |
| `InMemoryOrderReceiptStore.delete_for_identity` | takes no role: the receipts that contact sent | removes nothing | call it from your own deletion of a person |

A booking made for somebody with no id has no owner either, so only an oversight role and the
professional read it afterwards. A visitor you have no id for is a `GUEST` with a blank one: they may
book, and are refused a listing, because «No appointments found.» would be an answer nobody looked up.
Give a visitor an id of the session and they read and change what they booked in it.

A refusal is a failed tool result, and the model reads its sentence. The two that say who is asking is
missing are your wiring, not the contact's mistake: `examples/as_caller.py` is the smallest wrapper that
fills the three fields and hides them from the model.

**The library obeys the `role` it is given.** Take `role` and `identity_id` from your own session, and
strip any that arrive inside a model's tool-call arguments: a call in which the model wrote
`role="ADMIN"` is answered as an administrator's.

**Four tools that write take no role, and a host must gate them itself**: `block_schedule`,
`set_schedule_settings`, `set_auto_confirm` and `book_appointment`. Whoever holds one runs it, on any
professional's agenda. The example does not offer the first three to a visitor and refuses them by
name, and in `book_appointment` it writes the visitor's own id as `guest_id`, whatever the model wrote.
Staff book for a client, so there it writes no `guest_id`: add the client's, if your host knows it.
The reads of the roster, the catalogue, the free hours and the settings take no role either.

A persistent store of your own answers a blank id the same way: `cogno_praxis.authorship` has the two
functions the library compares with, `caller_id` and `recorded_by`.

## 9. A pure rule package has no server to connect (`league`)

`cogno_praxis.league` is not a vertical: it is a pure rule package — the token reading, code
minting and grading of a learning league — with no FastMCP server, no store, no environment and
no registered tool. None of §§1–8 apply to it. A host does not spawn it over stdio or bridge it
through cogno-mcp; it imports the functions it needs and calls them in process:

```python
from cogno_praxis.league import read_delivery, find_tokens, decide_entry
```

The split of responsibilities is the same in spirit as a vertical's, drawn in a different place:
the package owns the **domain arithmetic and parsing** — what a token means, what a delivery is
worth, what the grade is — and the host owns **everything stateful and every decision to act**. The
host holds the records (which e-mails a contact owns, which codes it has already emitted, each
balance), reads every clock and passes the time in as `now`, and decides which of these functions a
persona may reach and whether to surface any of them as its own tool. The engine modules write only
through what the host hands them (the ledger of `league.book`, a token store, a store of members, a ledger
of sends, a channel) and ask only the model it hands them, over the host's own connections; the package
keeps no record and opens no connection.
Each function treats its input as text from a stranger. Some answer a bad one with a verdict and others
refuse by raising (`LeagueKeyError` for a code, `TokenRefused` for a token, `LeagueDataError`,
`LabDataError` or `UnreadableSheet` for stored data), so the host catches those and branches on the
refusal.
The `league` package docstring is the module map. The engine modules, which run the league around
those codes, are imported by path and described, with what the host supplies to each, in
[`LEAGUE.md`](LEAGUE.md).

### 9.1 What the league engine asks of the host

- **Storage**: the protocols of `cogno_praxis.league.stores`, over the records of
  `cogno_praxis.league.records`. A method that answers `bool` is True for the one call that wrote, and
  the engine pays, sends or announces on nothing else. An outage is an exception, never an empty
  answer.
- **Channels**: `cogno_praxis.league.ports.Sender`. Answer `REFUSED` only when the message certainly did
  not arrive: anything else that failed is `UNSURE`, and nothing sends it again on its own.
- **Texts**: a package (`load_pack`), or `Texts` built from wherever the host keeps its wording. Run
  `python -m cogno_praxis.league.check <folder>` before a deploy; it ends with 0, 1 (refused) or 2 (not
  read).
- **A company's own wording**: `OwnTexts.read`. Pass what the page saves through `text_defect` first, and
  what is already stored too, before the first start. An empty one means the company has none.
- **The log**: `Events` gets a closed word and closed fields, never a text. The host writes the line.
- **Documents of questions and exams**: a store with `list_documents(owner)` and `get_original(owner, id,
  version=...)`, the words of the documents (`BankGrammar`, `ExamGrammar`), the function that names their
  owner and `refused_profiles`, every reader that stands for the people who are asked or for a whole room.
- **Answer keys**: give a turn, a search, an agent or an attachment an `AnswerKeySeal`, never the store
  itself. Only the loader of the exams and the page of whoever manages them read it. Name in `passes` the
  writes that go through, and no read. Where people and agents share a route, pass
  `when=a_model_is_reading` and open `read_by_a_model()` around the agent's call. Refuse to publish an answer
  key to the people who are asked where a document is written.

### 9.2 Codes, the course path and the deadline

- **Storage**: `cogno_praxis.league.tokens.TokenStore`. The event key is unique per company, `issue` returns
  the row that is already there, and the number is unique per company. `issue`, the limit of extras and
  `take_question_place` are decided under one lock, or two calls at once pass both. Run `validate_token`
  before writing and `check_reissue` on what was there. `by_number` finds a row by a number anybody may have
  seen: compare the code that was brought with `opening_code_of(row)`, all of it, before you honour it.
- **A code is a credential.** The modules return it and never send it. A code with a hero is for that member's
  private chat only; `room_text` refuses one in a room. Do not log a code or its number.
- **The path**: `course_path` reads the `path` block, `PathWords` the words your members use. Give it `scope`
  and `events` where you load the configuration: `path_reserved` says that a reserved word among the courses
  switched the path off. Pass `next_step` the member's hero: a contact may have had another.
- **The deadline**: `term_config` takes your numbers. Catch `TermUnreadable` where one member is read among
  many, report it and go on to the next. Give no code while `is_out(term)` is true.
- **Opening for a class**: `open_class`. After `OpeningPartial` run it again; the levels already open come back
  with the same codes.

### 9.3 Sponsors, the public file and titles

`league.sponsor_codes` needs the seven methods of `MembersStore` it calls. `use_sponsor_code` must spend a
code with ONE conditional write: two people who redeem it together may not both have it. Show the person one
refusal, whatever the reason was.

`league.registry_file` takes the rows you read and the key you derived from a secret of your own, one to a
company. Publish only while `registry_enabled` says so. Ask `read_chain_verdict` and `effective_title` in every
place that needs to know who is a hero, so that the file, a check and a room agree.

`league.titles` has no numbers: write a `PromotionDefaults`. Ask `debt_blocks_title` when a member requests a title AND
again before you grant it, with a door that reads the debt then. `None` for the door is a company without an economy;
a door that could not read answers `None`, and that blocks. Judge with `promotion.promotion_verdict` before `issue_title`,
which asks nothing.

### 9.4 The gallery of a room

Implement `league.gallery.GallerySender` over your channels: `image_to_room`, `animation_to_room` (it reads the
company's own file and picks the format the channel plays) and `to_room`. Answer `REFUSED` only when you know
the message did not arrive: a lost answer is `UNSURE`, and nothing is sent after it.
Call `send_gallery_item` once at a time for a group, after what the room was waiting for has been delivered. It
takes the configuration and the limits of ONE company and sends to the group it is handed. Read the `GallerySend`
it returns: `reason` says why nothing went, and `booked=False` that a send will count towards no limit.
Leave `failed_counts` as it is, on. Turned off, a send that did not arrive counts for nothing, so a channel that
is down is tried at every call, with no limit.

`league.animation.convert_gif` takes a processor for a while: run it off the event loop. It needs
`pip install "cogno-praxis[images]"`. Keep the files in a folder of the company, by the names `shas()` gives, and ask
`is_sha256` before a name reaches a path. The library opens no address of an item: if you do, look at where it leads.

### 9.5 The stores in memory

`league.memory` has a store for each protocol of `league.stores`. Run your tests over them, and run the same checks
over your own stores: what one refuses, the other should. Build the members and the waits over ONE `InMemoryPeople`,
and `register` a person before a claim, as your sign-up does. `people.register` is awaited, and it is what an entry
takes as `EntryPorts.register`. The queue takes the batches it goes with.

`validate_member`, `validate_loan`, `validate_room` and the others are the rules of a row. Call the one of the
record before you write it, and `plain_sheet` for the document of an exam: what it answers is what the next read has
to give.

They are for one process and one event loop. Nothing is kept when it ends, so do not serve people from them.

### 9.6 An entry

Find the certificate with `league.private_chat.entry_certificate`, in a room and in private. `None` with two heroes
in one message is on purpose: a number keeps the hero it enters with.

In a room call `league.enrollment.receive_certificate` and react; the reply goes out later, from the queue. It never
has the code. In private call `league.private_chat.entry_package` and send `package.text` to that contact. `None` is
an ordinary message. For a touch or a request, give it no certificate.

`EntryPorts.register(scope, contact, name)` makes the person known to you and leaves alone one you already know. It
is called before `MembersStore.claim`, which has to write only when neither the hero nor the contact is taken, in
one step: that is what keeps one hero to one number. The name on the record of a member is the one YOU know them by.
Build `TermPort` and the exams with the `scope` of the call, because another one is refused.

Every word and number is yours: `SiteLabels`, the defaults and the limits of `sponsor_code_config`, and the phrase
of `is_touch`, which has to be the one `private_link` writes. `sponsor_on` and `SponsorCodeConfig.enabled` count
only when they are `True`.

`PrivatePorts.exams` takes anything with `scope`, `exams` and `invitation`: a `league.path_chat.PathChat` is one.

**Whoever reads that they are on the list is on it.** `WaitingListStore.enroll` keeps a wait that is open and of the
title that is asked for, with its place, and writes the new one over any other: somebody who was told, went in or left,
and somebody who went up a title since. It is one statement. What was in the replaced wait goes, so
`occupancy` counts that place as free. `league.rooms.room_line` raises `not_on_the_list` over a store that answers any
other wait.

`mark_told` and `mark_joined` write on the wait of the title they are given and on no other. A message takes a while,
and whoever went up meanwhile and asked again is on another list by then: a store that ignores `title` takes them off
it, and no room is told to them.

### 9.7 A delivery

Call `league.delivery.handle` with each message of a room, or of a private chat (`PRIVATE_ROOM`), one message of a
person at a time, and send `reply.text` back; `None` is «not the league's». You give it the store of the tokens, the
questions, the members, the channel, and one `QuestionState` for each person of each company. `take` must read AND
delete in one step (a `GETDEL`): it is what makes one answer of two. Honour the `ttl_s` of `save` as it comes: a second
question is kept past its own time, so that it comes back as a second one, and the `ate` of the document says when it
ended. That something is stored does not say that a question is open.

A pasted answer credits the question first and the work after it. Whatever fails in between is asked again, with the
question and the work still to credit. With an economy, a member who has something to repay and whose loan terms cannot
be read has no credit booked: `booking_failed` says so, and `EconomyTick` books them once it has written the terms
again.

Every number is yours: the shares of a question, its times and the quota (`DeliveryDefaults`), the badges
(`BadgeNumbers`), and the two words of `ItemWords`, which are stored with a question and never change.

`reply.private` is what became of the private message of this turn: the explanation, or the price of a course that
was not bought. `UNSURE` is «it may have arrived». The library never sends it again, and neither should you without
asking.

Two options accept what is refused, and only the literal `True` arms them. `unknown_owner`: in a room, the code of a
hero when nobody can tell who pastes it. `openings_of_others`: the personal opening of another member.

A store that is down answers `delivery.try_again`; make it raise, never answer «nothing». In a private chat a letter
may be ordinary talk, so there a `QuestionState` that is down gives the message back to you.

Answer a certificate pasted in private with `league.awards.check_certificate` and `title_line`, the line of the
holder's title: it is what allows their debt to be read, so give it in private only.

### 9.8 An exam

For each message of a private chat, build `league.exam_chat.ExamPorts`, pass it through `bind_exams` and call
`handle`. `None` is «not the exam's»: go on with the turn. Call it before your other readers, because while a
question is open what the member writes is its answer. When a delivery also waits for a letter, ask `leaves_letter`
first. Give the delivery of the same turn the path that `bind_exams` answers (`ports.chat`), and a certificate that
opens a course offers its exam under the code.

You say what a message means. `command(text)` is an `ExamCommand` only when the WHOLE message is one, and
`letter(text, spoken)` the option it chooses. `code_prefixes` are the codes only you know.

`arrival` is when your gateway received the message, with its zone. Pass `None` when you do not know: the answer
then has no tolerance.

`MembersStore.save_exam` writes over the revision it is given or answers `None`. That is what makes one answer of
two and spends an attempt once. A message that finds another one written first is decided again,
`ExamPorts.write_attempts` times in all, and after the last one the member is asked to send it once more. The library
keeps the instants of a record in UTC: convert them where you show a day.

`league.grader.Grader` reads the open answers. `compose_for(scope)` gives the function that writes the prompt: it is
handed the criteria, so it is yours to keep them out of a log. Put the `fenced` block in the prompt once and as it
is. `fence` puts a text between two different lines and takes out of it whatever looks like one of them. `on_usage`
hears of every call, and a count nobody gave is `None`. Decide whether the company may spend before you call
`handle`; `Who.bill_to` reaches `backend_for` and `on_usage` as you gave it.

A reading is the WHOLE reply of the model: one JSON object, alone or alone in one code block. A model that says
anything around it has read nothing, because the JSON in its sentence may be one the member wrote. Do not cut the reply
down to the JSON in `strip_reasoning`: take out what the model thought, and leave what it said.

An attempt nobody could read is read again when the member asks, `ExamPorts.max_readings` times in all. After the last
one your `events` hears `exam_given_up`, once, and it is for a person: the answers are in the record, and writing its
`unread` back to 0 has it read again.

A book that is down does not say «they owe nothing»: a pass is kept, and opens the next course when the member asks
again.

### 9.9 A sponsor and a title

You read the commands: `command` takes the message and answers a `SponsorCommand` or a `PromotionCommand`, or
`None`. Call `league.sponsorship.reply` first and, when it answers `None`, `league.promotion_chat.reply`. `None`
from both is an ordinary message. Send the answer to that contact and to nobody else.

The team opens a request with `league.promotion_chat.request_promotion(origin=ORIGIN_TEAM, hero=…)`, and has to give
it `door=debt_door(ports.sponsor, config, now=now)`. A member's own comes by `contact`, never by a hero that was
typed.

What `debt_door` calls a debt is something still to repay after the day it was due, so a loan that is in time keeps
nobody from a title. `reply` always asks with that door; only `request_promotion` takes one of your own.

A company whose `economy.enabled` is `True` needs `SponsorPorts.economy`. Without it no debt can be read, and nobody
in that company goes up. `PromotionPorts(unreadable_debt_blocks=False)` lets them pass, and never a debt that is
known.

`SendLedger.reserve` has to refuse a second line of the same `kind` and `ref`: it is what keeps the code of a hero
and the notice of a request to one message. `MembersStore.decide_request` has to say `True` to one call only: that
one gives the code of the title. The two rewards are asked of `TokenStore.issue` again each time a sponsor repeats the
answer, under the same event key, so `issue` has to answer the token it already has for a key. A message whose answer
was lost is not sent again, unless `SponsorPorts.repeat_unsure` is `True`.

Codes that a pause or a limit held go out with `resend_hero_codes`, from whatever you run periodically over a
company: `functools.partial` of it is what `after_release` of the waiting list takes. The key that
`SponsorPorts.seal_key` gives is the one the registry file is built with; with another, no seal is right.

### 9.10 The economy in conversation, and the two periodic runs

Read the commands yourself and give `league.economy_chat.reply` a `command` that turns a message into an
`EconomyCommand`. `None` is an ordinary turn, and also what comes back when the book, a loan or a protégé cannot be
read: the `economy_failed` event tells the two apart. `EconomyPort.hero_lock` must be one lock per company and hero
across every process, because the conversation and the periodic run both book the credits of the same member. No
function of the library takes a second hero's lock with one in hand.

Build one `EconomyTick` and one `DeadlineTick`, and call `run(scope)` for each company, as often as you like.
Never run two of the same one for a company at once. `EconomyTick.run` raises when a store is down: catch it for each
company. `DeadlineTick.run` never raises, and answers how it ended: `TickEnd.BUSY` is a run that found another one at
work on that company and stopped. It has no claim on the company to look at, only the messages the other one booked, so
it is a net and not a permission.

**The limit of the day holds when the runs of a company go one after another.** `EconomyTick`, `DeadlineTick` and
`waiting_list` (9.11) each count the sends of the day, and only then send. Nothing stops them from running together,
and then each may count the same: with `limits.spacing_s` at 0, three at once may send three times `limits.per_day`.
With a `spacing_s` longer than the pauses of `waiting_list` each of them sends one and stops, so the day may end one
message over for each of the others. To have none over, call the three one after another, from one job. The code of a
hero that a conversation sends meanwhile is counted in the same way, and may be one more.

- `EconomyTick` sends nothing until `send=True`; until then `TickSummary.notices` says how many it would tell.
  `held` is how many members the book could not speak for, and they stay out until a person puts their loan right.
- `economy.due` is filled with what THIS run took, `"0"` when an earlier run of the day took it: word it so that
  both are true.
- `DeadlineTick` wants three numbers of yours: `last_hour`, `retry_days` and `grace_s`, the longest a send may take.
- `repeat_unsure=True` takes a lost answer for a refusal, so the member may read the message twice.
- `SendLedger.reserve` is what makes one message of two runs. Make it one statement.

### 9.11 The queue, the waiting list, the welcome and the reception

`cogno_praxis.league.workers` has four that you call on a timer: `room_batch` every few seconds, `day_welcome` and
`reception` every minute, `waiting_list` every few minutes (`release_due`) and a few times an hour (`tell_owners`).
Each takes the ports, its texts, a clock with the zone of the company, and its rules. No rule has a default.

Run ONE of each for a company. Two of `room_batch` or `day_welcome` send each message once; `waiting_list` and
`reception` count before they send, so two may each count the same.

**A claim opens the batch.** `QueueStore.claim_batch` has to leave a batch that `BatchesStore.sending` answers, in the
same transaction, with no try made and no next one. The worker saves it next, and a process that stops between the two
leaves people nobody else takes from the queue: `sending` is how the workers find them again. `league.memory` does it,
and the docstring of the port is the rule.

`day_welcome` does not greet the people of such a batch: it closes it and asks the team to look at the room, with the
text `team.welcome_unsure`. They do NOT go back on the queue, because a process that is only slow looks the same as one
that stopped, and the room would read two greetings.

**Writing first.** `pace.PaceRules` is the limit on people who did not write to you: `per_day` for the company,
`pause_s` between two, `gap_parts` for the wait between two rounds. `reception` and `packages` count the same lines
of the ledger, so give both the same rules, and keep one `SendPace` for each process. A line that cannot be read, or
a storage that raises, sends nothing: never answer an empty list for «I could not read». Somebody who never wrote in
private gets one message, ever, whatever the group and the day. If you erase a person's lines from the ledger they
are new again.

- `directory.find(scope, channel, address)` is your list of contacts. `Known.team` is True unless you say it is not.
- `forms(channel, address)` is every way your storage may have written one address; the first one is the address
  itself.
- `wrote_before(scope, channel, address)` is True only when that person has written to you in private.
- `compose(scope, channel, contact, data, now)` writes a package: the text of `league.private_chat.entry_package`
  with no certificate is one. `None` is nobody's, and nothing is sent.
- `register` and `muted` of the welcome, `after_release` of the waiting list and `gallery` of the replies are yours.

**A message whose answer was lost** is not sent again to a room, nor to who joined it. The team reads
`team.batch_unsure`, or `team.welcome_unsure`, and looks at the room. Answer `REFUSED` only when the channel said no: a
refusal is tried again.

**Nobody on a waiting list is lost to a channel that was down.** `waiting_list` tries a person `max_refusals` times
about one room, refused or without an answer. After a lost answer they may have the link, so the send is one of the
day's, their place counts as taken, whoever was not tried yet goes first, and somebody may read the message twice.
`grace_s` is longer than any send takes: after it, a booking with nothing else is a send that was cut short. When the
tries are over, `tell_owners` tells the team how many people may not know that the room is open, with the text
`team.waiting_unsure` (`n`, `title`), in `hours` and no closer than `team_gap`. That notice, and the one about a room
that has enough people, are made again after the same time until one surely arrives.

A refusal spends the tries too, and `team.waiting_unsure` does not count who was only refused: the channel said that
they do not know, and nobody tells the team. So a channel that answers `REFUSED` while it is down loses people in
silence. When it is down, raise or answer `UNSURE`.

**A welcome that could not be put together** was read by nobody: when `muted` raises it is tried again in the same
hour, and with no try left its people go back on the queue.

Two options are weaker, and only the literal `True` arms them. `repeat_unsure` (`waiting_list`, `room_batch`) takes a
lost answer for a refusal: in `room_batch` it sends again what may have arrived, and in `waiting_list` such a send
costs nothing of the day, holds no place, and the team is not told of it. `repeat_first` (`reception`, `packages`) writes again to somebody who never answered,
for another group and on another day.

### 9.12 Before you adopt it over what you already have

The engine refuses what a looser implementation lets through, and somebody may count on it. Count these in each
company's rows and documents first, and decide what to do with each one that is there:

1. **Texts**: the wordings a company saved that `text_defect` refuses, because the package's goes out in their
   place; and the lines of `SENT_ROOM_NOTICE` whose `ref` does not name the person and the room, because whoever
   was told under another reference is told again.
2. **Questions and exams**: the documents whose title is almost a mark (a typing error, no colon, or another case
   or accent in a bank's), which are not read and which an `AnswerKeySeal` does not hide either; the answer lines
   with something after the letter, because only a letter alone is an answer («B», «B.» or «B)»); and the courses
   with a reserved word, whose document is refused. Count those answer lines, in banks and in exams, before you
   leave `QuestionLines.text_after_answer` out: a bank skips such a question, and an exam with one of them is
   refused whole. `True` reads the letter and drops the rest, and «B or C» is then B.
3. **The path, the entry and the deadline**: in `path.courses` and in `entry.discipline`, a reserved word or an id
   that `is_course` refuses for its shape (a hyphen, a capital). The first switches the path off and the second
   gives no entry code. And the stored days that cannot be read, which raise.
4. **Sponsors and titles**: a `member_opens` that is not a boolean, which is a no; and the invitations stored with
   a time and no zone, or with a `Z` on Python 3.10, which have expired.
5. **The gallery**: the items `read_gallery` leaves out, which stop being sent, and a block stored under another
   key, which is a gallery that is off.
6. **The ledger of sends**: a refused send that keeps the `ref` of the message it tried (`ok` false, of the kinds
   `SENT_HERO_CODE`, `SENT_TITLE_NOTICE` and `SENT_TEAM_NOTICE`), because that `ref` is a booking here and the
   message is never tried again. Rename it to `<ref>|refused` in one pass, with everything that sends stopped. An
   older version that reads the new lines does not know them, so going back may tell some people again.
7. **Exams**: a record stored as `null`, or closed without a score, which cannot be read; and every page that shows
   an instant of a record, because they are written in UTC now.
8. **Members and loans**: a contact with two heroes, a sponsor code that two people have and a loan with no
   `due_on`. The checks of `league.memory` refuse them, and no credit repays a loan without its day.
9. **Who delivers in a room** with no e-mail and no registration: their code is refused unless `unknown_owner` is
   `True`.
10. **The switches**: `enabled` of a welcome, `promotion.member_opens` and `sponsor_on` count only when they are the
    boolean, and an hour that is not a whole number from 0 to 23 is a welcome that is off.
11. **The waiting list**: this one is an order, and not a count. Change the adapter of `WaitingListStore` BEFORE the
    engine goes in: `enroll` as 9.6 says, and `mark_told` and `mark_joined` by the title of the wait. Over an `enroll`
    that keeps the first wait of a person for ever, the private answer raises `not_on_the_list` for whoever was told,
    went in or went up a title. Nothing is sent and nobody is lost, but that person reads no answer, and no code, until
    the adapter changes.

## 10. Rules a host imports beside a vertical

Some of what a host needs is a rule and not a tool: it takes values, answers values, and no model
reaches it. These are imported in process, as `league` is. What the host passes in is what the
library does not know.

| Rule | What the host passes in |
|---|---|
| `scheduler.catalog.service_id_by_said(sid, items, said, names_written_in=…)`: the catalog id of the ONE service the contact named, when the `service_id` an executor passed resolves nothing | the contact's own words, and its reader of names in a text: `names_written_in(text, names)` answers the members of `names` written in `text` |
| `scheduler.date_mentions(text, today)`: every date a sentence names; `scheduler.same_person`, `scheduler.host_id_for_name`: whether two written names are one (§10.1) | the contact's own words and the day it is for them; the directory of professionals |
| `money.value_of(number, lone_comma=…)`: the value of one written number; `money.money_brl(value)`: an amount as a person reads it, `R$ 1.250,00` ([`docs/BOOKKEEPER.md`](BOOKKEEPER.md)) | what a comma alone means in its texts: `"decimal"` or `"thousands"` |
| `seller.orders`, `seller.receipts`, `seller.receipt_store`, `seller.item_images` ([`docs/SELLER.md`](SELLER.md)) | the persistent adapters, the cipher, and the three sentences about a receipt (`ReceiptPhrases`) |
| `email_templates`, `email_preview` ([`docs/EMAIL_TEMPLATES.md`](EMAIL_TEMPLATES.md)) | the stored column and the settings, the persona the template is of, its registry of personas, and its sentences (`TemplateTexts`, `PreviewTexts`) |

`service_id_by_said` runs in two places: when the booking is PROPOSED, so the id is already in the
held call and a bare "yes" books it; and before a booking tool runs, for the calls nobody held.

### 10.1 A date and a name, as a person writes them

**One table of months and weekdays**, `cogno_praxis.calendar_words`, which is the one of
`cogno_homeo.vocabulary.dates`: their names in Portuguese, English and Spanish, as they are read (`MONTHS`,
`MONTHS_AFTER_DE`, `WEEKDAYS`, without accent or case) and as they are written (`MONTH_NAMES`,
`WEEKDAY_NAMES`). The scheduler and the coordinator take their names from it.
`email_fields` imports nothing of the package, so it keeps a copy of the Portuguese ones, and
`tests/unit/test_calendar_words.py` compares the two. That file fails on any other table of full names, and
says which literals of the package are not one, and why; a list of short weekdays («seg», «mon») is not
looked for. `language(value)` is the language of any spelling of its code (`es_MX`, `es-419`), and `pt`
when it knows none.

`SchedulerService.resolve_date` reads the one date of an expression. `date_mentions(text, today)` reads
every date of a sentence, and «dia 10» alone as the next 10th. In the three languages, both read:

| Written | Read as |
|---|---|
| «15 de abr», «dia 15 de enero», «enero 15», «15 abr. 2028», «15 de enero del 2028» | that day of that month. With no year, the next one |
| «15 de out» | October. «ago», «set», «out» and «dez» are everyday words, so they are months only after «de» or «del»: «dia 10 dez pessoas» is the 10th |
| «3 de julio» | July. Without «de» it may be a person called Júlio, and no month is read |
| «15 o 16 de enero», «15 e 16 de abril», «mañana o pasado» | both days for `date_mentions`; `resolve_date` refuses, because they are no single day |
| «hoy», «mañana», «pasado mañana», «el lunes» | the day, each as a whole word |
| «a las 9 de la mañana», «¿mañana o tarde?», «el turno mañana» | no day: it is the morning, or may be |
| «segunda 16», «sexta, 20», «Monday the 16th at 10», «el lunes 16» | the day with that number, when it falls on that weekday today or in the next 30 days. If not, no day. An hour or a count is no such number: «segunda 10h», «segunda 4 pessoas» and «segunda 4 pessoas 20h» are the next Monday |
| «sexta 20 às 10h», «Friday 20 works», «sexta 3 no máximo» | the 20th or the 3rd, when that is the next Friday. If not, no day: a number alone may be an hour or a count, unless its line ends there or one of `, ; . ! ? )` comes next. «Friday 20th at 10», «sexta, dia 20 às 10h» and «sexta 20, às 10h» are the 20th |
| «Friday 9 in the morning», «sexta 9 30», «sexta 2 adultos 1 criança», «sexta 2 cortes 10h», «Friday the 3rd floor» | no day: the number may be the day or not |
| «los lunes», «el lunes pasado», «después del lunes», «el viernes de la próxima semana» | no day: it is not simply the next one |
| «sexta passada», «na outra terça», «primeira segunda de abril», «minha segunda consulta», «todas as segundas» | no day either. «quarta-feira consulta» is a Wednesday |
| «semana que vem, na terça», «terça semana que vem», «esta semana, quinta» | the next one, when it is of that week whether a week begins on Sunday or on Monday. If not, no day: said on a Monday, the first was the day after |
| «segunda, 16 de março», «sexta dia 20» | the 16th, the 20th: a weekday right beside a date that falls on it is that date |
| «quarta ou 15/04», «segunda, 17 de março», «quinta, 8-10» | two days: another word stands between them, the date falls on another weekday, or its digits may be the hours of that weekday |
| «15 de abril às 9.10», «15 de abril 10:00», «April 15 9-10 am» | 15 April: the rest is its hour |
| «lunes o martes 10 am», «el viernes 3 de la tarde» | the weekday: the number is its hour |
| «15 de abril, 2027», «15 de abr/2027», «15 de abril, 2050 reais» | the year from 2020 to 2099, unless it counts something: money, people, hours and, from 2040 on, whatever a plural names («2050 convidados») |
| «15 de abril de 2027,15 pessoas», «15/04 de 2027», «15 de abril do ano que vem» | that day of that year |
| «15 de abril, 2027 convidados», «15/04, 2027», «15 de abril de 27» | no date: two years are possible |
| «1º de abril», «7th April», «vinte e quatro de novembro», «terça, dia 14 do mês que vem», «third Friday in July», «every Friday», «dia 3 de dez pessoas» | no date: the text names a day that these rules cannot tell |
| «sexta, 17/04 ou 18», «segunda 16 a 20», «lunes 16, 17 y 18», «sexta 20/03, sexta 27 à tarde» | no date: the number is one more day, with no month of its own. An hour or a count is none: «sexta, 17/04 às 10 ou 11, 4 pessoas» is the 17th |

`resolve_date` is for one expression. It refuses a text in which two days are read («5 de abr o el lunes», «hoje não
dá, marca sexta»); `date_mentions` returns both. A day that cannot be told, as in the last three rows and in «sexta 9
30», leaves the whole text unread: with «quarta, 1º de abril» both refuse, because the next Wednesday alone would be
another day.

A short weekday («seg», «mon», «lun») is not read. The rule behind the table: a date that is not read is a
question to the person, and a date read wrong is a booking on another day. The description of
`resolve_date` that a model reads (`RESOLVE_DATE_DESCRIPTION`) names the Portuguese forms only.

**Known limits.** The two functions are not complete. The table above is what they read, and what they do not read
with certainty they refuse. The forms below are the known exceptions: a day comes back, and it is not the one that
was said, or not the only one. They were found with generated sentences, so there may be others. When a text may hold
one of them, ask the person.

| Written | Read as | Said |
|---|---|---|
| «quarta da semana passada», «last week on Friday», «this past Friday», «el pasado sábado», «sexta anterior», «a segunda-feira que passou» | the next one of that weekday | one that is over. «sexta passada», «last Friday» and «el lunes pasado» are no day |
| «ano que vem, 7 de maio», «next year, July 27», «ano passado, 15 de abril» | the next one | that day of another year. After the date the words are read: «7 de maio do ano que vem» |
| «15/04 ou 16», «15/04, 16 e 17», «1 de abril o 2», «April 15 to 20», «sexta ou 21», «sexta 4, 11 e 18 corte», «amanhã ou depois», «de hoy hasta mañana» | the first day alone | two days or more. Beside a weekday or an hour, «sexta, 17/04 ou 18» is refused, unless a word that these rules do not know comes next |
| «15 ou 16/04», «15, 16 de abril» | the last day alone | two days. «15 ou 16 de abril» has both |
| «antes de sexta», «after Friday», «não posso sexta», «any day except Friday», «a week from Friday» | the next Friday | a limit, a refusal, or another Friday |
| «2 Oct 2027 convidados», «April 15, 2027 guests» | that day of 2027 | 2027 guests. Right after a date, four digits from last year to two years ahead are its year |
| «2 Oct, 2019 clases», «abril 15. 2031 vendas» | the next one | that day of 2019 or of 2031. After a comma or a dot, a year further away is taken for a count |
| «segunda (16)», «segunda 16: corte», «segunda 16/17», «segunda, dias 16 e 23», «20 ou 21, sexta» | the next one of that weekday | the one with that number |
| «domingo 1/2 hora», «Sunday 10-1», «Sunday 2.5 hours», «Tuesday 3:30-6:30» | 1 February, 10 January, 2 May, 30 June, when that day is of that weekday. If not, two days | the next one of that weekday. Two numbers with a slash, a dash or a dot between them are read as a day and a month |
| «quarta aula 6/7», «quinta parcela 4/7» | 6 July, 4 July | lesson 6 of 7 on a Wednesday, or the fourth lesson on 6 July. Before «aula» or «parcela» a weekday is read as an ordinal |
| «dia 15 e 16», «dia 15 do mês passado» | `date_mentions`: the next 15th. `resolve_date` refuses | two days, and a day that is over |
| «daqui a duas semanas, dia 25» | `resolve_date`: the day in two weeks. `date_mentions`: the 25th | the 25th |
| «a segunda opção», «la segunda vez» | `resolve_date`: Monday. `date_mentions`: no day | the second one |
| «la segunda opción», «a quinta turma», «a segunda reunião» | the next one of that weekday | the second or the fifth one, or that weekday. Only before some words is it no weekday: «consulta», «sessão», «aula», «semana» |

`same_person(a, b)` and `host_id_for_name(directory, name)` compare whole names without accent or case:
«João da Silva» is «Joao da Silva», and «Ana» is still not «Ana Beatriz». Two professionals whose names
differ only by an accent resolve to neither, as two with one name always did.
