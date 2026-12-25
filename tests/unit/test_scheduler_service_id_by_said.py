"""``scheduler.catalog.service_id_by_said``: the service the contact NAMED, when the argument an
executor passed resolves nothing.

An executor that reads a translation passes «coloration» for «Coloração». The function answers the
catalog id only when the contact's own words name exactly one item; everything else leaves the
argument as it came. The reader of names is the caller's, so a small one is written here.
"""

from __future__ import annotations

import re
import unicodedata

import pytest

from cogno_praxis.scheduler.catalog import CatalogItem, resolve_item_token, service_id_by_said

CATALOG = (
    CatalogItem(item_id="service:coloracao", kind="service", name="Coloração",
                value_text="R$ 260,00", duration_minutes=120, all_hosts=True),
    CatalogItem(item_id="service:corte", kind="service", name="Corte",
                value_text="R$ 60,00", duration_minutes=30, all_hosts=True),
    CatalogItem(item_id="product:gel", kind="product", name="Gel Quirumba", value_text="R$ 9,00"))


def _words(text: str) -> "list[str]":
    flat = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"\w+", flat.casefold())


def written(text, names):
    """The members of ``names`` whose words are a run of words of ``text``."""
    hay = " " + " ".join(_words(text)) + " "
    return [n for n in names if _words(n) and " " + " ".join(_words(n)) + " " in hay]


def _never(_text, _names):
    raise AssertionError("the contact's words were read when nothing asked for them")


@pytest.mark.parametrize("sid", ["coloration", " coloration ", "colouring service", "hair colour"])
def test_the_one_item_the_contact_named_is_the_id(sid):
    assert resolve_item_token(sid, CATALOG) is None          # the control: it resolves nothing
    assert service_id_by_said(sid, CATALOG, "quanto custa a coloração?",
                              names_written_in=written) == "service:coloracao"


def test_a_product_named_is_its_own_id():
    assert service_id_by_said("hair gel", CATALOG, "e o gel quirumba?",
                              names_written_in=written) == "product:gel"


@pytest.mark.parametrize("said", ["a coloração e o corte", "bom dia", "escova", "colorações"])
def test_two_names_or_none_change_nothing(said):
    assert service_id_by_said("coloration", CATALOG, said, names_written_in=written) is None


@pytest.mark.parametrize("sid", ["service:coloracao", "Coloração", "coloracao", "CORTE"])
def test_an_argument_that_resolves_wins_and_the_words_are_not_read(sid):
    assert service_id_by_said(sid, CATALOG, "quero o corte", names_written_in=_never) is None


@pytest.mark.parametrize("sid,items,said", [
    ("", CATALOG, "coloração"), ("  ", CATALOG, "coloração"), (None, CATALOG, "coloração"),
    ("coloration", (), "coloração"), ("coloration", None, "coloração"),
    ("coloration", CATALOG, ""), ("coloration", CATALOG, None)])
def test_nothing_to_resolve_nothing_to_read(sid, items, said):
    assert service_id_by_said(sid, items, said, names_written_in=_never) is None


def test_two_items_of_one_name_are_two_and_an_item_with_no_id_is_none():
    twins = CATALOG + (CatalogItem(item_id="service:coloracao_2", kind="service",
                                   name="coloracao", duration_minutes=30, all_hosts=True),)
    assert service_id_by_said("coloration", twins, "a coloração", names_written_in=written) is None
    blank = (CatalogItem(item_id="", kind="service", name="Escova"),)
    assert service_id_by_said("brush", blank, "a escova", names_written_in=written) is None


@pytest.mark.parametrize("said", ["a escova", "Escova"])
def test_two_items_written_the_same_are_two_whatever_the_reader_answers(said):
    """A reader that answers each name ONCE cannot say there were two items of it: the catalog
    does. Neither is the one the contact named."""
    twins = CATALOG + (
        CatalogItem(item_id="service:escova", kind="service", name="Escova", duration_minutes=30),
        CatalogItem(item_id="product:escova", kind="product", name="Escova"))

    def distinct(text, names):
        return list(dict.fromkeys(written(text, names)))
    assert distinct(said, [i.name for i in twins]) == ["Escova"]
    for reader in (distinct, written):
        assert service_id_by_said("brush", twins, said, names_written_in=reader) is None
    # the control: with one of them, it is that one
    assert service_id_by_said("brush", twins[:-1], said,
                              names_written_in=distinct) == "service:escova"


def test_a_catalog_that_cannot_be_read_leaves_the_argument_alone():
    assert service_id_by_said("coloration", [object()], "a coloração",
                              names_written_in=_never) is None


def test_a_reader_that_answers_a_name_the_catalog_does_not_have_is_no_answer():
    assert service_id_by_said("coloration", CATALOG, "x",
                              names_written_in=lambda _t, _n: ["Somebody else"]) is None
