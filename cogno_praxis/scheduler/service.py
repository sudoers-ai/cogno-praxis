"""Scheduling domain logic — pure, over an ``AppointmentStore``.

No MCP here: the service is the testable core (book / cancel / availability /
status transitions). The FastMCP ``server`` is a thin wrapper that turns these into
MCP tools. Domain errors (unknown host, slot taken, past date, unknown appointment)
raise ``SchedulerError``; the server maps them to recoverable tool errors.

Domain rules live here (they are the *vertical's* business rules, not orchestration):
a slot must be free, and an appointment can only be booked **from tomorrow on** (the
parent's "never today or a past date" policy). Tenant scoping, RBAC and notifications
are the host's job, not the scheduler's.
"""

from __future__ import annotations

import re
import uuid
from bisect import bisect_left
from datetime import date, timedelta
from typing import Callable, Iterable, Optional

from cogno_praxis.authorship import caller_id, recorded_by
from cogno_praxis.calendar_words import (
    MONTH_NAMES,
    MONTHS,
    MONTHS_AFTER_DE,
    WEEKDAY_NAMES,
    WEEKDAYS,
    language,
)
from cogno_praxis.scheduler.catalog import CatalogItem, resolve_item_token, services_for_choice
from cogno_praxis.scheduler.engine import (
    AvailabilityEngine,
    SchedulerConfig,
    intervals_overlap,
    minutes_of,
)
# The ONE name checker (fold, normalisation, matching, labelling) lives in ``names`` so the
# booking resolver below and the catalog import door share a single definition — a second copy
# would let one offer a professional the other could not resolve. Re-exported here because the
# resolver's historical importers reach for these on ``service``.
from cogno_praxis.scheduler.names import (  # noqa: F401  (re-exported for callers/tests)
    _fold,
    _host_tokens,
    _norm_host,
    host_candidates,
    host_id_rewrite,
    host_label,
)
from cogno_praxis.scheduler.store import (
    ACTIVE_STATUS,
    CANCELED,
    COMPLETED,
    CONFIRMED,
    EMPLOYEE_ROLE,
    GUEST_ROLE,
    OVERSIGHT_ROLES,
    PENDING,
    VALID_STATUS,
    Appointment,
    AppointmentStore,
    Host,
    InMemoryAppointmentStore,
    SlotTakenError,
)

# The default working day (SchedulerConfig defaults: 09:00–17:00, 60-min, lunch 12:00–14:00)
# yields exactly these slot starts — the classic set, before any tenant config.
DEFAULT_SLOTS: tuple[str, ...] = (
    "09:00", "10:00", "11:00", "14:00", "15:00", "16:00",
)

# The names of the months and of the weekdays are the one table of `cogno_praxis.calendar_words`. What
# is decided here is where one of those words is a date: in another place most of them are something else.

#: The five weekdays Spanish does not share with Portuguese. Both doors read them as whole words
#: (`_SPANISH_WEEKDAY_RE`): `resolve_date` reads the others inside a longer word too, and «martes» is inside
#: «smartest».
_SPANISH_WEEKDAYS = tuple(_fold(name) for name in WEEKDAY_NAMES["es"][:5])
_WEEKDAYS = {word: index for word, index in WEEKDAYS.items() if word not in _SPANISH_WEEKDAYS}

#: The months that stand on either side of their day («9 July», «July 9»): the full names in English and
#: in Portuguese, and the English short ones. The other words of the table are Spanish, or short and
#: Portuguese. In those languages the day comes first, and a number near the month is often an hour or a
#: count of people, so `_month_of` and `_months_first` read them with more care.
_ENGLISH_MONTHS = frozenset(_fold(name) for name in MONTH_NAMES["en"])
_EITHER_SIDE = (_ENGLISH_MONTHS | {name[:3] for name in _ENGLISH_MONTHS} | {"sept"}
                | {_fold(name) for name in MONTH_NAMES["pt"]})
#: The months that need no «de» before them. «julio» and «junio» do: without accents they are the first
#: names Júlio and Júnio too, and «às 10 Júlio» is a person.
_WITHOUT_DE = MONTHS.keys() - {"julio", "junio"}


def _any_of(words: "Iterable[str]") -> str:
    """The words as one alternative of a pattern, the longest first."""
    return "|".join(sorted(words, key=len, reverse=True))


_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
# Numeric, DAY-FIRST (pt-BR locale): 09/07, 09-07-2026, 9.7.26 → day, month, [year].
_NUMERIC_RE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?\b")
#: «às 9.10», «das 8-10», «9-10h», «8.10 to 9.10 am»: hours, and no day and month. They are taken out before the
#: numeric dates are read (:func:`_without_hours`).
_A_CLOCK_RE = re.compile(
    r"\b(?:d?as|(?:a|de)\s+las|at)\s+\d{1,2}[.\-]\d{1,2}\b(?![/.\-]\d)"
    r"|\b\d{1,2}[.\-]\d{1,2}(?:\s+(?:to|until|till)\s+\d{1,2}(?:[.:]\d\d)?)?\s*(?:hs?|hrs?|horas|am|pm)\b")
#: «from 9-11» is a range of hours too. «from 8.10 to 9.10» and «from 8-10 until Friday» may be days, and stay.
_FROM_TO_RE = re.compile(
    r"\bfrom\s+(\d{1,2})-(\d{1,2})\b(?![/.\-]\d|\s*,?\s*(?:to|until|till|through|thru)\b)")


def _blank(m: "re.Match[str]") -> str:
    """As many blanks as the match has characters, so that what is left of the text stays in its place."""
    return " " * len(m[0])


def _without_hours(e: str) -> str:
    """A folded text without its hours that look like a day and a month."""
    return _FROM_TO_RE.sub(lambda m: _blank(m) if int(m[1]) < int(m[2]) else m[0], _A_CLOCK_RE.sub(_blank, e))


# Named, DAY-FIRST: "9 de julho", "09 julho de 2026", "9 July 2026", "9 jul", "15 de enero del 2027".
# The year is optional and takes it with or without "de" so the English "9 July 2026" keeps its year.
# After a comma, the dot of a short name ("15 abr. 2027") or a slash ("15 de dez/2027") it is a year only
# from 2020 to 2099: «15 de abril, de 1500 a 2000 reais» names none.
_OF_THIS_CENTURY = r"(?=20[2-9]\d)"
#: What shows that a number is an hour, and no day of the month: "lunes o martes 10 am". A label after it
#: does not: "lunes 16 Hora: 10:00".
_OF_THE_DAY = r"\s+(?:(?:da|de\s+la)\s+(?:manha|manana|tarde|noite|noche|madrugada)|del\s+mediodia)\b"
_AN_HOUR = r"(?::|[ \t]*(?:am|pm|hs?|hrs?|horas)\b(?![ \t]*:)|" + _OF_THE_DAY + r")"
#: A number with its own mark of an hour: «20h», «20:00», «9h30», «9-11 am», «7-ish».
_A_MARKED_HOUR = r"\d{1,2}(?:[.\-]\d{1,2})?(?:" + _AN_HOUR + r"|h\d|-ish\b)"
#: Four digits that count nothing: «15 de abril, 2050 reais», «2050,00» and «2030 pessoas» are no year. What
#: they count is on their line, and it is no label: «15 de abril de 2027 Hora: 10:00» keeps its year. Two
#: digits that are an hour are no cents: «15 de abril de 2027,10 horas». From 2040 on, too far to be booked,
#: they count whatever a plural names: «2050 convidados».
_A_YEAR = (r"(?P<year>\d{4})(?!\d|[.,]\d{2}\b(?!" + _AN_HOUR + r")"
           r"|(?:[ \t]*(?:reais|real|pesos?|euros?|dolares|dollars?|pessoas|personas|people|hs?|horas)"
           r"|(?<=20[4-9]\d)[ \t]+[a-z]{3,}s)\b(?![ \t]*:))")
_NAMED_RE = re.compile(
    r"\b(?P<day>\d{1,2})\s*(?:(?P<de>del?)\s+)?(?P<word>[a-z]+)"
    r"(?:(?:\s+(?:del?\s+)?|(?:[.,]{1,2}\s+(?:del?\s+)?|\s*/\s*)" + _OF_THIS_CENTURY + r")" + _A_YEAR + r")?")
# Named, MONTH-FIRST: "July 7", "July 7th, 2026", "Jul 7", "enero 15 de 2027". The month alternation is
# baked in — built from the table so only a real month name opens the match (a bare "sala 5"
# never does), which also lets .search skip a non-month word before the real date. Ordinals
# ('7th') and the comma before the year are optional. There is ONE resolution path: both
# branches hand (day, month, year) to the same _parse_calendar_date logic below.
_NAMED_MONTH_FIRST_RE = re.compile(
    r"\b(?P<word>" + _any_of(_WITHOUT_DE) + r")\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:(?:,?\s+|\s+del?\s+|(?:,\s+del?\s+|\s*/\s*)" + _OF_THIS_CENTURY + r")" + _A_YEAR + r")?\b")

#: What stands beside a day and a month and may be their year, in any form: «de 2027,15 pessoas», «(2027)», «, 27»,
#: «do ano que vem». After «de», a slash or an apostrophe (``of``) the digits of a near year are it, unless they are
#: money.
_THAT_COMES = r"(?:q(?:ue)?\s+v(?:em|iene)|seguinte|siguiente|proxim[ao]|entrante)"
_A_YEAR_BESIDE_RE = re.compile(
    r"(?:st|nd|rd|th)?(?:(?P<of>\s+del?\s+|\s*[/'’]\s*)|\W*(?:(?:d[eo]|del|e[lmn]|in|no|of)\s+(?:ano\s+(?:de\s+)?)?)?)"
    r"(?:(?P<four>(?:19|20)\d\d)(?!\d)|(?P<two>\d\d)(?!\d|[/:.,\-]\d)"
    r"|(?P<this>[dn]?es[st]e\s+ano|ano\s+(?:corrente|atual|actual)|this\s+year)\b"
    r"|(?P<next>ano\s+" + _THAT_COMES + r"|prox(?:imo)?\.?\s+ano|next\s+year)\b"
    r"|(?P<last>ano\s+pass?ado|last\s+year)\b)")
#: The end of what is counted. Before another noun or a verb it may be a name or a sentence: «Dollars Club», «Horas
#: Extras», «people will come».
_NO_MORE = (r"\b(?![ \t]*[:\d]|[ \t]+(?!(?:a|ao|at|cada|com|con|de|del|e|each|em|en|for|in|na|no|on|or|ou|para|per|por"
            r"|pra|y|and|with|please|thanks|obrigad[oa]|gracias)\b)[a-z])")
_MONEY_WORD = r"(?:reais|pesos?|euros?|dolares|dollars?|hs?|hrs?|horas)"
_MONEY = r"[ \t]*(?:[$€](?![ \t]*\d)|" + _MONEY_WORD + _NO_MORE + r")"
#: A word that a number counts. «depois», «vamos», «works» and «martes» end as a plural does, and are none.
_A_PLURAL = (r"(?!(?:[dn][ao]s|mas|mais|apos|pois|antes|depois|despues|[a-z]+mos|works|gracias|thanks|voces|ustedes"
             r"|(?:lun|mart|miercol|juev|viern)es)\b)[a-z]{2,}s")
#: They are no year for certain: money or an hour («2030h»), cents that are no hour and no day, and what counts a plural
#: («27 pessoas»). A label («Pessoas 4») and a small word («para 2 pessoas») leave them in doubt.
_NO_YEAR_RE = re.compile(
    r"(?P<money>" + _MONEY + r")|[.,](?:\d{2}" + _MONEY + r"|(?:00|3[2-9]|[4-9]\d)\b(?![ \t]*[a-z]))"
    r"|[ \t]+(?:people" + _NO_MORE + r"|(?:mil|(?!" + _MONEY_WORD + r"\b)" + _A_PLURAL + r")\b(?![ \t]*[:\d]))")
#: They may be no year, though it is a near one and a comma stands before it: «15 de abril, 2027 convidados», «2027 new
#: guests», «2027 kg», «2027 por pessoa».
_MAY_COUNT = (
    r"[ \t]+(?:mil|people|pessoa|persona|person|convidado|invitado|guest|conto|pila|usd|brl|eur|kg|km|min|ml|m2|un|pax"
    r"|cada|each|a[ \t]+(?:pagar|vista)|de[ \t]+(?:entrada|sinal)|(?:em|en|in|no)[ \t]+(?:dinheiro"
    r"|efectivo|cash|pix|total)|(?:por|per)[ \t]+(?:pessoa|persona|person|mes|month)"
    r"|(?:(?!(?:a|as|at|com|con|de|e|em|en|for|in|o|on|para|por|pra|with|[a-z]+mos)\b)[a-z]+[ \t]+)?" + _A_PLURAL + r")"
    r"\b(?![ \t]*[:\d])")
_MAY_COUNT_RE = re.compile(_MAY_COUNT)
#: They may count any word that comes after them on their line, but an hour («às 10») or a label («Hora: 10»).
_COUNTED_RE = re.compile(
    r"[.,]\d{2}\b(?!" + _AN_HOUR + r")|[ \t]*[$€](?![ \t]*\d)"
    r"|[ \t]+(?!(?:as|a\s+las|at|das|de|from)\s+\d|[a-z]+[ \t]*:)[a-z]")

_ANY_MONTH = _any_of({**MONTHS, **MONTHS_AFTER_DE})
#: What stands between two days of a list or of a range.
_JOINS = "a|al|and|ate|e|hasta|o|or|ou|to|y"
#: A small number that is no clock («10:00») and has no month of its own («16 de abr»).
_LONE_NUMBER = r"\d{1,2}\b(?!:|\s+(?:del?\s+)?(?:" + _ANY_MONTH + r")\b)"
#: The number before a month is the end of an hour or of another date: «10:30 abr», «15/04 abr».
_END_OF_ANOTHER_RE = re.compile(r"\d[:/.\-]$")
#: In «10 abr 15» either number could be the day.
_SECOND_NUMBER_RE = re.compile(r"\.?\s+" + _LONE_NUMBER)
#: The month has its day already, before it: the number after it is an hour in «15 de abr 10:00».
_DAY_BEFORE_RE = re.compile(r"\d\s*(?:del?\s+)?$")
#: What follows the number shows that it is no day, or not the only one: «abr 10:30», «mayo 2,5»,
#: «enero 15 o 16», «en mayo 2 personas».
_NO_DAY_RE = re.compile(
    r"[:/.,\-]\d|(?:,|\s+(?:" + _JOINS + r"))?\s+" + _LONE_NUMBER
    + r"|\s+(?!(?:" + _JOINS + r"|as|at|com|con|em|en|na|no|para|pela|por|que|" + _any_of(WEEKDAYS)
    + "|" + _ANY_MONTH + r")\b)[a-z]")
