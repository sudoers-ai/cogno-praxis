"""«Ana Souto Vendrim (Ana)»: what stands in the parentheses only chooses among cells that may be hers.

A door that acts on a professor asks when the schedule writes a name short, and the answer comes back
inside ``professor``, beside the name. The text in the parentheses is read off a spreadsheet and typed
by a model, so it is read as an answer to that question and as nothing else: it never brings in
somebody the question was not about.

Each block generates small faculties from a fixed seed: ``her``, the professor asked by her whole
name, ``him``, who shares no word with her, and timetables whose cells collide. Every name and address
here is invented.
"""
from __future__ import annotations

import copy
import random
import re
from datetime import date

import pytest

from cogno_praxis.coordinator import (
    CoordinatorConfig,
    CoordinatorError,
    CoordinatorService,
    InMemorySpreadsheetStore,
    RecordingCalendarSender,
)

_SID = "N" * 24
_CFG = CoordinatorConfig(
    f"SPREADSHEETS:\nTurma DE_01 = {_SID}\n\nTAB_SCHEDULE: \"Secretaria\"\n"
    'RANGE_SCHEDULE: "A1:F110"\nTAB_PROFESSORS: "Docentes"\nCOLUMN_DATE: "Data"\n'
    'COLUMN_PROFESSOR: "Professor"\nCOLUMN_SUBJECT: "Disciplina"\nCOLUMN_STATUS: "Status"\n'
    'FIXED_COLUMNS: "Data, Dia"\nFREE_SLOT_LABELS: "Livre"\nHOURS_PER_CLASS: 4\n'
    "PAY_RATE_PER_HOUR: 100,00\n")
_SUP = {"role": "SUPERVISOR", "identity_label": "Coordenação"}
_DAY, _FREE = "03/11/2026", "20/11/2026"
_HER = (["Ana", "Belmira", "Zilda"], ["Souto", "Edel"], ["Vendrim", "Quostral"])
_HIM = (["Otelo", "Nerino"], ["Quintar", "Osmir"], ["Brisalvo", "Toledano"])
_DOORS = ("pay", "swap", "record", "calendar")


def _one(r, options):
    return options[int(r.random() * len(options))]


def _name(r, words) -> str:
    return " ".join(_one(r, some) for some in words)


def _short(r, name: str) -> str:
    """A way a timetable writes ``name`` in fewer words, its first one always there."""
    first, middle, last = name.split()
    return _one(r, [first, f"{first} {last}", f"{first} {middle}"])


def _svc(cells, tab, subjects=()) -> CoordinatorService:
    """One class per cell, all on one day; the subject says which cell it was."""
    store = InMemorySpreadsheetStore()
    named = [*subjects, *(f"Tema {chr(97 + i) * 3}" for i in range(len(subjects), len(cells)))]
    store.put(_SID, "Secretaria", [["Data", "Dia", "Professor", "Disciplina", "Sala", "Status"]]
              + [[_DAY, "Ter", cell, subject, "Azul", ""] for cell, subject in zip(cells, named)]
              + [[_FREE, "Sex", "", "Livre", "", ""]])
    store.put(_SID, "Docentes", [["Professor", "E-mail"], *map(list, tab)])
    return CoordinatorService(store, _CFG, today=lambda: date(2026, 11, 1))


def _act(svc, door: str, asked: str, **more) -> "set[str]":
    """The subjects of the classes ``door`` acted on for ``professor=asked``."""
    if door == "pay":
        est = svc.estimate_professor_pay(professor=asked, period="novembro", **_SUP)
        return {line.subject for group in est.groups for line in group.lines}
    if door == "swap":
        return {svc.confirm_swap(professor=asked, original_date=_DAY, new_date=_FREE, **_SUP, **more)[0].subject}
    if door == "record":
        return {svc.record_class_response(professor=asked, class_date=_DAY, answer="ACCEPTED",
                                          **_SUP)[0].subject}
    plan = svc.preview_schedule_to_calendar(sender=RecordingCalendarSender(), professor=asked, **_SUP)
    return {event.summary.split(" — ")[0] for event in plan.events}


def _refused(svc, door: str, asked: str, **more) -> str:
    """What the door says instead of acting; no cell of the sheets moves."""
    before = copy.deepcopy(svc.store._sheets)
    with pytest.raises(CoordinatorError) as refusal:
        _act(svc, door, asked, **more)
    assert svc.store._sheets == before
    return str(refusal.value)


def _calls(said: str) -> "list[str]":
    return re.findall(r'professor="([^"]+)"', said)


# ── a cell that names two people is ONE cell ─────────────────────────────────────────────────
@pytest.mark.parametrize("door", _DOORS)
def test_a_yes_about_a_cell_of_two_people_brings_no_class_of_the_other(door):
    r = random.Random(1)
    for _ in range(40):
        her, him = _name(r, _HER), _name(r, _HIM)
        hers, his = _short(r, her), _short(r, him)
        # The figure and the calendar ask about a cell of two people where her name is whole in it.
        there = her if door in ("pay", "calendar") else _one(r, [her, hers])
        both = _one(r, [f"{there}; {his}", f"{his};{there}", f"{his}; {there}; {him}"])
        cells = sorted([both, hers, his, him], key=lambda _cell: r.random())
        subject = {cell: f"Tema {chr(97 + i) * 3}" for i, cell in enumerate(cells)}
        allowed = {subject[both], subject[hers]}

        def fresh():
            return _svc(cells, [(her, "her@example.com"), (him, "him@example.com")])

        said = _refused(fresh(), door, her)
        assert f'"{both}"' in said                           # the cell as the sheet writes it
        yes = _calls(said)[0]
        if door in ("pay", "calendar"):
            assert _act(fresh(), door, yes) == allowed
            continue
        # Two classes on the day, and both may be hers: which one is asked, and his is not listed.
        which = _refused(fresh(), door, yes)
        assert all(s in which for s in allowed) and subject[his] not in which and subject[him] not in which


# ── «Ana Vendrim (Ana Vendrim)»: her own name is always an answer ────────────────────────────
_TITLED = ["Me.", "Dra.", "Profa.", "Prof.ª", "Professora", "Esp.", "Prof. Dr."]


@pytest.mark.parametrize("door", _DOORS)
def test_the_no_a_question_proposes_works_where_the_sheets_write_a_title(door):
    r = random.Random(4)
    for _ in range(24):
        her, title = _name(r, _HER), _one(r, _TITLED)
        full, both = f"{title} {her}", f"{her} / {_name(r, _HIM)}"
        plain = r.random() < .5                                # some of her classes with no title
        cells = [full, both, *([her] if plain else [])]
        whole = {"Tema aaa", *(["Tema ccc"] if plain else [])}
        asked = _one(r, [her, her.upper(), full])
        if door in ("pay", "calendar"):
            tab = [(full, "her@example.com")]
            said = _refused(_svc(cells, tab), door, asked)
            yes, no = _calls(said)
            assert _act(_svc(cells, tab), door, no) == whole, (no, said)
            assert _act(_svc(cells, tab), door, yes) == whole | {"Tema bbb"}
        else:
            # Two addresses under one name: «it is one person» is said with her own name too.
            tab = [(full, "her@example.com"), (full, "hers@example.com")]
            said = _refused(_svc(cells[:1], tab), door, asked)
            assert _act(_svc(cells[:1], tab), door, _calls(said)[0]) == {"Tema aaa"}, said
