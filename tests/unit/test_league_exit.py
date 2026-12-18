"""Exit states and the minor age bands in the public registry: a member who has left carries a
reduced card and still sponsors their protégés; a member with no exit state lists as before.

Heroes are plain integers here — the library's one-way token for an e-mail — never names.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.registry import (
    ADULT_BANDS,
    EXIT_MEMORIAL,
    EXIT_MISSING,
    EXIT_RETIRED,
    EXIT_STATES,
    MINOR_BANDS,
    STATUS_HERO,
    STATUS_STUDENT,
    HeroRecord,
    exit_state,
    is_minor_band,
    registry_entries,
)

DAY = dt.date(2027, 3, 14)
KEY = b"a-caller-secret"


def record(hero, **over):
    base = dict(hero=hero, active=True, public=True, age_band=3, title=2, day=DAY, is_hero=True)
    base.update(over)
    return HeroRecord(**base)


# ── the minor bands: the mirror of the adult bands ────────────────────────────────────────────
def test_the_minor_bands_are_one_and_two():
    assert MINOR_BANDS == frozenset({1, 2})
    assert MINOR_BANDS.isdisjoint(ADULT_BANDS)


@pytest.mark.parametrize("band, minor", [(0, False), (1, True), (2, True),
                                         (3, False), (7, False)])
def test_is_minor_band(band, minor):
    assert is_minor_band(band) is minor


# ── exit_state: a closed vocabulary, never guessed ────────────────────────────────────────────
def test_the_exit_states_are_the_three():
    assert EXIT_STATES == frozenset({"retired", "missing", "memorial"})
    assert (EXIT_RETIRED, EXIT_MISSING, EXIT_MEMORIAL) == ("retired", "missing", "memorial")


@pytest.mark.parametrize("state", [EXIT_RETIRED, EXIT_MISSING, EXIT_MEMORIAL])
def test_a_known_state_normalises_to_itself(state):
    assert exit_state(state) == state


@pytest.mark.parametrize(
    "value",
    [None, "", "gone", "RETIRED", 1, True, object()],
    ids=["none", "empty", "unknown-word", "wrong-case", "int", "bool", "bare-object"],
)
def test_an_unknown_value_is_none(value):
    assert exit_state(value) is None


# ── a member with no exit state lists exactly as before ───────────────────────────────────────
def test_without_an_exit_the_entries_are_as_before():
    records = [record(10, public_name="A Member", github="a-login", title=5)]
    (entry,) = registry_entries(records, KEY)
    assert entry.exit_state is None
    assert entry.status == STATUS_HERO
    assert entry.title == 5 and entry.github == "a-login" and entry.day == DAY
    assert entry.seal is not None


# ── a member who has left carries a reduced card ──────────────────────────────────────────────
def test_a_departed_member_is_reduced_to_name_status_and_state():
    records = [record(10, public_name="A Member", github="a-login", title=5,
                      exit_state=EXIT_RETIRED)]
    (entry,) = registry_entries(records, KEY)
    assert entry.hero == 10
    assert entry.public_name == "A Member"
    assert entry.status == STATUS_HERO
    assert entry.exit_state == EXIT_RETIRED
    # nothing else is exposed
    assert entry.title is None
    assert entry.day is None
    assert entry.seal is None
    assert entry.github is None
    assert entry.sponsor is None


def test_a_departed_student_keeps_the_student_status():
    records = [record(10, is_hero=False, exit_state=EXIT_MEMORIAL)]
    (entry,) = registry_entries(records, KEY)
    assert entry.status == STATUS_STUDENT
    assert entry.exit_state == EXIT_MEMORIAL
    assert entry.title is None and entry.seal is None


def test_a_departed_member_still_sponsors_their_protege():
    records = [
        record(10, exit_state=EXIT_MISSING),               # the sponsor, who has left
        record(20, sponsor=10, sponsor_confirmed=True),    # their protégé, still listed
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    # the sponsor's own card is reduced, but the protégé still shows them as sponsor
    assert entries[10].exit_state == EXIT_MISSING and entries[10].sponsor is None
    assert entries[20].sponsor == 10


def test_a_departed_minor_is_not_listed_at_all():
    records = [record(10, age_band=1, exit_state=EXIT_RETIRED)]
    assert registry_entries(records, KEY) == []


def test_an_unknown_exit_value_lists_the_full_card():
    # the library never guesses a departure from a value it does not recognise
    records = [record(10, title=5, exit_state="gone")]
    (entry,) = registry_entries(records, KEY)
    assert entry.exit_state is None
    assert entry.title == 5 and entry.seal is not None
