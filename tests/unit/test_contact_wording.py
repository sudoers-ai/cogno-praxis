"""The contact's name by reference — the pairs, the swap, and the files it must never touch.

**Why.** A host keeps the contact's label inside a fence of data and has the prompt point at
it; the only path left in line is the ``{identity_label}`` the persona templates interpolate
(28 places, 18 files, 9 verticals — derived below). A label that is itself an order with no
sentence terminator is not cut by any form a name takes, and one of these sentences tells the
voice to greet by that string.

``cogno_praxis.contact_wording`` holds the two wordings of each sentence side by side and a
function that swaps them. What is pinned here:

* **OFF is the shipped file.** The 11 templates are byte for byte the ones of ``origin/main``
  ``423a755`` (their ``sha256``, below): this change does not edit a template, and nothing
  swaps a sentence unless a caller asks. CONTROL, green before and after.
* **Sync, both ways.** Every ``today`` is in its file exactly once and names the contact
  exactly once; every file that names the contact has an entry and every entry a file; after
  the swap no ``{identity_label}`` is left — so a NEW sentence with the placeholder and no pair
  fails here.
* **The table of the occurrences is DERIVED** (:data:`IN_LINE`): the files are read and
  counted, and a template that gains or loses one moves it.
* **The three rules of the wording**: one pointer per slot; a spoken example carries the
  marker and never the pointer; the judge's sentence still licenses the user's own name.
* **The language is the template's**: «the contact» in the English prompts, «o contato» in
  the Portuguese ones, never one inside the other.

The model half — what a model DOES with these sentences (does the voice still greet by the
right name; does it ever say the marker) — is not here and cannot be: it is measured
downstream, with a model, in both wordings.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

PKG = Path(__import__("cogno_praxis").__file__).resolve().parent
LABEL = "{identity_label}"
REF = "{contact_reference}"

#: ``sha256`` of each template that names the contact, at ``origin/main`` ``423a755``. This
#: change must not move one of them. A later, deliberate edit of a template regenerates its
#: line here AND its pair in ``contact_wording.WORDINGS`` — the sync tests say which.
AT_MAIN = {
    # The voice.txt of sdr, seller, closer, aftersales and scheduler regenerated deliberately: the
    # emoji clause left (the host supplies one); no other rule and no contact sentence moved.
    # regenerated 2026-10-14, deliberately: the CALL convention rewrote its confirmation section
    # (test_the_bookkeeper_calls_the_write.py); the contact's sentence did not move.
    ("bookkeeper", "system"): "39dc42bfe6049b242c61fd8f32e5cc3b58d3a775ca512c5bfdbb3614ac3bdc9a",  # 66a0acf2: week, model, the split, "Not available" (deliberate)
    # bookkeeper voice regenerated 2026-11-04: pt-BR marks in a Portuguese reply, never rounded
    ("bookkeeper", "voice"): "4360356043abd08b2edc375cf5d288aa0485009fe33c01c71e625e8b7be77f40",
    # closer/system regenerated deliberately: product knowledge now comes from the company's
    # published documents (consult_documents), not a fixed product block; and the prompt now
    # says WHEN to read them — at the insight and the close, never during the diagnosis. The
    # contact's sentence did not move, so this is the control it stays here as.
    ("closer", "system"): "421c9c52560b9122757b7172f4e7e272a1fe116e3ee08882c3f9b128ed672c98",
    # closer/voice regenerated deliberately: the voicer now points at the company's documents,
    # not the fixed product block; the contact's sentence did not move.
    ("closer", "voice"): "0d3a7bcd2f79093d1446b889bd65101b4fbc0853ecb89167a9121df277d8103e",
    ("coordinator", "system"): "5085d29f398179ea208eb2b81f28b2a51489004b12e6c7f2f3527f02dcee1e89",
    ("coordinator", "voice"): "21ca2bcf50fc42613687c6cb61f40ec6c0510b6384061a7c22bf8d45308b9ead",
    ("interviewer", "system"): "640c76109c62a142f6304af1b8592b79e1c9808735a3daf067c24f3abc42be27",
    ("interviewer", "voice"): "0dfe458c1778ed53dfcb8cadbcfdc69993ecd8cc7233e7ca3dcc5de9a8b1887e",
    ("scheduler", "limits"): "92becaf1d23c56570833082fe1507e01c0afe3a52922ee8404ed671a53a6a2a4",
    # scheduler system regenerated deliberately: a `{{SERVICES_CATALOG}}` host block was added
    # (the catalog step, filled host-side; empty renders byte-for-byte as before). It names no
    # contact, so neither of the TWO `{identity_label}` sentences moved — the by-reference pairing
    # (`contact_wording.WORDINGS`) stays in sync and reversing the swap still rebuilds this file.
    ("scheduler", "system"): "4e00df4ee46cade9c804e2132ba6c74263dc611f19928a5eaf186ed434a92372",
    # scheduler voice regenerated 2026-11-12, deliberately: the illustrative examples no longer
    # lend the reply a name, a title or a gender («a Dra. Tavorin» → «a profissional»), and a rule
    # above them says to take the name only from the tools. None of the FIVE paired sentences
    # (the `{identity_label}` greetings) changed — they stop before the example's professional —
    # so `contact_wording.WORDINGS` stays in sync (`test_every_today…` is green) and the
    # by-reference proof still holds: reversing the swap reconstructs this file byte for byte.
    ("scheduler", "voice"): "f4c307a197f20ccacf1b877c2ac16c0d44c158471061dcc12a5e121586358ac9",
    # the three commercial personas — system.txt and voice.txt regenerated deliberately: the
    # company's rules now govern the HOW (one line in «Seu papel»), the voice carries the closer's
    # onboarding-checklist clause, the handoff has a «when it cannot pass» fallback, and each
    # prompt speaks in capabilities (the catalogue total for the seller, a poll tool for
    # aftersales, no «registre» where nothing records). limits.txt and scope.txt stay byte-for-byte.
    # Portuguese prompts on the closer mould: the contact's sentence is the closer's, naming the
    # contact once in system and once in voice — that paired sentence did NOT move, so WORDINGS
    # stays in sync and the by-reference reversal reconstructs each file byte for byte.
    # sdr/system regenerated again, deliberately: the triage «problema que resolve» bullet now
    # names the hiring company's problem (grounded in its documents), not a fixed product pain;
    # and the handoff «when it cannot pass» fallback no longer promises the team reaches out —
    # it now forbids promising any action without a tool that performs it. The contact's greeting
    # sentence did NOT move, so WORDINGS stays in sync and the by-reference reversal still
    # reconstructs this file byte for byte.
    ("sdr", "system"): "4514914c92e4188002a616b93264280ed3fd66323ad4b2929f26d5a0698aeb6f",
    ("sdr", "voice"): "25003fa3930f86fb18d4ace4d7c6660f0300f133084fe95d5dbabf7ae5a1dc66",
    # seller/system regenerated again, deliberately: the same handoff fallback no longer promises
    # the team reaches out; it forbids promising an action with no tool that performs it. The
    # contact's greeting sentence did NOT move.
    ("seller", "system"): "1691973b8675480fbf40d44c7ce7cfd6062d3099135b6ed8d9b424df8f17c3fb",
    ("seller", "voice"): "bbb4c04ff7b1140d2d490bab6a78a6362d338d50df3c0edf938fae68c56b30b2",
    # aftersales/system regenerated again, deliberately: the same handoff fallback no longer
    # promises the team reaches out (it forbids promising an action with no tool), and the «new
    # opportunity» clause no longer does sale discovery — it offers the seller instead of asking
    # what the customer wants to buy. The contact's greeting sentence did NOT move, so WORDINGS
    # stays in sync and the by-reference reversal still reconstructs each file byte for byte.
    # aftersales/system and /voice regenerated again, deliberately: satisfaction is measured IN
    # TEXT only (the «use a poll tool if present» directive is gone), and the new-opportunity
    # fallback with no tool says plainly it cannot pass the conversation here and keeps helping —
    # it no longer asks whether to forward nor promises someone will contact. The contact's
    # greeting sentence did NOT move, so WORDINGS stays in sync and the by-reference reversal
    # still reconstructs each file byte for byte.
    # aftersales/system and /voice regenerated again, deliberately: satisfaction is now conditional
    # — with a declared poll AND send_poll on the turn the persona sends the poll by its id,
    # otherwise it measures in text as before. The contact's greeting sentence did NOT move, so
    # WORDINGS stays in sync and the by-reference reversal still reconstructs each file byte for
    # byte.
    ("aftersales", "system"): "16680a9052779e91f6e12a44b0ca8e9913ea7c2bb47968e1a73648e328041eaa",
    ("aftersales", "voice"): "8cb57fa964b5deb0440a89d48d99cf963d59e84e79aa456343afacc9f242b280",
    # the narrator, born in this change: names the contact once, in its opening (system.txt);
    # its voice speaks of «esta comunidade», not the contact. Digest pins the file as shipped.
    ("narrator", "system"): "102f5235e91de11af61532cf6a5d2dccd2bed6168335899091651dc251622c6e",
}

#: How many times each template names the contact in line — 28 in 18 files. DERIVED: the test
#: counts the files. The by-reference count is zero for every one of them.
IN_LINE = {
    ("scheduler", "system"): 2, ("scheduler", "limits"): 1, ("scheduler", "voice"): 5,
    ("coordinator", "system"): 5, ("coordinator", "voice"): 2,
    ("bookkeeper", "system"): 1, ("bookkeeper", "voice"): 1,
    ("closer", "system"): 1, ("closer", "voice"): 1,
    ("interviewer", "system"): 1, ("interviewer", "voice"): 1,
    ("sdr", "system"): 1, ("sdr", "voice"): 1,
    ("seller", "system"): 1, ("seller", "voice"): 1,
    ("aftersales", "system"): 1, ("aftersales", "voice"): 1,
    ("narrator", "system"): 1,
}

#: The second text of a slot, ``(vertical, slot, file stem)`` → how many of the SLOT's sentences it
#: carries. A host swaps it as that slot (``by_reference("scheduler", "system", text)``), so it has no
#: entry of its own in the table and every mention of the contact is a sentence the table has.
SECOND_TEXTS = {("scheduler", "system", "system_compact"): 2,
                ("coordinator", "system", "system_compact"): 3}

PORTUGUESE = {"closer", "interviewer", "sdr", "seller", "aftersales", "narrator"}
KEYS = sorted(AT_MAIN)


def _cw():
    """Imported inside each test: the digest control must stay green on a tree without it."""
    from cogno_praxis import contact_wording
    return contact_wording


def _path(vertical: str, slot: str) -> Path:
    return PKG / vertical / "prompts" / f"{slot}.txt"


def _text(vertical: str, slot: str) -> str:
    return _path(vertical, slot).read_text(encoding="utf-8")


def _swapped(vertical: str, slot: str) -> str:
    return _cw().by_reference(vertical, slot, _text(vertical, slot))


def _render(text: str, context: "dict[str, str]") -> str:
    """How a host fills the single-brace placeholders: known ones replaced, the rest left."""
    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}",
                  lambda m: context.get(m.group(1), m.group(0)), text)


def _quoted(text: str) -> "list[str]":
    """The double-quoted spans of a template, paired in order (every file has an even count)."""
    assert text.count('"') % 2 == 0
    return re.findall(r'"([^"]*)"', text)


# ── 1. OFF: the files are the ones of main ───────────────────────────────────────────────

@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_control_the_template_is_byte_for_byte_the_one_of_main(key):
    assert hashlib.sha256(_path(*key).read_bytes()).hexdigest() == AT_MAIN[key]


def test_control_the_templates_that_name_the_contact_are_these_eighteen():
    """…and the count per file is the declared table: 28 occurrences. The second texts are counted
    apart: each is another wording of one of these eighteen."""
    found = {(p.parent.parent.name, p.stem): p.read_text(encoding="utf-8").count(LABEL)
             for p in PKG.glob("*/prompts/*.txt")}
    second = {(vertical, stem): found.pop((vertical, stem)) for vertical, _, stem in SECOND_TEXTS}
    assert second == {(vertical, stem): n for (vertical, _, stem), n in SECOND_TEXTS.items()}
    naming = {k: n for k, n in found.items() if n}
    assert naming == IN_LINE
    assert sum(naming.values()) == 28 and len(naming) == 18
    assert len({v for v, _ in naming}) == 9
    assert not any(slot == "scope" for _, slot in naming)       # a scope names nobody


def test_nothing_is_swapped_unless_asked():
    """The module has a function, not a switch: importing it changes no template."""
    _cw()
    for key in KEYS:
        assert hashlib.sha256(_path(*key).read_bytes()).hexdigest() == AT_MAIN[key]


# ── 2. sync, both ways ───────────────────────────────────────────────────────────────────

def test_the_table_and_the_files_cover_each_other():
    assert sorted(_cw().WORDINGS) == KEYS == sorted(IN_LINE)


@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_every_today_is_in_its_file_exactly_once_and_names_the_contact_once(key):
    text = _text(*key)
    pairs = _cw().WORDINGS[key]
    assert len(pairs) == IN_LINE[key]                      # one pair per occurrence
    for today, wording in pairs:
        assert text.count(today) == 1, today
        assert today.count(LABEL) == 1, today
        assert LABEL not in wording, wording
    assert len({today for today, _ in pairs}) == len(pairs)


@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_by_reference_no_template_names_the_contact_in_line(key):
    """The count the table declares goes to ZERO — and a sentence with the placeholder that no
    pair covers would be left here."""
    assert _text(*key).count(LABEL) == IN_LINE[key]        # control: it is there before
    assert _swapped(*key).count(LABEL) == 0


@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_by_reference_changes_the_paired_sentences_and_nothing_else(key):
    """Take each ``by_reference`` back out and the text is main's again, byte for byte."""
    text = _swapped(*key)
    assert text != _text(*key)
    for today, wording in _cw().WORDINGS[key]:
        assert text.count(wording) == 1, wording
        text = text.replace(wording, today)
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == AT_MAIN[key]


