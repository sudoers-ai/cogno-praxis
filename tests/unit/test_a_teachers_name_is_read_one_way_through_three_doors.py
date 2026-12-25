"""A teacher's name is read ONE way by the listing, the estimate and the faculty record.

The coordination asks by the name the turn carries, and that name arrives in several shapes: with
the title an English rewrite puts before it («Professor Belmira Toledano»), or with a word more
than the sheet writes («Belmira Souto Toledano»). The listing had learned both; the estimate and
the faculty record still matched a plain substring, so one name listed two classes, had no record,
and was «no professor matching» when somebody asked what she is owed.

The three doors now find the same people by the same reading. What each does with them is its own:
the listing and the record show rows, each with its name. The estimate is ONE figure, so it answers
only for a name that identifies one person — with two it refuses and names them, and a name that
only resembles somebody's (a word more, a word skipped, a word cut) is a question, never a sum.

The address a calendar is mailed to is NOT one of the doors: it needs the whole name
(`test_a_write_or_a_send_needs_a_whole_name.py`).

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


def _refusal(svc: CoordinatorService, name: str) -> str:
    with pytest.raises(CoordinatorError) as refused:
        _pay(svc, name)
    return str(refused.value)


def _asks(asked: str, candidate: str) -> str:
    """The estimate's question, whole: a model reads this sentence."""
    return (f'No professor matching "{asked}" in the schedule or the faculty records — nothing to '
            f'estimate under that name. Did you mean "{candidate}"? ASK the user, and call again '
            f"with that name only if they confirm it.")


# ── one person, three ways to write her ──────────────────────────────────────────────────────
@pytest.mark.parametrize("asked", [
    _BELMIRA,                          # the control: the sheet's own spelling
    f"Professor {_BELMIRA}",
    f"Professora {_BELMIRA}",
    "Profa. belmira TOLEDANO",
])
def test_the_three_doors_find_the_same_person(asked):
    svc = _one_belmira()
    assert _listing(svc, asked) == [_BELMIRA, _BELMIRA]
    assert _record(svc, asked) == [_BELMIRA]
    assert _pay(svc, asked) == (_BELMIRA, 2)


# ── a name that only resembles hers: the rows are shown, the figure is asked about ───────────
@pytest.mark.parametrize("asked", ["Belmira Souto Toledano", "Profa. belmira souto TOLEDANO"])
def test_a_word_more_than_the_sheet_writes_shows_her_rows_and_asks_before_a_figure(asked):
    svc = _one_belmira()
    assert _listing(svc, asked) == [_BELMIRA, _BELMIRA]
    assert _record(svc, asked) == [_BELMIRA]
    assert _refusal(svc, asked) == _asks(asked, _BELMIRA)
    # The way out of the question: the name it proposes is an answer.
    assert _pay(svc, _BELMIRA) == (_BELMIRA, 2)


@pytest.mark.parametrize("asked", [
    "Quirina Valtor",                  # a word skipped
    "Professora Quirina",              # a title and one word
    "Professora Valtor",
    "irina Osmir",                     # a word cut
])
def test_part_of_a_name_that_is_not_a_run_of_its_words_is_asked_about(asked):
    full = "Quirina Osmir Valtor"
    svc = _svc([full, _OTHER], [(full, ""), (_OTHER, "")])
    assert _refusal(svc, asked) == _asks(asked, full)


@pytest.mark.parametrize("asked", ["Quirina", "Valtor", "Quirina Osmir", "osmir  VALTOR"])
def test_a_part_of_the_only_name_it_fits_lists_the_rows_and_asks_before_a_figure(asked):
    # «Valtor» may be a colleague with that family name whom no sheet carries.
    full = "Quirina Osmir Valtor"
    svc = _svc([full, _OTHER], [(full, ""), (_OTHER, "")])
    assert _refusal(svc, asked) == _asks(" ".join(asked.split()), full)
    assert _record(svc, asked) == [full]
    assert _pay(svc, full) == (full, 1)


def test_another_middle_name_is_another_person():
    # The timetable writes her short, the tab in full: «Quirina Edel Valtor» fits the SHORT
    # spelling only, and that spelling is hers.
    full, short = "Quirina Osmir Valtor", "Quirina Valtor"
    svc = _svc([short, _OTHER, short], [(full, "quirina@example.com"), (_OTHER, "")])
    asked = "Quirina Edel Valtor"
    assert _refusal(svc, asked).startswith(f'No professor matching "{asked}"')
    assert full not in _refusal(svc, asked)
    assert _record(svc, asked) == []
    for hers in (full, short, f"Professora {full}", f"Professora {short}"):
        assert _record(svc, hers) == [full]
    for part in (short, f"Professora {short}"):
        assert _refusal(svc, part) == _asks(part, full)
    for whole in (full, f"Professora {full}"):
        assert _refusal(svc, whole).startswith(f'The schedule writes "{short}", which may be "{whole}"')
        assert _pay(svc, f"{whole} ({short})") == (full, 2)


