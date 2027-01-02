# Logging in cogno-praxis

This library follows the Cogno house rule: **libraries emit, the host configures.**

- Any module that logs binds one module-level logger from `logging.getLogger(__name__)` and
  emits lazy `key=value` messages. The library installs **no** handlers/formatters and never
  calls `basicConfig`.
- The host attaches its handler and sets the level per package, e.g.
  `logging.getLogger("cogno_praxis").setLevel(logging.INFO)`.
- A message is in one grammar:

  ```
  [stage=<word> ]event=<name>( <key>=<value>)*[ — <prose>]
  ```

  Every `%` placeholder sits directly behind its `key=`, so every value a line carries has a
  name. The prose after ` — ` is fixed text and carries no value.
- **No message carries text somebody else wrote, and none carries an identifier.** Not a
  professor's name, not a discipline, not what the tenant called a spreadsheet, a tab or a
  column, not a sentence of the persona's rules, not a spreadsheet's id, not a scope, not an
  exception's message. A line says HOW MANY and WHICH KIND: a count, a row number, a member of
  a closed vocabulary, a class name, and — where two lines must be matched — a short digest.

## Level policy
- **ERROR** — never emitted. Recoverable domain failures raise the vertical's own error
  (`SchedulerError`, `BookkeeperError`, `CompanyError`, `CoordinatorError`), which the FastMCP
  layer surfaces as a tool error (`isError=True`) → cogno-mcp maps it to `ToolResult(ok=False)`
  and the EGO self-corrects. The host decides how to surface real failures.
- **WARNING** — 22 calls. A degradation or a refusal the operator has to know about, where
  raising would be worse than continuing: a sheet that could not be read, a configuration line
  that was skipped, a mailbox variable that is not valid JSON, an index that could not be
  built, a seed file that could not be read whole, a large administrative decision refused
  because of its keyword, a stored e-mail template that is not offered.
- **INFO** — 4 calls: the coordinator saying that `cogno-herald` is not installed, so no
  calendar mail is configured; a rehearsal seed of classes that was applied; the
  services/products catalog being written through an admin door (how many valid, how many
  rejected); and the Google Sheets store falling back from a failed IPv4 connect to the default
  path.
- **DEBUG** — 6 calls: a race in the scheduler's store that resolved itself, a row of the
  hours tab whose total could not be read, a seed file that was NOT applied to this turn's
  tenant (the guard doing its job), and a catalog read finding services with nobody to perform
  them now.

The `mcp` SDK does its own logging under the `mcp` namespace (FastMCP's stdio server prints
request lines); configure or redirect it separately.

## Events

This table is the code's list. `tests/unit/test_logging_md_lists_what_the_code_emits.py` reads
every log call of the package by AST and compares it with the rows below, in both directions:
the logger, the event, the level, the `key=` fields and whether the line carries a traceback.

