# The league engine

`cogno_praxis.league` holds two kinds of module. The **code rules** (`keys`, `scan`, `coins`,
`grade`, `entry`, `names`, `sponsor`, `registry`, `promotion`, `economy`) read and mint the short
codes of a learning league and are exported by the package itself. The **engine** modules below run
the league around those codes. They are imported by path, one module at a time, because their verbs
(`preview`, `read_stories`, …) only say what they do next to the module's name.

The same line holds for all of them: the package computes, and the application that imports it keeps
the records, sends the messages and reads the clock. What a module writes or sends goes through something
the application hands it: a ledger, a store or a channel. A `validate_*` function refuses with
`league.errors.LeagueDataError`, whose message is a closed word. The tolerant readers (`read_stories`, `read_narrations`, `read_call_ref`) drop what is
malformed instead of refusing it, and that is about the shape of a document, not a promise that nothing
raises: a number no document should hold, such as infinity, may still raise Python's own error. The
readers of a code (`read_certificate` and the rest of `league.keys`) refuse by raising
`LeagueKeyError`. A caller that must go on wraps the call.

The engine modules have no number of their own for what a league decides, such as an hour, a pass mark
or a wait. Those are arguments without a default, and the ones in these examples are invented.

Every example here runs as a test (`tests/unit/test_league_docs_examples.py`), and everything in
them is invented. The README has more.

## What the engine asks of the application

| Module | What it does |
|---|---|
| `league.records` | one frozen record for each thing the application stores, and the words of its columns |
| `league.stores` | the protocols of that storage, with what each method promises in its docstring |
| `league.ports` | the channels, the token book, the clock and the hook for what happened |
| `league.texts`, `league.phrasebook` | which texts there are, how one is filled, and how a value is said inside one |
| `league.pack`, `league.check` | a package of all that the engine does not know, read whole or refused, from code or from the command line |

A record says what it holds and gives nothing away by omission: a member nobody described is blocked, and a
send nobody confirmed was not delivered. A `repr` has no address, no room and no name. A method that answers
`bool` is True for the ONE call that wrote. An outage is an exception, and a damaged record comes back as it
is stored, so that neither is read as «there is none».

Stored forms, which do not change: the words of `league.records`, the names of the blocks of the configuration
(`CONFIG_BLOCKS`), and the `|refused` after the reference of a reserved send that did not arrive.

## The texts of a league

The engine has no sentence in it. A module declares the texts it may ask for, each with a key, who
reads it and the fields it is filled with, and the application brings the wording:

- `load_pack(folder)` reads a package (`league.json`, `texts/<language>.json`,
  `phrases/<language>.json`) and refuses it with every problem found. `examples/league_pack` is one. The two
  marks of its `documents` end in a colon, by the same rule as the `title` of a `BankGrammar` or an
  `ExamGrammar`.
- An application that keeps its wording elsewhere builds `Texts` itself and goes through the same
  checks. A key without wording stops the start, never a reply.
- A company may write its own wording of a text. One that cannot be used gives way to the package's,
  and `events` hears `text_broken` with the key and a closed word.
- What a whole room reads is a `RoomText`, and only `room_text` makes one. It refuses a text with the
  opening code of one person or the invitation to a group.

## Telling a story

| Module | What it does |
|---|---|
| `league.errors` | the one refusal of the validators, `LeagueDataError` |
| `league.story` | the shape of a story, its versions and its calls: a tolerant reader, a strict gate for a save, and which story a group belongs to |
| `league.narration` | the shape of a narrated scene and its recorded versions, and the gates a voice, a tone, a treatment and a list of segments pass |
| `league.rotation` | which format, message, link and poll of a call go out next to a group, read back from the references of the past sends |
| `league.play` | a story on a schedule: the settings, the schedule rule, the next call and a preview of the coming days |
| `league.private_link` | the link that takes somebody from a room to the private chat |

```python
from types import SimpleNamespace
from cogno_praxis.league.rotation import make_call_ref, plan_call
from cogno_praxis.league.story import validate_story

story = validate_story({"n": 1, "title": "The Lighthouse", "versions": [{"n": 1, "calls": [
    {"id": "call-1", "opening": "The keeper was gone.", "narration": {
        "text": "The lamp was still warm.", "video": "https://example.com/lamp"}}]}]})
call = story["versions"][0]["calls"][0]
assert plan_call(call, [], 1, 1, "room-a", [])["narration"] == "text"
first = SimpleNamespace(ref=make_call_ref(1, 1, "call-1", "t", "-", "-", "-", "room-a"), day="2030-01-07")
assert plan_call(call, [first], 1, 1, "room-a", [])["narration"] == "video"
```

