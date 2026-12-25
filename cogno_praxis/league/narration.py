"""The shape of a narration: the voice settings, the scenes and their recorded versions. Pure.

A narrated SCENE keeps numbered VERSIONS. A version fixes a text, a voice, a speed, a tone and a
music cut; it is recorded once, and what is stored about the recording is the sha256 of the file and
its length. A changed text is a new version, so a file never changes under a send that used it. The
scenes live in the ``narrations`` list of the league's configuration document, and the company's own
voice settings in its ``narration`` block::

    from cogno_praxis.league.narration import dump_narrations, read_narrations, validate_voice

    scenes = read_narrations([{"id": "scene-1", "title": "The Lighthouse", "versions": [
        {"n": 1, "text": "The keeper was gone.", "voice": "voice_a", "tone": "Calm"}]}])
    scenes[0].versions[0].speed                     # 1.0
    dump_narrations(scenes)[0]["versions"][0]["audio"]       # None: not recorded yet
    validate_voice("aa_one(2)+aa_two", "local", known_voices={"aa_one", "aa_two"})
    # "aa_one(2)+aa_two"

* The ``read_*`` functions are tolerant: whatever is malformed is dropped or takes a neutral
  value (no text, no music, a speed of 1.0), so that one bad entry never costs the others.
* The ``validate_*`` functions are the strict gates of a write. Each refuses with a
  :class:`~cogno_praxis.league.errors.LeagueDataError` whose message is a closed word:
  ``tone_invalid``, ``treatment_invalid``, ``voice_invalid``, ``segments_invalid``.

Nothing here speaks, joins, treats or mixes audio, and nothing reads or writes a file: that is the
caller's, through a :data:`Synth` of its own.
"""

from __future__ import annotations

import math
import re
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any, Optional

from cogno_praxis.league.errors import LeagueDataError

__all__ = [
    "NARRATION_PROVIDERS",
    "SPEED_MIN",
    "SPEED_MAX",
    "Narration",
    "Synth",
    "read_narration",
    "TONE_MAX",
    "validate_tone",
    "TREATMENTS",
    "validate_treatment",
    "VOICE_BLEND_MAX",
    "validate_voice",
    "voice_provider",
    "SEGMENTS_MAX",
    "validate_segments",
    "Music",
    "Audio",
    "Segment",
    "NarrationVersion",
    "NarrationScene",
    "AUDIO_SHA_RE",
    "read_narrations",
    "dump_version",
    "dump_scene",
    "dump_narrations",
    "find_scene",
    "find_version",
    "next_version_n",
    "audio_shas",
]

#: The speech providers a narration may name. Any other one turns the narration off.
NARRATION_PROVIDERS = frozenset({"local", "dia", "openai"})
#: The range a speed is held to; a value that is not a number is 1.0.
SPEED_MIN = 0.5
SPEED_MAX = 2.0


@dataclass(frozen=True)
class Narration:
    """The voice settings of a narration, already read. ``enabled`` is the one field a caller checks:
    it is false whenever the settings are off, malformed or name an unknown provider."""

    enabled: bool = False
    provider: str = ""
    voice: str = ""
    instructions: str = ""
    speed: float = 1.0


#: What turns a prepared text and a :class:`Narration` into ``(audio bytes, container)``. The caller
#: injects it.
Synth = Callable[[str, Narration], Awaitable["tuple[bytes, str]"]]


def _speed(data: Any) -> float:
    """A speed held to :data:`SPEED_MIN`..:data:`SPEED_MAX`; anything that is not a number, or is an int too
    large for one, is 1.0."""
    try:
        v = float(data)
    except (TypeError, ValueError, OverflowError):
        return 1.0
    if v != v:
        return 1.0
    return max(SPEED_MIN, min(SPEED_MAX, v))


def read_narration(data: Any) -> Narration:
    """Read a ``narration`` block into a :class:`Narration`.

    An unknown value turns it OFF and never raises: a block that is not a mapping, a false or missing
    ``enabled``, or a provider outside :data:`NARRATION_PROVIDERS`. The voice, the instructions and
    the speed are kept even then, so a form can still show what was typed."""
    if not isinstance(data, Mapping):
        return Narration()
    provider = str(data.get("provider") or "").strip().lower()
    voice = str(data.get("voice") or "").strip()
    instructions = str(data.get("instructions") or "").strip()
    speed = _speed(data.get("speed"))
    known = provider in NARRATION_PROVIDERS
    enabled = bool(data.get("enabled")) and known
    return Narration(enabled=enabled, provider=provider if known else "",
                     voice=voice, instructions=instructions, speed=speed)


