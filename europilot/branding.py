"""Europilot branding without editing upstream assets or strings (EUROPILOT-7).

Two hooks, each one line in upstream:
  * eu_asset()  -- gui_app.texture() looks in europilot/overlay/assets/ first, so a logo or
    icon is swapped by dropping a file with the upstream name there (spinner_comma.png is our
    boot logo). Nothing is copied over upstream files, so the git checkout on the device stays
    clean and updates keep working.
  * brand_text() -- UnifiedLabel.text renames the PRODUCT "openpilot" to "Europilot".
    comma's own services stay comma (data sharing, comma.ai/terms, connect.comma.ai pairing)
    because renaming those would make the text untrue; "upstream openpilot" stays too, and
    paths, URLs and identifiers (openpilot/..., openpilot.comma.ai) are never touched.
"""

import re
from pathlib import Path

OVERLAY_ASSETS = Path(__file__).resolve().parent / "overlay" / "assets"
PRODUCT = "Europilot"

# a bare word: not glued to a path, URL, identifier or version separator
_WORD = re.compile(r"(?<![\w./@-])openpilot(?![\w/@-]|\.[A-Za-z])", re.IGNORECASE)
_KEEP_BEFORE = ("upstream ",)


def eu_asset(assets_dir, rel: str):
  """The overlay file for an upstream asset path, else the upstream one (same type back)."""
  if rel and ".." not in Path(rel).parts and not rel.startswith("/"):
    p = OVERLAY_ASSETS / rel
    if p.is_file():
      return p
  return assets_dir.joinpath(rel)


def brand_text(s: str) -> str:
  if not s or "openpilot" not in s.lower():
    return s

  def sub(m: re.Match) -> str:
    before = s[max(0, m.start() - 16):m.start()].lower()
    if before.endswith(_KEEP_BEFORE):
      return m.group(0)
    return PRODUCT

  return _WORD.sub(sub, s)
