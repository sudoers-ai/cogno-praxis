"""The shape of a story and the rules a stored one must follow. Pure.

A STORY is a numbered arc told to a group over an ordered list of CALLS. The same arc may be told
again, to another group, as a new numbered VERSION: a version changes how the story is told, never
which calls it has. Stories live in the ``stories`` list of the league's configuration document;
this module owns their shape and touches no store::

    from cogno_praxis.league.story import story_by_group, validate_story

    story = validate_story({
        "n": 1, "title": "The Lighthouse",
        "versions": [{"n": 1, "group": "room-a", "calls": [
            {"id": "call-1", "title": "The first lamp", "opening": "The keeper was gone.",
             "links": [{"kind": "tip", "text": "Read it twice."}]}]}],
    })
    story["versions"][0]["calls"][0]["comfort"]     # []: every part is present in the stored form
    story_by_group([story])                        # {"room-a": 1}

* :func:`read_stories` is the tolerant reader: whatever is malformed is dropped and nothing raises,
  so a bad document never stops a send.
* :func:`validate_story` is the strict gate a save goes through: it refuses with a
  :class:`~cogno_praxis.league.errors.LeagueDataError` whose message is a member of :data:`REASONS`.
* :func:`dump_stories` writes the canonical form back.
* :func:`story_by_group` says which story a group belongs to, and :func:`story_target` composes the
  label under which that group reads documents.

What needs a store is the caller's: whether a group exists and may be told a story, whether another
story already uses it, and whether a poll id was declared. :data:`REASONS` holds those words too, so
a save has one closed list of refusals.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from cogno_praxis.league.errors import LeagueDataError

__all__ = [
    "OPENING_MAX",
    "COMFORT_MAX",
    "COMFORT_MSG_MAX",
    "LINKS_MAX",
    "LINK_TEXT_MAX",
    "LINK_KINDS",
    "LINK_URL_KINDS",
    "LINK_TEXT_KINDS",
    "SPONSOR_VALUES",
    "MAX_RULES_CHARS",
    "CALL_ID_RE",
    "POLL_ID_RE",
    "REASONS",
    "read_stories",
    "dump_stories",
    "validate_story",
    "story_by_group",
    "slug_call_id",
    "STORY_TARGET_SEP",
    "story_target",
    "story_n_of_target",
]

#: The most characters a story's own ``rules`` may have.
MAX_RULES_CHARS = 20_000
#: The form of a declared poll's id. A call names its poll by this id and nothing else.
POLL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")

#: The most characters a call's opening text may have.
OPENING_MAX = 4000
#: How many comfort messages one call may carry, and the most characters of each.
COMFORT_MAX = 3
COMFORT_MSG_MAX = 500
#: The most links one call may carry. They are a pool, not a batch: a send takes one of them
#: (:mod:`cogno_praxis.league.rotation`), and the list's order is the author's order of preference.
LINKS_MAX = 12
#: The most characters of a link that is a text and not an address.
LINK_TEXT_MAX = 1000
#: The kinds that carry an http or https ``url``; a ``text`` sent with one of them is ignored.
LINK_URL_KINDS = frozenset({"medium", "youtube", "short", "article", "comment"})
#: The kinds that carry an inline ``text`` and no ``url``.
LINK_TEXT_KINDS = frozenset({"text", "tip"})
#: Every kind a link may have. ``other`` takes either a url or a text.
LINK_KINDS = LINK_URL_KINDS | LINK_TEXT_KINDS | frozenset({"other"})
#: What a version's ``profile.sponsor`` may ask for: ``any`` (not a criterion, the default) or
#: ``confirmed`` (only a member whose sponsor is confirmed). Any other value reads as ``any``.
SPONSOR_VALUES = frozenset({"any", "confirmed"})
#: The form of a call's id. It has no ``:`` because it is one field of the reference a send is
#: booked under (:func:`cogno_praxis.league.rotation.make_call_ref`).
CALL_ID_RE = re.compile(r"[a-z0-9_-]{1,40}")
#: What stands between the persona and the story number in a :func:`story_target`.
STORY_TARGET_SEP = "#H"
_STORY_TARGET_RE = re.compile(r"\A(?P<persona>.+)#H(?P<n>[0-9]+)\Z")
#: Every word a save may be refused with.
REASONS = frozenset({
    "story_number_invalid",
    "version_number_invalid",
    "version_number_duplicate",
    "call_id_invalid",
    "call_id_duplicate",
    "opening_too_long",
    "comfort_invalid",
    "links_invalid",
    "link_kind_invalid",
    "link_url_invalid",
    "link_text_invalid",
    "poll_invalid",
    "poll_not_declared",
    "profile_invalid",
    "calls_differ_between_versions",
    "group_not_narrator",
    "group_in_use",
    "group_not_registered",
    "rules_too_long",
    "economy_requires_liga",
})


def _as_int(v: Any) -> "Optional[int]":
    """``v`` as an int, or ``None``. A bool is not an int here; a numeric string is."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _str(v: Any) -> str:
    return str(v) if v is not None else ""


