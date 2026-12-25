"""``cogno_praxis.email_templates``: the save refuses by name, the turn drops the same templates.

The markers are ``cogno_praxis.email_fields``' and are pinned there. What is pinned here is the
rest: the shape of a template and its refusals, the id that is a slug and is never quoted when it
is not, the ceilings that refuse growth and not what is stored, the tenant's tags as the turn reads
them from its settings, the label a refusal gives a persona, and the sentences, which are the
caller's. Every name, text and address is invented.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from types import SimpleNamespace as Row

import pytest

from cogno_praxis import email_templates as et
from cogno_praxis.email_fields import MAX_BODY_CHARS, EmailAppearance, SocialLink
from cogno_praxis.email_templates import (DEFAULT_TEMPLATE_TEXTS, TemplateTexts, fireable,
                                          normalise_templates, oversized_templates,
                                          parse_templates, refused_stored, stored_templates)
from cogno_praxis.logsafe import id_sha

P = "SECRETARY"
GOOD = {"id": "notice", "name": "Notice", "subject": "Notice from [empresa]",
        "body": "Hello [nome],\n\n[conteudo]", "profiles": ["SUPERVISOR"], "active": True}


def _with(**change: object) -> dict:
    return {**GOOD, **change}


def _why(item: object, **kw: object) -> "list[str]":
    stored, refused = normalise_templates([item], persona=P, **kw)      # type: ignore[arg-type]
    assert (stored == "") is bool(refused)
    return refused[0]["refusals"] if refused else []


# ── the save door ─────────────────────────────────────────────────────────────────────────
T = DEFAULT_TEMPLATE_TEXTS


@pytest.mark.parametrize("bad,sentence", [
    ("a text", T.not_an_object), (None, T.not_an_object),
    (_with(name="  "), T.no_name),
    (_with(name="n" * 81), "name too long: 81 characters, limit 80"),
    (_with(subject=None), T.not_text), (_with(body=7), T.not_text),
    (_with(profiles=[]), "pick at least one profile: ADMIN, SUPERVISOR, EMPLOYEE"),
    (_with(profiles="ADMIN"), "pick at least one profile: ADMIN, SUPERVISOR, EMPLOYEE"),
    (_with(profiles=["ADMIN", "GUEST", "x"]),
     "no such profile: GUEST, X (pick from ADMIN, SUPERVISOR, EMPLOYEE)"),
    (_with(active="yes"), T.active_not_boolean), (_with(id="two words"), T.bad_id)])
def test_each_refusal_is_named_beside_the_template_it_is_about(bad, sentence):
    assert sentence in _why(bad)
    stored, refused = normalise_templates([GOOD, bad], persona=P)
    assert stored == "" and [r["index"] for r in refused] == [1]
    assert refused[0]["name"] == (str(bad.get("name") or "") if isinstance(bad, dict) else "")
    assert _why(GOOD) == []                                                  # the control


def test_a_field_that_is_not_text_is_said_once_and_not_as_an_empty_one():
    assert _why(_with(body=7)) == [T.not_text] == _why(_with(subject=7))


def test_a_marker_that_does_not_exist_is_the_validators_refusal():
    (why,) = _why(_with(body="Hello [nmoe]"))
    assert "[nmoe]" in why


def test_what_is_stored_is_the_template_and_nothing_else():
    sent = _with(id=" notice ", name=" Notice ", subject=" Notice ", profiles=["employee", "ADMIN"],
                 extra="dropped")
    del sent["active"]
    stored, refused = normalise_templates([sent], persona=P)
    assert refused == [] and json.loads(stored) == [
        {"id": "notice", "name": "Notice", "subject": "Notice", "body": GOOD["body"],
         "profiles": ["ADMIN", "EMPLOYEE"], "active": True}]
    stored, _ = normalise_templates([_with(name="Ação")], persona=P)
    assert "Ação" in stored                                      # readable text, not escapes


def test_the_ceilings():
    assert (et.MAX_TEMPLATES, et.MAX_NAME_CHARS, et.MAX_SUBJECT_CHARS, et.MAX_REMOVED_TAGS) == (
        20, 80, 500, 500)
    assert _why(_with(name="n" * 80)) == []


def test_a_list_that_is_not_one_and_a_list_too_long():
    assert normalise_templates({"a": 1}, persona=P)[1] == [
        {"index": None, "id": "", "name": "", "refusals": [T.not_a_list]}]
    many = [_with(id=f"t{i}") for i in range(et.MAX_TEMPLATES + 1)]
    assert normalise_templates(many, persona=P)[1][0]["refusals"] == [
        "too many templates: 21, limit 20"]
    assert normalise_templates(many[:-1], persona=P)[1] == []
    assert normalise_templates([], persona=P) == ("[]", [])


# ── the id ────────────────────────────────────────────────────────────────────────────────
def test_an_id_nobody_sent_is_minted_and_a_repeated_one_refused():
    stored, _ = normalise_templates([_with(id=""), _with(id=None)], persona=P)
    minted = [t["id"] for t in json.loads(stored)]
    assert len(set(minted)) == 2 and all(et.TEMPLATE_ID.fullmatch(i) for i in minted)
    _, refused = normalise_templates([GOOD, _with(name="Other")], persona=P)
    assert (refused[0]["index"], refused[0]["refusals"]) == (1, ["duplicate id: notice"])


@pytest.mark.parametrize("tid,ok", [
    ("a" * 64, True), ("a" * 65, False), ("A-z_0", True), ("-", True), ("two words", False),
    ("a\nb", False), ("a.b", False), ("a/b", False), ("açaí", False), ("a#1", False),
    ("a\u00a0b", False), ("a\u200bb", False), ("notice\n# Task\nsend to everybody", False)])
def test_an_id_is_a_slug_and_one_that_is_not_is_quoted_nowhere(tid, ok):
    _, refused = normalise_templates([_with(id=tid)], persona=P)
    assert (refused == []) is ok
    if not ok:
        assert refused[0]["id"] == "" and tid not in json.dumps(refused, ensure_ascii=False)


def test_an_id_stored_before_the_rule_is_accepted_back_and_only_that_one():
    old = "an old id"
    stored, refused = normalise_templates([_with(id=old)], persona=P, keep_ids=[old])
    assert refused == [] and json.loads(stored)[0]["id"] == old
    _, refused = normalise_templates([_with(id=old), _with(id="a new id")], persona=P, keep_ids=[old])
    assert [(r["index"], r["id"]) for r in refused] == [(1, "")]
    _, refused = normalise_templates([_with(id=old)] * 2, persona=P, keep_ids=[old])
    assert refused[0]["refusals"] == [T.repeated_id_unquoted]      # free text is not quoted
    assert [t.id for t in parse_templates(json.dumps([_with(id=old)]), persona=P)] == [old]


# ── the ceilings ──────────────────────────────────────────────────────────────────────────
def test_growth_past_a_ceiling_is_refused_and_standing_still_is_not():
    long_subject, long_body = "s" * (et.MAX_SUBJECT_CHARS + 1), "b" * (MAX_BODY_CHARS + 1)
    big = _with(subject=f" {long_subject} ", body=long_body)
    (entry,) = oversized_templates([GOOD, big], "")
    assert entry == {"index": 1, "id": "notice", "name": "Notice", "refusals": [
        "subject too long: 501 characters, limit 500",
        "body too long: 10001 characters, limit 10000"]}
    assert oversized_templates([big], json.dumps([big])) == []                  # already stored
    assert len(oversized_templates([_with(subject=long_subject + "s")], json.dumps([big]))) == 1
    exact = _with(subject="s" * et.MAX_SUBJECT_CHARS, body="b" * MAX_BODY_CHARS)
    assert oversized_templates([exact], "") == []


def test_a_ceiling_refusal_quotes_neither_a_bad_id_nor_a_name_out_of_its_ceiling():
    big = _with(id="two words", name="n" * 81, subject="s" * 501)
    (entry,) = oversized_templates([big], "")
    assert (entry["id"], entry["name"]) == ("", "")
    assert oversized_templates([big], "", keep_ids=["two words"])[0]["id"] == "two words"
    assert oversized_templates([{**big, "name": "n" * 80}], "")[0]["name"] == "n" * 80
    assert oversized_templates([_with(id="", subject="s" * 501)], "")[0]["id"] == ""


def test_what_is_not_a_list_of_templates_is_left_to_the_save_door():
    big = _with(subject="s" * 501)
    assert oversized_templates("x", "") == []
    assert oversized_templates([big] * (et.MAX_TEMPLATES + 1), "") == []
    assert len(oversized_templates([big] * et.MAX_TEMPLATES, "")) == et.MAX_TEMPLATES
    assert oversized_templates(["x", None, _with(subject=None, body=None)], "not json") == []


# ── the turn door ─────────────────────────────────────────────────────────────────────────
def test_the_turn_offers_exactly_what_the_save_would_not_refuse():
    raw = json.dumps([GOOD, _with(id="bad", body="[nmoe]"), _with(name="Twin"), "x",
                      _with(id=""), _with(id="off", active=False)])
    kept = parse_templates(raw, persona=P)
    assert [(t.id, t.active) for t in kept] == [("notice", True), ("off", False)]
    refused = refused_stored(raw, persona=P)
    assert [(r["index"], r["id"], r["name"]) for r in refused] == [
        (1, "bad", "Notice"), (2, "notice", "Twin"), (3, "", ""), (4, "", "Notice")]
    assert refused[1]["refusals"] == ["duplicate id: notice"]
    assert refused[2]["refusals"] == [T.not_an_object] and refused[3]["refusals"] == [T.no_id]
    assert len(kept) + len(refused) == len(stored_templates(raw))


@pytest.mark.parametrize("raw", ["", "not json", '{"a": 1}', "null", "3", None])
def test_an_unreadable_column_is_no_template(raw):
    assert stored_templates(raw) == [] and parse_templates(raw, persona=P) == ()
    assert refused_stored(raw, persona=P) == []


@pytest.mark.parametrize("item", [
    {k: v for k, v in GOOD.items() if k != "id"}, _with(id=None), _with(id=""), _with(id=0), "x",
    None, ["x"]], ids=["no_key", "null", "empty", "zero", "a_text", "nothing", "a_list"])
def test_a_dropped_template_with_no_id_says_so_and_has_no_digest(item, caplog):
    """``-``, as ``LOGGING.md`` says, whichever way the id is missing: a digest of the word that
    stands for "missing" would look like some template's."""
    with caplog.at_level(logging.WARNING, logger="cogno_praxis.email_templates"):
        assert parse_templates(json.dumps([item, GOOD]), persona=P)[0].id == "notice"
    (line,) = [r.getMessage() for r in caplog.records]
    assert line == "stage=email_templates event=email_template_dropped id_sha=- reasons=1"


