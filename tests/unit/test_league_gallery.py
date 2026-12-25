"""``league.gallery``: what a collection may hold, which item goes next, and the one send of it. The channel
and the ledger are doubles that keep what they were given."""

from __future__ import annotations

import random
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from cogno_praxis.league import gallery as g
from cogno_praxis.league.animation import FILE_INVALID
from cogno_praxis.league.entry import policy_from_mapping
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.gallery import (
    GalleryRef,
    GalleryRules,
    GallerySend,
    identity_of,
    image_mime,
    least_sent,
    link_text,
    make_gallery_ref,
    read_gallery,
    read_gallery_ref,
    send_gallery_item,
    validate_gallery,
)
from cogno_praxis.league.keys import make_opening_code
from cogno_praxis.league.ports import Delivery
from cogno_praxis.league.records import SENT_GALLERY, SENT_WELCOME, Sent
from cogno_praxis.league.rotation import fingerprint

RULES = GalleryRules(kinds=("photo", "drawing"), per_day=2, per_day_range=(1, 6), max_items=4, max_url=80,
                     max_caption=30)
POLICY = replace(policy_from_mapping({}), per_day=9)
NOW = datetime(2031, 3, 9, 22, 30, tzinfo=timezone(timedelta(hours=-3)))      # the next day, in UTC
DAY = "2031-03-09"
LAMP = {"url": "https://example.org/lamp", "kind": "photo", "caption": "", "active": True}
TREE = {"url": "https://example.org/tree", "kind": "drawing", "caption": "A tree", "active": True}
IMAGE = {"url": "https://example.org/boat.png", "kind": "photo", "caption": " The boat ", "active": True}
FILE = {"file": {"gif": "1a" * 32, "webp": "2b" * 32}, "kind": "drawing", "caption": "It moves",
        "active": True}


def _opening(hero: "int | None") -> str:
    return make_opening_code(email=None, discipline_id="lamps", level="junior", opened_on=NOW.date(),
                             due_on=NOW.date() + timedelta(days=5), hours=1, minutes=0, hint_pct=0, number=8,
                             hero=hero)


#: The code that opens a level for one person, and the one that opens it for a whole class.
PERSONAL, FOR_CLASS = _opening(5), _opening(None)


def test_the_words_an_admin_page_knows_do_not_change():
    assert (g.URL_INVALID, g.URL_INVITE, g.URL_TWICE, g.KIND_INVALID, g.CAPTION_INVALID, g.FILE_TWICE,
            g.TOO_MANY_ITEMS) == (
        "gallery_url_invalid", "gallery_url_invite", "gallery_url_duplicate", "gallery_kind_invalid",
        "gallery_caption_invalid", "gallery_file_duplicate", "gallery_too_many")
    assert g.INVITE_HOSTS == {"api.whatsapp.com", "chat.whatsapp.com", "t.me", "telegram.me", "wa.me"}


# ── a collection that is written ─────────────────────────────────────────────────────────────────────

def test_a_block_is_stored_in_one_form():
    raw = {"enabled": True, "per_day": 3, "animated": True, "note": "gone",
           "items": [{"url": LAMP["url"], "kind": "photo", "size": 3}, {**FILE, "url": ""}, TREE]}
    block = validate_gallery(raw, rules=RULES)
    assert block == {"enabled": True, "per_day": 3, "items": [LAMP, FILE, TREE], "animated": True}
    assert list(block) == ["enabled", "per_day", "items", "animated"]
    assert list(block["items"][0]) == ["url", "kind", "caption", "active"]
    assert list(block["items"][1]) == ["file", "kind", "caption", "active"]
    assert validate_gallery(block, rules=RULES) == block == read_gallery({g.GALLERY_KEY: block}, rules=RULES)
    assert g.GALLERY_KEY == "gallery_media"


@pytest.mark.parametrize("on", ["true", 1, None, False, [True]], ids=repr)
def test_only_the_boolean_turns_a_switch_on(on):
    block = validate_gallery({"enabled": on, "animated": on, "items": [{**LAMP, "active": on}]}, rules=RULES)
    assert (block["enabled"], "animated" in block, block["items"][0]["active"]) == (False, False, False)
    assert read_gallery({"gallery_media": {"enabled": on, "animated": on}}, rules=RULES) == {
        "enabled": False, "per_day": 2, "items": []}


@pytest.mark.parametrize("asked, day", [
    (1, 1), (6, 6), (0, 2), (7, 2), (True, 2), ("3", 2), (3.0, 2), (None, 2)], ids=repr)
def test_a_day_out_of_its_range_is_the_one_of_the_rules(asked, day):
    assert validate_gallery({"per_day": asked}, rules=RULES)["per_day"] == day