def _read_bool(data: Any, key: str, default: bool) -> bool:
    """A story's switch: ``default`` when ``key`` is absent or stored as ``None``, else the stored
    value's truthiness."""
    if not isinstance(data, dict) or key not in data or data[key] is None:
        return default
    return bool(data[key])


def _int_list(v: Any) -> "list[int]":
    """The ints in ``v``, sorted and each once; anything that is not a list is empty."""
    if not isinstance(v, (list, tuple)):
        return []
    out = {i for i in (_as_int(x) for x in v) if i is not None}
    return sorted(out)


def _str_list(v: Any) -> "list[str]":
    if not isinstance(v, (list, tuple)):
        return []
    return [s for s in (str(x).strip() for x in v if x is not None) if s]


def _read_profile(data: Any) -> dict:
    """A version's profile in canonical form. Every criterion is optional and an empty one accepts
    everybody."""
    b = data if isinstance(data, dict) else {}
    sponsor = str(b.get("sponsor") or "any").strip().lower()
    return {"titles": _int_list(b.get("titles")),
            "bands": _int_list(b.get("bands")),
            "sponsor": sponsor if sponsor in SPONSOR_VALUES else "any",
            "entry_groups": _str_list(b.get("entry_groups"))}


def _read_audio(data: Any) -> "Optional[dict]":
    """A call's pointer to a recorded narration: ``{scene, n}``, where ``n`` is one recorded version or
    ``None`` for whatever the rotation picks. ``None`` when no scene is named."""
    if not isinstance(data, dict):
        return None
    scene = str(data.get("scene") or "").strip()
    if not scene:
        return None
    return {"scene": scene, "n": _as_int(data.get("n"))}


def _read_narration(data: Any) -> dict:
    b = data if isinstance(data, dict) else {}
    return {"text": _str(b.get("text")),
            "audio": _read_audio(b.get("audio")),
            "video": str(b.get("video") or "").strip()}


def _valid_url(url: str) -> bool:
    return url.startswith("http://") or url.startswith("https://")


def _read_link(item: Any) -> "Optional[dict]":
    """One link as ``{kind, url, text, label}``, or ``None`` when it is malformed: a url kind needs a
    valid ``url``, a text kind a non-blank ``text`` within :data:`LINK_TEXT_MAX`, ``other`` one of the
    two."""
    if not isinstance(item, dict):
        return None
    kind = str(item.get("kind") or "").strip().lower()
    if kind not in LINK_KINDS:
        return None
    url = str(item.get("url") or "").strip()
    text = str(item.get("text") or "")
    label = str(item.get("label") or "").strip()
    has_url = _valid_url(url)
    has_text = bool(text.strip()) and len(text) <= LINK_TEXT_MAX
    if kind in LINK_URL_KINDS:
        if not has_url:
            return None
        return {"kind": kind, "url": url, "text": "", "label": label}
    if kind in LINK_TEXT_KINDS:
        if not has_text:
            return None
        return {"kind": kind, "url": "", "text": text, "label": label}
    if has_url:
        return {"kind": kind, "url": url, "text": "", "label": label}
    if has_text:
        return {"kind": kind, "url": "", "text": text, "label": label}
    return None


def _read_links(data: Any) -> "list[dict]":
    if not isinstance(data, (list, tuple)):
        return []
    return [lk for lk in (_read_link(i) for i in data) if lk is not None]


def _read_poll(data: Any) -> "Optional[str]":
    """The id of the poll a call names, or ``None``. Only a string in the form of :data:`POLL_ID_RE` is
    one: the question and the options live where the poll is declared, never in the story."""
    if not isinstance(data, str):
        return None
    pid = data.strip()
    return pid if POLL_ID_RE.match(pid) else None


def _read_comfort(data: Any) -> "list[str]":
    if not isinstance(data, (list, tuple)):
        return []
    return [s for s in (str(x) for x in data if x is not None) if s.strip()][:COMFORT_MAX]


def _read_call(data: Any) -> "Optional[dict]":
    """One call in canonical form, or ``None`` when its id is missing or malformed: a call nobody can
    refer to is dropped."""
    if not isinstance(data, dict):
        return None
    cid = str(data.get("id") or "").strip()
    if not cid or not CALL_ID_RE.fullmatch(cid):
        return None
    return {"id": cid, "title": _str(data.get("title")),
            "opening": _str(data.get("opening")),
            "narration": _read_narration(data.get("narration")),
            "comfort": _read_comfort(data.get("comfort")),
            "links": _read_links(data.get("links")),
            "poll": _read_poll(data.get("poll"))}


