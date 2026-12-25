"""``textfold.fold``: the package's one comparison fold, and the modules that must not grow another."""

from __future__ import annotations

import unicodedata

import pytest

from cogno_praxis import textfold
from cogno_praxis.bookkeeper import engine
from cogno_praxis.scheduler import catalog, names, service


@pytest.mark.parametrize("text, folded", [
    ("José", "jose"), ("JOSE\u0301", "jose"), ("Ação", "acao"), ("Straße", "strasse"), ("ΟΔΟΣ", "οδοσ"),
    ("𝐀𝐧𝐚", "ana"), ("Ａna", "ana"), ("ﬁm", "fim"), ("Łucja", "łucja"), ("李", "李"), ("ı", "ı"),
    ("a\u0323\u0301b", "ab"), ("group  by", "group  by"), ("", ""), (None, "")])
def test_what_is_folded_and_what_is_kept(text, folded):
    assert textfold.fold(text) == folded


def test_folding_twice_is_folding_once_over_every_plane_that_has_letters():
    def reference(s):
        kept = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
        return kept.casefold()
    for code in range(0x30000):
        once = textfold.fold(chr(code))
        assert once == reference(chr(code)) and textfold.fold(once) == once, hex(code)


def test_the_bookkeeper_and_the_scheduler_use_this_fold():
    for module in (engine, names, catalog, service):
        assert module._fold is textfold.fold, module.__name__
