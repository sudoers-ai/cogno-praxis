"""``league.animation``: what an uploaded GIF has to be, and the WebP that is made from it. Every picture here
is drawn by the test."""

from __future__ import annotations

import builtins
import hashlib
import io
from dataclasses import FrozenInstanceError, replace

import pytest
from PIL import Image, ImageFile, features

from cogno_praxis.league import animation as an
from cogno_praxis.league.animation import (
    AnimationLimits,
    AnimationPair,
    AnimationUnavailable,
    FileTooBig,
    convert_gif,
    is_sha256,
)
from cogno_praxis.league.errors import LeagueDataError

LIMITS = AnimationLimits(max_bytes=60_000, max_side=90, max_pixels=50_000, max_frames=6, target_bytes=40_000,
                         qualities=(70, 30), shortest_ms=30, usual_ms=70)


def _gif(frames: int = 3, side: int = 40, ms: int = 110, loop: "int | None" = 0, seed: int = 0) -> bytes:
    pictures = [Image.new("RGB", (side, side), ((seed + 90 * k) % 256, 45, 230 - 35 * k))
                for k in range(frames)]
    out = io.BytesIO()
    looped = {} if loop is None else {"loop": loop}
    pictures[0].save(out, format="GIF", save_all=frames > 1, append_images=pictures[1:], duration=ms,
                     **looped)
    return out.getvalue()


def _joined(first: bytes, second: bytes) -> bytes:
    """``first`` with the frame of ``second`` after its own. The header still says the size of ``first``."""
    at = second.index(b"\x2c\x00\x00\x00\x00")           # the image descriptor, at 0,0
    bits = second[10] & 7
    colours = second[13:13 + (3 << bits + 1)]
    return first[:-1] + second[at:at + 9] + bytes([0x80 | bits]) + colours + second[at + 10:]


# ── what comes out ───────────────────────────────────────────────────────────────────────────────────

def test_the_webp_has_the_same_frames_and_times():
    data = _gif(frames=4)
    pair = convert_gif(data, limits=LIMITS)
    assert pair.gif == data
    with Image.open(io.BytesIO(pair.webp)) as webp:
        assert (webp.format, webp.n_frames, webp.size, webp.info["loop"]) == ("WEBP", 4, (40, 40), 0)
        webp.load()
        assert webp.info["duration"] == 110
    assert pair.webp[20] & 0x02                          # what a channel reads as animated


@pytest.mark.parametrize("declared, played", [(None, 1), (0, 0), (4, 4)], ids=["none", "for_ever", "four"])
def test_it_plays_as_many_times_as_the_gif(declared, played):
    with Image.open(io.BytesIO(convert_gif(_gif(loop=declared), limits=LIMITS).webp)) as webp:
        assert webp.info["loop"] == played


@pytest.mark.parametrize("ms, shown", [(0, 70), (20, 70), (30, 30), (40, 40)])
def test_a_frame_that_declares_almost_no_time_is_shown_for_the_usual_one(ms, shown):
    with Image.open(io.BytesIO(convert_gif(_gif(ms=ms), limits=LIMITS).webp)) as webp:
        webp.load()
        assert webp.info["duration"] == shown


def test_each_file_is_named_by_its_bytes():
    pair = AnimationPair(gif=b"one", webp=b"two")
    assert pair.shas() == {"gif": hashlib.sha256(b"one").hexdigest(),
                           "webp": hashlib.sha256(b"two").hexdigest()}
    assert set(pair.shas()) == set(an.FILE_MIMES)
    assert "one" not in repr(pair) and "two" not in repr(pair)


def test_two_frames_are_enough():
    with Image.open(io.BytesIO(convert_gif(_gif(frames=2), limits=LIMITS).webp)) as webp:
        assert webp.n_frames == 2


ANIMATED = b"RIFF\0\0\0\0WEBPVP8X\0\0\0\0\x02"


def _saved(monkeypatch, weights: "list[int]", head: bytes = ANIMATED) -> "list[int]":
    """The qualities a conversion asks for, when each WebP weighs what ``weights`` says."""
    asked: "list[int]" = []
    left = iter(weights)

    def save(picture, out, *, quality, **kw):
        asked.append(quality)
        out.write(head.ljust(next(left), b"\0"))

    monkeypatch.setattr(Image.Image, "save", save)
    return asked


