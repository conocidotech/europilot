"""Europilot approach cruise easing (EUROPILOT-63; moved out of upstream's
longitudinal_planner.py in EUROPILOT-75).

Opt-in caps on the cruise target approaching a speed camera, roundabout, sharp
bend or speed bump. Every cap is a min(): it can only slow, never speed up, and
the MPC clips any cruise target to a comfort decel, so it is always a gentle
taper. Engaged-only, the gas pedal releases all of it, and steering releases the
roundabout/curve/bump caps. With all toggles off (the default) euSpeedLimit is
never touched, so the stock path -- and stock test harnesses that pass a plain
dict -- is unchanged.
"""

import time

# same value as openpilot.common.constants KPH_TO_MS; not imported so this
# module (and its test) need no numpy -- the europilot CI job runs without it
KPH_TO_MS = 1. / 3.6

# Only act on a fresh euSpeedLimit, and never on an implausibly low target (a
# parse bug must not crawl the car down).
EU_STALE_S = 1.0
EU_MIN_TARGET_KPH = 30
# A small roundabout is genuinely taken at ~20 km/h (europilot.cruise
# ROUNDABOUT_MINI_KPH); with the 30 floor every small-roundabout target was
# silently dropped (route 0000037c). Still a floor, just the roundabout's own.
EU_MIN_ROUNDABOUT_KPH = 20
# Speed bumps are taken at 15-25 km/h (europilot.cruise BUMP_KPH); their own floor.
EU_MIN_BUMP_KPH = 15
# Comfort (EUROPILOT-46): a woonerf is taken at walking pace (15), a fietsstraat
# at 25 -- the 30 floor would drop both silently. Same floor as context_speed.
EU_MIN_COMFORT_KPH = 15


def eu_target_ok(target_kph, floor_kph: float = EU_MIN_TARGET_KPH) -> bool:
  return target_kph >= floor_kph


def eu_fresh(recv_time: float, now: float) -> bool:
  return recv_time > 0 and (now - recv_time) <= EU_STALE_S


class CruiseEasing:
  def __init__(self, params_cls=None):
    if params_cls is None:
      from openpilot.common.params import Params as params_cls
    p = params_cls()
    # read once; toggling needs a restart like the other europilot flags
    self.camera = p.get_bool("EuropilotCameraEasing")
    self.roundabout = p.get_bool("EuropilotRoundaboutEasing")
    self.bump = p.get_bool("EuropilotBumpEasing")
    self.curve = p.get_bool("EuropilotCurveEasing")
    self.comfort = p.get_bool("EuropilotComfortEasing")

  def apply(self, v_cruise: float, sm, reset_state: bool) -> float:
    if not (self.camera or self.roundabout or self.curve or self.bump or self.comfort):
      return v_cruise
    if (reset_state or sm['carState'].gasPressed or not sm.valid['euSpeedLimit']
        or not eu_fresh(sm.recv_time['euSpeedLimit'], time.monotonic())):
      return v_cruise
    sl = sm['euSpeedLimit']
    steering = sm['carState'].steeringPressed
    if self.camera and eu_target_ok(sl.cruiseTarget):
      v_cruise = min(v_cruise, sl.cruiseTarget * KPH_TO_MS)
    if self.roundabout and eu_target_ok(sl.roundaboutTarget, EU_MIN_ROUNDABOUT_KPH) and not steering:
      v_cruise = min(v_cruise, sl.roundaboutTarget * KPH_TO_MS)
    if self.curve and eu_target_ok(sl.curveTarget) and not steering:
      v_cruise = min(v_cruise, sl.curveTarget * KPH_TO_MS)
    if self.bump and eu_target_ok(sl.bumpTarget, EU_MIN_BUMP_KPH) and not steering:
      v_cruise = min(v_cruise, sl.bumpTarget * KPH_TO_MS)
    # Comfort (EUROPILOT-68): a road-wide cap on calm residential streets. No
    # steering yield -- you steer normally there; the gas pedal still releases it.
    if self.comfort and eu_target_ok(sl.comfortTarget, EU_MIN_COMFORT_KPH):
      v_cruise = min(v_cruise, sl.comfortTarget * KPH_TO_MS)
    return v_cruise
