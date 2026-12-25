"""``league.story``: the shape of a story, its tolerant reader and its strict gate.

Pure: no store, no clock. Every id, group and text is invented.
"""

from __future__ import annotations

import json

import pytest

from cogno_praxis.league import story as S
from cogno_praxis.league.errors import LeagueDataError


def _one(call, **fields):
    """A story with one version and one call."""
    return {"n": 1, "versions": [{"n": 1, "calls": [call]}], **fields}


def _refused(reason, data):
    with pytest.raises(LeagueDataError) as err:
        S.validate_story(data)
    assert str(err.value) == reason
    assert reason in S.REASONS


# ── the stored form ──────────────────────────────────────────────────────────────────────────────
STORED = (
    '[{"n": 1, "title": "The Lighthouse", "rules": "Speak softly.", "own": true, "liga": true, '
    '"economy": false, "versions": [{"n": 1, "group": "room-a", "profile": {"titles": [1, 2], '
    '"bands": [], "sponsor": "confirmed", "entry_groups": ["room-b"]}, "calls": [{"id": "call-1", '
    '"title": "The first lamp", "opening": "The keeper was gone.", "narration": {"text": "The lamp '
    'was still warm.", "audio": {"scene": "scene-1", "n": null}, "video": "https://example.com/v"}, '
    '"comfort": ["Take your time."], "links": [{"kind": "article", "url": "https://example.com/a", '
    '"text": "", "label": "Lamps"}, {"kind": "tip", "url": "", "text": "Read it twice.", '
    '"label": ""}], "poll": "poll-1"}]}], "series": true}]')


def test_the_stored_form_keeps_its_bytes():
    stored = json.loads(STORED)
    assert json.dumps(S.read_stories(stored)) == STORED
    assert json.dumps(S.dump_stories(S.read_stories(stored))) == STORED
    assert json.dumps([S.validate_story(stored[0])]) == STORED


def test_a_story_without_switches_reads_with_their_defaults_and_without_a_series_key():
    out = S.read_stories([{"n": 1, "own": None}])[0]
    assert (out["own"], out["liga"], out["economy"]) == (False, True, False)
    assert "series" not in out and "series" not in S.validate_story({"n": 1, "series": False})
    assert S.read_stories([{"n": 1, "series": True}])[0]["series"] is True


# ── the tolerant reader ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("data", [None, "not a list", {}, 7, [None, "x", {"n": True}]])
def test_anything_that_is_not_a_list_of_stories_reads_as_none_of_them(data):
    assert S.read_stories(data) == []


def test_the_reader_drops_what_is_malformed_and_sorts():
    out = S.read_stories([
        {"n": 2, "title": "Two", "versions": "nope"},
        {"title": "no number"},
        {"n": 0, "title": "zero"},
        {"n": "2", "title": "a second number 2"},
        {"n": 1, "title": "One", "versions": [
            {"n": 2}, {"no": "number"}, "x", {"n": 1, "calls": [
                {"id": "c1", "title": "first"}, {"no": "id"}, {"id": "BAD:ID"}, None,
                {"id": "c1", "title": "again"}]}, {"n": 1, "group": "late"}]}])
    assert [(s["n"], s["title"]) for s in out] == [(1, "One"), (2, "Two")]
    assert [(v["n"], v["group"]) for v in out[0]["versions"]] == [(1, ""), (2, "")]
    assert [(c["id"], c["title"]) for c in out[0]["versions"][0]["calls"]] == [("c1", "first")]


def test_a_profile_is_read_and_never_refused():
    profile = {"titles": [2, 1, 2, "x", "3", True], "bands": "nope", "sponsor": "banana",
               "entry_groups": ["room-a", "", None, " room-b "]}
    want = {"titles": [1, 2, 3], "bands": [], "sponsor": "any", "entry_groups": ["room-a", "room-b"]}
    data = {"n": 1, "versions": [{"n": 1, "profile": profile}]}
    assert S.read_stories([data])[0]["versions"][0]["profile"] == want
    assert S.validate_story(data)["versions"][0]["profile"] == want


