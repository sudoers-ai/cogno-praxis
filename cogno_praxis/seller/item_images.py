"""Images of ONE catalogue item (a service or a product): the limits, the mandatory re-encode, the
rows, and what happens to them when the catalogue is saved again.

Each image belongs to one item of the catalogue (:mod:`cogno_praxis.scheduler.catalog`), one MAIN
plus up to three extras, JPEG/PNG/WebP up to 2 MB.

**Nothing a client declares is trusted about the bytes.** The accepted set is decided by the
MAGIC bytes, never the extension or the ``Content-Type`` (a ``.jpg`` that is a PDF is
``bad_format``) and the body is read as THAT format and no other, the pixel budget is checked from
the header BEFORE any decode (a 1×1 file that declares 50 000² is refused without allocating), and
every accepted image is RE-ENCODED: only its pixels are kept. The orientation is baked in, the
longest side is clamped, and the output is JPEG (no transparency) or PNG (with it) — a WebP comes
out as one of the two. EXIF and XMP (GPS included), comments, text and the colour profile are not
in it. An image that is still over the ceiling after the re-encode is refused.

**The re-encode needs Pillow**, which the ``images`` extra declares
(``pip install "cogno-praxis[images]"``). It is imported inside :func:`reencode` and nowhere else:
everything else here works without it, and without it :func:`reencode` raises
:class:`ImagingUnavailable`, which says what to install.

Who may add, see or delete an image, and how it is served, is the host's. Nothing here is logged.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

__all__ = [
    "ACCEPTED", "MAX_IMAGES_PER_ITEM", "MAX_IMAGE_BYTES", "MAX_PIXELS", "MAX_SIDE_PX",
    "REASON_BAD_FORMAT", "REASON_DECODE_FAILED", "REASON_NO_ITEM", "REASON_TOO_BIG",
    "REASON_TOO_MANY", "REASON_TOO_MANY_PIXELS", "CatalogImage", "CatalogImageMeta",
    "ImageRefused", "ImagingUnavailable", "InMemoryCatalogImageStore", "apply_catalog_rekey",
    "plan_rekey", "reencode", "rekey_map_from_dicts", "safe_moves", "sniff_format",
]

# ── the limits ───────────────────────────────────────────────────────────────────────────────

#: The ceiling on an image, at both ends: a host stops READING an upload here and refuses it as
#: ``too_big``, and :func:`reencode` refuses a result still over it.
MAX_IMAGE_BYTES = 2 * 1024 * 1024
#: One MAIN plus three extras.
MAX_IMAGES_PER_ITEM = 4
#: Accepted INPUT formats, by magic bytes. WebP is accepted and re-encoded to JPEG/PNG.
ACCEPTED = frozenset({"jpeg", "png", "webp"})
#: The longest side the stored image is clamped to.
MAX_SIDE_PX = 1600
#: The pixel budget, checked from the decoded header BEFORE the pixels are read: a decompression
#: bomb (a tiny file declaring enormous dimensions) is refused without allocating.
MAX_PIXELS = 40_000_000

# ── the closed alphabet of refusals ─────────────────────────────────────────────────────────
#: ``no_item`` is the host's to raise: whether the item exists is asked before an image is read.
REASON_TOO_BIG = "too_big"
REASON_BAD_FORMAT = "bad_format"
REASON_TOO_MANY = "too_many"
REASON_NO_ITEM = "no_item"
REASON_DECODE_FAILED = "decode_failed"
REASON_TOO_MANY_PIXELS = "too_many_pixels"


class ImageRefused(Exception):
    """An image refused, carrying one ``reason`` of the closed alphabet above — a field, never a
    substring of a message, because a caller decides on it."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ImagingUnavailable(ImportError):
    """Pillow is not installed, so an image cannot be re-encoded. It is a deployment fault, not a
    refusal of the image: never an :class:`ImageRefused`, and never a reason to keep the bytes as
    they came."""

    def __init__(self) -> None:
        super().__init__('re-encoding an image needs Pillow: pip install "cogno-praxis[images]"')