#: The most characters a tone label may have.
TONE_MAX = 24


def validate_tone(tone: Any) -> str:
    """A tone label as it may be stored. Longer than :data:`TONE_MAX`, or with a control character or a
    line break, it is refused (``tone_invalid``); a value that is not a string is the empty tone.

    The label groups a scene's recordings. It never reaches the synthesizer."""
    t = tone if isinstance(tone, str) else ""
    if len(t) > TONE_MAX or any(ord(c) < 0x20 or ord(c) == 0x7F for c in t):
        raise LeagueDataError("tone_invalid")
    return t


#: What may be done to the synthesized voice before any music: nothing, a harsher voice or a deeper
#: one. A version carries one of them.
TREATMENTS = ("", "harsh", "deep")


def validate_treatment(treatment: Any) -> str:
    """A member of :data:`TREATMENTS`, or a refusal (``treatment_invalid``). A value that is not a string
    is the plain voice."""
    t = treatment.strip().lower() if isinstance(treatment, str) else ""
    if t not in TREATMENTS:
        raise LeagueDataError("treatment_invalid")
    return t


def _read_treatment(data: Any) -> str:
    """The treatment, read tolerantly: anything unknown is the plain voice."""
    t = data.strip().lower() if isinstance(data, str) else ""
    return t if t in TREATMENTS else ""


#: The most voices one blend may name. A blend is ``name(weight)+name(weight)``, and a part without a
#: weight weighs 1.
VOICE_BLEND_MAX = 4
_BLEND_PART_RE = re.compile(r"([a-z]{2}_[a-z0-9]+)(?:\(([0-9]{1,2}(?:\.[0-9]{1,2})?)\))?")


def validate_voice(voice: Any, provider: Any, *, known_voices: Collection[str],
                   stored: bool = False) -> str:
    """A voice as it may be stored and sent to a voice server, or a refusal (``voice_invalid``).

    For the ``local`` provider it is empty (the engine's default), one of ``known_voices``, or a blend
    of two to :data:`VOICE_BLEND_MAX` different ones, each with a weight above zero; the spaces around
    the parts are dropped. Any other provider takes no blend, and its names are left to whoever calls
    it.

    ``stored`` is for a voice that comes from a version already stored: its form is still checked, and
    whether the name is in ``known_voices`` is not, so a version keeps being recorded after a voice
    leaves the list."""
    name = str(voice or "")
    if str(provider or "").strip().lower() != "local":
        if any(c in name for c in "+()"):
            raise LeagueDataError("voice_invalid")
        return name
    name = name.strip()
    if not name or name in known_voices:
        return name
    parts = [p.strip() for p in name.split("+")]
    parsed = [_BLEND_PART_RE.fullmatch(p) for p in parts]
    names = {m[1] for m in parsed if m and (stored or m[1] in known_voices) and float(m[2] or 1) > 0}
    if not (1 if stored else 2) <= len(parts) <= VOICE_BLEND_MAX or len(names) != len(parts):
        raise LeagueDataError("voice_invalid")
    return "+".join(parts)


def voice_provider(data: Any, provider: Any = "") -> str:
    """The provider a new version is recorded by: the one named, else the one of the document's own
    ``narration`` block when it is known, else ``local``. A name that is typed and unknown is returned
    as it is, for the recording step to refuse."""
    prov = str(provider or "")
    if prov.strip():
        return prov
    narration = data.get("narration") if isinstance(data, Mapping) else None
    company = str((narration or {}).get("provider") or "").strip().lower() \
        if isinstance(narration, Mapping) else ""
    return company if company in NARRATION_PROVIDERS else "local"


#: The most segments a version spoken by several voices may have.
SEGMENTS_MAX = 12


def _segment_speed(data: Any) -> "Optional[float]":
    """A segment's own speed, or ``None`` (the version's speed) for anything that is not a finite number."""
    if isinstance(data, bool) or not isinstance(data, (int, float)):
        return None
    try:
        return _speed(data) if math.isfinite(data) else None
    except OverflowError:
        return None