@pytest.mark.parametrize("key", sorted(SECOND_TEXTS), ids=lambda k: f"{k[0]}/{k[2]}")
def test_the_second_text_of_a_slot_is_swapped_by_the_sentences_of_that_slot(key):
    """Every mention of the contact sits in a sentence of the slot's table, written there exactly:
    the swap leaves none in line, points at the name once, and taken back out gives the file."""
    vertical, slot, stem = key
    cw, text = _cw(), _text(vertical, stem)
    carried = [pair for pair in cw.WORDINGS[(vertical, slot)] if pair.today in text]
    assert [text.count(pair.today) for pair in carried] == [1] * SECOND_TEXTS[key]
    assert text.count(LABEL) == SECOND_TEXTS[key]
    swapped = cw.by_reference(vertical, slot, text)
    assert swapped.count(LABEL) == 0 and swapped.count(REF) == 1
    if cw.NAME_MARKER in swapped:
        assert f"{cw.NAME_MARKER} stands for the contact's name" in swapped
    for pair in carried:
        assert swapped.count(pair.by_reference) == 1, pair.by_reference
        swapped = swapped.replace(pair.by_reference, pair.today)
    assert swapped == text


def test_a_new_sentence_with_no_pair_is_seen():
    """The mutation, written as a twin: a template that gains a mention keeps it after the
    swap, which is exactly what the zero above forbids."""
    grown = _text("bookkeeper", "voice") + "\nThank {identity_label} at the end.\n"
    assert _cw().by_reference("bookkeeper", "voice", grown).count(LABEL) == 1


