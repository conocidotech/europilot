"""EUROPILOT-58: one gateway signing identity, pinned once.

The gateway signs feature flags, NDW snapshots and OSM manifests with ONE Ed25519
key (deploy/gateway/gen_signing_key.py). Until 01-12-2026 the NDW and OSM clients
pinned a different public key than the flags client, so the car rejected every
signed road-data feed: it failed closed and quietly ran without matrix-sign speeds
and OSM tiles. Measured live: app.europilot.eu verified against the flags key and
NOT against the old NDW/OSM pin.

Read from source rather than imported, so this runs without the built openpilot
extension modules.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PINS = {
  "flags": (ROOT / "flags.py", "PUBLIC_KEY_B64"),
  "ndw": (ROOT / "ndw" / "client.py", "SNAPSHOT_PUBKEY_B64"),
  "osm": (ROOT / "osm" / "client.py", "OSM_TILE_PUBKEY_B64"),
}


def _pin(path: Path, name: str) -> str:
  m = re.search(rf'^{name}\s*=\s*"([^"]+)"', path.read_text(), re.M)
  assert m, f"{name} not found in {path}"
  return m.group(1)


def test_every_feed_pins_the_same_gateway_key():
  keys = {feed: _pin(p, n) for feed, (p, n) in PINS.items()}
  assert len(set(keys.values())) == 1, f"pinned keys differ: {keys}"


def test_pinned_key_is_the_gateway_signing_identity():
  assert _pin(*PINS["ndw"]) == "Pw0CvtpvxfI3G6skI3LMtILJpfvZ/AyH19Vr4HvOUmU="
