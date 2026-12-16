"""Match a vehicle pose to the OSM road it's driving on.

Pure geometry, no network, hot path. Given the roads from the current tile and a
pose, pick the nearest road whose direction agrees with the heading (undirected:
a two-way road's mapped geometry runs either way), and return its advisory
attributes. Cross-streets are filtered by the heading test; a pose too far from
any road yields Advisory.none() and the caller falls back to its other sources.

This mirrors the NDW matcher's split: the gateway hands over a region, the device
matches locally because lateral distance and which road you're on depend on a
pose that updates far faster than the gateway refreshes.
"""

import math

from europilot.cruise import COMFORT_DECEL_MS2, START_MARGIN_M, curve_speed_kph
from europilot.osm.types import Advisory, Road
from gateway.osm.geo import bearing, point_to_polyline_m, point_to_segment_m
import itertools

MAX_LATERAL_M = 20.0          # must be this close to count as "on" the road
MAX_BEARING_DELTA_DEG = 45.0  # heading vs road direction, undirected
CAMERA_MAX_OFFSET_M = 30.0    # a camera must project this close to the road to count
ROUNDABOUT_MAX_OFFSET_M = 20.0  # an entry node sits on the road, so keep this tight
BUMP_MAX_OFFSET_M = 8.0         # a bump node is ON the carriageway: a parallel street's is not ours
BUMP_LOOKAHEAD_M = 200.0        # enough to shed 50 -> 15 km/h comfortably, not a whole street
SIGN_MAX_OFFSET_M = 8.0         # a sign node is ON the road, like a bump
SIGN_LOOKAHEAD_M = 200.0        # a heads-up further away than this is noise
# Roundabout look-ahead across connected ways. A city way usually ends at the next
# junction, and the roundabout hangs off the NEXT way -- looking only along the
# current way found it at 13-31 m on the road (too late to ease). Follow the way
# that continues straightest from our end, up to this far.
LOOKAHEAD_M = 300.0
LOOKAHEAD_MAX_HOPS = 8
LOOKAHEAD_MAX_TURN_DEG = 60.0   # a continuation, not a turn onto a side street
EARTH_R = 6_371_000.0
# Map Turn Speed Control (MTSC). The bend radius is derived ON THE DEVICE from the
# road geometry already in the tile (no gateway field needed): the path ahead is
# resampled every CURVE_STEP_M and the radius taken as arc / heading change over a
# CURVE_WINDOW_M window. A 3-point circumradius over a short chord turned ~1 m of
# node jitter on a motorway into a "133 m bend"; heading change over 40 m doesn't.
CURVE_LOOKAHEAD_M = 600.0   # far enough to shed motorway speed before an exit bend
CURVE_STEP_M = 5.0
CURVE_WINDOW_M = 40.0
CURVE_THRESHOLD_M = 400.0
# Turn signal follows the exit. With the blinker on, the path ahead takes the
# first way that BRANCHES OFF on that side (a slip road leaves a motorway at a
# shallow angle) instead of going straight on -- route 0000037c: the A4 exit and
# the loop were only seen once the car was already on them. A lane change with no
# branch on that side within BRANCH_MAX_M changes nothing, and a perpendicular
# side street (> BRANCH_MAX_TURN_DEG) is never taken for a lane change.
BRANCH_MAX_M = 500.0
BRANCH_MIN_TURN_DEG = 3.0
BRANCH_MAX_TURN_DEG = 60.0     # gentler than this never needs easing at NL speeds


