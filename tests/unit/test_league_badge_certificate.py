"""League badge codes (``BRASAO-``) and certificate tokens (``CERT-``). The certificate writer below
repeats the app's layout, because the library only reads them; the people are invented."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from cogno_praxis.league import (
    HERO_DECISION_VALUE,
    BadgeKind,
    LeagueKeyError,
    Reason,
    badge_phrase_checksum,
    discipline_token,
    email_token,
    find_tokens,
    hero_code,
    is_hero_code,
    make_badge_code,
    make_hero_code,
    read_badge_code,
    read_certificate,
    read_hero_code,
)
from cogno_praxis.league.keys import EPOCH, _ALPHABET, _crc16

EMAIL = "ana@example.com"
COURSE = "track_one"


def _cert_from_field(hero: int, field: int, day: int, version: int) -> str:
    rest = (version << 34) | (field << 14) | day
    tail = ((rest << 16) | _crc16("CERT", (hero << 37) | rest, 67)) << 2

    def b32(n, count):
        return "".join(_ALPHABET[(n >> (5 * (count - 1 - i))) & 31] for i in range(count))

    h, t = b32(hero, 6), b32(tail, 11)
    return f"CERT-{h}-{t[:4]}-{t[4:8]}-{t[8:]}"


def certificate(hero: int, course: str = COURSE, day: int = 349, version: int = 1) -> str:
    """The app's writer, written again: 6 characters of hero, then 11 for the rest and the CRC."""
    return _cert_from_field(hero, discipline_token(course), day, version)


def certificate_v2(hero: int, title: int = 0, age_band: int = 0, reserved: int = 0,
                   day: int = 349) -> str:
    """The app's version-2 writer: the 20-bit field is title | age band | 12 reserved bits."""
    field = (title << 15) | (age_band << 12) | reserved
    return _cert_from_field(hero, field, day, version=2)


def test_a_badge_code_round_trips():
    code = make_badge_code(hero=email_token(EMAIL), kind=BadgeKind.RULE, value=7, number=123)
    assert code.startswith("BRASAO-") and len(code) == len("BRASAO-") + 26
    b = read_badge_code(code)
    assert (b.email_token, b.kind, b.value, b.number) == (email_token(EMAIL), BadgeKind.RULE, 7, 123)
    assert (b.discipline_token, b.level, b.phrase) == (0, "beginner", 0)


def test_a_badge_of_one_discipline_with_a_sentence():
    code = make_badge_code(hero=5, kind=BadgeKind.DECISION, value=2, number=9,
                           discipline_id=COURSE, level="senior", phrase="  Bela \n aula ")
    b = read_badge_code(code)
    assert b.discipline_token == discipline_token(COURSE) and b.level == "senior"
    assert b.phrase == badge_phrase_checksum("Bela aula") != 0
    assert badge_phrase_checksum("") == 0 == badge_phrase_checksum("   ")


def test_a_badge_never_belongs_to_nobody():
    with pytest.raises(ValueError):
        make_badge_code(hero=0, kind=BadgeKind.RULE, value=7, number=1)
    with pytest.raises(ValueError):
        make_badge_code(hero=1, kind=BadgeKind.RULE, value=1 << 14, number=1)


# ── fixed vectors: the four existing kinds do not move a byte ────────────────────────────────
# Pinned strings for a fixed synthetic (hero, value, number). The hero code is minted as a
# reserved DECISION value and MUST NOT disturb these.
_FIXED_HERO, _FIXED_NUMBER = 424242, 99
_BADGE_VECTORS = {
    BadgeKind.RESILIENCE: "BRASAO-200SWK40000001R001HG002HR0",
    BadgeKind.RULE: "BRASAO-200SWK40000401R001HG0014Q4",
    BadgeKind.DECISION: "BRASAO-200SWK40000801R001HG005V68",
    BadgeKind.BORDER: "BRASAO-200SWK40000C01R001HG006E9C",
}


@pytest.mark.parametrize("kind, expected", list(_BADGE_VECTORS.items()))
def test_the_four_badge_kinds_keep_their_bytes(kind, expected):
    assert make_badge_code(hero=_FIXED_HERO, kind=kind, value=7, number=_FIXED_NUMBER) == expected


# ── the hero code: a reserved DECISION badge, no new wire format ──────────────────────────────
def test_the_hero_code_is_a_decision_badge_with_the_reserved_value():
    assert HERO_DECISION_VALUE == (1 << 14) - 1 == 16383
    code = make_hero_code(hero=email_token(EMAIL), number=5)
    b = read_badge_code(code)
    assert b.kind is BadgeKind.DECISION
    assert b.discipline_token == 0  # no discipline
    assert b.value == HERO_DECISION_VALUE
    assert b.email_token == email_token(EMAIL) and b.number == 5
    assert is_hero_code(b) is True


