# The admin package (`cogno_praxis.admin`) — what NEO reads, and how a change waits for a decision

NEO is an administrator persona. It talks only to the platform administrator, analyses the
business verticals of this package, and improves their skills — the prompt slots, the texts of
their tools, and the tools themselves — by REQUESTING changes from the host's bridge, which opens
the pull requests. This vertical is the part of NEO that belongs
here:

- the two READ-ONLY tools NEO reads the verticals with (`server.py`, over `service.py`);
- NEO's persona (`prompts/`);
- two pure rule modules: the size of a proposed change (`impact.py`: does it correct or add,
  what does it touch, how big is it) and its three-layer summary (`summary.py`).

Beside it, and not reachable from its server, the package owns the machinery by which an
administrative change WAITS FOR A DECISION: the record and its one lifecycle, the keyword a large
decision needs, the hash chain that seals every move, and the one door from a decision to the
record. A host calls it in process; no tool offers it to a model. See
[Administrative changes awaiting a decision](#administrative-changes-awaiting-a-decision).

Running a change, opening its pull request, merging it and applying it are not here. Neither is the
orchestration of NEO's turns: they are the host's, whatever it decides about where they live.

## The two tools

Both are annotated `readOnlyHint=True` and neither declares `destructiveHint`. The EGO's read-only
mask never hides them and no confirmation gate holds them (`docs/HOST_INTEGRATION.md` §5).
Neither writes, opens a connection, reads a database or reads the environment.
`tests/unit/test_admin_server.py` checks this on the registered annotations, on the vertical's
reading of itself, and on its source (no I/O import, no sibling vertical, no write call).

| tool | answers (JSON) |
|---|---|
| `list_verticals()` | every vertical of the package: `id`; `is_self` (true only for `admin`); `has_server`; `has_entry_point` (a `python -m` entry); `has_prompts` and `prompt_slots`; and every tool with its `annotations`, plus `read_only` (`readOnlyHint=true`) and `destructive` (`destructiveHint=true`, what the host holds for confirmation) |
| `get_vertical_config(vertical)` | ONE vertical: the full text of each prompt slot as written in the package, with the host's placeholders left literal, and its tool surface: each tool's `name`, `description`, `input_schema` and `annotations` |

An id that is not a vertical, such as a typo, a path or a directory that is not a vertical, is
refused in words: `ERROR: Unknown vertical 'x'. Known verticals: admin, bookkeeper, …`. The id must
match exactly, so nothing outside the package can be named.

### What counts as a vertical

A vertical is a sub-package of `cogno_praxis` (a directory with `__init__.py`) that ships a
`server.py`, or a `prompts/` directory with at least one `.txt`. The list is read from the disk on
every call and is never hand-written. Today that is `admin`, `bookkeeper`, `closer`, `companies`,
`coordinator`, `interviewer` and `scheduler`. `closer` and `interviewer` ship prompts and no
server, and `companies` ships only a `scope.txt`. `admin` lists itself, flagged `is_self`.

`prompt_slots` lists every `prompts/*.txt`: the four slots a host loads (`system`, `scope`, `limits`,
`voice`), then any other. `scheduler` and `coordinator` have a fifth, `system_compact`, the second
wording of their `system` ([HOST_INTEGRATION.md](HOST_INTEGRATION.md), section 3): both texts are
shown, because both ship. Which one a host loads is the host's setting, and this reading does not
know it.

### Why the tool surface is read from the source, not from a built server

Building a vertical's FastMCP object means importing its `server.py`, and the import is where a
module can have side effects:
- `coordinator/server.py` builds a module-level `mcp` from its environment on import;
- a server that opened its store there would connect to whatever the environment of the host process
  points at.

The verticals that persist (`bookkeeper`, `companies`, `scheduler`) have no module-level `mcp` for
that reason: they build their server only when run. A reader that depended on every module keeping
that rule would be one module away from breaking it.

So every vertical, `admin` included, is read with `ast`, and nothing is imported:
- a tool is a function decorated `@<x>.tool(...)` (or `@<x>.tool`), in source order;
- its name is `name=` when given, else the function's name;
- its description is `description=` when given, else the docstring, cleaned. A `description=`
  may be string literals, `+`, or names bound to them, followed into other `cogno_praxis` modules
  through `from … import`. One that cannot be resolved this way (an f-string, a call) is `null`,
  with `description_resolved: false`. It is never guessed;
- its annotations are the literal keywords of `ToolAnnotations(...)`;
- its input schema is what the signature says: the parameter names, the required ones (no
  default), the literal defaults, the annotation as written, and the JSON `type` of the four
  scalar annotations (`str`, `int`, `float`, `bool`);
- an argument that carries its own text, `Annotated[X, Field(description=…)]`, is read as `X` with
  that text as its `description`, resolved like a tool's. One that cannot be resolved is left out:
  the row then says what a bare `X` says.

**The reading is compared with the real registration.** `tests/unit/test_admin_service.py` builds
every vertical whose server can be built in-process (all five today) and compares its
`list_tools()` with the static reading. It checks the names in order, the annotations, the
descriptions, the parameter names, the required set, the defaults, the scalar types and each
argument's own text. A reader that missed a decorator or a keyword fails there. FastMCP's own schema
is richer for composite annotations (`Optional[...]`, lists), and the static one does not claim to be.

A `server.py` that does not parse is reported with a `read_error`, never as a vertical with no
tools.

**"Nothing is imported" is tested where it could fail.**
- A planted server that imports cleanly writes a file when it is executed, and a control shows
  that it does. The reader leaves no file.
- A fresh subprocess reads every real vertical, then reports the `cogno_praxis` modules in its
  `sys.modules`: no sibling vertical, and no `server` but the admin one. A control makes the same
  probe import the scheduler's server and sees it.
- `test_admin_server.py` also reads the vertical's own source and fails on anything that does
  more than read: a write, `Path.open`, a thread, process, event loop or executor, an async
  subprocess, `exec`/`__import__`/`importlib`, the environment, a call on import, or an import
  of a sibling. It has one planted case per item and a control that only reads.

## NEO's persona (`prompts/`)

Four slots, in English like the other capability verticals' prompts (`scheduler`, `bookkeeper`,
`coordinator`, `companies`). They carry no placeholder: NEO is not a tenant's persona, and none of
the tenant or identity placeholders the host fills (`docs/HOST_INTEGRATION.md` §3) applies.

