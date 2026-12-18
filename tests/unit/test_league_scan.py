"""Finding a token in a raw message, and reading an A–D answer.

The delivery tokens and codes here are tokens produced by the app's own encoder (the same ones
the golden test uses); only opaque codes travel, never a name or an e-mail.
"""

from __future__ import annotations

import time

import pytest

from cogno_praxis.league.keys import _ALPHABET, _crc16, email_token, read_delivery, read_opening_code
from cogno_praxis.league.scan import find_tokens, parse_choice

DISC, STEPS = "jornada_primeiros_passos", ("1", "2", "3")
EMAIL = "ana@example.com"


def _cert_v2(title: int = 0, age_band: int = 4, day: int = 349) -> str:
    """Build a sound version-2 ``CERT-`` token from a fixture e-mail with the library primitives,
    so the scan tests never carry a token copied from elsewhere."""
    hero = email_token(EMAIL)
    field = (title << 15) | (age_band << 12)
    rest = (2 << 34) | (field << 14) | day
    tail = ((rest << 16) | _crc16("CERT", (hero << 37) | rest, 67)) << 2

    def b32(n: int, count: int) -> str:
        return "".join(_ALPHABET[(n >> (5 * (count - 1 - i))) & 31] for i in range(count))

    return "CERT-" + b32(hero, 6) + b32(tail, 11)

# Tokens from the app's own encoder (a delivery, a long delivery, an opening and a credit code).
DELIVERY = "LIGA2-34RNK-F33YS-86ZG3-N400F-M8G0G-0G000-000Z5-GG"
DELIVERY_LONG = ("LIGA2-353JE-JD3YS-86ZG3-MW007-TC007-TM007-V4007-VW040-C0M0C-06C0H-0CM0P-0HM1W"
                 "-0A420-0DW27-10M3M-07M3S-0BC3W-0ES7D-RA")
OPENING = "OS-353JEJD3YS8079G7GGA0000007TFN8G"
CREDIT = "CREDITO-353JEJD3YS8M05000FNGK0G"
_STRIP = str.maketrans("", "", "-")  # the canonical form drops the grouping hyphens


def _canon(token: str) -> str:
    prefix, body = token.split("-", 1)
    return prefix + "-" + body.replace("-", "")


# --------------------------------------------------------------------- finding tokens
def test_finds_a_delivery_token_and_reads_it():
    (tok,) = find_tokens(f"segue minha entrega: {DELIVERY} valeu")
    assert tok.kind == "delivery" and tok.crc_ok is True
    assert tok.text == _canon(DELIVERY)
    assert read_delivery(tok.text, discipline_id=DISC, step_ids=STEPS).hero  # canonical reads


def test_a_word_glued_on_the_same_line_is_trimmed_off():
    (tok,) = find_tokens(f"{DELIVERY}obrigado")
    assert tok.crc_ok is True and tok.text == _canon(DELIVERY)


def test_a_token_broken_across_lines_rejoins():
    wrapped = "LIGA2-34RNK\nF33YS 86ZG3-N400F\nM8G0G-0G000-000Z5-GG"
    (tok,) = find_tokens(wrapped)
    assert tok.crc_ok is True and tok.text == _canon(DELIVERY)


def test_two_different_tokens_in_order():
    tokens = find_tokens(f"abri com {OPENING} e entreguei {DELIVERY}")
    assert [t.kind for t in tokens] == ["opening", "delivery"]
    assert all(t.crc_ok for t in tokens)


def test_the_same_token_counts_once():
    assert len(find_tokens(f"{DELIVERY} ... de novo {DELIVERY}")) == 1


def test_an_opening_and_a_credit_code():
    assert find_tokens("cole " + OPENING + ".")[0].kind == "opening"
    assert find_tokens("recebi " + CREDIT + "!")[0].kind == "credit"


