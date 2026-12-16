"""Speed bumps (verkeersdrempels): extraction, road attachment and the wire."""

import pytest

from gateway.osm import wire
from gateway.osm.bumps import bump_kind, bumps_by_way
from gateway.osm.osm_source import OsmData, Way

ROAD, PARALLEL, CYCLE = 100, 200, 300


def _data() -> OsmData:
    d = OsmData()
    d.nodes = {1: (52.0, 5.0), 2: (52.0, 5.001), 3: (52.0, 5.002),
               11: (52.0001, 5.0), 12: (52.0001, 5.002),
               21: (52.0002, 5.0), 22: (52.0002, 5.001), 23: (52.0002, 5.002)}
    d.node_tags = {2: {"traffic_calming": "hump"}, 22: {"traffic_calming": "table"},
                   3: {"traffic_calming": "chicane"}}
    d.ways = [Way(ROAD, {"highway": "residential"}, [1, 2, 3]),
              Way(PARALLEL, {"highway": "residential"}, [11, 12]),
              Way(CYCLE, {"highway": "cycleway"}, [21, 22, 23])]
    return d


def test_vertical_kinds_only():
    assert bump_kind({"traffic_calming": "hump"}) == "hump"
    assert bump_kind({"traffic_calming": "cushion"}) == "cushion"
    assert bump_kind({"traffic_calming": "yes"}) == "other"
    for horizontal in ("chicane", "choker", "island", "painted_island", "rumble_strip"):
        assert bump_kind({"traffic_calming": horizontal}) is None


def test_attached_to_the_road_it_sits_on():
    b = bumps_by_way(_data())
    assert [x["kind"] for x in b[ROAD]] == ["hump"]          # the chicane is not a bump
    assert PARALLEL not in b                                  # nearby is not ON
    assert CYCLE not in b                                     # never a cycleway's bump


def test_wire_only_when_present_and_hash_stable():
    rec = {"id": 1, "coords": [(52.0, 5.0), (52.0, 5.01)]}
    assert "bumps" not in wire.normalize_road(dict(rec, bumps=[]))
    a = wire.tile_content_hash(wire.normalize_tile(200, 20, [rec]))
    b = wire.tile_content_hash(wire.normalize_tile(200, 20, [dict(rec, bumps=[])]))
    assert a == b


def test_capnp_round_trip_preserves_bumps():
    pytest.importorskip("capnp")
    rec = {"id": 1, "coords": [(52.0, 5.0), (52.0, 5.01)],
           "bumps": [{"lat": 52.0, "lon": 5.005, "kind": "hump"}, {"lat": 52.0, "lon": 5.008, "kind": "table"}]}
    road = wire.from_capnp_bytes(wire.serialize_tile(200, 20, [rec]))["roads"][0]
    assert sorted(b["kind"] for b in road["bumps"]) == ["hump", "table"]
