#!/usr/bin/env python3
"""europilot_osmd -- publish the OSM road advisory for the current pose.

Subscribes to the ego GPS, keeps the signed tiles for the current region synced
(europilot.osm.client, cold path), matches the pose to a road (hot path), and
publishes euMapAdvisory. speedLimit there feeds euSpeedLimit fusion's osm source.

Advisory only, and fails closed: no GPS or no fresh tile yields valid=False, and
the fusion simply falls back to its other sources. Merge-safe: new file, no
change to upstream openpilot logic.
"""

from europilot.osm.client import OsmTileClient
from europilot.osm.types import Advisory

RATE_HZ = 4.0
SERVICE = "euMapAdvisory"

_PRESENCE = ("unknown", "absent", "present")
_SPEED_MAX_KMH = 255


def _clamp_kmh(v) -> int:
    """A km/h value for the wire, or the -1 'unknown' sentinel.

    Bounds anything out of a plausible range to the sentinel so a stray value
    can neither crash the daemon at capnp assignment nor assert a bogus limit.
    """
    if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= _SPEED_MAX_KMH:
        return v
    return -1


def advisory_to_fields(a: Advisory) -> dict:
    """Advisory -> euMapAdvisory scalar fields (None -> -1, presence -> enum name).

    Pure, so the wire mapping is tested without building cereal. fetchMonoTime is
    stamped by the daemon loop, not here.
    """
    return {
        "valid": a.valid,
        "roadClass": a.road_class or "",
        "name": a.name or "",
        "speedLimit": _clamp_kmh(a.speed_limit),
        "comfortSpeed": _clamp_kmh(a.comfort_speed),
        "inResidential": a.in_residential,
        "cyclewayLeft": a.cycleway_left if a.cycleway_left in _PRESENCE else "unknown",
        "cyclewayRight": a.cycleway_right if a.cycleway_right in _PRESENCE else "unknown",
        "cyclestreet": a.cyclestreet,
        "distance": a.distance_m if a.distance_m is not None else -1.0,
        "cameraDistance": a.camera_distance_m if a.camera_distance_m is not None else -1.0,
        "cameraLimit": _clamp_kmh(a.camera_limit),
        "cameraKind": a.camera_kind or "",
        "sectionLimit": _clamp_kmh(a.section_limit),
        "roundaboutDistance": a.roundabout_distance_m if a.roundabout_distance_m is not None else -1.0,
        "roundaboutKind": a.roundabout_kind or "",
        "roundaboutRadiusM": a.roundabout_radius_m or 0,
        "curveDistance": a.curve_distance_m if a.curve_distance_m is not None else -1.0,
        "curveRadiusM": a.curve_radius_m or 0,
        "bumpDistance": a.bump_distance_m if a.bump_distance_m is not None else -1.0,
        "bumpKind": a.bump_kind or "",
        "signDistance": a.sign_distance_m if a.sign_distance_m is not None else -1.0,
        "signKind": a.sign_kind or "",
    }



# Below this the GPS course is mostly noise; a wrong heading rejects the road we're
# on and the limit flaps to "unknown". Without a heading match_pose takes the
# nearest road; camera/roundabout look-ahead (which needs a heading) pauses.
MIN_HEADING_SPEED_MS = 15 / 3.6


def heading_for_match(gps):
    try:
        if gps.speed < MIN_HEADING_SPEED_MS:
            return None
    except AttributeError:
        return None
    return gps.bearingDeg

BLINKER_STALE_S = 0.5


def blinker_side(car_state, recv_time: float, now: float) -> str | None:
    """'left'/'right' while exactly one turn signal is on and carState is fresh."""
    if recv_time <= 0 or now - recv_time > BLINKER_STALE_S:
        return None
    if car_state.rightBlinker and not car_state.leftBlinker:
        return "right"
    if car_state.leftBlinker and not car_state.rightBlinker:
        return "left"
    return None