def validate_segments(segments: Any) -> "tuple[Segment, ...]":
    """The segments of a version spoken by several voices, or a refusal (``segments_invalid``).

    ``None`` or an empty list is a version with one voice. Otherwise it is a list of at most
    :data:`SEGMENTS_MAX` mappings with a non-blank ``voice`` and ``text`` and, when that voice needs
    its own pace, a numeric ``speed``."""
    if segments is None or segments == [] or segments == ():
        return ()
    if not isinstance(segments, (list, tuple)) or len(segments) > SEGMENTS_MAX:
        raise LeagueDataError("segments_invalid")
    out = []
    for seg in segments:
        voice = seg.get("voice") if isinstance(seg, Mapping) else None
        text = seg.get("text") if isinstance(seg, Mapping) else None
        if not isinstance(voice, str) or not voice.strip() or not isinstance(text, str) or not text.strip():
            raise LeagueDataError("segments_invalid")
        speed = _segment_speed(seg.get("speed"))
        if speed is None and seg.get("speed") is not None:
            raise LeagueDataError("segments_invalid")
        out.append(Segment(voice=voice.strip(), text=text, speed=speed))
    return tuple(out)


def _read_segments(data: Any) -> "tuple[Segment, ...]":
    """The segments, read tolerantly: a malformed one is dropped and the list is cut at
    :data:`SEGMENTS_MAX`."""
    if not isinstance(data, (list, tuple)):
        return ()
    out = []
    for seg in data:
        if not isinstance(seg, Mapping):
            continue
        voice, text = seg.get("voice"), seg.get("text")
        if isinstance(voice, str) and voice.strip() and isinstance(text, str) and text.strip():
            out.append(Segment(voice=voice.strip(), text=text,
                               speed=_segment_speed(seg.get("speed"))))
    return tuple(out[:SEGMENTS_MAX])


@dataclass(frozen=True)
class Music:
    """A version's music cut, in seconds: how long the music opens alone and how long it closes alone.
    Zero is no cut."""

    intro_s: float = 0.0
    outro_s: float = 0.0


@dataclass(frozen=True)
class Audio:
    """A recording: the sha256 of the file's content, which is its name on disk, and its length in
    seconds, or ``None`` when it could not be measured."""

    sha256: str
    seconds: "Optional[float]" = None


@dataclass(frozen=True)
class Segment:
    """One stretch of a version spoken by several voices. ``speed`` is ``None`` for the version's own."""

    voice: str
    text: str
    speed: "Optional[float]" = None


@dataclass(frozen=True)
class NarrationVersion:
    """One numbered version of a scene. ``n`` starts at 1 and only grows.

    ``tone`` is a label and the one field that may change later, since it changes nothing a listener
    hears; the way of speaking is ``instructions``. ``treatment`` is a member of :data:`TREATMENTS`.
    With ``segments``, each one is spoken in its own voice and ``text`` only mirrors the lines. ``audio``
    is ``None`` until the version is recorded."""

    n: int
    text: str = ""
    provider: str = ""
    voice: str = ""
    speed: float = 1.0
    instructions: str = ""
    tone: str = ""
    treatment: str = ""
    segments: "tuple[Segment, ...]" = ()
    music: "Optional[Music]" = None
    created_at: "Optional[str]" = None
    audio: "Optional[Audio]" = None


@dataclass(frozen=True)
class NarrationScene:
    """A narrated scene and its versions, in order. ``id`` is chosen by the caller and has no ``:``,
    because it is one field of a send's reference."""

    id: str
    title: str = ""
    versions: "tuple[NarrationVersion, ...]" = ()


def _num(v: Any, default: float = 0.0) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return default if f != f else f


def _read_music(data: Any) -> "Optional[Music]":
    if not isinstance(data, Mapping):
        return None
    return Music(intro_s=max(0.0, _num(data.get("intro_s"))),
                 outro_s=max(0.0, _num(data.get("outro_s"))))


#: The only form a stored recording's sha may have. It names a file, so anything else (a path, a
#: ``..``) is read as no recording at all.
AUDIO_SHA_RE = re.compile(r"[0-9a-f]{64}")


def _read_audio(data: Any) -> "Optional[Audio]":
    if not isinstance(data, Mapping):
        return None
    sha = str(data.get("sha256") or "").strip()
    if not AUDIO_SHA_RE.fullmatch(sha):
        return None
    seconds = data.get("seconds")
    return Audio(sha256=sha, seconds=None if seconds is None else _num(seconds))