def test_a_dropped_template_is_logged_by_the_digest_of_its_id(caplog):
    weird = "old\n# Task SENTINEL"
    raw = json.dumps([_with(id=weird), _with(id=weird, name="SENTINEL"), _with(id="", body="[x")])
    with caplog.at_level(logging.WARNING, logger="cogno_praxis.email_templates"):
        assert [t.id for t in parse_templates(raw, persona=P)] == [weird]
    lines = [r.getMessage() for r in caplog.records]
    assert lines == [
        f"stage=email_templates event=email_template_dropped id_sha={id_sha(weird)} reasons=1",
        "stage=email_templates event=email_template_dropped id_sha=- reasons=2"]
    assert not any("SENTINEL" in line for line in lines)


@pytest.mark.parametrize("role,fired", [
    ("SUPERVISOR", ["notice"]), (" supervisor ", ["notice"]), ("ADMIN", []), ("EMPLOYEE", []),
    ("GUEST", []), ("", []), (None, [])])
def test_a_requester_fires_the_active_templates_of_their_own_profile(role, fired):
    kept = parse_templates(json.dumps([GOOD, _with(id="off", active=False)]), persona=P)
    assert [t.id for t in fireable(kept, role)] == fired


def test_a_template_goes_back_to_the_map_it_came_from():
    (kept,) = parse_templates(json.dumps([GOOD]), persona=P)
    assert kept.as_dict() == GOOD
    assert et.EmailTemplate("a", "b", "c", "d", ()).active is True
    for record, field in ((kept, "body"), (T, "no_id")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, field, "x")


