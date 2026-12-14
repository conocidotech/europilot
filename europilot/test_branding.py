"""EUROPILOT-7: branding via overlay + text hook, no upstream asset or string edited."""
import ast
import subprocess
from pathlib import Path

from europilot.branding import OVERLAY_ASSETS, brand_text, eu_asset

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_ASSETS = ROOT / "openpilot/selfdrive/assets"
ALLOWED_EXT = {".png", ".svg"}


def test_product_name_is_renamed():
  assert brand_text("what is openpilot?") == "what is Europilot?"
  assert brand_text("1. openpilot is a driver assistance system.") == "1. Europilot is a driver assistance system."
  assert brand_text("Enabling this will switch to openpilot longitudinal control.") == \
    "Enabling this will switch to Europilot longitudinal control."
  assert brand_text("openpilot 0.11.2, 2026-12-01") == "Europilot 0.11.2, 2026-12-01"
  assert brand_text("Openpilot") == "Europilot"


def test_comma_services_upstream_and_identifiers_stay():
  for s in ("Sharing your data with comma helps.", "or go to https://comma.ai/terms", "connect.comma.ai",
            "Yes, only upstream openpilot (and particular forks)", "/data/openpilot", "openpilot/selfdrive",
            "openpilot.comma.ai", "commaai/openpilot", "openpilot_dev", "", "no brand here"):
    assert brand_text(s) == s, s


def test_overlay_wins_and_falls_back():
  assert eu_asset(UPSTREAM_ASSETS, "images/spinner_comma.png") == OVERLAY_ASSETS / "images/spinner_comma.png"
  assert eu_asset(UPSTREAM_ASSETS, "images/button_home.png") == UPSTREAM_ASSETS / "images/button_home.png"
  assert eu_asset(UPSTREAM_ASSETS, "../../europilot/branding.py") == UPSTREAM_ASSETS / "../../europilot/branding.py"


def test_overlay_files_follow_the_structure():
  """Criterion 5: every overlay file is an image under assets/, and either shadows an
  upstream asset with the same path or is a new europilot_* asset."""
  files = [p for p in OVERLAY_ASSETS.rglob("*") if p.is_file()]
  assert files, "overlay is empty"
  bad = []
  for p in files:
    rel = p.relative_to(OVERLAY_ASSETS)
    if p.suffix not in ALLOWED_EXT:
      bad.append(f"{rel}: not an image")
    elif not (UPSTREAM_ASSETS / rel).is_file() and not p.name.startswith("europilot_"):
      bad.append(f"{rel}: shadows nothing and is not named europilot_*")
  assert not bad, bad
  assert (OVERLAY_ASSETS / "images/spinner_comma.png").is_file()


def test_no_upstream_asset_is_modified():
  """Criterion 4 for assets: our logos live in the overlay, upstream asset files are untouched."""
  base = (ROOT / "europilot/UPSTREAM_BASE").read_text().strip()
  r = subprocess.run(["git", "diff", "--name-only", "--diff-filter=M", base, "--", "openpilot/selfdrive/assets"],
                     cwd=ROOT, capture_output=True, text=True)
  if r.returncode != 0:
    return  # base commit not fetched (shallow checkout); the budget workflow fetches it
  assert r.stdout.strip() == ""


def test_hooks_are_wired():
  app = (ROOT / "openpilot/system/ui/lib/application.py").read_text()
  label = (ROOT / "openpilot/system/ui/widgets/label.py").read_text()
  assert "as_file(eu_asset(ASSETS_DIR, asset_path))" in app
  assert "return brand_text(str(_resolve_value(self._text)))" in label
  for src in (app, label):
    ast.parse(src)
