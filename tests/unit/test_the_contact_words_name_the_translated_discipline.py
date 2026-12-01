"""A ``discipline`` the rewrite TRANSLATED («Direito» → «Law») is resolved by the contact's own words.

The schedule tools receive ``discipline`` from an English rewrite of the contact's message, and a
subject named in Portuguese on the sheet («Direito») arrives as its English translation («Law»).
The fuzzy match forgives a typo, not a translation, so «Law» names nothing and today's answer is
the whole discipline listing — a step away from the one class the contact asked for.

``said`` carries the contact's RAW words. When the argument matches nothing on the sheet AND those
words name EXACTLY ONE known discipline, the filter uses that discipline. The gates, each pinned
below:

* translation + one name in ``said`` → that discipline (the measured case);
* two names in ``said`` → today's behaviour, the listing, so the voice can ask which;
* no ``said`` → byte-equal to before;
* an argument that ALREADY matched → ``said`` is ignored, never swapping a good argument.

``disciplines_written_in`` is the single fallback on this side; a host twin pins it to agree with
the host's ``names_written_in`` on shared fixtures (the two libraries share no code).
"""

from __future__ import annotations

import asyncio
from datetime import date

from cogno_praxis.coordinator import (CoordinatorConfig, CoordinatorService,
                                      InMemorySpreadsheetStore, ReadReport)
from cogno_praxis.coordinator.server import build_server
from cogno_praxis.coordinator.service import disciplines_written_in
from tests.unit.test_coordinator_turma import RULES, _ID_A, _ID_B, _ID_C, _grid, _row

_TODAY = date(2026, 9, 6)
PROF = "Otávio Brandão"


def _service() -> CoordinatorService:
    """Three Portuguese subjects whose English translations do NOT fuzzy-match them — «Law»,
    «Networks» and «Accounting» each name nothing on the sheet, so the translation is the cause."""
    store = InMemorySpreadsheetStore()
    store.put(_ID_A, "Secretaria", _grid([_row("2026-09-10", "Direito", PROF),
                                          _row("2026-09-24", "Direito", PROF)]))
    store.put(_ID_B, "Secretaria", _grid([_row("2026-09-17", "Redes", PROF)]))
    store.put(_ID_C, "Secretaria", _grid([_row("2026-09-18", "Contabilidade", PROF)]))
    return CoordinatorService(store, CoordinatorConfig(RULES), today=lambda: _TODAY)


def _read(**kw: object) -> "tuple[list, ReadReport]":
    report = ReadReport()
    got = _service().get_professor_schedule(role="EMPLOYEE", identity_label=PROF,
                                            report=report, **kw)  # type: ignore[arg-type]
    return got, report


def _tool(**kw: object) -> str:
    mcp = build_server(_service())

    async def run() -> str:
        res = await mcp.call_tool(
            "get_professor_schedule",
            {"role": "EMPLOYEE", "identity_label": PROF, **kw})
        return "\n".join(b.text for b in res[0] if getattr(b, "type", None) == "text")
    return asyncio.run(run())


# ── the fallback function, in isolation ─────────────────────────────────────────────────────
def test_disciplines_written_in_one_whole_word_match() -> None:
    known = ("Direito", "Redes", "Contabilidade")
    assert disciplines_written_in("quando é a próxima aula de Direito?", known) == ("Direito",)


def test_disciplines_written_in_is_whole_words_not_a_substring() -> None:
    # «Rede» is a prefix of «Redescobrir», not the discipline «Redes»; a name inside a longer word
    # is not the name.
    assert disciplines_written_in("vou redescobrir o assunto", ("Redes",)) == ()


def test_disciplines_written_in_zero_and_two() -> None:
    known = ("Direito", "Redes", "Contabilidade")
    assert disciplines_written_in("quando é a aula?", known) == ()                     # zero
    assert set(disciplines_written_in("aulas de Direito e de Redes", known)) == {
        "Direito", "Redes"}                                                            # two


def test_disciplines_written_in_longest_wins() -> None:
    # Both written in the sentence; only the longer name survives.
    known = ("Redes", "Redes de Computadores")
    assert disciplines_written_in("a aula de Redes de Computadores", known) == (
        "Redes de Computadores",)


def test_disciplines_written_in_empty_said() -> None:
    assert disciplines_written_in("", ("Direito",)) == ()


# ── the four gates, through the service ─────────────────────────────────────────────────────
def test_translation_with_one_name_in_said_resolves_the_discipline() -> None:
    """The measured case: «Law» matches nothing, «Direito» is in the contact's words → Direito."""
    got, report = _read(discipline="Law", said="quando é a próxima aula de Direito?")
    assert {e.subject for e in got} == {"Direito"}
    assert not report.unmatched_discipline        # unset: resolved, not a miss


def test_two_names_in_said_keep_todays_listing() -> None:
    """Ambiguous: the contact named two known disciplines, so the filter is dropped and the miss
    is SAID — the voice asks which one, exactly as today."""
    got, report = _read(discipline="Law", said="me diga as aulas de Direito e de Redes")
    assert report.unmatched_discipline == "Law"
    assert {"Direito", "Redes"} <= set(report.known_disciplines)
    assert {e.subject for e in got} == {"Direito", "Redes", "Contabilidade"}


def test_no_said_is_byte_equal_to_today() -> None:
    """Without the contact's words the miss is recorded and the listing returned, as before."""
    got, report = _read(discipline="Law")
    assert report.unmatched_discipline == "Law"
    assert {e.subject for e in got} == {"Direito", "Redes", "Contabilidade"}


def test_said_is_ignored_when_the_argument_already_matched() -> None:
    """``said`` names «Redes», but «Direito» already matched the sheet: a good argument is never
    swapped — the fallback lives only in the miss branch."""
    got, report = _read(discipline="Direito", said="e as aulas de Redes?")
    assert {e.subject for e in got} == {"Direito"}
    assert not report.unmatched_discipline        # unset: resolved, not a miss


# ── the tool path (plumbing: the host-injected ``said`` reaches the service) ─────────────────
def test_the_tool_passes_said_through_to_the_resolution() -> None:
    out = _tool(discipline="Law", said="quando é a próxima aula de Direito?")
    assert "Direito" in out
    assert "Redes" not in out and "Contabilidade" not in out
    assert "NO SUCH" not in out.upper()
