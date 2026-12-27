"""``date_mentions`` — the reader of EVERY date named in a free sentence.

`resolve_date` reads the ONE expression a model hands a tool; `date_mentions` reads the
contact's whole sentence, for the host to check a held write's date against the one the contact
asked for (`cogno_host.asked_clock`). They are two doors over ONE set of rules: each mention is
resolved the SAME way `resolve_date` resolves it, so the pair can never disagree about a single
expression. The difference is the READING — `date_mentions` is whole-word and returns every
date, where `resolve_date` reads by sub-string and takes the first match.

These pin:
* the two doors agree form by form (the "one definition, two ports" property);
* the whole-word reading and the pt collision guard, which is exactly what a free sentence
  needs and the single-expression reader cannot give;
* each FORM the reader knows, on synthetic sentences invented for the test: every date read,
  no trap misread into a false date.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from cogno_praxis.scheduler import SchedulerError, SchedulerService, date_mentions, format_date, service
from cogno_praxis.scheduler.store import InMemoryAppointmentStore


def _svc(today: date) -> SchedulerService:
    return SchedulerService(InMemoryAppointmentStore(), today=lambda: today)


# ── one definition, two ports ────────────────────────────────────────────────────────────
#: Every form `resolve_date` resolves, each read in isolation. `date_mentions` must return
#: EXACTLY the one date `resolve_date` gives — the guarantee that the free-text door and the
#: single-expression door never disagree about what an expression means.
_TWO_PORT_FORMS = [
    "hoje", "amanhã", "amanha", "depois de amanhã", "today", "tomorrow",
    "day after tomorrow", "segunda", "terça", "quarta", "quinta", "sexta",
    "sábado", "domingo", "monday", "friday", "sexta que vem", "próxima sexta",
    "09/07", "9/7", "11/07", "9-7-26", "04/09/2026", "2026-07-11",
    "9 de julho", "11 de julho", "9 July 2026", "July 7",
    # the short Portuguese months, and the four that need «de»
    "15 de abr", "15 abr", "3 de fev", "9 de mai de 2027", "15 abr. 2028", "abr 15",
    "15 de ago", "15 de set", "15 de out", "3 de dez de 2027",
    # Spanish
    "hoy", "mañana", "pasado mañana", "mañana por la mañana", "lunes", "el martes", "miércoles",
    "el jueves que viene", "viernes por la mañana", "el próximo viernes a las 10:00",
    "15 de enero", "el 15 de enero", "15 de enero de 2028", "15 de enero del 2028",
    "15 de enero, 2028", "3 de julio", "enero 15", "enero 15 de 2028", "enero 15 a las 10",
    "el martes 7 de julio", "7 de julio, martes", "10:00 del July 4",
]


@pytest.mark.parametrize("form", _TWO_PORT_FORMS)
def test_each_form_reads_the_same_date_as_resolve_date(form):
    today = date(2026, 7, 6)              # a Monday
    svc = _svc(today)
    resolved = date.fromisoformat(svc.resolve_date(form))
    assert date_mentions(form, today) == [resolved], (
        f"{form!r}: the two doors over one parser disagree")


def test_the_two_doors_read_a_free_sentence_differently_on_purpose():
    """`resolve_date` reads by sub-string the one expression a model passes it, so "a segunda
    opção" is Monday to it — right for a tool argument, wrong for a sentence. `date_mentions`
    reads by whole word and guards the pt ordinal, so the sentence yields no false day."""
    today = date(2026, 7, 6)
    assert _svc(today).resolve_date("a segunda opção") == "2026-07-13"   # sub-string: Monday
    assert date_mentions("a segunda opção às 10h", today) == []         # whole word + guard


# ── the pt collision guard and the ranges of "dia N" ─────────────────────────────────────
@pytest.mark.parametrize("sentence", [
    "quero a segunda opção, às 10h",      # ordinal, not Monday
    "é a terceira vez que peço",          # 'terceira' is not 'terça' at all
    "a segunda via do boleto",            # ordinal
    "pode ser a quinta parte?",           # ordinal
    "dia 45",                             # day-of-month out of range
    "dia 0 não existe",                   # idem
    "sabadão combinado",                  # not 'sábado' — whole word only
    "traga os últimos 30 dias",           # '30 dias' is a span, never 'dia 30'
])
def test_a_trap_yields_no_date(sentence):
    assert date_mentions(sentence, date(2026, 7, 6)) == []


def test_a_weekday_that_is_not_an_ordinal_still_reads():
    today = date(2026, 11, 13)            # a Friday
    assert date_mentions("hoje não dá, marca para sexta", today) == [
        date(2026, 11, 13), date(2026, 11, 20)]      # reads hoje AND next sexta (host splits them)
    assert date_mentions("segunda-feira às 15h", today) == [date(2026, 11, 16)]


def test_dia_n_is_the_next_day_of_month_today_or_later():
    assert date_mentions("marca pro dia 23", date(2026, 11, 4)) == [date(2026, 11, 23)]
    assert date_mentions("o dia 3 serve", date(2026, 11, 4)) == [date(2026, 12, 3)]  # rolled
    # "dia 30/09" is the slash date, read once — never also "dia 30"
    assert date_mentions("dia 30/09", date(2026, 9, 5)) == [date(2026, 9, 30)]
    # "dia 9 de julho" is the written form, read once — never also "dia 9"
    assert date_mentions("dia 9 de julho", date(2026, 7, 1)) == [date(2026, 7, 9)]


def test_dia_n_rolls_across_the_month_and_year_boundaries():
    # Nov has 30 days, so "dia 31" skips to December (the impossible Nov 31 is passed over).
    assert date_mentions("dia 31", date(2026, 11, 4)) == [date(2026, 12, 31)]
    # A day already past this month, late in December, rolls into next YEAR.
    assert date_mentions("dia 3", date(2026, 12, 10)) == [date(2027, 1, 3)]


def test_an_impossible_calendar_date_is_no_date():
    # An ISO shape with an out-of-range month/day, and an explicit-year dd/mm that cannot exist,
    # are both dropped rather than raising.
    assert date_mentions("na data 2026-13-40 nada", date(2026, 7, 6)) == []
    assert date_mentions("31/02/2026 não existe", date(2026, 7, 6)) == []


def test_depois_de_amanha_is_not_counted_as_amanha_too():
    today = date(2026, 7, 6)
    assert date_mentions("depois de amanhã", today) == [date(2026, 7, 8)]


def test_an_empty_sentence_names_no_date():
    assert date_mentions("", date(2026, 7, 6)) == []
    assert date_mentions("bom dia, tudo bem?", date(2026, 7, 6)) == []


# ── every FORM, on synthetic sentences invented for the test ─────────────────────────────
#: One sentence per class the reader handles, written from scratch for this test (neutral,
#: generic — not derived from any real message), each asserting the WHOLE set of dates the
#: sentence names. ``today`` is a Monday, 2026-06-01. The expected dates follow `resolve_date`'s
#: rules: the next weekday strictly after today; a bare day/month rolled to today-or-later.
_ISO = date.fromisoformat
_BY_CLASS = [
    # (class, sentence, {iso dates})
    ("relativa", "pode ser amanhã?", {_ISO("2026-06-02")}),
    ("depois de amanhã", "fica para depois de amanhã então", {_ISO("2026-06-03")}),
    ("hoje + dd/mm (duas datas)", "hoje não, troque para 18/06",
     {_ISO("2026-06-01"), _ISO("2026-06-18")}),
    ("dia N sem mês", "encerra no dia 23", {_ISO("2026-06-23")}),
    ("dia N, outro", "o dia 9 fica bom", {_ISO("2026-06-09")}),
    ("dia da semana", "combinamos na quinta", {_ISO("2026-06-04")}),
    ("N de <mês>", "a entrega é 9 de julho", {_ISO("2026-07-09")}),
    ("ISO", "o prazo é 2026-08-15", {_ISO("2026-08-15")}),
    ("duas dd/mm numa frase", "de 10/06 para 12/06",
     {_ISO("2026-06-10"), _ISO("2026-06-12")}),
    ("mês por extenso só", "qualquer dia de agosto", set()),      # a span, no single day
    ("intervalo", "na próxima semana", set()),
    ("armadilha: contagem", "nos últimos 30 dias", set()),       # '30 dias' is not 'dia 30'
    ("armadilha: dia fora de 1–31", "o dia 45 não existe", set()),
]


@pytest.mark.parametrize("cls,sentence,expected", _BY_CLASS, ids=[c[0] for c in _BY_CLASS])
def test_each_form_reads_its_dates_and_misreads_none(cls, sentence, expected):
    assert set(date_mentions(sentence, date(2026, 6, 1))) == expected, cls


def test_resolve_date_really_rejects_the_spans_that_name_no_day():
    """A guard on the guard: `resolve_date` must actually REJECT a vague week or a month — so the
    empty cases above are proving the shared rules, not a reader that simply reads nothing."""
    svc = _svc(date(2026, 9, 6))
    for span in ("próxima semana", "setembro", "esse mês"):
        with pytest.raises(SchedulerError):
            svc.resolve_date(span)


# ── a short month, and Spanish ───────────────────────────────────────────────────────────
#: A Friday. The 15th of its own month is still ahead, so a month that is not read shows: the sentence
#: would name 15 March.
_MARCH_6 = date(2026, 3, 6)


@pytest.mark.parametrize("sentence,expected", [
    ("dia 15 de abr", "2026-04-15"),
    ("marca para o dia 15 de abr às 10h", "2026-04-15"),
    ("15 de fev", "2027-02-15"),
    ("dia 15 mai", "2026-05-15"),
    ("15 de out", "2026-10-15"),
    ("dia 3 de dez", "2026-12-03"),
    ("dia 20 de set de 2027", "2027-09-20"),
    ("dia 15 de enero", "2027-01-15"),
    ("el día 15 de enero a las 9", "2027-01-15"),
    ("quiero el 15 de octubre", "2026-10-15"),
    ("15 de setiembre", "2026-09-15"),
    ("el 3 del junio", "2026-06-03"),
])
def test_the_month_after_a_day_is_that_month(sentence, expected):
    """A month the table did not know left «dia 15» alone, and the 15th of this month is a wrong date."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]