`play.validate_settings(raw, call_ids=..., defaults=...)` fills in what a play leaves out from the
application's own settings, so when a story is told is never decided here. For the same reason what a
play does at its end (`on_end`) and how many sends to list (`n`) have no default in `next_call`,
`remaining_calls` and `preview`.

What the application supplies:

- the past sends: objects with a `ref` (what `make_call_ref` returned when the send was booked) and a
  `day` (an ISO date or time). A part that did not go out is `-` in the reference, and the next plan
  offers it again;
- the voices its engine has (`validate_voice(..., known_voices=...)`), and the synthesis, the mixing
  and the files;
- the checks that need a store: whether a group exists, whether another story uses it
  (`story_by_group`), whether a poll was declared. The words for refusing them are in
  `story.REASONS`.

Stored forms, which do not change: the `stories` and `narrations` lists of the configuration, the
reference `<story>:v<version>:<call>:<format>:<comfort>:<accompaniment>:<poll>:<group>`, the document
target `<persona>#H<story>` and the start payload `liga_<reference>`.

## Exams and the practice lab

| Module | What it does |
|---|---|
| `league.exam` | an exam in a private chat: its rules, one person's record of it, the clock, the score, the grading that fails closed and the wait between attempts |
| `league.lab` | the judging of a practice lab: an answer, a pasted `LAB1` package, a pair of certificates, and the answer sheet, whose public view never has an answer |
| `league.lab_summary` | the rating a student gives, and the counts a team sees, which name nobody |
| `league.question_bank` | the questions of a course in a document: the reader, the choice and the order of the options |
| `league.exam_document` | the document of an exam: the reader, which refuses it whole, the draw of an attempt and the answers |
| `league.answer_keys` | a store of documents without its answer keys |

```python
from datetime import datetime, timedelta, timezone
from cogno_praxis.league import exam

config = exam.ExamConfig(
    release=True, pass_pct=65, weights={"junior": 3, "mid": 4, "senior": 5},
    minutes={"junior": 9, "mid": 7, "senior": 8}, retry_hours=30, attempts=2, cooldown_days=12,
    composition=((exam.JUNIOR, exam.HARD), (exam.MID, exam.MEDIUM), (exam.SENIOR, exam.EASY)),
    tolerance=timedelta(seconds=45), abandoned_after=timedelta(minutes=20))
now = datetime(2030, 1, 7, tzinfo=timezone.utc)
draw = [exam.Item(f"q{k}", level, open=True) for k, (level, _) in enumerate(config.composition)]
sheet = exam.start(exam.show_rules(None, config, now), config, draw, now)
while sheet.state != exam.GRADING:
    sheet, _ = exam.answer(sheet, config, now + timedelta(minutes=1), "In the student's own words.")
    sheet = exam.resume(sheet, now) if sheet.state == exam.BETWEEN else sheet
sheet = exam.grade(sheet, config, {q.id: [True, False] for q in draw}, {q.id: 2 for q in draw}, now)
assert (sheet.score, sheet.state) == (50, exam.FAILED)
assert exam.opens_at(sheet, config) == now + timedelta(hours=30)
```

What the application supplies:

- the rules, all of them: an `ExamConfig`, which `exam_config(..., defaults=...)` lays the stored block
  over, and the `AttemptLimits` of the lab. None of their numbers has a default;
- the questions, their criteria and their accepted answers. `league.exam` knows a question by its id and
  level, and `league.lab` takes the accepted answers as a separate argument, so nothing a student can
  be shown is built from a structure that has them;
- the verdicts on the open answers, one boolean per criterion. A verdict that is missing or malformed
  leaves the exam ungraded: it is not a fail, and the attempt is not spent;
- the arrival time of each message, in UTC. A time without a zone is refused; one in a zone whose clock
  changes is not, and is compared by the clock on the wall, so on the night it goes back an answer in time
  can read as sent before its question;
- the check that a certificate belongs to the person who sent it, and every sentence a student reads.

The answer sheet has two views. `public_answer_sheet` has the questions and nothing that depends on their
answers. `answer_sheet_sha` tells staff whether two sheets are the same, and stays with whoever may read the
sheet: the answers of a short sheet can be found from its fingerprint by trying every one.

Two refusals of this group are not a `LeagueDataError`: an answer sheet or a kind of question that is wrong
raises `LabDataError`, and a stored exam record that cannot be read raises `UnreadableSheet`.

Stored forms, which do not change: the exam record (`exam.to_json`), the `exam` block of the
configuration, the lines of the `LAB1` package, the answer sheet and its fingerprint, the result codes
of the lab, the keys `<course>:<stage>` and `<course>:fim` of a lab record, and the keys of the summary.

