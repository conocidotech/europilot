"""turn:lanes -> exit-only edge lanes (EUROPILOT-63)."""

from gateway.osm.tags import exit_lanes
from gateway.osm.wire import from_capnp_bytes, normalize_road, serialize_tile


def test_a4_exit_way_327152192():
  t = {"highway": "motorway", "oneway": "yes", "lanes": "5",
       "turn:lanes": "none|none|none|slight_right|slight_right"}
  assert exit_lanes(t) == (2, 0)


def test_shared_lane_does_not_count():
  t = {"highway": "motorway", "oneway": "yes", "turn:lanes": "none|none|through;slight_right"}
  assert exit_lanes(t) == (0, 0)


def test_left_exit_and_two_way_and_all_turning():
  assert exit_lanes({"highway": "trunk", "oneway": "yes", "turn:lanes": "slight_left|none|none"}) == (0, 1)
  assert exit_lanes({"highway": "primary", "turn:lanes": "none|slight_right"}) == (0, 0)
  assert exit_lanes({"highway": "motorway_link", "oneway": "yes", "turn:lanes": "slight_right|slight_right"}) == (0, 0)


def test_absent_keeps_hash_and_roundtrips():
  base = {"id": 1, "coords": [(52.0, 4.3), (52.001, 4.3)], "roadClass": "motorway", "oneway": True}
  assert "exitLanesRight" not in normalize_road(base)
  rec = dict(base, exitLanesRight=2)
  tile = from_capnp_bytes(serialize_tile(0, 0, [rec]))
  assert tile["roads"][0]["exitLanesRight"] == 2