#: The number after a month is its hour: «15 de abril 10:00», «May 10 am», «October 7-8 am».
_ITS_HOUR_RE = re.compile(r"(?:-\d{1,2})?(?::\d|(?!:)" + _AN_HOUR + r")")
#: The first day of a list or of a range whose last day has the month: «15 y 16 de enero».
_FIRST_DAY_RE = re.compile(r"\b(\d{1,2})\s+(?:" + _JOINS + r")\s+(?:el\s+|o\s+|dia\s+)?$")
#: A day of a month in a form that no rule here reads: «1º de abril», «7th April», «the 29th of June», «the first of
#: May», «vinte e quatro de novembro».
_UNREAD_DAY_RE = re.compile(
    r"\b(?:\d{1,2}(?:\.?[oa]|°|r[oa]|st|nd|rd|th)\s+(?:(?:del?|of)\s+)?|(?:" + _any_of((
        "um uno primeiro primero dois dos tres quatro cuatro cinco seis sete siete oito ocho nove nueve dez diez onze "
        "once doze doce treze trece quatorze catorze catorce quinze quince dezesseis dezasseis dezessete dezassete "
        "dezoito dezenove dezanove dieciseis diecisiete dieciocho diecinueve vinte veinte trinta treinta first second "
        "third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth twentieth thirtieth").split())
    + r"|veinti[a-z]+|[a-z]+teenth)\s+(?:del?|of)\s+)(?:" + _any_of(MONTHS)
    + r"|(?<=de )(?:" + _any_of(MONTHS_AFTER_DE) + r"))\b"
    # «dia 9 dez» is the 9th of December, and «dia 10 dez pessoas» the 10th.
    r"|\bdia\s+\d{1,2}\s+(?:" + _any_of(({**MONTHS, **MONTHS_AFTER_DE}).keys() - _WITHOUT_DE)
    + r")\b(?!\s+(?!(?:del?|as|a\s+las|at|com|con|with)\b)[a-z])")


def _month_of(m: "re.Match[str]") -> Optional[int]:
    """The month (1 to 12) named by the word of a :data:`_NAMED_RE` match, or ``None`` when that word is
    no month in its place."""
    word = m["word"]
    if word in _EITHER_SIDE and m["de"] != "del":
        return MONTHS[word]
    if _END_OF_ANOTHER_RE.search(m.string, max(0, m.start() - 2), m.start()):
        return None
    if m["de"]:
        return MONTHS.get(word) or MONTHS_AFTER_DE.get(word)
    if word not in _WITHOUT_DE or _SECOND_NUMBER_RE.match(m.string, m.end("word")):
        return None
    return MONTHS[word]


def _months_first(e: str) -> "list[re.Match[str]]":
    """The matches of :data:`_NAMED_MONTH_FIRST_RE` whose number is the day of that month."""
    found: "list[re.Match[str]]" = []
    for m in _NAMED_MONTH_FIRST_RE.finditer(e):
        # The day of the match before is no day of this month: «abr 15, abr 16».
        since = max(found[-1].end() if found else 0, m.start() - 20)
        if m["year"] is None and _ITS_HOUR_RE.match(e, m.end("day")):
            continue
        if m["word"] in _EITHER_SIDE or not (
                _DAY_BEFORE_RE.search(e, since, m.start())
                or (m["year"] is None and _NO_DAY_RE.match(e, m.end()))):
            found.append(m)
    return found


# Spelled-out counts the model actually emits. Digits are handled by the regex; these cover
# "daqui a uma semana", which is far more common in speech than "daqui a 1 semana".
_COUNT_WORDS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
                "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# "daqui a 3 dias", "em 2 semanas", "in 10 days" — a COUNT plus a unit resolves to exactly one
# date, so it belongs here. A vague RANGE ("semana que vem", "esse mes") deliberately does not:
# see `resolve_date`.
# The leading \b is load-bearing: without it "em"/"in" match INSIDE another word, so
# "tambem 3 dias" and "certain 3 days" both resolved as "em/in 3 days".
# Counted MONTHS are deliberately absent — month length varies (31 Jan + 1 month?) and the
# booking window is measured in days anyway. The tool description promises days and weeks
# only, so the omission stays invisible to the model rather than becoming another
# advertised-but-unreachable form.
_RELATIVE_RE = re.compile(
    r"\b(?:daqui\s+a|daqui|em|dentro\s+de|apos|in|after)\s+"
    r"(?P<count>\d{1,3}|[a-z]+)\s*"
    r"(?P<unit>dias?|semanas?|days?|weeks?)\b")


def _parse_numeric_relative(folded: str, today: date) -> Optional[date]:
    """``daqui a N dias|semanas`` / ``in N days|weeks`` → the exact date, else None."""
    m = _RELATIVE_RE.search(folded)
    if m is None:
        return None
    raw = m.group("count")
    count = int(raw) if raw.isdigit() else _COUNT_WORDS.get(raw)
    if count is None:
        return None
    days = count * 7 if m.group("unit").startswith(("semana", "week")) else count
    return today + timedelta(days=days)



# ── the SPOKEN form of a date ────────────────────────────────────────────────────────────
# Lives beside the parser because it is the other half of the same job: resolve_date hands
# the model an ISO date AND the words for it, so the model never has to name a weekday
# itself. That is not decorative — the live incident this exists for is an SDR reading the
# anchor "2026-07-25 (Saturday)" and still voicing "sexta-feira".
#
# Names BY INDEX, never strftime/%A: %A follows the SERVER locale, and an English weekday is
# exactly what got mistranslated into the wrong day. They are `calendar_words`' own.
_SPOKEN_FORMAT = {
    "pt": "{wd}, {day} de {month} de {year}",
    "en": "{wd}, {month} {day}, {year}",
    "es": "{wd}, {day} de {month} de {year}",
}


def format_date(d: date, lang: str = "pt") -> str:
    """``sábado, 26 de julho de 2026`` / ``Saturday, July 26, 2026`` — the spoken form the
    model may echo verbatim. ``lang`` is any spelling of a language (``es``, ``es_MX``); an unknown
    one falls back to pt-BR."""
    key = language(lang)
    return _SPOKEN_FORMAT[key].format(wd=WEEKDAY_NAMES[key][d.weekday()], day=d.day,
                                      month=MONTH_NAMES[key][d.month - 1], year=d.year)


# ── what the MODEL is told about `resolve_date` ──────────────────────────────────────────
# The parser has always had one implementation and TWO shells: this vertical's MCP tool and
# the host's cortex builtin (`cogno_host.date_tool`), which every other persona sees. The
# implementation was shared from the start; the WORDS were not, and by 2026-09-06 the two
# copies had drifted in six places — the weekday example ('sexta que vem' vs 'próxima
# sexta'), the imperative ("NEVER compute" vs "Always call this"), and four differences in
# the unparseable-phrase error, one of which mattered: the host's copy did not list
# 'depois de amanhã' among the resolvable forms, so half the personas were never told about
# a form the parser has always accepted.
#
# A tool description is not documentation — it is the ONLY thing a model reads before
# deciding whether to call. Two descriptions of one tool is a duplicated contract, and this
# one had already rotted. So the words live HERE, beside the parser that has to honour them,
# for the same reason `format_date` does: the promise and the thing that keeps it are one
# job. Both shells import these; neither writes its own.
#
# Every form named below MUST actually parse — that is not a style rule, it is the defect
# this text was rewritten for once already. The older host copy advertised "ANY date
# expression" plus counted relatives while the parser had no branch for them, so the model
# passed exactly what it was promised and got an error: measured on `secretary_bench`
# (2026-08-04), `resolve_date` failed 50-86% of its calls. A description that over-promises
# is a defect in the tool, not in the model that believed it. Tests on BOTH sides run every
# quoted form through the parser, in both directions (promised → resolves, warned → raises).

#: The shared description, byte-identical in every shell. A vertical may append its own
#: sentence (see :data:`RESOLVE_DATE_SCHEDULER_SUFFIX`) but never rewrite this.
RESOLVE_DATE_DESCRIPTION = (
    "Convert a date expression into the exact calendar date: 'hoje', 'amanhã', "
    "'depois de amanhã', counted relatives ('daqui a 3 dias', 'em 2 semanas'), "
    "weekday names ('sexta que vem', 'próxima sexta'), numeric ('09/07') or written "
    "('9 de julho') dates, and ISO ('2026-07-09'). NEVER compute or guess a date or "
    "weekday yourself — call this and use its result. A vague SPAN ('semana que vem', "
    "'esse mês', 'de manhã') is not a date: ask the user which day instead of calling this.")

#: The scheduler's own tail — it names tools only this vertical has, which is exactly why it
#: is NOT in the shared core: a BOOKKEEPER or SDR persona reading "then call
#: check_availability" is being pointed at a tool it was never offered. Declared here rather
#: than inline in the server so the host can assert what this vertical publishes, in full,
#: without keeping a second copy of either half.
RESOLVE_DATE_SCHEDULER_SUFFIX = (
    " Then use the returned YYYY-MM-DD in check_availability / book_appointment.")


def resolve_date_answer(iso: str, spoken: str) -> str:
    """The successful reply: the ISO date to compute with AND the words to say.

    Handing over both is the point — the live incident behind this whole seam is a persona
    reading the anchor "2026-07-25 (Saturday)" and still voicing "sexta-feira". A model that
    is given the words never has to derive them."""
    return (f"{iso} ({spoken}). Use the ISO date in tool calls; the written "
            f"form when speaking to the user.")


def resolve_date_error(expression: object) -> str:
    """The unresolvable-phrase reply, read by a MODEL and not by a developer.

    It says what to DO, not only what went wrong: "could not resolve" alone left the model
    rewording the same unresolvable span and burning a second step on the identical failure.
    """
    return (f"Could not resolve a date from {expression!r} — it names no single day. "
            f"ASK THE USER which day they mean; do NOT call this again with a reworded "
            f"version of the same phrase. Resolvable forms: 'hoje', 'amanhã', "
            f"'depois de amanhã', 'daqui a 3 dias', 'em 2 semanas', a weekday ('sexta'), "
            f"'09/07', '9 de julho', ISO ('2026-07-09').")

def _year_for(day: int, month: int, today: date) -> Optional[date]:
    """Pick the year that puts (day, month) today-or-later — this year, else next.
    Returns None for an impossible day/month (e.g. 31/02)."""
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            return None
        if d >= today:
            return d
    return None


def _parse_calendar_date(e: str, today: date) -> Optional[date]:
    """Resolve an explicit calendar date from a folded phrase (ISO, numeric dd/mm,
    or a named month). Returns None when the phrase carries no such date. Day-first
    (pt-BR) — '09/07' is 9 July, not September 7."""
    m = _ISO_RE.search(e)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _NUMERIC_RE.search(_without_hours(e))
    if m:
        day, month = int(m.group(1)), int(m.group(2))
        if m.group(3):                      # explicit year (2- or 4-digit)
            y = int(m.group(3))
            y += 2000 if y < 100 else 0
            try:
                return date(y, month, day)
            except ValueError:
                return None
        return _dated(m, day, month, today)
    # A RANGE or a list names more than one day ("July 7th to July 8th, 2026") — the contract is
    # «it names no single day»: refuse, never resolve it silently to its first date.
    month_first = _months_first(e)
    named = {(mm["word"], mm["day"]) for mm in month_first}
    named |= {(mm["word"], mm["day"]) for mm in _NAMED_RE.finditer(e) if _month_of(mm)}
    if len(named) > 1:
        return None
    m = _NAMED_RE.search(e)
    named_month = _month_of(m) if m else None
    if m and named_month:
        return _dated(m, int(m["day"]), named_month, today)
    # Month-FIRST ("July 7", "July 7th, 2026", "Jul 7", "enero 15") — tried after the day-first
    # form so a phrase that fits both is read day-first (pt-BR), as the numeric branch is.
    if month_first:
        m = month_first[0]
        return _dated(m, int(m["day"]), MONTHS[m["word"]], today)
    return None


def _dated(m: "re.Match[str]", day: int, month: int, today: date) -> Optional[date]:
    """The date of a match of the patterns above, or ``None`` when the text beside it leaves two years possible.

    The digits its pattern took for the year may count what comes after them («15 de abril, 2030 convidados»), or
    another year is said in a form no pattern takes («15/04, 2027», «15 de abril de 27»). A date that is not read
    is a question to the person. One with the wrong year is a booking on another day."""
    said = m.groupdict()
    word, year = said.get("word"), said.get("year")
    if year and not "1900" <= year < "2100":                 # «15 de abril 2500 usd»
        year = None
    if word == "dez" and _MAY_COUNT_RE.match(m.string, m.end("word")):
        return None                                          # «dia 3 de dez pessoas»: ten people, or December
    end = max(m.end("word"), m.end("day")) if word else m.end()
    read, beside = _named_date(day, month, year, today), _A_YEAR_BESIDE_RE.match(m.string, end)
    if beside is None:
        return read
    if not (beside["four"] or beside["two"]):
        there = today.year + (1 if beside["next"] else -1 if beside["last"] else 0)
        return _named_date(day, month, str(there), today)
    there = int(beside["four"] or f"20{beside['two']}")
    near = today.year - 1 <= there <= today.year + 2         # a year someone books in
    counted, certain = (rx.match(m.string, beside.end()) for rx in (_COUNTED_RE, _NO_YEAR_RE))
    money = bool(certain and certain["money"])
    no_year = money or bool(certain and not beside["of"])
    if beside["four"] and beside["of"] and (near or not counted) and not money:
        return _named_date(day, month, beside["four"], today)
    if year and near and _MAY_COUNT_RE.match(m.string, beside.end()):
        # After a comma. «April 15, 2027 guests» is not here: in that order the comma is a part of the date.
        between = m.string[end:beside.start("four")]
        if ("," in between or "." in between) and ("de" in between or m.start("day") < m.start("word")):
            return read if read == _named_date(day, month, None, today) else None
    if year:
        return read if near and not money or not counted or beside["of"] and not certain else None
    if beside["two"]:
        no_year = no_year or not near                        # «15 de abril, 27 pessoas», «15 de abril, 10»
    elif near:
        no_year = False                                      # «15 de abril, 2027 pessoas» may be either
    return read if no_year or (read and read.year == there) else None


def _named_date(day: int, month: int, year: Optional[str], today: date) -> Optional[date]:
    """Build a date from a named-month match: an explicit year if given, else the year that
    puts (day, month) today-or-later. None for an impossible day/month."""
    if year:
        try:
            return date(int(year), month, day)
        except ValueError:
            return None
    return _year_for(day, month, today)


