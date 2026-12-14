"""Ego GPS for the europilot daemons.

Which service carries the fix depends on the device: a comma four (mici) with a
u-blox publishes only gpsLocationExternal, others publish gpsLocation. A daemon
that subscribes to just one of them sees no position at all on the other kind
of device -- and then every map advisory stays fail-closed for the whole drive.
So subscribe to both and take the first that has a valid, received fix.

EUROPILOT-72 adds two things:
- a fix cruder than MAX_HACC_M is not used: at road-matching scale a pose that
  far off picks the wrong road, so failing closed is better. An unreported
  accuracy (0) is not rejected.
- GpsHealth turns the per-cycle pick into a log line only on a transition (fix
  acquired / lost / source switched), so a no-fix drive shows up in the logs
  without a line every cycle.
"""

GPS_SERVICES = ("gpsLocationExternal", "gpsLocation")

# Reject a "fix" cruder than this (m, horizontal). 0 / absent = not reported.
MAX_HACC_M = 50.0


def pick_fix(sm):
    """(service, fix) of the first usable GPS fix, or None (fail closed)."""
    for svc in GPS_SERVICES:
        try:
            if not sm.valid[svc] or sm.recv_frame[svc] <= 0:
                continue
            g = sm[svc]
            if not g.hasFix:
                continue
            hacc = float(getattr(g, "horizontalAccuracy", 0.0) or 0.0)
            if hacc > MAX_HACC_M:
                continue   # a fix too crude to trust for road matching
            return svc, g
        except (KeyError, AttributeError):
            continue
    return None


def ego_fix(sm):
    """The current GPS fix (latitude, longitude, bearingDeg, ...) or None."""
    picked = pick_fix(sm)
    return picked[1] if picked else None


class GpsHealth:
    """A log line when the fix state changes, else None (never one per cycle)."""

    def __init__(self) -> None:
        self._source: str | None = ""   # "" = nothing seen yet, so the first state is logged

    def transition(self, picked) -> str | None:
        source = picked[0] if picked else None
        if source == self._source:
            return None
        self._source = source
        if picked is None:
            return f"GPS: no usable fix from any source (needs hasFix and accuracy <= {MAX_HACC_M:.0f} m)"
        hacc = float(getattr(picked[1], "horizontalAccuracy", 0.0) or 0.0)
        return f"GPS: fix from {source} (hacc={hacc:.1f} m)"
