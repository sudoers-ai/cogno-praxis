"""Documents of questions for the tests, all invented, and a store that has them.

The texts are MARKERS: the right option and the reason carry words nothing else has (:data:`SECRETS`), so a
leak is a search. The words of the grammar are invented too.
"""

from __future__ import annotations

from types import SimpleNamespace

from cogno_praxis.league.question_bank import BankGrammar, QuestionLines

LINES = QuestionLines(course="Course", question="Question", answer="Answer", why=("Why", "Because"),
                      material="Reading", max_material=40)
BANK = BankGrammar(
    title="Example questions:", name_openings=("questions about", "questions on"),
    sections={"Ground floor": "beginner", "Upper floor": "junior", "Attic": "mid", "Roof": "senior"},
    level_words={"beginner": "ember", "junior": "spark", "mid": "flame", "senior": "blaze"},
    id_letters={"beginner": "G", "junior": "U", "mid": "A", "senior": "R"},
    lines=LINES, steps="Steps", extras="Extras")

COURSE = "tea_blending"
#: What only an answer has.
SECRETS = ("@@RIGHT@@", "@@WHY@@", "@@READING@@")
REFUSED = ("VISITOR", "ROOM")


def question(question_id: str, item: str = "step 1", *, right: str = "C", statement: str = "",
             lines: "tuple[str, ...]" = ()) -> str:
    """One question of a bank. ``lines`` takes the place of what comes after its header."""
    body = lines or (
        f"Question: {statement or f'What is {question_id}?'}",
        *(f"- {x}) {'@@RIGHT@@ ' if x == right else ''}option {x} of {question_id}" for x in "ABCD"),
        f"Answer: {right}", f"Why: @@WHY@@ {question_id}", f"Reading: @@READING@@ {question_id}")
    return "\n".join([f"### {question_id} · {item}", "", *body]) + "\n\n"


def bank_text(*questions: str, course: str = COURSE, head: str = "", section: str = "Ground floor") -> str:
    return f"# Example\n\nCourse: {course}\n{head}\n## {section}\n\n" + "".join(questions)


def document(title: object, *, id: str = "d1", version: "object" = 3, profiles: object = ("TEAM",)):
    return SimpleNamespace(id=id, title=title, profiles=profiles, active=SimpleNamespace(version=version))


class Shelf:
    """A store of documents: what it was asked is in ``asked``. ``broken`` is what it answers instead."""

    def __init__(self, *documents, **broken) -> None:
        self.documents = [doc for doc, _text in documents]
        self.bytes = {(doc.id, doc.active.version): text.encode() if isinstance(text, str) else text
                      for doc, text in documents if doc.active is not None}
        self.broken = broken
        self.asked: "list[tuple]" = []

    def _answer(self, op: str, given: object) -> object:
        answer = self.broken.get(op, given)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def list_documents(self, owner):
        self.asked.append((owner,))
        return self._answer("list_documents", list(self.documents))

    async def get_original(self, owner, document_id, *, version=None):
        self.asked.append((owner, document_id, version))
        return self._answer("get_original", self.bytes.get((document_id, version)))


class Heard(list):
    """An ``events`` hook that keeps what it was told."""

    def __call__(self, what, fields) -> None:
        self.append((what, dict(fields)))

    def of(self, what: str) -> "list[dict]":
        return [fields for said, fields in self if said == what]


def owner(scope: str, persona: str) -> str:
    return f"{scope}:{persona}"