def sniff_format(data: bytes) -> "Optional[str]":
    """The image format the MAGIC bytes declare — ``jpeg``/``png``/``webp`` — or ``None``.

    Never the extension, never the ``Content-Type``: a ``.jpg`` that is really a PDF has no image
    magic and is ``None`` here, which the caller refuses as ``bad_format`` before Pillow runs."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def reencode(data: bytes) -> "tuple[str, bytes]":
    """``(mime, bytes)`` of the stored image, or :class:`ImageRefused`.

    The order is load-bearing: the format is decided by magic bytes FIRST (``bad_format``), then
    the pixel budget is read from the header BEFORE any decode (``too_many_pixels``, no
    allocation), then the pixels are decoded (``decode_failed`` on a truncated or corrupt image,
    or on a body that is not of the format its magic bytes declare), the orientation is baked in
    (``ImageOps.exif_transpose``), the longest side is clamped to :data:`MAX_SIDE_PX`, and the
    pixels ALONE are written as JPEG q85 (no transparency) or PNG (with it). A result still over
    :data:`MAX_IMAGE_BYTES` is ``too_big``.

    What travels beside the pixels is taken off before the save, not left to the encoder: which
    entries of ``Image.info`` an encoder writes by itself (a comment, XMP, the colour profile)
    changes from one Pillow version to the next. With no profile, a viewer reads the colours as
    sRGB.

    :class:`ImagingUnavailable` when Pillow is not installed — after the format was judged, so a
    file that is no image is ``bad_format`` with or without it.
    """
    fmt = sniff_format(data)
    if fmt is None or fmt not in ACCEPTED:
        raise ImageRefused(REASON_BAD_FORMAT)
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise ImagingUnavailable() from exc

    img: "Image.Image"
    try:
        # only the format the magic bytes declare: without it Pillow tries every other one next
        img = Image.open(io.BytesIO(data), formats=[fmt.upper()])
        width, height = img.size
    except Image.DecompressionBombError as exc:
        # Pillow's own guard fires at open for an enormous declared size — a bomb caught before
        # a single pixel is read, mapped to our own reason.
        raise ImageRefused(REASON_TOO_MANY_PIXELS) from exc
    except Exception as exc:  # noqa: BLE001 — any failure to even read the header is a bad decode
        raise ImageRefused(REASON_DECODE_FAILED) from exc
    # BEFORE the decode: the header's declared size, not the bytes on disk. A file that declares
    # a size over our budget (but under Pillow's higher default) is refused here, nothing
    # allocated — the two guards together cover both thresholds.
    if width * height > MAX_PIXELS:
        raise ImageRefused(REASON_TOO_MANY_PIXELS)
    try:
        # exif_transpose reads the pixels (and drops the orientation tag); a truncated or corrupt
        # image fails HERE. A DecompressionBombError from Pillow's own guard is a bomb that got
        # past the header check (a format whose size the header understated) — map it to the same
        # reason, never let it escape as an unknown failure.
        img = ImageOps.exif_transpose(img) or img
        img.load()
    except Image.DecompressionBombError as exc:
        raise ImageRefused(REASON_TOO_MANY_PIXELS) from exc
    except ImageRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ImageRefused(REASON_DECODE_FAILED) from exc

    if max(img.size) > MAX_SIDE_PX:
        img.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX))

    # a table of alphas is in `info`, or, as Pillow 13.1 reads it, in the palette itself
    has_alpha = (img.mode in ("RGBA", "LA")
                 or (img.mode == "P" and ("transparency" in img.info
                                          or getattr(img, "has_transparency_data", False))))
    img = img.convert("RGBA" if has_alpha else "RGB")
    img.info.clear()                          # after the convert, which reads the transparency
    out = io.BytesIO()
    if has_alpha:
        img.save(out, format="PNG", optimize=True)
        mime = "image/png"
    else:
        img.save(out, format="JPEG", quality=85)
        mime = "image/jpeg"
    body = out.getvalue()
    if len(body) > MAX_IMAGE_BYTES:
        raise ImageRefused(REASON_TOO_BIG)
    return mime, body


# ── the records and the store ────────────────────────────────────────────────────────────────

@dataclass
class CatalogImage:
    """One stored image, WITH its bytes. ``position`` orders the extras; ``is_main`` marks the one
    and only MAIN (a persistent adapter enforces at most one per item). The bytes are read ONLY
    when one image is served; a listing and a re-key read :class:`CatalogImageMeta` instead, so
    saving a catalogue never pulls every item's images into memory."""

    tenant_id: str
    item_id: str
    mime: str
    content: bytes
    bytes: int
    position: int = 0
    is_main: bool = False
    image_id: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if not self.image_id:
            self.image_id = uuid4().hex

    def summary(self) -> dict:
        """The row without its content — never the bytes, never the item's name."""
        return {"image_id": self.image_id, "mime": self.mime, "bytes": self.bytes,
                "is_main": self.is_main}


