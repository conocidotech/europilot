"""ego_fix: take the GPS fix from whichever service the device publishes."""
from types import SimpleNamespace

from europilot.gps import GPS_SERVICES, ego_fix


class FakeSM:
    def __init__(self, msgs):
        self._m = msgs
        self.valid = {s: s in msgs for s in GPS_SERVICES}
        self.recv_frame = {s: 1 if s in msgs else 0 for s in GPS_SERVICES}

    def __getitem__(self, s):
        return self._m.get(s, SimpleNamespace(hasFix=False))


def _fix(lat=52.03, fix=True):
    return SimpleNamespace(hasFix=fix, latitude=lat, longitude=4.3, bearingDeg=90.0)


def test_external_only_device_gets_a_fix():
    # comma four (mici): only gpsLocationExternal -- the PR #39 drive saw no GPS at all.
    g = ego_fix(FakeSM({"gpsLocationExternal": _fix()}))
    assert g is not None and g.latitude == 52.03


def test_internal_only_device_gets_a_fix():
    assert ego_fix(FakeSM({"gpsLocation": _fix(51.9)})).latitude == 51.9


def test_no_fix_is_none():
    assert ego_fix(FakeSM({"gpsLocationExternal": _fix(fix=False)})) is None
    assert ego_fix(FakeSM({})) is None


def test_invalid_service_is_skipped():
    sm = FakeSM({"gpsLocationExternal": _fix(1.0), "gpsLocation": _fix(2.0)})
    sm.valid["gpsLocationExternal"] = False
    assert ego_fix(sm).latitude == 2.0
