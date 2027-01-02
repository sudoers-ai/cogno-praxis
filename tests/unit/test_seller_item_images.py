"""``cogno_praxis.seller.item_images``: the mandatory re-encode, the rows, the re-key on a save.

Nothing a client declares is trusted: the format is the magic bytes', the pixel budget is the
header's and is checked before a decode, and what is stored is always a new JPEG or PNG with no
metadata. The rows keep exactly one main image per item through every upload, deletion, swap and
rename. The item names are invented; every image is generated here.
"""

from __future__ import annotations

import binascii
import dataclasses
import io
import itertools
import os
import re
import struct
import subprocess
import sys
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from cogno_praxis.seller import item_images as ii
from cogno_praxis.seller.item_images import (CatalogImage, ImageRefused, ImagingUnavailable,
                                             InMemoryCatalogImageStore, apply_catalog_rekey,
                                             plan_rekey, reencode, rekey_map_from_dicts,
                                             safe_moves, sniff_format)

T = "tenant-a"
ROOT = Path(__file__).resolve().parent.parent.parent


def _bytes(fmt: str, mode: str = "RGB", size=(24, 24), color=(10, 80, 160), **save) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, fmt, **save)
    return out.getvalue()


def _png_declaring(width: int, height: int) -> bytes:
    """A real 1×1 PNG whose IHDR is patched to declare ``width``×``height`` (CRC fixed): tiny on
    disk, enormous on paper."""
    raw = bytearray(_bytes("PNG", size=(1, 1)))
    struct.pack_into(">II", raw, 16, width, height)
    struct.pack_into(">I", raw, 29, binascii.crc32(bytes(raw[12:29])) & 0xFFFFFFFF)
    return bytes(raw)


def _refusal(data: bytes) -> str:
    with pytest.raises(ImageRefused) as exc:
        reencode(data)
    assert str(exc.value) == exc.value.reason
    return exc.value.reason


# ── what an image is ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("data,fmt", [
    (_bytes("JPEG"), "jpeg"), (_bytes("PNG"), "png"), (_bytes("WEBP"), "webp"),
    (b"%PDF-1.4\n...", None), (b"GIF89a....", None), (b"", None), (b"\xff\xd8", None),
    (b"RIFF\x00\x00\x00\x00WEBP", "webp"), (b"RIFF\x00\x00\x00\x00WAVE", None), (b"RIFF\x00\x00\x00\x00WEB", None)])
def test_the_format_is_the_magic_bytes(data, fmt):
    assert sniff_format(data) == fmt


