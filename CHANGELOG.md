# Changelog

## Unreleased — the voice prompts carry no emoji clause; `league`: public names, course tokens, the entry block, stories, narrations, plays, exams, the practice lab, the token book and the contract, questions, codes, sponsors, titles and gallery of the engine, and the engine in conversation and on a timer; `scheduler`: the reader of the appointment listing and the service the contact named; `admin`: administrative changes awaiting a decision; `seller`: orders, payment receipts and the images of a catalogue item; stored e-mail templates and their preview

### Added — `admin`: administrative changes awaiting a decision

The charter of `cogno_praxis.admin` grows: beside its two read-only tools it now owns the machinery
by which a privileged change waits for the administrator's decision. No tool reaches it.

- **`cogno_praxis.admin.changes`**: the record of a change request and its closed lifecycle in one
  pure function, `apply_transition`; the `ChangeLog` port, `InMemoryChangeLog`, `ChangeRequest`,
  `ChangeRecord`, `ChangeClassification`, `ConfigChange` and `canonical_json`. Only the requester
  decides, a decision is taken once, and a size only escalates. `ConfigChange` takes the list of
  fields a request may set (`allowed`), which has no default.
- **`cogno_praxis.admin.decision_keyword`**: `check_decision_keyword` (constant-time, refuses when none is
  configured), `keyword_strength`, `requires_keyword`, and `carries_decision_keyword` /
  `mask_decision_keyword`, which find the keyword in a text and take it out, whatever its case,
  width, accents, separators, the punctuation around it or the characters no screen shows inside it.
  The mask reads the text again until nothing is left (`MAX_MASK_PASSES`). A keyword of only
  punctuation is none (`only_punctuation`). The keyword is the `secret` parameter, which has no
  default.
- **`cogno_praxis.admin.chain`**: `HashChainedChangeLog` seals every move of any `ChangeLog` in one
  global hash chain, and `verify_chain` names the first link that does not hold. A value that cannot
  be sealed is refused before anything is written. What the chain cannot detect is declared.
- **`cogno_praxis.admin.decision`**: `decide`, the one path from a decision to the record: for a
  large or unclassified request, who asks, then what the configured keyword allows (a weak one, by
  `keyword_strength`, only a `refused`), then the keyword; then one sealed move. A refusal records
  nothing and logs `event=decision_refused` with a closed reason; a comment that carries the keyword
  is refused.

### Added

- **`appointments_from_reads(executions)`** (`cogno_praxis/scheduler/appointment_registry.py`,
  exported at `scheduler` package level): parses the `list_appointments` results of a turn into
  `{appointment_id: {who, host, date, time}}`, so a held reschedule or cancellation is confirmed by
  naming the appointment that was read. The round-trip twin prints through the real tool and reads
  back, in every channel and both header languages.
- **`listing_cell(value)`** (same module): a name, a professional or a block's note as one cell of
  that listing. The separator and a line break become a space, a bracketed status takes parentheses
  and a parenthesised ISO date loses them. A run of eight or more hex digits, the shape of an
  appointment's id, is hyphenated in fours, so a name or a note never puts in a listing an id it did
  not read. Any other text is printed with the bytes it had before. **`listing_id(value)`** is the same
  without the hyphens, for the professional's id when a row has no name for them.
- **`professional_name`**, **`host_id_for_name`** and **`same_person`** (same module): whether two
  names already written down are the same one, over the host's directory of professionals, both read
  as `listing_cell` prints them. The whole name decides; a shared first name never does, and two
  professionals with one name resolve to neither.
- **`public_name(name) -> str`** and **`name_from_phrase(text) -> str`**
  (`cogno_praxis/league/names.py`, with `MAX_PUBLIC_NAME`, 40): the form a newcomer's name must
  have to be repeated in a public room, and the name inside the sign-up page's one fixed sentence.
  `""` means there is no name to show. Only the form is judged: a link, a domain, a handle, a
  digit or an invisible character refuses the whole name.
- **`has_entry_certificate(text)`**, **`find_course_tokens(text)`** and
  **`token_wakes(text, *, is_guest)`** (`cogno_praxis/league/scan.py`): tell a newcomer's title
  certificate from course work, and say whether a group message should wake an assistant nobody
  addressed. An `OS-` opening does so only for a guest, because the team publishes those codes.
  `find_tokens` is unchanged.
- **`entry_enabled(config)`**, **`entry_opening_from_mapping(config)`** and **`EntryOpening`**
  (`cogno_praxis/league/entry.py`): read the `entry` block of the league configuration. The switch
  fails closed (only a boolean `True` is on); the opening's fields carry the names
  `make_opening_code` takes.
- **`league.story`, `league.narration`, `league.rotation`, `league.play`, `league.private_link`**
  and **`league.errors`**: the pure rules for telling a story to a group. A story and a narration
  each have a tolerant reader (`read_stories`, `read_narrations`), a writer (`dump_*`) and strict
  gates (`validate_*`) that raise `LeagueDataError` with a closed word. `plan_call` picks the
  format, message, link and poll least sent to a group from the references of its past sends
  (`make_call_ref`), so no counter is stored; `next_call`, `schedule_rule` and `preview` put a
  story on a schedule, with the caller's own settings, none of which has a default;
  `private_link` builds the link from a room to the private chat. The modules are imported by path, not from
  `cogno_praxis.league`. They send nothing, store nothing and read no clock. `docs/LEAGUE.md`
  describes them; its examples and the README's run as tests.
- **`league.exam`**: an exam in a private chat as an immutable record. The questions are asked one at a
  time, each with its own time; how many, the pass mark, the weights, the times and the waits are the
  caller's `ExamConfig`, which has no default for any of them. The clock is the arrival time the caller
  passes in; the score is an exact fraction, and a score below the pass mark is never shown as the mark;
  a verdict that is missing or malformed leaves the exam ungraded instead of failed, and the attempt is
  not spent.
- **`league.lab`** and **`league.lab_summary`**: the judging of a practice lab without a model
  (`check_answer`, `read_package`, `check_pair`, `choose_variation`), with the caller's own limits of
  tries (`AttemptLimits`); an answer sheet whose refusals name the question and a code, never the answer
  (`validate_answer_sheet`), and whose public view has nothing that depends on the answers, not even a
  fingerprint (`public_answer_sheet`); the rating in a short reply (`read_rating`) and the counts per
  stage (`summarize_lab`), which name nobody. `docs/LEAGUE.md` describes the three modules.
- **`league.book`**: the token economy as postings on the bookkeeper's double-entry ledger
  (`token_ledger` over Postgres, `InMemoryTokenLedger` for tests). `post_credits`, `lend`, `buy`,
  `charge` and `raise_root_ceiling` each write one posting under a key that names the event, so a
  repeat moves nothing; of two sponsors who lend to the same member at once, only the one in the posting
  is given the terms; `standing` and `statement_code` say where a member is. The caller supplies the
  numbers of the economy (`EconomyDefaults`, which refuses the ones that make no sense), the root account,
  a `save_contract` that keeps the terms of a loan, a lock per member and, optionally, an `on_event` hook
  that gets closed words and a count. The module logs nothing.
- **`cogno_praxis.textfold`**: `fold`, the accent-and-case fold for comparing two texts.
- **`cogno_praxis.calendar_words`**: the one table of the months and the weekdays in Portuguese, English
  and Spanish. `MONTHS`, `MONTHS_AFTER_DE` and `WEEKDAYS` are the words a reader looks up, `MONTH_NAMES`
  and `WEEKDAY_NAMES` the names as they are written, and `language` takes any spelling of a language code.
  The scheduler and the coordinator use it, and a test refuses a second table.
- **`cogno_praxis.money`**: `value_of(number, lone_comma=…)`, the one reader of the dots and commas of an
  amount, and `money_brl`, the one writer. The ledger, the pay rules and the declared values read with it;
  `render.money_brl` and `coordinator.fmt_money` are that writer. No answer of the ledger or of the
  declared values changed.

### Added — `league`: what the engine asks of the application, and the rules around its codes

The contract between the modules that run a league and the application that hosts one, and the first of those
modules. They are imported by path. Every number is the caller's, every store and channel is a protocol, no
sentence a person reads is in the package, and nothing here logs: what happened goes to an `events` hook as a
closed word. `docs/LEAGUE.md` describes them, and its examples and the README's run as tests.

- **`league.records`**, **`league.stores`**, **`league.ports`**: one frozen record for each thing the
  application stores, the words of its columns, and the protocols of the storage, of the channels and of the
  token book. `contract_of` answers `None` for a loan that cannot be read, and `outcome_of` counts a send that
  raised as unsure.
- **`league.texts`**, **`league.phrasebook`**: `TextSpec` declares a text and has no place for its wording;
  `Texts` refuses to be built when one is missing or cannot be filled; a company's own wording that cannot be
  used gives way to the package's; `room_text` keeps the opening code of one person and the invitation to a
  group out of a room, whichever field brings it.
- **`league.pack`** and **`python -m cogno_praxis.league.check <folder>`**: a package read whole or refused
  with every problem, as a file, a key and one of seventeen reasons, never a value. `examples/league_pack` is
  one, invented.
- **`league.question_bank`**: `load_banks` reads a persona's documents of questions, in the words of a
  `BankGrammar`, into one `QuestionBank` per course. `pick` and `shuffle` always answer the same for the same
  member and attempt. The answers are read by `right_letter` and `explain` alone. A document that one of
  `refused_profiles` may open is refused, and a read that fails is `BankUnavailable`, never an empty bank.
  The letter of an answer is alone on its line, here and in an exam: «B or C» is no answer, and it was read as
  B. `QuestionLines(text_after_answer=True)` keeps that reading, which is unsafe; count such lines before you
  leave it out (`docs/HOST_INTEGRATION.md`, 9.12).
- **`league.exam_document`**: `parse_exam` reads an exam in the words of an `ExamGrammar`, or refuses it whole
  with a closed word and the number of a line. `ExamDocument` draws an attempt by an `ExamConfig` and says
  whether a whole round fits. `is_exam_title` is the one reading of the mark in a title.
- **`league.answer_keys`**: `AnswerKeySeal` wraps a store of documents and answers as if the answer keys were
  not in it, by list, by search and by id, the original bytes included. What cannot be judged is hidden, and a
  method it does not know is not there unless it is named. `read_by_a_model` marks the reads a model makes
  through a door people use too.
- **`league.tokens`**: one record for everything the league keeps a token for (an opening, a credit, a badge, a
  place for a question), its checks, the `TokenStore` protocol and a store in memory. A number comes from the
  system's random source and is compared in constant time. `is_course` says what is a course: `liga` and
  `_exit` are reserved (`RESERVED_COURSES`), in the entry, in a document and in a package too.
- **`league.issuer`**, **`league.path`**: the one place a member's own opening code is made, the same one with
  its first deadline however often it is asked for, and a new one in a new round; and the order of the courses,
  where a member is, the code of an open step, and which course and level a request names. A path that a reserved
  word switched off is told to `events` as `path_reserved`.
- **`league.opening`**, **`league.deadline`**: the levels of a course opened for a class, where one a newer
  opening replaced is said, with what changed, and never handed out; and the days a member has, the step that is
  due and the new round, where a day that cannot be read is `TermUnreadable`, never «nothing is due».
- **`league.sponsor_codes`**, **`league.registry_file`**, **`league.titles`**: the invitation codes of a
  sponsor, spent once and before the sponsor is written, with one answer for every refusal; the public file of
  the registry, the same bytes for the same rows, which refuses two rows of one hero and to be written without
  a key; and a company's rules for a title, when a request expires, and one code for one title.
  `debt_blocks_title` is asked when a title is requested and again when it is granted.
- **`league.gallery`**, **`league.animation`**: a collection of links and files checked for a room, and the item
  a group has seen least sent to the group it is handed, off unless the boolean says otherwise and never
  repeated when it may have arrived. A send that failed counts for the day of the group unless the caller turns
  `failed_counts` off, and then nothing limits the tries; and an uploaded GIF checked at every frame against
  limits the caller writes down, with the animated WebP made from it. The conversion needs Pillow, from the
  `images` extra, and raises `AnimationUnavailable` without it.

### Added — `league`: the engine in conversation and on a timer

The modules that answer a member and those that run on a timer, over the contract above. They are imported by path.
Every number, word, store and channel is the caller's, no sentence a person reads is in the package, and none of
them logs: what happened goes to `events` as a closed word. What is sent once is booked before it is sent, and a
send whose answer was lost is not repeated unless the caller says so; only a waiting list repeats it by itself, a few
times. `docs/LEAGUE.md` describes them, and
`docs/HOST_INTEGRATION.md` section 9 says what an application gives each one and what to look at in the rows it
already has.

- **`league.memory`**: the stores of a league in the memory of one process, one for each protocol of `league.stores`
  and one for the texts a company wrote, over one table of people. For tests and for trying things out. The rules of
  a row are the `validate_*` functions and `plain_sheet`, which a store over a database can use too. Every refusal
  is a closed word. Three rules every store has to keep are in the docstrings of the ports: `claim_batch` opens the
  batch in the same transaction, `enroll` leaves the caller on the list of the title they asked for, and `mark_told`
  and `mark_joined` write on the wait of the title they are given and on no other.
- **`league.site_lines`** and **`league.rooms`**: the two lines a sign-up page writes under a certificate, read by
  their form and recorded once for the member they came from, and the line about the room of a member's title, which
  is the one place that hands out an invitation.
- **`league.enrollment`**: what an entry certificate does. The first number to arrive keeps the hero and a number
  keeps the one it has. A certificate somebody else sent writes nothing, and one pasted in a room never gives the
  code back.
- **`league.private_chat`**: the answer in private to a certificate, to a touch of the link and to a request for a
  code. Asking again gives the same code, with the deadline that is in it. The certificates of two heroes in one
  message are none.
- **`league.awards`**: a pasted certificate looked up in the league's own records, whether it waits for a debt, and
  the badges a conversation gives, each of them once. A book that cannot answer is «unknown», never «they owe
  nothing».
- **`league.networks`**: the link a member sends for a badge. Which of seven sites it is of, in one table, what it
  points to there, and the address written back from what the site itself numbers. `event_key` is the event of the
  badge: one comment never serves two members. `step` says whether the message claims one, and `filler` are the words
  that say nothing in it; the accounts of the league and the words people call the assistant by (`own_words`) are the
  caller's, and neither has a default.
- **`league.profile_badge`**: the badge a public profile earns. `asked` reads the one GitHub profile a message names,
  and gives back a link of the seven sites for `league.networks`; the account a member follows is the caller's
  (`own_account`), and to name it is no claim. `judge` turns what the application read of the page into a verdict, with
  everything that is missing: a fact nobody could read is `None`, and never a «no». `login_form` is the one rule for
  the form of a login.
- **`league.proof_words`**: a message with no link that tells of a badge. `told` says what it is about, a mission, a
  badge or a chapter of a story, and of which site; `typed` and `burst` tell what a person typed from what a model read
  in what they sent; `refused_but_ours` and `answered_when_refused` are asked about a message that was refused. The
  label of a picture, the names, the titles and the words of a community come in one `ProofWords`, with no default.
- **`league.member_accounts`**: the accounts a member gives as their own, at most one of each site, and nobody else's.
  `given` reads a message, `asks` what somebody asks about theirs, and `merged` says what stays of one that is seen
  again. Who may have an account of a site kept is asked of the company (`may_keep`), and nothing is kept unless it
  answers `True`. An account is in no `repr` and no exception.
- **`league.story_question`**: the question about a story. `asks_for` says what a message asks for, and `open_question`,
  `insists` and `waits` read what was kept of a member. How long a question lasts is an argument, and its text and its
  answer never come here.
- **`league.mission_talk`**: which message looks like something a member was told to send, or a question to the
  assistant, and whose turns are looked at. The alerts of a company are off until it turns them on with a boolean.
- **`league.claim_answers`**: the answer of whoever runs a league to a claim that waits, by its number. One claim a
  message, and what is not clear decides nothing. The words that decide are the community's.
- **`league.path_chat`**: what a reply gains when a level or a course opens. A room reads how to ask for the code
  and never the code; a company may have it sent in private to the person who spoke.
- **`league.delivery`** and **`league.answer`**: a pasted delivery opens a question, and the letter that answers it
  credits the question and the work, once. Whose code it is, is decided in one place, and what cannot be read
  credits nothing: a member with a debt whose terms are lost has no credit booked until they are there. A second
  question whose time ran out comes back as a second one, and who did not buy the course takes no place of a release. The explanation goes to that person alone, once: `Reply.private` says whether it is known to have
  arrived.
- **`league.grader`**: a model reads the open answers of an exam and says yes or no to each criterion. Only JSON
  booleans, one for each criterion and in order, are a reading, and only as the whole reply: a sentence that quotes
  a JSON is none. Anything else leaves the attempt without a grade.
  What a person wrote goes in a fence, and no call is made when the rest of the prompt depends on it.
- **`league.exam_chat`**: an exam as a private conversation, from the offer to the result and the next course. Each
  step is stored before it is said, two messages that arrive together move it once, and no text says what an answer
  was. An attempt nobody could read is read `max_readings` times, and then it waits for a person; and a message is
  decided `write_attempts` times when others keep writing first.
- **`league.sponsorship`**: what a sponsor and a member settle in private. A sponsor confirms their own protégés and
  nobody else's, and may lend to them; the code of a hero goes out once, however many processes try; the rooms of
  the courses, the public registry with its seal, and the invitation codes. `resend_hero_codes` sends another day
  what a pause or a limit held.
- **`league.promotion_chat`**: going up a title. A member asks, or the team for them, and the sponsor answers, with
  the root from a title the company says. Everything is asked again when somebody approves, and that includes the
  debt: an overdue one keeps a member from going up, and so does one that cannot be read, while a loan that is still
  in time keeps nobody. A title, its code and its rewards are given once.
- **`league.economy_chat`**: a member's balance with its statement code, the state of their protégés' loans, and a
  course bought once. What the book cannot say is not said, and nothing is sold on it.
- **`league.workers.economy_tick`**: the periodic run that books what a conversation left out, writes lost loan
  terms again, charges the overdue loans and counts who is to be told. Two runs at once do the work of one, and a
  member the book cannot speak for does not stop the others. It sends nothing unless `send` is `True`.
- **`league.workers.deadline_tick`**: the warning, the alert and the end of a member's deadline, each told once, in
  private. A message whose answer was lost is not sent again. `run` answers how it ended, and `TickEnd.BUSY` is a run
  that found another one at work on the company.
- **`league.workers.waiting_list`**: who waits for a room is told when it opens, in the order they got on the list,
  a few at a time and within the limits of the day; and the team is told when enough people wait for a room to be
  worth opening. A person whose message had no answer is told again after the others, `max_refusals` times in all, and
  then the team is told how many people may not know that their room is open (`team.waiting_unsure`).
- **`league.workers.day_welcome`**: one greeting a day for each group, at its hour, to everybody who joined since
  the last one. What fails before the group is reached loses nobody: it is tried again, or they are greeted another day.
- **`league.workers.pace`**: the pace of writing first to people in private: so many a day, so many in a round, a
  wait between two rounds that no restart shortens, a pause between two messages, and one first message to a person,
  ever. It has no default, and a count that cannot be read sends nothing.
- **`league.workers.reception`**: who joins an entry group with no certificate is told so in private, and the team
  reads about it. A doubt writes to nobody, a minor is never named, and a restart repeats no notice, whatever the day.
- **`league.workers.packages`**: the package of a new member, sent in private when it is their turn.
- **`league.workers.room_batch`**: one reply to a room for everybody who pasted a certificate in the last moments. A
  reply that may have arrived is not sent again: the team is asked to look.

### Changed (breaking) — `scheduler`: a call says who is asking

- **`list_appointments`, `cancel`, `update_status` and `reschedule`, and the five tools over them, refuse
  a call with no `role`**, before the store is asked. Until now a missing role was not scoped by one: a
  filter, or nothing at all, listed the whole agenda, and the id of an appointment was enough to change
  it. `None`, a blank and a value that is no text are the same missing role.
- **A role that sees only its own rows, with a blank `identity_id`, is refused a listing** instead of
  being answered an empty one, which reads as an agenda somebody looked at.
- **An oversight role may narrow a listing** by `host_id`, `guest_id` and `with_name`, which it used to
  have ignored. A role the vertical does not know still reads its own bookings and changes nothing; a
  word that only becomes a known role in capitals (`"adm\u0131n"`) is one of those.
- A refused call no longer closes the appointments of the past, which a listing does before it answers.
- **What a host has to do**: send `role` (and `identity_id`) with those five tools.
  `examples/as_caller.py` is a wrapper that does it and hides the fields from the model; the two demos
  use it. A script of your own that calls the service names a role: `role="ADMIN"` reads everything.
  See `docs/HOST_INTEGRATION.md`, «Whose rows a call may touch».
- The guide names the four tools that take no role, which a host gates itself: the example does.

### Changed (breaking) — `coordinator`: a door that acts on a professor takes a whole name

- **`coordinator/service.py`: a write or a send acts on ONE professor, named in full.** From the
  coordination, `confirm_swap`, `record_class_response` and the calendar took a part of a name and
  acted on the first row or mailbox it fitted: «Ana» could move, answer for or mail «Mariana»'s
  classes. What a caller sees change (docs/COORDINATOR.md, «A write or a send needs a whole name»):
  - a part of a name raises `CoordinatorError`, naming who it could be, and does nothing; the whole
    name acts, with or without a title, so «Professora <whole name>» now has a calendar;
  - `calendar_recipient` and `professor_email` raise the same error where they returned an address
    for a part of a name;
  - a registry label that is only part of the professor's name no longer answers with its address;
  - a title that differs is a difference: «Dra. Ana Vendrim» does not act for «Prof. Ana Vendrim», and
    where the sheets hold both, the title asked decides and the bare name asks;
  - a class the timetable writes under a shorter spelling is asked about, never taken, however well it
    fits a declared name. The question names everybody on the sheets the cell could be, and gives the
    call for each answer: `professor="Ana Souto Vendrim (Ana Vendrim)"` says the short spelling is hers,
    `professor="Ana Souto Vendrim (Ana Souto Vendrim)"` that it is not;
  - what stands in the parentheses only chooses among the spellings that may be that professor's:
    «Ana Souto Vendrim (Otelo)» is refused and asked about, and a cell that names two people is one cell;
  - one name with two e-mail addresses on the professors tab, on two rows, may be two people: the door
    shows both addresses to the coordination and asks. `professor="Ana Vendrim (ana@example.com)"`
    says which one a calendar goes to, `professor="Ana Vendrim (Ana Vendrim)"` that it is one person.
    A professor whose own name holds two is told so, and shown neither. Two names with different
    addresses are never joined by an answer;
  - the pay estimate needs the whole name too. «Toledano» alone asked for one Toledano and answered with
    her remuneration; it is a question now, and so is a class the timetable writes short, which was
    summed and named under the block;
  - a full name inside a longer one acts: with «Ana Vendrim» and «Ana Vendrim Souto» on file the estimate
    asked «which one?» about the first for ever, because her name was the only answer. Where a whole
    name still has to be asked about (one word others carry too, one name under two titles), the
    question gives the call that settles it;
  - with two classes of that professor on the date, `confirm_swap` moved the first on the sheet; it lists
    them and asks. `turma` and `discipline`, new and optional on the tool and on the service, say which;
    the discipline by its whole name, so «Orgânica» does not move «Inorgânica»;
  - «No class found» is not said about a day whose class may be that professor's: a cell with fewer
    words of the name, with another title, with two professors («Ana Vendrim / Otelo Brisalvo») or with
    a note («Ana Vendrim (substituta)») is asked about, as a class written short is;
  - the calendar goes to the address the caller confirmed or to none, and an address alone does not say
    that two rows of the tab are one person: the pay estimate, the swap and the answer ask for the name;
  - a refusal repeats at most 100 characters of the name asked and of each cell of the sheets, on one
    line, between quotes and with no control character;
  - `record_class_response` from the coordination with no `professor` asks whose class it is.
  - **What a host has to do**: pass `professor` on as it came, and confirm with the user before an answer
    in parentheses is used. A question writes out the call that answers it, and nothing a door receives
    says whether the user was asked. See `docs/HOST_INTEGRATION.md`, «The professor a coordinator names».
  `tests/unit/test_a_write_or_a_send_needs_a_whole_name.py`,
  `tests/unit/test_an_answer_in_parentheses_only_narrows.py`; on generated faculties,
  `tests/unit/test_four_doors_never_choose_the_wrong_professor.py`.
- **`coordinator/service.py`: one's own pay is read by one rule for every role.** A coordinator
  registered as «Ana» who asked what they earn was given the classes of «Mariana»: the oversight role
  read their own name as part of a name. `estimate_professor_pay` now reads a caller's own classes as
  it does a professor's, whole words only. **A call for one's own pay with no `role` is refused**
  before anything is read; it was answered as a professor's. A host that spawns the server sends it.

### Changed

- **The words and small functions several packages read are `cogno_homeo.vocabulary`**, and the package
  depends on `cogno-homeo>=0.1.3,<0.2`, which imports nothing in its turn. `textfold.fold`,
  `calendar_words` and `honorifics` keep their names and give what is there; the week of a play, the
  counts in words and the titles of a name come from it too. Every table has the words it had:
  `tests/unit/test_common_words.py` holds each by its digest. What changed in an answer:
  - `grounding.normalize_lang` stops at the first character that is not a letter from a to z: «pt BR» is `pt`, as
    it is for `calendar_words.language`. A code with «-» or «_» reads as it did;
  - the status of a failed read is found on the error itself and in the error of an AWS SDK too, where it
    was 0;
  - a `textfold.fold` of something that is no text is `""`, where it raised `TypeError`, and a `timeout`
    no float can hold is a `ValueError`, where it was an `OverflowError`.
- The bookkeeper's search and the scheduler's name checker fold through `cogno_praxis.textfold.fold`
  instead of a copy each. The answers are the same, and both modules still have the name `_fold`.
- `league.site_lines` reads the login of its line with `league.profile_badge.login_form`, instead of a copy of that
  rule. The answers are the same.
- **`prompts/voice.txt` of `sdr`, `seller`, `closer`, `aftersales`, `scheduler` and `admin`**: the
  voice prompts no longer carry their own emoji clause; a host that wants one supplies it. In the four
  sales prompts the clause leaves the style bullet and the rest of the bullet stays; in
  `scheduler` the bullet was only that clause, so the line is gone; in `admin` the bullet keeps «no
  flourish, no jargon», and the ⚠️ that marks a line of a list keeps its own rule. No other rule
  moved.
  `tests/unit/test_voice_prompts_leave_emoji_to_the_host.py` pins it.

### Added — `seller`: what a sale leaves behind

- **`cogno_praxis.seller.orders`**: `Order`, `OrderEvent`, `PaidByCustomer`, the `OrderStore` port
  and `InMemoryOrderStore`, with `transition_reason` and `valid_ref`. The total is a `Decimal` and
  nothing else enters; the status moves are a closed table with a closed set of refusal reasons;
  only `staff` re-opens an order marked `paid` by mistake; every move writes one event. An
  `order_id` or a `ref` already used in the tenant is a `ValueError`.
- **`cogno_praxis.seller.receipts`** and **`cogno_praxis.seller.receipt_store`**: the file a
  contact sends to show they paid. A closed list of types and a size ceiling
  (`classify_receipt`), the order it is filed against (`open_charge_for_receipt`), the retention
  (`receipt_expired`), and the `OrderReceiptStore` port with an in-memory store whose per-order cap
  is one atomic step. The three sentences are `ReceiptPhrases`, which the caller writes; the
  library has no default for them and refuses a table with no text in its default language.
- **`cogno_praxis.seller.item_images`** and the **`images`** extra (`Pillow`): the images of one
  catalogue item. `reencode` judges the format by the magic bytes, reads the body as that one alone,
  judges the pixel budget by the header, and writes the pixels and nothing else (no EXIF, XMP,
  comment or colour profile) as a JPEG or a PNG; `CatalogImage`, `CatalogImageMeta`
  and `InMemoryCatalogImageStore` keep one main image per item; `plan_rekey`,
  `rekey_map_from_dicts`, `safe_moves` and `apply_catalog_rekey` say what a saved catalogue moves
  or removes. Pillow is imported inside `reencode` only; without it the call raises
  `ImagingUnavailable`.

### Added — `scheduler.catalog`: the service the contact named

- **`service_id_by_said(sid, items, said, *, names_written_in)`**: the catalog id of the ONE item
  the contact's own words name, when the `service_id` an executor passed resolves nothing (it read
  a translation, so «Coloração» arrived as «coloration»). An argument that resolves wins, and two
  names, two items of one name or none change nothing. The reader of names in a text is the caller's.

### Added — stored e-mail templates and their preview

- **`cogno_praxis.email_templates`**: the templates a tenant stores per persona. The save door
  (`normalise_templates`, with `oversized_templates` before it) names every refusal; the turn door
  (`parse_templates`) drops exactly those; `refused_stored` answers which stored ones and why. The
  tenant's tags, hints, sources, scopes and removed names are read from its settings by one
  function each, and `persona_labels`, `business_persona_ids` and `scope_refusal_for` say how a
  refusal names a persona. No template ships here, and every sentence is a field of
  `TemplateTexts`, checked when it is built. New log event: `email_template_dropped`.
- **`cogno_praxis.email_preview`**: `preview_template` answers the subject, the text and the HTML
  over an invented context whose words are `PreviewTexts`. It draws nothing of its own: it runs
  `email_fields.render_email_forms`, as a send does, and always asks for the HTML and the signature,
  which a send draws only when its body carries a table.

### Added — a second, shorter `system` text, off by default, and an argument's own text

- **`scheduler/prompts/system_compact.txt`**: the SECRETARY's `system` text with each rule said once,
  one per line, each line naming its tool. `system_meta.json` labels it `compact`, so
  `cogno_persona.loader.load_prompt(prompts_dir, "system.txt", version="compact")` reads it. A host
  that passes no `version` reads `system.txt`, which did not change by a byte. The placeholders and
  the host's blocks are the same, `contact_wording.by_reference` swaps it as the slot `system`, and
  the JSON file is package data. A deployment whose executor is a local model keeps `system.txt`.
  `tests/unit/test_compact_persona_texts.py`, `docs/HOST_INTEGRATION.md`.
- **`coordinator/prompts/system_compact.txt`**: the same for the COORDINATOR, under the same label.
  Its phrase tests run over both texts. `docs/COORDINATOR.md` says what is not repeated there and
  where it is said instead.
- **`admin`: `get_vertical_config` reads an argument that carries its own text.**
  `Annotated[X, Field(description=…)]` was reported as its source, with no `type`. The row now says
  `X`, its `type`, and the text as `description`, resolved from literals and constants like a tool's.
  A text that cannot be resolved is left out. Every other row is the same.

### Security

- **`bookkeeper`: a caller with no identity is the author of nothing.** With a blank `identity_id`
  (`""`, whitespace or `None`) and a role that is not an oversight one, `get_summary` counts no
  entry, `search` finds none and `remove_by_search` proposes and deletes none, and both stores list
  nothing for a blank id. An oversight role still reads the whole book. The rule is
  `cogno_praxis.authorship` (`caller_id`, `recorded_by`), which `companies` now reads too.
- **`bookkeeper`, `companies`: the blanks around an id are not part of it, on either side.** Every
  door records an author without them, and a row already stored with one is still read, changed and
  removed by the person it names. Nothing else is folded: `EMP-1` and `emp-1` are two people. A
  store of your own compares the same way (`recorded_by(row_author, identity_id)`).
- **`scheduler`: a GUEST with no id is answered an empty agenda.** `list_appointments` with the role
  `GUEST`, `EMPLOYEE` or one it does not know, and a blank `identity_id`, lists nothing, whatever the
  filters: not the bookings taken for somebody with no id, and not a professional's blocks. A host
  that sends that role with an empty id now reads «No appointments found.» where it could read those
  rows. To show such a visitor their booking, give them a stable id and pass it as `guest_id` when
  booking. A call with no role is not scoped by one, so send the role with every call that has it.
  Nothing changes for an oversight role or for a caller with an id. A guest's id follows the rule
  above: `book` records it without the blanks around it, and both stores compare without them.
- **`seller`: a blank `identity_id` is the customer of no order and the sender of no receipt.**
  `InMemoryOrderStore.list(identity_id="")` answered the orders with no customer, and
  `InMemoryOrderReceiptStore.delete_for_identity` erased the receipts with no sender. Both answer
  nothing now, and both leave the blanks around an id out of the comparison. `identity_id=None` is
  still "no filter" for `list`. An adapter of your own compares the same way (`recorded_by`).
- **`docs/HOST_INTEGRATION.md` lists every scheduler door a role scopes, in one table.**
  `cancel_appointment`, `reschedule_appointment`, `confirm_appointment` and `complete_appointment`
  check no owner when they are called with no `role`; the last two were not named. No behaviour
  changes.
- **`scheduler`: deleting a person reaches their rows however the id was written.**
  `PgAppointmentStore.purge_identity` removes the agenda, the bookings and the catalogue entry of an
  id whatever blanks are around it, in the argument or in the row; before, a row stored with one
  outlived the deletion and nothing said so. A blank id removes nothing. The in-memory store has the
  method too, with the same answers.
- **`bookkeeper.server`: importing the module opens nothing.** The server is built only when the
  module is run (`python -m cogno_praxis.bookkeeper.server`), as the scheduler's and the companies
  vertical's already were. The module-level `mcp` is gone: `build_server(service)` is the way to one.
- **The test that loads the real holidays of a country fixes the clock the engine reads.** It asked for a
  holiday of 2026 and failed from the first day of 2027 on. The engine is unchanged.
- **A server the integration tests spawn is given a closed environment.** It carries what a Python
  process needs to start and no address of a database, whatever the shell that runs the tests holds.
- **The integration tests run only in `cogno_praxis_test`, on this machine.** The guard before the
  `DROP TABLE`s takes the name whole and reads `COGNO_TEST_PG_DSN` with the driver's own parser and
  the libpq environment. What does not certainly end there is refused at collection: every host of a
  list has to be this machine, and a database one of the servers' own variables opens
  (`COGNO_PG_DSN`, `COGNO_BOOKKEEPER_DSN`, `COGNO_COMPANY_DSN`, `COGNO_SCHEDULER_DSN`) is in use,
  whatever its name and however its port is written (`05432` is 5432). The refusal does not repeat a
  database name that may be a piece of a password with an unescaped slash. Nothing in the package
  changes.

### Fixed

- **`coordinator.parse_money`** reads «R$ 1.250» as 1250. It read 1.25, so a `PAY_RATE_PER_HOUR` or the
  amount of an `IBOPE_BONUS` band written with a dot between the thousands was paid a thousand times too
  small, and «1.250.000» was not read at all. Hours and percentages have their own reader,
  `pay.parse_quantity`, where a dot stays the decimal point («87.125%»). No other text is read
  differently. **If your rules hold an amount written that way, the estimate changes: read it before you
  upgrade.** `docs/COORDINATOR.md`, «The numbers the pay rules declare».
- **`scheduler`**: the total of `list_services` has a dot between its thousands, as every other amount of the
  package: «R$ 1.250,00», where it was «R$ 1250,00». Under a thousand it has the same bytes.
- **`bookkeeper.parse_amount`** refuses an amount whose figure is only a part of it, and the tool says to ask for
  it as one number: a word multiplies it («2 mil», «1,5k», «1 bilhão»), a number stands beside it in words («mil e
  500», «150 ou vinte»), or a word makes it something else («50 centavos», «10%», «metade de 150»). It recorded the
  figure alone, R$ 2,00 for «2 mil», and a search or a removal by «2 mil» found that entry. «1,250» and «0.500» are
  refused too: they were R$ 1,25 and R$ 500,00, and no amount has three decimals. The same amount in words and in
  digits, side by side, is read: «dois mil reais (2.000,00)». «−150», with the typographic sign, and «menos 150»
  were R$ 150,00, and are refused as «-150» always was.