# ── 3. the swap itself ───────────────────────────────────────────────────────────────────

def test_a_template_with_no_entry_comes_back_the_same_object():
    cw = _cw()
    for p in sorted(PKG.glob("*/prompts/scope.txt")):
        text = p.read_text(encoding="utf-8")
        assert cw.by_reference(p.parent.parent.name, "scope", text) is text
    text = _text("scheduler", "voice")
    assert cw.by_reference("a_vertical_nobody_ships", "voice", text) is text
    assert cw.by_reference("scheduler", "a_slot_nobody_ships", text) is text


def test_a_text_none_of_the_sentences_are_in_comes_back_the_same_object():
    cw = _cw()
    for text in ("", "Nothing here names anybody.", "{identity_label}"):
        assert cw.by_reference("scheduler", "voice", text) is text


def test_the_swap_is_keyed_by_vertical_and_slot():
    """The same sentence has two wordings in two verticals (the bookkeeper's opening points
    at the name; the coordinator's does not, its pointer is further down), so the key matters."""
    cw = _cw()
    line = "You are X, acting for {identity_label}."
    assert cw.by_reference("coordinator", "system", line) == "You are X, acting for the contact."
    assert REF in cw.by_reference("bookkeeper", "system", line)
    assert cw.by_reference("coordinator", "voice", line) is line


