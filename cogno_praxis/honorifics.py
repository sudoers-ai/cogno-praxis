"""The ONE table of honorifics: words that address a person and are no part of the name.

Three readers of a person's name kept a list each, and the copies drifted apart. They now read
this table — but each reader strips EXACTLY the subset it stripped before (12/11): consolidating
is not widening. A word joins a reader's subset only in a change of its own, with the real form
that asks for it and a collision twin in Portuguese («seu» is also the possessive). The host
imports these instead of keeping copies.

Tokens are compared FOLDED (lower case, no accents) with a trailing dot removed, so «Prof.»,
«prof» and «PROF» are one word; the two entries that end in a dot need it. This module answers whether ONE token is a title for a given
reader, never what is left of a name.
"""

from __future__ import annotations

#: Titles of a NAME in a schedule QUERY, dropped from its front (the coordinator's
#: ``_drop_leading_title``; the host's ``google_workspace`` name words mirror it).
QUERY_NAME_TITLES: frozenset[str] = frozenset({
    "prof", "profa", "professor", "professora", "dr", "dra", "doutor", "doutora", "mestre",
    "sr", "sra",
    # What a professors column writes before a name besides those: «Prof.ª» folds to «prof.a».
    "prof.a", "prof.o", "dr.a", "dr.o", "sr.a", "mestra", "msc", "m.sc", "phd", "ph.d", "esp",
    "me.", "ma.",               # a title only with its dot: «Ma» is a name, and «me» a word
})

#: Titles dropped from BOTH sides of the agenda host match (the scheduler's ``_host_tokens``).
HOST_NAME_TITLES: frozenset[str] = frozenset({"dr", "dra", "sr", "sra", "prof", "profa"})

#: Titles dropped from the agenda host match's ONE-KEY form (the scheduler's ``_norm_host``), where a
#: name is compared whole. «prof» is not here: «Prof. X» and «Dr. X» are two keys, as they were.
HOST_KEY_TITLES: frozenset[str] = frozenset({"dr", "dra", "sr", "sra"})

#: Forms of address the host's persona ROUTING skips (``cogno_host.assembler``). No praxis reader
#: strips these from a name.
ROUTING_ADDRESS: frozenset[str] = frozenset({
    "senhor", "senhora", "sr", "sra", "srta", "dona", "seu", "dr", "dra", "doutor", "doutora",
    "prof", "professor", "professora", "mr", "mrs", "ms", "miss", "sir", "don", "senor", "senora",
})

#: Every word some reader treats as a title — the whole table, for documentation and drift tests.
HONORIFICS: frozenset[str] = QUERY_NAME_TITLES | HOST_NAME_TITLES | ROUTING_ADDRESS


#: What a title SAYS, and the mark of its gender. «Prof.» and «Professora» say one thing; «Prof.» and
#: «Dra.» two, and two names that differ by that may be two people.
_KINDS: "dict[str, tuple[str, str]]" = {
    "prof": ("professor", "m"), "professor": ("professor", "m"),
    "profa": ("professor", "f"), "professora": ("professor", "f"),
    "dr": ("doctor", "m"), "doutor": ("doctor", "m"),
    "dra": ("doctor", "f"), "doutora": ("doctor", "f"),
    "mestre": ("master", "m"), "sr": ("courtesy", "m"), "sra": ("courtesy", "f"),
    "prof.o": ("professor", "m"), "prof.a": ("professor", "f"),
    "dr.o": ("doctor", "m"), "dr.a": ("doctor", "f"), "phd": ("doctor", ""), "ph.d": ("doctor", ""),
    "me.": ("master", "m"), "mestra": ("master", "f"), "ma.": ("master", "f"),
    "msc": ("master", ""), "m.sc": ("master", ""), "esp": ("specialist", ""),
    "sr.a": ("courtesy", "f"),
}


def _bare(token: str) -> str:
    return str(token or "").strip().strip(".")


def is_query_name_title(token: str) -> bool:
    """Is ``token`` (already folded) a title the schedule QUERY drops from a name's front?"""
    return _bare(token) in QUERY_NAME_TITLES or str(token or "").strip() in QUERY_NAME_TITLES


def title_kind(token: str) -> "tuple[str, str]":
    """``(what the title says, "m" / "f" / "")`` for a ``token`` :func:`is_query_name_title` takes, and
    ``("", "")`` for any other word. The gender separates two names WRITTEN down («Prof. X» beside
    «Profa. X»); between a name asked and one written it says nothing, because a request translated
    into English arrives masculine («Professor X» for «a professora X»)."""
    return _KINDS.get(_bare(token)) or _KINDS.get(str(token or "").strip()) or ("", "")


def is_host_name_title(token: str) -> bool:
    """Is ``token`` (already folded) a title the agenda HOST match drops from both sides?"""
    return _bare(token) in HOST_NAME_TITLES


def is_host_key_title(token: str) -> bool:
    """Is ``token`` (already folded) a title the agenda HOST match drops from a name's one key?"""
    return _bare(token) in HOST_KEY_TITLES
