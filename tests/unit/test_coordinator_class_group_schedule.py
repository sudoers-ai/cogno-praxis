"""The class-group read — a room's grid, DECLARED COLUMNS ONLY, an EXACT group, no contact detail.

`get_class_group_schedule(turma, month?)` is the schedule a whole room of registered contacts
(students included) may read. Three properties are the reason it exists as its own tool rather
than a flag on `get_professor_schedule`, and all three are pinned here:

* **The turma names EXACTLY ONE configured group, or it refuses.** Unlike the listing's own
  filter (a token RUN, so a bare prefix selects a family), a room's grid is matched by the group
  DESIGNATOR as a whole: «DE_09», «Turma DE_09», «de 09» and «Dé_09» name the one group «Turma
  DE_09» and never its sibling «Turma DE_09 B»; a bare «DE»/«A»/«09» names no single group and is
  refused. The refusal enumerates no other group, and a sibling spreadsheet that could not be read
  is never pinned on this room.
* **No contact detail leaves.** The tenant's sheet may carry any column — this fixture adds an
  «E-mail» and a «Telefone» beside the declared ones — and a secretary may have typed a contact
  INTO a declared cell. The e-mail and the phone never reach the line, in either case.
* **An empty turma is refused.** A group read with no group would be the whole institution's grid
  handed to a room; a blank argument raises rather than widening to it.

All fixtures are synthetic. The e-mail hosts are a SINGLE LABEL with no dot-TLD (`ana@escola`), so
the public-repo real-data sweep has nothing shaped like a live address to catch; the phones are
runs of zeros. Both are invented.
"""

from __future__ import annotations

import asyncio
from datetime import date

from cogno_praxis.coordinator import (
    CoordinatorConfig,
    CoordinatorService,
    InMemorySpreadsheetStore,
)
from cogno_praxis.coordinator.server import build_server, _strip_contact

_RULES = (
    "SPREADSHEETS:\nTurma DE_09 = 1QwErTy-UiOpAsDfGhJkLzXcVbNm45678\n"
    'TAB_SCHEDULE: "Secretaria"\nRANGE_SCHEDULE: "A4:F200"\n'
    'COLUMN_DATE: "Data"\nCOLUMN_PROFESSOR: "Professor"\nCOLUMN_SUBJECT: "Disciplina"\n'
)
_SID = "1QwErTy-UiOpAsDfGhJkLzXcVbNm45678"
_HEADER = ["Data", "Dia", "Professor", "Disciplina", "E-mail", "Telefone"]

#: Invented, and never emitted — the point of the test. A no-dot-TLD host and a zero phone.
_EMAIL = "ana@escola"
_PHONE = "00000-0000"


def _server(rows, today=date(2026, 7, 13)):
    cfg = CoordinatorConfig(_RULES)
    store = InMemorySpreadsheetStore()
    store.put(_SID, "Secretaria", [[""] * 6] * 3 + [_HEADER] + rows)
    svc = CoordinatorService(store, cfg, today=lambda: today)
    return build_server(svc)


def _text(res):
    return "\n".join(b.text for b in res[0] if getattr(b, "type", None) == "text")


def _call(mcp, args):
    async def run():
        return _text(await mcp.call_tool("get_class_group_schedule", args))
    return asyncio.run(run())


# ── the e-mail/phone columns, and the empty/no-match turma ────────────────────────────────

