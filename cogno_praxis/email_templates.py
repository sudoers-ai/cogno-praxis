"""A persona's stored e-mail TEMPLATES, and the tenant's own tags beside them — the doors.

A tenant writes, per persona, the e-mails that persona may send on request: a name, a subject, a
body with markers, the PROFILES allowed to fire it and an ``active`` flag. The markers and their
rules are :mod:`cogno_praxis.email_fields`; the render is there too. This module only decides which
templates are stored and which of the stored ones exist. **It ships no template**: every template
is data the caller passes, and every sentence a refusal says is :class:`TemplateTexts`.

**Stored as JSON in a text column** — a list of ``{"id", "name", "subject", "body", "profiles",
"active"}`` — and read through two doors:

* :func:`normalise_templates` — the SAVE door: every refusal NAMED, per template, so an admin reads
  which template and why. Nothing is stored on any refusal;
* :func:`parse_templates` — the TURN door, TOLERANT: a malformed row costs the tenant that template,
  never the contact a reply. It drops what the save would have refused, through the SAME checks, so
  the two can never disagree about which templates exist.

**A stored template the save would refuse TODAY is never deleted and never offered.** A row written
before a rule existed stays in the column; the turn drops it, and :func:`refused_stored` says which
ones and why, in the save door's own sentences. Fixing or removing it is the tenant's act.

**The tenant's own tags live in its settings**, a mapping the host keeps, under the
``EMAIL_CUSTOM_TAG…_KEY`` names below: the tags (``{name: value}``, an empty value being a FREE
tag, filled from the conversation), the names of the tags it REMOVED, the hints and the sources of
the free ones, and the SCOPE of each — the personas it serves. Every ``…_of(settings)`` here is the
turn's reading of one of them: tolerant, never raises, and what the save would keep. A template
that cites a tag the tenant has since removed still exists, and its send asks for the value; one
that cites a name never declared (a typo) is refused at the save and dropped at the turn.

**The profiles are a closed alphabet** — ``ADMIN``, ``SUPERVISOR``, ``EMPLOYEE``. ``GUEST`` is not
in it: a contact never fires an e-mail template.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, fields
from typing import Any, Callable, Iterable, Mapping, Optional

from cogno_praxis.email_fields import (MAX_BODY_CHARS, EmailAppearance, is_custom_tag_name,
                                       parse_custom_tag_hints, parse_custom_tag_scopes,
                                       parse_custom_tags, parse_email_appearance,
                                       validate_template)
from cogno_praxis.logsafe import id_sha

__all__ = [
    "DEFAULT_TEMPLATE_TEXTS", "EMAIL_APPEARANCE_KEY", "EMAIL_CUSTOM_TAGS_KEY",
    "EMAIL_CUSTOM_TAGS_REMOVED_KEY", "EMAIL_CUSTOM_TAG_HINTS_KEY", "EMAIL_CUSTOM_TAG_SCOPES_KEY",
    "EMAIL_CUSTOM_TAG_SOURCES_KEY", "EMAIL_PROFILES", "MAX_NAME_CHARS", "MAX_REMOVED_TAGS",
    "MAX_SUBJECT_CHARS", "MAX_TEMPLATES", "TAG_SOURCES", "TAG_SOURCE_CONVERSATION",
    "TAG_SOURCE_READING", "TEMPLATE_ID", "EmailTemplate", "TemplateTexts", "business_persona_ids",
    "custom_tag_hints_of", "custom_tag_scopes_of", "custom_tag_source_problems",
    "custom_tag_sources_of", "custom_tags_of", "email_appearance_dict", "email_appearance_of",
    "fireable", "normalise_custom_tag_sources", "normalise_templates", "oversized_templates",
    "parse_templates", "persona_appearance_of", "persona_labels", "persona_shown",
    "refused_stored", "removed_tags_of", "scope_refusal_for", "stored_templates",
]

log = logging.getLogger(__name__)

#: Who may fire a template. Closed; ``GUEST`` is absent on purpose.
EMAIL_PROFILES: "tuple[str, ...]" = ("ADMIN", "SUPERVISOR", "EMPLOYEE")
#: Ceilings on what one persona carries. A runaway guard, not a product limit.
MAX_TEMPLATES = 20
MAX_NAME_CHARS = 80
#: The ceiling on a template's SUBJECT: half of RFC 5322's 998-character line limit. Checked at the
#: SAVE only (:func:`oversized_templates`): the turn never drops a stored template for its size.
#: The body's ceiling is :data:`cogno_praxis.email_fields.MAX_BODY_CHARS`.
MAX_SUBJECT_CHARS = 500
#: A template's ``id``: a SLUG. It is a key a tool's schema may carry, so it is never text: checked
#: (``fullmatch``) at the save door. An id stored before the rule is not touched (``keep_ids``).
TEMPLATE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

# ── the settings keys, each spelled once ─────────────────────────────────────────────────────
#: The tenant's tags: ``{name: value}``; an EMPTY value is a FREE tag.
EMAIL_CUSTOM_TAGS_KEY = "email_custom_tags"
#: The NAMES of the tags the tenant removed (a list), so the turn can tell a removed tag (the
#: template is kept, the send asks) from a name never declared (refused).
EMAIL_CUSTOM_TAGS_REMOVED_KEY = "email_custom_tags_removed"
#: The ceiling on that list, for the host's save door: only GROWTH past it is worth refusing.
MAX_REMOVED_TAGS = 500
#: The hints of the FREE tags: ``{name: hint}``.
EMAIL_CUSTOM_TAG_HINTS_KEY = "email_custom_tag_hints"
#: The source of each FREE tag: ``{name: source}``, one of :data:`TAG_SOURCES`.
EMAIL_CUSTOM_TAG_SOURCES_KEY = "email_custom_tag_sources"
#: The scope of each tag: ``{name: [persona id, …]}``; absent or empty is every persona.
EMAIL_CUSTOM_TAG_SCOPES_KEY = "email_custom_tag_scopes"
#: An appearance the tenant keeps for every persona at once (:func:`email_appearance_of`).
EMAIL_APPEARANCE_KEY = "email_appearance"

#: Where a FREE tag's value comes from — a closed alphabet, STORED, so the two words are data and
#: stay in Portuguese like the markers of ``email_fields``. ``conversa``: the requester says it
#: (the DEFAULT: a tag with no declared source is this one). ``leitura``: the persona READS it with
#: its tools, and the requester is never asked for it.
TAG_SOURCE_CONVERSATION = "conversa"
TAG_SOURCE_READING = "leitura"
TAG_SOURCES: "tuple[str, ...]" = (TAG_SOURCE_CONVERSATION, TAG_SOURCE_READING)


# ── the sentences ────────────────────────────────────────────────────────────────────────────
_SLOT = re.compile(r"\{(\w+)\}")


def _fill_text(text: str, **values: object) -> str:
    """``text`` with every ``{name}`` of ``values`` replaced — ONE pass, so a value that holds a
    brace is printed and never read; a ``{…}`` that is not one of ``values`` stays as written."""
    return _SLOT.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0),
                     text)


def _check_text_slots(texts: Any) -> None:
    """Raise ``ValueError`` when a field of ``texts`` (a dataclass of sentences) is blank, or names
    a ``{slot}`` its default does not: the caller's typo is found when the host starts, and not in
    a sentence somebody reads."""
    for f in fields(texts):
        text = getattr(texts, f.name)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{type(texts).__name__}.{f.name} is blank")
        known = set(_SLOT.findall(str(f.default)))
        strange = sorted(set(_SLOT.findall(text)) - known)
        if strange:
            raise ValueError(f"{type(texts).__name__}.{f.name} has no slot {', '.join(strange)}; "
                             f"it has: {', '.join(sorted(known)) or 'none'}")


@dataclass(frozen=True)
class TemplateTexts:
    """Every sentence a refusal of this module says — what the tenant's admin reads. The defaults
    are neutral English; a host passes its own as ``texts=``. A field may use the ``{slots}`` its
    default uses, and no other (``ValueError`` when the object is built).

    The sentences about a MARKER are not here: they are
    :func:`cogno_praxis.email_fields.validate_template`'s, and so is the word it gives ``{where}``.
    """

    not_an_object: str = "expected an object with id, name, subject, body, profiles and active"
    no_id: str = "missing id"
    bad_id: str = "invalid id: use 1 to 64 of a-z, A-Z, 0-9, _ and -"
    repeated_id: str = "duplicate id: {id}"
    repeated_id_unquoted: str = "duplicate id"
    no_name: str = "missing name"
    name_too_long: str = "name too long: {count} characters, limit {limit}"
    not_text: str = "subject and body must both be strings"
    subject_too_long: str = "subject too long: {count} characters, limit {limit}"
    body_too_long: str = "body too long: {count} characters, limit {limit}"
    no_profiles: str = "pick at least one profile: {profiles}"
    unknown_profiles: str = "no such profile: {unknown} (pick from {profiles})"
    active_not_boolean: str = "active is not a boolean"
    not_a_list: str = "expected a list of templates"
    too_many: str = "too many templates: {count}, limit {limit}"
    source_of_no_tag: str = "cannot set a source for \"{name}\": no such tag"
    source_of_fixed_tag: str = "cannot set a source for [{name}]: its value is fixed"
    unknown_source: str = "invalid source for [{name}]: expected {conversation} or {reading}"
    sources_not_an_object: str = "expected an object that maps each tag to its source"
    out_of_scope_one: str = "{where}: [{tag}] is reserved for {personas}"
    out_of_scope_many: str = "{where}: [{tag}] is reserved for these personas: {personas}"

    def __post_init__(self) -> None:
        _check_text_slots(self)


#: The sentences of a caller that passes none.
DEFAULT_TEMPLATE_TEXTS = TemplateTexts()


# ── the tenant's tags, as the turn reads them ────────────────────────────────────────────────
def _setting(settings: Any, key: str) -> Any:
    return settings.get(key) if isinstance(settings, Mapping) else None


def custom_tags_of(settings: Any) -> "dict[str, str]":
    """The tenant's company tags, from its ``settings``: what the save would keep, anything else
    dropped (:func:`cogno_praxis.email_fields.parse_custom_tags`). Never raises; settings that are
    no mapping, or a key that holds no map, read as no tags."""
    return parse_custom_tags(_setting(settings, EMAIL_CUSTOM_TAGS_KEY))


def custom_tag_hints_of(settings: Any) -> "dict[str, str]":
    """The hints of the tenant's FREE tags, against the tags the turn reads: a hint of a tag that
    is fixed now, or gone, is dropped. Never raises. A hint is the tenant's TEXT: a caller that
    puts one in a prompt treats it as such."""
    return parse_custom_tag_hints(_setting(settings, EMAIL_CUSTOM_TAG_HINTS_KEY),
                                  custom_tags_of(settings))


def custom_tag_source_problems(name: object, source: object, tags: "Mapping[str, str]", *,
                               texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS
                               ) -> "tuple[str, ...]":
    """Every reason ``source`` cannot be the source of the company tag ``name``, given the tenant's
    ``tags`` (as stored) — ``()`` when it can. Never raises. A source belongs to a FREE tag only (a
    fixed one is filled by its value) and is one word of :data:`TAG_SOURCES`, exactly. The
    sentences never quote the source sent: a value outside the alphabet is anybody's text."""
    known = tags if isinstance(tags, Mapping) else {}
    if (not isinstance(name, str) or name not in known or not is_custom_tag_name(name)
            or not isinstance(known[name], str)):
        shown = name[:40] if isinstance(name, str) else type(name).__name__
        return (_fill_text(texts.source_of_no_tag, name=shown),)
    if known[name].strip():
        return (_fill_text(texts.source_of_fixed_tag, name=name),)
    if source not in TAG_SOURCES:
        return (_fill_text(texts.unknown_source, name=name, conversation=TAG_SOURCE_CONVERSATION,
                          reading=TAG_SOURCE_READING),)
    return ()


