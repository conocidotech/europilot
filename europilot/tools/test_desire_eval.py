"""EUROPILOT-48: the scoring of desire_eval on synthetic drives with a known answer."""
import math

from europilot.tools.desire_eval import CLASSES, PRED_LEN, PRED_WIDTH, Frame, hours, report, score, truth_events

DT = 0.05  # modelV2 at 20 Hz


def pred(cls=None, p=0.9, horizons=range(PRED_LEN)):
  out = [0.0] * (PRED_LEN * PRED_WIDTH)
  if cls:
    for h in horizons:
      out[h * PRED_WIDTH + CLASSES[cls]] = p
  return out


def drive(segments):
  """segments: (seconds, v, yaw_rate, left, right, pred_cls)"""
  frames, t = [], 0.0
  for secs, v, yaw, lb, rb, pc in segments:
    for _ in range(int(secs / DT)):
      frames.append(Frame(t, pred(pc), v, yaw, lb, rb))
      t += DT
  return frames


def test_lane_change_predicted_ahead_is_a_hit():
  f = drive([(10, 25, 0, False, False, None), (2, 25, 0, False, False, "laneChangeLeft"),
             (3, 25, 0, True, False, "laneChangeLeft"), (10, 25, 0, False, False, None)])
  ev = truth_events(f)
  assert [e.cls for e in ev] == ["laneChangeLeft"]
  s = score(f)["laneChangeLeft"][0]
  assert (s.hits, s.misses, s.false_alarms) == (1, 0, 0) and s.lead_s[0] > 1.5


def test_turn_without_prediction_is_a_miss_and_stray_prediction_a_false_alarm():
  turn_rate = math.radians(90) / 5     # 90 deg left in 5 s at 6 m/s
  f = drive([(5, 6, 0, False, False, None), (5, 6, turn_rate, True, False, None), (20, 6, 0, False, False, None),
             (2, 6, 0, False, False, "turnRight"), (20, 6, 0, False, False, None)])
  ev = truth_events(f)
  assert [e.cls for e in ev] == ["turnLeft"]          # blinker at low speed + 90 deg = turn, not lane change
  sc = score(f)
  assert (sc["turnLeft"][0].hits, sc["turnLeft"][0].misses) == (0, 1)
  assert sc["turnRight"][0].false_alarms == 1


def test_bend_at_speed_is_not_a_turn_and_blinker_with_big_heading_is_not_a_lane_change():
  bend = math.radians(70) / 8
  f = drive([(8, 25, bend, False, False, None), (5, 25, 0, False, False, None),
             (6, 25, math.radians(40) / 6, True, False, None)])
  assert truth_events(f) == []


def test_short_flicker_below_min_does_not_fire():
  f = drive([(5, 25, 0, False, False, None), (0.3, 25, 0, False, False, "laneChangeRight"), (5, 25, 0, False, False, None)])
  assert score(f)["laneChangeRight"][0].false_alarms == 0


def test_per_horizon_is_separate():
  f = drive([(5, 25, 0, False, False, None), (3, 25, 0, False, True, None), (5, 25, 0, False, False, None)])
  for fr in f:
    if fr.right_blinker:
      fr.pred[3 * PRED_WIDTH + CLASSES["laneChangeRight"]] = 0.9   # only the last horizon sees it
  sc = score(f)["laneChangeRight"]
  assert sc[0].hits == 0 and sc[3].hits == 1


def test_report_counts_hours_and_ignores_log_gaps():
  f = drive([(3600, 20, 0, False, False, None)])
  f.append(Frame(f[-1].t + 600, pred(), 20, 0, False, False))      # a 10 min gap between routes
  assert abs(hours(f) - 1.0) < 0.01
  r = report(f, 0.5)
  assert r["classes"]["turnLeft"]["h0"]["recall"] is None and r["frames"] == len(f)