def test_the_reader_keeps_the_links_that_say_something():
    links = [{"kind": "ARTICLE ", "url": "https://example.com", "text": "ignored"},
             {"kind": "article", "url": "ftp://example.com"}, {"kind": "tip", "text": " "},
             {"kind": "other", "text": "A note."}, {"kind": "other", "url": "http://example.com"},
             {"kind": "other"}, {"kind": "carving", "url": "https://example.com"}, "x"]
    call = S.read_stories([_one({"id": "c1", "links": links})])[0]["versions"][0]["calls"][0]
    assert [(k["kind"], k["url"], k["text"]) for k in call["links"]] == [
        ("article", "https://example.com", ""), ("other", "", "A note."),
        ("other", "http://example.com", "")]


def test_a_poll_is_an_id_and_an_audio_needs_a_scene():
    calls = [{"id": "c1", "poll": " poll-1 "}, {"id": "c2", "poll": {"question": "?"}},
             {"id": "c3", "poll": "has:colon"}, {"id": "c4", "poll": ""},
             {"id": "c5", "narration": {"audio": {"scene": " ", "n": 1}}, "comfort": "x"},
             {"id": "c6", "narration": {"audio": {"scene": "scene-1", "n": "2"}},
              "comfort": ["a", None, " ", "b", "c", "d"]}]
    out = S.read_stories([{"n": 1, "versions": [{"n": 1, "calls": calls}]}])[0]["versions"][0]["calls"]
    assert [c["poll"] for c in out[:4]] == ["poll-1", None, None, None]
    assert out[4]["narration"]["audio"] is None and out[4]["comfort"] == []
    assert out[5]["narration"]["audio"] == {"scene": "scene-1", "n": 2}
    assert out[5]["comfort"] == ["a", "b", "c"]


# ── the strict gate ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("reason, data", [
    ("story_number_invalid", "x"),
    ("story_number_invalid", {"n": 0}),
    ("story_number_invalid", {"title": "no number"}),
    ("rules_too_long", {"n": 1, "rules": "x" * (S.MAX_RULES_CHARS + 1)}),
    ("economy_requires_liga", {"n": 1, "economy": True, "liga": False}),
    ("version_number_invalid", {"n": 1, "versions": "x"}),
    ("version_number_invalid", {"n": 1, "versions": ["x"]}),
    ("version_number_invalid", {"n": 1, "versions": [{"n": 0}]}),
    ("version_number_duplicate", {"n": 1, "versions": [{"n": 1}, {"n": 1}]}),
    ("call_id_invalid", {"n": 1, "versions": [{"n": 1, "calls": "x"}]}),
    ("call_id_invalid", _one("x")),
    ("call_id_invalid", _one({"id": "has:colon"})),
    ("call_id_invalid", _one({"id": ""})),
    ("call_id_duplicate", {"n": 1, "versions": [{"n": 1, "calls": [{"id": "c1"}, {"id": "c1"}]}]}),
    ("opening_too_long", _one({"id": "c1", "opening": "x" * (S.OPENING_MAX + 1)})),
    ("comfort_invalid", _one({"id": "c1", "comfort": ["a"] * (S.COMFORT_MAX + 1)})),
    ("comfort_invalid", _one({"id": "c1", "comfort": ["x" * (S.COMFORT_MSG_MAX + 1)]})),
    ("comfort_invalid", _one({"id": "c1", "comfort": [7]})),
    ("links_invalid", _one({"id": "c1", "links": "x"})),
    ("links_invalid", _one({"id": "c1", "links": ["x"]})),
    ("links_invalid", _one({"id": "c1", "links": [{"kind": "tip", "text": "t"}] * (S.LINKS_MAX + 1)})),
    ("links_invalid", _one({"id": "c1", "links": [{"kind": "other"}]})),
    ("link_kind_invalid", _one({"id": "c1", "links": [{"kind": "carving", "url": "https://x.test"}]})),
    ("link_url_invalid", _one({"id": "c1", "links": [{"kind": "article", "url": "ftp://x.test"}]})),
    ("link_text_invalid", _one({"id": "c1", "links": [{"kind": "tip", "text": "  "}]})),
    ("link_text_invalid", _one({"id": "c1", "links": [
        {"kind": "text", "text": "x" * (S.LINK_TEXT_MAX + 1)}]})),
    ("poll_invalid", _one({"id": "c1", "poll": {"question": "?", "options": ["a", "b"]}})),
    ("poll_invalid", _one({"id": "c1", "poll": "has:colon"})),
])
def test_a_save_is_refused_with_a_closed_word(reason, data):
    _refused(reason, data)


