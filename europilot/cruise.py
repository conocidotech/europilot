"""Approach cruise easing -- the ONE place Europilot influences control.

Pure decision logic: given what's ahead (from euMapAdvisory) and the ego speed,
decide the km/h to cap the ACC set speed at, or None (no easing). Two triggers,
each opt-in and each a gentle ease-off:
  - a speed camera / trajectcontrole -> ease toward the enforced limit;
  - a roundabout -> ease toward a comfortable roundabout speed.
europilot/speed_limit.py takes the lower of the two and publishes it as
euSpeedLimit.cruiseTarget; the longitudinal planner caps cruise to it with a
min() when the relevant opt-in toggle is on and openpilot is engaged.

Design (kept safe and boring):
  - Only ever LOWERS toward a real posted limit -- a min(), never a speed-up.
  - Fires only for a camera AHEAD on the matched road (the matcher's job) within
    a bounded distance, and only if we are actually above the enforced limit.
  - Starts easing at the last comfortable moment, so we arrive at the limit near
    the camera rather than crawling for a kilometre. The actual taper is done by
    the MPC, which clips any target to a comfort deceleration -- so this can only
    ever produce a gentle ease-off, never a hard brake.
"""

import math

# Gentle target deceleration used only to decide WHEN to start easing. The MPC
# does the real braking and caps it harder (~1.2 m/s2), so this stays a taper.
COMFORT_DECEL_MS2 = 0.8
# Aim to reach the limit this far before the camera (arrive settled, not late).
START_MARGIN_M = 40.0
# Ignore a camera farther than this -- no point easing a kilometre out.
MAX_TRIGGER_M = 800.0
# Don't nag when essentially already at the limit.
SPEED_HYSTERESIS_KPH = 3.0
# Sensible speed to ARRIVE at a roundabout with (for a calm hand-over -- the car
# does not drive the roundabout). Sized to the roundabout: a big one is neared
# faster than a mini. Not the posted limit; capped to it in speed_limit.py.
ROUNDABOUT_MINI_KPH = 20            # mini-roundabout / unknown size
ROUNDABOUT_SMALL_KPH = 20           # smallest ringed roundabout
ROUNDABOUT_LARGE_KPH = 50           # large multi-lane roundabout
ROUNDABOUT_SMALL_RADIUS_M = 10.0    # at/below this radius -> SMALL
ROUNDABOUT_LARGE_RADIUS_M = 35.0    # at/above this radius -> LARGE


def roundabout_approach_kph(kind: str, radius_m: int) -> int:
    """Sensible arrival speed for a roundabout, sized by its radius (km/h).

    A mini (or unknown radius) gets a fixed low speed; a ringed roundabout scales
    linearly from SMALL to LARGE between the radius anchors, rounded to 5 km/h.
    Purely a device-side policy, so it can be tuned without re-baking tiles.
    """
    if kind == "mini" or not radius_m or radius_m <= 0:
        return ROUNDABOUT_MINI_KPH
    if radius_m <= ROUNDABOUT_SMALL_RADIUS_M:
        v = ROUNDABOUT_SMALL_KPH
    elif radius_m >= ROUNDABOUT_LARGE_RADIUS_M:
        v = ROUNDABOUT_LARGE_KPH
    else:
        frac = (radius_m - ROUNDABOUT_SMALL_RADIUS_M) / (ROUNDABOUT_LARGE_RADIUS_M - ROUNDABOUT_SMALL_RADIUS_M)
        v = ROUNDABOUT_SMALL_KPH + (ROUNDABOUT_LARGE_KPH - ROUNDABOUT_SMALL_KPH) * frac
    return int(round(v / 5.0)) * 5


def easing_distance_m(v_ego_kph: float, limit_kph: int) -> float:
    """Distance needed to shed v_ego -> limit at a comfortable decel, plus margin."""
    v = v_ego_kph / 3.6
    vl = limit_kph / 3.6
    return max(0.0, (v * v - vl * vl) / (2.0 * COMFORT_DECEL_MS2)) + START_MARGIN_M


def cruise_target_kph(*, camera_distance_m: float | None, camera_limit: int | None,
                      fused_limit_kph: int | None, v_ego_kph: float) -> int | None:
    """km/h to cap cruise at approaching a camera, or None for no easing.

    camera_limit is preferred; if the camera carries no limit we fall back to the
    current fused limit as the enforced speed there.
    """
    if camera_distance_m is None or camera_distance_m < 0 or camera_distance_m > MAX_TRIGGER_M:
        return None
    limit = camera_limit if (camera_limit and camera_limit > 0) else fused_limit_kph
    if not limit or limit <= 0:
        return None
    if v_ego_kph <= limit + SPEED_HYSTERESIS_KPH:
        return None   # already at/below the enforced limit -- nothing to ease
    if camera_distance_m <= easing_distance_m(v_ego_kph, limit):
        return limit
    return None


