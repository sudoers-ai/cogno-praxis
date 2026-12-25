"""An answer key is not there for a model, whoever its labels say may read it.

The document of an exam sits in the same store as every other document of a company, because that is where a
team writes one and publishes it. Its answers have to reach the loader of
:mod:`cogno_praxis.league.exam_document` and the page of whoever manages it, and nobody else.
:class:`AnswerKeySeal` wraps such a store and answers as if those documents were not in it::

    from functools import partial
    from cogno_praxis.league.answer_keys import AnswerKeySeal, a_model_is_reading
    from cogno_praxis.league.exam_document import is_exam_title

    is_key = partial(is_exam_title, grammar=GRAMMAR)
    for_a_turn = AnswerKeySeal(store, sealed=is_key)
    for_the_routes = AnswerKeySeal(store, sealed=is_key, when=a_model_is_reading, passes=WRITES)

* **Every door is closed**: the lists, the search, the text and the ORIGINAL BYTES of a document asked for by
  its id. The last two are how a file is read whole or attached to a message.
* **Hidden is the same as absent.** A reader gets what it gets for a document that does not exist, so the
  answer does not say there is an exam.
* **What cannot be judged is hidden**: a document without a title, or a rule that fails.
* **A method this module does not know is not there.** A store grows new ways to read, and one of them must
  not be open because nobody closed it. ``passes`` names the ones that go through.

It is the READ side, and does not look at who a document is published to. Refusing to publish an answer key to
the people who are asked is the application's, where a document is written.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import Any, Optional

__all__ = ["DOORS", "AnswerKeySeal", "read_by_a_model", "a_model_is_reading"]

#: The reads that are answered here. None of them can be in ``passes``.
DOORS = ("list_documents", "readable_documents", "get_document", "read_served", "search",
         "version_text", "get_original", "get_version")
#: How far a search is widened for the passages of an answer key that took the places of others.
_WIDEST = 10_000

_FOR_A_MODEL: "ContextVar[bool]" = ContextVar("answer_keys_read_by_a_model", default=False)


@contextmanager
def read_by_a_model() -> "Iterator[None]":
    """Mark what is read inside the block, in this task, as read by a MODEL. For an application whose people
    and whose agents go through the same routes: open it around the agent's call."""
    token = _FOR_A_MODEL.set(True)
    try:
        yield
    finally:
        _FOR_A_MODEL.reset(token)


def a_model_is_reading() -> bool:
    """Whether the read under way is inside :func:`read_by_a_model`."""
    return _FOR_A_MODEL.get()


class AnswerKeySeal:
    """``inner`` without the documents whose title ``sealed`` says are answer keys.

    ``sealed(title)`` has no default: ``partial(is_exam_title, grammar=...)`` seals the exams, and a rule that
    also asks :func:`~cogno_praxis.league.question_bank.is_bank_title` seals the questions of the rooms too.
    Only the literal ``False`` shows a document.

    ``when`` opens the seal: while it answers the literal ``False``, everything is read as it is, answer keys
    included. It is for a door that people use too, with :func:`a_model_is_reading`. Leave it out wherever a
    model is the reader, and the seal is always closed.

    ``passes`` are the names of ``inner`` that go through as they are: its writes. A read that is named there
    is open to everybody, answer keys included."""

    def __init__(self, inner: Any, *, sealed: "Callable[[str], bool]",
                 when: "Optional[Callable[[], bool]]" = None, passes: "Collection[str]" = ()) -> None:
        if not callable(sealed) or not (when is None or callable(when)):
            raise TypeError("sealed and when must be callable")
        if isinstance(passes, (str, bytes)) or any(
                not isinstance(name, str) or name.startswith("_") or name in DOORS for name in passes):
            raise ValueError("passes")
        self._inner = inner
        self._sealed = sealed
        self._when = when
        self._passes = frozenset(passes)

    def __getattr__(self, name: str) -> Any:
        # Python asks here for what the class does not have. A private name would come back here for ever on a
        # copy that has no attributes yet.
        if name.startswith("_") or name not in self._passes:
            raise AttributeError(f"{type(self).__name__} does not let {name!r} through")
        return getattr(self._inner, name)

    def _is_open(self) -> bool:
        return self._when is not None and self._when() is False

    def _hides(self, document: Any) -> bool:
        """Whether a document, or what stands for one, is hidden. ``None`` is."""
        title = getattr(document, "title", None)
        if not isinstance(title, str):
            return True
        try:
            return self._sealed(title) is not False
        except Exception:
            return True

    async def _hidden(self, owner_key: str, document_id: str) -> bool:
        """Whether the document with this id is hidden from the read under way. One that is not there is."""
        return not self._is_open() and self._hides(await self._inner.get_document(owner_key, document_id))

    async def list_documents(self, owner_key: str) -> "list[Any]":
        return self._shown(await self._inner.list_documents(owner_key))

    async def readable_documents(self, owner_key: str, *, profile: str) -> "list[Any]":
        return self._shown(await self._inner.readable_documents(owner_key, profile=profile))

    def _shown(self, documents: "list[Any]") -> "list[Any]":
        return documents if self._is_open() else [one for one in documents if not self._hides(one)]

    async def get_document(self, owner_key: str, document_id: str) -> Any:
        document = await self._inner.get_document(owner_key, document_id)
        return document if self._is_open() or not self._hides(document) else None

    async def read_served(self, owner_key: str, document_id: str, **how: Any) -> Any:
        served = await self._inner.read_served(owner_key, document_id, **how)
        return served if self._is_open() or not self._hides(served) else None

    async def version_text(self, owner_key: str, document_id: str, **how: Any) -> Any:
        if await self._hidden(owner_key, document_id):
            return None
        return await self._inner.version_text(owner_key, document_id, **how)

    async def get_original(self, owner_key: str, document_id: str, **how: Any) -> Any:
        if await self._hidden(owner_key, document_id):
            return None
        return await self._inner.get_original(owner_key, document_id, **how)

    async def get_version(self, owner_key: str, document_id: str, version: int) -> Any:
        if await self._hidden(owner_key, document_id):
            return None
        return await self._inner.get_version(owner_key, document_id, version)

    async def search(self, owner_key: str, *, limit: int = 5, **how: Any) -> Any:
        """The search of ``inner``, less the passages of an answer key. They would take the places of passages
        the reader may have, so a page that held one is asked for again, wider, until it is full or the store
        has no more. The result is a dataclass with ``hits``, each with the ``title`` of its document."""
        ask = limit
        while True:
            found = await self._inner.search(owner_key, limit=ask, **how)
            if self._is_open():
                return found
            hits = tuple(found.hits)
            kept = tuple(hit for hit in hits if not self._hides(hit))
            if len(kept) == len(hits):
                return found
            if len(kept) >= limit or len(hits) < ask or ask >= _WIDEST:
                return replace(found, hits=kept[:max(limit, 0)])
            ask = min(ask * 4, _WIDEST)