# ── every date MENTIONED in a free sentence ──────────────────────────────────────────────
# `resolve_date` above is for the ONE expression the MODEL hands a tool. `date_mentions` is for
# the contact's FREE sentence, read by the host to check a held write's date against the one the
# contact asked for (`cogno_host.asked_clock`). They are two doors over ONE set of rules, never
# two implementations: each mention is resolved by the SAME tables and the SAME next-weekday /
# today-or-later logic `resolve_date` uses, so the pair can never disagree about what a single
# expression means (pinned: `date_mentions("<expr>") == [resolve_date("<expr>")]`).
#
# The difference is the READING. `resolve_date` looks for its day by SUB-STRING — right for the one
# phrase a model passes it, wrong for a sentence: "a segunda opção às 10h" would be Monday — and
# refuses a text in which `date_mentions` finds two days: "hoje não dá, marca para sexta".
# `date_mentions` reads each mention BY WHOLE WORD and returns EVERY date, leaving the "exactly one"
# rule to the host. The whole-word reading is what makes the pt collision guard possible: "segunda|terça|quarta|quinta|
# sexta" are ALSO ordinals, so a day word followed by `vez|opção|via|chance|parte` is NOT a day;
# "dia N" with N outside 1–31 is not a day; and "sabadão" is not "sábado". The words only Spanish has
# ("hoy", "mañana", "lunes") are whole words in both doors.

#: Relative days, longest alternative first so "depois de amanhã" is never read as "amanhã".
_MENTION_REL_RE = re.compile(
    r"\bdepois de amanha\b|\bday after tomorrow\b|\bamanha\b|\btomorrow\b|\bhoje\b|\btoday\b")
#: Before «semana» or «consulta», or before another weekday, a weekday word is the second one, and no weekday. «terça
#: semana que vem» is a Tuesday, and so is any «terça-feira».
_AN_ORDINAL = (r"(?:semanas?(?!\s+" + _THAT_COMES + r")|quinzena|metade|consulta|sessao|dose|aula|etapa|fase|parcela"
               r"|(?:" + "|".join(_WEEKDAYS) + r")(?:[-\s]feira)?\s+d[eo])\b")
#: The words that may follow the day of the month beside a weekday: «segunda 16 às 10h», «Monday 16 works», «segunda 16
#: pode ser?», «segunda 16 das 10 às 11», «segunda 16 Hora: 10:00». No other word may stand before a number or a colon: in
#: «sexta 2 adultos 1 criança», «sexta 2 cortes 10h» and «sexta 1 hora 10h» the first number may be a count.
_GOES_ON = (r"(?!por\s+(?:pessoa|persona|mes)\b)"
            r"(?:(?:as|a\s+las?|at|com|con|for|if|in|na|no|on|para|por|pra|se|si|with|please|thanks|obrigad[oa]|gracias"
            r"|can|could|do|is|ok|will|works?|would|esta|fica|hay|pode|podemos|posso|puede|puedo|queda|quero|quiero"
            r"|serve|ta|tambem|tambien|tem|tiene|tienen|too|e[mn](?!\s+p[ou]nto))\b"
            r"|d[aeo]l?\b(?!\s+(?:" + _ANY_MONTH + r")\b)"
            r"|(?:(?<!\b1 )hora|horas|horario|time|das|pelas|from|after|before|until|till)[ \t]*[:\d])")
#: A count for certain, though its hour stands right after it: «2 pessoas 20h», «30 min 9h30», «50 reais 10h». Any other
#: word may be what the hour is for: «terça 20 unhas 15h».
_A_COUNT_AND_AN_HOUR = (
    r"[ \t]+(?:people|pax|pessoas?|personas?|persons?|(?:convidad|invitad)[oa]s?|guests?|adult[oa]?s?|min(?:uto)?s?"
    r"|minutes?|" + _MONEY_WORD + r")[ \t]+" + _A_MARKED_HOUR)
#: What the number beside a weekday is, when it is no day of the month: an hour («segunda 10h», «segunda 10 e meia»,
#: «sexta, 4 ou 5 da tarde», «Monday 10 to 11 am», «Friday 7-ish»), a date («segunda 16/03») or a count («segunda 4
#: pessoas», «segunda 4 ou 5 pessoas»).
_NO_DAY_NUMBER = (r"(?!(?:\s+(?:o|or|ou|to)\s+\d{1,2})?" + _AN_HOUR
                  + r"|-ish\b|[ \t]*%|\s+(?:e\s+(?:mei[oa]|quinze|vinte|trinta)|y\s+(?:medi[oa]|cuarto|veinte|treinta))\b"
                  r"|[/.,\-]\d|\s+(?:(?:del?|of)\s+)?(?:" + _ANY_MONTH + r")\b"
                  r"|(?![ \t]+" + _GOES_ON + r")(?:\s+(?:" + _JOINS + r")\s+\d{1,2})?"
                  r"(?:" + _MONEY + "|" + _MAY_COUNT + "|" + _A_COUNT_AND_AN_HOUR + r"))")
#: A bare number may be the hour of the next one, or open a telephone or a sum: «Friday 9 in the morning», «sexta 9 30»,
#: «sexta, 11 99999-0000», «sexta 2 + 1 criança». Before a marked hour or a count it is not: «sexta 20 10h», «sexta 20 4
#: pessoas».
_NO_LOOSE_HOUR = (r"(?:(?<=[23]\d)|(?<=1[3-9])|(?![ \t]+(?:in\s+the\s+(?:morning|afternoon|evening)|at\s+night)\b))"
                  r"(?![ \t]*\+[ \t]*\d|[ \t]+(?!" + _A_MARKED_HOUR + r")\d+(?!\d|" + _MONEY + "|" + _MAY_COUNT + "|"
                  + _A_COUNT_AND_AN_HOUR + r"))")
_NEXT_MONTH = r"(?:mes\s+" + _THAT_COMES + r"|prox(?:imo)?\.?\s+mes|next\s+month)\b"
_OF_NEXT_MONTH = r"\s+(?:del?|do|of)\s+(?:the\s+)?" + _NEXT_MONTH
#: The end of «16th», but for «the 16th time».
_TH = r"(?:st|nd|rd|th)\b(?![ \t]+time\b)"
#: The day of the month beside a weekday: «segunda 16», «Monday the 16th», «lunes, 16». Before any other word («Monday the
#: 16th floor»), or where it may be an hour, it may be that day or not: ``digits``.
_ITS_NUMBER = (r",?\s+(?:the\s+(?P<nth>\d{1,2})" + _TH + "(?:(?=" + _OF_NEXT_MONTH + r")|(?![ \t]+(?!" + _GOES_ON
               + r")[a-z]))|(?P<the>the\s+)?(?P<number>\d{1,2})(?:(?P<th>" + _TH + r")|\b" + _NO_DAY_NUMBER
               + _NO_LOOSE_HOUR + r")(?![ \t]+(?!" + _GOES_ON + r")[a-z]))")
#: What follows a weekday that is still to come and is not simply the next one: «sexta-feira santa», «Friday after
#: next», «primeira segunda de abril».
_ANOTHER_DAY = (r"(?:sant[ao]|d[eo]\s+mes|after\s+next|of\s+the\s+month|(?:de|of)\s+(?:" + _any_of(MONTHS) + r"))\b")
#: A weekday word, optionally with "-feira", and the pt collision guard captured right after it. It names no day to come
#: when it is ``over`` («última sexta», «sexta passada»). It is not for certain the next one after ``which`` («na outra
#: sexta», «primeira segunda») or before ``other``, and before a ``number`` it is the one with that day of the month.
_MENTION_WEEKDAY_RE = re.compile(
    r"\b(?:(?P<over>ultim[ao]|last)\s+|(?P<which>tod[ao]|cada|every|each|outr[ao]|primeir[ao]|terceir[ao]"
    r"|first|second|third|fourth|fifth|\d{1,2}(?:[ao]|st|nd|rd|th))\s+)?"
    r"\b(?P<word>" + "|".join(_WEEKDAYS) + r")(?P<feira>[-\s]feira)?\b"
    r"(?:\s+(?P<coll>vez|vezes|opcao|opcoes|via|vias|chance|chances|parte|partes)"
    r"|\s+(?(feira)(?!)|(?P<ordinal>" + _AN_ORDINAL + r"))"
    r"|\s+(?P<past>passad[ao]|retrasad[ao])\b|\s+(?P<other>" + _ANOTHER_DAY + r")|" + _ITS_NUMBER
    + r"|(?P<digits>(?:,?\s+(?:the\s+)?|\s*/\s*)\d{1,2}(?:(?:st|nd|rd|th)\b|\b" + _NO_DAY_NUMBER + r")))?")
_A_WEEKDAY_RE = re.compile(r"\b(?:" + _any_of(WEEKDAYS) + r")\b")
_SEVERAL_WEEKDAYS_RE = re.compile(r"\b(?:" + "|".join(_WEEKDAYS) + r")s\b")
#: The week or the month a text names, in any place of it: «semana que vem, na terça», «terça da outra semana»,
#: «esta semana, quinta», «dia 5 do mês que vem».
_WEEK_RE = re.compile(
    r"\b(?:(?P<next>semana\s+" + _THAT_COMES + r"|prox(?:ima)?\.?\s+semana|next\s+week)"
    r"|(?P<this>(?:[dn]?es[st]a\s+semana|this\s+week)(?!\s+" + _THAT_COMES + r"))|ou?tra\s+semana|week\s+after)\b")
_NEXT_MONTH_RE = re.compile(r"\b" + _NEXT_MONTH)
#: Only the five weekday words that double as ordinals carry the guard (sábado/domingo do not).
_WEEKDAY_COLLIDERS = frozenset({"segunda", "terca", "quarta", "quinta", "sexta"})
#: "dia N" — a bare day-of-month. NOT when it opens a slash date ("dia 30/09" is that date), and
#: NOT when a month name follows ("dia 9 de julho", "dia 15 de out" are the named form), so neither is
#: read twice. Without «de», «dez» is a number: "dia 10 dez pessoas" is the 10th; "dia 15 ago" is not read.
_MENTION_DIA_N_RE = re.compile(
    r"\bdia\s+(\d{1,2})\b(?![/.\-]\d)"
    r"(?!\s+del?\s+(?:" + _ANY_MONTH + r")\b)"
    r"(?!\s+(?:" + _any_of(_WITHOUT_DE) + r")\b)"
    r"(?!\s+(?:" + _ANY_MONTH + r")\b(?!\s+(?!(?:del?|as|a\s+las|at|com|con|with)\b)[a-z]))")
#: "hoy", "mañana", "pasado mañana" ("mañana o pasado" names it too). «mañana» is the morning as well:
#: after a determiner ("por la mañana"), after a day or a month ("el lunes mañana") and before «o tarde».
#: After «de», «hasta» and «turno» it can be either, or a limit ("antes de mañana"), so it is not read, but for
#: "turno mañana o el martes". Nor is "hoy" in "hoy en día" and in "de hoy en ocho".
_SPANISH_RELATIVE_RE = re.compile(
    r"\b(?P<after>pasado\s+manana|(?<=manana\s[oy]\s)pasado)\b"
    r"|\b(?:(?P<other>la|una|esta|esa|aquella|cada|toda|otra|misma|media|alguna|ninguna|cualquier|primera|"
    r"turno(?!\s+manana\s+[oy]\s)|de|desde|hasta|" + _any_of({**WEEKDAYS, **MONTHS}) + r")\s+)?manana\b"
    r"(?!\s*(?:[,/]|[oy]\s)\s*(?:la\s+)?(?:tarde|noche)\b)"
    r"|\bhoy\b(?!\s+en\s+(?:dia|adelante|ocho|quince)\b)")
#: "lunes" to "viernes". A habit ("los lunes", "cada lunes") and a day that is ``over`` ("el lunes pasado") name no day
#: to come. One of another week or month ("el viernes de la próxima semana", "el primer lunes"), a limit ("después
#: del lunes", "hasta el lunes") and one beside other digits ("lunes 13 de mayo", "martes 2 personas") are not the next
#: one for certain.
_SPANISH_WEEKDAY_RE = re.compile(
    r"\b(?:(?P<over>los|un|algun|ningun|cualquier|cada|pasado|ultimo)\s+"
    r"|(?P<which>primer|segundo|tercer|cuarto|del|al|desde\s+el|hasta\s+el)\s+)?"
    r"(?P<word>" + "|".join(_SPANISH_WEEKDAYS) + r")\b"
    r"(?:\s+(?P<past>pasado)\b|\s+(?P<other>santo|de\s+la)\b|" + _ITS_NUMBER
    + r"|(?P<digits>(?:,?\s+|\s*/\s*)\d{1,2}\b(?!" + _AN_HOUR + r")))?")
#: Those digits are a day of the month: «sexta 27 à tarde», and not «viernes 2 personas» nor «sexta, 1 corte».
_ITS_OWN_DAY_RE = re.compile(r"\D*(?!1[ \t]+[a-z])(\d{1,2})(?:(?:st|nd|rd|th)\b|\b" + _NO_DAY_NUMBER + r")")
#: What leaves that number in doubt: it may begin the hours of the weekday («segunda 8 às 10h», «segunda 8, 9 ou 10h»),
#: or the text names a year or a month («sexta 5, ano que vem»).
_UNTIL_RE = re.compile(r"\s*(?:a|as|a\s+las|ate|hasta|para|pra|to|until|till|[\-–—/]"
                       r"|,(?=\s*\d{1,2}(?:\s*,\s*\d{1,2})*\s+(?:ou?|or|e|y|and)\s))\s*(\d{1,2})(?!\d)")
#: The hours after which a list goes on from 1 or from 0: «Sunday 12, 2 or 3 pm», «segunda 23, 0 ou 1h».
_LATE_HOURS = frozenset({8, 9, 10, 11, 12, 21, 22, 23})
#: Where a number alone beside a weekday is its day of the month for certain: at the end of the text or of the line,
#: before a mark of punctuation and before «of next month». Before anything else it may be an hour or a count.
_ENDS_RE = re.compile(r"[ \t]*(?:\Z|[\r\n,;!?)\]*»”]|\.(?!\w))|" + _OF_NEXT_MONTH)
_YEAR_OR_MONTH_RE = re.compile(r"\b(?:(?:19|20)\d\d|ano|year|mes|month)\b")
#: What may stand between a weekday and the date that it belongs to: «sexta-feira (17/04)», «sexta de manhã, dia 17/04»,
#: «17/04 às 10h, na sexta». With any other word between them they are two days: «quarta ou 08/04», «8/7 a quarta»,
#: «sexta não posso, 17/04».
_BESIDE_RE = re.compile(
    r"\b(?:feira|que\s+vem|d[aeo]|dia|data|date|hora|horario|n[ao](?=\s*$|\s+dia\b)|numa?|em|uma?|el|la|the|on|at|as"
    r"|a\s+(?:las|tarde|noite)|in\s+the|pela|por\s+la|manha|manana|tarde|noite|noche|morning|afternoon|evening|night"
    r"|am|pm|hs?|hrs?|horas|\d{1,2}(?::\d\d|h\d\d|hs?)?|ano|(?:19|20)\d\d|mes|of|next|month|proxim[ao]"
    r"|ultim[ao]|last|primeir[ao]|primer|first|second|third)\b")
