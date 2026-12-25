"""An honorific leaves a professional's name only as a WHOLE word.

The agenda compares names by one key, and the key used to lose «dr», «dra», «sr» and «sra» from
INSIDE the words too: «Aldreu» became «aleu», which is somebody else's name. With both registered,
asking for «Aleu Quostral» in full came back as a tie; with only Aldreu registered it resolved to
Aldreu, and a booking for one person was written in the other's agenda.

What the key exists for has not moved: the slug, the written name and the glued name of one titled
professional are still one key.

Every name and id here is invented.
"""
from __future__ import annotations

from datetime import date

import pytest

from cogno_praxis.scheduler.catalog import REASON_PROFESSIONAL_NOT_FOUND, _resolve_names
from cogno_praxis.scheduler.names import _norm_host, host_candidates, host_id_rewrite
from cogno_praxis.scheduler.service import SchedulerError, SchedulerService
from cogno_praxis.scheduler.store import Host, InMemoryAppointmentStore

#: (the short name, the longer one that is the short one with a title's letters inside)
_PAIRS = [
    ("Aleu Quostral", "Aldreu Quostral"),            # «dr»
    ("Valna Quostral", "Valdrana Quostral"),         # «dra»
    ("Iavelo Quostral", "Isravelo Quostral"),        # «sr»
    ("Aleu Quostral", "Dr. Aldreu Quostral"),        # the longer one is titled as well
]
_INVENTED_ID = "REDACTED"


def _host(name: str, host_id: str) -> Host:
    return Host(host_id, name, "Cardiologia")


def _svc(*hosts: Host) -> SchedulerService:
    store = InMemoryAppointmentStore()
    store.hosts.clear()
    for h in hosts:
        store.hosts[h.host_id] = h
    return SchedulerService(store, today=lambda: date(2026, 11, 13))


@pytest.mark.parametrize("short, long", _PAIRS)
def test_with_both_registered_each_full_name_is_one_person(short, long):
    hosts = [_host(short, "h-1"), _host(long, "h-2")]
    assert [h.host_id for h in host_candidates(short, hosts)] == ["h-1"]
    assert [h.host_id for h in host_candidates(long, hosts)] == ["h-2"]


@pytest.mark.parametrize("short, long", _PAIRS)
def test_with_only_the_longer_one_registered_the_short_name_is_nobody(short, long):
    svc = _svc(_host(long, "h-2"))
    assert host_candidates(short, svc.list_hosts()) == []
    with pytest.raises(SchedulerError, match="nobody bookable here goes by that"):
        svc.resolve_agenda(host_name=short)


@pytest.mark.parametrize("short, long", _PAIRS)
def test_an_invented_id_is_not_repaired_to_the_other_persons_agenda(short, long):
    assert host_id_rewrite(_INVENTED_ID, short, [_host(long, "h-2")]) is None
    # The control: the name that IS registered still repairs it.
    assert host_id_rewrite(_INVENTED_ID, long, [_host(long, "h-2")]).host_id == "h-2"


@pytest.mark.parametrize("short, long", _PAIRS)
def test_the_catalogue_import_does_not_link_a_service_to_the_other_person(short, long):
    ids, reason, name, _labels = _resolve_names(short, [_host(long, "h-2")])
    assert (ids, reason, name) == (None, REASON_PROFESSIONAL_NOT_FOUND, short)


def test_a_title_that_starts_with_the_same_letters_as_another_is_dropped_whole():
    # «Sra.» used to lose «sr» first and leave its «a» glued to the name.
    assert _norm_host("Sra. Belmira Quostral") == _norm_host("Belmira Quostral")


# ── the controls: one titled name, however it is written ─────────────────────────────────────
@pytest.mark.parametrize("spelling", [
    "dr_otavio_renan_bertholdi", "Dr. Otávio Renan Bertholdi", "otaviorenanbertholdi",
    "DR OTAVIO RENAN BERTHOLDI", "dr-otavio-renan-bertholdi", "Dr.Otávio Renan Bertholdi",
])
def test_the_spellings_of_one_titled_name_are_one_key(spelling):
    assert _norm_host(spelling) == "otaviorenanbertholdi"
    hosts = [_host("Dr. Otávio Renan Bertholdi", "h-7"), _host("Dra. Brisélia Tondravel", "h-8")]
    assert [h.host_id for h in host_candidates(spelling, hosts)] == ["h-7"]


def test_a_title_alone_is_nobody():
    assert host_candidates("Dra.", [_host("Dra. Brisélia Tondravel", "h-8")]) == []


# ── the declared cost: a title glued to the name is part of the word ─────────────────────────
def test_a_glued_title_is_not_guessed_because_it_reads_like_a_name():
    # «drica» is either a name or «dr» glued to «ica», and the string alone does not say which.
    # Reading it as the second would put Drica's booking in Ica's agenda, so nobody is found and
    # the refusal shows the roster.
    svc = _svc(_host("Ica Quostral", "h-1"))
    with pytest.raises(SchedulerError, match="Ica Quostral"):
        svc.resolve_agenda(host_name="Drica Quostral")
    otavio = [_host("Dr. Otávio Renan Bertholdi", "h-7")]
    assert host_candidates("drotavio renan", otavio) == []


def test_prof_is_still_part_of_the_one_key():
    # The two titles name two people here, and «prof» was never dropped from the key.
    hosts = [_host("Prof. Aleu Quostral", "h-1"), _host("Dr. Aleu Quostral", "h-2")]
    assert [h.host_id for h in host_candidates("Prof. Aleu Quostral", hosts)] == ["h-1"]