def _undirected_delta(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _to_xy(ref: tuple[float, float], p: tuple[float, float]) -> tuple[float, float]:
    """Local east/north meters of p relative to ref (fine over a tile)."""
    lat0 = math.radians(ref[0])
    return (math.radians(p[1] - ref[1]) * math.cos(lat0) * EARTH_R,
            math.radians(p[0] - ref[0]) * EARTH_R)


def _project(pts_xy: list, cum: list, q: tuple[float, float]) -> tuple[float, float]:
    """(arc-length position of q's foot along the polyline, perpendicular distance)."""
    best_s, best_d = 0.0, float("inf")
    for i in range(len(pts_xy) - 1):
        ax, ay = pts_xy[i]
        bx, by = pts_xy[i + 1]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        if seg2 == 0:
            continue
        t = max(0.0, min(1.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / seg2))
        fx, fy = ax + t * dx, ay + t * dy
        d = math.hypot(q[0] - fx, q[1] - fy)
        if d < best_d:
            best_d, best_s = d, cum[i] + t * math.sqrt(seg2)
    return best_s, best_d


def _travels_forward(road: Road, pose: tuple[float, float], heading: float) -> bool | None:
    """Whether the ego travels in the polyline's drawn direction (increasing arc length)."""
    seg = _nearest_segment_bearing(road, pose)   # forward bearing of the nearest segment
    if seg is None:
        return None
    delta = abs((heading - seg + 180.0) % 360.0 - 180.0)   # 0..180, directed
    return delta <= 90.0


def next_camera_ahead(pose: tuple[float, float], heading: float | None,
                      road: Road) -> tuple[float, int | None, str] | None:
    """(distance_m, enforced_limit, kind) of the nearest camera ahead on this road.

    Ahead means in the ego's travel direction along the matched road. Needs a
    heading -- without one we can't tell ahead from behind, so we return None
    (fail-safe: better a missed camera than easing off for one behind us).
    """
    if heading is None or not road.cameras or len(road.points) < 2:
        return None
    ref = road.points[0]
    pts = [_to_xy(ref, p) for p in road.points]
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))

    forward = _travels_forward(road, pose, heading)
    if forward is None:
        return None
    s_pose, _ = _project(pts, cum, _to_xy(ref, pose))

    best: tuple[float, int | None, str] | None = None
    for cam in road.cameras:
        s_cam, off = _project(pts, cum, _to_xy(ref, (cam.lat, cam.lon)))
        if off > CAMERA_MAX_OFFSET_M:
            continue
        ahead = (s_cam - s_pose) if forward else (s_pose - s_cam)
        if ahead <= 0:
            continue
        if best is None or ahead < best[0]:
            best = (round(ahead, 1), cam.maxspeed, cam.kind)
    return best


def next_roundabout_ahead(pose: tuple[float, float], heading: float | None,
                          road: Road) -> tuple[float, str, int] | None:
    """(distance_m, kind, radius_m) of the nearest roundabout ahead on this road.

    Same shape and fail-safe as next_camera_ahead: needs a heading to tell ahead
    from behind, and the entry node must project onto the road. Returns None when
    there is nothing ahead -- better a missed ease-off than one for a roundabout
    already behind us.
    """
    if heading is None or not road.roundabouts or len(road.points) < 2:
        return None
    ref = road.points[0]
    pts = [_to_xy(ref, p) for p in road.points]
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))

    forward = _travels_forward(road, pose, heading)
    if forward is None:
        return None
    s_pose, _ = _project(pts, cum, _to_xy(ref, pose))

    best: tuple[float, str, int] | None = None
    for rb in road.roundabouts:
        s_rb, off = _project(pts, cum, _to_xy(ref, (rb.lat, rb.lon)))
        if off > ROUNDABOUT_MAX_OFFSET_M:
            continue
        ahead = (s_rb - s_pose) if forward else (s_pose - s_rb)
        if ahead <= 0:
            continue
        if best is None or ahead < best[0]:
            best = (round(ahead, 1), rb.kind, rb.radius_m)
    return best


def _node_key(p: tuple[float, float]) -> tuple[int, int]:
    # Connected ways share the node exactly (same quantized wire coords); ~0.1 m grid.
    return (round(p[0] * 1e6), round(p[1] * 1e6))


_INDEX_CACHE: dict[int, tuple[list, dict]] = {}


def _endpoint_index(roads: list[Road]) -> dict:
    """node -> [(road, at_start)] for every way end; cached per tile road list."""
    hit = _INDEX_CACHE.get(id(roads))
    if hit is not None and hit[0] is roads:
        return hit[1]
    idx: dict = {}
    for r in roads:
        if len(r.points) >= 2:
            idx.setdefault(_node_key(r.points[0]), []).append((r, True))
            idx.setdefault(_node_key(r.points[-1]), []).append((r, False))
    if len(_INDEX_CACHE) > 8:
        _INDEX_CACHE.clear()
    _INDEX_CACHE[id(roads)] = (roads, idx)
    return idx


