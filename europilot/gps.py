"""Ego GPS for the europilot daemons.

Which service carries the fix depends on the device: a comma four (mici) with a
u-blox publishes only gpsLocationExternal, others publish gpsLocation. A daemon
that subscribes to just one of them sees no position at all on the other kind
of device -- and then every map advisory stays fail-closed for the whole drive.
So subscribe to both and take the first that has a valid, received fix.
"""

GPS_SERVICES = ("gpsLocationExternal", "gpsLocation")


def ego_fix(sm):
    """The current GPS fix (latitude, longitude, bearingDeg, ...) or None."""
    for svc in GPS_SERVICES:
        try:
            if not sm.valid[svc] or sm.recv_frame[svc] <= 0:
                continue
            g = sm[svc]
            if not g.hasFix:
                continue
            return g
        except (KeyError, AttributeError):
            continue
    return None
