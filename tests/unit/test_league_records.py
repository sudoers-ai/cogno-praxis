"""``league.records``: the stored words keep their bytes, a record does not show what a person typed, and a
loan that cannot be read repays nobody. Every id, name and number is invented."""

from __future__ import annotations

import dataclasses
import datetime as dt
from types import MappingProxyType, SimpleNamespace

import pytest

from cogno_praxis.league import records as R
from cogno_praxis.league.book import Contract
from cogno_praxis.league.economy import LoanTerms
from cogno_praxis.league.entry import EntryDecision

DUE = dt.date(2031, 3, 9)
TERMS = LoanTerms(principal=640, owed=800, due_on=DUE, return_pct=25, repay_pct=45)


# ── the stored words ─────────────────────────────────────────────────────────────────────────────────
# Rows already written hold these bytes. A word that changes here leaves rows that nothing reads.
STORED_WORDS = {
    "TITLE_SOURCES": ("cert_site", "cogno", "equipe"),
    "MEMBER_STATES": ("active", "pending_email", "blocked"),
    "ROOM_KINDS": ("portao", "sala", "curso"),
    "ROOM_STATES": ("planejada", "aberta", "cheia", "encerrada"),
    "WAIT_STATES": ("esperando", "avisado", "entrou", "saiu"),
    "QUEUE_SUBJECTS": ("cert", "liga2", "boas_vindas", "recepcao"),
    "BATCH_STATES": ("enviando", "enviado", "falhou"),
    "SENT_KINDS": (
        "aviso_sala", "aviso_dono", "boas_vindas", "narracao", "heroi", "aviso_titulo",
        "aviso_vencimento", "chamado", "portao", "prazo", "prazo_sala", "pacote",
        "recepcao_aviso", "recepcao_saida", "recepcao_equipe"),
    "SENT_UNCAPPED": ("pacote", "recepcao_aviso", "recepcao_saida", "recepcao_equipe"),
    "REQUEST_STATES": ("aberto", "aprovado_padrinho", "aprovado", "recusado", "expirado"),
    "REQUEST_LIVE": ("aberto", "aprovado_padrinho"),
    "REQUEST_ORIGINS": ("member", "team"),
    "REQUEST_DECISIONS": ("aprovar_padrinho", "aprovar", "recusar", "expirar"),
    "TERM_MARKS": ("warn", "alert", "return"),
    "CONFIG_BLOCKS": ("exam", "term", "reception", "news"),
}
#: Each word under its own name: two names that swapped values would leave the lists above as they are.
NAMED_WORDS = {
    "TITLE_BY_CERTIFICATE": "cert_site", "TITLE_BY_LEAGUE": "cogno", "TITLE_BY_TEAM": "equipe",
    "ROOM_ENTRY": "portao", "ROOM_OF_TITLE": "sala", "ROOM_OF_COURSE": "curso",
    "ROOM_PLANNED": "planejada", "ROOM_OPEN": "aberta", "ROOM_FULL": "cheia", "ROOM_CLOSED": "encerrada",
    "WAIT_OPEN": "esperando", "WAIT_TOLD": "avisado", "WAIT_JOINED": "entrou", "WAIT_LEFT": "saiu",
    "SUBJECT_CERTIFICATE": "cert", "SUBJECT_DELIVERY": "liga2", "SUBJECT_WELCOME": "boas_vindas",
    "SUBJECT_RECEPTION": "recepcao",
    "BATCH_SENDING": "enviando", "BATCH_SENT": "enviado", "BATCH_FAILED": "falhou",
    "SENT_ROOM_NOTICE": "aviso_sala", "SENT_TEAM_NOTICE": "aviso_dono", "SENT_WELCOME": "boas_vindas",
    "SENT_NARRATION": "narracao", "SENT_HERO_CODE": "heroi", "SENT_TITLE_NOTICE": "aviso_titulo",
    "SENT_DUE_NOTICE": "aviso_vencimento", "SENT_CALL": "chamado", "SENT_GALLERY": "portao",
    "SENT_TERM": "prazo", "SENT_TERM_ROOM": "prazo_sala", "SENT_PACKAGE": "pacote",
    "SENT_RECEPTION_NOTICE": "recepcao_aviso", "SENT_RECEPTION_REMOVAL": "recepcao_saida",
    "SENT_RECEPTION_TEAM": "recepcao_equipe",
    "REQUEST_OPEN": "aberto", "REQUEST_SPONSOR_AGREED": "aprovado_padrinho",
    "REQUEST_APPROVED": "aprovado", "REQUEST_REFUSED": "recusado", "REQUEST_EXPIRED": "expirado",
    "DECISION_SPONSOR_AGREES": "aprovar_padrinho", "DECISION_APPROVE": "aprovar",
    "DECISION_REFUSE": "recusar", "DECISION_EXPIRE": "expirar",
    "FINAL_EXAM": "_exit", "TERM_WARN": "warn", "TERM_ALERT": "alert", "TERM_RETURN": "return",
    "BLOCK_EXAM": "exam", "BLOCK_TERM": "term", "BLOCK_RECEPTION": "reception", "BLOCK_NEWS": "news",
}


