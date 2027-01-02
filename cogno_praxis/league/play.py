"""Playing a story: its calls go out one a day, on a schedule. Pure.

A PLAY sends a story's calls by itself, on chosen days at a chosen time. This module holds the
decisions behind it: the settings a play carries, the rule string a scheduler reads, which call is
next, and what the coming days look like. It never sends, stores or reads a clock (``now`` and
``today`` are arguments)::

    from datetime import datetime
    from cogno_praxis.league.play import next_call, preview, schedule_rule, validate_settings

    calls = [{"id": "call-1", "title": "The first lamp"}, {"id": "call-2", "title": "The stairs"}]
    usual = {"time": "17:45", "jitter_min": 20, "days": ["sat"], "from_call": "", "on_end": "wait",
             "tone": ""}
    settings = validate_settings({"time": "9:30", "days": ["wed", "mon"]},
                                 call_ids=["call-1", "call-2"], defaults=usual)
    schedule_rule(settings)                                        # "weekly mon,wed 09:30 ~20"
    next_call(calls, [("call-1", "2030-01-07")], from_call="", started_on="2030-01-07",
              on_end=settings["on_end"])["id"]                     # "call-2"
    preview(settings, calls[1:], datetime(2030, 1, 8, 8, 0), 3)[0]["date"]        # "2030-01-09"

The library has no settings of its own: which day, which hour and how wide a window are the caller's,
passed as ``defaults``, and so are what the play does at the end (``on_end``) and how many sends to list
(``n``). The settings say when a play sends and never what: the text, the recording and the rotation are
resolved at send time (:mod:`cogno_praxis.league.rotation`), so an edit counts from the next send on.

``sent`` is always an iterable of ``(call id, day)`` pairs, one per send already made to the group,
by the play or by hand.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

from cogno_homeo.vocabulary.dates import WEEKDAY_CODES

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.narration import TONE_MAX
from cogno_praxis.league.rotation import recorded_versions

__all__ = [
    "DAYS",
    "ON_END",
    "NEWS_PREFIX",
    "SETTINGS_KEYS",
    "validate_settings",
    "schedule_rule",
    "next_call",
    "remaining_calls",
    "audio_to_record",
    "sent_today",
    "preview",
]

#: The weekday words, Monday first, as :meth:`datetime.date.weekday` counts them.
DAYS = WEEKDAY_CODES
#: What a play does once every call went out: ``stop`` ends it, ``wait`` keeps it for a call added
#: later, and ``restart`` goes round again.
ON_END = ("stop", "wait", "restart")
#: How the id of a news call starts. A news call goes out once and never again.
NEWS_PREFIX = "news-"
#: The keys of a play's settings, in the order they are stored. ``jitter_min`` is the width of the window,
#: in minutes, in which the send may fall; ``from_call`` is where the play starts, ``""`` being the first
#: call.
SETTINGS_KEYS = ("time", "jitter_min", "days", "from_call", "on_end", "tone")


def _hhmm(value: Any) -> "Optional[tuple[int, int]]":
    """``(hour, minute)`` of an ``HH:MM`` text, or ``None``. One-digit parts are accepted."""
    hh, sep, mm = str(value or "").partition(":")
    if not sep or not hh.isdecimal() or not mm.isdecimal():
        return None
    try:
        h, m = int(hh), int(mm)
    except ValueError:                      # more digits than an int is read from
        return None
    return (h, m) if 0 <= h <= 23 and 0 <= m <= 59 else None


def validate_settings(raw: Any, *, call_ids: Iterable[str],
                      defaults: "Mapping[str, Any]") -> "dict[str, Any]":
    """A play's settings, complete and normalized, or a refusal
    (:class:`~cogno_praxis.league.errors.LeagueDataError`, ``settings_invalid``). A key left out takes
    its value of ``defaults``, which the caller gives with every one of :data:`SETTINGS_KEYS` and which
    is held to the same rules.

    ``time`` is ``HH:MM``; ``jitter_min`` an int from 0 to 120; ``days`` at least one of :data:`DAYS`,
    returned in their order; ``on_end`` a member of :data:`ON_END`; ``tone`` a text of up to
    :data:`~cogno_praxis.league.narration.TONE_MAX` characters; ``from_call`` is ``""`` or one of
    ``call_ids``. An unknown key is refused."""
    if not isinstance(raw, dict):
        raise LeagueDataError("settings_invalid")
    given = {**defaults, **raw}
    if set(given) != set(SETTINGS_KEYS):
        raise LeagueDataError("settings_invalid")

    hm = _hhmm(given["time"])
    jitter = given["jitter_min"]
    if hm is None or isinstance(jitter, bool) or not isinstance(jitter, int) or not 0 <= jitter <= 120:
        raise LeagueDataError("settings_invalid")

    days = given["days"]
    if not isinstance(days, (list, tuple)) or not days or any(d not in DAYS for d in days):
        raise LeagueDataError("settings_invalid")

    from_call = given["from_call"]
    if not isinstance(from_call, str) or (from_call != "" and from_call not in set(call_ids)):
        raise LeagueDataError("settings_invalid")

    tone = given["tone"]
    if given["on_end"] not in ON_END or not isinstance(tone, str) or len(tone) > TONE_MAX:
        raise LeagueDataError("settings_invalid")

    return {"time": f"{hm[0]:02d}:{hm[1]:02d}", "jitter_min": jitter,
            "days": [d for d in DAYS if d in days], "from_call": from_call,
            "on_end": given["on_end"], "tone": tone}


def schedule_rule(settings: "dict[str, Any]") -> str:
    """The settings as a schedule rule: ``daily HH:MM ~N`` when every day is chosen, else
    ``weekly mon,wed HH:MM ~N``. ``~N`` is the window in minutes and is left out when it is 0."""
    hm = _hhmm(settings.get("time", ""))
    if hm is None:
        raise LeagueDataError("settings_invalid")
    hhmm = f"{hm[0]:02d}:{hm[1]:02d}"
    jitter = int(settings.get("jitter_min", 0) or 0)
    days = [d for d in DAYS if d in set(settings.get("days", ()))]
    suffix = f" ~{jitter}" if jitter > 0 else ""
    if len(days) == 7:
        return f"daily {hhmm}{suffix}"
    return f"weekly {','.join(days)} {hhmm}{suffix}"


def _already_sent(sent: "Iterable[tuple[str, str]]",
                  since: "Optional[str]" = None) -> "set[str]":
    """The ids sent on or after ``since``; ``None`` is any day."""
    cut = str(since or "")[:10]
    out: "set[str]" = set()
    for cid, day in sent or ():
        if str(day or "")[:10] >= cut:
            out.add(str(cid))
    return out


def next_call(calls: Any, sent: "Iterable[tuple[str, str]]", *,
              from_call: str, started_on: str, on_end: str) -> "Optional[dict]":
    """The call due next, or ``None`` when nothing is left.

    It is the first call, from ``from_call`` on, that has no send on or after ``started_on``. A call added
    to the story later has none, so it is reached in its turn.

    With ``on_end="restart"`` the story goes round: ``from_call`` first, then the call after the last one
    sent, and the first call after the last of the story. A news call (:data:`NEWS_PREFIX`) with any
    send to the group, however old, is not chosen again."""
    return next(iter(remaining_calls(calls, sent, from_call=from_call,
                                     started_on=started_on, on_end=on_end, n=1)), None)


def _news_sent(sent: "Iterable[tuple[str, str]]") -> "set[str]":
    """The news calls already sent to the group, on any day."""
    return {cid for cid in _already_sent(sent) if cid.startswith(NEWS_PREFIX)}


def _one_round(calls: Any, sent: "Iterable[tuple[str, str]]", from_call: str,
               started_on: str) -> "list[dict]":
    """Every call once, starting with the one due next. When several were sent on the last day, the one
    furthest from ``from_call`` counts as the last."""
    ordered = [c for c in (calls or ()) if isinstance(c, dict)]
    ids = [str(c.get("id") or "") for c in ordered]
    start = ids.index(from_call) if from_call and from_call in ids else 0
    cut = str(started_on or "")[:10]
    last: "dict[int, str]" = {}
    for cid, day in sent or ():
        d = str(day or "")[:10]
        if str(cid) in ids and d >= cut:
            step = (ids.index(str(cid)) - start) % len(ids)
            last[step] = max(d, last.get(step, ""))
    no_start = from_call not in ids or from_call in _news_sent(sent)
    begun = 0 in last or (no_start and bool(last))
    if begun:
        start += max(last, key=lambda step: (last[step], step)) + 1
    return [ordered[(start + k) % len(ordered)] for k in range(len(ordered))]


def remaining_calls(calls: Any, sent: "Iterable[tuple[str, str]]", *, from_call: str,
                    started_on: str, on_end: str, n: int) -> "list[dict]":
    """The calls still to go out, in order: those not sent yet from ``from_call`` on, or, when the story goes
    round, the next ``n``. It is what :func:`preview` takes."""
    sent = list(sent or ())
    news = _news_sent(sent)
    if on_end == "restart":
        coming = [c for c in _one_round(calls, sent, from_call, started_on)
                  if str(c.get("id") or "") not in news]
        regular = [c for c in coming if not str(c.get("id") or "").startswith(NEWS_PREFIX)]
        while regular and len(coming) < n:
            coming += regular
        return coming[:n]
    ordered = [c for c in (calls or ()) if isinstance(c, dict)]
    ids = [str(c.get("id") or "") for c in ordered]
    start = ids.index(from_call) if from_call and from_call in ids else 0
    gone = _already_sent(sent, started_on) | news
    return [c for c in ordered[start:] if str(c.get("id") or "") not in gone]


def audio_to_record(call: Any, scenes: Any) -> bool:
    """Whether a call asks for a recorded narration and nothing of that scene was recorded yet. A call
    that asks for none is ``False``."""
    if not isinstance(call, dict):
        return False
    narr: Any = call.get("narration") if isinstance(call.get("narration"), dict) else {}
    audio: Any = narr.get("audio") if isinstance(narr.get("audio"), dict) else {}
    if not str(audio.get("scene") or "").strip():
        return False
    return not recorded_versions(call, scenes)


def sent_today(sent: "Iterable[tuple[str, str]]", today: str) -> bool:
    """Whether any call went out on ``today``, by the play or by hand."""
    h = str(today or "")[:10]
    return any(str(day or "")[:10] == h for _cid, day in sent or ())


def preview(settings: "dict[str, Any]", remaining: Any, now: datetime,
            n: int) -> "list[dict]":
    """The next sends, at most ``n``, one call per chosen day:
    ``{"date", "from", "to", "call", "title"}``.

    ``from`` is the planned time and ``to`` the end of the window. Today counts only while its time has
    not passed, and the list ends with the calls in ``remaining``."""
    calls = [c for c in (remaining or ()) if isinstance(c, dict)]
    day_idx = {DAYS.index(d) for d in settings.get("days", ()) if d in DAYS}
    hm = _hhmm(settings.get("time", ""))
    limit = min(n, len(calls))
    if hm is None or not day_idx or limit <= 0:
        return []
    hh, mm = hm
    jitter = int(settings.get("jitter_min", 0) or 0)
    time_from = f"{hh:02d}:{mm:02d}"
    end_minutes = hh * 60 + mm + jitter
    time_to = f"{(end_minutes // 60) % 24:02d}:{end_minutes % 60:02d}"
    planned = hh * 60 + mm

    out: "list[dict]" = []
    offset = 0
    bound = limit * 7 + 7
    while len(out) < limit and offset <= bound:
        day = now + timedelta(days=offset)
        passed_today = offset == 0 and (now.hour * 60 + now.minute) > planned
        if day.weekday() in day_idx and not passed_today:
            call = calls[len(out)]
            out.append({"date": day.date().isoformat(), "from": time_from, "to": time_to,
                        "call": str(call.get("id") or ""), "title": str(call.get("title") or "")})
        offset += 1
    return out
