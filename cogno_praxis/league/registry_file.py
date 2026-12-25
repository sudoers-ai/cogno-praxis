"""The public file of the league's registry: who is listed, as the bytes a website reads.

:mod:`cogno_praxis.league.registry` decides who may be listed, hides a sponsor who is not, and seals a
hero. This module writes what it answers in the format of the file, which other programs already read: the
names of its fields, their order, the indent, the letters written as they are and the last line break do
not change. The names of the titles and the two words of ``status`` are the application's::

    data = build_registry_file(rows, key=key, day=today, titles=names,
                               status_words={"hero": "member", "student": "guest"})

* Nothing is published without a company's own yes: :func:`registry_enabled` takes only a boolean.
* The day of a certificate is only sealed. It is not in the file, and neither is anybody who is not listed.
* The key comes from the application and is used here and nowhere else. Without one there is no file.

Whoever asks if a member counts as a hero reads the chain with :func:`read_chain_verdict` and the title
with :func:`effective_title`, so that the file, a check of a code and a room answer alike.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import hero_code
from cogno_praxis.league.ports import Events
from cogno_praxis.league.promotion import MAX_TITLE
from cogno_praxis.league.registry import (
    STATUS_HERO,
    STATUS_STUDENT,
    HeroRecord,
    RegistryEntry,
    listing_allowed,
    registry_entries,
)
from cogno_praxis.league.sponsor import MAX_SPONSOR_HOPS, ChainVerdict, chain_verdict
from cogno_praxis.league.stores import MembersStore

__all__ = [
    "FILE_VERSION", "RegistryRow",
    "effective_title", "read_chain_verdict", "registry_enabled", "registry_summary", "build_registry_file",
]

#: The version of the format, which the file says of itself.
FILE_VERSION = 1


@dataclass(frozen=True)
class RegistryRow:
    """One member, as the application read them. The name and the login are out of the ``repr``.

    * ``active``, ``public`` and ``age_band`` decide if the member is listed at all;
    * ``is_hero`` decides how, and the APPLICATION says it, from the chain and the title;
    * ``chain_valid`` is a chain that reaches the root, confirmed all the way. A member who has one and is
      not a hero waits for a title, and not for a sponsor;
    * ``certificate_day`` is only sealed, and ``since`` is the day that is published."""

    hero: int
    active: bool
    public: bool
    age_band: int
    title: int
    certificate_day: date
    since: date
    sponsor: "Optional[int]" = None
    sponsor_confirmed: bool = False
    is_hero: bool = False
    chain_valid: bool = False
    public_name: "Optional[str]" = field(default=None, repr=False)
    github: "Optional[str]" = field(default=None, repr=False)


def effective_title(hero: int, title: int, *, root: "Optional[int]" = None) -> int:
    """The title a member has for the chain, the file and its summary. The root of the chain has the
    highest one by rule, whatever is stored for it."""
    return MAX_TITLE if hero == root else title


async def read_chain_verdict(store: MembersStore, scope: str, hero: int, *, root: "Optional[int]",
                             max_hops: "Optional[int]" = None,
                             events: "Optional[Events]" = None) -> "Optional[ChainVerdict]":
    """Read the chain of sponsors above ``hero`` and judge it, for every place that asks who is a hero.

    ``None`` is a chain that could not be read. It is not valid, and
    :func:`~cogno_praxis.league.sponsor.hero_allowed` refuses it. The hook hears ``chain_unreadable``."""
    try:
        links = await store.chain(scope, hero, MAX_SPONSOR_HOPS if max_hops is None else max_hops)
        return chain_verdict(hero, links, root)
    except Exception as exc:  # noqa: BLE001 - a store that is down makes nobody a hero
        if events is not None:
            events("chain_unreadable", {"scope": scope, "error": type(exc).__name__})
        return None


def registry_enabled(data: object) -> bool:
    """Whether the company said yes to a public registry: ``registry.enabled`` is the boolean, and nothing
    else is a yes."""
    block = data.get("registry") if isinstance(data, Mapping) else None
    return isinstance(block, Mapping) and block.get("enabled") is True


def registry_summary(rows: "Iterable[RegistryRow]") -> "dict[str, int]":
    """How many members are ``listed``, and how many of those are ``waiting`` for a sponsor to confirm.
    Counts, and never a name or a code."""
    listed = [r for r in rows if listing_allowed(r.active, r.public, r.age_band)]
    return {"listed": len(listed), "waiting": sum(not r.is_hero and not r.chain_valid for r in listed)}


def build_registry_file(rows: "Iterable[RegistryRow]", *, key: bytes, day: date, titles: "Sequence[str]",
                        status_words: "Mapping[str, str]", version: int = FILE_VERSION) -> bytes:
    """The file, in UTF-8. The same rows on the same ``day`` always give the same bytes.

    ``titles`` has the name of every title, from 0 to
    :data:`~cogno_praxis.league.promotion.MAX_TITLE`, and a title outside of it is written as the first.
    ``status_words`` has a word for :data:`~cogno_praxis.league.registry.STATUS_HERO` and one for
    :data:`~cogno_praxis.league.registry.STATUS_STUDENT`.

    Raises :class:`~cogno_praxis.league.errors.LeagueDataError` without a key, with a name or a word
    missing, with a moment where a day goes, and for two rows of one hero: there is no telling which of the
    two said they may be listed."""
    if not isinstance(key, bytes) or not key:
        raise LeagueDataError("key_required")
    if isinstance(titles, str) or len(titles) != MAX_TITLE + 1:
        raise LeagueDataError("titles_incomplete")
    if not all(status_words.get(status) for status in (STATUS_HERO, STATUS_STUDENT)):
        raise LeagueDataError("status_words_incomplete")
    by_hero: "dict[int, RegistryRow]" = {}
    for row in rows:
        if row.hero in by_hero:
            raise LeagueDataError("hero_twice")
        by_hero[row.hero] = row
    records = [HeroRecord(hero=r.hero, active=r.active, public=r.public, age_band=r.age_band, title=r.title,
                          day=r.certificate_day, sponsor=r.sponsor, sponsor_confirmed=r.sponsor_confirmed,
                          public_name=r.public_name, github=r.github, is_hero=r.is_hero)
               for r in by_hero.values()]
    heroes = [_card(entry, by_hero[entry.hero], titles, status_words)
              for entry in registry_entries(records, key)]
    document = {"versao": version, "atualizado_em": _day(day), "herois": heroes}
    return (json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _day(value: date) -> str:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise LeagueDataError("day_required")
    return value.isoformat()


def _card(entry: RegistryEntry, row: RegistryRow, titles: "Sequence[str]",
          status_words: "Mapping[str, str]") -> "dict[str, Optional[str]]":
    """One member of the file. A hero has a seal and a day as well."""
    card = {
        "codigo": hero_code(entry.hero),
        "nome": entry.public_name,
        "titulo": titles[row.title if 0 <= row.title < len(titles) else 0],
        "github": entry.github,
        "padrinho": None if entry.sponsor is None else hero_code(entry.sponsor),
        "status": status_words[entry.status],
    }
    if entry.status == STATUS_HERO:
        card.update(selo=entry.seal, desde=_day(row.since))
    return card