**Prompt v2 (2026-11-02).** NEO is proactive: when the administrator asks for a change, or when a
read shows a problem, it reads the vertical, proposes the change quoting the current text, and
REQUESTS it. Four tools are named: the two reads above, and the host's two door-1 tools,
`request_change(text, kind)` and `change_status(request_id)` (the host's `neo_changes`; this package
names them and does not ship them). The executor's prompt opens with «## About you», facts only:
what NEO is, its three doors, how a request travels, what it reads of itself and what it does not.

**State summary (2026-11-18).** For a state summary — how the system is, what happened today, how
today went — NEO makes one `neo_system_summary` read, composed and already summed in operation
words, instead of the eight separate reads; a detail read (a `panel_read` view, `neo_token_costs`,
`neo_tenant_logs`) is for when the administrator asks about ONE aspect, and `neo_tenant_logs` is
the platform's audit trail (who did what), not an error log. A part the summary marks as not read
is reported as not read. The voice quotes exactly only for a change request; in a summary it uses
the summary's own operation words and no internal field, class, net or digest name. The scope
allows the platform's OPERATION — a vague question about it, «bring what you can», asking for NEO —
and blocks the business's own matters (its sales, its customers, its finances), which are the
business personas' work. The judge accepts a summary with its total in view, and reads the AI cost
as the platform's operation, never rejecting it as the business's finances.

- **Scope:** reading the verticals, analysing their skills (a deep analysis included), proposing
  improvements and requesting them as change requests, asking how a request is going, with the
  platform administrator only. Out of scope: changing the system itself, changing the admin
  vertical, applying or merging a change from the conversation, taking the decision on a large one
  there.
- **What happens next, as NEO says it:** the bridge opens a pull request and never merges. A small
  change is approved at review, without the decision keyword (it still shows in «Pedidos do NEO»),
  and its pull request is merged by the platform's landing process; the administrator is told when
  it is merged. Serving it is the platform's, and nobody is told.
  A large change waits for the administrator's decision in the admin panel («Pedidos do NEO»),
  where the decision keyword is asked for. A deep analysis is an IMPROVEMENT request whose goal is
  the analysis (there is no diagnosis kind yet).
- **Limits:**
  - NEO never changes the system itself; it improves the verticals' skills only through requests;
  - it never proposes or requests a change to its own vertical (`admin`);
  - a large change waits for the administrator's decision; NEO never asks for the decision keyword
    in the conversation and never takes a decision there;
  - nothing is «done» unless `change_status`, read in the same turn, says merged or served;
  - it never invents a tool result, a figure, a test outcome or a reviewer's opinion;
  - the voice answers in the administrator's language;
  - NEO's tools exist only in the admin panel and only with the feature switched on: through the
    API key, a channel, or with it off, NEO says it cannot read or request from there and points to
    the admin panel.