def test_a_lower_quality_is_only_tried_while_the_file_is_heavy(monkeypatch):
    data = _gif()
    asked = _saved(monkeypatch, [40_000])
    assert len(convert_gif(data, limits=LIMITS).webp) == 40_000 and asked == [70]
    asked = _saved(monkeypatch, [40_001, 60_000])
    assert len(convert_gif(data, limits=LIMITS).webp) == 60_000 and asked == [70, 30]
    asked = _saved(monkeypatch, [90_000, 60_001])
    with pytest.raises(FileTooBig):
        convert_gif(data, limits=LIMITS)
    assert asked == [70, 30]


@pytest.mark.parametrize("head", [
    ANIMATED[:20] + b"\x10", ANIMATED.replace(b"VP8X", b"VP8 "), ANIMATED.replace(b"VP8X", b"VP8L")],
    ids=["not_said", "one_picture", "one_lossless"])
def test_a_webp_that_does_not_say_it_is_animated_is_not_kept(monkeypatch, head):
    data = _gif()
    assert _saved(monkeypatch, [900]) == [] and convert_gif(data, limits=LIMITS).webp[:21] == ANIMATED
    _saved(monkeypatch, [900], head)
    with pytest.raises(LeagueDataError, match=an.FILE_NOT_ANIMATED):
        convert_gif(data, limits=LIMITS)


# ── what is refused ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data, reason", [
    (b"", an.FILE_INVALID), (None, an.FILE_INVALID), ("GIF89a", an.FILE_INVALID),
    (b"<svg>a lamp</svg>", an.FILE_INVALID),
    (b"\x89PNG\r\n\x1a\n" + b"\0" * 50, an.FILE_INVALID),
    (b"GIF89a" + b"\0" * 50, an.FILE_INVALID), (_gif()[:60], an.FILE_INVALID),
    (_gif(frames=1), an.FILE_NOT_ANIMATED),
    (_gif(side=91), an.FILE_INVALID), (_gif(frames=7), an.FILE_INVALID),
    (b"GIF89a" + b"\0" * 60_000, an.FILE_TOO_BIG),
], ids=["empty", "none", "text", "markup", "png", "zeros", "cut", "one_frame", "wide", "many_frames",
        "heavy"])
def test_a_file_that_is_not_a_small_animation_is_refused(data, reason):
    with pytest.raises(LeagueDataError) as refused:
        convert_gif(data, limits=LIMITS)
    assert str(refused.value) == reason
    assert isinstance(refused.value, FileTooBig) is (reason == an.FILE_TOO_BIG)


def test_the_words_of_a_refusal_and_the_types_do_not_change():
    assert (an.FILE_TOO_BIG, an.FILE_INVALID, an.FILE_NOT_ANIMATED) == (
        "gallery_file_too_big", "gallery_file_invalid", "gallery_file_not_animated")
    assert dict(an.FILE_MIMES) == {"gif": "image/gif", "webp": "image/webp"}


def test_one_picture_is_not_converted_to_be_refused(monkeypatch):
    data = _gif(frames=1)
    asked = _saved(monkeypatch, [900])
    with pytest.raises(LeagueDataError, match=an.FILE_NOT_ANIMATED):
        convert_gif(data, limits=LIMITS)
    assert asked == []


def test_the_library_is_told_the_one_format(monkeypatch):
    asked = []
    opened = Image.open
    monkeypatch.setattr(Image, "open", lambda data, **kw: (asked.append(kw), opened(data, **kw))[1])
    convert_gif(_gif(), limits=LIMITS)
    assert asked == [{"formats": ["GIF"]}]


def test_a_limit_takes_the_very_number_it_says():
    data = _gif(frames=6, side=90)
    exact = replace(LIMITS, max_bytes=max(len(data), 60_000), max_pixels=6 * 90 * 90)
    assert convert_gif(data, limits=exact).gif == data
    assert convert_gif(data, limits=replace(exact, max_bytes=len(data), target_bytes=1)).gif == data
    for tighter in (replace(exact, max_pixels=6 * 90 * 90 - 1), replace(exact, max_bytes=len(data) - 1),
                    replace(exact, max_side=89), replace(exact, max_frames=5)):
        with pytest.raises(LeagueDataError):
            convert_gif(data, limits=tighter)


def test_the_height_of_a_frame_counts_as_its_width():
    pictures = [Image.new("RGB", (10, 91), (k * 80, 10, 10)) for k in range(2)]
    out = io.BytesIO()
    pictures[0].save(out, format="GIF", save_all=True, append_images=pictures[1:], duration=90)
    with pytest.raises(LeagueDataError, match=an.FILE_INVALID):
        convert_gif(out.getvalue(), limits=LIMITS)