def section_hold_kph(section_limit_kph: int | None) -> int | None:
    """Cap to hold while inside a trajectcontrole, or None outside one.

    Not distance-gated: average-speed enforcement covers the whole section, so the
    cap stays for as long as the matched road belongs to it (EUROPILOT-64). A cap,
    never a floor -- the planner only ever takes it if it is below what it wanted.
    """
    if section_limit_kph and section_limit_kph > 0:
        return section_limit_kph
    return None


def comfort_hold_kph(comfort_speed: int | None) -> int | None:
    """km/h to cap cruise at on a calm residential road (EUROPILOT-68).

    The gateway derives comfort_speed from the road's residential character (speed
    bumps, crossings, living-street, low limit), clamped to the posted limit. Like
    a section it is a continuous road-wide cap, not a point, so we hold it while on
    the road (the planner min()s, the MPC tapers). None when the road has none.
    """
    if not comfort_speed or comfort_speed <= 0:
        return None
    return int(comfort_speed)


def combined_camera_target(*targets: int | None) -> int | None:
    """Lowest of the camera-type caps (approach + section hold), or None."""
    live = [t for t in targets if t is not None and t > 0]
    return min(live) if live else None


# Through the roundabout: the approach target only covers the way IN. Released
# at the entry, the car accelerated through the ring and the exit bend (route
# 0000037c, "veel te hard de bocht door"). Once we're this close to the entry we
# keep the comfortable speed as a CAP for a short distance past it -- the ring
# plus the exit -- then let go. A cap, so it never brakes below what the driver
# or the model already chose; the planner still releases it on steering.
ROUNDABOUT_ARM_M = 30.0
ROUNDABOUT_EXIT_HOLD_M = 50.0


class RoundaboutExitHold:
    """Keeps the roundabout comfort speed as a cap from the entry through the exit."""

    def __init__(self, hold_m: float = ROUNDABOUT_EXIT_HOLD_M, arm_m: float = ROUNDABOUT_ARM_M):
        self.hold_m = hold_m
        self.arm_m = arm_m
        self._armed_kph = 0        # comfort speed of the roundabout we're about to enter
        self._last_d: float | None = None
        self._left_m = 0.0         # hold distance still to cover
        self._held_kph = 0

    def update(self, *, roundabout_distance_m: float | None, comfort_kph: int,
               v_ego_kph: float, dt_s: float, approach_target: int | None) -> int | None:
        """The approach target, or the held cap past the entry, or None."""
        d = roundabout_distance_m if (roundabout_distance_m is not None and roundabout_distance_m >= 0) else None
        if self._left_m > 0:
            self._left_m -= max(0.0, v_ego_kph / 3.6) * dt_s
        # Passed the entry: it vanished, or the next roundabout ahead is farther.
        passed = self._armed_kph and (d is None or (self._last_d is not None and d > self._last_d + 5.0))
        if passed:
            self._held_kph, self._armed_kph = self._armed_kph, 0
            self._left_m = self.hold_m
        elif d is not None and d <= self.arm_m and comfort_kph > 0:
            self._armed_kph = comfort_kph
        self._last_d = d
        out = approach_target
        if self._left_m > 0:
            out = self._held_kph if out is None else min(out, self._held_kph)
        return out


def roundabout_target_kph(*, roundabout_distance_m: float | None, v_ego_kph: float,
                          comfort_kph: int = ROUNDABOUT_MINI_KPH) -> int | None:
    """km/h to cap cruise at approaching a roundabout, or None for no easing.

    Same shape and safety as cruise_target_kph: only ever lowers, fires only for
    a roundabout AHEAD (the matcher's job) within a bounded distance and only if
    we're above the comfortable roundabout speed, and starts at the last
    comfortable moment so the MPC's comfort-clipped taper does the actual slowing.
    """
    if (roundabout_distance_m is None or roundabout_distance_m < 0
            or roundabout_distance_m > MAX_TRIGGER_M):
        return None
    if comfort_kph <= 0 or v_ego_kph <= comfort_kph + SPEED_HYSTERESIS_KPH:
        return None
    if roundabout_distance_m <= easing_distance_m(v_ego_kph, comfort_kph):
        return comfort_kph
    return None


# Speed bumps (verkeersdrempels, OSM traffic_calming). Comfortable speed OVER the
# bump per kind -- route 0000037c went over humps at 25-30 km/h ("veel te hard
# over de hobbel"). Eased like a roundabout, then held as a cap until just past
# the bump so the car doesn't pick up speed on the last metres.
BUMP_KPH = {"hump": 20, "bump": 15, "table": 25, "cushion": 25, "other": 20}
BUMP_ARM_M = 15.0
BUMP_PASS_HOLD_M = 8.0


def bump_comfort_kph(kind: str) -> int:
    return BUMP_KPH.get(kind, BUMP_KPH["other"])


