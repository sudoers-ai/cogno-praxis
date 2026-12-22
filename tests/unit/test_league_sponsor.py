"""The sponsor-chain rules: a chain opens a gate only when it reaches the root cleanly, a
sponsor is written once and never changed, and the two gate facts meet in one place.

Heroes are plain integers here — the library's one-way token for an e-mail — never names.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from cogno_praxis.league.keys import LeagueKeyError
from cogno_praxis.league.scan import find_tokens
from cogno_praxis.league.sponsor import (
    MAX_SPONSOR_HOPS,
    ChainVerdict,
    SponsorLink,
    SponsorWrite,
    chain_verdict,
    hero_allowed,
    make_sponsor_code,
    read_sponsor_code,
    second_level_allowed,
    sponsor_write,
)


def link(sponsor, *, active=True, confirmed=True):
    return SponsorLink(sponsor=sponsor, active=active, confirmed=confirmed)


def linear(length, *, confirmed=True, active=True):
    """A straight chain of ``length`` edges: hero 1 → 2 → … → length → root (``length + 1``),
    which is not a key in the map (the root needs no link)."""
    links = {i: link(i + 1, active=active, confirmed=confirmed) for i in range(1, length + 1)}
    return 1, links, length + 1


# ── chain_verdict: the paths that OPEN ───────────────────────────────────────────────────────
def test_the_hero_is_the_root():
    assert chain_verdict(5, {}, 5) is ChainVerdict.VALID


def test_a_three_level_chain_reaches_the_root():
    hero, links, root = linear(3)
    assert chain_verdict(hero, links, root) is ChainVerdict.VALID


def test_the_root_need_not_be_a_key_in_the_map():
    # The root (node 4) carries no link of its own; reaching it is enough.
    hero, links, root = linear(3)
    assert root not in links
    assert chain_verdict(hero, links, root) is ChainVerdict.VALID


# ── chain_verdict: the paths that CLOSE, each named ──────────────────────────────────────────
def test_no_root_configured():
    hero, links, _ = linear(3)
    assert chain_verdict(hero, links, None) is ChainVerdict.NO_ROOT


def test_the_hero_holds_no_link():
    assert chain_verdict(99, {}, 1) is ChainVerdict.NOT_REGISTERED


def test_a_link_points_at_an_unregistered_sponsor():
    links = {10: link(20)}  # 20 holds no link of its own
    assert chain_verdict(10, links, 50) is ChainVerdict.UNKNOWN_SPONSOR


def test_an_inactive_hero_in_the_middle_closes_the_chain():
    links = {10: link(20), 20: link(30, active=False), 30: link(40)}
    assert chain_verdict(10, links, 40) is ChainVerdict.INACTIVE


def test_a_hero_with_no_sponsor_that_is_not_the_root():
    links = {10: link(None)}
    assert chain_verdict(10, links, 50) is ChainVerdict.NO_SPONSOR


def test_an_unconfirmed_link_closes_unless_confirmation_is_waived():
    links = {10: link(20, confirmed=False)}
    assert chain_verdict(10, links, 20) is ChainVerdict.UNCONFIRMED
    assert chain_verdict(10, links, 20, require_confirmed=False) is ChainVerdict.VALID


def test_a_cycle_a_to_b_to_a():
    links = {1: link(2), 2: link(1)}
    assert chain_verdict(1, links, 99) is ChainVerdict.CYCLE


def test_a_chain_of_one_hundred_and_one_edges_is_too_deep():
    hero, links, root = linear(MAX_SPONSOR_HOPS + 1)  # 101 edges
    assert chain_verdict(hero, links, root) is ChainVerdict.TOO_DEEP


def test_a_chain_of_exactly_the_cap_still_opens():
    hero, links, root = linear(MAX_SPONSOR_HOPS)  # 100 edges
    assert chain_verdict(hero, links, root) is ChainVerdict.VALID


def test_a_small_max_hops_pins_the_boundary():
    hero, links, root = linear(4)
    assert chain_verdict(hero, links, root, max_hops=4) is ChainVerdict.VALID
    assert chain_verdict(hero, links, root, max_hops=3) is ChainVerdict.TOO_DEEP


# ── sponsor_write ────────────────────────────────────────────────────────────────────────────
def test_an_already_set_sponsor_is_kept_whatever_is_declared():
    assert sponsor_write(declared=20, hero=10, already_set=True, links={}) is SponsorWrite.KEEP


def test_a_hero_may_not_sponsor_itself():
    assert sponsor_write(declared=10, hero=10, already_set=False, links={}) is SponsorWrite.SELF


def test_a_declared_sponsor_whose_chain_reaches_the_hero_is_a_cycle():
    # 20 → 30 → 10; declaring 20 for hero 10 would loop back.
    links = {20: link(30), 30: link(10)}
    assert sponsor_write(declared=20, hero=10, already_set=False, links=links) is SponsorWrite.CYCLE


def test_an_unregistered_declared_sponsor_is_still_written():
    assert sponsor_write(declared=20, hero=10, already_set=False, links={}) is SponsorWrite.WRITE


def test_declaring_no_sponsor_writes_none():
    assert sponsor_write(declared=None, hero=10, already_set=False, links={}) is \
        SponsorWrite.WRITE_NONE


def test_a_pre_existing_loop_that_misses_the_hero_does_not_block_the_write():
    links = {20: link(30), 30: link(20)}  # a loop between 20 and 30, hero 10 is outside it
    assert sponsor_write(declared=20, hero=10, already_set=False, links=links) is SponsorWrite.WRITE


# ── second_level_allowed ─────────────────────────────────────────────────────────────────────
def _policy(no_room):
    return SimpleNamespace(no_room_bands=frozenset(no_room))


@pytest.mark.parametrize("band", [3, 4, 5, 6, 7])
def test_a_valid_chain_opens_a_room_for_an_allowed_band(band):
    assert second_level_allowed(ChainVerdict.VALID, band, _policy({1})) is True


def test_a_valid_chain_does_not_open_a_protected_band():
    assert second_level_allowed(ChainVerdict.VALID, 1, _policy({1})) is False


@pytest.mark.parametrize("verdict", [v for v in ChainVerdict if v is not ChainVerdict.VALID])
def test_an_invalid_chain_never_opens(verdict):
    assert second_level_allowed(verdict, 3, _policy({1})) is False


# ── hero_allowed ─────────────────────────────────────────────────────────────────────────────
def test_a_valid_chain_and_a_title_at_the_floor_makes_a_hero():
    assert hero_allowed(ChainVerdict.VALID, 1) is True
    assert hero_allowed(ChainVerdict.VALID, 6) is True


def test_a_title_below_the_floor_is_not_a_hero():
    assert hero_allowed(ChainVerdict.VALID, 0) is False


def test_a_higher_floor_raises_the_bar():
    assert hero_allowed(ChainVerdict.VALID, 2, min_title=3) is False
    assert hero_allowed(ChainVerdict.VALID, 3, min_title=3) is True


@pytest.mark.parametrize("verdict", [v for v in ChainVerdict if v is not ChainVerdict.VALID])
def test_only_a_valid_chain_makes_a_hero(verdict):
    assert hero_allowed(verdict, 6) is False


@pytest.mark.parametrize("title", [True, False, None, "1", 1.0])
def test_a_title_that_is_not_a_real_int_never_promotes(title):
    assert hero_allowed(ChainVerdict.VALID, title) is False


# --------------------------------------------------------------------- the AFIL- sponsor code

class TestSponsorCode:
    def test_read_folds_case_spaces_and_lookalikes(self):
        # Lowercase, a stray space for the hyphen, and a trailing O look-alike for 0.
        assert read_sponsor_code("afil 7k2m 9q1o") == "AFIL-7K2M-9Q10"

    def test_the_middle_hyphen_is_optional(self):
        assert read_sponsor_code("AFIL7K2M9Q10") == "AFIL-7K2M-9Q10"
        assert read_sponsor_code("afil-7k2m-9q10") == "AFIL-7K2M-9Q10"

    def test_canonical_form_reads_back_unchanged(self):
        assert read_sponsor_code("AFIL-7K2M-9Q10") == "AFIL-7K2M-9Q10"

    @pytest.mark.parametrize("v40", [0, 1, 2**40 - 1, 0x0123456789])
    def test_make_then_read_round_trips_at_the_edges(self, v40):
        written = make_sponsor_code(v40)
        assert read_sponsor_code(written) == written

    def test_make_writes_the_canonical_shape(self):
        assert make_sponsor_code(0) == "AFIL-0000-0000"
        made = make_sponsor_code(2**40 - 1)
        assert made == "AFIL-ZZZZ-ZZZZ"
        assert read_sponsor_code(made) == made

    @pytest.mark.parametrize("v40", [-1, 2**40, 2**64, True, 1.0, "0"])
    def test_make_refuses_a_value_that_is_not_a_40_bit_int(self, v40):
        with pytest.raises(ValueError):
            make_sponsor_code(v40)

    def test_the_prefix_is_checked_before_folding_lookalikes(self):
        # The trap: folding I/L -> 1 first would turn both "AFIL" and a typo'd "AF1L" into
        # "AF11". The genuine prefix must pass and the typo must be refused.
        assert read_sponsor_code("AFIL-7K2M-9Q10") == "AFIL-7K2M-9Q10"
        with pytest.raises(LeagueKeyError):
            read_sponsor_code("AF1L-7K2M-9Q10")

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "   ",
            "AFIL-7K2M-9Q1U",   # U is not in the Crockford alphabet
            "AFIL-7K2M-9Q1",    # seven body symbols
            "AFIL-7K2M-9Q109",  # nine body symbols
            "LIGA-7K2M-9Q10",   # a different prefix
            "AF1L-7K2M-9Q10",   # a prefix that is not AFIL
        ],
    )
    def test_a_malformed_code_is_refused(self, text):
        with pytest.raises(LeagueKeyError):
            read_sponsor_code(text)

    def test_find_tokens_does_not_surface_an_afil_code(self):
        # A sponsor code is read only from the sign-up field, never from free chat text.
        assert find_tokens("here is my code AFIL-7K2M-9Q10 thanks") == ()