def test_the_stored_words_keep_their_bytes():
    assert {name: getattr(R, name) for name in STORED_WORDS} == STORED_WORDS
    assert {name: getattr(R, name) for name in NAMED_WORDS} == NAMED_WORDS


def test_no_public_word_is_left_out_of_the_two_lists():
    words = {name for name in R.__all__ if isinstance(getattr(R, name), (str, tuple))}
    assert words == set(STORED_WORDS) | set(NAMED_WORDS)


def test_a_request_moves_by_one_table_and_nobody_can_change_it():
    assert dict(R.REQUEST_DECIDED_FROM) == {
        "aprovar_padrinho": ("aberto",), "aprovar": ("aberto", "aprovado_padrinho"),
        "recusar": ("aberto", "aprovado_padrinho"), "expirar": ("aberto",)}
    assert dict(R.REQUEST_DECIDED_TO) == {
        "aprovar_padrinho": "aprovado_padrinho", "aprovar": "aprovado", "recusar": "recusado",
        "expirar": "expirado"}
    assert set(R.REQUEST_DECIDED_FROM) == set(R.REQUEST_DECIDED_TO) == set(R.REQUEST_DECISIONS)
    # Only a live request is ever decided, so a closed one stays as it is.
    assert {s for states in R.REQUEST_DECIDED_FROM.values() for s in states} == set(R.REQUEST_LIVE)
    for table in (R.REQUEST_DECIDED_FROM, R.REQUEST_DECIDED_TO):
        assert isinstance(table, MappingProxyType)


def test_the_two_sets_of_entry_decisions():
    assert R.MEMBER_DECISIONS == {"new", "again_same", "title_confirmed"}
    assert R.OWNER_DECISIONS == {EntryDecision.NEW, EntryDecision.AGAIN_SAME, EntryDecision.TITLE_CONFIRMED,
                                 EntryDecision.TITLE_UNCONFIRMED}
    # The hero of these is, or may be, somebody else's: nothing that came with them is recorded.
    assert not {EntryDecision.OTHER_NUMBER, EntryDecision.SENDER_HAS_OTHER_HERO,
                EntryDecision.PENDING_EMAIL, EntryDecision.UNSUPPORTED,
                EntryDecision.TITLE_NEEDS_RECORD} & R.OWNER_DECISIONS


@pytest.mark.parametrize("course, in_a_path, in_a_room", [
    ("basket_weaving_2", True, True), ("basket-weaving", False, True), ("x" * 64, True, True),
    ("x" * 65, False, False), ("", False, False), ("Basket", False, False), ("a b", False, False),
    ("basket\n", False, False), ("cestaria_básica", False, False), ("a/b", False, False)])
def test_the_two_rules_of_a_course_id(course, in_a_path, in_a_room):
    assert bool(R.COURSE_ID_RE.fullmatch(course)) is in_a_path
    assert bool(R.ROOM_COURSE_ID_RE.fullmatch(course)) is in_a_room


# ── the records ──────────────────────────────────────────────────────────────────────────────────────
FIELDS = {
    R.Member: "scope hero contact channel name title title_by age_band state title_at certificate_day "
              "created_at entry_group sponsor sponsor_set sponsor_confirmed github public public_name "
              "request exit loan",
    R.TitleRequest: "scope hero from_title to_title origin sponsor state opened_at sponsor_at decided_at "
                    "decided_by",
    R.Exit: "scope hero state left_at by",
    R.Loan: "scope hero sponsor terms opened_at",
    R.StoredExam: "rev sheet",
    R.Term: "started_on round warned_at alerted_at out_at",
    R.ActiveMember: "scope hero contact channel title term exams_passed",
    R.Room: "scope id kind name title channel group invite course minimum capacity state story "
            "story_version edition starts_on ends_on parent origin_scene created_at updated_at",
    R.Waiting: "scope hero contact title channel room state since told_at joined_at",
    R.QueueItem: "scope channel group subject key contact shown_name outcome message id batch received_at",
    R.Batch: "scope id channel group subject size state attempts created_at next_attempt_at sent_at",
    R.ReadyGroup: "scope channel group subject first last n",
    R.Sent: "scope channel kind day contact ref ok id sent_at",
    R.StoredConfig: "scope data version updated_at updated_by",
}
#: What a new record says when the caller leaves it out, apart from the empty values.
DEFAULTS = {
    R.Member: {"title_by": "cert_site", "state": "active"},
    R.TitleRequest: {"to_title": 1, "origin": "member", "state": "aberto"},
    R.Term: {"round": 1}, R.ActiveMember: {"term": R.Term()},
    R.Room: {"kind": "sala", "state": "planejada"},
    R.Waiting: {"state": "esperando"}, R.Batch: {"state": "enviando"}, R.Sent: {"ok": True},
}
SECRETS = {
    R.Member: "contact name github public_name", R.Exit: "by", R.StoredExam: "sheet",
    R.ActiveMember: "contact", R.Room: "name invite", R.Waiting: "contact",
    R.QueueItem: "key contact shown_name", R.Sent: "contact ref", R.StoredConfig: "data updated_by",
}
IDS = [cls.__name__ for cls in FIELDS]


