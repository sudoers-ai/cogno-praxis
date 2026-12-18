"""The ``league`` package — the learning league's token reading, code minting and grading.

A student does the work in the companion learning app, which mints a delivery token; the Cogno
reads it, confirms whose it is, mints the codes that open the next level (per student or per
class) and credit coins, and computes the grade. This package is only that arithmetic and
parsing — no database, no network, no model, no registered tool, no stored state or balance.

* :mod:`cogno_praxis.league.keys` — reading a delivery token (treated as text from a stranger),
  the ownership check against a contact's e-mails, and minting/reading the opening and credit
  codes.
* :mod:`cogno_praxis.league.coins` — the coin value of a delivery and the work-credit decision.
* :mod:`cogno_praxis.league.grade` — the work grade and the final grade, with a weight config.
* :mod:`cogno_praxis.league.scan` — finding a token in a raw message and reading an A–D answer.
* :mod:`cogno_praxis.league.sponsor` — the sponsor-chain rules and the gates they open.
* :mod:`cogno_praxis.league.registry` — the public-registry rules, the minor bands and exit states.
* :mod:`cogno_praxis.league.promotion` — the title-promotion rules: the per-title requirement, the
  sponsor ceiling and the one verdict that grants a title.
"""

from cogno_praxis.league.coins import (
    HINTS_CAP,
    CoinEntry,
    CoinResult,
    WorkCredit,
    coin_credit,
    coin_value,
    new_credit,
)
from cogno_praxis.league.entry import (
    ENTRY_VERSION,
    STATE_ACTIVE,
    STATE_BLOCKED,
    STATE_PENDING_EMAIL,
    EntryDecision,
    EntryOutcome,
    EntryRecord,
    LeaguePolicy,
    batch_due,
    compose_batch,
    decide_entry,
    owner_alert_due,
    policy_from_mapping,
    release_waitlist,
    remaining_today,
    send_allowance,
)
from cogno_praxis.league.scan import Token, find_tokens, parse_choice
from cogno_praxis.league.grade import (
    GradeConfig,
    GradePart,
    Participation,
    PartScore,
    QuestionResult,
    Rubric,
    WorkGrade,
    final_grade,
    grade_work,
    round_grade,
)
from cogno_praxis.league.keys import (
    BadgeCode,
    BadgeKind,
    CALL_IDS,
    Certificate,
    HERO_DECISION_VALUE,
    LEVEL_BY_LETTER,
    LEVELS,
    TITLE_DECISION_BASE,
    CallRecord,
    CreditCode,
    CreditKind,
    DeliveryKey,
    LeagueKeyError,
    OpeningCode,
    OpeningRef,
    OwnerMatch,
    Reason,
    StepRecord,
    badge_phrase_checksum,
    check_owner,
    discipline_token,
    email_token,
    hero_code,
    is_hero_code,
    is_reserved_decision,
    make_badge_code,
    make_credit_code,
    make_hero_code,
    make_league_credit_code,
    make_opening_code,
    make_title_code,
    normalize_email,
    read_badge_code,
    read_certificate,
    read_credit_code,
    read_delivery,
    read_hero_code,
    read_opening_code,
    steps_checksum,
    title_of_code,
)
from cogno_praxis.league.promotion import (
    MAX_TITLE,
    ORIGIN_MEMBER,
    ORIGIN_TEAM,
    TEAM_OPENS_FROM,
    Missing,
    Progress,
    PromotionVerdict,
    TitleRule,
    promotion_verdict,
    requirements_missing,
    rules_from_mapping,
    within_sponsor_cap,
)
from cogno_praxis.league.sponsor import (
    MAX_SPONSOR_HOPS,
    ChainVerdict,
    SponsorLink,
    SponsorWrite,
    chain_verdict,
    hero_allowed,
    second_level_allowed,
    sponsor_write,
)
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
    RegistryEntry,
    exit_state,
    hero_seal,
    is_minor_band,
    listing_allowed,
    registry_entries,
)

__all__ = [
    "ENTRY_VERSION",
    "STATE_ACTIVE",
    "STATE_BLOCKED",
    "STATE_PENDING_EMAIL",
    "EntryDecision",
    "EntryOutcome",
    "EntryRecord",
    "LeaguePolicy",
    "batch_due",
    "compose_batch",
    "decide_entry",
    "owner_alert_due",
    "policy_from_mapping",
    "release_waitlist",
    "remaining_today",
    "send_allowance",
    "CALL_IDS", "LEVELS", "LEVEL_BY_LETTER", "CallRecord", "CreditCode", "CreditKind",
    "DeliveryKey", "LeagueKeyError", "OpeningCode", "OpeningRef", "OwnerMatch", "Reason",
    "StepRecord", "check_owner", "discipline_token", "email_token", "make_credit_code",
    "make_opening_code", "normalize_email", "read_credit_code", "read_delivery",
    "read_opening_code", "steps_checksum",
    "BadgeCode", "BadgeKind", "Certificate", "HERO_DECISION_VALUE", "badge_phrase_checksum",
    "hero_code", "read_hero_code", "make_badge_code", "read_badge_code", "read_certificate",
    "make_hero_code", "is_hero_code",
    "TITLE_DECISION_BASE", "make_title_code", "title_of_code", "is_reserved_decision",
    "make_league_credit_code",
    "MAX_TITLE", "TEAM_OPENS_FROM", "ORIGIN_MEMBER", "ORIGIN_TEAM", "TitleRule",
    "rules_from_mapping", "Progress", "Missing", "requirements_missing", "within_sponsor_cap",
    "PromotionVerdict", "promotion_verdict",
    "MAX_SPONSOR_HOPS", "ChainVerdict", "SponsorLink", "SponsorWrite", "chain_verdict",
    "hero_allowed", "second_level_allowed", "sponsor_write",
    "ADULT_BANDS", "MINOR_BANDS", "STATUS_HERO", "STATUS_STUDENT", "EXIT_RETIRED", "EXIT_MISSING",
    "EXIT_MEMORIAL", "EXIT_STATES", "HeroRecord", "RegistryEntry", "hero_seal", "listing_allowed",
    "is_minor_band", "exit_state", "registry_entries",
    "HINTS_CAP", "CoinEntry", "CoinResult", "WorkCredit", "coin_credit", "coin_value",
    "new_credit",
    "Token", "find_tokens", "parse_choice",
    "GradeConfig", "GradePart", "Participation", "PartScore", "QuestionResult", "Rubric",
    "WorkGrade", "final_grade", "grade_work", "round_grade",
]
