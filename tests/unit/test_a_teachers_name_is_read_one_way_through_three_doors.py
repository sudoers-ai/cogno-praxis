"""A teacher's name is read ONE way by the listing, the estimate and the faculty record.

The coordination asks by the name the turn carries, and that name arrives in several shapes: with
the title an English rewrite puts before it («Professor Belmira Toledano»), or with a word more
than the sheet writes («Belmira Souto Toledano»). The listing had learned both; the estimate and
the faculty record still matched a plain substring, so one name listed two classes, had no record,
and was «no professor matching» when somebody asked what she is owed.

The three doors now ask the same question of every spelling of a person. What each does with two
people is its own: the listing and the record show both, each row with its name, and the estimate
refuses and names them, because one figure cannot be about two people.

The address a calendar is mailed to is NOT one of the doors: it keeps the stricter match.

Every name and address here is invented.
"""
from __future__ import annotations

from datetime import date

import pytest

from cogno_praxis.coordinator import (
    CoordinatorConfig,
    CoordinatorError,
    CoordinatorService,
    InMemorySpreadsheetStore,
    ReadReport,
)
from cogno_praxis.honorifics import QUERY_NAME_TITLES

_SID = "E" * 24
_RULES = (f"SPREADSHEETS:\nTurma DE_01 = {_SID}\n\nTAB_SCHEDULE: \"Secretaria\"\n"
          'RANGE_SCHEDULE: "A1:F110"\nTAB_PROFESSORS: "Docentes"\nCOLUMN_DATE: "Data"\n'
          'COLUMN_PROFESSOR: "Professor"\nCOLUMN_SUBJECT: "Disciplina"\nCOLUMN_TIME: "Hora"\n'
          "HOURS_PER_CLASS: 4\nPAY_RATE_PER_HOUR: 100,00\n")
_SUPERVISOR = {"role": "SUPERVISOR", "identity_label": "Coordenação"}
_BELMIRA = "Belmira Toledano"
_OTHER = "Valdrana Quostral"           # «dra» is inside her name, and she is on every sheet below


def _svc(classes: "list[str]", faculty: "list[tuple[str, str]]") -> CoordinatorService:
    """``classes``: the professor of each November class; ``faculty``: ``(name, e-mail)`` rows."""
    store = InMemorySpreadsheetStore()
    store.put(_SID, "Secretaria", [["Data", "Dia", "Professor", "Disciplina", "Sala", "Hora"]] + [
        [f"{i + 2:02d}/11/2026", "Ter", name, "Redes", "Azul", "19:00"]
        for i, name in enumerate(classes)])
    store.put(_SID, "Docentes", [["Disciplina", "Professor", "E-mail"]] + [
        [f"Disciplina {i}", name, mail] for i, (name, mail) in enumerate(faculty)])
    return CoordinatorService(store, CoordinatorConfig(_RULES), today=lambda: date(2026, 10, 22))


def _listing(svc: CoordinatorService, name: str) -> "list[str]":
    return [e.professor for e in svc.get_professor_schedule(
        professor=name, month="novembro", report=ReadReport(), **_SUPERVISOR)]


def _record(svc: CoordinatorService, name: str) -> "list[str]":
    return [r["professor"] for r in svc.get_professor_info(professor=name, **_SUPERVISOR)]


def _pay(svc: CoordinatorService, name: str) -> "tuple[str, int]":
    est = svc.estimate_professor_pay(professor=name, period="novembro", **_SUPERVISOR)
    return est.professor, int(est.hours) // 4             # HOURS_PER_CLASS


def _one_belmira() -> CoordinatorService:
    return _svc([_BELMIRA, _OTHER, _BELMIRA],
                [(_BELMIRA, "belmira@example.com"), (_OTHER, "valdrana@example.com")])


# ── one person, four ways to write her ───────────────────────────────────────────────────────
@pytest.mark.parametrize("asked", [
    _BELMIRA,                          # the control: the sheet's own spelling
    f"Professor {_BELMIRA}",
    f"Professora {_BELMIRA}",
    "Belmira Souto Toledano",          # one word more than the sheet writes
    "Profa. belmira souto TOLEDANO",
])
def test_the_three_doors_find_the_same_person(asked):
    svc = _one_belmira()
    assert _listing(svc, asked) == [_BELMIRA, _BELMIRA]
    assert _record(svc, asked) == [_BELMIRA]
    assert _pay(svc, asked) == (_BELMIRA, 2)