_NODE_CACHE: dict[int, tuple[list, dict]] = {}


def _node_index(roads: list[Road]) -> dict:
    """node -> [(road, i)] for EVERY node: an exit can leave a way mid-way."""
    hit = _NODE_CACHE.get(id(roads))
    if hit is not None and hit[0] is roads:
        return hit[1]
    idx: dict = {}
    for r in roads:
        for i, p in enumerate(r.points):
            idx.setdefault(_node_key(p), []).append((r, i))
    if len(_NODE_CACHE) > 8:
        _NODE_CACHE.clear()
    _NODE_CACHE[id(roads)] = (roads, idx)
    return idx


def _branch(node, in_bearing: float, side: str, exclude: set, roads: list[Road]):
    """Point sequence of the way leaving `node` toward `side`, or None.

    Signed turn vs. the incoming direction: right = clockwise (+). Only a shallow
    fork (BRANCH_MIN..MAX_TURN_DEG) on the blinker side counts; oneways respected.
    """
    best = None
    for r, i in _node_index(roads).get(_node_key(node), ()):
        if r.id in exclude:
            continue
        seqs = []
        if i < len(r.points) - 1:
            seqs.append(r.points[i:])
        if i > 0 and not r.oneway:
            seqs.append(r.points[i::-1])
        for seq in seqs:
            turn = (bearing(seq[0], seq[1]) - in_bearing + 180.0) % 360.0 - 180.0
            signed = turn if side == "right" else -turn
            if BRANCH_MIN_TURN_DEG <= signed <= BRANCH_MAX_TURN_DEG and (best is None or signed < best[0]):
                best = (signed, r, seq)
    return best


def _polyline(road: Road):
    ref = road.points[0]
    pts = [_to_xy(ref, p) for p in road.points]
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
    return ref, pts, cum


def roundabout_ahead(pose: tuple[float, float], heading: float | None, road: Road,
                     roads: list[Road] | None) -> tuple[float, str, int] | None:
    """Nearest roundabout ahead: on this way, else along the straightest continuation.

    Fail-safe like next_roundabout_ahead: no heading, no direction, a dead end, only
    sharp turns, or nothing within LOOKAHEAD_M -> None (a missed ease, never a wrong one).
    """
    here = next_roundabout_ahead(pose, heading, road)
    if here is not None or heading is None or not roads or len(road.points) < 2:
        return here
    forward = _travels_forward(road, pose, heading)
    if forward is None:
        return None
    ref, pts, cum = _polyline(road)
    s_pose, _ = _project(pts, cum, _to_xy(ref, pose))
    dist = (cum[-1] - s_pose) if forward else s_pose
    pts_ll = road.points if forward else road.points[::-1]
    end, exit_bearing = pts_ll[-1], bearing(pts_ll[-2], pts_ll[-1])
    idx = _endpoint_index(roads)
    seen = {road.id}

    for _ in range(LOOKAHEAD_MAX_HOPS):
        if dist > LOOKAHEAD_M:
            return None
        best = None
        for r, at_start in idx.get(_node_key(end), ()):
            if r.id in seen:
                continue
            if r.oneway and not at_start:
                continue   # would be driving against a oneway
            seq = r.points if at_start else r.points[::-1]
            turn = abs((bearing(seq[0], seq[1]) - exit_bearing + 180.0) % 360.0 - 180.0)
            if turn <= LOOKAHEAD_MAX_TURN_DEG and (best is None or turn < best[0]):
                best = (turn, r, at_start, seq)
        if best is None:
            return None
        _, r, at_start, seq = best
        seen.add(r.id)
        rref, rpts, rcum = _polyline(r)
        found = None
        for rb in r.roundabouts:
            s_rb, off = _project(rpts, rcum, _to_xy(rref, (rb.lat, rb.lon)))
            if off > ROUNDABOUT_MAX_OFFSET_M:
                continue
            along = s_rb if at_start else rcum[-1] - s_rb
            if found is None or along < found[0]:
                found = (along, rb.kind, rb.radius_m)
        if found is not None:
            total = dist + found[0]
            return (round(total, 1), found[1], found[2]) if total <= LOOKAHEAD_M else None
        dist += rcum[-1]
        end, exit_bearing = seq[-1], bearing(seq[-2], seq[-1])
    return None