def test_a_file_that_is_no_image_is_bad_format_and_a_broken_one_is_decode_failed():
    assert _refusal(b"%PDF-1.7\n1 0 obj\n") == ii.REASON_BAD_FORMAT
    assert _refusal(b"") == ii.REASON_BAD_FORMAT
    assert _refusal(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40) == ii.REASON_DECODE_FAILED    # the header
    whole = _bytes("JPEG", size=(400, 400), color=(1, 200, 3))
    assert _refusal(whole[:len(whole) // 2]) == ii.REASON_DECODE_FAILED                # the pixels


def test_an_enormous_declared_size_is_refused_before_a_decode(monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("a pixel was read")
    monkeypatch.setattr("PIL.ImageOps.exif_transpose", never)
    assert _refusal(_png_declaring(50_000, 50_000)) == ii.REASON_TOO_MANY_PIXELS     # Pillow's own
    assert _refusal(_png_declaring(7_000, 7_000)) == ii.REASON_TOO_MANY_PIXELS       # this budget


@pytest.mark.parametrize("raised,reason", [
    (Image.DecompressionBombError("bomb"), ii.REASON_TOO_MANY_PIXELS),
    (OSError("cut short"), ii.REASON_DECODE_FAILED),
    (ImageRefused(ii.REASON_TOO_BIG), ii.REASON_TOO_BIG)])
def test_a_failure_while_the_pixels_are_read_has_a_reason(monkeypatch, raised, reason):
    def fail(_img):
        raise raised
    monkeypatch.setattr("PIL.ImageOps.exif_transpose", fail)
    assert _refusal(_bytes("PNG")) == reason


def test_the_body_is_read_as_the_format_its_magic_bytes_declare():
    """The eight bytes of a PNG in front of a Photo CD, which Pillow finds by what is 2,048 bytes
    in: without the format it was told, it decodes as an image nobody accepted."""
    body = bytearray(96 * 2048 + 768 * 512 * 3 // 2)       # its header, and one picture's planes
    body[2048:2052] = b"PCD_"
    data = b"\x89PNG\r\n\x1a\n" + bytes(body[8:])
    assert len(data) < ii.MAX_IMAGE_BYTES and sniff_format(data) == "png"
    with Image.open(io.BytesIO(data)) as other:            # the control: it does decode
        other.load()
        assert (other.format, other.size) == ("PCD", (768, 512))
    assert _refusal(data) == ii.REASON_DECODE_FAILED


@pytest.mark.parametrize("fmt", sorted(ii.ACCEPTED))
def test_pillow_is_told_the_one_format(fmt, monkeypatch):
    asked = []
    real = Image.open

    def spy(fp, mode="r", formats=None):
        asked.append(formats)
        return real(fp, mode, formats)
    data = _bytes(fmt.upper())
    monkeypatch.setattr(Image, "open", spy)
    reencode(data)
    assert asked == [[fmt.upper()]]


# ── what is stored ────────────────────────────────────────────────────────────────────────
#: What an image carries beside its pixels, each with a word of its own in it. The GPS position is
#: written twice, as cameras and editors do: as EXIF tags, and as XMP.
XMP = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-'
       b'syntax-ns#"><rdf:Description xmlns:exif="http://ns.adobe.com/exif/1.0/" '
       b'exif:GPSLatitude="12,34.5S" exif:UserComment="SENTINEL-XMP"/></rdf:RDF></x:xmpmeta>')
ICC = b"\x00\x00\x02\x00SENTINEL-ICC" + b"\x00" * 496
WORDS = (b"SENTINEL", b"GPSLatitude", b"Exif\x00\x00", b"ICC_PROFILE", b"xmpmeta", b"Photoshop")


def _exif() -> bytes:
    exif = Image.new("RGB", (1, 1)).getexif()
    exif[0x010F] = "SENTINEL-EXIF"                         # Make
    exif[0x8825] = {1: "S", 2: (12.0, 34.0, 30.0), 3: "W", 4: (56.0, 7.0, 8.0)}
    return exif.tobytes()


def _jpeg_with(everything: "list[tuple[int, bytes]]", mode: str = "RGB") -> bytes:
    """A JPEG with the segments ``everything`` put in by hand, so what Pillow writes by itself is
    not what decides the test."""
    raw = _bytes("JPEG", mode, color=9 if mode == "L" else (10, 80, 160))
    segments = b"".join(b"\xff" + bytes([marker]) + struct.pack(">H", len(payload) + 2) + payload
                        for marker, payload in everything)
    return raw[:2] + segments + raw[2:]


def _png_with(chunks: "list[tuple[bytes, bytes]]", **image: object) -> bytes:
    return _dressed(_bytes("PNG", **image), chunks)        # type: ignore[arg-type]


def _dressed(raw: bytes, chunks: "list[tuple[bytes, bytes]]") -> bytes:
    """The PNG ``raw`` with ``chunks`` put in by hand."""
    more = b"".join(struct.pack(">I", len(body)) + kind + body
                    + struct.pack(">I", binascii.crc32(kind + body) & 0xFFFFFFFF)
                    for kind, body in chunks)
    return raw[:33] + more + raw[33:]                      # after IHDR


def _segments(jpeg: bytes) -> "list[int]":
    """The markers of a JPEG up to its pixels."""
    at, found = 2, []
    while at < len(jpeg):
        assert jpeg[at] == 0xFF
        marker, size = jpeg[at + 1], struct.unpack_from(">H", jpeg, at + 2)[0]
        found.append(marker)
        if marker == 0xDA:                                 # the scan: only pixels from here on
            break
        at += 2 + size
    return found


def _chunks(png: bytes) -> "list[bytes]":
    at, found = 8, []
    while at < len(png):
        size, kind = struct.unpack_from(">I4s", png, at)
        found.append(kind)
        at += 12 + size
    return found


def _webp(**save: object) -> bytes:
    return _bytes("WEBP", exif=_exif(), icc_profile=ICC, xmp=XMP, **save)   # type: ignore[arg-type]


JPEG_META = [(0xE1, _exif()), (0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + XMP),
             (0xE2, b"ICC_PROFILE\x00\x01\x01" + ICC), (0xFE, b"SENTINEL-COMMENT"),
             (0xED, b"Photoshop 3.0\x008BIM\x04\x04\x00\x00\x00\x00\x00\x0cSENTINEL-PTC")]
PNG_META = [(b"iCCP", b"p\x00\x00" + zlib.compress(ICC)), (b"eXIf", _exif()[6:]),
            (b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + XMP),
            (b"tEXt", b"Comment\x00SENTINEL-COMMENT"),
            (b"zTXt", b"Author\x00\x00" + zlib.compress(b"SENTINEL-AUTHOR")),
            (b"tIME", struct.pack(">H5B", 2031, 3, 9, 1, 2, 3)),
            (b"pHYs", struct.pack(">IIB", 3000, 3000, 1))]


@pytest.mark.parametrize("data", [
    _jpeg_with(JPEG_META), _jpeg_with(JPEG_META, "L"), _png_with(PNG_META),
    _png_with(PNG_META, mode="RGBA", color=(1, 2, 3, 4)), _png_with(PNG_META, mode="LA", color=(5, 6)),
    _webp(), _webp(mode="RGBA", color=(1, 2, 3, 4), lossless=True),
], ids=["jpeg", "jpeg_grey", "png", "png_alpha", "png_grey_alpha", "webp", "webp_alpha"])
def test_nothing_but_the_pixels_is_stored(data):
    """EXIF, XMP, the comment, the text and the colour profile. Read from the BYTES, segment by
    segment: what an encoder writes by itself is not the same in every Pillow, and what one version
    does not read back it may still have written."""
    source = Image.open(io.BytesIO(data))
    assert source.info.get("icc_profile") == ICC and source.getexif()       # the control
    assert any(word in data for word in WORDS)
    mime, out = reencode(data)
    if mime == "image/jpeg":
        assert set(_segments(out)) <= {0xE0, 0xDB, 0xC0, 0xC2, 0xC4, 0xDA}  # JFIF, then the tables
        assert out[6:11] == b"JFIF\x00" and out[13:18] == b"\x00\x00\x01\x00\x01"   # no resolution
    else:
        assert set(_chunks(out)) == {b"IHDR", b"IDAT", b"IEND"}
    assert not any(word in out for word in WORDS), mime
    stored = Image.open(io.BytesIO(out))
    assert not stored.getexif()
    assert set(stored.info) <= {"jfif", "jfif_version", "jfif_unit", "jfif_density"}


def test_the_pixels_are_the_ones_that_came():
    """Taking the rest off moves no colour: the bytes are those of the same picture without it."""
    clean = _bytes("PNG", "RGBA", size=(30, 20), color=(10, 200, 30, 40))
    dressed = _png_with(PNG_META, mode="RGBA", size=(30, 20), color=(10, 200, 30, 40))
    assert reencode(dressed) == reencode(clean)
    assert reencode(_jpeg_with(JPEG_META)) == reencode(_jpeg_with([]))


@pytest.mark.parametrize("transparency,alphas", [
    (2, (255, 255, 0, 255)), (bytes([0, 70, 190]), (0, 70, 190, 255))], ids=["one", "table"])
def test_a_palette_keeps_its_transparency(transparency, alphas):
    """A palette PNG says how transparent each colour is BESIDE its pixels, among what is taken off:
    it is in the pixels before that goes. One colour gone, or an alpha for each."""
    colours = [(200, 10, 20), (30, 180, 40), (50, 60, 170), (7, 8, 9)]
    picture = [(x // 2 + y) % 4 for y in range(16) for x in range(20)]
    drawn, raw = Image.new("P", (20, 16)), io.BytesIO()
    drawn.putpalette([part for colour in colours for part in colour])
    drawn.putdata(picture)
    drawn.save(raw, "PNG", transparency=transparency)
    data = _dressed(raw.getvalue(), PNG_META)
    came = Image.open(io.BytesIO(data))
    assert came.mode == "P" and "icc_profile" in came.info                  # the control, and that
    assert came.convert("RGBA").getchannel("A").getextrema()[0] < 255      # it came transparent
    mime, out = reencode(data)
    stored = Image.open(io.BytesIO(out))
    assert (mime, stored.mode, stored.size) == ("image/png", "RGBA", (20, 16))
    assert list(stored.getdata()) == [(*colours[at], alphas[at]) for at in picture]
    assert set(_chunks(out)) == {b"IHDR", b"IDAT", b"IEND"}
    assert not any(word in out for word in WORDS) and not stored.info


def test_a_jpeg_loses_every_tag_and_keeps_its_orientation():
    im = Image.new("RGB", (40, 20), (1, 2, 3))
    exif = im.getexif()
    exif[0x0110] = "a camera"                              # Model
    exif[0x0112] = 6                                       # Orientation: turn 90°
    exif.get_ifd(0x8825)[1] = "N"                          # a GPS tag
    raw = io.BytesIO()
    im.save(raw, "JPEG", exif=exif, icc_profile=ICC, comment=b"a comment")
    came = Image.open(io.BytesIO(raw.getvalue()))
    assert came.getexif() and {"comment", "icc_profile"} <= set(came.info)      # the control
    mime, out = reencode(raw.getvalue())
    stored = Image.open(io.BytesIO(out))
    assert mime == "image/jpeg" and not stored.getexif()
    assert not any(word in out for word in (b"a camera", b"a comment", *WORDS))
    assert not {"comment", "icc_profile", "exif", "xmp"} & set(stored.info)
    assert stored.size == (20, 40)                         # the turn is in the pixels now


@pytest.mark.parametrize("data,mime,fmt", [
    (_bytes("WEBP"), "image/jpeg", "jpeg"), (_bytes("PNG"), "image/jpeg", "jpeg"),
    (_bytes("JPEG"), "image/jpeg", "jpeg"), (_bytes("PNG", "L", color=9), "image/jpeg", "jpeg"),
    (_bytes("PNG", "P", color=3), "image/jpeg", "jpeg"),
    (_bytes("PNG", "RGBA", color=(0, 0, 0, 0)), "image/png", "png"),
    (_bytes("PNG", "LA", color=(5, 0)), "image/png", "png"),
    (_bytes("PNG", "P", color=3, transparency=3), "image/png", "png"),
    (_bytes("WEBP", "RGBA", color=(9, 9, 9, 10), lossless=True), "image/png", "png")])
def test_what_comes_out_is_a_png_with_transparency_and_a_jpeg_without(data, mime, fmt):
    got, out = reencode(data)
    assert (got, sniff_format(out)) == (mime, fmt)


def test_the_jpeg_is_written_at_quality_85_and_the_png_optimised():
    for mode, fmt, options in (("RGB", "JPEG", {"quality": 85}), ("RGBA", "PNG", {"optimize": True})):
        noise = Image.frombytes(mode, (64, 64), os.urandom(64 * 64 * len(mode)))
        source, want = io.BytesIO(), io.BytesIO()
        noise.save(source, "PNG")
        noise.save(want, fmt, **options)
        assert reencode(source.getvalue())[1] == want.getvalue(), fmt


def test_a_long_side_is_clamped_and_a_short_one_is_left():
    assert Image.open(io.BytesIO(reencode(_bytes("PNG", size=(3200, 100)))[1])).size == (1600, 50)
    assert Image.open(io.BytesIO(reencode(_bytes("PNG", size=(1600, 9)))[1])).size == (1600, 9)


def test_a_result_still_over_the_ceiling_is_refused():
    side = 900                                             # noise with alpha: a PNG it cannot shrink
    raw = io.BytesIO()
    Image.frombytes("RGBA", (side, side), os.urandom(side * side * 4)).save(raw, "PNG")
    assert len(raw.getvalue()) > ii.MAX_IMAGE_BYTES
    assert _refusal(raw.getvalue()) == ii.REASON_TOO_BIG


def test_the_limits_and_their_edges(monkeypatch):
    assert (ii.MAX_IMAGE_BYTES, ii.MAX_IMAGES_PER_ITEM, ii.MAX_SIDE_PX, ii.MAX_PIXELS) == (
        2_097_152, 4, 1600, 40_000_000)
    data = _bytes("PNG", size=(24, 24))
    _mime, out = reencode(data)
    monkeypatch.setattr(ii, "MAX_PIXELS", 24 * 24)
    monkeypatch.setattr(ii, "MAX_IMAGE_BYTES", len(out))
    assert reencode(data) == ("image/jpeg", out)                     # at both edges it is kept
    monkeypatch.setattr(ii, "MAX_IMAGE_BYTES", len(out) - 1)
    assert _refusal(data) == ii.REASON_TOO_BIG
    monkeypatch.setattr(ii, "MAX_PIXELS", 24 * 24 - 1)
    assert _refusal(data) == ii.REASON_TOO_MANY_PIXELS


# ── the optional extra ────────────────────────────────────────────────────────────────────
def test_without_pillow_the_reencode_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)
    with pytest.raises(ImagingUnavailable, match=re.escape('pip install "cogno-praxis[images]"')):
        reencode(b"\xff\xd8\xff" + b"\x00" * 20)
    assert issubclass(ImagingUnavailable, ImportError)
    assert not issubclass(ImagingUnavailable, ImageRefused)
    with pytest.raises(ImageRefused) as exc:               # judged before Pillow is asked for
        reencode(b"%PDF-1.7")
    assert exc.value.reason == ii.REASON_BAD_FORMAT


def test_the_module_imports_and_the_rows_work_without_pillow():
    code = ("import sys; sys.modules['PIL'] = None\n"
            "import asyncio\n"
            "from cogno_praxis.seller.item_images import CatalogImage, InMemoryCatalogImageStore\n"
            "s = InMemoryCatalogImageStore()\n"
            "i = CatalogImage('t', 'service:x', 'image/png', b'a', 1)\n"
            "assert asyncio.run(s.add_bounded(i, 4)).is_main\n"
            "print('ok')\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(ROOT)}, cwd=ROOT)
    assert done.stdout == "ok\n", done.stderr


def test_the_images_extra_declares_pillow_and_so_does_dev():
    """These tests need Pillow, which CI installs through ``dev``; a user gets it through
    ``images``."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for extra in ("images", "dev"):
        block = re.search(rf"^{extra} = \[(.*?)^\]", text, re.M | re.S)
        assert block and '"Pillow>=' in block.group(1), extra
    base = re.search(r"^dependencies = \[(.*?)^\]", text, re.M | re.S)
    assert base and "pillow" not in base.group(1).lower()


# ── the rows ──────────────────────────────────────────────────────────────────────────────
def _image(item: str = "service:a", tenant: str = T, **kw) -> CatalogImage:
    return CatalogImage(tenant, item, "image/jpeg", b"x", 1, **kw)


def test_a_new_row_is_nobodys_main_and_has_an_id_and_a_listed_one_is_never_edited():
    a, b = _image(), _image(image_id="given")
    assert (a.position, a.is_main, b.image_id) == (0, False, "given")
    assert a.image_id and a.image_id != _image().image_id
    meta = ii.CatalogImageMeta("i", "service:a", "image/png", 1, True)
    assert meta.position == 0
    with pytest.raises(dataclasses.FrozenInstanceError):
        meta.is_main = False          # type: ignore[misc]


async def test_the_first_image_is_the_main_one_and_the_item_has_a_cap():
    store = InMemoryCatalogImageStore()
    rows = [await store.add_bounded(_image(), ii.MAX_IMAGES_PER_ITEM)
            for _ in range(ii.MAX_IMAGES_PER_ITEM)]
    assert [(r.is_main, r.position) for r in rows] == [(True, 0), (False, 1), (False, 2), (False, 3)]
    with pytest.raises(ImageRefused) as exc:
        await store.add_bounded(_image(), ii.MAX_IMAGES_PER_ITEM)
    assert exc.value.reason == ii.REASON_TOO_MANY
    assert (await store.add_bounded(_image("service:b"), 4)).is_main          # per item…
    assert (await store.add_bounded(_image(tenant="tenant-b"), 4)).is_main    # …and per tenant
    assert await store.count_for_item(T, "service:a") == 4
    assert await store.count_for_item("tenant-b", "service:a") == 1


async def test_a_listing_carries_no_bytes_and_a_row_is_read_in_its_tenant():
    store = InMemoryCatalogImageStore()
    a = await store.add_bounded(_image(), 4)
    b = await store.add_bounded(_image(), 4)
    assert await store.set_main(T, b.image_id)
    listed = await store.list_meta(T)
    assert [m.image_id for m in listed] == [b.image_id, a.image_id]           # the main first
    assert not hasattr(listed[0], "content")
    want = {"image_id": b.image_id, "mime": "image/jpeg", "bytes": 1, "is_main": True}
    assert listed[0].summary() == b.summary() == want
    assert (await store.get(T, a.image_id)).content == b"x"
    assert await store.get("tenant-b", a.image_id) is None
    assert await store.list_meta("tenant-b") == []
    assert await store.set_main("tenant-b", a.image_id) is False
    assert await store.set_main(T, "nope") is False


async def test_choosing_a_main_image_touches_one_item_of_one_tenant():
    store = InMemoryCatalogImageStore()
    first, second = await store.add_bounded(_image(), 4), await store.add_bounded(_image(), 4)
    other_item = await store.add_bounded(_image("service:b"), 4)
    other_tenant = await store.add_bounded(_image(tenant="tenant-b"), 4)
    assert await store.set_main(T, second.image_id)
    assert [r.is_main for r in (first, second, other_item, other_tenant)] == [
        False, True, True, True]


async def test_deleting_the_main_image_promotes_the_oldest_one_left():
    store = InMemoryCatalogImageStore()
    t0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
    main = await store.add_bounded(_image(created_at=t0 + timedelta(days=5)), 4)
    newer = await store.add_bounded(_image(created_at=t0 + timedelta(days=2)), 4)
    older = await store.add_bounded(_image(created_at=t0 + timedelta(days=1)), 4)
    # Each deletion promotes within its own item and tenant, asked after EACH one: at the end two
    # promotions in the wrong place would hide each other.
    rows = [main, newer, older]

    def mains() -> "set[str]":
        return {r.image_id for r in rows if r.is_main}

    want = {main.image_id}
    for item, tenant in (("service:b", T), ("service:a", "tenant-b")):
        first = await store.add_bounded(_image(item, tenant=tenant, created_at=t0), 4)
        left = await store.add_bounded(_image(item, tenant=tenant, created_at=t0), 4)
        rows.append(left)
        assert mains() == want
        await store.delete(tenant, first.image_id)
        want.add(left.image_id)
        assert mains() == want
    assert await store.delete("tenant-b", main.image_id) is None
    gone = await store.delete(T, main.image_id)
    assert gone is not None and gone.image_id == main.image_id
    rows.remove(main)
    assert mains() == want - {main.image_id} | {older.image_id}
    assert [(m.image_id, m.is_main) for m in await store.list_meta(T)
            if m.item_id == "service:a"] == [(older.image_id, True), (newer.image_id, False)]
    await store.delete(T, newer.image_id)                                     # not the main
    await store.delete(T, older.image_id)                                     # the last one
    assert {m.item_id for m in await store.list_meta(T)} == {"service:b"}
    assert await store.delete(T, older.image_id) is None


# ── the re-key on a save ──────────────────────────────────────────────────────────────────
def test_a_rename_moves_a_name_that_stays_keeps_and_only_what_is_gone_is_removed():
    existing = {"service:a", "service:b", "product:gone"}
    assert plan_rekey(existing, {"service:a": "service:a2"}, {"service:a2", "service:b"}) == (
        {"service:a": "service:a2"}, {"product:gone"})
    assert plan_rekey(existing, {}, existing) == ({}, set())          # the same names, no ids sent
    assert plan_rekey(existing, {"service:a": "service:a"}, existing) == ({}, set())
    assert plan_rekey(existing, {}, set()) == ({}, existing)


def test_a_rename_onto_an_item_that_stays_is_a_removal_and_never_a_merge():
    assert plan_rekey({"service:a", "service:b"}, {"service:a": "service:b"}, {"service:b"}) == (
        {}, {"service:a"})
    # …while a swap is two moves
    swap = {"service:a": "service:b", "service:b": "service:a"}
    assert plan_rekey(set(swap), swap, set(swap)) == (swap, set())


def test_the_map_reads_previous_ids_of_rows_that_were_saved():
    rows = [{"kind": "service", "name": "Item Novo", "previous_id": "service:item"},
            {"kind": "product", "name": "Gel"}, {"kind": "service", "name": "Lost",
                                                 "previous_id": "service:x"}, "not a row", None]
    saved = {"service:item_novo", "product:gel"}
    assert rekey_map_from_dicts(rows, saved) == {"service:item": "service:item_novo"}
    assert rekey_map_from_dicts(None, saved) == {}


def test_a_move_that_would_give_an_item_two_mains_is_dropped():
    assert safe_moves({"a": "b"}, {"a", "b"}) == ({}, {"a"})                  # b stays put
    assert safe_moves({"a": "b", "b": "c"}, {"a", "b"}) == ({"a": "b", "b": "c"}, set())
    assert safe_moves({"a": "c", "b": "c"}, {"a", "b"}) == ({"a": "c"}, {"b"})   # c is claimed
    assert safe_moves({"a": "a"}, {"a"}) == ({"a": "a"}, set())


async def test_a_save_moves_and_removes_and_leaves_one_main_per_item():
    """Every map of three items onto four names, with every subset saved: whatever the save, an
    item with images has exactly one main and no other tenant's row moves."""
    items, names = ["a", "b", "c"], ["a", "b", "c", "d"]
    checked = 0
    for targets in itertools.product([None, *names], repeat=3):
        rekey = {old: new for old, new in zip(items, targets) if new is not None}
        for keep in range(16):
            saved = {n for i, n in enumerate(names) if keep >> i & 1}
            store = InMemoryCatalogImageStore()
            mine: "dict[str, list[CatalogImage]]" = {item: [] for item in items}
            for item in items * 2:
                mine[item].append(await store.add_bounded(_image(item), 4))
            other = await store.add_bounded(_image("a", tenant="tenant-b"), 4)
            removed = await apply_catalog_rekey(store, T, rekey, saved)
            left = await store.list_meta(T)
            assert removed + len(left) == 6
            where = {m.image_id: m.item_id for m in left}
            for item in items:
                landed = {where.get(i.image_id) for i in mine[item]}
                new = rekey.get(item, item)
                if new == item:                  # not renamed: it stays if saved, else it is gone
                    assert landed == {item if item in saved else None}, (rekey, saved, item)
                else:                            # renamed: where it was sent, or nowhere
                    assert landed in ({new}, {None}), (rekey, saved, item)
            for item in {m.item_id for m in left}:
                rows = [m for m in left if m.item_id == item]
                assert (len(rows), sum(m.is_main for m in rows)) == (2, 1), (rekey, saved, item)
            assert (await store.get("tenant-b", other.image_id)).item_id == "a"
            checked += 1
    assert checked == 125 * 16


async def test_a_swap_and_a_chain_land_with_their_new_items():
    store = InMemoryCatalogImageStore()
    a, b = await store.add_bounded(_image("a"), 4), await store.add_bounded(_image("b"), 4)
    assert await store.apply_rekey(T, {"a": "b", "b": "a"}, set()) == 0
    assert (a.item_id, b.item_id) == ("b", "a")
    assert await store.apply_rekey(T, {"b": "a", "a": "c"}, set()) == 0
    assert (a.item_id, b.item_id) == ("a", "c")
    # the net under the plan: an unplanned merge removes the mover's images and counts them
    assert await store.apply_rekey(T, {"a": "c"}, set()) == 1
    assert [m.image_id for m in await store.list_meta(T)] == [b.image_id]


def test_the_module_exports_what_it_names():
    assert all(hasattr(ii, name) for name in ii.__all__)