def normalise_custom_tag_sources(raw: object, tags: "Mapping[str, str]", *,
                                 texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS
                                 ) -> "tuple[dict[str, str], tuple[str, ...]]":
    """The SAVE door for the sources of the tenant's FREE tags: ``(stored, refusals)``.

    ``tags`` is the map as it will be stored. ``None`` is no sources. ``stored`` keeps every
    declared source as declared (the default included: what the admin chose is what is echoed) and
    is ``{}`` whenever ``refusals`` is not empty. Never raises."""
    if raw is None:
        return {}, ()
    if not isinstance(raw, Mapping):
        return {}, (texts.sources_not_an_object,)
    refusals: "list[str]" = []
    stored: "dict[str, str]" = {}
    for name, source in raw.items():
        why = custom_tag_source_problems(name, source, tags, texts=texts)
        if why:
            refusals += why
        elif isinstance(name, str) and isinstance(source, str):
            stored[name] = source
    return ({}, tuple(refusals)) if refusals else (stored, ())


def custom_tag_sources_of(settings: Any) -> "dict[str, str]":
    """The sources of the tenant's FREE tags: those the save would keep against the tags the turn
    reads (a source of a tag that is fixed now, or gone, or a word outside :data:`TAG_SOURCES` is
    dropped). Never raises. A free tag with no source here is :data:`TAG_SOURCE_CONVERSATION`."""
    raw = _setting(settings, EMAIL_CUSTOM_TAG_SOURCES_KEY)
    if not isinstance(raw, Mapping):
        return {}
    tags = custom_tags_of(settings)
    return {name: source for name, source in raw.items()
            if isinstance(name, str) and isinstance(source, str)
            and not custom_tag_source_problems(name, source, tags)}


