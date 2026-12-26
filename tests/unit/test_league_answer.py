"""``league.answer``: the letter that closes a question, its codes, and the one private message that explains
it. Every hero, contact, course, number and document is invented."""

from __future__ import annotations

import asyncio
import json

import pytest

from cogno_praxis.league import answer
from cogno_praxis.league import delivery as D
from cogno_praxis.league.book import hero_account
from cogno_praxis.league.keys import CreditKind, make_credit_code, read_badge_code, read_credit_code
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.question_bank import QuestionBanks
from cogno_praxis.league.tokens import CREDIT, REASON_QUESTION, REASON_WORK, InMemoryTokenStore
from tests.unit._league_delivery import COURSE, NAME, NO_QUESTIONS, ROOM, Pocket, Rig, a_bank
from tests.unit._league_documents import bank_text, question
from tests.unit._league_doubles import CONTACT, HERO, SCOPE, Clock, Purse
from tests.unit._league_marker import says

PRIVATE = D.PRIVATE_ROOM
TRY_AGAIN = says("delivery.try_again")
#: What only the member may read of a question that is closed.
ANSWER = ("@@RIGHT@@", "@@WHY@@", "@@READING@@")


async def asked(*levels: str, room: str = ROOM, code: "dict | None" = None, **more) -> Rig:
    """A member with a question open."""
    rig = Rig(**more)
    for level in levels or ("beginner",):
        await rig.opens(level)
    await rig.delivers(room=room, **(code or {}))
    return rig


async def codes(rig: Rig) -> "dict[tuple[str, str], str]":
    """The code of each credit, as the text of a reply has it."""
    out = {}
    for row in await rig.credits():
        kind = CreditKind.WORK if row.reason == REASON_WORK else CreditKind.QUESTION
        out[row.reason, row.level] = make_credit_code(
            hero=row.hero, discipline_id=row.course, level=row.level, kind=kind, value=row.value,
            number=row.number)
    return out


def explained(rig: Rig, question: str, level: str = "beginner") -> str:
    known = rig.bank.explain(question)
    return "\n\n".join([
        says("delivery.explain", name=NAME, course="Tea blending", level=f"<level {level}>"), known.statement,
        says("delivery.explain_right", option=known.right_option),
        says("delivery.explain_why", reason=known.why),
        says("delivery.explain_material", material=known.material), says("delivery.explain_end")])


# ── right ────────────────────────────────────────────────────────────────────────────────────────────

async def test_the_right_letter_credits_the_work_of_every_level_and_the_question():
    rig = await asked("beginner", "senior", code={"steps": ("1", "2"), "calls": ("s1",)})
    question = rig.pocket.open["pid"]
    reply = await rig.answers(right=True)
    code = await codes(rig)
    assert reply == D.Reply("\n\n".join([
        says("delivery.right", name=NAME),
        says("delivery.work_block", level="<level beginner>", coins="100",
             code=code[REASON_WORK, "beginner"]),
        says("delivery.work_block", level="<level senior>", coins="210", code=code[REASON_WORK, "senior"]),
        says("delivery.question_block", coins="84", code=code[REASON_QUESTION, "senior"]),
        says("delivery.private_sent_right")]), Delivery.DELIVERED)
    assert rig.outbox.sent == [(SCOPE, CONTACT, explained(rig, question, "senior"))]
    read = read_credit_code(code[REASON_QUESTION, "senior"])
    assert (read.email_token, read.value, read.level) == (HERO, 84, "senior")
    assert rig.heard[-2:] == [("delivery_private", {"scope": SCOPE, "delivery": "delivered"}),
                              ("answer", {"scope": SCOPE, "result": "right", "attempt": 1})]
    assert rig.pocket.blob is None