def _node_ahead(pose: tuple[float, float], heading: float | None, road: Road,
                roads: list[Road] | None, nodes, max_offset_m: float,
                lookahead_m: float) -> tuple[float, str] | None:
    """(distance_m, kind) of the nearest road-attached node ahead: this way, then straight on.

    nodes(road, travelling_forward) yields (lat, lon, kind) for the nodes that
    count in that travel direction. Same walk and fail-safes as roundabout_ahead
    -- no heading, no direction, a dead end, only sharp turns or nothing within
    lookahead_m -> None.
    """
    if heading is None or len(road.points) < 2:
        return None
    forward = _travels_forward(road, pose, heading)
    if forward is None:
        return None
    ref, pts, cum = _polyline(road)
    s_pose, _ = _project(pts, cum, _to_xy(ref, pose))

    def on_way(r, rref, rpts, rcum, origin, fwd):
        best = None
        for lat, lon, kind in nodes(r, fwd):
            s_b, off = _project(rpts, rcum, _to_xy(rref, (lat, lon)))
            if off > max_offset_m:
                continue
            along = (s_b - origin) if fwd else (origin - s_b)
            if along <= 0:
                continue
            if best is None or along < best[0]:
                best = (along, kind)
        return best

    here = on_way(road, ref, pts, cum, s_pose, forward)
    if here is not None:
        return (round(here[0], 1), here[1]) if here[0] <= lookahead_m else None
    if not roads:
        return None
    dist = (cum[-1] - s_pose) if forward else s_pose
    pts_ll = road.points if forward else road.points[::-1]
    end, exit_bearing = pts_ll[-1], bearing(pts_ll[-2], pts_ll[-1])
    idx = _endpoint_index(roads)
    seen = {road.id}
    for _ in range(LOOKAHEAD_MAX_HOPS):
        if dist > lookahead_m:
            return None
        best = None
        for r, at_start in idx.get(_node_key(end), ()):
            if r.id in seen or (r.oneway and not at_start):
                continue
            seq = r.points if at_start else r.points[::-1]
            turn = abs((bearing(seq[0], seq[1]) - exit_bearing + 180.0) % 360.0 - 180.0)
            if turn <= LOOKAHEAD_MAX_TURN_DEG and (best is None or turn < best[0]):
                best = (turn, r, at_start, seq)
        if best is None:
            return None
        _, r, at_start, seq = best
        seen.add(r.id)
        rref, rpts, rcum = _polyline(r)
        # A node exactly on the junction counts (along >= 0 from the way start).
        found = on_way(r, rref, rpts, rcum, -1e-6 if at_start else rcum[-1] + 1e-6, at_start)
        if found is not None:
            total = dist + found[0]
            return (round(total, 1), found[1]) if total <= lookahead_m else None
        dist += rcum[-1]
        end, exit_bearing = seq[-1], bearing(seq[-2], seq[-1])
    return None


def bump_ahead(pose: tuple[float, float], heading: float | None, road: Road,
               roads: list[Road] | None) -> tuple[float, str] | None:
    """(distance_m, kind) of the nearest speed bump ahead: this way, then straight on."""
    return _node_ahead(pose, heading, road, roads,
                       lambda r, fwd: ((b.lat, b.lon, b.kind) for b in r.bumps),
                       BUMP_MAX_OFFSET_M, BUMP_LOOKAHEAD_M)


def _sign_applies(direction: str, travelling_forward: bool) -> bool:
    return direction == "both" or (direction == "forward") == travelling_forward


def sign_ahead(pose: tuple[float, float], heading: float | None, road: Road,
               roads: list[Road] | None) -> tuple[float, str] | None:
    """(distance_m, kind) of the next stop / give-way sign that faces us (EUROPILOT-70).

    Heads-up only. A sign tagged direction=forward/backward is skipped when we
    travel the other way along its road, so the opposite carriageway's sign
    never shows.
    """
    return _node_ahead(pose, heading, road, roads,
                       lambda r, fwd: ((sg.lat, sg.lon, sg.kind) for sg in r.signs
                                       if _sign_applies(sg.direction, fwd)),
                       SIGN_MAX_OFFSET_M, SIGN_LOOKAHEAD_M)