def test_make_hero_code_is_byte_for_byte_a_direct_decision_badge():
    hero, number = email_token(EMAIL), 5
    direct = make_badge_code(hero=hero, kind=BadgeKind.DECISION, value=HERO_DECISION_VALUE,
                             number=number)
    assert make_hero_code(hero=hero, number=number) == direct
    assert is_hero_code(read_badge_code(direct)) is True


def test_the_cross_implementation_hero_vector():
    # A fixed example produced by the other implementation that reads these codes (checked by
    # hand that it matches). Only the two strings — no e-mail, no name.
    hero = read_hero_code("LIGA-8BPECK")
    text = "BRASAO-2GQCWS60000BZZR0000G0068AR"
    b = read_badge_code(text)
    assert b.version == 1
    assert b.kind is BadgeKind.DECISION
    assert b.discipline_token == 0            # no discipline
    assert b.level == "beginner"              # the initial level
    assert b.value == HERO_DECISION_VALUE
    assert b.number == 1
    assert b.phrase == 0                      # no sentence
    assert b.email_token == hero
    assert is_hero_code(b) is True
    assert make_hero_code(hero=hero, number=1) == text


def test_an_ordinary_decision_badge_is_not_a_hero_code():
    ordinary = read_badge_code(make_badge_code(hero=7, kind=BadgeKind.DECISION, value=3, number=1))
    assert is_hero_code(ordinary) is False


def test_a_decision_badge_with_the_reserved_value_but_a_discipline_is_not_a_hero_code():
    # the hero code has NO discipline; the reserved value on a discipline badge is not one
    with_disc = read_badge_code(make_badge_code(
        hero=7, kind=BadgeKind.DECISION, value=HERO_DECISION_VALUE, number=1, discipline_id=COURSE))
    assert is_hero_code(with_disc) is False


@pytest.mark.parametrize("kind", [BadgeKind.RESILIENCE, BadgeKind.RULE, BadgeKind.BORDER])
def test_another_kind_with_the_reserved_value_is_not_a_hero_code(kind):
    other = read_badge_code(make_badge_code(hero=7, kind=kind, value=HERO_DECISION_VALUE, number=1))
    assert is_hero_code(other) is False


def test_a_changed_letter_breaks_a_badge():
    code = make_badge_code(hero=77, kind=BadgeKind.RULE, value=8, number=1)
    broken = code[:-5] + ("0" if code[-5] != "0" else "1") + code[-4:]
    with pytest.raises(LeagueKeyError) as e:
        read_badge_code(broken)
    assert e.value.reason is Reason.CORRUPT


def test_a_certificate_is_read_in_any_spelling():
    hero = email_token(EMAIL)
    token = certificate(hero)
    for text in (token, token.lower(), token.replace("-", " ").replace("CERT ", "CERT-"),
                 token.replace("-", "‑"), token.replace("0", "O").replace("1", "l")):
        c = read_certificate(text)
        assert (c.hero, c.discipline_token) == (hero, discipline_token(COURSE))
        assert c.closed_on == dt.date(2026, 12, 16)
    assert token[5:11] == hero_code(hero)[5:]


@pytest.mark.parametrize("bad, reason", [
    (None, Reason.NOT_A_CODE), ("", Reason.NOT_A_CODE), ("OS-1", Reason.NOT_A_CODE),
    ("CERT-ABC", Reason.BAD_SIZE), ("CERT-" + "A" * 9000, Reason.BAD_SIZE),
    ("CERT-" + "U" * 17, Reason.CORRUPT), (certificate(0), Reason.CORRUPT),
    (certificate(5, version=2), Reason.UNKNOWN_VERSION)])
def test_a_certificate_that_is_not_one_is_refused_with_a_reason(bad, reason):
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(bad)
    assert e.value.reason is reason


def test_every_single_letter_change_in_a_certificate_is_caught():
    token = certificate(email_token(EMAIL)).replace("-", "")[4:]
    for i, ch in enumerate(token):
        for other in _ALPHABET:
            if other == ch:
                continue
            with pytest.raises(LeagueKeyError):
                read_certificate("CERT-" + token[:i] + other + token[i + 1:])