@pytest.mark.parametrize("block", [None, 5, "x", [LAMP], {}, {"items": None}], ids=repr)
def test_what_is_not_a_block_is_an_empty_one(block):
    assert validate_gallery(block, rules=RULES) == {"enabled": False, "per_day": 2, "items": []}


def _refused(items) -> str:
    """Why a collection cannot be written. The same item, read, is left out."""
    with pytest.raises(LeagueDataError) as refused:
        validate_gallery({"items": items}, rules=RULES)
    return str(refused.value)


def _dropped(item) -> str:
    assert read_gallery({"gallery_media": {"items": [item, TREE]}}, rules=RULES)["items"] == [TREE]
    return _refused([item])


@pytest.mark.parametrize("url", [
    None, 5, "", "http://example.org/a", "example.org/a", "//example.org/a", "ftp://example.org/a",
    "https://", "https:///a", "https://[x", "https://example.org/" + "a" * 61,
    "https://example.org/a b", "https://example.org/a\n", "https://example.org/a\t",
    "https://exam\x00ple.org",
    "https://ex\u00adample.org/a", "https://example.org/\u200ba", "https://example.org/\u202ea",
    "https://ana@example.org/a", "https://@example.org/a", "https://:x@example.org/a",
    "https://wa.me\\.example.org/a", "https://example.org\\a",
    "https://localhost/a", "https://localhost./a", "https://example/a", "https://a../b", "https://./a",
    "https://127.0.0.1/a", "https://127.0.0.1./a", "https://127.0.0.1:8443/a", "https://10.0.0.0x1/a",
    "https://10.0.0.0X1/a", "https://1.2.3.\uff14/a", "https://[::1]/a", "https://[::ffff:127.0.0.1]/a",
], ids=ascii)
def test_an_address_that_is_not_a_plain_link(url):
    assert _dropped({"url": url, "kind": "photo"}) == g.URL_INVALID


@pytest.mark.parametrize("url", [
    "https://example.org/" + "a" * 60, "https://EXAMPLE.org/a", "HTTPS://example.org",
    "https://example.org./a",
    "https://example.org:8443/a?b=c#d", "https://caf\u00e9.example/\u00e9", "https://a.b-1x.example/a",
    "https://not-wa.me/a", "https://example.org/wa.me",
], ids=ascii)
def test_an_address_that_is_one(url):
    assert validate_gallery({"items": [{"url": url, "kind": "photo"}]}, rules=RULES)["items"][0]["url"] == url


@pytest.mark.parametrize("url", [
    *(f"https://{host}/x" for host in sorted(g.INVITE_HOSTS)),
    "https://WA.me/x", "https://wa.me./x", "https://wa.me:443/x", "https://ana.t.me", "https://www.t.me/x",
    "https://\uff57\uff41.me/x", "https://chat\u3002whatsapp.com/x", "https://t.\u1d39e/x",
    "https://example.org/?to=https://t.me/+x", "https://example.org/chat.whatsapp.com/x",
], ids=ascii)
def test_an_address_that_opens_a_group_or_a_private_chat(url):
    assert _dropped({"url": url, "kind": "photo"}) == g.URL_INVITE


@pytest.mark.parametrize("caption", [
    None, 5, "a" * 31, "two\nlines", "ends\n", "\n", "a\rb", "a\u2028b", "a\u2029b", "a\x85b", "a\x0bb",
    "a\x0cb",
    "see http://lamp", "SEE HTTPS://LAMP", "see WWW.lamp", "chat.whatsapp.com/x", "t.me/+x",
], ids=ascii)
@pytest.mark.parametrize("item", [LAMP, FILE], ids=["link", "file"])
def test_a_caption_is_one_line_with_no_address(item, caption):
    assert _dropped({**item, "caption": caption}) == g.CAPTION_INVALID


@pytest.mark.parametrize("caption", ["", " ", "a" * 30, "caf\u00e9 \U0001f469\u200d\U0001f680", " The boat "],
                         ids=ascii)
def test_a_caption_is_kept_as_it_was_written(caption):
    assert validate_gallery({"items": [{**LAMP, "caption": caption}]}, rules=RULES)["items"][0] == {
        **LAMP, "caption": caption}


def test_the_code_of_one_person_is_not_an_item_of_a_room():
    wide = replace(RULES, max_caption=200, max_url=200)
    for block in (lambda code: {**LAMP, "caption": f"Use {code}"},
                  lambda code: {**FILE, "caption": f"Use {code}"},
                  lambda code: {**LAMP, "url": f"https://example.org/{code}"}):
        assert validate_gallery({"items": [block(FOR_CLASS)]}, rules=wide)["items"]
        with pytest.raises(LeagueDataError) as refused:
            validate_gallery({"items": [block(PERSONAL)]}, rules=wide)
        assert str(refused.value) in (g.CAPTION_INVALID, g.URL_INVALID)
        assert read_gallery({"gallery_media": {"items": [block(PERSONAL)]}}, rules=wide)["items"] == []