def bump_target_kph(*, bump_distance_m: float | None, v_ego_kph: float, kind: str,
                    limit_kph: int | None = None) -> int | None:
    """km/h to cap cruise at approaching a speed bump, or None. Same shape as roundabout_target_kph."""
    comfort = bump_comfort_kph(kind)
    if limit_kph and limit_kph > 0:
        comfort = min(comfort, limit_kph)
    return roundabout_target_kph(roundabout_distance_m=bump_distance_m, v_ego_kph=v_ego_kph,
                                 comfort_kph=comfort)


# Map Turn Speed Control (MTSC): comfortable cornering speed v = sqrt(a_lat * R).
# 1.5 m/s2 sits under what the Lexus EPS actually delivered at full torque on
# route 0000037b (~1.65-2.0 m/s2), so the car can still steer the bend itself.
CURVE_LAT_ACCEL_MS2 = 1.5
CURVE_MIN_KPH = 30   # the planner ignores targets below 30 (EU_MIN_TARGET_KPH)
CURVE_MAX_KPH = 120


# A bend on a minor road while we drive faster than such a road ever allows is a
# wrong road match (route 0000037b: "Noordhoornseweg" matched at 93 km/h on the A4
# slip road) -- never brake for it.
MINOR_ROAD_CLASSES = frozenset({"residential", "unclassified", "service", "living_street", "track"})
MINOR_ROAD_MAX_KPH = 80.0


def curve_speed_kph(radius_m: int) -> int:
    """Comfortable cornering speed for a bend of this radius, rounded to 5 km/h; 0 = none."""
    if not radius_m or radius_m <= 0:
        return 0
    v = math.sqrt(CURVE_LAT_ACCEL_MS2 * radius_m) * 3.6
    v = max(float(CURVE_MIN_KPH), min(float(CURVE_MAX_KPH), v))
    return int(round(v / 5.0)) * 5


def curve_target_kph(*, curve_distance_m: float | None, curve_radius_m: int,
                     v_ego_kph: float, road_class: str = "") -> int | None:
    """km/h to cap cruise at approaching a sharp bend, or None. Same shape as roundabout_target_kph."""
    if road_class in MINOR_ROAD_CLASSES and v_ego_kph > MINOR_ROAD_MAX_KPH:
        return None
    if curve_distance_m is None or curve_distance_m < 0 or curve_distance_m > MAX_TRIGGER_M:
        return None
    comfort = curve_speed_kph(curve_radius_m)
    if comfort <= 0 or v_ego_kph <= comfort + SPEED_HYSTERESIS_KPH:
        return None
    if curve_distance_m <= easing_distance_m(v_ego_kph, comfort):
        return comfort
    return None


# Easing reasons -- match the euSpeedLimit.EasingReason enum names exactly.
EASING_NONE = "none"
EASING_CAMERA = "camera"
EASING_SECTION = "section"
EASING_ROUNDABOUT = "roundabout"
EASING_CURVE = "curve"
EASING_BUMP = "bump"
EASING_COMFORT = "comfort"


def resolve_easing(*, camera_target: int | None, camera_distance_m: float | None,
                   section_target: int | None,
                   roundabout_target: int | None, roundabout_distance_m: float | None,
                   curve_target: int | None, curve_distance_m: float | None,
                   bump_target: int | None, bump_distance_m: float | None,
                   camera_on: bool, roundabout_on: bool, curve_on: bool, bump_on: bool,
                   comfort_target: int | None = None, comfort_on: bool = False,
                   ) -> tuple[str, int, float]:
    """The binding advisory ease this cycle, for the UI + telemetry (EUROPILOT-66).

    Considers only the ENABLED sources (so the display matches what the planner
    actually applies), and picks the LOWEST target -- that is the ease that binds
    cruise. Returns (reason, target_kph, distance_m); (EASING_NONE, -1, -1.0)
    when nothing eases. Observability only -- never feeds control.
    """
    cands: list[tuple[str, int, float | None]] = []
    if camera_on:
        if camera_target is not None:
            cands.append((EASING_CAMERA, camera_target, camera_distance_m))
        if section_target is not None:
            cands.append((EASING_SECTION, section_target, None))   # inside it; no distance
    if roundabout_on and roundabout_target is not None:
        cands.append((EASING_ROUNDABOUT, roundabout_target, roundabout_distance_m))
    if curve_on and curve_target is not None:
        cands.append((EASING_CURVE, curve_target, curve_distance_m))
    if bump_on and bump_target is not None:
        cands.append((EASING_BUMP, bump_target, bump_distance_m))
    if comfort_on and comfort_target is not None:
        cands.append((EASING_COMFORT, comfort_target, None))   # road-wide; no distance
    if not cands:
        return (EASING_NONE, -1, -1.0)
    reason, target, dist = min(cands, key=lambda c: c[1])
    return (reason, int(target), float(dist) if dist is not None and dist >= 0 else -1.0)