async def test_the_letter_is_the_one_the_question_was_asked_with():
    """The document of the course changed after the question was asked: the coins are not affected."""
    rig = await asked()
    letter = rig.pocket.open["letra"]
    rig.banks = QuestionBanks({COURSE: a_bank(NO_QUESTIONS)})
    reply = await rig.says(letter)
    assert reply.text.startswith("<delivery.right ") and reply.private is None
    assert reply.text.endswith(says("delivery.private_failed")) and rig.outbox.sent == []


async def test_a_second_try_is_worth_less_and_brings_a_badge_once():
    rig = await asked()
    second = await rig.answers(right=False)
    question = rig.bank.by_id(rig.pocket.open["pid"])
    options = rig.bank.shuffle(question, HERO, attempt=2).options
    assert second == D.Reply("\n\n".join([
        says("delivery.second_question"), question.statement,
        "\n".join(f"{x}) {option}" for x, option in zip("ABCD", options)),
        says("delivery.how_to_answer_again")]))
    assert await rig.credits() == [] and rig.pocket.open["tentativa"] == 2
    reply = await rig.answers(right=True)
    ((badge,), (credit,)) = await rig.tokens.badges_of(SCOPE, HERO), await rig.credits(REASON_QUESTION)
    assert (credit.value, badge.value) == (5, 3)
    code = reply.text.partition("<badge.second_try code=")[2].partition(">")[0]
    assert read_badge_code(code).number == badge.number and rig.results("answer") == ["wrong", "right"]
    await rig.opens("junior")
    await rig.delivers(calls=("j1",))
    await rig.answers(right=False)
    assert "badge" not in (await rig.answers(right=True)).text


async def test_the_second_question_is_another_one_of_the_same_level_with_the_time_that_was_left():
    rig = await asked("beginner", "junior", code={"calls": ("j1",)})
    before = rig.pocket.open
    rig.clock.pass_(minutes=50)
    await rig.answers(right=False)
    after = rig.pocket.open
    assert (before["pid"], after["pid"], after["ids"]) == ("U-1", "U-2", ["U-1", "U-2"])
    assert after["ate"] == before["ate"] and rig.pocket.ttl == 40 * 60 + 864_000
    assert after["letra"] == rig.bank.shuffle(rig.bank.by_id("U-2"), HERO, attempt=2).right_letter
    assert rig.heard[-1] == ("answer", {"scope": SCOPE, "result": "wrong", "attempt": 1})
    changed = {"pid", "ids", "letra", "tentativa"}
    assert {key: after[key] for key in after if key not in changed} == {
        key: before[key] for key in before if key not in changed}


async def test_the_second_question_is_chosen_for_the_second_try_and_about_what_they_did():
    many = bank_text(*(question(f"G-{n}", "step 1" if n < 7 else "step 2") for n in range(1, 13)),
                     head="Steps: 1, 2, 3, 4\nExtras: 4\n")
    for hero in range(700, 712):
        rig = await asked(hero=hero, document=many, code={"steps": ("1",)})
        first = rig.pocket.open["pid"]
        await rig.answers(right=False)
        said = {"avoid_ids": (first,), "done_items": ("step 1",)}
        assert rig.pocket.open["pid"] == rig.bank.pick("beginner", hero, attempt=2, **said).id


async def test_a_question_written_before_it_said_where_is_from_here():
    for room in ({}, {"sala": ""}, {"sala": None}):
        rig = await asked()
        before = {key: value for key, value in rig.pocket.open.items() if key != "sala"}
        rig.pocket.blob = json.dumps({**before, **room})
        await rig.answers(right=False)
        assert rig.pocket.open["sala"] == ROOM


async def test_a_question_of_one_coin_is_credited_and_one_of_none_is_not():
    rig = await asked()
    rig.pocket.blob = json.dumps({**rig.pocket.open, "taxa": 2})
    reply = await rig.answers(right=True)
    code = (await codes(rig))[REASON_QUESTION, "beginner"]
    assert says("delivery.question_block", coins="1", code=code) in reply.text
    rig = await asked()
    rig.pocket.blob = json.dumps({**rig.pocket.open, "taxa": 1})
    reply = await rig.answers(right=True)
    assert "question_block" not in reply.text and list(await codes(rig)) == [(REASON_WORK, "beginner")]
    assert reply.text.startswith("<delivery.right ")


