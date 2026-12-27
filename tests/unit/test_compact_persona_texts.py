"""The second, shorter ``system`` text of a persona, and what a host relies on when it asks for it.

``<vertical>/prompts/system_compact.txt`` holds the rules of ``system.txt`` said once, one per line,
and each line names the tool its rule is about. ``system_meta.json`` gives it the label ``compact``,
which ``cogno_persona.loader.load_prompt(prompts_dir, "system.txt", version="compact")`` resolves. A
host that passes no ``version`` reads ``system.txt``, whose bytes are pinned elsewhere
(``test_contact_wording.py``, ``test_coordinator_deadline_rules_read_the_documents.py``).

Nothing here judges the words. What is checked is the contract between the two files:

* the same placeholders, and the host's blocks in the same order: one rendering fills both;
* every name written like a tool or an argument is one the vertical's server has, or a tool the host
  offers (:data:`HOST_TOOLS`), and the two texts name the same tools: a tool renamed here, or the only
  line about one deleted, is a rule nobody reads any more;
* a line names its tool wherever its rule is about one, so a host that leaves out the lines of the
  tools a role does not have leaves out whole rules. The lines that name none are written down
  (:data:`NO_TOOL`): every role keeps them;
* the word that decides a rule is in both (:data:`DECIDES`): a shorter sentence keeps the rule and
  loses the word that makes it one («WAIT for the user to pick», «when you know the year»), and every
  check above still passes;
* the meta file names a file that is there, and each call of the loader answers its own text.

Whether a model follows the shorter text as well as the longer one is measured with a model, by the
host that turns it on.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from cogno_praxis.admin.service import AdminService

PKG = Path(__import__("cogno_praxis").__file__).resolve().parent
FULL, COMPACT, META = "system.txt", "system_compact.txt", "system_meta.json"

#: The tools these texts name that no server here has: the host offers them.
HOST_TOOLS = {"consult_documents"}

#: vertical → the opening of every line that names no tool, in the order of the file.
NO_TOOL: "dict[str, tuple[str, ...]]" = {
    "scheduler": (
        "You are {secretary_name}, the execution engine",
        "You are currently acting for: {identity_label}",
        "You are the EXECUTOR:",
        "1. Reception:",
        "2. Scheduling:",
        "{{ROLE_CAPABILITIES}}",
        "{{TENANT_PERSONAS}}",
        "Asked what services exist",
        "{{SERVICES_CATALOG}}",
        "Hosts, slots, appointment ids",
        "Once a tool returned what you need, STOP",
        '- A "sim" to a professional you SUGGESTED',
        "- A booking made this turn",
        "For any booking, move, cancellation or change",
        '"sim", "pode", "confirmo"',
        "- Slot already booked",
        "- Today, past, weekend or holiday",
        "- Unknown host",
        "- Unknown appointment",
    ),
    "coordinator": (
        "You are the Academic Coordinator Assistant",
        "You are the EXECUTOR:",
        "Help coordinators and professors",
        "Every class, date, professor",
        "Required tool mapping:",
        "{identity_label} is ALREADY IDENTIFIED",
        "An empty schedule is a real answer",
        "em nome de {identity_label}",
        "A professor sees ONLY their own classes",
        "A PARTIAL RESULT line",
        "- One spreadsheet IS one class group",
        "- The groups that exist are in the `SPREADSHEETS:` block",
        '"Qual turma é essa?"',
        '"E as outras turmas?"',
        '- Without a "SENT:" line this turn',
        "- A contact who DECLARES a figure",
        "Academic scheduling, and teaching pay as above.",
    ),
}
VERTICALS = sorted(NO_TOOL)

#: vertical → (the words of the long text, the words of the short one that say the same). Not a list of
#: the rules: the yes before a write, a day or a department that may not be named, and the ones a
#: shorter sentence has already lost once.
DECIDES: "dict[str, tuple[tuple[str, str], ...]]" = {
    "scheduler": (
        ('NEVER redirect to "SECRETARY" (that is you)', 'NEVER redirect to "SECRETARY": that is you'),
        ("do NOT book it — the tool tells you the next working day",
         "a closed day do NOT book; the tool names the next working day"),
        ("never invent services", "never invent a service"),
        ("be honest about limits", "say the limit"),
        ("and WAIT for the user to pick", "WAIT for the user to pick"),
        ("cancel, modify, or create anything just because a name was confirmed",
         "book, change or cancel nothing because of it"),
        ("confirm_appointment CONFIRMS (accept a request)",
         "confirm_appointment only confirms: a PENDING request, or one that was canceled"),
        ("those and ask the user to pick one", "offer those and ask which one"),
    ),
    "coordinator": (
        ("Only call confirm_swap after an explicit affirmative", "and call it only after an explicit yes"),
        ("call it only after an explicit yes. The system holds the call and asks too",
         "only after an explicit yes: an e-mail cannot be unsent"),
        ("all the read tools run immediately (no confirmation)", "A read needs no confirmation"),
        ("the two words, never the contact's own", "never the contact's own word"),
        ("if you cannot tell whether it was a yes or a no, ASK", "if you cannot tell which it was, ASK"),
        ("Never describe it as a failure, an error", "never an error"),
        ("Prefer YYYY-MM when you know the year", "YYYY-MM when you know the year"),
        ("rather than telling the contact their group does not exist",
         "do not say their group does not exist"),
        ("missing configuration, not a system failure and not a refusal",
         "missing configuration and not as a failure or a refusal"),
        ("do not fill the gap from memory or from anything written earlier in this conversation",
         "fill nothing from memory or from this conversation"),
        ("Do not fold it into the estimate either", "will not use it, and neither will you"),
        ('or report "NOT CONFIGURED" when nothing is', "or say NOT CONFIGURED when nothing is"),
    ),
}


def _read(vertical: str, name: str) -> str:
    return (PKG / vertical / "prompts" / name).read_text(encoding="utf-8")


def _placeholders(text: str) -> "list[str]":
    return re.findall(r"\{\{[A-Z_]+\}\}|\{[a-z_]+\}", text)


def _names(text: str) -> "set[str]":
    """Every ``snake_case`` word that is not a placeholder: a tool, or an argument of one."""
    return set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", re.sub(r"\{+[A-Za-z_]+\}+", " ", text)))


def _tools(vertical: str) -> "dict[str, set[str]]":
    """tool → its arguments, as the vertical's server registers them."""
    return {t["name"]: set(t["input_schema"]["properties"])
            for t in AdminService().get_vertical_config(vertical)["tools"]}


