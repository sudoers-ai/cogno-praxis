"""Round-trip twin for ``appointments_from_reads`` — the reader half of the appointment listing.

``list_appointments`` prints the listing and ``appointments_from_reads`` reads it back. The point
of the first half of this file: what the REAL tool prints today, read back, is what the store
holds, in every form the listing has (one row, several rows, several days, a block, each channel's
bold, each language of the header). A change to the line breaks the twin HERE, never a downstream
consumer in silence. The second half pins the names a caller compares before a write.

Every name is invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from cogno_praxis.render import (
    CHANNEL_ENV,
    CHANNEL_MARKDOWN,
    CHANNEL_PLAIN,
    CHANNEL_TELEGRAM,
    CHANNEL_WEB,
    CHANNEL_WHATSAPP,
)
from cogno_praxis.scheduler import (
    VALID_STATUS,
    Appointment,
    Host,
    InMemoryAppointmentStore,
    SchedulerService,
    appointments_from_reads,
    host_id_for_name,
    professional_name,
    same_person,
)
from cogno_praxis.scheduler.appointment_registry import listing_cell, listing_id
from cogno_praxis.scheduler.server import build_server

_TODAY = date(2026, 6, 30)

_HOSTS = {"pro_krusvel": "Dr. Ulpiano Krusvel", "pro_aloe": "Dra. Marina Aloe"}


@dataclass
class Read:
    """A tool call of the turn, with the three attributes the reader uses."""

    result: object
    tool: str = "list_appointments"
    ok: object = True


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    monkeypatch.setenv(CHANNEL_ENV, CHANNEL_WHATSAPP)
    monkeypatch.delenv("COGNO_SCHEDULER_LANG", raising=False)


def _row(appt_id, day, time, who, host_id="pro_krusvel", status="CONFIRMED", **kw) -> Appointment:
    kw.setdefault("host_name", _HOSTS[host_id])
    return Appointment(appt_id, host_id, day, time, who, status=status, **kw)


async def _printed(*rows: Appointment, **arguments) -> str:
    """What the real tool prints for these rows, through ``build_server``."""
    store = InMemoryAppointmentStore()
    for host_id, name in _HOSTS.items():
        store.put_host(Host(host_id, name))
    for row in rows:
        store.add(row)
    mcp = build_server(SchedulerService(store, today=lambda: _TODAY))
    out = await mcp.call_tool("list_appointments", {"role": "ADMIN", **arguments})
    return out[1]["result"]


def _held(*rows: Appointment) -> "dict[str, dict]":
    return {r.appointment_id: {"who": r.with_name, "host": r.host_name, "date": r.date,
                               "time": r.time} for r in rows}


_ONE = (_row("5c7d19f2", "2026-07-03", "10:00", "Cassimiro Ulvaneth"),)
_SEVERAL = (
    _row("11aa22bb", "2026-07-03", "15:00", "Ana Beatriz Quostral", status="PENDING"),
    _row("5c7d19f2", "2026-07-03", "10:00", "Cassimiro Ulvaneth"),
    _row("33cc44dd", "2026-07-01", "09:00", "Teodulo Varnisk", host_id="pro_aloe"),
    _row("55ee66ff", "2026-08-12", "09:30", "Contacto D'Ávila-Três", host_id="pro_aloe"),
)


# ── the round trip, through the real printer ─────────────────────────────────────────────────

@pytest.mark.parametrize("lang", ["pt", "en"])
@pytest.mark.parametrize("channel", [CHANNEL_WHATSAPP, CHANNEL_TELEGRAM, CHANNEL_WEB,
                                     CHANNEL_MARKDOWN, CHANNEL_PLAIN])
@pytest.mark.parametrize("rows", [_ONE, _SEVERAL], ids=["one row", "several days"])
async def test_what_the_listing_prints_is_what_the_reader_returns(monkeypatch, rows, channel, lang):
    monkeypatch.setenv(CHANNEL_ENV, channel)
    monkeypatch.setenv("COGNO_SCHEDULER_LANG", lang)
    text = await _printed(*rows)
    assert ("\n" in text) is (len(rows) > 1), text        # the two shapes of the listing, both read
    assert appointments_from_reads([Read(text)]) == _held(*rows)


async def test_every_status_the_store_may_hold_is_read():
    """A status the reader's bracket did not match would drop its row in silence."""
    rows = [_row(f"id{i}", "2026-07-03", f"{9 + i:02d}:00", "Cassimiro Ulvaneth", status=status)
            for i, status in enumerate(VALID_STATUS)]
    text = await _printed(*rows, include_history=True)
    assert all(f"[{status}]" in text for status in VALID_STATUS)
    assert appointments_from_reads([Read(text)]) == _held(*rows)


