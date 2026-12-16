#!/usr/bin/env python3
"""EUROPILOT-48 spike: how reliable is modelV2.meta.desirePrediction for lane changes and turns?

Reads rlogs/qlogs, puts the model's desire prediction next to what the driver actually did,
and counts agreement per class and per prediction horizon. Measurement only: no production
code reads this, nothing on the device changes.

  python3 europilot/tools/desire_eval.py <route|rlog> [...] [--threshold=0.1] [--json]

Needs RLOGS: qlogs carry no modelV2 (measured on comma's demo route, 14-12-2026). The
probabilities are low -- on that route the lane-change classes never passed 0.24 -- so the
default threshold is 0.1; sweep it, a fixed 0.5 never fires. A negative lead means the
prediction came AFTER the blinker went on.

Ground truth (from the logs, not from the model):
  * lane change: blinker on, speed > LC_MIN_SPEED, total heading change over the event
    < LC_MAX_HEADING (the car stayed on its road), lasting at least LC_MIN_S.
  * turn: heading change of at least TURN_MIN_HEADING within TURN_WINDOW_S at speed
    < TURN_MAX_SPEED (an intersection, not a bend at speed).
A prediction for class c at horizon h fires when p[h][c] >= threshold for PRED_MIN_S.
It is a hit when it fires in [event start - LEAD_S, event end]; else a false alarm.
An event without such a firing is a miss.

The pure part (events, firings, scoring) is stdlib-only and tested on synthetic frames;
read_route() is the only place that needs openpilot's LogReader.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, field
import itertools

# cereal Desire enum (log.capnp): none, turnLeft, turnRight, laneChangeLeft, laneChangeRight, keepLeft, keepRight
CLASSES = {"turnLeft": 1, "turnRight": 2, "laneChangeLeft": 3, "laneChangeRight": 4}
PRED_WIDTH = 8   # DESIRE_PRED_WIDTH (selfdrive/modeld/constants.py)
PRED_LEN = 4     # DESIRE_PRED_LEN; desirePrediction is [h * PRED_WIDTH + c]

LC_MIN_SPEED = 8.0          # m/s
LC_MAX_HEADING = math.radians(20)
LC_MIN_S = 1.0
TURN_MIN_HEADING = math.radians(60)
TURN_WINDOW_S = 8.0
TURN_MAX_SPEED = 12.0       # m/s
PRED_MIN_S = 0.5
LEAD_S = 6.0                # a prediction may come this long before the event


@dataclass
class Frame:
  t: float                  # seconds
  pred: list[float]         # flat desirePrediction, len PRED_LEN * PRED_WIDTH (may be empty)
  v: float                  # m/s
  yaw_rate: float           # rad/s, positive = left
  left_blinker: bool
  right_blinker: bool


@dataclass
class Event:
  cls: str
  start: float
  end: float


@dataclass
class Score:
  hits: int = 0
  misses: int = 0
  false_alarms: int = 0
  lead_s: list[float] = field(default_factory=list)

  def as_dict(self) -> dict:
    n = self.hits + self.misses
    fired = self.hits + self.false_alarms
    return {"events": n, "hits": self.hits, "misses": self.misses, "false_alarms": self.false_alarms,
            "recall": round(self.hits / n, 3) if n else None,
            "precision": round(self.hits / fired, 3) if fired else None,
            "median_lead_s": round(sorted(self.lead_s)[len(self.lead_s) // 2], 2) if self.lead_s else None}


def _runs(frames: list[Frame], on) -> list[tuple[float, float, int, int]]:
  """Contiguous runs where on(frame) is true: (t_start, t_end, i_start, i_end)."""
  out, start = [], None
  for i, f in enumerate(frames):
    if on(f) and start is None:
      start = i
    elif not on(f) and start is not None:
      out.append((frames[start].t, frames[i - 1].t, start, i - 1))
      start = None
  if start is not None:
    out.append((frames[start].t, frames[-1].t, start, len(frames) - 1))
  return out


def _heading(frames: list[Frame], i0: int, i1: int) -> float:
  h = 0.0
  for a, b in zip(frames[i0:i1], frames[i0 + 1:i1 + 1], strict=False):
    dt = b.t - a.t
    if 0 < dt < 1.0:   # a gap in the log is not a turn
      h += a.yaw_rate * dt
  return h


def truth_events(frames: list[Frame]) -> list[Event]:
  ev: list[Event] = []
  for side, attr in (("Left", "left_blinker"), ("Right", "right_blinker")):
    for t0, t1, i0, i1 in _runs(frames, lambda f, a=attr: getattr(f, a) and f.v > LC_MIN_SPEED):
      if t1 - t0 >= LC_MIN_S and abs(_heading(frames, i0, i1)) < LC_MAX_HEADING:
        ev.append(Event("laneChange" + side, t0, t1))
  # turns: slide a window, take the first index where the heading change crosses the threshold
  i0 = 0
  while i0 < len(frames):
    if frames[i0].v >= TURN_MAX_SPEED:
      i0 += 1
      continue
    j = i0
    while j + 1 < len(frames) and frames[j + 1].t - frames[i0].t <= TURN_WINDOW_S:
      j += 1
    h = _heading(frames, i0, j)
    if abs(h) >= TURN_MIN_HEADING and max(f.v for f in frames[i0:j + 1]) < TURN_MAX_SPEED:
      ev.append(Event("turnLeft" if h > 0 else "turnRight", frames[i0].t, frames[j].t))
      i0 = j + 1
    else:
      i0 += 1
  return sorted(ev, key=lambda e: e.start)


def firings(frames: list[Frame], cls: str, horizon: int, threshold: float) -> list[tuple[float, float]]:
  idx = horizon * PRED_WIDTH + CLASSES[cls]
  runs = _runs(frames, lambda f: len(f.pred) > idx and f.pred[idx] >= threshold)
  return [(t0, t1) for t0, t1, _, _ in runs if t1 - t0 >= PRED_MIN_S]


def score(frames: list[Frame], threshold: float = 0.5) -> dict:
  """{class: {horizon: Score}} plus the amount of data measured."""
  events = truth_events(frames)
  out: dict = {}
  for cls in CLASSES:
    mine = [e for e in events if e.cls == cls]
    out[cls] = {}
    for h in range(PRED_LEN):
      s = Score()
      fires = firings(frames, cls, h, threshold)
      used = set()
      for e in mine:
        match = next((k for k, (f0, _f1) in enumerate(fires)
                      if k not in used and e.start - LEAD_S <= f0 <= e.end), None)
        if match is None:
          s.misses += 1
        else:
          used.add(match)
          s.hits += 1
          s.lead_s.append(e.start - fires[match][0])
      s.false_alarms = len(fires) - len(used)
      out[cls][h] = s
  return out


def hours(frames: list[Frame]) -> float:
  tot = 0.0
  for a, b in itertools.pairwise(frames):
    dt = b.t - a.t
    if 0 < dt < 1.0:
      tot += dt
  return tot / 3600


def report(frames: list[Frame], threshold: float) -> dict:
  sc = score(frames, threshold)
  return {"hours": round(hours(frames), 3), "frames": len(frames), "threshold": threshold,
          "classes": {c: {f"h{h}": s.as_dict() for h, s in hs.items()} for c, hs in sc.items()}}


# --- log reading (needs the openpilot environment) --------------------------

def _messages(path: str):
  """A local qlog/rlog file is read directly (only capnp + the cereal schema needed, so this
  also runs off-device); anything else (a route name) goes through openpilot's LogReader."""
  import os
  if os.path.isfile(path):
    from openpilot.cereal import log
    with open(path, "rb") as fh:
      raw = fh.read()
    if path.endswith(".zst"):
      import zstandard
      raw = zstandard.ZstdDecompressor().stream_reader(raw).read()
    elif path.endswith(".bz2"):
      import bz2
      raw = bz2.decompress(raw)
    yield from log.Event.read_multiple_bytes(raw)
    return
  from openpilot.tools.lib.logreader import LogReader
  yield from LogReader(path)