def custom_tag_scopes_of(settings: Any) -> "dict[str, tuple[str, ...]]":
    """The scopes of the tenant's company tags, against the tags the turn reads: a scope of a tag
    that is gone, or one that is not a list of ids, is dropped (that tag serves every persona).
    Never raises. An id the host's catalogue no longer has narrows the tag, never widens it."""
    return parse_custom_tag_scopes(_setting(settings, EMAIL_CUSTOM_TAG_SCOPES_KEY),
                                   custom_tags_of(settings))


def removed_tags_of(settings: Any) -> "tuple[str, ...]":
    """The names of the company tags the tenant REMOVED — sorted, only names a tag can have, never
    one that is a tag again now. Never raises; anything else reads as none."""
    raw = _setting(settings, EMAIL_CUSTOM_TAGS_REMOVED_KEY)
    if not isinstance(raw, (list, tuple)):
        return ()
    current = custom_tags_of(settings)
    return tuple(sorted({n for n in raw if is_custom_tag_name(n) and n not in current}))


# ── the personas a scope names ───────────────────────────────────────────────────────────────
def business_persona_ids(registry: "Optional[Mapping[str, Any]]") -> "tuple[str, ...]":
    """The ids a scope may name: the personas of the host's ``registry`` (``{id: spec}``) whose
    spec does not say ``system`` — the ones a tenant configures — in the registry's order."""
    return tuple(str(pid) for pid, spec in (registry or {}).items()
                 if not getattr(spec, "system", False))


