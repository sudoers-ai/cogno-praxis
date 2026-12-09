"""A non-oversight caller sees the rows written with THEIR name — not every name that contains it.

The non-oversight branch of ``CoordinatorService._visible`` pinned the read to the identity label
by a folded SUBSTRING (``_norm(label) in _norm(cell)``), and so did ``get_professor_info``. A name
is not a substring of a person: «ana» is inside «mariana». Measured on the base tree, with an
EMPLOYEE labelled «Zilda» on a sheet holding one class of hers and three of «Mazilda Lopes»:

* ``get_professor_schedule`` → **4 rows** (hers and the other professor's three);
* ``estimate_professor_pay`` (the own-pay door, which reads through the same filter) →
  **16 h · R$ 1.600,00**, where her own is 4 h · R$ 400,00;
* ``get_professor_info`` → both records, and ``professor_email`` → **the other professor's
  address**, which is where a calendar export would have gone;
* the two WRITES behind the same filter — ``record_class_response`` recorded «Recusada» on the
  other professor's class and ``confirm_swap`` moved it onto a free slot.

Every value in this file is the FIXED world; each twin's docstring says what the base answered.
All names and addresses are invented.
"""

from __future__ import annotations

from datetime import date

import pytest

from cogno_praxis.coordinator import (
    CoordinatorAccessError,
    CoordinatorConfig,
    CoordinatorError,
    CoordinatorService,
    InMemorySpreadsheetStore,
)
from cogno_praxis.coordinator.server import build_server
from cogno_praxis.coordinator.service import (
    _LABEL_UNRESOLVED,
    _name_tokens,
    _near_spellings,
    _own_spellings,
)

SID = "A" * 24
_RULES = f"""SPREADSHEETS:
Turma T1 = {SID}

TAB_SCHEDULE: "Secretaria"
RANGE_SCHEDULE: "A1:F110"
TAB_PROFESSORS: "Info"
COLUMN_DATE: "Data"
COLUMN_PROFESSOR: "Professor"
COLUMN_SUBJECT: "Disciplina"
COLUMN_STATUS: "Status"
HOURS_PER_CLASS: 4
PAY_RATE_PER_HOUR: 100,00
"""
_HEADER = ["Data", "Dia", "Professor", "Disciplina", "Sala", "Status"]
_FACULTY_HEADER = ["Professor", "Disciplina", "E-mail"]


def _svc(professors: list[str], *, faculty: "list[list[str]] | None" = None,
         free: bool = False) -> tuple[CoordinatorService, InMemorySpreadsheetStore]:
    """One class a day in October 2026, one row per name in ``professors`` (in order)."""
    rows = [[f"{i + 1:02d}/10/2026", "", p, f"Disciplina {i}", "", ""]
            for i, p in enumerate(professors)]
    if free:
        rows.append(["20/10/2026", "", "", "Livre", "", ""])
    store = InMemorySpreadsheetStore()
    store.put(SID, "Secretaria", [_HEADER] + rows)
    if faculty is not None:
        store.put(SID, "Info", [_FACULTY_HEADER] + faculty)
    svc = CoordinatorService(store, CoordinatorConfig(_RULES), today=lambda: date(2026, 9, 23))
    return svc, store


def _employee(label: str) -> dict[str, str]:
    return {"role": "EMPLOYEE", "identity_label": label}


def _seen(svc: CoordinatorService, label: str) -> list[str]:
    return [e.professor for e in svc.get_professor_schedule(**_employee(label), month="2026-10")]


LEAK = ["Zilda", "Mazilda Lopes", "Mazilda Lopes", "Mazilda Lopes"]


# ── the leak, closed on every door that reads through the filter ────────────────────────

def test_ana_does_not_see_marianas_schedule():
    """Base: ``['Zilda', 'Mazilda Lopes', 'Mazilda Lopes', 'Mazilda Lopes']``."""
    svc, _ = _svc(LEAK)
    assert _seen(svc, "Zilda") == ["Zilda"]


def test_anas_own_pay_does_not_sum_marianas_classes():
    """Base: 16 h · R$ 1.600,00 — one class of hers and three of somebody else's."""
    svc, _ = _svc(LEAK)
    est = svc.estimate_professor_pay(**_employee("Zilda"), period="2026-10")
    assert est.professor == "Zilda"
    assert est.hours == 4
    assert est.base == pytest.approx(400.0)


def test_the_other_professor_still_gets_her_own_pay():
    """Control — the filter narrowed, it did not starve the person whose rows these are."""
    svc, _ = _svc(LEAK)
    est = svc.estimate_professor_pay(**_employee("Mazilda Lopes"), period="2026-10")
    assert (est.hours, est.base) == (12, pytest.approx(1200.0))


