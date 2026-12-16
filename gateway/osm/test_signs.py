"""Stop / give-way signs (EUROPILOT-70): extraction, road attachment and the wire."""

import pytest

from gateway.osm import wire
from gateway.osm.osm_source import OsmData, Way
from gateway.osm.signs import signs_by_way

MINOR, MAIN_W, MAIN_E, CYCLE, ONEDIR = 100, 200, 201, 300, 400


def _data() -> OsmData:
    # MINOR runs north into a T-junction (node 5) on the main road MAIN_W + MAIN_E.
    d = OsmData()
    d.nodes = {1: (51.999, 5.001), 2: (51.9998, 5.001),           # minor road, sign at 2 (before the junction)
               4: (52.0, 5.0), 5: (52.0, 5.001), 6: (52.0, 5.002),  # main road, junction at 5
               7: (52.01, 5.0), 8: (52.01, 5.001),                  # cycleway
               9: (52.02, 5.0), 10: (52.02, 5.001), 11: (52.02, 5.002)}
    d.node_tags = {2: {"highway": "stop"},
                   5: {"highway": "give_way"},                      # ON the junction node
                   8: {"highway": "stop"},                          # on a cycleway only
                   10: {"highway": "give_way", "direction": "backward"}}
    d.ways = [Way(MINOR, {"highway": "residential"}, [1, 2, 5]),
              Way(MAIN_W, {"highway": "secondary"}, [4, 5]),
              Way(MAIN_E, {"highway": "secondary"}, [5, 6]),
              Way(CYCLE, {"highway": "cycleway"}, [7, 8]),
              Way(ONEDIR, {"highway": "residential"}, [9, 10, 11])]
    return d


def test_sign_before_the_junction_attaches_to_its_road():
    sg = signs_by_way(_data())
    assert [(s["kind"], s["direction"]) for s in sg[MINOR]] == [("stop", "both")]


def test_junction_node_sign_never_lands_on_the_priority_road():
    sg = signs_by_way(_data())
    # node 5 is shared by MINOR, MAIN_W and MAIN_E: telling the main road to give
    # way would be a false heads-up, so the ambiguous sign is dropped entirely.
    assert MAIN_W not in sg and MAIN_E not in sg
    assert all(s["kind"] == "stop" for s in sg[MINOR])


def test_never_on_a_cycleway():
    assert CYCLE not in signs_by_way(_data())


def test_direction_tag_is_kept_and_kind_mapped():
    assert signs_by_way(_data())[ONEDIR] == [{"lat": 52.02, "lon": 5.001, "kind": "giveWay",
                                              "direction": "backward"}]


def test_wire_only_when_present_and_hash_stable():
    rec = {"id": 1, "coords": [(52.0, 5.0), (52.0, 5.01)]}
    assert "signs" not in wire.normalize_road(dict(rec, signs=[]))
    a = wire.tile_content_hash(wire.normalize_tile(200, 20, [rec]))
    b = wire.tile_content_hash(wire.normalize_tile(200, 20, [dict(rec, signs=[])]))
    assert a == b


def test_capnp_round_trip_preserves_signs():
    pytest.importorskip("capnp")
    rec = {"id": 1, "coords": [(52.0, 5.0), (52.0, 5.01)],
           "signs": [{"lat": 52.0, "lon": 5.005, "kind": "stop", "direction": "both"},
                     {"lat": 52.0, "lon": 5.008, "kind": "giveWay", "direction": "forward"}]}
    road = wire.from_capnp_bytes(wire.serialize_tile(200, 20, [rec]))["roads"][0]
    assert sorted((s["kind"], s["direction"]) for s in road["signs"]) == [("giveWay", "forward"), ("stop", "both")]
