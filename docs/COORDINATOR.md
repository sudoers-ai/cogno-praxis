# The `coordinator` vertical

The **coordinator** is a Cogno business vertical, a standalone FastMCP server the host
orchestrates via `cogno-mcp`. It backs the **COORDINATOR** persona: an academic coordinator
assistant that reads class schedules across a tenant's course spreadsheets and manages swaps. Its
tools and the calendar export are described in the [README](../README.md#verticals). This file
holds the notes about its prompts that the README does not.

## A class group's grid, read without an identity: `get_class_group_schedule(turma, month?)`

Every other read scopes to a caller: a professor sees their own classes, a supervisor sees
anyone's. `get_class_group_schedule` reads a whole class group's schedule with NO identity — the
grid a room of registered contacts (students included) may see — so it is its own tool, not a flag
on `get_professor_schedule`, and three rules make it safe to offer a room:

- **No identity, no role scoping.** The host links the room's `turma` and offers the tool; the
  answer is the group's, not a caller's. There is no `professor`/`role`/`identity_label`.
- **It names one or several configured groups, or it refuses.** The `turma` is a text the room
  links — one name or many, «DE_09» or «DE_09 e DE_10» or a whole sentence. A group enters when
  its COMPLETE designator is written as ONE word («DE_09», «DE09»; `service._groups_named`),
  longest-match first so «DE_09_B» is that group and not also «DE_09», and a designator contained
  in another («DE_1» vs «DE_10») matches only on the whole token. Unlike the listing's own filter
  (a token RUN, so a bare prefix selects a family), a room reads the groups it was LINKED to: a
  bare «DE»/«DSA» prefix or the preposition «de» names nothing, and a text that names no group
  refuses — it enumerates no other group, and a spreadsheet of a group it did not name is never
  pinned on this room. The groups come back in configuration order, with no repeat. An empty
  `turma` refuses too: a group read with none would be the whole institution's grid.
- **Declared columns only, contact scrubbed.** Every row — dated or not — is drawn through
  `_fmt_line`: the date (with the hour the sheet records), the group, the discipline, an
  exceptional status and the professor's NAME (declared data), never a cell the sheet merely holds
  beside them. A value typed INTO a declared cell that looks like an e-mail or a phone is removed
  before the line is shown (`server._strip_contact`). It never calls `_fmt_entry`, the fallback
  that printed every remaining cell and is why a group's grid used to be held out of a room.

`month` (`'2026-03'`, `'03'`, a month name — `'março'`, `'September'` — or a name with a year,
`'março de 2027'`, the way a room says it aloud) reads another month, past or future, because a
room asks «e em março?». A named month comes back WHOLE, its already-past days included, since the
room means the month; a `month` that names nothing legible («amanhã», «13») is refused, not
silently answered with the next 30 days. The default 30-day forward window applies when no month
is named, but this tool takes no `include_past`, so its footer offers only `month`, the one
argument the room can pass. Every tool here reads the same names of months, the table of
`cogno_praxis.calendar_words`: Portuguese, English and Spanish, full or short (`'abr'`, `'enero'`).
The name-with-a-year shape is read by this tool alone.
`tests/unit/test_coordinator_class_group_schedule.py` pins all of this.

## Deadlines: the ones OPEN now, and the RULES a teacher must follow

`prompts/system.txt` gives the executor a hard tool mapping. Two different questions both say
"deadline":

- **which deadlines are OPEN now** (which disciplines are inside the grade/attendance window
  today) is a read of the institution's records. It goes to `check_deadlines(professor?)`.
- **the deadline RULES a teacher must follow** (what is due, by when, after each class) is not a
  record. When the institution publishes those rules, the host offers its documents to the
  persona through `consult_documents(query)`, and the mapping sends the question there, «when it
  is among this turn's tools».

The mapping used to have one line for both, «Grade/attendance deadlines →
check_deadlines(professor?)». Asked «what deadlines does the teacher have to meet?», the executor
called `check_deadlines` 5/5 on a rehearsal tenant, with `consult_documents` on the table and the
host's generic documents duty in the prompt. A generic duty did not move it (still
`check_deadlines` 5/5 in an offline A/B). The two mapping lines did (`consult_documents` 5/5),
and a records control («which disciplines have a grade deadline expiring this week?») stayed on
`check_deadlines` 5/5. A duty written for every persona does not beat a mapping written for this
one, so the fix belongs here, in the persona's own mapping.

The two lines are the replay's bytes. They are not padded to the arrow column the neighbouring
lines use, and aligning them would make them a byte string nobody measured. The question as asked
is ambiguous (the rules, or the deadlines open now); this mapping sends it to the rules, and
reading both was not measured.

**The condition closes the RULES line.** `consult_documents` is the HOST's tool, and the host
offers it only on a turn whose reader has a published document to read. This is the first prompt
in this repo that names it, and without the condition the mapping would send the question to a
tool that is not on that turn's table. The condition sits at the END of the line, after the
arrow: that version measured the same as the first cut (the question 5/5 on `consult_documents`,
the records control 5/5 on `check_deadlines`, on turns that had the tool on the table), and a
version with the condition BEFORE the arrow scored 4/5 and was discarded.

**The judge reads the reply with `prompts/limits.txt` as it is.** That file lists the tools a
schedule fact, deadlines included, may come from, and `consult_documents` is not in that list.
Measured with it unchanged, the judge APPROVED the correct reply 5/5 and REJECTED 5/5 a control
reply that invents a deadline. So `limits.txt` does not change.