#: A word that joins two days, right before or right after one that is over: «última quinta ou 22/10».
_JOINED_BEFORE_RE = re.compile(r"\b(?:and|or|ou|" + _JOINS + r")\s+(?:(?:a|el|la|n[ao]|on|the)\s+)*$")
_JOINED_AFTER_RE = re.compile(r"(?:\s*,)?\s+(?:until|till|" + _JOINS + r")\b")
#: One more day, said by its number alone after the day of the text or before it: «sexta, 17/04 ou 18», «lunes 16, 17 y
#: 18», «Friday 20 at 10 or 21 at 11», «16 ou 17/04, sexta». After «ou» it is one before any word that counts nothing,
#: and anywhere before a word and one more number: «terça 3, 10 sala 5».
_TO_THE_DAY = r"(?:(?:a|el|entao|even|maybe|n[ao]|o|on|perhaps|quizas?|tal\s*vez|the)\s+){0,3}"
_ONE_MORE_DAY_RE = re.compile(
    r"(?<!\s)(?:(?:\s*,)?\s+"
    r"(?:(?P<range>a|al|ate|hasta|through|thru|till|to|until)|(?P<either>o|or|ou)|(?P<also>and|e|y))\s+"
    + _TO_THE_DAY + r"|\s*(?:[,;&+]|[./–—\-](?=\s))\s*(?:the\s+)?)"
    r"(?P<number>\d{1,2})(?:(?:st|nd|rd|th)\b|\b" + _NO_DAY_NUMBER + r")(?(either)|(?![ \t]+(?!" + _GOES_ON
    + r"|(?!(?:" + _JOINS + r")\b)[a-z]+[ \t]*[:\d])[a-z]))(?!\s+\d{3})(?P<at>\s+(?:as|a\s+las|at)\s+\d)?")
_ONE_DAY_BEFORE_RE = re.compile(
    r"(?<![\d/.:\-])\d{1,2}(?:st|nd|rd|th)?(?:\s*,)?\s+(?:" + _JOINS + r"|until|till)\s+" + _TO_THE_DAY
    + r"(?:(?:" + _any_of(WEEKDAYS) + r")(?:[-\s]feira)?(?:\s*,)?\s+(?:dia\s+|the\s+)?)?$")
#: The hour that ends right before that number, or the last one of a list: «às 10 ou 11», «from 9 to 10», «10h30 ou 11».
_HOUR_BEFORE_RE = re.compile(
    r"(?:\b(?:d?as|at|las|de|from|(?P<between>entre|between))\s+(?:\d{1,2}(?:\s*,|\s+(?:" + _JOINS + r"))\s+)*"
    r"|\b(?=\d{1,2}(?::|\s*(?:h|[ap]m\b)|" + _OF_THE_DAY + r")))(?P<hour>\d{1,2})(?:(?::|h|\s+[ey]\s+)[0-5]\d)?"
    r"(?:\s*(?:hs?|hrs?|horas|am|pm)?|" + _OF_THE_DAY + r")$")
#: A month that a small word names. With no day of its own in the text it leaves a weekday in doubt: «terça, vinte e
#: quatro de novembro», «the third Saturday in July».
_OF_A_MONTH_RE = re.compile(r"\b(?:del?|em|en|in|of)\s+(?P<word>" + _any_of(MONTHS) + r")\b")
#: How many days ahead «segunda 16» may be and still be read as that day. Any further, the person is asked.
_NUMBERED_WEEKDAY_DAYS = 30


def _next_weekday(weekday: int, today: date) -> date:
    """The NEXT day with that ``date.weekday()``, strictly after ``today``."""
    return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)


def _numbered_weekday(weekday: int, number: int, today: date) -> Optional[date]:
    """The day with that ``date.weekday()`` and that day of the month, today or in the next
    :data:`_NUMBERED_WEEKDAY_DAYS` days: «segunda 16». «segunda 3», said on 25 June, is none: the first one is 3 August,
    and the 3 may be an hour of the next Monday."""
    days = (today + timedelta(days=ahead) for ahead in range(_NUMBERED_WEEKDAY_DAYS + 1))
    return next((day for day in days if day.day == number and day.weekday() == weekday), None)


def _coming_weekdays(e: str, today: date) -> "dict[int, date]":
    """The next day of each weekday, strictly after ``today``, but for the ones that are not of the week the text
    ``e`` names: on a Monday «semana que vem, na terça» is not the day after."""
    coming = {weekday: _next_weekday(weekday, today) for weekday in range(7)}
    # A week begins on Sunday or on Monday, so the next one is certain from the later of the two.
    next_week, counted = max(coming[6], coming[0]), _parse_numeric_relative(e, today)
    for week in _WEEK_RE.finditer(e):
        coming = {weekday: day for weekday, day in coming.items()
                  if (day >= next_week if week["next"] else week["this"] and day < next_week)}
    return {weekday: day for weekday, day in coming.items() if counted in (None, day)}


def _spanish_relative_days(e: str, today: date) -> "list[tuple[int, int, date]]":
    """The days that «hoy», «mañana» and «pasado mañana» name in a folded text, each with its place in it."""
    return [(*m.span(), today + timedelta(days=0 if m[0] == "hoy" else 2 if m["after"] else 1))
            for m in _SPANISH_RELATIVE_RE.finditer(e) if not m["other"]]


def _is_beside(e: str, end: int, start: int) -> bool:
    """Whether nothing but small words stands in a folded text between the place where one day ends and the place where
    the next one starts: the two may be one day said twice."""
    return start - end <= 40 and not re.search(r"\w", _BESIDE_RE.sub(" ", e[end:start]))


def _names_one_more_day(e: str, places: "list[tuple[int, int, date]]") -> bool:
    """Whether a number alone names one more day than the one of ``places``: «sexta, 17/04 ou 18». One that goes on with
    the hours does not: «às 10 ou 11», «from 10 to 14», «às 10 e 30»."""
    said = [(start, end) for start, end, _ in places if any(map(str.isdigit, e[start:end]))]
    for start, _ in said:
        before = _ONE_DAY_BEFORE_RE.search(e, max(0, start - 45), start)
        if before and not any(first <= before.start() < last for first, last in said):
            return True
    for m in _ONE_MORE_DAY_RE.finditer(e, min((end for _, end in said), default=len(e))):
        number, clock = int(m["number"]), _HOUR_BEFORE_RE.search(e, max(0, m.start() - 30), m.start())
        if clock and not m["at"]:
            hour = int(clock["hour"])
            if (number == hour + 1 or m["also"] and number % 5 == 0
                    or (m["range"] or clock["between"]) and hour < number < 24):
                continue
        if 1 <= number <= 31:
            return True
    return False


def _weekdays_named(
        e: str, today: date, found: "list[tuple[int, int, date]]") -> "Optional[list[tuple[int, int, date]]]":
    """The days that the weekdays of a folded text name, each with its place, or ``None`` when one of them cannot be told.

    ``found`` are the days the text names in another form, each with the two ends of its place in the text, in order. A
    weekday beside one that falls on it belongs to that date and names no second day («7 de abril, martes»). Any other
    is the NEXT one, strictly after ``today``, unless the text says that it is another one."""
    named: "list[tuple[int, int, date]]" = []
    coming, places = _coming_weekdays(e, today), [start for start, _, _ in found]
    months = {day.month for _, _, day in found}
    of_a_month = any(MONTHS[m["word"]] not in months for m in _OF_A_MONTH_RE.finditer(e))
    next_month, of_which = _NEXT_MONTH_RE.search(e), _YEAR_OR_MONTH_RE.search(e)
    for m in (*_MENTION_WEEKDAY_RE.finditer(e), *_SPANISH_WEEKDAY_RE.finditer(e)):
        said, weekday = m.groupdict(), WEEKDAYS[m["word"]]
        ordinal = said.get("ordinal") and m["word"] in _WEEKDAY_COLLIDERS
        if said.get("coll") and m["word"] in _WEEKDAY_COLLIDERS:
            continue
        if ordinal or said["past"] or said["over"] and not said["other"]:
            # «17/07 ou quarta consulta»: it may be one of two days after all.
            if (_JOINED_BEFORE_RE.search(e, max(0, m.start() - 20), m.start())
                    or not ordinal and _JOINED_AFTER_RE.match(e, m.end())):
                return None
            continue
        number, after = int(said["nth"] or said["number"] or 0), bisect_left(places, m.start())
        # «20/03, sexta 27 à tarde» has two days: the weekday has a number of its own.
        own = _ITS_OWN_DAY_RE.match(e, m.start("digits")) if said["digits"] else None
        if any(day.weekday() == weekday and (int(own[1]) if own else number) in (0, day.day)
               and (_is_beside(e, end, m.start("word")) if end <= m.start() else _is_beside(e, m.end("word"), start))
               for start, end, day in found[max(0, after - 1):after + 1]):
            continue
        day = coming.get(weekday)
        if number:
            numbered, until = _numbered_weekday(weekday, number, today), _UNTIL_RE.match(e, m.end())
            then = int(until[1]) if until else number
            # In the week that the text names, and before what may end its hours, only the next one is certain. A number
            # alone («sexta 20», and not «Friday the 20th») has to end there too: it is a day in «sexta 20 às 10h», and
            # a count in «sexta 3 no máximo».
            certain = len(coming) == 7 and then <= number
            if not (said["nth"] or said["the"] or said["th"]):
                certain = certain and bool(_ENDS_RE.match(e, m.end())) and not (then < 5 and number in _LATE_HOURS)
            if numbered != day and not certain:
                return None
            day = numbered
        # «Saturday the 7th of next month» is told by the two of them. «terça do mês que vem» is not.
        if next_month:
            in_that_month = bool(number and day and day.month == today.month % 12 + 1)
        else:
            in_that_month = not (number and of_which)
        if day is None or of_a_month or not in_that_month or said["which"] or said["other"] or said["digits"]:
            return None
        named.append((*m.span(), day))
    return named


def _next_day_of_month(day: int, today: date) -> Optional[date]:
    """The next calendar date whose day-of-month is ``day``, today-or-later — the "dia N" rule,
    the day-only analogue of `_year_for`. None if no month within the coming year has such a day
    (e.g. a 31 the caller did not screen; ``day`` is already range-checked to 1–31)."""
    year, month = today.year, today.month
    for _ in range(13):
        try:
            candidate: Optional[date] = date(year, month, day)
        except ValueError:
            candidate = None
        if candidate is not None and candidate >= today:
            return candidate
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return None      # pragma: no cover — a day in 1–31 always lands within 13 months


def _may_be_hours(m: "re.Match[str]") -> bool:
    """Whether a day and a month without a year may be hours as well: «quinta, 8-10», «segunda 11.05»."""
    first, second = int(m[1]), int(m[2])
    mark = m[0][len(m[1])]
    return mark == "-" and first < second or mark == "." and first < 24 and m[2] in ("05", "10")


