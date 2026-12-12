#!/usr/bin/env python3
"""europilot_hudstreamd -- read-only europilot status for a phone (EUROPILOT-79).

Serves what the onroad HUD shows -- speed limit with its source, the next
camera / roundabout / bump with distance, engaged state, the active alert -- as
JSON on the local network, so the companion app can put it on an Android Auto
screen. The phone reaches the comma over its own hotspot; no external server is
in the loop.

Read-only by construction: the HTTP handler only answers GET, the process only
subscribes, and it publishes nothing on the bus. It carries no GPS position.

Opt-in: process_config starts it only when Param EuropilotHudStream is on, so
with the flag off no extra process runs. Stale data is never served as current:
every block carries `ok`, and a service older than STALE_S is reported as not ok
with its value withheld -- the phone shows "geen verbinding", not an old limit.

Endpoints (port PORT):
  GET /status   one JSON snapshot
  GET /stream   Server-Sent Events, one snapshot every 1/RATE_HZ s
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from europilot.hud_format import sign_number, source_badge

PORT = 8765
RATE_HZ = 10.0
STALE_S = 1.5
SERVICES = ["euSpeedLimit", "euMapAdvisory", "selfdriveState"]
SCHEMA = 1


def _fresh(recv_time: float, now: float) -> bool:
  return recv_time > 0 and (now - recv_time) <= STALE_S


def _ahead(kind: str, distance, detail: str = "") -> dict | None:
  if distance is None or distance < 0:
    return None
  return {"kind": kind, "distance_m": round(float(distance)), "detail": detail}


def snapshot(sm, now: float) -> dict:
  """Pure: build the payload from a SubMaster-like object (sm[svc], sm.valid,
  sm.recv_time). Never raises on missing data; a block it cannot trust is ok=False."""
  out: dict = {"schema": SCHEMA}

  sl_ok = _fresh(sm.recv_time["euSpeedLimit"], now) and sm.valid["euSpeedLimit"]
  sl = sm["euSpeedLimit"] if sl_ok else None
  number = sign_number(bool(sl.valid), int(sl.speedLimit)) if sl is not None else None
  out["speed_limit"] = {
    "ok": number is not None,
    "kmh": int(number) if number is not None else None,
    "source": source_badge(str(sl.source)) if number is not None else None,
  }

  ma_ok = _fresh(sm.recv_time["euMapAdvisory"], now) and sm.valid["euMapAdvisory"]
  ahead = None
  if ma_ok and sm["euMapAdvisory"].valid:
    ma = sm["euMapAdvisory"]
    candidates = [
      _ahead("camera", ma.cameraDistance, str(ma.cameraKind)),
      _ahead("roundabout", ma.roundaboutDistance, str(ma.roundaboutKind)),
      _ahead("bump", ma.bumpDistance, str(ma.bumpKind)),
    ]
    candidates = [c for c in candidates if c is not None]
    ahead = min(candidates, key=lambda c: c["distance_m"]) if candidates else None
  out["ahead"] = {"ok": bool(ma_ok), "next": ahead}

  ss_ok = _fresh(sm.recv_time["selfdriveState"], now)
  ss = sm["selfdriveState"] if ss_ok else None
  out["openpilot"] = {
    "ok": ss is not None,
    "engaged": bool(ss.enabled) if ss is not None else None,
    "alert": (str(ss.alertText1) or None) if ss is not None else None,
  }
  return out


class _State:
  def __init__(self):
    self.lock = threading.Lock()
    self.payload = b'{"schema": 1, "starting": true}'

  def set(self, d: dict):
    with self.lock:
      self.payload = json.dumps(d, separators=(",", ":")).encode()

  def get(self) -> bytes:
    with self.lock:
      return self.payload


def make_handler(state: _State):
  class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet; this runs at 10 Hz per client
      pass

    def _headers(self, code: int, ctype: str):
      self.send_response(code)
      self.send_header("Content-Type", ctype)
      self.send_header("Cache-Control", "no-store")
      self.end_headers()

    def do_GET(self):
      if self.path == "/status":
        self._headers(200, "application/json")
        self.wfile.write(state.get())
      elif self.path == "/stream":
        self._headers(200, "text/event-stream")
        try:
          while True:
            self.wfile.write(b"data: " + state.get() + b"\n\n")
            self.wfile.flush()
            time.sleep(1.0 / RATE_HZ)
        except (BrokenPipeError, ConnectionResetError):
          return
      else:
        self._headers(404, "text/plain")

    def _refuse(self):
      self._headers(405, "text/plain")

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse

  return Handler


def main():
  import openpilot.cereal.messaging as messaging
  from europilot.loopwatch import LoopWatch

  sm = messaging.SubMaster(SERVICES)
  state = _State()
  server = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(state))
  server.daemon_threads = True
  threading.Thread(target=server.serve_forever, daemon=True).start()
  watch = LoopWatch("hudstreamd", budget_s=0.5)
  while True:
    watch.tick()
    try:
      sm.update(int(1000 / RATE_HZ))
      state.set(snapshot(sm, time.monotonic()))
    except Exception:
      state.set({"schema": SCHEMA, "error": "snapshot failed"})


if __name__ == "__main__":
  main()