`tests/unit/test_coordinator_deadline_rules_read_the_documents.py` pins that the two lines are in
the mapping in the old line's place, that the old line is gone, that the RULES line ends with its
condition, that the file with the old line put back is `main`'s byte for byte, and that every
other prompt of every vertical is unchanged.

## A second, shorter wording of the text: `prompts/system_compact.txt`

`prompts/system.txt` is the text a host reads, and it did not change. Beside it,
`system_compact.txt` says the same rules once, one per line, and each line names the tool it is
about, so a host that leaves out the lines of the tools a role does not have leaves out whole rules.
**It is off until a host asks for it**, with
`load_prompt(prompts_dir, "system.txt", version="compact")`: `system_meta.json` gives it that label
([HOST_INTEGRATION.md](HOST_INTEGRATION.md), section 3).

**A deployment whose executor is a local model keeps `system.txt`.** Measured on `qwen3:8b`, shorter
texts lost cases both times.

What the short text does not repeat is said elsewhere:

- the arguments of each tool, and what they accept: the tool's own schema and text. That is where a
  month in English («September») is.

An annotation of a tool (`readOnlyHint`, `destructiveHint`) says nothing to a model: the host's gate
reads it, and the model is offered a name, a text and a schema. So what a rule needs is in the text,
and the word that decides it is in both (`DECIDES`, in the test below).

One sentence breaks its line in the middle («não encontrei aulas / em nome de …»), and has to:
`contact_wording.WORDINGS` finds its sentences by their exact text, the line break included, and a
host that puts the contact's name by reference swaps them in this file too. The two deadline lines
above are the same bytes in both texts.

`tests/unit/test_compact_persona_texts.py` checks what a host relies on (the placeholders, the names
of the tools, the lines that name none, the label), and the phrase tests of the coordinator's text run
over both wordings.

## A `discipline` that names nothing is dropped and said (M6-c, 2026-09-30)

`get_professor_schedule(discipline=…)` filters by subject, typo-tolerant
(`service._fuzzy_match_discipline`). An executor that fills it with the name of a PROGRAMME
(«MBA em …») instead of a discipline matched no row, and the tool answered «No classes found.» — a
false sentence about a professor who has classes next week (the trace-2056 shape).

It now follows the `unmatched_turma` precedent. When the argument matches no subject in the
caller's scoped read (judged BEFORE the month filter, so a discipline that exists in another month
is not a miss), `ReadReport.unmatched_discipline` records it, `ReadReport.known_disciplines` holds
the subjects that read DOES contain (at most `_KNOWN_DISCIPLINES_MAX`, free slots left out, only
what the caller may see), and the list is the upcoming classes WITHOUT the filter, under the
default window. The tool's text OPENS with a `NO SUCH DISCIPLINE` line (above the classes, not
under them — 2026-10-06): it says the name matches no discipline, asks for that as the reply's
first sentence, names the disciplines and tells the executor to call again with one of them. As a
footer under the listing it was dropped from the reply 3 times in 5 on a real read
(`tests/unit/test_the_miss_opens_the_listing.py`). Unlike an unmatched `turma` (which returns nothing — a
guessed group sends a professor to the wrong room), a dropped discipline filter still answers the
question «what are my classes?». A caller that passes no `report` keeps the empty list: an
unfiltered list nobody marks as unfiltered would be a wrong answer.
`tests/unit/test_coordinator_unmatched_discipline.py`.

**The list is a CLOSED alphabet, with one writer and one reader (2026-10-06, VQD-2(a)).** The host
reads the footer back to ask the contact «Não encontrei X. Você quis dizer: A / B?» with names
COPIED from it, so every name is written as a JSON string literal (`"Bancos NoSQL", "Redes"`) by
`footers.unmatched_discipline_line` and read back only by `footers.parse_unmatched_discipline`
(both exported from `cogno_praxis.coordinator`). The list used to be joined with `", "`, and a
discipline whose own name carries a comma came back as several names that are on no sheet. For a
plain name the asked value keeps its bytes; only the list gained its quotes.
`tests/unit/test_footers.py`.

**Each discipline is listed ONCE, by its base name (2026-10-06).** A secretary appends a status
note to a discipline instead of replacing it, so one discipline can sit on the sheet as «Redes»,
«Redes - Aula adiada» and «Redes - reposição do dia 22/09». The list held all three cells, and the
host's «Você quis dizer» offered the same discipline three times. `_known_disciplines` now cuts the
note (`service._discipline`, the last spaced dash) when the WHOLE note is a STATUS note
(`CoordinatorService._is_status_note`), and keeps the first spelling per fold, sorted under the
fold as before. The closed list of status notes:

- the tenant's `POSTPONED_LABELS`, read by `_is_postponed_note`, the same comparison
  `_is_postponed` makes for the pay;
- the make-up note («Reposição», «reposição do dia 22/09») and the cancelled note («Cancelada»,
  «Aula cancelada»), in `service._FOOTER_STATUS_NOTE`. They are used for the list only, and change
  nothing for pay or for free slots.

Any other dash is part of the name: «Laboratório - Redes» stays whole, and so does «Oficina -
Reposição de Conteúdos». The asked value and the rest of the footer are unchanged.
`tests/unit/test_known_disciplines_base_name.py`.

## A free slot written as a sentence that carries its label is still a free slot (2026-10-01)

