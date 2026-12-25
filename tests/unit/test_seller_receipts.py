"""``cogno_praxis.seller.receipts``: the pure rules over a payment receipt.

The closed list of file types, the window of days, the verdict (keep / too large / unsupported),
the retention that never reaches an open order, the base64 boundary, and the three sentences,
which are the caller's. No amount, payee, key or bank appears here because the module reads none.

Every id and sentence here is invented.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cogno_praxis.seller import receipts as rc
from cogno_praxis.seller.orders import ORDER_STATUSES, Order

NOW = datetime(2031, 3, 10, 12, 0, tzinfo=timezone.utc)

PHRASES = rc.ReceiptPhrases(
    stored={"en": "Receipt kept.", "fr": "Reçu gardé."},
    refused={"en": "File not kept.", "fr": "Fichier non gardé."},
    room_notice={"en": "{contact} sent a receipt for {ref}.", "fr": "{ref} : reçu de {contact}."},
    default_language="en")


class _Row:
    """An order-like row, for the shapes an :class:`Order` refuses to have."""

    def __init__(self, **kw: object) -> None:
        self.__dict__.update(kw)


def _order(ref: str = "R1", status: str = "charge_sent", days_ago: float = 1.0) -> Order:
    return Order(tenant_id="tenant-a", order_id=ref, ref=ref, identity_id="contact-1",
                 total=Decimal("10.00"), status=status, updated_at=NOW - timedelta(days=days_ago))


# ── the file ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("mime", ["image/jpeg", "image/png", "image/webp", "application/pdf",
                                  "image/JPEG; q=1", " application/pdf ", "IMAGE/PNG;a=b;c=d"])
def test_a_receipt_is_a_jpeg_a_png_a_webp_or_a_pdf(mime):
    assert rc.receipt_is_supported(mime)
    assert rc.classify_receipt(mime=mime, size=1) == rc.ReceiptVerdict(store=True)


@pytest.mark.parametrize("mime", ["image/gif", "image/svg+xml", "text/html", "image/", "image/*",
                                  "text/html; image/png", "application/octet-stream", "", "x", None])
def test_anything_else_is_not_a_receipt(mime):
    assert not rc.receipt_is_supported(mime)
    assert rc.classify_receipt(mime=mime, size=1) == rc.ReceiptVerdict(False, "unsupported")


def test_the_limits_are_five_megabytes_three_files_three_days_and_ninety():
    assert (rc.MAX_RECEIPT_BYTES, rc.MAX_RECEIPTS_PER_ORDER, rc.RECEIPT_WINDOW_DAYS,
            rc.RECEIPT_RETENTION_DAYS) == (5_242_880, 3, 3, 90)


def test_the_ceiling_is_allowed_and_one_byte_over_is_not():
    assert rc.classify_receipt(mime="image/png", size=rc.MAX_RECEIPT_BYTES).store
    over = rc.classify_receipt(mime="image/png", size=rc.MAX_RECEIPT_BYTES + 1)
    assert (over.store, over.reason) == (False, rc.REFUSE_TOO_LARGE)
    # the type is decided first
    assert rc.classify_receipt(mime="text/html",
                               size=rc.MAX_RECEIPT_BYTES + 1).reason == rc.REFUSE_UNSUPPORTED
    assert rc.classify_receipt(mime="image/png", size=11, max_bytes=10).reason == rc.REFUSE_TOO_LARGE
    assert rc.classify_receipt(mime="image/png", size=10, max_bytes=10).store


def test_the_reasons_are_a_closed_set():
    assert rc.RECEIPT_REFUSE_REASONS == (rc.REFUSE_TOO_LARGE, rc.REFUSE_TOO_MANY,
                                         rc.REFUSE_UNSUPPORTED)


# ── the order it is filed against ─────────────────────────────────────────────────────────
def test_the_most_recent_open_charge_inside_the_window_is_the_one():
    rows = [_order("R3", status="paid", days_ago=0.1), _order("R2", days_ago=0.5),
            _order("R1", days_ago=2.0)]
    assert rc.open_charge_for_receipt(rows, NOW).ref == "R2"


@pytest.mark.parametrize("status", [s for s in ORDER_STATUSES if s != "charge_sent"])
def test_an_order_that_awaits_no_payment_is_never_it(status):
    assert rc.open_charge_for_receipt([_order(status=status, days_ago=0.1)], NOW) is None


def test_the_window_includes_its_edge_and_nothing_past_it():
    edge = NOW - timedelta(days=rc.RECEIPT_WINDOW_DAYS)
    assert rc.open_charge_for_receipt([_Row(status="charge_sent", updated_at=edge)], NOW)
    past = _Row(status="charge_sent", updated_at=edge - timedelta(seconds=1))
    assert rc.open_charge_for_receipt([past], NOW) is None
    assert rc.open_charge_for_receipt([past], NOW, window_days=4) is past
    # a negative window is a window of zero days, never one that opens into the future
    assert rc.open_charge_for_receipt([_order(days_ago=1.0)], NOW, window_days=-5) is None


def test_no_order_and_no_moment_are_no_receipt():
    assert rc.open_charge_for_receipt([], NOW) is None
    assert rc.open_charge_for_receipt(None, NOW) is None
    assert rc.open_charge_for_receipt([_Row(status="charge_sent")], NOW) is None
    assert rc.open_charge_for_receipt([_Row()], NOW) is None


def test_a_naive_moment_reads_as_utc_and_created_at_stands_in():
    naive = NOW.replace(tzinfo=None)
    row = _Row(status="charge_sent", updated_at=None, created_at=naive - timedelta(days=1))
    assert rc.open_charge_for_receipt([row], NOW) is row
    assert rc.open_charge_for_receipt([row], naive) is row


# ── the retention ─────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("status,days,expired", [
    ("paid", 91, True), ("cancelled", 91, True), ("paid", 89, False), ("cancelled", 90, False),
    ("charge_sent", 5000, False), ("created", 5000, False)])
def test_only_a_closed_order_past_the_retention_expires(status, days, expired):
    assert rc.receipt_expired(_order(status=status, days_ago=days), NOW) is expired


def test_a_closed_order_with_no_moment_is_kept_and_a_naive_one_reads_as_utc():
    assert rc.receipt_expired(_Row(status="paid", updated_at=None), NOW) is False
    old = _Row(status="paid", updated_at=(NOW - timedelta(days=10)).replace(tzinfo=None))
    assert rc.receipt_expired(old, NOW, retention_days=9) is True
    assert rc.receipt_expired(old, NOW, retention_days=11) is False
    just = _order(status="paid", days_ago=0.01)                 # no retention, nor a negative one
    assert rc.receipt_expired(just, NOW, retention_days=0) is True
    assert rc.receipt_expired(just, NOW, retention_days=-3) is True
    assert rc.receipt_expired(_order(status="paid", days_ago=-1), NOW, retention_days=-3) is False


# ── the bytes ─────────────────────────────────────────────────────────────────────────────
def test_the_bytes_come_back_from_the_text_a_cipher_takes():
    data = bytes(range(256))
    content = rc.encode_content(data)
    assert isinstance(content, str) and content.isascii() and "\n" not in content
    assert rc.decode_content(content) == data
    assert rc.encode_content(b"") == "" and rc.decode_content("") == b""


# ── the sentences ─────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("language,expected", [
    ("en", "Receipt kept."), ("en-US", "Receipt kept."), ("fr", "Reçu gardé."),
    (" FR-ca ", "Reçu gardé."), ("de", "Receipt kept."), ("", "Receipt kept."),
    (None, "Receipt kept."), ("f", "Receipt kept.")])
def test_a_language_is_read_by_its_opening_letters(language, expected):
    assert rc.receipt_stored_phrase(language, PHRASES) == expected


def test_the_longest_code_wins_whatever_the_order():
    stored = {"pt": "A", "PT-br": "B"}
    for table in (stored, dict(reversed(stored.items()))):
        phrases = rc.ReceiptPhrases(stored=table, refused={"pt": "-"}, room_notice={"pt": "-"},
                                    default_language="pt")
        assert rc.receipt_stored_phrase("pt-BR", phrases) == "B"
        assert rc.receipt_stored_phrase("pt-PT", phrases) == "A"


def test_the_refusal_and_the_notice_are_the_callers_words():
    assert rc.receipt_refused_phrase("fr", PHRASES) == "Fichier non gardé."
    assert rc.sales_room_receipt_notice("Contact 1", "REF7", "en", PHRASES) == (
        "Contact 1 sent a receipt for REF7.")
    assert rc.sales_room_receipt_notice("Contact 1", "REF7", "fr", PHRASES) == (
        "REF7 : reçu de Contact 1.")


@pytest.mark.parametrize("label", ["{ref}", "{contact.__class__}", "{", "}}", "{0}", "%s"])
def test_a_brace_in_a_contacts_label_is_printed_and_never_read(label):
    assert rc.sales_room_receipt_notice(label, "REF7", "en", PHRASES) == (
        f"{label} sent a receipt for REF7.")


@pytest.mark.parametrize("change", [
    {"stored": {"fr": "x"}}, {"refused": {}}, {"room_notice": {"fr": "x"}},
    {"stored": {"en": "x", " ": "y"}}, {"room_notice": {"en": "{order}"}},
    {"room_notice": {"en": "{}"}}, {"room_notice": {"en": "{contact"}},
    {"room_notice": {"en": "{contact.nope}"}}])
def test_a_bad_table_is_refused_when_it_is_built(change):
    good = {"stored": PHRASES.stored, "refused": PHRASES.refused,
            "room_notice": PHRASES.room_notice, "default_language": "en"}
    assert rc.ReceiptPhrases(**good) == PHRASES
    with pytest.raises(ValueError, match="ReceiptPhrases"):
        rc.ReceiptPhrases(**{**good, **change})


def test_a_verdict_and_a_table_are_never_edited_in_place():
    for record, field in ((rc.ReceiptVerdict(True), "store"), (PHRASES, "default_language")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, field, "x")


def test_there_is_no_default_sentence():
    with pytest.raises(TypeError):
        rc.ReceiptPhrases()          # type: ignore[call-arg]
    with pytest.raises(TypeError):
        rc.receipt_stored_phrase("en")          # type: ignore[call-arg]


def test_the_module_exports_what_it_names():
    assert all(hasattr(rc, name) for name in rc.__all__)
