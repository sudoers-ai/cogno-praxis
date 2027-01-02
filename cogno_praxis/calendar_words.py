"""The names of the months and of the weekdays, in the three languages this package reads and writes.

They are the tables of :mod:`cogno_homeo.vocabulary.dates`, under the names this package reads them by. The
ones that READ (:data:`WEEKDAYS`, :data:`MONTHS`, :data:`MONTHS_AFTER_DE`) have folded keys, without accent
and without case: fold a word (:func:`cogno_praxis.textfold.fold`) before you look it up. The names as they
are WRITTEN are :data:`WEEKDAY_NAMES` and :data:`MONTH_NAMES`, by language and in order. Nobody can change a
table by reading it: each one is read-only.

Words and numbers only. Whether a word of these tables is a date in a given sentence is a question for
whoever reads the sentence, and the scheduler's answer is in :mod:`cogno_praxis.scheduler.service`.
"""

from __future__ import annotations

from cogno_homeo.vocabulary.dates import MONTH_NAMES, MONTHS, MONTHS_AFTER_DE, WEEKDAY_NAMES, WEEKDAYS
from cogno_homeo.vocabulary.language import language_family

__all__ = ["MONTHS", "MONTHS_AFTER_DE", "MONTH_NAMES", "WEEKDAYS", "WEEKDAY_NAMES", "language"]


def language(value: object) -> str:
    """``pt``, ``en`` or ``es``, from any spelling of the language: ``es_MX``, ``es-419``, `` PT-br ``.

    Anything else is ``pt``, and so is an empty value."""
    family = language_family(str(value or ""))
    return family if family in MONTH_NAMES else "pt"
