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
| What each contact paid is one row per contact AND currency; two currencies are never summed. | `paid_by_customer` |

| From | To | Who |
|---|---|---|
| `created` | `charge_sent`, `paid`, `cancelled` | any kind |
| `charge_sent` | `paid`, `cancelled` | any kind |
| `paid` | `charge_sent`, `created` | `staff` only: the undo of a mistake |
| `cancelled` | nothing | nobody |

A persistent adapter implements `OrderStore` and calls `transition_reason` for its verdict, so it
and `InMemoryOrderStore` cannot disagree about a move.
