"""League entry, batching and rate rules — the full truth table and the stated edges.

Every number is stated as a rule, not a magic snapshot. The decision truth table walks every
outcome and both room gates; the batching edges pin 19/20 s and 89/90 s; the rate rules pin a
pause, the daily cap and the spacing; the config rules pin the clamps and the band defaults.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.entry import (
    ENTRY_VERSION,
    STATE_ACTIVE,
    STATE_BLOCKED,
    STATE_PENDING_EMAIL,
    EntryDecision,
    EntryOpening,
    EntryRecord,
    LeaguePolicy,
    batch_due,
    compose_batch,
    decide_entry,
    entry_enabled,
    entry_opening_from_mapping,
    owner_alert_due,
    policy_from_mapping,
    release_waitlist,
    remaining_today,
    send_allowance,
)

HERO, OTHER_HERO = 101, 202
ME, OTHER = "wa:n1", "wa:n2"


def policy(**over) -> LeaguePolicy:
    base = dict(
        per_day=20,
        spacing_s=120,
        paused=False,
        quiet_s=20,
        max_s=90,
        max_names=10,
        deadline_days=10,
        no_room_bands=frozenset({1}),
        no_name_bands=frozenset({1}),
        confirm_email=False,
    )
    base.update(over)
    return LeaguePolicy(**base)


def decide(*, version=ENTRY_VERSION, title=0, band=4, hero=HERO, sender=ME, record=None,
           sender_hero=None, pol=None):
    return decide_entry(version, title, band, hero, sender, record, sender_hero,
                        pol or policy())


# --------------------------------------------------------------------- the truth table
def test_title_zero_no_record_free_sender_is_new():
    out = decide(title=0, record=None, sender_hero=None)
    assert out.decision is EntryDecision.NEW
    assert out.name_in_room is True
    assert out.room_link_allowed is True


def test_same_owner_resends_the_entry_title_is_again_same():
    rec = EntryRecord(hero=HERO, owner=ME, title=0)
    out = decide(title=0, record=rec)
    assert out.decision is EntryDecision.AGAIN_SAME
    assert out.name_in_room is False  # already announced before
    assert out.room_link_allowed is True  # still a member, may be linked again


def test_a_hero_owned_by_another_number_wins_the_first():
    rec = EntryRecord(hero=HERO, owner=OTHER, title=0)
    out = decide(title=0, record=rec, sender=ME)
    assert out.decision is EntryDecision.OTHER_NUMBER
    assert out.name_in_room is False
    assert out.room_link_allowed is False


def test_a_sender_already_holding_another_hero():
    out = decide(title=0, record=None, hero=HERO, sender_hero=OTHER_HERO)
    assert out.decision is EntryDecision.SENDER_HAS_OTHER_HERO
    assert out.room_link_allowed is False


def test_a_title_above_zero_with_no_record_needs_a_record():
    out = decide(title=3, record=None, sender_hero=None)
    assert out.decision is EntryDecision.TITLE_NEEDS_RECORD
    assert out.name_in_room is False
    assert out.room_link_allowed is False


def test_a_title_above_the_record_is_unconfirmed():
    rec = EntryRecord(hero=HERO, owner=ME, title=1)
    out = decide(title=3, record=rec)
    assert out.decision is EntryDecision.TITLE_UNCONFIRMED
    assert out.room_link_allowed is False


def test_a_title_the_record_already_confirms_is_recognised():
    rec = EntryRecord(hero=HERO, owner=ME, title=3)
    out = decide(title=3, record=rec)
    assert out.decision is EntryDecision.TITLE_CONFIRMED
    assert out.name_in_room is False
    assert out.room_link_allowed is True


def test_a_title_below_the_record_is_again_same():
    rec = EntryRecord(hero=HERO, owner=ME, title=3)
    out = decide(title=1, record=rec)
    assert out.decision is EntryDecision.AGAIN_SAME


def test_pending_email_when_the_switch_is_on_and_no_record():
    out = decide(title=0, record=None, pol=policy(confirm_email=True))
    assert out.decision is EntryDecision.PENDING_EMAIL
    assert out.room_link_allowed is False


def test_pending_email_for_an_owner_still_awaiting_confirmation():
    rec = EntryRecord(hero=HERO, owner=ME, title=0, state=STATE_PENDING_EMAIL)
    out = decide(title=0, record=rec, pol=policy(confirm_email=True))
    assert out.decision is EntryDecision.PENDING_EMAIL


def test_email_switch_off_ignores_a_pending_state():
    rec = EntryRecord(hero=HERO, owner=ME, title=0, state=STATE_PENDING_EMAIL)
    out = decide(title=0, record=rec, pol=policy(confirm_email=False))
    assert out.decision is EntryDecision.AGAIN_SAME


@pytest.mark.parametrize("version", [1, 3, 0])
def test_a_wrong_version_is_unsupported(version):
    assert decide(version=version).decision is EntryDecision.UNSUPPORTED


@pytest.mark.parametrize("title", [None, -1, 7])
def test_a_title_out_of_range_is_unsupported(title):
    assert decide(title=title).decision is EntryDecision.UNSUPPORTED


@pytest.mark.parametrize("band", [None, -1, 8])
def test_an_age_band_out_of_range_is_unsupported(band):
    assert decide(band=band).decision is EntryDecision.UNSUPPORTED


def test_a_blocked_record_is_unsupported():
    rec = EntryRecord(hero=HERO, owner=ME, title=0, state=STATE_BLOCKED)
    assert decide(record=rec).decision is EntryDecision.UNSUPPORTED


def test_other_number_wins_even_over_a_blocked_sender_mismatch():
    # a blocked record is unsupported regardless of who sent it
    rec = EntryRecord(hero=HERO, owner=OTHER, title=0, state=STATE_BLOCKED)
    assert decide(record=rec, sender=ME).decision is EntryDecision.UNSUPPORTED


@pytest.mark.parametrize("state", ["bloqueado", "pendente_email", "", "whatever"])
def test_a_record_state_outside_the_vocabulary_is_unsupported(state):
    # any state that is not STATE_ACTIVE or STATE_PENDING_EMAIL is refused, never read as active
    rec = EntryRecord(hero=HERO, owner=ME, title=0, state=state)
    out = decide(record=rec, pol=policy(confirm_email=True))
    assert out.decision is EntryDecision.UNSUPPORTED
    assert out.room_link_allowed is False


def test_an_active_record_is_still_supported():
    rec = EntryRecord(hero=HERO, owner=ME, title=0, state=STATE_ACTIVE)
    assert decide(record=rec).decision is EntryDecision.AGAIN_SAME


def test_another_owner_pending_is_other_number_not_pending_email():
    # a record owned by another number is OTHER_NUMBER even when e-mail is still pending and the
    # switch is on: ownership is decided before the pending-email gate.
    rec = EntryRecord(hero=HERO, owner=OTHER, title=0, state=STATE_PENDING_EMAIL)
    out = decide(record=rec, sender=ME, pol=policy(confirm_email=True))
    assert out.decision is EntryDecision.OTHER_NUMBER


@pytest.mark.parametrize("title", [3.5, True, "3", False])
def test_a_title_that_is_not_an_int_is_unsupported(title):
    assert decide(title=title).decision is EntryDecision.UNSUPPORTED


@pytest.mark.parametrize("band", [2.0, True, "4"])
def test_an_age_band_that_is_not_an_int_is_unsupported(band):
    assert decide(band=band).decision is EntryDecision.UNSUPPORTED


def test_a_record_for_a_different_hero_is_unsupported():
    rec = EntryRecord(hero=OTHER_HERO, owner=ME, title=0)
    assert decide(hero=HERO, record=rec).decision is EntryDecision.UNSUPPORTED


# --------------------------------------------------------------------- the age-band gates
def test_band_one_is_never_linked_and_never_named_even_when_new():
    out = decide(title=0, record=None, band=1)
    assert out.decision is EntryDecision.NEW  # still a member
    assert out.name_in_room is False
    assert out.room_link_allowed is False


def test_a_band_outside_the_blocked_set_is_named_and_linked():
    out = decide(title=0, record=None, band=2)
    assert out.name_in_room is True
    assert out.room_link_allowed is True


# --------------------------------------------------------------------- batching edges
BASE = dt.datetime(2030, 1, 15, 12, 0, 0)  # a neutral date; the rules are all relative to it


def at(seconds):
    return BASE + dt.timedelta(seconds=seconds)


def test_quiet_edge_nineteen_and_twenty_seconds():
    # last arrival at BASE; no ceiling in play (max far away)
    assert batch_due(first_at=BASE, last_at=BASE, now=at(19), quiet_s=20, max_s=9999) is False
    assert batch_due(first_at=BASE, last_at=BASE, now=at(20), quiet_s=20, max_s=9999) is True


def test_ceiling_edge_eighty_nine_and_ninety_seconds():
    # a fresh arrival each tick keeps the quiet timer open; only the ceiling can close it
    assert batch_due(first_at=BASE, last_at=at(89), now=at(89), quiet_s=20, max_s=90) is False
    assert batch_due(first_at=BASE, last_at=at(90), now=at(90), quiet_s=20, max_s=90) is True


# --------------------------------------------------------------------- compose
def test_ten_names_show_all_with_no_rest():
    shown, rest = compose_batch([f"n{i}" for i in range(10)], max_names=10)
    assert len(shown) == 10 and rest == 0


def test_eleven_names_show_ten_and_one_rest():
    shown, rest = compose_batch([f"n{i}" for i in range(11)], max_names=10)
    assert len(shown) == 10 and rest == 1


# --------------------------------------------------------------------- send rate
def test_a_pause_sends_nothing():
    ok, wait = send_allowance(sent_today=0, cap=20, last_sent_at=None, spacing_s=120,
                              paused=True, now=BASE)
    assert ok is False and wait is None


def test_the_daily_cap_closes_sending():
    ok, wait = send_allowance(sent_today=20, cap=20, last_sent_at=None, spacing_s=120,
                              paused=False, now=BASE)
    assert ok is False and wait is None


def test_spacing_blocks_then_clears():
    blocked, wait = send_allowance(sent_today=1, cap=20, last_sent_at=BASE, spacing_s=120,
                                   paused=False, now=at(30))
    assert blocked is False and wait == 90
    ok, wait2 = send_allowance(sent_today=1, cap=20, last_sent_at=BASE, spacing_s=120,
                               paused=False, now=at(120))
    assert ok is True and wait2 == 0


def test_first_send_of_the_day_is_allowed():
    ok, wait = send_allowance(sent_today=0, cap=20, last_sent_at=None, spacing_s=120,
                              paused=False, now=BASE)
    assert ok is True and wait == 0


def test_a_fractional_wait_is_rounded_up_never_down():
    # half a second short of the spacing: the whole second still to wait is 1, not 0 — a wait
    # rounded down would clear the gate too early.
    ok, wait = send_allowance(sent_today=1, cap=20, last_sent_at=BASE, spacing_s=120,
                              paused=False, now=at(119.5))
    assert ok is False and wait == 1


# --------------------------------------------------------------------- the daily room
def test_remaining_today_is_the_cap_less_what_went_out():
    assert remaining_today(sent_today=0, cap=20, paused=False) == 20
    assert remaining_today(sent_today=15, cap=20, paused=False) == 5
    assert remaining_today(sent_today=25, cap=20, paused=False) == 0  # never negative


def test_remaining_today_is_zero_while_paused():
    assert remaining_today(sent_today=0, cap=20, paused=True) == 0


# --------------------------------------------------------------------- waitlist release
def test_cap_twenty_with_thirty_five_waiting_releases_twenty_then_fifteen():
    waiting = list(range(35))  # oldest first
    day_one = release_waitlist(waiting, slots=None, sent_today=0, cap=20, paused=False)
    assert day_one == tuple(range(20))
    remaining = waiting[len(day_one):]
    day_two = release_waitlist(remaining, slots=None, sent_today=0, cap=20, paused=False)
    assert day_two == tuple(range(20, 35))


def test_release_is_bounded_by_free_slots():
    assert release_waitlist(list(range(35)), slots=5, sent_today=0, cap=20,
                            paused=False) == tuple(range(5))


def test_release_shrinks_as_the_day_fills():
    # eighteen already sent today leaves room for two, whatever the slots
    assert release_waitlist(list(range(35)), slots=None, sent_today=18, cap=20,
                            paused=False) == (0, 1)


def test_a_pause_releases_none():
    # the pause is read through the one definition, not handed in as a zero allowance
    assert release_waitlist(list(range(35)), slots=None, sent_today=0, cap=20, paused=True) == ()


# --------------------------------------------------------------------- owner alert
def test_owner_alerted_once_at_the_minimum():
    assert owner_alert_due(waiting=2, minimum=3, alerted=False) is False
    assert owner_alert_due(waiting=3, minimum=3, alerted=False) is True
    assert owner_alert_due(waiting=5, minimum=3, alerted=True) is False  # only once


# --------------------------------------------------------------------- config
def test_defaults_when_the_mapping_is_empty():
    p = policy_from_mapping({})
    assert (p.per_day, p.spacing_s, p.paused) == (20, 120, False)
    assert (p.quiet_s, p.max_s, p.max_names) == (20, 90, 10)
    assert p.deadline_days == 10
    assert p.no_room_bands == frozenset({1}) and p.no_name_bands == frozenset({1})
    assert p.confirm_email is False


def test_values_are_clamped_to_their_range():
    p = policy_from_mapping({
        "limits": {"per_day": 9999, "spacing_s": -5},
        "batch": {"quiet_s": 1, "max_s": 10_000, "max_names": 99},
        "entry": {"deadline_days": 0},
    })
    assert p.per_day == 200 and p.spacing_s == 0
    assert p.quiet_s == 5 and p.max_s == 600 and p.max_names == 20
    assert p.deadline_days == 1


def test_wrong_types_fall_back_to_defaults():
    p = policy_from_mapping({"limits": {"per_day": "lots", "paused": True}, "batch": "nope"})
    assert p.per_day == 20 and p.paused is True
    assert p.quiet_s == 20 and p.max_s == 90


def test_bands_keep_only_valid_integers_and_always_the_default():
    p = policy_from_mapping({"bands": {"no_room": [2, 3, 99, "x"], "no_name": []}})
    assert p.no_room_bands == frozenset({1, 2, 3})  # band 1 is always kept, never dropped
    assert p.no_name_bands == frozenset({1})  # empty still carries the default


def test_the_configuration_cannot_un_protect_band_one():
    # a config that names other bands must not expose band 1: it stays never-named, never-linked
    p = policy_from_mapping({"bands": {"no_room": [2], "no_name": [0]}})
    out = decide_entry(ENTRY_VERSION, 0, 1, HERO, ME, None, None, p)
    assert out.decision is EntryDecision.NEW
    assert out.name_in_room is False
    assert out.room_link_allowed is False


@pytest.mark.parametrize("config", [None, [], "x", 5])
def test_a_non_mapping_config_falls_back_to_the_defaults(config):
    p = policy_from_mapping(config)
    assert (p.per_day, p.spacing_s, p.paused) == (20, 120, False)
    assert p.no_room_bands == frozenset({1}) and p.no_name_bands == frozenset({1})
    assert p.confirm_email is False


# --------------------------------------------------------------------- the entry block
@pytest.mark.parametrize("config,expected", [
    ({"entry": {"enabled": True}}, True),
    ({"entry": {"enabled": False}}, False),
    ({"entry": {"enabled": 1}}, False),
    ({"entry": {"enabled": "true"}}, False),
    ({"entry": {"enabled": None}}, False),
    ({"entry": {"Enabled": True}}, False),
    ({"entry": {}}, False),
    ({"entry": True}, False),
    ({"enabled": True}, False),
    ({}, False),
    (None, False),
    ("entry", False),
    ([("entry", {"enabled": True})], False),
])
def test_the_entry_switch_fails_closed(config, expected):
    assert entry_enabled(config) is expected


def test_the_entry_opening_reads_every_field():
    config = {"entry": {"discipline": "example_course", "level": "advanced",
                        "hours": 10, "minutes": 5, "hint_pct": 50}}
    assert entry_opening_from_mapping(config) == EntryOpening(
        discipline_id="example_course", level="advanced", hours=10, minutes=5, hint_pct=50)


@pytest.mark.parametrize("config", [
    None, "entry", 42, {}, {"entry": None}, {"entry": []}, {"entry": {}},
    {"entry": {"discipline": 7, "level": "", "hours": "10", "minutes": True, "hint_pct": 1.5}},
    {"entry": {"discipline": None, "level": 3, "hours": None}},
])
def test_an_unreadable_entry_field_falls_back_to_its_default(config):
    assert entry_opening_from_mapping(config) == EntryOpening(
        discipline_id="", level="beginner", hours=0, minutes=0, hint_pct=0)


def test_the_entry_opening_numbers_are_not_clamped():
    opening = entry_opening_from_mapping({"entry": {"hours": -1, "hint_pct": 900}})
    assert (opening.hours, opening.hint_pct) == (-1, 900)
