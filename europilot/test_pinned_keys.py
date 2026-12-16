"""EUROPILOT-58: flags, NDW snapshots and OSM manifests are verified against ONE pinned key.

The gateway signs all three with the same Ed25519 key. A pin that drifts on one
client makes that data source silently unverifiable (the device then falls back
and trusts nothing), which is exactly what happened on 01-12-2026.
"""
import base64

from europilot.flags import PUBLIC_KEY_B64
from europilot.ndw.client import SNAPSHOT_PUBKEY_B64
from europilot.osm.client import OSM_TILE_PUBKEY_B64

RETIRED = {"ArIHIJnQDJwuxgBTv1gLpLpYn53RQNPWvF6pBvQ09Gw="}


def test_all_three_pins_are_identical():
  assert PUBLIC_KEY_B64 == SNAPSHOT_PUBKEY_B64 == OSM_TILE_PUBKEY_B64


def test_pin_is_a_32_byte_ed25519_key():
  assert len(base64.b64decode(PUBLIC_KEY_B64, validate=True)) == 32


def test_no_retired_key_is_pinned():
  assert not {PUBLIC_KEY_B64, SNAPSHOT_PUBKEY_B64, OSM_TILE_PUBKEY_B64} & RETIRED