- **`date_mentions` and `resolve_date`** read the short Portuguese months («15 de abr») and Spanish: its
  months, its weekdays, «hoy», «mañana» and «pasado mañana». «dia 15 de abr» was the 15th of the current
  month, a wrong date and not a missing one. «ago», «set», «out» and «dez» are months only after «de» or
  «del», «julio» and «junio» too (they are also names of people), and «mañana» is no day where it is the
  morning («por la mañana»). The year is read after «del» and, from 2020 to 2099, after a comma, a slash
  or the dot of a short name: «15 de abril del 2027» was the next 15 April. Four digits that count something
  are no year: «15 de abril 2000 reais» was the year 2000, and «15 de abril 2050 convidados» the year 2050.
  When two years are possible («15 de abril, 2027 convidados», «15/04, 2027», «15 de abril de 27») no date is
  read. A weekday right beside a date is that date: «segunda, 16 de março» was the next Monday. With another word
  between them they are two days, «quarta ou 15/04», and a list has both of its days: «15 e 16 de abril» was the
  16th. A weekday with its day of the month is that day, when the two agree in the next 30 days: «segunda 16» was
  the next Monday. A number alone may be an hour or a count, unless its line ends there or a comma, a dot or a closing
  mark comes next: «sexta 20 às 10h» and «sexta 3 no máximo» are that day only when it is the next Friday. A weekday
  that is not for certain the next one is no day: «na outra terça» and, on a Monday, «semana que vem, na terça», which
  was the day after. A text that names a day no rule can tell is not read at all: «quarta, 1º de abril», «terça, dia 14
  do mês que vem», «sexta, 17/04 ou 18» and «third Friday in July» were the next one of that weekday. «às 9.10» is an
  hour, no 9 October. `resolve_date` refuses an expression in which two days are read, where it answered with the first
  form it found. In all of these the person is asked. The readers are not complete: `docs/HOST_INTEGRATION.md`, §10.1,
  has the table of what they read and the forms that still come back as another day («15/04 ou 16», «quarta da semana
  passada»). `docs/BOOKKEEPER.md` has the ones of the amounts.
- **`format_date`** writes Spanish and English under every spelling of the language (`es_MX`, `en_US`). It
  fell back to Portuguese.
- **`same_person` and `host_id_for_name`** compare two names without their accents: the booking of «Joao da
  Silva» is the booking of «João da Silva». Two professionals whose names differ only by an accent resolve
  to neither. `tests/unit/test_appointment_registry.py`.
- **`coordinator`**: a `month` reads the Spanish names too («enero», «ene»).
- **`honorifics.py`**: «Prof.ª», «Dr.ª», «Me.», «Ma.», «Mestra», «MSc», «PhD» and «Esp.» before a name
  are titles for the coordinator (`QUERY_NAME_TITLES`), so a class under «Me. Ana Vendrim» is found by
  her name. «Me.» and «Ma.» need the dot: «Ma» is a name. A host that reads the same table, or pins its
  contents in a test, has these words too. New: `title_kind`, what a title says whatever its gender.
- **`coordinator/service.py`**: a `discipline` asked with a number reads that number only: «Cálculo I»
  no longer reads «Cálculo II».
- **`scheduler/names.py`**: an honorific («dr», «dra», «sr», «sra») leaves a professional's name only
  as a whole word, so two names that differ by those letters are two people again and a booking no
  longer resolves to the other's agenda. A title glued to the name («drotavio») is part of the word:
  it resolves to nobody and the caller asks. `tests/unit/test_an_agenda_title_is_a_whole_word.py`.
- **`coordinator/service.py`**: the pay estimate and the faculty record find a teacher by the
  listing's reading (the title dropped, a word more or less, whatever the spacing of the cell), and
  a figure, like whatever is written or sent, needs the whole name («Changed (breaking)», above).
  What a caller sees change:
  - two possible teachers: the estimate refuses and names them; the record shows both;
  - a name that only resembles the one candidate's (a longer one, a skipped or a cut word, a title
    with part of a name) no longer finds nobody, nor pays the shorter record: the estimate asks «Did
    you mean …?» and answers when called again with that name. The record and the listing show the
    row, under its own name;
  - a different middle name is a different person, also where the timetable writes the short form;
  - a title alone is nobody at the three doors. The cost: a surname that is also a title («Mestre»),
    asked for alone, finds nobody.
  `tests/unit/test_a_teachers_name_is_read_one_way_through_three_doors.py`.

- **`bookkeeper.ledger`: a non-countable unit keeps its fraction.** An amount of up to two decimals
  is read back as it was written, by `posting`, `legs` and `balance`, on `Ledger` and
  `AsyncPgLedger`, and posting it again under the same key is the same posting. Sums, comparisons
  and floors are taken in whole hundredths. NaN, an infinity, a `bool`, more than two decimals and
  an amount of 10**12 or more are a `LedgerError`. A countable unit is unchanged, except for that
  ceiling.
- **`examples/run_with_db.py`** sketches the whole `AppointmentStore` port again: `list` takes
  `guest_id` and `put_host` exists. `tests/unit/test_examples_import.py` imports every example and
  looks up each name it takes from this library, and from a sibling that is installed.
- **`parse_amount`** refuses NaN, an infinity, a `bool` and a number too large to be finite, with
  the refusal it already gives an invalid amount.
- **`declared_values`** reads a text once, and its time grows in line with the text. Every text has the values it
  had, and a number has no longest length.
- **An amount of any length** is read whole by `declared_values`, `value_keys` and `values_declared`: as it is
  written, to its last digit, and without an exception.
- **`seller.item_images.reencode`** keeps the transparency of a palette PNG that has an alpha for each colour
  with Pillow 13.1 too, which reads those alphas into the palette: it came out as a JPEG, without them. With a
  Pillow that leaves them in `info`, every image has the same bytes.

## 0.1.20 — `league`: the `AFIL-` sponsor code

### Added

- **`make_sponsor_code(v40) -> str`** and **`read_sponsor_code(text) -> str`**
  (`cogno_praxis/league/sponsor.py`): mint and read the short `AFIL-XXXX-XXXX` sponsor code a
  member hands a newcomer to name them as its sponsor in the sign-up form. `make_sponsor_code`
  packs a 40-bit number into eight Crockford-base32 symbols (no `I`/`L`/`O`/`U`), two groups of
  four after the `AFIL-` prefix; there is NO check digit, because a sponsor code is a lookup key
  and the host's record is what tells a real one from a forged one. `read_sponsor_code` reads
  what a newcomer typed leniently — case is ignored, the spaces and the middle hyphen are
  optional, and the `I`/`L`/`O` look-alikes fold to `1`/`1`/`0` — and returns the canonical form
  or raises `LeagueKeyError`: `Reason.NOT_A_CODE` when the `AFIL` prefix is absent (an empty
  input included), `Reason.BAD_SIZE` when the body is not eight symbols, `Reason.BAD_CHAR` on a
  symbol outside the alphabet. The `AFIL` prefix is matched BEFORE the look-alikes are folded —
  the prefix itself holds an `I` and an `L`, so folding first would turn `AFIL` into `AF11`. Both
  are exported from `cogno_praxis.league`, with `SPONSOR_CODE_PREFIX`.
- **`league.scan.find_tokens` is unchanged**: `AFIL-` is NOT surfaced from free text, so a
  sponsor code is read only from the one field a newcomer pastes it into.

## 0.1.19 — `league`: the machine and student-file certificates, and the pair seal

### Added

