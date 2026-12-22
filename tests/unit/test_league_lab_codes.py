"""The machine certificate (version 3), the student-file certificate (version 4) and the pair
seal (``DUPLA-``).

These vectors are the companion app's OWN output, pasted verbatim and frozen here: certificates
and pair seals produced by the app's encoder for invented people. This repository is public, so
only the opaque codes travel — never a name or an e-mail. The expected heroes are derived from
the public ``LIGA-`` hero codes and the expected discipline from :func:`discipline_token`, so the
reader is checked against the app, not against a copy of its arithmetic in the test.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league import (
    LeagueKeyError,
    PairSeal,
    Reason,
    discipline_token,
    find_tokens,
    read_certificate,
    read_hero_code,
    read_pair_seal,
)
from cogno_praxis.league.keys import (
    EPOCH,
    _ALPHABET,
    _crc16,
    _encode_fixed,
    _PAIR_FIELDS,
)

# ── the invented people, by their public hero codes ──────────────────────────────────────────
STUDENT = read_hero_code("LIGA-ESYJ7T")
MACHINE = read_hero_code("LIGA-AT9DRT")
OTHER = read_hero_code("LIGA-KNR68N")
DAY = dt.date(2027, 5, 3)
# All of the vectors below are of this discipline (one of the four free courses).
DISC = discipline_token("jornada_primeiros_passos")

# The four free courses and their discipline tokens, exactly as the app packs them.
COURSE_DISCIPLINES = {
    "jornada_primeiros_passos": 589204,
    "jornada_sql_do_zero": 435245,
    "jornada_python_do_zero": 969963,
    "jornada_linux_do_zero": 838870,
}


# ── certificate versions 3 (machine) and 4 (student file) ─────────────────────────────────────
@pytest.mark.parametrize("code, version, hero", [
    ("CERT-AT9DRT-E7XJ-G3SX-2NW", 3, MACHINE),   # the machine certificate
    ("CERT-ESYJ7T-J7XJ-G3SX-WTR", 4, STUDENT),   # the student-file certificate
    ("CERT-KNR68N-J7XJ-G3SZ-SDC", 4, OTHER),     # a version 4 of another student
    ("CERT-ESYJ7T-67XJ-G3SW-DJG", 1, STUDENT),   # version 1 still reads as before
])
def test_a_discipline_certificate_reads_its_discipline(code, version, hero):
    c = read_certificate(code)
    assert c.version == version
    assert c.hero == hero
    assert c.discipline_token == DISC
    assert c.closed_on == DAY
    assert c.title is None and c.age_band is None


def test_a_version_2_certificate_is_still_a_title_not_a_discipline():
    c = read_certificate("CERT-ESYJ7T-8000-03SY-JS4")
    assert c.version == 2
    assert c.discipline_token is None
    assert (c.title, c.age_band) == (0, 0)
    assert c.hero == STUDENT and c.closed_on == DAY


@pytest.mark.parametrize("code", [
    "CERT-AT9DRT-E7XJ-G3SA-2NW",   # version 3, one letter changed
    "CERT-ESYJ7T-J7XJ-G3SA-WTR",   # version 4, one letter changed
])
def test_a_tampered_discipline_certificate_is_refused(code):
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(code)
    assert e.value.reason is Reason.CORRUPT


def test_discipline_token_matches_the_four_free_courses():
    for course, token in COURSE_DISCIPLINES.items():
        assert discipline_token(course) == token


# ── versions 5..7 are an unknown version ──────────────────────────────────────────────────────
def _cert(hero: int, field: int, day: int, version: int) -> str:
    """The app's certificate writer, written again — six characters of hero, then eleven for the
    rest and the CRC — so a version this reader must refuse can be built here."""
    rest = (version << 34) | (field << 14) | day
    tail = ((rest << 16) | _crc16("CERT", (hero << 37) | rest, 67)) << 2

    def b32(n: int, count: int) -> str:
        return "".join(_ALPHABET[(n >> (5 * (count - 1 - i))) & 31] for i in range(count))

    h, t = b32(hero, 6), b32(tail, 11)
    return f"CERT-{h}-{t[:4]}-{t[4:8]}-{t[8:]}"


@pytest.mark.parametrize("version", [5, 6, 7])
def test_certificate_versions_five_to_seven_are_unknown(version):
    token = _cert(STUDENT, DISC, (DAY - EPOCH).days, version)
    with pytest.raises(LeagueKeyError) as e:
        read_certificate(token)
    assert e.value.reason is Reason.UNKNOWN_VERSION


# ── the pair seal (``DUPLA-``) ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("code, student, student_cert_version", [
    ("DUPLA-2XKX4FMNMJVHN3YS8G7KRKPR", STUDENT, 2),   # student half is a title (version 2)
    ("DUPLA-2XKX4FMNMJVHN3YS907KQQ9R", STUDENT, 4),   # student half is a file (version 4)
    ("DUPLA-2XKX4FMNMJVHN3YS887KNX58", STUDENT, 1),   # student half is a discipline (version 1)
    ("DUPLA-37BGCHANMJVHN3YS907KST80", OTHER, 4),     # another student, the same machine
])
def test_a_pair_seal_reads_both_members_and_the_shared_discipline(code, student,
                                                                  student_cert_version):
    seal = read_pair_seal(code)
    assert isinstance(seal, PairSeal)
    assert seal.student == student
    assert seal.machine == MACHINE
    assert seal.discipline_token == DISC
    assert seal.student_cert_version == student_cert_version
    assert seal.sealed_on == DAY


@pytest.mark.parametrize("code", [
    "DUPLA-2XKX4FMNMJVHN3YS887ANX58",   # the version 1 seal, one letter changed
    "DUPLA-2XKX4FMNMJVHN3YS8G7ARKPR",   # the version 2 seal, one letter changed
    "DUPLA-2XKX4FMNMJVHN3YS907AQQ9R",   # the version 4 seal, one letter changed
])
def test_a_tampered_pair_seal_is_refused(code):
    with pytest.raises(LeagueKeyError) as e:
        read_pair_seal(code)
    assert e.value.reason is Reason.CORRUPT


@pytest.mark.parametrize("code", [
    "DUPLA-2XKX4FMNMJVHN3YS807KH340",   # student-certificate version 0
    "DUPLA-38P7ZYJF52PGQ3YS805GGWGG",   # another seal, also student-certificate version 0
])
def test_a_pair_seal_with_an_unknown_student_version_is_refused(code):
    with pytest.raises(LeagueKeyError) as e:
        read_pair_seal(code)
    assert e.value.reason is Reason.UNKNOWN_VERSION


def _pair(version: int, student: int, machine: int, student_cert_version: int) -> str:
    """Pack a ``DUPLA-`` seal with the app's own fixed-width mint, so a seal this reader must
    refuse — a seal version it does not know, or a zero member — can be built here with a valid
    checksum (the refusal must come from the rule, not from a mistyped code)."""
    return _encode_fixed("DUPLA", _PAIR_FIELDS, {
        "version": version, "student": student, "machine": machine,
        "discipline_token": DISC, "student_cert_version": student_cert_version,
        "day": (DAY - EPOCH).days})


def test_a_pair_seal_of_an_unknown_seal_version_is_refused():
    # The seal's OWN version (not the student half's) must be 1; a newer app's seal is refused even
    # when its checksum is sound.
    for bad_version in (0, 2, 7):
        with pytest.raises(LeagueKeyError) as e:
            read_pair_seal(_pair(bad_version, STUDENT, MACHINE, 4))
        assert e.value.reason is Reason.UNKNOWN_VERSION


def test_a_pair_seal_with_a_zero_member_is_refused():
    # The class-wide token is hero zero and is never a member, so a zero student or machine is a
    # corrupt seal, not a readable one.
    for student, machine in ((0, MACHINE), (STUDENT, 0), (0, 0)):
        with pytest.raises(LeagueKeyError) as e:
            read_pair_seal(_pair(1, student, machine, 4))
        assert e.value.reason is Reason.CORRUPT


def test_the_pair_seal_reads_in_any_spelling():
    code = "DUPLA-2XKX4FMNMJVHN3YS907KQQ9R"
    for text in (code, code.lower(), code.replace("-", " ").replace("DUPLA ", "DUPLA-"),
                 code.replace("-", "\u2011")):
        seal = read_pair_seal(text)
        assert seal.student == STUDENT and seal.machine == MACHINE


@pytest.mark.parametrize("bad, reason", [
    (None, Reason.NOT_A_CODE), ("", Reason.NOT_A_CODE), ("CERT-1", Reason.NOT_A_CODE),
    ("DUPLA-" + "A" * 9000, Reason.BAD_SIZE), ("DUPLA-ABC", Reason.CORRUPT)])
def test_a_pair_seal_that_is_not_one_is_refused_with_a_reason(bad, reason):
    with pytest.raises(LeagueKeyError) as e:
        read_pair_seal(bad)
    assert e.value.reason is reason


# ── the scanner does NOT find version 3, version 4 or a pair seal in free text ────────────────
@pytest.mark.parametrize("code", [
    "CERT-AT9DRT-E7XJ-G3SX-2NW",        # a valid version 3 certificate
    "CERT-ESYJ7T-J7XJ-G3SX-WTR",        # a valid version 4 certificate
    "DUPLA-2XKX4FMNMJVHN3YS907KQQ9R",   # a valid pair seal
])
def test_the_scanner_never_surfaces_a_machine_file_or_pair_code(code):
    assert find_tokens(code) == ()
    assert find_tokens(f"Olha o meu codigo: {code}, confere?") == ()