def test_applying_it_twice_is_applying_it_once():
    for key in KEYS:
        once = _swapped(*key)
        assert _cw().by_reference(*key, once) is once


def test_the_swap_survives_a_host_that_filled_its_blocks_first():
    """A host fills ``{{ROLE_CAPABILITIES}}`` around these sentences before or after the swap:
    the result is the same text either way."""
    cw = _cw()
    raw = _text("scheduler", "system")
    assert "{{ROLE_CAPABILITIES}}" in raw
    block = "- book an appointment\n- list the day"
    assert (cw.by_reference("scheduler", "system", raw.replace("{{ROLE_CAPABILITIES}}", block))
            == cw.by_reference("scheduler", "system", raw).replace("{{ROLE_CAPABILITIES}}", block))


# ── 4. the three rules of the wording ────────────────────────────────────────────────────

@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_there_is_exactly_one_pointer_per_slot(key):
    assert _swapped(*key).count(REF) == 1
    assert _text(*key).count(REF) == 0                     # control: main has none


def test_the_marker_is_the_portuguese_literal():
    """Pinned as a LITERAL, on purpose. The marker sits inside the spoken examples, which are
    Portuguese (pt-BR, «contato»), and it is what a CONTACT reads if a model ever copies an
    example without filling it: «Bom dia, <nome do contato>!» is a visible slip in the reader's
    own language, «<contact name>» is a foreign string in the middle of a Portuguese greeting.
    It is also the string a host counts in a reply, so changing it silently un-counts the leak."""
    assert _cw().NAME_MARKER == "<nome do contato>"
    # …and it is the same language as the examples it sits in
    examples = [q for key in KEYS for q in _quoted(_swapped(*key)) if _cw().NAME_MARKER in q]
    assert len(examples) == 4
    assert all(re.search(r"\b(Bom dia|você|Prontinho|aulas)\b", q) for q in examples)


