# The `seller` package: what a sale leaves behind

`cogno_praxis/seller/` ships two things that do not touch each other:

- the four prompt slots of the **SELLER** persona, which confirms an order and hands it to the
  human team. It has no tool and never charges;
- the rules below, which a host imports **in process** and drives itself. Nothing here is offered
  to a model.

There is no FastMCP server, no database, no network and no log line in these modules. What the
library owns is the rule, the port (a `Protocol`) and an in-memory store for development and
tests. What the host owns is the persistent adapter, the encryption at rest, the routes, who may
call them, the audit of WHO did something, and every sentence a person reads.

## Orders (`seller.orders`)

| Rule | Where |
|---|---|
| The total is a `Decimal`. A float, an int, a string or a `bool` raises `TypeError` when the `Order` is built, so no store has to check. | `Order.__post_init__` |
| `commission_rate` and `commission_amount` are a `Decimal` or `None`. `None` means "not calculated", never zero; no store calculates them. | `Order.__post_init__` |
| `ref` is 1 to 25 ASCII alphanumerics, unique per tenant. It fits a Pix `txid`. | `valid_ref`, `create` |
| `order_id` is unique per tenant too: an order is never written over another one. | `create` |
| The moves are closed (table below). A refusal is a member of `TRANSITION_REASONS`. | `transition_reason` |
| Each move writes one `OrderEvent` in the same step; a refused move writes none. | `transition` |
| An event says `system`, `staff` or `validator`, never a name. | `EVENT_KINDS` |
| A contact's claim to have paid is stamped once and moves no status. | `mark_claimed` |
| A listing by `identity_id` has that contact's orders. A blank id lists nothing, never the orders with no customer; `None` is no filter. | `list` |
| What each contact paid is one row per contact AND currency; two currencies are never summed. | `paid_by_customer` |

| From | To | Who |
|---|---|---|
| `created` | `charge_sent`, `paid`, `cancelled` | any kind |
| `charge_sent` | `paid`, `cancelled` | any kind |
| `paid` | `charge_sent`, `created` | `staff` only: the undo of a mistake |
| `cancelled` | nothing | nobody |

A persistent adapter implements `OrderStore` and calls `transition_reason` for its verdict, so it
and `InMemoryOrderStore` cannot disagree about a move.

## Payment receipts (`seller.receipts`, `seller.receipt_store`)

A receipt is **evidence for the team, not a payment**. These modules never read what the file says
(no amount, no payee, no date) and never move an order; somebody on the team does.

| Question | Function | Answer |
|---|---|---|
| Is this file a receipt at all? | `receipt_is_supported(mime)` | JPEG, PNG, WebP or PDF, and nothing else |
| Which order is it for? | `open_charge_for_receipt(orders, now)` | the contact's most recent order in `charge_sent` whose charge went out at most `RECEIPT_WINDOW_DAYS` (3) days ago; `None` means the file is not a receipt and the host treats it as any other |
| Keep it? | `classify_receipt(mime=, size=)` | yes, `unsupported` or `too_large` (over `MAX_RECEIPT_BYTES`, 5 MB); the type is decided first |
| Is there room? | `OrderReceiptStore.put` | the prior count, or `None` at the cap (`MAX_RECEIPTS_PER_ORDER`, 3). Counting and writing are ONE step, so of two files sent at once only one gets `0` |
| May it be deleted? | `receipt_expired(order, now)` | only when the order is `paid` or `cancelled` and that was more than `RECEIPT_RETENTION_DAYS` (90) ago |

The limits are defaults, each with a parameter. The MIME is what the channel declared: a host that
shows a file back serves it under the same closed list, never as HTML.

`ReceiptPhrases` holds the three sentences a person may read, by language: the contact's `stored`
and `refused` (one sentence whatever the reason) and the team's `room_notice`, with `{contact}` and
`{ref}`. The library ships **no default**: a host that sends them writes them. A table with no text
in `default_language`, a blank code or an unknown placeholder raises `ValueError` when the object
is built.

`content` is the base64 of the bytes, so a cipher that takes text encrypts it unchanged. A
persistent adapter encrypts that column; the in-memory store keeps it in plaintext. The sweep is
`purge_expired_receipts`; scheduling it is the host's. `delete_for_identity` erases one contact's
receipts, and a blank id erases none.

## Images of a catalogue item (`seller.item_images`)

`reencode(data)` answers `(mime, bytes)` or raises `ImageRefused` with a `reason`. The order is the
rule:

| Step | Refusal |
|---|---|
| The format is the MAGIC bytes': JPEG, PNG or WebP. Never the file name, never the `Content-Type` | `bad_format` |
| The size the header DECLARES is at most `MAX_PIXELS` (40 million), checked before a pixel is read | `too_many_pixels` |
| The body decodes AS THAT FORMAT: no other one is tried | `decode_failed` |
| The orientation goes into the pixels and the longest side is clamped to `MAX_SIDE_PX` (1600) | |
| The pixels alone are written: no EXIF, no XMP (GPS included), no comment, no text, no colour profile, whatever the version of Pillow would carry over. A PNG when the image has transparency and a JPEG when it has not, of at most `MAX_IMAGE_BYTES` (2 MB) | `too_big` |

A host stops reading an upload at `MAX_IMAGE_BYTES` and refuses it as `too_big` itself, and raises
`no_item` when the item does not exist: both are asked before `reencode`.

**Pillow is optional**: `pip install "cogno-praxis[images]"`. It is imported inside `reencode` and
nowhere else. Without it the call raises `ImagingUnavailable` (an `ImportError`): a fault of the
deployment, never a refusal of the image and never a reason to keep the bytes as they came.

An item has at most `MAX_IMAGES_PER_ITEM` (4) images and exactly one MAIN: the first one uploaded,
or the one the team chose; deleting it promotes the oldest left.

**Saving the catalogue again.** An item's id comes from its kind and name
(`scheduler.catalog.item_id_for`), so a new name is a new id. `apply_catalog_rekey(store, tenant_id,
rekey_map, saved_ids)` runs the one rule, `plan_rekey`:

- an id the save still has keeps its images;
- an id a row was renamed FROM (`previous_id`, read by `rekey_map_from_dicts`) moves them to the
  new one, unless an item that stays already holds it: then they are removed, never merged;
- an id that is gone loses them. The answer is how many images were removed.

`safe_moves` is the net a persistent adapter runs under its transaction, so a move can never give
an item two mains.