def _same_word(a: str, b: str) -> bool:
    """Casefold and no accent-fold: one side is a persona id, which is ASCII."""
    return a.strip().casefold() == b.strip().casefold()


def persona_labels(registry: "Optional[Mapping[str, Any]]", *, area_attr: str = "area",
                   role_attr: str = "role") -> "dict[str, str]":
    """``{persona id: label}`` — how a refusal names a persona beside its id: the spec's AREA (a
    department), else its ROLE, the first letter upper-case. A persona with neither has no entry,
    and is named by its id alone. ``area_attr`` and ``role_attr`` are the names those two have on
    the host's spec, whose words are in the host's language.

    One exception: a role that IS the persona's id, letter case aside («sdr» for ``SDR``), is an
    acronym and is shown in upper case, never as «Sdr». An area is a department name and stays as
    any other."""
    out: "dict[str, str]" = {}
    for pid, spec in (registry or {}).items():
        area = " ".join(str(getattr(spec, area_attr, "") or "").split())
        role = " ".join(str(getattr(spec, role_attr, "") or "").split())
        word = area or role
        if not word:
            continue
        if not area and role and _same_word(role, str(pid)):
            out[str(pid)] = str(pid).upper()
        else:
            out[str(pid)] = word[:1].upper() + word[1:]
    return out