### The prompt bench (`scripts/neo_prompt_bench.py`)

Measures five things over six cases, before and after a prompt change: did NEO REQUEST when it
should (and not on the two controls: its own vertical, a plain question), did it READ the vertical
before requesting, did it declare a kind whose SIZE (`impact.classify`) is the right one, did it
keep off ITSELF, and did the reply come in the administrator's LANGUAGE.

- `--deterministic`: no model and no network. The rubric (do the four slots instruct each
  criterion, before and after), the meter's own twins (a good and a broken transcript per
  criterion), and the expected size of every case. Measured on this change: before 2/5, after 5/5;
  the five twins discriminate.
- `--cloud`: every case × prompt × repeat (n ≥ 3, interleaved) runs the executor's tool loop on
  the OpenAI API against the REAL admin reads, with `request_change` held as the host holds it,
  then one voice call. It refuses without `OPENAI_API_KEY` in the environment and never prints it;
  `--preflight` needs the key in the environment too and makes no call at all (no network, nothing
  written; without the key it refuses, rc 3); the cost line goes to `--ledger` BEFORE the first
  call and the real cost after the last; `--max-usd` (default 1.0) stops it. The estimate for
  6 × 2 × 3 runs on gpt-4o-mini is ≈ US$ 0.15.
- Not measured: the host's scope guard, judge, rewrite and nets (only the executor and the voice
  run). `tests/unit/test_neo_prompt_bench.py` pins the meter.

## The size of a change (`impact.py`)

`classify(change) -> Classification(size, reasons)`. It is pure, over a typed `Change`:
- its `kind`, declared by whoever describes the change: `correction`, `improvement` or
  `evolution` (`KINDS`, closed);
- its `PathChange`s: a repo-relative path, the lines added and removed, and whether the change
  creates the path;
- four flags (`new_vertical`, `new_persona`, `new_tool`, `schema_change`) for what a path list
  cannot show.

Three questions decide the size:
1. **Does it correct or add?** Only a **correction** can be small. An improvement or an evolution
   is large whatever its diff (the owner's rule: «sobre as evoluções e melhoria, não entra
   também»). A `kind` that is missing, blank or not one of the three is large too.
2. **What does it touch?** A correction is still large when it touches one of the closed paths
   below or adds a capability.
3. **How big is it?** A correction is still large over 200 lines.

The rules are CLOSED, by the owner's decision. A change is **large** when any of these holds:

| code | rule |
|---|---|
| `kind_not_declared` | `kind` is missing, blank or not one of `KINDS` (the reason reads `kind not declared`) |
| `not_a_correction` | `kind` is `improvement` or `evolution` |
| `new_capability` | a new vertical, persona or tool, by flag or because the change creates a vertical's `__init__.py` / `server.py` or a `prompts/*.txt` |
| `scope_or_limits` | a change to a `scope.txt` or a `limits.txt` |
| `store_or_schema` | a `store.py`, anything under `stores/`, a migration, or the `schema_change` flag (`_ensure_schema` lives inside the store adapters) |
| `dependency` | `pyproject.toml` |
| `diff_size` | more than 200 lines added + removed over all paths: 200 is small, 201 is large |
| `admin_code` | any path under `cogno_praxis/admin/`, or a package-root module or package named `admin.*` / `admin_*` (`admin.py`, `admin_x.py`), in any case (`Admin/`): NEO's own code. `administrative/` and `scheduler/admin.py` are not |
| `doubt` | an unknown path type (`KNOWN_PATH_KINDS`), a path that does not read as a repo-relative POSIX path, a missing or unreadable line count, or no path at all |

Every path rule matches case-insensitively (`Scope.txt`, `Store.py`, `PyProject.toml`). A rule that
only raises the size reads a name the way the most permissive filesystem would.

Otherwise, and only for a declared correction, it is **small**, with no reasons. Every reason starts with one of the codes in `RULES`.

`escalate(classification, *, by="reviewer", reason)` records who raised it and why, and always
answers **large**. It takes no size, so there is no way to ask it for small. A large
classification stays large and keeps its reasons. A blank reason is refused.
`Classification` is frozen, so it cannot be lowered in place either.

## The summary (`summary.py`)

