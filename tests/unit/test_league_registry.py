"""The public hero-registry rules: who is listed, the seal over each listed hero, and a sponsor
hidden unless they too chose to appear.

Heroes are plain integers here — the library's one-way token for an e-mail — never names.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.registry import (
    ADULT_BANDS,
    STATUS_HERO,
    STATUS_STUDENT,
    HeroRecord,
    RegistryEntry,
    hero_seal,
    listing_allowed,
    registry_entries,
)

DAY = dt.date(2027, 3, 14)
KEY = b"a-caller-secret"


def record(hero, **over):
    base = dict(hero=hero, active=True, public=True, age_band=3, title=2, day=DAY, is_hero=True)
    base.update(over)
    return HeroRecord(**base)


def student(hero, **over):
    """A listed member who is NOT a hero: an active, opted-in adult the host did not promote."""
    over.setdefault("is_hero", False)
    return record(hero, **over)


# ── listing_allowed: only active, opted-in adults ────────────────────────────────────────────
def test_the_adult_bands_are_three_to_seven():
    assert ADULT_BANDS == frozenset({3, 4, 5, 6, 7})


@pytest.mark.parametrize("band", [0, 1, 2])
def test_a_non_adult_band_is_never_listed(band):
    assert listing_allowed(True, True, band) is False


@pytest.mark.parametrize("band", [3, 4, 5, 6, 7])
def test_an_adult_band_is_listed_when_active_and_public(band):
    assert listing_allowed(True, True, band) is True


def test_inactive_or_not_public_is_not_listed():
    assert listing_allowed(False, True, 3) is False
    assert listing_allowed(True, False, 3) is False


# ── hero_seal ────────────────────────────────────────────────────────────────────────────────
def test_the_seal_is_eight_crockford_characters():
    seal = hero_seal(KEY, 42, DAY)
    assert len(seal) == 8
    assert set(seal) <= set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")


def test_the_seal_is_stable():
    assert hero_seal(KEY, 42, DAY) == hero_seal(KEY, 42, DAY)


def test_the_seal_differs_by_key():
    assert hero_seal(KEY, 42, DAY) != hero_seal(b"another-secret", 42, DAY)


def test_the_seal_differs_by_hero_and_by_day():
    assert hero_seal(KEY, 42, DAY) != hero_seal(KEY, 43, DAY)
    assert hero_seal(KEY, 42, DAY) != hero_seal(KEY, 42, dt.date(2027, 3, 15))


def test_an_empty_key_is_refused():
    with pytest.raises(ValueError):
        hero_seal(b"", 42, DAY)


def test_the_seal_does_not_contain_the_day():
    seal = hero_seal(KEY, 42, DAY)
    assert DAY.isoformat() not in seal


# ── registry_entries ─────────────────────────────────────────────────────────────────────────
def test_only_listed_adults_appear_and_the_order_is_by_hero():
    records = [
        record(30),
        record(10),
        record(20, age_band=1),      # a minor — out
        record(40, public=False),    # not opted in — out
        record(50, active=False),    # inactive — out
    ]
    entries = registry_entries(records, KEY)
    assert [e.hero for e in entries] == [10, 30]
    assert all(isinstance(e, RegistryEntry) for e in entries)
    assert entries[0].seal == hero_seal(KEY, 10, DAY)


def test_a_sponsor_who_is_also_listed_and_confirmed_shows():
    records = [
        record(10),  # the sponsor, listed
        record(20, sponsor=10, sponsor_confirmed=True),
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    assert entries[20].sponsor == 10


def test_a_sponsor_who_did_not_opt_in_is_hidden():
    records = [
        record(10, public=False),  # the sponsor exists but did not opt in
        record(20, sponsor=10, sponsor_confirmed=True),
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    assert 10 not in entries
    assert entries[20].sponsor is None


def test_an_unconfirmed_sponsor_link_is_hidden():
    records = [
        record(10),  # listed
        record(20, sponsor=10, sponsor_confirmed=False),
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    assert entries[20].sponsor is None


def test_the_display_fields_are_carried_as_given():
    records = [record(10, public_name="A Member", github="a-login", title=5)]
    (entry,) = registry_entries(records, KEY)
    assert entry.public_name == "A Member"
    assert entry.github == "a-login"
    assert entry.title == 5
    assert entry.day == DAY


# ── hero vs student status ───────────────────────────────────────────────────────────────────
def test_a_hero_carries_the_full_card_and_the_hero_status():
    (entry,) = registry_entries([record(10, public_name="A Member", github="a-login", title=5)],
                                KEY)
    assert entry.status == STATUS_HERO == "hero"
    assert entry.title == 5
    assert entry.day == DAY
    assert entry.github == "a-login"
    assert entry.seal == hero_seal(KEY, 10, DAY)


def test_a_student_carries_its_title_and_github_but_no_seal_or_day():
    (entry,) = registry_entries(
        [student(10, public_name="A Student", github="a-login", title=5)], KEY)
    assert entry.status == STATUS_STUDENT == "student"
    assert entry.hero == 10
    assert entry.public_name == "A Student"
    # a student DOES carry its title and github (the github tells it from an impostor)
    assert entry.title == 5
    assert entry.github == "a-login"
    # but never a seal or a day — those are the hero's alone
    assert entry.seal is None
    assert entry.day is None


def test_a_student_keeps_a_shown_sponsor_but_hides_an_unlisted_one():
    records = [
        record(10),                                              # a listed hero, the sponsor
        student(20, sponsor=10, sponsor_confirmed=True),         # sponsor shows
        student(30, sponsor=10, sponsor_confirmed=False),        # unconfirmed: hidden
        student(40, sponsor=99, sponsor_confirmed=True),         # 99 is not listed: hidden
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    assert entries[20].sponsor == 10 and entries[20].status == STATUS_STUDENT
    assert entries[30].sponsor is None
    assert entries[40].sponsor is None


def test_a_sponsor_that_is_a_listed_student_is_shown():
    records = [
        student(10),                                     # the sponsor is itself a student
        record(20, sponsor=10, sponsor_confirmed=True),  # a hero sponsored by a student
    ]
    entries = {e.hero: e for e in registry_entries(records, KEY)}
    assert entries[20].sponsor == 10


def test_a_minor_or_un_opted_in_is_out_of_both_statuses():
    records = [
        record(10, age_band=1),       # a minor hero — out
        student(20, age_band=2),      # a minor student — out
        record(30, public=False),     # a hero who did not opt in — out
        student(40, active=False),    # an inactive student — out
    ]
    assert registry_entries(records, KEY) == []
