"""Wiring that made the whole map layer a no-op on the road (PR #39 drive 0000037a).

1. messaging.new_message() defaults the envelope to valid=False. Consumers gate
   on sm.valid[...], so a daemon that never sets it is silently ignored forever.
   The payload's own .valid field says whether there is data; the envelope must
   say the daemon is healthy.
2. The comma four publishes only gpsLocationExternal; subscribing to gpsLocation
   alone means no position, ever.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
DAEMONS = ["gateway.py", "osm/daemon.py", "speed_limit.py"]


@pytest.mark.parametrize("rel", DAEMONS)
def test_normal_path_publishes_a_valid_envelope(rel):
    src = (ROOT / rel).read_text()
    assert "new_message(SERVICE, valid=True)" in src, rel


@pytest.mark.parametrize("rel", ["gateway.py", "osm/daemon.py"])
def test_gps_daemons_listen_to_both_gps_services(rel):
    src = (ROOT / rel).read_text()
    assert 'SubMaster(["gpsLocation"])' not in src, rel
    assert "GPS_SERVICES" in src and "pick_fix(" in src, rel
    # EUROPILOT-72: fix/source transitions are logged, not silently swallowed
    assert "GpsHealth()" in src and "gps_health.transition(" in src, rel


def test_speed_limit_uses_the_context_comfort():
    # EUROPILOT-46: the comfort target goes through ContextComfort (woonerf,
    # fietsstraat, hysteresis), not straight from the gateway's comfortSpeed.
    src = (ROOT / "speed_limit.py").read_text()
    assert "ContextComfort()" in src and "context.update(" in src
