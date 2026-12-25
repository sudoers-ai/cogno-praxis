"""The gallery of a room: pictures and links the application's team chose, sent to it one at a time.

After something good happens in a room, the league may send it ONE item of a collection the team wrote. An
item is a link, or a file the application keeps (:mod:`cogno_praxis.league.animation`). This module checks
the collection, picks the item the room has seen least, sends it and books the send::

    from cogno_praxis.league.gallery import GALLERY_KEY, GalleryRules, send_gallery_item, validate_gallery

    rules = GalleryRules(kinds=("photo", "drawing"), per_day=2, per_day_range=(0, 5), max_items=12,
                         max_url=400, max_caption=120)
    block = validate_gallery({"enabled": True, "items": [
        {"url": "https://example.org/lamp.png", "kind": "photo", "caption": "The lamp"}]}, rules=rules)
    # {"enabled": True, "per_day": 2, "items": [{"url": ..., "kind": "photo", "caption": "The lamp",
    #                                            "active": True}]}

    sent = await send_gallery_item(scope="scope-1", channel="whatsapp", group="room-a",
                                   data={GALLERY_KEY: block}, rules=rules, policy=policy, ledger=ledger,
                                   sender=sender, now=now)
    sent.delivery        # Delivery.DELIVERED, or None with sent.reason when nothing was sent

* **It sends to the group it is handed, and to no other.** It never looks a room up. The collection, the
  limits and the ledger are those of the one company the call names.
* **It is off unless ``enabled`` is the boolean** ``True``, and a file is only chosen with ``animated``, which
  is as strict. The pause, the company's limit of the day and the group's own are asked before every send, and
  a ledger that cannot be read sends nothing.
* **What goes to a room is checked as any text for one** (:func:`~cogno_praxis.league.texts.room_text`). An
  item whose caption or address carries the code of one person, or the way into a group, is refused when it
  is written and left out when it is read.
* **A send that may have arrived is not tried again**, neither as a link nor as another item. One that surely
  did not arrive gives its place to the plain link, and every send is booked and told to the caller.

The stored block is ``{"enabled", "per_day", "items"}``, with ``"animated": true`` when that is on, under
:data:`GALLERY_KEY` of the configuration. An item is ``{"url", "kind", "caption", "active"}``, or has a
``"file"`` in place of the ``url``: ``{"gif": <sha256>, "webp": <sha256>}``. Nobody here opens an address: an
application that does has to look at where it leads.
"""

from __future__ import annotations

import random
import unicodedata
import urllib.parse
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NamedTuple, Optional, Protocol

from cogno_praxis.league.animation import FILE_INVALID, FILE_MIMES, is_sha256
from cogno_praxis.league.entry import LeaguePolicy, remaining_today
from cogno_praxis.league.errors import LeagueDataError
from cogno_praxis.league.ports import Delivery, Events, RoomText, outcome_of
from cogno_praxis.league.records import SENT_GALLERY, Sent
from cogno_praxis.league.rotation import fingerprint
from cogno_praxis.league.stores import SendLedger
from cogno_praxis.league.texts import RoomTextRefused, has_group_invite, room_text

__all__ = [
    "GALLERY_KEY", "INVITE_HOSTS",
    "URL_INVALID", "URL_INVITE", "URL_TWICE", "KIND_INVALID", "CAPTION_INVALID", "FILE_TWICE",
    "TOO_MANY_ITEMS",
    "GalleryRules", "validate_gallery", "read_gallery", "identity_of",
    "GalleryRef", "make_gallery_ref", "read_gallery_ref", "least_sent", "image_mime", "link_text",
    "OFF", "NO_ITEM", "PAUSED", "DAY_FULL", "GROUP_FULL", "UNREADABLE", "SKIP_REASONS",
    "FORM_ANIMATION", "FORM_IMAGE", "FORM_LINK", "FORM_INSTEAD", "FORMS",
    "GallerySender", "GallerySend", "send_gallery_item",
]

#: The block of the configuration the gallery is kept in. Stored: the word does not change.
GALLERY_KEY = "gallery_media"
#: The hosts of an invitation to a group and of a private chat. None of them is something to look at.
INVITE_HOSTS = frozenset({"api.whatsapp.com", "chat.whatsapp.com", "t.me", "telegram.me", "wa.me"})

