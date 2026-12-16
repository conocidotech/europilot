import ipaddress
import json
import os
import sqlite3
import time
import base64
from pathlib import Path
from contextlib import contextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Depends, Request, Form
from fastapi.responses import JSONResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from nacl.signing import SigningKey
from itsdangerous import URLSafeTimedSerializer
from starlette.middleware.sessions import SessionMiddleware
import hashlib
import secrets
import httpx

APP_DIR = Path(__file__).parent
DB_PATH = APP_DIR / "flags.db"
PRIVATE_KEY_PATH = APP_DIR / "keys" / "private.key"
PUBLIC_KEY_PATH = APP_DIR / "keys" / "public.key"
ADMIN_TOKEN_PATH = APP_DIR / "keys" / "admin.token"
AZURE_SSO_PATH = APP_DIR / "keys" / "azure_sso.json"

app = FastAPI(title="Europilot", version="2.3.0")


def _load_azure_sso() -> dict:
    if AZURE_SSO_PATH.exists():
        cfg = json.loads(AZURE_SSO_PATH.read_text())
        if cfg.get("tenant_id") and cfg.get("client_id"):
            return cfg
    return {}


AZURE_SSO = _load_azure_sso()
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))

_signing_key: SigningKey | None = None


def get_signing_key() -> SigningKey:
    global _signing_key
    if _signing_key is None:
        _signing_key = SigningKey(PRIVATE_KEY_PATH.read_bytes())
    return _signing_key


def get_public_key_b64() -> str:
    return base64.b64encode(PUBLIC_KEY_PATH.read_bytes()).decode()


def get_admin_token() -> str:
    return ADMIN_TOKEN_PATH.read_text().strip()