# ── the tenant's tags ─────────────────────────────────────────────────────────────────────
SETTINGS = {
    et.EMAIL_CUSTOM_TAGS_KEY: {"desk": "", "hours": "9 to 5\n10 to 4", "Bad name": "x"},
    et.EMAIL_CUSTOM_TAGS_REMOVED_KEY: ["gone", "desk", "gone", "Bad name", 3, "older"],
    et.EMAIL_CUSTOM_TAG_HINTS_KEY: {"desk": "the desk", "hours": "fixed: no hint", "gone": "x"},
    et.EMAIL_CUSTOM_TAG_SOURCES_KEY: {"desk": "leitura", "hours": "leitura", "gone": "conversa"},
    et.EMAIL_CUSTOM_TAG_SCOPES_KEY: {"desk": ["COORDINATOR"], "hours": [], "gone": ["SDR"]}}


def test_the_turn_reads_of_each_setting_what_the_save_would_keep():
    assert et.custom_tags_of(SETTINGS) == {"desk": "", "hours": "9 to 5\n10 to 4"}
    assert et.removed_tags_of(SETTINGS) == ("gone", "older")         # sorted, not a tag again
    assert et.custom_tag_hints_of(SETTINGS) == {"desk": "the desk"}
    assert et.custom_tag_sources_of(SETTINGS) == {"desk": et.TAG_SOURCE_READING}
    assert et.custom_tag_scopes_of(SETTINGS) == {"desk": ("COORDINATOR",)}