`FREE_SLOT_LABELS` (e.g. «Livre, Reposição») used to be compared against the WHOLE subject cell.
A professor's sheet that marks an open slot «Espaço Reservado para Reposição (se necessário)»
therefore had no open slots at all, and `find_replacement_slot` answered «No open slots in the
next 21 days» to a contact asking which days were free to move a class (an owner's incident on
the coordinator persona).

The owner's rule, which adds nothing to the tenant's configuration (`service._is_free_by_word`):
a cell that is not a label on its own is FREE when (a) it carries a `FREE_SLOT_LABELS` label as a
WHOLE word under the module's `_norm` fold («Livreto» does not carry «livre»), and (b) the row is
NOT a class — nobody in the professor column, no discipline the read knows, and no configured
class group in the cell. The known disciplines (`_known_class_names`) are the `_discipline` of
every row of the WHOLE read (every spreadsheet) except skip rows, whole-cell labels and the rows
(a) could make free. A whole-cell label is free as before, whoever is in the professor column.

(b) is what keeps the turn-105 guard of the pay estimate: «Redes - Reposição» is the make-up OF a
class (it has a professor, and «Redes» is a known discipline) and is paid; «<discipline> - Aula
adiada» stays a postponed class; a discipline whose name contains «reposição» is a known name.
The same entries feed `confirm_swap` (a slot the read offers is one the swap accepts) and the pay
estimate.

`ReadReport.free_by_word` counts how many of the slots `find_replacement_slot` RETURNED were read
this way, and the footer says so («N of the open slots above are written on the sheet as a
sentence that carries the free-slot label…»). It is a count of rows ON the list — not of anything
left out, which is why it is not a bit like the window lines — so the trace shows the rule working.
`tests/unit/test_coordinator_free_slot_by_word.py`.

## A holiday written with its name is skipped, by its base name (2026-10-21)

`SKIP_LABELS` marks the rows that are not classes («Recesso», «Feriado», «Férias»…). The comparison
read the WHOLE subject cell. A secretary writes a holiday the way she writes every exception: she
appends its name to the label, «Feriado - Independência do Brasil». That whole cell is no label, so
the row was a class named after the holiday. It showed up in five places:
- in the professor's agenda;
- in the discipline list of the «você quis dizer…?» footer;
- in the pay estimate, as one class (`PayLine.classes=1`);
- in the supervisor's faculty-pay block, as «1 aula» with no professor, when the row has none;
- in the swap refusal, which said the date «already has a class scheduled».

`CoordinatorService._is_skip` now skips a row when the whole cell is a label, or its BASE name is
a label or BEGINS with one as a whole word. The base name is `service._discipline` (the text before
the last spaced dash), the same reader the status notes of the discipline list use above. A whole
word is `service._has_phrase` with `at_start=True`: the label, then the end, a space or any
character that is not part of a word. It is the module's one definition of a whole word, the one
the free-slot labels are read with.

The labels still decide what a holiday is:
- «Feriado» alone is skipped, as before.
- «Feriado Nacional - Tiradentes» has the base name «Feriado Nacional», which begins with the word
  «Feriado». It is skipped under a tenant that declares only «Feriado» (the real one does) and
  under the defaults, which hold «Feriado Nacional» itself. «Feriado Nacional», «Feriado-Ponte» and
  «Feriado: Tiradentes» are skipped the same way.
- «Laboratório - Redes» and «Redes - Feriado» are classes. Their base names are «Laboratório» and
  «Redes», and a label word after the dash is not the base name.
- «Feriados Escolares» and «Feriados e Festas» are classes: «Feriados» is a longer word. So is
  «Fisica» under a label «Fis».
- «Gestão de Férias» is a class: the label «Férias» is a word of it, but not the first.

The widening does not take an OPEN slot. A cell that carries a `FREE_SLOT_LABELS` label as a whole
word keeps the verdict it had: it is skipped only when it, or its base name, IS a label. «Reservado
para Reposição» with nobody in the professor column begins with the default label «Reservado», and
it stays the free slot the owner's rule made it (see «A free slot written as a sentence» above), so
`find_replacement_slot` still offers it.

`aggregate(include_skip=True)` still returns the row. `tests/unit/test_coordinator_skip_reads_the_base_name.py`.

## `confirm_swap`: an empty `professor` is the caller (2026-10-14)

The service has always read `professor=""` as the caller's own classes for anyone who is not the
coordination (`CoordinatorService._visible`), like the schedule reads. The signature did not say
so: `professor: str` had no default, so the published schema put it in `required`. A host that
decides from `required` whether a held write is a complete proposal would ask a professor «which
professor?» about their own class. `professor` now defaults to `""` and the description says empty
is the caller; `original_date` and `new_date` stay required (keyword-only, so `professor` keeps
its place as the first property). `tests/unit/test_confirm_swap_professor_is_optional.py`.

For the COORDINATION an empty `professor` is refused, recoverably («Which professor's class?
Nothing was swapped…»): an oversight caller (`_OVERSIGHT_ROLES`, the predicate `_visible` reads)
sees the whole master schedule, and the swap used to take the FIRST class found on
`original_date`, whoever taught it. Naming the professor swaps that class, as before.

## The full registry name finds a class the grade keeps short (2026-11-10)