# ── one's own pay ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", ["SUPERVISOR", "ADMIN", "OWNER", "EMPLOYEE"])
@pytest.mark.parametrize("asked", ["", "Ana"])
def test_ones_own_pay_never_reads_a_name_that_only_contains_ones_own(role, asked):
    # The coordinator is registered as «Ana» and asks what they earn: «ana» is inside «Mariana».
    svc = _svc(["Mariana Quostral", "Mariana Quostral"], [("Mariana Quostral", "")])
    est = svc.estimate_professor_pay(professor=asked, period="novembro", role=role,
                                     identity_label="Ana")
    assert (est.professor, est.hours) == ("Ana", 0)
    # Beside «Ana Vendrim» the registered name could be hers, and names nobody.
    near = _svc(["Mariana Quostral", "Ana Vendrim"], [])
    with pytest.raises(CoordinatorError) as refusal:
        near.estimate_professor_pay(professor=asked, period="novembro", role=role,
                                    identity_label="Ana")
    assert "Your registered name does not match any professor" in str(refusal.value)
    assert "Vendrim" not in str(refusal.value)
    own = _svc(["Mariana Quostral", "Ana Vendrim"], [])
    est = own.estimate_professor_pay(professor=asked and "ana vendrim", period="novembro", role=role,
                                     identity_label="Ana Vendrim")
    assert int(est.hours) // 4 == 1


# ── the spacing of a cell is no part of a name ───────────────────────────────────────────────
_SPACED = ["Belmira  Toledano", "Belmira\tToledano", "Belmira\u00a0Toledano",
           " Belmira \u00a0 Toledano\t", "BELMIRA \t Toledano "]


@pytest.mark.parametrize("cell", _SPACED)
@pytest.mark.parametrize("asked", [_BELMIRA, f"Professora {_BELMIRA}", *_SPACED])
def test_a_cell_spaced_otherwise_is_still_her_and_not_the_longer_name(cell, asked):
    longer = "Belmira Souto Toledano"            # somebody else: the sheet has both
    svc = _svc([longer, cell, longer, _BELMIRA],
               [(cell, "um@example.com"), (longer, "dois@example.com")])
    est = svc.estimate_professor_pay(professor=asked, period="novembro", **_SUPERVISOR)
    assert " ".join(est.professor.split()).casefold() == _BELMIRA.casefold()
    assert int(est.hours) // 4 == 2                       # both ways the timetable spaces her
    assert est.variants == ()                             # a spacing is not another spelling
    assert [" ".join(name.split()).casefold() for name in _record(svc, asked)] == [
        _BELMIRA.casefold()]
    assert _pay(svc, longer) == (longer, 2)


def test_a_part_of_a_name_is_read_in_a_cell_spaced_otherwise():
    svc = _svc(["Belmira  Souto\u00a0 Toledano", _OTHER], [])
    assert len(_listing(svc, "Souto Toledano")) == 1
    assert 'Did you mean "Belmira Souto Toledano"' in _refusal(svc, "Souto Toledano")
    assert _pay(svc, "Belmira Souto Toledano")[1] == 1


def test_a_misspelt_cell_spaced_otherwise_is_still_shown_under_the_declared_name():
    svc = _svc(["Belmira  Toledanno"], [])
    svc.store.put(_SID, "Docentes", [["Disciplina", "Professor", "E-mail"],
                                     ["Redes", "Belmira \u00a0 Toledano", ""]])
    shown = [g.shown_as for g in svc._professor_groups(svc.aggregate(), None) if g.shown_as]
    assert [" ".join(name.split()) for name in shown] == [_BELMIRA]