#: Why a collection is refused. An admin page shows these words, so their bytes do not change. The word for
#: a file that is not one is :data:`cogno_praxis.league.animation.FILE_INVALID`.
URL_INVALID = "gallery_url_invalid"
URL_INVITE = "gallery_url_invite"
URL_TWICE = "gallery_url_duplicate"
KIND_INVALID = "gallery_kind_invalid"
CAPTION_INVALID = "gallery_caption_invalid"
FILE_TWICE = "gallery_file_duplicate"
TOO_MANY_ITEMS = "gallery_too_many"


@dataclass(frozen=True)
class GalleryRules:
    """What one application takes in its galleries. It has no default.

    * ``kinds`` are the closed words an item is filed under;
    * ``per_day`` is how many items one group gets in a day when the block does not say, or says something out
      of ``per_day_range``, the lowest and the highest it may say;
    * ``max_items``, ``max_url`` and ``max_caption`` are the size of a collection, of an address and of a
      caption, in characters."""

    kinds: "tuple[str, ...]"
    per_day: int
    per_day_range: "tuple[int, int]"
    max_items: int
    max_url: int
    max_caption: int

    def __post_init__(self) -> None:
        # One word in place of a tuple of them would make a kind of each of its parts.
        if type(self.kinds) is not tuple or not self.kinds \
                or not all(isinstance(kind, str) and kind for kind in self.kinds):
            raise ValueError("the kinds of a gallery are a tuple of words")
        low, high = self.per_day_range
        numbers = (low, high, self.per_day, self.max_items, self.max_url, self.max_caption)
        if not all(type(n) is int and n >= 0 for n in numbers) or not low <= self.per_day <= high:
            raise ValueError("the numbers of a gallery are whole, and its day is within its range")


# ── the collection ───────────────────────────────────────────────────────────────────────────────────

def _for_a_room(text: str) -> bool:
    """Whether a whole room may read ``text``: no code of one person in it, and no way into a group."""
    try:
        room_text(text)
    except RoomTextRefused:
        return False
    return not has_group_invite(text)