The oversight branch of `CoordinatorService._visible` matched a `professor=<name>` as a folded
(accent/case-insensitive) SUBSTRING of the schedule cell — `"silva"` inside `"ana silva"`. A
substring is contiguous and one-directional: a SHORTER query sits inside a fuller cell, but the
registry's FULL spelling does not sit inside the grade's SHORTER one. «Belmira Quostral Vendrim»
(the cadastro) is not a substring of «Belmira Quostral» (the grade), so the coordination answered
«no class found» about a professor whose class was right there, and the swap named by the
registry spelling could not locate it.

`service._professor_designates(target, cell)` now reads the two names as one person written in a
different number of words — same first name, every word of the shorter already in the fuller
(`_is_abbreviation_of`), in EITHER direction, after the folded substring it keeps byte for byte.
So the cadastro's full name finds the short grade cell, a query that drops a middle word finds
the full one, and accents decide neither. It is the token rule the rest of this module already
names people by: no `difflib`, no edit distance, no threshold of resemblance. It only ADDS
matches to the substring that was there. A word of the shorter name that the fuller one does not
carry stops it («Belmira Astrade» is not «Belmira Quostral Vendrim»), and a cell with the first
name ALONE designates nobody by the new reading — it could be anyone with that first name. It
reaches every oversight READ; the non-oversight, privacy-filtered branch (`_own_spellings`) is
untouched. The estimate and the faculty record read names this way too: see «One reading of a
teacher's name, three doors» below. The writes and the calendar need more than it: «A write or a
send needs a whole name».
`tests/unit/test_the_full_name_finds_the_short_grade_class.py`.

## A swap carries each cell's FORMATTING, not only its text (2026-11-17)

`swap_rows` (the `SpreadsheetStore` port, `store.py` / `stores/google_sheets.py`) exchanged the
`content_cols` TEXT between two rows and left the formatting behind, so a class moved to a new row
kept the old row's colouring — the swapped cells looked like the cells they displaced.

The port now moves a cell's FORMAT with its contents. In the in-memory store a format is recorded
per cell (`put_formats` / `format_of`, for tests) and the swap exchanges the formats of the
`content_cols` alongside the text — absence included: a cell with no format that swaps with one
that has it ends up without, and the other with. The fixed (date) columns are never in
`content_cols` and stay put. The `SpreadsheetStore` protocol signature is unchanged.

The Google adapter writes the two halves independently and in order: **(a)** the VALUES through
`values.batchUpdate` (RAW) exactly as before — the proven path does not move, because that API
carries no formatting; **(b)** THEN the `userEnteredFormat` of each swapped cell through
`spreadsheets.batchUpdate`, one `updateCells` per row per contiguous run of `content_cols`, A's
format into B's cell and B's into A's, `fields` pinned to `userEnteredFormat` so the fixed columns
are untouched. The two new network seams are `_read_formats` (`spreadsheets.get`, which also hands
back the tab's numeric `sheetId` for the `GridRange`) and `_push_requests`; the four seams are the
only network methods and the unit tests mock them. If (b) fails, the CONTENTS are already swapped
— today's state, never worse — and the adapter logs `event=sheet_format_swap_failed` (no cell
text, no id) and returns without raising, so the caller reports the swap as it does today.

Out of scope, deliberately: `write_cell` writes one VALUE and no format; conditional formatting
and data validation are RANGE rules that follow a row's POSITION, so a value swap already leaves
them where they belong. `tests/unit/test_swap_carries_the_cell_format.py`,
`tests/unit/test_coordinator_google_store.py`.

## The oversight query drops a title the rewrite adds (2026-11-12)

The `professor` argument of the oversight read is filled by the host's EGO from the NOUMENO's
canonical-**English** rewrite of the turn. That rewrite prefixes the recipient's name with an
English, **masculine** title: «a professora Brízida Lameiras» reaches the tool as
`professor="Professor Brízida Lameiras"`. `_professor_designates` matched that against a roster
cell carrying the name BARE, and the title was the first token — which neither the folded
substring nor `_is_abbreviation_of` (it pins the first token) can see past. So a named teacher's
own classes read back EMPTY, and the schedule e-mail could not be prepared. Measured on the
`email_model_bench` «Escola Bench» world (2 of 12 cronograma runs); the two failures wore two
different sentences — one «…para Professor X» (no classes), one «…em novembro de 2026 para a
Professora X» (as if only the month came up empty) — but both are the SAME empty read: the
professor filter runs BEFORE the month one, so a title that misses the name empties the read
whatever the month says.

