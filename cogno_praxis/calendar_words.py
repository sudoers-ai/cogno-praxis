"""The names of the months and of the weekdays, in the three languages this package reads and writes.

One table for each, so that a name is read the same way whoever reads it and written the same way
whoever writes it. The tables that READ (:data:`WEEKDAYS`, :data:`MONTHS`, :data:`MONTHS_AFTER_DE`) have
folded keys, without accent and without case: fold a word (:func:`cogno_praxis.textfold.fold`) before
you look it up. The names as they are WRITTEN are :data:`WEEKDAY_NAMES` and :data:`MONTH_NAMES`, by
language and in order.

Words and numbers only. Whether a word of these tables is a date in a given sentence is a question for
whoever reads the sentence, and the scheduler's answer is in :mod:`cogno_praxis.scheduler.service`.
"""

from __future__ import annotations

import re

from cogno_praxis.textfold import fold

__all__ = ["MONTHS", "MONTHS_AFTER_DE", "MONTH_NAMES", "WEEKDAYS", "WEEKDAY_NAMES", "language"]

#: The weekdays as they are written, by language, in the order of ``date.weekday()``: Monday first.
WEEKDAY_NAMES: "dict[str, tuple[str, ...]]" = {
    "pt": ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado",
           "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
}

#: The months as they are written, by language, January first.
MONTH_NAMES: "dict[str, tuple[str, ...]]" = {
    "pt": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
           "outubro", "novembro", "dezembro"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
           "octubre", "noviembre", "diciembre"),
}

#: The name of a weekday, 0 (Monday) to 6. The Portuguese ones stand without «-feira», the way they are
#: said. Full names only: a short one («seg», «mon», «mar») is another word too often.
WEEKDAYS: "dict[str, int]" = {
    fold(name).removesuffix("-feira"): index
    for names in WEEKDAY_NAMES.values() for index, name in enumerate(names)
}

#: The name of a month, 1 to 12: the full names, and the short ones that are no everyday word.
MONTHS: "dict[str, int]" = {
    **{fold(name): number for names in MONTH_NAMES.values() for number, name in enumerate(names, start=1)},
    "setiembre": 9,
    "jan": 1, "ene": 1, "feb": 2, "fev": 2, "mar": 3, "abr": 4, "apr": 4, "mai": 5, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12, "dic": 12,
}

#: The short names that ARE everyday words («10 out of 10», «dez pessoas»). In a sentence they name a month
#: only after «de» or «del» («15 de out»); where the whole text is one month («out») they need nothing.
MONTHS_AFTER_DE: "dict[str, int]" = {"ago": 8, "set": 9, "out": 10, "dez": 12}


def language(value: object) -> str:
    """``pt``, ``en`` or ``es``, from any spelling of the language: ``es_MX``, ``es-419``, `` PT-br ``.

    Anything else is ``pt``, and so is an empty value."""
    family = re.split(r"[^a-z]", str(value or "").strip().lower(), maxsplit=1)[0]
    return family if family in MONTH_NAMES else "pt"