async def test_a_block_is_read_under_its_own_marker_and_never_under_a_persons_name():
    block = _row("77aa88bb", "2026-07-03", "14:00", "", notes="Congresso")
    got = appointments_from_reads([Read(await _printed(*_ONE, block))])
    assert got["77aa88bb"] == {"who": "[BLOQUEIO: Congresso]", "host": "Dr. Ulpiano Krusvel",
                               "date": "2026-07-03", "time": "14:00"}
    assert got["5c7d19f2"]["who"] == "Cassimiro Ulvaneth"


async def test_a_row_with_no_professionals_name_carries_the_id_the_listing_printed():
    row = _row("5c7d19f2", "2026-07-03", "10:00", "Cassimiro Ulvaneth", host_name="")
    assert appointments_from_reads([Read(await _printed(row))])["5c7d19f2"]["host"] == "pro_krusvel"


# ── a name that carries the line's own grammar ───────────────────────────────────────────────

#: ``(as stored, as printed)``. Written out, never computed: comparing the printer with the very
#: function it calls would hold whatever that function did.
_AWKWARD = [
    ("Ana · Mãe do Leo", "Ana Mãe do Leo"),
    ("Ana·Leo", "Ana Leo"),
    ("Ana [CONFIRMED]", "Ana (CONFIRMED)"),
    ("Ana [pending] Luz", "Ana (pending) Luz"),
    ("Ana (2026-07-20)", "Ana 2026-07-20"),
    ("Ana ((2026-07-20)) Luz", "Ana 2026-07-20 Luz"),
    ("Ana\nBeatriz", "Ana Beatriz"),
    ("Ana\r\nBeatriz\u2028Luz\x85Sol", "Ana Beatriz Luz Sol"),
    ("Ana · Dra. Vento · [CANCELED] · deadbeef", "Ana Dra. Vento (CANCELED) dead-beef"),
    ("5c7d19f2", "5c7d-19f2"),
    ("Ana 5C7D19F2 Luz", "Ana 5C7D-19F2 Luz"),
    ("Ana x99ff00aay", "Ana x99ff-00aay"),
    ("Ana 5c7d19f299ff00aa0", "Ana 5c7d-19f2-99ff-00aa-0"),
    ("Ana (99887766)", "Ana (9988-7766)"),
    ("Ana\n*sábado (2026-07-20)*\n- 08:00 · Luz", "Ana *sábado 2026-07-20* - 08:00 Luz"),
]
_AFTER = _row("99ff00aa", "2026-07-03", "18:00", "Teodulo Varnisk", host_id="pro_aloe")


@pytest.mark.parametrize("alone", [True, False], ids=["one row", "between others"])
@pytest.mark.parametrize("stored, printed", _AWKWARD)
async def test_a_name_never_reads_as_the_grammar_of_the_line(stored, printed, alone):
    """Every field, and every row after it, survives a name that looks like a cell or a day."""
    others = () if alone else (*_ONE, _AFTER)
    row = _row("77aa88bb", "2026-07-03", "14:00", stored)
    got = appointments_from_reads([Read(await _printed(*others, row))])
    assert got == {**_held(*others), "77aa88bb": {
        "who": printed, "host": "Dr. Ulpiano Krusvel", "date": "2026-07-03", "time": "14:00"}}
    assert same_person(got["77aa88bb"]["who"], stored), "its owner is still its owner"


@pytest.mark.parametrize("alone", [True, False], ids=["one row", "between others"])
@pytest.mark.parametrize("stored, printed", _AWKWARD)
async def test_nor_does_the_professionals_name(stored, printed, alone):
    others = () if alone else (*_ONE, _AFTER)
    row = _row("77aa88bb", "2026-07-03", "14:00", "Contacto D'Ávila-Três", host_name=stored)
    got = appointments_from_reads([Read(await _printed(*others, row))])
    assert got == {**_held(*others), "77aa88bb": {
        "who": "Contacto D'Ávila-Três", "host": printed, "date": "2026-07-03", "time": "14:00"}}
    directory = [*_DIRECTORY, {"host_id": "pro_awkward", "name": stored}]
    assert host_id_for_name(directory, got["77aa88bb"]["host"]) == "pro_awkward"


@pytest.mark.parametrize("stored, printed", _AWKWARD)
async def test_nor_does_the_note_of_a_block(stored, printed):
    block = _row("77aa88bb", "2026-07-03", "14:00", "", notes=stored)
    got = appointments_from_reads([Read(await _printed(*_ONE, block, _AFTER))])
    assert got == {**_held(*_ONE, _AFTER), "77aa88bb": {
        "who": f"[BLOQUEIO: {printed}]", "host": "Dr. Ulpiano Krusvel", "date": "2026-07-03",
        "time": "14:00"}}


