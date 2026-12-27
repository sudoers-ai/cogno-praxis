"""Pure bookkeeping rules — validation, defaults, aggregation. No I/O, no side effects.

Ported (behaviour) from the parent ``cogno/mcp/modules/bookkeeper``. Everything here reads
inputs + existing transactions and produces values/errors; persistence lives in the store and
orchestration in the service (mirrors ``scheduler/engine.py``).
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Iterable, Optional

from cogno_praxis.money import value_of
from cogno_praxis.textfold import fold as _fold

# Transaction kinds.
INCOME = "income"
OUTCOME = "outcome"
#: A double-entry LEG (``ledger.py``) — one signed movement of one account, never a cash-book
#: income/outcome. The cash-book reads (summary, search, removal) deliberately ignore it; see
#: ``store.py`` and ``docs/BOOKKEEPER.md`` (the three walls).
LEG = "leg"

#: The default unit of every cash-book row. A column DEFAULT, so a row written before the unit
#: column existed reads as this one with no rewrite. The cash-book reads filter on it.
UNIT_DEFAULT = "BRL"


# ── One argument, one number ──────────────────────────────────────────────────────────
# :func:`parse_amount` used to keep every digit in the string and DROP everything else, so an
# argument naming two numbers silently produced a THIRD that nobody said. Measured offline
# against this function on the base commit:
#
#     "150 ou 200"       -> 150200.00        "entre 300 e 400"  -> 300400.00
#     "R$ 100 a R$ 200"  -> 100200.00        "12/05 R$ 300"     -> 1205300.00
#
# The last one is a DATE glued onto an amount. None of these is a rounding error: the figure
# recorded is one the user never uttered, and it is recorded silently, at full confidence.
#
# The asymmetry is the whole reason this REFUSES instead of choosing one: a lançamento that
# never happened is VISIBLE in the books — the owner sees a gap and asks — while a lançamento
# of the wrong amount is not. So an argument that does not read as ONE number is refused.
#
# And the refusal says what to DO, not only which forms exist. Naming only the forms gets the
# same wrong input reworded (the ``resolve_date`` lesson, already written into ``math``'s own
# error in ``server.py``); what the model must do here is ASK, because the missing fact is the
# user's and nobody else has it.
_NUMBER_RUN = re.compile(r"\d(?:[\d.,]*\d)?")
#: A figure that is a part of the amount, and would be recorded alone: a word multiplies it («2 mil», «1,5k»,
#: «1 bilhão», «2 dúzias», «3 vezes»), is joined to it («500 e vinte»), or makes it something else («50 centavos»,
#: «10%», «metade de 150»).
_A_PART = re.compile(
    r"\d\s*(?:kk?|mm?|mil|mi|bi|tri|(?:mi|bi|tri)lh(?:ao|oes)|(?:mi|bi|tri)llon(?:es)?|(?:mi|bi|tri)llions?"
    r"|milhar(?:es)?|milhas?|millar(?:es)?|cent[oa]s|cientos|centenas?|centenar(?:es)?|dezenas?|decenas?|duzias?"
    r"|docenas?|dozens?|[bm]n|g|hundreds?|thousands?|grand|paus?|barao|baroes|lucas?|palos?|oncas?|galos?"
    r"|x|vezes|veces|times|percent)\b|\d\s*%"
    r"|(?<![\d.,])\d+\s*(?:(?:centavos?|centimos?|ctvs?|cents?)\b|¢)"
    r"|[a-z]\s+(?:e|y|and)\s+\d|\d\s+(?:e|y|and)\s+[a-z]|\b(?:e|y|and)\s+(?:mei[oa]|medi[oa]|(?:a\s+)?half)\b"
    r"|\b(?:metade|mitad|half|dobro|doble|double|triplo|triple)\b")
#: What a number in words is worth, in Portuguese, Spanish and English. «bilhão» and «billón» are not here: they are not
#: the same number.
_WORTH = {word: worth for worth, words in (
    (1, "um uma un uno una one"), (2, "dois duas dos two"), (3, "tres three"), (4, "quatro cuatro four"),
    (5, "cinco five"), (6, "seis six"), (7, "sete siete seven"), (8, "oito ocho eight"), (9, "nove nueve nine"),
    (10, "dez diez ten"), (11, "onze once eleven"), (12, "doze doce twelve"), (13, "treze trece thirteen"),
    (14, "catorze quatorze catorce fourteen"), (15, "quinze quince fifteen"),
    (16, "dezesseis dezasseis dieciseis sixteen"), (17, "dezessete dezassete diecisiete seventeen"),
    (18, "dezoito dieciocho eighteen"),
    (19, "dezenove dezanove diecinueve nineteen"), (20, "vinte veinte twenty"), (21, "veintiun veintiuno"),
    (22, "veintidos"), (23, "veintitres"), (24, "veinticuatro"), (25, "veinticinco"), (26, "veintiseis"),
    (27, "veintisiete"), (28, "veintiocho"), (29, "veintinueve"), (30, "trinta treinta thirty"),
    (40, "quarenta cuarenta forty"), (50, "cinquenta cincuenta fifty"), (60, "sessenta sesenta sixty"),
    (70, "setenta seventy"), (80, "oitenta ochenta eighty"), (90, "noventa ninety"),
    (100, "cem cento cien ciento hundred"), (200, "duzentos duzentas doscientos doscientas"),
    (300, "trezentos trezentas trescientos trescientas"),
    (400, "quatrocentos quatrocentas cuatrocientos cuatrocientas"),
    (500, "quinhentos quinhentas quinientos quinientas"), (600, "seiscentos seiscentas seiscientos seiscientas"),
    (700, "setecentos setecentas setecientos setecientas"), (800, "oitocentos oitocentas ochocientos ochocientas"),
    (900, "novecentos novecentas novecientos novecientas"), (1000, "mil thousand"),
    (1000000, "milhao milhoes millon millones million")) for word in words.split()}
#: A number in words is one more part of the amount, or another amount, wherever it stands: «mil e 500», «mil + 50»,
#: «two hundred 5», «150 ou vinte». Not here: «um», «one», «dos», «doce» and «once», which are other words as well.
_NUMBER_WORDS = (_WORTH.keys() - set("um uma un uno una one dos doce once".split())
                 | set("bilhao bilhoes trilhao trilhoes billon billones billion trillion".split()))
#: The amount said again, as a contract does: «R$ 2.000,00 (dois mil reais)».
_SAID_AGAIN = re.compile(r"\([^()\d]*\)")
#: What may stand between an amount in words and the same one in digits: «dois mil reais (2.000,00)». With any other word
#: there they are two numbers: «dez parcelas de 10», «vinte pessoas a 20 reais».
_SAME_AMOUNT = re.compile(r"(?:[\s():=,.;$€]|\b(?:r|us|reais|real|pesos?|euros?|dolar(?:es)?|dollars?|brl|usd|eur)\b)*")
#: «1,250», «0.500»: no amount has three decimals, and these group no thousands in Portuguese (see below).
_THREE_DECIMALS = re.compile(r"\d{1,3},\d{3}|0\d{0,2}\.\d{3}")


def _in_words(text: str) -> "Optional[tuple[int, int, int]]":
    """The one number that a folded text says in words, after the two ends of its place, or ``None`` when it says none,
    several or one that is not read."""
    numbers: "list[list[re.Match[str]]]" = [[]]
    for m in re.finditer("[a-z]+", text):
        if m[0] in _WORTH or m[0] in _NUMBER_WORDS:
            numbers[-1].append(m)
        elif m[0] not in ("e", "y", "and"):
            numbers.append([])
    said = [number for number in numbers if any(m[0] in _NUMBER_WORDS for m in number)]     # «um» alone is an article
    if len(said) != 1 or any(m[0] not in _WORTH for m in said[0]):
        return None
    total = part = 0
    for m in said[0]:
        worth = _WORTH[m[0]]
        if worth >= 1000:
            total, part = total + (part or 1) * worth, 0
        else:
            part = (part or 1) * worth if m[0] == "hundred" else part + worth
    return said[0][0].start(), said[0][-1].end(), total + part


def _reads_whole(text: str, figure: str) -> bool:
    """Whether ``figure``, the one written in digits, is all of the amount that ``text`` names."""
    said = _SAID_AGAIN.sub(" ", _fold(text))
    if _A_PART.search(said) or _THREE_DECIMALS.fullmatch(figure):
        return False
    if not _NUMBER_WORDS.intersection(re.findall("[a-z]+", said)):
        return True
    # The same amount twice, side by side, is one: «dois mil reais (2.000,00)».
    in_words, at = _in_words(said), said.find(_fold(figure))
    if in_words is None or in_words[2] != value_of(figure, lone_comma="decimal"):
        return False
    start, end, _ = in_words
    return bool(end <= at and _SAME_AMOUNT.fullmatch(said, end, at)
                or start > at and _SAME_AMOUNT.fullmatch(said, at + len(figure), start))


#: Tail of every refusal on the recording path — the model's next move is a QUESTION.
_ASK_DONT_GUESS = (
    " Nothing was recorded. ASK the user for the exact amount as a single number and call "
    "this tool again with what they answer — never guess, average, round, or pick one of "
    "several numbers.")

# ── pt-BR grouping: "1.250" is one thousand two hundred and fifty ─────────────────────
# `cogno_praxis.money.value_of` reads the separators, and dots in groups of three are thousands
# there: read as a decimal point, that dot understated an amount by a factor of 1000, silently, in a
# ledger.
#
# Deliberately NOT the comma twin (``"1,250"``): a comma is the pt-BR DECIMAL separator, and that
# form is genuinely ambiguous. It is not guessed either way: an amount written so is refused.


class BookkeeperError(ValueError):
    """A domain-rule violation (invalid amount, bad date, …). The service re-raises it and the
    server maps it to a recoverable tool error (fed back so the model self-corrects)."""


def parse_amount(raw: object) -> float:
    """Coerce a user/LLM-supplied amount to a positive float, or raise.

    Accepts ``150``, ``150.0``, ``"150"``, ``"R$ 1.500,50"`` (pt-BR) and ``"1,500.50"`` (en),
    and reads ``"R$ 1.250"`` as 1250.00 rather than 1.25 (:func:`cogno_praxis.money.value_of`).

    An argument that names no number, or more than one, is REFUSED with a reason that tells
    the model to ASK the user — never to guess or approximate. See :data:`_NUMBER_RUN`.
    """
    if isinstance(raw, bool):
        raise BookkeeperError(f"no amount in {raw!r}." + _ASK_DONT_GUESS)
    if isinstance(raw, (int, float)):
        try:
            amount = float(raw)
        except OverflowError:                       # an int with more digits than a float holds
            amount = math.inf
    else:
        text = str(raw).strip()
        negative = re.search(r"[-\u2212\u2013]|\b(?:menos|minus)\b", _fold(text)) is not None
        # ONE argument, ONE number — see _NUMBER_RUN. Currency symbols, spaces and words
        # around the figure are still dropped; a SECOND figure is not, because dropping the
        # gap between two numbers is what glued them into a third.
        runs = _NUMBER_RUN.findall(text)
        if not runs:
            raise BookkeeperError(f"no amount in {raw!r}." + _ASK_DONT_GUESS)
        if len(runs) > 1:
            raise BookkeeperError(
                f"{raw!r} names {len(runs)} numbers ({', '.join(runs)}), so there is no single "
                "amount to record." + _ASK_DONT_GUESS)
        value = value_of(runs[0], lone_comma="decimal") if _reads_whole(text, runs[0]) else None
        if value is None:
            raise BookkeeperError(f"invalid amount: {raw!r}." + _ASK_DONT_GUESS)
        amount = -float(value) if negative else float(value)
    if not math.isfinite(amount):
        raise BookkeeperError(f"invalid amount: {amount}." + _ASK_DONT_GUESS)
    if amount <= 0:
        raise BookkeeperError(f"amount must be positive, got {amount}." + _ASK_DONT_GUESS)
    return round(amount, 2)


def resolve_date(raw: object, today: date) -> str:
    """Return an ISO ``YYYY-MM-DD`` date. Empty/None → ``today``; an ISO string is validated.

    Relative phrases ("ontem", "hoje") are NOT resolved here — the host injects ``[TODAY]`` and
    the model passes an explicit date; anything unparseable falls back to today (never invents)."""
    if raw is None or str(raw).strip() == "":
        return today.isoformat()
    try:
        return date.fromisoformat(str(raw).strip()).isoformat()
    except ValueError:
        return today.isoformat()


def normalize_name(name: str) -> str:
    """Trim + collapse whitespace for a client/description (display value, not a key)."""
    return " ".join((name or "").split())


#: The refusal a search term with nothing to search for gets — worded for the model to relay.
NOT_SEARCHABLE = "termo de pesquisa sem letras ou números"


def require_searchable(query: str) -> None:
    """Refuse a term that is not blank but holds no letter and no digit («€», «!!!», «–»).

    Such a term used to fold to ``""`` under the ASCII-deleting fold, and an empty term matches
    EVERY entry: a search for the euro sign returned the whole ledger, and a removal by it would
    have proposed whichever entry was most recent. Answering "nothing found" instead would be the
    other silent failure — a statement about the contact's books that was never checked. So it is
    a refusal that says why. A BLANK term is not this case: it is the explicit "list everything",
    and it keeps that meaning.
    """
    if (query or "").strip() and not any(ch.isalnum() for ch in _fold(query)):
        raise BookkeeperError(
            f"{NOT_SEARCHABLE}: {query!r}. Nothing was searched — ask the user for a word from "
            "the entry's description, a client name, or an amount.")


def matches_query(text: str, query: str) -> bool:
    """True if ``query`` (accent/case-insensitive) is a substring of ``text``. Empty query → all."""
    q = _fold(query).strip()
    return not q or q in _fold(text)


def amount_in_query(query: str) -> "Optional[float]":
    """The money figure a query names, or ``None`` when it names none.

    Reuses :func:`parse_amount`, which is the point: the four ways a contact and a tool spell
    the same figure — ``45``, ``45.00``, ``45,00``, ``R$ 45,00`` — converge on one float there,
    and a second reader would be a second set of separator rules to keep in step.

    It never raises: a query that is not a figure (``"material"``) is simply not an amount
    query, and a query naming SEVERAL figures (``"45.00 2026-09-06"``) is refused by
    ``parse_amount`` for the reason written at :data:`_NUMBER_RUN` and is not one either.
    """
    try:
        return parse_amount(query)
    except BookkeeperError:
        return None


def matches_entry(description: str, client_name: str, amount: float, query: str) -> bool:
    """Does this entry answer ``query`` — by its words, or by its VALUE?

    ``matches_query`` alone reads the description and the client name, and the AMOUNT is not
    in that haystack at all. So a contact who says "remove a de 45,00" — the most natural way
    to name an entry, and the one measured live — searched for a number in a text field that
    never contained one, and was told no such entry exists. Over a row that was right there.
    That answer is not "I failed"; to the contact it is a false statement about their own
    books, which is worse than an error.

    **The tolerance is on the NUMERIC side and only there.** The value axis compares two
    floats for EXACT equality to the cent, so ``45`` finds the 45.00 entry and can never find
    the 450.00 one. Widening the TEXT side instead — a prefix, a fuzzy distance — is what
    would let a removal select a neighbouring row, silently, and this function deliberately
    does not do it. When more than one entry matches, the caller proposes and asks (see
    ``BookkeeperService.remove_by_search``); it never picks.
    """
    if matches_query(f"{description} {client_name}", query):
        return True
    wanted = amount_in_query(query)
    return wanted is not None and round(float(amount), 2) == wanted


def summarize(amounts_income: Iterable[float], amounts_outcome: Iterable[float]) -> dict:
    """Totals + net for a set of income/outcome amounts (rounded to cents)."""
    total_in = round(sum(amounts_income), 2)
    total_out = round(sum(amounts_outcome), 2)
    return {"total_income": total_in, "total_outcome": total_out,
            "net": round(total_in - total_out, 2)}