@pytest.mark.parametrize("sentence", [
    "liga",
    "os alunos foram muito bem hoje",
    "liga-me quando puder",
    "vamos ligar os alunos da turma",
    "o os-dia de prova foi tranquilo",
    "preciso da liga2 da semana",   # no hyphen after the prefix
    "nada de token aqui",
])
def test_ordinary_prose_is_not_a_token(sentence):
    assert find_tokens(sentence) == ()


def test_a_prefix_glued_to_a_letter_or_digit_is_not_a_token():
    assert find_tokens("palavraOS-353JEJD3YS8079G7GGA0000007TFN8G") == ()  # letter before
    assert find_tokens("3LIGA2-34RNKF33YS86ZG3N400FM8G0G0G000000Z5GG") == ()  # digit before


def test_lookalikes_and_lowercase_are_folded():
    noisy = "os-" + OPENING[3:].replace("0", "O").lower()
    (tok,) = find_tokens(noisy)
    assert tok.kind == "opening" and tok.crc_ok is True and tok.text == OPENING


def test_a_plausible_body_with_a_broken_crc_is_defective():
    broken = DELIVERY[:-1] + ("A" if DELIVERY[-1] != "A" else "B")
    (tok,) = find_tokens(f"entrega {broken} fim")
    assert tok.kind == "delivery" and tok.crc_ok is False


def test_the_app_vector_reads_as_version_one():
    (tok,) = find_tokens(DELIVERY_LONG)
    assert tok.crc_ok is True
    assert read_delivery(tok.text, discipline_id=DISC, step_ids=STEPS).version == 1


def test_a_large_message_is_handled_quickly():
    noise = "palavra " * 500  # ~4000 characters of ordinary words
    text = noise + DELIVERY + " " + noise + "OS-" + "A" * 4000 + " LIGA2-" + "A" * 4000
    start = time.perf_counter()
    tokens = find_tokens(text)
    assert time.perf_counter() - start < 1.0
    # the encoder's delivery is found; the two long A-runs are bounded junk (not crashes)
    assert any(t.kind == "delivery" and t.crc_ok for t in tokens)


def test_non_string_input_is_no_tokens():
    assert find_tokens(None) == ()
    assert find_tokens(1234) == ()


# A sentence of ordinary prose must never become a token: a number after "OS-", an accented
# letter before the prefix, a filename, an e-mail, a list of items — each would wake the host.
@pytest.mark.parametrize("sentence", [
    "Abri a OS-48213 para o setor de TI trocar o teclado da sala 3 amanha c",
    "OS-123 foi aberta ontem pelo colega e vai ser fechada amanha",
    "a OS-4512 ja foi fechada pelo tecnico da manha",
    "pessoal a OS-2024 de ontem ja esta pronta pode retirar",
    "OS-123",
    "OS-123 aberta",
    "segue o link https://example.com/os-a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6 d",
    "baixem o arquivo OS-2024-12-16-relatorio-de-atendimento-final.pdf",
    "baixem o arquivo os-2024-12-16-relatorio-de-atendimento-final.pdf",
    "email: fulano.os-ti@example.com",
    "cristãos-novos chegaram em 1497 e depois foram para a colonia",
    "os irmãos-gemeos de hoje vao fazer a prova de redes amanha cedo",
    "Qual o melhor OS - Windows ou Linux?",
    "instalei o OS-X na maquina da sala 4 ontem a tarde para testar o Docke",
    "liga2-ate amanha",
    "LIGA2-Pessoal vamos fazer a atividade de redes hoje a tarde na sala de",
    "Credito-bonus de 50 reais pra quem entregar a atividade hoje",
    "Ordem: OS-77881 / Cliente: fulano / Defeito: tela / Status: aberta",
    "- os alunos\n- os professores\n- os coordenadores",
    "lista:\n-OS-1 teclado\n-OS-2 mouse\n-OS-3 monitor",
    "OS-1 teclado, OS-2 mouse, OS-3 monitor e OS-4 cabo de rede da sala 8",
    "OS-000123 ABERTA EM 16/12",
    "_OS-ab12cd34ef56ab12cd34ef56ab12cd34ef",
    "verifiquem a OS-88231 aberta para trocar a placa de rede do servidor w",
])
def test_a_sentence_of_prose_is_never_a_token(sentence):
    assert find_tokens(sentence) == ()