`service._professor_designates(target, cell)` now strips a leading run of titles
(`_drop_leading_title` over `cogno_praxis.honorifics.QUERY_NAME_TITLES` — this reader's subset
of the one table the scheduler's host matcher and the host read as well) from the **query only**,
before the substring and the abbreviation readings. The schedule **cell** is left untouched: a
title written INTO the professor column is the separate, parked false positive
(`token-que-e-titulo-ou-particula`), not this. A query that is a title ALONE designates nobody
rather than reading the whole faculty back.
`tests/unit/test_the_schedule_query_drops_the_rewrites_title.py`.

## One reading of a teacher's name, three doors

The two sections above taught the LISTING to read a name; the estimate and the faculty record still
matched a plain substring. So «Professor Belmira Toledano» and «Belmira Souto Toledano» listed two
classes, had no faculty record, and were «No professor matching…» when the coordination asked what
she is owed. The three doors now ask `_professor_designates`, and the estimate, whose answer is a
figure about one person, takes only the whole name for an answer:

| door | asked of | two people fit | the name only resembles one person's |
|---|---|---|---|
| `get_professor_schedule` (`_visible`) | each class's professor cell | both, each line with its name | shown, each line with its name |
| `estimate_professor_pay` (`_resolve_professor`) | each person (`_people_designated` over `_professor_groups`) | refused, both named: one figure cannot be about two people | asked: «Did you mean …?», a part of the name included |
| `get_professor_info` | each person the professors tab declares (`_declared_people`) | both, each record with its name | shown, each record with its name |

- **A figure needs the whole name**, as a write or a send does (`_by_whole_name`, next section): one
  person's remuneration must not go out under a colleague's name. «Toledano», «Belmira», a word more, a
  word skipped or cut may be a colleague the sheets do not hold, so the estimate's refusal names the
  candidate and asks. The name it proposes is then an answer.
- **A class written short is asked about, not summed.** With «Belmira Toledano» on the timetable for a
  declared «Belmira Souto Toledano», the estimate asks whether those classes are hers. «Belmira Souto
  Toledano (Belmira Toledano)» sums them and the block names the spelling; «Belmira Souto Toledano
  (Belmira Souto Toledano)» leaves them out and the block says so. The faculty's estimate (`"*"`) still
  joins them and names them, as before.
- **One's own pay is one rule for every role** (`_own_spellings`, whole words only). The oversight role
  used to be read there as it is for a name asked, so a coordinator registered as «Ana» was given the
  classes of «Mariana». A call with no `role` is refused before a sheet is read (`_NO_ROLE`).
- **The person is asked, not their short spelling.** With «Belmira Toledano» on the timetable for a
  declared «Belmira Souto Toledano», «Belmira Quintar Toledano» fits the short spelling only: it is
  another name, and the estimate and the record find nobody. The listing reads each cell alone, so it
  still shows the row, under the declared name.
- **The spacing of a cell is no part of a name** (`_spelled`): two spaces, a tab or a non-breaking
  space make neither a second person nor a second block in the faculty's estimate.
- **One spelling designated is the whole person.** The record door answers with every row the tab
  keeps of them, under whichever spelling.
- **A full name answers for its owner.** «Belmira Toledano» is also a short way to write «Belmira
  Souto Toledano» and stands inside «Belmira Toledano Souto»; with all on file, a spelling typed in
  full is that person. Without this, «name one of them» would have no answer.
- **A title alone is nobody**, also when its letters are inside a name («dra» in «Valdrana») or the
  cell carries a title. Where the sheet writes that word in several names, the estimate's refusal
  still lists them. The cost: somebody whose surname is a title («Mestre») is asked for by more than
  the surname.

`tests/unit/test_a_teachers_name_is_read_one_way_through_three_doors.py`.

## A write or a send needs a whole name

`confirm_swap`, `record_class_response` and the calendar (`send_schedule_to_calendar`, its preview,
`calendar_recipient`) took the coordination's `professor` by the listing's reading or by a plain
substring, and acted on the first row or the first mailbox it fitted. «Ana» moved «Mariana
Quostral»'s class when her row came first, or when only she taught that day, and mailed the classes
of both to one of them. The question before the write repeats the name as typed, so nobody could see
it. They now ask `_by_whole_name`:

- **A title that differs is a difference** (`_titles_agree`). «Dra. Ana Vendrim» is not «Prof. Ana
  Vendrim»: with only the second on file the door asks, and with both the title asked decides and
  the bare name asks. A title only one side carries says nothing, and neither does its gender in the
  name asked: a request translated into English arrives «Professor …» for a «professora». The titles
  are `honorifics.QUERY_NAME_TITLES`, with «Prof.ª», «Me.», «Ma.», «MSc», «PhD» and «Esp.»; one written
  AFTER the name («Ana Vendrim, PhD») is not taken off, and that cell is asked about.
- **ONE person, named in full** — spacing, case and accents aside — against the fullest
  spelling the sheets have of each. «Professora Ana Vendrim» mails Ana Vendrim's calendar, which used
  to answer «no e-mail address on file». The classes it touches are those written with a whole name of
  that person (`_whole_names`: the fullest spelling, and every one the professors tab writes for them).
- **A short cell is a question** (`_ask_if_hers`). The timetable's «Ana» or «Ana Vendrim» is joined to
  a declared «Ana Souto Vendrim» because it fits nobody else on file, and a colleague nobody declared
  would be written the same way. The door names the spelling and gives the call for each answer:
  «Ana Souto Vendrim (Ana Vendrim)» — the name, and in parentheses the spellings of the sheets that
  are hers, separated by «;» — or «Ana Souto Vendrim (Ana Souto Vendrim)» when no other one is
  (`_read_name`). The second stands for every whole name of hers, also where the sheets add a title
  («Me. Ana Souto Vendrim»). Where the cell could be somebody else on the sheets too, the question names
  them (`_others_written_so`): with a declared «Ana Edel Vendrim», «Ana Vendrim» may be either, and
  whoever answers has to know. A swap and an answer ask only when that person has no class on the date under
  her whole name. The cost is one question where a timetable writes names short; writing the name in
  full on the timetable, or the short one on the professors tab beside the same address, ends it.
- **The parentheses only narrow** (`_spellings_of`). They are read off a spreadsheet and typed by a
  model, so they choose among the spellings a question about that very name could offer — her whole
  names, the cells that may be hers, an address the tab holds under her name and title — and bring in
  nothing else. «Ana Souto Vendrim (Otelo)» and «Fulana (Otelo)» are refused and asked about
  (`_ask_again`), in the same words whether the sheets hold an Otelo or not, and Otelo's class stays.
  A cell that names two people is ONE cell: it is written in the call without its «;», which stands
  between two cells there, and read whole before anything is split.
- **What no door can see is whether the user was asked.** The question writes out the call that answers
  it, and no argument of a door carries the user's own words, so a model can send that call by itself.
  With it, it reaches a cell that may be hers and nobody else's; whether that cell IS hers is the user's
  to say and the application's to confirm (`docs/HOST_INTEGRATION.md`, «The professor a coordinator
  names»).