def read_route(paths: list[str]) -> list[Frame]:
  """Frames at modelV2 rate; carState and livePose are carried forward from their last message."""
  frames: list[Frame] = []
  for p in paths:
    v, yaw, lb, rb = 0.0, 0.0, False, False
    for m in _messages(p):
      w = m.which()
      if w == "carState":
        v, lb, rb = m.carState.vEgo, m.carState.leftBlinker, m.carState.rightBlinker
      elif w == "livePose":
        yaw = m.livePose.angularVelocityDevice.z
      elif w == "modelV2":
        frames.append(Frame(m.logMonoTime / 1e9, list(m.modelV2.meta.desirePrediction), v, yaw, lb, rb))
  frames.sort(key=lambda f: f.t)
  return frames


def main() -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("paths", nargs="+")
  ap.add_argument("--threshold", type=float, default=0.1)
  ap.add_argument("--json", action="store_true")
  a = ap.parse_args()
  frames = read_route(a.paths)
  if not frames:
    print("NIET GEMETEN: geen modelV2-berichten in de opgegeven logs")
    return 1
  r = report(frames, a.threshold)
  if a.json:
    print(json.dumps(r, indent=2))
    return 0
  print(f"{r['hours']} uur, {r['frames']} frames, drempel {a.threshold}")
  for cls, hs in r["classes"].items():
    print(f"\n{cls}")
    for h, d in hs.items():
      cols = [f"events {d['events']:3}", f"hits {d['hits']:3}", f"missers {d['misses']:3}",
              f"vals alarm {d['false_alarms']:3}", f"recall {d['recall']}", f"precisie {d['precision']}",
              f"voorsprong {d['median_lead_s']}s"]
      print(f"  {h}: " + "  ".join(cols))
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