@dataclass(frozen=True)
class CatalogImageMeta:
    """One stored image WITHOUT its bytes — what the listing and the re-key read."""

    image_id: str
    item_id: str
    mime: str
    bytes: int
    is_main: bool
    position: int = 0

    def summary(self) -> dict:
        """The row without its content — never the bytes, never the item's name."""
        return {"image_id": self.image_id, "mime": self.mime, "bytes": self.bytes,
                "is_main": self.is_main}


def plan_rekey(existing_item_ids: "set[str]", rekey_map: "Dict[str, str]",
               saved_ids: "set[str]") -> "tuple[Dict[str, str], set[str]]":
    """``(moves, removals)`` for a catalogue save: the ONE rule every catalogue door runs.

    ``rekey_map`` is ``previous_id → new id`` for the rows that carried a ``previous_id``
    (:func:`rekey_map_from_dicts`). An item id is STABLE by name
    (:func:`cogno_praxis.scheduler.catalog.item_id_for`), so an id still present in ``saved_ids``
    keeps its images with no ``previous_id`` needed: a save that re-sends the same names, or that
    sends no ``previous_id`` at all, deletes nothing. For every id that currently has images:

    * in the map → its images move to the new id (dropped when the id did not actually change);
    * else, still in ``saved_ids`` → it STAYS (same name, same id) — nothing moves, nothing goes;
    * else → the item genuinely vanished, and its images are removed and counted.

    One collision would otherwise break the one-main-per-item rule AFTER the catalogue is already
    saved: line A (``previous_id = A``) renamed to item B's name, when B stays as B. The
    catalogue's validator drops A as a duplicate, so A is not saved, yet ``A → B`` is a move onto
    an item that keeps its own images. Merging would give B two mains. So a move whose destination is a STAYER
    (an id present after the save that is not itself moving away) is NOT a move: A's images are
    removed and counted, and B is untouched.
    """
    stayers = {x for x in existing_item_ids
               if x in saved_ids and rekey_map.get(x, x) == x}
    moves: "Dict[str, str]" = {}
    removals: "set[str]" = set()
    for old in existing_item_ids:
        if old in rekey_map and rekey_map[old] != old:
            dest = rekey_map[old]
            if dest in stayers:
                removals.add(old)          # (i) cannot merge onto an item that stays put
            else:
                moves[old] = dest
        elif old in saved_ids:
            continue
        else:
            removals.add(old)
    return moves, removals


def rekey_map_from_dicts(dicts: "List[dict]", saved_ids: "set[str]") -> "Dict[str, str]":
    """``previous_id → new id`` from the rows of a catalogue screen: each row that carries a
    ``previous_id`` and whose (kind, name) produces an id that WAS saved. A door whose rows carry
    no ``previous_id`` hands an empty map — and then every item that re-appears by name STAYS
    (:func:`plan_rekey` with ``saved_ids``); only an item that is truly gone leaves."""
    from cogno_praxis.scheduler.catalog import item_id_for
    out: "Dict[str, str]" = {}
    for d in dicts or ():
        if not isinstance(d, dict):
            continue
        prev = d.get("previous_id")
        if not prev:
            continue
        new_id = item_id_for(str(d.get("kind", "")), str(d.get("name", "")))
        if new_id in saved_ids:
            out[str(prev)] = new_id
    return out


def _meta(image: CatalogImage) -> CatalogImageMeta:
    return CatalogImageMeta(image.image_id, image.item_id, image.mime, image.bytes,
                            image.is_main, image.position)


def safe_moves(moves: "Dict[str, str]",
               occupied: "set[str]") -> "tuple[Dict[str, str], set[str]]":
    """Drop any move that would collide on the one-main-per-item rule, so ``apply_rekey`` can
    NEVER raise after the catalogue is saved. ``(safe, drop)``: a move ``old → new`` is dropped
    (``old``'s images removed) when ``new`` is occupied by an item that is NOT itself moving away,
    or when another move in this batch already claims ``new``. The ONE definition every store runs
    — a defensive net behind :func:`plan_rekey`, which already turns the known rename-to-an-
    existing-name collision into a removal."""
    moving_away = set(moves)
    safe: "Dict[str, str]" = {}
    drop: "set[str]" = set()
    claimed: "set[str]" = set()
    for old, new in moves.items():
        if new != old and ((new in occupied and new not in moving_away) or new in claimed):
            drop.add(old)
        else:
            safe[old] = new
            claimed.add(new)
    return safe, drop