def _along(seq, scum, s):
    """Lat/lon at arc length s along seq (scum = cumulative metres of seq)."""
    for i in range(len(seq) - 1):
        if scum[i + 1] >= s:
            seg = scum[i + 1] - scum[i]
            t = 0.0 if seg <= 0 else (s - scum[i]) / seg
            a, b = seq[i], seq[i + 1]
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return seq[-1]


def _continue(out: list, seen: set, dist: float, roads, max_m: float) -> list:
    """Extend `out` along the straightest continuation until max_m (oneway respected)."""
    idx = _endpoint_index(roads) if roads else {}
    for _ in range(LOOKAHEAD_MAX_HOPS):
        if dist >= max_m or len(out) < 2:
            break
        end, exit_bearing = out[-1], bearing(out[-2], out[-1])
        best = None
        for r, at_start in idx.get(_node_key(end), ()):
            if r.id in seen or (r.oneway and not at_start):
                continue
            rs = r.points if at_start else r.points[::-1]
            turn = abs((bearing(rs[0], rs[1]) - exit_bearing + 180.0) % 360.0 - 180.0)
            if turn <= LOOKAHEAD_MAX_TURN_DEG and (best is None or turn < best[0]):
                best = (turn, r, rs)
        if best is None:
            break
        _, r, rs = best
        seen.add(r.id)
        out = out + list(rs[1:])
        dist += _polyline(r)[2][-1]
    return out


def _path_ahead(pose, heading, road, roads, max_m, side: str | None = None):
    """Lat/lon points of the road ahead of the pose.

    Starts at the pose's foot on the matched road and follows the straightest
    continuation (as roundabout_ahead does). With `side` ("left"/"right", the turn
    signal) it instead takes the first shallow fork on that side within
    BRANCH_MAX_M; no such fork -> the same straight-on path. None without direction.
    """
    if heading is None or len(road.points) < 2:
        return None
    forward = _travels_forward(road, pose, heading)
    if forward is None:
        return None
    ref, pts, cum = _polyline(road)
    s_pose, _ = _project(pts, cum, _to_xy(ref, pose))
    seq = road.points if forward else road.points[::-1]
    scum = cum if forward else [cum[-1] - c for c in cum[::-1]]
    s0 = s_pose if forward else cum[-1] - s_pose
    # Start at the pose's FOOT on the road, not the pose itself: the GPS fix sits a
    # few metres beside the centreline, and that sideways jump read as a bend.
    out = [_along(seq, scum, s0)] + [p for p, c in zip(seq, scum, strict=True) if c > s0 + 0.5]
    seen = {road.id}
    out = _continue(out, seen, scum[-1] - s0, roads, max_m)
    if side not in ("left", "right") or not roads:
        return out
    d = 0.0
    for k in range(1, len(out)):
        d += math.dist(_to_xy(out[0], out[k - 1]), _to_xy(out[0], out[k]))
        if d > BRANCH_MAX_M:
            break
        br = _branch(out[k], bearing(out[k - 1], out[k]), side, seen, roads)
        if br is not None:
            _, r, rs = br
            seen.add(r.id)
            branched = out[:k + 1] + list(rs[1:])
            return _continue(branched, seen, d + _polyline(r)[2][-1], roads, max_m)
    return out


def _resample(xy: list, step: float) -> list:
    """Points every `step` metres along an x/y polyline."""
    out = [xy[0]]
    carry = 0.0
    for (ax, ay), (bx, by) in itertools.pairwise(xy):
        seg = math.hypot(bx - ax, by - ay)
        t = step - carry
        while t <= seg:
            out.append((ax + (bx - ax) * t / seg, ay + (by - ay) * t / seg))
            t += step
        carry = (carry + seg) % step if seg > 0 else carry
    return out


