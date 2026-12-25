"""``league.narration``: the voice settings, the scenes, their versions and the gates of a write.

Pure: nothing is synthesized and no file is touched. Every id, voice and text is invented.
"""

from __future__ import annotations

import json

import pytest

from cogno_praxis.league import narration as N
from cogno_praxis.league.errors import LeagueDataError

SHA = "a" * 64
VOICES = frozenset({"aa_one", "aa_two", "ab_one", "ab_two", "ab_three"})


def _version(**fields):
    return N.read_narrations([{"id": "scene-1", "versions": [{"n": 1, **fields}]}])[0].versions[0]


def _refused(reason, call, *args, **kwargs):
    with pytest.raises(LeagueDataError) as err:
        call(*args, **kwargs)
    assert str(err.value) == reason


# ── the stored form ──────────────────────────────────────────────────────────────────────────────
STORED = (
    '[{"id": "scene-1", "title": "The Lighthouse", "versions": [{"n": 1, "text": "The keeper was '
    'gone.", "provider": "local", "voice": "aa_one", "speed": 1.0, "instructions": "", "tone": '
    '"Calm", "treatment": "", "music": null, "created_at": null, "audio": null}, {"n": 2, "text": '
    '"Two voices.", "provider": "local", "voice": "aa_two", "speed": 0.95, "instructions": "slowly", '
    '"tone": "", "treatment": "deep", "music": {"intro_s": 4.5, "outro_s": 6.0}, "created_at": '
    '"2030-01-07T10:00:00", "audio": {"sha256": "' + SHA + '", "seconds": 31.5}, "segments": '
    '[{"voice": "aa_one", "text": "Who is there?"}, {"voice": "aa_two", "text": "The keeper.", '
    '"speed": 1.2}]}]}]')


def test_the_stored_form_keeps_its_bytes():
    assert json.dumps(N.dump_narrations(N.read_narrations(json.loads(STORED)))) == STORED


# ── the voice settings ───────────────────────────────────────────────────────────────────────────
def test_a_valid_block_is_on():
    assert N.read_narration({"enabled": True, "provider": " OpenAI", "voice": "voice_a",
                             "instructions": "warm", "speed": 1.2}) == N.Narration(
        enabled=True, provider="openai", voice="voice_a", instructions="warm", speed=1.2)


@pytest.mark.parametrize("data", [None, "nope", 7, [], {"enabled": False, "provider": "openai"},
                                  {"enabled": True, "provider": "mystery"}, {"enabled": True}])
def test_an_unknown_value_turns_it_off(data):
    assert N.read_narration(data).enabled is False


def test_what_was_typed_is_kept_when_it_is_off():
    out = N.read_narration({"enabled": True, "provider": "mystery", "voice": "v", "instructions": "t"})
    assert (out.enabled, out.provider, out.voice, out.instructions) == (False, "", "v", "t")


@pytest.mark.parametrize("raw, speed", [(5.0, N.SPEED_MAX), (0.01, N.SPEED_MIN), ("fast", 1.0),
                                        (None, 1.0), (float("nan"), 1.0), ("1.3", 1.3)])
def test_a_speed_is_held_to_its_range(raw, speed):
    assert N.read_narration({"provider": "local", "speed": raw}).speed == speed


#: What a JSON number may turn into: one past the range of a float, and an int no float can hold.
HUGE = (json.loads("1e999"), json.loads("9" * 400))


@pytest.mark.parametrize("huge", HUGE, ids=["inf", "int"])
def test_a_huge_number_never_raises(huge):
    for value in (huge, -huge):
        assert N.SPEED_MIN <= N.read_narration({"provider": "local", "speed": value}).speed <= N.SPEED_MAX
        kept = _version(speed=value, music={"intro_s": value, "outro_s": 4}, audio={"sha256": SHA, "seconds": value})
        assert (kept.music.outro_s, kept.audio.sha256) == (4.0, SHA)
    assert _version(segments=[{"voice": "aa_one", "text": "Who is there?", "speed": huge}]).segments[0].speed is None


def test_a_version_numbered_past_every_number_is_dropped():
    out = N.read_narrations([{"id": "scene-1", "versions": [{"n": HUGE[0]}, {"n": -HUGE[0]}, {"n": 2}]}])
    assert [v.n for v in out[0].versions] == [2]


def test_a_new_version_takes_the_named_provider_then_the_companys_then_the_local_one():
    data = {"narration": {"provider": " DIA "}}
    assert N.voice_provider(data) == "dia"
    assert N.voice_provider(data, "mystery") == "mystery"       # refused later, by whoever records it
    for other in ({}, None, {"narration": "x"}, {"narration": {"provider": "mystery"}}):
        assert N.voice_provider(other, " ") == "local"


# ── the tolerant reader ──────────────────────────────────────────────────────────────────────────
def test_the_reader_drops_what_is_malformed():
    scenes = N.read_narrations([
        {"id": "ok", "title": "T", "versions": [{"n": 3}, {"n": 1, "text": "a"}]}, {"id": ""}, "x",
        {"id": "bad", "versions": [{"n": 0}, {"n": "x"}, 7, {"n": 2, "text": "b"}]},
        {"id": "none", "versions": "x"}])
    assert [(s.id, [v.n for v in s.versions]) for s in scenes] == [("ok", [1, 3]), ("bad", [2]), ("none", [])]
    assert N.read_narrations({"id": "ok"}) == []