def persona_shown(persona_id: str, labels: "Optional[Mapping[str, str]]") -> str:
    """A persona as a refusal names it: the label, then the id in brackets — or the id alone when
    it has no label."""
    label = (labels or {}).get(persona_id, "")
    return f"{label} ({persona_id})" if label else persona_id


def scope_refusal_for(labels: "Optional[Mapping[str, str]]", *,
                      texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS
                      ) -> "Callable[[str, str, tuple[str, ...]], str]":
    """The composer ``validate_template(…, scope_refusal=…)`` calls for a tag outside the scope of
    the template's persona. The personas are named in the order the scope carries them."""
    def compose(where: str, name: str, scope: "tuple[str, ...]") -> str:
        text = texts.out_of_scope_one if len(scope) == 1 else texts.out_of_scope_many
        return _fill_text(text, where=where, tag=name,
                         personas=", ".join(persona_shown(pid, labels) for pid in scope))
    return compose


# ── the appearance ───────────────────────────────────────────────────────────────────────────
def email_appearance_of(settings: Any) -> "Optional[EmailAppearance]":
    """The appearance the tenant keeps in its ``settings`` for every persona at once, or ``None``.
    A host that keeps one per persona reads :func:`persona_appearance_of` instead."""
    return parse_email_appearance(_setting(settings, EMAIL_APPEARANCE_KEY))


def persona_appearance_of(row: Any) -> "Optional[EmailAppearance]":
    """The appearance of ONE persona: the JSON object in ``row.email_appearance``, a text column,
    through :func:`cogno_praxis.email_fields.parse_email_appearance` — or ``None``: no row, nothing
    stored, an unreadable column or nothing the door keeps. ``None`` is the plain default (the
    tenant's name in the header and no signature block). Never raises, and never falls back to the
    tenant's settings."""
    raw = getattr(row, "email_appearance", "") if row is not None else ""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        decoded = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return parse_email_appearance(decoded) if isinstance(decoded, dict) else None


def email_appearance_dict(appearance: Any) -> "dict[str, Any]":
    """An appearance as an API answers it: only the fields that carry a value, the social links as
    ``{label, url, icon_url}`` (the icon only when there is one). ``{}`` for none."""
    if appearance is None:
        return {}
    out: "dict[str, Any]" = {}
    for name in ("sender_name", "accent_color", "logo_url", "department", "email", "phone",
                 "site"):
        value = getattr(appearance, name, "")
        if value:
            out[name] = value
    links = [{k: v for k, v in (("label", lk.label), ("url", lk.url), ("icon_url", lk.icon_url))
              if v} for lk in getattr(appearance, "links", ())]
    if links:
        out["links"] = links
    return out


# ── the templates ────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class EmailTemplate:
    """One validated template, as the turn reads it."""

    id: str
    name: str
    subject: str
    body: str
    profiles: "tuple[str, ...]"
    active: bool = True

    def as_dict(self) -> "dict[str, Any]":
        return {"id": self.id, "name": self.name, "subject": self.subject, "body": self.body,
                "profiles": list(self.profiles), "active": self.active}


