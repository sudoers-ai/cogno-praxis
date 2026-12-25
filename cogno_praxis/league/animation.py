"""An uploaded GIF, checked and kept in the two formats that play by themselves in a chat. Pure, except for
the picture library it needs.

No single format plays everywhere: one messenger plays the GIF, another an animated WebP that it is handed
as bytes. :func:`convert_gif` takes the GIF somebody uploaded and makes the WebP once, when it arrives, and
each file is named by the sha256 of its bytes::

    from cogno_praxis.league.animation import AnimationLimits, convert_gif

    limits = AnimationLimits(max_bytes=1_000_000, max_side=800, max_pixels=40_000_000, max_frames=200,
                             target_bytes=400_000, qualities=(75, 50), shortest_ms=15, usual_ms=80)
    pair = await asyncio.to_thread(convert_gif, uploaded, limits=limits)
    pair.shas()                          # {"gif": "9f86d0...", "webp": "60303a..."}

* **What a file is, its bytes say**, never its name or the type it was sent with.
* **A small file can declare an enormous animation**, so the side, the frames and the pixels of all the frames
  together have a ceiling, asked at every frame before that frame is decoded. A later frame may be larger
  than the picture the file opens with.
* **The caller writes every number down.** There is no default for any.

:func:`convert_gif` needs Pillow, which the ``images`` extra declares: ``pip install "cogno-praxis[images]"``.
It is imported there and nowhere else. Without it the call raises :class:`AnimationUnavailable`, and nothing
is kept in place of the animation. Where the files are kept, and who may read them, is the application's.
"""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from cogno_praxis.league.errors import LeagueDataError

__all__ = [
    "FILE_MIMES", "FILE_TOO_BIG", "FILE_INVALID", "FILE_NOT_ANIMATED",
    "AnimationLimits", "AnimationPair", "AnimationUnavailable", "FileTooBig",
    "is_sha256", "convert_gif",
]

#: The two formats, and the ``Content-Type`` each is served with.
FILE_MIMES: "Mapping[str, str]" = MappingProxyType({"gif": "image/gif", "webp": "image/webp"})

#: Why a file is refused. An admin page shows these words, so their bytes do not change.
FILE_TOO_BIG = "gallery_file_too_big"
#: It is not a GIF, it is damaged, or it declares more than the limits take.
FILE_INVALID = "gallery_file_invalid"
#: It has one picture, or many that are all the same.
FILE_NOT_ANIMATED = "gallery_file_not_animated"

_SHA256 = re.compile(r"[0-9a-f]{64}")
_GIF_HEADS = (b"GIF87a", b"GIF89a")


class FileTooBig(LeagueDataError):
    """The file, or the WebP made from it, is over :attr:`AnimationLimits.max_bytes`."""


class AnimationUnavailable(ImportError):
    """Pillow is not installed, or was built without WebP. It is a fault of the installation and not a
    refusal of the file, so it is never a :class:`~cogno_praxis.league.errors.LeagueDataError`."""


@dataclass(frozen=True)
class AnimationLimits:
    """What an animation may weigh. Every number is a whole one above zero.

    * ``max_bytes`` is the ceiling of the GIF, and of the WebP made from it;
    * ``max_side`` is the longest side of any frame, ``max_frames`` how many there may be, and
      ``max_pixels`` the pixels of all of them together;
    * ``qualities``, from 1 to 100, are tried in order until the WebP weighs ``target_bytes`` or less. The
      last one is kept whatever it weighs, up to ``max_bytes``;
    * a frame that declares less than ``shortest_ms`` is shown for ``usual_ms``, as browsers do."""

    max_bytes: int
    max_side: int
    max_pixels: int
    max_frames: int
    target_bytes: int
    qualities: "tuple[int, ...]"
    shortest_ms: int
    usual_ms: int

    def __post_init__(self) -> None:
        numbers = (self.max_bytes, self.max_side, self.max_pixels, self.max_frames, self.target_bytes,
                   self.shortest_ms, self.usual_ms)
        if not all(type(n) is int and n > 0 for n in numbers):
            raise ValueError("every limit of an animation is a whole number above zero")
        if (type(self.qualities) is not tuple or not self.qualities
                or not all(type(q) is int and 1 <= q <= 100 for q in self.qualities)):
            raise ValueError("the qualities of an animation are whole numbers from 1 to 100")