def _host_of(url: str) -> str:
    """The host of an ``https`` address as a browser reads it, without the dot it may end in. ``""`` when it
    has none, or carries the name of a user."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return ""
    if parts.scheme != "https" or "@" in parts.netloc:
        return ""
    return unicodedata.normalize("NFKC", host).replace("\u3002", ".").lower().removesuffix(".")


def _checked_url(url: object, rules: GalleryRules) -> str:
    # A character nobody sees can hide a host, and a browser reads ``\`` as the end of one.
    if not isinstance(url, str) or len(url) > rules.max_url or not url.isprintable() \
            or " " in url or "\\" in url:
        raise LeagueDataError(URL_INVALID)
    host = _host_of(url)
    # The last label of a name is a word. A number there, in whatever base, is the address of a machine.
    last = host.rpartition(".")[2]
    if "." not in host or not last or last.isdigit() or last.startswith("0x"):
        raise LeagueDataError(URL_INVALID)
    if any(host == known or host.endswith("." + known) for known in INVITE_HOSTS) or has_group_invite(url):
        raise LeagueDataError(URL_INVITE)
    return url


def _checked_caption(caption: object, rules: GalleryRules) -> str:
    """One line with no address in it. An empty one is fine."""
    if not isinstance(caption, str) or len(caption) > rules.max_caption:
        raise LeagueDataError(CAPTION_INVALID)
    low = caption.lower()
    if caption.splitlines() not in ([], [caption]) or "://" in low or "www." in low \
            or not _for_a_room(caption):
        raise LeagueDataError(CAPTION_INVALID)
    return caption


def _checked_file(item: "Mapping[str, Any]") -> "dict[str, str]":
    """Exactly the names of the two formats, and no address beside them."""
    pair = item["file"]
    if item.get("url") or not isinstance(pair, Mapping) or set(pair) != set(FILE_MIMES) \
            or not all(is_sha256(sha) for sha in pair.values()):
        raise LeagueDataError(FILE_INVALID)
    return {fmt: pair[fmt] for fmt in FILE_MIMES}


def _checked_item(item: object, rules: GalleryRules) -> "dict[str, Any]":
    if not isinstance(item, Mapping):
        raise LeagueDataError(URL_INVALID)
    target: "dict[str, Any]" = ({"file": _checked_file(item)} if item.get("file") is not None
                                else {"url": _checked_url(item.get("url"), rules)})
    kind = item.get("kind")
    if kind not in rules.kinds:
        raise LeagueDataError(KIND_INVALID)
    caption = _checked_caption(item.get("caption", ""), rules)
    checked = {**target, "kind": kind, "caption": caption, "active": item.get("active", True) is True}
    if not _for_a_room(link_text(checked)):         # the caption passed, so it is the address
        raise LeagueDataError(URL_INVALID)
    return checked


def identity_of(item: "Mapping[str, Any]") -> str:
    """What tells one item from another: its address, or the sha256 of its GIF."""
    return f"file:{item['file']['gif']}" if "file" in item else item["url"]


def _block(raw: "Mapping[str, Any]", items: "list[dict[str, Any]]", rules: GalleryRules) -> "dict[str, Any]":
    low, high = rules.per_day_range
    asked = raw.get("per_day")
    per_day = asked if type(asked) is int and low <= asked <= high else rules.per_day
    block = {"enabled": raw.get("enabled") is True, "per_day": per_day, "items": items}
    return {**block, "animated": True} if raw.get("animated") is True else block


def validate_gallery(block: object, *, rules: GalleryRules) -> "dict[str, Any]":
    """A whole block as it may be stored, for whoever writes one.

    A :class:`~cogno_praxis.league.errors.LeagueDataError` with the closed word of the first thing wrong in
    it. Only two values are put right instead: ``per_day`` out of its range takes the one of ``rules``, and
    a switch that is not a boolean is off."""
    raw: "Mapping[str, Any]" = block if isinstance(block, Mapping) else {}
    given = raw.get("items")
    if given is None:
        given = []
    if not isinstance(given, (list, tuple)):
        raise LeagueDataError(URL_INVALID)
    if len(given) > rules.max_items:
        raise LeagueDataError(TOO_MANY_ITEMS)
    items: "list[dict[str, Any]]" = []
    seen: "set[str]" = set()
    for one in given:
        item = _checked_item(one, rules)
        if identity_of(item) in seen:
            raise LeagueDataError(FILE_TWICE if "file" in item else URL_TWICE)
        seen.add(identity_of(item))
        items.append(item)
    return _block(raw, items, rules)


def read_gallery(data: object, *, rules: GalleryRules) -> "dict[str, Any]":
    """The gallery in a stored configuration, with the items that can be sent. One that is malformed is left
    out, so a bad row does not silence the others, and of two that are the same the first stays. Without a
    block it is off and empty."""
    raw = data.get(GALLERY_KEY) if isinstance(data, Mapping) else None
    if not isinstance(raw, Mapping):
        return {"enabled": False, "per_day": rules.per_day, "items": []}
    given = raw.get("items")
    items: "dict[str, dict[str, Any]]" = {}
    for one in given if isinstance(given, (list, tuple)) else ():
        try:
            item = _checked_item(one, rules)
        except LeagueDataError:
            continue
        items.setdefault(identity_of(item), item)
    return _block(raw, list(items.values()), rules)


# ── what a send is booked under, and what goes next ──────────────────────────────────────────────────

class GalleryRef(NamedTuple):
    """The reference of one send: the :func:`~cogno_praxis.league.rotation.fingerprint` of the item, and the
    group."""

    item: str
    group: str


def make_gallery_ref(target: str, group: str) -> str:
    """The reference a send is booked under, ``<fingerprint>:<group>``. ``target`` is the item's
    :func:`identity_of`. The group is last because its id may have a ``:`` in it."""
    return f"{fingerprint(target)}:{group}"


def read_gallery_ref(ref: object) -> "Optional[GalleryRef]":
    """Read :func:`make_gallery_ref` back, or ``None`` when the text is not one."""
    item, _, group = str(ref).partition(":")
    return GalleryRef(item, group) if item and group else None


def least_sent(items: "Sequence[Mapping[str, Any]]", sent: "Iterable[Sent]", group: str,
               rng: "Optional[random.Random]" = None, *,
               failed_counts: bool = True) -> "Optional[Mapping[str, Any]]":
    """Of the active ``items``, the one sent the fewest times to ``group``, so none comes back before every
    other one went. ``rng`` settles a tie. ``None`` when no item is active.

    ``sent`` are the lines of :data:`~cogno_praxis.league.records.SENT_GALLERY`. A send that is not known to
    have arrived counts, because it may have. With ``failed_counts=False`` it does not, and an item whose
    answer was lost can be the next one again, however often that happens."""
    active = [item for item in items if item.get("active", True) is True]
    if not active:
        return None
    counts: "dict[str, int]" = {}
    for line in sent:
        ref = read_gallery_ref(line.ref)
        if ref is not None and ref.group == group and (failed_counts or line.ok):
            counts[ref.item] = counts.get(ref.item, 0) + 1
    times = [counts.get(fingerprint(identity_of(item)), 0) for item in active]
    fewest = min(times)
    tied = [item for item, n in zip(active, times) if n == fewest]
    return tied[0] if len(tied) == 1 else (rng or random.Random()).choice(tied)


def image_mime(url: object) -> "Optional[str]":
    """The type of the image an address leads to, by how its path ends: ``image/jpeg`` or ``image/png``. Any
    other is ``None``, because not every channel shows it as a picture, and goes as a link."""
    try:
        path = urllib.parse.urlsplit(str(url or "")).path.lower()
    except ValueError:
        return None
    if path.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return "image/png" if path.endswith(".png") else None


def link_text(item: "Mapping[str, Any]") -> str:
    """An item as a message: the caption the team wrote, and the address in the line below."""
    caption = str(item.get("caption") or "").strip()
    url = str(item.get("url") or "")
    return f"{caption}\n{url}" if caption else url


# ── the send ─────────────────────────────────────────────────────────────────────────────────────────

#: Why nothing was sent: the gallery is off; it has no item that can go; the league is paused; the company's
#: day, or the group's, has had all it takes; or the ledger did not answer.
OFF = "off"
NO_ITEM = "no_item"
PAUSED = "paused"
DAY_FULL = "day_full"
GROUP_FULL = "group_full"
UNREADABLE = "unreadable"
SKIP_REASONS = (OFF, NO_ITEM, PAUSED, DAY_FULL, GROUP_FULL, UNREADABLE)

#: How the item that went last was sent: a file, an image, a link, or what took the place of one of the
#: first two when it did not arrive.
FORM_ANIMATION = "animation"
FORM_IMAGE = "image"
FORM_LINK = "link"
FORM_INSTEAD = "instead"
FORMS = (FORM_ANIMATION, FORM_IMAGE, FORM_LINK, FORM_INSTEAD)


class GallerySender(Protocol):
    """The application's channels, as a gallery uses them. Each call goes to the ``group`` it names, on the
    channel that group lives on. One that raises counts as :attr:`~cogno_praxis.league.ports.Delivery.UNSURE`,
    so an application that knows it did not arrive answers ``REFUSED``."""

    async def image_to_room(self, scope: str, channel: str, group: str, url: str, mime: str,
                            caption: RoomText) -> Delivery:
        """The image at an address, as a picture with its caption."""

    async def animation_to_room(self, scope: str, channel: str, group: str, file: "Mapping[str, str]",
                                caption: RoomText) -> Delivery:
        """A file of THIS company, in the format the channel plays. ``file`` is what the item stores. A file
        that is not there, and a channel that plays none, are ``REFUSED``."""

    async def to_room(self, scope: str, channel: str, group: str, text: RoomText) -> Delivery:
        """A message everybody in the group reads."""


@dataclass(frozen=True)
class GallerySend:
    """What one call did. ``delivery`` is ``None`` when it sent nothing, and ``reason`` then says why, a word
    of :data:`SKIP_REASONS`. Otherwise ``form`` is one of :data:`FORMS`, ``kind`` the item's own, and
    ``booked`` whether the ledger took the line: a send that is not booked counts towards no limit."""

    delivery: "Optional[Delivery]" = None
    reason: str = ""
    form: str = ""
    kind: str = ""
    booked: bool = False


async def send_gallery_item(*, scope: str, channel: str, group: str, data: object, rules: GalleryRules,
                            policy: LeaguePolicy, ledger: SendLedger, sender: GallerySender, now: datetime,
                            rng: "Optional[random.Random]" = None, events: "Optional[Events]" = None,
                            repeat_unsure: bool = False, failed_counts: bool = True) -> GallerySend:
    """Send ONE item of the company's gallery to ``group``, if there is room for it today.

    ``data`` is the company's configuration and ``policy`` its limits
    (:func:`cogno_praxis.league.entry.policy_from_mapping`). ``now`` has a zone, the company's, because the
    day of the limits is taken from it. Ask for one item of a group at a time: two calls at once count the
    same lines and may both send.

    An image that surely did not arrive goes again as its own link, and a file that surely did not arrive
    gives its place to one link item. The item that went last is booked with
    :meth:`~cogno_praxis.league.stores.SendLedger.record`, once, delivered or not, and nothing tries it again.

    Two options are weaker, and are for an application that already works that way. ``repeat_unsure=True``
    sends the link after an image whose answer was lost, so the group may see the item twice.
    ``failed_counts=False`` leaves out of the group's day, and of the choice, every send that is not known to
    have arrived. Then nothing limits the sends that fail: the ledger counts for the company's day only what was
    delivered, so with a channel that is down every call tries again, and a group may get more than its day
    takes when the answers were lost. An application that wants it has to say so.

    A :class:`~cogno_praxis.league.errors.LeagueDataError` for a call that does not say whose gallery it is,
    where it goes or in which zone the day is. Neither a channel nor a ledger that fails makes it raise."""
    if not all(isinstance(value, str) and value.strip() for value in (scope, channel, group)):
        raise LeagueDataError("destination_required")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise LeagueDataError("zone_required")
    gallery = read_gallery(data, rules=rules)
    if not gallery["enabled"]:
        return GallerySend(reason=OFF)
    if not gallery["items"]:
        return GallerySend(reason=NO_ITEM)
    day = now.date().isoformat()

    def tell(event: str, **fields: object) -> None:
        if events is not None:
            events(event, {"scope": scope, "channel": channel, **fields})

    links = [item for item in gallery["items"] if "file" not in item]
    try:
        today = await ledger.count_day(scope, day)
        if type(today) is not int or today < 0:
            raise ValueError("the ledger did not count")
        if remaining_today(today, policy.per_day, policy.paused) <= 0:
            return GallerySend(reason=PAUSED if policy.paused else DAY_FULL)
        lines = list(await ledger.of_kind(scope, SENT_GALLERY))
        had = sum(1 for line in lines
                  if (failed_counts or line.ok) and str(line.day or "")[:10] == day
                  and (ref := read_gallery_ref(line.ref)) is not None and ref.group == group)
        if had >= gallery["per_day"]:
            return GallerySend(reason=GROUP_FULL)
        item = least_sent(gallery["items"] if gallery.get("animated") else links, lines, group, rng,
                          failed_counts=failed_counts)
    except Exception as exc:        # a ledger that cannot be read is not one with nothing in it
        tell("gallery_unreadable", error=type(exc).__name__)
        return GallerySend(reason=UNREADABLE)
    if item is None:
        return GallerySend(reason=NO_ITEM)

    async def send_link(item: "Mapping[str, Any]") -> "tuple[Delivery, str]":
        """Send a link item, and say the form it went in last."""
        mime = image_mime(item["url"])
        form = FORM_LINK
        if mime is not None:
            delivery = await outcome_of(sender.image_to_room(
                scope, channel, group, item["url"], mime, room_text(item["caption"])))
            if delivery is Delivery.DELIVERED:
                return delivery, FORM_IMAGE
            tell("gallery_failed", form=FORM_IMAGE, delivery=delivery.value)
            if delivery is Delivery.UNSURE and repeat_unsure is not True:
                return delivery, FORM_IMAGE
            form = FORM_INSTEAD
        delivery = await outcome_of(sender.to_room(scope, channel, group, room_text(link_text(item))))
        if delivery is not Delivery.DELIVERED:
            tell("gallery_failed", form=form, delivery=delivery.value)
        return delivery, form

    if "file" in item:
        form = FORM_ANIMATION
        delivery = await outcome_of(sender.animation_to_room(
            scope, channel, group, item["file"], room_text(item["caption"])))
        if delivery is not Delivery.DELIVERED:
            tell("gallery_failed", form=form, delivery=delivery.value)
        # After an answer that was lost, another picture could be the second one the group sees.
        instead = (least_sent(links, lines, group, rng, failed_counts=failed_counts)
                   if delivery is Delivery.REFUSED else None)
        if instead is not None:
            item, form = instead, FORM_INSTEAD
            delivery, _ = await send_link(item)
    else:
        delivery, form = await send_link(item)

    booked = True
    try:
        await ledger.record(
            Sent(scope=scope, channel=channel, kind=SENT_GALLERY, day=day,
                 ref=make_gallery_ref(identity_of(item), group), ok=delivery is Delivery.DELIVERED),
            at=now.isoformat())
    except Exception as exc:
        booked = False
        tell("gallery_not_booked", error=type(exc).__name__, delivery=delivery.value)
    if delivery is Delivery.DELIVERED:
        tell("gallery_sent", kind=item["kind"], form=form)
    return GallerySend(delivery=delivery, form=form, kind=item["kind"], booked=booked)
