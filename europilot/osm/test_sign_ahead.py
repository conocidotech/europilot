"""Stop / give-way heads-up on the device (EUROPILOT-70)."""
from europilot.osm.match import SIGN_LOOKAHEAD_M, match
from europilot.osm.types import Road, Sign

LAT0, LON0 = 52.03, 4.30
DLON_PER_M = 1 / (111320 * 0.6157)


def _pt(east_m, north_m=0.0):
    return (round(LAT0 + north_m / 111320, 7), round(LON0 + east_m * DLON_PER_M, 7))


def _road(rid, pts, signs=()):
    return Road(id=rid, road_class="residential", maxspeed=30, oneway=False, lanes=None, name=f"r{rid}",
                points=pts, in_residential=True, calming_per_km=0.0, crossing_per_km=0.0,
                cycleway_left="unknown", cycleway_right="unknown", cyclestreet=False,
                residential_score=0.5, comfort_speed=None, signs=tuple(signs))


def _sign(east_m, kind="stop", direction="both", north_m=0.0):
    la, lo = _pt(east_m, north_m)
    return Sign(lat=la, lon=lo, kind=kind, direction=direction)


EAST, WEST = 90.0, 270.0


def test_sign_ahead_with_distance_and_kind():
    adv = match(_pt(10), EAST, [_road(1, [_pt(0), _pt(200)], [_sign(60, "giveWay")])])
    assert adv.sign_kind == "giveWay" and abs(adv.sign_distance_m - 50) < 2


def test_sign_behind_is_ignored():
    adv = match(_pt(100), EAST, [_road(1, [_pt(0), _pt(200)], [_sign(60)])])
    assert adv.sign_distance_m is None and adv.sign_kind == ""


def test_nearest_ahead_wins():
    adv = match(_pt(10), EAST, [_road(1, [_pt(0), _pt(200)], [_sign(150, "stop"), _sign(80, "giveWay")])])
    assert adv.sign_kind == "giveWay"


def test_direction_forward_only_shows_when_travelling_forward():
    road = _road(1, [_pt(0), _pt(200)], [_sign(100, direction="forward")])
    assert match(_pt(10), EAST, [road]).sign_kind == "stop"          # along the node order
    assert match(_pt(190), WEST, [road]).sign_kind == ""             # opposite carriageway


def test_direction_backward_only_shows_when_travelling_backward():
    road = _road(1, [_pt(0), _pt(200)], [_sign(100, direction="backward")])
    assert match(_pt(10), EAST, [road]).sign_kind == ""
    assert match(_pt(190), WEST, [road]).sign_kind == "stop"


def test_continues_straight_on_into_the_next_way():
    a = _road(1, [_pt(0), _pt(100)])
    b = _road(2, [_pt(100), _pt(250)], [_sign(150)])
    adv = match(_pt(20), EAST, [a, b])
    assert adv.sign_kind == "stop" and abs(adv.sign_distance_m - 130) < 3


def test_beyond_lookahead_is_not_announced():
    far = SIGN_LOOKAHEAD_M + 50
    adv = match(_pt(0), EAST, [_road(1, [_pt(-10), _pt(far + 50)], [_sign(far)])])
    assert adv.sign_kind == ""


def test_offset_node_is_not_ours():
    adv = match(_pt(10), EAST, [_road(1, [_pt(0), _pt(200)], [_sign(60, north_m=30)])])
    assert adv.sign_kind == ""
