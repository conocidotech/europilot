"""EUROPILOT-75: the approach cruise easing, now outside upstream's planner."""

import time
from types import SimpleNamespace as NS

from europilot.easing import CruiseEasing, EU_MIN_TARGET_KPH

KPH = 1 / 3.6


class FakeParams:
  def __init__(self, on):
    self.on = on

  def __call__(self):
    return self

  def get_bool(self, key):
    return key in self.on


class FakeSM(dict):
  def __init__(self, gas=False, steer=False, fresh=True, valid=True, **targets):
    t = {"cruiseTarget": 0, "roundaboutTarget": 0, "curveTarget": 0, "bumpTarget": 0, "comfortTarget": 0, **targets}
    super().__init__(carState=NS(gasPressed=gas, steeringPressed=steer), euSpeedLimit=NS(**t))
    self.valid = {"euSpeedLimit": valid}
    self.recv_time = {"euSpeedLimit": time.monotonic() if fresh else time.monotonic() - 5}


def easing(*on):
  return CruiseEasing(FakeParams({f"Europilot{k}Easing" for k in on}))


def test_all_off_is_stock_and_never_reads_euspeedlimit():
  assert easing().apply(30.0, {}, False) == 30.0   # a plain dict: euSpeedLimit not touched


def test_camera_caps_and_only_slows():
  assert abs(easing("Camera").apply(30.0, FakeSM(cruiseTarget=50), False) - 50 * KPH) < 1e-9
  assert easing("Camera").apply(10.0, FakeSM(cruiseTarget=50), False) == 10.0


def test_released_by_gas_reset_stale_or_invalid():
  for sm, reset in ((FakeSM(gas=True, cruiseTarget=50), False), (FakeSM(cruiseTarget=50), True),
                    (FakeSM(fresh=False, cruiseTarget=50), False), (FakeSM(valid=False, cruiseTarget=50), False)):
    assert easing("Camera").apply(30.0, sm, reset) == 30.0


def test_floor_drops_implausible_targets():
  assert easing("Camera").apply(30.0, FakeSM(cruiseTarget=EU_MIN_TARGET_KPH - 1), False) == 30.0
  assert easing("Roundabout").apply(30.0, FakeSM(roundaboutTarget=20), False) < 30.0   # its own floor
  assert easing("Bump").apply(30.0, FakeSM(bumpTarget=15), False) < 30.0


def test_steering_releases_roundabout_curve_bump_but_not_camera():
  sm = FakeSM(steer=True, cruiseTarget=50, roundaboutTarget=25, curveTarget=40, bumpTarget=20)
  assert abs(easing("Camera", "Roundabout", "Curve", "Bump").apply(30.0, sm, False) - 50 * KPH) < 1e-9


def test_comfort_caps_and_is_not_released_by_steering():
  # EUROPILOT-68: road-wide cap on a calm residential road; you steer normally there
  for steer in (False, True):
    assert abs(easing("Comfort").apply(20.0, FakeSM(steer=steer, comfortTarget=30), False) - 30 * KPH) < 1e-9


def test_comfort_off_or_released_by_gas():
  assert easing().apply(20.0, FakeSM(comfortTarget=30), False) == 20.0
  assert easing("Comfort").apply(20.0, FakeSM(gas=True, comfortTarget=30), False) == 20.0
  assert easing("Comfort").apply(20.0, FakeSM(comfortTarget=-1), False) == 20.0


def test_comfort_has_its_own_floor_for_woonerf_and_fietsstraat():
  # EUROPILOT-46: 15 (woonerf) and 25 (fietsstraat) are below the generic 30 floor
  for kph in (15, 25):
    assert abs(easing("Comfort").apply(20.0, FakeSM(comfortTarget=kph), False) - kph * KPH) < 1e-9
  assert easing("Comfort").apply(20.0, FakeSM(comfortTarget=10), False) == 20.0   # still a floor