@dataclass(frozen=True)
class AnimationPair:
    """The two formats of one animation, as bytes."""

    gif: bytes = field(repr=False)
    webp: bytes = field(repr=False)

    def shas(self) -> "dict[str, str]":
        """The name of each file, ``{"gif": <sha256>, "webp": <sha256>}``: what an item of the gallery
        stores (:mod:`cogno_praxis.league.gallery`)."""
        return {"gif": hashlib.sha256(self.gif).hexdigest(), "webp": hashlib.sha256(self.webp).hexdigest()}


def is_sha256(value: object) -> bool:
    """Whether ``value`` is 64 lowercase hex digits. It names a file, so ask before it reaches a path."""
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def convert_gif(data: bytes, *, limits: AnimationLimits) -> AnimationPair:
    """The uploaded GIF, as it came, and the animated WebP made from it.

    A :class:`~cogno_praxis.league.errors.LeagueDataError` with a closed word for a file that is refused:
    :data:`FILE_INVALID`, :data:`FILE_NOT_ANIMATED`, or :data:`FILE_TOO_BIG`, which is a :class:`FileTooBig`.
    :class:`AnimationUnavailable` when there is nothing to convert it with. It takes a processor for a while:
    call it off the event loop."""
    if not isinstance(data, bytes):
        raise LeagueDataError(FILE_INVALID)
    if len(data) > limits.max_bytes:
        raise FileTooBig(FILE_TOO_BIG)
    if data[:6] not in _GIF_HEADS:
        raise LeagueDataError(FILE_INVALID)
    try:
        from PIL import Image, features
    except ImportError as exc:
        raise AnimationUnavailable(
            'an animation needs Pillow: pip install "cogno-praxis[images]"') from exc
    if not features.check("webp"):
        raise AnimationUnavailable("an animation needs a Pillow that writes WebP")
    webp = b""
    try:
        with Image.open(io.BytesIO(data), formats=["GIF"]) as picture:
            shown = _shown_ms(picture, limits)
            if len(shown) < 2:
                raise LeagueDataError(FILE_NOT_ANIMATED)
            for quality in limits.qualities:
                picture.seek(0)
                out = io.BytesIO()
                picture.save(out, format="WEBP", save_all=True, duration=shown,
                             loop=int(picture.info.get("loop", 1)), quality=quality)
                webp = out.getvalue()
                if len(webp) <= limits.target_bytes:
                    break
    except LeagueDataError:
        raise
    except Exception:       # whatever a damaged file makes the library raise, the file is refused
        raise LeagueDataError(FILE_INVALID) from None
    if len(webp) > limits.max_bytes:
        raise FileTooBig(FILE_TOO_BIG)
    if webp[12:16] != b"VP8X" or not webp[20] & 0x02:       # its frames were all the same picture
        raise LeagueDataError(FILE_NOT_ANIMATED)
    return AnimationPair(gif=data, webp=webp)


def _shown_ms(picture: Any, limits: AnimationLimits) -> "list[int]":
    """For how long each frame is shown, in milliseconds. It refuses at the first frame over a limit: going
    to a frame reads its header, and it is only decoded when the NEXT one is asked for."""
    shown: "list[int]" = []
    pixels = 0
    while True:
        try:
            picture.seek(len(shown))
        except EOFError:
            return shown
        width, height = picture.size
        pixels += width * height
        if max(width, height) > limits.max_side or pixels > limits.max_pixels \
                or len(shown) >= limits.max_frames:
            raise LeagueDataError(FILE_INVALID)
        ms = int(picture.info.get("duration") or 0)
        shown.append(ms if ms >= limits.shortest_ms else limits.usual_ms)
