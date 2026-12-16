"""Europilot onroad overlays for the mici road view, behind one hook (EUROPILOT-78).

augmented_road_view.py carries a single call -- `eu_overlays(self).render(rect)` --
right after the HUD renders, instead of three imports, three widgets and three
render calls spread over upstream code. New overlays are added here, not there.
"""

from openpilot.selfdrive.ui.mici.onroad.easing_pill import EasingPill
from openpilot.selfdrive.ui.mici.onroad.lane_closure import LaneClosureHeadsUp
from openpilot.selfdrive.ui.mici.onroad.sign_headsup import SignHeadsUp

_ATTR = "_europilot_overlays"


class EuropilotOverlays:
  """Draw order matters: later widgets paint over earlier ones."""

  def __init__(self, widgets=None):
    self.widgets = widgets if widgets is not None else [EasingPill(), SignHeadsUp(), LaneClosureHeadsUp()]

  def render(self, rect) -> None:
    for w in self.widgets:
      w.render(rect)


def eu_overlays(view) -> EuropilotOverlays:
  """The overlays of this view, made on first use (no __init__ hook needed)."""
  ov = getattr(view, _ATTR, None)
  if ov is None:
    ov = EuropilotOverlays()
    setattr(view, _ATTR, ov)
  return ov
