"""The pure title-promotion rules: the per-title requirement, the sponsor ceiling and the one
verdict that grants a title. Heroes and titles are plain integers; nothing here touches infra."""

from __future__ import annotations

import pytest

from cogno_praxis.league import (
    HERO_DECISION_VALUE,
    TITLE_DECISION_BASE,
    BadgeKind,
    ChainVerdict,
    Missing,
    Progress,
    PromotionVerdict,
    TitleRule,
    make_badge_code,
    make_title_code,
    promotion_verdict,
    read_badge_code,
    requirements_missing,
    rules_from_mapping,
    within_sponsor_cap,
)
from cogno_praxis.league.promotion import MAX_TITLE, ORIGIN_MEMBER, ORIGIN_TEAM


def badge(kind=BadgeKind.RULE, value=1, number=1, discipline_id=None):
    return read_badge_code(make_badge_code(hero=7, kind=kind, value=value, number=number,
                                           discipline_id=discipline_id))


# ── within_sponsor_cap: a tie is allowed, a pass is not, the root is the maximum ──────────────
@pytest.mark.parametrize("title, cap, ok", [
    (2, 3, True),    # below the sponsor
    (3, 3, True),    # a tie is allowed
    (4, 3, False),   # a pass is not
    (6, 6, True),    # the root, read as the maximum title
])
def test_within_sponsor_cap(title, cap, ok):
    assert within_sponsor_cap(title, cap) is ok


def test_the_root_is_the_maximum_title():
    assert MAX_TITLE == 6
    assert within_sponsor_cap(MAX_TITLE, MAX_TITLE) is True


@pytest.mark.parametrize("title, cap", [(True, 6), (1, True), (None, 6), (1, None)])
def test_a_non_int_is_never_within_the_cap(title, cap):
    assert within_sponsor_cap(title, cap) is False  # type: ignore[arg-type]


# ── rules_from_mapping ────────────────────────────────────────────────────────────────────────
def test_rules_from_mapping_reads_each_title():
    rules = rules_from_mapping({
        "1": {"courses": 1, "badges": 0},
        "2": {"courses": 1, "badges": 1},
        "4": {"courses": 3, "badges": 2},
    })
    assert rules == {1: TitleRule(1, 0), 2: TitleRule(1, 1), 4: TitleRule(3, 2)}
    # 3, 5 and 6 have no rule → absent → they never pass on their own
    assert 3 not in rules and 5 not in rules and 6 not in rules


def test_rules_from_mapping_drops_the_unreadable_and_clamps_negatives():
    rules = rules_from_mapping({
        "1": {"courses": -2, "badges": 0},   # a negative count is clamped to 0
        "2": {"courses": "x", "badges": 1},  # courses not a number → absent
        "3": "not a mapping",                # not a mapping → absent
        "4": {"courses": True, "badges": 1},  # a bool is not a count → absent
        "5": {"courses": 1, "badges": "y"},  # badges not a number → absent
        "6": {"courses": 1},                 # badges missing → absent
    })
    assert rules == {1: TitleRule(0, 0)}


def test_rules_from_mapping_takes_an_int_key_too_and_a_non_mapping_is_empty():
    assert rules_from_mapping({2: {"courses": 1, "badges": 0}}) == {2: TitleRule(1, 0)}
    assert rules_from_mapping(None) == {}  # type: ignore[arg-type]


# ── requirements_missing: diffs the counts, ignoring the reserved decision band ───────────────
def test_requirements_missing_counts_what_is_left():
    rule = TitleRule(courses=2, badges=2)
    progress = Progress(disciplines=1, badges=(badge(value=1), badge(value=2)))
    assert requirements_missing(rule, progress) == Missing(courses=1, badges=0)


def test_requirements_missing_is_nothing_when_met():
    rule = TitleRule(courses=1, badges=1)
    progress = Progress(disciplines=3, badges=(badge(value=1), badge(value=2)))
    missing = requirements_missing(rule, progress)
    assert missing == Missing(0, 0) and missing.anything is False


def test_requirements_missing_ignores_the_reserved_decision_band():
    # a title code and the hero mark are reserved decisions: they never count as a badge
    rule = TitleRule(courses=0, badges=1)
    title_badge = read_badge_code(make_title_code(hero=7, title=3, number=1))
    hero_badge = badge(kind=BadgeKind.DECISION, value=HERO_DECISION_VALUE)
    reserved_zero = badge(kind=BadgeKind.DECISION, value=TITLE_DECISION_BASE)
    progress = Progress(disciplines=0, badges=(title_badge, hero_badge, reserved_zero))
    assert requirements_missing(rule, progress) == Missing(courses=0, badges=1)
    # one ordinary badge alongside them does satisfy it
    progress = Progress(disciplines=0, badges=(title_badge, badge(value=9)))
    assert requirements_missing(rule, progress).anything is False