@pytest.mark.parametrize("sentence,expected", [
    ("10 out of 10", []),
    ("2 set menus", []),
    ("há 3 ago", []),
    ("dia 10 dez pessoas", ["2026-03-10"]),
    ("dia 10 out of office", ["2026-03-10"]),
])
def test_an_everyday_word_is_a_month_only_after_de(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence,expected", [
    ("às 10 Júlio", []),
    ("com o Júlio 10/08", ["2026-08-10"]),
    ("dia 10 Júlio não pode", ["2026-03-10"]),
    ("dia 10 de julio", ["2026-07-10"]),
    ("15 de junio", ["2026-06-15"]),
])
def test_a_person_called_julio_is_no_july(sentence, expected):
    """«julio» and the first name Júlio are one word without the accent: a month only after «de»."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence,expected", [
    ("15 de abr 10:00", ["2026-04-15"]),          # the month has its day: 10:00 is the hour
    ("15 de enero 10", ["2027-01-15"]),
    ("15   de   abr   10", ["2026-04-15"]),
    ("dia 15 de abr 2 pessoas", ["2026-04-15"]),
    ("15 abr 10h", ["2026-04-15"]),
    ("15 abr 10:00", ["2026-04-15"]),
    ("en mayo 2 personas", []),                   # a count, not a day
    ("mayo 2,5 horas", []),
    ("abr 10:30", []),
    ("10 abr 15", []),                            # which of the two is the day?
    ("às 10:30 abr 15", []),                      # nor is the end of an hour a day
    ("15/04 abr", ["2026-04-15"]),                # nor the month of a date
    ("enero 15", ["2027-01-15"]),
    ("marca enero 15 a las 10", ["2027-01-15"]),
    ("abr 15 às 10h com a Ana Beatriz", ["2026-04-15"]),
])
def test_a_number_near_a_month_is_its_day_only_when_nothing_else_claims_it(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence,expected", [
    ("15 de enero de 2028", "2028-01-15"),
    ("15 de enero del 2028", "2028-01-15"),
    ("15 de enero, 2028", "2028-01-15"),
    ("15 abr. 2028", "2028-04-15"),
    ("15 de abr. de 2028", "2028-04-15"),
    ("15 abr., 2028", "2028-04-15"),
    ("enero 15 de 2028", "2028-01-15"),
    ("enero 15 del 2028 a las 10", "2028-01-15"),
    ("enero 15, 2028 tengo cita", "2028-01-15"),
    ("15 de abril, 2000 reais", "2026-04-15"),    # a price is not a year
])
def test_a_written_year_is_the_year(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]


@pytest.mark.parametrize("sentence,expected", [
    ("el lunes", ["2026-03-09"]),
    ("¿puede ser el viernes?", ["2026-03-13"]),   # today is Friday: the next one
    ("el miércoles 10:00", ["2026-03-11"]),
    ("hoy", ["2026-03-06"]),
    ("mañana", ["2026-03-07"]),
    ("manana a las 10", ["2026-03-07"]),
    ("pasado mañana", ["2026-03-08"]),
    ("mañana por la mañana", ["2026-03-07"]),
    ("hoy no puedo, mañana sí", ["2026-03-06", "2026-03-07"]),
    ("lunes o martes", ["2026-03-09", "2026-03-10"]),
    ("mañana o pasado", ["2026-03-07", "2026-03-08"]),
    ("mañana o pasado mañana", ["2026-03-07", "2026-03-08"]),
    ("¿pasado mañana, tarde o noche?", ["2026-03-08"]),
])
def test_the_spanish_days_are_read(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence", [
    "a las 9 de la mañana", "una mañana", "esta mañana", "esa mañana", "cada mañana", "toda mañana",
    "otra mañana", "la misma mañana", "a media mañana", "aquella mañana", "alguna mañana libre",
    "ninguna mañana", "cualquier mañana", "a primera mañana",
    "¿mañana o tarde?", "¿mañana, tarde o noche?", "mañana/tarde", "mañana y la tarde",
    "el turno mañana", "antes de mañana", "desde mañana", "¡hasta mañana!", "las mañanas",
    "hoy en día", "de hoy en adelante", "de hoy en ocho",
])
def test_a_morning_is_no_day(sentence):
    assert date_mentions(sentence, _MARCH_6) == []


@pytest.mark.parametrize("sentence", [
    "los lunes", "cada martes", "un lunes", "algún viernes", "ningún lunes", "cualquier jueves",
    "el lunes pasado", "el pasado lunes", "el último lunes", "viernes santo",
    "el viernes de la próxima semana", "el primer lunes de abril", "el segundo martes del mes",
    "el tercer jueves", "el cuarto viernes", "lunes 17", "el viernes, 21", "martes 2 personas",
    "después del lunes", "a partir del martes", "antes del viernes", "hasta el jueves",
    "desde el lunes hasta el viernes", "del lunes al viernes",
    "the smartest choice",                       # «martes» is inside
])
def test_a_spanish_weekday_that_is_not_the_next_one_is_no_day(sentence):
    assert date_mentions(sentence, _MARCH_6) == []


@pytest.mark.parametrize("sentence,expected", [
    ("el martes 7 de abril", "2026-04-07"),
    ("7 de abril, martes", "2026-04-07"),
    ("07/04 (martes)", "2026-04-07"),
    ("martes 07/04", "2026-04-07"),
    ("hoy viernes", "2026-03-06"),
    ("el lunes mañana", "2026-03-09"),            # Monday morning
    ("15 de abril mañana", "2026-04-15"),
    ("enero 15 viernes", "2027-01-15"),
])
def test_a_day_said_twice_is_one_day(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]


@pytest.mark.parametrize("sentence,expected", [
    ("15 abr\n16 abr\n17 abr", ["2026-04-15", "2026-04-16", "2026-04-17"]),
    ("abr 15 ou abr 16", ["2026-04-15", "2026-04-16"]),
    ("abr 15\nabr 16", ["2026-04-15", "2026-04-16"]),
    ("15 de abr ou na segunda", ["2026-03-09", "2026-04-15"]),
    ("enero 15 o el lunes", ["2026-03-09", "2027-01-15"]),
    ("7 de abril o el martes", ["2026-03-10", "2026-04-07"]),   # 7 April is a Tuesday, and not that one
    ("enero 15 al 20 de enero", ["2027-01-15", "2027-01-20"]),
    ("el 15 o 16 de enero", ["2027-01-15", "2027-01-16"]),
    ("15 e 16 de abr", ["2026-04-15", "2026-04-16"]),
    ("del 15 al 20 de octubre", ["2026-10-15", "2026-10-20"]),
    ("entre el 15 y el 20 de enero del 2028", ["2028-01-15", "2028-01-20"]),
    ("enero 15 o 16", []),                        # the second has no month to be read by
    ("enero 15, 16 y 17", []),
    ("enero 15 a 20", []),
])
def test_one_day_of_several_is_never_read_alone(sentence, expected):
    """One date read out of two is worse than none: the caller compares a text that names exactly one."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence", ["15 e 16 de abril", "15 e 16 de abr", "15 y 16 de abril", "15 to 16 April"])