@pytest.mark.parametrize("kind", ["poem", "", None, 5, "photo ", ["photo"], "p"], ids=repr)
def test_a_kind_is_one_of_the_rules(kind):
    assert _dropped({**LAMP, "kind": kind}) == g.KIND_INVALID


@pytest.mark.parametrize("item", [
    {"file": {"gif": "1a" * 32}}, {"file": {**FILE["file"], "png": "3c" * 32}},
    {"file": {"gif": "../lamp", "webp": "2b" * 32}}, {"file": {"gif": "1A" * 32, "webp": "2b" * 32}},
    {"file": {"gif": "1a" * 32, "webp": None}}, {"file": "1a" * 32}, {"file": ["gif", "webp"]}, {"file": ""},
    {"file": FILE["file"], "url": "https://example.org/lamp"},
], ids=["one_format", "three", "path", "upper", "none", "text", "list", "empty", "address_too"])
def test_a_file_is_the_names_of_its_two_formats(item):
    assert _dropped({"kind": "photo", **item}) == FILE_INVALID


@pytest.mark.parametrize("item", [None, 5, "https://example.org/lamp", ["url"]], ids=repr)
def test_an_item_that_is_not_one(item):
    assert _dropped(item) == g.URL_INVALID


def test_the_size_of_a_collection_and_two_that_are_the_same():
    many = [{**LAMP, "url": f"https://example.org/{n}"} for n in range(5)]
    assert len(validate_gallery({"items": many[:4]}, rules=RULES)["items"]) == 4
    assert len(validate_gallery({"items": tuple(many[:4])}, rules=RULES)["items"]) == 4
    assert _refused(many) == g.TOO_MANY_ITEMS
    assert _refused([LAMP, {**LAMP, "kind": "drawing"}]) == g.URL_TWICE
    assert _refused([FILE, {**FILE, "file": {**FILE["file"], "webp": "3c" * 32}}]) == g.FILE_TWICE
    assert _refused({"url": "x"}) == _refused("x") == _refused(5) == g.URL_INVALID


def test_a_stored_collection_is_read_without_its_bad_rows():
    block = {"enabled": True, "per_day": 5, "animated": True,
             "items": [LAMP, {**TREE, "kind": "poem"}, {**LAMP, "kind": "drawing"}, None, FILE, TREE]}
    assert read_gallery({"gallery_media": block}, rules=RULES) == {
        "enabled": True, "per_day": 5, "items": [LAMP, FILE, TREE], "animated": True}


@pytest.mark.parametrize("items", [5, "x", {"url": "x"}, None, True], ids=repr)
def test_a_stored_block_whose_items_are_not_a_list_has_none(items):
    assert read_gallery({"gallery_media": {"enabled": True, "items": items}}, rules=RULES) == {
        "enabled": True, "per_day": 2, "items": []}


@pytest.mark.parametrize("data", [
    None, 5, [], {}, {"gallery_media": None}, {"gallery_media": [LAMP]}, {"items": [LAMP]}], ids=repr)
def test_without_a_block_the_gallery_is_off(data):
    assert read_gallery(data, rules=RULES) == {"enabled": False, "per_day": 2, "items": []}


@pytest.mark.parametrize("change", [
    {"kinds": ()}, {"kinds": "photo"}, {"kinds": ["photo"]}, {"kinds": ("photo", "")},
    {"kinds": ("photo", 5)},
    {"per_day": 7}, {"per_day": 0}, {"per_day": True}, {"per_day": 2.0}, {"per_day_range": (3, 6)},
    {"per_day_range": (1, True)}, {"per_day_range": (-1, 6)}, {"max_items": None}, {"max_url": -1},
    {"max_caption": "30"},
], ids=repr)
def test_the_rules_are_checked(change):
    with pytest.raises(ValueError):
        replace(RULES, **change)


def test_the_day_of_the_rules_may_be_either_end_of_its_range():
    assert replace(RULES, per_day=1).per_day == 1 and replace(RULES, per_day=6).per_day == 6
    none = replace(RULES, per_day=0, per_day_range=(0, 0))
    assert validate_gallery({"per_day": 1}, rules=none)["per_day"] == 0


def test_no_rule_has_a_default_and_none_changes_later():
    with pytest.raises(TypeError):
        GalleryRules(kinds=("photo",))
    with pytest.raises(FrozenInstanceError):
        RULES.max_items = 10 ** 9