async def test_a_question_without_a_reason_or_something_to_read_is_explained_without_them():
    bare = bank_text(question("G-1", lines=(
        "Question: What is G-1?", *(f"- {x}) option {x}" for x in "ABCD"), "Answer: B")),
        head="Steps: 1, 2, 3, 4\nExtras: 4\n")
    rig = await asked(document=bare)
    await rig.answers(right=True)
    assert rig.outbox.texts == ["\n\n".join([
        says("delivery.explain", name=NAME, course="Tea blending", level="<level beginner>"), "What is G-1?",
        says("delivery.explain_right", option="option B"), says("delivery.explain_end")])]


# ── wrong ────────────────────────────────────────────────────────────────────────────────────────────

async def test_two_wrong_letters_credit_the_work_alone():
    rig = await asked()
    await rig.answers(right=False)
    question = rig.pocket.open["pid"]
    reply = await rig.answers(right=False)
    assert reply == D.Reply("\n\n".join([
        says("delivery.wrong", name=NAME),
        says("delivery.work_block", level="<level beginner>", coins="150",
             code=(await codes(rig))[REASON_WORK, "beginner"]),
        says("delivery.private_sent_wrong")]), Delivery.DELIVERED)
    assert rig.outbox.texts == [explained(rig, question)] and len(await rig.credits()) == 1
    assert (await rig.credits())[0].complete is True
    assert rig.heard[-1] == ("answer", {"scope": SCOPE, "result": "wrong", "attempt": 2})


async def test_with_no_other_question_the_first_wrong_letter_closes_it():
    """The level has a question no more: the document changed while it was open."""
    rig = await asked()
    rig.banks = QuestionBanks({COURSE: a_bank(NO_QUESTIONS)})
    reply = await rig.answers(right=False)
    assert reply.text.startswith("<delivery.wrong ") and rig.results("answer") == ["wrong"]
    assert reply.private is None and [row.reason for row in await rig.credits()] == [REASON_WORK]


async def test_a_missed_question_is_not_asked_in_the_next_delivery():
    rig = await asked(code={"steps": ("1",)})
    await rig.answers(right=False)
    seen = rig.pocket.open["ids"]
    await rig.answers(right=False)
    assert rig.pocket.open == {"fechada": True, "hero": HERO, "curso": COURSE, "ids": seen,
                               "ate": rig.clock.at.timestamp() + 864_000}
    assert rig.pocket.ttl == 864_000
    assert (await rig.says("b")).text == says("delivery.no_question_open")
    assert await rig.says("hello") == D.Reply(None)                 # the mark is no question, and stays
    rig.clock.pass_(days=3)
    await rig.delivers(steps=("1", "2"))
    assert rig.pocket.open["pid"] not in seen and rig.pocket.open["tentativa"] == 1


async def test_a_missed_question_of_the_first_hero_of_all_is_not_asked_again_either():
    rig = Rig(hero=1)
    await rig.opens()
    await rig.delivers(steps=("1",))
    await rig.answers(right=False)
    seen = rig.pocket.open["ids"]
    await rig.answers(right=False)
    await rig.delivers(steps=("1", "2"))
    assert rig.pocket.open["pid"] not in seen and set(seen) < set(rig.pocket.open["ids"])


class Expires(Pocket):
    """A store that forgets a document when its time is over, by the clock of the conversation."""

    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self.clock, self.ends = clock, 0.0

    async def save(self, blob: str, *, ttl_s: int) -> None:
        await super().save(blob, ttl_s=ttl_s)
        self.ends = self.clock().timestamp() + ttl_s

    async def take(self) -> "str | None":
        if self.clock().timestamp() >= self.ends:
            self.blob = None
        return await super().take()


