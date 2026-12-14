"""Attach stop / give-way signs to the road they govern (EUROPILOT-70).

A highway=stop / highway=give_way node is road-attached like a bump, with two
rules the bump does not need, because a sign governs ONE approach, not the
whole carriageway:

- Junction nodes are skipped. OSM allows the sign on the junction node itself,
  but that node is shared with the PRIORITY road, so attaching it there would
  tell the driver on the main road to give way. We only keep a sign that sits on
  exactly one drivable way (the recommended "just before the junction" mapping).
  A missed heads-up is the safe failure; a false one is not.
- direction=forward/backward is kept (relative to the way's node order), so the
  device can drop a sign that faces the opposite carriageway.

Advisory HEADS-UP only: the device never eases for a sign.
"""

from gateway.osm.roundabouts import _node_to_drivable_ways

# OSM highway value -> wire kind.
_SIGN_KINDS = {"stop": "stop", "give_way": "giveWay"}
# OSM direction value -> wire direction (anything else: applies both ways).
_DIRECTIONS = {"forward": "forward", "backward": "backward"}


def signs_by_way(data) -> dict[int, list[dict]]:
    """way_id -> the stop/give-way signs on that way (at their nodes)."""
    node_to_ways = _node_to_drivable_ways(data)
    out: dict[int, list[dict]] = {}
    for nid, tags in data.node_tags.items():
        kind = _SIGN_KINDS.get(tags.get("highway"))
        if kind is None or nid not in data.nodes:
            continue
        ways = node_to_ways.get(nid, ())
        if len(ways) != 1:
            continue   # on no drivable road, or on a junction node: ambiguous
        lat, lon = data.nodes[nid]
        direction = _DIRECTIONS.get((tags.get("direction") or "").strip().lower(), "both")
        out.setdefault(ways[0].id, []).append({"lat": lat, "lon": lon, "kind": kind, "direction": direction})
    return out