@pytest.mark.parametrize("name", [
    "Cassimiro Ulvaneth", "Contacto D'Ávila-Três", "Ana  Luz", "João [VIP]", "[sem nome]",
    "Ana (irmã do Caio)", "Ana (2026)", "Ana (20/07/2026)", "Ana - Mãe do Leo", "Ana • Leo",
    "Ana | Leo", "Zé 🎈", "*Ana*", "Ana 2026-07-20", "Ana CONFIRMED", "10:00", "李小龍", "",
    "Ana 5c7d-19f2", "Ana 5c7d19f", "Fada Abade", "(11) 9988-7766",
])
def test_an_ordinary_name_keeps_its_bytes(name):
    assert listing_cell(name) == listing_id(name) == name


@pytest.mark.parametrize("wrote", ["{}", "Ana {}", "Ana x{}y", "Ana {}{}", "Ana 0{}f", "Ana · [PENDING] · {}",
                                   "Ana\n- 09:00 · Bia · Dra. Vento · [PENDING] · {}"])
@pytest.mark.parametrize("where", ["with_name", "host_name", "notes"])
async def test_an_id_somebody_wrote_is_not_an_id_the_listing_read(where, wrote):
    """A host lets a write through when its id is in a read of the turn, whole or as a part of it. The
    only ids a listing holds are those of its rows, in their own column."""
    theirs = "99ff00aa"
    fields = {"with_name": "" if where == "notes" else "Contacto D'Ávila-Três",
              where: wrote.format(theirs, theirs)}
    row = _row("77aa88bb", "2026-07-03", "14:00", fields.pop("with_name"), **fields)
    for others in ((), _ONE):
        text = await _printed(*others, row)
        assert theirs not in text
        assert list(appointments_from_reads([Read(text)])) == [r.appointment_id for r in (*others, row)]


async def test_the_id_of_the_professional_is_printed_as_a_call_has_to_pass_it():
    """A block has no professional's name, so the id stands in for it, and an id may be all hex."""
    host_id = "0f8fad5b-d9cb-469f-a165-70867728950e"
    block = Appointment("77aa88bb", host_id, "2026-07-03", "14:00", "", status="CONFIRMED",
                        notes="Congresso")
    assert f" · {host_id} · " in await _printed(block)


@pytest.mark.parametrize("stored, printed", _AWKWARD)
def test_a_cell_that_was_cleaned_is_not_cleaned_again(stored, printed):
    assert listing_cell(stored) == listing_cell(printed) == printed


def test_a_listing_printed_BEFORE_the_cells_were_cleaned_still_reads():
    """Read from the end, the printer's own cells are found whatever the name holds, and a date
    inside a row is never the day of it or of the rows below."""
    text = ("*sexta-feira, 3 de julho de 2026 (2026-07-03)*\n"
            "- 10:00 · Ana · Mãe do Leo · Dr. Ulpiano Krusvel · [CONFIRMED] · 5c7d19f2\n"
            "- 11:00 · Ana (2026-07-20) · Dr. Ulpiano Krusvel · [PENDING] · 77aa88bb\n"
            "- 12:00 · [CONFIRMED] · Luz · Dr. Ulpiano Krusvel · [PENDING] · 99ff00aa")
    got = appointments_from_reads([Read(text)])
    assert {k: (r["who"], r["host"], r["date"], r["time"]) for k, r in got.items()} == {
        "5c7d19f2": ("Ana · Mãe do Leo", "Dr. Ulpiano Krusvel", "2026-07-03", "10:00"),
        "77aa88bb": ("Ana (2026-07-20)", "Dr. Ulpiano Krusvel", "2026-07-03", "11:00"),
        "99ff00aa": ("[CONFIRMED] · Luz", "Dr. Ulpiano Krusvel", "2026-07-03", "12:00")}
    assert same_person(got["5c7d19f2"]["who"], "Ana · Mãe do Leo")


def test_a_day_that_is_no_date_does_not_borrow_the_one_above_it():
    text = ("*sexta-feira, 3 de julho de 2026 (2026-07-03)*\n"
            "- 10:00 · Ana Luz · Dra. Marina Aloe · [CONFIRMED] · 5c7d19f2\n\n*a definir*\n"
            "- 11:00 · Bia Sol · Dra. Marina Aloe · [PENDING] · 77aa88bb")
    got = appointments_from_reads([Read(text)])
    assert [r["date"] for r in got.values()] == ["2026-07-03", ""]


async def test_an_empty_listing_reads_as_nothing():
    text = await _printed()
    assert text == "No appointments found." and appointments_from_reads([Read(text)]) == {}


