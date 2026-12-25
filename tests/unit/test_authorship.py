"""One rule says who recorded a row, and a blank id recorded nothing."""

from __future__ import annotations

import pytest

from cogno_praxis.authorship import caller_id, recorded_by
from cogno_praxis.companies.service import CompanyService
from cogno_praxis.companies.store import Company

BLANKS = ["", "   ", "\t\n", None]


@pytest.mark.parametrize("blank", BLANKS)
@pytest.mark.parametrize("author", ["", "   ", "emp-1"])
def test_a_blank_id_recorded_nothing(blank, author):
    assert caller_id(blank) == ""
    assert recorded_by(author, blank) is False


def test_an_id_recorded_its_own_rows_and_no_others():
    assert recorded_by("emp-1", "emp-1") is True
    assert recorded_by("emp-1", "emp-2") is False
    assert recorded_by("emp-1", "emp") is False             # whole values, never a prefix
    assert recorded_by("", "emp-1") is False                # an unrecorded author is nobody's either


@pytest.mark.parametrize("author", ["emp-1", "emp-1 ", " emp-1", "\temp-1\n"])
@pytest.mark.parametrize("caller", ["emp-1", "emp-1 ", " emp-1", "\temp-1\n"])
def test_the_blanks_around_an_id_are_not_the_id_on_either_side(author, caller):
    assert recorded_by(author, caller) is True


@pytest.mark.parametrize("author, caller", [("EMP-1", "emp-1"), ("emp-1", "EMP-1"),
                                            ("emp 1", "emp-1"), ("emp- 1", "emp-1")])
def test_nothing_else_about_an_id_is_folded(author, caller):
    assert recorded_by(author, caller) is False


@pytest.mark.parametrize("value", [0, 7, True, b"emp-1", ["emp-1"]], ids=repr)
def test_a_value_that_is_not_text_is_nobody(value):
    assert caller_id(value) == ""
    assert recorded_by(value, "emp-1") is False             # an author that is not text neither


@pytest.mark.parametrize("caller", [*BLANKS, "emp-1", " emp-1 ", "emp-2", "EMP-1"])
@pytest.mark.parametrize("author", ["", "   ", "emp-1", "emp-1 "])
def test_the_companies_vertical_reads_the_same_rule(author, caller):
    row = Company(company_id="acme", name="Acme", cnpj="", created_by_user_id=author)
    assert CompanyService._registered_by(row, caller) is recorded_by(author, caller)