def test_one_person_spaced_in_two_ways_is_one_block_of_the_faculty():
    svc = _svc(["Belmira  Toledano", _BELMIRA, "Otelo  Brisalvo", "Otelo Brisalvo"],
               [("Belmira\tToledano", "um@example.com"), (_BELMIRA, "")])
    fac = svc.estimate_faculty_pay(period="novembro", **_SUPERVISOR)
    assert [int(e.hours) // 4 for e in fac.estimates] == [2, 2]
    assert [e.maybe_same for e in fac.estimates] == [(), ()]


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


def test_part_of_one_name_is_not_picked_over_another_that_it_shortens():
    # «Quirina Valtor» stands whole inside the first name and shortens the second. It is NEITHER
    # name in full, so standing inside one of them is no ground to choose it.
    one, two = "Quirina Valtor Osmir", "Quirina Edel Valtor"
    svc = _svc([one, two, _OTHER], [(one, ""), (two, ""), (_OTHER, "")])
    said = _refusal(svc, "Quirina Valtor")
    assert '"Quirina Valtor" matches 2 professors' in said and one in said and two in said


def test_a_full_name_the_sheet_writes_with_a_title_is_still_full():
    svc = _svc(["Prof. Belmira Toledano", "Belmira Souto Toledano"], [])
    assert _pay(svc, "Belmira Toledano") == ("Prof. Belmira Toledano", 1)


def test_one_name_under_two_titles_answers_for_the_title_asked():
    svc = _svc([f"Prof. {_BELMIRA}", f"Dra. {_BELMIRA}", f"Dra. {_BELMIRA}"], [])
    assert _pay(svc, f"Dra. {_BELMIRA}") == (f"Dra. {_BELMIRA}", 2)
    assert _refusal(svc, _BELMIRA).startswith(f'"{_BELMIRA}" matches 2 professors')


def test_a_part_of_the_timetables_short_spelling_is_a_part_of_the_declared_name():
    # «Souto Toledano» stands together on the timetable, and not in the name the tab declares.
    declared = "Belmira Souto Maior Toledano"
    svc = _svc(["Belmira Souto Toledano", _OTHER], [(declared, "")])
    assert _refusal(svc, "Souto Toledano") == _asks("Souto Toledano", declared)
    assert "there is no class of theirs to estimate" in _refusal(svc, declared)
    assert _pay(svc, f"{declared} (Belmira Souto Toledano)") == (declared, 1)


@pytest.mark.parametrize("classes, faculty", [
    ([f"Prof. {_BELMIRA}", _BELMIRA], [(_BELMIRA, "um@example.com")]),       # the title on one row only
    ([_BELMIRA, f"Dra. {_BELMIRA}"], [(f"Dra. {_BELMIRA}", "")]),
])
def test_one_name_with_and_without_a_title_is_one_figure(classes, faculty):
    svc = _svc(classes, faculty)
    for asked in (_BELMIRA, next(c for c in classes if c != _BELMIRA)):
        est = svc.estimate_professor_pay(professor=asked, period="novembro", **_SUPERVISOR)
        assert int(est.hours) // 4 == 2
        assert {est.professor, *est.variants} == set(classes) and est.maybe_same == ()


def test_the_same_name_under_another_title_is_no_figure():
    svc = _svc([f"Prof. {_BELMIRA}"], [(f"Prof. {_BELMIRA}", "")])
    assert _refusal(svc, f"Dra. {_BELMIRA}") == _asks(f"Dra. {_BELMIRA}", f"Prof. {_BELMIRA}")


def test_two_addresses_under_one_name_are_no_figure_until_the_caller_says_it_is_one_person():
    svc = _svc([_BELMIRA], [(_BELMIRA, "um@example.com"), (_BELMIRA, "dois@example.com")])
    said = _refusal(svc, _BELMIRA)
    assert said.startswith(f'The professors tab has 2 e-mail addresses for "{_BELMIRA}": ')
    assert f'Nothing was estimated. ASK the user whether it is one person: if it is, call again with ' \
           f'professor="{_BELMIRA} ({_BELMIRA})"' in said
    assert _pay(svc, f"{_BELMIRA} ({_BELMIRA})") == (_BELMIRA, 1)


@pytest.mark.parametrize("cell", [f"{_BELMIRA} / Otelo Brisalvo", f"Dra. {_BELMIRA}", "Belmira"])
def test_a_figure_of_no_classes_is_asked_about_where_a_cell_may_be_hers(cell):
    asked = f"Prof. {_BELMIRA}"
    svc = _svc([cell], [(asked, ""), ("Belmira Quostral", "")])
    assert _refusal(svc, asked).startswith(f'The schedule writes "{cell}", which may be "{asked}"')
    assert _pay(svc, f"{asked} ({cell})") == (asked, 1)


def test_a_question_about_a_short_cell_is_about_the_period_asked():
    svc = _svc([_BELMIRA], [("Belmira Souto Toledano", "")])
    whole = "Belmira Souto Toledano"
    assert _refusal(svc, whole).startswith("The schedule writes")
    est = svc.estimate_professor_pay(professor=whole, period="dezembro", **_SUPERVISOR)
    assert not est.groups and (est.variants, est.maybe_same) == ((), ())


def test_the_refusal_names_everybody_a_part_of_a_name_could_be():
    # Two that contain it, one it shortens; whoever is called just that is not asked about at all.
    names = [f"{_BELMIRA} Souto", "Belmira Quintar Toledano", f"Otelo {_BELMIRA}"]
    assert _refusal(_svc(names, []), _BELMIRA).startswith(
        f'"{_BELMIRA}" matches 3 professors — "{names[1]}", "{names[0]}", "{names[2]}".')
    assert _pay(_svc([_BELMIRA, *names], []), _BELMIRA) == (_BELMIRA, 1)


def test_a_full_name_inside_the_letters_of_another_is_still_full():
    # «zilda» is inside «mazilda», and is no word of hers.
    svc = _svc(["Zilda", "Mazilda Quostral"], [("Zilda", ""), ("Mazilda Quostral", "")])
    assert _pay(svc, "Zilda") == ("Zilda", 1)
    assert _refusal(svc, "ilda").startswith('"ilda" matches 2 professors')


@pytest.mark.parametrize("declared", [True, False])
def test_a_full_name_inside_a_longer_one_is_answered_and_the_question_ends(declared):
    # Whoever was asked «which one?» about «Belmira Toledano» could only answer with that name.
    longer = [f"{_BELMIRA} Souto", f"Otelo {_BELMIRA}"]
    everybody = [_BELMIRA, *longer]
    svc = _svc([*everybody, _BELMIRA], [(name, "") for name in everybody] if declared else [])
    for asked in (_BELMIRA, f"Professora {_BELMIRA}", "belmira  TOLEDANO"):
        assert _pay(svc, asked) == (_BELMIRA, 2)
        assert _record(svc, asked) == ([_BELMIRA] if declared else [])
    assert [_pay(svc, name) for name in longer] == [(name, 1) for name in longer]


def test_one_word_others_carry_is_asked_about_once():
    # «Belmira» is a whole name here, and a first name of two others.
    svc = _svc(["Belmira", _BELMIRA, "Belmira Quostral"], [])
    said = _refusal(svc, "Belmira")
    assert said.startswith('"Belmira" matches 3 professors — "Belmira", "Belmira Quostral", ')
    assert said.endswith(
        ' For the one written exactly "Belmira", call with professor="Belmira (Belmira)".')
    assert _pay(svc, "Belmira (Belmira)") == ("Belmira", 1)


def test_a_name_only_the_timetable_writes_shorter_than_two_declared_ones_is_asked_about():
    one, two = "Belmira Souto Toledano", "Belmira Edel Toledano"
    svc = _svc([_BELMIRA, one, two], [(one, ""), (two, "")])
    said = _refusal(svc, _BELMIRA)
    assert said.startswith(f'"{_BELMIRA}" matches 3 professors — "{two}", "{one}", "{_BELMIRA}".')
    assert f'call with professor="{_BELMIRA} ({_BELMIRA})".' in said
    assert _pay(svc, f"{_BELMIRA} ({_BELMIRA})") == (_BELMIRA, 1)


def test_the_declared_name_it_shortens_is_in_the_question_whatever_its_title():
    svc = _svc([_BELMIRA], [("Prof. Belmira Souto Toledano", "")])
    said = _refusal(svc, _BELMIRA)
    assert said.startswith(
        f'"{_BELMIRA}" matches 2 professors — "{_BELMIRA}", "Prof. Belmira Souto Toledano".')
    assert _pay(svc, f"{_BELMIRA} ({_BELMIRA})") == (_BELMIRA, 1)


def test_one_person_under_two_titles_can_be_said_to_be_one():
    names = [f"Prof. {_BELMIRA}", f"Dra. {_BELMIRA}"]
    svc = _svc(names, [])
    said = _refusal(svc, _BELMIRA)
    assert said.endswith(f' If "{names[1]}" and "{names[0]}" are one person, call with '
                         f'professor="{_BELMIRA} ({names[1]}; {names[0]})".')
    assert _pay(svc, f"{_BELMIRA} ({names[1]}; {names[0]})")[1] == 2


# ── the address a calendar is mailed to needs the whole name ─────────────────────────────────
def test_the_calendars_destination_does_not_read_a_resemblance():
    svc = _one_belmira()
    for whole in (_BELMIRA, f"Professor {_BELMIRA}"):
        assert svc.calendar_recipient(professor=whole, **_SUPERVISOR)[0] == "belmira@example.com"
    with pytest.raises(CoordinatorError, match=f'Did you mean "{_BELMIRA}". Nothing was sent'):
        svc.calendar_recipient(professor="Belmira Souto Toledano", **_SUPERVISOR)


def test_a_label_that_only_resembles_her_name_is_not_her_address():
    # She has no address on the tab, and the registry knows a colleague with a word more. Read as
    # the doors above read a name, the colleague's label would be hers and the calendar would go.
    colleague = [{"label": "Belmira Souto Toledano", "email": "colega@example.com"}]
    svc = _svc([_BELMIRA, _OTHER], [(_BELMIRA, ""), (_OTHER, "")])
    assert svc.calendar_recipient(professor=_BELMIRA, identity_directory=colleague,
                                  **_SUPERVISOR) == ("", "")
    hers = [*colleague, {"label": _BELMIRA, "email": "belmira@example.com"}]
    assert svc.calendar_recipient(professor=_BELMIRA, identity_directory=hers,
                                  **_SUPERVISOR)[0] == "belmira@example.com"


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
