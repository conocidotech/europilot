"""Context-aware comfort speed on residential roads (EUROPILOT-46).

Builds on the comfort hold of EUROPILOT-68 (the gateway's per-road comfortSpeed,
30/40 km/h from a residential score) and adds what the device itself must decide:

- woonerf (highway=living_street): an absolute cap around walking pace.
- fietsstraat (cyclestreet): clearly lower than an ordinary 30 road -- the car
  is a guest there.
- hysteresis: the cap engages at once (lowering is the safe direction) but is
  released only after the context has been absent for RELEASE_S, so a short
  untagged segment, a junction or a tag flip doesn't make the car surge and
  brake again.

Only ever lowers: the result is never above the posted limit and never invents a
limit of its own; with no context at all it returns None (stock behaviour).
Pure: no clock, no I/O -- the caller passes the time.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ContextConfig:
    living_street_kph: int = 15   # woonerf: "stapvoets" (RVV art. 45), richtwaarde
    cyclestreet_kph: int = 25     # fietsstraat: below 30, auto te gast -- to be validated on test drives
    release_s: float = 4.0        # context must be gone this long before the cap lifts
    min_kph: int = 15             # below this a target is a bad read, never a comfort speed
    max_kph: int = 50             # a "comfort" speed above this is not residential context


LIVING_STREET_CLASSES = ("livingStreet", "living_street")


def context_cap_kph(*, comfort_speed: int | None, road_class: str, cyclestreet: bool,
                    limit_kph: int | None, cfg: ContextConfig = ContextConfig()) -> int | None:
    """The comfort cap for this road alone (no hysteresis), or None for no context."""
    cands = []
    if comfort_speed is not None and isinstance(comfort_speed, (int, float)) and math.isfinite(comfort_speed) \
            and cfg.min_kph <= comfort_speed <= cfg.max_kph:
        cands.append(int(comfort_speed))
    if road_class in LIVING_STREET_CLASSES:
        cands.append(cfg.living_street_kph)
    if cyclestreet:
        cands.append(cfg.cyclestreet_kph)
    if not cands:
        return None
    cap = min(cands)
    if limit_kph is not None and limit_kph > 0:
        cap = min(cap, int(limit_kph))   # never above the posted limit
    return cap if cap >= cfg.min_kph else None


class ContextComfort:
    """Applies context_cap_kph with release hysteresis."""

    def __init__(self, cfg: ContextConfig = ContextConfig()) -> None:
        self.cfg = cfg
        self._held: int | None = None
        self._absent_since: float | None = None

    def update(self, now: float, **road) -> int | None:
        try:
            cap = context_cap_kph(cfg=self.cfg, **road)
        except Exception:
            cap = None   # fail-safe: any bad input degrades to stock behaviour
            self._held, self._absent_since = None, None
            return None
        if cap is not None:
            # A new context applies at once; while a lower one is held, a higher
            # one only takes over after the release delay (no surge on a tag flip).
            if self._held is None or cap <= self._held:
                self._held, self._absent_since = cap, None
                return cap
            if self._absent_since is None:
                self._absent_since = now
        elif self._held is not None and self._absent_since is None:
            self._absent_since = now

        if self._held is None:
            return None
        if now - self._absent_since >= self.cfg.release_s:
            self._held, self._absent_since = cap, None
            return cap
        return self._held
