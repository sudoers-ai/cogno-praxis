# The league engine

`cogno_praxis.league` holds two kinds of module. The **code rules** (`keys`, `scan`, `coins`,
`grade`, `entry`, `names`, `sponsor`, `registry`, `promotion`, `economy`) read and mint the short
codes of a learning league and are exported by the package itself. The **engine** modules below run
the league around those codes. They are imported by path, one module at a time, because their verbs
(`preview`, `read_stories`, …) only say what they do next to the module's name.

The same line holds for all of them: the package computes, and the application that imports it keeps
the records, sends the messages and reads the clock. A `validate_*` function refuses with
`league.errors.LeagueDataError`, whose message is a closed word. The tolerant readers (`read_stories`,
`read_narrations`, `read_call_ref`) drop what is malformed instead of refusing it, and that is about
the shape of a document, not a promise that nothing raises: a number no document should hold, such as
infinity, may still raise Python's own error. The readers of a code (`read_certificate` and the rest of
`league.keys`) refuse by raising `LeagueKeyError`. A caller that must go on wraps the call.

The engine modules have no number of their own for what a league decides, such as an hour, a pass mark
or a wait. Those are arguments without a default, and the ones in these examples are invented.

Every example here runs as a test (`tests/unit/test_league_docs_examples.py`), and everything in
them is invented.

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
