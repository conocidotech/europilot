"""Speed bump look-ahead on the device (route 0000037c: humps taken at 25-30 km/h)."""
from europilot.osm.match import BUMP_LOOKAHEAD_M, match
from europilot.osm.types import Bump, Road

LAT0, LON0 = 52.03, 4.30
DLON_PER_M = 1 / (111320 * 0.6157)


def _pt(east_m, north_m=0.0):
    return (round(LAT0 + north_m / 111320, 7), round(LON0 + east_m * DLON_PER_M, 7))


def _road(rid, pts, bumps=(), oneway=False):
    return Road(id=rid, road_class="residential", maxspeed=30, oneway=oneway, lanes=None, name=f"r{rid}",
                points=pts, in_residential=True, calming_per_km=0.0, crossing_per_km=0.0,
                cycleway_left="unknown", cycleway_right="unknown", cyclestreet=False,
                residential_score=0.5, comfort_speed=None, bumps=tuple(bumps))


def _bump(east_m, north_m=0.0, kind="hump"):
    la, lo = _pt(east_m, north_m)
    return Bump(lat=la, lon=lo, kind=kind)


def test_bump_ahead_on_this_road():
    adv = match(_pt(10), 90.0, [_road(1, [_pt(0), _pt(200)], [_bump(60)])])
    assert adv.bump_kind == "hump" and abs(adv.bump_distance_m - 50) < 2


def test_bump_behind_is_ignored():
    adv = match(_pt(100), 90.0, [_road(1, [_pt(0), _pt(200)], [_bump(60)])])
    assert adv.bump_distance_m is None


def test_driving_the_other_way():
    adv = match(_pt(100), 270.0, [_road(1, [_pt(0), _pt(200)], [_bump(60)])])
    assert abs(adv.bump_distance_m - 40) < 2


def test_bump_on_the_next_way():
    roads = [_road(1, [_pt(0), _pt(100)]), _road(2, [_pt(100), _pt(250)], [_bump(130, kind="table")])]
    adv = match(_pt(20), 90.0, roads)
    assert adv.bump_kind == "table" and abs(adv.bump_distance_m - 110) < 3


def test_bump_on_the_junction_node_counts():
    roads = [_road(1, [_pt(0), _pt(100)]), _road(2, [_pt(100), _pt(250)], [_bump(100)])]
    assert abs(match(_pt(20), 90.0, roads).bump_distance_m - 80) < 3


def test_bump_on_a_side_street_is_not_ours():
    roads = [_road(1, [_pt(0), _pt(100)]), _road(2, [_pt(100), _pt(200)]),
             _road(3, [_pt(100), _pt(100, 150)], [_bump(100, 60)])]
    assert match(_pt(20), 90.0, roads).bump_distance_m is None


def test_too_far_is_none():
    far = BUMP_LOOKAHEAD_M + 50
    adv = match(_pt(0), 90.0, [_road(1, [_pt(-10), _pt(far + 50)], [_bump(far)])])
    assert adv.bump_distance_m is None


def test_no_heading_no_bump():
    assert match(_pt(10), None, [_road(1, [_pt(0), _pt(200)], [_bump(60)])]).bump_distance_m is None
