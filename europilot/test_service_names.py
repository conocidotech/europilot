"""EUROPILOT-82: every cereal service our daemons name must exist in this openpilot.

openpilot 1.0 renamed liveTracks to radarTracks. heartbeat.py still subscribed to the old
name, SubMaster raised KeyError and all telemetry went dark, with CI green. Static on
purpose: the daemons need msgq, which this job does not build.
"""
import ast
import re
import runpy
from pathlib import Path

PKG = Path(__file__).resolve().parent
SERVICES = set(runpy.run_path(str(PKG.parent / "openpilot/cereal/services.py"))["SERVICE_LIST"])
MESSAGING_CALL = re.compile(r"(^|\.)(SubMaster|PubMaster|new_message|sub_sock|pub_sock)$")
SUBMASTER = re.compile(r"(^|\.)_?sm(\.(valid|updated|alive|recv_frame|logMonoTime))?$")


def _strings(node: ast.AST) -> set[str]:
  return {c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str)}


def service_names(src: str) -> set[str]:
  """Names used in sm["x"], SubMaster([...]) and friends, and *SERVICES lists."""
  names: set[str] = set()
  for node in ast.walk(ast.parse(src)):
    if isinstance(node, ast.Subscript) and SUBMASTER.search(ast.unparse(node.value)):
      names |= _strings(node.slice)
    elif isinstance(node, ast.Call) and MESSAGING_CALL.search(ast.unparse(node.func)):
      names |= _strings(node)
    elif isinstance(node, ast.Assign) and any(ast.unparse(t).endswith("SERVICES") for t in node.targets):
      names |= _strings(node.value)
  return names


def test_every_service_name_exists():
  files = [f for f in PKG.rglob("*.py") if not f.name.startswith("test_")]
  used = {str(f.relative_to(PKG)): service_names(f.read_text()) for f in files}
  # the scan itself must see something, or an empty result would pass
  assert {"modelV2", "carState", "gpsLocation"} <= used["heartbeat.py"]
  unknown = {f: sorted(names - SERVICES) for f, names in used.items() if names - SERVICES}
  assert not unknown, f"not in cereal/services.py: {unknown}"


def test_scan_catches_a_renamed_service():
  assert service_names('sm["liveTracks"].points') - SERVICES == {"liveTracks"}
  assert service_names('messaging.SubMaster(["carState", "liveTracks"])') - SERVICES == {"liveTracks"}