- **An empty day is said only where nothing on it could be hers** (`_faint_rows`). A cell with fewer
  words of the name, with another title, or with several professors («Ana Vendrim / Otelo Brisalvo»)
  is asked about in the same words, unless the professors tab declares it as somebody else's name; of a
  cell with several, each name is held against the tab. A cell with her whole name beside another, or
  beside a note, is asked about even when she has other classes: «Ana Vendrim (substituta)», «Ana
  Vendrim - EAD» and one name per line are read as the names they hold (`_names_in`), and the pay
  estimate and the calendar never leave such a class out without saying so. In the parentheses of an
  answer, that cell is typed whole.
- **Two mailboxes under one name may be two people** (`_mailboxes`, `_ask_which_mailbox`): two rows of
  the professors tab with no address in common. The calendar used to go to the first. The door shows
  both to the coordination, which reads that column anyway, and takes the answer beside the name:
  «Ana Vendrim (ana@example.com)» for a calendar, «Ana Vendrim (Ana Vendrim)» to say that it is one
  person. An address the tab does not hold under that very name is no answer, and one it holds in a cell
  with others («a2; a3») is refused as not one address: the calendar goes to the address confirmed or to
  none. An address alone does not say that two rows are one person, so the estimate, the swap and the
  answer to an invitation still ask for the name. Two NAMES with different
  addresses («Prof. Ana Vendrim» and «Dra. Ana Vendrim») are two people whatever the answer: no call
  joins them and no question offers one (`_apart`). A professor sending
  their own calendar is told there are several, and shown none: one may be a namesake's.
- **A part of a name does nothing**, however few people it fits. The error names them and says what
  was not done («More than one professor matches that name: …», «… is not the whole name of a
  professor here. Did you mean …?»). So does one word that others carry too, a name only the timetable
  writes that is shorter than a declared one, a short spelling of a
  declared longer name, and one name with and without a title where the two have different mailboxes.
- **Which of two classes is a question** (`_the_class`), for a professor moving their own too. A swap
  took the first row of the date; it now lists that professor's classes of the day, and `turma` and
  `discipline` bring the answer. A discipline is its whole name, as a professor is: «Orgânica» does not
  move «Inorgânica». Spacing, case and accents aside, and with or without the note a secretary puts after
  it («Redes - Reposição»), it is the name the refusal lists. Two rows of one class group and one
  discipline cannot be told apart here, and the refusal says so. `record_class_response` already asked.
- **No question comes back to its own answer** (`_ways_out`). Where the name asked about IS a whole
  name, the refusal ends with the call that settles it: «Ana (Ana)» for the one written exactly so,
  «Ana Vendrim (Prof. Ana Vendrim; Dra. Ana Vendrim)» when the two are one person.
- **A refusal repeats the name asked, and every cell of the sheets, on one line and cut** (`_shown`): 100
  characters, no control or invisible character, no double quote of its own, and between double quotes in
  every question. A model reads that sentence, and a cell can read as an instruction. The call
  it proposes still finds a cell it had to cut.
- **The calendar's other refusals keep their words**: no address on file, an address that is not one,
  no upcoming classes. A part of a name that has no address to go to is still told that.
- **In the registry of identities** the address used is the one under that professor's whole name. A
  label that is part of it, a timetable's short spelling included, can only contradict (two addresses
  are refused), never answer.
- **An answer needs a name too.** `record_class_response` from the coordination with no `professor`
  recorded on the only class of the date, whoever taught it; it now asks, as the swap does.
- A professor acting on their own classes is not touched: that is `_own_spellings`.

What is left, because nothing in the sheets shows it: two people with one full name and one title and no
second address on the professors tab; a cell written exactly as the name asked, for somebody whose full
name is longer; and two people the tab gives ONE address, one name inside the other, which is how it
says that they are one. A title, an address for each, or the full name on the timetable ends them.

**A short cell is asked about also when the professors tab gives its discipline to that professor
alone.** Taking it would halve the questions where a timetable writes most names short, and it was tried
on generated faculties: it moved the class of a colleague with the same first name and the same
discipline whom the tab did not list, a substitute being the ordinary case.

What it costs is questions, and `tests/unit/test_four_doors_never_choose_the_wrong_professor.py`
counts them: generated faculties made to collide, the four doors, and for every request whether the
door was right, asked, found nobody or acted on somebody else. The last is zero but for those three,
counted apart, and no question comes back to its own answer. Run as a script, the file prints the table,
and how often a request that is right gets a question.

`tests/unit/test_a_write_or_a_send_needs_a_whole_name.py`,
`tests/unit/test_an_answer_in_parentheses_only_narrows.py`.

## A discipline's number is part of its name

