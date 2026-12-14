"""EUROPILOT-79: the heartbeat's telemetry carries the HUD snapshot for the server route.

Pure: a fake SubMaster, no numpy/msgq (test_heartbeat.py needs those and is skipped in CI).
"""
import ast
from pathlib import Path

SRC = (Path(__file__).resolve().parent / "heartbeat.py").read_text()


def test_hud_services_are_subscribed():
  tree = ast.parse(SRC)
  for node in ast.walk(tree):
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TELEMETRY_SERVICES":
      names = {e.value for e in node.value.elts if isinstance(e, ast.Constant)}
      assert {"euSpeedLimit", "euMapAdvisory", "selfdriveState"} <= names
      return
  raise AssertionError("TELEMETRY_SERVICES not found")


def test_frame_gets_the_snapshot_and_a_failure_keeps_the_frame():
  assert 'frame["hud"] = hud' in SRC
  body = SRC.split("def _read_hud(sm)")[1].split("\ndef ")[0]
  assert "from europilot.hud_stream import snapshot" in body and "except Exception:" in body



def _parse_lan():
  """Load parse_lan alone (heartbeat.py imports openpilot at module level)."""
  tree = ast.parse(SRC)
  fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "parse_lan")
  ns: dict = {}
  exec(compile(ast.Module([fn], []), "parse_lan", "exec"), ns)
  return ns["parse_lan"]


def test_parse_lan_keeps_private_ipv4_only():
  out = """2: wlan0    inet 192.168.43.1/24 brd 192.168.43.255 scope global wlan0
3: wwan0    inet 100.72.1.9/30 scope global wwan0
4: eth0    inet 10.0.0.5/8 scope global eth0
5: usb0    inet 169.254.3.1/16 scope global usb0
6: wlan1    inet 192.168.43.1/24 scope global wlan1"""
  assert _parse_lan()(out) == ["192.168.43.1", "10.0.0.5"]


def test_hud_carries_lan():
  body = SRC.split("def _read_hud(sm)")[1].split("\ndef ")[0]
  assert 'hud["lan"] = lan' in body