def test_requirements_missing_counts_distinct_badges():
    rule = TitleRule(courses=0, badges=2)
    same = (badge(value=5), badge(value=5), badge(value=5))  # three of the same count once
    assert requirements_missing(rule, Progress(0, same)) == Missing(courses=0, badges=1)


# ── promotion_verdict: the table and the order ────────────────────────────────────────────────
MET = Progress(disciplines=3, badges=(badge(value=1), badge(value=2)))
RULE = TitleRule(courses=1, badges=1)


def verdict(**over):
    base = dict(
        current_title=1, target_title=2, origin=ORIGIN_MEMBER, active=True, exited=False,
        chain=ChainVerdict.VALID, sponsor_title=6, rule=RULE, progress=MET,
    )
    base.update(over)
    return promotion_verdict(**base)  # type: ignore[arg-type]


def test_a_met_request_is_ok():
    assert verdict() is PromotionVerdict.OK


def test_an_inactive_or_exited_member_cannot_rise():
    assert verdict(active=False) is PromotionVerdict.INACTIVE
    assert verdict(exited=True) is PromotionVerdict.INACTIVE


def test_an_invalid_chain_blocks_before_the_rest():
    assert verdict(chain=ChainVerdict.UNCONFIRMED) is PromotionVerdict.NO_CHAIN
    assert verdict(chain=ChainVerdict.NO_ROOT) is PromotionVerdict.NO_CHAIN


def test_the_target_must_be_the_next_title():
    assert verdict(current_title=1, target_title=3) is PromotionVerdict.NOT_NEXT
    assert verdict(current_title=2, target_title=2) is PromotionVerdict.NOT_NEXT


@pytest.mark.parametrize("target", [7, 0, -1])
def test_a_target_out_of_range_is_not_next(target):
    assert verdict(current_title=target - 1, target_title=target) is PromotionVerdict.NOT_NEXT


def test_a_member_cannot_open_a_team_only_title():
    assert verdict(current_title=4, target_title=5, sponsor_title=6) is PromotionVerdict.TEAM_ONLY
    assert verdict(current_title=5, target_title=6, sponsor_title=6) is PromotionVerdict.TEAM_ONLY


def test_the_team_opens_a_high_title_and_skips_the_rule():
    # the team vouches for the work: no rule needed, requirements not read
    assert verdict(current_title=4, target_title=5, origin=ORIGIN_TEAM, rule=None,
                   progress=Progress(0, ())) is PromotionVerdict.OK


def test_the_cap_holds_even_for_the_team():
    assert verdict(current_title=3, target_title=4, origin=ORIGIN_TEAM,
                   sponsor_title=3) is PromotionVerdict.CAPPED


def test_a_tie_with_the_sponsor_is_within_the_cap():
    assert verdict(current_title=1, target_title=2, sponsor_title=2) is PromotionVerdict.OK


def test_a_target_above_the_sponsor_is_capped():
    assert verdict(current_title=1, target_title=2, sponsor_title=1) is PromotionVerdict.CAPPED


def test_no_rule_for_the_title_is_no_rule():
    assert verdict(rule=None) is PromotionVerdict.NO_RULE


def test_an_unmet_rule_is_missing():
    assert verdict(progress=Progress(disciplines=0, badges=())) is PromotionVerdict.MISSING


def test_a_bool_title_never_promotes():
    assert verdict(target_title=True) is PromotionVerdict.NOT_NEXT
    assert verdict(current_title=True, target_title=2) is PromotionVerdict.NOT_NEXT


def test_the_order_inactive_before_chain_before_next_before_cap():
    # all four are wrong at once; the first in the order wins
    assert verdict(active=False, chain=ChainVerdict.NO_ROOT, target_title=4,
                   sponsor_title=1) is PromotionVerdict.INACTIVE
    assert verdict(chain=ChainVerdict.NO_ROOT, target_title=4,
                   sponsor_title=1) is PromotionVerdict.NO_CHAIN
    # next before team-only before cap: a non-next team-only target reads as NOT_NEXT first
    assert verdict(current_title=1, target_title=5, sponsor_title=1) is PromotionVerdict.NOT_NEXT


def test_an_unknown_origin_is_treated_as_a_member():
    # an origin that is neither team nor member gets no team privilege: a team-only title is refused
    assert verdict(current_title=4, target_title=5, origin="whoever") is PromotionVerdict.TEAM_ONLY
    # and the rule is still required
    assert verdict(origin="whoever", rule=None) is PromotionVerdict.NO_RULE
