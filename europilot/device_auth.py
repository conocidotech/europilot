"""Device identity for posts to app.europilot.eu (EUROPILOT-81).

Every heartbeat/telemetry POST carries a short-lived JWT signed with the comma's own
key from /persist/comma (the same key comma.ai uses: id_rsa -> RS256, id_ecdsa -> ES256).
Nothing is generated and nothing about the comma.ai registration changes; we only
prove to our own server that a frame really comes from this device.

Built with ``cryptography`` directly (no PyJWT) so the CI without openpilot deps can
test it, and so the server can verify the exact same encoding.
"""
from __future__ import annotations

import base64
import json
import time

TOKEN_TTL_S = 300          # a captured token is useless after 5 minutes
REFRESH_BEFORE_S = 60      # renew this long before expiry


def _b64url(b: bytes) -> str:
  return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def sign_token(dongle_id: str, alg: str, signing_pem: str | bytes, now: float | None = None,
               ttl: int = TOKEN_TTL_S) -> str:
  """A compact JWT {identity, iat, nbf, exp} signed RS256 or ES256."""
  from cryptography.hazmat.primitives import hashes, serialization
  from cryptography.hazmat.primitives.asymmetric import ec, padding
  from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

  now = int(time.time() if now is None else now)  # noqa: TID251 -- JWT exp/iat are wall-clock by definition
  header = {"alg": alg, "typ": "JWT"}
  payload = {"identity": dongle_id, "iat": now, "nbf": now - 5, "exp": now + ttl}
  h = _b64url(json.dumps(header, separators=(',', ':')).encode())
  p = _b64url(json.dumps(payload, separators=(',', ':')).encode())
  signing_input = f"{h}.{p}".encode()
  pem = signing_pem.encode() if isinstance(signing_pem, str) else signing_pem
  key = serialization.load_pem_private_key(pem, password=None)
  if alg == "RS256":
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
  elif alg == "ES256":
    r, s = decode_dss_signature(key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
  else:
    raise ValueError(f"unsupported alg {alg}")
  return f"{signing_input.decode()}.{_b64url(sig)}"


class DeviceSigner:
  """Caches one token and renews it shortly before it expires."""

  def __init__(self, dongle_id: str, alg: str, signing_pem: str, public_pem: str):
    self.dongle_id, self.alg, self._pem, self.public_pem = dongle_id, alg, signing_pem, public_pem
    self._token: str | None = None
    self._exp = 0.0

  def headers(self, now: float | None = None) -> dict:
    now = time.time() if now is None else now  # noqa: TID251 -- compared against the token's wall-clock exp
    if self._token is None or now >= self._exp - REFRESH_BEFORE_S:
      self._token = sign_token(self.dongle_id, self.alg, self._pem, now)
      self._exp = int(now) + TOKEN_TTL_S
    return {"Authorization": "JWT " + self._token}


def load_signer(dongle_id: str) -> DeviceSigner | None:
  """The signer for this comma, or None when no key pair is present (then posts go unsigned)."""
  try:
    from openpilot.common.api import get_key_pair
    alg, signing_pem, public_pem = get_key_pair()
  except Exception:
    return None
  if not (dongle_id and alg and signing_pem and public_pem):
    return None
  return DeviceSigner(dongle_id, alg, signing_pem, public_pem)
