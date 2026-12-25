"""The name a public room may repeat, and the fixed sentence it is taken from.

Every name and every sentence here is invented.
"""

from __future__ import annotations

import time

import pytest

from cogno_praxis.league.names import MAX_PUBLIC_NAME, name_from_phrase, public_name


def phrase(name: str) -> str:
    return f"Sou {name} e entrei na Liga Exemplo como iniciante. Meu certificado: CERT-ABCDEF"


@pytest.mark.parametrize("name,expected", [
    ("Ana Silva", "Ana Silva"),
    ("  Estrela da Manhã  ", "Estrela da Manhã"),
    ("J. Silva", "J. Silva"),
    ("Ana-Maria D'Ávila", "Ana-Maria D'Ávila"),
    ("aNA sILVA", "aNA sILVA"),                      # the case is kept as written
    ("Анна", "Анна"),                                # any script
    ("\uff21na", "Ana"),                             # a fullwidth letter folds under NFKC
    ("a" * MAX_PUBLIC_NAME, "a" * MAX_PUBLIC_NAME),
    ("a" * (MAX_PUBLIC_NAME + 1), ""),
    ("", ""),
    ("   ", ""),
    ("call me @someone", ""),
    ("call me \uff20someone", ""),                   # a fullwidth at sign folds to "@"
    ("visit t.me/room", ""),
    ("example.test", ""),
    ("Ana 2", ""),
    ("Ana_Silva", ""),
    ("Ana  Silva", ""),                              # two spaces are not a single joiner
    ("Ana\nSilva", ""),
    ("Ana \U0001f33b", ""),
    ("Zero\u200bWidth", ""),                         # an invisible space
    ("Ana\u202eSilva", ""),                          # a right-to-left override
    (None, ""),
    (42, ""),
    (b"Ana", ""),
    (["Ana"], ""),
])
def test_public_name_keeps_only_a_plain_run_of_letters(name, expected):
    assert public_name(name) == expected


def test_the_ceiling_is_measured_after_the_normalisation():
    # one ligature code point becomes three letters, so 14 of them are 42 characters
    assert public_name("\ufb03" * 13) == "ffi" * 13
    assert public_name("\ufb03" * 14) == ""


@pytest.mark.parametrize("text,expected", [
    (phrase("Estrela da Manhã"), "Estrela da Manhã"),
    (phrase("  trimmed  "), "trimmed"),
    ("sou ana E ENTREI NA LIGA agora", "ana"),       # any case, any tail
    ("Oi! Sou Ana\nSilva  e  entrei\nna liga", "Ana Silva"),
    ("Sou nova, sou Ana e entrei na liga", ""),      # read from the first "Sou", not the last
    ("Pessoa e entrei na liga", ""),
    ("Sou Ana Silva e entrei na ligação", ""),       # "liga" has to be the whole word
    ("Sou Ana e entrei na liga e entrei na liga", "Ana"),  # the name ends at the first tail
    ("Sou e entrei na liga", ""),
    ("Estrela da Manhã", ""),                        # a bare name is not the sentence
    ("just some unrelated sentence", ""),
    (phrase("a" * MAX_PUBLIC_NAME), "a" * MAX_PUBLIC_NAME),
    (phrase("a" * (MAX_PUBLIC_NAME + 1)), ""),
    (phrase("call me @someone"), ""),
    (phrase("visit https://example.test"), ""),
    (phrase("join t.me/room"), ""),
    ("", ""),
    (None, ""),
    (42, ""),
])
def test_name_from_phrase_reads_only_the_fixed_sentence(text, expected):
    assert name_from_phrase(text) == expected


def test_lines_added_after_the_sentence_do_not_change_the_name():
    text = phrase("Ana Silva")
    assert name_from_phrase(f"{text}\nPadrinho: LIGA-ABCDEF\nGitHub: example") == "Ana Silva"


def test_a_hostile_text_is_read_in_linear_time():
    started = time.perf_counter()
    assert name_from_phrase("Sou " * 16_000) == ""
    assert time.perf_counter() - started < 1.0