def test_many_frames_of_one_picture_are_not_an_animation():
    tables = _gif(frames=1)
    still = tables
    for _ in range(2):
        still = _joined(still, tables)
    with Image.open(io.BytesIO(still)) as picture:
        assert picture.n_frames == 3                     # the control: the GIF does have three
    with pytest.raises(LeagueDataError, match=an.FILE_NOT_ANIMATED):
        convert_gif(still, limits=LIMITS)


def test_a_frame_that_grows_the_picture_is_refused_before_it_is_decoded(monkeypatch):
    data = _joined(_gif(frames=1, side=12), _gif(frames=1, side=1800, seed=70))
    assert len(data) < 40_000 and data[6:10] == b"\x0c\x00\x0c\x00"
    with Image.open(io.BytesIO(data)) as picture:
        assert picture.size == (12, 12)
        picture.seek(1)
        assert picture.size == (1800, 1800)              # the control: the second frame does grow it
    decoded = []
    load = ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load",
                        lambda image: (decoded.append(image.size), load(image))[1])
    with pytest.raises(LeagueDataError, match=an.FILE_INVALID):
        convert_gif(data, limits=LIMITS)
    assert set(decoded) == {(12, 12)}


def test_what_the_library_says_of_a_damaged_file_does_not_come_out(monkeypatch):
    def fail(*args, **kw):
        raise RuntimeError("@@VALUE@@")

    monkeypatch.setattr(Image, "open", fail)
    with pytest.raises(LeagueDataError) as refused:
        convert_gif(_gif(), limits=LIMITS)
    assert str(refused.value) == an.FILE_INVALID
    assert refused.value.__cause__ is None and refused.value.__suppress_context__


# ── without the library ──────────────────────────────────────────────────────────────────────────────

def test_without_pillow_nothing_is_kept_in_place_of_the_animation(monkeypatch):
    data = _gif()
    real = builtins.__import__

    def missing(name, *args, **kw):
        if name.split(".")[0] == "PIL":
            raise ImportError(name)
        return real(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(AnimationUnavailable, match=r"cogno-praxis\[images\]"):
        convert_gif(data, limits=LIMITS)
    with pytest.raises(LeagueDataError):                 # what is not a GIF is refused all the same
        convert_gif(b"no", limits=LIMITS)


def test_a_pillow_without_webp_is_not_the_fault_of_the_file(monkeypatch):
    monkeypatch.setattr(features, "check", lambda name: name != "webp")
    with pytest.raises(AnimationUnavailable):
        convert_gif(_gif(), limits=LIMITS)
    assert not issubclass(AnimationUnavailable, LeagueDataError)


# ── the numbers, and the name of a file ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("field", ["max_bytes", "max_side", "max_pixels", "max_frames", "target_bytes",
                                   "shortest_ms", "usual_ms"])
@pytest.mark.parametrize("value", [0, -1, None, True, 5.0, "5"], ids=repr)
def test_a_limit_is_a_whole_number_above_zero(field, value):
    with pytest.raises(ValueError):
        replace(LIMITS, **{field: value})


@pytest.mark.parametrize("value", [(), [70], (0,), (101,), (70, None), (True,), 70], ids=repr)
def test_the_qualities_are_a_tuple_of_them(value):
    with pytest.raises(ValueError):
        replace(LIMITS, qualities=value)
    assert replace(LIMITS, qualities=(1, 100)).qualities == (1, 100)


def test_no_limit_has_a_default_and_none_changes_later():
    with pytest.raises(TypeError):
        AnimationLimits()
    with pytest.raises(FrozenInstanceError):
        LIMITS.max_bytes = 10 ** 9
    with pytest.raises(FrozenInstanceError):
        AnimationPair(b"", b"").gif = b"x"


@pytest.mark.parametrize("value, yes", [
    ("0f" * 32, True), ("0F" * 32, False), ("0f" * 32 + "\n", False), ("0f" * 31, False),
    ("0f" * 33, False), ("../" + "0f" * 30 + "0", False), ("0g" * 32, False), (None, False),
    (b"0f" * 32, False), ("\uff10f" * 32, False),
], ids=["it", "upper", "line_break", "short", "long", "path", "letter", "none", "bytes", "wide_digit"])
def test_the_name_of_a_file_is_sixty_four_hex_digits(value, yes):
    assert is_sha256(value) is yes