def test_random_text_never_raises_anything_else():
    rng = random.Random(7)
    for _ in range(3000):
        text = "CERT-" + "".join(rng.choice(_ALPHABET + "- uç«") for _ in range(rng.randint(0, 30)))
        try:
            read_certificate(text)
        except LeagueKeyError:
            pass
        find_tokens(text)


def test_the_scanner_finds_a_certificate_inside_a_sentence():
    token = certificate(email_token(EMAIL))
    found = find_tokens(f"Olha o certificado da Ana: {token}, é verdadeiro?")
    assert [(t.kind, t.crc_ok) for t in found] == [("certificate", True)]
    assert read_certificate(found[0].text).hero == email_token(EMAIL)
    broken = token[:-1] + ("0" if token[-1] != "0" else "4")
    assert [(t.kind, t.crc_ok) for t in find_tokens(broken)] == [("certificate", False)]


@pytest.mark.parametrize("prose", [
    "cert-", "o CERT-BR publicou um alerta", "cert-manager instalado no cluster",
    "tirei a CERT-2024 de nuvem", "concert-hall e desert-storm"])
def test_prose_is_never_a_certificate(prose):
    assert find_tokens(prose) == ()


@pytest.mark.parametrize("hero", [0, 1 << 30, -1])
def test_a_hero_code_needs_a_hero(hero):
    with pytest.raises(ValueError):
        hero_code(hero)


# ── version 2: the 20-bit field is a title and an age band, not a discipline ─────────────────────
# The example tokens are BUILT here, from the fixture e-mail and neutral days, with the library's
# own version-2 writer — nothing is a token copied from elsewhere.
V2_CASES = [
    (0, 4, dt.date(2030, 1, 15)),
    (0, 2, dt.date(2030, 3, 12)),
    (3, 4, dt.date(2030, 5, 2)),
]


def _v2(title: int, age_band: int, day: dt.date) -> str:
    return certificate_v2(email_token(EMAIL), title=title, age_band=age_band,
                          day=(day - EPOCH).days)


@pytest.mark.parametrize("title, age_band, day", V2_CASES)
def test_a_version_2_certificate_reads_its_title_and_age_band(title, age_band, day):
    c = read_certificate(_v2(title, age_band, day))
    assert c.version == 2
    assert (c.title, c.age_band, c.closed_on) == (title, age_band, day)
    assert c.discipline_token is None
    assert c.hero == email_token(EMAIL)


def test_a_version_1_certificate_keeps_its_discipline_and_no_title():
    c = read_certificate(certificate(email_token(EMAIL)))
    assert c.version == 1
    assert c.discipline_token == discipline_token(COURSE)
    assert c.title is None and c.age_band is None


def test_the_scanner_finds_a_version_2_certificate_in_a_sentence():
    token = _v2(0, 4, dt.date(2030, 1, 15))
    phrase = f"Entrei no programa como aluno. Meu certificado de aluno: {token}"
    found = find_tokens(phrase)
    assert [(t.kind, t.crc_ok) for t in found] == [("certificate", True)]
    read = read_certificate(found[0].text)
    assert (read.version, read.title, read.age_band) == (2, 0, 4)


def test_hero_zero_with_an_unknown_version_is_unknown_version_not_corrupt():
    # the version is judged before the hero: an unknown version carrying hero zero is
    # UNKNOWN_VERSION, never reported as a corrupt hero of an otherwise unreadable shape.
    # Version 5 is still unknown (1, 3 and 4 carry a discipline; 2 a title; 5..7 are unknown).
    token = _cert_from_field(0, 0, 349, version=5)
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(token)
    assert e.value.reason is Reason.UNKNOWN_VERSION


def test_a_changed_letter_breaks_a_version_2_certificate():
    token = certificate_v2(email_token(EMAIL), title=2, age_band=5)
    assert read_certificate(token).version == 2  # it is sound before the change
    broken = token[:-1] + ("0" if token[-1] != "0" else "4")
    assert [(t.kind, t.crc_ok) for t in find_tokens(broken)] == [("certificate", False)]
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(broken)
    assert e.value.reason is Reason.CORRUPT


def test_a_version_2_certificate_with_a_nonzero_reserved_span_is_refused():
    token = certificate_v2(email_token(EMAIL), title=1, age_band=3, reserved=1)
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(token)
    assert e.value.reason is Reason.UNKNOWN_VERSION


@pytest.mark.parametrize("title", [7, 31])
def test_a_version_2_title_above_the_ceiling_is_refused(title):
    token = certificate_v2(email_token(EMAIL), title=title, age_band=0)
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(token)
    assert e.value.reason is Reason.UNKNOWN_VERSION