def test_a_call_that_did_nothing_says_nothing():
    nothing = GallerySend()
    assert (nothing.delivery, nothing.reason, nothing.form, nothing.kind, nothing.booked) == (
        None, "", "", "", False)
    with pytest.raises(FrozenInstanceError):
        nothing.booked = True


# ── the reference, and what goes next ────────────────────────────────────────────────────────────────

def test_a_reference_is_the_item_and_then_the_group():
    ref = make_gallery_ref("https://example.org/lamp", "room:a:1")
    assert ref == "cd94f8f2:room:a:1"
    assert read_gallery_ref(ref) == GalleryRef("cd94f8f2", "room:a:1")
    assert identity_of(LAMP) == LAMP["url"] and identity_of(FILE) == "file:" + "1a" * 32


@pytest.mark.parametrize("ref", [None, "", "room", ":room", "cd94f8f2:", 5], ids=repr)
def test_a_text_that_is_not_a_reference(ref):
    assert read_gallery_ref(ref) is None


def _line(item, group="room-a", ok=True, day=DAY, kind=SENT_GALLERY, scope="scope-1") -> Sent:
    return Sent(scope, "whatsapp", kind, day=day, ref=make_gallery_ref(identity_of(item), group), ok=ok)


def test_the_item_a_group_has_seen_least_goes_next():
    items = [LAMP, TREE, FILE]
    assert least_sent(items, [_line(LAMP), _line(FILE)], "room-a") is TREE
    assert least_sent(items, [_line(item) for item in (LAMP, FILE, TREE, LAMP, TREE)], "room-a") is FILE
    # what another group has seen, and a line that is not one, change nothing
    other = [_line(TREE, "room-b"), Sent("scope-1", "whatsapp", SENT_GALLERY, ref="room-a")]
    assert least_sent(items, [_line(LAMP), _line(FILE), *other], "room-a") is TREE
    assert least_sent([LAMP], [], "room-a") is LAMP


def test_none_comes_back_before_every_other_one_went():
    items, lines, rng = [LAMP, TREE, FILE, IMAGE], [], random.Random(3)
    for _ in range(3):
        for _ in items:
            lines.append(_line(least_sent(items, lines, "room-a", rng)))
        assert len({line.ref for line in lines[-4:]}) == 4


class Picks:
    """A generator that takes the item at ``at``, and keeps what it chose from."""

    def __init__(self, at: int) -> None:
        self.at, self.asked = at, []

    def choice(self, items):
        self.asked.append(list(items))
        return items[self.at]


def test_a_tie_is_settled_by_the_generator():
    for at, item in ((0, LAMP), (1, FILE)):
        rng = Picks(at)
        assert least_sent([LAMP, TREE, FILE], [_line(TREE)], "room-a", rng) is item
        assert rng.asked == [[LAMP, FILE]]
    assert least_sent([LAMP, TREE], [], "room-a") in (LAMP, TREE)
    alone = Picks(0)
    assert least_sent([LAMP, TREE], [_line(TREE)], "room-a", alone) is LAMP and alone.asked == []
    drawn = [least_sent([LAMP, TREE], [], "room-a") for _ in range(80)]
    assert LAMP in drawn and TREE in drawn


def test_an_item_that_is_not_active_is_never_chosen():
    assert least_sent([{**LAMP, "active": False}, {**TREE, "active": 1}], [], "room-a") is None
    assert least_sent([], [], "room-a") is None
    unsaid = {"url": LAMP["url"]}
    assert least_sent([unsaid], [], "room-a") is unsaid
    assert least_sent([{**LAMP, "active": False}, TREE], [_line(TREE)], "room-a") is TREE


def test_a_send_that_may_have_arrived_counts():
    lines = [_line(LAMP, ok=False)]
    assert least_sent([LAMP, TREE], lines, "room-a", Picks(0)) is TREE
    assert least_sent([LAMP, TREE], [*lines, _line(TREE)], "room-a", failed_counts=False) is LAMP


@pytest.mark.parametrize("url, mime", [
    ("https://example.org/a.png", "image/png"), ("https://example.org/a.PNG?x=1#y", "image/png"),
    ("https://example.org/a.jpg", "image/jpeg"), ("https://example.org/a.jpeg", "image/jpeg"),
    ("https://example.org/a.gif", None), ("https://example.org/a.webp", None),
    ("https://example.org/a", None),
    ("https://example.org/a?b=c.png", None), ("https://example.org/#a.png", None), ("https://[x.png", None),
    (None, None),
], ids=repr)
def test_an_image_is_known_by_how_its_path_ends(url, mime):
    assert image_mime(url) == mime