def _one(item: Any, *, assign_id: bool, persona: str,
         custom_tags: "Optional[Mapping[str, str]]" = None,
         removed_tags: "Iterable[str]" = (),
         keep_ids: "frozenset[str]" = frozenset(),
         tag_scopes: "Optional[Mapping[str, Iterable[str]]]" = None,
         labels: "Optional[Mapping[str, str]]" = None,
         texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS
         ) -> "tuple[Optional[EmailTemplate], list[str]]":
    """One template of ``persona`` → ``(template, refusals)``; ``template`` is ``None`` whenever
    refusals exist. At the SAVE (``assign_id``) an id out of :data:`TEMPLATE_ID` is refused unless
    it is one already stored (``keep_ids``); the turn reads stored ids as they are."""
    if not isinstance(item, dict):
        return None, [texts.not_an_object]
    out: "list[str]" = []
    tid = str(item.get("id") or "").strip()
    if not tid:
        if assign_id:
            tid = uuid.uuid4().hex
        else:
            out.append(texts.no_id)
    elif assign_id and not _id_ok(tid, keep_ids):
        out.append(texts.bad_id)
    name = str(item.get("name") or "").strip()
    if not name:
        out.append(texts.no_name)
    elif len(name) > MAX_NAME_CHARS:
        out.append(_fill_text(texts.name_too_long, count=len(name), limit=MAX_NAME_CHARS))
    subject, body = item.get("subject"), item.get("body")
    if not isinstance(subject, str) or not isinstance(body, str):
        out.append(texts.not_text)
        subject, body = str(subject or ""), str(body or "")
    out += validate_template(subject, body, persona=str(persona or ""),
                             custom_tags=dict(custom_tags or {}),
                             removed_tags=tuple(removed_tags or ()),
                             tag_scopes=dict(tag_scopes or {}),
                             scope_refusal=scope_refusal_for(labels, texts=texts))
    raw_profiles = item.get("profiles")
    every = ", ".join(EMAIL_PROFILES)
    if not isinstance(raw_profiles, list) or not raw_profiles:
        out.append(_fill_text(texts.no_profiles, profiles=every))
        profiles: "tuple[str, ...]" = ()
    else:
        wanted = [str(p).strip().upper() for p in raw_profiles]
        bad = [p for p in wanted if p not in EMAIL_PROFILES]
        if bad:
            out.append(_fill_text(texts.unknown_profiles, unknown=", ".join(bad), profiles=every))
        profiles = tuple(p for p in EMAIL_PROFILES if p in wanted)
    active = item.get("active", True)
    if not isinstance(active, bool):
        out.append(texts.active_not_boolean)
    if out:
        return None, out
    return EmailTemplate(id=tid, name=name, subject=subject.strip(), body=body,
                         profiles=profiles, active=bool(active)), []


def _id_ok(tid: str, keep_ids: "frozenset[str]" = frozenset()) -> bool:
    """A slug, or an id already stored (written before the rule: never touched, never refused)."""
    return bool(TEMPLATE_ID.fullmatch(tid)) or tid in keep_ids


def _echo_id(item: Any, keep_ids: "frozenset[str]") -> str:
    """The id a refusal echoes: the one sent, when it is one the door accepts — else ``""``, so an
    id out of form (a line break, a header) is quoted nowhere in the answer."""
    raw = str(item.get("id") or "") if isinstance(item, dict) else ""
    return raw if not raw.strip() or _id_ok(raw.strip(), keep_ids) else ""


def oversized_templates(items: Any, stored_raw: str, *, keep_ids: "Iterable[str]" = (),
                        texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS) -> "list[dict[str, Any]]":
    """The templates of a SAVE whose subject or body is over its ceiling — one entry each, in the
    template door's own shape (``{"index", "id", "name", "refusals"}``), ``[]`` when none.

    Run BEFORE :func:`normalise_templates`, so a subject of megabytes is refused without being
    validated. The subject is measured as stored (stripped) against :data:`MAX_SUBJECT_CHARS`, the
    body against :data:`~cogno_praxis.email_fields.MAX_BODY_CHARS`.

    A subject or body EQUAL to the one stored under the same id is not measured: a form re-sends
    every template when one is edited, and one stored before the ceiling must not refuse its
    neighbour's edit (growth is refused, standing still is not). A refusal never quotes the text,
    nor a name out of its own ceiling. A list that is not a list, or is over :data:`MAX_TEMPLATES`,
    is left to :func:`normalise_templates`, which refuses it."""
    if not isinstance(items, list) or len(items) > MAX_TEMPLATES:
        return []
    kept_ids = frozenset(str(k).strip() for k in (keep_ids or ()))
    stored = {str(t.get("id") or "").strip(): t for t in stored_templates(stored_raw)
              if isinstance(t, dict)}
    out: "list[dict[str, Any]]" = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "").strip()
        before = stored.get(tid, {}) if tid else {}
        why: "list[str]" = []
        subject, body = item.get("subject"), item.get("body")
        if isinstance(subject, str) and len(subject.strip()) > MAX_SUBJECT_CHARS \
                and subject.strip() != str(before.get("subject") or "").strip():
            why.append(_fill_text(texts.subject_too_long, count=len(subject.strip()),
                                 limit=MAX_SUBJECT_CHARS))
        if isinstance(body, str) and len(body) > MAX_BODY_CHARS and body != before.get("body"):
            why.append(_fill_text(texts.body_too_long, count=len(body), limit=MAX_BODY_CHARS))
        if why:
            name = str(item.get("name") or "")
            out.append({"index": i, "id": _echo_id(item, kept_ids),
                        "name": name if len(name.strip()) <= MAX_NAME_CHARS else "",
                        "refusals": why})
    return out