def test_ana_gets_her_own_faculty_record_and_address():
    """Base: both records, and ``professor_email`` answered ``mariana@example.com``."""
    faculty = [["Mazilda Lopes", "Calculo", "mariana@example.com"],
               ["Zilda", "Estatistica", "ana@example.com"]]
    svc, _ = _svc(LEAK, faculty=faculty)
    assert [r["professor"] for r in svc.get_professor_info(**_employee("Zilda"))] == ["Zilda"]
    assert svc.professor_email(**_employee("Zilda")) == "ana@example.com"


def test_ana_cannot_decline_or_move_marianas_class():
    """Base: the other professor's 02/10 class was marked «Recusada» and then moved to 20/10."""
    svc, store = _svc(LEAK, free=True)
    before = store.read_range(SID, "Secretaria", "A1:F110")
    with pytest.raises(CoordinatorError, match="No class found"):
        svc.record_class_response(class_date="02/10/2026", answer="DECLINED", **_employee("Zilda"))
    with pytest.raises(CoordinatorError, match="No class found"):
        svc.confirm_swap(professor="", original_date="02/10/2026", new_date="20/10/2026",
                         **_employee("Zilda"))
    assert store.read_range(SID, "Secretaria", "A1:F110") == before


def test_a_shared_family_name_is_not_the_same_person():
    """«Zilda Lopes» is inside «Mazilda Lopes» as a string. Base: 2 rows."""
    svc, _ = _svc(["Zilda Lopes", "Mazilda Lopes"])
    assert _seen(svc, "Zilda Lopes") == ["Zilda Lopes"]


# ── what must keep working ────────────────────────────────────────────────────────────────

def test_a_short_label_sees_the_sheets_fuller_spelling():
    """«Zilda Lopes» ⊂ «Zilda Odete Lopes», first and last name agreeing — hers. The base REFUSED
    this one (a two-word name is not a substring of the three-word one): a gain, not a regression."""
    svc, _ = _svc(["Zilda Odete Lopes", "Mazilda Lopes"])
    assert _seen(svc, "Zilda Lopes") == ["Zilda Odete Lopes"]


def test_accents_and_case_do_not_decide():
    svc, _ = _svc(["João Tavorin"])
    assert _seen(svc, "joao TAVORIN") == ["João Tavorin"]


def test_a_name_somebody_else_could_claim_is_dropped_but_the_exact_one_is_kept():
    """Labelled «Zilda Lopes», on a sheet with «Zilda Odete Lopes» AND «Zilda Isolde Lopes», both
    fuller spellings fit and they are two people: neither is shown, the exact spelling is.
    (The base answered the same here — a two-word name is not a substring of either — so this
    twin guards the SECOND condition of ``_own_spellings``, not the substring.)"""
    svc, _ = _svc(["Zilda Lopes", "Zilda Odete Lopes", "Zilda Isolde Lopes"])
    assert _seen(svc, "Zilda Lopes") == ["Zilda Lopes"]


def test_a_long_label_does_not_take_a_short_row_another_person_fits():
    svc, _ = _svc(["Zilda Lopes", "Zilda Isolde Lopes"])
    with pytest.raises(CoordinatorAccessError, match="does not match any professor"):
        _seen(svc, "Zilda Odete Lopes")                  # no row shown, and the REASON given
    svc, _ = _svc(["Zilda Lopes", "Mazilda Lopes"])
    assert _seen(svc, "Zilda Odete Lopes") == ["Zilda Lopes"]


def test_oversight_is_untouched():
    """The by-name reach of an oversight role is a different rule and did not move."""
    svc, _ = _svc(LEAK)
    rows = svc.get_professor_schedule(role="SUPERVISOR", identity_label="Zilda",
                                      professor="Mazilda", month="2026-10")
    assert [e.professor for e in rows] == ["Mazilda Lopes"] * 3


# ── the whole table, pinned: what the rule accepts and what it refuses ─────────────────────
# (label, sheet spelling, other spellings on the sheet, the caller's own?)
_TABLE = [
    # somebody else's — refused
    ("Zilda", "Mazilda Lopes", ["Zilda"], False),
    ("Zilda Lopes", "Mazilda Lopes", ["Zilda Lopes"], False),
    ("Lopes", "Mazilda Lopes", ["Zilda Lopes"], False),
    ("Odete", "Zilda Odete Lopes", ["Odete"], False),
    ("Rui Mervo", "Rui Mervonza", ["Rui Mervo"], False),
    ("Zilda", "Zilda Tavorin", ["Zilda"], False),
    ("Zilda Lopes", "Zilda Isolde Lopes", ["Zilda Lopes", "Zilda Odete Lopes"], False),
    ("Zilda Odete Lopes", "Zilda Lopes", ["Zilda Odete Lopes", "Zilda Isolde Lopes"], False),
    ("Zilda Odete", "Zilda Odete Mervo", ["Zilda Odete"], False),
    # ...and the same two with the caller's own spelling NOT on the sheet (a professor with no
    # class this term): nothing else on the sheet can veto, so the pairwise rule alone decides.
    ("Zilda", "Zilda Tavorin", [], False),
    ("Zilda Odete", "Zilda Odete Mervo", [], False),
    # the caller's own — accepted
    ("Zilda Lopes", "Zilda Lopes", ["Mazilda Lopes"], True),
    ("Joao Tavorin", "João Tavorin", [], True),
    (" ZILDA  lopes ", "Zilda Lopes", [], True),
    ("Zilda Lopes", "Zilda Odete Lopes", ["Mazilda Lopes"], True),
    ("Zilda Odete Lopes", "Zilda Lopes", ["Mazilda Lopes"], True),
    ("Zilda da Tavorin", "Zilda Tavorin", [], True),
    ("Zilda Lopes", "Zilda Odete Lopes", ["Zilda Lopes"], True),
]
# the caller's own — REFUSED, and counted: each is token for token the shape of a different
# person (the first two mirror the ``Zilda Odete``/``Zilda Odete Mervo`` and ``Zilda``/``Zilda Tavorin``
# rows above), or needs a title list / an initial rule this filter deliberately does not have.
_REFUSED_OWN = [
    ("Zilda Odete", "Zilda Odete Lopes"),
    ("Zilda", "Zilda Lopes"),
    ("Zilda Lopes", "Prof. Zilda Lopes"),
    ("Zilda M. Lopes", "Zilda Odete Lopes"),
]


