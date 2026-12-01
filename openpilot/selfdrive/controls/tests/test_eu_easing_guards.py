"""Europilot easing guards in the longitudinal planner (PR #39 review)."""
import ast
from pathlib import Path

from openpilot.selfdrive.controls.lib.longitudinal_planner import EU_MIN_BUMP_KPH, EU_MIN_ROUNDABOUT_KPH, EU_MIN_TARGET_KPH, EU_STALE_S, eu_fresh, eu_target_ok

SELFDRIVED = Path(__file__).resolve().parents[2] / "selfdrived" / "selfdrived.py"
PROCESS_CONFIG = Path(__file__).resolve().parents[3] / "system" / "manager" / "process_config.py"


def test_low_target_is_ignored():
  assert not eu_target_ok(-1)
  assert not eu_target_ok(0)
  assert not eu_target_ok(EU_MIN_TARGET_KPH - 1)
  assert eu_target_ok(EU_MIN_TARGET_KPH)
  assert eu_target_ok(50)


def test_roundabout_has_its_own_lower_floor():
  from europilot.cruise import ROUNDABOUT_MINI_KPH, ROUNDABOUT_SMALL_KPH
  assert not eu_target_ok(ROUNDABOUT_MINI_KPH)          # the generic floor would drop it ...
  assert eu_target_ok(ROUNDABOUT_MINI_KPH, EU_MIN_ROUNDABOUT_KPH)   # ... the roundabout's does not
  assert eu_target_ok(ROUNDABOUT_SMALL_KPH, EU_MIN_ROUNDABOUT_KPH)
  assert not eu_target_ok(EU_MIN_ROUNDABOUT_KPH - 1, EU_MIN_ROUNDABOUT_KPH)
  assert not eu_target_ok(-1, EU_MIN_ROUNDABOUT_KPH)


def test_bump_floor_covers_every_bump_speed():
  from europilot.cruise import BUMP_KPH
  for kph in BUMP_KPH.values():
    assert eu_target_ok(kph, EU_MIN_BUMP_KPH)
  assert not eu_target_ok(EU_MIN_BUMP_KPH - 1, EU_MIN_BUMP_KPH)


def test_stale_speed_limit_is_ignored():
  assert eu_fresh(100.0, 100.0 + EU_STALE_S - 0.01)
  assert not eu_fresh(100.0, 100.0 + EU_STALE_S + 0.01)
  assert not eu_fresh(0.0, 0.5)   # never received


def test_every_europilot_process_is_exempt_from_process_not_running():
  tree = ast.parse(PROCESS_CONFIG.read_text())
  procs = {n.args[0].value for n in ast.walk(tree)
           if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("PythonProcess", "NativeProcess")
           and n.args and isinstance(n.args[0], ast.Constant) and str(n.args[0].value).startswith("europilot")}
  assert procs, "no europilot processes found"
  src = SELFDRIVED.read_text()
  for p in procs:
    assert f'"{p}"' in src.split("EUROPILOT_ADVISORY_PROCS = ")[1].split("\n")[0], p
  assert "not_running - EUROPILOT_ADVISORY_PROCS" in src