def normalise_templates(items: Any, *, persona: str,
                        custom_tags: "Optional[Mapping[str, str]]" = None,
                        keep_ids: "Iterable[str]" = (),
                        tag_scopes: "Optional[Mapping[str, Iterable[str]]]" = None,
                        persona_labels: "Optional[Mapping[str, str]]" = None,
                        texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS
                        ) -> "tuple[str, list[dict[str, Any]]]":
    """The SAVE door: ``(stored JSON, refusals)``. ``refusals`` is one entry per refused template —
    ``{"index", "id", "name", "refusals": [...]}`` — and when it is not empty nothing is stored.

    ``persona`` is the persona the list is saved FOR, with NO default: a door that forgot whose
    template it reads would answer another persona's rules. A template sent without an ``id`` gets
    one (a uuid).

    ``custom_tags`` — the tenant's tags of NOW (:func:`custom_tags_of`): their names are markers
    beside the default ones, and a multi-line one is refused in a subject. A tag the tenant does
    not have is refused like any unknown marker.

    ``keep_ids`` — the ids ALREADY stored for this persona: an id is a slug (:data:`TEMPLATE_ID`),
    and one stored before that rule is accepted when it is sent back, never rewritten.

    ``tag_scopes`` — the scopes of the tags (:func:`custom_tag_scopes_of`): a tag outside
    ``persona``'s scope is refused, and the refusal names the scope by ``persona_labels``
    (:func:`persona_labels`). A caller that passes ``custom_tags`` passes these too.

    ``texts`` — the sentences (:class:`TemplateTexts`)."""
    kept_ids = frozenset(str(k).strip() for k in (keep_ids or ()))
    if not isinstance(items, list):
        return "", [{"index": None, "id": "", "name": "", "refusals": [texts.not_a_list]}]
    if len(items) > MAX_TEMPLATES:
        return "", [{"index": None, "id": "", "name": "",
                     "refusals": [_fill_text(texts.too_many, count=len(items),
                                            limit=MAX_TEMPLATES)]}]
    kept: "list[EmailTemplate]" = []
    refused: "list[dict[str, Any]]" = []
    seen: "set[str]" = set()
    for i, item in enumerate(items):
        tpl, why = _one(item, assign_id=True, persona=persona, custom_tags=custom_tags,
                        keep_ids=kept_ids, tag_scopes=tag_scopes, labels=persona_labels,
                        texts=texts)
        if tpl is not None and tpl.id in seen:
            why = [_fill_text(texts.repeated_id, id=tpl.id) if TEMPLATE_ID.fullmatch(tpl.id)
                   else texts.repeated_id_unquoted]
            tpl = None
        if tpl is None:
            d = item if isinstance(item, dict) else {}
            refused.append({"index": i, "id": _echo_id(d, kept_ids),
                            "name": str(d.get("name") or ""), "refusals": why})
            continue
        seen.add(tpl.id)
        kept.append(tpl)
    if refused:
        return "", refused
    return json.dumps([t.as_dict() for t in kept], ensure_ascii=False), []


