"""EUROPILOT-81: the comma signs its posts, the server pins and verifies the key.

The signing side is the real europilot/device_auth.py, so these tests also prove the
device and the server agree on the JWT encoding (RS256 and ES256).
"""
import importlib.util
import sqlite3
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient

from test_api import app_mod  # noqa: F401  (module-scoped app in a temp dir)

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("device_auth", REPO / "europilot" / "device_auth.py")
device_auth = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(device_auth)


def _keypair(kind):
  k = rsa.generate_private_key(public_exponent=65537, key_size=2048) if kind == "RS256" \
    else ec.generate_private_key(ec.SECP256R1())
  pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()
  pub = k.public_key().public_bytes(serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo).decode()
  return pem, pub


def _hb(client, dongle, signer=None, pub=None, alg=None, token=None):
  body = {"dongle_id": dongle}
  headers = {}
  if signer is not None:
    headers = signer.headers()
    body.update(public_key=signer.public_pem, key_alg=signer.alg)
  if pub is not None:
    body.update(public_key=pub, key_alg=alg)
  if token is not None:
    headers = {"Authorization": "JWT " + token}
  return client.post("/api/devices/heartbeat", json=body, headers=headers)


def _tel(client, dongle, headers=None):
  return client.post("/api/devices/telemetry", json={"dongle_id": dongle, "lat": 52.0, "lon": 4.3},
                     headers=headers or {})


def _pinned(mod, dongle):
  with sqlite3.connect(mod.DB_PATH) as c:
    return c.execute("SELECT device_pubkey FROM devices WHERE dongle_id=?", (dongle,)).fetchone()[0]


@pytest.mark.parametrize("alg", ["RS256", "ES256"])
def test_signed_heartbeat_pins_key_and_telemetry_needs_signature(app_mod, alg):  # noqa: F811
  c = TestClient(app_mod.app)
  pem, pub = _keypair(alg)
  dongle = f"dongle-{alg}"
  signer = device_auth.DeviceSigner(dongle, alg, pem, pub)
  assert _hb(c, dongle, signer).status_code == 200
  assert _pinned(app_mod, dongle).strip() == pub.strip()
  assert _tel(c, dongle, signer.headers()).status_code == 200
  assert _tel(c, dongle).status_code == 401                      # unsigned, now that a key is pinned


def test_forged_frames_are_refused_and_change_nothing(app_mod):  # noqa: F811
  c = TestClient(app_mod.app)
  pem, pub = _keypair("ES256")
  dongle = "dongle-victim"
  assert _hb(c, dongle, device_auth.DeviceSigner(dongle, "ES256", pem, pub)).status_code == 200
  with sqlite3.connect(app_mod.DB_PATH) as conn:
    before = conn.execute("SELECT * FROM devices WHERE dongle_id=?", (dongle,)).fetchone()

  apem, apub = _keypair("ES256")                                 # attacker's own key
  attacker = device_auth.DeviceSigner(dongle, "ES256", apem, apub)
  assert _tel(c, dongle, attacker.headers()).status_code == 401  # signed by another key
  assert _hb(c, dongle, attacker).status_code == 401             # tries to re-pin
  other = device_auth.DeviceSigner("someone-else", "ES256", pem, pub)
  assert _tel(c, dongle, other.headers()).status_code == 401     # right key, token for another dongle
  expired = device_auth.sign_token(dongle, "ES256", pem, now=time.time() - 3600)
  assert _tel(c, dongle, {"Authorization": "JWT " + expired}).status_code == 401
  assert _tel(c, dongle, {"Authorization": "JWT not.a.token"}).status_code == 401

  with sqlite3.connect(app_mod.DB_PATH) as conn:
    assert conn.execute("SELECT * FROM devices WHERE dongle_id=?", (dongle,)).fetchone() == before
  assert _pinned(app_mod, dongle).strip() == pub.strip()


def test_first_heartbeat_with_bad_signature_does_not_pin(app_mod):  # noqa: F811
  c = TestClient(app_mod.app)
  pem, pub = _keypair("RS256")
  _, other_pub = _keypair("RS256")
  token = device_auth.sign_token("dongle-new", "RS256", pem)
  assert _hb(c, "dongle-new", pub=other_pub, alg="RS256", token=token).status_code == 401
  with sqlite3.connect(app_mod.DB_PATH) as conn:
    assert conn.execute("SELECT 1 FROM devices WHERE dongle_id='dongle-new'").fetchone() is None


def test_admin_reset_allows_a_new_key(app_mod):  # noqa: F811
  from test_api import ADMIN_TOKEN
  c = TestClient(app_mod.app)
  pem, pub = _keypair("ES256")
  assert _hb(c, "dongle-flash", device_auth.DeviceSigner("dongle-flash", "ES256", pem, pub)).status_code == 200
  npem, npub = _keypair("ES256")
  new = device_auth.DeviceSigner("dongle-flash", "ES256", npem, npub)
  assert _hb(c, "dongle-flash", new).status_code == 401
  assert c.post("/api/admin/devices/dongle-flash/reset-key").status_code == 401
  r = c.post("/api/admin/devices/dongle-flash/reset-key", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"})
  assert r.status_code == 200
  assert _hb(c, "dongle-flash", new).status_code == 200
  assert _pinned(app_mod, "dongle-flash").strip() == npub.strip()


def test_unsigned_is_refused_after_the_deadline(app_mod, monkeypatch):  # noqa: F811
  c = TestClient(app_mod.app)
  monkeypatch.setattr(app_mod, "UNSIGNED_UNTIL", time.time() - 1)
  assert _hb(c, "dongle-late").status_code == 401
  monkeypatch.setattr(app_mod, "UNSIGNED_UNTIL", time.time() + 3600)
  assert _hb(c, "dongle-late").status_code == 200


def test_fingerprint_on_devices_page(app_mod):  # noqa: F811
  pem, pub = _keypair("ES256")
  fp = app_mod.key_fingerprint(pub)
  assert len(fp.split(":")) == 8
  assert app_mod.key_fingerprint(None) == ""
