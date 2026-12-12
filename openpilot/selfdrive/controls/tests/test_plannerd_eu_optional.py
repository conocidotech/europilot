"""Europilot: an invalid/missing euSpeedLimit must not invalidate the plan.

Regression for the PR #39 test drive: upstream 0.11.2 derives longitudinalPlan
and driverAssistance validity from sm.all_checks() over every input, and
euSpeedLimit is published invalid whenever no limit is known. That blocked
engagement for the whole drive (commIssue). plannerd now ignores it for the
aggregate checks.
"""
import ast
from pathlib import Path

PLANNERD = Path(__file__).resolve().parents[1] / "plannerd.py"


def _submaster_kwargs():
  tree = ast.parse(PLANNERD.read_text())
  for node in ast.walk(tree):
    if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "SubMaster":
      return {k.arg: k.value for k in node.keywords}
  raise AssertionError("SubMaster call not found in plannerd")


def test_eu_optional_lists_contain_eu_speed_limit():
  from openpilot.selfdrive.controls import plannerd
  assert "euSpeedLimit" in plannerd.EU_OPTIONAL


def test_submaster_ignores_eu_optional_for_all_checks():
  kw = _submaster_kwargs()
  for arg in ("ignore_alive", "ignore_avg_freq", "ignore_valid"):
    assert arg in kw, f"plannerd SubMaster lacks {arg}"
    assert isinstance(kw[arg], ast.Name) and kw[arg].id == "EU_OPTIONAL", arg
