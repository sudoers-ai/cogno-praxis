"""The ``league`` package — the learning league's token reading, code minting and grading.

A student does the work in the companion learning app, which mints a delivery token; the Cogno
reads it, confirms whose it is, mints the codes that open the next level (per student or per
class) and credit coins, and computes the grade. This package is only that arithmetic and
parsing — no database, no network, no model of its own, no registered tool, no balance. What an
engine module writes, sends or asks a model goes through a ledger, a store, a channel or a model the
caller hands it.

* :mod:`cogno_praxis.league.keys` — reading a delivery token (treated as text from a stranger),
  the ownership check against a contact's e-mails, and minting/reading the opening and credit
  codes.
* :mod:`cogno_praxis.league.coins` — the coin value of a delivery and the work-credit decision.
* :mod:`cogno_praxis.league.economy` — the token economy's loan, price, repayment and verdict
  rules, and the catalogue's yield.
* :mod:`cogno_praxis.league.grade` — the work grade and the final grade, with a weight config.
* :mod:`cogno_praxis.league.scan` — finding a token in a raw message, telling an entry from course
  work, and reading an A–D answer.
* :mod:`cogno_praxis.league.names` — what part of a newcomer's name may be repeated in a public room.
* :mod:`cogno_praxis.league.sponsor` — the sponsor-chain rules and the gates they open, and the
  short ``AFIL-`` sponsor code a member hands a newcomer.
* :mod:`cogno_praxis.league.registry` — the public-registry rules, the minor bands and exit states.
* :mod:`cogno_praxis.league.promotion` — the title-promotion rules: the per-title requirement, the
  sponsor ceiling and the one verdict that grants a title.

The engine modules run the league around those codes. They are imported by path and are not
re-exported here, because their verbs only say what they do next to the module's name:

* :mod:`cogno_praxis.league.errors` — the one refusal their validators raise.
* :mod:`cogno_praxis.league.story` — the shape of a story, its versions and its calls.
* :mod:`cogno_praxis.league.narration` — the shape of a narrated scene and its recorded versions.
* :mod:`cogno_praxis.league.rotation` — which parts of a call go out next to a group.
* :mod:`cogno_praxis.league.play` — a story's calls on a schedule.
* :mod:`cogno_praxis.league.private_link` — the link from a room to the private chat.
* :mod:`cogno_praxis.league.exam` — an exam's rules, one person's record of it, the clock and the score.
* :mod:`cogno_praxis.league.lab` — the judging of a practice lab's answers, package and certificates.
* :mod:`cogno_praxis.league.lab_summary` — a practice lab in counts that name nobody.
* :mod:`cogno_praxis.league.book` — the token economy as postings on a ledger the caller supplies.
* :mod:`cogno_praxis.league.records` — what the application stores for a league, and its stored words.
* :mod:`cogno_praxis.league.stores` — the protocols of that storage.
* :mod:`cogno_praxis.league.ports` — the channels, the token book, the clock and the log.
* :mod:`cogno_praxis.league.texts` — which texts there are, and how one is filled.
* :mod:`cogno_praxis.league.phrasebook` — how a value is said inside a sentence.
* :mod:`cogno_praxis.league.pack` — a league's package, read whole or refused.
* :mod:`cogno_praxis.league.check` — the same, from the command line.
* :mod:`cogno_praxis.league.question_bank` — the questions of a course, with the answers kept apart.
* :mod:`cogno_praxis.league.exam_document` — the document of an exam and the draw of an attempt.
* :mod:`cogno_praxis.league.answer_keys` — a store of documents without its answer keys.
* :mod:`cogno_praxis.league.tokens` — the token behind every code, its checks and its store.
* :mod:`cogno_praxis.league.issuer` — the one place a member's own opening code is made.
* :mod:`cogno_praxis.league.path` — the courses in sequence, and which code a member gets next.
* :mod:`cogno_praxis.league.opening` — the levels of a course opened for a class.
* :mod:`cogno_praxis.league.deadline` — the days a member has, and the new round.
* :mod:`cogno_praxis.league.sponsor_codes` — the invitation codes of a sponsor.
* :mod:`cogno_praxis.league.registry_file` — the public file of the registry.
* :mod:`cogno_praxis.league.titles` — a request for a title, and its code.
* :mod:`cogno_praxis.league.animation` — an uploaded animation, checked and made small.
* :mod:`cogno_praxis.league.gallery` — the gallery of a room, one item at a time.
* :mod:`cogno_praxis.league.memory` — the stores of those protocols in memory, and the rules of a row.
* :mod:`cogno_praxis.league.site_lines` — the two lines a sign-up page writes under a certificate.
* :mod:`cogno_praxis.league.rooms` — what a member reads about the room of their title.
* :mod:`cogno_praxis.league.enrollment` — what an entry certificate does for whoever sent it.
* :mod:`cogno_praxis.league.private_chat` — the private answer to a certificate, a link or a request.
* :mod:`cogno_praxis.league.delivery` — a pasted delivery and the question it opens.
* :mod:`cogno_praxis.league.answer` — the letter that closes a question, and what it is worth.
* :mod:`cogno_praxis.league.awards` — a pasted certificate, and the badges of a conversation.
* :mod:`cogno_praxis.league.networks` — the link of a comment: its site, its address and its event.
* :mod:`cogno_praxis.league.profile_badge` — the badge a public profile earns, and the form of a login.
* :mod:`cogno_praxis.league.proof_words` — what a message with no link says of a badge.
* :mod:`cogno_praxis.league.member_accounts` — the accounts a member gives as their own.
* :mod:`cogno_praxis.league.story_question` — which message asks for the question about a story, and when.
* :mod:`cogno_praxis.league.mission_talk` — which message looks like something a member was told to send.
* :mod:`cogno_praxis.league.claim_answers` — the answer of whoever runs a league to a claim that waits.
* :mod:`cogno_praxis.league.path_chat` — what a reply gains when a level or a course opens.
* :mod:`cogno_praxis.league.exam_chat` — an exam as a private conversation.
* :mod:`cogno_praxis.league.grader` — the open answers of an exam, read by a model.
* :mod:`cogno_praxis.league.sponsorship` — what a sponsor and a member settle in private.
* :mod:`cogno_praxis.league.promotion_chat` — going up a title, in conversation.
* :mod:`cogno_praxis.league.economy_chat` — a balance, the protégés and a purchase, in private.
* :mod:`cogno_praxis.league.workers.economy_tick` — what a conversation left undone in the token book.
* :mod:`cogno_praxis.league.workers.deadline_tick` — each step of a deadline, told once.
* :mod:`cogno_praxis.league.workers.room_batch` — the one reply to a room for many certificates.
* :mod:`cogno_praxis.league.workers.packages` — the package of a new member, in private.
* :mod:`cogno_praxis.league.workers.pace` — how many people may be written to first, and when.
* :mod:`cogno_praxis.league.workers.reception` — who joined an entry group with no certificate.
* :mod:`cogno_praxis.league.workers.day_welcome` — one greeting a day for each group.
* :mod:`cogno_praxis.league.workers.waiting_list` — who is told that a room opened.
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
    EntryOpening,
    EntryOutcome,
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
from cogno_praxis.league.economy import (
    DEFAULT_DUE_DAYS,
    DEFAULT_LOAN,
    DEFAULT_MIN_TITLE,
    DEFAULT_PRICE_PCT,
    DEFAULT_REPAY_PCT,
    DEFAULT_RETURN_PCT,
    DEFAULT_YIELD,
    LoanTerms,
    LoanVerdict,
    PurchaseVerdict,
    YieldTable,
    amount_owed,
    capacity,
    course_question_yield,
    course_work_yield,
    free_balance,
    loan_open,
    loan_verdict,
    master_balance,
    price,
    purchase_verdict,
    repayment,
)
from cogno_praxis.league.names import MAX_PUBLIC_NAME, name_from_phrase, public_name
from cogno_praxis.league.scan import (
    Token,
    find_course_tokens,
    find_tokens,
    has_entry_certificate,
    parse_choice,
    token_wakes,
)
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
    PairSeal,
    Reason,
    StatementCode,
    StatementState,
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
    make_statement_code,
    make_title_code,
    normalize_email,
    read_badge_code,
    read_certificate,
    read_credit_code,
    read_pair_seal,
    read_delivery,
    read_hero_code,
    read_opening_code,
    read_statement_code,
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
    SPONSOR_CODE_PREFIX,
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
    "EntryOpening",
    "EntryOutcome",
    "EntryRecord",
    "LeaguePolicy",
    "batch_due",
    "compose_batch",
    "decide_entry",
    "entry_enabled",
    "entry_opening_from_mapping",
    "owner_alert_due",
    "policy_from_mapping",
    "release_waitlist",
    "remaining_today",
    "send_allowance",
    "CALL_IDS", "LEVELS", "LEVEL_BY_LETTER", "CallRecord", "CreditCode", "CreditKind",
    "DeliveryKey", "LeagueKeyError", "OpeningCode", "OpeningRef", "OwnerMatch", "Reason",
    "StatementCode", "StatementState", "StepRecord", "check_owner", "discipline_token",
    "email_token", "make_credit_code", "make_opening_code", "make_statement_code",
    "normalize_email", "read_credit_code", "read_delivery", "read_opening_code",
    "read_statement_code", "steps_checksum",
    "BadgeCode", "BadgeKind", "Certificate", "HERO_DECISION_VALUE", "badge_phrase_checksum",
    "hero_code", "read_hero_code", "make_badge_code", "read_badge_code", "read_certificate",
    "make_hero_code", "is_hero_code", "PairSeal", "read_pair_seal",
    "TITLE_DECISION_BASE", "make_title_code", "title_of_code", "is_reserved_decision",
    "make_league_credit_code",
    "MAX_TITLE", "TEAM_OPENS_FROM", "ORIGIN_MEMBER", "ORIGIN_TEAM", "TitleRule",
    "rules_from_mapping", "Progress", "Missing", "requirements_missing", "within_sponsor_cap",
    "PromotionVerdict", "promotion_verdict",
    "MAX_SPONSOR_HOPS", "SPONSOR_CODE_PREFIX", "ChainVerdict", "SponsorLink", "SponsorWrite",
    "chain_verdict", "hero_allowed", "make_sponsor_code", "read_sponsor_code",
    "second_level_allowed", "sponsor_write",
    "ADULT_BANDS", "MINOR_BANDS", "STATUS_HERO", "STATUS_STUDENT", "EXIT_RETIRED", "EXIT_MISSING",
    "EXIT_MEMORIAL", "EXIT_STATES", "HeroRecord", "RegistryEntry", "hero_seal", "listing_allowed",
    "is_minor_band", "exit_state", "registry_entries",
    "HINTS_CAP", "CoinEntry", "CoinResult", "WorkCredit", "coin_credit", "coin_value",
    "new_credit",
    "DEFAULT_DUE_DAYS", "DEFAULT_LOAN", "DEFAULT_MIN_TITLE", "DEFAULT_PRICE_PCT",
    "DEFAULT_REPAY_PCT", "DEFAULT_RETURN_PCT", "DEFAULT_YIELD", "LoanTerms", "LoanVerdict",
    "PurchaseVerdict", "YieldTable", "amount_owed", "capacity", "course_question_yield",
    "course_work_yield", "free_balance", "loan_open", "loan_verdict", "master_balance",
    "price", "purchase_verdict", "repayment",
    "MAX_PUBLIC_NAME", "name_from_phrase", "public_name",
    "Token", "find_course_tokens", "find_tokens", "has_entry_certificate", "parse_choice",
    "token_wakes",
    "GradeConfig", "GradePart", "Participation", "PartScore", "QuestionResult", "Rubric",
    "WorkGrade", "final_grade", "grade_work", "round_grade",
]
