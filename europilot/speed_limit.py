#!/usr/bin/env python3
"""europilot_speedlimitd -- one fused advisory speed limit from every source.

Reads all the speed-limit sources the device has and publishes a single
resolved euSpeedLimit, tagged with the source it came from:

  - NDW matrix signs (euNdwMatrixSigns): mandatory (red-ringed, binding) and
    advisory (no red ring) speeds
  - Road Sign Assist camera (raw CAN, decoded via europilot.rsa)
  - OSM static map limit -- not wired yet (EUROPILOT-35); it plugs into fuse()
    and main() with no other change

The fusion policy is a single pure function so it stays explicit and easy to
tune. Everything published is ADVISORY -- surfaced to the driver, never used to
hard-limit control.

Merge-safe: this file is new and does not modify upstream openpilot logic.
"""

from europilot.rsa import speed_limit_from_can, RSA1_ADDR
from europilot.advisories import mandatory_speed, advisory_speed
from europilot.cruise import (
    section_hold_kph, combined_camera_target,
    cruise_target_kph,
    curve_target_kph,
    BUMP_ARM_M,
    BUMP_PASS_HOLD_M,
    RoundaboutExitHold,
    bump_comfort_kph,
    bump_target_kph,
    resolve_easing,
    roundabout_approach_kph,
    roundabout_target_kph,
)

RATE_HZ = 5.0
SERVICE = "euSpeedLimit"

# RSA is intermittent (~1 Hz, only when a sign is in view); hold the last
# reading this long so it can take part in fusion between frames.
RSA_HOLD_S = 8.0
# One missed OSM match (GPS noise, low speed) must not flap the limit to "unknown".
OSM_HOLD_S = 3.0
# An input older than this is treated as absent (its daemon hung or died).
INPUT_STALE_S = 1.0

# Fusion priority, highest authority/currency first. A legally-binding live
# matrix sign beats a sign the camera physically read now, which beats live
# matrix *advice*, which beats the static map, which beats the time-of-day
# default. Append new sources here.
PRIORITY = ("ndwMandatory", "rsaCamera", "ndwAdvisory", "osm", "timeOfDay")

# NL motorways carry a 100 km/h maximum from 06:00 to 19:00 (nationwide since
# 2020). Outside that window the limit is road-specific (100/120/130) and posted,
# so we don't guess it. The daytime 100 is the only safe inference, and only a
# weak fallback: any posted source outranks it.
DAY_START_H = 6
DAY_END_H = 19
MOTORWAY_DAY_KMH = 100


def motorway_day_limit(road_class: str, hour: int | None) -> int | None:
    """The implicit NL daytime motorway limit (km/h), or None when it doesn't apply.

    Fills the gap the server leaves open: an implicit 'NL:motorway' limit is
    time-dependent, so the tile carries no number. Fires only on a motorway,
    only 06:00-19:00, and only as fusion's lowest-priority fallback.
    """
    if road_class != "motorway" or hour is None:
        return None
    return MOTORWAY_DAY_KMH if DAY_START_H <= hour < DAY_END_H else None


def fuse_speed_limit(*, ndw_mandatory: int | None = None, rsa_camera: int | None = None,
                     ndw_advisory: int | None = None, osm: int | None = None,
                     time_of_day: int | None = None) -> tuple[int | None, str]:
    """Pick one advisory limit (km/h) + its source from the candidates.

    Returns ``(limit, source)`` where source is a euSpeedLimit.Source name, or
    ``(None, "none")`` when no source has a usable value.
    """
    candidates = {
        "ndwMandatory": ndw_mandatory,
        "rsaCamera": rsa_camera,
        "ndwAdvisory": ndw_advisory,
        "osm": osm,
        "timeOfDay": time_of_day,
    }
    for source in PRIORITY:
        value = candidates[source]
        if value is not None and value > 0:
            return value, source
    return None, "none"


def _nl_hour() -> int | None:
    """Current hour (0-23) in NL local time, or None if the clock/tz is unavailable."""
    try:
        import datetime
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Europe/Amsterdam")).hour
    except Exception:
        return None



class OsmHold:
    """Hold the last OSM limit for OSM_HOLD_S so a single missed match doesn't flap it."""

    def __init__(self, hold_s: float = OSM_HOLD_S):
        self._hold_s = hold_s
        self._value: int | None = None
        self._seen = 0.0

    def update(self, value: int | None, now: float) -> int | None:
        if value is not None:
            self._value, self._seen = value, now
            return value
        if self._value is not None and now - self._seen <= self._hold_s:
            return self._value
        self._value = None
        return None

