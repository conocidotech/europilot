"""Turn signal follows the exit (EUROPILOT-63, route 0000037c A4 exit)."""

import math
from types import SimpleNamespace

from europilot.osm.daemon import blinker_side, edge_lanes
from europilot.osm.match import curve_ahead, exit_side
from europilot.osm.test_curve_ahead import HEADING_EAST, _arc, _pt, _road, _straight


def _exit_layout(branch_side=-1, branch_deg=20.0):
  """Straight motorway east; at x=200 a slip road forks off and bends hard (R=35)."""
  main = _road(1, _straight(0, 800), oneway=True, road_class="motorway")
  ang = math.radians(branch_deg) * branch_side   # -1 = right (south) when heading east
  slip = [_pt(200 + d * math.cos(ang), d * math.sin(ang)) for d in range(0, 101, 10)]
  ex, ey = 200 + 100 * math.cos(ang), 100 * math.sin(ang)
  sgn = 1 if branch_side < 0 else -1
  cx, cy = ex + 35 * math.sin(ang) * sgn * -1, ey - 35 * math.cos(ang) * sgn
  a0 = math.atan2(ey - cy, ex - cx)
  slip += _arc(cx, cy, 35, a0, a0 - sgn * math.pi / 2)[1:]
  return main, _road(2, slip, oneway=True, road_class="motorway")


def test_without_blinker_the_exit_is_not_followed():
  main, slip = _exit_layout()
  assert curve_ahead(_pt(50), HEADING_EAST, main, [main, slip]) is None


def test_right_blinker_follows_the_right_exit():
  main, slip = _exit_layout()
  hit = curve_ahead(_pt(50), HEADING_EAST, main, [main, slip], side="right")
  assert hit is not None and hit[0] > 100 and hit[1] < 60


def test_lane_change_without_fork_changes_nothing():
  main = _road(1, _straight(0, 800), oneway=True, road_class="motorway")
  assert curve_ahead(_pt(50), HEADING_EAST, main, [main], side="right") is None


def test_left_blinker_ignores_a_right_exit():
  main, slip = _exit_layout()
  assert curve_ahead(_pt(50), HEADING_EAST, main, [main, slip], side="left") is None


def test_perpendicular_side_street_is_not_an_exit():
  main = _road(1, _straight(0, 800), road_class="secondary")
  side = _road(2, [_pt(200, -i * 10.0) for i in range(30)], road_class="residential")
  assert curve_ahead(_pt(50), HEADING_EAST, main, [main, side], side="right") is None


def test_blinker_side_needs_fresh_single_signal():
  cs = SimpleNamespace(leftBlinker=False, rightBlinker=True)
  assert blinker_side(cs, 10.0, 10.2) == "right"
  assert blinker_side(cs, 10.0, 11.0) is None                      # stale
  assert blinker_side(SimpleNamespace(leftBlinker=True, rightBlinker=True), 10.0, 10.1) is None  # hazards
  assert blinker_side(cs, 0.0, 10.0) is None                       # never received


def _with_exit_lane(road, right=1):
  from dataclasses import replace
  return replace(road, exit_lanes_right=right)


def test_outermost_exit_lane_follows_without_blinker():
  main, slip = _exit_layout()
  main = _with_exit_lane(main)
  hit = curve_ahead(_pt(50), HEADING_EAST, main, [main, slip], side=exit_side(main, None, frozenset({"right"})))
  assert hit is not None and hit[1] < 60


def test_outermost_lane_without_exit_lane_tag_is_ignored():
  main, _slip = _exit_layout()
  assert exit_side(main, None, frozenset({"right"})) is None


def test_blinker_wins_over_lane():
  main = _with_exit_lane(_exit_layout()[0])
  assert exit_side(main, "left", frozenset({"right"})) == "left"


def test_edge_lanes_from_model():
  E = lambda y: SimpleNamespace(y=[y])  # noqa: E731
  md = SimpleNamespace(laneLineProbs=[0.7, 0.98, 0.99, 0.02], roadEdges=[E(-9.0), E(4.5)], roadEdgeStds=[2.5, 0.5])
  assert edge_lanes(md, 10.0, 10.1) == frozenset({"right"})
  md.laneLineProbs = [0.7, 0.98, 0.99, 0.9]   # a lane line further right -> not the outer lane
  assert edge_lanes(md, 10.0, 10.1) == frozenset()
  md.laneLineProbs = [0.7, 0.98, 0.99, 0.02]
  assert edge_lanes(md, 10.0, 11.0) == frozenset()   # stale model