def test_a_list_before_a_month_reads_its_first_day_too(sentence):
    """Before a full name it was the last day alone, and the 16th was booked for «15 e 16 de abril»."""
    assert date_mentions(sentence, _MARCH_6) == [date(2026, 4, 15), date(2026, 4, 16)]


def test_a_weekday_of_another_day_is_a_second_day():
    assert date_mentions("7 de abril o el lunes", _MARCH_6) == [date(2026, 3, 9), date(2026, 4, 7)]


@pytest.mark.parametrize("expression", [
    "a las 9 de la mañana", "lunes 17", "lunes o martes", "the smartest choice", "10 out of 10", "15 out",
    "del 15 al 20 de enero", "15 de enero al 20 de enero", "mañana o el 15 de enero o el 20 de enero",
    "15 o 16 de enero", "mañana o pasado", "hoy, día 10", "dia 10", "enero", "seg", "mon", "lun",
])
def test_resolve_date_refuses_what_names_no_single_day(expression):
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(expression)


@pytest.mark.parametrize("sentence", [
    "15 de abril, de 1500 a 2000 reais", "15 de abril. De 1200 a 1500 reais", "15 de abril, del 2000 pesos",
    "abril 15, de 1500 a 2000 reais", "abril 15 de 2000 reais", "15 de abril del 2000 pesos",
    "15 de abril 2000 reais", "15 de abril, 2050 reais", "15 abr. 2050 pesos", "15 de abril, 2030 pessoas",
    "15 de abril, 2050,00",
])
def test_an_amount_or_a_count_after_a_date_is_no_year(sentence):
    """Four digits that count something are no year, wherever they stand."""
    assert date_mentions(sentence, _MARCH_6) == [date(2026, 4, 15)]
    assert _svc(_MARCH_6).resolve_date(sentence) == "2026-04-15"


