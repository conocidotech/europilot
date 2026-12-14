"""EUROPILOT-42: /v2/pilotauth/, the endpoint openpilot's registration.py calls.

The register_token is built exactly as registration.py does with PyJWT:
{"register": true, "exp": now + 1h}, RS256 or ES256 (raw r||s), sent as query params.
"""
import base64
import json
import sqlite3
import time

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi.testclient import TestClient

from test_api import app_mod  # noqa: F401  (module-scoped app in a temp dir)


def _b64(b):
  return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _keypair(alg):
  k = rsa.generate_private_key(public_exponent=65537, key_size=2048) if alg == "RS256" \
    else ec.generate_private_key(ec.SECP256R1())
  pub = k.public_key().public_bytes(serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo).decode()
  return k, pub


def _token(key, alg, payload, header_alg=None):
  h = _b64(json.dumps({"alg": header_alg or alg, "typ": "JWT"}).encode())
  p = _b64(json.dumps(payload).encode())
  si = f"{h}.{p}".encode()
  if alg == "RS256":
    sig = key.sign(si, padding.PKCS1v15(), hashes.SHA256())
  else:
    r, s = decode_dss_signature(key.sign(si, ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
  return f"{si.decode()}.{_b64(sig)}"


def _register(client, pub, token, serial="abc123"):
  return client.post("/v2/pilotauth/", params={"imei": "1", "imei2": "", "serial": serial,
                                               "public_key": pub, "register_token": token})


def _reg_payload(ttl=3600):
  return {"register": True, "exp": int(time.time()) + ttl}


@pytest.fixture
def client(app_mod, monkeypatch):  # noqa: F811
  monkeypatch.setattr(app_mod, "PILOTAUTH_NEW_DEVICES", False)
  return TestClient(app_mod.app)


@pytest.mark.parametrize("alg", ["RS256", "ES256"])
def test_new_device_is_refused_while_registration_is_closed(client, alg):
  key, pub = _keypair(alg)
  r = _register(client, pub, _token(key, alg, _reg_payload()))
  assert r.status_code == 403      # registration.py -> UnregisteredDevice -> cannot engage


@pytest.mark.parametrize("alg", ["RS256", "ES256"])
def test_open_registration_issues_an_id_and_pins_the_key(app_mod, client, monkeypatch, alg):  # noqa: F811
  monkeypatch.setattr(app_mod, "PILOTAUTH_NEW_DEVICES", True)
  key, pub = _keypair(alg)
  r = _register(client, pub, _token(key, alg, _reg_payload()))
  assert r.status_code == 200
  dongle = r.json()["dongle_id"]
  assert len(dongle) == 16 and int(dongle, 16) >= 0
  with sqlite3.connect(app_mod.DB_PATH) as c:
    pinned, kalg = c.execute("SELECT device_pubkey, key_alg FROM devices WHERE dongle_id=?", (dongle,)).fetchone()
  assert pinned.strip() == pub.strip() and kalg == alg
  # same key again: same ID, also once registration is closed (reset device)
  monkeypatch.setattr(app_mod, "PILOTAUTH_NEW_DEVICES", False)
  again = _register(client, pub, _token(key, alg, _reg_payload()))
  assert again.status_code == 200 and again.json()["dongle_id"] == dongle


def test_known_device_gets_its_existing_id(app_mod, client):  # noqa: F811
  key, pub = _keypair("ES256")
  with sqlite3.connect(app_mod.DB_PATH) as c:
    c.execute("INSERT INTO devices (dongle_id, registered_at, device_pubkey, key_alg) VALUES (?,?,?,?)",
              ("0123456789abcdef", time.time(), pub, "ES256"))
  r = _register(client, pub, _token(key, "ES256", _reg_payload()))
  assert r.status_code == 200 and r.json()["dongle_id"] == "0123456789abcdef"


@pytest.mark.parametrize("bad", ["foreign-key", "not-register", "expired", "too-long", "alg-mismatch", "garbage"])
def test_bad_tokens_are_refused(app_mod, client, monkeypatch, bad):  # noqa: F811
  monkeypatch.setattr(app_mod, "PILOTAUTH_NEW_DEVICES", True)
  key, pub = _keypair("ES256")
  other, _ = _keypair("ES256")
  token = {
    "foreign-key": _token(other, "ES256", _reg_payload()),
    "not-register": _token(key, "ES256", {"identity": "x", "exp": int(time.time()) + 60}),
    "expired": _token(key, "ES256", _reg_payload(ttl=-600)),
    "too-long": _token(key, "ES256", _reg_payload(ttl=30 * 86400)),
    "alg-mismatch": _token(key, "ES256", _reg_payload(), header_alg="RS256"),
    "garbage": "a.b.c",
  }[bad]
  assert _register(client, pub, token).status_code == 403


def test_missing_fields_are_a_bad_request(client):
  assert client.post("/v2/pilotauth/").status_code == 400
