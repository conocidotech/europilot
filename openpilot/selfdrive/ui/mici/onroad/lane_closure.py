"""Onroad heads-up for an upcoming NDW lane closure (wegwerk / incident, EUROPILOT-71).

Reads euNdwMatrixSigns.upcoming -- the matrix gantry ahead, already carrying the
closed lanes, road and distance (filled by europilot/gateway.py). What to show
lives in europilot.hud_format.lane_closure (tested without raylib); this widget
only draws it. A HEADS-UP only; it never touches control.
"""

import raylib_nb as rl

from europilot.hud_format import lane_closure
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

_AMBER = (240, 182, 42)
_RED = (222, 62, 62)
_PAD_X = 30
_GAP = 18
_HEIGHT = 80
_TEXT_FS = 42
_DIST_FS = 30
_TOP_OFFSET = 508   # below the sign heads-up (408) and easing pill (300)


class LaneClosureHeadsUp(Widget):
  def __init__(self):
    super().__init__()
    self._alpha = FirstOrderFilter(0.0, 0.15, 1 / gui_app.target_fps)
    self._text = ""
    self._dist_txt = ""
    self._color = _AMBER
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._font_medium = gui_app.font(FontWeight.MEDIUM)

  def _update_state(self):
    shown = None
    if ui_state.sm.valid["euNdwMatrixSigns"]:
      g = ui_state.sm["euNdwMatrixSigns"].upcoming
      shown = lane_closure(g.valid, str(g.road), list(g.closedLanes), float(g.distance), g.flashing)

    self._alpha.update(1.0 if shown else 0.0)
    if shown:
      self._text, self._dist_txt, red = shown
      self._color = _RED if red else _AMBER

  def _render(self, rect: rl.Rectangle):
    a = self._alpha.x
    if a < 1e-2:
      return

    tw = measure_text_cached(self._font_bold, self._text, _TEXT_FS)
    dw = measure_text_cached(self._font_medium, self._dist_txt, _DIST_FS)

    pill_w = tw.x + _GAP + dw.x + 2 * _PAD_X
    x = rect.x + (rect.width - pill_w) / 2.0
    y = rect.y + _TOP_OFFSET

    rl.draw_rectangle_rounded(rl.Rectangle(x, y, pill_w, _HEIGHT), 0.5, 12, rl.Color(0, 0, 0, int(180 * a)))

    r, g, b = self._color
    col = rl.Color(r, g, b, int(255 * a))
    dim = rl.Color(255, 255, 255, int(150 * a))

    cx = x + _PAD_X
    rl.draw_text_ex(self._font_bold, self._text, rl.Vector2(cx, y + (_HEIGHT - tw.y) / 2.0), _TEXT_FS, 0, col)
    cx += tw.x + _GAP
    rl.draw_text_ex(self._font_medium, self._dist_txt, rl.Vector2(cx, y + (_HEIGHT - dw.y) / 2.0), _DIST_FS, 0, dim)
