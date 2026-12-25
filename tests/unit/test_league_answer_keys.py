"""``league.answer_keys``: a store without its answer keys, through every door it has.

Everything is invented. The document that is sealed is published to everybody, so only its title keeps it
away, and beside it there is always an ordinary one, which is the control.
"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass
from functools import partial

import pytest

from cogno_praxis.league.answer_keys import DOORS, AnswerKeySeal, a_model_is_reading, read_by_a_model
from cogno_praxis.league.exam_document import is_exam_title
from cogno_praxis.league.question_bank import is_bank_title
from tests.unit._league_documents import BANK, EXAM

KEY = "@@RIGHT@@"
IS_KEY = partial(is_exam_title, grammar=EXAM)
#: The title, in the ways a person types it.
TITLES = ("Example exam: tea", "example EXAM: tea", "  Éxample   exam : tea")


@dataclass(frozen=True)
class Doc:
    id: str
    title: object
    text: str = "an open text"


@dataclass(frozen=True)
class Hit:
    title: object
    text: str


@dataclass(frozen=True)
class Found:
    hits: "tuple[Hit, ...]" = ()
    degraded: "tuple[str, ...]" = ()


class Store:
    """A store that keeps its documents in order, ``chunks`` passages for each."""

    width = 8

    def __init__(self, *docs: Doc, chunks: int = 1) -> None:
        self.docs = {doc.id: doc for doc in docs}
        self.hits = tuple(Hit(doc.title, f"{doc.text} {n}") for doc in docs for n in range(chunks))
        self.asked: "list[tuple]" = []

    async def list_documents(self, owner):
        return list(self.docs.values())

    async def readable_documents(self, owner, *, profile):
        return list(self.docs.values()) if profile == "VISITOR" else []

    async def get_document(self, owner, document_id):
        self.asked.append(("get_document", owner, document_id))
        return self.docs.get(document_id)

    async def read_served(self, owner, document_id, *, profile, after=None):
        return self.docs.get(document_id)

    async def search(self, owner, *, profile, text, limit=5):
        self.asked.append(("search", limit))
        return Found(self.hits[:limit], ("one",))

    async def version_text(self, owner, document_id, *, version=None, page=None):
        self.asked.append(("version_text", document_id, version, page))
        return self.docs[document_id].text

    async def get_original(self, owner, document_id, *, version=None):
        self.asked.append(("get_original", document_id, version))
        return self.docs[document_id].text.encode()

    async def get_version(self, owner, document_id, version):
        self.asked.append(("get_version", document_id, version))
        return self.docs[document_id]

    async def delete_document(self, owner, document_id):
        return self.docs.pop(document_id) is not None

    async def chunks_near(self, owner, text):
        """A way to read this module has never heard of."""
        return [hit.text for hit in self.hits]


def shelf(title: object = TITLES[0], **how) -> Store:
    return Store(Doc("exam", title, KEY), Doc("manual", "Handbook"), **how)


async def through(store, document_id: str) -> "dict[str, object]":
    """What each door answers about one document."""
    found = await store.search("o", profile="VISITOR", text="tea", limit=5)
    doc = {"exam": KEY, "manual": "an open text"}[document_id]
    return {
        "list_documents": [d for d in await store.list_documents("o") if d.id == document_id],
        "readable_documents": [d for d in await store.readable_documents("o", profile="VISITOR")
                               if d.id == document_id],
        "get_document": await store.get_document("o", document_id),
        "read_served": await store.read_served("o", document_id, profile="VISITOR"),
        "search": [hit for hit in found.hits if doc in hit.text],
        "version_text": await store.version_text("o", document_id, version=1, page=2),
        "get_original": await store.get_original("o", document_id),
        "get_version": await store.get_version("o", document_id, 1)}


@pytest.mark.parametrize("title", TITLES)
async def test_no_door_opens_an_answer_key(title):
    store = shelf(title)
    seal = AnswerKeySeal(store, sealed=IS_KEY)
    of_exam, of_manual = await through(seal, "exam"), await through(seal, "manual")
    assert tuple(of_exam) == DOORS and not [door for door, answer in of_exam.items() if answer]
    assert all(of_manual.values()) and KEY not in repr(of_manual)
    assert not [call for call in store.asked if call[0] != "get_document" and "exam" in call]
    assert ("version_text", "manual", 1, 2) in store.asked and ("get_original", "manual", None) in store.asked


@pytest.mark.parametrize("door, given", [
    ("get_document", {}), ("read_served", {"profile": "VISITOR"}), ("version_text", {}), ("get_original", {}),
    ("get_version", {"version": 1})])
async def test_hidden_is_what_absent_is(door, given):
    ask = getattr(AnswerKeySeal(shelf(), sealed=IS_KEY), door)
    assert await ask("o", "exam", **given) is None and await ask("o", "gone", **given) is None
    assert await ask("o", "manual", **given) is not None


async def test_the_rule_may_seal_the_questions_of_the_rooms_too():
    store = Store(Doc("exam", TITLES[0], KEY), Doc("bank", "Example questions: tea", KEY), Doc("manual", "Handbook"))
    both = AnswerKeySeal(store, sealed=lambda title: IS_KEY(title) or is_bank_title(title, grammar=BANK))
    assert [d.id for d in await both.list_documents("o")] == ["manual"]
    assert [d.id for d in await AnswerKeySeal(store, sealed=IS_KEY).list_documents("o")] == ["bank", "manual"]


# ── what cannot be judged is hidden ──────────────────────────────────────────────────────────────────
def broken_rule(title):
    raise RuntimeError(title)


@pytest.mark.parametrize("sealed", [broken_rule, lambda title: None, lambda title: 0, lambda title: ""],
                         ids=["it_fails", "none", "zero", "empty"])
async def test_only_a_false_shows_a_document(sealed):
    seal = AnswerKeySeal(shelf("Handbook"), sealed=sealed)
    assert not any((await through(seal, "manual")).values())


@pytest.mark.parametrize("title", [None, 7, b"Handbook"], ids=repr)
async def test_a_document_without_a_title_is_hidden(title):
    seal = AnswerKeySeal(shelf(title), sealed=IS_KEY)
    assert not any((await through(seal, "exam")).values())


async def test_a_result_whose_passages_cannot_be_seen_is_not_handed_over():
    class Odd(Store):
        async def search(self, owner, *, profile, text, limit=5):
            return [KEY]

    with pytest.raises(AttributeError):
        await AnswerKeySeal(Odd(), sealed=IS_KEY).search("o", profile="VISITOR", text="tea")


# ── what goes through ────────────────────────────────────────────────────────────────────────────────
async def test_a_way_to_read_nobody_named_is_not_there():
    store = shelf()
    seal = AnswerKeySeal(store, sealed=IS_KEY, passes=("delete_document", "width"))
    assert await seal.delete_document("o", "manual") is True and seal.width == 8
    assert not hasattr(seal, "chunks_near") and not hasattr(seal, "docs")
    open_door = AnswerKeySeal(store, sealed=IS_KEY, when=lambda: False)
    assert not hasattr(open_door, "chunks_near") and not hasattr(open_door, "delete_document")
    with pytest.raises(AttributeError, match="chunks_near"):
        seal.chunks_near
    assert copy.copy(seal).width == 8


@pytest.mark.parametrize("given, error", [
    ({"passes": ("get_original",)}, ValueError), ({"passes": ("search",)}, ValueError),
    ({"passes": ("_inner",)}, ValueError), ({"passes": "width"}, ValueError), ({"passes": (7,)}, ValueError),
    ({"sealed": None}, TypeError), ({"sealed": "Example exam:"}, TypeError), ({"when": True}, TypeError),
    ({"when": False}, TypeError)], ids=str)
def test_a_seal_that_would_not_hold_is_not_made(given, error):
    with pytest.raises(error):
        AnswerKeySeal(shelf(), **{"sealed": IS_KEY, **given})


def test_the_rule_and_the_store_must_be_given():
    with pytest.raises(TypeError):
        AnswerKeySeal(shelf())


# ── while a model reads ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("answer, opens", [(False, True), (True, False), (None, False), (0, False), ("", False)],
                         ids=repr)
async def test_the_seal_opens_only_for_a_literal_false(answer, opens):
    seal = AnswerKeySeal(shelf(), sealed=IS_KEY, when=lambda: answer)
    seen = await through(seal, "exam")
    assert [bool(value) for value in seen.values()] == [opens] * len(DOORS)
    assert all((await through(seal, "manual")).values())


async def test_a_page_shows_a_person_what_it_hides_from_a_model():
    seal = AnswerKeySeal(shelf(), sealed=IS_KEY, when=a_model_is_reading)
    assert a_model_is_reading() is False and all((await through(seal, "exam")).values())
    with read_by_a_model():
        assert a_model_is_reading() is True and not any((await through(seal, "exam")).values())
        # A task made in the block is in it, and one made outside is not.
        assert await asyncio.create_task(seal.get_document("o", "exam")) is None
        with read_by_a_model():
            pass
        assert a_model_is_reading() is True
    assert a_model_is_reading() is False and await seal.get_document("o", "exam") is not None
    with pytest.raises(RuntimeError), read_by_a_model():
        raise RuntimeError
    assert a_model_is_reading() is False


async def test_two_readers_at_once_are_told_apart():
    seal, started = AnswerKeySeal(shelf(), sealed=IS_KEY, when=a_model_is_reading), asyncio.Event()

    async def a_model():
        with read_by_a_model():
            started.set()
            await asyncio.sleep(0)
            return await seal.get_document("o", "exam")

    async def a_person():
        await started.wait()
        return await seal.get_document("o", "exam")

    model, person = await asyncio.gather(a_model(), a_person())
    assert model is None and person.text == KEY


# ── the search ───────────────────────────────────────────────────────────────────────────────────────
async def test_an_answer_key_does_not_take_the_place_of_the_others():
    """It fills the first pages: the reader still gets a page of theirs, and the rest of the result."""
    store = shelf(chunks=30)
    found = await AnswerKeySeal(store, sealed=IS_KEY).search("o", profile="VISITOR", text="tea", limit=3)
    assert [hit.text for hit in found.hits] == [f"an open text {n}" for n in range(3)] and found.degraded == ("one",)
    assert store.asked == [("search", 3), ("search", 12), ("search", 48)]


async def test_a_page_that_is_full_is_not_asked_for_again():
    keys = [Doc(f"exam-{n}", TITLES[0], KEY) for n in range(3)]
    store = Store(*keys, Doc("manual", "Handbook"), chunks=3)
    found = await AnswerKeySeal(store, sealed=IS_KEY).search("o", profile="VISITOR", text="tea", limit=3)
    assert len(found.hits) == 3 and store.asked == [("search", 3), ("search", 12)]


async def test_a_search_ends_when_the_store_has_no_more():
    store = Store(Doc("exam", TITLES[0], KEY), chunks=7)
    found = await AnswerKeySeal(store, sealed=IS_KEY).search("o", profile="VISITOR", text="tea")
    assert found == Found((), ("one",)) and store.asked == [("search", 5), ("search", 20)]


async def test_a_page_with_no_answer_key_is_the_stores_own():
    class Ready(Store):
        page = Found((Hit("Handbook", "an open text"),) * 5)

        async def search(self, owner, *, profile, text, limit=5):
            return self.page

    assert await AnswerKeySeal(Ready(), sealed=IS_KEY).search("o", profile="VISITOR", text="tea") is Ready.page


async def test_a_store_that_never_ends_is_not_asked_for_ever():
    class Endless(Store):
        async def search(self, owner, *, profile, text, limit=5):
            self.asked.append(("search", limit))
            return Found((Hit(TITLES[0], KEY),) * limit + (Hit("Handbook", "an open text"),))

    store = Endless()
    found = await AnswerKeySeal(store, sealed=IS_KEY).search("o", profile="VISITOR", text="tea")
    assert [hit.title for hit in found.hits] == ["Handbook"]
    assert [ask for _search, ask in store.asked] == [5, 20, 80, 320, 1280, 5120, 10_000]


@pytest.mark.parametrize("limit", [0, -1])
async def test_a_page_of_nothing_is_nothing(limit):
    class Generous(Store):
        async def search(self, owner, *, profile, text, limit=5):
            return Found(self.hits)

    store = Generous(Doc("exam", TITLES[0], KEY), Doc("manual", "Handbook"), chunks=2)
    seal = AnswerKeySeal(store, sealed=IS_KEY)
    assert (await seal.search("o", profile="VISITOR", text="tea", limit=limit)).hits == ()


async def test_a_store_that_fails_is_heard():
    class Lost(Store):
        async def get_document(self, owner, document_id):
            raise ConnectionError

    seal = AnswerKeySeal(Lost(Doc("exam", TITLES[0], KEY)), sealed=IS_KEY)
    for door in ("get_document", "version_text", "get_original"):
        with pytest.raises(ConnectionError):
            await getattr(seal, door)("o", "exam")