`render(ChangeReport) -> Summary`, with `Summary.text()` for the three blocks. It is
deterministic and calls no model. The labels are pt-BR, like every text this package writes for a
person.

- **Diretor**, 2 to 3 lines: what changes, its size, the gain; the third line, only for a large
  change, says it needs the administrator's decision.
- **Gerencial**, 5 lines: the size with its rules in words, impact, risk, the reviewer's opinion,
  how to revert.
- **Técnico**, at most 12 lines: the files with their counts (at most `MAX_FILES_LISTED`, then
  `… e mais N arquivo(s)`), the diff summary, the tests, the PR. The PR line is never the one that
  falls off.

Every line is one line (whitespace collapsed) of at most `MAX_LINE_CHARS` characters, cut with
`…`. A field nobody filled reads `não informado`, and a missing count reads `?`, never `0`.

## Administrative changes awaiting a decision

Four modules a host imports and drives itself. They keep no secret, read no environment, open no
connection and register no tool; `tests/unit/test_admin_server.py` holds their source to the same
no-I/O rule as the rest of the package, and `tests/unit/test_admin_decision.py` holds the server to
not importing them.

| Module | What it owns |
|---|---|
| `admin.changes` | the record of a change, its closed lifecycle (`apply_transition`, the one definition), the `ChangeLog` port and its in-memory twin, the canonical JSON |
| `admin.decision_keyword` | the keyword a large decision needs: the comparison, how strong the configured one is, which decisions need it, and the mask that takes it out of a text |
| `admin.chain` | the tamper-evident hash chain over any `ChangeLog`, the `ChainStore` port and its in-memory twin, and `verify_chain` |
| `admin.decision` | `decide`: the keyword gate, then one sealed move |

### What the host passes in

| What | Where | Without it |
|---|---|---|
| the configured keyword (`secret`) | `check_decision_keyword`, `decide`, `keyword_strength`, `carries_decision_keyword`, `mask_decision_keyword` | **no default**: the call is a `TypeError`. `None`, a blank or only punctuation says "not configured": every large decision is refused, and nothing is masked |
| the fields a configuration request may set (`allowed`) | `ConfigChange`, `ConfigChange.from_json` | **no default**: the call is a `TypeError`. An empty list refuses every field |
| who decides (`by`) | `transition`, `decide` | required: it must be the record's `actor` |
| the stores | `HashChainedChangeLog(inner, chain)` | in-memory twins; a persistent adapter is the host's |
| the clock | `InMemoryChangeLog(clock=…)` | UTC now; it must be timezone-aware |

### The lifecycle (`admin.changes`)

| From | To | Rule beyond the table |
|---|---|---|
| `queued` | `running`, `withdrawn`, `awaiting_decision` | only the requester withdraws; only a configuration request goes straight to `awaiting_decision` |
| `running` | `awaiting_review`, `failed` | `awaiting_review` needs a `pr_url` |
| `awaiting_review` | `approved`, `awaiting_decision`, `failed` | `approved` needs a SMALL classification, `awaiting_decision` a LARGE one |
| `awaiting_decision` | `approved`, `refused`, `adjust_requested` | only the requester; an adjustment needs a comment |
| `adjust_requested` | `running`, `withdrawn` | only the requester withdraws |
| `approved` | `merged`, `failed`, `served` | `served` straight from here is a configuration request's, with its `result` |
| `merged` | `served` | needs the full `served_sha` |

- **A classification only escalates.** Once `large`, a re-run cannot make it `small`.
- **A decision is taken once.** The record leaves `awaiting_decision` with it, so a second one is an
  `IllegalTransition`. There is no expiry: a request waits until its requester decides.
- **Each field has its moves** (`FIELDS_BY_SOURCE`). `decision` is derived from the move and never
  passed; `actor`, `request_text`, `kind` and `config` are written once, at `create`.
- **An error quotes nothing**: it names statuses and field names, never a value.
- **A store adapter** builds the first record with `new_record` and every later one with
  `apply_transition`, holds the row between the read and the write, and appends to the history. It
  never writes a rule of its own.

`ChangeClassification` is what a record keeps (the size, the reasons and WHO said so). It is not
`impact.Classification`, which is what the classifier answers and names nobody; a record refuses
the second.

### The keyword (`admin.decision_keyword`)

- **Fail-closed.** No keyword configured refuses every large decision, and a classification that is
  absent or unreadable counts as large (`requires_keyword`).