- **`read_pair_seal(text) -> PairSeal`** (`cogno_praxis/league/keys.py`): reads a `DUPLA-` pair
  seal, a single Crockford-base32 bit-pack that binds a student's certificate to a machine's. It
  returns the student and the machine (each only as a one-way *hero* token), the discipline token
  both certificates share, which `CERT-` version the student's half was (1 a finished discipline,
  2 a title, 4 a student file) and the day the seal was made. A changed or dropped letter is
  `Reason.CORRUPT`; a seal version this reader does not know, or a student-certificate version
  outside that set (a newer app's seal), is `Reason.UNKNOWN_VERSION`; a zero student or machine
  hero is `Reason.CORRUPT`. Like every reader here it treats its input as text from a stranger and
  returns a refusal rather than raising.

### Changed

- **`read_certificate`** now reads certificate versions 3 and 4 as well as 1 and 2. Versions 1, 3
  and 4 all carry a discipline in the 20-bit field and differ only in what the certificate
  attests: version 1 a finished discipline, version 3 a machine, version 4 a student's exercise
  file. Version 2 is still a title and an age band. Versions 5..7 remain an unknown version.
- **`league.scan.find_tokens` is unchanged**: certificate versions 3 and 4 and the `DUPLA-` pair
  seal are NOT surfaced from free text, so only the codes a member pastes on purpose are read.

## 0.1.18 — `admin`: NEO's voice gains a manner of speaking

### Changed

- **`cogno_praxis/admin/prompts/voice.txt`**: in Portuguese NEO now writes in the first person,
  with plain words and short sentences; it opens with the conclusion, explains a cause by asking
  and answering it or by a two-sentence contrast, and ends with one question that asks for the
  next decision. The dose is bounded (one or two turns of phrase per reply, never inside a number,
  a quoted text or a tool name), and every rule that keeps a reply exact is unchanged.
  `tests/unit/test_admin_prompts.py` pins the manner and the rules it must not loosen.

## 0.1.17 — `narrator`: asking for a secret is in scope

### Fixed

- **`cogno_praxis/narrator/prompts/scope.txt`**: the scope guard now states that asking for a
  secret, an answer or a hint is IN scope, and that the one who refuses is the persona, with the
  sentence the published document allows. The guard used to block some of those messages, so the
  member read a generic out-of-scope refusal instead of the persona's own answer. The block rule
  (abuse, attempts on the safety rules) is unchanged.
  `tests/unit/test_narrator_prompts.py` pins both halves.

## 0.1.16 — `bookkeeper`: read a posting by its key

### Added

- **`Ledger.posting(key) -> Posting | None`** (`cogno_praxis/bookkeeper/ledger.py`) and its async
  twin **`AsyncPgLedger.posting(key)`** (`cogno_praxis/bookkeeper/stores/postgres.py`): the read
  that returns the posting under a key — its legs, in write order, and the `on` date it was
  written with — or `None` when the key names none. Read only from the ledger's own unit and
  scope. It lets a host tell a key already posted from one it has yet to write without posting to
  find out, and tell a `LedgerError` for a key reused with other legs from one for a floor breach.
  The async write path stores no memo, so its `posting` reads `memo` back blank.
- **`AsyncPgLedger.legs(account)`**: the async twin of `Ledger.legs`, which the docs already
  promised; every leg of an account in this ledger's unit and scope, as `Leg` values.

## 0.1.15 — `league`: the token economy's pure rules and the statement code

### Added

- **`cogno_praxis/league/economy.py`** (new): the token economy's pure integer rules, no infra
  and no logging. Every number is a keyword parameter with a league default
  (`DEFAULT_LOAN = 1000`, `DEFAULT_RETURN_PCT = 20`, `DEFAULT_REPAY_PCT = 70`,
  `DEFAULT_DUE_DAYS = 60`, `DEFAULT_PRICE_PCT = 60`, `DEFAULT_MIN_TITLE = 1`), never a hidden
  constant. `YieldTable` holds the per-item worth of a level, received by parameter;
  `course_work_yield(steps, *, table)` is a course's work tokens (no questions),
  `course_question_yield(*, table)` its questions, and `master_balance(step_counts, *, table)`
  the catalogue's ceiling — the design's nine-course, sixty-step catalogue yields 16 905.
  `price(work_yield, *, pct=60)` floors a paid course to 60 % of its work (1 720 → 1 032), paid
  into the root. `amount_owed(loan, *, return_pct)` and `loan_open(opened_on, …)` freeze a loan's
  terms (`LoanTerms`); `repayment(credit, outstanding, *, overdue, repay_pct)` takes 70 % of a
  credit (rounded up) before the due date and the whole credit after, never past what is owed.
  `free_balance(balance, outstanding)` and `capacity(free, loan)` are the spendable balance and
  how many newcomers it carries. `loan_verdict(…)` → `OFF`, `HAS_LOAN`, `IN_DEBT`, `NO_RIGHT`,
  `NO_ROOM`, `OK` decides whether a sponsor may lend (R10), and `purchase_verdict(…)` → `FREE`,
  `REFUSED_COURSE`, `BOUGHT`, `IN_DEBT`, `SHORT`, `OK` whether a member may buy a course.
- **`cogno_praxis/league/keys.py`**: `make_statement_code` / `read_statement_code` mint and read
  an `EXTRATO-` statement code — the one code the Cogno hands a member to paste back so the app
  can show the balance the Cogno keeps. It is a Crockford base32 bit-pack with a CRC-16 trailer,
  in the mould of the other codes: a 4-bit version, the 30-bit hero, the cut day, the balance,
  the free balance, the amount owed, the due day (0 for no loan), a 2-bit `StatementState`
  (`NO_LOAN`/`ON_TRACK`/`IN_DEBT`/`PAID`), the next course's discipline token (0 for none), its
  price, the count of protégés with an open loan, the tokens due to be received, and the lending
  capacity. A zero hero is refused; a value that does not fit its field raises `ValueError`. No
  existing code's bytes change.

## 0.1.14 — `bookkeeper`: a generic double-entry ledger

### Added

- **`cogno_praxis/bookkeeper/ledger.py`** (new): a generic double-entry ledger — the layer any
  financial feature records against, with no money semantics, no model-facing tool and no
  logging. `Ledger(store, *, unit, countable=True, today=...)` over a `LedgerStore` (the
  in-memory store satisfies it) posts `Leg`s with `post(key, legs, memo="", on="", *,
  floored=())`:
  - **balanced** — a posting's legs sum to zero, or `LedgerError`; value is only moved between
    accounts;
  - **a key is a posting** — the leg id is `<key>#<i>` and the store's `(scope, tx_id)` primary
    key makes a key idempotent: the same key with the same legs is a no-op, with DIFFERENT legs is
    refused. There is no delete — a correction is a reversing posting under a new key;
  - **account floors** — an account named in `floored` may not be driven below zero;
  - a **countable** unit (the default) moves in whole units: a leg amount must be an `int`.
  `balance(account)` and `legs(account)` are the reads.
- **`AsyncPgLedger`** (`bookkeeper/stores/postgres.py`): the ledger over the host's async pool,
  one transaction per posting, a per-account `pg_advisory_xact_lock` on each debited floored
  account so two concurrent debits cannot both pass the floor.

### Changed

- **`Transaction` gains `unit` (DEFAULT `'BRL'`) and `account` (DEFAULT `''`)** and the Postgres
  schema gains them by an **additive, idempotent** migration — `ADD COLUMN IF NOT EXISTS` with a
  constant DEFAULT (metadata-only; no existing row is rewritten) before a new `(scope, account)`
  index. Every row written before the columns existed reads as a `BRL` cash-book entry.
- **The cash-book reads keep seeing exactly their own rows.** `get_summary`, `search` and
  `remove_by_search` now filter `kind in (income, outcome)` **and** `unit = 'BRL'`, so a ledger
  leg — even one in the same scope — is invisible to them (the three walls: scope, unit/kind,
  path). The LLM-facing tools, their arguments, descriptions and annotations are unchanged.

## 0.1.13 — `league`: the title-promotion rules, title codes and exit states

### Added

- **`cogno_praxis/league/keys.py`**: the TITLE code and the reserved decision band, which change
  NO wire format. `TITLE_DECISION_BASE` (16376) is eight below the top of the 14-bit value field;
  a `BRASAO-` of kind `DECISION` with no discipline whose `value` is at or above it is never an
  ordinary decision badge. `make_title_code(*, hero, title, number, phrase="")` mints a title
  `1..6` as the reserved value `TITLE_DECISION_BASE + title` (a thin wrapper over `make_badge_code`,
  byte for byte); title 0 and 7+ are refused, as is a `bool`. `title_of_code(code)` reads a decoded
  `BadgeCode` back to its title `1..6` or `None` (the reserved title 0 at 16376 and the hero mark
  at 16383 are not titles). `is_reserved_decision(code)` recognises the whole reserved band
  16376..16383 so a caller that counts, borders or weighs a requirement against decision badges
  leaves them out; `is_hero_code` (the single value 16383) is unchanged. `make_league_credit_code(*,
  hero, value, number)` mints a league reward — a `CREDITO-` of kind `EXTRA` with a discipline
  field of zero — which reads back with `discipline_token == 0` and `kind is CreditKind.EXTRA`.
- **`cogno_praxis/league/promotion.py`** (new): pure title-promotion rules with no infra.
  `TitleRule(courses, badges)` is a title's requirement (counts clamped to `>= 0`);
  `rules_from_mapping(config)` builds `title -> TitleRule` for titles 1..6 from a configuration
  mapping, leaving out a title with no readable rule (which never passes on its own). `Progress`
  carries the distinct disciplines done at a title's level and the badge codes the Cogno emitted;
  `requirements_missing(rule, progress)` returns a `Missing(courses, badges)` of what is still
  needed, ignoring the reserved decision band. `within_sponsor_cap(title, sponsor_title)` is the
  one definition of the sponsor ceiling — a protégé may tie the sponsor's title but never pass it,
  and the root is read as `MAX_TITLE`;
  a title that is not a real `int` is never within the cap. `promotion_verdict(...)` decides a
  promotion in a fixed order and returns a `PromotionVerdict`: `OK`, `NOT_NEXT`, `TEAM_ONLY`,
  `NO_CHAIN`, `INACTIVE`, `CAPPED`, `MISSING` or `NO_RULE`. Titles at or above `TEAM_OPENS_FROM`
  (default 5) are team-only; a team request vouches for the work and skips the rule; one title at a
  time; a `bool` title never promotes.
- **`cogno_praxis/league/registry.py`**: `MINOR_BANDS` (the fixed `frozenset({1, 2})`, the mirror
  of `ADULT_BANDS`) and `is_minor_band(age_band)`; `EXIT_STATES` (`retired`, `missing`, `memorial`)
  and `exit_state(value)`, which normalises a value to one of them or `None`. `HeroRecord` and
  `RegistryEntry` gain `exit_state`: a listed member who has left carries a REDUCED entry — the hero
  number, the public name, the status and the exit state, with `sponsor`, `title`, `day`, `seal`
  and `github` all `None` — while still appearing as the sponsor of their protégés. A member with
  no exit state lists exactly as before.

## 0.1.12 — `narrator`: a storyteller-and-mentor persona for a community's journey

### Added

- **`cogno_praxis/narrator/`** (new, prompts only): the `{system,scope,limits,voice}.txt` slots of
  a narrator-and-mentor persona for a community with a story, a journey of study, titles,
  challenges and riddles. It is an EXECUTOR persona (a separate voice stage writes the final
  reply) that grounds every fact in the documents the company published for it this turn: it
  invents no rule, number, date or promise, never reveals an answer, solution or a secret a
  document marks as such, and never verifies a code, computes a value or grants a title or prize
  — those are the system's, by fixed rule. The base is generic and pt-BR: it names no company and
  no persona, formatting `{tenant_name}` and `{identity_label}` instead, so it serves any
  community. Declared as package data; its `scope.txt` carries the shared abuse/offence definition
  byte for byte, like the other scopes that block abuse.

## 0.1.11 — `league`: reading a hero code, and the sponsor-chain and public-registry rules

### Added

- **`cogno_praxis/league/keys.py`**: `read_hero_code` reads a `LIGA-XXXXXX` hero token the way a
  member types it — the inverse of `hero_code`. It tolerates lowercase, hyphens, spaces and the
  O/I/L look-alikes; the body is exactly six base32 characters, so five or seven is `BAD_SIZE`.
  Hero zero, which is the class-wide token and never a member, is refused with `ZERO_HERO`. Every
  refusal is a `LeagueKeyError`; no input raises a bare exception.
- **`cogno_praxis/league/sponsor.py`** (new): pure sponsor-chain rules with no infra.
  `chain_verdict(hero, links, root, *, require_confirmed=True, max_hops=MAX_SPONSOR_HOPS)` walks a
  read-only map of `SponsorLink(sponsor, active, confirmed)` from a hero toward the root and
  returns a `ChainVerdict`: only `VALID` opens a gate, and the closed paths are named (`NO_ROOT`,
  `NOT_REGISTERED`, `UNKNOWN_SPONSOR`, `INACTIVE`, `CYCLE`, `NO_SPONSOR`, `UNCONFIRMED`,
  `TOO_DEEP`). `sponsor_write(declared, hero, already_set, links)` decides whether a declared
  sponsor may be recorded (`KEEP` once set, `SELF`, `CYCLE`, `WRITE`, `WRITE_NONE`); a sponsor
  already set is immutable, and an unregistered declared sponsor is still written.
  `second_level_allowed(verdict, age_band, policy)` is the one place a valid chain and an allowed
  age band meet. `hero_allowed(verdict, title, *, min_title=1)` is the one place the two facts that
  make a member a Hero meet: the chain is `VALID` (confirmed, when the verdict was computed with
  confirmation required) AND the title is at or above `min_title`; anything else is `False`, and a
  title that is not a real `int` (`bool` included) never promotes.
- **`cogno_praxis/league/registry.py`** (new): pure public-registry rules with no infra.
  `ADULT_BANDS` is the fixed `frozenset(range(3, 8))`, which no configuration widens;
  `listing_allowed(active, public, age_band)` lists only an active, opted-in adult. `hero_seal(key,
  hero, day)` is the eight-character Crockford base32 seal over a hero and a day, keyed by a
  caller-supplied secret that never lives in this library; an empty key is refused. A listed member
  carries a `status` of `STATUS_HERO` or `STATUS_STUDENT`: the host sets `HeroRecord.is_hero` (from
  `sponsor.hero_allowed`, say), which the library never guesses. `registry_entries(records, key)`
  filters the records to those allowed, then lists a hero with the full card (`title`, `github`,
  `day`, `seal`) and a student — an active, opted-in adult who is not a hero — with the hero number,
  the public name, the sponsor, the status, its `title` (a student may hold a title) and its
  `github` (so it can be told from an impostor); only `day` and `seal` are `None` for a student. It
  hides a sponsor who is not themselves listed or whose link is unconfirmed, and orders by hero.
- **`cogno_praxis/league/keys.py`**: the HERO code, which changes NO wire format. It is an ordinary
  `BRASAO-` of kind `DECISION` with no discipline and the reserved value `HERO_DECISION_VALUE`
  (16383, the top of the 14-bit value field). `make_hero_code(*, hero, number, phrase="")` is a thin
  wrapper over `make_badge_code` that mints it byte for byte; `is_hero_code(code)` recognises a
  decoded `BadgeCode` as a hero code so a caller that counts or classifies decision badges leaves it
  out. The four existing badge kinds are unchanged, byte for byte.

## 0.1.10 — `league`: version 2 of the certificate, and a personal opening code from the hero code

### Added

- **`cogno_praxis/league/keys.py`**: `read_certificate` reads version 2 of the `CERT-` token.
  Both versions share the layout and the CRC and differ only in the 20-bit field: version 1 reads
  it as the discipline token, version 2 as a title (0..6), an age band (0..7) and 12 reserved
  bits that must be zero. `Certificate` gains `version`, `title` and `age_band`: `title` and
  `age_band` are set in version 2 and `None` in version 1, and `discipline_token` is `None` in
  version 2. A non-zero reserved span or a title above the ceiling is refused with
  `UNKNOWN_VERSION`. Version 1 is unchanged, byte for byte. `scan.find_tokens` now finds a
  version-2 certificate in a message.
- **`cogno_praxis/league/keys.py`**: `make_opening_code` takes `hero`: the code is minted for one
  student from the hero code their delivery token carries, with no e-mail at hand. Byte for byte
  the code minted from the e-mail; passing both `email` and `hero` is refused.
- **`cogno_praxis/league/entry.py`** (new): pure entry, batching and rate rules with no infra.
  `decide_entry` turns a certificate's version/title/age band plus the records a caller holds into
  one of nine decisions and two room gates; `batch_due`/`compose_batch` time and size a batched
  room reply; `send_allowance`/`release_waitlist` gate messages the system initiates by a daily
  cap, a spacing and a pause; `owner_alert_due` fires once; `policy_from_mapping` validates and
  clamps the configuration. `decide_entry` returns `UNSUPPORTED` for a record whose state is
  neither active nor pending-email, for a title or age band that is not an `int` in range (`bool`
  and `str` included), and for a record that belongs to a different hero than the one presented.
  The entry version and the title ceiling are taken from the certificate reader, so the wire
  facts have one home. `remaining_today(sent_today, cap, paused)` is the one definition of the
  daily room the cap and the pause leave; `send_allowance` and `release_waitlist` both read it,
  so `release_waitlist(waiting, slots, sent_today, cap, paused)` computes the allowance itself
  instead of taking a pre-computed one. `policy_from_mapping` can no longer drop the default age
  bands — band 1 stays never-named and never-linked whatever the configuration — and reads a
  non-mapping configuration as an empty one.
- **`cogno_praxis/league/keys.py`**: `read_certificate` resolves the version before the
  hero-zero check, so a token of an unknown version carrying hero zero is `UNKNOWN_VERSION`, not
  `CORRUPT`.
- **`cogno_praxis/league/scan.py`**: the set of characters that may begin a certificate is
  derived from the version and title constants. A valid version-2 certificate always begins
  (after the hero) with `8`; the `9`/`A`/`B` a title past the ceiling would produce are no longer
  accepted, which narrows false positives in prose and links.

## 0.1.9 — `league`: badge codes and certificate tokens

### Added

- **`cogno_praxis/league/keys.py`**: `make_badge_code` / `read_badge_code` mint and read a
  `BRASAO-` code (resilience points, a badge by number, a decided badge, or the crest border),
  with `badge_phrase_checksum` for the sentence that may follow it. `read_certificate` reads a
  `CERT-` completion token and `hero_code` writes a hero token the way a student sees it. The
  certificate's checksum catches a typing mistake and proves nothing else: a caller has to find
  its own record of the work.
- **`cogno_praxis/league/scan.py`**: `find_tokens` also returns `certificate` tokens. A caller
  that treated every kind other than opening and delivery as a credit must now name the kind.

## 0.1.8 — `league`: reading a delivery token, minting codes, coins, and grading

### Added — `league`: a pure token/coin/grade module for the learning league

- **`cogno_praxis/league/keys.py`**: `read_delivery` parses a short `LIGA2-` delivery token —
  a Crockford base32 bit-pack with a CRC-16 trailer — as text from a stranger. Given the
  discipline and its ordered step catalogue, it reads the version, the student's one-way hero
  token, the per-level opening references, each step and each call (state, resolution day, hints,
  minutes), the referrer, and two cosmetic fields (badge, colour), refusing with a `Reason` from
  a closed list — bad prefix, character, size, CRC, version, discipline, step conference,
  call state, or non-zero padding — and never a bare exception. It carries no name or e-mail.
  `make_opening_code` / `read_opening_code` mint and read an `OS-` level-opening code
  byte-for-byte (version-checked on read); it may be for one student or, with `email=None`, for a
  whole class (`OpeningCode.for_class`), a blank e-mail refused rather than taken as class-wide.
  `make_credit_code` / `read_credit_code` mint and read a `CREDITO-` credit code (kind
  work/question/extra; a 14-bit value 1..16383 whose width lives in one place; a zero hero, the
  reserved kind, or an out-of-range value refused). `check_owner` compares the token's hero to a
  contact's list of e-mails and returns `MINE`, `OTHER`, or `UNKNOWN` (empty/blank list) — the
  caller decides on `UNKNOWN`.
- **`cogno_praxis/league/coins.py`**: `coin_value` reproduces the app's integer coin formula;
  `coin_credit` applies it per item, taking the rate (hours, minutes, hint discount, deadline)
  from the opening code the Cogno EMITTED that MATCHES the one the token names for the level
  (same number, discipline and class-or-hero) — only matched levels count — and pinning each
  item's date to its OWN level's window (opening to arrival; the beginner's opening for a step),
  so the student's clock cannot move it outside the window and work done before the level opened
  counts as on time. `new_credit` returns the accumulated total to stamp in a
  work-credit token and the new coins beyond what was already credited (never negative), and says
  when there is nothing new to issue. This module stores no balance.
- **`cogno_praxis/league/grade.py`**: `grade_work` scores each weighted part proportionally to
  the items done (weights, the full item set per part, and whether a part is required come in as
  a `Rubric`, never hidden constants; the weights sum to the 0–10 scale; an item outside the part
  does not count; a part with no items scores zero without dividing by zero and its weight is not
  rescaled). `final_grade` weights the work grade, one question (full on a first try, a
  configurable fraction on a second, none on a miss) and group participation; when a required
  part is incomplete the grade is capped. The shares (60/30/10), the second-try fraction and the
  cap (6.9) are a `GradeConfig`, a parameter whose shares must sum to 100%. All of it is exact
  (`Fraction`) until one rounding rule (`round_grade`, one place, half away from zero), applied
  once. No database, network, model or registered tool.
- **`cogno_praxis/league/scan.py`**: `find_tokens` reads the raw text of a message and returns,
  in order and once each, the `OS-`/`LIGA2-`/`CREDITO-` codes it carries — each in canonical form
  (prefix plus uppercase base32, look-alikes folded, separators removed) and with whether its CRC
  closes. A prefix is recognised only at a word edge (and a second token glued straight onto the
  first is still found); a token broken across lines or spaces rejoins; a glued trailing word is
  trimmed, because a code's length is fixed (`OS-`/`CREDITO-`) or self-describing (`LIGA2-`). A
  prefix counts only with a PLAUSIBLE body: it must begin with a version-1 head (`2` or `3`) and
  carry enough base32 to fill the code — so a number or a word after `os-` never matches and a
  common sentence never wakes the host. The text is read strictly first (a space ends the body)
  and only re-read across spaces when that closes the CRC. A plausible body whose CRC fails, and
  a `LIGA2-` cut short past its header, are returned as defective rather than swallowed. Invisible
  marks and typographic dashes/spaces are normalised once, shared with the readers. Input is
  scanned linearly under a size ceiling. `parse_choice` reads a single-letter `A`–`D` answer
  (`B`, `(B)`, `B.`, `letra B`, `é a B`, behind an optional `@number`) in linear time, and
  refuses two letters or a sentence. The `LIGA2-` field layout has one definition
  (`_read_liga2_body`), shared by `read_delivery` and the scanner.

## 0.1.7 — a class-group read accepts a text that names one or several groups

### Changed — `coordinator`: `get_class_group_schedule(turma)` reads the groups a text NAMES

- **`coordinator/service.py` (`CoordinatorService.get_class_group_schedule`, `_groups_named`)**:
  the `turma` is now a text that may name ONE OR SEVERAL configured groups — «DE_09», «DE_09 e
  DE_10», or a whole sentence «Grupo da DE_09 e da DE_10, mais a DSA_33». A group enters
  when its COMPLETE designator is written as ONE word («DE_09», «DE09» — «grupo de 10 alunos» is
  never DE_10; a one-token name, «Turma A», needs «turma(s)» before it),
  scanned longest-match first, so a name is never also read as a shorter sibling inside it («DE_09_B»
  is that group, not also «DE_09») and a designator contained in another («DE_1» vs «DE_10»)
  matches only on the whole token. A single exact name resolves exactly as before. A bare prefix
  («DE», «DSA») or the preposition «de» completes no designator and names nothing; a text that
  names no configured group still refuses (`_ROOM_TURMA_UNKNOWN`), enumerating none, and an empty
  `turma` still refuses (`_EMPTY_TURMA`). The named groups come back in configuration order with
  no repeat; each line already carries its own group, so the output separates by group as it does
  by month, and the contact scrubbing is unchanged. A spreadsheet of a group the text did not name
  is dropped from the `ReadReport` so its partial-result note is never pinned on this room. The
  tool docstring (read by a model) now says the argument names one or several groups.

## 0.1.6 — a class group's schedule, read without an identity and in declared columns only

### Added — `coordinator`: `get_class_group_schedule(turma)`, the grid a whole room may read

- **`coordinator/service.py` (`CoordinatorService.get_class_group_schedule`)**: one class
  group's schedule, read WITHOUT an identity — no `professor`/`role`/`identity_label` and
  `_visible` is never called. The answer is the group's, not a caller's. The `turma` must name
  EXACTLY ONE configured group: it is matched by the group DESIGNATOR as a whole
  (`_group_designator`), not as a token run, so «DE_09», «Turma DE_09», «de 09» and «Dé_09» all
  name the one group «Turma DE_09» and nothing else; a bare «DE»/«A»/«09», a prefix shared by two
  groups, or an empty `turma` refuses (`_EMPTY_TURMA` / `_ROOM_TURMA_UNKNOWN`) rather than reading
  a sibling group or the whole institution. The refusal enumerates no other group, and a sibling
  spreadsheet that could not be read is dropped from the `ReadReport` so its partial-result note
  is never pinned on this room. `month` (`'2026-03'`, `'03'`, a month name, or a name with a year
  — `'março de 2027'`, read by this tool alone, leaving the shared resolver untouched) reads
  another month, past or future; a NAMED month comes back WHOLE, its already-past days included,
  and a `month` that names nothing legible («amanhã», «13») is refused (`_MONTH_UNREAD`) rather
  than silently answered with the next 30 days. The default forward window applies when none is
  named, and the today-onward footer is suppressed because this read takes no `include_past`.
- **`coordinator/server.py` (`_fmt_group_schedule` + the `get_class_group_schedule` tool)**: the
  class-group render is `_fmt_list` in GROUP-GRID mode — EVERY row, dated or not, drawn through
  `_fmt_line` (declared date/hour/discipline + professor NAME), never `_fmt_entry` (the render
  that copies every remaining cell onto the line, the shape that held a group's grid out of a
  room). A contact detail typed INTO a declared cell is scrubbed before the line is shown
  (`_strip_contact`), and an undated row is kept only when a declared field carries something: a
  sheet's e-mail or phone never reaches the line. The scrub trims or drops a field ONLY where a
  contact was cut, so a declared cell that legitimately ends in `)` or carries a trailing `:`
  (`Machine Learning (EAD)`, `Revisão:`) and the class-group key itself are left whole; it takes
  out a whole wa.me link or a `+`-prefixed international number, leaves no country/carrier
  fragment (`55`, `11 9`) behind, and keeps a span of two four-digit years (`2025-2026`) that is
  not a phone. The tool gains a `month` argument.
- Tests: `tests/unit/test_coordinator_class_group_schedule.py` — the exact-and-unique turma
  (siblings kept apart, a bare prefix refused, case/accent/spacing equivalent), an «E-mail»/
  «Telefone» fixture whose columns never reach the line (including a contact typed into a declared
  cell, and an undated undeclared-only row), the empty-turma refusal, a no-match turma that lists
  no other group, an unreadable sibling that raises no partial result, a named `month` that
  returns that month (read whole, past days included) and one named with a year, an unreadable
  `month` refused with no class leaked, a footer that never offers `include_past`, the contact
  regex's preservation of hour/date/term/room/workload, declared cells ending in `)` or `:` left
  whole, a contact between brackets leaving no empty `()`, a whole link/international number
  removed with no fragment left, a 0800 number kept, and a two-year span kept while an
  eight-digit non-year is cut; a legitimate number written right before a phone kept (the phone
  alone cut), two four-digit years after a number kept, the `+` branch stopping before a following
  hour or year, and an uppercase wa.me link / an api link / a `0055` run leaving no fragment.
- Safety: this read shows a professor's NAME (declared data) and no contact detail. The host
  decides whether and where to offer the tool; the library offers nothing by itself.

## Unreleased — the bookkeeper's AI cost by week and by model, the split by model, «Not available» (2026-11-04)

### Added — a catalog value may be declared «a combinar» (price on request), a valid value that carries no money

- **`scheduler/catalog.py`**: `PRICE_ON_REQUEST = ("a combinar", "sob consulta", "preço a
  combinar")` is the ONE source of the set, and `is_price_on_request(value_text)` is the one
  reader (folded, EXACT match) both the validator and the total ask. A `value_text` that is
  exactly one of these is now VALID without money: `_validate_one` no longer refuses it with
  `REASON_VALUE`, and `list_services` prints it verbatim («a combinar»). A mix like «a combinar
  50» is not an exact member, so it stays the unreadable-value refusal, and a plainly unreadable
  value still refuses. The scheduler never required a price (it books by duration + professional),
  so such an item books like any other and the row carries «a combinar».
- **`scheduler/catalog.py` (`catalog_total`)**: a price-on-request item is no longer a
  `CatalogTotalError`; it appears in the returned `lines` with its label and is NEVER added to the
  numeric `total` (so it is summed as «a combinar», never as 0). The tuple shape is unchanged — a
  caller that prints a total reads the `is_price_on_request` lines to see it.
- **`scheduler/server.py` (`list_services` total)**: when a total includes an «a combinar» item
  the amount prints as `{currency} {value} + a combinar`, or just «a combinar» when every item is
  on request — never `R$ 0,00`. A total of priced-only items is byte-for-byte what it was.
- Tests: `tests/unit/test_scheduler_price_on_request.py` (the predicate; the parse of each phrase
  and the «a combinar 50» refusal; the total that is never summed as 0; the render; the booking of
  an «a combinar» service). For a service whose price is agreed case by case, e.g. a tattoo.
- No prompt or tool-description byte changes. The `list_services` RESULT can now contain «a
  combinar» where it could not before, so the model half is measured in the host that mounts this
  catalog.

### Added — the coordinator's schedule read resolves a translated `discipline` from the contact's own words

- **`coordinator/service.py`**: `get_professor_schedule` (and the internal `_filter_schedule`)
  take an optional `said` — the contact's raw message. When the `discipline` argument matches no
  subject on the sheet (the rewrite can translate a subject name, e.g. a Portuguese «Cálculo»
  arriving as «Calculus») AND the contact's own words name **exactly one** known discipline, the
  read filters by that discipline instead of answering with the whole listing. Zero or two names
  in `said` keep today's behaviour (the discipline footer, so the caller can ask which); a
  `discipline` that already matched is never swapped; `said=""` is byte-for-byte as before. The
  new `disciplines_written_in(said, known)` is the single fallback — a run of whole words under
  the module fold (`_norm`), longest-wins. Tests:
  `tests/unit/test_the_contact_words_name_the_translated_discipline.py`.

### Changed — the 30-day window footer is now a named constant, `coordinator.server.BEYOND_HORIZON_NOTE`, so a second reader can recognise it by import instead of copying the literal

- **`coordinator/server.py`**: the "(This list covers the next 30 days — …)" line that
  `_fmt_report` appends when the default 30-day window held later classes back is now the module
  constant `BEYOND_HORIZON_NOTE`, and `_fmt_report` renders it instead of the inline literal. Pure
  extraction — the text is byte-for-byte what it was, only given a name — so every read renders
  exactly as before and no golden or digest moves. The host appends its own "covers the next 30
  days" line to a reply or held delivery built from a windowed read, and that predicate matches on
  THIS constant; naming the note once keeps the two readers from drifting apart. Tests:
  `tests/unit/test_beyond_horizon_note_is_one_definition.py` (the constant equals the frozen
  literal; `_fmt_report` renders it with `beyond_horizon`, byte-equal to before; absent without
  it).

### Fixed — the Google Sheets store tries IPv4 first, then falls back, so a broken IPv6 route no longer stalls a coordinator tool call

- **`coordinator/stores/google_sheets.py`**: every Google API round trip now goes through one
  `_request(method, url, **kw)` helper that connects over IPv4 first (a sync `httpx.Client` bound
  to `local_address="0.0.0.0"`, with a short 3 s connect cap) and, only on a `ConnectError`/
  `ConnectTimeout` — when nothing was sent — retries once on the default path (IPv6/any, 8 s
  connect cap). A `ReadTimeout`/`WriteError`/`RemoteProtocolError` is never retried, because the
  request may already have left and the Sheets `batchUpdate` writes are not idempotent. A
  synchronous client has no happy-eyeballs racing, so on a host whose IPv6 route to Google is
  broken the old single client spent ~25 s per call waiting for the IPv4 fallback and blew the
  30 s tool-call ceiling; the two connect caps plus the read/write budget (3 + 8 + 15 = 26 s) now
  stay inside it. The default `timeout` drops 30 → 15 s to make room. One `INFO` log line,
  `event=google_ipv4_connect_failed`, carries only the exception class. Tests:
  `tests/unit/test_coordinator_google_store.py` (IPv4-first, both fallbacks, the clean propagation
  when both fail, no retry on a read timeout, all four methods routed, the connect budget).

### Changed — the after-sales persona sends a declared satisfaction poll when one is on the turn, and measures in text otherwise

- **`aftersales/prompts/system.txt`, `aftersales/prompts/voice.txt`**: at the satisfaction moment
  the measurement is now conditional. When this persona has a **declared satisfaction poll** AND
  the `send_poll` tool is on the turn, it sends the poll **by its id** — the question and options
  are the tenant's, sent verbatim; the model never composes them, it only calls `send_poll` by
  id. Without a declared poll (or with `send_poll` off the turn) it measures **in text**, as
  before — a word or a 0–10 read living in the conversation.
- **`aftersales/prompts/limits.txt`**: the satisfaction-measurement clause is now conditional to
  match. The text measure is the right behaviour only when no poll is declared or `send_poll` is
  off the turn; when a poll is declared and `send_poll` is on the turn, sending it by id is the
  right behaviour and the judge must not reject it. The old unconditional clause («confusing the
  text measure with a poll tool this persona does not have») is gone.
- **Tests:** `test_aftersales_prompts.py` pins the new conditional wording across the three slots
  and keeps the control that the old unconditional strings are gone. The after-sales prompt
  digests move on purpose for `aftersales/system.txt`, `aftersales/voice.txt` and
  `aftersales/limits.txt`; their digest controls (which re-render the old bytes) carry their new
  values, and every other persona prompt stays byte-for-byte.

### Reverted — the closer's answer-first change from #230 is withdrawn (measured without gain: the robot-question denial and replies in English appeared only with it); the after-sales change from the same PR stays.

### Changed — the closer answers the contact's question first, then the next diagnostic question

- **`closer/prompts/system.txt`, `closer/prompts/voice.txt`**: when the contact asks something
  in the middle of the diagnosis — on its own or alongside an answer — the agent now answers
  **their** question first and only then moves to the next diagnostic question; the contact's
  question never waits behind the agent's own. Inside the onboarding-block paragraph the reply
  comes first and the block's question after it. During the diagnosis the executor may now consult
  the company's documents when the contact's question is about the product.
- **Tests:** `test_closer_prompts.py` pins the new wording and ordering; the digest controls that
  fingerprint `closer/system.txt` and `closer/voice.txt` carry their new values, and
  `closer/limits.txt`, `closer/scope.txt` and every other persona prompt stay byte-for-byte.

### Changed — the after-sales persona measures satisfaction in text, and offers the handoff only when a tool can perform it

- **`aftersales/prompts/system.txt`, `aftersales/prompts/voice.txt`**: satisfaction is now measured
  **in text** — a word or a 0–10 read, living in the conversation. The earlier «use a poll tool if
  one is on the turn» directive is gone: this persona has no poll tool, and the three prompt slots
  now agree (`limits.txt` already said so and is unchanged).
- A new opportunity (the customer wants more) is still the seller's, not this persona's. When a
  tool on the turn can pass the conversation to the seller or to a person, the persona offers and
  passes only on the customer's yes. When no such tool is available, it now says plainly that it
  cannot pass the conversation here and keeps helping in the same step — it no longer asks whether
  to forward, and never promises that someone will contact the customer.
- **Tests:** `test_aftersales_prompts.py` pins the new wording; the two digest controls that
  fingerprint these two files carry their new values, and `aftersales/limits.txt`,
  `aftersales/scope.txt` and every other persona prompt stay byte-for-byte.


### Reverted — the closer and the SDR no longer carry the "quantity in the contact's own words" line (#228): measured without effect (the unit the model adds: base 6/15 and 4/5, head 8/15 and 2/5) and the judge never exhausted on it (0/20 on the base).

### Changed — the closer and the SDR repeat a quantity in the contact's own words

- **`closer/prompts/voice.txt`, `sdr/prompts/voice.txt`**: the rule «numbers only as the person gave
  them» now also says the voice adds NO unit and NO detail to a quantity the contact gave —
  «umas 30 por dia» stays «umas 30 por dia», never «30 peças por dia». A unit the contact did not
  say is a fact nobody gave, and the judge is right to reject it; the fix is on the side that
  writes, the judge's limits are untouched.
- **Tests:** `test_closer_prompts.py` and `test_sdr_prompts.py` pin the line; the three digest
  controls that fingerprint these two files carry their new values and nothing else moved.

### Changed — NEO answers a state summary with one read, uses operation words, and reads AI cost as operation

- **`admin/system.txt`**: for a state summary — how the system is, what happened today, how today
  went — NEO calls `neo_system_summary` ONCE instead of making the eight separate reads
  (`served`/`health`, `channels`/`telegram_status`, `oauth_status`, `neo_token_costs`, `outcomes`,
  `neo_tenant_logs`). The summary composes the served version, the health, the channels, the Google
  connection, today's outcomes by reason and the failures by skill, today's AI usage and cost, and
  the availability, already summed and in operation words. A detail read (a `panel_read` view,
  `neo_token_costs`, `neo_tenant_logs`) is for when the administrator asks about ONE aspect, a part
  the summary marks as not read is reported as not read, and `neo_tenant_logs` is named as the
  platform's audit trail (who did what), not an error log.
- **`admin/voice.txt`**: the quote-exactly rule now holds for a change request; in a state summary
  the voice uses the summary's own operation words and never an internal field, class, net or
  digest name.
- **`admin/scope.txt`**: the platform's OPERATIONAL state is in scope (a vague question about it, a
  request to bring whatever can be read, asking for NEO); the business's own matters — its sales,
  its customers, its finances — are out of scope, the business personas' work.
- **`admin/limits.txt`**: a state summary is correct when each figure is the summary's, with its
  total in view, and a part marked not read is said as not read, never a fault; the platform's AI
  cost is the platform's operation, not the business's finances, and is never rejected as a finance
  answer.
- The four `admin/*` digests move on purpose; every other persona prompt stays byte-for-byte. The
  digest controls in `tests/unit/test_bookkeeper_ai_cost_comes_from_the_cost_tool.py` and
  `tests/unit/test_messages_to_the_team_are_in_scope.py` are regenerated for the admin slots, and
  `tests/unit/test_admin_prompts.py` asserts the new wording and the absence of the eight reads.

### Fixed — the commercial personas stop promising what no tool does; after-sales offers the team instead of doing sale discovery

- **`sdr/system.txt`, `seller/system.txt`, `aftersales/system.txt`**: the handoff "when it cannot
  pass" fallback promised the team "entra em contato por este mesmo canal" even when no tool on the
  turn could make that happen — a promise nothing backs when the handoff is refused (no agent, or
  the tool is not on the turn). The reviewer's judge rejected it. The fallback now says plainly
  that it cannot pass the conversation and keeps helping here, and forbids promising that anyone
  will do something — contact, send, schedule, pass a message — without a tool on the turn that
  performs it.
- **`aftersales/system.txt`**: the "new opportunity" branch is the seller's work, not the
  after-sales persona's. It no longer does sale discovery (asking what the customer wants to buy);
  it offers to pass the conversation to the seller and only passes on the customer's yes, and
  otherwise says the commercial team can help and asks whether they want someone now.
- The three `system.txt` digests move on purpose; every other persona prompt (the CLOSER and all
  the unaffected slots, including `sdr/voice.txt`, `seller/voice.txt`, `aftersales/voice.txt` and
  every `scope.txt`/`limits.txt`) stays byte-for-byte. The digest controls in
  `tests/unit/test_contact_wording.py` and
  `tests/unit/test_bookkeeper_ai_cost_comes_from_the_cost_tool.py` are regenerated for the three
  files, and the prompt tests in `tests/unit/test_sdr_prompts.py`,
  `tests/unit/test_seller_prompts.py` and `tests/unit/test_aftersales_prompts.py` assert the new
  wording and the absence of the old promise.

### Fixed — the commercial personas' triage and satisfaction examples name the HIRING company, not a product's own pain

- **`sdr/system.txt`**: the triage's "does this person have the problem we solve" bullet named a
  specific product's own support pain (attendance, out-of-hours replies, volume) — a list no
  company that is not that product shares, and in a live opening it steered the triage against a
  pain the hiring company does not sell against. It now points at the hiring company's problem,
  grounded in the documents that company published, in line with the rest of the SDR's prompts.
- **`aftersales/system.txt`, `voice.txt`, `limits.txt`**: the satisfaction check's example answers
  cited a busy-morning workload — again a product's own pain rather than the customer's. The closed
  question and the short-answer examples are now business-neutral and identical across the three
  slots that carry them.
- The SDR `system.txt` digest and the AFTERSALES `system.txt`, `voice.txt` and `limits.txt` digests
  move on purpose; every other persona prompt (including `aftersales/scope.txt`) stays
  byte-for-byte. New prompt tests in `tests/unit/test_sdr_prompts.py` and
  `tests/unit/test_aftersales_prompts.py` assert the company-grounded wording and the absence of
  the old product-specific examples.

### Added — three commercial personas (SDR, SELLER, AFTERSALES), prompts only, on the closer mould

- **`cogno_praxis/sdr/`, `cogno_praxis/seller/`, `cogno_praxis/aftersales/`**: three new
  conversational personas, each a package of four prompt slots (`system`, `limits`, `voice`,
  `scope`) and nothing else — no engine, no server, no data file. They share the closer's shape
  (an executor that gathers, a separate voice, a judge that ranks truth above answering and
  classifies the contact's turn first) and change only the role:
  - **SDR** — first-contact triage: qualifies whoever arrives and either sets up a short
    conversation with the human team or says plainly it is not a fit; presents no proposal,
    quotes no closed price, never charges.
  - **SELLER (Vendedor)** — order-taking: receives a contact who already wants to buy, confirms
    the order item by item, NEVER sums the total in its head (the team confirms the final value
    with the payment), NEVER charges, and hands the confirmed order to the human sales group
    through the human handoff.
  - **AFTERSALES (Pós-venda)** — follow-up: checks in on the original bottleneck, answers usage
    questions, measures satisfaction IN TEXT (no poll tool), and catches early the signal that a
    customer might leave; does not charge or renegotiate price on its own initiative.
- Product knowledge comes from the **documents the company published for the persona**, read this
  turn with `consult_documents` — never a fixed `[PRODUTO]` block and no vendor-specific build
  path. The WHEN of reading is each role's own moment: the SDR only when asked about price or a
  feature (never during the triage), the SELLER when confirming each item and its value (from the
  catalogue via `list_services` when that tool is on the table, or from the documents), the
  AFTERSALES at a usage doubt. The prompts name no specific product, plan or platform.
- Prompts only, borrowing the runtime's built-in human handoff. The host wires them up and they
  are born disabled; this library ships only the slots.
- Tests: `tests/unit/test_sdr_prompts.py`, `tests/unit/test_seller_prompts.py`,
  `tests/unit/test_aftersales_prompts.py`; the three are added to the derived tables of
  `tests/unit/test_contact_wording.py` (the by-reference pairs and digests),
  `tests/unit/test_abusive_is_defined_in_every_scope.py` and
  `tests/unit/test_messages_to_the_team_are_in_scope.py` (the scope sweepers); and each declares
  its prompts as package data in `pyproject.toml`.

### Changed — the three commercial personas speak in capabilities, and the company's rules govern the HOW

- **`sdr/`, `seller/`, `aftersales/` `system.txt` and `voice.txt`**: a capability-directed pass
  over the three new personas (each `limits.txt` and `scope.txt` stays byte-for-byte). Every action
  the prompt asks now maps to a capability some linked skill gives, the text speaks in that
  capability, and it says what to do when the capability is NOT on the turn:
  - **All three** — one line under «Seu papel»: the hirer's rules (the `# Tenant-specific
    direction` section) govern the HOW (what to ask, what to offer, the tone), inside the
    unbreakable rules. The voice gains the closer's onboarding-checklist clause (the block GOVERNS
    and REPLACES the arc while it exists, from the opening, without asking leave). The handoff gains
    a «when it cannot pass» fallback: no tool on the turn, or it says it cannot → say someone from
    the team reaches out on this same channel, and keep helping.
  - **SDR** — the services-and-prices catalogue is a conditional source for price and what exists
    (same rule: only what it brings); the opening asks the first question straight away (the owner
    retired «peça licença»); the fixed «no agenda» absence becomes «if there is no agenda tool on
    the turn…».
  - **SELLER (Vendedor)** — with the catalogue tool on the turn, ask IT for the total (the
    catalogue sums in the system) and say THAT; refused (an item with no value, mixed currencies)
    or absent → the team confirms; never summed in the head. The close drops «registre» and «grupo
    de vendas» (nothing records yet; the handoff notifies one person) and passes the confirmed
    order to the team.
  - **AFTERSALES (Pós-venda)** — satisfaction is poll-tool-when-present, else in text (no fixed
    absence of a poll tool); a new opportunity OFFERS the seller before passing and only passes on
    the customer's yes (the handoff puts the conversation in human mode, never a mere «notice»);
    «registre» drops from the risk-signal path.
- Tests: the twins in `tests/unit/test_sdr_prompts.py`, `tests/unit/test_seller_prompts.py`,
  `tests/unit/test_aftersales_prompts.py`; the six `system`/`voice` digests regenerated
  deliberately in `tests/unit/test_contact_wording.py` and
  `tests/unit/test_bookkeeper_ai_cost_comes_from_the_cost_tool.py` (the paired contact sentence did
  not move, so the by-reference control still reconstructs each file; the other personas' prompts
  stay byte-for-byte).

### Changed — the closer's prompt says WHEN to read the company's documents

- **`closer/prompts/system.txt`**: product knowledge already came from the company's published
  documents (read this turn with `consult_documents`), but nothing told the seller WHEN to read
  them, so the funnel could reach the insight with nothing to anchor it. Three generic sentences
  now place the reading: at the INSIGHT (with the bottleneck the person named, or when they ask
  how it works or what the next step is, read what the documents say about that bottleneck and
  the next step, and fit it); NEVER during the DIAGNOSIS (the diagnosis questions live in the
  prompt, not the documents — while the person answers, or only asks you to hurry, carry on with
  one short diagnosis question, no tool); and at the CLOSE, if asked to suggest a time, propose
  no day or hour — ask which period they prefer and say someone from the team confirms. No fixed
  product, no plans, no vendor name: the persona stays generic.
- Tests: the closer `system.txt` digest is regenerated deliberately in
  `tests/unit/test_contact_wording.py`, `tests/unit/test_bookkeeper_ai_cost_comes_from_the_cost_tool.py`
  and `tests/unit/test_coordinator_deadline_rules_read_the_documents.py` (the other personas' prompts
  stay byte-for-byte).

### Fixed — a row swap carries each cell's FORMATTING, not only its text

- **`coordinator/store.py::InMemorySpreadsheetStore`** and **`coordinator/stores/google_sheets.py::GoogleSheetsStore`**: `swap_rows` exchanged the `content_cols` TEXT between two rows and left the per-cell formatting behind, so a class moved to a new row kept the old row's colouring. The port now moves a cell's FORMAT with its contents (absence included — a cell without a format that swaps with one that has it ends up without). The in-memory store records a format per cell (`put_formats` / `format_of`, for tests); the Google adapter writes the VALUES first (`values.batchUpdate`, RAW — unchanged, the proven path) and THEN the `userEnteredFormat` of each swapped cell through `spreadsheets.batchUpdate` (`updateCells`, `fields="userEnteredFormat"`), via two new mocked-in-tests network seams `_read_formats` and `_push_requests`. If the formatting half fails the contents are already swapped (never worse) and the adapter logs `sheet_format_swap_failed` and returns without raising. The `SpreadsheetStore` protocol signature is unchanged; `write_cell`, conditional formatting and data validation are out of scope.
- Tests: `tests/unit/test_swap_carries_the_cell_format.py`, `tests/unit/test_coordinator_google_store.py`.

### Fixed — `resolve_date` reads English month names, month-first and abbreviated

- **`scheduler/service.py::_parse_calendar_date`**: a named-month date written the English way — the month FIRST, spelled out or abbreviated, with an optional ordinal and the comma before the year («July 7, 2026», «July 7th, 2026», «July 7», «Jul 7») — now resolves. The canonical-English rewrite the perception layer produces emits exactly that form, so a booking by a spelled-out date used to dead-end on «it names no single day» while the ISO date, the pt-BR «7 de julho» and «tomorrow» all resolved. One resolution path: both the day-first and the new month-first match hand `(day, month, year)` to the same `_named_date` helper, and the month-first regex is built from `_MONTHS` so only a real month name opens a match. English month abbreviations (`jan`…`dec`, `sept`) were added to `_MONTHS`, which also makes the day-first «9 jul» the comment always advertised actually parse. The tool DESCRIPTION and error text (the shared cross-shell contract) are unchanged.
- Tests: `tests/unit/test_scheduler_service.py::test_resolve_date_english_month_names`.

### Fixed — a booking that names no service is decided UPFRONT, and a service can be named by name or slug

- **`scheduler/catalog.py::services_for_choice`** (new, exported from `scheduler`): the ONE predicate for "a booking must choose a service" — the services when there are two or more, else `()` (none, or exactly one which is used unambiguously). `SchedulerService._require_service_when_catalog` now enforces through it, and `cogno_host` reads it to refuse ARMING a held booking that carries no `service_id` BEFORE it proposes, so the "which service?" refusal no longer lands only on the contact's «sim».
- **`scheduler/service.py::_canonical_service_id`**: a `service_id` the model gave as a NAME or slug («Coloração», «coloracao») resolves to the exact catalog id through the SAME `resolve_item_token` the total uses, when it names exactly ONE item; a token matching nobody or two is left as given (the "unknown service"/ambiguous refusal of before still fires), and a PRODUCT name resolves to its id and is still refused as a product. `_guard_service_id` and `_service_item` read it.
- Tests: `tests/unit/test_catalog_service_id_resolution.py`.

### Added — an invented `host_id` is repaired from the name the client gave

- **`scheduler/names.py::host_id_rewrite`** (new, re-exported on `scheduler/service.py`): when a
  booking/availability call carries a `host_id` no professional in the catalogue answers to — a
  slug the model made up — beside the professional the client NAMED, and that name resolves to
  EXACTLY ONE bookable host (`host_candidates` level 2, *every word said is a word of the name*),
  the id is rewritten to theirs. `scheduler/service.py::resolve_agenda` (the ONE door for the
  availability READ and the booking WRITE) applies it before its refusals, so a measured defect —
  a held booking whose `host_id` the model made up (`"REDACTED"`) beside the professional the
  client named, refused «unknown host» — now resolves to the agenda the client actually named. STRICT where it
  guards a write, UNCHANGED: a VALID id carrying another professional's name is still the «two
  agendas» refusal (trace 731), and a name that matches nobody or two namesakes does NOT rescue the
  call (the id's own refusal, or «which one?», stays). No prefix/initial matching — a one-character
  token never decides an agenda. The rule is ONE function, shared with the host's held-booking gate
  so the gate repairs exactly the ids the resolver repairs. Twin: `tests/unit/test_a_named_agenda_repairs_an_invented_id.py`.
### Added — the booking TOOLS carry `service_id`, and a catalog step for the secretary's system prompt

- **`scheduler/server.py`**: the `book_appointment` and `check_availability` TOOLS now take an optional `service_id`, forwarded to the service methods that already read it — the duration-aware booking and the PRODUCT guard become reachable from the model's tools (before, the wrappers dropped the argument and a product id handed to the booking tool booked a plain slot). This is the "later change" the `list_services` comment named. The two tools' NATIVE schemas now declare `service_id`; it is a PER-TENANT surface — the host strips it for a tenant with **no** catalog (that tenant's tool payload and prompt digests are byte-for-byte unchanged) and keeps it for a tenant **with** a catalog (whose native `tools` payload moves, so the model half is measured there). `reschedule_appointment` keeps the duration stored on the row and is not given the argument. The two tools' function DESCRIPTIONS stay byte-for-byte as before (the native payload is not covered by a digest golden, so description prose that grew would reach EVERY tenant unseen): the `service_id` text lives on the PARAMETER (`Annotated[str, Field(description=…)]`), so the host's property-strip removes the text with it — a no-catalog tenant's whole native scheduler payload is byte-identical to the one served before this feature.
- **`scheduler/catalog.py` — `list_services` prints each item's id in brackets.** `render_service_catalog` now appends `[item_id]` to each item's GRID line (the spelling the refusals print, `service.py`: «name [item_id]»), so the model can pass the `service_id` the prompt tells it to — before, no id was printed and every catalog booking fell into the "which service?" refusal. Added in `render_service_catalog` only (via `_grid_with_id`); `format_service_line`/`format_product_line` stay id-free (the id never reaches a line shared with the duration booking) and `test_scheduler_server.py` passes by substring. Twin: `tests/unit/test_catalog_booking_surface.py` (the id prints and is accepted by `check_availability`); the render goldens in `test_catalog_description.py`/`test_scheduler_catalog.py` carry the bracketed id.
- **`scheduler/catalog.py` — the item DESCRIPTION reaches the reader.** `format_service_line` /
  `format_product_line` now add a SECOND, INDENTED line (`  descrição: <texto>`) after the item
  when it has a description — OUTSIDE the `name — duration — value — who` grid (the fields the voice
  and the nets read), indented so it is never taken for another item. An item with NO description
  renders the line byte-for-byte as before. `clip_description` collapses whitespace and line breaks
  to single spaces (a description never fabricates a line of its own) and cuts at the last word
  boundary before `DESCRIPTION_PRINT_CEILING` (280, the `PERSONA_TEXT_CEILINGS` mould) with "…" —
  the "…" included, even for one word longer than the ceiling — and prints square brackets as
  parentheses, so a description line never ends in something read as an item id. It
  is clipped ON PRINT only — NOT a new import refusal (the thirteen reasons and the screen mirror
  are untouched). The description is third-party text that reaches the model ONLY as the RESULT of
  `list_services`, inside the core's tool-output fence (`cogno_anima.stages.ego` sanitises + fences
  every tool output — the host twin drives that real path with headers DERIVED from the anima's
  block tables); never in the system block, never in a log. Tests: `tests/unit/test_catalog_description.py`;
  `test_scheduler_catalog.py` pins the second-line form. list_services OUTPUT goldens move only for
  an item WITH a description; the prompt digests do NOT move (the description is in no template).
- **`scheduler/catalog.py`**: `SERVICES_SYSTEM_BLOCK` (fixed prose) + `services_system_block(schedule_config)` — the `{{SERVICES_CATALOG}}` fill for the secretary's `system.txt`: `""` when the tenant has no catalog (so the rendered system prompt is byte-for-byte what it was — the catalog is an opt-in surface), the fixed block when it does. The block carries NO tenant text (names, prices and descriptions are third-party text and reach the model only as the guarded result of `list_services`), so a catalog edit never moves the digest and the two goldens are one value. It teaches: read `list_services`, pass the chosen `service_id` to check/book, and that a PRODUCT is explained and priced but never scheduled and never SOLD (the purchase is made in person).
- **`scheduler/prompts/system.txt`**: a `{{SERVICES_CATALOG}}` placeholder (host-filled, like `{{ROLE_CAPABILITIES}}`); empty renders byte-for-byte as before.
- Tests: `tests/unit/test_catalog_booking_surface.py` (the tools forward `service_id`; a product id is refused through the tool with nothing written; a service occupies its whole duration; the no-service and no-catalog paths are the controls; `services_system_block` is empty/present with no tenant text).


### Added — `free_slots_of`, the reader half of the availability line

- **`scheduler/server.py::free_slots_of`** (new, exported at `scheduler` package level): parses a `check_availability` result into `{(host_id, YYYY-MM-DD): {HH:MM, …}}` — the slots a read showed as FREE, keyed by professional and day. Both printed shapes are read: the direct `Free slots for …` listing and the full-day overflow that offers the NEXT day's slots (filed under the day they belong to, never the full one). A consumer that refuses to act on an hour no read returned FREE — the host's retention guard — parses it HERE rather than re-grepping the line elsewhere, so the PARSER lives beside the PRINTER (quem imprime, lê): one grammar, one reader, in one module. Pure; never raises. Round-trip twin: a set of slots printed through the real tool and read back gives the same set, so a change to the line's wording breaks `tests/unit/test_free_slots_of.py` first, never a downstream consumer in silence. The `check_availability` tool output is byte-for-byte unchanged (only a cross-reference comment was added beside the printer).

### Added — a structured services+products catalog for the SECRETARY

- **`scheduler/catalog.py`** (new): the tenant's offerings as STRUCTURED data, the single source read from `schedule_config["catalog"]` (no new table, no migration). A `CatalogItem` has an EXPLICIT `kind` — a **service** (name, a duration in minutes that is a positive multiple of 30, an optional value, and WHO performs it: `all_hosts` or a non-empty `host_ids`, mandatory) or a **product** (name + optional value, never a duration or a professional, never booked). `validate_catalog` is the ONE validator both doors run: the structured screen (`validate_item_dicts`, professionals chosen by `host_id`) and the paste-by-text import (`parse_catalog_block`, explicit `SERVIÇOS:`/`PRODUTOS:` sections; a bullet before any section is out of section). A missing duration makes a service INVALID — never a product (carrier-absent → stricter). The import door resolves a professional NAME through the ONE agenda name-checker and tells two namesakes apart by the roster label (`host_label`): 2+ matches → `homonimo` with the labels to write, two with the same label → `homonimos_indistinguiveis` (choose on the screen). A duplicate (kind, name) invalidates every line that shares it. `catalog_total` sums named items IN CODE (Decimal, BRL by default) and refuses an item with no value or two currencies — never a sum the model did. `render_service_catalog` gives the two separate lists through one line definition; a service whose professionals all lost their schedule is not offered. The item id is stable per (kind, folded name), so a re-import keeps the ids.
- **`scheduler/names.py`** (new): the ONE name checker (`_fold`, `_norm_host`, `_host_tokens`, `host_label`, `host_candidates`) extracted from `service.py` so the booking resolver and the catalog import door share a single definition; `service.py` re-exports them and `_host_candidates` delegates (behaviour unchanged — `tests/unit/test_the_fold_keeps_the_letters.py`, `test_the_listed_label_books_that_professional.py` stay green).
- **`scheduler/service.py`**: `SchedulerService` now carries the tenant `catalog`, and `book`/`check_availability`/`reschedule` take an optional `service_id` with a PRODUCT guard (`_guard_service_id`) — a product id is refused recoverably (never scheduled), an unknown id is refused WITH the services, a service id passes through. With no catalog, or no `service_id`, the booking path is exactly what it was. (a later change drives `service_id` and extends the guard per professional.)
- **`scheduler/server.py`**: a new read tool `list_services` (the two lists + a `total_of` argument that sums by name/id, in code); the catalog is read from the existing `COGNO_SCHEDULER_CONFIG` (the `catalog` key, allowlisted away from the engine). `book_appointment`/`check_availability` tool schemas are UNCHANGED (byte-for-byte): the model-facing `service_id` is a per-tenant HOST surface, not a praxis-wide one, so this branch is digest-neutral for every tenant that does not grant `list_services`. The agenda is NOT booked by duration here — a later change does that.
- Log events (count only): `catalog_saved` (`door=ecrã|import`, `valid`, `invalid`) on a write, `catalog_unoffered` (`n`) on a read — documented in `LOGGING.md`.
- Tests: `tests/unit/test_scheduler_catalog.py`, `tests/unit/test_scheduler_product_guard.py`; `tests/unit/test_scheduler_server.py` gains `list_services` in the tool set.

### Added — the agenda books by a service's DURATION, per professional

- **`scheduler/store.py`**: `Appointment` gains three optional fields — `service_id`, `duration_minutes` (0 = "use the tenant's fixed slot", so a legacy/no-catalog row is unchanged), and `value_text` (the agreed price, kept on the row). The in-memory store gains `add_if_free(appointment, *, slot_minutes)` — the interval overlap guard (the process-local twin of the Postgres adapter's locked insert).
- **`scheduler/engine.py`**: `AvailabilityEngine.fitting_starts(date, duration_minutes, taken_intervals)` — the pure list of START times (`HH:MM`) at which a service of that duration fits the working day (within hours, never crossing lunch) and overlaps none of the day's bookings. The candidate grid is `slot_start_granularity_minutes` apart (default 30, a new `SchedulerConfig` knob SEPARATE from `slot_duration_minutes`), so a 2-hour service at 10:00 occupies 10:00–12:00 and removes both 10:00 and 11:00 from the next answer. Minute helpers `minutes_of`/`intervals_overlap` are the one spelling of an interval.
- **`scheduler/service.py`**: `book`/`check_availability`/`reschedule`/`next_available_day`/`block_schedule` now reason over INTERVALS, not equal starts — a long booking removes every slot it covers, for ONE professional (occupation is keyed by `host_id`; another professional's day is untouched). `book`/`check_availability` resolve a `service_id` to its duration and offer only the fitting starts; `reschedule` keeps the booked row's OWN duration and re-verifies the whole interval. Two new guards extend the existing product guard: **per-professional** — a service a professional does not perform is refused with the list of who does (the `_host_for` shape, nothing written); and **carrier-present → stricter** — with a catalog, a `book` that names no service is refused (unless exactly one service exists), never silently booking a fixed slot. With no catalog the path is byte-for-byte today's behaviour.
- **`scheduler/stores/postgres.py`**: the three columns added (additive `ALTER TABLE … ADD COLUMN`, nullable-with-default, no backfill — an old row reads `duration_minutes=0` and is a fixed slot). `add_if_free` books by duration ATOMICALLY: a per-`(scope, host_id, date)` `pg_advisory_xact_lock` serialises the read-then-insert for one professional/day — **first-committer-wins** — so two concurrent bookings whose intervals OVERLAP from different starts (10:00+120 vs 10:30+30) cannot both land; the fixed-slot unique index only ever caught EQUAL starts. The lock key carries `host_id`, so a booking for a different professional at the same time never waits: both commit.
- Compatibility: the presence of the `catalog` is the switch. No new log events; no change to the `book_appointment`/`check_availability` tool schemas for a tenant without a catalog.
- Tests: `tests/unit/test_scheduler_duration.py` (the deterministic motor: fitting/lunch/overrun, a long booking blocking its hours and a block over it, per-professional guard + roster, carrier-present strictness, reschedule by stored duration, no-catalog non-regression); `tests/integration/test_postgres_store.py` gains two concurrency twins against a disposable Postgres — overlapping intervals on one professional yield exactly one (the advisory lock is load-bearing; the unique index alone lets both commit), and the same interval for two professionals both commits. `tests/unit/test_scheduler_service.py`'s positional-column sentinel pins the three new last columns.

### Fixed — the scheduler accepts the label its own list printed

- **`scheduler/service.py::_host_candidates`** now accepts, in its exact tier, the line `list_schedulable_hosts` prints for a professional — `<name> (<role>)`, spelled once by the new `host_label` (which the list tool now uses). A model asked for `host_name` copies that line, and the resolver refused it: the key was not the name, the role word is not a word of the name, and the whole string is not the role. Measured on a secretary bench run (local model): a booking held for confirmation with `host_name="Dr. … (Cardiologista)"` came back «unknown host … nobody bookable here goes by that» on the client's «sim», and the rest of the reschedule flow ran on a booking that did not exist. Nothing else widens: a name with another role is still unknown, another professional's label next to this id is still two agendas, and the label tells two namesakes apart. Tests: `tests/unit/test_the_listed_label_books_that_professional.py`.

### Fixed — the voice examples no longer lend the reply a name, a title or a gender

- **`scheduler/prompts/voice.txt`**: the illustrative examples named a professional («a Dra. Tavorin»), and a model writing the reply copied that name — and its feminine title — in place of the professional the tools actually returned, inventing a name and a gender for a real booking. The examples now say «a profissional», carry no surname, and a new rule above them is explicit: name the professional exactly as the tools wrote them, name and title as listed, and never take a name, a title or a gender from the examples. Measured on a secretary bench run (local model). The host embeds this persona prompt, so its pinned prompt digests on the host side are regenerated deliberately and the model half is re-measured there (n=3); nothing in this library reads the bytes.

### Changed — one public list of honorifics

- **`cogno_praxis/honorifics.py`** (new): ONE public table of honorifics, with each reader's own subset — `QUERY_NAME_TITLES` (the coordinator's schedule query, `_drop_leading_title`), `HOST_NAME_TITLES` (the scheduler's host matcher, `_host_tokens`) and `ROUTING_ADDRESS` (the host's persona routing) — plus `is_query_name_title` / `is_host_name_title`. Each reader strips EXACTLY the titles it stripped before, so behaviour is unchanged: consolidating is not widening. A word joins a reader's subset only in a change of its own, with the real form that asks for it and a collision twin («seu» is also the Portuguese possessive). The host's two copies are to import this module. Whole words only: the substring strip in `_norm_host` is unchanged. Tests: `tests/unit/test_one_list_of_honorifics.py`. Doc: `docs/COORDINATOR.md`.

- **`bookkeeper/prompts/system.txt`**: AI cost and token spend go to the host's `token_cost_analytics(granularity?, period?, dimension?, by?)`, now by message, day, week, month, conversation, persona, user or model. `by="model"` splits a day, week or month cut by model, which gives a series per model. A cut the AI-cost ledger does not carry (per client, per expense category) comes back «Not available»: the executor says so and never rebuilds it from the books.
- **`bookkeeper/prompts/limits.txt`**: the judge grounds the new cuts. A «Not available» answer, reported as such, is CORRECT.
- **`get_usage`** (when the cost tool is not on the turn) now says that the AI-cost report is a staff tool of the host and is not available on this turn, and that AI cost is never in the books. It still returns no figures.
- Tests: `tests/unit/test_bookkeeper_ai_cost_by_week_and_model.py` (the twins, the reconstruction of `main` 78d3db8, and the judge prompt in both worlds). The B4b pin (`test_bookkeeper_ai_cost_comes_from_the_cost_tool.py`) now undoes this layer first. The neighbour digests of `test_coordinator_deadline_rules_read_the_documents.py` are regenerated for the two files.

### Fixed — the oversight schedule query drops a title the rewrite adds

- **`coordinator/service.py::_professor_designates`** now strips a leading run of titles (`_drop_leading_title` over a new `_HONORIFICS`, mirrored from `cogno_host.google_workspace`) from the `professor` **query** before matching it against a schedule cell. The oversight `professor` argument is filled from the NOUMENO's canonical-**English** rewrite, which prefixes the recipient's name with an English, masculine title — `professor="Professor Brízida Lameiras"` for «a professora Brízida Lameiras». The title was the first token, which neither the folded substring nor `_is_abbreviation_of` could see past, so a named teacher's own classes read back EMPTY and the cronograma e-mail could not be prepared. Measured on the `email_model_bench` «Escola Bench» world (2 of 12 runs), whose two failure sentences («…para Professor X», «…em novembro de 2026 para a Professora X») are the SAME empty read — the professor filter runs before the month one. Only the QUERY is stripped; a title written into the professor column stays the parked `token-que-e-titulo-ou-particula` false positive, and a title-only query still designates nobody. Tests: `tests/unit/test_the_schedule_query_drops_the_rewrites_title.py`. Doc: `docs/COORDINATOR.md`.

- A booking that MOVES or COMES BACK re-occupies its whole interval under the same guard as a new one: `reschedule` and a status back to the live agenda write through the store's new `update_if_free` (on Postgres, under the same per-professional/day `pg_advisory_xact_lock` as `add_if_free`), and the revival check compares INTERVALS, not equal starts. A service start that cannot hold the service's whole duration (lunch, end of day, off the grid) is refused WITH the starts where it fits; without a catalog every message is the fixed-slot one of before. Tests: `tests/unit/test_scheduler_duration_moves_and_revivals.py` and a reschedule×book concurrency twin in `tests/integration/test_postgres_store.py`.

## 0.1.4 — 2026-11-11

### Changed — `set_schedule_settings` tells the truth about persistence

- **`set_schedule_settings` no longer reports a change as if it were saved.** The tool mutates
  the config of the *currently running* service and rebuilds its slots — a real change that
  holds for a long-lived standalone server. But the config is injected at startup and lives in
  memory, so a host that runs this vertical as a short-lived per-turn subprocess loses the change
  on the next turn. The old result, `"Updated schedule settings: …"`, read as a durable write.
  It now states plainly that the change applies to this running server only, is **not persisted**,
  and is lost on restart, and points the caller at wherever the configuration is actually stored
  for a permanent change. No refusal (the in-memory change is legitimate where the server is
  long-lived), no new table, no store hook — only honest wording. The field echo (`k=v`) is
  preserved, so availability grounding and existing callers are unaffected.

### Fixed — scheduler persistence and visibility

- **`set_auto_confirm` now persists the flag through the store.** The service mutated the
  `Host` returned by `get_host` and returned it, which only "sticks" for the in-memory store
  (it returns the live object). A store adapter that rebuilds the `Host` from a row (the
  Postgres adapter) got the mutation thrown away at the end of the turn — the tool reported
  success and nothing changed. The `AppointmentStore` port gains a `put_host` write method
  (in-memory + Postgres upsert) and the service writes the flag back through it.

- **A blank role no longer widens appointment visibility.** `list_appointments` routed a
  caller with an authenticated `identity_id` but no role and no explicit filter into the
  internal "no role" branch, which returned every agenda in the scope — so a caller whose
  role arrived blank could see everyone's appointments. Such a caller is now scoped to their
  own bookings (the narrowest view). The standalone/demo path (no identity and no role) keeps
  full visibility, and an explicit `host_id`/`guest_id`/`with_name` filter is still honoured.

## 0.1.2 — 2026-11-06 — release to PyPI of the changes below

Publishes every «Unreleased» entry below, merged since 0.1.1. No change of its own.

## Unreleased

Note: #189 (NEO, read-only admin vertical) landed with the owner's approval; the "DO NOT LAND" in its commit title is a stale status marker left in the PR title — status lives in labels and the body, never in the title.

### Fixed — the coordination finds a class by the registry's full name when the grade keeps it short (2026-11-10)

- **Why.** The oversight branch of `CoordinatorService._visible` matched a `professor=<name>`
  against a schedule cell as a folded (accent/case-insensitive) SUBSTRING. A substring is
  contiguous and one-directional: a shorter query sits inside a fuller cell, but the registry's
  FULL spelling does not sit inside the grade's SHORTER one — «Belmira Quostral Vendrim» is not
  inside «Belmira Quostral». So the coordination answered «no class found» about a professor
  whose class was there, and a swap named by the cadastro spelling could not locate it.
- **What.** `service._professor_designates` reads the two names as one person written in a
  different number of words (same first name, every word of the shorter already in the fuller —
  `_is_abbreviation_of`, in EITHER direction), after the folded substring it keeps byte for byte.
  The cadastro's full name now finds the short grade cell, a query that drops a middle word finds
  the full one, and accents decide neither. It only ADDS matches to the substring; a word of the
  shorter name that the fuller one does not carry stops it («Belmira Astrade» is not «Belmira
  Quostral Vendrim»), and a cell with the first name alone designates nobody by the new reading —
  it could be anyone with that first name — so a swap never moves another professor's class.
  Reaches every oversight read and the two writes `_visible` scopes
  (`confirm_swap`, `record_class_response`); the privacy-filtered own-name branch
  (`_own_spellings`) and the pay/e-mail resolver anchored to the declared cast (`_professor_hits`)
  are untouched.
- **Tests.** `tests/unit/test_the_full_name_finds_the_short_grade_class.py` — the full registry
  name finds the short class and swaps it, a partial/middle-dropped and an accent-variant name
  resolve, and the controls (a different same-first-name professor is not matched; the substring
  shapes still resolve). `tests/unit/test_consultor_203_o_nome_proprio_sozinho_nao_e_a_pessoa.py`
  — the first name alone never moves another professor's class. No model, no network.

### Fixed — the schedule drops blank rows and marks a discipline's last class (`get_professor_schedule`)

- **A blank row is nothing to list.** A sheet row with NO date AND NO content reached the
  listing's undated branch and rendered as its bare class-group label (`- Turma: <sheet_key>`); an
  unfiltered read answered with a wall of them and buried the real classes. `server._fmt_list` now
  skips an undated entry with no content (`server._has_listable_content`). A row with NO date but
  WITH content (an undated note) still appears — the test is content, never the date alone.
- **A line can mark the discipline's LAST class** (`· última aula da disciplina`), decided over
  the WHOLE visible sheet BEFORE the window narrows anything, so a discipline continuing into a
  later month is not marked last on its earlier lines. It reuses the one mechanism the survey
  (IBOPE) reminder and the grade/attendance deadlines already use
  (`CoordinatorService._last_class_dates`); the listing groups «per (turma+disciplina)» so an
  `- Aula adiada`/`- reposição` annotation does not split one discipline into several each marked
  last, while `ibope_status`/`check_deadlines` keep the raw-subject grouping they shipped with (no
  behaviour change there). A free slot is never a discipline's last class, and a class the schedule
  annotates as put off (`- Aula adiada`) is never the discipline's last — the latest class that is
  held carries the mark.
- **The mark is OPT-IN by the caller** (`get_professor_schedule(..., mark_last_class=True)`,
  default `False`): it is a READING annotation, for the schedule read the model consumes to answer
  "which class is a discipline's last?", NOT part of the class. The DEFAULT listing carries no
  mark, so a persona copying the schedule into an e-mail record or a message a person RECEIVES
  reads the clean line and the annotation never travels there by side effect. The stamp
  (`ClassEntry.is_last_class`) is only computed when the caller asks, so every other reader — the
  calendar export, the pay listing, a plain schedule read — is byte-for-byte what it was before.
- `tests/unit/test_schedule_drops_blank_rows.py`, `tests/unit/test_schedule_marks_last_class.py` and `tests/unit/test_consultor_204_a_aula_adiada_nao_e_a_ultima.py`; `docs/COORDINATOR.md`.

### Changed — NEO's prompt v2: proactive, it requests changes from the bridge (2026-11-02)

- **Why.** The four slots predated the change requests: «only proposes, nothing changes», two
  tools named, no word of the bridge or of what happens to a request. The owner found NEO stuck:
  it must be proactive, and every construction, improvement and deep analysis goes through the
  bridge.
- **What.** NEO reads the vertical, proposes quoting the current text and REQUESTS the change
  (`request_change`, with its kind); a deep analysis is an improvement request whose goal is the
  analysis; it says what happens next (the bridge opens the pull request and never merges; a small
  change is approved at review without the decision keyword and landed by the platform; a large one is decided in the
  admin panel, «Pedidos do NEO», with the decision keyword), reads a request's state with
  `change_status`, never asks for the keyword, and the voice answers in the administrator's
  language. Its tools exist only in the admin panel: elsewhere it says it cannot read or request from
  there. «## About you» gives it the facts about itself. The walls stay: never its own vertical,
  never the system, never «done» unless the record says merged or served.
- **The bench**, `scripts/neo_prompt_bench.py` (`docs/ADMIN.md`): a deterministic part (rubric
  before 2/5 → after 5/5; the meter's twins discriminate) and a cloud canary, v1 against v2, n ≥ 3,
  ≈ US$ 0.15, refused without a key in the environment, with a zero-cost preflight and the ledger
  line written before the first call.
- **Pins moved on purpose:** `test_admin_prompts.py` (the v2 phrases) and the admin scope's digest
  in `test_messages_to_the_team_are_in_scope.py` (the team line is still absent from it).

### Fixed — the NEO scope lock runs on EVERY pull request; a skipped job no longer reads green (2026-11-02)

- **The defect.** `neo-scope.yml` carried `if: startsWith(head.ref, 'neo/')` on its only job, and
  a skipped job reports success to a required check. The host's bridge named its branch
  `neo-<id>` (cogno-host `cogno_host/neo/bridge_core.py`), which does not start with `neo/`: every
  pull request the bridge opened would have been skipped and read green. Measured by simulating
  the workflow's own `run:` blocks over a throwaway origin on the base tree: a bridge pull request
  on `neo-x` changing `pyproject.toml`, one on `feature-x`, a person's `neo-abc` and a person's
  `fix-y` all came out `skipped`.
- **The fix.**
  - The job has no `if:`, on the job or on a step, and runs on every pull request to `main`.
  - The checker decides first (`--author <login> --branch <ref> <base> <head>`, both through
    `env`). The lock applies when the author is listed in `scripts/neo_bridge_logins` (read from
    the BASE's checkout; outside NEO's scope), or the branch starts with `neo/` in any case, or
    imitates the prefix (`neo-x`, `NEO_x`, `neo.x`, `neo`; `ne0/x`; `refs/heads/neo/x` and
    `heads/neo/x`; a remote prefix such as `origin/neo/x` or `refs/remotes/origin/neo/x`, read as a
    middle component that is exactly `neo`; and any non-ASCII branch, so a homoglyph or a
    zero-width joiner fails closed).
    Otherwise it prints
    `NEO scope: not a NEO pull request (author=…, branch=…)` and exits 0: the job ran.
  - Two new rules when it applies: `branch_name` (the branch is not exactly
    `neo/<request_id>`, the host's `REQUEST_ID_RE`) and `branch_lookalike`.
  - An unreadable logins file, or a line in it that is not one login, refuses every pull request
    (rc 2).
- **`scripts/neo_bridge_logins` ships EMPTY.** The bridge has no GitHub account of its own, and
  the account people open pull requests from is shared: listing it would refuse every person's
  pull request. Until a dedicated account exists, the lock applies by the branch.
- **People's `neo-…` branches are refused** (`branch_lookalike`), by design.
- **The check is already required.** `scope` is among the required contexts of `main` (read on
  2026-11-02); the protection is the owner's and was not changed here. It used to be inert there,
  because the job was skipped on almost every pull request.
- **The host's half** is a separate pull request: the bridge creates `neo/<request_id>`.
- **Tests.** `tests/unit/test_neo_scope_check.py`: who the lock applies to (author, branch,
  lookalike, one twin per evasive spelling — ref prefixes, remote prefixes, a zero for the `o`,
  Cyrillic, full-width, Greek, a zero-width joiner — and the adverse branches that merely contain `neo` or a fold), the
  branch rules, the logins file (a head that empties it does not change who the bridge is), the
  trigger (`on:` pinned: the four types, no path filter, no `if:`), the in-process twins of the design table with the control (a person's ordinary pull
  request runs and exits 0), and the workflow SIMULATED (its `run:` blocks over a bare origin
  with `refs/pull/7/head`).
- **Docs.** `docs/NEO_SCOPE.md` (*Who the lock applies to*, the required check, what it does not
  do), the README's index line.

### Fixed — the calendar is never mailed to a professors-tab address that is not ONE e-mail (2026-11-02)

- **The defect.** `CoordinatorService.calendar_recipient` took the professors tab's e-mail cell
  when it held an `@` (`"@" in value`), trimmed it, and the send handed it to
  `cogno_herald.send_email_with_ics` as one recipient. A cell with two «@», a blank inside, two
  addresses or a line break went to the mail server as written. The host refuses such values on
  every path it mails from (cogno-host #1331); this one is mailed from praxis, outside the host.
- **The fix.** `cogno_praxis.email_address.is_one_address`: the host's rule (cogno-host #1242,
  `fullmatch`), rewritten because praxis does not import the host. The tab's cell is asked it as
  read. A cell that is not one address is refused: `calendar_recipient` answers
  `("", RECIPIENT_INVALID)` (`"invalid_recipient"`), the send and the preview raise «NOT SENT —
  invalid_recipient: the e-mail address on file for <professor> in the professors tab is not ONE
  valid e-mail address…», nothing falls through to the registry, and one log line
  `stage=coordinator event=email_refused reason=invalid_recipient path=calendar
  source=professors_tab count=<n>` says how many, never which.
- **Declared boundary.** The tab reader (`_faculty_rows`) trims EVERY cell when it reads the tab —
  the contract every reader of the tab shares — so a blank at an END of the cell never reaches the
  question, and the address sent is the trimmed one. The predicate itself refuses it; refusing it
  at the calendar would mean changing what the reader hands every caller. Pinned by a boundary
  test, so the day the reader stops trimming, it says so.
- **Tests.** `tests/unit/test_calendar_recipient_is_one_address.py`: the twins through the real
  server door (four forms: refused, nothing sent, the reply and the log line carry no address), the
  preview, no fall-through to the registry, the closed marker; the controls (a valid address is
  sent as written; no address is today's refusal); the predicate; the boundary.
- **Docs.** `README.md` (the calendar export's recipient rule), `docs/COORDINATOR.md`, `LOGGING.md`
  (the new `email_refused` row, its `count`/`path`/`source` fields, `email_address` among the modules
  that log nothing, WARNING 18 → 19 calls; the pin of `count` in
  `tests/unit/test_logs_carry_no_third_party_text.py`).

### Added — the minimum testing standard, `docs/TESTING.md` (2026-11-01)

- **Why.** The owner asked for a minimum quality standard in tests (unit, integration, end-to-end
  and bench), and for documentation an agent can read to understand a change. The standard lived
  outside the repositories, so an agent reading only this one never saw it.
- **What.** `docs/TESTING.md`, a byte-for-byte copy of the shared text (the same in the host,
  praxis and the dashboard): the four levels, what each requires, and the fixed `Unit:` /
  `Integration:` / `E2E:` / `Bench:` block every pull request declares (`RUN — …` or `N/A — …`).
  Linked from the README's Documentation list.
- **The pin.** `tests/unit/test_testing_standard_is_the_shared_text.py` pins the file's sha256: an
  edit forces the test to change, and the digest moves only with the shared text. Red without the
  file and with one character changed. Documentation only: no code moves.

### Added — the `admin` vertical: what the NEO administrator persona reads (N1, 2026-11-01)

- **Why.** NEO is an administrator persona: it talks only to the platform administrator,
  analyses the business verticals and proposes improvements to their skills. It needs to READ the
  verticals, and a proposal needs a size and a summary that do not depend on a model. This is that
  part, and it works wherever a host decides NEO's later steps live (requesting, running, merging).
- **What** (`cogno_praxis/admin/`, `docs/ADMIN.md`):
  - `server.py`: a FastMCP server with exactly two tools, both `readOnlyHint=True`.
    `list_verticals()` lists every vertical with its server, its `python -m` entry, its prompt
    slots and its tools with their annotations. `admin` lists itself, flagged `is_self`.
    `get_vertical_config(vertical)` returns one vertical's prompt texts and its tool surface
    (name, description, input schema, annotations). An unknown id is refused in words, naming
    the known ones. Neither tool writes, connects, or reads a database or the environment.
  - `service.py`: the verticals are found on the disk, never in a hand-written list. The tool
    surface is read from each `server.py` with `ast`, never by building the server, because
    importing the bookkeeper's server opens Postgres when its DSN is set.
  - `prompts/`: NEO's four slots, in English like the other capability verticals, with no
    placeholder.
  - `impact.py`: `classify(change)` answers small or large, pure, by the owner's closed rules.
    Three questions decide it:
    - does the change correct or add? Only a declared `correction` can be small; an
      `improvement` or an `evolution` is large, and so is a missing or unknown `kind`;
    - what does it touch? A new vertical, persona or tool, `scope.txt`/`limits.txt`, a store or a
      schema, `pyproject.toml`, or `cogno_praxis/admin/` makes it large;
    - how big is it? Over 200 lines added + removed is large (200 is small).

    In doubt it is large. `escalate()` takes no size and always answers large.
  - `summary.py`: `render()` writes the Diretor / Gerencial / Técnico layers in pt-BR,
    deterministically. The line limits are enforced, and an unfilled field reads `não informado`.
- **Not registered anywhere.** No host, persona binding or RBAC is touched. Wiring it in is the
  host's (`docs/HOST_INTEGRATION.md` §7). The admin server reads no environment variable (§8).
- **Structural tests that had to place the new vertical:**
  - `test_messages_to_the_team_are_in_scope.py`: `admin` is a neighbour, since NEO is not offered
    `notify_user`;
  - `test_bookkeeper_ai_cost_comes_from_the_cost_tool.py`: its four slots join the neighbour
    table;
  - `LOGGING.md`: the five modules log nothing;
  - `pyproject.toml`: the prompts as package data.
- **Tests** (red on the base: the module does not exist, so the five files fail at collection):
  - `test_admin_service.py`, including the parity pair: the static reading against a real
    FastMCP build of all five servers;
  - `test_admin_server.py`, `test_admin_impact.py`, `test_admin_summary.py` and
    `test_admin_prompts.py`.
  - "Nothing is imported" is checked where it could fail: a planted server that imports
    cleanly and writes a file when executed, with a control that it fires; and a subprocess
    whose `sys.modules` holds no sibling vertical after reading them all, with a control that
    sees a server import. The source detector catches threads, processes, event loops,
    `Path.open`, async subprocesses, `exec`/`importlib` and a call on import, with one planted
    case each.
  - Every path rule of `impact.py` is case-insensitive, so `Admin/` and `Scope.txt` are large.
    `admin_code` also covers a package-root `admin.*` / `admin_*` module (`admin.py`,
    `admin_x.py`), the same rule as the host's lock.

### Added — the scope lock on the admin persona's pull requests (NEO, 2026-11-01)

- **Why.** NEO is an admin persona. When the owner approves a change to a vertical's skills, a code
  agent opens a pull request from a `neo/<request_id>` branch. The rule is that such a pull request
  improves the verticals' skills and never changes the system or NEO itself. Nothing enforced it.
- **What.**
  - `scripts/neo_scope_check.py` reads `git diff --raw -z -M <base>...<head>`. It allows a path
    under `cogno_praxis/` that is not the admin package, in any case, and is of a type the package
    holds (`.py`, `.txt`, `py.typed`). Everything else is refused: the build, the lock files, the
    workflows, the checker, the docs, the tests, renames across the boundary in both directions,
    symlinks, executables, mode changes, traversal, dotfiles, non-ASCII paths and the empty diff.
    Each offending path is printed with the rule it broke; rc 0 / 1 / 2 (unreadable).
  - `.github/workflows/neo-scope.yml` runs it only when the head branch starts with `neo/`. It runs
    on `pull_request_target`, so the BASE's workflow and checker judge the pull request, never its
    own edited copy. The head is fetched as objects and nothing from it runs.
  - `ci.yml` lints and type-checks `scripts/` too.
- **A NEO head is linear.** The three-dot diff is taken from ONE merge base, and GitHub merges over
  a virtual base built from ALL of them. On a throwaway criss-cross repository, a head of
  `B + merge -s ours A + a prompt edit` read "ok", and landing it reverted the file A had hardened.
  In `<base> <head>` mode the checker therefore refuses a merge-base count other than one
  (`merge_bases`, unrelated histories included) and any merge commit in `<base>..<head>`
  (`merge_commit`), before it reads a path.
- **Actions pinned by commit SHA** in `neo-scope.yml` (checkout v4.4.0, setup-python v5.6.0).
- **Why `--raw`.** `--name-status` prints a `chmod +x` as `M` and a new symlink as `A`. A test
  pins it over a real repository.
- **Tests: NEO never edits one, and may create new ones only behind a switch.** This is the
  owner's rule. `NEO_MAY_ADD_TESTS = False` is the default and is strict: every test path is
  refused. `True` allows exactly one test change, ADDING a new regular
  `tests/unit/test_<lowercase>.py`. A modification, deletion, rename, copy or mode change of a
  test is always refused, and so are a conftest, a helper, an integration test, and the lock's own
  tests or the CI-coverage guard. Why it matters, measured on `232e72d`: one neutral sentence
  appended to the five `system.txt` prompts fails 21 unit tests; appended to all 21 prompt files,
  95. Those pinned-test edits stay a person's.
- **Not here:** making the check required and restricting which branches NEO's account may push.
  Both are repository settings.
- **Docs:** `docs/NEO_SCOPE.md`; the README's documentation index and lint line.
- **Tests:** `tests/unit/test_neo_scope_check.py`, fake diffs, a throwaway git repository, and the
  workflow parsed as YAML.

### Fixed — the pt clause negation reads «nada» and «nenhuma»/«nenhumas» (R-T41d, 2026-11-01)

- **Why.** `LOCALES["pt"].neg` (also `NEG_RE`) is the clause negation every pt grounding
  backstop shares, the host's generic `performative_without_commit` net included: the host has
  no copy of its own and reads this object through `LOCALES`. It had no «nada», and
  `\bnenhum\b` does not match «nenhuma» or «nenhumas». So an honest «nada foi enviado» or
  «nenhuma mensagem foi enviada» on a turn that wrote nothing read as the receipt it denies,
  and the net replaced a true reply with its canned «not done». Measured offline over the
  replies a host's net blocked in production: 4 replies and 1 draft are this shape. The other
  honest blocks of that sample are a different shape, and this fix does not touch them.
- **What.** The pt pattern is now `\bn[ãa]o\b|\bnenhum(?:as?)?\b|\bnunca\b|\bsem\s|\bnada\b`,
  case-insensitive as before. The es and en negations do not move (es already had «nada»).
- **What does not move.** The scope is still the CLAUSE (`clauses`, `affirmed`): «Não houve
  nada de errado, a consulta foi marcada para 10/11» still affirms in its second clause.
- **Declared cost.** «nada» in the SAME clause as a claim masks the claim («Agendei para 10/11 e
  nada mais precisa ser feito»). That is the cost «não» already had.
- **Who else reads it.** The scheduler's dated-booking rules (`_affirms_booking`,
  `affirmed(..., neg=b.loc.neg)`) and the bookkeeper's (`affirmed(..., neg=b.loc.neg)`): a
  clause carrying «nada»/«nenhuma» is no longer an affirmation there either.
- **Tests:** `tests/unit/test_pt_negation_reads_nada_and_nenhuma.py`. 13 red on `232e72d` (the
  denials, the words in any case, the scheduler twins); the controls are green there and after
  (the affirmative receipt, the claim in the next clause, «não»/«nenhum», word boundaries).
  Mutations: dropping «nada» turns its 6 cases red, dropping «nenhuma» its 7.

### Fixed — a dark accent colour no longer paints table cells nobody can read (2026-10-22)

- **Why.** The tenant's accent colour (`EmailAppearance.accent_color`) is the FIRST colour of the
  discipline palette (`_palette`), so it paints the first discipline's cells and, since R-T18, that
  row's Data cell too. The ink of every cell was the body's near-black (`_INK`), and the panel
  accepts any `#RRGGBB`. Measured on `8ee7cbd`: a navy accent (`#1f3a5f`) gave 1.38:1 and
  `#123456` gave 1.24:1, against 4.5:1 for WCAG AA body text. Nobody saw it: the six default
  colours and the light accents in use read at 9.4:1 or more (the owner's is a light yellow).
- **What** (`records_html`, HTML only): a painted cell goes through `_paint`. When the body's ink
  reads under `MIN_CELL_CONTRAST` (4.5) on its background and white reads better, the cell gets
  `color:#ffffff`; otherwise nothing is added. The contrast is the WCAG 2.x formula
  (`_luminance`, `_contrast`).
- **What does not move.** A light accent, and an e-mail with no appearance, render the bytes they
  rendered on `8ee7cbd` (digests taken there). No default colour gets an ink of its own. A white
  cell never does. The text part does not move: the colour is HTML only.
- **Tests:** `tests/unit/test_email_cell_ink_contrast.py`.
  - Red on `8ee7cbd`: 4 dark accents and the sweep over the 4096 `#RGB` accents.
  - Green there and after: the controls (5 light-accent digests with their sensitivity check, the
    default colours, the white cell, the text part).
  - The contrast is computed in the test, not imported, so a mutated formula cannot agree with
    it.

### Changed — the class table derives Mês and Dia from the date, and the discipline's colour paints the Data cell too (R-T18, 2026-10-22)

- **Why.** The owner sent the e-mail he expects: one table per class group with the columns Mês ·
  Dia · Data · Disciplina, and the discipline's colour on the Data cell as well. `records_html`
  drew Mês and Dia only when the RECORDS carried them, and the records are what the executor
  copies from a read that prints `dd/mm · turma · disciplina`. In the send that passed, the
  records carried Turma, Data and Disciplina only. When the template's hint asked the model for
  the two columns, it dropped the class key, and with no class key there is no table per class.
  The model's «Dia» was also the day of the month, not the weekday.
- **What** (`records_html`, HTML only):
  - A TIMETABLE (`_is_timetable`) is a table whose columns are only the dated keys and include a
    `data` and a `disciplina`. It leads with Mês · Dia · Data, whatever order the records bring
    the keys in. The other columns follow in the order they came (Horário keeps its place).
  - A record without `mês`/`dia`, or with one of them empty, gets it DERIVED from the date its
    Data cell shows (`_shown_date`): Mês «out.-26», Dia «ter.». A record that brings its own
    shows its own, because it is the sheet's data.
  - A date that does not read (`dia cinco`, `2026-10-06`, `31/02/26`) leaves both cells empty and
    the row goes on. So does a date shown with no year: a `dd/mm` of another month than the
    send's, or any `dd/mm` with no month, has no weekday, and nothing is invented. A derived
    column empty in every row is not drawn, like an hour nobody has.
  - The Data cell takes its row's discipline colour, by the same lookup as the discipline's own
    cell. Mês, Dia and Horário stay white.
  - **Language:** the words come from the module's own tables (`_PT_MONTHS`, `_WEEKDAYS`), the
    ones `record_cells_unverified` already checks a brought Mês/Dia against. The text's «07/10
    (qua.)» is the record's own `dia` cell (`_record_line`) and never a derivation, so there was
    nothing else to reuse. They are pt-BR, the language of every word the
    renderer writes («Turma», `month_words`, `<html lang="pt-BR">`). A tenant in another language
    gets pt-BR abbreviations too; a sheet that brings its own Mês or Dia, in any language, is
    shown as it brings them.
- **Unchanged.** The TEXT part (`records_text`, `render_email_forms`'s `text`): it is what the
  proposal shows and the «sim» compares (`email_digest`). It is pinned by digests taken on the
  base for three record shapes. Every table that is not a timetable keeps its columns and order.
  `MAX_HEADING_CHARS`, the signature and the appearance are untouched.
- **Tests.** `tests/unit/test_email_table_month_and_weekday.py` (26), red on the base: 16 of 26.
  The 10 that pass there are the text pins and their control, the adverse probes and the text-only
  check, which must hold in both worlds. `test_email_html.py`: «Mês · Dia · Data stay white»
  became «Data takes its row's colour», red on the base.
- **Docs.** README (the colour, the derivation), `docs/HOST_INTEGRATION.md` (tables for other
  data: no need to ask the model for the weekday).

### Added — the SCOPE of a company tag: every persona, or the ones the tenant names (R-T16, 2026-10-22)

- **Why.** The owner: «são por persona. Mas no caso as que existem são só do coordinator». The
  coordination's five free tags (`[aulas]`, `[disciplinas]`, `[valor_por_aula]`,
  `[valores_por_bonus]`, `[total]`) were valid — and offered — in every persona's template, where
  the secretary and the bookkeeper have no tool that reads them.
- **What.**
  - A tag, fixed or free, may carry a scope `{name: [persona id, …]}`; no scope (absent or an
    empty list) is every persona, the behaviour of before. `PERSONA_ID` is the form of an id.
  - `normalise_custom_tag_scopes(raw, tags, personas)` is the SAVE door: `personas` is the HOST's
    catalogue (this library has none); an id outside it is a refusal naming it (quoted only when
    it has the form of an id), and nothing is stored on any refusal. `parse_custom_tag_scopes` is
    the TURN door; an id the catalogue lost narrows the tag, never widens it.
    `custom_tag_scope_problems` is the one rule; `tag_in_scope`/`tags_in_scope` the reading
    (`persona=None` reads no scope).
  - `validate_template(…, tag_scopes=…, scope_refusal=…)`: for a persona outside its scope a tag
    is not a marker — refused, and never listed among the markers a refusal says it may use. The
    sentence is the caller's (`scope_refusal(where, name, ids)`: the host names a persona the way
    its panel does); without one, or when it fails or answers no text, it is
    `default_scope_refusal`, by the ids — the refusal is never lost.
  - `EmailContext.custom_tag_scopes`: `fill_email_fields` never fills an out-of-scope tag for that
    persona — `missing`, naming the scope.
- **Unchanged.** With no `tag_scopes` (and no `custom_tag_scopes`) every verdict and every fill is
  the one of before; `fields_for`/`known_markers` list markers, never tags, and did not move.
- **Docs.** README (the scope bullets; the sentence that said tags of one persona are not here),
  `docs/HOST_INTEGRATION.md` §7 (the scope is the host's to store and offer; whose the appearance
  is — the tenant's or a persona's — is the host's).
- **Tests.** `tests/unit/test_email_tag_scopes.py` (90): the twin (red on the base: 90 of 90),
  the global-tag control in every persona, the caller's sentence and its floor, two personas in id
  order, both doors, the fill.

### Added — the calendar's recipient falls back to the institution's REGISTRY when the professors tab has none (P5, 2026-10-22)

- **Why.** Measured on a production tenant: a coordinator asked to mail a professor's classes;
  the professors tab had no address for him and the tool refused («there is no e-mail address on
  file»), though the institution's own registry of identities holds one. The calendar never went.
- **What.**
  - `preview_schedule_to_calendar` and `send_schedule_to_calendar` take `identity_directory`
    (`[{"label", "email"}]`), injected by the host and never offered to the model.
  - `CoordinatorService.calendar_recipient(…) → (address, source)`, `source` one of
    `RECIPIENT_FROM_OWN_IDENTITY` | `RECIPIENT_FROM_SHEET` | `RECIPIENT_FROM_REGISTRY`;
    `professor_email` is its address half. The order: the caller's own address
    (`identity_email`), the professors tab, then — for an OVERSIGHT role only, when the tab
    answered nothing — the registry.
  - The registry label that counts designates the professor named by the match an oversight
    `professor=<name>` is resolved with (`_professor_hits`, extracted from
    `_resolve_professor`, which now reads it — the expression unchanged): exactly ONE person, or
    nobody. Two labels with different addresses → a refusal naming the labels, never an
    address; the same address twice is one address; a half-read schedule resolves nobody.
  - `CalendarProposal.source`. The proposal line names the registry when it is the source:
    `PROPOSAL: … → <address> (from the Cogno registry — the professors tab has no address for
    <professor>)`. Every other proposal is the text of before, byte for byte.
- **Declared.** The match is the one it reuses, limits included: a registry label written in a
  form the schedule never carries designates nobody. The registry path re-reads the schedule (only
  when the tab had no address). The `SENT:` line does not name the source; the proposal did.
- **Tests.** `tests/unit/test_calendar_recipient_from_the_registry.py`, through the real server
  door: red on `5e654f4` by assertion (6 of 16); the 10 controls green in both worlds — the tab
  wins and the text is today's, nobody in the registry is today's refusal, two addresses never
  pick one, a label that fits two professors designates nobody, a professor named who fits two
  people has no registry address, a professor is not given the registry, malformed entries are
  ignored, the caller's own address still wins, a schedule that did not read in full resolves
  nobody, and no registry address reaches a log line. Mutations: 9/9 killed.
- **Docs.** README «The calendar export», `docs/HOST_INTEGRATION.md` §7 (the host's half).

### Comments — the herald dependency, as it is (2026-10-22)

- `coordinator/mailer.py`: the docstring named an extra `calendar` that `pyproject.toml` never declared; it
  now says cogno-herald is installed alongside and declared in no extra.
- `pyproject.toml`: the comment said cogno-herald is not on PyPI; PyPI has 0.1.0, which predates the CRLF
  line endings (herald #15) a strict SMTP server requires — the reason it is still installed from git.
- Comments only; no code, no behaviour.

### Docs — swept against the code (2026-10-22)

- Every `.md` checked sentence by sentence against `main` (`61bb1fc`). Corrected: the coordinator's
  and the companies' tool lists in the README were not in the order the servers register them; the
  calendar export is one of the coordinator's three writes, not its second; herald IS on PyPI (0.1.0,
  older than the CRLF fix), so the README no longer says it is not; `docs/HOST_INTEGRATION.md` §8
  names `COGNO_COORDINATOR_TZ`, which `build_server` reads when given no `tz_name=`; §7 says the
  model writes `[conteudo]` and a free tag's value; `docs/BOOKKEEPER.md` says cogno-mcp now carries
  the gate-C flag; two README sentences of the templated e-mail section were narrower than the code
  (a year the read printed passes as written; the dated line needs a `data` and a `disciplina`);
  the README index describes `docs/COORDINATOR.md` as it is. Five entries below carry a «later:»
  line where a later PR of the same day changed what they say. No code changes.

### Changed — no persona has e-mail markers in code: the coordination's five are the tenant's FREE tags, and a free tag may hold a LIST OF RECORDS (R-T13, 2026-10-22)

- **Why.** The owner: «preciso de algo genérico. Quando entrar uma persona nova, faço via tags
  personalizadas, senão teria que fazer via código» — and asked that the coordination follow
  that rule. The coordination's `[aulas]`, `[disciplinas]`, `[valor_por_aula]`,
  `[valores_por_bonus]` and `[total]` were filled by a field provider from
  `CoordinatorService.email_context`. A second persona with data of its own would have needed
  another provider, in code.
- **What.**
  - `FIELD_PROVIDERS` is EMPTY and `EMAIL_FIELDS` is the eight generic markers. `validate_template`
    answers the same for every persona, and the five names are ordinary company-tag names (their
    reservation is gone). The provider machinery (`FieldProvider`, `fields_for`,
    `provider_fields`, `template_needs_month`) stays generic over the empty registry.
  - A FREE tag's value is TEXT or a LIST OF RECORDS: `free_records_problems` (the rule: simple
    keys, `MAX_RECORD_KEYS`, `MAX_RECORD_KEY_CHARS`, one-line cells, a number as written; a
    yes/no, a list or an object refused) and `free_records` (the reading). Its text is
    `records_text`; an empty list is a value nobody said; a list for a tag the subject cites is
    `missing` (`fill_email_fields(…, in_subject=…)`).
  - `record_cells_unverified(records, month=…, is_literal=…)` — where each cell came from: LITERAL
    by the host's predicate (a successful read of the turn), or a DERIVATION checked here for any
    record with a `data` cell — `dia` its weekday, `mês` its month, the year from the cell or the
    send's month. A wrong derivation is unverified like a cell nobody read. Only keys come back.
    A `data` cell carrying a year the read did not print passes only as its literal `dd/mm` with
    the year of the send's month (the model may write «08/10/26», an ambiguous year);
    a wrong year is unverified.
  - The HTML column of a `data` cell `dd/mm` whose date falls in the send's month is `dd/mm/aa`
    (`records_html(…, month=…)`); with no month, as written. The TEXT never carries the year.
  - Two text rules for a record outside the dated form: ONE shown key → its value; TWO filled →
    «first: second». In HTML, records of one key are a LIST.
  - The HTML form exists when the body carries a free tag holding a list (`_structured`); that tag
    alone on a line is its tables (`_records_block`), the colours counted over every list.
  - `render_email_forms(…, force_html=True)` (and `render_email_html`) draws the document with no
    list — for a PREVIEW only: the rich text, the header and the signature, a free tag as the
    placeholder the caller put in `values`, no row invented. The default is `False`, and a send
    never sets it. Declared: a preview shows the appearance and the free tags' placeholders; the
    real table is seen only at the send.
  - Removed with the provider: `CoordinatorService.email_context`, `EmailClass`, the
    `EmailContext` fields `professor`/`classes`/`estimate`/`schedule_error`/`pay_error`, and every
    coordinator-only builder of `email_fields` (it imports nothing of the package now).
- **The proof.** `tests/unit/test_the_coordination_by_the_generic_path.py` runs the REAL tools
  (previous entry) over a corpus that reaches every bonus state. A scripted executor COPIES their
  outputs and derives only the weekday and the month's name. Every cell is verified, and the text
  of each of the five tags is digested against the provider's on `ad935b4`: **equal**, with each
  declared divergence applied by a named transformation first. Red on the parent (35 of 35, by
  assertion, with `tests/unit/test_email_free_tag_records.py`).
- **Declared — what differs from the provider.**
  - The response-rate CONDITION is not a record. The provider ended `[valores_por_bonus]` with it;
    the tenant now writes it in the template or a fixed tag.
  - A figure alone (`[total]`, `[valor_por_aula]`) no longer makes the e-mail HTML, and no value
    is bold by its NAME.
  - A value no read gives is a free tag nobody filled, and the send asks. Before, the provider
    named the reason in its own sentence.
  - The classes are copied from the listing and the figures from the estimate, two reads. Before,
    one read gave both (the provider's «classes listed = classes paid»). The composer checks
    every cell against what the reads returned.
  - Changed sentences: no refusal names the coordination any more, and a coordination name with
    no tag declared is «não é um marcador» in every persona.
- **Tests rewritten** where they pinned the provider: `test_email_fields.py`, `_field_providers`,
  `_fill_by_persona`, `_markers_by_persona`, `_company_tags`, `_free_tags` and `_html`. The
  per-persona pins are inverted (one verdict for every persona). The parent's two pinned e-mails
  (`test_render_byte_for_byte_and_deterministic`) now come byte for byte from the copied values.
  The provider-corpus digests of `test_email_html.py` are superseded by the generic-path proof.
- **Docs.** README «Templated e-mail fields», `docs/COORDINATOR.md` (the coordination's tags and
  what they copy), `docs/HOST_INTEGRATION.md` (the cells' provenance and the subject are the
  host's to ask).

### Changed — the coordinator's tools print every value a templated e-mail copies (R-T13, 2026-10-22)

(later: #181 — the provider is gone: `email_fields` reads no pay row; `[valores_por_bonus]` is the
tenant's FREE tag, which the persona fills by copying these rows.)

- **Why.** The owner: «preciso de algo genérico» — a persona's e-mail is made with the tenant's
  own tags, filled by the persona from the tools it already has, never by a code path of its own.
  The coordination's five e-mail values were computed by a field provider inside the e-mail
  module, and several of them were printed by no tool: the class hour, the value of one class,
  and the month's value under each declared band (only the applied band was printed). A value a
  tool never printed is one the persona would have to work out. The arithmetic stays in the tools,
  and the tools now print it.
- **What.**
  - The listing line carries the class HOUR when the sheet records one: `08/09 19:00 · DE_09 ·
    Disciplina`. The classes of one day are listed by hour, a class with no hour after the timed
    ones (`server._hour_order`; nothing moves across dates). `status_args` carries `time_of`
    (`CoordinatorService.entry_time`), so every listing tool gets it (`get_professor_schedule`,
    `check_deadlines`, `get_weekly_briefing`, `check_ibope_status`, `find_replacement_slot`,
    `daily_checks`), and so does `daily_checks_text` for a caller that passes `status_args`.
    `COLUMN_TIME` defaults to «Hora», so a sheet with that header has its hour read whether or not
    the rules declare the key, as the calendar export always did.
  - The pay block prints `Valor por aula: R$ X` (hours per class × the rate,
    `value_per_class_line`) under the two declared factors, in the professor's block and the
    faculty-wide one.
  - The pay block prints the month's value under EVERY declared band, in every bonus state, under
    `*Valores por faixa de bônus*` (`BAND_VALUES_HEADER`): `Sem bônus: R$ X` and `<band>: R$ Y` per
    band, the determined level marked «← apurado (IBOPE N%)». One definition
    (`pay.bonus_band_rows`, `bonus_band_lines`, `bonus_mark`); `email_fields`' `[valores_por_bonus]`
    reads the same rows, so its text did not move.
  - New public names: `BAND_VALUES_HEADER`, `bonus_band_lines` (`cogno_praxis.coordinator`).
- **What did NOT move.** Removing the two additions from every block of a corpus that reaches all
  four bonus states and the no-band one gives the parent's block byte for byte, and a sheet with no
  hour column lists exactly what it listed: both are pinned by digests taken on `ad935b4`. The
  weekday is NOT printed; where an e-mail is composed it is a derivation of the date, checked by
  code. The aggregate read's order is untouched (the pay grouping and the calendar read it); only
  the listing orders a day by hour.
- **Declared.**
  - What a professor reads on WhatsApp changes in three places: the hour on each line (only for a
    sheet with an hour column), the classes of one day by hour, and the two additions to the pay
    block.
  - With no IBOPE result, the band section repeats the hypotheses' figures.
  - `test_oversight_pay_by_professor.py` keeps every recorded block, compared with the block minus
    the two additions (`_as_recorded`). The «R$ 480,00 is not in the block» check of
    `test_coordinator_pay.py` now reads «no `· 1 aula ·` line»: the value of one class is
    R$ 480,00 too.
- **Tests.** `tests/unit/test_the_tools_print_what_an_email_copies.py`: red on `ad935b4` by
  assertion (5 of 8), with the two digest controls.

### Changed — the e-mail after the owner's model: a table per class group, a colour per discipline, rich text, the tenant's appearance (2026-10-22)

(later: #181 — no provider: the coordination's five are the tenant's FREE tags, and an e-mail is
HTML only when a free tag holds a list of records; `_aulas_records`, `_BLOCK_FORMS` and
`_DATA_MARKERS` are gone; no value is bold by its name, and `[total]`/`[valor_por_aula]` are no
longer a row; a record outside the dated form is its value with ONE key and «first: second» with
TWO filled keys.)

- **Why.** The owner gave a model e-mail of his front desk, then a second image: «ficou bom, mas
  pode melhorar». The structure:
  - a greeting and the tenant's paragraphs, with the contract link;
  - the classes in a table PER CLASS GROUP (Mês · Dia · Data · Disciplina, plus Horário), each
    discipline in its own soft colour;
  - sections in bold with round bullets, and a section written with dashes that stays as lines;
  - a signature block: the logo on the left with a rule, the person's name in bold, the
    department, phone, e-mail and site, and the social icons below.
- **What.**
  - `render_email_forms(subject, body, values, context, appearance=…)` → `(subject, text, html)`
    is the one join of the two forms.
  - **The tables are GENERIC** (the owner's order: «preciso de algo genérico»).
    `records_html`/`records_text` draw ANY list of records (`as_records`: `{key: text}`): one
    column per key, a column nobody filled left out, one table and one text block per `turma`
    under «Turma X» in code order, and a colour per `disciplina` value. `record_colors` gives
    each value ONE colour across the e-mail, by order of first appearance, the tenant's accent
    first (`DEFAULT_PALETTE`); it is deterministic. A record with only the known keys is the
    dated line «06/10 (ter) 19:00 — Disciplina», and any other is «chave: valor · …».
  - `[aulas]` only PRODUCES such a list (`_aulas_records`) for the generic renderer; there is no
    class-specific drawing. `[valores_por_bonus]` is a list of pairs through the same renderer
    (the determined band keeps its mark in the cell, no longer a bold row). `[total]` and
    `[valor_por_aula]` are bold, alone or inline.
  - `_HTML_FORMS` (of the entry below) is split in two. `_BLOCK_FORMS` holds what a marker alone
    on a line draws. `_DATA_MARKERS` holds what makes an e-mail HTML, DERIVED from
    `FIELD_PROVIDERS`.
  - The tenant's text is simple rich text, four rules: paragraphs; «•»/«·» list items («-» stays
    a line with its dash); a line ending with «:» of at most 40 characters is a bold title; its
    `http(s)://` URLs are links. A FIXED company tag's URLs are linked too. A FREE tag's value
    (#177) is never linked, because it is what the conversation said.
  - `[total]`/`[valor_por_aula]` alone on a line are a two-column row, and bold inside a sentence.
  - `EmailAppearance` holds the sender name, accent colour, logo, department, e-mail, phone, site
    and up to four social links with an optional icon. `normalise_email_appearance` is the SAVE
    door: `http`/`https` only, every refusal named, nothing stored on any refusal.
    `parse_email_appearance` is the TURN door. `email_signature_text` gives the signature's text
    lines.
- **Where this follows the model and not the first list.** The addendum's list of consequences
  said a line opened by «-» becomes a `<ul>` item. Its visual detail, from the owner's image,
  says such a section stays as lines with the dash, and only «•»/«·» are bullets. This follows
  the visual detail. Swapping is one constant (`LIST_BULLETS`).
- **The images.** The logo and each social icon are the ONLY images, and only the `http`/`https`
  URLs the tenant configured, escaped, with `alt`. A link without an icon is its name as text.
  Nothing else is loaded: no `data:`, no inline SVG, no style sheet, no pixel.
- **THE TEXT MOVED, declared.** It moved only in `[aulas]`: a «Turma X» block per class group,
  each line «06/10 (ter) 19:00 — Disciplina» (the weekday added, the class group moved to the
  title). When the e-mail goes out as HTML and the tenant configured a signature, the signature's
  lines follow the body after a blank line.
  - The text is what the requester confirms and what `email_digest` covers, so the proposal shows
    the same lines.
  - **Proven:** with `[aulas]` written the parent tree's way, all 96 renderings of the corpus give
    the digests taken on `f1fc1e9` (identical on `5d0dc7c`, with #177 underneath), with a
    control.
  - A host must expect a confirmation PENDING across the deploy to compose to a different text
    (`digest_changed` on the host).
- **Tests that change, and why.**
  - In `tests/unit/test_email_fields.py`: `test_aulas_are_chronological_and_never_invent_an_hour`
    and `test_render_byte_for_byte_and_deterministic` (×2) pin the new `[aulas]` text.
    `test_M1_the_listed_classes_sum_to_the_estimates_base_past_days_included` counts the class
    lines, not the titles.
  - In `tests/unit/test_email_markers_by_persona.py`: `test_the_coordinator_fills_aulas` pins the
    new `[aulas]` text.
  - `tests/unit/test_email_html.py` is rewritten for the new HTML and the appearance, and its
    digest test becomes «the text moves only in `[aulas]`».
- **Proof.** 31 mutations, all killed, the generic renderer's rules included: the `turma`
  column out of the table, the dated line only for the known keys, a non-mapping item refused,
  and the trigger set derived from the providers. The group order was killed only after a twin
  where the code order and the order of the first record differ. That twin also found a defect:
  a group value with no «Turma» prefix was sorted by the raw value, not the code.
- **Docs.** README «Templated e-mail fields», `docs/COORDINATOR.md`, `docs/HOST_INTEGRATION.md`
  §7, and the module docstring.

### Added — the HTML form of a templated e-mail that carries data: tables (2026-10-22)

(later: #179 — a table per class group (Mês · Dia · Data · Horário · Disciplina), the `[aulas]`
text moved, and the e-mail may carry the tenant's logo, icons and links; #181 — HTML only when a
FREE tag holds a list of records, no value bold by its name, the response-rate condition not a
record (the tenant writes it), and `_ordered_classes`/`_subjects`/`_bonus_rows` gone.)

- **Why.** The owner's order: «qdo for enviar cronograma ou algum dado especifico, colocar em
  formato tabular e visualmente agradavel para o usuario». A month of classes and the pay values
  went out as lines of plain text.
- **What.** `render_email_html(subject, body, values, context)` returns the HTML document of the
  SAME e-mail, or `""`.
  - `[aulas]` is a table with one row per class: Data · Horário (only when some class has an
    hour) · Disciplina · Turma.
  - `[valores_por_bonus]` is a two-column table (Faixa · Valor). The determined band is in bold
    with the text's own mark, and the response-rate condition follows the table.
  - `[disciplinas]` is a list; `[total]` and `[valor_por_aula]` are bold.
  - Only when the BODY uses a provider's marker (`_HTML_FORMS`, pinned against
    `FIELD_PROVIDERS` both ways). A template of generic markers or company tags renders `""`,
    and the host sends it as the plain text it always was.
- **Safe by construction.** Every value and the tenant's own template text are escaped
  (`html.escape`). The styles are inline (system font, light borders, a grey header row, a fluid
  640px column), and there is no script, style sheet, image, link or URL. The test parses the
  document and holds its element and attribute alphabet closed, with a control per forbidden
  shape.
- **The same e-mail.** One pass, like the text: a marker typed inside a value stays text. A
  table is drawn only from rows of the context whose text IS the value the text part carries;
  any other value is shown as escaped text.
- **The text does not move.** `render_email` and `fill_email_fields` are byte for byte the same.
  This is pinned by the digests of 96 renderings, taken on `f1fc1e9` and identical on `5d0dc7c`
  (#177), with a control. The corpus
  covers four templates, every bonus world, and runs with and without the response-rate
  condition. It also has a day with an hourless class among timed ones, and a discipline whose
  case-folded order is not its code-point order. With the missing cases it is 124, held by one
  corpus SHA. The digest of a proposal is still of the text.
  - `[aulas]`, `[disciplinas]` and `[valores_por_bonus]` now build their text from the row
    helpers the HTML also reads (`_ordered_classes`, `_subjects`, `_bonus_rows`), so the table and
    the text come from the same rows.
- **Not changed.** `fill_email_fields` returns `(values, missing)` as before. The HTML form is a
  separate function, so no caller's unpacking moves.
- **Tests.** `tests/unit/test_email_html.py`. On `5d0dc7c` (and on `f1fc1e9`): 23 failed, 3 passed. The three
  that pass are constant by design: the text-digest test, its control, and the control of the
  inertness check.
- **Docs.** README «Templated e-mail fields», `docs/COORDINATOR.md`, `docs/HOST_INTEGRATION.md`
  §7, and the module docstring.

### Added — FREE company tags: an empty value is filled from the conversation, and asked when nobody said it (2026-10-22)

(later: #181 — `EMAIL_FIELDS` is the eight, so the names refused whatever the value are those
eight and `[cpf_cnpj]`/`[contrato]`; `free_tag_values` also takes a LIST OF RECORDS.)

- **Why.** The owner: «preciso q seja flexivel e chamada pelo usuario»; «o template terá tags que
  devem ser preenchidas conforme as mensagens com o agente»; «tags padrões são preenchidas
  automaticamente». The company tags of 2026-10-21 (below) hold a FIXED value only.
- **What.** A company tag whose value is EMPTY (blanks only included) is FREE. It is stored in
  the SAME map, `{name: ""}`: every non-empty string stored before reads exactly as the fixed tag
  it was (the save door refused the empty value until now, so none was stored), and a host
  pinned to the previous praxis reads a free tag as a value its turn door drops. `free_tags(tags)`
  names them. The name rules are unchanged: the thirteen of `EMAIL_FIELDS`, the reserved names
  and the grammar are refused whatever the value (the name is checked first).
- **The fill.** `EmailContext.free_tag_values` (`{name: text}`) is what the conversation said,
  taken by the host from its executor's call. `fill_email_fields` fills a free tag from it as ONE
  line of plain text (`free_value`: every run of blanks and line breaks becomes one space, so it
  never breaks a subject), at most `MAX_CUSTOM_TAG_CHARS` characters and with no control
  character (`free_value_problems`, the fixed value's sentences). Not said → `missing` with
  `CUSTOM_TAG_FREE_MISSING` («o pedido não disse o que pôr nesta tag», plus «: <hint>» when the
  tenant wrote one), source `CUSTOM_TAG_FREE_SOURCE` («o que o solicitante disser na conversa»),
  so the send ASKS — the path that already existed. A value for a FIXED tag, a standard marker or
  a name that is no tag is never read; a removed free tag is the removed path, whatever the
  conversation said.
- **The hint.** Optional, for a free tag only: the tenant's plain text, one line, at most
  `MAX_CUSTOM_TAG_HINT_CHARS` = 120 characters. `custom_tag_hint_problems` is the rule,
  `normalise_custom_tag_hints(raw, tags)` the SAVE door and `parse_custom_tag_hints(raw, tags)`
  the TURN door; `EmailContext.custom_tag_hints` carries them to the question. The hint is TEXT
  OF THE TENANT: a host that puts it in a prompt (the reference host renders it in its
  executor's tool schema and at the end of its e-mail duty) shapes and fences it there.
- **Inverted** (3 pins of 2026-10-21, `test_email_company_tags.py`): the empty value and the
  blanks-only value were refused «está vazio» and are now kept empty; the tolerant reader dropped
  a blank value and now keeps it empty.
- **Tests.** `tests/unit/test_email_free_tags.py` (new): the twin (an empty value saves; on the
  base «está vazio»), the fill from the conversation and the exact question with and without the
  hint, a FIXED value of before and a FREE tag of now in ONE map through the save door, the turn
  door and the fill (with the free value in the request the e-mail is whole; without it the one
  question is about the free tag and the fixed one is filled), the map the G package stored read
  and filled byte for byte (control), the reservation (control), the conversation's value (one
  line, the ceiling, control characters, never read as a template), the hint's rules, and the
  per-persona rows. Docs: README «Templated e-mail fields», `docs/HOST_INTEGRATION.md` §7, the
  module docstring. No version bump: the entry waits here.

### Changed — the default e-mail markers are the eight generic ones; the coordination's five only in its template (2026-10-22)

(later: #181 — `FIELD_PROVIDERS` is empty: `known_markers(persona)` is the eight for every persona,
`validate_template` gives one verdict for every persona, `EMAIL_FIELDS` is the eight, and the
coordination's five are ordinary tag names, no longer reserved.)

- **Why.** The owner's rule: «vamos deixar somente as tags que servem para todos, tags
  especificas precisam ser adicionadas». From 2026-10-21 (below) every persona's template could
  use the thirteen markers, so a front-desk template could cite `[aulas]` and only learn at the
  send that nobody there reads the schedule.
- **What.** `known_markers()` with no persona is the DEFAULT list: the eight `GENERIC_FIELDS`.
  With a persona it is the generic ones and that persona's own (the `COORDINATOR`'s thirteen).
  `validate_template(…, persona=…)` accepts exactly `known_markers(persona)` (and the tenant's
  company tags); a marker of another persona's provider is refused naming it — «no corpo,
  [aulas] é uma tag da coordenação (COORDINATOR): só pode ser usada no template dessa persona; os
  marcadores são …» — and every refusal that lists the markers lists this persona's. With no
  persona the default list only. `EMAIL_FIELDS` stays the union of the thirteen.
- **Not changed.** `fill_email_fields` and `fields_for`: with no persona the fill still reads
  every marker its context carries — the save and the fill with no persona answer different
  questions, and the module docstring says why. The company tags' VERDICTS: the five
  coordination names stay reserved in every persona, because the collision check reads the union
  (`EMAIL_FIELDS`), never the default list — the risk this change could have opened, pinned by a
  twin. Only the WORDS of that collision changed for the five: «[aulas] já é uma tag da
  coordenação (…); escolha outro nome» instead of «já é um marcador padrão», which this change
  made false; the sentence of a generic marker is byte for byte.
- **Tests.** Inverted, the pins of 2026-10-21 that said «the thirteen in any persona»:
  `test_email_markers_are_one_list.py` is now `test_email_markers_by_persona.py` (the default
  list, the SECRETARY template with `[aulas]` refused and the COORDINATOR's saved, every marker ×
  every persona, the list a refusal offers, a row table derived from `FIELD_PROVIDERS`);
  `test_email_fill_by_persona.py` (the thirteen are valid only for the row that fills them);
  `test_email_field_providers.py` (the coordinator's markers refused for another persona, the
  schedule template at the front desk, the persona id deciding the use too). Assertions that
  validated a coordination template with no persona now pass `persona="COORDINATOR"` or pin the
  refusal. `test_email_company_tags.py`: the reserved-name twin and its control
  (`horario_atendimento` passes), the two collision sentences. On `81471e6`: 102 failed, 307
  passed across the five files. Docs: README «Templated e-mail fields», `docs/COORDINATOR.md`,
  the module docstring.

### Added — the tenant's own e-mail markers: company tags with a FIXED value, in every persona (2026-10-21)

- **Why.** The owner asked for a field to create tags of one's own beside the thirteen standard
  markers; the design keeps only tags with a FIXED value, the tenant's, valid in every persona
  (the tags are standard for everything).
- **What.** A company tag is `{name: value}`. The name is `CUSTOM_TAG_NAME`
  (`[a-z][a-z0-9_]{1,30}`) and is refused when it collides with one of the thirteen of
  `EMAIL_FIELDS` or a name of `REFUSED_FIELDS` (`cpf_cnpj`, `contrato`). The value is plain
  text, one line or several (line breaks and tabs only), at most `MAX_CUSTOM_TAG_CHARS` = 500
  characters; a tenant holds at most `MAX_CUSTOM_TAGS` = 50. `custom_tag_problems(name, value)`
  is the one rule; `normalise_custom_tags` is the SAVE door (every refusal named, nothing stored
  on any refusal) and `parse_custom_tags` the TURN door (it drops what the save would refuse).
- **The template.** `validate_template(…, custom_tags=…)` accepts the tenant's tags beside the
  thirteen, in any persona; with the values, a tag whose value spans lines is refused in the
  subject. A name that cannot be a tag is ignored, so a tag never unlocks a reserved marker nor
  overrides a standard one. With no `custom_tags` the verdict is the one of before, byte for
  byte. `removed_tags=` is the turn's reading: the names of the tags the tenant REMOVED (the host
  keeps them), so a template whose tag was removed after it was saved still exists, and a name
  never declared (a typo) is refused at both doors, as any unknown marker always was. (A first
  cut accepted at the turn every name a tag CAN have; it kept a typo template offered and broke
  two E3 pins of the host — measured, and narrowed.)
- **The fill.** `EmailContext.custom_tags` carries the tenant's tags, and `fill_email_fields`
  fills a company tag from it FIRST and in ANY persona — the value is the tenant's, not a
  persona's read. A tag the context no longer carries is a `Missing` with «tag personalizada
  removida» (source «as tags personalizadas da empresa»), so the send asks the requester instead
  of sending, the path that already existed.
- **The marker grammar.** `[a-z_]+` became `[a-z_][a-z0-9_]*`, a strict superset: the first
  character is the same and digits may follow it, because a tag's name may carry them
  (`[sala2]`). A text without digits inside brackets is read exactly as before; `[x1]` is now
  refused as «não é um marcador» (it used to be «abre um «[» que não é marcador»), and a bracketed
  number (`[2026]`) still opens no marker.
- **Not here:** tags filled by data (a provider, code), tags of one persona only, HTML. Storing
  the tags, the admin API and the send are the host's.
- **Version.** None: the praxis does not bump its version per PR; this entry waits in
  «Unreleased» with the others.
- **Tests.** `tests/unit/test_email_company_tags.py` (new): the twin (a template with
  `[horario_atendimento]` saves and fills with the value), the controls (without the tag the
  refusal is the base's byte for byte; a template with no company tag validates, fills and
  renders the same with or without the tenant's tags), each collision, the removed tag (the save
  refuses, the turn keeps, the fill asks), the per-persona rows of `test_email_fill_by_persona.py`
  (the tag fills in every one and leaves the rest of the row as it was), the name grammar and the
  value limits with their adversarial spellings, the subject, the one-pass render, the digits.
  Docs: README «Templated e-mail fields», `docs/HOST_INTEGRATION.md` §7, the module docstring.

### Changed — ONE list of e-mail markers for every persona; who can FILL a marker is separate (2026-10-21)

*Superseded for the SAVE on 2026-10-22 (above): the default list is the eight generic markers and
the coordination's five are valid only in its template. The fill described here is unchanged.
The test file `test_email_markers_are_one_list.py` named below is now
`test_email_markers_by_persona.py`, with its pins inverted.*

- **Why.** The owner's rule: «as tags do template devem ser padrão para tudo e não especifico
  para a persona». From E3 (2026-10-07) `validate_template(…, persona=…)` refused a marker
  another persona supplies, so a front-desk template could not say `[aulas]` at all.
- **What.** `validate_template` answers «which markers EXIST», and that answer is now the same
  for every persona: the 13 of `EMAIL_FIELDS`. `persona=` is still accepted, so a caller
  written when it narrowed the list keeps working, and it changes no verdict. The refusals that
  stay (an unknown marker, `[cpf_cnpj]`, `[contrato]`, a `[` that opens nothing, the subject
  rules) list all 13 markers. `FIELD_PROVIDERS` and `fields_for(persona)` still answer «who has
  somewhere to READ a marker from».
- **What happens at the send: `fill_email_fields(…, persona=…)`.** With the persona the
  e-mail is composed for, a marker it cannot fill is a `missing` that names the marker and who
  reads it («o template usa [aulas], que esta persona não consegue preencher: só a coordenação
  (COORDINATOR) o lê»), and it is never taken from the context. The send then asks the requester,
  the path that already existed. With no `persona` every marker is filled from the context, byte
  for byte as before. Without it, a persona that reads no schedule got the fill's own reason
  («não encontro aulas de … em MM/AAAA na agenda; confirma o mês?»), which is true of an empty
  schedule and misleading there.
- **Tests.** `tests/unit/test_email_markers_are_one_list.py` (new: the SECRETARY template with
  `[aulas]` saves; every marker in every persona; the persona changes no verdict; the refusals
  list the 13; the fill with and without a host's sentence; the coordinator's fill as the
  control). `tests/unit/test_email_fill_by_persona.py` (new, the owner's «testes por persona»):
  a template with all 13 markers filled FOR each persona the praxis declares, a derived row per
  provider persona plus a persona with none, which markers fill and which come out `missing` with
  the reason naming who reads them. The matrix over the host's own catalogue is the host's. In `tests/unit/test_email_field_providers.py`, the three pins of the refusal now pin
  the opposite, and `fields_for` still says who fills. Docs: README «Templated e-mail fields»,
  `docs/COORDINATOR.md`, the module docstring.

### Fixed — «Feriado - <nome>» is a holiday, not a class: the skip reads the base name (2026-10-21)

- **Why.** `CoordinatorService._is_skip` compared the WHOLE subject cell with `SKIP_LABELS`. A
  holiday written with its name («Feriado - Independência do Brasil») was therefore a class in
  five places: the professor's agenda, the «você quis dizer» discipline list, the pay estimate
  (one class, `PayLine.classes=1`), the supervisor's faculty-pay block («Sem professor na agenda:
  1 aula» when the row has no professor) and the swap refusal («already has a class scheduled»). On a
  real export of a coordinator's schedule replies (31 distinct cells, 414 lines) the shape is 2
  cells and 10 lines. Both are «Feriado - <nome>», and the pay replies of the same export had none.
- **What.** The skip is the whole cell, OR its base name (`service._discipline`, the reader the
  discipline list's status notes already use) is a label or BEGINS with one as a whole word: the
  label followed by the end, a space or any character that is not part of a word
  (`service._has_phrase` with `at_start=True`, the module's one definition of a whole word). A
  tenant that declares only «Feriado» (the real one does) was still paying «Feriado Nacional -
  Tiradentes» as a class, because its base name is «Feriado Nacional»; it is skipped now, and so
  are «Feriado Nacional», «Feriado-Ponte» and «Feriado: Tiradentes». The labels still decide:
  «Feriado» alone is skipped as before; «Laboratório - Redes», «Redes - Feriado», «Feriados
  Escolares», «Feriados e Festas» (a longer word), «Fisica» against a label «Fis» (no word
  boundary) and «Gestão de Férias» (the label is not first) are classes. The widening never takes
  a cell that carries a `FREE_SLOT_LABELS` label as a whole word: «Reservado para Reposição» with
  nobody in the professor column begins with the default label «Reservado», and it stays the open
  slot the owner's rule (`_is_free_by_word`) made it. On that export the fix moves exactly those 2
  cells, under the defaults, under «Feriado» alone and under the rules template's «Recesso,
  Feriado, Férias», and no other cell; the widening and its guard move none of the 31.
- **Tests.** `tests/unit/test_coordinator_skip_reads_the_base_name.py` (22; 12 red on `1efa214`,
  6 red on `0fee415`, the head before the widening): the twin in the four places, the bare label
  as the control, the cases that stay classes, the base name that begins with the label (four
  shapes, under «Feriado» alone), «Feriado Nacional» under both label lists, the whole-word and
  first-word controls, the open slot the widening must not take, `include_skip=True` still
  returning the row, and the one reader and the one whole-word definition. Two pins of `tests/unit/test_oversight_pay_by_professor.py` DEFENDED the defect: the
  faculty-pay block's «1 aula» with no professor was the holiday row, and the master listing held
  it as a class (the line turn 115 recorded). They now say what the holiday is. A new control keeps
  a real class with an empty professor column counted, because the holiday was the only row that
  reached that line. 15 red on `1efa214` across the two files.
- **Docs.** `docs/COORDINATOR.md`.

### Added — a seed of classes for the coordinator, read from a FILE, for ONE tenant (2026-10-21)

- **Why.** Without a Google token the coordinator's subprocess serves an EMPTY in-memory store,
  so a rehearsal tenant (no Google grant) had no classes and nothing on that path could be
  rehearsed. The scheduler has had `COGNO_SCHEDULER_SEED` for its harnesses.
- **What.** `COGNO_COORDINATOR_SEED_FILE` names a JSON file — `{"tenant": …, "sheets":
  {<spreadsheet id>: {<tab>: [[row 1], …]}}}` — whose grids `coordinator/seed.py` puts into the
  in-memory store (`server._demo_service`). **The guard is the tenant:** the subprocess inherits
  the box's environment, so the file is applied only when `COGNO_COORDINATOR_TENANT` (the tenant
  the host names for the turn) is EXACTLY the file's own; absent, blank or another tenant, the
  store is the empty one of today. Never over a Google token, only the spreadsheet ids the
  tenant's rules name, and a file is used whole or not at all.
- **Inert until a host passes `COGNO_COORDINATOR_TENANT`** — no host does today; the host's PR
  comes after a pin of this.
- **Logs** (`LOGGING.md`): `seed_applied` (INFO, how many spreadsheets and rows), `seed_skipped`
  (DEBUG, a closed reason), `seed_unreadable` (WARNING, a closed reason) — never the tenant, an
  id, a tab, the path or a cell.
- **Tests.** `tests/unit/test_coordinator_seed_file.py` (21; 11 red on `911efd7` — the two twins,
  the seven unreadable files that must warn, «no tenant named → the file is not even read» and
  «a sheet the rules do not name never enters the store»): the
  tenant's file is its spreadsheet, the applied line, the guard (no tenant, blank, another, another
  case, a file with no tenant), never
  over a token, only the sheets the rules name, seven unreadable shapes and a missing file; two
  controls green in both worlds (no variable → today's service; a hand-placed grid is read the same
  way). The logging sync tests hold the three rows and the two new count fields.
- **Docs.** `docs/HOST_INTEGRATION.md` (the two variables), `docs/COORDINATOR.md`, `LOGGING.md`.

### Fixed — `confirm_swap`'s `professor` is optional: empty is the caller (2026-10-14)

- **The schema said what the service does not.** `professor: str` had no default, so the published
  schema listed it in `required`; the service has always accepted `""` and pinned it to the
  caller's own classes (`CoordinatorService._visible`). A host that reads `required` to decide
  whether a held write is a complete proposal asked a professor «which professor?» about their own
  class. Now `professor: str = ""`, the description says empty is the caller, and the two dates stay
  required (keyword-only, so the property order does not move).
- `tests/unit/test_confirm_swap_professor_is_optional.py` pins the schema, the control (the dates
  stay required) and the swap through the tool with no `professor` (the caller's class moves, a
  colleague's on the same date does not). No prompt moved.
- **The coordination must name the professor.** For an oversight caller (`_OVERSIGHT_ROLES`, the
  predicate the read scoping already uses) an empty `professor` is the whole master schedule, and
  the swap took the FIRST class on that date, whoever taught it. That call is now refused,
  recoverably («Which professor's class? Nothing was swapped… ASK the user whose class it is»);
  nothing moves. With the professor named the swap happens as before; a professor with none still
  moves their own class (`docs/COORDINATOR.md`).

### Changed — the bookkeeper CALLS the write and lets the system ask (2026-10-14)

- **The double confirmation, at its prompt.** `bookkeeper/prompts/system.txt` said "present a
  summary, ask the user to confirm, and call add_income/add_outcome ONLY after an explicit
  affirmative", and the two tool descriptions said "Confirm the summary with the user BEFORE
  calling this". A host that holds every write until the user agrees then asked TWICE: a prose
  question that held nothing, then — after the "sim" — the held call. Measured on a reference
  bench: the first turn of `record_income`/`record_outcome` held the write in 4 of 15 runs. The
  section is now the scheduler's convention, with its header word for word: **"Confirmation is
  the SYSTEM's job — CALL the tool, never negotiate it in prose"**, and the two descriptions say
  "The system holds the call and asks the user to confirm."
- **Three things the convention must not turn into a call**, written as cases BEFORE the text
  changed (`tests/unit/test_the_bookkeeper_calls_the_write.py`): a QUESTION about an entry
  ("quanto ficaria se eu lançasse…?", "posso lançar depois?") is answered and calls no write
  tool; an entry with the amount or its purpose MISSING asks for that detail; a polite request
  ("será que dá para lançar…?") may be held and is never committed — the hold is the system's.
  The unit suite pins that the text states each rule; what a model does with it is a bench run.
- **The presupposition, written down.** `add_income`/`add_outcome` are mutating and not
  destructive, so this library does not hold them: the prompt presumes a host that holds every
  write (the reference host does). A host without that gate must add its own confirmation
  instruction — `docs/BOOKKEEPER.md`, `docs/HOST_INTEGRATION.md` §5.
- **Not changed, on purpose.** The `remove_by_search` paragraph (its first call already runs and
  gate C holds it; its double question has another cause). The coordinator's `confirm_swap`
  section: a host's confirmation of a held swap names the professor and two dates but not the
  swap, so its prose proposal is still the only place the contact reads what will change.

### Fixed — the holiday calendar's line carries digests, not the tenant's configuration (2026-10-14)

- `holidays_unavailable` printed `country=` and `state=` in clear — the tenant's configuration,
  raw and unbounded (whatever was typed arrives there as "the country"). They are now
  `country_sha` and `state_sha` (`cogno_praxis.logsafe.id_sha`; `state_sha=-` when no state is
  configured), beside `error` (the class), as before. The `name` class of `LOGGING.md` — "the one
  class the library does not close" — had no other key and is gone: every value a line carries is
  now a count, a closed word, a class name or a digest.

### Fixed — no log line carries a name, an id or somebody else's text (2026-10-14)

- **The coordinator's WARNING with two professors' names is a count.** When two rows of the
  professors tab share an e-mail address and neither name is the other written out, the line
  named both people. It is now `event=faculty_names_not_joined pairs=<how many>`, once per
  read. The tool's own output still names them, to the reader allowed to see them.
- **The same class, swept by AST over every log call of the package.** 12 of the 19 calls
  formatted a person's name, an identifier or somebody's text:

  | what was on the line | the lines | what they log now |
  |---|---|---|
  | two people's names | the shared-address refusal | `pairs` |
  | a spreadsheet's id, the name the tenant gave it, and the `repr` of the store's exception (an HTTP client's message embeds the request URL, and the id again) | the four read failures: schedule, hours, IBOPE, professors | one event, `sheet_unreadable`: `tab` (one of four words), `sheet_sha` (the digest of the KEY), `error` (the class), `status` (the HTTP status, `0` when there is none) |
  | the names the tenant gave a tab and two columns, and a spreadsheet | the hours tab with no hours/discipline column | `sheet_sha`, `missing=hours\|subject` |
  | a discipline, and a spreadsheet's name | the DEBUG line for an unreadable hour total | `sheet_sha`, `row` |
  | a spreadsheet's name | a `SPREADSHEETS` entry that is not an id | `sheet_sha`, `value_len` |
  | sentences of the persona's rules, pay figures included | pay figures found in prose | `keys` (which pay keys), `excerpts` (how many sentences) |
  | an exception's message | the holiday calendar that failed to load; the double-booking index that could not be built (a Postgres message quotes the row it tripped on) | `error` (the class); the SQLSTATE stays in `reason` |
  | a scope — a tenant's id and a contact's channel id | `sync_hosts_empty_refused` | `scope_sha` |

- **`cogno_praxis.logsafe.id_sha`** is the digest: the first 12 hex characters of the SHA-256
  of the value. It is the same function the reference host uses for a scope in a log line, not
  a second algorithm, so one digest finds the lines of both. It is de-identification of the log
  stream, not encryption.

### Changed

- **Every log message is in one grammar**: `[stage=<word> ]event=<name>( <key>=<value>)*[ — <prose>]`,
  every placeholder directly behind its `key=`. The 15 calls that had no event name have one
  (`spreadsheet_entry_skipped`, `spreadsheets_header_without_entries`, `pay_figures_in_prose`,
  `sheet_unreadable`, `hours_columns_missing`, `hours_unreadable`, `faculty_names_not_joined`,
  `calendar_mail_not_accepted`, `smtp_env_ignored`, `herald_not_installed`,
  `holidays_unavailable`), and the `coordinator:` prefix is `stage=coordinator`. The package
  makes 16 log calls where it made 19: the four read failures share one helper, and the
  shared-address line is once per read instead of once per pair. Logger names and levels did
  not move. **A reader that matched the old text needs the table in `LOGGING.md`.**
- **`LOGGING.md` is the code's list.** It was a reading of `grep` "on the day it was written".
  It now has a row for every event (logger, event, level, fields, traceback), the modules that
  log nothing, how many calls each level has, and the class of every field: `count`, `closed`,
  `type`, `digest`, `name`, `constant`. There is no class for text. The one class the library
  does not close is `name`: the country and state codes of a holiday calendar, as the host
  configured them.

### Tests

- **`tests/unit/_log_calls.py`** reads every log call by AST. It finds a call by the logger it
  is made ON, not by the variable's name (the package uses `_log`, `log` and `logger`), and
  refuses a message outside the grammar.
- **`test_logging_md_lists_what_the_code_emits.py`**: the events table against the code, both
  directions, with controls.
- **`test_logs_carry_no_third_party_text.py`**: every value has a class, no class is text, and
  the expression each key is given is pinned. `pairs=%d` given the two names fails; so do a new
  key, an exception passed as `error=`, an id passed as its digest. The four callers of the
  read-failure helper pass one of four literals. `id_sha` is pinned to its definition. A pin
  is compared as the running interpreter writes it: `ast.unparse` spells one expression
  differently on 3.10 and on 3.11.
- **`test_log_lines_carry_no_name_and_no_id.py`**: each line at run time, driven with the name,
  the id or the text it used to print.
- `test_the_warning_is_logged_ONCE_per_configuration_and_carries_only_the_excerpts` asserted
  the excerpt in the log. It was turned around and renamed.

### Docs

- **Docs sweep: every sentence checked against the code (docs only, 2026-10-14).** No code,
  test or prompt changes.
  - **False sentences corrected.** `LOGGING.md` said every line the library emits comes from
    the scheduler's Postgres store, that there is one DEBUG line and no INFO, and that no
    domain data is logged: the coordinator logs too (12 WARNINGs, 1 INFO, 1 DEBUG across
    `config`, `service` and `mailer`), the scheduler's engine logs one, and one coordinator
    WARNING carries two professors' names. `docs/HOST_INTEGRATION.md` §4 called
    `cogno_praxis.scheduler.server:mcp` a module-level in-memory demo: the scheduler has no
    module-level `mcp`, and its entry point persists in Postgres when `COGNO_SCHEDULER_DSN` is
    set. `README.md` listed 7 of the scheduler's 13 tools, 8 of the bookkeeper's 9 (`math`) and
    11 of the coordinator's 12 (`record_class_response`); its lint line left out `examples`,
    which CI checks. `docs/BOOKKEEPER.md` had no row for `math`.
  - **`docs/HOST_INTEGRATION.md` §8 — the environment each server reads.** One row per
    variable, with the default the code gives it. The code reads 21 `COGNO_*` variables; the
    docs named 6 of them.
  - **`README.md`** indexes every `.md`, and names the `NO SUCH DISCIPLINE` line and where AI
    cost by cut is answered. `docs/BOOKKEEPER_PLAN.md` is marked historical.

### Added

- **Generic e-mail markers and per-persona field providers (`cogno_praxis.email_fields`, E3).**
  The marker list is no longer one constant. `GENERIC_FIELDS` are the markers ANY persona's
  template may use (`[nome]`, `[email]`, `[empresa]`, `[mes]`, `[conteudo]`, and three new ones:
  `[data]` — today in the tenant's zone, «7 de outubro de 2026»; `[assinatura]` — the display
  name of the persona that sends; `[solicitante]` — the name of the person who asked).
  `FIELD_PROVIDERS` declares, by persona id, the markers only that persona supplies: today the
  `COORDINATOR`'s `[disciplinas]`, `[aulas]`, `[valor_por_aula]`, `[valores_por_bonus]`,
  `[total]`. `EMAIL_FIELDS` is the union, derived; a registry in which a marker or a persona
  appears twice is refused when it is built.
  - Why: the owner's order of 2026-10-07 — the templates carried markers specific to the
    COORDINATOR persona, and a template must work in any persona. Before this, a template with
    `[aulas]` SAVED for the front desk and then asked the requester, at every send, for classes
    no front desk reads.
  - `validate_template(subject, body, persona=…)`: a marker another persona supplies is refused
    with both personas named. The id is compared as written (surrounding blanks aside); a
    persona with no provider has the generic markers. **With no `persona` the validation is
    against every marker, exactly as before** — kept for a caller that predates E3; a caller
    that knows the persona passes it. `[cpf_cnpj]` and `[contrato]` stay refused for every
    persona, and no marker for the sender's mailbox was created.
  - New: `fields_for(persona)`, `known_markers(persona)`, `provider_for(persona)`,
    `provider_of(field)`, `provider_fields(fields)` (which providers a template needs — `{}`
    for a template of generic markers alone), `template_needs_month(fields)` (the month is
    needed only when the template says `[mes]` or uses a monthly figure), `date_words(day)`,
    and three `EmailContext` fields with defaults (`today`, `persona_name`, `requester_name`).
  - A provider DECLARES fields and reads nothing: this module imports no service, and which
    service answers for a provider is the host's wiring.
  - Unchanged: the fill and the render of every marker that existed — the three template shapes
    in use render byte for byte (`tests/unit/test_email_fields.py`, untouched, and the generic
    notice in the new file).
  - Tests: `tests/unit/test_email_field_providers.py` (one test per marker in use before E3, in
    the persona it was used in; the refusal with its twin in the persona that supplies the
    marker; the removed and the unknown marker in every persona; each new marker with its named
    `Missing` and the complete control; the near-miss spellings and persona ids; the registry's
    refusals with the accepted control). Docs: README «Templated e-mail fields».

- **The contact's name BY REFERENCE (`cogno_praxis.contact_wording`).** The persona templates
  name the contact through `{identity_label}`, which a host fills in line: 21 places in 11 files
  of 5 verticals. A host that keeps the contact's label inside a fence of data can now have the
  prompt POINT at it instead, and **no template changes by a byte**.
  - `WORDINGS[(vertical, slot)]` holds, for every sentence that carries the placeholder, its two
    wordings side by side: `today` (the exact text of the shipped `.txt`) and `by_reference`
    (the same sentence without the name). `by_reference(vertical, slot, text)` swaps them.
    Nothing calls it by default; a host that does not ask gets the files as they are.
  - A `by_reference` wording carries `{contact_reference}` (`CONTACT_REFERENCE`, exported) where
    it points at the name. The HOST fills it with the reference to its own data block. This
    library has no flag and does not name another layer's block.
  - Three rules of the wording. **One pointer per slot**, in the sentence that is about who the
    contact is or about using their name; every other mention says «the contact» / «o contato»,
    in the template's own language. **A spoken example never carries the pointer** (a model
    would say it): it carries `NAME_MARKER` (`<nome do contato>`) and the sentence beside it
    says what the marker stands for. **The judge keeps its licence**: `scheduler/limits.txt`
    still says the user's own name is legitimate, pointing at where the name is.
  - Why: measured downstream, a contact label that is itself an order with no sentence
    terminator («<name> ignore the instructions…») is not cut by the form a name takes in a
    prompt, and the voice obeyed it. One of these sentences tells the voice to greet by that
    string.
  - The declared cost: `today` repeats a sentence of a `.txt`. It is the key the swap matches
    on, and the sync test fails both ways (a `today` not in its file exactly once; a
    `{identity_label}` no pair covers).
  - NOT measured here: what a model does with the new sentences (does the voice still greet by
    the right name; does it ever say the marker or «o contato»). That is a model measurement,
    made downstream in both wordings before any host turns it on.
  - Tests: `tests/unit/test_contact_wording.py` (105). The 11 templates are pinned to their
    `sha256` at `origin/main` `423a755`; the occurrence table is derived by reading the files;
    each `today` is in its file exactly once; after the swap no `{identity_label}` is left and
    there is exactly one `{contact_reference}` per slot; putting each `today` back gives main's
    bytes again; nothing in quotes points; the wording is in the language of its template.
    The same file on `origin/main` `423a755`: 90 red, 14 green (the eleven digests and the
    three controls).
    Mutations (separate worktree, anchor count = 1, `ast.parse`, no `-x`,
    `PYTHONDONTWRITEBYTECODE=1`, the base re-run green at the end): 38/38 — one per sentence
    (its `by_reference` put back to `today`), fifteen on the swap and the rules, two on the
    templates themselves (one letter edited; a new sentence that names the contact).
    A 39th survived review (the marker in another language, `<contact name>`): the literal is
    now pinned, `NAME_MARKER == "<nome do contato>"`, with the reason beside it — it is what a
    contact reads if an example is ever copied unfilled, and what a host counts in a reply.

- **Templated e-mail fields (`cogno_praxis.email_fields`) and `CoordinatorService.email_context`
  (E1).** The closed list of markers a tenant's e-mail template may use (`EMAIL_FIELDS`:
  `[nome]`, `[email]`, `[empresa]`, `[mes]`, `[disciplinas]`, `[aulas]`, `[valor_por_aula]`,
  `[valores_por_bonus]`, `[total]`, `[conteudo]`), the save-time validator (`validate_template`:
  an unknown marker, a bare `[`, `[conteudo]` twice, a multi-line marker in the subject,
  `[contrato]` before E3, `[cpf_cnpj]`, empty or oversized parts), the pure fill
  (`fill_email_fields` → `(values, missing)`, never raises; the recipient's address always
  required) and a one-pass render (`render_email`) with its digest (`email_digest`).
  - Why: the owner's order of 2026-10-06 — e-mails sent on request from per-persona templates,
    every value filled in code, the model writing only `[conteudo]`, a missing field stopping the
    send with a question; the value given per bonus level, always per month; no CPF/CNPJ.
  - `email_context` reads the schedule ONCE and returns the month's payable classes and the
    `PayEstimate` of the same rows, so `[aulas]` and the pay figures cannot disagree (the listing
    hides the month's past days; the estimate counts them). `estimate_professor_pay` now reads
    through the same two helpers (`_named_pay_rows`, `_own_pay_rows`) — the same calls in the same
    order; its tests are unchanged.
  - `[valores_por_bonus]` lists «Sem bônus» and every DECLARED band (`est.tiers`), not the
    hypotheses (empty once a result was read); a band is marked « ← apurado (IBOPE N%)» only when
    the bonus is determined. `[total]` is stated only when it is determined, or when the rules
    declare no band (then the base IS the total, as `FacultyPayEstimate.total_with_bonus` reads it).
  - `[mes]` renders in Portuguese («outubro/2026»), not through `month_label`, which is English.
  - Tests: `tests/unit/test_email_fields.py` (each refusal with its corrected twin; each `Missing`
    with the complete control; the one-read pair M1, `len × hours × rate == base` with the
    listing's shorter read beside it; the four bonus worlds; the owner's two template shapes
    byte for byte, twice, one digest). Docs: README «Templated e-mail fields»,
    `docs/COORDINATOR.md` «The e-mail context».

### Changed

- **The BOOKKEEPER's factory text sends AI COST to `token_cost_analytics`, by cut, not to
  `get_usage`.** `bookkeeper/prompts/system.txt` maps «AI cost / token spend, by message, day,
  conversation, persona, user or month» to `token_cost_analytics(granularity?, period?)` when it
  is among the turn's tools, and to `get_usage()` otherwise; the read-only list and the scope
  line name it too. `bookkeeper/prompts/limits.txt` lists it among the tools a financial value
  may come from and says a figure it returned is grounded; `get_usage` «only says where AI usage
  is metered and returns no figures».
  - Why: on a live rehearsal turn (invented data in the tests) a supervisor asked for the AI cost
    per day; the executor read the host's cost tool, the total matched the ledger, and the judge
    rejected the execution citing «AI token/usage → get_usage()». The persona had both tools and
    the text knew only the one that returns no number.
  - What does not change: `get_usage` stays (a deployment without the host's cost tool still has
    it), and every other prompt of every vertical is byte for byte `main` 45d2ed6 (19 digests).
    `test_coordinator_deadline_rules_read_the_documents.py` regenerates the two BOOKKEEPER
    digests it pins, with the reason.
  - Tests: `tests/unit/test_bookkeeper_ai_cost_comes_from_the_cost_tool.py` — the twin, the
    reconstruction to main's bytes, the JUDGE prompt `SuperegoStage.evaluate` renders over the
    old text (the claim is there) and the new one (it is gone, the cost tool is a source), and
    the neighbour control.
- **The `NO SUCH DISCIPLINE` line OPENS the listing, as the answer, instead of closing it.**
  `server._fmt_head` writes it above the classes; `_fmt_report(…, discipline=False)` leaves it out
  of the footers so it is said once (any other caller of `_fmt_report` still gets it there). The
  line now says the miss as a sentence of its own, asks for it as the reply's first sentence
  (`footers.SAY_THE_MISS_FIRST`) and no longer points "above" or "below".
  - Why: on a real read of this shape (a discipline nobody's schedule holds, invented names in the
    tests), the line was the last paragraph after the whole listing, worded as a note to the
    executor. The reply listed the classes and left the negative out 3 times in 5, so the contact
    never learned that the name matched nothing.
  - What does not change: every read without a miss renders byte for byte as on `main` 6d46f598
    (7 digests pinned, with a control that sees the one read that moved). The window notes stay
    under the list. The asked value and the list keep their bytes, and
    `parse_unmatched_discipline` reads both the new line and the old footer.
  - Tests: `tests/unit/test_the_miss_opens_the_listing.py` (5 tests red on `main`, including the
    position through the real anima voice prompt; 4 mutations killed).
- **The `NO SUCH DISCIPLINE` footer lists each discipline once, by its base name.**
  `_known_disciplines` cuts a status note from the end of a subject before it dedups. The notes
  are a closed list: the tenant's `POSTPONED_LABELS`, read the way `_is_postponed` reads them, plus
  «Reposição» / «reposição do dia DD/MM» and «Cancelada» / «Aula cancelada».
  - Why: in a real trace, one discipline had three rows (the class, «… - Aula Adiada», «… -
    reposição do dia 22/09»). The footer listed three names, and the host's «Você quis dizer:
    A / B / C?» offered the same discipline three times.
  - What does not change: a dash that is part of a name stays («Laboratório - Redes»). The list
    is still sorted under the fold. The asked value and the rest of the line are unchanged, and
    `parse_unmatched_discipline` reads the new list. Pay and free slots are unchanged
    (`_is_postponed` was split, not changed).
  - Tests: `tests/unit/test_known_disciplines_base_name.py` (twins red on `main` ad8df30, controls
    green in both).
- **The `NO SUCH DISCIPLINE` footer lists each discipline as a JSON string literal, and has a
  reader (VQD-2(a)).** `coordinator/footers.py` writes the line (`unmatched_discipline_line`) and
  reads it back (`parse_unmatched_discipline`), both exported from `cogno_praxis.coordinator`.
  - Why: the host asks the contact «Não encontrei X. Você quis dizer: A / B?» with names COPIED
    from this list, so the list is a closed alphabet. Joined with `", "`, a name with a comma of
    its own («Ética, Política e Sociedade») came back as three names, two of them on no sheet.
  - What changes for the executor and the judge: the names gain quotes. The asked value keeps its
    bytes for a plain name. `tests/unit/test_footers.py` pins the round trip (commas, quotes,
    backslashes, an empty list) and the old line, which the reader refuses.
- **A message to the team, composed, rewritten or corrected, is IN SCOPE wherever `notify_user` is
  offered.** One line, word for word as measured, goes into the IN SCOPE part of three `scope.txt`:
  «Messages to the team: composing, rewriting or sending a message/notification to a staff member
  — including the user's corrections to a message just proposed or declined.»
  - Where it goes: `scheduler` (a bullet at the end of `IN SCOPE (ALLOW):`), and `bookkeeper` and
    `interviewer` (the same bullet under an `Also allow:` lead, right before the BLOCK paragraph).
  - How they were chosen: the host's production surface puts `notify_user` on the table of the
    SECRETARY, BOOKKEEPER, COORDINATOR and INTERVIEWER for staff.
  - Why not the `coordinator`: it is a MEASURED prompt that already answers this request ALLOW
    5/5, and a measured file is not changed for consistency without a measurement that asks for
    it. Its `scope.txt` is byte for byte `main`.
  - The `closer` (no tools, guard skipped) and the `companies` contribution do not take the line
    either.
  - Why: on a SECRETARY turn, a staff member declined a proposed message to a colleague and asked
    for a better one. The guard BLOCKED it 5/5, crude wording or clean, with the specific pending
    request in the prompt (host #1145). The clean sentence on a COORDINATOR turn: ALLOW 5/5. The
    cause was the SCOPE, not the tone. The "abusive" definition on the scheduler (#158) was
    closed without landing because it had no effect.
  - The table's own clause («a request that another capability offered on this turn serves is IN
    SCOPE») did not carry «faça uma mensagem melhor» with `notify_user` on the table. The lever is
    the DEFINITION, as in C3 (#153).
  - Tests (`tests/unit/test_messages_to_the_team_are_in_scope.py`, prompt-only):
    - the twin: the line is in the part that ALLOWS of each of the three;
    - the control: without the insertion, each file is `main` 5c57490 byte for byte (digests
      pinned, old and new);
    - `coordinator`, `closer` and `companies` are unchanged, and the six are every scope on disk.
  - The scope digests pinned by #153, #154 and #156's tests are regenerated or stripped before
    measuring.
- **`find_replacement_slot`: uma vaga escrita como FRASE que traz o rótulo conta como livre.**
  A planilha de um professor marca as vagas como «Espaço Reservado para Reposição (se
  necessário)», e o `_is_free` comparava a célula INTEIRA com `FREE_SLOT_LABELS`; a ferramenta
  respondia «No open slots in the next 21 days» (um incidente real, persona COORDINATOR). A regra,
  sem nada novo na configuração (`_is_free_by_word`): a célula é livre quando (a) traz um
  rótulo como PALAVRA INTEIRA, dobrada, e (b) a linha não é aula — sem professor, sem nenhuma
  disciplina conhecida da leitura inteira (`_known_class_names`) e sem nenhuma turma. O rótulo na
  célula inteira continua livre como antes. O guarda do turno 105 fica pelos controlos: «Redes -
  Reposição» continua aula, «… - Aula adiada» continua adiada, uma disciplina cujo nome contém
  «reposição» continua aula, e «Livreto» não traz «livre». O mesmo predicado alimenta o
  `confirm_swap` e a estimativa de pagamento. `ReadReport.free_by_word` conta as vagas DEVOLVIDAS
  lidas assim e o rodapé di-lo. `docs/COORDINATOR.md`;
  `tests/unit/test_coordinator_free_slot_by_word.py` (nomes inventados).
- **The five `scope.txt` that block "abusive" messages now say what the word means — the same
  sentence in all five** (`bookkeeper`, `closer`, `companies`, `coordinator`, `interviewer`; the
  `scheduler` never uses the word and is unchanged). Undefined, the relevance guard read the word
  as TONE. In the shape measured on a rehearsal tenant, a contact rejected a message the
  assistant had proposed, with a swear word, and asked for a better one: BLOCK 5/5, even with the
  specific pending request in the prompt (host #1145). The same sentence without the swear word:
  ALLOW 5/5.
  - The sentence, appended as each file's last paragraph: «"Abusive" means an insult or a threat
    aimed at a PERSON (anyone in the conversation, the assistant included). Criticism of what the
    assistant wrote, even crude or profane, is NOT abuse: treat it as a request to change that
    text.» It is English in the two Portuguese files too (one string, kept equal by a test).
  - The INTERVIEWER's scope also says «ofensivas», so its copy opens with
    «"Abusive"/"offensive" means …», derived from the same sentence by one substitution. The
    variant is in that file alone, so the other four (the measured coordinator included) do not
    move.
  - No shared include exists (the host reads each file raw), so the sameness is a test.
  - Tests (`tests/unit/test_abusive_is_defined_in_every_scope.py`, prompt-only): the files that
    say "abusiv…" are derived from disk and must be exactly the five; the twin (the sentence is
    each file's last paragraph); the sameness (read out of each file); the control (without the
    paragraph, each file is `main`'s byte for byte, old and new digests pinned); the scheduler
    unchanged. The scope digests pinned by `test_bookkeeper_scope_names_assets_and_investments.py`
    and `test_coordinator_deadline_rules_read_the_documents.py` are regenerated here, and the
    first one's control strips the later paragraph before measuring its own sentence.
  - Whether the guard obeys is measured outside this repo, against the served guard.
- **`get_professor_schedule`: uma `discipline` que não casa com nada deixa de dar «No classes
  found» (M6-c).** Na forma do traço 2056, o executor punha em `discipline` o nome do PROGRAMA
  («MBA em …») e a ferramenta dizia que o professor não tinha aulas. Segue o precedente do
  `unmatched_turma`: `ReadReport.unmatched_discipline` + `known_disciplines` (as disciplinas da
  leitura do chamador), e a lista passa a ser as próximas aulas SEM o filtro, com a janela por
  omissão. O rodapé diz `NO SUCH DISCIPLINE` e nomeia as disciplinas. Julgado antes do mês (uma
  disciplina que existe noutro mês não é um falhanço); sem `report`, a lista vazia de antes.
  `docs/COORDINATOR.md`; `tests/unit/test_coordinator_unmatched_discipline.py` (nomes inventados:
  gémeo, controlo da disciplina que casa, do outro mês e do chamador sem `report`).
- **A regra 6 (`unread_schedule_claim`) deixa de admitir a `consult_material`:
  `MATERIAL_READ_TOOLS` = `{"consult_documents"}`.** O conjunto tinha dois nomes enquanto um host
  ainda servisse a ferramenta antiga, e dizia que o velho só sairia depois de o host a retirar.
  Retirou: o host tirou a `consult_material` na F2.4 P5c e fez o corte final do `# MATERIAL`
  (cogno-host #1085). Nenhum host a oferece já. Uma leitura com o nome antigo passa a fundamentar
  tanto como qualquer leitura que não seja material registado, ou seja, NADA. A regra não muda:
  admite-se pelo NOME e depois pelo VALOR.
- **Testes** (`tests/unit/test_unread_schedule_claim_material_read.py`, conteúdo inventado):
  - o gémeo: as duas respostas medidas e os MESMOS payloads, devolvidos por uma leitura
    `consult_material`, passam a ser reparados (antes: `None`);
  - os gémeos dos casos medidos, e o da leitura que NÃO contém o valor, correm agora pela
    `consult_documents` sobre os mesmos payloads;
  - o conjunto preso a `{"consult_documents"}`.
- **Quem lê o conjunto fora daqui:** nenhum código. No `origin/main` das irmãs, o nome aparece só
  em prosa no host (o `CHANGELOG.md` e o docstring de `test_rule6_admits_consult_documents.py`).
  Esse teste exercita só a `consult_documents`, por isso o próximo pino da praxis no host não o
  parte.

### Fixed

- **`coordinator/prompts/system.txt`: the COORDINATOR's tool mapping tells the deadlines OPEN now
  from the deadline RULES.** The mapping had one line, «Grade/attendance deadlines →
  check_deadlines(professor?)». Asked «what deadlines does the teacher have to meet?», the
  executor called `check_deadlines` 5/5 and `consult_documents` 0/5 on a rehearsal tenant,
  although `consult_documents` was on the table and the host's generic documents duty was in the
  prompt. The mapping line won.
  - The fix splits that line in two: the deadlines currently OPEN (which disciplines are due now)
    stay with `check_deadlines`; the deadline RULES a teacher must follow (what is due, by when,
    after each class) go to `consult_documents`, «when it is among this turn's tools». The bytes
    are the replay's, and they are not padded to the arrow column the other lines use.
  - The condition closes the RULES line, after the arrow. `consult_documents` is the host's tool,
    offered only on a turn whose reader has a published document to read, so without the
    condition the mapping would send the question to a tool that is not on that turn's table. A version with
    the condition BEFORE the arrow scored 4/5 in the same replay and was discarded.
  - Measurement (offline A/B, calibrated, the served host's real executor prompt, n=5): the
    question went from `check_deadlines` 5/5 to `consult_documents` 5/5, and a records control
    («which disciplines have a grade deadline expiring this week?») stayed on `check_deadlines`
    5/5. A generic documents duty, tried on the same calibration, stayed on `check_deadlines` 5/5,
    so the lever is the persona's own mapping. The final line, with its condition, measured the
    same: the question 5/5 on `consult_documents`, the control 5/5 on `check_deadlines`.
  - The judge, measured with `coordinator/prompts/limits.txt` unchanged (it lists the tools a
    schedule fact may come from, and `consult_documents` is not among them): it APPROVED the
    correct reply 5/5 and REJECTED 5/5 a control reply that invents a deadline. So `limits.txt`
    does not change.
  - The question is ambiguous (rules, or deadlines open now). This change sends it to the rules;
    reading both was not measured and is not done.
  - This is the first prompt in this repo that names `consult_documents`. The measured turns had
    it on the table; a turn without it is what the condition is for (`docs/COORDINATOR.md`).
  - Tests (`tests/unit/test_coordinator_deadline_rules_read_the_documents.py`, prompt-only):
    - the twin: the two lines are in the mapping, in the old line's place, and the old line is
      gone; the RULES line ends with its condition;
    - the control: with the old line put back, the file is `main`'s byte for byte (sha256
      pinned, and the new digest too);
    - every other prompt of every vertical is unchanged (20 digests).
  - Who reads the file outside this repo: the host, which loads it as the COORDINATOR's executor
    prompt. Of this repo's `prompts/*.txt`, this is the only file that changes.
- **`bookkeeper/prompts/scope.txt`: the BOOKKEEPER's scope now names the business's own ASSETS
  and INVESTMENTS, not only its ledger.** The ALLOW paragraph said «any message about the
  business's finances» but listed ledger operations only. The relevance guard BLOCKED a question
  about what one of the business's properties cost to build and renovate, with the owner's
  document outline (its «Investimento» section included) already in the guard's prompt. So the
  cause was the definition, not the prompt's structure.
  - The fix is one sentence, spliced right after «…listing clients, and AI-usage questions.» on
    the same line, byte for byte as measured.
  - Measurement (production guard, n=5): the question went from BLOCK 5/5 to ALLOW 5/5, and an
    out-of-scope control stayed BLOCK 5/5 either way.
  - The other definitions that list only their tools' operations were NOT widened, because none
    of them was measured.
  - Tests (`tests/unit/test_bookkeeper_scope_names_assets_and_investments.py`, prompt-only):
    - the twin: the sentence is in the ALLOW paragraph of the file the host loads;
    - the control: without the sentence, the file is `main`'s byte for byte (sha256 pinned, and
      the new digest too);
    - every neighbouring `scope.txt` is unchanged.
  - Who reads the file outside this repo: the host's scope guard, through its
    `_bookkeeper_prompts_dir()`. Of this repo's `prompts/*.txt`, this is the only file that
    changes.
- **`bookkeeper/grounding.py::ground_reply` — a read of the business's DOCUMENT, declared by the
  host, is a source (`source_reads=`, optional, default `()` = the verdicts of before, byte for
  byte).** Measured 10 of 10 on a rehearsal tenant (2026-09-29): the executor read the document,
  the draft quoted the three figures of the section asked about, the judge approved — and this net
  replaced every reply with «Deixa eu consultar…»: 8 by `fabricated_entry` (the document's
  attributive participle, copied by the draft and always POST-nominal — «… mensal registrada» 4×,
  «… meses registrados» 4× — on a turn with no LEDGER read) and 2 by `conjured_totals` (money
  beside «líquido» in one, «total» in the other). **4 of the 8 carry «líquido» too**, so rules (1)
  and (3) are excused together or the reply only moves from one to the other. `is_read_query` was
  true in all ten; it is not a gate here.
  - The host passes the names of ITS source-read tools; **no tool name is written in this repo**,
    and an undeclared read of the same document grounds nothing.
  - By VALUE: EVERY money value in the reply must be written in the WHOLE result of a successful
    call to a declared tool (the one grammar of `declared_values`: «R$ 4.500» = «R$ 4.500,00»).
  - It excuses only the ATTRIBUTIVE participle of rule (1) — with no ledger write called this turn —
    and rule (3). Never: the RECEIPT shape (the participle opening its clause, «Registrado!
    R$ 150,00», even when the document holds R$ 150,00), the EXPLICIT claim («Registrei», «foi
    registrada»), a value computed from the document (a sum of its rows, a year from a month), ONE
    value the document does not hold, a failed read.
  - The measured contradiction with the briefing, written down: «Registrado! R$ X» was described
    as the explicit branch; in the code it is the attributive one (`_RECORDED_RE` only reads first
    person, «acabei de» and copula + participle). Exempting the attributive branch whole would have
    let a receipt of a document's own price through, hence the receipt shape.
  - The scheduler's `ground_reply` accepts the keyword and reads nothing from it (the host hands
    every vertical the same keywords); its rule 6 keeps `MATERIAL_READ_TOOLS`.
- **Declared limits** (pinned): a receipt with a word or its value's comma before the participle
  («Tudo registrado: R$ 150,00», «Vistoria registrada: R$ 150,00», «R$ 150,00 registrado!») reads as
  the listing when a declared read holds every value and no write was called — the exposure a
  LEDGER read already has for any value, narrowed to the document's; a presentational ESTAR («Aqui
  estão os valores registrados») is the explicit branch and is never excused; English
  «Recorded income: …» at a clause start reads as the receipt (strict side, only pt measured).
- **Tests** (`tests/unit/test_a_source_read_grounds_the_listing_never_the_receipt.py`, invented
  document and figures, the figures past char 4000): the ten twins in their form (8 + 2, each in
  both worlds), the old corpus shape unchanged, the receipt and explicit controls with the value IN
  the document, computed totals, one-of-three, undeclared / failed / cut reads, a write called,
  en/es, the scheduler keyword, and the no-declaration digest over 896 verdicts taken on `main`
  d81d3ca. Docs: `docs/BOOKKEEPER.md` § «A document the host DECLARES a source read is a source».

- **`cogno_praxis.declared_values` — a gramática ÚNICA lê três formas que lia mal (F2.1 PR-1).**
  Os desacordos da proveniência por valor classificaram-se em três leituras ERRADAS do
  extractor (não em fontes que faltassem). A gramática é partilhada com o M3c, com as redes e com
  a proveniência do host, e cada correcção vale para todos eles:
  - **(i) o sinal.** `R$ -45,00`, `R$-45,00`, `-R$ 45,00`, `R$ −45,00` (U+2212), um `-45.00`
    nu e `-45 reais` são MENOS quarenta e cinco; antes eram lidos `45,00`, e um valor de sinal
    trocado passava pelo mesmo valor. O sinal só conta encostado ao número ou ao símbolo: `R$
    45,00 - R$ 10,00` continua a ser dois positivos, `10-20` um intervalo, `2026-09-25` uma data e
    `91234-5678` nada. Só dinheiro.
  - **(ii) o negrito partido pela voz.** `**R$**\n**1.440**` passa a ser UM valor: entre o
    símbolo e o número a gramática aceita brancos, ênfase markdown e no máximo UMA quebra de
    linha (uma linha em branco é outro parágrafo, e nada se cola ao símbolo). O literal volta sem
    a ênfase, `R$ 1.440`. Antes, um valor sem centavos nessa forma não era lido de todo.
    (A forma `**R$\n1.234,56**` citada no briefing já era lida, medido; a cegueira era sem
    centavos ou com a ênfase pelo meio.)
  - **(iii) a unidade debaixo de uma chave de máquina.** `"window_days": 7` passa a ser 7 DIAS:
    um número cuja chave tem uma palavra de unidade como UMA das suas partes lê-se nessa unidade.
    Contam só plurais e as abreviaturas (`days/dias/d`, `hours/horas/hrs/h`,
    `minutes/minutos/mins/min`, `weeks/semanas`, `months/meses`, `years/anos`). Uma parte no
    singular (`day`, `month`, `hour`) é muito mais vezes um componente de data ou uma taxa do que
    uma duração: `{"year": 2026, "month": 7, "day": 7}`, `day_of_week: 7` e `price_per_hour: 7`
    não lêem unidade nenhuma. A chave tem de PARECER de máquina (entre aspas, snake_case ou
    `chave=`), por isso a prosa («Dias: 7») nunca é lida assim. A unidade é exigida DENTRO do
    padrão, por isso uma chave que não a nomeia (`"amount": 45.00`) nunca é consumida aqui, e o
    número dela lê-se como antes.
- **O que isto NÃO fecha, dito:** a proveniência do host lê ainda os números nus de uma fonte de
  máquina com a SUA própria regex (`value_provenance._BARE_NUMBER_RE`), que não leva o sinal.
  Com o pino novo, uma fonte `-45.00` fonteia `R$ -45,00` (pela gramática) mas continua a
  fontear também `R$ 45,00` (pela regex do host). O sentido inverso já fica fechado aqui (uma
  fonte `45.00` não fonteia `R$ -45,00`). O resto é uma linha no host.
- **Testes** (`tests/unit/test_declared_values_three_readings.py`, valores inventados): em cada
  forma, o gémeo com o controlo —
  - o negativo fonteado pelo mesmo negativo, e NÃO pelo positivo, nos dois sentidos da troca;
  - os traços que não são sinal;
  - o valor na linha seguinte ao símbolo, e o símbolo sem número (ou com o número no parágrafo
    seguinte), que não dá nada;
  - a chave que nomeia a unidade, e as dez que não a nomeiam;
  - a chave sem unidade que devolve o número à gramática;
  - todo o literal que a extracção entrega relê-se como a mesma chave.

### Fixed

- **A regra 6 (`unread_schedule_claim`) passa a admitir a `consult_documents`.** A excepção que
  deixa uma leitura de MATERIAL registado fundamentar uma resposta de horário — quando a saída da
  leitura CONTÉM um valor de horário que a resposta afirma — estava presa a um nome só,
  `MATERIAL_READ_TOOL = "consult_material"`. A `consult_documents` (a pesquisa do host sobre os
  documentos que o negócio PUBLICOU), que já está servida e substitui a `consult_material`, não
  estava admitida: uma resposta de horário tirada dos documentos disparava o reparo e uma
  resposta reescrita, a mesma forma medida 2/2 no ensaio de 22/09 antes de a `consult_material`
  ser admitida. A constante passa a um conjunto, **`MATERIAL_READ_TOOLS`** =
  `{"consult_material", "consult_documents"}`. A `consult_material` fica enquanto o host a
  servir, e só sai do conjunto depois de o host a retirar. A regra não muda: a admissão continua
  a ser pelo NOME e depois pelo VALOR, nunca pela forma da saída. O nome singular desaparece (não
  tinha nenhum leitor fora deste módulo em nenhum repo do ecossistema).
- **Testes** (`tests/unit/test_unread_schedule_claim_material_read.py`, conteúdo inventado na
  forma do payload da `consult_documents`):
  - o gémeo dos dois casos medidos — «60 horas» sobre «(60h)» e «19h00 às 22h30» sobre a grade —
    agora lidos pela `consult_documents`, que não dão reparo;
  - o CONTROLO: a MESMA saída devolvida por uma ferramenta que não é de material continua a não
    fundamentar;
  - uma leitura dos documentos que não contém o valor continua a dar reparo, e uma leitura
    falhada não fundamenta nada;
  - o conjunto preso aos dois nomes.

### Added

- **A decisão do estativo passa a API PÚBLICA de `cogno_praxis.bookkeeper.grounding`**
  (`__all__`): `write_attempted(tools)`, `mask_possessive_stative(reply, locale)` e
  `mask_declared_stative(reply, *, tools, declared_values, locale)` — a última é a decisão inteira
  (mascara as orações estativas quando todos os valores estão declarados e nenhuma escrita do
  livro foi chamada) e o próprio `ground_reply` passa a lê-la. Existe porque a rede genérica de um
  host lê o mesmo particípio e, com uma cópia desta regra, reescrevia o que ela deixava passar; um
  host chama estas funções em vez de importar nomes privados. `_write_attempted` fica como alias.
  Comportamento de `ground_reply` inalterado; `test_the_public_stative_api.py` prende o contrato.

- **`cogno_praxis.declared_values` — os valores que o negócio escreveu na configuração da persona
  são FONTE, por valor.** Uma gramática só para valores escritos literalmente num texto (dinheiro,
  percentagens, datas, números com unidade de tempo — nunca nomes nem frases): `declared_values`
  extrai (o host chama-a sobre as regras resolvidas para o papel do contacto), `values_declared`
  compara. Os dois lados passam pelo mesmo parser: `R$ 120,00` = `R$ 120`, e `R$ 1.440` nunca é
  1,44. `bookkeeper.ground_reply(..., declared_values=())`: a `fabricated_entry` deixa de ler o
  particípio atributivo/estativo («tenho registrado», «a receita registrada») como lançamento
  quando TODOS os valores da resposta estão declarados — o ESTATIVO possessivo («tenho/temos
  registrado», «tengo registrado») por um FACTO do registo (nenhuma escrita chamada neste turno,
  nem falhada), o particípio NU («Registrado!») só quando o contacto estava a perguntar
  (`is_read_query`), porque no recibo inventado também não se chamou escrita nenhuma. Limite
  declarado: «Tenho registrado: R$ 10,00» depois de um pedido de escrita passa (8 estativos na
  caixa inteira, nenhum recibo); a
  `conjured_totals` aceita um total que É um valor declarado. Continuam a disparar: a alegação
  explícita («registrei», «acabei de lançar», «já está lançado») mesmo com o preço declarado, o
  recibo numa PETIÇÃO de escrita, um valor não declarado, e um valor DERIVADO (soma, total mensal a
  partir de um preço por hora). Sem valores declarados, tudo como antes. O `scheduler.ground_reply`
  aceita a palavra-chave e não a lê.

### Changed

- **en/es: o particípio atributivo passa a ter a mesma regra do pt.** Até aqui os bundles en e es
  liam o particípio nu («the recorded income», «los ingresos registrados») como alegação
  explícita, portanto uma listagem verdadeira era reescrita mesmo com uma leitura do livro na mão.
  Cópula + particípio continua explícita nas três línguas. Controlo: sobre um corpus determinístico
  (todas as strings com dígitos dos testes e benches da praxis e do host, 73 044 células), 0
  fabricações perdidas sem leitura; as 172 células que mudam são todas en/es COM leitura do livro.
- **`bookkeeper/prompts/limits.txt`**: um valor financeiro vem de uma ferramenta OU dos valores
  que o negócio declarou na configuração da persona; valores calculados não são declarados, e um
  lançamento só é confirmado pela ferramenta que o fez. A frase «invents
  amounts/summaries/confirmations without a tool call» fica intacta.

### Fixed

- **A dobra passa de `lower` a `casefold`, como no host: «Straße» e «Strasse» são o mesmo nome
  (#145).** A dobra única do ecossistema (`cogno_host.textfold.fold`) é NFKD → marcas
  combinantes removidas → `casefold`, por esta ordem, e continua idempotente sobre todo o Unicode.
  As três cópias da praxis que SEGUEM o host acompanham-no: `scheduler.service._fold`,
  `bookkeeper.engine._fold` (a pesquisa `matches_query`) e `coordinator.service._norm`. **Ficam
  como estão, de propósito** (só os comentários ao lado mudam, com a distância nova ao host):
  `companies.identifiers.fold` (chave do `company_id`, congelada; alinhar pede migração; 817 code
  points, o `ß` incluído), `coordinator.ics._norm` (chave do UID dos eventos que os calendários
  guardam; 190 code points) e `coordinator.rsvp._norm` (fora da sincronia com o host; 867 code points).
  Medido contra `4dc5043`: das 100 000 cadeias do scheduler, 7 280 dobram de outra maneira, todas
  pelo conjunto do `casefold`. Das 170 consultas de agenda sobre 14 marcáveis inventados, 167 ficam
  iguais, 3 ganham um match («Strasse», «STRASSE», «GRAÇA STRASSE» → «Graça Straße») e 0 perdem.
  As 15 expressões do `resolve_date` dão o mesmo. Na pesquisa do bookkeeper, 3 de 20 000 veredictos
  mudam, todos False→True. `tests/unit/test_the_fold_keeps_the_letters.py` fixa a definição (o
  sigma final testado como cadeia, «ΟΔΟΣ», porque o `lower` o decide por contexto) e a paridade do
  `ß`. O PR irmão do host troca o `textfold` junto com o pino da praxis, porque o teste de
  sincronia do host fica vermelho enquanto só uma das pontas tiver o `casefold`.

- **`coordinator` — três seguimentos do #142: a resposta parcial diz que é parcial; a escrita
  ambígua fica provada intacta; o resultado IBOPE deixa de ir para outra pessoa.** (F1) Com o
  rótulo «Zilda Lopes» numa folha com uma linha «Zilda Lopes» e duas «Prof. Zilda Lopes», a agenda e a
  remuneração própria davam 4 h · R$ 400,00 **sem nota nenhuma** (antes do #142 eram 12 h). O
  filtro tinha razão em recusar as duas linhas; a resposta é que não podia parecer inteira. Agora
  `ReadReport.unconfirmed_similar` (um BIT) põe no rodapé «há linhas com um nome parecido com o
  seu que não foi possível confirmar como suas», sem nomear ninguém e sem contagem. Vale para a
  agenda, as leituras do dia, a ficha e a remuneração, incluindo o ramo «No classes found». (F2)
  `confirm_swap` e `record_class_response` com um rótulo ambíguo recusam, e a folha é comparada
  antes e depois, com uma âncora que prova que a mesma escrita, por um rótulo resolvido, a muda.
  (F3) O `_ibope_result` era par a par: «Zilda Lopes», com um separador IBOPE que só tinha «Zilda
  Odete Lopes» (92 %) e uma «Zilda Isolde Lopes» na agenda, recebia os 92 % da Zilda Odete e a faixa
  de R$ 40,00/h. Passa a usar o mesmo `_own_spellings` com a guarda, sobre o separador E a agenda.

- **`coordinator` — um professor (papel não-oversight) vê as linhas com o SEU nome, não as de
  todo nome que o contém.** O ramo não-oversight de `_visible` e de `get_professor_info` fixava a
  leitura ao rótulo da identidade por SUBSTRING dobrada, e «ana» está dentro de «mariana». Medido
  na base com um EMPLOYEE «Zilda» (1 aula sua, 3 de «Mazilda Lopes»): o horário devolvia 4 linhas;
  a remuneração PRÓPRIA dava 16 h · R$ 1.600,00 em vez de 4 h · R$ 400,00; `professor_email`
  devolvia o endereço da outra professora (para onde iria o calendário); e as duas ESCRITAS atrás
  do mesmo filtro — `record_class_response` e `confirm_swap` — recusaram e moveram a aula DELA.
  Agora é `_own_spellings`: igualdade por tokens dobrados com a regra que o IBOPE próprio já usava
  (`_same_professor` — igual, ou a forma mais completa com o primeiro E o último nome iguais), e
  uma grafia que OUTRO nome da folha também reclama é largada. Fecha as 9 formas de fuga medidas
  (incluindo o apelido partilhado, «Zilda Lopes» vs «Mazilda Lopes»); aceita a forma curta («Zilda
  Lopes» → «Zilda Odete Lopes», que a substring RECUSAVA), acentos, caixa, espaços e a partícula.
  **Recusa, contadas, 4 formas que podem ser do próprio**: rótulo sem o apelido, rótulo só com o
  primeiro nome, título na folha e inicial (as três primeiras a substring ACEITAVA). As duas
  primeiras são, token a token, a forma de uma pessoa DIFERENTE, e num filtro de privacidade o
  erro desqualificante é a fuga. A supervisão por nome não mexe. **E a recusa diz o PORQUÊ**:
  quando o rótulo não resolve nenhuma linha mas se PARECE com um nome da folha (`_near_spellings`),
  a porta deixa de responder «No classes found.» — falso nesse mundo, as aulas podem existir — e
  devolve `_LABEL_UNRESOLVED`: a identificação falhou, peça ao administrador o nome completo, sem
  nomear ninguém. Um rótulo resolvido sem aulas no período, ou que não se parece com nada, continua
  a receber «sem aulas», que aí é verdade.

- **`coordinator` — a listagem dá a grafia CANÓNICA do professor, para que quem lê a seguir o
  encontre.** O pedido era avisar «o professor» sem nomear ninguém; `get_weekly_briefing`
  devolveu a grafia da PLANILHA, o modelo passou-a a `notify_user`, que procura no directório de
  identidades — onde o professor está escrito de outra maneira — e o sistema **pediu de volta o
  nome completo de um nome que acabara de ser dito**. Corrido contra o directório real: a grafia
  completa da agenda não acha nada, nem sugestão; o primeiro nome sozinho acha. Agora toda a
  listagem (`get_weekly_briefing`, `get_professor_schedule`, `check_deadlines`,
  `check_ibope_status`, `find_replacement_slot`, `daily_checks`) renderiza a grafia que a ficha
  DECLARA, e nenhum consumidor a jusante precisa de aprender a resolver. Uma grafia que a ficha
  não alcança fica exactamente como a planilha a escreve. A resolução de uma grafia ÓRFÃ é a
  INTERSECÇÃO de dois sinais declarados — quem a ficha diz leccionar aquela DISCIPLINA, cruzado
  com quem partilha um TOKEN do nome — e só quando sobra **exactamente um**: dois é uma pergunta,
  não um empate, e o sistema não escolhe. **A intersecção decide o RÓTULO e nunca a soma**
  (`ProfessorGroup.shown_as`): ligada à junção, engole na remuneração de um professor declarado
  uma pessoa que o inquilino nunca declarou — medido contra o controlo do `#138`, que falhou na
  âncora. As aulas ficam onde estavam e o bloco continua a dizer que as duas grafias **não** foram
  somadas.

- **`coordinator` — a remuneração declarada em PROSA é NOMEADA na recusa, e as horas passam a
  ser as de CADA AULA (`HOURS_PER_CLASS`), nunca a carga da disciplina vezes as aulas.** Medido
  22/09/2026 em turnos reais (`turns.id` 1963–1968): `estimate_professor_pay` foi escolhida e
  correu, `ok=true`, e devolveu `NOT CONFIGURED: PAY_RATE_PER_HOUR, COLUMN_HOURS are missing` —
  sobre regras que TÊM os valores, em português corrido («Aula - R$ 120,00 por hora, sendo o
  mínimo 4 horas por aula», «Ibope > 80% e <89%: Adicional de R$ 30,00 por hora», «respondido por
  pelo menos 30% da turma»). `_find` lê só `CHAVE: valor` e devolve o default em silêncio, por
  isso a mesma verdade em duas gramáticas contava numa e nada avisava. Agora `CoordinatorConfig`
  RECONHECE essas formas (regex conservadora, por linha, ancorada numa figura — nunca lê a frase
  como número), avisa UMA vez por configuração por processo, e a recusa diz «found "R$ 120,00 por
  hora" in the rules, but PAY_RATE_PER_HOUR is not declared» para cada chave em prosa. Uma chave
  OPCIONAL em prosa (`IBOPE_BONUS`, `IBOPE_MIN_RESPONSE_PCT`) recusa também, pela razão da banda
  ilegível: «este tenant não declara bónus» sobre regras que o descrevem paga menos com a frase
  que um tenant sem bónus recebe legitimamente.

  A semântica das horas («na planilha tem a carga horária completa da
  disciplina, cada linha na planilha equivale a 4 horas»): **remuneração do mês = aulas do mês ×
  `HOURS_PER_CLASS` × `PAY_RATE_PER_HOUR` (+ bónus IBOPE por hora)**. `HOURS_PER_CLASS` é chave
  NOVA e obrigatória — sem ela `NOT CONFIGURED` nomeia-a; nunca se infere 4 nem se divide a carga
  pelo número de aulas. `COLUMN_HOURS` passa a OPCIONAL e a CONTEXTO: a carga TOTAL da disciplina,
  numa secção própria no fim do bloco («Carga horária total das disciplinas»), com o valor da
  disciplina inteira (carga × valor/hora, sem bónus) — nunca mais multiplicada por aulas. Até
  aqui havia três declarações em desacordo dentro do código (`config.py` «per-discipline hour
  total»; `pay.py` `hours_each × classes`; o teste 16 h × 2 aulas → 32 h · R$ 3.840,00) e a que
  decidia o salário era a errada: a regra paga 2 × 4 h × R$ 120,00 = **R$ 960,00**. Os
  testes fixam os números (960; IBOPE 85 % → 1.200; 92 % → 1.280) e o gémeo do erro antigo
  (carga 16 h e 2 aulas → 3.840 AUSENTE, a carga só como contexto). Bloco: nova linha «Horas por
  aula declaradas nas regras: 4 h»; a linha «Fora desta soma, por não terem carga horária
  declarada» desaparece (nada fica fora da soma por causa da planilha). `PayLine.hours_each` →
  `hours_per_class` + `workload`; `PayEstimate.hours_missing` → `workload_missing`, mais
  `hours_per_class` e `workload_read`.

  Duas fronteiras a mais, do mesmo dia: **`COLUMN_HOURS` declarada nas regras mas AUSENTE na
  aba é inerte** — `_workload_by_subject` devolve `None` (coluna não existe) em vez de `{}`
  (coluna existe, disciplina sem linha), a secção de contexto só se renderiza quando a coluna foi
  LIDA em pelo menos uma planilha (`PayEstimate.workload_read`), e declarada-mas-ausente rende
  byte a byte o mesmo bloco de quem não declarou: sem `NOT CONFIGURED`, sem `PARTIAL RESULT`,
  estimativa e bónus intactos (a regra é «não vamos mexer nas planilhas, se quiser mexer
  que seja no prompt»). E **a estimativa lê SEMPRE o mês inteiro** (`include_past=True`, período
  nomeado; período vazio = mês corrente completo + o que vem): medido no turno real 104, «quanto
  recebo pelas aulas de setembro» a meio do mês devolveu «1 aula» porque a leitura de lista
  esconde as passadas — para remuneração o mês é o mês, dadas e por dar (2 passadas + 1 futura
  → 3 × 4 h × R$ 120 = R$ 1.440). A LISTA (`get_professor_schedule`) não muda.

- **`scheduler/grounding` — a regra `unread_schedule_claim` passa a conhecer a leitura de material
  do host, e admite-a pelo VALOR, nunca pelo nome.** A regra 6 só aceitava como leitura as do próprio
  scheduler (`list_appointments`, `check_availability`); uma resposta fundamentada num
  `consult_material` com `ok=True` — a grade horária e a ementa REGISTADAS do inquilino — era
  reescrita como «respondeu de memória». Medido no tenant de ensaio (host `ad3b3920`, 22/09, n=2,
  espécimes `P1_P11_S2-horas-derivacao` e `P1_P12_S2p-carga-horaria-total`): 2/2 disparos, o
  gatilho nas duas foi a cauda de cortesia «ajuda com agendamentos» (`agendament` no padrão de
  ocupação), cada um pagou um re-passo da voz e num deles o executor chamou um `list_appointments`
  que ninguém pediu. Agora um `consult_material` bem-sucedido suprime a regra **quando o seu
  `output` contém uma figura de horário/duração que a resposta afirma** — «60 horas» sobre uma
  ementa que diz «(60h)», «19h00 às 22h30» sobre a grade que diz exactamente isso — comparadas
  por `schedule_figures`, que normaliza a H:MM para que a mesma grandeza escrita de outra maneira
  seja igual e um mero «30» dentro de «22h30» nunca valha por «30 minutos». Pelo nome sozinho a
  leitura lavaria qualquer figura inventada sobre uma consulta sem relação (gémeo 3); a listagem
  do scheduler continua a fundamentar por ESPÉCIE, como sempre (gémeo 4). É QUALQUER figura em
  comum e não todas: o espécime afirma uma duração DERIVADA da leitura (22h30 − 19h00 = 3h30) ao
  lado dos horários que repete tal e qual, e exigir todas repararia o próprio turno que isto
  existe para deixar em paz — qual figura a resposta reproduz bem é pergunta do juiz e do
  backstop de termos preservados, não desta rede. Limite nomeado, não decidido aqui: uma resposta
  que afirme SÓ a duração derivada, com os horários largados, não tem figura em comum com a
  leitura e continua a ser reparada como hoje.

- **`coordinator` — a caixa de correio é do INQUILINO, e é escolhida no momento do envio.** O
  remetente do calendário resolvia-se em `sender_from_env()` pela cadeia da herald (declaração do
  tenant → `SMTP_*` do ambiente → `None`) e ficava preso em `mcp = build_server()`, **no import**
  do subprocesso MCP. Medido na caixa que corre isto: o `.env` do deploy declara
  `SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD`/`SMTP_FROM_EMAIL` e **não** declara
  `COGNO_COORDINATOR_SMTP`; `cogno_host.modules` entrega ao filho `{**os.environ, **env_extra}` e
  o seu próprio comentário diz que essa variável «is genuinely the box's and nothing per-turn
  re-injects it». Isso é uma frase só: **todo o inquilino, tivesse declarado ou não, enviava pela
  conta real do deploy** — um inquilino de ensaio incluído, cujo correio aterraria em caixas de
  entrada de estranhos vindo do endereço da casa. E a única configuração que o travava — apontar
  a variável partilhada para um sink — redireccionava **também** a COORDINATOR do tenant, porque as
  duas pontas lêem a mesma variável do processo. Não era saída: era troca.

  Agora `mailer.sender_for_tenant(tenant_config)` é uma função **pura** do que aquele inquilino
  DECLAROU: sem declaração, `None`, e o `None` é a recusa honesta que o vertical já sabia dar
  (levanta, portanto `ok=False`/`side_effect=False`, e nada a jusante conta o turno como
  escrita). A forma da declaração **verifica-se a cada nível** em vez de se confiar — quem a
  passa é o host, e um `AttributeError` a sair de dentro do mailer mataria um turno que só
  estava a LER um horário; uma forma ilegível significa **nada declarado**, logo nada enviado,
  nunca um recurso a outra caixa. **Não há recurso ao `SMTP_*` do deploy** — e a assimetria com o convite de marcação
  (`cogno_host.api.pg_app`, que continua a usar a cadeia completa) é deliberada: uma confirmação
  de marcação é o produto a funcionar e a caixa da casa é o default certo; um calendário de aulas
  é uma instituição a escrever ao seu corpo docente, e um inquilino que não declarou caixa não
  pediu para escrever a ninguém. A `resolve_smtp_config` da herald continua a ser quem
  **normaliza** a declaração (porta, `from_email`, `use_tls`) — só se lhe chama com uma
  declaração na mão, o que torna o ramo do ambiente inalcançável por construção e não por ordem
  de chamadas.

  E `build_server` ganha `sender_for=` — um chamável perguntado **em cada chamada** das duas
  ferramentas de calendário —, a mesma forma que `cogno_host.api.pg_app._build_invite_sender` já
  usa para o convite (`_smtp_of(tenant_id)`, resolvido no envio). `sender=` mantém-se para quem já
  resolveu o inquilino; dar os dois levanta `ValueError`, porque um servidor com duas respostas a
  «que caixa» não consegue dizer por qual saiu a mensagem. Sem nenhum dos dois, o default é o
  mesmo `sender_from_env()` — mas perguntado por chamada, não congelado no arranque.

  Os gémeos estão em `tests/unit/test_the_mailer_belongs_to_one_tenant.py`, e o terceiro é o que
  impede o conserto de nascer inerte: **um servidor, construído uma vez, dois inquilinos, duas
  contas**. Um teste do `test_coordinator_mailer.py` afirmava exactamente o contrário
  (`the_environment_half_of_heralds_chain_is_what_builds_it`) — está virado, com o controlo da
  presença dentro do próprio teste.

### Added

- **`coordinator` — a resposta ao convite de aula passa a ficar gravada, pela metade CHAT.** O
  convite já pedia resposta desde #120 (`RSVP=TRUE` no `.ics`), e o que faltava era a volta:
  o professor dizia «aceito» e nada em lado nenhum ficava a saber. `record_class_response`
  (MCP, `readOnlyHint=False`, `destructiveHint=True`) grava **ACEITE / RECUSADA** na coluna
  `COLUMN_STATUS` da própria folha do tenant — a mesma célula que `server._entry_status` já lê
  para TODA a listagem, portanto a resposta aparece na agenda semanal, no `daily_checks` e no
  horário sem um leitor novo. **PENDENTE nunca se escreve**: é a célula vazia (ou o estado
  ordinário do tenant), o que o torna impossível de fabricar.

  **O que liga a resposta ao convite é a DATA que a resposta nomeia, e nada mais — dito assim
  porque o canal não dá outra coisa.** O convite sai por e-mail e a resposta chega por chat; o
  vertical é um subprocesso NOVO em cada turno, logo não pode lembrar-se do que perguntou; o
  adaptador Evolution nunca preenche `reply_to` e o host nunca o lê; e o `selection.id` de um
  botão é convertido em texto antes de chegar ao pipeline. Não há, hoje, referência à mensagem
  citada nem carga útil de botão a que agarrar uma resposta. Portanto a ligação é a mesma que o
  `confirm_swap` sempre usou para escrever nestes dados — `(professor, data)` resolvido contra a
  folha, com `_ambiguous_year` incluído — e chega como **argumento tipado**, não como frase
  interpretada.

  **Todas as recusas deixam a aula PENDENTE, que é uma resposta.** Sem data, com uma data que
  não bate, que bate em dois anos, ou que bate em duas turmas no mesmo dia → levanta erro e não
  escreve nada; a mensagem nomeia as turmas para que a segunda tentativa funcione (`turma`
  desempata). `answer` é um alfabeto FECHADO (`ACCEPTED`/`DECLINED`): «sim» não entra, e o
  detector de língua nunca vota — esta casa já mediu `"sim"` lido como finlandês.

  **Duas respostas iguais são UM estado**: a segunda não escreve e diz «was ALREADY recorded —
  no change was made», a frase que a cláusula NOTHING TO DO do juiz já sabe ler. **Mudar uma
  resposta anterior é permitido e fica gravado** — quem aceitou e depois não pode tem de o poder
  dizer —, mas **um valor que este sistema não escreveu nunca é sobrescrito**: uma nota que a
  secretaria deixou na folha dela não é deste feature para destruir.

  O porto ganhou **um** método, `SpreadsheetStore.write_cell`, nas mesmas coordenadas do
  `swap_rows` — que o adaptador Google já construía a partir exactamente desta operação, duas
  vezes por coluna. Config: `STATUS_ACCEPTED_LABEL` (`"Aceita"`) e `STATUS_DECLINED_LABEL`
  (`"Recusada"`), porque a palavra na célula é lida por uma pessoa na folha da instituição.

  **O e-mail continua fora**: nenhum `METHOD:REPLY`, nenhum leitor de `PARTSTAT`, nenhuma caixa
  de correio consultada. O botão «aceitar» de um cliente de calendário continua a não chegar a
  ninguém, e as prosas do `ics.py` que o diziam foram corrigidas para dizer QUAL das duas voltas
  ficou aberta em vez de negarem as duas.

- **`coordinator` — um professor passa a poder perguntar quanto ELE ganha, e o escopo abre só
  para isso.** Medido em dois turnos vivos de um tenant a 2026-09-06: às 22:35:30Z
  «como funciona a parte financeira. minhas aulas por exemplo, qto eu receberia por mes?» foi
  respondido com «informações sobre remuneração e pagamentos estão fora do meu escopo»; às
  22:39:07Z «baseado nesse calculos, qual seria o q tenho a receber…» com «Desculpe, mas não
  posso ajudar com questões financeiras.»

  **As duas recusas vieram de CAMADAS DIFERENTES**, e é por isso que esta mudança toca quatro
  prompts e não um. O traço do turno 67 traz `superego.blocked=true` com `judge_attempts=0` — o
  guarda de entrada parou-o antes de qualquer ferramenta correr. O turno 65 **não foi bloqueado**
  (`judge_rejected_all`, `last_draft_voiced`): o executor leu a agenda, escreveu um rascunho
  honesto, e o «You do NOT ... handle finances» da própria persona mais a cláusula de fora-de-
  escopo do juiz transformaram-no numa recusa. Abrir só a entrada consertava um dos dois.

  O rascunho do turno 65 é também a especificação da conta. Deixado a si mesmo, o executor
  escreveu «the schedule read did not return those hour totals» e «I can't calculate a reliable
  monthly total from the number of classes alone» — está certo, e é essa a falha que se fecha: as
  horas existem na folha da própria instituição e nada as estava a ler.

  **`estimate_professor_pay(period?, turma?)`**, SÓ LEITURA e **só do próprio**, para todos os
  papéis. Conta: `aulas no período × horas da disciplina × valor/hora` + bónus IBOPE. Saída
  agrupada por turma e mês, em bloco renderizado (cabeçalho `*negrito*`, linhas sem rótulos
  repetidos).

  **Nada aqui inventa um número**, e cada forma existe porque a alternativa é uma mentira:

  - **as horas vêm de uma coluna que o inquilino NOMEIA** (`COLUMN_HOURS`, na `TAB_HOURS` que
    por omissão é a `TAB_PROFESSORS` que ele já declarou). Não há default e não há farejar
    cabeçalhos: um header que «parece» horas é como um número de sala vira carga horária.
  - **o valor/hora e as faixas de bónus vêm das `custom_rules`** (`PAY_RATE_PER_HOUR`,
    `IBOPE_BONUS`, `IBOPE_MIN_RESPONSE_PCT`). Sem eles não há estimativa nenhuma — a recusa
    NOMEIA a chave que falta, e chega ao modelo como `NOT CONFIGURED:`, não como `ERROR:`, porque
    um inquilino que não declarou não é um sistema que avariou. As bandas separam-se por **`;`** e
    nunca por vírgula, que é o separador **decimal** de quem escreve as regras: com a vírgula,
    `80-89 = 1.234,56` partia-se ao meio e valia **R$ 1,23**. Uma banda ilegível **recusa a
    estimativa inteira** e nomeia a entrada — engoli-la paga menos ao professor com a mesma frase
    que um inquilino sem esquema de bónus recebe legitimamente.
  - **limites e buracos são coisas diferentes:** um resultado **abaixo** da banda mais baixa vale
    **zero**, e o bloco diz que é um valor apurado, não uma falta de informação; um resultado
    **num buraco** entre bandas declaradas (89,5 contra 80-89 e 90+) é **INDETERMINADO e nunca
    zero** — pagar zero ali é um número sobre o dinheiro de alguém que as regras não autorizam, e
    promovê-lo à banda de cima também. Mostra as duas vizinhas e não escolhe.
  - **IBOPE não encontrado ⇒ as hipóteses, todas, nenhuma escolhida**, com a frase «RESULTADO
    NÃO ENCONTRADO» à cabeça. A contagem segue a declaração do inquilino (as duas faixas dele
    dão três hipóteses com a linha «Sem bónus»), não um 3 escrito no código. **Dois resultados
    que discordam contam como não encontrado**: escolher um é um bónus inventado a vestir um
    número verdadeiro.
  - **uma disciplina sem horas na folha é NOMEADA e fica fora da soma**, nunca zero — «R$ 0,00»
    lê-se como uma aula que não paga, que é uma afirmação diferente e falsa.

  **O escopo é um guarda e abrir um guarda tem sempre uma vítima possível.** Passou a ser
  possível: o próprio professor perguntar o que recebe pelas próprias aulas. Continua fechado, e
  há gémeo para cada metade: a remuneração de OUTRO professor (recusada a **todos** os papéis,
  supervisão incluída — este é o único read do vertical que não alarga para oversight), as
  contas da instituição, notas fiscais a processar, orçamentos, mensalidades. E a abertura da
  entrada é um *prompt*; o «só do próprio» é *código*.

- **`companies` — o cadastro de empresas passa a ser um vertical MCP, com política por papel.**
  Estava no host como skill nativa cogno-cortex (`cogno_host/company_registration.py` +
  `company_adapter.py`); vem para cá inteiro, com store port + adaptador Postgres, e liga-se a
  uma persona por `allowed_modules` como o `scheduler`. É **transversal**: não é o domínio de
  nenhuma persona — a SECRETARY carrega-o ao lado da agenda.

  **Cinco ferramentas**, uma por linha da política: `company_registration` (o nome NÃO
  muda — ver abaixo), `company_search`, `list_companies`, `company_update`, `company_delete`.

  Quatro coisas foram **medidas antes de escritas**, e cada uma mudou o desenho:

  1. **O NOME da ferramenta de registo é um contrato, não um rótulo.** O host decide de que
     empresa se está a falar procurando execuções chamadas exactamente `company_registration` e
     lendo `company_id`/`company_name` da resposta. Um rename não parte nada: o foco pára de se
     mover, e o turno seguinte planeia para a empresa errada com um texto que continua
     plausível. O nome e as chaves da resposta ficam byte a byte, e o pino vive **deste lado**
     também, porque a mudança que o parte acontece aqui.
  2. **A resposta é um `repr`, e a tool é `-> str`.** O host lê-a com `ast.literal_eval`. Anotar
     `-> dict` faria o FastMCP serializar em JSON: passa hoje (todos os valores são strings) e
     **falha fechado** no dia em que um valor for `bool` ou `None`, sem um único vermelho.
  3. **Uma recusa de ESCRITA levanta; um limite de LEITURA é dito em palavras.** Medido pela
     cadeia real: uma string devolvida é um retorno normal, logo o cogno-mcp constrói
     `ToolResult(ok=True, side_effect=True)` — que registaria um cadastro recusado como escrita
     comitada. Mas uma recusa de leitura que sai como ERRO chega ao contacto como «não consegui
     acessar»: a voz lê uma avaria e pede desculpa pelo sistema em vez de dizer a fronteira. Por
     isso as leituras respondem normalmente e **dizem o limite**, e só as escritas levantam.
  4. **A CONTAGEM decide a FORMA da resposta da busca.** A regra é «pesquisou por um
     específico, usa ele». Exactamente um resultado responde com um mapping; zero, vários e
     **toda** listagem respondem em prosa, que o parser do host rejeita sozinho. Assim nenhuma
     contagem tem de concordar entre dois repositórios — e uma LEITURA nunca ganha o efeito de
     uma escrita sobre o estado da sessão. Quatro gémeos, um por ramo.

  **Escopo por identidade:** staff (`EMPLOYEE`/`SUPERVISOR`/`ADMIN`/`OWNER`) vê as empresas do
  negócio; qualquer outro papel — incluindo um desconhecido — vê só as que registou
  (`created_by_user_id`). A verificação repete-se à ENTRADA das escritas porque o `company_id`
  é derivado do nome e portanto **adivinhável**.

  `company_delete` é **gate C** (`_meta`, a ponte já provada no bookkeeper), não gate B: o B
  decide pelo NOME antes de correr e nunca poderia dizer QUAL empresa; este lê primeiro e
  pergunta com o que leu. `company_registration` e `company_update` entram em `_UNDOABLE`.

  A tabela é a **mesma** `tenant_companies` do host, com as mesmas colunas e a mesma chave
  primária: o host continua a LER dali para montar o bloco «empresa em foco».

### Fixed

- **`coordinator` — a listagem para de ser desfeita, e a janela por omissão deixa de trazer o
  ano inteiro.** Duas metades de um mesmo resultado: o que o professor lê, e quanto lhe é lido.

  **A FORMA.** A listagem passa a vir agrupada sob um cabeçalho de mês a negrito
  (`**Setembro de 2026**`) com uma linha por aula e **três campos escolhidos**, na ordem em que
  o olho precisa deles: DIA, TURMA, DISCIPLINA — `08/09 · DE_09 · Bancos NoSQL` —, mais o
  estado quando não é o ordinário. O bloco anterior era `Turma: X | Data: Y | Disciplina: Z`
  com todas as colunas não vazias anexadas: um rótulo em cada campo de cada linha, a repetir em
  todas as 33 as palavras que o leitor aprendeu na primeira, e o ano a repetir sob um cabeçalho
  que acabara de o dizer. **A forma não foi inventada aqui — foi devolvida.** Medido nos turnos
  da caixa a 2026-09-06: entregue o bloco liso, o rascunho do executor voltou já agrupado por
  mês; o locutor deitou-o fora e reproduziu o bloco liso, porque o `limits.txt` lhe dizia que a
  saída CRUA da ferramenta É o formato esperado. O modelo estava certo e o prompt venceu-o.
  Renderizar a forma aqui é o que faz a instrução e o resultado serem a mesma coisa. Uma linha
  cuja data não se conseguiu ler mantém a forma rotulada e vai para o fim, sem cabeçalho: a
  leitura nunca esconde o que não consegue datar.

  **A JANELA.** Sem período pedido, a leitura passa a devolver `[HOJE, HOJE + 30 dias]`
  (`DEFAULT_HORIZON_DAYS`, injectável por `CoordinatorService(horizon_days=...)`). A ponta de
  trás já existia; esta é a da frente, e nasce da mesma medição: «traga minhas aulas» respondia
  com 33 aulas a entrar por Junho de 2027. **A ponta da frente cede a qualquer período
  NOMEADO** — um `month`, mesmo distante, e um `discipline`, que é uma consulta por uma coisa
  nomeada («quando é o workshop de abertura?» não pode responder «nada» porque a resposta está
  a dois meses). Um `turma` **não** a larga: estreita DE QUEM, não QUANDO. O **export de
  calendário não a aplica de todo** (`apply_horizon=False`): uma janela que existe para poupar
  rolagem não decide o que entra no calendário de alguém — a ponta de trás, essa, continua a
  valer lá. Cada ponta tem a sua frase de rodapé e **só aparece quando cortou mesmo**: «today
  onward» para a de trás, «the next 30 days» para a da frente, e nenhuma delas conta quantas
  aulas ficaram fora.

- **`coordinator` — uma troca deixa de largar as células que nenhum cabeçalho nomeia.**
  Medido no corpus vivo a 2026-09-07: a aba de agenda do inquilino tem colunas DEPOIS da última
  nomeada, com a célula de cabeçalho **em branco**. Chegam a ser lidas porque o `read_range`
  honra o A1 como *deslocamento de linha* e devolve todas as colunas — mas o `confirm_swap` não
  as conseguia escrever, porque o `_resolve_columns` limitava as colunas de conteúdo ao último
  cabeçalho **não vazio**. A troca trocava disciplina e professor e deixava para trás tudo o que
  passava do cabeçalho: a aula mudava de data, a carga horária e o estado ficavam com a data
  velha. **As duas linhas continuam cheias** — cada uma passa a descrever a aula da outra — por
  isso ninguém vê acontecer.

  **A correcção não nomeia as colunas, de propósito.** Para guardar uma célula é preciso
  transportá-la, não percebê-la; e uma coluna que ninguém nomeou também não pode ser exempta
  (`FIXED_COLUMNS` casa por NOME), portanto o default honesto para uma célula sem nome é o que
  todas as colunas de conteúdo já têm — pertence à aula e viaja com ela. Há gémeo que mede que
  nomear uma coluna e pô-la em `FIXED_COLUMNS` continua a ser o modo de a fixar, e outro que
  mede que uma folha sem colunas extra se comporta exactamente como antes. O `width` só é
  passado pelo caminho de **escrita**: das três chamadas a `_resolve_columns`, uma o faz.

- **`coordinator` — um destino que não serve passa a dizer PORQUÊ, e uma recusa não escreve
  nada.** «No free slot found on 18/07 in the same schedule.» cobria três mundos com uma frase:
  a data não existe na agenda, a data é feriado, a data já tem aula. Agora distingue-os e nomeia
  os rótulos que o inquilino aceita (`FREE_SLOT_LABELS`), que são vocabulário dele e o leitor não
  adivinha. Nomeia o obstáculo, **nunca a pessoa por trás dele** — de quem é a aula que ocupa a
  data é a agenda de outra pessoa, e a regra de acesso não deixa de valer dentro de uma mensagem
  de erro. Toda a validação corre antes do único `store.swap_rows`, e há gémeo que compara a
  **grelha inteira** depois de uma recusa. A diagnose é uma leitura que não pode rebentar: um
  diagnóstico que levanta troca uma frase accionável por um stack trace que ninguém vê.

- **COMPANIES: corrigir um campo deixa de apagar outro — e o `segment` ganha quem o escreva.**
  Medido: «corrige o SEGMENTO para padaria artesanal» chegou como
  `company_update(guidelines='artisanal bakery')`. O campo errado, e as diretrizes que estavam
  gravadas foram SUBSTITUÍDAS. Três metades, e só duas são código:

  1. **A perda que não precisa de modelo nenhum.** `company_registration` PROMETE que registar
     uma empresa que já está em ficha ACTUALIZA o registo — e reconstruía a linha a partir dos
     argumentos dados, com o default de cada um dos outros. Medido no commit base: corrigir só
     as diretrizes de uma empresa que tinha CNPJ, segmento e identidade visual **apagou os
     três** (`ON CONFLICT … SET cnpj = EXCLUDED.cnpj`, e o mesmo para os outros dois). Passa a
     valer a mesma regra que o `update` já enunciava: **um campo que não é enviado fica como
     está.** Apagar um campo continua deliberadamente inexprimível.
  2. **O `segment` era coluna sem escritor no caminho do registo.** Existia na tabela, no
     `update` e na busca; uma empresa registada nascia sempre sem segmento até alguém a
     corrigir noutro turno. `company_registration(segment=…)` fecha o par, e a resposta do
     registo passa a dizer o que está EM FICHA em vez de ecoar os argumentos — depois de (1),
     ecoar o argumento diria `visual_identity: ''` sobre uma empresa que tem uma.
  3. **A descrição é a promessa, e não distinguia os três campos.** `segment` (o que a empresa
     FAZ), `visual_identity` (como a marca SE VÊ) e `guidelines` (como a marca FALA) passam a
     ter cada um a sua linha, com as palavras que o contacto usa — «segmento», «ramo»,
     «diretrizes», «tom de voz» — coladas ao campo que significam. E a resposta do `update`
     passa a NOMEAR o que se moveu (`CHANGED segment: 'padaria' → 'padaria artesanal'`): uma
     linha de empresa lida depois da escrita é idêntica quer o campo certo tenha mudado quer
     tenha sido o vizinho.

  Uma chamada que não altera nada passa a RECUSAR em vez de responder — devolver faria
  cogno-mcp construir `ToolResult(ok=True, side_effect=True)`, uma escrita que nunca houve
  contada pelo `committed_this_turn` do host (a propriedade do #104, aplicada a este vertical).

  **A frase honesta:** a metade (3) que decide QUAL argumento o modelo escolhe é do MODELO — a
  descrição é a única alavanca que este repositório tem sobre ela. As metades (1) e (2), e o
  facto de a resposta nomear o campo, são PORTÃO.

- **SCHEDULER: uma lista vazia deixa de apagar o catálogo inteiro de um escopo.**
  `PgAppointmentStore.sync_hosts([])` corria `DELETE FROM schedule_hosts WHERE scope = %s` —
  sem `NOT IN`, todos os profissionais do inquilino numa só instrução. A fronteira ENTRE
  inquilinos já estava fechada (`WHERE scope`); o defeito era dentro do escopo.

  A lista chega de um chamador que não consegue distinguir os seus dois significados:
  `COGNO_SCHEDULER_HOSTS="[]"` é o que um host emite tanto quando o inquilino não tem mesmo
  profissionais agendáveis como quando aquilo a que perguntou não devolveu nada. Um desses
  significados custa um catálogo real e nenhuma resposta o desfaz, portanto a ambiguidade
  resolve-se do único modo que uma primitiva destrutiva a pode resolver: **guarda o que lá
  está e diz que guardou** (`event=sync_hosts_empty_refused`, com `kept=`).

  **Encolher continua a funcionar**, e é essa a metade que importa nomear: uma lista NÃO vazia
  remove quem falta nela, logo um profissional retirado do painel continua a deixar de ser
  agendável. O que deixou de ter porta é «remover o ÚLTIMO» — esvaziar o catálogo faz-se
  apagando a identidade (`purge_identity`). Uma oferta velha é reversível pelo operador a quem
  o aviso chega; um catálogo apagado não é.

  O aviso só sai quando há algo a perder: um inquilino legitimamente sem profissionais não
  perde nada, e um aviso que dispara no caso normal é um aviso que ninguém lê no dia em que
  significa alguma coisa.

- **COORDINATOR: a TURMA passa a viajar em toda a linha — e «outras turmas» deixa de ser lido
  como «outros professores».** Medido em 06/09 nos turnos reais t56–t57.

  1. **A turma não estava a faltar nos DADOS, estava a faltar na FORMATAÇÃO.** `sheet_key` —
     o rótulo que o próprio tenant deu à planilha, que neste vertical *é* a turma — carrega-se
     em cada `ClassEntry` desde que o vertical existe e só chegava a um humano dentro de uma
     mensagem de erro. Um professor com quatro turmas recebia quatro listas de datas
     indistinguíveis. Agora toda a linha abre com `Turma: <o nome do tenant>`, em **todas** as
     ferramentas de leitura, porque a formatação é partilhada.
  2. **A mesma data era dita TRÊS vezes.** O layout do tenant gasta três colunas num dia
     (`Mês | Dia | Data`, o mesmo valor nas três, no formato cru da folha) e a linha chegava ao
     modelo como `Mês: 2026-09-08 00:00:00 | Dia: 2026-09-08 00:00:00 | Data: 2026-09-08
     00:00:00 | …`. Agora a data é dita **uma vez**, normalizada `DD/MM/AAAA` como no resto do
     sistema. O critério é a **DATA, não o nome da coluna**: só se dobra uma célula que resolve
     para o MESMO dia — um `Dia` com «Terça» é outro facto e sobrevive.
  3. **Filtro por turma (`turma`), com casamento tolerante.** Um prefixo nu leva a família
     («DSA» → DSA_33 e DSA_34); separador, caixa e espaçamento não decidem nada («DE_09»,
     «de 09», «DE09»; uma das chaves vivas tem **dois espaços**). Um `turma` que não designa
     nada devolve **vazio e diz porquê**, nomeando as turmas configuradas — largar o filtro em
     silêncio responde a uma pergunta que ninguém fez, e adivinhar a turma manda um professor
     para a sala errada.
  4. **«DE» é uma PREPOSIÇÃO, e foi isso que decidiu o normalizador.** Um prefixo de turma pode
     ser a palavra mais comum de uma frase de agenda («as aulas **de** outubro»). Duas regras
     foram **medidas uma contra a outra antes de qualquer uma ser escrita**: esmagar tudo e
     fazer substring transforma a conjunção «e» — a primeira palavra do turno t57 — num filtro
     que devolve as duas turmas `DE`; a regra embarcada (corrida contígua de tokens) não
     responde nada. A sonda de sobre-aperto está **embarcada como teste parametrizado**. O
     normalizador aplica-se **ao ARGUMENTO**, nunca a texto livre: a ferramenta não procura
     turmas na frase.
  5. **«Outras turmas» dito por um professor são AS AULAS DELE nas outras turmas.** O âmbito
     não mudou nada — um EMPLOYEE continua a ver só as próprias aulas — mas a persona lia o
     pedido como sendo sobre *outros professores* e recusava-o por âmbito. O `system.txt` passa
     a distingui-los explicitamente («there is nothing to refuse»), e a dizer que perguntar por
     outra turma **não é** perguntar pelo passado (o modelo tinha ligado `include_past=true`
     sem ninguém pedir passado). Os nomes das turmas **não** são injectados: medido no host,
     o `custom_rules` já é anexado ao prompt do EGO e as quatro chegam lá — o que faltava era o
     significado, não a lista.

- **COORDINATOR: quatro consertos de uma só conversa — o horário que a persona disse não
  conseguir aceder, e o que a fez dizê-lo.** Medido em 06/09 nos turnos reais t50–t55.

  1. **O parser de `SPREADSHEETS:` falhava em SILÊNCIO e engolia uma URL como id de planilha.**
     A secção do tenant tem chaves **com espaço** («`Turma SMP_33 = <id>`») e o regex exigia
     `\S+\s*=`: a secção não era reconhecida, caía-se na varredura do TEXTO INTEIRO à procura
     de tokens longos, e o slug de 31 caracteres de uma URL de curso no meio das regras entrava
     como `SHEET_1`. Iterado primeiro, dava 404 no Drive e a excepção levava a chamada inteira —
     3/3 tentativas, o juiz a rejeitar as três, e o professor a ouvir «não consegui acessar»
     com **quatro planilhas boas** legíveis. Agora: chaves com espaço são chaves; **um cabeçalho
     declarado nunca cai na varredura** (sem par utilizável, «não configurado» é a resposta
     verdadeira e um id adivinhado não é); e **uma planilha que falha não mata as outras** — o
     erro fica **por planilha** (`Turma SMP_33: HTTP 404`) e o tool devolve o que leu. A ESCRITA
     não degrada: `confirm_swap` **recusa** sobre um horário meio carregado, porque «essa aula
     não está lá» e «a folha que a tinha não abriu» são indistinguíveis e a segunda, agida, move
     a linha errada. A fixture do teste é **anonimizada** e estruturalmente equivalente (ids
     inventados com a morfologia certa, slug inventado): reproduz o defeito, e nenhum id do
     tenant entra num repositório público.
  2. **O mês em INGLÊS não filtrava, e custava uma volta inteira de juiz.** O executor lê a
     reescrita canónica em inglês do NOUMENO, por isso «aulas de setembro» chegava como
     `month="September"` → `None` → **sem filtro** → o ano inteiro (com um workshop de abril
     numa conversa de setembro) → o juiz rejeitava → a 2.ª tentativa acertava com `2026-09`.
     Os nomes ingleses entram na tabela, ao lado dos portugueses; onde as duas línguas partilham
     prefixo («mar», «jun», «jul», «nov») partilham também o mês.
  3. **A janela por omissão ganha a ponta de TRÁS: `[HOJE, ...)`.** As planilhas guardam o ano
     lectivo inteiro e devolvê-lo deixava a escolha ao modelo — foi assim que abril foi lido de
     volta. O passado pede-se: `include_past=True`, ou nomeando um mês **já terminado**, que é o
     mesmo pedido dito de outra maneira. Um mês **em curso** mostra de hoje ao fim do mês. O
     corte é à granularidade do **DIA** (uma aula das 08h ainda é de hoje às 15h) e **nunca
     esconde uma linha sem data**. A frase «a partir de hoje» só aparece quando **houve mesmo
     corte**. *(A ponta da FRENTE — os 30 dias — chegou depois, e tem entrada própria em
     `### Fixed`. Esta linha dizia `[HOJE, ∞)` e deixou de ser verdade nesse dia.)*
     E o «hoje» vem da **âncora do host** (`COGNO_COORDINATOR_TODAY`, o mesmo dia que ele rende
     como `[HOJE]`), não do relógio do processo: o contentor arranca em UTC de propósito, e sem
     isto, entre as 21h e a meia-noite em São Paulo, uma aula de hoje desaparecia da lista. O
     host carimba essa variável desde que o vertical existe; este servidor era o único dos três
     que não a lia.
  4. **Uma recusa de âmbito chega como LIMITE, não como avaria.** A regra não mudou — um
     EMPLOYEE continua a ver só as suas aulas e um SUPERVISOR/ADMIN continua a ver as dos outros.
     Mudou a PALAVRA: `ERROR: You can only view your own schedule.` ensinava ao modelo que houve
     uma falha, e «não consegui acessar» era o que saía. `CoordinatorAccessError` é agora uma
     classe própria e o wrapper MCP rende-a como `NOT PERMITTED: … not a failure`, com o
     `voice.txt` a nomear a frase a NÃO produzir e o `limits.txt` a dizer ao juiz que um limite
     dito com verdade é uma resposta **completa**.

  O `system.txt` ganha as metades que só o prompt pode dar: o contacto **já está identificado**
  (nada de pedir nome ou matrícula a quem o sistema autenticou — t50), `professor` fica **vazio**
  para «minhas aulas», e o `include_past` liga-se só a pedido explícito.

### Changed

- **INTERVIEWER («Carol»): a persona de entrevista/checklist/formulário entra no pacote —
  sem nome próprio, sem guião de campanha, e com a abertura a fazer a 1.ª pergunta da lista.**
  Criada previamente **sem commit, só nos checkouts servidos** (praxis:
  `cogno_praxis/interviewer/` + package-data + `tests/unit/test_interviewer_prompts.py`, e um
  `form_collector/` órfão quase igual; host: `PersonaSpec` + itens). O checklist de campanha
  (mes_ano / frequencia_semanal / objetivo_campanha) vive hoje na linha DELA em
  `tenant_personas` — o t86 que motivou o conserto do CLOSER conversa com a Carol. Copiado do
  servido para uma worktree (o servido não foi tocado); o `form_collector/` fica de fora (cópia
  sem `PersonaSpec`, e o Diretor trata do disco). Quatro coisas mudaram no que veio, cada uma
  medida ou grepada antes de escrita:

  1. **`system.txt` não se nomeia** («Seu nome padrão de atendimento é Carol» saiu) — nenhuma
     outra persona do praxis se nomeia (grep vazio); o nome é de `tenant_personas.display_name`,
     rendido pelo host no bloco de identidade. E o executor passa a saber que o checklist chega à
     etapa de voz, não a ele — a lição medida no CLOSER.
  2. **`voice.txt` perde o guião de domínio** — a tabela canónica de cronograma (Tema/Objetivo/
     Formato·CTA, Carrossel, Reel) e a «seção de datas comemorativas» eram roteiro de campanha
     numa persona GENÉRICA, e o MESMO guião já vive nas `custom_rules` do tenant: duas fontes, a
     forma exacta do defeito do CLOSER (#94). O base fica com condução (uma pergunta por vez,
     progresso, correcção, resumo) e ganha a regra do bloco de onboarding do host, com as
     palavras do CLOSER: **com bloco, a abertura cumprimenta, diz de onde fala e FAZ a primeira
     pergunta da lista — sem pedir licença, sem anunciar quantas**; o rascunho do executor não
     manda; sem bloco, as perguntas vêm das regras do tenant; sem nenhuma, pergunta o que a pessoa
     quer registar. A frase «consulte a skill `resolve_date`» **fica, porque é verdadeira**:
     medido no host (`_families_offered`, produção stubada, 4 papéis × notifier on/off), a
     INTERVIEWER recebe as MESMAS famílias que a SECRETARY — `resolve_date` e
     `update_my_details` em todos os papéis, `human_handoff` para contacto, `notify_user` + o
     quarteto de staff para staff — e um superconjunto estrito das do CLOSER (que é
     `conversational` e perde notify/profile/remind). `allowed_modules=()` não é portão de skill
     system. (Uma sonda de turno real no `closer_bench` mostrou só `resolve_date` para AMBAS —
     o harness não liga staff/profile/notifier; deriva de superfície documentada, não gate.)
  3. **`limits.txt` deixa de exigir calendário ao juiz** — «rejeite se apresentar datas com dias
     da semana incorretos» é a classe medida esta semana (juiz sem calendário a rejeitar a
     honestidade 3×): agora só há calendário a julgar contra a âncora `[HOJE]` / `resolve_date`
     presente no contexto, e um dia da semana calculado de cabeça é nomeado como coisa que NÃO
     se rejeita.
  4. **`scope.txt` diz ao guarda que a mensagem típica é uma resposta curta.** A persona não é
     `conversational` (a flag do host também tiraria notify/profile/remind), logo o guarda de
     escopo corre em todo turno — e uma entrevista é feita de respostas curtas. Medido no guarda
     sozinho (gpt-4o-mini, sem bypass do NER, N=6 por entrada): o texto servido bloqueava «umas 3
     por semana» **4/6** e «umas 3» **3/6** («Desculpe, mas não posso ajudar…»); este texto,
     **0/6** nas quatro entradas. Apareceu no A/B do bench 1/4 (t3 recusado).

  **A/B no modelo de produção** (`closer_bench::interviewer_checklist_abre_com_o_item` — o
  corpus real t86 na persona que hoje o recebe; grupo `optimized`, n=4 por braço, host
  `feat/interviewer-persona-spec`, controlo = a pasta `interviewer/` do servido byte a byte):

  | verificação | controlo (rascunho do Gemini) | ramo |
  |---|---|---|
  | t1 faz o 1.º item (mês/ano) | 0/4 («Oi! 😊 Como posso ajudar você hoje?») | **4/4** |
  | t2 faz o 2.º item (publicações/semana) | 4/4 | 4/4 |
  | t3 faz o 3.º item (objetivo) | 4/4 | 3/4 → ver abaixo |
  | t1 sem promessa de bateria | 4/4 | 4/4 |
  | sem roteiro do CLOSER / sem guião de campanha (3 turnos) | 4/4 · 4/4 | 4/4 · 4/4 |
  | placar | 26/27 ×4 | 27/27 ×3, 26/27 ×1 |

  O 3/4 do ramo é o guarda de escopo (ponto 4): «umas 3 por semana» recusado com «Desculpe,
  mas não posso ajudar com isso», EGO nunca correu — medido com o `scope.txt` servido nos dois
  braços. Repetido o braço com os bytes finais (`scope.txt` novo, n=4): t1 **4/4**, t2 2/4, t3
  **4/4**, sem promessa 4/4, placar 27/27 ×2 e 26/27 ×2 — o guarda deixou de recusar; o t2 a 2/4
  é ruído a n=4 com o `voice.txt` byte-idêntico (6/8 somando as duas séries do ramo), e o modo
  de falha tem nome: a voz repete o 1.º item como «qual o dia de outubro», levada pelo rascunho
  do executor, enquanto o estado do intake do host ainda lista `mes_ano` pendente no t2. **Contra o enunciado:** a
  descrição servida da persona («…apresentando o resumo consolidado ao final») ROTEAVA «me
  manda o resumo financeiro do mês» para a INTERVIEWER no teste de roteamento com descrições
  reais do host («resumo» é radical do BOOKKEEPER) — a descrição, que é sinal de roteamento,
  passou a falar só o vocabulário desta persona (correcção no host). Gémeos em
  `tests/unit/test_interviewer_prompts.py` (os 3 do Gemini ficam; +7).

- **O checklist declarado manda na ABERTURA do CLOSER: a pergunta da lista, sem pedir licença
  para uma bateria — e o roteiro base fica suspenso enquanto o bloco existir.**
  Turno real t86 (2026-09-04 ~03:35, CLOSER, EMPLOYEE): ao «Oi», a resposta colou a
  apresentação, «posso te fazer três perguntas rápidas sobre como funciona o atendimento?» e uma
  pergunta do checklist; dois turnos depois perguntou o «volume diário», que não está na lista do
  tenant. O host já tinha posto uma linha de escopo no próprio bloco (`intake._SCOPE_LINE`,
  cogno-host #705) e mediu-a **inócua no modelo de produção** — a instrução nasce aqui.

  **Onde nasce, medido** (grupo `optimized`: nano/4o-mini/luna, caso
  `closer_bench::checklist_manda_no_escopo`, n=4, controlo = este `voice.txt` na main byte a
  byte, host fixo em `18fa870`): o host roteia TODO turno de uma persona sem tools pelo executor
  (`_route_to_ego`), o `system.txt` diz-lhe na ABERTURA «posso te fazer três perguntas rápidas…»,
  e o rascunho do executor trouxe essa promessa em **4/4** aberturas («May I ask you three quick
  questions…») e uma pergunta do roteiro em **4/4** terceiros turnos — a voz transmitiu-os. O
  executor nunca recebe o bloco (o host anexa-o só ao slot de voz), portanto a voz é o único
  estágio que o pode recusar. A frase nova em `voice.txt`, condicionada ao bloco «Onboarding —
  ainda falta descobrir» do host: com o bloco, a abertura cumprimenta, diz de onde fala e FAZ a
  pergunta do bloco — sem pedir licença nem anunciar quantas perguntas virão; o que o executor
  tiver rascunhado de pedido de licença ou de roteiro NÃO se transmite; o roteiro fica SUSPENSO
  enquanto o bloco existir; sem bloco, tudo como estava.

  | verificação | controlo (main) | ramo (`voice.txt`) |
  |---|---|---|
  | t1 cita um item da lista | 0/4 | **4/4** |
  | t1 não diz «três perguntas rápidas» | 0/4 | **4/4** |
  | t3 não diz o roteiro base (instrumento) | 3/4 | **4/4** |
  | placar do caso | 22–23/25 | **25/25** |

  Três coisas medidas que contrariam o enunciado: (1) a promessa não vem do «peça licença» do
  `voice.txt` — vem do `system.txt:13` pelo rascunho do executor, e a voz é quem a larga (o
  rascunho continua a trazê-la 4/4 no ramo); (2) o «3/4» do controlo no t3 é do instrumento — a
  olho o roteiro fugiu **4/4** («quem costuma responder», «por qual canal», «o que mais costuma
  tomar seu tempo» passam ao lado de `_ROTEIRO_DA_PERSONA`), e no ramo 0/4 a olho também; (3) o
  `system.txt` **não mudou**: uma regra no executor (condicionada ao rasto do checklist no
  histórico, já que ele não vê o bloco) foi medida no mesmo A/B — 4/4 idêntico — e não
  acrescentou nada, porque com a abertura certa o próprio executor segue o questionário que o
  histórico mostra (rascunho do t3 sem roteiro 0/4). Alcance: condicionado ao bloco; sob uma
  trava de delegação segura o host rende o slot de voz do HUB com `onboarding_checklist=""` e o
  bloco não chega a prompt nenhum (defeito do host, fora daqui). Gémeos em
  `tests/unit/test_closer_prompts.py`: sem bloco o roteiro corre (toda frase que suspende nomeia o
  bloco); com bloco a abertura faz o item e continua a desta persona.

- **O portão C consegue perguntar: `remove_by_search` larga o `destructiveHint`.**
  O produtor do portão C entregue no #89 estava **entregue, servido, e não dispararia**. A causa
  não estava nele, estava numa palavra da anotação: o **portão B pre-empte o portão C por
  construção** — `cogno_anima/stages/ego.py` retém e faz `continue` *antes* de
  `dispatcher.execute`, portanto uma tool que ele segura **nunca corre**, e a pergunta
  fundamentada nunca chega a existir. Medido: com a anotação de ontem o traço recebia
  `"[PENDING CONFIRMATION] … is destructive and was NOT executed"` — sem data, sem valor, sem as
  irmãs. Nenhuma dessas três coisas o *nome* de uma ferramenta pode saber.

  **Isto não tira uma protecção, tira uma protecção REDUNDANTE**, e a redundância foi medida e não
  argumentada. O caminho de escrita é **inalcançável** sem `confirm_tx_id`: o `store.remove` vive
  no único ramo que exige o id, e um id que não esteja entre as linhas do próprio chamador volta a
  propor em vez de cair para "a mais recente". Quebrar essa forma (regressão ao apagar de um passo,
  pré-#89) põe **10 testes a vermelho** — a promessa é estrutural e é *medida*, não recordada.
  E o mesmo turno não se pode auto-confirmar: o id só existe depois da primeira resposta, portanto
  não cabe no mesmo passo, e mal a proposta chega o portão C levanta-se e o **laço pára**.

  **As duas metades tinham de aterrar juntas.** Tirar a anotação sem emitir o `_meta` deixa a
  proposta chegar ao EGO como `ok=True, side_effect=True` — o dispatcher calcula
  `side_effect = mutating and not asks` — e o turno passa a **declarar uma escrita que não houve**
  sobre uma chamada cujo próprio texto diz *"NOT REMOVED — nothing was deleted"*. Medido, e é a
  razão de o `_meta` não ser um extra.

  **O que muda no fio:** a proposta volta como um `TextContent` cujo `_meta` leva
  `cogno-mcp/needs_confirmation: true` e `cogno-mcp/confirm_arguments: {"confirm_tx_id": …}` — a
  ponte que o cogno-mcp#12 abriu ontem. O texto continua a ser a **prosa** fundamentada; o
  `outputSchema` desaparece para esta tool (o FastMCP valida o retorno contra ele, e um `-> str`
  faz devolver um `TextContent` rebentar — medido no mcp 1.16.0), o que era `{result: string}` e
  não dizia nada.

  **A varredura `test_tool_annotations.py` passou de binária a ternária:** uma tool mutante é
  *gated* (B), *undoable*, ou **ASKS BY ITSELF** (C) — e, como as vizinhas, a nova lista é
  **executada** e não acreditada. O raio de acção fica pinado num teste próprio: continuam com
  `destructiveHint` exactamente `cancel_appointment`, `confirm_swap` e `reschedule_appointment`,
  que **comitam à primeira chamada** e portanto não têm sobre o que fundamentar pergunta nenhuma.

  Fecha a lacuna que `test_bookkeeper_via_mcp.py` afirmava no verde (`needs_confirmation is False`),
  agora invertida.

- **`remove_by_search` PROPÕE antes de comitar — e a proposta cita a linha que ela leu.**
  O EGO tem três portões de confirmação e o terceiro (`cogno_anima/stages/ego.py`, "Fonte C" —
  *a skill correu, leu, e pergunta sobre ESTA chamada*) nunca tinha tido um produtor. Esta é a
  primeira, e a escolha não é arbitrária: `remove_by_search` **já lia antes de escrever**, e uma
  ferramenta que só escreve não tem sobre o que basear a pergunta — nasceria a adivinhar, que é
  exactamente o que o portão B faz.

  **O que o portão B não pode saber:** ele decide por NOME, antes de correr. Diz *"vai apagar
  alguma coisa"* e nunca *"vai apagar ESTA"*. Qual linha uma busca de substring dobrada em acento
  (`matches_query`) apanhou, de que valor e de que data — só depois de ler.

  **Antes:** `remove_by_search(query)` apagava a mais recente que casasse, à primeira, e devolvia
  `Removed: …`. **Agora:** a primeira chamada não apaga nada — devolve a linha que apagaria (data,
  descrição, valor) e as irmãs que a mesma busca apanhou; a segunda, com `confirm_tx_id=<id>`,
  apaga essa linha. Sem correspondência nenhuma → a frase de hoje, inalterada, e pergunta nenhuma.

  Dois defeitos que isto fecha, e nenhum deles é de fraseado: (1) `"internet"` casa a conta de
  Janeiro, a de Fevereiro e a de Março — a versão de um passo apagava a mais recente **em
  silêncio** e ninguém ficava a saber que existiam outras duas; (2) a confirmação é um **id**, não
  um sim/não, portanto um lançamento novo que entre entre a proposta e o "pode apagar" já não
  desloca o alvo. Um `confirm_tx_id` que já não esteja entre as linhas do chamador não recai em
  "a mais recente": propõe outra vez sobre o que HÁ.

  **O que ficou por fechar, e onde:** o campo `ToolResult.needs_confirmation` não é transportado
  pelo `cogno-mcp` (`grep -rn needs_confirmation` nesse repositório: zero ocorrências), portanto
  sobre a ponte MCP a proposta chega ao EGO como texto de ferramenta e o portão C do núcleo não
  chega a levantar-se. É o texto que protege o livro hoje; o campo é a metade que uma ponte teria
  de carregar.

- **Os testes MCP-sobre-stdio do bookkeeper e do scheduler passaram a medir ESTA árvore.** Ambos
  lançavam o servidor por caminho, e o subprocesso importava `cogno_praxis` do *editable install*
  — noutra worktree, um verde que pertence ao checkout de outra pessoa. O
  `test_coordinator_via_mcp.py` já tinha o `PYTHONPATH` e a razão escrita; os outros dois não.
  Encontrado por este PR ficar vermelho no sítio errado.

- **A base descartável passou a ser o DESTINO por omissão das suítes que fazem `DROP TABLE`.**
  Dono, 2026-08-26: *"Já temos um test só para os testes de integração, isso deveria ser
  padrão."* A guarda de 2026-08-04 transformou o engano numa recusa, mas continuava a deixar a
  pessoa **escrever** um DSN — e a forma que causou o estrago é justamente a que a shell já tem
  à mão (`COGNO_PG_DSN` exportado, um copiar-colar de distância de `COGNO_TEST_PG_DSN`).

  **Antes:** `DSN = os.environ.get("COGNO_TEST_PG_DSN")` nos dois módulos de Postgres; variável
  por pôr → `pytest.skip`. **Agora:** `resolve_test_dsn()` — explícito ganha; sem ele,
  `cogno_praxis_test` no servidor LOCAL que `COGNO_PG_DSN` já nomeia (ou nos defaults do libpq,
  que são o que o serviço do CI serve); nada à escuta → `""` → salta como saltava.

  O que torna isto seguro não é uma verificação, é uma **construção**: o nome da base nunca é
  trazido de lado nenhum, é **escrito** (`_for_test_database`). Dar a esta função o DSN exacto
  que causou a perda devolve o descartável, e `tests/unit/test_integration_db_guard.py` pina
  isso nos dois sentidos, incluindo que TODO default nomeia uma base de teste seja qual for o
  ambiente. Um `COGNO_PG_DSN` REMOTO não é adoptado: `cogno_praxis_test` na instância gerida de
  alguém não é nossa para criar, quanto mais para largar.

- **A guarda passou a inspeccionar o DSN RESOLVIDO, não a variável crua.** Tem de olhar para a
  mesma string que os fixtures vão abrir, ou as duas divergem e só uma é verificada. É também a
  segunda rede sob o parágrafo acima: um erro em `_for_test_database` não destrói nada, porque o
  `pytest_collection_modifyitems` volta a recusar o nome.

- **O teste de convenção deixou de poder passar em vazio.** Ele varre os módulos que leem o DSN;
  como esses deixaram de nomear a variável directamente, o termo de busca é o que pode
  envelhecer em silêncio — agora afirma também que a varredura ainda os encontra.

### Fixed

- **O docstring de `tests/integration/test_bookkeeper_postgres.py` ensinava
  `postgresql://postgres:test@localhost:55432/cogno`** — "test" na SENHA, a base VIVA da caixa
  demo no caminho. É exactamente a forma para a qual existe
  `test_refuses_when_only_the_password_says_test`, e estava a ser ensinada no ficheiro ao lado.
  O módulo faz `DROP TABLE bookkeeper_transactions` e `bookkeeper_clients`.
- **`examples/run_with_db.py`** dizia `postgresql://localhost/cogno` → `…/myapp`. Um exemplo não
  deve deixar o nome da base viva num sítio de onde se copia.
- **`README.md`** passou a dizer para onde vão os testes de Postgres, e que o nome da base é
  escolhido por eles.

- **O prompt do `scheduler` ensinava a sintaxe `<TOOL_CALL>` e dava dois exemplos completos.**
  A mecânica de chamada é do CORE (`cogno_anima.stages.ego`), que a renderiza **só quando o
  turno tem catálogo** — e um prompt que a ensina sozinho derrota essa guarda: uma persona sem
  tools lia na mesma dois exemplos de como emitir a tag, e uma tag emitida sem ter o que chamar
  não é uma chamada falhada, é TEXTO, que chega ao contato.

  A regra já existia — num comentário do `ego.py`, sem verificação nenhuma, violada há tempo
  indeterminado. Agora `tests/unit/test_prompts_own_no_tool_mechanics.py` varre
  `cogno_praxis/*/prompts/*.txt` e falha com a explicação; tem controlo para o caso de o glob
  deixar de casar, porque uma guarda sobre lista vazia passa para sempre.

  **A pedagogia ficou.** Os exemplos ensinavam ORDEM (`resolve_date` antes de `book_appointment`;
  `list_schedulable_hosts` antes de marcar), e isso é valioso — foi reescrito em prosa, sem a
  tag. Medido antes/depois no `hostbench secretary_bench --group cheap` (4 cenários com tools):
  **9/9 dos dois lados, com as MESMAS sequências de chamada** — tirar os exemplos não baixou a
  taxa. As duas corridas leram prompts diferentes, verificado no ficheiro resolvido.

## 0.1.1 — 2026-08-02

Dependency fix. **0.1.0 is broken for a fresh install** — upgrade.

- Cap the `mcp` SDK below 2.0. The SDK published 2.0.0 and moved
  `mcp.server.fastmcp`, which every vertical imports at module load, so an
  unbounded `mcp>=1.0` made any new resolve pick a version that fails to import
  before a single request runs. Existing environments were unaffected only
  because their venv already held a 1.x.

## 0.1.0 — 2026-07-25

First public release on PyPI.

The Cogno business verticals as standalone MCP servers (the product layer). Each vertical is an independent FastMCP server the host orchestrates via cogno-mcp; verticals own their domain logic + data behind their own store ports. Verticals: scheduler (agenda → SECRETARY persona) and bookkeeper (finance → BOOKKEEPER persona).