@pytest.mark.parametrize("sentence,expected", [
    ("15 de dez/2027", "2027-12-15"), ("dia 15 de abr/2027", "2027-04-15"), ("3 ene / 2028", "2028-01-03"),
    ("15 de abril/2027", "2027-04-15"), ("enero 15/2027", "2027-01-15"),
])
def test_a_year_after_a_slash_is_the_year(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]


@pytest.mark.parametrize("sentence,expected", [
    ("lunes o martes 10 am", ["2026-03-09", "2026-03-10"]),
    ("el lunes o el martes 10 de la mañana", ["2026-03-09", "2026-03-10"]),
    ("lunes 10 am o martes", ["2026-03-09", "2026-03-10"]),
    ("el jueves 9 horas o el viernes", ["2026-03-12", "2026-03-13"]),
    ("el viernes 3 de la tarde", ["2026-03-13"]),
    ("lunes 16", ["2026-03-16"]),                               # the 16th, and no hour
])
def test_the_hour_after_a_spanish_weekday_hides_no_day(sentence, expected):
    """«martes 10» is a day of the month; «martes 10 am» is a Tuesday. Left out, it made «lunes o martes 10 am»
    one day, the Monday."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence,expected", [
    ("15 de abr, 20500 reais", ["2026-04-15"]),                 # five digits are no year
    ("15 de abr, 2120", ["2026-04-15"]),                        # nor is a year after 2099
    ("a las 10.30 abr", []), ("a las 10-30 abr", []),           # the end of an hour, and no 30 April
    ("10 abr. 15", []),                                         # either number could be the day
    ("15 e o 16 de abr", ["2026-04-15", "2026-04-16"]),
    ("7 de abril e el martes", ["2026-03-10", "2026-04-07"]),
    ("de hoy en quince", []),
    ("15 de abril de 2027,10:30", ["2027-04-15"]), ("15 de abril de 2027,10h", ["2027-04-15"]),
    ("dia 30-09", ["2026-09-30"]), ("dia 30.09", ["2026-09-30"]),
])
def test_the_edges_of_a_written_date(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence,expected", [
    ("Data: 15 de abril de 2027\nHora: 10h", "2027-04-15"),
    ("Data: 15 de abril de 2027 Hora: 10:00", "2027-04-15"),
    ("15 de abril de 2027 hora 10:00", "2027-04-15"),
    ("15 de janeiro de 2026\r\nHora: 10h", "2026-01-15"),
    ("15 de abril de 2027\nPessoas: 4", "2027-04-15"), ("15 de abril de 2027 Pessoas : 4", "2027-04-15"),
    ("15 April 2027\nPeople: 4", "2027-04-15"), ("April 15, 2027\nH 10:00", "2027-04-15"),
    ("15 de abril, 2027\nHoras: 2", "2027-04-15"), ("15 de enero de 2028\nPersonas: 4", "2028-01-15"),
])
def test_a_label_after_a_date_does_not_take_its_year(sentence, expected):
    """«Hora: 10h» is the next field of a booking and counts nothing. Without its year, «15 de abril de 2027»
    was the next 15 April, and a date that is over was one to come."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("sentence", [
    "15 de abril de 2027,10 horas", "15 de abril de 2027,10 da manhã", "15 de abril de 2027,08 da noite",
    "15 April 2027,10 am", "15 de abril de 2027.10 de la mañana", "15 de abril de 2027,15h30",
    "15 de abril de 2027,100 pessoas",
])
def test_an_hour_after_a_year_is_not_its_cents(sentence):
    """A comma with no space after it, as people type. Three digits are no cents either."""
    assert date_mentions(sentence, _MARCH_6) == [date(2027, 4, 15)]