def _read_tone(data: Any) -> str:
    """The tone, read tolerantly: trimmed, runs of spaces collapsed and cut at :data:`TONE_MAX`."""
    if not isinstance(data, str):
        return ""
    return " ".join(data.split())[:TONE_MAX]


def _read_version(data: Any) -> "Optional[NarrationVersion]":
    if not isinstance(data, Mapping):
        return None
    try:
        n = int(data.get("n"))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if n < 1:
        return None
    norm = read_narration({"enabled": True, "provider": data.get("provider"),
                           "voice": data.get("voice"),
                           "instructions": data.get("instructions"),
                           "speed": data.get("speed")})
    created = data.get("created_at")
    return NarrationVersion(n=n, text=str(data.get("text") or ""),
                            provider=str(data.get("provider") or "").strip().lower(),
                            voice=norm.voice, speed=norm.speed, instructions=norm.instructions,
                            tone=_read_tone(data.get("tone")),
                            treatment=_read_treatment(data.get("treatment")),
                            segments=_read_segments(data.get("segments")),
                            music=_read_music(data.get("music")),
                            created_at=str(created) if created else None,
                            audio=_read_audio(data.get("audio")))


def _read_scene(data: Any) -> "Optional[NarrationScene]":
    if not isinstance(data, Mapping):
        return None
    scene_id = str(data.get("id") or "").strip()
    if not scene_id:
        return None
    versions = []
    raw = data.get("versions")
    if isinstance(raw, (list, tuple)):
        for item in raw:
            v = _read_version(item)
            if v is not None:
                versions.append(v)
    versions.sort(key=lambda v: v.n)
    return NarrationScene(id=scene_id, title=str(data.get("title") or ""),
                          versions=tuple(versions))


def read_narrations(data: Any) -> "list[NarrationScene]":
    """Read a stored ``narrations`` list. Whatever is malformed is dropped (a value that is not a list, a
    scene without an id, a version without a number of at least 1) and nothing raises."""
    out: "list[NarrationScene]" = []
    if isinstance(data, (list, tuple)):
        for item in data:
            scene = _read_scene(item)
            if scene is not None:
                out.append(scene)
    return out


def dump_version(v: NarrationVersion) -> dict:
    """A version as plain JSON values. ``segments`` is written only when there are any, and a segment's
    ``speed`` only when it has its own."""
    data = {"n": v.n, "text": v.text, "provider": v.provider, "voice": v.voice,
            "speed": v.speed, "instructions": v.instructions, "tone": v.tone,
            "treatment": v.treatment,
            "music": None if v.music is None else {"intro_s": v.music.intro_s,
                                                   "outro_s": v.music.outro_s},
            "created_at": v.created_at,
            "audio": None if v.audio is None else {"sha256": v.audio.sha256,
                                                   "seconds": v.audio.seconds}}
    if v.segments:
        data["segments"] = [
            {"voice": g.voice, "text": g.text, **({} if g.speed is None else {"speed": g.speed})}
            for g in v.segments]
    return data


def dump_scene(c: NarrationScene) -> dict:
    """A scene as plain JSON values."""
    return {"id": c.id, "title": c.title,
            "versions": [dump_version(v) for v in c.versions]}


def dump_narrations(scenes: "list[NarrationScene]") -> "list[dict]":
    """The stored form of the scenes, which :func:`read_narrations` reads back."""
    return [dump_scene(c) for c in scenes]


def find_scene(scenes: "list[NarrationScene]", scene_id: str) -> "Optional[NarrationScene]":
    """The scene with this id, or ``None``."""
    return next((c for c in scenes if c.id == scene_id), None)


def find_version(scene: NarrationScene, n: int) -> "Optional[NarrationVersion]":
    """The version with this number, or ``None``."""
    return next((v for v in scene.versions if v.n == n), None)


def next_version_n(scene: NarrationScene) -> int:
    """The number of the next version: one past the highest, or 1 for the first."""
    return (max((v.n for v in scene.versions), default=0)) + 1


def audio_shas(scenes: "list[NarrationScene]") -> "set[str]":
    """The sha of every recording the scenes point at. A file may be deleted only when its sha is not in
    this set for the scenes that stay."""
    return {v.audio.sha256 for c in scenes for v in c.versions if v.audio is not None}