def _heading_change(a, b, c, d) -> float:
    """|turn| in radians between direction a->b and direction c->d."""
    h1 = math.atan2(b[1] - a[1], b[0] - a[0])
    h2 = math.atan2(d[1] - c[1], d[0] - c[0])
    return abs((h2 - h1 + math.pi) % (2 * math.pi) - math.pi)


def curve_ahead(pose: tuple[float, float], heading: float | None, road: Road,
                roads: list[Road] | None, side: str | None = None) -> tuple[float, int] | None:
    """(distance_m to where the next sharp bend starts, its tightest radius_m), or None.

    Fail-safe: no heading/direction or nothing tighter than CURVE_THRESHOLD_M within
    CURVE_LOOKAHEAD_M -> None. Distance is to the START of the bend, so easing is
    done before the car is in it. A bend we are already in reports distance 0.
    """
    path = _path_ahead(pose, heading, road, roads, CURVE_LOOKAHEAD_M, side)
    if not path or len(path) < 2:
        return None
    ref = path[0]
    pts = _resample([_to_xy(ref, p) for p in path], CURVE_STEP_M)
    k = max(2, int(round(CURVE_WINDOW_M / CURVE_STEP_M)))
    runs: list[tuple[float, float]] = []   # (start_m, tightest radius) per bend
    start = None
    tightest = float("inf")
    for i in range(len(pts) - k + 1):
        s = i * CURVE_STEP_M
        r = float("inf")
        if i < len(pts) - k and s <= CURVE_LOOKAHEAD_M:
            # direction of the first half-window chord vs the second: chords average
            # out node jitter that a single 5 m step would turn into a sharp angle
            h = k // 2
            dth = _heading_change(pts[i], pts[i + h], pts[i + h], pts[i + k])
            r = h * CURVE_STEP_M / dth if dth > 1e-6 else float("inf")
        if r < CURVE_THRESHOLD_M:
            if start is None:
                start, tightest = s, r
            tightest = min(tightest, r)
        elif start is not None:
            runs.append((start, tightest))
            start = None
    if not runs:
        return None
    # The BINDING bend: a gentle one close by or a hairpin further on. Whichever
    # needs the lowest speed here at a comfortable decel -- v_c^2 + 2*a*(d - margin),
    # the same envelope cruise.easing_distance_m uses -- which doesn't depend on our
    # own speed, so the matcher can choose without it.
    def need(run):
        v_c = curve_speed_kph(int(round(run[1]))) / 3.6
        return v_c * v_c + 2.0 * COMFORT_DECEL_MS2 * max(0.0, run[0] - START_MARGIN_M)
    d, r = min(runs, key=need)
    return round(d, 1), max(1, int(round(r)))


def _nearest_segment_bearing(road: Road, pose: tuple[float, float]) -> float | None:
    pts = road.points
    if len(pts) < 2:
        return None
    best_i, best_d = 0, float("inf")
    for i in range(len(pts) - 1):
        d = point_to_segment_m(pose, pts[i], pts[i + 1])
        if d < best_d:
            best_i, best_d = i, d
    return bearing(pts[best_i], pts[best_i + 1])


def _heading_ok(road: Road, pose: tuple[float, float], heading: float | None) -> bool:
    if heading is None:
        return True
    seg = _nearest_segment_bearing(road, pose)
    if seg is None:
        return True   # single-point geometry: can't judge, don't exclude
    return _undirected_delta(seg, heading) <= MAX_BEARING_DELTA_DEG


_BBOX_CACHE: dict[int, tuple[list, list]] = {}


def _bboxes(roads: list[Road]) -> list:
    """(min_lat, max_lat, min_lon, max_lon) per road; cached per tile road list."""
    hit = _BBOX_CACHE.get(id(roads))
    if hit is not None and hit[0] is roads:
        return hit[1]
    boxes = []
    for r in roads:
        if r.points:
            la = [p[0] for p in r.points]
            lo = [p[1] for p in r.points]
            boxes.append((min(la), max(la), min(lo), max(lo)))
        else:
            boxes.append((0.0, -1.0, 0.0, -1.0))
    if len(_BBOX_CACHE) > 8:
        _BBOX_CACHE.clear()
    _BBOX_CACHE[id(roads)] = (roads, boxes)
    return boxes


