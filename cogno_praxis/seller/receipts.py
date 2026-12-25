"""Payment receipts — the PURE rules over a file a contact sends to show they paid.

Everything here is pure: no store, no turn, no I/O, and nothing is ever logged. The bytes, the
file name and the contact's words never pass through a log line of this module, because it has
none; a caller that records an event logs a digest and a count, never a value it read here.

**A receipt is evidence for the team, not a payment.** Nothing here reads what the file says — no
amount, no payee, no date — and nothing here moves an order. The rules answer four questions:

* :func:`receipt_is_supported` — is this file a kind of receipt at all (an image or a PDF, from a
  closed list);
* :func:`open_charge_for_receipt` — which order it would be filed against: the contact's most
  recent one still awaiting payment, inside a window of days (``None`` when there is none, and
  then the file is not a receipt);
* :func:`classify_receipt` — keep it, or refuse it for a reason of a closed set;
* :func:`receipt_expired` — may it be deleted: only when its order is closed and the retention has
  passed, never while the order is still open.

**The sentences are the caller's.** The three things a person may read about a receipt — the
contact's "stored" and "refused", the team's notice — are :class:`ReceiptPhrases`, which has no
default: a host that sends them writes them, in its own languages.

The bytes travel as base64 in a ``str`` (:func:`encode_content` / :func:`decode_content`), so a
cipher that takes text can encrypt them at rest unchanged.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

__all__ = [
    "MAX_RECEIPTS_PER_ORDER", "MAX_RECEIPT_BYTES", "RECEIPT_REFUSE_REASONS",
    "RECEIPT_RETENTION_DAYS", "RECEIPT_WINDOW_DAYS", "REFUSE_TOO_LARGE", "REFUSE_TOO_MANY",
    "REFUSE_UNSUPPORTED", "SUPPORTED_RECEIPT_MIMES", "ReceiptPhrases", "ReceiptVerdict",
    "classify_receipt", "decode_content", "encode_content", "open_charge_for_receipt",
    "receipt_expired", "receipt_is_supported", "receipt_refused_phrase", "receipt_stored_phrase",
    "sales_room_receipt_notice",
]

# ── the limits ────────────────────────────────────────────────────────────────────────────
#: The per-file ceiling: 5 MB. A larger file is refused with ``too_large``.
MAX_RECEIPT_BYTES = 5 * 1024 * 1024
#: At most 3 receipts per order; the 4th is refused with ``too_many``.
MAX_RECEIPTS_PER_ORDER = 3
#: A file counts as a receipt only while the order is awaiting payment AND no more than this many
#: days after the charge went out (the order entered ``charge_sent``).
RECEIPT_WINDOW_DAYS = 3
#: A receipt may be deleted this many days after its order was paid or cancelled. The deadline
#: never applies to an order still in ``charge_sent``.
RECEIPT_RETENTION_DAYS = 90

#: The CLOSED set of refusal reasons — for the host's log and routes. The contact always reads the
#: SAME sentence (:func:`receipt_refused_phrase`), never the reason.
REFUSE_TOO_LARGE = "too_large"
REFUSE_TOO_MANY = "too_many"
REFUSE_UNSUPPORTED = "unsupported"
RECEIPT_REFUSE_REASONS = (REFUSE_TOO_LARGE, REFUSE_TOO_MANY, REFUSE_UNSUPPORTED)

#: The CLOSED allowlist of MIME types: a receipt is an image (JPEG, PNG, WebP) or a PDF, and
#: nothing else. A ``text/html`` or a generic document a channel labels as media is refused with
#: ``unsupported``.
SUPPORTED_RECEIPT_MIMES = (
    "image/jpeg", "image/png", "image/webp", "application/pdf",
)


def receipt_is_supported(mime: str) -> bool:
    """Is ``mime`` a kind of receipt — one of :data:`SUPPORTED_RECEIPT_MIMES`.

    The MIME is folded (lower-case, parameters dropped) so ``image/JPEG; q=1`` and ``image/jpeg``
    decide the same. It is what the channel DECLARED: a host that shows the file back serves it
    under the same closed list and never as HTML."""
    base = (mime or "").split(";", 1)[0].strip().lower()
    return base in SUPPORTED_RECEIPT_MIMES


def _as_aware(dt: datetime) -> datetime:
    """A naive datetime read as UTC, so the window arithmetic never mixes aware and naive."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _charge_sent_at(order: Any) -> "Optional[datetime]":
    """When the order's charge went out — it entered ``charge_sent`` and has not moved since, so
    its ``updated_at`` is that moment; ``created_at`` is the fallback when a store left it unset."""
    when = getattr(order, "updated_at", None) or getattr(order, "created_at", None)
    return None if when is None else _as_aware(when)


def open_charge_for_receipt(orders: "Optional[Sequence[Any]]", now: datetime, *,
                            window_days: int = RECEIPT_WINDOW_DAYS) -> "Optional[Any]":
    """The order a receipt would be filed against, or ``None``.

    ``orders`` is what ``OrderStore.list(tenant_id, identity_id=…)`` returns, most recent first.
    The order is the contact's MOST RECENT one still in ``charge_sent`` whose charge went out no
    more than ``window_days`` ago. ``None`` when they have no such order — the file is then not a
    receipt, and the caller treats it as it treats any other file."""
    cutoff = _as_aware(now) - timedelta(days=max(0, int(window_days)))
    for o in orders or ():
        if str(getattr(o, "status", "") or "") != "charge_sent":
            continue
        sent_at = _charge_sent_at(o)
        if sent_at is not None and sent_at >= cutoff:
            return o
    return None