def _read_version(data: Any) -> "Optional[dict]":
    if not isinstance(data, dict):
        return None
    n = _as_int(data.get("n"))
    if n is None or n < 1:
        return None
    calls = []
    raw = data.get("calls")
    if isinstance(raw, (list, tuple)):
        seen: "set[str]" = set()
        for item in raw:
            c = _read_call(item)
            if c is not None and c["id"] not in seen:
                seen.add(c["id"])
                calls.append(c)
    return {"n": n, "group": str(data.get("group") or "").strip(),
            "profile": _read_profile(data.get("profile")), "calls": calls}


def _read_story(data: Any) -> "Optional[dict]":
    if not isinstance(data, dict):
        return None
    n = _as_int(data.get("n"))
    if n is None or n < 1:
        return None
    versions = []
    raw = data.get("versions")
    if isinstance(raw, (list, tuple)):
        seen: "set[int]" = set()
        for item in raw:
            v = _read_version(item)
            if v is not None and v["n"] not in seen:
                seen.add(v["n"])
                versions.append(v)
    versions.sort(key=lambda v: v["n"])
    out = {"n": n, "title": _str(data.get("title")),
           "rules": _str(data.get("rules")),
           "own": _read_bool(data, "own", False),
           "liga": _read_bool(data, "liga", True),
           "economy": _read_bool(data, "economy", False),
           "versions": versions}
    if _read_bool(data, "series", False):
        out["series"] = True
    return out


def read_stories(data: Any) -> "list[dict]":
    """Read a stored ``stories`` list into its canonical form, sorted by number.

    Tolerant: anything malformed is dropped (a value that is not a list, a story or a version without
    a number of at least 1, a call without a usable id, the second of two equal numbers or ids) and
    nothing ever raises. A missing switch takes its default: ``own`` off, ``liga`` on, ``economy`` off.
    ``series`` is present only when it is true, so a story stored without it is written back
    unchanged."""
    out: "list[dict]" = []
    if isinstance(data, (list, tuple)):
        seen: "set[int]" = set()
        for item in data:
            s = _read_story(item)
            if s is not None and s["n"] not in seen:
                seen.add(s["n"])
                out.append(s)
    out.sort(key=lambda s: s["n"])
    return out


def dump_stories(stories: "list[dict]") -> "list[dict]":
    """The stored form of canonical stories. The two forms are the same today, so this is a deep copy
    in a stable order; a change of the stored shape would be made here."""
    return read_stories(stories)


def _fail(reason: str) -> "LeagueDataError":
    assert reason in REASONS, reason
    return LeagueDataError(reason)


def _validate_call(data: Any) -> dict:
    """One call, checked part by part and returned in canonical form; raises with a :data:`REASONS`
    word."""
    if not isinstance(data, dict):
        raise _fail("call_id_invalid")
    cid = str(data.get("id") or "").strip()
    if not cid or not CALL_ID_RE.fullmatch(cid):
        raise _fail("call_id_invalid")
    opening = _str(data.get("opening"))
    if len(opening) > OPENING_MAX:
        raise _fail("opening_too_long")
    comfort_raw = data.get("comfort")
    if comfort_raw is not None:
        if not isinstance(comfort_raw, (list, tuple)) or len(comfort_raw) > COMFORT_MAX:
            raise _fail("comfort_invalid")
        for msg in comfort_raw:
            if not isinstance(msg, str) or len(msg) > COMFORT_MSG_MAX:
                raise _fail("comfort_invalid")
    links_raw = data.get("links")
    if links_raw is not None:
        if not isinstance(links_raw, (list, tuple)) or len(links_raw) > LINKS_MAX:
            raise _fail("links_invalid")
        for lk in links_raw:
            if not isinstance(lk, dict):
                raise _fail("links_invalid")
            kind = str(lk.get("kind") or "").strip().lower()
            if kind not in LINK_KINDS:
                raise _fail("link_kind_invalid")
            url = str(lk.get("url") or "").strip()
            text = str(lk.get("text") or "")
            if kind in LINK_URL_KINDS:
                if not _valid_url(url):
                    raise _fail("link_url_invalid")
            elif kind in LINK_TEXT_KINDS:
                if not text.strip() or len(text) > LINK_TEXT_MAX:
                    raise _fail("link_text_invalid")
            else:
                if _valid_url(url):
                    pass
                elif text.strip() and len(text) <= LINK_TEXT_MAX:
                    pass
                else:
                    raise _fail("links_invalid")
    poll_raw = data.get("poll")
    if poll_raw not in (None, ""):
        if not isinstance(poll_raw, str) or not POLL_ID_RE.match(poll_raw.strip()):
            raise _fail("poll_invalid")
    c = _read_call(data)
    if c is None:
        raise _fail("call_id_invalid")
    return c


