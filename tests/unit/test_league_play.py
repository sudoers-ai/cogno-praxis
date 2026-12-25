"""``league.play``: a story's calls on a schedule. The clock is an argument; every id is invented."""

from __future__ import annotations

from datetime import datetime
from inspect import signature

import pytest

from cogno_praxis.league import play as P
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.narration import TONE_MAX, read_narrations


#: What the caller of these tests starts a play from. The library has no settings of its own.
USUAL = {"time": "17:45", "jitter_min": 20, "days": ["tue", "thu", "sat", "sun"], "from_call": "",
         "on_end": "wait", "tone": ""}


def _settings(raw, call_ids=()):
    return P.validate_settings(raw, call_ids=call_ids, defaults=USUAL)


def _calls(ids):
    return [{"id": i, "title": i.upper()} for i in ids]


def _next(ids, sent, *, from_call="", since="2030-01-01", on_end="stop"):
    call = P.next_call(_calls(ids), sent, from_call=from_call, started_on=since, on_end=on_end)
    return call and call["id"]


def _days(ids, count, *, sent=(), **kwargs):
    """What goes out on ``count`` days in a row, each send counted before the next choice."""
    lines, out = list(sent), []
    for k in range(count):
        out.append(_next(ids, lines, **kwargs))
        if out[-1]:
            lines.append((out[-1], f"2030-01-{k + 1:02d}"))
    return out


# ── the settings ─────────────────────────────────────────────────────────────────────────────────
def test_a_key_left_out_takes_the_value_the_caller_gives():
    assert _settings({}) == USUAL and tuple(_settings({})) == P.SETTINGS_KEYS
    assert _settings({"tone": "Calm"}) == {**USUAL, "tone": "Calm"}
    _settings({})["days"].clear()
    assert len(USUAL["days"]) == 4                              # the caller's own list is never handed out


def test_the_library_has_no_settings_of_its_own():
    with pytest.raises(TypeError, match="defaults"):
        P.validate_settings({}, call_ids=[])
    assert not [name for name in vars(P) if name.startswith("DEFAULT")]
    for name in P.__all__:
        if callable(getattr(P, name)):
            params = signature(getattr(P, name)).parameters.values()
            assert [p.name for p in params if p.default is not p.empty] == []


@pytest.mark.parametrize("defaults", [
    *({k: v for k, v in USUAL.items() if k != left_out} for left_out in USUAL),
    {**USUAL, "time": "25:00"}, {**USUAL, "days": []}, {**USUAL, "other": 1}])
def test_the_values_the_caller_gives_are_complete_and_held_to_the_same_rules(defaults):
    with pytest.raises(LeagueDataError, match="^settings_invalid$"):
        P.validate_settings({}, call_ids=[], defaults=defaults)


def test_settings_are_normalized():
    raw = {"time": "9:5", "jitter_min": 0, "days": ["wed", "mon", "wed"], "on_end": "wait",
           "tone": "Calm", "from_call": "c2"}
    assert _settings(raw, ["c1", "c2"]) == {
        "time": "09:05", "jitter_min": 0, "days": ["mon", "wed"], "on_end": "wait", "tone": "Calm",
        "from_call": "c2"}


@pytest.mark.parametrize("raw", [
    None, [], {"other": 1}, {"time": "25:00"}, {"time": "nope"}, {"time": "17"}, {"jitter_min": 121},
    {"jitter_min": -1}, {"jitter_min": True}, {"days": []}, {"days": ["xxx"]}, {"days": "mon"},
    {"on_end": "maybe"}, {"tone": "x" * (TONE_MAX + 1)}, {"tone": 7}, {"from_call": "c9"},
    {"from_call": None}])
def test_anything_off_is_refused(raw):
    with pytest.raises(LeagueDataError, match="^settings_invalid$"):
        _settings(raw, ["c1"])


@pytest.mark.parametrize("raw, rule", [
    ({}, "weekly tue,thu,sat,sun 17:45 ~20"), ({"days": list(P.DAYS)}, "daily 17:45 ~20"),
    ({"days": list(P.DAYS), "jitter_min": 0}, "daily 17:45"),
    ({"days": ["wed", "mon"], "time": "9:30", "jitter_min": 15}, "weekly mon,wed 09:30 ~15"),
    ({"days": ["sun"], "jitter_min": 0}, "weekly sun 17:45")])
def test_the_schedule_rule_keeps_its_form(raw, rule):
    assert P.schedule_rule(_settings(raw)) == rule


@pytest.mark.parametrize("time", ["²:00", "8:³0", "①:15", "9" * 5000 + ":00", "8:" + "0" * 5000])
def test_a_time_that_is_not_made_of_plain_digits_is_refused(time):
    with pytest.raises(LeagueDataError, match="^settings_invalid$"):
        _settings({"time": time})
    with pytest.raises(LeagueDataError, match="^settings_invalid$"):
        P.schedule_rule({"time": time, "days": ["mon"]})
    assert P.preview({"time": time, "days": ["mon"]}, _calls(["c1"]), datetime(2030, 1, 5), 1) == []


def test_a_rule_needs_a_time():
    with pytest.raises(LeagueDataError):
        P.schedule_rule({"days": ["mon"]})