async def let_it_expire(*, missed: bool, **more) -> Rig:
    """A member whose question, the first or the second, was left without an answer for its whole time."""
    rig = await asked(**more)
    rig.pocket = Expires(rig.clock)
    await rig.delivers()
    if missed:
        await rig.answers(right=False)
    rig.clock.pass_(seconds=5_400)
    return rig


async def test_a_second_try_that_expired_is_still_a_second_try():
    rig = await let_it_expire(missed=True)
    second = rig.pocket.open
    for _ in range(3):                                      # however many times they let it go by
        await rig.delivers()
        again = rig.pocket.open
        assert (again["tentativa"], again["pid"], again["ids"]) == (2, second["pid"], second["ids"])
        assert again["ate"] == rig.clock.at.timestamp() + 5_400
        rig.clock.pass_(hours=20)
    await rig.delivers()
    await rig.answers(right=True)
    assert [row.value for row in await rig.credits(REASON_QUESTION)] == [5]
    assert [badge.value for badge in await rig.tokens.badges_of(SCOPE, HERO)] == [3]


async def test_a_second_try_that_expired_is_no_open_question():
    rig = await let_it_expire(missed=True)
    letter = rig.pocket.open["letra"]
    for _ in range(2):
        assert (await rig.says(letter)).text == says("delivery.no_question_open")
        assert await rig.says("hello") == await rig.says(letter, room=PRIVATE) == D.Reply(None)
    assert await rig.credits() == []
    await rig.delivers()
    assert rig.pocket.open["tentativa"] == 2


async def test_the_try_is_remembered_as_long_as_a_missed_question_and_no_longer():
    for seconds, tentative in ((863_999, 2), (864_000, 1)):
        rig = await let_it_expire(missed=True)
        await rig.says("hello")                             # looking at it gives it no more time
        rig.clock.pass_(seconds=seconds)
        await rig.delivers()
        assert rig.pocket.open["tentativa"] == tentative


async def test_a_first_try_that_expired_is_a_first_one_again():
    rig = await let_it_expire(missed=False)
    assert (await rig.says(rig.pocket.open["letra"])).text == says("delivery.no_question_open")
    await rig.delivers()
    await rig.answers(right=True)
    assert [row.value for row in await rig.credits(REASON_QUESTION)] == [20]


async def test_a_second_try_that_expired_is_a_first_one_at_another_level():
    rig = await let_it_expire(missed=True)
    await rig.opens("junior")
    await rig.delivers(calls=("j1",))
    assert (rig.pocket.open["nivel"], rig.pocket.open["tentativa"]) == ("junior", 1)
    rig = await let_it_expire(missed=True)
    rig.clock.pass_(minutes=-1)                             # and while its time runs it is still the second
    await rig.opens("junior")
    await rig.delivers(calls=("j1",))
    assert (rig.pocket.open["nivel"], rig.pocket.open["tentativa"]) == ("junior", 2)


async def test_a_second_try_that_expired_is_not_asked_when_the_round_is_over():
    rig = await let_it_expire(missed=True, quota=1)
    rig.clock.pass_(days=12)
    rig.pocket.ends += 1e9
    assert (await rig.delivers()).text.startswith("<delivery.work_round_over ")


async def test_a_second_question_that_left_the_document_is_another_one_and_still_a_second_try():
    rig = await let_it_expire(missed=True)
    seen = rig.pocket.open["ids"]
    rig.pocket.blob = json.dumps({**rig.pocket.open, "pid": "gone"})
    await rig.delivers()
    assert rig.pocket.open["tentativa"] == 2 and rig.pocket.open["pid"] not in seen


