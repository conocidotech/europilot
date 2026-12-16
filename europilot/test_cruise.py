"""Tests for the camera-approach cruise-easing decision (the one control output)."""

from europilot.cruise import MAX_TRIGGER_M, cruise_target_kph, easing_distance_m


class TestEasingDistance:
    def test_grows_with_speed_delta(self):
        assert easing_distance_m(120, 100) > easing_distance_m(110, 100)

    def test_has_a_margin_even_at_the_limit(self):
        assert easing_distance_m(100, 100) >= 40.0   # START_MARGIN_M


class TestCruiseTarget:
    def test_eases_to_the_camera_limit_when_close_and_above(self):
        # 120 -> 100 camera: easing begins ~250 m out.
        assert cruise_target_kph(camera_distance_m=200, camera_limit=100,
                                 fused_limit_kph=120, v_ego_kph=120) == 100

    def test_not_yet_when_still_far(self):
        assert cruise_target_kph(camera_distance_m=400, camera_limit=100,
                                 fused_limit_kph=120, v_ego_kph=120) is None

    def test_ignores_a_camera_beyond_the_trigger_range(self):
        assert cruise_target_kph(camera_distance_m=MAX_TRIGGER_M + 1, camera_limit=50,
                                 fused_limit_kph=100, v_ego_kph=100) is None

    def test_no_camera_no_easing(self):
        assert cruise_target_kph(camera_distance_m=None, camera_limit=100,
                                 fused_limit_kph=120, v_ego_kph=120) is None
        assert cruise_target_kph(camera_distance_m=-1.0, camera_limit=100,
                                 fused_limit_kph=120, v_ego_kph=120) is None

    def test_already_at_or_below_limit_no_easing(self):
        assert cruise_target_kph(camera_distance_m=100, camera_limit=100,
                                 fused_limit_kph=100, v_ego_kph=100) is None

    def test_falls_back_to_the_fused_limit_when_camera_has_none(self):
        assert cruise_target_kph(camera_distance_m=100, camera_limit=None,
                                 fused_limit_kph=80, v_ego_kph=100) == 80

    def test_no_limit_anywhere_no_easing(self):
        assert cruise_target_kph(camera_distance_m=100, camera_limit=None,
                                 fused_limit_kph=None, v_ego_kph=100) is None

    def test_only_ever_lowers(self):
        # target is the enforced limit, always <= current speed when it fires
        target = cruise_target_kph(camera_distance_m=150, camera_limit=80,
                                   fused_limit_kph=100, v_ego_kph=110)
        assert target == 80 and target < 110


# --- through the roundabout (route 0000037c: accelerated through the exit bend) ---

from europilot.cruise import ROUNDABOUT_EXIT_HOLD_M, RoundaboutExitHold


def _drive(hold, seq, v=20.0, dt=0.1, comfort=20):
    """Feed (distance, approach_target) pairs; return the published targets."""
    return [hold.update(roundabout_distance_m=d, comfort_kph=comfort, v_ego_kph=v,
                        dt_s=dt, approach_target=t) for d, t in seq]


def test_hold_keeps_comfort_cap_past_the_entry():
    h = RoundaboutExitHold()
    out = _drive(h, [(60.0, 20), (25.0, 20), (5.0, 20), (None, None), (None, None)])
    assert out[-2:] == [20, 20]   # entry passed, approach target gone -- still capped


def test_hold_releases_after_the_hold_distance():
    h = RoundaboutExitHold()
    _drive(h, [(20.0, None), (2.0, None), (None, None)])
    steps = int(ROUNDABOUT_EXIT_HOLD_M / (20 / 3.6) / 0.1) + 5
    out = _drive(h, [(None, None)] * steps)
    assert out[0] == 20 and out[-1] is None


def test_hold_also_when_already_slow_on_arrival():
    # The model braked itself, so no approach target -- the exit must still be capped.
    h = RoundaboutExitHold()
    out = _drive(h, [(25.0, None), (3.0, None), (None, None)])
    assert out[-1] == 20


def test_far_roundabout_never_arms():
    h = RoundaboutExitHold()
    assert _drive(h, [(200.0, None), (150.0, None), (None, None), (None, None)]) == [None] * 4


def test_next_roundabout_ahead_counts_as_passing():
    # Two in a row: distance jumps from ~0 to the next one -- hold, never the far value.
    h = RoundaboutExitHold()
    out = _drive(h, [(10.0, 20), (1.0, 20), (180.0, None)])
    assert out[-1] == 20


def test_hold_never_raises_a_lower_approach_target():
    h = RoundaboutExitHold()
    _drive(h, [(10.0, None), (1.0, None), (None, None)], comfort=30)
    assert _drive(h, [(80.0, 20)], comfort=30) == [20]


# --- speed bumps ---

from europilot.cruise import BUMP_KPH, bump_comfort_kph, bump_target_kph


def test_bump_comfort_per_kind():
    assert bump_comfort_kph("bump") < bump_comfort_kph("hump") < bump_comfort_kph("table")
    assert bump_comfort_kph("weird") == BUMP_KPH["other"]


def test_bump_target_eases_in_time_and_only_when_faster():
    assert bump_target_kph(bump_distance_m=40.0, v_ego_kph=30.0, kind="hump") == 20
    assert bump_target_kph(bump_distance_m=500.0, v_ego_kph=30.0, kind="hump") is None
    assert bump_target_kph(bump_distance_m=40.0, v_ego_kph=18.0, kind="hump") is None
    assert bump_target_kph(bump_distance_m=None, v_ego_kph=30.0, kind="hump") is None


def test_bump_target_never_above_the_limit():
    assert bump_target_kph(bump_distance_m=40.0, v_ego_kph=40.0, kind="table", limit_kph=15) == 15


from europilot.cruise import combined_camera_target, section_hold_kph


class TestSectionHold:
    """EUROPILOT-64: the cap holds through the whole trajectcontrole."""

    def test_holds_regardless_of_distance_or_speed(self):
        assert section_hold_kph(80) == 80
        # unlike the point camera: no trigger distance, no "already slow enough" release
        assert cruise_target_kph(camera_distance_m=None, camera_limit=80,
                                 fused_limit_kph=100, v_ego_kph=120) is None

    def test_outside_a_section_no_hold(self):
        assert section_hold_kph(None) is None
        assert section_hold_kph(0) is None

    def test_lowest_camera_cap_wins(self):
        assert combined_camera_target(100, 80) == 80
        assert combined_camera_target(None, 80) == 80
        assert combined_camera_target(70, None) == 70
        assert combined_camera_target(None, None) is None
