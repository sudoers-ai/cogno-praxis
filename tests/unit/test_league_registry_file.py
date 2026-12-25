"""``league.registry_file``: the bytes of the public file, fixed one by one, and who is not in it. Every hero,
name, title and login here is invented."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import FrozenInstanceError, replace

import pytest

from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.keys import hero_code
from cogno_praxis.league.registry import hero_seal
from cogno_praxis.league.registry_file import (
    FILE_VERSION,
    RegistryRow,
    build_registry_file,
    effective_title,
    read_chain_verdict,
    registry_enabled,
    registry_summary,
)
from cogno_praxis.league.sponsor import MAX_SPONSOR_HOPS, ChainVerdict, SponsorLink, hero_allowed

KEY = b"an-invented-key"
DAY = dt.date(2031, 3, 9)
TITLES = ("Pebble", "Reed", "Ferryman", "Lamplighter", "Cartographer", "Bell Ringer", "Keeper of Açude")
WORDS = {"hero": "heroi", "student": "aluno"}
CERTIFICATE = dt.date(2030, 11, 5)


def _row(hero, **more) -> RegistryRow:
    return RegistryRow(**{"hero": hero, "active": True, "public": True, "age_band": 4, "title": 2,
                          "certificate_day": CERTIFICATE, "since": dt.date(2031, 1, 20),
                          "public_name": "Zé Invented", **more})


def _build(*rows, **more) -> bytes:
    given = {"key": KEY, "day": DAY, "titles": TITLES, "status_words": WORDS, **more}
    return build_registry_file(rows, **given)


def _heroes(*rows) -> "list[dict]":
    return json.loads(_build(*rows))["herois"]


# ── the format, byte by byte ─────────────────────────────────────────────────────────────────────────
EXPECTED = """\
{
  "atualizado_em": "2031-03-09",
  "herois": [
    {
      "codigo": "LIGA-000007",
      "desde": "2031-01-20",
      "github": "inventada",
      "nome": "Anaïs Invented",
      "padrinho": null,
      "selo": "%s",
      "status": "heroi",
      "titulo": "Keeper of Açude"
    },
    {
      "codigo": "LIGA-000009",
      "github": null,
      "nome": "Zé \\"Boat\\" Invented",
      "padrinho": "LIGA-000007",
      "status": "aluno",
      "titulo": "Pebble"
    }
  ],
  "versao": 1
}
"""


def test_the_file_keeps_its_bytes():
    # Somebody else reads this format: the order of the fields, the indent, the letters as they are, the
    # null of a login nobody gave and the last line break.
    rows = [_row(9, title=0, sponsor=7, sponsor_confirmed=True, public_name='Zé "Boat" Invented'),
            _row(7, title=6, is_hero=True, public_name="Anaïs Invented", github="inventada")]
    assert _build(*rows) == (EXPECTED % hero_seal(KEY, 7, CERTIFICATE)).encode("utf-8")
    assert _build(*reversed(rows)) == _build(*rows)
    assert hero_code(7) == "LIGA-000007"


def test_a_league_with_nobody_listed_has_a_file_all_the_same():
    assert _build() == b'{\n  "atualizado_em": "2031-03-09",\n  "herois": [],\n  "versao": 1\n}\n'
    assert FILE_VERSION == 1 and json.loads(_build(version=2))["versao"] == 2


# ── who is not in it ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("change", [
    {"active": False}, {"public": False}, {"age_band": 0}, {"age_band": 1}, {"age_band": 2}])
def test_who_may_not_be_listed_is_nowhere_in_the_file(change):
    hidden = _row(7, is_hero=True, public_name="Hidden Invented", github="hidden", **change)
    data = _build(hidden, _row(9, sponsor=7, sponsor_confirmed=True)).decode()
    assert "idden" not in data and hero_code(7) not in data
    assert json.loads(data)["herois"][0]["padrinho"] is None


def test_a_sponsor_who_did_not_confirm_is_not_named():
    assert _heroes(_row(7), _row(9, sponsor=7))[1]["padrinho"] is None


def test_the_day_of_the_certificate_is_only_sealed():
    data = _build(_row(7, is_hero=True), _row(9)).decode()
    assert "2030" not in data
    assert "selo" not in _heroes(_row(9))[0] and "desde" not in _heroes(_row(9))[0]
    other = _heroes(_row(7, is_hero=True, certificate_day=dt.date(2030, 11, 6)))[0]
    assert other["selo"] != _heroes(_row(7, is_hero=True))[0]["selo"] != ""


@pytest.mark.parametrize("title,name", [(0, "Pebble"), (1, "Reed"), (6, "Keeper of Açude"), (7, "Pebble"),
                                        (-1, "Pebble")])
def test_a_title_is_written_by_its_name(title, name):
    assert _heroes(_row(7, title=title))[0]["titulo"] == name


# ── what is refused ──────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("change,word", [
    ({"key": b""}, "key_required"), ({"key": None}, "key_required"), ({"key": "a-text"}, "key_required"),
    ({"titles": TITLES[:6]}, "titles_incomplete"), ({"titles": (*TITLES, "x")}, "titles_incomplete"),
    ({"titles": "seven77"}, "titles_incomplete"),
    ({"status_words": {"hero": "a"}}, "status_words_incomplete"),
    ({"status_words": {"hero": "", "student": "b"}}, "status_words_incomplete"),
    ({"day": dt.datetime(2031, 3, 9, 8)}, "day_required"), ({"day": "2031-03-09"}, "day_required")])
def test_a_file_that_would_be_wrong_is_not_written(change, word):
    with pytest.raises(LeagueDataError, match=f"^{word}$"):
        _build(**change)


def test_one_hero_has_one_row():
    # Two rows of one hero: one says it may be listed and the other does not. Nobody guesses which.
    private = _row(7, public=False, public_name="Hidden Invented")
    for rows in ((_row(7), private), (private, _row(7)), (_row(7), _row(7))):
        with pytest.raises(LeagueDataError, match="^hero_twice$"):
            _build(*rows)


def test_the_day_a_hero_belongs_since_is_a_day():
    with pytest.raises(LeagueDataError, match="^day_required$"):
        _build(_row(7, is_hero=True, since=dt.datetime(2031, 1, 20, 8)))


def test_a_row_does_not_print_who_it_is():
    row = _row(7, github="inventada")
    assert "Invented" not in repr(row) and "inventada" not in repr(row)
    with pytest.raises(FrozenInstanceError):
        row.public = True


def test_a_row_says_nothing_by_omission():
    row = RegistryRow(hero=7, active=True, public=True, age_band=4, title=1, certificate_day=DAY,
                      since=DAY)
    assert (row.sponsor, row.public_name, row.github) == (None, None, None)
    assert (row.sponsor_confirmed, row.is_hero, row.chain_valid) == (False, False, False)


# ── the summary, the switch and the title ────────────────────────────────────────────────────────────
def test_the_summary_counts_who_is_listed_and_who_waits_for_a_sponsor():
    rows = [_row(1, is_hero=True, chain_valid=True), _row(2), _row(3, chain_valid=True), _row(4),
            _row(5, public=False), _row(6, is_hero=True)]
    assert registry_summary(rows) == {"listed": 5, "waiting": 2}
    assert registry_summary(iter(())) == {"listed": 0, "waiting": 0}


@pytest.mark.parametrize("data", [
    None, "yes", {}, {"registry": None}, {"registry": True}, {"registry": {}},
    {"registry": {"enabled": "true"}}, {"registry": {"enabled": 1}}, {"registry": {"enabled": False}}])
def test_a_registry_is_off_without_a_yes(data):
    assert registry_enabled(data) is False
    assert registry_enabled({"registry": {"enabled": True}}) is True


def test_the_root_has_the_highest_title_by_rule():
    assert effective_title(7, 0, root=7) == 6
    assert effective_title(7, 2, root=9) == effective_title(7, 2) == 2
    assert effective_title(0, 1, root=0) == 6


# ── the chain ────────────────────────────────────────────────────────────────────────────────────────
class Chain:
    def __init__(self, links=None):
        self.links, self.asked = links, []

    async def chain(self, scope, hero, max_hops):
        self.asked.append((scope, hero, max_hops))
        if self.links is None:
            raise ConnectionError("a text with a secret in it")
        return self.links


LINKS = {9: SponsorLink(7, True, True), 7: SponsorLink(None, True, False)}


@pytest.mark.asyncio
async def test_the_chain_is_read_once_and_judged_by_the_library():
    store, heard = Chain(LINKS), []
    assert await read_chain_verdict(store, "one", 9, root=7, events=heard.append) is ChainVerdict.VALID
    assert await read_chain_verdict(store, "one", 9, root=None, max_hops=0) is ChainVerdict.NO_ROOT
    assert store.asked == [("one", 9, MAX_SPONSOR_HOPS), ("one", 9, 0)] and heard == []
    broken = {**LINKS, 9: replace(LINKS[9], confirmed=False)}
    assert await read_chain_verdict(Chain(broken), "one", 9, root=7) is ChainVerdict.UNCONFIRMED


@pytest.mark.asyncio
@pytest.mark.parametrize("store,error", [(Chain(), "ConnectionError"), (None, "AttributeError")],
                         ids=["down", "missing"])
async def test_a_chain_that_cannot_be_read_makes_nobody_a_hero(store, error):
    heard = []
    verdict = await read_chain_verdict(store, "one", 9, root=7,
                                       events=lambda word, fields: heard.append((word, dict(fields))))
    assert verdict is None and hero_allowed(verdict, 6) is False
    assert heard == [("chain_unreadable", {"scope": "one", "error": error})]
    assert await read_chain_verdict(store, "one", 9, root=7) is None