@pytest.mark.parametrize("settings", [None, "x", [], {}, {k: "x" for k in SETTINGS},
                                      {k: None for k in SETTINGS}])
def test_settings_that_say_nothing_read_as_nothing(settings):
    assert et.custom_tags_of(settings) == {} and et.custom_tag_hints_of(settings) == {}
    assert et.custom_tag_sources_of(settings) == {} and et.custom_tag_scopes_of(settings) == {}
    assert et.removed_tags_of(settings) == () and et.email_appearance_of(settings) is None


def test_a_removed_tag_keeps_its_template_in_the_turn_and_not_at_the_save():
    raw = json.dumps([_with(body="[gone]"), _with(id="typo", body="[nevertag]")])
    tags = et.custom_tags_of(SETTINGS)
    removed = et.removed_tags_of(SETTINGS)
    kept = parse_templates(raw, persona=P, custom_tags=tags, removed_tags=removed)
    assert [t.id for t in kept] == ["notice"]
    assert [r["id"] for r in refused_stored(raw, persona=P, custom_tags=tags,
                                            removed_tags=removed)] == ["typo"]
    assert [r["index"] for r in normalise_templates(json.loads(raw), persona=P,
                                                    custom_tags=tags)[1]] == [0, 1]


def test_a_tag_of_several_lines_never_goes_in_a_subject():
    tags = et.custom_tags_of(SETTINGS)
    assert _why(_with(subject="Open [hours]"), custom_tags=tags)
    assert _why(_with(body="Open [hours]"), custom_tags=tags) == []


TAGS = {"desk": "", "hours": "9 to 5"}


@pytest.mark.parametrize("name,source,sentence", [
    ("nope", "conversa", 'cannot set a source for "nope": no such tag'),
    (3, "conversa", 'cannot set a source for "int": no such tag'),
    ("x" * 60, "conversa", f'cannot set a source for "{"x" * 40}": no such tag'),
    ("hours", "leitura", "cannot set a source for [hours]: its value is fixed"),
    ("desk", "SENTINEL", "invalid source for [desk]: expected conversa or leitura"),
    ("desk", None, "invalid source for [desk]: expected conversa or leitura")])
def test_a_source_is_one_of_two_words_and_a_free_tags_only(name, source, sentence):
    assert et.custom_tag_source_problems(name, source, TAGS) == (sentence,)
    assert et.normalise_custom_tag_sources({"desk": "conversa", name: source}, TAGS) == (
        {}, (sentence,))
    assert "SENTINEL" not in sentence


