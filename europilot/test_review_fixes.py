"""Review fixes on PR #39: OSM limit hold, no heading at low speed, stale inputs."""
from types import SimpleNamespace

from europilot.osm.daemon import MIN_HEADING_SPEED_MS, heading_for_match
from europilot.speed_limit import INPUT_STALE_S, OSM_HOLD_S, OsmHold


def test_osm_hold_bridges_a_missed_match():
    h = OsmHold()
    assert h.update(50, 10.0) == 50
    assert h.update(None, 10.0 + OSM_HOLD_S - 0.1) == 50      # one miss: still 50


def test_osm_hold_expires():
    h = OsmHold()
    h.update(50, 10.0)
    assert h.update(None, 10.0 + OSM_HOLD_S + 0.1) is None
    assert h.update(None, 10.0 + OSM_HOLD_S + 0.2) is None    # stays cleared


def test_osm_hold_takes_a_new_value_immediately():
    h = OsmHold()
    h.update(50, 10.0)
    assert h.update(30, 10.5) == 30


def test_no_heading_below_threshold():
    slow = SimpleNamespace(speed=MIN_HEADING_SPEED_MS - 0.1, bearingDeg=123.0)
    fast = SimpleNamespace(speed=MIN_HEADING_SPEED_MS + 0.1, bearingDeg=123.0)
    assert heading_for_match(slow) is None
    assert heading_for_match(fast) == 123.0
    assert heading_for_match(SimpleNamespace(bearingDeg=1.0)) is None   # no speed field


def test_stale_threshold_is_tight():
    assert 0 < INPUT_STALE_S <= 2.0
