"""What part of a name may be repeated in a public room. Pure.

A league welcomes a newcomer by name in a room other people read, and the name comes from text
the newcomer wrote. These functions judge the FORM of a name, never its content:

* :func:`public_name` returns a display name when it is a plain run of letters, or ``""``.
* :func:`name_from_phrase` takes the name out of the one fixed sentence the sign-up page writes,
  and out of nothing else.

``""`` always means "no name to show": the caller welcomes the person unnamed.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["MAX_PUBLIC_NAME", "name_from_phrase", "public_name"]

#: The most characters a name may have to be repeated in a public room.
MAX_PUBLIC_NAME = 40

# One or more letter-runs (any script), each with an optional trailing dot (initials, "J."),
# joined by a single space, apostrophe or hyphen ("J. Silva", "Ana-Maria D'Ávila"). A digit, an
# underscore, a slash, a dot between letters ("example.test"), an "@" or any other punctuation
# fails the whole name, so a link, a domain or a handle is never repeated as a "name".
_NAME_FORM_RE = re.compile(r"[^\W\d_]+\.?(?:[ '\-][^\W\d_]+\.?)*$")

# The sentence the sign-up page writes: "Sou <name> e entrei na Liga ..." ("I am <name> and I
# joined the league"). Portuguese domain data: it must match the page's own wording, so it is not
# translated. Only this shape yields a name; a bare word or any other sentence does not. It is
# read in two halves to stay linear on a hostile text: if no tail follows the FIRST "Sou", none
# follows a later one, so retrying from each would only cost time.
_PHRASE_HEAD_RE = re.compile(r"\bSou\s+", re.IGNORECASE)
_PHRASE_REST_RE = re.compile(r"(?P<name>.+?)\s+e\s+entrei\s+na\s+liga\b", re.IGNORECASE)


def public_name(name: object) -> str:
    """A display name in the form that is safe to repeat in a public room, or ``""``.

    The name is NFKC-normalised first, so a compatibility form (a fullwidth ``＠``) cannot carry a
    lookalike past the check, and then trimmed. It is refused when it is longer than
    :data:`MAX_PUBLIC_NAME`, when it holds a format or control code point (Unicode ``Cf``/``Cc``:
    a zero-width joiner, a right-to-left override), or when it is not a plain run of letters. A
    value that is not a string is ``""``."""
    if not isinstance(name, str):
        return ""
    clean = unicodedata.normalize("NFKC", name).strip()
    if not clean or len(clean) > MAX_PUBLIC_NAME:
        return ""
    if any(unicodedata.category(ch) in ("Cf", "Cc") for ch in clean):
        return ""
    if _NAME_FORM_RE.match(clean) is None:
        return ""
    return clean


def name_from_phrase(text: object) -> str:
    """The name inside the sign-up page's fixed sentence, or ``""``.

    The sentence may sit anywhere in ``text``, in any case and with extra spaces or line breaks.
    The name it holds must then pass :func:`public_name`. Without the sentence, or with a name
    that fails the form, the answer is ``""``: free text is never read as a name."""
    if not isinstance(text, str):
        return ""
    flat = " ".join(text.split())
    head = _PHRASE_HEAD_RE.search(flat)
    match = _PHRASE_REST_RE.match(flat, head.end()) if head else None
    return public_name(match.group("name")) if match else ""