def test_a_delivery_cut_short_comes_back_defective_not_silent():
    # a token truncated past its 82-bit header is reported broken, so the host can say so
    cut = _canon(DELIVERY_LONG)[:30]
    (tok,) = find_tokens(f"minha entrega {cut}")
    assert tok.kind == "delivery" and tok.crc_ok is False


def test_a_delivery_missing_one_letter_comes_back_defective():
    canon = _canon(DELIVERY_LONG)
    dropped = canon[:20] + canon[21:]  # one body character removed
    (tok,) = find_tokens(f"segue {dropped} valeu")
    assert tok.kind == "delivery" and tok.crc_ok is False


def test_two_tokens_glued_with_no_space_both_found():
    tokens = find_tokens(_canon(DELIVERY) + _canon(OPENING))
    assert [t.kind for t in tokens] == ["delivery", "opening"]
    assert all(t.crc_ok for t in tokens)


def test_a_version_2_certificate_is_found_in_a_sentence():
    (tok,) = find_tokens(f"meu certificado de aluno: {_cert_v2()} obrigado")
    assert tok.kind == "certificate" and tok.crc_ok is True


@pytest.mark.parametrize("head", ["9", "A", "B"])
def test_a_certificate_head_above_the_title_ceiling_is_not_a_token(head):
    # a valid version 2 always begins (after the hero) with "8"; "9", "A", "B" would need a title
    # past the ceiling, which the reader refuses — so such a head is not read as a certificate at
    # all, and ordinary prose or a link that lands on it is left alone.
    body = "0A1B2C" + head + "D9E0F1A2B3"  # 17 base32 characters, the 7th in the 9AB range
    assert find_tokens(f"veja http://exemplo/cert-{body.lower()}") == ()


@pytest.mark.parametrize("other", [OPENING, CREDIT])
def test_a_version_2_certificate_glued_to_another_code_is_found_with_it(other):
    cert = _cert_v2()
    for glued in (cert + other, other + cert):
        for text in (glued, glued.lower()):
            kinds = {t.kind for t in find_tokens(text)}
            assert "certificate" in kinds and len(kinds) == 2


def test_a_version_2_certificate_glued_to_a_delivery_is_found_with_it():
    cert, delivery = _cert_v2(), _canon(DELIVERY)
    for glued in (cert + delivery, delivery + cert):
        for text in (glued, glued.lower()):
            kinds = {t.kind for t in find_tokens(text)}
            assert kinds == {"certificate", "delivery"}


# --------------------------------------------------------------------- reading the answer
@pytest.mark.parametrize("text,letter", [
    ("B", "B"), ("b", "B"), (" B ", "B"), ("B)", "B"), ("(B)", "B"), ("B.", "B"),
    ("letra B", "B"), ("alternativa C", "C"), ("é a D", "D"), ("e a a", "A"),
    ("@5511999999 B", "B"), ("@12 letra C", "C"), ("  (d) ", "D"),
])
def test_parse_choice_accepts(text, letter):
    assert parse_choice(text) == letter


@pytest.mark.parametrize("text", [
    "AB", "B C", "acho que é B porque faz sentido", "", "   ", "E", "2", "BB",
    "a resposta certa", "@bot B", None, 5,
])
def test_parse_choice_refuses(text):
    assert parse_choice(text) is None


def test_parse_choice_is_linear_on_a_long_run_of_spaces():
    text = " " * 5000 + "B"
    start = time.perf_counter()
    result = parse_choice(text)
    assert time.perf_counter() - start < 0.1
    assert result is None  # over the length cap, refused


def test_the_opening_canonical_reads():
    (tok,) = find_tokens(OPENING)
    assert read_opening_code(tok.text).number