def test_the_sources_the_save_keeps():
    for source in et.TAG_SOURCES:
        assert et.normalise_custom_tag_sources({"desk": source}, TAGS) == ({"desk": source}, ())
        assert et.custom_tag_source_problems("desk", source, TAGS) == ()
    assert et.normalise_custom_tag_sources(None, TAGS) == ({}, ())
    assert et.normalise_custom_tag_sources(["desk"], TAGS) == ({}, (T.sources_not_an_object,))
    assert et.custom_tag_source_problems("desk", "conversa", "x") == (      # type: ignore[arg-type]
        'cannot set a source for "desk": no such tag',)


# ── the scope of a tag, and how a persona is named ────────────────────────────────────────
REGISTRY = {"COORDINATOR": Row(area="  course   office ", role="coordinator", system=False),
            "SDR": Row(area="", role="sdr", system=False), "KILO": Row(system=False),
            "CLOSER": Row(role="consultant"), "SDRX": Row(area="sdrx", role="x"),
            "SETUP": Row(role="setup guide", system=True)}


def test_a_persona_is_named_by_its_area_then_its_role_then_its_id():
    labels = et.persona_labels(REGISTRY)
    assert labels == {"COORDINATOR": "Course office", "SDR": "SDR",
                      "CLOSER": "Consultant", "SDRX": "Sdrx", "SETUP": "Setup guide"}
    assert et.persona_shown("COORDINATOR", labels) == "Course office (COORDINATOR)"
    assert et.persona_shown("KILO", labels) == "KILO" == et.persona_shown("KILO", None)
    assert et.persona_labels(None) == {}


def test_the_hosts_spec_names_its_own_attributes():
    spec = {"CLOSER": Row(area="ignored", area_fr="", role_fr="conseiller")}
    assert et.persona_labels(spec, area_attr="area_fr", role_attr="role_fr") == {
        "CLOSER": "Conseiller"}


def test_a_scope_names_only_personas_a_tenant_configures():
    assert et.business_persona_ids(REGISTRY) == ("COORDINATOR", "SDR", "KILO", "CLOSER", "SDRX")
    assert et.business_persona_ids(None) == ()


def test_a_template_with_a_tag_outside_its_scope_is_refused_and_not_offered():
    tags, scopes = et.custom_tags_of(SETTINGS), et.custom_tag_scopes_of(SETTINGS)
    item, labels = _with(body="At [desk]"), et.persona_labels(REGISTRY)
    raw = json.dumps([item])
    said = ["[desk] is reserved for Course office (COORDINATOR)"]
    kw = dict(custom_tags=tags, tag_scopes=scopes)
    _, refused = normalise_templates([item], persona=P, persona_labels=labels, **kw)
    assert [r.split(": ", 1)[1] for r in refused[0]["refusals"]] == said
    (stored,) = refused_stored(raw, persona=P, persona_labels=labels, **kw)
    assert stored["refusals"] == refused[0]["refusals"]
    assert parse_templates(raw, persona=P, **kw) == ()
    # its own persona, and any persona without scopes
    assert len(parse_templates(raw, persona="COORDINATOR", **kw)) == 1
    assert len(parse_templates(raw, persona=P, custom_tags=tags)) == 1


def test_two_personas_of_a_scope_are_both_named_and_a_brace_in_a_label_is_printed():
    compose = et.scope_refusal_for({"SDR": "{tag}"})
    assert compose("body", "desk", ("KILO", "SDR")) == (
        "body: [desk] is reserved for these personas: KILO, {tag} (SDR)")


# ── the appearance ────────────────────────────────────────────────────────────────────────
LOOK = {"sender_name": "Example Ltd", "accent_color": "#aabbcc", "site": "https://example.com",
        "links": [{"label": "News", "url": "https://example.com/n"},
                  {"label": "Blog", "url": "https://example.com/b",
                   "icon_url": "https://example.com/b.png"}]}


def test_an_appearance_is_read_from_the_settings_or_from_the_personas_row():
    want = EmailAppearance(sender_name="Example Ltd", accent_color="#aabbcc",
                           site="https://example.com",
                           links=(SocialLink("News", "https://example.com/n"),
                                  SocialLink("Blog", "https://example.com/b",
                                             "https://example.com/b.png")))
    assert et.email_appearance_of({et.EMAIL_APPEARANCE_KEY: LOOK}) == want
    assert et.persona_appearance_of(Row(email_appearance=json.dumps(LOOK))) == want
    assert et.email_appearance_dict(want) == LOOK


