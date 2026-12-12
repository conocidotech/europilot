"""EUROPILOT-81: device-side JWT for posts to app.europilot.eu."""
import base64
import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from europilot import device_auth


def _key():
  k = ec.generate_private_key(ec.SECP256R1())
  pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()
  pub = k.public_key().public_bytes(serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo).decode()
  return pem, pub


def _claims(token):
  p = token.split(".")[1]
  return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def test_token_carries_identity_and_short_expiry():
  pem, _ = _key()
  c = _claims(device_auth.sign_token("abc123", "ES256", pem, now=1000))
  assert c["identity"] == "abc123" and c["iat"] == 1000 and c["exp"] == 1000 + device_auth.TOKEN_TTL_S


def test_signer_reuses_then_renews_token():
  pem, pub = _key()
  s = device_auth.DeviceSigner("abc", "ES256", pem, pub)
  a = s.headers(now=1000)["Authorization"]
  assert s.headers(now=1100)["Authorization"] == a                 # still fresh: same token
  later = 1000 + device_auth.TOKEN_TTL_S - device_auth.REFRESH_BEFORE_S + 1
  assert s.headers(now=later)["Authorization"] != a                # near expiry: renewed
  assert a.startswith("JWT ")


def test_no_signer_without_key_pair_or_dongle():
  assert device_auth.load_signer("") is None
  # off-device there is no /persist/comma key pair (or no openpilot at all): unsigned, never a crash
  assert device_auth.load_signer("abc") is None or device_auth.load_signer("abc").dongle_id == "abc"