The questions come from documents of the application. `load_banks` and `load_exams` find them by their title,
refuse one that the people who are asked may open, and tell `events` why a document was left out. A bank skips
a question that is malformed and counts it; an exam with one is refused whole, because its questions decide
who passes. `BankUnavailable` means the store did not answer: say so, and never «there is no question».

An answer key sits among the other documents of a company, so give every other reader an `AnswerKeySeal`. It
hides the document from lists, searches and reads by id, and the original file with it. It does not stop
anybody from publishing one: refuse that where a document is written, with the same `is_exam_title`.

Stored forms, which do not change: the marks of the two documents, the id of an exam's question, and the seeds of
the choice, of the draw and of the order of the options.

## The token book

| Module | What it does |
|---|---|
| `league.book` | the loans, purchases, charges and credits of `league.economy`, written as postings on a double-entry ledger, and the standing of a member |

It writes only to the ledger it is given. Each event has a posting key of its own, so running an operation
again moves nothing.

```python
import asyncio
from datetime import date
from cogno_praxis.league import book

async def main():
    ledger, kept = book.InMemoryTokenLedger(), []
    usual = book.EconomyDefaults(loan=800, return_pct=25, repay_pct=40, due_days=45, price_pct=35,
                                 min_title=2)
    economy = book.economy_config({"economy": {"enabled": True}}, defaults=usual)
    async def save_contract(**terms): kept.append(terms)
    # the key of a credit names one event in the whole book, so it starts with the member
    await book.post_credits(ledger, hero=7, credits=[book.Credit("7:work-1", 1_500, "2030-01-07")])
    loan = await book.lend(ledger, save_contract, sponsor=7, protege=9, economy=economy, title=2,
                           has_open_loan=False, in_debt=False, today=date(2030, 1, 7))
    assert loan.lent and kept[0]["terms"].owed == 1_000
    assert await ledger.balance(book.hero_account(7)) == 700

asyncio.run(main())
```

What the application supplies:

- the book: `token_ledger(acquire, scope)` over Postgres, in a scope apart from any book of money;
- the numbers of the economy (`EconomyDefaults`), for the keys its `economy` block leaves out. A number
  that makes no sense (a loan of 0, a percentage over 100, no days to repay) is refused when the object is
  built. What the work of a course is worth still comes from the table of `league.economy`;
- the key of each credit, which names one event in the whole book. When two members can earn the same
  thing, the member goes in the key (`7:work-1`): with the same key the second member gets nothing and is
  counted as booked;
- a lock per member around each operation, on the member who pays. The ledger keeps one account from
  going below zero, but «only the free balance may be spent» weighs two. When it is an advisory lock of
  the same database, its key must differ from the one the ledger takes, `<scope>/<unit>/<account>`;
- `save_contract`, awaited after a loan is in the book, which keeps the first terms it is given. It is
  never called for a sponsor who is not in the posting;
- the root member's account, or `None` when the league has no root;
- `on_event(action, result, n)`, if it wants to log or count the writes. The hook gets closed words and
  one number, never a member, a code or an amount;
- a run from time to time that posts again what the ledger refused. A refusal is reported in the
  result and to the hook, and is not raised.

Two sponsors may lend to the same newcomer at the same moment, and the lock per member does not order
them, because each one locks an account of their own. `lend` writes, reads the posting back and keeps the
terms only for the sponsor whose leg is there; the other is told that the loan is already in the book. For
that to hold, the store under the ledger guarantees three things:

- **one posting per key, whole.** The legs of a posting go in one transaction, in the same order and under
  a unique id made of the key and the leg's position, so a second loan waits for the first and adds none of
  its legs. The Postgres store has the primary key (`scope`, `tx_id`) and `ON CONFLICT DO NOTHING` for this.
  It does NOT raise for the second writer, which is why a `post` that returned proves nothing about who lent;
- **committed when `post` returns.** `acquire` hands out a connection that is not inside a transaction of the
  caller's, or the posting is only a savepoint that the others cannot see and that may still be undone;
- **a read that sees it.** `posting(key)`, called after `post`, reads the committed rows: from the same
  primary and not from a replica that lags, and under `READ COMMITTED`, not from an older snapshot.

Stored forms, which do not change: the unit `TOKEN`; the accounts `heroi:<n>`, `divida:<n>`,
`catalogo:<course>`, `criacao` and `dividas`; the posting keys `cria:`, `emp:`, `cob:`, `preco:` and
`mestre:`; the memo `quitacao`; the words of an event; the `economy` block of the configuration; and the
`EXTRATO-` code.

## Codes, the course path and the deadline

