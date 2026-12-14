"""EUROPILOT-46: context comfort speed (woonerf, fietsstraat, hysteresis)."""

import math

from europilot.context_speed import ContextComfort, ContextConfig, context_cap_kph

ROAD = {"comfort_speed": None, "road_class": "residential", "cyclestreet": False, "limit_kph": 30}


def cap(**kw):
    return context_cap_kph(**{**ROAD, **kw})


def test_no_context_is_stock():
    assert cap() is None
    assert cap(road_class="primary", limit_kph=50) is None


def test_gateway_comfort_speed_passes_through():
    assert cap(comfort_speed=30) == 30
    assert cap(comfort_speed=40, limit_kph=50) == 40


def test_living_street_is_walking_pace():
    assert cap(road_class="livingStreet", limit_kph=15) == 15
    assert cap(road_class="livingStreet", comfort_speed=30, limit_kph=None) == 15


def test_cyclestreet_is_below_an_ordinary_30_road():
    assert cap(cyclestreet=True, comfort_speed=30) == 25 < cap(comfort_speed=30)


def test_never_above_the_posted_limit():
    assert cap(comfort_speed=40, limit_kph=30) == 30
    assert cap(cyclestreet=True, limit_kph=20) == 20


def test_bad_values_degrade_to_stock():
    for bad in (math.nan, math.inf, -1, 0, 5, 130):
        assert cap(comfort_speed=bad) is None


def test_configurable():
    assert cap(cyclestreet=True, cfg=ContextConfig(cyclestreet_kph=20)) == 20


# --- hysteresis -----------------------------------------------------------------

def drive(cc, steps):
    """steps: (t, road-overrides) -> list of caps."""
    return [cc.update(t, **{**ROAD, **kw}) for t, kw in steps]


def test_engages_at_once():
    assert drive(ContextComfort(), [(0.0, {"comfort_speed": 30})]) == [30]


def test_short_untagged_gap_does_not_release():
    cc = ContextComfort(ContextConfig(release_s=4.0))
    out = drive(cc, [(0, {"comfort_speed": 30}), (1, {}), (2, {}), (3, {"comfort_speed": 30}), (4, {})])
    assert out == [30, 30, 30, 30, 30]


def test_releases_after_the_context_is_gone_long_enough():
    cc = ContextComfort(ContextConfig(release_s=4.0))
    out = drive(cc, [(0, {"comfort_speed": 30}), (1, {}), (4.9, {}), (5.0, {})])
    assert out == [30, 30, 30, None]


def test_higher_context_waits_lower_context_applies_at_once():
    cc = ContextComfort(ContextConfig(release_s=4.0))
    out = drive(cc, [(0, {"comfort_speed": 30}), (1, {"comfort_speed": 40, "limit_kph": 50}),
                     (5, {"comfort_speed": 40, "limit_kph": 50}), (6, {"road_class": "livingStreet"})])
    assert out == [30, 30, 40, 15]


def test_flapping_tag_never_releases():
    cc = ContextComfort(ContextConfig(release_s=4.0))
    steps = [(t * 0.5, {"comfort_speed": 30} if t % 2 == 0 else {}) for t in range(40)]
    assert set(drive(cc, steps)) == {30}


def test_exception_degrades_to_stock():
    cc = ContextComfort()
    cc.update(0, **{**ROAD, "comfort_speed": 30})
    assert cc.update(1, comfort_speed=30, road_class="residential", cyclestreet=False, limit_kph="x") is None
