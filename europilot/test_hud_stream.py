"""EUROPILOT-79: the read-only status stream for the phone / Android Auto."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace as NS

from europilot import hud_stream as hs

NOW = 1000.0


class FakeSM(dict):
  def __init__(self, age=0.1, valid=True, sl=None, ma=None, ss=None):
    super().__init__(
      euSpeedLimit=sl or NS(valid=True, speedLimit=50, source="ndwMandatory"),
      euMapAdvisory=ma or NS(valid=True, cameraDistance=-1.0, cameraKind="", roundaboutDistance=-1.0,
                             roundaboutKind="", bumpDistance=-1.0, bumpKind=""),
      selfdriveState=ss or NS(enabled=True, alertText1=""),
    )
    self.valid = dict.fromkeys(self, valid)
    self.recv_time = dict.fromkeys(self, NOW - age)


def test_fresh_snapshot_shows_limit_source_and_engaged():
  d = hs.snapshot(FakeSM(), NOW)
  assert d["speed_limit"] == {"ok": True, "kmh": 50, "source": "NDW"}
  assert d["openpilot"] == {"ok": True, "engaged": True, "alert": None}
  assert d["ahead"] == {"ok": True, "next": None}


def test_stale_data_is_never_served_as_current():
  d = hs.snapshot(FakeSM(age=hs.STALE_S + 0.1), NOW)
  assert d["speed_limit"] == {"ok": False, "kmh": None, "source": None}
  assert d["openpilot"]["ok"] is False and d["openpilot"]["engaged"] is None
  assert d["ahead"]["ok"] is False


def test_never_received_is_not_ok():
  sm = FakeSM()
  sm.recv_time = dict.fromkeys(sm, 0.0)
  assert hs.snapshot(sm, NOW)["speed_limit"]["ok"] is False


def test_implausible_limit_is_withheld():
  sm = FakeSM(sl=NS(valid=True, speedLimit=250, source="osm"))
  assert hs.snapshot(sm, NOW)["speed_limit"]["kmh"] is None


def test_nearest_hazard_ahead_wins():
  ma = NS(valid=True, cameraDistance=400.0, cameraKind="fixed", roundaboutDistance=120.4,
          roundaboutKind="mini", bumpDistance=-1.0, bumpKind="")
  assert hs.snapshot(FakeSM(ma=ma), NOW)["ahead"]["next"] == {"kind": "roundabout", "distance_m": 120, "detail": "mini"}


def test_http_is_get_only_and_serves_json():
  state = hs._State()
  state.set(hs.snapshot(FakeSM(), NOW))
  srv = ThreadingHTTPServer(("127.0.0.1", 0), hs.make_handler(state))
  threading.Thread(target=srv.serve_forever, daemon=True).start()
  base = f"http://127.0.0.1:{srv.server_address[1]}"
  try:
    assert json.loads(urllib.request.urlopen(base + "/status", timeout=5).read())["speed_limit"]["kmh"] == 50
    try:
      urllib.request.urlopen(urllib.request.Request(base + "/status", data=b"x", method="POST"), timeout=5)
      raise AssertionError("POST accepted")
    except urllib.error.HTTPError as e:
      assert e.code == 405
  finally:
    srv.shutdown()


def test_only_starts_with_the_param_on():
  import ast
  from pathlib import Path
  src = (Path(__file__).resolve().parents[1] / "openpilot/system/manager/process_config.py").read_text()
  line = next(ln for ln in src.splitlines() if '"europilot_hudstreamd"' in ln)
  assert 'get_bool("EuropilotHudStream")' in line
  assert "always_run" not in line and "only_onroad" not in line
  ast.parse(src)