def test_an_item_as_a_message():
    assert link_text(LAMP) == "https://example.org/lamp"
    assert link_text(TREE) == "A tree\nhttps://example.org/tree"
    assert link_text(IMAGE) == "The boat\nhttps://example.org/boat.png"
    assert link_text({"url": None}) == ""
    assert link_text({"url": LAMP["url"], "caption": None}) == link_text({"url": LAMP["url"]}) == LAMP["url"]


# ── the send ─────────────────────────────────────────────────────────────────────────────────────────

class Ledger:
    """The lines of every company, asked for by one of them at a time."""

    def __init__(self, *lines: Sent, fail: str = "") -> None:
        self.lines, self.at, self.fail = list(lines), [], fail

    def _ask(self, method: str) -> None:
        if self.fail == method:
            raise ConnectionError("@@VALUE@@")

    async def count_day(self, scope, day):
        self._ask("count_day")
        return sum(1 for line in self.lines if (line.scope, line.day, line.ok) == (scope, day, True))

    async def of_kind(self, scope, kind):
        self._ask("of_kind")
        return [line for line in self.lines if (line.scope, line.kind) == (scope, kind)]

    async def record(self, rec, *, at):
        self._ask("record")
        self.lines.append(rec)
        self.at.append(at)
        return rec


class Channel:
    """Answers the calls in the order of ``answers``, and then DELIVERED."""

    def __init__(self, *answers) -> None:
        self.answers, self.out = list(answers), []

    def _said(self, *call):
        self.out.append(call)
        answer = self.answers.pop(0) if self.answers else Delivery.DELIVERED
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def image_to_room(self, scope, channel, group, url, mime, caption):
        return self._said("image", scope, channel, group, url, mime, caption)

    async def animation_to_room(self, scope, channel, group, file, caption):
        return self._said("animation", scope, channel, group, file, caption)

    async def to_room(self, scope, channel, group, text):
        return self._said("text", scope, channel, group, text)


def _data(*items, **block):
    return {"gallery_media": {"enabled": True, "animated": True, "per_day": 2, "items": list(items), **block}}


async def _send(sender, ledger, data, **options):
    heard = []
    call = {"scope": "scope-1", "channel": "whatsapp", "group": "room-a", "rules": RULES, "policy": POLICY,
            "now": NOW, "events": lambda word, fields: heard.append((word, fields)), **options}
    return await send_gallery_item(data=data, ledger=ledger, sender=sender, **call), heard


def _heard(word, **fields):
    return word, {"scope": "scope-1", "channel": "whatsapp", **fields}


def _booked(item, ok) -> Sent:
    return Sent("scope-1", "whatsapp", "portao", day=DAY, contact="",
                ref=make_gallery_ref(identity_of(item), "room-a"), ok=ok)


@pytest.mark.asyncio
@pytest.mark.parametrize("item, form, call", [
    (TREE, "link", ("text", "scope-1", "whatsapp", "room-a", "A tree\nhttps://example.org/tree")),
    (IMAGE, "image", ("image", "scope-1", "whatsapp", "room-a", IMAGE["url"], "image/png", " The boat ")),
    (FILE, "animation", ("animation", "scope-1", "whatsapp", "room-a", FILE["file"], "It moves")),
], ids=["link", "image", "file"])
async def test_an_item_goes_once_to_the_group_that_was_handed_and_is_booked(item, form, call):
    channel, ledger = Channel(), Ledger()
    sent, heard = await _send(channel, ledger, _data(item))
    assert sent == GallerySend(Delivery.DELIVERED, form=form, kind=item["kind"], booked=True)
    assert channel.out == [call]
    assert ledger.lines == [_booked(item, True)] and ledger.at == ["2031-03-09T22:30:00-03:00"]
    assert heard == [_heard("gallery_sent", kind=item["kind"], form=form)]


@pytest.mark.asyncio
async def test_nobody_has_to_listen():
    sent, heard = await _send(Channel(Delivery.REFUSED), Ledger(), _data(LAMP), events=None)
    assert sent.delivery is Delivery.REFUSED and heard == []


@pytest.mark.asyncio
@pytest.mark.parametrize("data, options, reason", [
    ({}, {}, "off"), (None, {}, "off"), (_data(LAMP, enabled="true"), {}, "off"),
    (_data(LAMP, enabled=1), {}, "off"),
    (_data(), {}, "no_item"), (_data({**LAMP, "active": False}), {}, "no_item"),
    (_data({**LAMP, "url": "http://example.org"}), {}, "no_item"),
    (_data(FILE, animated=False), {}, "no_item"), (_data(FILE, animated="true"), {}, "no_item"),
    (_data(LAMP), {"policy": replace(POLICY, paused=True)}, "paused"),
    (_data(LAMP), {"policy": replace(POLICY, per_day=1)}, "day_full"),
    (_data(LAMP, per_day=1), {}, "group_full"),
], ids=["no_block", "no_configuration", "word", "one", "empty", "not_active", "bad_row",
        "file_and_no_animation", "file_and_a_word", "paused", "day", "group"])