@pytest.mark.parametrize("label,spelling,others,own", _TABLE)
def test_the_table(label, spelling, others, own):
    assert (_name_tokens(spelling) in _own_spellings(label, [spelling, *others])) is own


@pytest.mark.parametrize("label,spelling", _REFUSED_OWN)
def test_the_refusals_that_cost_a_professor_are_counted(label, spelling):
    assert _own_spellings(label, [spelling]) == set()


def test_the_counts():
    assert (sum(1 for *_, own in _TABLE if not own), sum(1 for *_, own in _TABLE if own),
            len(_REFUSED_OWN)) == (11, 7, 4)


# ── a refusal says WHY: "the label could not be told apart" is not "there are no classes" ──
# Both used to come back as ``No classes found.`` — true in the second world, false in the
# first, where the classes exist and what failed is the identification.

def _listing(svc: CoordinatorService, label: str, **kw: str) -> str:
    fn = build_server(svc)._tool_manager._tools["get_professor_schedule"].fn
    return fn(role="EMPLOYEE", identity_label=label, **kw)


def test_a_label_that_resembles_the_sheet_is_told_why_and_nobody_is_named():
    """P9: «Zilda» on a sheet with «Zilda Lopes» and «Zilda Odete Lopes». Before this, the tool said
    ``No classes found.`` — a false sentence: the classes may be hers."""
    svc, _ = _svc(["Zilda Lopes", "Zilda Odete Lopes"])
    out = _listing(svc, "Zilda", month="2026-10")
    assert _LABEL_UNRESOLVED in out
    assert "No classes found" not in out
    assert "Lopes" not in out and "Odete" not in out      # the other person is never named
    with pytest.raises(CoordinatorAccessError, match="does not match any professor"):
        svc.estimate_professor_pay(**_employee("Zilda"), period="2026-10")


@pytest.mark.parametrize("label,sheet", [
    ("Zilda Odete", ["Zilda Odete Lopes"]),                   # P8
    ("Zilda Lopes", ["Prof. Zilda Lopes"]),                   # P10
    ("Zilda M. Lopes", ["Zilda Odete Lopes"]),                # P11
    ("Zilda Odete Lopes", ["Zilda Lopes", "Zilda Isolde Lopes"]),   # dropped by the guard
])
def test_every_counted_refusal_gets_the_reason(label, sheet):
    svc, _ = _svc(sheet)
    assert _LABEL_UNRESOLVED in _listing(svc, label, month="2026-10")


def test_the_faculty_door_gives_the_same_reason():
    svc, _ = _svc(["Zilda Lopes"], faculty=[["Zilda Lopes", "Calculo", "al@example.com"]])
    with pytest.raises(CoordinatorAccessError) as exc:
        svc.get_professor_info(**_employee("Zilda"))
    assert str(exc.value) == _LABEL_UNRESOLVED and "example.com" not in str(exc.value)


def test_no_classes_in_the_period_is_still_no_classes():
    """Control: the label IS resolved (its own rows exist, in October) and November is empty."""
    svc, _ = _svc(["Zilda Lopes", "Zilda Odete Lopes"])
    out = _listing(svc, "Zilda Lopes", month="2026-11")
    assert "No classes found." in out and _LABEL_UNRESOLVED not in out


def test_a_name_nothing_on_the_sheet_resembles_is_still_no_classes():
    """Control: «Bruno Quirino» resembles nobody — «no classes» is the truth the sheet can tell."""
    svc, _ = _svc(LEAK)
    out = _listing(svc, "Bruno Quirino", month="2026-10")
    assert "No classes found." in out and _LABEL_UNRESOLVED not in out
    assert _near_spellings("Zilda", ["Mazilda Lopes"]) is False        # F1 is not "near" either