def test_every_record_is_listed():
    assert set(FIELDS) == {getattr(R, n) for n in R.__all__ if dataclasses.is_dataclass(getattr(R, n))}


@pytest.mark.parametrize("cls", FIELDS, ids=IDS)
def test_the_fields_their_order_and_their_defaults(cls):
    fields = dataclasses.fields(cls)
    assert [f.name for f in fields] == FIELDS[cls].split()
    for f in fields:
        if f.default is not dataclasses.MISSING:
            value = f.default
        elif f.default_factory is not dataclasses.MISSING:
            value = f.default_factory()
        else:
            continue
        if f.name in DEFAULTS.get(cls, {}):
            assert value == DEFAULTS[cls][f.name]
        else:
            assert not value, f"{cls.__name__}.{f.name}"


@pytest.mark.parametrize("cls", FIELDS, ids=IDS)
def test_a_record_is_frozen_and_does_not_show_what_a_person_typed(cls):
    record = cls(**{f.name: f"<{f.name}>" for f in dataclasses.fields(cls)})
    hidden = set(SECRETS.get(cls, "").split())
    for f in dataclasses.fields(cls):
        assert (f"<{f.name}>" in repr(record)) is (f.name not in hidden), f.name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, dataclasses.fields(cls)[0].name, "other")


def test_two_records_do_not_share_a_mutable_default():
    assert R.StoredConfig("s").data is not R.StoredConfig("s").data
    assert R.ActiveMember("s", 1).exams_passed is not R.ActiveMember("s", 1).exams_passed


# ── the contract of a loan ───────────────────────────────────────────────────────────────────────────

def test_a_loan_becomes_the_contract_the_book_repays():
    loan = R.Loan("scope-1", 31, 17, TERMS, opened_at="2031-01-23")
    assert R.contract_of(loan) == Contract(sponsor=17, due_on=DUE, repay_pct=45)
    assert R.contract_of_member(R.Member("scope-1", 31, loan=loan)) == R.contract_of(loan)
    assert R.contract_of_member(R.Member("scope-1", 31)) is None
    assert R.contract_of(None) is None and R.contract_of_member(None) is None


@pytest.mark.parametrize("change", [
    {"due_on": None}, {"due_on": "2031-03-09"}, {"due_on": dt.datetime(2031, 3, 9)},
    {"repay_pct": -1}, {"repay_pct": 101}, {"repay_pct": "45"}, {"repay_pct": True}, {"repay_pct": 45.0},
    {"repay_pct": float("inf")}, {"repay_pct": float("nan")}, {"repay_pct": None}],
    ids=lambda c: "-".join(f"{k}:{v}" for k, v in c.items()))
def test_terms_that_cannot_be_read_repay_nobody(change):
    assert R.contract_of(R.Loan("scope-1", 31, 17, dataclasses.replace(TERMS, **change))) is None


@pytest.mark.parametrize("sponsor", [0, -17, 1 << 30, True, "17", 17.0, None, float("inf"), 31])
def test_a_sponsor_who_is_not_another_hero_is_paid_nothing(sponsor):
    assert R.contract_of(R.Loan("scope-1", 31, sponsor, TERMS)) is None


@pytest.mark.parametrize("sponsor, pct", [(1, 0), ((1 << 30) - 1, 100)])
def test_the_edges_are_inside(sponsor, pct):
    loan = R.Loan("scope-1", 31, sponsor, dataclasses.replace(TERMS, repay_pct=pct))
    assert R.contract_of(loan) == Contract(sponsor, DUE, pct)


@pytest.mark.parametrize("loan", [
    SimpleNamespace(), SimpleNamespace(terms=None, sponsor=17), SimpleNamespace(terms=TERMS)],
    ids=["nothing", "no terms", "no sponsor"])
def test_an_object_that_is_not_a_loan_is_none(loan):
    assert R.contract_of(loan) is None