def test_every_ceiling_is_inclusive():
    out = S.validate_story(_one({
        "id": "c" * 40, "opening": "x" * S.OPENING_MAX, "comfort": ["y" * S.COMFORT_MSG_MAX] * S.COMFORT_MAX,
        "links": [{"kind": "text", "text": "z" * S.LINK_TEXT_MAX}] * S.LINKS_MAX, "poll": "p" * 60},
        rules="r" * S.MAX_RULES_CHARS))
    call = out["versions"][0]["calls"][0]
    assert len(call["links"]) == S.LINKS_MAX and len(call["comfort"]) == S.COMFORT_MAX
    assert (S.OPENING_MAX, S.COMFORT_MAX, S.COMFORT_MSG_MAX, S.LINKS_MAX, S.LINK_TEXT_MAX,
            S.MAX_RULES_CHARS) == (4000, 3, 500, 12, 1000, 20_000)


def test_the_order_of_the_links_is_the_authors():
    links = [{"kind": "tip", "text": "Read it twice."}, {"kind": "other", "url": "https://example.com"},
             {"kind": "article", "url": "https://example.com/a"}, {"kind": "other", "text": "A note."}]
    out = S.validate_story(_one({"id": "c1", "links": links}))["versions"][0]["calls"][0]["links"]
    assert [k["kind"] for k in out] == ["tip", "other", "article", "other"]


def test_a_missing_poll_or_version_list_is_accepted():
    for empty in (None, ""):
        assert S.validate_story(_one({"id": "c1", "poll": empty}))["versions"][0]["calls"][0]["poll"] is None
    assert S.validate_story({"n": 4}) == {"n": 4, "title": "", "rules": "", "own": False, "liga": True,
                                          "economy": False, "versions": []}


def test_versions_differ_in_the_telling_and_never_in_the_calls():
    def told(*per_version):
        return {"n": 1, "versions": [{"n": i + 1, "calls": calls} for i, calls in enumerate(per_version)]}
    a, b = {"id": "c1", "title": "The lamp"}, {"id": "c2", "title": "The stairs"}
    out = S.validate_story(told([{**a, "opening": "once"}, b], [{**a, "opening": "again"}, b]))
    assert [v["calls"][0]["opening"] for v in out["versions"]] == ["once", "again"]
    S.validate_story(told([a]))
    S.validate_story(told([], []))
    for other in ([a], [b, a], [{**a, "title": "The door"}, b]):
        _refused("calls_differ_between_versions", told([a, b], other))


# ── groups, ids and targets ──────────────────────────────────────────────────────────────────────
def test_a_group_belongs_to_the_story_that_names_it():
    stories = [{"n": 1, "versions": [{"n": 1, "group": "room-a"}, {"n": 2, "group": ""}]},
               {"n": 2, "versions": [{"n": 1, "group": "room-b"}]},
               {"n": 3, "series": True, "versions": [{"n": 1, "group": "room-a"}]}]
    assert S.story_by_group(stories) == {"room-a": 1, "room-b": 2}      # a series claims none
    assert S.story_by_group(stories, except_story=1) == {"room-b": 2}


def test_a_call_id_is_made_from_any_text_and_never_repeats():
    used: "set[str]" = set()
    for raw, index, want in (("Scene 1", 1, "scene-1"), ("Scene 1", 2, "c2"), ("!!!", 3, "c3"),
                             (None, 2, "c4"), ("x" * 60, 5, "x" * 40)):
        got = S.slug_call_id(raw, index, used)
        assert got == want and S.CALL_ID_RE.fullmatch(got)
        used.add(got)


def test_a_story_target_goes_there_and_back():
    assert S.story_target("GUIDE", 12) == "GUIDE#H12"
    assert S.story_n_of_target("GUIDE#H12") == 12
    for other in ("GUIDE", "#H1", "GUIDE#H", "GUIDE#Hx", "", None):
        assert S.story_n_of_target(other) is None
