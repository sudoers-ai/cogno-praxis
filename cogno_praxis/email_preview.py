"""The PREVIEW of an e-mail template — the SAME render the send uses, over an invented context.

While writing a template, an admin wants to see how the e-mail will look: the text, the tenant's
appearance, the signature. A preview drawn by a second renderer would be a mirror that can drift —
it would show one thing and the send another. So there is none: :func:`preview_template` runs
:func:`cogno_praxis.email_fields.render_email_forms`, the function a send runs, over a context
whose values are INVENTED and say so. The render, the escaping and the appearance are the send's.

**Beside the context, one thing differs: the preview ALWAYS draws the HTML document and the
signature.** A send draws them only when its body carries a table (a free tag whose value is a
list of records); any other goes out as the text alone, with no signature block. The preview
cannot know which it will be, because a free tag has its value only at the send.

**The words are the caller's.** Every invented value and both placeholders are
:class:`PreviewTexts`, with neutral English defaults.

A FREE company tag has no value until the send, so the preview shows a placeholder that names the
tag and never invents a value or a row: a table shown here would be a shape the real e-mail may not
have. A marker the example cannot fill (a tag whose stored value is refused today) is shown as its
own name. Both are listed in ``placeholders``. A template the save would refuse is answered with the save's
refusals and no preview.

Pure: no I/O, no clock of its own (``today`` is the caller's), nothing logged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional

from cogno_praxis.email_fields import (EmailAppearance, EmailContext, fill_email_fields, free_tags,
                                       render_email_forms, template_fields, validate_template)
from cogno_praxis.email_templates import (DEFAULT_TEMPLATE_TEXTS, TemplateTexts,
                                          _check_text_slots, _fill_text, scope_refusal_for)

__all__ = ["DEFAULT_PREVIEW_TEXTS", "PreviewTexts", "free_tag_preview", "preview_template"]


@dataclass(frozen=True)
class PreviewTexts:
    """What the preview shows where the send has a real value. Each invented value should say it is
    one, so nobody takes the example for a recipient or a figure. ``free_tag`` stands for a tag the
    send fills and ``unfilled`` for a marker with no value; each names the tag with ``{name}`` and
    has no other slot (``ValueError`` when the object is built)."""

    recipient_name: str = "Sample Recipient"
    recipient_email: str = "sample@example.com"
    tenant_name: str = "Sample Company"
    persona_name: str = "Sample Sender"
    requester_name: str = "Sample Colleague"
    request_text: str = "Sample wording, not a real message."
    free_tag: str = "({name} is set at sending time)"
    unfilled: str = "(no value for {name})"

    def __post_init__(self) -> None:
        _check_text_slots(self)


#: The words of a caller that passes none.
DEFAULT_PREVIEW_TEXTS = PreviewTexts()


def free_tag_preview(name: str, texts: PreviewTexts = DEFAULT_PREVIEW_TEXTS) -> str:
    """What the preview shows for a FREE company tag — a placeholder that names the tag, never a
    value somebody might take for real."""
    return _fill_text(texts.free_tag, name=name)


def _example_context(today: date, *, tenant_name: str, conteudo: str,
                     custom_tags: "Mapping[str, str]", tag_scopes: "Optional[Mapping[str, Any]]",
                     texts: PreviewTexts) -> EmailContext:
    """An invented context: no person's data is read for a preview, and a free tag's value is the
    send's."""
    return EmailContext(
        recipient_name=texts.recipient_name, recipient_email=texts.recipient_email,
        tenant_name=tenant_name or texts.tenant_name, month=f"{today.year:04d}-{today.month:02d}",
        conteudo=conteudo, today=today, persona_name=texts.persona_name,
        requester_name=texts.requester_name, custom_tags=dict(custom_tags),
        custom_tag_scopes=dict(tag_scopes or {}))


def preview_template(subject: str, body: str, *, persona: "Optional[str]", tenant_name: str,
                     custom_tags: "Mapping[str, str]", appearance: "Optional[EmailAppearance]",
                     today: date, tag_scopes: "Optional[Mapping[str, Any]]" = None,
                     persona_labels: "Optional[Mapping[str, str]]" = None,
                     texts: PreviewTexts = DEFAULT_PREVIEW_TEXTS,
                     template_texts: TemplateTexts = DEFAULT_TEMPLATE_TEXTS) -> "dict[str, Any]":
    """``{"subject", "text", "html", "placeholders"}`` — the e-mail as a send with a table would
    compose it, over the invented context — or ``{"refusals": [...]}`` when the template's save would refuse
    it, in the same sentences (``template_texts``, ``persona_labels``).

    ``html`` is ALWAYS the document (``force_html``, which a send never sets): the tenant's
    appearance, its rich text and its signature, with a free tag as :func:`free_tag_preview`; and
    ``text`` ends with the signature, as the text beside an HTML form does. A send with no table
    has neither.
    ``tag_scopes``: a tag outside ``persona``'s scope is refused as the save refuses it.

    Raises ``ValueError`` when the rendered subject would span lines — a ``tenant_name`` with a
    line break, cited in the subject: a subject is one header line, here as in a send."""
    refusals = validate_template(
        subject, body, persona=persona, custom_tags=custom_tags, tag_scopes=dict(tag_scopes or {}),
        scope_refusal=scope_refusal_for(persona_labels, texts=template_texts))
    if refusals:
        return {"refusals": list(refusals)}
    fields = template_fields(subject, body)
    conteudo = texts.request_text if "conteudo" in fields else ""
    ctx = _example_context(today, tenant_name=tenant_name, conteudo=conteudo,
                           custom_tags=custom_tags, tag_scopes=tag_scopes, texts=texts)
    values, missing = fill_email_fields(fields, ctx, persona=persona)
    placeholders = sorted({m.field for m in missing if m.field in fields})
    free = set(free_tags(custom_tags))
    for name in placeholders:
        values[name] = (free_tag_preview(name, texts) if name in free
                        else _fill_text(texts.unfilled, name=name))
    out_subject, text, html = render_email_forms(subject, body, values, ctx,
                                                 appearance=appearance, force_html=True)
    return {"subject": out_subject, "text": text, "html": html, "placeholders": placeholders}
