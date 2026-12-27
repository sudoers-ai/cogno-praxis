"""An invalid amount ASKS the user — it never invents one, and never gives up silently.

The defect, measured against ``parse_amount`` on the base commit: the cleaner kept every digit
in the string and dropped everything else, so an argument naming two numbers was CONCATENATED
into a third. ``"150 ou 200"`` recorded 150200.00; ``"12/05 R$ 300"`` recorded 1205300.00, a
date glued onto an amount.

Both halves of the correction are pinned here, and the second is the one that keeps the first
honest:

  * an argument the tool cannot read as ONE number is refused, and the refusal names the
    numbers it saw and tells the model to ASK;
  * a VALID argument still records on the FIRST call, with no question at all — a correction
    that made every write ask would have traded one defect for another.
"""

import pytest

from cogno_praxis.bookkeeper.engine import BookkeeperError, parse_amount
from cogno_praxis.bookkeeper.service import BookkeeperService

# Synthetic figures throughout — no tenant, contact or real value appears in this file.

# Each of these silently recorded a number the user never said. The comment is what the base
# commit produced, so a regression is legible without re-deriving it.
INVENTED = [
    ("150 ou 200", "150200.00"),          # the user offered two, the ledger got a third
    ("R$ 100 a R$ 200", "100200.00"),     # a range
    ("entre 300 e 400", "300400.00"),     # a range in words
    ("12/05 R$ 300", "1205300.00"),       # a DATE glued onto the amount
    ("2 x 75,00", "275.00"),              # a quantity glued onto a unit price
]


@pytest.mark.parametrize("raw,used_to_record", INVENTED)
def test_several_numbers_are_refused_instead_of_concatenated(raw, used_to_record):
    with pytest.raises(BookkeeperError) as exc:
        parse_amount(raw)
    msg = str(exc.value)
    # It refuses, and it says WHY in terms of what it saw...
    assert "no single amount to record" in msg
    # ...naming the candidates rather than making the model guess which it disliked.
    assert "names" in msg
    # ...and it never returns the concatenation that used to reach the books.
    assert used_to_record not in msg.replace(",", "")


@pytest.mark.parametrize("raw", ["150 ou 200", "abc", "R$ ", "", "-50", "0", "1.2.3",
                                 "\u221250", "\u201350", "menos 50", "minus 50",
                                 "2 mil", "R$ 1,5 mil", "1k", "3 milhões"])
def test_every_refusal_tells_the_model_to_ask(raw):
    """The reason must say what to DO. An error naming only the accepted FORMS gets the same
    wrong input reworded — the ``resolve_date`` lesson, already written into ``math``'s error.
    """
    with pytest.raises(BookkeeperError) as exc:
        parse_amount(raw)
    msg = str(exc.value)
    assert "Nothing was recorded." in msg
    assert "ASK the user" in msg
    assert "never guess, average, round, or pick one of several numbers" in msg


def test_the_refusal_forbids_approximating_by_name():
    """Not merely 'invalid': the four ways a model reaches for a plausible number are named.

    A reply that approximates is the failure this refusal exists to prevent, and a rule that
    only says "invalid" leaves approximating as an unexamined option.
    """
    with pytest.raises(BookkeeperError) as exc:
        parse_amount("uns 150 ou 200")
    for forbidden in ("guess", "average", "round", "pick one"):
        assert forbidden in str(exc.value)


# ── a word that multiplies the figure ─────────────────────────────────────────────────
@pytest.mark.parametrize("raw", [
    "2 mil", "2mil", "R$ 2 MIL", "2 mil reais", "2,5 mil", "2 mil e 500", "2 mil e quinhentos",
    "dois mil", "dois mil e quinhentos", "1 milhão", "1 milhão e meio", "2,5 milhões", "1 mi",
    "1,5k", "10 K", "1 millón", "3 millones", "5 thousand", "2 million",
    "mil e 500", "dois mil e 500", "R$ mil e 500 reais", "mil 500", "mil y 500", "cento e 50",
    "500 e cinquenta", "1 bilhão", "2 bi", "1 trilhão", "2kk", "2M", "2 MM",
    "3 milhares", "2 centenas", "5 hundred", "2 grand",
    "um milhão 900", "un millón 200", "one million 500", "um bilhão 500",
])
def test_an_amount_with_a_multiple_is_never_recorded_as_its_figure(raw):
    """«2 mil» was R$ 2,00 in the books. This reader does not multiply: it refuses, and asks."""
    svc = BookkeeperService()
    for add in (svc.add_income, svc.add_outcome):
        with pytest.raises(BookkeeperError, match="ASK the user"):
            add("material", raw, "identity-synthetic-1")
    summary = svc.get_summary("identity-synthetic-1", "")
    assert (summary["income_count"], summary["outcome_count"]) == (0, 0)