def exit_side(road: Road, blinker: str | None, edge: frozenset) -> str | None:
    """Which fork to follow: the turn signal wins; otherwise an exit-only lane we're in.

    `edge` holds the sides on which the model sees us in the outermost lane. If the
    map says that edge lane ONLY leads off (turn:lanes), we are taking the exit --
    no signal needed (route 0000037c: the A4 exit was driven unsignalled). A lane
    that is shared with straight-on never counts.
    """
    if blinker in ("left", "right"):
        return blinker
    if "right" in edge and road.exit_lanes_right > 0:
        return "right"
    if "left" in edge and road.exit_lanes_left > 0:
        return "left"
    return None


def section_limit(road: Road) -> int | None:
    """km/h enforced over the trajectcontrole this road is part of, or None.

    The gateway attaches a section's camera to EVERY way the enforcement relation
    names, so a section camera on the matched road means we are inside the
    section -- not just approaching its start. Average-speed enforcement measures
    the whole section, so the cap must hold all the way through. Overlapping
    sections: the tightest wins. A section without its own maxspeed falls back to
    the posted road limit.
    """
    sections = [c for c in road.cameras if c.kind == "section"]
    if not sections:
        return None
    limits = [c.maxspeed for c in sections if c.maxspeed and c.maxspeed > 0]
    if limits:
        return min(limits)
    return road.maxspeed if road.maxspeed and road.maxspeed > 0 else None


def _advisory(road: Road, distance_m: float, pose: tuple[float, float],
              heading: float | None, roads: list[Road] | None = None,
              side: str | None = None, edge: frozenset = frozenset()) -> Advisory:
    side = exit_side(road, side, edge)
    cam = next_camera_ahead(pose, heading, road)
    rb = roundabout_ahead(pose, heading, road, roads)
    cv = curve_ahead(pose, heading, road, roads, side)
    bp = bump_ahead(pose, heading, road, roads)
    sg = sign_ahead(pose, heading, road, roads)
    return Advisory(
        valid=True,
        road_id=road.id,
        road_class=road.road_class,
        name=road.name,
        speed_limit=road.maxspeed,
        comfort_speed=road.comfort_speed,
        in_residential=road.in_residential,
        cycleway_left=road.cycleway_left,
        cycleway_right=road.cycleway_right,
        cyclestreet=road.cyclestreet,
        distance_m=round(distance_m, 1),
        camera_distance_m=cam[0] if cam else None,
        camera_limit=cam[1] if cam else None,
        camera_kind=cam[2] if cam else "",
        section_limit=section_limit(road),
        roundabout_distance_m=rb[0] if rb else None,
        roundabout_kind=rb[1] if rb else "",
        roundabout_radius_m=rb[2] if rb else 0,
        curve_distance_m=cv[0] if cv else None,
        curve_radius_m=cv[1] if cv else 0,
        bump_distance_m=bp[0] if bp else None,
        bump_kind=bp[1] if bp else "",
        sign_distance_m=sg[0] if sg else None,
        sign_kind=sg[1] if sg else "",
    )


def match(pose: tuple[float, float], heading: float | None, roads: list[Road],
          side: str | None = None, edge: frozenset = frozenset()) -> Advisory:
    """Best road for a (lat, lon) pose and heading, or Advisory.none()."""
    best: Road | None = None
    best_d = MAX_LATERAL_M
    lat, lon = pose
    m_lat = MAX_LATERAL_M / 111_000.0
    m_lon = m_lat / max(0.2, math.cos(math.radians(lat)))
    for road, (la0, la1, lo0, lo1) in zip(roads, _bboxes(roads), strict=True):
        # cheap box test first: the exact distance below over ~50k roads per cycle
        # cost ~0.2 s on its own, most of the 4 Hz budget
        if not road.points or lat < la0 - m_lat or lat > la1 + m_lat or lon < lo0 - m_lon or lon > lo1 + m_lon:
            continue
        d = point_to_polyline_m(pose, road.points)
        if d > best_d:
            continue
        if not _heading_ok(road, pose, heading):
            continue
        best, best_d = road, d
    return _advisory(best, best_d, pose, heading, roads, side, edge) if best is not None else Advisory.none()