@dataclass(frozen=True)
class ReceiptVerdict:
    """What :func:`classify_receipt` decided. ``store`` → keep it; otherwise ``reason`` is one of
    :data:`RECEIPT_REFUSE_REASONS`."""

    store: bool
    reason: str = ""


def classify_receipt(*, mime: str, size: int,
                     max_bytes: int = MAX_RECEIPT_BYTES) -> ReceiptVerdict:
    """The verdict over an already-fetched file's TYPE and SIZE. Refuses an unsupported type
    first, then a file over ``max_bytes``.

    The per-order cap (:data:`MAX_RECEIPTS_PER_ORDER`, ``too_many``) is NOT decided here: it is
    read and written as ONE atomic step in the store's ``put``
    (:mod:`cogno_praxis.seller.receipt_store`), because two files sent at once must not both read
    a count of zero."""
    if not receipt_is_supported(mime):
        return ReceiptVerdict(store=False, reason=REFUSE_UNSUPPORTED)
    if int(size) > max_bytes:
        return ReceiptVerdict(store=False, reason=REFUSE_TOO_LARGE)
    return ReceiptVerdict(store=True)


def receipt_expired(order: Any, now: datetime, *,
                    retention_days: int = RECEIPT_RETENTION_DAYS) -> bool:
    """Is a receipt of ``order`` past its retention?

    ``True`` only when the order is CLOSED (``paid`` or ``cancelled``) AND it closed more than
    ``retention_days`` ago. A receipt of an order still in ``charge_sent`` is NEVER expired,
    whatever its age: the team may still need it. An order with no ``updated_at`` has no deadline
    to read, and is kept."""
    status = str(getattr(order, "status", "") or "")
    if status not in ("paid", "cancelled"):
        return False
    closed_at = getattr(order, "updated_at", None)
    if closed_at is None:
        return False
    return _as_aware(closed_at) < _as_aware(now) - timedelta(days=max(0, int(retention_days)))


# ── the base64 boundary (so a text cipher encrypts the bytes unchanged) ─────────────────────
def encode_content(data: bytes) -> str:
    """The receipt bytes as a base64 ``str`` — the form a store encrypts at rest."""
    return base64.b64encode(data).decode("ascii")


def decode_content(content: str) -> bytes:
    """The base64 ``str`` back to the receipt bytes."""
    return base64.b64decode((content or "").encode("ascii"))


# ── the three sentences: the caller's ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class ReceiptPhrases:
    """The three sentences about a receipt, each a map of language code → text, written by the
    host that sends them. There is no default text.

    ``stored`` is what the contact reads when the file was kept; ``refused`` what they read when
    it was not — ONE sentence whatever the reason; ``room_notice`` what the team reads, with
    ``{contact}`` (a label, never a phone number) and ``{ref}``.

    A language is read by its opening letters, folded, and the longest code wins: with the codes
    ``"en"`` and ``"pt"``, ``"en-US"`` reads the first and ``"pt-BR"`` the second. A language none
    of the codes opens reads ``default_language``, which every map must therefore carry. A map
    without it, a blank code or a ``room_notice`` with any other placeholder raises ``ValueError``
    here, when the host starts, and not when a contact is waiting."""

    stored: "Mapping[str, str]"
    refused: "Mapping[str, str]"
    room_notice: "Mapping[str, str]"
    default_language: str

    def __post_init__(self) -> None:
        for name in ("stored", "refused", "room_notice"):
            table = getattr(self, name)
            if self.default_language not in table:
                raise ValueError(f"ReceiptPhrases.{name} has no {self.default_language!r} text")
            if any(not code.strip() for code in table):
                raise ValueError(f"ReceiptPhrases.{name} has a blank language code")
        for code, text in self.room_notice.items():
            try:
                text.format(contact="", ref="")
            except (KeyError, IndexError, ValueError, AttributeError) as exc:
                raise ValueError(f"ReceiptPhrases.room_notice[{code!r}] takes only "
                                 "{contact} and {ref}") from exc

    def pick(self, table: "Mapping[str, str]", language: str) -> str:
        """The text of ``table`` for ``language``; the default language's when no code opens it."""
        folded = (language or "").strip().lower()
        opened = [code for code in table if folded.startswith(code.strip().lower())]
        return table[max(opened, key=len) if opened else self.default_language]


def receipt_stored_phrase(language: str, phrases: ReceiptPhrases) -> str:
    """What the contact reads when their receipt was kept. No model writes it."""
    return phrases.pick(phrases.stored, language)


def receipt_refused_phrase(language: str, phrases: ReceiptPhrases) -> str:
    """What the contact reads when it was not — the SAME words whatever the reason."""
    return phrases.pick(phrases.refused, language)


def sales_room_receipt_notice(contact: str, ref: str, language: str,
                              phrases: ReceiptPhrases) -> str:
    """The team's one notice: the contact's LABEL (never a phone number) and the order ``ref``.
    A brace inside either is printed as it is — the text is filled once."""
    return phrases.pick(phrases.room_notice, language).format(contact=contact, ref=ref)