| Logger | Event | Level | When |
|---|---|---|---|
| `cogno_praxis.admin.decision` | `decision_refused` (`reason=mismatch\|keyword_not_configured\|missing`) | WARNING | a decision on a change request that is LARGE, or not classified, came from its requester without the right keyword, or no keyword is configured, or only one too weak for it: nothing was recorded. Never the keyword, what was given in its place, the request's id or its text |
| `cogno_praxis.coordinator.config` | `spreadsheet_entry_skipped` (`reason=not_an_id`, `sheet_sha`, `value_len`) | WARNING | a `SPREADSHEETS` entry whose value does not look like a spreadsheet id was skipped |
| `cogno_praxis.coordinator.config` | `spreadsheets_header_without_entries` | WARNING | a `SPREADSHEETS:` header was declared and no usable `KEY = ID` line followed it |
| `cogno_praxis.coordinator.config` | `pay_figures_in_prose` (`keys`, `excerpts`) | WARNING | the persona rules describe pay figures in prose this configuration does not read; once per distinct set per process |
| `cogno_praxis.coordinator.service` | `sheet_unreadable` (`tab=schedule\|hours\|ibope\|professors`, `sheet_sha`, `error`, `status`) | WARNING | a tab of a spreadsheet could not be read; the other spreadsheets are still read |
| `cogno_praxis.coordinator.service` | `hours_columns_missing` (`sheet_sha`, `missing=hours\|subject\|hours,subject`) | WARNING | the hours tab has no hours column, or no discipline column: the workload context is skipped, the estimate is unaffected |
| `cogno_praxis.coordinator.service` | `hours_unreadable` (`sheet_sha`, `row`) | DEBUG | a row of the hours tab names a discipline and carries no readable hour total |
| `cogno_praxis.coordinator.service` | `email_refused` (`reason=invalid_recipient`, `path=calendar`, `source=professors_tab`, `count`) | WARNING | the professors tab HAS an e-mail for the professor whose calendar was asked for, and it is not ONE address (`email_address.is_one_address`, the host's rule): the calendar is not sent and nothing falls through to the registry (2026-11-02). The host's line for the same refusal has the same `event`, `reason` and `path`. How many cells, never which |
| `cogno_praxis.coordinator.service` | `faculty_names_not_joined` (`pairs`) | WARNING | rows of the professors tab share an e-mail address and neither name is the other written out: they are NOT joined |
| `cogno_praxis.coordinator.stores.google_sheets` | `sheet_format_swap_failed` | WARNING | a row swap moved the cell CONTENTS (`values.batchUpdate`) but the follow-up that moves the per-cell FORMATTING did not: the contents are swapped as before and the swap is reported as before. No cell text, no id |
| `cogno_praxis.coordinator.stores.google_sheets` | `google_ipv4_connect_failed` (`error`) | INFO | the IPv4-first connect to a Google API failed (`ConnectError`/`ConnectTimeout`), so the request is retried once on the default path (IPv6/any); `error` is the exception CLASS only, never the url, the args or the token |
| `cogno_praxis.coordinator.mailer` | `calendar_mail_not_accepted` | WARNING | the calendar mail was not accepted by the server |
| `cogno_praxis.coordinator.mailer` | `smtp_env_ignored` (`reason=not_json\|not_an_object`, `var`) | WARNING | the mailbox variable is not valid JSON, or is JSON and not an object: ignored |
| `cogno_praxis.coordinator.mailer` | `herald_not_installed` | INFO | `cogno-herald` is not installed, so no calendar mail is configured |
| `cogno_praxis.coordinator.seed` | `seed_applied` (`sheets`, `rows`) | INFO | the seed FILE (`COGNO_COORDINATOR_SEED_FILE`) belongs to the tenant the host named for this turn (`COGNO_COORDINATOR_TENANT`) and its grids went into the in-memory store: how many spreadsheets and rows. Never the tenant, an id, a tab or a cell |
| `cogno_praxis.coordinator.seed` | `seed_skipped` (`reason=no_tenant\|other_tenant\|no_sheet_for_rules`) | DEBUG | a seed file is set and was NOT applied: the host named no tenant, the file is another tenant's, or it seeds no spreadsheet this tenant's rules name. The store is the empty one |
| `cogno_praxis.coordinator.seed` | `seed_unreadable` (`reason=missing\|not_json\|not_the_shape`) | WARNING | the seed file could not be read whole — it is used whole or not at all, and the store is the empty one. Never the path nor the content |
| `cogno_praxis.scheduler.engine` | `holidays_unavailable` (`country_sha`, `state_sha`, `error`) | WARNING | the holiday calendar of a country/state could not be loaded: holiday filtering is off |
| `cogno_praxis.scheduler.stores.postgres` | `slot_uniqueness_unavailable` (`reason=duplicate_active_rows`, `action`) | WARNING | the double-booking index could not be built because duplicate rows exist; `action` is the query that finds them |
| `cogno_praxis.scheduler.stores.postgres` | `slot_uniqueness_unavailable` (`reason`, `error`) | WARNING | the index could not be built for any other reason; `reason` is the SQLSTATE. The service-level pre-check remains the guard |
| `cogno_praxis.scheduler.stores.postgres` | `slot_uniqueness_built_concurrently` | DEBUG | a sibling process built that index first — nothing to do |
| `cogno_praxis.scheduler.stores.postgres` | `sync_hosts_empty_refused` (`scope_sha`, `kept`) | WARNING | an empty catalog was ignored rather than deleting the scope's professionals (`kept` says how many stayed). An operator who meant to empty the catalog learns here that it was not emptied |
| `cogno_praxis.scheduler.catalog` | `catalog_saved` (`door=ecrã\|import`, `valid`, `invalid`) | INFO | the services/products catalog was written through one of the two admin doors: how many items were valid and how many lines were rejected. `door` is a fixed token; never any tenant text |
| `cogno_praxis.scheduler.catalog` | `catalog_unoffered` (`n`) | DEBUG | a read of the catalog found `n` services with nobody to perform them now (every listed professional lost their schedule): they are not offered. Fires on a read; count only |
| `cogno_praxis.email_templates` | `email_template_dropped` (`id_sha`, `reasons`) | WARNING | a stored e-mail template is not offered to its persona, because the save would refuse it today or another one has its id: the digest of the template's id (an old id may be free text) and how many reasons. Never its name, its text or a reason; `refused_stored` answers those to the tenant |

`sheet_unreadable` is ONE call, in a helper the four reads share, and `smtp_env_ignored` is two
calls with the same fields: one row each. So are `seed_unreadable` (five calls) and
`seed_skipped` (three), told apart by a literal `reason=`. A line of the coordinator
opens with `stage=coordinator`; a line of the scheduler with `stage=scheduler`; the line of the
stored e-mail templates with `stage=email_templates`. The one line of the admin package opens with
`stage=admin`.

## Modules that log nothing

The admin server, the bookkeeper, the companies vertical, the closer, the interviewer, the league,
the narrator, the three commercial personas (SDR, SELLER, AFTERSALES) and the rule of who recorded a
row log nothing.

`cogno_praxis.league.check` is a command (`python -m cogno_praxis.league.check <folder>`) and the only
module that prints. What it prints is its answer to whoever ran it: a file, a key and a closed word
for each problem of a package, never a value in it.

- `cogno_praxis`
- `cogno_praxis.admin`
- `cogno_praxis.admin.chain`
- `cogno_praxis.admin.changes`
- `cogno_praxis.admin.decision_keyword`
- `cogno_praxis.admin.impact`
- `cogno_praxis.admin.server`
- `cogno_praxis.admin.service`
- `cogno_praxis.admin.summary`
- `cogno_praxis.aftersales`
- `cogno_praxis.authorship`
- `cogno_praxis.bookkeeper`
- `cogno_praxis.bookkeeper.arithmetic`
- `cogno_praxis.bookkeeper.durability`
- `cogno_praxis.bookkeeper.engine`
- `cogno_praxis.bookkeeper.grounding`
- `cogno_praxis.bookkeeper.ledger`
- `cogno_praxis.bookkeeper.server`
- `cogno_praxis.bookkeeper.service`
- `cogno_praxis.bookkeeper.store`
- `cogno_praxis.bookkeeper.stores`
- `cogno_praxis.bookkeeper.stores.postgres`
- `cogno_praxis.calendar_words`
- `cogno_praxis.closer`
- `cogno_praxis.companies`
- `cogno_praxis.companies.confirmations`
- `cogno_praxis.companies.identifiers`
- `cogno_praxis.companies.server`
- `cogno_praxis.companies.service`
- `cogno_praxis.companies.store`
- `cogno_praxis.companies.stores`
- `cogno_praxis.companies.stores.postgres`
- `cogno_praxis.contact_wording`
- `cogno_praxis.coordinator`
- `cogno_praxis.coordinator.durability`
- `cogno_praxis.coordinator.footers`
- `cogno_praxis.coordinator.ics`
- `cogno_praxis.coordinator.pay`
- `cogno_praxis.coordinator.rsvp`
- `cogno_praxis.coordinator.server`
- `cogno_praxis.coordinator.store`
- `cogno_praxis.coordinator.stores`
- `cogno_praxis.coordinator.types`
- `cogno_praxis.declared_values`
- `cogno_praxis.email_address`
- `cogno_praxis.email_fields`
- `cogno_praxis.email_preview`
- `cogno_praxis.grounding`
- `cogno_praxis.honorifics`
- `cogno_praxis.interviewer`
- `cogno_praxis.league`
- `cogno_praxis.league._book_reads`
- `cogno_praxis.league._words`
- `cogno_praxis.league.animation`
- `cogno_praxis.league.answer`
- `cogno_praxis.league.answer_keys`
- `cogno_praxis.league.awards`
- `cogno_praxis.league.book`
- `cogno_praxis.league.check`
- `cogno_praxis.league.claim_answers`
- `cogno_praxis.league.coins`
- `cogno_praxis.league.deadline`
- `cogno_praxis.league.delivery`
- `cogno_praxis.league.economy`
- `cogno_praxis.league.economy_chat`
- `cogno_praxis.league.enrollment`
- `cogno_praxis.league.entry`
- `cogno_praxis.league.errors`
- `cogno_praxis.league.exam`
- `cogno_praxis.league.exam_chat`
- `cogno_praxis.league.exam_document`
- `cogno_praxis.league.gallery`
- `cogno_praxis.league.grade`
- `cogno_praxis.league.grader`
- `cogno_praxis.league.issuer`
- `cogno_praxis.league.keys`
- `cogno_praxis.league.lab`
- `cogno_praxis.league.lab_summary`
- `cogno_praxis.league.member_accounts`
- `cogno_praxis.league.memory`
- `cogno_praxis.league.mission_talk`
- `cogno_praxis.league.names`
- `cogno_praxis.league.narration`
- `cogno_praxis.league.networks`
- `cogno_praxis.league.opening`
- `cogno_praxis.league.pack`
- `cogno_praxis.league.path`
- `cogno_praxis.league.path_chat`
- `cogno_praxis.league.phrasebook`
- `cogno_praxis.league.play`
- `cogno_praxis.league.ports`
- `cogno_praxis.league.private_chat`
- `cogno_praxis.league.private_link`
- `cogno_praxis.league.profile_badge`
- `cogno_praxis.league.promotion`
- `cogno_praxis.league.promotion_chat`
- `cogno_praxis.league.proof_words`
- `cogno_praxis.league.question_bank`
- `cogno_praxis.league.records`
- `cogno_praxis.league.registry`
- `cogno_praxis.league.registry_file`
- `cogno_praxis.league.rooms`
- `cogno_praxis.league.rotation`
- `cogno_praxis.league.scan`
- `cogno_praxis.league.site_lines`
- `cogno_praxis.league.sponsor`
- `cogno_praxis.league.sponsor_codes`
- `cogno_praxis.league.sponsorship`
- `cogno_praxis.league.stores`
- `cogno_praxis.league.story`
- `cogno_praxis.league.story_question`
- `cogno_praxis.league.texts`
- `cogno_praxis.league.titles`
- `cogno_praxis.league.tokens`
- `cogno_praxis.league.workers`
- `cogno_praxis.league.workers._base`
- `cogno_praxis.league.workers._notices`
- `cogno_praxis.league.workers.day_welcome`
- `cogno_praxis.league.workers.deadline_tick`
- `cogno_praxis.league.workers.economy_tick`
- `cogno_praxis.league.workers.pace`
- `cogno_praxis.league.workers.packages`
- `cogno_praxis.league.workers.reception`
- `cogno_praxis.league.workers.room_batch`
- `cogno_praxis.league.workers.waiting_list`
- `cogno_praxis.logsafe`
- `cogno_praxis.money`
- `cogno_praxis.narrator`
- `cogno_praxis.render`
- `cogno_praxis.scheduler`
- `cogno_praxis.scheduler.appointment_registry`
- `cogno_praxis.scheduler.durability`
- `cogno_praxis.scheduler.grounding`
- `cogno_praxis.scheduler.names`
- `cogno_praxis.scheduler.server`
- `cogno_praxis.scheduler.service`
- `cogno_praxis.scheduler.store`
- `cogno_praxis.scheduler.stores`
- `cogno_praxis.sdr`
- `cogno_praxis.seller`
- `cogno_praxis.seller.item_images`
- `cogno_praxis.seller.orders`
- `cogno_praxis.seller.receipt_store`
- `cogno_praxis.seller.receipts`
- `cogno_praxis.textfold`

## What the league tells the application

The modules of `cogno_praxis.league` write no line. Some of them tell the `events` hook the application gives
them what happened (`league.ports.Events`): one closed word and closed fields. The application writes the
line, in its own words. Every one of these has `scope` too, which is the application's identifier of the
company, for a digest and not for the line; it is empty when what failed was the list of every company's open
batches. No field has a code, the number of a token, a hero, a name, a
text of a document or the message of an exception.

| Word | Told by | Fields | When |
|---|---|---|---|
| `text_broken` | `league.texts` | `key` (of the text), `code` (why, a closed word) | a company's own wording cannot be used, and the package's went out |
| `bank_read` | `league.question_bank` | `persona`, `course` (an id), `questions`, `skipped` (counts) | a bank was read from its document, not from the cache |
| `bank_refused` | `league.question_bank` | `persona`, `reason` (one of `BANK_REASONS`), `line` (0) | a document of questions was left out |
| `bank_failed` | `league.question_bank` | `persona`, `op` (`list_documents` or `get_original`), `error` (a class name, or `NoBytes`) | a read failed, and `BankUnavailable` was raised |
| `exam_document_refused` | `league.exam_document` | `persona`, `reason` (one of `EXAM_REASONS`), `line` (0 for the whole document) | an exam's document was left out |
| `exam_document_failed` | `league.exam_document` | `persona`, `op`, `error`, as in `bank_failed` | a read failed, and `BankUnavailable` was raised |
| `path_reserved` | `league.path` | `course` (`liga` or `_exit`), `n` (how many times it is in the list) | the path is on and one of its courses has a reserved word, so there is no path |
| `term_step` | `league.deadline`, `league.workers.deadline_tick` | `step` (`reopen`, `warn`, `alert`, `return`, `room`, `team`), `result` (`ok`, `sent`, `refused`, `unsure`), `n` | `reopen`: a member who was out came back and a new round began. The others: messages of the periodic run, counted by what became of them |
| `sponsor_code` | `league.sponsor_codes` | `outcome` (`generated`, `limit`, `not_allowed`, `collision`, `linked`, `not_found`, `already`) | a code was asked for or redeemed |
| `chain_unreadable` | `league.registry_file` | `error` (a class) | a chain of sponsors could not be read, so the member is not a hero |
| `debt_unreadable` | `league.titles`, `league.awards` | `error` (a class, or `no_answer`) | a debt could not be read before a title, or a certificate waits for one that could not |
| `gallery_sent` | `league.gallery` | `channel`, `kind`, `form` (`animation`, `image`, `link`, `instead`) | an item was delivered |
| `gallery_failed` | `league.gallery` | `channel`, `form`, `delivery` (`refused`, `unsure`) | one attempt did not end in a delivery |
| `gallery_unreadable` | `league.gallery` | `channel`, `error` (a class) | the ledger did not answer, and nothing was sent |
| `gallery_not_booked` | `league.gallery` | `channel`, `error` (a class), `delivery` | the ledger did not take the line of a send |
| `site_lines_failed` | `league.site_lines`, `league.enrollment` | `step` (`chain`, `record`), `error` (a class) | the chain of a sponsor could not be read, so none was written; or a line could not be recorded, and the entry counted all the same |
| `path_step` | `league.private_chat` | `state` (`code`, `needs_delivery`, `needs_certificate`, `done`, `off_path`), `level` (or empty) | a member asked for a code |
| `path_opened` | `league.path_chat`, `league.exam_chat` | `by` (`delivery`, `certificate`, `exam`), `where` (`private`, `room`), `level` | a level or a course opened |
| `path_failed` | `league.path_chat`, `league.private_chat` | `by` (`delivery`, `certificate`, `request`), `error` (a class) | it could not be read or its code not stored, and the reply said to try again |
| `path_private` | `league.path_chat` | `delivery` (`delivered`, `refused`, `unsure`) | the code of a room was sent in private |
| `certificate` | `league.awards` | `result` (`genuine`, `not_found`, `broken`) | a certificate of a course, or of the top title, was pasted |
| `title_line_failed` | `league.awards` | `error` (a class) | the line of the holder could not be made, and the verdict went out without it |
| `badge_given` | `league.awards` | `badge` (its number) | a badge was recorded |
| `badge_failed` | `league.awards` | `error` (a class) | a badge could not be read or recorded; the coins are out |
| `delivery` | `league.delivery` | `result` (one of `DELIVERY_RESULTS`), `level` (the highest one, or empty), `levels` (how many grew) | a code was pasted |
| `delivery_failed` | `league.delivery` | `error` (a class) | something could not be read or written, and the reply said to try again |
| `delivery_private` | `league.delivery`, `league.answer` | `delivery` | an explanation, or a price, was sent in private |
| `answer` | `league.delivery`, `league.answer` | `result` (one of `ANSWER_RESULTS`), `attempt` (0 without a question) | a letter, or a text with a question open |
| `seen_not_kept` | `league.delivery` | `error` (a class) | the questions a member missed were not kept: one may be asked again |
| `credits_not_booked` | `league.delivery` | `n` | the book refused some credits |
| `booking_failed` | `league.delivery` | `error` (a class) | the credits were not booked; the codes went out. `BookUnreadable` is also a debt whose terms cannot be read |
| `room_text_refused` | `league.delivery` | none | a reply had what no room may read, and was not said |
| `exam_offered` | `league.exam_chat` | `kind` (`release`, `exit`) | an exam was offered, and the offer is stored |
| `exam_question` | `league.exam_chat` | `kind`, `level`, `mode` (`choice`, `open`) | a question was asked |
| `exam_answered` | `league.exam_chat` | `level`, `via` (`text`, `audio`), `late` | a question was closed. Whether it was right is not said |
| `exam_graded` | `league.exam_chat` | `kind`, `result` (`passed`, `failed`, `ungraded`), `attempt` | an attempt was closed |
| `exam_given_up` | `league.exam_chat` | `kind`, `attempt`, `n` (how many readings gave no grade) | the open answers of an attempt are not read any more, and it waits for a person. Said once |
| `exam_chat_failed` | `league.exam_chat` | `error` (a class) | something failed: the reply said to try again, or an offer was not made |
| `exam_read` | `league.grader` | `asked`, `read` (counts) | the open answers of an attempt went to the model |
| `exam_unread` | `league.grader` | `reason` (one of `UNREAD_REASONS`), `n`, `error` (a class, or empty) | answers were left without a reading |
| `exam_usage_failed` | `league.grader` | `error` (a class) | the spend was not taken; the grade stands |
| `sponsorship` | `league.sponsorship` | `channel`, `action` (a value of `SponsorAction`, or `pasted`), `result`, `n` | a command was answered. `result` is `own`, `another`, `special`, `band`, `given`, `none`, `no_effect`, `title_capped`, `confirmed`, `refused`, `listed`, `left`, `not_found`, `found`, `seal_ok` or `seal_bad`; `n` is how many rooms were given |
| `hero_code_sent` | `league.sponsorship` | `channel`, `outcome` (`delivered`, `refused`, `unsure`, `held`) | the code of a hero was tried, or was held by the pause or by a limit |
| `sponsor_notice` | `league.sponsorship` | `what` (`loan`, `registry_left`), `outcome` | a protégé was told of a loan, or the team that somebody left the registry |
| `sponsor_failed` | `league.sponsorship` | `step` (`loan`, `loan_notice`, `hero_code`, `proteges`, `ledger`), `error` (a class) | something could not be read, sent or written down, and the answer went on without it |
| `promotion` | `league.promotion_chat` | `result`, `title` (0 for none) | a request or an answer to one. `result` is one of `RequestResult`, or `approved`, `sponsor_agreed`, `refused`, `no_effect`, `requests` |
| `promotion_notice` | `league.promotion_chat` | `channel`, `to` (`sponsor`, `protege`), `outcome` | a sponsor was told of a request, or a member of the answer |
| `promotion_failed` | `league.promotion_chat` | `step` (`member`, `expire`, `open`, `progress`, `notice`, `debt`, `title_code`, `reward`, `room`, `requests`), `error` (a class) | something could not be read or given |
| `economy` | `league.economy_chat`, `league.sponsorship`, `league.workers.economy_tick` | `action`, `result`, `n`, those of `league.book.EventHook` | each write on the token book; with the action of the periodic run, `n` is how many credits are not in the book |
| `economy_failed` | `league.economy_chat`, `league.workers.economy_tick` | `where` (`chat`, `tokens`, `loans`, `root`, `tick`), `error` (a class) | something could not be read: nothing was said, sold or booked on it |
| `term_failed` | `league.workers.deadline_tick` | `error` (a class) | a company, a member, a room or the team was left for another run |
| `waiting_released` | `league.workers.waiting_list` | `channel`, `title`, `n` | one call told so many people that their room is open |
| `waiting_notice` | `league.workers.waiting_list` | `channel`, `title`, `outcome` (`refused`, `unsure`) | a message to one person, or to the team, is not known to have arrived |
| `waiting_team_told` | `league.workers.waiting_list` | `channel`, `title`, `n` (how many wait) | the team was told that a room has enough people |
| `waiting_unanswered` | `league.workers.waiting_list` | `channel`, `title`, `n` (how many people) | the team was told that so many people were tried for the last time and may not know that their room is open |
| `waiting_failed` | `league.workers.waiting_list` | `channel` (or empty), `title` (or none), `error` (a class) | a room, or what comes after the rooms, failed |
| `welcome_sent` | `league.workers.day_welcome` | `channel`, `n` (the names it says) | the greeting of a group was delivered |
| `welcome_failed` | `league.workers.day_welcome` | `channel`, `attempts`, `error` (`refused`, `unconfirmed`, `interrupted`, `hour_over` or a class) | a try was not |
| `welcome_team_told` | `league.workers.day_welcome` | `channel`, `outcome` (`delivered`, `refused`, `unsure`, `no_contact`) | the team was told about it |
| `welcome_join_failed` | `league.workers.day_welcome` | `channel`, `error` (a class) | somebody who joined was not written down, or not registered |
| `reception_checked` | `league.workers.reception` | `channel`, `standing` (`outside`, `team`, `ok`, `band`, `no_certificate`, `not_measured`, `held`), `n`, `error` (a class, or empty) | the people of one batch, counted; or one who could not be read |
| `reception_told` | `league.workers.reception` | `channel`, `outcome` | what became of the notice to one person; `refused` also when they may not be written to |
| `reception_failed` | `league.workers.reception` | `channel`, `error` (a class) | a group could not be checked; who joined it waits |
| `package_private` | `league.workers.packages` | `channel`, `outcome`, `error` (a class, or empty) | what became of one package, said once |
| `batch_sent` | `league.workers.room_batch` | `channel`, `n` (the people), `names` (the ones it says) | the reply to a room was delivered |
| `batch_failed` | `league.workers.room_batch` | `channel`, `attempts`, `error` (`refused`, `unconfirmed`, `interrupted` or a class) | a try was not |
| `batch_team_told` | `league.workers.room_batch` | `channel`, `outcome` (as in `welcome_team_told`) | the team was told about it |
| `batch_no_worker` | `league.workers.room_batch` | `channel`, `subject` (one of the league's, or `unknown`) | the queue has something no worker takes; once for each company |
| `batch_gallery_failed` | `league.workers.room_batch` | `channel`, `error` (a class) | what comes after a reply failed; the reply stands |

`league.book` has a hook of its own, `on_event(action, result, n)`, with closed words and a count.

## What a line carries

Every value a line carries is named by its `key=`, and every key has ONE class.
`tests/unit/test_logs_carry_no_third_party_text.py` reads the table below, holds every log
call's arguments to it, and pins the expression each key is given — a new key, or a new
expression under an old key, fails until it is classified here.

The classes:

- **count** — a number this library computed: how many, a length, a row of a tab, an HTTP
  status.
- **closed** — a member, or a list of members, of a closed vocabulary this library defines: one
  of four tab words, a configuration key, a SQLSTATE, a fixed query.
- **type** — a Python class name, `type(x).__name__`, of an exception. Never its message.
- **digest** — `cogno_praxis.logsafe.id_sha`: the first 12 hex characters of the SHA-256 of an
  identifier. It is the same function the reference host uses for a scope in a log line, so one
  digest finds the lines of both. Two lines about the same sheet or scope match, and someone
  holding the key or the scope can compute it. It is de-identification of the log stream, not
  encryption: an identifier is low-entropy and can be enumerated.
- **constant** — the key only ever appears with a literal value in the message.

There is no class for text.

| Field | Class | What the value is |
|---|---|---|
| `action` | closed | the fixed query that lists the duplicate rows |
| `count` | count | how many e-mail cells of the professors tab were refused for one calendar |
| `door` | closed | `ecrã` or `import` — which of the two admin catalog doors wrote; never tenant text |
| `invalid` | count | how many catalog lines a write rejected |
| `country_sha` | digest | the holiday calendar's country, as the host configured it — the tenant's configuration, unbounded, so never in clear |
| `error` | type | the class of the exception |
| `excerpts` | count | how many sentences of the rules were recognised |
| `id_sha` | digest | the id of a stored e-mail template, or `-` when it has none |
| `keys` | closed | the pay keys found in prose (`PAY_RATE_PER_HOUR`, `HOURS_PER_CLASS`, `IBOPE_BONUS`, `IBOPE_MIN_RESPONSE_PCT`), comma-joined |
| `kept` | count | how many professionals stayed |
| `missing` | closed | `hours`, `subject`, or both |
| `n` | count | how many catalog services have nobody to perform them now |
| `pairs` | count | how many pairs of rows were not joined |
| `path` | constant | `calendar` — the host's word for this send path |
| `reason` | closed | the SQLSTATE of the Postgres error, or `unknown`; otherwise a literal |
| `reason` in `cogno_praxis.admin.decision` | closed | why the keyword was refused: one of `admin.decision_keyword.KEYWORD_REASONS` |
| `reasons` | count | for how many reasons a stored e-mail template was dropped |
| `row` | count | the row within the range read, the header being row 1 |
| `rows` | count | how many rows a seed file put into the store, all tabs |
| `scope_sha` | digest | the scheduler scope |
| `sheet_sha` | digest | the KEY the tenant gave the spreadsheet — never its id |
| `sheets` | count | how many spreadsheets a seed file seeded |
| `source` | constant | `professors_tab` — the recipient source refused (`RECIPIENT_FROM_SHEET`) |
| `state_sha` | digest | the holiday calendar's state, or `-` when none is configured |
| `status` | count | the HTTP status the store's exception carried, or `0` |
| `tab` | closed | `schedule`, `hours`, `ibope` or `professors` — never the name the tenant gave the tab |
| `value_len` | count | the length of the value that is not an id |
| `valid` | count | how many catalog items a write accepted |
| `var` | closed | the name of the mailbox variable, `COGNO_COORDINATOR_SMTP` — never its value |

### What is not in the log

- **A professor's name.** `faculty_names_not_joined` says how many pairs; each block the tool
  renders names the other, to the person who is allowed to read it.
- **A spreadsheet's id, and the name the tenant gave it, its tabs or its columns.**
- **A discipline.** `hours_unreadable` gives the row.
- **A sentence of the persona's rules.** The refusal the estimate answers with quotes them, to
  the tenant who wrote them.
- **A scope.** It is a tenant's id and a contact's channel id.
- **An exception's message.** An HTTP client's message embeds the request URL, and with it the
  spreadsheet's id; a Postgres message quotes the row it tripped on.
- Client names, appointment details, notes, amounts: the scheduler, the bookkeeper and the
  companies vertical never logged them. Outcomes travel as tool return values or as the raised
  error. Metering of tool calls is the host's job (`cogno-meter`).
