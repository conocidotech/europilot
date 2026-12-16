"""EUROPILOT-75: our one-line hooks sit on anchors upstream rarely touches.

A hook is one line, but if upstream edits the line next to it the 3-way merge
still conflicts. Measured against upstream master 4f3eb3f8fe (canary run
49269980196): next to the MPC calls and in the middle of the key list both
conflicted; on these anchors neither does.
"""

from pathlib import Path

OP = Path(__file__).resolve().parents[1] / "openpilot"


def _next_line(path: Path, anchor: str) -> str:
    lines = path.read_text().splitlines()
    i = [n for n, line in enumerate(lines) if line.strip() == anchor]
    assert len(i) == 1, f"anchor not found once in {path.name}: {anchor}"
    return lines[i[0] + 1].strip()


def test_params_include_follows_the_last_key():
    nxt = _next_line(OP / "common/params_keys.h", '{"Version", {PERSISTENT, STRING}},')
    assert nxt == '#include "../../europilot/params_keys.inc"  // europilot'


def test_planner_easing_follows_reset_state():
    nxt = _next_line(OP / "selfdrive/controls/lib/longitudinal_planner.py",
                     "reset_state = reset_state or not v_cruise_initialized")
    assert nxt == "v_cruise = self._eu_easing.apply(v_cruise, sm, reset_state)  # europilot"


MICI_ONROAD = OP / "selfdrive/ui/mici/onroad"


def test_road_view_draws_europilot_overlays_through_one_hook():
    # EUROPILOT-78: one call after the HUD, no widget imports in upstream code
    src = (MICI_ONROAD / "augmented_road_view.py").read_text()
    nxt = _next_line(MICI_ONROAD / "augmented_road_view.py", "self._hud_renderer.render(self._content_rect)")
    assert nxt.startswith("eu_overlays(self).render(self._content_rect)")
    for widget in ("EasingPill", "SignHeadsUp", "LaneClosureHeadsUp"):
        assert widget not in src, widget
    assert src.rstrip().splitlines()[-1].startswith("from openpilot.selfdrive.ui.mici.onroad.europilot_overlays import eu_overlays")


def test_every_overlay_is_registered():
    src = (MICI_ONROAD / "europilot_overlays.py").read_text()
    reg = src.split("[EasingPill(), ")[1].split("]")[0]
    assert "SignHeadsUp()" in reg and "LaneClosureHeadsUp()" in reg
    assert "EasingPill()" in src


def test_engaged_path_colour_is_the_accent():
    theme = (OP / "selfdrive/ui/mici/theme.py").read_text()
    renderer = (MICI_ONROAD / "model_renderer.py").read_text()
    assert "ACCENT = rl.Color(31, 199, 125, 255)" in theme
    assert "UIStatus.ENGAGED: rl.Color(31, 199, 125, 255)," in renderer   # keep both in step
