"""Attach speed bumps (verkeersdrempels) to the roads they sit on.

Server-side and road-attached like cameras and roundabouts: OSM maps a vertical
traffic_calming as a node ON the carriageway, so a bump belongs to every
drivable way that passes through that node -- the device then only eases for a
bump on the road it is actually driving.

Only VERTICAL calming counts (the ones you feel): hump, bump, table, cushion and
the generic yes/dip. Chicanes, chokers, islands, painted or rumble strips are
horizontal or cosmetic -- no reason to slow to bump speed for them.
Advisory data only: the device picks a comfortable speed per kind.
"""

from gateway.osm.roundabouts import _node_to_drivable_ways

# OSM traffic_calming value -> wire kind. Anything else is ignored.
_KINDS = {
    "hump": "hump",          # verkeersdrempel (long, rounded)
    "bump": "bump",          # short, sharp bump
    "table": "table",        # plateau / verhoogd kruisingsvlak
    "cushion": "cushion",    # split bump a wide car straddles
    "yes": "other",
    "dip": "other",
}


def bump_kind(tags: dict) -> str | None:
    """The wire kind for a node's traffic_calming value, or None if not vertical."""
    v = (tags.get("traffic_calming") or "").split(";")[0].strip()
    return _KINDS.get(v)


def bumps_by_way(data) -> dict[int, list[dict]]:
    """way_id -> the bumps on that way, in no particular order."""
    node_to_ways = _node_to_drivable_ways(data)
    out: dict[int, list[dict]] = {}
    for nid, tags in data.node_tags.items():
        kind = bump_kind(tags)
        if kind is None or nid not in data.nodes:
            continue
        lat, lon = data.nodes[nid]
        for way in node_to_ways.get(nid, ()):
            out.setdefault(way.id, []).append({"lat": lat, "lon": lon, "kind": kind})
    return out
