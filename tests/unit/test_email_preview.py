"""``cogno_praxis.email_preview``: what the preview shows is drawn by the send's own render.

* the preview and a send with a table, of the same values, are the SAME bytes, because it is the
  same render; the preview always draws the HTML and the signature, which a send with no table
  does not have;
* every invented value and both placeholders are the caller's words;
* nothing a VALUE holds becomes markup, a second header line, or a marker: the document is parsed
  and its tags compared with those of a harmless value, and the subject is put in a real message.

Every template, name and address is invented.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from email import message_from_bytes
from email.message import EmailMessage
from html.parser import HTMLParser
from pathlib import Path

import pytest

from cogno_praxis import email_preview as ep
from cogno_praxis.email_fields import (EmailAppearance, EmailContext, SocialLink,
                                       fill_email_fields, render_email_forms, template_fields)
from cogno_praxis.email_preview import (DEFAULT_PREVIEW_TEXTS, PreviewTexts, free_tag_preview,
                                        preview_template)
from cogno_praxis.email_templates import TemplateTexts

ROOT = Path(__file__).resolve().parent.parent.parent
TODAY = date(2031, 3, 9)
LOOK = EmailAppearance(sender_name="Example Ltd", accent_color="#aabbcc", department="Front desk",
                       logo_url="https://example.com/logo.png", site="https://example.com",
                       links=(SocialLink("News", "https://example.com/n"),))
SUBJECT = "Notice from [empresa] — [mes]"
BODY = ("Hello [nome] ([email]),\n\nHours:\n• [hours]\n• [desk]\n\n[conteudo]\n\n"
        "[data], [assinatura], asked by [solicitante]")
TAGS = {"hours": "9 to 5, see https://example.com/hours", "desk": ""}


def _preview(subject: str = SUBJECT, body: str = BODY, **kw: object) -> "dict[str, object]":
    base: "dict[str, object]" = dict(persona="SECRETARY", tenant_name="Example Ltd",
                                     custom_tags=TAGS, appearance=LOOK, today=TODAY)
    base.update(kw)
    return preview_template(subject, body, **base)      # type: ignore[arg-type]


# ── the same render ───────────────────────────────────────────────────────────────────────
def _context(**kw: object) -> EmailContext:
    """The context the preview invents, written out."""
    T = DEFAULT_PREVIEW_TEXTS
    return EmailContext(recipient_name=T.recipient_name, recipient_email=T.recipient_email,
                       tenant_name="Example Ltd", month="2031-03", conteudo=T.request_text,
                       today=TODAY, persona_name=T.persona_name, requester_name=T.requester_name,
                       custom_tags=TAGS, **kw)      # type: ignore[arg-type]


def test_the_preview_is_the_bytes_the_send_composes_for_the_same_values():
    ctx = _context()
    values, missing = fill_email_fields(template_fields(SUBJECT, BODY), ctx)
    assert [m.field for m in missing] == ["desk"]                    # the free tag, and only it
    values["desk"] = free_tag_preview("desk")
    subject, text, html = render_email_forms(SUBJECT, BODY, values, ctx, appearance=LOOK,
                                             force_html=True)
    assert _preview() == {"subject": subject, "text": text, "html": html, "placeholders": ["desk"]}


def test_the_preview_always_has_the_html_and_the_signature_and_a_send_only_with_a_table():
    """The one thing that differs beside the context, and the module says so."""
    records = [{"day": "Monday", "hour": "9"}]
    for free, table in (("by the door", False), (records, True)):
        ctx = _context(free_tag_values={"desk": free})
        values, missing = fill_email_fields(template_fields(SUBJECT, BODY), ctx)
        assert not missing
        _, text, html = render_email_forms(SUBJECT, BODY, values, ctx, appearance=LOOK)
        assert (bool(html), "Front desk" in text) == (table, table)
    got = _preview()
    assert got["html"] and "Front desk" in got["html"] and "Front desk" in got["text"]
    for document in (ep.__doc__, (ROOT / "docs" / "EMAIL_TEMPLATES.md").read_text("utf-8")):
        said = " ".join((document or "").replace("*", "").split())
        assert "draws them only when its body carries a table" in said


def test_what_the_text_says_word_for_word():
    got = _preview()
    assert got["subject"] == "Notice from Example Ltd — março/2031"
    assert got["text"].startswith(
        "Hello Sample Recipient (sample@example.com),\n\nHours:\n"
        "• 9 to 5, see https://example.com/hours\n"
        "• (desk is set at sending time)\n\n"
        "Sample wording, not a real message.\n\n"
        "9 de março de 2031, Sample Sender, asked by Sample Colleague\n\n")
    assert got["html"].startswith("<!DOCTYPE html>") and got["html"].endswith("</html>\n")


def test_a_company_with_no_name_is_the_example_and_a_text_nobody_asks_for_is_not_invented():
    got = _preview("From [empresa]", "Nothing to add.", tenant_name="", appearance=None)
    assert got["subject"] == "From Sample Company" and got["placeholders"] == []
    assert got["text"] == "Nothing to add."


def test_every_word_shown_can_be_the_callers():
    mine = PreviewTexts(**{f.name: f"@{f.name}@" + ("{name}" if "{name}" in str(f.default) else "")
                           for f in dataclasses.fields(PreviewTexts)})
    got = _preview("[empresa]", BODY + "[bell]", tenant_name="", texts=mine,
                   custom_tags={**TAGS, "bell": "ding\x07"})
    shown = f"{got['subject']}{got['text']}"
    for f in dataclasses.fields(PreviewTexts):
        assert f"@{f.name}@" in shown, f.name
    assert "@free_tag@desk" in shown and "@unfilled@bell" in shown and "Sample" not in shown
    assert free_tag_preview("desk", mine) == "@free_tag@desk"
    with pytest.raises(ValueError, match="PreviewTexts.free_tag"):
        PreviewTexts(free_tag="({tag})")
    with pytest.raises(dataclasses.FrozenInstanceError):
        mine.free_tag = "x"          # type: ignore[misc]


def test_a_marker_the_example_cannot_fill_is_shown_by_its_name():
    """A tag whose stored value the save would refuse today (a control character) is a marker with
    no value: the send asks for it, and the preview shows its name."""
    got = _preview("Hi", "[bell] and [desk]", custom_tags={"bell": "ding\x07", "desk": ""})
    assert got["placeholders"] == ["bell", "desk"]
    assert "(no value for bell) and (desk is set" in got["text"]


# ── the refusals are the save's ───────────────────────────────────────────────────────────
def test_a_template_the_save_refuses_has_refusals_and_no_preview():
    got = _preview(body="Hello [nmoe]")
    assert set(got) == {"refusals"} and "[nmoe]" in got["refusals"][0]
    scoped = dict(tag_scopes={"desk": ("COORDINATOR",)},
                  persona_labels={"COORDINATOR": "Course office"},
                  template_texts=TemplateTexts(out_of_scope_one="{tag}>{personas}"))
    assert _preview(body="At [desk]", **scoped) == {
        "refusals": ["desk>Course office (COORDINATOR)"]}
    assert _preview(body="At [desk]", persona="COORDINATOR", **scoped)["placeholders"] == ["desk"]


# ── a value is a value: no markup, no second header, no marker ────────────────────────────
class _Skeleton(HTMLParser):
    """The document without its text: every tag, attribute, comment and declaration, in order."""

    def __init__(self, document: str) -> None:
        super().__init__(convert_charrefs=True)
        self.seen: "list[tuple[object, ...]]" = []
        self.words: "list[str]" = []
        self.feed(document)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.seen.append(("open", tag, tuple(attrs)))

    def handle_endtag(self, tag):
        self.seen.append(("close", tag))

    def handle_comment(self, data):
        self.seen.append(("comment", data))

    def handle_decl(self, decl):
        self.seen.append(("decl", decl))

    def handle_pi(self, data):
        self.seen.append(("pi", data))

    def handle_data(self, data):
        self.words.append(data)


MARKUP = ["<script>alert(1)</script>", '"><img src=x onerror=alert(1)>', "</p></div></body>",
          "<!-- ", "<a href='javascript:alert(1)'>x</a>", "&lt;b&gt;", "&#60;b&#62;",
          "'\" onmouseover=\"alert(1)", "]]>", "<?php x ?>", "<style>*{display:none}</style>"]


def _with_value(field: str, value: str) -> "dict[str, object]":
    """The preview of a template that cites ``field`` in its subject and its body, with ``value``."""
    subject, body = f"About [{field}]", f"Line [{field}] ends.\n\n[{field}]\n\n• [{field}]"
    if field == "conteudo":
        subject, body = "About it", "Line [conteudo] ends."
    if field in ("hours", "desk"):
        tags = {field: value} if field == "hours" else {field: ""}
        texts = PreviewTexts(free_tag=value) if field == "desk" else DEFAULT_PREVIEW_TEXTS
        return _preview(subject, body, custom_tags=tags, texts=texts)
    if field == "empresa":
        return _preview(subject, body, tenant_name=value)
    name = {"nome": "recipient_name", "email": "recipient_email", "assinatura": "persona_name",
            "solicitante": "requester_name", "conteudo": "request_text"}[field]
    return _preview(subject, body, texts=PreviewTexts(**{name: value}))


FIELDS = ["nome", "email", "empresa", "assinatura", "solicitante", "conteudo", "hours", "desk"]


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("value", MARKUP)
def test_markup_in_a_value_is_text_in_the_document(field, value):
    plain, hostile = _with_value(field, "harmless"), _with_value(field, value)
    want, got = _Skeleton(plain["html"]), _Skeleton(hostile["html"])
    assert got.seen == want.seen                         # the same tags, the same attributes
    assert value.strip() in "".join(got.words)           # …and the reader sees what was written
    assert value.strip() in hostile["text"]              # the text part carries it untouched


@pytest.mark.parametrize("value", MARKUP)
def test_markup_in_the_template_itself_is_text_too(value):
    want, got = (_Skeleton(_preview("S", f"Line {v} ends.")["html"]) for v in ("plain", value))
    assert got.seen == want.seen and value in "".join(got.words)


@pytest.mark.parametrize("line_break", ["\n", "\r", "\r\n"])
@pytest.mark.parametrize("field", ["nome", "email", "empresa", "assinatura", "solicitante"])
def test_a_value_with_a_line_break_never_reaches_a_subject(field, line_break):
    forged = f"x{line_break}Bcc: other@example.com"
    with pytest.raises(ValueError, match="more than one line"):
        _with_value(field, forged)
    # a tag of the company is refused before the render, and a free text never goes in a subject
    assert "refusals" in _with_value("hours", forged)
    assert "refusals" in _preview("About [conteudo]", "x")


@pytest.mark.parametrize("line_break", ["\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e",
                                        "\x85", "\u2028", "\u2029"])
def test_a_forged_header_never_becomes_one(line_break):
    """What a mail program would read. Either the render refuses the subject, or the message does,
    or it goes out as ONE Subject: no path writes a Bcc."""
    try:
        subject = _with_value("empresa", f"x{line_break}Bcc: other@example.com")["subject"]
        message = EmailMessage()
        message["Subject"] = subject
    except ValueError:
        return
    message["To"] = "recipient@example.com"
    message.set_content("body")
    read = message_from_bytes(message.as_bytes())
    assert read["Bcc"] is None and read.get_all("To") == ["recipient@example.com"]
    assert len(read.get_all("Subject")) == 1


def test_a_marker_typed_in_a_value_stays_those_characters():
    got = _preview("[empresa]", "[empresa] and [hours]", tenant_name="[hours] [nome]")
    assert got["subject"] == "[hours] [nome]"
    assert got["text"].startswith("[hours] [nome] and 9 to 5")


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "HTTPS//x"])
def test_only_a_web_address_of_the_company_is_a_link(url):
    links = [a for a in _Skeleton(_preview("S", "[hours]", custom_tags={"hours": url},
                                           appearance=None)["html"]).seen if a[:2] == ("open", "a")]
    assert links == []
    ok = _Skeleton(_preview("S", "[hours]", appearance=None)["html"]).seen     # the control
    assert ("open", "a", (("href", "https://example.com/hours"),)) in ok


def test_the_module_exports_what_it_names():
    assert all(hasattr(ep, name) for name in ep.__all__)