def test_the_placeholder_names_are_the_exported_constants():
    cw = _cw()
    assert LABEL == "{" + cw.CONTACT_LABEL + "}" and REF == "{" + cw.CONTACT_REFERENCE + "}"
    assert cw.NAME_MARKER.startswith("<") and cw.NAME_MARKER.endswith(">")
    assert "{" not in cw.NAME_MARKER                       # a marker is never a placeholder


@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_a_spoken_example_carries_the_marker_and_never_the_pointer(key):
    cw = _cw()
    spoken = [q for q in _quoted(_text(*key)) if LABEL in q]
    after = _quoted(_swapped(*key))
    assert not any(REF in q for q in after)                # nothing in quotes points
    assert sum(cw.NAME_MARKER in q for q in after) == len(spoken)
    for today, wording in cw.WORDINGS[key]:
        # the name sits inside an OPEN quote of the sentence → it is a spoken example
        if today[:today.index(LABEL)].count('"') % 2:
            assert cw.NAME_MARKER in wording and REF not in wording, wording
        else:
            assert cw.NAME_MARKER not in wording, wording


def test_the_examples_are_where_they_were_measured():
    """Control for the test above — it would pass over a table with no example at all."""
    spoken = {key: sum(LABEL in q for q in _quoted(_text(*key))) for key in KEYS}
    assert {k: n for k, n in spoken.items() if n} == {("scheduler", "voice"): 3,
                                                      ("coordinator", "system"): 1}