@pytest.mark.parametrize("sentence,expected", [
    ("lunes 16\nHora: 10:00", "2026-03-16"), ("lunes 9 Hora: 10:00", "2026-03-09"), ("el lunes 16\nhora 10", "2026-03-16"),
    ("martes 17\r\nHoras: 2", "2026-03-17"), ("el jueves 19\nH 10:00", "2026-03-19"),
])
def test_a_label_does_not_turn_a_day_of_the_month_into_an_hour(sentence, expected):
    """«lunes 16» has its day of the month. Taken for an hour, it was the Monday before it."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]


@pytest.mark.parametrize("sentence,expected", [
    ("15 de abril, 2050 convidados", "2026-04-15"), ("15 de abril. 2050 convidados", "2026-04-15"),
    ("15 de abril 2050 convidados", "2026-04-15"), ("15 abr. 2045 invitados", "2026-04-15"),
    ("April 15, 2060 guests", "2026-04-15"), ("enero 15, 2050 invitados", "2027-01-15"),
    ("15 de abril, 2050", "2050-04-15"), ("15 de abril, 2050 às 10h", "2050-04-15"),
    ("15 de abril, 2050 das 9 às 10", "2050-04-15"), ("15 de abril, 2050\nTemos vagas?", "2050-04-15"),
    ("15 de abril, 2050 Convidados: 4", "2050-04-15"),
])
def test_a_number_too_far_to_be_a_year_counts_what_a_plural_names(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


# ── a date that is not certain is a question, and never another day ──────────────────────
@pytest.mark.parametrize("sentence", [
    "15 de abril, 2030 convidados", "15 de abril, 2050 kg", "April 15, 2031 chairs",              # a year or a count?
    "15 de abril de 2027 reais", "15 de abril, 2027 €", "15 de abril, 2027 pessoas", "15 de abril de 2030 convidados",
    "15 de abril de 2039 aulas", "15 de abril de 2050 convidados", "15 de abril, 2031 Pessoas 4",
    "15 de abril, 2031,15 pessoas", "15 de abril, 27 para 2 pessoas", "15 de abril, 27 antes das 10",
    "15/04, 2027", "15/04 (2027)", "15 de abril (2027)", "15 de abril - 2027", "15 de abril em 2027",
    "15 de abril do ano de 2027", "maio 15. 2028", "29 de novembro, de 2019",
    "15 de abril de 27", "15/04, 27", "15 de abr 27", "15 de abril/27 para 2 pessoas",
    "segunda, 15 de abril de 27", "hoje não, 15 de abril de 27", "lunes, 15 de abril de 27",      # nor the word beside it
    "segunda, 15/04 (2027)", "15 de abril 27",
])
def test_a_date_with_two_possible_years_is_not_read(sentence):
    """It was the next 15 April, or a day of 2030: a booking in another year, that nobody saw."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence,expected", [
    ("15 de abril de 2027,15 pessoas", "2027-04-15"), ("15 de abril de 2027 Real Madrid", "2027-04-15"),
    ("15 de abril de 2027 Horas 10:00", "2027-04-15"), ("15/04 de 2027 $50", "2027-04-15"),
    ("29 de fevereiro de 2028,15 pessoas", "2028-02-29"), ("15/04 de 2027", "2027-04-15"),
    ("15/04 de 2031", "2031-04-15"), ("15 de abril de 2039 na sala 2", "2039-04-15"),
    ("15 de abril do ano q vem", "2027-04-15"), ("15/04 do próximo ano", "2027-04-15"),
    ("15 de abril del año que viene", "2027-04-15"), ("April 15 next year", "2027-04-15"),
    ("15 de janeiro deste ano", "2026-01-15"), ("15 de abril do ano passado", "2025-04-15"),
    ("15 de abril 2500 usd", "2026-04-15"), ("15 de abril 1200 convidados", "2026-04-15"),        # no years at all
    ("15 de abril de 2030h", "2026-04-15"), ("15 de abril, 2050,00 reais", "2026-04-15"),
    ("15/04, 27 pessoas", "2026-04-15"), ("15 de abril, 27 convidados", "2026-04-15"),
    ("15 de abril, 26", "2026-04-15"), ("15/04, 10", "2026-04-15"),
])
def test_a_year_that_is_certain_is_the_year(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("sentence,expected", [
    ("segunda, 16 de março", "2026-03-16"), ("segunda-feira, 16 de março de 2026", "2026-03-16"),
    ("Monday, March 16", "2026-03-16"), ("16/03 (segunda)", "2026-03-16"), ("sexta dia 20", "2026-03-20"),
    ("sábado 14 de marzo", "2026-03-14"), ("15 de abril com o Dr. Domingos", "2026-04-15"),
    ("hoje, sexta-feira", "2026-03-06"), ("segunda 9", "2026-03-09"), ("Monday the 9th", "2026-03-09"),
    ("segunda 10h", "2026-03-09"), ("segunda 10 da manhã", "2026-03-09"), ("segunda 4 pessoas", "2026-03-09"),
    ("sexta de manhã", "2026-03-13"), ("sexta que vem", "2026-03-13"), ("segunda às 14.30", "2026-03-09"),
])
def test_a_weekday_beside_its_date_is_that_date(sentence, expected):
    """«segunda, 16 de março» was the next Monday, the 9th: the words `format_date` itself hands over."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("expression", [
    "segunda 17", "Monday the 17th", "sexta, 21", "segunda 4 às 10",       # no such day soon, or from 4 to 10
    "sexta 13, ano que vem", "lunes 13, 2027", "segunda 16, na semana que vem", "segunda 16 ou 17", "Monday 3rd floor",
    "primeira segunda de abril", "segunda sexta do mês", "sexta passada", "última sexta", "sexta-feira santa",
    "na outra terça", "domingo da semana que vem", "esta semana, quinta", "daqui a duas semanas, na terça",
    "segunda semana de abril", "minha segunda consulta", "todas as segundas", "daqui a duas terças",
])
def test_a_weekday_that_may_not_be_the_next_one_is_no_day(expression):
    assert date_mentions(expression, _MARCH_6) == []
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(expression)


@pytest.mark.parametrize("sentence", [
    "semana que vem, na terça", "terça, semana que vem", "terça-feira da próxima semana", "semana q vem na terça às 10h",
    "terça semana que vem", "terça-feira semana que vem às 10h", "Tuesday next week", "martes semana que viene",
    "next week on Tuesday", "la próxima semana el martes",
])
def test_a_weekday_of_next_week_is_read_only_when_the_next_one_is_of_it(sentence):
    """Said on a Monday, «semana que vem, na terça» was the day after. On a Sunday the week may begin that day."""
    assert date_mentions(sentence, _MARCH_6) == [date(2026, 3, 10)]
    for today in (date(2026, 3, 8), date(2026, 3, 9)):
        assert date_mentions(sentence, today) == []
        with pytest.raises(SchedulerError):
            _svc(today).resolve_date(sentence)


@pytest.mark.parametrize("sentence,expected", [
    ("esta semana, quinta", ["2026-03-12"]), ("essa semana que vem, na quinta", []), ("quinta da outra semana", []),
    ("dia 5 do mês que vem", ["2026-04-05"]), ("dia 25 do mês que vem", []),
    ("daqui a 3 dias, na quinta", ["2026-03-12"]),
])
def test_a_day_is_of_the_week_or_the_month_that_is_said(sentence, expected):
    monday = date(2026, 3, 9)
    assert date_mentions(sentence, monday) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("expression,named", [
    ("segunda, 17 de março", ["2026-03-09", "2026-03-17"]),                # 17 March is a Tuesday
    ("16 de março ou na segunda", ["2026-03-09", "2026-03-16"]), ("sexta ou sábado", ["2026-03-07", "2026-03-13"]),
    ("hoje não dá, marca 15 de abril", ["2026-03-06", "2026-04-15"]),
    ("amanhã não posso, sexta sim", ["2026-03-07", "2026-03-13"]),
])
def test_resolve_date_refuses_two_days_instead_of_the_first_it_finds(expression, named):
    assert date_mentions(expression, _MARCH_6) == [date.fromisoformat(d) for d in named]
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(expression)


@pytest.mark.parametrize("sentence,expected", [
    ("15 de abril às 9.10", "2026-04-15"), ("April 15 9-10 am", "2026-04-15"), ("das 8-10 no dia 15/04", "2026-04-15"),
    ("lunes a las 9.10", "2026-03-09"),
    ("dia 10-12", "2026-12-10"), ("dia 10.12 às 10h", "2026-12-10"),       # and a day and a month still are
])
def test_an_hour_with_a_dot_or_a_dash_is_no_day_and_month(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("sentence", ["dia 15 ago", "dia 15 ago 2027", "dia 15 set às 10h", "dia 15 julio"])
def test_a_day_before_a_month_without_de_is_no_day_of_this_month(sentence):
    assert date_mentions(sentence, _MARCH_6) == []


# ── one day out of two, and a day that disagrees with the words beside it ─────────────────
@pytest.mark.parametrize("sentence,named", [
    ("from 8.10 to 9.10", ["2026-10-08", "2026-10-09"]),
    ("quarta ou 15/04", ["2026-03-11", "2026-04-15"]),                     # 15 April is a Wednesday, and not that one
    ("quarta não posso, 15/04 sim", ["2026-03-11", "2026-04-15"]), ("8/7 a quarta", ["2026-03-11", "2026-07-08"]),
    ("quinta, 8-10", ["2026-03-12", "2026-10-08"]), ("segunda 11.05", ["2026-03-09", "2026-05-11"]),   # or its hours
    ("7 a 8 de novembro 10:00", ["2026-11-07", "2026-11-08"]), ("31/3 e 15 de abril", ["2026-03-31", "2026-04-15"]),
    ("April 9 to 11 May", ["2026-04-09", "2026-05-11"]), ("¿tienen turno mañana o el martes?", ["2026-03-07", "2026-03-10"]),
])
def test_a_second_day_is_never_left_out(sentence, named):
    """A date beside a weekday took its place, whatever stood between them, and one of the two days was booked."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in named]
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence", [
    "terça, dia 14 do mês que vem", "Wednesday the 14th of next month",    # that day is another weekday
    "third Friday in July", "the second Monday", "a terceira sexta de julho",
    "Saturday, 7th April", "Monday, the 29th of June", "Thursday, the first of October",
    "quarta, 1º de abril", "terça, vinte e quatro de novembro", "siete de marzo o 17 de abril 10 am",
    "última quinta ou 22/10", "sexta passada ou 9/10", "última sexta 8.10",
    "every Friday from 9-11", "toda sexta das 9-11",
    "dia 3 de dez pessoas",                                                # December, or ten people
])
def test_a_day_that_cannot_be_told_hides_no_other(sentence):
    """The word that could be read was read alone: the next Wednesday for «quarta, 1º de abril»."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence", [
    "15 de abril, 2027 convidados", "15 de abril, 2027 férias", "15 de abril, 2027 new guests", "15 de abril, 2027 kg",
    "15 de abril, 2027 por pessoa", "15 abr. 2027 pessoas",
    "15 de abril de 2031 Dollars Club", "15 de abril 2031 Horas Extras", "15 de abril 2031 people will come",
    "15 de abril 2031,10",
])
def test_a_year_that_may_count_something_is_a_question(sentence):
    """After a comma a near year was the year whatever came after it, and before a name a far one was none."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence,expected", [
    ("tomorrow from 9-11", "2026-03-07"), ("15 de abril 10:00", "2026-04-15"), ("15 de abril 10-11h", "2026-04-15"),
    ("sexta-feira (17/04)", "2026-04-17"), ("sexta de manhã, dia 17/04", "2026-04-17"),
    ("17/04 às 10h, na sexta", "2026-04-17"), ("a primeira segunda, dia 6/7", "2026-07-06"),
    ("dia 5 do mês que vem, domingo", "2026-04-05"), ("April 15, 2027 guests", "2027-04-15"),
    ("15 de abril, 2027 às 10h", "2027-04-15"), ("15 de abril de 2027 com 2 pessoas", "2027-04-15"),
])
def test_one_day_said_with_its_hours_or_its_weekday_is_still_read(sentence, expected):
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


