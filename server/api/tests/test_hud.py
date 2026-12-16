"""EUROPILOT-79: the car screen via the server.

A HUD block is stored only from a frame signed with the device's pinned key; the owner
reads it with a session; anything older than HUD_STALE_S is "not connected", never a value.
"""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from test_api import _add_user, _login, app_mod  # noqa: F401
from test_device_auth import _keypair, device_auth

HUD = {"schema": 1, "speed_limit": {"ok": True, "kmh": 80, "source": "NDW"},
       "ahead": {"ok": True, "next": {"kind": "camera", "distance_m": 420, "detail": ""}},
       "openpilot": {"ok": True, "engaged": True}, "alert": None}
FRAME = {"lat": 52.07, "lon": 4.30, "hud": HUD}


@pytest.fixture(scope="module")
def hud_world(app_mod):  # noqa: F811
  owner = _add_user(app_mod, "carol", "pw-carol")
  _add_user(app_mod, "dave", "pw-dave")
  c = TestClient(app_mod.app)
  pem, pub = _keypair("ES256")
  signer = device_auth.DeviceSigner("dongle-carol", "ES256", pem, pub)
  hb = c.post("/api/devices/heartbeat", json={"dongle_id": "dongle-carol", "public_key": pub, "key_alg": "ES256"},
              headers=signer.headers())
  assert hb.status_code == 200
  assert c.post("/api/devices/heartbeat", json={"dongle_id": "dongle-unsigned"}).status_code == 200
  with sqlite3.connect(app_mod.DB_PATH) as db:
    db.execute("UPDATE devices SET owner_id=? WHERE dongle_id IN ('dongle-carol','dongle-unsigned')", (owner,))
  return {"device": c, "signer": signer,
          "carol": _login(app_mod, "carol", "pw-carol"), "dave": _login(app_mod, "dave", "pw-dave")}


def _post(w, dongle, signed=True, hud=HUD):
  headers = w["signer"].headers() if signed else {}
  return w["device"].post("/api/devices/telemetry", json={"dongle_id": dongle, **FRAME, "hud": hud}, headers=headers)


def test_signed_hud_reaches_the_owner(hud_world):
  assert _post(hud_world, "dongle-carol").status_code == 200
  r = hud_world["carol"].get("/api/devices/dongle-carol/hud").json()
  assert r["connected"] is True and r["speed_limit"]["kmh"] == 80 and r["ahead"]["next"]["kind"] == "camera"


def test_unsigned_frame_never_sets_a_limit(hud_world):
  # the unsigned grace period still accepts the telemetry, but not its HUD
  assert _post(hud_world, "dongle-unsigned", signed=False).status_code == 200
  assert hud_world["carol"].get("/api/devices/dongle-unsigned/hud").json() == {"connected": False}


def test_unsigned_frame_for_a_signed_device_is_refused(hud_world):
  assert _post(hud_world, "dongle-carol", signed=False).status_code == 401


def test_reading_needs_a_session_and_ownership(app_mod, hud_world):  # noqa: F811
  assert TestClient(app_mod.app).get("/api/devices/dongle-carol/hud").status_code == 401
  assert hud_world["dave"].get("/api/devices/dongle-carol/hud").status_code == 403


def test_stale_hud_is_not_connected(app_mod, hud_world):  # noqa: F811
  assert _post(hud_world, "dongle-carol").status_code == 200
  with sqlite3.connect(app_mod.DB_PATH) as db:
    db.execute("UPDATE hud SET updated_at = updated_at - ? WHERE dongle_id='dongle-carol'", (app_mod.HUD_STALE_S + 1,))
  r = hud_world["carol"].get("/api/devices/dongle-carol/hud").json()
  assert r["connected"] is False and "speed_limit" not in r


def test_unknown_keys_and_oversized_hud_are_dropped(app_mod, hud_world):  # noqa: F811
  assert _post(hud_world, "dongle-carol", hud={**HUD, "steer": 1.0}).status_code == 200
  assert "steer" not in hud_world["carol"].get("/api/devices/dongle-carol/hud").json()
  with sqlite3.connect(app_mod.DB_PATH) as db:
    db.execute("DELETE FROM hud WHERE dongle_id='dongle-carol'")
  big = {**HUD, "alert": {"text": "x" * (app_mod.HUD_MAX_BYTES + 10)}}
  assert _post(hud_world, "dongle-carol", hud=big).status_code == 200
  assert hud_world["carol"].get("/api/devices/dongle-carol/hud").json() == {"connected": False}


def test_lan_is_kept_only_as_private_ipv4(hud_world):
  lan = ["192.168.43.1", "8.8.8.8", "127.0.0.1", "nonsense", "10.0.0.5", "192.168.43.1"]
  assert _post(hud_world, "dongle-carol", hud={**HUD, "lan": lan}).status_code == 200
  assert hud_world["carol"].get("/api/devices/dongle-carol/hud").json()["lan"] == ["192.168.43.1", "10.0.0.5"]


def test_my_devices_lists_only_my_own(app_mod, hud_world):  # noqa: F811
  assert TestClient(app_mod.app).get("/api/me/devices").status_code == 401
  ids = {d["dongle_id"] for d in hud_world["carol"].get("/api/me/devices").json()["devices"]}
  assert ids == {"dongle-carol", "dongle-unsigned"}
  assert hud_world["dave"].get("/api/me/devices").json() == {"devices": []}


def test_app_login_is_a_303_with_a_session_cookie(app_mod):  # noqa: F811
  c = TestClient(app_mod.app)
  ok = c.post("/login", data={"username": "carol", "password": "pw-carol"}, follow_redirects=False)
  assert ok.status_code == 303 and "session" in ok.cookies
  bad = TestClient(app_mod.app).post("/login", data={"username": "carol", "password": "x"}, follow_redirects=False)
  assert bad.status_code == 200 and "session" not in bad.cookies