async def test_what_sends_nothing(data, options, reason):
    before = [_line(TREE)]
    channel, ledger = Channel(), Ledger(*before)
    assert await _send(channel, ledger, data, **options) == (GallerySend(reason=reason), [])
    assert channel.out == [] and ledger.lines == before and reason in g.SKIP_REASONS


@pytest.mark.asyncio
async def test_the_limits_of_the_day_are_those_of_this_company_and_of_this_group():
    """Whatever does not count is in the ledger too: another day, company, group and kind."""
    others = [_line(LAMP, day="2031-03-08"), _line(LAMP, scope="scope-2"), _line(LAMP, group="room-b"),
              _line(LAMP, kind=SENT_WELCOME)]
    channel, ledger = Channel(), Ledger(*others, *others)
    for _ in range(2):
        assert (await _send(channel, ledger, _data(LAMP, TREE)))[0].delivery is Delivery.DELIVERED
    assert (await _send(channel, ledger, _data(LAMP, TREE)))[0].reason == "group_full"
    assert (await _send(channel, ledger, _data(LAMP, TREE), group="room-c"))[0].delivery is Delivery.DELIVERED
    # this company has had, today: two of another group, two of another kind and the three it has just sent
    full = {"group": "room-c", "policy": replace(POLICY, per_day=7)}
    assert (await _send(channel, ledger, _data(LAMP, TREE), **full))[0].reason == "day_full"
    full["policy"] = replace(POLICY, per_day=8)
    assert (await _send(channel, ledger, _data(LAMP, TREE), **full))[0].delivery is Delivery.DELIVERED
    assert {call[1:4] for call in channel.out} == {
        ("scope-1", "whatsapp", "room-a"), ("scope-1", "whatsapp", "room-c")}


@pytest.mark.asyncio
async def test_a_send_nobody_knows_the_end_of_takes_its_place_in_the_day():
    lines = [_line(LAMP, ok=False), _line(TREE, ok=False)]
    assert (await _send(Channel(), Ledger(*lines), _data(LAMP, TREE)))[0].reason == "group_full"
    sent, _ = await _send(Channel(), Ledger(*lines), _data(LAMP, TREE), failed_counts=False)
    assert sent.delivery is Delivery.DELIVERED
    arrived = [_line(LAMP), _line(TREE)]                 # and one that did arrive counts either way
    sent, _ = await _send(Channel(), Ledger(*arrived), _data(LAMP), failed_counts=False)
    assert sent.reason == "group_full"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [Delivery.REFUSED, Delivery.UNSURE])
@pytest.mark.parametrize("options,tries", [({}, 2), ({"failed_counts": False}, 6)], ids=["default", "turned_off"])
async def test_a_channel_that_fails_is_tried_as_often_as_the_day_of_the_group_takes(options, tries, answer):
    channel, ledger = Channel(*[answer] * 6), Ledger()
    sends = [(await _send(channel, ledger, _data(LAMP, TREE, per_day=2), **options))[0] for _ in range(6)]
    assert [send.delivery for send in sends[:tries]] == [answer] * tries and len(ledger.lines) == tries
    assert [send.reason for send in sends[tries:]] == ["group_full"] * (6 - tries)


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_counts,goes", [(True, TREE), (False, LAMP)])
async def test_what_counts_for_the_day_counts_for_whose_turn_it_is(failed_counts, goes):
    before = [_line(LAMP, ok=False, day="2031-03-01"), _line(LAMP, ok=False, day="2031-03-02"),
              _line(TREE, day="2031-03-01")]
    channel = Channel()
    await _send(channel, Ledger(*before), _data(LAMP, TREE), failed_counts=failed_counts)
    assert channel.out[0][-1] == link_text(goes)
    channel = Channel(Delivery.REFUSED)                     # and for what goes instead of an animation
    await _send(channel, Ledger(*before), _data(FILE, LAMP, TREE), rng=Picks(0), failed_counts=failed_counts)
    assert channel.out[0][0] == "animation" and channel.out[1][-1] == link_text(goes)


@pytest.mark.asyncio
async def test_a_day_that_was_stored_with_its_time_is_still_that_day():
    lines = [_line(LAMP, day=f"{DAY}T08:00:00-03:00"), _line(LAMP, day=f"{DAY} 09:00")]
    assert (await _send(Channel(), Ledger(*lines), _data(LAMP)))[0].reason == "group_full"