| Module | What it does |
|---|---|
| `league.tokens` | the one row behind every code and every coin, its checks, the `TokenStore` protocol and a store in memory |
| `league.issuer` | the one place where a member's own opening code is made |
| `league.path` | the courses in sequence: where a member is, the code of an open step, and what a request names |
| `league.opening` | the levels of a course, opened for a class |
| `league.deadline` | the days a member has to finish the path, the step that is due and the new round |

A code is made from the stored row, so asking for it again gives the same bytes with the first deadline, on
whatever day. A new round of a member has codes of its own. A code with a hero in it belongs to one person:
these modules return it to who asked, send nothing, and `league.texts.room_text` refuses one in a room.

What the application supplies:

- the table of the tokens, behind `TokenStore`, with `validate_token` and `check_reissue` deciding what a row
  may be;
- the `path`, `entry` and `term` blocks of the configuration, read closed: malformed in any part, there is no
  path and no deadline;
- the words its members use for a level and a course (`PathWords`), the usual numbers of the deadline and the
  range of each (`term_config`), and the courses it does not open (`refused`);
- the day, in the company's zone.

A course is what `tokens.is_course` says. Two words are reserved (`RESERVED_COURSES`) and are no course in the
entry, in the path, in an opening, in a document or in a package: `liga`, which the credits outside any course
have, and `_exit`, the key of the last exam. An entry with one gets no code: `TokenRefused`, and nothing is
written. A path with one is off, all of it, and `events` hears `path_reserved` with the word when `course_path`
is given the hook.

A number finds a row and proves nothing. Whoever saw a code in a room can write another with its number, so
compare the whole of an opening code somebody brings with `opening_code_of` of the row `by_number` found.

A day that cannot be read raises `TermUnreadable`: it is neither «nothing is due» nor «they are out».
`OpeningOutdated` says which levels a newer opening replaced, and what changed; `OpeningPartial` says which are
stored, and asking again finishes the rest.

Stored forms, which do not change: the words of a token (`TOKEN_KINDS`, `REASONS`), the event keys
`entrada|<hero>`, `trilha|<hero>|<course>|<level>` and `abertura|<group>|<course>|<level>|...`, the `|v<n>`
of a later round, the group `liga:entrada`, and the `OS-` and `BRASAO-` codes.

## Sponsors, the public registry and titles

| Module | What it does |
|---|---|
| `league.sponsor_codes` | the codes a sponsor invites with: drawn within a limit, listed, and spent once |
| `league.registry_file` | the public file of the registry, and the one reading of who is a hero |
| `league.titles` | a company's rules for a title, what a member has done, when a request expires, and the code |

`league.sponsor`, `league.registry` and `league.promotion` judge; these three read what they judge by and
write down the answer. Every reason not to accept an invitation has the same answer, so that nobody learns
from it whose code it is. The file is the same bytes for the same rows, has nobody who is not listed, and
refuses two rows of one hero. One title of one hero is one code, however often it is granted, and a debt is
asked about twice: when the title is requested and when it is granted.

What the application supplies: the methods of `MembersStore` they call; the key the file is sealed with; the
names of the titles and the two words of the status; and the numbers and the rules of a promotion
(`PromotionDefaults`), none of which has a default.

Stored forms, which do not change: the public file, its fields and their order; the event key
`titulo:<hero>:<title>`; and the `promotion` and `registry` blocks of the configuration.

## The gallery of a room

| Module | What it does |
|---|---|
| `league.gallery` | a collection of links and files: its checks, the item a room has seen least, and its send |
| `league.animation` | an uploaded GIF, checked at every frame, and the animated WebP made from it |

It is off unless `enabled` is the boolean, and it sends to the group it is handed and to no other. The pause,
the limit of the company's day and the group's own are asked before every send, and a ledger that cannot be
read sends nothing. A send that may have arrived is not repeated, as a link or as another item, unless
`repeat_unsure` is turned on.

An item is booked with `SendLedger.record`, once, delivered or not, under the reference of the item and the
group. It is never reserved, because the same reference comes round again, so a refused one has no `|refused`
line, and it counts towards the day of the group like the others. That is the default, `failed_counts=True`.
With `False` a send that is not known to have arrived counts for nothing: while a channel fails there is no limit
to the tries, neither the group's nor the company's, whose day has only what was delivered. An application that
worked that way and wants to go on has to say so in the call.

What the application supplies: the kinds and the sizes (`GalleryRules`, `AnimationLimits`), none with a
default; the channels (`GallerySender`); the ledger of sends; the folder of the files, by the names `shas()`
gives; and Pillow, from the `images` extra, for `convert_gif` alone.

An application that keeps the block under another key, or shows a refusal under another word, translates them
where it calls: a configuration without `gallery_media` is a gallery that is off.

Stored forms, which do not change: the `gallery_media` block, the reference `<digest>:<group>`, the words a
collection is refused with, and the names of the files.
