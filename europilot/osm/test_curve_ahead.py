"""MTSC: bends derived on the device from road geometry (EUROPILOT-63)."""

import math

from europilot.cruise import curve_speed_kph, curve_target_kph
from europilot.osm.match import curve_ahead
from europilot.osm.types import Road

LAT0, LON0 = 52.0, 4.3
M_LAT = 111_195.0
M_LON = M_LAT * math.cos(math.radians(LAT0))


def _pt(east_m, north_m=0.0):
  return (LAT0 + north_m / M_LAT, LON0 + east_m / M_LON)


def _road(rid, pts, oneway=False, road_class="primary"):
  return Road(id=rid, road_class=road_class, maxspeed=80, oneway=oneway, lanes=None, name=f"r{rid}",
              points=pts, in_residential=False, calming_per_km=0.0, crossing_per_km=0.0,
              cycleway_left="unknown", cycleway_right="unknown", cyclestreet=False,
              residential_score=0.0, comfort_speed=None)


def _straight(x0, x1, step=10.0, jitter=0.0):
  n = int((x1 - x0) / step)
  return [_pt(x0 + i * step, jitter if i % 2 else 0.0) for i in range(n + 1)]


def _arc(cx, cy, r, a0, a1, n=24):
  return [_pt(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n))
          for i in range(n + 1)]


HEADING_EAST = 90.0


def test_straight_road_with_node_jitter_is_no_bend():
  # ~1 m of node jitter on a straight motorway once read as a "133 m bend".
  road = _road(1, _straight(0, 500, jitter=1.0), road_class="motorway")
  assert curve_ahead(_pt(5, 6), HEADING_EAST, road, [road]) is None


def test_gps_offset_from_centreline_is_no_bend():
  road = _road(1, _straight(0, 500))
  assert curve_ahead(_pt(5, 8.5), HEADING_EAST, road, [road]) is None


def test_bend_on_the_next_way_is_seen_with_radius_and_distance():
  straight = _straight(0, 150)
  # a left-hand 90 deg bend of radius 40 m starting at x=150, on a separate way
  arc = _arc(150, 40, 40, -math.pi / 2, 0)
  a, b = _road(1, straight), _road(2, arc)
  hit = curve_ahead(_pt(10), HEADING_EAST, a, [a, b])
  assert hit is not None
  dist, radius = hit
  assert 100 <= dist <= 145        # starts before the bend, never after it
  assert 30 <= radius <= 50


def test_binding_bend_is_the_tighter_one_further_on():
  # gentle bend (R~250) right ahead, a hairpin (R~25) 150 m later: the hairpin binds
  gentle = _arc(0, 250, 250, -math.pi / 2, -math.pi / 2 + 0.3)
  end = gentle[-1]
  ex = (end[1] - LON0) * M_LON
  ey = (end[0] - LAT0) * M_LAT
  hd = -math.pi / 2 + 0.3
  pts = gentle + [_pt(ex + math.cos(hd) * d, ey + math.sin(hd) * d) for d in range(10, 160, 10)]
  last = pts[-1]
  lx, ly = (last[1] - LON0) * M_LON, (last[0] - LAT0) * M_LAT
  cx, cy = lx - 25 * math.sin(hd), ly + 25 * math.cos(hd)
  pts += _arc(cx, cy, 25, hd - math.pi / 2, hd + math.pi / 2)[1:]
  road = _road(1, pts)
  hit = curve_ahead(_pt(1, -0.0), HEADING_EAST, road, [road])
  assert hit is not None and hit[1] < 60


def test_no_heading_is_no_bend():
  road = _road(1, _arc(0, 40, 40, -math.pi / 2, 0))
  assert curve_ahead(_pt(0), None, road, [road]) is None


def test_curve_speed_and_floor():
  assert curve_speed_kph(0) == 0
  assert curve_speed_kph(20) == 30          # floored to the planner's minimum
  assert 70 <= curve_speed_kph(280) <= 80   # the A4 exit of route 0000037b


def test_target_only_when_needed_and_close_enough():
  assert curve_target_kph(curve_distance_m=50, curve_radius_m=35, v_ego_kph=45) == 30
  assert curve_target_kph(curve_distance_m=50, curve_radius_m=35, v_ego_kph=30) is None
  assert curve_target_kph(curve_distance_m=700, curve_radius_m=35, v_ego_kph=50) is None
  assert curve_target_kph(curve_distance_m=None, curve_radius_m=35, v_ego_kph=50) is None


def test_minor_road_at_motorway_speed_is_a_mismatch():
  assert curve_target_kph(curve_distance_m=50, curve_radius_m=23, v_ego_kph=93,
                          road_class="unclassified") is None
  assert curve_target_kph(curve_distance_m=50, curve_radius_m=23, v_ego_kph=93,
                          road_class="motorway") == 30
