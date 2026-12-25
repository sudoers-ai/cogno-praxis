"""The link that takes somebody from a room to a private chat with the assistant. Pure.

A message in a room can carry one link that opens the private chat, so that the person writes first
and the conversation goes on there. The link is built from the ``private`` block of the
configuration and a short reference that says where the person came from. It carries no name and no
personal code::

    from cogno_praxis.league.private_link import private_link

    config = {"private": {"wa": "+1 555 0100", "tg": "@example_bot"}}
    private_link("telegram", config, "room a")          # "https://t.me/example_bot?start=liga_room-a"
    private_link("whatsapp", config, "entry", phrase="Hello")
    # "https://wa.me/15550100?text=Hello%20entry"
    private_link("whatsapp", {}, "entry")               # "": not configured, so no link is written

The reference uses the narrower alphabet of the two channels, so the same one serves both.
"""

from __future__ import annotations

import re
from urllib.parse import quote

__all__ = ["private_link", "LINK_REF_MAX", "ref_ok", "sanitize_ref"]

# A Telegram ``start`` payload has at most 64 characters of ``[A-Za-z0-9_-]``. The prefix tells a
# touch on this link from any other ``/start`` and is part of the wire format.
_TG_START_MAX = 64
_START_PREFIX = "liga_"
#: The most characters a reference may have.
LINK_REF_MAX = _TG_START_MAX - len(_START_PREFIX)
_NOT_REF = re.compile(r"[^A-Za-z0-9_-]")
_NOT_DIGIT = re.compile(r"\D")


def ref_ok(ref: str) -> bool:
    """Whether ``ref`` can be used as it is: not empty, within :data:`LINK_REF_MAX`, and only
    ``[A-Za-z0-9_-]``."""
    return bool(ref) and len(ref) <= LINK_REF_MAX and _NOT_REF.search(ref) is None


def sanitize_ref(ref: str) -> str:
    """``ref`` with every other character turned into ``-`` and cut at :data:`LINK_REF_MAX`."""
    return _NOT_REF.sub("-", ref or "")[:LINK_REF_MAX]


def private_link(channel: str, config: "dict", ref: str, *, phrase: str = "") -> str:
    """The link that opens the private chat on ``channel`` (``"whatsapp"`` or ``"telegram"``).

    ``config["private"]`` holds ``wa``, a phone number, and ``tg``, a bot's username. ``ref`` goes through
    :func:`sanitize_ref`. ``phrase`` is what WhatsApp writes for the person before the reference;
    Telegram carries the reference alone.

    ``""`` when the channel is unknown or not configured: the caller then writes no link."""
    private = config.get("private") if isinstance(config, dict) else None
    private = private if isinstance(private, dict) else {}
    safe_ref = sanitize_ref(ref)
    if channel == "whatsapp":
        number = _NOT_DIGIT.sub("", str(private.get("wa", "") or ""))
        if not number:
            return ""
        text = f"{phrase} {safe_ref}".strip() if phrase else safe_ref
        return f"https://wa.me/{number}?text={quote(text)}"
    if channel == "telegram":
        bot = str(private.get("tg", "") or "").lstrip("@").strip()
        if not bot:
            return ""
        return f"https://t.me/{bot}?start={_START_PREFIX}{safe_ref}"
    return ""