def test_the_email_and_phone_columns_never_reach_the_line():
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE],
        # an UNDATED row carrying the same columns — the one case the listing still renders with
        # every cell; here it must stay declared-columns-only too.
        ["", "", "Ana", "Laboratório", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    # what a room may read: the day, the discipline, and the professor's name
    assert "Redes" in out and "- 20/07 ·" in out and "Professor: Ana" in out
    assert "*Julho de 2026*" in out
    assert "Laboratório" in out            # the undated class is listed too
    # what never leaves: the contact detail beside it in the sheet
    assert _EMAIL not in out
    assert _PHONE not in out
    assert "E-mail" not in out and "Telefone" not in out


def test_an_empty_turma_is_refused_and_leaks_no_class():
    mcp = _server([["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE]])
    out = _call(mcp, {"turma": "   "})
    assert out.startswith("ERROR")
    assert "class group" in out            # it names what it needs
    assert "Redes" not in out              # the whole schedule is NOT returned instead
    assert _EMAIL not in out and _PHONE not in out


def test_a_turma_that_matches_nothing_returns_nothing_not_everything():
    mcp = _server([["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE]])
    out = _call(mcp, {"turma": "ZZ_99"})
    assert "Redes" not in out
    assert _EMAIL not in out and _PHONE not in out


# ── an undated row with ONLY undeclared columns is no line at all ─────────────────────────

def test_an_undated_row_with_only_undeclared_columns_is_dropped():
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE],
        # no date, no professor, no discipline — only the undeclared e-mail/phone cells
        ["", "", "", "", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    assert "Redes" in out
    # the undeclared-only row is dropped: no bare class-group line, no contact detail
    assert "- Turma DE_09" not in out.split("\n")
    assert _EMAIL not in out and _PHONE not in out


# ── a contact typed INTO a declared cell is scrubbed before the line is shown ─────────────

_RULES_STATUS = (
    "SPREADSHEETS:\nTurma DE_09 = 1QwErTy-UiOpAsDfGhJkLzXcVbNm45678\n"
    'TAB_SCHEDULE: "Secretaria"\nRANGE_SCHEDULE: "A4:F200"\n'
    'COLUMN_DATE: "Data"\nCOLUMN_PROFESSOR: "Professor"\nCOLUMN_SUBJECT: "Disciplina"\n'
    'COLUMN_STATUS: "Status"\n'
)
_HEADER_STATUS = ["Data", "Professor", "Disciplina", "Status", "E-mail", "Telefone"]


def _server_status(rows, today=date(2026, 7, 13)):
    cfg = CoordinatorConfig(_RULES_STATUS)
    store = InMemorySpreadsheetStore()
    store.put(_SID, "Secretaria", [[""] * 6] * 3 + [_HEADER_STATUS] + rows)
    return build_server(CoordinatorService(store, cfg, today=lambda: today))


def test_contact_typed_into_a_declared_cell_never_leaves():
    mcp = _server_status([
        # professor cell, discipline cell and status cell each carry a contact beside real text
        ["20/07/2026", "Ana bia@escola", "Redes - ligar 11 90000-1111",
         "Sala trocada falar com caio@escola", "x@y", "000"],
        # a row whose DATE cell is not a date and carries a contact
        ["A definir ana@escola", "Dina", "Projeto", "", "x@y", "000"],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    # the declared text stays
    assert "Professor: Ana" in out and "Redes" in out
    assert "Sala trocada" in out and "A definir" in out and "Projeto" in out
    # every contact detail is gone, whichever declared cell held it
    for leak in ("bia@escola", "caio@escola", "ana@escola", "90000-1111", "11 90000"):
        assert leak not in out


def test_the_contact_regex_preserves_hour_date_term_room_and_workload():
    # a phone goes — eleven digits in a row, and with a +55 country code
    assert "11900000000" not in _strip_contact("ligar 11900000000")
    assert "90000" not in _strip_contact("+55 11 90000-0000")
    assert "90000" not in _strip_contact("ligar (11) 90000-0000")
    # what is NOT a contact stays byte for byte
    for keep in ("08/09 19:00", "20.07.2026", "Turma 2026/2", "Sala 302", "80h",
                 "última aula da disciplina"):
        assert _strip_contact(keep) == keep


# ── the exact-and-unique group designator ─────────────────────────────────────────────────

_GROUPS = {
    "Turma DE_09": "SID_DE09_aaaaaaaaaaaaaaaaaaaaaaaa",
    "Turma DE_10": "SID_DE10_bbbbbbbbbbbbbbbbbbbbbbbb",
    "Turma A1": "SID_A1_cccccccccccccccccccccccccc",
    "Turma A10": "SID_A10_dddddddddddddddddddddddd",
    "Turma DE_09 B": "SID_DE09B_eeeeeeeeeeeeeeeeeeeee",
}
#: One distinctive subject per group, none a substring of another, so a single `in` says which
#: group's sheet came back.
_SUBJECT = {
    "Turma DE_09": "Redes",
    "Turma DE_10": "BancoDados",
    "Turma A1": "CalcUm",
    "Turma A10": "CalcDez",
    "Turma DE_09 B": "Laboratorio",
}


def _multi_rules():
    lines = ["SPREADSHEETS:"]
    lines += [f"{k} = {v}" for k, v in _GROUPS.items()]
    lines += ['TAB_SCHEDULE: "Secretaria"', 'RANGE_SCHEDULE: "A4:F200"',
              'COLUMN_DATE: "Data"', 'COLUMN_PROFESSOR: "Professor"',
              'COLUMN_SUBJECT: "Disciplina"']
    return "\n".join(lines) + "\n"


def _multi_server(today=date(2026, 7, 13), store=None):
    cfg = CoordinatorConfig(_multi_rules())
    store = store or InMemorySpreadsheetStore()
    for key, sid in _GROUPS.items():
        store.put(sid, "Secretaria",
                  [[""] * 6] * 3 + [_HEADER]
                  + [["20/07/2026", "Seg", "Ana", _SUBJECT[key], _EMAIL, _PHONE]])
    return build_server(CoordinatorService(store, cfg, today=lambda: today))


def test_an_exact_turma_keeps_siblings_apart():
    mcp = _multi_server()
    for arg in ("DE_09", "Turma DE_09"):
        out = _call(mcp, {"turma": arg})
        assert _SUBJECT["Turma DE_09"] in out            # the group itself
        assert _SUBJECT["Turma DE_09 B"] not in out      # never the sibling B
        assert _SUBJECT["Turma DE_10"] not in out
    # the sibling resolves to the sibling, alone
    out = _call(mcp, {"turma": "DE_09 B"})
    assert _SUBJECT["Turma DE_09 B"] in out
    assert _SUBJECT["Turma DE_09"] not in out
    # A1 and A10 are two groups, never one family
    out = _call(mcp, {"turma": "A1"})
    assert _SUBJECT["Turma A1"] in out and _SUBJECT["Turma A10"] not in out
    out = _call(mcp, {"turma": "A10"})
    assert _SUBJECT["Turma A10"] in out and _SUBJECT["Turma A1"] not in out


def test_case_accent_and_spacing_name_the_same_group():
    mcp = _multi_server()
    for arg in ("de 09", "DE_09", "Dé_09", "de  09"):
        out = _call(mcp, {"turma": arg})
        assert _SUBJECT["Turma DE_09"] in out
        assert _SUBJECT["Turma DE_09 B"] not in out


def test_the_bare_word_turma_is_refused():
    mcp = _multi_server()
    for arg in ("turma", "TURMA", "Turma "):
        out = _call(mcp, {"turma": arg})
        assert out.startswith("ERROR")
        for subject in _SUBJECT.values():
            assert subject not in out            # no group's classes leak


def test_a_prefix_or_bare_word_names_no_single_group():
    mcp = _multi_server()
    for arg in ("DE", "A", "09"):
        out = _call(mcp, {"turma": arg})
        assert out.startswith("NOT CONFIGURED")
        for subject in _SUBJECT.values():
            assert subject not in out            # no classes at all
        # and it enumerates no other group
        for key in _GROUPS:
            assert key not in out


class _RaisingStore(InMemorySpreadsheetStore):
    """An in-memory store that raises when ONE sheet id is read — a sibling group's spreadsheet
    that is momentarily unreadable."""

    def __init__(self, bad_sid):
        super().__init__()
        self._bad = bad_sid

    def read_range(self, sheet_id, tab, a1_range):
        if sheet_id == self._bad:
            raise RuntimeError("sheet unavailable")
        return super().read_range(sheet_id, tab, a1_range)


def test_an_unreadable_sibling_raises_no_partial_result():
    mcp = _multi_server(store=_RaisingStore(_GROUPS["Turma DE_10"]))
    out = _call(mcp, {"turma": "DE_09"})
    assert _SUBJECT["Turma DE_09"] in out        # this room's grid is whole
    assert "PARTIAL RESULT" not in out           # the sibling's failure is not this room's
    assert "Turma DE_10" not in out and "DE_10" not in out


# ── the month argument, and a footer that offers only what this tool accepts ──────────────

def test_a_named_month_returns_that_month():
    # today is July; a class in September is beyond the 30-day default window
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE],
        ["03/09/2026", "Qua", "Ana", "Compiladores", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09", "month": "setembro"})
    assert "Compiladores" in out                 # September is read when it is named
    assert "*Setembro de 2026*" in out


def test_a_past_month_shows_the_month_asked_for():
    mcp = _server([
        ["12/05/2026", "Ter", "Ana", "Estatistica", _EMAIL, _PHONE],
        ["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09", "month": "maio"})
    assert "Estatistica" in out                  # a past month is read when it is named
    assert "*Maio de 2026*" in out


def test_the_footer_never_offers_include_past():
    # a past class (cut by the default window) and one beyond the 30-day horizon
    mcp = _server([
        ["01/07/2026", "Ter", "Ana", "Redes", _EMAIL, _PHONE],
        ["03/09/2026", "Qua", "Ana", "Compiladores", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    assert "include_past" not in out             # the room cannot pass that flag
    assert "`month`" in out                       # the one argument it CAN pass is offered


# ── a declared cell that ends in ")" or ":" is left whole; a bracketed contact leaves no "()" ──

def test_declared_cells_ending_in_a_bracket_or_colon_are_left_whole():
    mcp = _server_status([
        # professor, discipline and status each END in ")" and carry NO contact
        ["20/07/2026", "Ana (substituta)", "Machine Learning (EAD)", "Adiada (feriado)", "", ""],
        # a discipline cell that is only a label ending in ":"
        ["21/07/2026", "Bruno", "Revisão:", "", "", ""],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    for whole in ("Professor: Ana (substituta)", "Machine Learning (EAD)", "Adiada (feriado)",
                  "Revisão:"):
        assert whole in out                      # nothing is trimmed off a cell with no contact


def test_a_contact_between_brackets_leaves_no_empty_pair():
    mcp = _server_status([
        # the contact sits BETWEEN brackets in the middle of the cell
        ["20/07/2026", "Ana (ana@escola) substituta", "Redes", "", "", ""],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    assert "Professor: Ana" in out and "substituta" in out
    assert "()" not in out                       # the emptied bracket pair is removed, not left
    assert "ana@escola" not in out


def test_the_class_group_key_is_passed_through_even_when_it_reads_like_a_number():
    # a key that looks like an eight-digit phone (not a year span) is still kept, because the
    # render names it in `keep`; the SAME run is scrubbed when nothing names it.
    line = "20/07 · Turma 1001-1002 · Redes"
    assert _strip_contact(line, keep=("Turma 1001-1002",)) == line
    assert "1001-1002" not in _strip_contact(line)


# ── D: a span of two four-digit years is kept; an eight-digit non-year is a contact and is cut ──

def test_a_year_span_is_kept_but_an_eight_digit_non_year_is_cut():
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Seminário 2025-2026", _EMAIL, _PHONE],
        ["21/07/2026", "Ter", "Ana", "Projeto 3333-4444", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    assert "Seminário 2025-2026" in out          # a span of academic years is not a phone
    assert "Projeto" in out
    assert "3333-4444" not in out                # a DDD-less fixed line is a contact and is cut


# ── E: a whole link or "+"-number is removed with no fragment left; a 0800 is kept ────────────

def test_a_link_or_international_number_is_removed_whole_and_a_0800_is_kept():
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Inscrições wa.me/5511987654321", _EMAIL, _PHONE],
        ["21/07/2026", "Ter", "Ana", "Suporte +1 415 555 0100", _EMAIL, _PHONE],
        ["22/07/2026", "Qua", "Ana", "Mentoria 55 11 98765 4321", _EMAIL, _PHONE],
        ["23/07/2026", "Qui", "Ana", "Central 0800 123 4567", _EMAIL, _PHONE],
    ])
    out = _call(mcp, {"turma": "DE_09"})
    # the link / +-number / bare-country run is gone, and no stray fragment survives
    for leak in ("wa.me", "5511", "415", "+1", "98765", "55 11"):
        assert leak not in out
    for keep in ("Inscrições", "Suporte", "Mentoria"):
        assert keep in out                       # the real words around them stay
    assert "0800 123 4567" in out                # the institution's number is not a contact


# ── F: a legitimate number written right before a phone survives; the phone alone is cut ──────

def test_a_legitimate_number_before_a_phone_survives():
    # a room, an hour and a date each sit right before a phone; only the phone is cut
    assert _strip_contact("Sala 302 98765-4321") == "Sala 302"
    assert _strip_contact("19:00 98765-4321") == "19:00"
    assert _strip_contact("Aula 20.07 98765-4321") == "Aula 20.07"


# ── G: two four-digit years right after a number are a span, not a phone, and are kept ────────

def test_two_years_after_a_number_are_kept_whole():
    assert _strip_contact("Aula 3 2025-2026") == "Aula 3 2025-2026"
    assert _strip_contact("Turma 11 2025-2026") == "Turma 11 2025-2026"


# ── H: the "+" branch stops before an hour or a (2026) written after the number ───────────────

def test_a_plus_number_stops_before_a_following_hour_or_year():
    assert _strip_contact("+55 11 98765-4321 19:00") == "19:00"
    assert _strip_contact("Redes +55 11 98765-4321 (2026)") == "Redes (2026)"


# ── I: an uppercase WA.ME, an api.whatsapp link and a 0055 run leave no fragment ──────────────

def test_an_uppercase_link_an_api_link_and_a_0055_run_leave_no_fragment():
    assert _strip_contact("WA.ME/5511987654321") == ""        # the wa.me branch ignores case
    # the api link's phone is cut and no leading "55" is left on the query string
    assert _strip_contact("api.whatsapp.com/send?phone=5511987654321") \
        == "api.whatsapp.com/send?phone="
    assert _strip_contact("0055 11 98765-4321") == ""         # no stray "0" left behind


# ── B: an unreadable month is refused; a readable one (incl. a spoken year) is read whole ─────

def test_an_unreadable_month_is_refused_and_leaks_no_class():
    mcp = _server([["20/07/2026", "Seg", "Ana", "Redes", _EMAIL, _PHONE]])
    for bad in ("xyz", "amanhã", "13"):
        out = _call(mcp, {"turma": "DE_09", "month": bad})
        assert out.startswith("ERROR")
        assert "could not be read" in out
        assert "Redes" not in out                # no schedule is silently answered instead


def test_a_named_month_is_read_whole_including_its_past_days():
    # today is the 20th; a class on the 15th already passed and one on the 25th is ahead
    mcp = _server([
        ["15/07/2026", "Ter", "Ana", "Introdução", _EMAIL, _PHONE],
        ["25/07/2026", "Sex", "Ana", "Avançado", _EMAIL, _PHONE],
    ], today=date(2026, 7, 20))
    out = _call(mcp, {"turma": "DE_09", "month": "julho"})
    assert "Introdução" in out                   # the past day of the named month is shown
    assert "Avançado" in out


def test_a_month_named_with_a_year_reads_that_year():
    mcp = _server([
        ["20/07/2026", "Seg", "Ana", "Atual", _EMAIL, _PHONE],
        ["10/03/2027", "Qua", "Ana", "Futura", _EMAIL, _PHONE],
    ], today=date(2026, 7, 20))
    for spoken in ("março de 2027", "março 2027"):
        out = _call(mcp, {"turma": "DE_09", "month": spoken})
        assert "Futura" in out                   # March 2027 is read when the year is spoken
        assert "Atual" not in out                # and only that month


# ── a text that NAMES one or several configured groups ────────────────────────────────────
#
# The room may link a `turma` text that names more than one group — «DE_09 e DE_10», or a whole
# sentence «Grupo da DE_09 e da DE_10, mais a DSA_33». A configured group enters when its
# COMPLETE designator appears in the text as a contiguous run of whole tokens; a bare prefix
# («DE», «DSA») or the preposition «de» names none, and a designator contained in another
# («DE_1» inside «DE_10») matches only the whole token. The order is the configuration's, no
# repeat. All fixtures are invented; the subjects are single distinct words so one `in` says which
# group came back.

_WIDE = {
    "Turma DE_09": "SID_DE09_wwwwwwwwwwwwwwwwwwwwwwww",
    "Turma DE_10": "SID_DE10_xxxxxxxxxxxxxxxxxxxxxxxx",
    "Turma DSA_33": "SID_DSA33_yyyyyyyyyyyyyyyyyyyyyy",
    "Turma DSA_34": "SID_DSA34_zzzzzzzzzzzzzzzzzzzzzz",
    "Turma DE_1": "SID_DE1_000000000000000000000000",
}
_WIDE_SUBJECT = {
    "Turma DE_09": "Alfa",
    "Turma DE_10": "Beta",
    "Turma DSA_33": "Gama",
    "Turma DSA_34": "Delta",
    "Turma DE_1": "Omega",
}


def _wide_rules():
    lines = ["SPREADSHEETS:"] + [f"{k} = {v}" for k, v in _WIDE.items()]
    lines += ['TAB_SCHEDULE: "Secretaria"', 'RANGE_SCHEDULE: "A4:F200"',
              'COLUMN_DATE: "Data"', 'COLUMN_PROFESSOR: "Professor"',
              'COLUMN_SUBJECT: "Disciplina"']
    return "\n".join(lines) + "\n"


def _wide_server(today=date(2026, 7, 13)):
    cfg = CoordinatorConfig(_wide_rules())
    store = InMemorySpreadsheetStore()
    for key, sid in _WIDE.items():
        store.put(sid, "Secretaria",
                  [[""] * 6] * 3 + [_HEADER]
                  + [["20/07/2026", "Seg", "Ana", _WIDE_SUBJECT[key], _EMAIL, _PHONE]])
    return build_server(CoordinatorService(store, cfg, today=lambda: today))


def test_a_text_naming_two_groups_returns_both():
    mcp = _wide_server()
    out = _call(mcp, {"turma": "DE_09 e DE_10"})
    assert _WIDE_SUBJECT["Turma DE_09"] in out
    assert _WIDE_SUBJECT["Turma DE_10"] in out
    # the ones NOT named stay out
    assert _WIDE_SUBJECT["Turma DSA_33"] not in out
    assert _WIDE_SUBJECT["Turma DE_1"] not in out
    assert _EMAIL not in out and _PHONE not in out


def test_a_sentence_naming_several_groups_returns_all_of_them():
    mcp = _wide_server()
    out = _call(mcp, {"turma": "Grupo da DE_09 e da DE_10, mais a DSA_33"})
    for key in ("Turma DE_09", "Turma DE_10", "Turma DSA_33"):
        assert _WIDE_SUBJECT[key] in out
    assert _WIDE_SUBJECT["Turma DSA_34"] not in out      # the stray «de» before DSA_33 names nothing
    assert _WIDE_SUBJECT["Turma DE_1"] not in out


def test_the_order_is_the_configuration_and_has_no_repeat():
    mcp = _wide_server()
    # named in reverse and with a repeat; the lines still follow configuration order, once each
    out = _call(mcp, {"turma": "DE_10, DE_09 e DE_09"})
    i09, i10 = out.index(_WIDE_SUBJECT["Turma DE_09"]), out.index(_WIDE_SUBJECT["Turma DE_10"])
    assert i09 < i10                                     # DE_09 precedes DE_10, as configured
    assert out.count(_WIDE_SUBJECT["Turma DE_09"]) == 1  # named twice, listed once


def test_a_bare_prefix_or_preposition_names_nothing():
    mcp = _wide_server()
    for arg in ("DE", "DSA", "as aulas de outubro"):
        out = _call(mcp, {"turma": arg})
        assert out.startswith("NOT CONFIGURED")
        for subject in _WIDE_SUBJECT.values():
            assert subject not in out


def test_a_designator_contained_in_another_matches_only_the_whole_token():
    mcp = _wide_server()
    # naming both selects both
    out = _call(mcp, {"turma": "DE_1 e DE_10"})
    assert _WIDE_SUBJECT["Turma DE_1"] in out and _WIDE_SUBJECT["Turma DE_10"] in out
    assert _WIDE_SUBJECT["Turma DE_09"] not in out
    # naming only DE_10 never pulls in DE_1, and the other way round
    out = _call(mcp, {"turma": "DE_10"})
    assert _WIDE_SUBJECT["Turma DE_10"] in out and _WIDE_SUBJECT["Turma DE_1"] not in out
    out = _call(mcp, {"turma": "DE_1"})
    assert _WIDE_SUBJECT["Turma DE_1"] in out and _WIDE_SUBJECT["Turma DE_10"] not in out


def test_accents_and_double_spaces_in_a_multi_group_text():
    mcp = _wide_server()
    for arg in ("DÉ_09  e  dé_10", "Dé09 E de-10"):
        out = _call(mcp, {"turma": arg})
        assert _WIDE_SUBJECT["Turma DE_09"] in out and _WIDE_SUBJECT["Turma DE_10"] in out


def test_an_exact_single_name_still_returns_only_that_group():
    mcp = _wide_server()
    out = _call(mcp, {"turma": "DSA_33"})
    assert _WIDE_SUBJECT["Turma DSA_33"] in out
    assert _WIDE_SUBJECT["Turma DSA_34"] not in out      # the sibling stays out
    for key in ("Turma DE_09", "Turma DE_10", "Turma DE_1"):
        assert _WIDE_SUBJECT[key] not in out


def test_a_month_filter_applies_across_several_named_groups():
    cfg = CoordinatorConfig(_wide_rules())
    store = InMemorySpreadsheetStore()
    # a September class (beyond the July 30-day window) in two groups
    store.put(_WIDE["Turma DE_09"], "Secretaria",
              [[""] * 6] * 3 + [_HEADER] + [["03/09/2026", "Qua", "Ana", "Alfa", _EMAIL, _PHONE]])
    store.put(_WIDE["Turma DE_10"], "Secretaria",
              [[""] * 6] * 3 + [_HEADER] + [["04/09/2026", "Qui", "Ana", "Beta", _EMAIL, _PHONE]])
    for key in ("Turma DSA_33", "Turma DSA_34", "Turma DE_1"):
        store.put(_WIDE[key], "Secretaria", [[""] * 6] * 3 + [_HEADER])
    mcp = build_server(CoordinatorService(store, cfg, today=lambda: date(2026, 7, 13)))
    out = _call(mcp, {"turma": "DE_09 e DE_10", "month": "setembro"})
    assert "Alfa" in out and "Beta" in out
    assert "*Setembro de 2026*" in out


def test_a_text_with_no_group_is_refused_and_leaks_no_class():
    mcp = _wide_server()
    out = _call(mcp, {"turma": "quais as aulas de amanhã?"})
    assert out.startswith("NOT CONFIGURED")
    for subject in _WIDE_SUBJECT.values():
        assert subject not in out


def test_a_one_word_group_is_named_only_after_turma_or_alone():
    """«Turma A» and «Turma 1» are also an article and a number: a sentence never picks them."""
    from cogno_praxis.coordinator.service import _groups_named
    keys = ["Turma A", "Turma 1", "Turma DE_09"]
    assert _groups_named("Grupo da DE_09 com a secretaria, 1 vez por mês", keys) == ["Turma DE_09"]
    assert _groups_named("Grupo da turma A e da turma 1", keys) == ["Turma A", "Turma 1"]
    assert _groups_named("A", keys) == ["Turma A"]
    assert _groups_named("Turma 1", keys) == ["Turma 1"]


def test_prose_with_de_and_a_number_names_no_group():
    from cogno_praxis.coordinator.service import _groups_named
    keys = ["Turma DE_09", "Turma DE_10", "Turma DE_1"]
    for t in ("Grupo de 10 alunos do projeto", "Uma turma de 10 alunos",
              "Reunião de 1 hora por semana", "Aulas de 09 a 12 de dezembro"):
        assert _groups_named(t, keys) == [], t
    assert _groups_named("de 09", keys) == ["Turma DE_09"]     # the whole text alone still names it
