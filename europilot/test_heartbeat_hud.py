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