@pytest.mark.parametrize("asked", [
    "Belmira Souto Toledano", "Belmira Toledano", "Professora Belmira Toledano",
])
def test_one_spelling_named_is_the_whole_person(asked):
    # One e-mail and one name inside the other: one person, two spellings, two rows on the tab.
    full = "Belmira Souto Toledano"
    svc = _svc([full, _BELMIRA, _OTHER],
               [(full, "belmira@example.com"), (_BELMIRA, "belmira@example.com"),
                (_OTHER, "valdrana@example.com")])
    assert _record(svc, asked) == [full, _BELMIRA]
    assert _pay(svc, asked) == (full, 2)


# ── a title is nobody ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("title", sorted(QUERY_NAME_TITLES) + ["Profa.", "Prof. Dr."])
def test_a_title_alone_brings_nobody(title):
    # «dra» is inside «Valdrana», and a cell can carry a title of its own.
    titled = [f"Professora {_BELMIRA}", "Dr. Otelo Brisalvo", "Prof. Nerino Caldasco"]
    svc = _svc([_OTHER, *titled], [(n, "") for n in (_OTHER, *titled)])
    assert _listing(svc, title) == []
    assert _record(svc, title) == []
    with pytest.raises(CoordinatorError, match="^No professor matching"):
        _pay(svc, title)


# ── two people ───────────────────────────────────────────────────────────────────────────────
def test_a_name_two_teachers_could_be_is_asked_about_never_picked():
    # Either sheet spelling could be somebody writing the asked name in fewer words.
    asked, one, two = "Belmira Souto Toledano", "Belmira Souto", "Belmira Toledano"
    svc = _svc([one, two, _OTHER],
               [(one, "um@example.com"), (two, "dois@example.com"), (_OTHER, "")])
    with pytest.raises(CoordinatorError, match="matches 2 professors") as refusal:
        _pay(svc, asked)
    assert one in str(refusal.value) and two in str(refusal.value)
    assert _record(svc, asked) == [one, two]
    assert _listing(svc, asked) == [one, two]


@pytest.mark.parametrize("asked, who", [
    ("Belmira Toledano", "Belmira Toledano"),
    ("Professora Belmira Toledano", "Belmira Toledano"),
    ("Belmira Souto Toledano", "Belmira Souto Toledano"),
    ("Professor Belmira Souto Toledano", "Belmira Souto Toledano"),
])
def test_a_full_name_still_answers_for_its_owner(asked, who):
    # Two DIFFERENT people (two addresses), one name a shorter way to write the other. The refusal
    # says «name one of them», so the full name of each has to be an answer.
    svc = _svc(["Belmira Toledano", "Belmira Souto Toledano", "Belmira Souto Toledano"],
               [("Belmira Toledano", "um@example.com"),
                ("Belmira Souto Toledano", "dois@example.com")])
    assert _pay(svc, asked) == (who, {"Belmira Toledano": 1, "Belmira Souto Toledano": 2}[who])
    assert _record(svc, asked) == [who]


def test_a_full_name_the_sheet_writes_with_a_title_is_still_full():
    svc = _svc(["Prof. Belmira Toledano", "Belmira Souto Toledano"], [])
    assert _pay(svc, "Belmira Toledano") == ("Prof. Belmira Toledano", 1)


def test_a_part_of_two_names_is_still_refused():
    # The control: what the substring already refused stays refused, a full spelling included.
    svc = _svc(["Zilda", "Mazilda Quostral"], [("Zilda", ""), ("Mazilda Quostral", "")])
    with pytest.raises(CoordinatorError, match="matches 2 professors"):
        _pay(svc, "Zilda")


# ── the address a calendar is mailed to does not widen ───────────────────────────────────────
@pytest.mark.parametrize("asked", [f"Professor {_BELMIRA}", "Belmira Souto Toledano"])
def test_the_calendars_destination_keeps_the_stricter_match(asked):
    svc = _one_belmira()
    assert svc.calendar_recipient(professor=asked, **_SUPERVISOR) == ("", "")
    assert svc.calendar_recipient(professor=_BELMIRA, **_SUPERVISOR)[0] == "belmira@example.com"


# ── one call, one read of the tab ────────────────────────────────────────────────────────────
def test_the_record_door_reads_the_tab_once():
    # A second read would report the same unreadable sheet twice under one answer.
    svc, reads = _one_belmira(), []

    def unreadable(sid, tab, rng):
        reads.append(tab)
        raise RuntimeError("no such tab")

    svc.store.read_range = unreadable
    report = ReadReport()
    assert svc.get_professor_info(professor=_BELMIRA, report=report, **_SUPERVISOR) == []
    assert reads == ["Docentes"] and len(report.errors) == 1