def validate_story(data: Any) -> dict:
    """Check ONE story for a save and return it in canonical form, or raise
    :class:`~cogno_praxis.league.errors.LeagueDataError` with a word of :data:`REASONS`.

    It checks structure: the story and version numbers (at least 1, versions unique), each call's id,
    the ceilings of a call's parts, the closed list of link kinds and their addresses, and the form of
    a poll id. ``rules`` may have at most :data:`MAX_RULES_CHARS` characters, and ``economy`` needs
    ``liga``. A profile is only read, never refused.

    Every version has the same calls, in the same order and with the same titles as the first one:
    what a version changes is the telling (opening, narration, comfort, links, poll). A story with one
    version, or with no calls, has nothing to compare.

    What depends on other records is left to the caller (see the module docstring)."""
    if not isinstance(data, dict):
        raise _fail("story_number_invalid")
    n = _as_int(data.get("n"))
    if n is None or n < 1:
        raise _fail("story_number_invalid")
    rules = _str(data.get("rules"))
    if len(rules) > MAX_RULES_CHARS:
        raise _fail("rules_too_long")
    own = _read_bool(data, "own", False)
    league = _read_bool(data, "liga", True)
    economy = _read_bool(data, "economy", False)
    # a story outside the league never carries coins
    if economy and not league:
        raise _fail("economy_requires_liga")
    versions_raw = data.get("versions")
    if versions_raw is None:
        versions_raw = []
    if not isinstance(versions_raw, (list, tuple)):
        raise _fail("version_number_invalid")
    out_versions: "list[dict]" = []
    seen_v: "set[int]" = set()
    for v in versions_raw:
        if not isinstance(v, dict):
            raise _fail("version_number_invalid")
        vn = _as_int(v.get("n"))
        if vn is None or vn < 1:
            raise _fail("version_number_invalid")
        if vn in seen_v:
            raise _fail("version_number_duplicate")
        seen_v.add(vn)
        calls_raw = v.get("calls") or []
        if not isinstance(calls_raw, (list, tuple)):
            raise _fail("call_id_invalid")
        seen_c: "set[str]" = set()
        out_calls: "list[dict]" = []
        for c in calls_raw:
            call = _validate_call(c)
            if call["id"] in seen_c:
                raise _fail("call_id_duplicate")
            seen_c.add(call["id"])
            out_calls.append(call)
        out_versions.append({"n": vn, "group": str(v.get("group") or "").strip(),
                             "profile": _read_profile(v.get("profile")), "calls": out_calls})
    out_versions.sort(key=lambda d: d["n"])
    if len(out_versions) >= 2:
        spine = [(c["id"], c["title"]) for c in out_versions[0]["calls"]]
        for v in out_versions[1:]:
            if [(c["id"], c["title"]) for c in v["calls"]] != spine:
                raise _fail("calls_differ_between_versions")
    out = {"n": n, "title": _str(data.get("title")),
           "rules": rules, "own": own, "liga": league, "economy": economy,
           "versions": out_versions}
    if _read_bool(data, "series", False):
        out["series"] = True
    return out


def slug_call_id(raw: Any, index: int, used: "set[str]") -> str:
    """A valid call id made from ``raw`` and not in ``used``.

    Lower-cased, every other character turned into ``-``, cut at 40. When nothing usable is left, or
    the id is taken, it is ``c<index>``, counting up until one is free. The caller adds the result to
    ``used``."""
    base = re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower()).strip("-")[:40]
    if not base or not CALL_ID_RE.fullmatch(base) or base in used:
        base = f"c{index}"
        while base in used:
            index += 1
            base = f"c{index}"
    return base


def story_by_group(stories: "list[dict]", *, except_story: "Optional[int]" = None
                    ) -> "dict[str, int]":
    """Which story each group belongs to, as ``{group: story number}``, over every version that names a
    group. ``except_story`` leaves one story out (the one being saved).

    A ``series`` story claims no group: it may share one with an ordinary story, and the group still
    resolves to the ordinary one."""
    out: "dict[str, Any]" = {}
    for s in stories:
        if except_story is not None and s.get("n") == except_story:
            continue
        if s.get("series"):
            continue
        for v in s.get("versions", []):
            g = str(v.get("group") or "").strip()
            if g:
                out[g] = s.get("n")
    return out


def story_target(persona_id: str, story_n: object) -> str:
    """The label under which a group of story ``story_n`` reads documents: ``"<persona_id>#H<n>"``."""
    return f"{str(persona_id)}{STORY_TARGET_SEP}{story_n}"


def story_n_of_target(target: Any) -> "Optional[int]":
    """The story number inside a :func:`story_target`, or ``None`` when ``target`` is not one."""
    m = _STORY_TARGET_RE.match(str(target or ""))
    return int(m.group("n")) if m else None
