"""These voice prompts state no emoji rule of their own: the host supplies one if it wants one.

Two rules about the same thing in one prompt can disagree. The style bullet the clause was cut
from keeps its other half, which is pinned here too: the cut took the emoji clause and no more.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import cogno_praxis

_ROOT = Path(cogno_praxis.__file__).parent
_SALES = ("sdr", "seller", "closer", "aftersales")


def _voice(vertical: str) -> str:
    return (_ROOT / vertical / "prompts" / "voice.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("vertical", (*_SALES, "scheduler"))
def test_the_voice_prompt_states_no_emoji_rule(vertical):
    assert "emoji" not in _voice(vertical).lower()


@pytest.mark.parametrize("vertical", _SALES)
def test_the_rest_of_the_style_bullet_stays(vertical):
    lines = _voice(vertical).splitlines()
    assert lines.count('- Nada de "com certeza!", "incrível!" ou listas com marcadores.') == 1


def test_the_scheduler_keeps_the_bullets_around_the_cut_line():
    assert ("  laid out clearly — never a wall of text.\n- Acknowledge feelings."
            in _voice("scheduler"))
