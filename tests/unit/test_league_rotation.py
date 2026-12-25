"""``league.rotation``: which parts of a call go out next, and the reference a send is booked under.

Pure: past sends are plain objects with a ``ref`` and a ``day``. Every id and text is invented.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from cogno_praxis.league import rotation as R
from cogno_praxis.league.narration import read_narrations

ROOM = "room:1"            # a group id may hold a ':', so the reference must survive the read
SHA = "a" * 64


def _scenes(tones=(None, None)):
    """One scene with a recorded version per tone, plus a last version nobody recorded."""
    recorded = [{"n": i + 1, "text": "t", "audio": {"sha256": SHA}, **({"tone": t} if t else {})}
                for i, t in enumerate(tones)]
    return read_narrations([{"id": "scene-1", "versions": [*recorded, {"n": 9, "text": "draft"}]}])


def _call(**fields):
    return {"id": "call-1", "opening": "The keeper was gone.",
            "narration": {"text": "The lamp was still warm.", "video": "https://example.com/v",
                          "audio": {"scene": "scene-1", "n": None}},
            "comfort": ["Take your time.", "One step at a time."],
            "links": [{"kind": "article", "url": "https://example.com/a"}, {"kind": "tip", "text": "Twice."}],
            "poll": "poll-1", **fields}


def _sent(plan, call, day="2030-01-07", *, group=ROOM, poll_id="0f1e2d"):
    """What is booked when every planned part went out."""
    fmt = {"text": "t", "video": "v", None: "-"}.get(plan["narration"], f"a{plan['audio_n']}")
    links = [k.get("url") or k.get("text") for k in call["links"]]
    return SimpleNamespace(day=day, ref=R.make_call_ref(
        1, 1, call["id"], fmt,
        "-" if plan["comfort"] is None else R.fingerprint(call["comfort"][plan["comfort"]]),
        "-" if plan["accompaniment"] is None else R.fingerprint(links[plan["accompaniment"]]),
        poll_id if plan["poll"] else "-", group))


def _plans(call, scenes, times, **kwargs):
    sent, plans = [], []
    for _ in range(times):
        plans.append(R.plan_call(call, sent, 1, 1, ROOM, scenes, **kwargs))
        sent.append(_sent(plans[-1], call))
    return plans


# ── the reference ────────────────────────────────────────────────────────────────────────────────
def test_the_reference_keeps_its_bytes():
    assert R.CALL_SEND_KIND == "chamado"
    assert R.fingerprint("Take your time.") == "71659e9e"
    ref = R.make_call_ref(2, 1, "call-1", "a3", "71659e9e", "-", "0f1e2d", ROOM)
    assert ref == "2:v1:call-1:a3:71659e9e:-:0f1e2d:room:1"
    assert R.read_call_ref(ref) == {"h": 2, "v": 1, "call": "call-1", "fmt": "a3", "conf": "71659e9e",
                                    "acomp": "-", "poll": "0f1e2d", "grupo": "room:1"}


@pytest.mark.parametrize("ref", [
    None, "", "1:v1:call-1:t:-:-:-", "1:v1:call-1:t:-:-:-:", "x:v1:call-1:t:-:-:-:g",
    "1:1:call-1:t:-:-:-:g", "0:v1:call-1:t:-:-:-:g", "1:v0:call-1:t:-:-:-:g", "1:v1:CALL:t:-:-:-:g",
    "1:v1:call-1:x:-:-:-:g", "1:v1:call-1:a:-:-:-:g", "1:v1:call-1:t:nothex:-:-:g",
    "1:v1:call-1:t:-:nothex:-:g", "1:v1:call-1:t:-:-:UP:g"])
def test_a_text_that_is_not_a_reference_is_none(ref):
    assert R.read_call_ref(ref) is None


# ── the rotation ─────────────────────────────────────────────────────────────────────────────────
def test_repeating_a_call_goes_round_its_parts_and_sends_the_poll_once():
    assert _plans(_call(), _scenes(), 3) == [
        {"narration": "audio", "audio_n": 2, "comfort": 0, "accompaniment": 0, "poll": True},
        {"narration": "audio", "audio_n": 1, "comfort": 1, "accompaniment": 1, "poll": False},
        {"narration": "audio", "audio_n": 2, "comfort": 0, "accompaniment": 0, "poll": False}]


def test_without_a_recording_the_text_and_the_video_take_turns():
    assert [p["narration"] for p in _plans(_call(), [], 3)] == ["text", "video", "text"]
    silent = _call(narration={"text": " "}, comfort=[], links=[], poll=None)
    assert R.plan_call(silent, [], 1, 1, ROOM, []) == {
        "narration": None, "audio_n": None, "comfort": None, "accompaniment": None, "poll": False}
    assert R.plan_call(None, None, 1, 1, ROOM, None)["narration"] is None


def test_a_part_that_did_not_go_out_is_planned_again():
    failed = [SimpleNamespace(day="", ref=R.make_call_ref(1, 1, "call-1", "t", "-", "-", "-", ROOM))]
    plan = R.plan_call(_call(), failed, 1, 1, ROOM, _scenes())
    assert plan == {"narration": "audio", "audio_n": 2, "comfort": 0, "accompaniment": 0, "poll": True}


def test_only_the_sends_of_this_story_version_call_and_group_count():
    call, scenes = _call(), _scenes()
    first = R.plan_call(call, [], 1, 1, ROOM, scenes)
    ref = _sent(first, call).ref
    others = [ref.replace("1:v1", "2:v1", 1), ref.replace("v1", "v2", 1), ref.replace("call-1", "call-2"),
              ref + "0", "not a reference", None]
    assert R.plan_call(call, [SimpleNamespace(ref=r) for r in others], 1, 1, ROOM, scenes) == first
    assert R.plan_call(call, [object()], 1, 1, ROOM, scenes) == first
    assert R.plan_call(call, [SimpleNamespace(ref=ref)], 1, 1, ROOM, scenes) != first


def test_recording_a_tone_again_replaces_the_older_recording():
    tones = ("Calm", "Bold", "Calm")
    assert {p["audio_n"] for p in _plans(_call(), _scenes(tones), 4)} == {2, 3}
    assert [p["audio_n"] for p in _plans(_call(), _scenes((None,) * 3), 3)] == [3, 2, 1]


def test_a_pinned_recording_wins_over_the_rotation_and_over_a_tone():
    call = _call(narration={"audio": {"scene": "scene-1", "n": 1}})
    for tone in ("", "Bold"):
        assert {p["audio_n"] for p in _plans(call, _scenes(("Calm", "Calm", "Bold")), 3, tone=tone)} == {1}


def test_a_tone_narrows_the_rotation_unless_it_was_never_recorded():
    call, scenes = _call(), _scenes(("Calm", "Bold", None))
    plans = _plans(call, scenes, 2, tone="Bold")
    assert [p["audio_n"] for p in plans] == [2, 2]
    sent = [_sent(p, call) for p in plans]
    assert R.plan_call(call, sent, 1, 1, ROOM, scenes)["audio_n"] == 3
    assert R.plan_call(call, sent, 1, 1, ROOM, scenes, tone="Slow") == R.plan_call(
        call, sent, 1, 1, ROOM, scenes)


def test_the_recorded_versions_of_a_call():
    assert [v.n for v in R.recorded_versions(_call(), _scenes())] == [1, 2]
    for call in (None, {}, _call(narration=None), _call(narration={"audio": {"scene": " "}}),
                 _call(narration={"audio": {"scene": "scene-2"}})):
        assert R.recorded_versions(call, _scenes()) == []


# ── the state of a version ───────────────────────────────────────────────────────────────────────
def test_the_state_agrees_with_the_plan_and_points_at_the_call_least_sent():
    one, two, scenes = _call(), _call(id="call-2"), _scenes(("Calm", "Calm", None))
    sent = [_sent(R.plan_call(one, [], 1, 1, ROOM, scenes), one, "2030-01-07T10:00:00"),
            _sent({"narration": "audio", "audio_n": 2, "comfort": None, "accompaniment": None,
                   "poll": False}, one, "2030-01-09")]
    state = R.version_state([one, "x", two], sent, 1, 1, ROOM, scenes)
    assert state["next"] == "call-2" and [c["id"] for c in state["calls"]] == ["call-1", "call-2"]
    first, second = state["calls"]
    assert (first["sends"], first["last_sent"]) == (2, "2030-01-09")
    assert (second["sends"], second["last_sent"]) == (0, None)
    assert first["plan"] == R.plan_call(one, sent, 1, 1, ROOM, scenes)
    assert first["audio"] == [{"n": 1, "sends": 0, "active": False}, {"n": 2, "sends": 1, "active": True},
                              {"n": 3, "sends": 1, "active": True}]
    assert R.version_state(None, None, 1, 1, ROOM, None) == {"next": None, "calls": []}


def test_the_parts_a_send_would_attempt():
    call = _call()
    plan = R.plan_call(call, [], 1, 1, ROOM, _scenes())
    assert R.parts_to_send(plan, call, set(R.PARTS)) == list(R.PARTS)
    assert R.parts_to_send(plan, call, {"poll", "opening"}) == ["opening", "poll"]
    bare = {"id": "call-1", "opening": " "}
    assert R.parts_to_send(R.plan_call(bare, [], 1, 1, ROOM, []), bare, set(R.PARTS)) == []
