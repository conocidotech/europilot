"""Roundabout look-ahead across connected ways (test drive 0000037b: the roundabout
hung off the next way and was only seen at 13-31 m; now ~200 m)."""
from europilot.osm.match import LOOKAHEAD_M, match
from europilot.osm.types import Road, Roundabout

LAT0, LON0 = 52.03, 4.30
DLON_PER_M = 1 / (111320 * 0.6157)   # east, at 52 deg


def _pt(east_m, north_m=0.0):
    return (round(LAT0 + north_m / 111320, 7), round(LON0 + east_m * DLON_PER_M, 7))


def _road(rid, pts, rbs=(), oneway=False):
    return Road(id=rid, road_class="residential", maxspeed=50, oneway=oneway, lanes=None, name=f"r{rid}",
                points=pts, in_residential=True, calming_per_km=0.0, crossing_per_km=0.0,
                cycleway_left="unknown", cycleway_right="unknown", cyclestreet=False,
                residential_score=0.5, comfort_speed=None, roundabouts=tuple(rbs))


def _rb(east_m, north_m=0.0):
    la, lo = _pt(east_m, north_m)
    return Roundabout(lat=la, lon=lo, kind="roundabout", radius_m=15)


def _chain(rb_at=250, second_oneway=False, second_reversed=False):
    a = _road(1, [_pt(0), _pt(100)])
    b_pts = [_pt(100), _pt(200)]
    b = _road(2, b_pts[::-1] if second_reversed else b_pts, oneway=second_oneway)
    c = _road(3, [_pt(200), _pt(400)], rbs=[_rb(rb_at)])
    return [a, b, c]


def test_sees_roundabout_two_ways_ahead():
    adv = match(_pt(20), 90.0, _chain())
    assert adv.valid and adv.roundabout_distance_m is not None
    assert abs(adv.roundabout_distance_m - 230) < 3


def test_follows_a_way_drawn_the_other_way_round():
    adv = match(_pt(20), 90.0, _chain(second_reversed=True))
    assert adv.roundabout_distance_m is not None and abs(adv.roundabout_distance_m - 230) < 3


def test_does_not_drive_against_a_oneway():
    adv = match(_pt(20), 90.0, _chain(second_oneway=True, second_reversed=True))
    assert adv.roundabout_distance_m is None


def test_beyond_lookahead_is_none():
    adv = match(_pt(20), 90.0, _chain(rb_at=200 + LOOKAHEAD_M))
    assert adv.roundabout_distance_m is None


def test_not_behind_us():
    adv = match(_pt(80), 270.0, _chain())   # driving west, roundabout is east
    assert adv.roundabout_distance_m is None


def test_sharp_turn_is_not_a_continuation():
    a = _road(1, [_pt(0), _pt(100)])
    side = _road(2, [_pt(100), _pt(100, 150)], rbs=[_rb(100, 120)])   # 90 deg left
    assert match(_pt(20), 90.0, [a, side]).roundabout_distance_m is None