def _days_named(text: str, today: date) -> "Optional[list[date]]":
    """What :func:`date_mentions` returns, or ``None`` when the text names a day that cannot be told.

    One day read out of two is worse than none: a text that names exactly one is, for the caller, the day asked for."""
    e = _fold(text or "")
    if _UNREAD_DAY_RE.search(e):
        return None
    found: "list[tuple[int, int, date]]" = []           # each with its place in the text
    hours: "list[date]" = []                            # «8-10»: the 8th of October, or from 8 to 10
    # Relative days — one match per phrase; the alternation's order keeps "depois de amanhã"
    # whole, so its inner "amanhã" is not counted a second time.
    for m in _MENTION_REL_RE.finditer(e):
        w = m.group(0)
        if w in ("depois de amanha", "day after tomorrow"):
            found.append((*m.span(), today + timedelta(days=2)))
        elif w in ("amanha", "tomorrow"):
            found.append((*m.span(), today + timedelta(days=1)))
        else:
            found.append((*m.span(), today))
    found += _spanish_relative_days(e, today)
    # Explicit ISO dates first; then blank them so the numeric pass does not re-read their digits
    # ("2026-07-11" must not also parse as "07-11").
    for m in _ISO_RE.finditer(e):
        try:
            found.append((*m.span(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            pass
    for m in _NUMERIC_RE.finditer(_without_hours(_ISO_RE.sub(_blank, e))):
        day, month = int(m.group(1)), int(m.group(2))
        if m.group(3):
            year = int(m.group(3))
            year += 2000 if year < 100 else 0
            try:
                found.append((*m.span(), date(year, month, day)))
            except ValueError:
                pass
        else:
            rolled = _dated(m, day, month, today)
            if rolled is not None and _may_be_hours(m):
                hours.append(rolled)
            elif rolled is not None:
                found.append((*m.span(), rolled))
            elif 1 <= day <= 31 and 1 <= month <= 12:
                return None
    # Written months: "N de <mês>" (day-first) and "<Month> N" (month-first).
    written = [(m, _month_of(m)) for m in _NAMED_RE.finditer(e)]
    days = [(m, month, m["day"], m.span()) for m, month in written if month]
    days += [(m, MONTHS[m["word"]], m["day"], m.span()) for m in _months_first(e)]
    # «15 de abril 10:00» has its hour after the month. In «sexta, May 10 am» the 10 is an hour or the day.
    at_an_hour = [m for m in _NAMED_MONTH_FIRST_RE.finditer(e)
                  if m["year"] is None and _ITS_HOUR_RE.match(e, m.end("day"))]
    if not all(_DAY_BEFORE_RE.search(e, max(0, m.start() - 20), m.start()) for m in at_an_hour):
        return None
    # The first day of a list has the month of the last one: «15 e 16 de abril». The end of another date is no such day:
    # «31/3 e 15 de abril», «April 9 to 11 May».
    taken = {at for start, end in [(start, end) for start, end, _ in found] + [place for _, _, _, place in days]
             for at in range(start, end)}
    for m, named_month in written:
        first = _FIRST_DAY_RE.search(e, max(0, m.start() - 20), m.start())
        if named_month and first and first.start() not in taken:
            days.append((m, named_month, first[1], first.span(1)))
    for m, month, day_said, place in days:
        named = _dated(m, int(day_said), month, today)
        if named is not None:
            found.append((*place, named))
        elif 1 <= int(day_said) <= 31:
            return None
    # "dia N" — a bare day-of-month 1–31; out of range is not a day, and one of this month is not «do mês que vem».
    next_month = _NEXT_MONTH_RE.search(e)
    for m in _MENTION_DIA_N_RE.finditer(e):
        n = int(m.group(1))
        if 1 <= n <= 31:
            dom = _next_day_of_month(n, today)
            if dom is not None and dom.month == today.month and next_month:
                return None
            if dom is not None:
                found.append((*m.span(), dom))
    # The weekdays are last, because one beside a date that falls on it («segunda, 16 de março») belongs to that date.
    weekdays = _weekdays_named(e, today, sorted(found))
    if weekdays is None or hours and not weekdays and _A_WEEKDAY_RE.search(e):
        return None                                     # «última sexta 8.10» names no 8 October
    found += weekdays
    every = sorted({*(day for _, _, day in found), *hours})
    # A weekday or an hour of the text was no second day. A number alone may still be one: «sexta, 17/04 ou 18».
    left_out = at_an_hour or _A_WEEKDAY_RE.search(e) or _without_hours(e) != e
    if len(every) == 1 and left_out and _names_one_more_day(e, found):
        return None
    return every


def date_mentions(text: str, today: date) -> "list[date]":
    """Every calendar date NAMED in a free sentence, resolved against ``today`` — sorted and
    de-duplicated, ``[]`` when the sentence names none, and when one of them cannot be told: «15 de abril, 2030
    convidados», «terça, dia 14 do mês que vem», «1º de abril».

    Reads the forms `resolve_date` reads (relative days "hoje"/"amanhã"/"depois de amanhã",
    weekday names, numeric dd/mm, ISO, and written "9 de julho", in Portuguese, English and
    Spanish) PLUS "dia N", each BY WHOLE WORD, and resolves each with `resolve_date`'s own rules
    (the next weekday strictly after today; a bare day/month that rolls to today-or-later). It is
    the host's reader for "the date the contact asked for", and the host applies its own "exactly one
    date" rule to the list. The whole-word reading and the pt collision guard are the difference from
    `resolve_date`, which reads by sub-string the single expression a model hands it."""
    return _days_named(text, today) or []


def _iso_to_date(iso: str) -> date:
    """'YYYY-MM-DD' → ``date``. A module-level helper because inside the service the parameter is
    itself named ``date`` and shadows the class."""
    return date.fromisoformat(iso)


class SchedulerError(RuntimeError):
    """A recoverable domain error (unknown host, slot taken, past date, unknown id)."""


# Two sentences a model may read. They name no role on purpose: a list of roles is an invitation to
# pick the widest one. They say nothing about the appointment that was asked for either.
_ROLE_MISSING = ("the host did not say who is asking: the caller's role is missing. The host passes it "
                 "with every call; never fill it in yourself")
_IDENTITY_MISSING = ("the host did not say who is asking: this role sees only its own appointments and "
                     "no identity came with it")


def _role_of(role: object) -> str:
    """The role of whoever is asking, in capitals. A call that does not say it is REFUSED, never
    widened: no role, a blank one and a value that is no text are all nobody's.

    The blanks around a role are NOT taken off, so ``" ADMIN "`` is a role this vertical does not
    know. Only ASCII is put in capitals: ``upper`` turns the dotless ``ı`` into ``I`` and the long
    ``ſ`` into ``S``, which would read a word nobody configured as an oversight role."""
    said = role if isinstance(role, str) else ""
    if not said.strip():
        raise SchedulerError(_ROLE_MISSING)
    return said.upper() if said.isascii() else said


class SchedulerService:
    def __init__(
        self,
        store: Optional[AppointmentStore] = None,
        *,
        config: Optional[SchedulerConfig] = None,
        country: Optional[str] = None,
        state: Optional[str] = None,
        holidays: Optional[Iterable[date]] = None,
        today: Optional[Callable[[], date]] = None,
        catalog: Optional[Iterable["CatalogItem"]] = None,
    ) -> None:
        self.store: AppointmentStore = store or InMemoryAppointmentStore()
        # The tenant's catalog (services + products), the single source read from
        # ``schedule_config["catalog"]``. Empty (the default) → the SECRETARY behaves exactly as
        # before. In this slice its only agenda-side effect is the PRODUCT guard below: a product
        # id is never scheduled. A later change reads ``duration_minutes`` to book by duration.
        self.catalog: tuple[CatalogItem, ...] = tuple(catalog or ())
        # The tenant's rules (hours/lunch/weekends/slot) drive the availability engine; the
        # host injects config + location (country/state → holidays) per tenant. With none,
        # sensible defaults apply (classic 09–17 working day, no holiday filtering).
        self._config = config or SchedulerConfig()
        self._country, self._state = country, state
        self._holidays = list(holidays) if holidays is not None else None
        self._engine = AvailabilityEngine(self._config, country=country, state=state,
                                          holidays=self._holidays)
        self._slots: tuple[str, ...] = tuple(self._engine.slot_starts())
        # Injectable clock keeps the "start from tomorrow" rule deterministic in tests.
        self._today: Callable[[], date] = today or date.today

    # ── settings (config read/write — the host authorises WHO via RBAC) ──
    def get_settings(self) -> dict:
        """The tenant's current scheduling rules (hours/lunch/weekends/slot/policy)."""
        return self._config.to_dict()

    def set_settings(self, **overrides: object) -> dict:
        """Update scheduling rules and rebuild the availability engine. Only the fields
        passed (non-None) change; raises on a malformed value. The *vertical* applies the
        change; the *host* decides who may call it (supervisor) — this is just the writer.
        """
        raw = {**self._config.to_dict(),
               **{k: v for k, v in overrides.items() if v is not None}}
        try:
            new_config = SchedulerConfig(raw)
            new_config.validate()
        except (ValueError, TypeError) as exc:
            raise SchedulerError(f"invalid schedule settings: {exc}") from exc
        self._config = new_config
        self._engine = AvailabilityEngine(self._config, country=self._country,
                                          state=self._state, holidays=self._holidays)
        self._slots = tuple(self._engine.slot_starts())
        return self._config.to_dict()

    def set_auto_confirm(self, host_id: str, value: bool) -> Host:
        """Set a professional's auto_confirm flag (the EMPLOYEE's own choice; the host pins
        host_id to the caller's own agenda for non-supervisors via RBAC)."""
        host = self.store.get_host(host_id)
        if host is None:
            raise SchedulerError(f"unknown host: {host_id}")
        host.auto_confirm = bool(value)
        # Persist the change: a store adapter's ``get_host`` may return a fresh object rebuilt
        # from a row (the Postgres adapter does), so mutating the returned ``Host`` writes
        # nothing by itself — the flag has to go back through the store or it is lost when the
        # turn ends. The in-memory store returns the live object, so this is a no-op there.
        self.store.put_host(host)
        return host

    # ── whose agenda does this call act on? ────────────────────────────
    # ONE door, for every call that reads or writes an agenda. It replaces `_resolve_host_id`,
    # which answered the question in three callers and REPORTED it in none: it may substitute one
    # professional's string for another's id (a model-invented name-slug, a lone specialty), and
    # both `check_availability` and `book` then echoed the caller's own argument back, so the
    # substitution read as agreement. Live trace 731 (2026-09-03): the model booked with an id the
    # catalogue it had just been shown did not list, carrying a `host_name` for a professional who
    # does not work here, and the turn answered "Booked … with <that name>". The reply named
    # whoever the CALLER said, the row landed on whoever the VERTICAL resolved, and nothing in
    # between compared the two. A substitution nobody can see is a booking in the wrong agenda
    # that nobody can see — so this door returns the catalogue Host, and its refusals carry the
    # roster instead of a bare error the model answers with a second guess.
    def _roster(self) -> str:
        """The bookable professionals, as a line a model can relay to the client."""
        hosts = self.store.list_hosts()
        if not hosts:
            return "nobody is configured as bookable here"
        return "; ".join(f"{h.name} [{h.host_id}]" for h in hosts)

    def _host_candidates(self, text: str) -> list[Host]:
        """Every catalogue host a free string could mean — 0, 1 or many. Never picks.

        Delegates to :func:`cogno_praxis.scheduler.names.host_candidates` over this service's
        own roster, so the booking resolver and the catalog import door agree by construction.
        """
        return host_candidates(text, self.store.list_hosts())

    def _canonical_service_id(self, service_id: str) -> str:
        """Resolve a ``service_id`` the model gave as a NAME or slug («Coloração», «coloracao») to
        the EXACT catalog id, through the SAME ``resolve_item_token`` the total uses — but only when
        it names exactly ONE item; a token matching nobody or TWO is returned unchanged, so the
        guard's own refusal (unknown / ambiguous) still fires. A PRODUCT name resolves to its id and
        is then refused as a product. An exact id, no id, or no catalog → unchanged."""
        sid = (service_id or "").strip()
        if not sid or not self.catalog or any(it.item_id == sid for it in self.catalog):
            return sid
        it = resolve_item_token(sid, self.catalog)
        return it.item_id if it is not None else sid

    def _guard_service_id(self, service_id: str) -> None:
        """The PRODUCT guard: a booking call that names a catalog PRODUCT is refused —
        recoverably — because a product is never scheduled, it is explained. An id the catalog
        does not know is refused WITH the bookable services (never booked blind, never a pick).

        No catalog, or no ``service_id`` → nothing happens (the carrier-absent path is exactly
        today's behaviour). A name or slug is first resolved to its exact id; with a catalog
        present, a service id passes through. The duration-aware booking drives it elsewhere.
        """
        sid = self._canonical_service_id(service_id)
        if not sid or not self.catalog:
            return
        by_id = {it.item_id: it for it in self.catalog}
        it = by_id.get(sid)
        if it is None:
            services = ", ".join(f"{s.name} [{s.item_id}]"
                                 for s in self.catalog if s.is_service) or "(none)"
            raise SchedulerError(
                f"unknown service: {sid!r} is not in the catalog, and NOTHING was written. The "
                f"bookable services are: {services}. Do NOT pick one yourself — show them and ask.")
        if it.is_product:
            raise SchedulerError(
                f"{it.name} is a PRODUCT, not a service — it cannot be scheduled. Describe it and "
                f"its price if asked; the purchase is made in person. NOTHING was written.")

    # ── the SERVICE a call books, and WHO performs it ─────────────────────────────────
    def _service_item(self, service_id: str) -> "Optional[CatalogItem]":
        """The catalog SERVICE a ``service_id`` names (by id, name or slug), or None (no
        catalog, no id, or — already refused by :meth:`_guard_service_id` — an unknown id or a
        product)."""
        sid = self._canonical_service_id(service_id)
        if not sid or not self.catalog:
            return None
        it = next((i for i in self.catalog if i.item_id == sid), None)
        return it if (it is not None and it.is_service) else None

    def _service_performers(self, item: "CatalogItem") -> list[Host]:
        """The professionals who perform a service, from the roster NOW (``all_hosts`` → everyone
        with an agenda; else the ``host_ids``, those still schedulable)."""
        hosts = self.store.list_hosts()
        if item.all_hosts:
            return hosts
        by_id = {h.host_id: h for h in hosts}
        return [by_id[hid] for hid in item.host_ids if hid in by_id]

    def _guard_service_professional(self, item: "Optional[CatalogItem]", host: Host) -> None:
        """Per-professional guard: a service a professional does NOT perform
        is refused BEFORE anything is written, and the refusal carries WHO does perform it — the
        shape of :meth:`_host_for`, so the model relays it in one message instead of guessing.

        ``all_hosts`` passes for everyone; a named professional passes only if they are in the
        service's ``host_ids``. No service (``None``) → nothing to check (the carrier-absent path)."""
        if item is None or item.all_hosts or host.host_id in item.host_ids:
            return
        performers = self._service_performers(item)
        who = "; ".join(f"{h.name} [{h.host_id}]" for h in performers) or "nobody with an agenda"
        raise SchedulerError(
            f"{host.name} does not perform {item.name!r}, and NOTHING was written. Who does: "
            f"{who}. Do NOT pick one yourself — show this to the client and ask.")

    def _require_service_when_catalog(self, service_id: str) -> "Optional[CatalogItem]":
        """Decide the service a WRITE books, enforcing "carrier present → stricter".

        With a service id → that service. Without one, but a catalog that offers services → REFUSE
        (ask which), UNLESS exactly one service exists (then it is unambiguous and used). Without a
        catalog → None (today's slot behaviour). The qwen model omits optional args, so a silent
        fallback to the fixed slot would quietly book the wrong interval; the refusal is recoverable
        and carries the services."""
        item = self._service_item(service_id)
        if item is not None or (service_id or "").strip():
            return item
        choice = services_for_choice(self.catalog)        # ONE definition (the host reads it too)
        if not choice:
            services = [it for it in self.catalog if it.is_service]
            return services[0] if services else None       # exactly one → used; none → slot
        svc_list = "; ".join(f"{s.name} [{s.item_id}]" for s in choice)
        raise SchedulerError(
            "which service? NOTHING was written — this agenda books by a service's duration. "
            f"Name one of: {svc_list}. Do NOT pick one yourself — show them and ask the client.")

    def _taken_intervals(self, host_id: str, iso_date: str, *, exclude_id: str = "",
                         ) -> list[tuple[int, int]]:
        """The ACTIVE bookings on a professional/day as minute intervals ``[start, start+dur)`` —
        a row with ``duration_minutes=0`` (legacy/fixed slot) measured at the tenant slot. The
        interval twin of ``booked_times``; every overlap check in the service reads it."""
        slot = self._config.slot_duration_minutes
        out: list[tuple[int, int]] = []
        for a in self.store.list(host_id=host_id):
            if (a.date != iso_date or a.status not in ACTIVE_STATUS
                    or a.appointment_id == exclude_id):
                continue
            start = minutes_of(a.time)
            out.append((start, start + (a.duration_minutes or slot)))
        return out

    def _free_starts(self, host_id: str, iso_date: str, item: "Optional[CatalogItem]",
                     *, exclude_id: str = "") -> list[str]:
        """The bookable start times on a professional/day: a SERVICE's fitting starts (its duration,
        the granularity grid) or — without a service — the tenant's fixed slots, BOTH filtered by
        interval OVERLAP (not equal start), so a long booking removes every start it covers."""
        taken = self._taken_intervals(host_id, iso_date, exclude_id=exclude_id)
        if item is not None:
            return self._engine.fitting_starts(_iso_to_date(iso_date),
                                               item.duration_minutes, taken)
        slot = self._config.slot_duration_minutes
        return [s for s in self._slots
                if not any(intervals_overlap(minutes_of(s), minutes_of(s) + slot, t0, t1)
                           for t0, t1 in taken)]

    def _add_appt(self, appt: Appointment) -> None:
        """Persist a new row through the store's atomic ``add_if_free`` (interval guard + advisory
        lock on Postgres) when it offers one, else the plain ``add`` after the service's own
        pre-check. The getattr keeps a custom/legacy store that predates ``add_if_free`` working —
        its pre-check already ran, exactly as today."""
        add_if_free = getattr(self.store, "add_if_free", None)
        if add_if_free is not None:
            add_if_free(appt, slot_minutes=self._config.slot_duration_minutes)
        else:
            self.store.add(appt)

    def _update_appt(self, appt: Appointment) -> None:
        """Persist a row that MOVES or REVIVES (reschedule; a status back to the live agenda) through
        the store's ``update_if_free`` — the same interval guard and, on Postgres, the same advisory
        lock as :meth:`_add_appt` — else the plain ``update`` after the service's own pre-check. A
        move written outside the lock could commit an interval that overlaps a concurrent booking
        from a different start, which the unique index (equal starts only) does not see."""
        update_if_free = getattr(self.store, "update_if_free", None)
        if update_if_free is not None:
            update_if_free(appt, slot_minutes=self._config.slot_duration_minutes)
        else:
            self.store.update(appt)

    def _host_for(self, text: str) -> Host:
        """Exactly one catalogue host for a free string, or a refusal that says which case it is.

        The refusals are written for the MODEL that will relay them: they say that nothing was
        written, they carry the roster (or the two candidates) so the answer is one message and
        not another round-trip, and they say **do not pick one yourself** — because the failure
        this whole door exists for is a silent pick, not a loud error. They keep the historical
        ``unknown host`` opening so a caller matching on it keeps working.
        """
        exact = self.store.get_host(text)
        if exact is not None:
            return exact
        cands = self._host_candidates(text)
        if len(cands) == 1:
            return cands[0]
        if not cands:
            raise SchedulerError(
                f"unknown host: {text!r} — nobody bookable here goes by that, and NOTHING was "
                f"written. The professionals who can be booked are: {self._roster()}. Do NOT "
                f"pick one yourself: show this list to the client and ask which one they mean.")
        raise SchedulerError(
            f"unknown host: {text!r} is ambiguous — it matches {len(cands)} professionals "
            f"({'; '.join(f'{h.name} [{h.host_id}]' for h in cands)}), and NOTHING was written. "
            f"Ask the client which one they mean; do NOT pick one yourself.")

    def resolve_agenda(self, host_id: str = "", host_name: str = "") -> Host:
        """The catalogue host this call acts on, or a :class:`SchedulerError` explaining why not.

        ``host_id`` is the catalogue id (or anything that resolves to exactly one); ``host_name``
        is **the professional the client named**, and when both are given they must be the same
        person. They can disagree — trace 731 carried an id and a name that no single row could
        satisfy — and the cheap moment to find out is before the write, not after it.

        Callers get the :class:`Host`, not an id, so what they echo back to the client comes from
        the CATALOGUE. That is the half that makes a substitution audible.
        """
        given, named = (host_id or "").strip(), (host_name or "").strip()
        if not given and not named:
            raise SchedulerError(
                f"unknown host: none was given, and NOTHING was written. The professionals who "
                f"can be booked are: {self._roster()}. Ask the client which one they mean.")
        # A model-invented ``host_id`` — one no professional in the catalogue answers to — is
        # REWRITTEN to the professional the client NAMED, when that name resolves to exactly one
        # (measured 2026-11: a held booking with ``host_id="REDACTED"``, a value the model made up,
        # beside ``host_name="Dr. Ulpiano Krusvel"``, the lone Ulpiano). The rule lives in
        # ``names.host_id_rewrite`` so the host's held-booking gate repairs exactly the ids this door
        # repairs on the «sim». It fires ONLY for that shape, BEFORE the branches below, so they are
        # untouched: a blank/unknown/ambiguous name returns ``None`` here and falls through to the
        # id's own refusal, and a VALID id (which `host_id_rewrite` leaves alone) still reaches the
        # trace-731 «two agendas» check.
        repaired = host_id_rewrite(given, named, self.store.list_hosts())
        if repaired is not None:
            return repaired
        by_id = self._host_for(given) if given else None
        by_name = self._host_for(named) if named else None
        if by_id is not None and by_name is not None and by_id.host_id != by_name.host_id:
            raise SchedulerError(
                f"unknown host: this call names {named!r} ({by_name.name} [{by_name.host_id}]) "
                f"but passes host_id {given!r} ({by_id.name} [{by_id.host_id}]) — two different "
                f"agendas, so NOTHING was written. Re-issue it with the id of the professional "
                f"the client actually named, or ask the client which one they mean.")
        # One of the two branches ran (the empty/empty case raised above) and both raise rather
        # than return None, so this is total — spelled as a fallback, not an ``assert``, because
        # ``python -O`` strips asserts and a stripped guard on a write path is no guard.
        if by_id is not None:
            return by_id
        if by_name is not None:
            return by_name
        raise SchedulerError(                                      # pragma: no cover
            f"unknown host: {host_id!r}/{host_name!r} could not be resolved to one agenda, "
            f"and NOTHING was written. Bookable: {self._roster()}.")

    # ── reads ──────────────────────────────────────────────────────────
    def list_hosts(self) -> list[Host]:
        return self.store.list_hosts()

    def check_availability(self, host_id: str, date: str, *, host_name: str = "",
                           service_id: str = "") -> list[str]:
        """Free slots on a date. ``host_name`` is the professional the CLIENT named — passing it
        makes this read verify the agenda instead of trusting the id it was handed. ``service_id``
        (when a catalog is configured) is PRODUCT-guarded, performer-checked, and — when it names a
        SERVICE — reported as the starts where that service's whole DURATION fits. Without
        a service the tenant's fixed slots are returned, filtered by interval overlap so a long
        booking already on the day removes every start it covers."""
        self._guard_service_id(service_id)
        host = self.resolve_agenda(host_id, host_name)
        item = self._service_item(service_id)
        self._guard_service_professional(item, host)
        self._require_future(date)
        self._require_working_day(date)
        return self._free_starts(host.host_id, date, item)

    def next_available_day(self, host_id: str, after_date: str, *,
                           horizon_days: int = 14) -> Optional[tuple[str, list[str]]]:
        """The first WORKING day *after* ``after_date`` that still has a free slot for
        ``host_id`` — the overflow answer when the requested day is full. Skips
        holidays/weekends (the engine decides which days count). Returns
        ``(iso_date, free_slots)`` or ``None`` if nothing opens within ``horizon_days``
        working days scanned. Never books — a pure look-ahead the secretary can OFFER."""
        host_id = self.resolve_agenda(host_id).host_id
        cursor = date.fromisoformat(after_date) + timedelta(days=1)
        scanned = 0
        # Hard calendar cap so a long holiday stretch can't loop indefinitely.
        for _ in range(horizon_days * 3 + 7):
            if scanned >= horizon_days:
                break
            working, _reason = self._engine.is_working_day(cursor)
            if working:
                scanned += 1
                # Interval-filtered, like every other availability read: a long booking on the day
                # removes every fixed slot it covers, not just its own start.
                free = self._free_starts(host_id, cursor.isoformat(), None)
                if free:
                    return cursor.isoformat(), free
            cursor += timedelta(days=1)
        return None

    def _sweep_expired(self) -> None:
        """Terminalize past-dated LIVE rows so the agenda never carries stale bookings and
        the financial ledger (the bookkeeper reads COMPLETED) reflects what actually happened.

        Without this a CONFIRMED row for last week keeps ``status=CONFIRMED`` forever — it is
        in ``ACTIVE_STATUS``, so it reappears in every "traga meus agendamentos" as if it were
        still upcoming, and ``COMPLETED`` is never actually recorded. Run lazily here (not via a
        cron): deterministic + idempotent on ``self._today()``, so it is safe to run on every
        read and in a multi-worker host — a second sweep re-writes the same terminal value — and
        the canonical read (this method, incl. the ``status='COMPLETED'`` the bookkeeper queries)
        always sees a swept agenda without new infra or a failure mode.

        Three financially-distinct outcomes — the split matters because COMPLETED is billable:
        - CONFIRMED real booking → COMPLETED: accepted and the date passed, so it happened →
          counts as revenue for the bookkeeper;
        - PENDING (never accepted) → CANCELED(reason='expired'): the professional never confirmed
          it, so it did NOT happen → excluded from the financials;
        - a past CONFIRMED *block* (host self-occupation, no client) → CANCELED(reason='expired'):
          a block is not a consultation, so it must never enter the COMPLETED/revenue set."""
        today = self._today()
        for appt in self.store.list():
            if appt.status not in ACTIVE_STATUS:
                continue
            try:
                appt_day = date.fromisoformat(appt.date)
            except ValueError:
                continue    # unparseable date → leave it; never silently terminalize a bad row
            if appt_day >= today:
                continue    # today or future is still live (matches the future-only booking rule)
            if appt.status == CONFIRMED and not appt.is_block:
                appt.status = COMPLETED
            else:           # PENDING, or a past CONFIRMED block → expired, NOT billable
                appt.status = CANCELED
                appt.cancel_reason = appt.cancel_reason or "expired"
            self.store.update(appt)

    def list_appointments(self, *, identity_id: Optional[str] = None,
                          role: Optional[str] = None, host_id: Optional[str] = None,
                          guest_id: Optional[str] = None,
                          with_name: Optional[str] = None,
                          status: Optional[str] = None,
                          include_history: bool = False) -> list[Appointment]:
        """Role-based visibility (parent parity), resolved in the VERTICAL:

        - GUEST → only their own bookings (``guest_id == identity_id``)
        - EMPLOYEE → only their own host agenda (``host_id == identity_id``)
        - SUPERVISOR / ADMIN / SECRETARY → everything in the scope, or the part of it that the
          explicit ``host_id``/``guest_id``/``with_name`` name: a filter NARROWS what they see
        - any other role → the narrowest view, the bookings of that ``identity_id``

        The host AUTHORISES (it assigns the ``identity_id`` + ``role``); the vertical just maps
        role→column and the store filters.

        **A call that does not say who is asking is REFUSED**, before the store is asked and before
        anything is swept: one with no ``role``, whatever else it carries, and one whose role sees
        only its own rows and whose ``identity_id`` is blank (:mod:`cogno_praxis.authorship`). An
        empty list would read as «there is nothing on the agenda», which nobody looked up. The
        filters of a role that sees only its own rows are ignored: they never widen it.

        By default only the LIVE agenda is returned — ``ACTIVE_STATUS`` (PENDING/CONFIRMED).
        Terminal rows (CANCELED/COMPLETED) are hidden so a stale cancellation never leaks into
        the reply (the parent's ``status != 'CANCELED'`` default; here also drops COMPLETED so
        the professional sees only what is still on the calendar). ``include_history=True``
        brings everything back when the user explicitly asks for past/canceled appointments.

        ``status`` is an exact-status filter ("traga só os pendentes" → ``PENDING``) applied
        AFTER the role visibility. Deterministic here — leaving it to the model ("only pending"
        as a prompt constraint over a mixed listing) is exactly what made the executor act on
        the wrong subset. An explicit terminal status (CANCELED/COMPLETED) implies history."""
        r = _role_of(role)
        if r not in OVERSIGHT_ROLES and not caller_id(identity_id):
            raise SchedulerError(_IDENTITY_MISSING)
        # Past-dated LIVE rows terminalize before ANY view resolves, and after the refusals: a
        # refused call writes nothing.
        self._sweep_expired()
        if r in OVERSIGHT_ROLES:               # everything, or what an explicit filter leaves of it
            asked = {"host_id": host_id, "guest_id": guest_id, "with_name": with_name}
            appts = self.store.list(**{k: v for k, v in asked.items() if v is not None})
        elif r == EMPLOYEE_ROLE:
            appts = self.store.list(host_id=identity_id)
        else:
            # a GUEST; and an unknown role → fail-safe to the same narrowest view (own
            # bookings), never "see all"
            appts = self.store.list(guest_id=identity_id)
        if status is not None and status.strip():
            s = status.strip().upper()
            if s not in VALID_STATUS:
                raise SchedulerError(
                    f"invalid status filter: {status} (use one of {', '.join(VALID_STATUS)})")
            return [a for a in appts if a.status == s]
        if not include_history:
            appts = [a for a in appts if a.status in ACTIVE_STATUS]
        return appts

    # ── writes ─────────────────────────────────────────────────────────
    def book(self, host_id: str, date: str, time: str, with_name: str,
             notes: str = "", *, guest_id: str = "", host_name: str = "",
             persona_id: str = "", service_id: str = "") -> Appointment:
        # ``service_id`` is PRODUCT-guarded first: a product id never becomes a booking,
        # an unknown id is refused with the services. A service id otherwise passes through — this
        # slice does not yet book by its duration (a later change does).
        self._guard_service_id(service_id)
        guest_id = caller_id(guest_id)         # recorded without the blanks around it
        # The agenda is decided ONCE, here, against the catalogue — and ``host_name`` is read as
        # the professional the client NAMED, not as a display label to copy down. A call whose id
        # and name are two different people is refused before anything is written.
        host = self.resolve_agenda(host_id, host_name)
        # The SERVICE this booking occupies. With a catalog, a write MUST name a service
        # (unless there is exactly one) — "carrier present → stricter"; the professional must
        # actually perform it. Without a catalog, ``item`` is None and the fixed slot is used, byte
        # for byte as before.
        item = self._require_service_when_catalog(service_id)
        self._guard_service_professional(item, host)
        host_id = host.host_id
        self._require_future(date)
        self._require_working_day(date)
        self._enforce_policies(host_id, date, time, with_name, guest_id=guest_id)
        duration = item.duration_minutes if item is not None else self._config.slot_duration_minutes
        # The candidate grid WITHOUT the day's bookings: a service fits on the granularity grid where
        # its whole interval lands inside hours and clear of lunch; without a service, the fixed
        # slots. ``time`` must be one of them, else it is not a bookable start at all.
        grid = (self._engine.fitting_starts(_iso_to_date(date), duration, [])
                if item is not None else list(self._slots))
        if time not in grid:
            if item is None:
                raise SchedulerError(f"{time} is not a bookable slot")
            # A service start that would cross lunch, overrun the day or sit off the grid: carry the
            # starts where THIS service's whole duration fits, so the model offers them in one shot.
            fits = self._free_starts(host_id, date, item)
            raise SchedulerError(
                f"{time} is not a bookable start for {item.name!r} ({item.duration_minutes} min). "
                f"Starts where it fits on {date}: {', '.join(fits) if fits else 'none that day'}")
        start, end = minutes_of(time), minutes_of(time) + duration
        if any(intervals_overlap(start, end, t0, t1)
               for t0, t1 in self._taken_intervals(host_id, date)):
            return self._resolve_slot_conflict(host_id, date, time, with_name, guest_id, item)
        # The professional's auto_confirm decides: instant CONFIRMED, or PENDING until they
        # accept (confirm_appointment). The booker's *role* never enters here — RBAC is
        # the host's job; the vertical only reads the professional's own setting.
        status = CONFIRMED if host.auto_confirm else PENDING
        appt = Appointment(
            appointment_id=uuid.uuid4().hex[:8], host_id=host_id, date=date,
            time=time, with_name=with_name, status=status, notes=notes,
            # The CATALOGUE's name, never the caller's: this field is what `list_appointments`
            # and the booking reply show, so a row that took ``host_name`` from the argument
            # could sit in one professional's agenda while announcing another's — measured on
            # live trace 731. The argument is an INPUT to `resolve_agenda`, not an output.
            guest_id=guest_id, host_name=host.name or host_name.strip(),
            # Quem marcou. Chega do HOST, nunca do modelo — e vazio significa «nao se sabe»,
            # nao «a persona base»: um valor que ninguem mediu responderia «quem agendou?»
            # com um palpite.
            persona_id=persona_id,
            # The service occupies its CONCRETE duration (a fixed-slot booking stores the tenant
            # slot, so the row carries the interval it owns without the store knowing the config).
            # The value is the catalogue's, kept on the row so a reschedule keeps the agreed price.
            service_id=item.item_id if item is not None else "",
            duration_minutes=duration,
            value_text=item.value_text if item is not None else "")
        try:
            self._add_appt(appt)
        except SlotTakenError:
            # A concurrent turn took an overlapping interval between the pre-check above and this
            # insert; the store's advisory-locked ``add_if_free`` caught what check-then-insert
            # cannot. Answer exactly as the pre-check would have — idempotent re-book, or free
            # alternatives.
            return self._resolve_slot_conflict(host_id, date, time, with_name, guest_id, item)
        return appt

    def _resolve_slot_conflict(self, host_id: str, date: str, time: str,
                               with_name: str, guest_id: str,
                               item: "Optional[CatalogItem]" = None) -> Appointment:
        """A slot is already taken: return the caller's OWN appointment, or raise with the
        free alternatives. Reached from the availability pre-check and from a lost race."""
        # Idempotent: re-booking the IDENTICAL appointment (same host/date/time/client)
        # returns the existing one instead of erroring. This makes the host's EGO↔judge
        # correction loop safe — a retry that re-issues the same booking succeeds rather
        # than colliding with its own first attempt. A *different* client still conflicts.
        existing = next(
            (a for a in self.store.list(host_id=host_id)
             if a.date == date and a.time == time and a.status in ACTIVE_STATUS), None)
        # "same client" = same stable guest_id when we have one, else the display name.
        if existing is not None and not existing.is_block and (
                (guest_id.strip() and existing.guest_id.strip() == guest_id.strip())
                or (not guest_id.strip() and with_name.strip()
                    and existing.with_name.strip().lower() == with_name.strip().lower())):
            return existing
        # Carry the free alternatives IN the error (the parent's SLOT_UNAVAILABLE pattern) so the
        # model offers them in one shot instead of re-looping — the starts where THIS service (or
        # the fixed slot) still fits, by interval.
        free = self._free_starts(host_id, date, item)
        free_txt = ", ".join(free) if free else "none that day"
        raise SchedulerError(
            f"{time} on {date} is already booked. Free slots on {date}: {free_txt}")

    def _authorize(self, appt: Appointment, identity_id: Optional[str],
                   role: Optional[str]) -> None:
        """Row-level ownership gate for the destructive mutations (cancel / update_status /
        reschedule). The parent enforced this INSIDE the tool; here the host injects the
        authenticated ``identity_id`` + ``role`` (exactly as it already does for
        ``list_appointments``) and the vertical maps role→column:

        - GUEST may only touch their OWN booking (``guest_id``)
        - EMPLOYEE may only touch their OWN agenda (``host_id``)
        - SUPERVISOR / ADMIN / SECRETARY → unscoped oversight
        - any other role touches nothing

        A call with no ``role`` is refused, never let through: the id of an appointment says
        nothing about who is asking. The three writes ask :func:`_role_of` before they read the
        row too, so such a call does not even learn that the id exists. Visibility already hides
        other people's rows; this is the second layer — a stale/leaked id can no longer mutate a
        row the caller does not own."""
        r = _role_of(role)
        if r in OVERSIGHT_ROLES:
            return
        if r == GUEST_ROLE:
            owned = recorded_by(appt.guest_id, identity_id)
        elif r == EMPLOYEE_ROLE:
            owned = bool(caller_id(identity_id)) and appt.host_id == identity_id
        else:
            owned = False    # unknown role → deny (fail-safe, mirrors list's narrowest view)
        if not owned:
            raise SchedulerError(
                f"appointment {appt.appointment_id} is not yours to modify")

    def update_status(self, appointment_id: str, new_status: str, *,
                      identity_id: Optional[str] = None, role: Optional[str] = None,
                      ) -> tuple[Appointment, bool]:
        """Move an appointment along its lifecycle. Returns ``(appt, changed)``.

        Ownership (parent parity; host-authorised) is enforced via ``_authorize``.

        The LIFECYCLE, not just the vocabulary. Splitting the MCP tool into `confirm_` /
        `complete_` narrowed which NAMES the model can reach; it did nothing about which
        TRANSITIONS are legal, and four of the illegal ones were measured on 2026-08-18:
        completing a FUTURE booking evaporated it and freed the slot with no way back;
        completing a CANCELED row resurrected it into the billable set; completing a
        self-occupation BLOCK re-opened the agenda and put the block in revenue; and reviving
        a canceled row whose slot had been retaken produced TWO confirmed appointments at the
        same time. A per-tool split cannot reach any of those — this is the layer that owns
        the lifecycle, so the rules live here.

        Guards, in order:
        - **no-op transition** is idempotent (``changed=False``), never an error — a judge-
          rejected retry that re-issues the same call must succeed (same rationale as book's
          idempotency), but the caller can now SAY "it was already CONFIRMED" so the model
          notices it acted on the wrong id instead of celebrating a change that never happened;
        - **COMPLETED is terminal**: nothing leaves it. ``cancel()`` already refused
          COMPLETED→CANCELED; ``update_status`` let COMPLETED→CONFIRMED "un-complete" a row;
        - **only a real, already-due appointment may COMPLETE**: not a block (a block is not a
          consultation and must never enter the revenue set — the expiry path says so in
          ``_sweep_expired``), not a canceled one (it did not happen), and not one in the future;
        - a **past appointment never goes (back) to PENDING/CONFIRMED** — confirming yesterday
          is meaningless; closing out the past (COMPLETED/CANCELED) stays allowed;
        - **reviving checks the slot HERE**, not in the store. Only the Postgres adapter raises
          ``SlotTakenError``; the in-memory store overwrites blindly, so relying on the store
          meant the shipped default double-booked."""
        _role_of(role)                         # who is asking, before the store is
        appt = self.store.get(appointment_id)
        if appt is None:
            raise SchedulerError(f"unknown appointment: {appointment_id}")
        self._authorize(appt, identity_id, role)
        status = new_status.upper()
        if status not in VALID_STATUS:
            raise SchedulerError(f"invalid status: {new_status}")
        if appt.status == status:
            return appt, False
        # COMPLETED→CONFIRMED é CORREÇÃO, e voltou a ser permitida (2026-08-19). Barrar isso
        # foi over-reach meu: o dano que eu queria fechar era CANCELED→COMPLETED (receita
        # fantasma), e de quebra eu tornei o COMPLETED irreversível — o que fez
        # `complete_appointment`, uma tool SEM `destructiveHint`, alcançar um estado sem volta.
        # Exatamente a forma que o split existia para fechar. Reversível, fica não-destrutiva.
        if appt.status == COMPLETED and status == CANCELED:
            raise SchedulerError(
                f"{appt.appointment_id} is COMPLETED — use cancel_appointment if it needs to "
                f"be undone, or confirm it back first.")
        try:
            appt_day: "Optional[date]" = date.fromisoformat(appt.date)
        except ValueError:
            appt_day = None     # unparseable → never terminalize/revive a bad row on a guess
        if status == COMPLETED:
            if appt.is_block:
                raise SchedulerError(
                    f"{appt.appointment_id} is a schedule BLOCK, not a consultation — it "
                    f"cannot be marked COMPLETED. Cancel it to free the time.")
            # …a não ser que quem cancelou tenha sido o SISTEMA. `_sweep_expired` manda um
            # PENDING vencido para CANCELED(reason='expired') sem ninguém decidir nada, então
            # uma consulta que ACONTECEU mas ninguém confirmou a tempo ficava presa: não podia
            # voltar a CONFIRMED (regra do passado) nem ir a COMPLETED (esta regra), e
            # `book` recusa data passada — as duas mensagens mandavam para caminhos fechados.
            if appt.status == CANCELED and (appt.cancel_reason or "").strip() != "expired":
                raise SchedulerError(
                    f"{appt.appointment_id} was CANCELED — it did not happen, so it cannot be "
                    f"marked COMPLETED. Book a new appointment instead.")
            if appt_day is not None and appt_day > self._today():
                raise SchedulerError(
                    f"{appt.appointment_id} is on {appt.date}, in the future — it cannot have "
                    f"happened yet. Cancel it if it will not, or wait until the day.")
        if status in ACTIVE_STATUS:
            # UNDOING A COMPLETION is exempt from the past rule, and the exemption is the whole
            # reason `complete_appointment` may honestly ship WITHOUT `destructiveHint`.
            #
            # Measured 2026-08-19: it could not. Only an already-due appointment may COMPLETE,
            # and a past one may not go back to CONFIRMED — so the two rules closed on each
            # other and COMPLETED was reversible on the appointment's own DAY and never again.
            # The real use is "ontem": the professional closes out yesterday's attendances. So
            # marking the wrong row as attended was permanent, through a non-destructive verb —
            # the exact bypass the confirm/complete split existed to close, left open on the
            # side I had just declared safe. (The #75 note that made COMPLETED reversible again
            # was right about the direction and wrong about the reach.)
            #
            # Narrow on purpose. It does NOT open PENDING, and it does not open CANCELED→
            # CONFIRMED: only the exact undo. What it restores is a state the system already
            # produces on its own — a CONFIRMED appointment whose day passed with nobody
            # completing it sits precisely there until `_sweep_expired` moves it. Confirming a
            # past appointment that was never completed stays meaningless, and stays refused.
            # …and only when the completion could have been a real attendance. A row that
            # reached COMPLETED *from* CANCELED still carries its `cancel_reason`, and that is
            # the provenance: measured 2026-08-19, a past PENDING nobody ever confirmed went
            # sweep → CANCELED('expired') → complete_appointment (the expired exemption) →
            # confirm_appointment (this one) → and the NEXT sweep made it COMPLETED, i.e.
            # BILLABLE REVENUE, in two calls the model can reach, with the stale
            # `cancel_reason='expired'` still on the row. The one-step CANCELED→CONFIRMED was
            # refused the whole time; the two exemptions composed into it behind that refusal.
            # The comment claiming narrowness was the only thing asserting it.
            undoing_a_completion = (appt.status == COMPLETED and status == CONFIRMED
                                    and not (appt.cancel_reason or "").strip())
            if (appt_day is not None and appt_day < self._today()
                    and not undoing_a_completion):
                raise SchedulerError(
                    f"{appt.appointment_id} was on {appt.date} (past); a past appointment "
                    f"cannot go to {status} — mark it COMPLETED or CANCELED instead")
            # só na REVIVÊNCIA: uma linha que já está ativa segura o próprio slot, então nada
            # pode tê-lo tomado. Sem esta condição, todo confirm_appointment comum pagava um
            # scan da agenda inteira do profissional.
            if appt.status not in ACTIVE_STATUS:
                self._refuse_if_slot_retaken(appt)
        reviving = appt.status not in ACTIVE_STATUS and status in ACTIVE_STATUS
        appt.status = status
        try:
            # A revival re-occupies the row's whole interval: written under the same guard/lock as a
            # new booking. Every other transition keeps the plain update (no scan on a routine
            # confirm — the reason the pre-check above runs only on a revival).
            if reviving:
                self._update_appt(appt)
            else:
                self.store.update(appt)
        except SlotTakenError:
            # Lost race behind the pre-check above (Postgres adapter only). Same domain wording.
            raise SchedulerError(
                f"{appt.appointment_id} cannot go to {status}: {appt.time} on {appt.date} "
                f"is now booked by someone else — rebook at a free slot instead") from None
        return appt, True

    def _refuse_if_slot_retaken(self, appt: Appointment) -> None:
        """Bringing a row back to the LIVE agenda must not double-book its old slot.

        Measured on the shipped in-memory store: cancel Zilda 09:00 → book Bia 09:00 → confirm
        Zilda's id → two CONFIRMED rows at 09:00. The service trusted ``store.update`` to raise,
        but only the Postgres adapter does; the default overwrites blindly. A rule the default
        store does not enforce is not a rule."""
        # By INTERVAL, not equal start: a 2-hour row revived at 10:00 must not land on a booking
        # someone made at 11:00 while it was cancelled.
        start = minutes_of(appt.time)
        end = start + (appt.duration_minutes or self._config.slot_duration_minutes)
        taken = next((iv for iv in self._taken_intervals(appt.host_id, appt.date,
                                                          exclude_id=appt.appointment_id)
                      if intervals_overlap(start, end, iv[0], iv[1])), None)
        if taken is not None:
            raise SchedulerError(
                f"{appt.appointment_id} cannot return to the agenda: {appt.time} on "
                f"{appt.date} is now booked by someone else — rebook at a free slot instead")

    def cancel(self, appointment_id: str, reason: str = "", *,
               identity_id: Optional[str] = None, role: Optional[str] = None,
               ) -> tuple[Appointment, bool]:
        """Cancel an active appointment. Returns ``(appt, changed)`` — mirrors ``update_status``.

        Ownership (parent parity; host-authorised) is enforced via ``_authorize``.

        Status guard — ``cancel`` was the one mutation missing it (its siblings ``reschedule``
        and ``update_status`` already guard status):
        - already CANCELED → idempotent no-op (``changed=False``), retry-safe like book /
          update_status, but the caller can now SAY "it was already canceled" so the model
          notices it acted on a stale id instead of narrating a fresh cancellation;
        - COMPLETED → ALLOWED, and the reason is recorded. See the note at the guard."""
        _role_of(role)                         # who is asking, before the store is
        appt = self.store.get(appointment_id)
        if appt is None:
            raise SchedulerError(f"unknown appointment: {appointment_id}")
        self._authorize(appt, identity_id, role)
        if appt.status == CANCELED:
            return appt, False
        # COMPLETED is cancellable, and that is a correction of my own three-step detour.
        #
        # It was refused as an integrity rule ("a finished appointment cannot be un-completed").
        # But the dominant way a row REACHES completed is nobody's decision: `_sweep_expired`
        # terminalizes every past CONFIRMED into COMPLETED on the next listing. So "a Isolde
        # não veio" always arrives against a completion the SYSTEM made, and the professional
        # met a wall. #79 answered by naming a two-step way around it (confirm back, then
        # cancel) — and #80 measured that the detour is a RACE: the same sweep re-completes the
        # row on any listing in between, which is what every turn boundary, judge retry and
        # correction loop produces. The refusal then told them to redo the step that had just
        # been undone. A loop.
        #
        # What actually protected anything here is elsewhere and still holds: `cancel` is
        # `destructiveHint=True`, so gate B holds the call and the host runs its confirmation
        # before it commits. Terminal-ness was a second lock on a door that already has one —
        # and COMPLETED stopped being terminal in #78 anyway, when the undo was restored.
        # Keeping only this edge shut is what manufactured the race.
        #
        # The reason is recorded, so a cancellation of something already marked attended is
        # legible afterwards rather than silent.
        appt.status = CANCELED
        appt.cancel_reason = reason
        self.store.update(appt)
        return appt, True

    def reschedule(self, appointment_id: str, new_date: str, new_time: str, *,
                   identity_id: Optional[str] = None, role: Optional[str] = None,
                   service_id: str = "") -> Appointment:
        """Move an existing appointment to a new date/time in ONE atomic step (keeps the id).

        Ownership (parent parity; host-authorised) is enforced via ``_authorize``.

        This is the dedicated "remarcar" path — far more reliable than asking a model to
        orchestrate cancel + rebook, and it never leaves the client double-booked. Domain
        rules mirror book: future date, valid+free slot (a conflict carries the free slots).
        Moving to the slot it already occupies is a no-op. The appointment keeps its status
        (the host may treat a reschedule as needing re-confirmation via its own flow).

        ``service_id`` is PRODUCT-guarded: a product id is refused before anything
        moves. The move keeps the appointment's OWN duration (the one it was booked with) —
        not the catalog's, which may have changed — and re-verifies the WHOLE interval fits and
        clears every other booking at the new time.
        """
        _role_of(role)                         # who is asking, before the store is
        self._guard_service_id(service_id)
        appt = self.store.get(appointment_id)
        if appt is None:
            raise SchedulerError(f"unknown appointment: {appointment_id}")
        self._authorize(appt, identity_id, role)
        if appt.status not in ACTIVE_STATUS:
            raise SchedulerError(
                f"appointment {appointment_id} is {appt.status}; only an active "
                f"appointment can be rescheduled")
        self._require_future(new_date)
        self._require_working_day(new_date)
        # The appointment's OWN duration drives the grid and the overlap: a service row re-slots on
        # the granularity grid where its whole interval fits; a fixed-slot row keeps the slot grid.
        slot = self._config.slot_duration_minutes
        duration = appt.duration_minutes or slot
        is_service_row = bool(appt.service_id)
        grid = (self._engine.fitting_starts(_iso_to_date(new_date), duration, [])
                if is_service_row else list(self._slots))
        taken = self._taken_intervals(appt.host_id, new_date, exclude_id=appointment_id)

        def _free() -> str:
            if is_service_row:
                fits = self._engine.fitting_starts(_iso_to_date(new_date), duration, taken)
            else:
                fits = [s for s in self._slots
                        if not any(intervals_overlap(minutes_of(s), minutes_of(s) + slot, t0, t1)
                                   for t0, t1 in taken)]
            return ", ".join(fits) if fits else "none that day"

        if new_time not in grid:
            if not is_service_row:
                raise SchedulerError(f"{new_time} is not a bookable slot")
            # The row's OWN duration does not fit there (lunch, end of day, off-grid): say where it
            # does, the same shape as the conflict below.
            raise SchedulerError(
                f"{new_time} is not a bookable start for this {duration}-min appointment. "
                f"Starts where it fits on {new_date}: {_free()}")
        if (new_date, new_time) == (appt.date, appt.time):
            return appt                                       # already there → no-op
        start, end = minutes_of(new_time), minutes_of(new_time) + duration

        if any(intervals_overlap(start, end, t0, t1) for t0, t1 in taken):
            raise SchedulerError(
                f"{new_time} on {new_date} is already booked. Free slots on {new_date}: {_free()}")
        appt.date = new_date
        appt.time = new_time
        try:
            self._update_appt(appt)
        except SlotTakenError:
            # Lost the race with a concurrent booking of the target slot — same answer the
            # pre-check above gives, so the model can offer alternatives instead of retrying.
            raise SchedulerError(
                f"{new_time} on {new_date} is already booked. "
                f"Free slots on {new_date}: {_free()}") from None
        return appt

    def block_schedule(self, host_id: str, date: str, *, start_time: str = "",
                       end_time: str = "", description: str = "") -> list[Appointment]:
        """Make a host unavailable for a slot, a time range, or the whole day.

        Mirrors the parent's ``block_schedule``: a block is a host self-occupation,
        stored as a CONFIRMED appointment **with no client** (``is_block``) so it removes
        the slot from availability exactly like a real booking. With no ``start_time`` the
        **entire working day** is blocked; with ``start_time`` alone a single slot; with
        both, every slot in ``[start_time, end_time)``. Refuses if a real client booking
        already sits in the range (never silently bury a patient). Idempotent: an
        already-blocked slot is skipped, not duplicated.

        **Role-blind:** *who* may block (the parent's GUEST-can't / EMPLOYEE-own-only rule)
        is the host's call — the host scopes ``host_id`` per identity and gates tool
        visibility; the vertical only enforces the domain rules (future date, no conflict).
        """
        if self.store.get_host(host_id) is None:
            raise SchedulerError(f"unknown host: {host_id}")
        self._require_not_past(date)
        slot = self._config.slot_duration_minutes
        targets = self._slots_in_range(start_time, end_time)
        active = [a for a in self.store.list(host_id=host_id)
                  if a.date == date and a.status in ACTIVE_STATUS]
        # A CLIENT booking blocks a slot it OVERLAPS, not only one that starts on it: a
        # 2-hour booking at 10:00 refuses a block at 11:00. Blocks already placed are skipped by
        # exact start (idempotent). Client intervals use the slot fallback for a legacy 0-duration.
        client_intervals = [(minutes_of(a.time), minutes_of(a.time) + (a.duration_minutes or slot))
                            for a in active if not a.is_block]
        blocked_starts = {a.time for a in active if a.is_block}
        conflicts = sorted(
            t for t in targets
            if any(intervals_overlap(minutes_of(t), minutes_of(t) + slot, c0, c1)
                   for c0, c1 in client_intervals))
        if conflicts:
            raise SchedulerError(
                f"cannot block {date}: client appointments exist at {', '.join(conflicts)}")
        note = description.strip() or "Bloqueado"
        created: list[Appointment] = []
        for t in targets:
            if t in blocked_starts:    # already blocked → idempotent skip
                continue
            appt = Appointment(
                appointment_id=uuid.uuid4().hex[:8], host_id=host_id, date=date,
                time=t, with_name="", status=CONFIRMED, notes=note)
            try:
                self._add_appt(appt)
            except SlotTakenError:
                # A client booked this slot between the conflict scan above and now. Blocking
                # is best-effort per slot: keep the ones already made, report the contested
                # one — the same shape as the pre-scan's refusal.
                raise SchedulerError(
                    f"cannot block {date}: {t} was just booked by a client "
                    f"({len(created)} earlier slot(s) blocked)") from None
            created.append(appt)
        return created

    def _slots_in_range(self, start_time: str, end_time: str) -> list[str]:
        if not start_time:
            return list(self._slots)                       # whole working day
        if not end_time:
            if start_time not in self._slots:
                raise SchedulerError(f"{start_time} is not a bookable slot")
            return [start_time]                            # single slot
        targets = [s for s in self._slots if start_time <= s < end_time]
        if not targets:
            raise SchedulerError(f"no bookable slots between {start_time} and {end_time}")
        return targets

    # ── date resolution ────────────────────────────────────────────────
    def resolve_date(self, expression: str) -> str:
        """Deterministically resolve a relative/named date phrase to an ISO date.

        Handles "hoje/today/hoy", "amanhã/tomorrow/mañana", "depois de amanhã/pasado mañana",
        weekday names (PT + EN + ES, with or without "próxima"/"que vem") → the NEXT occurrence of
        that weekday strictly after today (if today is that weekday, +7), AND explicit
        calendar dates — ISO (2026-07-09), numeric DAY-FIRST pt-BR (09/07, 9-7-26),
        or a named month ("9 de julho", "15 de abr", "15 de enero"). A bare day/month with no
        year rolls to the year that puts it today-or-later. This exists because LLM date
        arithmetic is unreliable; the model calls this instead of guessing. Raises
        ``SchedulerError`` when no date can be parsed, when two are read and when one of them
        cannot be told (the caller then asks the user).

        Also handles COUNTED relatives — "daqui a 3 dias", "em duas semanas", "in 10 days".
        The host's tool description advertised that family verbatim while the parser had no
        branch for it, so the model dutifully passed "daqui a X dias" and got an error:
        measured on `secretary_bench` 2026-08-04, `resolve_date` failed 50-86% of its calls.

        A vague RANGE — "semana que vem", "essa semana", "no fim de semana", "mes que vem" —
        still raises, ON PURPOSE. Those name a span, not a day, and picking one (the Monday,
        say) would let the agent silently book a day the user never chose. An error makes it
        ask, which is the correct behaviour; the fix for those was to stop advertising them.
        """
        e = _fold(expression)
        today = self._today()
        # «hoje não dá, marca 15 de abril» names two days, and «sexta santa» or «todas as segundas» none for certain.
        # Neither is the first day word that is found in it.
        days = _days_named(e, today)
        if days is None or len(days) > 1 or not days and (
                _MENTION_REL_RE.search(e) or _SEVERAL_WEEKDAYS_RE.search(e)
                or any(not m["coll"] for m in _MENTION_WEEKDAY_RE.finditer(e))):
            raise SchedulerError(resolve_date_error(expression))
        if "depois de amanha" in e or "day after tomorrow" in e:
            return (today + timedelta(days=2)).isoformat()
        if "amanha" in e or "tomorrow" in e:
            return (today + timedelta(days=1)).isoformat()
        if "hoje" in e or "today" in e:
            return today.isoformat()
        # Before the weekday scan: "daqui a duas semanas" carries no weekday word, but a future
        # phrasing might, and the count is the more specific reading.
        rel = _parse_numeric_relative(e, today)
        if rel is not None:
            return rel.isoformat()
        for word, wd in _WEEKDAYS.items():
            if word in e:           # «segunda, 16 de março» is the 16th; «sextafeira» no whole word names
                return (days[0] if days else _next_weekday(wd, today)).isoformat()
        # Explicit calendar date (ISO / numeric dd/mm / named month) — deterministic,
        # so the model never has to interpret "09/07" itself (which made it flail).
        cal = _parse_calendar_date(e, today)
        if cal is not None:
            return cal.isoformat()
        # The words only Spanish has, whole, and only when the text names no other date.
        if days and (_spanish_relative_days(e, today) or any(
                not (m["over"] or m["past"]) for m in _SPANISH_WEEKDAY_RE.finditer(e))):
            return days[0].isoformat()
        # The message is read by a MODEL, not a developer, and it is the SAME message the
        # host's builtin returns — one text, defined once (`resolve_date_error`). It used to
        # be written out here as well, and the two copies had already drifted: this one said
        # "from:" and "Resolvable:", the host's said "from" and "Resolvable forms:", and the
        # host's omitted 'depois de amanhã' from a list the parser has always accepted.
        raise SchedulerError(resolve_date_error(expression))

    # ── domain rules ───────────────────────────────────────────────────
    def _require_future(self, iso_date: str) -> None:
        """Enforce the parent's policy: never book today or a past date."""
        try:
            d = date.fromisoformat(iso_date)
        except ValueError as exc:
            raise SchedulerError(f"invalid date: {iso_date} (use YYYY-MM-DD)") from exc
        if d <= self._today():
            raise SchedulerError(
                f"{iso_date} is today or in the past; scheduling starts from tomorrow")

    def _mine(self, *, guest_id: str, with_name: str) -> list[Appointment]:
        """A client's own appointments, keyed by the STABLE ``guest_id`` when present (parent
        parity — active/cooldown checks follow the identity, not a display name), else by name."""
        if guest_id.strip():
            return self.store.list(guest_id=guest_id.strip())
        client = with_name.strip()
        return self.store.list(with_name=client) if client else []

    def _enforce_policies(self, host_id: str, iso_date: str, time: str, with_name: str,
                          *, guest_id: str = "") -> None:
        """Opt-in business guards (ported from the parent; all OFF by default so behaviour
        is unchanged unless a tenant configures them):

        - **booking window** (`booking_window_days`) — reject a date too far ahead
          (the parent's DATE_TOO_FAR; guards against an LLM weekday miscalc / abuse).
        - **single active** (`max_active_per_client`) — a client may not hold more active
          appointments than allowed (the parent's ACTIVE_APPOINTMENT_EXISTS); this is what
          stops the "same client booked at 9h AND 11h" inconsistency at the root.
        - **cooldown** (`cooldown_days`) — wait N days after the last COMPLETED appointment
          before booking again (the parent's COOLDOWN_ACTIVE).
        """
        cfg = self._config
        client = with_name.strip()
        # booking window — how far ahead a booking is allowed
        if cfg.booking_window_days > 0:
            d = date.fromisoformat(iso_date)
            max_date = self._today() + timedelta(days=cfg.booking_window_days)
            if d > max_date:
                raise SchedulerError(
                    f"{iso_date} is beyond the booking window of {cfg.booking_window_days} "
                    f"days (latest bookable date: {max_date.isoformat()})")
        if not client and not guest_id.strip():   # a block / nameless hold skips client policies
            return
        mine = [a for a in self._mine(guest_id=guest_id, with_name=with_name)
                if a.status in ACTIVE_STATUS]
        # single-active — re-booking the SAME slot is idempotent (handled later), not a 2nd
        if cfg.max_active_per_client is not None:
            already_here = any(a.host_id == host_id and a.date == iso_date and a.time == time
                               for a in mine)
            if not already_here and len(mine) >= cfg.max_active_per_client:
                ex = mine[0]
                raise SchedulerError(
                    f"{client} already has an active appointment on {ex.date} at {ex.time} "
                    f"(id {ex.appointment_id}); cancel or reschedule it before booking another")
        # cooldown — N days after the last COMPLETED appointment
        if cfg.cooldown_days > 0:
            completed = [date.fromisoformat(a.date)
                         for a in self._mine(guest_id=guest_id, with_name=with_name)
                         if a.status == COMPLETED]
            if completed:
                eligible = max(completed) + timedelta(days=cfg.cooldown_days)
                remaining = (eligible - self._today()).days
                if remaining > 0:
                    raise SchedulerError(
                        f"{client} must wait {remaining} more day(s) after the last "
                        f"appointment before booking again")

    def _require_working_day(self, iso_date: str) -> None:
        """Reject a holiday or a non-working weekday (per the tenant's config + location).
        Called after the date is already validated as a future ISO date. The error names
        the next working day so the caller can OFFER it instead of dead-ending (never
        silently book a different day than the user asked)."""
        d = date.fromisoformat(iso_date)
        working, reason = self._engine.is_working_day(d)
        if not working:
            nwd = self._engine.next_working_day(d)
            hint = f" — o próximo dia útil é {nwd.isoformat()}" if nwd else ""
            raise SchedulerError(f"{iso_date}: {reason}{hint}")

    def _require_not_past(self, iso_date: str) -> None:
        """Blocking is allowed from today on (a host can mark *today* as unavailable),
        only a strictly past date is refused — mirrors the parent's ``block_schedule``."""
        try:
            d = date.fromisoformat(iso_date)
        except ValueError as exc:
            raise SchedulerError(f"invalid date: {iso_date} (use YYYY-MM-DD)") from exc
        if d < self._today():
            raise SchedulerError(f"{iso_date} is in the past; cannot block past dates")
