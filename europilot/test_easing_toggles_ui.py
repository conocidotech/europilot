"""EUROPILOT-67: every easing toggle the planner reads is switchable on the device.

Reads the source (the mici UI needs raylib, which this CI job does not have):
each Europilot*Easing key that europilot.easing.CruiseEasing reads must appear
as a BigParamControl in the comma four toggles screen, flag a restart (the key
is read once at process start), and be in the refresh list.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EASING = (ROOT / "europilot" / "easing.py").read_text()
TOGGLES = (ROOT / "openpilot/selfdrive/ui/mici/layouts/settings/toggles.py").read_text()

PLANNER_KEYS = set(re.findall(r'get_bool\("(Europilot\w+Easing)"\)', EASING))


def test_planner_reads_the_four_easing_keys():
  assert PLANNER_KEYS == {"EuropilotCameraEasing", "EuropilotRoundaboutEasing",
                          "EuropilotCurveEasing", "EuropilotBumpEasing",
                          "EuropilotComfortEasing"}


def test_each_key_has_a_restart_flagging_toggle():
  for key in PLANNER_KEYS:
    m = re.search(r'BigParamControl\([^)]*"' + key + r'"[^)]*\)', TOGGLES, re.S)
    assert m, f"{key}: geen schakelaar in het instellingenscherm"
    assert "restart_needed_callback" in m.group(0), f"{key}: vraagt geen herstart"


def test_each_key_is_refreshed():
  for key in PLANNER_KEYS:
    assert f'("{key}",' in TOGGLES, f"{key}: niet in _refresh_toggles"
