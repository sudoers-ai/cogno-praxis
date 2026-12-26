"""The other half of a delivery: a member answers with a letter, and the question closes.

:func:`~cogno_praxis.league.delivery.handle` takes the open question and calls :func:`answer_question` with
it, so nothing here has to be called by an application::

    reply = await answer_question(blob, "B", student=student, room=room, state=state, ports=ports)
    reply.text          # another question, or the codes
    reply.private       # what became of the explanation: Delivery.UNSURE is «it may have arrived»

* **Whoever has the question grades it.** The document was taken in one atomic step, so the coins, the badge
  and the explanation come from one answer, whatever arrives at the same time.
* **The letter is the one the question was asked with**, and is in the document. The questions are only read
  to ask another one and to explain.
* **The question is credited first and the work last.** A delivery pasted again opens its question only while
  its work is still to be credited, so a store that fails in between loses nothing: the member pastes it again
  and gets the rest.
* **The codes come first and the explanation second.** Whatever becomes of the private message the codes are
  in the reply, and its last line says whether the explanation is known to have arrived. The explanation is
  sent once.

What a store raises is raised: ``handle`` answers for it, and the member pastes the delivery again.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Optional

from cogno_praxis.league.awards import award_badge
from cogno_praxis.league.delivery import (
    PRIVATE_ROOM,
    DeliveryPorts,
    OpenQuestion,
    QuestionState,
    Reply,
    Student,
    book_credits,
    credit_block,
    credit_question,
    credit_work,
    joined,
    put_back,
    question_coins,
    question_text,
    read_open_question,
    referral_block,
    remember_seen,
)
from cogno_praxis.league.path_chat import with_level_opened
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.question_bank import BankUnavailable, QuestionBank

__all__ = ["answer_question", "close_question"]


async def answer_question(blob: str, letter: str, *, student: Student, room: str, state: QuestionState,
                          ports: DeliveryPorts) -> Reply:
    """Grade ``letter`` against the question that was just taken (``blob``).

    * Right: it closes with its coins, fewer on a second try and in private
      (:func:`~cogno_praxis.league.delivery.question_coins`).
    * Wrong at first: another question of the same level is asked, or this one again when the level has no
      other. When the questions cannot be read to choose it, this one is put back as it was, and the try is
      not spent.
    * Wrong again, or when the level has no question any more: it closes with the work alone, and the league
      remembers which questions this member has seen."""
    question = read_open_question(blob)
    if question is None:
        ports.tell("answer", result="unreadable", attempt=0)
        return ports.reply(room, ports.say("delivery.try_again"))
    try:
        bank = (await ports.banks()).for_course(question.course)
    except BankUnavailable:
        bank = None                        # the coins do not need it: only the explanation is missing
    if letter == question.letter:
        return await close_question(question, bank, right=True, student=student, room=room, ports=ports)

    if question.attempt == 1:
        if bank is None:
            await put_back(state, blob, ports)
            ports.tell("answer", result="not_graded", attempt=1)
            return ports.reply(room, ports.say("delivery.try_again"))
        other = bank.pick(question.level, question.hero, attempt=2, avoid_ids=question.asked,
                          done_items=question.items)
        if other is not None:
            shuffled = bank.shuffle(other, question.hero, attempt=2)
            again = replace(question, question=other.id, letter=shuffled.right_letter, attempt=2,
                            asked=tuple(sorted({*question.asked, other.id})), room=room)
            await put_back(state, again.dump(), ports)
            ports.tell("answer", result="wrong", attempt=1)
            return ports.reply(room, question_text(
                ports, other, shuffled.options, room=room, level=question.level, attempt=2,
                rate=question.rate, name=student.name, course=bank.display_name))
    try:
        return await close_question(question, bank, right=False, student=student, room=room, ports=ports)
    finally:                               # they have read these questions, whatever became of the credits
        await remember_seen(state, question, ports)


async def close_question(question: OpenQuestion, bank: "Optional[QuestionBank]", *, right: bool,
                         student: Student, room: str, ports: DeliveryPorts) -> Reply:
    """Close a question: credit it when the answer was ``right``, give the badges, credit the work of every
    level it was waiting with, explain it in private, and only then write the reply, whose last line depends
    on that message. The work is the last to be credited: until it is, the same delivery pasted again has
    something to credit. In a private chat the explanation is the end of the reply."""
    private = room == PRIVATE_ROOM
    hero, course, level = question.hero, question.course, question.level
    head = ports.say("delivery.right" if right else "delivery.wrong", name=student.name)
    coins = question_coins(question.rate, question.attempt, ports.config, private=private) if right else 0
    asked = [await credit_question(ports, student=student, room=room, hero=hero, course=course, level=level,
                                   coins=coins)] if coins > 0 else []
    badges: "list[str]" = []               # one that fails is a line unsaid, and nothing else
    if right and question.attempt == 2:
        code = await award_badge(ports.badges.second_try, tokens=ports.tokens, scope=ports.scope, group=room,
                                 contact=student.id, hero=hero, course=course, level=level,
                                 events=ports.events)
        if code:
            badges.append(ports.say("badge.second_try", code=code))
    badges += await referral_block(ports, question.referrer, student=student, room=room, course=course,
                                   level=level)
    work = await credit_work(ports, student=student, room=room, hero=hero, course=course, new=question.new,
                             complete=question.complete)
    await book_credits(ports, hero)
    blocks = [head, *(credit_block(credit, ports) for credit in (*work, *asked)), *badges]

    explanation = _explanation(question, bank, student, ports)
    sent: "Optional[Delivery]" = None
    if private:
        blocks.append(explanation)
    else:
        if explanation:
            sent = await ports.send(student, explanation)
        arrived = "private_sent_right" if right else "private_sent_wrong"
        blocks.append(ports.say(f"delivery.{arrived if sent is Delivery.DELIVERED else 'private_failed'}"))
    ports.tell("answer", result="right" if right else "wrong", attempt=question.attempt)
    return ports.reply(room, await with_level_opened(
        joined(blocks), ports.path, level=level, complete=question.complete, course=course, private=private,
        tokens=ports.tokens, hero=hero, contact=student.id, today=ports.moment().date()), sent)


def _explanation(question: OpenQuestion, bank: "Optional[QuestionBank]", student: Student,
                 ports: DeliveryPorts) -> str:
    """The question, its right option, the reason and what to read, for this member ALONE. ``""`` when it
    cannot be read."""
    known = bank.explain(question.question) if bank is not None else None
    if bank is None or known is None:
        return ""
    return joined([
        ports.say("delivery.explain", name=student.name, course=bank.display_name,
                  level=ports.level_name(question.level)),
        known.statement,
        ports.say("delivery.explain_right", option=known.right_option),
        ports.say("delivery.explain_why", reason=known.why) if known.why else "",
        ports.say("delivery.explain_material", material=known.material) if known.material else "",
        ports.say("delivery.explain_end")])
