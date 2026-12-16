"""ego_fix: take the GPS fix from whichever service the device publishes."""
from types import SimpleNamespace

from europilot.gps import GPS_SERVICES, MAX_HACC_M, GpsHealth, ego_fix, pick_fix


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


# --- EUROPILOT-72: accuracy cap + transition logging ---------------------------


def _hfix(lat, hacc):
    return SimpleNamespace(hasFix=True, latitude=lat, longitude=4.3, bearingDeg=90.0, horizontalAccuracy=hacc)


def test_too_crude_fix_is_rejected_and_the_other_source_used():
    sm = FakeSM({"gpsLocationExternal": _hfix(1.0, MAX_HACC_M + 30), "gpsLocation": _hfix(2.0, 8.0)})
    assert pick_fix(sm) == ("gpsLocation", sm["gpsLocation"])


def test_only_a_crude_fix_fails_closed():
    assert ego_fix(FakeSM({"gpsLocationExternal": _hfix(1.0, 120.0)})) is None


def test_unreported_accuracy_is_not_rejected():
    assert ego_fix(FakeSM({"gpsLocation": _hfix(3.0, 0.0)})).latitude == 3.0
    assert ego_fix(FakeSM({"gpsLocation": _fix(4.0)})).latitude == 4.0   # no field at all


def test_health_logs_only_transitions():
    h = GpsHealth()
    ext = FakeSM({"gpsLocationExternal": _hfix(1.0, 5.0)})
    both_lost = FakeSM({})
    quectel = FakeSM({"gpsLocation": _hfix(2.0, 9.0)})
    lines = [h.transition(pick_fix(sm)) for sm in (ext, ext, ext, both_lost, both_lost, quectel, quectel)]
    assert [bool(x) for x in lines] == [True, False, False, True, False, True, False]
    assert "gpsLocationExternal" in lines[0] and "no usable fix" in lines[3] and "gpsLocation " in lines[5]


def test_health_logs_a_drive_that_never_gets_a_fix():
    assert "no usable fix" in GpsHealth().transition(None)
