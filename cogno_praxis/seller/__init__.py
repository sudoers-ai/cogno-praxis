"""SELLER (Vendedor) — the order-taking persona (prompts only, no vertical of its own).

It receives a contact who ALREADY wants to buy — the proposal was the CLOSER's job, the
decision is the contact's. The SELLER confirms the order (what, how many, each item's catalogue
value), never sums the TOTAL in its own head (the team confirms the final value with the
payment), registers the interest and hands the conversation to the human sales group through the
human handoff. It does NOT present a proposal and it NEVER charges — payment is a human/finance
step.

What it knows about the product comes from the catalogue (``list_services``, when that tool is on
the turn's table) and from the DOCUMENTS the company published for it, read this turn with
``consult_documents`` — never a fixed product block. The moment to read is when it confirms each
item and its value.

The PERSONA is prompts only, deliberately (``allowed_modules=()``, ``conversational=True``): it
borrows the runtime's built-in ``human_handoff`` to pass the confirmed order to the human team.
There is no MCP server here and no tool.

Beside the prompts the package holds what a sale leaves behind, as rules a host imports in process
and drives itself (``docs/SELLER.md``) — nothing here is offered to a model:

* :mod:`cogno_praxis.seller.orders` — the order, its closed status moves and the trail of them;
* :mod:`cogno_praxis.seller.receipts` and :mod:`cogno_praxis.seller.receipt_store` — the file a
  contact sends to show they paid: what counts as one, what is kept and for how long;
* :mod:`cogno_praxis.seller.item_images` — the images of a catalogue item: the re-encode every one
  goes through (Pillow, the ``images`` extra) and what a new catalogue does to them.

One of the three commercial personas built on the CLOSER mould (SDR → CLOSER → SELLER →
AFTERSALES); they change role, not mechanics.
"""