def test_a_version_reads_junk_as_its_defaults():
    v = _version(tone=7, treatment="robot", segments="x", music="x", audio={"sha256": "../x"}, speed="x")
    assert (v.tone, v.treatment, v.segments, v.music, v.audio, v.speed) == ("", "", (), None, None, 1.0)
    assert _version(music={"intro_s": -3, "outro_s": "x"}).music == N.Music(0.0, 0.0)
    assert _version(audio={"sha256": SHA, "seconds": "x"}).audio == N.Audio(SHA, 0.0)
    assert _version(audio={"sha256": SHA}).audio == N.Audio(SHA, None)      # not measured, never 0
    assert _version(audio="x").audio is None and _version(audio={"sha256": SHA.upper()}).audio is None


def test_a_tone_is_tidied_on_the_read():
    assert _version(tone="  Calm   and slow ").tone == "Calm and slow"
    assert _version(tone="z" * 40).tone == "z" * N.TONE_MAX


def test_the_reader_keeps_the_segments_that_can_be_spoken():
    v = _version(segments=[{"voice": " aa_one ", "text": "Hi.", "speed": 9}, {"voice": ""}, 7,
                           {"voice": "aa_two", "text": "Yes.", "speed": True}])
    assert v.segments == (N.Segment("aa_one", "Hi.", N.SPEED_MAX), N.Segment("aa_two", "Yes.", None))
    many = [{"voice": "v", "text": "t"}] * (N.SEGMENTS_MAX + 3)
    assert len(_version(segments=many).segments) == N.SEGMENTS_MAX


# ── the gates of a write ─────────────────────────────────────────────────────────────────────────
def test_a_tone_label_is_short_and_plain():
    assert N.validate_tone("Calm") == "Calm" and N.validate_tone(7) == ""
    assert N.validate_tone("z" * N.TONE_MAX)
    for bad in ("z" * (N.TONE_MAX + 1), "line\nbreak", "tab\there", "bell\x07", "del\x7f"):
        _refused("tone_invalid", N.validate_tone, bad)


def test_a_treatment_is_one_of_a_closed_list():
    assert N.TREATMENTS == ("", "harsh", "deep")
    assert [N.validate_treatment(t) for t in (None, "", " Harsh ", "deep")] == ["", "", "harsh", "deep"]
    _refused("treatment_invalid", N.validate_treatment, "robot")


@pytest.mark.parametrize("voice, stored", [
    ("", ""), (None, ""), (" aa_one ", "aa_one"), ("aa_one+aa_two", "aa_one+aa_two"),
    (" aa_one(2) + aa_two(0.5) ", "aa_one(2)+aa_two(0.5)"), ("aa_one(2)+aa_two", "aa_one(2)+aa_two")])
def test_a_known_voice_or_a_blend_of_them_passes(voice, stored):
    assert N.validate_voice(voice, "local", known_voices=VOICES) == stored


@pytest.mark.parametrize("voice", [
    "nobody", "zz_none", "aa_one(2)", "aa_one+zz_none", "aa_one+aa_one", "aa_one(0)+aa_two",
    "aa_one(2)+", "aa_one(-1)+aa_two", "aa_one(2)-aa_two(1)", "aa_one+aa_two\n+x", "../aa_one",
    "aa_one(\u0662)+aa_two", "aa_one+aa_two+ab_one+ab_two+ab_three"])
def test_any_other_text_never_reaches_a_voice_server(voice):
    _refused("voice_invalid", N.validate_voice, voice, " LOCAL ", known_voices=VOICES)


def test_a_stored_voice_is_checked_by_its_form_only():
    for voice in ("zz_none", "zz_none(2)", "zz_none+aa_one"):
        assert N.validate_voice(voice, "local", known_voices=VOICES, stored=True) == voice
    for voice in ("../x", "zz_none+zz_none", "zz_none(0)"):
        _refused("voice_invalid", N.validate_voice, voice, "local", known_voices=VOICES, stored=True)


def test_a_blend_belongs_to_the_local_provider():
    assert N.validate_voice("any name", "openai", known_voices=VOICES) == "any name"
    for provider in ("openai", "dia", None):
        _refused("voice_invalid", N.validate_voice, "aa_one+aa_two", provider, known_voices=VOICES)


def test_segments_are_checked_whole():
    assert N.validate_segments(None) == N.validate_segments([]) == N.validate_segments(()) == ()
    assert N.validate_segments([{"voice": " aa_one ", "text": "Hi.", "speed": 9},
                                {"voice": "aa_two", "text": "Yes.", "speed": None}]) == (
        N.Segment("aa_one", "Hi.", N.SPEED_MAX), N.Segment("aa_two", "Yes.", None))
    good = {"voice": "v", "text": "t"}
    for bad in ("x", [7], [{"voice": "", "text": "t"}], [{"voice": "v"}], [good] * (N.SEGMENTS_MAX + 1),
                [{**good, "speed": "0.95"}], [{**good, "speed": True}], [{**good, "speed": float("nan")}],
                [{**good, "speed": 10 ** 400}]):
        _refused("segments_invalid", N.validate_segments, bad)


# ── finding things ───────────────────────────────────────────────────────────────────────────────
def test_scenes_versions_and_recordings_are_found_by_id():
    scenes = N.read_narrations([
        {"id": "scene-1", "versions": [{"n": 1, "audio": {"sha256": SHA}}, {"n": 4}]}, {"id": "scene-2"}])
    first, second = N.find_scene(scenes, "scene-1"), N.find_scene(scenes, "scene-2")
    assert N.find_scene(scenes, "scene-3") is None
    assert N.find_version(first, 4).n == 4 and N.find_version(first, 2) is None
    assert (N.next_version_n(first), N.next_version_n(second)) == (5, 1)
    assert N.audio_shas(scenes) == {SHA} and N.audio_shas([second]) == set()