class InMemoryCatalogImageStore:
    """Process-local images, for development and tests; the shape a persistent adapter mirrors."""

    def __init__(self) -> None:
        self._rows: "Dict[str, CatalogImage]" = {}

    async def add_bounded(self, image: CatalogImage, max_images: int) -> CatalogImage:
        """Count, decide position + main, insert. A persistent adapter does this in one step under
        a lock, so two parallel uploads to an empty item cannot both become main and five over a
        near-full item cannot pass the cap. :class:`ImageRefused` (``too_many``) when the item is
        full."""
        n = sum(1 for r in self._rows.values()
                if r.tenant_id == image.tenant_id and r.item_id == image.item_id)
        if n >= max_images:
            raise ImageRefused(REASON_TOO_MANY)
        image.position = n
        image.is_main = (n == 0)
        self._rows[image.image_id] = image
        return image

    async def get(self, tenant_id: str, image_id: str) -> "Optional[CatalogImage]":
        """The ONE read that returns the bytes."""
        row = self._rows.get(image_id)
        return row if row is not None and row.tenant_id == tenant_id else None

    async def list_meta(self, tenant_id: str) -> "List[CatalogImageMeta]":
        """Every image of the tenant WITHOUT its bytes — for the listing and the re-key."""
        rows = [r for r in self._rows.values() if r.tenant_id == tenant_id]
        rows.sort(key=lambda r: (r.item_id, not r.is_main, r.position, r.created_at, r.image_id))
        return [_meta(r) for r in rows]

    async def count_for_item(self, tenant_id: str, item_id: str) -> int:
        return sum(1 for r in self._rows.values()
                   if r.tenant_id == tenant_id and r.item_id == item_id)

    async def set_main(self, tenant_id: str, image_id: str) -> bool:
        target = self._rows.get(image_id)
        if target is None or target.tenant_id != tenant_id:
            return False
        for r in self._rows.values():
            if r.tenant_id == tenant_id and r.item_id == target.item_id:
                r.is_main = (r.image_id == image_id)
        return True

    async def delete(self, tenant_id: str, image_id: str) -> "Optional[CatalogImageMeta]":
        row = self._rows.get(image_id)
        if row is None or row.tenant_id != tenant_id:
            return None
        del self._rows[image_id]
        if row.is_main:
            self._promote_oldest(tenant_id, row.item_id)
        return _meta(row)

    def _promote_oldest(self, tenant_id: str, item_id: str) -> None:
        rest = [r for r in self._rows.values()
                if r.tenant_id == tenant_id and r.item_id == item_id]
        if rest:
            rest.sort(key=lambda r: (r.created_at, r.image_id))
            rest[0].is_main = True

    def _move(self, tenant_id: str, old_item_id: str, new_item_id: str) -> None:
        for r in self._rows.values():
            if r.tenant_id == tenant_id and r.item_id == old_item_id:
                r.item_id = new_item_id

    async def apply_rekey(self, tenant_id: str, moves: "Dict[str, str]",
                          removals: "set[str]") -> int:
        """Delete the vanished items' images, move the renamed ones — TWO phases (old → a temp id
        → new) so an A↔B swap or an A→B→C chain never collides on the one-main-per-item rule. A
        persistent adapter runs this as ONE transaction."""
        removed = 0
        for item_id in set(removals):
            gone = [iid for iid, r in self._rows.items()
                    if r.tenant_id == tenant_id and r.item_id == item_id]
            for iid in gone:
                del self._rows[iid]
            removed += len(gone)
        safe, drop = safe_moves(moves, {r.item_id for r in self._rows.values()
                                        if r.tenant_id == tenant_id})
        for old in drop:                                 # (ii) destination occupied + staying
            gone = [iid for iid, r in self._rows.items()
                    if r.tenant_id == tenant_id and r.item_id == old]
            for iid in gone:
                del self._rows[iid]
            removed += len(gone)
        staging: "List[tuple[str, str]]" = []
        for i, (old, new) in enumerate(safe.items()):
            tmp = f"__cogno_rekey_tmp_{i}_{uuid4().hex}"   # no real item_id can equal it
            self._move(tenant_id, old, tmp)
            staging.append((tmp, new))
        for tmp, new in staging:
            self._move(tenant_id, tmp, new)
        return removed


async def apply_catalog_rekey(store: "Any", tenant_id: str, rekey_map: "Dict[str, str]",
                              saved_ids: "set[str]") -> int:
    """Re-key a tenant's images after a saved catalogue, returning how many were removed. The ONE
    place every catalogue door runs :func:`plan_rekey`; the listing it reads carries NO bytes."""
    existing = {m.item_id for m in await store.list_meta(tenant_id)}
    moves, removals = plan_rekey(existing, rekey_map, set(saved_ids))
    return await store.apply_rekey(tenant_id, moves, removals)