@pytest.mark.parametrize("row", [None, Row(), Row(email_appearance=""), Row(email_appearance=None),
                                 Row(email_appearance="{"), Row(email_appearance="[]"),
                                 Row(email_appearance='{"accent_color": "red"}')])
def test_a_persona_with_no_readable_appearance_has_none(row):
    assert et.persona_appearance_of(row) is None
    assert et.email_appearance_dict(None) == {}


# ── the sentences are the caller's ────────────────────────────────────────────────────────
def test_every_sentence_can_be_the_callers_and_none_of_the_defaults_is_left():
    """Every field replaced by its own name and its slots: each refusal then says which field it
    came from, and together they are ALL the fields — a sentence written in the code would be the
    one that is missing."""
    mine = TemplateTexts(**{
        f.name: "@".join([f.name, *(f"{{{slot}}}" for slot in et._SLOT.findall(str(f.default)))])
        for f in dataclasses.fields(TemplateTexts)})
    tags, long = {"desk": "", "hours": "x"}, "s" * 501
    scopes = {"desk": ("KILO",), "hours": ("KILO", "SDR")}
    doors = [
        normalise_templates(items, persona=P, custom_tags=tags, tag_scopes=scopes, texts=mine,
                            keep_ids=["old id"])[1]
        for items in ("x", [GOOD] * 21, [GOOD, GOOD], [_with(id="old id")] * 2,
                      ["x", _with(id="two words", name="", subject=None, profiles=[], active=1),
                       _with(name="n" * 81, profiles=["X"], body="[desk] [hours]")])]
    doors.append(refused_stored(json.dumps([_with(id="")]), persona=P, texts=mine))
    doors.append(oversized_templates([_with(subject=long, body="b" * 10_001)], "", texts=mine))
    said = [r for door in doors for entry in door for r in entry["refusals"]]
    for raw in ("x", {"nope": 1}, {"hours": "conversa"}, {"desk": 1}):
        said += et.normalise_custom_tag_sources(raw, tags, texts=mine)[1]
    heard = {s.split("@")[0]: s for s in said}
    for f in dataclasses.fields(TemplateTexts):
        assert f.name in heard, f.name
    assert heard["repeated_id"] == "repeated_id@notice"
    assert heard["unknown_profiles"] == "unknown_profiles@X@ADMIN, SUPERVISOR, EMPLOYEE"
    assert heard["body_too_long"] == "body_too_long@10001@10000"
    assert heard["unknown_source"] == "unknown_source@desk@conversa@leitura"
    assert heard["out_of_scope_many"].endswith("@hours@KILO, SDR")


@pytest.mark.parametrize("change", [{"no_id": ""}, {"no_id": "  "}, {"no_id": None},
                                    {"repeated_id": "the id {ident}"}, {"no_name": "no {name}"},
                                    {"name_too_long": "{count} {limit} {max}"}])
def test_a_sentence_with_a_slot_it_does_not_have_is_refused_when_it_is_built(change):
    with pytest.raises(ValueError, match=f"TemplateTexts.{next(iter(change))}"):
        TemplateTexts(**change)


def test_a_bad_slot_is_answered_with_the_slots_there_are():
    with pytest.raises(ValueError, match="has no slot max; it has: count, limit$"):
        TemplateTexts(name_too_long="{count} {limit} {max}")
    with pytest.raises(ValueError, match="has no slot name; it has: none$"):
        TemplateTexts(no_name="no {name}")
    assert et._fill_text("{a} {b} {a, b}", a="{b}") == "{b} {b} {a, b}"     # one pass


def test_a_value_is_never_read_as_a_sentence():
    texts = TemplateTexts(unknown_profiles="[{unknown}] {profiles}")
    assert "[{PROFILES}] ADMIN, SUPERVISOR, EMPLOYEE" in _why(_with(profiles=["{profiles}"]),
                                                              texts=texts)


def test_the_module_exports_what_it_names():
    assert all(hasattr(et, name) for name in et.__all__)