def _lines(text: str) -> "list[str]":
    """The lines that say something: no blank one and no heading."""
    return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]


# ── the two texts, side by side ──────────────────────────────────────────────────────────────
def test_every_second_text_on_disk_is_checked_here():
    assert sorted(p.parent.parent.name for p in PKG.glob(f"*/prompts/{COMPACT}")) == VERTICALS


@pytest.mark.parametrize("vertical", VERTICALS)
def test_the_short_text_has_the_placeholders_of_the_long_one_and_no_other(vertical):
    full, compact = _read(vertical, FULL), _read(vertical, COMPACT)
    assert set(_placeholders(compact)) == set(_placeholders(full)) != set()


def test_the_hosts_blocks_sit_in_the_same_order():
    """A block of a host may lean on what comes before it (the catalogue after the departments), and
    each one is written once: a second copy would be filled too."""
    def blocks(name: str) -> "list[str]":
        return [p for p in _placeholders(_read("scheduler", name)) if p.startswith("{{")]
    assert blocks(COMPACT) == blocks(FULL) == [
        "{{ROLE_CAPABILITIES}}", "{{TENANT_PERSONAS}}", "{{SERVICES_CATALOG}}"]


@pytest.mark.parametrize("vertical, words, short", [
    (vertical, *row) for vertical in VERTICALS for row in DECIDES[vertical]])
def test_the_word_that_decides_a_rule_is_in_both_texts(vertical, words, short):
    full, compact = (" ".join(_read(vertical, name).split()) for name in (FULL, COMPACT))
    assert words in full, "the long text says it another way now: read the short one again"
    assert short in compact


# ── the tools ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("vertical", VERTICALS)
def test_every_name_it_writes_is_a_tool_or_an_argument_that_exists(vertical):
    tools, compact = _tools(vertical), _read(vertical, COMPACT)
    arguments = {arg for args in tools.values() for arg in args}
    unknown = _names(compact) - set(tools) - HOST_TOOLS - arguments
    assert not unknown, f"{sorted(unknown)} is no tool or argument of {vertical}'s server"
    # …and an argument written inside a call is one of THAT tool
    for tool, inside in re.findall(r"\b([a-z]+(?:_[a-z]+)+)\(([^)]*)\)", compact):
        if tool not in HOST_TOOLS:
            written = {part.split("=")[0].strip().rstrip("?") for part in inside.split(",")}
            assert written <= tools[tool], (tool, sorted(written - tools[tool]))


@pytest.mark.parametrize("vertical", VERTICALS)
def test_the_two_texts_name_the_same_tools(vertical):
    known = set(_tools(vertical)) | HOST_TOOLS
    named = _names(_read(vertical, FULL)) & known
    assert _names(_read(vertical, COMPACT)) & known == named
    assert len(named) >= 10, "the control: the long text names its tools"


@pytest.mark.parametrize("vertical", VERTICALS)
def test_a_line_names_its_tool_and_the_ones_that_do_not_are_these(vertical):
    known = set(_tools(vertical)) | HOST_TOOLS
    bare = [line for line in _lines(_read(vertical, COMPACT)) if not _names(line) & known]
    assert len(bare) == len(NO_TOOL[vertical]), bare
    for line, opening in zip(bare, NO_TOOL[vertical]):
        assert line.startswith(opening), line


@pytest.mark.parametrize("vertical", VERTICALS)
def test_it_teaches_no_call_syntax(vertical):
    """The core renders the call mechanics, and only on a turn that has tools."""
    assert "TOOL_CALL" not in _read(vertical, COMPACT)


# ── how a host asks for it ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("vertical", VERTICALS)
def test_the_meta_file_names_files_that_are_there(vertical):
    """Read here without the loader, which is not a dependency of this package. A label whose file
    is missing is answered with ``system.txt``, and only a line of the log says so."""
    meta = json.loads(_read(vertical, META))
    prompts = PKG / vertical / "prompts"
    assert meta["current"] == FULL and (prompts / FULL).is_file()
    assert {label: row["file"] for label, row in meta["versions"].items()} == {"compact": COMPACT}
    for row in meta["versions"].values():
        assert (prompts / row["file"]).is_file(), row["file"]


@pytest.mark.parametrize("vertical", VERTICALS)
def test_the_loader_answers_each_call_with_its_own_text(vertical):
    loader = pytest.importorskip("cogno_persona.loader")
    prompts = PKG / vertical / "prompts"
    full, compact = _read(vertical, FULL).strip(), _read(vertical, COMPACT).strip()
    assert full != compact
    assert loader.load_prompt(prompts, FULL) == full
    assert loader.load_prompt(prompts, FULL, version="compact") == compact
    assert loader.load_prompt(prompts, FULL, version="a label nobody wrote") == full
    assert list(loader.list_versions(prompts, FULL)) == ["compact"]
