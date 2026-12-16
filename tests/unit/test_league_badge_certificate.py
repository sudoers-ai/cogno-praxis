"""League badge codes (``BRASAO-``) and certificate tokens (``CERT-``). The certificate writer below
repeats the app's layout, because the library only reads them; the people are invented."""

from __future__ import annotations

import datetime as dt
import random

import pytest

from cogno_praxis.league import (
    BadgeKind,
    LeagueKeyError,
    Reason,
    badge_phrase_checksum,
    discipline_token,
    email_token,
    find_tokens,
    hero_code,
    make_badge_code,
    read_badge_code,
    read_certificate,
)
from cogno_praxis.league.keys import _ALPHABET, _crc16

EMAIL = "ana@example.com"
COURSE = "track_one"


def certificate(hero: int, course: str = COURSE, day: int = 349, version: int = 1) -> str:
    """The app's writer, written again: 6 characters of hero, then 11 for the rest and the CRC."""
    rest = (version << 34) | (discipline_token(course) << 14) | day
    tail = ((rest << 16) | _crc16("CERT", (hero << 37) | rest, 67)) << 2

    def b32(n, count):
        return "".join(_ALPHABET[(n >> (5 * (count - 1 - i))) & 31] for i in range(count))

    h, t = b32(hero, 6), b32(tail, 11)
    return f"CERT-{h}-{t[:4]}-{t[4:8]}-{t[8:]}"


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