def main():
    import time

    from openpilot.cereal import messaging
    from openpilot.common.realtime import Ratekeeper
    from openpilot.common.swaglog import cloudlog

    from europilot.loopwatch import LoopWatch

    pm = messaging.PubMaster([SERVICE])
    sm = messaging.SubMaster(["can", "euNdwMatrixSigns", "euMapAdvisory", "carState"])
    rk = Ratekeeper(RATE_HZ, print_delay_threshold=None)
    # The planner's own toggle reads, so the published binding ease matches what it applies.
    from europilot.easing import CruiseEasing
    toggles = CruiseEasing()
    from europilot.context_speed import ContextComfort
    context = ContextComfort()   # EUROPILOT-46: woonerf / fietsstraat / hysteresis
    watch = LoopWatch("europilot_speedlimitd", budget_s=3.0 / RATE_HZ)

    rsa_limit: int | None = None
    rsa_seen = 0.0
    osm_held = OsmHold()
    rb_hold = RoundaboutExitHold()
    bump_hold = RoundaboutExitHold(hold_m=BUMP_PASS_HOLD_M, arm_m=BUMP_ARM_M)
    prev_now: float | None = None

    def fresh(svc: str, now: float) -> bool:
        return sm.valid[svc] and sm.recv_frame[svc] > 0 and (now - sm.recv_time[svc]) <= INPUT_STALE_S

    # Advisory-only: never let a fault take the process down (that soft-disables
    # openpilot). Guard the loop body and publish a fail-closed heartbeat.
    while True:
        watch.tick()
        try:
            sm.update(0)
            now = time.monotonic()

            # RSA from raw CAN, held briefly since it's intermittent.
            if sm.updated["can"]:
                for msg in sm["can"]:
                    if msg.address == RSA1_ADDR:
                        lim = speed_limit_from_can(bytes(msg.dat))
                        if lim is not None:
                            rsa_limit, rsa_seen = lim, now
            rsa = rsa_limit if (rsa_limit is not None and now - rsa_seen <= RSA_HOLD_S) else None

            # NDW from the matched matrix-sign message.
            signs = None
            if fresh("euNdwMatrixSigns", now):
                signs = sm["euNdwMatrixSigns"]

            # OSM posted limit + road class + next camera from the map advisory.
            osm = None
            road_class = ""
            cam_distance = None
            cam_limit = None
            sec_limit = None
            rb_distance = None
            rb_kind = ""
            rb_radius = 0
            cv_distance = None
            cv_radius = 0
            bp_distance = None
            bp_kind = ""
            comfort_speed = 0
            cyclestreet = False
            if fresh("euMapAdvisory", now):
                adv = sm["euMapAdvisory"]
                if adv.valid:
                    road_class = adv.roadClass
                    if adv.speedLimit > 0:
                        osm = adv.speedLimit
                    if adv.cameraDistance >= 0:
                        cam_distance = adv.cameraDistance
                        cam_limit = adv.cameraLimit if adv.cameraLimit > 0 else None
                    if adv.sectionLimit > 0:
                        sec_limit = adv.sectionLimit
                    if adv.roundaboutDistance >= 0:
                        rb_distance = adv.roundaboutDistance
                        rb_kind = adv.roundaboutKind
                        rb_radius = adv.roundaboutRadiusM if adv.roundaboutRadiusM > 0 else 0
                    if adv.comfortSpeed > 0:
                        comfort_speed = adv.comfortSpeed
                    cyclestreet = bool(adv.cyclestreet)
                    if adv.bumpDistance >= 0:
                        bp_distance = adv.bumpDistance
                        bp_kind = adv.bumpKind
                    if adv.curveDistance >= 0 and adv.curveRadiusM > 0:
                        cv_distance = adv.curveDistance
                        cv_radius = adv.curveRadiusM

            osm = osm_held.update(osm, now)

            limit, source = fuse_speed_limit(
                ndw_mandatory=mandatory_speed(signs),
                rsa_camera=rsa,
                ndw_advisory=advisory_speed(signs),
                osm=osm,
                time_of_day=motorway_day_limit(road_class, _nl_hour()),
            )

            # The control-affecting output: ease cruise approaching a camera
            # (toward its limit) or a roundabout (toward a comfortable speed).
            # Published as two independent targets so each opt-in toggle in the
            # planner gates its own. -1 means no easing from that source this cycle.
            v_ego_kph = sm["carState"].vEgo * 3.6 if fresh("carState", now) else 0.0
            cam_approach = cruise_target_kph(
                camera_distance_m=cam_distance, camera_limit=cam_limit,
                fused_limit_kph=limit, v_ego_kph=v_ego_kph,
            )
            section_cap = section_hold_kph(sec_limit)
            # Inside a trajectcontrole: hold the section limit all the way through
            # (average speed is enforced, not a point). Same toggle as the camera
            # approach; the lowest of the two wins.
            cam_target = combined_camera_target(cam_approach, section_cap)
            # Size the arrival speed to the roundabout, but never above the road
            # limit (if we know one) -- you don't approach a 30-zone roundabout at 48.
            rb_comfort = roundabout_approach_kph(rb_kind, rb_radius)
            if limit and limit > 0:
                rb_comfort = min(rb_comfort, limit)
            rb_target = roundabout_target_kph(
                roundabout_distance_m=rb_distance, v_ego_kph=v_ego_kph,
                comfort_kph=rb_comfort,
            )
            # ... and keep that comfort speed as a cap through the ring and the exit.
            rb_target = rb_hold.update(
                roundabout_distance_m=rb_distance, comfort_kph=rb_comfort, v_ego_kph=v_ego_kph,
                dt_s=(now - prev_now) if prev_now is not None else 0.0, approach_target=rb_target,
            )
            # Speed bumps: same ease-in, held as a cap until just past the bump.
            bp_comfort = bump_comfort_kph(bp_kind)
            if limit and limit > 0:
                bp_comfort = min(bp_comfort, limit)
            bp_target = bump_target_kph(bump_distance_m=bp_distance, v_ego_kph=v_ego_kph,
                                        kind=bp_kind, limit_kph=limit)
            bp_target = bump_hold.update(
                roundabout_distance_m=bp_distance, comfort_kph=bp_comfort, v_ego_kph=v_ego_kph,
                dt_s=(now - prev_now) if prev_now is not None else 0.0, approach_target=bp_target,
            )
            prev_now = now
            # Hold a comfortable speed on a calm residential road (road-wide cap):
            # the gateway's comfortSpeed, woonerf, fietsstraat, with release hysteresis.
            comfort_target = context.update(now, comfort_speed=comfort_speed or None, road_class=str(road_class),
                                            cyclestreet=cyclestreet, limit_kph=limit)

            cv_target = curve_target_kph(
                curve_distance_m=cv_distance, curve_radius_m=cv_radius, v_ego_kph=v_ego_kph,
                road_class=road_class,
            )

            m = messaging.new_message(SERVICE, valid=True)  # daemon healthy; payload .valid = has data
            dat = m.euSpeedLimit
            dat.fetchMonoTime = int(now * 1e9)
            dat.valid = limit is not None
            dat.speedLimit = limit if limit is not None else -1
            dat.source = source
            dat.cruiseTarget = cam_target if cam_target is not None else -1
            dat.roundaboutTarget = rb_target if rb_target is not None else -1
            dat.curveTarget = cv_target if cv_target is not None else -1
            dat.bumpTarget = bp_target if bp_target is not None else -1
            dat.comfortTarget = comfort_target if comfort_target is not None else -1

            # Observability (EUROPILOT-66): the binding ease among the enabled
            # toggles, for the UI pill + telemetry. Never feeds control.
            reason, e_target, e_dist = resolve_easing(
                camera_target=cam_approach, camera_distance_m=cam_distance,
                section_target=section_cap,
                roundabout_target=rb_target, roundabout_distance_m=rb_distance,
                curve_target=cv_target, curve_distance_m=cv_distance,
                bump_target=bp_target, bump_distance_m=bp_distance,
                camera_on=toggles.camera, roundabout_on=toggles.roundabout,
                curve_on=toggles.curve, bump_on=toggles.bump,
                comfort_target=comfort_target, comfort_on=toggles.comfort,
            )
            dat.easingReason = reason
            dat.easingTarget = e_target
            dat.easingDistance = e_dist
            pm.send(SERVICE, m)
        except Exception:
            cloudlog.exception("europilot_speedlimitd iteration failed; publishing fail-closed")
            try:
                m = messaging.new_message(SERVICE)
                m.euSpeedLimit.valid = False
                m.euSpeedLimit.speedLimit = -1
                m.euSpeedLimit.source = "none"
                m.euSpeedLimit.cruiseTarget = -1
                m.euSpeedLimit.roundaboutTarget = -1
                m.euSpeedLimit.curveTarget = -1
                m.euSpeedLimit.bumpTarget = -1
                m.euSpeedLimit.comfortTarget = -1
                pm.send(SERVICE, m)
            except Exception:
                cloudlog.exception("europilot_speedlimitd could not publish fail-closed heartbeat")

        rk.keep_time()


if __name__ == "__main__":
    main()