SECRET_KEY = get_admin_token()
serializer = URLSafeTimedSerializer(SECRET_KEY)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS flags (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                description TEXT DEFAULT '',
                enabled INTEGER DEFAULT 1,
                updated_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS kill_switch (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                active INTEGER DEFAULT 0,
                reason TEXT DEFAULT '',
                activated_at REAL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL DEFAULT '',
                salt TEXT NOT NULL DEFAULT '',
                email TEXT DEFAULT '',
                is_admin INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            )
        """)
        try:
            conn.execute("ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                dongle_id TEXT PRIMARY KEY,
                owner_id INTEGER REFERENCES users(id),
                device_name TEXT DEFAULT 'comma device',
                car_model TEXT DEFAULT '',
                software_version TEXT DEFAULT '',
                ip_address TEXT DEFAULT '',
                last_seen REAL,
                registered_at REAL NOT NULL
            )
        """)
        for col in ("device_pubkey TEXT", "key_alg TEXT", "key_pinned_at REAL"):
            try:
                conn.execute(f"ALTER TABLE devices ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS rides (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dongle_id TEXT NOT NULL,
                started_at REAL NOT NULL,
                ended_at REAL,
                distance_km REAL DEFAULT 0,
                duration_sec INTEGER DEFAULT 0,
                engaged_pct REAL DEFAULT 0,
                start_lat REAL,
                start_lng REAL,
                end_lat REAL,
                end_lng REAL,
                route_json TEXT DEFAULT '[]',
                max_speed_kmh REAL DEFAULT 0,
                avg_speed_kmh REAL DEFAULT 0,
                created_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS hud (
                dongle_id TEXT PRIMARY KEY,
                hud_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS telemetry (
                dongle_id TEXT PRIMARY KEY,
                frame_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
        """)
        conn.execute(
            "INSERT OR IGNORE INTO kill_switch (id, active) VALUES (1, 0)"
        )
        conn.commit()
        _seed_admin(conn)


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()


def _seed_admin(conn):
    existing = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
    if existing:
        return
    salt = secrets.token_hex(16)
    pw_hash = _hash_password(get_admin_token(), salt)
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, is_admin, created_at) VALUES (?, ?, ?, 1, ?)",
        ("admin", pw_hash, salt, time.time()),
    )
    conn.commit()


def require_admin(authorization: str = Header(None)):
    if not authorization or authorization != f"Bearer {get_admin_token()}":
        raise HTTPException(status_code=401, detail="Unauthorized")


def get_session(request: Request) -> Optional[dict]:
    return request.session.get("user")


def flash(request: Request, category: str, message: str):
    if "flashes" not in request.session:
        request.session["flashes"] = []
    request.session["flashes"].append([category, message])


def get_flashed_messages(request: Request) -> list:
    msgs = request.session.pop("flashes", [])
    return msgs


def web_context(request: Request, page: str = "", **kwargs):
    return {
        "session": get_session(request),
        "page": page,
        "get_flashed_messages": lambda: get_flashed_messages(request),
        **kwargs,
    }


def render(request: Request, template: str, page: str = "", **kwargs):
    return templates.TemplateResponse(request, template, context=web_context(request, page, **kwargs))


# --- Public API endpoints (device-facing) ---


@app.get("/flags")
def api_get_flags():
    with get_db() as conn:
        kill = conn.execute("SELECT active, reason FROM kill_switch WHERE id=1").fetchone()
        rows = conn.execute(
            "SELECT key, value FROM flags WHERE enabled=1 ORDER BY key"
        ).fetchall()

    flags = {row["key"]: row["value"] for row in rows}
    payload = {
        "flags": flags,
        "kill_switch": {"active": bool(kill["active"]), "reason": kill["reason"] or ""},
        "timestamp": int(time.time()),
    }

    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    signature = get_signing_key().sign(payload_bytes).signature

    return JSONResponse(
        content={
            **payload,
            "signature": base64.b64encode(signature).decode(),
            "public_key": get_public_key_b64(),
        }
    )


@app.get("/health")
def health():
    return {"status": "ok", "service": "europilot-api", "version": app.version}


# --- Admin API endpoints (Bearer token) ---


class FlagIn(BaseModel):
    key: str
    value: str
    description: str = ""
    enabled: bool = True


class KillSwitchIn(BaseModel):
    active: bool
    reason: str = ""


class DeviceHeartbeat(BaseModel):
    dongle_id: str
    device_name: str = "comma device"
    car_model: str = ""
    software_version: str = ""
    public_key: str | None = None   # PEM from /persist/comma, sent with a signed heartbeat
    key_alg: str | None = None      # RS256 | ES256


class TelemetryObject(BaseModel):
    x: float          # metres, device frame: forward
    y: float          # metres, device frame: left
    v: float | None = None
    prob: float | None = None


class TelemetryIn(BaseModel):
    dongle_id: str
    lat: float
    lon: float
    bearing: float | None = None
    speed_mps: float | None = None
    leads: list[TelemetryObject] = []
    tracks: list[TelemetryObject] = []
    hud: dict | None = None   # EUROPILOT-79: the hud_stream snapshot, kept only from a signed device


class RideIn(BaseModel):
    dongle_id: str
    started_at: float
    ended_at: float | None = None
    distance_km: float = 0
    duration_sec: int = 0
    engaged_pct: float = 0
    start_lat: float | None = None
    start_lng: float | None = None
    end_lat: float | None = None
    end_lng: float | None = None
    route: list[list[float]] = []
    max_speed_kmh: float = 0
    avg_speed_kmh: float = 0


@app.get("/api/admin/flags", dependencies=[Depends(require_admin)])
def admin_api_list_flags():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM flags ORDER BY key").fetchall()
    return [dict(r) for r in rows]


@app.put("/api/admin/flags", dependencies=[Depends(require_admin)])
def admin_api_set_flag(flag: FlagIn):
    with get_db() as conn:
        conn.execute(
            """INSERT INTO flags (key, value, description, enabled, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value,
                 description=excluded.description,
                 enabled=excluded.enabled,
                 updated_at=excluded.updated_at""",
            (flag.key, flag.value, flag.description, int(flag.enabled), time.time()),
        )
        conn.commit()
    return {"ok": True, "key": flag.key}


@app.delete("/api/admin/flags/{key}", dependencies=[Depends(require_admin)])
def admin_api_delete_flag(key: str):
    with get_db() as conn:
        cur = conn.execute("DELETE FROM flags WHERE key=?", (key,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Flag not found")
    return {"ok": True, "deleted": key}


@app.get("/api/admin/kill-switch", dependencies=[Depends(require_admin)])
def admin_api_get_kill_switch():
    with get_db() as conn:
        row = conn.execute("SELECT * FROM kill_switch WHERE id=1").fetchone()
    return dict(row)


@app.put("/api/admin/kill-switch", dependencies=[Depends(require_admin)])
def admin_api_set_kill_switch(ks: KillSwitchIn):
    with get_db() as conn:
        conn.execute(
            "UPDATE kill_switch SET active=?, reason=?, activated_at=? WHERE id=1",
            (int(ks.active), ks.reason, time.time() if ks.active else None),
        )
        conn.commit()
    return {"ok": True, "active": ks.active, "reason": ks.reason}


# --- Device authentication (EUROPILOT-81) ---
#
# A comma signs every post with a short-lived JWT from its own key (/persist/comma,
# RS256 or ES256; europilot/device_auth.py). The first valid heartbeat pins that public
# key to the dongle id; from then on only frames signed by that key are accepted. A
# different key for the same dongle id is refused until an admin resets the pin.
# Unsigned posts are a transition only: accepted for a device without a pinned key,
# and only until UNSIGNED_UNTIL.

UNSIGNED_UNTIL = 1798761600.0     # 2027-01-01 00:00 UTC: after this, unsigned posts are refused
_JWT_LEEWAY_S = 30
_JWT_MAX_TTL_S = 900


class DeviceAuthError(Exception):
    pass


def _b64url_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _load_public_key(pem: str):
    from cryptography.hazmat.primitives import serialization
    data = pem.strip().encode()
    if data.startswith(b"ssh-"):
        return serialization.load_ssh_public_key(data)
    return serialization.load_pem_public_key(data)


def key_fingerprint(pem: str | None) -> str:
    """SHA-256 over the DER public key, shown on the devices page."""
    if not pem:
        return ""
    from cryptography.hazmat.primitives import serialization
    der = _load_public_key(pem).public_bytes(serialization.Encoding.DER,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, 16, 2))


def _check_signature(key, alg: str, signing_input: bytes, sig: bytes) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    try:
        if alg == "RS256":
            if not isinstance(key, rsa.RSAPublicKey):
                raise DeviceAuthError("key is not RSA")
            key.verify(sig, signing_input, padding.PKCS1v15(), hashes.SHA256())
        else:
            if not isinstance(key, ec.EllipticCurvePublicKey) or len(sig) != 64:
                raise DeviceAuthError("key is not P-256 / bad signature length")
            der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
            key.verify(der, signing_input, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise DeviceAuthError("bad signature")


def verify_device_jwt(token: str, public_pem: str, alg: str, dongle_id: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    try:
        h64, p64, s64 = token.split(".")
        header = json.loads(_b64url_decode(h64))
        payload = json.loads(_b64url_decode(p64))
        sig = _b64url_decode(s64)
        key = _load_public_key(public_pem)
    except Exception:
        raise DeviceAuthError("malformed token or key")
    if header.get("alg") != alg or alg not in ("RS256", "ES256"):
        raise DeviceAuthError("algorithm mismatch")
    _check_signature(key, alg, f"{h64}.{p64}".encode(), sig)
    if payload.get("identity") != dongle_id:
        raise DeviceAuthError("token is for another device")
    exp, nbf, iat = payload.get("exp"), payload.get("nbf", 0), payload.get("iat", 0)
    if not isinstance(exp, (int, float)) or exp < now - _JWT_LEEWAY_S:
        raise DeviceAuthError("token expired")
    if nbf > now + _JWT_LEEWAY_S or exp - iat > _JWT_MAX_TTL_S:
        raise DeviceAuthError("token not valid yet or lives too long")


def _bearer_jwt(request: Request) -> str | None:
    auth = request.headers.get("authorization") or ""
    return auth[4:].strip() if auth.startswith("JWT ") else None


def authenticate_device(request: Request, dongle_id: str, offered_pem: str | None = None,
                        offered_alg: str | None = None) -> str | None:
    """Raise 401 unless this request may speak for dongle_id.

    Returns a public key to pin (first signed heartbeat) or None. Never writes."""
    token = _bearer_jwt(request)
    with get_db() as conn:
        row = conn.execute("SELECT device_pubkey, key_alg FROM devices WHERE dongle_id=?", (dongle_id,)).fetchone()
    pinned = row["device_pubkey"] if row else None
    if pinned:
        if not token:
            raise HTTPException(status_code=401, detail="Signed request required for this device")
        try:
            verify_device_jwt(token, pinned, row["key_alg"], dongle_id)
        except DeviceAuthError as e:
            raise HTTPException(status_code=401, detail=f"Device auth failed: {e}")
        if offered_pem and offered_pem.strip() != pinned.strip():
            raise HTTPException(status_code=401, detail="Key differs from the pinned key; ask an admin to reset it")
        return None
    if token and offered_pem and offered_alg:
        try:
            verify_device_jwt(token, offered_pem, offered_alg, dongle_id)
        except DeviceAuthError as e:
            raise HTTPException(status_code=401, detail=f"Device auth failed: {e}")
        return offered_pem
    if time.time() >= UNSIGNED_UNTIL:
        raise HTTPException(status_code=401, detail="Unsigned device posts are no longer accepted")
    return None


# --- Registration (EUROPILOT-42): the endpoint openpilot's registration.py calls ---
#
# With API_HOST pointing here, a comma without a DongleId POSTs /v2/pilotauth/ with
# imei, serial, its public key and a register_token: a JWT {"register": true, exp}
# signed by the private key in /persist/comma. A device whose key we already know gets
# its own dongle ID back (re-registration after a reset). A new key gets a new ID only
# while PILOTAUTH_NEW_DEVICES is on: issuing identities is a decision, not a default.
# 403 makes the device "UnregisteredDevice", and an unregistered comma cannot engage.

PILOTAUTH_NEW_DEVICES = os.environ.get("PILOTAUTH_NEW_DEVICES", "") == "1"
_REGISTER_MAX_TTL_S = 3600 + _JWT_LEEWAY_S   # registration.py signs exp = now + 1h


def key_alg_of(public_pem: str) -> str:
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    key = _load_public_key(public_pem)
    if isinstance(key, rsa.RSAPublicKey):
        return "RS256"
    if isinstance(key, ec.EllipticCurvePublicKey):
        return "ES256"
    raise DeviceAuthError("unsupported key type")


def verify_register_token(token: str, public_pem: str, now: float | None = None) -> str:
    """Check a registration JWT; returns the key's algorithm. Raises DeviceAuthError."""
    now = time.time() if now is None else now
    try:
        h64, p64, s64 = token.split(".")
        header = json.loads(_b64url_decode(h64))
        payload = json.loads(_b64url_decode(p64))
        sig = _b64url_decode(s64)
        key = _load_public_key(public_pem)
        alg = key_alg_of(public_pem)
    except DeviceAuthError:
        raise
    except Exception:
        raise DeviceAuthError("malformed token or key")
    if header.get("alg") != alg:
        raise DeviceAuthError("algorithm mismatch")
    _check_signature(key, alg, f"{h64}.{p64}".encode(), sig)
    if payload.get("register") is not True:
        raise DeviceAuthError("not a registration token")
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp < now - _JWT_LEEWAY_S:
        raise DeviceAuthError("token expired")
    if exp > now + _REGISTER_MAX_TTL_S:
        raise DeviceAuthError("token lives too long")
    return alg


def _new_dongle_id(conn) -> str:
    while True:
        cand = secrets.token_hex(8)   # 16 hex chars, the shape comma's dongle IDs have
        if not conn.execute("SELECT 1 FROM devices WHERE dongle_id=?", (cand,)).fetchone():
            return cand


@app.post("/v2/pilotauth/")
def pilotauth(public_key: str = "", register_token: str = "", serial: str = "", imei: str = "", imei2: str = ""):
    if not public_key or not register_token:
        raise HTTPException(status_code=400, detail="public_key and register_token are required")
    try:
        alg = verify_register_token(register_token, public_key)
    except DeviceAuthError as e:
        raise HTTPException(status_code=403, detail=f"Registration refused: {e}")
    pem = public_key.strip()
    with get_db() as conn:
        rows = conn.execute("SELECT dongle_id, device_pubkey FROM devices WHERE device_pubkey IS NOT NULL").fetchall()
        known = [r["dongle_id"] for r in rows if r["device_pubkey"].strip() == pem]
        if known:
            return {"dongle_id": known[0], "access_token": ""}
        if not PILOTAUTH_NEW_DEVICES:
            raise HTTPException(status_code=403, detail="Unknown device; new registrations are closed")
        dongle_id = _new_dongle_id(conn)
        now = time.time()
        conn.execute(
            """INSERT INTO devices (dongle_id, device_name, registered_at, device_pubkey, key_alg, key_pinned_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (dongle_id, f"comma {serial}".strip(), now, pem, alg, now),
        )
        conn.commit()
    return {"dongle_id": dongle_id, "access_token": ""}


# --- Device API endpoints ---


@app.post("/api/devices/heartbeat")
def device_heartbeat(hb: DeviceHeartbeat, request: Request):
    ip = request.client.host if request.client else ""
    now = time.time()
    to_pin = authenticate_device(request, hb.dongle_id, hb.public_key, hb.key_alg)
    with get_db() as conn:
        conn.execute(
            """INSERT INTO devices (dongle_id, device_name, car_model, software_version, ip_address, last_seen, registered_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(dongle_id) DO UPDATE SET
                 device_name=excluded.device_name,
                 car_model=excluded.car_model,
                 software_version=excluded.software_version,
                 ip_address=excluded.ip_address,
                 last_seen=excluded.last_seen""",
            (hb.dongle_id, hb.device_name, hb.car_model, hb.software_version, ip, now, now),
        )
        if to_pin:
            # pin only if nobody pinned in between (the WHERE keeps a race from overwriting a pin)
            conn.execute(
                "UPDATE devices SET device_pubkey=?, key_alg=?, key_pinned_at=? WHERE dongle_id=? AND device_pubkey IS NULL",
                (to_pin, hb.key_alg, now, hb.dongle_id),
            )
        conn.commit()
    return {"ok": True, "dongle_id": hb.dongle_id}


@app.post("/api/admin/devices/{dongle_id}/reset-key", dependencies=[Depends(require_admin)])
def api_reset_device_key(dongle_id: str):
    """Forget the pinned key, e.g. after a comma was re-flashed. The next signed heartbeat pins again."""
    with get_db() as conn:
        cur = conn.execute("UPDATE devices SET device_pubkey=NULL, key_alg=NULL, key_pinned_at=NULL WHERE dongle_id=?",
                           (dongle_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"ok": True, "reset": dongle_id}


@app.get("/api/devices", dependencies=[Depends(require_admin)])
def api_list_devices():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY last_seen DESC").fetchall()
    now = time.time()
    return [
        {**dict(r), "online": (now - (r["last_seen"] or 0)) < 300}
        for r in rows
    ]


@app.delete("/api/devices/{dongle_id}", dependencies=[Depends(require_admin)])
def api_delete_device(dongle_id: str):
    with get_db() as conn:
        cur = conn.execute("DELETE FROM devices WHERE dongle_id=?", (dongle_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Device not found")
    with get_db() as conn:
        conn.execute("DELETE FROM telemetry WHERE dongle_id=?", (dongle_id,))
        conn.commit()
    return {"ok": True, "deleted": dongle_id}


# --- Live telemetry (bird's-eye view) ---
#
# Latest frame per device, stored in SQLite (not in-process memory) because
# uvicorn runs multiple workers -- an in-memory dict would let a POST land on one
# worker and a GET miss it on another. It is a live view, not history: exactly
# one row per device, overwritten each frame, and treated as absent once stale.

_TELEMETRY_TTL_S = 10.0          # a frame older than this is "no live data"
_TELEMETRY_MAX_OBJECTS = 64      # defensive cap regardless of what the device sent


def _user_owns_device(request: Request, dongle_id: str) -> bool:
    user = get_session(request)
    if not user:
        return False
    with get_db() as conn:
        row = conn.execute("SELECT owner_id FROM devices WHERE dongle_id=?", (dongle_id,)).fetchone()
    return bool(row) and row["owner_id"] == user["user_id"]


@app.post("/api/devices/telemetry")
def device_telemetry(frame: TelemetryIn, request: Request):
    authenticate_device(request, frame.dongle_id)
    now = time.time()
    hud = _accept_hud(frame.dongle_id, frame.hud)
    payload = {
        "lat": frame.lat, "lon": frame.lon,
        "bearing": frame.bearing, "speed_mps": frame.speed_mps,
        "leads": [o.model_dump(exclude_none=True) for o in frame.leads[:_TELEMETRY_MAX_OBJECTS]],
        "tracks": [o.model_dump(exclude_none=True) for o in frame.tracks[:_TELEMETRY_MAX_OBJECTS]],
    }
    with get_db() as conn:
        # Only accept telemetry for a device we already know (one that has sent a
        # heartbeat / been registered). This keeps the telemetry table a strict
        # subset of devices and stops an unknown dongle_id from creating orphan
        # rows. Device-level auth (QR pairing, EUROPILOT-42) is the fuller fix.
        known = conn.execute("SELECT 1 FROM devices WHERE dongle_id=?", (frame.dongle_id,)).fetchone()
        if not known:
            raise HTTPException(status_code=404, detail="Unknown device; send a heartbeat first")
        conn.execute(
            """INSERT INTO telemetry (dongle_id, frame_json, updated_at) VALUES (?, ?, ?)
               ON CONFLICT(dongle_id) DO UPDATE SET
                 frame_json=excluded.frame_json, updated_at=excluded.updated_at""",
            (frame.dongle_id, json.dumps(payload), now),
        )
        if hud is not None:
            conn.execute(
                """INSERT INTO hud (dongle_id, hud_json, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(dongle_id) DO UPDATE SET hud_json=excluded.hud_json, updated_at=excluded.updated_at""",
                (frame.dongle_id, json.dumps(hud), now),
            )
        # a telemetry frame also proves the device is alive -> keep last_seen fresh
        conn.execute("UPDATE devices SET last_seen=? WHERE dongle_id=?", (now, frame.dongle_id))
        conn.commit()
    return {"ok": True}


@app.get("/api/devices/{dongle_id}/telemetry")
def get_device_telemetry(dongle_id: str, request: Request):
    user = get_session(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not (user.get("is_admin") or _user_owns_device(request, dongle_id)):
        raise HTTPException(status_code=403, detail="Not your device")
    with get_db() as conn:
        row = conn.execute(
            "SELECT frame_json, updated_at FROM telemetry WHERE dongle_id=?", (dongle_id,)
        ).fetchone()
    if not row or (time.time() - row["updated_at"]) > _TELEMETRY_TTL_S:
        return {"live": False}
    return {"live": True, "age_s": round(time.time() - row["updated_at"], 2),
            **json.loads(row["frame_json"])}


# --- Car screen via the server (EUROPILOT-79) -----------------------------------
#
# The phone shows the comma's HUD on Android Auto. Off the comma's hotspot it reads it
# here. A speed limit on someone's car screen must come from that car: a HUD block is
# stored only when the frame was signed with the device's pinned key (EUROPILOT-81),
# never during the unsigned grace period. A HUD older than HUD_STALE_S is reported as
# "not connected", never as a value.

HUD_STALE_S = 3.0
HUD_MAX_BYTES = 4096
_HUD_KEYS = ("schema", "speed_limit", "ahead", "openpilot", "alert")
HUD_MAX_LAN = 4


def _clean_lan(lan) -> list[str]:
    """The comma's own LAN addresses, so the app can find the local stream without an IP
    setting. Only private IPv4, at most HUD_MAX_LAN; anything else is dropped."""
    out: list[str] = []
    if not isinstance(lan, list):
        return out
    for a in lan:
        try:
            ip = ipaddress.IPv4Address(str(a))
        except ValueError:
            continue
        if ip.is_private and not ip.is_loopback and not ip.is_link_local and str(ip) not in out:
            out.append(str(ip))
        if len(out) >= HUD_MAX_LAN:
            break
    return out


def _accept_hud(dongle_id: str, hud: dict | None) -> dict | None:
    if not hud:
        return None
    with get_db() as conn:
        row = conn.execute("SELECT device_pubkey FROM devices WHERE dongle_id=?", (dongle_id,)).fetchone()
    if not row or not row["device_pubkey"]:
        return None   # authenticate_device passed, but unsigned (grace): no HUD from it
    kept = {k: hud[k] for k in _HUD_KEYS if k in hud}
    lan = _clean_lan(hud.get("lan"))
    if lan:
        kept["lan"] = lan
    if not kept or len(json.dumps(kept)) > HUD_MAX_BYTES:
        return None
    return kept


@app.get("/api/me/devices")
def my_devices(request: Request):
    """The logged-in user's own devices, for the car app's device choice (EUROPILOT-79)."""
    user = get_session(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    now = time.time()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT dongle_id, device_name, last_seen FROM devices WHERE owner_id=? ORDER BY last_seen DESC",
            (user["user_id"],),
        ).fetchall()
    return {"devices": [{"dongle_id": r["dongle_id"], "name": r["device_name"] or r["dongle_id"],
                         "online": (now - (r["last_seen"] or 0)) < 300} for r in rows]}


@app.get("/api/devices/{dongle_id}/hud")
def get_device_hud(dongle_id: str, request: Request):
    user = get_session(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not (user.get("is_admin") or _user_owns_device(request, dongle_id)):
        raise HTTPException(status_code=403, detail="Not your device")
    with get_db() as conn:
        row = conn.execute("SELECT hud_json, updated_at FROM hud WHERE dongle_id=?", (dongle_id,)).fetchone()
    if not row:
        return {"connected": False}
    age = time.time() - row["updated_at"]
    if age > HUD_STALE_S:
        return {"connected": False, "age_s": round(age, 1)}
    return {"connected": True, "age_s": round(age, 2), **json.loads(row["hud_json"])}


# --- Rides API endpoints ---


@app.post("/api/rides")
def api_create_ride(ride: RideIn, request: Request):
    authenticate_device(request, ride.dongle_id)
    now = time.time()
    route_json = json.dumps(ride.route)
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO rides (dongle_id, started_at, ended_at, distance_km, duration_sec,
                engaged_pct, start_lat, start_lng, end_lat, end_lng, route_json,
                max_speed_kmh, avg_speed_kmh, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ride.dongle_id, ride.started_at, ride.ended_at, ride.distance_km,
             ride.duration_sec, ride.engaged_pct, ride.start_lat, ride.start_lng,
             ride.end_lat, ride.end_lng, route_json, ride.max_speed_kmh,
             ride.avg_speed_kmh, now),
        )
        conn.commit()
        ride_id = cur.lastrowid
    return {"ok": True, "id": ride_id}


@app.get("/api/rides")
def api_list_rides(dongle_id: str | None = None, limit: int = 50):
    with get_db() as conn:
        if dongle_id:
            rows = conn.execute(
                "SELECT * FROM rides WHERE dongle_id=? ORDER BY started_at DESC LIMIT ?",
                (dongle_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM rides ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/rides/{ride_id}")
def api_get_ride(ride_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM rides WHERE id=?", (ride_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ride not found")
    return dict(row)


# --- Web routes ---


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    if get_session(request):
        return RedirectResponse("/dashboard", status_code=303)
    return RedirectResponse("/login", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if get_session(request):
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "login.html", error=None, sso_enabled=bool(AZURE_SSO))


@app.post("/login", response_class=HTMLResponse)
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    username = username.strip().lower()
    if not username or not password:
        return render(request, "login.html", error="Vul gebruikersnaam en wachtwoord in.", sso_enabled=bool(AZURE_SSO))

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

    if not user or not user["salt"] or _hash_password(password, user["salt"]) != user["password_hash"]:
        return render(request, "login.html", error="Ongeldige gebruikersnaam of wachtwoord.", sso_enabled=bool(AZURE_SSO))

    request.session["user"] = {
        "user_id": user["id"],
        "username": user["username"],
        "is_admin": bool(user["is_admin"]),
        "logged_in_at": int(time.time()),
    }

    return RedirectResponse("/dashboard", status_code=303)


@app.post("/logout")
@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# --- Microsoft 365 SSO ---


@app.get("/auth/microsoft/redirect")
def microsoft_sso_redirect(request: Request):
    if not AZURE_SSO:
        flash(request, "error", "Microsoft SSO is niet geconfigureerd.")
        return RedirectResponse("/login", status_code=303)

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    request.session["azure_sso_state"] = state
    request.session["azure_sso_nonce"] = nonce

    params = {
        "client_id": AZURE_SSO["client_id"],
        "response_type": "code",
        "redirect_uri": AZURE_SSO["redirect_uri"],
        "response_mode": "query",
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    }
    authorize_url = (
        f"https://login.microsoftonline.com/{AZURE_SSO['tenant_id']}/oauth2/v2.0/authorize?"
        + "&".join(f"{k}={v}" for k, v in params.items())
    )
    return RedirectResponse(authorize_url)


@app.get("/auth/microsoft/callback")
async def microsoft_sso_callback(request: Request):
    if not AZURE_SSO:
        flash(request, "error", "Microsoft SSO is niet geconfigureerd.")
        return RedirectResponse("/login", status_code=303)

    expected_state = request.session.pop("azure_sso_state", None)
    expected_nonce = request.session.pop("azure_sso_nonce", None)

    error = request.query_params.get("error")
    if error:
        desc = request.query_params.get("error_description", error)
        flash(request, "error", f"Microsoft heeft de aanvraag afgewezen: {desc}")
        return RedirectResponse("/login", status_code=303)

    state = request.query_params.get("state", "")
    if not expected_state or not secrets.compare_digest(expected_state, state):
        flash(request, "error", "Ongeldige state — herstart de inlog.")
        return RedirectResponse("/login", status_code=303)

    code = request.query_params.get("code", "")
    if not code:
        flash(request, "error", "Geen authorization code ontvangen van Microsoft.")
        return RedirectResponse("/login", status_code=303)

    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
            f"https://login.microsoftonline.com/{AZURE_SSO['tenant_id']}/oauth2/v2.0/token",
            data={
                "grant_type": "authorization_code",
                "client_id": AZURE_SSO["client_id"],
                "client_secret": AZURE_SSO["client_secret"],
                "code": code,
                "redirect_uri": AZURE_SSO["redirect_uri"],
                "scope": "openid profile email",
            },
        )

    if token_resp.status_code != 200:
        flash(request, "error", "Token-uitwisseling met Microsoft mislukt.")
        return RedirectResponse("/login", status_code=303)

    id_token = token_resp.json().get("id_token", "")
    if not id_token:
        flash(request, "error", "Geen ID token in respons.")
        return RedirectResponse("/login", status_code=303)

    parts = id_token.split(".")
    if len(parts) < 2:
        flash(request, "error", "ID token ongeldig formaat.")
        return RedirectResponse("/login", status_code=303)

    padding = 4 - len(parts[1]) % 4
    payload = base64.urlsafe_b64decode(parts[1] + "=" * padding)
    claims = json.loads(payload)

    if claims.get("aud") != AZURE_SSO["client_id"]:
        flash(request, "error", "ID token audience klopt niet.")
        return RedirectResponse("/login", status_code=303)

    if claims.get("tid") != AZURE_SSO["tenant_id"]:
        flash(request, "error", "ID token tenant klopt niet.")
        return RedirectResponse("/login", status_code=303)

    if expected_nonce and claims.get("nonce") != expected_nonce:
        flash(request, "error", "ID token nonce klopt niet.")
        return RedirectResponse("/login", status_code=303)

    if claims.get("exp", 0) < time.time():
        flash(request, "error", "ID token is verlopen.")
        return RedirectResponse("/login", status_code=303)

    email = (claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").lower()
    name = claims.get("name", email)

    if not email:
        flash(request, "error", "Geen e-mailadres in Microsoft account gevonden.")
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not user:
            user = conn.execute("SELECT * FROM users WHERE username=?", (email.split("@")[0],)).fetchone()

        if not user:
            username = email.split("@")[0]
            base_username = username
            counter = 1
            while conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
                username = f"{base_username}{counter}"
                counter += 1

            conn.execute(
                "INSERT INTO users (username, email, password_hash, salt, is_admin, created_at) VALUES (?, ?, '', '', 0, ?)",
                (username, email, time.time()),
            )
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        elif not user["email"]:
            conn.execute("UPDATE users SET email=? WHERE id=?", (email, user["id"]))
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()

    request.session["user"] = {
        "user_id": user["id"],
        "username": user["username"],
        "is_admin": bool(user["is_admin"]),
        "logged_in_at": int(time.time()),
        "email": email,
        "sso": True,
    }

    flash(request, "success", f"Welkom {name}! Ingelogd via Microsoft 365.")
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(request: Request):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        flags = [dict(r) for r in conn.execute("SELECT * FROM flags ORDER BY key").fetchall()]
        kill = dict(conn.execute("SELECT * FROM kill_switch WHERE id=1").fetchone())

    flags_enabled = sum(1 for f in flags if f["enabled"])

    return render(request, "dashboard.html", page="dashboard",
        flags=flags, kill_switch=kill,
        flags_enabled=flags_enabled, flags_total=len(flags),
    )


# --- Admin web pages and actions ---


@app.get("/admin/flags", response_class=HTMLResponse)
def admin_flags_page(request: Request):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if not user.get("is_admin"):
        flash(request, "error", "Alleen admins hebben toegang tot deze pagina.")
        return RedirectResponse("/dashboard", status_code=303)

    with get_db() as conn:
        flags = [dict(r) for r in conn.execute("SELECT * FROM flags ORDER BY key").fetchall()]
        kill = dict(conn.execute("SELECT * FROM kill_switch WHERE id=1").fetchone())

    return render(request, "admin.html", page="admin", flags=flags, kill_switch=kill)


@app.post("/admin/flags/create")
def admin_create_flag(request: Request, key: str = Form(...), value: str = Form(...), description: str = Form("")):
    user = get_session(request)
    if not user or not user.get("is_admin"):
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        conn.execute(
            """INSERT INTO flags (key, value, description, enabled, updated_at)
               VALUES (?, ?, ?, 1, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value, description=excluded.description, updated_at=excluded.updated_at""",
            (key.strip(), value.strip(), description.strip(), time.time()),
        )
        conn.commit()

    flash(request, "success", f"Flag aangemaakt: {key}")
    return RedirectResponse("/admin/flags", status_code=303)


@app.post("/admin/flags/{key}/toggle")
def admin_toggle_flag(request: Request, key: str):
    user = get_session(request)
    if not user or not user.get("is_admin"):
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        row = conn.execute("SELECT enabled FROM flags WHERE key=?", (key,)).fetchone()
        if row:
            new_val = 0 if row["enabled"] else 1
            conn.execute("UPDATE flags SET enabled=?, updated_at=? WHERE key=?", (new_val, time.time(), key))
            conn.commit()

    return RedirectResponse("/admin/flags", status_code=303)


@app.post("/admin/flags/{key}/update")
def admin_update_flag_value(request: Request, key: str, value: str = Form(...)):
    user = get_session(request)
    if not user or not user.get("is_admin"):
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        conn.execute("UPDATE flags SET value=?, updated_at=? WHERE key=?", (value.strip(), time.time(), key))
        conn.commit()

    flash(request, "success", f"Flag bijgewerkt: {key}")
    return RedirectResponse("/admin/flags", status_code=303)


@app.post("/admin/flags/{key}/delete")
def admin_delete_flag_web(request: Request, key: str):
    user = get_session(request)
    if not user or not user.get("is_admin"):
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        conn.execute("DELETE FROM flags WHERE key=?", (key,))
        conn.commit()

    flash(request, "success", f"Flag verwijderd: {key}")
    return RedirectResponse("/admin/flags", status_code=303)


@app.post("/admin/kill-switch/toggle")
def admin_toggle_kill_switch(request: Request, reason: str = Form("")):
    user = get_session(request)
    if not user or not user.get("is_admin"):
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        current = conn.execute("SELECT active FROM kill_switch WHERE id=1").fetchone()
        new_active = 0 if current["active"] else 1
        conn.execute(
            "UPDATE kill_switch SET active=?, reason=?, activated_at=? WHERE id=1",
            (new_active, reason.strip(), time.time() if new_active else None),
        )
        conn.commit()

    status = "geactiveerd" if new_active else "gedeactiveerd"
    cat = "error" if new_active else "success"
    flash(request, cat, f"Kill switch {status}.")
    return RedirectResponse("/admin/flags", status_code=303)


# --- Device web pages ---


@app.get("/devices", response_class=HTMLResponse)
def devices_page(request: Request):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    now = time.time()
    with get_db() as conn:
        if user.get("is_admin"):
            rows = conn.execute("SELECT d.*, u.username as owner FROM devices d LEFT JOIN users u ON d.owner_id=u.id ORDER BY d.last_seen DESC").fetchall()
        else:
            rows = conn.execute("SELECT d.*, u.username as owner FROM devices d LEFT JOIN users u ON d.owner_id=u.id WHERE d.owner_id=? ORDER BY d.last_seen DESC", (user["user_id"],)).fetchall()

    devices = []
    for r in rows:
        d = dict(r)
        last = d.get("last_seen") or 0
        d["online"] = (now - last) < 300
        try:
            d["key_fp"] = key_fingerprint(d.get("device_pubkey"))
        except Exception:
            d["key_fp"] = "?"
        d.pop("device_pubkey", None)
        if last > 0:
            ago = int(now - last)
            if ago < 60:
                d["last_seen_fmt"] = f"{ago}s geleden"
            elif ago < 3600:
                d["last_seen_fmt"] = f"{ago // 60}m geleden"
            elif ago < 86400:
                d["last_seen_fmt"] = f"{ago // 3600}u geleden"
            else:
                d["last_seen_fmt"] = f"{ago // 86400}d geleden"
        else:
            d["last_seen_fmt"] = "Nooit"
        devices.append(d)

    return render(request, "devices.html", page="devices", devices=devices)


@app.get("/devices/{dongle_id}/live", response_class=HTMLResponse)
def device_live_page(request: Request, dongle_id: str):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if not (user.get("is_admin") or _user_owns_device(request, dongle_id)):
        flash(request, "error", "Dit device is niet van jou.")
        return RedirectResponse("/devices", status_code=303)
    with get_db() as conn:
        row = conn.execute("SELECT device_name, car_model FROM devices WHERE dongle_id=?", (dongle_id,)).fetchone()
    name = (row["device_name"] if row else "") or dongle_id
    return render(request, "device_live.html", page="devices",
                  dongle_id=dongle_id, device_name=name,
                  car_model=(row["car_model"] if row else "") or "")


@app.post("/devices/register")
def register_device(request: Request, dongle_id: str = Form(...), device_name: str = Form("comma device"), car_model: str = Form("")):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    dongle_id = dongle_id.strip()
    if len(dongle_id) < 3:
        flash(request, "error", "Dongle ID moet minimaal 3 tekens zijn.")
        return RedirectResponse("/devices", status_code=303)

    with get_db() as conn:
        existing = conn.execute("SELECT owner_id FROM devices WHERE dongle_id=?", (dongle_id,)).fetchone()
        if existing and existing["owner_id"] and existing["owner_id"] != user["user_id"]:
            flash(request, "error", "Dit device is al gekoppeld aan een andere gebruiker.")
            return RedirectResponse("/devices", status_code=303)

        conn.execute(
            """INSERT INTO devices (dongle_id, owner_id, device_name, car_model, registered_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(dongle_id) DO UPDATE SET
                 owner_id=excluded.owner_id, device_name=excluded.device_name, car_model=excluded.car_model""",
            (dongle_id, user["user_id"], device_name.strip(), car_model.strip(), time.time()),
        )
        conn.commit()

    flash(request, "success", f"Device {dongle_id} geregistreerd.")
    return RedirectResponse("/devices", status_code=303)


@app.post("/devices/{dongle_id}/delete")
def delete_device_web(request: Request, dongle_id: str):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        if user.get("is_admin"):
            conn.execute("DELETE FROM devices WHERE dongle_id=?", (dongle_id,))
        else:
            conn.execute("DELETE FROM devices WHERE dongle_id=? AND owner_id=?", (dongle_id, user["user_id"]))
        conn.commit()

    flash(request, "success", f"Device {dongle_id} verwijderd.")
    return RedirectResponse("/devices", status_code=303)


# --- Rides web pages ---


@app.get("/rides", response_class=HTMLResponse)
def rides_page(request: Request):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    now = time.time()
    with get_db() as conn:
        if user.get("is_admin"):
            rows = conn.execute(
                "SELECT r.*, d.device_name, d.car_model FROM rides r LEFT JOIN devices d ON r.dongle_id=d.dongle_id ORDER BY r.started_at DESC LIMIT 100"
            ).fetchall()
        else:
            device_ids = [
                r["dongle_id"] for r in
                conn.execute("SELECT dongle_id FROM devices WHERE owner_id=?", (user["user_id"],)).fetchall()
            ]
            if device_ids:
                placeholders = ",".join("?" * len(device_ids))
                rows = conn.execute(
                    f"SELECT r.*, d.device_name, d.car_model FROM rides r LEFT JOIN devices d ON r.dongle_id=d.dongle_id WHERE r.dongle_id IN ({placeholders}) ORDER BY r.started_at DESC LIMIT 100",
                    device_ids,
                ).fetchall()
            else:
                rows = []

    rides = []
    for r in rows:
        ride = dict(r)
        started = ride["started_at"]
        import datetime as dt
        ride["date_fmt"] = dt.datetime.fromtimestamp(started).strftime("%d-%m-%Y")
        ride["time_fmt"] = dt.datetime.fromtimestamp(started).strftime("%H:%M")
        dur = ride.get("duration_sec") or 0
        ride["duration_fmt"] = f"{dur // 60}m {dur % 60}s" if dur else "—"
        dist = ride.get("distance_km") or 0
        ride["distance_fmt"] = f"{dist:.1f} km" if dist else "—"
        ride["engaged_fmt"] = f"{ride.get('engaged_pct', 0):.0f}%"
        rides.append(ride)

    total_km = sum(r.get("distance_km") or 0 for r in rides)
    total_rides = len(rides)
    total_engaged = sum(r.get("engaged_pct", 0) for r in rides) / max(total_rides, 1)

    return render(request, "rides.html", page="rides",
        rides=rides, total_km=total_km, total_rides=total_rides,
        avg_engaged=total_engaged,
    )


@app.get("/rides/{ride_id}", response_class=HTMLResponse)
def ride_detail_page(request: Request, ride_id: int):
    user = get_session(request)
    if not user:
        return RedirectResponse("/login", status_code=303)

    with get_db() as conn:
        row = conn.execute(
            "SELECT r.*, d.device_name, d.car_model FROM rides r LEFT JOIN devices d ON r.dongle_id=d.dongle_id WHERE r.id=?",
            (ride_id,),
        ).fetchone()

    if not row:
        flash(request, "error", "Rit niet gevonden.")
        return RedirectResponse("/rides", status_code=303)

    ride = dict(row)
    import datetime as dt
    ride["date_fmt"] = dt.datetime.fromtimestamp(ride["started_at"]).strftime("%d-%m-%Y %H:%M")
    dur = ride.get("duration_sec") or 0
    ride["duration_fmt"] = f"{dur // 60}m {dur % 60}s"
    ride["route"] = json.loads(ride.get("route_json") or "[]")

    return render(request, "ride_detail.html", page="rides", ride=ride)


init_db()