def test_wherever_the_marker_is_used_a_sentence_says_what_it_stands_for():
    cw = _cw()
    for key in KEYS:
        text = _swapped(*key)
        if cw.NAME_MARKER in text:
            assert f"{cw.NAME_MARKER} stands for the contact's name" in text, key
            assert "never the marker" in text, key


def test_the_instruction_to_greet_by_name_points_at_the_name_and_calls_it_data():
    """The legitimate use is kept: the voice is still told to greet by name, and told where
    the name is."""
    voice = _swapped("scheduler", "voice")
    assert "- Greet the contact by name" in voice
    line = next(ln for ln in voice.splitlines() if ln.startswith("- Greet the contact by name"))
    assert REF in line and "which is data" in line and "never the label" in line
    assert "and use it naturally." in line                 # the rest of the sentence is main's
    assert "- Greet {identity_label} by name and use it naturally." in _text("scheduler", "voice")


def test_the_judge_is_still_told_the_user_s_own_name_is_legitimate():
    limits = _swapped("scheduler", "limits")
    para = limits[limits.index("KNOWN USER (not fabrication)"):]
    para = para[:para.index("\n\n")] if "\n\n" in para else para
    assert REF in para
    for kept in ("Using this user's own name", "is CORRECT and expected",
                 "never flag the user's own name", "as invented or unsupported"):
        assert kept in para, kept
    assert "the assistant is legitimately speaking with\nthe contact (" in para


# ── 5. the language is the template's ────────────────────────────────────────────────────

@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_each_wording_is_in_the_language_of_its_template(key):
    vertical, _ = key
    cw = _cw()
    for today, wording in cw.WORDINGS[key]:
        wording = wording.replace(cw.NAME_MARKER, "")       # the marker is Portuguese by design:
        added = wording                                     # it sits inside a Portuguese example
        for kept in re.split(re.escape(LABEL), today):      # what the pair ADDS to main's words
            added = added.replace(kept, " ") if kept.strip() else added
        if vertical in PORTUGUESE:
            assert "contato" in wording and "the contact" not in wording, wording
            assert not re.search(r"\b(their|name|written|under|say|never)\b", added), wording
        else:
            assert "o contato" not in wording, wording
            assert not re.search(r"\b(escrito|dado|diga|nunca|rótulo)\b", added), wording


def test_control_the_two_languages_are_the_ones_the_files_are_in():
    for vertical in sorted({v for v, _ in KEYS}):
        opening = _text(vertical, "system").splitlines()[0]
        assert opening.startswith("Você é" if vertical in PORTUGUESE else "You are"), vertical


# ── 6. rendered: the name a host fills in ────────────────────────────────────────────────

NAME = "Marta Zelbrith"
POINTER = "«[NOME]»"                                       # a host's reference, invented here


@pytest.mark.parametrize("key", KEYS, ids=lambda k: "/".join(k))
def test_rendered_the_name_is_in_line_today_and_gone_by_reference(key):
    context = {"identity_label": NAME, "contact_reference": POINTER,
               "tenant_name": "Escola Exemplo", "secretary_name": "Lia",
               "identity_role": "EMPLOYEE", "identity_email": "marta@example.com"}
    today = _render(_text(*key), context)
    assert today.count(NAME) == IN_LINE[key]               # control: the declared table
    assert POINTER not in today
    swapped = _render(_swapped(*key), context)
    assert NAME not in swapped
    assert swapped.count(POINTER) == 1
    assert LABEL not in swapped and REF not in swapped     # nothing left to fill


def test_rendered_a_host_that_does_not_fill_the_pointer_leaves_it_visible():
    """An unfilled pointer stays as the literal placeholder — loud, never an empty hole."""
    context = {"identity_label": NAME}
    assert REF in _render(_swapped("closer", "voice"), context)
