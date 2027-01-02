"""The league examples of ``docs/LEAGUE.md`` and of the README run, so a page cannot promise what the code
does not do."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = ("docs/LEAGUE.md", "README.md")
#: The modules of the engine, each with an example in the README.
ENGINE = ("story", "narration", "rotation", "play", "private_link",
          "exam", "lab", "lab_summary", "book",
          "records", "stores", "ports", "texts", "phrasebook", "pack",
          "question_bank", "exam_document", "answer_keys",
          "tokens", "issuer", "path", "opening", "deadline",
          "sponsor_codes", "registry_file", "titles", "animation", "gallery",
          "memory", "site_lines", "rooms", "enrollment", "private_chat",
          "delivery", "answer", "awards", "networks", "profile_badge", "path_chat", "exam_chat", "grader",
          "proof_words", "member_accounts", "story_question", "mission_talk", "claim_answers",
          "sponsorship", "promotion_chat",
          "economy_chat", "workers.economy_tick", "workers.deadline_tick",
          "workers.room_batch", "workers.packages", "workers.pace", "workers.reception",
          "workers.day_welcome", "workers.waiting_list")


def _examples(page: str) -> "list[str]":
    blocks = re.findall(r"^```python\n(.*?)^```", (ROOT / page).read_text(encoding="utf-8"), re.M | re.S)
    return [code for code in blocks if "cogno_praxis.league" in code]


EXAMPLES = [(f"{page}-{k}", code) for page in PAGES for k, code in enumerate(_examples(page), start=1)]


def test_every_page_has_examples_that_assert():
    assert {name.rsplit("-", 1)[0] for name, _ in EXAMPLES} == set(PAGES)
    assert all("assert " in code for _, code in EXAMPLES)


@pytest.mark.parametrize("module", ENGINE)
def test_the_readme_uses_every_module_of_the_engine(module):
    name = module.rpartition(".")[2]
    assert any(f"# league.{module}:" in code and f"{name}." in code for code in _examples("README.md"))


@pytest.mark.parametrize("name, code", EXAMPLES, ids=[name for name, _ in EXAMPLES])
def test_the_example_runs(name, code):
    exec(compile(code, name, "exec"), {})