async def test_the_reads_of_a_turn_add_up_and_only_the_good_listings_count():
    one, several = await _printed(*_ONE), await _printed(*_SEVERAL[2:])
    assert appointments_from_reads([Read(one), Read(several)]) == _held(*_ONE, *_SEVERAL[2:])
    assert appointments_from_reads([Read(one, ok=False), Read(one, tool="check_availability")]) == {}


async def test_the_exact_line_is_pinned():
    """The bytes of a listing of one, so that a change made on both sides at once is seen too."""
    line = ("*sexta-feira, 3 de julho de 2026 (2026-07-03)* · 10:00 · "
            "Cassimiro Ulvaneth · Dr. Ulpiano Krusvel · [CONFIRMED] · 5c7d19f2")
    assert await _printed(*_ONE) == line
    assert appointments_from_reads([Read(line)]) == _held(*_ONE)


@pytest.mark.parametrize("executions", [
    None, [], [None], [object()], [Read(None)], [Read("")], [Read("[CONFIRMED]")],
    [Read("Free slots for Dr. Ulpiano Krusvel (pro_krusvel) on 2026-07-03: 10:00")]],
    ids=["none", "empty", "none-item", "foreign-object", "read-none", "read-empty", "state-only",
         "free-slots"])
def test_what_is_no_listing_reads_as_nothing_and_never_raises(executions):
    assert appointments_from_reads(executions) == {}


# ── the names a caller compares before a write ───────────────────────────────────────────────

_DIRECTORY = [None, {"name": "sem id"}, {"host_id": "pro_krusvel", "name": "Dr. Ulpiano Krusvel"},
              {"host_id": "pro_aloe", "name": "Dra. Marina Aloe", "role": "Cardiologia"}]


def test_the_professional_of_an_id_is_named_by_the_directory():
    assert professional_name(_DIRECTORY, "pro_aloe") == "Dra. Marina Aloe"
    for directory, host_id in ((_DIRECTORY, "pro_nobody"), (_DIRECTORY, ""), (_DIRECTORY, None),
                               (None, "pro_aloe"), ([], "pro_aloe")):
        assert professional_name(directory, host_id) == ""


async def test_the_professional_on_a_printed_row_resolves_to_its_id():
    """The pair a held reschedule needs: the name printed on the row, back to a bookable id."""
    for appt_id, row in appointments_from_reads([Read(await _printed(*_SEVERAL))]).items():
        want = next(r.host_id for r in _SEVERAL if r.appointment_id == appt_id)
        assert host_id_for_name(_DIRECTORY, row["host"]) == want


@pytest.mark.parametrize("name", ["", None, "Marina", "Dra. Marina", "Dra. Marina Aloe Quostral"])
def test_a_part_of_a_name_resolves_to_no_professional(name):
    assert host_id_for_name(_DIRECTORY, name) == ""


def test_two_professionals_with_one_name_resolve_to_neither():
    twins = [{"host_id": "a", "name": "Marina Aloe"}, {"host_id": "b", "name": "marina  aloe"}]
    assert host_id_for_name(twins, "Marina Aloe") == ""
    assert host_id_for_name(twins[:1] * 2, "Marina Aloe") == "a"      # one person, listed twice


def test_a_professional_is_found_without_the_accents():
    directory = [*_DIRECTORY, {"host_id": "pro_joao", "name": "Dr. João Conceição"}]
    for name in ("Dr. João Conceição", "dr. joao conceicao", "DR. JOÃO CONCEICAO",
                 "Dr. Joa\u0303o Conceição"):
        assert host_id_for_name(directory, name) == "pro_joao"
    assert host_id_for_name(directory, "Dr. Joao") == ""


def test_two_professionals_one_accent_apart_resolve_to_neither():
    """The accent is all that tells them apart, and a listing typed without it cannot say which."""
    twins = [{"host_id": "a", "name": "Marina Aloé"}, {"host_id": "b", "name": "Marina Aloe"}]
    assert host_id_for_name(twins, "Marina Aloe") == host_id_for_name(twins, "Marina Aloé") == ""


@pytest.mark.parametrize("a, b, same", [
    ("ana beatriz  quostral", "Ana Beatriz Quostral", True),
    ("Quostral Ana Beatriz", "Ana Beatriz Quostral", True),
    ("João da Silva", "Joao da Silva", True),               # a name typed without its accents
    ("JOÃO DA SILVA", "joao da silva", True),
    ("Joao Silva", "João da Silva", False),
    ("Ana", "Ana Beatriz", False),
    ("Ana", "Ana Beatriz Quostral", False),                 # a first name is not an identity
    ("Ana Beatriz Quostral", "Ana", False),
    ("Teodulo", "Ana Beatriz Quostral", False),
    ("", "", False), (None, None, False), ("", "Ana", False),
])
def test_the_same_person_is_the_same_whole_name(a, b, same):
    assert same_person(a, b) is same