@pytest.mark.parametrize("raw", [
    "(2 mil)", "mil + 50", "mil, 50", "mil R$ 50", "duzentos 50", "two hundred 5", "um e 50", "150 ou vinte", "150 com vinte",
    "150 reais e vinte centavos", "150 reais e meio", "R$ 150 (cento) e vinte",
    "50 centavos", "50¢", "50 cents", "10%", "10 por cento", "2 dúzias", "3 vezes", "3x", "metade de 150",
    "150 em dobro", "2 pau", "5 lucas", "1 barão", "3 millares",
    "dois mil reais (200)", "três reais (2,00)", "dois ou três reais (2,00)", "um bilhão (1.000.000.000)",
    "dez parcelas de 10", "vinte pessoas a 20 reais", "três vezes 3", "ten tickets, 10 dollars", "paguei cem, devo 100",
    "1,250", "R$ 12,500", "0.500",                                          # no amount has three decimals
])
def test_a_figure_that_is_not_all_of_the_amount_is_never_recorded(raw):
    with pytest.raises(BookkeeperError, match="ASK the user"):
        BookkeeperService().add_outcome("material", raw, "identity-synthetic-1")


def test_a_search_by_a_multiple_does_not_find_its_figure():
    """«2 mil» found the entry of R$ 2,00, and proposed to remove it."""
    svc = BookkeeperService()
    svc.add_outcome("coffee", "2,00", "identity-synthetic-1")
    assert svc.search("2 mil", "identity-synthetic-1", "") == []
    assert svc.remove_by_search("2 mil", "identity-synthetic-1").proposal is None


# ── the negative twin — a valid argument is NOT asked about ───────────────────────────
VALID = [
    (150, 150.0), (150.5, 150.5), ("150", 150.0),
    ("R$ 1.500,50", 1500.50),          # pt-BR, both separators
    ("1,500.50", 1500.50),             # en, both separators
    ("89,90", 89.90),                  # comma decimal
    ("R$100,50", 100.50),              # no space after the symbol
    ("1.500,50 (aprox)", 1500.50),     # one figure, words around it
    ("R$ 2.000,00 (dois mil reais)", 2000.0),     # the same amount again, in words
    ("(dois mil reais) R$ 2.000,00", 2000.0),
    ("R$ 1.250.000,00 (um milhão, duzentos e cinquenta mil reais)", 1250000.0),
    ("dois reais (2,00)", 2.0), ("dois mil reais (2.000,00)", 2000.0), ("150 cento e cinquenta", 150.0),
    ("mil e quinhentos pesos: 1.500", 1500.0), ("two hundred fifty dollars, 250", 250.0),
    ("um milhão e duzentos mil (1.200.000)", 1200000.0), ("dois mil reais = R$ 2.000,00", 2000.0),
    ("45 kits", 45.0),                 # «k» and «mi» multiply only as whole words
    ("0,50 centavos", 0.5),            # its cents are written already
    ("150 dos convites", 150.0), ("20 do doce", 20.0),       # «dos» and «doce» are numbers in Spanish only
]


@pytest.mark.parametrize("raw,expected", VALID)
def test_a_valid_amount_still_parses_unchanged(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw,expected", VALID)
def test_a_valid_amount_records_on_the_first_call_with_no_question(raw, expected):
    """The twin that makes the correction a correction: it must not ask about a good value.

    Through the SERVICE, not just the parser — a refusal that moved up a layer would still
    have cost the contact a round trip.
    """
    svc = BookkeeperService()
    tx = svc.add_outcome("material", raw, "identity-synthetic-1")
    assert tx.amount == expected


def test_a_refused_amount_writes_nothing_to_the_store():
    """The refusal is raised BEFORE the store is touched — nothing half-written stays behind."""
    svc = BookkeeperService()
    with pytest.raises(BookkeeperError):
        svc.add_outcome("material", "150 ou 200", "identity-synthetic-1")
    assert svc.get_summary("identity-synthetic-1", "")["outcome_count"] == 0
