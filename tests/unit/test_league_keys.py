"""Reading the league's tokens — the hard cases first.

The delivery-token encoder lives in ``_league_wire`` (tests only); the opening and credit codes
are minted by the package itself. The point throughout is that the reader accepts what a
conforming app produces and refuses what a forged or broken one does, with a reason from a
closed list and never a bare exception.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league import keys as K
from cogno_praxis.league.keys import (
    EPOCH,
    CreditKind,
    LeagueKeyError,
    OwnerMatch,
    Reason,
    check_owner,
    discipline_token,
    email_token,
    make_credit_code,
    make_opening_code,
    read_credit_code,
    read_delivery,
    read_opening_code,
    steps_checksum,
)
from tests.unit._league_wire import body_bits, encode_delivery, from_bits

STEP_IDS = ("1", "2", "3", "4", "5")


def a_token(**over):
    base = dict(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS, n=5,
                base_day=1000, steps={"1": 0, "2": 5}, calls={"j1": (2, 3, 1, 90)},
                openings={"i": 1, "j": 2}, referred_hero=None)
    base.update(over)
    return encode_delivery(**base)


def read(token, discipline_id="track_one", step_ids=STEP_IDS):
    return read_delivery(token, discipline_id=discipline_id, step_ids=step_ids)


# --------------------------------------------------------------------- opening code (OS)
def test_opening_code_round_trips():
    due = dt.date(2027, 5, 24)
    opened = dt.date(2027, 4, 1)
    mine = make_opening_code(email="ana@example", discipline_id="track_one", level="beginner",
                             opened_on=opened, due_on=due, hours=20, minutes=0, hint_pct=0, number=7)
    assert len(mine) == 34
    code = read_opening_code(mine)
    assert code.level == "beginner" and code.due_on == due and code.opened_on == opened
    assert code.number == 7 and code.for_class is False
    assert code.email_token == email_token("ana@example")
    assert code.discipline_token == discipline_token("track_one")


def test_opening_code_tolerates_chat_noise_and_lookalikes():
    code = make_opening_code(email="ana@example", discipline_id="d", level="junior",
                             opened_on=EPOCH, due_on=dt.date(2027, 1, 10), hours=40, minutes=60,
                             hint_pct=10, number=42)
    assert read_opening_code(" " + code[:6] + "-" + code[6:].lower() + "\n").number == 42


def test_opening_code_rejects_a_changed_character():
    code = make_opening_code(email="ana@example", discipline_id="d", level="senior",
                             opened_on=EPOCH, due_on=dt.date(2027, 1, 10), hours=120, minutes=180,
                             hint_pct=30, number=5)
    flip = "Q" if code[-1] != "Q" else "R"
    with pytest.raises(LeagueKeyError) as err:
        read_opening_code(code[:-1] + flip)
    assert err.value.reason is Reason.CORRUPT


def test_opening_code_rejects_a_non_code():
    with pytest.raises(LeagueKeyError) as err:
        read_opening_code("hello there")
    assert err.value.reason is Reason.NOT_A_CODE


def test_a_class_wide_opening_code_round_trips():
    code = make_opening_code(email=None, discipline_id="track_one", level="beginner",
                             opened_on=EPOCH, due_on=dt.date(2027, 5, 24), hours=20, minutes=0,
                             hint_pct=0, number=9)
    decoded = read_opening_code(code)
    assert decoded.for_class is True and decoded.email_token == 0


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_a_blank_email_is_refused_not_turned_into_a_class_code(blank):
    with pytest.raises(ValueError):
        make_opening_code(email=blank, discipline_id="d", level="beginner", opened_on=EPOCH,
                          due_on=dt.date(2027, 1, 10), hours=20, minutes=0, hint_pct=0, number=1)


# --------------------------------------------------------------------- credit code (CREDITO)
@pytest.mark.parametrize("kind", [CreditKind.WORK, CreditKind.QUESTION, CreditKind.EXTRA])
def test_credit_code_round_trips(kind):
    code = make_credit_code(hero=12345, discipline_id="track_one", level="mid",
                            kind=kind, value=35, number=12)
    credit = read_credit_code(code)
    assert credit.level == "mid" and credit.kind is kind and credit.value == 35
    assert credit.number == 12 and credit.email_token == 12345
    assert credit.discipline_token == discipline_token("track_one")


def test_credit_code_is_minted_from_a_tokens_hero_without_any_email():
    hero = read(a_token()).hero  # the hero read straight off a delivery token
    code = make_credit_code(hero=hero, discipline_id="track_one", level="junior",
                            kind=CreditKind.WORK, value=16383, number=1)
    credit = read_credit_code(code)
    assert credit.email_token == hero and credit.value == 16383


@pytest.mark.parametrize("value", [0, 16384, 100000])
def test_credit_code_rejects_a_value_out_of_range(value):
    with pytest.raises(ValueError):
        make_credit_code(hero=12345, discipline_id="d", level="junior",
                         kind=CreditKind.WORK, value=value, number=1)


@pytest.mark.parametrize("hero", [0, -1, True, 1 << 30, 1 << 40])
def test_credit_code_rejects_a_bad_hero(hero):
    with pytest.raises(ValueError):
        make_credit_code(hero=hero, discipline_id="d", level="junior", kind=CreditKind.WORK,
                         value=10, number=1)


def test_credit_code_rejects_the_reserved_kind_on_mint():
    forged = K._encode_fixed("CREDITO", K._CREDIT_FIELDS, {
        "version": 1, "email_token": email_token("ana@example"),
        "discipline_token": discipline_token("d"), "level": 1, "kind": 3, "value": 10, "number": 3,
    })
    with pytest.raises(LeagueKeyError) as err:
        read_credit_code(forged)
    assert err.value.reason is Reason.CORRUPT


def test_credit_code_read_refuses_a_zero_hero():
    forged = K._encode_fixed("CREDITO", K._CREDIT_FIELDS, {
        "version": 1, "email_token": 0, "discipline_token": discipline_token("d"),
        "level": 1, "kind": 0, "value": 10, "number": 3,
    })
    with pytest.raises(LeagueKeyError) as err:
        read_credit_code(forged)
    assert err.value.reason is Reason.CORRUPT


def test_credit_code_read_refuses_a_zero_value():
    forged = K._encode_fixed("CREDITO", K._CREDIT_FIELDS, {
        "version": 1, "email_token": email_token("ana@example"),
        "discipline_token": discipline_token("d"), "level": 1, "kind": 0, "value": 0, "number": 3,
    })
    with pytest.raises(LeagueKeyError) as err:
        read_credit_code(forged)
    assert err.value.reason is Reason.CORRUPT


def test_credit_code_rejects_a_changed_character():
    code = make_credit_code(hero=12345, discipline_id="d", level="senior",
                            kind=CreditKind.EXTRA, value=60, number=8)
    flip = "Q" if code[-1] != "Q" else "R"
    with pytest.raises(LeagueKeyError) as err:
        read_credit_code(code[:-1] + flip)
    assert err.value.reason is Reason.CORRUPT


# --------------------------------------------------------------------- delivery token: happy
def test_delivery_token_reads_a_conforming_token():
    key = read(a_token())
    assert key.hero == email_token("ana@example")
    assert key.discipline_id == "track_one"
    assert key.base_day == 1000
    assert {s.item_id: s.done for s in key.steps} == {"1": True, "2": True, "3": False, "4": False, "5": False}
    assert key.steps[0].done_on == EPOCH + dt.timedelta(days=1000)
    assert key.steps[1].done_on == EPOCH + dt.timedelta(days=1005)
    j1 = next(c for c in key.calls if c.item_id == "j1")
    assert j1.state == 2 and j1.hints == 1 and j1.minutes == 90
    assert [(o.level_letter, o.number) for o in key.openings] == [("i", 1), ("j", 2)]
    assert key.badge == 0 and key.color == 0


def test_everything_complete_with_a_referral_and_cosmetics():
    token = encode_delivery(
        email="ana@example", discipline_id="track_one", step_ids=STEP_IDS, n=5, base_day=500,
        steps={s: 1 for s in STEP_IDS},
        calls={cid: (2, 2, 3, 61) for cid in K.CALL_IDS},
        openings={"i": 10, "j": 11, "p": 12, "s": 13},
        referred_hero=email_token("friend@example"), badge=5, color=7,
    )
    key = read(token)
    assert all(s.done for s in key.steps)
    assert all(c.state == 2 and c.minutes == 61 and c.hints == 3 for c in key.calls)
    assert key.referred_by == email_token("friend@example")
    assert key.badge == 5 and key.color == 7
    assert len(key.openings) == 4


def test_nothing_done():
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=0)
    key = read(token)
    assert not any(s.done for s in key.steps)
    assert all(c.state == 0 for c in key.calls)
    assert key.openings == () and key.referred_by is None


def test_a_step_done_before_its_code_still_reads():
    # A step is recorded as done though no beginner opening code is referenced.
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=10, steps={"1": 0}, openings={"j": 2})
    key = read(token)
    assert key.steps[0].done is True
    assert [o.level_letter for o in key.openings] == ["j"]  # no "i"


def test_a_resolved_call_without_its_level_code_still_reads():
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=10, calls={"s1": (2, 1, 0, 120)}, openings={})
    key = read(token)
    s1 = next(c for c in key.calls if c.item_id == "s1")
    assert s1.state == 2 and s1.minutes == 120


@pytest.mark.parametrize("minutes", [60, 61, 4095])
def test_minutes_round_trip_at_the_boundary(minutes):
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=0, calls={"j1": (2, 0, 2, minutes)})
    j1 = next(c for c in read(token).calls if c.item_id == "j1")
    assert j1.minutes == minutes and j1.hints == 2


def test_lowercase_hyphens_spaces_and_lookalikes():
    token = a_token()
    body = token[6:].replace("0", "O").replace("1", "I")  # look-alikes the reader folds back
    noisy = "  liga2-" + body[:8] + " - " + body[8:].lower() + "\n"
    assert read(noisy).hero == email_token("ana@example")


# --------------------------------------------------------------------- delivery token: refusals
def test_rejects_a_bad_prefix():
    for bad in ["hello", "LIGA1-AAAA", 12345]:
        with pytest.raises(LeagueKeyError) as err:
            read(bad)
        assert err.value.reason is Reason.BAD_PREFIX


def test_rejects_an_invalid_character():
    token = a_token()
    with pytest.raises(LeagueKeyError) as err:
        read(token[:6] + "U" + token[7:])  # U is not in the Crockford alphabet
    assert err.value.reason is Reason.BAD_CHAR


def test_rejects_a_token_that_is_too_short():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token()[:-10])
    assert err.value.reason in (Reason.BAD_SIZE, Reason.BAD_CRC)


def test_rejects_trailing_characters():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token() + "00000")
    assert err.value.reason is Reason.BAD_SIZE


def test_rejects_an_unknown_version():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token(version=3))
    assert err.value.reason is Reason.UNKNOWN_VERSION


def test_rejects_an_unknown_discipline():
    token = encode_delivery(email="ana@example", discipline_id="another_track", step_ids=STEP_IDS,
                            n=5, base_day=0)
    with pytest.raises(LeagueKeyError) as err:
        read(token, discipline_id="track_one")
    assert err.value.reason is Reason.UNKNOWN_DISCIPLINE


def test_rejects_a_wrong_step_checksum():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token(checksum=(steps_checksum(STEP_IDS) ^ 0xFF)))
    assert err.value.reason is Reason.STEP_CHECKSUM


def test_rejects_more_steps_than_the_catalogue_holds():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token(), step_ids=("1", "2", "3"))  # token claims n=5
    assert err.value.reason is Reason.STEP_CHECKSUM


def test_rejects_an_invalid_call_state():
    with pytest.raises(LeagueKeyError) as err:
        read(a_token(calls={"j1": 3}))
    assert err.value.reason is Reason.BAD_CALL_STATE


def test_rejects_nonzero_padding():
    value, width = body_bits(a_token())
    assert value & 1 == 0  # the padding bit is zero in a clean token
    with pytest.raises(LeagueKeyError) as err:
        read(from_bits(value | 1, width))
    assert err.value.reason is Reason.NONZERO_PADDING


def test_rejects_a_changed_character_via_crc():
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=1000, steps={"1": 0})
    value, width = body_bits(token)
    flipped = value ^ (1 << (width - 1 - 20))  # a bit inside the discipline field
    with pytest.raises(LeagueKeyError) as err:
        read(from_bits(flipped, width))
    assert err.value.reason is Reason.BAD_CRC


def test_every_single_bit_flip_is_refused_or_keeps_the_owner():
    token = a_token()
    owner = read(token).hero
    value, width = body_bits(token)
    for pos in range(width):
        candidate = from_bits(value ^ (1 << pos), width)
        try:
            key = read(candidate)
        except LeagueKeyError:
            continue
        assert key.hero == owner  # a flip that still reads never changes whose token it is


def test_rejects_text_above_the_limit():
    with pytest.raises(LeagueKeyError) as err:
        read("LIGA2-" + "0" * 5000)
    assert err.value.reason is Reason.BAD_SIZE


def test_rejects_an_empty_body():
    with pytest.raises(LeagueKeyError) as err:
        read("LIGA2-")
    assert err.value.reason is Reason.BAD_SIZE


def test_rejects_a_zero_hero():
    token = encode_delivery(hero=0, discipline_id="track_one", step_ids=STEP_IDS, n=5, base_day=0)
    with pytest.raises(LeagueKeyError) as err:
        read(token)
    assert err.value.reason is Reason.ZERO_HERO


def test_a_present_but_zero_referrer_reads_as_none():
    token = encode_delivery(email="ana@example", discipline_id="track_one", step_ids=STEP_IDS,
                            n=5, base_day=0, referred_hero=0)
    assert read(token).referred_by is None


# --------------------------------------------------------------------- ownership
def test_check_owner_matches_one_of_the_contacts_emails():
    hero = email_token("ana@example")
    assert check_owner(hero, ["ana@example"]) is OwnerMatch.MINE
    assert check_owner(hero, ["bruno@example", "ana@example"]) is OwnerMatch.MINE


def test_check_owner_is_case_and_space_insensitive():
    hero = email_token("ana@example")
    assert check_owner(hero, ["  ANA@Example "]) is OwnerMatch.MINE


def test_check_owner_sees_another_person():
    hero = email_token("ana@example")
    assert check_owner(hero, ["bruno@example", "cris@example"]) is OwnerMatch.OTHER


def test_check_owner_cannot_tell_without_emails():
    hero = email_token("ana@example")
    assert check_owner(hero, []) is OwnerMatch.UNKNOWN
    assert check_owner(hero, ["  ", ""]) is OwnerMatch.UNKNOWN
    assert check_owner(hero, None) is OwnerMatch.UNKNOWN


def test_check_owner_takes_a_bare_string_as_one_email():
    hero = email_token("ana@example")
    assert check_owner(hero, "ana@example") is OwnerMatch.MINE
    assert check_owner(hero, "bruno@example") is OwnerMatch.OTHER
    assert check_owner(hero, "   ") is OwnerMatch.UNKNOWN


# ── a personal code minted from the hero code, with no e-mail at hand ────────────────────────────
def _opening(**kw):
    base = dict(email=None, discipline_id="track_x", level="junior",
                opened_on=dt.date(2027, 4, 20), due_on=dt.date(2027, 5, 24), hours=40, minutes=60,
                hint_pct=10, number=9)
    return make_opening_code(**{**base, **kw})


def test_a_code_minted_by_hero_is_the_one_minted_by_email():
    email = "ana@example.com"
    code = _opening(hero=email_token(email))
    assert code == _opening(email=email)
    read = read_opening_code(code)
    assert read.for_class is False and read.email_token == email_token(email)


@pytest.mark.parametrize("hero", [0, -1, 1 << 30, True, "7", 1.0])
def test_a_hero_that_is_not_a_student_is_refused(hero):
    with pytest.raises(ValueError):
        _opening(hero=hero)


def test_email_and_hero_together_are_refused():
    with pytest.raises(ValueError):
        _opening(email="ana@example.com", hero=7)


# ── reading a hero code: the inverse of hero_code ────────────────────────────────────────────
@pytest.mark.parametrize("hero", [1, 2, 42, 1000, (1 << 30) - 1, 777777])
def test_hero_code_round_trips(hero):
    assert K.read_hero_code(K.hero_code(hero)) == hero


def test_read_hero_code_tolerates_lowercase_separators_and_lookalikes():
    hero = 777777
    code = K.hero_code(hero)  # "LIGA-XXXXXX", upper, no I/L/O by construction
    assert K.read_hero_code(code.lower()) == hero
    assert K.read_hero_code("  " + code.replace("-", " - ") + "  ") == hero
    # O reads as 0, I and L read as 1 — a reader's eye confuses them.
    disguised = code.replace("0", "O").replace("1", "I")
    assert K.read_hero_code(disguised) == hero
    assert K.read_hero_code(code.replace("1", "L")) == hero


def test_hero_code_rejects_hero_zero_on_the_write_side():
    with pytest.raises(ValueError):
        K.hero_code(0)


def test_read_hero_code_refuses_hero_zero():
    # Six zero characters decode to hero 0.
    with pytest.raises(LeagueKeyError) as exc:
        K.read_hero_code("LIGA-000000")
    assert exc.value.reason is Reason.ZERO_HERO


def test_read_hero_code_refuses_the_class_hero():
    # The class-wide token IS hero 0; its code is never a member's and is refused the same way.
    class_code = "LIGA-" + "0" * 6
    with pytest.raises(LeagueKeyError) as exc:
        K.read_hero_code(class_code)
    assert exc.value.reason is Reason.ZERO_HERO


@pytest.mark.parametrize("body", ["ABCDE", "ABCDEFG"])  # five and seven characters
def test_read_hero_code_refuses_a_wrong_length(body):
    with pytest.raises(LeagueKeyError) as exc:
        K.read_hero_code("LIGA-" + body)
    assert exc.value.reason is Reason.BAD_SIZE


def test_read_hero_code_refuses_a_non_hero_string():
    with pytest.raises(LeagueKeyError) as exc:
        K.read_hero_code("hello there")
    assert exc.value.reason is Reason.NOT_A_CODE


def test_read_hero_code_refuses_a_non_string():
    with pytest.raises(LeagueKeyError) as exc:
        K.read_hero_code(12345)  # type: ignore[arg-type]
    assert exc.value.reason is Reason.NOT_A_CODE