`discipline="Cálculo I"` read II and III as well: it is inside both, letter by letter. The numbers
asked — digits or roman numerals, as written — now have to be the subject's (`_numbers`), and the
first one asked has to number the discipline itself: «Cálculo II - Turma 1» is not «Cálculo 1». A
query with no number still reads all of them, and «2» is not read as «II».

## The coordination's e-mail: the tenant's tags, filled from these tools (R-T13, 2026-10-22)

From E1 (2026-10-06) until R-T13 a templated e-mail about one professor's month was filled by a
field provider from `CoordinatorService.email_context`, one read of the schedule that gave the
month's payable classes and the `PayEstimate` together. The owner's rule — «preciso de algo
genérico. Quando entrar uma persona nova, faço via tags personalizadas, senão teria que fazer via
código» — removed the provider and the read: `[aulas]`, `[disciplinas]`, `[valor_por_aula]`,
`[valores_por_bonus]` and `[total]` are the tenant's FREE tags, declared with hints that point at
this vertical's tools, and the persona fills them by COPYING what the tools print (README,
«Templated e-mail fields»; the section below says what the tools print):

| the tenant's tag | the value the persona passes, copied from |
|---|---|
| `[aulas]` | records `mês · dia · data · horário · disciplina · turma`, one per class line of `get_professor_schedule` for the month (`dia` and `mês` are derivations of `data`, checked by code) |
| `[disciplinas]` | records `{disciplina}` |
| `[valor_por_aula]` | the `Valor por aula: R$ X` line of `estimate_professor_pay` |
| `[valores_por_bonus]` | records `{faixa, valor}`: the `*Valores por faixa de bônus*` section |
| `[total]` | the line under `*Total*` (the base, when the rules declare no band) |

**Same records, same e-mail.** With the records the tools print, the generic renderer writes the
text the provider wrote, byte for byte, over a corpus that reaches every bonus state
(`tests/unit/test_the_coordination_by_the_generic_path.py`, digests taken on the provider's tree).
What differs, declared there tag by tag: the response-rate condition is not a record (the tenant
writes it in the template or in a fixed tag); a figure alone no longer makes the e-mail HTML, and
nothing is bold by its name. The HTML tables are the provider's too: the read prints `dd/mm`, and
the `Data` column adds the year of the send's month (`dd/mm/aa`, the owner's model), a derivation
checked by code.

**What moved with the arithmetic.** The provider's guarantees are the tools' now. The listing's
classes in a month and the pay estimate's come from different reads: the persona asks
`get_professor_schedule` with the month (`include_past` for days already given) and
`estimate_professor_pay` with the same period, and the composer checks every cell against what
those reads returned. A value no read gives — the total while the bonus is undetermined, the bands
with none declared — is a free tag nobody filled, and the send ASKS.

## The tools PRINT every value a templated e-mail copies (R-T13, 2026-10-22)

The owner's rule, «preciso de algo genérico»: a persona's e-mail is filled with the tenant's own
tags, by the persona, from the tools it already has. A value a tool never printed is a value the
persona would have to work out, which is the copy that goes wrong. So the arithmetic stays in the
tools and the tools print it:

- **The listing line carries the class HOUR** when the sheet records one: `08/09 19:00 · DE_09 ·
  Bancos NoSQL` (the hour belongs to the day field, so the class group stays the middle one), and
  the classes of ONE day are listed by hour, a class with no hour after the timed ones
  (`server._hour_order`; nothing moves across dates). The hour is `CoordinatorService.entry_time`,
  read through `COLUMN_TIME`, whose default is «Hora»: a sheet with an «Hora» header has its hour
  read whether or not the rules declare the key, as the calendar export always read it. Every
  tool that renders through the one line gets it (`get_professor_schedule`, `check_deadlines`,
  `get_weekly_briefing`, `check_ibope_status`, `find_replacement_slot`, `daily_checks`), and so
  does the host's out-of-process daily sweep, because `status_args` carries `time_of`. A sheet
  with no hour column lists exactly what it always listed. The WEEKDAY is not printed: where a
  templated e-mail is composed, a `dia` is checked by code as the weekday of the record's date.
- **The pay block prints the value of ONE class**, `Valor por aula: R$ X` (hours per class × the
  rate, `value_per_class_line`), under the two declared factors, in the professor's block and in
  the faculty-wide one.
- **The pay block prints the month's value under EVERY declared band**, in every bonus state,
  under `*Valores por faixa de bônus*` (`BAND_VALUES_HEADER`): `Sem bônus: R$ X` and one
  `<band>: R$ Y` per declared band, the determined level marked «← apurado (IBOPE N%)» (`below`
  marks «Sem bônus», `applied` its band; `gap` and `not_found` mark nothing). One definition,
  `pay.bonus_band_rows`/`bonus_band_lines`. Before, only the applied band was printed, or the
  hypotheses when no result was read. With no result the hypotheses carry the same figures, and
  the section is printed anyway, so a reader finds the levels in one place in every state. A
  tenant that declares no band gets no section.

Removing those two additions from a block gives the block of before, byte for byte, and a sheet
with no hour column lists the same bytes as before: both are pinned by digests taken on the parent
tree (`tests/unit/test_the_tools_print_what_an_email_copies.py`, with a control that the corpus
reaches every bonus state).

## The numbers the pay rules declare

Two readers, because a dot means two things (`cogno_praxis/coordinator/pay.py`; the separators are read by
`cogno_praxis.money.value_of`):

