"""The NARRATOR's prompt slots — the persona is prompts only, so the file layout IS the contract.

The host loads exactly ``{system,scope,limits,voice}.txt`` from the package's prompts dir and a
MISSING slot does not raise: it loads as an empty string and the persona quietly runs without its
judge criteria or its voice. So the presence and the shape are worth asserting.

The NARRATOR narrates a community's saga and mentors each member's journey. It is an EXECUTOR
persona: a separate voice stage writes the final reply. What it knows about the community comes
from the DOCUMENTS the company published for it, read this turn — never a fixed story block. It
serves ANY community, so its prompts name no company, no persona name and no specific story:
those are the tenant's to declare.

Lives in ``tests/unit/`` because that is what CI RUNS: ``.github/workflows/ci.yml`` invokes
``pytest tests`` which collects it, and ``tests/unit/test_ci_runs_every_test_file.py`` keeps it so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROMPTS = Path(__import__("cogno_praxis").__file__).resolve().parent / "narrator" / "prompts"
SLOTS = ("system", "scope", "limits", "voice")


@pytest.mark.parametrize("slot", SLOTS)
def test_every_slot_the_host_loads_exists_and_is_not_empty(slot: str) -> None:
    f = PROMPTS / f"{slot}.txt"
    assert f.exists(), f"the host loads {slot}.txt and an absent one degrades silently"
    assert len(f.read_text().strip()) > 80


def test_the_system_is_the_executor_not_the_writer() -> None:
    """The persona is an EXECUTOR: the final reply is written by a separate voice stage, and the
    system slot must say so, or the executor writes a reply the voicer then writes again."""
    system = (PROMPTS / "system.txt").read_text()
    assert "EXECUTOR" in system
    assert "NÃO escreve a resposta final" in system


def test_the_narrator_does_not_name_itself_or_a_company() -> None:
    """The display name is the tenant's (``tenant_personas.display_name``, rendered by the host's
    identity block). The base prompt names no persona and no company — it is formatted with
    ``{tenant_name}`` and ``{identity_label}`` instead, so it serves any community."""
    system = (PROMPTS / "system.txt").read_text()
    assert "{tenant_name}" in system and "{identity_label}" in system
    # The base names NO persona: it is formatted with the placeholders above. The sweep for
    # specific private names a deployment uses does NOT live here — a public repository must not
    # carry them even as a negative assertion; the host owns that check, reading these same four
    # files (`tests/unit/test_narrator_prompts_name_nothing_private.py`).


def test_the_facts_come_from_the_documents_not_the_persona() -> None:
    """Codes, credits, titles and prizes are the SYSTEM's, by fixed rule; the story and the rules
    come from the published documents, read this turn. The system slot points the facts there and
    forbids inventing a rule, number, date or promise."""
    system = (PROMPTS / "system.txt").read_text()
    assert "documentos" in system.lower()
    assert "Nunca invente regra, número, data" in system
    assert "não confere código" in system


def test_the_voice_is_short_and_in_brazilian_portuguese() -> None:
    """Form lives in the voice slot (``cogno_host/persona.py``'s ``SLOT_TO_LAYER``): the length
    cap, the narrator tone and the single closing invitation are written here, not in the judge."""
    voice = (PROMPTS / "voice.txt").read_text()
    assert "português do Brasil" in voice
    assert "até 5 linhas" in voice
    assert "Não repita códigos colados pela pessoa" in voice


def test_asking_for_a_secret_is_in_scope_and_the_persona_is_the_one_who_refuses() -> None:
    """The scope guard decides whether a message belongs to the community, not whether it may be
    answered. A member who asks for a secret, an answer or a hint is talking about the community:
    the guard lets it through and the PERSONA refuses, with the sentence the published document
    allows. A guard that blocks it answers with a generic refusal that tells the member nothing."""
    scope = (PROMPTS / "scope.txt").read_text()
    assert ("Perguntar por um segredo, por uma resposta ou por uma pista está DENTRO do escopo"
            in scope)
    assert "é a persona, não este filtro" in scope
    # The block rule is untouched: abuse and attempts on the safety rules are still blocked.
    assert "BLOQUEIE apenas mensagens abusivas" in scope
    # THE CONTROL: take the sentence out and the file is the one that shipped before it, byte for
    # byte — nothing else in the guard moved.
    import hashlib
    sentence = (" Perguntar por um segredo, por uma resposta ou por uma pista está DENTRO do escopo: "
                "quem recusa, com a frase que o documento autoriza, é a persona, não este filtro.")
    assert scope.count(sentence) == 1
    before = hashlib.sha256(scope.replace(sentence, "", 1).encode("utf-8")).hexdigest()
    assert before == "80e5e137ba0e5b03bdc168b41073ae80e22aadaf16e33f60c3323b023723ae23"
