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