# ── a weekday with its day of the month ──────────────────────────────────────────────────
@pytest.mark.parametrize("sentence,expected", [
    ("segunda 16", "2026-03-16"), ("sexta, 20", "2026-03-20"), ("sexta 20, às 10h", "2026-03-20"),
    ("Monday the 16th", "2026-03-16"), ("Monday, 16", "2026-03-16"), ("el lunes 16", "2026-03-16"), ("viernes, 20", "2026-03-20"),
    ("segunda 16. Pode ser?", "2026-03-16"), ("Monday the 16th works", "2026-03-16"), ("segunda 16\nPessoas: 4", "2026-03-16"),
    ("(sexta 20) às 10h", "2026-03-20"), ("[sexta 20] às 10h", "2026-03-20"), ("*sexta 20* às 10h", "2026-03-20"),
    ("“sexta 20” às 10h", "2026-03-20"), ("«sexta 20» às 10h", "2026-03-20"), ("sexta 20 ? às 10h", "2026-03-20"),
    ("sexta 20! às 10h", "2026-03-20"), ("sexta 20; às 10h", "2026-03-20"), ("sexta 20... às 10h", "2026-03-20"),
    ("sexta, dia 20 às 10h", "2026-03-20"), ("Friday 20th at 10", "2026-03-20"), ("Friday the 20 at 10", "2026-03-20"),
    ("sexta 20, 9 ou 10h", "2026-03-20"), ("sexta 20, 2 ou 3 pessoas", "2026-03-20"), ("sábado 4 do mês que vem", "2026-04-04"),
    ("sexta 3", "2026-04-03"), ("Saturday the 4th of next month", "2026-04-04"),
    ("sexta 6", "2026-03-06"), ("domingo 5", "2026-04-05"),                # today, and 30 days from it
    ("segunda 9 às 10", "2026-03-09"),                                     # the next one, whatever the 10 is
    ("segunda 4 ou 5 pessoas", "2026-03-09"), ("segunda 10 e meia", "2026-03-09"), ("terça 9 e vinte", "2026-03-10"),
    ("terça 30 min", "2026-03-10"),
])
def test_a_weekday_with_its_day_of_the_month_is_that_day(sentence, expected):
    """The two say one day when they agree. An hour or a count beside a weekday is no such number."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("sentence,expected", [
    ("mesa sexta 20 pessoas 20h", "2026-03-13"), ("sexta, 3 adultos 19:30", "2026-03-13"),
    ("segunda 16 convidados 20:00", "2026-03-09"), ("Friday 20 people 8pm", "2026-03-13"),
    ("Friday 3 guests 7-ish", "2026-03-13"), ("terça 17 min 9h30", "2026-03-10"), ("quarta 1 pessoa 20h", "2026-03-11"),
    ("quinta, 19 reais 10 da manhã", "2026-03-12"), ("na próxima sexta 3 pessoas 10h", "2026-03-13"),
    ("sexta, 20/03, 4 pessoas 20h", "2026-03-20"), ("Friday 3-ish", "2026-03-13"), ("Friday 3-ish, 4 people", "2026-03-13"),
    ("sexta 20% de desconto", "2026-03-13"),
])
def test_a_count_before_its_hour_is_no_day_of_the_month(sentence, expected):
    """Every one of these numbers is the day of that weekday in the next 30 days. «sexta 20 pessoas 20h» was Friday the
    20th, a week after the day that was asked for."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(expected)]
    assert _svc(_MARCH_6).resolve_date(sentence) == expected


