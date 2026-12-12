"""EUROPILOT-43: update source and the AGNOS choice stay what europilot/OTA.md says."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "openpilot/selfdrive/ui/installer/installer.cc"
AGNOS = ROOT / "openpilot/system/hardware/tici/agnos.json"


def test_installer_points_origin_at_europilot():
  src = INSTALLER.read_text()
  urls = re.findall(r'get_str\("(https://[^"]+)"', src)
  assert urls == ["https://github.com/conocidotech/europilot.git"]
  assert 'GIT_SSH_URL "git@github.com:conocidotech/europilot.git"' in src
  assert "commaai/openpilot" not in src


def test_agnos_images_reused_from_comma():
  images = json.loads(AGNOS.read_text())
  assert images, "agnos.json is empty"
  assert all(i["url"].startswith("https://commadist.azureedge.net/") for i in images)