@pytest.mark.parametrize("other", [
    {"hero": HERO + 1}, {"curso": "kites"}, {"fechada": "yes"}, {"ids": "G-1"},
], ids=lambda other: next(iter(other)))
async def test_the_mark_of_somebody_else_says_nothing_of_this_member(other):
    rig = Rig()
    await rig.opens()
    rig.pocket.blob = json.dumps({"fechada": True, "hero": HERO, "curso": COURSE,
                                  "ids": ["G-1", "G-2", "G-3"], "ate": 1.95e9, **other})
    await rig.delivers()
    assert len(rig.pocket.open["ids"]) == 1


async def test_a_mark_that_cannot_be_kept_costs_nobody_their_codes():
    rig = await asked()
    await rig.answers(right=False)
    rig.pocket.broken = {"save"}
    assert (await rig.answers(right=False)).text.startswith("<delivery.wrong ")
    assert rig.heard[-1] == ("seen_not_kept", {"scope": SCOPE, "error": "ConnectionError"})


# ── once, and to one person ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, became", [
    (Delivery.REFUSED, Delivery.REFUSED), (Delivery.UNSURE, Delivery.UNSURE), (True, Delivery.UNSURE),
    (None, Delivery.UNSURE), (ConnectionError(CONTACT), Delivery.UNSURE),
], ids=["refused", "unsure", "a_bool", "nothing", "raises"])
async def test_an_explanation_not_known_to_have_arrived_is_said_and_never_sent_again(answer, became):
    rig = await asked(answers=(answer, Delivery.DELIVERED))
    letter = rig.pocket.open["letra"]
    reply = await rig.says(letter)
    assert reply.private is became and reply.text.endswith(says("delivery.private_failed"))
    assert "CREDITO-" in reply.text and rig.heard.of("delivery_private") == [
        {"scope": SCOPE, "delivery": became.value}]
    await rig.says(letter)
    await rig.delivers()
    assert len(rig.outbox.sent) == 1


async def test_the_question_is_taken_and_the_coins_recorded_before_anything_is_sent():
    seen = []
    rig = await asked()
    send = rig.outbox.to_contact

    async def looks(scope, contact, text):
        seen.append((rig.pocket.blob, len(await rig.credits())))
        return await send(scope, contact, text)
    rig.outbox.to_contact = looks
    await rig.answers(right=True)
    assert seen == [(None, 2)]


async def test_a_letter_that_arrives_while_the_explanation_goes_out_sends_no_other():
    rig = await asked()
    letter, replies = rig.pocket.open["letra"], []
    send = rig.outbox.to_contact

    async def slow(scope, contact, text):
        replies.append(await rig.says(letter))
        return await send(scope, contact, text)
    rig.outbox.to_contact = slow
    await rig.says(letter)
    assert [reply.text for reply in replies] == [says("delivery.no_question_open")]
    assert len(rig.outbox.sent) == 1 and len(await rig.credits()) == 2


async def test_two_wrong_letters_at_once_are_one_try():
    rig = await asked()
    wrong = "ABCD"["ABCD".index(rig.pocket.open["letra"]) - 1]
    replies = await asyncio.gather(rig.says(wrong), rig.says(wrong))
    assert [reply.text.split()[0] for reply in replies] == [
        "<delivery.second_question>", "<delivery.no_question_open>"]
    assert rig.outbox.sent == [] and await rig.credits() == [] and rig.pocket.open["tentativa"] == 2


async def test_of_the_answer_a_room_reads_nothing_and_only_the_member_is_written_to():
    rig = await asked("beginner", "junior", code={"calls": ("j1",)})
    room = [(await rig.answers(right=False)).text, (await rig.answers(right=True)).text]
    said = "\n".join(room) + repr(rig.heard)
    assert "@@WHY@@" not in said and "@@READING@@" not in said and "delivery.explain" not in said
    assert "@@RIGHT@@" not in room[1]                      # the first is a question, with all of its options
    ((scope, contact, text),) = rig.outbox.sent
    assert (scope, contact) == (SCOPE, CONTACT) and all(secret in text for secret in ANSWER)