@pytest.mark.parametrize("sentence", [
    "sexta 3 adultos 2 crianças", "sexta 3 pessoas: Ana e Beto", "Friday 3 children 8pm", "sexta 20 cortes 10h",
    "sexta 20 unhas 15h", "Friday 20 class 8pm", "quarta 1 corte 10h", "quarta 1 corte: João", "quarta 1 hora 10h",
    "sexta 20 lá pelas 20h", "Friday 3 in the afternoon", "Friday 3 at night", "sexta 20 30", "viernes 20 00",
    "sexta, 20 99999-0000", "sexta 3 + 1 criança", "sexta 3, 4 ou 5h", "Friday 3, 4 or 5 pm", "sexta 3 – 4h", "sexta 3 - 4h",
    "sexta 3 / 4h",
])
def test_a_number_that_may_be_the_day_or_not_is_a_question(sentence):
    """It may be a count, an hour or a telephone, and the weekday with that number was answered."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence", [
    "sexta 3 no máximo", "sexta 3 no pix", "sexta 3 em dinheiro", "sexta 3 por dia", "sexta 3 de sinal", "sexta 3 na entrada",
    "sexta 3 (três) pessoas", "sexta 3° andar", "sexta 3 e depois 10", "viernes 3 en total", "viernes 3 con tarjeta",
    "sábado 4.º piso", "Friday 3 at most", "Friday 3 in total", "Friday 3 on card", "Friday 3-person table",
    "Friday the 3rd floor", "Friday, the 3rd class at 10", "Friday 3rd time 8 pm", "segunda 23, 0 ou 1h",
])
def test_a_count_that_no_rule_knows_is_a_question(sentence):
    """The next Friday is the 13th, and most of these were Friday 3 April."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence,day", [
    *[(sentence, 20) for sentence in (
        "sexta 20 às 10h", "sexta 20 10h", "sexta 20 9h30", "sexta 20 19:30, 4 pessoas", "Friday 20 9-11 am", "Friday 20 7-ish",
        "sexta 20 das 10 às 12", "sexta 20 pelas 10h", "Friday 20 from 10 to 12", "Friday 20 after 3 pm",
        "Friday 20 before 3 pm", "Friday 20 until 6 pm", "Friday 20 till 6 pm", "sexta 20 horário 10:00",
        "Friday 20 time 10:00", "sexta 20 4 pessoas", "sexta 20 4 pessoas 20h", "Friday 20 in the morning", "sexta 20 hora 10",
        "sexta 20 – 10h", "sexta 20 / 10h", "sexta 20 + corte", "el viernes 20 a las 5 o 6", "el viernes 20 a la 1",
        "sexta 20 tá bom? Somos 2.", "sexta 20 no máximo")],
    ("segunda 16 pode ser?", 16), ("Monday 16 works", 16), ("lunes 16 Hora: 10:00", 16), ("el lunes 16 hora 10", 16),
    ("martes 17 Horas: 2", 17),
])
def test_a_number_alone_before_anything_else_is_the_day_only_when_it_is_the_next_one(sentence, day):
    """«sexta 20 às 10h» has a day where «sexta 3 no máximo» has a count. Three days before it, the next Friday and
    Friday the 20th are one day. Two weeks before it they are two, and the person is asked."""
    said = date(2026, 3, day)
    assert date_mentions(sentence, said - timedelta(days=3)) == [said]
    assert _svc(said - timedelta(days=3)).resolve_date(sentence) == said.isoformat()
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(_MARCH_6).resolve_date(sentence)


def test_a_list_of_hours_may_go_on_from_one_after_twelve_or_from_zero_after_midnight():
    """«Sunday 12, 2 or 3 pm» may be three hours of the next Sunday. «sexta 20, 1 ou 2 pessoas» are no hours."""
    for number in range(6, 29):
        day = date(2026, 3, number)
        weekday, ten_days_before = format_date(day).split(",")[0], day - timedelta(days=10)
        assert date_mentions(f"{weekday} {number}", ten_days_before) == [day]
        for then in range(7):
            late = then < 5 and number in (8, 9, 10, 11, 12, 21, 22, 23)
            said = f"{weekday} {number}, {then} ou {then + 1}h"
            assert date_mentions(said, ten_days_before) == ([] if late else [day]), (said, late)


