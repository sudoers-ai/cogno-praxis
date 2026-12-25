"""Generated schedules, one question per request: did the door act on the professor who was meant?

The coordination names a professor, and four doors act on that name: the pay estimate, the swap, the
answer to an invitation and the calendar. Each world here is a small faculty made to collide — one
full name inside another, the same ends with another middle, the same name under two titles, the
same name with two mailboxes, two names on one mailbox, a colleague no sheet carries — with a
timetable that writes some names short, some with a title and some two to a cell. Every row knows
whose it is, so every answer is one of these:

* ``right``: acted, and on nobody else;
* ``question``: did nothing and asked;
* ``nobody``: did nothing and found nobody, or no class, or no address;
* ``wrong``: acted on somebody else.

and three ways of acting on somebody else that nothing in the sheets shows:

* ``homonym``: two people with one full name, no title that tells them apart and no second address;
* ``spelt so``: the cell, or the row of the tab, is written exactly as asked, for somebody whose full
  name is another;
* ``mailbox``: the tab gives two people one e-mail address, and one name is inside the other, which is
  how it says that they are one.

A question costs a turn. ``wrong`` has to be zero, and ``right`` may not melt into questions; nor may
a question come back to its own answer, so every call a refusal proposes is made, until one answers.
A ``homonym`` ends where the tab holds an address for each of the two: that is asked about too.

Run as a script, the module prints the table of whatever tree is on the path, and how often a request
that is right gets a question where the timetable writes no name short, 30% of them and 90%:
``python tests/unit/test_four_doors_never_choose_the_wrong_professor.py <worlds>``.

Every name and address here is invented.
"""
from __future__ import annotations

import logging
import random
import re
import unicodedata
from collections import Counter
from datetime import date

from cogno_praxis.coordinator import (
    CoordinatorAccessError,
    CoordinatorConfig,
    CoordinatorError,
    CoordinatorService,
    InMemorySpreadsheetStore,
    RecordingCalendarSender,
)

_SID = "B" * 24
_CFG = CoordinatorConfig(
    f"SPREADSHEETS:\nTurma DE_01 = {_SID}\n\nTAB_SCHEDULE: \"Secretaria\"\n"
    'RANGE_SCHEDULE: "A1:F110"\nTAB_PROFESSORS: "Docentes"\nCOLUMN_DATE: "Data"\n'
    'COLUMN_PROFESSOR: "Professor"\nCOLUMN_SUBJECT: "Disciplina"\nCOLUMN_STATUS: "Status"\n'
    'FIXED_COLUMNS: "Data, Dia"\nFREE_SLOT_LABELS: "Livre"\nHOURS_PER_CLASS: 4\n'
    "PAY_RATE_PER_HOUR: 100,00\n")
_SUP = {"role": "SUPERVISOR", "identity_label": "Coordenação"}
_FIRST = ["Ana", "Mariana", "Otelo", "Belmira", "Zilda"]
_MIDDLE = ["Souto", "Edel", "Quintar", "Osmir"]
_LAST = ["Vendrim", "Quostral", "Toledano", "Brisalvo"]
_TITLES = ["Prof.", "Dra.", "Profa.", "Dr."]
_DOORS = ("pay", "swap", "record", "calendar")
_NOT_SHOWN = ("homonym", "spelt so", "mailbox")
_OUTCOMES = ("right", "question", "nobody", "wrong", *_NOT_SHOWN)
_SEED = 2026


def _one(r, options):
    """One of ``options``, from ``random()`` alone: its stream is the same on every Python."""
    return options[int(r.random() * len(options))]


def _bare(text: str) -> "tuple[str, ...]":
    """The words of a name, folded, with the titles this module writes taken off the front."""
    folded = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    words = folded.casefold().split()
    while words and words[0] in {"prof.", "profa.", "professor", "professora", "dr.", "dra."}:
        words = words[1:]
    return tuple(words)


def _inside(a: str, b: str) -> bool:
    """Has one of two names every word of the other?"""
    one, other = set(_bare(a)), set(_bare(b))
    return one <= other or other <= one


def _title(text: str) -> str:
    first = text.casefold().split()[0]
    return "p" if first.startswith("prof") else "d" if first in ("dr.", "dra.") else ""