async def test_members_who_answer_at_the_same_time_are_each_graded_by_their_own_question():
    tokens = InMemoryTokenStore(max_extras=1, now=Clock())
    first = Rig(tokens=tokens)
    await first.opens()
    rigs = [Rig(tokens=tokens, hero=1_000 + n, contact=f"contact-{n}") for n in range(20)]
    for rig in rigs:
        rig.openings = first.openings
    await asyncio.gather(*(rig.delivers() for rig in rigs))
    await asyncio.gather(*(rig.answers(right=n % 2 == 0) for n, rig in enumerate(rigs)))
    for n, rig in enumerate(rigs):
        rows = await rig.credits()
        assert len(rows) == (2 if n % 2 == 0 else 0) and {row.contact for row in rows} <= {f"contact-{n}"}
        assert [contact for _scope, contact, _text in rig.outbox.sent] == ([f"contact-{n}"] if rows else [])


# ── in private ───────────────────────────────────────────────────────────────────────────────────────

async def test_in_private_the_explanation_closes_the_reply_and_nothing_is_sent():
    rig = await asked(room=PRIVATE)
    question = rig.pocket.open["pid"]
    reply = await rig.answers(right=True, room=PRIVATE)
    assert reply.private is None and reply.text.endswith("\n\n" + explained(rig, question))
    assert "delivery.private_" not in reply.text and rig.outbox.sent == []
    assert (await rig.credits(REASON_QUESTION))[0].value == 15


async def test_the_second_question_in_private_says_what_it_would_be_worth_in_the_room():
    rig = await asked("junior", room=PRIVATE, code={"calls": ("j1",)})
    reply = await rig.answers(right=False, room=PRIVATE)
    assert reply.text.endswith("\n\n" + says("delivery.room_pays_more", here="7", room="9"))


# ── what fails ───────────────────────────────────────────────────────────────────────────────────────

async def test_with_the_questions_unreadable_a_wrong_letter_costs_no_try():
    rig = await asked()
    before = rig.pocket.blob
    rig.banks_down()
    rig.clock.pass_(minutes=30)
    assert (await rig.answers(right=False)).text == TRY_AGAIN
    assert rig.pocket.blob == before and rig.pocket.ttl == 60 * 60
    assert rig.heard[-1] == ("answer", {"scope": SCOPE, "result": "not_graded", "attempt": 1})
    assert await rig.credits() == []
    right = await rig.answers(right=True)                  # the coins do not need the questions
    assert "question_block" in right.text and right.text.endswith(says("delivery.private_failed"))
    assert right.private is None and rig.outbox.sent == []


async def test_with_the_questions_unreadable_the_last_wrong_letter_still_credits_the_work():
    rig = await asked()
    await rig.answers(right=False)
    rig.banks_down()
    assert (await rig.answers(right=False)).text.startswith("<delivery.wrong ")
    assert [row.reason for row in await rig.credits()] == [REASON_WORK]


@pytest.mark.parametrize("blob", ["{", "[]", '{"hero": 7}'], ids=["torn", "a_list", "half"])
async def test_a_question_that_cannot_be_read_grades_nothing(blob):
    rig = Rig()
    rig.pocket.blob = blob
    assert (await rig.says("b")).text == TRY_AGAIN and rig.pocket.blob is None
    assert rig.heard == [("answer", {"scope": SCOPE, "result": "unreadable", "attempt": 0})]


async def test_what_fails_after_the_coins_leaves_a_line_unsaid_and_no_more():
    class NoBadges(InMemoryTokenStore):
        async def badges_of(self, scope, hero):
            raise ConnectionError(f"no route for {CONTACT}")
    rig = await asked(tokens=NoBadges(max_extras=1, now=Clock()), code={"referred": 777})
    await rig.answers(right=False)
    reply = await rig.answers(right=True)
    assert "question_block" in reply.text and "badge" not in reply.text
    assert rig.heard.of("badge_failed") == [{"scope": SCOPE, "error": "ConnectionError"}] * 2
    assert (await rig.delivers()).text.startswith("<delivery.already_many ")
    assert len(rig.heard.of("badge_failed")) == 3