# Outermost-lane test on the driving model (route 0000037c, rightmost lane of the
# A4: right road edge 4.1-5.0 m with std <= 0.8, no lane line beyond the right one,
# prob <= 0.12; one lane further left the edge sits >= ~8 m away).
EDGE_MAX_M = 6.5
EDGE_MAX_STD_M = 1.5
OUTER_LINE_MAX_PROB = 0.3
MODEL_STALE_S = 0.5


def edge_lanes(md, recv_time: float, now: float) -> frozenset:
    """Sides ('left'/'right') on which the model sees us in the outermost lane."""
    if recv_time <= 0 or now - recv_time > MODEL_STALE_S:
        return frozenset()
    try:
        probs = list(md.laneLineProbs)
        edges = list(md.roadEdges)
        stds = list(md.roadEdgeStds)
        if len(probs) < 4 or len(edges) < 2 or len(stds) < 2:
            return frozenset()
        out = set()
        if probs[3] <= OUTER_LINE_MAX_PROB and 0 < edges[1].y[0] <= EDGE_MAX_M and stds[1] <= EDGE_MAX_STD_M:
            out.add("right")
        if probs[0] <= OUTER_LINE_MAX_PROB and 0 < -edges[0].y[0] <= EDGE_MAX_M and stds[0] <= EDGE_MAX_STD_M:
            out.add("left")
        return frozenset(out)
    except (IndexError, AttributeError):
        return frozenset()


def main():
    import time

    from openpilot.cereal import messaging
    from openpilot.common.realtime import Ratekeeper
    from openpilot.common.swaglog import cloudlog

    from europilot.gps import GPS_SERVICES, GpsHealth, pick_fix
    from europilot.loopwatch import LoopWatch

    client = OsmTileClient()
    pm = messaging.PubMaster([SERVICE])
    # carState only for the turn signal (exit following); optional like the GPS.
    # carState (turn signal) and modelV2 (outermost lane) only for exit following;
    # both optional like the GPS.
    opt = ["carState", "modelV2"]
    sm = messaging.SubMaster(list(GPS_SERVICES) + opt, ignore_alive=opt, ignore_avg_freq=opt, ignore_valid=opt)
    gps_health = GpsHealth()
    rk = Ratekeeper(RATE_HZ, print_delay_threshold=None)
    watch = LoopWatch("europilot_osmd", budget_s=3.0 / RATE_HZ)

    # Advisory-only: a crash here would soft-disable openpilot, so guard the
    # whole body and degrade to a fail-closed heartbeat instead.
    while True:
        watch.tick()
        try:
            sm.update(0)

            advisory = Advisory.none()
            picked = pick_fix(sm)
            note = gps_health.transition(picked)
            if note:
                (cloudlog.info if picked else cloudlog.warning)("europilot_osmd " + note)
            gps = picked[1] if picked else None
            if gps is not None:
                client.poll(gps.latitude, gps.longitude)   # cold path, non-blocking
                side = blinker_side(sm["carState"], sm.recv_time["carState"], time.monotonic())
                edge = edge_lanes(sm["modelV2"], sm.recv_time["modelV2"], time.monotonic())
                advisory = client.match(gps.latitude, gps.longitude, heading_for_match(gps), side, edge)

            m = messaging.new_message(SERVICE, valid=True)  # daemon healthy; payload .valid = has data
            dat = m.euMapAdvisory
            dat.fetchMonoTime = int(time.monotonic() * 1e9)
            for field, value in advisory_to_fields(advisory).items():
                setattr(dat, field, value)
            pm.send(SERVICE, m)
        except Exception:
            cloudlog.exception("europilot_osmd iteration failed; publishing fail-closed")
            try:
                m = messaging.new_message(SERVICE)
                for field, value in advisory_to_fields(Advisory.none()).items():
                    setattr(m.euMapAdvisory, field, value)
                pm.send(SERVICE, m)
            except Exception:
                cloudlog.exception("europilot_osmd could not publish fail-closed heartbeat")

        rk.keep_time()


if __name__ == "__main__":
    main()
