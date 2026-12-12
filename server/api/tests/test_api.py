"""Tests for the app.europilot.eu API (EUROPILOT-80).

The app reads its keys and database next to main.py, so each test session copies
main.py + templates into a temp dir with throwaway keys. Real secrets are never touched.
"""
import importlib.util
import secrets
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from nacl.signing import SigningKey

SRC = Path(__file__).resolve().parents[1]
ADMIN_TOKEN = "test-admin-" + secrets.token_hex(8)


@pytest.fixture(scope="module")
def app_mod(tmp_path_factory):
  d = tmp_path_factory.mktemp("api")
  shutil.copy(SRC / "main.py", d / "main.py")
  shutil.copytree(SRC / "templates", d / "templates")
  (d / "keys").mkdir()
  sk = SigningKey.generate()
  (d / "keys" / "private.key").write_bytes(bytes(sk))
  (d / "keys" / "public.key").write_bytes(bytes(sk.verify_key))
  (d / "keys" / "admin.token").write_text(ADMIN_TOKEN)
  spec = importlib.util.spec_from_file_location("europilot_api_main", d / "main.py")
  mod = importlib.util.module_from_spec(spec)
  sys.modules["europilot_api_main"] = mod
  spec.loader.exec_module(mod)
  return mod


def _add_user(mod, name, password):
  salt = secrets.token_hex(16)
  with sqlite3.connect(mod.DB_PATH) as c:
    cur = c.execute("INSERT INTO users (username, password_hash, salt, is_admin, created_at) VALUES (?,?,?,0,?)",
                    (name, mod._hash_password(password, salt), salt, time.time()))
    return cur.lastrowid


def _login(mod, name, password):
  c = TestClient(mod.app)
  r = c.post("/login", data={"username": name, "password": password}, follow_redirects=False)
  assert r.status_code == 303, r.text
  return c


@pytest.fixture(scope="module")
def world(app_mod):
  alice = _add_user(app_mod, "alice", "pw-alice")
  _add_user(app_mod, "bob", "pw-bob")
  anon = TestClient(app_mod.app)
  assert anon.post("/api/devices/heartbeat", json={"dongle_id": "dongle-alice"}).status_code == 200
  with sqlite3.connect(app_mod.DB_PATH) as c:
    c.execute("UPDATE devices SET owner_id=? WHERE dongle_id='dongle-alice'", (alice,))
  frame = {"dongle_id": "dongle-alice", "lat": 52.07, "lon": 4.30, "speed_mps": 13.9}
  assert anon.post("/api/devices/telemetry", json=frame).status_code == 200
  return {"anon": anon, "alice": _login(app_mod, "alice", "pw-alice"), "bob": _login(app_mod, "bob", "pw-bob")}


def test_health(app_mod):
  assert TestClient(app_mod.app).get("/health").status_code == 200


def test_heartbeat_registers_device(app_mod, world):
  with sqlite3.connect(app_mod.DB_PATH) as c:
    assert c.execute("SELECT 1 FROM devices WHERE dongle_id='dongle-alice'").fetchone()


def test_telemetry_from_unknown_device_is_404(world):
  r = world["anon"].post("/api/devices/telemetry", json={"dongle_id": "nobody", "lat": 0, "lon": 0})
  assert r.status_code == 404


def test_read_telemetry_without_session_is_401(world):
  assert world["anon"].get("/api/devices/dongle-alice/telemetry").status_code == 401


def test_read_someone_elses_device_is_403(world):
  assert world["bob"].get("/api/devices/dongle-alice/telemetry").status_code == 403


def test_owner_reads_live_frame(world):
  r = world["alice"].get("/api/devices/dongle-alice/telemetry")
  assert r.status_code == 200
  body = r.json()
  assert body["live"] is True and body["lat"] == 52.07


def test_admin_api_needs_bearer(app_mod, world):
  assert world["anon"].get("/api/devices").status_code == 401
  ok = world["anon"].get("/api/devices", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"})
  assert ok.status_code == 200 and any(d["dongle_id"] == "dongle-alice" for d in ok.json())