async def test_a_credit_that_cannot_be_recorded_is_told_and_the_delivery_can_be_pasted_again():
    class Down(InMemoryTokenStore):
        down = False

        async def issue(self, token):
            if self.down:
                raise ConnectionError(f"no route for {CONTACT}")
            return await super().issue(token)
    rig = await asked(tokens=Down(max_extras=1, now=Clock()))
    rig.tokens.down = True
    assert (await rig.answers(right=True)).text == TRY_AGAIN and rig.outbox.sent == []
    rig.tokens.down = False
    await rig.delivers()
    await rig.answers(right=False)
    seen = rig.pocket.open["ids"]
    rig.tokens.down = True
    assert (await rig.answers(right=False)).text == TRY_AGAIN and rig.pocket.open["ids"] == seen
    rig.tokens.down = False
    await rig.delivers()                                   # and it does not ask what they have read
    assert rig.pocket.open["pid"] not in seen
    await rig.answers(right=True)
    assert len(await rig.credits()) == 2 and len(rig.outbox.sent) == 1


class FailsAt(InMemoryTokenStore):
    """A store that is down for ONE credit, the ``at``-th it is asked for, and answers all the others."""

    at = 0

    async def issue(self, token):
        if token.kind == CREDIT:
            self.at -= 1
            if self.at == 0:
                raise ConnectionError(f"no route for {CONTACT}")
        return await super().issue(token)


async def held(rig: Rig) -> "tuple[list[tuple[str, str, int, bool]], list[int], list[int]]":
    """The credits of the member and the badges of both, whatever the order they came in."""
    return (sorted((row.reason, row.level, row.value, row.complete) for row in await rig.credits()),
            [row.value for row in await rig.tokens.badges_of(SCOPE, HERO)],
            [row.value for row in await rig.tokens.badges_of(SCOPE, 777)])


@pytest.mark.parametrize("missed, at", [(False, 1), (False, 2), (False, 3), (True, 2), (True, 3)])
async def test_a_store_that_fails_between_two_credits_loses_none_of_them(missed, at):
    """The member answers, reads «try again» and pastes the delivery again, as they are told to."""
    async def answers(rig: Rig) -> None:
        if missed:
            await rig.answers(right=False)
        rig.tokens.at = at if rig is broken else 0
        await rig.answers(right=True)
    rigs = []
    for _ in range(2):
        rigs.append(await asked("beginner", "junior", tokens=FailsAt(max_extras=1, now=Clock()),
                                code={"calls": ("j1", "j2"), "referred": 777}))
    broken, whole = rigs
    for rig in rigs:
        await answers(rig)
    assert await held(broken) != await held(whole)
    await broken.delivers(calls=("j1", "j2"), referred=777)
    if broken.pocket.blob is not None:
        await broken.answers(right=True)
    assert await held(broken) == await held(whole) == (
        [("pergunta", "junior", 9 if missed else 36, False), ("trabalho", "beginner", 150, True),
         ("trabalho", "junior", 180, False)], [3] if missed else [], [4])


async def test_the_answer_books_the_coins_and_brings_the_badge_of_who_referred_them():
    purse = Purse()
    rig = await asked(economy=purse, code={"referred": 777})
    reply = await rig.answers(right=True)
    assert await purse.ledger(SCOPE).balance(hero_account(HERO)) == 170
    assert "<badge.referral " in reply.text and len(await rig.tokens.badges_of(SCOPE, 777)) == 1


def test_the_door_of_an_answer_is_the_message():
    assert answer.__all__ == ["answer_question", "close_question"]
    assert set(D.ANSWER_RESULTS) == {
        "no_question", "not_a_letter", "unreadable", "not_graded", "right", "wrong"}