class _World:
    def __init__(self, r, short: "float | None" = None) -> None:
        """``short``: how many of the cells write a name short, all others being in full, in a faculty
        that is not made to collide."""
        self.short = short
        self.people: "list[dict]" = []
        for i in range(3 + int(r.random() * 3)):
            self.people.append(self._person(r, i))
        self.tab = [(p["written"], p["mail"]) for p in self.people if p["on"] and p["declared"]]
        self.rows: "list[tuple[str, str, frozenset[int]]]" = []      # day, cell, whose
        for i, p in enumerate(self.people):
            for _ in range(1 + int(r.random() * 3) if p["on"] else 0):
                self.rows.append((f"{2 + int(r.random() * 5):02d}/11/2026", *self._cell(r, i)))
        self.rows.sort(key=lambda _row: r.random())
        self.tab.sort(key=lambda _row: r.random())

    def _person(self, r, i: int) -> dict:
        name = [_one(r, _FIRST), *[_one(r, _MIDDLE) for _ in range(int(r.random() * 3))],
                _one(r, _LAST)]
        kind, title, mail = "", _one(r, _TITLES) if r.random() < .3 else "", f"p{i}@example.com"
        if self.people and r.random() < .6 and self.short is None:
            other = _one(r, self.people)
            kind = _one(r, ["inside", "middle", "title", "mail", "blind", "first", "box"])
            words = other["name"].split()
            if kind in ("inside", "box"):
                name = [*words, _one(r, [w for w in _LAST if w != words[-1]])]
            elif kind == "middle":
                name = [words[0], _one(r, _MIDDLE), words[-1]]
            elif kind == "first":
                name = [words[0], *name[1:]]
            else:
                name = words
                title = other["title"]
                if kind == "title":
                    other["title"] = other["title"] or "Prof."
                    title = "Dra." if other["title"].startswith("Prof") else "Prof."
        person = {"name": " ".join(name), "title": title, "kind": kind,
                  "on": r.random() < .8, "declared": r.random() < .75,
                  "mail": mail if r.random() < .85 else ""}
        if kind == "mail":
            person.update(on=True, declared=True, mail=mail)
            other.update(on=True, declared=True, mail=other["mail"] or f"q{i}@example.com")
        if kind == "box":
            other.update(on=True, declared=True, title="", mail=other["mail"] or f"q{i}@example.com")
            person.update(on=True, declared=True, title="", mail=other["mail"])
            title = ""
        if kind in ("mail", "box"):
            other["written"] = f"{other['title']} {other['name']}".strip()
        person["written"] = f"{title} {person['name']}".strip()
        return person

    def _cell(self, r, i: int) -> "tuple[str, frozenset[int]]":
        p, roll = self.people[i], r.random()
        words = p["name"].split()
        if self.short is not None:
            cut = words[0] if r.random() < .5 else f"{words[0]} {words[-1]}"
            return (cut if roll < self.short else p["written"]), frozenset({i})
        if roll < .10:
            return words[0], frozenset({i})
        if roll < .28 and len(words) > 2:
            return f"{words[0]} {words[-1]}", frozenset({i})
        if roll < .36:
            j = int(r.random() * len(self.people))
            if j != i:
                return f"{p['name']} / {self.people[j]['name']}", frozenset({i, j})
        return (p["written"] if r.random() < .8 else "  ".join(words)), frozenset({i})

    def requests(self, r) -> "list[tuple[int, str]]":
        out = []
        for i, p in enumerate(self.people):
            words = p["name"].split()
            out += [(i, text) for text in (
                p["written"], p["name"], f"Professora {p['name']}",
                f"{_one(r, _TITLES)} {p['name']}", words[0], words[-1],
                f"{words[0]} {words[-1]}", p["name"].upper())]
        return out

    def service(self) -> CoordinatorService:
        store = InMemorySpreadsheetStore()
        store.put(_SID, "Secretaria",
                  [["Data", "Dia", "Professor", "Disciplina", "Sala", "Status"]]
                  + [[day, "Ter", cell, f"Tema {self._word(k)}", "Azul", ""]
                     for k, (day, cell, _whose) in enumerate(self.rows)]
                  + [["20/11/2026", "Sex", "", "Livre", "", ""]])
        store.put(_SID, "Docentes", [["Professor", "E-mail"], *map(list, self.tab)])
        return CoordinatorService(store, _CFG, today=lambda: date(2026, 11, 1))

    @staticmethod
    def _word(k: int) -> str:                       # a subject with no number in it, one per row
        return chr(97 + k // 26) * 2 + chr(97 + k % 26) * 3

    def row_of(self, subject: str) -> "tuple[str, str, frozenset[int]]":
        letters = subject.split("Tema ")[1][:5]
        return self.rows[(ord(letters[0]) - 97) * 26 + ord(letters[2]) - 97]

    def day_for(self, i: int, r) -> str:
        """The day the request is about: one the person meant teaches on, or any."""
        days = [day for day, _cell, whose in self.rows if i in whose]
        return _one(r, days or [day for day, _cell, _whose in self.rows] or ["02/11/2026"])


def _act(world: _World, door: str, asked: str, day: str, caller=_SUP) -> "tuple[list, str]":
    """``(the rows acted on, the address mailed)``, or the refusal raised."""
    svc = world.service()
    if door == "pay":
        est = svc.estimate_professor_pay(professor=asked, period="novembro", **caller)
        return [world.row_of(line.subject) for g in est.groups for line in g.lines], ""
    if door == "swap":
        src, _dst = svc.confirm_swap(professor=asked, original_date=day, new_date="20/11/2026",
                                     **caller)
        return [world.row_of(src.subject)], ""
    if door == "record":
        entry, _state, _changed = svc.record_class_response(professor=asked, class_date=day,
                                                            answer="ACCEPTED", **caller)
        return [world.row_of(entry.subject)], ""
    plan = svc.preview_schedule_to_calendar(sender=RecordingCalendarSender(), professor=asked, **caller)
    return [world.row_of(event.summary) for event in plan.events], plan.recipient


_ASKS = re.compile(r"ASK the user|Name one of them|ask which class|matches \d+ professors|"
                   r"cannot choose between them")


def _outcome(world: _World, door: str, i: int, asked: str, day: str) -> "tuple[str, str]":
    """``(one of _OUTCOMES, what was said)``."""
    try:
        rows, address = _act(world, door, asked, day)
    except CoordinatorError as refusal:
        said = str(refusal)
        return ("question" if _ASKS.search(said) else "nobody"), said
    if not rows:
        return "nobody", ""
    owners = {j for j, p in enumerate(world.people) if p["mail"] and p["mail"] == address}
    if all(i in whose for _day, _cell, whose in rows) and (not address or i in owners):
        return "right", ""
    # Does anything in the sheets show that it is somebody else? What was acted on for them, as it is
    # written: a title that differs, or a second address under that name and title, shows it.
    theirs = [(cell, whose) for _day, cell, whose in rows if i not in whose] + [
        (name, owners) for name, mail in world.tab if mail and mail == address and i not in owners]
    boxes = {mail for name, mail in world.tab if mail and _bare(name) == _bare(asked)
             and _title(asked) in ("", _title(name))}
    titles = {_title(cell) for cell in [asked, *(cell for cell, _whose in theirs)]} - {""}
    me, why = world.people[i], set()
    for cell, whose in theirs:
        names = {_bare(world.people[j]["name"]) for j in whose}
        if _bare(cell) != _bare(asked) and _inside(cell, asked) and {
                mail for name, mail in world.tab if mail and _bare(name) == _bare(cell)} & {
                mail for name, mail in world.tab if _bare(name) == _bare(asked)}:
            why.add("mailbox")
        elif _bare(cell) != _bare(asked) or len(titles) > 1 or len(boxes) > 1:
            why.add("wrong")
        else:
            why.add("homonym" if _bare(me["name"]) in names else "spelt so")
    worst = next(k for k in ("wrong", *_NOT_SHOWN) if k in why)
    return worst, f"{door} asked {asked!r} meaning {i}: {rows} {address}"


def _table(worlds: int, seed: int = _SEED) -> "tuple[dict[str, Counter], list[str]]":
    r, table, wrong = random.Random(seed), {door: Counter() for door in _DOORS}, []
    for _ in range(worlds):
        world = _World(r)
        for i, asked in world.requests(r):
            day = world.day_for(i, r)
            for door in _DOORS:
                outcome, said = _outcome(world, door, i, asked, day)
                table[door][outcome] += 1
                if outcome == "wrong":
                    wrong.append(said)
    return table, wrong


def _asked_of_a_right_request(worlds: int, short: float) -> "dict[str, float]":
    """How often each door asks about a request that is right: the name as the professors tab writes it,
    of somebody who teaches that day."""
    r, asks, n = random.Random(_SEED + 3), Counter(), 0
    for _ in range(worlds):
        world = _World(r, short)
        for i, p in enumerate(world.people):
            if p["on"] and p["declared"]:
                day, n = world.day_for(i, r), n + 1
                asks.update(door for door in _DOORS
                            if _outcome(world, door, i, p["written"], day)[0] == "question")
    return {door: asks[door] / n for door in _DOORS}


def test_no_door_acts_on_somebody_the_sheets_tell_apart():
    table, wrong = _table(24)
    assert wrong == []
    asked = {door: sum(row.values()) for door, row in table.items()}
    assert len(set(asked.values())) == 1 and asked["pay"] > 700         # every door, every request
    for door, row in table.items():
        assert row["right"] > asked[door] * .06, (door, dict(row))      # a door that only asks


def test_a_right_request_is_seldom_asked_about_where_the_timetable_writes_names_in_full():
    asks = _asked_of_a_right_request(24, short=0)
    assert max(asks["pay"], asks["calendar"]) < .2 and max(asks.values()) < .45, asks


_BESIDE = ["{} (substituta)", "{} - EAD", "{}- EAD", "{} – EAD", "{}\n(EAD)", "{}\n{other}", "{other}\n{}"]


def _with_notes(world: _World, r) -> "list[int]":
    """Writes a note, or a second name on its own line, beside half of the names ``world``'s timetable
    writes in full. Returns which rows those are."""
    noted = []
    for k, (day, cell, whose) in enumerate(world.rows):
        i = min(whose)
        if len(whose) == 1 and _bare(cell) == _bare(world.people[i]["name"]) and r.random() < .5:
            other = int(r.random() * len(world.people))
            beside = _one(r, _BESIDE)
            world.rows[k] = (day, beside.format(cell, other=world.people[other]["name"]),
                             frozenset({i, other}) if "other" in beside else whose)
            noted.append(k)
    return noted


def _with_a_note(worlds: int) -> "tuple[dict[str, Counter], list[str]]":
    """What each door does where cells carry something beside the name: ``wrong``, and ``left out`` when
    it acted and said nothing of a class that has the whole name asked in its cell."""
    r, table, wrong = random.Random(_SEED + 4), {door: Counter() for door in _DOORS}, []
    for _ in range(worlds):
        world = _World(r)
        noted = _with_notes(world, r)
        for i, p in enumerate(world.people):
            for asked in (p["written"], p["name"]):
                day = world.day_for(i, r)
                for door in _DOORS:
                    outcome, said = _outcome(world, door, i, asked, day)
                    table[door][outcome] += 1
                    wrong += [said] if outcome == "wrong" else []
                    theirs = [world.rows[k] for k in noted if i in world.rows[k][2]]
                    if door in ("pay", "calendar") and outcome not in ("question", "nobody"):
                        acted, _address = _act(world, door, asked, day)
                        table[door]["left out"] += any(row not in acted for row in theirs)
                    elif outcome == "nobody" and "class" in said and "address" not in said:
                        table[door]["left out"] += any(
                            door in ("pay", "calendar") or row[0] == day for row in theirs)
    return table, wrong


def test_no_class_with_a_note_beside_the_name_is_left_out_in_silence():
    table, wrong = _with_a_note(40)
    assert wrong == [] and not any(row["left out"] for row in table.values()), table
    assert all(row["question"] > 100 and row["right"] > 10 for row in table.values()), table


_PROPOSED = re.compile(r'professor="([^"]+)"')
_NAMED = re.compile(r"Did you mean (.+?)\? |professors — (.+?)\. Name one|that name: (.+?)\. Nothing was")


def _answers(said: str) -> "list[str]":
    """The calls a refusal proposes: the arguments it writes out, and the names it lists."""
    listed = [name for found in _NAMED.finditer(said) for name in re.findall(
        r'"([^"]+)"', "".join(filter(None, found.groups())))]
    return list(dict.fromkeys([*_PROPOSED.findall(said), *listed]))


def test_no_question_comes_back_to_its_own_answer():
    r, questions, deepest = random.Random(_SEED + 1), 0, 0
    for _ in range(14):
        world = _World(r)
        for i, asked in world.requests(r)[::2]:
            day = world.day_for(i, r)
            for door in _DOORS:
                # (what is asked, how many calls written out by a refusal led here, the last refusal)
                calls, seen = [(asked, 0, "")], set()
                while calls:
                    text, depth, question = calls.pop()
                    outcome, said = _outcome(world, door, i, text, day)
                    # Which of two classes moves is answered by another argument, not by the name.
                    if outcome != "question" or "more than one class" in said or "classes on" in said:
                        continue
                    where = (door, asked, text, said)
                    assert said != question and depth < 4, where
                    if text.casefold() in seen:
                        continue
                    seen.add(text.casefold())
                    written = _PROPOSED.findall(said)
                    others = [name for name in _answers(said) if name not in written
                              and name.casefold() != text.casefold()]
                    assert written or others, where
                    questions, deepest = questions + 1, max(deepest, depth)
                    calls += [(call, depth + 1, said) for call in written]
                    calls += [(name, 0, said) for name in others]
    assert questions > 900 and deepest >= 1


def test_who_is_not_the_coordination_learns_no_name_and_no_address():
    r, attempts, own = random.Random(_SEED + 2), 0, 0
    for _ in range(12):
        world = _World(r)
        me = _one(r, world.people)["written"]
        everybody = {w for p in world.people for w in _bare(p["name"])} - set(_bare(me))
        for i, asked in [(0, ""), (0, f"{me} (Ana)"), *world.requests(r)]:
            for role in ("EMPLOYEE", "GUEST", ""):
                for door in _DOORS:
                    attempts += 1
                    caller = {"role": role, "identity_label": me}
                    try:
                        rows, _address = _act(world, door, asked, world.day_for(i, r), caller)
                    except CoordinatorError as refusal:
                        said = str(refusal)
                        # Another's name is refused as such, in the same words whoever it is.
                        assert not asked or asked.casefold() == me.casefold() or isinstance(
                            refusal, CoordinatorAccessError), said
                        assert "@" not in said and "ASK the user whe" not in said, said
                        assert not everybody & set(re.findall(r"\w+", said.casefold())), said
                    else:
                        assert all(_bare(cell) == _bare(me) or set(_bare(cell)) <= set(_bare(me))
                                   or set(_bare(me)) <= set(_bare(cell)) for _d, cell, _w in rows)
                        own += bool(rows)
    assert attempts > 3000 and own > 50


def test_two_namesakes_nothing_tells_apart_are_asked_about_once_each_has_an_address():
    # The residue of the table: one full name, one title, two people. One address on the tab, or none,
    # and the name answers for either; an address for each, and the four doors ask.
    name, day = "Dra. Belmira Osmir Toledano", "03/11/2026"
    for mails, asks in [(("", ""), False), (("um@example.com", ""), False),
                        (("um@example.com", "dois@example.com"), True)]:
        world = _World(random.Random(_SEED))
        world.people = [{"name": name, "mail": mail} for mail in mails]
        world.tab = [(name, mail) for mail in mails]
        world.rows = [(day, name, frozenset({0}))]
        for door in _DOORS:
            outcome, said = _outcome(world, door, 1, name, day)
            assert (outcome == "question") is asks, (door, mails, outcome, said)


if __name__ == "__main__":
    import sys
    logging.disable(logging.CRITICAL)
    done, _wrong = _table(int(sys.argv[1]))
    print("door", *(k.replace(" ", "-") for k in _OUTCOMES))
    for door, row in done.items():
        print(door, *(row[k] for k in _OUTCOMES))
    beside, _wrong_too = _with_a_note(int(sys.argv[1]))
    print("with a note beside the name:", *(f"{door} {dict(row)}" for door, row in beside.items()))
    for short in (0, .3, .9):
        asks = _asked_of_a_right_request(int(sys.argv[1]), short)
        print(f"asked about, {short:.0%} short:", *(f"{door} {asks[door]:.0%}" for door in _DOORS))
    for line in _wrong[:int((sys.argv + ["0"])[2])]:
        print(line)
