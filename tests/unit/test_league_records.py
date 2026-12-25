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
    R.Loan: "scope hero sponsor terms opened_on",
    R.StoredExam: "rev sheet",
    R.Term: "started_at round warned_at alerted_at out_at",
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
#: What each field is when the caller leaves it out. A field that is not here has to be given. A member nobody
#: said is active is blocked, and a send nobody said arrived did not.
DEFAULTS = {
    R.Member: dict(
        contact="", channel="", name="", title=0, title_by="cert_site", age_band=0, state="blocked",
        title_at=None, certificate_day=None, created_at=None, entry_group="", sponsor=None,
        sponsor_set=False, sponsor_confirmed=False, github="", public=False, public_name="", request=None,
        exit=None, loan=None),
    R.TitleRequest: dict(
        from_title=0, to_title=1, origin="member", sponsor=None, state="aberto", opened_at=None,
        sponsor_at=None, decided_at=None, decided_by=None),
    R.Exit: dict(left_at=None, by=""),
    R.Loan: dict(opened_on=None),
    R.StoredExam: dict(rev=0, sheet=None),
    R.Term: dict(started_at=None, round=1, warned_at=None, alerted_at=None, out_at=None),
    R.ActiveMember: dict(contact="", channel="", title=0, term=R.Term(), exams_passed={}),
    R.Room: dict(
        kind="sala", name="", title=None, channel="", group="", invite="", course="", minimum=0,
        capacity=None, state="planejada", story="", story_version=0, edition=0, starts_on=None, ends_on=None,
        parent="", origin_scene="", created_at=None, updated_at=None),
    R.Waiting: dict(contact="", title=0, channel="", room=None, state="esperando", since=None, told_at=None,
                    joined_at=None),
    R.QueueItem: dict(key="", contact="", shown_name="", outcome="", message="", id=0, batch=None,
                      received_at=None),
    R.Batch: dict(channel="", group="", subject="", size=0, state="enviando", attempts=0, created_at=None,
                  next_attempt_at=None, sent_at=None),
    R.ReadyGroup: {},
    R.Sent: dict(day="", contact="", ref="", ok=False, id=0, sent_at=None),
    R.StoredConfig: dict(data={}, version=0, updated_at=None, updated_by=""),
}
#: The fields that reach a person, a room or a group, and with them the id that can have a phone number in it.
ADDRESSES = {
    R.Member: "contact entry_group", R.ActiveMember: "contact", R.Room: "id group invite parent",
    R.Waiting: "contact room", R.QueueItem: "group key contact", R.Batch: "group", R.ReadyGroup: "group",
    R.Sent: "contact ref",
}
#: What else a record does not show: what a person typed, and who did it.
TYPED = {
    R.Member: "name github public_name", R.Exit: "by", R.StoredExam: "sheet", R.Room: "name",
    R.QueueItem: "shown_name", R.StoredConfig: "data updated_by",
}
IDS = [cls.__name__ for cls in FIELDS]


def test_every_record_is_listed():
    assert set(FIELDS) == {getattr(R, n) for n in R.__all__ if dataclasses.is_dataclass(getattr(R, n))}


@pytest.mark.parametrize("cls", FIELDS, ids=IDS)
def test_the_fields_their_order_and_their_defaults(cls):
    fields = dataclasses.fields(cls)
    assert [f.name for f in fields] == FIELDS[cls].split()
    missing = dataclasses.MISSING
    left_out = {f.name: f.default if f.default is not missing else f.default_factory()
                for f in fields if f.default is not missing or f.default_factory is not missing}
    # ``0``, ``""``, ``False`` and ``None`` are four answers, so the kind counts as much as the value.
    assert {name: (type(value), value) for name, value in left_out.items()} == {
        name: (type(value), value) for name, value in DEFAULTS[cls].items()}


@pytest.mark.parametrize("cls", FIELDS, ids=IDS)
def test_a_record_is_frozen_and_does_not_show_what_a_person_typed(cls):
    record = cls(**{f.name: f"<{f.name}>" for f in dataclasses.fields(cls)})
    hidden = set(f"{ADDRESSES.get(cls, '')} {TYPED.get(cls, '')}".split())
    for f in dataclasses.fields(cls):
        assert (f"<{f.name}>" in repr(record)) is (f.name not in hidden), f.name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, dataclasses.fields(cls)[0].name, "other")


@pytest.mark.parametrize("cls", ADDRESSES, ids=lambda cls: cls.__name__)
def test_no_address_and_no_id_of_a_group_is_printed(cls):
    marker = "@@ADDRESS@@"
    hidden = ADDRESSES[cls].split()
    record = cls(**{**{f.name: 7 for f in dataclasses.fields(cls)}, **dict.fromkeys(hidden, marker)})
    assert [getattr(record, name) for name in hidden] == [marker] * len(hidden)
    for shown in (repr(record), str(record), f"{record}", "%s" % (record,), repr([record])):
        assert marker not in shown and "scope" in shown


def test_a_new_field_with_an_address_has_to_be_listed():
    reaches = {"contact", "group", "room", "parent", "key", "ref", "entry_group", "invite"}
    for cls, names in FIELDS.items():
        assert reaches & set(names.split()) <= set(ADDRESSES.get(cls, "").split()), cls.__name__


def test_two_records_do_not_share_a_mutable_default():
    assert R.StoredConfig("s").data is not R.StoredConfig("s").data
    assert R.ActiveMember("s", 1).exams_passed is not R.ActiveMember("s", 1).exams_passed


# ── the contract of a loan ───────────────────────────────────────────────────────────────────────────

def test_a_loan_becomes_the_contract_the_book_repays():
    loan = R.Loan("scope-1", 31, 17, TERMS, opened_on="2031-01-23")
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