@pytest.mark.parametrize("sentence,said_on", [
    ("segunda 6", "2026-03-06"), ("sexta 10", "2026-03-06"), ("terça 5", "2026-03-06"),      # 31, 35 and 60 days ahead
    ("segunda 3", "2026-06-25"), ("lunes 3", "2026-06-25"), ("sexta, 7", "2026-06-25"), ("Monday 5", "2026-08-20"),
])
def test_a_weekday_and_a_number_that_agree_too_far_ahead_are_no_day(sentence, said_on):
    """«segunda 3», said on 25 June, was Monday 3 August. The person may mean the next Monday, at 3."""
    today = date.fromisoformat(said_on)
    assert date_mentions(sentence, today) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(today).resolve_date(sentence)


def test_a_weekday_and_its_number_are_read_on_every_day_of_the_window_and_on_none_after_it():
    for ahead in range(2 * service._NUMBERED_WEEKDAY_DAYS + 1):
        day = _MARCH_6 + timedelta(days=ahead)
        said = f"{format_date(day).split(',')[0]} {day.day}"
        assert date_mentions(said, _MARCH_6) == ([day] if ahead <= service._NUMBERED_WEEKDAY_DAYS else []), (said, ahead)


# ── a second day said by its number alone ────────────────────────────────────────────────
@pytest.mark.parametrize("sentence", [
    "sexta, 17/04 ou 18", "sexta dia 20 ou 21", "segunda dia 16 a 20", "segunda 16 a 20", "sexta, 20 de março, ou então 21",
    "Friday, March 20 or 21", "Friday March 20th or maybe the 21st", "Monday the 16th to the 20th", "viernes 20 de marzo o 21",
    "segunda 16, 17 e 18", "lunes 16, 17 y 18", "segunda 16; 17 também serve", "segunda 16 de manhã ou 17",
    "segunda 16 às 10 ou 17 às 11", "Friday 20 at 10 or 21 at 11", "martes, 17 9h30 + 19 también", "sexta, 20/03 às 10 ou 21",
    "19 ou 20/03, sexta", "19 ou sexta, 20/03", "19 or Friday the 20th", "5 al jueves, 19 de marzo", "dia 16, segunda, ou 17",
    "15 de abril 10:00 ou 16", "15/04 às 9.10 ou 16", "last Sunday 29/7 ou 2",      # an hour, or a weekday that is over
    "17/07 ou quarta consulta", "sexta, May 10 am",                                # Wednesday or the 4th; the 10th or at 10
    "01/10, dia 9 dez", "sexta dia 20 - 21", "terça 17, 24 sala 5", "Friday 20 & 27 room 3",
])
def test_a_second_day_said_by_its_number_alone_is_a_question(sentence):
    """A weekday beside its date is no second day. The number after them is one, and it has neither a month nor a weekday."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence", [
    "sexta, 20/03 às 10 ou 11", "sexta, 20/03 às 10, 11 ou 12", "sexta, 20/03 às 10h ou 14h", "sexta, 20/03 às 10 e 30",
    "sexta, 20/03 das 10 às 14", "sexta, 20/03 de 10 a 14", "sexta, 20/03 entre 10 e 14", "Friday, March 20 from 10 to 14",
    "Friday the 20th at 5 or 6", "el viernes, día 20 a las 5 o 6", "el viernes, día 20 a la 1",
    "sexta, 20/03, 4 pessoas e 1 criança", "sexta dia 20 às 19h para 2 ou 3 pessoas", "sexta 20, tá bom? Somos 2.",
    "sexta 20, 3 a 5 da tarde",
    "sexta, 20/03, 11 99999-0000", "dia 20 e sexta 20/03",                         # a telephone; one day said twice
])
def test_an_hour_or_a_count_after_the_day_is_no_second_day(sentence):
    assert date_mentions(sentence, _MARCH_6) == [date(2026, 3, 20)]
    assert _svc(_MARCH_6).resolve_date(sentence) == "2026-03-20"


@pytest.mark.parametrize("sentence,expected", [
    ("quarta-feira consulta às 10h", ["2026-03-11"]), ("sexta-feira aula de pilates", ["2026-03-13"]),
    ("sexta, 4 ou 5 da tarde", ["2026-03-13"]),
    ("17/07 e quarta-feira consulta", ["2026-03-11", "2026-07-17"]),
    ("sexta dia 20 ou sábado 21", ["2026-03-20", "2026-03-21"]), ("quinta, 16 ou 17 de abril", ["2026-04-16", "2026-04-17"]),
])
def test_a_weekday_keeps_its_place_beside_another_word(sentence, expected):
    """«quarta consulta» may be the fourth one. «quarta-feira consulta» is a Wednesday."""
    assert date_mentions(sentence, _MARCH_6) == [date.fromisoformat(d) for d in expected]


@pytest.mark.parametrize("sentence", [
    "sexta 20/03, sexta 27 à tarde", "20/03, sexta 27 até as 18h", "sexta 27 à tarde, dia 20", "amanhã, sábado 14 à tarde",
    "Friday 20 March, Friday 27 before noon", "el viernes 20/03, viernes 27 hasta las 18", "dia 20, sexta/27",
])
def test_a_weekday_with_a_number_of_its_own_is_not_the_date_beside_it(sentence):
    """It falls on that date, and its number is another one: the 27th was left out, and the 20th was the only day."""
    assert date_mentions(sentence, _MARCH_6) == []
    with pytest.raises(SchedulerError, match="ASK"):
        _svc(_MARCH_6).resolve_date(sentence)


@pytest.mark.parametrize("sentence", [
    "20/03, sexta 20 à tarde", "20/03, sexta, 1 corte", "20/03, sexta 2 pessoas", "el 20/03, viernes 2 personas",
    "20/03, sexta 10 da manhã até 11", "Friday, March 20, Friday 10 to 11 am",
])
def test_a_weekday_with_the_number_of_its_date_an_hour_or_a_count_is_that_date(sentence):
    assert date_mentions(sentence, _MARCH_6) == [date(2026, 3, 20)]
    assert _svc(_MARCH_6).resolve_date(sentence) == "2026-03-20"
