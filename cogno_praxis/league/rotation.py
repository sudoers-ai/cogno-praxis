"""Which parts of a story's call go out next, read back from the sends already made. Pure.

A call has an opening, a narration (as text, as a recorded audio or as a video address), some comfort
messages, a pool of links and at most one poll. One send does not deliver all of it: it takes the
opening and ONE of each other part, the one least sent to that group so far, and the poll only once.
Repeating a call therefore goes round its formats, messages and links.

The memory of that rotation is the reference each send is booked under
(:func:`make_call_ref`), so there is no counter to store::

    from cogno_praxis.league.rotation import make_call_ref, plan_call
    from cogno_praxis.league.story import read_stories

    story = read_stories([{"n": 1, "versions": [{"n": 1, "group": "room-a", "calls": [
        {"id": "call-1", "opening": "The keeper was gone.",
         "narration": {"text": "The lamp was still warm."},
         "comfort": ["Take your time.", "One step at a time."]}]}]}])[0]
    call = story["versions"][0]["calls"][0]
    plan_call(call, [], 1, 1, "room-a", [])
    # {"narration": "text", "audio_n": None, "comfort": 0, "accompaniment": None, "poll": False}
    make_call_ref(1, 1, "call-1", "t", "-", "-", "-", "room-a")     # "1:v1:call-1:t:-:-:-:room-a"

A past send is any object with a ``ref`` (the reference) and a ``day`` (an ISO date or time);
references of other stories, versions, calls or groups are ignored, and so is one that does not
parse. :func:`plan_call` is the whole rule and the only place it lives, so a preview and the send
itself agree. This module sends nothing.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Optional

from cogno_praxis.league.narration import find_scene
from cogno_praxis.league.story import CALL_ID_RE

__all__ = [
    "CALL_SEND_KIND",
    "PARTS",
    "FORMATS",
    "fingerprint",
    "make_call_ref",
    "read_call_ref",
    "recorded_versions",
    "plan_call",
    "version_state",
    "parts_to_send",
]

#: The kind a call's send is booked under. Stored: the word keeps its Portuguese spelling.
CALL_SEND_KIND = "chamado"
#: The parts of a call, in the order one send delivers them.
PARTS = ("opening", "narration", "comfort", "accompaniment", "poll")
#: The formats a narration may have.
FORMATS = ("text", "audio", "video")
#: The two closed forms inside a reference: a :func:`fingerprint`, and ``a`` with a recorded version.
_HEX8_RE = re.compile(r"[0-9a-f]{8}$")
_AUDIO_FMT_RE = re.compile(r"a[0-9]+$")


def fingerprint(text_or_url: Any) -> str:
    """The first 8 hex digits of a sha256. A comfort message or a link is counted by this, so its text
    never enters a reference."""
    return hashlib.sha256(str(text_or_url or "").encode("utf-8")).hexdigest()[:8]


def make_call_ref(h: Any, v: Any, call: str, fmt: str, comfort: str, accompaniment: str, poll: str,
                  group: str) -> str:
    """The reference one send is booked under::

        <story>:v<version>:<call>:<format>:<comfort>:<accompaniment>:<poll>:<group>

    ``fmt`` is ``t`` (text), ``a<n>`` (recorded version ``n``), ``v`` (video) or ``-``. ``comfort`` and
    ``accompaniment`` are a :func:`fingerprint` or ``-``, and ``poll`` is the id of the poll sent or
    ``-``. A field is ``-`` when that part did not go out, so the next plan offers it again. The group
    is last because its id may contain a ``:``."""
    return f"{h}:v{v}:{call}:{fmt}:{comfort}:{accompaniment}:{poll}:{group}"


def read_call_ref(ref: Any) -> "Optional[dict]":
    """Read :func:`make_call_ref` back, or ``None`` when the text is not one.

    The keys are ``h`` and ``v`` (the story and version numbers), ``call``, ``fmt``, ``conf`` (the comfort
    field), ``acomp`` (the accompaniment field), ``poll`` and ``grupo`` (the group)."""
    parts = str(ref or "").split(":")
    if len(parts) < 8:
        return None
    h_s, vmark, call, fmt, comfort, accompaniment, poll = parts[:7]
    group = ":".join(parts[7:])
    if not vmark.startswith("v"):
        return None
    try:
        h, v = int(h_s), int(vmark[1:])
    except ValueError:
        return None
    if h < 1 or v < 1 or not CALL_ID_RE.fullmatch(call) or not group:
        return None
    if not (fmt in ("t", "v", "-") or _AUDIO_FMT_RE.fullmatch(fmt)):
        return None
    for field in (comfort, accompaniment):
        if not (field == "-" or _HEX8_RE.fullmatch(field)):
            return None
    if not (poll == "-" or _POLL_TOKEN_RE.fullmatch(poll)):
        return None
    return {"h": h, "v": v, "call": call, "fmt": fmt, "conf": comfort, "acomp": accompaniment,
            "poll": poll, "grupo": group}


#: The form of a reference's poll field, the same as a declared poll's id.
_POLL_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,59}$")


def _group_refs(sent: Any, h: Any, v: Any, call: str, group: str) -> "list[dict]":
    """The parsed references of this story, version and call to this group."""
    out: "list[dict]" = []
    for e in sent or ():
        r = read_call_ref(getattr(e, "ref", ""))
        if r is not None and r["h"] == h and r["v"] == v and r["call"] == call \
                and r["grupo"] == group:
            out.append(r)
    return out


def _link_value(link: Any) -> str:
    """What a link is counted by: its url, else its text."""
    if not isinstance(link, dict):
        return ""
    return str(link.get("url") or "") or str(link.get("text") or "")


def recorded_versions(call: Any, scenes: Any) -> "list[Any]":
    """Every recorded version of the scene a call's narration points at, in order. Empty when the call
    points at no scene, or nothing of it was recorded yet."""
    narr = call.get("narration") if isinstance(call, dict) else None
    audio = (narr or {}).get("audio") if isinstance(narr, dict) else None
    if not isinstance(audio, dict) or not str(audio.get("scene") or "").strip():
        return []
    scene = find_scene(list(scenes or []), str(audio["scene"]).strip())
    if scene is None:
        return []
    return [ver for ver in scene.versions if getattr(ver, "audio", None) is not None]


def _rotating_versions(call: Any, scenes: Any, tone: str = "") -> "list[Any]":
    """The recorded versions a send may choose from.

    A call that pins ``audio.n`` has only that one. Otherwise, of the versions that share a non-empty
    tone only the newest stays, so recording a tone again replaces the older recording, and every
    version without a tone stays. A ``tone`` asked for keeps only the versions with that label, unless
    there is none."""
    recorded = recorded_versions(call, scenes)
    narr = call.get("narration") if isinstance(call, dict) else None
    audio = (narr or {}).get("audio") if isinstance(narr, dict) else None
    n = audio.get("n") if isinstance(audio, dict) else None
    if n is not None:
        return [ver for ver in recorded if ver.n == n]
    newest_by_tone: "dict[str, int]" = {}
    for ver in recorded:
        v_tone = getattr(ver, "tone", "") or ""
        if v_tone and ver.n > newest_by_tone.get(v_tone, 0):
            newest_by_tone[v_tone] = ver.n
    candidates = [ver for ver in recorded
                  if not (getattr(ver, "tone", "") or "")
                  or newest_by_tone[ver.tone] == ver.n]
    if tone:
        of_tone = [ver for ver in candidates if (getattr(ver, "tone", "") or "") == tone]
        if of_tone:
            return of_tone
    return candidates


def _count_audio(refs: "list[dict]", n: int) -> int:
    """How many of these sends delivered recorded version ``n``."""
    return sum(1 for r in refs if r["fmt"] == f"a{n}")


def _least_sent(counts: "list[int]") -> "Optional[int]":
    """The index of the smallest count, the first one on a tie; ``None`` for an empty list."""
    if not counts:
        return None
    best, fewest = 0, counts[0]
    for i, c in enumerate(counts):
        if c < fewest:
            best, fewest = i, c
    return best


def plan_call(call: Any, sent: Any, h: Any, v: Any, group: str, scenes: Any,
              tone: str = "") -> dict:
    """What ONE send of ``call`` to ``group`` would deliver, given the past sends in ``sent``:
    ``{narration, audio_n, comfort, accompaniment, poll}``.

    * **narration** is one format. Whenever the scene has a recorded version it is ``audio``; otherwise
      the least sent of ``text`` and ``video``, text first on a tie; ``None`` when there is neither.
    * **audio_n** is the recorded version least sent to this group, the newest on a tie. ``None`` when
      the format is not audio.
    * **comfort** and **accompaniment** are the index of the message and of the link least sent, the
      first in the author's order on a tie; ``None`` when the call has none.
    * **poll** is true only while no poll of this call has reached the group.

    ``tone`` narrows the recorded versions to one label; with no recording of it, it changes nothing,
    and a pinned ``audio.n`` wins over it. ``scenes`` are the parsed narration scenes
    (:func:`cogno_praxis.league.narration.read_narrations`)."""
    call = call if isinstance(call, dict) else {}
    refs = _group_refs(sent, h, v, str(call.get("id") or ""), group)
    narr = call.get("narration") if isinstance(call.get("narration"), dict) else {}

    recorded = _rotating_versions(call, scenes, tone)
    available = {
        "text": bool(str(narr.get("text") or "").strip()),
        "audio": bool(recorded),
        "video": bool(str(narr.get("video") or "").strip()),
    }
    sent_fmt = {
        "text": sum(1 for r in refs if r["fmt"] == "t"),
        "audio": sum(1 for r in refs if r["fmt"].startswith("a")),
        "video": sum(1 for r in refs if r["fmt"] == "v"),
    }
    narr_fmt: "Optional[str]" = "audio" if available["audio"] else None
    if narr_fmt is None:
        for f in FORMATS:
            if f == "audio" or not available[f]:
                continue
            if narr_fmt is None or sent_fmt[f] < sent_fmt[narr_fmt]:
                narr_fmt = f

    audio_n: "Optional[int]" = None
    if narr_fmt == "audio" and recorded:
        ns = [ver.n for ver in recorded]
        counts = {n: _count_audio(refs, n) for n in ns}
        fewest = min(counts.values())
        audio_n = max(n for n in ns if counts[n] == fewest)

    comfort = [c for c in (call.get("comfort") or []) if isinstance(c, str)]
    comfort_counts = [sum(1 for r in refs if r["conf"] == fingerprint(msg)) for msg in comfort]
    comfort_idx = _least_sent(comfort_counts)

    links = [lk for lk in (call.get("links") or []) if isinstance(lk, dict)]
    acomp_counts = [sum(1 for r in refs if r["acomp"] == fingerprint(_link_value(lk))) for lk in links]
    acomp_idx = _least_sent(acomp_counts)

    poll_id = call.get("poll")
    has_poll = isinstance(poll_id, str) and bool(poll_id.strip())
    poll_ok = has_poll and not any(r["poll"] != "-" for r in refs)

    return {"narration": narr_fmt, "audio_n": audio_n, "comfort": comfort_idx,
            "accompaniment": acomp_idx, "poll": poll_ok}


def version_state(calls: Any, sent: Any, h: Any, v: Any, group: str, scenes: Any) -> dict:
    """Where a story's version stands with one group: ``{next, calls}``.

    Each entry of ``calls`` has the call's ``id``, its number of ``sends``, the day it was ``last_sent``,
    the ``plan`` of its next send and its ``audio``: every recorded version as ``{n, sends, active}``,
    where ``active`` says whether the rotation still uses it. ``next`` is the call with the fewest
    sends, the first on a tie, or ``None`` without calls."""
    out_calls: "list[dict]" = []
    next_id: "Optional[str]" = None
    least: "Optional[int]" = None
    for call in calls or ():
        if not isinstance(call, dict):
            continue
        cid = str(call.get("id") or "")
        refs = _group_refs(sent, h, v, cid, group)
        sends = len(refs)
        mine = []
        for e in (sent or ()):
            r = read_call_ref(getattr(e, "ref", ""))
            if r is not None and r["h"] == h and r["v"] == v and r["call"] == cid \
                    and r["grupo"] == group:
                mine.append(e)
        days = [str(getattr(e, "day", "") or "")[:10] for e in mine]
        last_sent = max((d for d in days if d), default=None)
        active = {ver.n for ver in _rotating_versions(call, scenes)}
        audio = [{"n": ver.n, "sends": _count_audio(refs, ver.n), "active": ver.n in active}
                 for ver in recorded_versions(call, scenes)]
        out_calls.append({"id": cid, "sends": sends, "last_sent": last_sent,
                          "plan": plan_call(call, sent, h, v, group, scenes), "audio": audio})
        if least is None or sends < least:
            least, next_id = sends, cid
    return {"next": next_id, "calls": out_calls}


def parts_to_send(plan: dict, call: dict, wanted: "set[str]") -> "list[str]":
    """The parts a send would attempt, given its plan and the parts asked for. Empty: there is nothing to
    send."""
    out: "list[str]" = []
    if "opening" in wanted and str(call.get("opening") or "").strip():
        out.append("opening")
    if "narration" in wanted and plan["narration"] is not None:
        out.append("narration")
    if "comfort" in wanted and plan["comfort"] is not None:
        out.append("comfort")
    if "accompaniment" in wanted and plan["accompaniment"] is not None:
        out.append("accompaniment")
    if "poll" in wanted and plan["poll"]:
        out.append("poll")
    return out