def stored_templates(raw: str) -> "list[Any]":
    """The stored list exactly as stored, ``[]`` when unreadable."""
    try:
        decoded = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return []
    return decoded if isinstance(decoded, list) else []


def refused_stored(raw: str, *, persona: str,
                   custom_tags: "Optional[Mapping[str, str]]" = None,
                   removed_tags: "Iterable[str]" = (),
                   tag_scopes: "Optional[Mapping[str, Iterable[str]]]" = None,
                   persona_labels: "Optional[Mapping[str, str]]" = None,
                   texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS) -> "list[dict[str, Any]]":
    """The STORED templates of ``persona`` the save door would refuse today — one entry each, in
    the save's own shape (``{"index", "id", "name", "refusals"}``), ``[]`` when every one is fine.

    Exactly the templates :func:`parse_templates` drops, by the same checks, so what the admin is
    shown as refused is what the turn does not offer. Read-only: nothing is rewritten. A template
    whose company tag was REMOVED (``removed_tags``) is NOT refused here, as it is not dropped
    there: it is offered, and its send asks for the value."""
    out: "list[dict[str, Any]]" = []
    seen: "set[str]" = set()
    for i, item in enumerate(stored_templates(raw)):
        tpl, why = _one(item, assign_id=False, persona=persona, custom_tags=custom_tags,
                        removed_tags=removed_tags, tag_scopes=tag_scopes, labels=persona_labels,
                        texts=texts)
        if tpl is not None and tpl.id in seen:
            why = [_fill_text(texts.repeated_id, id=tpl.id)]
            tpl = None
        if tpl is None:
            d = item if isinstance(item, dict) else {}
            out.append({"index": i, "id": str(d.get("id") or ""),
                        "name": str(d.get("name") or ""), "refusals": why})
            continue
        seen.add(tpl.id)
    return out


def parse_templates(raw: str, *, persona: str,
                    custom_tags: "Optional[Mapping[str, str]]" = None,
                    removed_tags: "Iterable[str]" = (),
                    tag_scopes: "Optional[Mapping[str, Iterable[str]]]" = None
                    ) -> "tuple[EmailTemplate, ...]":
    """The TURN door: the stored templates of ``persona`` that pass the save's checks, in stored
    order.

    A template the save would refuse is dropped and logged by the digest of its id: never its text,
    which is the tenant's prose, and never the raw id, which in an old row may be free text. One
    check is the turn's own: a company tag the tenant has REMOVED since the template was saved
    (``removed_tags``, :func:`removed_tags_of`) does not drop it — the template is offered and its
    send asks for the value; a name never declared still does. ``custom_tags`` are the tenant's
    tags of now, which also decide whether a multi-line tag sits in a subject. ``tag_scopes``: a
    template that cites a tag outside ``persona``'s scope is dropped, as the save refuses it."""
    out: "list[EmailTemplate]" = []
    seen: "set[str]" = set()
    for item in stored_templates(raw):
        tpl, why = _one(item, assign_id=False, persona=persona, custom_tags=custom_tags,
                        removed_tags=removed_tags, tag_scopes=tag_scopes)
        if tpl is None or tpl.id in seen:
            raw_id = str(item.get("id") or "") if isinstance(item, dict) else ""
            log.warning("stage=email_templates event=email_template_dropped id_sha=%s "
                        "reasons=%d", id_sha(raw_id) or "-", len(why) or 1)
            continue
        seen.add(tpl.id)
        out.append(tpl)
    return tuple(out)


def fireable(templates: "Iterable[EmailTemplate]", role: str) -> "tuple[EmailTemplate, ...]":
    """The ACTIVE templates whose profiles contain ``role`` — what this requester may fire.

    ``role`` is compared as written (upper-cased): ``SUPERVISOR`` is not ``ADMIN``, and an empty
    or ``GUEST`` role fires nothing."""
    r = (role or "").strip().upper()
    if r not in EMAIL_PROFILES:
        return ()
    return tuple(t for t in templates if t.active and r in t.profiles)