# ── which call is next ───────────────────────────────────────────────────────────────────────────
def test_the_next_call_is_the_first_one_not_sent_since_the_play_began():
    assert _next(["c1", "c2", "c3"], [("c1", "2030-01-02")]) == "c2"
    assert _next(["c1", "c2"], [("c1", "2029-12-31")]) == "c1"          # sent before the play began
    assert _next(["c1", "c2"], [("c1", "2030-01-01T17:50:00")]) == "c2"
    assert _next(["c1", "c2"], [("c1", "2030-01-02"), ("c2", "2030-01-03")]) is None
    assert _next(["c1", "c2", "c3"], [("c1", "2030-01-02"), ("c2", "2030-01-03")]) == "c3"
    assert _next(["c1", "c2", "c3"], [], from_call="c2") == "c2"
    assert P.next_call(None, None, from_call="", started_on="", on_end="stop") is None


def test_a_story_that_restarts_goes_round():
    assert _days(["c1", "c2", "c3"], 8, from_call="c2", on_end="restart") == [
        "c2", "c3", "c1", "c2", "c3", "c1", "c2", "c3"]
    sent = [("c1", "2030-01-01"), ("c2", "2030-01-02"), ("c1", "2030-01-03")]
    again = dict(from_call="c1", on_end="restart")
    assert _next(["c1", "c2", "c3"], sent, **again) == "c2"
    assert _next(["c1", "c2", "c3"], [*sent, ("c2", "2030-01-04")], **again) == "c3"
    assert _next(["c2", "c3"], sent, **again) == "c3"                   # the first call was deleted
    assert _next(["c1", "c2", "c3"], [("c3", "2029-12-31")], **again) == "c1"
    assert _next(["c1", "c2", "c3"], [("c1", "2030-01-01")], from_call="c3", on_end="restart") == "c3"
    assert _next([], sent, **again) is None


def test_a_news_call_goes_out_once():
    ids = ["c1", "news-a", "c2"]
    assert _days(ids, 7, on_end="restart") == ["c1", "news-a", "c2", "c1", "c2", "c1", "c2"]
    assert _days(["c1", "x", "c2"], 6, on_end="restart") == ["c1", "x", "c2"] * 2     # the control
    assert _days(ids, 5, on_end="restart", from_call="news-a") == ["news-a", "c2", "c1", "c2", "c1"]
    assert _days(["news-a"], 2, on_end="restart") == ["news-a", None]


@pytest.mark.parametrize("on_end", P.ON_END)
def test_a_new_play_does_not_send_old_news(on_end):
    for start in ("", "news-a"):
        out = _days(["news-a", "c1", "c2"], 3, on_end=on_end, from_call=start,
                    sent=[("news-a", "2029-11-10")])
        assert out == ["c1", "c2", "c1" if on_end == "restart" else None]


def test_the_calls_left_are_what_a_preview_shows():
    def left(sent):
        return [c["id"] for c in P.remaining_calls(_calls(["c1", "news-a", "c2"]), sent, from_call="",
                                                   started_on="2030-01-01", on_end="restart", n=6)]
    assert left([]) == ["c1", "news-a", "c2", "c1", "c2", "c1"]
    assert left([("c1", "2030-01-01"), ("news-a", "2030-01-02")]) == ["c2", "c1"] * 3


def test_whether_a_call_went_out_today():
    assert P.sent_today([("c1", "2030-01-07T17:50:00")], "2030-01-07") is True
    assert P.sent_today([("c1", "2030-01-06")], "2030-01-07") is False
    assert P.sent_today(None, "2030-01-07") is False


# ── the preview ──────────────────────────────────────────────────────────────────────────────────
def test_the_preview_has_one_call_per_chosen_day():
    settings = _settings({})
    calls = _calls(["c1", "c2"])
    assert P.preview(settings, calls, datetime(2030, 1, 5, 10, 0), 5) == [
        {"date": "2030-01-05", "from": "17:45", "to": "18:05", "call": "c1", "title": "C1"},
        {"date": "2030-01-06", "from": "17:45", "to": "18:05", "call": "c2", "title": "C2"}]
    late = P.preview(settings, calls, datetime(2030, 1, 5, 18, 0), n=1)
    assert [e["date"] for e in late] == ["2030-01-06"]                  # today's time has passed


def test_the_preview_skips_the_days_not_chosen_and_wraps_the_window():
    settings = _settings({"days": ["mon"], "time": "23:30", "jitter_min": 45})
    out = P.preview(settings, _calls(["c1", "c2"]), datetime(2030, 1, 5, 10, 0), 5)
    assert [(e["date"], e["from"], e["to"]) for e in out] == [
        ("2030-01-07", "23:30", "00:15"), ("2030-01-14", "23:30", "00:15")]


@pytest.mark.parametrize("settings, calls", [
    ({"days": ["mon"], "time": "x"}, _calls(["c1"])), ({"days": [], "time": "17:45"}, _calls(["c1"])),
    ({"days": ["mon"], "time": "17:45"}, [None])])
def test_there_is_no_preview_without_a_time_a_day_or_a_call(settings, calls):
    assert P.preview(settings, calls, datetime(2030, 1, 5), 5) == []


# ── a narration nobody recorded ──────────────────────────────────────────────────────────────────
def test_a_call_waits_only_for_the_recording_it_asked_for():
    asks = {"id": "c1", "narration": {"text": "t", "audio": {"scene": "scene-1"}}}
    draft = [{"id": "scene-1", "versions": [{"n": 1, "text": "t"}]}]
    done = [{"id": "scene-1", "versions": [{"n": 1, "audio": {"sha256": "b" * 64}}]}]
    assert P.audio_to_record(asks, read_narrations(draft)) is True
    assert P.audio_to_record(asks, read_narrations(done)) is False
    for call in (None, {"id": "c1"}, {"id": "c1", "narration": {"text": "t"}}):
        assert P.audio_to_record(call, []) is False
