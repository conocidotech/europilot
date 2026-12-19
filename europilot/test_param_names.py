"""EUROPILOT-82: every param our code names must be registered in this openpilot.

openpilot 1.0 dropped IsOnroad (only IsOffroad is left). Params raises UnknownKeyName on an
unregistered key, so the heartbeat's telemetry tick failed every second, with CI green.
"""
import ast
import re
from pathlib import Path

PKG = Path(__file__).resolve().parent
KEY = re.compile(r'\{"(\w+)",')
KEYS = {k for f in (PKG.parent / "openpilot/common/params_keys.h", PKG / "params_keys.inc") for k in KEY.findall(f.read_text())}
METHOD = re.compile(r"^(get|put|remove|check_key)(_\w+)?$")


def param_names(src: str) -> set[str]:
  """Literal keys in params.get_bool("X"), Params().put("X", ...) and friends."""
  names: set[str] = set()
  for node in ast.walk(ast.parse(src)):
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and METHOD.match(node.func.attr)
        and "params" in ast.unparse(node.func.value).lower() and node.args
        and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
      names.add(node.args[0].value)
  return names


def test_every_param_is_registered():
  files = [f for f in PKG.rglob("*.py") if not f.name.startswith("test_")]
  used = {str(f.relative_to(PKG)): param_names(f.read_text()) for f in files}
  # the scan itself must see something, or an empty result would pass
  assert "DongleId" in used["heartbeat.py"] and "IsOffroad" in KEYS
  unknown = {f: sorted(names - KEYS) for f, names in used.items() if names - KEYS}
  assert not unknown, f"not in params_keys: {unknown}"


def test_scan_catches_a_removed_param():
  assert param_names('params.get_bool("IsOnroad")') - KEYS == {"IsOnroad"}
  assert param_names('Params().put("IsOnroad", True)') - KEYS == {"IsOnroad"}