@pytest.mark.asyncio
async def test_a_gallery_with_nothing_in_it_does_not_ask_the_ledger():
    assert (await _send(Channel(), Ledger(fail="count_day"), _data()))[0].reason == "no_item"


@pytest.mark.asyncio
async def test_a_send_that_failed_changes_which_item_goes_next():
    ledger = Ledger(_line(LAMP, ok=False, day="2031-03-08"))
    channel = Channel()
    await _send(channel, ledger, _data(LAMP, TREE))
    assert channel.out[0][-1] == link_text(TREE)
    ledger = Ledger(_line(LAMP, ok=False, day="2031-03-08"), _line(TREE, day="2031-03-08"))
    await _send(channel, ledger, _data(LAMP, TREE), failed_counts=False)
    assert channel.out[1][-1] == link_text(LAMP)


@pytest.mark.asyncio
async def test_with_animation_off_only_a_link_goes():
    channel = Channel()
    for _ in range(2):
        await _send(channel, Ledger(_line(LAMP), _line(LAMP)), _data(FILE, LAMP, animated=False, per_day=6))
    assert [call[0] for call in channel.out] == ["text", "text"]


# ── a send that fails ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("answer, delivery", [
    (Delivery.REFUSED, Delivery.REFUSED), (Delivery.UNSURE, Delivery.UNSURE),
    (RuntimeError("@@VALUE@@"), Delivery.UNSURE), (True, Delivery.UNSURE), (None, Delivery.UNSURE),
], ids=["refused", "unsure", "raised", "true", "none"])
async def test_a_link_that_fails_is_booked_and_told_and_not_tried_again(answer, delivery):
    channel, ledger = Channel(answer), Ledger()
    sent, heard = await _send(channel, ledger, _data(TREE))
    assert sent == GallerySend(delivery, form="link", kind="drawing", booked=True)
    assert len(channel.out) == 1 and ledger.lines == [_booked(TREE, False)]
    assert heard == [_heard("gallery_failed", form="link", delivery=delivery.value)]


@pytest.mark.asyncio
@pytest.mark.parametrize("second", list(Delivery), ids=lambda d: d.value)
async def test_an_image_that_surely_did_not_arrive_goes_as_its_link(second):
    channel, ledger = Channel(Delivery.REFUSED, second), Ledger()
    sent, heard = await _send(channel, ledger, _data(IMAGE))
    assert [call[0] for call in channel.out] == ["image", "text"] and channel.out[1][-1] == link_text(IMAGE)
    assert sent == GallerySend(second, form="instead", kind="photo", booked=True)
    assert ledger.lines == [_booked(IMAGE, second is Delivery.DELIVERED)]
    last = (_heard("gallery_sent", kind="photo", form="instead") if second is Delivery.DELIVERED
            else _heard("gallery_failed", form="instead", delivery=second.value))
    assert heard == [_heard("gallery_failed", form="image", delivery="refused"), last]


@pytest.mark.asyncio
async def test_an_image_whose_answer_was_lost_is_not_followed_by_its_link():
    channel, ledger = Channel(TimeoutError()), Ledger()
    sent, heard = await _send(channel, ledger, _data(IMAGE))
    assert sent == GallerySend(Delivery.UNSURE, form="image", kind="photo", booked=True)
    assert len(channel.out) == 1 and ledger.lines == [_booked(IMAGE, False)]
    assert heard == [_heard("gallery_failed", form="image", delivery="unsure")]


@pytest.mark.asyncio
@pytest.mark.parametrize("option, sends", [(True, 2), (False, 1), (1, 1), ("yes", 1)], ids=repr)
async def test_only_the_named_option_repeats_a_lost_answer(option, sends):
    channel = Channel(Delivery.UNSURE)
    await _send(channel, Ledger(), _data(IMAGE), repeat_unsure=option)
    assert len(channel.out) == sends


@pytest.mark.asyncio
async def test_a_file_that_surely_did_not_arrive_gives_its_place_to_one_link_item():
    before = [_line(LAMP), _line(TREE), _line(TREE)]
    channel, ledger = Channel(Delivery.REFUSED), Ledger(*before)
    sent, heard = await _send(channel, ledger, _data(FILE, LAMP, TREE, per_day=6))
    assert [call[0] for call in channel.out] == ["animation", "text"]
    assert channel.out[1][-1] == link_text(LAMP)
    assert sent == GallerySend(Delivery.DELIVERED, form="instead", kind="photo", booked=True)
    assert ledger.lines == [*before, _booked(LAMP, True)]
    assert heard == [_heard("gallery_failed", form="animation", delivery="refused"),
                     _heard("gallery_sent", kind="photo", form="instead")]