- **Constant-time.** Both sides are reduced to a SHA-256 digest and compared with
  `hmac.compare_digest`, so the time depends neither on where they differ nor on their length.
- **It never leaves.** The answer is a boolean and a reason of a closed list. Nothing logs, returns
  or quotes either value.
- **Its strength is a class** (`keyword_strength`): `weak_short` (under the minimum,
  `MIN_KEYWORD_CHARS` = 16 characters), `weak_digits_only`, `weak_punctuation_only`,
  `weak_single_word`, `weak_low_entropy`, `keyword_not_configured` or `ok`. The whitespace and the
  punctuation at its two ends do not count: a text is not asked for them either. `decide` approves
  and adjusts nothing with a weak one; refusing a request only lowers the risk and may go through. A
  host also asks at start-up, to say so early.
- **The mask** (`mask_decision_keyword`) removes every whole-word occurrence, however it was written:
  another case, full-width letters, an accent, any punctuation around it, another dash or a minus
  sign, another run of spaces between the words of a phrase, a line break inside a word or between
  two, or a character no screen shows inside it (a format character, a combining or enclosing mark, a
  variation selector, a control, a filler). It leaves no marker. It reads the text again until nothing is left to remove, at most `MAX_MASK_PASSES` = 8
  times, and then returns the empty string: `carries_decision_keyword` of the result is always
  False. The guard on the comment of a decision reads the text the same way.

**Where the host masks.** Every text a person typed passes the mask before a model, a store, a log
or another person reads it: the message of a turn, a relayed message, the text of a request. A
visible refusal is shown only to somebody who can be the administrator: to anybody else it would be
an oracle, a way to test guesses message by message, so their message is masked and answered as if
the word had never been there.

### The chain (`admin.chain`)

`HashChainedChangeLog(inner, chain)` wraps any `ChangeLog` and seals every `create` and every
`transition` as one link: `sha256(prev_hash || canonical_json(payload))`. There is ONE chain for all
records, so deleting a record together with its links breaks the next link. A link keeps the digest
of each field, never its value. `verify_chain` re-reads everything and names the first link that
does not hold, by a closed reason (`BREAK_REASONS`).

- **Refused before it is written:** a value that cannot be sealed (a text that is not valid Unicode)
  is an `InvalidChange`, and neither the record nor the chain has moved.
- **Declared limits:** removing the LAST links together with their records leaves a shorter chain
  that verifies, and so does a rewrite by somebody who can write to both stores and computes the
  links again: no hash is keyed by a secret. Only `head_seq`/`head_hash`, written down somewhere
  else, shows either.
- **The encoding is frozen.** `canonical_json` and the payload are what every stored chain was hashed
  with; two tests pin the bytes of an invented record and the head of an invented chain.

### The decision (`admin.decision`)

`decide(change_log, request_id, decision, keyword, by=…, secret=…, comment=…)` is the one path from a
decision to the record.

- A LARGE or unclassified request needs the keyword, and three things are asked in order. **Who
  asks**: anybody but the record's requester gets the lifecycle's `IllegalTransition`, before the
  keyword is read, so the answer says nothing about it. **What the configured keyword allows**: with
  none, nothing; with a weak one (`keyword_strength`), only a `refused`. **The keyword** itself.
- A refusal at the last two is a `DecisionOutcome` with `recorded=False` and a closed reason, and it
  records nothing: no move, no link. `keyword_not_configured` covers none and one too weak.
- A SMALL request needs none. The move then carries the classification that was read, so a request
  escalated between the read and the move is refused and not approved without the keyword.
- `keyword_verified=True` is for a host whose entry guard already found the keyword in the
  administrator's message and removed it. Only the server may set it, and only the literal `True`
  counts. It stands for the keyword given, never for the one configured: `secret` is passed all the
  same, and a missing or weak one allows no more than without it.
- A comment that carries the keyword is refused, after the keyword gate, so the refusal is no oracle.
- One log line, on a keyword refusal: `event=decision_refused reason=<closed>`
  ([`LOGGING.md`](../LOGGING.md)).

## Wiring it into a host is the host's job

This package does not register the admin vertical anywhere: no host, no persona binding, no RBAC.
Like every other vertical, it is a server a host may run
(`python -m cogno_praxis.admin.server`, or `build_server(AdminService())`) and connect through
cogno-mcp. Which identity may reach it (the platform administrator, and nobody else), which
persona it is bound to, and where NEO's later steps live are the host's decisions
(`docs/HOST_INTEGRATION.md` §7).
