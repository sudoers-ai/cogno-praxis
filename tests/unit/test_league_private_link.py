"""``league.private_link``: the link from a room to the private chat. Every handle is invented."""

from __future__ import annotations

import pytest

from cogno_praxis.league.private_link import LINK_REF_MAX, private_link, ref_ok, sanitize_ref

CONFIG = {"private": {"wa": "+1 555 0100", "tg": "@example_bot "}}


def test_the_two_links_keep_their_form():
    assert private_link("telegram", CONFIG, "room a") == "https://t.me/example_bot?start=liga_room-a"
    assert private_link("whatsapp", CONFIG, "entry", phrase="Hello, I came") == (
        "https://wa.me/15550100?text=Hello%2C%20I%20came%20entry")
    assert private_link("whatsapp", CONFIG, "entry") == "https://wa.me/15550100?text=entry"


def test_the_start_payload_fits_the_channel():
    payload = private_link("telegram", CONFIG, "x" * 200, phrase="not carried").split("start=")[1]
    assert len(payload) == 64 and payload.startswith("liga_") and LINK_REF_MAX == 59


@pytest.mark.parametrize("channel, config", [
    ("whatsapp", {}), ("whatsapp", {"private": {"wa": "no digits"}}), ("telegram", {"private": {}}),
    ("telegram", {"private": "x"}), ("telegram", None), ("pigeon", CONFIG)])
def test_no_link_without_a_configured_channel(channel, config):
    assert private_link(channel, config, "entry") == ""


def test_a_reference_has_one_alphabet():
    assert sanitize_ref("room a/é") == "room-a--" and sanitize_ref(None) == ""
    assert ref_ok("room-a_1") and not ref_ok("room a") and not ref_ok("")
    assert ref_ok("x" * LINK_REF_MAX) and not ref_ok("x" * (LINK_REF_MAX + 1))