@pytest.mark.asyncio
async def test_what_takes_the_place_of_a_file_is_a_link_item_and_never_another_file():
    another = {**FILE, "file": {"gif": "3c" * 32, "webp": "4d" * 32}}
    channel, ledger = Channel(Delivery.REFUSED), Ledger()
    sent, _ = await _send(channel, ledger, _data(FILE, another, {**LAMP, "active": False}))
    assert sent == GallerySend(Delivery.REFUSED, form="animation", kind="drawing", booked=True)
    assert len(channel.out) == 1 and [line.ok for line in ledger.lines] == [False]


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [False, True])
async def test_a_file_whose_answer_was_lost_is_never_followed_by_another_picture(repeat):
    channel, ledger = Channel(ConnectionError()), Ledger(_line(LAMP))
    sent, _ = await _send(channel, ledger, _data(FILE, LAMP, per_day=6), repeat_unsure=repeat)
    assert sent == GallerySend(Delivery.UNSURE, form="animation", kind="drawing", booked=True)
    assert len(channel.out) == 1 and ledger.lines[-1] == _booked(FILE, False)


@pytest.mark.asyncio
async def test_an_image_in_the_place_of_a_file_still_goes_as_its_link():
    channel, ledger = Channel(Delivery.REFUSED, Delivery.REFUSED), Ledger(_line(IMAGE))
    sent, _ = await _send(channel, ledger, _data(FILE, IMAGE))
    assert [call[0] for call in channel.out] == ["animation", "image", "text"]
    assert sent.form == "instead" and ledger.lines[-1] == _booked(IMAGE, True)


# ── a ledger that fails, and a call that is not one ──────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["count_day", "of_kind"])
async def test_a_ledger_that_does_not_answer_sends_nothing(method):
    channel = Channel()
    sent, heard = await _send(channel, Ledger(fail=method), _data(LAMP))
    assert sent == GallerySend(reason="unreadable") and channel.out == []
    assert heard == [_heard("gallery_unreadable", error="ConnectionError")]


@pytest.mark.asyncio
@pytest.mark.parametrize("method, answer", [
    ("count_day", None), ("count_day", -1), ("count_day", "0"), ("count_day", 0.0), ("count_day", False),
    ("of_kind", None), ("of_kind", [object()]),
], ids=["no_count", "negative", "word", "fraction", "boolean", "no_lines", "not_a_line"])
async def test_an_answer_that_is_not_one_is_not_an_empty_ledger(method, answer):
    channel, ledger = Channel(), Ledger()

    async def said(*args):
        return answer

    setattr(ledger, method, said)
    sent, _ = await _send(channel, ledger, _data(LAMP))
    assert sent.reason == "unreadable" and channel.out == []


@pytest.mark.asyncio
async def test_a_send_that_could_not_be_booked_is_told_and_not_repeated():
    channel, ledger = Channel(), Ledger(fail="record")
    sent, heard = await _send(channel, ledger, _data(LAMP))
    assert sent == GallerySend(Delivery.DELIVERED, form="link", kind="photo", booked=False)
    assert len(channel.out) == 1
    assert heard == [_heard("gallery_not_booked", error="ConnectionError", delivery="delivered"),
                     _heard("gallery_sent", kind="photo", form="link")]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    {"scope": ""}, {"scope": None}, {"scope": " "}, {"channel": ""}, {"group": ""}, {"group": None},
    {"now": NOW.replace(tzinfo=None)}, {"now": NOW.isoformat()}, {"now": None},
], ids=["scope", "no_scope", "blank_scope", "channel", "group", "no_group", "no_zone", "text", "no_time"])
async def test_a_call_that_does_not_say_whose_or_where_is_refused(bad):
    channel, ledger = Channel(), Ledger()
    with pytest.raises(LeagueDataError):
        await _send(channel, ledger, _data(LAMP), **bad)
    assert channel.out == [] and ledger.lines == []


@pytest.mark.asyncio
async def test_what_is_told_carries_no_address_caption_group_or_file():
    items = [IMAGE, TREE, FILE]
    for item in items:
        for answers in ([], [Delivery.REFUSED], [RuntimeError(item["caption"])], [Delivery.REFUSED] * 3):
            for ledger in (Ledger(), Ledger(fail="record"), Ledger(fail="of_kind")):
                sent, heard = await _send(Channel(*answers), ledger, _data(item))
                shown = repr(heard) + repr(sent)
                assert heard
                for private in ("example.org", "boat", "tree", "moves", "room-a", "1a1a", "@@VALUE@@",
                                fingerprint(identity_of(item))):
                    assert private not in shown