| Declared | Reader | «1.250» | «87.125» |
|---|---|---|---|
| `PAY_RATE_PER_HOUR`, the amount of an `IBOPE_BONUS` band | `parse_money` | 1250 | 87125 |
| `HOURS_PER_CLASS`, `IBOPE_MIN_RESPONSE_PCT`, the ends of a band, the hours and the survey result of the sheet | `parse_quantity` | 1.25 | 87.125 |

An amount has two decimals, so in money dots in groups of three are thousands. A percentage or a number of
hours may have three, so there a dot is always the decimal point. The rest is the same in both: «120,00»,
«120.00» and «1.920,00» are read as they look, «1,250» is 1.25 because the comma is the decimal point in
Portuguese, and a number that opens with a zero («0.500») has no thousands.

Anything else is not read. When that is the rate, the hours per class or a band, the estimate refuses and
names the key. A response rate that cannot be read is no condition, and a cell of the sheet that cannot be
read is skipped. `fmt_money`, which writes the figures of the block, is the package's one writer,
`cogno_praxis.money.money_brl`.

## A blank row is nothing to list, and the discipline's LAST class is marked

Two fixes to what `get_professor_schedule` prints
(`tests/unit/test_schedule_drops_blank_rows.py` and `tests/unit/test_schedule_marks_last_class.py`).

- **A row with NO date AND NO content is dropped.** An aggregated sheet keeps such rows, and the
  listing's undated branch rendered each as its bare class-group label (`- Turma: <sheet_key>`), so
  an unfiltered read answered with a wall of them and buried the real classes. `server._fmt_list`
  now skips an undated entry that `server._has_listable_content` finds empty (no `date_str`, no
  non-empty cell). A row with NO date but WITH content (an undated note) still appears — the test
  is CONTENT, never the date alone.
- **A line can say when it is the discipline's LAST class — the caller OPTS IN.** `server._fmt_line`
  appends `· última aula da disciplina` (`server._LAST_CLASS_MARK`) when the entry is the last class
  of its discipline. It is decided over the WHOLE visible sheet, BEFORE the window narrows anything
  (`CoordinatorService.get_professor_schedule` stamps `ClassEntry.is_last_class`), so a discipline
  continuing into a later month is NOT marked last on its earlier-month lines. The decision is the
  one mechanism the survey (IBOPE) reminder and the grade/attendance deadlines already use,
  `CoordinatorService._last_class_dates` (the latest dated class per key; a free slot and an undated
  row are never a discipline's last class). The listing groups «per (turma+disciplina)»
  (`by_discipline=True`), so an `- Aula adiada`/`- reposição` annotation does not split one
  discipline into several each marked last; `ibope_status`/`check_deadlines` keep the raw-subject
  grouping they shipped with. A class the schedule annotates as put off (`- Aula adiada`,
  `ClassEntry.is_postponed`) is never the discipline's last — the latest class that is HELD carries
  the mark, never a dated row for a class that will not be given.
  - **The mark is OPT-IN** (`get_professor_schedule(..., mark_last_class=True)`, default `False`): it
    is a READ annotation, for the schedule read the model consumes to answer "which class is a
    discipline's last?", and NOT part of the discipline. The stamp is computed only when the caller
    asks, so the DEFAULT listing carries no mark — a persona copying the schedule into an e-mail
    record or a message a person RECEIVES reads the clean line, and the annotation never travels
    there by side effect (the records' `disciplina` stays the discipline name). Every other reader —
    the calendar export, the pay listing, a plain schedule read — is byte-for-byte what it was
    before the mark existed.

## A rehearsal tenant's classes, from a FILE (2026-10-21)

Without a Google token the coordinator's subprocess serves an EMPTY in-memory store, so a
rehearsal tenant — which has no Google grant — had no classes and nothing on this path could be
rehearsed. `COGNO_COORDINATOR_SEED_FILE` names a JSON file with the grids of the tenant's
spreadsheets (`coordinator/seed.py`; the shape is in `docs/HOST_INTEGRATION.md`). The file carries
the tenant it belongs to, and **that is the guard**: the subprocess inherits the box's
environment, so the file is applied only when `COGNO_COORDINATOR_TENANT` — the tenant the host
names for the turn — is EXACTLY the file's. Never over a Google token, only the spreadsheet ids
the tenant's rules name, and a file that cannot be read whole seeds nothing (a WARNING with the
kind of the problem, never the path or the content). The seed is not durable: a write over a
seeded sheet lives as long as the subprocess. Until a host passes `COGNO_COORDINATOR_TENANT` the
seed is never applied.

## The calendar's recipient is ONE e-mail address, or nothing is sent (2026-11-02)

The professors tab's e-mail cell is asked `cogno_praxis.email_address.is_one_address`, which is
the host's rule (cogno-host #1242, `fullmatch`) rewritten here, because praxis does not import the
host.

A cell that is not one address is refused, and nothing is sent. Such a cell has two «@», a blank
inside, two addresses or a line break.

- `calendar_recipient` answers `("", RECIPIENT_INVALID)`.
- The send and the preview raise «NOT SENT — invalid_recipient: …».
- One log line, `event=email_refused … path=calendar`, carries no address.
- Nothing falls through to the registry.

The tab reader trims every cell when it reads the tab, so a blank at an END never reaches this
question; that boundary is declared and pinned by a test. The full recipient order is in the
[README](../README.md#the-calendar-export-send_schedule_to_calendar);
`tests/unit/test_calendar_recipient_is_one_address.py` pins all of it.
