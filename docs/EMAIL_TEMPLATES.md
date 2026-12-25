# Stored e-mail templates and their preview

`cogno_praxis.email_fields` is the closed list of markers, the fill and the render (README,
"Templated e-mail fields"). Two modules sit on it:

- `cogno_praxis.email_templates` decides which templates are STORED, and which of the stored ones
  exist;
- `cogno_praxis.email_preview` shows what a template will look like.

Both are pure: no store, no network, no model. **No template ships here.** Every template is data
the host passes, and every sentence these modules say is a field the host can replace.

## Two doors, one set of checks

A persona's templates are one JSON list in a text column:
`[{"id", "name", "subject", "body", "profiles", "active"}, …]`.

| Function | Who calls it | What it does with a template that breaks a rule |
|---|---|---|
| `oversized_templates(items, stored_raw)` | the save, first | answers the ones over a ceiling, before anything is validated |
| `normalise_templates(items, persona=…)` | the save | refuses it by name; nothing is stored on any refusal |
| `parse_templates(raw, persona=…)` | the turn | drops it, with one log line (a digest and a count) |
| `refused_stored(raw, persona=…)` | the listing an admin reads | says which stored ones the turn drops, and why |

The last three run the same checks, so the turn never offers a template the save would refuse
and the admin always reads why one is not offered. Nothing here deletes a stored template: fixing
or removing it is the tenant's act.

`persona` has no default. A door that forgot whose template it reads would answer another persona's
rules, and nothing would say so.

| Rule | Value |
|---|---|
| Templates per persona | `MAX_TEMPLATES` (20) |
| Name, subject, body | `MAX_NAME_CHARS` (80), `MAX_SUBJECT_CHARS` (500), `email_fields.MAX_BODY_CHARS` (10,000) |
| `id` | a slug, `TEMPLATE_ID`. One stored before the rule is accepted back (`keep_ids`); a new one out of form is refused and quoted nowhere, neither in the refusal nor in a log line |
| `profiles` | `ADMIN`, `SUPERVISOR`, `EMPLOYEE`, stored in that order. `fireable(templates, role)` answers the active ones of one role; `SUPERVISOR` is not `ADMIN`, and `GUEST` fires nothing |

A ceiling refuses GROWTH: a subject or a body equal to the one stored under the same id is not
measured, because a form re-sends every template when one is edited.

## The tenant's settings

The tenant's own tags live in a mapping the host keeps. Each key is spelled once, here:

| Key | Holds | Read by |
|---|---|---|
| `EMAIL_CUSTOM_TAGS_KEY` | `{name: value}`; an empty value is a FREE tag | `custom_tags_of` |
| `EMAIL_CUSTOM_TAGS_REMOVED_KEY` | the names the tenant removed | `removed_tags_of` |
| `EMAIL_CUSTOM_TAG_HINTS_KEY` | `{name: hint}`, free tags only | `custom_tag_hints_of` |
| `EMAIL_CUSTOM_TAG_SOURCES_KEY` | `{name: source}`, free tags only | `custom_tag_sources_of` |
| `EMAIL_CUSTOM_TAG_SCOPES_KEY` | `{name: [persona id, …]}` | `custom_tag_scopes_of` |
| `EMAIL_APPEARANCE_KEY` | one appearance for every persona | `email_appearance_of` |

Each reader is tolerant: it never raises, and it keeps what the save would keep. A host with one
appearance per persona reads `persona_appearance_of(row)` instead, from the row's
`email_appearance` column.

A template that cites a REMOVED tag still exists in a turn, and its send asks for the value. A name
nobody ever declared is a typo: refused at the save, dropped in the turn. That is what
`removed_tags=` tells apart.

A source is one of two stored words. `conversa` (`TAG_SOURCE_CONVERSATION`, the default): the
requester says the value. `leitura` (`TAG_SOURCE_READING`): the persona reads it with its tools and
the requester is never asked. The words are data, like the markers, and are not translated.

## The sentences

`TemplateTexts` holds every refusal of `email_templates`; `PreviewTexts` every invented value of the
preview. The defaults are neutral English. A host passes its own as `texts=`
(`preview_template` takes both: `texts=` and `template_texts=`).

A field may use the `{slots}` its default uses and no other: a typo raises `ValueError` when the
object is built, not in a sentence somebody reads. A value is filled in ONE pass, so a brace in a
name or a label is printed and never read. The sentences about a MARKER are
`email_fields.validate_template`'s.

`persona_labels(registry, area_attr=…, role_attr=…)` is how a refusal names a persona: the area,
else the role, beside the id. The two attributes are named by the host, whose words they are.

## The preview

`preview_template(subject, body, …)` answers `{"subject", "text", "html", "placeholders"}`, or
`{"refusals"}` in the save's own sentences. It runs `email_fields.render_email_forms`, the function a
send runs, so the render, the escaping and the appearance cannot drift. Two things are the
preview's own:

- **the context is invented.** A FREE tag is shown as a placeholder that names it, never as an
  invented value or an invented table;
- **the HTML and the signature are always drawn.** A send draws them only when its body carries a
  table (a free tag whose value is a list of records). A send with no table goes out as text alone,
  with no signature block.

## What a value can never do

Pinned in `tests/unit/test_email_preview.py`, over every marker:

- **Become markup.** Every value and the template's own text are escaped. The test parses the
  document and compares its tags and attributes with those of a harmless value.
- **Open a second header line.** A subject that would span lines raises `ValueError` in the render,
  for a send and for a preview. A multi-line tag in a subject is refused at the save.
- **Be read as a marker.** The render is one pass: `[nome]` typed inside a value stays those six
  characters.
- **Become a link**, unless it is an `http(s)` address in a FIXED tag, which is the company's own
  text.
